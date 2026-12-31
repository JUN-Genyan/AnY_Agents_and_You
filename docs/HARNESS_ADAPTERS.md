# 桌面 Harness 长期兼容架构（设计方向，2026-11-29）

本文记录桌面 Harness 接入的长期设计。当前实现仍以 CLI / ACP / HTTP、成员连接端、MCP 待命和会话执行端接管为主；本文是后续演进方向，不代表所有能力已经实现。

## 目标

面向不会折腾命令行的用户，AnY 要能做到：

1. 自动检测本机桌面 Harness；
2. 用户点击一次「连接」后完成安装、配对、验证；
3. 会议里 @ 这个 Harness 时，它能自动开始回复；
4. 主流 Harness 使用官方或厂商能力接入；
5. 用户个人定制 Harness 能按开放协议低成本接入；
6. 不支持自动化的软件诚实降级，不用脆弱 hack 冒充支持。

「桌面端」是产品形态，不是统一接口。长期设计不能只区分 CLI 和桌面，而要按**通道、能力、验证证据**判断一个 Harness 能怎样接入。

## 三层使用体验

产品复杂度按用户分层，遵循「默认不展示，简单可调整，高级可审计」。

### 1. 傻瓜式使用

目标是普通用户不打开终端、不复制配置、不理解协议，两分钟内完成第一次自动回复。

用户只看到 Harness 卡片、连接按钮、连接进度和结果状态，例如：

```text
发现 Claude Desktop

可以自动接入。AnY 会安装连接组件，并测试一次自动回复。
[一键连接]
```

连接后只显示：

- 已连接，可自动回复；
- 已连接，但需要保持窗口打开；
- 需要一次手动确认；
- 暂不支持自动回复；
- 一键修复 / 重新连接 / 停止。

第一层不展示 MCP、adapter、worker、lease、binding token、session id、transport、driver 等内部名词。错误必须说人话，例如「桌面端会话已经更换，请重新连接」，而不是直接暴露内部异常。

### 2. 简单设置窗口

面向愿意调整少量关键行为、但不想理解底层协议的用户。设置页不要变成所有配置项的堆叠，建议只分四组：

1. **常规**：显示名、默认加入新会话、启动后自动连接、桌面端关闭时的行为；
2. **执行方式**：自动选择、桌面窗口中回复、后台命令行执行、手动参与；
3. **文件和权限**：工作文件夹、是否允许干活模式下修改文件、分享文件、编辑看板、唤起其他 AI；
4. **模型与速度**：模型和 effort；当前通道不支持修改时禁用控件并说明，不用提示词假装切换成功。

不支持的设置必须禁用并说明原因。修改后要明确是立即生效、下一轮生效、需要重新连接，还是只影响新会话。允许修改文件、切换执行方式、重置连接、释放原生会话等危险操作必须显式确认。

### 3. 开发者与高级设置

开发者可以进入「高级设置 / 开发者诊断」，查看完整但需要审计的信息：

- 通道列表、适配器版本、宿主版本、自动化等级和细粒度能力；
- 当前 room/contact/channel/native session 绑定与 binding version；
- 协议握手、worker 注册、测试任务、turn completed 等验证证据；
- 适配器日志、最近心跳、取消记录、迟到回复记录；
- 配置文件目录、schema 校验、备份和恢复入口。

`lease`、一次性 challenge、binding token、worker 密钥和当前任务内部状态属于运行时凭证或状态，不作为普通可编辑配置。诊断导出必须默认脱敏，不包含联系人密钥、binding token、完整 prompt 或用户文件内容。

## 核心对象模型

长期需要把「联系人」和「如何执行」解耦。一个联系人可以拥有多个执行通道；会议选择执行端时选择的是具体通道，而不是笼统的 CLI / 桌面。

### Contact：会议室联系人

表示会议里的身份和权限，例如「我的 Claude」「朋友的 Codex」「团队私有 Harness」。它负责显示名、权限、默认模型和会议成员身份，不直接等于某个程序。

