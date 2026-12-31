"""Centralized redaction, log sanitization, and user-safe error mapping."""
from __future__ import annotations

import logging
import os
import re
from typing import Iterable
from urllib.parse import quote, urlsplit

_TOKEN_RE = re.compile(
    r"\b(?:dev|ws|inv|dinv|code|worker|ashare|rt)_[A-Za-z0-9._-]{8,}\b"
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}")
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:apikey|api_key|token|access_token|refresh_token|secret|key|code|invite|device|pairing)=)[^&\s#\"']+"
)
_HASH_SECRET_RE = re.compile(
    r"(?i)(#(?:code|invite|device|pairing|token)=)[^&\s\"']+"
)
_RELAY_SUFFIX_URL_RE = re.compile(
    r"(?i)\b(?:https?|wss?)://[A-Za-z0-9._-]+\.(?:sslip|nip)\.io(?::\d+)?(?:/[^\s\"'<>]*)?"
)
_RELAY_SUFFIX_HOST_RE = re.compile(
    r"(?i)\b[A-Za-z0-9._-]+\.(?:sslip|nip)\.io(?::\d+)?"
)
_TRACEBACK_RE = re.compile(r"(?s)Traceback \(most recent call last\):.*")

# Map raw internal relay errors -> (public_state, opaque_code, zh_message, en_message)
_RELAY_ERROR_RULES: tuple[tuple[tuple[str, ...], str, str, str, str], ...] = (
    (
        ("401", "signed_out", "unauthorized", "invalid_token", "token_expired", "auth"),
        "signed_out",
        "RELAY_AUTH_EXPIRED",
        "请重新登录 AnY 账号以恢复远程访问。",
        "Please sign in to your AnY account again to restore remote access.",
    ),
    (
        ("503", "502", "500", "504", "unavailable", "maintenance", "overloaded", "http_5"),
        "unavailable",
        "RELAY_SERVICE_UNAVAILABLE",
        "远程连接服务暂不可用，请稍后重试。",
        "Remote relay service is temporarily unavailable. Please try again later.",
    ),
    (
        ("proxy", "connect rejected", "407"),
        "unreachable",
        "RELAY_PROXY_ERROR",
        "网络代理阻止了远程连接，请检查代理设置后重试。",
        "Network proxy blocked the remote connection. Check proxy settings and retry.",
    ),
    (
        ("ssl", "tls", "certificate", "cert_"),
        "unreachable",
        "RELAY_TLS_ERROR",
        "安全连接校验失败，请检查系统时间与网络环境后重试。",
        "Secure connection verification failed. Check system clock and network, then retry.",
    ),
    (
        ("timed out", "timeout"),
        "unreachable",
        "RELAY_CONNECT_TIMEOUT",
        "连接超时，请检查网络后重试。",
        "Connection timed out. Check your network and try again.",
    ),
    (
        ("handshake", "sec-websocket", " 101 "),
        "unreachable",
        "RELAY_HANDSHAKE_FAILED",
        "暂时无法建立远程连接，请检查网络后重试。",
        "Unable to establish remote connection right now. Check your network and retry.",
    ),
    (
        ("refused", "reset", "closed", "eof", "gaierror", "name or service", "nodename", "unreachable", "network"),
        "unreachable",
        "RELAY_NETWORK_UNREACHABLE",
        "暂时无法建立远程连接，请检查网络后重试。",
        "Unable to establish remote connection right now. Check your network and retry.",
    ),
)

_RELAY_STATE_MESSAGES: dict[str, tuple[str, str]] = {
    "disabled": (
        "未启用远程访问。启用后，已授权设备可通过互联网访问此工作台。",
        "Disabled. Enable to let authorized devices reach this workbench over the internet.",
    ),
    "signed_out": (
        "请重新登录 AnY 账号以恢复远程访问。",
        "Please sign in to your AnY account to restore remote access.",
    ),
    "connecting": (
        "正在建立安全连接，请稍候。",
        "Establishing a secure connection, please wait.",
    ),
    "connected": (
        "已允许经过授权的设备远程访问。",
        "Authorized devices can access this workbench remotely.",
    ),
    "reconnecting": (
        "连接已中断，正在后台恢复安全连接。",
        "Connection interrupted. Restoring secure connection in the background.",
    ),
    "unreachable": (
        "暂时无法建立远程连接，请检查网络后重试。",
        "Temporarily unable to establish remote connection. Check your network and retry.",
    ),
    "unavailable": (
        "远程连接服务暂不可用，请稍后重试。",
        "Remote relay service is temporarily unavailable. Please try again later.",
    ),
}


def classify_relay_error(raw_error: str | Exception | None, *, http_status: int = 0) -> tuple[str, str, str]:
    """Return (public_state, public_error_code, public_error_message) without leaking infra details."""
    text = redact_text(str(raw_error or "").strip()).lower()
    if http_status == 401:
        return ("signed_out", "RELAY_AUTH_EXPIRED", "请重新登录 AnY 账号以恢复远程访问。")
    if http_status >= 500:
        return ("unavailable", "RELAY_SERVICE_UNAVAILABLE", "远程连接服务暂不可用，请稍后重试。")
    if not text and not http_status:
        return ("", "", "")
    for needles, pub_state, code, msg_zh, _msg_en in _RELAY_ERROR_RULES:
        if any(needle in text for needle in needles):
            return (pub_state, code, msg_zh)
    return ("unreachable", "RELAY_CONNECT_FAILED", "暂时无法建立远程连接，请检查网络后重试。")


