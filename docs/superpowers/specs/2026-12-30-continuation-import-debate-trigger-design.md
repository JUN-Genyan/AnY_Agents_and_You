# AnY 续接会话、Harness 会话导入与论道触发设计（2026-12-30）

本文档记录三项核心能力的统一设计与分期实施规划，覆盖桌面端、Web、CLI/TUI、便携版与成员连接端：

1. **论道 Harness 触发与内联提案卡**（Phase 1）
2. **续接会话（Plan A：父子独立子 Room）**（Phase 2）
3. **导入 Harness 原生会话与二三梯队适配**（Phase 3）

---

## 一、设计总原则

1. **严守「两端一会话同步」**：任何 AnY 会话里，每个 Agent 仍严格绑定唯一一条原生会话（`execution._check_unique` 不被破坏），不让两个 AnY 会话共用同一条底层原生会话。
2. **诚实能力边界**：不向用户伪造不支持的原生能力（例如无原生导出/fork 的 Harness 诚实说明并走安全降级）。
3. **删除语义与所有权一致**：
   - **直接迁移导入**：原原生会话所有权转交 AnY，删除 AnY 会话时**一并删除原原生会话**（并在删除确认中明确告知）。
   - **复制/Fork 导入**：原原生会话仅作只读来源保留（不入 `meeting_sessions`），**不影响原会话**；但新创建的副本原生会话归属 AnY 会话，删除 AnY 会话时**一并删除该副本会话**。
4. **零配置顺滑体验**：优先减少多轮文字问答和参数手填，使用结构化提案卡、一键预设和直启通道。

---

## 二、Phase 1：论道 Harness 触发（内联提案卡 + 自动直启）

### 2.1 目标体验

用户在会话中发送 `@agent 请针对某某议题进行论道`（或附带参数如「最少有效 2 轮，最多 4 轮，由 claude 截至」）：

1. **第一被 `@` 者主责统筹**：本地规则在 `group_dispatch.plan` 中识别论道触发意图（消息包含 `@agent` 且表达针对某议题发起论道/辩论，且用户未手动改选接收者、未在论道中），默认只唤醒**第一个被 `@` 的可用 Agent**；其余被 `@` 的 Agent 作为候选参辩者传入上下文。并在发前预览提示原因，用户可一键改回普通群发以消除误判。
2. **一次推理，两种落点**：
   - **参数齐全 / 用户明确要求直接开始**（`auto_start=true`）：该 Agent 回合结束后，自动按参数启动论道，无需再次确认。
   - **存在缺省或可调项**（`auto_start=false`）：在 Agent 回复下方渲染**内联可编辑论道提案卡（Debate Proposal Card）**，预填 Agent 从上下文提炼的议题、参辩人、主持人、轮数预设（`快速 2轮` / `标准 3轮·有效≥1` / `深挖 5轮·有效≥2` / `自定义`）、截至人（`closer`）、首轮盲发开关，用户点击「立即开始论道」直接调用 `POST /api/r/{room}/debate/start`，**零二次大模型往返**。

### 2.2 `closer`（由谁截至）引擎语义

在 `bridge/debate.py` 为论道状态新增 `closer` 字段，允许值：

| 值 | 含义 |
|---|---|
| `"consensus"`（默认） | 全员本轮可总结或跳过（且满足下限与最少有效轮数）时进入总结，完全兼容既有行为 |
| `"<agent_id>"`（参辩 Agent 之一） | 满足轮次下限与最少有效轮数后，只要指定的截至 Agent 在本轮回复末尾标注 `【可总结】`（或本轮全员跳过），即进入总结；其他参辩者的 `【可总结】` 仅作参考，并在提示词中明确告知谁拥有截至权 |
| `"user"` | 仅由用户手动点击「收尾」或达到轮数上限 `max_rounds` 时才进入总结；Agent 不提前自动收尾 |

`closer` 同样写入 `debate.snapshot(room)`、支持断点恢复与继续论道，并在桌面端/Web 论道表单、TUI `DebateForm` 和 CLI 中透出。

### 2.3 双通道提案协议（覆盖全梯队 Harness）

为避免 `debate.start()` 与正在执行回合的 `room.busy_for()` 锁冲突，Agent 在回合中**只暂存提案，不直接阻塞开跑**：

1. **通道 A（MCP 工具）**：在 `bridge/mcp.py` 的 `ROOM_TOOLS` 增加 `propose_debate`：
   - 参数：`topic`, `participants?`, `moderator?`, `min_rounds?`, `max_rounds?`, `min_effective_rounds?`, `closer?`, `blind_first?`, `auto_start?`, `reason?`
   - 校验后写入 `room.state["pending_debate_proposal"][ai]`，返回简短确认。
2. **通道 B（结构化页脚指令）**：所有 CLI / HTTP / Bridge / 外部成员均可直接输出一行页脚指令（与 `【等待】` / `【公告】` 同范式）：
   ```text
   【论道提案】{"topic":"...", "participants":["claude","codex"], "min_effective_rounds":2, "max_rounds":4, "closer":"claude", "auto_start":false}
   ```
   `room_runner.py` 在回合完成解析回复时剥离该指令行并解析提案（同回合如已调用 MCP 工具则优先采用工具提交的提案）。

