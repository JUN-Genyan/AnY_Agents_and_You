# -*- coding: utf-8 -*-
"""Orchestration service for AnY Engineering Space (Phase A1-R1 hardened).

Key invariants enforced here:
1. Unified resource ownership (Priority: explicit file ownership > declared module path >
   auto-scan derivation > unassigned tray). Each physical file has at most ONE direct write owner.
2. Three-way merge between Layer 1 manifest, uncommitted user draft operations (edits/deletes/
   ownership/pending edges), and fresh Layer 2 scan facts.
3. Optimistic concurrency control (`workspace_id`, `workspace_epoch`, `base_revision`) +
   idempotency (`request_id`) inside the service lock & SQLite transaction boundary.
4. Proxy ports on `group`, non-destructive edge preservation (`pending_edges` / auto-rewire)
   on `ungroup`, and full `undo`/`redo` restoration.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
from collections import defaultdict
from typing import Any

from .arch_group import build_auto_graph
from .arch_model import (
    DEFAULT_VISIBLE_ROLES,
    EXECUTION_MODES,
    FILE_ROLES,
    IMPL_STATES,
    NODE_KINDS,
    RULE_STATUSES,
    RUNTIME_STATES,
    STRUCTURE_STATES,
    coerce_enum,
    make_edge,
    make_node,
    new_node_id,
    new_port_id,
    normalize_rel_path,
    now_ms,
    sanitize_pending_edge,
    sanitize_port,
    validate_node_id,
)
from .arch_scan import detect_git_baseline, scan_workspace
from .arch_store import (
    ArchIndexStore,
    default_draft_meta,
    load_view,
    manifest_disk_digest,
    read_layer1,
    save_view,
    write_layer1,
)

_SERVICE_LOCK = threading.RLock()
_EDITABLE_NODE_FIELDS = (
    "title",
    "summary",
    "kind",
    "parent_id",
    "paths",
    "ports",
    "structure_state",
    "impl_state",
    "runtime_state",
    "execution_mode",
    "is_shared_hub",
    "tags",
)


class ArchConflictError(Exception):
    """Raised on stale revision/epoch, external manifest drift, or idempotency reuse conflicts."""

    def __init__(
        self,
        message: str,
        *,
        workspace_id: str,
        workspace_epoch: int,
        revision: int,
        code: str = "ARCH_VERSION_CONFLICT",
        requires_merge: bool = False,
        extra: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.workspace_id = workspace_id
        self.workspace_epoch = workspace_epoch
        self.revision = revision
        self.code = code
        self.requires_merge = requires_merge
        self.extra = dict(extra or {})

    def to_payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "error": str(self),
            "code": self.code,
            "conflict": True,
            "workspace_id": self.workspace_id,
            "current_workspace_epoch": self.workspace_epoch,
            "current_revision": self.revision,
        }
        if self.requires_merge:
            out["requires_merge"] = True
        out.update(self.extra)
        return out


def _payload_digest(action: str, payload: dict[str, Any]) -> str:
    """Deterministic digest of semantic request parameters (excluding transport envelope keys)."""
    ignore = {"project", "workdir", "workspace_id", "workspace_epoch", "base_revision", "request_id", "action"}
    semantic = {k: payload[k] for k in sorted(payload.keys()) if k not in ignore}
    raw = json.dumps({"action": action, "params": semantic}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _compute_ancestors(nodes_by_id: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Return [node_id, parent_id, grandparent_id, ...] for every node (cycle-safe)."""
    ancestors: dict[str, list[str]] = {}
    for nid in nodes_by_id:
        chain: list[str] = []
        cur: str | None = nid
        seen: set[str] = set()
        while cur and cur in nodes_by_id and cur not in seen:
            seen.add(cur)
            chain.append(cur)
            cur = nodes_by_id[cur].get("parent_id")
        ancestors[nid] = chain
    return ancestors


def _collect_subtree_file_nodes(nodes: list[dict[str, Any]], root_ids: set[str]) -> list[dict[str, Any]]:
    by_id = {n["id"]: n for n in nodes}
    ancestors = _compute_ancestors(by_id)
    out: list[dict[str, Any]] = []
    for n in nodes:
        if n.get("kind") == "file" and n.get("paths"):
            if any(anc in root_ids for anc in ancestors.get(n["id"], ())):
                out.append(n)
    return out


