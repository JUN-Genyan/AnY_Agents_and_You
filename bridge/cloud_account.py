"""Local owner-only relay for optional cloud accounts."""
from __future__ import annotations

import atexit
import base64
from contextlib import nullcontext
from dataclasses import dataclass
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import platform
import re
import secrets
import ssl
import tempfile
import threading
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies, proxy_bypass
from uuid import UUID, uuid4
import webbrowser
from . import common

_DEFAULT_BUILD_OPENER = build_opener
_SSL_CONTEXT: ssl.SSLContext | None = None
_SSL_LOCK = threading.Lock()
_CONN_LOCK = threading.Lock()
_CONN_POOL: dict[tuple[str, str, int, str, int], list[tuple[http.client.HTTPConnection, float]]] = {}
_PROXY_LOCK = threading.Lock()
_PROXY_CACHE: tuple[float, dict[str, str]] = (0.0, {})
_CAPS_LOCK = threading.Lock()
_CAPS_CACHE: tuple[tuple[str, bool, str], float, dict[str, Any]] | None = None
_CAPS_TTL = 60.0
_CONN_IDLE_TTL = 45.0
_CONN_MAX_PER_KEY = 4


def _ssl_context() -> ssl.SSLContext:
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        with _SSL_LOCK:
            if _SSL_CONTEXT is None:
                _SSL_CONTEXT = ssl.create_default_context()
    return _SSL_CONTEXT


def _close_pooled_connections() -> None:
    with _CONN_LOCK:
        buckets = list(_CONN_POOL.values())
        _CONN_POOL.clear()
    for bucket in buckets:
        for conn, _ in bucket:
            try:
                conn.close()
            except (OSError, http.client.HTTPException):
                pass  # Expected: pooled socket may already be closed during shutdown


atexit.register(_close_pooled_connections)


def _cached_proxies() -> dict[str, str]:
    global _PROXY_CACHE
    now = time.monotonic()
    with _PROXY_LOCK:
        if now - _PROXY_CACHE[0] < 15.0:
            return _PROXY_CACHE[1]
    try:
        proxies = getproxies()
    except (OSError, ValueError):
        proxies = {}
    with _PROXY_LOCK:
        _PROXY_CACHE = (now, proxies)
    return proxies


