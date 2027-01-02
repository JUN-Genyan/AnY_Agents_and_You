const assert = require('node:assert/strict');
const { appendFileSync, mkdtempSync } = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { app, BrowserWindow } = require('electron');

const scratch = mkdtempSync(path.join(os.tmpdir(), 'any-electron-smoke-'));
const log = message => appendFileSync(path.join(scratch, 'smoke.log'), message + '\n');
log('Smoke test started');
app.setPath('userData', path.join(scratch, 'profile'));
process.env.ROUNDTABLE_LOG_DIR = path.join(scratch, 'data');
process.env.ROUNDTABLE_LAN_PORT = '0';
process.env.ROUNDTABLE_TAILSCALE_PORT = '0';

async function until(check, timeout = 40000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const value = await check();
    if (value) return value;
    await delay(150);
  }
  throw Error('Timed out waiting for the desktop window');
}

async function run() {
  const occupied = http.createServer((_request, response) => {
    response.writeHead(404, { Connection: 'close' });
    response.end();
  });
  await new Promise(resolve => occupied.listen(0, '127.0.0.1', resolve));
  log('Occupied-port fixture started');
  process.env.ROUNDTABLE_PORT = String(occupied.address().port);
  require('../main.cjs');

  try {
    const window = await until(() => BrowserWindow.getAllWindows()[0]);
    log('Window created');
    const evaluate = source => window.webContents.executeJavaScript(source);
    // The base port stays occupied by a foreign service for the whole test: the shell must
    // skip it and boot the core on the next free port instead of showing a fatal error.
    const fallbackPort = Number(process.env.ROUNDTABLE_PORT) + 1;
    const loaded = () => until(async () => {
      if (!window.webContents.getURL().startsWith('any-desktop://app/?')) return false;
      return evaluate('typeof openAppSettings === "function" && fetch("/api/rooms").then(response => response.status === 200)').catch(() => false);
    }, 60000);
    await loaded();
    log('Workspace ready on fallback port');
    const flow = require('./workspace-flow.cjs');
    await evaluate(`(${flow})(${JSON.stringify(scratch)})`);
    if (process.env.ANY_SMOKE_MOCK_AGENTS === '1') {
      await evaluate(`(async () => {
        const [ok,room] = await post('/api/rooms/new', {title:'Debate',participants:['codex','claude']});
        if (!ok) throw Error(room.error);
        switchRoom(room.id);
        const [started,result] = await post(api('debate/start'), {topic:'test',max_rounds:1});
        if (!started) throw Error(result.error);
      })()`);
      await until(() => evaluate("S?.debate?.status === 'completed'"));
      log('Simulated debate passed');
    }
    log('Project, room, SSE, reply, attachment, recall, board, invite, device and settings passed');
    const base = 'http://127.0.0.1:' + fallbackPort;
    await evaluate('document.getElementById("hostSwitcher").click()');
    await until(() => evaluate('Boolean(document.querySelector("#hostSwitcherMenu:not([hidden]) [data-host-manage]"))'));
    await evaluate('document.querySelector("#hostSwitcherMenu [data-host-manage]").click()');
    await until(() => evaluate('/主机所有者|Host owner/.test(document.getElementById("hostFacts")?.textContent || "")'));
    await evaluate(`document.getElementById('hostAddress').value = '${base}';
      document.getElementById('hostNickname').value = "Studio";
      document.getElementById('hostConnect').requestSubmit()`);
    const host = await until(() => BrowserWindow.getAllWindows().find(w => w !== window && w.isVisible()));
    assert.notEqual(host.webContents.session, window.webContents.session);
    assert.equal(await host.webContents.executeJavaScript("window.anyDesktop.kind"), "web");
    assert.equal(await host.webContents.executeJavaScript("typeof window.anyDesktop.openHost"), "undefined");
    assert.equal(await host.webContents.executeJavaScript("typeof require"), "undefined");
    assert.equal(new URL(host.webContents.getURL()).origin, base);
    await until(() => evaluate('Boolean(document.querySelector("#hostHistory [data-connect]"))'));
    await evaluate(`anyDesktop.openHost('${base}')`);
    assert.equal(BrowserWindow.getAllWindows().length, 2);
    await evaluate('document.querySelector("#hostHistory [data-remove]").click()');
    assert.equal(await evaluate('localStorage.getItem("any.recent.hosts.v1")'), "[]");
    host.destroy();
    await evaluate('hideModal()');
    log('Isolated remote window and saved host controls passed');
    assert.equal(await evaluate('anyDesktop.getStatus()').then(s => s.phase), 'ready');
    assert.equal(await evaluate('typeof require'), 'undefined');
    assert.equal(await evaluate('anyDesktop.canChooseWorkdir()'), true);
    assert.equal(await evaluate('connectionBrowserOrigin()'), 'http://127.0.0.1:' + fallbackPort);
    assert.equal(await evaluate('Boolean(document.getElementById("anyDesktopConnPill"))'), true);
    assert.equal(await evaluate('checkConnectionBackend().then(info=>info.app)'), 'AI Bridge');
    const update = await evaluate('fetch("/api/update/status").then(r=>r.json())');
    assert.notEqual(update.state, 'cli_only');
    assert.equal(update.can_install, false);
    assert.equal(await evaluate('anyDesktop.showDownloadedUpdate()'), false);
    // The shell passes install requests through; the uninstalled dev core refuses them itself.
    assert.equal(await evaluate('fetch("/api/update/install",{method:"POST",body:"{}"}).then(r=>r.status)'), 409);
    assert.equal(await evaluate('fetch("/api/update/cancel",{method:"POST",body:"{}"}).then(r=>r.status)'), 200);
    assert.equal(await evaluate('fetch("/api/update/cancel").then(r=>r.status)'), 403);
    assert.equal(await evaluate('fetch("/api/update/unknown",{method:"POST",body:"{}"}).then(r=>r.status)'), 403);
    // A renderer-reported install must not quit the shell while the core denies installing.
    await evaluate('anyDesktop.reportUpdateState("installing")');
    await new Promise(resolve => setTimeout(resolve, 1600));
    assert.equal(await evaluate('fetch("/api/rooms").then(r=>r.status)'), 200);
    assert.equal(window.isDestroyed(), false);
    assert.equal(await evaluate('anyDesktop.reportUpdateState("downloading")'), undefined);
    const room = await evaluate(`post('/api/rooms/new', {title:'Electron history test', participants:[]}).then(([ok,result])=>ok && result.id)`);
    assert.ok(room);
    const route = `/api/r/${encodeURIComponent(room)}`;
    const attachment = await evaluate(`(async () => {
      const bytes = new Uint8Array(512 * 1024).fill(0x5a);
      const upload = await fetch(${JSON.stringify(route + '/upload?name=stream-test.bin')}, {
        method: 'POST', body: bytes,
      });
      if (!upload.ok) throw Error('Attachment upload failed: ' + upload.status);
      const { url } = await upload.json();
      const download = await fetch(url, { headers: { Range: 'bytes=0-262143' } });
      await new Promise(resolve => setTimeout(resolve, 150));
      const received = new Uint8Array(await download.arrayBuffer());
      return [download.status, download.headers.get('Content-Range'), received.length,
        received.every(byte => byte === 0x5a)];
    })()`);
    assert.deepEqual(attachment, [206, 'bytes 0-262143/524288', 262144, true]);
    const message = 'Previous meeting message from Electron smoke test.';
    assert.equal(await evaluate(`post(${JSON.stringify(route + '/send')}, {text:${JSON.stringify(message)}}).then(([ok])=>ok)`), true);
    const sandbox = await evaluate(`
      new Promise(resolve => {
        const frame = document.createElement('iframe');
        frame.sandbox = 'allow-scripts';
        addEventListener('message', function answer(event) {
          if (event.source !== frame.contentWindow) return;
          removeEventListener('message', answer);
          frame.remove();
          resolve(event.data);
        });
        frame.srcdoc = '<script>fetch("any-desktop://app/api/rooms").then(r=>r.status).catch(()=>0).then(code=>parent.postMessage([code,typeof anyDesktop],"*"))<\/script>';
        document.body.appendChild(frame);
      })`);
    assert.notEqual(sandbox[0], 200);
    assert.equal(sandbox[1], 'undefined');
    // Lose three Chromium renewals while the authenticated loopback server is healthy.
    const { net } = require('electron');
    const originalFetch = net.fetch;
    let missed = 0;
    try {
      net.fetch = (url, options) => {
        if (String(url).endsWith('/api/ui/session')) {
          missed++;
          return Promise.reject(Error('simulated network queue timeout'));
        }
        return originalFetch.call(net, url, options);
      };
      await evaluate("openAppSettings('personal'); window.unsavedFixture = 'draft'");
      await until(() => missed >= 3);
      await delay(750);
      assert.equal(await evaluate("window.unsavedFixture"), 'draft');
      assert.equal(await evaluate("document.querySelector('#appSettingsModal')?.dataset.activeTab"), 'personal');
      await evaluate("document.getElementById('settingsCloseBtn').click()");
    } finally {
      net.fetch = originalFetch;
    }
    await evaluate(`switchRoom(${JSON.stringify(room)})`);
    await until(() => evaluate(`roomNavigation.localReady(RID) && document.getElementById('feed').textContent.includes(${JSON.stringify(message)})`));
    await evaluate(`ta.value='Desktop kept draft'; ta.dispatchEvent(new Event('input')); window.survivedRestart = true;`);
    await evaluate(`(() => {
      const input = document.getElementById('file');
      const transfer = new DataTransfer();
      transfer.items.add(new File(['isolated desktop attachment'], '测试 笔记.txt', {type:'text/plain'}));
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles:true}));
    })()`);
    await until(() => evaluate("!!document.querySelector('#pend .chip-open')"));
    await evaluate("document.querySelector('#pend .chip-open').click()");
    await until(() => evaluate("document.querySelector('#attachmentContent')?.textContent === 'isolated desktop attachment'"));
    await evaluate("document.querySelector('.attachment-heading [data-modal-close]').click()");
    log('Desktop upload and text preview passed');
    const workspaceUrl = window.webContents.getURL();
    assert.equal(await evaluate(`fetch('/api/server/exit', {method:'POST', body:'{}'}).then(r=>r.status)`), 200);
    await until(() => evaluate("!document.getElementById('connBanner').hidden && document.getElementById('send').disabled"));
    assert.equal(await evaluate('window.survivedRestart'), true);
    await evaluate("document.getElementById('connRetry').click()");
    await loaded();
    await until(() => evaluate("roomNavigation.localReady(RID) && document.getElementById('connBanner').hidden"));
    assert.equal(window.webContents.getURL(), workspaceUrl);
    assert.equal(await evaluate('window.survivedRestart'), true);
    assert.equal(await evaluate('ta.value'), 'Desktop kept draft');
    assert.equal(await evaluate("document.querySelector('#pend .chip-open')?.textContent"), '测试 笔记.txt');
    await evaluate("document.querySelector('#pend .chip .x').click()");
    assert.equal(await evaluate(`fetch(${JSON.stringify(route + '/messages?since=0')}).then(r=>r.text()).then(body=>body.includes(${JSON.stringify(message)}))`), true);
    await until(() => evaluate(`document.getElementById('feed').textContent.includes(${JSON.stringify(message)})`));
    assert.equal(await evaluate("document.querySelectorAll('#feed .msg.me').length"), 1);
    log('In-place core renewal, no reload or duplicate message, previous history and draft retained');
    await evaluate(`
      navigator.clipboard.writeText = async text => { window.copiedForTest = text; };
      document.getElementById('feed').insertAdjacentHTML('beforeend', '<pre><code>Electron clipboard test</code></pre>');
    `);
    await until(() => evaluate('Boolean(document.querySelector(".any-code-copy-btn"))'));
    await evaluate('document.querySelector(".any-code-copy-btn").click()');
    assert.equal(await evaluate('window.copiedForTest'), 'Electron clipboard test');
    await evaluate(`
      const row = document.querySelector('#feed .msg.me');
      row.dispatchEvent(new MouseEvent('contextmenu', {bubbles:true,cancelable:true,button:2,clientX:200,clientY:200}));
    `);
    const action = '#cmenu [role=menuitem].danger';
    assert.match(await evaluate(`document.querySelector(${JSON.stringify(action)}).textContent`), /^(撤回消息|Recall Message)$/);
    await evaluate(`document.querySelector(${JSON.stringify(action)}).click()`);
    await until(() => evaluate('document.getElementById("anyDialog")?.hidden === false'));
    assert.match(await evaluate('document.activeElement.textContent'), /^(取消|Cancel)$/);
    await evaluate(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));`);
    assert.equal(await evaluate('document.getElementById("anyDialog").hidden'), true);
    assert.equal(await evaluate(`document.getElementById('feed').textContent.includes(${JSON.stringify(message)})`), true);
    console.log('Electron startup UI, retry, authenticated API, iframe isolation, reconnect, persisted history, code-copy UI and recall confirmation passed.');
    log('PASS');
    window.close();
  } finally {
    if (occupied.listening) occupied.close();
  }
}

const watchdog = setTimeout(() => app.exit(1), 120000);
watchdog.unref();
run().catch(error => { log(error.stack); console.error(error); app.exit(1); });