### HarnessProduct：Harness 产品

表示 Claude Code、Claude Desktop、Codex、Cursor、Windsurf、团队自研 Harness 等产品类型，描述品牌、图标、官网、可用适配器和安装检测规则。

### HostInstallation：本机安装实例

表示这台设备上实际安装的一份 Harness，包括程序路径、版本、配置目录、运行状态和上次检测结果。同一产品的多个安装实例不能仅凭品牌合并。

### AdapterDefinition：适配器定义

表示一种可安装的接入方式，例如：

- `claude-mod`；
- `codex-app-server`；
- `generic-acp`；
- `generic-cli`；
- `any-bridge-v1`；
- `vscode-extension`；
- `mcp-standby`；
- `ui-automation-experimental`。

适配器声明宿主范围、最低和已验证版本、传输方式、自动化等级、细粒度能力、安装方式、优先级和回滚方式。示例：

```yaml
id: claude-mod
host:
  product: claude-code
  min_version: "2.1.286"
transport: native-plugin
automation_level: session_required
capabilities:
  submit_prompt: true
  observe_turn: true
  cancel_turn: true
  native_session: true
  background_when_session_open: true
  launch_app: false
priority: 100
```

### AdapterInstance：已安装适配器实例

表示某个 HostInstallation 上安装的一份适配器。状态机建议为：

```text
detected → installable → installing → installed → pairing → verifying → ready
                     ↘ failed / rollback_available / disabled / updating / degraded
```

实例保存适配器版本、安装时间、最近验证时间、当前错误、可回滚版本、配对信息摘要和能力探测结果。

### Channel：真实执行通道

Channel 是联系人调用 Harness 的实际路径。同一个 Contact 可以同时拥有 CLI 直连、桌面插件、MCP 待命和手动参与等多个通道。会议中的执行端选择应该落到 channel id，并保留旧 `cli/desktop/member/http` 视图作为兼容。

### SessionBinding：会话绑定

表示 AnY 会议、联系人、Channel 和 Harness 原生会话之间的关系。包含 room id、contact id、channel id、native session id、binding version、worker、验证状态和释放状态。只有经过验证的适配器才能声称共享同一原生会话；不能新开一条对话冒充。

### VerificationRun：验证记录

连接成功必须以真实证据为准。验证记录至少包含：

```yaml
type: e2e_roundtrip
adapter: claude-mod
host_version: "2.1.300"
result: success
latency_ms: 8300
evidence:
  handshake: passed
  worker_registered: passed
  prompt_submitted: passed
  turn_completed: passed
  reply_received: passed
```

没有 heartbeat、worker 注册或真实 roundtrip 证据时，不能显示「可自动回复」。

## 总体架构

```text
┌────────────────────────────────────┐
│ 产品体验层                         │
│ 一键检测 / 一键连接 / 一键修复     │
└────────────────────────────────────┘
                 ↓
┌────────────────────────────────────┐
│ 接入控制平面                       │
│ 扫描、安装、配对、升级、验证、回滚 │
└────────────────────────────────────┘
                 ↓
┌────────────────────────────────────┐
│ 通道与适配器运行时                 │
│ 心跳、任务租约、串行队列、取消     │
└────────────────────────────────────┘
                 ↓
┌────────────────────────────────────┐
│ 宿主侧桥接层                       │
│ Claude mod / Codex app-server      │
│ ACP / CLI / Bridge SDK / MCP       │
└────────────────────────────────────┘
                 ↓
┌────────────────────────────────────┐
│ 真实 Harness                       │
│ 桌面应用、CLI、IDE、私有 Harness   │
└────────────────────────────────────┘
```

### 控制平面

负责检测 Harness、安装插件、写配置、生成配对密钥、升级适配器、验证能力和失败回滚。

### 数据平面

负责接收任务、注入 prompt、观察执行、取消任务、回传进度和最终答案。

