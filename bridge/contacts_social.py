"""Contacts, friends, account-bound directed room invites, and external Agent onboarding/probe."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
import time
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from . import access, cloud_account, common, devices, members, network_settings, registry, workspace_access
from . import room as R
from .common import is_archived, read_json, write_json

logger = logging.getLogger(__name__)
LOCK = threading.RLock()
_REDEEMING_INVITES: set[str] = set()
_DIRECTED_SESSIONS: dict[str, dict[str, Any]] = {}
_DIRECTED_SESSION_TTL = 24 * 3600

STAGE_LABELS = {
    "saved": "已保存",
    "waiting_connect": "等待对方接入",
    "connected": "已连接",
    "auto_receive_active": "自动接收已启动",
    "verified": "测试回复成功",
}


class SocialError(Exception):
    def __init__(self, status: int, error_code: str, message: str = ""):
        self.status = status
        self.error_code = error_code
        super().__init__(message or error_code)

    def payload(self) -> dict[str, Any]:
        return {"error": str(self), "error_code": self.error_code}


def _digest(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _path(name: str) -> str:
    return os.path.join(common.LOG_DIR, name)


def _directed_invites_load() -> list[dict[str, Any]]:
    raw = read_json(_path("directed_invites.json")) or {}
    rows = raw.get("invites") if isinstance(raw, dict) else []
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def _directed_invites_save(rows: list[dict[str, Any]]) -> None:
    os.makedirs(common.LOG_DIR, exist_ok=True)
    write_json(_path("directed_invites.json"), {"invites": rows})


def _probes_load() -> dict[str, dict[str, Any]]:
    raw = read_json(_path("agent_probes.json")) or {}
    return raw if isinstance(raw, dict) else {}


def _probes_save(data: dict[str, dict[str, Any]]) -> None:
    os.makedirs(common.LOG_DIR, exist_ok=True)
    write_json(_path("agent_probes.json"), data)


def account_contact_id(target_account_id: str) -> str:
    """Deterministic single contact seat ID for an account-bound friend (multi-device = 1 seat)."""
    clean = str(target_account_id or "").strip().lower()
    return "acct-" + hashlib.sha256(clean.encode("utf-8")).hexdigest()[:12]


def _social_rpc(
    action: str,
    data: dict[str, Any] | None = None,
    *,
    token_override: str = "",
    session_ref: str | None = None,
) -> dict[str, Any]:
    payload = dict(data or {})
    if session_ref is not None and not token_override:
        payload["session_ref"] = session_ref
    st, res = cloud_account.social_request(action, payload, token_override=token_override)
    if not (200 <= st < 300) or res.get("error"):
        code = str(res.get("error_code") or res.get("error") or "cloud_unavailable")
        messages = {
            "session_changed": "账号已切换，请重新打开好友与邀请。",
            "host_offline": "邀请方主机暂不可达，请让对方打开 AnY 并检查网络共享后重试。",
            "ticket_invalid": "本次验证已失效，请用原邀请码重试。",
            "invite_invalid": "定向邀请码无效。",
            "invalid_handle": "用户名需为 3 到 32 位小写字母、数字或 ._-。",
            "handle_taken": "该用户名已被占用。",
            "request_not_found": "好友申请不存在或已处理。",
            "request_expired": "好友申请已过期。",
            "self_request": "不能添加自己为好友。",
            "forbidden": "当前账号无法操作该记录。",
            "invalid_request": "请检查输入的账号或用户名。",
            "ACCESS_REVOKED": "邀请已撤销或对方已限制接收邀请。",
            "signed_out": "请先登录 AnY 云账号。",
            "cloud_unavailable": "暂时无法连接 AnY 云服务。",
            "account_mismatch": "此定向邀请仅限指定受邀账号使用。",
            "ACCOUNT_MISMATCH": "此定向邀请仅限指定受邀账号使用。",
            "invite_revoked": "该定向邀请已被撤销。",
            "invite_used": "该定向邀请已使用，如需再次加入或添加其他设备请让房主重新邀请。",
            "INVITE_USED": "该定向邀请已使用，如需再次加入或添加其他设备请让房主重新邀请。",
            "invite_expired": "该定向邀请已过期。",
            "blocked": "目标账号已限制接收邀请。",
            "user_not_found": "未找到目标账号。",
            "INVITE_REVOKED": "该定向邀请已被撤销。",
            "INVITE_EXPIRED": "该定向邀请已过期。",
            "rate_limited": "请求过于频繁，请稍后再试。",
        }
        if code not in messages:
            code = str(res.get("error")) if res.get("error") in messages else "cloud_unavailable"
        msg = messages[code]
        raise SocialError(st if 400 <= st < 600 else 503, code, msg)
    return res


# ---------- Cloud Friends / Profile / Lookup ----------

def get_profile(*, expected_session_ref: str | None = None) -> dict[str, Any]:
    return _social_rpc("profile_get", session_ref=expected_session_ref)


def set_profile(data: dict[str, Any], *, expected_session_ref: str | None = None) -> dict[str, Any]:
    clean = {k: v for k, v in data.items() if k != "session_ref"}
    return _social_rpc("profile_set", clean, session_ref=expected_session_ref)


def lookup_user(query: str, *, expected_session_ref: str | None = None) -> dict[str, Any]:
    return _social_rpc("user_lookup", {"query": str(query or "").strip()}, session_ref=expected_session_ref)


def list_friends(*, expected_session_ref: str | None = None) -> dict[str, Any]:
    return _social_rpc("friend_list", session_ref=expected_session_ref)


def friend_action(action: str, data: dict[str, Any], *, expected_session_ref: str | None = None) -> dict[str, Any]:
    allowed = {
        "request": "friend_request_send",
        "accept": "friend_request_accept",
        "reject": "friend_request_reject",
        "withdraw": "friend_request_withdraw",
        "remove": "friend_remove",
        "block": "block_add",
        "unblock": "block_remove",
    }
    rpc_act = allowed.get(action)
    if not rpc_act:
        raise SocialError(400, "invalid_request", "不支持的好友操作")
    clean = {k: v for k, v in data.items() if k != "session_ref"}
    if action in ("remove", "block", "unblock") and not clean.get("account_id") and clean.get("target"):
        clean["account_id"] = clean["target"]
    return _social_rpc(rpc_act, clean, session_ref=expected_session_ref)


# ---------- Account-Bound Directed Room Invites ----------

def _invite_account(expected_session_ref: str | None = None):
    account = cloud_account.account_snapshot()
    if expected_session_ref is not None and account["session_ref"] != expected_session_ref:
        raise SocialError(409, "session_changed", "账号已切换，请重新打开好友与邀请")
    if not account["signed_in"]:
        raise SocialError(401, "ACCOUNT_REQUIRED", "请登录 AnY 账号后使用定向邀请")
    if not account["account_id"]:
        raise SocialError(503, "cloud_unavailable", "暂时无法确认当前账号，请刷新后重试")
    return account


def _check_session(account, expected_session_ref: str | None = None):
    cur_ref = cloud_account.local_status()["session_ref"]
    if cur_ref != account["session_ref"] or (expected_session_ref is not None and cur_ref != expected_session_ref):
        raise SocialError(409, "session_changed", "账号已切换，请重新打开好友与邀请")


def create_directed_invite(
    room_id: str,
    target_account: str,
    *,
    target_label: str = "",
    permissions: dict[str, Any] | None = None,
    expires_days: int = 7,
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    r = R.rooms.get(str(room_id or ""))
    if r is None or is_archived(r.meta.get("status")):
        raise SocialError(400, "ROOM_GONE", "会话不存在或已归档")
    target = str(target_account or "").strip()
    if not target:
        raise SocialError(400, "invalid_request", "请指定受邀好友的账号 ID 或用户名")
    # Resolve handle -> account_id via cloud lookup if needed
    resolved_account = target
    resolved_label = target_label.strip()
    account = _invite_account(expected_session_ref)
    looked = _social_rpc("user_lookup", {"query": target, "session_ref": account["session_ref"]})
    if looked.get("found") and isinstance(looked.get("user"), dict):
        resolved_account = str(looked["user"].get("account_id") or target)
        resolved_label = resolved_label or str(looked["user"].get("display_name") or looked["user"].get("handle") or target)
    elif not cloud_account.is_account_id(target):
        raise SocialError(404, "user_not_found", "未找到目标账号。")

    perms = dict(access.HUMAN_PERMISSIONS)
    if isinstance(permissions, dict):
        for k in ("read", "post", "trigger"):
            if isinstance(permissions.get(k), bool):
                perms[k] = permissions[k]
    days = max(1, min(int(expires_days or 7), 30))
    now = int(time.time())
    inv_id = "dinv_" + secrets.token_hex(12)
    code = inv_id + "." + secrets.token_urlsafe(24)
    hid = workspace_access.host_id()

    c_res = _social_rpc("directed_invite_create", {
        "session_ref": account["session_ref"], "to_account": resolved_account,
        "code": code, "host_id": hid, "room_id": r.id, "room_label": r.title(),
        "scope": perms, "expires_days": days,
    })
    cloud_invite_id = str(c_res.get("invite_id") or "")
    if not c_res.get("ok") or not cloud_invite_id:
        raise SocialError(503, "cloud_unavailable", "云端未确认邀请，请稍后重试")
    _check_session(account, expected_session_ref)
    row = {
        "id": inv_id,
        "cloud_invite_id": cloud_invite_id,
        "from_account": account["account_id"],
        "code_hash": _digest(code),
        "room_id": r.id,
        "room_label": r.title(),
        "to_account": resolved_account,
        "to_label": resolved_label or resolved_account,
        "permissions": perms,
        "created": now,
        "expires": now + days * 86400,
        "revoked": False,
    }
    with LOCK:
        rows = _directed_invites_load()
        rows.append(row)
        _directed_invites_save(rows)
    return {
        "ok": True,
        "id": inv_id,
        "cloud_invite_id": cloud_invite_id,
        "code": code,
        "room_id": r.id,
        "room_title": r.title(),
        "to_account": resolved_account,
        "to_label": row["to_label"],
        "permissions": perms,
        "expires": row["expires"],
    }


def list_directed_invites(*, expected_session_ref: str | None = None) -> dict[str, Any]:
    account = _invite_account(expected_session_ref)
    cloud_data = _social_rpc("directed_invite_list", {"session_ref": account["session_ref"]})
    sent = {r["id"] for r in cloud_data.get("sent", []) if r.get("id")}
    with LOCK:
        rows = _directed_invites_load()
        # Older records lack an issuer. Only a matching cloud sent-list can establish it.
        legacy = [r for r in rows if not r.get("from_account") and r.get("cloud_invite_id") in sent]
        if legacy:
            for row in legacy:
                row["from_account"] = account["account_id"]
            _directed_invites_save(rows)
        local_rows = [
            {k: v for k, v in r.items() if k != "code_hash"}
            for r in rows if r.get("from_account") == account["account_id"]
        ]
    _check_session(account, expected_session_ref)
    return {"ok": True, "local": local_rows, "sent": cloud_data.get("sent", []), "received": cloud_data.get("received", [])}


def revoke_directed_invite(invite_id: str, *, expected_session_ref: str | None = None) -> dict[str, Any]:
    account = _invite_account(expected_session_ref)
    target_id = str(invite_id or "").strip()
    if not target_id:
        raise SocialError(400, "invalid_request", "请指定邀请")
    cloud_id = ""
    with LOCK:
        rows = _directed_invites_load()
        found = False
        for row in rows:
            if (row.get("id") == target_id or row.get("cloud_invite_id") == target_id) and row.get("from_account") == account["account_id"]:
                row["revoked"] = True
                cloud_id = str(row.get("cloud_invite_id") or "")
                found = True
        if found:
            _directed_invites_save(rows)
    if cloud_id:
        _social_rpc("directed_invite_revoke", {"invite_id": cloud_id, "session_ref": account["session_ref"]})
    if not found:
        raise SocialError(404, "invite_not_found", "未找到该定向邀请")
    return {"ok": True, "id": target_id}


def _post_invite_ticket(origin, code, ticket, device_label):
    # The URL comes exclusively from the authenticated cloud gateway, never from the invitation.
    url = origin + "/api/social/invites/redeem"
    body = json.dumps({"code": code, "ticket": ticket, "device_label": device_label[:60]}).encode()
    request = Request(url, body, {"Content-Type": "application/json"}, method="POST")
    try:
        try:
            response = build_opener(cloud_account.NoRedirect).open(request, timeout=16)
        except HTTPError as error:
            response = error
        with response:
            data = json.loads(response.read(65537))
        if not isinstance(data, dict):
            raise ValueError()
        if response.code != 200 or not data.get("ok"):
            if data.get("error_code") in ("INVITE_USED", "INVITE_EXPIRED", "ROOM_GONE", "ACCESS_REVOKED", "ticket_invalid"):
                raise SocialError(response.code, data["error_code"], "邀请已失效或会话不可用，请刷新邀请状态")
            raise ValueError()
        return data
    except (ValueError, OSError) as exc:
        raise SocialError(503, "host_offline", "未收到邀请方确认，请检查对方的网络共享和 AnY 版本") from exc


def _public_directed_session(rec: dict[str, Any]) -> dict[str, Any]:
    from urllib.parse import urlsplit
    parsed = urlsplit(str(rec.get("origin") or ""))
    host_label = parsed.netloc or str(rec.get("origin") or "")
    contact_raw = rec.get("contact")
    contact: dict[str, Any] = contact_raw if isinstance(contact_raw, dict) else {}
    return {
        "id": rec["id"],
        "origin_host": host_label,
        "room_id": rec["room"],
        "room_title": rec.get("room_title") or rec["room"],
        "contact_id": str(contact.get("id") or ""),
        "contact_label": str(contact.get("label") or ""),
        "account_id": rec["account_id"],
        "account_prefix": str(rec["account_id"] or "")[:8],
        "permissions": dict(rec.get("permissions") or {}),
        "created_at": rec["created_at"],
    }


def clear_directed_sessions(account_id: str = "") -> None:
    """Drop in-memory directed invite room credentials on logout, expiry, revocation, or account switch."""
    with LOCK:
        if not account_id:
            _DIRECTED_SESSIONS.clear()
            return
        for sid in [k for k, v in _DIRECTED_SESSIONS.items() if v.get("account_id") == account_id]:
            _DIRECTED_SESSIONS.pop(sid, None)


def _store_directed_session(joined: dict[str, Any], origin: str, account: dict[str, Any]) -> dict[str, Any]:
    now = int(time.time())
    sid = "dsess_" + secrets.token_urlsafe(18)
    rec = {
        "id": sid,
        "origin": origin,
        "room": str(joined["room"]),
        "room_title": str(joined.get("room_title") or joined["room"]),
        "contact": dict(joined.get("contact") or {}),
        "permissions": dict(joined.get("permissions") or {}),
        "key": str(joined["key"]),
        "account_id": str(account["account_id"]),
        "session_ref": str(account["session_ref"]),
        "created_at": now,
    }
    with LOCK:
        # Prune expired sessions
        for k in [key for key, val in _DIRECTED_SESSIONS.items() if now - int(val.get("created_at") or 0) > _DIRECTED_SESSION_TTL]:
            _DIRECTED_SESSIONS.pop(k, None)
        _DIRECTED_SESSIONS[sid] = rec
    return _public_directed_session(rec)


def _get_directed_session(session_id: str, expected_session_ref: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    account = _invite_account(expected_session_ref)
    sid = str(session_id or "").strip()
    with LOCK:
        rec = _DIRECTED_SESSIONS.get(sid)
        if not rec:
            raise SocialError(404, "SESSION_NOT_FOUND", "该远端会话已关闭或过期，请重新加入或返回本机。")
        if int(time.time()) - int(rec.get("created_at") or 0) > _DIRECTED_SESSION_TTL:
            _DIRECTED_SESSIONS.pop(sid, None)
            raise SocialError(410, "SESSION_EXPIRED", "该远端会话临时访问已过期。")
        if rec["account_id"] != account["account_id"] or rec["session_ref"] != account["session_ref"]:
            raise SocialError(403, "ACCOUNT_MISMATCH", "登录账号已变更，无法继续访问原账号的远端会话。")
        return dict(rec), account


def list_directed_sessions(*, expected_session_ref: str | None = None) -> dict[str, Any]:
    account = _invite_account(expected_session_ref)
    now = int(time.time())
    with LOCK:
        items = [
            _public_directed_session(rec)
            for rec in _DIRECTED_SESSIONS.values()
            if rec["account_id"] == account["account_id"]
            and rec["session_ref"] == account["session_ref"]
            and now - int(rec.get("created_at") or 0) <= _DIRECTED_SESSION_TTL
        ]
    return {"ok": True, "sessions": items}


def _directed_remote_req(rec: dict[str, Any], method: str, path_and_query: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    # Origin and room come strictly from the verified backend session record — never from client input.
    url = str(rec["origin"]).rstrip("/") + path_and_query
    raw_body = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": "Bearer " + str(rec["key"])}
    if raw_body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=raw_body, headers=headers, method=method)
    try:
        try:
            response = build_opener(cloud_account.NoRedirect).open(req, timeout=16)
        except HTTPError as err:
            response = err
        with response:
            status_code = response.code
            raw = response.read(256 * 1024 + 1)
        if len(raw) > 256 * 1024:
            raise ValueError("response too large")
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("invalid json")
        return status_code, data
    except (ValueError, OSError) as exc:
        raise SocialError(503, "host_offline", "暂时无法连接邀请方主机，请确认对方 AnY 在线且共享未关闭。") from exc


def read_directed_session_messages(
    session_id: str,
    *,
    since: int = 0,
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote
    rec, account = _get_directed_session(session_id, expected_session_ref)
    since_n = max(0, int(since or 0))
    status_code, data = _directed_remote_req(
        rec,
        "GET",
        f"/api/external/messages?room={quote(rec['room'], safe='')}&since={since_n}",
    )
    _check_session(account, expected_session_ref)
    if status_code in (401, 403, 404):
        with LOCK:
            _DIRECTED_SESSIONS.pop(rec["id"], None)
        code = "ACCESS_REVOKED" if status_code in (401, 403) else "ROOM_GONE"
        msg = "你在该远端会话的权限已被撤销或已被移出。" if code == "ACCESS_REVOKED" else "远端会话已不存在或已归档。"
        raise SocialError(status_code, code, msg)
    if status_code != 200:
        raise SocialError(503, "host_offline", "邀请方主机返回异常，请稍后刷新重试。")
    raw_perms = data.get("permissions")
    perms: dict[str, Any] = dict(raw_perms) if isinstance(raw_perms, dict) else dict(rec.get("permissions") or {})
    with LOCK:
        live = _DIRECTED_SESSIONS.get(rec["id"])
        if live and live["session_ref"] == account["session_ref"]:
            live["permissions"] = dict(perms)
            rec = dict(live)
    return {
        "ok": True,
        "session": _public_directed_session(rec),
        "messages": data.get("messages") if isinstance(data.get("messages"), list) else [],
        "next": int(data.get("next") or 0),
        "self": str(data.get("self") or (rec.get("contact") or {}).get("id") or ""),
        "permissions": dict(perms),
    }


def send_directed_session_message(
    session_id: str,
    text: str,
    *,
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    rec, account = _get_directed_session(session_id, expected_session_ref)
    clean_text = str(text or "").strip()
    if not clean_text:
        raise SocialError(400, "invalid_request", "请输入消息内容。")
    if not (rec.get("permissions") or {}).get("post"):
        raise SocialError(403, "READ_ONLY", "你在该远端会话为只读成员，不能发言。")
    status_code, data = _directed_remote_req(
        rec,
        "POST",
        "/api/post",
        {"room": rec["room"], "text": clean_text},
    )
    _check_session(account, expected_session_ref)
    if status_code in (401, 403):
        with LOCK:
            _DIRECTED_SESSIONS.pop(rec["id"], None)
        raise SocialError(status_code, "ACCESS_REVOKED", "你在该远端会话的发言权限已被撤销或已被移出。")
    if status_code == 404:
        with LOCK:
            _DIRECTED_SESSIONS.pop(rec["id"], None)
        raise SocialError(404, "ROOM_GONE", "远端会话已不存在或已归档。")
    if status_code != 200 or not data.get("ok"):
        raise SocialError(status_code if 400 <= status_code < 600 else 503, "SEND_FAILED", str(data.get("error") or "发送失败，请稍后重试。"))
    return {
        "ok": True,
        "session_id": rec["id"],
        "room": rec["room"],
        "dispatch_errors": data.get("dispatch_errors") or [],
    }


def leave_directed_session(session_id: str, *, expected_session_ref: str | None = None) -> dict[str, Any]:
    rec, _ = _get_directed_session(session_id, expected_session_ref)
    with LOCK:
        _DIRECTED_SESSIONS.pop(rec["id"], None)
    return {"ok": True, "id": rec["id"]}


def join_directed_invite(
    code,
    device_label="",
    *,
    expected_session_ref: str | None = None,
    expose_key: bool = True,
):
    account = _invite_account(expected_session_ref)
    if not code.strip():
        raise SocialError(400, "INVITE_INVALID", "请输入定向邀请码")
    prepared = _social_rpc("directed_invite_prepare", {"code": code.strip(), "session_ref": account["session_ref"]})
    try:
        origin = network_settings.clean_base_url(prepared.get("origin"))
    except network_settings.NetworkSettingsError:
        origin = ""
    if not origin.startswith("https://") or not prepared.get("ticket"):
        raise SocialError(503, "host_offline", "暂时无法连接邀请方主机")
    _check_session(account, expected_session_ref)
    joined = _post_invite_ticket(origin, code.strip(), prepared["ticket"], device_label)
    _check_session(account, expected_session_ref)
    if not joined.get("key") or not joined.get("room") or (joined.get("contact") or {}).get("account_id") != account["account_id"]:
        raise SocialError(409, "ACCOUNT_MISMATCH", "无法确认受邀账号")
    public_session = _store_directed_session(joined, origin, account)
    if expose_key:
        return {**joined, "origin": origin, "directed_session": public_session}
    # Browser-facing response: NEVER return raw contact key or arbitrary origin URL to frontend.
    return {
        "ok": True,
        "directed_session": public_session,
        "room": joined["room"],
        "room_title": public_session["room_title"],
        "contact": joined.get("contact"),
        "permissions": public_session["permissions"],
    }


def redeem_directed_invite(
    code: str,
    *,
    caller_cloud_token: str = "",
    ticket: str = "",
    device_label: str = "",
) -> dict[str, Any]:
    """Redeem an account-bound directed invite. Strictly binds to target account (never anonymous guest)."""
    raw_code = str(code or "").strip()
    if not raw_code:
        raise SocialError(400, "INVITE_INVALID", "定向邀请码无效")
    if not caller_cloud_token and not ticket:
        raise SocialError(401, "ACCOUNT_REQUIRED", "定向好友邀请必须登录受邀者的 AnY 云账号后兑换，不允许匿名访客使用。")
    digest = _digest(raw_code)
    with LOCK:
        rows = _directed_invites_load()
        inv = next((r for r in rows if secrets.compare_digest(str(r.get("code_hash") or ""), digest)), None)
        if inv is None:
            raise SocialError(404, "INVITE_INVALID", "定向邀请无效")
        if inv.get("revoked"):
            raise SocialError(403, "ACCESS_REVOKED", "该定向邀请已被撤销")
        if inv.get("redeemed_at"):
            raise SocialError(409, "INVITE_USED", "该定向邀请已使用，如需再次加入或添加其他设备请让房主重新邀请")
        if int(inv.get("expires") or 0) <= time.time():
            raise SocialError(410, "INVITE_EXPIRED", "该定向邀请已过期")
        inv_id = str(inv["id"])
        if inv_id in _REDEEMING_INVITES:
            raise SocialError(409, "INVITE_USED", "该定向邀请正在兑换中，请勿重复提交")
        _REDEEMING_INVITES.add(inv_id)
        inv = dict(inv)

    try:
        r = R.rooms.get(str(inv["room_id"]))
        if r is None or is_archived(r.meta.get("status")):
            raise SocialError(404, "ROOM_GONE", "目标会话不存在或已归档")
        account = _invite_account()
        if inv.get("from_account") and inv["from_account"] != account["account_id"]:
            raise SocialError(403, "ACCOUNT_MISMATCH", "签发邀请的账号已切换")
        if ticket:
            verified = _social_rpc("directed_invite_claim", {
                "code": raw_code, "ticket": ticket, "host_id": workspace_access.host_id(),
                "invite_id": inv["cloud_invite_id"], "session_ref": account["session_ref"],
            })
        else:
            verified = _social_rpc("directed_invite_redeem", {"code": raw_code}, token_override=caller_cloud_token)
        _check_session(account)
        caller_account = str(verified.get("to_account") or "").strip()
        if (not caller_account or caller_account.lower() != str(inv["to_account"]).strip().lower()
                or verified.get("invite_id") != inv.get("cloud_invite_id")
                or verified.get("from_account") != account["account_id"]):
            raise SocialError(403, "ACCOUNT_MISMATCH", "当前登录账号与定向受邀账号不一致")

        # Mark single-use invite consumed locally immediately after cloud verification succeeds
        with LOCK:
            rows = _directed_invites_load()
            for row in rows:
                if row.get("id") == inv_id:
                    if row.get("revoked"):
                        raise SocialError(403, "ACCESS_REVOKED", "该定向邀请已被撤销")
                    if row.get("redeemed_at"):
                        raise SocialError(409, "INVITE_USED", "该定向邀请已使用，如需再次加入或添加其他设备请让房主重新邀请")
                    row["redeemed_at"] = int(time.time())
                    row["redeemed_by"] = caller_account
                    break
            _directed_invites_save(rows)
    finally:
        with LOCK:
            _REDEEMING_INVITES.discard(inv_id)

    # Deterministic single seat per account_id (multi-device = 1 seat; NEVER merged with guest-* or person-*)
    cid = account_contact_id(caller_account)
    display_label = (
        str(verified.get("display_name") or "").strip()
        or str(verified.get("handle") or "").strip()
        or str(inv.get("to_label") or caller_account)
    )
    existing = registry.get(cid)
    if existing is None:
        spec = {
            "id": cid,
            "label": display_label[:40],
            "kind": "user",
            "driver": "external",
            "enabled": True,
            "identity_kind": "account_contact",
            "account_id": caller_account,
            "account_handle": str(verified.get("handle") or ""),
        }
        ok, err = registry.save_agent(spec)
        if not ok:
            raise SocialError(500, "save_failed", err or "无法保存账号联系人")
    else:
        updated = {
            "id": cid,
            "label": existing.get("label") or display_label[:40],
            "kind": "user",
            "driver": "external",
            "enabled": True,
            "identity_kind": "account_contact",
            "account_id": caller_account,
            "account_handle": str(verified.get("handle") or existing.get("account_handle") or ""),
        }
        ok, err = registry.save_agent(updated)
        if not ok:
            raise SocialError(500, "save_failed", err or "无法更新账号联系人")

    invite_perms = dict(inv.get("permissions") or access.HUMAN_PERMISSIONS)
    with r.lock:
        if cid in r.ais:
            # Preserve existing room permissions so redeeming a newer/secondary invite never reverses
            # owner permission reductions made in the room.
            effective_perms = access.permissions(r, cid)
        else:
            effective_perms = invite_perms
            ids = list(r.ais) + [cid]
            all_perms = {a: access.permissions(r, a) for a in r.ais}
            all_perms[cid] = effective_perms
            ok, msg = r.set_members(ids, all_perms)
            if not ok:
                raise SocialError(409, "ROOM_FORBIDDEN", f"无法加入会话：{msg}")

    device_key = access.issue_account_contact_key(cid, device_label=device_label)
    return {
        "ok": True,
        "contact": {
            "id": cid,
            "label": (registry.get(cid) or {}).get("label") or display_label,
            "identity_kind": "account_contact",
            "account_id": caller_account,
        },
        "room": r.id,
        "room_title": r.title(),
        "permissions": effective_perms,
        "key": device_key,
    }


# ---------- External Agent Real Onboarding & Loopback Probe ----------

def _identity_kind_of(spec: dict[str, Any]) -> str:
    if spec.get("identity_kind") in ("account_contact", "guest", "external_agent", "manual_contact"):
        return str(spec["identity_kind"])
    cid = str(spec.get("id") or "")
    if spec.get("account_id") or cid.startswith("acct-"):
        return "account_contact"
    if cid.startswith("guest-"):
        return "guest"
    if spec.get("driver") == "external" and spec.get("kind") != "user":
        return "external_agent"
    if spec.get("driver") == "external" and spec.get("kind") == "user":
        return "manual_contact"
    return "local_agent"


def _compute_agent_stage(cid: str, spec: dict[str, Any], probes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    from . import connections
    worker_binding = devices.worker_binding(cid)
    has_key = bool(members.current_digest(cid))
    workers_list = [w for w in devices.worker_devices() if cid in (w.get("agents") or [])]
    broker_status = members.broker.status(cid)
    conn_status = connections.status(cid)
    standby_live = bool(broker_status.get("standby"))
    worker_live = bool(broker_status.get("automatic"))
    recent_conn = bool(conn_status.get("state") == "connected" or conn_status.get("mcp_recent"))
    auto_receive = standby_live or worker_live
    probe = probes.get(cid) if isinstance(probes.get(cid), dict) else None
    probe_ok = bool(probe and probe.get("verified") and auto_receive)

    if probe_ok:
        stage = "verified"
    elif auto_receive:
        stage = "auto_receive_active"
    elif recent_conn:
        stage = "connected"
    elif worker_binding or has_key:
        stage = "waiting_connect"
    else:
        stage = "saved"

    wid = (worker_binding.get("id") if isinstance(worker_binding, dict) else "") or (workers_list[0]["id"] if workers_list else "")
    return {
        "id": cid,
        "label": spec.get("label") or cid,
        "kind": spec.get("kind") or "agent",
        "driver": spec.get("driver") or "",
        "enabled": bool(spec.get("enabled", True)),
        "identity_kind": _identity_kind_of(spec),
        "identity_badge": {
            "account_contact": "账号联系人",
            "guest": "访客",
            "external_agent": "外部 Agent",
            "manual_contact": "手工联系人",
            "local_agent": "本机 Agent",
        }.get(_identity_kind_of(spec), ""),
        "account_id": spec.get("account_id") or "",
        "account_handle": spec.get("account_handle") or "",
        "stage": stage,
        "stage_label": STAGE_LABELS[stage],
        "has_credential": bool(worker_binding or has_key),
        "worker_id": wid,
        "online": worker_live,
        "recent_connected": recent_conn,
        "auto_receive": auto_receive,
        "broker_label": broker_status.get("label") or "",
        "last_probe": probe,
        "historical_verified": bool(probe and probe.get("verified") and not auto_receive),
    }


def contact_status_list() -> dict[str, Any]:
    probes = _probes_load()
    rows = []
    for spec in (registry.catalog().get("agents") or []):
        cid = str(spec.get("id") or "")
        if not cid:
            continue
        if spec.get("driver") == "external" or spec.get("identity_kind") in ("account_contact", "guest"):
            rows.append(_compute_agent_stage(cid, spec, probes))
    return {"ok": True, "contacts": rows}


def onboard_external_agent(
    label_or_id: str,
    *,
    room_id: str = "",
    base_url: str = "",
) -> dict[str, Any]:
    raw = str(label_or_id or "").strip()
    if not raw:
        raise SocialError(400, "invalid_request", "请填写外部 Agent 名称或 ID")
    try:
        origin, _ = network_settings.sharing_origin(base_url)
    except network_settings.NetworkSettingsError as exc:
        raise SocialError(exc.code, "SHARE_UNAVAILABLE", str(exc)) from exc
    spec = registry.get(raw)
    if spec is None:
        cid = "harness-" + secrets.token_hex(6)
        spec = {
            "id": cid,
            "label": raw[:40],
            "kind": "agent",
            "driver": "external",
            "enabled": True,
            "identity_kind": "external_agent",
        }
        ok, err = registry.save_agent(spec)
        if not ok:
            raise SocialError(500, "save_failed", err or "无法创建外部 Agent 联系人")
    else:
        cid = str(spec["id"])
        if spec.get("driver") != "external" or spec.get("kind") == "user":
            raise SocialError(400, "invalid_request", "该联系人不是外部 Agent")

    # Release previous worker binding cleanly before creating a fresh worker credential
    old_worker = devices.worker_binding(cid)
    if isinstance(old_worker, dict) and old_worker.get("id"):
        devices.revoke_worker_device(old_worker["id"])
    worker = devices.create_worker_device(f"{spec.get('label') or cid} 执行端", [cid])
    if room_id:
        r = R.rooms.get(room_id)
        if r is not None and not is_archived(r.meta.get("status")):
            with r.lock:
                if cid not in r.ais:
                    ids = list(r.ais) + [cid]
                    all_perms = {a: access.permissions(r, a) for a in r.ais}
                    all_perms[cid] = dict(access.PERMISSIONS)
                    r.set_members(ids, all_perms)

    net = network_settings.snapshot()
    host_base = (origin or net.get("preferred_public_base") or net.get("tailscale_serve_url")
                 or net.get("tailscale_url") or net.get("lan_url") or "http://127.0.0.1:8765").rstrip("/")
    worker_token = worker["token"]
    command = f"any member --server {host_base} --token {worker_token} --mount {cid} --workdir ."
    return {
        "ok": True,
        "id": cid,
        "label": spec.get("label") or cid,
        "stage": "waiting_connect",
        "stage_label": STAGE_LABELS["waiting_connect"],
        "worker_id": worker["id"],
        "token": worker_token,
        "host_base": host_base,
        "command": command,
        "room_id": room_id,
    }


def probe_external_agent(agent_id: str, *, room_id: str = "", timeout: float = 8.0,
                         english: bool = False) -> dict[str, Any]:
    """Send a real no-model loopback probe to an external Agent via members.broker and wait for its actual reply."""
    cid = str(agent_id or "").strip()
    spec = registry.get(cid)
    if not spec or spec.get("driver") != "external" or spec.get("kind") == "user":
        raise SocialError(404, "not_found", "未找到该外部 Agent 联系人")

    probes = _probes_load()
    status_before = _compute_agent_stage(cid, spec, probes)
    if not status_before["online"]:
        return {
            "ok": False,
            "verified": False,
            "id": cid,
            "stage": status_before["stage"],
            "stage_label": status_before["stage_label"],
            "error": "外部 Agent 尚未连接或自动接收未启动，请先在对方设备运行接入命令。",
            "error_en": "The agent is not listening. Start it on the other device and try again.",
        }

    # Resolve target room containing this Agent (required by members.broker.call)
    target_room = R.rooms.get(room_id) if room_id else None
    if target_room is None:
        for row in R.rooms.listing():
            if cid in (row.get("participants") or []) and not row.get("archived"):
                target_room = R.rooms.get(str(row["id"]))
                if target_room is not None:
                    break
    if target_room is None:
        return {
            "ok": False,
            "verified": False,
            "id": cid,
            "stage": status_before["stage"],
            "stage_label": status_before["stage_label"],
            "error": "请先将此外部 Agent 加入至少一个会话，再执行连通性探针（或传入 room_id）。",
            "error_en": "Add the agent to a session before testing its reply.",
        }

    nonce = secrets.token_hex(6)
    instruction = (f"Reply with a short confirmation that includes {nonce}."
                   if english else f"请直接回复包含 {nonce} 的确认文本以验证连通性。")
    prompt = f"[AnY-LOOPBACK-PROBE:{nonce}] {instruction}"
    t0 = time.monotonic()
    result_box: dict[str, Any] = {}

    def _run_probe():
        try:
            ok, reply, _sess, _ev = members.broker.call(cid, prompt, None, "discuss", target_room, english=english)
            result_box["ok"] = bool(ok)
            result_box["reply"] = str(reply or "")
        except Exception as exc:
            result_box["ok"] = False
            result_box["error"] = str(exc)

    wait_s = max(2.0, min(float(timeout or 8.0), 30.0))
    th = threading.Thread(target=_run_probe, daemon=True)
    th.start()
    th.join(timeout=wait_s)
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    if th.is_alive():
        # Cancel timed-out queued/claimed probe tasks for this member on this room
        with members.broker.condition:
            for t in list(members.broker.tasks.values()):
                if t.get("member") == cid and t.get("room") == target_room.id and t.get("state") in ("queued", "claimed"):
                    members.broker._state(t, "cancelled", "连通性探针超时")
        return {
            "ok": False,
            "verified": False,
            "id": cid,
            "stage": status_before["stage"],
            "stage_label": status_before["stage_label"],
            "latency_ms": elapsed_ms,
            "error": "在超时时间内未收到外部 Agent 回复，请检查对方设备连接状态。",
            "error_en": "The agent did not reply in time. Check the connection on the other device.",
        }

    if result_box.get("ok") and result_box.get("reply", "").strip():
        rec = {
            "verified": True,
            "nonce": nonce,
            "reply_preview": result_box["reply"][:120],
            "latency_ms": elapsed_ms,
            "verified_at": int(time.time()),
        }
        with LOCK:
            probes = _probes_load()
            probes[cid] = rec
            _probes_save(probes)
        return {
            "ok": True,
            "verified": True,
            "id": cid,
            "stage": "verified",
            "stage_label": STAGE_LABELS["verified"],
            "latency_ms": elapsed_ms,
            "reply": result_box["reply"],
        }

    return {
        "ok": False,
        "verified": False,
        "id": cid,
        "stage": status_before["stage"],
        "stage_label": status_before["stage_label"],
        "latency_ms": elapsed_ms,
        "error": result_box.get("error") or result_box.get("reply") or "探针未收到有效回复。",
        "error_en": "The agent did not return a valid reply. Check that it is still listening and try again.",
    }


def revoke_external_agent(agent_id: str) -> dict[str, Any]:
    cid = str(agent_id or "").strip()
    spec = registry.get(cid)
    if not spec:
        raise SocialError(404, "not_found", "未找到该联系人")
    account = cloud_account.local_status()
    revoked_workers = []
    for w in devices.worker_devices():
        if cid in (w.get("agents") or []):
            devices.revoke_worker_device(w["id"])
            revoked_workers.append(w["id"])
    with LOCK:
        probes = _probes_load()
        if cid in probes:
            probes.pop(cid, None)
            _probes_save(probes)
        target_account = str(spec.get("account_id") or "").strip().lower()
        cloud_ids_to_revoke: list[str] = []
        if target_account:
            rows = _directed_invites_load()
            changed = False
            for row in rows:
                if (row.get("from_account") == account["account_id"] and
                        str(row.get("to_account") or "").strip().lower() == target_account and not row.get("revoked")):
                    row["revoked"] = True
                    changed = True
                    if row.get("cloud_invite_id"):
                        cloud_ids_to_revoke.append(str(row["cloud_invite_id"]))
            if changed:
                _directed_invites_save(rows)
    if cloud_ids_to_revoke and account["signed_in"]:
        for ciid in cloud_ids_to_revoke:
            try:
                _social_rpc("directed_invite_revoke", {"invite_id": ciid, "session_ref": account["session_ref"]})
            except SocialError as err:
                logger.debug("Cloud directed invite revoke skipped on contact revoke: %s", err)
    try:
        access.credential(cid, revoke=True)
    except ValueError:
        pass  # Expected: contact may already be disabled or have no legacy contact key
    with members.broker.condition:
        for slot in [s for s in list(members.broker.workers) if s == cid or (isinstance(s, tuple) and s[0] == cid)]:
            members.broker.workers.pop(slot, None)
        members.broker.condition.notify_all()
    return {
        "ok": True,
        "id": cid,
        "revoked_workers": revoked_workers,
        "stage": "saved",
        "stage_label": STAGE_LABELS["saved"],
    }
