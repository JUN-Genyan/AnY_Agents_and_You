"""Pure-stdlib outbound WSS Cloud Relay client with HTTP CONNECT proxy support."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import random
import re
import secrets
import socket
import ssl
import struct
import threading
import time
import urllib.request
from typing import Any
from urllib.parse import unquote, urlsplit

from . import cloud_account, common, network_settings, sanitize

logger = common.get_logger(__name__)

FRAME_REQ_HEAD = 0x01
FRAME_REQ_BODY = 0x02
FRAME_REQ_END = 0x03
FRAME_RESP_HEAD = 0x04
FRAME_RESP_BODY = 0x05
FRAME_RESP_END = 0x06
FRAME_STREAM_RESET = 0x07
FRAME_PING = 0x08
FRAME_PONG = 0x09
FRAME_LEASE_RENEW = 0x0A
FRAME_LEASE_ACK = 0x0B
FRAME_WINDOW_UPDATE = 0x0C

HEADER_STRUCT = struct.Struct("!BII")
MAX_FRAME_PAYLOAD = 65536
MAX_WS_MESSAGE = 80 * 1024
INITIAL_WINDOW = 524288
WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_BACKOFFS = (1.0, 2.0, 5.0, 10.0, 30.0)
_METHOD_RE = re.compile(r"^[A-Z]{1,16}$")
_TOKEN_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_PATH_BAD_RE = re.compile(r"[\s\x00-\x1f\x7f]")
_CTRL_VAL_RE = re.compile(r"[\r\n\x00]")

_LOCK = threading.RLock()
_WAKE = threading.Event()
_FORCE_RECONNECT = threading.Event()
_LOCAL_PORT = 0
_ACTIVE_CLIENT: _RelayTunnel | None = None
_STATE: dict[str, Any] = {
    "enabled": False,
    "state": "disabled",
    "public_url": "",
    "slug": "",
    "region": "",
    "last_error": "",
    "public_error_code": "",
    "public_error_message": "",
    "connected_at": 0,
    "last_connected_at": 0,
}
_LAST_STABLE_URL = ""
_LAST_STABLE_SLUG = ""
_PUBLIC_STATES = frozenset({
    "disabled",
    "signed_out",
    "connecting",
    "connected",
    "reconnecting",
    "unreachable",
    "unavailable",
})


def _set_state(**kwargs: Any) -> None:
    global _LAST_STABLE_URL, _LAST_STABLE_SLUG
    with _LOCK:
        _STATE.update(kwargs)
        if kwargs.get("public_url"):
            _LAST_STABLE_URL = str(kwargs["public_url"])
        if kwargs.get("slug"):
            _LAST_STABLE_SLUG = str(kwargs["slug"])
        if kwargs.get("connected_at"):
            _STATE["last_connected_at"] = int(kwargs["connected_at"])


def _clear_stable_url() -> None:
    global _LAST_STABLE_URL, _LAST_STABLE_SLUG
    with _LOCK:
        _LAST_STABLE_URL = ""
        _LAST_STABLE_SLUG = ""
        _STATE["public_url"] = ""
        _STATE["slug"] = ""


def status() -> dict[str, Any]:
    """Internal connection state for backend transport consumers."""
    with _LOCK:
        return dict(_STATE)


def sanitize_public_status(raw: dict[str, Any] | None, *, cloud_signed_in: bool | None = None) -> dict[str, Any]:
    """Build strictly minimized public relay status for UI/API/CLI without infra leaks."""
    src = raw if isinstance(raw, dict) else {}
    enabled = bool(src.get("enabled"))
    raw_state = str(src.get("state") or "").strip().lower()
    if not raw_state:
        raw_state = "signed_out" if cloud_signed_in is False else ("connecting" if enabled else "disabled")
    err_code = str(src.get("public_error_code") or "").strip()
    err_msg = str(src.get("public_error_message") or "").strip()
    raw_err = str(src.get("last_error") or "").strip()
    if raw_err and (not err_code or not err_msg):
        err_state, inferred_code, inferred_msg = sanitize.classify_relay_error(raw_err)
        err_code = err_code or inferred_code
        err_msg = err_msg or inferred_msg
        if raw_state in ("error", "failed") and err_state:
            raw_state = err_state
    if raw_state not in _PUBLIC_STATES:
        raw_state = "unreachable" if raw_state in ("error", "failed") else ("disabled" if not enabled else "reconnecting")
    if cloud_signed_in is False and enabled:
        raw_state = "signed_out"
    connected = raw_state == "connected"
    if connected:
        err_code = ""
        err_msg = ""
    last_conn = int(src.get("last_connected_at") or src.get("connected_at") or 0)
    can_reconnect = bool(enabled and raw_state != "signed_out")
    return {
        "enabled": enabled,
        "state": raw_state,
        "connected": connected,
        "can_reconnect": can_reconnect,
        "last_connected_at": last_conn,
        "public_error_code": err_code,
        "public_error_message": err_msg,
        "service_type": "official_relay",
        "managed": True,
    }


def public_status(*, cloud_signed_in: bool | None = None) -> dict[str, Any]:
    """Return minimized, sanitized public relay status safe for display layers."""
    return sanitize_public_status(status(), cloud_signed_in=cloud_signed_in)


def public_url() -> str:
    with _LOCK:
        if not cloud_account.is_signed_in():
            return ""
        if network_settings.load().get("mode") != "cloud_relay":
            return ""
        return str(_STATE.get("public_url") or _LAST_STABLE_URL or "")


def _should_run() -> bool:
    if not cloud_account.is_signed_in():
        return False
    return network_settings.load().get("mode") == "cloud_relay"


def refresh() -> None:
    if not cloud_account.is_signed_in():
        _clear_stable_url()
    with _LOCK:
        active = _ACTIVE_CLIENT
    if active is not None and not _should_run():
        active.close()
    _WAKE.set()


def reconnect() -> dict[str, Any]:
    with _LOCK:
        active = _ACTIVE_CLIENT
    _FORCE_RECONNECT.set()
    if active is not None:
        active.close()
    _WAKE.set()
    return public_status()


def _resolve_proxy(target_host: str, scheme: str) -> tuple[str, str, int, str] | None:
    """Resolve HTTP/HTTPS CONNECT proxy from env vars or OS settings, honoring NO_PROXY."""
    host_l = target_host.lower()
    if host_l in ("127.0.0.1", "localhost", "::1") or host_l.startswith("127."):
        return None
    try:
        if urllib.request.proxy_bypass(target_host):
            return None
        proxies = urllib.request.getproxies()
    except Exception:
        return None
    raw = proxies.get("https" if scheme == "wss" else "http") or proxies.get("https") or proxies.get("http") or ""
    raw = str(raw).strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 8080)
    auth_header = ""
    if parsed.username is not None:
        creds = f"{unquote(parsed.username)}:{unquote(parsed.password or '')}".encode("utf-8")
        auth_header = "Basic " + base64.b64encode(creds).decode("ascii")
    return parsed.scheme, parsed.hostname, port, auth_header


def _dial_tcp(target_host: str, target_port: int, scheme: str, timeout: float = 15.0) -> socket.socket:
    proxy = _resolve_proxy(target_host, scheme)
    if not proxy:
        sock = socket.create_connection((target_host, target_port), timeout=timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return sock

    proxy_scheme, proxy_host, proxy_port, auth_header = proxy
    raw_sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    proxy_sock: socket.socket = raw_sock
    try:
        raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if proxy_scheme == "https":
            proxy_ctx = ssl.create_default_context()
            proxy_sock = proxy_ctx.wrap_socket(raw_sock, server_hostname=proxy_host)
        authority = f"[{target_host}]:{target_port}" if ":" in target_host else f"{target_host}:{target_port}"
        lines = [f"CONNECT {authority} HTTP/1.1", f"Host: {authority}"]
        if auth_header:
            lines.append(f"Proxy-Authorization: {auth_header}")
        lines.extend(["", ""])
        proxy_sock.sendall("\r\n".join(lines).encode("latin-1"))
        buf = b""
        while b"\r\n\r\n" not in buf and len(buf) < 16384:
            chunk = proxy_sock.recv(4096)
            if not chunk:
                raise OSError("Proxy closed connection during CONNECT")
            buf += chunk
        status_line = buf.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
        parts = status_line.split()
        if len(parts) < 2 or not parts[1].startswith("2"):
            raise OSError(f"Proxy CONNECT rejected: {status_line}")
        return proxy_sock
    except Exception:
        try:
            proxy_sock.close()
        except OSError:
            pass  # Expected: proxy socket may already be closed on connect failure.
        raise


def _recv_exact(sock: socket.socket, n: int, buf: bytearray) -> bytes:
    while len(buf) < n:
        chunk = sock.recv(max(4096, n - len(buf)))
        if not chunk:
            raise EOFError("Socket closed")
        buf.extend(chunk)
    out = bytes(buf[:n])
    del buf[:n]
    return out


class _WsClient:
    """Minimal RFC 6455 client transport for masked binary frames."""

    def __init__(self, sock: socket.socket, initial_buf: bytes = b""):
        self.sock = sock
        self._buf = bytearray(initial_buf)
        self._write_lock = threading.Lock()
        self.closed = False

    @classmethod
    def connect(cls, url: str, *, bearer_token: str, host_header: str = "", timeout: float = 15.0) -> "_WsClient":
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme not in ("ws", "wss") or not parsed.hostname:
            raise ValueError(f"Unsupported tunnel URL: {url}")
        target_host = parsed.hostname
        target_port = parsed.port or (443 if scheme == "wss" else 80)
        raw_sock = _dial_tcp(target_host, target_port, scheme, timeout=timeout)
        sock: socket.socket = raw_sock
        try:
            if scheme == "wss":
                ctx = ssl.create_default_context()
                if os.environ.get("ANY_TEST_RELAY_INSECURE") == "1" and target_host in ("127.0.0.1", "::1", "localhost"):
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                sni = host_header or target_host
                sock = ctx.wrap_socket(raw_sock, server_hostname=sni)

            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            hdr_host = host_header or (f"{target_host}:{target_port}" if parsed.port else target_host)
            req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {hdr_host}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n"
                f"Authorization: Bearer {bearer_token}\r\n"
                f"\r\n"
            ).encode("latin-1")
            sock.sendall(req)

            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 16384:
                chunk = sock.recv(4096)
                if not chunk:
                    raise OSError("Relay closed during WebSocket handshake")
                buf += chunk
            head_bytes, leftover = buf.split(b"\r\n\r\n", 1)
            lines = head_bytes.decode("latin-1", errors="replace").split("\r\n")
            if not lines or " 101 " not in lines[0]:
                raise OSError(f"Relay WebSocket handshake failed: {lines[0] if lines else ''}")
            expected_accept = base64.b64encode(hashlib.sha1((ws_key + WS_MAGIC).encode("ascii")).digest()).decode("ascii")
            accept_ok = False
            for line in lines[1:]:
                k, _, v = line.partition(":")
                if k.strip().lower() == "sec-websocket-accept" and secrets.compare_digest(v.strip(), expected_accept):
                    accept_ok = True
                    break
            if not accept_ok:
                raise OSError("Invalid Sec-WebSocket-Accept from relay")
            sock.settimeout(None)
            return cls(sock, leftover)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass  # Expected: tunnel socket may already be closed on handshake error.
            raise

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            return
        length = len(payload)
        mask = os.urandom(4)
        header = bytearray()
        header.append(0x80 | opcode)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        if length:
            masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            frame = bytes(header) + masked
        else:
            frame = bytes(header)
        with self._write_lock:
            if not self.closed:
                self.sock.sendall(frame)

    def send_binary(self, payload: bytes) -> None:
        self._send_frame(0x02, payload)

    def send_pong(self, payload: bytes = b"") -> None:
        self._send_frame(0x0A, payload)

    def recv_binary(self) -> bytes | None:
        frag_opcode = 0
        frag_parts: list[bytes] = []
        frag_bytes = 0
        while not self.closed:
            head = _recv_exact(self.sock, 2, self._buf)
            b0, b1 = head[0], head[1]
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", _recv_exact(self.sock, 2, self._buf))[0]
            elif length == 127:
                length = struct.unpack("!Q", _recv_exact(self.sock, 8, self._buf))[0]
            if opcode >= 0x08 and (not fin or length > 125):
                self.close()
                raise ValueError("Invalid WebSocket control frame")
            if length > MAX_WS_MESSAGE:
                self.close()
                raise ValueError("WebSocket frame exceeds max size")
            mask = _recv_exact(self.sock, 4, self._buf) if masked else b""
            payload = _recv_exact(self.sock, length, self._buf) if length else b""
            if masked:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x08:
                self.close()
                return None
            if opcode == 0x09:
                self.send_pong(payload)
                continue
            if opcode == 0x0A:
                continue
            if opcode == 0x00:
                if not frag_opcode:
                    self.close()
                    raise ValueError("Unexpected continuation frame")
                frag_bytes += len(payload)
                if frag_bytes > MAX_WS_MESSAGE:
                    self.close()
                    raise ValueError("Fragmented WebSocket message exceeds max size")
                frag_parts.append(payload)
                if fin:
                    out = b"".join(frag_parts)
                    op = frag_opcode
                    frag_opcode = 0
                    frag_parts.clear()
                    frag_bytes = 0
                    if op == 0x02:
                        return out
            elif opcode in (0x01, 0x02):
                if frag_opcode:
                    self.close()
                    raise ValueError("Nested fragmented WebSocket message")
                if fin:
                    if opcode == 0x02:
                        return payload
                else:
                    frag_opcode = opcode
                    frag_parts = [payload]
                    frag_bytes = len(payload)
            else:
                self.close()
                raise ValueError(f"Unsupported WebSocket opcode {opcode}")
        return None

    def close(self) -> None:
        if self.closed:
            return
        try:
            self._send_frame(0x08, struct.pack("!H", 1000))
        except OSError:
            pass  # Expected: peer socket may already be closed before close frame.
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # Expected: peer socket may already be shut down.
        try:
            self.sock.close()
        except OSError:
            pass  # Expected: peer socket may already be closed.


def _encode_mux(frame_type: int, stream_id: int, payload: bytes = b"") -> bytes:
    return HEADER_STRUCT.pack(frame_type, stream_id & 0xFFFFFFFF, len(payload)) + payload


def _decode_mux(raw: bytes) -> tuple[int, int, bytes]:
    if len(raw) < HEADER_STRUCT.size:
        raise ValueError("Short mux frame")
    ftype, stream_id, length = HEADER_STRUCT.unpack_from(raw, 0)
    if length > MAX_FRAME_PAYLOAD or len(raw) != HEADER_STRUCT.size + length:
        raise ValueError("Invalid mux frame length")
    return ftype, stream_id, raw[HEADER_STRUCT.size:]


def _validate_req_head(meta: dict[str, Any]) -> tuple[str, str, list[tuple[str, str]]]:
    if not isinstance(meta, dict):
        raise ValueError("REQ_HEAD must be an object")
    method = str(meta.get("method") or "GET").upper()
    if not _METHOD_RE.match(method):
        raise ValueError("Invalid HTTP method")
    path = str(meta.get("path") or "/")
    if not path.startswith("/") or len(path) > 16384 or _PATH_BAD_RE.search(path):
        raise ValueError("Invalid HTTP path")
    raw_headers = meta.get("headers") or []
    if not isinstance(raw_headers, list):
        raise ValueError("Invalid headers list")
    clean_headers: list[tuple[str, str]] = []
    for pair in raw_headers:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Invalid header pair")
        k, v = str(pair[0]), str(pair[1])
        if not _TOKEN_RE.match(k) or _CTRL_VAL_RE.search(v):
            raise ValueError("Invalid header name or value")
        clean_headers.append((k, v))
    return method, path, clean_headers


class _LocalStream:
    """Bridges one multiplexed relay stream to a direct 127.0.0.1 HTTP/1.1 connection."""

    def __init__(self, tunnel: "_RelayTunnel", stream_id: int, local_port: int, meta: dict[str, Any]):
        self.tunnel = tunnel
        self.stream_id = stream_id
        self.local_port = local_port
        self.meta = meta
        self._req_queue: queue.Queue[bytes | None] = queue.Queue()
        self._win_cond = threading.Condition()
        self._send_window = INITIAL_WINDOW
        self._cancelled = False
        self._sock: socket.socket | None = None
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"any-relay-s{stream_id}")
        self._thread.start()

    def push_body(self, chunk: bytes) -> None:
        if not self._cancelled:
            self._req_queue.put(chunk)

    def end_body(self) -> None:
        if not self._cancelled:
            self._req_queue.put(None)

    def add_window(self, delta: int) -> None:
        with self._win_cond:
            self._send_window += delta
            self._win_cond.notify_all()

    def reset(self) -> None:
        self._cancelled = True
        self._req_queue.put(None)
        with self._win_cond:
            self._win_cond.notify_all()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # Expected: local loopback socket may already be shut down.
            try:
                sock.close()
            except OSError:
                pass  # Expected: local loopback socket may already be closed.

    def _send_resp_chunk(self, data: bytes) -> bool:
        offset = 0
        total = len(data)
        while offset < total and not self._cancelled and not self.tunnel.closed:
            with self._win_cond:
                while self._send_window <= 0 and not self._cancelled and not self.tunnel.closed:
                    self._win_cond.wait(timeout=0.5)
                if self._cancelled or self.tunnel.closed:
                    return False
                take = min(total - offset, MAX_FRAME_PAYLOAD, self._send_window)
                self._send_window -= take
            self.tunnel.send(FRAME_RESP_BODY, self.stream_id, data[offset:offset + take])
            offset += take
        return not self._cancelled and not self.tunnel.closed

    def _run(self) -> None:
        sock: socket.socket | None = None
        try:
            # Always connect directly to 127.0.0.1 (never through HTTP proxy).
            sock = socket.create_connection(("127.0.0.1", self.local_port), timeout=10.0)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._sock = sock
            if self._cancelled:
                return

            method, path, clean_headers = _validate_req_head(self.meta)
            has_content_length = False
            req_lines = [f"{method} {path} HTTP/1.1"]
            for k, v in clean_headers:
                lk = k.lower()
                if lk in ("connection", "transfer-encoding"):
                    continue
                if lk == "content-length":
                    has_content_length = True
                req_lines.append(f"{k}: {v}")
            req_lines.append("Connection: close")

            # Peek first body item so GET/empty requests avoid chunked header.
            first = self._req_queue.get()
            use_chunked = (first is not None) and not has_content_length
            if use_chunked:
                req_lines.append("Transfer-Encoding: chunked")
            req_lines.extend(["", ""])
            sock.sendall("\r\n".join(req_lines).encode("latin-1", errors="replace"))

            item = first
            while item is not None and not self._cancelled:
                if item:
                    if use_chunked:
                        sock.sendall(f"{len(item):x}\r\n".encode("ascii") + item + b"\r\n")
                    else:
                        sock.sendall(item)
                    self.tunnel.send(FRAME_WINDOW_UPDATE, self.stream_id, struct.pack("!I", len(item)))
                item = self._req_queue.get()
            if use_chunked and not self._cancelled:
                sock.sendall(b"0\r\n\r\n")

            if self._cancelled:
                return

            sock.settimeout(None)
            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(8192)
                if not chunk:
                    raise EOFError("Local server closed before response headers")
                buf.extend(chunk)
                if len(buf) > 65536:
                    raise ValueError("Local response headers too large")
            sep = buf.index(b"\r\n\r\n")
            raw_head = bytes(buf[:sep])
            del buf[:sep + 4]

            lines = raw_head.decode("latin-1", errors="replace").split("\r\n")
            status_parts = lines[0].split(" ", 2)
            status_code = int(status_parts[1]) if len(status_parts) >= 2 and status_parts[1].isdigit() else 502
            resp_headers: list[list[str]] = []
            is_chunked = False
            content_length: int | None = None
            for line in lines[1:]:
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                k = k.strip()
                v = v.strip()
                lk = k.lower()
                if lk == "transfer-encoding" and "chunked" in v.lower():
                    is_chunked = True
                    continue
                if lk == "content-length":
                    try:
                        content_length = int(v)
                    except ValueError:
                        content_length = None
                if lk in ("connection", "keep-alive"):
                    continue
                resp_headers.append([k, v])

            head_payload = json.dumps({"status": status_code, "headers": resp_headers}, separators=(",", ":")).encode("utf-8")
            self.tunnel.send(FRAME_RESP_HEAD, self.stream_id, head_payload)

            if method == "HEAD" or status_code in (204, 304):
                self.tunnel.send(FRAME_RESP_END, self.stream_id)
                return

            if is_chunked:
                self._pump_chunked(sock, buf)
            elif content_length is not None:
                remaining = content_length
                if buf:
                    take = bytes(buf[:remaining])
                    del buf[:remaining]
                    remaining -= len(take)
                    if take and not self._send_resp_chunk(take):
                        return
                while remaining > 0 and not self._cancelled:
                    chunk = sock.recv(min(32768, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    if not self._send_resp_chunk(chunk):
                        return
            else:
                if buf and not self._send_resp_chunk(bytes(buf)):
                    return
                buf.clear()
                while not self._cancelled:
                    chunk = sock.recv(16384)
                    if not chunk:
                        break
                    if not self._send_resp_chunk(chunk):
                        return

            if not self._cancelled:
                self.tunnel.send(FRAME_RESP_END, self.stream_id)
        except Exception:
            if not self._cancelled and not self.tunnel.closed:
                self.tunnel.send(FRAME_STREAM_RESET, self.stream_id)
        finally:
            self.tunnel.remove_stream(self.stream_id)
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass  # Expected: local loopback socket already closed on stream exit.

    def _pump_chunked(self, sock: socket.socket, buf: bytearray) -> None:
        while not self._cancelled:
            while b"\r\n" not in buf:
                chunk = sock.recv(8192)
                if not chunk:
                    return
                buf.extend(chunk)
            idx = buf.index(b"\r\n")
            size_line = bytes(buf[:idx]).split(b";", 1)[0].strip()
            del buf[:idx + 2]
            try:
                size = int(size_line, 16)
            except ValueError:
                return
            if size == 0:
                return
            remaining = size
            while remaining > 0 and not self._cancelled:
                if buf:
                    take = bytes(buf[:remaining])
                    del buf[:remaining]
                    remaining -= len(take)
                    if take and not self._send_resp_chunk(take):
                        return
                else:
                    chunk = sock.recv(min(32768, remaining))
                    if not chunk:
                        return
                    remaining -= len(chunk)
                    if not self._send_resp_chunk(chunk):
                        return
            # Consume trailing CRLF after chunk payload
            while len(buf) < 2:
                chunk = sock.recv(4096)
                if not chunk:
                    return
                buf.extend(chunk)
            del buf[:2]


class _RelayTunnel:
    """Manages one active multiplexed WSS tunnel session."""

    def __init__(self, ws: _WsClient, local_port: int):
        self.ws = ws
        self.local_port = local_port
        self.closed = False
        self._streams_lock = threading.Lock()
        self._streams: dict[int, _LocalStream] = {}

    def send(self, frame_type: int, stream_id: int, payload: bytes = b"") -> None:
        if self.closed:
            return
        try:
            self.ws.send_binary(_encode_mux(frame_type, stream_id, payload))
        except OSError:
            self.close()

    def remove_stream(self, stream_id: int) -> None:
        with self._streams_lock:
            self._streams.pop(stream_id, None)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        with self._streams_lock:
            streams = list(self._streams.values())
            self._streams.clear()
        for stream in streams:
            stream.reset()
        self.ws.close()

    def serve_forever(self) -> None:
        try:
            while not self.closed:
                raw = self.ws.recv_binary()
                if raw is None:
                    break
                ftype, stream_id, payload = _decode_mux(raw)
                if ftype == FRAME_PING:
                    self.send(FRAME_PONG, 0, payload)
                elif ftype in (FRAME_PONG, FRAME_LEASE_ACK):
                    continue
                elif ftype == FRAME_REQ_HEAD:
                    meta = json.loads(payload.decode("utf-8"))
                    if not isinstance(meta, dict):
                        self.send(FRAME_STREAM_RESET, stream_id)
                        continue
                    created = _LocalStream(self, stream_id, self.local_port, meta)
                    with self._streams_lock:
                        self._streams[stream_id] = created
                elif ftype == FRAME_REQ_BODY:
                    with self._streams_lock:
                        target: _LocalStream | None = self._streams.get(stream_id)
                    if target is not None:
                        target.push_body(payload)
                elif ftype == FRAME_REQ_END:
                    with self._streams_lock:
                        target = self._streams.get(stream_id)
                    if target is not None:
                        target.end_body()
                elif ftype == FRAME_STREAM_RESET:
                    with self._streams_lock:
                        target = self._streams.pop(stream_id, None)
                    if target is not None:
                        target.reset()
                elif ftype == FRAME_WINDOW_UPDATE and len(payload) == 4:
                    delta = struct.unpack("!I", payload)[0]
                    with self._streams_lock:
                        target = self._streams.get(stream_id)
                    if target is not None:
                        target.add_window(delta)
        except (EOFError, OSError, ValueError):
            pass  # Expected: tunnel closed cleanly or disconnected mid-frame.
        finally:
            self.close()


def _prewarm_public_url(url: str) -> None:
    """Trigger Caddy on-demand TLS issuance in background so first mobile visit is instant."""
    if not url.startswith("https://"):
        return
    try:
        req = urllib.request.Request(url.rstrip("/") + "/api/health", method="HEAD")
        with urllib.request.urlopen(req, timeout=15):
            pass
    except Exception as exc:
        logger.debug("Cloud relay TLS prewarm skipped: %s", sanitize.redact_text(exc, extra_hosts=(url,)))


def _maintain_tunnel(
    tunnel: _RelayTunnel,
    session_stop: threading.Event,
    stop_event: threading.Event,
    renew_after: float,
    hb_interval: float,
) -> None:
    next_renew = time.monotonic() + renew_after
    next_hb = time.monotonic() + hb_interval
    while not session_stop.is_set() and not stop_event.is_set() and not tunnel.closed:
        if not _should_run() or _FORCE_RECONNECT.is_set():
            tunnel.close()
            return
        now = time.monotonic()
        if now >= next_renew:
            r_code, r_data = cloud_account.relay_request("relay_lease", {}, timeout=10.0)
            if r_code == 200 and isinstance(r_data, dict) and r_data.get("lease_token"):
                tunnel.send(FRAME_LEASE_RENEW, 0, str(r_data["lease_token"]).encode("utf-8"))
                next_renew = time.monotonic() + max(0.5, float(r_data.get("renew_after") or renew_after))
                next_hb = time.monotonic() + hb_interval
            elif r_code == 401:
                tunnel.close()
                return
            else:
                next_renew = time.monotonic() + min(15.0, renew_after)
        elif now >= next_hb:
            h_code, _ = cloud_account.relay_request("relay_heartbeat", {}, timeout=8.0)
            if h_code == 401:
                tunnel.close()
                return
            next_hb = time.monotonic() + hb_interval
        session_stop.wait(timeout=min(0.5, max(0.05, min(next_renew, next_hb) - time.monotonic())))


def _supervisor(local_port: int, stop_event: threading.Event) -> None:
    global _ACTIVE_CLIENT
    backoff_idx = 0
    consecutive_failures = 0
    while not stop_event.is_set():
        _WAKE.clear()
        _FORCE_RECONNECT.clear()
        if not _should_run():
            consecutive_failures = 0
            if not cloud_account.is_signed_in():
                _clear_stable_url()
                _set_state(
                    enabled=False,
                    state="signed_out",
                    last_error="",
                    public_error_code="RELAY_AUTH_EXPIRED",
                    public_error_message=sanitize.relay_state_message("signed_out"),
                    connected_at=0,
                )
            else:
                _set_state(
                    enabled=False,
                    state="disabled",
                    last_error="",
                    public_error_code="",
                    public_error_message="",
                    connected_at=0,
                )
            _WAKE.wait(timeout=1.0)
            continue

        _set_state(
            enabled=True,
            state="connecting" if consecutive_failures == 0 else "reconnecting",
            last_error="",
        )
        code, lease = cloud_account.relay_request("relay_lease", {}, timeout=12.0)
        if code != 200 or not isinstance(lease, dict) or not lease.get("lease_token") or not lease.get("tunnel_url"):
            err = str(lease.get("error") or f"http_{code}") if isinstance(lease, dict) else f"http_{code}"
            if code == 401 or err == "signed_out":
                consecutive_failures = 0
                _clear_stable_url()
                _set_state(
                    enabled=False,
                    state="signed_out",
                    last_error="",
                    public_error_code="RELAY_AUTH_EXPIRED",
                    public_error_message=sanitize.relay_state_message("signed_out"),
                    connected_at=0,
                )
                _WAKE.wait(timeout=1.0)
                continue
            consecutive_failures += 1
            err_state, err_code, err_msg = sanitize.classify_relay_error(err, http_status=code)
            pub_state = err_state if (err_state == "unavailable" or consecutive_failures >= 2) else "reconnecting"
            _set_state(
                enabled=True,
                state=pub_state,
                last_error=sanitize.redact_text(err)[:120],
                public_error_code=err_code,
                public_error_message=err_msg,
                connected_at=0,
            )
            delay = _BACKOFFS[min(backoff_idx, len(_BACKOFFS) - 1)] * random.uniform(0.85, 1.15)
            backoff_idx = min(backoff_idx + 1, len(_BACKOFFS) - 1)
            _WAKE.wait(timeout=delay)
            continue

        tunnel_url = str(lease["tunnel_url"])
        tunnel_host = str(lease.get("tunnel_host") or urlsplit(tunnel_url).hostname or "")
        pub_url = str(lease.get("public_url") or "")
        slug = str(lease.get("slug") or "")
        region = str(lease.get("region") or "")
        lease_token = str(lease["lease_token"])
        renew_after = max(0.5, float(lease.get("renew_after") or 150))
        hb_interval = max(1.0, float(lease.get("heartbeat_interval") or 60))

        tunnel: _RelayTunnel | None = None
        session_stop = threading.Event()
        exiting = False
        try:
            ws = _WsClient.connect(tunnel_url, bearer_token=lease_token, host_header=tunnel_host, timeout=15.0)
            tunnel = _RelayTunnel(ws, local_port)
            with _LOCK:
                _ACTIVE_CLIENT = tunnel
            backoff_idx = 0
            consecutive_failures = 0
            now_ts = int(time.time())
            _set_state(
                enabled=True,
                state="connected",
                public_url=pub_url,
                slug=slug,
                region=region,
                last_error="",
                public_error_code="",
                public_error_message="",
                connected_at=now_ts,
                last_connected_at=now_ts,
            )
            try:
                from . import workspace_access
                workspace_access.trigger_sync_async()
            except Exception as exc:
                logger.debug("Workspace host sync after relay connect skipped: %s", sanitize.redact_text(exc))
            threading.Thread(target=_prewarm_public_url, args=(pub_url,), daemon=True, name="any-relay-prewarm").start()
            maint_thread = threading.Thread(
                target=_maintain_tunnel,
                args=(tunnel, session_stop, stop_event, renew_after, hb_interval),
                daemon=True,
                name="any-relay-maint",
            )
            maint_thread.start()
            tunnel.serve_forever()
        except Exception as exc:
            consecutive_failures += 1
            safe_exc = sanitize.redact_text(exc, extra_hosts=(tunnel_url, tunnel_host, pub_url))
            err_state, err_code, err_msg = sanitize.classify_relay_error(str(exc))
            pub_state = err_state if (err_state == "unavailable" or consecutive_failures >= 2) else "reconnecting"
            logger.debug("Cloud relay tunnel error (%s): %s", err_code, safe_exc)
            _set_state(
                enabled=True,
                state=pub_state,
                last_error=safe_exc[:120],
                public_error_code=err_code,
                public_error_message=err_msg,
                connected_at=0,
            )
        finally:
            session_stop.set()
            with _LOCK:
                if _ACTIVE_CLIENT is tunnel:
                    _ACTIVE_CLIENT = None
            if tunnel is not None:
                tunnel.close()
            if stop_event.is_set() or not _should_run():
                exiting = True
                try:
                    if cloud_account.is_signed_in():
                        cloud_account.relay_request("relay_offline", {}, timeout=3.0)
                        from . import workspace_access
                        workspace_access.trigger_sync_async()
                except Exception as exc:
                    logger.debug("Cloud relay offline notify skipped: %s", sanitize.redact_text(exc))

        if exiting:
            continue

        if not _FORCE_RECONNECT.is_set() and not stop_event.is_set() and _should_run():
            _set_state(enabled=True, state="reconnecting", connected_at=0)
            delay = _BACKOFFS[min(backoff_idx, len(_BACKOFFS) - 1)] * random.uniform(0.85, 1.15)
            backoff_idx = min(backoff_idx + 1, len(_BACKOFFS) - 1)
            _WAKE.wait(timeout=delay)


def start(local_port: int, stop_event: threading.Event) -> threading.Thread:
    global _LOCAL_PORT
    _LOCAL_PORT = int(local_port)
    _WAKE.set()
    thread = common.context_thread(
        target=_supervisor,
        args=(_LOCAL_PORT, stop_event),
        daemon=True,
        name="any-cloud-relay",
    )
    thread.start()
    return thread
