"""Unified cross-host workspace directory, short-lived session cache, and remote room proxy."""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from . import cloud_account, projects, workspace_access
from . import room as R
from .workspace_access import ERROR_MESSAGES, WorkspaceAccessError

logger = logging.getLogger(__name__)

HOST_CATALOG_CONCURRENCY = 3
HOST_CATALOG_TIMEOUT = 5.0
REMOTE_IO_TIMEOUT = 12.0
SESSION_RENEW_MARGIN = 15.0
DIRECTORY_CACHE_TTL = 20.0

_LOCK = threading.RLock()
_ACTIVE_ACCOUNT_SCOPE = ""
# Keyed by (account_scope, host_id) -> {"token", "expires_at", "base", "label", "scope", "policy_revision"}
_SESSIONS: dict[tuple[str, str], dict[str, Any]] = {}
# Keyed by (account_scope, host_id) -> host metadata from latest workspace_hosts discovery
_HOST_INDEX: dict[tuple[str, str], dict[str, Any]] = {}
# Cached last successful directory snapshot for fast lookup by alias/label
_LAST_DIRECTORY: dict[str, Any] = {}
_LAST_DIRECTORY_AT = 0.0


def _is_loopback_host(hostname: str | None) -> bool:
    return (hostname or "").lower() in ("127.0.0.1", "localhost", "::1")


def _validate_host_base(raw: str) -> str:
    text = str(raw or "").strip().rstrip("/")
    if not text:
        return ""
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return ""
    if parsed.path not in ("", "/"):
        return ""
    if parsed.scheme == "https":
        return f"https://{parsed.netloc}"
    if parsed.scheme == "http" and (_is_loopback_host(parsed.hostname) or os.environ.get("ANY_TEST_ALLOW_HTTP_HOST") == "1"):
        return f"http://{parsed.netloc}"
    return ""


def _current_account_info() -> tuple[bool, str]:
    status = cloud_account.local_status()
    if not status.get("signed_in"):
        return False, "local"
    # Installation and display labels can survive sign-out. Use a purpose-bound
    # opaque session reference, never the raw token, email or a shared fallback.
    scope = cloud_account.host_ref("workspace-session")
    return (True, scope) if scope else (False, "local")


def _sync_account_scope() -> tuple[bool, str]:
    global _ACTIVE_ACCOUNT_SCOPE, _LAST_DIRECTORY_AT
    signed_in, scope = _current_account_info()
    with _LOCK:
        if _ACTIVE_ACCOUNT_SCOPE and _ACTIVE_ACCOUNT_SCOPE != scope:
            stale = list(_SESSIONS.items())
            _SESSIONS.clear()
            _HOST_INDEX.clear()
            _LAST_DIRECTORY.clear()
            _LAST_DIRECTORY_AT = 0.0
            _ACTIVE_ACCOUNT_SCOPE = scope
        else:
            _ACTIVE_ACCOUNT_SCOPE = scope
            stale = []
    for (_, _), entry in stale:
        _best_effort_logout(entry)
    return signed_in, scope


def _http_json(
    base: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    token: str = "",
    timeout: float = REMOTE_IO_TIMEOUT,
) -> tuple[int, dict[str, Any]]:
    url = base.rstrip("/") + path
    headers = {"Accept": "application/json"}
    if token:
        headers["X-AnY-Workspace-Token"] = token
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body, headers=headers, method=method)
    parsed = urlsplit(url)
    opener = build_opener(ProxyHandler({})) if _is_loopback_host(parsed.hostname) else build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            status = getattr(resp, "status", 200)
    except HTTPError as err:
        raw = err.read()
        status = err.code
    except (URLError, OSError, TimeoutError) as err:
        raise WorkspaceAccessError(502, "RELAY_UNREACHABLE") from err
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeError):
        data = {}
    return status, data if isinstance(data, dict) else {}


def _best_effort_logout(entry: dict[str, Any]) -> None:
    base = str(entry.get("base") or "")
    token = str(entry.get("token") or "")
    if not base or not token:
        return
    try:
        _http_json(base, "/api/workspace/session/logout", method="POST", payload={}, token=token, timeout=2.0)
    except Exception as exc:  # Expected: remote host may already be offline when clearing local cache
        logger.debug("Best-effort workspace session logout skipped: %s", type(exc).__name__)


