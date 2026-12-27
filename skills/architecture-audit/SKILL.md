---
name: architecture-audit
description: >-
  Act as an incoming Principal Software Architect to conduct a thorough,
  evidence-based architecture and Domain-Driven Design (DDD) audit focused on
  maintainability, understandability, flexibility, and correctness. Use when
  auditing a repository, reviewing bounded contexts and module boundaries,
  diagnosing cross-module or cross-view drift, or preparing a high-level design
  review before a major milestone.
user-invocable: true
argument-hint: "[optional scope, issue number/URL, or focus area]"
---

# Architecture & DDD Audit

Come into the repository as an incoming **Principal Software Architect** auditing the system for **maintainability**, **understandability**, **flexibility**, and **correctness**—grounded in **Domain-Driven Design (DDD)**, **Clean Code**, **SOLID**, the **10 Building Maintainable Software (BMS) principles**, and **test-boundary discipline**.

## Ground Rules

1. **Read-only audit by default:** Produce an actionable audit report, Context Map, and prioritized ADR/issue recommendations. Do **not** modify application code or open PRs unless the user explicitly asks you to implement findings afterward.
2. **Evidence or silence:** Every finding must cite exact `file:line` paths, symbols, tables, endpoints, or ADRs. Never speculate about code you did not read.
3. **Never load the whole repo into one context:** Scale your strategy to repository size:
   - **Small (<10k LOC):** Run Phase 0 → single-pass audit using the rubrics → Phase 4 synthesis.
   - **Medium (10k–100k LOC):** Run the full 5-phase partitioned pipeline (Phases 0–4) with parallel vertical-slice workers and horizontal specialist passes.
   - **Large (>100k LOC):** Scope to the target subsystem(s) or prioritize top risk modules by `churn × LOC × coupling` from Phase 0, and enforce explicit token/agent budgets.
4. **Separate facts from judgment:** Ground structural metrics in deterministic tools (Phase 0), then spend LLM reasoning on semantics, domain boundaries, invariants, and design tradeoffs.
5. **Respect existing architectural decisions:** Read project guidelines (`AGENTS.md` / `GEMINI.md`) and accepted ADRs (`docs/adr/`) before judging tradeoffs; distinguish *intentional tradeoffs* from *accidental drift*.

---

## Audit Workspace

Store all intermediate outputs in a dedicated scratch directory (e.g., `<artifact-dir>/audit/` or `.audit-scratch/` outside version control) so phases stay resumable and context stays clean:

```text
<audit-dir>/
├── 00-inventory.md              # Module LOC/test balance, ADR & doc index (+ fallback graph)
├── 00-inventory.json            # Machine-readable inventory metrics
├── skeleton/                    # Codeknit .skt structural map & edges (directory-tree)
├── 00-graph-analysis.skt        # Codeknit graph algorithms (cycles, hubs, god units, feature envy, shotgun surgery, ISP/SDP)
├── 00-hotspots.skt              # Codeknit git churn × graph importance + temporal coupling pairs
├── 00-fingerprints.skt          # Codeknit structural near-duplicate logic (normalized IR)
├── 00-lizard.txt                # Function length, CCN & param hotspots across all languages
├── 00-jscpd.txt                 # Exact copy-paste / duplication report across files & modules
├── 01-audit-plan.json           # Vertical slices, shared surfaces, focus questions (Phase 1)
├── slices/<slice-name>.md       # Capped (~1,000-word) brief per bounded context (Phase 2)
├── cross-cutting/
│   ├── ddd-context-map.md       # Bounded contexts, context map, ubiquitous language (Phase 3)
│   ├── correctness-coherence.md # Single source of truth, invariants, cross-view drift (Phase 3)
│   ├── maintainability.md       # Coupling, complexity, duplication, test boundaries (Phase 3)
│   └── flexibility-evolution.md # Ports/adapters, extensibility, roadmap readiness (Phase 3)
└── architecture-audit-report.md # Final Principal Architect report (Phase 4)
```

---

## Phase 0 — Deterministic Structural Discovery & Static Quality Checks (Zero LLM Context Cost)

Run the deterministic analyzers first to build a complete structural map and capture objective complexity, coupling, hotspot, and duplication metrics without burning LLM tokens on manual scanning:

1. **Structural map, graph analysis, hotspots & near-duplicates (`codeknit` — primary):**
   ```bash
   codeknit parse . <audit-dir>/skeleton --edges --output-mode directory-tree --clean
   codeknit graph analyze . -o <audit-dir>/00-graph-analysis.skt --top-n 30
   codeknit graph hotspots . --since 180d -o <audit-dir>/00-hotspots.skt --top-n 30
   codeknit fingerprint . -o <audit-dir>/00-fingerprints.skt
   ```
   *(If the repo has build/vendor directories not excluded by `.gitignore`, pass repeatable `--exclude` globs. If `codeknit` is not installed on the current machine, skip this step, note it in `<audit-dir>/00-inventory.md`, and rely on `inventory.py` below.)*

