"""V2 regression tests with simulated providers, an actual room database and HTTP routes."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_multiroom as support
from bridge import agents, execution, group_dispatch as group, members, task_waits
from bridge.guard import guard, owner


class GroupV2(unittest.TestCase):
    def setUp(self):
        prewarm = patch.object(agents, "prewarm", return_value=None)
        prewarm.start()
        self.addCleanup(prewarm.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.room = support.R.rooms.create("群聊 V2", "", directory.name, participants=["codex", "claude"])
        self.calls = []
        caller = patch.object(support.R, "ai_caller", self.answer)
        caller.start()
        self.addCleanup(caller.stop)

    def answer(self, ai, prompt, sid, images, mode, room):
        self.calls.append((ai, prompt, sid))
        return True, "已回复\n【等待】继续", sid or ai + "-" + room.meta.get("branch_id", "main"), []

    def post(self, action, **fields):
        return support.call("POST", support.rp(self.room, "dispatch/" + action), fields)

    def send(self, **fields):
        status, body = self.post("send", **{"text": "测试", "branch_id": self.room.meta.get("branch_id", ""), **fields})
        self.assertEqual(status, 200, body)
        self.assertTrue(support.idle(self.room))
        return body

    def branch(self, op, **fields):
        status, state = self.post("branch", op=op, active=self.room.meta.get("branch_id", ""),
                                  revision=self.room.meta.get("branch_rev", 0), **fields)
        self.assertEqual(status, 200, state)
        return state["active"]

    def reopen(self):
        with support.R.rooms.lock:
            support.R.rooms.loaded.pop(self.room.id)
        self.room.close()
        self.room = support.R.rooms.get(self.room.id)

    def policy(self):
        self.assertEqual(self.post("settings", mode="lead", lead="codex", backups=["claude"])[0], 200)

    def test_offline_scope_grace_recovery_and_preflight(self):
        self.policy()
        with patch.object(agents, "agent_executable", side_effect=lambda ai: ai == "claude"):
            self.assertEqual(self.post("preview")[1]["targets"], ["codex"])
            key, ts = self.room.state["offline_lead"]
            self.room.state["offline_lead"] = (key, ts - 6)
            plan = self.post("preview")[1]
            self.assertEqual((plan["targets"], plan["backup"], plan["relay"]), (["claude"], "claude", ["claude"]))
            self.assertEqual(self.post("preview", text="@codex")[1]["targets"], ["codex"])
            self.assertEqual(self.post("preview", targets=[])[1]["targets"], [])
            self.send(targets=["claude"], auto_preview=True, request_id="once")
            self.send(targets=["claude"], auto_preview=True, request_id="once")
            self.assertEqual([a for a, _, _ in self.calls], ["claude"])
            self.assertTrue(any("预授权" in m["text"] for m in self.room.messages))
            self.assertEqual(self.post("preview", reply_to=2)[1]["targets"], ["claude"])
            self.room.set_mode("work")
            self.assertIsNone(self.post("preview")[1]["backup"])
            self.room.set_mode("discuss")
        with patch.object(agents, "agent_executable", return_value=True):
            self.assertEqual(self.post("send", text="x", targets=["claude"], auto_preview=True)[0], 409)

    def test_takeover_one_use_and_no_retry(self):
        self.policy()
        with patch.object(agents, "agent_executable", return_value=True):
            with patch.object(support.R, "ai_caller", return_value=(False, "未完成", None, [])):
                self.send(text="检查需求")
            item, = group.takeovers(self.room)
            self.assertEqual(self.post("takeover", **item)[0], 200)
            self.assertTrue(support.idle(self.room))
            self.assertEqual(self.post("takeover", **item)[0], 400)
            self.assertFalse(self.room.retry_turn(item["failure_id"], "continue")[0])
            self.assertEqual(self.calls[0][0], "claude")
            self.assertIn("检查需求", self.calls[0][1])
            self.assertEqual(self.room.meta["execution_log"][-1]["retry_of_execution_id"],
                             self.room.meta["execution_log"][0]["execution_id"])

    def test_no_reassignment_for_pinned_unknown_or_revoked(self):
        self.policy()
        with patch.object(agents, "agent_executable", return_value=True), patch.object(
                support.R, "ai_caller", return_value=(False, "error", None, [])):
            for fields in ({"text": "@codex 请看"}, {"targets": ["codex"]}):
                self.send(**fields)
                self.assertEqual(group.takeovers(self.room), [])
            self.send()
            self.room.meta["execution_log"][-1]["execution"] = "unknown"
            self.assertEqual(group.takeovers(self.room), [])
            self.send()
            item, = group.takeovers(self.room)
            self.room.recall_message(item["source"], "你")
            self.assertEqual(self.post("takeover", **item)[0], 400)

    def test_unclaimed_only_by_broker_receipt(self):
        self.room.meta["execution"] = {"codex": {"endpoint": "desktop", "phase": "ready", "version": 1}}
        self.room.save_meta()
        self.policy()
        with patch.object(agents, "agent_executable", return_value=True), patch.object(
                members.broker, "status", return_value={"automatic": True}):
            self.assertTrue(execution.remote(self.room, "codex"))
            with patch.object(support.R, "ai_caller", return_value=(False, "未领取", None, [])):
                self.send()
                self.assertFalse(group.takeovers(self.room))
            with patch.object(support.R, "ai_caller", return_value=(False, members.Unclaimed("未领取"), None, [])):
                self.send()
                self.assertEqual(len(group.takeovers(self.room)), 1)
            self.assertEqual(self.post("settings", mode="lead", lead="claude", backups=["codex"])[0], 400)

    def test_broker_disconnect_before_and_after_claim(self):
        self.room.meta["execution"] = {"codex": {"endpoint": "desktop", "phase": "ready", "version": 1, "worker": "w"}}
        online = {"automatic": True, "worker": "w", "workdir": str(self.root)}
        for claimed in (False, True):
            broker = members.Broker()

            def valid(task, claimed=claimed):
                if claimed:
                    task.update(state="claimed", worker="w")
                return True

            with patch.object(broker, "_valid", side_effect=valid), patch.object(
                    broker, "status", side_effect=[online, {"automatic": False}]):
                ok, reason, _, _ = broker.call("codex", "test", None, "discuss", self.room)
            self.assertFalse(ok)
            self.assertEqual(isinstance(reason, members.Unclaimed), not claimed)
            self.assertEqual(next(iter(broker.tasks.values()))["state"], "cancelled")

    def test_parked_member_and_branch_isolation_when_rejoining(self):
        self.send(text="only main", targets=["codex"])
        self.assertTrue(self.room.set_participants(["claude"])[0])
        self.branch("create", name="新分支")
        self.assertTrue(self.room.set_participants(["codex", "claude"])[0])
        self.send(text="only in branch", targets=["codex"])
        self.assertIsNone(self.calls[-1][2])
        self.assertNotIn("only main", self.calls[-1][1])

    def test_stale_branch_and_missing_permissions_fail_closed(self):
        first = self.branch("create", name="A")
        self.branch("switch", target="")
        self.branch("switch", target=first)
        self.assertEqual(self.post("send", text="old", branch_id=first, branch_rev=1)[0], 409)
        with patch.object(support.web.Handler, "_can_manage_collaboration", return_value=False):
            self.assertEqual(self.post("branch", op="list")[0], 403)
        with patch.object(support.web.Handler, "_is_host_owner", return_value=False):
            self.assertEqual(self.post("check", op="list")[0], 403)

    def test_branch_resume_restart_merge_and_cursor_isolation(self):
        self.send(text="主线独有内容", targets=["codex"])
        key = self.branch("create", name="Linux")
        self.assertFalse(task_waits.current(self.room))
        self.assertEqual(self.post("send", text="旧客户端")[0], 409)
        self.assertEqual(self.post("send", text="禁止跨分支引用", reply_to=0, branch_id=key)[0], 409)
        self.send(text="分支独有内容", targets=["codex"])
        self.assertIsNone(self.calls[-1][2])
        self.assertNotIn("主线独有内容", self.calls[-1][1])
        self.assertIn("分支独有内容", self.calls[-1][1])
        self.assertIn("codex-main", support.R.meeting_sessions(self.room.meta)["codex"])
        self.reopen()
        self.branch("switch", target="")
        self.send(text="继续")
        self.assertEqual(self.calls[-1][2], "codex-main")
        self.assertNotIn("分支独有内容", self.calls[-1][1])
        self.branch("switch", target=key)
        self.send(text="继续")
        self.assertEqual(self.calls[-1][2], "codex-" + key)
        self.branch("merge", conclusion="仅公开结论")
        self.assertEqual(self.post("branch", op="list")[1]["items"], [])
        self.assertIn("codex-" + key, self.room.meta["old_sessions"]["codex"])
        self.send(text="复盘", targets=["codex"])
        self.assertIn("仅公开结论", self.calls[-1][1])
        self.assertNotIn("分支独有内容", self.calls[-1][1])
        self.assertEqual(self.post("branch", op="switch", target=key, revision=4, active="")[0], 409)

    def test_guard_same_member_and_busy_switch(self):
        path = str(self.root / "demo.py")
        self.assertTrue(guard.claim(owner(self.room, "codex"), [path])[0][1])
        self.addCleanup(guard.release_room, self.room.id)
        key = self.branch("create", name="另一个任务")
        who = owner(self.room, "codex")
        self.assertFalse(guard.touch(who, path)[0])
        self.assertEqual(guard.release(who, [path]), 0)
        self.room.state["running"].append("codex")
        self.assertEqual(self.post("branch", op="switch", active=key, revision=1, target="")[0], 409)
        self.room.state["running"].clear()
        self.assertEqual(self.post("branch", op="switch", active=key, revision=0, target="")[0], 409)
        self.branch("switch", target="")
        self.assertTrue(guard.touch(owner(self.room, "codex"), path)[0])

    def test_inactive_summary_recall_and_permission_rotation(self):
        self.send(text="应撤回", targets=["codex"])
        self.room.meta["compact_checkpoints"] = {"codex": {"summary": "秘密", "upto": 1}}
        self.branch("create", name="任务")
        self.room.recall_message(0, "你")
        self.assertNotIn("compact_checkpoints", self.room.meta["branch_slots"][""])
        self.room.meta["dispatch_devices"] = ["changed"]
        self.room.save_meta()
        self.branch("switch", target="")
        self.assertIsNone(self.room.meta.get("codex_session"))
        self.send(text="新问题", targets=["codex"])
        self.assertNotIn("秘密", self.calls[-1][1])
        self.assertNotIn("应撤回", self.calls[-1][1])

    def test_recheck_files_deps_environment_and_scope(self):
        for name in ("a.py", "b.py", "shared.py"):
            (self.root / name).write_text("original")
        for key in ("a", "b"):
            status, info = self.post("check", op="record", name=key, confirmed=True,
                                     files=[key + ".py", "shared.py"], environment="test-v1")
            self.assertEqual(status, 200, info)
            self.assertEqual(info["status"], "previous")

        def compare(name="a", env="test-v1"):
            return self.post("check", op="compare", name=name, environment=env)[1]["status"]

        self.assertEqual(compare(), "reusable")
        self.assertEqual(compare(env="test-v2"), "recheck")
        self.assertEqual(compare(env=""), "unknown")
        (self.root / "a.py").write_text("new")
        self.room.meta["steps"]["1"] = {"files": [{"path": "project/a.py"}]}
        self.room.meta["step_seq"] = 1
        self.assertEqual([r["status"] for r in self.post("check", op="list")[1]["items"]], ["recheck", "previous"])
        self.assertEqual(compare(), "recheck")
        self.assertEqual(compare("b"), "reusable")
        (self.root / "uv.lock").write_text("new")
        self.assertEqual(compare("b"), "recheck")
        (self.root / "uv.lock").unlink()
        (self.root / "shared.py").write_text("updated")
        self.assertEqual(compare("b"), "recheck")
        (self.root / "shared.py").unlink()
        self.assertEqual(compare(), "unknown")
        for name in ("../outside", ".git/config", "C:/test", "/tmp/file"):
            self.assertEqual(self.post("check", op="record", name="invalid", files=[name],
                                       confirmed=True, environment="test")[0], 400)
        self.assertNotIn("test-v1", str(self.room.meta["task_checks"]))
        self.branch("create", name="新任务")
        self.assertEqual(self.post("check", op="list")[1]["items"], [])