def _resolve_cloud_proxy(scheme: str, host: str) -> tuple[str, int, str] | None:
    if host.lower() in ("127.0.0.1", "localhost", "::1") or host.startswith("127."):
        return None
    try:
        if proxy_bypass(host):
            return None
    except (OSError, ValueError):
        pass  # Expected: platform proxy bypass lookup may fail on malformed OS settings
    proxies = _cached_proxies()
    raw = str(proxies.get(scheme) or proxies.get("https") or proxies.get("http") or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlsplit(raw)
    if parsed.scheme != "http" or not parsed.hostname:
        return None
    port = parsed.port or 8080
    auth = ""
    if parsed.username is not None:
        creds = f"{unquote(parsed.username)}:{unquote(parsed.password or '')}".encode("utf-8")
        auth = "Basic " + base64.b64encode(creds).decode("ascii")
    return parsed.hostname, port, auth


def _invalidate_caps_cache() -> None:
    global _CAPS_CACHE
    with _CAPS_LOCK:
        _CAPS_CACHE = None

logger = common.get_logger(__name__)
_LOCK = threading.RLock()
_ACTION_FIELDS = {
    "capabilities": (), "qr_create": ("consent",), "qr_poll": (),
    "sms_send": ("phone", "consent"), "sms_verify": ("phone", "code", "consent"),
    "email_send": ("email", "consent"), "email_verify": ("email", "code", "consent"),
    "oauth_start": (), "oauth_poll": (), "oauth_cancel": (),
    "sms_bind": ("phone", "code", "consent"), "session": (), "devices": (),
    "rename": ("name",), "hosts": (), "resolve_host": (), "revoke_prepare": ("id",), "revoke_send": ("id",), "revoke": ("id", "code"), "logout": (), "preferences": (),
    "sync": ("version", "preferences"), "pair_create": (),
    "workspace_hosts": (), "workspace_access_prepare": (), "workspace_trust_send": (),
    "workspace_trust_verify": ("code",), "workspace_trust_approve": ("target_installation",),
    "workspace_access_issue": ("host_id", "scope", "allow_ai", "purpose"),
    "social_profile_get": (), "social_profile_set": ("handle", "display_name", "allow_lookup"),
    "social_user_lookup": ("query",), "social_friend_list": (),
    "social_friend_request_send": ("target", "message"),
    "social_friend_request_accept": ("request_id",),
    "social_friend_request_reject": ("request_id",),
    "social_friend_request_withdraw": ("request_id",),
    "social_friend_remove": ("account_id",),
    "social_block_add": ("account_id",), "social_block_remove": ("account_id",),
    "social_directed_invite_create": ("to_account", "code", "host_id", "room_id", "room_label", "scope", "expires_days"),
    "social_directed_invite_list": (), "social_directed_invite_revoke": ("invite_id",),
    "social_directed_invite_redeem": ("code",),
    "host_recovery_send": ("email", "consent"),
    "host_recovery_login": ("email", "code", "consent", "recovery", "new_approval", "new_recovery"),
}
_PREFERENCES = {"theme": ("system", "light", "dark"), "language": ("auto", "zh-CN", "en")}
_attempt: dict[str, Any] | None = None
_OAUTH_ACTIONS = ("oauth_start", "oauth_poll", "oauth_cancel")
_LOGIN_ACTIONS = ("qr_poll", "sms_verify", "email_verify", "host_recovery_login", *_OAUTH_ACTIONS)
OAUTH_CALLBACK = "/cloud/oauth/callback/"
_OFFICIAL_ENDPOINT = "https://vyqpldzqagrcmcebrlye.supabase.co/functions/v1/any-cloud"


@dataclass
class OAuthAttempt:
    id: str
    nonce: str
    endpoint: str
    consent: str
    verifier: str
    expires: float
    provider: str = ""
    client: str = "web"
    code: str = ""
    error: str = ""
    callback_at: float = 0.0
    poll_key: str = ""


_oauth: OAuthAttempt | None = None
_relay_hook: Callable[[str, dict[str, Any]], None] | None = None


def set_relay_hook(callback: Callable[[str, dict[str, Any]], None] | None) -> None:
    global _relay_hook
    _relay_hook = callback


def _emit_relay_hook(event: str, info: dict[str, Any] | None = None) -> None:
    hook = _relay_hook
    if hook is None:
        return
    try:
        hook(event, dict(info or {}))
    except Exception as exc:
        logger.debug("Cloud relay hook failed: %s", type(exc).__name__)


def session_consent_version() -> str:
    try:
        state = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(state, dict) or not state.get("token"):
        return ""
    return str(state.get("consent_version") or "")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def endpoint() -> str:
    raw = os.environ.get("ANY_TEST_CLOUD_URL", _OFFICIAL_ENDPOINT).rstrip("/")
    try:
        url = urlsplit(raw)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            return ""
        if url.scheme == "https" or (local and url.scheme == "http"):
            return raw
    except ValueError:
        return ""
    return ""


def _state_path() -> Path:
    return Path(common.LOG_DIR) / "cloud-account.json"


def _save(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        temp = Path(handle.name)
        json.dump(state, handle, ensure_ascii=False)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    _invalidate_caps_cache()


def is_signed_in() -> bool:
    try:
        state = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(state, dict) and bool(state.get("token"))


def _state() -> dict[str, Any]:
    try:
        state = json.loads(_state_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        state = None
    if isinstance(state, dict) and state.get("installation") and state.get("name"):
        return state
    label = {"Darwin": "Mac", "Windows": "Windows 设备", "Linux": "Linux 设备"}.get(platform.system(), "AnY 设备")
    state = {"installation": str(uuid4()), "name": label}
    _save(state)
    return state


def _pooled_post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, bytes] | None:
    """Perform a Keep-Alive POST using stdlib http.client without following redirects.
    Returns None if the proxy scheme requires falling back to urllib.
    """
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    if scheme not in ("http", "https") or not host:
        return None
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    proxy = _resolve_cloud_proxy(scheme, host)
    if proxy is None:
        # Check if a non-http proxy (e.g. socks/https) is configured; if so, let urllib handle it.
        if host.lower() not in ("127.0.0.1", "localhost", "::1") and not host.startswith("127."):
            raw_p = str(_cached_proxies().get(scheme) or _cached_proxies().get("https") or _cached_proxies().get("http") or "").strip()
            if raw_p:
                try:
                    if not proxy_bypass(host):
                        return None
                except (OSError, ValueError):
                    return None
        pool_key = (scheme, host, port, "", 0)
    else:
        pool_key = (scheme, host, port, proxy[0], proxy[1])

    req_headers = dict(headers)
    req_headers["Connection"] = "keep-alive"
    req_headers["Content-Length"] = str(len(body))

    def _borrow() -> tuple[http.client.HTTPConnection, bool]:
        now = time.monotonic()
        with _CONN_LOCK:
            bucket = _CONN_POOL.get(pool_key)
            while bucket:
                conn, ts = bucket.pop()
                if now - ts <= _CONN_IDLE_TTL and conn.sock is not None:
                    return conn, True
                try:
                    conn.close()
                except (OSError, http.client.HTTPException):
                    pass  # Expected: expired pooled connection may already be closed
        if proxy is not None:
            if scheme == "https":
                conn = http.client.HTTPSConnection(proxy[0], proxy[1], timeout=timeout, context=_ssl_context())
                tunnel_headers = {"Proxy-Authorization": proxy[2]} if proxy[2] else None
                conn.set_tunnel(host, port, headers=tunnel_headers)
            else:
                conn = http.client.HTTPConnection(proxy[0], proxy[1], timeout=timeout)
        elif scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=_ssl_context())
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        return conn, False

    def _release(conn: http.client.HTTPConnection) -> None:
        with _CONN_LOCK:
            bucket = _CONN_POOL.setdefault(pool_key, [])
            if len(bucket) < _CONN_MAX_PER_KEY:
                bucket.append((conn, time.monotonic()))
                return
        try:
            conn.close()
        except (OSError, http.client.HTTPException):
            pass  # Expected: overflow connection may already be closed

    target_path = url if (proxy is not None and scheme == "http") else path
    if proxy is not None and scheme == "http" and proxy[2]:
        req_headers["Proxy-Authorization"] = proxy[2]

    for attempt in range(2):
        conn, reused = _borrow()
        try:
            conn.timeout = timeout
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
            conn.request("POST", target_path, body=body, headers=req_headers)
            resp = conn.getresponse()
            raw = resp.read(65537)
            status = resp.status
            keep = not resp.will_close and len(raw) <= 65536
            if keep:
                _release(conn)
            else:
                conn.close()
            return status, raw
        except (http.client.HTTPException, OSError):
            try:
                conn.close()
            except (OSError, http.client.HTTPException):
                pass  # Expected: failed connection may already be closed
            if reused and attempt == 0:
                continue
            raise
    return None


def _call(url: str, payload: dict[str, Any], token: str, timeout: float | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    test = os.environ.get("ANY_TEST_CLOUD_KEY")
    if test and os.environ.get("ANY_TEST_CLOUD_URL") and url != _OFFICIAL_ENDPOINT:
        headers["X-AnY-Test-Key"] = test
    eff_timeout = 16.0 if timeout is None else float(timeout)
    body = json.dumps(payload).encode()
    pooled = None
    if build_opener is _DEFAULT_BUILD_OPENER:
        pooled = _pooled_post(url, body, headers, eff_timeout)
    if pooled is not None:
        status, raw = pooled
    else:
        request = Request(url, body, headers, method="POST")
        try:
            with build_opener(NoRedirect).open(request, timeout=eff_timeout) as response:
                status, raw = response.status, response.read(65537)
        except HTTPError as response:
            with response:
                status, raw = response.code, response.read(65537)
    if len(raw) > 65536:
        raise ValueError("Cloud response too large")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Invalid cloud response")
    return status, result


def has_active_oauth() -> bool:
    with _LOCK:
        attempt = _oauth
        if not attempt:
            return False
        now = time.monotonic()
        if attempt.expires <= now:
            return False
        if not attempt.code and not attempt.error:
            return True
        return attempt.callback_at > 0 and (now - attempt.callback_at) <= 20.0


def accept_oauth_callback_detail(nonce: str, query: dict[str, list[str]]) -> dict[str, Any]:
    invalid = {
        "accepted": False,
        "outcome": "invalid",
        "attempt_id": "",
        "provider": "",
        "desktop_return": False,
    }
    with _LOCK:
        attempt = _oauth
        if (not attempt or attempt.expires <= time.monotonic() or attempt.code or attempt.error
                or not re.fullmatch(r"[\w-]{43}", nonce, re.ASCII)
                or not secrets.compare_digest(attempt.nonce, nonce)):
            return invalid
        codes, errors = query.get("code", []), query.get("error", [])
        if len(codes) == 1 and not errors and re.fullmatch(r"[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}", codes[0], re.I | re.ASCII):
            attempt.code = codes[0]
            attempt.callback_at = time.monotonic()
            return {
                "accepted": True,
                "outcome": "ok",
                "attempt_id": attempt.id,
                "provider": attempt.provider,
                "desktop_return": attempt.client == "desktop",
            }
        if not codes and len(errors) == 1 and errors[0]:
            cancelled = errors[0] == "access_denied"
            attempt.error = "oauth_cancelled" if cancelled else "oauth_failed"
            attempt.callback_at = time.monotonic()
            return {
                "accepted": True,
                "outcome": "cancelled" if cancelled else "failed",
                "attempt_id": attempt.id,
                "provider": attempt.provider,
                "desktop_return": attempt.client == "desktop",
            }
        return invalid


def accept_oauth_callback(nonce: str, query: dict[str, list[str]]) -> bool:
    return bool(accept_oauth_callback_detail(nonce, query)["accepted"])


def _open_oauth_browser(attempt: OAuthAttempt, authorize: str) -> None:
    try:
        opened = webbrowser.open(authorize)
    except (OSError, webbrowser.Error):
        opened = False
    if opened:
        return
    with _LOCK:
        if _oauth is attempt and not attempt.code and not attempt.error:
            attempt.error = "browser_unavailable"


def _handle_oauth(action: str, data: dict[str, Any], url: str, port: int) -> tuple[int, dict[str, Any]]:
    global _oauth, _attempt
    attempt: OAuthAttempt | None
    if action == "oauth_start":
        provider, consent = data.get("provider"), data.get("consent")
        if provider not in ("google", "azure", "github") or not isinstance(consent, str) or not port:
            return 400, {"error": "invalid_request"}
        state = _state()
        if state.get("endpoint") == url and state.get("token"):
            return 409, {"error": "already_signed_in"}
        raw_client = data.get("client")
        client_kind = raw_client if raw_client in ("desktop", "web", "cli") else "web"
        attempt = OAuthAttempt(secrets.token_urlsafe(18), secrets.token_urlsafe(32), url,
                               consent, secrets.token_urlsafe(48), time.monotonic() + 300,
                               provider=provider, client=client_kind)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode()).digest()).decode().rstrip("=")
        if client_kind == "cli" and data.get("device_flow"):
            status, result = _call(url, {
                "action": "cli_create", "provider": provider, "consent": consent,
                "installation": state["installation"], "name": state["name"], "code_challenge": challenge,
            }, "")
            if result.get("error"):
                return status, {"error": result["error"]}
            attempt.poll_key = result.get("key", "")
            if not attempt.poll_key or not result.get("url") or not result.get("user_code"):
                return 502, {"error": "cloud_unavailable"}
            _oauth = attempt
            _attempt = None
            return 200, {"attempt": attempt.id, "url": result["url"], "user_code": result["user_code"]}
        status, result = _call(url, {
            "action": "oauth_start", "provider": provider, "consent": consent,
            "redirect_to": f"http://127.0.0.1:{port}{OAUTH_CALLBACK}{attempt.nonce}",
            "code_challenge": challenge,
        }, "")
        if result.get("error"):
            return status, {"error": result["error"]}
        authorize = result.get("authorize", "")
        if not isinstance(authorize, str):
            return 502, {"error": "cloud_unavailable"}
        parsed = urlsplit(authorize)
        local_http = parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and urlsplit(url).scheme == "http"
        if (not parsed.hostname or parsed.username or parsed.password or parsed.fragment
                or parsed.path != "/auth/v1/authorize" or not (parsed.scheme == "https" or local_http)):
            return 502, {"error": "cloud_unavailable"}
        _oauth = attempt
        _attempt = None
        threading.Thread(target=_open_oauth_browser, args=(attempt, authorize), daemon=True).start()
        response: dict[str, Any] = {"attempt": attempt.id}
        if port != 8765 and not os.environ.get("ANY_TEST_CLOUD_URL"):
            response["port_warning"] = True
        return 200, response

    attempt = _oauth
    if not attempt or attempt.endpoint != url or attempt.id != data.get("attempt"):
        return 200, {"error": "oauth_expired"}
    if action == "oauth_cancel":
        _oauth = None
        if attempt.poll_key:
            _call(url, {"action": "cli_cancel", "key": attempt.poll_key}, "")
        return 200, {"ok": True}
    if attempt.poll_key and attempt.expires > time.monotonic():
        status, result = _call(url, {"action": "cli_poll", "key": attempt.poll_key}, "")
        if result.get("error"):
            return status, {"error": result["error"]}
        attempt.code = result.get("code", "")
    if not attempt.error and not attempt.code and attempt.expires > time.monotonic():
        return 200, {"status": "pending"}
    _oauth = None
    if attempt.error:
        return 200, {"error": attempt.error}
    if attempt.expires <= time.monotonic():
        return 200, {"error": "oauth_expired"}
    state = _state()
    status, result = _call(url, {
        "action": "oauth_exchange", "code": attempt.code, "verifier": attempt.verifier,
        "consent": attempt.consent, "installation": state["installation"], "name": state["name"],
    }, "")
    _finish_login(state, url, result, consent=attempt.consent)
    return status, result


