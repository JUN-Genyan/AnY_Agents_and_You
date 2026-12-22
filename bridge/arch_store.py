# -*- coding: utf-8 -*-
"""Four-layer storage for AnY Engineering Space (A1-R2 hardened).

Layer 1: <workdir>/.any/arch.json + .any/modules/*.json
         - Collision-free managed filenames (`<slug>-<sha1[:8]>.json`) + `managed_module_map`.
         - Pre-commit conflict check guarantees unmanaged JSON files are NEVER overwritten or deleted.
         - Staged multi-file atomic commit with backup rollback on I/O failure.
         - Full manifest_disk_digest covering arch.json + all module JSON files.
Layer 2: <LOG_DIR>/architecture/<workspace_id>/index.sqlite3
         - Baseline-isolated drafts (`baseline_drafts` keyed by `baseline_id`) so switching Git
           branches never pollutes another branch and never discards uncommitted drafts.
         - Baseline-isolated `undo_stack` and `redo_stack`.
         - Workspace-wide monotonically increasing `workspace_epoch` stored in `meta`.
         - Scoped idempotency log keyed by `(workspace_id, actor_id, request_id)` with `action`
           and `payload_digest` verification.
Layer 3: <LOG_DIR>/architecture/<workspace_id>/state.sqlite3 + traces.sqlite3
Layer 4: <LOG_DIR>/architecture/views/<user_id>/<workspace_id>.json
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from . import common
from .arch_model import (
    SCHEMA_VERSION,
    normalize_rel_path,
    now_ms,
    sanitize_layer1_arch,
    sanitize_pending_edge,
    sanitize_port,
    validate_node_id,
    workspace_id_for,
)

_LOCK = threading.RLock()
_USER_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")
_WIN_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
MAX_UNDO_HISTORY = 40
MAX_IDEMPOTENCY_ENTRIES = 300


def _arch_root() -> str:
    return os.path.join(common.LOG_DIR, "architecture")


def workspace_dir(workspace_id: str) -> str:
    safe_ws = re.sub(r"[^A-Za-z0-9._-]+", "_", str(workspace_id or "ws"))[:64] or "ws"
    return os.path.join(_arch_root(), safe_ws)


def _safe_user_id(user_id: str | None) -> str:
    raw = _USER_ID_RE.sub("_", str(user_id or "owner").strip())[:64]
    return raw or "owner"


def _atomic_write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    common.write_json(path, data)


def default_draft_meta() -> dict[str, Any]:
    return {
        "edited_nodes": {},
        "created_nodes": [],
        "deleted_node_ids": [],
        "deleted_edge_ids": [],
        "file_ownership": {},
        "pending_edges": [],
        "conflicts": [],
        "draft_operations": [],
    }


def _normalize_draft_meta(raw: Any) -> dict[str, Any]:
    base = default_draft_meta()
    if not isinstance(raw, dict):
        return base
    if isinstance(raw.get("edited_nodes"), dict):
        base["edited_nodes"] = {str(k): dict(v) for k, v in raw["edited_nodes"].items() if isinstance(v, dict)}
    if isinstance(raw.get("created_nodes"), list):
        base["created_nodes"] = list(dict.fromkeys(str(x) for x in raw["created_nodes"] if x))
    if isinstance(raw.get("deleted_node_ids"), list):
        base["deleted_node_ids"] = list(dict.fromkeys(str(x) for x in raw["deleted_node_ids"] if x))
    if isinstance(raw.get("deleted_edge_ids"), list):
        base["deleted_edge_ids"] = list(dict.fromkeys(str(x) for x in raw["deleted_edge_ids"] if x))
    if isinstance(raw.get("file_ownership"), dict):
        clean_own: dict[str, str] = {}
        for rel, owner in raw["file_ownership"].items():
            try:
                clean_own[normalize_rel_path(str(rel))] = validate_node_id(str(owner))
            except ValueError:
                continue
        base["file_ownership"] = clean_own
    if isinstance(raw.get("pending_edges"), list):
        clean_pe = []
        seen = set()
        for item in raw["pending_edges"]:
            pe = sanitize_pending_edge(item)
            if pe and pe["id"] not in seen:
                seen.add(pe["id"])
                clean_pe.append(pe)
        base["pending_edges"] = clean_pe
    if isinstance(raw.get("conflicts"), list):
        base["conflicts"] = [dict(c) for c in raw["conflicts"] if isinstance(c, dict)][:100]
    if isinstance(raw.get("draft_operations"), list):
        base["draft_operations"] = [dict(op) for op in raw["draft_operations"] if isinstance(op, dict)][-100:]
    return base


@contextmanager
def _connect(db_path: str) -> Iterator[sqlite3.Connection]:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def ensure_layer2_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS files (
            rel_path TEXT PRIMARY KEY,
            role TEXT NOT NULL,
            lang TEXT NOT NULL,
            size INTEGER NOT NULL DEFAULT 0,
            mtime_ns INTEGER NOT NULL DEFAULT 0,
            sha1 TEXT NOT NULL DEFAULT '',
            tracked INTEGER NOT NULL DEFAULT 1,
            lines INTEGER NOT NULL DEFAULT 0,
            symbols_json TEXT NOT NULL DEFAULT '[]',
            imports_json TEXT NOT NULL DEFAULT '[]',
            unresolved_json TEXT NOT NULL DEFAULT '[]',
            analyzed INTEGER NOT NULL DEFAULT 1,
            routes_json TEXT NOT NULL DEFAULT '[]',
            warnings_json TEXT NOT NULL DEFAULT '[]',
            updated_ms INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS baseline_drafts (
            baseline_id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL DEFAULT 1,
            head_ref TEXT NOT NULL DEFAULT '',
            scale_tier TEXT NOT NULL DEFAULT 'small',
            scanned_ms INTEGER NOT NULL DEFAULT 0,
            base_manifest_digest TEXT NOT NULL DEFAULT '',
            nodes_json TEXT NOT NULL DEFAULT '[]',
            edges_json TEXT NOT NULL DEFAULT '[]',
            draft_meta_json TEXT NOT NULL DEFAULT '{}',
            summary_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS undo_stack (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            baseline_id TEXT NOT NULL DEFAULT 'default',
            created_ms INTEGER NOT NULL,
            label TEXT NOT NULL,
            nodes_json TEXT NOT NULL,
            edges_json TEXT NOT NULL,
            draft_meta_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS redo_stack (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            baseline_id TEXT NOT NULL DEFAULT 'default',
            created_ms INTEGER NOT NULL,
            label TEXT NOT NULL,
            nodes_json TEXT NOT NULL,
            edges_json TEXT NOT NULL,
            draft_meta_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS idempotency_v2 (
            workspace_id TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            action TEXT NOT NULL,
            payload_digest TEXT NOT NULL,
            created_ms INTEGER NOT NULL,
            response_json TEXT NOT NULL,
            PRIMARY KEY (workspace_id, actor_id, request_id)
        );
        """
    )
    _ensure_column(conn, "files", "unresolved_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(conn, "files", "analyzed", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(conn, "undo_stack", "baseline_id", "TEXT NOT NULL DEFAULT 'default'")
    _ensure_column(conn, "undo_stack", "draft_meta_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(conn, "redo_stack", "baseline_id", "TEXT NOT NULL DEFAULT 'default'")
    _ensure_column(conn, "redo_stack", "draft_meta_json", "TEXT NOT NULL DEFAULT '{}'")

    # Migrate legacy single-row draft_state into baseline_drafts if present and empty
    has_legacy = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='draft_state'"
    ).fetchone()
    if has_legacy:
        existing_new = conn.execute("SELECT COUNT(*) AS c FROM baseline_drafts").fetchone()["c"]
        if existing_new == 0:
            row = conn.execute("SELECT * FROM draft_state WHERE id = 1").fetchone()
            if row is not None:
                head = row["head_ref"] or ""
                b_id = f"branch:{head.split('@', 1)[0]}" if "@" in head else "default"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO baseline_drafts (
                        baseline_id, revision, head_ref, scale_tier, scanned_ms,
                        base_manifest_digest, nodes_json, edges_json, draft_meta_json, summary_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        b_id,
                        int(row["revision"]),
                        head,
                        row["scale_tier"],
                        int(row["scanned_ms"]),
                        row["base_manifest_digest"] if "base_manifest_digest" in row.keys() else "",
                        row["nodes_json"],
                        row["edges_json"],
                        row["draft_meta_json"] if "draft_meta_json" in row.keys() else "{}",
                        row["summary_json"],
                    ),
                )
                conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('workspace_epoch', ?)", (str(int(row["workspace_epoch"])),))
                conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('active_baseline_id', ?)", (b_id,))
                conn.execute("UPDATE undo_stack SET baseline_id = ? WHERE baseline_id = 'default'", (b_id,))
                conn.execute("UPDATE redo_stack SET baseline_id = ? WHERE baseline_id = 'default'", (b_id,))


