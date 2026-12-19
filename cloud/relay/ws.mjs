import crypto from 'node:crypto';
import { EventEmitter } from 'node:events';

const WS_MAGIC = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';
const DEFAULT_MAX_MSG = 80 * 1024;

export class WsConnection extends EventEmitter {
  constructor(socket, head = Buffer.alloc(0), maxMessageBytes = DEFAULT_MAX_MSG) {
    super();
    this.socket = socket;
    this.maxMessageBytes = maxMessageBytes;
    this.closed = false;
    this._buf = head && head.length ? Buffer.from(head) : Buffer.alloc(0);
    this._fragOpcode = 0;
    this._fragParts = [];
    this._fragBytes = 0;

    socket.setNoDelay(true);
    socket.on('data', chunk => this._onData(chunk));
    socket.on('close', () => this._finish());
    socket.on('error', () => this._finish());
    if (this._buf.length) queueMicrotask(() => this._drain());
  }

  sendBinary(payload) {
    return this._sendFrame(0x02, payload);
  }

  sendPing(payload = Buffer.alloc(0)) {
    return this._sendFrame(0x09, payload);
  }

  sendPong(payload = Buffer.alloc(0)) {
    return this._sendFrame(0x0a, payload);
  }

  close(code = 1000) {
    if (this.closed) return;
    const body = Buffer.alloc(2);
    body.writeUInt16BE(code, 0);
    try { this._sendFrame(0x08, body); } catch {}
    this.closed = true;
    try { this.socket.end(); } catch {}
    setTimeout(() => { try { this.socket.destroy(); } catch {} }, 1500).unref?.();
    this.emit('close');
  }

  _sendFrame(opcode, payload) {
    if (this.closed || this.socket.destroyed) return false;
    const data = Buffer.isBuffer(payload) ? payload : Buffer.from(payload);
    const len = data.length;
    let header;
    if (len < 126) {
      header = Buffer.allocUnsafe(2);
      header[0] = 0x80 | opcode;
      header[1] = len;
    } else if (len < 65536) {
      header = Buffer.allocUnsafe(4);
      header[0] = 0x80 | opcode;
      header[1] = 126;
      header.writeUInt16BE(len, 2);
    } else {
      header = Buffer.allocUnsafe(10);
      header[0] = 0x80 | opcode;
      header[1] = 127;
      header.writeBigUInt64BE(BigInt(len), 2);
    }
    return this.socket.write(Buffer.concat([header, data]));
  }

  _onData(chunk) {
    if (this.closed) return;
    this._buf = this._buf.length ? Buffer.concat([this._buf, chunk]) : chunk;
    this._drain();
  }

  _drain() {
    while (!this.closed && this._buf.length >= 2) {
      const b0 = this._buf[0];
      const b1 = this._buf[1];
      const fin = (b0 & 0x80) !== 0;
      const rsv = b0 & 0x70;
      const opcode = b0 & 0x0f;
      const masked = (b1 & 0x80) !== 0;
      if (rsv !== 0 || !masked) return this.close(1002);

      let len = b1 & 0x7f;
      let offset = 2;
      if (len === 126) {
        if (this._buf.length < 4) return;
        len = this._buf.readUInt16BE(2);
        offset = 4;
      } else if (len === 127) {
        if (this._buf.length < 10) return;
        const big = this._buf.readBigUInt64BE(2);
        if (big > BigInt(this.maxMessageBytes)) return this.close(1009);
        len = Number(big);
        offset = 10;
      }
      if (len > this.maxMessageBytes) return this.close(1009);
      if (this._buf.length < offset + 4 + len) return;

      const mask = this._buf.subarray(offset, offset + 4);
      const raw = this._buf.subarray(offset + 4, offset + 4 + len);
      this._buf = this._buf.subarray(offset + 4 + len);

      const payload = Buffer.allocUnsafe(len);
      for (let i = 0; i < len; i++) payload[i] = raw[i] ^ mask[i & 3];

      if (opcode >= 0x08) {
        if (!fin || len > 125) return this.close(1002);
        if (opcode === 0x08) {
          this.close(1000);
          return;
        }
        if (opcode === 0x09) this.sendPong(payload);
        else if (opcode === 0x0a) this.emit('pong', payload);
        continue;
      }

      if (opcode === 0x00) {
        if (!this._fragOpcode) return this.close(1002);
        this._fragBytes += len;
        if (this._fragBytes > this.maxMessageBytes) return this.close(1009);
        this._fragParts.push(payload);
        if (fin) {
          const full = Buffer.concat(this._fragParts);
          const op = this._fragOpcode;
          this._fragOpcode = 0;
          this._fragParts = [];
          this._fragBytes = 0;
          if (op === 0x02) this.emit('binary', full);
        }
      } else if (opcode === 0x01 || opcode === 0x02) {
        if (this._fragOpcode) return this.close(1002);
        if (fin) {
          if (opcode === 0x02) this.emit('binary', payload);
        } else {
          this._fragOpcode = opcode;
          this._fragParts = [payload];
          this._fragBytes = len;
        }
      } else {
        return this.close(1002);
      }
    }
  }

  _finish() {
    if (this.closed) return;
    this.closed = true;
    this.emit('close');
  }
}

export function acceptWebSocket(req, socket, head, maxMessageBytes = DEFAULT_MAX_MSG) {
  const key = req.headers['sec-websocket-key'];
  const upgrade = String(req.headers.upgrade || '').toLowerCase();
  const version = String(req.headers['sec-websocket-version'] || '');
  if (upgrade !== 'websocket' || version !== '13' || typeof key !== 'string' || !key.trim()) {
    socket.write('HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n');
    socket.destroy();
    return null;
  }
  const accept = crypto.createHash('sha1').update(key.trim() + WS_MAGIC).digest('base64');
  socket.write(
    'HTTP/1.1 101 Switching Protocols\r\n'
    + 'Upgrade: websocket\r\n'
    + 'Connection: Upgrade\r\n'
    + `Sec-WebSocket-Accept: ${accept}\r\n\r\n`,
  );
  return new WsConnection(socket, head, maxMessageBytes);
}
