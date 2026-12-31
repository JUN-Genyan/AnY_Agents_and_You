// Claude Code / Claude Desktop (Code tab) / VS Code Mod entry:
// wires the host-agnostic AnY member-protocol worker to the official Claude Code
// mods API (see claude-code.d.ts: $.prompt.submit, turn.start/turn.complete,
// $.turn.abort({ turnId }), $.session.id, $.session.messages({ after }),
// $.command.register).
//
// Zero-standby UX:
//   - User opens an existing native chat, runs `/any-bind <room> <challenge>`
//     (or `/any-bind <server> <key> <room> <challenge>` or pastes JSON).
//   - The mod reads $.session.id directly and binds without any LLM turn.
//   - When idle, AnY tasks wake ONLY this bound session via $.prompt.submit.
//   - Turn correlation locks `activeTurnId` on `turn.start` (main loop only) so
//     user manual prompts never leak replies into AnY and $.turn.abort({ turnId })
//     can never cancel a user's manual turn.

const fs = require('fs')
const os = require('os')
const path = require('path')
const { createWorker } = require('./worker.js')

function dataDir() {
  if (process.env.PLUGIN_DATA) return process.env.PLUGIN_DATA
  return path.join(os.homedir(), '.ai-bridge', 'claude-mod')
}

function configPaths() {
  return [
    path.join(dataDir(), 'config.json'),
    path.join(__dirname, 'config.json'),
  ]
}

function readConfig() {
  let stored = {}
  for (const file of configPaths()) {
    try {
      const parsed = JSON.parse(fs.readFileSync(file, 'utf8'))
      if (parsed && typeof parsed === 'object') {
        stored = Object.assign({}, stored, parsed)
        break
      }
    } catch { /* absent or unreadable */ }
  }
  return {
    server: process.env.ANY_SERVER || stored.server || '',
    key: process.env.ANY_KEY || stored.key || '',
    device: process.env.ANY_DEVICE || stored.device || 'Claude Code 桌面会话',
    room: process.env.ANY_ROOM || stored.room || '',
    nativeSession: process.env.ANY_SESSION || stored.native_session || '',
    bindingChallenge: process.env.ANY_CHALLENGE || stored.binding_challenge || '',
    allowWork: process.env.ANY_ALLOW_WORK === '1' || stored.allow_work === true,
  }
}

function saveConfig(patch) {
  const dir = dataDir()
  try {
    fs.mkdirSync(dir, { recursive: true })
    const file = path.join(dir, 'config.json')
    let existing = {}
    try { existing = JSON.parse(fs.readFileSync(file, 'utf8')) || {} } catch { /* fresh */ }
    const merged = Object.assign({}, existing, patch)
    fs.writeFileSync(file, JSON.stringify(merged, null, 2), 'utf8')
  } catch { /* best-effort persistence */ }
}

function parseBindArgs(raw) {
  const text = String(raw || '').trim()
  if (!text) return {}
  if (text.startsWith('{')) {
    try {
      const obj = JSON.parse(text)
      return {
        server: obj.server || '',
        key: obj.key || '',
        room: obj.room || '',
        bindingChallenge: obj.challenge || obj.binding_challenge || '',
        allowWork: typeof obj.allow_work === 'boolean' ? obj.allow_work : undefined,
      }
    } catch {
      return { error: '绑定 JSON 格式无效' }
    }
  }
  const parts = text.split(/\s+/).filter(Boolean)
  if (parts.length === 2) {
    return { room: parts[0], bindingChallenge: parts[1] }
  }
  if (parts.length >= 4) {
    return { server: parts[0], key: parts[1], room: parts[2], bindingChallenge: parts[3] }
  }
  return { error: '用法：/any-bind <room> <challenge> 或 /any-bind <server> <key> <room> <challenge>' }
}

