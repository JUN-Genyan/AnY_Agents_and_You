"""OpenCode Desktop shared local server adapter for AnY.

Bridges an already-open OpenCode Desktop / TUI session to an AnY room via
OpenCode's official shared local HTTP+SSE service (OpenAPI 3.1.0, default
``http://127.0.0.1:28894`` on Windows and ``http://127.0.0.1:49374`` on
macOS/Linux) and AnY's HTTP member protocol v1 (``transport="desktop_bridge"``,
``adapter="opencode-shared"``).

Safety invariants:
1. Durable ``Receipts`` (reusing ``bridge.adapter_runtime.Receipts``): each AnY
   task executes at most once across disconnects and crashes.
2. Idempotent OpenCode prompts: every prompt carries a deterministic ``id`` and
   hidden ``metadata`` (``source="any"``, ``any_task_id``), so replies are
   strictly scoped to the AnY turn and never leak a user's manual replies.
3. Volatile SSE reconciliation: ``GET /api/event`` is treated as an accelerator;
   any SSE drop reconciles deterministically via ``GET /api/session/{id}`` and
   ``GET /api/session/{id}/message``.
4. User-turn protection on cancel: ``POST /api/session/{id}/interrupt`` is
   session-scoped in OpenCode, so this bridge waits for any active manual turn
   to become idle before submitting, and only calls ``/interrupt`` when AnY
   owns the currently running turn. ``stop-ack`` is reported to AnY only when
   the host confirms interruption (or when the task was cancelled before start).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterator

from .adapter_runtime import INTERRUPTED_RESULT, LeaseError, Receipts, validate_task_shape

ADAPTER_ID = "opencode-shared"
TRANSPORT_ID = "desktop_bridge"
DEFAULT_WIN_URL = "http://127.0.0.1:28894"
DEFAULT_POSIX_URL = "http://127.0.0.1:49374"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
BUSY_STATES = frozenset({"busy", "running", "executing", "streaming", "in_progress", "pending"})
IDLE_STATES = frozenset({"idle", "ready", "completed", "succeeded", "failed", "interrupted", "stopped", ""})


def default_opencode_url() -> str:
    env = os.environ.get("OPENCODE_SERVER_URL", "").strip()
    if env:
        return env.rstrip("/")
    return DEFAULT_WIN_URL if sys.platform.startswith("win") else DEFAULT_POSIX_URL


def default_receipts_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".ai-bridge", "opencode-desktop", "receipts")


def validate_loopback(url: str, *, allow_remote: bool = False) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"无效的 OpenCode 服务地址：{url}")
    if not allow_remote and parsed.hostname.lower() not in LOOPBACK_HOSTS:
        raise ValueError(
            f"为保护本地凭据，默认只允许连接本机 OpenCode 服务（收到 {parsed.hostname}）；"
            "如需远程服务请显式传入 --allow-remote"
        )
    return url.rstrip("/")


def deterministic_message_id(task_id: str) -> str:
    return "any-" + hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:24]


def _extract_text(message: dict[str, Any]) -> str:
    if not isinstance(message, dict):
        return ""
    if isinstance(message.get("text"), str) and message["text"].strip():
        return message["text"].strip()
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    parts: list[str] = []
    for key in ("parts", "content"):
        items = message.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict):
                kind = str(item.get("type") or "")
                if kind in ("", "text", "output_text"):
                    text = item.get("text") or item.get("content") or ""
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
        if parts:
            break
    return "\n\n".join(parts).strip()


def _message_role(message: dict[str, Any]) -> str:
    if not isinstance(message, dict):
        return ""
    role = message.get("role")
    if isinstance(role, str) and role:
        return role.lower()
    info = message.get("info")
    if isinstance(info, dict) and isinstance(info.get("role"), str):
        return info["role"].lower()
    return ""


def _message_id(message: dict[str, Any]) -> str:
    if not isinstance(message, dict):
        return ""
    mid = message.get("id") or message.get("messageID")
    if isinstance(mid, str) and mid:
        return mid
    info = message.get("info")
    if isinstance(info, dict):
        mid = info.get("id") or info.get("messageID")
        if isinstance(mid, str) and mid:
            return mid
    return ""


def _message_metadata(message: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(message, dict):
        return {}
    meta = message.get("metadata")
    if isinstance(meta, dict):
        return meta
    info = message.get("info")
    if isinstance(info, dict) and isinstance(info.get("metadata"), dict):
        return info["metadata"]
    return {}


def extract_turn_reply(messages: list[dict[str, Any]], *, msg_id: str, task_id: str) -> tuple[bool, str, bool]:
    """Return ``(anchor_found, assistant_text, superseded_by_later_user)`` for our stamped prompt."""
    anchor_idx = -1
    for idx, msg in enumerate(messages):
        if _message_id(msg) == msg_id:
            anchor_idx = idx
            break
        meta = _message_metadata(msg)
        if meta.get("any_task_id") == task_id:
            anchor_idx = idx
            break
    if anchor_idx < 0:
        return False, "", False

    replies: list[str] = []
    superseded = False
    for msg in messages[anchor_idx + 1:]:
        role = _message_role(msg)
        if role == "user":
            superseded = True
            break
        if role == "assistant":
            text = _extract_text(msg)
            if text:
                replies.append(text)
    return True, "\n\n".join(replies).strip(), superseded


def session_is_busy(session_obj: dict[str, Any] | None) -> bool:
    if not isinstance(session_obj, dict):
        return False
    if session_obj.get("busy") is True or session_obj.get("running") is True or session_obj.get("executing") is True:
        return True
    for field in ("status", "state", "execution_status"):
        val = session_obj.get(field)
        if isinstance(val, dict):
            val = val.get("type") or val.get("status") or val.get("state") or ""
        if isinstance(val, str) and val.lower() in BUSY_STATES:
            return True
    execution = session_obj.get("execution")
    if isinstance(execution, dict):
        if execution.get("active") is True or execution.get("running") is True:
            return True
        st = str(execution.get("status") or execution.get("state") or "").lower()
        if st in BUSY_STATES:
            return True
    return False


class OpenCodeError(RuntimeError):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class OpenCodeClient:
    """Minimal stdlib HTTP + SSE client for OpenCode's shared local server (OpenAPI 3.1.0)."""

    def __init__(
        self,
        base_url: str = "",
        *,
        token: str = "",
        password: str = "",
        username: str = "opencode",
        allow_remote: bool = False,
        timeout: float = 15.0,
    ) -> None:
        self.base_url = validate_loopback(base_url or default_opencode_url(), allow_remote=allow_remote)
        self.token = token.strip()
        self.password = password.strip()
        self.username = username or "opencode"
        self.timeout = timeout

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.password:
            raw = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {raw}"
        if extra:
            headers.update(extra)
        return headers

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float | None = None) -> Any:
        url = self.base_url + path
        data = None
        extra_headers: dict[str, str] = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            extra_headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=self._headers(extra_headers))
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace").strip()
                if not raw:
                    return {}
                try:
                    return json.loads(raw)
                except ValueError:
                    return {"raw": raw}
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", "replace")
            try:
                detail = json.loads(raw)
                msg = detail.get("error") or detail.get("message") or raw
            except ValueError:
                msg = raw or f"HTTP {err.code}"
            raise OpenCodeError(str(msg), err.code) from err
        except (urllib.error.URLError, OSError) as err:
            raise OpenCodeError(f"无法连接 OpenCode 本地服务 ({self.base_url}): {err}") from err

    def info(self) -> dict[str, Any]:
        out = self._request("GET", "/api/info")
        return out if isinstance(out, dict) else {}

    def pair(self, name: str = "AnY Desktop Bridge") -> dict[str, Any]:
        out = self._request("POST", "/api/pair", {"name": name})
        return out if isinstance(out, dict) else {}

    def connect_pair(self, code: str) -> str:
        safe = urllib.parse.quote(code.strip(), safe="")
        out = self._request("GET", f"/auth/connect/{safe}")
        if not isinstance(out, dict):
            raise OpenCodeError("配对交换未返回有效 JSON 凭据")
        token = str(out.get("token") or out.get("access_token") or out.get("session_token") or "").strip()
        if not token:
            raise OpenCodeError("配对响应缺少会话令牌")
        self.token = token
        return token

    def list_sessions(self) -> list[dict[str, Any]]:
        out = self._request("GET", "/api/session")
        if isinstance(out, list):
            return [s for s in out if isinstance(s, dict)]
        if isinstance(out, dict):
            items = out.get("sessions") or out.get("items") or []
            if isinstance(items, list):
                return [s for s in items if isinstance(s, dict)]
        return []

    def active_session(self) -> dict[str, Any] | None:
        try:
            out = self._request("GET", "/api/session/active")
        except OpenCodeError as err:
            if err.status in (404, 204):
                return None
            raise
        if isinstance(out, dict) and (out.get("id") or out.get("sessionID")):
            return out
        return None

    def get_session(self, session_id: str) -> dict[str, Any]:
        safe = urllib.parse.quote(session_id, safe="")
        out = self._request("GET", f"/api/session/{safe}")
        return out if isinstance(out, dict) else {}

    def messages(self, session_id: str) -> list[dict[str, Any]]:
        safe = urllib.parse.quote(session_id, safe="")
        out = self._request("GET", f"/api/session/{safe}/message")
        if isinstance(out, list):
            return [m for m in out if isinstance(m, dict)]
        if isinstance(out, dict):
            items = out.get("messages") or out.get("items") or []
            if isinstance(items, list):
                return [m for m in items if isinstance(m, dict)]
        return []

    def prompt(
        self,
        session_id: str,
        text: str,
        *,
        message_id: str = "",
        metadata: dict[str, Any] | None = None,
        resume: bool = True,
    ) -> dict[str, Any]:
        safe = urllib.parse.quote(session_id, safe="")
        payload: dict[str, Any] = {"text": text, "resume": resume}
        if message_id:
            payload["id"] = message_id
        if metadata:
            payload["metadata"] = metadata
        out = self._request("POST", f"/api/session/{safe}/prompt", payload, timeout=30.0)
        return out if isinstance(out, dict) else {}

    def interrupt(self, session_id: str) -> dict[str, Any]:
        safe = urllib.parse.quote(session_id, safe="")
        out = self._request("POST", f"/api/session/{safe}/interrupt", {}, timeout=10.0)
        return out if isinstance(out, dict) else {"interrupted": False}

    def iter_events(self, stop_event: threading.Event, *, timeout: float = 30.0) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield ``(event_type, payload)`` from ``GET /api/event`` until EOF or stop."""
        parsed = urllib.parse.urlparse(self.base_url)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        conn = conn_cls(parsed.hostname or "127.0.0.1", port, timeout=timeout)
        headers = self._headers({"Accept": "text/event-stream", "Cache-Control": "no-cache"})
        try:
            conn.request("GET", "/api/event", headers=headers)
            resp = conn.getresponse()
            if resp.status != 200:
                raise OpenCodeError(f"SSE /api/event 返回 HTTP {resp.status}", resp.status)
            event_name = ""
            data_lines: list[str] = []
            while not stop_event.is_set():
                raw = resp.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        joined = "\n".join(data_lines)
                        data_lines.clear()
                        try:
                            payload = json.loads(joined)
                        except ValueError:
                            payload = {"raw": joined}
                        if not isinstance(payload, dict):
                            payload = {"data": payload}
                        kind = event_name or str(payload.get("type") or payload.get("event") or "")
                        event_name = ""
                        yield kind, payload
                    else:
                        event_name = ""
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event_name = line[6:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
        finally:
            try:
                conn.close()
            except OSError as err:
                logging.getLogger(__name__).debug("opencode sse close ignored: %s", err)


class AnYMemberAPI:
    """HTTP client for AnY's ``/api/external/member/*`` endpoints."""

    def __init__(self, server: str, key: str, worker: str) -> None:
        self.server = server.rstrip("/")
        self.key = key
        self.worker = worker

    def post(self, action: str, body: dict[str, Any] | None = None, *, timeout: float = 30.0) -> dict[str, Any]:
        payload = dict(body or {}, worker=self.worker)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.server}/api/external/member/{action}",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", "replace")
            try:
                msg = json.loads(raw).get("error") or raw
            except ValueError:
                msg = raw or f"HTTP {err.code}"
            raise OpenCodeError(str(msg), err.code) from err
        except (urllib.error.URLError, OSError) as err:
            raise OpenCodeError(f"连接 AnY 会议室失败：{err}") from err