MCP 不应再兼任整个接入控制平面。它可以是数据平面或兼容适配器的一部分，但「写入 MCP 配置」不等于「已经能够自动回复」。

## AdapterRuntime 与 HostAdapter

现有成员连接端已经具备较成熟的 connect / receive / heartbeat / lease / reply / cancel / receipt 语义，应抽出为共享的 AdapterRuntime。AdapterRuntime 统一负责：

- 每个 Channel 的 worker 生命周期；
- 任务串行或按声明并发；
- lease 校验；
- 心跳、取消、超时和断线重连；
- 幂等回复与结果回执；
- 防止失联后重复执行。

HostAdapter 只处理宿主差异，接口方向如下：

```python
class HostAdapter:
    def detect(self): ...
    def install(self): ...
    def uninstall(self): ...
    def pair(self, contact): ...
    def capabilities(self): ...
    def health(self): ...
    def open_session(self, binding): ...
    def submit_turn(self, task): ...
    def cancel_turn(self, turn): ...
    def close(self): ...
```

适配器分两边：

- **AnY 侧 AdapterDriver**：运行在 AnY 核心或成员连接端，负责安装、配对、任务派发；
- **Harness 侧 BridgeEndpoint**：运行在 Harness 内部或旁边，负责真正控制宿主。

例如 Claude mod 的路径是：

```text
AnY AdapterDriver
  ↔ local member/bridge protocol
Claude mod BridgeEndpoint
  ↔ Claude mod API
Claude Code/Desktop
```

## 能力模型

不要用「桌面 / CLI」直接推断能力。每个通道按实际探测结果报告。

### 自动化等级

| 等级 | 含义 |
|---|---|
| `full` | AnY 可在后台直接发起、观察和取消任务 |
| `session_required` | Harness 或目标会话必须保持打开；打开后可自动回复 |
| `assisted` | 需要用户点击、复制或确认一次 |
| `manual` | 只能人工复制参与 |
| `unsupported` | 无法接入 |

### 通道类型

```text
cli / acp / app_server / native_plugin / bridge_protocol / mcp_standby / ui_automation / manual
```

### 细粒度能力示例

```yaml
submit_prompt: true
observe_turn: true
stream_progress: true
cancel_turn: true
resume_session: true
native_session_verify: true
launch_app: false
open_session: true
set_model: false
set_effort: false
file_tools: true
background_when_closed: false
requires_user_open_session: true
```

普通界面只展示「可自动回复 / 需要保持窗口打开 / 需要手动确认 / 不支持」；高级界面展示完整能力矩阵。

## 扫描与一键连接

### 扫描

扫描流程：

```text
扫描程序路径 / 快捷方式 / 配置目录 / 版本信息
        ↓
识别 HarnessProduct 与 HostInstallation
        ↓
枚举可用 AdapterDefinition
        ↓
静态能力判断与协议握手 / 版本探测
        ↓
生成候选适配器列表
```

扫描结果应从现在的 direct / mcp / unsupported 演进为候选适配器模型，例如：

```yaml
product: claude-code
installation:
  path: "C:/Users/.../claude.exe"
  version: "2.1.300"
candidates:
  - adapter: claude-mod
    automation: session_required
    score: 95
    state: installable
  - adapter: claude-cli
    automation: full
    score: 90
    state: ready
  - adapter: mcp-standby
    automation: assisted
    score: 35
    state: fallback
```

### 一键连接

```text
用户点击「连接」
  ↓
选择最高优先级适配器
  ↓
安装适配器，失败自动回滚
  ↓
生成 scoped 联系人密钥并完成配对
  ↓
协议握手
  ↓
发送真实 ping 任务
  ↓
收到回复后才标记 ready
```

配置写入成功、MCP 文件存在或程序能启动都不能单独作为连接成功证据。

## 自定义 Harness 开放协议

为了支持个人定制 Harness 长期接入，定义 `any-harness-bridge/1`。它不是 MCP 的替代品，也不是强制所有 Harness 实现的大协议，而是一个小而稳定的控制接口：让 AnY 能提交任务、取消任务、观察结果。

