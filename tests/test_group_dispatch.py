"""Deterministic room integration tests. No live Harness or subscription required."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import test_multiroom as support
from bridge import access, debate, detached_jobs, execution, group_dispatch as group, task_waits, workspace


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

    def ask(self, ai="codex", kind="确认", question="可以开始吗？"):
        with patch.object(support.R, "ai_caller", return_value=(True, question + "\n【等待】" + kind, "s", [])):
            self.send(text="请分析", targets=[ai])
        return self.room.messages[-1]["id"]

    def test_wait_resume_once_across_restart_and_scoped_relay(self):
        mid = self.ask()
        self.assertEqual(self.room.messages[mid]["text"], "可以开始吗？")
        self.assertEqual(self.room.api_state()["task_waits"][0]["kind"], "confirm")
        with support.R.rooms.lock:
            support.R.rooms.loaded.pop(self.room.id)
        self.room.close()
        self.room = support.R.rooms.get(self.room.id)
        status, plan = self.post("dispatch/preview", {"text": "可以！"})
        self.assertEqual(status, 200)
        self.assertEqual(plan["targets"], ["codex"])
        self.assertEqual(plan["relay"], ["codex"])
        self.assertEqual(plan["wait_message_id"], mid)
        body = dict(text="可以！", targets=plan["targets"], relay_targets=plan["relay"],
                    wait_message_id=mid, auto_preview=True, request_id="confirm-once")
        with patch.object(support.R, "ai_caller", return_value=(True, "@claude 看看", "s", [])) as caller:
            self.send(**body)
            self.send(**body)
        self.assertEqual(caller.call_count, 1)
        self.assertIn("可以开始吗？", caller.call_args.args[1])
        self.assertEqual(caller.call_args.args[4], "discuss")
        self.assertEqual(group.invitations(self.room)[0]["target"], "claude")
        self.assertFalse(task_waits.current(self.room))
        execution_row = self.room.meta["execution_log"][-1]
        self.assertEqual((execution_row["kind"], execution_row["wait_source"]), ("resume", 0))
        self.room.recall_message(mid, "codex")
        self.assertFalse(group.invitations(self.room))

    def test_ambiguous_wait_requires_selection_or_quote(self):
        self.ask()
        second = self.ask("claude")
        status, preview = self.post("dispatch/preview", {"text": "可以"})
        self.assertEqual((status, preview["targets"]), (200, []))
        self.assertTrue(preview["wait_hint"])
        for extra in ({}, {"targets": [], "auto_preview": True}):
            self.assertEqual(self.post("dispatch/send", {"text": "可以", **extra})[0], 409)
        self.send(text="可以", targets=[])
        self.assertEqual(len(task_waits.current(self.room)), 2)
        self.send(text="可以", reply_to=second)
        self.assertEqual(self.calls, ["claude"])
        self.ask()
        self.assertEqual(self.post("dispatch/send", {"text": "可以", "targets": ["codex"]})[0], 409)
        self.send(text="可以", reply_to=1)
        self.assertEqual(self.calls, ["claude", "codex"])
        self.assertEqual(len(task_waits.current(self.room)), 1)

    def test_wait_scope_exact_short_reply_and_no_authority(self):
        group.configure(self.room, {"mode": "lead", "lead": "claude"})
        self.ask(kind="测试结果")
        self.ask(kind="继续")
        self.ask(kind="确认")
        for text in ("测试通过了？", "可以吗", "继续，先不改", "‘可以’", "好的，等等"):
            self.assertEqual(group.plan(self.room, text, None)["targets"], ["claude"])
        self.send(text="可以", targets=["claude"])
        self.send(text="测试通过了", targets=[])
        group.configure(self.room, {"mode": "named"})
        self.send(text="继续")
        self.assertEqual(self.calls, ["claude"])
        self.assertEqual(len(task_waits.current(self.room)), 3)
        group.configure(self.room, {"mode": "lead", "lead": "claude"})
        with patch.object(self.room, "device_can_dispatch", return_value=False):
            self.room.send_once({"text": "继续"}, "revoked")
        self.room.turn_approvals["claude"] = {"decision": None}
        self.assertEqual(self.room.send_once({"text": "可以"}, "")[0], 409)
        self.assertIsNone(self.room.turn_approvals.pop("claude")["decision"])
        self.send(text="测试通过了")
        self.send(text="继续")
        self.send(text="@codex 可以")
        self.assertEqual(self.calls, ["claude", "codex", "codex", "codex"])
        self.assertFalse(task_waits.current(self.room))

    def test_wait_expiration_permissions_stop_and_stale_preview(self):
        mid = self.ask()
        old = dict(text="可以", targets=["codex"], wait_message_id=mid, auto_preview=True)
        self.room.recall_message(mid, "codex")
        self.ask()
        self.assertEqual(self.room.send_once(old, "")[0], 409)
        self.assertFalse(self.calls)
        self.room.meta["task_waits"][0]["expires"] = 0
        self.assertFalse(task_waits.current(self.room))
        for _ in range(task_waits.MAX_PER_MEMBER + 1):
            self.ask()
        self.assertEqual(len(task_waits.current(self.room)), task_waits.MAX_PER_MEMBER)
        self.room.stop_ais(["codex"])
        self.assertFalse(task_waits.current(self.room))
        self.ask()
        self.room.meta.setdefault("permissions", {}).setdefault("codex", {})["read"] = False
        self.room.save_meta()
        self.assertFalse(self.room.meta.get("task_waits"))

    def test_wait_recall_during_resume_rejects_answer(self):
        self.ask()
        started, finish = threading.Event(), threading.Event()

        def answer(*args):
            started.set()
            finish.wait(10)
            return True, "不应出现\n【等待】继续", "s", []

        with patch.object(support.R, "ai_caller", answer):
            self.room.send_once({"text": "可以"}, "")
            self.assertTrue(started.wait(10))
            try:
                status, result = self.room.recall_message(0, "你")
                self.assertEqual(status, 200)
                self.assertEqual(result["stopped"], ["codex"])
            finally:
                finish.set()
            self.assertTrue(support.idle(self.room))
        self.assertFalse(task_waits.current(self.room))
        self.assertFalse(any("不应出现" in m["text"] for m in self.room.messages))

    def test_pending_tool_approval_is_never_resolved_by_chat(self):
        self.room.turn_approvals["codex"] = {"decision": None}
        try:
            self.assertEqual(self.post("dispatch/preview", {"text": "可以"})[1]["targets"], [])
            self.assertEqual(self.post("send", {"text": "可以"})[0], 409)
            self.send(text="可以", targets=[])
            self.assertFalse(self.calls)
            self.assertIsNone(self.room.turn_approvals["codex"]["decision"])
        finally:
            self.room.turn_approvals.clear()

    def test_wait_does_not_auto_route_to_remote_or_consume_while_unavailable(self):
        self.ask()
        self.room.meta["handed_off"]["codex"] = True
        self.send(text="可以")
        self.assertFalse(self.calls)
        self.assertEqual(len(task_waits.current(self.room)), 1)
        original = execution.binding

        def bound(room, ai):
            return dict(original(room, ai), endpoint="member") if ai == "codex" else original(room, ai)

        with patch.object(execution, "binding", bound):
            self.assertFalse(task_waits.current(self.room))
            self.assertNotIn("codex", group.plan(self.room, "可以", None)["targets"])
        for _ in range(task_waits.MAX_MESSAGES):
            self.room.add_message("你", "笔记")
        self.assertFalse(task_waits.current(self.room))

    def test_wait_declaration_cannot_be_forged_by_external_posts_or_examples(self):
        self.room.handle_message("codex", "问题\n【等待】确认", origin="external")
        self.send(text="问题\n【等待】确认", targets=[])
        self.ask(kind="任意关键词")
        self.ask(question="这是一段示例\n```")
        self.ask(kind="成员 claude")
        self.assertFalse(task_waits.current(self.room))

    def test_only_correlated_peer_reply_can_wake_waiter(self):
        self.ask(kind="成员 claude", question="@claude 请给出复核意见")
        self.assertEqual(task_waits.current(self.room)[0]["peer"], "claude")
        invitation, = group.invitations(self.room)
        self.send(text="另一件事", targets=["claude"])
        self.assertEqual(self.calls, ["claude"])
        self.assertEqual(self.post("dispatch/approve", invitation)[0], 200)
        self.assertTrue(support.idle(self.room))
        self.assertEqual(self.calls, ["claude", "claude", "codex"])
        self.assertFalse(task_waits.current(self.room))
        self.assertEqual(group.find(self.room, 0)["relays"], 1)

    def test_peer_wait_respects_relay_limit_and_deduplicates_mentions(self):
        for limit in (1, 2):
            group.configure(self.room, {"mode": "free", "limit": limit})
            self.calls.clear()

            def answer(ai, *args):
                self.calls.append(ai)
                return True, ("@claude 复核\n【等待】成员 claude" if len(self.calls) == 1
                              else "@codex 提交" if ai == "claude" else "收到"), "s", []

            with patch.object(support.R, "ai_caller", answer):
                self.send(text="@codex 请分析")
            self.assertEqual(self.calls, ["codex", "claude", "codex"][:limit + 1])
            self.assertFalse(task_waits.current(self.room))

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
        parent, relay = self.room.meta["execution_log"]
        self.assertEqual(relay["kind"], "relay")
        self.assertEqual(relay["parent_execution_id"], parent["execution_id"])

    def test_handoff_reloads_without_execution_log_or_original_session(self):
        with patch.object(support.R, "ai_caller", return_value=(True, "@claude 第一份自述", "s", [])):
            self.send(text="最初要求", targets=["codex"])
        invitation, = group.invitations(self.room)
        first, = self.room.meta.pop("execution_log")
        self.room.save_meta()
        with support.R.rooms.lock:
            support.R.rooms.loaded.pop(self.room.id)
        self.room.close()
        self.room = support.R.rooms.get(self.room.id)
        status, view = self.post("dispatch/handoff", invitation)
        self.assertEqual(status, 200, view)
        self.assertEqual(view["request"]["excerpt"], "最初要求")
        self.assertEqual(view["claims"][0]["execution_id"], first["execution_id"])
        self.assertEqual(view["facts"], [])
        self.assertNotIn("第一份自述", str(self.room.meta))
        self.assertFalse(self.calls)
        for i in range(4):
            self.room.add_message("codex", "稍后补充 %d" % i, source=0, origin="answer")
        self.room.meta["last_seen"]["claude"] = len(self.room.messages) - 1
        self.room.meta["claude_session"] = "another-session"
        with patch.object(support.R, "ai_caller", return_value=(True, "补充", "s2", [])) as caller:
            self.assertEqual(self.post("dispatch/approve", invitation)[0], 200)
            self.assertTrue(support.idle(self.room))
        prompt = caller.call_args.args[1]
        self.assertIn("最初要求", prompt)
        self.assertIn("未核实", prompt)
        self.assertEqual(prompt.count("第一份自述"), 1)
        self.assertEqual(prompt.count("稍后补充"), 2)
        self.assertIn("稍后补充 3", prompt)
        self.assertEqual(self.room.meta["execution_log"][0]["parent_execution_id"], first["execution_id"])

    def test_visibility_checked_before_excerpts_and_again_on_read(self):
        self.send(text="原需求", targets=[])
        self.room.add_message("codex", "不能投递", source=0, origin="answer", not_for=["claude"])
        self.room.add_message("codex", "可以投递", source=0, origin="answer")
        self.room.add_message("codex", "非本任务", source=15, origin="answer")
        self.room.add_message("codex", "访客结果", source=0, origin="guest-discussion")
        args = {"source": 0, "target": "claude"}
        with patch.object(support.web.Handler, "_can_manage_collaboration", return_value=False):
            self.assertEqual(self.post("dispatch/handoff", args)[0], 403)
        status, view = self.post("dispatch/handoff", args)
        self.assertEqual(status, 200)
        self.assertEqual([m["excerpt"] for m in view["claims"]], ["可以投递"])
        self.assertFalse(self.calls)
        self.assertEqual(self.post("dispatch/handoff", dict(args, source=False))[0], 400)
        self.assertEqual(self.post("dispatch/handoff", dict(args, target=[]))[0], 400)
        self.assertEqual(self.post("dispatch/handoff", dict(args, source=2))[0], 400)
        self.room.meta.setdefault("permissions", {}).setdefault("claude", {})["read"] = False
        self.assertEqual(self.post("dispatch/handoff", args)[0], 400)
        self.room.meta["permissions"]["claude"]["read"] = True
        self.room.recall_message(0, "你")
        self.assertEqual(self.post("dispatch/handoff", args)[0], 400)

    def test_recalled_invitation_cannot_start_a_relay(self):
        with patch.object(support.R, "ai_caller", return_value=(True, "@claude 请补充", "s", [])):
            self.send(targets=["codex"])
        invitation, = group.invitations(self.room)
        self.room.recall_message(1, "codex")
        self.assertFalse(group.invitations(self.room))
        self.assertEqual(self.post("dispatch/approve", invitation)[0], 400)
        self.assertEqual(self.post("dispatch/handoff", invitation)[1]["claims"], [])
        self.assertFalse(self.calls)

    def test_recalled_parent_interrupts_only_dependent_relay(self):
        started, finish = threading.Event(), threading.Event()

        def answer(ai, *args):
            if ai == "codex":
                return True, "@claude 请继续", "s", []
            started.set()
            finish.wait(10)
            return True, "过期结果", "s2", []

        with patch.object(support.R, "ai_caller", answer):
            self.room.send_once({"text": "@codex 请分析"}, "")
            self.assertTrue(started.wait(10))
            try:
                status, result = self.room.recall_message(1, "codex")
                self.assertEqual(status, 200)
                self.assertEqual(result["stopped"], ["claude"])
            finally:
                finish.set()
            self.assertTrue(support.idle(self.room))
        self.assertNotIn("过期结果", str(self.room.messages))
        self.assertNotIn(0, self.room.recalled)
        self.assertEqual(self.room.meta["execution_log"][-1]["result"], "rejected")

    def test_detached_failure_retry_preserves_parent_and_exact_attempt(self):
        self.send(text="任务", targets=[])
        parent = self.room.add_message("codex", "请补充", source=0, origin="answer", execution_id="original")
        context = access.DispatchContext.from_speaker("你").handoff("codex", "original", parent["id"])
        row = group.begin(self.room, "claude", 0, "relay", context)
        self.room.state["active_executions"].clear()
        job = {"id": "retry-job", "ai": "claude", "source_message": 0, "execution_id": row["execution_id"],
               "dispatch": context.stored(), "result": {"ok": False, "text": "私有报错信息"}}
        self.assertTrue(detached_jobs._apply_result(self.room, job, False))
        self.assertTrue(detached_jobs._apply_result(self.room, job, False))
        _, view = self.post("dispatch/handoff", {"source": 0, "target": "claude"})
        self.assertNotIn("私有报错信息", str(view))
        fact, = view["facts"]
        self.assertEqual(fact["execution_id"], row["execution_id"])
        ok, error = self.room.retry_turn(fact["message_id"], "continue")
        self.assertTrue(ok, error)
        self.assertTrue(support.idle(self.room))
        self.assertEqual(self.calls, ["claude"])
        retry = self.room.meta["execution_log"][-1]
        self.assertEqual(retry["kind"], "retry")
        self.assertEqual(retry["parent_execution_id"], "original")
        self.assertEqual(retry["retry_of_execution_id"], row["execution_id"])
        self.assertNotEqual(retry["execution_id"], row["execution_id"])

    def test_automatic_relay_sees_git_step_and_live_undo_status(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd:
            workspace.git(["init", "-q"], wd)
            path = Path(wd) / "private-name.txt"
            path.write_bytes(b"before")
            workspace.git(["add", path.name], wd)
            workspace.git(["-c", "user.name=Fixture", "-c", "user.email=test@example.org", "commit", "-qm", "base"], wd)
            self.room = support.R.rooms.create("步骤交接", "", wd, participants=["codex", "claude"],
                                               permissions={"codex": {"work": True}})
            self.room.set_mode("work")
            prompts = {}

            def work(ai, prompt, *args):
                prompts[ai] = prompt
                if ai == "codex":
                    path.write_bytes(b"after")
                    return True, "@claude 请复核", "s", [{"op": "edit", "path": str(path)}]
                return True, "已阅读", "s2", []

            with patch.object(support.R, "ai_caller", work):
                self.send(text="更新文件", targets=["codex"], relay_targets=["claude"])
            original, relay = self.room.meta["execution_log"]
            self.assertEqual(relay["parent_execution_id"], original["execution_id"])
            self.assertIn("步骤 #1", prompts["claude"])
            self.assertEqual(prompts["claude"].count("更新文件"), 1)
            params = {"source": 0, "target": "claude"}
            status, view = self.post("dispatch/handoff", params)
            self.assertEqual(status, 200)
            fact, = view["facts"]
            self.assertEqual(fact["step_id"], original["step_id"])
            self.assertEqual(fact["execution_id"], original["execution_id"])
            self.assertFalse(fact["undone"])
            self.assertNotIn(path.name, str(view))
            self.assertEqual(path.read_bytes(), b"after")
            ok, error = self.room.undo_step(fact["step_id"])
            self.assertTrue(ok, error)
            self.assertEqual(path.read_bytes(), b"before")
            self.assertTrue(self.post("dispatch/handoff", params)[1]["facts"][0]["undone"])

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
