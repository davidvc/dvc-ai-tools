# Reusable AI Code Review Design (`dvc-ai-tools`)

**Status:** Phase 1 Implemented  
**Date:** 2026-12-27  
**Target initial consumer:** `davidvc/money-manager` (Issue #99)

---

## 1. Overview & Goals

Provide a reusable, security-hardened GitHub Actions AI code review workflow hosted in `davidvc/dvc-ai-tools` that any personal repository can adopt in under a minute.

Key design goals:
1. **Tool-agnostic reviewer architecture:** Switch between AI review tools—starting with **Claude Code (`claude`)** and **Gemini CLI (`gemini`)**—by changing a single workflow input (`reviewer_tool`) and secret, without changing triggers, `REVIEW.md`, PR publishing logic, or required-check names.
2. **Defense-in-depth security:** Isolate untrusted PR code and AI execution from GitHub write credentials; never allow a PR to modify its own review rules or gating scripts.
3. **Thin per-repo footprint & easy installation:** Consuming repositories only maintain a ~30-line caller workflow and a plain-English `REVIEW.md`, scaffolded by a single installer command.
4. **High signal, low noise:** Post one atomic GitHub PR review per run (not N separate comment notifications), deduplicate against already-open threads, validate diff line locations, and support re-review thread resolution.

---

## 2. Repository Visibility & Access Model

- **`davidvc/dvc-ai-tools` remains private.** We are not migrating `SYDA-Foundation/seva-profile` right now, so there is no need to make `dvc-ai-tools` public.
- **GitHub Actions access setting:** Enable `access_level: user` on `davidvc/dvc-ai-tools` (*Settings → Actions → General → Access → "Accessible from repositories owned by 'davidvc' user"*).
  - This allows `davidvc/money-manager` and all other **private** repositories owned by personal user `davidvc` to call reusable workflows and composite actions in `davidvc/dvc-ai-tools`.
- **Cross-owner forward compatibility:** Declare explicit optional `secrets:` inputs on the reusable workflow (rather than relying exclusively on `secrets: inherit`). Explicit secrets work identically for same-account private callers and—if `dvc-ai-tools` is ever made public later—for external/organization repositories without breaking the workflow contract.

---

## 3. Why Refactor Beyond the `seva-profile` Pattern

The prior workflow in `seva-profile` established strong patterns (trusted `REVIEW.md` from the default branch, fork rejection, draft skipping, cost-saving on-demand re-reviews via `/review` or `ai-review`, and isolated thread resolution). However, three areas need refactoring to support reusable, multi-tool execution:

1. **Remove Claude-specific GitHub coupling:** In `seva-profile`, the review prompt instructs the agent to post inline comments via `mcp__github_inline_comment__create_inline_comment` (an MCP tool bundled only with `anthropics/claude-code-action`) and post summaries via `Bash(gh pr comment:*)`. Gemini CLI and other runners do not share that MCP server or Bash permission syntax, and granting the AI agent write-capable `GITHUB_TOKEN` access increases blast radius.
2. **Eliminate repo-specific hardcoding:** Scope paths (`interim-form/`), bot logins, and default branch (`origin/main`) must become explicit workflow/CLI parameters.
3. **Simplify trusted script staging:** Because the Python core lives inside `davidvc/dvc-ai-tools` and executes via a composite action (`${{ github.action_path }}`), a PR in a consuming repository can never tamper with gating or publishing scripts—removing the need to copy scripts out of a `.trusted-main` checkout. Only `REVIEW.md` is read from `origin/<default_branch>`.

---

## 4. Architecture: Decoupled 3-Stage Pipeline

Separate **Orchestration & GitHub I/O** (deterministic Python) from **AI Reasoning** (pluggable read-only adapters) using a strict JSON contract:

```text
Caller Repo (.github/workflows/ai-code-review.yml + REVIEW.md)
  │
  ▼ uses: davidvc/dvc-ai-tools/.github/workflows/ai-code-review.yml@v1
  │
  ├── Job 1: changes  (contents: read, pull-requests: read)
  │     • Rejects fork PRs; authorizes `issue_comment` (/review) for OWNER/MEMBER/COLLABORATOR
  │     • Evaluates configurable include_paths / exclude_paths against the PR diff
  │
  ├── Job 2: review   (contents: read, id-token: write)   ← ZERO GitHub write permissions
  │     1. Prepare (deterministic Python via actions/ai-review-core):
  │        • Evaluates trigger gate (draft skip, prior completion marker, /review, ai-review label)
  │        • Reads REVIEW.md from origin/<default_branch> (tamper-proof)
  │        • Fetches open bot review threads (for re-reviews)
  │        • Exports PR diff, changed-file list, prompt, and JSON schema to $RUNNER_TEMP
  │     2. Run AI Reviewer Adapter (selected by `inputs.reviewer_tool`):
  │        • `claude` → actions/reviewer-claude (anthropics/claude-code-action)
  │        • `gemini` → actions/reviewer-gemini (google-github-actions/run-gemini-cli)
  │        Contract: read-only repo access → writes `$RUNNER_TEMP/review-output.json`
  │     3. Uploads `review-output.json` + metadata artifact for Job 3
  │
  └── Job 3: publish  (contents: write [for GraphQL resolveReviewThread], pull-requests: write, issues: write)
        • Checks out ZERO PR code (isolated from untrusted PR code)
        • Validates `review-output.json`:
           - Drops findings outside configured include/exclude scope
           - Deduplicates against already-open bot review threads
           - Validates `(path, line)` against PR diff hunks; findings referencing valid
             in-scope lines outside diff hunks gracefully move into the summary body
        • Posts ONE atomic GitHub PR Review (inline comments + summary + completion marker)
        • Resolves verified `resolved_thread_ids` (re-validated against live open bot threads)
        • Removes `ai-review` label if label-triggered and writes $GITHUB_STEP_SUMMARY
        • Optional `fail_on_open_findings`: exits non-zero if unresolved bot threads remain
```

### 4.1 Reviewer Adapter Contract

Every reviewer tool adapter implements the same minimal contract—no GitHub MCP server, no `gh` CLI permissions, and no repository write access:

- **Inputs:**
  - Read-only checked-out PR working tree
  - Prompt file (`$RUNNER_TEMP/review-prompt.md`) containing `REVIEW.md` from the default branch, in-scope file list, open bot threads (on re-review), and output instructions
  - JSON Schema (`$RUNNER_TEMP/review-output.schema.json`)
  - Optional `model` override
- **Output:** `$RUNNER_TEMP/review-output.json`:
  ```json
  {
    "summary": "Found 2 issues in tax calculation and migration wiring.",
    "findings": [
      {
        "path": "backend/app/modules/tax/engine.py",
        "line": 142,
        "side": "RIGHT",
        "severity": "high",
        "category": "correctness",
        "body": "**Decimal precision loss**: ..."
      }
    ],
    "resolved_thread_ids": ["PRRT_kwDO..."]
  }
  ```

### 4.2 Supported v1 Tool Adapters

| `reviewer_tool` | Composite Action | Underlying Runner | Auth Secret(s) | Tool Permissions |
| :--- | :--- | :--- | :--- | :--- |
| `claude` | `actions/reviewer-claude` | `anthropics/claude-code-action` (SHA-pinned) | `claude_oauth_token` (subscription) or `anthropic_api_key` | Read-only repo tools (`Read,Grep,Glob`) + structured JSON output |
| `gemini` | `actions/reviewer-gemini` | `google-github-actions/run-gemini-cli` (SHA-pinned) | `gemini_api_key` (AI Studio) or GCP WIF | Read-only repo inspection + structured JSON output written to `review-output.json` |
| `agy` | `actions/reviewer-agy` | Local `agy` CLI (`--no-server --output-format json --json-schema`) on a self-hosted runner (`review_runs_on`) | Pre-authenticated Antigravity subscription in runner OS keyring (`agy login`) | Strict read-only `--settings` (`allowNonWorkspaceAccess: false`, `permissions.deny` for `command(*)`, `write_file(*)`, `mcp(*)`, `*_url(*)`) + stripped PR `.gemini`/`.agents`/`.claude` dirs |

Adding another tool in the future (e.g., a direct LLM API runner or another CLI agent) requires only adding a new `actions/reviewer-<tool>/action.yml` and one conditional step in `.github/workflows/ai-code-review.yml`.

---

## 5. Security Invariants

1. **Fork isolation:** Never run on cross-repository fork PRs (`!github.event.pull_request.head.repo.fork`; for `issue_comment`, verify `!isCrossRepository` and `author_association in {OWNER, MEMBER, COLLABORATOR}`).
2. **Least-privilege job split:** `review` has `contents: read` only (plus `id-token: write` if OIDC is used) and never receives write-capable GitHub permissions. `publish` holds `contents: write` (required by GitHub's GraphQL `resolveReviewThread` mutation on `GITHUB_TOKEN`), `pull-requests: write`, `issues: write`, and never checks out PR code.
3. **Tamper-resistant rules and engine:**
   - Python gating, validation, and publishing scripts execute from `davidvc/dvc-ai-tools` (`${{ github.action_path }}`), outside the PR workspace.
   - `REVIEW.md` is always read from `origin/<default_branch>` via `git show`, never from the PR head.
4. **Prompt-injection defense on thread resolution:** Thread replies are marked as untrusted data in the prompt; `publish` strictly re-validates every `resolved_thread_ids` entry against live unresolved threads originally authored by the trusted reviewer bot before calling GraphQL `resolveReviewThread`.
5. **Supply-chain hygiene:** Pin all third-party GitHub Actions (`actions/checkout`, `actions/upload-artifact`, `actions/download-artifact`, `anthropics/claude-code-action`, `google-github-actions/run-gemini-cli`) to full commit SHAs.

---

## 6. Repository Layout in `dvc-ai-tools`

```text
dvc-ai-tools/
├── AGENTS.md                           # Existing global agent guidelines
├── install.sh                          # Existing local machine symlink installer
├── README.md
├── docs/
│   └── ai-code-review-design.md        # This design document
├── skills/
│   ├── architecture-audit/             # Existing skill
│   └── setup-ai-review/                # Optional skill to tailor REVIEW.md from AGENTS.md + ADRs
├── ci/
│   └── ai-review/                      # Tool-agnostic Python package (stdlib-only runtime)
│       ├── pyproject.toml
│       ├── ai_review/
│       │   ├── __init__.py
│       │   ├── config.py               # Path scope matching, trusted bot logins, settings
│       │   ├── events.py               # EventContext parsing & GitHub Actions runner I/O
│       │   ├── diff.py                 # Unified diff parser (valid line/hunk map)
│       │   ├── gate.py                 # Event gating & re-review decision logic
│       │   ├── github_api.py           # REST + GraphQL client ports & gh/git adapters
│       │   ├── changes.py              # Stage 1 (check-changes) orchestration
│       │   ├── prepare.py              # Stage 2 (prepare) orchestration
│       │   ├── prompt.py               # Trusted REVIEW.md prompt builder & JSON extractor
│       │   ├── publisher.py            # Validation, dedupe, atomic review planning & formatting
│       │   ├── delivery.py             # Stage 3 (publish & check-open-threads) orchestration
│       │   └── cli.py                  # Thin argparse/env CLI dispatch shell
│       ├── schemas/
│       │   └── review-output.schema.json
│       └── tests/                      # Acceptance & unit tests (pytest)
│           ├── test_gate.py
│           ├── test_diff.py
│           ├── test_prompt.py
│           └── test_publisher.py
├── actions/                            # Composite actions consumed by reusable workflow
│   ├── ai-review-core/action.yml       # Invokes ci/ai-review CLI via ${{ github.action_path }}
│   ├── reviewer-claude/action.yml      # Claude Code adapter
│   └── reviewer-gemini/action.yml      # Gemini CLI adapter
├── templates/
│   └── ai-review/
│       ├── workflow-caller.yml.tmpl    # Thin caller workflow template
│       └── REVIEW.md.tmpl              # Generic Security / Correctness / Design starter
├── scripts/
│   ├── init-ai-review.sh               # Idempotent installer for any target repo
│   └── setup-agy-runner.sh             # Self-hosted runner installer/manager for `reviewer_tool: agy`
└── .github/
    └── workflows/
        ├── ci.yml                      # Runs pytest on ci/ai-review/tests on PRs & pushes
        └── ai-code-review.yml          # Reusable workflow (on: workflow_call)
```

---

## 7. Reusable Workflow Interface (`on: workflow_call`)

### Inputs

| Input | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `reviewer_tool` | `string` | `claude` | Tool adapter to run: `claude`, `gemini`, or `agy`. |
| `reviewer_model` | `string` | `""` | Optional model override passed to the selected adapter. |
| `review_runs_on` | `string` | `ubuntu-latest` | Runner label or JSON array for Stage 2 `review` job (e.g., `'["self-hosted","macOS","agy"]'` for `agy` subscription runs; Stages 1 & 3 stay on `ubuntu-latest`). |
| `include_paths` | `string` | `""` | Newline-separated git pathspecs to review (empty = all non-excluded files). |
| `exclude_paths` | `string` | `docs/**\n**/*.md` | Newline-separated git pathspecs to exclude from triggering and review. |
| `review_file` | `string` | `REVIEW.md` | Path to review guidelines file read from `origin/<default_branch>`. |
| `review_on_synchronize` | `boolean` | `false` | If `false` (default), auto-reviews on PR open/ready/reopened and skips subsequent pushes unless `/review` or `ai-review` label is used (saves usage). |
| `fail_on_open_findings` | `boolean` | `false` | If `true`, the `publish` check fails while unresolved AI review threads remain (useful on private personal repos without GitHub Rulesets). |
| `resolve_threads` | `boolean` | `true` | Automatically resolve open bot threads verified as fixed during a re-review. |

### Secrets

| Secret | Required For | Description |
| :--- | :--- | :--- |
| `claude_oauth_token` | `claude` (subscription) | Claude Code OAuth token (`claude setup-token`). |
| `anthropic_api_key` | `claude` (API) | Anthropic API key (used if `claude_oauth_token` is omitted). |
| `gemini_api_key` | `gemini` | Google AI Studio Gemini API key. |

### Thin Caller Workflow (in any consuming repo)

```yaml
name: AI Code Review

on:
  pull_request:
    types: [opened, ready_for_review, reopened, synchronize, labeled]
  issue_comment:
    types: [created]

concurrency:
  group: ai-code-review-${{ github.event.pull_request.number || github.event.issue.number }}
  cancel-in-progress: false

jobs:
  ai-code-review:
    uses: davidvc/dvc-ai-tools/.github/workflows/ai-code-review.yml@v1
    permissions:
      contents: write # required by GitHub GraphQL resolveReviewThread in Stage 3 publish (Stage 2 review uses contents: read)
      pull-requests: write
      issues: write
      id-token: write # required by anthropics/claude-code-action OIDC
    with:
      reviewer_tool: claude  # switch to `gemini` in 1 line
      include_paths: |
        backend/
        frontend/
        .github/workflows/
      exclude_paths: |
        docs/**
        **/*.md
      fail_on_open_findings: false
    secrets:
      claude_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
      # gemini_api_key: ${{ secrets.GEMINI_API_KEY }}
```

*(Job names inside the reusable workflow remain tool-neutral—e.g. `AI code review`—so switching `reviewer_tool` never changes the PR check name.)*

---

## 8. Installing Into Any New Repository

`scripts/init-ai-review.sh` (optionally symlinked to `~/.local/bin/dvc-ai-review-init` by `install.sh`) makes onboarding a new repo a single idempotent command:

```bash
~/projects/dvc-ai-tools/scripts/init-ai-review.sh /path/to/repo \
  --tool claude \
  --include "backend/,frontend/,.github/workflows/" \
  --exclude "docs/**,**/*.md" \
  --setup-github
```

What the installer does:
1. Writes `.github/workflows/ai-code-review.yml` from `templates/ai-review/workflow-caller.yml.tmpl` (refuses to overwrite an existing file unless `--force` is passed).
2. Creates `REVIEW.md` from `templates/ai-review/REVIEW.md.tmpl` if missing (covering Security, Correctness, Design / Clean Code / SOLID / 10 Maintainability Principles / DDD, and reporting rules).
3. With `--setup-github`:
   - Creates the `ai-review` label via `gh label create --force`.
   - Checks `gh secret list` on the target repo and prints the exact `gh secret set <SECRET>` command if the credential for `--tool` is missing.
4. *(Optional companion skill)* `skills/setup-ai-review/SKILL.md` guides a coding agent to inspect the target repo's `AGENTS.md`, `docs/adr/`, and folder structure and tailor `REVIEW.md` with repo-specific invariants automatically.

---

## 9. Testing Strategy

Following Acceptance-Test-First development (`AGENTS.md`):
- Write failing `pytest` acceptance and subsystem tests in `ci/ai-review/tests/` before implementing each module.
- Drive tests through the `ai_review` CLI / public module boundary, faking only external boundaries (`gh` API responses, git diff/show outputs, filesystem temp dirs):
  - **Gating:** draft skip, fork rejection, unauthorized comment author rejection, `/review` command parsing, `ai-review` label trigger, `synchronize` skip vs `review_on_synchronize: true`, trusted completion marker spoofing defense.
  - **Diff & Publishing:** valid inline diff-line placement, fallback to summary body for unmodified lines, out-of-scope path filtering, deduplication against existing open bot threads, atomic review creation, malformed JSON handling, verified `resolved_thread_ids` allowlist filtering, and `fail_on_open_findings` exit code.
  - **Prompt Builder:** trusted `origin/<default_branch>:REVIEW.md` loading, re-review open thread formatting with untrusted-data framing.
- Run `pytest` automatically in `dvc-ai-tools/.github/workflows/ci.yml` on every PR and push to `main`.

---

## 10. Phased Rollout Plan

### Phase 1 — Core Engine, Adapters & Installer (`davidvc/dvc-ai-tools`)
1. Implement `ci/ai-review/` (acceptance-test-first with `pytest`) and `.github/workflows/ci.yml`.
2. Add composite actions (`actions/ai-review-core`, `actions/reviewer-claude`, `actions/reviewer-gemini`) and `.github/workflows/ai-code-review.yml`.
3. Add `templates/ai-review/` and `scripts/init-ai-review.sh`.
4. Enable `access_level: user` on `davidvc/dvc-ai-tools` and create release tag `v1`.

### Phase 2 — Onboard `davidvc/money-manager` (Issue #99)
1. Run `init-ai-review.sh` on `money-manager`.
2. Tailor `money-manager/REVIEW.md` from `AGENTS.md` and `docs/adr/0001–0013` (Decimal precision, pinned statutory constants, forward-only migrations + backup wiring, acyclic module layering, port/adapter boundaries, deterministic financial calculations, cross-view assumption parity, acceptance-test-first coverage, and UI acronym tooltips).
3. Record an ADR in `money-manager/docs/adr/` for automated AI code review.
4. Set the chosen tool secret on `davidvc/money-manager`, open a PR, and verify initial review, inline threads, `/review` re-review, and automatic thread resolution live.

### Phase 3 — Future Extensions (Deferred)
- Add opt-in `autofix` job (`enable_autofix: true`, requiring a GitHub App token) if/when needed for repos without local-agent-driven PRs.
- Add `skills/setup-ai-review` skill to automate repo-specific `REVIEW.md` generation.
- If cross-organization reuse (e.g., `SYDA-Foundation/seva-profile`) is later desired, make `dvc-ai-tools` public—the explicit `secrets:` contract already supports it with zero workflow changes.
