"""Browser, host, device, guest and trust checks."""
import hmac
import ssl
import time
from email.utils import formatdate
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from . import access, devices, network_settings, registry

if TYPE_CHECKING:
    from .web import Handler


def _from_browser(self: "Handler"):
    """管理员能力：进程内令牌，或请求头里的有效设备凭证。cookie 和 ws_ 跨设备会话令牌不在这里放行。"""
    from . import web
    self._auth_failure = ""
    tok = self.headers.get("X-RT-Token") or ""
    if not tok:
        return False
    if tok.startswith("ws_"):
        self._auth_failure = "workspace_scope"
        return False
    if hmac.compare_digest(tok.encode("utf-8"), web.RT_TOKEN.encode("utf-8")):
        if not self._is_local_owner():
            return False
        self._device_id = ""
        self._personal_device = False
        self._read_only_device = False
        return True
    status, device = self._verify_device_token(tok)
    if status != "ok" or not device:
        if tok.startswith("dev_"):
            self._auth_failure = "cloud_offline" if status == "cloud_offline" else "revoked"
        return False
    self._device_id = device["id"]
    self._read_only_device = device["read_only"]
    self._personal_device = device["personal"] and not self._read_only_device
    return True


def _verify_device_token(self: "Handler", token):
    status, device = devices.verify_detail(token)
    if status == "cloud_offline":
        from . import cloud_host
        cloud_host.ensure_current(timeout=3.0)
        status, device = devices.verify_detail(token)
    return status, device


def _is_shared_suffix_host(raw_host: str) -> bool:
    for item in str(raw_host or "").split(","):
        host = item.strip().lower()
        if not host:
            continue
        if host.startswith("["):
            host = host.split("]", 1)[0].lstrip("[")
        else:
            host = host.split(":", 1)[0]
        host = host.rstrip(".")
        if host in ("sslip.io", "nip.io") or host.endswith(".sslip.io") or host.endswith(".nip.io"):
            return True
    return False


def _cookies(self: "Handler"):
    out = {}
    headers_list = self.headers.get_all("Cookie") if hasattr(self.headers, "get_all") else None
    cookie_lines = headers_list if headers_list else ([self.headers.get("Cookie")] if self.headers.get("Cookie") else [])
    for line in cookie_lines:
        for part in str(line or "").split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name and name not in out:
                out[name] = value
    return out


def _owner_cookie(self: "Handler"):
    from . import web
    return self._cookies().get("rt_owner") == web.RT_TOKEN


def _device_cookie_info(self: "Handler"):
    cookies = self._cookies()
    if self._https():
        token = cookies.get("__Host-any_device") or ""
        if not token:
            xfh = self.headers.get("X-Forwarded-Host") or ""
            hdr_host = self.headers.get("Host") or ""
            if not _is_shared_suffix_host(xfh) and not _is_shared_suffix_host(hdr_host):
                token = cookies.get("any_device") or cookies.get("cojam_device") or ""
    else:
        token = cookies.get("any_device") or cookies.get("cojam_device") or ""
    if not token:
        return "", None
    status, device = self._verify_device_token(token)
    return (token, device) if status == "ok" and device else ("", None)


def _device_cookie(self: "Handler"):
    token, _ = self._device_cookie_info()
    return token


