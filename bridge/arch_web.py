# -*- coding: utf-8 -*-
"""Lightweight pure-stdlib JS/HTML/CSS static analyzer for AnY Engineering Space."""
from __future__ import annotations

import posixpath
import re
from typing import Any

_ESM_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]+\s+from\s+)?|export\s+[^'"]+\s+from\s+|import\s*\()\s*['"]([^'"]+)['"]""",
    re.MULTILINE,
)
_SCRIPT_SRC_RE = re.compile(r"""<script[^>]+src\s*=\s*['"]([^'"]+)['"]""", re.IGNORECASE)
_CSS_LINK_RE = re.compile(r"""<link[^>]+href\s*=\s*['"]([^'"]+\.css(?:\?[^'"]*)?)['"]""", re.IGNORECASE)
_EXPORT_SYM_RE = re.compile(
    r"""^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(function|class|const|let)\s+([A-Za-z_$][A-Za-z0-9_$]*)""",
    re.MULTILINE,
)
_API_CALL_RE = re.compile(r"""['"](/api/[A-Za-z0-9_./-]+)(?:\?[^'"]*)?['"]""")
MAX_SYMBOLS = 50


def _resolve_web_ref(rel_path: str, spec: str, known_paths: set[str]) -> str | None:
    raw = str(spec or "").split("?", 1)[0].split("#", 1)[0].strip()
    if not raw or raw.startswith(("http://", "https://", "data:", "mailto:")):
        return None
    if raw.startswith("/"):
        cand = raw.lstrip("/")
    elif raw.startswith("."):
        cur_dir = posixpath.dirname(rel_path)
        cand = posixpath.normpath(posixpath.join(cur_dir, raw)) if cur_dir else posixpath.normpath(raw)
    else:
        return None
    if cand in known_paths:
        return cand
    for ext in (".js", ".mjs", ".ts", ".tsx", ".jsx", ".css"):
        if cand + ext in known_paths:
            return cand + ext
    if cand + "/index.js" in known_paths:
        return cand + "/index.js"
    return None


def analyze_web_file(
    abs_path: str,
    rel_path: str,
    known_paths: set[str],
) -> dict[str, Any]:
    """Analyze JS/TS/HTML/CSS files with pure stdlib regexes."""
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            source = f.read()
    except OSError as exc:
        return {"lines": 0, "symbols": [], "imports": [], "routes": [], "warnings": [f"读取失败: {exc}"]}

    lines = source.count("\n") + (1 if source else 0)
    imports: list[dict[str, Any]] = []
    unresolved_imports: list[str] = []
    seen_targets: set[str] = set()
    seen_unresolved: set[str] = set()
    symbols: list[dict[str, Any]] = []
    routes: list[str] = []
    seen_routes: set[str] = set()

    ext = posixpath.splitext(rel_path.lower())[1]

    def add_ref(spec: str, kind: str = "import") -> None:
        target = _resolve_web_ref(rel_path, spec, known_paths)
        if target and target != rel_path and target not in seen_targets:
            seen_targets.add(target)
            imports.append({
                "target_path": target,
                "raw": spec[:120],
                "line": 0,
                "lazy": False,
                "type_only": False,
                "kind": kind,
            })
        elif not target:
            raw = str(spec or "").split("?", 1)[0].split("#", 1)[0].strip()
            if raw.startswith((".", "/")) and raw not in seen_unresolved and len(unresolved_imports) < 60:
                seen_unresolved.add(raw)
                unresolved_imports.append(raw[:120])

    if ext in (".html", ".htm"):
        for m in _SCRIPT_SRC_RE.finditer(source):
            add_ref(m.group(1), "import")
        for m in _CSS_LINK_RE.finditer(source):
            add_ref(m.group(1), "import")
    elif ext in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
        for m in _ESM_IMPORT_RE.finditer(source):
            add_ref(m.group(1), "import")
        seen_sym: set[str] = set()
        for m in _EXPORT_SYM_RE.finditer(source):
            if len(symbols) >= MAX_SYMBOLS:
                break
            kind, name = m.group(1), m.group(2)
            if name in seen_sym:
                continue
            seen_sym.add(name)
            line_no = source.count("\n", 0, m.start()) + 1
            symbols.append({
                "name": name,
                "kind": "class" if kind == "class" else ("func" if kind == "function" else "const"),
                "line": line_no,
                "public": True,
            })
        for m in _API_CALL_RE.finditer(source):
            api_path = m.group(1).rstrip("/")
            if api_path and api_path not in seen_routes:
                seen_routes.add(api_path)
                routes.append(api_path)

    return {
        "lines": lines,
        "symbols": symbols,
        "imports": imports,
        "unresolved_imports": unresolved_imports,
        "routes": routes[:40],
        "warnings": [],
    }
