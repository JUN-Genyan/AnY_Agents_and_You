# -*- coding: utf-8 -*-
"""Automatic layered clustering and shared-hub detection (zero LLM dependency)."""
from __future__ import annotations

import posixpath
from collections import defaultdict
from typing import Any

from .arch_model import (
    make_edge,
    make_node,
    stable_node_id,
)

ROLE_LABELS = {
    "source": "核心源码",
    "test": "测试套件",
    "doc": "文档与规范",
    "design": "设计资产",
    "config": "配置与构建",
    "script": "运维与脚本",
    "asset": "静态资源",
    "other": "其他文件",
}


def _top_dir(rel_path: str) -> str:
    parts = rel_path.split("/")
    return parts[0] if len(parts) > 1 else "."


def _prefix_token(filename: str) -> str:
    stem = posixpath.splitext(filename)[0]
    for sep in ("_", "-"):
        if sep in stem:
            head = stem.split(sep, 1)[0].strip().lower()
            if len(head) >= 2 and head not in ("test", "index", "main", "app"):
                return head
    return ""


def _detect_shared_hubs(
    source_files: dict[str, dict[str, Any]],
    file_edges: list[tuple[str, str, str]],
) -> tuple[set[str], dict[str, dict[str, int]]]:
    """Identify shared utility hubs using independent incoming count and cross-area spread.

    Important: shared hubs are marked and down-weighted during clustering, NEVER stripped
    from the dependency graph.
    """
    in_sources: dict[str, set[str]] = defaultdict(set)
    out_targets: dict[str, set[str]] = defaultdict(set)
    cross_areas: dict[str, set[str]] = defaultdict(set)

    for src, dst, _kind in file_edges:
        if src == dst or dst not in source_files:
            continue
        in_sources[dst].add(src)
        out_targets[src].add(dst)
        src_area = _top_dir(src) + "/" + (_prefix_token(posixpath.basename(src)) or "root")
        cross_areas[dst].add(src_area)

    total_source = max(1, len(source_files))
    hubs: set[str] = set()
    metrics: dict[str, dict[str, int]] = {}
    for rel in source_files:
        in_deg = len(in_sources.get(rel, ()))
        out_deg = len(out_targets.get(rel, ()))
        spread = len(cross_areas.get(rel, ()))
        ratio = in_deg / total_source
        metrics[rel] = {"in_degree": in_deg, "out_degree": out_deg, "cross_areas": spread}
        if in_deg >= 6 and (ratio >= 0.12 or spread >= 4):
            hubs.add(rel)
    return hubs, metrics


def _choose_subgroup(
    domain_files: list[str],
    rel_edges: list[tuple[str, str, str]],
    shared_hubs: set[str],
) -> dict[str, str]:
    """Group files inside a large domain directory without pulling everything into shared hubs."""
    # Step 1: Respect immediate subdirectories first.
    assignments: dict[str, str] = {}
    root_level: list[str] = []
    for rel in domain_files:
        parts = rel.split("/")
        if len(parts) >= 3:
            assignments[rel] = parts[1]
        else:
            root_level.append(rel)

    if len(root_level) <= 10:
        for rel in root_level:
            assignments[rel] = "core"
        return assignments

    # Step 2: Shared hubs get their own explicit shared subgroup so they don't hijack clustering.
    non_hub_roots: list[str] = []
    for rel in root_level:
        if rel in shared_hubs:
            assignments[rel] = "shared"
        else:
            non_hub_roots.append(rel)

    # Step 3: Prefix families with >= 2 files form natural feature modules (e.g. room_*, terminal_*, arch_*).
    prefix_buckets: dict[str, list[str]] = defaultdict(list)
    for rel in non_hub_roots:
        tok = _prefix_token(posixpath.basename(rel))
        if tok:
            prefix_buckets[tok].append(rel)

    for tok, members in prefix_buckets.items():
        if len(members) >= 2:
            for rel in members:
                assignments[rel] = tok

    # Step 4: Remaining singletons attach to the neighbor group with strongest non-hub affinity.
    remaining = [rel for rel in non_hub_roots if rel not in assignments]
    neighbors: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for src, dst, _kind in rel_edges:
        if src == dst:
            continue
        weight = 0.15 if (src in shared_hubs or dst in shared_hubs) else 1.0
        neighbors[src].append((dst, weight))
        neighbors[dst].append((src, weight))

    for rel in remaining:
        scores: dict[str, float] = {}
        for nbr, w in neighbors.get(rel, ()):
            grp = assignments.get(nbr)
            if grp and grp != "shared":
                scores[grp] = scores.get(grp, 0.0) + w
        if scores:
            best_grp, best_score = max(scores.items(), key=lambda item: item[1])
            if best_score >= 2.0:
                assignments[rel] = best_grp
                continue
        assignments[rel] = "core"

    return assignments


