// Contract tests for harness-mods/any-bridge/hooks/{worker,register}.js.
// Run: node tests/claude_mod_contract.js
// Pins desktop-takeover semantics against a mock host + mock server:
// submit-into-live-session, turn-complete reply capture, targeted cancel + stop-ack,
// durable Receipts idempotency, serialization, zero-LLM /any-bind, and user-turn isolation.

const fs = require('fs')
const os = require('os')
const path = require('path')
const { createWorker, createReceipts, INTERRUPTED_RESULT } = require('../harness-mods/any-bridge/hooks/worker.js')
const { register, parseBindArgs, createModHost } = require('../harness-mods/any-bridge/hooks/register.js')

let failures = 0
function check(name, condition, detail) {
  if (condition) {
    console.log('ok - ' + name)
  } else {
    failures += 1
    console.error('FAIL - ' + name + (detail ? ' :: ' + detail : ''))
  }
}
function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)) }

function mockServer(tasks, opts = {}) {
  const calls = { connect: [], receive: 0, reply: [], heartbeat: [], stopAck: [], disconnect: 0 }
  const fetchImpl = async (url, init) => {
    const action = url.split('/').pop()
    const body = JSON.parse(init.body)
    const reply = (status, data) => ({
      ok: status >= 200 && status < 300,
      status,
      text: async () => JSON.stringify(data),
    })
    if (action === 'connect') {
      calls.connect.push(body)
      return reply(200, { ok: true, binding_token: opts.bindingToken || 'tok-1' })
    }
    if (action === 'receive') {
      calls.receive += 1
      await new Promise(resolve => setTimeout(resolve, 15))
      const task = tasks.length ? tasks.shift() : null
      return reply(200, { task })
    }
    if (action === 'reply') {
      calls.reply.push(body)
      if (body.deadLease) return reply(410, { error: 'gone' })
      return reply(200, { ok: true })
    }
    if (action === 'heartbeat') {
      calls.heartbeat.push(body)
      if (opts.dieOnHeartbeat && opts.dieOnHeartbeat.has(body.task)) return reply(410, { error: 'lease dead' })
      return reply(200, { ok: true, state: 'claimed' })
    }
    if (action === 'stop-ack') {
      calls.stopAck.push(body)
      return reply(200, { ok: true })
    }
    if (action === 'disconnect') { calls.disconnect += 1; return reply(200, { ok: true }) }
    return reply(404, { error: 'unknown' })
  }
  return { calls, fetchImpl }
}

function mockHost(behavior = {}) {
  const state = {
    submitted: [],
    aborts: [],
    turnActive: false,
    overlapDetected: false,
    drops: (behavior.drops || []).slice(),
    replyText: behavior.replyText ?? '桌面端回答',
    turnDelay: behavior.turnDelay ?? 30,
    autoComplete: behavior.autoComplete ?? true,
    refuseAbort: Boolean(behavior.refuseAbort),
    seq: 0,
    activeTurnId: '',
  }
  const host = {
    currentTurnId() { return state.activeTurnId },
    async submitPrompt(text) {
      if (state.turnActive) state.overlapDetected = true
      if (state.drops.length) return { drop: state.drops.shift() }
      state.seq += 1
      state.activeTurnId = 'turn-' + state.seq
      state.submitted.push(text)
      state.turnActive = true
      return { turnId: state.activeTurnId, afterUuid: 'u-' + state.seq }
    },
    waitTurn() {
      return new Promise(resolve => {
        if (!state.autoComplete) { state.pendingResolve = resolve; return }
        state.timer = setTimeout(() => {
          state.turnActive = false
          const tid = state.activeTurnId
          state.activeTurnId = ''
          resolve({ isAborted: Boolean(state.abortTurns), session: 'sess-1', turnId: tid })
          state.abortTurns = false
        }, state.turnDelay)
      })
    },
    async abortTurn(turnId) {
      state.aborts.push(turnId)
      if (state.refuseAbort) {
        return { stopped: false, reason: 'user turn active' }
      }
      state.abortTurns = true
      state.turnActive = false
      if (state.timer) { clearTimeout(state.timer); state.timer = null }
      if (state.pendingResolve) {
        const resolve = state.pendingResolve
        state.pendingResolve = null
        resolve({ isAborted: true, session: 'sess-1', turnId })
      }
      return { stopped: true, turnId }
    },
    async readReply() { return state.replyText },
    status() {},
  }
  return { host, state }
}

