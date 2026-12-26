"""Verify bridge/i18n.py and English CLI/TUI runtime switching."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge import i18n
from bridge.terminal_input import COMMANDS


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


if __name__ == "__main__":
    unittest.main()
