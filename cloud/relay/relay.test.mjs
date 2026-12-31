import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import net from 'node:net';
import crypto from 'node:crypto';

import {
  FRAME,
  MAX_FRAME_PAYLOAD,
  INITIAL_WINDOW,
  encodeFrame,
  decodeFrame,
  signLease,
  verifyLease,
} from './protocol.mjs';
import { createRelayServer } from './server.mjs';

const SECRET = 's'.repeat(48);
const BASE_DOMAIN = 'relay.test.local';
const SLUG = 'a7k9m2p4x8q1';

/** Minimal RFC 6455 client helper for testing the production relay server. */
function connectWs(port, path, headers = {}) {
  return new Promise((resolve, reject) => {
    const key = crypto.randomBytes(16).toString('base64');
    const socket = net.connect(port, '127.0.0.1');
    let upgraded = false;
    let buf = Buffer.alloc(0);
    const listeners = [];
    const closeListeners = [];

    function emitFrame(payload) {
      for (const fn of listeners) fn(payload);
    }

    function sendWsFrame(opcode, payloadBuf) {
      const mask = crypto.randomBytes(4);
      const len = payloadBuf.length;
      let header;
      if (len < 126) {
        header = Buffer.alloc(6);
        header[0] = 0x80 | opcode;
        header[1] = 0x80 | len;
        mask.copy(header, 2);
      } else if (len < 65536) {
        header = Buffer.alloc(8);
        header[0] = 0x80 | opcode;
        header[1] = 0x80 | 126;
        header.writeUInt16BE(len, 2);
        mask.copy(header, 4);
      } else {
        header = Buffer.alloc(14);
        header[0] = 0x80 | opcode;
        header[1] = 0x80 | 127;
        header.writeBigUInt64BE(BigInt(len), 2);
        mask.copy(header, 10);
      }
      const masked = Buffer.allocUnsafe(len);
      for (let i = 0; i < len; i++) masked[i] = payloadBuf[i] ^ mask[i & 3];
      socket.write(Buffer.concat([header, masked]));
    }

    function drainWs() {
      while (buf.length >= 2) {
        const b0 = buf[0];
        const b1 = buf[1];
        const opcode = b0 & 0x0f;
        let len = b1 & 0x7f;
        let offset = 2;
        if (len === 126) {
          if (buf.length < 4) return;
          len = buf.readUInt16BE(2);
          offset = 4;
        } else if (len === 127) {
          if (buf.length < 10) return;
          len = Number(buf.readBigUInt64BE(2));
          offset = 10;
        }
        if (buf.length < offset + len) return;
        const payload = buf.subarray(offset, offset + len);
        buf = buf.subarray(offset + len);
        if (opcode === 0x02) emitFrame(payload);
        else if (opcode === 0x09) sendWsFrame(0x0a, payload);
        else if (opcode === 0x08) socket.end();
      }
    }

    socket.on('connect', () => {
      const reqHeaders = [
        `GET ${path} HTTP/1.1`,
        `Host: ${BASE_DOMAIN}`,
        'Upgrade: websocket',
        'Connection: Upgrade',
        `Sec-WebSocket-Key: ${key}`,
        'Sec-WebSocket-Version: 13',
        ...Object.entries(headers).map(([k, v]) => `${k}: ${v}`),
        '',
        '',
      ].join('\r\n');
      socket.write(reqHeaders);
    });

    socket.on('data', chunk => {
      buf = Buffer.concat([buf, chunk]);
      if (!upgraded) {
        const idx = buf.indexOf('\r\n\r\n');
        if (idx === -1) return;
        const head = buf.subarray(0, idx).toString('utf8');
        buf = buf.subarray(idx + 4);
        const statusLine = head.split('\r\n')[0];
        if (!statusLine.includes('101')) {
          socket.destroy();
          return reject(new Error(`WS upgrade failed: ${statusLine}`));
        }
        upgraded = true;
        const client = {
          socket,
          sendMux(type, streamId, payload = Buffer.alloc(0)) {
            sendWsFrame(0x02, encodeFrame(type, streamId, payload));
          },
          onMux(fn) {
            listeners.push(raw => fn(decodeFrame(raw)));
          },
          onClose(fn) {
            closeListeners.push(fn);
          },
          close() {
            try { sendWsFrame(0x08, Buffer.alloc(0)); } catch {}
            socket.end();
          },
        };
        resolve(client);
        if (buf.length) drainWs();
      } else {
        drainWs();
      }
    });

    socket.on('close', () => {
      for (const fn of closeListeners) fn();
    });
    socket.on('error', err => {
      if (!upgraded) reject(err);
    });
  });
}

