"""Same-account cross-device workspace sharing policy, scoped sessions, and room access control."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any

from . import cloud_account, common, devices, network_settings, projects
from . import room as R
from .common import get_logger, is_archived, read_json, write_json
from .version import API_REVISION, VERSION
from .room_store import CreationConflict, creation_receipt

logger = get_logger(__name__)

LOCK = threading.RLock()
SHARING_MODES = ("local_only", "view_only", "view_post")
SESSION_LEASE_SECONDS = 60
CLOUD_RECHECK_INTERVAL = 5.0
MAX_CATALOG_LIMIT = 100
MAX_MESSAGES_LIMIT = 100

ERROR_MESSAGES = {
    "HOST_OFFLINE": "目标主机当前离线，请确认对方电脑已启动 AnY 并保持联网。",
    "RELAY_UNREACHABLE": "暂时无法通过网络连接到目标主机，请检查主机网络与云中继状态。",
    "SHARING_DISABLED": "目标主机尚未开启本人跨设备会话访问。",
    "TRUST_REQUIRED": "首次访问其他主机上的会话需要在此设备完成一次本人验证。",
    "ACCOUNT_SIGNED_OUT": "云账号登录状态已失效，请重新登录。",
    "ACCESS_REVOKED": "这台设备的访问权限已被撤销。",
    "ROOM_FORBIDDEN": "当前策略不允许从其他设备访问该会话。",
    "ROOM_CHANGED": "会话模式、成员或权限已变化，请核对后再发送。",
    "ROOM_GONE": "该会话已删除或不存在。",
    "CLIENT_TOO_OLD": "目标主机版本较旧，升级后支持本人会话访问，目前仍可手工连接。",
    "SEND_UNCERTAIN": "消息发送结果待确认，请刷新检查后再决定是否重试。",
    "AI_GRANT_REQUIRED": "当前授权仅允许人类发言；调用此主机的 AI 需要在主机上单独允许。",
    "HOST_FROZEN": "目标主机已处于恢复冻结状态，已暂停远程访问。",
}


class WorkspaceAccessError(Exception):
    def __init__(self, status: int, error_code: str, message: str = "", *, extra: dict[str, Any] | None = None):
        self.status = status
        self.error_code = error_code
        self.extra = dict(extra or {})
        super().__init__(message or ERROR_MESSAGES.get(error_code) or error_code)

    def payload(self) -> dict[str, Any]:
        out = {"error": str(self), "error_code": self.error_code}
        out.update(self.extra)
        return out


def _policy_path() -> str:
    return os.path.join(common.LOG_DIR, "workspace_policy.json")


def _sessions_path() -> str:
    return os.path.join(common.LOG_DIR, "workspace_sessions.json")


def _digest(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _default_policy() -> dict[str, Any]:
    return {
        "sharing_mode": "local_only",
        "allow_ai": False,
        "allow_create": False,
        "excluded_projects": [],
        "excluded_rooms": [],
        "private_rooms": [],
        "policy_revision": 1,
        "bound_account": "",
        "account_epoch": 1,
        "consent_configured": False,
        "consented_at": 0,
    }


def _load_policy_locked() -> dict[str, Any]:
    raw = read_json(_policy_path())
    base = _default_policy()
    if isinstance(raw, dict):
        if raw.get("sharing_mode") in SHARING_MODES:
            base["sharing_mode"] = raw["sharing_mode"]
        base["allow_ai"] = bool(raw.get("allow_ai")) and base["sharing_mode"] == "view_post"
        base["allow_create"] = bool(raw.get("allow_create")) and base["sharing_mode"] == "view_post"
        for key in ("excluded_projects", "excluded_rooms", "private_rooms"):
            vals = raw.get(key)
            if isinstance(vals, list):
                base[key] = list(dict.fromkeys(str(v) for v in vals if isinstance(v, str) and v.strip()))
        rev = raw.get("policy_revision")
        if type(rev) is int and rev >= 1:
            base["policy_revision"] = rev
        epoch = raw.get("account_epoch")
        if type(epoch) is int and epoch >= 1:
            base["account_epoch"] = epoch
        base["bound_account"] = str(raw.get("bound_account") or "")
        base["consent_configured"] = bool(raw.get("consent_configured"))
        base["consented_at"] = int(raw.get("consented_at") or 0)
    return base


def _save_policy_locked(policy: dict[str, Any]) -> None:
    os.makedirs(common.LOG_DIR, exist_ok=True)
    write_json(_policy_path(), policy)


def _load_sessions_locked() -> list[dict[str, Any]]:
    raw = read_json(_sessions_path())
    rows = raw.get("sessions") if isinstance(raw, dict) else []
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("id") and row.get("token_hash")]


def _save_sessions_locked(rows: list[dict[str, Any]]) -> None:
    os.makedirs(common.LOG_DIR, exist_ok=True)
    write_json(_sessions_path(), {"sessions": rows})


def _notify_workspace_revoked(identity: str = "") -> None:
    try:
        from .sse_hub import changed
        changed(revoke="workspace", identity=identity)
    except Exception as exc:
        logger.debug("Workspace SSE revoke notification failed: %s", type(exc).__name__)


def host_id() -> str:
    return str(devices.host_identity()["device_id"])


def get_policy() -> dict[str, Any]:
    with LOCK:
        policy = _load_policy_locked()
        active_sessions = list_sessions()
        return {
            **policy,
            "host_id": host_id(),
            "dispatch_frozen": devices.dispatch_frozen(),
            "cloud_signed_in": cloud_account.is_signed_in(),
            "active_sessions": active_sessions,
        }


def list_sessions() -> list[dict[str, Any]]:
    now = time.time()
    with LOCK:
        rows = _load_sessions_locked()
        out = []
        for row in rows:
            if row.get("revoked") or float(row.get("expires_at") or 0) <= now:
                continue
            out.append({
                "id": row["id"],
                "source_installation": row.get("source_installation", ""),
                "source_label": row.get("source_label", "我的设备"),
                "scope": row.get("scope", "view_only"),
                "allow_ai": bool(row.get("allow_ai")),
                "allow_create": bool(row.get("allow_create")),
                "created_at": int(row.get("created_at") or 0),
                "last_seen": int(row.get("last_seen") or 0),
                "expires_at": int(row.get("expires_at") or 0),
            })
        return out


def _revoke_sessions_locked(*, session_id: str = "", source_installation: str = "", all_sessions: bool = False) -> list[str]:
    rows = _load_sessions_locked()
    revoked_ids: list[str] = []
    changed_any = False
    for row in rows:
        if row.get("revoked"):
            continue
        match = (
            all_sessions
            or (session_id and row.get("id") == session_id)
            or (source_installation and row.get("source_installation") == source_installation)
        )
        if match:
            row["revoked"] = True
            revoked_ids.append(str(row["id"]))
            changed_any = True
    if changed_any:
        _save_sessions_locked(rows)
    return revoked_ids


def update_policy(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise WorkspaceAccessError(400, "invalid_request", "无效的策略配置")
    revoke_all = False
    revoked_ids: list[str] = []
    with LOCK:
        policy = _load_policy_locked()
        before = json.dumps(policy, sort_keys=True)
        if "sharing_mode" in data:
            mode = str(data.get("sharing_mode") or "")
            if mode not in SHARING_MODES:
                raise WorkspaceAccessError(400, "invalid_request", "请选择有效的跨设备访问策略")
            if mode != policy["sharing_mode"]:
                policy["sharing_mode"] = mode
                if mode == "local_only":
                    policy["allow_ai"] = False
                    policy["allow_create"] = False
                    revoke_all = True
                elif mode == "view_only":
                    policy["allow_ai"] = False
                    policy["allow_create"] = False
                    revoke_all = True
            policy["consent_configured"] = True
            if mode != "local_only" and not policy.get("consented_at"):
                policy["consented_at"] = int(time.time())
        if "allow_ai" in data:
            if type(data["allow_ai"]) is not bool:
                raise WorkspaceAccessError(400, "invalid_request", "允许调用 AI 必须是开关值")
            new_ai = data["allow_ai"] and policy["sharing_mode"] == "view_post"
            if policy["allow_ai"] and not new_ai:
                revoke_all = True
            policy["allow_ai"] = new_ai
        if "allow_create" in data:
            if type(data["allow_create"]) is not bool:
                raise WorkspaceAccessError(400, "invalid_request", "允许远端新建会话必须是开关值")
            new_create = data["allow_create"] and policy["sharing_mode"] == "view_post"
            if policy["allow_create"] and not new_create:
                revoke_all = True
            policy["allow_create"] = new_create
        for key in ("excluded_projects", "excluded_rooms", "private_rooms"):
            if key in data:
                vals = data.get(key)
                if not isinstance(vals, list) or any(not isinstance(v, str) for v in vals):
                    raise WorkspaceAccessError(400, "invalid_request", f"{key} 必须是 ID 列表")
                cleaned = list(dict.fromkeys(v.strip() for v in vals if v.strip()))
                if set(cleaned) - set(policy[key]):
                    revoke_all = True
                policy[key] = cleaned
        if data.get("consent_configured") is True:
            policy["consent_configured"] = True
            if not policy.get("consented_at"):
                policy["consented_at"] = int(time.time())

        if json.dumps(policy, sort_keys=True) != before:
            policy["policy_revision"] = int(policy.get("policy_revision") or 1) + 1
            _save_policy_locked(policy)

        if data.get("revoke_all") is True or revoke_all:
            revoked_ids = _revoke_sessions_locked(all_sessions=True)
        elif data.get("revoke_session"):
            revoked_ids = _revoke_sessions_locked(session_id=str(data.get("revoke_session")))
        elif data.get("revoke_device"):
            revoked_ids = _revoke_sessions_locked(source_installation=str(data.get("revoke_device")))

    if revoke_all or data.get("revoke_all") is True:
        _notify_workspace_revoked()
    else:
        for sid in revoked_ids:
            _notify_workspace_revoked(sid)

    if cloud_account.is_signed_in():
        sync_host_registration()
    return get_policy()


def set_room_private(room_id: str, private: bool) -> dict[str, Any]:
    rid = str(room_id or "").strip()
    if not rid or R.rooms.get(rid) is None:
        raise WorkspaceAccessError(404, "ROOM_GONE")
    with LOCK:
        policy = _load_policy_locked()
        items = list(policy["private_rooms"])
        changed = False
        if private and rid not in items:
            items.append(rid)
            changed = True
        elif not private and rid in items:
            items.remove(rid)
            changed = True
        if changed:
            policy["private_rooms"] = items
            policy["policy_revision"] = int(policy.get("policy_revision") or 1) + 1
            _save_policy_locked(policy)
            if private:
                _revoke_sessions_locked(all_sessions=True)
    if private:
        _notify_workspace_revoked()
    if cloud_account.is_signed_in():
        sync_host_registration()
    return {"ok": True, "room_id": rid, "private": private, "policy_revision": get_policy()["policy_revision"]}


def on_host_frozen() -> None:
    with LOCK:
        _revoke_sessions_locked(all_sessions=True)
    _notify_workspace_revoked()


def revoke_sessions(*, device_id: str | None = None, reason: str = "manual_revoke") -> int:
    """Revoke all active workspace sessions (or those for one source installation) immediately."""
    with LOCK:
        if device_id:
            revoked = _revoke_sessions_locked(source_installation=device_id)
        else:
            revoked = _revoke_sessions_locked(all_sessions=True)
    if device_id:
        for sid in revoked:
            _notify_workspace_revoked(sid)
    else:
        _notify_workspace_revoked()
    logger.info("Revoked %d workspace sessions (%s)", len(revoked), reason)
    return len(revoked)


def on_account_event(event: str, info: dict[str, Any] | None = None) -> None:
    if event in ("logout", "expired", "revoked"):
        with LOCK:
            policy = _load_policy_locked()
            policy["account_epoch"] = int(policy.get("account_epoch") or 1) + 1
            _save_policy_locked(policy)
            _revoke_sessions_locked(all_sessions=True)
        _notify_workspace_revoked()
    elif event == "login":
        sync_host_registration()


_DIRECT_HTTPS_RESOLVER: Callable[[], str] | None = None


def set_direct_https_resolver(resolver: Callable[[], str] | None) -> None:
    """Register a runtime resolver returning the host's direct HTTPS URL (e.g. Tailscale Serve)."""
    global _DIRECT_HTTPS_RESOLVER
    _DIRECT_HTTPS_RESOLVER = resolver


