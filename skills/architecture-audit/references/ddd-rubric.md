# Domain-Driven Design (DDD) Audit Rubric

Use this rubric in **Phase 2** (within a single vertical slice) and **Phase 3** (across bounded contexts).

---

## 1. Strategic DDD

### 1.1 Bounded Contexts & Subdomain Classification
- **Cohesion:** Does each module/feature correspond to a single cohesive business capability (bounded context), or does it mash unrelated responsibilities together?
- **Subdomain tiering:** Are **Core** (differentiating domain logic), **Supporting** (custom glue/workflow), and **Generic** (auth, backups, config, standard CRUD) subdomains clearly distinguished?
  - *Red flag:* Heavy architectural ceremony in a Generic subdomain while Core domain logic is tangled in controllers, scripts, or UI components.
- **Vertical alignment:** Do backend modules, database tables, API routes, and frontend features share the same bounded-context boundaries, or does one conceptual change force edits across 4+ unrelated folders?

### 1.2 Ubiquitous Language
- **Vocabulary consistency:** Does the same domain concept carry the exact same name across:
  1. Domain models & function names
  2. Database tables & columns
  3. API payloads & routes
  4. UI labels & tooltips
  5. ADRs & architecture docs
- **Silent synonyms:** Watch for multiple names for the same concept (e.g., `expected_age` vs. `end_age` vs. `planning_horizon` vs. `longevity_age`).
- **Context collisions (false cognates):** Watch for one word meaning different things in two contexts without explicit translation (e.g., `target` meaning budget category target in Spending vs. withdrawal ceiling in Guardrails).

### 1.3 Context Mapping & Integration Boundaries
Identify the actual relationship between every pair of interacting contexts and check whether it is **intentional** or **accidental**:
- **Shared Kernel:** Small, explicitly owned shared domain model/context (good only when intentionally governed and kept minimal).
- **Customer / Supplier or Published Language:** Upstream context exposes a stable, explicit DTO/protocol/service contract; downstream consumes only that public surface.
- **Anti-Corruption Layer (ACL):** External systems (third-party APIs, brokerages, YNAB, LLMs, legacy schemas) are translated at the edge so external models never leak into core domain types.
- **Open Host Service / Read Model:** Cross-context queries use explicit read models or projections rather than reaching into another module's storage tables.
- *Red flags:*
  - Direct cross-module imports of private helpers, ORM models, or raw SQL queries against tables owned by another context.
  - Bidirectional ("ball of mud") dependencies between two domain contexts.
  - External API payload shapes passed straight through to domain engines or UI state.

---

## 2. Tactical DDD

### 2.1 Aggregates, Entities & Invariants
- **Aggregate root ownership:** Is every business invariant enforced consistently through an Aggregate Root or domain constructor—never bypassed by ad-hoc SQL updates, partial patches, or UI-only checks?
- **Aggregate sizing:** Are aggregates appropriately small (transactional consistency boundary) rather than giant "god entities" that load and lock the entire household/account state?
- **Identity vs. immutability:** Are **Entities** (mutable identity over time) clearly distinguished from **Value Objects** (immutable, equality-by-value, self-validating)?

### 2.2 Value Objects & Primitive Obsession
- Are critical domain concepts represented as typed Value Objects rather than raw `float`, `str`, or bare `int`?
  - Examples: `Money`/`Decimal` with currency/precision, `Percentage`/`BasisPoints`, `AgeRange`, `TaxYear`, `AssetAllocation` (sum-to-100% invariant).
- Do Value Objects validate invariants on construction so invalid states are unrepresentable?

### 2.3 Domain Behavior vs. Anemic Domain Models
- **Rich vs. anemic models:** Is domain behavior located near the domain types it operates on, or are domain models passive data bags while 500-line service functions or UI components perform all business rules?
- **Domain Services:** Are stateless Domain Services reserved for pure domain operations that naturally span multiple aggregates (e.g., cash-flow projection, tax optimization) rather than acting as dumping grounds?
- **Application Services / Routers:** Are HTTP routes / CLI handlers thin orchestrators (parse input → invoke domain/application service → serialize response), with zero embedded business rules?

### 2.4 Repositories, Ports & Infrastructure Isolation
- Does domain logic depend strictly on abstract **Ports / Protocols / Repository interfaces** rather than concrete SQLite/SQL/HTTP/SDK/LLM clients?
- Can core domain calculations be executed and tested purely in memory without booting HTTP servers, databases, or network mocks?