function makeWorker(serverMock, host, extra = {}) {
  return createWorker({
    server: 'http://test', key: 'k', host,
    fetchImpl: serverMock.fetchImpl,
    pollSeconds: 0.05, heartbeatSeconds: 0.05, retryDelayMs: 40,
    log: () => {},
    ...extra,
  })
}

async function testSubmitAndReply() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: '做个事' }])
  const { host, state } = mockHost({ replyText: '做完了' })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(300)
  worker.stop()
  await run.catch(() => {})
  check('连接声明 desktop_bridge / claude-mod',
    server.calls.connect.length >= 1 &&
    server.calls.connect[0].transport === 'desktop_bridge' &&
    server.calls.connect[0].adapter === 'claude-mod',
    JSON.stringify(server.calls.connect[0]))
  check('任务被提交进桌面会话', state.submitted.length === 1 && state.submitted[0] === '做个事', JSON.stringify(state.submitted))
  check('回复带回正确租约', server.calls.reply.length === 1 &&
    server.calls.reply[0].task === 't1' && server.calls.reply[0].lease === 'L1' &&
    server.calls.reply[0].ok === true && server.calls.reply[0].text === '做完了',
    JSON.stringify(server.calls.reply))
}

async function testSerialExecution() {
  const server = mockServer([
    { id: 't1', lease: 'L1', prompt: '第一' },
    { id: 't2', lease: 'L2', prompt: '第二' },
  ])
  const { host, state } = mockHost({ turnDelay: 100 })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(550)
  worker.stop()
  await run.catch(() => {})
  check('两个任务都执行了', state.submitted.length === 2, 'submitted=' + state.submitted.length)
  check('执行没有重叠（串行）', !state.overlapDetected, 'overlap detected')
  check('两个回复按序落盘', server.calls.reply.length === 2 &&
    server.calls.reply[0].task === 't1' && server.calls.reply[1].task === 't2',
    JSON.stringify(server.calls.reply.map(r => r.task)))
}

async function testRefusalRetryThenFailure() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: 'x' }])
  const { host, state } = mockHost({
    drops: [
      'the session was stopped and nobody has sent input since',
      'the session was stopped and nobody has sent input since',
      'the session was stopped and nobody has sent input since',
    ],
  })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(500)
  worker.stop()
  await run.catch(() => {})
  check('中断拒绝被重试且有界', state.submitted.length === 0, 'submitted=' + state.submitted.length)
  check('持续拒绝后诚实回报失败', server.calls.reply.length === 1 &&
    server.calls.reply[0].ok === false && /中断|拒绝/.test(server.calls.reply[0].text),
    JSON.stringify(server.calls.reply))
}

async function testRefusalRetryThenSuccess() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: 'x' }])
  const { host, state } = mockHost({
    drops: ['the prompt was removed from the queue before it ran'],
    replyText: '恢复后完成',
  })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(450)
  worker.stop()
  await run.catch(() => {})
  check('一次性拒绝重试后成功执行', state.submitted.length === 1 &&
    server.calls.reply.length === 1 && server.calls.reply[0].ok === true,
    'submitted=' + state.submitted.length + ' replies=' + server.calls.reply.length)
}

async function testAbortedTurnReported() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: 'x' }])
  const { host } = mockHost({ autoComplete: false })
  const origSubmit = host.submitPrompt.bind(host)
  host.submitPrompt = async text => {
    const result = await origSubmit(text)
    setTimeout(() => host.abortTurn(result.turnId), 50)
    return result
  }
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(350)
  worker.stop()
  await run.catch(() => {})
  check('被中断的 turn 回报 ok:false 且不附带正文', server.calls.reply.length === 1 &&
    server.calls.reply[0].ok === false && /中断/.test(server.calls.reply[0].text),
    JSON.stringify(server.calls.reply))
}

