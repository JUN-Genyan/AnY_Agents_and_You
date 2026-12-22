# -*- coding: utf-8 -*-
"""HTTP routes for AnY Engineering Space (/api/arch/*) with 409 concurrency control."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from .. import projects
from .. import room as R
from ..arch_model import workspace_id_for
from ..arch_service import ArchConflictError, arch_service

if TYPE_CHECKING:
    from ..web import Handler


def _actor_user_id(self: "Handler") -> str:
    dev = getattr(self, "_device_id", "") or ""
    return f"dev-{dev}" if dev else "owner"


def _parse_optional_int(value: Any, name: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是整数")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是整数") from exc


def _resolve_workspace(self: "Handler", project_id: str, workdir: str = "") -> tuple[dict[str, Any] | None, str | None, str]:
    """Validate that (project_id, workdir) belongs to a registered project workspace.

    Zero-leakage rule: never allow arbitrary filesystem paths outside registered projects.
    """
    with R.rooms.lock:
        rows = R.rooms.listing()
        all_projects = projects.listing(rows)

    project = None
    if project_id:
        project = next((p for p in all_projects if p["id"] == project_id), None)
    elif workdir:
        target_norm = os.path.normcase(os.path.realpath(os.path.abspath(workdir)))
        for p in all_projects:
            candidates = [w["path"] for w in projects.workspaces(p)] or (p.get("workdirs") or [p["workdir"]])
            if any(os.path.normcase(os.path.realpath(os.path.abspath(c))) == target_norm for c in candidates if os.path.isdir(c)):
                project = p
                break
    elif all_projects:
        project = all_projects[0]

    if project is None:
        return None, None, "项目不存在或无权访问"

    ws_list = projects.workspaces(project)
    valid_paths = [w["path"] for w in ws_list] or [wd for wd in (project.get("workdirs") or [project["workdir"]]) if os.path.isdir(wd)]
    if not valid_paths:
        return project, None, "项目工作目录不存在"

    if not workdir:
        return project, valid_paths[0], ""

    target_norm = os.path.normcase(os.path.realpath(os.path.abspath(workdir)))
    for vp in valid_paths:
        if os.path.normcase(os.path.realpath(os.path.abspath(vp))) == target_norm:
            return project, vp, ""
    return project, None, "请求的工作目录不在该项目授权范围内"


def get_arch_workspaces(self: "Handler", path, q):
    with R.rooms.lock:
        rows = R.rooms.listing()
        all_projects = projects.listing(rows)
    items = []
    for p in all_projects:
        ws = projects.workspaces(p)
        items.append({
            "project_id": p["id"],
            "name": p["name"],
            "workdir": p["workdir"],
            "workspaces": [
                {
                    "workspace_id": workspace_id_for(w["path"]),
                    "path": w["path"],
                    "branch": w.get("branch", ""),
                }
                for w in ws
            ],
        })
    return self._json(200, {"projects": items, "can_commit": self._is_host_owner()})


def get_arch_graph(self: "Handler", path, q):
    project_id = (q.get("project") or [""])[0].strip()
    workdir = (q.get("workdir") or [""])[0].strip()
    parent_id = (q.get("parent") or [""])[0].strip() or None
    mode = (q.get("mode") or ["arch"])[0].strip() or "arch"
    query = (q.get("q") or [""])[0].strip()
    roles_raw = (q.get("roles") or [""])[0].strip()
    roles = [r.strip() for r in roles_raw.split(",") if r.strip()] if roles_raw else None

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        graph = arch_service.get_graph(
            resolved_wd,
            user_id=_actor_user_id(self),
            parent_id=parent_id,
            roles=roles,
            mode=mode,
            query=query,
        )
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    except OSError as exc:
        return self._json(500, {"error": f"读取工程空间失败：{exc}"})

    graph["project"] = {"id": project["id"], "name": project["name"]}
    graph["permissions"] = {
        "can_edit": self._can_manage_collaboration(),
        "can_commit": self._is_host_owner(),
    }
    return self._json(200, graph)


def get_arch_node(self: "Handler", path, q):
    project_id = (q.get("project") or [""])[0].strip()
    workdir = (q.get("workdir") or [""])[0].strip()
    node_id = (q.get("id") or [""])[0].strip()
    if not node_id:
        return self._json(400, {"error": "缺少节点 ID"})

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        detail = arch_service.get_node_detail(resolved_wd, node_id)
    except KeyError as exc:
        return self._json(404, {"error": str(exc)})
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    return self._json(200, detail)


def get_arch_reverse(self: "Handler", path, q):
    project_id = (q.get("project") or [""])[0].strip()
    workdir = (q.get("workdir") or [""])[0].strip()
    node_id = (q.get("id") or [""])[0].strip()
    if not node_id:
        return self._json(400, {"error": "缺少节点 ID"})

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        reverse = arch_service.reverse_perspective(resolved_wd, node_id)
    except KeyError as exc:
        return self._json(404, {"error": str(exc)})
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    return self._json(200, reverse)


def post_arch_scan(self: "Handler", path, data):
    if not self._can_manage_collaboration():
        return self._json(403, {"error": "当前设备没有扫描工程空间的权限"})
    project_id = str(data.get("project") or "").strip()
    workdir = str(data.get("workdir") or "").strip()
    force = bool(data.get("force", False))
    focus_prefixes = data.get("focus_prefixes") if isinstance(data.get("focus_prefixes"), list) else None

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        draft = arch_service.rescan(resolved_wd, force=force, focus_prefixes=focus_prefixes)
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    except OSError as exc:
        return self._json(500, {"error": f"扫描工作区失败：{exc}"})

    return self._json(200, {
        "ok": True,
        "workspace_id": draft["workspace_id"],
        "revision": draft["revision"],
        "workspace_epoch": draft["workspace_epoch"],
        "scale_tier": draft["scale_tier"],
        "summary": draft["summary"],
    })


def _parse_required_concurrency(data: dict[str, Any]) -> tuple[str, int, int, str]:
    """Enforce complete concurrency & idempotency contract on every HTTP write."""
    ws_id = str(data.get("workspace_id") or "").strip()
    if not ws_id:
        raise ValueError("缺少必填并发字段 workspace_id，请先刷新工程空间后重试")
    ws_epoch = _parse_optional_int(data.get("workspace_epoch"), "workspace_epoch")
    if ws_epoch is None:
        raise ValueError("缺少必填并发字段 workspace_epoch，请先刷新工程空间后重试")
    base_revision = _parse_optional_int(data.get("base_revision"), "base_revision")
    if base_revision is None:
        raise ValueError("缺少必填并发字段 base_revision，请先刷新工程空间后重试")
    req_id = str(data.get("request_id") or "").strip()
    if not req_id:
        raise ValueError("缺少必填幂等字段 request_id")
    return ws_id, ws_epoch, base_revision, req_id


def post_arch_edit(self: "Handler", path, data):
    if not self._can_manage_collaboration():
        return self._json(403, {"error": "当前设备没有编辑工程架构的权限"})
    project_id = str(data.get("project") or "").strip()
    workdir = str(data.get("workdir") or "").strip()
    action = str(data.get("action") or "").strip()

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        ws_id, workspace_epoch, base_revision, req_id = _parse_required_concurrency(data)
        result = arch_service.edit_draft(
            resolved_wd,
            action,
            data,
            actor_id=_actor_user_id(self),
            workspace_id=ws_id,
            workspace_epoch=workspace_epoch,
            base_revision=base_revision,
            request_id=req_id,
        )
    except ArchConflictError as exc:
        return self._json(409, exc.to_payload())
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    except OSError as exc:
        return self._json(500, {"error": f"保存架构草案失败：{exc}"})
    return self._json(200, result)


def post_arch_view(self: "Handler", path, data):
    project_id = str(data.get("project") or "").strip()
    workdir = str(data.get("workdir") or "").strip()

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        view = arch_service.save_personal_view(resolved_wd, _actor_user_id(self), data)
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    except OSError as exc:
        return self._json(500, {"error": f"保存个人视图失败：{exc}"})
    return self._json(200, {"ok": True, "view": view})


def post_arch_commit(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "只能在运行 AnY 的本机宿主上提交写入 .any/arch.json"})
    project_id = str(data.get("project") or "").strip()
    workdir = str(data.get("workdir") or "").strip()

    project, resolved_wd, err = _resolve_workspace(self, project_id, workdir)
    if err or not resolved_wd or not project:
        return self._json(404 if "不存在" in err else 403, {"error": err or "无法定位工作区"})

    try:
        ws_id, workspace_epoch, base_revision, req_id = _parse_required_concurrency(data)
        result = arch_service.commit_layer1(
            resolved_wd,
            name=project["name"],
            actor_id=_actor_user_id(self),
            workspace_id=ws_id,
            workspace_epoch=workspace_epoch,
            base_revision=base_revision,
            request_id=req_id,
        )
    except ArchConflictError as exc:
        return self._json(409, exc.to_payload())
    except ValueError as exc:
        return self._json(400, {"error": str(exc)})
    except OSError as exc:
        return self._json(500, {"error": f"写入 .any/ 架构声明失败：{exc}"})
    return self._json(200, result)