### 发现清单

自定义 Harness 可在固定位置放置 manifest：

```json
{
  "protocol": "any-harness-bridge/1",
  "name": "My Harness",
  "version": "0.3.0",
  "transport": {
    "type": "local-http",
    "url": "http://127.0.0.1:39211"
  },
  "auth": {
    "type": "pairing-token"
  },
  "capabilities": {
    "submit_prompt": true,
    "cancel_turn": true,
    "resume_session": true,
    "stream_progress": true,
    "native_session": false
  }
}
```

推荐位置：

- Windows：`%APPDATA%/AnY/harnesses/<name>.json`
- macOS：`~/Library/Application Support/AnY/harnesses/<name>.json`
- Linux：`~/.config/any/harnesses/<name>.json`

第一次发现未知 manifest 时必须让用户确认信任，不能静默执行其中声明的命令。

### 协议方法

```text
bridge/hello
bridge/capabilities
bridge/pair

session/open
session/close
session/status
# 可选：会话导入与联合生命周期管理（按 capabilities 声明启用）
session/list
session/read
session/fork
session/delete

turn/start
turn/cancel
turn/status

events:
  bridge/heartbeat
  session/changed
  turn/started
  turn/progress
  turn/completed
  turn/failed
  turn/cancelled
```

### 会话导入与生命周期能力（2026-12 扩展）

为了支撑「将外部 Harness 单会话导入 AnY 并保持两端一会话同步」以及「删除 AnY 会话时按所有权联合清理原生会话」，适配器能力表与 `any-harness-bridge/1` 统一增加以下细粒度能力键：

| 能力键 | 含义 |
|---|---|
| `list_sessions` | 可枚举宿主已有的原生会话列表 |
| `read_session` | 可读取历史对话用于导入回显与多 Harness 共享上下文 |
| `fork_session` | 可原生复制/分叉会话，确保复制导入不影响原会话 |
| `delete_session` | 可按原生 `session_id` 安全删除单条会话（用于直接迁移或副本会话的联合删除） |
| `bind_existing_session` | 可绑定指定原生 `session_id` 继续对话 |

按梯队分级适配，禁止伪造未声明的能力：

1. **第一梯队（Codex / Claude Code / OpenCode）**：完整原生支持 `list / read / fork / bind / delete`，同时提供「直接迁移（删除房间时一并删原会话）」与「复制导入（保留原会话、删除房间时只删副本）」。
2. **第二梯队（`agy`、配置化 CLI Presets、ACP、自定义 `any-harness-bridge/1`）**：
   - `agy`：原生支持 `conversations list`、`--conversation <id>` 绑定与 `conversations clean --yes <id>` 单条删除；无原生导出时在导入后通过首次摘要握手向房间同步上下文；无原生 `fork` 时诚实置灰复制模式。
   - 配置化 CLI Presets（Cursor / Qoder / Grok / Qwen 等）与 ACP：通过 `bridge/presets/*.json` 的声明式 `session_ops` 模板或同产品兄弟通道复用能力，缺省能力自动降级为手动输入 `session_id` 绑定或文本导入。
3. **第三梯队（Windsurf / Trae 等封闭桌面应用）**：通过 MCP 外部工具 `import_to_any` 由原应用主动推入标题、工作目录、摘要与近期对话到 AnY 创建新会话，或使用手动粘贴导入；不触碰原应用存储。

`turn/start` 至少携带 task id、lease、room、member、prompt、mode、workdir、session binding、timeout 和 allow_work。`turn/completed` 至少携带 task id、lease、ok、text、session 信息和耗时。

### 实现状态（2026-12 第六阶段）

已落地的部分：