def _cache_identity(state, result):
    account = result.get("account") or result.get("account_id")
    if isinstance(account, str) and account:
        state["account_id"] = account
        state["label"] = str(result.get("display_name") or result.get("handle") or "").strip()[:80]


def _clear_identity(state):
    for field in ("account_id", "label", "email"):
        state.pop(field, None)


def _finish_login(state: dict[str, Any], url: str, result: dict[str, Any], *, consent: str = "") -> bool:
    global _attempt, _oauth
    token = result.pop("token", None)
    if token and not result.get("error"):
        _clear_identity(state)
        _cache_identity(state, result)
        state.update(token=token, endpoint=url)
        if consent:
            state["consent_version"] = consent
        else:
            state.pop("consent_version", None)
        _save(state)
        _attempt = _oauth = None
        result["signed_in"] = True
        return True
    return False


def local_status() -> dict[str, Any]:
    """Return local cached cloud sign-in metadata without network I/O."""
    url = endpoint()
    with _LOCK:
        state = _state()
    matched = bool(url and state.get("endpoint") == url and state.get("token"))
    account = str(state.get("account_id") or "") if matched else ""
    return {
        "signed_in": matched,
        "session_ref": _session_ref(str(state["token"])) if matched else "",
        "installation": str(state.get("installation") or ""),
        "name": str(state.get("name") or ""),
        "label": str(state.get("label") or account[:8]) if account else "",
        "account_id": account,
        "endpoint": str(state.get("endpoint") or ""),
    }


