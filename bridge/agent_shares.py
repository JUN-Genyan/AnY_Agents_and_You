"""Cross-account Agent sharing grants, 3-stage approval workflow, quotas, revocation and audit."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable

from . import access, cloud_account, common, devices, isolated_runner, network_settings, registry, workspace_access
from . import room as R
from .common import get_logger, is_archived, read_json, write_json

logger = get_logger(__name__)
LOCK = threading.RLock()

SHARE_PRESETS: dict[str, dict[str, Any]] = {
    "qa_only": {
        "label": "仅纯会话问答",
        "caps": {
            "qa": True,
            "read_refs": False,
            "propose_patch": False,
            "allow_handoff": False,
            "auto_deliver_qa": True,
            "require_review_refs": True,
            "require_review_patch": True,
        },
    },
    "qa_and_approve": {
        "label": "纯会话问答 + 按次审批读资料/出补丁",
        "caps": {
            "qa": True,
            "read_refs": True,
            "propose_patch": True,
            "allow_handoff": False,
            "auto_deliver_qa": True,
            "require_review_refs": True,
            "require_review_patch": True,
        },
    },
}

TASK_PENDING_TTL = 24 * 3600
_active_cancels: dict[str, threading.Event] = {}
_share_locks: dict[str, threading.Lock] = {}
_executor_override: Callable[[dict[str, Any]], dict[str, Any]] | None = None


class ShareError(Exception):
    def __init__(self, status: int, error_code: str, message: str = "", extra: dict[str, Any] | None = None):
        self.status = status
        self.error_code = error_code
        self.extra = dict(extra or {})
        super().__init__(message or error_code)

    def payload(self) -> dict[str, Any]:
        return {"error": str(self), "error_code": self.error_code, **self.extra}


def set_executor_override(fn: Callable[[dict[str, Any]], dict[str, Any]] | None) -> None:
    """Test hook for deterministic isolated execution without spawning external CLIs."""
    global _executor_override
    _executor_override = fn


def _path(name: str) -> str:
    return os.path.join(common.LOG_DIR, name)


def _digest(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _load_list(name: str, key: str) -> list[dict[str, Any]]:
    raw = read_json(_path(name)) or {}
    rows = raw.get(key) if isinstance(raw, dict) else []
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def _save_list(name: str, key: str, rows: list[dict[str, Any]]) -> None:
    os.makedirs(common.LOG_DIR, exist_ok=True)
    write_json(_path(name), {key: rows})


def _append_audit(entry: dict[str, Any]) -> None:
    os.makedirs(common.LOG_DIR, exist_ok=True)
    row = {"ts": int(time.time()), "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), **entry}
    try:
        with open(_path("agent_share_audit.jsonl"), "a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.debug("Share audit write skipped: %s", exc)


def list_audit(limit: int = 50, *, expected_session_ref: str | None = None) -> list[dict[str, Any]]:
    account = _snapshot(expected_session_ref)
    path = _path("agent_share_audit.jsonl")
    if not os.path.isfile(path):
        _check_session(account, expected_session_ref)
        return []
    rows: list[dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        rows.append(obj)
                except ValueError:
                    continue
    except OSError:
        return []
    visible = list_shares(expected_session_ref=account["session_ref"])
    ids = {r["id"] for r in visible["issued"] + visible["received"]}
    rows = [r for r in rows if r.get("share_id") in ids]
    return rows[-max(1, min(int(limit or 50), 200)) :][::-1]


def _share_lock(share_id: str) -> threading.Lock:
    with LOCK:
        lk = _share_locks.get(share_id)
        if lk is None:
            lk = _share_locks[share_id] = threading.Lock()
        return lk


def _public_share(row: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    out = {k: v for k, v in row.items() if k not in ("token_hash", "share_token", "owner_route_url")}
    out["expired"] = bool(row.get("expires_at") and float(row["expires_at"]) <= now)
    out["active"] = not row.get("revoked") and not out["expired"]
    usage = row.get("daily_usage") or {}
    out["today_used"] = int(usage.get("count") or 0) if usage.get("date") == _today_str() else 0
    return out


def _resolve_owner_route_url() -> str:
    env_override = (os.environ.get("ANY_TEST_SHARE_ROUTE_URL") or "").strip().rstrip("/")
    if env_override:
        return env_override
    route = workspace_access._resolve_route_url()
    if route:
        return route
    net = network_settings.snapshot()
    return str(
        net.get("preferred_public_base")
        or net.get("tailscale_serve_url")
        or net.get("tailscale_url")
        or net.get("lan_url")
        or ""
    ).rstrip("/")


def _share_contact_id(share_id: str) -> str:
    return "share-" + hashlib.sha256(share_id.encode("utf-8")).hexdigest()[:10]


def _visible(row, account, field="owner_account"):
    if not row.get("cloud_share_id"):
        return row.get("local_only") is True and not account["signed_in"]
    return bool(account["account_id"] and row.get(field) == account["account_id"])


def _check_response(status, result, share_id=None):
    if 200 <= status < 300 and not result.get("error") and result.get("ok") is True:
        if share_id is None or result.get("share_id") == share_id:
            return
    messages = {
        "session_changed": "账号已切换，请重新打开共享设置",
        "signed_out": "请先登录 AnY 账号",
        "user_not_found": "未找到目标账号",
        "forbidden": "此共享卡仅限指定的账号接收",
        "blocked": "对方账号无法接收共享",
        "self_share": "不能共享给自己",
        "share_revoked": "共享已被撤销或已过期",
    }
    error = str(result.get("error") or "")
    if error not in messages:
        raise ShareError(503, "CLOUD_UNAVAILABLE", "云端未确认共享操作，请稍后重试")
    raise ShareError(status if 400 <= status < 600 else 409, error.upper(), messages[error])


def _snapshot(expected_session_ref: str | None = None):
    account = cloud_account.account_snapshot()
    if expected_session_ref is not None and account["session_ref"] != expected_session_ref:
        raise ShareError(409, "SESSION_CHANGED", "账号已切换，请重新打开共享设置")
    if account["signed_in"] and not account["account_id"]:
        raise ShareError(503, "ACCOUNT_UNAVAILABLE", "暂时无法确认当前账号，请刷新后重试")
    return account


def _check_session(account, expected_session_ref: str | None = None):
    cur_ref = cloud_account.local_status()["session_ref"]
    if cur_ref != account["session_ref"] or (expected_session_ref is not None and cur_ref != expected_session_ref):
        raise ShareError(409, "SESSION_CHANGED", "账号已切换，请重新打开共享设置")


def create_share(
    agent_id: str,
    target_account: str,
    *,
    preset: str = "qa_and_approve",
    expires_days: int = 7,
    daily_limit: int = 20,
    allow_handoff: bool = False,
    target_label: str = "",
    owner_label: str = "",
    route_url: str = "",
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    """Resource owner (e.g. 老王) creates a revocable cross-account Agent share grant."""
    pid = str(agent_id or "").strip()
    spec = registry.get(pid)
    if not spec or not spec.get("enabled") or spec.get("kind") == "user" or spec.get("driver") == "external":
        raise ShareError(400, "INVALID_AGENT", "请选择本机已启用且可执行的 Agent")
    if preset not in SHARE_PRESETS:
        raise ShareError(400, "INVALID_PRESET", "请选择有效的共享预设（qa_only 或 qa_and_approve）")
    target = str(target_account or "").strip()
    if not target:
        raise ShareError(400, "INVALID_TARGET", "请选择要共享的好友账号或用户名")

    resolved_account = target
    resolved_label = str(target_label or "").strip()
    account = _snapshot(expected_session_ref)
    signed_in = account["signed_in"]
    if signed_in:
        st, looked = cloud_account.social_request("user_lookup", {"query": target, "session_ref": account["session_ref"]})
        _check_response(st, looked)
        if looked.get("found") and isinstance(looked.get("user"), dict):
            resolved_account = str(looked["user"].get("account_id") or target)
            resolved_label = resolved_label or str(looked["user"].get("display_name") or looked["user"].get("handle") or target)
        elif not cloud_account.is_account_id(target):
            raise ShareError(404, "USER_NOT_FOUND", "未找到目标账号")
    days = max(1, min(int(expires_days or 7), 30))
    limit = max(1, min(int(daily_limit or 20), 500))
    now = int(time.time())
    share_id = "ashare_" + secrets.token_hex(12)
    share_token = share_id + "." + secrets.token_urlsafe(32)
    caps = dict(SHARE_PRESETS[preset]["caps"], allow_handoff=bool(allow_handoff))
    host_id = workspace_access.host_id()
    try:
        public_origin, _ = network_settings.sharing_origin(route_url)
    except network_settings.NetworkSettingsError as exc:
        raise ShareError(exc.code, "SHARE_UNAVAILABLE", str(exc)) from exc
    resolved_route = (public_origin or _resolve_owner_route_url()).rstrip("/")
    if not resolved_route:
        raise ShareError(409, "SHARE_UNAVAILABLE", "请先配置对方可访问的主机地址")
    owner_acct = account["account_id"] or devices.account()["id"]
    resolved_owner_label = str(owner_label or account["label"] or devices.account().get("label") or "主机所有者")

    cloud_share_id = ""
    if signed_in:
        st, c_res = cloud_account.share_request("share_create", {
            "session_ref": account["session_ref"],
            "share_id": share_id,
            "grantee_account": resolved_account,
            "owner_host_id": host_id,
            "owner_route_url": resolved_route,
            "agent_id": pid,
            "agent_label": spec.get("label") or pid,
            "preset": preset,
            "caps": caps,
            "daily_limit": limit,
            "expires_days": days,
        })
        _check_response(st, c_res, share_id)
        cloud_share_id = share_id
    _check_session(account)

    row: dict[str, Any] = {
        "id": share_id,
        "cloud_share_id": cloud_share_id,
        "local_only": not signed_in,
        "token_hash": _digest(share_token),
        "owner_account": owner_acct,
        "owner_label": resolved_owner_label[:40],
        "owner_host_id": host_id,
        "owner_route_url": resolved_route,
        "grantee_account": resolved_account,
        "grantee_label": (resolved_label or resolved_account)[:40],
        "agent_id": pid,
        "agent_label": str(spec.get("label") or pid)[:40],
        "preset": preset,
        "preset_label": SHARE_PRESETS[preset]["label"],
        "caps": caps,
        "daily_limit": limit,
        "daily_usage": {"date": _today_str(), "count": 0},
        "grant_rev": 1,
        "created_at": now,
        "expires_at": now + days * 86400,
        "revoked": False,
        "revoked_at": 0,
        "revoked_by": "",
    }
    with LOCK:
        rows = _load_list("agent_shares_issued.json", "shares")
        rows.append(row)
        _save_list("agent_shares_issued.json", "shares", rows)
    _append_audit({
        "event": "share_created",
        "share_id": share_id,
        "agent_id": pid,
        "grantee_account": resolved_account,
        "preset": preset,
        "daily_limit": limit,
        "expires_at": row["expires_at"],
    })
    share_card = {
        "cloud_share_id": cloud_share_id,
        "local_only": not signed_in,
        "id": share_id,
        "token": share_token,
        "owner_account": owner_acct,
        "owner_label": row["owner_label"],
        "owner_host_id": host_id,
        "owner_route_url": resolved_route,
        "grantee_account": resolved_account,
        "agent_id": pid,
        "agent_label": row["agent_label"],
        "preset": preset,
        "caps": caps,
        "daily_limit": limit,
        "grant_rev": 1,
        "expires_at": row["expires_at"],
    }
    return {"ok": True, "share": _public_share(row), "share_card": share_card}


def accept_share(
    card: dict[str, Any],
    *,
    room_id: str = "",
    label: str = "",
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    """Grantee (e.g. 小李) accepts a share card and registers a shared_agent contact."""
    if not isinstance(card, dict):
        raise ShareError(400, "INVALID_CARD", "共享卡数据无效")
    share_id = str(card.get("id") or "").strip()
    token = str(card.get("token") or "").strip()
    route_url = str(card.get("owner_route_url") or "").strip().rstrip("/")
    if not share_id or not token or not route_url:
        raise ShareError(400, "INVALID_CARD", "共享卡缺少 ID、凭证或对方主机地址")
    expires_at = int(card.get("expires_at") or 0)
    if expires_at and expires_at <= time.time():
        raise ShareError(410, "SHARE_EXPIRED", "该共享卡已过期")
    preset = str(card.get("preset") or "qa_and_approve")
    if preset not in SHARE_PRESETS:
        preset = "qa_only"

    cid = _share_contact_id(share_id)
    owner_label = str(card.get("owner_label") or "好友")[:20]
    agent_label = str(card.get("agent_label") or card.get("agent_id") or "Agent")[:20]
    display_label = (str(label or "").strip() or f"{owner_label}·{agent_label}")[:40]
    raw_caps = card.get("caps")
    caps = dict(SHARE_PRESETS[preset]["caps"], **(raw_caps if isinstance(raw_caps, dict) else {}))

    account = _snapshot(expected_session_ref)
    local_only = card.get("local_only") is True and not card.get("cloud_share_id")
    if not local_only:
        if not account["signed_in"]:
            raise ShareError(401, "ACCOUNT_REQUIRED", "请登录受邀账号后接收共享卡")
        if card.get("grantee_account") != account["account_id"]:
            raise ShareError(403, "ACCOUNT_MISMATCH", "当前账号不是共享对象")
    elif account["signed_in"]:
        raise ShareError(409, "LOCAL_ONLY", "本机离线卡不能作为账号共享卡接收")
    record = {
        "id": share_id,
        "cloud_share_id": "" if local_only else share_id,
        "local_only": local_only,
        "contact_id": cid,
        "share_token": token,
        "owner_account": str(card.get("owner_account") or ""),
        "owner_label": owner_label,
        "owner_host_id": str(card.get("owner_host_id") or ""),
        "owner_route_url": route_url,
        "grantee_account": str(card.get("grantee_account") or account["account_id"] or devices.account()["id"]),
        "agent_id": str(card.get("agent_id") or ""),
        "agent_label": agent_label,
        "display_label": display_label,
        "preset": preset,
        "caps": caps,
        "daily_limit": int(card.get("daily_limit") or 20),
        "grant_rev": int(card.get("grant_rev") or 1),
        "expires_at": expires_at,
        "accepted_at": int(time.time()),
        "revoked": False,
    }
    if not local_only:
        st, result = cloud_account.share_request("share_accept", {"share_id": share_id, "session_ref": account["session_ref"]})
        _check_response(st, result, share_id)
    _check_session(account)
    with LOCK:
        rows = [r for r in _load_list("agent_shares_received.json", "shares") if r.get("id") != share_id]
        rows.append(record)
        _save_list("agent_shares_received.json", "shares", rows)

    default_perms = access.permissions_for_preset(cid, preset) if registry.get(cid) else dict(access.ROLE_PRESETS["shared_agent"][preset]["perms"])
    spec = {
        "id": cid,
        "label": display_label,
        "kind": "agent",
        "driver": "external",
        "enabled": True,
        "identity_kind": "shared_agent",
        "share_id": share_id,
        "owner_account": record["owner_account"],
        "owner_label": owner_label,
        "default_permissions": default_perms,
    }
    ok, err = registry.save_agent(spec)
    if not ok:
        raise ShareError(500, "SAVE_FAILED", err or "无法保存共享 Agent 联系人")

    if room_id:
        r = R.rooms.get(room_id)
        if r is not None and not is_archived(r.meta.get("status")):
            with r.lock:
                ids = list(r.ais) if cid in r.ais else (list(r.ais) + [cid])
                all_perms = {a: access.permissions(r, a) for a in r.ais}
                all_perms[cid] = dict(access.ROLE_PRESETS["shared_agent"][preset]["perms"])
                r.set_members(ids, all_perms)

    return {"ok": True, "contact_id": cid, "share": _public_share(record), "room_id": room_id}


def list_shares(*, expected_session_ref: str | None = None) -> dict[str, Any]:
    account = _snapshot(expected_session_ref)
    with LOCK:
        issued = [_public_share(r) for r in _load_list("agent_shares_issued.json", "shares") if _visible(r, account)]
        received = [_public_share(r) for r in _load_list("agent_shares_received.json", "shares") if _visible(r, account, "grantee_account")]
        tasks = _load_list("agent_share_tasks.json", "tasks")
    _check_session(account, expected_session_ref)
    ids = {row["id"] for row in issued}
    pending = [t for t in tasks if t.get("share_id") in ids and t.get("state") in ("pending_approval", "pending_review", "running")]
    return {
        "ok": True,
        "issued": issued,
        "received": received,
        "pending_count": len(pending),
        "approvals": pending,
    }


def _find_issued_by_token(token: str) -> dict[str, Any] | None:
    raw = str(token or "").strip()
    if not raw.startswith("ashare_"):
        return None
    digest = _digest(raw)
    with LOCK:
        for row in _load_list("agent_shares_issued.json", "shares"):
            if secrets.compare_digest(str(row.get("token_hash") or ""), digest) and _visible(row, cloud_account.local_status()):
                return dict(row)
    return None


def revoke_share(share_id: str, *, by: str = "owner", expected_session_ref: str | None = None) -> dict[str, Any]:
    sid = str(share_id or "").strip()
    now = int(time.time())
    found = False
    account = cloud_account.local_status() if by.startswith("account_") else _snapshot(expected_session_ref)
    cloud_bound = False
    cancelled_tasks: list[str] = []
    with LOCK:
        issued = _load_list("agent_shares_issued.json", "shares")
        for row in issued:
            if row.get("id") == sid and (by.startswith("account_") or _visible(row, account, "owner_account")):
                cloud_bound = bool(row.get("cloud_share_id"))
                row["revoked"] = True
                row["revoked_at"] = now
                row["revoked_by"] = by
                row["grant_rev"] = int(row.get("grant_rev") or 1) + 1
                found = True
        if found:
            _save_list("agent_shares_issued.json", "shares", issued)

        received = _load_list("agent_shares_received.json", "shares")
        rec_changed = False
        contact_id = ""
        for row in received:
            if row.get("id") == sid and (by.startswith("account_") or _visible(row, account, "grantee_account")):
                cloud_bound = bool(row.get("cloud_share_id"))
                row["revoked"] = True
                row["revoked_at"] = now
                contact_id = str(row.get("contact_id") or "")
                rec_changed = True
                found = True
        if rec_changed:
            _save_list("agent_shares_received.json", "shares", received)

        tasks = _load_list("agent_share_tasks.json", "tasks")
        tasks_changed = False
        for t in tasks:
            if found and t.get("share_id") == sid and t.get("state") in ("pending_approval", "queued", "running", "pending_review"):
                t["state"] = "revoked"
                t["reason"] = "资源所有人已撤权，任务已停止且结果已丢弃"
                t["updated_at"] = now
                t.pop("result", None)
                cancelled_tasks.append(str(t["id"]))
                ev = _active_cancels.get(str(t["id"]))
                if ev is not None:
                    ev.set()
                tasks_changed = True
        if tasks_changed:
            _save_list("agent_share_tasks.json", "tasks", tasks)

    if not found:
        raise ShareError(404, "SHARE_NOT_FOUND", "未找到该 Agent 共享授权")

    if contact_id:
        for summary in R.rooms.listing():
            if contact_id in (summary.get("participants") or []):
                r = R.rooms.get(str(summary["id"]))
                if r is not None:
                    r.revoke_agent(contact_id)

    _append_audit({"event": "share_revoked", "share_id": sid, "by": by, "cancelled_tasks": cancelled_tasks})
    if cloud_bound and not by.startswith("account_"):
        status, result = cloud_account.share_request("share_revoke", {"share_id": sid, "session_ref": account["session_ref"]})
        try:
            _check_response(status, result, sid)
        except ShareError as exc:
            raise ShareError(
                exc.status,
                exc.error_code,
                "本机已撤销，云端尚未确认，请重试",
                extra={"local_revoked": True, "cloud_unconfirmed": True, "share_id": sid},
            ) from exc
    return {"ok": True, "id": sid, "cancelled_tasks": cancelled_tasks}


def on_account_event(event: str, *, account_id: str = "") -> None:
    """Sign-out must not revoke another account's shares on the same host."""
    if event not in ("logout", "expired", "revoked", "switch"):
        return
    with LOCK:
        ids = [str(r["id"]) for r in _load_list("agent_shares_issued.json", "shares")
               if not r.get("revoked") and (r.get("owner_account") == account_id if account_id else r.get("local_only"))]
    for sid in ids:
        try:
            revoke_share(sid, by="account_" + event)
        except ShareError:
            # Expected: share may already be revoked or removed concurrently
            pass


