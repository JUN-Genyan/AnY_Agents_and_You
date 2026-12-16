# -*- coding: utf-8 -*-
"""Contract tests for any-harness-bridge/1.

The fake Harness is the reference implementation in examples/harness_bridge_stub.py;
these tests pin the protocol so a real Harness author and AnY agree on the wire.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_BOOT_TMP = tempfile.mkdtemp(prefix="rt_hb_")
os.environ["ROUNDTABLE_LOG_DIR"] = _BOOT_TMP

from bridge import common, connections, discovery, registry  # noqa: E402
from bridge import harness_bridge as hb  # noqa: E402

from bridge.http_server import BoundedServer

spec = importlib.util.spec_from_file_location("harness_bridge_stub", ROOT / "examples" / "harness_bridge_stub.py")
stub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stub)


def write_manifest(directory, name="myharness", url="http://127.0.0.1:39211", **extra):
    data = {
        "protocol": hb.PROTOCOL,
        "id": name,
        "name": "My Harness",
        "version": "0.1.0",
        "transport": {"type": "local-http", "url": url},
        "auth": {"type": "pairing-token"},
        "capabilities": {"submit_prompt": True, "observe_turn": True, "cancel_turn": True},
    }
    data.update(extra)
    path = os.path.join(directory, name + ".json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    return path, data


class TestValidation(unittest.TestCase):
    def test_valid_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, data = write_manifest(tmp)
            manifest = hb.load_manifest_file(path)
            self.assertEqual(manifest["protocol"], hb.PROTOCOL)
            self.assertEqual(manifest["transport"]["url"], "http://127.0.0.1:39211")
            self.assertTrue(manifest["capabilities"]["submit_prompt"])
            self.assertFalse(manifest["capabilities"]["native_session"])

    def test_rejects_non_loopback_and_userinfo(self):
        for url in ("http://192.168.1.10:9000", "http://example.com", "http://user:pw@127.0.0.1:1",
                    "http://127.0.0.1:1/x?query=1", "ftp://127.0.0.1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                hb.validate_endpoint(url)
        self.assertEqual(hb.validate_endpoint("http://localhost:8080/"), "http://localhost:8080")
        self.assertEqual(hb.validate_endpoint("http://[::1]:8080"), "http://[::1]:8080")

    def test_rejects_wrong_protocol_unknown_caps_bad_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, data = write_manifest(tmp, protocol="mcp")
            with self.assertRaises(ValueError):
                hb.validate_manifest(data)
            path, data = write_manifest(tmp, capabilities={"submit_prompt": True, "fly": True})
            with self.assertRaises(ValueError):
                hb.validate_manifest(data)
            path, data = write_manifest(tmp, id="Bad Id!")
            with self.assertRaises(ValueError):
                hb.validate_manifest(data)
            path, data = write_manifest(tmp, auth={"type": "none"})
            with self.assertRaises(ValueError):
                hb.validate_manifest(data)

    def test_trust_fails_closed_after_edit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"ANY_HARNESS_MANIFEST_DIR": tmp}):
            path, data = write_manifest(tmp)
            old_log = common.LOG_DIR
            common.LOG_DIR = hb.common.LOG_DIR = tmp
            try:
                result = hb.trust_manifest(path)
                self.assertTrue(hb.is_trusted(result["fingerprint"]))
                hb.load_trusted_manifest(path)
                # editing the manifest after trust must invalidate it
                data["version"] = "0.2.0-evil"
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(data, handle)
                with self.assertRaises(ValueError):
                    hb.load_trusted_manifest(path)
            finally:
                common.LOG_DIR = hb.common.LOG_DIR = old_log

    def test_trust_outside_manifest_dir_refused(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            path, data = write_manifest(other)
            with patch.dict(os.environ, {"ANY_HARNESS_MANIFEST_DIR": tmp}):
                with self.assertRaises(ValueError):
                    hb.trust_manifest(path)

    def test_scan_reports_invalid_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_manifest(tmp, name="good")
            with open(os.path.join(tmp, "broken.json"), "w", encoding="utf-8") as handle:
                handle.write("{not json")
            rows = hb.scan_manifests([tmp])
            by_name = {os.path.basename(row["path"]): row for row in rows}
            self.assertTrue(by_name["good.json"]["valid"])
            self.assertFalse(by_name["broken.json"]["valid"])
            self.assertIn("error", by_name["broken.json"])


class HarnessServerFixture:
    def __init__(self):
        self.server = None
        self.thread = None
        self.url = ""

    def __enter__(self):
        with stub.STATE.lock:
            stub.STATE.tokens.clear()
            stub.STATE.sessions.clear()
        self.state_dir = tempfile.mkdtemp(prefix="rt_hb_engine_")
        stub.reset_engine(self.state_dir)
        self.server = BoundedServer(("127.0.0.1", 0), stub.Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class TestProtocolContract(unittest.TestCase):
    def test_full_roundtrip_and_authz(self):
        with HarnessServerFixture() as fixture:
            anon = hb.BridgeClient(fixture.url)
            hello = hb.hello(anon)
            self.assertEqual(hello["protocol"], hb.PROTOCOL)
            self.assertTrue(hello["capabilities"]["submit_prompt"])

            # session methods require pairing first
            with self.assertRaises(hb.BridgeError) as ctx:
                hb.open_session(anon, {"session": "", "room": {}, "member": {}, "mode": "discuss"})
            self.assertIn("通道密钥", str(ctx.exception))

            token = "tok-" + "x" * 40
            paired = hb.pair(anon, token=token, contact_id="myharness", label="My Harness")
            self.assertTrue(paired["accepted"])

            client = hb.BridgeClient(fixture.url, token)
            opened = hb.open_session(client, {"session": "", "room": {"id": "r1"}, "member": {"id": "myharness"}, "mode": "discuss"})
            self.assertTrue(opened["session"])
            self.assertFalse(opened["resumed"])

            task_id, lease = "t-1", "lease-1"
            accepted = hb.start_turn(client, {
                "task_id": task_id, "lease": lease, "prompt": "你好", "mode": "discuss",
                "room": {"id": "r1"}, "member": {"id": "myharness"}, "session": {"id": opened["session"]},
                "permissions": {}, "timeout_sec": 30, "allow_work": False,
            })
            turn_id = accepted["turn_id"]

            # wrong lease must not observe or cancel the turn
            with self.assertRaises(hb.BridgeError):
                hb.turn_status(client, task_id=task_id, lease="wrong", turn_id=turn_id)

            deadline = time.time() + 10
            cursor = 0
            seen_progress = False
            final = None
            while time.time() < deadline:
                status = hb.turn_status(client, task_id=task_id, lease=lease, turn_id=turn_id, cursor=cursor)
                cursor = status["cursor"]
                seen_progress = seen_progress or any(e["type"] == "turn/progress" for e in status["events"])
                if status["state"] in hb.TERMINAL_TURN_STATES:
                    final = status
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final, "turn never finished")
            self.assertEqual(final["state"], "completed")
            self.assertTrue(final["ok"])
            self.assertIn("回声", final["text"])
            self.assertTrue(seen_progress)

            # session resume returns the same id
            resumed = hb.open_session(client, {"session": opened["session"], "room": {}, "member": {}, "mode": "discuss"})
            self.assertEqual(resumed["session"], opened["session"])
            self.assertTrue(resumed["resumed"])
            hb.close_session(client, opened["session"])

    def test_cancel_turn(self):
        with HarnessServerFixture() as fixture:
            token = "tok-" + "y" * 40
            hb.pair(hb.BridgeClient(fixture.url), token=token, contact_id="c", label="c")
            client = hb.BridgeClient(fixture.url, token)
            opened = hb.open_session(client, {"session": "", "room": {}, "member": {}, "mode": "discuss"})
            accepted = hb.start_turn(client, {
                "task_id": "t-2", "lease": "l-2", "prompt": "长任务", "mode": "work",
                "room": {}, "member": {}, "session": {"id": opened["session"]},
                "permissions": {}, "timeout_sec": 30, "allow_work": False,
            })
            result = hb.cancel_turn(client, task_id="t-2", lease="l-2", turn_id=accepted["turn_id"])
            self.assertTrue(result["cancelled"])
            status = hb.turn_status(client, task_id="t-2", lease="l-2", turn_id=accepted["turn_id"])
            self.assertEqual(status["state"], "cancelled")

    def test_turn_start_dedupe_never_reexecutes(self):
        """Idempotent dispatch: same task id + lease returns the existing turn;
        same task id with a different lease is rejected; a finished task is
        answered from the durable receipt even after an engine restart."""
        with HarnessServerFixture() as fixture:
            token = "tok-" + "d" * 40
            hb.pair(hb.BridgeClient(fixture.url), token=token, contact_id="c", label="c")
            client = hb.BridgeClient(fixture.url, token)
            opened = hb.open_session(client, {"session": "", "room": {}, "member": {}, "mode": "discuss"})
            params = {
                "task_id": "task-dedupe", "lease": "lease-1", "prompt": "计费侧效应", "mode": "work",
                "room": {}, "member": {}, "session": {"id": opened["session"]},
                "permissions": {}, "timeout_sec": 30, "allow_work": False,
            }
            first = hb.start_turn(client, params)
            second = hb.start_turn(client, params)
            self.assertEqual(first["turn_id"], second["turn_id"])
            self.assertTrue(second.get("deduplicated"))

            with self.assertRaises(hb.BridgeError):
                hb.start_turn(client, dict(params, lease="different-lease"))

            deadline = time.time() + 10
            final = None
            while time.time() < deadline:
                status = hb.turn_status(client, task_id="task-dedupe", lease="lease-1", turn_id=first["turn_id"])
                if status["state"] in hb.TERMINAL_TURN_STATES:
                    final = status
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final)
            self.assertEqual(final["state"], "completed")

            # Simulate a Harness restart: a fresh engine over the same state
            # dir must answer from the receipt without re-executing anything.
            stub.reset_engine(fixture.state_dir)
            retry = hb.start_turn(client, params)
            self.assertTrue(retry.get("deduplicated"))
            self.assertNotEqual(retry["turn_id"], first["turn_id"], "receipt turns are synthesized, not re-run")
            status = hb.turn_status(client, task_id="task-dedupe", lease="lease-1", turn_id=retry["turn_id"])
            self.assertEqual(status["state"], "completed")
            self.assertIn("回声", status["text"])

    def test_interrupted_task_refuses_rerun(self):
        """A stale running receipt (crash mid-task) must refuse re-execution."""
        with HarnessServerFixture() as fixture:
            token = "tok-" + "e" * 40
            hb.pair(hb.BridgeClient(fixture.url), token=token, contact_id="c", label="c")
            client = hb.BridgeClient(fixture.url, token)
            opened = hb.open_session(client, {"session": "", "room": {}, "member": {}, "mode": "discuss"})
            engine = stub.engine()
            engine.receipts.begin("task-crashed")  # crash left a running receipt
            accepted = hb.start_turn(client, {
                "task_id": "task-crashed", "lease": "lease-x", "prompt": "重跑我", "mode": "work",
                "room": {}, "member": {}, "session": {"id": opened["session"]},
                "permissions": {}, "timeout_sec": 30, "allow_work": False,
            })
            status = hb.turn_status(client, task_id="task-crashed", lease="lease-x", turn_id=accepted["turn_id"])
            self.assertEqual(status["state"], "failed")
            self.assertIn("不自动重复执行", status["text"])

    def test_turns_queue_serially(self):
        """Two overlapping turns never run concurrently: the second is queued."""
        with HarnessServerFixture() as fixture:
            token = "tok-" + "q" * 40
            hb.pair(hb.BridgeClient(fixture.url), token=token, contact_id="c", label="c")
            client = hb.BridgeClient(fixture.url, token)
            opened = hb.open_session(client, {"session": "", "room": {}, "member": {}, "mode": "discuss"})
            def start(n):
                return hb.start_turn(client, {
                    "task_id": "queue-%d" % n, "lease": "l-%d" % n, "prompt": "第%d个" % n, "mode": "discuss",
                    "room": {}, "member": {}, "session": {"id": opened["session"]},
                    "permissions": {}, "timeout_sec": 30, "allow_work": False,
                })
            first_started = threading.Event()
            release_first = threading.Event()
            engine = stub.engine()
            execute = engine._execute_model

            def hold_first(turn_id):
                if engine.turns[turn_id]["task_id"] == "queue-1":
                    first_started.set()
                    release_first.wait(10)
                execute(turn_id)

            with patch.object(engine, "_execute_model", side_effect=hold_first):
                try:
                    one = start(1)
                    self.assertTrue(first_started.wait(5))
                    two = start(2)
                    early = hb.turn_status(client, task_id="queue-2", lease="l-2", turn_id=two["turn_id"])
                    self.assertEqual(early["state"], "queued")
                finally:
                    release_first.set()
            deadline = time.monotonic() + 10
            states = set()
            while time.monotonic() < deadline:
                s1 = hb.turn_status(client, task_id="queue-1", lease="l-1", turn_id=one["turn_id"])
                s2 = hb.turn_status(client, task_id="queue-2", lease="l-2", turn_id=two["turn_id"])
                states = {s1["state"], s2["state"]}
                if states == {"completed"}:
                    break
                time.sleep(0.05)
            self.assertEqual(states, {"completed"})

    def test_verify_roundtrip_against_stub(self):
        with HarnessServerFixture() as fixture:
            token = "tok-" + "z" * 40
            hb.pair(hb.BridgeClient(fixture.url), token=token, contact_id="myharness", label="My Harness")
            detail = hb.verify_roundtrip({"id": "myharness", "endpoint": fixture.url, "token": token}, timeout=10)
            self.assertIn("回环", detail)

    def test_call_turn_without_room(self):
        with HarnessServerFixture() as fixture:
            token = "tok-" + "w" * 40
            hb.pair(hb.BridgeClient(fixture.url), token=token, contact_id="myharness", label="My Harness")
            spec_row = {"id": "myharness", "endpoint": fixture.url, "token": token, "label": "My Harness", "default": ("", "")}
            ok, text, session, edits = hb.call_turn("myharness", spec_row, "测试prompt", None, "discuss", None)
            self.assertTrue(ok, text)
            self.assertIn("回声", text)
            self.assertTrue(session)


class TestDiscoveryIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.old_log = common.LOG_DIR
        common.LOG_DIR = discovery.LOG_DIR = connections.LOG_DIR = registry.LOG_DIR = hb.common.LOG_DIR = self.tmp.name
        os.makedirs(os.path.join(self.tmp.name, "agents.d"), exist_ok=True)
        discovery._state.update(scanning=False, last_scan=0.0, items=[])
        self.env_patch = patch.dict(os.environ, {"ANY_HARNESS_MANIFEST_DIR": self.tmp.name})
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        common.LOG_DIR = discovery.LOG_DIR = connections.LOG_DIR = registry.LOG_DIR = hb.common.LOG_DIR = self.old_log
        discovery._state.update(scanning=False, last_scan=0.0, items=[])
        self.tmp.cleanup()

    def test_scan_trust_pair_connect_flow(self):
        with HarnessServerFixture() as fixture:
            manifest_path, data = write_manifest(self.tmp.name, url=fixture.url)
            with patch.object(discovery, "load_catalog", return_value=[]), \
                 patch.object(discovery, "_uninstall_names", return_value=set()):
                st = discovery.scan()
            bridges = [x for x in st["items"] if x.get("level") == "bridge"]
            self.assertEqual(len(bridges), 1)
            item = bridges[0]
            self.assertFalse(item["bridge"]["trusted"])
            self.assertFalse(item["connected"])
            self.assertIn("信任", item["reason"])

            # cannot pair before trusting
            ok, res = discovery.connect_bridge(item["bridge"]["fingerprint"])
            self.assertFalse(ok)
            self.assertIn("信任", res["error"])

            ok, res = discovery.trust_manifest(manifest_path)
            self.assertTrue(ok, res)
            fp = res["fingerprint"]

            with patch.object(discovery, "load_catalog", return_value=[]), \
                 patch.object(discovery, "_uninstall_names", return_value=set()):
                ok, res = discovery.connect_bridge(fp)
            self.assertTrue(ok, res)
            pid = res["id"]
            self.assertEqual(res["via"], "bridge")
            saved = registry.get(pid)
            self.assertIsNotNone(saved)
            self.assertEqual(saved["driver"], "bridge")
            self.assertEqual(saved["endpoint"], fixture.url)
            self.assertTrue(saved["token"])
            self.assertEqual(saved["bridge"]["fingerprint"], fp)
            self.assertEqual(res["connection"]["state"], "ready")
            self.assertNotIn("token", json.dumps(registry.public(saved), ensure_ascii=False))

            # after pairing the scan shows it connected, not pending
            with patch.object(discovery, "load_catalog", return_value=[]), \
                 patch.object(discovery, "_uninstall_names", return_value=set()):
                st2 = discovery.scan()
            item2 = next(x for x in st2["items"] if x.get("level") == "bridge")
            self.assertTrue(item2["connected"])
            self.assertTrue(item2["bridge"]["paired"])

            # the saved contact really answers through the generic driver dispatch
            from bridge import drivers
            ok2, text, session, _ = drivers.call(pid, "合同测试", None, (), "discuss", None)
            self.assertTrue(ok2, text)
            self.assertIn("回声", text)

    def test_room_dispatch_end_to_end(self):
        """A real room mentions the bridge contact; the real drivers.call path
        must carry the turn to the stub Harness and post its reply."""
        from bridge import room as R
        with HarnessServerFixture() as fixture:
            manifest_path, data = write_manifest(self.tmp.name, url=fixture.url)
            ok, tres = discovery.trust_manifest(manifest_path)
            self.assertTrue(ok, tres)
            with patch.object(discovery, "load_catalog", return_value=[]),                  patch.object(discovery, "_uninstall_names", return_value=set()):
                ok, res = discovery.connect_bridge(tres["fingerprint"])
            self.assertTrue(ok, res)
            pid = res["id"]
            wd = tempfile.mkdtemp(prefix="rt_hb_wd_")
            room = R.rooms.create("桥协议房间", "", wd, participants=[pid])
            try:
                room.handle_message("你", "@%s 说句话" % pid)
                deadline = time.time() + 20
                reply = ""
                while time.time() < deadline:
                    reply = next((m.get("text", "") for m in reversed(room.messages)
                                  if m.get("speaker") == pid), "")
                    if reply:
                        break
                    time.sleep(0.1)
                self.assertIn("回声", reply or "(无回复) %s" % room.messages)
                sessions = [key for key in room.meta if key == pid + "_session"]
                self.assertTrue(sessions, "会话 id 应被房间记住")
            finally:
                R.rooms.discard(room.id) if hasattr(R.rooms, "discard") else None

    def test_invalid_manifest_is_surfaced_not_silent(self):
        with open(os.path.join(self.tmp.name, "broken.json"), "w", encoding="utf-8") as handle:
            handle.write('{"protocol": "wrong"}')
        with patch.object(discovery, "load_catalog", return_value=[]), \
             patch.object(discovery, "_uninstall_names", return_value=set()):
            st = discovery.scan()
        bad = [x for x in st["items"] if x["id"].startswith("invalid-manifest-")]
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0]["level"], "unsupported")
        self.assertIn("清单无效", bad[0]["reason"])


if __name__ == "__main__":
    unittest.main()
