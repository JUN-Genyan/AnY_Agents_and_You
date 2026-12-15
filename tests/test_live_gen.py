import os, sys, tempfile, threading, time, unittest, json
from unittest.mock import patch
os.environ["ROUNDTABLE_LOG_DIR"] = tempfile.mkdtemp(prefix="rt_lg_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import room as R, agents, common
ROOM = None   # 这个测试文件当前在用的会议


def new_room(title, ann="", wd=None):
    global ROOM
    ROOM = R.rooms.create(title, ann, wd)
    return ROOM.id



class FakeSrv:
    """假的 codex 后台：run_turn 交给测试里的函数。"""
    def __init__(self, fn):
        self.fn = fn
        self.err = []

    def run_turn(self, sid, prompt, images, mode, model, effort, edits, res, **kw):
        return self.fn(sid, prompt, images, mode, model, effort, edits, res)

    def err_tail(self, n=6):
        return []


def with_fake_codex(fn, call):
    orig = agents.codex_for
    agents.codex_for = lambda room, mode: FakeSrv(fn)
    try:
        return call()
    finally:
        agents.codex_for = orig


def wait_idle():
    for _ in range(400):
        if not ROOM.busy_for():
            return
        time.sleep(0.05)


class Timeouts(unittest.TestCase):
    def test_idle_kills_silent_process(self):
        cmd = [sys.executable, "-c", "import time; time.sleep(30)"]
        t0 = time.time()
        rc, so, se, to = agents.run_stream(cmd, "", timeout=(2, 60))
        self.assertEqual(to, "idle")
        self.assertLess(time.time() - t0, 10)

    def test_output_keeps_it_alive(self):
        # 每秒说一句，总共 4 秒；没动静上限 2 秒也不该被停
        cmd = [sys.executable, "-u", "-c", "import time\nfor i in range(4):\n    print(i, flush=True); time.sleep(1)"]
        rc, so, se, to = agents.run_stream(cmd, "", timeout=(2, 60))
        self.assertIsNone(to)
        self.assertEqual(rc, 0)
        self.assertEqual(so.split(), ["0", "1", "2", "3"])

    def test_total_cap(self):
        cmd = [sys.executable, "-u", "-c", "import time\nwhile True:\n    print('.', flush=True); time.sleep(0.5)"]
        rc, so, se, to = agents.run_stream(cmd, "", timeout=(5, 3))
        self.assertEqual(to, "total")

    def test_texts(self):
        self.assertIn("20 分钟没有任何动静", common.timeout_text("claude", "idle", "work"))
        self.assertIn("超过 120 分钟", common.timeout_text("codex", "total", "work"))
        self.assertEqual(common.timeout_for("discuss"), (600, 1800))

    def test_oversized_prompt_does_not_block_timeout(self):
        cmd = [sys.executable, "-c", "import time; time.sleep(10)"]
        huge = "x" * (2 * 1024 * 1024)
        t0 = time.time()
        rc, so, se, to = agents.run_stream(cmd, huge, timeout=(1, 2))
        elapsed = time.time() - t0
        self.assertIn(to, ("idle", "total"))
        self.assertLess(elapsed, 6)

    def test_codex_server_send_broken_pipe_raises_runtime_error(self):
        srv = agents.CodexServer()
        with self.assertRaises(RuntimeError):
            srv._send({"id": 1})

        class DeadStdin:
            def write(self, data):
                raise BrokenPipeError("broken")
            def flush(self):
                pass

        class DeadProc:
            stdin = DeadStdin()

        srv.p = DeadProc()
        with self.assertRaises(RuntimeError):
            srv._send({"id": 2})


class Live(unittest.TestCase):
    def setUp(self):
        new_room("lg%d" % time.time_ns())

    def test_claude_text_block_goes_live(self):
        res = {}
        line = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "我在本机开始生图了"}], "usage": {}}})
        agents.parse_claude_line(line, [], res)
        self.assertEqual(res.get("live"), "我在本机开始生图了")
        sub = json.dumps({"type": "assistant", "parent_tool_use_id": "x", "message": {"content": [{"type": "text", "text": "子助手的话"}]}})
        res2 = {}
        agents.parse_claude_line(sub, [], res2)
        self.assertNotIn("live", res2, "子助手的话不算")

    def test_live_shown_while_running_then_cleared(self):
        gate, inside = threading.Event(), threading.Event()

        def slow(ai, prompt, sid, imgs, mode=None, room=None):
            res = {"live": "正在跑第一步"}
            ROOM.push_live(ai, res)
            inside.set()
            gate.wait(10)
            return True, "@用户 好了", sid or "sid-" + ai, []

        R.ai_caller = slow
        ROOM.handle_message("你", "@claude 干活")
        self.assertTrue(inside.wait(5))
        st = ROOM.api_state()
        self.assertEqual(st["live"]["claude"]["text"], "正在跑第一步")
        self.assertIn("secs", st["live"]["claude"])
        gate.set()
        wait_idle()
        self.assertNotIn("claude", ROOM.api_state()["live"])
        self.assertFalse(any("正在跑第一步" in m["text"] for m in ROOM.messages), "中途的话不进会议记录")

    def test_codex_reply_deltas_are_opt_in_and_follow_item_boundaries(self):
        srv = agents.CodexServer()
        ROOM.live["codex"] = {"text": "", "time": "", "since": time.time()}
        snapshots = []

        def request(method, params, **kw):
            if method != "turn/start":
                return {}
            notify = kw["on_note"]
            for item, delta in (("first", "Partial"), ("first", " reply"), ("second", "New item")):
                notify({"method": "item/agentMessage/delta",
                        "params": {"threadId": "sid", "itemId": item, "delta": delta}})
                snapshots.append(ROOM.messages_since(0, include_live=True)["live"]["codex"]["answer"])
            notify({"method": "item/completed",
                    "params": {"threadId": "sid", "item": {"type": "agentMessage", "phase": "final_answer", "text": "Saved reply"}}})
            notify({"method": "turn/completed", "params": {"turn": {"id": "turn", "status": "completed"}}})
            return {"turn": {"id": "turn"}}

        with patch.object(srv, "ensure"), patch.object(srv, "request", side_effect=request):
            ok, reply, _ = srv.run_turn("sid", "prompt", (), "discuss", "", "", [], {},
                                        on_live=lambda event: ROOM.push_live("codex", event))
        self.assertTrue(ok)
        self.assertEqual(reply, "Saved reply")
        self.assertEqual(snapshots, ["Partial", "Partial reply", "New item"])
        self.assertNotIn("live", ROOM.messages_since(0))
        self.assertNotIn("answer", ROOM.api_state()["live"]["codex"])
        ROOM.state["debate_blind_posts"] = {"codex": []}
        self.assertEqual(ROOM.messages_since(0, include_live=True)["live"], {})


