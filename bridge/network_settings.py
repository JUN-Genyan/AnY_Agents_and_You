"""网络与对外访问模式设置（4 档统一模型：仅本机 / 直连 / 自定义域名 / 预留云中继）。"""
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


def test_self_hosted_endpoint(url: str, timeout: float = 5.0) -> dict:
    """Probe a user-configured self-hosted/LAN/custom-domain endpoint without leaking internal relay info."""
    import time
    import urllib.error
    import urllib.request

    cleaned = clean_base_url(url)
    if not cleaned:
        raise NetworkSettingsError(400, "请先填写要测试的自建服务地址")
    started = time.monotonic()
    target = cleaned.rstrip("/") + "/api/server/info"
    req = urllib.request.Request(target, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", 200)
            body = resp.read(8192).decode("utf-8", "replace")
            elapsed_ms = int((time.monotonic() - started) * 1000)
            is_any = '"AI Bridge"' in body or '"AnY"' in body
            return {
                "ok": 200 <= code < 400,
                "reachable": True,
                "is_any": is_any,
                "status_code": int(code),
                "latency_ms": elapsed_ms,
                "url": cleaned,
                "message": "连接测试成功，检测到 AnY 服务。" if is_any else f"地址可达（HTTP {code}），请确认已正确转发到 AnY 端口。",
            }
    except urllib.error.HTTPError as err:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "ok": False,
            "reachable": True,
            "is_any": False,
            "status_code": int(err.code),
            "latency_ms": elapsed_ms,
            "url": cleaned,
            "message": f"服务器返回 HTTP {err.code}，请检查反向代理或访问控制配置。",
        }
    except Exception:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "ok": False,
            "reachable": False,
            "is_any": False,
            "status_code": 0,
            "latency_ms": elapsed_ms,
            "url": cleaned,
            "message": "无法连接到该地址，请检查域名解析、端口转发、防火墙或证书配置。",
        }


def _resolve_entry_source(
    *,
    mode: str,
    custom_base_url: str,
    lan_url: str | None,
    tailscale_url: str | None,
    tailscale_serve_url: str | None,
) -> str:
    if mode == "local_only":
        return "local_only"
    if mode == "cloud_relay":
        return "official_relay"
    if mode == "custom_domain":
        return "custom_domain" if custom_base_url else "none"
    if tailscale_serve_url or tailscale_url:
        return "tailscale"
    if lan_url:
        return "lan"
    return "none"


def snapshot(
    *,
    lan_url: str | None = None,
    tailscale_url: str | None = None,
    tailscale_serve_url: str | None = None,
    relay_status: dict | None = None,
    cloud_signed_in: bool = False,
    legacy_relay_opt_in: bool = False,
) -> dict:
    from . import cloud_relay

    cfg = load()
    raw_relay = dict(relay_status) if isinstance(relay_status, dict) else {
        "enabled": cfg["mode"] == "cloud_relay" and cloud_signed_in,
        "state": "signed_out" if not cloud_signed_in else ("connecting" if cfg["mode"] == "cloud_relay" else "disabled"),
        "public_url": "",
        "slug": "",
        "region": "",
        "last_error": "",
        "connected_at": 0,
    }
    relay_url = str(raw_relay.get("public_url") or "")
    relay_public = cloud_relay.sanitize_public_status(raw_relay, cloud_signed_in=cloud_signed_in)
    is_official = cfg["mode"] == "cloud_relay"
    internal_preferred = preferred_public_base(
        lan_url=lan_url,
        tailscale_url=tailscale_url,
        tailscale_serve_url=tailscale_serve_url,
        relay_url=relay_url,
        cloud_signed_in=cloud_signed_in,
        settings=cfg,
    )
    # Never expose official managed relay tunnel URL in ordinary UI/API status snapshots.
    public_preferred = "" if is_official else internal_preferred
    entry_ready = bool(relay_public.get("connected") or (is_official and relay_url and cloud_signed_in)) if is_official else bool(public_preferred)
    entry_source = _resolve_entry_source(
        mode=cfg["mode"],
        custom_base_url=cfg["custom_base_url"],
        lan_url=lan_url,
        tailscale_url=tailscale_url,
        tailscale_serve_url=tailscale_serve_url,
    )
    return {
        "mode": cfg["mode"],
        "mode_explicit": bool(cfg.get("mode_explicit")),
        "entry_source": entry_source,
        "is_official_relay": is_official,
        "preferred_entry_ready": entry_ready,
        "custom_base_url": cfg["custom_base_url"],
        "preferred_public_base": public_preferred,
        "lan_url": lan_url,
        "tailscale_url": tailscale_url,
        "tailscale_serve_url": tailscale_serve_url,
        "hostname_hint": None if is_official else hostname_privacy_hint(public_preferred or tailscale_serve_url or tailscale_url),
        "cloud_relay_ready": True,
        "cloud_relay": relay_public,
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
                "label": "官方云中继",
                "desc": "免配置公网安全访问，全程 TLS 加密中转",
                "available": True,
            },
        ],
    }


__getattr__ = common.legacy_path  # legacy path imports