def clear_sessions(host_id: str | None = None) -> None:
    """Drop cached remote workspace sessions (all or one host) and notify remote hosts best-effort."""
    global _LAST_DIRECTORY_AT
    with _LOCK:
        if host_id is None:
            entries = list(_SESSIONS.values())
            _SESSIONS.clear()
            _HOST_INDEX.clear()
            _LAST_DIRECTORY.clear()
            _LAST_DIRECTORY_AT = 0.0
        else:
            keys = [k for k in _SESSIONS if k[1] == host_id]
            entries = [_SESSIONS.pop(k) for k in keys]
            _LAST_DIRECTORY_AT = 0.0
    for entry in entries:
        _best_effort_logout(entry)


def _error_from_remote(status: int, data: dict[str, Any], default_code: str = "RELAY_UNREACHABLE") -> WorkspaceAccessError:
    code = str(data.get("error_code") or "").strip()
    if not code:
        if status == 401:
            code = "ACCESS_REVOKED"
        elif status == 403:
            code = "SHARING_DISABLED"
        elif status == 404:
            code = "ROOM_GONE"
        elif status == 409:
            code = "ROOM_CHANGED"
        else:
            code = default_code
    if code not in ERROR_MESSAGES:
        code = default_code
    return WorkspaceAccessError(status if 400 <= status < 600 else 502, code)


def _local_host_entry() -> dict[str, Any]:
    local_policy = workspace_access.get_policy()
    with R.rooms.lock:
        room_rows = R.rooms.listing()
        for row in room_rows:
            if not row.get("project") and not row.get("standalone"):
                row["project"] = projects.legacy_id(row["workdir"])
        proj_rows = projects.listing(room_rows)
    clean_rooms = []
    for row in room_rows:
        clean_rooms.append({
            "id": row.get("id"),
            "title": row.get("title") or row.get("id"),
            "project": row.get("project") or "",
            "mode": row.get("mode") or "discuss",
            "archived": bool(row.get("archived")),
            "running": list(row.get("running") or []),
            "queued": int(row.get("queued") or 0),
            "count": int(row.get("count") or 0),
            "last_to_user": int(row.get("last_to_user") or -1),
            "private": row.get("id") in set(local_policy.get("private_rooms") or []),
        })
    clean_projects = [{"id": p.get("id"), "name": p.get("name") or p.get("id")} for p in proj_rows]
    return {
        "host_id": "local",
        "is_local": True,
        "label": "本机",
        "status": "online",
        "online": True,
        "trusted": True,
        "last": R.last_room(),
        "sharing_mode": local_policy.get("sharing_mode", "local_only"),
        "allow_ai": bool(local_policy.get("allow_ai")),
        "allow_create": bool(local_policy.get("allow_create")),
        "scope": {
            "sharing_mode": local_policy.get("sharing_mode", "local_only"),
            "can_post": True,
            "allow_ai": True,
            "allow_create": True,
        },
        "projects": clean_projects,
        "rooms": clean_rooms,
        "error_code": "",
        "error": "",
    }


