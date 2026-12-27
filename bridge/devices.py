"""本机账户与自有设备凭证。磁盘只存 SHA-256，明文只在签发时返回。"""
import hashlib
import os
import secrets
import threading
import time

from . import common
from .common import read_json, write_json

LOCK = threading.RLock()
CODE_TTL = 600
LOGIN_REQUEST_TTL = 300
MAX_PENDING_LOGIN_REQUESTS = 16
LOGIN_REQUEST_RATE_WINDOW = 60
LOGIN_REQUEST_RATE_LIMIT = 8
DEVICE_TTL = 30 * 24 * 60 * 60
DEVICE_LINK_TTLS = {300, 900, 3600, 86400, 604800, 1209600, DEVICE_TTL, 5184000, 7776000}
ONLINE_WRITE_INTERVAL = 30
CLOUD_HOST_STALE_SECONDS = 90
_UNSET = object()
_cloud_last_seen = 0.0
_login_rate: dict[str, list[float]] = {}


class DeviceError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _path(name):
    return os.path.join(globals().get("LOG_DIR", common.LOG_DIR), name)


def _save(name, data):
    os.makedirs(globals().get("LOG_DIR", common.LOG_DIR), exist_ok=True)
    if name == "devices.json":
        before = _state()
        data = {**before, **data}
    write_json(_path(name), data)
    if name == "devices.json":
        from .sse_hub import changed
        current = {row["id"]: row for row in data.get("devices", [])}
        fields = ("secret_hash", "expires_at", "read_only", "personal", "revoked", "default_dispatch")
        for old in before.get("devices", []):
            new = current.get(old["id"], {})
            if any(old.get(k) != new.get(k) for k in fields):
                changed(revoke="device", identity=old["id"])
        if any(data.get(k) != before.get(k) for k in ("dispatch_frozen", "remote_workspaces")):
            changed(revoke="device")
        if data.get("dispatch_frozen") is True and before.get("dispatch_frozen") is not True:
            try:
                from . import workspace_access
                workspace_access.on_host_frozen()
            except Exception as exc:
                common.get_logger(__name__).debug("Workspace freeze revocation skipped: %s", exc)