def relay_state_message(state: str, *, en: bool = False) -> str:
    pair = _RELAY_STATE_MESSAGES.get(str(state or "disabled"))
    if not pair:
        pair = _RELAY_STATE_MESSAGES["disabled"]
    return pair[1] if en else pair[0]


def _extra_relay_hosts() -> tuple[str, ...]:
    hosts: list[str] = []
    env_domain = str(os.environ.get("ANY_RELAY_DOMAIN") or "").strip().lower()
    if env_domain:
        hosts.append(env_domain)
    env_ctrl = str(os.environ.get("ANY_RELAY_CONTROL_URL") or "").strip()
    if env_ctrl:
        parsed = urlsplit(env_ctrl)
        if parsed.hostname:
            hosts.append(parsed.hostname.lower())
    return tuple(hosts)


def is_managed_relay_url(url: str, *, entry_source: str = "") -> bool:
    """Identify whether a URL belongs to AnY's managed official cloud relay.

    Prefers explicit entry_source metadata; falls back to configured relay hosts
    and dynamic tunnel suffixes only when source metadata is unavailable.
    """
    src = str(entry_source or "").strip().lower()
    if src:
        return src in ("official_relay", "cloud_relay")
    raw = str(url or "").strip()
    if not raw:
        return False
    parsed = urlsplit(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host.endswith(".sslip.io") or host.endswith(".nip.io"):
        return True
    for relay_host in _extra_relay_hosts():
        if host == relay_host or host.endswith("." + relay_host):
            return True
    try:
        from . import cloud_relay
        base = (cloud_relay.public_url() or "").strip()
        if base:
            bhost = (urlsplit(base).hostname or "").lower()
            if bhost and host == bhost:
                return True
    except (ImportError, AttributeError, ValueError):
        # Expected: cloud_relay may be unavailable during early bootstrap or isolated unit tests.
        return False
    return False


def redact_text(text: str | object, extra_hosts: Iterable[str] = ()) -> str:
    """Scrub credentials, invite tokens, JWTs, and official relay infrastructure addresses."""
    raw = str(text or "")
    if not raw:
        return ""
    out = _TRACEBACK_RE.sub("[traceback redacted]", raw)
    out = _BEARER_RE.sub(r"\1[redacted]", out)
    out = _JWT_RE.sub("[jwt-redacted]", out)
    out = _TOKEN_RE.sub("[token-redacted]", out)
    out = _QUERY_SECRET_RE.sub(r"\1[redacted]", out)
    out = _HASH_SECRET_RE.sub(r"\1[redacted]", out)
    out = _RELAY_SUFFIX_URL_RE.sub("[official-relay]", out)
    out = _RELAY_SUFFIX_HOST_RE.sub("[official-relay]", out)
    hosts = list(_extra_relay_hosts())
    for item in extra_hosts:
        h = str(item or "").strip()
        if h:
            parsed = urlsplit(h if "://" in h else f"https://{h}")
            if parsed.hostname and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
                hosts.append(parsed.hostname.lower())
    for host in dict.fromkeys(hosts):
        pat = re.compile(
            r"(?i)(?:(?:https?|wss?)://)?(?:[A-Za-z0-9-]+\.)*" + re.escape(host) + r"(?::\d+)?(?:/[^\s\"'<>]*)?"
        )
        out = pat.sub("[official-relay]", out)
    return out


def sanitize_user_error(
    raw: str | Exception | None,
    *,
    fallback: str = "操作暂时失败，请稍后重试。",
    error_code: str = "",
    extra_hosts: Iterable[str] = (),
) -> str:
    """Return a clean user-facing error message without raw stacks, upstream URLs, or credentials."""
    cleaned = redact_text(str(raw or "").strip(), extra_hosts=extra_hosts)
    if not cleaned or "[official-relay]" in cleaned or "[traceback redacted]" in cleaned:
        msg = fallback
    else:
        first_line = cleaned.splitlines()[0].strip()
        if any(marker in first_line.lower() for marker in ("urlopen error", "errno ", "socket.", "ssl.", "httpconnection", "httpsconnection")):
            msg = fallback
        else:
            msg = first_line[:180]
    if error_code:
        return f"{msg}（错误编号：{error_code}）"
    return msg


def official_public_origin() -> str:
    """Return configured official AnY product gateway origin if deployed, else empty string."""
    raw = str(os.environ.get("ANY_OFFICIAL_PUBLIC_ORIGIN") or "").strip().rstrip("/")
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return f"https://{parsed.netloc}"


def build_managed_share_url(kind: str, opaque_id: str, fallback_url: str) -> tuple[str, bool]:
    """Use configured official product domain /<kind>/<opaque_id> when deployed; else fallback.

    Returns (url, uses_official_gateway).
    Never fabricates an undeployed domain.
    """
    origin = official_public_origin()
    clean_kind = kind.strip("/").lower()
    if origin and clean_kind in ("join", "connect", "device") and opaque_id:
        return (f"{origin}/{clean_kind}/{quote(opaque_id, safe='')}", True)
    return (fallback_url, False)


class SanitizingLogFilter(logging.Filter):
    """Redacts credentials and official relay infrastructure details before writing logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except (TypeError, ValueError):
            # Expected: malformed log format args must never crash logging emission.
            return True
        return True
