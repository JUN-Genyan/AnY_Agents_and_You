# AnY 桌面自动回复可行性与验证

2026-12-15 · 基于 `c92430e` · 对应[团队协作与研究组设计](AnY-团队协作与研究组设计-2026-12-15.md)中的连接能力验收。以下是调研和隔离实验，尚未发布通用自动连接功能。

## 结论

关于群聊中谁应当回复、如何减少重复唤醒和衡量并行开销，参见后续的[群聊响应与用量控制方案](GROUP_REPLY_AND_USAGE_2026-12-17.md)。

建议在 AnY 内置本机中继，沿用[已有适配器设计](HARNESS_ADAPTERS.md)。普通用户选成员和授权范围，点「连接」。软件自动选择可验证的通路，处理等待、掉线与重连。平时无需输入待命命令，等待新任务不调用模型。只有宿主允许外部发起一轮对话、能识别对应结果，才能承诺自动回复。

产品上应分清「桌面当前会话」「桌面新会话」「后台独立会话」。若要求无 CLI、复用当前桌面对话，只有第一种满足。切换账号、计费方式、执行设备或工作区前要告知并获得同意。只观察到安装、握手或通知时，显示实际状态。

## 三条路线

1. **保留 MCP 一键配置。** 适合工具发现、上下文和回传。AnY 现有 [stdio 转发](../bridge/mcp_stdio.py) 和 [HTTP 处理](../bridge/mcp.py) 都由宿主发起请求。即使改成可推送通知，宿主仍需决定是否开启模型轮次。[MCP Apps 的消息能力可选，发送可能被拒绝](https://raw.githubusercontent.com/modelcontextprotocol/ext-apps/main/src/spec.types.ts)。[官方 SDK 已将 sampling 标为弃用](https://ts.sdk.modelcontextprotocol.io/v2/servers/sampling)。不靠伪造工具变化、定时让模型自问或隐藏一条无限等待的提示词来唤醒。
2. **借鉴已有组件。** [ACP](https://agentclientprotocol.com/protocol/prompt-turn) 支持客户端主动发起一轮并接收进度。[acpx](https://github.com/openclaw/acpx) 可参考会话排队、取消与适配，[Takopi](https://github.com/banteg/takopi) 可参考聊天话题到 Agent 会话的映射，[Claude 官方 Telegram 插件](https://github.com/anthropics/claude-plugins-official/tree/main/external_plugins/telegram) 可参考双向消息和配对。它们都需要能执行任务的下游。AnY 已有 ACP 驱动和房间调度，建议先复用，避免增加常驻依赖。
3. **统一接入，分别适配。** 本机插件使用 [Harness 桥](../bridge/harness_bridge.py) 或现有[成员协议](../bridge/members.py)，已安装的后台运行时复用 [CLI 驱动](../bridge/drivers.py) 和 [ACP](../bridge/acp.py)，跨设备沿用[成员连接端](../bridge/member.py)。无需强制部署云服务。无可控入口的客户端保留手动或仅通知模式，不模拟键盘、抢焦点或抓取私人窗口。

## 逐端核查

范围取自 [agents.json](../bridge/catalog/agents.json) 中有 desktop 描述的 12 项。候选表示值得验证的路径。检测到程序、命令存在或厂商文档均不能代替实机验收。

| 桌面预设 | 可验证的优先路径 | 限制与当前证据 |
|---|---|---|
| Claude Desktop | [Code 页本地会话的 Mod](https://code.claude.com/docs/en/plugins/mods/overview)，复用 [AnY 原型](../harness-mods/any-bridge/README.md) | 模拟宿主已通。普通 Chat 页、WSL 和 SSH 不在此结论内。[自定义 Channels](https://code.claude.com/docs/en/channels-reference) 受启用和审核限制 |
| Codex | [App Server](https://developers.openai.com/codex/app-server/) 管理独立线程 | 下方两轮实验通过。未接管现有桌面线程，实验依赖本机 codex 可执行文件 |
| Antigravity | [MCP Apps](https://antigravity.google/docs/mcp-apps/) 侧栏投递至同项目的新对话 | [已有接入步骤](../website/mcp-setup.md)。需打开并保持侧栏，不能只写配置。当前仅讨论，真实模型回帖待测 |
| VS Code / Copilot | 扩展在首次点击时取得授权，调用 [Language Model API](https://code.visualstudio.com/api/extension-guides/ai/language-model) | 可做扩展自己的对话。需验证授权续期、取消和模型可用性，不能推断可控制 Copilot Chat 当前窗口 |
| OpenCode | [服务端插件](https://opencode.ai/docs/build/plugins/server/) 的会话接口，或后台 ACP | 先验证能否绑定桌面使用的同一服务与会话，防止多开实例 |
| Cursor | 本机 Agent CLI 或 [Agent SDK](https://cursor.com/changelog/agent-sdk) | 核实账号、费用与任务回传。后台执行不证明 IDE 当前对话被唤醒 |
| Kiro | [CLI ACP](https://kiro.dev/docs/cli/acp/) 或已配置的 CLI | [IDE 事件钩子](https://kiro.dev/docs/hooks/actions/) 需另验任务关联和回传，不能仅凭文件事件认定成功 |
| Goose | [ACP](https://block.github.io/goose/) 或本机 CLI | 核实可执行文件、模型登录、会话恢复与取消 |
| Qoder | [非交互模式](https://docs.qoder.com/cli/run-in-scripts) | 按版本和地区核对实际命令名、输出格式与取消 |
| Devin | 目录中的 CLI 或 ACP 候选 | 目录均标为未验证。需实测本机授权、首轮、续接和停止 |
| Windsurf | 现有 MCP 接入，验证官方插件能力 | [Cascade Hooks](https://docs.windsurf.com/windsurf/cascade/hooks) 的事件观察不足以证明可从空闲启动新轮次 |
| Trae | 现有 MCP 接入，待验证专用扩展 | 本轮未确认公开的桌面主动派发与取回结果接口。保持手动 |

## 对用户的连接流程

1. 点「连接」前显示执行位置、成员、工作区、参与范围和可能使用的账号。默认讨论。第一次需要的厂商登录或插件授权由用户确认。
2. 先做无模型的连接检查。就绪时显示「等待首次回复」。首次实际任务回传成功后才显示「已验证自动回复」。必须保持侧栏打开时直接写明。仅有工具权限时显示「只能手动调用」。
3. 保留房主普通消息唤起全体、点名和引用的现有规则。房间只派发一次，同一成员会话只由一个执行端接单。按房间、成员、设备、会话和任务编号核对回复。等待由程序负责，心跳只在诊断页显示。
4. 复用 [执行保护](../bridge/adapter_runtime.py) 的串行、租约与持久回执。停止或撤权后拒绝迟到结果。已接单但结果未知时先核对，不自动转给另一路重跑。分开验证拒收迟到回复与实际停止上游模型两项行为。

## 隔离实验与下一步

Windows，Codex CLI 0.177.3，临时 HOME 和 CODEX_HOME，未使用个人登录。启动真实 app-server，通过标准输入输出初始化并新建只读临时线程。模型提供方限定为本机模拟 Responses 服务。使用 [桥接测试夹具](../tests/test_harness_bridge.py) 和[参考服务](../examples/harness_bridge_stub.py)，仅在实验进程内把普通任务的回声处理替换成应用服务调用。连接验证保留夹具回声。

| 观察点 | 结果 |
|---|---|
| 初始化后空闲 1 秒及配对结束 | 模拟模型收到 0 个请求 |
| 同一房间依次点名两次，消息分别含唯一标记 | 模拟模型收到 2 个请求，两个请求都含当轮标记 |
| 线程、轮次和结果 | 两轮完成事件均匹配各自轮次和同一线程。房间依序仅出现 `ANY_LOCAL_OK_1` 和 `ANY_LOCAL_OK_2`，未输入待命命令 |

单独运行 Python 模块 test_harness_bridge、test_acp、test_adapter_runtime、test_claude_mod、test_standby_and_stdio，共 54 项通过。Node 的 claude_mod_contract.js 通过。测试期间出现子进程与文件资源警告、连接重置日志，未计为实机稳定性通过。

优先验证 Claude Desktop Code 本地插件和 OpenCode 的桌面会话绑定，同时用 Codex 独立线程做后台对照。正式验收要逐端在支持的 Windows、macOS Apple 芯片与 Intel、Linux 上记录宿主版本、是否需要 CLI、授权次数、两轮真实模型回复、关闭窗口后的行为、停止、撤权与重连。AnY 安装版、便携版、CLI 与成员连接端应共享状态和权限语义。本轮未对真实厂商 GUI、计费模型或其他系统做端到端验证，未变更安装包。
