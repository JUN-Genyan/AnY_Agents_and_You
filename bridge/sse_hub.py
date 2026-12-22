"""One nonblocking SSE selector per listener. Publish invalidations, never room contents."""
from __future__ import annotations

import json
import selectors
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import unquote

from . import common

PING = 20
MAX_PENDING = 32768
logger = common.get_logger(__name__)


class Events:
    def __init__(self):
        self.lock = threading.RLock()
        self.listeners: set[Hub] = set()
        self.generation = 0
        self.version = time.time_ns() // 1000

    def change(self, rid="", kind="state", *, revoke="", identity=""):
        with self.lock:
            if revoke:
                self.generation += 1
            self.version += 2
            for hub in self.listeners:
                hub.publish(rid, kind, self.version, revoke, identity)


def events() -> Events:
    return common.app_context().service("sse", Events)


def changed(rid="", kind="state", **kwargs):
    events().change(rid, kind, **kwargs)


@dataclass(eq=False)
class Client:
    sock: socket.socket
    rid: str
    role: str
    identity: str
    expires: float
    pending: bytearray = field(default_factory=bytearray)
    topics: dict[str, int] = field(default_factory=dict)
    closing: bool = False
    registered: bool = False
    ping: float = field(default_factory=lambda: time.monotonic() + PING)