def _update_task(task_id: str, updater: Callable[[dict[str, Any]], None]) -> dict[str, Any] | None:
    with LOCK:
        tasks = _load_list("agent_share_tasks.json", "tasks")
        target = next((t for t in tasks if t.get("id") == task_id), None)
        if target is None:
            return None
        updater(target)
        target["updated_at"] = int(time.time())
        _save_list("agent_share_tasks.json", "tasks", tasks[-200:])
        return dict(target)


def _grant_still_valid(share_id: str, expected_rev: int) -> bool:
    now = time.time()
    with LOCK:
        row = next((r for r in _load_list("agent_shares_issued.json", "shares") if r.get("id") == share_id), None)
    if not row or row.get("revoked") or not _visible(row, cloud_account.local_status()):
        return False
    if int(row.get("grant_rev") or 0) != expected_rev:
        return False
    if row.get("expires_at") and float(row["expires_at"]) <= now:
        return False
    return True


def _run_task_worker(task_id: str, share: dict[str, Any], *, approved_paths: list[str] | tuple[str, ...] = (), allow_exec: bool = False, auto_deliver: bool = False) -> None:
    share_id = str(share["id"])
    grant_rev = int(share["grant_rev"])
    cancel_ev = _active_cancels.setdefault(task_id, threading.Event())

    def cancelled() -> bool:
        return cancel_ev.is_set() or not _grant_still_valid(share_id, grant_rev)

    with _share_lock(share_id):
        with LOCK:
            tasks = _load_list("agent_share_tasks.json", "tasks")
            task = next((t for t in tasks if t.get("id") == task_id), None)
        if task is None or cancelled():
            _update_task(task_id, lambda t: t.update(state="revoked", reason="执行前已撤权或过期"))
            return
        # Workspace change guard for Stage 2/3
        if task["stage"] in ("read_refs", "propose_patch") and task.get("workspace_fingerprint"):
            current_fp = isolated_runner.workspace_fingerprint(approved_paths)
            if current_fp != task["workspace_fingerprint"]:
                _update_task(task_id, lambda t: t.update(
                    state="workspace_changed",
                    reason="老王侧授权的工作区或资料已变更，需重新确认后才能继续",
                ))
                _append_audit({"event": "task_blocked_workspace_changed", "task_id": task_id, "share_id": share_id})
                return

        _update_task(task_id, lambda t: t.update(state="running"))
        prompt = str(task.get("prompt") or "")
        if task.get("context_excerpt"):
            prompt = f"调用方提供的会话上下文：\n{task['context_excerpt']}\n\n本次问题/请求：\n{prompt}"

        try:
            res = isolated_runner.run_isolated_stage(
                str(share["agent_id"]),
                str(task["stage"]),
                prompt,
                approved_paths=approved_paths,
                target_snippets=task.get("target_snippets") or (),
                allow_exec=allow_exec,
                cancelled=cancelled,
                executor_override=_executor_override,
            )
        except Exception as exc:
            res = {"ok": False, "cancelled": False, "error": str(exc), "text": "", "patches": [], "leak_warnings": []}

        if cancelled() or res.get("cancelled"):
            _update_task(task_id, lambda t: t.update(state="revoked", reason="执行过程中已撤权，结果已丢弃"))
            _append_audit({"event": "task_revoked_midflight", "task_id": task_id, "share_id": share_id})
            return

        if not res.get("ok"):
            _update_task(task_id, lambda t: t.update(state="failed", reason=str(res.get("error") or "执行失败")))
            _append_audit({"event": "task_failed", "task_id": task_id, "share_id": share_id, "error": res.get("error")})
            return

        stage = str(task["stage"])
        needs_review = (stage == "propose_patch") or (stage == "read_refs" and not auto_deliver)
        if needs_review:
            _update_task(task_id, lambda t: t.update(
                state="pending_review",
                result={
                    "text": res["text"],
                    "patches": res.get("patches") or [],
                    "leak_warnings": res.get("leak_warnings") or [],
                    "approved_files": res.get("approved_files") or [],
                    "skipped_files": res.get("skipped_files") or [],
                    "duration_ms": res.get("duration_ms") or 0,
                },
            ))
            _append_audit({
                "event": "task_pending_review",
                "task_id": task_id,
                "share_id": share_id,
                "stage": stage,
                "patch_count": len(res.get("patches") or []),
                "leak_count": len(res.get("leak_warnings") or []),
                "duration_ms": res.get("duration_ms") or 0,
            })
        else:
            # Final rev check right before delivery
            if not _grant_still_valid(share_id, grant_rev):
                _update_task(task_id, lambda t: t.update(state="revoked", reason="交付前已撤权，结果已丢弃"))
                return
            _update_task(task_id, lambda t: t.update(
                state="delivered",
                delivered={
                    "text": res["text"],
                    "patches": [],
                    "delivered_at": int(time.time()),
                },
            ))
            _append_audit({
                "event": "task_delivered",
                "task_id": task_id,
                "share_id": share_id,
                "stage": stage,
                "duration_ms": res.get("duration_ms") or 0,
            })