### 2.4 回合后释放锁再启动

在 `room_runner.py` 的 `process_job` 完成并释放 `ai_lock`、把 `ai` 移出 `state["running"]` 之后（若 `pending` 为空且当前未在论道）：

- 提案内容挂载到该条助手消息的 `debate_proposal` 字段（持久化至 SQLite/JSONL，刷新不丢）。
- 若 `auto_start=True` 且无未完成断点且当前房间空闲：立即在锁外尝试 `debate.start(room, proposal, device=...)`，成功则把提案状态标记为 `started`；若启动失败（如存在未恢复断点或仅剩 1 位参辩者），优雅回退为 `pending` 态展示内联提案卡并附带原因提示。
- 若 `auto_start=False`：保留 `status="pending"`，前端渲染可编辑内联提案卡；用户点击「开始」时调用 `POST /api/r/{room}/debate/start`（可选带 `proposal_message_id` 将卡片标记为 `started`），或点击「忽略」调用 `POST /api/r/{room}/debate/proposal/dismiss` 标记为 `dismissed`。

---

## 三、Phase 2：续接会话（Plan A：父子独立子 Room）

### 3.1 核心方案

原生 `fork`（如 Codex `thread/fork`、Claude `--fork-session`）会完整拷贝历史 token，无法解决上下文过长问题。Plan A 采用**新建独立子 Room + 可编辑交接摘要 + 全新 1:1 原生会话**：

- **父子谱系元数据**（存入 `meta`）：
  - 子会话：`lineage: {parent_id, parent_title, forked_at_msg_id, created_at}`
  - 父会话：`children: [{id, title, created_at, forked_at_msg_id}]`
- **交接摘要生成（零门槛可编辑）**：
  - `POST /api/r/{room}/continue/preview` 生成默认交接包（无需阻塞等大模型，毫秒级返回）：包含会议目标、未完成待办、关键公告、最近 N 条有效对话摘录、文件上下文概要；同时支持前端勾选目标成员、标题、是否归档原会话、以及手工润色交接摘要。
  - 若原会话存在上下文占用过高（如任意成员 `ctx_ratio >= 0.80` 或最近发生上下文超长错误），`room_view.py` 透出 `context_alert` 建议提示，前端在顶部/输入栏上方给出轻量「上下文接近上限 · 续接新会话」入口。
- **创建子会话**（`POST /api/r/{room}/continue`）：
  - 继承 `workdir`、成员名单（允许用户增删）、权限/工作模式/回复策略、模型与 effort 覆盖、未完成看板待办（可选）。
  - **不拷贝任何旧原生 `session_id`**，所有成员默认以全新原生会话启动（确保与原会话 100% 独立，仍严格遵守两端一会话同步；桌面接管态的成员自动回落到本机默认执行通道，避免抢占原会话桌面窗口）。
  - 将最终交接摘要写入子会话的 `goal` 或首条 `origin="handoff"` 交接消息，并记录父会话回链系统通知。
  - 可选自动归档父会话（`archive_parent=true`）。
  - 删除父或子会话互不误删对方原生会话。

### 3.2 多端入口

- **桌面端 / Web**：顶部菜单与上下文提醒条提供「续接新会话」弹窗；子会话顶栏显示父会话面包屑链接（一键跳回原会话），父会话侧栏/头部展示子分支列表。
- **TUI**：新增 `/continue-room [标题]` 命令与简化确认流。
- **CLI**：新增 `any continue <room_id> [--title ...] [--archive]` 命令。

---

## 四、Phase 3：导入 Harness 原生会话与二三梯队适配

### 4.1 两种导入模式与联合删除契约

| 模式 | `import_mode` | 绑定到 `meta["{ai}_session"]` 的 ID | 溯源记录（只读，不参与删除） | 删除 AnY 会话时的行为 |
|---|---|---|---|---|
| **直接迁移（默认）** | `"direct"` | 原原生会话 `sid` | `meta["imported_from"]` | **一并删除原原生会话 `sid`** |
| **复制 / Fork 导入** | `"fork"` | 新创建的副本 `forked_sid` | `meta["imported_from"]["origin_session_id"]` | **原会话完全不受影响**；**一并删除副本会话 `forked_sid`** |

实现保障：
- `bridge/room_store.py` 的 `meeting_sessions(meta)` 与 `delete_sessions(...)` 仅收集活跃绑定与 `old_sessions`，**绝不收集** `imported_from.origin_session_id`。
- 只要 `fork` 成功并把 `forked_sid` 写入 `meta[f"{ai}_session"]`，现有 `trash_meeting` / `purge_meeting` -> `delete_sessions` 链路自然实现「直接迁移删原会话、复制导入只删副本不碰原会话」。
- 任何非直接删除（如 `agy`、`opencode`、`bridge` 等）均接入统一 `delete_harness_session(ai, sid)` 路由，删除确认弹窗显式列出将会同步删除的原生会话。

