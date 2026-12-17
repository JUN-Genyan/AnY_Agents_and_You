"""Exercise the public keyboard paths without real accounts or a backend."""
import asyncio
import importlib.util
import os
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
                self.assertEqual(app.focused.id, "home-search")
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
