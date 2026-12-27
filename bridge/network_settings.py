"""网络与对外访问模式设置（4 档统一模型：仅本机 / 直连 / 自定义域名 / 官方云中继）。"""
from __future__ import annotations

import os
import re
import threading
from urllib.parse import urlsplit

from . import common
from .common import read_json, write_json

LOCK = threading.RLock()

NETWORK_MODES = ("local_only", "direct", "custom_domain", "cloud_relay")
DEFAULT_MODE = "direct"
RELAY_CONSENT_VERSION = "2026-12-relay"

_DEFAULT_HOST_RE = re.compile(r"^(laptop|desktop|win|windows|pc|macbook|imac|mbp)-[a-z0-9_-]+$", re.I)


class NetworkSettingsError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _path() -> str:
    return os.path.join(common.LOG_DIR, "network_settings.json")


def clean_base_url(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if "\\" in text or any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise NetworkSettingsError(400, "访问地址格式无效，请填写如 https://any.example.com 的完整根地址")
    try:
        parsed = urlsplit(text)
        port = parsed.port
    except ValueError as error:
        raise NetworkSettingsError(400, "访问地址格式无效，请填写如 https://any.example.com 的完整根地址") from error
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or port == 0
    ):
        raise NetworkSettingsError(400, "访问地址必须是纯根地址（例如 https://any.example.com），不能包含路径、参数或账号密码")
    return f"{parsed.scheme}://{parsed.netloc}"


def load() -> dict:
    with LOCK:
        raw = read_json(_path(), {})
        if not isinstance(raw, dict):
            raw = {}
        mode = str(raw.get("mode") or DEFAULT_MODE).strip().lower()
        if mode not in NETWORK_MODES:
            mode = DEFAULT_MODE
        custom = ""
        try:
            custom = clean_base_url(raw.get("custom_base_url"))
        except NetworkSettingsError:
            custom = ""
        mode_explicit_raw = raw.get("mode_explicit")
        mode_explicit = mode_explicit_raw if isinstance(mode_explicit_raw, bool) else (mode != DEFAULT_MODE)
        return {
            "mode": mode,
            "custom_base_url": custom,
            "mode_explicit": mode_explicit,
            "cloud_relay_ready": True,
        }


def save(
    *,
    mode: str | None = None,
    custom_base_url: str | None = None,
    mode_explicit: bool = True,
    cloud_signed_in: bool | None = None,
) -> dict:
    with LOCK:
        current = load()
        next_mode = current["mode"]
        next_explicit = bool(current.get("mode_explicit"))
        if mode is not None:
            candidate = str(mode).strip().lower()
            if candidate not in NETWORK_MODES:
                raise NetworkSettingsError(400, "无效的网络模式，可选：local_only、direct、custom_domain、cloud_relay")
            if candidate == "cloud_relay":
                if cloud_signed_in is None:
                    from . import cloud_account
                    signed_in = cloud_account.is_signed_in()
                else:
                    signed_in = bool(cloud_signed_in)
                if not signed_in:
                    raise NetworkSettingsError(400, "请先登录 AnY 云账号后再开启云中继")
            next_mode = candidate
            next_explicit = bool(mode_explicit)
        next_custom = current["custom_base_url"]
        if custom_base_url is not None:
            next_custom = clean_base_url(custom_base_url)
        if next_mode == "custom_domain" and not next_custom:
            raise NetworkSettingsError(400, "选择自定义域名 / 反向代理前，请先填写对外访问地址（如 https://any.example.com）")
        data = {
            "mode": next_mode,
            "custom_base_url": next_custom,
            "mode_explicit": next_explicit,
        }
        os.makedirs(common.LOG_DIR, exist_ok=True)
        write_json(_path(), data)
        return {**data, "cloud_relay_ready": True}


