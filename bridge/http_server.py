"""Bounded HTTP transport and TLS handling for local and remote listeners."""
import base64
import hashlib
import queue
import re
import socket
import ssl
import threading
from http.server import ThreadingHTTPServer
from socketserver import TCPServer
from typing import Any

from . import common, pal

logger = common.get_logger(__name__)


class BoundedServer(ThreadingHTTPServer):
    """端口独占：已经有会议室在跑时绑定失败，而不是两个进程悄悄共用一个端口。"""
    allow_reuse_address = pal.socket_reuse_allowed()   # Windows 的 SO_REUSEADDR 会允许重复绑定；别的系统上它只管 TIME_WAIT，留着
    daemon_threads = True
    # A browser behind an HTTPS proxy can open many upstream sockets during a cold page load.
    request_queue_size = 64
    max_workers = 64
    request_timeout = 15.0
    lan_url: str | None = None
    tailscale_url: str | None = None
    tailscale_serve_url: str | None = None
    tls_context: ssl.SSLContext | None = None
    tls_redirect_base: str | None = None
    owner_lifecycle: Any = None

    def __init__(self, *args, **kwargs):
        self.context = common.app_context()
        self._requests: queue.Queue = queue.Queue()  # _inflight limits sockets, never shutdown sentinels
        self._pool_lock = threading.Lock()
        # Reserve a quarter of the pool for short requests, including shutdown.
        self._poll_slots = threading.BoundedSemaphore(max(1, self.max_workers * 3 // 4))
        self._workers = 0
        self._inflight = 0
        self._closing = False
        self.handoff = threading.local()
        self._streams: Any = None
        super().__init__(*args, **kwargs)

    def stream_hub(self):
        from .sse_hub import Hub
        with self._pool_lock:
            if self._closing:
                return None
            if self._streams is None:
                self._streams = Hub()
            return self._streams

    def server_bind(self):
        pal.apply_exclusive_socket(self.socket)
        # HTTPServer.server_bind performs reverse DNS, which can stall startup
        # before the desktop window can connect. The listener already has an IP.
        TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)

    def _redirect_plain_http(self, conn: socket.socket) -> None:
        base = (self.tls_redirect_base or "").rstrip("/")
        if not base:
            return
        path = "/"
        try:
            raw = conn.recv(4096).decode("latin-1", errors="ignore")
            first_line = raw.split("\r\n", 1)[0]
            parts = first_line.split()
            if len(parts) >= 2 and parts[1].startswith("/") and not parts[1].startswith("//"):
                cand = parts[1].replace("\r", "").replace("\n", "")
                if cand:
                    path = cand
        except OSError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass
        location = base + path
        payload = (
            f"HTTP/1.1 308 Permanent Redirect\r\n"
            f"Location: {location}\r\n"
            f"Content-Length: 0\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        try:
            conn.sendall(payload)
        except OSError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass

    def process_request(self, request, client_address):
        # Grow on demand, bounding both live handlers and queued sockets.
        # Daemon workers let the app exit while member requests are polling.
        with self._pool_lock:
            if self._closing or self._inflight >= self.max_workers:
                self.shutdown_request(request)
                return
            if self._workers == self._inflight:
                common.context_thread(target=self._worker, daemon=True, name="any-http").start()
                self._workers += 1
            self._inflight += 1
            self._requests.put_nowait((request, client_address))

    def _worker(self):
        common.poll_worker.slots = self._poll_slots
        while True:
            item = self._requests.get()
            if item is None:
                self._requests.task_done()
                return
            request, client_address = item
            try:
                # Agent discovery holds the registry lock while inspecting installed
                # tools. Lease renewal and port discovery must not queue behind it.
                with common.use_context(self.context, ensure_registry=False):
                    self.process_request_thread(request, client_address)
            except Exception:
                self.handle_error(request, client_address)
                self.close_request(request)
            finally:
                with self._pool_lock:
                    self._inflight -= 1
                self._requests.task_done()

    def server_close(self):
        super().server_close()
        with self._pool_lock:
            if self._closing:
                return
            self._closing = True
        if self._streams:
            self._streams.close()
        for _ in range(self._workers):
            self._requests.put_nowait(None)

    def process_request_thread(self, request, client_address):
        conn = request
        if self.tls_context is not None:
            try:
                conn.settimeout(3.0)
                head = conn.recv(1, socket.MSG_PEEK)
            except OSError:
                self.close_request(conn)
                return
            if not head:
                self.close_request(conn)
                return
            if head != b"\x16":
                self._redirect_plain_http(conn)
                self.close_request(conn)
                return
            try:
                conn.settimeout(15.0)
                conn = self.tls_context.wrap_socket(conn, server_side=True)
            except (ssl.SSLError, OSError) as err:
                logger.debug("TLS 握手失败（%s）：%s", client_address[0], err)
                self.close_request(conn)
                return
        try:
            self.handoff.active = False
            conn.settimeout(self.request_timeout)
            self.finish_request(conn, client_address)
        except Exception:
            self.handle_error(conn, client_address)
        finally:
            if not self.handoff.active:
                self.shutdown_request(conn)


def page_headers(body: bytes) -> dict[str, str]:
    # Only the two shipped guest templates have inline scripts. Browser HTML
    # parsing normalizes CRLF before matching the script digest.
    scripts = re.findall(rb"<script>(.*?)</script>", body.replace(b"\r\n", b"\n"), re.S)
    hashes = ["'sha256-" + base64.b64encode(hashlib.sha256(script).digest()).decode("ascii") + "'" for script in scripts]
    policy = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
        "script-src 'self' " + " ".join(hashes) + "; script-src-attr 'none'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
        "font-src 'self' data:; media-src 'self' blob:; frame-src 'self' blob:; "
        "object-src 'none'; connect-src 'self' wss: ws://localhost:* ws://127.0.0.1:*"
    )
    return {"Content-Security-Policy": policy, "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff"}