async function testEmptyReplyHonest() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: 'x' }])
  const { host } = mockHost({ replyText: '   ' })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(300)
  worker.stop()
  await run.catch(() => {})
  check('空回复不冒充成功', server.calls.reply.length === 1 && server.calls.reply[0].ok === false,
    JSON.stringify(server.calls.reply))
}

async function testLeaseDeathCancelsTurnAndSendsStopAck() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: 'x' }], { dieOnHeartbeat: new Set(['t1']) })
  const { host, state } = mockHost({ autoComplete: false })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(350)
  worker.stop()
  await run.catch(() => {})
  check('租约死亡后按 turnId 协作取消', state.aborts.length >= 1 && state.aborts[0] === 'turn-1', JSON.stringify(state.aborts))
  check('确认停止后上报 stop-ack', server.calls.stopAck.length === 1 && server.calls.stopAck[0].task === 't1', JSON.stringify(server.calls.stopAck))
  check('已死任务绝不迟到回复', server.calls.reply.length === 0, JSON.stringify(server.calls.reply))
}

async function testRefusedAbortDoesNotFakeStopAck() {
  const server = mockServer([{ id: 't1', lease: 'L1', prompt: 'x' }], { dieOnHeartbeat: new Set(['t1']) })
  const { host, state } = mockHost({ turnDelay: 180, refuseAbort: true })
  const worker = makeWorker(server, host)
  const run = worker.start()
  await sleep(420)
  worker.stop()
  await run.catch(() => {})
  check('宿主拒绝取消时绝不伪造 stop-ack', state.aborts.length >= 1 && server.calls.stopAck.length === 0,
    'aborts=' + state.aborts.length + ' stopAck=' + server.calls.stopAck.length)
  check('未确认取消但租约已死仍不回传迟到回复', server.calls.reply.length === 0, JSON.stringify(server.calls.reply))
}

async function testDurableReceiptsIdempotency() {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'any-mod-receipts-'))
  try {
    // 1. First worker finishes task t-idem
    const s1 = mockServer([{ id: 't-idem', lease: 'L1', prompt: '唯一任务' }])
    const h1 = mockHost({ replyText: '第一次结果' })
    const w1 = makeWorker(s1, h1.host, { receiptsDir: tmpDir })
    const r1 = w1.start()
    await sleep(300)
    w1.stop()
    await r1.catch(() => {})
    check('首次执行写入持久回执', h1.state.submitted.length === 1 && s1.calls.reply.length === 1)

    // 2. Restarted worker receives the same task id again -> replays cached reply without running host
    const s2 = mockServer([{ id: 't-idem', lease: 'L2', prompt: '唯一任务' }])
    const h2 = mockHost({ replyText: '绝不应再次生成' })
    const w2 = makeWorker(s2, h2.host, { receiptsDir: tmpDir })
    const r2 = w2.start()
    await sleep(300)
    w2.stop()
    await r2.catch(() => {})
    check('重连后同任务 ID 直接重传缓存结果、不重跑',
      h2.state.submitted.length === 0 && s2.calls.reply.length === 1 &&
      s2.calls.reply[0].text === '第一次结果' && s2.calls.reply[0].lease === 'L2',
      'submitted=' + h2.state.submitted.length + ' reply=' + JSON.stringify(s2.calls.reply))

    // 3. Stale running receipt (crash mid-task) refuses to re-run
    const receipts = createReceipts(tmpDir)
    receipts.begin('t-crashed')
    const s3 = mockServer([{ id: 't-crashed', lease: 'L3', prompt: '危险写操作' }])
    const h3 = mockHost({ replyText: '不应执行' })
    const w3 = makeWorker(s3, h3.host, { receiptsDir: tmpDir })
    const r3 = w3.start()
    await sleep(300)
    w3.stop()
    await r3.catch(() => {})
    check('崩溃遗留 running 回执拒绝自动重跑',
      h3.state.submitted.length === 0 && s3.calls.reply.length === 1 &&
      s3.calls.reply[0].ok === false && s3.calls.reply[0].text === INTERRUPTED_RESULT.text,
      JSON.stringify(s3.calls.reply))
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true })
  }
}

