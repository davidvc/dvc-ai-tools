# dvc-ai-tools

Canonical personal global agent guidelines (`AGENTS.md`) and authored cross-agent skills, managed via symlinks so every coding agent shares a single source of truth without colliding with third-party installed skills.

## Layout

```text
dvc-ai-tools/
├── AGENTS.md                           # Global working agreements for all agents
├── skills/
│   └── architecture-audit/             # Principal Architect & DDD codebase audit skill
├── ci/ai-review/                       # Tool-agnostic Python AI code review engine + pytest suite
├── actions/                            # Composite actions (ai-review-core, reviewer-claude, reviewer-gemini)
├── templates/ai-review/                # Caller workflow & starter REVIEW.md templates
├── scripts/init-ai-review.sh           # Idempotent onboarding installer for any target repo
├── .github/workflows/
│   ├── ai-code-review.yml              # Reusable GitHub Actions workflow (on: workflow_call)
│   └── ci.yml                          # Runs pytest on ci/ai-review/tests
├── install.sh                          # Idempotent symlink installer
└── README.md
```

## Setup on Any Machine

```bash
git clone git@github.com:davidvc/dvc-ai-tools.git ~/projects/dvc-ai-tools
cd ~/projects/dvc-ai-tools
./install.sh
```

### What `install.sh` Links

| Source | Target(s) | Consumers |
| :--- | :--- | :--- |
| `AGENTS.md` | `~/.agents/AGENTS.md`, `~/.gemini/AGENTS.md`, `~/.claude/CLAUDE.md` (and `~/.codex/AGENTS.md` if `~/.codex` exists) | Antigravity, Gemini CLI, Claude Code, Codex |
| `skills/<name>` | `~/.agents/skills/<name>`, `~/.claude/skills/<name>` | Antigravity, Claude Code, Codex, Cursor, and other `agents/skills`-compatible tools |
| `scripts/init-ai-review.sh` | `~/.local/bin/dvc-ai-review-init` | One-command AI code review onboarding for any repository |

Third-party skills installed via `npx skills` (and `~/.agents/.skill-lock.json`) remain untouched.

## Onboarding a Repository to Automated AI Code Review

See [docs/ai-code-review-design.md](docs/ai-code-review-design.md) for the full architecture and security model.

```bash
dvc-ai-review-init /path/to/repo \
  --tool gemini \
  --include "backend/,frontend/,.github/workflows/" \
  --exclude "docs/**,**/*.md" \
  --fail-on-open-findings \
  --setup-github
```

## Adding a New Skill

1. Create `skills/<skill-name>/SKILL.md` (plus optional `references/` and `scripts/`).
2. Run `./install.sh` to wire its symlinks across agents.
3. Commit and push to `main`.
