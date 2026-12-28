"""External GitHub and Git boundary ports plus subprocess CLI adapters."""

from __future__ import annotations

import json
import subprocess
from typing import Protocol

REVIEW_THREADS_QUERY = """
query($owner: String!, $name: String!, $pr: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $pr) {
      reviewThreads(first: 100, after: $cursor) {
        pageInfo {
          hasNextPage
          endCursor
        }
        nodes {
          id
          isResolved
          path
          line
          originalLine
          comments(first: 50) {
            nodes {
              author { __typename login }
              authorAssociation
              body
            }
          }
        }
      }
    }
  }
}
"""

RESOLVE_THREAD_MUTATION = """
mutation($threadId: ID!) {
  resolveReviewThread(input: {threadId: $threadId}) {
    thread {
      id
      isResolved
    }
  }
}
"""


class GitHubPort(Protocol):
    """Port abstracting GitHub REST/GraphQL operations for testability."""

    def get_pr_info(self, repo: str, pr_number: int) -> dict: ...

    def list_pr_files(self, repo: str, pr_number: int) -> list[str]: ...

    def get_pr_diff(self, repo: str, pr_number: int) -> str: ...

    def list_issue_comments(self, repo: str, pr_number: int) -> list[dict]: ...

    def list_pr_reviews(self, repo: str, pr_number: int) -> list[dict]: ...

    def fetch_review_threads(self, repo: str, pr_number: int) -> list[dict]: ...

    def create_pull_request_review(
        self,
        repo: str,
        pr_number: int,
        *,
        commit_id: str,
        body: str,
        comments: list[dict],
    ) -> dict: ...

    def resolve_review_thread(self, thread_id: str) -> None: ...

    def remove_label(self, repo: str, pr_number: int, label: str) -> None: ...


class GitPort(Protocol):
    """Port abstracting read-only local git commands."""

    def show_file(self, ref: str, path: str) -> str: ...

    def diff_range(self, base_ref: str, head_ref: str, paths: list[str] | None = None) -> str: ...

    def list_changed_files(self, base_ref: str, head_ref: str) -> list[str]: ...