def auto_activate_on_login(consent_version: str) -> bool:
    """Auto-enable cloud_relay only for fresh consent logins when user hasn't locked a mode."""
    if str(consent_version or "").strip() != RELAY_CONSENT_VERSION:
        return False
    with LOCK:
        current = load()
        if current["mode"] != DEFAULT_MODE or current["mode_explicit"]:
            return False
        save(mode="cloud_relay", mode_explicit=False, cloud_signed_in=True)
        return True


def handle_sign_out() -> dict:
    """Revert auto-activated cloud_relay back to direct; preserve explicit cloud_relay choice."""
    with LOCK:
        current = load()
        if current["mode"] == "cloud_relay" and not current["mode_explicit"]:
            return save(mode=DEFAULT_MODE, mode_explicit=False)
        return current


def preferred_public_base(
    *,
    lan_url: str | None = None,
    tailscale_url: str | None = None,
    tailscale_serve_url: str | None = None,
    relay_url: str | None = None,
    cloud_signed_in: bool | None = None,
    settings: dict | None = None,
) -> str:
    cfg = settings if isinstance(settings, dict) else load()
    mode = cfg.get("mode") or DEFAULT_MODE
    if mode == "local_only":
        return ""
    if mode == "cloud_relay":
        if cloud_signed_in is False:
            return ""
        return str(relay_url or "").rstrip("/")
    if mode == "custom_domain" and cfg.get("custom_base_url"):
        return str(cfg["custom_base_url"]).rstrip("/")
    for candidate in (tailscale_serve_url, tailscale_url, lan_url):
        if candidate and str(candidate).startswith("https://"):
            return str(candidate).rstrip("/")
    for candidate in (lan_url, tailscale_url):
        if candidate:
            return str(candidate).rstrip("/")
    return ""


def sharing_origin(requested: str | None = "") -> tuple[str, bool]:
    """Resolve a manual origin or a product gateway before creating any credential."""
    base = clean_base_url(requested)
    if load()["mode"] != "cloud_relay":
        return base, False
    from . import cloud_relay
    gateway = cloud_relay.share_base()
    # Old clients may echo the last automatic address. Compare exact origins
    # with the active lease, never classify user deployments by a DNS suffix.
    if base and base.lower() not in {gateway.lower(), cloud_relay.public_url().lower().rstrip("/")}:
        return base, False
    if not gateway:
        raise NetworkSettingsError(409, "远程分享入口暂不可用，请使用同账号会话、局域网或自建地址（R402）。")
    return gateway, True


def hostname_privacy_hint(url: str | None) -> dict | None:
    text = str(url or "").strip()
    if not text:
        return None
    try:
        host = (urlsplit(text).hostname or "").lower()
    except ValueError:
        return None
    if not host.endswith(".ts.net"):
        return None
    label = host.split(".", 1)[0]
    if _DEFAULT_HOST_RE.match(label):
        return {
            "hostname": host,
            "machine_label": label,
            "message": f"地址含默认设备名「{label}」，可改名或填写自定义域名隐藏。",
        }
    return None


# Internal tunnel addresses and errors must not cross the status API boundary.
# Codes are stable across languages so support can identify a failure category.
RELAY_STATES = {
    "disabled": ("未启用", "Disabled", "", ""),
    "connecting": ("正在连接", "Connecting", "", ""),
    "connected": ("已连接", "Connected", "", ""),
    "reconnecting": ("正在恢复连接", "Reconnecting", "R101", "连接中断，正在自动重试。"),
    "signed_out": ("需要登录", "Sign in required", "R201", "请重新登录 AnY 账号以恢复远程访问。"),
    "error": ("暂时无法连接", "Unable to connect", "R301", "暂时无法建立远程连接，请检查网络后重试。"),
    "unavailable": ("服务暂不可用", "Service unavailable", "R401", "远程访问服务暂不可用，请稍后重试。"),
}