async function testRegisterZeroLlmBindAndUserTurnIsolation() {
  check('parseBindArgs 支持 room+challenge 与四参和 JSON',
    parseBindArgs('room-1 chal-1').room === 'room-1' &&
    parseBindArgs('http://127.0.0.1:8765 key-1 room-2 chal-2').key === 'key-1' &&
    parseBindArgs('{"room":"r3","challenge":"c3"}').bindingChallenge === 'c3')

  // Simulate Claude Code Mods API (claude-code.d.ts) with a running user turn
  // interleaved with an AnY turn on the same native session.
  const messages = [
    { uuid: 'm0', role: 'user', text: '旧问题' },
    { uuid: 'm1', role: 'assistant', text: '旧回答' },
  ]
  const handlers = new Map()
  const registeredCommands = []
  const abortCalls = []
  let activeHostTurnId = 'user-turn-1'

  function on(event, filterOrFn, maybeFn) {
    const fn = typeof filterOrFn === 'function' ? filterOrFn : maybeFn
    const filter = typeof filterOrFn === 'function' ? null : filterOrFn
    if (!handlers.has(event)) handlers.set(event, [])
    handlers.get(event).push({ filter, fn })
  }
  async function emit(event, $, e) {
    const list = handlers.get(event) || []
    let last
    for (const item of list) {
      if (item.filter && item.filter.command && (!e || e.command !== item.filter.command)) continue
      last = await item.fn($, e, async x => x)
    }
    return last
  }

  const server = mockServer([])
  const $ = {
    session: {
      id: 'claude-sess-A',
      async messages(q) {
        if (q && q.last) return messages.slice(-q.last)
        if (q && q.after) {
          const idx = messages.findIndex(m => m.uuid === q.after)
          return idx >= 0 ? messages.slice(idx + 1) : messages.slice()
        }
        return messages.slice()
      },
    },
    command: {
      async register(spec) { registeredCommands.push(spec.name) },
    },
    prompt: {
      async submit({ text }) {
        // Queue prompt behind running user-turn-1, then run as any-turn-2
        setTimeout(async () => {
          // 1. User's already-running turn finishes first!
          messages.push({ uuid: 'm2', role: 'user', text: '用户手动输入' })
          messages.push({ uuid: 'm3', role: 'assistant', text: '用户手动回复，绝不能发给AnY' })
          await emit('turn.complete', $, { turnId: 'user-turn-1', reason: 'answer', answer: '用户手动回复，绝不能发给AnY' })

          // 2. Now AnY's prompt enters the main loop
          activeHostTurnId = 'any-turn-2'
          await emit('prompt.submit', $, { origin: { kind: 'plugin', name: 'any-bridge' }, text })
          await emit('turn.start', $, { turnId: 'any-turn-2' })
          // Subagent event must be ignored
          await emit('turn.complete', $, { turnId: 'sub-99', agentId: 'subagent-1', reason: 'answer', answer: '子代理中间结果' })
          messages.push({ uuid: 'm4', role: 'user', text })
          messages.push({ uuid: 'm5', role: 'assistant', text: 'AnY 专属回复' })
          await emit('turn.complete', $, { turnId: 'any-turn-2', reason: 'answer', answer: 'AnY 专属回复' })
        }, 30)
        return {}
      },
    },
    turn: {
      async abort({ turnId }) {
        abortCalls.push(turnId)
        if (turnId !== activeHostTurnId) throw new Error('turnId does not match running turn')
      },
    },
    http: {
      async fetch(url, init) {
        const res = await server.fetchImpl(url, init)
        return { status: res.status, text: () => res.text() }
      },
    },
    ui: { status() {}, log() {} },
  }

  // Test createModHost directly for concurrent user turn + targeted abort guard
  const apiState = { $ }
  const host = createModHost(apiState)
  // User manual turn started BEFORE AnY submits
  host.onPromptSubmit({ origin: { kind: 'user' }, text: '用户手动输入' })
  host.onTurnStart({ turnId: 'user-turn-1' })
  // Trying to abort before AnY turn starts must refuse (no AnY turnId!)
  const earlyAbort = await host.abortTurn('')
  check('AnY 尚未取得 turnId 时拒绝盲目中断用户手动轮次', earlyAbort.stopped === false && abortCalls.length === 0, JSON.stringify(earlyAbort))

  const sub = await host.submitPrompt('AnY 唯一测试词')
  // Simulate user turn finishing while AnY is queued, then AnY turn completing
  const waitP = host.waitTurn()
  // Trigger the exact sequence through host methods
  messages.push({ uuid: 'm2', role: 'user', text: '用户手动输入' })
  messages.push({ uuid: 'm3', role: 'assistant', text: '用户手动回复，绝不能发给AnY' })
  host.onTurnComplete({ turnId: 'user-turn-1', reason: 'answer', answer: '用户手动回复，绝不能发给AnY' }, 'claude-sess-A')
  host.onPromptSubmit({ origin: { kind: 'plugin', name: 'any-bridge' }, text: 'AnY 唯一测试词' })
  host.onTurnStart({ turnId: 'any-turn-2' })
  host.onTurnComplete({ turnId: 'sub-99', agentId: 'sub-1', reason: 'answer', answer: '子代理噪声' }, 'claude-sess-A')
  messages.push({ uuid: 'm4', role: 'user', text: 'AnY 唯一测试词' })
  messages.push({ uuid: 'm5', role: 'assistant', text: 'AnY 专属回复' })
  host.onTurnComplete({ turnId: 'any-turn-2', reason: 'answer', answer: 'AnY 专属回复' }, 'claude-sess-A')
  const outcome = await waitP
  const replyText = await host.readReply(sub.afterUuid, outcome)
  check('并发用户轮次结束不会误触发 AnY 完成', outcome.turnId === 'any-turn-2' && outcome.session === 'claude-sess-A', JSON.stringify(outcome))
  check('readReply 只提取本轮 AnY 回复而不混入用户手动回复', replyText === 'AnY 专属回复', JSON.stringify(replyText))

  // Test full register() /any-bind zero-LLM command registration
  register(on, { server: 'http://test', key: 'k' })
  await emit('session.start', $, {})
  check('注册 /any-bind /any-unbind /any-status 三个斜杠命令',
    registeredCommands.includes('any-bind') && registeredCommands.includes('any-unbind') && registeredCommands.includes('any-status'),
    JSON.stringify(registeredCommands))
  const bindOut = await emit('command.run', $, { command: 'any-bind', args: 'room-A chal-A' })
  check('/any-bind 直接读取 $.session.id 发起绑定（零模型调用）',
    bindOut && typeof bindOut.text === 'string' && bindOut.text.includes('claude-sess-A') && bindOut.text.includes('room-A'),
    JSON.stringify(bindOut))
  await sleep(80)
  await emit('session.stop', $, {})
  check('绑定的 connect 请求携带原生 session 与 challenge',
    server.calls.connect.some(c => c.native_session === 'claude-sess-A' && c.room === 'room-A' && c.binding_challenge === 'chal-A' && c.transport === 'desktop_bridge'),
    JSON.stringify(server.calls.connect))
}

;(async () => {
  await testSubmitAndReply()
  await testSerialExecution()
  await testRefusalRetryThenFailure()
  await testRefusalRetryThenSuccess()
  await testAbortedTurnReported()
  await testEmptyReplyHonest()
  await testLeaseDeathCancelsTurnAndSendsStopAck()
  await testRefusedAbortDoesNotFakeStopAck()
  await testDurableReceiptsIdempotency()
  await testRegisterZeroLlmBindAndUserTurnIsolation()
  console.log(failures ? `\n${failures} FAILED` : '\nALL PASS')
  process.exit(failures ? 1 : 0)
})().catch(error => { console.error(error); process.exit(1) })