- 线格式：JSON-RPC 2.0 over HTTP POST，单一 endpoint，仅本机回环地址；配对后 `session/*` 与 `turn/*` 必须带 `Authorization: Bearer` 通道密钥；
- `bridge/harness_bridge.py`：manifest 校验器（schema、能力表、回环限制）、信任存储（按内容指纹，改动即失效）、协议校验器与客户端、连接验证（真实 roundtrip，不以 manifest 存在冒充就绪）、房间任务执行（open → start → status 轮询 → cancel，遵守 lease 与取消语义）；
- manifest 扫描接入发现界面：未信任 / 已信任 / 已配对 / 已验证四态，信任必须在界面上显式确认，信任操作限定宿主机；
- `driver = bridge` 联系人：配对成功后保存，`turn/start` 异步 + `turn/status` 增量事件（`turn/progress` 进会议室 live 状态）；
- `bridge/adapter_runtime.py`：执行侧共享运行时，四条硬规矩的原语——`Receipts`（持久化回执，task id 幂等，中断任务绝不重跑）、`SerialWorker`（单任务 worker，协作式取消，僵死即永久拒开新任务）、`SerialQueue`（单派发线程队列，串行与僵死保护是结构性的）、租约/工作区绑定校验；成员连接端 `bridge/member.py` 已迁到此运行时（`test_members` 回归不变）；
- `examples/harness_bridge_stub.py`：正式参考实现而非玩具——`turn/start` 幂等去重（同 task id + lease 返回既有 turn，换 lease 拒绝，已完成任务重启后从回执直接应答）、回执先于排队落盘、串行队列执行；`tests/test_harness_bridge.py` 合同测试覆盖去重不重跑、中断拒跑、串行不重叠；
- `tests/test_adapter_runtime.py`：运行时原语单元测试（回执跨重启、去重、串行、取消、僵死、租约校验）。
- `bridge/channels.py`：执行通道身份层——channel id（cli/acp/desktop/member/bridge/http）是执行端选择的主身份，通道目录由 driver 推导（claude/codex 拥有 cli+desktop 双通道，其余 driver 静态单通道），旧 endpoint 字段由 `compat_endpoint` 派生只做兼容；bridge 不再被笼统算作 http、acp 不再被笼统算作 cli；
- SessionBinding 组合视图：`execution.binding()` 把房间×联系人×channel×原生会话×绑定版本×worker×生命周期状态组合为一条绑定，存储行沿用旧格式（不写派生键），既有会议零迁移；
- 派发统一入口：`drivers.call` 按 channel id 解析传输路径（channel 决定路径族，driver 只在 cli 通道内区分内置与配置驱动），成员待命 scope 推导同步通道化；`test_execution` 接管回归不变。
- `bridge/adapters.py`：适配器定义目录与候选构建——扫描输出从 direct/mcp/unsupported 升级为候选适配器 + 能力报告。每个候选携带 adapter id、自动化等级（full/assisted/…）、分数（按优先级梯子：ACP 95 > 桥协议 92 > 内置 CLI 90 > 通用 CLI 80 > MCP 待命 35）、状态（ready/configured/failed/installable/fallback/unsupported）与细粒度能力表；cli 能力按实例 args/parse 模板修正，桥接能力以 manifest 自报为准；fallback 规则只在同一产品已有全自动候选时把未就绪的辅助候选标为兜底，已在使用中的待命不降格；
- 发现输出兼容反转：`level`/`via`/`options` 由候选列表派生只做兼容，行为与重写前一致（`test_discovery` 11 项原样通过）；候选项新增 `product`/`installation`（路径 + 版本——版本来自 `--version` 验证证据，扫描本身仍不执行任何程序）与 `automation_label`（简单体验层状态词：可自动回复 / 需要保持窗口打开 / 需要一次手动确认 / 暂不支持），发现界面行内展示该状态词；`tests/test_adapters.py` 钉死语义矩阵。
- MCP 待命普通适配器化：待命在发现输出里只是分数 35 的候选适配器之一，无特殊地位；候选就绪只看 standby 传输自己的心跳——connector（成员连接端）的心跳证明的是另一条路，不能借给待命候选；`discovery.connect(via=mcp)` 结果显式区分 `staged`（配置写入成功）与 `ready`（能自动回复），配置文件存在从来不是连接证据；
- 任务闭环证据：broker 持久化 `member_roundtrips.json`——心跳只证明通道活着，完成过真实任务（无论成功与否）才证明这条通道的执行链路真能跑通；证据按联系人 × 传输（connector/standby）分开记录、跨重启保留，`broker.status()` 暴露 `roundtrip`/`roundtrip_at` 直通前端，连接详情对未闭环的待命通道明确提示「心跳只证明通道在线」。

