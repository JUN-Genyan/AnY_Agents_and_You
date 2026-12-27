import http from 'node:http';
import { createHmac } from 'node:crypto';
import {
  FRAME,
  INITIAL_WINDOW,
  MAX_FRAME_PAYLOAD,
  SLUG_RE,
  decodeFrame,
  encodeFrame,
  verifyLease,
} from './protocol.mjs';
import { acceptWebSocket } from './ws.mjs';

const STRIP_REQ_HEADERS = new Set([
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade',
  'forwarded', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto', 'x-real-ip',
]);

const STRIP_RESP_HEADERS = new Set([
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade',
]);

const HTTP_TOKEN_RE = /^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$/;
const CTRL_CHAR_RE = /[\r\n\x00]/;

const OFFLINE_HTML = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
  + '<title>AnY Host Offline</title>'
  + '<style>body{font-family:system-ui,-apple-system,sans-serif;background:#0f1117;color:#e6edf3;display:grid;place-items:center;min-height:100vh;margin:0;padding:24px}'
  + 'main{max-width:440px;background:#161b22;border:1px solid #30363d;border-radius:14px;padding:28px;text-align:center}'
  + 'h1{margin:0 0 10px;font-size:20px}p{margin:0 0 12px;color:#8b949e;line-height:1.6;font-size:14px}.zh{font-size:13px;opacity:.85;margin-bottom:0}</style>'
  + '<main><h1>This AnY host is currently offline</h1>'
  + '<p>Make sure the computer is awake, AnY is running, and Cloud Account is signed in. Refresh this page once the host is back online.</p>'
  + '<p class="zh">该 AnY 主机当前不在线。请确认电脑已开机、AnY 正在运行且云账号保持登录，恢复在线后刷新本页即可连接。</p></main></html>';

function normalizeHost(raw) {
  return String(raw || '').trim().toLowerCase().replace(/:\d+$/, '');
}

function extractClientIp(req, trustProxy) {
  const peer = String(req.socket.remoteAddress || '').replace(/^::ffff:/, '');
  if (trustProxy && (peer === '127.0.0.1' || peer === '::1')) {
    const realIp = String(req.headers['x-real-ip'] || '').trim();
    if (realIp) return realIp.slice(0, 64);
    const parts = String(req.headers['x-forwarded-for'] || '').split(',').map(s => s.trim()).filter(Boolean);
    if (parts.length) return parts[parts.length - 1].slice(0, 64);
  }
  return (peer || '0.0.0.0').slice(0, 64);
}

