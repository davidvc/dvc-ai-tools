#!/usr/bin/env python3
"""Zero-dependency structural inventory & dependency graph generator for architecture audits.

Outputs:
  - <out-dir>/00-inventory.md   Compact Markdown fact sheet (~2-4k tokens)
  - <out-dir>/00-inventory.json Machine-readable module metrics & import graph
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import posixpath
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

SOURCE_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".go", ".rs", ".java", ".kt", ".cs", ".rb", ".php", ".swift", ".sql",
}
TEST_MARKERS = ("test_", "_test.", ".test.", ".spec.", "/tests/", "/__tests__/")
IGNORE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".next", ".nuxt", "coverage", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "target", "vendor", ".idea", ".vscode", ".audit-scratch",
}
TS_IMPORT_RE = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\)"""
)
BRANCH_NODES = (
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler,
    ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension,
)


@dataclass(frozen=True)
class FunctionMetric:
    file: str
    name: str
    line: int
    lines: int
    args: int
    complexity: int


def list_repo_files(repo: Path) -> list[str]:
    """List tracked + non-ignored untracked files using git, falling back to os.walk."""
    try:
        proc = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
        return sorted(
            line.strip()
            for line in proc.stdout.splitlines()
            if line.strip() and (repo / line.strip()).is_file()
        )
    except (subprocess.SubprocessError, OSError):
        files: list[str] = []
        for root, dirs, names in os.walk(repo):
            dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS)
            for name in sorted(names):
                full = Path(root) / name
                files.append(full.relative_to(repo).as_posix())
        return files


def is_test_file(rel_path: str) -> bool:
    lower = f"/{rel_path.lower()}"
    return any(marker in lower for marker in TEST_MARKERS)


def classify_module(rel_path: str) -> str:
    """Group a file path into a readable logical module bucket."""
    parts = rel_path.split("/")
    for anchor in ("modules", "features", "domains", "contexts", "services", "packages", "apps"):
        if anchor in parts:
            idx = parts.index(anchor)
            if idx + 1 < len(parts) - 1:
                prefix = parts[0] if idx > 0 else anchor
                return f"{prefix}/{anchor}/{parts[idx + 1]}"
    if len(parts) >= 3:
        return "/".join(parts[:2])
    if len(parts) == 2:
        return parts[0]
    return "(root)"


def count_lines(text: str) -> int:
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def python_complexity(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, BRANCH_NODES):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(len(child.values) - 1, 1)
    return score


def analyze_python(rel_path: str, text: str, max_func_lines: int) -> tuple[list[str], list[FunctionMetric]]:
    """Extract raw module imports and oversized/complex Python functions."""
    imports: list[str] = []
    metrics: list[FunctionMetric] = []
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        return imports, metrics

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            if base:
                imports.append(base)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_line = getattr(node, "end_lineno", node.lineno)
            length = max(end_line - node.lineno + 1, 1)
            arg_count = len(node.args.args) + len(node.args.kwonlyargs)
            cc = python_complexity(node)
            if length >= max_func_lines or cc >= 12 or arg_count >= 6:
                metrics.append(FunctionMetric(rel_path, node.name, node.lineno, length, arg_count, cc))
    return imports, metrics


def resolve_python_import(rel_path: str, imp: str, py_index: dict[str, str]) -> str | None:
    """Resolve a Python import string to a repo-relative file path when internal."""
    if imp.startswith("."):
        dots = len(imp) - len(imp.lstrip("."))
        remainder = imp.lstrip(".")
        pkg_parts = rel_path.split("/")[:-1]
        up = dots - 1
        if up > len(pkg_parts):
            return None
        base_parts = pkg_parts[: len(pkg_parts) - up] if up else pkg_parts
        target = ".".join(base_parts + ([remainder] if remainder else []))
        return py_index.get(target)

    parts = imp.split(".")
    for end in range(len(parts), 0, -1):
        candidate = ".".join(parts[:end])
        if candidate in py_index:
            return py_index[candidate]
    return None


def build_python_index(files: Iterable[str]) -> dict[str, str]:
    """Map Python dotted module names (with and without top-level src/backend prefixes) to files."""
    index: dict[str, str] = {}
    for rel in files:
        if not rel.endswith(".py"):
            continue
        stem = rel[:-3]
        parts = stem.split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            continue
        for start in range(min(3, len(parts))):
            dotted = ".".join(parts[start:])
            index.setdefault(dotted, rel)
    return index


