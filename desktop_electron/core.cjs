const crypto = require('node:crypto');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { setTimeout: delay } = require('node:timers/promises');
const { net } = require('electron');

function readDistribution(app) {
  if (!app.isPackaged) return null;
  const metaPath = path.join(process.resourcesPath, 'distribution.json');
  try {
    if (fs.existsSync(metaPath)) {
      const parsed = JSON.parse(fs.readFileSync(metaPath, 'utf8'));
      if (parsed && typeof parsed === 'object') return parsed;
    }
  } catch { /* ignore unreadable distribution metadata */ }
  return null;
}

function isMsixRuntime(app, distribution) {
  if (process.platform !== 'win32' || !app.isPackaged) return false;
  if (process.windowsStore === true) return true;
  if (distribution?.format === 'msix' || distribution?.channel === 'microsoft_store') return true;
  return /[\\/]windowsapps[\\/]/i.test(process.execPath || '');
}

function hasExistingUserData(dir) {
  if (!dir || !fs.existsSync(dir)) return false;
  return ['meetings', 'devices.json', 'connections.json', 'agent_settings.json'].some(
    entry => fs.existsSync(path.join(dir, entry))
  );
}

function ensureMsixDataDir(homeDir, localAppDataDir) {
  // Store MSIX data in a non-virtualized user folder so it survives uninstall/reinstall
  // and stays visible to external CLIs (Claude Code, Codex, Gemini CLI, AnY CLI).
  const target = path.join(homeDir, '.any', 'data');
  if (!fs.existsSync(target)) {
    const legacy = localAppDataDir ? path.join(localAppDataDir, 'Programs', 'AnY', 'data') : '';
    if (legacy && hasExistingUserData(legacy)) {
      try {
        fs.mkdirSync(path.dirname(target), { recursive: true });
        fs.cpSync(legacy, target, { recursive: true, errorOnExist: false });
      } catch {
        fs.mkdirSync(target, { recursive: true });
      }
    } else {
      fs.mkdirSync(target, { recursive: true });
    }
  }
  return target;
}

function locateCore(app) {
  const root = path.resolve(__dirname, '..');
  const cwd = app.isPackaged ? path.join(process.resourcesPath, 'core') : root;
  const script = path.join(root, 'roundtable.py');
  const executable = path.join(cwd, process.platform === 'win32' ? 'AnYCore.exe' : 'AnYCore');
  const distribution = readDistribution(app);
  const msix = isMsixRuntime(app, distribution);
  const support = path.join(app.getPath('home'), 'Library', 'Application Support');
  const macData = path.join(support, 'AnY');
  const legacyMacData = path.join(support, 'Cojam');
  const localAppData = process.env.LOCALAPPDATA || path.join(app.getPath('home'), 'AppData', 'Local');
  const msixHome = process.env.ANY_HOME_DIR || app.getPath('home');
  const windowsData = msix
    ? ensureMsixDataDir(msixHome, localAppData)
    : path.join(path.dirname(process.execPath), 'data');
  const portable = process.env.PORTABLE_EXECUTABLE_DIR;
  const defaultData = !app.isPackaged ? path.join(root, 'data')
    : portable ? path.join(portable, 'data')
    : process.platform === 'darwin' ? (!fs.existsSync(macData) && fs.existsSync(legacyMacData) ? legacyMacData : macData)
    : windowsData;
  const versionFile = app.isPackaged
    ? path.join(process.resourcesPath, 'version.py') : path.join(root, 'bridge', 'version.py');
  return {
    cwd,
    executable: app.isPackaged ? executable : (process.env.ROUNDTABLE_PYTHON?.trim() ||
      (process.platform === 'win32' ? 'python' : 'python3')),
    args: app.isPackaged ? [] : [script],
    install: app.isPackaged ? executable : root,
    data: path.resolve(cwd, process.env.ROUNDTABLE_LOG_DIR || defaultData),
    versionFile,
    distribution,
    isMsix: msix,
  };
}

function samePath(left, right) {
  if (!left || !right) return false;
  const normalize = value => {
    const canonical = fs.realpathSync.native(value);
    return process.platform === 'win32' ? canonical.toLowerCase() : canonical;
  };
  try { return normalize(left) === normalize(right); }
  catch { return false; }
}

