"""Acceptance tests for scripts/init-ai-review.sh."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
INSTALLER = REPO_ROOT / "scripts" / "init-ai-review.sh"
RUNNER_SETUP = REPO_ROOT / "scripts" / "setup-agy-runner.sh"


def test_installer_scaffolds_caller_workflow_and_review_md_and_refuses_overwrite_without_force(
    tmp_path: Path,
) -> None:
    target = tmp_path / "sample-repo"
    target.mkdir()

    result = subprocess.run(
        [
            "bash",
            str(INSTALLER),
            str(target),
            "--tool",
            "gemini",
            "--include",
            "backend/,frontend/,.github/workflows/",
            "--exclude",
            "docs/**,**/*.md",
            "--fail-on-open-findings",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    workflow = (target / ".github" / "workflows" / "ai-code-review.yml").read_text(encoding="utf-8")
    review_md = (target / "REVIEW.md").read_text(encoding="utf-8")

    assert "uses: davidvc/dvc-ai-tools/.github/workflows/ai-code-review.yml@v1" in workflow
    assert "contents: read" in workflow
    assert "contents: write" not in workflow
    reusable_workflow = (REPO_ROOT / ".github" / "workflows" / "ai-code-review.yml").read_text(encoding="utf-8")
    assert "contents: write" not in reusable_workflow
    assert "reviewer_tool: gemini" in workflow
    assert "backend/" in workflow
    assert "frontend/" in workflow
    assert "fail_on_open_findings: true" in workflow
    assert "review_on_synchronize: false" in workflow
    assert "gemini_api_key: ${{ secrets.GEMINI_API_KEY }}" in workflow
    assert "# Code Review Guidelines" in review_md

    # Second run without --force refuses to overwrite workflow
    second = subprocess.run(
        ["bash", str(INSTALLER), str(target), "--tool", "claude"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode != 0
    assert "Refusing to overwrite" in second.stderr

    # With --force it overwrites workflow while keeping existing REVIEW.md
    (target / "REVIEW.md").write_text("# Custom Review Rules\n", encoding="utf-8")
    third = subprocess.run(
        ["bash", str(INSTALLER), str(target), "--tool", "claude", "--force"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert third.returncode == 0, third.stderr
    updated_workflow = (target / ".github" / "workflows" / "ai-code-review.yml").read_text(encoding="utf-8")
    assert "reviewer_tool: claude" in updated_workflow
    assert "claude_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}" in updated_workflow
    assert (target / "REVIEW.md").read_text(encoding="utf-8") == "# Custom Review Rules\n"


def test_installer_scaffolds_agy_self_hosted_workflow_without_api_secrets(tmp_path: Path) -> None:
    target = tmp_path / "agy-repo"
    target.mkdir()

    result = subprocess.run(
        [
            "bash",
            str(INSTALLER),
            str(target),
            "--tool",
            "agy",
            "--review-runs-on",
            '["self-hosted","macOS","agy"]',
            "--include",
            "backend/,frontend/",
            "--fail-on-open-findings",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    workflow = (target / ".github" / "workflows" / "ai-code-review.yml").read_text(encoding="utf-8")
    active_lines = [line for line in workflow.splitlines() if not line.lstrip().startswith("#")]
    active_text = "\n".join(active_lines)
    assert "reviewer_tool: agy" in active_text
    assert 'review_runs_on: \'["self-hosted","macOS","agy"]\'' in active_text
    assert "fail_on_open_findings: true" in active_text
    assert "secrets:" not in active_text


def test_setup_agy_runner_validates_repo_slug_and_supports_dry_run(tmp_path: Path) -> None:
    bad = subprocess.run(
        ["bash", str(RUNNER_SETUP), "not-a-valid-slug", "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0
    assert "owner/repo" in bad.stderr

    runner_dir = tmp_path / "runner-home"
    dry = subprocess.run(
        [
            "bash",
            str(RUNNER_SETUP),
            "davidvc/money-manager",
            "--dir",
            str(runner_dir),
            "--name",
            "mac-money-manager-agy",
            "--labels",
            "agy",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry.returncode == 0, dry.stderr
    assert "davidvc/money-manager" in dry.stdout
    assert "mac-money-manager-agy" in dry.stdout
    assert str(runner_dir) in dry.stdout
    assert "agy" in dry.stdout
    assert not runner_dir.exists()
