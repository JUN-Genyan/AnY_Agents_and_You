"""Tests for continuation sessions (Plan A): lineage, handoff summary, context alert, and 1:1 session isolation."""

import unittest
from unittest.mock import patch

import test_multiroom as support

from bridge import room_continuation


class RoomContinuationTests(unittest.TestCase):
    def setUp(self):
        self.room = support.R.rooms.create("支付重构讨论", "完成支付状态机改造", support.WD, participants=["claude", "codex"])
        self.room.board_op("你", "add", "todo", "补齐幂等测试")
        self.room.board_op("你", "add", "todo", "已做完的旧项")
        self.room.board_op("你", "done", ids=[2])
        self.room.board_op("你", "add", "note", "禁止改老表结构")
        with self.room.lock:
            self.room.meta["claude_session"] = "parent-claude-sid-001"
            self.room.meta["codex_session"] = "parent-codex-sid-002"
            self.room.meta["ctx"]["claude"] = {"used": 170000, "window": 200000, "ratio": 0.85, "time": "12:00:00"}
            self.room.save_meta()
        self.room.add_message("你", "先梳理回调重试边界")
        self.room.add_message("claude", "建议用状态机 + 幂等键防重入", origin="answer")

    def test_preview_and_context_alert(self):
        code, state = support.call("GET", support.rp(self.room, "state"))
        self.assertEqual(code, 200)
        self.assertTrue(state["context_alert"]["recommended"])
        self.assertEqual(state["context_alert"]["agents"][0]["id"], "claude")

        code, preview = support.call("POST", support.rp(self.room, "continue/preview"), {})
        self.assertEqual(code, 200)
        self.assertEqual(preview["suggested_title"], "支付重构讨论 · 续接")
        self.assertIn("完成支付状态机改造", preview["summary"])
        self.assertIn("补齐幂等测试", preview["summary"])
        self.assertNotIn("已做完的旧项", preview["summary"])
        self.assertIn("禁止改老表结构", preview["summary"])
        self.assertIn("状态机 + 幂等键", preview["summary"])
        self.assertEqual(preview["open_todos"], 1)

    def test_create_continuation_isolates_native_sessions_and_links_lineage(self):
        code, res = support.call(
            "POST",
            support.rp(self.room, "continue"),
            {
                "title": "支付重构 · 阶段二",
                "summary": "自定义交接摘要：聚焦幂等测试落盘。",
                "copy_todos": True,
                "archive_parent": True,
            },
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        child = support.R.rooms.get(res["id"])
        self.assertIsNotNone(child)
        self.assertEqual(child.title(), "支付重构 · 阶段二")
        self.assertEqual(child.workdir(), self.room.workdir())
        self.assertEqual(child.meta["lineage"]["parent_id"], self.room.id)
        self.assertEqual(child.meta["lineage"]["parent_title"], "支付重构讨论")

        # Brand-new 1:1 native sessions: parent session IDs MUST NOT be copied.
        self.assertFalse(child.meta.get("claude_session"))
        self.assertFalse(child.meta.get("codex_session"))
        self.assertEqual(support.R.meeting_sessions(child.meta).get("claude", []), [])

        # Open todos & notes carried over, done todo omitted.
        board_texts = [item["text"] for item in child.meta["board"]]
        self.assertIn("补齐幂等测试", board_texts)
        self.assertIn("禁止改老表结构", board_texts)
        self.assertNotIn("已做完的旧项", board_texts)

        # Handoff message is visible (not quiet) so fresh native sessions receive it on Turn 1.
        handoff_msgs = [m for m in child.messages if m.get("origin") == "handoff"]
        self.assertEqual(len(handoff_msgs), 1)
        self.assertFalse(handoff_msgs[0].get("quiet"))
        self.assertIn("自定义交接摘要：聚焦幂等测试落盘。", handoff_msgs[0]["text"])

        # Parent records child reference and was archived.
        self.assertEqual(self.room.meta["children"][-1]["id"], child.id)
        self.assertEqual(self.room.meta["status"], "archived")

        # Trashing child room must NOT touch parent's native sessions.
        deleted_sids = []
        with patch.object(support.R.agents, "delete_claude_session", side_effect=lambda sid: deleted_sids.append(("claude", sid)) or 1), \
             patch.object(support.R.agents, "delete_codex_thread", side_effect=lambda sid: deleted_sids.append(("codex", sid)) or (True, "")):
            cleanup = []
            ok, err = support.R.trash_meeting(child.id, cleanup=cleanup)
            self.assertTrue(ok, err)
        self.assertEqual(deleted_sids, [])
        self.assertEqual(self.room.meta["claude_session"], "parent-claude-sid-001")

    def test_suggested_title_increments_on_chained_continuations(self):
        self.assertEqual(room_continuation._suggested_title("方案讨论"), "方案讨论 · 续接")
        self.assertEqual(room_continuation._suggested_title("方案讨论 · 续接"), "方案讨论 · 续接 2")
        self.assertEqual(room_continuation._suggested_title("方案讨论 · 续接 2"), "方案讨论 · 续接 3")


if __name__ == "__main__":
    unittest.main()