function httpRequest({ port, host, path = '/', method = 'GET', headers = {}, body = null }) {
  return new Promise((resolve, reject) => {
    const req = http.request({ hostname: '127.0.0.1', port, path, method, headers: { Host: host, ...headers } }, res => {
      const chunks = [];
      res.on('data', c => chunks.push(c));
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
    });
    req.on('error', reject);
    if (body) req.write(body);
    req.end();
  });
}

test('protocol framing and HMAC lease validation', () => {
  const payload = Buffer.from('hello-mux');
  const encoded = encodeFrame(FRAME.REQ_BODY, 42, payload);
  assert.equal(encoded.length, 9 + payload.length);
  const decoded = decodeFrame(encoded);
  assert.equal(decoded.type, FRAME.REQ_BODY);
  assert.equal(decoded.streamId, 42);
  assert.deepEqual(decoded.payload, payload);
  assert.equal(MAX_FRAME_PAYLOAD, 65536);
  assert.equal(INITIAL_WINDOW, 524288);

  const now = Math.floor(Date.now() / 1000);
  const token = signLease({ v: 1, slug: SLUG, acc: 'acc-1', ins: 'ins-1', reg: 'tw-asia-east1', exp: now + 300 }, SECRET);
  const verified = verifyLease(token, SECRET, now);
  assert.equal(verified.slug, SLUG);

  // Tampered signature
  assert.equal(verifyLease(token.slice(0, -1) + (token.endsWith('a') ? 'b' : 'a'), SECRET, now), null);
  // Expired
  assert.equal(verifyLease(token, SECRET, now + 301), null);
  // Wrong version or invalid slug
  const badVer = signLease({ v: 2, slug: SLUG, acc: 'a', ins: 'i', reg: 'r', exp: now + 300 }, SECRET);
  assert.equal(verifyLease(badVer, SECRET, now), null);
  const badSlug = signLease({ v: 1, slug: 'UPPER_BAD!', acc: 'a', ins: 'i', reg: 'r', exp: now + 300 }, SECRET);
  assert.equal(verifyLease(badSlug, SECRET, now), null);
});