def is_account_id(value: str) -> bool:
    try:
        return str(UUID(value)) == value.lower()
    except ValueError:
        return False


def account_snapshot() -> dict[str, Any]:
    """Backfill old installations before writing account-bound records."""
    status = local_status()
    if status["signed_in"] and not status["account_id"]:
        social_request("profile_get", {"session_ref": status["session_ref"]})
        refreshed = local_status()
        if refreshed["session_ref"] == status["session_ref"]:
            return refreshed
    return status


def installation_id() -> str:
    with _LOCK:
        return str(_state().get("installation") or "")


def workspace_request(action: str, data: dict[str, Any] | None = None, *, timeout: float | None = None) -> tuple[int, dict[str, Any]]:
    allowed = {
        "workspace_host_register", "workspace_host_heartbeat", "workspace_host_offline",
        "workspace_host_policy", "workspace_hosts", "workspace_access_prepare",
        "workspace_trust_send", "workspace_trust_verify", "workspace_trust_approve",
        "workspace_access_issue", "workspace_access_redeem", "workspace_session_check",
    }
    if action not in allowed:
        return 400, {"error": "invalid_request"}
    url = endpoint()
    if not url:
        return 503, {"error": "channel_unavailable"}
    with _LOCK:
        state = _state()
        if state.get("endpoint") != url:
            return 401, {"error": "signed_out"}
        token = str(state.get("token") or "")
        label = str(state.get("name") or "")
    if not token:
        return 401, {"error": "signed_out"}
    payload = dict(data or {})
    if label and action in ("workspace_host_register", "workspace_host_heartbeat", "workspace_host_policy") and not payload.get("label"):
        payload["label"] = label
    payload["action"] = action
    try:
        status, result = _call(url, payload, token, timeout=timeout)
    except (OSError, ValueError, URLError):
        return 503, {"error": "cloud_unavailable"}
    expired = False
    if status == 401:
        with _LOCK:
            cur = _state()
            if str(cur.get("token") or "") == token and cur.get("endpoint") == url:
                cur.pop("token", None)
                cur.pop("consent_version", None)
                _save(cur)
                expired = True
    if expired:
        _emit_relay_hook("expired", {})
    return status, result