def ensure_layer3_schemas(workspace_id: str) -> tuple[str, str]:
    """Initialize Layer 3 state.sqlite3 and traces.sqlite3 schemas cleanly."""
    base = workspace_dir(workspace_id)
    state_db = os.path.join(base, "state.sqlite3")
    traces_db = os.path.join(base, "traces.sqlite3")
    with _connect(state_db) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS assignments (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                room_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'assigned',
                workspace_epoch INTEGER NOT NULL DEFAULT 1,
                created_ms INTEGER NOT NULL,
                updated_ms INTEGER NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS leases (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                room_id TEXT NOT NULL DEFAULT '',
                paths_json TEXT NOT NULL DEFAULT '[]',
                workspace_epoch INTEGER NOT NULL DEFAULT 1,
                created_ms INTEGER NOT NULL,
                expires_ms INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS proposals (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                author TEXT NOT NULL DEFAULT '',
                created_ms INTEGER NOT NULL,
                updated_ms INTEGER NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
    with _connect(traces_db) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS trace_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                ts_ms INTEGER NOT NULL,
                workspace_id TEXT NOT NULL,
                room_id TEXT NOT NULL DEFAULT '',
                chain TEXT NOT NULL,
                source_node TEXT NOT NULL DEFAULT '',
                target_node TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ok',
                attribution TEXT NOT NULL DEFAULT 'E0',
                payload_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_trace_ws_ts ON trace_events(workspace_id, ts_ms DESC);
            """
        )
    return state_db, traces_db


# ---------------- Layer 1: Repository .any/arch.json + .any/modules/*.json ----------------

def layer1_arch_path(workdir: str) -> str:
    return os.path.join(workdir, ".any", "arch.json")


def layer1_modules_dir(workdir: str) -> str:
    return os.path.join(workdir, ".any", "modules")


def manifest_digest(layer1: dict[str, Any]) -> str:
    """Stable content digest for sanitized Layer 1 structure."""
    canonical = json.dumps(layer1, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def manifest_disk_digest(workdir: str) -> str:
    """Compute complete disk digest covering .any/arch.json AND all module JSON files."""
    h = hashlib.sha256()
    arch_file = layer1_arch_path(workdir)
    if os.path.isfile(arch_file):
        h.update(b"ARCH:")
        try:
            with open(arch_file, "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"<unreadable>")
    else:
        h.update(b"NOARCH")

    mod_dir = layer1_modules_dir(workdir)
    if os.path.isdir(mod_dir):
        for entry in sorted(os.listdir(mod_dir)):
            if not entry.endswith(".json"):
                continue
            full = os.path.join(mod_dir, entry)
            if not os.path.isfile(full):
                continue
            h.update(b"\x00MOD:" + entry.encode("utf-8", errors="replace") + b":")
            try:
                with open(full, "rb") as f:
                    h.update(f.read())
            except OSError:
                h.update(b"<unreadable>")
    return h.hexdigest()[:32]


def read_layer1(workdir: str) -> tuple[dict[str, Any], bool]:
    """Read and strictly validate Layer 1 declarations without executing code."""
    arch_file = layer1_arch_path(workdir)
    exists = os.path.isfile(arch_file)
    raw: dict[str, Any] = {}
    if exists:
        try:
            loaded = common.read_json(arch_file)
            if isinstance(loaded, dict):
                raw = dict(loaded)
        except OSError:
            raw = {}

    nodes = list(raw.get("nodes") or []) if isinstance(raw.get("nodes"), list) else []
    seen_ids = {str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("id")}

    modules_dir = layer1_modules_dir(workdir)
    if os.path.isdir(modules_dir):
        for entry in sorted(os.listdir(modules_dir)):
            if not entry.endswith(".json"):
                continue
            full = os.path.join(modules_dir, entry)
            if not os.path.isfile(full):
                continue
            try:
                mod = common.read_json(full)
            except OSError:
                continue
            if isinstance(mod, dict) and mod.get("id") and str(mod["id"]) not in seen_ids:
                if mod.get("title") or mod.get("kind") or mod.get("paths") is not None:
                    nodes.append(mod)
                    seen_ids.add(str(mod["id"]))
                    exists = True

    if nodes:
        raw["nodes"] = nodes
    return sanitize_layer1_arch(raw), exists


def _module_filename(node_id: str, *, suffix: str = "") -> str:
    """Collision-free cross-platform safe module filename: <slug>-<sha1[:8]>[suffix].json."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", node_id).strip("._")[:56] or "module"
    if slug.lower() in _WIN_RESERVED:
        slug = f"n_{slug}"
    digest = hashlib.sha1(node_id.encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{digest}{suffix}.json"


def _allocate_managed_filenames(
    module_records: list[dict[str, Any]],
    *,
    mod_dir: str,
    old_managed_files: set[str],
    old_managed_map: dict[str, str],
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, str]]:
    """Assign collision-free filenames while NEVER colliding with unmanaged files or sibling nodes."""
    existing_on_disk = {
        e.lower(): e
        for e in (os.listdir(mod_dir) if os.path.isdir(mod_dir) else [])
        if e.endswith(".json")
    }
    old_managed_lower = {f.lower() for f in old_managed_files}
    reserved_lower: set[str] = set()
    allocated: list[tuple[str, dict[str, Any]]] = []
    new_map: dict[str, str] = {}

    for rec in module_records:
        nid = rec["id"]
        # Reuse existing managed filename for the same node_id only if it is confirmed managed & not reserved
        prev_fname = old_managed_map.get(nid)
        chosen: str | None = None
        if prev_fname and prev_fname.lower() in old_managed_lower and prev_fname.lower() not in reserved_lower:
            chosen = prev_fname
        else:
            attempt = 0
            while True:
                suf = "" if attempt == 0 else f"-m{attempt + 1}"
                cand = _module_filename(nid, suffix=suf)
                cand_low = cand.lower()
                # Collision if another node in this batch already claimed it, OR an unmanaged file exists on disk
                if cand_low in reserved_lower:
                    attempt += 1
                    continue
                if cand_low in existing_on_disk and cand_low not in old_managed_lower:
                    attempt += 1
                    continue
                chosen = cand
                break
        reserved_lower.add(chosen.lower())
        new_map[nid] = chosen
        allocated.append((chosen, rec))

    return allocated, new_map


def _write_json_direct(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_layer1(
    workdir: str,
    *,
    name: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    rules: list[dict[str, Any]] | None = None,
    federated_refs: list[dict[str, str]] | None = None,
    file_ownership: dict[str, str] | None = None,
    pending_edges: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Explicitly commit user-confirmed architecture declarations to .any/ atomically & losslessly."""
    with _LOCK:
        existing_l1, _has_existing = read_layer1(workdir)
        final_rules = list(existing_l1["rules"]) if rules is None else list(rules)
        final_fed = list(existing_l1["federated_refs"]) if federated_refs is None else list(federated_refs)
        final_meta = dict(existing_l1.get("metadata") or {}) if metadata is None else dict(metadata)
        old_managed = set(existing_l1.get("managed_module_files") or [])
        old_managed_map = dict(existing_l1.get("managed_module_map") or {})
        old_managed.update(old_managed_map.values())

        top_nodes: list[dict[str, Any]] = []
        mod_records: list[dict[str, Any]] = []
        for node in nodes:
            clean_paths = []
            for p in node.get("paths") or []:
                try:
                    norm = normalize_rel_path(p)
                except ValueError:
                    continue
                if norm not in clean_paths:
                    clean_paths.append(norm)
            clean_ports = [clean_port for p in (node.get("ports") or []) if (clean_port := sanitize_port(p))]
            record = {
                "id": validate_node_id(node["id"]),
                "title": str(node.get("title") or node["id"])[:120],
                "kind": node.get("kind") or "module",
                "parent_id": node.get("parent_id") or None,
                "role": node.get("role") or "source",
                "summary": str(node.get("summary") or "")[:500],
                "paths": clean_paths,
                "ports": clean_ports,
                "structure_state": "declared" if node.get("structure_state") != "deprecated" else "deprecated",
                "impl_state": node.get("impl_state") or "missing",
                "execution_mode": node.get("execution_mode") or "legacy",
                "is_shared_hub": bool(node.get("is_shared_hub", False)),
                "tags": list(node.get("tags") or []),
            }
            if isinstance(node.get("metadata"), dict) and node["metadata"]:
                record["metadata"] = dict(node["metadata"])
            if record["kind"] in ("domain", "group") or record["parent_id"] is None:
                top_nodes.append(record)
            else:
                mod_records.append(record)

        any_dir = os.path.join(workdir, ".any")
        mod_dir = layer1_modules_dir(workdir)
        arch_file = layer1_arch_path(workdir)
        os.makedirs(mod_dir, exist_ok=True)

        module_files, new_managed_map = _allocate_managed_filenames(
            mod_records,
            mod_dir=mod_dir,
            old_managed_files=old_managed,
            old_managed_map=old_managed_map,
        )

        declared_edges = []
        for edge in edges:
            if edge.get("source_kind") != "declared":
                continue
            item: dict[str, Any] = {
                "id": validate_node_id(edge["id"]),
                "source": validate_node_id(edge["source"]),
                "target": validate_node_id(edge["target"]),
                "kind": edge.get("kind") or "planned",
                "source_kind": "declared",
                "rule_status": edge.get("rule_status") or "allowed",
                "label": str(edge.get("label") or "")[:120],
            }
            if edge.get("source_port"):
                item["source_port"] = validate_node_id(edge["source_port"])
            if edge.get("target_port"):
                item["target_port"] = validate_node_id(edge["target_port"])
            declared_edges.append(item)

        clean_ownership: dict[str, str] = {}
        raw_own = existing_l1.get("file_ownership") if file_ownership is None else file_ownership
        if isinstance(raw_own, dict):
            for rel, owner_id in raw_own.items():
                try:
                    clean_ownership[normalize_rel_path(rel)] = validate_node_id(owner_id)
                except ValueError:
                    continue

        clean_pending = []
        raw_pe = existing_l1.get("pending_edges") if pending_edges is None else pending_edges
        for item in raw_pe or []:
            pe = sanitize_pending_edge(item)
            if pe:
                clean_pending.append(pe)

        new_managed = sorted(fname for fname, _rec in module_files)
        prune_managed = sorted(old_managed - set(new_managed))

        payload = {
            "schema_version": SCHEMA_VERSION,
            "name": str(name or existing_l1.get("name") or os.path.basename(os.path.abspath(workdir)))[:120],
            "nodes": top_nodes,
            "edges": declared_edges,
            "rules": final_rules,
            "federated_refs": final_fed,
            "managed_module_files": new_managed,
            "managed_module_map": new_managed_map,
            "file_ownership": clean_ownership,
            "pending_edges": clean_pending,
            "metadata": final_meta,
        }

        tx_id = uuid.uuid4().hex[:10]
        staging_dir = os.path.join(any_dir, f".staging-{tx_id}")
        backup_dir = os.path.join(any_dir, f".backup-{tx_id}")
        os.makedirs(os.path.join(staging_dir, "modules"), exist_ok=True)
        os.makedirs(os.path.join(backup_dir, "modules"), exist_ok=True)

        backed_up: list[tuple[str, str]] = []
        created_new: list[str] = []

        try:
            staged_arch = os.path.join(staging_dir, "arch.json")
            _write_json_direct(staged_arch, payload)
            staged_mods: list[tuple[str, str]] = []
            for fname, rec in module_files:
                sp = os.path.join(staging_dir, "modules", fname)
                _write_json_direct(sp, rec)
                staged_mods.append((sp, os.path.join(mod_dir, fname)))

            if os.path.isfile(arch_file):
                bp = os.path.join(backup_dir, "arch.json")
                shutil.copy2(arch_file, bp)
                backed_up.append((bp, arch_file))
            else:
                created_new.append(arch_file)

            for _sp, dst in staged_mods:
                if os.path.isfile(dst):
                    bp = os.path.join(backup_dir, "modules", os.path.basename(dst))
                    shutil.copy2(dst, bp)
                    backed_up.append((bp, dst))
                else:
                    created_new.append(dst)

            for fname in prune_managed:
                old_path = os.path.join(mod_dir, fname)
                if os.path.isfile(old_path):
                    bp = os.path.join(backup_dir, "modules", fname)
                    shutil.copy2(old_path, bp)
                    backed_up.append((bp, old_path))

            for sp, dst in staged_mods:
                os.replace(sp, dst)
            os.replace(staged_arch, arch_file)
            for fname in prune_managed:
                old_path = os.path.join(mod_dir, fname)
                if os.path.isfile(old_path):
                    os.remove(old_path)
        except Exception:
            for p in created_new:
                try:
                    if os.path.isfile(p):
                        os.remove(p)
                except OSError:
                    # Expected: rollback cleanup is best-effort before re-raising the commit failure.
                    pass
            for bp, orig in backed_up:
                try:
                    if os.path.isfile(bp):
                        os.makedirs(os.path.dirname(orig), exist_ok=True)
                        shutil.copy2(bp, orig)
                except OSError:
                    # Expected: backup restoration is best-effort before re-raising the commit failure.
                    pass
            raise
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)
            shutil.rmtree(backup_dir, ignore_errors=True)

        return {
            "arch_file": normalize_rel_path(".any/arch.json"),
            "module_count": len(top_nodes) + len(module_files),
            "module_files": len(module_files),
            "edge_count": len(declared_edges),
            "rules_count": len(final_rules),
            "federated_refs_count": len(final_fed),
            "manifest_digest": manifest_disk_digest(workdir),
        }


# ---------------- Layer 2: index.sqlite3 ----------------

class ArchIndexStore:
    """Layer 2 SQLite store with baseline-isolated drafts, undo/redo, and scoped idempotency."""

    def __init__(self, workdir: str, workspace_id: str | None = None):
        self.workdir = os.path.abspath(workdir)
        self.workspace_id = workspace_id or workspace_id_for(self.workdir)
        self.db_path = os.path.join(workspace_dir(self.workspace_id), "index.sqlite3")
        with _connect(self.db_path) as conn:
            ensure_layer2_schema(conn)
        ensure_layer3_schemas(self.workspace_id)

    def _get_meta(self, conn: sqlite3.Connection, key: str, default: str = "") -> str:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def _set_meta(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def get_active_baseline_id(self) -> str:
        with _connect(self.db_path) as conn:
            return self._get_meta(conn, "active_baseline_id", "")

    def get_workspace_epoch(self) -> int:
        with _connect(self.db_path) as conn:
            raw = self._get_meta(conn, "workspace_epoch", "1")
            try:
                return max(1, int(raw))
            except ValueError:
                return 1

    def load_file_index(self) -> dict[str, dict[str, Any]]:
        with _connect(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM files").fetchall()
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            out[row["rel_path"]] = {
                "rel_path": row["rel_path"],
                "role": row["role"],
                "lang": row["lang"],
                "size": row["size"],
                "mtime_ns": row["mtime_ns"],
                "sha1": row["sha1"],
                "tracked": bool(row["tracked"]),
                "lines": row["lines"],
                "symbols": json.loads(row["symbols_json"] or "[]"),
                "imports": json.loads(row["imports_json"] or "[]"),
                "unresolved_imports": json.loads(row["unresolved_json"] or "[]"),
                "analyzed": bool(row["analyzed"]),
                "routes": json.loads(row["routes_json"] or "[]"),
                "warnings": json.loads(row["warnings_json"] or "[]"),
                "updated_ms": row["updated_ms"],
            }
        return out

    def save_file_index(self, files: dict[str, dict[str, Any]]) -> None:
        ts = now_ms()
        with _connect(self.db_path) as conn:
            existing = {r["rel_path"] for r in conn.execute("SELECT rel_path FROM files").fetchall()}
            removed = existing - set(files.keys())
            if removed:
                conn.executemany("DELETE FROM files WHERE rel_path = ?", [(p,) for p in removed])
            rows = [
                (
                    rel,
                    info.get("role", "other"),
                    info.get("lang", ""),
                    int(info.get("size", 0)),
                    int(info.get("mtime_ns", 0)),
                    str(info.get("sha1", "")),
                    1 if info.get("tracked", True) else 0,
                    int(info.get("lines", 0)),
                    json.dumps(info.get("symbols") or [], ensure_ascii=False),
                    json.dumps(info.get("imports") or [], ensure_ascii=False),
                    json.dumps(info.get("unresolved_imports") or [], ensure_ascii=False),
                    1 if info.get("analyzed", True) else 0,
                    json.dumps(info.get("routes") or [], ensure_ascii=False),
                    json.dumps(info.get("warnings") or [], ensure_ascii=False),
                    int(info.get("updated_ms") or ts),
                )
                for rel, info in files.items()
            ]
            conn.executemany(
                """
                INSERT INTO files (
                    rel_path, role, lang, size, mtime_ns, sha1, tracked, lines,
                    symbols_json, imports_json, unresolved_json, analyzed, routes_json, warnings_json, updated_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    role=excluded.role,
                    lang=excluded.lang,
                    size=excluded.size,
                    mtime_ns=excluded.mtime_ns,
                    sha1=excluded.sha1,
                    tracked=excluded.tracked,
                    lines=excluded.lines,
                    symbols_json=excluded.symbols_json,
                    imports_json=excluded.imports_json,
                    unresolved_json=excluded.unresolved_json,
                    analyzed=excluded.analyzed,
                    routes_json=excluded.routes_json,
                    warnings_json=excluded.warnings_json,
                    updated_ms=excluded.updated_ms
                """,
                rows,
            )

    def check_idempotent(
        self,
        *,
        actor_id: str,
        request_id: str,
        action: str,
        payload_digest: str,
    ) -> tuple[str, dict[str, Any] | None]:
        """Return ('miss', None), ('replay', response), or ('conflict', meta)."""
        if not request_id:
            return "miss", None
        with _connect(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT action, payload_digest, response_json
                FROM idempotency_v2
                WHERE workspace_id = ? AND actor_id = ? AND request_id = ?
                """,
                (self.workspace_id, _safe_user_id(actor_id), request_id[:120]),
            ).fetchone()
        if row is None:
            return "miss", None
        if row["action"] != action or row["payload_digest"] != payload_digest:
            return "conflict", {"recorded_action": row["action"]}
        try:
            data = json.loads(row["response_json"])
            return ("replay", data) if isinstance(data, dict) else ("miss", None)
        except json.JSONDecodeError:
            return "miss", None

    def record_idempotent(
        self,
        *,
        actor_id: str,
        request_id: str,
        action: str,
        payload_digest: str,
        response: dict[str, Any],
    ) -> None:
        if not request_id:
            return
        with _connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO idempotency_v2 (
                    workspace_id, actor_id, request_id, action, payload_digest, created_ms, response_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.workspace_id,
                    _safe_user_id(actor_id),
                    request_id[:120],
                    action[:60],
                    payload_digest[:64],
                    now_ms(),
                    json.dumps(response, ensure_ascii=False),
                ),
            )
            conn.execute(
                """
                DELETE FROM idempotency_v2
                WHERE rowid NOT IN (
                    SELECT rowid FROM idempotency_v2 ORDER BY created_ms DESC LIMIT ?
                )
                """,
                (MAX_IDEMPOTENCY_ENTRIES,),
            )

    def load_draft(self, baseline_id: str | None = None) -> dict[str, Any] | None:
        with _connect(self.db_path) as conn:
            bid = baseline_id or self._get_meta(conn, "active_baseline_id", "default")
            row = conn.execute("SELECT * FROM baseline_drafts WHERE baseline_id = ?", (bid,)).fetchone()
            if row is None:
                return None
            epoch = max(1, int(self._get_meta(conn, "workspace_epoch", "1") or "1"))
            undo_count = conn.execute("SELECT COUNT(*) AS c FROM undo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
            redo_count = conn.execute("SELECT COUNT(*) AS c FROM redo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
        return {
            "workspace_id": self.workspace_id,
            "baseline_id": bid,
            "revision": int(row["revision"]),
            "workspace_epoch": epoch,
            "head_ref": row["head_ref"],
            "scale_tier": row["scale_tier"],
            "scanned_ms": int(row["scanned_ms"]),
            "base_manifest_digest": row["base_manifest_digest"] or "",
            "nodes": json.loads(row["nodes_json"] or "[]"),
            "edges": json.loads(row["edges_json"] or "[]"),
            "draft_meta": _normalize_draft_meta(json.loads(row["draft_meta_json"] or "{}")),
            "summary": json.loads(row["summary_json"] or "{}"),
            "undo_depth": int(undo_count),
            "redo_depth": int(redo_count),
        }

    def activate_baseline(self, baseline_id: str, *, bump_epoch: bool = False) -> int:
        with _connect(self.db_path) as conn:
            epoch = max(1, int(self._get_meta(conn, "workspace_epoch", "1") or "1"))
            prev_active = self._get_meta(conn, "active_baseline_id", "")
            if bump_epoch or (prev_active and prev_active != baseline_id):
                epoch += 1
                self._set_meta(conn, "workspace_epoch", str(epoch))
            self._set_meta(conn, "active_baseline_id", baseline_id)
            return epoch

    def save_draft(
        self,
        *,
        baseline_id: str = "default",
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        summary: dict[str, Any],
        scale_tier: str,
        head_ref: str,
        draft_meta: dict[str, Any] | None = None,
        base_manifest_digest: str | None = None,
        scanned_ms: int | None = None,
        bump_epoch: bool = False,
        push_undo_label: str | None = None,
        clear_redo: bool = False,
    ) -> dict[str, Any]:
        bid = str(baseline_id or "default")
        with _connect(self.db_path) as conn:
            prev = conn.execute("SELECT * FROM baseline_drafts WHERE baseline_id = ?", (bid,)).fetchone()
            epoch = max(1, int(self._get_meta(conn, "workspace_epoch", "1") or "1"))
            prev_active = self._get_meta(conn, "active_baseline_id", "")
            if bump_epoch or (prev_active and prev_active != bid):
                epoch += 1
            self._set_meta(conn, "workspace_epoch", str(epoch))
            self._set_meta(conn, "active_baseline_id", bid)

            revision = (int(prev["revision"]) + 1) if prev else 1
            if prev and push_undo_label:
                conn.execute(
                    """
                    INSERT INTO undo_stack (baseline_id, created_ms, label, nodes_json, edges_json, draft_meta_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (bid, now_ms(), push_undo_label[:120], prev["nodes_json"], prev["edges_json"], prev["draft_meta_json"] or "{}"),
                )
                conn.execute(
                    """
                    DELETE FROM undo_stack
                    WHERE baseline_id = ? AND seq NOT IN (
                        SELECT seq FROM undo_stack WHERE baseline_id = ? ORDER BY seq DESC LIMIT ?
                    )
                    """,
                    (bid, bid, MAX_UNDO_HISTORY),
                )
            if clear_redo or push_undo_label:
                conn.execute("DELETE FROM redo_stack WHERE baseline_id = ?", (bid,))

            ts = int(scanned_ms if scanned_ms is not None else (prev["scanned_ms"] if prev else now_ms()))
            digest = base_manifest_digest if base_manifest_digest is not None else (prev["base_manifest_digest"] if prev else "")
            meta_obj = _normalize_draft_meta(
                draft_meta if draft_meta is not None else (json.loads(prev["draft_meta_json"] or "{}") if prev else {})
            )
            nodes_json = json.dumps(nodes, ensure_ascii=False)
            edges_json = json.dumps(edges, ensure_ascii=False)
            meta_json = json.dumps(meta_obj, ensure_ascii=False)
            summary_json = json.dumps(summary, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO baseline_drafts (
                    baseline_id, revision, head_ref, scale_tier, scanned_ms,
                    base_manifest_digest, nodes_json, edges_json, draft_meta_json, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(baseline_id) DO UPDATE SET
                    revision=excluded.revision,
                    head_ref=excluded.head_ref,
                    scale_tier=excluded.scale_tier,
                    scanned_ms=excluded.scanned_ms,
                    base_manifest_digest=excluded.base_manifest_digest,
                    nodes_json=excluded.nodes_json,
                    edges_json=excluded.edges_json,
                    draft_meta_json=excluded.draft_meta_json,
                    summary_json=excluded.summary_json
                """,
                (bid, revision, head_ref, scale_tier, ts, digest, nodes_json, edges_json, meta_json, summary_json),
            )
            undo_count = conn.execute("SELECT COUNT(*) AS c FROM undo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
            redo_count = conn.execute("SELECT COUNT(*) AS c FROM redo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
        return {
            "workspace_id": self.workspace_id,
            "baseline_id": bid,
            "revision": revision,
            "workspace_epoch": epoch,
            "head_ref": head_ref,
            "scale_tier": scale_tier,
            "scanned_ms": ts,
            "base_manifest_digest": digest,
            "nodes": nodes,
            "edges": edges,
            "draft_meta": meta_obj,
            "summary": summary,
            "undo_depth": int(undo_count),
            "redo_depth": int(redo_count),
        }

    def pop_undo(self, baseline_id: str = "default") -> dict[str, Any] | None:
        bid = str(baseline_id or "default")
        with _connect(self.db_path) as conn:
            top = conn.execute(
                "SELECT * FROM undo_stack WHERE baseline_id = ? ORDER BY seq DESC LIMIT 1",
                (bid,),
            ).fetchone()
            prev = conn.execute("SELECT * FROM baseline_drafts WHERE baseline_id = ?", (bid,)).fetchone()
            if top is None or prev is None:
                return None
            epoch = max(1, int(self._get_meta(conn, "workspace_epoch", "1") or "1"))
            conn.execute(
                """
                INSERT INTO redo_stack (baseline_id, created_ms, label, nodes_json, edges_json, draft_meta_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (bid, now_ms(), top["label"], prev["nodes_json"], prev["edges_json"], prev["draft_meta_json"] or "{}"),
            )
            revision = int(prev["revision"]) + 1
            conn.execute("DELETE FROM undo_stack WHERE seq = ?", (top["seq"],))
            conn.execute(
                "UPDATE baseline_drafts SET revision = ?, nodes_json = ?, edges_json = ?, draft_meta_json = ? WHERE baseline_id = ?",
                (revision, top["nodes_json"], top["edges_json"], top["draft_meta_json"] or "{}", bid),
            )
            undo_count = conn.execute("SELECT COUNT(*) AS c FROM undo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
            redo_count = conn.execute("SELECT COUNT(*) AS c FROM redo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
            return {
                "workspace_id": self.workspace_id,
                "baseline_id": bid,
                "revision": revision,
                "workspace_epoch": epoch,
                "head_ref": prev["head_ref"],
                "scale_tier": prev["scale_tier"],
                "scanned_ms": int(prev["scanned_ms"]),
                "base_manifest_digest": prev["base_manifest_digest"] or "",
                "nodes": json.loads(top["nodes_json"]),
                "edges": json.loads(top["edges_json"]),
                "draft_meta": _normalize_draft_meta(json.loads(top["draft_meta_json"] or "{}")),
                "summary": json.loads(prev["summary_json"] or "{}"),
                "undo_depth": int(undo_count),
                "redo_depth": int(redo_count),
                "restored_label": top["label"],
            }

    def pop_redo(self, baseline_id: str = "default") -> dict[str, Any] | None:
        bid = str(baseline_id or "default")
        with _connect(self.db_path) as conn:
            top = conn.execute(
                "SELECT * FROM redo_stack WHERE baseline_id = ? ORDER BY seq DESC LIMIT 1",
                (bid,),
            ).fetchone()
            prev = conn.execute("SELECT * FROM baseline_drafts WHERE baseline_id = ?", (bid,)).fetchone()
            if top is None or prev is None:
                return None
            epoch = max(1, int(self._get_meta(conn, "workspace_epoch", "1") or "1"))
            conn.execute(
                """
                INSERT INTO undo_stack (baseline_id, created_ms, label, nodes_json, edges_json, draft_meta_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (bid, now_ms(), top["label"], prev["nodes_json"], prev["edges_json"], prev["draft_meta_json"] or "{}"),
            )
            revision = int(prev["revision"]) + 1
            conn.execute("DELETE FROM redo_stack WHERE seq = ?", (top["seq"],))
            conn.execute(
                "UPDATE baseline_drafts SET revision = ?, nodes_json = ?, edges_json = ?, draft_meta_json = ? WHERE baseline_id = ?",
                (revision, top["nodes_json"], top["edges_json"], top["draft_meta_json"] or "{}", bid),
            )
            undo_count = conn.execute("SELECT COUNT(*) AS c FROM undo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
            redo_count = conn.execute("SELECT COUNT(*) AS c FROM redo_stack WHERE baseline_id = ?", (bid,)).fetchone()["c"]
            return {
                "workspace_id": self.workspace_id,
                "baseline_id": bid,
                "revision": revision,
                "workspace_epoch": epoch,
                "head_ref": prev["head_ref"],
                "scale_tier": prev["scale_tier"],
                "scanned_ms": int(prev["scanned_ms"]),
                "base_manifest_digest": prev["base_manifest_digest"] or "",
                "nodes": json.loads(top["nodes_json"]),
                "edges": json.loads(top["edges_json"]),
                "draft_meta": _normalize_draft_meta(json.loads(top["draft_meta_json"] or "{}")),
                "summary": json.loads(prev["summary_json"] or "{}"),
                "undo_depth": int(undo_count),
                "redo_depth": int(redo_count),
                "restored_label": top["label"],
            }


# ---------------- Layer 4: Personal view preferences ----------------

def layer4_view_path(user_id: str, workspace_id: str) -> str:
    safe_ws = re.sub(r"[^A-Za-z0-9._-]+", "_", str(workspace_id or "ws"))[:64] or "ws"
    return os.path.join(_arch_root(), "views", _safe_user_id(user_id), f"{safe_ws}.json")


def load_view(user_id: str, workspace_id: str) -> dict[str, Any]:
    path = layer4_view_path(user_id, workspace_id)
    data = common.read_json(path)
    if not isinstance(data, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "viewport": {"x": 0, "y": 0, "scale": 1.0},
            "positions": {},
            "pinned": [],
            "expanded_hubs": [],
            "visible_roles": ["source"],
            "mode": "arch",
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "viewport": data.get("viewport") if isinstance(data.get("viewport"), dict) else {"x": 0, "y": 0, "scale": 1.0},
        "positions": data.get("positions") if isinstance(data.get("positions"), dict) else {},
        "pinned": list(data.get("pinned") or []),
        "expanded_hubs": list(data.get("expanded_hubs") or []),
        "visible_roles": list(data.get("visible_roles") or ["source"]),
        "mode": str(data.get("mode") or "arch"),
    }


def save_view(user_id: str, workspace_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    """Update Layer 4 personal view settings; never touches Layer 1 or execution semantics."""
    with _LOCK:
        current = load_view(user_id, workspace_id)
        if isinstance(patch.get("viewport"), dict):
            vp = patch["viewport"]
            current["viewport"] = {
                "x": float(vp.get("x", current["viewport"].get("x", 0))),
                "y": float(vp.get("y", current["viewport"].get("y", 0))),
                "scale": max(0.2, min(3.0, float(vp.get("scale", current["viewport"].get("scale", 1.0))))),
            }
        if isinstance(patch.get("positions"), dict):
            positions = dict(current.get("positions") or {})
            for nid, coord in patch["positions"].items():
                if not isinstance(coord, dict):
                    continue
                try:
                    clean_id = validate_node_id(str(nid))
                except ValueError:
                    continue
                positions[clean_id] = {
                    "x": round(float(coord.get("x", 0)), 1),
                    "y": round(float(coord.get("y", 0)), 1),
                }
            current["positions"] = positions
        if isinstance(patch.get("pinned"), list):
            pinned = []
            for nid in patch["pinned"]:
                try:
                    cid = validate_node_id(str(nid))
                except ValueError:
                    continue
                if cid not in pinned:
                    pinned.append(cid)
            current["pinned"] = pinned
        if isinstance(patch.get("expanded_hubs"), list):
            current["expanded_hubs"] = [str(x) for x in patch["expanded_hubs"] if isinstance(x, str)][:200]
        if isinstance(patch.get("visible_roles"), list):
            roles = [str(r) for r in patch["visible_roles"] if isinstance(r, str)]
            if roles:
                current["visible_roles"] = roles
        if isinstance(patch.get("mode"), str) and patch["mode"] in ("arch", "build", "run"):
            current["mode"] = patch["mode"]
        _atomic_write_json(layer4_view_path(user_id, workspace_id), current)
        return current