class CodexImages(unittest.TestCase):
    def setUp(self):
        new_room("ci%d" % time.time_ns())
        self.img = os.path.join(tempfile.mkdtemp(), "ig_abc.png")
        with open(self.img, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")

    def test_generated_image_attached_once(self):
        def fake_turn(sid, prompt, images, mode, model, effort, edits, res):
            res["gen_images"] = [self.img]
            return True, "@用户 画好了\n【发送】%s" % self.img, sid or "sid-codex"   # 它自己也写了同一张

        ok, out, sid = with_fake_codex(fake_turn, lambda: agents.call_codex_appserver(ROOM, "p", None, (), "discuss", "", "", [], {}))
        self.assertTrue(ok)
        ROOM.handle_message("codex", out, origin="room")
        m = [x for x in ROOM.messages if x["speaker"] == "codex"][-1]
        self.assertEqual(m["text"], "@用户 画好了")
        self.assertEqual(len(m["attachments"]), 1, "同一张只发一次")

    def test_generation_failure_reported(self):
        def fake_turn(sid, prompt, images, mode, model, effort, edits, res):
            res["gen_fail"] = ["生图额度用完了"]
            return True, "@用户 没画出来", sid or "sid-codex"

        ok, out, sid = with_fake_codex(fake_turn, lambda: agents.call_codex_appserver(ROOM, "p", None, (), "discuss", "", "", [], {}))
        self.assertIn("（生图额度用完了）", out)

    def test_image_generation_not_disabled(self):
        self.assertNotIn("image_generation", agents.CODEX_DISCUSS_OFF)

    def test_rules(self):
        pre = common.preamble("work", "D:/x")
        for k in ("自带生图", "同一时间只能一个人用", "20 分钟", "别只描述"):
            self.assertIn(k, pre)


if __name__ == "__main__":
    unittest.main()
