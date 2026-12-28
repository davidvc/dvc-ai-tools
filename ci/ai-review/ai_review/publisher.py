"""Validation, deduplication, atomic PR review publishing, and thread resolution."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

from ai_review.config import REVIEW_COMPLETED_MARKER, ScopeConfig, normalize_repo_path
from ai_review.diff import DiffMap
from ai_review.gate import OpenReviewThread

RE_REVIEW_HINT = (
    "> After pushing fixes, comment `/review` or add the `ai-review` label "
    "to re-run the review and automatically resolve verified threads."
)
_VALID_SIDES = frozenset({"RIGHT", "LEFT"})
_VALID_SEVERITIES = frozenset({"critical", "high", "medium", "low"})
_VALID_CATEGORIES = frozenset({"security", "correctness", "design", "testing", "maintainability"})
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    side: str
    severity: str
    category: str
    body: str


@dataclass(frozen=True)
class ReviewOutput:
    summary: str
    findings: tuple[Finding, ...]
    resolved_thread_ids: tuple[str, ...]


@dataclass(frozen=True)
class PublishPlan:
    review_body: str
    inline_comments: tuple[dict, ...]
    summary_only_findings: tuple[Finding, ...]
    dropped_out_of_scope: int
    deduplicated_count: int
    verified_resolved_thread_ids: tuple[str, ...]


def parse_review_output(raw: object) -> ReviewOutput:
    """Validate and normalize parsed review-output.json data."""
    if not isinstance(raw, dict):
        raise ValueError("review-output.json must contain a JSON object.")
    summary = raw.get("summary")
    if not isinstance(summary, str):
        raise ValueError("review-output.json is missing a string 'summary' field.")
    raw_findings = raw.get("findings")
    if not isinstance(raw_findings, list):
        raise ValueError("review-output.json is missing a list 'findings' field.")

    findings: list[Finding] = []
    for item in raw_findings:
        if not isinstance(item, dict):
            continue
        path = normalize_repo_path(str(item.get("path", "")))
        line = item.get("line")
        body = str(item.get("body", "")).strip()
        if not path or not isinstance(line, int) or isinstance(line, bool) or line < 1 or not body:
            continue
        side = str(item.get("side", "RIGHT")).upper()
        if side not in _VALID_SIDES:
            side = "RIGHT"
        severity = str(item.get("severity", "medium")).lower()
        if severity not in _VALID_SEVERITIES:
            severity = "medium"
        category = str(item.get("category", "correctness")).lower()
        if category not in _VALID_CATEGORIES:
            category = "correctness"
        findings.append(
            Finding(
                path=path,
                line=line,
                side=side,
                severity=severity,
                category=category,
                body=body,
            )
        )

    raw_resolved = raw.get("resolved_thread_ids") or []
    resolved_ids = tuple(
        item.strip() for item in raw_resolved if isinstance(item, str) and item.strip()
    )
    return ReviewOutput(
        summary=summary.strip(),
        findings=tuple(findings),
        resolved_thread_ids=resolved_ids,
    )


def _normalize_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip().lower()


def _is_duplicate_of_open_thread(finding: Finding, open_threads: list[OpenReviewThread]) -> bool:
    norm_body = _normalize_text(finding.body)
    for thread in open_threads:
        if normalize_repo_path(thread.path) != finding.path:
            continue
        if thread.line is not None and thread.line == finding.line:
            return True
        if norm_body and norm_body in _normalize_text(thread.body):
            return True
    return False


def _format_inline_body(finding: Finding) -> str:
    badge = f"**[{finding.severity.upper()} · {finding.category}]**"
    return f"{badge} {finding.body}"


def _filter_allowed_thread_ids(
    requested: tuple[str, ...],
    open_threads: list[OpenReviewThread],
) -> tuple[str, ...]:
    allowed_ids = {thread.thread_id for thread in open_threads}
    validated: list[str] = []
    seen: set[str] = set()
    for thread_id in requested:
        if thread_id not in allowed_ids:
            print(
                f"Warning: ignoring unverified or non-bot thread_id '{thread_id}'.",
                file=sys.stderr,
            )
            continue
        if thread_id not in seen:
            seen.add(thread_id)
            validated.append(thread_id)
    return tuple(validated)


def _build_review_body(
    *,
    summary: str,
    inline_count: int,
    summary_only: list[Finding],
    resolved_count: int,
    has_any_open_after_publish: bool,
) -> str:
    lines = ["## AI Code Review", ""]
    if summary:
        lines.append(summary)
    elif inline_count == 0 and not summary_only:
        lines.append("No actionable issues found in the in-scope changes.")
    else:
        lines.append(f"Found {inline_count + len(summary_only)} finding(s).")

    if summary_only:
        lines.extend(["", "### Additional Findings (Outside Modified Diff Hunks)", ""])
        for finding in summary_only:
            lines.append(
                f"- `{finding.path}:{finding.line}` — {_format_inline_body(finding)}"
            )

    if resolved_count > 0:
        lines.extend(["", f"Resolved {resolved_count} verified prior thread(s)."])

    if has_any_open_after_publish or inline_count > 0 or summary_only:
        lines.extend(["", RE_REVIEW_HINT])

    lines.extend(["", REVIEW_COMPLETED_MARKER])
    return "\n".join(lines)


def plan_publish(
    *,
    review_output: ReviewOutput,
    scope: ScopeConfig,
    diff_map: DiffMap,
    open_threads: list[OpenReviewThread],
    resolve_threads: bool,
) -> PublishPlan:
    """Filter, deduplicate, place comments, and validate thread resolutions deterministically."""
    verified_resolved = (
        _filter_allowed_thread_ids(review_output.resolved_thread_ids, open_threads)
        if resolve_threads
        else ()
    )
    remaining_existing = [
        t for t in open_threads if t.thread_id not in set(verified_resolved)
    ]

    inline_comments: list[dict] = []
    summary_only: list[Finding] = []
    dropped_out_of_scope = 0
    deduplicated_count = 0
    seen_inline_keys: set[tuple[str, int, str, str]] = set()

    for finding in review_output.findings:
        if not scope.is_in_scope(finding.path):
            dropped_out_of_scope += 1
            continue
        if _is_duplicate_of_open_thread(finding, remaining_existing):
            deduplicated_count += 1
            continue

        dedupe_key = (finding.path, finding.line, finding.side, _normalize_text(finding.body))
        if dedupe_key in seen_inline_keys:
            deduplicated_count += 1
            continue
        seen_inline_keys.add(dedupe_key)

        if diff_map.is_valid_comment_location(finding.path, finding.line, finding.side):
            inline_comments.append(
                {
                    "path": finding.path,
                    "line": finding.line,
                    "side": finding.side,
                    "body": _format_inline_body(finding),
                }
            )
        else:
            summary_only.append(finding)

    has_open_after = bool(remaining_existing or inline_comments or summary_only)
    review_body = _build_review_body(
        summary=review_output.summary,
        inline_count=len(inline_comments),
        summary_only=summary_only,
        resolved_count=len(verified_resolved),
        has_any_open_after_publish=has_open_after,
    )

    return PublishPlan(
        review_body=review_body,
        inline_comments=tuple(inline_comments),
        summary_only_findings=tuple(summary_only),
        dropped_out_of_scope=dropped_out_of_scope,
        deduplicated_count=deduplicated_count,
        verified_resolved_thread_ids=verified_resolved,
    )


def format_step_summary(
    *,
    repo: str,
    pr_number: int,
    status_line: str,
    open_threads: list[OpenReviewThread] | None = None,
    summary_only_findings: tuple[Finding, ...] = (),
) -> str:
    """Format a concise GitHub Actions job summary with clickable links."""
    pr_url = f"https://github.com/{repo}/pull/{pr_number}"
    lines = [f"### AI Code Review — [PR #{pr_number}]({pr_url})", "", status_line]
    if open_threads:
        lines.extend(["", f"**Unresolved AI review threads ({len(open_threads)}):**"])
        for thread in open_threads:
            loc = f"{thread.path}:{thread.line}" if thread.line is not None else thread.path
            first_line = thread.body.strip().splitlines()[0] if thread.body.strip() else ""
            snippet = first_line[:120] + ("…" if len(first_line) > 120 else "")
            lines.append(f"- `{loc}` — {snippet}")
    if summary_only_findings:
        lines.extend(["", f"**Summary-only findings ({len(summary_only_findings)}):**"])
        for finding in summary_only_findings:
            first_line = finding.body.strip().splitlines()[0]
            snippet = first_line[:120] + ("…" if len(first_line) > 120 else "")
            lines.append(f"- `{finding.path}:{finding.line}` — {snippet}")
    if open_threads or summary_only_findings:
        lines.extend(["", RE_REVIEW_HINT])
    return "\n".join(lines) + "\n"
