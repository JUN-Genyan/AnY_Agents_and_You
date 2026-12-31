"""HTTP routes for same-account cross-device workspace access and policy."""
from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING
from urllib.parse import unquote

from .. import workspace_access, workspace_directory
from ..workspace_access import WorkspaceAccessError

if TYPE_CHECKING:
    from ..web import Handler

WORKSPACE_ROOM_RE = re.compile(r"^/api/workspace/rooms/([^/]+)/(messages|send|events|private)$")
REMOTE_ROOM_RE = re.compile(r"^/api/workspace/remote/([^/]+)/rooms/([^/]+)/(messages|send)$")
REMOTE_NEW_RE = re.compile(r"^/api/workspace/remote/([^/]+)/rooms/new$")
REMOTE_CATALOG_RE = re.compile(r"^/api/workspace/remote/([^/]+)/catalog$")
TRUST_ACTION_RE = re.compile(r"^/api/workspace/trust/(prepare|send|verify|approve)$")


def _extract_ws_token(self: "Handler") -> str:
    hdr = (self.headers.get("X-AnY-Workspace-Token") or "").strip()
    if hdr:
        return hdr
    auth = (self.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        tok = auth[7:].strip()
        if tok.startswith("ws_"):
            return tok
    cookies = self._cookies()
    if self._https():
        return cookies.get("__Host-any_ws") or ""
    return cookies.get("any_ws") or ""


def handle_get(self: "Handler", path: str, q: dict[str, list[str]]) -> bool:
    """Handle GET /api/workspace/* routes. Returns True if handled."""
    if not path.startswith("/api/workspace/"):
        return False

    if path == "/api/workspace/policy":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在运行 AnY 的电脑上管理跨设备访问策略", "error_code": "ACCESS_REVOKED"})
            return True
        self._json(200, workspace_access.get_policy())
        return True

    if path == "/api/workspace/directory":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面查看跨设备目录", "error_code": "ACCESS_REVOKED"})
            return True
        force = (q.get("refresh") or [""])[0] in ("1", "true", "yes")
        lazy = (q.get("lazy") or [""])[0] in ("1", "true", "yes")
        self._json(200, workspace_directory.fetch_directory(force_refresh=force, lazy=lazy))
        return True

    rc = REMOTE_CATALOG_RE.match(path)
    if rc:
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面加载远程主机目录", "error_code": "ACCESS_REVOKED"})
            return True
        host_id = unquote(rc.group(1))
        force = (q.get("refresh") or [""])[0] in ("1", "true", "yes")
        try:
            self._json(200, workspace_directory.fetch_host_catalog(host_id, force_refresh=force))
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    rm = REMOTE_ROOM_RE.match(path)
    if rm and rm.group(3) == "messages":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面访问远程主机消息", "error_code": "ACCESS_REVOKED"})
            return True
        host_id = unquote(rm.group(1))
        rid = unquote(rm.group(2))
        try:
            since = int(q["since"][0]) if ("since" in q and q["since"][0] != "") else None
            before = int(q["before"][0]) if ("before" in q and q["before"][0] != "") else None
            limit = int((q.get("limit") or ["50"])[0])
            self._json(200, workspace_directory.read_remote_messages(host_id, rid, since=since, before=before, limit=limit))
        except ValueError:
            self._json(400, {"error": "分页参数无效", "error_code": "invalid_request"})
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    if path == "/api/workspace/rooms":
        try:
            session = workspace_access.verify_session(_extract_ws_token(self))
            cursor = (q.get("cursor") or [""])[0]
            try:
                limit = int((q.get("limit") or ["50"])[0])
            except ValueError:
                limit = 50
            self._json(200, workspace_access.list_catalog(session, cursor=cursor, limit=limit))
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    m = WORKSPACE_ROOM_RE.match(path)
    if m:
        rid = unquote(m.group(1))
        act = m.group(2)
        if act == "messages":
            try:
                session = workspace_access.verify_session(_extract_ws_token(self))
                since = None
                before = None
                if "since" in q and q["since"][0] != "":
                    since = max(0, int(q["since"][0]))
                if "before" in q and q["before"][0] != "":
                    before = max(0, int(q["before"][0]))
                limit = int((q.get("limit") or ["50"])[0])
                self._json(200, workspace_access.read_messages(session, rid, since=since, before=before, limit=limit))
            except ValueError:
                self._json(400, {"error": "分页参数无效", "error_code": "invalid_request"})
            except WorkspaceAccessError as err:
                self._json(err.status, err.payload())
            return True
        if act == "events":
            try:
                session = workspace_access.verify_session(_extract_ws_token(self))
                workspace_access._get_visible_room(rid)
            except WorkspaceAccessError as err:
                self._json(err.status, err.payload())
                return True
            from .. import sse_hub
            sse_hub.subscribe_workspace(self, rid, session["id"], float(session.get("expires_at") or 0))
            return True

    self._json(404, {"error": "未找到工作区接口", "error_code": "not_found"})
    return True


def handle_post(self: "Handler", path: str) -> bool:
    """Handle POST /api/workspace/* routes. Returns True if handled."""
    if not path.startswith("/api/workspace/"):
        return False

    if path == "/api/workspace/session":
        data = self._read_json()
        if data is None:
            return True
        try:
            result = workspace_access.redeem_ticket(str(data.get("ticket") or ""))
            self._json(200, result)
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    if path == "/api/workspace/session/renew":
        try:
            result = workspace_access.renew_session(_extract_ws_token(self))
            self._json(200, result)
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    if path == "/api/workspace/session/logout":
        self._json(200, workspace_access.logout_session(_extract_ws_token(self)))
        return True

    if path == "/api/workspace/policy":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在运行 AnY 的电脑上管理跨设备访问策略", "error_code": "ACCESS_REVOKED"})
            return True
        data = self._read_json()
        if data is None:
            return True
        try:
            self._json(200, workspace_access.update_policy(data))
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    if path == "/api/workspace/sessions/revoke":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在运行 AnY 的电脑上撤销跨设备会话", "error_code": "ACCESS_REVOKED"})
            return True
        data = self._read_json() or {}
        count = workspace_access.revoke_sessions(
            device_id=str(data.get("device_id") or "") or None,
            reason="manual_revoke",
        )
        self._json(200, {"ok": True, "revoked": count})
        return True

    if path == "/api/workspace/directory/refresh":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面刷新跨设备目录", "error_code": "ACCESS_REVOKED"})
            return True
        self._json(200, workspace_directory.fetch_directory(force_refresh=True))
        return True

    if path == "/api/workspace/sandbox-dir":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面创建安全测试目录", "error_code": "ACCESS_REVOKED"})
            return True
        from .. import common
        sandbox = os.path.join(os.path.realpath(common.LOG_DIR), "sandbox-demo")
        os.makedirs(sandbox, exist_ok=True)
        readme = os.path.join(sandbox, "README.txt")
        created_readme = False
        if not os.listdir(sandbox):
            try:
                with open(readme, "w", encoding="utf-8") as fh:
                    fh.write(
                        "AnY 安全测试目录（与你的真实项目完全隔离）\n"
                        "你可以在这里体验干活模式与文件改动，不会影响真实项目文件。\n"
                        "测试完成后可直接删除此目录中的临时文件。\n"
                    )
                created_readme = True
            except OSError:
                # Expected: sandbox directory remains usable even if sample README write fails.
                created_readme = False
        self._json(200, {
            "ok": True,
            "path": sandbox,
            "created_readme": created_readme,
            "note": "该测试目录位于 AnY 数据目录内，与你的真实项目完全隔离；所有测试文件仅保存在此目录中。",
        })
        return True

    tm = TRUST_ACTION_RE.match(path)
    if tm:
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面完成设备信任验证", "error_code": "ACCESS_REVOKED"})
            return True
        data = self._read_json()
        if data is None:
            return True
        try:
            self._json(200, workspace_directory.trust_action(tm.group(1), data))
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    rn = REMOTE_NEW_RE.match(path)
    if rn:
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面发起远程新建会话", "error_code": "ACCESS_REVOKED"})
            return True
        data = self._read_json()
        if data is None:
            return True
        try:
            self._json(200, workspace_directory.create_remote_room(unquote(rn.group(1)), data))
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    rm = REMOTE_ROOM_RE.match(path)
    if rm and rm.group(3) == "send":
        if not self._from_browser() or not self._is_host_owner():
            self._json(403, {"error": "请在本机 AnY 界面发送远程消息", "error_code": "ACCESS_REVOKED"})
            return True
        data = self._read_json()
        if data is None:
            return True
        try:
            res = workspace_directory.send_remote_message(
                unquote(rm.group(1)),
                unquote(rm.group(2)),
                text=str(data.get("text") or ""),
                request_id=str(data.get("request_id") or ""),
                trigger_ai=bool(data.get("trigger_ai")),
            )
            self._json(200, res)
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    if path == "/api/workspace/rooms/new":
        data = self._read_json()
        if data is None:
            return True
        try:
            session = workspace_access.verify_session(_extract_ws_token(self), require_cloud_check=True)
            status, payload = workspace_access.create_room(session, data)
            self._json(status, payload)
        except WorkspaceAccessError as err:
            self._json(err.status, err.payload())
        return True

    m = WORKSPACE_ROOM_RE.match(path)
    if m:
        rid = unquote(m.group(1))
        act = m.group(2)
        if act == "private":
            if not self._from_browser() or not self._is_host_owner():
                self._json(403, {"error": "请在运行 AnY 的电脑上设置私人会话", "error_code": "ACCESS_REVOKED"})
                return True
            data = self._read_json()
            if data is None:
                return True
            try:
                self._json(200, workspace_access.set_room_private(rid, bool(data.get("private"))))
            except WorkspaceAccessError as err:
                self._json(err.status, err.payload())
            return True
        if act == "send":
            data = self._read_json()
            if data is None:
                return True
            try:
                session = workspace_access.verify_session(_extract_ws_token(self), require_cloud_check=True)
                status, payload = workspace_access.send_message(session, rid, data)
                self._json(status, payload)
            except WorkspaceAccessError as err:
                self._json(err.status, err.payload())
            return True

    self._json(404, {"error": "未找到工作区接口", "error_code": "not_found"})
    return True
