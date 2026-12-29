#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TEMPLATE_DIR="$REPO_ROOT/templates/ai-review"

TARGET_DIR="."
TOOL="claude"
REVIEW_RUNS_ON=""
INCLUDE_PATHS=""
EXCLUDE_PATHS="docs/**,**/*.md"
FAIL_ON_OPEN_FINDINGS="false"
REVIEW_ON_SYNCHRONIZE="false"
FORCE="false"
SETUP_GITHUB="false"

usage() {
  cat <<'EOF'
Usage: init-ai-review.sh [TARGET_REPO] [OPTIONS]

Scaffold the reusable AI code review caller workflow and starter REVIEW.md
into a target repository.

Options:
  --tool <claude|gemini|agy>   Reviewer tool adapter (default: claude)
  --review-runs-on <runner>    Runner label or JSON array for review job (e.g. '["self-hosted","macOS","agy"]')
  --include <paths>            Comma-separated include pathspecs (default: all)
  --exclude <paths>            Comma-separated exclude pathspecs (default: docs/**,**/*.md)
  --fail-on-open-findings      Fail PR check while unresolved bot threads remain
  --review-on-synchronize      Re-run AI review automatically on every push
  --force                      Overwrite existing .github/workflows/ai-code-review.yml
  --setup-github               Create the ai-review label and check repo secrets via gh CLI
  -h, --help                   Show this help message
EOF
}

POSITIONAL_SET="false"
while [ $# -gt 0 ]; do
  case "$1" in
    --tool)
      TOOL="${2:?--tool requires a value}"
      shift 2
      ;;
    --review-runs-on)
      REVIEW_RUNS_ON="${2:?--review-runs-on requires a value}"
      shift 2
      ;;
    --include)
      [ $# -ge 2 ] || { echo "--include requires a value" >&2; exit 2; }
      INCLUDE_PATHS="$2"
      shift 2
      ;;
    --exclude)
      [ $# -ge 2 ] || { echo "--exclude requires a value" >&2; exit 2; }
      EXCLUDE_PATHS="$2"
      shift 2
      ;;
    --fail-on-open-findings)
      FAIL_ON_OPEN_FINDINGS="true"
      shift
      ;;
    --review-on-synchronize)
      REVIEW_ON_SYNCHRONIZE="true"
      shift
      ;;
    --force)
      FORCE="true"
      shift
      ;;
    --setup-github)
      SETUP_GITHUB="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ "$POSITIONAL_SET" = "true" ]; then
        echo "Unexpected extra argument: $1" >&2
        exit 2
      fi
      TARGET_DIR="$1"
      POSITIONAL_SET="true"
      shift
      ;;
  esac
done

case "$TOOL" in
  claude|gemini|agy) ;;
  *)
    echo "Unsupported --tool '$TOOL'. Expected 'claude', 'gemini', or 'agy'." >&2
    exit 2
    ;;
esac

if [ "$TOOL" = "agy" ] && [ -z "$REVIEW_RUNS_ON" ]; then
  REVIEW_RUNS_ON='["self-hosted","macOS","agy"]'
fi

if [ ! -d "$TARGET_DIR" ]; then
  echo "Target directory does not exist: $TARGET_DIR" >&2
  exit 1
fi
TARGET_DIR="$(cd "$TARGET_DIR" && pwd)"

WORKFLOW_PATH="$TARGET_DIR/.github/workflows/ai-code-review.yml"
REVIEW_MD_PATH="$TARGET_DIR/REVIEW.md"

if [ -f "$WORKFLOW_PATH" ] && [ "$FORCE" != "true" ]; then
  echo "Refusing to overwrite existing $WORKFLOW_PATH (pass --force to replace)." >&2
  exit 1
fi

mkdir -p "$(dirname "$WORKFLOW_PATH")"

python3 - "$TEMPLATE_DIR/workflow-caller.yml.tmpl" "$WORKFLOW_PATH" \
  "$TOOL" "$REVIEW_RUNS_ON" "$INCLUDE_PATHS" "$EXCLUDE_PATHS" "$FAIL_ON_OPEN_FINDINGS" "$REVIEW_ON_SYNCHRONIZE" <<'PY'
import sys
from pathlib import Path

tmpl_path = Path(sys.argv[1])
out_path = Path(sys.argv[2])
tool = sys.argv[3]
review_runs_on = sys.argv[4].strip()
include_raw = sys.argv[5]
exclude_raw = sys.argv[6]
fail_on_open = sys.argv[7]
review_on_sync = sys.argv[8]

