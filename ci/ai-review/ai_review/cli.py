"""CLI orchestration layer for the reusable 3-stage AI code review workflow.

Why this lives in Python (rather than inline bash inside GitHub Actions YAML):
- Every gating, diff-hunk validation, deduplication, and thread-resolution rule
  is unit/acceptance testable locally with pytest (stdlib-only at runtime).
- Avoids shell/YAML injection hazards when handling untrusted PR payloads,
  comment text, diffs, and multiline Markdown.
- Executed from `dvc-ai-tools` via `python3 -I run_cli.py`, so consuming repos
  only need a thin ~30-line caller YAML workflow and a `REVIEW.md`.

Subcommands mapped to `.github/workflows/ai-code-review.yml`:
1. `check-changes`      (Job 1: changes, no PR checkout) — enforces fork &
                        comment authorization and checks whether any changed
                        PR files fall within `include_paths` / `exclude_paths`.
2. `prepare`            (Job 2: review, read-only token) — runs the trigger
                        gate (draft skip, prior review marker, `/review`,
                        `ai-review` label), reads `REVIEW.md` from trusted
                        `origin/<default_branch>`, builds the in-scope diff
                        and prompt, and writes handoff artifacts to `$RUNNER_TEMP`.
3. `extract-output`     (Job 2: reviewer adapters) — extracts and validates the
                        structured JSON response into `review-output.json`.
4. `publish`            (Job 3: publish, write token, zero PR checkout) —
                        filters scope, deduplicates against open bot threads,
                        moves off-hunk findings to the summary body, posts one
                        atomic PR review, resolves allowlisted verified threads,
                        and enforces `fail_on_open_findings`.
5. `check-open-threads` (Job 3: publish, skipped-review path) — fails the check
                        while unresolved bot threads remain if `review` was
                        skipped (e.g., `synchronize` with `review_on_synchronize: false`)
                        and `fail_on_open_findings` is enabled.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

from ai_review.config import RE_REVIEW_LABEL, ScopeConfig, parse_path_list
from ai_review.diff import parse_unified_diff
from ai_review.gate import (
    decide_review,
    has_trusted_completion_marker,
    select_open_bot_threads,
)
from ai_review.github_api import GhCliGitHubAdapter, GitHubPort, GitPort, SubprocessGitAdapter
from ai_review.prompt import (
    DEFAULT_REVIEW_GUIDELINES,
    build_review_prompt,
    extract_review_json,
    load_review_schema,
)
from ai_review.publisher import format_step_summary, parse_review_output, plan_publish


def write_github_output(output_path: Path, values: dict[str, str]) -> None:
    """Append key/value outputs using random multiline delimiters safe against injection."""
    delimiter = f"EOF_{secrets.token_hex(12)}"
    with output_path.open("a", encoding="utf-8") as fh:
        for key, value in values.items():
            if "\n" in value:
                fh.write(f"{key}<<{delimiter}\n{value}\n{delimiter}\n")
            else:
                fh.write(f"{key}={value}\n")


def _append_step_summary(step_summary_path: Path | None, markdown: str) -> None:
    if step_summary_path is None:
        return
    with step_summary_path.open("a", encoding="utf-8") as fh:
        fh.write(markdown)


def _extract_event_details(
    event_name: str,
    event: dict,
    repo: str,
    github: GitHubPort,
) -> dict:
    action = str(event.get("action", ""))
    default_branch = str((event.get("repository") or {}).get("default_branch", "main"))

    if event_name == "issue_comment":
        issue = event.get("issue") or {}
        is_pr_comment = "pull_request" in issue
        pr_number = int(issue["number"]) if is_pr_comment and "number" in issue else 0
        comment = event.get("comment") or {}
        comment_body = str(comment.get("body", ""))
        author_association = str(comment.get("author_association", ""))
        if not is_pr_comment:
            return {
                "action": action,
                "default_branch": default_branch,
                "pr_number": 0,
                "is_pr_comment": False,
                "is_fork": False,
                "is_draft": False,
                "head_ref": "",
                "head_sha": "",
                "base_sha": f"origin/{default_branch}",
                "label_name": "",
                "comment_body": comment_body,
                "author_association": author_association,
            }
        pr_info = github.get_pr_info(repo, pr_number)
        base_ref = str(pr_info.get("baseRefName") or default_branch)
        return {
            "action": action,
            "default_branch": default_branch,
            "pr_number": pr_number,
            "is_pr_comment": True,
            "is_fork": bool(pr_info.get("isCrossRepository", False)),
            "is_draft": bool(pr_info.get("isDraft", False)),
            "head_ref": str(pr_info.get("headRefName", "")),
            "head_sha": str(pr_info.get("headRefOid", "")),
            "base_sha": f"origin/{base_ref}",
            "label_name": "",
            "comment_body": comment_body,
            "author_association": author_association,
        }

    pr = event.get("pull_request") or {}
    head = pr.get("head") or {}
    base = pr.get("base") or {}
    head_repo = head.get("repo") or {}
    return {
        "action": action,
        "default_branch": default_branch,
        "pr_number": int(pr.get("number", 0)),
        "is_pr_comment": False,
        "is_fork": bool(head_repo.get("fork", False)),
        "is_draft": bool(pr.get("draft", False)),
        "head_ref": str(head.get("ref", "")),
        "head_sha": str(head.get("sha", "")),
        "base_sha": str(base.get("sha", f"origin/{default_branch}")),
        "label_name": str((event.get("label") or {}).get("name", "")),
        "comment_body": "",
        "author_association": "",
    }


def run_check_changes(
    *,
    event_name: str,
    event_path: Path,
    repo: str,
    include_paths: str,
    exclude_paths: str,
    github_output_path: Path,
    github: GitHubPort | None = None,
) -> int:
    """Evaluate fork/comment authorization and whether any in-scope files changed."""
    gh = github or GhCliGitHubAdapter()
    event = json.loads(event_path.read_text(encoding="utf-8"))
    info = _extract_event_details(event_name, event, repo, gh)
    scope = ScopeConfig(
        include_paths=parse_path_list(include_paths),
        exclude_paths=parse_path_list(exclude_paths),
    )

    outputs = {
        "code": "false",
        "pr_number": str(info["pr_number"]),
        "head_ref": str(info["head_ref"]),
        "head_sha": str(info["head_sha"]),
        "base_sha": str(info["base_sha"]),
        "default_branch": str(info["default_branch"]),
        "is_fork": "true" if info["is_fork"] else "false",
        "is_draft": "true" if info["is_draft"] else "false",
    }

    if info["is_fork"] or info["pr_number"] <= 0:
        write_github_output(github_output_path, outputs)
        return 0

    if event_name == "issue_comment":
        comment_decision = decide_review(
            event_name=event_name,
            action=info["action"],
            is_draft=info["is_draft"],
            is_fork=info["is_fork"],
            has_prior_review=False,
            comment_body=info["comment_body"],
            author_association=info["author_association"],
            is_pull_request_comment=info["is_pr_comment"],
        )
        if not comment_decision.should_run:
            write_github_output(github_output_path, outputs)
            return 0

    changed_files = gh.list_pr_files(repo, int(info["pr_number"]))
    in_scope = [path for path in changed_files if scope.is_in_scope(path)]
    outputs["code"] = "true" if in_scope else "false"
    write_github_output(github_output_path, outputs)
    return 0


def run_prepare(
    *,
    event_name: str,
    event_path: Path,
    repo: str,
    default_branch: str,
    base_sha: str,
    head_sha: str,
    review_file: str,
    include_paths: str,
    exclude_paths: str,
    review_on_synchronize: bool,
    resolve_threads: bool,
    fail_on_open_findings: bool,
    artifacts_dir: Path,
    github_output_path: Path,
    step_summary_path: Path | None = None,
    github: GitHubPort | None = None,
    git: GitPort | None = None,
) -> int:
    """Run trigger gate, load trusted REVIEW.md, and export prompt/diff/metadata artifacts."""
    gh = github or GhCliGitHubAdapter()
    git_client = git or SubprocessGitAdapter()
    event = json.loads(event_path.read_text(encoding="utf-8"))
    info = _extract_event_details(event_name, event, repo, gh)
    pr_number = int(info["pr_number"])
    effective_default_branch = default_branch or str(info["default_branch"])
    effective_base_sha = base_sha or str(info["base_sha"])
    effective_head_sha = head_sha or str(info["head_sha"])

    issue_comments = gh.list_issue_comments(repo, pr_number)
    pr_reviews = gh.list_pr_reviews(repo, pr_number)
    has_prior = has_trusted_completion_marker(issue_comments, pr_reviews)

    decision = decide_review(
        event_name=event_name,
        action=info["action"],
        is_draft=info["is_draft"],
        is_fork=info["is_fork"],
        has_prior_review=has_prior,
        review_on_synchronize=review_on_synchronize,
        label_name=info["label_name"],
        comment_body=info["comment_body"],
        author_association=info["author_association"],
        is_pull_request_comment=info["is_pr_comment"],
    )

    print(f"AI review gate: should_run={decision.should_run} ({decision.reason})")
    remove_label = (
        event_name == "pull_request"
        and info["action"] == "labeled"
        and info["label_name"] == RE_REVIEW_LABEL
    )
    outputs = {
        "should_run": "true" if decision.should_run else "false",
        "reason": decision.reason,
        "pr_number": str(pr_number),
        "remove_label": "true" if remove_label else "false",
        "is_re_review": "true" if decision.is_re_review else "false",
        "is_draft": "true" if info["is_draft"] else "false",
    }

    if not decision.should_run:
        _append_step_summary(
            step_summary_path,
            format_step_summary(
                repo=repo,
                pr_number=pr_number,
                status_line=f"Skipped: {decision.reason}",
            ),
        )
        write_github_output(github_output_path, outputs)
        return 0

    scope = ScopeConfig(
        include_paths=parse_path_list(include_paths),
        exclude_paths=parse_path_list(exclude_paths),
    )
    all_changed = git_client.list_changed_files(effective_base_sha, "HEAD")
    in_scope_files = [path for path in all_changed if scope.is_in_scope(path)]
    diff_text = (
        git_client.diff_range(effective_base_sha, "HEAD", in_scope_files)
        if in_scope_files
        else ""
    )

    try:
        guidelines = git_client.show_file(f"origin/{effective_default_branch}", review_file)
    except RuntimeError:
        print(
            f"Warning: {review_file} not found on origin/{effective_default_branch}; "
            "using built-in default review guidelines until merged to default branch.",
            file=sys.stderr,
        )
        guidelines = DEFAULT_REVIEW_GUIDELINES
    open_threads = (
        select_open_bot_threads(gh.fetch_review_threads(repo, pr_number))
        if decision.is_re_review
        else []
    )
    schema = load_review_schema()
    prompt = build_review_prompt(
        repo=repo,
        pr_number=pr_number,
        review_guidelines=guidelines,
        default_branch=effective_default_branch,
        in_scope_files=in_scope_files,
        diff_text=diff_text,
        is_re_review=decision.is_re_review,
        open_threads=open_threads,
        schema=schema,
    )

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    (artifacts_dir / "review-prompt.md").write_text(prompt, encoding="utf-8")
    (artifacts_dir / "review-diff.patch").write_text(diff_text, encoding="utf-8")
    (artifacts_dir / "review-output.schema.json").write_text(
        json.dumps(schema, indent=2),
        encoding="utf-8",
    )
    metadata = {
        "repo": repo,
        "pr_number": pr_number,
        "head_sha": effective_head_sha,
        "include_paths": list(scope.include_paths),
        "exclude_paths": list(scope.exclude_paths),
        "remove_label": remove_label,
        "resolve_threads": resolve_threads,
        "fail_on_open_findings": fail_on_open_findings,
    }
    (artifacts_dir / "review-metadata.json").write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )

    write_github_output(github_output_path, outputs)
    return 0


def run_extract_output(*, raw_text: str, output_path: Path) -> int:
    """Extract and validate reviewer JSON from raw adapter output text."""
    extracted = extract_review_json(raw_text)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(extracted, indent=2), encoding="utf-8")
    return 0


def run_publish(
    *,
    metadata_path: Path,
    diff_path: Path,
    review_output_path: Path,
    step_summary_path: Path | None = None,
    github: GitHubPort | None = None,
) -> int:
    """Validate review-output.json, publish ONE atomic PR review, resolve verified threads."""
    gh = github or GhCliGitHubAdapter()
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    diff_text = diff_path.read_text(encoding="utf-8") if diff_path.is_file() else ""

    try:
        raw_output = json.loads(review_output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to parse review-output.json ({review_output_path}): {exc}") from exc

    review_output = parse_review_output(raw_output)
    repo = str(metadata["repo"])
    pr_number = int(metadata["pr_number"])
    head_sha = str(metadata["head_sha"])
    scope = ScopeConfig(
        include_paths=tuple(metadata.get("include_paths") or ()),
        exclude_paths=tuple(metadata.get("exclude_paths") or ()),
    )
    resolve_threads = bool(metadata.get("resolve_threads", True))
    remove_label = bool(metadata.get("remove_label", False))
    fail_on_open = bool(metadata.get("fail_on_open_findings", False))

    diff_map = parse_unified_diff(diff_text)
    live_open_before = select_open_bot_threads(gh.fetch_review_threads(repo, pr_number))
    plan = plan_publish(
        review_output=review_output,
        scope=scope,
        diff_map=diff_map,
        open_threads=live_open_before,
        resolve_threads=resolve_threads,
    )

    gh.create_pull_request_review(
        repo,
        pr_number,
        commit_id=head_sha,
        body=plan.review_body,
        comments=list(plan.inline_comments),
    )

    for thread_id in plan.verified_resolved_thread_ids:
        gh.resolve_review_thread(thread_id)

    if remove_label:
        gh.remove_label(repo, pr_number, RE_REVIEW_LABEL)

    live_open_after = select_open_bot_threads(gh.fetch_review_threads(repo, pr_number))
    status_parts = [
        f"Posted {len(plan.inline_comments)} inline finding(s)",
        f"{len(plan.summary_only_findings)} summary-only finding(s)",
        f"resolved {len(plan.verified_resolved_thread_ids)} thread(s)",
        f"{len(live_open_after)} unresolved AI review thread(s) remaining.",
    ]
    if plan.dropped_out_of_scope:
        status_parts.append(f"Dropped {plan.dropped_out_of_scope} out-of-scope finding(s).")
    if plan.deduplicated_count:
        status_parts.append(f"Deduplicated {plan.deduplicated_count} duplicate finding(s).")
    status_line = " | ".join(status_parts)

    _append_step_summary(
        step_summary_path,
        format_step_summary(
            repo=repo,
            pr_number=pr_number,
            status_line=status_line,
            open_threads=live_open_after,
            summary_only_findings=plan.summary_only_findings,
        ),
    )

    if fail_on_open and (live_open_after or plan.summary_only_findings):
        print(
            f"AI code review check failed: {len(live_open_after)} unresolved bot thread(s) "
            f"and {len(plan.summary_only_findings)} summary-only finding(s) remain.",
            file=sys.stderr,
        )
        return 1
    return 0


def run_check_open_threads(
    *,
    repo: str,
    pr_number: int,
    fail_on_open_findings: bool,
    step_summary_path: Path | None = None,
    github: GitHubPort | None = None,
) -> int:
    """Verify whether unresolved AI review threads still block the PR when review was skipped."""
    if not fail_on_open_findings or pr_number <= 0:
        return 0
    gh = github or GhCliGitHubAdapter()
    live_open = select_open_bot_threads(gh.fetch_review_threads(repo, pr_number))
    if not live_open:
        _append_step_summary(
            step_summary_path,
            format_step_summary(
                repo=repo,
                pr_number=pr_number,
                status_line="No unresolved AI review threads remain.",
            ),
        )
        return 0

    _append_step_summary(
        step_summary_path,
        format_step_summary(
            repo=repo,
            pr_number=pr_number,
            status_line=(
                f"Blocked: {len(live_open)} unresolved AI review thread(s) remain. "
                "Resolve them or comment `/review` to re-verify after pushing fixes."
            ),
            open_threads=live_open,
        ),
    )
    print(
        f"AI code review check failed: {len(live_open)} unresolved bot thread(s) remain.",
        file=sys.stderr,
    )
    return 1


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes"}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-review", description="Reusable AI code review engine.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check-changes", help="Check fork/auth status and in-scope file changes.")

    prep = sub.add_parser("prepare", help="Run trigger gate and prepare review artifacts.")
    prep.add_argument("--artifacts-dir", required=True, type=Path)

    extract = sub.add_parser("extract-output", help="Extract validated JSON from reviewer response.")
    extract.add_argument("--output-file", required=True, type=Path)
    extract.add_argument("--input-env", default="REVIEWER_RAW_OUTPUT")
    extract.add_argument("--input-file", type=Path, default=None)

    pub = sub.add_parser("publish", help="Validate and publish atomic PR review.")
    pub.add_argument("--artifacts-dir", required=True, type=Path)

    check_open = sub.add_parser(
        "check-open-threads",
        help="Fail if unresolved AI bot threads remain when review was skipped.",
    )
    check_open.add_argument("--pr-number", required=True, type=int)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY", "")
    summary_path = Path(summary_env) if summary_env else None

    if args.command == "check-changes":
        return run_check_changes(
            event_name=os.environ["GITHUB_EVENT_NAME"],
            event_path=Path(os.environ["GITHUB_EVENT_PATH"]),
            repo=os.environ["GITHUB_REPOSITORY"],
            include_paths=os.environ.get("INPUT_INCLUDE_PATHS", ""),
            exclude_paths=os.environ.get("INPUT_EXCLUDE_PATHS", ""),
            github_output_path=Path(os.environ["GITHUB_OUTPUT"]),
        )

    if args.command == "prepare":
        return run_prepare(
            event_name=os.environ["GITHUB_EVENT_NAME"],
            event_path=Path(os.environ["GITHUB_EVENT_PATH"]),
            repo=os.environ["GITHUB_REPOSITORY"],
            default_branch=os.environ.get("DEFAULT_BRANCH", ""),
            base_sha=os.environ.get("BASE_SHA", ""),
            head_sha=os.environ.get("HEAD_SHA", ""),
            review_file=os.environ.get("INPUT_REVIEW_FILE", "REVIEW.md"),
            include_paths=os.environ.get("INPUT_INCLUDE_PATHS", ""),
            exclude_paths=os.environ.get("INPUT_EXCLUDE_PATHS", ""),
            review_on_synchronize=_env_bool("INPUT_REVIEW_ON_SYNCHRONIZE", False),
            resolve_threads=_env_bool("INPUT_RESOLVE_THREADS", True),
            fail_on_open_findings=_env_bool("INPUT_FAIL_ON_OPEN_FINDINGS", False),
            artifacts_dir=args.artifacts_dir,
            github_output_path=Path(os.environ["GITHUB_OUTPUT"]),
            step_summary_path=summary_path,
        )

    if args.command == "extract-output":
        if args.input_file is not None and args.input_file.is_file():
            raw_text = args.input_file.read_text(encoding="utf-8")
        else:
            raw_text = os.environ.get(args.input_env, "")
        return run_extract_output(raw_text=raw_text, output_path=args.output_file)

    if args.command == "publish":
        return run_publish(
            metadata_path=args.artifacts_dir / "review-metadata.json",
            diff_path=args.artifacts_dir / "review-diff.patch",
            review_output_path=args.artifacts_dir / "review-output.json",
            step_summary_path=summary_path,
        )

    if args.command == "check-open-threads":
        return run_check_open_threads(
            repo=os.environ["GITHUB_REPOSITORY"],
            pr_number=args.pr_number,
            fail_on_open_findings=_env_bool("INPUT_FAIL_ON_OPEN_FINDINGS", False),
            step_summary_path=summary_path,
        )

    return 2


if __name__ == "__main__":
    sys.exit(main())
