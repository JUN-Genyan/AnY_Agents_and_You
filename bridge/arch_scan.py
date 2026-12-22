# -*- coding: utf-8 -*-
"""Offline repository discovery, scale-tiered scanning, and dependency-aware cache invalidation."""
from __future__ import annotations

import os
import posixpath
import subprocess
from typing import Any

from .arch_model import (
    SCALE_MEDIUM_MAX,
    SCALE_SMALL_MAX,
    classify_file_role,
    normalize_rel_path,
    now_ms,
    scale_tier_for,
)
from .arch_python import analyze_python_file, build_python_module_index
from .arch_web import analyze_web_file
from .workspace import git

IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    "target",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".testtmp",
    ".next",
    ".nuxt",
    ".cache",
    "out",
    "coverage",
    ".agents",
    ".any",
}

MAX_ANALYZE_BYTES = 512 * 1024
MEDIUM_DEFAULT_BUDGET = 400
LARGE_FOCUS_BUDGET = 200

LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".rs": "rust",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".swift": "swift",
    ".md": "markdown",
    ".json": "json",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".sh": "shell",
    ".ps1": "powershell",
    ".sql": "sql",
}

_ENTRY_BASENAMES = {
    "main.py",
    "app.py",
    "server.py",
    "cli.py",
    "web.py",
    "__init__.py",
    "__main__.py",
    "index.html",
    "index.js",
    "main.js",
    "app.js",
    "index.ts",
    "main.ts",
}


def detect_git_baseline(workdir: str) -> dict[str, str]:
    """Return branch name, short SHA, head_ref, and stable baseline_id.

    Normal commits on the same branch keep the SAME baseline_id (`branch:<name>`)
    so users do not lose editing context on every git commit. Switching to another
    branch changes baseline_id (`branch:<other>`), isolating drafts and undo/redo.
    """
    try:
        head = git(["rev-parse", "--short", "HEAD"], workdir, check=False)
        sha = os.fsdecode(head.stdout).strip() if head.returncode == 0 else ""
        branch_proc = git(["symbolic-ref", "--quiet", "--short", "HEAD"], workdir, check=False)
        branch = os.fsdecode(branch_proc.stdout).strip() if branch_proc.returncode == 0 else ""
        if branch and sha:
            return {
                "branch": branch,
                "head_sha": sha,
                "head_ref": f"{branch}@{sha}",
                "baseline_id": f"branch:{branch}",
            }
        if branch:
            return {
                "branch": branch,
                "head_sha": "",
                "head_ref": branch,
                "baseline_id": f"branch:{branch}",
            }
        if sha:
            return {
                "branch": "detached",
                "head_sha": sha,
                "head_ref": f"detached@{sha}",
                "baseline_id": f"detached:{sha}",
            }
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        # Expected: a missing or slow Git binary falls back to the default baseline.
        pass
    return {
        "branch": "",
        "head_sha": "",
        "head_ref": "",
        "baseline_id": "default",
    }


def detect_head_ref(workdir: str) -> str:
    """Return a concise branch@sha fingerprint for workspace_epoch checks."""
    return detect_git_baseline(workdir)["head_ref"]


def _git_list_paths(workdir: str, args: list[str]) -> list[str] | None:
    try:
        proc = git(args, workdir, check=False)
        if proc.returncode != 0:
            return None
        raw = proc.stdout
        if not raw:
            return []
        out: list[str] = []
        for chunk in raw.split(b"\x00"):
            if not chunk:
                continue
            text = os.fsdecode(chunk)
            try:
                norm = normalize_rel_path(text)
            except ValueError:
                continue
            if norm == ".any" or norm.startswith(".any/"):
                continue
            out.append(norm)
        return out
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return None


def _is_git_managed_dir(workdir: str) -> bool:
    """Return True only when workdir is inside a Git repo and not ignored by a parent .gitignore."""
    try:
        top = git(["rev-parse", "--show-toplevel"], workdir, check=False)
        if top.returncode != 0 or not top.stdout.strip():
            return False
        top_path = os.path.normcase(os.path.realpath(os.fsdecode(top.stdout).strip()))
        cur_path = os.path.normcase(os.path.realpath(os.path.abspath(workdir)))
        if top_path == cur_path:
            return True
        ignored = git(["check-ignore", "-q", "."], workdir, check=False)
        return ignored.returncode != 0
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return False


