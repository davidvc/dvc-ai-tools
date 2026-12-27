# Correctness, Coherence & Data Integrity Rubric

Use this rubric primarily in **Phase 3 (Correctness & Coherence Specialist)** and whenever inspecting core domain engines or state management in **Phase 2**.

---

## 1. Single Source of Truth ("One Model, Many Views")

- **Fragmented assumption ownership:** Identify any shared planning/business input (e.g., rates, horizons, targets, tax parameters, user settings, feature config) that is read from different places, defaulted differently, or persisted inconsistently across modules.
- **Hardcoded fallback drift:** Flag hardcoded numeric/domain defaults inside feature modules or UI components (e.g., fallback growth rate, end age, tax rate, threshold) that silently override or diverge from canonical settings.
- **Derived value staleness:** Flag derived fields persisted separately from their source inputs (e.g., storing both `expected_age` and `longevity_adjustment_years`) where updating one can leave the other stale.
- **Parallel calculation engines:** Flag multiple modules answering overlapping domain questions with independent projection/pricing/scoring loops that disagree on which factors are included (e.g., expenses, taxes, fees, inflation, rounding).
  - Where two views *intentionally* use different lenses (e.g., stochastic vs. deterministic), verify that shared inputs are identical and modeling differences are explicit and documented.

---

## 2. State Consistency & Client/Server Synchronization

- **Duplicated client state:** Flag frontend tabs/views that each fetch shared entities into separate local `useState` copies and rely on fragile manual invalidation lists to stay in sync.
- **Canonical state vs. ephemeral overrides (What-Ifs):** Verify that temporary local experiments/previews are clearly isolated from saved canonical state, cannot accidentally corrupt persisted state, and reset predictably.
- **Write-path coherence:** When a canonical value is updated from any authorized view, does it persist once, invalidate/update all dependent views, and trigger recalculation deterministically?

---

## 3. Domain Invariants, Precision & Determinism

- **Numeric & unit safety:** In financial, scientific, or billing domains, flag floating-point (`float`/`number`) arithmetic where exact decimal/integer minor units are required, implicit percentage-vs-decimal confusion (`5` vs `0.05`), or mixed nominal vs. real (inflation-adjusted) units.
- **Determinism boundary:** Verify that core business/financial calculations are deterministic, reproducible (explicit seeds/clocks where randomness or dates enter), and never delegated to non-deterministic LLMs.
- **Edge-case & boundary correctness:** Check empty states, zero/negative values, leap years/age boundaries, partial inputs, and ordering assumptions (e.g., tax brackets, waterfall priority).
- **Error handling:** Flag silent fallbacks that mask real failures with plausible-looking fake numbers, swallowed exceptions, or partial writes without transactional atomicity.

---

## 4. Persistence, Schema & Reference Data Integrity

- **Migration safety:** Are schema changes forward-only, reproducible, and safe against data loss? Are table schemas consistent with domain models?
- **Reference data versioning:** Are external tables/rules (tax brackets, mortality tables, fee schedules, policy rules) versioned, sourced, and cleanly separated from user transactional data?
- **Privacy & security boundaries:** Check for accidental logging/persistence of secrets, PII/financial data leaks across tenant/export/LLM boundaries, or overly permissive endpoints.
