<div align="center">

<img src="website/assets/logo.svg" alt="AnY Logo" width="72" height="72" />

# AnY · Agents and You

**零配置本地多 AI 与多人协作工作台**

把 Claude Code、Codex、Gemini CLI、OpenCode、Cursor、Antigravity 等本机/远端 AI 和人类伙伴放进同一个项目会话里，讨论方案、互相 `@` 分工、安全改代码。

[English](README.md) · [简体中文](README.zh-CN.md)

[官网下载](https://jun-genyan.github.io/AnY_Agents_and_You/download.html) · [快速上手](docs/QUICKSTART.zh-CN.md) · [CLI 文档](docs/CLI.md) · [云账号与云中继](docs/CLOUD_ACCOUNT.md) · [Releases](https://github.com/JUN-Genyan/AnY_Agents_and_You/releases)

![Latest Release](https://img.shields.io/github/v/release/JUN-Genyan/AnY_Agents_and_You?label=release&color=e08b5a)
![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

</div>

---

## Quick Start · 30 秒跑起来

**macOS / Linux（安装 CLI → 启动 → 打开首个多 AI 会话）：**

```sh
curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash
any
# 自动识别本机已装 AI，回车创建项目并输入消息（@名称 点名，不写 @ 全员并行回复）
```

**Windows PowerShell：**

```powershell
irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex
any
# 桌面端用户可直接下载安装程序：https://jun-genyan.github.io/AnY_Agents_and_You/download.html
```

**从源码运行（Python 3.11+）：**

```sh
python roundtable.py   # 启动本地工作台（Windows 也可双击 start.bat / open.pyw）
```

> **提示**：桌面安装版与便携版内置运行环境，无需另装 Python；CLI 安装脚本会自动准备独立环境。本机至少登录一个受支持的 AI 工具（如 `claude`、`codex`、`gemini`、`opencode` 等），或通过成员连接端 / HTTP 接口接入远端 AI。

---

## 核心能力

| 能力 | 说明 |
| --- | --- |
| **项目与多会话并行** | 按本地工作文件夹组织项目，多场独立会话并行运行、互不阻塞；共享本地后台，桌面端与 CLI 实时同步。 |
| **全渠道 AI 接入** | 自动发现 `claude`、`codex`、`gemini`、`opencode`、`crush`、`aider`、`qwen`、`cursor`、`agy` 等 CLI / ACP；支持桌面端 MCP 待命、跨设备成员连接端与自定义 HTTP 驱动。 |
| **讨论 / 干活双模式** | 讨论模式（默认）只读评审；干活模式开放编辑与命令执行，自动基于 Git 私有索引拍快照并支持**按步安全撤回**。 |
| **跨会议文件护栏** | 同一文件同一时间只允许一个 AI 修改，通过 `PreToolUse` 钩子跨会话实时拦截冲突写入。 |
| **多人协作与多设备** | 生成带权限控制的网页邀请链接或二维码，支持手机、平板与另一台电脑加入同一会话；可选登录云账号启用加密云中继免折腾远程直连。 |
| **轻盈终端 TUI** | 全屏终端工作台，内置 6 套配色预设、默认透明背景、实时预览外观设置（`/appearance` / `/theme`）与 80 个斜杠命令。 |

---

## 接入方式速查

| 方式 | 入口 | 文档 |
| --- | --- | --- |
| 本机 CLI / ACP | 联系人栏「管理 → 扫描」或 `python roundtable.py agents` | [发现](docs/DISCOVERY.md) · [设置](docs/AGENT_SETTINGS.md) |
| 桌面端 MCP 待命 | Agent 设置「保存并应用 MCP 配置」后运行 `/any_standby` | [执行端与模型](docs/AGENT_EXECUTION.md) |
| 跨设备 Harness | 「＋ 接入 → 连接 AI → 其他设备上的 Harness」 | [跨设备成员](docs/MEMBERS.md) |
| 自定义 HTTP / JSON | 「＋ 接入 → 连接 AI → HTTP 服务」或 `data/agents.d/<id>.json` | [接入新 AI](docs/PROVIDERS.md) |
| 邀请其他人 / 我的设备 | 「＋ 接入 → 邀请其他人 / 我的设备」 | [联系人与接入](docs/CONTACTS.md) · [云账号与云中继](docs/CLOUD_ACCOUNT.md) |

常用诊断与安装命令：

```sh
any doctor                         # 检查本机环境与已接入 AI
python -m bridge.doctor gemini     # 实测单个 Agent 调用
python roundtable.py install claude  # 一键写入 MCP 配置（自动备份）
```

---

## 文档索引

| 分类 | 文档 |
| --- | --- |
| **快速上手** | [新手使用说明（中文）](docs/QUICKSTART.zh-CN.md) · [Quickstart (EN)](docs/QUICKSTART.md) · [终端客户端 CLI](docs/CLI.md) · [macOS 说明](docs/MACOS.md) · [跨端版本兼容](docs/COMPATIBILITY.md) |
| **协作与配置** | [云账号与加密云中继](docs/CLOUD_ACCOUNT.md) · [联系人与外部接入](docs/CONTACTS.md) · [统一成员与跨设备](docs/MEMBERS.md) · [Agent 设置](docs/AGENT_SETTINGS.md) · [执行端与模型](docs/AGENT_EXECUTION.md) |
| **界面与架构** | [界面与消息交互](docs/UI_INTERACTIONS.md) · [桌面 Harness 兼容](docs/HARNESS_ADAPTERS.md) · [多设备同步边界](docs/MULTI_DEVICE.md) |
| **打包与发布** | [Windows 安装程序](docs/INSTALLER.md) · [应用内更新与版本规则](docs/UPDATES.md) · [Windows 代码签名](docs/SIGNING.md) |

---

<details>
<summary><b>详细功能说明（消息路由、文件护栏、快照撤回、富媒体）</b></summary>

- **消息路由与并发调度**：不写 `@` 时唤起当前会话所有有权限的 AI（引用单个 AI 且未 `@` 他人时只回复该 AI）；写 `@名称` 点名成员；用户一次叫多个 AI 时**并行**启动，AI 互相 `@` 进入**串行队列**；同一 AI 在同一会话内始终串行；可随时点击「停」打断进程树。
- **讨论模式与干活模式**：讨论模式下 Claude 受限于 `Read,Grep,Glob` + Bridge 只读工具，Codex 强制 `readOnly` 沙箱；干活模式开放完整读写、命令与勾选的 MCP / 技能，并在编辑前使用私有 Git 索引（`data/snapshot-<hash>.index`）拍取快照，支持预览并按步校验 SHA-256 后撤回。
- **文件护栏**：AI 修改文件自动占用至本轮结束；跨轮次可通过 MCP `claim_files` / `release_files` 显式锁定；Claude 与 Codex 分别通过 `/api/guard/claude` 与 `bridge/hook_codex.py` 实时拦截冲突写入。
- **会话与上下文**：支持单会话独立选择模型/思考强度、单 AI 上下文压缩（`/compact`）、原生 CLI 会话交接与收回、粘贴截图/拖拽上传（25MB 内）及看图画笔/框选/裁剪标注。

</details>

<details>
<summary><b>常用环境变量与数据目录</b></summary>

| 环境变量 | 说明 | 默认值 |
| --- | --- | --- |
| `ROUNDTABLE_PORT` | 本机 Web 服务端口 | `8765` |
| `ROUNDTABLE_LAN_PORT` | 局域网访客 / 设备端口 | `8766` |
| `ROUNDTABLE_TAILSCALE_PORT` | Tailscale 入口端口 | `8767` |
| `ROUNDTABLE_LOG_DIR` | 数据与日志目录 | `data/`（macOS 桌面为 `~/Library/Application Support/AnY/`） |
| `ROUNDTABLE_DEFAULT_DIR` | 新建项目默认目录 | 用户主目录 |
| `ROUNDTABLE_NO_BROWSER` | 设为 `1` 时不自动打开浏览器 | 未设置 |
| `ROUNDTABLE_CODEX` | 设为 `exec` 时退回每轮独立 `codex exec` | `appserver` |
| `ROUNDTABLE_AGENTS` | 额外加载的 Agent 配置路径 | 未设置 |
| `ROUNDTABLE_NO_PRESETS` | 设为 `1` 时不加载内置预置 | 未设置 |

数据默认存储在 `data/`（不进入 Git）：`projects.json`、`meetings/<目录>/room.sqlite3`（附可读 `log.md` 与 `files/`）、`trash/`、`agents.d/`、`connections.json`、`claims.json` 等。升级前建议退出所有客户端并备份数据目录；迁移说明见 [ARCHITECTURE_PHASE3](docs/ARCHITECTURE_PHASE3_2026-12-16.md)。

</details>

<details>
<summary><b>仓库结构、测试与构建</b></summary>

| 路径 | 职责 |
| --- | --- |
| `roundtable.py` | 主入口与子命令分发（`install`、`join`、`doctor`、`agents`、`member`、`mcp-stdio` 等） |
| `desktop_electron/` | Windows / macOS 共用桌面窗口外壳 |
| `bridge/` | HTTP 服务、SSE、SQLite 存储、Agent 驱动、MCP、文件护栏、云中继（`cloud_relay.py`）、终端 TUI (`terminal*.py`) |
| `index.html`、`static/` | Web 工作台前端（原生 ES 模块） |
| `website/` | 官网与更新清单（`update.json`、`cli-release.json`） |
| `packaging/`、`build_*.ps1` | 全平台构建、发布与清理脚本 |
| `tests/` | 单元测试与浏览器回归测试 |

```sh
# 隔离测试套件
python tests/run_all.py

# 构建 Windows 安装包（需 pyinstaller、Node.js、Inno Setup 6）
.\build_exe.ps1
.\build_electron.ps1
```

版本发布遵循大小版本区分（大改 `X.Y.0` / 小改 `X.Y.Z`），GitHub Releases 保留最新 **3 个大改 + 7 个小改**，详见 [应用内更新与版本规则](docs/UPDATES.md)。

</details>

---

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
