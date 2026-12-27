# -*- coding: utf-8 -*-
"""Regression tests for UI/UX Batch 1 fixes (Desktop D1-D6 & CLI parity/UX)."""
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from frontend_sources import feature_source

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@unittest.skipUnless(shutil.which('node'), 'Node is required for desktop/frontend UI unit tests')
class DesktopBatch1Tests(unittest.TestCase):
    def test_member_presets_and_subsequent_edits_share_the_saved_state(self):
        self.run_node(r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const code=source.slice(source.indexOf('const PERM_GROUPS='),source.indexOf('let contactsRequestSequence='))
  +source.slice(source.indexOf('function memberRolePresetInfo('),source.indexOf('async function openAgents('));
const ctx=vm.createContext({CONTACTS:[{id:'agent'},{id:'human',kind:'user'},{id:'shared',share_id:'example'}]});
vm.runInContext(code,ctx);
function editor(member,initial){
  const inputs={},select={},badge={};
  const groups=member==='human'?['read','post','trigger']:member==='shared'?['chat']:['chat','files','work','collab'];
  for(const name of groups)inputs[name]={dataset:{permGroup:name},checked:!!initial[name]};
  const row={dataset:{member,permissions:JSON.stringify(initial)},classList:{toggle(){}},
    querySelector:s=>({'[data-member-check]':{checked:true},'[data-member-preset]':select,'[data-member-badge]':badge})[s],
    querySelectorAll:s=>s==='[data-perm-group]'?Object.values(inputs):[]};
  ctx.bindMemberPermissionRow(row);
  return {select,badge,choose(value){select.value=value;select.onchange()},
    toggle(key){inputs[key].checked=!inputs[key].checked;inputs[key].onchange()},
    saved(){return ctx.readMemberPermissions([row]).permissions[member]}};
}
const ai=editor('agent',{work:true,files:false,chat:true,read:true,post:true,trigger:false});
ai.choose('discuss');
assert.equal(ai.saved().work,false);
assert.equal(ai.badge.textContent,'仅讨论');
ai.choose('full_work');ai.toggle('work');
assert.equal(ai.select.value,'discuss');
assert.equal(ai.saved().work,false);
assert.equal(ai.saved().files,false);
assert.equal(ai.saved().trigger,false);
ai.choose('code_only');ai.toggle('collab');
assert.equal(ai.saved().ws_write,true);assert.equal(ai.saved().ws_exec,false);
ai.toggle('work');
assert.equal(ai.saved().work,false);assert.equal(ai.saved().ws_write,undefined);
const user=editor('human',{read:true,post:true,trigger:true});
user.choose('observer');
assert.equal(user.saved().post,false);assert.equal(user.saved().trigger,false);
user.choose('summon_ai');user.choose('discuss');
assert.equal(user.saved().post,true);assert.equal(user.saved().trigger,false);
const shared=editor('shared',{read:true,post:true,chat:true,ws_read_approved:true,ws_patch_propose:true});
assert.equal(shared.saved().ws_patch_propose,true);
shared.choose('paused');
assert.equal(shared.saved().read,false);assert.equal(shared.saved().result_auto_deliver,false);
shared.choose('qa_and_approve');
assert.equal(shared.saved().ws_read_approved,true);assert.equal(shared.saved().trigger,false);
shared.choose('qa_only');
assert.equal(shared.saved().ws_read_approved,false);assert.equal(shared.saved().work,false);
""")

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

    def test_d1_open_new_preselects_explicit_default_join_only(self):
        self.run_node(r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf('async function openNew('), source.indexOf('function syncMemberPermissionRow('));
const nodes={}, template={dataset:{roomTpl:'1'}};
let markup='';
const ctx=vm.createContext({
  PROJECTS:[{id:'p1',name:'Project 1'}],
  S:null,
  PERM_GROUPS:[],
  CONTACTS:[
    {id:'claude',label:'Claude',enabled:true,default_join:true},
    {id:'codex',label:'Codex',enabled:true,default_join:null},
    {id:'gemini',label:'Gemini',enabled:true,default_join:false},
  ],
  agCat:{default_participants:['claude','codex']},
  esc:String,
  document:{
    body:{classList:{remove(){}}},
    getElementById:id=>nodes[id]||={querySelectorAll:()=>[],focus(){}},
    querySelectorAll:sel=>sel==='[data-room-tpl]'?[template]:[],
  },
  async pollRooms(){throw Error('should not fetch')},
  async pollContacts(){throw Error('should not fetch')},
  showModal:html=>markup=html,
  hideModal(){},
});
vm.runInContext(part, ctx);
ctx.openNew().then(()=>{
  nodes.nTitle.value='手写标题';
  nodes.nAnn={value:'手写要求'};
  template.onclick();
  assert.equal(nodes.nTitle.value,'手写标题');
  assert.equal(nodes.nAnn.value,'手写要求');
  assert.equal(nodes.templateNotice.hidden,false);
  nodes.replaceTemplate.onclick();
  assert.equal(nodes.nTitle.value,'Bug 定位与修复');
  assert.notEqual(nodes.nAnn.value,'手写要求');
  nodes.nAnn.value='后来补充的目标';
  template.dataset.roomTpl='0';
  template.onclick();
  assert.equal(nodes.nTitle.value,'代码评审与重构');
  assert.equal(nodes.nAnn.value,'后来补充的目标');
  assert.match(markup, /data-member="claude"[\s\S]*?data-member-check checked/, 'explicit default_join:true must be preselected');
  assert.doesNotMatch(markup, /data-member="codex"[\s\S]*?data-member-check checked/, 'null default_join must stay unchecked');
  assert.doesNotMatch(markup, /data-member="gemini"[\s\S]*?data-member-check checked/, 'false default_join must stay unchecked');
}).catch(err=>{console.error(err);process.exitCode=1;});
""")

    def test_d2_sidebar_shortcuts_and_macos_key_labels(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        self.assertIn('id="navClose" aria-label="收起侧栏" title="收起侧栏 (Ctrl+B)"', html)
        self.assertIn('id="navToggle" aria-label="展开侧栏" title="展开侧栏 (Ctrl+B)"', html)
        self.assertNotIn('title="收起侧栏 (Ctrl+K)"', html)
        self.assertNotIn('title="展开侧栏 (Ctrl+K)"', html)

        electron_ws = (ROOT / 'desktop_electron' / 'renderer' / 'workspace.js').read_text(encoding='utf-8')
        self.assertNotRegex(electron_ws, r"key\s*===\s*'k'\s*\|\|\s*key\s*===\s*'K'")

        self.run_node(r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf("const NAV_COLLAPSE_KEY='any_nav_collapsed';"), source.indexOf('function placeSidebarMenu('));

function boot(platform) {
  function makeClassList(initial=[]) {
    const s=new Set(initial);
    return {
      add:c=>s.add(c),
      remove:c=>s.delete(c),
      contains:c=>s.has(c),
      toggle:(c,force)=>{ if(force===undefined) force=!s.has(c); force?s.add(c):s.delete(c); return force; },
    };
  }
  function makeEl(extra={}) {
    const attrs={};
    return {
      hidden:false, title:'', attributes:attrs, inert:false,
      setAttribute:(k,v)=>attrs[k]=String(v),
      addEventListener(){}, focus(){ this.focused=true; }, select(){ this.selected=true; }, blur(){},
      ...extra,
    };
  }
  const bodyClassList=makeClassList();
  const modalClassList=makeClassList();
  const els={
    rooms:makeEl(), navToggle:makeEl({title:'展开侧栏 (Ctrl+B)'}), navClose:makeEl({title:'收起侧栏 (Ctrl+B)'}),
    navShade:makeEl(), roomList:makeEl(), navSessions:makeEl(), contactsSection:makeEl({hidden:true}),
    navSessionsButton:makeEl(), navContactsButton:makeEl(), navSearch:makeEl({value:''}),
    modal:makeEl({classList:modalClassList}),
  };
  const kbd={textContent:'Ctrl K'};
  let keydownHandler=null;
  const ctx=vm.createContext({
    document:{
      body:{classList:bodyClassList},
      getElementById:id=>els[id]||makeEl(),
      addEventListener:(ev,fn)=>{ if(ev==='keydown') keydownHandler=fn; },
      querySelector:sel=>sel==='.nav-search kbd'?kbd:null,
    },
    window:{innerWidth:1280},
    matchMedia:()=>({matches:true}),
    navigator:{platform},
    localStorage:{getItem:()=>null,setItem(){}},
    drawRooms(){},
    bindRoomDrag(){},
  });
  vm.runInContext(part, ctx);
  return {els, kbd, bodyClassList, modalClassList, keydownHandler};
}

const mac=boot('MacIntel');
assert.equal(mac.kbd.textContent, '⌘ K');
assert.equal(mac.els.navClose.title, '收起侧栏 (⌘B)');
assert.equal(mac.els.navToggle.title, '展开侧栏 (⌘B)');

const win=boot('Win32');
assert.equal(win.kbd.textContent, 'Ctrl K');
assert.equal(win.els.navClose.title, '收起侧栏 (Ctrl+B)');
assert.equal(win.els.navToggle.title, '展开侧栏 (Ctrl+B)');

let prevented=0;
win.keydownHandler({ctrlKey:true, key:'b', preventDefault(){prevented++}});
assert.equal(prevented, 1);
assert.equal(win.bodyClassList.contains('nav-collapsed'), true, 'Ctrl+B should collapse sidebar');
win.keydownHandler({ctrlKey:true, key:'B', preventDefault(){prevented++}});
assert.equal(win.bodyClassList.contains('nav-collapsed'), false, 'Ctrl+B again should expand sidebar');

// Should not toggle while modal is open
win.modalClassList.add('show');
win.keydownHandler({ctrlKey:true, key:'b', preventDefault(){prevented++}});
assert.equal(win.bodyClassList.contains('nav-collapsed'), false, 'Ctrl+B must ignore when modal is open');
""")

    def test_d3_side_dock_breakpoint_unified_at_1100px(self):
        meeting_js = (ROOT / 'static' / 'app-meeting.js').read_text(encoding='utf-8')
        self.assertIn("matchMedia('(min-width:1100px)')", meeting_js)

        css = feature_source('harness-ui.css')
        # #sidePin must become visible at min-width: 1100px (not 1200px)
        self.assertNotRegex(css, r'@media\s*\(\s*min-width:\s*1200px\s*\)\s*\{\s*#sidePin')
        self.assertRegex(css, r'@media\s*\(\s*min-width:\s*1100px\s*\)\s*\{[^}]*#sidePin\s*\{\s*display:\s*inline-block;')

    def test_d4_dark_theme_startup_and_titlebar_ipc(self):
        main_cjs = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        self.assertIn("'/renderer/startup.html'", main_cjs)
        # desktop:titlebar-theme must accept startup page as well as workspace '/'
        self.assertNotIn("if (!workspaceEventAllowed(event, '/') || (theme !== 'light' && theme !== 'dark'))", main_cjs)
        self.assertIn('desktop-prefs.json', main_cjs)
        self.assertNotRegex(main_cjs, r"backgroundColor:\s*'#f4f3f0',\s*\r?\n\s*autoHideMenuBar:\s*true,\s*\r?\n\s*titleBarStyle:\s*'hidden',\s*\r?\n\s*titleBarOverlay:\s*captionOverlay\('light'\)")

        startup_css = (ROOT / 'desktop_electron' / 'renderer' / 'startup.css').read_text(encoding='utf-8')
        self.assertNotIn('html[data-theme="dark"],\nhtml[data-theme="light"] { color-scheme: light; }', startup_css)
        self.assertIn('html[data-theme="dark"]', startup_css)
        self.assertIn('--chrome: #121110', startup_css)

        startup_js = (ROOT / 'desktop_electron' / 'renderer' / 'startup.js').read_text(encoding='utf-8')
        self.assertIn('syncTheme', startup_js)

    def test_d5_work_mode_header_visual_indicator_restored(self):
        css = feature_source('harness-ui.css')
        self.assertNotRegex(css, r'body\.work\s+header\s*,\s*body\.work\s+header\.chat-toolbar\s*\{\s*box-shadow:\s*none\s*!important;')
        self.assertRegex(css, r'body\.work\s+#mainCard\s*>\s*header\.chat-toolbar[^{]*\{[^}]*var\(--work\)')

    def test_d6_drop_toast_waits_for_upload_result_and_css_deduplicated(self):
        chat_js = (ROOT / 'static' / 'app-chat.js').read_text(encoding='utf-8')
        self.assertIn('any:upload-result', chat_js)

        ws_css = (ROOT / 'desktop_electron' / 'renderer' / 'workspace.css').read_text(encoding='utf-8')
        self.assertEqual(len(re.findall(r'html\.any-desktop-electron\s+::-webkit-scrollbar\s*\{', ws_css)), 1)
        self.assertEqual(len(re.findall(r'html\.any-desktop-electron\s+\.any-desktop-conn-pill\s*\{', ws_css)), 1)

        self.run_node(r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const src=fs.readFileSync('desktop_electron/renderer/workspace.js','utf8');
const winListeners={}, docListeners={};
const toasts=[];
function makeEl(tag='div', id='') {
  const classes=new Set();
  const children=[];
  return {
    tag, id, dataset:{}, children, isConnected:true, textContent:'', innerHTML:'',
    classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c),toggle:(c,v)=>{v?classes.add(c):classes.delete(c)}},
    setAttribute(){}, querySelector:()=>null, querySelectorAll:()=>[],
    appendChild(child){ children.push(child); if (child.className==='any-desktop-toast') toasts.push(child); return child; },
    addEventListener(){}, remove(){},
  };
}
const body=makeEl('body');
const docEl=makeEl('html');
const ctx=vm.createContext({
  document:{
    readyState:'complete',
    documentElement:docEl,
    body,
    createElement:tag=>makeEl(tag),
    getElementById:()=>null,
    querySelector:()=>null,
    querySelectorAll:()=>[],
    addEventListener:(ev,fn)=>{ (docListeners[ev]||=[]).push(fn); },
  },
  window:{
    addEventListener:(ev,fn)=>{ (winListeners[ev]||=[]).push(fn); },
    anyDesktop:{},
  },
  navigator:{onLine:true},
  localStorage:{getItem:()=>null,setItem(){}},
  requestAnimationFrame:fn=>fn(),
  setTimeout:()=>{},
  clearTimeout:()=>{},
  matchMedia:()=>({matches:false}),
  Node:{ELEMENT_NODE:1},
});
ctx.window.document=ctx.document;
vm.runInContext(src, ctx);

// Firing window.drop alone must NOT show a premature success toast
for (const fn of (winListeners.drop||[])) {
  fn({dataTransfer:{files:[{name:'big.bin'}]}});
}
assert.equal(toasts.length, 0, 'window.drop must not prematurely show success toast before upload completes');

// Failed upload must not show success toast
for (const fn of (winListeners['any:upload-result']||[])) {
  fn({detail:{total:1, succeeded:0, failed:1, noRoom:false}});
}
assert.equal(toasts.length, 0, 'all-failed upload should rely on uiAlert without fake success toast');

// No active room shows warning toast
for (const fn of (winListeners['any:upload-result']||[])) {
  fn({detail:{total:1, succeeded:0, failed:0, noRoom:true}});
}
assert.equal(toasts.length, 1);
assert.equal(toasts[0].dataset.tone, 'warn');

// Successful upload shows ok toast with actual succeeded count
for (const fn of (winListeners['any:upload-result']||[])) {
  fn({detail:{total:2, succeeded:2, failed:0, noRoom:false}});
}
assert.equal(toasts.length, 2);
assert.equal(toasts[1].dataset.tone, 'ok');
assert.match(toasts[1].textContent, /已添加 2 个附件/);
""")