class Hub:
    limit = 256

    def __init__(self):
        self.bus = events()
        self.clients: set[Client] = set()
        self.stopped = False
        self.selector = selectors.DefaultSelector()
        self.reader, self.writer = socket.socketpair()
        self.reader.setblocking(False)
        self.writer.setblocking(False)
        self.selector.register(self.reader, selectors.EVENT_READ)
        self.thread = common.context_thread(target=self._run, daemon=True, name="any-sse")
        with self.bus.lock:
            self.bus.listeners.add(self)
        self.thread.start()

    def wake(self):
        try:
            self.writer.send(b".")
        except (BlockingIOError, OSError):
            # Expected: a full wake buffer already wakes the loop.
            pass

    def publish(self, rid, kind, version, revoke, identity):
        # The bus lock covers authorization changes and the final handover.
        for c in self.clients:
            if revoke == "all" or (revoke == "room" and c.rid == rid) or (
                    revoke == c.role and (not identity or identity == c.identity)):
                c.closing = True
            elif c.role not in ("guest", "workspace") and kind != "live":
                c.topics["rooms"] = version - 1
            if rid and rid == c.rid and not (c.role in ("guest", "workspace") and kind == "live"):
                c.topics[f"room:{rid}:{kind}"] = version
        self.wake()

    def adopt(self, handler, rid, role, identity, expires, generation):
        with self.bus.lock:
            if self.stopped or len(self.clients) >= self.limit or generation != self.bus.generation:
                return False
            c = Client(handler.connection, rid, role, identity, expires)
            # A reconnect always gets a fresh snapshot hint. A single hint covers
            # all missed versions and does not retain any per-user replay log.
            last = handler.headers.get("Last-Event-ID", "")
            if last.isascii() and last.isdigit() and len(last) < 17:
                self.bus.version = max(self.bus.version, min(int(last), time.time_ns() // 1000))
            self.bus.version += 1
            c.topics[f"room:{rid}:state" if role in ("guest", "workspace") else "rooms"] = self.bus.version
            self.clients.add(c)
        try:
            handler.close_connection = True
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            handler.send_header("Cache-Control", "no-store, no-transform")
            handler.send_header("X-Accel-Buffering", "no")
            handler.send_header("Connection", "close")
            handler.end_headers()
            handler.wfile.flush()
            c.sock.setblocking(False)
            with self.bus.lock:
                if self.stopped:
                    self.clients.discard(c)
                    return True
                handler.server.handoff.active = True
                c.registered = True
                self.wake()
            return True
        except BaseException:
            with self.bus.lock:
                self.clients.discard(c)
            raise

    def _drop(self, c):
        with self.bus.lock:
            self.clients.discard(c)
        try:
            self.selector.unregister(c.sock)
        except (KeyError, ValueError, OSError):
            # Expected: a revoked connection may never have been registered.
            pass
        c.sock.close()

    def _prepare(self, c, now):
        with self.bus.lock:
            if c.closing or (c.expires and time.time() >= c.expires):
                self._drop(c)
                return
            topics, c.topics = c.topics, {}
        for topic, version in sorted(topics.items(), key=lambda item: item[1]):
            payload = json.dumps({"topic": topic, "version": version}, separators=(",", ":"))
            c.pending.extend(f"id: {version}\ndata: {payload}\n\n".encode())
        if now >= c.ping:
            c.pending.extend(b": ping\n\n")
            c.ping = now + PING
        if len(c.pending) > MAX_PENDING:
            self._drop(c)
            return
        mask = selectors.EVENT_READ | (selectors.EVENT_WRITE if c.pending else 0)
        try:
            self.selector.modify(c.sock, mask, c)
        except KeyError:
            self.selector.register(c.sock, mask, c)

    def _io(self, c, mask):
        if c.closing:
            self._drop(c)
            return
        try:
            if mask & selectors.EVENT_READ:
                c.sock.recv(1)  # EOF or unexpected request bytes: never pipeline SSE.
                self._drop(c)
            elif c.pending:
                sent = c.sock.send(c.pending)
                del c.pending[:sent]
        except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
            return
        except OSError:
            self._drop(c)

    def _run(self):
        try:
            while True:
                with self.bus.lock:
                    if self.stopped:
                        break
                    clients = [c for c in self.clients if c.registered]
                now = time.monotonic()
                for c in clients:
                    try:
                        self._prepare(c, now)
                    except (ValueError, OSError):
                        self._drop(c)
                for key, mask in self.selector.select(0.5):
                    if key.data is None:
                        self.reader.recv(65536)
                    else:
                        self._io(key.data, mask)
        finally:
            with self.bus.lock:
                self.stopped = True
                self.bus.listeners.discard(self)
                for c in list(self.clients):
                    if c.registered:
                        self._drop(c)
            self.reader.close()
            self.writer.close()
            self.selector.close()

    def close(self):
        with self.bus.lock:
            self.stopped = True
            self.wake()
        self.thread.join(timeout=2)


def subscribe(handler):
    from . import access, room
    if handler.command != "GET" or "?" in handler.path:
        return handler._json(400, {"error": "仅支持无查询参数的 GET"})
    rid = unquote(handler.headers.get("X-RT-Room", ""))
    generation = events().generation
    role, identity, expires = "owner", "", 0
    if handler.headers.get("Authorization"):
        pid = access.identify(handler._bearer())
        target = room.rooms.get(rid) if pid and rid else None
        if not pid or not target or not access.external_allowed(target, pid):
            return handler._json(403, {"error": "无权订阅此会话"})
        role, identity = "guest", pid
    else:
        token = handler.headers.get("X-RT-Token") or ""
        if not token:
            token, _ = handler._device_cookie_info()
        if token and token.startswith("dev_"):
            status, device = handler._verify_device_token(token)
            if status != "ok" or not device:
                return handler._json(403, {"error": "设备授权失效"})
            role, identity, expires = "device", device["id"], device["expires_at"] or 0
        elif not handler._from_browser():
            return handler._json(403, {"error": "需要身份验证"})
        if rid and not room.rooms.get(rid):
            return handler._json(404, {"error": "会话已关闭"})
    hub = handler.server.stream_hub()
    if not hub or not hub.adopt(handler, rid, role, identity, expires, generation):
        return handler._json(503, {"error": "请稍后重连"})


def subscribe_workspace(handler, rid: str, session_id: str, expires: float):
    """Scoped SSE subscription for a same-account cross-device workspace session."""
    if handler.command != "GET":
        return handler._json(400, {"error": "仅支持 GET", "error_code": "invalid_request"})
    generation = events().generation
    hub = handler.server.stream_hub()
    if not hub or not hub.adopt(handler, rid, "workspace", session_id, expires, generation):
        return handler._json(503, {"error": "请稍后重连", "error_code": "RELAY_UNREACHABLE"})
