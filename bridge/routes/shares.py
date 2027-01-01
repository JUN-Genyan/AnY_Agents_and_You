"""HTTP routes for cross-account Agent sharing, approvals, delivery review, and remote invoke."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .. import access, agent_shares
from .. import room as R
from ..agent_shares import ShareError

if TYPE_CHECKING:
    from ..web import Handler


def _require_owner(self: "Handler") -> bool:
    if not self._from_browser() or not self._is_host_owner():
        self._json(403, {"error": "请在运行 AnY 的本机管理跨账号 Agent 共享与审批", "error_code": "ACCESS_REVOKED"})
        return False
    return True


def handle_get(self: "Handler", path: str, q: dict[str, list[str]]) -> bool:
    if path == "/api/external/share/task":
        try:
            tid = (q.get("id") or [""])[0]
            task = agent_shares.get_task_for_caller(self._bearer(), tid)
            self._json(200, {"ok": True, "task": task})
        except ShareError as err:
            self._json(err.status, err.payload())
        return True

    if not path.startswith("/api/shares"):
        return False
    if not _require_owner(self):
        return True
    try:
        expected_ref = q["session_ref"][0] if q.get("session_ref") else None
        if path in ("/api/shares", "/api/shares/approvals"):
            self._json(200, agent_shares.list_shares(expected_session_ref=expected_ref))
            return True
        if path == "/api/shares/audit":
            limit = int((q.get("limit") or ["50"])[0])
            self._json(200, {"ok": True, "items": agent_shares.list_audit(limit=limit, expected_session_ref=expected_ref)})
            return True
    except (ShareError, ValueError) as err:
        if isinstance(err, ShareError):
            self._json(err.status, err.payload())
        else:
            self._json(400, {"error": str(err), "error_code": "invalid_request"})
        return True
    self._json(404, {"error": "未找到共享接口", "error_code": "not_found"})
    return True


def handle_post(self: "Handler", path: str) -> bool:
    if path == "/api/external/share/invoke":
        data = self._read_json()
        if data is None:
            return True
        try:
            res = agent_shares.receive_remote_task(self._bearer(), data)
            self._json(200, res)
        except ShareError as err:
            self._json(err.status, err.payload())
        return True

    if path == "/api/external/share/cancel":
        data = self._read_json()
        if data is None:
            return True
        try:
            res = agent_shares.cancel_task_for_caller(self._bearer(), str(data.get("id") or ""))
            self._json(200, res)
        except ShareError as err:
            self._json(err.status, err.payload())
        return True

    if not path.startswith("/api/shares"):
        return False
    if not _require_owner(self):
        return True
    data = self._read_json()
    if data is None:
        return True
    try:
        expected_ref = str(data["session_ref"]) if "session_ref" in data and data["session_ref"] is not None else None
        if path == "/api/shares/create":
            res = agent_shares.create_share(
                str(data.get("agent_id") or data.get("agent") or ""),
                str(data.get("target") or data.get("grantee_account") or ""),
                preset=str(data.get("preset") or "qa_and_approve"),
                expires_days=int(data.get("expires_days") or 7),
                daily_limit=int(data.get("daily_limit") or 20),
                allow_handoff=bool(data.get("allow_handoff")),
                target_label=str(data.get("target_label") or ""),
                owner_label=str(data.get("owner_label") or ""),
                route_url=str(data.get("route_url") or ""),
                expected_session_ref=expected_ref,
            )
            self._json(200, res)
            return True
        if path == "/api/shares/accept":
            res = agent_shares.accept_share(
                data.get("share_card") if isinstance(data.get("share_card"), dict) else data,
                room_id=str(data.get("room_id") or data.get("room") or ""),
                label=str(data.get("label") or ""),
                expected_session_ref=expected_ref,
            )
            self._json(200, res)
            return True
        if path == "/api/shares/revoke":
            res = agent_shares.revoke_share(
                str(data.get("id") or data.get("share_id") or ""),
                by="owner",
                expected_session_ref=expected_ref,
            )
            self._json(200, res)
            return True
        if path == "/api/shares/approve":
            res = agent_shares.decide_task_approval(
                str(data.get("id") or data.get("task_id") or ""),
                allow=bool(data.get("allow")),
                approved_paths=list(data.get("approved_paths") or []),
                allow_exec=bool(data.get("allow_exec")),
                auto_deliver=bool(data.get("auto_deliver")),
                reason=str(data.get("reason") or ""),
                expected_session_ref=expected_ref,
            )
            self._json(200, res)
            return True
        if path == "/api/shares/deliver":
            selected = data.get("selected_files")
            res = agent_shares.decide_task_delivery(
                str(data.get("id") or data.get("task_id") or ""),
                deliver=bool(data.get("deliver")),
                selected_files=list(selected) if isinstance(selected, list) else None,
                include_text=data.get("include_text", True) is True,
                expected_session_ref=expected_ref,
            )
            self._json(200, res)
            return True
        if path == "/api/shares/invoke":
            rid = str(data.get("room") or data.get("room_id") or "")
            cid = str(data.get("contact") or data.get("contact_id") or "")
            r = R.rooms.get(rid)
            if r is None:
                raise ShareError(404, "ROOM_GONE", "目标会话不存在")
            if cid not in r.ais or not access.allowed(r, cid, "read") or not access.allowed(r, cid, "post"):
                raise ShareError(403, "MEMBER_FORBIDDEN", "该共享 Agent 未加入会话或已暂停调用")
            stage = str(data.get("stage") or "qa")
            perms = access.detailed_permissions(r, cid)["atomic"]
            if stage == "read_refs" and not perms.get("ws.read_approved"):
                raise ShareError(403, "ROOM_CAP_DENIED", "本会话已收紧该共享 Agent 权限，未允许申请读取资料")
            if stage == "propose_patch" and not perms.get("ws.patch_propose"):
                raise ShareError(403, "ROOM_CAP_DENIED", "本会话已收紧该共享 Agent 权限，未允许申请生成补丁")
            task = agent_shares.invoke_received_share(
                cid,
                room_id=r.id,
                room_title=r.title(),
                prompt=str(data.get("prompt") or ""),
                stage=stage,
                context_excerpt=str(data.get("context_excerpt") or ""),
                target_snippets=list(data.get("target_snippets") or []),
                retry_of=str(data.get("retry_of") or ""),
                expected_session_ref=expected_ref,
            )
            if task.get("state") == "delivered" and isinstance(task.get("delivered"), dict):
                delivered = task["delivered"]
                body = str(delivered.get("text") or "")
                patches = delivered.get("patches") or []
                if patches:
                    diff_block = "\n\n".join(f"```diff\n{p.get('diff', '')}\n```" for p in patches if p.get("diff"))
                    body = (body + "\n\n" + diff_block).strip()
                if body:
                    r.add_message(cid, body, origin="shared-agent-reply")
            elif task.get("state") == "pending_approval":
                r.system_note(f"已向 @{cid} 的资源所有人发送审批申请（编号 {task.get('id')}），等待对方批准后执行。")
            self._json(200, {"ok": True, "task": task})
            return True
    except (ShareError, ValueError) as err:
        if isinstance(err, ShareError):
            self._json(err.status, err.payload())
        else:
            self._json(400, {"error": str(err), "error_code": "invalid_request"})
        return True
    self._json(404, {"error": "未找到共享接口", "error_code": "not_found"})
    return True
