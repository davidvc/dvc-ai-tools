"""Configuration constants, path scope matching, and bot identity helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

REVIEW_COMPLETED_MARKER = "<!-- ai-code-review:completed -->"
RE_REVIEW_LABEL = "ai-review"
RE_REVIEW_COMMAND_RE = re.compile(r"(^|\s)/review(\s|$)")
ALLOWED_COMMENT_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})

# GitHub GraphQL returns Bot logins without "[bot]" (e.g. "github-actions"),
# while REST returns them with "[bot]" (e.g. "github-actions[bot]").
DEFAULT_TRUSTED_BOT_LOGINS = frozenset({"github-actions", "github-actions[bot]"})


def normalize_repo_path(path: str) -> str:
    """Normalize a repository-relative POSIX path."""
    cleaned = path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def parse_path_list(raw: str) -> tuple[str, ...]:
    """Parse newline- or comma-separated pathspecs into a clean tuple."""
    items: list[str] = []
    for line in raw.splitlines():
        for part in line.split(","):
            entry = part.strip()
            if entry:
                items.append(entry)
    return tuple(items)


@lru_cache(maxsize=256)
def _compile_glob_pattern(pattern: str) -> re.Pattern[str]:
    """Compile a git-style glob pattern (supporting `*`, `?`, `**`, and dir prefixes)."""
    normalized = normalize_repo_path(pattern)
    if normalized.endswith("/"):
        return re.compile(r"^" + re.escape(normalized) + r".+$")

    # Convert glob tokens to regex cleanly without catastrophic backtracking
    regex_parts: list[str] = ["^"]
    idx = 0
    length = len(normalized)
    while idx < length:
        if normalized[idx : idx + 3] == "**/":
            regex_parts.append(r"(?:.*/)?")
            idx += 3
        elif normalized[idx : idx + 2] == "**":
            regex_parts.append(r".*")
            idx += 2
        elif normalized[idx] == "*":
            regex_parts.append(r"[^/]*")
            idx += 1
        elif normalized[idx] == "?":
            regex_parts.append(r"[^/]")
            idx += 1
        else:
            regex_parts.append(re.escape(normalized[idx]))
            idx += 1
    regex_parts.append("$")
    return re.compile("".join(regex_parts))


def matches_any_pattern(path: str, patterns: tuple[str, ...]) -> bool:
    """Return True if a normalized POSIX path matches any git-style pattern."""
    normalized = normalize_repo_path(path)
    if not normalized:
        return False
    for pattern in patterns:
        if _compile_glob_pattern(pattern).match(normalized):
            return True
    return False


@dataclass(frozen=True)
class ScopeConfig:
    """Include/exclude path scope for triggering and filtering AI code reviews."""

    include_paths: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()

    def is_in_scope(self, path: str) -> bool:
        normalized = normalize_repo_path(path)
        if not normalized:
            return False
        if self.exclude_paths and matches_any_pattern(normalized, self.exclude_paths):
            return False
        if not self.include_paths:
            return True
        return matches_any_pattern(normalized, self.include_paths)


def is_trusted_bot_login(
    login: str,
    allowed_logins: frozenset[str] = DEFAULT_TRUSTED_BOT_LOGINS,
) -> bool:
    """Return True if a REST login belongs to a trusted workflow bot."""
    return login.strip() in allowed_logins


def is_trusted_graphql_bot(
    author: dict | None,
    allowed_logins: frozenset[str] = DEFAULT_TRUSTED_BOT_LOGINS,
) -> bool:
    """Return True if a GraphQL author object represents a trusted workflow bot."""
    if not author:
        return False
    typename = str(author.get("__typename", ""))
    login = str(author.get("login", ""))
    if typename and typename != "Bot":
        return False
    return login in allowed_logins
