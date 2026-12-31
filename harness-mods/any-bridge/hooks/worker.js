// AnY member-protocol worker for the Claude Code mod, host-agnostic.
//
// The worker long-polls AnY's member endpoints (HTTP member protocol v1) and
// executes each leased task inside the bound live desktop/CLI session through
// the host adapter:
//
//   submitPrompt(text, meta)  inject prompt into the open session ($.prompt.submit)
//                             returns { drop?, turnId?, afterUuid? }
//   currentTurnId()           optional: returns the active AnY-owned turnId
//   waitTurn(expectedTurnId)  resolves { isAborted, session, turnId?, answer? }
//                             ONLY when AnY's own turn finishes (never user turns)
//   abortTurn(turnId)         cancel ONLY the specified turnId ($.turn.abort({ turnId }))
//                             returns { stopped: boolean, reason?: string }
//   readReply(afterUuid, out) read assistant text produced AFTER afterUuid in this turn
//   status(text)              optional user-facing status line ($.ui.status)
//
// Hard safety invariants mirroring bridge/adapter_runtime.py:
//   1. Idempotent completion with durable Receipts: a task id runs at most once.
//      A redelivered completed task resubmits the cached reply; a task interrupted
//      by crash/reload refuses to re-run because side effects cannot be undone.
//   2. Strict serial execution: one AnY turn at a time.
//   3. Targeted cancellation + stop-ack: lease death aborts ONLY AnY's turnId
//      (never a user's manual turn), sends /api/external/member/stop-ack once the
//      host confirms stop, and never sends a late reply.
//   4. Refusal honesty: after a user Esc interrupt, bounded retries then honest fail.

const crypto = require('crypto')
const fs = require('fs')
const path = require('path')

const REFUSED_STOPPED = 'the session was stopped and nobody has sent input since'
const REFUSED_DROPPED = 'was removed from the queue before it ran'
const MAX_SUBMIT_RETRIES = 3

const INTERRUPTED_RESULT = Object.freeze({
  ok: false,
  text: '执行端上次在此任务中断，可能已经产生修改，因此不自动重复执行',
  session: '',
})

function isRefusal(reason) {
  return typeof reason === 'string' &&
    (reason.includes(REFUSED_STOPPED) || reason.includes(REFUSED_DROPPED))
}

function createReceipts(directory) {
  const memory = new Map()
  const dir = directory ? String(directory) : ''
  if (dir) {
    try { fs.mkdirSync(dir, { recursive: true }) } catch { /* fallback to memory */ }
  }
  function filePath(taskId) {
    const digest = crypto.createHash('sha256').update(String(taskId)).digest('hex')
    return path.join(dir, digest + '.json')
  }
  function lookup(taskId) {
    if (memory.has(taskId)) return memory.get(taskId)
    if (!dir) return null
    try {
      const raw = fs.readFileSync(filePath(taskId), 'utf8')
      const parsed = JSON.parse(raw)
      if (parsed && typeof parsed === 'object') {
        memory.set(taskId, parsed)
        return parsed
      }
    } catch { /* absent or unreadable */ }
    return null
  }
  function writeRow(taskId, row) {
    memory.set(taskId, row)
    if (!dir) return
    try {
      fs.mkdirSync(dir, { recursive: true })
      const target = filePath(taskId)
      const tmp = target + '.' + process.pid + '.' + Math.random().toString(16).slice(2, 8) + '.tmp'
      fs.writeFileSync(tmp, JSON.stringify(row), 'utf8')
      fs.renameSync(tmp, target)
    } catch { /* best-effort durable write */ }
  }
  return {
    lookup,
    cachedResult(taskId) {
      const row = lookup(taskId)
      if (!row) return null
      return (row.result && typeof row.result === 'object') ? row.result : Object.assign({}, INTERRUPTED_RESULT)
    },
    begin(taskId) {
      if (lookup(taskId) !== null) return false
      writeRow(taskId, { state: 'running', started: Date.now() / 1000 })
      return true
    },
    finish(taskId, result) {
      writeRow(taskId, { state: 'finished', finished: Date.now() / 1000, result })
    },
  }
}

