import asyncio
import importlib.util
import json
import os
os.environ.setdefault("ANY_LANG", "zh-CN")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class AppearanceConfigUnitTests(unittest.TestCase):
    def test_defaults_and_persistence_roundtrip(self):
        from dataclasses import replace
        from bridge.terminal_appearance import (
            AppearanceConfig,
            appearance_path,
            default_appearance,
            read_appearance,
            save_appearance,
        )

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ANY_CLI_HOME": tmp}, clear=False):
                os.environ.pop("ANY_CLI_THEME", None)
                cfg = read_appearance()
                self.assertEqual(cfg, default_appearance())
                self.assertEqual(cfg.preset, "any")
                self.assertEqual(cfg.bg_mode, "transparent")
                self.assertEqual(cfg.border_style, "round")
                self.assertEqual(cfg.input_style, "round")
                self.assertEqual(cfg.button_style, "ghost")
                self.assertEqual(cfg.message_style, "airy")

                custom = replace(
                    cfg,
                    preset="any-sky",
                    bg_mode="solid",
                    accent="#7cc6fe",
                    border_style="double",
                    input_style="underline",
                    select_style="reverse",
                    button_style="soft",
                    icon_pack="playful",
                    message_style="bubble",
                    density="compact",
                    color_mode="truecolor",
                    motion="subtle",
                    splash=False,
                    code_theme="dracula",
                )
                saved = save_appearance(custom)
                self.assertEqual(saved, appearance_path())
                self.assertTrue(saved.exists())

                loaded = read_appearance()
                self.assertEqual(loaded, custom)

                # ANY_CLI_THEME overrides only preset at startup
                with patch.dict(os.environ, {"ANY_CLI_THEME": "light"}, clear=False):
                    overridden = read_appearance()
                    self.assertEqual(overridden.preset, "any-light")
                    self.assertEqual(overridden.border_style, "double")

                # Corrupt JSON gracefully falls back to defaults
                saved.write_text("{broken json", encoding="utf8")
                self.assertEqual(read_appearance(apply_env=False), AppearanceConfig())

    def test_linux_ansi_safe_contrast_never_uses_alpha_cyan_highlight(self):
        from bridge.terminal_appearance import AppearanceConfig, build_theme_variables, resolve_palette

        ansi_cfg = AppearanceConfig(preset="any-ansi")
        vars_ansi = build_theme_variables(ansi_cfg)
        self.assertEqual(vars_ansi["any-screen-bg"], "ansi_default")
        self.assertEqual(vars_ansi["any-modal-bg"], "ansi_default")
        self.assertEqual(vars_ansi["any-select-bg"], "ansi_default")
        self.assertEqual(vars_ansi["any-select-fg"], "ansi_default")
        self.assertIn("reverse", vars_ansi["any-select-style"])
        self.assertIn("reverse", vars_ansi["any-tab-active-style"])
        self.assertNotIn("%", vars_ansi["any-select-bg"])

        pal = resolve_palette(ansi_cfg)
        self.assertTrue(pal.ansi_safe)
        self.assertEqual(pal.ink, "default")

        # Forcing color_mode="ansi" on any preset engages the same safe contrast
        forced = AppearanceConfig(preset="any", color_mode="ansi")
        vars_forced = build_theme_variables(forced)
        self.assertIn("reverse", vars_forced["any-select-style"])
        self.assertEqual(vars_forced["any-select-bg"], "ansi_default")

    def test_transparent_bg_default_and_light_safety(self):
        from bridge.terminal_appearance import AppearanceConfig, build_theme_variables

        cozy = build_theme_variables(AppearanceConfig(color_mode="truecolor", preset="any", bg_mode="transparent"))
        self.assertEqual(cozy["any-screen-bg"], "ansi_default")
        self.assertEqual(cozy["any-border"], "round")

        # Light theme stays readable warm cream under default "transparent" unless user picks full_transparent
        light_safe = build_theme_variables(AppearanceConfig(color_mode="truecolor", preset="any-light", bg_mode="transparent"))
        self.assertEqual(light_safe["any-screen-bg"], "#fbf7f0")
        light_full = build_theme_variables(AppearanceConfig(color_mode="truecolor", preset="any-light", bg_mode="full_transparent"))
        self.assertEqual(light_full["any-screen-bg"], "ansi_default")

        solid = build_theme_variables(AppearanceConfig(color_mode="truecolor", preset="any", bg_mode="solid"))
        self.assertEqual(solid["any-screen-bg"], "#1a1721")