def _run_checked(cmd: list[str], *, input_text: str | None = None, context: str) -> str:
    result = subprocess.run(
        cmd,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        details = " | ".join(
            part for part in (result.stderr.strip(), result.stdout.strip()) if part
        )
        suffix = f": {details}" if details else ""
        raise RuntimeError(f"{context} failed (exit {result.returncode}){suffix}")
    return result.stdout


def _parse_paginated_json_array(stdout: str) -> list[dict]:
    """Parse JSON from `gh api --paginate` (handles concatenated arrays across pages)."""
    text = stdout.strip()
    if not text:
        return []
    decoder = json.JSONDecoder()
    items: list[dict] = []
    idx = 0
    length = len(text)
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, next_idx = decoder.raw_decode(text, idx)
        if isinstance(obj, list):
            items.extend(obj)
        elif isinstance(obj, dict):
            items.append(obj)
        idx = next_idx
    return items


class GhCliGitHubAdapter:
    """Production GitHubPort backed by the `gh` CLI."""

    def get_pr_info(self, repo: str, pr_number: int) -> dict:
        stdout = _run_checked(
            [
                "gh",
                "pr",
                "view",
                str(pr_number),
                "--repo",
                repo,
                "--json",
                "number,headRefName,headRefOid,baseRefName,isCrossRepository,isDraft",
            ],
            context=f"fetching PR #{pr_number} metadata",
        )
        return json.loads(stdout)

    def list_pr_files(self, repo: str, pr_number: int) -> list[str]:
        stdout = _run_checked(
            ["gh", "api", f"repos/{repo}/pulls/{pr_number}/files", "--paginate"],
            context=f"listing changed files on PR #{pr_number}",
        )
        files = _parse_paginated_json_array(stdout)
        return [str(entry["filename"]) for entry in files if entry.get("filename")]

    def get_pr_diff(self, repo: str, pr_number: int) -> str:
        return _run_checked(
            ["gh", "pr", "diff", str(pr_number), "--repo", repo],
            context=f"fetching PR #{pr_number} diff",
        )

    def list_issue_comments(self, repo: str, pr_number: int) -> list[dict]:
        stdout = _run_checked(
            ["gh", "api", f"repos/{repo}/issues/{pr_number}/comments", "--paginate"],
            context=f"listing issue comments on PR #{pr_number}",
        )
        return _parse_paginated_json_array(stdout)

    def list_pr_reviews(self, repo: str, pr_number: int) -> list[dict]:
        stdout = _run_checked(
            ["gh", "api", f"repos/{repo}/pulls/{pr_number}/reviews", "--paginate"],
            context=f"listing reviews on PR #{pr_number}",
        )
        return _parse_paginated_json_array(stdout)

    def _run_graphql(self, cmd: list[str], context: str) -> dict:
        stdout = _run_checked(cmd, context=context)
        payload = json.loads(stdout or "{}")
        if payload.get("errors"):
            raise RuntimeError(f"GraphQL error while {context}: {payload['errors']}")
        return payload

    def fetch_review_threads(self, repo: str, pr_number: int) -> list[dict]:
        owner, name = repo.split("/", 1)
        threads: list[dict] = []
        cursor: str | None = None
        while True:
            cmd = [
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={REVIEW_THREADS_QUERY}",
                "-f",
                f"owner={owner}",
                "-f",
                f"name={name}",
                "-F",
                f"pr={pr_number}",
            ]
            if cursor is not None:
                cmd.extend(["-f", f"cursor={cursor}"])
            payload = self._run_graphql(cmd, f"fetching review threads for PR #{pr_number}")
            connection = (
                payload.get("data", {})
                .get("repository", {})
                .get("pullRequest", {})
                .get("reviewThreads", {})
            )
            threads.extend(connection.get("nodes") or [])
            page_info = connection.get("pageInfo") or {}
            if not page_info.get("hasNextPage") or not page_info.get("endCursor"):
                break
            cursor = str(page_info["endCursor"])
        return threads

    def create_pull_request_review(
        self,
        repo: str,
        pr_number: int,
        *,
        commit_id: str,
        body: str,
        comments: list[dict],
    ) -> dict:
        payload: dict = {
            "commit_id": commit_id,
            "body": body,
            "event": "COMMENT",
        }
        if comments:
            payload["comments"] = comments
        stdout = _run_checked(
            [
                "gh",
                "api",
                f"repos/{repo}/pulls/{pr_number}/reviews",
                "--method",
                "POST",
                "--input",
                "-",
            ],
            input_text=json.dumps(payload),
            context=f"creating atomic review on PR #{pr_number}",
        )
        return json.loads(stdout or "{}")

    def resolve_review_thread(self, thread_id: str) -> None:
        self._run_graphql(
            [
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={RESOLVE_THREAD_MUTATION}",
                "-f",
                f"threadId={thread_id}",
            ],
            f"resolving thread {thread_id}",
        )

    def remove_label(self, repo: str, pr_number: int, label: str) -> None:
        subprocess.run(
            ["gh", "pr", "edit", str(pr_number), "--repo", repo, "--remove-label", label],
            capture_output=True,
            text=True,
            check=False,
        )


class SubprocessGitAdapter:
    """Production GitPort backed by read-only `git` subprocess calls."""

    def show_file(self, ref: str, path: str) -> str:
        return _run_checked(
            ["git", "show", f"{ref}:{path}"],
            context=f"reading {path} from {ref}",
        )

    def diff_range(self, base_ref: str, head_ref: str, paths: list[str] | None = None) -> str:
        cmd = ["git", "diff", f"{base_ref}...{head_ref}"]
        if paths:
            cmd.append("--")
            cmd.extend(paths)
        return _run_checked(cmd, context=f"computing git diff {base_ref}...{head_ref}")

    def list_changed_files(self, base_ref: str, head_ref: str) -> list[str]:
        stdout = _run_checked(
            ["git", "diff", "--name-only", f"{base_ref}...{head_ref}"],
            context=f"listing changed files {base_ref}...{head_ref}",
        )
        return [line.strip() for line in stdout.splitlines() if line.strip()]
