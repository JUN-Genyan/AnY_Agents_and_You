"""Deterministic room integration tests. No live Harness or subscription required."""
import threading
import unittest
from unittest.mock import patch

import test_multiroom as support
from bridge import debate, execution, group_dispatch as group


class GroupDispatchTests(unittest.TestCase):
    def setUp(self):
        self.room = support.R.rooms.create("派发测试", "", support.WD, participants=["codex", "claude"])
        self.calls = []
        caller = patch.object(support.R, "ai_caller", self.answer)
        caller.start()
        self.addCleanup(caller.stop)

    def answer(self, ai, prompt, sid, images, mode, room):
        self.calls.append(ai)
        room.note_ctx(ai, {"turn_usage": {"input_tokens": 10, "output_tokens": 0, "secret": "hide"}})
        return True, "意见已提交", sid or "session-" + ai, []

    def send(self, **fields):
        status, data = self.room.send_once({"text": "参考 @claude", **fields}, "")
        self.assertEqual(status, 200, data)
        self.assertTrue(support.idle(self.room))
        return data

    def post(self, name, payload):
        return support.call("POST", support.rp(self.room, name), payload)

    def test_preview_and_silence(self):
        self.assertEqual(self.post("dispatch/settings", {"mode": "lead", "lead": "codex"})[0], 200)
        self.assertEqual(self.post("dispatch/preview", {"text": "继续"})[1]["targets"], ["codex"])
        self.assertEqual(len(self.room.messages), 0)
        self.send(targets=[], request_id="one")
        self.send(targets=[], request_id="one")
        self.assertEqual(self.room.send_once({"request_id": "one", "text": "参考 @claude"}, "")[0], 409)
        self.assertEqual(self.calls, [])
        self.assertEqual(group.find(self.room, 0)["executed_count"], 0)
        self.send(targets=["codex"])
        self.assertEqual(self.calls, ["codex"])
        row = self.room.meta["execution_log"][-1]
        self.assertEqual(row["usage"], {"input_tokens": 10, "output_tokens": 0})
        self.assertNotIn("参考", str(self.room.meta["dispatch_plans"]))

    def test_scoped_send_rechecks_preview_before_dispatch(self):
        status, p = self.post("dispatch/preview", {"text": "@codex"})
        self.assertEqual(status, 200)
        submission = {"text": "继续", "targets": p["targets"], "preview_rev": p["preview_rev"]}
        with self.room.lock:
            self.room.meta["dispatch_devices"] = ["updated"]
            self.room.save_meta()
        self.assertEqual(self.post("dispatch/send", submission)[0], 409)
        self.assertFalse(self.calls)
        self.assertFalse(self.room.messages)

    def test_named_and_invalid_selection(self):
        group.configure(self.room, {"mode": "named"})
        self.send(text="继续")
        self.send(targets=["missing"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.room.send_once({"targets": "bad", "text": "x"}, "")[0], 400)
        self.send()
        self.assertEqual(self.calls, ["claude"])

    def test_remote_not_in_default(self):
        original = execution.binding

        def bound(room, ai):
            return dict(original(room, ai), endpoint="member") if ai == "claude" else original(room, ai)

        with patch.object(execution, "binding", bound):
            self.assertEqual(group.plan(self.room, "讨论", None)["targets"], ["codex"])
            self.assertEqual(group.plan(self.room, "讨论", None)["relay"], ["codex"])
            self.assertEqual(group.plan(self.room, "@claude", None)["targets"], ["claude"])

    def test_once_only_relay(self):
        with patch.object(support.R, "ai_caller", return_value=(True, "@claude 请补充", "s", [])):
            self.send(targets=["codex"])
        request, = group.invitations(self.room)
        self.assertEqual(self.post("dispatch/approve", request)[0], 200)
        self.assertTrue(support.idle(self.room))
        self.assertEqual(self.post("dispatch/approve", request)[0], 400)
        self.assertEqual(self.calls, ["claude"])

    def test_budget_applies_to_root(self):
        group.configure(self.room, {"mode": "free", "limit": 0})
        with patch.object(support.R, "ai_caller", return_value=(True, "@claude 继续", "s", [])):
            self.send(text="@codex 工作")
        self.assertEqual(group.find(self.room, 0)["blocked_reasons"], ["relay_limit"])
        self.assertEqual(group.find(self.room, 0)["executed_count"], 1)

    def test_late_success_is_rejected(self):
        started, stopped = threading.Event(), threading.Event()

        def late(*args):
            started.set()
            stopped.wait(5)
            return True, "不应该发布 @claude", "late", []

        with patch.object(support.R, "ai_caller", late):
            self.room.send_once({"text": "做事", "targets": ["codex"]}, "")
            self.assertTrue(started.wait(5))
            self.room.stop_ais(["codex"])
            stopped.set()
            self.assertTrue(support.idle(self.room))
        self.assertNotIn("不应该发布", str(self.room.messages))
        self.assertNotEqual(self.room.meta.get("codex_session"), "late")
        self.assertEqual(self.room.meta["last_stop"]["codex"]["result"], "rejected")
        self.assertEqual(self.room.meta["last_stop"]["codex"]["usage_status"], "unknown")

    def test_lazy_compaction_and_late_recall(self):
        self.send(text="旧的要求", targets=["claude"])
        with patch.object(support.R, "ai_native_compact", return_value=False):
            with patch.object(support.R, "ai_caller", return_value=(True, "旧摘要", "s", [])) as call:
                self.room.compact_one("claude")
                self.assertEqual(call.call_count, 1)
        self.assertIn("旧摘要", self.room.build_prompt("claude")[0])
        self.room.recall_message(0, "你")
        self.assertNotIn("旧摘要", self.room.build_prompt("claude")[0])

    def test_compaction_races(self):
        self.send(text="敏感", targets=["claude"])

        def change(*args):
            self.room.recall_message(0, "你")
            return True, "过期摘要", "s", []

        with patch.object(support.R, "ai_native_compact", return_value=False), patch.object(support.R, "ai_caller", change):
            self.assertIn("取消", self.room.compact_one("claude"))
        self.assertNotIn("过期摘要", str(self.room.meta))

    def test_new_messages_during_compaction_are_delivered(self):
        self.send(text="旧要求", targets=["claude"])

        def arriving(*args):
            self.room.add_message("你", "新要求")
            return True, "摘要", "s", []

        with patch.object(support.R, "ai_native_compact", return_value=False), patch.object(support.R, "ai_caller", arriving):
            self.room.compact_one("claude")
        self.assertIn("新要求", self.room.build_prompt("claude")[0])

    def test_permissions_change_invalidates_summary_even_after_restore(self):
        self.send(text="敏感", targets=["claude"])

        def change(*args):
            with self.room.lock:
                previous = self.room.meta.get("dispatch_devices", [])
                self.room.meta["dispatch_devices"] = ["changed"]
                self.room.save_meta()
                self.room.meta["dispatch_devices"] = previous
                self.room.save_meta()
            return True, "过期摘要", "s", []

        with patch.object(support.R, "ai_native_compact", return_value=False), patch.object(support.R, "ai_caller", change):
            self.assertIn("取消", self.room.compact_one("claude"))
        self.assertNotIn("过期摘要", str(self.room.meta))

    def test_protect_and_reconcile(self):
        def fail(ai, *args):
            if ai == "claude":
                return False, "认证超时", None, []
            return True, "独立意见", "session", []

        with patch.object(debate, "AUTO_RETRY_LIMIT", 0), patch.object(support.R, "ai_caller", fail):
            self.assertEqual(self.post("debate/start", {"topic": "原题", "max_rounds": 1})[0], 200)
            self.assertTrue(support.idle(self.room))
        self.assertEqual(self.post("debate/start", {"topic": "误开"})[0], 409)
        self.send(targets=["claude"])
        state = debate.snapshot(self.room)
        item, = state["candidates"]
        self.assertEqual(self.post("debate/resume", {"resume_id": state["resume_id"], "adopt": [item["id"]]})[0], 200)
        self.assertTrue(support.idle(self.room))
        self.assertEqual(self.calls, ["claude", "codex"])
        self.assertEqual(debate.snapshot(self.room)["status"], "completed")


if __name__ == "__main__":
    unittest.main()