def relay_request(action: str, data: dict[str, Any] | None = None, *, timeout: float | None = None) -> tuple[int, dict[str, Any]]:
    if action not in ("relay_lease", "relay_heartbeat", "relay_offline"):
        return 400, {"error": "invalid_request"}
    url = endpoint()
    if not url:
        return 503, {"error": "channel_unavailable"}
    with _LOCK:
        state = _state()
        if state.get("endpoint") != url:
            return 401, {"error": "signed_out"}
        token = str(state.get("token") or "")
        label = str(state.get("name") or "")
    if not token:
        return 401, {"error": "signed_out"}
    payload = dict(data or {})
    if label and not payload.get("label"):
        payload["label"] = label
    payload["action"] = action
    try:
        status, result = _call(url, payload, token, timeout=timeout)
    except (OSError, ValueError, URLError):
        return 503, {"error": "cloud_unavailable"}
    expired = False
    if status == 401:
        with _LOCK:
            cur = _state()
            if str(cur.get("token") or "") == token and cur.get("endpoint") == url:
                cur.pop("token", None)
                cur.pop("consent_version", None)
                _save(cur)
                expired = True
    if expired:
        _emit_relay_hook("expired", {})
    return status, result


def _normalize_social(payload):
    field = {"social_friend_request_send": "target", "social_user_lookup": "query",
             "social_profile_set": "handle"}.get(payload["action"])
    if field and isinstance(payload.get(field), str):
        payload[field] = payload[field].strip().removeprefix("@").strip()


