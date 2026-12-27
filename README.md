# agent-config

Canonical personal global agent guidelines (`AGENTS.md`) and authored cross-agent skills, managed via symlinks so every coding agent shares a single source of truth without colliding with third-party installed skills.

## Layout

```text
agent-config/
├── AGENTS.md                   # Global working agreements for all agents
├── skills/
│   └── architecture-audit/     # Principal Architect & DDD codebase audit skill
├── install.sh                  # Idempotent symlink installer
└── README.md
```

## Setup on Any Machine

```bash
git clone git@github.com:davidvc/agent-config.git ~/projects/agent-config
cd ~/projects/agent-config
./install.sh
```

### What `install.sh` Links

| Source | Target(s) | Consumers |
| :--- | :--- | :--- |
| `AGENTS.md` | `~/.agents/AGENTS.md`, `~/.gemini/AGENTS.md`, `~/.claude/CLAUDE.md` (and `~/.codex/AGENTS.md` if `~/.codex` exists) | Antigravity, Gemini CLI, Claude Code, Codex |
| `skills/<name>` | `~/.agents/skills/<name>`, `~/.claude/skills/<name>` | Antigravity, Claude Code, Codex, Cursor, and other `agents/skills`-compatible tools |

Third-party skills installed via `npx skills` (and `~/.agents/.skill-lock.json`) remain untouched.

## Adding a New Skill

1. Create `skills/<skill-name>/SKILL.md` (plus optional `references/` and `scripts/`).
2. Run `./install.sh` to wire its symlinks across agents.
3. Commit and push to `main`.
