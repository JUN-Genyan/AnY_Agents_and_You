"""Exercise the public keyboard paths without real accounts or a backend."""
import asyncio
import importlib.util
import os
os.environ.setdefault("ANY_LANG", "zh-CN")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Backend:
    port = 8765

    def call(self, path, data=None):
        if path == "/api/rooms":
            return {"rooms": [{"id": "alpha", "title": "Alpha", "project": ""},
                              {"id": "beta", "title": "Beta", "project": ""}], "projects": []}
        if path.endswith("/state"):
            return {"title": "Beta", "announcement": "试用新版", "board": [
                {"kind": "todo", "text": "检查窄屏", "id": 1}]}
        if "/messages?" in path:
            return {"messages": [], "next": 0}
        return {}


@unittest.skipUnless(importlib.util.find_spec("textual"), "requires CLI")
class TerminalKeyboardTests(unittest.TestCase):
    def test_absent_and_invalid_settings_preserve_defaults_and_original_file(self):
        from bridge.terminal_modals import BOARD_SECTIONS, read_board_sections
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, ANY_CLI_HOME=home):
            config = Path(home) / "board.json"
            self.assertEqual(read_board_sections(), set(BOARD_SECTIONS))
            self.assertFalse(config.exists())
            for contents in ("{", '["unknown"]'):
                config.write_text(contents, encoding="utf8")
                with self.assertLogs("bridge.terminal_modals", level="WARNING"):
                    self.assertEqual(read_board_sections(), set(BOARD_SECTIONS))
                self.assertEqual(config.read_text(encoding="utf8"), contents)

    def test_home_tools_and_contact_wizard(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_input import HOME_TOOLS, command_matches
        from bridge.terminal_modals import ContactForm, HomeResult

        async def run():
            backend = Backend()
            app = AnYTerminal(backend)
            app.no_color = False
            app.animation_level = "full"
            async with app.run_test(size=(100, 30)) as pilot:
                self.assertTrue(app.splash_active)
                await pilot.press("/")
                await pilot.pause()
                self.assertEqual(app.focused.value, "/")
                self.assertFalse(set(HOME_TOOLS) & set(command_matches("")))
                self.assertTrue(set(HOME_TOOLS) <= set(command_matches("", home=True)))
                with patch("bridge.cli_updater.check", return_value={"state": "current", "current": "test"}):
                    await pilot.press("u", "p", "d", "tab")
                    self.assertEqual(app.focused.value, "/update ")
                    await pilot.press("tab", "enter")
                    await pilot.pause(.2)
                    self.assertIsInstance(app.screen, HomeResult)
                    self.assertIn("最新版本", app.screen.text)
                    await pilot.press("escape")
                await pilot.press("/", "n", "e", "t", "enter")
                await pilot.pause(.2)
                self.assertIn("网络模式", app.screen.text)
                await pilot.press("escape", "/", "c", "o", "n", "t", "enter")
                self.assertIsInstance(app.screen, ContactForm)
                await pilot.press("enter", "escape", "down", "enter")
                self.assertEqual(app.focused.id, "contact-name")
                with patch.object(backend, "call", wraps=backend.call) as api:
                    await pilot.press("l", "e", "e", "enter")
                    await pilot.pause(.2)
                    adds = [c.args[1]["spec"] for c in api.call_args_list if c.args[0] == "/api/agents/add"]
                    self.assertEqual([(a["kind"], a["label"]) for a in adds], [("user", "lee")])
                    self.assertIn("/invite", app.screen.text)
                await pilot.press("escape", "enter")
                self.assertFalse(app.query_one("#terminal-footer").display)
                self.assertEqual(app._transcript_items, [])
                await pilot.press("f2")
                self.assertEqual(app.focused.id, "rooms")
                self.assertTrue(app.query_one("#terminal-footer").display)

        with patch.dict(os.environ, ANY_NO_SPLASH="", ANY_SPLASH=""):
            asyncio.run(run())

    def test_summary_has_persistent_boundaries_and_light_theme_changes_history(self):
        from bridge.terminal import AnYTerminal

        async def run():
            app = AnYTerminal(Backend(), "beta")
            app.no_color = False
            async with app.run_test(size=(88, 26)) as pilot:
                await pilot.pause(.2)
                app.render_messages({"messages": [{"id": 0, "speaker": "ai", "origin": "debate-summary",
                                                    "text": "第一段\n\n**最终裁决**"}], "next": 1})
                app.theme = "any-light"
                await pilot.pause()
                rows = app.screen._compositor.render_strips()
                text = "\n".join(row.text for row in rows)
                self.assertIn("论道总结结束", text)
                for label in ("第一段", "最终裁决"):
                    self.assertIn("┃", next(row.text for row in rows if label in row.text))
                title = next(seg for row in rows for seg in row if "Beta" in seg.text)
                self.assertLess(max(title.style.color.get_truecolor()), 125)
                app.render_messages({"messages": [], "recalled": [0], "next": 1})
                self.assertFalse(any("论道总结" in row.text for row in app.query_one("#transcript").lines))

        with patch.dict(os.environ):
            os.environ.pop("NO_COLOR", None)
            asyncio.run(run())

    def test_home_commands_non_input_focus_and_board_preferences(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_modals import BoardSettings, CreateForm, read_board_sections

        async def run():
            app = AnYTerminal(Backend())
            async with app.run_test(size=(120, 32)) as pilot:
                for _ in range(50):
                    if app.rooms:
                        break
                    await pilot.pause(.05)
                self.assertEqual(app.focused.id, "rooms")
                self.assertFalse(app.query_one("#home-search").display)
                await pilot.press("/", "p", "tab")
                self.assertEqual(app.focused.value, "/project")
                await pilot.press("enter")
                self.assertIsInstance(app.screen, CreateForm)
                await pilot.press("tab")
                self.assertEqual(app.focused.id, "new-directory")
                await pilot.press("escape", "b", "e", "enter")
                self.assertEqual(app.room, "beta")
                self.assertTrue(app.composer.prompt.has_focus)
                await pilot.press("d")
                app.query_one("#transcript").focus()
                await pilot.press("tab")
                self.assertTrue(app.show_details)
                app.query_one("#board-scroll").focus()
                await pilot.press("tab")
                self.assertFalse(app.show_details)
                self.assertTrue(app.composer.prompt.has_focus)
                await pilot.press("f5")
                self.assertIsInstance(app.screen, BoardSettings)
                await pilot.press("space", "enter")
                self.assertNotIn("goal", read_board_sections())
                self.assertTrue(app.show_details)
                await pilot.resize_terminal(80, 24)
                await pilot.pause()
                self.assertEqual(app.focused.id, "board-scroll")
                self.assertNotIn("试用新版", str(app.query_one("#details").content))
                await pilot.press("escape")
                self.assertFalse(app.show_details)
                self.assertEqual(app.composer.prompt.text, "d")
                app.composer.set_text("/看板")
                await pilot.press("enter")
                self.assertTrue(app.show_details)
                await pilot.press("tab")
                self.assertTrue(app.composer.prompt.has_focus)

        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, ANY_CLI_HOME=home, ANY_NO_SPLASH="1"):
            asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
