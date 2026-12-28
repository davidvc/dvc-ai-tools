# Global Agent Instructions

These default working agreements apply across all projects unless a project-specific `AGENTS.md` or `GEMINI.md` explicitly overrides them.

## 1. Acceptance-Test-First Development (Red → Green → Refactor)
- **Write failing acceptance tests first:** At the start of every slice, feature, or user story, write failing acceptance tests first and run them to verify they fail before writing production implementation code.
- **Living-specification tests in the native test runner:** Write BDD-style tests using the project's native test framework with clear, domain-readable test names and Given / When / Then structure. Do not introduce a separate BDD framework (e.g., Cucumber/Behave/Gherkin) or a separate test-plan document unless the project already uses one—the well-named acceptance tests themselves are the living specification.
- **Test at meaningful boundaries:**
  - Drive the bulk of acceptance testing through the application's public boundary (e.g., HTTP API, CLI, or service entry point) against real internal components and isolated test storage, mocking or faking **only** external boundaries (third-party APIs, external services, clocks, notifications). Never mutate private service attributes (`app.state.*._internal`) or invoke private helpers in acceptance tests—seed state through public APIs, inject fakes strictly through the composition root, and reset global client stores/caches in `afterEach`.
  - When a change touches shared assumptions, derived fields, or cross-module data, add at least one cross-context acceptance test verifying parity across all consuming endpoints or views.
  - When a project includes a UI, treat it as a separate component tested independently (build/type checks plus a small, curated set of key user journeys with mocked external/API dependencies).
  - Write unit tests **selectively** for complex or critical subsystems, testing strictly through each subsystem's **public interface**.

## 2. Branch, Pull Request & CI Merge Policy
- **Sync `main` before starting work:** Always fetch and update the default branch (e.g., `git fetch origin main && git pull --ff-only origin main`) before inspecting code, answering questions about what is deployed, or creating a new branch, so you never build on or reason from a stale checkout.
- **Code & tests via branch + PR:** Whenever writing or modifying application code, tests, scripts, or CI workflows, create a descriptive branch off the default branch (e.g., `main`), commit cleanly, push the branch, and open a Pull Request (e.g., via `gh pr create`) for review before merging. Do not commit code or tests directly to `main`.
- **One PR at a time:** Work multi-step plans one pull request at a time—finish a step, open its PR, stop and report, and wait for user review before building the next step on top. Do not stack branches or open multiple PRs at once.
  - *Exception:* When the user explicitly asks to build multiple tickets in parallel (e.g., via separate worktrees/agents), each PR may be merged once CI checks pass and conflicts are resolved, while keeping deployments to any shared environment serialized (one at a time, never from individual feature branches).
- **Docs-only changes:** Pure documentation, planning docs, ADRs, and agent instruction updates (e.g., `docs/`, `AGENTS.md`) do not need user review unless requested. Commit directly to the default branch when allowed; if branch protection requires status checks and blocks direct pushes, open a PR, wait for checks to pass, merge it yourself, and report that it is done.
- **CI Merge Gate:** All automated tests, type checks, builds, and CI checks must pass before merging to avoid breaking working software.

## 3. Architecture, Privacy & Safety Guardrails
- **Record decisions as ADRs with `adr-tools`:** Keep architectural and design decisions in one canonical place (`docs/adr/`), with **one separate ADR per decision**, managed via `adr-tools` (`adr init docs/adr` if not yet initialized, `adr new "<Title>"`, `adr new -s <N> "<Title>"` to supersede).
  - Before writing or modifying application code, scan all accepted ADRs in `docs/adr/` (and any architecture docs) and follow their decisions.
  - Record detailed decisions in their ADR (or the project's canonical decision log) rather than duplicating them across multiple documents; whenever an implementation departs from a high-level design doc or accepted ADR, update the doc or supersede the ADR in the same PR so architecture documentation stays truthful.
- **No stopgap workarounds for missing access:** Do not plan or build temporary workarounds for missing service or environment access (e.g., recorded HTTP fixtures instead of real integration/UAT tests, or fallback authentication paths). Plan against the real target environment and note what is waiting on access, as stopgaps create throwaway work and stale docs.
- **Respect architectural boundaries & determinism:** Honor explicit port/adapter and module boundaries. Keep deterministic business logic tested and decoupled from non-deterministic services (such as LLMs). Inject clocks/time providers into business logic rather than calling wall-clock functions (`date.today()`, `datetime.now()`) directly, and never execute DB initialization, I/O, or app construction at module import time (use factory entrypoints).
- **Domain-Driven Design (DDD):**
  - **Bounded Contexts & Subdomains:** Organize modules around cohesive bounded contexts and distinguish Core, Supporting, and Generic subdomains—invest the deepest modeling rigor in Core domains.
  - **Ubiquitous Language:** Use one consistent, domain-precise vocabulary across code, database schemas, API contracts, UI labels, and ADRs; eliminate silent synonyms and cross-context term collisions.
  - **Explicit Context Mapping:** Communicate across bounded contexts only through explicit contracts (Ports/Protocols, Published Language DTOs, Anti-Corruption Layers for external systems, or intentional Shared Kernels)—never reach into another context's internal models or persistence tables.
  - **Aggregates, Value Objects & Domain Behavior:** Enforce domain invariants inside Aggregate Roots and immutable, self-validating Value Objects (e.g., typed money, percentages, date/age ranges) rather than scattering checks across controllers, services, or UI. Never bypass model validators on updates (e.g., unvalidated `model_copy(update=...)`), and wrap multi-aggregate or multi-repository writes in a single transaction. Avoid anemic domain models and god services; use stateless Domain Services only for pure calculations or operations spanning multiple aggregates.
- **Privacy & secrets:** Never commit secrets, `.env` files, API/auth tokens, personal or sensitive data, or local data dumps/databases to version control.
- **Short backlog discipline:** Focus strictly on the active task, issue, or slice—do not prematurely build speculative features or over-specify future work.

## 4. Clean Code, SOLID & Maintainable Software Principles
Apply **Clean Code**, **SOLID**, and the **10 Building Maintainable Software principles** equally to **both production code and test code**:
1. **Write short units of code:** Keep functions, methods, and UI components short and focused on a single clear responsibility.
2. **Write simple units of code:** Minimize branching, nesting, and cyclomatic complexity; prefer early returns and pure helper functions.
3. **Write code once:** Eliminate duplication by extracting shared logic or reusable primitives when the same pattern repeats.
4. **Keep unit interfaces small:** Pass concise, cohesive parameter lists or typed domain objects rather than sprawling argument lists.
5. **Separate concerns in modules:** Keep each module and file cohesive around a single responsibility (no god modules or mixed-domain files).
6. **Couple architecture components loosely:** Depend on abstract interfaces/ports and public module interfaces—never reach into another module's internals or private storage structures.
7. **Keep architecture components balanced:** Distribute responsibilities evenly across well-scoped modules instead of growing one giant central module.
8. **Keep your codebase small:** Avoid speculative features, dead code, and unnecessary abstractions; delete unused code promptly.
9. **Automate development pipeline and tests:** Rely on automated tests and CI checks on every change rather than manual verification alone.
10. **Write clean code:** Use clear, domain-meaningful names, avoid leftover comments/dead code, and leave every touched module cleaner than you found it.

## 5. Composing Emails
- **HTML + open in browser tab:** Whenever the user asks to compose an email, write it as a clean, copy-paste-friendly HTML file with simple formatting and no Subject line (suitable for pasting into an email client) in a scratch/temp location outside the git repo, and open it in a new browser tab (`open <path>.html`).