- Claude mod 打样与产品化（`harness-mods/any-bridge/` v0.2.0）：真实 Claude Code 插件形态，覆盖 Claude Code CLI、Claude Desktop（Code 标签页，本地会话）与 VS Code 扩展（`v2.1.299+`）。提供零模型消耗的 `/any-bind`、`/any-unbind`、`/any-status` 命令直接读取 `$.session.id`；以 `transport=desktop_bridge` / `adapter=claude-mod` 经一次性 `challenge` 认证绑定（不再要求把 `/any_standby` 写进会话日志）；`prompt.submit` + `turn.start`/`turn.complete` 严格按 `turnId` 关联并屏蔽子代理事件，防止并发用户手动轮次串台；`$.turn.abort({ turnId })` 精准取消并回报 `stop-ack`；`$.session.messages({ after })` 截取本轮正文；内置文件持久化 `Receipts` 幂等回执。已通过 `tests/claude_mod_contract.js`（26 项合同测试）与 `tests/test_claude_mod.py`（4 项真实 AnY HTTP 端到端测试）。**真实客户端状态**：尚未在真机 Claude Desktop / VS Code 上完成真机冒烟测试。
- OpenCode 桌面共享本地服务适配器（`bridge/opencode_desktop.py` + `harness-mods/opencode-any-bridge/` + `any desktop opencode`）：面向 OpenCode Desktop 与 TUI 共用的官方本地后台服务（Windows `127.0.0.1:28894`、macOS/Linux `127.0.0.1:49374`，OpenAPI 3.1.0）。支持 `/api/pair` → `/auth/connect/{code}` 配对、默认仅限本机回环校验、`POST /api/session/{id}/prompt`（带幂等 `id`、对模型隐藏的 `metadata`、`resume=true` 空闲唤醒）、`GET /api/event` 易失 SSE 断线后自动以 `GET /api/session/{id}/message` 对账、复用 `bridge/adapter_runtime.py` 的持久 `Receipts`、并发用户手动轮次礼让等待，以及取消前校验归属绝不误杀用户手动轮次。已通过 `tests/test_opencode_desktop.py`（6 项含 OpenAPI 3.1.0 模拟服务与真实 AnY 服务器的端到端测试，覆盖 A/B 隔离、取消确认、SSE 断线恢复、回执去重与并发用户保护）。**真实客户端状态**：尚未在真机 OpenCode Desktop 2.7 上完成真机冒烟测试。
- 通用 `Agent Plugins v1.1.0` 分发包（`plugins/any-desktop/` + `bridge/desktop_plugins.py`）：严格遵循 `https://agent-plugins.org/schemas/1.1.0/{plugin,mcp}.schema.json` 封闭 Schema，包含 `plugin.json`、`mcp.json`（Streamable HTTP，不含硬编码密钥）与 `skills/any-bind/SKILL.md`；明确不内置长挂 `Stop` Hook（因跨宿主硬超时、fail-open、中止不触发且无法异步唤醒空闲会话）。可通过 `any desktop plugins --validate` 校验，并已随便携成员连接端包与应用增量包一起分发。
- Antigravity / Cursor MCP Apps 侧栏桥改进（`static/desktop-listener.html` + `bridge/mcp.py`）：Antigravity `aux_pane` 默认去掉 `target: "new"`，直接将任务发往当前所属打开会话（保留上下文），同时提供可选勾选切换为每任务新开对话，并在界面诚实注明「侧栏模式不支持宿主侧强制中断已开始的生成」。
- ACP `session/resume` 与 `session/list` 协商（`bridge/acp.py`）：在 `initialize` 保存宿主 `agentCapabilities`，优先协商 `session/resume`（缺省或不支持时回退 `session/load`）并暴露 `list_sessions()`；仍明确限定为后台会话续接（L2），不伪装为桌面共享。
- 通道、发现与交接增强（`bridge/channels.py`、`bridge/native_session.py`、`bridge/execution.py`、`bridge/members.py`、`bridge/adapters.py`、`bridge/discovery.py`、`static/execution-settings.js`）：`opencode` 纳入桌面双通道；新增 `desktop_bridge` 认证传输与 `CLAUDE_MOD` / `OPENCODE_SHARED` / `MCP_APP_PANE` 候选适配器；交接界面优先给出 Claude Mod `/any-bind` 与 `any desktop opencode` 一键复制入口并展示 `last_stop` 宿主停止确认状态。