def _normalize_scope(raw_scope: Any, data: dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(raw_scope, dict):
        out = {k: raw_scope[k] for k in ("sharing_mode", "can_post", "allow_create", "allow_ai") if k in raw_scope}
    else:
        mode = str(raw_scope or (data or {}).get("sharing_mode") or "view_only")
        out = {"sharing_mode": mode}
    if data:
        if "allow_ai" in data:
            out["allow_ai"] = bool(data["allow_ai"])
        if "allow_create" in data:
            out["allow_create"] = bool(data["allow_create"])
        caps = data.get("capabilities")
        if isinstance(caps, dict):
            out["can_post"] = bool(caps.get("post"))
            out.setdefault("allow_ai", bool(caps.get("ai")))
            out.setdefault("allow_create", bool(caps.get("create")))
    out.setdefault("can_post", out.get("sharing_mode") == "view_post")
    return out


def _issue_and_redeem(scope: str, host_id: str, host_meta: dict[str, Any]) -> dict[str, Any]:
    base = _validate_host_base(str(host_meta.get("route_url") or host_meta.get("relay_url") or host_meta.get("public_url") or ""))
    if not base:
        raise WorkspaceAccessError(502, "RELAY_UNREACHABLE")
    c_status, cloud_res = cloud_account.workspace_request("workspace_access_issue", {"host_id": host_id})
    if not (200 <= c_status < 300) or not cloud_res.get("ok"):
        code = str(cloud_res.get("error_code") or cloud_res.get("error") or "ACCESS_REVOKED")
        mapped = {
            "signed_out": "ACCOUNT_SIGNED_OUT",
            "cloud_unavailable": "RELAY_UNREACHABLE",
            "host_offline": "HOST_OFFLINE",
            "sharing_disabled": "SHARING_DISABLED",
            "trust_required": "TRUST_REQUIRED",
        }.get(code, code)
        raise WorkspaceAccessError(403, mapped if mapped in ERROR_MESSAGES else "ACCESS_REVOKED")
    ticket = str(cloud_res.get("ticket") or "")
    if not ticket:
        raise WorkspaceAccessError(403, "ACCESS_REVOKED", "云端未返回有效访问票据")
    status, data = _http_json(base, "/api/workspace/session", method="POST", payload={"ticket": ticket}, timeout=HOST_CATALOG_TIMEOUT)
    if status != 200 or not data.get("ok") or not data.get("token"):
        raise _error_from_remote(status, data)
    now = time.time()
    ttl = max(15.0, float(data.get("expires_in") or 60))
    entry = {
        "token": str(data["token"]),
        "expires_at": now + ttl,
        "base": base,
        "label": str(host_meta.get("label") or host_id),
        "scope": _normalize_scope(data.get("scope"), data),
        "policy_revision": int(data.get("policy_revision") or 0),
    }
    with _LOCK:
        _SESSIONS[(scope, host_id)] = entry
    return entry


def _ensure_session(scope: str, host_id: str, host_meta: dict[str, Any], *, force_new: bool = False) -> dict[str, Any]:
    now = time.time()
    with _LOCK:
        cached = None if force_new else _SESSIONS.get((scope, host_id))
    if cached:
        remaining = float(cached.get("expires_at") or 0) - now
        if remaining > SESSION_RENEW_MARGIN:
            return cached
        if remaining > 0:
            # Try renewing in place first
            try:
                status, data = _http_json(
                    cached["base"],
                    "/api/workspace/session/renew",
                    method="POST",
                    payload={},
                    token=cached["token"],
                    timeout=HOST_CATALOG_TIMEOUT,
                )
                if status == 200 and data.get("ok"):
                    ttl = max(15.0, float(data.get("expires_in") or 60))
                    cached["expires_at"] = time.time() + ttl
                    if "scope" in data:
                        cached["scope"] = _normalize_scope(data.get("scope"), data)
                    return cached
            except WorkspaceAccessError:
                pass  # Expected: fall through to fresh ticket issue
        with _LOCK:
            _SESSIONS.pop((scope, host_id), None)
    return _issue_and_redeem(scope, host_id, host_meta)


def _call_remote_with_retry(
    scope: str,
    host_id: str,
    host_meta: dict[str, Any],
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = REMOTE_IO_TIMEOUT,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Invoke a remote workspace endpoint, auto-issuing/retrying once on expired ws_ session."""
    entry = _ensure_session(scope, host_id, host_meta)
    if _current_account_info() != (True, scope):
        raise WorkspaceAccessError(403, "ACCOUNT_SIGNED_OUT")
    status, data = _http_json(entry["base"], path, method=method, payload=payload, token=entry["token"], timeout=timeout)
    if status == 401 and str(data.get("error_code") or "") in ("ACCESS_REVOKED", ""):
        # Retry once with a newly issued ticket in case the 60s lease just expired on the host
        with _LOCK:
            _SESSIONS.pop((scope, host_id), None)
        entry = _ensure_session(scope, host_id, host_meta, force_new=True)
        if _current_account_info() != (True, scope):
            raise WorkspaceAccessError(403, "ACCOUNT_SIGNED_OUT")
        status, data = _http_json(entry["base"], path, method=method, payload=payload, token=entry["token"], timeout=timeout)
    if not (200 <= status < 300):
        code = str(data.get("error_code") or "")
        if code in ("ACCESS_REVOKED", "SHARING_DISABLED", "TRUST_REQUIRED", "ACCOUNT_SIGNED_OUT", "HOST_FROZEN"):
            with _LOCK:
                _SESSIONS.pop((scope, host_id), None)
        raise _error_from_remote(status, data)
    if _current_account_info() != (True, scope) or data.get("host_id", host_id) != host_id:
        raise WorkspaceAccessError(403, "ACCESS_REVOKED")
    return entry, data


def _fetch_one_remote_host(scope: str, raw: dict[str, Any], *, device_trusted: bool = False, catalog_hosts: set[str] | None = None) -> dict[str, Any]:
    host_id = str(raw.get("host_id") or raw.get("id") or "").strip()
    label = str(raw.get("label") or "远程主机")
    sharing_mode = str(raw.get("sharing_mode") or "local_only")
    base = _validate_host_base(str(raw.get("route_url") or raw.get("relay_url") or raw.get("public_url") or ""))
    online = bool(raw.get("online"))
    cloud_status = str(raw.get("status") or "").upper()
    trusted = bool(raw.get("trusted") if "trusted" in raw else (device_trusted or cloud_status == "AUTHORIZED"))
    client_too_old = bool(raw.get("client_too_old") or raw.get("error_code") == "CLIENT_TOO_OLD" or cloud_status == "CLIENT_TOO_OLD")
    host_entry: dict[str, Any] = {
        "host_id": host_id,
        "is_local": False,
        "host_ref": cloud_account.host_ref(str(raw.get("installation") or "")),
        "label": label,
        "online": online,
        "trusted": trusted,
        "sharing_mode": sharing_mode,
        "allow_ai": bool(raw.get("allow_ai")),
        "allow_create": bool(raw.get("allow_create")),
        "service_source": "user" if raw.get("service_source") == "user" else "managed",
        "last_seen": raw.get("last_seen") or "",
        "client_version": raw.get("app_version") or raw.get("client_version") or "",
        "scope": {},
        "projects": [],
        "rooms": [],
        "error_code": "",
        "error": "",
    }
    if client_too_old:
        host_entry["status"] = "client_too_old"
        host_entry["error_code"] = "CLIENT_TOO_OLD"
        host_entry["error"] = ERROR_MESSAGES["CLIENT_TOO_OLD"]
        return host_entry
    if not online:
        host_entry["status"] = "offline"
        host_entry["error_code"] = "HOST_OFFLINE"
        host_entry["error"] = ERROR_MESSAGES["HOST_OFFLINE"]
        return host_entry
    if sharing_mode == "local_only":
        host_entry["status"] = "sharing_disabled"
        host_entry["error_code"] = "SHARING_DISABLED"
        host_entry["error"] = ERROR_MESSAGES["SHARING_DISABLED"]
        return host_entry
    if not trusted:
        host_entry["status"] = "trust_required"
        host_entry["error_code"] = "TRUST_REQUIRED"
        host_entry["error"] = ERROR_MESSAGES["TRUST_REQUIRED"]
        return host_entry
    if not base:
        host_entry["status"] = "unreachable"
        host_entry["error_code"] = "RELAY_UNREACHABLE"
        host_entry["error"] = ERROR_MESSAGES["RELAY_UNREACHABLE"]
        return host_entry
    if catalog_hosts is not None and host_id not in catalog_hosts:
        host_entry.update(status="online", deferred=True)
        return host_entry
    try:
        session_entry, catalog = _call_remote_with_retry(
            scope, host_id, raw, "/api/workspace/rooms?limit=100", timeout=HOST_CATALOG_TIMEOUT
        )
        host_entry["status"] = "online"
        host_entry["scope"] = _normalize_scope(catalog.get("scope") or session_entry.get("scope"), catalog)
        host_entry["sharing_mode"] = str(host_entry["scope"].get("sharing_mode") or sharing_mode)
        host_entry["allow_ai"] = bool(host_entry["scope"].get("allow_ai", host_entry["allow_ai"]))
        host_entry["allow_create"] = bool(host_entry["scope"].get("allow_create", host_entry["allow_create"]))
        norm_projects = []
        for p in (catalog.get("projects") or []):
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or p.get("project_id") or "")
            if pid:
                norm_projects.append({"id": pid, "project_id": pid, "name": str(p.get("name") or pid)})
        norm_rooms = []
        for r in (catalog.get("rooms") or []):
            if not isinstance(r, dict):
                continue
            rid = str(r.get("id") or r.get("room_id") or "")
            pid = str(r.get("project") if "project" in r else (r.get("project_id") or ""))
            if rid:
                row = {k: r[k] for k in ("title", "project_name", "standalone", "mode", "archived", "running",
                                             "queued", "count", "last_seq", "updated_at") if k in r}
                caps = r.get("capabilities")
                if isinstance(caps, dict):
                    row["capabilities"] = {k: bool(caps[k]) for k in ("post", "ai", "create") if k in caps}
                norm_rooms.append({**row, "id": rid, "room_id": rid, "project": pid, "project_id": pid})
        host_entry["projects"] = norm_projects
        host_entry["rooms"] = norm_rooms
        return host_entry
    except WorkspaceAccessError as err:
        code = err.error_code
        status_map = {
            "HOST_OFFLINE": "offline",
            "SHARING_DISABLED": "sharing_disabled",
            "TRUST_REQUIRED": "trust_required",
            "HOST_FROZEN": "frozen",
            "ACCESS_REVOKED": "revoked",
            "ACCOUNT_SIGNED_OUT": "signed_out",
            "CLIENT_TOO_OLD": "client_too_old",
        }
        host_entry["status"] = status_map.get(code, "unreachable")
        host_entry["error_code"] = code
        host_entry["error"] = str(err)
        return host_entry


def fetch_directory(*, force_refresh: bool = False, catalog_hosts: set[str] | None = None) -> dict[str, Any]:
    """Return unified directory across local host and same-account remote hosts."""
    global _LAST_DIRECTORY_AT
    signed_in, scope = _sync_account_scope()
    local_entry = _local_host_entry()
    local_host_id = workspace_access.host_id()
    remote_entries: list[dict[str, Any]] = []
    cloud_error = ""

    if signed_in and not force_refresh:
        with _LOCK:
            cached = dict(_LAST_DIRECTORY) if _LAST_DIRECTORY else None
            cached_at = _LAST_DIRECTORY_AT
        if (
            cached is not None
            and cached.get("account_scope") == scope
            and cached.get("signed_in") is True
            and not cached.get("cloud_error")
            and (time.monotonic() - cached_at) < DIRECTORY_CACHE_TTL
        ):
            cached_remotes = [dict(h) for h in (cached.get("hosts") or []) if isinstance(h, dict) and not h.get("is_local")]
            needs_fetch = False
            for h in cached_remotes:
                if h.get("deferred") and (catalog_hosts is None or h.get("host_id") in catalog_hosts):
                    needs_fetch = True
                    break
            if not needs_fetch:
                return {
                    **cached,
                    "local_host_id": local_host_id,
                    "local_policy": workspace_access.get_policy(),
                    "hosts": [local_entry, *cached_remotes],
                }

    if signed_in:
        c_status, cloud_res = cloud_account.workspace_request("workspace_hosts", {})
        if not (200 <= c_status < 300) or not isinstance(cloud_res.get("hosts"), list):
            err_code = str(cloud_res.get("error") or "cloud_unavailable")
            if err_code == "signed_out":
                clear_sessions()
                signed_in = False
                scope = "local"
            else:
                cloud_error = ERROR_MESSAGES["RELAY_UNREACHABLE"]
        else:
            device_trusted = bool(cloud_res.get("trusted"))
            raw_hosts = [
                h for h in (cloud_res.get("hosts") or [])
                if isinstance(h, dict)
                and not h.get("current")
                and str(h.get("host_id") or h.get("id") or "") != local_host_id
            ]
            discovered = {str(h.get("host_id") or h.get("id") or "").strip() for h in raw_hosts}
            with _LOCK:
                for key in list(_HOST_INDEX):
                    if key[0] == scope and key[1] not in discovered:
                        _HOST_INDEX.pop(key, None)
                        _SESSIONS.pop(key, None)
                for raw in raw_hosts:
                    hid = str(raw.get("host_id") or raw.get("id") or "").strip()
                    if hid:
                        _HOST_INDEX[(scope, hid)] = dict(raw)
                        if force_refresh:
                            _SESSIONS.pop((scope, hid), None)
            if raw_hosts:
                with ThreadPoolExecutor(max_workers=min(HOST_CATALOG_CONCURRENCY, len(raw_hosts))) as pool:
                    futures = {
                        pool.submit(_fetch_one_remote_host, scope, raw, device_trusted=device_trusted, catalog_hosts=catalog_hosts): idx
                        for idx, raw in enumerate(raw_hosts)
                    }
                    ordered: dict[int, dict[str, Any]] = {}
                    for fut in as_completed(futures):
                        idx = futures[fut]
                        try:
                            ordered[idx] = fut.result()
                        except Exception as exc:
                            logger.warning("Remote host catalog fetch failed: %s", type(exc).__name__)
                            raw = raw_hosts[idx]
                            ordered[idx] = {
                                "host_id": str(raw.get("host_id") or raw.get("id") or ""),
                                "is_local": False,
                                "label": str(raw.get("label") or "远程主机"),
                                "status": "unreachable",
                                "online": False,
                                "trusted": bool(raw.get("trusted")),
                                "sharing_mode": str(raw.get("sharing_mode") or "local_only"),
                                "projects": [],
                                "rooms": [],
                                "error_code": "RELAY_UNREACHABLE",
                                "error": ERROR_MESSAGES["RELAY_UNREACHABLE"],
                            }
                    remote_entries = [ordered[i] for i in sorted(ordered)]

    # Order: local first, then online+trusted remote hosts, then trust_required, then offline/disabled/old
    rank = {"online": 0, "trust_required": 1, "sharing_disabled": 2, "unreachable": 3, "frozen": 4, "revoked": 5, "offline": 6, "client_too_old": 7}
    remote_entries.sort(key=lambda h: (rank.get(h.get("status", "offline"), 9), str(h.get("label") or "").lower()))

    if signed_in and _current_account_info() != (True, scope):
        signed_in, scope, remote_entries = False, "local", []
    result = {
        "ok": True,
        "account_scope": scope,
        "signed_in": signed_in,
        "local_host_id": local_host_id,
        "local_policy": workspace_access.get_policy(),
        "cloud_error": cloud_error,
        "refreshed_at": time.time(),
        "hosts": [local_entry, *remote_entries],
    }
    with _LOCK:
        _LAST_DIRECTORY.clear()
        _LAST_DIRECTORY.update(result)
        _LAST_DIRECTORY_AT = time.monotonic() if not cloud_error else 0.0
    return result


def _resolve_remote_host(host_ref: str) -> tuple[str, str, dict[str, Any]]:
    signed_in, scope = _sync_account_scope()
    if not signed_in:
        raise WorkspaceAccessError(401, "ACCOUNT_SIGNED_OUT")
    ref = str(host_ref or "").strip()
    if not ref:
        raise WorkspaceAccessError(400, "HOST_OFFLINE", "未指定远程主机")
    def lookup() -> tuple[str, dict[str, Any] | None]:
        with _LOCK:
            exact = _HOST_INDEX.get((scope, ref))
            if exact is not None:
                return ref, exact
            matches = [(hid, item) for (sc, hid), item in _HOST_INDEX.items()
                       if sc == scope and str(item.get("label") or "").strip().casefold() == ref.casefold()]
            if len(matches) > 1:
                raise WorkspaceAccessError(409, "AMBIGUOUS_HOST", "多台设备同名，请在设备列表中选择具体主机。")
            return matches[0] if matches else (ref, None)

    ref, meta = lookup()
    if meta is None:
        fetch_directory(force_refresh=False, catalog_hosts=set())
        ref, meta = lookup()
    if meta is None:
        raise WorkspaceAccessError(404, "HOST_OFFLINE", "未找到该同账号主机，可能已离线或已下线")
    return scope, ref, dict(meta)


def read_remote_messages(
    host_id: str,
    room_id: str,
    *,
    since: int | None = None,
    before: int | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    scope, resolved_id, meta = _resolve_remote_host(host_id)
    params = [f"limit={max(1, min(100, int(limit)))}"]
    if since is not None:
        params.append(f"since={max(0, int(since))}")
    if before is not None:
        params.append(f"before={max(0, int(before))}")
    path = f"/api/workspace/rooms/{quote(room_id, safe='')}/messages?" + "&".join(params)
    entry, data = _call_remote_with_retry(scope, resolved_id, meta, path, timeout=REMOTE_IO_TIMEOUT)
    if data.get("room_id", room_id) != room_id:
        raise WorkspaceAccessError(403, "ROOM_FORBIDDEN")
    data["host_id"] = resolved_id
    data["host_label"] = entry.get("label") or meta.get("label") or resolved_id
    data["account_scope"] = scope
    data["scope"] = _normalize_scope(entry.get("scope"), data)
    data.setdefault("room", {"id": data.get("room_id") or room_id, "title": data.get("title") or room_id})
    return data


def send_remote_message(
    host_id: str,
    room_id: str,
    *,
    text: str,
    request_id: str = "",
    trigger_ai: bool = False,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scope, resolved_id, meta = _resolve_remote_host(host_id)
    context = context or {}
    if "account_scope" in context and (context["account_scope"] != scope or resolved_id != host_id):
        raise WorkspaceAccessError(403, "ACCESS_REVOKED")
    req_id = str(request_id or "").strip() or f"wsmsg_{secrets.token_hex(12)}"
    payload = {"text": text, "request_id": req_id, "trigger_ai": bool(trigger_ai)}
    payload.update({key: context[key] for key in ("expected_mode", "preview_rev", "ui_lang") if key in context})
    path = f"/api/workspace/rooms/{quote(room_id, safe='')}/send"
    try:
        entry, data = _call_remote_with_retry(scope, resolved_id, meta, path, method="POST", payload=payload, timeout=REMOTE_IO_TIMEOUT)
    except WorkspaceAccessError as err:
        if err.error_code == "RELAY_UNREACHABLE":
            raise WorkspaceAccessError(
                504,
                "SEND_UNCERTAIN",
                ERROR_MESSAGES["SEND_UNCERTAIN"],
                extra={"request_id": req_id},
            ) from err
        raise
    if data.get("room_id", room_id) != room_id:
        raise WorkspaceAccessError(403, "ROOM_FORBIDDEN")
    data["host_id"] = resolved_id
    data["host_label"] = entry.get("label") or meta.get("label") or resolved_id
    data["request_id"] = req_id
    return data


def create_remote_room(host_id: str, data: dict[str, Any]) -> dict[str, Any]:
    scope, resolved_id, meta = _resolve_remote_host(host_id)
    if "account_scope" in data and (data["account_scope"] != scope or resolved_id != host_id):
        raise WorkspaceAccessError(403, "ACCESS_REVOKED")
    payload: dict[str, Any] = {k: data[k] for k in ("title", "project_id", "request_id", "lookup_only", "workdir") if k in data}
    entry, res = _call_remote_with_retry(scope, resolved_id, meta, "/api/workspace/rooms/new",
                                       method="POST", payload=payload, timeout=REMOTE_IO_TIMEOUT)
    res["host_id"] = resolved_id
    res["host_label"] = entry.get("label") or meta.get("label") or resolved_id
    return res


def trust_action(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """Run workspace trust actions (prepare/send/verify/approve) via cloud account."""
    signed_in, scope = _sync_account_scope()
    if not signed_in:
        raise WorkspaceAccessError(401, "ACCOUNT_SIGNED_OUT")
    action_map = {
        "prepare": "workspace_access_prepare",
        "send": "workspace_trust_send",
        "verify": "workspace_trust_verify",
        "approve": "workspace_trust_approve",
    }
    cloud_action = action_map.get(kind)
    if not cloud_action:
        raise WorkspaceAccessError(400, "invalid_request", "不支持的信任操作")
    c_status, res = cloud_account.workspace_request(cloud_action, dict(data or {}))
    if not (200 <= c_status < 300) or not res.get("ok"):
        code = str(res.get("error_code") or res.get("error") or "TRUST_REQUIRED")
        if code == "signed_out":
            code = "ACCOUNT_SIGNED_OUT"
        raise WorkspaceAccessError(400, code if code in ERROR_MESSAGES else "TRUST_REQUIRED")
    host_id = str((data or {}).get("host_id") or "").strip()
    if kind in ("verify", "approve") and host_id:
        global _LAST_DIRECTORY_AT
        with _LOCK:
            _SESSIONS.pop((scope, host_id), None)
            _LAST_DIRECTORY_AT = 0.0
    return res