test('relay allow-host gate, HTTP header sanitization, offline 503, and same-slug takeover', async t => {
  const relay = createRelayServer({
    baseDomain: BASE_DOMAIN,
    signingSecret: SECRET,
    region: 'tw-asia-east1',
    graceMs: 150,
    maxStreamsPerHost: 4,
    maxBodyBytes: 1024 * 1024,
  });
  await relay.listen(0, 0);
  t.after(() => relay.close());

  const pubPort = relay.publicAddress().port;
  const intPort = relay.internalAddress().port;

  // Health check (must not expose internal region / node identifiers publicly)
  const health = await httpRequest({ port: pubPort, host: BASE_DOMAIN, path: '/healthz' });
  assert.equal(health.status, 200);
  assert.deepEqual(JSON.parse(health.body.toString()), { ok: true });

  // allow-host gating before tunnel connects
  assert.equal((await httpRequest({ port: intPort, host: '127.0.0.1', path: `/internal/allow-host?domain=${BASE_DOMAIN}` })).status, 200);
  assert.equal((await httpRequest({ port: intPort, host: '127.0.0.1', path: `/internal/allow-host?domain=${SLUG}.${BASE_DOMAIN}` })).status, 403);
  assert.equal((await httpRequest({ port: intPort, host: '127.0.0.1', path: `/internal/allow-host?domain=evil.example.com` })).status, 403);

  // Offline responses (HTML vs JSON)
  const offHtml = await httpRequest({ port: pubPort, host: `${SLUG}.${BASE_DOMAIN}`, path: '/', headers: { Accept: 'text/html' } });
  assert.equal(offHtml.status, 503);
  assert.match(offHtml.body.toString('utf8'), /不在线/);
  const offApi = await httpRequest({ port: pubPort, host: `${SLUG}.${BASE_DOMAIN}`, path: '/api/ping' });
  assert.equal(offApi.status, 503);
  assert.deepEqual(JSON.parse(offApi.body.toString()), { error: 'host_offline' });

  // Reject unauthenticated WS upgrade
  await assert.rejects(() => connectWs(pubPort, '/v1/tunnel'));

  // Connect tunnel #1
  const now = Math.floor(Date.now() / 1000);
  const lease = signLease({ v: 1, slug: SLUG, acc: 'acc-1', ins: 'ins-1', reg: 'tw-asia-east1', exp: now + 300 }, SECRET);
  const ws1 = await connectWs(pubPort, '/v1/tunnel', { Authorization: `Bearer ${lease}` });

  assert.equal((await httpRequest({ port: intPort, host: '127.0.0.1', path: `/internal/allow-host?domain=${SLUG}.${BASE_DOMAIN}` })).status, 200);

  // Forward HTTP POST and verify forged X-Forwarded-* headers are overwritten
  const reqReceived = new Promise(resolve => {
    const bodyParts = [];
    let meta = null;
    ws1.onMux(frame => {
      if (frame.type === FRAME.REQ_HEAD) {
        meta = JSON.parse(frame.payload.toString('utf8'));
      } else if (frame.type === FRAME.REQ_BODY) {
        bodyParts.push(frame.payload);
      } else if (frame.type === FRAME.REQ_END) {
        ws1.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({
          status: 201,
          headers: [['Content-Type', 'application/json'], ['Set-Cookie', '__Host-any_device=tok; Path=/; Secure']],
        })));
        ws1.sendMux(FRAME.RESP_BODY, frame.streamId, Buffer.from(JSON.stringify({ echo: Buffer.concat(bodyParts).toString('utf8') })));
        ws1.sendMux(FRAME.RESP_END, frame.streamId);
        resolve(meta);
      }
    });
  });

  const postRes = await httpRequest({
    port: pubPort,
    host: `${SLUG}.${BASE_DOMAIN}`,
    path: '/api/echo?x=1',
    method: 'POST',
    headers: {
      'Content-Type': 'text/plain',
      'X-Forwarded-For': '9.9.9.9',
      'X-Forwarded-Proto': 'http',
      'X-Forwarded-Host': 'spoof.evil',
    },
    body: Buffer.from('payload-123'),
  });
  const forwardedMeta = await reqReceived;
  assert.equal(postRes.status, 201);
  assert.deepEqual(JSON.parse(postRes.body.toString()), { echo: 'payload-123' });
  assert.ok(String(postRes.headers['set-cookie']).includes('__Host-any_device=tok'));
  const hdrMap = Object.fromEntries(forwardedMeta.headers.map(([k, v]) => [k.toLowerCase(), v]));
  assert.equal(hdrMap['x-forwarded-proto'], 'https');
  assert.equal(hdrMap['x-forwarded-host'], `${SLUG}.${BASE_DOMAIN}`);
  assert.notEqual(hdrMap['x-forwarded-for'], '9.9.9.9');

  // Review Focus #2: Same-slug sleep-wake takeover immediately replaces ws1 with ws2
  let ws1Closed = false;
  ws1.onClose(() => { ws1Closed = true; });
  const ws2 = await connectWs(pubPort, '/v1/tunnel', { Authorization: `Bearer ${lease}` });
  ws2.onMux(frame => {
    if (frame.type === FRAME.REQ_END) {
      ws2.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({ status: 200, headers: [['Content-Type', 'text/plain']] })));
      ws2.sendMux(FRAME.RESP_BODY, frame.streamId, Buffer.from('from-ws2'));
      ws2.sendMux(FRAME.RESP_END, frame.streamId);
    }
  });
  const afterTakeover = await httpRequest({ port: pubPort, host: `${SLUG}.${BASE_DOMAIN}`, path: '/ping' });
  assert.equal(afterTakeover.status, 200);
  assert.equal(afterTakeover.body.toString(), 'from-ws2');
  await new Promise(r => setTimeout(r, 50));
  assert.equal(ws1Closed, true);

  // Lease renewal returns LEASE_ACK
  const acked = new Promise(resolve => {
    ws2.onMux(frame => { if (frame.type === FRAME.LEASE_ACK) resolve(true); });
  });
  const renewedLease = signLease({ v: 1, slug: SLUG, acc: 'acc-1', ins: 'ins-1', reg: 'tw-asia-east1', exp: now + 600 }, SECRET);
  ws2.sendMux(FRAME.LEASE_RENEW, 0, Buffer.from(renewedLease, 'utf8'));
  assert.equal(await acked, true);

  // Grace window after disconnect
  ws2.close();
  await new Promise(r => setTimeout(r, 40));
  assert.equal((await httpRequest({ port: intPort, host: '127.0.0.1', path: `/internal/allow-host?domain=${SLUG}.${BASE_DOMAIN}` })).status, 200);
  await new Promise(r => setTimeout(r, 180));
  assert.equal((await httpRequest({ port: intPort, host: '127.0.0.1', path: `/internal/allow-host?domain=${SLUG}.${BASE_DOMAIN}` })).status, 403);
});

