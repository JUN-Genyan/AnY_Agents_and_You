"""Verify bridge/i18n.py, UTF-8 stdio adaptation, CJK cell padding, and CLI/TUI language switching."""
from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge import i18n
from bridge.terminal_appearance import (
    BG_MODES,
    BORDER_STYLES,
    BUTTON_STYLES,
    COLOR_MODES,
    DENSITIES,
    ICON_PACKS,
    INPUT_STYLES,
    MESSAGE_STYLES,
    MOTION_MODES,
    SELECT_STYLES,
    format_option_label,
)
from bridge.terminal_input import COMMANDS, HOME_TOOLS, resolve_command_name


class I18nTests(unittest.TestCase):
    def tearDown(self) -> None:
        i18n.set_lang(None)

    def test_tr_switches_between_en_and_zh(self) -> None:
        i18n.set_lang("en")
        self.assertTrue(i18n.is_en())
        self.assertEqual(i18n.tr("设置", "Settings"), "Settings")
        self.assertIn("settings", COMMANDS["settings"].description.lower())

        i18n.set_lang("zh-CN")
        self.assertFalse(i18n.is_en())
        self.assertEqual(i18n.tr("设置", "Settings"), "设置")
        self.assertIn("设置", COMMANDS["settings"].description)

    def test_display_width_and_pad_cells_handle_cjk(self) -> None:
        self.assertEqual(i18n.display_width("abc"), 3)
        self.assertEqual(i18n.display_width("中文"), 4)
        self.assertEqual(i18n.display_width("界面语言 (Language)"), 19)
        padded = i18n.pad_cells("主强调色", 12)
        self.assertEqual(i18n.display_width(padded), 12)
        self.assertEqual(padded, "主强调色    ")

    def test_configure_stdio_upgrades_non_utf8_redirected_streams(self) -> None:
        raw_out = io.BytesIO()
        raw_err = io.BytesIO()
        raw_in = io.BytesIO("你好 AnY\n".encode("utf-8"))
        out = io.TextIOWrapper(raw_out, encoding="cp1252", errors="strict")
        err = io.TextIOWrapper(raw_err, encoding="ascii", errors="strict")
        inp = io.TextIOWrapper(raw_in, encoding="cp1252", errors="strict")
        with patch.object(sys, "stdout", out), patch.object(sys, "stderr", err), patch.object(sys, "stdin", inp):
            i18n.configure_stdio()
            print("会议室已启动：http://127.0.0.1:8765/")
            print("警告：非中文控制台", file=sys.stderr)
            out.flush()
            err.flush()
            self.assertEqual(sys.stdin.read().strip(), "你好 AnY")
        self.assertEqual(out.encoding.lower(), "utf-8")
        self.assertEqual(err.encoding.lower(), "utf-8")
        self.assertIn("会议室已启动", raw_out.getvalue().decode("utf-8"))
        self.assertIn("非中文控制台", raw_err.getvalue().decode("utf-8"))

    def test_lang_pref_persists_under_cli_home_and_survives_cli_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as cli_home:
            env = {k: v for k, v in os.environ.items() if k != "ANY_LANG"}
            env["ANY_CLI_HOME"] = cli_home
            env["PYTHONUTF8"] = "1"
            res = subprocess.run(
                [sys.executable, "-m", "bridge.cli", "lang", "zh", "--json"],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["pref"], "zh-CN")
            self.assertEqual(payload["lang"], "zh-CN")
            saved_file = Path(cli_home) / "cli_prefs.json"
            self.assertTrue(saved_file.is_file())
            self.assertEqual(json.loads(saved_file.read_text(encoding="utf-8"))["lang"], "zh-CN")

            res_en = subprocess.run(
                [sys.executable, "-m", "bridge.cli", "lang", "en", "--json"],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(res_en.returncode, 0, res_en.stderr)
            self.assertEqual(json.loads(res_en.stdout)["lang"], "en")

    def test_cli_survives_non_utf8_pythonioencoding_cp1252(self) -> None:
        env = dict(os.environ, ANY_LANG="zh-CN", PYTHONIOENCODING="cp1252")
        env.pop("PYTHONUTF8", None)
        res = subprocess.run(
            [sys.executable, "-m", "bridge.cli", "--help"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        decoded = res.stdout.decode("utf-8", "replace")
        self.assertIn("AnY", decoded)
        self.assertIn("lang", decoded)

    def test_cli_help_renders_english_when_any_lang_is_en(self) -> None:
        env = dict(os.environ, ANY_LANG="en", PYTHONUTF8="1")
        res = subprocess.run(
            [sys.executable, "-m", "bridge.cli", "--help"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("AnY", res.stdout)
        self.assertNotIn("用法", res.stdout)
        self.assertIn("--lang", res.stdout)

    def test_appearance_option_labels_translate_cleanly_in_english(self) -> None:
        i18n.set_lang("en")
        all_groups = (
            BG_MODES, BORDER_STYLES, INPUT_STYLES, SELECT_STYLES,
            BUTTON_STYLES, ICON_PACKS, MESSAGE_STYLES, DENSITIES,
            COLOR_MODES, MOTION_MODES,
        )
        for group in all_groups:
            for key, _zh in group:
                rendered = format_option_label(group, key)
                self.assertFalse(
                    any("\u4e00" <= ch <= "\u9fff" for ch in rendered),
                    f"Chinese leaked in English appearance option {key!r}: {rendered!r}",
                )

    def test_tui_lang_command_and_picker(self) -> None:
        self.assertIn("lang", COMMANDS)
        self.assertIn("lang", HOME_TOOLS)
        self.assertEqual(resolve_command_name("language"), "lang")
        self.assertEqual(resolve_command_name("语言"), "lang")
        if not importlib.util.find_spec("textual"):
            self.skipTest("requires textual")

        from bridge.terminal import AnYTerminal
        from bridge.terminal_settings import LanguagePicker

        class FakeClient:
            port = 8765

            def call(self, path, data=None):
                if path == "/api/rooms":
                    return {"rooms": [], "projects": []}
                return {}

        async def run():
            app = AnYTerminal(FakeClient())
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause(0.1)
                app.send_message(app.composer.Submitted("/lang"))
                await pilot.pause(0.1)
                self.assertIsInstance(app.screen, LanguagePicker)
                await pilot.press("escape")
                await pilot.pause(0.05)
                app.send_message(app.composer.Submitted("/lang en"))
                await pilot.pause(0.1)
                self.assertEqual(i18n.get_lang(), "en")
                app.send_message(app.composer.Submitted("/lang zh-CN"))
                await pilot.pause(0.1)
                self.assertEqual(i18n.get_lang(), "zh-CN")

        with tempfile.TemporaryDirectory() as cli_home, patch.dict(
            os.environ, {"ANY_CLI_HOME": cli_home, "ANY_NO_SPLASH": "1"}, clear=False
        ):
            os.environ.pop("ANY_LANG", None)
            asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
