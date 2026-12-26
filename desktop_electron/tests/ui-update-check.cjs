// Verify the settings "check update" button opens the unified update modal,
// and that the shell IPC wiring for update state reporting is present.
const assert = require('node:assert/strict');
const { appendFileSync, mkdtempSync } = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { app, BrowserWindow } = require('electron');

const scratch = mkdtempSync(path.join(os.tmpdir(), 'any-electron-update-'));
const log = message => appendFileSync(path.join(scratch, 'verify.log'), message + '\n');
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
  process.env.ROUNDTABLE_PORT = String(occupied.address().port);
  require('../main.cjs');

  try {
    const window = await until(() => BrowserWindow.getAllWindows()[0]);
    const evaluate = source => window.webContents.executeJavaScript(source);
    await until(async () => {
      if (!window.webContents.getURL().endsWith('/startup.html')) return false;
      const state = await evaluate('anyDesktop.getStatus()').catch(() => null);
      return state?.phase === 'error';
    });
    await new Promise(resolve => occupied.close(resolve));
    await evaluate('document.getElementById("retry").click()');
    await until(async () => {
      if (!window.webContents.getURL().startsWith('any-desktop://app/?')) return false;
      return evaluate('fetch("/api/rooms").then(response => response.status === 200)').catch(() => false);
    });
    log('Workspace ready');

    assert.equal(await evaluate('typeof window.anyUpdate'), 'object');
    assert.equal(await evaluate('typeof window.anyUpdate.open'), 'function');
    assert.equal(await evaluate('typeof anyDesktop.reportUpdateState'), 'function');
    log('update entry exposed');

    // Settings -> about -> check update must open the unified modal.
    await evaluate('document.getElementById("openSettingsBtn").click()');
    await until(() => evaluate('Boolean(document.querySelector("[data-settings-tab=\\"about\\"]"))'));
    await evaluate('document.querySelector("[data-settings-tab=\\"about\\"]").click()');
    await until(() => evaluate('Boolean(document.getElementById("aboutCheckUpdate"))'));
    await evaluate('document.getElementById("aboutCheckUpdate").click()');
    await until(() => evaluate('Boolean(document.getElementById("updateContent"))'), 5000);
    log('settings check opens update modal');

    // The modal renders some terminal state (current/available/error all fine offline or online).
    await until(async () => {
      const text = await evaluate('document.getElementById("updateContent")?document.getElementById("updateContent").textContent:""');
      return text && !text.includes('正在检查更新') && !text.includes('Checking for updates');
    }, 30000);
    const modalText = await evaluate('document.getElementById("updateContent").textContent');
    log('modal rendered: ' + modalText.slice(0, 80));
    assert.ok(modalText.length > 0);

    console.log('Update entry verification passed.');
    process.exitCode = 0;
  } catch (error) {
    console.error(error);
    process.exitCode = 1;
  } finally {
    app.quit();
  }
}

const watchdog = setTimeout(() => app.exit(1), 120000);
watchdog.unref();
run().catch(error => { log(error.stack); console.error(error); app.exit(1); });
