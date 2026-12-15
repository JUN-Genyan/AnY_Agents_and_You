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
        return {
            "mode": mode,
            "custom_base_url": custom,
            "cloud_relay_ready": False,
        }


def save(*, mode: str | None = None, custom_base_url: str | None = None) -> dict:
    with LOCK:
        current = load()
        next_mode = current["mode"]
        if mode is not None:
            candidate = str(mode).strip().lower()
            if candidate not in NETWORK_MODES:
                raise NetworkSettingsError(400, "无效的网络模式，可选：local_only、direct、custom_domain、cloud_relay")
            if candidate == "cloud_relay":
                raise NetworkSettingsError(400, "AnY 加密云中继尚未开放，当前请先选择「仅本机」或「私有网络 / 自建部署」")
            next_mode = candidate
        next_custom = current["custom_base_url"]
        if custom_base_url is not None:
            next_custom = clean_base_url(custom_base_url)
        if next_mode == "custom_domain" and not next_custom:
            raise NetworkSettingsError(400, "选择自定义域名 / 反向代理前，请先填写对外访问地址（如 https://any.example.com）")
        data = {
            "mode": next_mode,
            "custom_base_url": next_custom,
        }
        os.makedirs(common.LOG_DIR, exist_ok=True)
        write_json(_path(), data)
        return {**data, "cloud_relay_ready": False}


def preferred_public_base(
    *,
    lan_url: str | None = None,
    tailscale_url: str | None = None,
    tailscale_serve_url: str | None = None,
    settings: dict | None = None,
) -> str:
    cfg = settings if isinstance(settings, dict) else load()
    mode = cfg.get("mode") or DEFAULT_MODE
    if mode == "local_only":
        return ""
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
            "message": f"当前地址包含默认设备名「{label}」。如需隐藏设备型号，可在组网控制台把机器改名为中性名称（如 node-a），或在「设置 → 网络与访问」填写自定义域名。",
        }
    return None


def snapshot(
    *,
    lan_url: str | None = None,
    tailscale_url: str | None = None,
    tailscale_serve_url: str | None = None,
) -> dict:
    cfg = load()
    preferred = preferred_public_base(
        lan_url=lan_url,
        tailscale_url=tailscale_url,
        tailscale_serve_url=tailscale_serve_url,
        settings=cfg,
    )
    return {
        "mode": cfg["mode"],
        "custom_base_url": cfg["custom_base_url"],
        "preferred_public_base": preferred,
        "lan_url": lan_url,
        "tailscale_url": tailscale_url,
        "tailscale_serve_url": tailscale_serve_url,
        "hostname_hint": hostname_privacy_hint(preferred or tailscale_serve_url or tailscale_url),
        "cloud_relay_ready": False,
        "modes": [
            {
                "id": "local_only",
                "label": "仅本机",
                "desc": "只允许当前电脑访问（127.0.0.1），关闭局域网与远程入口。",
                "available": True,
            },
            {
                "id": "direct",
                "label": "私有网络 / 自建部署 · 自动地址（默认）",
                "desc": "无需域名，自动选用可用的局域网或私有网络地址，全端统一同一主入口。",
                "available": True,
            },
            {
                "id": "custom_domain",
                "label": "私有网络 / 自建部署 · 自定义域名 / 反向代理",
                "desc": "填入你自己的域名或反代地址（Nginx / Caddy / Cloudflare Tunnel / frp），所有二维码与邀请均走此地址，不暴露设备名和内网 IP。",
                "available": True,
            },
            {
                "id": "cloud_relay",
                "label": "AnY 加密云中继（即将上线）",
                "desc": "免配置直连，由中继分发无语义短链，端到端加密且不暴露主机名与 IP。",
                "available": False,
            },
        ],
    }


__getattr__ = common.legacy_path  # legacy path imports