def _account_request(action, data, token_override, timeout):
    url = endpoint()
    if not url:
        return 503, {"error": "cloud_unavailable"}
    payload = dict(data or {}, action=action)
    _normalize_social(payload)
    expected = payload.pop("session_ref", None)
    token = token_override.strip()
    if not token:
        with _LOCK:
            state = _state()
            token = str(state.get("token") or "") if state.get("endpoint") == url else ""
            if expected is not None and expected != _session_ref(token):
                return 409, {"error": "session_changed"}
    if not token:
        return 401, {"error": "signed_out"}
    try:
        status, result = _call(url, payload, token, timeout=timeout)
        hook_expired = False
        expired_account = ""
        if not token_override.strip():
            with _LOCK:
                state = _state()
                if state.get("endpoint") != url or state.get("token") != token or endpoint() != url:
                    return 409, {"error": "session_changed"}
                if status == 401:
                    expired_account = str(state.get("account_id") or "")
                    _clear_identity(state)
                    state.pop("token", None)
                    state.pop("consent_version", None)
                    _save(state)
                    hook_expired = True
                elif action == "social_profile_get" and status == 200 and result.get("ok") and not state.get("account_id"):
                    _cache_identity(state, result)
                    _save(state)
        if hook_expired:
            _emit_relay_hook("expired", {"account_id": expired_account})
        return status, result
    except (OSError, ValueError, URLError):
        return 503, {"error": "cloud_unavailable"}


def social_request(action: str, data: dict[str, Any] | None = None, *, token_override: str = "", timeout: float = 10.0) -> tuple[int, dict[str, Any]]:
    return _account_request("social_" + action.removeprefix("social_"), data, token_override, timeout)


def share_request(action: str, data: dict[str, Any] | None = None, *, token_override: str = "", timeout: float = 10.0) -> tuple[int, dict[str, Any]]:
    return _account_request("share_" + action.removeprefix("share_"), data, token_override, timeout)


def host_request(action, payload, url, *, signed_in, timeout: float | None = None):
    if not url or url != endpoint():
        return 409, {"error": "云端地址与该主机的登记不一致"}
    token = ""
    if signed_in:
        with _LOCK:
            state = _state()
            if state.get("endpoint") == url:
                token = str(state.get("token") or "")
        if not token:
            return 401, {"error": "请先登录云账号"}
    try:
        return _call(url, {**payload, "action": action}, token, timeout=timeout)
    except (OSError, ValueError, URLError):
        return 503, {"error": "无法连接云端主机服务"}