function coreEnvironment(app, location, port) {
  const env = { ...process.env, ROUNDTABLE_NO_BROWSER: '1', ROUNDTABLE_OWNER_LIFECYCLE: '1',
    ROUNDTABLE_LOG_DIR: location.data, ROUNDTABLE_PORT: String(port),
    PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8:replace' };
  delete env.ANY_ACTIVE_BUNDLE_DIR;
  if (app.isPackaged) env.ROUNDTABLE_CORE_BOOT_LOG = '1';
  if (location.isMsix || location.distribution?.channel === 'microsoft_store') {
    env.ANY_DISTRIBUTION_CHANNEL = location.distribution?.channel || 'microsoft_store';
    if (location.distribution?.storeUrl) env.ANY_STORE_URL = location.distribution.storeUrl;
  }
  if (process.platform === 'darwin') {
    const home = app.getPath('home');
    env.PATH = [
      path.join(home, '.local', 'bin'), path.join(home, '.npm-global', 'bin'),
      '/opt/homebrew/bin', '/usr/local/bin', env.PATH || '/usr/bin:/bin',
    ].join(path.delimiter);
    if (app.isPackaged && !env.SSL_CERT_FILE && !env.SSL_CERT_DIR) {
      env.SSL_CERT_FILE = path.join(location.cwd, 'ca.pem');
    }
  }
  return env;
}

function parseVersionMeta(versionFile) {
  const text = fs.readFileSync(versionFile, 'utf8');
  const version = /^VERSION\s*=\s*"([^"]+)"/m.exec(text)?.[1];
  const revision = Number(/^API_REVISION\s*=\s*(\d+)/m.exec(text)?.[1]);
  const abiMatch = /^RUNTIME_ABI\s*=\s*(\d+)/m.exec(text);
  const runtimeAbi = abiMatch ? Number(abiMatch[1]) : 1;
  return { version, revision, runtimeAbi };
}

