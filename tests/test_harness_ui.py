"""Regression tests for M2/M3 Harness UI: layout hooks, theme/lang, target-aware model chip, slash skills, and extension rules."""
from pathlib import Path
import shutil
import subprocess
import unittest

from frontend_sources import feature_source

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node is required for frontend UI unit tests')
class HarnessUiTests(unittest.TestCase):
    def run_node(self, script):
        locale = "Object.defineProperty(globalThis, 'navigator', {value: {language: 'zh-CN'}});\n"
        result = subprocess.run(['node', '-e', locale + script], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_index_html_has_harness_ui_mounts(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        for marker in (
            'href="/static/harness-ui.css"',
            'href="/static/guide-center.css"',
            'type="module" src="/static/app/main.js"',
            'id="openSettingsBtn"',
            'id="sideToggleBtn"',
            'id="sideTabs"',
            'data-side-tab="agents"',
            'data-side-tab="board"',
            'data-side-tab="output"',
            'id="sideAgentsPane"',
            'id="composerBar"',
            'id="composerModeBtn"',
            'id="composerModelBtn"',
            'id="composerExtBtn"',
            'id="composerPopover"',
            'id="slashMenu"',
            'class="sr-file-input"',
        ):
            self.assertIn(marker, html, f'Missing marker {marker} in index.html')
        self.assertNotIn('id="toolBox"', html)
        self.assertNotIn('id="roomSummary"', html)
        self.assertNotIn('id="roomMemberFaces"', html)
        self.assertNotIn('id="sessionBrief"', html)
        # Guide/Tutorial entry must stay strictly inside Settings, not added to main toolbar/sidebar
        self.assertNotIn('id="openGuideBtn"', html)
        self.assertNotIn('id="guideBtn"', html)
        for marker in ('id="navSessionsButton"', 'id="navContactsButton"', 'id="navSessions"', 'id="contactsSection"'):
            self.assertIn(marker, html, f'Missing sidebar marker {marker} in index.html')
        studio_css = (ROOT / 'static' / 'studio.css').read_text(encoding='utf-8')
        self.assertNotIn('.chat-toolbar .room-heading,.chat-toolbar #wd{display:none}', studio_css)
        self.assertIn('.nav-switch{', studio_css)
        for marker in ('id="accountBtn"', 'id="accountMenu"', 'class="composer-box"'):
            self.assertIn(marker, html, f'Missing gui2 marker {marker} in index.html')
        account_menu = html[html.index('id="accountMenu"'):html.index('id="navResizer"')]
        for marker in ('id="openSettingsBtn"', 'id="updateApp"', 'id="quitApp"'):
            self.assertIn(marker, account_menu, f'{marker} must live inside the account menu')
        composer_box = html[html.index('class="composer-box"'):html.index('class="composer-meta"')]
        for marker in ('id="ta"', 'id="send"', 'id="composerModelBtn"', 'id="clip"'):
            self.assertIn(marker, composer_box, f'{marker} must live inside the composer box')
        self.assertNotIn('data-inline-tools', feature_source('harness-ui.js'))


    def test_any_specific_settings_controls_are_present(self):
        harness = feature_source('harness-ui.js')
        for marker in (
            'id="appGuardIdleMinutes"', 'id="appClaimDefaultMinutes"', 'id="appClaimMaxMinutes"',
            'id="appNonGitPolicy"', 'id="appInviteExpiryDays"', 'id="appInviteDefaultPost"',
            'id="appInviteDefaultTrigger"', 'id="privacyExportData"', 'id="privacyTrashDays"',
            'id="privacyResetHostSettings"', 'file_guard_auto_idle_minutes', 'non_git_work_policy',
            'trash_retention_days',
        ):
            self.assertIn(marker, harness)
        connections = feature_source('connections.js')
        self.assertIn('id="connGuestDays"', connections)
        self.assertIn('data.defaults', connections)

    def test_slash_commands_render_before_tools_and_escape_cancels_refresh(self):
        self.run_node(r'''
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const src=require('./tests/frontend_sources.cjs')('harness-ui.js');
const events={};
const input={value:'/',selectionStart:1,addEventListener(k,f){events[k]=f}};
const menu={hidden:true,innerHTML:'',addEventListener(){}};
let requests=0, finish;
const ctx=vm.createContext({esc:String, RID:'room', S:{meeting:'room',participants:['codex'],ais:{codex:{}}}, CONTACTS:[],
  feed:{querySelectorAll:()=>[]},
  document:{documentElement:{dataset:{}},getElementById:id=>({ta:input,slashMenu:menu}[id]),
    querySelector:()=>null,querySelectorAll:()=>[],addEventListener(k,f){events['document:'+k]=f}},
  api:()=>'/tools', fetch:()=>{requests++;return new Promise(resolve=>{finish=resolve})}});
vm.runInContext(src,ctx);
events.input({});
assert.equal(menu.hidden,false);
assert.match(menu.innerHTML,/\/compact/);
assert.equal(requests,1);
input.value='/mo';input.selectionStart=3;
events.input({});
assert.match(menu.innerHTML,/\/model/);
assert.equal(requests,1);
events['document:keydown']({key:'Escape'});
finish({ok:true,json:async()=>({skills:[]})});
setImmediate(()=>assert.equal(menu.hidden,true));
''')

    def test_agent_settings_fold_unconfigured_presets(self):
        self.run_node(r'''
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const settings=fs.readFileSync('static/agent-settings.js','utf8');
const harness=require('./tests/frontend_sources.cjs')('harness-ui.js');
const contacts=[
  {id:'codex',driver:'codex',enabled:true},
  {id:'uninstalled',driver:'cli',enabled:false},
  {id:'desktop',driver:'external',enabled:true},
  {id:'paired',driver:'external',enabled:true},
  {id:'manual',driver:'cli',enabled:false,user:true},
  {id:'configured',driver:'cli',enabled:false,configured:true},
  {id:'alice',kind:'user',driver:'external',enabled:true}
];
const ctx=vm.createContext({CONTACTS:contacts,agCat:{connections:{paired:{has_key:true}}},esc:String});
vm.runInContext(settings.slice(settings.indexOf('function groupAgentSettings'),settings.indexOf('async function openAgentManager')),ctx);
vm.runInContext(harness.slice(harness.indexOf('function renderAgentsTab'),harness.indexOf('function renderExtensionsContent')),ctx);
const html=ctx.renderAgentsTab(), [visible,folded]=html.split('<details');
for(const id of ['codex','paired','manual','configured'])assert.ok(visible.includes('data-settings-agent="'+id+'"'));
for(const id of ['uninstalled','desktop']){
  assert.ok(!visible.includes('data-settings-agent="'+id+'"'));
  assert.ok(folded.includes('data-settings-agent="'+id+'"'));
}
assert.ok(!html.includes('@alice'));
''')

    def test_codex_cli_plus_antigravity_desktop_model_chip_and_slash_skills(self):
        self.run_node(r'''
const assert = require('assert/strict');
const h = require('./static/harness-ui.js').default;

const state = {
  meeting: 'm1',
  mode: 'discuss',
  participants: ['codex', 'antigravity'],
  agents: [
    { id: 'codex', label: 'Codex', kind: 'ai' },
    { id: 'antigravity', label: 'Antigravity', kind: 'ai' },
  ],
  execution: {
    codex: { endpoint: 'cli' },
    antigravity: { endpoint: 'desktop' },
  },
  ais: {
    codex: {
      model: { label: 'gpt-5.4 · high', model: 'gpt-5.4', effort: 'high', apply_status: 'pending' },
    },
    antigravity: {
      model: { apply_status: 'read_only', model_supported: false, observed: { model: 'gemini-3-pro' } },
    },
  },
};

// 1. Broadcast (no @) shows Models (2)
const broadcast = h.buildModelChipState('hello team', state, state.agents);
assert.equal(broadcast.readonly, false);
assert.equal(broadcast.pending, true);
assert.match(broadcast.label, /2/);

// 2. Explicit @codex shows Codex model + pending state
const toCodex = h.buildModelChipState('@codex please check', state, state.agents);
assert.equal(toCodex.readonly, false);
assert.equal(toCodex.pending, true);
assert.equal(toCodex.label, 'Codex · gpt-5.4 · high');

// Multi-@ mentions are preserved; clicking a quick chip appends or toggles without wiping earlier @mentions.
assert.equal(h.composerMention('请检查', state, 'codex').text, '@codex 请检查');
assert.equal(h.composerMention('@codex 请检查', state, 'codex').text, '请检查');
assert.equal(h.composerMention('@codex 请检查', state, 'antigravity').text, '@codex @antigravity 请检查');
assert.equal(h.composerMention('@codex @antigravity 请检查', state, 'codex').text, '@antigravity 请检查');
assert.equal(h.composerMention('@codex @antigravity 请检查', state).text, '@codex @antigravity 请检查');
assert.deepEqual(h.composerMention('@codex @antigravity 请检查', state).mentions, ['codex', 'antigravity']);
assert.equal(h.resolveComposerTarget('@codex @antigravity 请检查', state).mode, 'multi');
assert.deepEqual(h.resolveComposerTarget('@codex @antigravity 请检查', state).aiIds, ['codex', 'antigravity']);
assert.equal(h.resolveComposerTarget('@codex @antigravity 请检查', state).explicit, true);
assert.deepEqual(h.resolveComposerTarget('@用户 请检查', state).aiIds, []);

// 3. Explicit @antigravity (desktop) shows read-only reported model
const toAgy = h.buildModelChipState('@antigravity review this', state, state.agents);
assert.equal(toAgy.readonly, true);
assert.equal(toAgy.label, 'Antigravity · gemini-3-pro');

// 4. Desktop with no reported model falls back to "由桌面端管理"
const stateNoObs = JSON.parse(JSON.stringify(state));
stateNoObs.ais.antigravity.model.observed = null;
const toAgyUnknown = h.buildModelChipState('@antigravity hi', stateNoObs, state.agents);
assert.equal(toAgyUnknown.readonly, true);
assert.match(toAgyUnknown.label, /由桌面端管理/);

// 5. Slash skills: @codex /deb -> lists Codex enabled skills only
const toolsByAi = {
  codex: {
    skills: [
      { name: 'systematic-debugging', desc: 'debug root cause', on: true },
      { name: 'disabled-skill', desc: 'off', on: false },
    ],
  },
};
const codexSlash = h.filterSlashSkills('@codex /deb', 11, state, toolsByAi, state.agents);
assert.equal(codexSlash.desktopOnly, false);
assert.equal(codexSlash.items.length, 1);
assert.equal(codexSlash.items[0].name, 'systematic-debugging');

// 6. Slash skills: @antigravity / -> desktop notice, no fake skills
const agySlash = h.filterSlashSkills('@antigravity /', 14, state, toolsByAi, state.agents);
assert.equal(agySlash.desktopOnly, true);
assert.equal(agySlash.items.length, 0);
assert.match(agySlash.notice, /原桌面软件管理技能/);

// 7. Slash skills: broadcast / -> lists codex skill + desktop note; selecting prepends @codex
const broadcastSlash = h.filterSlashSkills('/sys', 4, state, toolsByAi, state.agents);
assert.equal(broadcastSlash.items.length, 1);
assert.deepEqual(broadcastSlash.items[0].agentIds, ['codex']);
assert.match(broadcastSlash.notice, /Antigravity/);
const picked = h.applySlashSelection('/sys', broadcastSlash.slash, broadcastSlash.items[0], broadcastSlash.target);
assert.equal(picked.text, '@codex /systematic-debugging ');
assert.deepEqual(picked.recipientIds, ['codex']);

// 8. Explicit recipient is preserved when selecting a skill
const explicitPicked = h.applySlashSelection('@codex /deb', codexSlash.slash, codexSlash.items[0], codexSlash.target);
assert.equal(explicitPicked.text, '@codex /systematic-debugging ');
assert.deepEqual(explicitPicked.recipientIds, ['codex']);

// 9. Work mode with codex work:false flags blockedWorkTargets
const workState = Object.assign({}, state, {
  mode: 'work',
  permissions: { codex: { work: false }, antigravity: { work: true } },
});
assert.deepEqual(h.blockedWorkTargets(workState, h.resolveComposerTarget('@codex hi', workState)), ['codex']);
assert.deepEqual(h.blockedWorkTargets(workState, h.resolveComposerTarget('@antigravity hi', workState)), []);

// 10. Full Harness slash commands & clean skill grouping
const cmdAll = h.filterSlashCommands('/', 1, state, state.agents);
const names = cmdAll.items.map(i => i.name);
for (const expected of [
  'compact', 'skills', 'mode', 'model', 'stop', 'debate', 'debate-finish',
  'wrapup', 'new', 'resume', 'agents', 'scan', 'connect', 'invite',
  'handoff', 'return', 'project', 'announce', 'todo', 'done', 'status',
  'undo', 'rename', 'help', 'quit',
]) {
  assert.ok(names.includes(expected), 'Missing slash command: ' + expected);
}
const cmdComp = h.filterSlashCommands('/com', 4, state, state.agents);
assert.deepEqual(cmdComp.items.map(i => i.name), ['compact']);
assert.equal(h.parseComposerSlashCommand('/compact', state).command, 'compact');
assert.deepEqual(h.parseComposerSlashCommand('@codex /compact', state).targetIds, ['codex']);
assert.deepEqual(h.parseComposerSlashCommand('/compact codex', state).targetIds, ['codex']);
assert.deepEqual(h.parseComposerSlashCommand('/skills codex', state).targetIds, ['codex']);
assert.equal(h.parseComposerSlashCommand('/mode work', state).argText, 'work');
assert.equal(h.parseComposerSlashCommand('/todo Fix login', state).argText, 'Fix login');
assert.equal(h.parseComposerSlashCommand('/done #12', state).argText, '#12');
assert.equal(h.parseComposerSlashCommand('//escaped text', state), null);
assert.equal(h.parseComposerSlashCommand('/systematic-debugging check', state), null);

// Single-agent skill owner avoids repeating [Codex] on every row; multi-agent preserves per-row badges
const singleModel = h.buildSlashMenuModel('/', 1, state, toolsByAi, state.agents);
assert.equal(singleModel.showPerSkillOwnerTags, false);
assert.equal(singleModel.singleSkillOwnerLabel, 'Codex');
const multiTools = Object.assign({}, toolsByAi, {
  antigravity: { skills: [{ name: 'ui-review', desc: 'check ui', on: true }] },
});
const multiState = Object.assign({}, state, {
  execution: { codex: { endpoint: 'cli' }, antigravity: { endpoint: 'cli' } },
  ais: Object.assign({}, state.ais, { antigravity: { model: { apply_status: 'applied', model_supported: true } } }),
});
const multiModel = h.buildSlashMenuModel('/', 1, multiState, multiTools, multiState.agents);
assert.equal(multiModel.showPerSkillOwnerTags, true);
assert.equal(multiModel.singleSkillOwnerLabel, '');
''')

    def test_extensions_badges_tristate_and_import_validation(self):
        self.run_node(r'''
const assert = require('assert/strict');
const h = require('./static/harness-ui.js').default;

// default_on omitted => unknown (no default on/off badge)
const unknown = h.classifyExtensionBadges({ id: 'a', scope: 'user' });
assert.equal(unknown.some(b => /默认/.test(b.label)), false);

// default_on === false => 默认关闭
const off = h.classifyExtensionBadges({ id: 'b', scope: 'project', default_on: false });
assert.ok(off.some(b => b.label === '默认关闭'));
assert.ok(off.some(b => b.label === '项目'));

// host_managed => 由原软件管理
const host = h.classifyExtensionBadges({ id: 'c', scope: 'host', tags: ['host_managed'], default_on: false });
assert.ok(host.some(b => b.label === '由原软件管理'));
assert.equal(host.some(b => b.label === '默认关闭'), false);

// user scope omits project_id
const userImp = h.validateImportPayload({ agent_id: 'codex', scope: 'user', project_id: 'p1', source_path: 'D:\\skills\\demo' });
assert.equal(userImp.ok, true);
assert.equal('project_id' in userImp.payload, false);

// project scope requires project_id
const badProj = h.validateImportPayload({ agent_id: 'codex', scope: 'project', project_id: '', source_path: 'D:\\skills\\demo' });
assert.equal(badProj.ok, false);
const okProj = h.validateImportPayload({ agent_id: 'codex', scope: 'project', project_id: 'p1', source_path: 'D:\\skills\\demo' });
assert.equal(okProj.ok, true);
assert.equal(okProj.payload.project_id, 'p1');
''')

    def test_theme_and_language_resolution(self):
        self.run_node(r'''
const assert = require('assert/strict');
const h = require('./static/harness-ui.js').default;
assert.equal(h.applyTheme('dark'), 'dark');
assert.equal(h.applyTheme('light'), 'light');
assert.equal(h.applyTheme('system'), 'system');
assert.equal(h.resolveLang('en'), 'en');
assert.equal(h.resolveLang('zh-CN'), 'zh-CN');
''')

    def test_native_permission_update_notice_and_work_mode_warning(self):
        import os, sys, tempfile

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ROUNDTABLE_LOG_DIR=tmp)
            script = r'''
import os, tempfile
from unittest.mock import patch
from bridge import room as R

with tempfile.TemporaryDirectory() as wd:
    with patch('bridge.agents.prewarm'):
        r = R.rooms.create('codex perm sync', '', wd, participants=['codex'])
    r.meta['codex_session'] = 'thread-1'
    r.meta.setdefault('permissions', {})['codex'] = {
        'read': True, 'post': True, 'trigger': True, 'board': False, 'files': False, 'work': False,
    }
    r.meta['instruction_seen'] = {'codex': r.instruction_signature('codex', 'discuss')}
    previous_messages = list(r.messages)
    ok, msg = r.set_mode('work')
    assert ok, msg
    assert r.messages == previous_messages
    assert r.member_mode('codex') == 'discuss'

    ok, msg = r.set_members(['codex'], {'codex': {'work': True}})
    assert ok, msg
    assert r.messages[-1]['text'] == '已允许干活：codex'
    r.add_message('你', '@codex 开始改代码')
    prompt, _, _, _ = r.build_prompt('codex', r.member_mode('codex'))
    assert '【AnY 模式与权限已更新】' in prompt, prompt
    assert '"work": true' in prompt, prompt
    assert '干活模式' in prompt, prompt
'''
            result = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_settings_onboarding_and_verification_tracker(self):
        self.run_node(r'''
const assert = require('assert/strict');
const h = require('./static/harness-ui.js').default;

// Without a session, the guide can show connection steps but cannot send a test.
assert.deepEqual(h.buildOnboardingState(null, []).roomAiIds, []);

// A session with no AI can add enabled AI contacts.
const contacts = [
  { id: 'codex', label: 'Codex', kind: 'ai', enabled: true, color: '#10a37f', letter: 'C' },
  { id: 'claude', label: 'Claude', kind: 'ai', enabled: true, color: '#d97706', letter: 'L' },
  { id: 'disabled_ai', label: 'Disabled', kind: 'ai', enabled: false },
  { id: 'alice', label: 'Alice', kind: 'user', enabled: true },
];
const noAiState = { meeting: 'm1', participants: [], ais: {}, agents: contacts };
const step1 = h.buildOnboardingState(noAiState, contacts);
assert.deepEqual(step1.roomAiIds, []);
assert.deepEqual(step1.availableContactAis.map(a => a.id), ['codex', 'claude']);

// A session with AI contacts can send a test from the guide.
const twoAiState = {
  meeting: 'm1',
  participants: ['codex', 'claude'],
  ais: { codex: { busy: false }, claude: { busy: false } },
  agents: contacts,
};
const step2 = h.buildOnboardingState(twoAiState, contacts);
assert.deepEqual(step2.roomAiIds, ['codex', 'claude']);
assert.ok(step2.testPrompt.length > 0);

// Verification tracker transitions: waiting -> running -> replied -> failed -> dismissed / room switch
const tracker = { roomId: 'm1', baselineMaxId: 10, targetAiIds: ['codex', 'claude'], dismissed: false };
const vWait = h.buildVerificationTrackerState(twoAiState, [], [], tracker);
assert.equal(vWait.active, true);
assert.equal(vWait.allReplied, false);
assert.deepEqual(vWait.items.map(i => i.status), ['waiting', 'waiting']);

const vRun = h.buildVerificationTrackerState(
  twoAiState,
  [{ id: 11, speaker: '你', text: 'test' }, { id: 12, speaker: 'codex', text: '已就绪' }],
  ['claude'],
  tracker
);
assert.equal(vRun.repliedCount, 1);
assert.equal(vRun.totalCount, 2);
assert.equal(vRun.allReplied, false);
assert.deepEqual(vRun.items.map(i => i.status), ['replied', 'running']);

const vDone = h.buildVerificationTrackerState(
  twoAiState,
  [{ id: 12, speaker: 'codex', text: 'ok' }, { id: 13, speaker: 'claude', text: 'ok' }],
  [],
  tracker
);
assert.equal(vDone.allReplied, true);
assert.equal(vDone.repliedCount, 2);

const failedState = {
  meeting: 'm1',
  participants: ['codex', 'claude'],
  ais: { codex: { busy: false }, claude: { busy: false, last_error: 'CLI exited 1' } },
  agents: contacts,
};
const vFail = h.buildVerificationTrackerState(failedState, [{ id: 12, speaker: 'codex', text: 'ok' }], [], tracker);
assert.deepEqual(vFail.items.map(i => i.status), ['replied', 'failed']);
assert.equal(vFail.items[1].detail, 'CLI exited 1');

const firstTest = { ...tracker, baselineMaxId: -1, prompt: 'test' };
const exact = h.buildVerificationTrackerState(twoAiState, [
  { id: 0, speaker: '你', text: 'test' },
  { id: 1, speaker: 'codex', text: 'unrelated', source_message: 99 },
  { id: 2, speaker: '系统', text: 'timed out', failure: { ai: 'codex' }, source_message: 0 },
  { id: 3, speaker: 'claude', text: 'ok', source_message: 0 },
], [], firstTest);
assert.deepEqual(exact.items.map(i => i.status), ['failed', 'replied']);
assert.equal(exact.items[0].detail, 'timed out');

assert.equal(h.buildVerificationTrackerState(twoAiState, [], [], { ...tracker, dismissed: true }).active, false);
assert.equal(h.buildVerificationTrackerState({ ...twoAiState, meeting: 'm2' }, [], [], tracker).active, false);

// 6. Empty rooms and the no-room initial state stay visually clean: no onboarding,
// greeting card, logo, or create-session CTA is injected into the transcript or composer.
const indexHtml = require('fs').readFileSync('index.html', 'utf8');
assert.doesNotMatch(indexHtml, /<div id="greet"|id="greetGuide"|id="greetNew"/);
const harnessSrc = require('./tests/frontend_sources.cjs')('harness-ui.js');
assert.ok(!/syncEmptyRoomOnboarding\s*\(\)/.test(harnessSrc), 'empty rooms must not auto-render onboarding');
assert.doesNotMatch(harnessSrc, /function syncEmptyGreetGuide\(/);
assert.doesNotMatch(harnessSrc, /data-greet-starter|data-greet-action="tutorial"|data-greet-action="send-test"/);
assert.match(harnessSrc, /updateApprovalCountdowns/);
assert.doesNotMatch(harnessSrc, /window\.confirm\(/);
assert.match(harnessSrc, /\['tutorial',\s*t\('settings\.tutorial'\)\]/);  // 使用教学为设置内独立常驻标签页
assert.doesNotMatch(harnessSrc, /if\s*\(tab\s*===\s*'tutorial'\)\s*tab\s*=\s*'about'/);
assert.doesNotMatch(harnessSrc, /aboutTutorialMount/);
assert.match(harnessSrc, /id="guideCenterMount"/);
assert.match(harnessSrc, /setModalBeforeClose\([\s\S]{0,40}cleanupGuideInstance/);
assert.match(harnessSrc, /name:\s*'guide'/);
assert.doesNotMatch(harnessSrc, /'默认模型'|'跟随接入设置'|'由 Agent 决定'/);
assert.match(harnessSrc, /activeModelId|data-pop-refresh/);  // 直接显示具体模型与强度，并提供索引刷新入口
assert.match(harnessSrc, /function updateSlashMenu\(\)/);
assert.doesNotMatch(harnessSrc, /async function updateSlashMenu\(\)/);
assert.match(harnessSrc, /function prewarmRoomTools\(\)/);
assert.match(harnessSrc, /\['behavior', '协作约定'\]/);
assert.match(harnessSrc, /\['notifications', '通知'\]/);
assert.match(harnessSrc, /\['privacy', '数据与存储'\]/);
assert.match(harnessSrc, /\['execution', '执行与安全'\]/);
assert.match(harnessSrc, /\['desktop', '桌面应用'\]/);
assert.match(harnessSrc, /function renderAppSettingsTab\(/);
assert.match(harnessSrc, /function bindNotificationSettings\(/);
assert.match(harnessSrc, /applyInterfacePrefs\(\)/);
assert.match(harnessSrc, /notifyApprovals/);

assert.match(harnessSrc, /prewarmRoomTools\(\);/);
assert.match(harnessSrc, /function moveSlashSelection\(step\)/);

// 8. UX Audit Regression Guards: sync lang boot, offline @mention, localized endpoints, notifications help demo
const themeStartSrc = require('fs').readFileSync('static/theme-start.js', 'utf8');
const tsVm = require('vm');
const tsDocEl = { dataset: {}, lang: 'zh-CN' };
const tsWin = {};
tsVm.runInNewContext(themeStartSrc, {
  window: tsWin,
  document: { documentElement: tsDocEl, querySelector: () => null, querySelectorAll: () => [] },
  localStorage: { getItem: k => (k === 'any_lang' ? 'en' : null) },
  navigator: { language: 'zh-CN' },
});
assert.equal(tsDocEl.lang, 'en');
assert.equal(tsWin.anyTr('复制', 'Copy'), 'Copy');

const offlineMentionState = {
  participants: ['opencode', 'workbuddy_ai'],
  agents: [
    { id: 'opencode', label: 'OpenCode', kind: 'ai', enabled: true },
    { id: 'workbuddy_ai', label: 'WorkBuddy AI', kind: 'ai', enabled: true },
  ],
  ais: { opencode: {}, workbuddy_ai: {} },
  members: { workbuddy_ai: { transport: 'desktop', automatic: false } },
  execution: { opencode: { online: true, label: 'CLI 直连' }, workbuddy_ai: { online: false, label: '外部成员' } },
  running: [],
};
const mItems = h.buildMentionItems('', offlineMentionState, offlineMentionState.agents);
const wbItem = mItems.find(i => i.id === 'workbuddy_ai');
assert.ok(wbItem && wbItem.offline === true && /已断联|Offline/.test(wbItem.status), 'offline agent must not show Online in @ mention');
assert.ok(mItems.some(i => i.id === '用户' || i.id === 'user'), '@ mention list must include human user option');
assert.doesNotMatch(harnessSrc, /'notifications':[\s\S]{0,220}module:\s*'safety'/);

// 7. Header roster context-ring pill model & no-modal click contract
const idlePill = h.buildHeaderRosterPillModel(
  'codex',
  { label: 'Codex', color: '#10a37f', enabled: true },
  { model: { label: 'gpt-6.1-sol · medium' }, ctx: { used: 50000, window: 200000, time: '12:00' } },
  { transport: 'local', automatic: true },
  { label: 'CLI 直连' },
  new Set()
);
assert.equal(idlePill.status, 'idle');
assert.equal(idlePill.statusText, '空闲');
assert.equal(idlePill.ctxPct, 25);
assert.ok(idlePill.dashOffset > 0 && idlePill.dashOffset < 44);

const fullWorkingPill = h.buildHeaderRosterPillModel(
  'claude',
  { label: 'Claude', color: '#d97706', enabled: true },
  { busy: true, ctx: { used: 200000, window: 200000 } },
  { transport: 'local', automatic: true },
  { label: 'CLI 直连' },
  new Set(['claude'])
);
assert.equal(fullWorkingPill.status, 'working');
assert.equal(fullWorkingPill.statusText, '工作中');
assert.equal(fullWorkingPill.ctxPct, 100);
assert.equal(fullWorkingPill.dashOffset, 0);  // Full 100% closes the context ring completely

const offlinePill = h.buildHeaderRosterPillModel(
  'ext',
  { label: 'Ext', color: '#888', enabled: true },
  { ctx: { ratio: 0.42, time: '12:05' } },
  { transport: 'member', automatic: false },
  { online: false, label: '成员连接端 · 离线' },
  new Set()
);
assert.equal(offlinePill.status, 'disconnected');
assert.equal(offlinePill.statusText, '已断联');
assert.equal(offlinePill.ctxPct, 42);

// Header roster pill clicks must never open the config modal (openAi); they use #headerRosterPopover.
assert.match(harnessSrc, /headerRosterPopover/);
const headerBlockStart = harnessSrc.indexOf('function syncHeaderRosterPills()');
const headerBlockEnd = harnessSrc.indexOf('function closeComposerPopover(', headerBlockStart);
assert.ok(headerBlockStart > 0 && headerBlockEnd > headerBlockStart);
assert.doesNotMatch(harnessSrc.slice(headerBlockStart, headerBlockEnd), /openAi\(/);

// 8. Sidebar project count right alignment, refined tutorial override, and device TTL dropdown
const harnessCss = require('./tests/frontend_sources.cjs')('harness-ui.css');
assert.match(harnessCss, /\.project-head \.project-count/);
assert.match(harnessCss, /#mbox:has\(#appSettingsModal\[data-active-tab="tutorial"\]\)/);
assert.match(harnessCss, /#mbox label\.contact-pick/);
const connSrc = require('./tests/frontend_sources.cjs')('connections.js');
assert.match(connSrc, /id="devCfgTtl"/);
assert.match(connSrc, /ttl_seconds/);

// 9. Sidebar project & room filtering (Desktop applyRoomFilters + DOM hooks)
assert.match(indexHtml, /id="roomFilterBtn"/);
assert.match(indexHtml, /id="roomFilterPanel"/);
assert.match(indexHtml, /id="roomFilterBar"/);
const wsSrc = require('fs').readFileSync('static/workspace.js', 'utf8');
const fStart = wsSrc.indexOf('const DEFAULT_ROOM_FILTERS=');
const fEnd = wsSrc.indexOf('function renderRoomFilterUi(', fStart);
assert.ok(fStart > 0 && fEnd > fStart);
const vm = require('vm');
const fCtx = vm.createContext({ globalThis: {} });
vm.runInContext(wsSrc.slice(fStart, fEnd), fCtx);
const applyRoomFilters = fCtx.globalThis.applyRoomFilters;
const sampleProjects = [
  { id: 'p-any', name: 'AnY', workdir: 'd:/AnY' },
  { id: 'p-uoi', name: 'uoiun', workdir: 'd:/uoiun' },
];
const sampleRooms = [
  { id: 'r1', title: '设备管理', project: 'p-any', mode: 'work', running: ['codex'], participants: ['codex', 'claude'], last_time: '2026-12-08 20:00:00' },
  { id: 'r2', title: '界面设计', project: 'p-any', mode: 'discuss', running: [], participants: ['claude'], last_time: '2026-12-08 21:00:00' },
  { id: 'r3', title: 'T区优化', project: 'p-uoi', mode: 'discuss', running: [], participants: ['antigravity'], archived: true, last_time: '2026-12-07 10:00:00' },
  { id: 'r4', title: '临时讨论', project: '', standalone: true, mode: 'discuss', running: [], participants: ['codex'], last_time: '2026-12-08 19:00:00' },
];
const resRunning = applyRoomFilters(sampleRooms, sampleProjects, { status: 'running' }, {});
assert.equal(resRunning.totalRooms, 1);
assert.equal(resRunning.projectGroups.length, 1);
assert.equal(resRunning.projectGroups[0].rooms[0].id, 'r1');

const resArchived = applyRoomFilters(sampleRooms, sampleProjects, { status: 'archived' }, {});
assert.equal(resArchived.totalRooms, 1);
assert.equal(resArchived.projectGroups[0].project.id, 'p-uoi');
assert.equal(resArchived.projectGroups[0].rooms[0].id, 'r3');

const resStandalone = applyRoomFilters(sampleRooms, sampleProjects, { scope: 'standalone' }, {});
assert.equal(resStandalone.standaloneRooms.map(r => r.id).join(','), 'r4');
assert.equal(resStandalone.projectGroups.length, 0);

const resAgent = applyRoomFilters(sampleRooms, sampleProjects, { agent: 'claude' }, {});
assert.equal(resAgent.projectGroups[0].rooms.map(r => r.id).join(','), 'r1,r2');

const resRecent = applyRoomFilters(sampleRooms, sampleProjects, { project: 'p-any', sort: 'recent' }, {});
assert.equal(resRecent.projectGroups[0].rooms.map(r => r.id).join(','), 'r2,r1');

const resPinned = applyRoomFilters(sampleRooms, sampleProjects, { status: 'pinned' }, { pinned: new Set(['r4']) });
assert.equal(resPinned.totalRooms, 1);
assert.equal(resPinned.standaloneRooms[0].id, 'r4');

// 10. Context window provenance badges (reference / custom / unknown) + Dual-column Harness hub grouping & dedupe
const refPill = h.buildHeaderRosterPillModel(
  'antigravity',
  { id: 'antigravity', label: 'Antigravity', color: '#3b82f6', enabled: true },
  { ctx: { used: 22000, window: 1000000, window_source: 'reference', time: '12:00:00' }, model: { label: 'Gemini 4 Neon · high' } },
  null,
  { label: 'CLI 直连' },
  new Set()
);
assert.equal(refPill.ctxPct, 2);
assert.match(refPill.ctxDetail, /参考上限/);
assert.equal(refPill.ctxUnknownWindow, false);

const customPill = h.buildHeaderRosterPillModel(
  'antigravity',
  { id: 'antigravity', label: 'Antigravity', color: '#3b82f6', enabled: true },
  { ctx: { used: 100000, window: 500000, window_source: 'custom', time: '12:01:00' }, model: { label: 'Custom' } },
  null,
  { label: 'CLI 直连' },
  new Set()
);
assert.equal(customPill.ctxPct, 20);
assert.match(customPill.ctxDetail, /自定义上限/);

const unknownPill = h.buildHeaderRosterPillModel(
  'customcli',
  { id: 'customcli', label: 'Custom', color: '#666', enabled: true },
  { ctx: { used: 18000, window: null, time: '12:02:00' }, model: { label: 'mystery-1' } },
  null,
  { label: 'CLI 直连' },
  new Set()
);
assert.equal(unknownPill.ctxUnknownWindow, true);
assert.match(unknownPill.ctxDetail, /上限未知/);

// Dual-column Harness hub split & Qoder CLI exe deduplication
const connCtx = vm.createContext({
  URL, uiIcon: () => '', esc: s => String(s ?? ''),
  document: { querySelector: () => null, body: { classList: { remove() {} } }, getElementById: () => null },
  location: { origin: 'http://127.0.0.1:8765' },
  CONTACTS: [], agCat: {}, ROOMS: [], PROJECTS: [],
});
vm.runInContext(connSrc, connCtx);
const cols = connCtx.splitDiscoveryColumns([
  { id: 'claude', label: 'Claude Code / Desktop', cli_label: 'Claude Code', desktop_label: 'Claude Desktop', kind: 'both', has_desktop: true, has_cli: true, level: 'direct', via: 'claude', cli_via: 'claude', cli_connected: true, mcp_installed: true, exe: 'D:/npm/claude.cmd' },
  { id: 'qoder', label: 'Qoder', cli_label: 'Qoder CLI', desktop_label: 'Qoder', kind: 'both', has_desktop: true, has_cli: true, level: 'direct', via: 'cli', cli_via: 'cli', exe: 'C:/qoder/qodercli.exe' },
  { id: 'qodercli', label: 'Qoder CLI', kind: 'cli', has_cli: true, level: 'direct', via: 'cli', cli_via: 'cli', exe: 'C:/qoder/qodercli.exe' },
], { claude: { standby: true } });
assert.equal(cols.desktop.length, 2);
assert.equal(cols.desktop[0].item.id, 'claude');
assert.equal(cols.desktop[0].label, 'Claude Desktop');
assert.equal(cols.desktop[0].badgeText, '正在接听');
assert.equal(cols.cli.length, 2);
assert.equal(cols.cli.map(r => r.item.id).join(','), 'claude,qoder');
assert.equal(cols.cli[0].label, 'Claude Code');
assert.equal(cols.cli[1].label, 'Qoder CLI');
assert.equal(cols.cli[0].badgeText, '已验证');

// 11. Modal radio/checkbox inputs (e.g. Network mode cards) must not inherit full-width text-input box styles
const appCss = require('fs').readFileSync('static/app.css', 'utf8');
assert.match(appCss, /#mbox input:not\(\[type="checkbox"\]\):not\(\[type="radio"\]\)/);
assert.match(appCss, /#mbox input\[type="checkbox"\],#mbox input\[type="radio"\]\{[^}]*width:auto[^}]*padding:0[^}]*border:0/);
assert.match(harnessCss, /\.network-mode-card input\{[^}]*width:16px[^}]*flex:none/);
assert.match(harnessCss, /\.network-mode-card > span\{[^}]*flex:1/);
assert.match(harnessCss, /\.network-private-panel\[hidden\]\{display:none\}/);
const harnessJs = require('./tests/frontend_sources.cjs')('harness-ui.js');
assert.match(harnessJs, /name="networkScope"/);
assert.match(harnessJs, /name="networkPrivateKind"/);
assert.match(harnessJs, /私有网络 \/ 自建部署/);
assert.ok(!/自动优先使用 Tailscale/.test(harnessJs));
''')

    def test_cloud_relay_login_entry_oauth_ui_and_auth_return(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        nav_foot = html[html.index('class="nav-foot"'):html.index('id="navResizer"')]
        account_menu = html[html.index('id="accountMenu"'):html.index('id="navResizer"')]
        self.assertIn('id="navCloudLoginBtn"', nav_foot)
        self.assertIn('id="openCloudAccountBtn"', account_menu)
        settings_center = (ROOT / 'static' / 'app' / 'settings-center.js').read_text(encoding='utf-8')
        self.assertIn('cloud-relay-account-bar', settings_center)
        self.assertIn("openAppSettings('cloud')", settings_center)
        self.assertIn('any:cloud-account-changed', settings_center)

        self.run_node(r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const src = fs.readFileSync('static/cloud-account.js', 'utf8');

async function runScenario({ protocolEnabled, coldStart, failCapabilities = false }) {
  const calls = [];
  let authReturnCb = null;
  const navLoginBtn = { hidden: true, textContent: '' };
  const openCloudBtn = { hidden: true, textContent: '', querySelector: () => null };
  const accountName = { textContent: '本机用户', title: '' };
  const accountAvatar = { textContent: '本' };
  const dispatched = [];
  const doc = {
    getElementById: id => ({
      navCloudLoginBtn: navLoginBtn,
      openCloudAccountBtn: openCloudBtn,
      accountName,
      accountAvatar,
    }[id] || null),
    querySelector: () => null,
    createElement: () => ({}),
  };
  let signedIn = false;
  let pollCount = 0;
  const ctx = vm.createContext({
    document: doc,
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    setInterval: () => 1,
    clearInterval() {},
    setTimeout: () => 1,
    clearTimeout() {},
    Event: class Event { constructor(t) { this.type = t; } },
    CustomEvent: class CustomEvent { constructor(t, o) { this.type = t; this.detail = o?.detail; } },
    fetch: async (_url, opts) => {
      const body = JSON.parse(opts.body);
      calls.push(body);
      if (body.action === 'capabilities') {
        if (failCapabilities) return { json: async () => ({ error: 'cloud_unavailable' }) };
        return { json: async () => ({ enabled: true, email: true, oauth: ['google', 'azure', 'github'], consent_version: '2026-11-test', signed_in: signedIn }) };
      }
      if (body.action === 'oauth_start') {
        return { json: async () => ({ attempt: 'attempt_id_1234567890' }) };
      }
      if (body.action === 'oauth_poll') {
        pollCount += 1;
        signedIn = true;
        return { json: async () => ({ account: 'acc-1', signed_in: true }) };
      }
      if (body.action === 'session') {
        return { json: async () => (signedIn ? { account: 'acc-1', display_name: 'Alice', email: 'alice@example.test' } : { error: 'signed_out' }) };
      }
      return { json: async () => ({ ok: true }) };
    },
  });
  ctx.window = ctx;
  ctx.addEventListener = () => {};
  ctx.dispatchEvent = ev => dispatched.push(ev.type);
  ctx.anyDesktop = {
    kind: 'electron',
    getProtocolReturnEnabled: async () => protocolEnabled,
    onAuthReturn: cb => { authReturnCb = cb; return () => {}; },
  };
  vm.runInContext(src, ctx);
  ctx.anyCloudAccount.start({ read: () => 'light', apply() {} });
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  assert.equal(typeof ctx.anyCloudAccount.getStatus, 'function');
  if (!failCapabilities) {
    assert.equal(navLoginBtn.hidden, false);
    assert.equal(openCloudBtn.hidden, false);
  }

  if (coldStart) {
    assert.equal(typeof authReturnCb, 'function');
    await authReturnCb({ attempt: 'cold_attempt_12345678', status: 'ok' });
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));
    const poll = calls.find(c => c.action === 'oauth_poll');
    assert.ok(poll && poll.attempt === 'cold_attempt_12345678');
    assert.equal(navLoginBtn.hidden, true);
    assert.equal(accountName.textContent, 'Alice');
    assert.equal(accountAvatar.textContent, 'A');
    const st = ctx.anyCloudAccount.getStatus();
    assert.equal(st.signed_in, true);
    assert.equal(st.email, 'alice@example.test');
    assert.equal(st.display_name, 'Alice');
    assert.ok(dispatched.includes('any:cloud-account-changed'));
  } else {
    let providerClick = null;
    const checkbox = { checked: true, closest: () => null, focus() {} };
    const statusEl = { textContent: '' };
    const cancelBtn = { hidden: true, disabled: true, onclick: null };
    const emailFields = { disabled: false };
    const emailForm = { hidden: true, elements: { address: { value: '', focus() {}, reportValidity: () => true }, code: { value: '' } }, querySelector: () => ({ disabled: false, textContent: '', isConnected: true }), isConnected: true };
    const emailToggle = { setAttribute() {}, onclick: null };
    const providerBtn = { dataset: { oauthProvider: 'google' }, disabled: false, onclick: null, setAttribute() {}, classList: { toggle() {} } };
    const box = {
      querySelectorAll: sel => sel.includes('data-oauth-provider') ? [providerBtn] : [],
      querySelector: sel => sel === '[data-email-fields]' ? emailFields : sel === '[data-oauth-cancel]' ? cancelBtn : null,
    };
    const manageLogins = { onclick: null };
    let destination;
    ctx.openAppSettings = (...args) => { destination = args; };
    const logoutBtn = { onclick: null };
    const syncBox = { innerHTML: '', querySelector: () => ({ onclick: null }), insertAdjacentHTML() {} };
    const pane = {
      isConnected: true,
      innerHTML: '',
      closest: () => ({ classList: { contains: () => true } }),
      querySelector: sel => ({
        '[data-consent]': checkbox,
        '[role="status"]': statusEl,
        '[data-supabase-login]': box,
        '[data-email-form]': emailForm,
        '[data-email-toggle]': emailToggle,
        '[data-oauth-cancel]': cancelBtn,
        '[data-manage-logins]': manageLogins,
        '[data-logout]': logoutBtn,
        '[data-sync]': syncBox,
      }[sel] || null),
      querySelectorAll: sel => sel === '[data-oauth-provider]' ? [providerBtn] : [],
    };
    await ctx.anyCloudAccount.mount(pane);
    assert.match(pane.innerHTML, /cloud-oauth-btn/);
    assert.match(pane.innerHTML, /使用 Google 登录/);
    assert.match(pane.innerHTML, /使用 Microsoft 登录/);
    assert.match(pane.innerHTML, /使用 GitHub 登录/);
    providerClick = providerBtn.onclick;
    assert.equal(typeof providerClick, 'function');
    providerClick();
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));
    const startCall = calls.find(c => c.action === 'oauth_start');
    assert.ok(startCall);
    assert.equal(startCall.client, protocolEnabled ? 'desktop' : 'web');
    if (protocolEnabled) {
      await authReturnCb({ attempt: 'attempt_id_1234567890', status: 'ok' });
      await new Promise(r => setImmediate(r));
      await new Promise(r => setImmediate(r));
      assert.equal(pollCount, 1);
      assert.equal(navLoginBtn.hidden, true);
      assert.equal(accountName.textContent, 'Alice');
      assert.match(pane.innerHTML, /cloud-profile-card/);
      assert.match(pane.innerHTML, /data-manage-logins/);
      assert.doesNotMatch(pane.innerHTML, /data-device-name/);
      manageLogins.onclick();
      assert.deepEqual(destination, ['personal', 'logins']);
      assert.match(pane.innerHTML, /Alice/);
      assert.match(pane.innerHTML, /alice@example\.test/);
    }
  }
}