def handle(data: dict[str, Any], *, callback_port: int = 0) -> tuple[int, dict[str, Any]]:
    action = data.get("action")
    if not isinstance(action, str) or action not in _ACTION_FIELDS:
        return 400, {"error": "invalid_request"}
    url = endpoint()
    if not url:
        if action == "capabilities":
            return 200, {"enabled": False}
        return 503, {"error": "channel_unavailable"}
    try:
        # Serialize claims on this installation so concurrent sign-ins cannot
        # rotate the device token out from under a successful response.
        with _LOCK if action in _LOGIN_ACTIONS else nullcontext():
            if action in _OAUTH_ACTIONS:
                device_flow = bool(_oauth and _oauth.poll_key)
                status, result = _handle_oauth(action, data, url, callback_port)
                signed_in_event = action == "oauth_poll" and bool(result.get("signed_in"))
                consent_used = session_consent_version() if signed_in_event and not device_flow else ""
            else:
                return _relay(action, data, url)
        if signed_in_event:
            _emit_relay_hook("login", {"consent_version": consent_used})
        return status, result
    except (OSError, ValueError, URLError):
        return 503, {"error": "cloud_unavailable"}


def _host_ref(token: str, installation: str) -> str:
    # Correlate discovery records only inside the signed-in installation.
    if not token or not installation:
        return ""
    return hmac.new(token.encode(), ("host/" + installation).encode(), "sha256").hexdigest()[:32]


def host_ref(installation: str) -> str:
    with _LOCK:
        state = _state()
        return _host_ref(str(state.get("token") or ""), installation)


def _discovery_view(action: str, result: dict, token: str, current: str, ref: Any) -> tuple[int, dict]:
    from . import network_settings
    rows = []
    for h in result.get("hosts") or []:
        if not isinstance(h, dict):
            continue
        installation = str(h.get("installation") or h.get("id") or "")
        key = _host_ref(token, installation)
        if action == "resolve_host":
            if not key or key != ref or installation == current or not h.get("online"):
                continue
            try:
                origin = network_settings.clean_base_url(h.get("public_url"))
            except network_settings.NetworkSettingsError:
                origin = ""
            if not origin.startswith("https://"):
                break
            return 200, {"origin": origin, "service_source": "managed"}
        item = {
            "host_ref": key, "current": installation == current or bool(h.get("current")),
            "label": str(h.get("label") or "AnY")[:60], "online": bool(h.get("online")),
            "last_seen": h.get("last_seen") or "",
        }
        if action == "workspace_hosts":
            item.update({k: h[k] for k in ("host_id", "sharing_mode", "allow_ai", "allow_create", "status") if k in h})
        rows.append(item)
    if action == "resolve_host":
        return 409, {"error": "host_offline"}
    return 200, {"hosts": rows, "trusted": bool(result.get("trusted"))}


def _session_ref(token: str) -> str:
    """Local concurrency check for views sharing this backend. Never sent upstream."""
    return hmac.new(token.encode(), b"any/cloud/session", "sha256").hexdigest()[:32] if token else ""