2. **Module LOC/test balance & ADR/doc index (`inventory.py` — always run; also serves as fallback graph):**
   ```bash
   python3 <skill-dir>/scripts/inventory.py --repo . --out-dir <audit-dir>
   ```

3. **Complexity, function length & parameter counts (`lizard` — BMS #1, #2, #4):**
   ```bash
   uvx lizard -C 12 -L 60 -a 5 -w --exclude '*/tests/*' --exclude '*.test.*' --exclude '*.spec.*' <src-dirs> > <audit-dir>/00-lizard.txt || true
   ```
   *(Use `lizard` directly if installed; pass the repo's production source directories, e.g., `backend/app frontend/src`.)*

4. **Copy-paste / duplication detection (`jscpd` — BMS #3):**
   ```bash
   npx --yes jscpd --min-lines 10 --min-tokens 50 --ignore '**/node_modules/**,**/dist/**,**/.venv/**,**/tests/**,**/*.test.*,**/*.spec.*' --reporters consoleFull <src-dirs> > <audit-dir>/00-jscpd.txt || true
   ```
   *(Use `jscpd` directly if installed.)*

If `uvx`/`npx` or network access is unavailable for `lizard` or `jscpd`, record the skipped check in `<audit-dir>/00-inventory.md` and continue. Additional CI boundary tools (`tach`, `dependency-cruiser`) are documented in [references/structural-tools.md](./references/structural-tools.md).

**Verify:** Confirm `<audit-dir>/00-inventory.md` plus the generated `codeknit` (`.skt`), `00-lizard.txt`, and `00-jscpd.txt` outputs exist (or note any skipped tool) before proceeding to Phase 1.

---

## Phase 1 — Architectural Framing & Partition Plan (Coordinator)

Read **only** high-level orientation material (target <12k tokens):
- `<audit-dir>/00-inventory.md` (module footprint, test balance, ADR/doc index)
- `<audit-dir>/00-graph-analysis.skt` and `<audit-dir>/00-hotspots.skt` (cycles, hubs, god units, temporal coupling, hotspots)
- Project rules (`AGENTS.md`, `GEMINI.md`, `README.md`)
- Architecture docs (`docs/high-level-design.md` or equivalent) and ADR titles/decisions (`docs/adr/`)
- Any user-specified focus (e.g., a GitHub issue, upcoming milestone, or known pain point)

Write `<audit-dir>/01-audit-plan.json` containing:
- `scope_goals`: Specific questions this audit must answer.
- `vertical_slices`: 4–12 cohesive bounded-context slices (~3k–6k LOC each). Pair backend module + matching frontend feature into the **same** vertical slice whenever both exist so one reviewer sees the full domain contract end-to-end.
- `shared_surfaces`: Core infrastructure (DB/migrations, shared ports/models, API router, frontend shell/store, test harness) assigned as its own slice or to the appropriate horizontal auditor.
- `priority_hotspots`: Top high-churn / high-coupling / oversized files to inspect closely.

---

## Phase 2 — Parallel Vertical-Slice Audits (Isolated Context Windows)

For medium/large repos, fan out **one fresh, read-only agent per vertical slice** so every agent can read its assigned slice thoroughly without context degradation:

- **In Antigravity:** Prefer `run_workflow` with `parallel(slices, ...)` and `with_budget(max_tokens=..., max_agents=..., max_seconds=...)` (or parallel `invoke_subagent` with `TypeName="research"` for smaller slice counts).
- **In other agent harnesses:** Spawn parallel read-only subagents, or run slices sequentially writing each brief to disk and clearing context between slices.

Give each slice agent **only**:
1. The 1-page architectural context + `scope_goals` from Phase 1.
2. Its exact file list (1 vertical slice), its matching `.skt` skeleton files under `<audit-dir>/skeleton/` (if generated), its edges from `00-inventory.md`, and any lines matching its slice from `00-lizard.txt`, `00-jscpd.txt`, and `00-fingerprints.skt`.
3. [references/ddd-rubric.md](./references/ddd-rubric.md), [references/maintainability-rubric.md](./references/maintainability-rubric.md), and the **Slice Brief Schema** in [references/report-template.md](./references/report-template.md).

**Hard output cap:** Each slice agent returns a concise, structured brief (**≤1,000 words**) saved to `<audit-dir>/slices/<slice-name>.md`. The coordinator must **not** read all raw slice files—only these distilled briefs.

---

## Phase 3 — Parallel Cross-Cutting Horizontal Audits

The highest-impact architectural flaws live **between** bounded contexts (assumption drift, parallel engines, leaky persistence, vocabulary collisions, unbalanced modules). Fan out **4 read-only specialist agents** in parallel.

Give each specialist **only**:
- `<audit-dir>/00-inventory.md` + `<audit-dir>/00-graph-analysis.skt` + `<audit-dir>/00-hotspots.skt` (plus `<audit-dir>/00-fingerprints.skt`, `<audit-dir>/00-lizard.txt`, and `<audit-dir>/00-jscpd.txt` for the **Correctness & Coherence** and **Maintainability & Test Boundaries** specialists)
- All distilled `<audit-dir>/slices/*.md` briefs (~8k–15k tokens total)
- Its specific rubric file below

Instruct specialists to open raw source files **only** for targeted spot-checks to verify suspected cross-boundary issues:

| Specialist | Primary Rubric | Focus |
| :--- | :--- | :--- |
| **1. DDD & Ubiquitous Language** | [references/ddd-rubric.md](./references/ddd-rubric.md) | Bounded contexts, Core/Supporting/Generic subdomains, Context Map patterns (ACL, Published Language, Shared Kernel, Customer-Supplier), vocabulary drift across DB/API/UI/ADRs, aggregate ownership across contexts. |
| **2. Correctness & Coherence** | [references/correctness-coherence-rubric.md](./references/correctness-coherence-rubric.md) | Single source of truth ("One Model, Many Views"), duplicated assumptions/constants, parallel calculation engines, state sync vs. ephemeral overrides, invariant gaps, numeric/type discipline, determinism, migrations. |
| **3. Maintainability & Test Boundaries** | [references/maintainability-rubric.md](./references/maintainability-rubric.md) | Cross-module coupling & cycles, component balance (god modules), cross-slice duplication, bloated interfaces, complexity hotspots, test-boundary fidelity (public boundary vs. brittle internal mocks). |
| **4. Flexibility & Roadmap Readiness** | [references/ddd-rubric.md](./references/ddd-rubric.md) + [references/maintainability-rubric.md](./references/maintainability-rubric.md) | Port/Adapter purity, lock-in risks (DB, vendor APIs, UI state framework), pluggability, and friction against upcoming roadmap slices or stated architectural goals. |

Save each specialist's output (**≤1,200 words**) to `<audit-dir>/cross-cutting/<name>.md`.

---

## Phase 4 — Principal Architect Synthesis & Verification (Coordinator)

Read the 4 cross-cutting reports and skim slice briefs only where needed:

1. **Deduplicate & connect root causes:** Group symptoms that share one structural root cause (e.g., 4 UI bugs tracing back to missing canonical context + duplicated client state).
2. **Trust-but-verify:** Before finalizing, directly inspect the cited `file:line` in source code for **every P0 and P1 finding** to eliminate false positives or stale claims.
3. **Write `<audit-dir>/architecture-audit-report.md`** following [references/report-template.md](./references/report-template.md):
   - Executive Summary & 5-Dimension Scorecard (Maintainability, Understandability, Flexibility, Correctness, DDD Alignment)
   - Current vs. Target Context Map (Mermaid diagram)
   - Prioritized Findings (P0–P3) with exact evidence, root cause, architectural impact, concrete recommendation, and Effort/Impact rating
   - Target Architecture Blueprints for any systemic refactor (e.g., canonical domain context, shared reactive store, port boundaries)
   - Proposed ADRs & Sequenced Action Plan (what to do *now* before the next feature slice vs. what to defer)
4. **Optional red-team pass:** If the audit proposes major structural changes or new ADRs, run `/agy-review` (if available) against `architecture-audit-report.md` to stress-test assumptions before sharing or opening issues.

---

## Reference Files

- [references/ddd-rubric.md](./references/ddd-rubric.md) — Strategic & Tactical DDD criteria
- [references/maintainability-rubric.md](./references/maintainability-rubric.md) — Clean Code, SOLID, 10 BMS principles & test boundaries
- [references/correctness-coherence-rubric.md](./references/correctness-coherence-rubric.md) — Single source of truth, invariants, determinism & data integrity
- [references/report-template.md](./references/report-template.md) — Slice brief schema & final Architect Report template
- [references/structural-tools.md](./references/structural-tools.md) — Optional open-source structural discovery & static analysis tools
- [scripts/inventory.py](./scripts/inventory.py) — Zero-dependency static inventory & import graph generator
