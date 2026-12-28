"""Thin CLI shell for the reusable 3-stage AI code review workflow.

Why this lives in Python (rather than inline bash inside GitHub Actions YAML):
- Every gating, diff-hunk validation, deduplication, and thread-resolution rule
  is unit/acceptance testable locally with pytest (stdlib-only at runtime).
- Avoids shell/YAML injection hazards when handling untrusted PR payloads,
  comment text, diffs, and multiline Markdown.
- Executed from `dvc-ai-tools` via `python3 -I run_cli.py`, so consuming repos
  only need a thin ~30-line caller YAML workflow and a `REVIEW.md`.

This module only parses CLI arguments, reads GitHub Actions environment variables,
and dispatches each subcommand to its dedicated stage module:
- `check-changes`      -> `ai_review.changes.run_check_changes`
- `prepare`            -> `ai_review.prepare.run_prepare`
- `extract-output`     -> `ai_review.prompt.write_extracted_review_json`
- `publish`            -> `ai_review.delivery.run_publish`
- `check-open-threads` -> `ai_review.delivery.run_check_open_threads`
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from ai_review.changes import run_check_changes
from ai_review.delivery import run_check_open_threads, run_publish
from ai_review.prepare import run_prepare
from ai_review.prompt import write_extracted_review_json


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes"}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-review", description="Reusable AI code review engine.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check-changes", help="Check fork/auth status and in-scope file changes.")

    prep = sub.add_parser("prepare", help="Run trigger gate and prepare review artifacts.")
    prep.add_argument("--artifacts-dir", required=True, type=Path)

    extract = sub.add_parser("extract-output", help="Extract validated JSON from reviewer response.")
    extract.add_argument("--output-file", required=True, type=Path)
    extract.add_argument("--input-env", default="REVIEWER_RAW_OUTPUT")
    extract.add_argument("--input-file", type=Path, default=None)

    pub = sub.add_parser("publish", help="Validate and publish atomic PR review.")
    pub.add_argument("--artifacts-dir", required=True, type=Path)

    check_open = sub.add_parser(
        "check-open-threads",
        help="Fail if unresolved AI bot threads remain when review was skipped.",
    )
    check_open.add_argument("--pr-number", required=True, type=int)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY", "")
    summary_path = Path(summary_env) if summary_env else None

    if args.command == "check-changes":
        return run_check_changes(
            event_name=os.environ["GITHUB_EVENT_NAME"],
            event_path=Path(os.environ["GITHUB_EVENT_PATH"]),
            repo=os.environ["GITHUB_REPOSITORY"],
            include_paths=os.environ.get("INPUT_INCLUDE_PATHS", ""),
            exclude_paths=os.environ.get("INPUT_EXCLUDE_PATHS", ""),
            github_output_path=Path(os.environ["GITHUB_OUTPUT"]),
        )

    if args.command == "prepare":
        return run_prepare(
            event_name=os.environ["GITHUB_EVENT_NAME"],
            event_path=Path(os.environ["GITHUB_EVENT_PATH"]),
            repo=os.environ["GITHUB_REPOSITORY"],
            default_branch=os.environ.get("DEFAULT_BRANCH", ""),
            base_sha=os.environ.get("BASE_SHA", ""),
            head_sha=os.environ.get("HEAD_SHA", ""),
            review_file=os.environ.get("INPUT_REVIEW_FILE", "REVIEW.md"),
            include_paths=os.environ.get("INPUT_INCLUDE_PATHS", ""),
            exclude_paths=os.environ.get("INPUT_EXCLUDE_PATHS", ""),
            review_on_synchronize=_env_bool("INPUT_REVIEW_ON_SYNCHRONIZE", False),
            resolve_threads=_env_bool("INPUT_RESOLVE_THREADS", True),
            fail_on_open_findings=_env_bool("INPUT_FAIL_ON_OPEN_FINDINGS", False),
            artifacts_dir=args.artifacts_dir,
            github_output_path=Path(os.environ["GITHUB_OUTPUT"]),
            step_summary_path=summary_path,
        )

    if args.command == "extract-output":
        if args.input_file is not None and args.input_file.is_file():
            raw_text = args.input_file.read_text(encoding="utf-8")
        else:
            raw_text = os.environ.get(args.input_env, "")
        return write_extracted_review_json(raw_text=raw_text, output_path=args.output_file)

    if args.command == "publish":
        return run_publish(
            metadata_path=args.artifacts_dir / "review-metadata.json",
            diff_path=args.artifacts_dir / "review-diff.patch",
            review_output_path=args.artifacts_dir / "review-output.json",
            step_summary_path=summary_path,
        )

    if args.command == "check-open-threads":
        return run_check_open_threads(
            repo=os.environ["GITHUB_REPOSITORY"],
            pr_number=args.pr_number,
            fail_on_open_findings=_env_bool("INPUT_FAIL_ON_OPEN_FINDINGS", False),
            step_summary_path=summary_path,
        )

    return 2


if __name__ == "__main__":
    sys.exit(main())
