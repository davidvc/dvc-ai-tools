"""Stage 1 (`changes` job): fork/auth validation and in-scope file detection."""

from __future__ import annotations

import json
from pathlib import Path

from ai_review.config import ScopeConfig, parse_path_list
from ai_review.events import extract_event_context, write_github_output
from ai_review.gate import decide_review
from ai_review.github_api import GhCliGitHubAdapter, GitHubPort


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
    """Evaluate fork/comment authorization and whether any in-scope PR files changed."""
    gh = github or GhCliGitHubAdapter()
    event = json.loads(event_path.read_text(encoding="utf-8"))
    ctx = extract_event_context(event_name, event, repo, gh)
    scope = ScopeConfig(
        include_paths=parse_path_list(include_paths),
        exclude_paths=parse_path_list(exclude_paths),
    )

    outputs = {
        "code": "false",
        "pr_number": str(ctx.pr_number),
        "head_ref": ctx.head_ref,
        "head_sha": ctx.head_sha,
        "base_sha": ctx.base_sha,
        "default_branch": ctx.default_branch,
        "is_fork": "true" if ctx.is_fork else "false",
        "is_draft": "true" if ctx.is_draft else "false",
    }

    if ctx.is_fork or ctx.pr_number <= 0:
        write_github_output(github_output_path, outputs)
        return 0

    if event_name == "issue_comment":
        decision = decide_review(
            event_name=event_name,
            action=ctx.action,
            is_draft=ctx.is_draft,
            is_fork=ctx.is_fork,
            has_prior_review=False,
            comment_body=ctx.comment_body,
            author_association=ctx.author_association,
            is_pull_request_comment=ctx.is_pr_comment,
        )
        if not decision.should_run:
            write_github_output(github_output_path, outputs)
            return 0

    changed_files = gh.list_pr_files(repo, ctx.pr_number)
    in_scope = [path for path in changed_files if scope.is_in_scope(path)]
    outputs["code"] = "true" if in_scope else "false"
    write_github_output(github_output_path, outputs)
    return 0