def _resolve_route_url() -> str:
    test_override = (os.environ.get("ANY_TEST_WORKSPACE_ROUTE_URL") or "").strip().rstrip("/")
    if test_override:
        return test_override
    cfg = network_settings.load()
    mode = str(cfg.get("mode") or "")
    if mode == "local_only":
        return ""
    from . import cloud_relay
    relay_url = (cloud_relay.share_base() or cloud_relay.public_url()).rstrip("/")
    if relay_url:
        return relay_url
    if mode in ("custom_domain", "custom") and cfg.get("custom_base_url"):
        return str(cfg["custom_base_url"]).rstrip("/")
    if mode == "direct" and _DIRECT_HTTPS_RESOLVER is not None:
        try:
            direct_url = str(_DIRECT_HTTPS_RESOLVER() or "").strip().rstrip("/")
            if direct_url.startswith("https://"):
                return direct_url
        except Exception as exc:
            logger.debug("Direct HTTPS route resolver failed: %s", type(exc).__name__)
    return ""


def trigger_sync_async(*, rebind: bool = False, timeout: float = 5.0) -> None:
    """Best-effort asynchronous host registration sync after network/relay changes."""
    if not cloud_account.is_signed_in():
        return

    def _run() -> None:
        try:
            sync_host_registration(rebind=rebind, timeout=timeout)
        except Exception as exc:
            logger.debug("Async workspace host sync skipped: %s", type(exc).__name__)

    common.context_thread(target=_run, daemon=True, name="workspace-host-sync-now").start()