def discover_files(workdir: str) -> list[dict[str, Any]]:
    """Discover tracked + untracked non-ignored files via git, with os.walk fallback."""
    all_git = (
        _git_list_paths(workdir, ["ls-files", "--cached", "--others", "--exclude-standard", "-z"])
        if _is_git_managed_dir(workdir)
        else None
    )
    if all_git is not None:
        tracked_list = _git_list_paths(workdir, ["ls-files", "--cached", "-z"]) or []
        tracked_set = set(tracked_list)
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        for rel in all_git:
            if rel in seen:
                continue
            parts = rel.split("/")
            if any(p in IGNORE_DIRS for p in parts[:-1]) or parts[-1] in ("nul", "NUL"):
                continue
            abs_path = os.path.join(workdir, *parts)
            try:
                st = os.stat(abs_path)
            except OSError:
                continue
            if not os.path.isfile(abs_path):
                continue
            seen.add(rel)
            records.append({
                "rel_path": rel,
                "abs_path": abs_path,
                "size": int(st.st_size),
                "mtime_ns": int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
                "tracked": rel in tracked_set,
            })
        return records

    records = []
    root_abs = os.path.abspath(workdir)
    for cur_root, dirs, files in os.walk(root_abs):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS and not d.startswith(".git"))
        for fname in sorted(files):
            if fname in ("nul", "NUL"):
                continue
            abs_path = os.path.join(cur_root, fname)
            rel_raw = os.path.relpath(abs_path, root_abs)
            try:
                rel = normalize_rel_path(rel_raw)
            except ValueError:
                continue
            try:
                st = os.stat(abs_path)
            except OSError:
                continue
            records.append({
                "rel_path": rel,
                "abs_path": abs_path,
                "size": int(st.st_size),
                "mtime_ns": int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
                "tracked": False,
            })
    return records


def _matches_focus(rel: str, focus_prefixes: list[str]) -> bool:
    for pref in focus_prefixes:
        p = pref.rstrip("/")
        if rel == p or rel.startswith(p + "/"):
            return True
    return False


def _unresolved_hit_by_added(
    rel: str,
    lang: str,
    unresolved: list[str],
    added_paths: set[str],
    added_py_mods: set[str],
) -> bool:
    if not unresolved or not added_paths:
        return False
    if lang == "python":
        for spec in unresolved:
            if spec in added_py_mods:
                return True
            # Match prefix or parent package (e.g. `pkg.b` when `pkg/b.py` added)
            for mod in added_py_mods:
                if mod == spec or mod.startswith(spec + ".") or spec.startswith(mod + "."):
                    return True
        return False
    if lang in ("javascript", "typescript", "html"):
        cur_dir = posixpath.dirname(rel)
        for spec in unresolved:
            cand = spec.lstrip("/") if spec.startswith("/") else posixpath.normpath(posixpath.join(cur_dir, spec))
            for ext in ("", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".css", "/index.js"):
                if (cand + ext) in added_paths:
                    return True
        return False
    return False


def _py_mod_names(rel_paths: set[str]) -> set[str]:
    mods: set[str] = set()
    for rel in rel_paths:
        if not rel.endswith(".py"):
            continue
        norm = rel[:-12] if rel.endswith("/__init__.py") else rel[:-3]
        dotted = norm.replace("/", ".")
        if dotted:
            mods.add(dotted)
            if dotted.startswith("src.") and len(dotted) > 4:
                mods.add(dotted[4:])
    return mods