def receive_remote_task(
    token: str,
    data: dict[str, Any],
    *,
    run_sync: bool = False,
) -> dict[str, Any]:
    """Host-side (老王) entry point for a cross-account share invocation."""
    share = _find_issued_by_token(token)
    if share is None:
        raise ShareError(401, "SHARE_INVALID", "共享凭证无效")
    now = int(time.time())
    if share.get("revoked"):
        raise ShareError(403, "SHARE_REVOKED", "资源所有人已收回此 Agent 的共享权限")
    if share.get("expires_at") and float(share["expires_at"]) <= now:
        raise ShareError(403, "SHARE_EXPIRED", "此 Agent 共享授权已过期")

    caller_account = str(data.get("caller_account") or "").strip()
    if caller_account and caller_account.lower() != str(share.get("grantee_account") or "").lower():
        raise ShareError(403, "ACCOUNT_MISMATCH", "此共享卡仅限指定好友账号调用")

    caller_is_agent = data.get("caller_is_agent") is True
    if caller_is_agent and not (share.get("caps") or {}).get("allow_handoff"):
        raise ShareError(403, "HANDOFF_FORBIDDEN", "跨账号共享默认仅支持本人直接点名，已拦截来自其他 AI 的自动转派")

    stage = str(data.get("stage") or "qa").strip()
    if stage not in ("qa", "read_refs", "propose_patch"):
        raise ShareError(400, "INVALID_STAGE", "无效的调用阶段")
    caps = share.get("caps") or {}
    if not caps.get(stage):
        raise ShareError(403, "CAPABILITY_DENIED", f"当前共享预设未开放该能力（{stage}）")

    prompt = str(data.get("prompt") or "").strip()
    if not prompt or len(prompt.encode("utf-8")) > 24 * 1024:
        raise ShareError(400, "INVALID_PROMPT", "请求内容为空或超过 24 KB 上限")

    idem = str(data.get("idempotency_key") or "").strip()
    with LOCK:
        tasks = _load_list("agent_share_tasks.json", "tasks")
        if idem:
            existing = next((t for t in tasks if t.get("share_id") == share["id"] and t.get("idempotency_key") == idem), None)
            if existing is not None:
                return {"ok": True, "deduplicated": True, "task": public_task_for_caller(existing)}

        # Check & increment daily quota on resource owner side
        issued = _load_list("agent_shares_issued.json", "shares")
        live_share = next((r for r in issued if r.get("id") == share["id"]), None)
        if live_share is None or live_share.get("revoked"):
            raise ShareError(403, "SHARE_REVOKED", "资源所有人已收回共享权限")
        today = _today_str()
        usage = live_share.get("daily_usage") or {"date": today, "count": 0}
        if usage.get("date") != today:
            usage = {"date": today, "count": 0}
        if int(usage.get("count") or 0) >= int(live_share.get("daily_limit") or 20):
            raise ShareError(429, "QUOTA_EXCEEDED", "今日共享调用次数已达上限，请联系资源所有人或明日再试")
        usage["count"] = int(usage.get("count") or 0) + 1
        live_share["daily_usage"] = usage
        _save_list("agent_shares_issued.json", "shares", issued)
        share = dict(live_share)

        task_id = "stask_" + secrets.token_hex(12)
        raw_snippets = data.get("target_snippets")
        snippets: list[Any] = raw_snippets if isinstance(raw_snippets, list) else []
        clean_snippets = [
            {"path": str(s.get("path") or ""), "content": str(s.get("content") or "")[:32000]}
            for s in snippets[:10]
            if isinstance(s, dict)
        ]
        task: dict[str, Any] = {
            "id": task_id,
            "share_id": share["id"],
            "grant_rev": int(share["grant_rev"]),
            "agent_id": share["agent_id"],
            "agent_label": share["agent_label"],
            "caller_account": caller_account or share["grantee_account"],
            "caller_label": str(data.get("caller_label") or share.get("grantee_label") or "好友")[:40],
            "room_id": str(data.get("room_id") or "")[:80],
            "room_title": str(data.get("room_title") or "远端会话")[:60],
            "stage": stage,
            "prompt": prompt,
            "context_excerpt": str(data.get("context_excerpt") or "")[:12000],
            "target_snippets": clean_snippets,
            "idempotency_key": idem,
            "retry_of": str(data.get("retry_of") or ""),
            "state": "queued" if stage == "qa" else "pending_approval",
            "reason": "",
            "created_at": now,
            "updated_at": now,
            "expires_at": now + TASK_PENDING_TTL,
            "approved_paths": [],
            "workspace_fingerprint": "",
        }
        tasks.append(task)
        _save_list("agent_share_tasks.json", "tasks", tasks[-200:])

    _append_audit({
        "event": "task_received",
        "task_id": task_id,
        "share_id": share["id"],
        "stage": stage,
        "caller_label": task["caller_label"],
        "room_title": task["room_title"],
        "retry_of": task["retry_of"],
    })

    if stage == "qa":
        if run_sync:
            _run_task_worker(task_id, share, auto_deliver=True)
            updated = get_task_for_caller(token, task_id)
            return {"ok": True, "deduplicated": False, "task": updated}
        common.context_thread(
            target=_run_task_worker,
            args=(task_id, share),
            kwargs={"auto_deliver": True},
            daemon=True,
            name=f"share-qa-{task_id[:10]}",
        ).start()

    return {"ok": True, "deduplicated": False, "task": public_task_for_caller(task)}