def _sync_container_ownership(
    nodes: list[dict[str, Any]],
    explicit_ownership: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Enforce single-write-owner invariant for every physical file and sync container `paths`.

    - Any file node's `parent_id` defines its direct write-owner container.
    - Explicit ownership entries pointing to nonexistent containers are pruned.
    - Container `paths` for modules/groups are strictly synchronized with the file nodes
      they actually own (preserving any declared non-existent planned file paths that are
      not owned by another module).
    """
    by_id = {n["id"]: n for n in nodes}
    file_nodes_by_path: dict[str, dict[str, Any]] = {}
    for n in nodes:
        if n.get("kind") == "file" and n.get("paths"):
            file_nodes_by_path[n["paths"][0]] = n

    # Clean explicit_ownership against live containers
    clean_own: dict[str, str] = {}
    for rel, owner_id in (explicit_ownership or {}).items():
        if owner_id in by_id and by_id[owner_id].get("kind") in ("domain", "module", "group"):
            clean_own[rel] = owner_id
            fnode = file_nodes_by_path.get(rel)
            if fnode is not None and fnode.get("parent_id") != owner_id:
                fnode["parent_id"] = owner_id

    # Compute authoritative direct owner of every existing file node
    direct_owner_of_path: dict[str, str] = {}
    owned_paths_by_container: dict[str, list[str]] = defaultdict(list)
    for rel, fnode in sorted(file_nodes_by_path.items()):
        pid = fnode.get("parent_id")
        if pid and pid in by_id:
            direct_owner_of_path[rel] = pid
            owned_paths_by_container[pid].append(rel)

    # Synchronize module/group container `paths`:
    # - Remove any existing physical file path whose direct owner is now a DIFFERENT container.
    # - Add all physical file paths whose direct owner IS this container.
    # - Keep declared planned file paths that don't exist yet on disk (unless claimed elsewhere).
    claimed_planned: set[str] = set()
    for n in nodes:
        if n.get("kind") not in ("module", "group"):
            continue
        nid = n["id"]
        next_paths: list[str] = []
        for p in owned_paths_by_container.get(nid, ()):
            if p not in next_paths:
                next_paths.append(p)
        for p in n.get("paths") or []:
            if p in direct_owner_of_path:
                # Physical file exists: only keep if THIS container is its sole write owner
                if direct_owner_of_path[p] == nid and p not in next_paths:
                    next_paths.append(p)
            else:
                # Planned / non-existent file path: allow at most one owner module
                if p not in claimed_planned and p not in next_paths:
                    claimed_planned.add(p)
                    next_paths.append(p)
        n["paths"] = next_paths

    return nodes, clean_own


def _three_way_merge(
    *,
    layer1: dict[str, Any],
    scan_nodes: list[dict[str, Any]],
    scan_edges: list[dict[str, Any]],
    prev_draft: dict[str, Any] | None,
    current_digest: str,
    branch_changed: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Three-way merge: Layer 1 manifest + uncommitted draft edits + fresh scan facts.

    Guarantees:
    - Uncommitted edits (rename, summary, state, parent move, ports) survive rescan.
    - Explicitly deleted/ungrouped nodes & edges NEVER resurrect on rescan.
    - Explicit file ownership (Priority 1) overrides declared module paths (Priority 2)
      and auto-scan grouping (Priority 3).
    - Branch change resets stale deleted_node_ids so deleted items from branch A don't hide
      nodes on branch B, while recording conflicts if disk Layer 1 collided with local edits.
    """
    prev_meta = copy.deepcopy(prev_draft.get("draft_meta") or default_draft_meta()) if prev_draft else default_draft_meta()
    prev_nodes_by_id = {n["id"]: n for n in (prev_draft.get("nodes") or [])} if prev_draft else {}
    prev_edges_by_id = {e["id"]: e for e in (prev_draft.get("edges") or [])} if prev_draft else {}
    prev_digest = (prev_draft.get("base_manifest_digest") or "") if prev_draft else ""

    if branch_changed:
        # On branch switch, do not carry over old branch's deletions onto the new branch
        prev_meta["deleted_node_ids"] = []
        prev_meta["deleted_edge_ids"] = []

    deleted_nodes = set(prev_meta.get("deleted_node_ids") or [])
    deleted_edges = set(prev_meta.get("deleted_edge_ids") or [])
    edited_nodes: dict[str, dict[str, Any]] = dict(prev_meta.get("edited_nodes") or {})
    created_node_ids: list[str] = list(prev_meta.get("created_nodes") or [])
    conflicts: list[dict[str, Any]] = []

    manifest_changed = bool(prev_digest and current_digest and prev_digest != current_digest)

    # Start from fresh scan nodes
    by_id: dict[str, dict[str, Any]] = {}
    scan_by_id: dict[str, dict[str, Any]] = {}
    path_to_file_node: dict[str, str] = {}
    for n in scan_nodes:
        copy_n = copy.deepcopy(n)
        scan_by_id[copy_n["id"]] = copy_n
        if copy_n["id"] not in deleted_nodes:
            by_id[copy_n["id"]] = copy_n
        if copy_n["kind"] == "file" and copy_n.get("paths"):
            path_to_file_node[copy_n["paths"][0]] = copy_n["id"]

    # Overlay Layer 1 declarations (respecting deleted_node_ids)
    layer1_nodes_by_id: dict[str, dict[str, Any]] = {}
    for decl in layer1.get("nodes") or []:
        nid = decl["id"]
        layer1_nodes_by_id[nid] = decl
        if nid in deleted_nodes:
            if manifest_changed:
                conflicts.append({
                    "kind": "delete_vs_manifest",
                    "node_id": nid,
                    "title": decl.get("title") or nid,
                    "message": f"磁盘 .any 声明更新了节点 {decl.get('title') or nid}，但本地草稿已将其删除/拆散（已保留本地删除）。",
                })
            continue
        if nid in by_id:
            merged = dict(by_id[nid])
            merged["title"] = decl["title"]
            if decl.get("summary"):
                merged["summary"] = decl["summary"]
            if decl.get("parent_id") is not None:
                merged["parent_id"] = decl["parent_id"]
            if decl.get("paths") is not None:
                merged["paths"] = list(decl["paths"])
            if decl.get("ports"):
                merged["ports"] = copy.deepcopy(decl["ports"])
            merged["structure_state"] = decl.get("structure_state") or "declared"
            merged["execution_mode"] = decl.get("execution_mode") or merged.get("execution_mode", "legacy")
            merged["is_shared_hub"] = bool(decl.get("is_shared_hub", merged.get("is_shared_hub", False)))
            if decl.get("tags"):
                merged["tags"] = list(dict.fromkeys([*(merged.get("tags") or []), *decl["tags"]]))
            merged["origin"] = "merged"
            by_id[nid] = merged
        else:
            matched_files = [p for p in (decl.get("paths") or []) if p in path_to_file_node]
            impl_state = decl.get("impl_state") or ("implemented" if matched_files else "missing")
            if not matched_files and impl_state == "implemented":
                impl_state = "missing"
            copy_decl = copy.deepcopy(decl)
            copy_decl["impl_state"] = impl_state
            copy_decl["origin"] = "declared"
            by_id[nid] = copy_decl

    # Replay uncommitted created nodes from prev_draft
    for cid in created_node_ids:
        if cid in deleted_nodes:
            continue
        if cid not in by_id and cid in prev_nodes_by_id:
            by_id[cid] = copy.deepcopy(prev_nodes_by_id[cid])

    # Priority 2: Apply Layer 1 declared module paths (only when not overridden by Priority 1 ownership)
    # Build merged explicit ownership: Layer 1 file_ownership overridden by uncommitted draft file_ownership
    effective_ownership: dict[str, str] = {}
    for rel, owner_id in (layer1.get("file_ownership") or {}).items():
        if owner_id in by_id and owner_id not in deleted_nodes:
            effective_ownership[rel] = owner_id
    for rel, owner_id in (prev_meta.get("file_ownership") or {}).items():
        if owner_id in by_id and owner_id not in deleted_nodes:
            effective_ownership[rel] = owner_id

    for decl in layer1.get("nodes") or []:
        did = decl["id"]
        if did in deleted_nodes or did not in by_id:
            continue
        if decl.get("kind") not in ("module", "group", "domain"):
            continue
        for p in decl.get("paths") or []:
            if p in effective_ownership:
                # Priority 1 explicit ownership wins over Priority 2 module path list
                continue
            fid = path_to_file_node.get(p)
            if fid and fid in by_id and fid != did:
                by_id[fid]["parent_id"] = did

    # Priority 1: Apply explicit file ownership (authoritative write owner)
    for rel, owner_id in effective_ownership.items():
        fid = path_to_file_node.get(rel)
        if fid and fid in by_id and owner_id in by_id and fid != owner_id:
            by_id[fid]["parent_id"] = owner_id

    # Replay uncommitted field edits from edited_nodes (NEVER overwritten by Layer 1 or scan!)
    for nid, patch in edited_nodes.items():
        if nid in deleted_nodes or nid not in by_id:
            continue
        if manifest_changed and nid in layer1_nodes_by_id:
            conflicts.append({
                "kind": "edit_vs_manifest",
                "node_id": nid,
                "title": by_id[nid].get("title") or nid,
                "message": f"磁盘 .any 声明和本地未提交编辑同时修改了节点 {nid}（已保留本地未提交修改）。",
            })
        target = by_id[nid]
        for field_name, val in patch.items():
            if field_name not in _EDITABLE_NODE_FIELDS:
                continue
            if field_name == "parent_id":
                if val is None or val in by_id:
                    target["parent_id"] = val
            else:
                target[field_name] = copy.deepcopy(val)
        if target.get("origin") == "scan":
            target["origin"] = "merged"

    # Heal any dangling parent_id pointing to a deleted container (lift to root or parent)
    for n in by_id.values():
        pid = n.get("parent_id")
        if pid and pid not in by_id:
            n["parent_id"] = None

    # Enforce single-owner invariant and synchronize container `paths`
    merged_nodes, clean_own = _sync_container_ownership(list(by_id.values()), effective_ownership)
    final_ids = {n["id"] for n in merged_nodes}

    # Merge edges: Layer 1 declared edges + uncommitted declared edges - deleted_edge_ids + fresh static edges
    edges: list[dict[str, Any]] = []
    declared_by_id: dict[str, dict[str, Any]] = {}
    declared_pairs: dict[tuple[str, str], dict[str, Any]] = {}

    for edge in layer1.get("edges") or []:
        if edge["id"] in deleted_edges:
            continue
        if edge["source"] in final_ids and edge["target"] in final_ids:
            e = copy.deepcopy(edge)
            declared_by_id[e["id"]] = e

    for eid, edge in prev_edges_by_id.items():
        if edge.get("source_kind") != "declared" or eid in deleted_edges:
            continue
        if edge["source"] in final_ids and edge["target"] in final_ids:
            declared_by_id[eid] = copy.deepcopy(edge)

    for e in declared_by_id.values():
        declared_pairs[(e["source"], e["target"])] = e
        edges.append(e)

    for edge in scan_edges:
        if edge["source"] in final_ids and edge["target"] in final_ids:
            item = copy.deepcopy(edge)
            pair = (item["source"], item["target"])
            if pair in declared_pairs:
                item["rule_status"] = declared_pairs[pair].get("rule_status") or "allowed"
            else:
                item["rule_status"] = "unknown"
            edges.append(item)

    # Preserve pending_edges (union of Layer 1 + draft, excluding explicitly deleted)
    merged_pending: list[dict[str, Any]] = []
    seen_pe: set[str] = set()
    for src_pe in (*(layer1.get("pending_edges") or []), *(prev_meta.get("pending_edges") or [])):
        pe = sanitize_pending_edge(src_pe)
        if pe and pe["id"] not in deleted_edges and pe["id"] not in seen_pe:
            seen_pe.add(pe["id"])
            merged_pending.append(pe)

    next_meta = {
        "edited_nodes": {k: v for k, v in edited_nodes.items() if k in final_ids},
        "created_nodes": [cid for cid in created_node_ids if cid in final_ids],
        "deleted_node_ids": sorted(deleted_nodes),
        "deleted_edge_ids": sorted(deleted_edges),
        "file_ownership": clean_own,
        "pending_edges": merged_pending,
        "conflicts": conflicts,
        "draft_operations": list(prev_meta.get("draft_operations") or []),
    }
    return merged_nodes, edges, next_meta


def _compute_descendant_counts(nodes: list[dict[str, Any]]) -> dict[str, int]:
    children: dict[str, list[str]] = defaultdict(list)
    for n in nodes:
        if n.get("parent_id"):
            children[n["parent_id"]].append(n["id"])
    counts: dict[str, int] = {}

    def count_sub(nid: str, visiting: set[str]) -> int:
        if nid in counts:
            return counts[nid]
        if nid in visiting:
            return 0
        visiting.add(nid)
        total = 0
        for cid in children.get(nid, ()):
            total += 1 + count_sub(cid, visiting)
        visiting.discard(nid)
        counts[nid] = total
        return total

    for n in nodes:
        count_sub(n["id"], set())
    return counts


def _rollup_edges(
    visible_ids: set[str],
    nodes_by_id: dict[str, dict[str, Any]],
    all_edges: list[dict[str, Any]],
    ancestors: dict[str, list[str]],
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def map_to_visible(nid: str) -> str | None:
        for anc in ancestors.get(nid, ()):
            if anc in visible_ids:
                return anc
        return None

    for edge in all_edges:
        src = map_to_visible(edge["source"])
        dst = map_to_visible(edge["target"])
        if not src or not dst or src == dst:
            continue
        skind = edge.get("source_kind") or "static"
        ekind = edge.get("kind") or "import"
        key = (src, dst, skind, ekind)
        bucket = grouped.get(key)
        if bucket is None:
            bucket = make_edge(
                source=src,
                target=dst,
                kind=ekind,
                source_kind=skind,
                rule_status=edge.get("rule_status") or "unknown",
                label=edge.get("label") or "",
                weight=int(edge.get("weight") or 1),
                evidence=list(edge.get("evidence") or []),
                edge_id=edge["id"] if (src == edge["source"] and dst == edge["target"]) else None,
            )
            grouped[key] = bucket
        else:
            bucket["weight"] = int(bucket["weight"]) + int(edge.get("weight") or 1)
            if edge.get("rule_status") == "forbidden":
                bucket["rule_status"] = "forbidden"
            elif edge.get("rule_status") == "warn" and bucket["rule_status"] != "forbidden":
                bucket["rule_status"] = "warn"
            elif edge.get("rule_status") == "allowed" and bucket["rule_status"] == "unknown":
                bucket["rule_status"] = "allowed"
            if len(bucket["evidence"]) < 12:
                for ev in edge.get("evidence") or []:
                    if len(bucket["evidence"]) < 12:
                        bucket["evidence"].append(ev)

    declared_pairs = {(e["source"], e["target"]) for e in grouped.values() if e["source_kind"] == "declared"}
    for e in grouped.values():
        if e["source_kind"] == "static" and (e["source"], e["target"]) in declared_pairs and e["rule_status"] == "unknown":
            e["rule_status"] = "allowed"

    return sorted(grouped.values(), key=lambda e: (-int(e["weight"]), e["source"], e["target"], e["source_kind"]))


def _auto_layout_positions(
    visible_nodes: list[dict[str, Any]],
    visible_edges: list[dict[str, Any]],
    saved_positions: dict[str, dict[str, float]],
    pinned_set: set[str],
) -> dict[str, dict[str, float]]:
    positions: dict[str, dict[str, float]] = {}
    need_layout: list[dict[str, Any]] = []
    for node in visible_nodes:
        nid = node["id"]
        if nid in saved_positions and isinstance(saved_positions[nid], dict):
            positions[nid] = {
                "x": float(saved_positions[nid].get("x", 0)),
                "y": float(saved_positions[nid].get("y", 0)),
            }
        else:
            need_layout.append(node)

    if not need_layout:
        return positions

    hubs = [n for n in need_layout if n.get("is_shared_hub")]
    regular = [n for n in need_layout if not n.get("is_shared_hub")]

    in_deg: dict[str, int] = {n["id"]: 0 for n in regular}
    out_adj: dict[str, list[str]] = defaultdict(list)
    reg_ids = set(in_deg.keys())
    for e in visible_edges:
        if e["source"] in reg_ids and e["target"] in reg_ids:
            out_adj[e["source"]].append(e["target"])
            in_deg[e["target"]] += 1

    regular.sort(key=lambda n: (in_deg.get(n["id"], 0), -len(out_adj.get(n["id"], ())), n["title"].lower()))

    cols = 4 if len(regular) >= 8 else max(1, min(3, len(regular)))
    col_w = 276
    row_h = 152
    start_x = 48
    start_y = 48
    occupied = [(p["x"], p["y"]) for p in positions.values()]

    def next_free(x: float, y: float) -> tuple[float, float]:
        cx, cy = x, y
        guard = 0
        while any(abs(cx - ox) < 120 and abs(cy - oy) < 80 for ox, oy in occupied) and guard < 40:
            cy += row_h
            guard += 1
        occupied.append((cx, cy))
        return cx, cy

    for idx, node in enumerate(regular):
        r, c = divmod(idx, cols)
        x, y = next_free(start_x + c * col_w, start_y + r * row_h)
        positions[node["id"]] = {"x": x, "y": y}

    hub_row_y = start_y + ((len(regular) + cols - 1) // max(1, cols)) * row_h + (44 if regular else 0)
    for idx, node in enumerate(hubs):
        r, c = divmod(idx, max(1, cols))
        x, y = next_free(start_x + c * col_w, hub_row_y + r * row_h)
        positions[node["id"]] = {"x": x, "y": y}

    return positions


class ArchService:
    """Orchestrator backed by four-layer storage with 3-way merge, ownership & optimistic locking."""

    def _store(self, workdir: str) -> ArchIndexStore:
        abs_wd = os.path.abspath(workdir)
        if not os.path.isdir(abs_wd):
            raise ValueError(f"工作目录不存在：{abs_wd}")
        return ArchIndexStore(abs_wd)

    def _check_concurrency(
        self,
        store: ArchIndexStore,
        draft: dict[str, Any],
        *,
        workspace_id: str | None = None,
        workspace_epoch: int | None = None,
        base_revision: int | None = None,
    ) -> None:
        if workspace_id and workspace_id != store.workspace_id:
            raise ArchConflictError(
                f"工作区标识不匹配：请求 {workspace_id}，当前 {store.workspace_id}",
                workspace_id=store.workspace_id,
                workspace_epoch=draft["workspace_epoch"],
                revision=draft["revision"],
            )
        if workspace_epoch is not None and int(workspace_epoch) != int(draft["workspace_epoch"]):
            raise ArchConflictError(
                f"工作区基线已变更（请求 Epoch {workspace_epoch}，当前 Epoch {draft['workspace_epoch']}），请先刷新工程空间。",
                workspace_id=store.workspace_id,
                workspace_epoch=draft["workspace_epoch"],
                revision=draft["revision"],
            )
        if base_revision is not None and int(base_revision) != int(draft["revision"]):
            raise ArchConflictError(
                f"草稿版本冲突（请求版本 {base_revision}，当前版本 {draft['revision']}），请刷新后重试。",
                workspace_id=store.workspace_id,
                workspace_epoch=draft["workspace_epoch"],
                revision=draft["revision"],
            )

    def ensure_draft(self, workdir: str, *, force_scan: bool = False, check_baseline: bool = True) -> dict[str, Any]:
        """Return cached Layer 2 draft for the active Git baseline; isolate branches cleanly."""
        with _SERVICE_LOCK:
            store = self._store(workdir)
            bl = detect_git_baseline(store.workdir)
            baseline_id = bl["baseline_id"]
            live_head = bl["head_ref"]

            prev_active = store.get_active_baseline_id()
            switched_baseline = bool(prev_active and prev_active != baseline_id)
            if switched_baseline:
                # Preserve old baseline's draft & undo/redo untouched; bump workspace_epoch & activate new baseline
                store.activate_baseline(baseline_id, bump_epoch=True)

            draft = store.load_draft(baseline_id)
            if draft is None or force_scan:
                return self.rescan(workdir, force=force_scan)

            if check_baseline:
                # Same-branch commit or returning to a branch whose disk files/manifest changed:
                # keep this baseline's uncommitted edits and refresh code facts only.
                if live_head and draft.get("head_ref") and live_head != draft["head_ref"]:
                    return self.rescan(workdir, force=False)
                if switched_baseline:
                    live_disk = manifest_disk_digest(store.workdir)
                    if live_disk != (draft.get("base_manifest_digest") or ""):
                        return self.rescan(workdir, force=False)
            return draft

    def rescan(
        self,
        workdir: str,
        *,
        force: bool = False,
        focus_prefixes: list[str] | None = None,
        small_max: int | None = None,
        medium_max: int | None = None,
        medium_budget: int | None = None,
        large_focus_budget: int | None = None,
    ) -> dict[str, Any]:
        """Run scale-tiered offline scan + 3-way merge strictly scoped to the current Git baseline."""
        with _SERVICE_LOCK:
            store = self._store(workdir)
            bl = detect_git_baseline(store.workdir)
            baseline_id = bl["baseline_id"]
            new_head = bl["head_ref"]

            prev_active = store.get_active_baseline_id()
            switched_baseline = bool(prev_active and prev_active != baseline_id)
            if switched_baseline:
                store.activate_baseline(baseline_id, bump_epoch=True)

            # Load ONLY this baseline's previous draft (never another branch's uncommitted edits!)
            prev_draft = store.load_draft(baseline_id)
            cached_files = {} if force else store.load_file_index()

            scan_kwargs: dict[str, Any] = {"force": force, "focus_prefixes": focus_prefixes}
            if small_max is not None:
                scan_kwargs["small_max"] = small_max
            if medium_max is not None:
                scan_kwargs["medium_max"] = medium_max
            if medium_budget is not None:
                scan_kwargs["medium_budget"] = medium_budget
            if large_focus_budget is not None:
                scan_kwargs["large_focus_budget"] = large_focus_budget

            scan_res = scan_workspace(store.workdir, cached_files, **scan_kwargs)
            store.save_file_index(scan_res["files"])

            scan_nodes, scan_edges = build_auto_graph(scan_res)
            layer1, has_layer1 = read_layer1(store.workdir)
            cur_disk_digest = manifest_disk_digest(store.workdir)

            # Only bump workspace_epoch on genuine baseline switch or bulk external replacement;
            # normal same-branch commits preserve editing context without invalidating baseline.
            bump_epoch = bool(scan_res.get("bulk_replaced"))

            merged_nodes, merged_edges, merged_meta = _three_way_merge(
                layer1=layer1,
                scan_nodes=scan_nodes,
                scan_edges=scan_edges,
                prev_draft=prev_draft,
                current_digest=cur_disk_digest,
                branch_changed=False,
            )

            summary = dict(scan_res.get("summary") or {})
            summary["has_layer1"] = has_layer1
            summary["node_count"] = len(merged_nodes)
            summary["edge_count"] = len(merged_edges)
            summary["shared_hub_count"] = sum(1 for n in merged_nodes if n.get("is_shared_hub"))
            summary["pending_edge_count"] = len(merged_meta.get("pending_edges") or [])
            summary["conflict_count"] = len(merged_meta.get("conflicts") or [])
            summary["rules_count"] = len(layer1.get("rules") or [])
            summary["federated_refs_count"] = len(layer1.get("federated_refs") or [])

            return store.save_draft(
                baseline_id=baseline_id,
                nodes=merged_nodes,
                edges=merged_edges,
                draft_meta=merged_meta,
                base_manifest_digest=cur_disk_digest,
                summary=summary,
                scale_tier=scan_res.get("scale_tier") or "small",
                head_ref=new_head or scan_res.get("head_ref", ""),
                scanned_ms=scan_res.get("scanned_ms"),
                bump_epoch=bump_epoch,
            )

    def get_graph(
        self,
        workdir: str,
        *,
        user_id: str = "owner",
        parent_id: str | None = None,
        roles: list[str] | None = None,
        mode: str = "arch",
        query: str = "",
        ensure_scanned: bool = True,
    ) -> dict[str, Any]:
        store = self._store(workdir)
        draft = self.ensure_draft(workdir) if ensure_scanned else (store.load_draft() or self.ensure_draft(workdir))

        # On-demand bounded analysis when drilling into a medium/large container with deferred files
        if parent_id and draft.get("scale_tier") in ("medium", "large") and (draft.get("summary") or {}).get("deferred_files", 0) > 0:
            nodes_map = {n["id"]: n for n in draft["nodes"]}
            target = nodes_map.get(parent_id)
            if target and target.get("paths"):
                cached = store.load_file_index()
                prefixes = [p for p in target["paths"] if p]
                has_deferred = any(
                    not info.get("analyzed", True)
                    and any(rel == pref or rel.startswith(pref.rstrip("/") + "/") for pref in prefixes)
                    for rel, info in cached.items()
                )
                if has_deferred:
                    draft = self.rescan(workdir, force=False, focus_prefixes=prefixes)

        view = load_view(user_id, store.workspace_id)
        all_nodes: list[dict[str, Any]] = draft["nodes"]
        all_edges: list[dict[str, Any]] = draft["edges"]
        draft_meta: dict[str, Any] = draft.get("draft_meta") or default_draft_meta()
        nodes_by_id = {n["id"]: n for n in all_nodes}
        ancestors = _compute_ancestors(nodes_by_id)
        desc_counts = _compute_descendant_counts(all_nodes)
        direct_children: dict[str | None, list[dict[str, Any]]] = defaultdict(list)
        for n in all_nodes:
            direct_children[n.get("parent_id")].append(n)

        target_parent = parent_id if (parent_id and parent_id in nodes_by_id) else None
        active_roles = set(roles if roles is not None else (view.get("visible_roles") or DEFAULT_VISIBLE_ROLES))
        active_roles = {r for r in active_roles if r in FILE_ROLES} or set(DEFAULT_VISIBLE_ROLES)

        q = str(query or "").strip().lower()
        candidates = direct_children.get(target_parent, [])
        visible_nodes: list[dict[str, Any]] = []
        for n in candidates:
            if target_parent is None and n.get("origin") == "scan" and n.get("role") not in active_roles:
                continue
            if q:
                hay = f"{n['title']} {n.get('summary','')} {' '.join(n.get('paths') or [])}".lower()
                if q not in hay:
                    continue
            item = dict(n)
            item["child_count"] = len(direct_children.get(n["id"], ()))
            item["descendant_count"] = desc_counts.get(n["id"], 0)
            item["can_drill"] = item["child_count"] > 0 or item["kind"] in ("domain", "module", "group")
            visible_nodes.append(item)

        visible_ids = {n["id"] for n in visible_nodes}
        visible_edges = _rollup_edges(visible_ids, nodes_by_id, all_edges, ancestors)

        in_counts: dict[str, int] = defaultdict(int)
        out_counts: dict[str, int] = defaultdict(int)
        for e in visible_edges:
            out_counts[e["source"]] += 1
            in_counts[e["target"]] += 1
        for n in visible_nodes:
            n["visible_in_degree"] = in_counts.get(n["id"], 0)
            n["visible_out_degree"] = out_counts.get(n["id"], 0)

        pinned_set = set(view.get("pinned") or [])
        positions = _auto_layout_positions(visible_nodes, visible_edges, view.get("positions") or {}, pinned_set)
        for n in visible_nodes:
            n["position"] = positions.get(n["id"], {"x": 48, "y": 48})
            n["pinned"] = n["id"] in pinned_set

        breadcrumbs: list[dict[str, str]] = []
        if target_parent:
            for anc_id in reversed(ancestors.get(target_parent, [])):
                anc = nodes_by_id.get(anc_id)
                if anc:
                    breadcrumbs.append({"id": anc["id"], "title": anc["title"], "kind": anc["kind"]})

        shared_hubs = [
            {
                "id": n["id"],
                "title": n["title"],
                "in_degree": n.get("visible_in_degree", 0),
                "expanded": n["id"] in set(view.get("expanded_hubs") or []),
            }
            for n in visible_nodes
            if n.get("is_shared_hub")
        ]

        return {
            "workspace_id": store.workspace_id,
            "baseline_id": draft.get("baseline_id", "default"),
            "workdir": store.workdir,
            "revision": draft["revision"],
            "workspace_epoch": draft["workspace_epoch"],
            "head_ref": draft["head_ref"],
            "scale_tier": draft["scale_tier"],
            "scanned_ms": draft["scanned_ms"],
            "undo_depth": draft.get("undo_depth", 0),
            "redo_depth": draft.get("redo_depth", 0),
            "mode": mode if mode in ("arch", "build", "run") else "arch",
            "parent_id": target_parent,
            "breadcrumbs": breadcrumbs,
            "visible_roles": sorted(active_roles),
            "nodes": visible_nodes,
            "edges": visible_edges,
            "pending_edges": list(draft_meta.get("pending_edges") or []),
            "conflicts": list(draft_meta.get("conflicts") or []),
            "shared_hubs": shared_hubs,
            "summary": draft.get("summary") or {},
            "view": {
                "viewport": view.get("viewport") or {"x": 0, "y": 0, "scale": 1.0},
                "expanded_hubs": view.get("expanded_hubs") or [],
                "pinned_count": len(pinned_set),
            },
        }

    def get_node_detail(self, workdir: str, node_id: str) -> dict[str, Any]:
        draft = self.ensure_draft(workdir)
        nodes_by_id = {n["id"]: n for n in draft["nodes"]}
        nid = validate_node_id(node_id)
        node = nodes_by_id.get(nid)
        if node is None:
            raise KeyError(f"节点不存在：{nid}")
        children = [
            {
                "id": n["id"],
                "title": n["title"],
                "kind": n["kind"],
                "structure_state": n["structure_state"],
                "impl_state": n["impl_state"],
                "is_shared_hub": n.get("is_shared_hub", False),
            }
            for n in draft["nodes"]
            if n.get("parent_id") == nid
        ]
        direct_declared_edges = [
            e for e in draft["edges"]
            if e.get("source_kind") == "declared" and (e["source"] == nid or e["target"] == nid)
        ]
        reverse = self.reverse_perspective(workdir, nid)
        return {
            "workspace_id": draft["workspace_id"],
            "workspace_epoch": draft["workspace_epoch"],
            "revision": draft["revision"],
            "node": node,
            "children": children,
            "direct_declared_edges": direct_declared_edges,
            "pending_edges": list((draft.get("draft_meta") or {}).get("pending_edges") or []),
            "reverse": reverse,
        }

    def reverse_perspective(self, workdir: str, node_id: str) -> dict[str, Any]:
        draft = self.ensure_draft(workdir)
        nodes_by_id = {n["id"]: n for n in draft["nodes"]}
        nid = validate_node_id(node_id)
        focus = nodes_by_id.get(nid)
        if focus is None:
            raise KeyError(f"节点不存在：{nid}")

        ancestors = _compute_ancestors(nodes_by_id)
        subtree_ids = {n["id"] for n in draft["nodes"] if nid in ancestors.get(n["id"], ())}

        incoming_map: dict[str, dict[str, Any]] = {}
        outgoing_map: dict[str, dict[str, Any]] = {}
        impacted_domains: set[str] = set()

        def top_domain_of(target_id: str) -> str:
            chain = ancestors.get(target_id, [])
            return nodes_by_id[chain[-1]]["title"] if chain and chain[-1] in nodes_by_id else ""

        for edge in draft["edges"]:
            src = edge["source"]
            dst = edge["target"]
            src_in = src in subtree_ids
            dst_in = dst in subtree_ids
            if src_in == dst_in:
                continue
            if dst_in and not src_in:
                peer = nodes_by_id.get(src)
                if not peer:
                    continue
                dom = top_domain_of(src)
                if dom:
                    impacted_domains.add(dom)
                rec = incoming_map.setdefault(src, {
                    "node_id": peer["id"],
                    "title": peer["title"],
                    "kind": peer["kind"],
                    "domain": dom,
                    "paths": peer.get("paths") or [],
                    "sources": set(),
                    "kinds": set(),
                    "rule_statuses": set(),
                    "weight": 0,
                })
                rec["sources"].add(edge.get("source_kind") or "static")
                rec["kinds"].add(edge.get("kind") or "import")
                rec["rule_statuses"].add(edge.get("rule_status") or "unknown")
                rec["weight"] += int(edge.get("weight") or 1)
            elif src_in and not dst_in:
                peer = nodes_by_id.get(dst)
                if not peer:
                    continue
                dom = top_domain_of(dst)
                if dom:
                    impacted_domains.add(dom)
                rec = outgoing_map.setdefault(dst, {
                    "node_id": peer["id"],
                    "title": peer["title"],
                    "kind": peer["kind"],
                    "domain": dom,
                    "paths": peer.get("paths") or [],
                    "sources": set(),
                    "kinds": set(),
                    "rule_statuses": set(),
                    "weight": 0,
                })
                rec["sources"].add(edge.get("source_kind") or "static")
                rec["kinds"].add(edge.get("kind") or "import")
                rec["rule_statuses"].add(edge.get("rule_status") or "unknown")
                rec["weight"] += int(edge.get("weight") or 1)

        def finalize(items: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
            rows = []
            for rec in items.values():
                rows.append({
                    "node_id": rec["node_id"],
                    "title": rec["title"],
                    "kind": rec["kind"],
                    "domain": rec["domain"],
                    "paths": rec["paths"],
                    "sources": sorted(rec["sources"]),
                    "kinds": sorted(rec["kinds"]),
                    "rule_statuses": sorted(rec["rule_statuses"]),
                    "weight": rec["weight"],
                })
            rows.sort(key=lambda r: (-r["weight"], r["domain"], r["title"].lower()))
            return rows

        incoming = finalize(incoming_map)
        outgoing = finalize(outgoing_map)
        return {
            "focus": {
                "id": focus["id"],
                "title": focus["title"],
                "kind": focus["kind"],
                "is_shared_hub": bool(focus.get("is_shared_hub", False)),
                "paths": focus.get("paths") or [],
                "subtree_size": len(subtree_ids),
            },
            "incoming": incoming,
            "outgoing": outgoing,
            "incoming_count": len(incoming),
            "outgoing_count": len(outgoing),
            "impacted_domains": sorted(impacted_domains),
        }

    def edit_draft(
        self,
        workdir: str,
        action: str,
        payload: dict[str, Any],
        *,
        actor_id: str = "owner",
        workspace_id: str | None = None,
        workspace_epoch: int | None = None,
        base_revision: int | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Apply one structural architecture edit with baseline isolation, concurrency checks,
        strict scoped idempotency, unified ownership sync, proxy ports, and 3-way merge tracking."""
        with _SERVICE_LOCK:
            store = self._store(workdir)
            act = str(action or "").strip().lower()
            req_id = str(request_id or payload.get("request_id") or "").strip()
            p_digest = _payload_digest(act, payload)

            draft = self.ensure_draft(workdir)
            baseline_id = draft.get("baseline_id") or "default"

            if req_id:
                idem_status, idem_data = store.check_idempotent(
                    actor_id=actor_id,
                    request_id=req_id,
                    action=act,
                    payload_digest=p_digest,
                )
                if idem_status == "replay" and idem_data is not None:
                    return dict(idem_data, idempotent_replay=True)
                if idem_status == "conflict":
                    raise ArchConflictError(
                        f"请求 ID「{req_id}」已用于其他操作或参数，禁止复用；请使用新的 request_id。",
                        workspace_id=store.workspace_id,
                        workspace_epoch=draft["workspace_epoch"],
                        revision=draft["revision"],
                        code="IDEMPOTENCY_CONFLICT",
                    )

            ws_id = workspace_id if workspace_id is not None else (str(payload.get("workspace_id") or "").strip() or None)
            ws_epoch = workspace_epoch if workspace_epoch is not None else payload.get("workspace_epoch")
            b_rev = base_revision if base_revision is not None else payload.get("base_revision")
            self._check_concurrency(store, draft, workspace_id=ws_id, workspace_epoch=ws_epoch, base_revision=b_rev)

            nodes: list[dict[str, Any]] = [copy.deepcopy(n) for n in draft["nodes"]]
            edges: list[dict[str, Any]] = [copy.deepcopy(e) for e in draft["edges"]]
            meta: dict[str, Any] = copy.deepcopy(draft.get("draft_meta") or default_draft_meta())
            nodes_by_id = {n["id"]: n for n in nodes}

            def record_op(op_name: str, target_id: str = "") -> None:
                ops = list(meta.get("draft_operations") or [])
                ops.append({"op": op_name, "target": target_id, "ts_ms": now_ms()})
                meta["draft_operations"] = ops[-100:]

            def record_edit(nid: str, fields: dict[str, Any]) -> None:
                edited = dict(meta.get("edited_nodes") or {})
                cur = dict(edited.get(nid) or {})
                cur.update(copy.deepcopy(fields))
                edited[nid] = cur
                meta["edited_nodes"] = edited

            def assign_files_owner(moved_node_ids: set[str], owner_id: str | None) -> None:
                own = dict(meta.get("file_ownership") or {})
                for fnode in _collect_subtree_file_nodes(nodes, moved_node_ids):
                    rel = fnode["paths"][0]
                    if owner_id:
                        own[rel] = owner_id
                    else:
                        own.pop(rel, None)
                meta["file_ownership"] = own

            def finish(resp: dict[str, Any]) -> dict[str, Any]:
                if req_id:
                    store.record_idempotent(
                        actor_id=actor_id,
                        request_id=req_id,
                        action=act,
                        payload_digest=p_digest,
                        response=resp,
                    )
                return resp

            if act == "undo":
                restored = store.pop_undo(baseline_id)
                if restored is None:
                    raise ValueError("没有可撤销的架构编辑步骤")
                return finish({
                    "ok": True,
                    "action": "undo",
                    "workspace_id": store.workspace_id,
                    "baseline_id": baseline_id,
                    "workspace_epoch": restored["workspace_epoch"],
                    "revision": restored["revision"],
                    "undo_depth": restored["undo_depth"],
                    "redo_depth": restored["redo_depth"],
                    "restored_label": restored.get("restored_label", ""),
                })

            if act == "redo":
                restored = store.pop_redo(baseline_id)
                if restored is None:
                    raise ValueError("没有可重做的架构编辑步骤")
                return finish({
                    "ok": True,
                    "action": "redo",
                    "workspace_id": store.workspace_id,
                    "baseline_id": baseline_id,
                    "workspace_epoch": restored["workspace_epoch"],
                    "revision": restored["revision"],
                    "undo_depth": restored["undo_depth"],
                    "redo_depth": restored["redo_depth"],
                    "restored_label": restored.get("restored_label", ""),
                })

            if act == "create_node":
                title = str(payload.get("title") or "").strip()
                if not title:
                    raise ValueError("请填写节点名称")
                kind = coerce_enum(payload.get("kind"), NODE_KINDS, "module")
                parent_id = payload.get("parent_id")
                if parent_id:
                    parent_id = validate_node_id(str(parent_id))
                    if parent_id not in nodes_by_id:
                        raise ValueError("父节点不存在")
                else:
                    parent_id = None
                nid = validate_node_id(str(payload["id"])) if payload.get("id") else new_node_id(kind)
                if nid in nodes_by_id:
                    raise ValueError(f"节点 ID 已存在：{nid}")
                node = make_node(
                    node_id=nid,
                    title=title,
                    kind=kind,
                    parent_id=parent_id,
                    role=coerce_enum(payload.get("role"), FILE_ROLES, "source"),
                    summary=str(payload.get("summary") or ""),
                    paths=[str(p) for p in (payload.get("paths") or []) if isinstance(p, str)],
                    ports=[p for p in (payload.get("ports") or []) if isinstance(p, dict)],
                    structure_state=coerce_enum(payload.get("structure_state"), STRUCTURE_STATES, "planned"),
                    impl_state=coerce_enum(payload.get("impl_state"), IMPL_STATES, "missing"),
                    runtime_state=coerce_enum(payload.get("runtime_state"), RUNTIME_STATES, "unknown"),
                    execution_mode=coerce_enum(payload.get("execution_mode"), EXECUTION_MODES, "legacy"),
                    is_shared_hub=bool(payload.get("is_shared_hub", False)),
                    origin="user",
                    tags=[str(t) for t in (payload.get("tags") or []) if isinstance(t, str)],
                )
                nodes.append(node)
                meta["created_nodes"] = list(dict.fromkeys([*(meta.get("created_nodes") or []), nid]))
                meta["deleted_node_ids"] = [d for d in (meta.get("deleted_node_ids") or []) if d != nid]
                record_op("create_node", nid)
                nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"新建节点 {title}",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "node": node,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act in ("update_node", "move"):
                nid = validate_node_id(str(payload.get("id") or ""))
                if nid not in nodes_by_id:
                    raise ValueError("节点不存在")
                node = nodes_by_id[nid]
                changed: dict[str, Any] = {}
                if act == "update_node":
                    if "title" in payload and str(payload["title"]).strip():
                        node["title"] = str(payload["title"]).strip()[:120]
                        changed["title"] = node["title"]
                    if "summary" in payload:
                        node["summary"] = str(payload["summary"] or "").strip()[:500]
                        changed["summary"] = node["summary"]
                    if "kind" in payload:
                        node["kind"] = coerce_enum(payload["kind"], NODE_KINDS, node["kind"])
                        changed["kind"] = node["kind"]
                    if "structure_state" in payload:
                        node["structure_state"] = coerce_enum(payload["structure_state"], STRUCTURE_STATES, node["structure_state"])
                        changed["structure_state"] = node["structure_state"]
                    if "impl_state" in payload:
                        node["impl_state"] = coerce_enum(payload["impl_state"], IMPL_STATES, node["impl_state"])
                        changed["impl_state"] = node["impl_state"]
                    if "runtime_state" in payload:
                        node["runtime_state"] = coerce_enum(payload["runtime_state"], RUNTIME_STATES, node["runtime_state"])
                        changed["runtime_state"] = node["runtime_state"]
                    if "execution_mode" in payload:
                        node["execution_mode"] = coerce_enum(payload["execution_mode"], EXECUTION_MODES, node["execution_mode"])
                        changed["execution_mode"] = node["execution_mode"]
                    if "is_shared_hub" in payload:
                        node["is_shared_hub"] = bool(payload["is_shared_hub"])
                        changed["is_shared_hub"] = node["is_shared_hub"]
                    if "paths" in payload and isinstance(payload["paths"], list):
                        clean = []
                        for p in payload["paths"]:
                            try:
                                norm = normalize_rel_path(str(p))
                                if norm not in clean:
                                    clean.append(norm)
                            except ValueError:
                                continue
                        node["paths"] = clean
                        changed["paths"] = clean
                    if "ports" in payload and isinstance(payload["ports"], list):
                        clean_ports = [sp for p in payload["ports"] if (sp := sanitize_port(p))]
                        node["ports"] = clean_ports
                        changed["ports"] = clean_ports
                if "parent_id" in payload or act == "move":
                    new_parent = payload.get("parent_id")
                    if new_parent is None or new_parent == "":
                        node["parent_id"] = None
                        changed["parent_id"] = None
                        if node.get("kind") == "file" and node.get("paths"):
                            meta["file_ownership"].pop(node["paths"][0], None)
                    else:
                        pid = validate_node_id(str(new_parent))
                        if pid == nid or pid not in nodes_by_id:
                            raise ValueError("无效的父节点")
                        anc = _compute_ancestors(nodes_by_id)
                        if nid in anc.get(pid, []):
                            raise ValueError("不能将节点移动到自己的子节点下")
                        node["parent_id"] = pid
                        changed["parent_id"] = pid
                        if node.get("kind") == "file" and node.get("paths"):
                            meta["file_ownership"][node["paths"][0]] = pid
                if node.get("origin") == "scan":
                    node["origin"] = "merged"
                if changed:
                    record_edit(nid, changed)
                record_op(act, nid)
                nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"{'移动' if act == 'move' else '编辑'}节点 {node['title']}",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "node": node,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act == "delete_node":
                nid = validate_node_id(str(payload.get("id") or ""))
                target = nodes_by_id.get(nid)
                if target is None:
                    raise ValueError("节点不存在")
                parent_of_target = target.get("parent_id")
                children = [n for n in nodes if n.get("parent_id") == nid]
                for ch in children:
                    ch["parent_id"] = parent_of_target
                    record_edit(ch["id"], {"parent_id": parent_of_target})
                    if ch.get("kind") == "file" and ch.get("paths"):
                        if parent_of_target:
                            meta["file_ownership"][ch["paths"][0]] = parent_of_target
                        else:
                            meta["file_ownership"].pop(ch["paths"][0], None)

                # Handle declared edges attached to deleted node cleanly (preserve pending if children exist)
                remaining_edges, preserved_pending, rewired = self._detach_container_edges(
                    target, children, edges, nodes_by_id
                )
                edges = remaining_edges
                if preserved_pending:
                    meta["pending_edges"] = [*(meta.get("pending_edges") or []), *preserved_pending]

                nodes = [n for n in nodes if n["id"] != nid]
                meta["deleted_node_ids"] = list(dict.fromkeys([*(meta.get("deleted_node_ids") or []), nid]))
                meta["created_nodes"] = [c for c in (meta.get("created_nodes") or []) if c != nid]
                meta["edited_nodes"].pop(nid, None)
                meta["file_ownership"] = {k: v for k, v in (meta.get("file_ownership") or {}).items() if v != nid}
                record_op("delete_node", nid)
                nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"移除节点 {target['title']}",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "deleted_id": nid,
                    "rewired_edges": rewired,
                    "pending_edges": preserved_pending,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act == "connect":
                src = validate_node_id(str(payload.get("source") or ""))
                dst = validate_node_id(str(payload.get("target") or ""))
                if src == dst:
                    raise ValueError("不能将节点连接到自身")
                if src not in nodes_by_id or dst not in nodes_by_id:
                    raise ValueError("连线端点节点不存在")
                edge = make_edge(
                    source=src,
                    target=dst,
                    kind=payload.get("kind") or "planned",
                    source_kind="declared",
                    rule_status=coerce_enum(payload.get("rule_status"), RULE_STATUSES, "allowed"),
                    label=str(payload.get("label") or ""),
                    source_port=str(payload.get("source_port") or "") or None,
                    target_port=str(payload.get("target_port") or "") or None,
                )
                edges = [e for e in edges if e["id"] != edge["id"]]
                edges.append(edge)
                meta["deleted_edge_ids"] = [d for d in (meta.get("deleted_edge_ids") or []) if d != edge["id"]]
                record_op("connect", edge["id"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"连接 {nodes_by_id[src]['title']} -> {nodes_by_id[dst]['title']}",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "edge": edge,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act == "disconnect":
                eid = validate_node_id(str(payload.get("edge_id") or ""))
                before = len(edges)
                edges = [e for e in edges if not (e["id"] == eid and e.get("source_kind") == "declared")]
                removed_pending = False
                if len(edges) == before:
                    pe_before = len(meta.get("pending_edges") or [])
                    meta["pending_edges"] = [p for p in (meta.get("pending_edges") or []) if p["id"] != eid]
                    removed_pending = len(meta["pending_edges"]) < pe_before
                    if not removed_pending:
                        raise ValueError("仅可删除架构声明连线（静态发现边请通过代码变更或规则标注处理）")
                meta["deleted_edge_ids"] = list(dict.fromkeys([*(meta.get("deleted_edge_ids") or []), eid]))
                record_op("disconnect", eid)
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label="删除声明连线",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "deleted_edge_id": eid,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act == "reconnect_edge":
                eid = validate_node_id(str(payload.get("edge_id") or ""))
                pending_list = list(meta.get("pending_edges") or [])
                pe = next((p for p in pending_list if p["id"] == eid), None)
                if pe is None:
                    raise ValueError("找不到待重连的声明边")
                new_src = validate_node_id(str(payload.get("source") or pe["source"]))
                new_dst = validate_node_id(str(payload.get("target") or pe["target"]))
                if new_src == new_dst or new_src not in nodes_by_id or new_dst not in nodes_by_id:
                    raise ValueError("重连端点节点不存在或相同")
                restored_edge = make_edge(
                    source=new_src,
                    target=new_dst,
                    kind=pe.get("kind") or "planned",
                    source_kind="declared",
                    rule_status=pe.get("rule_status") or "allowed",
                    label=pe.get("label") or "",
                )
                edges = [e for e in edges if e["id"] != restored_edge["id"]]
                edges.append(restored_edge)
                meta["pending_edges"] = [p for p in pending_list if p["id"] != eid]
                record_op("reconnect_edge", restored_edge["id"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label="重连声明边",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "edge": restored_edge,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act == "group":
                raw_ids = payload.get("node_ids") or []
                if not isinstance(raw_ids, list) or len(raw_ids) < 2:
                    raise ValueError("组合至少需要选择 2 个节点")
                member_ids = [validate_node_id(str(x)) for x in raw_ids]
                members = [nodes_by_id[mid] for mid in member_ids if mid in nodes_by_id]
                if len(members) < 2:
                    raise ValueError("选中的有效节点不足 2 个")
                member_set = {m["id"] for m in members}
                title = str(payload.get("title") or "新模块组").strip()[:120] or "新模块组"
                common_parent = members[0].get("parent_id")
                if any(m.get("parent_id") != common_parent for m in members):
                    common_parent = payload.get("parent_id") if payload.get("parent_id") in nodes_by_id else None
                group_id = new_node_id("grp")

                # Generate proxy ports on the new parent container for declared edges crossing the boundary,
                # while keeping the real internal/external endpoints intact!
                proxy_ports: list[dict[str, Any]] = []
                for e in edges:
                    if e.get("source_kind") != "declared":
                        continue
                    src_in = e["source"] in member_set
                    dst_in = e["target"] in member_set
                    if src_in and not dst_in:
                        proxy_ports.append({
                            "id": new_port_id("out"),
                            "name": f"{nodes_by_id[e['source']]['title']}→{nodes_by_id.get(e['target'], {}).get('title', e['target'])}"[:80],
                            "direction": "out",
                            "kind": e.get("kind") or "planned",
                            "proxy_of": {"node_id": e["source"], "edge_id": e["id"]},
                        })
                    elif dst_in and not src_in:
                        proxy_ports.append({
                            "id": new_port_id("in"),
                            "name": f"{nodes_by_id.get(e['source'], {}).get('title', e['source'])}→{nodes_by_id[e['target']]['title']}"[:80],
                            "direction": "in",
                            "kind": e.get("kind") or "planned",
                            "proxy_of": {"node_id": e["target"], "edge_id": e["id"]},
                        })

                group_node = make_node(
                    node_id=group_id,
                    title=title,
                    kind=coerce_enum(payload.get("kind"), ("domain", "module", "group"), "group"),
                    parent_id=common_parent,
                    role=members[0].get("role") or "source",
                    summary=str(payload.get("summary") or f"包含 {len(members)} 个子节点"),
                    ports=proxy_ports,
                    structure_state="declared",
                    impl_state="implemented" if any(m.get("impl_state") == "implemented" for m in members) else "missing",
                    origin="user",
                )
                nodes.append(group_node)
                # INVARIANT: every grouped child keeps its exact original node_id
                for m in members:
                    m["parent_id"] = group_id
                    if m.get("origin") == "scan":
                        m["origin"] = "merged"
                    record_edit(m["id"], {"parent_id": group_id})
                    if m.get("kind") == "file" and m.get("paths"):
                        meta["file_ownership"][m["paths"][0]] = group_id

                meta["created_nodes"] = list(dict.fromkeys([*(meta.get("created_nodes") or []), group_id]))
                record_op("group", group_id)
                nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"组合 {len(members)} 个节点为 {title}",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "group": group_node,
                    "proxy_ports": group_node["ports"],
                    "preserved_child_ids": [m["id"] for m in members],
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act in ("ungroup", "split"):
                cid = validate_node_id(str(payload.get("id") or ""))
                container = nodes_by_id.get(cid)
                if container is None:
                    raise ValueError("要拆分的容器节点不存在")
                children = [n for n in nodes if n.get("parent_id") == cid]
                if not children:
                    raise ValueError("该节点下没有子节点可拆分")

                if act == "ungroup" or not payload.get("move_ids"):
                    parent_target = container.get("parent_id")
                    for ch in children:
                        ch["parent_id"] = parent_target
                        if ch.get("origin") == "scan":
                            ch["origin"] = "merged"
                        record_edit(ch["id"], {"parent_id": parent_target})
                        if ch.get("kind") == "file" and ch.get("paths"):
                            if parent_target:
                                meta["file_ownership"][ch["paths"][0]] = parent_target
                            else:
                                meta["file_ownership"].pop(ch["paths"][0], None)

                    # Preserve declared edges connected to the ungrouped container (auto-rewire or pending_edges)
                    remaining_edges, preserved_pending, rewired = self._detach_container_edges(
                        container, children, edges, nodes_by_id
                    )
                    edges = remaining_edges
                    if preserved_pending:
                        existing_pe = {p["id"] for p in (meta.get("pending_edges") or [])}
                        for pe in preserved_pending:
                            if pe["id"] not in existing_pe:
                                meta["pending_edges"].append(pe)

                    nodes = [n for n in nodes if n["id"] != cid]
                    meta["deleted_node_ids"] = list(dict.fromkeys([*(meta.get("deleted_node_ids") or []), cid]))
                    meta["created_nodes"] = [c for c in (meta.get("created_nodes") or []) if c != cid]
                    meta["edited_nodes"].pop(cid, None)
                    meta["file_ownership"] = {k: v for k, v in (meta.get("file_ownership") or {}).items() if v != cid}
                    record_op("ungroup", cid)
                    nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                    saved = store.save_draft(
                        baseline_id=baseline_id,
                        nodes=nodes,
                        edges=edges,
                        draft_meta=meta,
                        summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                        scale_tier=draft["scale_tier"],
                        head_ref=draft["head_ref"],
                        push_undo_label=f"拆散容器 {container['title']}",
                    )
                    return finish({
                        "ok": True,
                        "action": act,
                        "removed_container_id": cid,
                        "preserved_child_ids": [ch["id"] for ch in children],
                        "rewired_edges": rewired,
                        "pending_edges": preserved_pending,
                        "workspace_id": store.workspace_id,
                        "workspace_epoch": saved["workspace_epoch"],
                        "revision": saved["revision"],
                        "undo_depth": saved["undo_depth"],
                        "redo_depth": saved["redo_depth"],
                    })

                # Subset split into a new sibling container (preserving child node_ids AND transferring ownership)
                move_set = {validate_node_id(str(x)) for x in (payload.get("move_ids") or [])}
                moved = [ch for ch in children if ch["id"] in move_set]
                if not moved or len(moved) == len(children):
                    raise ValueError("拆分需要选择部分子节点（不能全选或为空）")
                new_title = str(payload.get("new_title") or f"{container['title']} · 分支").strip()[:120]
                new_id = new_node_id("mod")
                sibling = make_node(
                    node_id=new_id,
                    title=new_title,
                    kind=container.get("kind") or "module",
                    parent_id=container.get("parent_id"),
                    role=container.get("role") or "source",
                    summary=f"从 {container['title']} 拆出（{len(moved)} 个子节点）",
                    structure_state="declared",
                    impl_state=container.get("impl_state") or "implemented",
                    origin="user",
                )
                nodes.append(sibling)
                moved_ids = {ch["id"] for ch in moved}
                for ch in moved:
                    ch["parent_id"] = new_id
                    if ch.get("origin") == "scan":
                        ch["origin"] = "merged"
                    record_edit(ch["id"], {"parent_id": new_id})
                # Update explicit file ownership for all moved files (and remaining files in original container)
                assign_files_owner(moved_ids, new_id)
                stayed_ids = {ch["id"] for ch in children if ch["id"] not in moved_ids}
                assign_files_owner(stayed_ids, cid)

                meta["created_nodes"] = list(dict.fromkeys([*(meta.get("created_nodes") or []), new_id]))
                record_op("split", new_id)
                nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                # Record updated paths on both original container and new sibling so rescan stays synced
                record_edit(cid, {"paths": list(container.get("paths") or [])})
                record_edit(new_id, {"paths": list(sibling.get("paths") or [])})
                if container.get("origin") == "scan":
                    container["origin"] = "merged"

                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"拆分 {container['title']} -> {new_title}",
                )
                return finish({
                    "ok": True,
                    "action": "split",
                    "new_container": sibling,
                    "original_container": container,
                    "preserved_child_ids": [ch["id"] for ch in moved],
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            if act == "replace":
                nid = validate_node_id(str(payload.get("id") or ""))
                if nid not in nodes_by_id:
                    raise ValueError("目标槽位节点不存在")
                node = nodes_by_id[nid]
                new_paths = []
                for p in payload.get("paths") or []:
                    norm = normalize_rel_path(str(p))
                    if norm not in new_paths:
                        new_paths.append(norm)
                node["paths"] = new_paths
                replace_changed: dict[str, Any] = {"paths": new_paths}
                if payload.get("title"):
                    node["title"] = str(payload["title"]).strip()[:120]
                    replace_changed["title"] = node["title"]
                if payload.get("execution_mode"):
                    node["execution_mode"] = coerce_enum(payload["execution_mode"], EXECUTION_MODES, node["execution_mode"])
                    replace_changed["execution_mode"] = node["execution_mode"]
                if payload.get("impl_state"):
                    node["impl_state"] = coerce_enum(payload["impl_state"], IMPL_STATES, node["impl_state"])
                    replace_changed["impl_state"] = node["impl_state"]
                elif new_paths:
                    node["impl_state"] = "implemented"
                    replace_changed["impl_state"] = "implemented"
                for p in new_paths:
                    meta["file_ownership"][p] = nid
                node["origin"] = "merged"
                record_edit(nid, replace_changed)
                record_op("replace", nid)
                nodes, meta["file_ownership"] = _sync_container_ownership(nodes, meta["file_ownership"])
                saved = store.save_draft(
                    baseline_id=baseline_id,
                    nodes=nodes,
                    edges=edges,
                    draft_meta=meta,
                    summary=self._refresh_summary(draft.get("summary") or {}, nodes, edges, meta),
                    scale_tier=draft["scale_tier"],
                    head_ref=draft["head_ref"],
                    push_undo_label=f"替换槽位实现 {node['title']}",
                )
                return finish({
                    "ok": True,
                    "action": act,
                    "node": node,
                    "workspace_id": store.workspace_id,
                    "workspace_epoch": saved["workspace_epoch"],
                    "revision": saved["revision"],
                    "undo_depth": saved["undo_depth"],
                    "redo_depth": saved["redo_depth"],
                })

            raise ValueError(f"不支持的架构编辑操作：{action}")

    @staticmethod
    def _detach_container_edges(
        container: dict[str, Any],
        children: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        nodes_by_id: dict[str, dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Never silently drop declared edges attached to an ungrouped/deleted container.

        - If an explicit proxy port maps the edge/port to a child node (or there is only 1 child),
          automatically rewire the declared edge to that child node.
        - Otherwise preserve the edge in `pending_edges` with candidate child IDs for explicit reconnect.
        """
        cid = container["id"]
        child_ids = [c["id"] for c in children]
        child_set = set(child_ids)

        # Build proxy lookups from container.ports
        proxy_by_port_id: dict[str, str] = {}
        proxy_by_edge_id: dict[str, str] = {}
        in_proxies: list[str] = []
        out_proxies: list[str] = []
        for port in container.get("ports") or []:
            proxy = port.get("proxy_of")
            if not isinstance(proxy, dict):
                continue
            target_child = proxy.get("node_id")
            if not isinstance(target_child, str) or target_child not in child_set:
                continue
            if port.get("id"):
                proxy_by_port_id[port["id"]] = target_child
            if proxy.get("edge_id"):
                proxy_by_edge_id[proxy["edge_id"]] = target_child
            if port.get("direction") in ("in", "inout"):
                in_proxies.append(target_child)
            if port.get("direction") in ("out", "inout"):
                out_proxies.append(target_child)

        def resolve_proxy(edge: dict[str, Any], side: str) -> str | None:
            if edge["id"] in proxy_by_edge_id:
                return proxy_by_edge_id[edge["id"]]
            port_key = "source_port" if side == "source" else "target_port"
            if edge.get(port_key) and edge[port_key] in proxy_by_port_id:
                return proxy_by_port_id[edge[port_key]]
            pool = out_proxies if side == "source" else in_proxies
            unique_pool = list(dict.fromkeys(pool))
            if len(unique_pool) == 1:
                return unique_pool[0]
            if len(child_ids) == 1:
                return child_ids[0]
            return None

        kept: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        rewired: list[dict[str, Any]] = []

        for edge in edges:
            touches_src = edge["source"] == cid
            touches_dst = edge["target"] == cid
            if not touches_src and not touches_dst:
                kept.append(edge)
                continue
            if edge.get("source_kind") != "declared":
                # Static edges are regenerated from actual file nodes
                continue
            if not child_ids:
                # Container had no children; still keep as pending if desired? No valid candidates.
                pending.append({
                    "id": edge["id"],
                    "source": edge["source"],
                    "target": edge["target"],
                    "kind": edge.get("kind") or "planned",
                    "source_kind": "declared",
                    "rule_status": edge.get("rule_status") or "allowed",
                    "label": edge.get("label") or "",
                    "status": "pending_reconnect",
                    "side": "source" if touches_src else "target",
                    "original_container_id": cid,
                    "original_container_title": container.get("title") or cid,
                    "candidate_node_ids": [],
                })
                continue

            new_src = resolve_proxy(edge, "source") if touches_src else edge["source"]
            new_dst = resolve_proxy(edge, "target") if touches_dst else edge["target"]
            if new_src and new_dst and new_src != new_dst and new_src in nodes_by_id and new_dst in nodes_by_id:
                rewired_edge = make_edge(
                    source=new_src,
                    target=new_dst,
                    kind=edge.get("kind") or "planned",
                    source_kind="declared",
                    rule_status=edge.get("rule_status") or "allowed",
                    label=edge.get("label") or "",
                )
                kept.append(rewired_edge)
                rewired.append(rewired_edge)
            else:
                side = "both" if (touches_src and touches_dst) else ("source" if touches_src else "target")
                pending.append({
                    "id": edge["id"],
                    "source": new_src or edge["source"],
                    "target": new_dst or edge["target"],
                    "kind": edge.get("kind") or "planned",
                    "source_kind": "declared",
                    "rule_status": edge.get("rule_status") or "allowed",
                    "label": edge.get("label") or "",
                    "status": "pending_reconnect",
                    "side": side,
                    "original_container_id": cid,
                    "original_container_title": container.get("title") or cid,
                    "candidate_node_ids": child_ids,
                })

        return kept, pending, rewired

    def save_personal_view(self, workdir: str, user_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        store = self._store(workdir)
        return save_view(user_id, store.workspace_id, patch)

    def commit_layer1(
        self,
        workdir: str,
        *,
        name: str = "",
        actor_id: str = "owner",
        workspace_id: str | None = None,
        workspace_epoch: int | None = None,
        base_revision: int | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Explicitly persist confirmed architecture declarations to .any/ atomically & losslessly.

        Verifies both draft revision/epoch concurrency AND on-disk manifest_disk_digest so
        external edits to .any/arch.json or .any/modules/*.json are never silently overwritten.
        """
        with _SERVICE_LOCK:
            store = self._store(workdir)
            req_id = str(request_id or "").strip()
            p_digest = _payload_digest("commit", {"name": name or ""})

            draft = self.ensure_draft(workdir)
            baseline_id = draft.get("baseline_id") or "default"

            if req_id:
                idem_status, idem_data = store.check_idempotent(
                    actor_id=actor_id,
                    request_id=req_id,
                    action="commit",
                    payload_digest=p_digest,
                )
                if idem_status == "replay" and idem_data is not None:
                    return dict(idem_data, idempotent_replay=True)
                if idem_status == "conflict":
                    raise ArchConflictError(
                        f"请求 ID「{req_id}」已用于其他操作或参数，禁止复用；请使用新的 request_id。",
                        workspace_id=store.workspace_id,
                        workspace_epoch=draft["workspace_epoch"],
                        revision=draft["revision"],
                        code="IDEMPOTENCY_CONFLICT",
                    )

            self._check_concurrency(
                store,
                draft,
                workspace_id=workspace_id,
                workspace_epoch=workspace_epoch,
                base_revision=base_revision,
            )

            meta = copy.deepcopy(draft.get("draft_meta") or default_draft_meta())
            if meta.get("conflicts"):
                raise ArchConflictError(
                    "存在尚未解决的三方合并冲突，请先处理冲突后再提交架构声明。",
                    workspace_id=store.workspace_id,
                    workspace_epoch=draft["workspace_epoch"],
                    revision=draft["revision"],
                    code="ARCH_UNRESOLVED_CONFLICTS",
                    requires_merge=True,
                    extra={"conflicts": meta["conflicts"]},
                )

            # Check on-disk manifest digest BEFORE overwriting anything on disk
            live_disk_digest = manifest_disk_digest(store.workdir)
            expected_digest = draft.get("base_manifest_digest") or ""
            if expected_digest and live_disk_digest != expected_digest:
                # External tool modified .any/ since this draft's baseline; refresh merge without touching disk
                refreshed = self.rescan(workdir, force=False)
                raise ArchConflictError(
                    "架构声明已被其他工具修改，请先合并",
                    workspace_id=store.workspace_id,
                    workspace_epoch=refreshed["workspace_epoch"],
                    revision=refreshed["revision"],
                    code="ARCH_MANIFEST_CHANGED",
                    requires_merge=True,
                    extra={
                        "conflicts": (refreshed.get("draft_meta") or {}).get("conflicts") or [],
                        "disk_manifest_digest": live_disk_digest,
                    },
                )

            existing_l1, _ = read_layer1(store.workdir)
            nodes, clean_own = _sync_container_ownership([copy.deepcopy(n) for n in draft["nodes"]], meta.get("file_ownership") or {})

            to_persist = [
                n for n in nodes
                if n.get("kind") in ("domain", "module", "group") or n.get("origin") in ("user", "declared", "merged")
            ]
            persisted_ids = {n["id"] for n in to_persist}
            final_ownership = {
                rel: owner
                for rel, owner in {**(existing_l1.get("file_ownership") or {}), **clean_own}.items()
                if owner in persisted_ids
            }

            result = write_layer1(
                store.workdir,
                name=name or existing_l1.get("name") or os.path.basename(store.workdir),
                nodes=to_persist,
                edges=draft["edges"],
                rules=existing_l1.get("rules"),
                federated_refs=existing_l1.get("federated_refs"),
                file_ownership=final_ownership,
                pending_edges=meta.get("pending_edges") or [],
                metadata=existing_l1.get("metadata"),
            )

            clean_meta = default_draft_meta()
            clean_meta["file_ownership"] = final_ownership
            clean_meta["pending_edges"] = list(meta.get("pending_edges") or [])

            summary = self._refresh_summary(draft.get("summary") or {}, nodes, draft["edges"], clean_meta)
            summary["has_layer1"] = True
            summary["committed_ms"] = now_ms()
            summary["rules_count"] = result.get("rules_count", 0)
            summary["federated_refs_count"] = result.get("federated_refs_count", 0)

            saved = store.save_draft(
                baseline_id=baseline_id,
                nodes=nodes,
                edges=draft["edges"],
                draft_meta=clean_meta,
                base_manifest_digest=result.get("manifest_digest", ""),
                summary=summary,
                scale_tier=draft["scale_tier"],
                head_ref=draft["head_ref"],
            )
            resp = {
                "ok": True,
                "workspace_id": store.workspace_id,
                "baseline_id": baseline_id,
                "workspace_epoch": saved["workspace_epoch"],
                "revision": saved["revision"],
                **result,
            }
            if req_id:
                store.record_idempotent(
                    actor_id=actor_id,
                    request_id=req_id,
                    action="commit",
                    payload_digest=p_digest,
                    response=resp,
                )
            return resp

    @staticmethod
    def _refresh_summary(
        summary: dict[str, Any],
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        out = dict(summary)
        out["node_count"] = len(nodes)
        out["edge_count"] = len(edges)
        out["shared_hub_count"] = sum(1 for n in nodes if n.get("is_shared_hub"))
        if meta is not None:
            out["pending_edge_count"] = len(meta.get("pending_edges") or [])
            out["conflict_count"] = len(meta.get("conflicts") or [])
        return out


arch_service = ArchService()
