const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const Module = require('node:module');
const os = require('node:os');
const path = require('node:path');

function loadCore(electronMock = { net: {} }) {
  const origLoad = Module._load;
  Module._load = function (req, ...rest) {
    if (req === 'electron') return electronMock;
    return origLoad.call(this, req, ...rest);
  };
  try {
    delete require.cache[require.resolve('../core.cjs')];
    return require('../core.cjs');
  } finally {
    Module._load = origLoad;
  }
}

function writeVersionPy(file, version, apiRevision, runtimeAbi) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(
    file,
    `VERSION = "${version}"\nCLI_VERSION = "2.8.55"\nAPI_REVISION = ${apiRevision}\nRUNTIME_ABI = ${runtimeAbi}\n`,
    'utf8'
  );
}

function writeValidGen(appDir, dirName, version, runtimeAbi, bundleSha, indexContent = 'hot') {
  const genDir = path.join(appDir, dirName);
  writeVersionPy(path.join(genDir, 'bridge', 'version.py'), version, 3, runtimeAbi);
  fs.writeFileSync(path.join(genDir, 'index.html'), indexContent, 'utf8');
  fs.writeFileSync(
    path.join(genDir, 'BUNDLE.json'),
    JSON.stringify({ app: 'AnY', version, api_revision: 3, runtime_abi: runtimeAbi }, null, 2) + '\n',
    'utf8'
  );
  const files = ['BUNDLE.json', 'bridge/version.py', 'index.html'];
  const checksums = {};
  for (const rel of files) {
    const data = fs.readFileSync(path.join(genDir, ...rel.split('/')));
    checksums[rel] = crypto.createHash('sha256').update(data).digest('hex');
  }
  fs.writeFileSync(path.join(genDir, 'CHECKSUMS.json'), JSON.stringify(checksums, null, 2) + '\n', 'utf8');
  fs.writeFileSync(path.join(genDir, '.complete'), bundleSha + '\n', 'utf8');
  return genDir;
}

