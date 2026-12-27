# Maintainability, Clean Code, SOLID & Test-Boundary Rubric

Use this rubric in **Phase 2** (within a vertical slice) and **Phase 3** (cross-cutting coupling, balance, and test quality).

---

## 1. The 10 Building Maintainable Software (BMS) Principles

Evaluate both **production code** and **test code**:

1. **Write short units of code:** Flag functions, methods, or UI components that exceed ~40–60 lines of non-trivial logic or mix multiple responsibilities (e.g., data fetching + business calculation + rendering). Ground findings in `00-lizard.txt` (`-L 60` NLOC warnings).
2. **Write simple units of code:** Flag deep nesting (>3 levels), high cyclomatic complexity (`CCN > 12` in `00-lizard.txt`), tangled conditionals, or boolean flag parameters that could be simplified with early returns, polymorphism, or pure helpers.
3. **Write code once (DRY for knowledge, not accidental similarity):** Flag duplicated domain rules, formulas, default constants, validation logic, or boilerplate state plumbing repeated across files or modules. Cross-reference `00-jscpd.txt` (exact clones) and `00-fingerprints.skt` (normalized structural near-duplicates)—distinguish meaningful domain/logic duplication from harmless structural boilerplate.
4. **Keep unit interfaces small:** Flag functions/constructors/components with sprawling parameter lists (`>5` params in `00-lizard.txt`) that should accept a cohesive typed domain object or config struct.
5. **Separate concerns in modules:** Flag "god files" (>400–600 LOC), god classes/functions (`00-graph-analysis.skt`), feature envy, or mixed-domain files combining persistence, transport, business math, and formatting.
6. **Couple architecture components loosely:** Flag tight fan-out/fan-in hubs, circular imports, shotgun surgery, stable-dependency/layer violations (`00-graph-analysis.skt`), high temporal coupling across unrelated modules (`00-hotspots.skt`), concrete-class dependencies where a Port/Protocol belongs, and reach-through into another module's internals or DB tables.
7. **Keep architecture components balanced:** Check module size distribution (`00-inventory.md`) and instability / main-sequence balance (`00-graph-analysis.skt`). Flag when one central module absorbs 40%+ of the codebase while sibling modules are hollow shells or vice versa.
8. **Keep your codebase small:** Flag dead code / orphan candidates (`00-graph-analysis.skt`), unused exports/endpoints, speculative abstractions ("just-in-case" hooks/factories with 1 implementation), commented-out blocks, and orphaned legacy paths.
9. **Automate pipeline and tests:** Check whether architectural constraints, type checks, lints, and key tests are enforced automatically in CI (or could be enforced via static rules like `tach` / `dependency-cruiser`).
10. **Write clean code:** Flag misleading names, magic numbers without domain meaning, cryptic abbreviations without explanation, silent exception swallowing, and inconsistent conventions.

---

## 2. SOLID Principles Check

- **Single Responsibility (SRP):** Does each module/class/component have one clear reason to change (one actor/business capability)?
- **Open/Closed (OCP):** Can new domain variants (e.g., new strategy, tax rule, data source, account type) be added by extension/registration rather than editing `if/elif` chains scattered across 6 files?
- **Liskov Substitution (LSP):** Do adapter implementations honor the exact contract, error semantics, and edge cases of their Port/Protocol?
- **Interface Segregation (ISP):** Are Ports, DTOs, and frontend props narrowly scoped, or are consumers forced to pass/mock giant "everything" objects?
- **Dependency Inversion (DIP):** Do high-level domain policies depend on abstractions (Ports) rather than low-level infrastructure (SQLite, `httpx`, LLM SDKs, browser storage)?

---

## 3. Understandability & Cognitive Load

- **Time-to-comprehend:** Can a new engineer trace a primary user flow (UI → API → Application Service → Domain Engine → Storage) in under 5 minutes without jumping through excessive indirection or implicit magic?
- **Explicit data flow:** Is state flow predictable (single direction, explicit inputs/outputs), or are values mutated implicitly across callbacks, effects, and global caches?
- **Documentation truthfulness:** Do `README`, `high-level-design.md`, and ADRs match the actual code, or has the implementation silently drifted away from documented architecture?

---

## 4. Test-Boundary Fidelity

- **Meaningful boundaries:** Are acceptance/integration tests driven through the public boundary (HTTP API, CLI, public service entry point) against real internal components and isolated storage—mocking *only* external boundaries?
- **Over-mocking & brittle tests:** Flag tests that mock internal private helpers, assert on internal call counts, or duplicate production formulas so tests pass even when the architecture breaks.
- **UI test isolation:** Is the UI tested cleanly as an independent component (strict typecheck/build + curated key user journeys against mocked API boundaries)?
- **Coverage of critical invariants:** Are complex/financially critical deterministic engines verified against clear boundary conditions, edge cases, and cross-module consistency invariants?
