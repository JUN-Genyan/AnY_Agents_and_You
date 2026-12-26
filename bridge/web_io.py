"""HTTP response framing and bounded request readers."""
import json
import os
from typing import TYPE_CHECKING

from .common import MAX_BODY, get_logger
from .http_server import page_headers

if TYPE_CHECKING:
    from .web import Handler

logger = get_logger(__name__)
_CLIENT_ABORT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


# ---------- 回应 ----------
def _send(self: "Handler", code, body, ctype, extra=None):
    self.send_response(code)
    self.send_header("Content-Type", ctype)
    self.send_header("Content-Length", str(len(body)))
    self.send_header("Cache-Control", "no-store")
    if ctype.startswith("text/html"):
        extra = {**page_headers(body), **(extra or {})}
    for k, v in (extra or {}).items():
        self.send_header(k, v)
    try:
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
    except _CLIENT_ABORT_ERRORS as error:
        logger.debug("客户端已断开响应（%s）：%s", getattr(self, "path", ""), error)

def _json(self: "Handler", code, obj, extra=None):
    self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

def _send_file(self: "Handler", code, filename, ctype, extra=None):
    size = os.path.getsize(filename)
    self.send_response(code)
    self.send_header("Content-Type", ctype)
    self.send_header("Content-Length", str(size))
    self.send_header("Cache-Control", "no-store")
    for k, v in (extra or {}).items():
        self.send_header(k, v)
    try:
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(filename, "rb") as handle:
            while chunk := handle.read(256 * 1024):
                self.wfile.write(chunk)
    except _CLIENT_ABORT_ERRORS as error:
        logger.debug("客户端已断开文件响应（%s）：%s", getattr(self, "path", ""), error)

def _length(self: "Handler"):
    try:
        return int(self.headers.get("Content-Length") or 0)
    except ValueError:
        return -1

def _read_chunked_body(self: "Handler", max_bytes):
    chunks = []
    total = 0
    while True:
        line = self.rfile.readline(4096)
        if not line:
            raise ValueError("incomplete chunked body")
        size_hex = line.split(b";", 1)[0].strip()
        try:
            chunk_size = int(size_hex, 16)
        except ValueError as exc:
            raise ValueError("bad chunk size") from exc
        if chunk_size < 0:
            raise ValueError("bad chunk size")
        if chunk_size == 0:
            while True:
                trailer = self.rfile.readline(4096)
                if not trailer or trailer in (b"\r\n", b"\n"):
                    break
            break
        total += chunk_size
        if total > max_bytes:
            raise ValueError("too large (max 25MB)")
        data = self.rfile.read(chunk_size)
        if len(data) != chunk_size:
            raise ValueError("incomplete chunked body")
        eol = self.rfile.readline(4)
        if eol not in (b"\r\n", b"\n"):
            raise ValueError("malformed chunk terminator")
        chunks.append(data)
    return b"".join(chunks)

def _read_json(self: "Handler"):
    n = self._length()
    if n < 0 or n > MAX_BODY:
        self._json(413, {"error": "too large"})
        return None
    try:
        data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
    except Exception:
        self._json(400, {"error": "bad json"})
        return None
    if not isinstance(data, dict):
        self._json(400, {"error": "bad json"})
        return None
    return data