async function test() {
  delete process.env.ROUNDTABLE_LOG_DIR;
  delete process.env.PORTABLE_EXECUTABLE_DIR;
  const coreMod = loadCore();
  assert.equal(typeof coreMod.resolveBundleState, 'function', 'resolveBundleState must be exported');
  assert.equal(typeof coreMod.rollbackPendingBundle, 'function', 'rollbackPendingBundle must be exported');

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'any-electron-bundle-'));
  try {
    const baseVersion = path.join(tmp, 'resources', 'version.py');
    const baseAssets = path.join(tmp, 'resources', 'ui');
    const dataDir = path.join(tmp, 'data');
    const appDir = path.join(dataDir, 'app');
    writeVersionPy(baseVersion, '2.8.8', 3, 1);
    fs.mkdirSync(baseAssets, { recursive: true });
    fs.writeFileSync(path.join(baseAssets, 'index.html'), 'base', 'utf8');

    // 1. Missing state.json -> falls back to base
    let resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true });
    assert.equal(resolved.isBundle, false);
    assert.equal(resolved.versionFile, baseVersion);
    assert.equal(resolved.assetsDir, baseAssets);

    // 2. Unpackaged dev mode -> never activates hot bundle
    const prevDir = writeValidGen(appDir, 'release-2.8.9-bbbbbbbbbbbb', '2.8.9', 1, 'b'.repeat(64), 'prev');
    const genDir = writeValidGen(appDir, 'release-2.9.1-aaaaaaaaaaaa', '2.9.1', 1, 'a'.repeat(64), 'hot');
    fs.writeFileSync(
      path.join(appDir, 'state.json'),
      JSON.stringify({
        active: { dir: 'release-2.9.1-aaaaaaaaaaaa', version: '2.9.1', api_revision: 3, runtime_abi: 1, sha256: 'a'.repeat(64) },
        previous: { dir: 'release-2.8.9-bbbbbbbbbbbb', version: '2.8.9', api_revision: 3, runtime_abi: 1, sha256: 'b'.repeat(64) },
        pending: { dir: 'release-2.9.1-aaaaaaaaaaaa', attempts: 0 },
      }),
      'utf8'
    );
    resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: false });
    assert.equal(resolved.isBundle, false);

    // 3. Packaged mode with valid .complete + CHECKSUMS.json + matching runtime_abi -> resolves to bundle
    resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true });
    assert.equal(resolved.isBundle, true);
    assert.equal(resolved.versionFile, path.join(genDir, 'bridge', 'version.py'));
    assert.equal(resolved.assetsDir, genDir);

    const extra = path.join(genDir, 'bridge', 'unlisted.py');
    fs.writeFileSync(extra, '# not in checksums');
    assert.equal(coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true }).assetsDir, prevDir);
    fs.unlinkSync(extra);

    // 4. runtime_abi mismatch -> falls back to base
    writeVersionPy(baseVersion, '3.0.0', 3, 2);
    resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true });
    assert.equal(resolved.isBundle, false);

    // 5. Tampered index.html fails CHECKSUMS.json and falls back to valid previous
    writeVersionPy(baseVersion, '2.8.8', 3, 1);
    fs.writeFileSync(path.join(genDir, 'index.html'), 'tampered!', 'utf8');
    resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true });
    assert.equal(resolved.isBundle, true);
    assert.equal(resolved.assetsDir, prevDir);

    // Restore valid genDir; pending.attempts >= 2 must also fall back to valid previous
    writeValidGen(appDir, 'release-2.9.1-aaaaaaaaaaaa', '2.9.1', 1, 'a'.repeat(64), 'hot');
    fs.writeFileSync(
      path.join(appDir, 'state.json'),
      JSON.stringify({
        active: { dir: 'release-2.9.1-aaaaaaaaaaaa', version: '2.9.1', api_revision: 3, runtime_abi: 1, sha256: 'a'.repeat(64) },
        previous: { dir: 'release-2.8.9-bbbbbbbbbbbb', version: '2.8.9', api_revision: 3, runtime_abi: 1, sha256: 'b'.repeat(64) },
        pending: { dir: 'release-2.9.1-aaaaaaaaaaaa', attempts: 2 },
      }),
      'utf8'
    );
    resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true });
    assert.equal(resolved.isBundle, true);
    assert.equal(resolved.assetsDir, prevDir);

    // 6. rollbackPendingBundle reverts active -> previous and clears pending
    fs.writeFileSync(
      path.join(appDir, 'state.json'),
      JSON.stringify({
        active: { dir: 'release-2.9.1-aaaaaaaaaaaa', version: '2.9.1', api_revision: 3, runtime_abi: 1, sha256: 'a'.repeat(64) },
        previous: { dir: 'release-2.8.9-bbbbbbbbbbbb', version: '2.8.9', api_revision: 3, runtime_abi: 1, sha256: 'b'.repeat(64) },
        pending: { dir: 'release-2.9.1-aaaaaaaaaaaa', attempts: 0 },
      }),
      'utf8'
    );
    assert.equal(coreMod.rollbackPendingBundle(dataDir, baseVersion), true);
    const saved = JSON.parse(fs.readFileSync(path.join(appDir, 'state.json'), 'utf8'));
    assert.equal(saved.active.dir, 'release-2.8.9-bbbbbbbbbbbb');
    assert.equal(saved.pending, null);

    // 7. connect() recovers even if AnYCore rolled back state.json mid-boot (pending already cleared)
    const fakeRoot = path.join(tmp, 'packaged');
    const resDir = path.join(fakeRoot, 'resources');
    const coreExe = path.join(resDir, 'core', process.platform === 'win32' ? 'AnYCore.exe' : 'AnYCore');
    const fakeData = process.platform === 'darwin'
      ? path.join(tmp, 'Library', 'Application Support', 'AnY')
      : path.join(fakeRoot, 'data');
    const fakeAppDir = path.join(fakeData, 'app');
    writeVersionPy(path.join(resDir, 'version.py'), '2.8.8', 3, 1);
    fs.mkdirSync(path.dirname(coreExe), { recursive: true });
    fs.writeFileSync(coreExe, '', 'utf8');
    const pPrev = writeValidGen(fakeAppDir, 'release-2.8.9-bbbbbbbbbbbb', '2.8.9', 1, 'b'.repeat(64), 'prev');
    writeValidGen(fakeAppDir, 'release-2.9.1-aaaaaaaaaaaa', '2.9.1', 1, 'a'.repeat(64), 'hot');
    fs.writeFileSync(
      path.join(fakeAppDir, 'state.json'),
      JSON.stringify({
        active: { dir: 'release-2.9.1-aaaaaaaaaaaa', version: '2.9.1', api_revision: 3, runtime_abi: 1, sha256: 'a'.repeat(64) },
        previous: { dir: 'release-2.8.9-bbbbbbbbbbbb', version: '2.8.9', api_revision: 3, runtime_abi: 1, sha256: 'b'.repeat(64) },
        pending: { dir: 'release-2.9.1-aaaaaaaaaaaa', attempts: 0 },
      }),
      'utf8'
    );
    let callNum = 0;
    const oldExecPath = process.execPath;
    const oldResourcesPath = process.resourcesPath;
    Object.defineProperty(process, 'resourcesPath', { value: resDir, configurable: true });
    Object.defineProperty(process, 'execPath', { value: path.join(fakeRoot, 'AnY.exe'), configurable: true });
    try {
      const mocked = loadCore({
        net: {
          fetch: async url => {
            callNum++;
            const u = new URL(url);
            if (u.pathname === '/api/server/info') {
              // On first attempt, simulate core rolled back state.json to 2.8.9 before serving 2.8.9!
              if (callNum <= 1) {
                fs.writeFileSync(
                  path.join(fakeAppDir, 'state.json'),
                  JSON.stringify({
                    active: { dir: 'release-2.8.9-bbbbbbbbbbbb', version: '2.8.9', api_revision: 3, runtime_abi: 1, sha256: 'b'.repeat(64) },
                    previous: null,
                    pending: null,
                  }),
                  'utf8'
                );
              }
              return { ok: true, json: async () => ({ app: 'AI Bridge', version: '2.8.9', api_revision: 3 }) };
            }
            if (u.pathname === '/') {
              return { ok: true, text: async () => '<meta name="rt-token" content="tok123">' };
            }
            if (u.pathname === '/api/server/runtime') {
              return {
                ok: true,
                json: async () => ({ install: coreExe, data: fakeData }),
              };
            }
            throw Error('unexpected ' + u.pathname);
          },
        },
      });
      const fakeApp = { isPackaged: true, getPath: () => tmp };
      const instance = mocked.createCore(fakeApp);
      await instance.connect();
      assert.equal(instance.activeAssetsDir(), pPrev);
    } finally {
      Object.defineProperty(process, 'resourcesPath', { value: oldResourcesPath, configurable: true });
      Object.defineProperty(process, 'execPath', { value: oldExecPath, configurable: true });
    }

    // 8. main.cjs wires restarting state, no-store cache headers and cache clearing
    const mainSrc = fs.readFileSync(path.join(__dirname, '..', 'main.cjs'), 'utf8');
    assert.match(mainSrc, /restartCoreForUpdate/);
    assert.match(mainSrc, /activeAssetsDir/);
    assert.match(mainSrc, /clearRendererCaches/);
    assert.match(mainSrc, /'Cache-Control': 'no-store'/);

    // 9. Newer base version ignores older hot bundle with the same runtime_abi
    writeValidGen(appDir, 'release-2.8.9-bbbbbbbbbbbb', '2.8.9', 1, 'b'.repeat(64), 'prev');
    writeValidGen(appDir, 'release-2.9.1-aaaaaaaaaaaa', '2.9.1', 1, 'a'.repeat(64), 'hot');
    fs.writeFileSync(
      path.join(appDir, 'state.json'),
      JSON.stringify({
        active: { dir: 'release-2.9.1-aaaaaaaaaaaa', version: '2.9.1', api_revision: 3, runtime_abi: 1, sha256: 'a'.repeat(64) },
        previous: { dir: 'release-2.8.9-bbbbbbbbbbbb', version: '2.8.9', api_revision: 3, runtime_abi: 1, sha256: 'b'.repeat(64) },
        pending: null,
      }),
      'utf8'
    );
    writeVersionPy(baseVersion, '2.9.2', 3, 1);
    resolved = coreMod.resolveBundleState(dataDir, baseVersion, baseAssets, { isPackaged: true });
    assert.equal(resolved.isBundle, false);
    assert.equal(resolved.assetsDir, baseAssets);

    // 10. Packaged desktop reuses an external/CLI core sharing the same data dir & api_revision
    // even when install path and minor version differ, while still rejecting stale same-install
    // cores, mismatched api_revision, or cores serving a different data dir.
    const cliInstallDir = path.join(tmp, 'cli-install');
    const otherDataDir = path.join(tmp, 'other-data');
    fs.mkdirSync(cliInstallDir, { recursive: true });
    fs.mkdirSync(otherDataDir, { recursive: true });
    writeVersionPy(path.join(resDir, 'version.py'), '2.9.2', 3, 1);
    fs.rmSync(fakeAppDir, { recursive: true, force: true });
    fs.mkdirSync(fakeData, { recursive: true });
    const oldExec2 = process.execPath;
    const oldRes2 = process.resourcesPath;
    Object.defineProperty(process, 'resourcesPath', { value: resDir, configurable: true });
    Object.defineProperty(process, 'execPath', { value: path.join(fakeRoot, 'AnY.exe'), configurable: true });
    try {
      const connectWithMock = async (infoPayload, runtimePayload) => {
        const mocked = loadCore({
          net: {
            fetch: async url => {
              const u = new URL(url);
              if (u.pathname === '/api/server/info') {
                return { ok: true, json: async () => infoPayload };
              }
              if (u.pathname === '/') {
                return { ok: true, text: async () => '<meta name="rt-token" content="tok123">' };
              }
              if (u.pathname === '/api/server/runtime') {
                return { ok: true, json: async () => runtimePayload };
              }
              throw Error('unexpected ' + u.pathname);
            },
          },
        });
        const instance = mocked.createCore({ isPackaged: true, getPath: () => tmp });
        await instance.connect();
        return instance;
      };

      // 10a. CLI core (different install & newer minor version) on same data dir -> reuses
      await connectWithMock(
        { app: 'AI Bridge', version: '2.9.99', api_revision: 3 },
        { install: cliInstallDir, data: fakeData }
      );

      // 10b. Same install & same data dir with mismatched version -> still rejects
      await assert.rejects(
        connectWithMock(
          { app: 'AI Bridge', version: '2.0.0', api_revision: 3 },
          { install: coreExe, data: fakeData }
        ),
        /本机核心版本与桌面端不一致/
      );

      // 10c. Different data dir -> rejects as another AnY instance
      await assert.rejects(
        connectWithMock(
          { app: 'AI Bridge', version: '2.9.2', api_revision: 3 },
          { install: cliInstallDir, data: otherDataDir }
        ),
        /端口上已有另一份 AnY/
      );

      // 10d. Incompatible api_revision -> rejects
      await assert.rejects(
        connectWithMock(
          { app: 'AI Bridge', version: '2.9.99', api_revision: 99 },
          { install: cliInstallDir, data: fakeData }
        ),
        /本机核心版本与桌面端不一致/
      );

      // 11. Transient TimeoutError during /api/server/info probe retries once instead of jumping ports
      let probeCount = 0;
      const mockedRetry = loadCore({
        net: {
          fetch: async url => {
            const u = new URL(url);
            if (u.pathname === '/api/server/info') {
              probeCount++;
              if (probeCount === 1) {
                const err = new Error('timed out');
                err.name = 'TimeoutError';
                throw err;
              }
              return { ok: true, json: async () => ({ app: 'AI Bridge', version: '2.9.2', api_revision: 3 }) };
            }
            if (u.pathname === '/') {
              return { ok: true, text: async () => '<meta name="rt-token" content="tok123">' };
            }
            if (u.pathname === '/api/server/runtime') {
              return { ok: true, json: async () => ({ install: coreExe, data: fakeData }) };
            }
            throw Error('unexpected ' + u.pathname);
          },
        },
      });
      const retryInstance = mockedRetry.createCore({ isPackaged: true, getPath: () => tmp });
      await retryInstance.connect();
      assert.equal(retryInstance.port, 8765);
      assert.equal(probeCount, 2);

      // 12. If a spawned child on basePort becomes unresponsive and discovery moves to basePort+1,
      // connectAttempt kills/clears the stale child and spawns on the newly selected port.
      const EventEmitter = require('node:events');
      const net = require('node:net');
      const childProcess = require('node:child_process');
      const origSpawn = childProcess.spawn;
      const spawnedPorts = [];
      const spawnedEnvs = [];
      let fakeChildren = [];
      const oldPortEnv = process.env.ROUNDTABLE_PORT;
      const oldBundleEnv = process.env.ANY_ACTIVE_BUNDLE_DIR;
      process.env.ROUNDTABLE_PORT = '19765';
      process.env.ANY_ACTIVE_BUNDLE_DIR = path.join(fakeData, 'app', 'release-2.8.88-stale');
      let baseUnresponsive = false;
      const hungSockets = new Set();
      const hungServer = net.createServer(sock => {
        hungSockets.add(sock);
        sock.on('close', () => hungSockets.delete(sock));
        sock.on('error', () => {});
      });
      await new Promise(resolve => hungServer.listen(19765, '127.0.0.1', resolve));
      childProcess.spawn = (_cmd, _args, opts) => {
        const proc = new EventEmitter();
        proc.killed = false;
        proc.kill = () => {
          proc.killed = true;
          process.nextTick(() => proc.emit('exit', null, 'SIGTERM'));
        };
        spawnedPorts.push(Number(opts.env.ROUNDTABLE_PORT));
        spawnedEnvs.push(opts.env);
        fakeChildren.push(proc);
        return proc;
      };
      try {
        const mockedRespawn = loadCore({
          net: {
            fetch: async url => {
              const u = new URL(url);
              const p = Number(u.port);
              if (u.pathname === '/api/server/info') {
                if (p === 19765) {
                  if (baseUnresponsive) {
                    const err = new Error('timed out');
                    err.name = 'TimeoutError';
                    throw err;
                  }
                  if (!spawnedPorts.includes(19765)) throw new Error('net::ERR_CONNECTION_REFUSED');
                }
                if (p === 19766 && !spawnedPorts.includes(19766)) {
                  throw new Error('net::ERR_CONNECTION_REFUSED');
                }
                return { ok: true, json: async () => ({ app: 'AI Bridge', version: '2.9.2', api_revision: 3 }) };
              }
              if (u.pathname === '/') {
                return { ok: true, text: async () => '<meta name="rt-token" content="tok123">' };
              }
              if (u.pathname === '/api/server/runtime') {
                return { ok: true, json: async () => ({ install: coreExe, data: fakeData }) };
              }
              throw Error('unexpected ' + u.pathname);
            },
          },
        });
        const inst = mockedRespawn.createCore({ isPackaged: true, getPath: () => tmp });
        await inst.connect();
        assert.equal(inst.port, 19765);
        baseUnresponsive = true;
        await inst.connect();
        assert.equal(inst.port, 19766);
        assert.deepEqual(spawnedPorts, [19765, 19766]);
        assert.equal(spawnedEnvs[0].ANY_ACTIVE_BUNDLE_DIR, undefined, 'coreEnvironment must strip inherited ANY_ACTIVE_BUNDLE_DIR');
        assert.equal(spawnedEnvs[1].ANY_ACTIVE_BUNDLE_DIR, undefined, 'coreEnvironment must strip inherited ANY_ACTIVE_BUNDLE_DIR');
        assert.equal(fakeChildren[0].killed, true);

        // 13. Proxy error on free port falls back to direct loopback probe and does not misreport occupancy.
        const freeServer = net.createServer();
        await new Promise(resolve => freeServer.listen(0, '127.0.0.1', resolve));
        const freePort = freeServer.address().port;
        await new Promise(resolve => freeServer.close(resolve));
        process.env.ROUNDTABLE_PORT = String(freePort);
        let proxyProbeCount = 0;
        const mockedProxy = loadCore({
          net: {
            fetch: async url => {
              const u = new URL(url);
              if (u.pathname === '/api/server/info') {
                proxyProbeCount++;
                throw new Error('net::ERR_PROXY_CONNECTION_FAILED');
              }
              throw Error('unexpected ' + u.pathname);
            },
          },
        });
        const proxyInst = mockedProxy.createCore({ isPackaged: true, getPath: () => tmp });
        const abortCtrl = new AbortController();
        setTimeout(() => abortCtrl.abort(), 80);
        await assert.rejects(
          proxyInst.connect({ signal: abortCtrl.signal }),
          err => err && err.name === 'AbortError'
        );
        assert.equal(proxyProbeCount, 1, 'Direct loopback probe must recognize free port without scanning 35 ports');
        assert.equal(proxyInst.port, freePort);

        // 14. shutdown() terminates a managed child and clears child tracking.
        proxyInst.shutdown();
        assert.equal(proxyInst.hasManagedChild(), false);
      } finally {
        for (const s of hungSockets) s.destroy();
        await new Promise(resolve => hungServer.close(resolve));
        childProcess.spawn = origSpawn;
        if (oldPortEnv === undefined) delete process.env.ROUNDTABLE_PORT;
        else process.env.ROUNDTABLE_PORT = oldPortEnv;
        if (oldBundleEnv === undefined) delete process.env.ANY_ACTIVE_BUNDLE_DIR;
        else process.env.ANY_ACTIVE_BUNDLE_DIR = oldBundleEnv;
      }
    } finally {
      Object.defineProperty(process, 'resourcesPath', { value: oldRes2, configurable: true });
      Object.defineProperty(process, 'execPath', { value: oldExec2, configurable: true });
    }
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

test().then(
  () => console.log('bundle-hot-restart checks passed'),
  err => { console.error(err); process.exitCode = 1; }
);