### 4.2 适配器能力扩展（与 `docs/HARNESS_ADAPTERS.md` 统一）

在 `bridge/adapters.py` 与 `bridge/harness_bridge.py` 的 `CAPABILITY_KEYS` 统一扩充 5 项会话生命周期能力：

- `list_sessions`：可枚举本机历史会话列表
- `read_session`：可读取历史对话记录用于导入回显
- `fork_session`：支持原生复制/分叉会话（保留原会话不受影响）
- `delete_session`：支持按 `session_id` 安全删除单个原生会话
- `bind_existing_session`：支持绑定已有 `session_id` 续聊（如 `--resume` / `thread/resume` / `--session`）

在 `any-harness-bridge/1` 协议中增加 4 个**可选**方法（按能力声明按需调用，不破坏已有 bridge 实现）：
- `session/list`
- `session/read`
- `session/fork`
- `session/delete`

### 4.3 三梯队导入适配矩阵

| 梯队 | 代表 Harness | 枚举 (`list`) | 读取 (`read`) | 直接迁移 (`direct`) | 复制导入 (`fork`) | 联合删除 (`delete`) |
|---|---|---|---|---|---|---|
| **第一梯队（完整原生）** | **Codex** (`app-server`) | `thread/list` + `thread/loaded/list`（检测桌面锁） | `thread/read` (`includeTurns=true`) 或本地 JSONL | `thread/resume` 绑定原 `thread_id` | `thread/fork` 生成独立新 `thread_id` | `delete_codex_thread`（已有） |
| **第一梯队（完整原生）** | **Claude Code** | 扫描 `~/.claude/projects/**/*.jsonl` | 解析原生 JSONL 消息 | `--resume <sid>` 绑定原 `sid` | `claude -p --resume <sid> --fork-session` 创建独立副本 | `delete_claude_session`（已有） |
| **第一梯队（完整原生）** | **OpenCode** | `opencode session list --format json` | `opencode session export <id>` | `--session <id>` 绑定原 `id` | `opencode run --session <id> --fork` 生成副本 | `opencode session delete <id>`（已有） |
| **第二梯队 A（半原生 CLI）** | **Antigravity (`agy`)** | `agy conversations list` | 无官方导出 -> 首次引导摘要握手写入房间 | `agy --conversation <id>` 绑定原 ID | 暂不支持原生 fork（UI 诚实禁用或切直接迁移/摘要导入） | `agy conversations clean --yes <id>`（已实测支持单 ID 删除） |
| **第二梯队 B（配置化 CLI / ACP / Bridge）** | **Cursor / Qoder / Grok / Qwen / ACP / 自定义 Bridge** | Presets 声明式 `session_ops` 模板或 `session/list`；无则手动输入 `session_id` | `session_ops.read` / `session/read`；无则摘要握手或粘贴记录 | 凡具备 `resume_flag` / `session/load` 即可绑定 | 声明 `fork` 能力则支持，否则诚实置灰 | 声明 `delete` 能力则联动删除，否则在删除弹窗明确告知无法自动清理原生会话 |
| **第三梯队（封闭桌面应用）** | **Windsurf / Trae / Cherry Studio 等** | 不支持主动拉取 | **MCP 推入导入**：在 `EXT_TOOLS` 新增 `import_to_any` 工具，用户在原应用说「导入到 AnY」即推送标题、目录、摘要与近期对话；另提供手动粘贴 Markdown/JSON 导入 | 创建 AnY 会话并载入上下文 | 天然不修改原应用会话 | 不触碰原应用本地存储 |

### 4.4 迁移后多 Harness 接入与长历史防爆

导入完成后，目标会话即为完整的一等 AnY 房间：
- **来源 Agent**：写入 `meta[f"{ai}_session"] = bound_sid`、`meta["last_seen"][ai] = len(imported_msgs) - 1`，清空 `instruction_seen[ai]`，使其下一轮既不重喂旧历史，又自动注入 AnY 会议室协作规则。
- **新加入的其他 Harness / 论道防爆保护**：修复 `bridge/room_prompts.py` 中 `first=True` 且 `last_seen == -1` 时无上限拼接 `self.messages[0:]` 的隐患——导入长会话时自动写入 `import_checkpoint`（保留导入摘要 + 最近 30 条关键对话边界），新加入的 Harness 首次发言从导入摘要 + 近期边界起读，既完整理解背景又不会撑爆上下文窗口。
- **Codex 桌面占用保护**：导入 Codex 会话前调用 `thread/loaded/list`（若 app-server 可用）探测是否正被桌面端占用；若已占用且选择「直接迁移」，提示用户先关闭原窗口或一键改用「复制导入」。

---

## 五、分期验证与交付清单

每期交付均须同步检查：
- 后端单测（按文件单独运行 `cd tests && python -m unittest <module>`）
- 静态检查（`ruff`、`mypy bridge bridge_boot.py`、`node --check`）
- 多端核对（桌面端/Web、CLI/TUI、便携版、成员连接端）
- 工作区整洁（`python packaging/tidy_workspace.py`）