(async () => {
  await runScenario({ protocolEnabled: true, coldStart: false });
  await runScenario({ protocolEnabled: false, coldStart: false });
  await runScenario({ protocolEnabled: true, coldStart: true });
  await runScenario({ protocolEnabled: true, coldStart: true, failCapabilities: true });
})().catch(err => { console.error(err); process.exit(1); });
''')

    def test_cloud_relay_network_ui_and_mobile_host_discovery_assets(self):
        self.run_node(r'''
const assert = require('assert/strict');
const fs = require('fs');

const settingsJs = fs.readFileSync('./static/app/settings-center.js', 'utf8');
assert.ok(!settingsJs.includes('端到端加密'), 'settings-center.js must not claim E2EE');
assert.match(settingsJs, /scope === 'cloud_relay'/);
assert.match(settingsJs, /networkCloudRelayStatus/);
assert.match(settingsJs, /networkRelayReconnectBtn/);
assert.match(settingsJs, /networkLegacyRelayBanner/);
assert.match(settingsJs, /\/api\/settings\/network\/relay\/reconnect/);

const pairingJs = fs.readFileSync('./static/app/device-pairing.js', 'utf8');
assert.match(pairingJs, /network_mode === 'cloud_relay'/);

const pairHtml = fs.readFileSync('./website/pair-device.html', 'utf8');
assert.match(pairHtml, /id="cloud-hosts"/);

const pairJs = fs.readFileSync('./website/pair-device.js', 'utf8');
assert.match(pairJs, /api\('hosts'/);
assert.match(pairJs, /caps\.consent_version/);
''')


if __name__ == '__main__':
    unittest.main()
