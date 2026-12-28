"""Stage 3 (`publish` job): atomic PR review delivery, thread resolution, and open-thread gate."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ai_review.config import RE_REVIEW_LABEL, ScopeConfig
from ai_review.diff import parse_unified_diff
from ai_review.events import append_step_summary
from ai_review.gate import select_open_bot_threads
from ai_review.github_api import GhCliGitHubAdapter, GitHubPort
from ai_review.publisher import format_step_summary, parse_review_output, plan_publish


def run_publish(
    *,
    metadata_path: Path,
    diff_path: Path,
    review_output_path: Path,
    step_summary_path: Path | None = None,
    github: GitHubPort | None = None,
) -> int:
    """Validate review-output.json, publish ONE atomic PR review, and resolve verified threads."""
    gh = github or GhCliGitHubAdapter()
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    diff_text = diff_path.read_text(encoding="utf-8") if diff_path.is_file() else ""

    try:
        raw_output = json.loads(review_output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"Failed to parse review-output.json ({review_output_path}): {exc}"
        ) from exc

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

    append_step_summary(
        step_summary_path,
        format_step_summary(
            repo=repo,
            pr_number=pr_number,
            status_line=" | ".join(status_parts),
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
        append_step_summary(
            step_summary_path,
            format_step_summary(
                repo=repo,
                pr_number=pr_number,
                status_line="No unresolved AI review threads remain.",
            ),
        )
        return 0

    append_step_summary(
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