def decide_task_approval(
    task_id: str,
    *,
    allow: bool,
    approved_paths: list[str] | tuple[str, ...] = (),
    allow_exec: bool = False,
    auto_deliver: bool = False,
    reason: str = "",
    run_sync: bool = False,
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    """Resource owner (老王) approves or rejects a pending Stage 2/3 request."""
    account = _snapshot(expected_session_ref)
    tid = str(task_id or "").strip()
    with LOCK:
        tasks = _load_list("agent_share_tasks.json", "tasks")
        task = next((t for t in tasks if t.get("id") == tid), None)
        if task is None:
            raise ShareError(404, "TASK_NOT_FOUND", "找不到该审批请求")
        if task.get("state") != "pending_approval":
            raise ShareError(409, "TASK_NOT_PENDING", "该审批请求已处理或已失效")
        share = next((r for r in _load_list("agent_shares_issued.json", "shares") if r.get("id") == task["share_id"]), None)
        if share is None or not _visible(share, account):
            raise ShareError(404, "TASK_NOT_FOUND", "找不到该审批请求")
        _check_session(account, expected_session_ref)
        if not _grant_still_valid(task["share_id"], int(task["grant_rev"])):
            task["state"] = "revoked"
            task["reason"] = "共享授权已变更或撤销"
            _save_list("agent_share_tasks.json", "tasks", tasks)
            raise ShareError(409, "SHARE_REVOKED", "原共享授权已撤权或过期")

        if not allow:
            task["state"] = "rejected"
            task["reason"] = str(reason or "资源所有人拒绝了此次申请")[:200]
            task["updated_at"] = int(time.time())
            _save_list("agent_share_tasks.json", "tasks", tasks)
            _append_audit({"event": "task_rejected", "task_id": tid, "share_id": task["share_id"], "reason": task["reason"]})
            return {"ok": True, "task": dict(task)}

        paths_list = [str(p).strip() for p in (approved_paths or ()) if str(p).strip()]
        included, skipped = isolated_runner.expand_approved_files(paths_list)
        fp = isolated_runner.workspace_fingerprint(paths_list) if paths_list else ""
        task["state"] = "queued"
        task["approved_paths"] = paths_list
        task["approved_files_meta"] = [{"rel": r["rel"], "size": r["size"], "sha256": r["sha256"]} for r in included]
        task["skipped_files"] = skipped
        task["workspace_fingerprint"] = fp
        task["allow_exec"] = bool(allow_exec)
        task["auto_deliver"] = bool(auto_deliver) and task["stage"] == "read_refs"
        task["updated_at"] = int(time.time())
        _save_list("agent_share_tasks.json", "tasks", tasks)

    _append_audit({
        "event": "task_approved",
        "task_id": tid,
        "share_id": task["share_id"],
        "stage": task["stage"],
        "approved_files": task["approved_files_meta"],
        "allow_exec": bool(allow_exec),
    })

    if run_sync:
        _run_task_worker(tid, share, approved_paths=paths_list, allow_exec=bool(allow_exec), auto_deliver=task["auto_deliver"])
        with LOCK:
            latest = next((t for t in _load_list("agent_share_tasks.json", "tasks") if t.get("id") == tid), task)
        return {"ok": True, "task": latest}

    common.context_thread(
        target=_run_task_worker,
        args=(tid, share),
        kwargs={"approved_paths": paths_list, "allow_exec": bool(allow_exec), "auto_deliver": task["auto_deliver"]},
        daemon=True,
        name=f"share-run-{tid[:10]}",
    ).start()
    return {"ok": True, "task": dict(task)}


def decide_task_delivery(
    task_id: str,
    *,
    deliver: bool,
    selected_files: list[str] | None = None,
    include_text: bool = True,
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    """Resource owner (老王) reviews output/diff & leak warnings and releases or discards."""
    account = _snapshot(expected_session_ref)
    tid = str(task_id or "").strip()
    with LOCK:
        tasks = _load_list("agent_share_tasks.json", "tasks")
        task = next((t for t in tasks if t.get("id") == tid), None)
        if task is None or not any(r.get("id") == task["share_id"] and _visible(r, account)
                                   for r in _load_list("agent_shares_issued.json", "shares")):
            raise ShareError(404, "TASK_NOT_FOUND", "找不到待审核结果")
        _check_session(account, expected_session_ref)
        if task.get("state") != "pending_review":
            raise ShareError(409, "TASK_NOT_IN_REVIEW", "该结果已处理或未就绪")
        if not deliver:
            task["state"] = "discarded"
            task["reason"] = "资源所有人未放行此结果"
            task.pop("result", None)
            task["updated_at"] = int(time.time())
            _save_list("agent_share_tasks.json", "tasks", tasks)
            _append_audit({"event": "task_discarded", "task_id": tid, "share_id": task["share_id"]})
            return {"ok": True, "task": dict(task)}

        if not _grant_still_valid(task["share_id"], int(task["grant_rev"])):
            task["state"] = "revoked"
            task["reason"] = "共享授权已撤销，结果不能外发"
            task.pop("result", None)
            _save_list("agent_share_tasks.json", "tasks", tasks)
            raise ShareError(409, "SHARE_REVOKED", "共享授权已撤销，结果不能外发")

        res = task.get("result") or {}
        patches = list(res.get("patches") or [])
        if selected_files is not None:
            wanted = set(selected_files)
            patches = [p for p in patches if p.get("path") in wanted]
        text = str(res.get("text") or "") if include_text else ""
        if not text and not patches:
            raise ShareError(400, "EMPTY_DELIVERY", "请至少选择发送文字说明或一个补丁文件")
        task["state"] = "delivered"
        task["delivered"] = {
            "text": text,
            "patches": patches,
            "delivered_at": int(time.time()),
        }
        task["updated_at"] = int(time.time())
        _save_list("agent_share_tasks.json", "tasks", tasks)

    _append_audit({
        "event": "task_delivered_after_review",
        "task_id": tid,
        "share_id": task["share_id"],
        "patch_files": [p.get("path") for p in patches],
        "include_text": bool(include_text),
    })
    return {"ok": True, "task": dict(task)}


def public_task_for_caller(task: dict[str, Any]) -> dict[str, Any]:
    """Caller-visible view of a task: NEVER leaks owner local paths or unreviewed results."""
    out: dict[str, Any] = {
        "id": task["id"],
        "share_id": task["share_id"],
        "stage": task["stage"],
        "state": task["state"],
        "reason": task.get("reason") or "",
        "created_at": task.get("created_at"),
        "updated_at": task.get("updated_at"),
    }
    if task.get("state") == "delivered" and isinstance(task.get("delivered"), dict):
        out["delivered"] = task["delivered"]
    return out


def get_task_for_caller(token: str, task_id: str) -> dict[str, Any]:
    share = _find_issued_by_token(token)
    if share is None:
        raise ShareError(401, "SHARE_INVALID", "共享凭证无效")
    with LOCK:
        task = next(
            (t for t in _load_list("agent_share_tasks.json", "tasks") if t.get("id") == task_id and t.get("share_id") == share["id"]),
            None,
        )
    if task is None:
        raise ShareError(404, "TASK_NOT_FOUND", "找不到该任务")
    return public_task_for_caller(task)


def cancel_task_for_caller(token: str, task_id: str) -> dict[str, Any]:
    share = _find_issued_by_token(token)
    if share is None:
        raise ShareError(401, "SHARE_INVALID", "共享凭证无效")
    ev = _active_cancels.get(task_id)
    if ev is not None:
        ev.set()
    updated = _update_task(
        task_id,
        lambda t: t.update(state="cancelled", reason="调用方已取消任务") if t.get("share_id") == share["id"] and t.get("state") in ("pending_approval", "queued", "running") else None,
    )
    if updated is None:
        raise ShareError(404, "TASK_NOT_FOUND", "找不到该任务")
    return {"ok": True, "task": public_task_for_caller(updated)}


def find_received_by_contact(contact_id: str) -> dict[str, Any] | None:
    with LOCK:
        for row in _load_list("agent_shares_received.json", "shares"):
            if row.get("contact_id") == contact_id and _visible(row, cloud_account.local_status(), "grantee_account"):
                return dict(row)
    return None


def invoke_received_share(
    contact_id: str,
    *,
    room_id: str,
    room_title: str,
    prompt: str,
    stage: str = "qa",
    context_excerpt: str = "",
    target_snippets: list[dict[str, str]] | tuple[dict[str, str], ...] = (),
    retry_of: str = "",
    caller_is_agent: bool = False,
    wait_seconds: float = 30.0,
    expected_session_ref: str | None = None,
) -> dict[str, Any]:
    """Caller-side (小李) HTTP client invoking resource owner's host over relay/HTTPS."""
    account = _snapshot(expected_session_ref)
    rec = find_received_by_contact(contact_id)
    if rec is None:
        raise ShareError(404, "SHARE_NOT_FOUND", "未找到该共享 Agent 的本地授权记录")
    if rec.get("revoked"):
        raise ShareError(403, "SHARE_REVOKED", "该共享 Agent 权限已被收回")
    if rec.get("expires_at") and float(rec["expires_at"]) <= time.time():
        raise ShareError(403, "SHARE_EXPIRED", "该共享 Agent 已过期")
    _check_session(account, expected_session_ref)

    base = str(rec.get("owner_route_url") or "").rstrip("/")
    token = str(rec.get("share_token") or "")
    if not base or not token:
        raise ShareError(409, "HOST_OFFLINE", "对方主机尚未提供可达地址，请确认对方已在线开启共享")

    payload = {
        "caller_account": rec.get("grantee_account") or "",
        "caller_label": str(cloud_account.local_status().get("label") or devices.account().get("label") or "好友"),
        "room_id": room_id,
        "room_title": room_title,
        "stage": stage,
        "prompt": prompt,
        "context_excerpt": context_excerpt,
        "target_snippets": list(target_snippets),
        "idempotency_key": "idem_" + secrets.token_hex(12),
        "retry_of": retry_of,
        "caller_is_agent": bool(caller_is_agent),
    }

    def _req(method: str, suffix: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        req = urllib.request.Request(
            base + suffix,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            method=method,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        try:
            from .member import NoRedirect
            with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as err:
            try:
                err_body = json.loads(err.read().decode("utf-8") or "{}")
            except Exception:
                err_body = {"error": f"远端请求失败（HTTP {err.code}）"}
            return err.code, err_body
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ShareError(503, "HOST_OFFLINE", "对方设备当前离线或网络不可达（R301）。") from exc

    code, res = _req("POST", "/api/external/share/invoke", payload)
    if code >= 400:
        messages = {
            "SHARE_INVALID": "授权无效，请联系对方重新共享。",
            "SHARE_REVOKED": "对方已撤销该授权。",
            "SHARE_EXPIRED": "该授权已过期。",
            "QUOTA_EXCEEDED": "共享调用次数已达上限。",
            "ACCOUNT_MISMATCH": "此共享仅限受邀账号。",
            "HANDOFF_FORBIDDEN": "对方不允许自动转派。",
            "CAPABILITY_DENIED": "对方未授权这项操作。",
            "HOST_OFFLINE": "对方设备当前离线。",
        }
        reason = str(res.get("error_code") or "") if isinstance(res, dict) else ""
        raise ShareError(code, reason if reason in messages else "SHARE_ERROR",
                         messages.get(reason, "共享调用失败，请检查连接或授权后重试（R301）。"))

    task = res.get("task") or {}
    if stage != "qa" or task.get("state") in ("delivered", "failed", "revoked", "rejected"):
        return task

    # Poll briefly for Stage 1 QA completion
    deadline = time.monotonic() + max(1.0, float(wait_seconds))
    tid = str(task.get("id") or "")
    while tid and time.monotonic() < deadline:
        time.sleep(0.25)
        pcode, pres = _req("GET", f"/api/external/share/task?id={tid}")
        if pcode == 200 and isinstance(pres.get("task"), dict):
            task = pres["task"]
            if task.get("state") in ("delivered", "failed", "revoked", "rejected", "cancelled"):
                return task
    return task
