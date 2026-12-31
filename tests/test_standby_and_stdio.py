# -*- coding: utf-8 -*-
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
_BOOT_TMP = tempfile.mkdtemp(prefix="rt_standby_")
os.environ["ROUNDTABLE_LOG_DIR"] = _BOOT_TMP

from bridge import access, common, drivers, mcp, mcp_stdio, members, registry, room as R


class TestStandbyAndPrompts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.old_log = common.LOG_DIR
        common.LOG_DIR = self.tmp.name
        os.makedirs(os.path.join(self.tmp.name, "agents.d"), exist_ok=True)
        os.makedirs(os.path.join(self.tmp.name, "meetings"), exist_ok=True)
        members.broker = members.Broker()
        registry.save_agent({"id": "ide-agent", "label": "IDE Agent", "driver": "external", "enabled": True})
        self.key = access.credential("ide-agent")
        self.room = R.rooms.create("待命测试", "", self.tmp.name)
        self.room.set_participants(["ide-agent"])

    def tearDown(self):
        common.LOG_DIR = self.old_log
        self.tmp.cleanup()

    def test_desktop_panel_receives_without_a_standby_prompt(self):
        from bridge import connections

        def rpc(method, **params):
            return mcp.handle_http(json.dumps({"jsonrpc": "2.0", "id": 17, "method": method,
                                               "params": params}), self.key)[1]

        def tool(name, **args):
            return rpc("tools/call", name=name, arguments=args)["result"]

        def payload(result):
            self.assertFalse(result["isError"], result)
            return json.loads(result["content"][0]["text"])

        self.assertIn("error", rpc("resources/read", uri=mcp.PANEL_URI))
        self.assertTrue(tool("desktop_listen", worker="panel-a")["isError"])
        registry.save_agent({"id": "ide-agent", "driver": "external", "enabled": True,
                             "desktop": {"host": "antigravity"}})
        self.assertIn("resources", rpc("initialize")["result"]["capabilities"])
        self.assertTrue(connections.status("ide-agent")["mcp_recent"])
        self.assertFalse(members.broker.status("ide-agent")["automatic"])
        panel = next(t for t in rpc("tools/list")["result"]["tools"] if t["name"] == "any_desktop")
        resource = rpc("resources/read", uri=panel["_meta"]["ui"]["resourceUri"])["result"]["contents"][0]
        self.assertIn("ui/message", resource["text"])
        self.assertNotIn(self.key, resource["text"])
        self.assertIn("error", rpc("resources/read", uri="ui://any/unknown"))
        for i in range(2):
            notice, reply = {}, []
            listener = threading.Thread(target=lambda notice=notice: notice.update(payload(tool("desktop_listen", worker="panel-a"))), daemon=True)
            listener.start()
            for _ in range(100):
                if members.broker.status("ide-agent")["automatic"]:
                    break
                time.sleep(.02)
            self.assertFalse(members.broker.status("ide-agent")["allow_work"])
            caller = threading.Thread(target=lambda reply=reply: reply.extend(drivers.call("ide-agent", "private prompt", None, (), "discuss", self.room)), daemon=True)
            caller.start()
            listener.join(6)
            self.assertEqual(set(notice), {"task", "status"})
            self.assertEqual(notice["status"], "task")
            content = payload(tool("desktop_task", task=notice["task"]))
            self.assertIn("private prompt", content["task"]["prompt"])
            self.assertTrue(tool("desktop_listen", worker="panel-other")["isError"])
            args = dict(worker=content["worker"], task=notice["task"], lease=content["task"]["lease"], ok=True, text="桌面回复")
            if not i:
                self.assertFalse(payload(tool("reply_task", **args))["duplicate"])
                self.assertTrue(payload(tool("reply_task", **args))["duplicate"])
            else:
                self.room.set_participants([])
                self.assertTrue(tool("reply_task", **args)["isError"])
            self.assertTrue(tool("desktop_task", task=notice["task"])["isError"])
            caller.join(5)
            self.assertEqual(reply[0], not i)
        self.assertTrue(payload(tool("desktop_listen", worker="panel-a", disconnect=True))["ok"])
        self.assertFalse(members.broker.status("ide-agent")["automatic"])
        members.broker.stop_standby("ide-agent")
        self.assertEqual(payload(tool("desktop_listen", worker="panel-a"))["status"], "stopped")

    def test_prompts_list_and_get(self):
        code, resp = mcp.handle_http(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "prompts/list"}), self.key)
        self.assertEqual(code, 200)
        prompts = resp["result"]["prompts"]
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0]["name"], "any_standby")

        code2, resp2 = mcp.handle_http(
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "prompts/get", "params": {"name": "any_standby"}}),
            self.key,
        )
        self.assertEqual(code2, 200)
        self.assertIn("any_standby", resp2["result"]["messages"][0]["content"]["text"])

    def test_standby_task_roundtrip_and_stop(self):
        # 1. Idle poll with timeout=0 registers standby status
        _, idle_resp = mcp.handle_http(
            json.dumps({
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "any_standby", "arguments": {"timeout": 0}},
            }),
            self.key,
        )
        payload = json.loads(idle_resp["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "idle")
        st = members.broker.status("ide-agent")
        self.assertTrue(st["automatic"])
        self.assertTrue(st["standby"])
        self.assertEqual(st["label"], "MCP 待命中")

        # 2. AnY dispatches a task while standby is polling
        result_box = {}

        def caller():
            ok, text, sid, _ = drivers.call("ide-agent", "请检查 README", None, (), "discuss", self.room)
            result_box.update(ok=ok, text=text, sid=sid)

        t = threading.Thread(target=caller, daemon=True)
        t.start()
        time.sleep(0.1)

        _, task_resp = mcp.handle_http(
            json.dumps({
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "any_standby", "arguments": {"timeout": 5}},
            }),
            self.key,
        )
        task_data = json.loads(task_resp["result"]["content"][0]["text"])
        self.assertEqual(task_data["status"], "task")
        worker = task_data["worker"]
        task = task_data["task"]

        _, reply_resp = mcp.handle_http(
            json.dumps({
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "reply_task",
                    "arguments": {
                        "worker": worker,
                        "task": task["id"],
                        "lease": task["lease"],
                        "ok": True,
                        "text": "@用户 README 已检查完毕",
                    },
                },
            }),
            self.key,
        )
        self.assertFalse(reply_resp["result"].get("isError"))
        t.join(5)
        self.assertTrue(result_box.get("ok"))
        self.assertEqual(result_box.get("text"), "@用户 README 已检查完毕")

        # 3. Stop standby from AnY side wakes up next/current standby call
        members.broker.stop_standby("ide-agent")
        self.assertFalse(members.broker.status("ide-agent")["automatic"])
        _, stop_resp = mcp.handle_http(
            json.dumps({
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "any_standby", "arguments": {"timeout": 5}},
            }),
            self.key,
        )
        stop_data = json.loads(stop_resp["result"]["content"][0]["text"])
        self.assertEqual(stop_data["status"], "stopped")

    def _standby(self, key, timeout=0, allow_work=None, reply="收到"):
        """在测试线程里走一次 MCP 待命调用，返回解析后的结果。"""
        args = {"timeout": timeout}
        if allow_work is not None:
            args["allow_work"] = allow_work
        _, resp = mcp.handle_http(
            json.dumps({
                "jsonrpc": "2.0",
                "id": int(time.time() * 1000) % 100000,
                "method": "tools/call",
                "params": {"name": "any_standby", "arguments": args},
            }),
            key,
        )
        return json.loads(resp["result"]["content"][0]["text"])

    def _standby_once(self, key, reply="收到", allow_work=None):
        """后台跑一次长轮询：领到任务就回复，把任务内容留给测试检查。"""
        box = {}

        def run():
            data = self._standby(key, timeout=5, allow_work=allow_work)
            box["data"] = data
            if data.get("status") != "task":
                return
            task = data["task"]
            box["task"] = task
            mcp.handle_http(
                json.dumps({
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {
                        "name": "reply_task",
                        "arguments": {"worker": data["worker"], "task": task["id"],
                                      "lease": task["lease"], "ok": True, "text": reply},
                    },
                }),
                key,
            )

        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t, box

    def test_standby_does_not_steal_a_cli_conversation(self):
        """桌面待命在线本身不能改变会话执行端。"""
        ok, err = registry.save_agent({"id": "claude-ide", "label": "Claude Desktop",
                                       "driver": "claude", "bin": ["python"], "enabled": True})
        self.assertTrue(ok, err)
        key = access.credential("claude-ide")
        self.room.set_participants(["ide-agent", "claude-ide"])

        idle = self._standby(key, timeout=0)
        self.assertEqual(idle["status"], "idle")
        st = members.broker.status("claude-ide")
        self.assertTrue(st["standby"], st)

        with patch.object(drivers.agents, "call_ai", return_value=(True,"@用户 CLI 已处理",None,[])) as cli:
            ok, text, sid, _ = drivers.call("claude-ide", "看一下 README", None, (), "discuss", self.room)
        self.assertTrue(ok, text)
        self.assertEqual(text, "@用户 CLI 已处理")
        cli.assert_called_once()
        self.assertEqual(members.broker.tasks,{})

    def test_standby_work_mode_needs_allow_work(self):
        """会话是干活模式时，待命端没显式允许改文件就只读参与。"""
        ok, err = registry.save_agent({"id": "claude-ide", "label": "Claude Desktop",
                                       "driver": "external", "enabled": True})
        self.assertTrue(ok, err)
        key = access.credential("claude-ide")
        self.room.set_participants(["ide-agent", "claude-ide"])
        ok, err = self.room.set_mode("work")
        self.assertTrue(ok, err)

        self._standby(key, timeout=0, allow_work=False)
        t, box = self._standby_once(key, allow_work=False)
        time.sleep(0.1)
        ok, text, _, _ = drivers.call("claude-ide", "改一下 README", None, (), "work", self.room)
        t.join(5)
        self.assertTrue(ok, text)
        self.assertEqual(box["task"]["mode"], "discuss")
        self.assertFalse(box["task"]["allow_work"])

        self._standby(key, timeout=0, allow_work=True)
        t2, box2 = self._standby_once(key, allow_work=True)
        time.sleep(0.1)
        ok2, text2, _, _ = drivers.call("claude-ide", "改一下 README", None, (), "work", self.room)
        t2.join(5)
        self.assertTrue(ok2, text2)
        self.assertEqual(box2["task"]["mode"], "work")
        self.assertTrue(box2["task"]["allow_work"])

    def test_silent_turn_preserves_original_lease_and_no_redelivery(self):
        from bridge import conn_settings
        pid = "ide-agent"
        broker = members.broker
        conn_settings.save(pid=pid, contact_values={"offline_after": 60})
        self._standby(self.key)
        answers = []
        thread = threading.Thread(target=lambda answers=answers: answers.append(
            drivers.call(pid, "long turn", None, (), "discuss", self.room)), daemon=True)
        thread.start()
        data = self._standby(self.key, timeout=3)
        task = data["task"]
        args = dict(worker=data["worker"], task=task["id"], lease=task["lease"], ok=True, text="one reply")
        with broker.condition:
            broker.workers[pid]["seen"] -= 181
            broker.condition.notify_all()
        thread.join(.6)
        self.assertTrue(thread.is_alive())
        st = broker.status(pid)
        self.assertFalse(st["automatic"])
        self.assertEqual(st["listener_state"], "unconfirmed")
        with self.assertRaises(members.MemberError):
            broker.standby(pid, self.key, {"worker": "new-worker", "timeout": 0})
        self.assertEqual(self._standby(self.key)["status"], "idle")
        with self.assertRaises(members.MemberError):
            broker.complete(pid, self.key, dict(args, lease="wrong"))
        self.assertFalse(broker.complete(pid, self.key, args)["duplicate"])
        thread.join(3)
        self.assertEqual(answers[0][:2], (True, "one reply"))
        self.assertTrue(broker.complete(pid, self.key, args)["duplicate"])

    def test_stop_and_deadline_still_reject_silent_replies(self):
        pid = "ide-agent"
        broker = members.broker
        for action in ("stop", "deadline"):
            broker.standby_stopped.clear()
            self._standby(self.key)
            answers = []
            thread = threading.Thread(target=lambda answers=answers: answers.append(
                drivers.call(pid, "long turn", None, (), "discuss", self.room)), daemon=True)
            thread.start()
            data = self._standby(self.key, timeout=3)
            tid = data["task"]["id"]
            with broker.condition:
                broker.workers[pid]["seen"] -= 181
                if action == "stop":
                    broker.stop_standby(pid)
                else:
                    broker.tasks[tid]["deadline"] = time.time() - 1
                args = dict(worker=data["worker"], task=tid, lease=data["task"]["lease"], ok=True, text="late")
                with self.assertRaises(members.MemberError):
                    broker.complete(pid, self.key, args)
                broker.condition.notify_all()
            thread.join(3)
            self.assertFalse(answers[0][0])
            if action == "deadline":
                self.assertEqual(answers[0][1], "成员任务超时")

    def test_expiry_unlimited_and_persistent_disable(self):
        from bridge import conn_settings
        pid = "ide-agent"
        self._standby(self.key)
        broker = members.broker
        broker.workers[pid]["started"] -= 481 * 60
        self.assertEqual(broker.status(pid)["listener_state"], "expired")
        self.assertEqual(self._standby(self.key)["status"], "expired")
        self.assertEqual(self._standby(self.key)["status"], "idle")
        conn_settings.save(pid=pid, contact_values={"standby_max": 0})
        broker.workers[pid]["started"] -= 5 * 86400
        self.assertEqual(self._standby(self.key)["status"], "idle")
        self.assertIsNone(broker.status(pid)["standby_until"])
        conn_settings.save(pid=pid, contact_values={"standby_enabled": 0}, merge=True)
        broker.sync_listeners(pid)
        members.broker = members.Broker()
        self.assertEqual(self._standby(self.key)["status"], "stopped")
        conn_settings.save(pid=pid, contact_values={"standby_enabled": 1}, merge=True)
        self.assertEqual(self._standby(self.key)["status"], "idle")
        self.assertEqual(conn_settings.get("standby_max", pid), 0)

    def test_cursor_panel_is_separate_and_has_no_vendor_target(self):
        registry.save_agent({"id": "ide-agent", "driver": "external", "enabled": True,
                             "desktop": {"host": "cursor"}})
        def rpc(method, **params):
            return mcp.handle_http(json.dumps({"jsonrpc":"2.0","id":1,"method":method,
                                               "params":params}), self.key)[1]["result"]
        panel = next(t for t in rpc("tools/list")["tools"] if t["name"] == "any_desktop")
        self.assertNotIn("com.google.antigravity/ui", panel["_meta"])
        resource = rpc("resources/read", uri=mcp.PANEL_URI)["contents"][0]["text"]
        self.assertIn("const cursor = 'cursor'", resource)
        self.assertNotIn(self.key, resource)
        self.assertFalse(members.broker.status("ide-agent")["automatic"])

    def test_stop_standby_cooldown_is_sticky(self):
        """点了停止待命后，循环里的 any_standby 不能马上把它复活。"""
        members.broker.stop_standby("ide-agent")
        self.assertIn("ide-agent", members.broker.standby_stopped)
        for _ in range(2):
            data = self._standby(self.key, timeout=0)
            self.assertEqual(data["status"], "stopped")
            self.assertGreater(data["resume_after"], 0)
        self.assertIn("ide-agent", members.broker.standby_stopped)
        self.assertFalse(members.broker.status("ide-agent")["automatic"])

        # 冷却结束后允许重新开启
        members.broker.standby_stopped["ide-agent"] -= members.STANDBY_STOP_COOLDOWN + 1
        data = self._standby(self.key, timeout=0)
        self.assertEqual(data["status"], "idle")
        self.assertNotIn("ide-agent", members.broker.standby_stopped)
        self.assertTrue(members.broker.status("ide-agent")["standby"])

    def test_stdio_parse_error(self):
        out = json.loads(mcp_stdio.forward_one("not-json"))
        self.assertEqual(out["error"]["code"], -32700)

    def test_stdio_uses_bounded_worker_pool(self):
        import io
        self.assertTrue(hasattr(mcp_stdio, "MAX_WORKERS"))
        seen_tids = set()
        lock = threading.Lock()
        count = 30
        raw_in = io.StringIO("".join('{"jsonrpc":"2.0","id":%d,"method":"ping"}\n' % i for i in range(count)))
        raw_out = io.StringIO()

        def spy_forward(line):
            time.sleep(0.01)
            with lock:
                seen_tids.add(threading.get_ident())
            return json.dumps({"jsonrpc": "2.0", "id": json.loads(line)["id"], "result": {}})

        with patch.object(sys, "stdin", raw_in), \
             patch.object(sys, "stdout", raw_out), \
             patch.object(mcp_stdio, "forward_one", side_effect=spy_forward):
            rc = mcp_stdio.main([])
        self.assertEqual(rc, 0)
        lines = [json.loads(x) for x in raw_out.getvalue().splitlines() if x.strip()]
        self.assertEqual(len(lines), count)
        self.assertLessEqual(len(seen_tids), mcp_stdio.MAX_WORKERS)

    def test_stdio_eof_does_not_hang_on_inflight_long_poll(self):
        import io
        started = threading.Event()
        gate = threading.Event()
        raw_in = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
        raw_out = io.StringIO()

        def slow_forward(_line):
            started.set()
            gate.wait(5)
            return None

        t0 = time.monotonic()
        try:
            with patch.object(sys, "stdin", raw_in), \
                 patch.object(sys, "stdout", raw_out), \
                 patch.object(mcp_stdio, "forward_one", side_effect=slow_forward):
                rc = mcp_stdio.main([])
            elapsed = time.monotonic() - t0
            self.assertEqual(rc, 0)
            self.assertTrue(started.wait(1))
            self.assertLess(elapsed, 1.5)
        finally:
            gate.set()


if __name__ == "__main__":
    unittest.main()