function readBundleStateFile(dataDir) {
  const statePath = path.join(dataDir, 'app', 'state.json');
  try {
    if (!fs.existsSync(statePath)) return null;
    const parsed = JSON.parse(fs.readFileSync(statePath, 'utf8'));
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

function writeBundleStateAtomic(dataDir, state) {
  const appDir = path.join(dataDir, 'app');
  fs.mkdirSync(appDir, { recursive: true });
  const target = path.join(appDir, 'state.json');
  const tmp = path.join(appDir, `.state-${process.pid}-${Date.now()}.tmp`);
  try {
    fs.writeFileSync(tmp, JSON.stringify(state, null, 2) + '\n', 'utf8');
    fs.renameSync(tmp, target);
  } catch (error) {
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
    throw error;
  }
}

function isSafeRelPath(rel) {
  if (typeof rel !== 'string' || !rel || rel.startsWith('/') || rel.includes('\\') || rel.includes(':')) return null;
  const parts = rel.split('/');
  if (!parts.length || parts.some(p => !p || p === '.' || p === '..')) return null;
  return parts;
}

function parseVersionParts(raw) {
  const text = String(raw || '').trim();
  if (!text) return null;
  const parts = text.split('.');
  if (!parts.every(part => /^\d+$/.test(part))) return null;
  return parts.map(Number);
}

function compareVersions(left, right) {
  const a = parseVersionParts(left);
  const b = parseVersionParts(right);
  if (!a || !b) return null;
  const len = Math.max(a.length, b.length);
  for (let i = 0; i < len; i++) {
    const av = a[i] || 0;
    const bv = b[i] || 0;
    if (av !== bv) return av > bv ? 1 : -1;
  }
  return 0;
}

function isNewerBundleVersion(bundleVersion, baseVersion) {
  if (!baseVersion) return true;
  const cmp = compareVersions(bundleVersion, baseVersion);
  return cmp !== null && cmp > 0;
}

function isValidGenerationDir(appDir, entry, expectedAbi, baseVersion = '') {
  if (!entry || typeof entry !== 'object') return null;
  const dirName = String(entry.dir || '');
  if (!/^release-[0-9A-Za-z._-]+$/.test(dirName)) return null;
  if (entry.runtime_abi !== expectedAbi) return null;
  if (!isNewerBundleVersion(entry.version, baseVersion)) return null;
  const genDir = path.join(appDir, dirName);
  const completeFile = path.join(genDir, '.complete');
  const versionFile = path.join(genDir, 'bridge', 'version.py');
  const indexFile = path.join(genDir, 'index.html');
  const bundleJson = path.join(genDir, 'BUNDLE.json');
  const checksumsFile = path.join(genDir, 'CHECKSUMS.json');
  for (const file of [completeFile, versionFile, indexFile, bundleJson, checksumsFile]) {
    try {
      const stat = fs.lstatSync(file);
      if (!stat.isFile() || stat.isSymbolicLink()) return null;
    } catch {
      return null;
    }
  }
  const recorded = fs.readFileSync(completeFile, 'utf8').trim().toLowerCase();
  const expectedSha = String(entry.sha256 || '').trim().toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(expectedSha) || recorded !== expectedSha) return null;
  try {
    const meta = JSON.parse(fs.readFileSync(bundleJson, 'utf8'));
    if (meta?.app !== 'AnY' || meta?.runtime_abi !== expectedAbi) return null;
    if (!isNewerBundleVersion(meta?.version, baseVersion)) return null;
    const checksums = JSON.parse(fs.readFileSync(checksumsFile, 'utf8'));
    if (!checksums || typeof checksums !== 'object' || Array.isArray(checksums)) return null;
    for (const required of ['BUNDLE.json', 'index.html', 'bridge/version.py']) {
      if (!(required in checksums)) return null;
    }
    if (fs.lstatSync(genDir).isSymbolicLink()) return null;
    const allowed = new Set([...Object.keys(checksums), '.complete', 'CHECKSUMS.json']);
    const pending = [''];
    while (pending.length) {
      const dir = pending.pop();
      for (const entry of fs.readdirSync(path.join(genDir, dir), { withFileTypes: true })) {
        const rel = dir ? dir + '/' + entry.name : entry.name;
        if (entry.isSymbolicLink()) return null;
        if (entry.isDirectory()) pending.push(rel);
        else if (!entry.isFile() || !allowed.has(rel)) return null;
      }
    }
    const genReal = fs.realpathSync(genDir);
    for (const [rel, expectedFileSha] of Object.entries(checksums)) {
      if (rel === '.complete' || rel === 'CHECKSUMS.json') return null;
      const parts = isSafeRelPath(rel);
      const shaHex = String(expectedFileSha || '').trim().toLowerCase();
      if (!parts || !/^[0-9a-f]{64}$/.test(shaHex)) return null;
      const target = path.join(genDir, ...parts);
      const stat = fs.lstatSync(target);
      if (!stat.isFile() || stat.isSymbolicLink()) return null;
      const real = fs.realpathSync(target);
      if (real !== genReal && !real.startsWith(genReal + path.sep)) return null;
      const actual = crypto.createHash('sha256').update(fs.readFileSync(real)).digest('hex');
      if (actual !== shaHex) return null;
    }
  } catch {
    return null;
  }
  return { genDir, versionFile };
}

function resolveBundleState(dataDir, baseVersionFile, baseAssetsDir, options = {}) {
  const fallback = { isBundle: false, versionFile: baseVersionFile, assetsDir: baseAssetsDir };
  if (!options.isPackaged || options.isMsix || !dataDir) return fallback;
  let baseMeta;
  try {
    baseMeta = parseVersionMeta(baseVersionFile);
  } catch {
    return fallback;
  }
  const state = readBundleStateFile(dataDir);
  if (!state) return fallback;
  const appDir = path.join(dataDir, 'app');
  const pending = state.pending;
  const attemptsBlocked = Boolean(
    state.active && pending && pending.dir === state.active.dir && Number(pending.attempts || 0) >= 2
  );
  if (state.active && !attemptsBlocked) {
    const valid = isValidGenerationDir(appDir, state.active, baseMeta.runtimeAbi, baseMeta.version);
    if (valid) return { isBundle: true, versionFile: valid.versionFile, assetsDir: valid.genDir };
  }
  if (state.previous) {
    const prevValid = isValidGenerationDir(appDir, state.previous, baseMeta.runtimeAbi, baseMeta.version);
    if (prevValid) return { isBundle: true, versionFile: prevValid.versionFile, assetsDir: prevValid.genDir };
  }
  return fallback;
}

function rollbackPendingBundle(dataDir, baseVersionFile) {
  if (!dataDir) return false;
  let baseMeta;
  try {
    baseMeta = parseVersionMeta(baseVersionFile);
  } catch {
    return false;
  }
  const state = readBundleStateFile(dataDir);
  if (!state || !state.active || !state.pending || state.pending.dir !== state.active.dir) return false;
  const appDir = path.join(dataDir, 'app');
  const prev = state.previous;
  const prevValid = isValidGenerationDir(appDir, prev, baseMeta.runtimeAbi, baseMeta.version);
  const nextState = {
    active: prevValid ? prev : null,
    previous: null,
    pending: null,
  };
  try {
    writeBundleStateAtomic(dataDir, nextState);
    return true;
  } catch {
    return false;
  }
}

const PORT_SCAN_BUDGET_MS = 15000;

function isRefusedError(error) {
  const text = `${error?.code || ''} ${error?.message || ''}`;
  return /(?:ECONNREFUSED|ERR_CONNECTION_REFUSED|ERR_ADDRESS_UNREACHABLE)/.test(text);
}

function isAbortError(error) {
  return error?.name === 'AbortError' || error?.code === 'ABORT_ERR';
}

function isProxyOrNetworkStackError(error) {
  const text = `${error?.code || ''} ${error?.message || ''}`;
  return /net::ERR_(?:PROXY_|TUNNEL_|FAILED|CONNECTION_FAILED|CONNECTION_ABORTED|CONNECTION_RESET|EMPTY_RESPONSE|INVALID_HTTP_RESPONSE)/.test(text);
}

function combineSignals(outer, timeoutMs) {
  const timeout = AbortSignal.timeout(timeoutMs);
  if (!outer) return timeout;
  if (typeof AbortSignal.any === 'function') return AbortSignal.any([outer, timeout]);
  const controller = new AbortController();
  const abort = reason => { if (!controller.signal.aborted) controller.abort(reason); };
  if (outer.aborted) abort(outer.reason);
  else outer.addEventListener('abort', () => abort(outer.reason), { once: true });
  timeout.addEventListener('abort', () => abort(timeout.reason), { once: true });
  return controller.signal;
}

function makeAbortError() {
  const err = Error('已取消连接本机核心。');
  err.name = 'AbortError';
  return err;
}

function probeLoopbackHttp(targetPort, timeoutMs = 1500, outerSignal = null) {
  return new Promise(resolve => {
    if (outerSignal?.aborted) {
      resolve({ state: 'aborted', info: null });
      return;
    }
    let settled = false;
    const done = value => {
      if (settled) return;
      settled = true;
      if (outerSignal) outerSignal.removeEventListener('abort', onAbort);
      resolve(value);
    };
    const req = http.request({
      hostname: '127.0.0.1',
      port: targetPort,
      path: '/api/server/info',
      method: 'GET',
      agent: false,
      timeout: timeoutMs,
      headers: { 'Cache-Control': 'no-store' },
    }, res => {
      const chunks = [];
      let total = 0;
      res.on('data', chunk => {
        total += chunk.length;
        if (total <= 65536) chunks.push(chunk);
      });
      res.on('end', () => {
        if (res.statusCode !== 200) {
          done({ state: 'occupied', info: null });
          return;
        }
        try {
          const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
          if (parsed?.app === 'AI Bridge') done({ state: 'any', info: parsed });
          else done({ state: 'occupied', info: null });
        } catch {
          done({ state: 'occupied', info: null });
        }
      });
      res.on('error', () => done({ state: 'occupied', info: null }));
    });
    const onAbort = () => {
      req.destroy();
      done({ state: 'aborted', info: null });
    };
    if (outerSignal) outerSignal.addEventListener('abort', onAbort, { once: true });
    req.on('timeout', () => {
      req.destroy();
      done({ state: 'occupied', info: null });
    });
    req.on('error', err => {
      if (outerSignal?.aborted) done({ state: 'aborted', info: null });
      else if (isRefusedError(err)) done({ state: 'free', info: null });
      else done({ state: 'occupied', info: null });
    });
    req.end();
  });
}

function killChildTree(proc) {
  if (!proc) return;
  const pid = proc.pid;
  if (Number.isInteger(pid) && pid > 0) {
    if (process.platform === 'win32') {
      try {
        const killer = spawn('taskkill', ['/F', '/T', '/PID', String(pid)], {
          windowsHide: true,
          stdio: 'ignore',
        });
        killer.on('error', () => {});
        killer.unref?.();
      } catch { /* fall back to proc.kill() below */ }
    } else {
      try {
        process.kill(-pid, 'SIGTERM');
      } catch { /* process group may not exist; fall back to proc.kill() below */ }
    }
  }
  try { proc.kill(); } catch {}
}

function createCore(app) {
  const location = locateCore(app);
  const defaultAssetsDir = app.isPackaged ? path.join(process.resourcesPath, 'ui') : path.resolve(__dirname, '..');
  let currentBundle = resolveBundleState(location.data, location.versionFile, defaultAssetsDir, {
    isPackaged: app.isPackaged, isMsix: location.isMsix,
  });
  const basePort = Number(process.env.ROUNDTABLE_PORT || '8765');
  if (!Number.isInteger(basePort) || basePort < 1 || basePort > 65535) throw Error('AnY 本机端口无效。');
  let port = basePort;
  let origin = `http://127.0.0.1:${port}`;
  let token = '';
  let child;
  let childPort = null;
  let childError;
  let activeConnectController = null;
  const proxyAgent = new http.Agent({ keepAlive: true, maxSockets: 32, maxFreeSockets: 16 });
  const logPath = path.join(location.data, 'bridge.log');
  const bootLogPath = path.join(location.data, 'any.log');

  function setPort(nextPort) {
    port = nextPort;
    origin = `http://127.0.0.1:${port}`;
  }

  function request(route, options = {}) {
    // Assign pathname/search independently so a route can never replace the core origin.
    const url = new URL(origin + route);
    if (url.origin !== origin || !route.startsWith('/')) throw Error('AnY 本机请求地址无效。');
    const headers = new Headers(options.headers);
    if (token) headers.set('X-RT-Token', token);
    // Keep loopback response streaming off Node's Undici HTTP parser.
    return net.fetch(url.href, { ...options, headers, redirect: 'error', cache: 'no-store', credentials: 'omit',
      signal: options.signal || AbortSignal.timeout(3000) });
  }

  // Dedicated Node loopback HTTP transport for renderer /api/* and /files/* traffic.
  // Bypasses Chromium's 6-connection per-origin HTTP/1.1 socket pool so SSE streams
  // and slow cloud/discovery calls never head-of-line block local settings/device reads.
  function proxyRequest(route, options = {}) {
    const url = new URL(origin + route);
    if (url.origin !== origin || !route.startsWith('/')) throw Error('AnY 本机请求地址无效。');
    const method = String(options.method || 'GET').toUpperCase();
    const body = options.body;
    const reqHeaders = {};
    if (options.headers) {
      for (const [k, v] of new Headers(options.headers).entries()) {
        reqHeaders[k] = v;
      }
    }
    if (token) reqHeaders['x-rt-token'] = token;
    if (body !== undefined && body !== null && !('content-length' in reqHeaders)) {
      reqHeaders['content-length'] = String(Buffer.byteLength(body));
    }
    const signal = options.signal || null;
    return new Promise((resolve, reject) => {
      if (signal?.aborted) {
        reject(makeAbortError());
        return;
      }
      let settled = false;
      const req = http.request({
        hostname: '127.0.0.1',
        port,
        path: url.pathname + url.search,
        method,
        headers: reqHeaders,
        agent: proxyAgent,
      }, res => {
        if (settled) { res.resume(); return; }
        settled = true;
        if (signal) signal.removeEventListener('abort', onAbort);
        const respHeaders = new Headers();
        for (const [name, value] of Object.entries(res.headers || {})) {
          if (value === undefined) continue;
          const lower = name.toLowerCase();
          if (lower === 'set-cookie' || lower === 'connection' || lower === 'keep-alive' || lower === 'transfer-encoding') continue;
          if (Array.isArray(value)) {
            for (const item of value) respHeaders.append(name, item);
          } else {
            respHeaders.set(name, String(value));
          }
        }
        const statusCode = res.statusCode || 502;
        if (method === 'HEAD' || statusCode === 204 || statusCode === 304) {
          res.resume();
          resolve(new Response(null, { status: statusCode, headers: respHeaders }));
          return;
        }
        const stream = new ReadableStream({
          start(controller) {
            const onStreamAbort = () => {
              res.destroy();
              try { controller.close(); } catch {}
            };
            if (signal) {
              if (signal.aborted) { onStreamAbort(); return; }
              signal.addEventListener('abort', onStreamAbort, { once: true });
            }
            res.on('data', chunk => {
              try { controller.enqueue(chunk); } catch { res.destroy(); }
            });
            res.on('end', () => {
              if (signal) signal.removeEventListener('abort', onStreamAbort);
              try { controller.close(); } catch {}
            });
            res.on('error', err => {
              if (signal) signal.removeEventListener('abort', onStreamAbort);
              try { controller.error(err); } catch {}
            });
          },
          cancel() {
            res.destroy();
            req.destroy();
          },
        });
        resolve(new Response(stream, { status: statusCode, headers: respHeaders }));
      });
      const onAbort = () => {
        req.destroy();
        if (!settled) {
          settled = true;
          reject(makeAbortError());
        }
      };
      if (signal) signal.addEventListener('abort', onAbort, { once: true });
      req.on('error', err => {
        if (signal) signal.removeEventListener('abort', onAbort);
        if (!settled) {
          settled = true;
          reject(err);
        }
      });
      if (body !== undefined && body !== null) req.end(body);
      else req.end();
    });
  }

  async function identity({ starting = false, signal = null } = {}) {
    if (signal?.aborted) throw makeAbortError();
    const timeoutMs = starting ? 750 : 1800;
    const attempts = starting ? 1 : 2;
    let response;
    for (let attempt = 0; attempt < attempts; attempt++) {
      try {
        response = await request('/api/server/info', { signal: combineSignals(signal, timeoutMs) });
        break;
      } catch (error) {
        if (signal?.aborted) throw makeAbortError();
        if (isRefusedError(error) || (starting && error.name === 'TimeoutError')) return null;
        if (error.name === 'TimeoutError' && attempt + 1 < attempts) continue;
        // Bypass Chromium proxy/network stack to distinguish free ports from real occupancy.
        if (isProxyOrNetworkStackError(error) || error.name === 'TimeoutError') {
          const direct = await probeLoopbackHttp(port, starting ? 750 : 1200, signal);
          if (direct.state === 'aborted') throw makeAbortError();
          if (direct.state === 'free') return null;
          if (direct.state === 'any') return direct.info;
        }
        const err = Error(`无法连接本机端口 ${port}，请检查是否被其他程序占用。`);
        err.portOccupied = true;
        throw err;
      }
    }
    if (!response.ok) {
      const err = Error(`本机端口 ${port} 已被其他程序占用。`);
      err.portOccupied = true;
      throw err;
    }
    const info = await response.json().catch(() => null);
    if (info?.app !== 'AI Bridge') {
      const err = Error(`本机端口 ${port} 已被其他程序占用。`);
      err.portOccupied = true;
      throw err;
    }
    return info;
  }

  async function pickAvailablePort({ signal = null } = {}) {
    const maxAttempts = 35;
    const scanDeadline = Date.now() + PORT_SCAN_BUDGET_MS;
    for (let offset = 0; offset < maxAttempts; offset++) {
      if (signal?.aborted) throw makeAbortError();
      if (offset > 0 && Date.now() >= scanDeadline) {
        setPort(basePort);
        throw Error(`本机端口探测超时（${basePort}-${Math.min(65535, basePort + offset - 1)}）。请检查是否有残留 AnYCore 或代理拦截 127.0.0.1（日志：${bootLogPath}）。`);
      }
      const candidate = basePort + offset;
      if (candidate > 65535) break;
      setPort(candidate);
      try {
        const info = await identity({ signal });
        if (!info) return null;
        return info;
      } catch (error) {
        if (isAbortError(error) || signal?.aborted) throw makeAbortError();
        if (error && error.portOccupied) continue;
        throw error;
      }
    }
    setPort(basePort);
    throw Error(`本机端口 ${basePort}-${Math.min(65535, basePort + maxAttempts - 1)} 均已被占用，请释放端口或结束残留 AnYCore 后重试。`);
  }

  async function connectAttempt(retryClosingChild = true, signal = null) {
    if (signal?.aborted) throw makeAbortError();
    token = '';
    currentBundle = resolveBundleState(location.data, location.versionFile, defaultAssetsDir, {
      isPackaged: app.isPackaged, isMsix: location.isMsix,
    });
    const { version, revision } = parseVersionMeta(currentBundle.versionFile);
    let info = null;
    if (child && childPort !== null) {
      setPort(childPort);
      try {
        info = await identity({ signal });
      } catch (error) {
        if (isAbortError(error) || signal?.aborted) throw makeAbortError();
        if (!error?.portOccupied) throw error;
      }
    }
    if (!info) info = await pickAvailablePort({ signal });
    if (!info) {
      // A heartbeat may fail just before the previous process reports its exit.
      // Retry discovery once after that process has actually released its resources.
      const previousChild = child;
      if (child && childPort !== port) {
        killChildTree(child);
        await waitChildExit(3000, signal);
        child = null;
        childPort = null;
      }
      if (signal?.aborted) throw makeAbortError();
      if (!child) {
        childError = null;
        childPort = port;
        child = spawn(location.executable, location.args, {
          cwd: location.cwd, windowsHide: true, stdio: 'ignore',
          detached: process.platform !== 'win32',
          env: coreEnvironment(app, location, port),
        });
        child.once('error', error => { childError = error; child = null; childPort = null; });
        child.once('exit', (code, signalName) => {
          childError = Error(`后台退出（${signalName || code}）。`);
          child = null;
          childPort = null;
        });
      }
      const deadline = Date.now() + 60000;
      while (!info && Date.now() < deadline) {
        if (signal?.aborted) throw makeAbortError();
        if (previousChild && !child && retryClosingChild) return connectAttempt(false, signal);
        if (childError) throw Error(`无法启动 AnY 本机核心。 ${childError.message}（日志：${bootLogPath}）`);
        await delay(250, undefined, signal ? { signal } : undefined).catch(err => {
          if (isAbortError(err) || signal?.aborted) throw makeAbortError();
          throw err;
        });
        // The port can accept TCP before the core starts serving HTTP.
        info = await identity({ starting: true, signal });
      }
      if (!info) throw Error(`AnY 本机核心启动超时。请查看日志后重试（${bootLogPath} / ${logPath}）。`);
    }
    if (signal?.aborted) throw makeAbortError();
    if (!version || !Number.isSafeInteger(revision) || info.api_revision !== revision) {
      throw Error('本机核心版本与桌面端不一致。请先退出旧版 AnY，再重试。');
    }
    const page = await request('/', { signal: combineSignals(signal, 3000) });
    const credential = page.ok && /name="rt-token" content="([a-zA-Z0-9_-]+)"/.exec(await page.text())?.[1];
    if (!credential || credential === '__RT_TOKEN__') throw Error('无法验证本机核心身份。');
    const response = await request('/api/server/runtime', {
      headers: { 'X-RT-Token': credential },
      signal: combineSignals(signal, 3000),
    });
    const runtime = response.ok && await response.json();
    if (!samePath(runtime?.data, location.data)) {
      throw Error('端口上已有另一份 AnY。请先退出它，再打开当前桌面应用。');
    }
    // Reject minor version drift only for cores launched from this installation;
    // independent shells (e.g. CLI) sharing the same data directory interoperate by api_revision.
    if (samePath(runtime?.install, location.install) && info.version !== version) {
      throw Error('本机核心版本与桌面端不一致。请先退出旧版 AnY，再重试。');
    }
    token = credential;
  }

  async function waitChildExit(timeoutMs = 15000, signal = null) {
    const deadline = Date.now() + timeoutMs;
    while (child && Date.now() < deadline && !signal?.aborted) {
      await delay(150);
    }
    if (child) {
      killChildTree(child);
      const killDeadline = Date.now() + 3000;
      while (child && Date.now() < killDeadline && !signal?.aborted) {
        await delay(100);
      }
    }
  }

  async function connect({ signal = null } = {}) {
    const localController = new AbortController();
    activeConnectController = localController;
    const onOuterAbort = () => localController.abort(signal.reason);
    if (signal?.aborted) localController.abort(signal.reason);
    else if (signal) signal.addEventListener('abort', onOuterAbort, { once: true });
    const mergedSignal = localController.signal;
    const beforeDir = currentBundle.isBundle ? path.basename(currentBundle.assetsDir) : null;
    try {
      await connectAttempt(true, mergedSignal);
    } catch (error) {
      if (isAbortError(error) || mergedSignal.aborted) throw makeAbortError();
      if (app.isPackaged && !location.isMsix) {
        const rolled = rollbackPendingBundle(location.data, location.versionFile);
        const afterBundle = resolveBundleState(location.data, location.versionFile, defaultAssetsDir, {
          isPackaged: app.isPackaged, isMsix: location.isMsix,
        });
        const afterDir = afterBundle.isBundle ? path.basename(afterBundle.assetsDir) : null;
        if (rolled || afterDir !== beforeDir) {
          if (child) {
            killChildTree(child);
            await waitChildExit(3000, mergedSignal);
          }
          child = null;
          childPort = null;
          childError = null;
          await connectAttempt(true, mergedSignal);
          return;
        }
      }
      throw error;
    } finally {
      if (signal) signal.removeEventListener('abort', onOuterAbort);
      if (activeConnectController === localController) activeConnectController = null;
    }
  }

  function shutdown() {
    if (activeConnectController) {
      activeConnectController.abort();
      activeConnectController = null;
    }
    if (child) {
      const target = child;
      child = null;
      childPort = null;
      childError = null;
      killChildTree(target);
    }
  }

  async function restartForBundleUpdate() {
    if (child) {
      await waitChildExit(15000);
    } else {
      const deadline = Date.now() + 15000;
      let stopped = false;
      while (Date.now() < deadline) {
        try {
          const alive = await identity();
          if (!alive) { stopped = true; break; }
        } catch (error) {
          if (!error?.portOccupied) { stopped = true; break; }
        }
        await delay(200);
      }
      if (!stopped) {
        try {
          if (await identity()) throw Error('本机核心由外部启动，请关闭旧窗口或终端后重新打开。');
        } catch (err) {
          if (err.message.includes('外部启动') || err.portOccupied) {
            throw Error('本机核心由外部启动，请关闭旧窗口或终端后重新打开。');
          }
        }
      }
    }
    child = null;
    childPort = null;
    childError = null;
    token = '';
    await connect();
  }

  // The renderer and Chromium fetch share a per-origin socket pool. A full
  // queue must not evict a healthy workspace. Probe only the pinned loopback
  // port, with the same authenticated lease and no redirects or proxy.
  function confirmLease(tab) {
    const body = JSON.stringify({ tab, action: 'open', instance: tab });
    return new Promise((resolve, reject) => {
      const req = http.request({
        hostname: '127.0.0.1', port, path: '/api/ui/session', method: 'POST',
        agent: false, signal: AbortSignal.timeout(4000),
        headers: { 'X-RT-Token': token, 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) },
      }, response => {
        response.resume();
        if (response.statusCode === 200) resolve();
        else reject(Error('HTTP ' + response.statusCode));
      });
      req.on('error', reject);
      req.end(body);
    });
  }

  function checkHealth(signal = null) {
    return new Promise((resolve, reject) => {
      const req = http.get({
        hostname: '127.0.0.1', port, path: '/api/server/health', agent: false,
        signal: combineSignals(signal, 4000), headers: token ? { 'X-RT-Token': token } : {},
      }, response => {
        let body = '';
        response.setEncoding('utf8');
        response.on('data', chunk => { body += chunk; });
        response.on('error', reject);
        response.on('end', () => {
          resolve({
            status: response.statusCode || 503,
            contentType: response.headers['content-type'] || 'application/json; charset=utf-8',
            body,
          });
        });
      });
      req.on('error', reject);
    });
  }

  function backgroundActivity() {
    return new Promise((resolve, reject) => {
      const req = http.get({
        hostname: '127.0.0.1', port, path: '/api/server/activity', agent: false,
        signal: AbortSignal.timeout(2500), headers: { 'X-RT-Token': token },
      }, response => {
        if (response.statusCode !== 200) {
          response.resume();
          reject(Error(`HTTP ${response.statusCode}`));
          return;
        }
        let body = '';
        response.setEncoding('utf8');
        response.on('data', chunk => { body += chunk; });
        response.on('error', reject);
        response.on('end', () => {
          try {
            const { busy } = JSON.parse(body);
            if (typeof busy !== 'boolean') throw Error('后台任务状态无效');
            resolve(busy);
          } catch (error) { reject(error); }
        });
      });
      req.on('error', reject);
    });
  }

  async function lease(tab, action) {
    const response = await request('/api/ui/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tab, action, instance: tab }),
    });
    await response.arrayBuffer();
    if (!response.ok) throw Error('无法连接本机核心，请重试。');
  }

  return {
    connect, lease, confirmLease, checkHealth, backgroundActivity, request, proxyRequest, restartForBundleUpdate, shutdown,
    hasManagedChild: () => Boolean(child),
    activeAssetsDir: () => currentBundle.assetsDir,
    get origin() { return origin; },
    get port() { return port; },
    log: logPath,
  };
}

module.exports = {
  createCore,
  ensureMsixDataDir,
  isMsixRuntime,
  probeLoopbackHttp,
  readDistribution,
  resolveBundleState,
  rollbackPendingBundle,
};
