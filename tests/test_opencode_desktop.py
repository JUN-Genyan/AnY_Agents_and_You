"""Contract & End-to-End tests for OpenCode Desktop Shared Local Server Adapter
(bridge/opencode_desktop.py) against a realistic OpenCode OpenAPI 3.1.0 HTTP+SSE
mock server and the real AnY HTTP server.

Verifies:
- Loopback credential guard & /api/pair -> /auth/connect/{code} token pairing
- Experiment 1: A/B session isolation, idle wakeup on A while desktop focuses B, single reply
- Experiment 2: Cancel from AnY -> host /interrupt -> stop-ack confirmation + no late reply;
                volatile SSE drop reconciliation; durable Receipts reconnect dedup
- Experiment 3: Concurrent user manual turn in A -> no reply mixing, and cancelling AnY while
                user's turn is running NEVER calls /interrupt on the user's turn.
"""
from __future__ import annotations

import http.server
import json
import os
import queue
import shutil
import socketserver
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

import test_contacts_access as support
from bridge import access, drivers, execution, members, opencode_desktop, registry, room as R


def wait_until(predicate, timeout=10.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(what + " did not become true")


class FakeOpenCodeState:
    """In-memory OpenCode v2.7.0 OpenAPI 3.1.0 shared server state."""

    def __init__(self, *, require_auth: bool = False, sid_a: str = "sess-A", sid_b: str = "sess-B") -> None:
        self.lock = threading.RLock()
        self.require_auth = require_auth
        self.pair_code = "pair-code-42"
        self.valid_token = "oc-session-token-99"
        self.sid_a = sid_a
        self.sid_b = sid_b
        self.active_session_id = sid_b  # Desktop UI switched to B while A is bound!
        self.sessions: dict[str, dict] = {
            sid_a: {
                "id": sid_a,
                "title": "Bound Session A",
                "status": "idle",
                "messages": [
                    {"id": "init-u", "role": "user", "text": "历史上下文：项目代号凤凰"},
                    {"id": "init-a", "role": "assistant", "text": "已记住项目代号凤凰。"},
                ],
                "prompts_received": [],
                "interrupts": 0,
            },
            sid_b: {
                "id": sid_b,
                "title": "Focused Unbound Session B",
                "status": "idle",
                "messages": [
                    {"id": "b-u", "role": "user", "text": "无关会话 B"},
                ],
                "prompts_received": [],
                "interrupts": 0,
            },
        }
        self.turn_delay = 0.2
        self.drop_sse_immediately = False
        self.sse_queues: list[queue.Queue] = []
        self._cancel_events: dict[str, threading.Event] = {}

    def emit_sse(self, event_type: str, payload: dict) -> None:
        with self.lock:
            queues = list(self.sse_queues)
        for q in queues:
            q.put((event_type, payload))

    def start_manual_user_turn(self, session_id: str, text: str, reply: str, delay: float = 0.5) -> None:
        ev = threading.Event()
        with self.lock:
            s = self.sessions[session_id]
            s["status"] = "running"
            s["messages"].append({"id": f"user-manual-{len(s['messages'])}", "role": "user", "text": text})
            self._cancel_events[session_id] = ev

        def run() -> None:
            interrupted = ev.wait(delay)
            with self.lock:
                s = self.sessions[session_id]
                if interrupted:
                    s["status"] = "idle"
                else:
                    s["messages"].append({"id": f"asst-manual-{len(s['messages'])}", "role": "assistant", "text": reply})
                    s["status"] = "idle"
            self.emit_sse("session.execution.interrupted" if interrupted else "session.execution.succeeded",
                          {"sessionID": session_id})

        threading.Thread(target=run, daemon=True).start()

    def handle_prompt(self, session_id: str, body: dict) -> tuple[int, dict]:
        msg_id = str(body.get("id") or f"msg-{time.time_ns()}")
        text = str(body.get("text") or "")
        metadata = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
        with self.lock:
            s = self.sessions.get(session_id)
            if not s:
                return 404, {"error": "session not found"}
            # Idempotent message id check (per OpenAPI 3.1.0 spec)
            if any(m.get("id") == msg_id for m in s["messages"]):
                return 200, {"id": msg_id, "deduplicated": True}
            s["prompts_received"].append({"id": msg_id, "text": text, "metadata": metadata})
            s["messages"].append({"id": msg_id, "role": "user", "text": text, "metadata": metadata})
            s["status"] = "running"
            ev = threading.Event()
            self._cancel_events[session_id] = ev
            delay = self.turn_delay

        self.emit_sse("session.execution.started", {"sessionID": session_id})

        def run_turn() -> None:
            interrupted = ev.wait(delay)
            with self.lock:
                s = self.sessions[session_id]
                if interrupted:
                    s["status"] = "idle"
                else:
                    # Return OpenCode parts-style message to also test parts extraction
                    s["messages"].append({
                        "id": f"asst-{msg_id}",
                        "role": "assistant",
                        "parts": [{"type": "text", "text": f"[OpenCode:{session_id}] 已收到：{text[-40:]}"}],
                    })
                    s["status"] = "idle"
            self.emit_sse(
                "session.execution.interrupted" if interrupted else "session.execution.succeeded",
                {"sessionID": session_id},
            )

        threading.Thread(target=run_turn, daemon=True).start()
        return 200, {"id": msg_id, "status": "accepted"}

    def handle_interrupt(self, session_id: str) -> tuple[int, dict]:
        with self.lock:
            s = self.sessions.get(session_id)
            if not s:
                return 404, {"error": "session not found"}
            s["interrupts"] += 1
            if s["status"] == "running":
                ev = self._cancel_events.get(session_id)
                if ev:
                    ev.set()
                return 200, {"interrupted": True}
            return 200, {"interrupted": False}


class _ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_fake_opencode(state: FakeOpenCodeState):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, _fmt, *_args):
            pass

        def _send_json(self, code: int, obj) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _authorized(self) -> bool:
            if not state.require_auth:
                return True
            auth = self.headers.get("Authorization", "")
            return auth == f"Bearer {state.valid_token}"

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == f"/auth/connect/{state.pair_code}":
                self._send_json(200, {"token": state.valid_token})
                return
            if not self._authorized():
                self._send_json(401, {"error": "unauthorized"})
                return
            if path == "/api/info":
                self._send_json(200, {"version": "2.7.0", "name": "opencode-fake"})
                return
            if path == "/api/session":
                with state.lock:
                    rows = [{"id": s["id"], "title": s["title"], "status": s["status"]} for s in state.sessions.values()]
                self._send_json(200, rows)
                return
            if path == "/api/session/active":
                with state.lock:
                    s = state.sessions[state.active_session_id]
                    row = {"id": s["id"], "title": s["title"], "status": s["status"]}
                self._send_json(200, row)
                return
            if path == "/api/event":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                if state.drop_sse_immediately:
                    return
                q: queue.Queue = queue.Queue()
                with state.lock:
                    state.sse_queues.append(q)
                try:
                    while True:
                        try:
                            kind, payload = q.get(timeout=0.3)
                            chunk = f"event: {kind}\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
                            self.wfile.write(chunk)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except OSError:
                    pass
                finally:
                    with state.lock:
                        if q in state.sse_queues:
                            state.sse_queues.remove(q)
                return
            if path.startswith("/api/session/") and path.endswith("/message"):
                sid = path[len("/api/session/"):-len("/message")]
                with state.lock:
                    s = state.sessions.get(sid)
                    if not s:
                        self._send_json(404, {"error": "not found"})
                        return
                    msgs = list(s["messages"])
                self._send_json(200, msgs)
                return
            if path.startswith("/api/session/"):
                sid = path[len("/api/session/"):]
                with state.lock:
                    s = state.sessions.get(sid)
                    if not s:
                        self._send_json(404, {"error": "not found"})
                        return
                    row = {"id": s["id"], "title": s["title"], "status": s["status"]}
                self._send_json(200, row)
                return
            self._send_json(404, {"error": "unknown path"})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length).decode("utf-8", "replace") if length else "{}"
            body = json.loads(raw) if raw.strip() else {}
            if path == "/api/pair":
                self._send_json(200, {"code": state.pair_code})
                return
            if not self._authorized():
                self._send_json(401, {"error": "unauthorized"})
                return
            if path.startswith("/api/session/") and path.endswith("/prompt"):
                sid = path[len("/api/session/"):-len("/prompt")]
                code, res = state.handle_prompt(sid, body)
                self._send_json(code, res)
                return
            if path.startswith("/api/session/") and path.endswith("/interrupt"):
                sid = path[len("/api/session/"):-len("/interrupt")]
                code, res = state.handle_interrupt(sid)
                self._send_json(code, res)
                return
            self._send_json(404, {"error": "unknown path"})

    srv = _ThreadedServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, f"http://127.0.0.1:{port}"


