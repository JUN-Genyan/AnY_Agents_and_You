# -*- coding: utf-8 -*-
"""Regression tests for UI/UX Batch 2 (Desktop D7-D12 & CLI P3/P4/P8-P11/C4/C6/C7)."""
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
class DesktopBatch2Tests(unittest.TestCase):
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

    def test_d7_native_notification_and_focus_room_wiring(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        preload_cjs = (ROOT / 'desktop_electron' / 'preload.cjs').read_text(encoding='utf-8')
        ws_js = (ROOT / 'desktop_electron' / 'renderer' / 'workspace.js').read_text(encoding='utf-8')
        rt_js = (ROOT / 'static' / 'app-runtime.js').read_text(encoding='utf-8')

        self.assertIn("Notification", main_cjs)
        self.assertIn("desktop:notify", main_cjs)
        self.assertIn("flashFrame", main_cjs)
        self.assertIn("desktop:focus-room", main_cjs)
        self.assertIn("notify:", preload_cjs)
        self.assertIn("onFocusRoom:", preload_cjs)
        self.assertIn("any:desktop-alert", ws_js)
        self.assertIn("any:desktop-alert", rt_js)

    def test_d8_window_bounds_persistence_and_display_clamping(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        self.assertIn('screen', main_cjs)
        self.assertIn('windowBounds', main_cjs)
        self.assertIn('getNormalBounds', main_cjs)
        self.assertIn('resolveWindowBounds', main_cjs)

        # Unit-test resolveWindowBounds logic in isolation via Node
        self.run_node(r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const src = fs.readFileSync('desktop_electron/main.cjs', 'utf8').replace(/\r\n/g, '\n');
const start = src.indexOf('function resolveWindowBounds(');
const end = src.indexOf('\nfunction ', start + 1);
assert.ok(start >= 0 && end > start, 'resolveWindowBounds helper must exist');
const ctx = vm.createContext({});
vm.runInContext(src.slice(start, end), ctx);

const displays = [{ workArea: { x: 0, y: 0, width: 1920, height: 1040 } }];
// Valid saved bounds preserved
const valid = ctx.resolveWindowBounds({ x: 100, y: 80, width: 1400, height: 900, maximized: true }, displays);
assert.deepEqual({...valid}, { x: 100, y: 80, width: 1400, height: 900, maximized: true });
// Off-screen monitor bounds fall back safely to default centered dimensions
const offscreen = ctx.resolveWindowBounds({ x: 5000, y: 4000, width: 1200, height: 800, maximized: false }, displays);
assert.equal(offscreen.width, 1280);
assert.equal(offscreen.height, 860);
assert.equal(offscreen.x, undefined);
// Tiny bounds clamped to minimum 800x600
const tiny = ctx.resolveWindowBounds({ x: 20, y: 20, width: 300, height: 200, maximized: false }, displays);
assert.equal(tiny.width, 800);
assert.equal(tiny.height, 600);
""")

    def test_d9_minimize_to_tray_option_and_ipc(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        preload_cjs = (ROOT / 'desktop_electron' / 'preload.cjs').read_text(encoding='utf-8')
        harness_js = feature_source('harness-ui.js')

        self.assertIn('Tray', main_cjs)
        self.assertIn('minimizeToTray', main_cjs)
        self.assertIn("handle('get-prefs'", main_cjs)
        self.assertIn('desktop:set-prefs', main_cjs)
        self.assertIn('getPrefs:', preload_cjs)
        self.assertIn('setPrefs:', preload_cjs)
        self.assertIn('desktopMinimizeToTray', harness_js)

    def test_d10_zoom_menu_and_standard_desktop_shortcuts(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        for role in ("'resetZoom'", "'zoomIn'", "'zoomOut'", "'togglefullscreen'"):
            self.assertIn(role, main_cjs)

        harness_js = feature_source('harness-ui.js')
        self.assertIn('shortcuts-table', harness_js)

        self.run_node(r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf("const NAV_COLLAPSE_KEY='any_nav_collapsed';"), source.indexOf('function placeSidebarMenu('));
function makeClassList(initial=[]) {
  const s=new Set(initial);
  return { add:c=>s.add(c), remove:c=>s.delete(c), contains:c=>s.has(c),
           toggle:(c,f)=>{ if(f===undefined) f=!s.has(c); f?s.add(c):s.delete(c); return f; } };
}
let sideClicks=0, newCalls=0, settingsCalls=0, searchCalls=0;
const makeEl=(extra={})=>({hidden:false,title:'',inert:false,setAttribute(){},addEventListener(){},focus(){},select(){},blur(){},...extra});
const modalClassList=makeClassList();
const els={
  rooms:makeEl(), navToggle:makeEl(), navClose:makeEl(), navShade:makeEl(), roomList:makeEl(),
  navSessions:makeEl(), contactsSection:makeEl({hidden:true}), navSessionsButton:makeEl(),
  navContactsButton:makeEl(), navSearch:makeEl({value:''}), modal:makeEl({classList:modalClassList}),
  sideToggleBtn:makeEl({click(){ sideClicks++; }}),
  openSettingsBtn:makeEl({click(){ settingsCalls++; }}),
};
let keydown=null;
const ctx=vm.createContext({
  document:{
    body:{classList:makeClassList()},
    getElementById:id=>els[id]||makeEl(),
    addEventListener:(ev,fn)=>{ if(ev==='keydown') keydown=fn; },
    querySelector:()=>({textContent:''}),
  },
  window:{innerWidth:1280},
  matchMedia:()=>({matches:true}),
  navigator:{platform:'Win32'},
  localStorage:{getItem:()=>null,setItem(){}},
  drawRooms(){}, bindRoomDrag(){},
  openNew(){ newCalls++; },
  openRoomSearch(){ searchCalls++; },
});
vm.runInContext(part, ctx);
keydown({ctrlKey:true, key:'\\', preventDefault(){}});
assert.equal(sideClicks, 1, 'Ctrl+\\ should toggle right inspector');
keydown({ctrlKey:true, key:'n', preventDefault(){}});
assert.equal(newCalls, 1, 'Ctrl+N should open new conversation');
keydown({ctrlKey:true, key:',', preventDefault(){}});
assert.equal(settingsCalls, 1, 'Ctrl+, should open settings');
keydown({ctrlKey:true, key:'f', preventDefault(){}});
assert.equal(searchCalls, 1, 'Ctrl+F should open in-room search');
""")

    def test_d11_core_pill_opens_status_popover(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        preload_cjs = (ROOT / 'desktop_electron' / 'preload.cjs').read_text(encoding='utf-8')
        ws_js = (ROOT / 'desktop_electron' / 'renderer' / 'workspace.js').read_text(encoding='utf-8')
        self.assertIn("handle('core-info'", main_cjs)
        self.assertIn("handle('open-data-dir'", main_cjs)
        self.assertIn('getCoreInfo:', preload_cjs)
        self.assertIn('openDataDir:', preload_cjs)
        self.assertIn('anyDesktopCorePopover', ws_js)

    def test_d12_open_path_and_terminal_actions(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        preload_cjs = (ROOT / 'desktop_electron' / 'preload.cjs').read_text(encoding='utf-8')
        meeting_js = (ROOT / 'static' / 'app-meeting.js').read_text(encoding='utf-8')
        self.assertIn('desktop:open-path', main_cjs)
        self.assertIn('desktop:open-terminal', main_cjs)
        self.assertIn('openPath:', preload_cjs)
        self.assertIn('openTerminal:', preload_cjs)
        self.assertIn('data-copy-path', meeting_js)
        self.assertIn('data-open-path', meeting_js)
        self.assertIn('data-open-terminal', meeting_js)


@unittest.skipUnless(
    importlib.util.find_spec("textual"),
    "install the cli extra to test terminal UI",
)
class CliBatch2Tests(unittest.TestCase):
    def test_permission_changes_replace_stale_role_flags(self):
        from bridge.terminal import AnYTerminal
        from bridge.cli import CliError

        app = AnYTerminal(type("C", (), {"port": 8765})(), room="r1")
        app.state = {
            "participants": ["developer", "reader", "shared"],
            "permissions": {"developer": {"files": False, "trigger": False}},
            "driver_capabilities": {
                "developer": {"kind": "agent", "presets": ["discuss", "code_only", "full_work"]},
                "reader": {"kind": "human"},
                "shared": {"kind": "shared_agent"},
            },
        }

        def apply(command):
            action, body = app.message_action("perm", command, "/perm " + command)
            self.assertEqual(action, "members")
            app.state["permissions"] = body["permissions"]
            return body["permissions"][command.split()[0]]

        self.assertTrue(apply("developer preset code_only")["ws_write"])
        settings = apply("developer preset discuss")
        for key in ("work", "ws_write", "ws_exec", "files", "trigger"):
            self.assertFalse(settings.get(key), key)
        apply("developer preset code_only")
        self.assertNotIn("ws_write", apply("developer work off"))
        self.assertTrue(apply("reader preset summon_ai")["trigger"])
        self.assertFalse(apply("reader preset discuss")["trigger"])
        self.assertTrue(apply("shared preset qa_and_approve")["ws_patch_propose"])
        self.assertFalse(apply("shared preset paused")["ws_patch_propose"])
        with self.assertRaises(CliError):
            apply("reader preset full_work")

    def test_batch2_commands_registered_and_board_ops(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_input import COMMANDS, resolve_command_name

        for cmd in ("retry", "diff", "archive", "delete", "trash", "claim", "unclaim",
                    "note", "undone", "board-del", "kick", "perm"):
            self.assertIn(cmd, COMMANDS, f"Missing CLI command /{cmd}")
        self.assertEqual(resolve_command_name("重试"), "retry")
        self.assertEqual(resolve_command_name("差异"), "diff")
        self.assertEqual(resolve_command_name("归档"), "archive")
        self.assertEqual(resolve_command_name("删除"), "delete")
        self.assertEqual(resolve_command_name("占锁"), "claim")
        self.assertEqual(resolve_command_name("解锁"), "unclaim")
        self.assertEqual(resolve_command_name("移出"), "kick")
        self.assertEqual(resolve_command_name("权限"), "perm")

        app = AnYTerminal(type("C", (), {"port": 8765})(), room="r1")
        app.state = {
            "mode": "work",
            "workdir": "/tmp/ws",
            "participants": ["claude", "codex"],
            "permissions": {
                "claude": {"read": True, "post": True, "trigger": True, "work": False, "files": False, "board": False},
                "codex": {"read": True, "post": True, "trigger": True, "work": True, "files": True, "board": True},
            },
            "agents": [
                {"id": "claude", "label": "Claude", "enabled": True},
                {"id": "codex", "label": "Codex", "enabled": True},
            ],
            "ais": {"claude": {"failure": 12}, "codex": {}},
        }
        self.assertEqual(app.message_action("note", "重要公告", "/note 重要公告"),
                         ("board", {"op": "add", "kind": "note", "text": "重要公告"}))
        self.assertEqual(app.message_action("undone", "3", "/undone 3"),
                         ("board", {"op": "undone", "id": 3}))
        self.assertEqual(app.message_action("board-del", "4", "/board-del 4"),
                         ("board", {"op": "del", "id": 4}))
        self.assertEqual(app.message_action("retry", "@claude", "/retry @claude"),
                         ("turn/retry", {"id": 12}))
        action, payload = app.message_action("perm", "@claude work on", "/perm @claude work on")
        self.assertEqual(action, "members")
        self.assertTrue(payload["permissions"]["claude"]["work"])

    def test_batch2_tui_diff_claim_approval_bar_and_git_ctx_details(self):
        import asyncio
        from textual.widgets import RichLog, Static
        from bridge.terminal import AnYTerminal, ConfirmModal, CreateForm

        class FakeBackend:
            port = 8765
            def __init__(self):
                self.calls = []
            def call(self, path, data=None):
                self.calls.append((path, data))
                if path == "/api/rooms":
                    return {
                        "rooms": [{"id": "r1", "title": "测试房", "project": ""}],
                        "projects": [],
                        "trash": [{"id": "old-1", "title": "回收站会话"}],
                    }
                if path == "/api/agents":
                    return {"agents": [{"id": "claude", "label": "Claude", "enabled": True, "default_join": True}]}
                if path.endswith("/state"):
                    return {
                        "title": "测试房", "mode": "work", "project": "", "workdir": str(ROOT),
                        "git": {"branch": "main", "changed": 3},
                        "participants": ["claude"], "running": [], "queued": 0,
                        "permissions": {"claude": {"read": True, "post": True, "trigger": True, "work": True}},
                        "agents": [{"id": "claude", "label": "Claude", "enabled": True}],
                        "ais": {
                            "claude": {
                                "ctx": {"used": 164000, "window": 200000, "time": "14:20"},
                                "approval": {"id": "ap-99", "ai": "claude", "title": "Run tests", "remaining": 75},
                            }
                        },
                        "members": {}, "board": [],
                        "claims": [{"key": "k1", "shown": "app.py", "who": "claude"}],
                        "steps": [{"seq": 1, "ai": "claude", "files": [{"st": "M", "path": "app.py"}]}],
                        "steps_undone": [],
                    }
                if "/messages?" in path:
                    return {"messages": [], "next": 0, "recalled": [], "live": {}}
                if path.endswith("/step/info"):
                    return {"ok": True, "step": {"seq": 1, "ai": "claude", "files": [{"st": "M", "path": "app.py"}]}}
                if path.endswith("/step/diff"):
                    return {"ok": True, "diff": "@@ -1,1 +1,1 @@\n-old\n+new\n"}
                if path == "/api/claims/mine":
                    return {"ok": True, "claimed": data["paths"], "blocked": []}
                if path == "/api/claims/release":
                    return {"ok": True}
                if path == "/api/rooms/archive":
                    return {"ok": True}
                if path == "/api/cloud/account":
                    return {"enabled": False}
                return {"ok": True}

        async def run():
            backend = FakeBackend()
            app = AnYTerminal(backend, room="r1")
            app.animation_level = "none"
            async with app.run_test(size=(120, 34)) as pilot:
                for _ in range(30):
                    if app.state.get("title") == "测试房":
                        break
                    await pilot.pause(0.05)

                # C4 + C7: dedicated pinned approval bar visible with countdown
                approval_bar = app.query_one("#approval-bar")
                self.assertTrue(approval_bar.display)
                self.assertIn("Run tests", str(app.query_one("#approval-text", Static).content))

                # C6: right details pane includes Git branch/changed and AI context meter
                details_text = str(app.query_one("#details", Static).content)
                self.assertIn("main", details_text)
                self.assertIn("82%", details_text)

                # P4: /diff fetches step/diff and writes diff lines into transcript
                app.composer.set_text("/diff")
                await pilot.press("enter")
                for _ in range(25):
                    if any(p.endswith("/step/diff") for p, _ in backend.calls):
                        break
                    await pilot.pause(0.05)
                self.assertTrue(any(p.endswith("/step/diff") for p, _ in backend.calls))
                self.assertTrue(any("+new" in line.text for line in app.query_one(RichLog).lines))

                # P9: /claim and /unclaim hit backend claim endpoints
                app.composer.set_text("/claim app.py 手动修改")
                await pilot.press("enter")
                for _ in range(25):
                    if any(p == "/api/claims/mine" for p, _ in backend.calls):
                        break
                    await pilot.pause(0.05)
                self.assertTrue(any(p == "/api/claims/mine" for p, _ in backend.calls))

                app.composer.set_text("/unclaim app.py")
                await pilot.press("enter")
                for _ in range(25):
                    if any(p == "/api/claims/release" for p, _ in backend.calls):
                        break
                    await pilot.pause(0.05)
                self.assertTrue(any(p == "/api/claims/release" for p, _ in backend.calls))

                # P8: /archive opens ConfirmModal before archiving
                app.composer.set_text("/archive")
                await pilot.press("enter")
                for _ in range(20):
                    if isinstance(app.screen, ConfirmModal):
                        break
                    await pilot.pause(0.05)
                self.assertIsInstance(app.screen, ConfirmModal)
                await pilot.press("escape")

                # P11: CreateForm supports goal & contact selection when contacts provided
                form = CreateForm([], "", contacts=[{"id": "claude", "label": "Claude", "enabled": True, "default_join": True}])
                self.assertEqual(len(form.contacts), 1)

        asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
