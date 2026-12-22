"""Local V3 classifier, abstention, preview and send against real room storage."""
import unittest
from unittest.mock import patch

import test_multiroom as support
from bridge import agents, execution, group_semantic as semantic


class SemanticRouting(unittest.TestCase):
    def setUp(self):
        prewarm = patch.object(agents, "prewarm", return_value=None)
        prewarm.start()
        self.addCleanup(prewarm.stop)
        self.room = support.R.rooms.create("V3", "", support.WD, participants=["codex", "claude"])
        self.caller = patch.object(support.R, "ai_caller", return_value=(True, "已答", "sid", []))
        self.calls = self.caller.start()
        self.addCleanup(self.caller.stop)

    def post(self, action, status=200, **data):
        code, result = support.call("POST", support.rp(self.room, "dispatch/" + action), data)
        self.assertEqual(code, status, result)
        if action == "send":
            self.assertTrue(support.idle(self.room))
        return result

    def enable(self, mode="suggest"):
        return self.post("semantic", mode=mode, owners={"ui": "claude", "backend": "codex"})

    def preview(self, text="页面布局太挤", **data):
        return self.post("preview", text=text, suggest=True, **data)

    def test_off_is_inert_and_settings_survive_reopen(self):
        self.assertEqual(self.post("semantic")["mode"], "off")
        with patch.object(semantic, "classify", side_effect=AssertionError):
            self.assertNotIn("suggestion", self.preview())
            self.post("send", text="弹窗位置", targets=["codex"])
        profile = self.enable()
        self.post("semantic", 400, mode="off", revision=0)
        with support.R.rooms.lock:
            support.R.rooms.loaded.pop(self.room.id)
        self.room.close()
        self.room = support.R.rooms.get(self.room.id)
        self.assertEqual(self.room.api_state()["semantic_routing"], profile)
        self.assertEqual(self.preview()["suggestion"]["target"], "claude")
        self.post("semantic", mode="off", revision=profile["revision"])
        self.assertNotIn("suggestion", self.preview())

    def test_bilingual_and_cross_topic_abstention(self):
        samples = {
            "ui": ["那个弹窗里的按钮歪了", "把侧栏挪到另一边", "CSS dropdown"],
            "backend": ["SQL 查询太慢了", "登录后提示鉴权失败", "how to configure the database"],
            "release": ["Windows 便携版怎么做", "安装包需要重新签名", "macOS dmg"],
            "docs": ["把这段润色一下", "请补一份新手教程", "README"],
            "test": ["需要哪些回归用例", "要不要补充单元测试", "pytest coverage"],
            "design": ["换个配色吧", "画个图标", "logo palette"],
            "": ["帮忙看看", "真的吗", "你好", "前端和数据库都要看", "测试接口", "按钮和数据库"],
        }
        for topic, phrases in samples.items():
            for text in phrases:
                with self.subTest(text=text):
                    self.assertEqual(semantic.classify(text)[0], topic)

    def test_removal_rejoin_and_failed_write_do_not_restore_an_owner(self):
        profile = self.enable()
        self.assertTrue(self.room.set_participants(["codex"])[0])
        self.assertTrue(self.room.set_participants(["codex", "claude"])[0])
        current = self.post("semantic")
        self.assertEqual(current["owners"], {"backend": "codex"})
        self.assertGreater(current["revision"], profile["revision"])
        self.assertIsNone(self.preview()["suggestion"]["target"])
        with patch.object(self.room, "save_meta", side_effect=OSError("simulated failure")):
            self.post("semantic", 500, mode="suggest", owners={"ui": "claude"})
        self.assertEqual(self.post("semantic"), current)

    def test_one_local_classification_no_new_targets_or_hidden_text(self):
        self.enable()
        text = "侧栏有点窄了 PRIVATE_TEXT"
        with patch.object(semantic, "classify", wraps=semantic.classify) as classifier:
            p = self.preview(text)
            self.assertEqual(self.preview(text), p)
            self.assertEqual(p["suggestion"]["target"], "claude")
            self.assertCountEqual(p["targets"], ["codex", "claude"])
            self.calls.assert_not_called()
            self.assertEqual(self.post("semantic")["stats"]["evaluated"], 0)
            for _ in range(2):
                self.post("send", text=text, targets=["claude"], request_id="one")
            classifier.assert_called_once_with(text)
        self.assertEqual(self.calls.call_count, 1)
        self.assertEqual(self.calls.call_args.args[0], "claude")
        plan, = self.room.meta["dispatch_plans"].values()
        self.assertEqual(plan["relay"], ["claude"])
        self.assertNotIn("PRIVATE_TEXT", repr(plan))
        self.assertNotIn("PRIVATE_TEXT", repr(self.room.state["semantic_cache"]))
        self.assertNotIn("topic", plan["semantic"])
        stats = self.post("semantic")["stats"]
        self.assertEqual([stats[k] for k in ("evaluated", "suggested", "manual", "agreed", "provider_calls")],
                         [1, 1, 1, 1, 0])
        self.assertEqual(self.room.recall_message(0, "你")[0], 200)
        self.assertNotIn("semantic_cache", self.room.state)
        self.assertEqual(self.post("semantic")["stats"]["evaluated"], 0)

    def test_shadow_compares_but_keeps_rules_and_manual_separate(self):
        self.enable("shadow")
        self.assertNotIn("suggestion", self.preview())
        self.post("send", text="弹窗按钮在哪")
        self.assertEqual(self.calls.call_count, 2)
        self.post("send", text="弹窗按钮在哪", targets=["codex"])
        self.post("send", text="这件事怎么办", targets=["claude"])
        stats = self.post("semantic")["stats"]
        self.assertEqual([stats[k] for k in ("evaluated", "suggested", "manual", "agreed")], [3, 2, 1, 0])
        self.assertEqual(self.enable("shadow")["stats"], stats)
        self.assertEqual(self.enable()["stats"]["evaluated"], 0)

    def test_explicit_choices_and_privileged_modes_bypass(self):
        self.enable()
        with patch.object(semantic, "classify", side_effect=AssertionError):
            self.post("send", text="弹窗", targets=[])
            self.assertNotIn("suggestion", self.post("preview", text="布局"))
            for params in ({"targets": []}, {"targets": ["codex"]}, {"reply_to": 0},
                           {"attachments": [{"name": "button"}]}, {"relay_targets": []}):
                self.assertIsNone(self.preview(**params).get("suggestion"))
            for text in ("@codex 按钮", "大家都看看按钮", "分别说说布局", "x"*513, "/compact", "https://ui.com"):
                self.assertIsNone(self.preview(text).get("suggestion"))
            self.room.state["debate_active"] = True
            self.assertIsNone(self.preview().get("suggestion"))
            self.room.state["debate_active"] = False
            for mode in ("named", "lead"):
                self.post("settings", mode=mode, lead="codex")
                self.assertIsNone(self.preview().get("suggestion"))
            self.post("settings", mode="free")
            self.room.set_mode("work")
            self.assertIsNone(self.preview().get("suggestion"))
        self.calls.assert_not_called()

    def test_no_substitute_when_unmapped_or_unavailable(self):
        self.enable()
        for text, reason in [("测试用例", "unassigned"), ("按钮和数据库", "mixed"), ("怎么样", "unclear")]:
            advice = self.preview(text)["suggestion"]
            self.assertIsNone(advice["target"])
            self.assertEqual(advice["reason"], reason)
        self.assertEqual(self.preview()["suggestion"]["target"], "claude")
        self.room.meta["handed_off"]["claude"] = True
        self.assertIsNone(self.preview().get("suggestion"))
        self.room.meta["handed_off"]["claude"] = False
        self.room.meta.setdefault("permissions", {}).setdefault("claude", {})["read"] = False
        self.room.save_meta()
        self.assertIsNone(self.preview().get("suggestion"))
        self.calls.assert_not_called()

    def test_settings_validation_and_remote_exclusion(self):
        for owners in ([], {}, {"test": "unknown"}, {"invent": "codex"}, {"ui": ["codex"]}):
            self.post("semantic", 400, mode="suggest", owners=owners)
        self.enable()
        original = execution.binding

        def bound(room, ai):
            return dict(original(room, ai), endpoint="member") if ai == "claude" else original(room, ai)

        with patch.object(execution, "binding", side_effect=bound):
            self.post("semantic", 400, mode="suggest", owners={"ui": "claude"})
            p = self.preview()
            self.assertEqual(p["targets"], ["codex"])
            self.assertIsNone(p.get("suggestion"))
        self.calls.assert_not_called()