def sync_host_registration(*, offline: bool = False, rebind: bool = False, timeout: float = 5.0) -> tuple[int, dict[str, Any]]:
    # ``rebind`` is kept as a deprecated keyword argument for compatibility; cross-account
    # host_id transfer is intentionally never requested without out-of-band proof (CWE-639).
    _ = rebind
    if not cloud_account.is_signed_in():
        return 401, {"error": "signed_out"}
    hid = host_id()
    if offline:
        return cloud_account.workspace_request("workspace_host_offline", {"host_id": hid}, timeout=timeout)
    with LOCK:
        policy = _load_policy_locked()
        payload: dict[str, Any] = {
            "host_id": hid,
            "sharing_mode": policy["sharing_mode"],
            "allow_ai": policy["allow_ai"],
            "allow_create": policy["allow_create"],
            "policy_revision": policy["policy_revision"],
            "app_version": VERSION,
            "api_revision": API_REVISION,
            "capabilities": {"workspace_sessions": True, "pagination": True, "sse": True},
            "route_url": _resolve_route_url(),
            "lease_seconds": 300,
        }
    status, res = cloud_account.workspace_request("workspace_host_register", payload, timeout=timeout)
    if status == 200 and isinstance(res, dict) and res.get("ok"):
        returned_account = str(res.get("account") or "")
        returned_epoch = res.get("account_epoch")
        returned_rev = res.get("policy_revision")
        switched = False
        with LOCK:
            cur = _load_policy_locked()
            if cur["bound_account"] and returned_account and cur["bound_account"] != returned_account:
                # Account changed on this workspace: stop old sharing and revoke all sessions.
                cur["sharing_mode"] = "local_only"
                cur["allow_ai"] = False
                cur["allow_create"] = False
                cur["consent_configured"] = False
                cur["policy_revision"] = max(int(cur["policy_revision"]), int(returned_rev or 1)) + 1
                switched = True
                _revoke_sessions_locked(all_sessions=True)
            if returned_account:
                cur["bound_account"] = returned_account
            if type(returned_epoch) is int and returned_epoch >= 1:
                cur["account_epoch"] = returned_epoch
            if type(returned_rev) is int and returned_rev >= cur["policy_revision"]:
                cur["policy_revision"] = returned_rev
            _save_policy_locked(cur)
        if switched:
            _notify_workspace_revoked()
            # Push the reset local_only sharing_mode to cloud immediately.
            cloud_account.workspace_request("workspace_host_policy", {
                "host_id": hid,
                "sharing_mode": "local_only",
                "allow_ai": False,
                "allow_create": False,
                "policy_revision": _load_policy_locked()["policy_revision"],
                "route_url": _resolve_route_url(),
            }, timeout=timeout)
    return status, res


