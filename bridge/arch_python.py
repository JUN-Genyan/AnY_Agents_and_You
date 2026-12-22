# -*- coding: utf-8 -*-
"""Pure-stdlib Python AST static analyzer for AnY Engineering Space."""
from __future__ import annotations

import ast
import posixpath
import re
from typing import Any

_API_PATH_RE = re.compile(r"^/api/[A-Za-z0-9_./<>:-]+$")
MAX_SYMBOLS = 60


def _module_name_for_path(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/")
    if norm.endswith("/__init__.py"):
        norm = norm[: -len("/__init__.py")]
    elif norm.endswith(".py"):
        norm = norm[:-3]
    return norm.replace("/", ".")


def build_python_module_index(rel_paths: list[str]) -> dict[str, str]:
    """Map dotted Python module names to repo-relative POSIX paths."""
    index: dict[str, str] = {}
    for rel in rel_paths:
        if not rel.endswith(".py"):
            continue
        mod = _module_name_for_path(rel)
        if mod:
            index[mod] = rel
        # Also register package-stripped suffix for src/ layout repos
        if mod.startswith("src.") and len(mod) > 4:
            index.setdefault(mod[4:], rel)
    return index


def _resolve_relative(current_rel: str, level: int, module: str | None) -> str:
    cur_dir = posixpath.dirname(current_rel)
    parts = [p for p in cur_dir.split("/") if p] if cur_dir else []
    up = max(0, level - 1)
    if up > len(parts):
        base: list[str] = []
    elif up > 0:
        base = parts[:-up]
    else:
        base = list(parts)
    if module:
        base.extend(p for p in module.split(".") if p)
    return ".".join(base)


def analyze_python_file(
    abs_path: str,
    rel_path: str,
    module_index: dict[str, str],
) -> dict[str, Any]:
    """Parse one Python file with stdlib ast and extract symbols, imports, and API routes."""
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            source = f.read()
    except OSError as exc:
        return {"lines": 0, "symbols": [], "imports": [], "routes": [], "warnings": [f"读取失败: {exc}"]}

    lines = source.count("\n") + (1 if source else 0)
    warnings: list[str] = []
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        warnings.append(f"语法解析降级 (L{exc.lineno or 0}): {exc.msg}")
        return {"lines": lines, "symbols": [], "imports": [], "routes": [], "warnings": warnings}

    symbols: list[dict[str, Any]] = []
    for node in tree.body:
        if len(symbols) >= MAX_SYMBOLS:
            break
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append({
                "name": node.name,
                "kind": "async_func" if isinstance(node, ast.AsyncFunctionDef) else "func",
                "line": int(getattr(node, "lineno", 0)),
                "public": not node.name.startswith("_"),
            })
        elif isinstance(node, ast.ClassDef):
            methods = [
                child.name
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and not child.name.startswith("__")
            ][:12]
            symbols.append({
                "name": node.name,
                "kind": "class",
                "line": int(getattr(node, "lineno", 0)),
                "public": not node.name.startswith("_"),
                "methods": methods,
            })

    imports: list[dict[str, Any]] = []
    unresolved_imports: list[str] = []
    seen_targets: set[tuple[str, str]] = set()
    seen_unresolved: set[str] = set()
    routes: list[str] = []
    seen_routes: set[str] = set()

    def add_unresolved(spec: str) -> None:
        clean = str(spec or "").strip()[:120]
        if clean and clean not in seen_unresolved and len(unresolved_imports) < 60:
            seen_unresolved.add(clean)
            unresolved_imports.append(clean)

    def add_import(target_rel: str, raw: str, line: int, lazy: bool, type_only: bool) -> None:
        if not target_rel or target_rel == rel_path:
            return
        key = (target_rel, "type" if type_only else "import")
        if key in seen_targets:
            return
        seen_targets.add(key)
        imports.append({
            "target_path": target_rel,
            "raw": raw[:120],
            "line": line,
            "lazy": lazy,
            "type_only": type_only,
        })

    def match_module(dotted: str) -> str | None:
        if not dotted:
            return None
        if dotted in module_index:
            return module_index[dotted]
        parts = dotted.split(".")
        while len(parts) > 1:
            parts.pop()
            cand = ".".join(parts)
            if cand in module_index:
                return module_index[cand]
        return None

    def walk_node(node: ast.AST, *, in_func: bool = False, in_type_checking: bool = False) -> None:
        if isinstance(node, ast.If):
            test = node.test
            is_tc = (
                (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
                or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")
            )
            for stmt_child in node.body:
                walk_node(stmt_child, in_func=in_func, in_type_checking=in_type_checking or is_tc)
            for stmt_child in node.orelse:
                walk_node(stmt_child, in_func=in_func, in_type_checking=in_type_checking)
            return

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for func_child in node.body:
                walk_node(func_child, in_func=True, in_type_checking=in_type_checking)
            return

        if isinstance(node, ast.Import):
            line = int(getattr(node, "lineno", 0))
            for alias in node.names:
                target = match_module(alias.name)
                if target:
                    add_import(target, alias.name, line, in_func, in_type_checking)
                else:
                    add_unresolved(alias.name)
            return

        if isinstance(node, ast.ImportFrom):
            line = int(getattr(node, "lineno", 0))
            level = int(node.level or 0)
            if level > 0:
                base_mod = _resolve_relative(rel_path, level, node.module)
            else:
                base_mod = node.module or ""
            resolved_any = False
            for alias in node.names:
                if alias.name == "*":
                    continue
                cand = f"{base_mod}.{alias.name}" if base_mod else alias.name
                target = module_index.get(cand)
                if target:
                    add_import(target, cand, line, in_func, in_type_checking)
                    resolved_any = True
                elif level > 0:
                    add_unresolved(cand)
            if not resolved_any and base_mod:
                target = match_module(base_mod)
                if target:
                    add_import(target, base_mod, line, in_func, in_type_checking)
                else:
                    add_unresolved(base_mod)
            return

        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            if val.startswith("/api/") and _API_PATH_RE.match(val) and val not in seen_routes:
                seen_routes.add(val)
                routes.append(val)
            return

        for child in ast.iter_child_nodes(node):
            walk_node(child, in_func=in_func, in_type_checking=in_type_checking)

    walk_node(tree)
    return {
        "lines": lines,
        "symbols": symbols,
        "imports": imports,
        "unresolved_imports": unresolved_imports,
        "routes": routes[:40],
        "warnings": warnings,
    }