def scan_workspace(
    workdir: str,
    cached_files: dict[str, dict[str, Any]] | None = None,
    *,
    force: bool = False,
    focus_prefixes: list[str] | None = None,
    small_max: int = SCALE_SMALL_MAX,
    medium_max: int = SCALE_MEDIUM_MAX,
    medium_budget: int = MEDIUM_DEFAULT_BUDGET,
    large_focus_budget: int = LARGE_FOCUS_BUDGET,
) -> dict[str, Any]:
    """Perform offline discovery + scale-tiered incremental static analysis.

    Tier policy (evaluated BEFORE static parsing):
    - small  (<= 500 source files): full static analysis of all eligible files.
    - medium (501..5000 source files): prioritize entrypoints & focus_prefixes up to medium_budget;
      remaining files stay as lightweight skeleton nodes (`analyzed=False`) for on-demand expansion.
    - large  (> 5000 source files): skeleton-only on root scan (`analyzed=False`); when focus_prefixes
      are specified (drill-down), perform bounded analysis up to large_focus_budget.
    """
    started_ms = now_ms()
    discovered = discover_files(workdir)
    known_paths = {rec["rel_path"] for rec in discovered}

    # Pre-classify roles and compute scale_tier BEFORE parsing
    role_counts: dict[str, int] = {}
    enriched: list[dict[str, Any]] = []
    for rec in discovered:
        rel = rec["rel_path"]
        role = classify_file_role(rel)
        role_counts[role] = role_counts.get(role, 0) + 1
        _, ext = os.path.splitext(rel.lower())
        lang = LANG_BY_EXT.get(ext, "")
        enriched.append({**rec, "role": role, "lang": lang})

    source_count = role_counts.get("source", 0)
    scale_tier = scale_tier_for(source_count, small_max=small_max, medium_max=medium_max)

    clean_focus = []
    for pref in focus_prefixes or []:
        try:
            clean_focus.append(normalize_rel_path(pref))
        except ValueError:
            continue

    prev = cached_files or {}
    prev_paths = set(prev.keys())
    added_paths = known_paths - prev_paths
    removed_paths = prev_paths - known_paths
    added_py_mods = _py_mod_names(added_paths)

    # Determine which files are eligible for static analysis in this pass under the scale tier
    py_index = build_python_module_index([rec["rel_path"] for rec in enriched if rec["rel_path"].endswith(".py")])

    def _is_analyzable(rec: dict[str, Any]) -> bool:
        if rec["size"] > MAX_ANALYZE_BYTES or rec["role"] not in ("source", "test", "script"):
            return False
        if rec["lang"] not in ("python", "javascript", "typescript", "html"):
            return False
        lower_rel = rec["rel_path"].lower()
        return not ("/vendor/" in f"/{lower_rel}" or lower_rel.endswith((".min.js", ".min.css", ".bundle.js")))

    analyze_allow: set[str] = set()
    if scale_tier == "small":
        analyze_allow = {r["rel_path"] for r in enriched if _is_analyzable(r)}
    elif scale_tier == "medium":
        candidates = [r for r in enriched if _is_analyzable(r)]
        # Priority: focus_prefixes -> entrypoints -> top-level source -> rest, capped by medium_budget
        def _priority(r: dict[str, Any]) -> tuple[int, int, str]:
            rel = r["rel_path"]
            in_focus = 0 if (clean_focus and _matches_focus(rel, clean_focus)) else 1
            is_entry = 0 if posixpath.basename(rel).lower() in _ENTRY_BASENAMES else 1
            depth = rel.count("/")
            return (in_focus, is_entry, f"{depth:02d}:{rel}")
        candidates.sort(key=_priority)
        analyze_allow = {r["rel_path"] for r in candidates[: max(1, int(medium_budget))]}
    else:
        # Large tier: skeleton-only unless user drilled into focus_prefixes
        if clean_focus:
            focused = [r for r in enriched if _is_analyzable(r) and _matches_focus(r["rel_path"], clean_focus)]
            focused.sort(key=lambda r: (0 if posixpath.basename(r["rel_path"]).lower() in _ENTRY_BASENAMES else 1, r["rel_path"]))
            analyze_allow = {r["rel_path"] for r in focused[: max(1, int(large_focus_budget))]}
        else:
            analyze_allow = set()

    results: dict[str, dict[str, Any]] = {}
    parsed_count = 0
    reused_count = 0
    invalidated_count = 0
    deferred_count = 0
    changed_source_files = 0

    for rec in enriched:
        rel = rec["rel_path"]
        role = rec["role"]
        lang = rec["lang"]
        old = None if force else prev.get(rel)

        stat_matches = (
            old is not None
            and int(old.get("size", -1)) == rec["size"]
            and int(old.get("mtime_ns", -1)) == rec["mtime_ns"]
            and old.get("role") == role
        )
        if not stat_matches and role == "source":
            changed_source_files += 1

        # Dependency-aware cache invalidation: re-parse if an imported file vanished or
        # a previously unresolved import may now resolve to a newly added file.
        dep_invalidated = False
        if stat_matches and old is not None and old.get("analyzed", True):
            old_targets = {imp.get("target_path") for imp in (old.get("imports") or []) if imp.get("target_path")}
            if old_targets & removed_paths:
                dep_invalidated = True
            elif _unresolved_hit_by_added(rel, lang, list(old.get("unresolved_imports") or []), added_paths, added_py_mods):
                dep_invalidated = True

        want_analyze = rel in analyze_allow
        if stat_matches and old is not None and not dep_invalidated and (old.get("analyzed", True) or not want_analyze):
            reused = dict(old)
            reused["tracked"] = rec["tracked"]
            results[rel] = reused
            reused_count += 1
            if not reused.get("analyzed", True) and _is_analyzable(rec):
                deferred_count += 1
            continue

        if dep_invalidated:
            invalidated_count += 1

        analysis: dict[str, Any] = {
            "lines": 0,
            "symbols": [],
            "imports": [],
            "unresolved_imports": [],
            "routes": [],
            "warnings": [],
        }
        analyzed_flag = True
        if want_analyze:
            if lang == "python":
                analysis = analyze_python_file(rec["abs_path"], rel, py_index)
                parsed_count += 1
            elif lang in ("javascript", "typescript", "html"):
                analysis = analyze_web_file(rec["abs_path"], rel, known_paths)
                parsed_count += 1
        elif _is_analyzable(rec):
            analyzed_flag = False
            deferred_count += 1
        elif rec["size"] > MAX_ANALYZE_BYTES and lang in ("python", "javascript", "typescript"):
            analysis["warnings"] = [f"文件较大 ({rec['size'] // 1024} KB)，已跳过详细语法解析"]

        results[rel] = {
            "rel_path": rel,
            "role": role,
            "lang": lang,
            "size": rec["size"],
            "mtime_ns": rec["mtime_ns"],
            "sha1": "",
            "tracked": rec["tracked"],
            "lines": int(analysis.get("lines", 0)),
            "symbols": list(analysis.get("symbols") or []),
            "imports": list(analysis.get("imports") or []),
            "unresolved_imports": list(analysis.get("unresolved_imports") or []),
            "analyzed": analyzed_flag,
            "routes": list(analysis.get("routes") or []),
            "warnings": list(analysis.get("warnings") or []),
            "updated_ms": now_ms(),
        }

    # Resolve cross-boundary HTTP API calls (frontend JS -> backend Python route handlers)
    route_providers: dict[str, list[str]] = {}
    for rel, info in results.items():
        if info["lang"] == "python" and info["routes"]:
            for route in info["routes"]:
                route_providers.setdefault(route, []).append(rel)

    http_edges: list[dict[str, str]] = []
    for rel, info in results.items():
        if info["lang"] in ("javascript", "typescript") and info["routes"]:
            for route in info["routes"]:
                providers = route_providers.get(route) or []
                for target_rel in providers:
                    if target_rel != rel:
                        http_edges.append({
                            "source_path": rel,
                            "target_path": target_rel,
                            "route": route,
                        })

    finished_ms = now_ms()
    prev_source_total = sum(1 for f in prev.values() if f.get("role") == "source")
    bulk_replaced = bool(
        prev_source_total >= 20
        and (changed_source_files + len(removed_paths)) >= 20
        and ((changed_source_files + len(removed_paths)) / max(1, prev_source_total)) >= 0.30
    )

    return {
        "files": results,
        "http_edges": http_edges,
        "head_ref": detect_head_ref(workdir),
        "scale_tier": scale_tier,
        "bulk_replaced": bulk_replaced,
        "summary": {
            "total_files": len(results),
            "source_files": source_count,
            "tracked_files": sum(1 for f in results.values() if f["tracked"]),
            "untracked_files": sum(1 for f in results.values() if not f["tracked"]),
            "role_counts": role_counts,
            "parsed_files": parsed_count,
            "reused_files": reused_count,
            "invalidated_files": invalidated_count,
            "deferred_files": deferred_count,
            "http_links": len(http_edges),
            "scan_ms": max(1, finished_ms - started_ms),
        },
        "scanned_ms": finished_ms,
    }