def redeem_ticket(ticket: str) -> dict[str, Any]:
    raw = str(ticket or "").strip()
    if len(raw) < 32 or len(raw) > 200:
        raise WorkspaceAccessError(403, "ACCESS_REVOKED")
    if devices.dispatch_frozen():
        raise WorkspaceAccessError(403, "HOST_FROZEN")
    if not cloud_account.is_signed_in():
        raise WorkspaceAccessError(401, "ACCOUNT_SIGNED_OUT")
    with LOCK:
        policy = _load_policy_locked()
        if policy["sharing_mode"] == "local_only":
            raise WorkspaceAccessError(403, "SHARING_DISABLED")
        hid = host_id()
    code, res = cloud_account.workspace_request("workspace_access_redeem", {
        "host_id": hid,
        "ticket": raw,
    }, timeout=8.0)
    if code != 200 or not isinstance(res, dict) or not res.get("ok"):
        err = str((res or {}).get("error") or "ACCESS_REVOKED")
        if err == "signed_out":
            err = "ACCOUNT_SIGNED_OUT"
        elif err == "cloud_unavailable":
            err = "RELAY_UNREACHABLE"
        status = 401 if err == "ACCOUNT_SIGNED_OUT" else 503 if err == "RELAY_UNREACHABLE" else 403
        raise WorkspaceAccessError(status, err)

    with LOCK:
        policy = _load_policy_locked()
        if devices.dispatch_frozen():
            raise WorkspaceAccessError(403, "HOST_FROZEN")
        if policy["sharing_mode"] == "local_only":
            raise WorkspaceAccessError(403, "SHARING_DISABLED")
        if policy["bound_account"] and str(res.get("account") or "") != policy["bound_account"]:
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        if int(res.get("policy_revision") or 0) != int(policy["policy_revision"]):
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        if int(res.get("account_epoch") or 0) != int(policy["account_epoch"]):
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")

        cloud_scope = str(res.get("max_scope") or "view_only")
        effective_scope = "view_only" if (policy["sharing_mode"] == "view_only" or cloud_scope == "view_only") else "view_post"
        effective_ai = bool(policy["allow_ai"]) and bool(res.get("allow_ai")) and effective_scope == "view_post"
        effective_create = bool(policy["allow_create"]) and bool(res.get("allow_create")) and effective_scope == "view_post"

        now = time.time()
        token = "ws_" + secrets.token_urlsafe(32)
        sid = "wsid_" + secrets.token_hex(12)
        record = {
            "id": sid,
            "token_hash": _digest(token),
            "account": str(res.get("account") or ""),
            "source_installation": str(res.get("source_installation") or ""),
            "source_label": str(res.get("source_label") or "我的设备")[:60],
            "scope": effective_scope,
            "allow_ai": effective_ai,
            "allow_create": effective_create,
            "policy_revision": int(policy["policy_revision"]),
            "account_epoch": int(policy["account_epoch"]),
            "created_at": now,
            "last_seen": now,
            "last_cloud_check": now,
            "expires_at": now + SESSION_LEASE_SECONDS,
            "revoked": False,
        }
        rows = [r for r in _load_sessions_locked() if not r.get("revoked") and float(r.get("expires_at") or 0) > now]
        rows.append(record)
        _save_sessions_locked(rows)
        return {
            "ok": True,
            "token": token,
            "session_id": sid,
            "host_id": hid,
            "account": record["account"],
            "scope": effective_scope,
            "allow_ai": effective_ai,
            "allow_create": effective_create,
            "capabilities": {
                "read": True,
                "post": effective_scope == "view_post",
                "ai": effective_ai,
                "create": effective_create,
            },
            "policy_revision": record["policy_revision"],
            "expires_in": SESSION_LEASE_SECONDS,
            "expires_at": int(now + SESSION_LEASE_SECONDS),
        }