@unittest.skipUnless(importlib.util.find_spec("textual"), "install the cli extra to test terminal UI")
class AppearanceTuiIntegrationTests(unittest.TestCase):
    def _fake_backend(self):
        class FakeBackend:
            port = 8765

            def call(self, path, data=None):
                if path == "/api/rooms":
                    return {
                        "rooms": [{"id": "r1", "title": "外观测试房", "project": "p1"}],
                        "projects": [{"id": "p1", "name": "AnY"}],
                    }
                if path.endswith("/state"):
                    return {
                        "title": "外观测试房", "mode": "discuss", "project": "p1", "workdir": str(ROOT),
                        "participants": ["claude"], "running": [], "queued": 0,
                        "agents": [{"id": "claude", "label": "Claude", "enabled": True}],
                        "ais": {"claude": {"tools": {"mcp": 0, "plugins": 0, "skills": 0}}},
                        "execution": {}, "members": {}, "board": [], "claims": [], "steps": [], "steps_undone": [],
                    }
                if "/messages?" in path:
                    return {
                        "messages": [
                            {"id": 1, "speaker": "你", "text": "你好，换个轻盈皮肤", "time": "11:00"},
                            {"id": 2, "speaker": "claude", "text": "收到，立刻切换！", "time": "11:01"},
                        ],
                        "next": 3, "recalled": [], "live": {},
                    }
                if path == "/api/cloud/account":
                    return {"enabled": False}
                if path == "/api/settings/app":
                    return {"settings": {}}
                return {"ok": True}

        return FakeBackend()

    def test_appearance_modal_live_preview_and_commands(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_appearance import appearance_path
        from bridge.terminal_settings import SettingsCenterModal
        from textual.widgets import OptionList, Static

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                with patch.dict(os.environ, {"ANY_CLI_HOME": tmp}, clear=False):
                    os.environ.pop("ANY_CLI_THEME", None)
                    app = AnYTerminal(self._fake_backend(), room="r1")
                    app.animation_level = "none"
                    async with app.run_test(size=(110, 34)) as pilot:
                        for _ in range(30):
                            if app.state.get("title") == "外观测试房":
                                break
                            await pilot.pause(0.05)

                        # Open via Chinese alias /外观 -> opens SettingsCenterModal on theme tab with live preview immediately on mount
                        app.composer.set_text("/外观")
                        await pilot.press("enter")
                        await pilot.pause(0.05)
                        self.assertIsInstance(app.screen, SettingsCenterModal)
                        self.assertEqual(app.screen.tab, "theme")
                        self.assertIn("theme", app.screen._tab_loaded)
                        self.assertTrue(app.screen.query_one("#sc-preview", Static).display)
                        self.assertNotIn("正在加载", app.screen._last_summary)
                        self.assertGreater(app.screen.query_one("#sc-list", OptionList).option_count, 10)

                        # Select sky preset via OptionList
                        ol = app.screen.query_one("#sc-list", OptionList)
                        idx_sky = next(i for i in range(ol.option_count) if ol.get_option_at_index(i).id == "theme:any-sky")
                        ol.highlighted = idx_sky
                        await pilot.press("enter")
                        await pilot.pause(0.05)
                        self.assertEqual(app.theme, "any-sky")
                        self.assertEqual(app.appearance.preset, "any-sky")

                        # Cycle border style from round -> solid
                        idx_border = next(i for i in range(ol.option_count) if ol.get_option_at_index(i).id == "appearance:border_style")
                        ol.highlighted = idx_border
                        await pilot.press("enter")
                        await pilot.pause(0.05)
                        self.assertEqual(app.appearance.border_style, "solid")

                        # Verify persisted to appearance.json
                        saved = json.loads(appearance_path().read_text(encoding="utf8"))
                        self.assertEqual(saved["preset"], "any-sky")
                        self.assertEqual(saved["border_style"], "solid")

                        await pilot.press("escape")
                        await pilot.pause(0.05)

                        # Test /appearance shortcut commands
                        app.composer.set_text("/appearance border double")
                        await pilot.press("enter")
                        await pilot.pause(0.05)
                        self.assertEqual(app.appearance.border_style, "double")

                        app.composer.set_text("/appearance accent #ff8fab")
                        await pilot.press("enter")
                        await pilot.pause(0.05)
                        self.assertEqual(app.appearance.accent, "#ff8fab")

                        app.composer.set_text("/appearance reset")
                        await pilot.press("enter")
                        await pilot.pause(0.05)
                        self.assertEqual(app.appearance.preset, "any")
                        self.assertEqual(app.appearance.border_style, "round")
                        self.assertEqual(app.appearance.bg_mode, "transparent")

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
