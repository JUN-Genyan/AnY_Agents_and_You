"""Unit tests for Desktop In-App Guide Center, animated demos, and Spotlight Walkthrough engine."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node is required for frontend UI unit tests')
class GuideCenterTests(unittest.TestCase):
    def run_node(self, script):
        locale = "Object.defineProperty(globalThis, 'navigator', {value: {language: 'zh-CN'}});\n"
        result = subprocess.run(
            ['node', '-e', locale + script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_guide_modules_catalog_and_demo_scenes(self):
        self.run_node(r'''
const assert = require('assert/strict');
const g = require('./static/guide-center.js').default;

const expectedIds = [
  'quickstart',
  'collab',
  'debate',
  'safety',
  'models-skills',
  'remote-invite',
  'board-shortcuts',
];
assert.deepEqual(g.GUIDE_MODULES.map(m => m.id), expectedIds);
assert.ok(Array.isArray(g.QUICK_TOUR_STEPS) && g.QUICK_TOUR_STEPS.length >= 6);

for (const mod of g.GUIDE_MODULES) {
  assert.ok(mod.title && mod.titleEn, `${mod.id} missing bilingual title`);
  assert.ok(mod.summary && mod.summaryEn, `${mod.id} missing bilingual summary`);
  assert.equal(mod.demoSteps.length, 4, `${mod.id} must have 4 demoSteps`);
  assert.ok(mod.tutorial && mod.tutorial.steps.length >= 3, `${mod.id} must have tutorial steps`);
  assert.ok(mod.tutorial.tips.length >= 1, `${mod.id} must have tutorial tips`);
  assert.ok(Array.isArray(mod.tourSteps) && mod.tourSteps.length >= 2, `${mod.id} must have spotlight tour steps`);
  assert.ok(mod.deepAction && mod.deepAction.id, `${mod.id} must define deepAction`);
  for (let i = 0; i < 4; i++) {
    const zh = g.renderDemoStageHtml(mod.id, i, 'zh-CN');
    const en = g.renderDemoStageHtml(mod.id, i, 'en');
    assert.ok(zh.includes('data-demo-step="' + i + '"'), `${mod.id} step ${i} zh missing marker`);
    assert.ok(en.includes('data-demo-step="' + i + '"'), `${mod.id} step ${i} en missing marker`);
    assert.ok(zh.length > 80 && en.length > 80, `${mod.id} step ${i} stage too thin`);
  }
}

assert.equal(g.filterGuideModules('', 'zh-CN').length, 7);
for(const [id,terms] of Object.entries({debate:['论坛','讨论','多模型讨论'],quickstart:['智能体','AI 助手','添加 AI','连接模型','接入工具'],
  'remote-invite':['扫码','手机连接','远程访问','踢下线','注销设备','服务器','电脑','其他设备'],safety:['恢复','备份','撤回']})){
  for(const q of terms)assert.ok(g.filterGuideModules(q,'zh-CN').some(m=>m.id===id),q);
}
assert.ok(g.filterGuideModules('论道', 'zh-CN').some(m => m.id === 'debate'));
assert.ok(g.filterGuideModules('/undo', 'zh-CN').some(m => m.id === 'safety'));
assert.ok(g.filterGuideModules('handoff', 'en').some(m => m.id === 'models-skills'));
''')

    def test_demo_controller_step_controls_and_reduced_motion(self):
        self.run_node(r'''
const assert = require('assert/strict');
const g = require('./static/guide-center.js').default;

const events = [];
const reduced = g.createDemoController({
  stepCount: 4,
  reducedMotion: true,
  intervalMs: 50,
  onChange: st => events.push({ ...st }),
});
assert.equal(reduced.getState().step, 0);
assert.equal(reduced.getState().playing, false, 'reducedMotion must start paused');
reduced.goTo(2);
assert.equal(reduced.getState().step, 2);
assert.equal(reduced.getState().playing, false);
reduced.next();
assert.equal(reduced.getState().step, 3);
reduced.prev();
assert.equal(reduced.getState().step, 2);
reduced.destroy();

const active = g.createDemoController({
  stepCount: 4,
  reducedMotion: false,
  intervalMs: 10000,
  onChange: () => {},
});
assert.equal(active.getState().playing, true);
active.goTo(1);
assert.equal(active.getState().step, 1);
assert.equal(active.getState().playing, false, 'manual step jump must pause auto-play');
active.play();
assert.equal(active.getState().playing, true);
active.next();
assert.equal(active.getState().step, 2);
assert.equal(active.getState().playing, false, 'manual next must pause auto-play');
active.replay();
assert.equal(active.getState().step, 0);
assert.equal(active.getState().playing, true, 'replay restarts from step 0 playing');
active.destroy();
''')

    def test_spotlight_controller_skip_jump_exit_and_missing_target_fallback(self):
        self.run_node(r'''
const assert = require('assert/strict');
const g = require('./static/guide-center.js').default;

let rendered = null;
let exited = null;
let completed = false;
let prepared = [];
let restored = 0;

const steps = [
  { id: 's1', target: '#visible', title: 'Step 1', body: 'Body 1', prepare: () => prepared.push('s1') },
  { id: 's2', target: '#missing', title: 'Step 2', body: 'Body 2', prepare: () => prepared.push('s2') },
  { id: 's3', target: '#visible2', title: 'Step 3', body: 'Body 3', prepare: () => prepared.push('s3') },
];

const ctrl = g.createSpotlightController({
  steps,
  resolveTarget: step => step.target === '#missing'
    ? null
    : { rect: { left: 10, top: 20, width: 100, height: 32 }, el: { id: step.target } },
  onRender: st => { rendered = st; },
  onExit: reason => { exited = reason; restored += 1; },
  onComplete: () => { completed = true; },
});

ctrl.start();
assert.equal(rendered.index, 0);
assert.equal(rendered.fallbackCentered, false);
assert.deepEqual(prepared, ['s1']);

ctrl.goTo(1);
assert.equal(rendered.index, 1);
assert.equal(rendered.fallbackCentered, true, 'missing target must degrade to centered fallback card');
assert.equal(rendered.total, 3);

ctrl.skip();
assert.equal(rendered.index, 2, 'skip advances to next step');
assert.equal(rendered.fallbackCentered, false);

ctrl.skip();
assert.equal(completed, true, 'skip on last step completes tour cleanly');

ctrl.start(1);
ctrl.exit('esc');
assert.equal(exited, 'esc');
assert.equal(ctrl.getState().active, false);
assert.ok(restored >= 1);
''')

    def test_progress_storage_handles_corrupt_and_throwing_storage(self):
        self.run_node(r'''
const assert = require('assert/strict');
const g = require('./static/guide-center.js').default;

const mem = new Map();
const store = {
  getItem: k => (mem.has(k) ? mem.get(k) : null),
  setItem: (k, v) => mem.set(k, String(v)),
  removeItem: k => mem.delete(k),
};

// Corrupt JSON must degrade cleanly
store.setItem('any_guide_progress_v1', '{broken-json');
const def = g.loadGuideProgress(store);
assert.deepEqual(def, { visitedModules: [], completedTours: [], lastModuleId: '' });

// Normal save / mark / reset
g.markModuleVisited('debate', store);
g.markModuleVisited('debate', store);
g.markTourCompleted('quickstart', store);
const saved = g.loadGuideProgress(store);
assert.deepEqual(saved.visitedModules, ['debate']);
assert.deepEqual(saved.completedTours, ['quickstart']);
assert.equal(saved.lastModuleId, 'debate');

g.resetGuideProgress(store);
assert.deepEqual(g.loadGuideProgress(store), { visitedModules: [], completedTours: [], lastModuleId: '' });

// Throwing storage must never throw
const brokenStore = {
  getItem: () => { throw new Error('SecurityError'); },
  setItem: () => { throw new Error('QuotaExceededError'); },
  removeItem: () => { throw new Error('SecurityError'); },
};
assert.deepEqual(g.loadGuideProgress(brokenStore), { visitedModules: [], completedTours: [], lastModuleId: '' });
assert.doesNotThrow(() => g.markModuleVisited('safety', brokenStore));
assert.doesNotThrow(() => g.resetGuideProgress(brokenStore));
''')

    def test_guide_center_css_and_timer_cleanup(self):
        css = (ROOT / 'static' / 'guide-center.css').read_text(encoding='utf-8')
        for marker in (
            '.guide-center',
            '.guide-stage',
            'flex: none;',
            '.guide-spotlight-backdrop',
            '.guide-spotlight-card',
            'prefers-reduced-motion: reduce',
        ):
            self.assertIn(marker, css)
        self.run_node(r'''
const assert = require('assert/strict');
const g = require('./static/guide-center.js').default;

let cleared = 0;
const origSetInterval = globalThis.setInterval;
const origClearInterval = globalThis.clearInterval;
globalThis.setInterval = () => 999;
globalThis.clearInterval = id => { if (id === 999) cleared += 1; };
try {
  const host = {
    innerHTML: '',
    onclick: null,
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  const inst = g.renderInSettings(host, { lang: 'zh-CN' });
  assert.ok(host.innerHTML.includes('guide-center'));
  assert.ok(!host.innerHTML.includes('NaN'), 'Rendered guide HTML must never contain NaN');
  assert.ok(host.innerHTML.includes('guide-kbd-chip'), 'Shortcut chips must render cleanly');
  assert.ok(!/`[^`]+`/.test(host.innerHTML), 'Tutorial steps/tips must render <code> instead of raw backticks');
  inst.destroy();
  assert.ok(cleared >= 1, 'destroy() must clear active demo auto-play interval');
  assert.equal(host.onclick, null);
} finally {
  globalThis.setInterval = origSetInterval;
  globalThis.clearInterval = origClearInterval;
}
''')

    def test_spotlight_respects_real_side_inspector_and_open_debate_guard(self):
        self.run_node(r'''
const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const src = require('./tests/frontend_sources.cjs')('guide-center.js');

let sideOpen = true;
let sideDocked = true;
const openedTabs = [];
const setSideCalls = [];
let alerted = null;
let modalClosed = 0;
let backPushed = 0;
let debateClicked = 0;

function makeClassList(initial = []) {
  const s = new Set(initial);
  return {
    add: c => s.add(c),
    remove: c => s.delete(c),
    contains: c => s.has(c),
    toggle: (c, v) => (v ? s.add(c) : s.delete(c)),
  };
}

const sideEl = {
  id: 'side',
  hidden: false,
  classList: makeClassList(['on']),
  getBoundingClientRect: () => ({ left: 800, top: 0, right: 1100, bottom: 700, width: 300, height: 700 }),
};
const bodyEl = {
  classList: makeClassList(['meeting-side-docked']),
  appendChild: () => {},
};
const debateBtnEl = {
  id: 'debateBtn',
  disabled: false,
  click: () => { debateClicked += 1; },
};

const ctx = vm.createContext({
  window: null,
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener: () => {},
  removeEventListener: () => {},
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 2,
  clearInterval: () => {},
  S: null,
  uiAlert: msg => { alerted = msg; },
  pushModalBack: () => { backPushed += 1; },
  hideModal: () => { modalClosed += 1; },
  openInspectorTab: tab => {
    openedTabs.push(tab);
    sideOpen = true;
    sideEl.classList.add('on');
  },
  setMeetingSide: open => {
    setSideCalls.push(open);
    sideOpen = open;
    if (open) sideEl.classList.add('on');
    else sideEl.classList.remove('on');
  },
  document: {
    body: bodyEl,
    createElement: () => ({
      className: '',
      innerHTML: '',
      style: {},
      setAttribute: () => {},
      addEventListener: () => {},
      querySelector: () => ({
        hidden: false,
        style: {},
        innerHTML: '',
        offsetHeight: 180,
        classList: makeClassList(),
        focus: () => {},
      }),
      parentNode: { removeChild: () => {} },
    }),
    getElementById: id => ({ side: sideEl, debateBtn: debateBtnEl }[id] || null),
    querySelector: sel => ({
      '#composerModeBtn': { hidden: false, getBoundingClientRect: () => ({ left: 100, top: 700, right: 180, bottom: 730, width: 80, height: 30 }) },
      '#sideToggleBtn': { hidden: false, getBoundingClientRect: () => ({ left: 1200, top: 10, right: 1230, bottom: 40, width: 30, height: 30 }) },
      '[data-side-tab="changes"]': { hidden: false, getBoundingClientRect: () => ({ left: 950, top: 100, right: 1010, bottom: 130, width: 60, height: 30 }) },
      '#cMine': { hidden: false, getBoundingClientRect: () => ({ left: 1000, top: 200, right: 1070, bottom: 230, width: 70, height: 30 }) },
    }[sel] || null),
    querySelectorAll: () => [],
  },
});
ctx.window = ctx;
vm.runInContext(src, ctx);

const g = ctx.anyGuideCenter;
const boardMod = g.GUIDE_MODULES.find(m => m.id === 'board-shortcuts');
assert.equal(boardMod.tourSteps[3].target, '.nav-search', 'Module 7 step 4 must target full .nav-search container');

// 1) Spotlight tour on already-docked #side must NOT close #side on start or exit
g.startTour('safety', { lang: 'zh-CN', onCloseModal: () => {} });
g.stopTour();
assert.equal(sideOpen, true, 'Docked #side must remain open after spotlight tour');
assert.ok(!setSideCalls.includes(false), 'Must not call setMeetingSide(false) when #side was already docked/open');

// 2) Deep action open-debate without an active room must alert and NOT close Settings
const host = { innerHTML: '', onclick: null, querySelector: () => null, querySelectorAll: () => [] };
const inst = g.renderInSettings(host, {
  lang: 'zh-CN',
  initialModuleId: 'debate',
  onCloseModal: () => { modalClosed += 1; },
});
host.onclick({ target: { closest: sel => sel === '[data-guide-action]' ? { dataset: { guideAction: 'deep-action' } } : null } });
assert.ok(alerted, 'open-debate with no active room must notify user instead of silent no-op');
assert.equal(modalClosed, 0, 'Settings must stay open when no active room exists for debate');
assert.equal(debateClicked, 0);

// 3) Deep action open-debate WITH active room must preserve back stack (no hideModal before click)
ctx.S = { meeting: 'r1', participants: ['codex'] };
host.onclick({ target: { closest: sel => sel === '[data-guide-action]' ? { dataset: { guideAction: 'deep-action' } } : null } });
assert.equal(backPushed, 1, 'Must push Settings return callback onto modal back stack');
assert.equal(modalClosed, 0, 'Must NOT call hideModal() before clicking debateBtn (would wipe back stack)');
assert.equal(debateClicked, 1, 'Must open debate modal');
inst.destroy();
''')

    def test_inline_help_popover_topics_demo_and_toggle(self):
        css = (ROOT / 'static' / 'guide-center.css').read_text(encoding='utf-8')
        settings_src = (ROOT / 'static' / 'app' / 'settings-center.js').read_text(encoding='utf-8')
        self.assertIn('.any-help-tip-btn', css)
        self.assertIn('.any-help-popover', css)
        self.assertIn('body.ui-hide-help-tips .any-help-tip-btn', css)
        self.assertIn('showHelpTips', settings_src)
        self.assertIn('prefShowHelpTips', settings_src)
        self.run_node(r'''
const assert = require('assert/strict');
const vm = require('vm');
const guideSrc = require('./tests/frontend_sources.cjs')('guide-center.js');
const fs = require('fs');
const popSrc = fs.readFileSync('./static/app/help-popover.js', 'utf8')
  .replace(/^\s*export\s+(?:default\s+)?.*$/gm, '');

function makeClassList(initial = []) {
  const s = new Set(initial);
  return {
    add: c => s.add(c),
    remove: c => s.delete(c),
    contains: c => s.has(c),
    toggle: (c, v) => (v === undefined ? (s.has(c) ? s.delete(c) : s.add(c)) : (v ? s.add(c) : s.delete(c))),
  };
}

const appended = [];
const bodyEl = {
  classList: makeClassList(),
  appendChild: el => { appended.push(el); el.parentNode = { removeChild: () => { const i = appended.indexOf(el); if (i >= 0) appended.splice(i, 1); } }; return el; },
};
const mem = new Map();
const localStorage = {
  getItem: k => (mem.has(k) ? mem.get(k) : null),
  setItem: (k, v) => mem.set(k, String(v)),
  removeItem: k => mem.delete(k),
};
const ctx = vm.createContext({
  window: null,
  localStorage,
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener: () => {},
  removeEventListener: () => {},
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 42,
  clearInterval: () => {},
  matchMedia: () => ({ matches: false }),
  document: {
    body: bodyEl,
    getElementById: () => null,
    addEventListener: () => {},
    removeEventListener: () => {},
    createElement: () => ({
      className: '',
      innerHTML: '',
      dataset: {},
      style: {},
      offsetWidth: 320,
      offsetHeight: 280,
      getBoundingClientRect: () => ({ left: 200, top: 150, right: 520, bottom: 430, width: 320, height: 280 }),
      setAttribute: () => {},
      addEventListener: () => {},
      querySelector: () => ({ innerHTML: '', textContent: '', style: {}, classList: makeClassList() }),
      querySelectorAll: () => [],
      contains: () => false,
      remove() { const i = appended.indexOf(this); if (i >= 0) appended.splice(i, 1); },
    }),
  },
});
ctx.window = ctx;
vm.runInContext(guideSrc, ctx);
vm.runInContext(popSrc, ctx);

const tipApi = ctx.anyHelpTip;
assert.ok(tipApi && typeof ctx.helpTip === 'function', 'helpTip global helper must exist');
assert.ok(Object.keys(tipApi.TOPICS).length >= 16, 'Expected at least 16 inline help topics');

const btnHtml = ctx.helpTip('members-permissions');
assert.ok(btnHtml.includes('data-help-tip="members-permissions"') && btnHtml.includes('any-help-tip-btn'));
assert.equal(ctx.helpTip('nonexistent-topic'), '', 'Unknown topic returns empty string');

const anchor = {
  setAttribute: () => {},
  getBoundingClientRect: () => ({ left: 200, top: 120, right: 220, bottom: 140, width: 20, height: 20 }),
};
for (const topicId of ['members-permissions', 'network-access', 'task-branch', 'privacy-data', 'agent-shares', 'debate']) {
  assert.equal(tipApi.open(topicId, anchor), true, `Topic ${topicId} must open`);
  assert.equal(appended.length, 1, 'Only one popover should be mounted at a time');
  assert.ok(appended[0].innerHTML.includes('any-help-pop-stage'), `${topicId} must render animated demo stage`);
  assert.ok(appended[0].innerHTML.includes('data-help-disable'), `${topicId} must offer hide toggle`);
  tipApi.close();
  assert.equal(appended.length, 0);
}

// Disabling globally closes open popover, adds body class, and blocks opening
assert.equal(tipApi.open('network-access', anchor), true);
tipApi.setEnabled(false);
assert.equal(appended.length, 0, 'Disabling must close active popover');
assert.equal(bodyEl.classList.contains('ui-hide-help-tips'), true);
assert.equal(tipApi.open('network-access', anchor), false, 'Disabled help tips must not open');

tipApi.setEnabled(true);
assert.equal(bodyEl.classList.contains('ui-hide-help-tips'), false);
assert.equal(tipApi.open('network-access', anchor), true);
tipApi.close();
''')


if __name__ == '__main__':
    unittest.main()