def verify_session(token: str, *, require_cloud_check: bool = False) -> dict[str, Any]:
    raw = str(token or "").strip()
    if not raw.startswith("ws_"):
        raise WorkspaceAccessError(401, "ACCESS_REVOKED")
    if devices.dispatch_frozen():
        raise WorkspaceAccessError(403, "HOST_FROZEN")
    if not cloud_account.is_signed_in():
        raise WorkspaceAccessError(401, "ACCOUNT_SIGNED_OUT")
    digest = _digest(raw)
    now = time.time()
    needs_check = False
    with LOCK:
        policy = _load_policy_locked()
        if policy["sharing_mode"] == "local_only":
            raise WorkspaceAccessError(403, "SHARING_DISABLED")
        rows = _load_sessions_locked()
        row = next((r for r in rows if secrets.compare_digest(str(r.get("token_hash") or ""), digest)), None)
        if row is None or row.get("revoked"):
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        if float(row.get("expires_at") or 0) <= now:
            raise WorkspaceAccessError(401, "ACCESS_REVOKED", "访问租约已过期，请重新连接。")
        if int(row.get("policy_revision") or 0) != int(policy["policy_revision"]):
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        if int(row.get("account_epoch") or 0) != int(policy["account_epoch"]):
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        if policy["bound_account"] and row.get("account") != policy["bound_account"]:
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        last_check = float(row.get("last_cloud_check") or 0)
        recheck_interval = float(os.environ.get("ANY_WORKSPACE_RECHECK_SECONDS", str(CLOUD_RECHECK_INTERVAL)))
        needs_check = require_cloud_check and (now - last_check >= recheck_interval)
        snapshot = dict(row)
        # Apply live policy intersection.
        if policy["sharing_mode"] == "view_only":
            snapshot["scope"] = "view_only"
            snapshot["allow_ai"] = False
            snapshot["allow_create"] = False
        else:
            snapshot["allow_ai"] = bool(snapshot.get("allow_ai")) and bool(policy["allow_ai"])
            snapshot["allow_create"] = bool(snapshot.get("allow_create")) and bool(policy["allow_create"])

    if needs_check:
        return _online_check_session(snapshot)
    return snapshot


def _online_check_session(session: dict[str, Any], *, extend_lease: bool = False) -> dict[str, Any]:
    code, res = cloud_account.workspace_request("workspace_session_check", {
        "host_id": host_id(),
        "source_installation": session["source_installation"],
        "policy_revision": session["policy_revision"],
        "account_epoch": session["account_epoch"],
    }, timeout=4.0)
    if code == 503 or (isinstance(res, dict) and res.get("error") == "cloud_unavailable"):
        raise WorkspaceAccessError(503, "RELAY_UNREACHABLE", "无法向云端复核权限，已暂停远程写入。")
    if code != 200 or not isinstance(res, dict) or not res.get("ok"):
        err = str((res or {}).get("error") or "ACCESS_REVOKED")
        if err == "signed_out":
            err = "ACCOUNT_SIGNED_OUT"
        with LOCK:
            _revoke_sessions_locked(session_id=session["id"])
        _notify_workspace_revoked(session["id"])
        raise WorkspaceAccessError(401 if err == "ACCOUNT_SIGNED_OUT" else 403, err)

    now = time.time()
    with LOCK:
        policy = _load_policy_locked()
        rows = _load_sessions_locked()
        target = next((r for r in rows if r.get("id") == session["id"] and not r.get("revoked")), None)
        if target is None:
            raise WorkspaceAccessError(403, "ACCESS_REVOKED")
        target["last_cloud_check"] = now
        target["last_seen"] = now
        if res.get("source_label"):
            target["source_label"] = str(res["source_label"])[:60]
        if extend_lease:
            target["expires_at"] = now + SESSION_LEASE_SECONDS
        _save_sessions_locked(rows)
        updated = dict(target)
        if policy["sharing_mode"] == "view_only":
            updated["scope"] = "view_only"
            updated["allow_ai"] = False
            updated["allow_create"] = False
        else:
            updated["allow_ai"] = bool(updated.get("allow_ai")) and bool(policy["allow_ai"])
            updated["allow_create"] = bool(updated.get("allow_create")) and bool(policy["allow_create"])
        return updated


