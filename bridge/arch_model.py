# -*- coding: utf-8 -*-
"""Core data models, constants, and path helpers for AnY Engineering Space."""
from __future__ import annotations

import hashlib
import os
import posixpath
import re
import time
import uuid
from typing import Any

SCHEMA_VERSION = 1

# Four orthogonal module states
STRUCTURE_STATES = ("planned", "declared", "deprecated")
IMPL_STATES = ("missing", "scaffold", "developing", "implemented")
RUNTIME_STATES = ("unknown", "stopped", "running", "paused", "failed")
EXECUTION_MODES = ("legacy", "native", "hybrid")

# Edge fact sources & rule statuses
EDGE_SOURCES = ("declared", "static", "runtime", "control")
RULE_STATUSES = ("allowed", "warn", "forbidden", "unknown")
EDGE_KINDS = ("import", "http", "event", "data", "shared", "planned")

# Node kinds & file roles
NODE_KINDS = ("domain", "module", "file", "external", "group")
FILE_ROLES = ("source", "test", "doc", "design", "config", "script", "asset", "other")
DEFAULT_VISIBLE_ROLES = ("source",)

# Workspace scale tiers (measured by source file count)
SCALE_SMALL_MAX = 500
SCALE_MEDIUM_MAX = 5000

# View modes
VIEW_MODES = ("arch", "build", "run")

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.json$")


def now_ms() -> int:
    return int(time.time() * 1000)


def workspace_id_for(workdir: str) -> str:
    """Stable workspace identifier derived from canonical directory path."""
    norm = os.path.normcase(os.path.realpath(os.path.abspath(workdir)))
    digest = hashlib.sha256(norm.encode("utf-8", errors="surrogateescape")).hexdigest()[:16]
    return f"ws-{digest}"


