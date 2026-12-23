# -*- coding: utf-8 -*-
"""Regression tests for UI/UX Batch 3 (Desktop D13-D18 & CLI P7/P12/P13/C5/C8-C10)."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from frontend_sources import feature_source

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@unittest.skipUnless(shutil.which('node'), 'Node is required for desktop/frontend UI unit tests')
class DesktopBatch3Tests(unittest.TestCase):
    def run_node(self, script):
        result = subprocess.run(
            ['node', '-e', script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_d13_compact_header_member_status_pills(self):
        harness = feature_source('harness-ui.js')
        self.assertIn('headerRosterPills', harness)
        self.assertIn('syncHeaderRosterPills', harness)

    def test_d14_at_mention_autocomplete_helper(self):
        self.run_node(r"""
const assert = require('assert/strict');
const h = require('./static/harness-ui.js').default;
assert.equal(typeof h.parseMentionQuery, 'function', 'parseMentionQuery must be exported');
assert.equal(typeof h.buildMentionItems, 'function', 'buildMentionItems must be exported');

const q = h.parseMentionQuery('请 @cl 检查一下', 5);
assert.ok(q);
assert.equal(q.prefix, 'cl');
assert.equal(q.start, 2);
assert.equal(q.end, 5);

const state = {
  participants: ['claude', 'codex'],
  ais: { claude: { busy: true }, codex: { busy: false } },
  agents: [
    { id: 'claude', label: 'Claude', kind: 'ai', enabled: true },
    { id: 'codex', label: 'Codex', kind: 'ai', enabled: true },
  ],
};
const items = h.buildMentionItems('cl', state, state.agents);
assert.equal(items.length, 1);
assert.equal(items[0].id, 'claude');
assert.equal(items[0].kind, 'mention');
""")

    def test_d15_code_block_language_header_highlight_and_streaming_markdown(self):
        meeting_js = (ROOT / 'static' / 'app-meeting.js').read_text(encoding='utf-8')
        self.assertIn('renderLiveAnswer', meeting_js)

        self.run_node(r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const chatSrc = fs.readFileSync('static/app-chat.js', 'utf8');
const part = chatSrc.slice(0, chatSrc.indexOf('function mdInline('));
const ctx = vm.createContext({
  esc: s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'),
  mdBlock: s => '<p>' + s + '</p>',
});
vm.runInContext(part, ctx);
const html = ctx.render('```python\ndef hello():\n    # greet\n    return "hi"\n```', true);
assert.match(html, /class="code-lang"/, 'code block must preserve language label');
assert.match(html, /python/i);
assert.match(html, /class="tok-kw"/, 'code block must apply lightweight syntax highlighting');
""")

    def test_d16_full_room_search_and_scroll_bottom_pill(self):
        chat_js = (ROOT / 'static' / 'app-chat.js').read_text(encoding='utf-8')
        self.assertIn('function openRoomSearch(', chat_js)
        self.assertIn('roomSearchBar', chat_js)
        self.assertIn('scrollBottomPill', chat_js)

    def test_d17_non_git_work_banner_and_enhanced_diff_viewer(self):
        harness = feature_source('harness-ui.js')
        self.assertIn('nonGitBanner', harness)
        self.assertIn('diff-stats', harness)
        self.assertIn('diff-ln', harness)
        self.assertIn('diff-expand-btn', harness)

    def test_d18_room_templates_pinning_markdown_export_command_palette(self):
        ws_js = (ROOT / 'static' / 'workspace.js').read_text(encoding='utf-8')
        self.assertIn('room-templates', ws_js)
        self.assertIn('any_pinned_rooms', ws_js)
        self.assertIn('openCommandPalette', ws_js)
        meeting_js = (ROOT / 'static' / 'app-meeting.js').read_text(encoding='utf-8')
        self.assertIn('exportRoomMarkdown', meeting_js)