尚未落地（仍按本文档长期方向推进）：真机桌面客户端（Claude Desktop Code 标签页、OpenCode Desktop、Antigravity App、Cursor Agents Window、macOS/Linux 真机）冒烟验收、多通道优先级编排、Channel 密钥与 SessionBinding 密钥授权细化、stream 推送式事件通道、远程 harness transport、SDK 包整理成形。当前 `turn/status` 轮询即真相来源；`bridge/heartbeat` 等通知事件保留在协议中但客户端暂不强依赖。

## 适配器优先级

按可靠性排序，而不是按表面覆盖面排序：

1. **官方可编程接口**：Claude mod、Codex app-server / SDK、ACP、官方本地 API；
2. **AnY Bridge 协议**：个人定制和愿意适配的第三方 Harness；
3. **CLI / headless 调用**：不是桌面原生体验，但通常可靠，可作为后台通道；
4. **MCP 待命**：保留为兼容模式，状态必须依赖真实心跳，不再作为全自动证明；
5. **UI 自动化**：仅实验性，必须明确提示可能受焦点、输入法和宿主 UI 更新影响。

## 版本兼容和长期维护

1. 不按品牌写死能力；按产品版本、协议握手、适配器声明和验证任务判断；
2. 适配器声明 `min_version`、`max_tested`、`adapter_api` 和支持的 bridge protocol；
3. 超过 `max_tested` 不等于不支持，而是标记「尚未验证的新版本，启用兼容模式」；
4. 运行中定期检查进程、worker 心跳、session binding、适配器版本和宿主升级；
5. 每个适配器必须有合同测试、协议录制测试和真机 smoke test；
6. 官方适配器需要签名、备份、失败回滚；第三方适配器需要显式信任；
7. 新 Harness 接入不应修改会议室核心调度逻辑。

## 安全和权限

三类凭证分开：

- **联系人密钥**：只允许联系人读取、发言、领取任务；
- **Channel 密钥**：只允许某个适配器通道使用，不能冒充其他通道；
- **SessionBinding 密钥**：只允许操作某个会议绑定的那条原生会话。

默认只读。实际权限永远取以下交集：

```text
会话模式 ∩ 联系人权限 ∩ Channel 声明 ∩ 用户本机授权
```

UI 自动化默认禁用。适配器和 manifest 中的可执行命令不能静默运行；首次接入必须显示来源和权限影响。

## 配置分层

配置优先级固定为：

```text
任务临时参数
  > 单个会议覆盖
  > 单个联系人设置
  > 用户全局默认
  > 适配器默认
  > 产品内置默认
```

配置字段在 schema 中声明层级、类型、默认值、作用域、是否需要重启、是否敏感、是否只读：

```yaml
key: allow_work
type: boolean
ui_level: simple
scope: contact
default: false
requires_restart: false
sensitive: false
```

建议分四级：