def normalize_rel_path(path: str) -> str:
    """Normalize a repository-relative path to POSIX format and reject escapes."""
    raw = str(path or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise ValueError(f"非法相对路径：{path!r}")
    if "\x00" in raw:
        raise ValueError("路径包含空字节")
    cleaned = posixpath.normpath(raw)
    if cleaned in ("", ".", "..") or cleaned.startswith("../"):
        raise ValueError(f"路径越出工作目录：{path!r}")
    return cleaned


def is_protected_arch_path(rel_path: str) -> bool:
    """Check whether a relative path falls inside the protected .any/** metadata tree."""
    try:
        norm = normalize_rel_path(rel_path)
    except ValueError:
        return False
    parts = norm.split("/")
    return ".any" in parts


def is_protected_arch_abs_path(path: str) -> bool:
    """Check whether any filesystem path targets a protected .any/** directory or file."""
    raw = str(path or "").strip()
    if not raw:
        return False
    normalized = os.path.normpath(os.path.abspath(raw)).replace("\\", "/")
    parts = [p for p in normalized.split("/") if p]
    for idx, part in enumerate(parts):
        if part.lower() == ".any":
            rel = "/".join(parts[idx:])
            return is_protected_arch_path(rel)
    return False


def stable_node_id(prefix: str, key: str) -> str:
    """Deterministic node_id for discovered files/domains so rescans preserve identity."""
    digest = hashlib.sha1(key.encode("utf-8", errors="replace")).hexdigest()[:12]
    safe_prefix = re.sub(r"[^a-z0-9]+", "", prefix.lower())[:8] or "node"
    return f"{safe_prefix}:{digest}"


def new_node_id(prefix: str = "mod") -> str:
    safe_prefix = re.sub(r"[^a-z0-9]+", "", prefix.lower())[:8] or "mod"
    return f"{safe_prefix}:{uuid.uuid4().hex[:10]}"


def new_edge_id(source: str, target: str, source_kind: str = "declared", kind: str = "planned") -> str:
    raw = f"{source}->{target}|{source_kind}|{kind}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:14]
    return f"edge:{digest}"


def new_port_id(prefix: str = "port") -> str:
    safe_prefix = re.sub(r"[^a-z0-9]+", "", prefix.lower())[:8] or "port"
    return f"{safe_prefix}:{uuid.uuid4().hex[:8]}"


def validate_node_id(node_id: str) -> str:
    value = str(node_id or "").strip()
    if not value or not _SAFE_ID_RE.match(value):
        raise ValueError(f"非法节点标识：{node_id!r}")
    return value


def scale_tier_for(file_count: int, *, small_max: int = SCALE_SMALL_MAX, medium_max: int = SCALE_MEDIUM_MAX) -> str:
    if file_count <= small_max:
        return "small"
    if file_count <= medium_max:
        return "medium"
    return "large"


def classify_file_role(rel_path: str) -> str:
    """Classify repository file into a top-level architectural role."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    lower = norm.lower()
    parts = lower.split("/")
    first = parts[0] if parts else ""
    name = parts[-1] if parts else ""
    _, ext = os.path.splitext(name)

    if first in ("tests", "test", "__tests__", "spec", "specs") or name.startswith("test_") or name.endswith(("_test.py", ".spec.js", ".test.js", ".spec.ts", ".test.ts")):
        return "test"
    if first in ("design", "designs", "brand", "mockups", "prototypes", "assets") or ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".ttf", ".woff", ".woff2", ".mp4", ".pdf", ".fig", ".psd"):
        if first in ("design", "designs", "brand", "mockups", "prototypes"):
            return "design"
        if first == "static" and ext in (".svg", ".png", ".ico", ".woff", ".woff2", ".ttf"):
            return "asset"
        if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".ttf", ".woff", ".woff2", ".mp4", ".pdf"):
            return "asset"
    if first in ("docs", "doc", "reports", "research_notes") or ext in (".md", ".rst", ".txt", ".adoc"):
        return "doc"
    if first in ("scripts", "tools", "bin") or ext in (".sh", ".ps1", ".bat", ".cmd"):
        return "script"
    if ext in (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".html", ".rs", ".go", ".java", ".kt", ".swift", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php", ".vue", ".svelte", ".sql"):
        return "source"
    if ext in (".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".env", ".lock", ".xml") or name in ("dockerfile", "makefile", "procfile", ".gitignore", ".gitattributes"):
        return "config"
    return "other"


def coerce_enum(value: Any, allowed: tuple[str, ...], default: str) -> str:
    text = str(value or "").strip().lower()
    return text if text in allowed else default


def sanitize_port(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    raw_id = str(raw.get("id") or "").strip()
    try:
        pid = validate_node_id(raw_id) if raw_id else new_port_id()
    except ValueError:
        pid = new_port_id()
    direction = coerce_enum(raw.get("direction"), ("in", "out", "inout"), "inout")
    port: dict[str, Any] = {
        "id": pid,
        "name": str(raw.get("name") or pid).strip()[:80] or pid,
        "direction": direction,
        "kind": str(raw.get("kind") or "interface").strip()[:40] or "interface",
    }
    proxy_of = raw.get("proxy_of")
    if isinstance(proxy_of, dict) and proxy_of.get("node_id"):
        try:
            target_nid = validate_node_id(str(proxy_of["node_id"]))
            proxy: dict[str, str] = {"node_id": target_nid}
            if proxy_of.get("edge_id"):
                proxy["edge_id"] = validate_node_id(str(proxy_of["edge_id"]))
            if proxy_of.get("port_id"):
                proxy["port_id"] = validate_node_id(str(proxy_of["port_id"]))
            port["proxy_of"] = proxy
        except ValueError:
            # Expected: invalid proxy references are omitted while sanitizing user data.
            pass
    return port


def make_node(
    *,
    node_id: str,
    title: str,
    kind: str = "module",
    parent_id: str | None = None,
    role: str = "source",
    summary: str = "",
    paths: list[str] | None = None,
    ports: list[dict[str, Any]] | None = None,
    structure_state: str = "declared",
    impl_state: str = "implemented",
    runtime_state: str = "unknown",
    execution_mode: str = "legacy",
    is_shared_hub: bool = False,
    metrics: dict[str, Any] | None = None,
    symbols: list[dict[str, Any]] | None = None,
    origin: str = "scan",
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean_paths: list[str] = []
    for item in paths or []:
        try:
            norm = normalize_rel_path(item)
        except ValueError:
            continue
        if norm not in clean_paths:
            clean_paths.append(norm)
    clean_ports = []
    for p in ports or []:
        sp = sanitize_port(p)
        if sp:
            clean_ports.append(sp)
    return {
        "id": validate_node_id(node_id),
        "title": str(title or node_id).strip()[:120] or node_id,
        "kind": coerce_enum(kind, NODE_KINDS, "module"),
        "parent_id": validate_node_id(parent_id) if parent_id else None,
        "role": coerce_enum(role, FILE_ROLES, "source"),
        "summary": str(summary or "").strip()[:500],
        "paths": clean_paths,
        "ports": clean_ports,
        "structure_state": coerce_enum(structure_state, STRUCTURE_STATES, "declared"),
        "impl_state": coerce_enum(impl_state, IMPL_STATES, "missing"),
        "runtime_state": coerce_enum(runtime_state, RUNTIME_STATES, "unknown"),
        "execution_mode": coerce_enum(execution_mode, EXECUTION_MODES, "legacy"),
        "is_shared_hub": bool(is_shared_hub),
        "metrics": dict(metrics or {}),
        "symbols": list(symbols or []),
        "origin": str(origin or "scan"),
        "tags": [str(t).strip()[:40] for t in (tags or []) if str(t).strip()],
        "metadata": dict(metadata or {}),
    }


def make_edge(
    *,
    source: str,
    target: str,
    kind: str = "import",
    source_kind: str = "static",
    rule_status: str = "unknown",
    label: str = "",
    weight: int = 1,
    evidence: list[dict[str, Any]] | None = None,
    edge_id: str | None = None,
    source_port: str | None = None,
    target_port: str | None = None,
) -> dict[str, Any]:
    src = validate_node_id(source)
    dst = validate_node_id(target)
    ekind = coerce_enum(kind, EDGE_KINDS, "import")
    skind = coerce_enum(source_kind, EDGE_SOURCES, "static")
    rstat = coerce_enum(rule_status, RULE_STATUSES, "unknown")
    edge: dict[str, Any] = {
        "id": validate_node_id(edge_id) if edge_id else new_edge_id(src, dst, skind, ekind),
        "source": src,
        "target": dst,
        "kind": ekind,
        "source_kind": skind,
        "rule_status": rstat,
        "label": str(label or "").strip()[:120],
        "weight": max(1, int(weight or 1)),
        "evidence": list(evidence or [])[:20],
    }
    if source_port:
        try:
            edge["source_port"] = validate_node_id(source_port)
        except ValueError:
            # Expected: malformed optional port references are omitted.
            pass
    if target_port:
        try:
            edge["target_port"] = validate_node_id(target_port)
        except ValueError:
            # Expected: malformed optional port references are omitted.
            pass
    return edge


def sanitize_pending_edge(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        edge_id = validate_node_id(str(raw.get("id") or ""))
    except ValueError:
        return None
    side = coerce_enum(raw.get("side"), ("source", "target", "both"), "target")
    candidates: list[str] = []
    for cid in raw.get("candidate_node_ids") or []:
        try:
            clean = validate_node_id(str(cid))
            if clean not in candidates:
                candidates.append(clean)
        except ValueError:
            continue
    out: dict[str, Any] = {
        "id": edge_id,
        "source": str(raw.get("source") or ""),
        "target": str(raw.get("target") or ""),
        "kind": coerce_enum(raw.get("kind"), EDGE_KINDS, "planned"),
        "source_kind": "declared",
        "rule_status": coerce_enum(raw.get("rule_status"), RULE_STATUSES, "allowed"),
        "label": str(raw.get("label") or "")[:120],
        "status": "pending_reconnect",
        "side": side,
        "original_container_id": str(raw.get("original_container_id") or "")[:96],
        "original_container_title": str(raw.get("original_container_title") or "")[:120],
        "candidate_node_ids": candidates,
    }
    return out


def sanitize_layer1_arch(raw: Any) -> dict[str, Any]:
    """Validate untrusted .any/arch.json payload strictly without executing anything.

    Preserves supported declaration fields including rules, federated_refs,
    managed_module_files, file_ownership, pending_edges, and metadata.
    """
    if not isinstance(raw, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "name": "",
            "nodes": [],
            "edges": [],
            "rules": [],
            "federated_refs": [],
            "managed_module_files": [],
            "file_ownership": {},
            "pending_edges": [],
            "metadata": {},
        }
    nodes: list[dict[str, Any]] = []
    seen_nodes: set[str] = set()
    for item in raw.get("nodes") or []:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        try:
            nid = validate_node_id(str(raw_id or ""))
        except ValueError:
            continue
        if nid in seen_nodes:
            continue
        seen_nodes.add(nid)
        parent = item.get("parent_id")
        try:
            pid = validate_node_id(str(parent)) if parent else None
        except ValueError:
            pid = None
        nodes.append(make_node(
            node_id=nid,
            title=str(item.get("title") or nid),
            kind=item.get("kind") or "module",
            parent_id=pid,
            role=item.get("role") or "source",
            summary=str(item.get("summary") or ""),
            paths=[str(p) for p in (item.get("paths") or []) if isinstance(p, str)],
            ports=[p for p in (item.get("ports") or []) if isinstance(p, dict)],
            structure_state=item.get("structure_state") or "declared",
            impl_state=item.get("impl_state") or "missing",
            runtime_state=item.get("runtime_state") or "unknown",
            execution_mode=item.get("execution_mode") or "legacy",
            is_shared_hub=bool(item.get("is_shared_hub", False)),
            origin="declared",
            tags=[str(t) for t in (item.get("tags") or []) if isinstance(t, str)],
            metadata=item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
        ))

    edges: list[dict[str, Any]] = []
    seen_edges: set[str] = set()
    for item in raw.get("edges") or []:
        if not isinstance(item, dict):
            continue
        try:
            edge = make_edge(
                source=str(item.get("source") or ""),
                target=str(item.get("target") or ""),
                kind=item.get("kind") or "planned",
                source_kind="declared",
                rule_status=item.get("rule_status") or "allowed",
                label=str(item.get("label") or ""),
                weight=int(item.get("weight") or 1),
                edge_id=str(item.get("id") or "") or None,
                source_port=str(item.get("source_port") or "") or None,
                target_port=str(item.get("target_port") or "") or None,
            )
        except (ValueError, TypeError):
            continue
        if edge["source"] == edge["target"] or edge["id"] in seen_edges:
            continue
        seen_edges.add(edge["id"])
        edges.append(edge)

    federated: list[dict[str, str]] = []
    for ref in raw.get("federated_refs") or []:
        if not isinstance(ref, dict):
            continue
        ref_id = str(ref.get("id") or "").strip()[:80]
        ref_path = str(ref.get("path") or "").strip()
        if not ref_id or not ref_path:
            continue
        try:
            norm_path = normalize_rel_path(ref_path)
        except ValueError:
            continue
        federated.append({
            "id": ref_id,
            "path": norm_path,
            "label": str(ref.get("label") or ref_id).strip()[:120],
        })

    rules: list[dict[str, Any]] = []
    for rule in raw.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        from_sel = str(rule.get("from") or "").strip()[:120]
        to_sel = str(rule.get("to") or "").strip()[:120]
        effect = coerce_enum(rule.get("effect"), ("allowed", "warn", "forbidden"), "warn")
        if from_sel and to_sel:
            clean_rule: dict[str, Any] = {
                "from": from_sel,
                "to": to_sel,
                "effect": effect,
                "reason": str(rule.get("reason") or "").strip()[:240],
            }
            if rule.get("id"):
                clean_rule["id"] = str(rule["id"]).strip()[:80]
            rules.append(clean_rule)

    managed_files: list[str] = []
    for fname in raw.get("managed_module_files") or []:
        s = str(fname or "").strip()
        if _SAFE_FILENAME_RE.match(s) and s not in managed_files:
            managed_files.append(s)

    managed_map: dict[str, str] = {}
    raw_map = raw.get("managed_module_map")
    if isinstance(raw_map, dict):
        for nid, fname in raw_map.items():
            s = str(fname or "").strip()
            try:
                clean_id = validate_node_id(str(nid))
            except ValueError:
                continue
            if _SAFE_FILENAME_RE.match(s):
                managed_map[clean_id] = s
                if s not in managed_files:
                    managed_files.append(s)

    file_ownership: dict[str, str] = {}
    raw_own = raw.get("file_ownership")
    if isinstance(raw_own, dict):
        for rel, owner_id in raw_own.items():
            try:
                clean_rel = normalize_rel_path(str(rel))
                clean_owner = validate_node_id(str(owner_id))
            except ValueError:
                continue
            file_ownership[clean_rel] = clean_owner

    pending_edges: list[dict[str, Any]] = []
    seen_pending: set[str] = set()
    for item in raw.get("pending_edges") or []:
        pe = sanitize_pending_edge(item)
        if pe and pe["id"] not in seen_pending:
            seen_pending.add(pe["id"])
            pending_edges.append(pe)

    metadata_raw = raw.get("metadata")
    metadata = metadata_raw if isinstance(metadata_raw, dict) else {}

    return {
        "schema_version": SCHEMA_VERSION,
        "name": str(raw.get("name") or "").strip()[:120],
        "nodes": nodes,
        "edges": edges,
        "rules": rules,
        "federated_refs": federated,
        "managed_module_files": managed_files,
        "managed_module_map": managed_map,
        "file_ownership": file_ownership,
        "pending_edges": pending_edges,
        "metadata": dict(metadata),
    }
