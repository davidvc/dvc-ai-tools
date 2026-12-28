"""Stage 2 (`review` job): trigger gate, trusted REVIEW.md loading, and artifact export."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ai_review.config import RE_REVIEW_LABEL, ScopeConfig, parse_path_list
from ai_review.events import append_step_summary, extract_event_context, write_github_output
from ai_review.gate import (
    decide_review,
    has_trusted_completion_marker,
    select_open_bot_threads,
)
from ai_review.github_api import GhCliGitHubAdapter, GitHubPort, GitPort, SubprocessGitAdapter
from ai_review.prompt import (
    DEFAULT_REVIEW_GUIDELINES,
    build_review_prompt,
    load_review_schema,
)
from ai_review.publisher import format_step_summary


def _load_trusted_guidelines(git_client: GitPort, default_branch: str, review_file: str) -> str:
    try:
        return git_client.show_file(f"origin/{default_branch}", review_file)
    except RuntimeError:
        print(
            f"Warning: {review_file} not found on origin/{default_branch}; "
            "using built-in default review guidelines until merged to default branch.",
            file=sys.stderr,
        )
        return DEFAULT_REVIEW_GUIDELINES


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
    """Evaluate trigger gate, load trusted REVIEW.md, and export prompt/diff/metadata artifacts."""
    gh = github or GhCliGitHubAdapter()
    git_client = git or SubprocessGitAdapter()
    event = json.loads(event_path.read_text(encoding="utf-8"))
    ctx = extract_event_context(event_name, event, repo, gh)
    effective_default_branch = default_branch or ctx.default_branch
    effective_base_sha = base_sha or ctx.base_sha
    effective_head_sha = head_sha or ctx.head_sha

    has_prior = has_trusted_completion_marker(
        gh.list_issue_comments(repo, ctx.pr_number),
        gh.list_pr_reviews(repo, ctx.pr_number),
    )
    decision = decide_review(
        event_name=event_name,
        action=ctx.action,
        is_draft=ctx.is_draft,
        is_fork=ctx.is_fork,
        has_prior_review=has_prior,
        review_on_synchronize=review_on_synchronize,
        label_name=ctx.label_name,
        comment_body=ctx.comment_body,
        author_association=ctx.author_association,
        is_pull_request_comment=ctx.is_pr_comment,
    )

    print(f"AI review gate: should_run={decision.should_run} ({decision.reason})")
    remove_label = (
        event_name == "pull_request"
        and ctx.action == "labeled"
        and ctx.label_name == RE_REVIEW_LABEL
    )
    outputs = {
        "should_run": "true" if decision.should_run else "false",
        "reason": decision.reason,
        "pr_number": str(ctx.pr_number),
        "remove_label": "true" if remove_label else "false",
        "is_re_review": "true" if decision.is_re_review else "false",
        "is_draft": "true" if ctx.is_draft else "false",
    }

    if not decision.should_run:
        append_step_summary(
            step_summary_path,
            format_step_summary(
                repo=repo,
                pr_number=ctx.pr_number,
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

    guidelines = _load_trusted_guidelines(git_client, effective_default_branch, review_file)
    open_threads = (
        select_open_bot_threads(gh.fetch_review_threads(repo, ctx.pr_number))
        if decision.is_re_review
        else []
    )
    schema = load_review_schema()
    prompt = build_review_prompt(
        repo=repo,
        pr_number=ctx.pr_number,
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
        "pr_number": ctx.pr_number,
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
