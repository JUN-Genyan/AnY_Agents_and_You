"""Tests for debate closer rules, first-@ trigger routing, MCP/footer proposals, and auto-start."""

import json
import threading
import time
import unittest
from unittest.mock import patch

import test_multiroom as support

from bridge import debate, group_dispatch, mcp


class DebateTriggerTests(unittest.TestCase):
    def setUp(self):
        self.room = support.R.rooms.create("论道触发测试", "", support.WD, participants=["claude", "codex"])
        self.calls = []
        self.calls_lock = threading.Lock()

    def test_closer_specific_agent_concludes_without_peer_ready(self):
        def caller(ai, prompt, sid, images, mode, room):
            with self.calls_lock:
                self.calls.append((ai, prompt))
            if "【论道最终回答】" in prompt:
                return True, "最终总结", sid or f"{ai}-s", []
            if ai == "claude":
                return True, f"claude 观点\n{debate.READY}", sid or "claude-s", []
            return True, "codex 仍有分歧，未写可总结", sid or "codex-s", []

        with patch.object(support.R, "ai_caller", caller):
            code, body = support.call(
                "POST",
                support.rp(self.room, "debate/start"),
                {"topic": "缓存选型", "min_rounds": 1, "max_rounds": 4, "closer": "claude", "moderator": "claude"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(body["debate"]["closer"], "claude")
            self.assertTrue(support.idle(self.room))

        snap = support.call("GET", support.rp(self.room, "state"))[1]["debate"]
        self.assertEqual(snap["status"], "completed")
        self.assertEqual(snap["completed_rounds"], 1)
        self.assertTrue(any("截至人 claude 已判定可总结" in m["text"] for m in self.room.messages if m["speaker"] == "系统"))

    def test_closer_peer_ready_does_not_conclude_before_closer_ready(self):
        rounds_seen = {"claude": 0, "codex": 0}

        def caller(ai, prompt, sid, images, mode, room):
            if "【论道最终回答】" in prompt:
                return True, "最终总结", sid or f"{ai}-s", []
            rounds_seen[ai] += 1
            if ai == "codex":
                return True, f"codex 想结束\n{debate.READY}", sid or "codex-s", []
            if rounds_seen["claude"] == 1:
                return True, "claude 第一轮继续讨论", sid or "claude-s", []
            return True, f"claude 第二轮决定收尾\n{debate.READY}", sid or "claude-s", []

        with patch.object(support.R, "ai_caller", caller):
            code, _ = support.call(
                "POST",
                support.rp(self.room, "debate/start"),
                {"topic": "架构评审", "min_rounds": 1, "max_rounds": 4, "closer": "claude", "moderator": "claude"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(support.idle(self.room))

        snap = support.call("GET", support.rp(self.room, "state"))[1]["debate"]
        self.assertEqual(snap["completed_rounds"], 2)

    def test_closer_user_ignores_agent_ready_until_max_rounds(self):
        def caller(ai, prompt, sid, images, mode, room):
            if "【论道最终回答】" in prompt:
                return True, "用户模式总结", sid or f"{ai}-s", []
            return True, f"{ai} 建议结束\n{debate.READY}", sid or f"{ai}-s", []

        with patch.object(support.R, "ai_caller", caller):
            code, _ = support.call(
                "POST",
                support.rp(self.room, "debate/start"),
                {"topic": "用户把关", "min_rounds": 1, "max_rounds": 2, "closer": "user", "moderator": "claude"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(support.idle(self.room))

        snap = support.call("GET", support.rp(self.room, "state"))[1]["debate"]
        self.assertEqual(snap["completed_rounds"], 2)
        self.assertEqual(snap["closer"], "user")

    def test_first_mention_debate_trigger_plan_and_exclusions(self):
        p1 = group_dispatch.plan(self.room, "@codex @claude 请针对数据库迁移方案进行论道", None)
        self.assertEqual(p1["targets"], ["codex"])
        self.assertEqual(p1["debate_trigger"], {"orchestrator": "codex", "candidates": ["codex", "claude"]})

        p2 = group_dispatch.plan(self.room, "@claude 什么是论道？怎么用？", None)
        self.assertIsNone(p2["debate_trigger"])
        self.assertEqual(p2["targets"], ["claude"])

        p3 = group_dispatch.plan(self.room, "@codex @claude 请针对方案进行论道", None, selected=["codex", "claude"])
        self.assertIsNone(p3["debate_trigger"])
        self.assertEqual(p3["targets"], ["codex", "claude"])

    def test_footer_proposal_card_and_dismiss(self):
        def caller(ai, prompt, sid, images, mode, room):
            with self.calls_lock:
                self.calls.append((ai, prompt))
            proposal = {
                "topic": "缓存穿透防护方案",
                "participants": ["claude", "codex"],
                "moderator": "claude",
                "min_rounds": 0,
                "max_rounds": 3,
                "min_effective_rounds": 1,
                "closer": "claude",
                "auto_start": False,
            }
            return (
                True,
                "我整理了论道提案，确认后即可开始。\n【论道提案】" + json.dumps(proposal, ensure_ascii=False),
                sid or f"{ai}-s",
                [],
            )

        with patch.object(support.R, "ai_caller", caller):
            code, _ = support.call(
                "POST",
                support.rp(self.room, "send"),
                {"text": "@claude @codex 请针对缓存穿透防护方案进行论道"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(support.idle(self.room))

        self.assertEqual([ai for ai, _ in self.calls], ["claude"])
        self.assertIn("【论道发起统筹】", self.calls[0][1])
        prop_msg = next((m for m in self.room.messages if m.get("debate_proposal")), None)
        self.assertIsNotNone(prop_msg)
        self.assertNotIn("【论道提案】", prop_msg["text"])
        self.assertEqual(prop_msg["debate_proposal"]["topic"], "缓存穿透防护方案")
        self.assertEqual(prop_msg["debate_proposal"]["closer"], "claude")

        st = support.call("GET", support.rp(self.room, "state"))[1]
        self.assertEqual(st["debate_proposals"][str(prop_msg["id"])]["status"], "pending")

        code, _ = support.call(
            "POST",
            support.rp(self.room, "debate/proposal/dismiss"),
            {"message_id": prop_msg["id"]},
        )
        self.assertEqual(code, 200)
        st2 = support.call("GET", support.rp(self.room, "state"))[1]
        self.assertEqual(st2["debate_proposals"][str(prop_msg["id"])]["status"], "dismissed")

    def test_mcp_propose_debate_auto_starts_after_turn_releases_lock(self):
        def caller(ai, prompt, sid, images, mode, room):
            with self.calls_lock:
                self.calls.append((ai, prompt))
            if "【论道最终回答】" in prompt:
                return True, "自动直启最终结论", sid or f"{ai}-s", []
            if "【论道第" in prompt:
                return True, f"{ai} 辩论意见\n{debate.READY}", sid or f"{ai}-s", []
            res = mcp.call_room_tool(
                room.id,
                ai,
                "propose_debate",
                {
                    "topic": "API 鉴权方案",
                    "participants": ["claude", "codex"],
                    "moderator": "claude",
                    "min_rounds": 1,
                    "max_rounds": 2,
                    "min_effective_rounds": 1,
                    "closer": "claude",
                    "auto_start": True,
                },
            )
            self.assertIn("自动启动", res)
            return True, "参数齐全，现在直接开始论道。", sid or f"{ai}-s", []

        with patch.object(support.R, "ai_caller", caller):
            code, _ = support.call(
                "POST",
                support.rp(self.room, "send"),
                {"text": "@claude 请直接针对 API 鉴权方案进行论道，最少有效 1 轮，最多 2 轮，由 claude 截至"},
            )
            self.assertEqual(code, 200)
            deadline = time.time() + 10
            while time.time() < deadline:
                snap = debate.snapshot(self.room)
                if snap and snap.get("status") == "completed" and not self.room.busy_for():
                    break
                time.sleep(0.05)

        snap = debate.snapshot(self.room)
        self.assertIsNotNone(snap)
        self.assertEqual(snap["status"], "completed")
        self.assertEqual(snap["topic"], "API 鉴权方案")
        self.assertEqual(snap["closer"], "claude")
        prop_msg = next((m for m in self.room.messages if m.get("debate_proposal")), None)
        self.assertIsNotNone(prop_msg)
        self.assertEqual(self.room.meta["debate_proposals"][str(prop_msg["id"])]["status"], "started")


if __name__ == "__main__":
    unittest.main()
