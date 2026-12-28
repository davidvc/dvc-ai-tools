"""Unified diff parser for validating PR inline review comment locations."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ai_review.config import normalize_repo_path

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class FileDiffHunks:
    """Valid diff hunk line numbers on the RIGHT (new) and LEFT (old) sides of a file."""

    path: str
    right_lines: frozenset[int]
    left_lines: frozenset[int]


class DiffMap:
    """Lookup map of valid inline comment lines per file parsed from a unified diff."""

    def __init__(self, files: dict[str, FileDiffHunks]) -> None:
        self._files = dict(files)

    def changed_files(self) -> list[str]:
        return list(self._files.keys())

    def get(self, path: str) -> FileDiffHunks | None:
        return self._files.get(normalize_repo_path(path))

    def is_valid_comment_location(self, path: str, line: int, side: str = "RIGHT") -> bool:
        entry = self.get(path)
        if entry is None:
            return False
        if side.upper() == "LEFT":
            return line in entry.left_lines
        return line in entry.right_lines


def _strip_diff_path(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith('"') and cleaned.endswith('"'):
        cleaned = cleaned[1:-1]
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return normalize_repo_path(cleaned)


def parse_unified_diff(diff_text: str) -> DiffMap:
    """Parse a standard `git diff` unified patch into valid RIGHT and LEFT line sets."""
    file_right: dict[str, set[int]] = {}
    file_left: dict[str, set[int]] = {}
    current_path: str | None = None
    old_line = 0
    new_line = 0
    in_hunk = False

    for line in diff_text.splitlines():
        header = _DIFF_HEADER_RE.match(line)
        if header:
            current_path = _strip_diff_path(header.group(2))
            file_right.setdefault(current_path, set())
            file_left.setdefault(current_path, set())
            in_hunk = False
            continue

        if line.startswith("+++ "):
            target = line[4:].strip()
            if target != "/dev/null":
                new_path = _strip_diff_path(target)
                if current_path and current_path != new_path:
                    file_right[new_path] = file_right.pop(current_path, set())
                    file_left[new_path] = file_left.pop(current_path, set())
                current_path = new_path
                file_right.setdefault(current_path, set())
                file_left.setdefault(current_path, set())
            in_hunk = False
            continue

        if line.startswith("--- "):
            in_hunk = False
            continue

        hunk = _HUNK_HEADER_RE.match(line)
        if hunk and current_path is not None:
            old_line = int(hunk.group(1))
            new_line = int(hunk.group(3))
            in_hunk = True
            continue

        if not in_hunk or current_path is None:
            continue

        if line.startswith("+") and not line.startswith("+++"):
            file_right[current_path].add(new_line)
            new_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            file_left[current_path].add(old_line)
            old_line += 1
        elif line.startswith(" "):
            file_left[current_path].add(old_line)
            file_right[current_path].add(new_line)
            old_line += 1
            new_line += 1
        elif line.startswith("\\ No newline"):
            continue
        else:
            in_hunk = False

    result = {
        path: FileDiffHunks(
            path=path,
            right_lines=frozenset(file_right[path]),
            left_lines=frozenset(file_left[path]),
        )
        for path in file_right
    }
    return DiffMap(result)