def renew_session(token: str) -> dict[str, Any]:
    session = verify_session(token, require_cloud_check=False)
    updated = _online_check_session(session, extend_lease=True)
    return {
        "ok": True,
        "session_id": updated["id"],
        "host_id": host_id(),
        "scope": updated["scope"],
        "allow_ai": bool(updated["allow_ai"]),
        "allow_create": bool(updated["allow_create"]),
        "capabilities": {
            "read": True,
            "post": updated["scope"] == "view_post",
            "ai": bool(updated["allow_ai"]),
            "create": bool(updated["allow_create"]),
        },
        "policy_revision": updated["policy_revision"],
        "expires_in": SESSION_LEASE_SECONDS,
        "expires_at": int(updated["expires_at"]),
    }


def logout_session(token: str) -> dict[str, Any]:
    raw = str(token or "").strip()
    if not raw.startswith("ws_"):
        return {"ok": True}
    digest = _digest(raw)
    revoked_id = ""
    with LOCK:
        rows = _load_sessions_locked()
        for row in rows:
            if secrets.compare_digest(str(row.get("token_hash") or ""), digest) and not row.get("revoked"):
                row["revoked"] = True
                revoked_id = str(row["id"])
                _save_sessions_locked(rows)
                break
    if revoked_id:
        _notify_workspace_revoked(revoked_id)
    return {"ok": True}


def _room_project_id(row_or_meta: dict[str, Any]) -> str:
    if row_or_meta.get("project"):
        return str(row_or_meta["project"])
    if row_or_meta.get("standalone"):
        return ""
    wd = row_or_meta.get("workdir") or common.PROJECT
    return projects.legacy_id(wd)


def is_room_visible(room_id: str, project_id: str = "", policy: dict[str, Any] | None = None) -> bool:
    pol = policy if policy is not None else _load_policy_locked()
    if pol["sharing_mode"] == "local_only":
        return False
    if devices.dispatch_frozen():
        return False
    if room_id in pol["private_rooms"] or room_id in pol["excluded_rooms"]:
        return False
    if project_id and project_id in pol["excluded_projects"]:
        return False
    return True


def list_catalog(session: dict[str, Any], *, cursor: str = "", limit: int = 50) -> dict[str, Any]:
    page_size = max(1, min(int(limit or 50), MAX_CATALOG_LIMIT))
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError:
            offset = 0
    with LOCK:
        policy = _load_policy_locked()
    if policy["sharing_mode"] == "local_only":
        raise WorkspaceAccessError(403, "SHARING_DISABLED")

    with R.rooms.lock:
        raw_rows = R.rooms.listing()
        all_projects = projects.listing(raw_rows)
    project_names = {str(p["id"]): str(p.get("name") or p["id"]) for p in all_projects}

    caps = {
        "read": True,
        "post": session["scope"] == "view_post",
        "ai": bool(session.get("allow_ai")),
        "create": bool(session.get("allow_create")),
    }

    visible_rooms: list[dict[str, Any]] = []
    visible_project_ids: set[str] = set()
    for row in raw_rows:
        rid = str(row.get("id") or "")
        pid = _room_project_id(row)
        if not is_room_visible(rid, pid, policy):
            continue
        if pid:
            visible_project_ids.add(pid)
        visible_rooms.append({
            "room_id": rid,
            "project_id": pid,
            "project_name": project_names.get(pid, "") if pid else "",
            "standalone": not pid,
            "title": str(row.get("title") or rid),
            "archived": bool(row.get("archived")),
            "running": list(row.get("running") or []),
            "queued": int(row.get("queued") or 0),
            "last_seq": int(row.get("count") or 0),
            "updated_at": str(row.get("last_time") or row.get("created") or ""),
            "capabilities": dict(caps),
        })

    # Include permitted empty projects (without workdir paths!) only if not excluded.
    visible_projects = []
    for proj in all_projects:
        pid = str(proj["id"])
        if pid in policy["excluded_projects"]:
            continue
        if pid in visible_project_ids or caps["create"]:
            visible_projects.append({
                "project_id": pid,
                "name": str(proj.get("name") or pid),
            })

    page = visible_rooms[offset : offset + page_size]
    next_cursor = str(offset + page_size) if (offset + page_size) < len(visible_rooms) else ""
    return {
        "host_id": host_id(),
        "policy_revision": policy["policy_revision"],
        "scope": session["scope"],
        "capabilities": caps,
        "projects": visible_projects,
        "rooms": page,
        "next_cursor": next_cursor,
    }