def public_relay_status(raw: dict | None, *, enabled: bool, signed_in: bool) -> dict:
    info = raw if isinstance(raw, dict) else {}
    state = str(info.get("state") or "connecting")
    if not enabled:
        state = "disabled"
    elif not signed_in or state == "signed_out":
        state = "signed_out"
    elif state == "disabled":
        state = "connecting"
    elif state not in RELAY_STATES:
        state = "error"
    connected_at = info.get("last_connected_at") or info.get("connected_at")
    _, _, code, message = RELAY_STATES[state]
    return {
        "source": "managed", "enabled": enabled, "state": state, "connected": state == "connected",
        "can_reconnect": enabled and signed_in and state not in ("connecting", "signed_out"),
        "last_connected_at": connected_at if type(connected_at) is int and enabled else 0,
        "public_error_code": code, "public_error_message": message,
        "share_available": state == "connected" and bool(info.get("gateway_url") or info.get("share_available")),
    }


def relay_label(info: dict) -> str:
    from .i18n import tr
    zh, en, code, _ = RELAY_STATES.get(str(info.get("state")), RELAY_STATES["error"])
    return tr(zh, en) + (f" ({code})" if code else "")


def public_network_status(raw: dict) -> dict:
    """Also project responses from older cores before CLI JSON/text output."""
    result = dict(raw)
    managed = (result.get("mode") or result.get("network_mode")) == "cloud_relay"
    relay = result.get("cloud_relay")
    if managed:
        result["preferred_public_base"] = ""
        for key in ("public_url", "slug", "lease_token", "region", "relay_url", "gateway_url",
                    "last_error", "tunnel_url", "tunnel_host", "relay_regions"):
            result.pop(key, None)
    if isinstance(relay, dict):
        result["cloud_relay"] = public_relay_status(relay, enabled=managed, signed_in=relay.get("state") != "signed_out")
    return result


def snapshot(
    *,
    lan_url: str | None = None,
    tailscale_url: str | None = None,
    tailscale_serve_url: str | None = None,
    relay_status: dict | None = None,
    cloud_signed_in: bool = False,
    legacy_relay_opt_in: bool = False,
) -> dict:
    cfg = load()
    managed = cfg["mode"] == "cloud_relay"
    relay_info = public_relay_status(relay_status, enabled=managed, signed_in=cloud_signed_in)
    preferred = preferred_public_base(
        lan_url=lan_url,
        tailscale_url=tailscale_url,
        tailscale_serve_url=tailscale_serve_url,
        cloud_signed_in=cloud_signed_in,
        settings=cfg,
    )
    return {
        "mode": cfg["mode"],
        "service_source": "managed" if managed else "user",
        "mode_explicit": bool(cfg.get("mode_explicit")),
        "custom_base_url": cfg["custom_base_url"],
        "preferred_public_base": preferred,
        "lan_url": lan_url,
        "tailscale_url": tailscale_url,
        "tailscale_serve_url": tailscale_serve_url,
        "hostname_hint": hostname_privacy_hint(preferred or tailscale_serve_url or tailscale_url),
        "cloud_relay_ready": True,
        "cloud_relay": relay_info,
        "legacy_relay_opt_in": bool(legacy_relay_opt_in),
        "modes": [
            {
                "id": "local_only",
                "label": "仅本机",
                "desc": "仅 127.0.0.1 本机访问",
                "available": True,
            },
            {
                "id": "direct",
                "label": "私有网络 / 自建部署 · 自动地址",
                "desc": "自动选用局域网或私有网络地址",
                "available": True,
            },
            {
                "id": "custom_domain",
                "label": "私有网络 / 自建部署 · 自定义域名",
                "desc": "使用自定义域名或反代穿透地址",
                "available": True,
            },
            {
                "id": "cloud_relay",
                "label": "AnY 加密云中继",
                "desc": "免配置公网直连，全程 TLS 加密中转",
                "available": True,
            },
        ],
    }


__getattr__ = common.legacy_path  # legacy path imports
