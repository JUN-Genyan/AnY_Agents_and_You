// Test-only runner: wires the real worker.js to a scripted fake desktop host
// over real HTTP, so Python e2e tests can exercise the whole wire path without
// a Claude Code installation. Not part of the shipped mod.
//
// Usage: node tests/claude_mod_fake_host.js --server http://127.0.0.1:PORT --key KEY ...

const { createWorker } = require('../harness-mods/any-bridge/hooks/worker.js')

function arg(name, fallback = '') {
  const index = process.argv.indexOf('--' + name)
  return index >= 0 && index + 1 < process.argv.length ? process.argv[index + 1] : fallback
}

const delayMs = Number(arg('delay-ms', '250')) || 250
const sessionId = arg('session')
const transport = arg('transport', 'desktop_bridge')
const adapter = arg('adapter', 'claude-mod')
const receiptsDir = arg('receipts-dir', '')
const workerId = arg('worker', '')
const heartbeatSeconds = Number(arg('heartbeat-seconds', '0.2')) || 0.2
const pollSeconds = Number(arg('poll-seconds', '0.5')) || 0.5

let turnSeq = 0
let activeTurnId = ''
let lastText = ''
let pendingTimer = null
let pendingResolve = null

const host = {
  currentTurnId() { return activeTurnId },
  async submitPrompt(text) {
    turnSeq += 1
    activeTurnId = 'turn-' + turnSeq
    lastText = '[假桌面会话执行#' + turnSeq + '] ' + String(text || '').slice(-40)
    return { turnId: activeTurnId, afterUuid: 'msg-' + turnSeq }
  },
  waitTurn() {
    return new Promise(resolve => {
      pendingResolve = resolve
      pendingTimer = setTimeout(() => {
        const done = pendingResolve
        pendingResolve = null
        pendingTimer = null
        const tid = activeTurnId
        activeTurnId = ''
        if (done) done({ isAborted: false, session: sessionId, turnId: tid })
      }, delayMs)
    })
  },
  async abortTurn(turnId) {
    if (turnId && activeTurnId && turnId !== activeTurnId) {
      return { stopped: false, reason: 'turnId mismatch' }
    }
    if (pendingTimer) {
      clearTimeout(pendingTimer)
      pendingTimer = null
    }
    const tid = activeTurnId
    activeTurnId = ''
    if (pendingResolve) {
      const done = pendingResolve
      pendingResolve = null
      done({ isAborted: true, session: sessionId, turnId: tid })
    }
    return { stopped: true, turnId: tid }
  },
  async readReply() { return lastText },
  status() {},
}

const worker = createWorker({
  server: arg('server'),
  key: arg('key'),
  worker: workerId || undefined,
  device: 'fake desktop host',
  room: arg('room'),
  nativeSession: sessionId,
  bindingChallenge: arg('challenge'),
  transport,
  adapter,
  receiptsDir,
  heartbeatSeconds,
  pollSeconds,
  host,
  log: line => console.log('[worker]', line),
})

process.on('SIGTERM', () => { worker.stop(); process.exit(0) })
process.on('SIGINT', () => { worker.stop(); process.exit(0) })

worker.start().catch(error => {
  console.error('[worker] exited:', error && error.message)
  process.exit(1)
})
