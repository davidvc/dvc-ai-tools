"""GitHub Actions event payload parsing and runner file I/O helpers."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from pathlib import Path

from ai_review.github_api import GitHubPort


@dataclass(frozen=True)
class EventContext:
    """Normalized metadata extracted from a `pull_request` or `issue_comment` event."""

    action: str
    default_branch: str
    pr_number: int
    is_pr_comment: bool
    is_fork: bool
    is_draft: bool
    head_ref: str
    head_sha: str
    base_sha: str
    label_name: str = ""
    comment_body: str = ""
    author_association: str = ""


def write_github_output(output_path: Path, values: dict[str, str]) -> None:
    """Append key/value outputs using random multiline delimiters safe against injection."""
    delimiter = f"EOF_{secrets.token_hex(12)}"
    with output_path.open("a", encoding="utf-8") as fh:
        for key, value in values.items():
            if "\n" in value:
                fh.write(f"{key}<<{delimiter}\n{value}\n{delimiter}\n")
            else:
                fh.write(f"{key}={value}\n")


def append_step_summary(step_summary_path: Path | None, markdown: str) -> None:
    """Append Markdown to `$GITHUB_STEP_SUMMARY` when configured."""
    if step_summary_path is None:
        return
    with step_summary_path.open("a", encoding="utf-8") as fh:
        fh.write(markdown)


def extract_event_context(
    event_name: str,
    event: dict,
    repo: str,
    github: GitHubPort,
) -> EventContext:
    """Normalize a GitHub Actions event payload into an immutable `EventContext`."""
    action = str(event.get("action", ""))
    default_branch = str((event.get("repository") or {}).get("default_branch", "main"))

    if event_name == "issue_comment":
        return _extract_comment_event(action, default_branch, event, repo, github)

    pr = event.get("pull_request") or {}
    head = pr.get("head") or {}
    base = pr.get("base") or {}
    head_repo = head.get("repo") or {}
    return EventContext(
        action=action,
        default_branch=default_branch,
        pr_number=int(pr.get("number", 0)),
        is_pr_comment=False,
        is_fork=bool(head_repo.get("fork", False)),
        is_draft=bool(pr.get("draft", False)),
        head_ref=str(head.get("ref", "")),
        head_sha=str(head.get("sha", "")),
        base_sha=str(base.get("sha", f"origin/{default_branch}")),
        label_name=str((event.get("label") or {}).get("name", "")),
    )


def _extract_comment_event(
    action: str,
    default_branch: str,
    event: dict,
    repo: str,
    github: GitHubPort,
) -> EventContext:
    issue = event.get("issue") or {}
    is_pr_comment = "pull_request" in issue
    pr_number = int(issue["number"]) if is_pr_comment and "number" in issue else 0
    comment = event.get("comment") or {}
    comment_body = str(comment.get("body", ""))
    author_association = str(comment.get("author_association", ""))

    if not is_pr_comment:
        return EventContext(
            action=action,
            default_branch=default_branch,
            pr_number=0,
            is_pr_comment=False,
            is_fork=False,
            is_draft=False,
            head_ref="",
            head_sha="",
            base_sha=f"origin/{default_branch}",
            comment_body=comment_body,
            author_association=author_association,
        )

    pr_info = github.get_pr_info(repo, pr_number)
    base_ref = str(pr_info.get("baseRefName") or default_branch)
    return EventContext(
        action=action,
        default_branch=default_branch,
        pr_number=pr_number,
        is_pr_comment=True,
        is_fork=bool(pr_info.get("isCrossRepository", False)),
        is_draft=bool(pr_info.get("isDraft", False)),
        head_ref=str(pr_info.get("headRefName", "")),
        head_sha=str(pr_info.get("headRefOid", "")),
        base_sha=f"origin/{base_ref}",
        comment_body=comment_body,
        author_association=author_association,
    )