class CliSyncBatch1Tests(unittest.TestCase):
    def test_p1_autostart_discovers_fallback_port_when_base_occupied(self):
        import socket
        from http.server import BaseHTTPRequestHandler
        import threading
        import json
        from bridge.http_server import BoundedServer
        from bridge import cli_autostart

        class AnyHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                body = json.dumps({"app": "AI Bridge", "version": "2.8.58"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        # Find two consecutive free ports: base (occupied by foreign socket) and base+1 (AnY server)
        occupied = None
        any_server = None
        for _ in range(20):
            s1 = socket.socket()
            s1.bind(("127.0.0.1", 0))
            base = s1.getsockname()[1]
            s1.listen(1)
            try:
                srv = BoundedServer(("127.0.0.1", base + 1), AnyHandler)
                occupied = s1
                any_server = srv
                break
            except OSError:
                s1.close()
        self.assertIsNotNone(any_server, "Could not allocate consecutive ports for test")
        t = threading.Thread(target=any_server.serve_forever, daemon=True)
        t.start()
        try:
            resolved = cli_autostart.ensure_backend(base)
            self.assertEqual(resolved, base + 1)
        finally:
            any_server.shutdown()
            any_server.server_close()
            occupied.close()

    def test_p15_account_status_shows_real_identity_and_plaintext_otp(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from bridge import cli_account

        class FakeClient:
            port = 8765
            def call(self, path, data=None):
                action = (data or {}).get("action")
                if action == "capabilities":
                    return {"enabled": True, "signed_in": True}
                if action == "session":
                    return {"account": "uid-1", "email": "alice@example.com"}
                return {}

        buf = StringIO()
        with patch("bridge.cli_account.ensure_backend", return_value=8765), redirect_stdout(buf):
            rc = cli_account.run_account(FakeClient(), type("Args", (), {"command": "account", "account_action": "status"})())
        self.assertEqual(rc, 0)
        self.assertIn("alice@example.com", buf.getvalue())

        # TUI verification code input must be plaintext (not password=True)
        term_acct = (ROOT / "bridge" / "terminal_account.py").read_text(encoding="utf-8")
        self.assertNotIn('password=True, id="account-code"', term_acct)

        # cloud-recover --email must use plaintext input() for email verification code, not getpass()
        cli_src = (ROOT / "bridge" / "cli.py").read_text(encoding="utf-8")
        self.assertNotIn('code = getpass("请输入原账号邮箱收到的验证码：")', cli_src)

    def test_p16_cli_json_outputs_chinese_without_ascii_escapes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from bridge import cli as cli_mod

        fake_rooms = {"rooms": [{"id": "r1", "title": "中文会话测试"}], "projects": []}
        buf = StringIO()
        with (
            patch("bridge.cli.LocalClient") as mock_client,
            patch("bridge.cli_autostart.server_ready", return_value=True),
            redirect_stdout(buf),
        ):
            mock_client.return_value.port = 8765
            mock_client.return_value.call.return_value = fake_rooms
            rc = cli_mod.main(["rooms"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("中文会话测试", out)
        self.assertNotIn("\\u4e2d\\u6587", out)


@unittest.skipUnless(
    importlib.util.find_spec("textual"),
    "install the cli extra to test terminal UI",
)
class TerminalBatch1Tests(unittest.TestCase):
    def test_p6_user_and_human_messages_render_markdown(self):
        from io import StringIO
        from rich.console import Console
        from bridge.terminal import transcript_entry

        output = StringIO()
        console = Console(file=output, color_system=None, width=46)
        agents = {"claude": {"label": "Claude"}, "lee": {"label": "Lee", "kind": "user"}}
        for speaker in ("你", "lee", "claude", "系统"):
            console.print(transcript_entry({"speaker": speaker, "text": "**加粗测试**", "time": "12:00"}, agents, {}, {}))
        rendered = output.getvalue()
        # Only 系统 keeps literal **加粗测试**; 你, lee, claude render Markdown bold
        self.assertEqual(rendered.count("**加粗测试**"), 1)
        self.assertGreaterEqual(rendered.count("加粗测试"), 4)

    def test_c1_strip_at_prefix_aliases_and_mode_toggle(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_input import resolve_command_name

        self.assertEqual(resolve_command_name("停"), "stop")
        self.assertEqual(resolve_command_name("exit"), "quit")

        app = AnYTerminal(type("C", (), {"port": 8765})(), room="r1")
        app.state = {
            "mode": "discuss",
            "participants": ["claude"],
            "agents": [
                {"id": "claude", "label": "Claude", "enabled": True},
                {"id": "codex", "label": "Codex", "enabled": True, "default_permissions": {}},
            ],
        }
        self.assertEqual(app.message_action("stop", "@claude", "/stop @claude"), ("stop", {"ai": "claude"}))
        self.assertEqual(app.message_action("compact", "@claude", "/compact @claude"), ("compact", {"ai": "claude"}))
        self.assertEqual(app.message_action("handoff", "@claude", "/handoff @claude"), ("handoff", {"ai": "claude", "on": True}))
        self.assertEqual(app.message_action("return", "@claude", "/return @claude"), ("handoff", {"ai": "claude", "on": False}))
        self.assertEqual(app.message_action("model", "@claude gpt-5 high", "/model @claude gpt-5 high"),
                         ("models", {"ai": "claude", "model": "gpt-5", "effort": "high"}))
        action, payload = app.message_action("invite", "@codex", "/invite @codex")
        self.assertEqual(action, "invite")
        self.assertEqual(payload["contact"], "codex")
        # Argument-less /mode toggles discuss <-> work
        self.assertEqual(app.message_action("mode", "", "/mode"), ("mode", {"mode": "work"}))
        app.state["mode"] = "work"
        self.assertEqual(app.message_action("mode", "", "/mode"), ("mode", {"mode": "discuss"}))

    def test_p2_c2_c3_live_preview_confirmations_and_dynamic_details_width(self):
        import asyncio
        from textual.widgets import Static
        from bridge.terminal import AnYTerminal, ConfirmModal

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
                        "title": "测试房", "mode": "work", "project": "", "workdir": "/tmp",
                        "participants": ["claude"], "running": ["claude"], "queued": 0,
                        "agents": [{"id": "claude", "label": "Claude", "enabled": True}],
                        "ais": {"claude": {}}, "members": {}, "board": [], "claims": [],
                        "announcement": "这是一个用于测试动态宽度的很长的会议目标文本，确保宽屏和窄屏展开时不会硬编码在35列折行。",
                        "steps": [{"seq": 2, "ai": "claude"}], "steps_undone": [],
                    }
                if "/messages?" in path:
                    return {
                        "messages": [{"id": 7, "speaker": "你", "text": "原消息草稿内容", "time": "12:01"}],
                        "next": 8,
                        "recalled": [],
                        "live": {"claude": {"answer": "正在流式输出的回复内容", "secs": 3}},
                    }
                if path.endswith("/undo/preview"):
                    return {"ok": True, "plan": {"ai": "claude", "items": [{"path": "app.py", "act": "还原"}], "outside": []}}
                if path.endswith("/undo"):
                    return {"ok": True}
                if path.endswith("/recall"):
                    return {"ok": True, "draft": {"text": "原消息草稿内容"}, "recalled": [7]}
                if path.endswith("/wrapup"):
                    return {"ok": True}
                if path.endswith("/stop"):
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
                    if app.state.get("title") == "测试房" and app.query_one("#live-preview", Static).display:
                        break
                    await pilot.pause(0.05)

                # P2: polled with live=1 and rendered streaming preview
                msg_paths = [p for p, _ in backend.calls if "/messages?" in p]
                self.assertTrue(any("live=1" in p for p in msg_paths), f"Expected live=1 in {msg_paths}")
                preview = app.query_one("#live-preview", Static)
                self.assertTrue(preview.display)
                self.assertIn("正在流式输出的回复内容", str(preview.content))

                # C2: single Esc does NOT stop immediately; second Esc confirms stop
                app.composer.prompt.focus()
                before_stops = sum(1 for p, _ in backend.calls if p.endswith("/stop"))
                await pilot.press("escape")
                await pilot.pause(0.05)
                self.assertEqual(sum(1 for p, _ in backend.calls if p.endswith("/stop")), before_stops)
                await pilot.press("escape")
                for _ in range(20):
                    if sum(1 for p, _ in backend.calls if p.endswith("/stop")) > before_stops:
                        break
                    await pilot.pause(0.05)
                self.assertEqual(sum(1 for p, _ in backend.calls if p.endswith("/stop")), before_stops + 1)

                # C2 + P4: /undo calls undo/preview and shows ConfirmModal before /undo
                before_undos = sum(1 for p, _ in backend.calls if p.endswith("/undo"))
                app.composer.set_text("/undo")
                await pilot.press("enter")
                for _ in range(20):
                    if isinstance(app.screen, ConfirmModal):
                        break
                    await pilot.pause(0.05)
                self.assertIsInstance(app.screen, ConfirmModal)
                self.assertTrue(any(p.endswith("/undo/preview") for p, _ in backend.calls))
                self.assertEqual(sum(1 for p, _ in backend.calls if p.endswith("/undo")), before_undos)
                await pilot.click("#confirm-ok")
                for _ in range(20):
                    if sum(1 for p, _ in backend.calls if p.endswith("/undo")) > before_undos:
                        break
                    await pilot.pause(0.05)
                self.assertEqual(sum(1 for p, _ in backend.calls if p.endswith("/undo")), before_undos + 1)

                # C2 + P5: /recall shows ConfirmModal and restores draft text into composer on confirm
                app.composer.set_text("/recall")
                await pilot.press("enter")
                for _ in range(20):
                    if isinstance(app.screen, ConfirmModal):
                        break
                    await pilot.pause(0.05)
                self.assertIsInstance(app.screen, ConfirmModal)
                await pilot.click("#confirm-ok")
                for _ in range(20):
                    if app.composer.prompt.text == "原消息草稿内容":
                        break
                    await pilot.pause(0.05)
                self.assertEqual(app.composer.prompt.text, "原消息草稿内容")

                # C2: /wrapup shows ConfirmModal before executing
                before_wrap = sum(1 for p, _ in backend.calls if p.endswith("/wrapup"))
                app.composer.set_text("/wrapup")
                await pilot.press("enter")
                for _ in range(20):
                    if isinstance(app.screen, ConfirmModal):
                        break
                    await pilot.pause(0.05)
                self.assertIsInstance(app.screen, ConfirmModal)
                self.assertEqual(sum(1 for p, _ in backend.calls if p.endswith("/wrapup")), before_wrap)
                await pilot.press("escape")
                await pilot.pause(0.05)
                self.assertEqual(sum(1 for p, _ in backend.calls if p.endswith("/wrapup")), before_wrap)

                # C3: narrow expanded details pane uses wider dynamic wrap width than hardcoded 35
                await pilot.resize_terminal(88, 30)
                app.set_details(True)
                await pilot.pause(0.05)
                self.assertGreater(app._details_wrap_width(), 50)

        asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