function rejectUpgrade(socket, status, text) {
  socket.write(`HTTP/1.1 ${status} ${text}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
  socket.destroy();
}

export function createRelayServer(options) {
  const baseDomain = normalizeHost(options.baseDomain);
  const gatewayDomain = normalizeHost(options.gatewayDomain).replace(/^\.+|\.+$/g, '');
  if (gatewayDomain && (gatewayDomain === baseDomain || gatewayDomain.length > 218 ||
      !/^(?:[a-z\d][a-z\d-]*\.)+[a-z]{2,63}$/.test(gatewayDomain))) {
    throw new Error('A distinct product gateway domain is required');
  }
  const signingSecret = String(options.signingSecret || '');
  const region = String(options.region || 'tw-asia-east1');
  const maxHosts = Number(options.maxHosts || 500);
  const maxStreamsPerHost = Number(options.maxStreamsPerHost || 64);
  const maxTotalStreams = Number(options.maxTotalStreams || 1024);
  const maxBodyBytes = Number(options.maxBodyBytes || 64 * 1024 * 1024);
  const maxHeaderBytes = Number(options.maxHeaderBytes || 32 * 1024);
  const maxUpgradesPerMin = Number(options.maxUpgradesPerMin || 60);
  const graceMs = Number(options.graceMs ?? 5 * 60 * 1000);
  const pingIntervalMs = Number(options.pingIntervalMs ?? 25_000);
  const pingTimeoutMs = Number(options.pingTimeoutMs ?? 60_000);
  const trustProxy = Boolean(options.trustProxy);

  if (!baseDomain || signingSecret.length < 32) {
    throw new Error('baseDomain and signingSecret (>=32 chars) are required');
  }

  /** @type {Map<string, TunnelSession>} */
  const tunnels = new Map();
  /** @type {Map<string, number>} */
  const graceUntil = new Map();
  /** @type {Map<string, number[]>} */
  const upgradeHits = new Map();
  let totalStreams = 0;
  const suffix = '.' + baseDomain;
  const gatewayHosts = new Map();
  function gatewayHost(slug) {
    const alias = createHmac('sha256', signingSecret).update('any-gateway-v1/' + slug).digest('hex').slice(0, 32);
    return alias + '.' + gatewayDomain;
  }

  function checkUpgradeRate(ip) {
    const now = Date.now();
    const cutoff = now - 60_000;
    const list = (upgradeHits.get(ip) || []).filter(ts => ts > cutoff);
    if (list.length >= maxUpgradesPerMin) {
      upgradeHits.set(ip, list);
      return false;
    }
    list.push(now);
    upgradeHits.set(ip, list);
    return true;
  }

  function parseSlugFromHost(host) {
    const h = normalizeHost(host);
    if (gatewayHosts.has(h)) return gatewayHosts.get(h);
    if (!h.endsWith(suffix)) return '';
    const slug = h.slice(0, -suffix.length);
    return SLUG_RE.test(slug) ? slug : '';
  }

  function isHostAllowed(domain) {
    const host = normalizeHost(domain);
    if (host === baseDomain) return true;
    const slug = parseSlugFromHost(host);
    if (!slug) return false;
    if (tunnels.has(slug)) return true;
    const until = graceUntil.get(slug) || 0;
    if (until > Date.now()) return true;
    dropGrace(slug);
    return false;
  }

  function dropGrace(slug) {
    graceUntil.delete(slug);
    if (gatewayDomain && !tunnels.has(slug)) gatewayHosts.delete(gatewayHost(slug));
  }

  class TunnelSession {
    constructor(ws, lease) {
      this.ws = ws;
      this.slug = lease.slug;
      this.acc = lease.acc;
      this.ins = lease.ins;
      this.expiresAtMs = lease.exp * 1000;
      this.lastSeenMs = Date.now();
      this.nextStreamId = 1;
      /** @type {Map<number, any>} */
      this.streams = new Map();
      this.closed = false;

      ws.on('binary', raw => this._onBinary(raw));
      ws.on('pong', () => { this.lastSeenMs = Date.now(); });
      ws.on('close', () => this.close());
    }

    send(type, streamId, payload = Buffer.alloc(0)) {
      if (this.closed) return false;
      return this.ws.sendBinary(encodeFrame(type, streamId, payload));
    }

    close(code = 1000) {
      if (this.closed) return;
      this.closed = true;
      if (tunnels.get(this.slug) === this) {
        tunnels.delete(this.slug);
        graceUntil.set(this.slug, Date.now() + graceMs);
      }
      for (const stream of this.streams.values()) {
        stream.abort(502, 'Host tunnel disconnected');
      }
      this.streams.clear();
      this.ws.close(code);
    }

    _onBinary(raw) {
      this.lastSeenMs = Date.now();
      let frame;
      try {
        frame = decodeFrame(raw);
      } catch {
        return this.close(1002);
      }
      const { type, streamId, payload } = frame;
      if (type === FRAME.PING) {
        this.send(FRAME.PONG, 0, payload);
        return;
      }
      if (type === FRAME.PONG) return;
      if (type === FRAME.LEASE_RENEW) {
        const renewed = verifyLease(payload.toString('utf8'), signingSecret);
        if (!renewed || renewed.slug !== this.slug || renewed.acc !== this.acc || renewed.ins !== this.ins) {
          return this.close(1008);
        }
        this.expiresAtMs = renewed.exp * 1000;
        this.send(FRAME.LEASE_ACK, 0);
        return;
      }
      const stream = this.streams.get(streamId);
      if (!stream) return;

      if (type === FRAME.WINDOW_UPDATE) {
        if (payload.length !== 4) return this.close(1002);
        const delta = payload.readUInt32BE(0);
        stream.onWindowUpdate(delta);
      } else if (type === FRAME.RESP_HEAD) {
        stream.onRespHead(payload);
      } else if (type === FRAME.RESP_BODY) {
        stream.onRespBody(payload);
      } else if (type === FRAME.RESP_END) {
        stream.onRespEnd();
      } else if (type === FRAME.STREAM_RESET) {
        stream.abort(502, 'Upstream reset');
      }
    }

    handleHttp(req, res, hostHeader) {
      if (this.closed || this.streams.size >= maxStreamsPerHost || totalStreams >= maxTotalStreams) {
        res.writeHead(503, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
        res.end('{"error":"relay_busy"}');
        return;
      }

      const reqPath = String(req.url || '/');
      const rawHeaders = req.rawHeaders || [];
      const forwardedHeaders = [];
      let headerBytes = reqPath.length;
      if (headerBytes > maxHeaderBytes) {
        res.writeHead(431, { 'Content-Type': 'application/json' });
        res.end('{"error":"headers_too_large"}');
        return;
      }
      for (let i = 0; i + 1 < rawHeaders.length; i += 2) {
        const key = rawHeaders[i];
        const val = rawHeaders[i + 1];
        const lower = key.toLowerCase();
        if (STRIP_REQ_HEADERS.has(lower)) continue;
        if (lower === 'host') continue;
        headerBytes += key.length + val.length + 4;
        if (headerBytes > maxHeaderBytes) {
          res.writeHead(431, { 'Content-Type': 'application/json' });
          res.end('{"error":"headers_too_large"}');
          return;
        }
        forwardedHeaders.push([key, val]);
      }
      const clientIp = extractClientIp(req, trustProxy);
      forwardedHeaders.push(['Host', hostHeader]);
      forwardedHeaders.push(['X-Forwarded-Proto', 'https']);
      forwardedHeaders.push(['X-Forwarded-Host', hostHeader]);
      forwardedHeaders.push(['X-Forwarded-For', clientIp]);

      const reqMeta = Buffer.from(JSON.stringify({
        method: req.method || 'GET',
        path: reqPath,
        headers: forwardedHeaders,
        remote_ip: clientIp,
        host: hostHeader,
      }), 'utf8');
      if (reqMeta.length > MAX_FRAME_PAYLOAD) {
        res.writeHead(431, { 'Content-Type': 'application/json' });
        res.end('{"error":"headers_too_large"}');
        return;
      }

      const streamId = this.nextStreamId++;
      if (this.nextStreamId > 0xffffffff) this.nextStreamId = 1;
      const self = this;
      const pendingBody = [];
      let sendWindow = INITIAL_WINDOW;
      let reqEnded = false;
      let reqEndSent = false;
      let reqBytes = 0;
      let respStarted = false;
      let respStatus = 200;
      let pendingDrainCredit = 0;
      let drainPending = false;
      let finished = false;

      function releaseStream() {
        if (self.streams.delete(streamId)) {
          totalStreams = Math.max(0, totalStreams - 1);
        }
        pendingBody.length = 0;
      }

      const stream = {
        onWindowUpdate(delta) {
          sendWindow += delta;
          flushPendingReqBody();
        },
        onRespHead(payload) {
          if (finished || respStarted) return;
          let meta;
          try {
            meta = JSON.parse(payload.toString('utf8'));
          } catch {
            return stream.abort(502, 'Invalid upstream head');
          }
          const status = Number(meta && meta.status);
          if (!Number.isInteger(status) || status < 200 || status > 599) {
            return stream.abort(502, 'Invalid upstream status');
          }
          const pairs = Array.isArray(meta.headers) ? meta.headers : [];
          const headerMap = {};
          for (const entry of pairs) {
            if (!Array.isArray(entry) || entry.length !== 2) continue;
            const k = String(entry[0]);
            const v = String(entry[1]);
            if (!HTTP_TOKEN_RE.test(k) || CTRL_CHAR_RE.test(v)) {
              return stream.abort(502, 'Invalid upstream header');
            }
            const lk = k.toLowerCase();
            if (STRIP_RESP_HEADERS.has(lk)) continue;
            if (lk in headerMap) {
              headerMap[lk] = Array.isArray(headerMap[lk]) ? [...headerMap[lk], v] : [headerMap[lk], v];
            } else {
              headerMap[lk] = v;
            }
          }
          respStarted = true;
          respStatus = status;
          try {
            res.writeHead(status, headerMap);
            res.flushHeaders?.();
          } catch {
            stream.abort(502, 'Response write failed');
          }
        },
        onRespBody(payload) {
          if (finished || !respStarted || res.destroyed) return;
          if (!payload.length || respStatus === 204 || respStatus === 304) return;
          let ok = false;
          try {
            ok = res.write(payload);
          } catch {
            stream.abort(502, 'Response stream error');
            return;
          }
          if (ok && !drainPending) {
            const credit = Buffer.allocUnsafe(4);
            credit.writeUInt32BE(payload.length, 0);
            self.send(FRAME.WINDOW_UPDATE, streamId, credit);
          } else {
            pendingDrainCredit += payload.length;
            if (!drainPending) {
              drainPending = true;
              res.once('drain', () => {
                drainPending = false;
                if (finished || pendingDrainCredit <= 0) return;
                const amount = pendingDrainCredit;
                pendingDrainCredit = 0;
                const credit = Buffer.allocUnsafe(4);
                credit.writeUInt32BE(amount >>> 0, 0);
                self.send(FRAME.WINDOW_UPDATE, streamId, credit);
              });
            }
          }
        },
        onRespEnd() {
          if (finished) return;
          finished = true;
          releaseStream();
          try {
            if (!respStarted && !res.headersSent) {
              res.writeHead(502, { 'Content-Type': 'application/json' });
              res.end('{"error":"empty_upstream_response"}');
            } else if (!res.destroyed) {
              res.end();
            }
          } catch {}
        },
        abort(code, msg) {
          if (finished) return;
          finished = true;
          releaseStream();
          try {
            if (!respStarted && !res.headersSent && !res.destroyed) {
              res.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
              res.end(JSON.stringify({ error: msg }));
            } else if (!res.destroyed) {
              res.destroy();
            }
          } catch {}
        },
      };

      function flushPendingReqBody() {
        while (!finished && pendingBody.length > 0 && sendWindow > 0) {
          const head = pendingBody[0];
          const take = Math.min(head.length, MAX_FRAME_PAYLOAD, sendWindow);
          const slice = head.subarray(0, take);
          if (take === head.length) pendingBody.shift();
          else pendingBody[0] = head.subarray(take);
          sendWindow -= take;
          self.send(FRAME.REQ_BODY, streamId, slice);
        }
        if (!finished && pendingBody.length === 0) {
          if (reqEnded && !reqEndSent) {
            reqEndSent = true;
            self.send(FRAME.REQ_END, streamId);
          } else if (!reqEnded && req.isPaused()) {
            req.resume();
          }
        }
      }

      this.streams.set(streamId, stream);
      totalStreams += 1;
      this.send(FRAME.REQ_HEAD, streamId, reqMeta);

      req.on('data', chunk => {
        if (finished) return;
        reqBytes += chunk.length;
        if (reqBytes > maxBodyBytes) {
          self.send(FRAME.STREAM_RESET, streamId);
          stream.abort(413, 'payload_too_large');
          req.destroy();
          return;
        }
        pendingBody.push(chunk);
        flushPendingReqBody();
        if (pendingBody.length > 0) req.pause();
      });

      req.on('end', () => {
        if (finished) return;
        reqEnded = true;
        flushPendingReqBody();
      });

      const onClientAbort = () => {
        if (!finished && !res.writableEnded) {
          finished = true;
          releaseStream();
          self.send(FRAME.STREAM_RESET, streamId);
        }
      };
      req.on('error', onClientAbort);
      res.on('error', onClientAbort);
      res.on('close', onClientAbort);
    }
  }

  const publicServer = http.createServer((req, res) => {
    const host = normalizeHost(req.headers.host);
    if (host === baseDomain) {
      if (req.method === 'GET' && req.url === '/healthz') {
        res.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
        res.end(JSON.stringify({ ok: true, region }));
        return;
      }
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end('{"error":"not_found"}');
      return;
    }

    const slug = parseSlugFromHost(host);
    const tunnel = slug ? tunnels.get(slug) : null;
    if (!tunnel || tunnel.closed) {
      const isApi = String(req.url || '').startsWith('/api/')
        || !String(req.headers.accept || '').toLowerCase().includes('text/html');
      if (isApi) {
        res.writeHead(503, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
        res.end('{"error":"host_offline"}');
      } else {
        res.writeHead(503, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
        res.end(OFFLINE_HTML);
      }
      return;
    }
    tunnel.handleHttp(req, res, host);
  });

  publicServer.on('upgrade', (req, socket, head) => {
    socket.on('error', () => {});
    const host = normalizeHost(req.headers.host);
    const urlPath = String(req.url || '').split('?')[0];
    if (host !== baseDomain || urlPath !== '/v1/tunnel') {
      return rejectUpgrade(socket, 404, 'Not Found');
    }
    const peerIp = extractClientIp(req, trustProxy);
    if (!checkUpgradeRate(peerIp)) {
      return rejectUpgrade(socket, 429, 'Too Many Requests');
    }
    const auth = String(req.headers.authorization || '');
    const token = auth.startsWith('Bearer ') ? auth.slice(7).trim() : '';
    const lease = verifyLease(token, signingSecret);
    if (!lease) {
      return rejectUpgrade(socket, 401, 'Unauthorized');
    }
    if (lease.reg !== region) {
      return rejectUpgrade(socket, 403, 'Forbidden');
    }
    if (!tunnels.has(lease.slug) && tunnels.size >= maxHosts) {
      return rejectUpgrade(socket, 503, 'Service Unavailable');
    }
    const ws = acceptWebSocket(req, socket, head);
    if (!ws) return;
    const prev = tunnels.get(lease.slug);
    const session = new TunnelSession(ws, lease);
    tunnels.set(lease.slug, session);
    if (gatewayDomain) gatewayHosts.set(gatewayHost(lease.slug), lease.slug);
    graceUntil.delete(lease.slug);
    if (prev && prev !== session) {
      prev.close(1000);
    }
  });

  const internalServer = http.createServer((req, res) => {
    const parsed = new URL(req.url || '/', 'http://127.0.0.1');
    if (req.method === 'GET' && parsed.pathname === '/internal/allow-host') {
      const domain = parsed.searchParams.get('domain') || '';
      res.writeHead(isHostAllowed(domain) ? 200 : 403, { 'Content-Type': 'text/plain', 'Cache-Control': 'no-store' });
      res.end(isHostAllowed(domain) ? 'ok' : 'forbidden');
      return;
    }
    res.writeHead(404).end();
  });

  const reaper = setInterval(() => {
    const now = Date.now();
    for (const tunnel of [...tunnels.values()]) {
      if (now >= tunnel.expiresAtMs || now - tunnel.lastSeenMs > pingTimeoutMs) {
        tunnel.close(1001);
      } else {
        tunnel.send(FRAME.PING, 0);
      }
    }
    for (const [slug, until] of graceUntil.entries()) {
      if (until <= now) dropGrace(slug);
    }
  }, pingIntervalMs);
  reaper.unref?.();

  return {
    async listen(publicPort = 8080, internalPort = 8081, bindHost = '127.0.0.1') {
      await new Promise((resolve, reject) => {
        publicServer.once('error', reject);
        publicServer.listen(publicPort, bindHost, resolve);
      });
      await new Promise((resolve, reject) => {
        internalServer.once('error', reject);
        internalServer.listen(internalPort, '127.0.0.1', resolve);
      });
    },
    async close() {
      clearInterval(reaper);
      for (const tunnel of [...tunnels.values()]) tunnel.close(1001);
      tunnels.clear();
      publicServer.closeAllConnections?.();
      internalServer.closeAllConnections?.();
      await Promise.all([
        new Promise(r => publicServer.close(() => r())),
        new Promise(r => internalServer.close(() => r())),
      ]);
    },
    publicAddress() { return publicServer.address(); },
    internalAddress() { return internalServer.address(); },
    stats() { return { hosts: tunnels.size, region, baseDomain }; },
  };
}