function createWorker(options) {
  let server = String(options.server || '').replace(/\/+$/, '')
  let key = String(options.key || '')
  const workerId = options.worker || ('mod-' + crypto.randomBytes(8).toString('hex'))
  let device = options.device || 'Claude Code 桌面会话'
  let workdir = String(options.workdir || '')
  let allowWork = options.allowWork === true
  const transport = String(options.transport || 'desktop_bridge')
  const adapter = String(options.adapter || 'claude-mod')
  const host = options.host
  const fetchImpl = options.fetchImpl || fetch
  const log = options.log || (() => {})
  const pollSeconds = options.pollSeconds ?? 5
  const heartbeatSeconds = options.heartbeatSeconds ?? 5
  const retryDelayMs = options.retryDelayMs ?? 1500
  const receipts = options.receipts || createReceipts(options.receiptsDir || '')

  if (!server) throw new Error('missing server')
  if (!key) throw new Error('missing key')
  if (!host) throw new Error('missing host adapter')

  let stopped = false
  let connected = false
  let scope = String(options.room || '')
  let nativeSession = String(options.nativeSession || '')
  let bindingChallenge = String(options.bindingChallenge || '')
  let bindingToken = String(options.bindingToken || '')
  let activeTaskId = ''
  let activeTurnId = ''
  let pollController = null
  let rebindEpoch = 0

  async function api(action, body, timeoutMs, externalController) {
    const controller = externalController || new AbortController()
    const timer = setTimeout(() => controller.abort(), timeoutMs || 30000)
    let response
    try {
      response = await fetchImpl(server + '/api/external/member/' + action, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + key },
        body: JSON.stringify(Object.assign({ worker: workerId }, body || {})),
        signal: controller.signal,
      })
    } finally {
      clearTimeout(timer)
    }
    const text = await response.text()
    let data = {}
    try { data = JSON.parse(text) } catch { /* non-JSON body */ }
    if (!response.ok) {
      const error = new Error(data.error || ('HTTP ' + response.status))
      error.code = response.status
      throw error
    }
    return data
  }

  function taskApi(action, task, body, timeoutMs) {
    const merged = Object.assign({ task: task.id, lease: task.lease }, body || {})
    if (scope) { merged.room = scope; merged.binding_token = bindingToken }
    return api(action, merged, timeoutMs || 10000)
  }

  async function acknowledgeStop(task) {
    try {
      await taskApi('stop-ack', task, {}, 3000)
    } catch (error) {
      log('停止回执未送达：' + ((error && error.message) || error))
    }
  }

  async function submitWithRetry(text, meta) {
    let attempts = 0
    while (attempts < MAX_SUBMIT_RETRIES && !stopped) {
      attempts += 1
      let result = null
      let drop = ''
      try {
        result = await host.submitPrompt(text, meta)
        drop = (result && result.drop) || ''
      } catch (error) {
        drop = String((error && error.message) || error)
      }
      if (!drop) {
        return {
          drop: '',
          turnId: (result && result.turnId) || (host.currentTurnId ? host.currentTurnId() : '') || '',
          afterUuid: (result && result.afterUuid) || '',
        }
      }
      if (!isRefusal(drop)) return { drop, turnId: '', afterUuid: '' }
      log('提交被桌面端拒绝（用户中断后等待用户输入），稍后重试：' + drop)
      await new Promise(resolve => setTimeout(resolve, retryDelayMs))
    }
    return { drop: '桌面端会话被用户中断，等待用户在会话里输入后才能继续', turnId: '', afterUuid: '' }
  }

  async function execute(task) {
    const cached = receipts.cachedResult(task.id)
    if (cached !== null) {
      log('命中本地任务回执，直接重传结果而不重跑：' + task.id)
      await safeReply(task, cached)
      return
    }
    if (!receipts.begin(task.id)) {
      const existing = receipts.cachedResult(task.id) || Object.assign({}, INTERRUPTED_RESULT)
      await safeReply(task, existing)
      return
    }

    activeTaskId = task.id
    activeTurnId = ''
    try {
      const submitted = await submitWithRetry(task.prompt || '', { taskId: task.id, room: task.room || scope })
      if (submitted.drop) {
        const failAnswer = { ok: false, text: '无法把任务提交进桌面端会话：' + submitted.drop, session: '' }
        receipts.finish(task.id, failAnswer)
        await safeReply(task, failAnswer)
        return
      }
      activeTurnId = submitted.turnId || (host.currentTurnId ? host.currentTurnId() : '') || ''
      const afterUuid = submitted.afterUuid || ''

      let heartbeatDead = null
      let abortConfirmed = false
      let turnOpen = true

      async function requestTargetedAbort() {
        const tid = activeTurnId || (host.currentTurnId ? host.currentTurnId() : '') || ''
        try {
          const res = await host.abortTurn(tid)
          if (res === undefined || res === null || res === true || (typeof res === 'object' && res.stopped !== false)) {
            abortConfirmed = true
          }
        } catch (error) {
          log('取消桌面端 turn 被拒绝或失败（保护用户手动轮次）：' + ((error && error.message) || error))
        }
      }

      const heartbeat = (async () => {
        while (!stopped && turnOpen) {
          await new Promise(resolve => setTimeout(resolve, heartbeatSeconds * 1000))
          if (!turnOpen) return
          if (!activeTurnId && host.currentTurnId) {
            activeTurnId = host.currentTurnId() || ''
          }
          try {
            const hb = await taskApi('heartbeat', task)
            if (hb && hb.state && hb.state !== 'claimed') {
              const err = new Error('task state ' + hb.state)
              err.code = 410
              throw err
            }
          } catch (error) {
            heartbeatDead = error
            await requestTargetedAbort()
            return
          }
        }
      })()
      heartbeat.catch(() => {})

      const outcome = await host.waitTurn(activeTurnId)
      turnOpen = false
      if (heartbeatDead) {
        if (!abortConfirmed) await requestTargetedAbort()
        const stoppedOk = abortConfirmed || Boolean(outcome && outcome.isAborted)
        receipts.finish(task.id, { ok: false, text: '任务已在 AnY 端取消', session: '' })
        if (stoppedOk) {
          await acknowledgeStop(task)
          log('任务租约已失效，宿主已确认取消 turn，不再回复（HTTP ' + (heartbeatDead.code || '?') + '）')
        } else {
          log('任务租约已失效，但宿主未确认取消，已丢弃迟到结果')
        }
        return
      }
      if (outcome && outcome.isAborted) {
        const abortedAnswer = { ok: false, text: '桌面端 turn 被中断（用户停止或会话取消）', session: '' }
        receipts.finish(task.id, abortedAnswer)
        await safeReply(task, abortedAnswer)
        return
      }
      let text = ''
      try {
        text = (await host.readReply(afterUuid, outcome)) || ''
      } catch {
        text = ''
      }
      if (!text.trim() && outcome && typeof outcome.answer === 'string' && outcome.answer.trim()) {
        text = outcome.answer
      }
      if (!text.trim()) {
        const emptyAnswer = { ok: false, text: '桌面端 turn 结束但没有可读回复', session: '' }
        receipts.finish(task.id, emptyAnswer)
        await safeReply(task, emptyAnswer)
        return
      }
      const answer = {
        ok: true,
        text,
        session: String((outcome && outcome.session) || nativeSession || ''),
      }
      receipts.finish(task.id, answer)
      await safeReply(task, answer)
    } finally {
      activeTaskId = ''
      activeTurnId = ''
    }
  }

  async function safeReply(task, answer) {
    let attempts = 0
    while (attempts < 3 && !stopped) {
      attempts += 1
      try {
        await taskApi('reply', task, answer)
        return
      } catch (error) {
        const code = error && error.code
        if (code === 401 || code === 403 || code === 409 || code === 410 || code === 413) {
          if (code === 410) await acknowledgeStop(task)
          log('回复被拒绝（任务已失效，不重复执行）：' + error.message)
          return
        }
        if (attempts < 3) {
          await new Promise(resolve => setTimeout(resolve, 1000))
        } else {
          log('回复提交失败（已保留本地回执供重连重传）：' + error.message)
        }
      }
    }
  }

  async function loop() {
    let backoff = 2
    while (!stopped) {
      try {
        if (!connected) {
          const epoch = rebindEpoch
          const hello = {
            device,
            workdir,
            allow_work: allowWork,
            transport,
            adapter,
          }
          if (scope) {
            hello.room = scope
            hello.native_session = nativeSession
            hello.binding_challenge = bindingChallenge
            if (bindingToken) hello.binding_token = bindingToken
          }
          const registration = await api('connect', hello)
          if (epoch !== rebindEpoch) {
            continue
          }
          if (scope && registration && registration.binding_token) {
            bindingToken = registration.binding_token
          }
          connected = true
          log('已连接会议室，等待任务')
          if (host.status) host.status('AnY：已连接，等待任务')
        }
        const poll = { timeout: pollSeconds }
        if (scope) { poll.room = scope; poll.binding_token = bindingToken }
        pollController = new AbortController()
        let result
        try {
          result = await api('receive', poll, (pollSeconds + 10) * 1000, pollController)
        } finally {
          pollController = null
        }
        backoff = 2
        if (result && (result.release || result.stopped)) {
          log('会议室请求释放此会话，待命结束')
          if (host.status) host.status('AnY：会话已交还，待命结束')
          if (scope && result.release) {
            api('release', { room: scope, binding_token: bindingToken }, 5000).catch(() => {})
          }
          stopped = true
          return
        }
        const task = result && result.task
        if (task && task.id && task.lease) {
          if (host.status) host.status('AnY：正在会话里执行任务…')
          await execute(task)
          if (host.status) host.status('AnY：等待任务')
        }
      } catch (error) {
        if (stopped) return
        if (!connected && error && error.name === 'AbortError') {
          backoff = 2
          continue
        }
        connected = false
        log('连接中断（' + error.message + '），' + backoff + ' 秒后重连')
        await new Promise(resolve => setTimeout(resolve, backoff * 1000))
        backoff = Math.min(backoff * 2, 60)
      }
    }
  }

  return {
    workerId,
    receipts,
    status() {
      return {
        connected,
        stopped,
        workerId,
        room: scope,
        nativeSession,
        activeTaskId,
        activeTurnId,
        transport,
        adapter,
      }
    },
    rebind(next) {
      if (next.server) server = String(next.server).replace(/\/+$/, '')
      if (next.key) key = String(next.key)
      if (next.device) device = String(next.device)
      if (typeof next.workdir === 'string') workdir = next.workdir
      if (typeof next.allowWork === 'boolean') allowWork = next.allowWork
      if (typeof next.room === 'string') scope = next.room
      if (typeof next.nativeSession === 'string') nativeSession = next.nativeSession
      if (typeof next.bindingChallenge === 'string') bindingChallenge = next.bindingChallenge
      bindingToken = String(next.bindingToken || '')
      rebindEpoch += 1
      connected = false
      if (pollController) {
        try { pollController.abort() } catch { /* ignore */ }
      }
    },
    async start() {
      stopped = false
      await loop()
    },
    stop() {
      stopped = true
      if (pollController) {
        try { pollController.abort() } catch { /* ignore */ }
      }
      if (connected) {
        const body = scope ? { room: scope, binding_token: bindingToken } : {}
        api('disconnect', body, 5000).catch(() => {})
        connected = false
      }
    },
    _api: api,
    _execute: execute,
  }
}

module.exports = { createWorker, createReceipts, isRefusal, INTERRUPTED_RESULT }