def _sanitize_message(msg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": msg["id"],
        "speaker": msg.get("speaker", ""),
        "text": msg.get("text", ""),
        "time": msg.get("time", ""),
    }
    for key in ("recalled", "origin", "to_user", "quiet", "duration", "source_device"):
        if key in msg:
            out[key] = msg[key]
    if out["speaker"] == "系统" and not out.get("recalled") and isinstance(msg.get("text_en"), str):
        out["text_en"] = msg["text_en"]
    if "reply_to" in msg and isinstance(msg["reply_to"], dict):
        out["reply_to"] = {
            "id": msg["reply_to"].get("id"),
            "speaker": msg["reply_to"].get("speaker", ""),
            "text": msg["reply_to"].get("text", ""),
        }
    if "attachments" in msg and isinstance(msg["attachments"], list):
        safe_atts = []
        for att in msg["attachments"]:
            if not isinstance(att, dict):
                continue
            safe_atts.append({
                "name": str(att.get("name") or "附件"),
                "kind": str(att.get("kind") or "file"),
                "size": int(att.get("size") or 0),
            })
        if safe_atts:
            out["attachments"] = safe_atts
    return out


def _get_visible_room(room_id: str) -> Any:
    rid = str(room_id or "").strip()
    r = R.rooms.get(rid)
    if r is None:
        raise WorkspaceAccessError(404, "ROOM_GONE")
    with LOCK:
        policy = _load_policy_locked()
    pid = _room_project_id(r.meta)
    if not is_room_visible(r.id, pid, policy):
        # Hide whether an excluded/private room exists vs forbidden consistently.
        raise WorkspaceAccessError(403, "ROOM_FORBIDDEN")
    return r


