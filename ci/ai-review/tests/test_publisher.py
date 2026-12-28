"""Acceptance tests for review publishing, deduplication, thread resolution, and CLI pipeline."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from ai_review.changes import run_check_changes
from ai_review.cli import main as cli_main
from ai_review.config import REVIEW_COMPLETED_MARKER
from ai_review.delivery import run_check_open_threads, run_publish
from ai_review.prepare import run_prepare

SAMPLE_DIFF = """\
diff --git a/backend/app/tax.py b/backend/app/tax.py
index 1111111..2222222 100644
--- a/backend/app/tax.py
+++ b/backend/app/tax.py
@@ -10,3 +10,5 @@ def compute_tax(amount):
     rate = 0.22
+    tax = amount * rate
+    return tax
diff --git a/docs/notes.md b/docs/notes.md
index 1111111..2222222 100644
--- a/docs/notes.md
+++ b/docs/notes.md
@@ -1,1 +1,2 @@
 # Notes
+Extra note
"""


@dataclass
class FakeGitHubPort:
    pr_info: dict = field(
        default_factory=lambda: {
            "number": 42,
            "headRefName": "feat/tax",
            "headRefOid": "abc123def",
            "baseRefName": "main",
            "baseRefOid": "base000",
            "isCrossRepository": False,
            "isDraft": False,
        }
    )
    issue_comments: list[dict] = field(default_factory=list)
    pr_reviews: list[dict] = field(default_factory=list)
    review_threads: list[dict] = field(default_factory=list)
    posted_reviews: list[dict] = field(default_factory=list)
    resolved_threads: list[str] = field(default_factory=list)
    removed_labels: list[tuple[int, str]] = field(default_factory=list)
    pr_diff: str = SAMPLE_DIFF
    pr_files: list[str] = field(default_factory=lambda: ["backend/app/tax.py", "docs/notes.md"])

    def get_pr_info(self, repo: str, pr_number: int) -> dict:
        return dict(self.pr_info)

    def list_pr_files(self, repo: str, pr_number: int) -> list[str]:
        return list(self.pr_files)

    def get_pr_diff(self, repo: str, pr_number: int) -> str:
        return self.pr_diff

    def list_issue_comments(self, repo: str, pr_number: int) -> list[dict]:
        return list(self.issue_comments)

    def list_pr_reviews(self, repo: str, pr_number: int) -> list[dict]:
        return list(self.pr_reviews)

    def fetch_review_threads(self, repo: str, pr_number: int) -> list[dict]:
        return list(self.review_threads)

    def create_pull_request_review(
        self,
        repo: str,
        pr_number: int,
        *,
        commit_id: str,
        body: str,
        comments: list[dict],
    ) -> dict:
        record = {
            "repo": repo,
            "pr_number": pr_number,
            "commit_id": commit_id,
            "body": body,
            "comments": comments,
        }
        self.posted_reviews.append(record)
        # Simulate GitHub turning posted inline comments into live open bot review threads
        for idx, comment in enumerate(comments, start=1):
            self.review_threads.append(
                {
                    "id": f"PRRT_new_{idx}",
                    "isResolved": False,
                    "path": comment["path"],
                    "line": comment["line"],
                    "comments": {
                        "nodes": [
                            {
                                "author": {"__typename": "Bot", "login": "github-actions"},
                                "body": comment["body"],
                            }
                        ]
                    },
                }
            )
        return {"id": 999, "html_url": f"https://github.com/{repo}/pull/{pr_number}#pullrequestreview-999"}

    def resolve_review_thread(self, thread_id: str) -> None:
        self.resolved_threads.append(thread_id)
        for thread in self.review_threads:
            if thread.get("id") == thread_id:
                thread["isResolved"] = True

    def remove_label(self, repo: str, pr_number: int, label: str) -> None:
        self.removed_labels.append((pr_number, label))


@dataclass
class FakeGitPort:
    review_md: str = "# Review Guidelines\nUse Decimal for money."
    diff_text: str = SAMPLE_DIFF
    changed_files: list[str] = field(default_factory=lambda: ["backend/app/tax.py", "docs/notes.md"])

    def show_file(self, ref: str, path: str) -> str:
        return self.review_md

    def diff_range(self, base_ref: str, head_ref: str, paths: list[str] | None = None) -> str:
        return self.diff_text

    def list_changed_files(self, base_ref: str, head_ref: str) -> list[str]:
        return list(self.changed_files)


def _read_github_output(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if "<<" in line:
            key, delimiter = line.split("<<", 1)
            i += 1
            buf: list[str] = []
            while i < len(lines) and lines[i] != delimiter:
                buf.append(lines[i])
                i += 1
            result[key] = "\n".join(buf)
        elif "=" in line:
            key, val = line.split("=", 1)
            result[key] = val
        i += 1
    return result


def test_publish_filters_scope_deduplicates_moves_off_hunk_resolves_verified_and_posts_atomic_review(
    tmp_path: Path,
) -> None:
    # Given: 2 open bot threads (one fixed, one still open and duplicated by model) + 1 human thread
    github = FakeGitHubPort(
        review_threads=[
            {
                "id": "PRRT_fixed",
                "isResolved": False,
                "path": "backend/app/tax.py",
                "line": 10,
                "comments": {
                    "nodes": [
                        {"author": {"__typename": "Bot", "login": "github-actions"}, "body": "Old bug"}
                    ]
                },
            },
            {
                "id": "PRRT_existing_dup",
                "isResolved": False,
                "path": "backend/app/tax.py",
                "line": 11,
                "comments": {
                    "nodes": [
                        {
                            "author": {"__typename": "Bot", "login": "github-actions"},
                            "body": "**[HIGH · correctness]** Float math loses precision.",
                        }
                    ]
                },
            },
            {
                "id": "PRRT_human_thread",
                "isResolved": False,
                "path": "backend/app/tax.py",
                "line": 12,
                "comments": {
                    "nodes": [
                        {"author": {"__typename": "User", "login": "davidvc"}, "body": "Human question"}
                    ]
                },
            },
        ]
    )

    metadata = {
        "repo": "davidvc/money-manager",
        "pr_number": 42,
        "head_sha": "abc123def",
        "include_paths": ["backend/"],
        "exclude_paths": ["docs/**", "**/*.md"],
        "remove_label": True,
        "resolve_threads": True,
        "fail_on_open_findings": True,
    }
    review_output = {
        "summary": "Found precision issues and verified one prior fix.",
        "findings": [
            # Valid inline finding on modified line 12
            {
                "path": "backend/app/tax.py",
                "line": 12,
                "side": "RIGHT",
                "severity": "high",
                "category": "correctness",
                "body": "Return Decimal quantized to cents.",
            },
            # Duplicate of PRRT_existing_dup (same path + line 11) -> deduplicated
            {
                "path": "backend/app/tax.py",
                "line": 11,
                "side": "RIGHT",
                "severity": "high",
                "category": "correctness",
                "body": "Float math loses precision.",
            },
            # In-scope file, but line 99 is outside diff hunk -> falls back to summary body
            {
                "path": "backend/app/tax.py",
                "line": 99,
                "side": "RIGHT",
                "severity": "medium",
                "category": "design",
                "body": "Helper at line 99 also bypasses Decimal.",
            },
            # Out-of-scope file -> dropped completely
            {
                "path": "docs/notes.md",
                "line": 2,
                "side": "RIGHT",
                "severity": "low",
                "category": "maintainability",
                "body": "Typo in markdown.",
            },
        ],
        # Includes one valid open bot thread, one human thread (must be rejected), and one nonexistent ID
        "resolved_thread_ids": ["PRRT_fixed", "PRRT_human_thread", "PRRT_fake"],
    }

    metadata_file = tmp_path / "review-metadata.json"
    diff_file = tmp_path / "review-diff.patch"
    output_file = tmp_path / "review-output.json"
    summary_file = tmp_path / "step-summary.md"

    metadata_file.write_text(json.dumps(metadata), encoding="utf-8")
    diff_file.write_text(SAMPLE_DIFF, encoding="utf-8")
    output_file.write_text(json.dumps(review_output), encoding="utf-8")

    # When: publish runs
    exit_code = run_publish(
        metadata_path=metadata_file,
        diff_path=diff_file,
        review_output_path=output_file,
        step_summary_path=summary_file,
        github=github,
    )

    # Then: ONE atomic review posted with only the 1 valid, non-duplicate, in-hunk inline comment
    assert len(github.posted_reviews) == 1
    posted = github.posted_reviews[0]
    assert posted["commit_id"] == "abc123def"
    assert len(posted["comments"]) == 1
    assert posted["comments"][0]["path"] == "backend/app/tax.py"
    assert posted["comments"][0]["line"] == 12
    assert posted["comments"][0]["side"] == "RIGHT"
    assert "Return Decimal quantized to cents." in posted["comments"][0]["body"]

    # Off-hunk in-scope finding moved into review summary body; out-of-scope dropped
    assert "Helper at line 99 also bypasses Decimal." in posted["body"]
    assert "Typo in markdown." not in posted["body"]
    assert REVIEW_COMPLETED_MARKER in posted["body"]

    # Only verified open bot thread resolved; human and fake IDs ignored
    assert github.resolved_threads == ["PRRT_fixed"]
    assert github.removed_labels == [(42, "ai-review")]

    # Because PRRT_existing_dup + newly posted thread remain unresolved and fail_on_open_findings=True
    assert exit_code == 1
    summary_md = summary_file.read_text(encoding="utf-8")
    assert "PR #42" in summary_md
    assert "unresolved" in summary_md.lower()


def test_publish_exits_zero_when_all_findings_resolved_even_with_fail_on_open_findings(
    tmp_path: Path,
) -> None:
    github = FakeGitHubPort(
        review_threads=[
            {
                "id": "PRRT_only",
                "isResolved": False,
                "path": "backend/app/tax.py",
                "line": 11,
                "comments": {
                    "nodes": [
                        {"author": {"__typename": "Bot", "login": "github-actions"}, "body": "Fix float"}
                    ]
                },
            }
        ]
    )
    metadata_file = tmp_path / "review-metadata.json"
    diff_file = tmp_path / "review-diff.patch"
    output_file = tmp_path / "review-output.json"
    summary_file = tmp_path / "step-summary.md"

    metadata_file.write_text(
        json.dumps(
            {
                "repo": "davidvc/money-manager",
                "pr_number": 42,
                "head_sha": "abc123def",
                "include_paths": ["backend/"],
                "exclude_paths": [],
                "remove_label": False,
                "resolve_threads": True,
                "fail_on_open_findings": True,
            }
        ),
        encoding="utf-8",
    )
    diff_file.write_text(SAMPLE_DIFF, encoding="utf-8")
    output_file.write_text(
        json.dumps(
            {
                "summary": "All prior findings are fixed. No remaining issues.",
                "findings": [],
                "resolved_thread_ids": ["PRRT_only"],
            }
        ),
        encoding="utf-8",
    )

    exit_code = run_publish(
        metadata_path=metadata_file,
        diff_path=diff_file,
        review_output_path=output_file,
        step_summary_path=summary_file,
        github=github,
    )

    assert exit_code == 0
    assert github.resolved_threads == ["PRRT_only"]
    assert len(github.posted_reviews) == 1
    assert github.posted_reviews[0]["comments"] == []


def test_check_open_threads_fails_while_unresolved_bot_threads_exist_and_passes_when_clear(
    tmp_path: Path,
) -> None:
    summary_file = tmp_path / "summary.md"
    github = FakeGitHubPort(
        review_threads=[
            {
                "id": "PRRT_open_1",
                "isResolved": False,
                "path": "backend/app/tax.py",
                "line": 11,
                "comments": {
                    "nodes": [
                        {"author": {"__typename": "Bot", "login": "github-actions"}, "body": "Unfixed issue"}
                    ]
                },
            }
        ]
    )

    fail_code = run_check_open_threads(
        repo="davidvc/money-manager",
        pr_number=42,
        fail_on_open_findings=True,
        step_summary_path=summary_file,
        github=github,
    )
    assert fail_code == 1
    assert "/review" in summary_file.read_text(encoding="utf-8")

    # Once resolved, check turns green
    github.resolve_review_thread("PRRT_open_1")
    pass_code = run_check_open_threads(
        repo="davidvc/money-manager",
        pr_number=42,
        fail_on_open_findings=True,
        step_summary_path=summary_file,
        github=github,
    )
    assert pass_code == 0


def test_check_changes_and_prepare_end_to_end_writes_artifacts_and_outputs(
    tmp_path: Path,
) -> None:
    event_file = tmp_path / "event.json"
    event_file.write_text(
        json.dumps(
            {
                "action": "opened",
                "repository": {"default_branch": "main"},
                "pull_request": {
                    "number": 42,
                    "draft": False,
                    "head": {"ref": "feat/tax", "sha": "abc123def", "repo": {"fork": False}},
                    "base": {"ref": "main", "sha": "base000"},
                },
            }
        ),
        encoding="utf-8",
    )
    changes_output = tmp_path / "changes-output.txt"
    prepare_output = tmp_path / "prepare-output.txt"
    summary_file = tmp_path / "step-summary.md"
    artifacts_dir = tmp_path / "artifacts"
    github = FakeGitHubPort()
    git = FakeGitPort()

    code = run_check_changes(
        event_name="pull_request",
        event_path=event_file,
        repo="davidvc/money-manager",
        include_paths="backend/\n",
        exclude_paths="docs/**\n**/*.md\n",
        github_output_path=changes_output,
        github=github,
    )
    assert code == 0
    out = _read_github_output(changes_output)
    assert out["code"] == "true"
    assert out["pr_number"] == "42"
    assert out["is_fork"] == "false"

    prep_code = run_prepare(
        event_name="pull_request",
        event_path=event_file,
        repo="davidvc/money-manager",
        default_branch="main",
        base_sha="base000",
        head_sha="abc123def",
        review_file="REVIEW.md",
        include_paths="backend/\n",
        exclude_paths="docs/**\n**/*.md\n",
        review_on_synchronize=False,
        resolve_threads=True,
        fail_on_open_findings=True,
        artifacts_dir=artifacts_dir,
        github_output_path=prepare_output,
        step_summary_path=summary_file,
        github=github,
        git=git,
    )
    assert prep_code == 0
    prep_out = _read_github_output(prepare_output)
    assert prep_out["should_run"] == "true"
    assert (artifacts_dir / "review-prompt.md").is_file()
    assert (artifacts_dir / "review-diff.patch").is_file()
    assert (artifacts_dir / "review-metadata.json").is_file()
    assert (artifacts_dir / "review-output.schema.json").is_file()
    assert "Use Decimal for money." in (artifacts_dir / "review-prompt.md").read_text(encoding="utf-8")


def test_publish_rejects_malformed_review_output_json(tmp_path: Path) -> None:
    github = FakeGitHubPort()
    metadata_file = tmp_path / "review-metadata.json"
    diff_file = tmp_path / "review-diff.patch"
    output_file = tmp_path / "review-output.json"

    metadata_file.write_text(
        json.dumps(
            {
                "repo": "davidvc/money-manager",
                "pr_number": 42,
                "head_sha": "abc123def",
                "include_paths": [],
                "exclude_paths": [],
                "remove_label": False,
                "resolve_threads": True,
                "fail_on_open_findings": False,
            }
        ),
        encoding="utf-8",
    )
    diff_file.write_text(SAMPLE_DIFF, encoding="utf-8")
    output_file.write_text("{not-json", encoding="utf-8")

    with pytest.raises(ValueError, match="review-output.json"):
        run_publish(
            metadata_path=metadata_file,
            diff_path=diff_file,
            review_output_path=output_file,
            step_summary_path=None,
            github=github,
        )
    assert github.posted_reviews == []


def test_prepare_falls_back_to_builtin_guidelines_when_review_md_missing_on_default_branch(
    tmp_path: Path,
) -> None:
    class MissingReviewMdGitPort(FakeGitPort):
        def show_file(self, ref: str, path: str) -> str:
            raise RuntimeError(f"path '{path}' not in '{ref}'")

    event_file = tmp_path / "event.json"
    event_file.write_text(
        json.dumps(
            {
                "action": "opened",
                "repository": {"default_branch": "main"},
                "pull_request": {
                    "number": 42,
                    "draft": False,
                    "head": {"ref": "feat/onboarding", "sha": "abc123def", "repo": {"fork": False}},
                    "base": {"ref": "main", "sha": "base000"},
                },
            }
        ),
        encoding="utf-8",
    )
    prepare_output = tmp_path / "prepare-output.txt"
    artifacts_dir = tmp_path / "artifacts"

    code = run_prepare(
        event_name="pull_request",
        event_path=event_file,
        repo="davidvc/money-manager",
        default_branch="main",
        base_sha="base000",
        head_sha="abc123def",
        review_file="REVIEW.md",
        include_paths="backend/\n",
        exclude_paths="docs/**\n",
        review_on_synchronize=False,
        resolve_threads=True,
        fail_on_open_findings=False,
        artifacts_dir=artifacts_dir,
        github_output_path=prepare_output,
        github=FakeGitHubPort(),
        git=MissingReviewMdGitPort(),
    )

    assert code == 0
    prompt_text = (artifacts_dir / "review-prompt.md").read_text(encoding="utf-8")
    assert "Security" in prompt_text
    assert "Correctness" in prompt_text


def test_check_changes_uses_github_pr_files_without_local_git_checkout(tmp_path: Path) -> None:
    event_file = tmp_path / "comment-event.json"
    event_file.write_text(
        json.dumps(
            {
                "action": "created",
                "repository": {"default_branch": "main"},
                "issue": {"number": 42, "pull_request": {"url": "https://api.github.com/..."}},
                "comment": {"body": "Please /review", "author_association": "OWNER"},
            }
        ),
        encoding="utf-8",
    )
    output_file = tmp_path / "out.txt"
    github = FakeGitHubPort(pr_files=["docs/guide.md"])

    code = run_check_changes(
        event_name="issue_comment",
        event_path=event_file,
        repo="davidvc/money-manager",
        include_paths="backend/\n",
        exclude_paths="docs/**\n**/*.md\n",
        github_output_path=output_file,
        github=github,
    )

    assert code == 0
    out = _read_github_output(output_file)
    assert out["code"] == "false"
    assert out["pr_number"] == "42"
    assert out["head_sha"] == "abc123def"

    output_file_2 = tmp_path / "out2.txt"
    github_code = FakeGitHubPort(pr_files=["backend/app/tax.py"])
    code_2 = run_check_changes(
        event_name="issue_comment",
        event_path=event_file,
        repo="davidvc/money-manager",
        include_paths="backend/\n",
        exclude_paths="docs/**\n**/*.md\n",
        github_output_path=output_file_2,
        github=github_code,
    )
    assert code_2 == 0
    assert _read_github_output(output_file_2)["code"] == "true"


def test_cli_extract_output_subcommand_writes_validated_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_file = tmp_path / "review-output.json"
    monkeypatch.setenv(
        "REVIEWER_RAW_OUTPUT",
        '```json\n{"summary": "Looks good.", "findings": [], "resolved_thread_ids": []}\n```',
    )

    exit_code = cli_main(["extract-output", "--output-file", str(out_file)])

    assert exit_code == 0
    assert json.loads(out_file.read_text(encoding="utf-8")) == {
        "summary": "Looks good.",
        "findings": [],
        "resolved_thread_ids": [],
    }

