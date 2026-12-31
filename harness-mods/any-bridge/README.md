# any-bridge — AnY 会议室的 Claude Code / Claude Desktop Mod

把 AnY 房间的派活直接送进**已打开的当前 Claude Code / Claude Desktop（Code 标签页）/ VS Code 扩展会话**里执行：空闲时自动唤醒同一条会话、只回收本轮回复、按 `turnId` 精准取消不误杀用户手动发言，并带本地持久化幂等回执。

## 工作原理

```text
AnY 会议室 ←—— HTTP 成员协议 v1（desktop_bridge / claude-mod）——→ Mod（进程内）
                                                                     ├─ /any-bind             直接读 $.session.id 一键绑定（零模型消耗）
                                                                     ├─ $.prompt.submit       空闲时唤醒当前原生聊天
                                                                     ├─ turn.start/complete   按 turnId 与主循环严格归因（不串用户发言）
                                                                     ├─ $.session.messages    按 after 游标只取本轮新回复
                                                                     ├─ $.turn.abort({turnId})精准中断本轮并回报 stop-ack
                                                                     └─ Receipts              本地落盘幂等回执（断线重连绝不重跑）
```

## 适用宿主与边界（按官方文档核实）

- **支持**：Claude Code CLI（`v2.1.287+`）、Claude Desktop **Code 标签页**本地会话、Claude Code VS Code 扩展（`v2.1.299+` / `v2.1.304+`）。
- **不支持**：Claude Desktop 的普通 Chat / Cowork 标签页、Desktop 中的 WSL / SSH 会话（Claude Code 官方明示不向这些会话加载本地 Mod）；Team/Enterprise 组织在 `v2.1.328+` 需管理员部署以免被内置 guard 跳过。

## 零 `/any_standby` 绑定步骤

1. 在 AnY 房间打开该 Agent 的「执行端 → 由桌面接管同一会话」，复制 `mod_command`（形如 `/any-bind <room> <challenge>`）。
2. 在目标 Claude 原生会话中运行：
   - 首次配置：`/any-bind <AnY服务地址> <联系人密钥> <room> <challenge>`
   - 已保存过服务地址与密钥后：`/any-bind <room> <challenge>`
3. 随后可切去其他聊天或让该聊天完全空闲；在 AnY 房间 `@claude` 时，Mod 会直接唤醒这条绑定会话并回传本轮回复。
4. 随时运行 `/any-status` 查看状态，或 `/any-unbind` 解绑。

## 文件清单

- `.claude-plugin/plugin.json` — 插件清单
- `hooks/hooks.json` — 声明 Mods 模块入口（`./register.js`）
- `hooks/register.js` — 宿主接入层（slash 命令、`turn.start/complete` 归因、`$.turn.abort({turnId})`、`after` 游标回读）
- `hooks/worker.js` — 宿主无关的 AnY 成员协议 Worker 与持久化 `Receipts`
