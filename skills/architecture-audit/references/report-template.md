# Audit Output Templates

Use these exact structures to keep Phase 2 briefs compact and Phase 4 reports consistent and actionable.

---

## 1. Phase 2 — Vertical-Slice Brief Schema (`slices/<slice>.md`)

**Hard cap: ≤1,000 words per slice.** No raw code dumps—use concise evidence with `file:line`.

```markdown
# Slice Brief: <slice-name>

- **Files Reviewed:** <count> files (~<LOC> LOC) — backend: `<paths>`, frontend: `<paths>`
- **Subdomain Type:** Core | Supporting | Generic (and why in 1 line)
- **Primary Responsibility:** <1–2 sentences>

## 1. Public Contract & Owned State
- **API / Public Entrypoints:** <routes, exported services, protocols>
- **Owned Tables / Aggregates / Value Objects:** <table/model names & key invariants>
- **Frontend State Ownership:** <what this feature fetches, caches, mutates, or copies into local state>

## 2. Dependencies & Integration Edges
- **Inbound (who depends on this slice):** <modules/features>
- **Outbound (what this slice imports/calls/queries):** <modules, tables, external APIs>
- **Boundary Leaks (if any):** <direct internal imports, cross-context table queries, external types leaking in — cite `file:line`>

## 3. Ubiquitous Language Glossary (Observed Terms)
| Concept | Backend / DB Term | API Term | Frontend / UI Term | Notes / Drift |
| :--- | :--- | :--- | :--- | :--- |

## 4. Shared Assumptions, Hardcoded Defaults & Parallel Logic
- List every shared domain input consumed or defaulted here (cite `file:line`).
- Note any local calculation/projection logic that overlaps with other slices.

## 5. Top Findings (Max 6, Prioritized)
For each finding:
- **[P0|P1|P2|P3] [<DDD|Maintainability|Flexibility|Correctness>] <Short Title>**
  - **Evidence:** `path/to/file.py:120-145`
  - **Issue:** <1–2 sentences on concrete flaw & why it matters>
  - **Recommendation:** <1–2 sentences on concrete fix>
```

---

## 2. Phase 4 — Final Principal Architect Report (`architecture-audit-report.md`)

```markdown
# Architecture & DDD Audit Report — <Project Name>

- **Date:** YYYY-MM-DD
- **Scope / Trigger:** <Issue / Milestone / Full Repo>
- **Codebase Footprint:** <files>, <LOC>, <modules/features>, <ADRs reviewed>
- **Overall Verdict:** Healthy | Solid with Targeted Debt | Needs Structural Alignment Before Next Milestone | High Architectural Risk

## 1. Executive Summary
- 3–5 bullet synthesis of what is working well (strengths to preserve) and the 2–4 systemic root causes that matter most right now.

## 2. Architecture Health Scorecard
| Dimension | Rating (1–5) | Summary Assessment | Key Risk |
| :--- | :---: | :--- | :--- |
| **Maintainability** | | | |
| **Understandability** | | | |
| **Flexibility** | | | |
| **Correctness & Coherence** | | | |
| **DDD Alignment** | | | |

## 3. Bounded Contexts & Context Map

### Subdomain Classification
| Bounded Context | Tier (Core / Supporting / Generic) | Backend Module(s) | Frontend Feature(s) | Primary Aggregates / Data |
| :--- | :--- | :--- | :--- | :--- |

### Current vs. Target Context Map
Include a concise `mermaid` `flowchart LR` showing current coupling/leaks and a second `flowchart LR` showing the proposed target boundaries (explicit Shared Kernel / Published Language / ACL / Ports).

## 4. Ubiquitous Language Drift Table
| Domain Concept | Current Variants (with `file:line`) | Impact | Recommended Canonical Term |
| :--- | :--- | :--- | :--- |

## 5. Prioritized Findings

Severity definitions:
- **P0 (Critical / Correctness or Systemic Blocker):** Actively produces wrong/contradictory results, breaks invariants, or blocks the next milestone safely.
- **P1 (High / Structural Debt):** Significant coupling, duplicated engines, or boundary leaks that compound cost on every new feature.
- **P2 (Medium / Maintainability & Clarity):** Local complexity, oversized units/modules, vocabulary inconsistencies, or test-boundary gaps.
- **P3 (Low / Polish):** Minor cleanup, dead code, or low-risk hygiene.

For each finding (grouped by P0 → P3):
### [P#] <Finding Title>
- **Dimensions:** <DDD / Maintainability / Flexibility / Correctness>
- **Impact / Effort:** High/Med/Low Impact · S/M/L Effort
- **Evidence:** `<file:line>`, `<file:line>` (verified directly in code)
- **Root Cause & Why It Matters:** <concise explanation>
- **Concrete Recommendation:** <specific target design, interfaces, or refactoring steps>

## 6. Target Architecture Blueprint(s)
For any P0/P1 systemic recommendation (e.g., canonical domain context resolver, shared reactive store, port refactor), sketch the exact boundary contract, ownership rules, and data flow so implementation issues can be scoped directly from this section.

## 7. Proposed ADRs & Sequenced Action Plan
Respect short-backlog discipline: separate **Do Now (Before Next Milestone)** from **Do Next** and **Defer / Monitor**.

| Priority | Action Type (ADR / Issue / Guardrail) | Proposed Title | Addresses Finding(s) | Effort |
| :--- | :--- | :--- | :--- | :---: |
```