function createModHost(apiState) {
  let submitting = false
  let pendingText = ''
  let lastSubmittedText = ''
  let activeTurnId = ''
  let pendingTurn = null
  let lastAfterUuid = ''
  let foreignPrompts = 0
  let ourPromptSeen = false
  const runningForeignTurnIds = new Set()

  async function snapshotAfterUuid() {
    const $ = apiState.$
    if (!$ || !$.session || !$.session.messages) return ''
    try {
      const recent = await $.session.messages({ last: 1 })
      if (Array.isArray(recent) && recent.length > 0 && recent[recent.length - 1].uuid) {
        return String(recent[recent.length - 1].uuid)
      }
    } catch { /* host may not support { last: 1 } */ }
    return ''
  }

  return {
    get activeTurnId() { return activeTurnId },
    get submitting() { return submitting },
    onPromptSubmit(e) {
      const fromPlugin = Boolean(e && e.origin && e.origin.kind === 'plugin')
      const textMatches = Boolean(e && typeof e.text === 'string' && submitting && e.text === pendingText)
      if (submitting && (fromPlugin || textMatches)) {
        ourPromptSeen = true
        return
      }
      if (e && e.origin && e.origin.kind && e.origin.kind !== 'plugin') {
        foreignPrompts += 1
      }
    },
    onTurnStart(e) {
      if (e && e.agentId !== undefined) return   // ignore subagents / teammates
      const tid = (e && e.turnId) ? String(e.turnId) : ''
      if (!submitting) {
        if (tid) runningForeignTurnIds.add(tid)
        if (foreignPrompts > 0) foreignPrompts -= 1
        return
      }
      if (foreignPrompts > 0 && !ourPromptSeen) {
        foreignPrompts -= 1
        if (tid) runningForeignTurnIds.add(tid)
        return
      }
      if (!activeTurnId && tid) {
        activeTurnId = tid
      }
    },
    onTurnComplete(e, sessionId) {
      if (e && e.agentId !== undefined) return   // ignore subagents
      const tid = (e && e.turnId) ? String(e.turnId) : ''
      if (tid && runningForeignTurnIds.has(tid)) {
        runningForeignTurnIds.delete(tid)
        return
      }
      if (!pendingTurn) return
      // Strict turnId guard: never resolve AnY's wait from an unrelated user turn!
      if (activeTurnId && tid && tid !== activeTurnId) {
        return
      }
      if (!submitting && !activeTurnId) return
      const resolve = pendingTurn
      const finishedTurnId = tid || activeTurnId
      pendingTurn = null
      submitting = false
      pendingText = ''
      ourPromptSeen = false
      activeTurnId = ''
      resolve({
        isAborted: Boolean(e && (e.isAborted || e.reason === 'aborted')),
        reason: (e && e.reason) || 'answer',
        turnId: finishedTurnId,
        session: String(sessionId || ''),
        answer: (e && typeof e.answer === 'string') ? e.answer : '',
      })
    },
    onSessionStop() {
      runningForeignTurnIds.clear()
      foreignPrompts = 0
      if (pendingTurn) {
        const resolve = pendingTurn
        pendingTurn = null
        submitting = false
        pendingText = ''
        ourPromptSeen = false
        activeTurnId = ''
        resolve({ isAborted: true, reason: 'aborted', turnId: '', session: '', answer: '' })
      }
    },
    currentTurnId() {
      return activeTurnId
    },
    async submitPrompt(text) {
      const $ = apiState.$
      lastAfterUuid = await snapshotAfterUuid()
      submitting = true
      pendingText = String(text || '')
      lastSubmittedText = pendingText
      ourPromptSeen = false
      activeTurnId = ''
      try {
        const result = await $.prompt.submit({ text: pendingText })
        const drop = (result && result.drop) || ''
        if (drop) {
          submitting = false
          pendingText = ''
          ourPromptSeen = false
          return { drop }
        }
        if (result && result.turnId) {
          activeTurnId = String(result.turnId)
        }
        return { drop: '', turnId: activeTurnId, afterUuid: lastAfterUuid }
      } catch (error) {
        submitting = false
        pendingText = ''
        ourPromptSeen = false
        throw error
      }
    },
    waitTurn() {
      return new Promise(resolve => { pendingTurn = resolve })
    },
    async abortTurn(turnId) {
      const $ = apiState.$
      const targetId = String(turnId || activeTurnId || '')
      if (!targetId) {
        return { stopped: false, reason: '尚未拿到本轮 turnId，为保护用户手动轮次拒绝盲目中断' }
      }
      try {
        await $.turn.abort({ turnId: targetId })
        return { stopped: true, turnId: targetId }
      } catch (error) {
        return { stopped: false, reason: String((error && error.message) || error) }
      }
    },
    async readReply(afterUuid, outcome) {
      const $ = apiState.$
      const cursor = afterUuid || lastAfterUuid || ''
      let messages = []
      try {
        messages = cursor
          ? await $.session.messages({ after: cursor })
          : await $.session.messages()
      } catch {
        try { messages = await $.session.messages() } catch { messages = [] }
      }
      if (!Array.isArray(messages)) messages = []
      if (cursor) {
        let startIdx = 0
        if (lastSubmittedText) {
          for (let i = messages.length - 1; i >= 0; i -= 1) {
            const msg = messages[i]
            if (msg && msg.role === 'user' && typeof msg.text === 'string' && msg.text.trim() === lastSubmittedText.trim()) {
              startIdx = i + 1
              break
            }
          }
        }
        const texts = []
        for (let i = startIdx; i < messages.length; i += 1) {
          const msg = messages[i]
          if (msg && msg.role === 'user') break
          if (msg && msg.role === 'assistant' && typeof msg.text === 'string' && msg.text.trim()) {
            texts.push(msg.text.trim())
          }
        }
        if (texts.length) return texts.join('\n\n')
      } else {
        for (let idx = messages.length - 1; idx >= 0; idx -= 1) {
          const msg = messages[idx]
          if (msg && msg.role === 'assistant' && typeof msg.text === 'string' && msg.text.trim()) {
            return msg.text.trim()
          }
        }
      }
      return (outcome && typeof outcome.answer === 'string') ? outcome.answer.trim() : ''
    },
    status(text) {
      try { if (apiState.$ && apiState.$.ui && apiState.$.ui.status) apiState.$.ui.status(text) } catch { /* cosmetic */ }
    },
  }
}

