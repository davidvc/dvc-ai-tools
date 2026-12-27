# Structural Discovery & Static Quality Tools

Phase 0 runs four **standard checks** out of the box (`codeknit`, `scripts/inventory.py`, `lizard`, and `jscpd`). To turn audit findings into **automated CI architecture gates**, pair them with the boundary enforcers in Section 2.

## 1. Standard Phase 0 Checks (Run by Default)

| Tool | Ecosystem | What It Checks | Standard Command |
| :--- | :--- | :--- | :--- |
| **`codeknit`** (`awslabs/codeknit`) | Multi-language (12 langs: Python, TS/TSX, JS, Go, Java, Rust, C/C++, C#, Ruby, PHP, Scala) | Compact `.skt` structural map + call/import edges (`parse --edges`), 20+ structural graph algorithms (`graph analyze`: cycles, hubs, orphans, god units, instability, shotgun surgery, feature envy, ISP/SDP), git churn × graph hotspots + temporal coupling (`graph hotspots`), and normalized structural near-duplicate detection (`fingerprint`). | `codeknit parse . <audit-dir>/skeleton --edges --output-mode directory-tree --clean`<br>`codeknit graph analyze . -o <audit-dir>/00-graph-analysis.skt --top-n 30`<br>`codeknit graph hotspots . --since 180d -o <audit-dir>/00-hotspots.skt --top-n 30`<br>`codeknit fingerprint . -o <audit-dir>/00-fingerprints.skt` |
| **`scripts/inventory.py`** | Zero-dep Python stdlib + `git` | Module Prod/Test LOC balance, ADR & doc index, and zero-dependency fallback import graph/churn report when `codeknit` is unavailable. | `python3 <skill-dir>/scripts/inventory.py --repo . --out-dir <audit-dir>` |
| **`lizard`** | Multi-language | Function-level NLOC, Cyclomatic Complexity (CCN), and parameter counts (BMS Principles #1, #2, #4). | `uvx lizard -C 12 -L 60 -a 5 -w <src-dirs> > <audit-dir>/00-lizard.txt` |
| **`jscpd`** | Multi-language (220+ langs) | Exact copy-paste / duplicated code blocks across files and modules (BMS Principle #3). | `npx --yes jscpd --min-lines 10 --min-tokens 50 --reporters consoleFull <src-dirs> > <audit-dir>/00-jscpd.txt` |

## 2. Optional CI Boundary Enforcement & Alternative Map Tools

| Tool | Ecosystem | Best For | Typical Invocation |
| :--- | :--- | :--- | :--- |
| **`tach`** (`tach-org/tach`) | Python (Rust CLI) | Modular monolith boundary enforcement, explicit public interfaces, circular-dep checks, and module graphs in CI. | `uvx tach show --mermaid` / `uvx tach check` |
| **`dependency-cruiser`** | TypeScript / JS | Import dependency graph, circular dependency detection, and strict feature-slice boundary rules in CI. | `npx dependency-cruiser src --output-type err-long` |
| **`grimp` / `import-linter`** | Python | Programmatic import graph analysis & layered/DDD contract assertions in CI. | `uvx import-linter` |
| **`repomix` (`--compress`)** | Multi-language | Single-file Tree-sitter skeleton alternative when `codeknit` is unavailable. | `npx repomix --compress --style markdown --output <audit-dir>/repomix-compressed.md` |
| **`depwire`** | TS/JS/Python/Go | Interactive Tree-sitter symbol & dependency graph exposed as an MCP server for repeated deep refactors. | Configure as MCP server |

## Recommended Stack

- **Every audit (Phase 0):** `codeknit` (structural map, graph analysis, temporal-coupling hotspots, near-duplicate fingerprints) + `inventory.py` (module LOC/test balance & ADR/doc index) + `lizard` + `jscpd`.
- **Ongoing CI gates (after the audit):** `lizard` + `jscpd` for maintainability metrics, and `tach` (Python) + `dependency-cruiser` (TypeScript) to enforce bounded-context rules on every PR.