def read_messages(
    session: dict[str, Any],
    room_id: str,
    *,
    since: int | None = None,
    before: int | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    r = _get_visible_room(room_id)
    page_size = max(1, min(int(limit or 50), MAX_MESSAGES_LIMIT))
    with r.lock:
        total = len(r.messages)
        if before is not None:
            end = max(0, min(before, total))
            start = max(0, end - page_size)
            slice_msgs = r.messages[start:end]
            has_more = start > 0
            next_before = start if has_more else None
        elif since is not None:
            start = max(0, min(since, total))
            slice_msgs = r.messages[start : start + page_size]
            has_more = (start + len(slice_msgs)) < total
            next_before = None
        else:
            start = max(0, total - page_size)
            slice_msgs = r.messages[start:total]
            has_more = start > 0
            next_before = start if has_more else None
        recalled = sorted(r.recalled)
        running = list(r.state["running"])
        queued = r.queued_count()
        title = r.title()
        participants = list(r.ais)
        mode = r.mode()
        preview_rev = r.meta.get("perm_rev", 0)
        pid = _room_project_id(r.meta)
        archived = is_archived(r.meta.get("status"))
    return {
        "host_id": host_id(),
        "room_id": r.id,
        "project_id": pid,
        "title": title,
        "archived": archived,
        "participants": participants,
        "mode": mode,
        "preview_rev": preview_rev,
        "messages": [_sanitize_message(m) for m in slice_msgs],
        "next": start + len(slice_msgs) if since is not None and before is None else total,
        "has_more": has_more,
        "next_before": next_before,
        "recalled": recalled,
        "running": running,
        "queued": queued,
        "capabilities": {
            "read": True,
            "post": session["scope"] == "view_post" and not archived,
            "ai": bool(session.get("allow_ai")) and not archived,
        },
    }


def send_message(session: dict[str, Any], room_id: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if session["scope"] != "view_post":
        raise WorkspaceAccessError(403, "ROOM_FORBIDDEN", "当前主机策略仅允许查看，不允许发言。")
    r = _get_visible_room(room_id)
    if is_archived(r.meta.get("status")):
        raise WorkspaceAccessError(409, "ROOM_FORBIDDEN", "该会话已归档，无法继续发言。")
    if not isinstance(data, dict):
        return 400, {"error": "无效的消息内容", "error_code": "invalid_request"}
    want_ai = data.get("trigger_ai") is True
    if want_ai and not session.get("allow_ai"):
        raise WorkspaceAccessError(403, "AI_GRANT_REQUIRED")
    text = str(data.get("text") or "").strip()
    if not text:
        return 400, {"error": "消息内容不能为空", "error_code": "invalid_request"}
    request_id = data.get("request_id")
    if request_id is not None and (not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id)):
        return 400, {"error": "无效的发送编号", "error_code": "invalid_request"}

    # Build a clean payload: human message only (no arbitrary host attachments/tool escalations).
    send_payload: dict[str, Any] = {"text": text, "expected_room": room_id}
    for field in ("expected_mode", "preview_rev", "ui_lang"):
        if field in data:
            send_payload[field] = data[field]
    if request_id is not None:
        send_payload["request_id"] = request_id
    if data.get("reply_to") is not None:
        send_payload["reply_to"] = data["reply_to"]
    if want_ai and isinstance(data.get("targets"), list):
        send_payload["targets"] = data["targets"]
    elif not want_ai:
        # Explicitly empty targets prevents auto-dispatch of any AI/tool.
        send_payload["targets"] = []

    source_device = {
        "id": session["source_installation"],
        "label": session.get("source_label") or "我的设备",
    }
    actor_key = "ws:" + session["source_installation"]
    status, resp = r.send_once(
        send_payload,
        device=actor_key,
        allow_ai_dispatch=want_ai,
        source_device=source_device,
    )
    if status != 200:
        return status, resp
    with r.lock:
        seq = len(r.messages)
        mid = resp.get("id")
        if mid is None and r.messages:
            mid = r.messages[-1]["id"]
        msg_obj = next((m for m in reversed(r.messages) if m.get("id") == mid), r.messages[-1] if r.messages else None)
    return 200, {
        "ok": True,
        "id": mid,
        "next": seq,
        "deduplicated": resp.get("deduplicated") is True,
        "host_id": host_id(),
        "room_id": r.id,
        "source_device": source_device,
        "ai_triggered": want_ai,
        "message": _sanitize_message(msg_obj) if isinstance(msg_obj, dict) else None,
    }


def create_room(session: dict[str, Any], data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if session["scope"] != "view_post" or not session.get("allow_create"):
        raise WorkspaceAccessError(403, "ROOM_FORBIDDEN", "当前主机策略未开启远端新建会话。")
    if not isinstance(data, dict):
        return 400, {"error": "无效的请求", "error_code": "invalid_request"}
    if "workdir" in data and data.get("workdir"):
        raise WorkspaceAccessError(403, "ROOM_FORBIDDEN", "禁止从其他设备指定主机工作目录路径。")
    actor = "workspace:" + str(session["source_installation"]) + ":" + str(session.get("account") or "")
    try:
        receipt = creation_receipt(actor, data)
        if data.get("lookup_only") is True:
            if receipt is None:
                raise ValueError("缺少创建编号")
            found = R.rooms.creation_result(receipt, lookup=True)
            if found:
                _get_visible_room(found)
                return 200, {"ok": True, "state": "created", "room_id": found}
            return 200, {"ok": True, "state": "unknown"}
    except ValueError as exc:
        return 400, {"error": str(exc), "error_code": "invalid_request"}
    title = str(data.get("title") or "").strip()[:60]
    if not title:
        return 400, {"error": "请填写会话标题", "error_code": "invalid_request"}
    project_id = str(data.get("project_id") or "").strip()
    with LOCK:
        policy = _load_policy_locked()
    workdir = common.PROJECT
    standalone = not project_id
    if project_id:
        if project_id in policy["excluded_projects"]:
            raise WorkspaceAccessError(403, "ROOM_FORBIDDEN")
        proj = projects.find(project_id)
        if proj is None:
            raise WorkspaceAccessError(404, "ROOM_FORBIDDEN", "找不到已授权的项目。")
        workdir = proj["workdir"]
    try:
        with R.rooms.lock:
            existing = R.rooms.creation_result(receipt)
            if existing:
                r = _get_visible_room(existing)
            else:
                if project_id and projects.find(project_id) != proj:
                    raise WorkspaceAccessError(409, "ROOM_CHANGED")
                r = R.rooms.create(title, "", workdir, project=project_id, standalone=standalone, participants=[],
                                   receipt=receipt, mode="discuss")
    except CreationConflict as exc:
        raise WorkspaceAccessError(409, "ROOM_CHANGED") from exc
    return 200, {
        "ok": True,
        "host_id": host_id(),
        "room_id": r.id,
        "project_id": project_id,
        "title": r.title(),
    }


def start_heartbeat_monitor(stop_event: threading.Event) -> None:
    """Keep cloud workspace host registration fresh while signed in."""
    while not stop_event.is_set():
        try:
            if cloud_account.is_signed_in():
                sync_host_registration(timeout=5.0)
        except Exception as exc:
            logger.debug("Workspace host heartbeat error: %s", type(exc).__name__)
        stop_event.wait(180.0)
