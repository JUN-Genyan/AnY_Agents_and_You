"""Exercise the terminal client against the same HTTP server used by the desktop."""
import asyncio
import importlib.util
import json
import os
os.environ.setdefault("ANY_LANG", "zh-CN")
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".test-tmp"
SCRATCH.mkdir(exist_ok=True)
DATA = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="cli-", ignore_cleanup_errors=True)
os.environ["ROUNDTABLE_LOG_DIR"] = DATA.name
sys.path.insert(0, str(ROOT))

from bridge import access, invites, registry, room, web
from bridge.cli import CliError, LocalClient, main, room_path
from bridge.cli_autostart import server_ready


def tearDownModule():
    DATA.cleanup()


class CojamCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.port = cls.server.server_address[1]

    def command(self, *args, stdin=None):
        return subprocess.run([sys.executable, "-m", "bridge.cli", "--port", str(self.port), *args],
                              cwd=ROOT, input=stdin, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=10)

    def test_semantic_config_preview_and_disable(self):
        meeting = room.rooms.create("CLI semantic", wd=DATA.name, participants=["codex", "claude"])

        def run(*args):
            result = self.command(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        task = ("task", meeting.id, "semantic")
        self.assertEqual(run(*task)["mode"], "off")
        self.assertEqual(run(*task, "suggest", "ui=claude", "backend=codex")["owners"]["ui"], "claude")
        preview = run("send", meeting.id, "--preview", "数据库连接缓慢")
        self.assertEqual(preview["suggestion"]["target"], "codex")
        self.assertCountEqual(preview["targets"], ["codex", "claude"])
        self.assertEqual(len(meeting.messages), 0)
        self.assertNotEqual(self.command(*task, "suggest", "ui=codex", "ui=claude").returncode, 0)
        self.assertEqual(run(*task, "off")["owners"], {})

    def test_task_branch_create_send_and_merge(self):
        meeting = room.rooms.create("CLI branch", wd=DATA.name, participants=[])

        def run(*args):
            result = self.command(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        branch = run("task", meeting.id, "branch", "create", "Linux")["active"]
        self.assertTrue(branch)
        run("send", meeting.id, "分支消息", "--silent", "--branch", branch)
        self.assertEqual(meeting.messages[-1]["branch_id"], branch)
        self.assertEqual(self.command("task", meeting.id, "branch", "merge", "误操作").returncode, 1)
        result = run("task", meeting.id, "branch", "merge", "已核对", "--branch", branch)
        self.assertEqual(result["active"], "")
        self.assertIn("已核对", meeting.messages[-1]["text"])

    def test_send_request_id_survives_command_retry(self):
        meeting = room.rooms.create("CLI retry", wd=DATA.name, participants=[])
        for _ in range(2):
            result = self.command("send", meeting.id, "hello", "--request-id", "retry-01")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["id"], 0)
        self.assertEqual(len(meeting.messages), 1)

    def test_standby_settings_share_server_state(self):
        def run(*options):
            proc = self.command("contact", "standby", "cursor_desktop", "--json", *options)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)
        self.assertEqual(run("--minutes", "0", "--offline", "25")["minutes"], 0)
        self.assertEqual(run("--listen", "off")["state"], "paused")
        self.assertEqual(run()["offline"], 25)
        self.assertEqual(run("--inherit")["minutes"], 480)
        self.assertTrue(run()["enabled"])

    def test_external_contact_and_room_share_commands(self):
        def run(*args):
            result = self.command(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        agent = run("contact", "add", "远程 Agent")["id"]
        person = run("contact", "add", "外部用户", "--kind", "user")["id"]
        self.assertEqual(registry.get(agent)["driver"], "external")
        self.assertEqual(registry.get(person)["kind"], "user")
        self.assertEqual(access.identify(run("contact", "key", agent)["token"]), agent)

        base = "https://any.example.test"
        shared = run("room", "new", "CLI 分享测试", "--agent", agent, "--share",
                     "--base", base, "--read-only", "--days", "2")
        room_id = shared["id"]
        self.assertIn(agent, room.rooms.get(room_id).meta["participants"])
        url = urlsplit(shared["url"])
        self.assertEqual((url.netloc, url.path), ("any.example.test", "/join"))
        token = parse_qs(url.fragment)["invite"][0]
        ticket = invites.find(token)
        self.assertEqual(ticket["room"], room_id)
        self.assertTrue(ticket["permissions"]["read"])
        self.assertFalse(ticket["permissions"]["post"])
        self.assertFalse(ticket["permissions"]["trigger"])
        self.assertEqual(ticket["expires"] - ticket["created"], 2 * 86400)

        with patch.object(self.server, "lan_url", "http://192.0.2.10:8766"):
            again = run("room", "share", room_id, "--trigger")
        self.assertTrue(again["url"].startswith("http://192.0.2.10:8766/join#invite="))
        self.assertTrue(again["invite"]["permissions"]["trigger"])
        self.assertEqual(again["invite"]["room"], room_id)
        self.assertNotEqual(again["invite"]["id"], ticket["id"])

        bad = self.command("room", "new", "Invalid share address", "--share", "--base", "bad")
        self.assertEqual(bad.returncode, 1)
        self.assertNotIn("Invalid share address", json.dumps(LocalClient(self.port).call("/api/rooms")))

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_terminal_contact_add_and_share(self):
        from textual.widgets import RichLog
        from bridge.terminal import AnYTerminal

        async def wait_for(pilot, check):
            for _ in range(40):
                if check():
                    return
                await pilot.pause(0.15)
            self.fail("terminal did not receive the expected state")

        async def run():
            meeting = room.rooms.create("CLI terminal sharing", wd=DATA.name, participants=[])
            app = AnYTerminal(LocalClient(self.port), meeting.id)
            async with app.run_test(size=(120, 36)) as pilot:
                await wait_for(pilot, lambda: app.state.get("title") == "CLI terminal sharing")
                await pilot.press("f2")
                app.start_home_search("/contact-add user 终端访友")
                await pilot.pause()
                await pilot.press("enter")
                await wait_for(pilot, lambda: "已添加联系人" in getattr(app.screen, "text", ""))
                await pilot.press("escape", "enter")
                await wait_for(pilot, lambda: any(a["label"] == "终端访友" for a in app.state.get("agents", [])))
                app.composer.set_text("/share https://any.example.test")
                await pilot.press("enter")
                await wait_for(pilot, lambda: any("https://any.example.test/join#invite=" in line.text
                                                  for line in app.query_one(RichLog).lines))
                self.assertTrue(any(i["room"] == app.room for i in invites.listing()))

        asyncio.run(run())

    def test_json_commands_use_existing_room_and_cursor(self):
        meeting = room.rooms.create("CLI 脚本", wd=DATA.name, participants=[])
        listing = self.command("rooms")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn(meeting.id, [row["id"] for row in json.loads(listing.stdout)["rooms"]])
        sent = self.command("send", meeting.id, "-", stdin="你好\n第二行")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        client = LocalClient(self.port)
        batch = client.call(room_path(meeting.id, "messages"))
        self.assertEqual(batch["messages"][-1]["text"], "你好\n第二行")
        result = self.command("messages", meeting.id, "--since", str(batch["next"]))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["messages"], [])

    def test_settings_roundtrip_status_and_unavailable_qr(self):
        def run(*args):
            result = self.command(*args, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        key = "approval_timeout_seconds"
        original = run("settings", "get", key)["value"]
        try:
            self.assertEqual(run("settings", "set", key, "120")["value"], 120)
            client = LocalClient(self.port)
            self.assertEqual(client.call("/api/settings/app")["settings"][key], 120)
            client.call("/api/settings/app", {key: 150})
            self.assertEqual(run("settings", "list")["settings"][key], 150)
            self.assertNotEqual(self.command("settings", "set", key, "999").returncode, 0)
            self.assertIn(str(self.port), run("status")["target"])
            missing = self.command("device", "qr")
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("any network status", missing.stderr)
            code = run("device", "qr", "--base", "https://any.example.test")
            self.assertIn("&quick=1", code["url"])
            self.assertEqual(code["ttl_seconds"], 2592000)
            self.assertEqual(self.command("device", "cancel", code["id"]).returncode, 0)
        finally:
            self.command("settings", "set", key, str(original))

    def test_connect_targets_and_remote_identity(self):
        from bridge.cli import target_label
        from bridge.cli_remote import RemoteClient, parse_connect_target
        base = "https://host.example"
        self.assertEqual(target_label(RemoteClient(base, "fixture", "studio")), "远程 · studio")
        self.assertEqual(parse_connect_target(base)["base"], base)
        self.assertEqual(parse_connect_target(base + "/enroll#code=abc.def&quick=1")["code"], "abc.def")
        for suffix in ("/join#invite=secret", "/enroll", "/enroll#device=x&quick=1", "/?q=1", "/enroll#code=a&code=b"):
            with self.assertRaises(CliError):
                parse_connect_target(base + suffix)

    def test_device_pair_command_uses_host_confirmation(self):
        result = self.command("device", "pair", "https://host.example")
        self.assertEqual(result.returncode, 0, result.stderr)
        code = json.loads(result.stdout)
        self.assertIn("https://host.example/enroll#code=", code["url"])
        result = self.command("device", "pair-status", code["id"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"used": False, "expired": False})

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_backend_start_failure_does_not_open_terminal(self):
        with (patch("bridge.cli_autostart.ensure_backend", side_effect=CliError("后台启动失败")),
              patch("bridge.terminal.AnYTerminal") as terminal,
              patch("sys.stderr") as stderr):
            stderr.isatty.return_value = False
            self.assertEqual(main([]), 1)
            terminal.assert_not_called()
            self.assertIn("后台启动失败", "".join(call.args[0] for call in stderr.write.call_args_list))

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_interactive_entrypoint_starts_backend_on_selected_port_and_reuses_it(self):
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        with tempfile.TemporaryDirectory(dir=SCRATCH, ignore_cleanup_errors=True) as directory:
            environment = {
                "ROUNDTABLE_LOG_DIR": directory, "ROUNDTABLE_PORT": "1",
                "ROUNDTABLE_LAN_PORT": "0", "ROUNDTABLE_TAILSCALE_PORT": "0",
            }
            with (patch.dict(os.environ, environment),
                  patch("bridge.terminal.AnYTerminal") as terminal):
                self.assertFalse(server_ready(port))
                try:
                    terminal.return_value.run.side_effect = lambda: self.assertTrue(server_ready(port))
                    self.assertEqual(main(["--port", str(port), "open", "example-room"]), 0)
                    client, room_id = terminal.call_args.args
                    self.assertEqual((client.port, room_id), (port, "example-room"))
                    original = client.call("/api/rooms")
                    with patch("bridge.cli_autostart.subprocess.Popen") as start:
                        os.environ["ROUNDTABLE_PORT"] = str(port)
                        self.assertEqual(main([]), 0)
                        start.assert_not_called()
                    self.assertEqual(client.call("/api/rooms"), original)
                finally:
                    if server_ready(port):
                        LocalClient(port).call("/api/server/exit", {})

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_terminal_brand_motion_respects_settings(self):
        from bridge.terminal import AnYTerminal, ReplyActivity, WelcomeMark

        async def run(*, no_color, animation_level):
            app = AnYTerminal(LocalClient(self.port))
            app.no_color = no_color
            app.animation_level = animation_level
            async with app.run_test(size=(70, 20)) as pilot:
                mark = app.query_one(WelcomeMark)
                activity = app.query_one(ReplyActivity)
                activity.show(["Codex 正在回复"], color="#10a37f", leading=True)
                # 70x20 is compact mode: no splash, single-line masthead.
                self.assertFalse(app.splash_active)
                self.assertTrue(app.query_one("#layout").has_class("compact"))
                self.assertEqual(str(mark.render()), "AnY")
                self.assertEqual(mark.size.height, 1)
                self.assertEqual(str(activity.render()), "● Codex 正在回复")
                await pilot.pause(.4)
                self.assertEqual(activity.beat, 0)

        asyncio.run(run(no_color=True, animation_level="full"))
        asyncio.run(run(no_color=False, animation_level="none"))

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_terminal_home_hides_archived_rooms_and_archived_only_projects(self):
        from textual.widgets import OptionList
        from bridge.terminal import AnYTerminal, SessionPicker

        async def run():
            app = AnYTerminal(LocalClient(self.port))
            groups = [{"id": "archive", "name": "旧项目"}, {"id": "mixed", "name": "混合项目"},
                      {"id": "empty", "name": "新项目"}]
            rows = [{"id": "archived", "project": "archive", "title": "旧会话", "archived": True},
                    {"id": "old", "project": "mixed", "title": "另一场旧会话", "archived": True},
                    {"id": "active", "project": "mixed", "title": "当前会话"}]
            async with app.run_test(size=(80, 22)):
                app.render_rooms({"rooms": rows, "projects": groups, "last": "archived"}, force=True)
                options = app.query_one("#rooms", OptionList)
                self.assertEqual([str(options.get_option_at_index(i).prompt) for i in range(options.option_count)],
                                 ["混合项目", "  ○ 当前会话  ·  空闲", "新项目 · 暂无会话"])
                self.assertEqual(options.highlighted_option.id, "active")
                self.assertEqual([row["id"] for row in SessionPicker(app.rooms, app.projects, app.room).rooms],
                                 ["archived", "old", "active"])

        asyncio.run(run())

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_transcript_distinguishes_speakers_without_color(self):
        from io import StringIO
        from rich.console import Console
        from bridge.terminal import transcript_entry

        output = StringIO()
        console = Console(file=output, color_system=None, width=46)
        agents = {"claude": {"label": "Claude"}, "codex": {"label": "Codex"},
                  "lee": {"label": "Lee", "kind": "user"}}
        for speaker in ("你", "claude", "codex", "lee", "系统"):
            console.print(transcript_entry({"speaker": speaker, "text": "**原文**", "time": "12:00"},
                                           agents, {}, {}))
        result = output.getvalue()
        for marker in ("◆ 你", "● Claude · AI", "● Codex · AI", "○ Lee · 成员", "─ 系统"):
            self.assertIn(marker, result)
        # Only 系统 preserves literal Markdown markers; 你, human members, and AI all render Markdown.
        self.assertEqual(result.count("**原文**"), 1)

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_terminal_board_tab_and_completion(self):
        from bridge.terminal import AnYTerminal

        async def run():
            meeting = room.rooms.create("键盘看板测试", wd=DATA.name, participants=[])
            app = AnYTerminal(LocalClient(self.port), room=meeting.id)
            with patch.dict(os.environ, {"ANY_NO_SPLASH": "1"}):
                async with app.run_test(size=(120, 36)) as pilot:
                    app.composer.prompt.focus()
                    app.composer.set_text("草稿")
                    await pilot.press("tab")
                    self.assertTrue(app.query_one("#details-pane").display)
                    self.assertTrue(app.query_one("#chat").display)
                    await pilot.press("tab")
                    self.assertFalse(app.query_one("#details-pane").display)
                    self.assertEqual(app.composer.prompt.text, "草稿")
                    app.composer.set_text("/mo")
                    await pilot.press("down", "tab")
                    self.assertEqual(app.composer.prompt.text, "/mode ")
                    self.assertFalse(app.query_one("#details-pane").display)
                    app.composer.set_text("")
                    await pilot.resize_terminal(80, 24)
                    await pilot.press("tab")
                    self.assertTrue(app.query_one("#details-pane").display)
                    self.assertFalse(app.query_one("#chat").display)
                    await pilot.press("tab")
                    self.assertTrue(app.query_one("#chat").display)

        asyncio.run(run())

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_terminal_model_picker_flow(self):
        from bridge.terminal import AnYTerminal, ModelPicker

        async def wait_for(pilot, check):
            for _ in range(40):
                if check():
                    return
                await pilot.pause(0.15)
            self.fail("terminal did not reach the expected state")

        async def run():
            meeting = room.rooms.create("CLI model picker", wd=DATA.name, participants=["claude"])
            app = AnYTerminal(LocalClient(self.port), meeting.id)
            submitted = {}

            def capture(path, data, **kw):
                submitted["path"] = path
                submitted["data"] = data

            async with app.run_test(size=(110, 32)) as pilot:
                await wait_for(pilot, lambda: app.state.get("title") == "CLI model picker")
                await wait_for(pilot, lambda: bool((app.state.get("ais", {}).get("claude") or {}).get("model", {}).get("models")))
                app.submit = capture

                # bare /model opens the picker; the room's only configurable member is
                # claude, so it jumps straight to the model step.
                app.composer.set_text("/model")
                await pilot.press("enter")
                await wait_for(pilot, lambda: isinstance(app.screen, ModelPicker))
                self.assertEqual((app.screen.step, app.screen.member), ("model", "claude"))

                # accepting the highlighted current model moves to the effort step
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.screen.step == "effort")
                # jump to the last effort and confirm; payload must hit the models action
                await pilot.press("end")
                await pilot.press("enter")
                await wait_for(pilot, lambda: bool(submitted))
                self.assertEqual(submitted["data"]["ai"], "claude")
                self.assertEqual(submitted["data"]["model"], "claude-opus-5-5")
                self.assertEqual(submitted["data"]["effort"], "max")
                self.assertIn("models", submitted["path"])

                # escape cancels without submitting anything
                submitted.clear()
                app.composer.set_text("/model")
                await pilot.press("enter")
                await wait_for(pilot, lambda: isinstance(app.screen, ModelPicker))
                await pilot.press("escape")
                await wait_for(pilot, lambda: not isinstance(app.screen, ModelPicker))
                self.assertEqual(submitted, {})

                # a fully spelled-out command still bypasses the picker entirely
                app.composer.set_text("/model claude sonnet low")
                await pilot.press("enter")
                await pilot.pause(0.5)
                self.assertNotIsInstance(app.screen, ModelPicker)
                await wait_for(pilot, lambda: bool(submitted))
                self.assertEqual(submitted["data"], {"ai": "claude", "model": "sonnet", "effort": "low"})

        asyncio.run(run())

    @patch.dict(os.environ, {"ANY_NO_SPLASH": "1"})
    def test_terminal_create_send_and_receive(self):
        from textual.widgets import Footer, Input, OptionList, RichLog, Static
        from bridge.terminal import AnYTerminal

        async def wait_for(pilot, check):
            for _ in range(40):
                if check():
                    return
                await pilot.pause(0.15)
            self.fail("terminal did not receive the expected state")

        async def run():
            client = LocalClient(self.port)
            existing = room.rooms.create("启动页会话", wd=DATA.name, participants=[])
            room.set_last(existing.id)
            app = AnYTerminal(client)
            app.no_color = False
            app.animation_level = "full"
            async with app.run_test(size=(120, 36)) as pilot:
                self.assertFalse(app.splash_active)
                await wait_for(pilot, lambda: app.connected and app.rooms)
                self.assertIsNone(app.room)
                self.assertFalse(app.query_one("#chat").display)
                self.assertFalse(app.query(Footer))
                from bridge.version import CLI_VERSION
                self.assertIn(CLI_VERSION, app.export_screenshot())
                self.assertIn("新建项目", app.export_screenshot())
                self.assertEqual(app.query_one("#rooms", OptionList).highlighted_option.id, existing.id)
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.room == existing.id)
                await pilot.press("/")
                self.assertTrue(app.composer.menu.display)
                self.assertEqual(app.composer.suggestions[0].label, "/new")
                await pilot.press("r", "e", "s")
                self.assertEqual([candidate.label for candidate in app.composer.suggestions], ["/resume"])
                await pilot.press("escape")
                self.assertFalse(app.composer.menu.display)
                self.assertEqual(app.composer.prompt.text, "/res")
                app.composer.set_text("")
                await pilot.press("ctrl+n")
                await pilot.press("escape")
                app.composer.set_text("/project")
                await pilot.press("enter")
                await pilot.pause()
                app.screen.query_one("#new-title", Input).value = "终端项目"
                app.screen.query_one("#new-directory", Input).value = DATA.name
                await pilot.press("enter")
                await wait_for(pilot, lambda: bool(app.screen.query("#new-project")))
                app.screen.query_one("#new-title", Input).value = "终端开会"
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.state.get("title") == "终端开会")
                self.assertTrue(app.state["project"])
                await pilot.press("f2")
                self.assertTrue(app.query_one("#rooms", OptionList).has_focus)
                self.assertIsNone(app.room)
                await pilot.press("enter")
                self.assertFalse(app.query_one("#navigation").display)
                await wait_for(pilot, lambda: app.state.get("title") == "终端开会")
                app.composer.set_text("/mo")
                await pilot.press("down", "tab")
                self.assertEqual(app.composer.prompt.text, "/mode ")
                app.composer.set_text("/mode")
                self.assertEqual(app.composer.suggestions[0].label, "/mode")
                app.composer.set_text("/upd")
                self.assertEqual(app.composer.suggestions[0].label, "/update")
                app.composer.set_text("")
                await pilot.press("f2")
                with patch("bridge.cli_updater.check", return_value={
                    "state": "available", "channel": "cli", "current": "2.8.40", "latest": "2.8.41",
                    "commit": "b" * 40, "sha256": "c" * 64, "size": 128, "url": "", "notes": "CLI 新特性",
                    "mode": "managed", "can_install": True, "root": DATA.name, "launcher": "",
                    "release": {"version": "2.8.41", "commit": "b" * 40}, "error": "",
                }) as cli_check, patch("bridge.cli_updater.install_update", return_value={
                    "state": "installed", "installed": "2.8.41", "commit": "b" * 40,
                }) as cli_install:
                    app.start_home_search("/update")
                    await pilot.pause()
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: "发现 AnY CLI 新版本 v2.8.41" in getattr(app.screen, "text", ""))
                    await pilot.press("escape")
                    cli_install.assert_not_called()
                    app.start_home_search("/update install")
                    await pilot.pause()
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: "AnY CLI 已更新至 v2.8.41" in getattr(app.screen, "text", ""))
                    await pilot.press("escape")
                    self.assertEqual(cli_check.call_count, 2)
                    cli_install.assert_called_once()
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: app.state.get("title") == "终端开会")
                app.composer.set_text("/mode")
                self.assertEqual(app.composer.suggestions[0].label, "/mode")
                await pilot.press("tab")
                await pilot.press("down", "tab")
                self.assertEqual(app.composer.prompt.text, "/mode work")
                self.assertEqual(room.rooms.get(app.room).mode(), "discuss")
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.state.get("mode") == "work")
                app.composer.set_text("/mode discuss")
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.state.get("mode") == "discuss")
                app.composer.set_text("/todo 核对结果")
                await pilot.press("enter")
                await wait_for(pilot, lambda: "核对结果" in str(app.query_one("#details", Static).content))
                meeting = room.rooms.get(app.room)
                meeting.board_op("你", "add", "note", "今晚确认")
                meeting.board_op("你", "add", "todo", "先前任务")
                meeting.board_op("你", "done", "", "", [3])
                await wait_for(pilot, lambda: "[x] #3 先前任务" in str(app.query_one("#details", Static).content))
                details = str(app.query_one("#details", Static).content)
                self.assertIn("待办  1\n  [ ] #1 核对结果", details)
                self.assertIn("公告  1\n  › #2 今晚确认", details)
                self.assertIn("已完成  1\n  [x] #3 先前任务", details)
                room.rooms.get(app.room).set_participants([])
                app.composer.set_text("从终端发言")
                await pilot.press("shift+enter")
                app.composer.prompt.insert("第二行")
                self.assertEqual(app.composer.prompt.text, "从终端发言\n第二行")
                await pilot.press("enter")
                await wait_for(pilot, lambda: any("从终端发言" in line.text for line in app.query_one(RichLog).lines))
                await pilot.press("up")
                self.assertEqual(app.composer.prompt.text, "从终端发言\n第二行")
                await pilot.press("down")
                self.assertEqual(app.composer.prompt.text, "")
                await asyncio.to_thread(client.call, room_path(app.room, "send"), {"text": "从网页同步"})
                await wait_for(pilot, lambda: any("从网页同步" in line.text for line in app.query_one(RichLog).lines))
                meeting = room.rooms.get(app.room)
                await wait_for(pilot, lambda: app.state.get("participants") == [])
                detected = {"detected": [{"id": "codex", "label": "Codex", "options": ["codex", "mcp"]}]}
                with (patch.object(web.discovery, "scan", return_value=detected),
                      patch.object(web.discovery, "ensure_scanned"),
                      patch.object(web.discovery, "status", return_value=detected),
                      patch.object(web.discovery, "connect", return_value=(True, {"id": "codex", "msg": "测试接入成功"})) as connect):
                    await pilot.press("f2")
                    app.start_home_search("/scan")
                    await pilot.pause()
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: "Codex  ·  cli" in getattr(app.screen, "text", ""))
                    await pilot.press("escape")
                    app.start_home_search("/connect codex cli")
                    await pilot.pause()
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: "测试接入成功" in getattr(app.screen, "text", ""))
                    await pilot.press("escape")
                    connect.assert_called_once_with("codex", "codex", False)
                    await wait_for(pilot, lambda: not app.sending)
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.state.get("title") == "终端开会")
                app.composer.set_text("/invite codex")
                await pilot.press("enter")
                await wait_for(pilot, lambda: "codex" in app.state.get("participants", []))
                app.composer.set_text("/model codex cojam-test-model")
                await pilot.press("enter")
                await wait_for(pilot, lambda: meeting.own_models("codex")[0] == "cojam-test-model")
                with patch.object(app, "submit") as submit:
                    app.state["running"] = ["codex"]
                    app.composer.set_text("/")
                    await pilot.press("escape")
                    submit.assert_not_called()
                    # First Esc arms stop confirmation; second Esc within window confirms stop.
                    await pilot.press("escape")
                    submit.assert_not_called()
                    await pilot.press("escape")
                    submit.assert_called_once_with(room_path(app.room, "stop"), {})
                with patch.object(room, "ai_caller", return_value=(True, "**收到终端消息**", "test-session", [])):
                    app.composer.set_text("@co 后续")
                    app.composer.prompt.move_cursor((0, 3))
                    await pilot.press("tab")
                    self.assertEqual(app.composer.prompt.text, "@codex 后续")
                    self.assertEqual(app.composer.prompt.cursor_location, (0, 6))
                    # Multi-@ completion keeps earlier @mentions intact.
                    app.composer.set_text("@codex 后续 @co")
                    await pilot.press("tab")
                    self.assertEqual(app.composer.prompt.text, "@codex 后续 @codex ")
                    app.composer.set_text("@co")
                    self.assertEqual(app.composer.suggestions[0].label, "@codex")
                    await pilot.press("tab")
                    self.assertEqual(app.composer.prompt.text, "@codex ")
                    app.composer.prompt.insert("你好")
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: any("收到终端消息" in line.text
                                                      for line in app.query_one(RichLog).lines))
                # CLI approval commands (/approve, /reject) and F7/F8 shortcuts resolve pending approvals.
                with patch.object(app, "submit") as submit:
                    app.state.setdefault("ais", {}).setdefault("codex", {})["approval"] = {
                        "id": "appr-1", "ai": "codex", "title": "Run pytest", "remaining": 80,
                    }
                    self.assertEqual(app.message_action("approve", "", "/approve"),
                                     ("turn/approval", {"id": "appr-1", "decision": "allow"}))
                    self.assertEqual(app.message_action("reject", "codex", "/reject codex"),
                                     ("turn/approval", {"id": "appr-1", "decision": "deny"}))
                    self.assertEqual(app.message_action("wrapup", "", "/wrapup"), ("wrapup", {}))
                    self.assertEqual(app.message_action("semantic", "suggest ui=claude", "/semantic suggest ui=claude"),
                                     ("dispatch/semantic", {"mode": "suggest", "owners": {"ui": "claude"}}))
                    action, data = app.message_action("preview", "按钮歪了", "/preview 按钮歪了")
                    self.assertEqual(action, "dispatch/preview")
                    self.assertTrue(data["suggest"])
                    app.action_approve_pending()
                    submit.assert_called_once_with(room_path(app.room, "turn/approval"),
                                                   {"id": "appr-1", "decision": "allow"})
                    submit.reset_mock()
                    app.action_reject_pending()
                    submit.assert_called_once_with(room_path(app.room, "turn/approval"),
                                                   {"id": "appr-1", "decision": "deny"})
                    app.state["ais"]["codex"]["approval"] = None
                app.composer.set_text("/handoff codex")
                await pilot.press("enter")
                await wait_for(pilot, lambda: any("codex resume test-session" in line.text
                                                  for line in app.query_one(RichLog).lines))
                app.composer.set_text("/return codex")
                await pilot.press("enter")
                await wait_for(pilot, lambda: not meeting.meta["handed_off"]["codex"])
                meeting.set_participants(["codex", "claude"])
                await wait_for(pilot, lambda: "claude" in app.state.get("participants", []))
                self.assertIn("你", str(app.query_one("#roster", Static).content))
                self.assertIn("Tab", app.export_screenshot())
                release = threading.Event()

                def debate_reply(ai, prompt, sid, images, mode, meeting):
                    if "【论道最终回答】" in prompt:
                        return True, "终端论道总结", sid or ai, []
                    if ai == "claude" or "（独立表态）" not in prompt:
                        release.wait(8)
                    return True, "论道观点", sid or ai, []

                with patch.object(room, "ai_caller", debate_reply):
                    try:
                        app.composer.set_text("/debate 终端验证议题")
                        await pilot.press("enter")
                        await wait_for(pilot, lambda: bool(app.screen.query("#debate-topic")))
                        self.assertEqual(app.screen.query_one("#debate-topic", Input).value, "终端验证议题")
                        self.assertEqual(app.screen.query_one("#debate-min-effective", Input).value, "")
                        self.assertTrue(app.screen.query_one("#debate-blind").value)
                        app.screen.query_one("#debate-max", Input).value = ""
                        await pilot.click("#debate-start")
                        await wait_for(pilot, lambda: "一并公开" in str(app.query_one("#activity", Static).content))
                        await wait_for(pilot, lambda: app.query_one("#debate-bar").display)
                        self.assertFalse(app.query_one("#debate-bar").has_class("expanded"))
                        toggle = app.query_one("#debate-bar-toggle")
                        await wait_for(pilot, lambda: toggle.region.width > 0 and toggle.region.height > 0)
                        await pilot.pause()
                        self.assertTrue(await pilot.click(toggle, offset=(toggle.region.width // 2, 0)),
                                        f"debate toggle was not hit at {toggle.region}")
                        await wait_for(pilot, lambda: app.query_one("#debate-bar").has_class("expanded"))
                        self.assertIn("终端验证议题", str(app.query_one("#debate-bar-body", Static).content))
                        await wait_for(pilot, lambda: not toggle.has_class("-active"))
                        self.assertTrue(await pilot.click(toggle, offset=(toggle.region.width // 2, 0)),
                                        f"debate toggle was not hit at {toggle.region}")
                        await wait_for(pilot, lambda: not app.query_one("#debate-bar").has_class("expanded"))
                        self.assertFalse(any("开始论道：终端验证议题" in line.text for line in app.query_one(RichLog).lines))
                        app.composer.set_text("/debate-finish")
                        await pilot.press("enter")
                        await wait_for(pilot, lambda: meeting.meta["debate"]["finish_requested"])
                    finally:
                        release.set()
                    await wait_for(pilot, lambda: meeting.meta.get("debate", {}).get("status") == "completed")
                    await wait_for(pilot, lambda: app.state.get("debate", {}).get("status") == "completed")
                    app.composer.set_text("/debate-continue 补充终端意见")
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: bool(app.screen.query("#debate-topic")))
                    self.assertEqual(app.screen.query_one("#debate-topic", Input).value, "补充终端意见")
                    app.screen.query_one("#debate-blind").value = False
                    app.screen.query_one("#debate-min-effective", Input).value = "1"
                    app.screen.query_one("#debate-max", Input).value = "1"
                    await pilot.click("#debate-start")
                    await wait_for(pilot, lambda: any(m.get("origin") == "debate-feedback" for m in meeting.messages))
                    await wait_for(pilot, lambda: meeting.meta["debate"]["status"] == "completed")
                    self.assertEqual(meeting.meta["debate"]["completed_rounds"], 2)
                    self.assertEqual(meeting.meta["debate"]["effective_rounds"], 2)
                    self.assertFalse(meeting.meta["debate"]["blind_first"])
                with meeting.lock:
                    meeting.meta["debate"].update(
                        status="failed",
                        checkpoint={"stage": "summarizing", "round": 2, "done": [], "ready": True, "substantive": True,
                                    "blind_results": {}, "blind_posts": {}, "published_agents": [], "failed_agents": ["codex"]},
                        last_error={"ai": "codex", "stage": "summarizing", "message": "模拟断线", "retries": 5},
                    )
                    meeting.save_meta()
                with patch.object(room, "ai_caller", debate_reply):
                    await wait_for(pilot, lambda: bool((app.state.get("debate") or {}).get("can_resume")))
                    app.composer.set_text("/恢复论道")
                    await pilot.press("enter")
                    await wait_for(pilot, lambda: bool(app.screen.query("#debate-resume-start")))
                    await pilot.click("#debate-resume-start")
                    await wait_for(pilot, lambda: meeting.meta["debate"]["status"] == "completed")
                app.composer.set_text("未发送的草稿")
                app.composer.prompt.focus()
                await pilot.press("tab")
                self.assertTrue(app.query_one("#details-pane").display)
                self.assertTrue(app.query_one("#chat").display)
                await pilot.press("tab")
                self.assertFalse(app.query_one("#details-pane").display)
                self.assertEqual(app.composer.prompt.text, "未发送的草稿")
                await pilot.resize_terminal(80, 24)
                self.assertFalse(app.query_one("#details-pane").display)
                await pilot.press("tab")
                self.assertTrue(app.query_one("#details-pane").display)
                self.assertFalse(app.query_one("#chat").display)
                self.assertIn("claude", str(app.query_one("#details", Static).content))
                await pilot.press("tab")
                self.assertTrue(app.query_one("#chat").display)
                await pilot.click("#show-members")
                self.assertTrue(app.query_one("#details-pane").display)
                await pilot.press("f3")
                self.assertTrue(app.query_one("#chat").display)
                second = room.rooms.create("另一个会话", wd=DATA.name, participants=[])
                await wait_for(pilot, lambda: any(row["id"] == second.id for row in app.rooms))
                app.composer.set_text("未发送的草稿")
                await pilot.press("ctrl+r")
                app.screen.query_one("#session-search", Input).value = "另一个"
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.room == second.id)
                await wait_for(pilot, lambda: room.last_room() == second.id)
                self.assertEqual(app.composer.prompt.text, "")
                await pilot.press("ctrl+r")
                app.screen.query_one("#session-search", Input).value = "终端开会"
                await pilot.press("enter")
                await wait_for(pilot, lambda: app.room == meeting.id)
                await wait_for(pilot, lambda: room.last_room() == meeting.id)
                self.assertEqual(app.composer.prompt.text, "未发送的草稿")

        with patch.object(self.server, "owner_lifecycle") as lifecycle:
            asyncio.run(run())
        actions = [call.args[1] for call in lifecycle.update.call_args_list]
        self.assertIn("open", actions)
        self.assertEqual(actions[-1], "close")

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    def test_logo_art_geometry(self):
        import re as regex
        from rich.cells import cell_len
        from bridge.terminal_brand import logo_art

        art = logo_art(34, 15)
        lines = art.plain.split("\n")
        self.assertEqual(len(lines), 15)
        for line in lines:
            self.assertLessEqual(cell_len(line), 34)
        self.assertTrue(any(0x2801 <= ord(char) <= 0x28ff for char in art.plain))
        hidden = logo_art(16, 7, reveal=0)
        self.assertFalse(any(0x2801 <= ord(char) <= 0x28ff for char in hidden.plain))

        offsets = [0]
        for line in lines:
            offsets.append(offsets[-1] + len(line) + 1)

        def style_at(row, col):
            pos = offsets[row] + col
            for span in art.spans:
                if span.start <= pos < span.end:
                    return str(span.style or "")
            return ""

        def rgb_of(style):
            match = regex.search(r"#([0-9a-fA-F]{6})", style)
            if not match:
                return None
            value = match.group(1)
            return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))

        apex_col = 34 // 2
        apex = None
        for row in range(1, 6):
            for col in range(apex_col - 2, apex_col + 3):
                rgb = rgb_of(style_at(row, col))
                if rgb and rgb[0] > 150 and rgb[0] > rgb[2] + 60:
                    apex = rgb
                    break
            if apex:
                break
        self.assertIsNotNone(apex, "expected a gold-ish pixel near the top centre (the A apex)")
        left = None
        for row in range(4, 12):
            for col in range(0, 6):
                rgb = rgb_of(style_at(row, col))
                if rgb and abs(rgb[0] - rgb[2]) < 60 and rgb[0] > 100:
                    left = rgb
                    break
            if left:
                break
        self.assertIsNotNone(left, "expected a chrome-ish pixel in the left arm of the Y")

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    @patch.dict(os.environ, {"ANY_SPLASH": "", "ANY_NO_SPLASH": ""})
    def test_terminal_splash_shows_and_dismisses_on_key(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_brand import Splash

        async def run():
            app = AnYTerminal(LocalClient(self.port))
            app.no_color = False
            app.animation_level = "full"
            async with app.run_test(size=(120, 36)) as pilot:
                self.assertTrue(app.splash_active)
                self.assertIsInstance(app.screen, Splash)
                await pilot.press("space")
                await pilot.pause(0.2)
                self.assertFalse(app.splash_active)
                self.assertNotIsInstance(app.screen, Splash)

        asyncio.run(run())

    @unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test the terminal UI")
    @patch.dict(os.environ, {"ANY_NO_SPLASH": "1"})
    def test_terminal_left_right_arrows_switch_between_home_and_chat(self):
        from textual.widgets import OptionList
        from bridge.terminal import AnYTerminal

        async def wait_for(pilot, check):
            for _ in range(40):
                if check():
                    return
                await pilot.pause(0.15)
            self.fail("terminal did not reach expected state")

        async def run():
            client = LocalClient(self.port)
            meeting = room.rooms.create("左右切换会话", wd=DATA.name, participants=[])
            room.set_last(meeting.id)
            app = AnYTerminal(client)
            async with app.run_test(size=(100, 28)) as pilot:
                await wait_for(pilot, lambda: app.connected and app.rooms)
                self.assertIsNone(app.room)
                self.assertEqual(app.query_one("#rooms", OptionList).highlighted_option.id, meeting.id)
                await pilot.press("right")
                await wait_for(pilot, lambda: app.room == meeting.id)
                self.assertTrue(app.composer.prompt.has_focus)
                await pilot.press("left")
                await wait_for(pilot, lambda: app.room is None)
                self.assertEqual(app.query_one("#rooms", OptionList).highlighted_option.id, meeting.id)
                await pilot.press("right")
                await wait_for(pilot, lambda: app.room == meeting.id)
                app.composer.set_text("hello")
                self.assertEqual(app.composer.prompt.cursor_location, (0, 5))
                await pilot.press("left")
                self.assertEqual(app.room, meeting.id)
                self.assertEqual(app.composer.prompt.cursor_location, (0, 4))

        asyncio.run(run())

    def test_cli_and_tui_room_and_project_filtering(self):
        from bridge import cli as cli_mod

        listing = {
            "projects": [
                {"id": "p1", "name": "AnY", "workdir": "/work/any"},
                {"id": "p2", "name": "Ops", "workdir": "/work/ops"},
            ],
            "rooms": [
                {"id": "r1", "title": "设备管理", "project": "p1", "mode": "work", "running": ["codex"], "participants": ["codex", "claude"], "archived": False},
                {"id": "r2", "title": "方案评审", "project": "p1", "mode": "discuss", "running": [], "participants": ["claude"], "archived": False},
                {"id": "r3", "title": "旧归档", "project": "p2", "mode": "discuss", "running": [], "participants": ["antigravity"], "archived": True},
                {"id": "r4", "title": "独立速记", "project": "", "standalone": True, "mode": "discuss", "running": [], "participants": ["codex"], "archived": False},
            ],
        }
        # CLI filter_rooms_listing
        r_run = cli_mod.filter_rooms_listing(listing, status="running")
        self.assertEqual([r["id"] for r in r_run["rooms"]], ["r1"])
        self.assertEqual([p["id"] for p in r_run["projects"]], ["p1"])

        r_arch = cli_mod.filter_rooms_listing(listing, status="archived")
        self.assertEqual([r["id"] for r in r_arch["rooms"]], ["r3"])
        self.assertEqual([p["id"] for p in r_arch["projects"]], ["p2"])

        r_solo = cli_mod.filter_rooms_listing(listing, only="standalone")
        self.assertEqual([r["id"] for r in r_solo["rooms"]], ["r4"])
        self.assertEqual(r_solo["projects"], [])

        r_combo = cli_mod.filter_rooms_listing(listing, project="AnY", agent="codex", mode="work")
        self.assertEqual([r["id"] for r in r_combo["rooms"]], ["r1"])

        # TUI filter_tui_rooms structured query (when optional cli extras are installed)
        if importlib.util.find_spec("rich") and importlib.util.find_spec("textual"):
            from bridge import terminal as term_mod
            pmap = {p["id"]: p["name"] for p in listing["projects"]}
            self.assertEqual([r["id"] for r in term_mod.filter_tui_rooms(listing["rooms"], pmap, "p:AnY @claude m:work")], ["r1"])
            self.assertEqual([r["id"] for r in term_mod.filter_tui_rooms(listing["rooms"], pmap, "s:archived")], ["r3"])
            self.assertEqual([r["id"] for r in term_mod.filter_tui_rooms(listing["rooms"], pmap, "p:独立")], ["r4"])
            self.assertEqual([r["id"] for r in term_mod.filter_tui_rooms(listing["rooms"], pmap, "s:running")], ["r1"])

    def test_cli_agents_dual_grouping_and_dedupe(self):
        from bridge import cli as cli_mod

        grouped = cli_mod._group_discovery_items([
            {"id": "claude", "label": "Claude Code / Desktop", "cli_label": "Claude Code", "desktop_label": "Claude Desktop",
             "kind": "both", "has_desktop": True, "has_cli": True,
             "level": "direct", "via": "claude", "cli_via": "claude", "cli_connected": True,
             "desktop_standby": True, "exe": "/bin/claude", "desktop_path": "/Applications/Claude.app"},
            {"id": "qoder", "label": "Qoder", "cli_label": "Qoder CLI", "desktop_label": "Qoder", "kind": "cli", "has_cli": True, "level": "direct",
             "via": "cli", "exe": "C:/qoder/qodercli.exe"},
            {"id": "qodercli", "label": "Qoder CLI", "kind": "cli", "has_cli": True, "level": "direct",
             "via": "cli", "exe": "C:/qoder/qodercli.exe"},
        ])
        self.assertEqual([r["id"] for r in grouped["desktop"]], ["claude"])
        self.assertEqual(grouped["desktop"][0]["label"], "Claude Desktop")
        self.assertEqual(grouped["desktop"][0]["status"], "MCP 待命中")
        self.assertEqual([r["id"] for r in grouped["cli"]], ["claude", "qoder"])
        self.assertEqual(grouped["cli"][0]["label"], "Claude Code")
        self.assertEqual(grouped["cli"][1]["label"], "Qoder CLI")
        self.assertEqual(grouped["cli"][0]["status"], "已验证")

    def test_cli_remote_connect_host_approval_network_and_guest_join(self):
        from contextlib import redirect_stdout
        import io
        import time
        from bridge import cli as cli_mod, cli_remote, devices

        cli_home = tempfile.mkdtemp(prefix="any_cli_remote_")
        prev_home = os.environ.get("ANY_CLI_HOME")
        os.environ["ANY_CLI_HOME"] = cli_home
        base = f"http://127.0.0.1:{self.port}"
        try:
            # 1) Network CLI commands
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli_mod.main(["--port", str(self.port), "network", "set-url", "https://any.example.com", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["preferred_public_base"], "https://any.example.com")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli_mod.main(["--port", str(self.port), "network", "mode", "direct", "--json"]), 0)

            # 2) Client-initiated login approved via `any device approve <6-digit>` + `any connect`
            def approve_soon():
                deadline = time.time() + 5
                while time.time() < deadline:
                    rows = devices._login_requests()
                    pending = [r for r in rows if r.get("status") == "pending" and r.get("label") == "RemoteCLI"]
                    if pending:
                        with redirect_stdout(io.StringIO()):
                            cli_mod.main(["--port", str(self.port), "device", "approve", pending[0]["check"]])
                        return
                    time.sleep(0.05)

            approver = threading.Thread(target=approve_soon, daemon=True)
            approver.start()
            res = cli_remote.connect_host(base, alias="home", label="RemoteCLI", poll_interval=0.05, max_wait=5)
            approver.join(5)
            self.assertTrue(res["ok"])
            self.assertEqual(res["alias"], "home")

            # 3) Remote CLI commands via --host and `any use`
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli_mod.main(["rooms", "--host", "home"])
            self.assertEqual(code, 0)
            self.assertIn("rooms", json.loads(out.getvalue()))

            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli_mod.main(["use", "home"]), 0)
            self.assertEqual(cli_remote.list_hosts()["default"], "home")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli_mod.main(["use", "local"]), 0)
            self.assertEqual(cli_remote.list_hosts()["default"], "local")

            # 4) Guest join / rooms / leave via CLI
            client = LocalClient(self.port)
            created = client.call("/api/rooms/new", {"title": "CLI游客测试", "workdir": DATA.name})
            inv = client.call("/api/invites", {"room": created["id"], "base": base, "permissions": {"read": True, "post": True, "trigger": False}})
            joined = cli_remote.join_guest(inv["url"], name="小客")
            self.assertTrue(joined["ok"])
            self.assertEqual(joined["room"], created["id"])
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli_mod.main(["guest", "rooms"])
            self.assertEqual(code, 0)
            self.assertTrue(any(r["id"] == created["id"] for r in json.loads(out.getvalue())["rooms"]))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli_mod.main(["leave"]), 0)
        finally:
            if prev_home is None:
                os.environ.pop("ANY_CLI_HOME", None)
            else:
                os.environ["ANY_CLI_HOME"] = prev_home

    def test_cli_help_and_tui_help_modal_link_official_cli_docs(self):
        expected_url = "https://jun-genyan.github.io/AnY_Agents_and_You/cli.html"
        res = self.command("--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(expected_url, res.stdout)
        terminal_src = (ROOT / "bridge" / "terminal_modals.py").read_text(encoding="utf-8")
        self.assertIn(expected_url, terminal_src)

    def test_cli_and_tui_support_desktop_harness_connect(self):
        from bridge import cli as cli_mod
        from bridge.terminal_pickers import ScanConnectModal

        detected = [
            {
                "id": "workbuddy",
                "label": "WorkBuddy",
                "desktop_label": "WorkBuddy",
                "kind": "desktop",
                "has_desktop": True,
                "level": "mcp",
                "via": "mcp",
                "options": ["mcp"],
            },
            {
                "id": "custom_bridge",
                "label": "Custom Bridge",
                "desktop_label": "Custom Bridge",
                "kind": "desktop",
                "has_desktop": True,
                "level": "bridge",
                "via": "bridge",
                "options": ["bridge"],
                "bridge": {"path": "/tmp/bridge.json", "trusted": False},
            },
        ]

        modal = ScanConnectModal(detected)
        ids_and_modes = {row["id"]: row["modes"] for row in modal.detected}
        self.assertEqual(ids_and_modes["workbuddy"], ["mcp"])
        self.assertEqual(ids_and_modes["custom_bridge"], ["bridge"])

        calls = []

        class _FakeClient:
            def call(self, path, data=None):
                calls.append((path, data))
                if path == "/api/discovery":
                    return {"detected": detected}
                if path == "/api/discovery/trust":
                    return {"ok": True}
                if path == "/api/discovery/connect":
                    return {
                        "ok": True,
                        "id": data["id"],
                        "via": data["via"],
                        "msg": "written ~/.workbuddy/mcp.json",
                        "staged": data["via"] == "mcp",
                        "standby_prompt": "/any_standby" if data["via"] == "mcp" else "",
                        "standby_instruction": "Restart WorkBuddy and run /any_standby" if data["via"] == "mcp" else "",
                    }
                raise AssertionError(path)

        args = type("Args", (), {
            "set_window": None,
            "connect": "workbuddy",
            "via": "mcp",
            "trust": False,
            "scan": False,
            "verify": None,
            "json": True,
        })()
        res = cli_mod._run_agents(_FakeClient(), args)
        self.assertEqual(res["id"], "workbuddy")
        self.assertEqual(res["via"], "mcp")
        self.assertIn(("/api/discovery/connect", {"id": "workbuddy", "via": "mcp"}), calls)

        calls.clear()
        args_untrusted = type("Args", (), {
            "set_window": None,
            "connect": "custom_bridge",
            "via": "bridge",
            "trust": False,
            "scan": False,
            "verify": None,
            "json": True,
        })()
        with self.assertRaises(cli_mod.CliError):
            cli_mod._run_agents(_FakeClient(), args_untrusted)

        args_trusted = type("Args", (), {
            "set_window": None,
            "connect": "custom_bridge",
            "via": "bridge",
            "trust": True,
            "scan": False,
            "verify": None,
            "json": True,
        })()
        res_b = cli_mod._run_agents(_FakeClient(), args_trusted)
        self.assertEqual(res_b["via"], "bridge")
        self.assertIn(("/api/discovery/trust", {"path": "/tmp/bridge.json"}), calls)
        self.assertIn(("/api/discovery/connect", {"id": "custom_bridge", "via": "bridge"}), calls)


if __name__ == "__main__":
    unittest.main()