def resolve_ts_import(rel_path: str, spec: str, file_set: set[str]) -> str | None:
    """Resolve relative JS/TS imports to repo-relative files."""
    if not spec.startswith("."):
        return None
    base_dir = posixpath.dirname(rel_path)
    joined = posixpath.normpath(posixpath.join(base_dir, spec))
    candidates = [
        joined,
        *(f"{joined}{ext}" for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs")),
        *(f"{joined}/index{ext}" for ext in (".ts", ".tsx", ".js", ".jsx")),
    ]
    for cand in candidates:
        if cand in file_set:
            return cand
    return None


def find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    """Find strongly connected components with >1 node (module-level cycles) via Tarjan's algorithm."""
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = lowlink[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for nxt in sorted(graph.get(node, ())):
            if nxt not in indices:
                strongconnect(nxt)
                lowlink[node] = min(lowlink[node], lowlink[nxt])
            elif nxt in on_stack:
                lowlink[node] = min(lowlink[node], indices[nxt])

        if lowlink[node] == indices[node]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == node:
                    break
            if len(comp) > 1:
                cycles.append(sorted(comp))

    for node in sorted(graph):
        if node not in indices:
            strongconnect(node)
    return cycles


def collect_git_churn(repo: Path, days: int) -> Counter[str]:
    """Count commits touching each file over the last N days."""
    try:
        proc = subprocess.run(
            ["git", "log", f"--since={days}.days", "--name-only", "--pretty=format:"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
        return Counter(line.strip() for line in proc.stdout.splitlines() if line.strip())
    except (subprocess.SubprocessError, OSError):
        return Counter()


def discover_docs(repo: Path, files: Iterable[str]) -> dict[str, list[dict[str, str]]]:
    """Index README, agent guidelines, design docs, and ADRs with their first heading."""
    docs: dict[str, list[dict[str, str]]] = {"guidelines_and_readme": [], "adrs": [], "docs": []}
    for rel in files:
        lower = rel.lower()
        if not lower.endswith(".md"):
            continue
        title = first_heading(repo / rel)
        entry = {"path": rel, "title": title}
        if lower in {"readme.md", "agents.md", "gemini.md", "claude.md"} or lower.endswith("/agents.md"):
            docs["guidelines_and_readme"].append(entry)
        elif "/adr/" in f"/{lower}":
            docs["adrs"].append(entry)
        elif lower.startswith("docs/"):
            docs["docs"].append(entry)
    return docs


def first_heading(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            for _ in range(25):
                line = handle.readline()
                if not line:
                    break
                if line.lstrip().startswith("#"):
                    return line.lstrip("#").strip()
    except OSError:
        pass
    return "(untitled)"


def build_inventory(repo: Path, churn_days: int, max_func_lines: int) -> dict:
    all_files = list_repo_files(repo)
    file_set = set(all_files)
    source_files = [f for f in all_files if Path(f).suffix.lower() in SOURCE_EXTS]
    py_index = build_python_index(source_files)
    churn = collect_git_churn(repo, churn_days)

    module_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"prod_files": 0, "prod_loc": 0, "test_files": 0, "test_loc": 0}
    )
    file_locs: list[dict] = []
    func_hotspots: list[FunctionMetric] = []
    module_edges: dict[str, Counter[str]] = defaultdict(Counter)

    for rel in source_files:
        full = repo / rel
        try:
            text = full.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        loc = count_lines(text)
        mod = classify_module(rel)
        test_flag = is_test_file(rel)

        key_f, key_l = ("test_files", "test_loc") if test_flag else ("prod_files", "prod_loc")
        module_stats[mod][key_f] += 1
        module_stats[mod][key_l] += loc

        if not test_flag:
            touches = churn.get(rel, 0)
            file_locs.append({
                "path": rel,
                "module": mod,
                "loc": loc,
                "churn": touches,
                "hotspot_score": loc * max(touches, 1),
            })

        ext = Path(rel).suffix.lower()
        if ext == ".py":
            raw_imports, metrics = analyze_python(rel, text, max_func_lines)
            if not test_flag:
                func_hotspots.extend(metrics)
            for imp in raw_imports:
                target = resolve_python_import(rel, imp, py_index)
                if target and not test_flag:
                    target_mod = classify_module(target)
                    if target_mod != mod:
                        module_edges[mod][target_mod] += 1
        elif ext in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"} and not test_flag:
            for match in TS_IMPORT_RE.finditer(text):
                spec = match.group(1) or match.group(2)
                if not spec:
                    continue
                target = resolve_ts_import(rel, spec, file_set)
                if target:
                    target_mod = classify_module(target)
                    if target_mod != mod:
                        module_edges[mod][target_mod] += 1

    graph = {src: set(dsts.keys()) for src, dsts in module_edges.items()}
    cycles = find_cycles(graph)
    fan_in: Counter[str] = Counter()
    for src, dsts in module_edges.items():
        for dst in dsts:
            fan_in[dst] += 1

    sorted_modules = sorted(
        (
            {
                "module": mod,
                **stats,
                "fan_out": len(module_edges.get(mod, {})),
                "fan_in": fan_in.get(mod, 0),
            }
            for mod, stats in module_stats.items()
        ),
        key=lambda item: item["prod_loc"],
        reverse=True,
    )

    return {
        "repo": str(repo.resolve()),
        "summary": {
            "total_tracked_files": len(all_files),
            "source_files": len(source_files),
            "prod_files": sum(m["prod_files"] for m in sorted_modules),
            "prod_loc": sum(m["prod_loc"] for m in sorted_modules),
            "test_files": sum(m["test_files"] for m in sorted_modules),
            "test_loc": sum(m["test_loc"] for m in sorted_modules),
            "module_count": len(sorted_modules),
            "cycle_count": len(cycles),
            "churn_window_days": churn_days,
        },
        "docs": discover_docs(repo, all_files),
        "modules": sorted_modules,
        "module_edges": {src: dict(sorted(dsts.items())) for src, dsts in sorted(module_edges.items())},
        "cycles": cycles,
        "largest_files": sorted(file_locs, key=lambda x: x["loc"], reverse=True),
        "churn_hotspots": sorted(
            [f for f in file_locs if f["churn"] > 0],
            key=lambda x: x["hotspot_score"],
            reverse=True,
        ),
        "function_hotspots": [
            asdict(m)
            for m in sorted(func_hotspots, key=lambda m: (m.complexity, m.lines), reverse=True)
        ],
    }


def render_markdown(inv: dict, top: int) -> str:
    s = inv["summary"]
    lines = [
        "# Deterministic Architecture Inventory",
        "",
        f"- **Repository:** `{inv['repo']}`",
        f"- **Production Code:** {s['prod_files']} files, {s['prod_loc']:,} LOC",
        f"- **Test Code:** {s['test_files']} files, {s['test_loc']:,} LOC",
        f"- **Logical Modules:** {s['module_count']} | **Module Cycles:** {s['cycle_count']}",
        "",
        "## 1. Documentation & ADR Index",
    ]
    for group_label, key in (
        ("Guidelines & README", "guidelines_and_readme"),
        ("Design Docs", "docs"),
        ("ADRs", "adrs"),
    ):
        entries = inv["docs"][key]
        if entries:
            lines.append(f"### {group_label}")
            for entry in entries:
                lines.append(f"- `{entry['path']}` — {entry['title']}")

    lines.extend([
        "",
        "## 2. Module Footprint & Coupling",
        "| Module | Prod Files | Prod LOC | Test Files | Test LOC | Fan-In | Fan-Out |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for mod in inv["modules"]:
        lines.append(
            f"| `{mod['module']}` | {mod['prod_files']} | {mod['prod_loc']:,} | "
            f"{mod['test_files']} | {mod['test_loc']:,} | {mod['fan_in']} | {mod['fan_out']} |"
        )

    lines.extend(["", "## 3. Cross-Module Import Edges"])
    if inv["module_edges"]:
        for src, dsts in inv["module_edges"].items():
            targets = ", ".join(f"`{dst}` ({cnt})" for dst, cnt in dsts.items())
            lines.append(f"- `{src}` → {targets}")
    else:
        lines.append("- None detected.")

    lines.extend(["", "## 4. Circular Module Dependencies"])
    if inv["cycles"]:
        for cycle in inv["cycles"]:
            lines.append(f"- Cycle: {' ↔ '.join(f'`{m}`' for m in cycle)}")
    else:
        lines.append("- None detected at module level.")

    lines.extend([
        "",
        f"## 5. Largest Production Files (Top {top})",
        "| File | Module | LOC | Commits (Recent) |",
        "| :--- | :--- | ---: | ---: |",
    ])
    for item in inv["largest_files"][:top]:
        lines.append(f"| `{item['path']}` | `{item['module']}` | {item['loc']:,} | {item['churn']} |")

    lines.extend([
        "",
        f"## 6. Churn × Size Hotspots (Last {s['churn_window_days']} Days, Top {top})",
        "| File | LOC | Commits | Score (LOC × Commits) |",
        "| :--- | ---: | ---: | ---: |",
    ])
    for item in inv["churn_hotspots"][:top]:
        lines.append(
            f"| `{item['path']}` | {item['loc']:,} | {item['churn']} | {item['hotspot_score']:,} |"
        )

    lines.extend([
        "",
        f"## 7. Oversized / Complex Python Functions (Top {top})",
        "| Location | Lines | Args | Est. Complexity |",
        "| :--- | ---: | ---: | ---: |",
    ])
    for fn in inv["function_hotspots"][:top]:
        lines.append(
            f"| `{fn['file']}:{fn['line']}` (`{fn['name']}`) | {fn['lines']} | {fn['args']} | {fn['complexity']} |"
        )

    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a compact architectural inventory for a repo.")
    parser.add_argument("--repo", default=".", help="Path to target repository (default: .)")
    parser.add_argument("--out-dir", default=".audit-scratch", help="Output directory for inventory files")
    parser.add_argument("--churn-days", type=int, default=90, help="Git history window in days (default: 90)")
    parser.add_argument("--top", type=int, default=20, help="Max rows per hotspot table (default: 20)")
    parser.add_argument("--max-func-lines", type=int, default=60, help="Function line threshold (default: 60)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    repo = Path(args.repo).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    inventory = build_inventory(repo, args.churn_days, args.max_func_lines)
    (out_dir / "00-inventory.json").write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    (out_dir / "00-inventory.md").write_text(render_markdown(inventory, args.top), encoding="utf-8")
    print(f"Wrote {out_dir / '00-inventory.md'} and {out_dir / '00-inventory.json'}")


if __name__ == "__main__":
    main()