def build_auto_graph(scan_result: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Generate a layered node tree (L0 domains -> L1 modules -> L2 files) and static edges."""
    files: dict[str, dict[str, Any]] = scan_result.get("files") or {}
    http_edges: list[dict[str, str]] = scan_result.get("http_edges") or []

    source_files = {rel: info for rel, info in files.items() if info.get("role") == "source"}

    # Collect raw file-to-file edges
    raw_edges: list[tuple[str, str, str, str]] = []
    seen_raw: set[tuple[str, str, str]] = set()
    for rel, info in files.items():
        for imp in info.get("imports") or []:
            target = imp.get("target_path")
            if not target or target not in files or target == rel:
                continue
            ekind = imp.get("kind") or "import"
            key = (rel, target, ekind)
            if key not in seen_raw:
                seen_raw.add(key)
                raw_edges.append((rel, target, ekind, str(imp.get("raw") or "")))

    for he in http_edges:
        src = he.get("source_path") or ""
        dst = he.get("target_path") or ""
        route = he.get("route") or ""
        if src in files and dst in files and src != dst:
            key = (src, dst, "http")
            if key not in seen_raw:
                seen_raw.add(key)
                raw_edges.append((src, dst, "http", route))

    source_edge_triples = [(s, d, k) for s, d, k, _ in raw_edges if s in source_files and d in source_files]
    shared_hubs, hub_metrics = _detect_shared_hubs(source_files, source_edge_triples)

    nodes: list[dict[str, Any]] = []
    file_node_ids: dict[str, str] = {}

    # 1. Source files grouped by top-level directory (domain) -> subgroup (module) -> file
    source_by_top: dict[str, list[str]] = defaultdict(list)
    for rel in sorted(source_files.keys()):
        source_by_top[_top_dir(rel)].append(rel)

    for top_name in sorted(source_by_top.keys()):
        dom_files = source_by_top[top_name]
        dom_label = "根入口" if top_name == "." else top_name
        dom_id = stable_node_id("dom", f"source:{top_name}")
        dom_hub_count = sum(1 for r in dom_files if r in shared_hubs)
        nodes.append(make_node(
            node_id=dom_id,
            title=dom_label,
            kind="domain",
            parent_id=None,
            role="source",
            summary=f"源码域 {dom_label}（{len(dom_files)} 个文件）",
            paths=[top_name] if top_name != "." else [],
            structure_state="declared",
            impl_state="implemented",
            runtime_state="unknown",
            execution_mode="legacy",
            is_shared_hub=False,
            metrics={"file_count": len(dom_files), "shared_hub_count": dom_hub_count},
            origin="scan",
        ))

        if len(dom_files) <= 8:
            # Small domain: attach files directly under domain
            for rel in dom_files:
                fid = _append_file_node(nodes, rel, files[rel], dom_id, rel in shared_hubs, hub_metrics.get(rel))
                file_node_ids[rel] = fid
        else:
            dom_set = set(dom_files)
            dom_edges = [(s, d, k) for s, d, k in source_edge_triples if s in dom_set and d in dom_set]
            subgroups = _choose_subgroup(dom_files, dom_edges, shared_hubs)
            by_sub: dict[str, list[str]] = defaultdict(list)
            for rel in dom_files:
                by_sub[subgroups[rel]].append(rel)

            for sub_name in sorted(by_sub.keys()):
                sub_files = by_sub[sub_name]
                sub_id = stable_node_id("mod", f"source:{top_name}/{sub_name}")
                sub_is_hub = sub_name == "shared" or (len(sub_files) > 0 and all(r in shared_hubs for r in sub_files))
                sub_title = f"{dom_label} · 公共底座" if sub_name == "shared" else (f"{dom_label} · 核心" if sub_name == "core" else f"{dom_label}/{sub_name}")
                nodes.append(make_node(
                    node_id=sub_id,
                    title=sub_title,
                    kind="module",
                    parent_id=dom_id,
                    role="source",
                    summary=f"{sub_title}（{len(sub_files)} 个文件）",
                    paths=sub_files[:200],
                    structure_state="declared",
                    impl_state="implemented",
                    runtime_state="unknown",
                    execution_mode="legacy",
                    is_shared_hub=sub_is_hub,
                    metrics={
                        "file_count": len(sub_files),
                        "lines": sum(int(files[r].get("lines", 0)) for r in sub_files),
                        "untracked_count": sum(1 for r in sub_files if not files[r].get("tracked", True)),
                    },
                    origin="scan",
                ))
                for rel in sub_files:
                    fid = _append_file_node(nodes, rel, files[rel], sub_id, rel in shared_hubs, hub_metrics.get(rel))
                    file_node_ids[rel] = fid

    # 2. Non-source roles get separate role domains so docs/design/tests don't crowd L0 source view
    non_source_by_role: dict[str, list[str]] = defaultdict(list)
    for rel, info in sorted(files.items()):
        role = info.get("role") or "other"
        if role != "source":
            non_source_by_role[role].append(rel)

    for role in sorted(non_source_by_role.keys()):
        role_files = non_source_by_role[role]
        dom_id = stable_node_id("dom", f"role:{role}")
        nodes.append(make_node(
            node_id=dom_id,
            title=ROLE_LABELS.get(role, role),
            kind="domain",
            parent_id=None,
            role=role,
            summary=f"{ROLE_LABELS.get(role, role)}（{len(role_files)} 个文件）",
            paths=[],
            structure_state="declared",
            impl_state="implemented",
            runtime_state="unknown",
            execution_mode="legacy",
            metrics={"file_count": len(role_files)},
            origin="scan",
        ))
        # Group non-source files by top directory inside the role domain
        by_dir: dict[str, list[str]] = defaultdict(list)
        for rel in role_files:
            by_dir[_top_dir(rel)].append(rel)
        for dname, dfiles in sorted(by_dir.items()):
            if len(by_dir) == 1 and len(dfiles) <= 20:
                parent_for_files = dom_id
            else:
                mod_id = stable_node_id("mod", f"role:{role}/{dname}")
                nodes.append(make_node(
                    node_id=mod_id,
                    title="根目录" if dname == "." else dname,
                    kind="module",
                    parent_id=dom_id,
                    role=role,
                    summary=f"{dname}（{len(dfiles)} 个文件）",
                    paths=dfiles[:200],
                    structure_state="declared",
                    impl_state="implemented",
                    runtime_state="unknown",
                    execution_mode="legacy",
                    metrics={"file_count": len(dfiles)},
                    origin="scan",
                ))
                parent_for_files = mod_id
            for rel in dfiles:
                fid = _append_file_node(nodes, rel, files[rel], parent_for_files, False, None)
                file_node_ids[rel] = fid

    # 3. Convert file-level edges to node_id edges
    edges: list[dict[str, Any]] = []
    for src_rel, dst_rel, ekind, label in raw_edges:
        src_id = file_node_ids.get(src_rel)
        dst_id = file_node_ids.get(dst_rel)
        if not src_id or not dst_id or src_id == dst_id:
            continue
        edges.append(make_edge(
            source=src_id,
            target=dst_id,
            kind="shared" if dst_rel in shared_hubs and ekind == "import" else ekind,
            source_kind="static",
            rule_status="unknown",
            label=label,
            weight=1,
            evidence=[{"from_path": src_rel, "to_path": dst_rel, "kind": ekind, "detail": label}],
        ))

    return nodes, edges


def _append_file_node(
    nodes: list[dict[str, Any]],
    rel: str,
    info: dict[str, Any],
    parent_id: str,
    is_hub: bool,
    hub_stat: dict[str, int] | None,
) -> str:
    fid = stable_node_id("file", rel)
    tracked = bool(info.get("tracked", True))
    metrics = {
        "lines": int(info.get("lines", 0)),
        "size": int(info.get("size", 0)),
        "symbol_count": len(info.get("symbols") or []),
        "route_count": len(info.get("routes") or []),
        "tracked": tracked,
    }
    if hub_stat:
        metrics.update(hub_stat)
    tags = []
    if info.get("lang"):
        tags.append(str(info["lang"]))
    if not tracked:
        tags.append("untracked")
    if is_hub:
        tags.append("shared-hub")

    nodes.append(make_node(
        node_id=fid,
        title=posixpath.basename(rel),
        kind="file",
        parent_id=parent_id,
        role=info.get("role") or "other",
        summary=rel,
        paths=[rel],
        structure_state="declared",
        impl_state="implemented" if int(info.get("size", 0)) > 0 else "scaffold",
        runtime_state="unknown",
        execution_mode="legacy",
        is_shared_hub=is_hub,
        metrics=metrics,
        symbols=list(info.get("symbols") or []),
        origin="scan",
        tags=tags,
        metadata={
            "lang": info.get("lang") or "",
            "routes": list(info.get("routes") or []),
            "warnings": list(info.get("warnings") or []),
        },
    ))
    return fid