def _is_local_owner(self: "Handler"):
    host = (self.headers.get("Host") or "").split(":")[0].lower()
    forwarded = any(self.headers.get(h) for h in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP"))
    return (not forwarded and self.client_address[0] in ("127.0.0.1", "::1")
            and host in ("localhost", "127.0.0.1"))


def _is_host_owner(self: "Handler"):
    return self._is_local_owner() and not getattr(self, "_device_id", "")


def _can_manage_collaboration(self: "Handler"):
    return self._is_host_owner() or bool(getattr(self, "_personal_device", False))


def _can_expand_trust(self: "Handler", data):
    return self._is_host_owner() or (self._can_manage_collaboration() and self._secure_device_channel()
                                     and devices.verify_approval_key(data.get("approval_key")))


def _check_external_work_grants(self: "Handler", data, previous=None):
    permissions = data.get("permissions")
    if not isinstance(permissions, dict) or self._is_host_owner():
        return True
    expands = any(isinstance(value, dict) and value.get("work") is True
                  and (registry.get(pid) or {}).get("driver") == "external"
                  and (previous is None or not access.permissions(previous, pid)["work"])
                  for pid, value in permissions.items())
    return not expands or self._can_expand_trust(data)


def _secure_device_channel(self: "Handler"):
    return isinstance(self.connection, ssl.SSLSocket) or (
        self.client_address[0] in ("127.0.0.1", "::1") and self._https())


def _https(self: "Handler"):
    return isinstance(self.connection, ssl.SSLSocket) or (
        self.client_address[0] in ("127.0.0.1", "::1")
        and (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
    )


def _client_ip(self: "Handler"):
    peer = str(self.client_address[0] or "")
    if peer in ("127.0.0.1", "::1"):
        forwarded = (self.headers.get("X-Forwarded-For") or self.headers.get("X-Real-IP") or "").strip()
        if forwarded:
            first = forwarded.split(",", 1)[0].strip()
            if first:
                return first[:64]
    return peer[:64]


def _network_snapshot(self: "Handler"):
    from . import cloud_account, cloud_relay
    signed_in = cloud_account.is_signed_in()
    cfg = network_settings.load()
    legacy_opt_in = (
        signed_in
        and cfg["mode"] == network_settings.DEFAULT_MODE
        and not cfg.get("mode_explicit")
        and cloud_account.session_consent_version() != network_settings.RELAY_CONSENT_VERSION
    )
    snapshot = network_settings.snapshot(
        lan_url=getattr(self.server, "lan_url", None),
        tailscale_url=getattr(self.server, "tailscale_url", None),
        tailscale_serve_url=getattr(self.server, "tailscale_serve_url", None),
        relay_status=cloud_relay.status(),
        cloud_signed_in=signed_in,
        legacy_relay_opt_in=legacy_opt_in,
    )

    snapshot.update(device_ttl_seconds=devices.DEVICE_TTL,
                    device_ttl_options=sorted(devices.DEVICE_LINK_TTLS),
                    code_ttl_seconds=devices.CODE_TTL)
    return snapshot


def _remote_blocked(self: "Handler"):
    return not self._is_local_owner() and network_settings.load()["mode"] == "local_only"


def _default_remote_base(self: "Handler"):
    from . import cloud_account, cloud_relay
    return network_settings.preferred_public_base(
        lan_url=getattr(self.server, "lan_url", None),
        tailscale_url=getattr(self.server, "tailscale_url", None),
        tailscale_serve_url=getattr(self.server, "tailscale_serve_url", None),
        relay_url=cloud_relay.public_url(),
        cloud_signed_in=cloud_account.is_signed_in(),
    )


def _device_cookie_header(self: "Handler", token, expires_at):
    # Browser storage has its own limits even for a credential with no deadline.
    now = int(time.time())
    remaining = 31536000 if expires_at is None else max(0, int(expires_at) - now)
    expires_http = formatdate(now + remaining, usegmt=True)
    cookie_name = "__Host-any_device" if self._https() else "any_device"
    parts = [
        cookie_name + "=" + token,
        "HttpOnly",
        "SameSite=Lax",
        "Path=/",
        "Max-Age=" + str(remaining),
        "Expires=" + expires_http,
    ]
    if self._https():
        parts.append("Secure")
    return "; ".join(parts)


def _safe_next_path(value):
    text = str(value or "").strip()
    if not text or not text.startswith("/") or text.startswith("//") or "\\" in text or any(ord(c) < 32 for c in text):
        return "/"
    return text


def _base_url(value):
    try:
        url = urlsplit(str(value or "").strip())
    except ValueError:
        return ""
    if url.scheme not in ("http", "https") or not url.netloc:
        return ""
    if url.username or url.password or url.query or url.fragment or url.path not in ("", "/"):
        return ""
    return "%s://%s" % (url.scheme, url.netloc)


def _bearer(self: "Handler"):
    a = self.headers.get("Authorization") or ""
    if a.lower().startswith("bearer "):
        return a[7:].strip()
    return (self.headers.get("X-Bridge-Key") or "").strip()

# ---------- 静态 ----------


def authorize_write(self: "Handler", path: str) -> bool:
    if path in {"/api/agents/config", "/api/agents/config/mcp", "/api/agents/config/desktop", "/api/server/exit", "/api/server/stop", "/api/rooms/delete",
                "/api/devices/code/cancel", "/api/devices/management-keys", "/api/devices/resume", "/api/devices/link", "/api/devices/config", "/api/discovery/trust",
                "/api/devices/workers/create", "/api/devices/workers/revoke",
                "/api/agents/guest-runner", "/api/agents/transfer", "/api/agents/accept-transfer",
                "/api/devices/cloud/bind", "/api/devices/cloud/recover",
                "/api/discovery/connect", "/api/discovery/prepare", "/api/settings/connection", "/api/settings/network", "/api/settings/network/relay/reconnect", "/api/settings/network/test", "/api/settings/app", "/api/settings/app/reset", "/api/data/export",
                "/api/contacts/key", "/api/claims/release", "/api/claims/mine"} and not self._is_host_owner():
        self._json(403, {"error": "请在运行 AnY 的电脑上进行此操作"})
        return False
    if path in {"/api/invites", "/api/invites/revoke", "/api/guests/remove", "/api/devices/code", "/api/devices/approve",
                "/api/devices/pending/approve", "/api/devices/pending/reject",
                "/api/devices/revoke", "/api/devices/pause", "/api/projects/delete", "/api/rooms/move", "/api/rooms/archive",
                "/api/trash/restore", "/api/trash/purge"} and not self._can_manage_collaboration():
        self._json(403, {"error": "请使用有管理权限的个人设备"})
        return False
    return True