@unittest.skipUnless(
    importlib.util.find_spec("textual"),
    "install the cli extra to test terminal UI",
)
class CliBatch3Tests(unittest.TestCase):
    def test_c10_doctor_command_and_terminal_themes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        from unittest.mock import patch
        from bridge import cli as cli_mod
        from bridge.terminal_brand import TERMINAL_ANSI_THEME, TERMINAL_LIGHT_THEME, TERMINAL_THEME

        self.assertEqual(TERMINAL_THEME.name, "any")
        self.assertEqual(TERMINAL_LIGHT_THEME.name, "any-light")
        self.assertEqual(TERMINAL_ANSI_THEME.name, "any-ansi")

        buf = StringIO()
        with patch("bridge.cli_autostart.discover_port", return_value=("free", 8765)), redirect_stdout(buf):
            rc = cli_mod.main(["doctor", "--json"])
        self.assertEqual(rc, 0)
        report = json.loads(buf.getvalue())
        self.assertIn("cli_version", report)
        self.assertIn("python", report)
        self.assertIn("tools", report)
        self.assertIn("backend", report)

    def test_batch3_commands_help_modal_reply_find_copy_theme_and_session_reset(self):
        import asyncio
        from textual.widgets import RichLog, Static
        from bridge.terminal import AnYTerminal, ConfirmModal, HelpModal
        from bridge.terminal_input import COMMANDS

        for cmd in ("attach", "reply", "copy", "find", "session-reset", "endpoint", "theme"):
            self.assertIn(cmd, COMMANDS, f"Missing CLI command /{cmd}")

        class FakeBackend:
            port = 8765
            def __init__(self):
                self.calls = []
            def call(self, path, data=None):
                self.calls.append((path, data))
                if path == "/api/rooms":
                    return {"rooms": [{"id": "r1", "title": "测试房", "project": ""}], "projects": []}
                if path.endswith("/state"):
                    return {
                        "title": "测试房", "mode": "discuss", "project": "", "workdir": str(ROOT),
                        "participants": ["claude"], "running": [], "queued": 0,
                        "agents": [{"id": "claude", "label": "Claude", "enabled": True}],
                        "ais": {"claude": {"tools": {"mcp": 1, "plugins": 0, "skills": 1}}},
                        "execution": {"claude": {"endpoint": "cli", "version": 3}},
                        "members": {}, "board": [], "claims": [], "steps": [], "steps_undone": [],
                    }
                if "/messages?" in path:
                    return {
                        "messages": [
                            {"id": 10, "speaker": "claude", "text": "关键词命中测试内容", "time": "14:00"},
                        ],
                        "next": 11, "recalled": [], "live": {},
                    }
                if path.endswith("/tools"):
                    return {"skills": [{"name": "my-skill", "description": "demo skill"}]}
                if path.endswith("/send"):
                    return {"ok": True}
                if path.endswith("/session/reset"):
                    return {"ok": True}
                if path.endswith("/execution"):
                    return {"ok": True}
                if path == "/api/cloud/account":
                    return {"enabled": False}
                return {"ok": True}

        async def run():
            backend = FakeBackend()
            app = AnYTerminal(backend, room="r1")
            app.animation_level = "none"
            async with app.run_test(size=(110, 32)) as pilot:
                for _ in range(30):
                    if app.state.get("title") == "测试房" and app._transcript_records:
                        break
                    await pilot.pause(0.05)

                # C8: F1 opens dedicated HelpModal instead of fleeting toast
                await pilot.press("f1")
                await pilot.pause(0.05)
                self.assertIsInstance(app.screen, HelpModal)
                await pilot.press("escape")
                await pilot.pause(0.05)

                # C9: /find searches transcript messages
                app.composer.set_text("/find 关键词命中")
                await pilot.press("enter")
                await pilot.pause(0.05)
                self.assertTrue(any("#10" in line.text for line in app.query_one(RichLog).lines))

                # P7: /reply attaches reply_to to next message send
                app.composer.set_text("/reply 10")
                await pilot.press("enter")
                await pilot.pause(0.05)
                self.assertTrue(app.query_one("#quote-bar", Static).display)
                app.composer.set_text("引用回复正文")
                await pilot.press("enter")
                for _ in range(20):
                    if any(p.endswith("/send") for p, _ in backend.calls):
                        break
                    await pilot.pause(0.05)
                send_calls = [d for p, d in backend.calls if p.endswith("/send")]
                self.assertEqual(send_calls[-1].get("reply_to"), 10)

                # C10: /theme switches between light / dark / ansi
                app.composer.set_text("/theme light")
                await pilot.press("enter")
                await pilot.pause(0.05)
                self.assertEqual(app.theme, "any-light")

                # P13: /session-reset confirms via ConfirmModal and /endpoint posts execution switch
                app.composer.set_text("/session-reset @claude")
                await pilot.press("enter")
                await pilot.pause(0.05)
                self.assertIsInstance(app.screen, ConfirmModal)
                await pilot.click("#confirm-ok")
                for _ in range(20):
                    if any(p.endswith("/session/reset") for p, _ in backend.calls):
                        break
                    await pilot.pause(0.05)
                self.assertTrue(any(p.endswith("/session/reset") for p, _ in backend.calls))

                app.composer.set_text("/endpoint @claude desktop")
                await pilot.press("enter")
                for _ in range(20):
                    if any(p.endswith("/execution") for p, _ in backend.calls):
                        break
                    await pilot.pause(0.05)
                exec_calls = [d for p, d in backend.calls if p.endswith("/execution")]
                self.assertEqual(exec_calls[-1], {"ai": "claude", "endpoint": "desktop", "version": 3})

        import os
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp_home:
            with patch.dict(os.environ, {"ANY_CLI_HOME": tmp_home}, clear=False):
                os.environ.pop("ANY_CLI_THEME", None)
                asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
