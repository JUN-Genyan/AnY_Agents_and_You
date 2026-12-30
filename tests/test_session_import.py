"""Tests for Harness native session import (Tier 1/2/3), joint deletion rules, and peer overflow protection."""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import test_multiroom as support

from bridge import agents, debate, mcp, registry, session_import


class SessionImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.codex_home = os.path.join(self.tmp.name, "codex_home")
        self.claude_home = os.path.join(self.tmp.name, "claude_home")
        os.makedirs(os.path.join(self.codex_home, "sessions", "2026", "12", "30"), exist_ok=True)
        os.makedirs(os.path.join(self.claude_home, "projects", "demo"), exist_ok=True)

        self.codex_sid = "019b1234-5678-7000-8000-abcdef123456"
        self.codex_path = os.path.join(
            self.codex_home, "sessions", "2026", "12", "30", f"rollout-2026-12-30-{self.codex_sid}.jsonl"
        )
        with open(self.codex_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "session_meta", "payload": {"id": self.codex_sid, "cwd": support.WD}}) + "\n")
            fh.write(json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "重构订单结算模块"}]}}) + "\n")
            fh.write(json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "建议先拆分计价与支付状态机。"}]}}) + "\n")

        self.claude_sid = "11111111-2222-3333-4444-555555555555"
        self.claude_path = os.path.join(self.claude_home, "projects", "demo", f"{self.claude_sid}.jsonl")
        with open(self.claude_path, "w", encoding="utf-8") as fh:
            for i in range(18):
                fh.write(json.dumps({"type": "user", "sessionId": self.claude_sid, "cwd": support.WD, "message": {"role": "user", "content": f"问题 {i}: 讨论细节 {i}"}}) + "\n")
                fh.write(json.dumps({"type": "assistant", "sessionId": self.claude_sid, "cwd": support.WD, "message": {"role": "assistant", "content": [{"type": "text", "text": f"回答 {i}: 结论 {i}"}]}}) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_direct_import_migrates_and_jointly_deletes_original_session(self):
        with patch.object(agents, "CODEX_HOME", self.codex_home), \
             patch.object(session_import, "_codex_loaded_threads", return_value=set()):
            code, listed = support.call("POST", "/api/sessions/import/list", {"agent": "codex"})
            self.assertEqual(code, 200)
            self.assertEqual(len(listed["sessions"]), 1)
            self.assertEqual(listed["sessions"][0]["session_id"], self.codex_sid)

            code, res = support.call("POST", "/api/sessions/import", {
                "agent": "codex",
                "session_id": self.codex_sid,
                "mode": "direct",
                "participants": ["codex", "claude"],
            })
            self.assertEqual(code, 200, res)
            room = support.R.rooms.get(res["id"])
            self.assertIsNotNone(room)
            self.assertEqual(room.meta["codex_session"], self.codex_sid)
            self.assertEqual(room.meta["imported_from"]["mode"], "direct")
            self.assertTrue(room.meta["imported_from"]["joint_delete"])
            self.assertEqual(room.meta["last_seen"]["codex"], len(room.messages) - 2)  # last msg is system note

            # Second direct import of same native session must be rejected (1:1 uniqueness).
            code2, err2 = support.call("POST", "/api/sessions/import", {
                "agent": "codex",
                "session_id": self.codex_sid,
                "mode": "direct",
            })
            self.assertEqual(code2, 409)
            self.assertIn("已绑定", err2["error"])

            # Trashing the directly imported room MUST jointly delete the original Codex thread.
            deleted = []
            with patch.object(agents, "delete_codex_thread", side_effect=lambda sid: deleted.append(sid) or (True, "")):
                cleanup = []
                ok, err = support.R.trash_meeting(room.id, cleanup=cleanup)
                self.assertTrue(ok, err)
            self.assertEqual(deleted, [self.codex_sid])

    def test_fork_import_preserves_original_and_jointly_deletes_fork_only(self):
        forked_sid = "019b9999-8888-7777-6666-fedcba654321"
        with patch.object(agents, "CODEX_HOME", self.codex_home), \
             patch.object(session_import, "_codex_loaded_threads", return_value=set()), \
             patch.object(session_import, "fork_session", return_value=forked_sid) as mock_fork:
            code, res = support.call("POST", "/api/sessions/import", {
                "agent": "codex",
                "session_id": self.codex_sid,
                "mode": "fork",
                "participants": ["codex", "claude"],
            })
            self.assertEqual(code, 200, res)
            mock_fork.assert_called_once()
            room = support.R.rooms.get(res["id"])
            self.assertEqual(room.meta["codex_session"], forked_sid)
            self.assertEqual(room.meta["imported_from"]["origin_session_id"], self.codex_sid)
            self.assertEqual(room.meta["imported_from"]["bound_session_id"], forked_sid)
            # meeting_sessions must ONLY list the forked copy, never the original!
            self.assertEqual(support.R.meeting_sessions(room.meta)["codex"], [forked_sid])

            # Trashing the fork-imported room deletes ONLY the forked copy, leaving original untouched.
            deleted = []
            with patch.object(agents, "delete_codex_thread", side_effect=lambda sid: deleted.append(sid) or (True, "")):
                cleanup = []
                ok, err = support.R.trash_meeting(room.id, cleanup=cleanup)
                self.assertTrue(ok, err)
            self.assertEqual(deleted, [forked_sid])
            self.assertNotIn(self.codex_sid, deleted)

    def test_long_history_import_creates_checkpoint_preventing_peer_overflow(self):
        with patch.object(agents, "CLAUDE_HOME", self.claude_home):
            code, res = support.call("POST", "/api/sessions/import", {
                "agent": "claude",
                "session_id": self.claude_sid,
                "mode": "direct",
                "participants": ["claude", "codex"],
            })
            self.assertEqual(code, 200, res)
            room = support.R.rooms.get(res["id"])
            self.assertIsNotNone(room.meta.get("import_checkpoint"))
            # Peer agent (codex) has no native session yet: prompt should receive summary + recent tail, NOT raw msg 0.
            prompt, _, _, _ = room.build_prompt("codex", "discuss")
            self.assertIn("此前会议摘要", prompt)
            self.assertIn("回答 17: 结论 17", prompt)
            # Early raw message "回答 2: 结论 2" should not appear verbatim in the recent tail section.
            tail_section = prompt.split("会议记录：", 1)[-1]
            self.assertNotIn("回答 2: 结论 2", tail_section)

    def test_tier2_antigravity_capabilities_and_joint_delete(self):
        fake_spec = {
            "id": "antigravity",
            "label": "Antigravity",
            "driver": "cli",
            "bin": ["agy"],
            "args": {"resume": ["--conversation", "{session}"]},
            "session_ops": {"list": ["conversations", "list"], "delete": ["conversations", "clean", "--yes", "{session}"]},
        }
        with patch.object(registry, "get", side_effect=lambda pid: fake_spec if pid == "antigravity" else registry.get.__wrapped__(pid) if hasattr(registry.get, "__wrapped__") else None):
            caps = session_import.capabilities_for("antigravity")
            self.assertEqual(caps["tier"], 2)
            self.assertTrue(caps["list_sessions"])
            self.assertTrue(caps["delete_session"])
            self.assertTrue(caps["supports_direct"])
            self.assertFalse(caps["supports_fork"])

            called = []
            with patch.object(agents, "delete_agy_session", side_effect=lambda sid, spec=None: called.append(sid) or (True, "")):
                results = support.R.delete_sessions("测试房", {"antigravity": ["aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"]})
            self.assertEqual(called, ["aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"])
            self.assertEqual(results[0]["status"], "deleted")

    def test_tier3_mcp_push_and_paste_import_can_start_debate(self):
        out = mcp.call_ext_tool(
            "import_to_any",
            {
                "title": "Windsurf 迁移方案",
                "workdir": support.WD,
                "summary": "前期已在 Windsurf 梳理出两个候选架构。",
                "messages": [
                    {"role": "user", "text": "帮我对比方案 A 与方案 B"},
                    {"role": "assistant", "text": "方案 A 低延迟，方案 B 易扩展。"},
                ],
                "participants": ["claude", "codex"],
            },
            pid="claude",
        )
        parsed = json.loads(out)
        self.assertTrue(parsed["ok"])
        room = support.R.rooms.get(parsed["room_id"])
        self.assertIsNotNone(room)
        self.assertEqual(room.meta["imported_from"]["mode"], "mcp_push")
        self.assertFalse(room.meta["imported_from"]["joint_delete"])

        # Can immediately start a multi-AI debate in the imported room!
        def caller(ai, prompt, sid, images, mode, r):
            if "【论道最终回答】" in prompt:
                return True, "导入后论道总结", sid or f"{ai}-s", []
            return True, f"{ai} 论道观点\n{debate.READY}", sid or f"{ai}-s", []

        with patch.object(support.R, "ai_caller", caller):
            code, _ = support.call("POST", support.rp(room, "debate/start"), {
                "topic": "方案 A vs 方案 B",
                "min_rounds": 1,
                "max_rounds": 2,
                "moderator": "claude",
            })
            self.assertEqual(code, 200)
            self.assertTrue(support.idle(room))
        self.assertEqual(debate.snapshot(room)["status"], "completed")


if __name__ == "__main__":
    unittest.main()