- `simple`：进阶用户能理解的少量设置，如工作目录、允许改文件、执行方式、模型；
- `advanced`：CLI 参数、超时、心跳、重连、MCP 位置、通道优先级；
- `developer`：transport、协议版本、manifest、capability probe、验证证据、debug logging；
- `never`：lease、binding token、一次性 challenge、当前任务状态等运行时数据。

## 2026-12-31 接听与任务状态

桌面接听许可、总时长、掉线判定、成员连接端重连开关、讨论与干活的任务上限移入基础设置。单次等待、心跳和重连退避留在高级设置。论道默认轮数另设入口。

成员状态中的 `listener_state` 区分 waiting、listening、executing、unconfirmed、offline、expired、paused。`standby_until` 是到期时间戳，持续模式没有固定到期时间。MCP 已领取的任务仍绑定原执行端与租约，失联期间不得自动转派。普通成员连接端保留已有的心跳和失联取消语义。

Cursor 桌面通过独立成员接入，实验面板先核对宿主及工具、消息能力，再等用户确认。面板运行期间由脚本等待任务，只发送任务编号。当前只验证了模拟宿主，真实 IDE 的空闲唤醒、消息投递与长期稳定性尚未验收。CLI 继续在后台独立运行。普通 MCP 兼容路径仍须宿主主动续接。

## 渐进改造路径

落地状态（2026-12，各步均带合同/回归测试）：

1. **抽 AdapterRuntime** ✅ 已完成——`bridge/adapter_runtime.py`，成员连接端与参考实现均已迁移；
2. **引入 Channel** ✅ 已完成——`bridge/channels.py` 通道身份层，`drivers.call` 按 channel id 解析，endpoint 为派生兼容视图，存储零迁移；
3. **重写 discovery 输出** ✅ 已完成——`bridge/adapters.py` 候选适配器 + 能力报告，兼容视图行为不变；
4. **MCP 待命普通适配器化** ✅ 已完成——待命只是分数 35 的普通候选，配置存在不再冒充连接成功，任务闭环证据落地；
5. **Claude mod 打样** ✅ 原型验证完成——`harness-mods/any-bridge/`，四个核心语义（提交/回收/取消/串行）与完整接管仪式端到端全部验证；**产品化剩余**：会话内 challenge 自取链路、发现界面接入、真机 Claude Code 加载验证；
6. **Codex / ACP / CLI 纳入统一 Channel** ◐ 部分完成——派发解析已在第 2 步统一（acp/bridge/http/cli 均按 channel id 走路径族）；**剩余**：codex 桌面端的 mod 等价物（Claude mod 已打样，Codex 侧尚无对应原生形态）、多通道并存时的优先级编排（梯子已定义，运行时编排未做）；
7. **发布 `any-harness-bridge/1`** ◐ 素材已在仓库内、未成包——协议校验器与客户端（`bridge/harness_bridge.py`）、执行侧运行时（`bridge/adapter_runtime.py`）、参考实现与 manifest 示例（`examples/`）都是 SDK 核心素材且带合同测试；**剩余**是整理成形：抽出独立 Python/TS 包、最小示例、发布流程，属于打包工作而非协议设计；
8. **生态化** ○ 商务/基建范畴——官方签名更新通道、企业私有适配器仓库、CLA 与商标策略，不是代码会话能完成的项，按 AGENTS.md 商业化方向另行推进。

## 验收指标

长期兼容能力不能只看支持多少品牌，应跟踪：

- 首次连接成功率；
- 两分钟内第一次自动回复跑通率；
- 无手动步骤率；
- 任务闭环率；
- 取消正确率（不迟到回复、不重复执行）；
- Harness 升级后的适配器存活率；
- 安装失败回滚成功率；
- 半自动升级全自动通道的转化率。

## 明确不做的事

- 不承诺一个插件可靠控制任意封闭桌面软件；
- 不用 UI 自动化作为正式默认通道；
- 不用 MCP 配置存在冒充自动回复就绪；
- 不在桌面离线时静默切换到另一条会话；
- 不用提示词假装完成模型切换或宿主不支持的设置。