def _relay(action: str, data: dict[str, Any], url: str) -> tuple[int, dict[str, Any]]:
    global _attempt, _CAPS_CACHE
    payload = {key: data[key] for key in _ACTION_FIELDS[action] if key in data}
    if action.startswith("social_"):
        return social_request(action, dict(payload, session_ref=data.get("session_ref")))
    if action == "sync":
        prefs = payload.get("preferences")
        if (not isinstance(prefs, dict) or not prefs
                or any(key not in _PREFERENCES or value not in _PREFERENCES[key] for key, value in prefs.items())
                or type(payload.get("version")) is not int):
            return 400, {"error": "invalid_request"}
    if action == "rename":
        name = payload.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
            return 400, {"error": "invalid_request"}
        payload["name"] = name.strip()
    payload["action"] = "hosts" if action == "resolve_host" else action
    try:
        with _LOCK:
            state = _state()
            if state.get("endpoint") != url:
                state.pop("token", None)
            old_token = str(state.get("token") or "")
            if "session_ref" in data and data["session_ref"] != _session_ref(old_token):
                return 409, {"error": "session_changed"}
            attempt = _attempt
            if action == "qr_create":
                attempt = {
                    "local_id": secrets.token_urlsafe(18),
                    "endpoint": url,
                    "token": old_token,
                    "consent": str(payload.get("consent") or ""),
                }
                _attempt = attempt
            if action == "qr_poll":
                if (not attempt or attempt["endpoint"] != url or attempt["token"] != old_token
                        or attempt["local_id"] != data.get("attempt") or "id" not in attempt):
                    return 200, {"status": "expired"}
                payload.update(id=attempt["id"], key=attempt["key"])
            if action in ("qr_create", "sms_verify", "sms_bind", "email_verify", "host_recovery_login"):
                payload.update(installation=state["installation"], name=state["name"])
            if action == "email_verify" and old_token:
                return 409, {"error": "already_signed_in"}
            if action == "session" and not old_token:
                return 401, {"error": "signed_out"}
            caps_key = (url, bool(old_token), str(state.get("name") or "")) if action == "capabilities" else None
        if caps_key is not None and not os.environ.get("ANY_TEST_CLOUD_URL"):
            with _CAPS_LOCK:
                cached = _CAPS_CACHE
            if cached is not None and cached[0] == caps_key and (time.monotonic() - cached[1]) < _CAPS_TTL:
                return 200, dict(cached[2])
        status, result = _call(url, payload, old_token)
        hook_event = ""
        hook_info: dict[str, Any] = {}
        with _LOCK:
            state = _state()
            same_session = str(state.get("token") or "") == old_token and state.get("endpoint") == url
            if old_token and not same_session and action not in _LOGIN_ACTIONS:
                # Concurrent session probes can finish after another probe has
                # already cleared a revoked token. There is no new account.
                if not state.get("token"):
                    return 401, {"error": "signed_out"}
                return 409, {"error": "session_changed"}
            if action == "session" and status == 200 and result.get("account"):
                updated = dict(state)
                _cache_identity(updated, result)
                if updated != state:
                    state = updated
                    _save(state)
                result["session_ref"] = _session_ref(old_token)
            if action in ("hosts", "resolve_host", "workspace_hosts") and status != 401:
                if not old_token or not same_session:
                    return 401, {"error": "signed_out"}
                if status != 200 or result.get("error"):
                    return 503, {"error": "cloud_unavailable"}
                return _discovery_view(action, result, old_token, state["installation"], data.get("host_ref"))
            if action == "capabilities" and status == 200:
                result = {k: result[k] for k in ("wechat", "sms", "email", "device_reauth", "workspace_access",
                          "agent_shares", "oauth", "pairing", "relay", "relay_sharing", "test", "consent_version") if k in result}
                result.update(enabled=True, signed_in=same_session and bool(old_token), name=state["name"])
                if caps_key is not None and not os.environ.get("ANY_TEST_CLOUD_URL"):
                    with _CAPS_LOCK:
                        _CAPS_CACHE = (caps_key, time.monotonic(), dict(result))
            if status == 401 and old_token and same_session:
                hook_info["account_id"] = state.get("account_id", "")
                _clear_identity(state)
                state.pop("token", None)
                state.pop("consent_version", None)
                _save(state)
                hook_event = "expired"
            if action == "qr_create" and not result.get("error"):
                if attempt is None or attempt is not _attempt or not result.get("id") or not result.get("key"):
                    return 200, {"status": "expired"}
                attempt.update(id=result.pop("id"), key=result.pop("key"))
                result["attempt"] = attempt["local_id"]
            if action in ("qr_poll", "sms_verify", "email_verify", "host_recovery_login"):
                if action == "qr_poll" and (attempt is not _attempt or (old_token and not same_session)):
                    return 200, {"status": "expired"}
                consent_used = str(payload.get("consent") or (attempt.get("consent") if attempt else "") or "")
                if _finish_login(state, url, result, consent=consent_used):
                    hook_event = "login"
                    # Terminal sign-in does not opt into changing network exposure.
                    cli_email = action == "email_verify" and data.get("client") == "cli"
                    hook_info = {"consent_version": "" if cli_email else consent_used}
            else:
                result.pop("token", None)
            if same_session and result.get("ok"):
                if action == "logout" or (action == "revoke" and result.get("current")):
                    hook_info["account_id"] = state.get("account_id", "")
                    _clear_identity(state)
                    state.pop("token", None)
                    state.pop("consent_version", None)
                    _attempt = None
                    _save(state)
                    hook_event = "logout"
                if action == "rename":
                    state["name"] = payload["name"]
                    _save(state)
        if hook_event:
            _emit_relay_hook(hook_event, hook_info)
        return status, result
    except (OSError, ValueError, URLError):
        return 503, {"error": "cloud_unavailable"}


__getattr__ = common.legacy_path  # legacy path imports