function register(on, options) {
  const apiState = { $: null }
  const host = createModHost(apiState)
  let worker = null
  const opts = options || {}

  function makeFetch($) {
    return (url, init) => $.http.fetch(url, init).then(async response => ({
      ok: response.status >= 200 && response.status < 300,
      status: response.status,
      text: () => (typeof response.text === 'function' ? response.text() : Promise.resolve(String(response.text || ''))),
    }))
  }

  function startOrRebind($, cfg) {
    const nativeSession = String(($.session && $.session.id) || cfg.nativeSession || '')
    if (!cfg.server || !cfg.key) {
      host.status('AnY：未配置会议室地址或成员密钥，请运行 /any-bind <server> <key> <room> <challenge>')
      return false
    }
    if (worker) {
      worker.rebind({
        server: cfg.server,
        key: cfg.key,
        device: cfg.device,
        room: cfg.room,
        nativeSession,
        bindingChallenge: cfg.bindingChallenge,
        allowWork: cfg.allowWork,
      })
      if (worker.status().stopped) {
        worker.start().catch(err => {
          try { $.ui.log('AnY 连接端退出：' + ((err && err.message) || err)) } catch { /* cosmetic */ }
        })
      }
      return true
    }
    worker = createWorker({
      server: cfg.server,
      key: cfg.key,
      device: cfg.device,
      room: cfg.room,
      nativeSession,
      bindingChallenge: cfg.bindingChallenge,
      allowWork: cfg.allowWork,
      transport: 'desktop_bridge',
      adapter: 'claude-mod',
      receiptsDir: path.join(dataDir(), 'receipts'),
      host,
      fetchImpl: makeFetch($),
      log: line => { try { $.ui.log(line) } catch { /* cosmetic */ } },
    })
    worker.start().catch(error => {
      try { $.ui.log('AnY 连接端退出：' + ((error && error.message) || error)) } catch { /* cosmetic */ }
    })
    return true
  }

  async function registerCommands($) {
    if (!$.command || typeof $.command.register !== 'function') return
    try {
      await $.command.register({ name: 'any-bind', description: '将当前 Claude 会话绑定到 AnY 房间（零模型消耗）' })
      await $.command.register({ name: 'any-unbind', description: '解绑当前会话与 AnY 房间的连接' })
      await $.command.register({ name: 'any-status', description: '查看当前会话的 AnY 桌面绑定状态' })
    } catch { /* older builds may not expose $.command.register */ }
  }

  on('session.start', async ($, e, next) => {
    apiState.$ = $
    await registerCommands($)
    const cfg = Object.assign(readConfig(), {
      server: opts.server || readConfig().server,
      key: opts.key || readConfig().key,
    })
    startOrRebind($, cfg)
    return next(e)
  })

  on('command.run', { command: 'any-bind' }, async ($, e) => {
    apiState.$ = $
    const parsed = parseBindArgs(e && e.args)
    if (parsed.error) return { text: parsed.error }
    const base = readConfig()
    const merged = {
      server: parsed.server || opts.server || base.server,
      key: parsed.key || opts.key || base.key,
      device: base.device,
      room: parsed.room || base.room,
      nativeSession: String(($.session && $.session.id) || base.nativeSession || ''),
      bindingChallenge: parsed.bindingChallenge || base.bindingChallenge,
      allowWork: parsed.allowWork !== undefined ? parsed.allowWork : base.allowWork,
    }
    if (!merged.server || !merged.key || !merged.room || !merged.bindingChallenge) {
      return { text: '缺少必填项。请运行：/any-bind <server> <key> <room> <challenge>（已配置地址与密钥时可简写为 /any-bind <room> <challenge>）。' }
    }
    saveConfig({ server: merged.server, key: merged.key, device: merged.device, allow_work: merged.allowWork })
    startOrRebind($, merged)
    return { text: `已发起绑定：原生会话 ${merged.nativeSession || '(等待会话 ID)'} → AnY 房间 ${merged.room}（无需 /any_standby）。` }
  })

  on('command.run', { command: 'any-unbind' }, async ($) => {
    apiState.$ = $
    if (worker) {
      worker.stop()
      host.status('AnY：已解绑当前会话')
      return { text: '已停止当前会话的 AnY 桌面绑定。' }
    }
    return { text: '当前会话未绑定 AnY。' }
  })

  on('command.run', { command: 'any-status' }, async ($) => {
    apiState.$ = $
    const sid = ($.session && $.session.id) || ''
    if (!worker) return { text: `AnY 未绑定（当前原生会话：${sid || '未知'}）。` }
    const st = worker.status()
    return {
      text: `AnY 桌面绑定：${st.connected ? '在线' : '未连接'} · 房间=${st.room || '全局'} · 会话=${st.nativeSession || sid} · 活跃任务=${st.activeTaskId || '无'} · turnId=${st.activeTurnId || '无'}`,
    }
  })

  on('prompt.submit', async ($, e, next) => {
    apiState.$ = $
    host.onPromptSubmit(e)
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    apiState.$ = $
    host.onTurnStart(e)
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    apiState.$ = $
    host.onTurnComplete(e, $.session && $.session.id)
    return next(e)
  })

  on('session.stop', async ($, e, next) => {
    apiState.$ = $
    host.onSessionStop()
    if (worker) worker.stop()
    return next(e)
  })
}

module.exports = { register, parseBindArgs, createModHost }
