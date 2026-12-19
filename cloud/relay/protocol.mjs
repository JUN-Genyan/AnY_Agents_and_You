import crypto from 'node:crypto';

export const FRAME = Object.freeze({
  REQ_HEAD: 0x01,
  REQ_BODY: 0x02,
  REQ_END: 0x03,
  RESP_HEAD: 0x04,
  RESP_BODY: 0x05,
  RESP_END: 0x06,
  STREAM_RESET: 0x07,
  PING: 0x08,
  PONG: 0x09,
  LEASE_RENEW: 0x0a,
  LEASE_ACK: 0x0b,
  WINDOW_UPDATE: 0x0c,
});

export const HEADER_BYTES = 9;
export const MAX_FRAME_PAYLOAD = 65536;
export const INITIAL_WINDOW = 524288;
export const SLUG_RE = /^[a-z0-9]{12}$/;

export function encodeFrame(type, streamId, payload = Buffer.alloc(0)) {
  const data = Buffer.isBuffer(payload) ? payload : Buffer.from(payload);
  if (data.length > MAX_FRAME_PAYLOAD) {
    throw new RangeError(`Frame payload exceeds ${MAX_FRAME_PAYLOAD} bytes`);
  }
  const out = Buffer.allocUnsafe(HEADER_BYTES + data.length);
  out.writeUInt8(type, 0);
  out.writeUInt32BE(streamId >>> 0, 1);
  out.writeUInt32BE(data.length >>> 0, 5);
  if (data.length > 0) data.copy(out, HEADER_BYTES);
  return out;
}

export function decodeFrame(buf) {
  if (!Buffer.isBuffer(buf) || buf.length < HEADER_BYTES) {
    throw new RangeError('Frame shorter than header');
  }
  const type = buf.readUInt8(0);
  const streamId = buf.readUInt32BE(1);
  const length = buf.readUInt32BE(5);
  if (length > MAX_FRAME_PAYLOAD || buf.length !== HEADER_BYTES + length) {
    throw new RangeError('Invalid frame length');
  }
  return { type, streamId, payload: buf.subarray(HEADER_BYTES) };
}

export function signLease(payload, secret) {
  const body = Buffer.from(JSON.stringify(payload), 'utf8').toString('base64url');
  const sig = crypto.createHmac('sha256', secret).update(body).digest('base64url');
  return `${body}.${sig}`;
}

export function verifyLease(token, secret, nowSec = Math.floor(Date.now() / 1000)) {
  if (typeof token !== 'string' || typeof secret !== 'string' || secret.length < 32) return null;
  const parts = token.split('.');
  if (parts.length !== 2 || !parts[0] || !parts[1]) return null;
  const [body, sig] = parts;
  const expected = crypto.createHmac('sha256', secret).update(body).digest('base64url');
  const a = Buffer.from(sig, 'utf8');
  const b = Buffer.from(expected, 'utf8');
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return null;
  let parsed;
  try {
    parsed = JSON.parse(Buffer.from(body, 'base64url').toString('utf8'));
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== 'object' || parsed.v !== 1) return null;
  if (typeof parsed.slug !== 'string' || !SLUG_RE.test(parsed.slug)) return null;
  if (typeof parsed.acc !== 'string' || !parsed.acc || typeof parsed.ins !== 'string' || !parsed.ins) return null;
  if (typeof parsed.reg !== 'string' || !parsed.reg) return null;
  if (typeof parsed.exp !== 'number' || !Number.isFinite(parsed.exp) || parsed.exp <= nowSec) return null;
  return parsed;
}
