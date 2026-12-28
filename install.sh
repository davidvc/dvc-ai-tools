#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TIMESTAMP="$(date +%Y%m%d%H%M%S)"

link_item() {
  local src="$1"
  local dst="$2"

  mkdir -p "$(dirname "$dst")"

  if [ -L "$dst" ]; then
    local current
    current="$(readlink "$dst")"
    if [ "$current" = "$src" ]; then
      printf "  ok      %s -> %s\n" "$dst" "$src"
      return 0
    fi
    rm "$dst"
  elif [ -f "$dst" ] && [ ! -s "$dst" ]; then
    rm "$dst"
  elif [ -e "$dst" ]; then
    local backup="${dst}.bak.${TIMESTAMP}"
    mv "$dst" "$backup"
    printf "  backup  %s -> %s\n" "$dst" "$backup"
  fi

  ln -s "$src" "$dst"
  printf "  linked  %s -> %s\n" "$dst" "$src"
}

echo "Installing global agent guidelines..."
link_item "$REPO_DIR/AGENTS.md" "$HOME/.agents/AGENTS.md"
link_item "$REPO_DIR/AGENTS.md" "$HOME/.gemini/AGENTS.md"
link_item "$REPO_DIR/AGENTS.md" "$HOME/.claude/CLAUDE.md"
if [ -d "$HOME/.codex" ]; then
  link_item "$REPO_DIR/AGENTS.md" "$HOME/.codex/AGENTS.md"
fi

echo ""
echo "Installing authored skills..."
for skill_dir in "$REPO_DIR"/skills/*; do
  [ -d "$skill_dir" ] || continue
  [ -f "$skill_dir/SKILL.md" ] || continue
  skill_name="$(basename "$skill_dir")"
  link_item "$skill_dir" "$HOME/.agents/skills/$skill_name"
  link_item "$skill_dir" "$HOME/.claude/skills/$skill_name"
done

echo ""
echo "Installing CLI helpers..."
if [ -f "$REPO_DIR/scripts/init-ai-review.sh" ]; then
  link_item "$REPO_DIR/scripts/init-ai-review.sh" "$HOME/.local/bin/dvc-ai-review-init"
fi

echo ""
echo "Done."