def _event_session_id(payload: dict[str, Any]) -> str:
    for key in ("sessionID", "session_id", "sessionId"):
        if isinstance(payload.get(key), str) and payload[key]:
            return payload[key]
    props = payload.get("properties")
    if isinstance(props, dict):
        for key in ("sessionID", "session_id", "sessionId"):
            if isinstance(props.get(key), str) and props[key]:
                return props[key]
        info = props.get("info")
        if isinstance(info, dict) and isinstance(info.get("id"), str):
            return info["id"]
    return ""


class OpenCodeDesktopBridge:
    """Connects one OpenCode native session to one AnY room with full safety guarantees."""

    def __init__(
        self,
        *,
        server: str,
        key: str,
        room: str,
        session_id: str,
        binding_challenge: str = "",
        binding_token: str = "",
        member: str = "",
        opencode: OpenCodeClient | None = None,
        worker: str = "",
        device: str = "OpenCode 桌面会话",
        workdir: str = "",
        allow_work: bool = False,
        receipts_dir: str = "",
        poll_seconds: float = 5.0,
        heartbeat_seconds: float = 3.0,
        reconcile_seconds: float = 0.25,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.server = server.rstrip("/")
        self.key = key
        self.room = room
        self.session_id = session_id
        self.binding_challenge = binding_challenge
        self.binding_token = binding_token
        self.member = member
        self.opencode = opencode or OpenCodeClient()
        self.worker = worker or f"opencode-{secrets.token_hex(8)}"
        self.device = device
        self.workdir = workdir
        self.allow_work = allow_work
        self.poll_seconds = poll_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.reconcile_seconds = reconcile_seconds
        self.log = log or (lambda msg: None)
        self.receipts = Receipts(receipts_dir or default_receipts_dir())
        self.api = AnYMemberAPI(self.server, self.key, self.worker)

        self.stop_event = threading.Event()
        self._connected = False
        self._lock = threading.RLock()
        self._sse_signal = threading.Event()
        self._sse_terminal: dict[str, Any] | None = None
        self._sse_thread: threading.Thread | None = None

    def _start_sse_watcher(self) -> None:
        if self._sse_thread and self._sse_thread.is_alive():
            return

        def watch() -> None:
            backoff = 0.5
            while not self.stop_event.is_set():
                try:
                    for kind, payload in self.opencode.iter_events(self.stop_event, timeout=15.0):
                        backoff = 0.5
                        if _event_session_id(payload) != self.session_id:
                            continue
                        if kind in (
                            "session.execution.succeeded",
                            "session.execution.failed",
                            "session.execution.interrupted",
                            "session.idle",
                        ):
                            with self._lock:
                                self._sse_terminal = {"type": kind, "payload": payload, "at": time.monotonic()}
                                self._sse_signal.set()
                except Exception:
                    if self.stop_event.is_set():
                        return
                    # SSE is volatile by OpenCode contract; trigger reconciliation and reconnect.
                    self._sse_signal.set()
                    self.stop_event.wait(backoff)
                    backoff = min(backoff * 2, 5.0)

        self._sse_thread = threading.Thread(target=watch, daemon=True, name="opencode-sse")
        self._sse_thread.start()

    def _task_post(self, action: str, task: dict[str, Any], extra: dict[str, Any] | None = None, *, timeout: float = 10.0) -> dict[str, Any]:
        body: dict[str, Any] = {"task": task["id"], "lease": task["lease"]}
        if self.room:
            body["room"] = self.room
            body["binding_token"] = self.binding_token
        if extra:
            body.update(extra)
        return self.api.post(action, body, timeout=timeout)

    def _acknowledge_stop(self, task: dict[str, Any]) -> None:
        try:
            self._task_post("stop-ack", task, timeout=3.0)
        except Exception as err:
            self.log(f"停止回执未送达：{err}")

    def _safe_reply(self, task: dict[str, Any], answer: dict[str, Any]) -> None:
        for attempt in range(3):
            if self.stop_event.is_set():
                return
            try:
                self._task_post("reply", task, answer, timeout=15.0)
                return
            except OpenCodeError as err:
                if err.status in (401, 403, 409, 410, 413):
                    if err.status == 410:
                        self._acknowledge_stop(task)
                    self.log(f"回复被会议室拒绝（HTTP {err.status}，不重跑）：{err}")
                    return
                if attempt < 2:
                    self.stop_event.wait(0.8)

    def _heartbeat_alive(self, task: dict[str, Any]) -> bool:
        try:
            res = self._task_post("heartbeat", task, timeout=8.0)
            state = res.get("state")
            return not state or state == "claimed"
        except OpenCodeError as err:
            if err.status in (401, 403, 404, 410):
                return False
            return True

    def _wait_session_idle_before_submit(self, task: dict[str, Any]) -> str:
        """Wait until any user manual turn finishes before submitting AnY's prompt.

        Returns ``"idle"`` when safe to submit, ``"cancelled"`` if AnY revoked
        the task while waiting (in which case we never touch the user's turn),
        or ``"stopped"`` if the bridge is shutting down.
        """
        last_hb = time.monotonic()
        while not self.stop_event.is_set():
            try:
                sess = self.opencode.get_session(self.session_id)
            except OpenCodeError:
                sess = {}
            if not session_is_busy(sess):
                return "idle"
            now = time.monotonic()
            if now - last_hb >= self.heartbeat_seconds:
                last_hb = now
                if not self._heartbeat_alive(task):
                    return "cancelled"
            self.stop_event.wait(self.reconcile_seconds)
        return "stopped"

    def execute_task(self, task: dict[str, Any]) -> None:
        try:
            validate_task_shape(task, member=self.member, protocol=1)
        except LeaseError as err:
            self.log(f"拒绝无效任务：{err}")
            return

        task_id = task["id"]
        cached = self.receipts.cached_result(task_id)
        if cached is not None:
            self.log(f"命中本地持久回执，直接重传结果而不重跑：{task_id}")
            self._safe_reply(task, cached)
            return
        if not self.receipts.begin(task_id):
            existing = self.receipts.cached_result(task_id) or dict(INTERRUPTED_RESULT)
            self._safe_reply(task, existing)
            return

        # 1. Never collide with an in-progress user manual turn in the same session.
        wait_outcome = self._wait_session_idle_before_submit(task)
        if wait_outcome == "cancelled":
            self.receipts.finish(task_id, {"ok": False, "text": "任务在等待空闲时已被 AnY 取消", "session": ""})
            self._acknowledge_stop(task)
            self.log("任务尚未提交至 OpenCode 即被取消，已确认停止且未打扰用户手动轮次")
            return
        if wait_outcome != "idle":
            return

        # 2. Submit idempotently with hidden metadata so our turn is uniquely stamped.
        msg_id = deterministic_message_id(task_id)
        meta = {
            "source": "any",
            "any_task_id": task_id,
            "any_room": task["room"],
            "any_member": task["member"],
        }
        with self._lock:
            self._sse_terminal = None
            self._sse_signal.clear()
        submit_started = time.monotonic()

        try:
            self.opencode.prompt(
                self.session_id,
                task["prompt"],
                message_id=msg_id,
                metadata=meta,
                resume=True,
            )
        except OpenCodeError as err:
            answer = {"ok": False, "text": f"向 OpenCode 会话提交任务失败：{err}", "session": ""}
            self.receipts.finish(task_id, answer)
            self._safe_reply(task, answer)
            return

        # 3. Monitor heartbeat + SSE + volatile reconciliation until our turn completes.
        last_hb = time.monotonic()
        while not self.stop_event.is_set():
            now = time.monotonic()
            if now - last_hb >= self.heartbeat_seconds:
                last_hb = now
                if not self._heartbeat_alive(task):
                    self._handle_lease_cancelled(task, msg_id, task_id)
                    return

            # Check SSE signal or poll reconciliation.
            with self._lock:
                terminal = self._sse_terminal if (self._sse_terminal and self._sse_terminal["at"] >= submit_started) else None
                self._sse_signal.clear()

            try:
                sess = self.opencode.get_session(self.session_id)
                msgs = self.opencode.messages(self.session_id)
            except OpenCodeError:
                self._sse_signal.wait(self.reconcile_seconds)
                continue

            busy = session_is_busy(sess)
            anchor_found, reply_text, superseded = extract_turn_reply(msgs, msg_id=msg_id, task_id=task_id)

            if terminal and terminal["type"] == "session.execution.interrupted" and not superseded:
                answer = {"ok": False, "text": "OpenCode 桌面会话本轮执行已被中断", "session": ""}
                self.receipts.finish(task_id, answer)
                self._safe_reply(task, answer)
                return

            if terminal and terminal["type"] == "session.execution.failed" and not superseded:
                err_msg = str((terminal.get("payload") or {}).get("error") or "执行失败")
                answer = {"ok": False, "text": f"OpenCode 桌面会话执行失败：{err_msg}", "session": ""}
                self.receipts.finish(task_id, answer)
                self._safe_reply(task, answer)
                return

            # Turn finished when:
            # - A later user message already superseded our turn (so our turn is definitely over), OR
            # - Session is idle AND (we observed a reply OR SSE confirmed completion).
            if superseded or (not busy and anchor_found and (reply_text or terminal is not None)):
                if not reply_text:
                    answer = {"ok": False, "text": "OpenCode 桌面会话本轮结束但没有可读回复", "session": ""}
                else:
                    answer = {"ok": True, "text": reply_text, "session": self.session_id}
                self.receipts.finish(task_id, answer)
                self._safe_reply(task, answer)
                return

            self._sse_signal.wait(self.reconcile_seconds)

    def _handle_lease_cancelled(self, task: dict[str, Any], msg_id: str, task_id: str) -> None:
        """Cancel ONLY if OpenCode is still executing AnY's own turn (never a later user turn)."""
        interrupted = False
        try:
            msgs = self.opencode.messages(self.session_id)
            _, _, superseded = extract_turn_reply(msgs, msg_id=msg_id, task_id=task_id)
            if superseded:
                self.log("检测到用户已发起后续手动轮次，为保护用户轮次不调用 /interrupt")
            else:
                sess = self.opencode.get_session(self.session_id)
                if session_is_busy(sess):
                    res = self.opencode.interrupt(self.session_id)
                    interrupted = bool(res.get("interrupted"))
        except OpenCodeError as err:
            self.log(f"取消 OpenCode 执行失败：{err}")

        self.receipts.finish(task_id, {"ok": False, "text": "任务已在 AnY 端取消", "session": ""})
        if interrupted:
            self._acknowledge_stop(task)
            self.log("AnY 取消任务：OpenCode 已确认中断，已回传 stop-ack")
        else:
            self.log("AnY 取消任务：未获宿主中断确认，已丢弃迟到回复且未伪造 stop-ack")

    def connect(self) -> dict[str, Any]:
        hello: dict[str, Any] = {
            "device": self.device,
            "workdir": self.workdir,
            "allow_work": self.allow_work,
            "transport": TRANSPORT_ID,
            "adapter": ADAPTER_ID,
        }
        if self.room:
            hello["room"] = self.room
            hello["native_session"] = self.session_id
            hello["binding_challenge"] = self.binding_challenge
            if self.binding_token:
                hello["binding_token"] = self.binding_token
        reg = self.api.post("connect", hello, timeout=15.0)
        if self.room and reg.get("binding_token"):
            self.binding_token = str(reg["binding_token"])
        self._connected = True
        return reg

    def run_forever(self) -> None:
        self._start_sse_watcher()
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                if not self._connected:
                    self.connect()
                    self.log(f"已绑定 OpenCode 会话 {self.session_id} 到 AnY 房间 {self.room}")
                poll: dict[str, Any] = {"timeout": self.poll_seconds}
                if self.room:
                    poll["room"] = self.room
                    poll["binding_token"] = self.binding_token
                res = self.api.post("receive", poll, timeout=self.poll_seconds + 10.0)
                backoff = 1.0
                if res.get("release") or res.get("stopped"):
                    self.log("会议室已释放此 OpenCode 会话绑定，连接退出")
                    if self.room and res.get("release"):
                        try:
                            self.api.post("release", {"room": self.room, "binding_token": self.binding_token}, timeout=5.0)
                        except OpenCodeError as err:
                            self.log(f"释放回执未送达：{err}")
                    self.stop_event.set()
                    return
                task = res.get("task")
                if isinstance(task, dict) and task.get("id") and task.get("lease"):
                    self.execute_task(task)
            except OpenCodeError as err:
                if self.stop_event.is_set():
                    return
                self._connected = False
                self.log(f"连接中断（{err}），{backoff:.1f}s 后重连")
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 30.0)

    def stop(self) -> None:
        self.stop_event.set()
        self._sse_signal.set()
        if self._connected:
            try:
                body = {"room": self.room, "binding_token": self.binding_token} if self.room else {}
                self.api.post("disconnect", body, timeout=3.0)
            except OpenCodeError as err:
                self.log(f"断开通知未送达：{err}")
            self._connected = False


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="opencode-desktop",
        description="将已打开的 OpenCode 桌面/TUI 会话绑定到 AnY 房间（通过共享本地服务 API）",
    )
    p.add_argument("--opencode-url", default="", help=f"OpenCode 本地服务地址（默认 {default_opencode_url()}）")
    p.add_argument("--opencode-token", default=os.environ.get("OPENCODE_TOKEN", ""), help="OpenCode Bearer 会话令牌")
    p.add_argument("--opencode-password", default=os.environ.get("OPENCODE_SERVER_PASSWORD", ""), help="OpenCode Basic 认证密码")
    p.add_argument("--allow-remote", action="store_true", help="允许连接非本机 OpenCode 服务地址")
    p.add_argument("--pair", action="store_true", help="先与 OpenCode 本地服务配对获取令牌")
    p.add_argument("--list-sessions", action="store_true", help="仅列出 OpenCode 当前会话并退出")
    p.add_argument("--server", default=os.environ.get("ANY_SERVER", "http://127.0.0.1:8765"), help="AnY 服务地址")
    p.add_argument("--key", default=os.environ.get("ANY_KEY", ""), help="AnY 成员接入密钥")
    p.add_argument("--agent", default="", help="AnY 中的 Agent ID（本地运行时可自动读取接入密钥）")
    p.add_argument("--room", default=os.environ.get("ANY_ROOM", ""), help="AnY 房间 ID")
    p.add_argument("--session", default=os.environ.get("OPENCODE_SESSION", ""), help="OpenCode 原生 sessionID（省略则取 /api/session/active）")
    p.add_argument("--challenge", default=os.environ.get("ANY_CHALLENGE", ""), help="AnY 桌面接管一次性 challenge")
    p.add_argument("--device", default="OpenCode 桌面会话", help="显示在 AnY 中的设备名称")
    p.add_argument("--workdir", default="", help="工作目录声明")
    p.add_argument("--allow-work", action="store_true", help="允许在干活模式下执行")
    p.add_argument("--receipts-dir", default="", help="本地持久回执目录")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    client = OpenCodeClient(
        args.opencode_url or default_opencode_url(),
        token=args.opencode_token,
        password=args.opencode_password,
        allow_remote=args.allow_remote,
    )
    if args.pair:
        paired = client.pair()
        code = str(paired.get("code") or "")
        if not code:
            print("OpenCode /api/pair 未返回配对码", file=sys.stderr)
            return 2
        client.connect_pair(code)
        print("已与 OpenCode 本地服务配对成功。")

    if args.list_sessions:
        active = client.active_session()
        active_id = str((active or {}).get("id") or (active or {}).get("sessionID") or "")
        sessions = client.list_sessions()
        if not sessions:
            print("OpenCode 本地服务当前没有会话。")
            return 0
        for s in sessions:
            sid = str(s.get("id") or s.get("sessionID") or "")
            title = str(s.get("title") or s.get("name") or "(未命名)")
            mark = " *当前活动*" if sid and sid == active_id else ""
            print(f"{sid}\t{title}{mark}")
        return 0

    key = args.key
    if not key and args.agent:
        try:
            from . import access
            key = access.credential(args.agent)
        except Exception:
            key = ""
    if not key or not args.room or not args.challenge:
        print("缺少必填参数：需要 --key（或本机 --agent）、--room 与 --challenge。", file=sys.stderr)
        return 2

    session_id = args.session.strip()
    if not session_id:
        active = client.active_session()
        session_id = str((active or {}).get("id") or (active or {}).get("sessionID") or "").strip()
    if not session_id:
        print("未指定 --session 且 OpenCode 无活动会话；请先运行 --list-sessions 选择会话。", file=sys.stderr)
        return 2

    bridge = OpenCodeDesktopBridge(
        server=args.server,
        key=key,
        room=args.room,
        session_id=session_id,
        binding_challenge=args.challenge,
        member=args.agent,
        opencode=client,
        device=args.device,
        workdir=args.workdir,
        allow_work=args.allow_work,
        receipts_dir=args.receipts_dir,
        log=lambda line: print(f"[opencode-desktop] {line}", flush=True),
    )

    def _handle_sig(_signum: int, _frame: Any) -> None:
        bridge.stop()

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _handle_sig)
            except (ValueError, OSError) as err:
                logging.getLogger(__name__).debug("signal registration skipped: %s", err)

    bridge.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
