"""Event gating, completion-marker verification, and open bot-thread selection."""

from __future__ import annotations

from dataclasses import dataclass

from ai_review.config import (
    ALLOWED_COMMENT_ASSOCIATIONS,
    DEFAULT_TRUSTED_BOT_LOGINS,
    RE_REVIEW_COMMAND_RE,
    RE_REVIEW_LABEL,
    REVIEW_COMPLETED_MARKER,
    is_trusted_bot_login,
    is_trusted_graphql_bot,
)


@dataclass(frozen=True)
class ThreadReply:
    author: str
    body: str


@dataclass(frozen=True)
class OpenReviewThread:
    thread_id: str
    path: str
    line: int | None
    body: str
    replies: tuple[ThreadReply, ...] = ()


@dataclass(frozen=True)
class ReviewDecision:
    should_run: bool
    reason: str
    is_re_review: bool = False


def decide_review(
    *,
    event_name: str,
    action: str,
    is_draft: bool,
    is_fork: bool,
    has_prior_review: bool,
    review_on_synchronize: bool = False,
    label_name: str = "",
    comment_body: str = "",
    author_association: str = "",
    is_pull_request_comment: bool = False,
) -> ReviewDecision:
    """Decide whether to invoke the AI reviewer on a GitHub Actions event."""
    if is_fork:
        return ReviewDecision(False, "Pull request is from a fork; skipping for security.")

    if event_name == "issue_comment":
        if not is_pull_request_comment:
            return ReviewDecision(False, "Comment is not on a pull request.")
        if author_association.upper() not in ALLOWED_COMMENT_ASSOCIATIONS:
            return ReviewDecision(
                False,
                f"Comment author association '{author_association}' is not authorized.",
            )
        if not RE_REVIEW_COMMAND_RE.search(comment_body):
            return ReviewDecision(False, "Comment does not request /review.")
        return ReviewDecision(
            True,
            "Explicit /review command on pull request.",
            is_re_review=has_prior_review,
        )

    if event_name != "pull_request":
        return ReviewDecision(False, f"Unsupported event '{event_name}'.")

    if is_draft:
        return ReviewDecision(False, "Pull request is a draft; skipping review until ready.")

    if action == "labeled":
        if label_name == RE_REVIEW_LABEL:
            return ReviewDecision(
                True,
                f"Explicit '{RE_REVIEW_LABEL}' label added.",
                is_re_review=has_prior_review,
            )
        return ReviewDecision(False, f"Label '{label_name}' does not request review.")

    if action in {"opened", "ready_for_review", "reopened"}:
        return ReviewDecision(True, f"Pull request {action}.", is_re_review=has_prior_review)

    if action == "synchronize":
        if review_on_synchronize:
            return ReviewDecision(
                True,
                "Pull request synchronized with review_on_synchronize enabled.",
                is_re_review=has_prior_review,
            )
        if has_prior_review:
            return ReviewDecision(
                False,
                "Already reviewed on an earlier commit; skipping push re-review "
                "(comment /review or add the ai-review label to run again).",
            )
        return ReviewDecision(True, "No completed AI review on this PR yet; running review.")

    return ReviewDecision(False, f"Pull request action '{action}' does not trigger review.")


def has_trusted_completion_marker(
    issue_comments: list[dict],
    pr_reviews: list[dict] | None = None,
    trusted_logins: frozenset[str] = DEFAULT_TRUSTED_BOT_LOGINS,
) -> bool:
    """Return True only when a trusted workflow bot posted the completion marker."""
    for entry in (*issue_comments, *(pr_reviews or ())):
        login = str((entry.get("user") or {}).get("login", ""))
        body = str(entry.get("body", ""))
        if is_trusted_bot_login(login, trusted_logins) and REVIEW_COMPLETED_MARKER in body:
            return True
    return False


def _is_trusted_reply(
    reply: dict,
    trusted_bot_logins: frozenset[str] = DEFAULT_TRUSTED_BOT_LOGINS,
) -> bool:
    association = str(reply.get("authorAssociation", "")).upper()
    if association in ALLOWED_COMMENT_ASSOCIATIONS:
        return True
    return is_trusted_graphql_bot(reply.get("author"), trusted_bot_logins)


def select_open_bot_threads(
    threads: list[dict],
    trusted_bot_logins: frozenset[str] = DEFAULT_TRUSTED_BOT_LOGINS,
) -> list[OpenReviewThread]:
    """Return unresolved review threads originally opened by the trusted reviewer bot."""
    selected: list[OpenReviewThread] = []
    for thread in threads:
        if thread.get("isResolved"):
            continue
        nodes = (thread.get("comments") or {}).get("nodes") or []
        if not nodes or not is_trusted_graphql_bot(nodes[0].get("author"), trusted_bot_logins):
            continue
        thread_id = str(thread.get("id", "")).strip()
        if not thread_id:
            continue
        replies = tuple(
            ThreadReply(
                author=str((reply.get("author") or {}).get("login", "unknown")),
                body=str(reply.get("body", "")).strip(),
            )
            for reply in nodes[1:]
            if _is_trusted_reply(reply, trusted_bot_logins) and str(reply.get("body", "")).strip()
        )
        line = thread.get("line") if thread.get("line") is not None else thread.get("originalLine")
        selected.append(
            OpenReviewThread(
                thread_id=thread_id,
                path=str(thread.get("path", "<unknown>")),
                line=line,
                body=str(nodes[0].get("body", "")).strip(),
                replies=replies,
            )
        )
    return selected