test('SSE live flush, STREAM_RESET on browser abort, and >512KiB flow-controlled body', async t => {
  const relay = createRelayServer({
    baseDomain: BASE_DOMAIN,
    signingSecret: SECRET,
    region: 'tw-asia-east1',
    maxBodyBytes: 2 * 1024 * 1024,
  });
  await relay.listen(0, 0);
  t.after(() => relay.close());

  const pubPort = relay.publicAddress().port;
  const now = Math.floor(Date.now() / 1000);
  const lease = signLease({ v: 1, slug: SLUG, acc: 'acc-1', ins: 'ins-1', reg: 'tw-asia-east1', exp: now + 300 }, SECRET);
  const ws = await connectWs(pubPort, '/v1/tunnel', { Authorization: `Bearer ${lease}` });
  t.after(() => ws.close());

  // 1. SSE flush + STREAM_RESET on abort
  let resetStreamId = 0;
  let sseStreamId = 0;
  const resetPromise = new Promise(resolve => {
    ws.onMux(frame => {
      if (frame.type === FRAME.REQ_HEAD) {
        const meta = JSON.parse(frame.payload.toString('utf8'));
        if (meta.path === '/events') {
          sseStreamId = frame.streamId;
          ws.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({
            status: 200,
            headers: [['Content-Type', 'text/event-stream'], ['Cache-Control', 'no-cache']],
          })));
          ws.sendMux(FRAME.RESP_BODY, frame.streamId, Buffer.from('data: tick1\n\n'));
        }
      } else if (frame.type === FRAME.STREAM_RESET) {
        resetStreamId = frame.streamId;
        resolve(frame.streamId);
      }
    });
  });

  await new Promise((resolve, reject) => {
    const req = http.request({
      hostname: '127.0.0.1', port: pubPort, path: '/events',
      headers: { Host: `${SLUG}.${BASE_DOMAIN}` },
    }, res => {
      res.once('data', chunk => {
        assert.equal(chunk.toString('utf8'), 'data: tick1\n\n');
        req.destroy();
        resolve();
      });
    });
    req.on('error', () => {});
    req.end();
    setTimeout(() => reject(new Error('SSE chunk timed out')), 3000);
  });

  const gotReset = await Promise.race([
    resetPromise,
    new Promise((_, rej) => setTimeout(() => rej(new Error('STREAM_RESET timed out')), 2000)),
  ]);
  assert.equal(gotReset, sseStreamId);
  assert.equal(resetStreamId, sseStreamId);

  // 2. Large >1MiB upload with WINDOW_UPDATE flow control
  const bigBody = crypto.randomBytes(1100 * 1024);
  const receivedChunks = [];
  ws.onMux(frame => {
    if (frame.type === FRAME.REQ_BODY) {
      receivedChunks.push(frame.payload);
      const win = Buffer.alloc(4);
      win.writeUInt32BE(frame.payload.length, 0);
      ws.sendMux(FRAME.WINDOW_UPDATE, frame.streamId, win);
    } else if (frame.type === FRAME.REQ_END && frame.streamId !== sseStreamId) {
      const digest = crypto.createHash('sha256').update(Buffer.concat(receivedChunks)).digest('hex');
      ws.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({ status: 200, headers: [['Content-Type', 'text/plain']] })));
      ws.sendMux(FRAME.RESP_BODY, frame.streamId, Buffer.from(digest));
      ws.sendMux(FRAME.RESP_END, frame.streamId);
    }
  });
  const bigRes = await httpRequest({
    port: pubPort,
    host: `${SLUG}.${BASE_DOMAIN}`,
    path: '/upload',
    method: 'POST',
    body: bigBody,
  });
  assert.equal(bigRes.status, 200);
  assert.equal(bigRes.body.toString('utf8'), crypto.createHash('sha256').update(bigBody).digest('hex'));
});