def parse_items(raw: str) -> list[str]:
    items: list[str] = []
    for line in raw.splitlines():
        for part in line.split(","):
            val = part.strip()
            if val:
                items.append(val)
    return items

def render_block(key: str, items: list[str]) -> str:
    if not items:
        return ""
    lines = [f"      {key}: |"]
    for item in items:
        lines.append(f"        {item}")
    return "\n".join(lines) + "\n"

if review_runs_on:
    quoted_runner = review_runs_on.replace("'", "''")
    runs_on_block = f"      review_runs_on: '{quoted_runner}'\n"
else:
    runs_on_block = ""

if tool == "agy":
    secrets_section = (
        "    # agy uses the pre-authenticated Antigravity subscription on the self-hosted runner.\n"
        "    # secrets:\n"
        "    #   claude_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}\n"
        "    #   gemini_api_key: ${{ secrets.GEMINI_API_KEY }}"
    )
elif tool == "gemini":
    secrets_section = (
        "    secrets:\n"
        "      gemini_api_key: ${{ secrets.GEMINI_API_KEY }}\n"
        "      # claude_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}"
    )
else:
    secrets_section = (
        "    secrets:\n"
        "      claude_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}\n"
        "      # anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}\n"
        "      # gemini_api_key: ${{ secrets.GEMINI_API_KEY }}"
    )

content = tmpl_path.read_text(encoding="utf-8")
content = (
    content.replace("__REVIEWER_TOOL__", tool)
    .replace("__REVIEW_RUNS_ON_BLOCK__", runs_on_block)
    .replace("__INCLUDE_PATHS_BLOCK__", render_block("include_paths", parse_items(include_raw)))
    .replace("__EXCLUDE_PATHS_BLOCK__", render_block("exclude_paths", parse_items(exclude_raw)))
    .replace("__REVIEW_ON_SYNCHRONIZE__", review_on_sync)
    .replace("__FAIL_ON_OPEN_FINDINGS__", fail_on_open)
    .replace("__SECRETS_SECTION__", secrets_section)
)
out_path.write_text(content, encoding="utf-8")
PY

echo "Wrote $WORKFLOW_PATH"

if [ ! -f "$REVIEW_MD_PATH" ]; then
  cp "$TEMPLATE_DIR/REVIEW.md.tmpl" "$REVIEW_MD_PATH"
  echo "Created starter $REVIEW_MD_PATH (tailor it with repo-specific ADRs and invariants)."
else
  echo "Kept existing $REVIEW_MD_PATH"
fi

if [ "$SETUP_GITHUB" = "true" ]; then
  if ! command -v gh >/dev/null 2>&1; then
    echo "Warning: gh CLI not found; skipping GitHub label/secret checks." >&2
    exit 0
  fi

  REPO_SLUG="$(cd "$TARGET_DIR" && gh repo view --json nameWithOwner -q '.nameWithOwner')"
  echo ""
  echo "Configuring GitHub repository $REPO_SLUG..."
  gh label create ai-review \
    --repo "$REPO_SLUG" \
    --color "5319e7" \
    --description "Trigger an on-demand AI code review pass" \
    --force

  SECRETS="$(gh secret list --repo "$REPO_SLUG" --json name -q '.[].name' || true)"
  if [ "$TOOL" = "agy" ]; then
    echo "Tool 'agy' uses the pre-authenticated Antigravity CLI session on the self-hosted runner ($REVIEW_RUNS_ON); no API secret required."
  elif [ "$TOOL" = "gemini" ]; then
    if ! printf '%s\n' "$SECRETS" | grep -qx "GEMINI_API_KEY"; then
      echo ""
      echo "Missing required secret GEMINI_API_KEY on $REPO_SLUG. Set it with:"
      echo "  gh secret set GEMINI_API_KEY --repo $REPO_SLUG"
    else
      echo "Secret GEMINI_API_KEY is already configured on $REPO_SLUG."
    fi
  else
    if ! printf '%s\n' "$SECRETS" | grep -qEx "CLAUDE_CODE_OAUTH_TOKEN|ANTHROPIC_API_KEY"; then
      echo ""
      echo "Missing required Claude secret on $REPO_SLUG. Set one of:"
      echo "  gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo $REPO_SLUG"
      echo "  gh secret set ANTHROPIC_API_KEY --repo $REPO_SLUG"
    else
      echo "Claude credential secret is already configured on $REPO_SLUG."
    fi
  fi
fi
