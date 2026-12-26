const assert = require('node:assert/strict');
const { execFile, execFileSync, spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { promisify } = require('node:util');
const WebSocket = require('ws');

assert.equal(process.platform, 'darwin');
assert.equal(process.env.RUNNER_ENVIRONMENT, 'github-hosted', 'This test uses a disposable macOS home');
const [bundle, version] = process.argv.slice(2);
const root = path.resolve(__dirname, '..', '..');
const support = path.join(os.homedir(), 'Library', 'Application Support');
for (const name of ['AnY', 'Cojam', 'AnY Electron']) {
  assert.equal(fs.existsSync(path.join(support, name)), false, 'Expected a clean macOS runner');
}
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'any-macos-install-'));

async function waitFor(description, check, timeout = 60000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const value = await check();
    if (value) return value;
    await delay(200);
  }
  throw Error('Timed out waiting for ' + description);
}

async function localServer(handler) {
  const server = http.createServer(handler);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return server;
}

async function unusedPort() {
  const server = await localServer();
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}

async function json(url) {
  try {
    const response = await new Promise((resolve, reject) => {
      http.get(url, { signal: AbortSignal.timeout(1500) }, resolve).once('error', reject);
    });
    const chunks = [];
    for await (const chunk of response) chunks.push(chunk);
    return response.statusCode === 200 ? JSON.parse(Buffer.concat(chunks)) : null;
  } catch {
    return null;
  }
}

async function renderer(url) {
  const socket = new WebSocket(url);
  await once(socket, 'open', { signal: AbortSignal.timeout(5000) });
  let nextId = 1;
  const pending = new Map();
  socket.addEventListener('message', event => {
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }
    if (payload.id && pending.has(payload.id)) {
      const { resolve } = pending.get(payload.id);
      pending.delete(payload.id);
      resolve(payload);
    }
  });
  return {
    close: () => socket.close(),
    evaluate: async expression => {
      const id = nextId++;
      const timeout = AbortSignal.timeout(8000);
      const reply = new Promise((resolve, reject) => {
        const onAbort = () => {
          pending.delete(id);
          reject(timeout.reason || new Error('Electron renderer evaluation timed out'));
        };
        timeout.addEventListener('abort', onAbort, { once: true });
        pending.set(id, {
          resolve: payload => {
            timeout.removeEventListener('abort', onAbort);
            resolve(payload);
          },
        });
      });
      socket.send(JSON.stringify({
        id, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true },
      }));
      const { error, result } = await reply;
      assert.ok(
        !error && !result?.exceptionDetails,
        'Electron renderer evaluation failed: ' + JSON.stringify({ error, exceptionDetails: result?.exceptionDetails }),
      );
      return result.result.value;
    },
  };
}

function seedWorkspace(name) {
  const data = path.join(support, name);
  execFileSync('python', ['-c', [
    'import os',
    'from bridge import projects, room',
    'p = projects.create("Existing project", workdir=os.getcwd())',
    'room.rooms.create("Existing meeting", project=p["id"], participants=[])',
  ].join('\n')], {
    cwd: root, env: { ...process.env, ROUNDTABLE_LOG_DIR: data },
  });
  fs.writeFileSync(path.join(data, 'keep.txt'), 'retain existing data');
  return data;
}