def _digest(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _clean(value, fallback, limit=40):
    text = "".join(ch for ch in str(value or "") if ch >= " " and ch != "\x7f").strip()
    return (text or fallback)[:limit]


def _rows(name, key):
    data = read_json(_path(name)) or {}
    rows = data.get(key) if isinstance(data, dict) else []
    return [row for row in rows if isinstance(row, dict) and row.get("id")] if isinstance(rows, list) else []


def _devices():
    return _rows("devices.json", "devices")


def _state():
    data = read_json(_path("devices.json"))
    return data if isinstance(data, dict) else {}


def _codes():
    return _rows("device_codes.json", "codes")


def _login_requests():
    return _rows("device_login_requests.json", "requests")


def _normalize_check(value):
    digits = "".join(ch for ch in str(value or "") if ch not in " -\t\r\n")
    return digits if len(digits) == 6 and digits.isascii() and digits.isdigit() else ""


def _resolve_expires(now, ttl_seconds, default_expires=_UNSET):
    if ttl_seconds is _UNSET:
        return (now + DEVICE_TTL) if default_expires is _UNSET else default_expires
    if ttl_seconds is None:
        return None
    if type(ttl_seconds) is int and ttl_seconds in DEVICE_LINK_TTLS:
        return now + ttl_seconds
    raise DeviceError(400, "请选择有效的设备连接有效期")


def _find_duplicate_row(rows, label, now, exclude_id=""):
    needle = _clean(label, "").casefold()
    if not needle:
        return None
    for row in rows:
        if row.get("id") == exclude_id:
            continue
        if _active(row, now) and str(row.get("label") or "").strip().casefold() == needle:
            return row
    return None


def _find_client_row(rows, client_id, now, exclude_id=""):
    cid = _clean(client_id, "", limit=64)
    if not cid:
        return None
    for row in rows:
        if row.get("id") == exclude_id:
            continue
        if _active(row, now) and str(row.get("client_id") or "").strip() == cid:
            return row
    return None


def find_duplicate_device(label, exclude_id=""):
    with LOCK:
        row = _find_duplicate_row(_devices(), label, time.time(), exclude_id=exclude_id)
        return public(row) if row is not None else None


def next_unique_label(label, exclude_id=""):
    base = _clean(label, "我的设备")
    with LOCK:
        rows = _devices()
        now = time.time()
        used = {
            str(row.get("label") or "").strip().casefold()
            for row in rows
            if row.get("id") != exclude_id and _active(row, now)
        }
        if base.casefold() not in used:
            return base
        for index in range(2, 100):
            suffix = f" ({index})"
            candidate = base[: max(1, 40 - len(suffix))].rstrip() + suffix
            if candidate.casefold() not in used:
                return candidate
        return base


def _expires_at(row):
    # A missing field predates expiration. Explicit null means no deadline.
    return row.get("expires_at", int(row.get("created") or 0) + DEVICE_TTL)


def _active(row, now):
    deadline = _expires_at(row)
    return not row.get("revoked") and (deadline is None or deadline > now)


def public(row):
    return {"id": str(row.get("id") or ""), "label": str(row.get("label") or "我的设备"),
            "created": int(row.get("created") or 0), "last_seen": int(row.get("last_seen") or 0),
            "expires_at": _expires_at(row),
            "default_dispatch": bool(row.get("default_dispatch")),
            "personal": row.get("personal") is True, "read_only": row.get("read_only") is True}


def account():
    with LOCK:
        data = read_json(_path("account.json"))
        if isinstance(data, dict) and data.get("id"):
            return {"id": str(data["id"]), "label": str(data.get("label") or "我的 AnY"),
                    "created": int(data.get("created") or 0)}
        row = {"id": "acct_" + secrets.token_hex(12), "label": "我的 AnY", "created": int(time.time())}
        _save("account.json", row)
        return dict(row)


def host_identity():
    with LOCK:
        state = _state()
        device_id = state.get("host_id")
        if not device_id:
            device_id = "host_" + secrets.token_hex(12)
            _save("devices.json", {"host_id": device_id})
        return {"owner_id": account()["id"], "device_id": device_id}


def logical_agent(pid):
    with LOCK:
        identity = _state().get("agent_identities", {}).get(pid)
        host = host_identity()
        return {**host, **(identity or {"agent_id": host["owner_id"] + "/" + pid, "retired": False})}


def transfer_agent(pid, target):
    import re

    if not isinstance(target, str) or not re.fullmatch(r"host_[0-9a-f]{24}", target):
        raise DeviceError(400, "请输入目标执行电脑的主机 ID")
    with LOCK:
        identity = logical_agent(pid)
        cloud = cloud_host().get("account")
        if cloud and not cloud_host_current():
            raise DeviceError(409, "请先同步来源电脑的云账号状态")
        if target == identity["device_id"]:
            raise DeviceError(400, "目标必须是另一台执行电脑")
        if identity.get("retired") and identity.get("target") != target:
            raise DeviceError(409, "交接已绑定到另一台执行电脑")
        record = {"agent_id": identity["agent_id"], "owner_id": identity["owner_id"],
                  "target": target, "retired": True}
        identities = dict(_state().get("agent_identities", {}))
        identities[pid] = record
        _save("devices.json", {"agent_identities": identities})
        return {"version": 1, "agent_id": record["agent_id"], "owner_id": record["owner_id"],
                "target": target, "cloud_account": cloud}


def accept_agent(pid, handover):
    import re

    if not isinstance(handover, dict) or handover.get("version") != 1:
        raise DeviceError(400, "无效的 Agent 交接数据")
    owner = handover.get("owner_id")
    logical = handover.get("agent_id")
    if (not isinstance(owner, str) or not re.fullmatch(r"acct_[0-9a-f]{24}", owner)
            or not isinstance(logical, str) or not re.fullmatch(re.escape(owner) + r"/[a-z][a-z0-9_-]{0,23}", logical)):
        raise DeviceError(400, "Agent 所有者或逻辑 ID 无效")
    with LOCK:
        cloud = cloud_host().get("account")
        if (cloud or handover.get("cloud_account")) and (
                cloud != handover.get("cloud_account") or not cloud_host_current()):
            raise DeviceError(403, "交接两端需要同步同一个云账号")
        if handover.get("target") != host_identity()["device_id"]:
            raise DeviceError(409, "交接数据指定了另一台执行电脑")
        identities = dict(_state().get("agent_identities", {}))
        existing = identities.get(pid)
        if existing and not existing.get("retired") and existing.get("agent_id") == logical:
            return logical_agent(pid)
        if existing or any(row.get("agent_id") == logical for row in identities.values()):
            raise DeviceError(409, "此 Agent 身份已被设置，请选择尚未绑定身份的新联系人")
        identities[pid] = {"agent_id": logical, "owner_id": owner, "retired": False}
        _save("devices.json", {"agent_identities": identities})
        return logical_agent(pid)


def create_worker_device(label, agents):
    with LOCK:
        state = _state()
        rows = list(state.get("workers", []))
        if any(not row.get("revoked") and set(agents).intersection(row["agents"]) for row in rows):
            raise DeviceError(409, "至少一个 Agent 已绑定执行设备，请先撤销原绑定")
        token = "worker_" + secrets.token_urlsafe(32)
        row = {"id": "worker_" + secrets.token_hex(12), "label": _clean(label, "执行设备"),
               "secret_hash": _digest(token), "agents": list(agents), "revoked": False}
        _save("devices.json", {"workers": [*rows, row]})
        return {**_public_worker(row), "token": token}


def _public_worker(row):
    return {key: row[key] for key in ("id", "label", "agents")}


def worker_devices():
    with LOCK:
        return [_public_worker(row) for row in _state().get("workers", []) if not row.get("revoked")]


def discussion_image(pid):
    with LOCK:
        return _state().get("discussion_images", {}).get(pid, "")


def set_discussion_image(pid, image):
    with LOCK:
        images = dict(_state().get("discussion_images", {}))
        if image:
            images[pid] = image
        else:
            images.pop(pid, None)
        _save("devices.json", {"discussion_images": images})


def verify_worker(token, agent):
    if not token.startswith("worker_"):
        return None
    with LOCK:
        if not cloud_host_current():
            return None
        digest = _digest(token)
        for row in _state().get("workers", []):
            if not row.get("revoked") and agent in row["agents"] and secrets.compare_digest(row["secret_hash"], digest):
                return _public_worker(row)
    return None


def worker_digest(agent):
    with LOCK:
        rows = [row for row in _state().get("workers", []) if agent in row["agents"]]
        if rows:
            if not cloud_host_current():
                return ""
            return next((row["secret_hash"] for row in reversed(rows) if not row.get("revoked")), "")
        return None


def worker_binding(agent):
    with LOCK:
        return next((_public_worker(row) for row in _state().get("workers", [])
                     if not row.get("revoked") and agent in row["agents"]), None)


def release_worker_binding(agent):
    with LOCK:
        rows = _state().get("workers", [])
        if any(not row.get("revoked") and agent in row["agents"] for row in rows):
            raise ValueError("此 Agent 已绑定执行设备，请先撤销该设备")
        if any(agent in row["agents"] for row in rows):
            detached = [{**row, "agents": [pid for pid in row["agents"] if pid != agent]} for row in rows]
            _save("devices.json", {"workers": [row for row in detached if row["agents"]]})


def revoke_worker_device(device_id):
    with LOCK:
        rows = _state().get("workers", [])
        row = next((row for row in rows if row["id"] == device_id and not row.get("revoked")), None)
        if row is None:
            raise DeviceError(404, "找不到执行设备")
        row["revoked"] = True
        _save("devices.json", {"workers": rows})
        return row["agents"]


def forget_agent_binding(pid):
    with LOCK:
        state = _state()
        rows = state.get("workers", [])
        updated = [{**row, "agents": [agent for agent in row["agents"] if agent != pid]} for row in rows]
        images = dict(state.get("discussion_images", {}))
        old_image = images.pop(pid, None)
        if updated != rows or old_image is not None:
            _save("devices.json", {"workers": [row for row in updated if row["agents"]],
                                   "discussion_images": images})


def create_code(label="新设备", ttl=CODE_TTL, default_dispatch=False, *, personal=False, quick=False, ttl_seconds=_UNSET):
    device_ttl_mode: str | int = "default"
    if ttl_seconds is not _UNSET:
        if ttl_seconds is None:
            device_ttl_mode = "never"
        elif type(ttl_seconds) is int and ttl_seconds in DEVICE_LINK_TTLS:
            device_ttl_mode = ttl_seconds
        else:
            raise DeviceError(400, "请选择有效的设备连接有效期")
    with LOCK:
        now = time.time()
        rows = [row for row in _codes() if not row.get("used") and float(row.get("expires") or 0) > now]
        # Only the most recent instant-access QR should grant access.
        if quick:
            rows = [row for row in rows if not row.get("quick")]
        record_id = "code_" + secrets.token_hex(12)
        secret = secrets.token_urlsafe(24)
        expires = int(now + max(60, int(ttl)))
        clean_label = _clean(label, "新设备")
        duplicate = _find_duplicate_row(_devices(), clean_label, now)
        rows.append({"id": record_id, "hash": _digest(secret), "label": clean_label,
                     "default_dispatch": bool(default_dispatch or quick),
                     "personal": bool(personal or quick),
                     "quick": bool(quick),
                     "device_ttl": device_ttl_mode,
                     "generation": _state().get("generation", 0),
                     "created": int(now), "expires": expires, "used": False})
        _save("device_codes.json", {"codes": rows})
        return {"id": record_id, "token": record_id + "." + secret, "expires": expires, "label": clean_label,
                "quick": bool(quick),
                "duplicate_device": public(duplicate) if duplicate else None,
                "suggested_label": next_unique_label(clean_label) if duplicate else clean_label}


def create_link(label="我的设备", default_dispatch=False, *, ttl_seconds=DEVICE_TTL, replace_device_id=""):
    """Create a revocable, reusable owner credential; plaintext is returned once."""
    if ttl_seconds is not None and (type(ttl_seconds) is not int or ttl_seconds not in DEVICE_LINK_TTLS):
        raise DeviceError(400, "请选择有效的设备链接期限")
    with LOCK:
        now = int(time.time())
        token = "dev_" + secrets.token_urlsafe(32)
        rows = _devices()
        clean_label = _clean(label, "我的设备")
        if replace_device_id:
            target = next((item for item in rows if item.get("id") == replace_device_id and not item.get("revoked")), None)
            if target is None:
                raise DeviceError(404, "找不到要替换的已有设备")
            target["secret_hash"] = _digest(token)
            target["label"] = clean_label or target.get("label") or "我的设备"
            target["expires_at"] = None if ttl_seconds is None else now + ttl_seconds
            target["last_seen"] = 0
            target["revoked"] = False
            _save("devices.json", {"devices": rows})
            return {"token": token, "device": public(target), "replaced": True}
        row = {"id": "dev_" + secrets.token_hex(12), "label": clean_label,
               "secret_hash": _digest(token), "account_id": account()["id"],
               "default_dispatch": bool(default_dispatch),
               "created": now, "expires_at": None if ttl_seconds is None else now + ttl_seconds,
               "last_seen": 0, "revoked": False}
        rows.append(row)
        _save("devices.json", {"devices": rows})
        return {"token": token, "device": public(row), "replaced": False}


def enroll(token, label="", client_id="", previous_token=""):
    record_id, _, secret = str(token or "").partition(".")
    with LOCK:
        rows = _codes()
        record = next((row for row in rows if row.get("id") == record_id), None)
        if record is None or not secret or record.get("generation", 0) != _state().get("generation", 0):
            raise DeviceError(401, "接入码无效，请让主机重新生成")
        if record.get("used"):
            raise DeviceError(410, "接入码已经用过，请让主机重新生成")
        if float(record.get("expires") or 0) < time.time():
            raise DeviceError(410, "接入码已过期，请让主机重新生成")
        if not secrets.compare_digest(str(record.get("hash") or ""), _digest(secret)):
            raise DeviceError(401, "接入码无效，请让主机重新生成")
        cid = _clean(client_id, "", limit=64)
        if record.get("personal") and not record.get("quick"):
            if record.get("pending"):
                raise DeviceError(409, "接入码已有一台设备等待确认")
            token = "dev_" + secrets.token_urlsafe(32)
            check = f"{secrets.randbelow(1000000):06d}"
            record["pending"] = {"id": "dev_" + secrets.token_hex(12),
                                 "secret_hash": _digest(token),
                                 "label": _clean(label or record.get("label"), "我的设备"),
                                 "client_id": cid,
                                 "check": check}
            _save("device_codes.json", {"codes": rows})
            return {"pending": True, "token": token, "check": check, "expires": record["expires"]}
        device_token = "dev_" + secrets.token_urlsafe(32)
        now = int(time.time())
        current = _devices()
        row = None
        if record.get("quick"):
            code_ttl = record.get("device_ttl", "default")
            expires_at = None if code_ttl == "never" else (now + code_ttl if isinstance(code_ttl, int) else now + DEVICE_TTL)
            if cid:
                row = _find_client_row(current, cid, now)
            if row is None:
                desired_label = _clean(label or record.get("label"), "我的设备")
                row = {"id": "dev_" + secrets.token_hex(12), "label": next_unique_label(desired_label),
                       "secret_hash": _digest(device_token), "account_id": account()["id"],
                       "personal": True, "default_dispatch": True,
                       "created": now, "last_seen": now, "expires_at": expires_at, "revoked": False}
                current.append(row)
            else:
                row.update({"secret_hash": _digest(device_token), "last_seen": now, "revoked": False,
                            "personal": True, "default_dispatch": bool(row.get("default_dispatch", True))})
                if label and not row.get("label"):
                    row["label"] = _clean(label, "我的设备")
                row["expires_at"] = expires_at
            if cid:
                row["client_id"] = cid
            _save("devices.json", {"devices": current})
            record["used"] = True
            _save("device_codes.json", {"codes": rows})
            return {"token": device_token, "device": public(row)}
        if cid and previous_token:
            previous_hash = _digest(previous_token)
            row = next((r for r in current if r.get("client_id") == cid and not r.get("personal")
                        and _active(r, now) and secrets.compare_digest(r["secret_hash"], previous_hash)), None)
        if row is None:
            row = {"id": "dev_" + secrets.token_hex(12), "label": _clean(label or record.get("label"), "我的设备"),
                   "secret_hash": _digest(device_token), "account_id": account()["id"],
                   "default_dispatch": bool(record.get("default_dispatch")),
                   "created": now, "last_seen": now, "revoked": False}
            current.append(row)
        else:
            row.update({"label": _clean(label or row.get("label"), str(row.get("label") or "我的设备")),
                        "default_dispatch": bool(row.get("default_dispatch") or record.get("default_dispatch")),
                        "secret_hash": _digest(device_token), "last_seen": now, "revoked": False})
        ttl_mode = record.get("device_ttl", "default")
        row["expires_at"] = _resolve_expires(now, None if ttl_mode == "never" else (
            _UNSET if ttl_mode == "default" else ttl_mode))
        if cid:
            row["client_id"] = cid
        _save("devices.json", {"devices": current})
        record["used"] = True
        _save("device_codes.json", {"codes": rows})
        return {"token": device_token, "device": public(row)}


def active_quick_code():
    with LOCK:
        now = time.time()
        generation = _state().get("generation", 0)
        for row in reversed(_codes()):
            if (row.get("quick") and not row.get("used") and row["expires"] > now
                    and row.get("generation", 0) == generation):
                return {"id": row["id"], "expires": row["expires"]}
        return None


def cancel_code(code_id, *, pending_only=False):
    """Invalidate one unused code without affecting any issued device token."""
    with LOCK:
        rows = _codes()
        record = next((row for row in rows if row.get("id") == code_id), None)
        if not record or record.get("used") or (pending_only and not record.get("pending")):
            raise DeviceError(409, "接入码已使用或已作废，请刷新设备列表")
        rows.remove(record)
        _save("device_codes.json", {"codes": rows})
        return {"ok": True, "id": code_id}


def code_status(code_id):
    """Status for the authenticated issuing device; never return a secret."""
    with LOCK:
        record = next((row for row in _codes() if row.get("id") == code_id), None)
        if record is None:
            return None
        now = time.time()
        expired = (float(record.get("expires") or 0) <= now
                   or record.get("generation", 0) != _state().get("generation", 0))
        status = {"used": bool(record.get("used")), "expired": expired}
        pending = record.get("pending")
        if pending and not expired and not status["used"]:
            active_devices = _devices()
            dup = _find_client_row(active_devices, pending.get("client_id") or "", now) or _find_duplicate_row(active_devices, pending["label"], now)
            status["pending"] = {
                "label": pending["label"],
                "duplicate_device": public(dup) if dup else None,
                "suggested_label": next_unique_label(pending["label"]) if dup else pending["label"],
            }
        return status


def approve_code(code_id, check, *, replace_device_id="", label="", ttl_seconds=_UNSET):
    with LOCK:
        codes = _codes()
        record = next((row for row in codes if row["id"] == code_id), None)
        if (not record or not record.get("pending") or record.get("used") or record["expires"] <= time.time()
                or record.get("generation", 0) != _state().get("generation", 0)):
            raise DeviceError(409, "没有可确认的设备，请重新生成配对码")
        pending = record["pending"]
        normalized = _normalize_check(check) if isinstance(check, str) else ""
        if not normalized or not secrets.compare_digest(normalized.encode(), pending["check"].encode()):
            raise DeviceError(400, "设备上的验证码不匹配")
        now = int(time.time())
        rows = _devices()
        if any(row["id"] == pending["id"] for row in rows):
            raise DeviceError(409, "此设备已确认")
        code_ttl = record.get("device_ttl", "default")
        default_expires = None if code_ttl == "never" else (now + code_ttl if isinstance(code_ttl, int) else now + DEVICE_TTL)
        expires_at = _resolve_expires(now, ttl_seconds, default_expires=default_expires)
        desired_label = _clean(label or pending["label"], "我的设备")
        pending_cid = _clean(pending.get("client_id") or "", "", limit=64)
        if replace_device_id:
            target = next((item for item in rows if item.get("id") == replace_device_id and not item.get("revoked")), None)
            if target is None:
                raise DeviceError(404, "找不到要替换的已有设备")
            target["secret_hash"] = pending["secret_hash"]
            target["last_seen"] = 0
            target["revoked"] = False
            if pending_cid:
                target["client_id"] = pending_cid
            if ttl_seconds is not _UNSET or not _active(target, now):
                target["expires_at"] = expires_at
            _save("devices.json", {"devices": rows})
            record["used"] = True
            record.pop("pending")
            _save("device_codes.json", {"codes": codes})
            return public(target)
        final_label = next_unique_label(desired_label)
        row = {"id": pending["id"], "secret_hash": pending["secret_hash"], "label": final_label,
               "personal": True, "default_dispatch": True, "account_id": account()["id"],
               "created": now, "last_seen": 0, "expires_at": expires_at, "revoked": False}
        if pending_cid:
            row["client_id"] = pending_cid
        _save("devices.json", {"devices": [*rows, row]})
        record["used"] = True
        record.pop("pending")
        _save("device_codes.json", {"codes": codes})
        return public(row)


def _prune_login_requests(rows, now, generation):
    kept = []
    for row in rows:
        expires = float(row.get("expires") or 0)
        status = row.get("status") or "pending"
        if row.get("generation", 0) != generation:
            continue
        if status == "pending" and expires > now:
            kept.append(row)
        elif status == "rejected" and expires > now:
            kept.append(row)
    return kept


def request_login(label="我的设备", source="", client_id=""):
    """Client-initiated device user login request; returns plaintext token + 6-digit code once."""
    with LOCK:
        now = time.time()
        source_key = _clean(source, "unknown", limit=64)
        recent = [ts for ts in _login_rate.get(source_key, []) if now - ts < LOGIN_REQUEST_RATE_WINDOW]
        if len(recent) >= LOGIN_REQUEST_RATE_LIMIT:
            raise DeviceError(429, "发起设备登录请求过于频繁，请 1 分钟后再试")
        recent.append(now)
        _login_rate[source_key] = recent

        generation = _state().get("generation", 0)
        rows = _prune_login_requests(_login_requests(), now, generation)
        active_pending = [row for row in rows if row.get("status") == "pending"]
        if len(active_pending) >= MAX_PENDING_LOGIN_REQUESTS:
            # Drop the oldest pending request to stay bounded.
            oldest_id = active_pending[0]["id"]
            rows = [row for row in rows if row.get("id") != oldest_id]

        used_checks = {row.get("check") for row in rows if row.get("status") == "pending"}
        check = ""
        for _ in range(32):
            candidate = f"{secrets.randbelow(1000000):06d}"
            if candidate not in used_checks:
                check = candidate
                break
        if not check:
            check = f"{secrets.randbelow(1000000):06d}"

        req_id = "req_" + secrets.token_hex(12)
        token = "dev_" + secrets.token_urlsafe(32)
        clean_label = _clean(label, "我的设备")
        clean_cid = _clean(client_id, "", limit=64)
        expires = int(now + LOGIN_REQUEST_TTL)
        record = {
            "id": req_id,
            "label": clean_label,
            "source": _clean(source, "", limit=64),
            "client_id": clean_cid,
            "secret_hash": _digest(token),
            "check": check,
            "generation": generation,
            "created": int(now),
            "expires": expires,
            "status": "pending",
        }
        rows.append(record)
        _save("device_login_requests.json", {"requests": rows})
        return {
            "id": req_id,
            "token": token,
            "check": check,
            "label": clean_label,
            "expires": expires,
        }


def pending_approvals():
    """Include both approval flows, exposing neither credentials nor check digits."""
    with LOCK:
        requests = [dict(row, kind="login") for row in pending_login_requests()]
        now = time.time()
        generation = _state().get("generation", 0)
        active = _devices()
        for row in _codes():
            pending = row.get("pending")
            if (not pending or row.get("used") or row["expires"] <= now
                    or row.get("generation", 0) != generation):
                continue
            label = pending["label"]
            dup = (_find_client_row(active, pending.get("client_id") or "", now)
                   or _find_duplicate_row(active, label, now))
            requests.append({"id": row["id"], "kind": "pair", "label": label,
                             "source": "配对链接", "created": row["created"], "expires": row["expires"],
                             "duplicate_device": public(dup) if dup else None,
                             "suggested_label": next_unique_label(label) if dup else label})
        return sorted(requests, key=lambda row: row["created"], reverse=True)


def pending_login_requests():
    """Return active client-initiated login requests for host approval UI/CLI (never exposes secrets or check codes)."""
    with LOCK:
        now = time.time()
        generation = _state().get("generation", 0)
        rows = _prune_login_requests(_login_requests(), now, generation)
        active_devices = _devices()
        out = []
        for row in sorted(rows, key=lambda item: item.get("created") or 0, reverse=True):
            if row.get("status") != "pending":
                continue
            dup = _find_client_row(active_devices, row.get("client_id") or "", now) or _find_duplicate_row(active_devices, row.get("label") or "", now)
            out.append({
                "id": row["id"],
                "label": row.get("label") or "我的设备",
                "source": row.get("source") or "",
                "created": int(row.get("created") or 0),
                "expires": int(row.get("expires") or 0),
                "duplicate_device": public(dup) if dup else None,
                "suggested_label": next_unique_label(row.get("label") or "我的设备") if dup else (row.get("label") or "我的设备"),
            })
        return out


def approve_login_request(check, *, request_id="", replace_device_id="", label="", ttl_seconds=_UNSET):
    """Approve a client-initiated login request by matching the 6-digit code shown on the new device."""
    normalized = _normalize_check(check)
    if not normalized:
        raise DeviceError(400, "请输入新设备上显示的 6 位数字验证码")
    with LOCK:
        now_f = time.time()
        now = int(now_f)
        generation = _state().get("generation", 0)
        rows = _prune_login_requests(_login_requests(), now_f, generation)
        matched = None
        for row in rows:
            if row.get("status") != "pending":
                continue
            if request_id and row.get("id") != request_id:
                continue
            saved_check = str(row.get("check") or "")
            if saved_check and secrets.compare_digest(normalized.encode(), saved_check.encode()):
                if matched is not None:
                    raise DeviceError(409, "有多个匹配请求，请指定请求 ID")
                matched = row
        if matched is None:
            raise DeviceError(400, "验证码不正确或登录请求已过期")

        expires_at = _resolve_expires(now, ttl_seconds, default_expires=now + DEVICE_TTL)
        dev_rows = _devices()
        desired_label = _clean(label or matched.get("label"), "我的设备")
        matched_cid = _clean(matched.get("client_id") or "", "", limit=64)
        replaced = False
        if replace_device_id:
            target = next((item for item in dev_rows if item.get("id") == replace_device_id and not item.get("revoked")), None)
            if target is None:
                raise DeviceError(404, "找不到要替换的已有设备")
            target["secret_hash"] = matched["secret_hash"]
            target["last_seen"] = 0
            target["revoked"] = False
            if matched_cid:
                target["client_id"] = matched_cid
            if ttl_seconds is not _UNSET or not _active(target, now_f):
                target["expires_at"] = expires_at
            device_row = target
            replaced = True
        else:
            final_label = next_unique_label(desired_label)
            device_row = {
                "id": "dev_" + secrets.token_hex(12),
                "secret_hash": matched["secret_hash"],
                "label": final_label,
                "personal": True,
                "default_dispatch": True,
                "account_id": account()["id"],
                "created": now,
                "last_seen": 0,
                "expires_at": expires_at,
                "revoked": False,
            }
            if matched_cid:
                device_row["client_id"] = matched_cid
            dev_rows.append(device_row)

        _save("devices.json", {"devices": dev_rows})
        rows = [row for row in rows if row.get("id") != matched["id"]]
        _save("device_login_requests.json", {"requests": rows})
        return {"device": public(device_row), "replaced": replaced}


def reject_login_request(request_id):
    with LOCK:
        now = time.time()
        generation = _state().get("generation", 0)
        rows = _prune_login_requests(_login_requests(), now, generation)
        target = next((row for row in rows if row.get("id") == request_id and row.get("status") == "pending"), None)
        if target is None:
            raise DeviceError(404, "找不到该待审批请求，可能已处理或已过期")
        target["status"] = "rejected"
        target["expires"] = min(int(target.get("expires") or now + 60), int(now + 120))
        _save("device_login_requests.json", {"requests": rows})
        return {"ok": True, "id": request_id}


def login_request_status(token):
    digest = _digest(token)
    with LOCK:
        now = time.time()
        generation = _state().get("generation", 0)
        for row in _codes():
            if (row.get("pending") and row["expires"] > now
                    and row.get("generation", 0) == generation
                    and secrets.compare_digest(row["pending"]["secret_hash"], digest)):
                return "pending"
        for row in _login_requests():
            if row.get("generation", 0) != generation or float(row.get("expires") or 0) <= now:
                continue
            saved_hash = str(row.get("secret_hash") or "")
            if saved_hash and secrets.compare_digest(saved_hash, digest):
                status = row.get("status")
                if status in ("pending", "rejected"):
                    return status
        return None


def awaiting_approval(token):
    return login_request_status(token) == "pending"


def create_management_keys():
    with LOCK:
        recovery = "any-recovery-" + secrets.token_urlsafe(32)
        approval = "any-approval-" + secrets.token_urlsafe(32)
        _save("devices.json", {"recovery_hash": _digest(recovery), "approval_hash": _digest(approval)})
        return {"recovery": recovery, "approval": approval}


def verify_approval_key(key):
    with LOCK:
        saved = _state().get("approval_hash") or ""
        return bool(saved and secrets.compare_digest(saved, _digest(key)))


def recover(key, label):
    with LOCK:
        state = _state()
        saved = state.get("recovery_hash") or ""
        if not saved or not secrets.compare_digest(saved, _digest(key)):
            raise DeviceError(401, "恢复密钥无效或已使用")
        rows = _devices()
        revoked = [row["id"] for row in rows if not row.get("revoked")]
        for row in rows:
            row["revoked"] = True
        token = "dev_" + secrets.token_urlsafe(32)
        now = int(time.time())
        row = {"id": "dev_" + secrets.token_hex(12), "secret_hash": _digest(token),
               "label": _clean(label, "恢复设备"), "account_id": account()["id"], "personal": True,
               "created": now, "last_seen": now, "expires_at": now + DEVICE_TTL, "default_dispatch": True}
        workers = state.get("workers", [])
        revoked_agents = {pid for worker in workers if not worker.get("revoked") for pid in worker["agents"]}
        for worker in workers:
            worker["revoked"] = True
        _save("devices.json", {"devices": [*rows, row], "workers": workers, "recovery_hash": None, "approval_hash": None,
                               "generation": state.get("generation", 0) + 1, "dispatch_frozen": True})
        return token, public(row), revoked, revoked_agents


def set_dispatch_frozen(frozen):
    with LOCK:
        _save("devices.json", {"dispatch_frozen": frozen})


def dispatch_frozen():
    with LOCK:
        return _state().get("dispatch_frozen") is True


def cloud_host():
    with LOCK:
        return dict(_state().get("cloud_host", {}))


def stage_cloud_host(url, key, approval, recovery):
    with LOCK:
        _save("devices.json", {"cloud_host": {"url": url, "key": key, "pending": True,
                                              "setup_approval": approval, "setup_recovery": recovery}})


def update_cloud_epoch(url, account_id, epoch):
    global _cloud_last_seen
    with LOCK:
        state = _state()
        host = dict(state.get("cloud_host", {}))
        if host.get("url") != url or (host.get("account") and host["account"] != account_id):
            raise DeviceError(409, "云端恢复状态与本机登记不一致")
        before = host.get("epoch", epoch)
        if epoch < before:
            raise DeviceError(409, "云端恢复版本不一致")
        if host.get("pending") or epoch > before:
            host.update(account=account_id, epoch=epoch, pending=False)
            host.pop("setup_approval", None)
            host.pop("setup_recovery", None)
            changes: dict = {"cloud_host": host}
            revoked = []
            agents = set()
            if epoch > before:
                rows = _devices()
                workers = state.get("workers", [])
                for row in rows:
                    if not row.get("revoked"):
                        revoked.append(row["id"])
                        row["revoked"] = True
                for worker in workers:
                    if not worker.get("revoked"):
                        agents.update(worker["agents"])
                        worker["revoked"] = True
                changes.update(devices=rows, workers=workers, generation=state.get("generation", 0) + 1,
                               dispatch_frozen=True, recovery_hash=None, approval_hash=None)
            _save("devices.json", changes)
        else:
            revoked, agents = [], set()
        _cloud_last_seen = time.monotonic()
        return revoked, agents


def cloud_host_current():
    host = cloud_host()
    return not host or host.get("pending") or (bool(_cloud_last_seen) and time.monotonic() - _cloud_last_seen <= CLOUD_HOST_STALE_SECONDS)


def set_remote_workspace(path, allowed):
    with LOCK:
        workspaces = set(_state().get("remote_workspaces", ()))
        canonical = os.path.normcase(os.path.realpath(path))
        if allowed:
            workspaces.add(canonical)
        else:
            workspaces.discard(canonical)
        _save("devices.json", {"remote_workspaces": sorted(workspaces)})


def remote_workspace_allowed(path):
    with LOCK:
        return os.path.normcase(os.path.realpath(path)) in _state().get("remote_workspaces", ())


def dispatch_work_allowed(device_ids, path):
    with LOCK:
        required = set(device_ids)
        if not required:
            return True
        if any(row["id"] in required and (row.get("personal") or row.get("requires_workspace_grant"))
               for row in _devices()):
            return remote_workspace_allowed(path)
        return True


def verify_detail(token):
    text = str(token or "")
    if not text.startswith("dev_"):
        return "invalid", None
    digest = _digest(text)
    with LOCK:
        rows = _devices()
        now = int(time.time())
        row = None
        for item in rows:
            saved = str(item.get("secret_hash") or "")
            if saved and _active(item, now) and secrets.compare_digest(saved, digest):
                row = item
                break
        if row is None:
            return "invalid", None
        if not cloud_host_current():
            return "cloud_offline", None
        if now - int(row.get("last_seen") or 0) >= ONLINE_WRITE_INTERVAL:
            row["last_seen"] = now
            _save("devices.json", {"devices": rows})
        return "ok", public(row)


def verify(token):
    status, device = verify_detail(token)
    return device if status == "ok" else None


def listing(current="", *, room_ids=None, dispatch_map=None):
    with LOCK:
        rows = [row for row in _devices() if not row.get("revoked")]
        now = time.time()
        enabled = room_ids is not None and not dispatch_frozen() and cloud_host_current()
        out = []
        for row in sorted(rows, key=lambda item: item.get("created") or 0, reverse=True):
            item = public(row)
            deadline = item["expires_at"]
            item["expired"] = deadline is not None and deadline <= now
            item["online"] = not item["expired"] and now - float(row.get("last_seen") or 0) <= 90
            item["current"] = str(row.get("id")) == str(current or "")
            if room_ids is not None:
                if item["personal"]:
                    scope = row.get("dispatch_scope")
                    all_rooms = scope is None and item["default_dispatch"]
                    item["default_dispatch"] = all_rooms
                    selected = set(scope or ())
                    configured = [rid for rid in room_ids if all_rooms or rid in selected]
                else:
                    configured = list((dispatch_map or {}).get(item["id"], ()))
                item["configured_dispatch_rooms"] = configured
                item["dispatch_rooms"] = configured if enabled and not item["read_only"] and not item["expired"] else []
            out.append(item)
        return out


def active(device_id):
    with LOCK:
        now = time.time()
        return any(row.get("id") == device_id and _active(row, now) for row in _devices())


def can_dispatch(device_id, room_id, explicitly_allowed):
    with LOCK:
        if dispatch_frozen() or not cloud_host_current():
            return False
        row = next((item for item in _devices() if item["id"] == device_id), None)
        if row is None or row.get("read_only") or not _active(row, time.time()):
            return False
        if row.get("personal") is True:
            scope = row.get("dispatch_scope")
            if scope is not None and room_id in scope:
                return True
            return bool(row.get("default_dispatch")) if scope is None else False
        return explicitly_allowed


def default_dispatch_ids():
    with LOCK:
        now = time.time()
        return [str(row.get("id") or "") for row in _devices()
                if row.get("id") and _active(row, now) and row.get("default_dispatch") and not row.get("read_only")]


def configure(device_id, *, label=None, default_dispatch=None, dispatch_rooms=None, restrict=False, read_only=None, ttl_seconds=_UNSET):
    """Update a paired device's display label, expiration, or default dispatch policy."""
    with LOCK:
        rows = _devices()
        row = next((item for item in rows if item.get("id") == device_id), None)
        if row is None or row.get("revoked"):
            raise DeviceError(404, "没有这台设备，或设备已被撤销")
        if ttl_seconds is not _UNSET:
            if ttl_seconds is None:
                row["expires_at"] = None
            elif type(ttl_seconds) is int and ttl_seconds in DEVICE_LINK_TTLS:
                row["expires_at"] = int(time.time()) + ttl_seconds
            else:
                raise DeviceError(400, "请选择有效的连接有效期")
        if label is not None:
            cleaned = _clean(label, "")
            if not cleaned:
                raise DeviceError(400, "请填写设备名称")
            row["label"] = cleaned
        if default_dispatch is not None:
            row["default_dispatch"] = bool(default_dispatch)
        if read_only is not None:
            row["read_only"] = read_only
        if row.get("personal") is True:
            if restrict:
                row["requires_workspace_grant"] = True
                row["personal"] = False
                row["default_dispatch"] = False
                row.pop("dispatch_scope", None)
            elif default_dispatch is True:
                row["dispatch_scope"] = None
            elif dispatch_rooms is not None:
                row["default_dispatch"] = False
                row["dispatch_scope"] = list(dispatch_rooms)
        _save("devices.json", {"devices": rows})
        return public(row)


def revoke(device_id):
    with LOCK:
        rows = _devices()
        row = next((item for item in rows if item.get("id") == device_id), None)
        if row is None:
            raise DeviceError(404, "没有这台设备")
        row["revoked"] = True
        _save("devices.json", {"devices": rows})
        return public(row)


__getattr__ = common.legacy_path  # legacy path imports