class OpenCodeDesktopTests(unittest.TestCase):
    def setUp(self):
        self.original = R.ai_caller
        R.ai_caller = drivers.call
        members.broker = members.Broker()
        self.pid = "ocworker"
        with patch.object(registry, "find_executable", return_value="/fake/opencode"):
            registry.save_agent({
                "id": self.pid,
                "driver": "acp",
                "preset": "opencode",
                "bin": ["opencode"],
                "args": {"acp": ["acp"]},
                "enabled": True,
            })
        self.key = access.credential(self.pid)
        self.room = R.rooms.create("opencode 桌面验证", "", support.DATA, participants=[self.pid])
        self.receipts_dir = tempfile.mkdtemp(prefix="oc_receipts_")
        tag = uuid.uuid4().hex[:8]
        self.sid_a = f"sess-A-{tag}"
        self.sid_b = f"sess-B-{tag}"
        self.oc_state = FakeOpenCodeState(sid_a=self.sid_a, sid_b=self.sid_b)
        self.oc_srv, self.oc_url = start_fake_opencode(self.oc_state)
        self.bridge = None
        self.bridge_thread = None

    def tearDown(self):
        self._stop_bridge()
        self.oc_srv.shutdown()
        self.oc_srv.server_close()
        shutil.rmtree(self.receipts_dir, ignore_errors=True)
        self.room.stop_ais()
        try:
            wait_until(lambda: not self.room.busy_for(), what="room idle")
        except AssertionError:
            pass
        R.ai_caller = self.original

    def _stop_bridge(self):
        if self.bridge:
            self.bridge.stop()
        if self.bridge_thread and self.bridge_thread.is_alive():
            self.bridge_thread.join(timeout=3.0)
        self.bridge = None
        self.bridge_thread = None

    def _start_bridge(self, session_id="", *, token="", receipts_dir=""):
        session_id = session_id or self.sid_a
        row = execution.binding(self.room, self.pid)
        prep = execution.prepare(self.room, self.pid, "desktop", row["version"])
        self.assertIn("opencode-shared", prep.get("desktop_adapters") or [])
        self.assertIn("any desktop opencode", prep.get("opencode_command") or "")
        args = json.loads(prep["instruction"].split("参数：", 1)[1])
        challenge = args["binding_challenge"]
        client = opencode_desktop.OpenCodeClient(self.oc_url, token=token)
        self.bridge = opencode_desktop.OpenCodeDesktopBridge(
            server=support.BASE,
            key=self.key,
            room=self.room.id,
            session_id=session_id,
            binding_challenge=challenge,
            member=self.pid,
            opencode=client,
            receipts_dir=receipts_dir or self.receipts_dir,
            poll_seconds=0.4,
            heartbeat_seconds=0.2,
            reconcile_seconds=0.05,
        )
        self.bridge_thread = threading.Thread(target=self.bridge.run_forever, daemon=True)
        self.bridge_thread.start()
        wait_until(lambda: execution.binding(self.room, self.pid)["phase"] == "ready",
                   what="opencode desktop binding ready")

    def test_loopback_validation_and_reply_extraction(self):
        self.assertEqual(opencode_desktop.validate_loopback("http://127.0.0.1:28894/"), "http://127.0.0.1:28894")
        with self.assertRaises(ValueError):
            opencode_desktop.validate_loopback("http://192.168.1.99:28894")
        self.assertEqual(
            opencode_desktop.validate_loopback("http://192.168.1.99:28894/", allow_remote=True),
            "http://192.168.1.99:28894",
        )
        msgs = [
            {"id": "u0", "role": "user", "text": "旧手动问题"},
            {"id": "a0", "role": "assistant", "text": "旧手动回复"},
            {"id": "any-123", "role": "user", "text": "AnY问题", "metadata": {"any_task_id": "t1"}},
            {"id": "a1", "role": "assistant", "parts": [{"type": "text", "text": "AnY段一"}]},
            {"id": "a2", "role": "assistant", "text": "AnY段二"},
            {"id": "u2", "role": "user", "text": "后续手动问题"},
            {"id": "a3", "role": "assistant", "text": "绝不能混入的后续手动回复"},
        ]
        found, reply, superseded = opencode_desktop.extract_turn_reply(msgs, msg_id="any-123", task_id="t1")
        self.assertTrue(found)
        self.assertTrue(superseded)
        self.assertEqual(reply, "AnY段一\n\nAnY段二")

    def test_pairing_flow_obtains_token_and_lists_sessions(self):
        auth_state = FakeOpenCodeState(require_auth=True)
        srv, url = start_fake_opencode(auth_state)
        try:
            client = opencode_desktop.OpenCodeClient(url)
            with self.assertRaises(opencode_desktop.OpenCodeError) as ctx:
                client.list_sessions()
            self.assertEqual(ctx.exception.status, 401)
            paired = client.pair("AnY Test")
            token = client.connect_pair(paired["code"])
            self.assertEqual(token, auth_state.valid_token)
            sessions = client.list_sessions()
            self.assertEqual({s["id"] for s in sessions}, {"sess-A", "sess-B"})
            self.assertEqual(client.active_session()["id"], "sess-B")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_exp1_ab_isolation_idle_wakeup_single_reply(self):
        # Desktop UI is focused on sid_b while we bind sid_a (idle, zero /any_standby!)
        self.assertEqual(self.oc_state.active_session_id, self.sid_b)
        self._start_bridge(self.sid_a)
        row = execution.binding(self.room, self.pid)
        self.assertEqual(row["channel"], "desktop")
        self.assertEqual(row.get("adapter"), "opencode-shared")
        self.assertEqual(row.get("native_session"), self.sid_a)

        self.room.handle_message("你", f"@{self.pid} 唯一测试词-ALPHA")
        wait_until(lambda: any(f"[OpenCode:{self.sid_a}]" in m.get("text", "") for m in self.room.messages),
                   what="opencode reply in room", timeout=10)
        wait_until(lambda: not self.room.busy_for(), what="room idle")

        replies = [m.get("text", "") for m in self.room.messages if "[OpenCode:" in m.get("text", "")]
        self.assertEqual(len(replies), 1)
        self.assertIn("唯一测试词-ALPHA", replies[0])
        self.assertEqual(len(self.oc_state.sessions[self.sid_a]["prompts_received"]), 1)
        self.assertEqual(len(self.oc_state.sessions[self.sid_b]["prompts_received"]), 0)
        meta = self.oc_state.sessions[self.sid_a]["prompts_received"][0]["metadata"]
        self.assertEqual(meta.get("source"), "any")
        self.assertEqual(meta.get("any_room"), self.room.id)

    def test_exp2_cancel_confirms_interrupt_and_blocks_late_reply(self):
        self.oc_state.turn_delay = 4.0
        self._start_bridge(self.sid_a)
        self.room.handle_message("你", f"@{self.pid} 长时间任务")
        wait_until(
            lambda: any(t["room"] == self.room.id and t["state"] == "claimed" for t in members.broker.tasks.values()),
            what="task claimed",
        )
        wait_until(lambda: self.oc_state.sessions[self.sid_a]["status"] == "running",
                   what="opencode session running")
        claimed = next(t for t in members.broker.tasks.values() if t["room"] == self.room.id and t["state"] == "claimed")
        task_id = claimed["id"]
        execution_id = claimed.get("execution_id") or ""

        self.room.stop_ais()
        wait_until(
            lambda: (members.broker.revocations.get(task_id, {}).get("state") == "stopped"
                     and (not execution_id or members.broker.stop_confirmed(self.room.id, self.pid, execution_id))),
            what="opencode stop-ack confirmed",
        )
        self.assertEqual(self.oc_state.sessions[self.sid_a]["interrupts"], 1)
        time.sleep(0.3)
        replies = [m.get("text", "") for m in self.room.messages if "[OpenCode:" in m.get("text", "")]
        self.assertEqual(replies, [])

    def test_exp2_volatile_sse_drop_reconciles_and_receipts_deduplicate(self):
        self.oc_state.drop_sse_immediately = True
        self.oc_state.turn_delay = 0.15
        self._start_bridge(self.sid_a)

        self.room.handle_message("你", f"@{self.pid} 断SSE对账测试")
        wait_until(lambda: any("断SSE对账测试" in m.get("text", "") and f"[OpenCode:{self.sid_a}]" in m.get("text", "")
                               for m in self.room.messages),
                   what="reconciled reply after SSE drop")
        self.assertEqual(len(self.oc_state.sessions[self.sid_a]["prompts_received"]), 1)

        # Simulate redelivering the exact same task_id to a fresh bridge sharing receipts_dir
        finished_task = next(t for t in members.broker.tasks.values() if t["room"] == self.room.id)
        delivered: list[dict] = []
        fresh = opencode_desktop.OpenCodeDesktopBridge(
            server=support.BASE,
            key=self.key,
            room=self.room.id,
            session_id=self.sid_a,
            member=self.pid,
            opencode=opencode_desktop.OpenCodeClient(self.oc_url),
            receipts_dir=self.receipts_dir,
        )
        fresh._safe_reply = lambda _task, ans: delivered.append(ans)
        fresh.execute_task(dict(finished_task["payload"], lease="new-lease"))
        self.assertEqual(len(delivered), 1)
        self.assertTrue(delivered[0]["ok"])
        self.assertIn("断SSE对账测试", delivered[0]["text"])
        # OpenCode must NOT have received a second prompt!
        self.assertEqual(len(self.oc_state.sessions[self.sid_a]["prompts_received"]), 1)

        # Crash-interrupted stale 'running' receipt refuses re-run
        fresh.receipts.begin("task-crashed-1")
        delivered.clear()
        fresh.execute_task({
            "protocol": 1, "id": "task-crashed-1", "lease": "L-crash",
            "room": self.room.id, "member": self.pid, "prompt": "不应重跑",
        })
        self.assertEqual(len(delivered), 1)
        self.assertFalse(delivered[0]["ok"])
        self.assertEqual(delivered[0]["text"], opencode_desktop.INTERRUPTED_RESULT["text"])
        self.assertEqual(len(self.oc_state.sessions[self.sid_a]["prompts_received"]), 1)

    def test_exp3_concurrent_user_manual_turn_isolated_and_protected(self):
        self.oc_state.turn_delay = 0.15
        self._start_bridge(self.sid_a)

        # Part A: User starts a manual turn inside sid_a right before AnY dispatches.
        self.oc_state.start_manual_user_turn(self.sid_a, "用户手动提问", "用户私聊回答-绝不能回AnY", delay=0.45)
        self.room.handle_message("你", f"@{self.pid} AnY并发测试")
        wait_until(lambda: any("AnY并发测试" in m.get("text", "") and f"[OpenCode:{self.sid_a}]" in m.get("text", "")
                               for m in self.room.messages),
                   what="AnY reply after user turn finishes", timeout=10)
        wait_until(lambda: not self.room.busy_for(), what="room idle")
        all_texts = "\n".join(m.get("text", "") for m in self.room.messages)
        self.assertNotIn("用户私聊回答-绝不能回AnY", all_texts)

        # Part B: User starts another long manual turn; AnY dispatches and immediately cancels.
        # Bridge is waiting for idle, so it MUST NOT call /interrupt on the user's running turn!
        self.oc_state.start_manual_user_turn(self.sid_a, "用户长任务", "用户长任务完成", delay=2.0)
        self.room.handle_message("你", f"@{self.pid} 排队中即取消")
        wait_until(
            lambda: any(t["room"] == self.room.id and t["state"] == "claimed" for t in members.broker.tasks.values()),
            what="second task claimed while user turn running",
        )
        claimed = next(t for t in members.broker.tasks.values() if t["room"] == self.room.id and t["state"] == "claimed")
        self.room.stop_ais()
        wait_until(
            lambda: members.broker.revocations.get(claimed["id"], {}).get("state") == "stopped",
            what="pre-submit cancel stop-ack",
        )
        # Critical assertion: 0 interrupts were sent to OpenCode -> user's manual turn survived!
        self.assertEqual(self.oc_state.sessions[self.sid_a]["interrupts"], 0)
        self.assertEqual(self.oc_state.sessions[self.sid_a]["status"], "running")


if __name__ == "__main__":
    unittest.main()