async function startInstalledApp(name, cloudUrl) {
  const data = seedWorkspace(name);
  const [port, debugPort] = await Promise.all([unusedPort(), unusedPort()]);
  const base = 'http://127.0.0.1:' + port;
  const env = { ...process.env, ANY_TEST_CLOUD_URL: cloudUrl, ROUNDTABLE_PORT: String(port),
    ROUNDTABLE_LAN_PORT: '0', ROUNDTABLE_TAILSCALE_PORT: '0' };
  delete env.ROUNDTABLE_LOG_DIR;
  const app = spawn(path.join(bundle, 'Contents', 'MacOS', 'AnY'), [
    '--remote-debugging-port=' + debugPort, '--remote-debugging-address=127.0.0.1',
  ], { env, stdio: ['ignore', 'ignore', 'pipe'] });
  let logs = '';
  app.stderr.setEncoding('utf8').on('data', chunk => { logs = (logs + chunk).slice(-5000); });
  const finished = once(app, 'exit');
  let window;
  try {
    const info = await waitFor('the installed core', async () => {
      assert.equal(app.exitCode, null, logs);
      return json(base + '/api/server/info');
    });
    assert.equal(info.version, version);
    const remote = await waitFor('the installed Electron renderer', async () => {
      const targets = await json('http://127.0.0.1:' + debugPort + '/json/list');
      return targets?.find(target => target.url.startsWith('any-desktop://app/?'))?.webSocketDebuggerUrl;
    });
    window = await renderer(remote);
    const evaluate = window.evaluate;
    let lastEvalError = null;
    const runtime = await waitFor('the Electron renderer to load runtime info', async () => {
      try {
        return await evaluate('document.readyState === "complete" && fetch("/api/server/runtime").then(r => r.ok ? r.json() : null)');
      } catch (err) {
        lastEvalError = err;
        return null;
      }
    }).catch(err => {
      if (lastEvalError) console.error('Last renderer wait error:', lastEvalError);
      throw err;
    });
    assert.equal(fs.realpathSync(runtime.data), fs.realpathSync(data));
    assert.equal(fs.realpathSync(runtime.install), fs.realpathSync(path.join(bundle, 'Contents/Resources/core/AnYCore')));
    const { projects, rooms } = await evaluate('fetch("/api/rooms").then(r => r.json())');
    const project = projects.find(row => row.name === 'Existing project');
    assert.ok(project, 'Existing project must load');
    assert.ok(rooms.some(row => row.title === 'Existing meeting' && row.project === project.id));
    console.log('Installed app loaded the ' + name + ' workspace');
    assert.equal(await evaluate('anyDesktop.canChooseWorkdir()'), true);
    assert.equal(await evaluate('fetch("/static/member-connector.zip").then(r => r.status)'), 200);
    if (name === 'Cojam') {
      await waitFor('the account settings tab', () => evaluate('Boolean(document.querySelector("#openSettingsBtn"))'));
      await evaluate('document.querySelector("#accountBtn").click(); document.querySelector("#openSettingsBtn").click()');
      await waitFor('the cloud tab', () => evaluate('Boolean(document.querySelector("[data-settings-tab=\\"cloud\\"]"))'));
      await evaluate('document.querySelector("[data-settings-tab=\\"cloud\\"]").click()');
      await waitFor('the email sign-in form', () => evaluate('Boolean(document.querySelector("[data-email-toggle]"))'));
      await evaluate(`(() => {
        document.querySelector('[data-consent]').click();
        document.querySelector('[data-email-toggle]').click();
        const form = document.querySelector('[data-email-form]');
        form.elements.address.value = 'mac-smoke@example.test';
        form.querySelector('[data-send-code]').click();
      })()`);
      await waitFor('the email code confirmation', () => evaluate('/验证码已发送|Verification code sent/.test(document.body.textContent || "")'));
      await evaluate(`(() => {
        const form = document.querySelector('[data-email-form]');
        form.elements.code.value = '123456';
        form.requestSubmit();
      })()`);
      await waitFor('the signed-in panel', () => evaluate('Boolean(document.querySelector("[data-logout]"))'));
      const runCli = async () => (await promisify(execFile)('python',
        ['-m', 'bridge.cli', '--port', String(port), 'account'], { cwd: root, timeout: 8000 })).stdout;
      assert.match(await runCli(), /已登录|Signed in/);
      await evaluate('document.querySelector("[data-logout]").click()');
      await waitFor('the signed-out panel', () => evaluate('Boolean(document.querySelector("[data-email-toggle]"))'));
      assert.match(await runCli(), /未登录|Not signed in/);
      console.log('Email login and logout updated the CLI account status');
    }
    // This IPC closes the native window and releases the backend's owner lease.
    void evaluate('anyDesktop.close()').catch(() => {});
    await waitFor('the native window to quit', () => app.exitCode !== null, 15000);
    assert.equal(app.exitCode, 0);
    await waitFor('the backend to quit', async () => !(await json(base + '/api/server/info')), 25000);
    assert.equal(fs.readFileSync(path.join(data, 'keep.txt'), 'utf8'), 'retain existing data');
  } catch (error) {
    console.error(logs);
    for (const file of [path.join(support, 'AnY Electron', 'startup.log'), path.join(data, 'bridge.log')]) {
      if (fs.existsSync(file)) console.error(fs.readFileSync(file, 'utf8').slice(-6000));
    }
    throw error;
  } finally {
    window?.close();
    if (app.exitCode === null) app.kill();
    await Promise.race([finished, delay(3000, undefined, { ref: false })]);
  }
}

async function test() {
  let sent = false;
  const account = 'mac-smoke-account';
  const cloud = await localServer(async (request, response) => {
    let body = '';
    for await (const chunk of request) body += chunk;
    const data = JSON.parse(body);
    const caps = { enabled: true, email: true, oauth: ['google', 'azure', 'github'], consent_version: 'mac-fixture' };
    let result;
    switch (data.action) {
      case 'capabilities': result = caps; break;
      case 'email_send':
        sent = data.email === 'mac-smoke@example.test' && data.consent === 'mac-fixture';
        result = { ok: sent };
        break;
      case 'email_verify':
        result = sent && data.code === '123456' && data.consent === 'mac-fixture'
          ? { account, token: 'test-device-token' } : { error: 'invalid_code' };
        break;
      case 'session':
        result = { account, device: 'mac-smoke-device', name: 'Smoke Mac' };
        break;
      case 'devices':
        result = { devices: [{ id: 'mac-smoke-device', name: 'Smoke Mac', current: true }], limit: 3 };
        break;
      default: result = { ok: true };
    }
    response.writeHead(200, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify(result));
  });
  try {
    const url = 'http://127.0.0.1:' + cloud.address().port;
    await startInstalledApp('Cojam', url);
    assert.equal(fs.existsSync(path.join(support, 'AnY')), false, 'Electron must not shadow the legacy data folder');
    await startInstalledApp('AnY', url);
    console.log('Installed Electron, AnY and Cojam data, account login and logout, CLI parity and native quit passed.');
  } finally {
    cloud.closeAllConnections();
    cloud.close();
  }
}

test().catch(error => { console.error(error, scratch); process.exitCode = 1; });
