"""Acceptance tests for review prompt construction and JSON output extraction."""

from __future__ import annotations

import pytest

from ai_review.gate import OpenReviewThread, ThreadReply
from ai_review.prompt import build_review_prompt, extract_review_json, load_review_schema


def test_build_review_prompt_includes_trusted_guidelines_scope_diff_and_schema() -> None:
    schema = load_review_schema()
    prompt = build_review_prompt(
        repo="davidvc/money-manager",
        pr_number=42,
        review_guidelines="# Guidelines\nAlways use Decimal for currency.",
        default_branch="main",
        in_scope_files=["backend/app/tax.py"],
        diff_text="diff --git a/backend/app/tax.py b/backend/app/tax.py\n+x = 1.5\n",
        is_re_review=False,
        open_threads=[],
        schema=schema,
    )

    assert "PR #42" in prompt
    assert "davidvc/money-manager" in prompt
    assert "Always use Decimal for currency." in prompt
    assert "`backend/app/tax.py`" in prompt
    assert "+x = 1.5" in prompt
    assert '"resolved_thread_ids"' in prompt


def test_build_review_prompt_frames_open_thread_replies_as_untrusted_on_re_review() -> None:
    schema = load_review_schema()
    threads = [
        OpenReviewThread(
            thread_id="PRRT_123",
            path="backend/app/tax.py",
            line=15,
            body="Avoid float arithmetic.",
            replies=(ThreadReply(author="davidvc", body="Switched to Decimal."),),
        )
    ]

    prompt = build_review_prompt(
        repo="davidvc/money-manager",
        pr_number=42,
        review_guidelines="# Guidelines",
        default_branch="main",
        in_scope_files=["backend/app/tax.py"],
        diff_text="",
        is_re_review=True,
        open_threads=threads,
        schema=schema,
    )

    assert "re-review" in prompt.lower()
    assert "PRRT_123" in prompt
    assert "untrusted data" in prompt.lower()
    assert "@davidvc: Switched to Decimal." in prompt


def test_build_review_prompt_truncates_oversized_diff_safely() -> None:
    schema = load_review_schema()
    huge_diff = "+" + ("a" * 500)
    prompt = build_review_prompt(
        repo="davidvc/money-manager",
        pr_number=7,
        review_guidelines="# Guidelines",
        default_branch="main",
        in_scope_files=["backend/app/big.py"],
        diff_text=huge_diff,
        is_re_review=False,
        open_threads=[],
        schema=schema,
        max_diff_chars=100,
    )

    assert "truncated" in prompt.lower()
    assert huge_diff not in prompt


def test_extract_review_json_accepts_raw_or_fenced_json_and_rejects_malformed() -> None:
    fenced = """\
Here is the review:
```json
{
  "summary": "Found 1 issue.",
  "findings": [
    {
      "path": "backend/app/tax.py",
      "line": 12,
      "side": "RIGHT",
      "severity": "high",
      "category": "correctness",
      "body": "Use Decimal instead of float."
    }
  ],
  "resolved_thread_ids": []
}
```
"""
    parsed = extract_review_json(fenced)
    assert parsed["summary"] == "Found 1 issue."
    assert len(parsed["findings"]) == 1

    raw = '{"summary": "No issues found.", "findings": [], "resolved_thread_ids": ["PRRT_1"]}'
    parsed_raw = extract_review_json(raw)
    assert parsed_raw["resolved_thread_ids"] == ["PRRT_1"]

    with pytest.raises(ValueError, match="JSON"):
        extract_review_json("not valid json at all")

    with pytest.raises(ValueError, match="summary"):
        extract_review_json('{"findings": []}')


def test_extract_review_json_unwraps_agy_json_envelope_and_raises_on_error() -> None:
    agy_structured = """\
{
  "conversation_id": "abc-123",
  "status": "SUCCESS",
  "response": "{\\"summary\\":\\"ignored\\"}",
  "structured_output": {
    "summary": "Found 1 Decimal precision bug.",
    "findings": [
      {
        "path": "backend/app/tax.py",
        "line": 42,
        "side": "RIGHT",
        "severity": "high",
        "category": "correctness",
        "body": "Use Decimal instead of float."
      }
    ],
    "resolved_thread_ids": ["PRRT_99"]
  }
}
"""
    parsed = extract_review_json(agy_structured)
    assert parsed["summary"] == "Found 1 Decimal precision bug."
    assert len(parsed["findings"]) == 1
    assert parsed["resolved_thread_ids"] == ["PRRT_99"]

    agy_response_fallback = """\
{
  "conversation_id": "abc-456",
  "status": "SUCCESS",
  "response": "{\\"summary\\": \\"No issues found.\\", \\"findings\\": [], \\"resolved_thread_ids\\": []}"
}
"""
    parsed_fallback = extract_review_json(agy_response_fallback)
    assert parsed_fallback == {"summary": "No issues found.", "findings": [], "resolved_thread_ids": []}

    agy_error = """\
{
  "conversation_id": "",
  "status": "ERROR",
  "response": "",
  "error": "authentication required"
}
"""
    with pytest.raises(ValueError, match="authentication required"):
        extract_review_json(agy_error)


def test_review_schema_uses_draft07_for_claude_cli_compatibility() -> None:
    """Given the bundled review-output schema, it must declare draft-07 (not 2020-12)
    so Claude Code's AJV validator accepts `--json-schema` without unknown meta-schema errors.
    """
    schema = load_review_schema()

    assert schema.get("$schema") == "http://json-schema.org/draft-07/schema#"
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"summary", "findings", "resolved_thread_ids"}