test('security hardening: oversized JSON REQ_HEAD (431), invalid RESP_HEAD (502), region mismatch (403), single REQ_END', async t => {
  const relay = createRelayServer({
    baseDomain: BASE_DOMAIN,
    signingSecret: SECRET,
    region: 'tw-asia-east1',
    maxHeaderBytes: 32768,
  });
  await relay.listen(0, 0);
  t.after(() => relay.close());

  const pubPort = relay.publicAddress().port;
  const now = Math.floor(Date.now() / 1000);

  // Important #6: Wrong region lease rejected
  const wrongRegLease = signLease({ v: 1, slug: SLUG, acc: 'acc-1', ins: 'ins-1', reg: 'us-east1', exp: now + 300 }, SECRET);
  await assert.rejects(() => connectWs(pubPort, '/v1/tunnel', { Authorization: `Bearer ${wrongRegLease}` }), /403/);

  const lease = signLease({ v: 1, slug: SLUG, acc: 'acc-1', ins: 'ins-1', reg: 'tw-asia-east1', exp: now + 300 }, SECRET);
  const ws = await connectWs(pubPort, '/v1/tunnel', { Authorization: `Bearer ${lease}` });
  t.after(() => ws.close());

  let reqEndCount = 0;
  let mode = 'bad-status';
  ws.onMux(frame => {
    if (frame.type === FRAME.REQ_END) {
      reqEndCount += 1;
      if (mode === 'bad-status') {
        ws.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({ status: 999, headers: [] })));
      } else if (mode === 'bad-header') {
        ws.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({ status: 200, headers: [['Bad\r\nName', 'v']] })));
      } else if (mode === 'late-window') {
        // Send late WINDOW_UPDATE after REQ_END, then complete response
        const win = Buffer.alloc(4);
        win.writeUInt32BE(4096, 0);
        ws.sendMux(FRAME.WINDOW_UPDATE, frame.streamId, win);
        setTimeout(() => {
          ws.sendMux(FRAME.RESP_HEAD, frame.streamId, Buffer.from(JSON.stringify({ status: 200, headers: [['Content-Type', 'text/plain']] })));
          ws.sendMux(FRAME.RESP_BODY, frame.streamId, Buffer.from('alive'));
          ws.sendMux(FRAME.RESP_END, frame.streamId);
        }, 30);
      }
    }
  });

  // Critical #1: JSON-escaped headers expanding > 64KiB must return 431 and NOT crash relay
  const quoteVal = '"'.repeat(7000);
  const bigHeadRes = await httpRequest({
    port: pubPort,
    host: `${SLUG}.${BASE_DOMAIN}`,
    path: '/' + 'a'.repeat(4000),
    headers: { 'X-Pad-1': quoteVal, 'X-Pad-2': quoteVal, 'X-Pad-3': quoteVal, 'X-Pad-4': quoteVal },
  });
  assert.equal(bigHeadRes.status, 431);

  // Critical #2: Invalid RESP_HEAD status (999) & header name must return 502 and keep relay alive
  mode = 'bad-status';
  const rBadStatus = await httpRequest({ port: pubPort, host: `${SLUG}.${BASE_DOMAIN}`, path: '/bad-status' });
  assert.equal(rBadStatus.status, 502);

  mode = 'bad-header';
  const rBadHdr = await httpRequest({ port: pubPort, host: `${SLUG}.${BASE_DOMAIN}`, path: '/bad-header' });
  assert.equal(rBadHdr.status, 502);

  // Important #3: Late WINDOW_UPDATE must not trigger duplicate REQ_END
  reqEndCount = 0;
  mode = 'late-window';
  const rAlive = await httpRequest({ port: pubPort, host: `${SLUG}.${BASE_DOMAIN}`, path: '/ok' });
  assert.equal(rAlive.status, 200);
  assert.equal(rAlive.body.toString('utf8'), 'alive');
  assert.equal(reqEndCount, 1);
});
