# AnY 桌面绑定插件（OpenCode Desktop / TUI）

通过 OpenCode 官方共享本地后台服务（Windows 默认 `http://127.0.0.1:28894`，macOS/Linux 默认 `http://127.0.0.1:49374`）把桌面已经打开的一条原生 OpenCode 会话绑定到 AnY 房间。

## 工作方式

- **无需 `/any_standby` 死循环**：连接等待由本机连接程序 `any desktop opencode`（`bridge/opencode_desktop.py`）负责，模型空闲时零 token 消耗。
- **同会话空闲唤醒**：AnY 房间里 `@opencode` 时，通过 `POST /api/session/{sessionID}/prompt`（带幂等 `id` 与隐藏 `metadata`）唤醒已完全空闲的原会话。
- **保护用户手动轮次**：若用户在桌面正在跑手动轮次，适配器会先等空闲再提交，且取消时只中断属于 AnY 本轮的执行。

## 快速开始

1. 在 AnY 会议室的 Agent 执行端设置里点击「由桌面接管同一会话」，复制生成的 `any desktop opencode ...` 命令。
2. （可选）将本目录放入项目的 `.opencode/plugins/` 或用户 `~/.config/opencode/plugins/`，在目标对话中查看当前 `sessionID`。
3. 运行 `any desktop opencode --agent opencode --room <ROOM> --challenge <CHALLENGE> [--session <SESSION_ID>]`（省略 `--session` 时自动读取 `/api/session/active`）。
