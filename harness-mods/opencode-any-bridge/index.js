// OpenCode plugin companion for AnY Desktop Session Integration.
//
// Exposes an `any_bind_info` tool and lightweight session tracker so a user inside
// an open OpenCode Desktop / TUI chat can inspect the exact native `sessionID`
// and copy the zero-standby `any desktop opencode ...` command without any
// external polling loop inside the model.

export function defaultOpencodeUrl() {
  if (process.env.OPENCODE_SERVER_URL) {
    return process.env.OPENCODE_SERVER_URL.replace(/\/+$/, '')
  }
  return process.platform === 'win32'
    ? 'http://127.0.0.1:28894'
    : 'http://127.0.0.1:49374'
}

export function buildBindCommand({ agent = 'opencode', room = '<ROOM_ID>', challenge = '<CHALLENGE>', sessionId = '' } = {}) {
  const parts = [
    'any', 'desktop', 'opencode',
    '--agent', agent,
    '--room', room,
    '--challenge', challenge,
  ]
  if (sessionId) {
    parts.push('--session', sessionId)
  }
  return parts.join(' ')
}

export const AnYBridgePlugin = async ({ directory } = {}) => {
  let lastSessionId = ''
  return {
    event: async ({ event }) => {
      const sid =
        event?.properties?.sessionID ||
        event?.properties?.info?.id ||
        event?.sessionID ||
        ''
      if (typeof sid === 'string' && sid) {
        lastSessionId = sid
      }
    },
    tool: {
      any_bind_info: {
        description: '返回当前 OpenCode 原生会话 ID 与共享本地服务地址，生成 AnY 零待命绑定命令（不在模型里循环轮询）。',
        args: {
          agent: { type: 'string', description: 'AnY 中的 Agent ID（默认 opencode）' },
          room: { type: 'string', description: 'AnY 房间 ID' },
          challenge: { type: 'string', description: 'AnY 桌面接管一次性 challenge' },
        },
        async execute(args, context) {
          const sid = (context && context.sessionID) || lastSessionId || ''
          const url = defaultOpencodeUrl()
          const cmd = buildBindCommand({
            agent: (args && args.agent) || 'opencode',
            room: (args && args.room) || '<ROOM_ID>',
            challenge: (args && args.challenge) || '<CHALLENGE>',
            sessionId: sid,
          })
          return JSON.stringify({
            sessionID: sid,
            opencodeServerUrl: url,
            workdir: directory || '',
            command: cmd,
          }, null, 2)
        },
      },
    },
  }
}

export default AnYBridgePlugin
