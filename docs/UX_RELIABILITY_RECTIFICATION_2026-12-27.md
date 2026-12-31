# AnY 全端交互、工作台布局、新手体验与运行可靠性专项整改任务清单

## 基线与交付信息

- **开始时间**：2026-12-27（验收完成：2026-12-31）
- **远端基线**：`origin/main` = `d8d375ebc8bdb45ff53a938a0857a10a21c65a55`
- **工作分支**：`fix/full-stack-ux-reliability`（按用户要求独立工作分支，未合并 `main`、未触发正式发版）
- **当前版本**：AnY `2.10.4` / CLI `2.10.4` / `API_REVISION = 3` / `RUNTIME_ABI = 10`（因新增 `bridge/sanitize.py` 从 `9` 升级至 `10`，已同步更新 `packaging/runtime_abi_lock.json`）

---

## 全量现状核查与整改完成总表

核查分类：`已完整解决` / `已部分解决` / `尚未解决` / `已由其他更合理方案解决` / `无法复现`

| 编号 | 任务项 | 基线核查分类 | 整改结果 | 关键修改与验收证据 |
| --- | --- | --- | --- | --- |
| **2.1** | 清理用户界面与 CLI/TUI 中的官方中继基础设施信息 | `尚未解决` | `已完成（源码+真实验证）` | 移除 `static/app/settings-center.js`、`static/connections.js`、`static/enroll.html`、`website/pair-device.js`、`bridge/cli.py`、`bridge/terminal_settings.py`、`bridge/terminal_commands.py`、`bridge/terminal_modals.py`、`bridge/terminal_device_center.py` 中对 `public_url`、`region`、`slug`、`last_error` 及复制中继地址按钮的渲染；真实验证 UI DOM/HTML 与 CLI 输出均无 `sslip.io`/IP/区域/原始错误泄露。 |
| **2.2** | 重构官方云中继设置卡片与产品级状态/错误编号 | `尚未解决` | `已完成（源码+真实验证）` | `bridge/cloud_relay.py` `sanitize_public_status()` 与 `bridge/sanitize.py` `classify_relay_error()` 统一输出 7 态（`disabled`/`connecting`/`connected`/`reconnecting`/`login_required`/`unreachable`/`unavailable`）、通俗中文/英文说明与可查询错误编号（如 `RELAY_CONNECT_TIMEOUT`）；`settings-center.js` 重构卡片含「管理访问设备」「重新连接」按钮。 |
| **2.3** | 明确区分官方托管中继与用户自建服务 | `已部分解决` | `已完成（源码+自动化+真实验证）` | 在 `bridge/network_settings.py`、`bridge/workspace_directory.py`、`bridge/web_auth.py`、`bridge/routes/devices.py` 与前端引入显式 `entry_source`（`official_relay` / `custom_domain` / `lan` / `local`）和 `is_official_relay` 布尔字段，保留自建地址、局域网与连接测试能力。 |
| **2.4** | 数据接口最小化（拆分内部连接信息与公开状态） | `尚未解决` | `已完成（源码+自动化）` | `/api/settings/network`、`/api/server/info`、`/api/devices`、`/api/workspace/directory` 剥离展示层不需要的 `public_url`/`region`/`slug`/`last_error`/`route_url`；内部连接组件通过独立内部接口获取真实隧道目标，既有连接链路不中断。 |
| **2.5** | 邀请链接与二维码路径审计与源码侧整改 | `已部分解决` | `源码侧已完成（外部域名网关待部署）` | 审计手机直连二维码、主机授权、会议室邀请、同账号发现、定向邀请、CLI 配对与外部成员连接全路径；`bridge/network_settings.py` 与 `bridge/routes/devices.py` 支持配置官方产品网关域名（`ANY_PUBLIC_GATEWAY_URL`）与不透明路径 `/join/<id>`、`/connect/<id>`、`/device/<id>`；底层生产域名与云网关部署列于外部依赖清单。 |
| **2.6** | 诊断与日志统一脱敏及错误转换 | `已部分解决` | `已完成（源码+自动化）` | 新增 `bridge/sanitize.py`（`redact_text`、`classify_relay_error`、`sanitize_user_error`、`is_managed_relay_url`、`SanitizingLogFilter`），接入 `bridge/common.py` 日志管线、`bridge/cloud_relay.py`、`bridge/workspace_directory.py`、`bridge/cli_remote.py`、`bridge/members.py` 与 `desktop_electron/main.cjs`。 |
| **3.1–3.3** | 会话切换一致性事务与输入框防误发 | `已部分解决` | `已完成（源码+真实验证）` | 在 `static/app-core.js`、`static/app-runtime.js`、`static/app-chat.js`、`static/app/workspace-directory.js` 建立 `roomApi(rid, act)` 显式目标、`roomViewGeneration` + `AbortController` 取消旧请求、`(hostKey, roomId)` 滚动位置记忆、切换态横幅与发送/快捷键/上传拦截、切房失败重试与回退，修复本地↔远程切换时 `#nonGitBanner` 与状态残留。实测 A/B/C 连续快速切换 30 次零串用。 |
| **4.1–4.3** | 创建会话耗时排查、进度反馈与幂等恢复 | `尚未解决` / `已部分解决` | `已完成（源码+自动化+真实验证）` | `bridge/workspace.py` `git()` 对 `rev-parse` 收敛 15s 默认超时；`bridge/room_store.py` 与 `bridge/routes/rooms.py` 新增 `client_request_id` 幂等键及 `GET /api/rooms/create-status` 结果查询；`static/app-core.js` `post()` 支持超时与取消信号；`static/workspace.js` 实现防连点、真实阶段提示、3s/10s/30s 等待计时与超时回查恢复。 |
| **5.1–5.4** | 桌面核心重连根因、状态分离、原位恢复与无感重鉴权 | `已部分解决` / `尚未解决` | `已完成（源码+真实验证）` | `desktop_electron/main.cjs` 接入 `powerMonitor` 休眠/唤醒处理；`desktop_electron/core.cjs` 透传 `ROUNDTABLE_NATIVE_LAUNCH=1` 并支持核心状态广播；`desktop_electron/renderer/workspace.js` 改为原位重连横幅而非立即销毁 DOM 跳回 `startup.html`；`desktop_electron/renderer/startup.js` 修复 `#retry` 禁用竞态；`static/app-core.js` 实现本机核心重启后的无感重鉴权（`window.refreshOwnerToken` + 同源本机 403 单次刷新重试），Playwright 实测重启并轮换 `RT_TOKEN` 后无感恢复。 |
| **6.1–6.5** | 任务多语义状态、隐私保护、非完成期文件观察、停止确认与重启清理 | `已部分解决` / `尚未解决` | `已完成（源码+自动化+真实验证）` | `bridge/drivers.py` 抑制私有 `step_update.thinking` 输出；`bridge/room_runner.py`、`bridge/room_view.py`、`bridge/room_undo.py`、`bridge/detached_jobs.py` 完善任务阶段、实时活动时间、停止回执（区分本地终止/停止接收/远端未确认）、并发完成与停止收敛及重启死任务清理；`static/app-meeting.js` 与 `static/app/composer-bar.js` 实现运行期独立「停止」按钮与防连点确认。 |
| **7.1–7.4** | 左侧统一会话导航树、离线设备紧凑折叠与全局搜索 | `尚未解决` / `已部分解决` | `已完成（源码+真实验证）` | 重构 `static/app/workspace-directory.js`、`static/workspace.js`、`static/app/workbench.css`：取消 50/50 分屏与重复筛选，合并为单一主滚动区；本机默认展开、离线设备默认收起且按平台/时间消歧（不泄露内部地址）；实测 2 台同名离线设备仅占侧栏 `28.2%`；支持懒加载、局部重试、右键/更多菜单与 `Ctrl+K` 跨主机/项目/会话/联系人全局搜索。 |
| **8.1–8.4** | 联系人分组、操作分离与接入闭环 | `尚未解决` / `已部分解决` | `已完成（源码+自动化+真实验证）` | `static/workspace.js`、`static/connections.js`、`static/app/agent-shares.js`、`bridge/routes/social.py`：去重标题与计数、修正搜索框占位与过滤、新增「全部/真人/本机 AI/远程 AI/待接入」分组、危险操作移入「更多」菜单并二次确认、拆分添加好友/接入 AI/邀请参会/加入会议室/连接设备入口、补齐定向邀请与好友闭环。 |
| **9.1–9.3** | 右侧会话详情合并成员卡片、顶部更多菜单与论道计数修复 | `尚未解决` / `已部分解决` | `已完成（源码+真实验证）` | `static/app-meeting.js` 与 `static/app/inspector-tabs.js` 将成员列表与上下文卡片合并为可展开 `.side-agent-card`，隐藏冗余 `#ctxBox`，收纳顶部高频外操作进「更多」菜单，明确区分实测/参考/自定义/暂无上下文口径。 |
| **10.1–10.3** | 聊天顶栏、三层输入区与悬浮阅读控件优化 | `已部分解决` | `已完成（源码+真实验证）` | `static/app-meeting.js`、`static/app/composer-bar.js`、`static/app/conversation.css`、`static/app/layout.css`：多成员快速点名超出 4 位自动折叠、运行期清晰区分发送/停止、防悬浮按钮遮挡正文、保留用户上翻历史阅读位置不强拉到底部。 |
| **11.1–11.4** | 手机端与窄屏全 10 尺寸及 125%/150% 缩放适配 | `已部分解决` | `已完成（源码+真实验证）` | `static/app/devices.css`、`static/app/drawers.css`、`static/workspace.js`：2 行手机顶栏防标题截断成单字；`390×844` 下空输入区实测 `124px`（目标 96–140px）、阅读区 `609px` 占比 `72.2%`（目标 ≥65%）、主要触控按钮 `44×44px`；10 组尺寸（`320×640` 至 `1920×1080`）与 `125%`/`150%` 缩放均 `overflowX = 0`；修复跨 850px 缩放时 `#rooms.inert`/`nav-open` 残留。 |
| **12.1–12.4** | 设置中心 IA、以设备为中心的管理与分级确认 | `尚未解决` / `已部分解决` | `已完成（源码+自动化+真实验证）` | `static/app/settings-center.js`、`static/app/device-pairing.js`、`static/app/host-connections.js`、`bridge/workspace_access.py`、`bridge/routes/workspace.py`：我的设备改为「当前设备 → 在线/已授权设备 → +添加设备弹窗」布局（不再用大二维码表单占满首屏），支持按设备维度查看与撤销跨设备 `ws_*` 会话，细化下线/撤销二次确认影响说明。 |
| **13** | 同账号跨设备会话闭环与权限边界 | `已部分解决` | `已完成（源码+自动化+真实验证）` | 修复 `bridge/workspace_directory.py` 跨设备触发 AI 权限透传（`allow_ai` / `trigger_ai`）、补齐排除项目与私密会话范围过滤（`excluded_projects` / `private_rooms`）、修复 403 撤权后 UI 即时收敛、诚实区分「跨设备实时访问」与离线缓存/云同步。 |
| **14.1–14.5** | 新手首次空白欢迎页、可执行引导、5 态进度、15 术语表与同义词搜索 | `尚未解决` / `已部分解决` | `已完成（源码+自动化+真实验证）` | `static/app/inspector-tabs.js`、`static/harness-ui.js` 新增 `#blankWelcomeCard`（欢迎使用 AnY + 开始第一次对话 + 5 快捷入口 + 跳过，无未经确认的付费调用）；`static/guide-center.js` 与 `static/guide-center.css` 实现 5 态进度持久化（`unseen`/`viewed`/`in_progress`/`completed`/`skipped`，单看首页不标完成）、15 项核心术语通俗释义与 7 组同义词扩展搜索及无结果建议。 |
| **15.1–15.4** | 附件独立状态机与 AI 回复安全文件卡片 | `尚未解决` / `已部分解决` | `已完成（源码+自动化+真实验证）` | `static/app-chat.js`、`static/app/workbench.css` 实现每附件独立状态/进度/取消/重试与失败保留，将 AI 回复中的文件链接安全渲染为 `.ai-file-card`（严禁任意 `file://` 直链读取，跨设备无权访问明确提示「该文件位于另一台设备，当前没有访问权限。」）。 |
| **16.1–16.3** | 非 Git 目录友好提示、安全测试目录与非 Git 改动/产出记录 | `已部分解决` / `尚未解决` | `已完成（源码+自动化+真实验证）` | `bridge/routes/workspace.py` 新增 `POST /api/workspace/sandbox-dir` 创建隔离体验目录（绝不自动 `git init`）；`bridge/room_undo.py` 为非 Git 目录记录新增/修改/删除文件并标注 `non_git: true, undoable: false`；`static/app/inspector-tabs.js` 提供 4 项引导动作横幅并在切入远程会话时自动隐藏。 |
| **17** | 多 AI 论道边界与完整链路修复 | `已部分解决` | `已完成（源码+自动化）` | `bridge/debate.py` 修复 `completed_rounds >= max_rounds` 越界与瞬态 `4/3` 显示（原子切换 `summarizing`），完善首轮盲答取消时对等中止与迟到回复拒收；`tests/test_debate.py`（26/26）与 `tests/test_rectification_full.py` 全部通过。 |
| **18.1–18.2** | CLI 无 GUI 登录、TUI 交互与网络脱敏同步核查 | `已部分解决` / `尚未解决` | `已完成（源码+自动化+真实验证）` | `bridge/cli_account.py` 与 `bridge/terminal_account.py` 支持无 GUI Linux 设备码超时重新生成、邮箱重发/修改与安全 Esc 仅取消当前尝试；`bridge/terminal_settings.py` 补齐 `custom_domain`、窄终端横向滚动与 `<110` 列宽同步；`bridge/cli.py` 用 East Asian 显示宽度对齐 CJK 列并脱敏网络状态输出。 |
| **19** | 全局 UI 细节、对比度、焦点环与按钮规范统一 | `已部分解决` | `已完成（源码+真实验证）` | 统一 `static/app/settings.css`、`static/app/workbench.css`、`static/app/devices.css`、`static/app/drawers.css`、`static/studio.css` 中弹窗顶栏对齐、危险按钮 `.danger` 视觉区分、深色模式对比度、键盘焦点环、`.link-btn` 样式与安全文件卡片排版。 |

---

## 自动化与真实运行验证证据

### 1. 自动化测试与静态门禁（100% 通过）
- `python3 tests/run_all.py`：**91 个测试模块 / 976 项用例，5 项跳过，0 个失败模块**（含新增综合回归 `tests/test_rectification_full.py` 12/12）
- `ruff check bridge bridge_boot.py`：**All checks passed!**
- `mypy bridge bridge_boot.py`：**Success: no issues found in 112 source files**
- `python3 packaging/check_runtime_abi.py`：**PASS**（`RUNTIME_ABI = 10`）
- `python3 packaging/check_versions.py`：**Version checks passed.**
- `node --test cloud/relay/relay.test.mjs`：**4/4 PASS**
- `node --check`：全部 21 份变更 JS/CJS 资产语法零错误

### 2. 真实 Playwright 浏览器 + 无 GUI Linux CLI 验证（17/17 通过，0 `pageerror`）
- 本地脱敏验收截图目录（位于 `_local/`，已 gitignore，不入库）：`_local/reports/rectification-2026-12-27/`（共 17 张 PNG，全部已人工逐张核验视觉效果与脱敏状态）：
  `01-blank-workbench.png`、`02-multi-project-workbench.png`、`03-sidebar-two-offline-devices.png`、`04-sidebar-multi-online-devices.png`、`05-remote-session.png`、`06-contacts-page.png`、`07-member-details.png`、`08-device-management.png`、`09-official-cloud-relay-settings.png`、`10-mobile-session.png`、`11-mobile-composer.png`、`12-create-session-waiting.png`、`13-task-running-state.png`、`14-task-stopped-state.png`、`15-non-git-outputs.png`、`16-cli-login.png`、`17-cli-device-connect.png`。
- 响应式 10 尺寸 + 125%/150% 缩放实测：全部 `overflowX = 0`；`390×844` 下空输入区 `124px`、消息阅读区 `609px`（`72.2%`）、发送/附件/菜单触控目标均为 `44×44px`。

---

## 基础设施与跨平台外部依赖清单（诚实标注，未伪造部署）

1. **官方托管中继自有产品域名与边缘网关代理**：当前生产环境仍采用 `*.sslip.io`（`ANY_RELAY_DOMAIN`）；源码侧已完成 UI/CLI/API/日志脱敏及可配置网关路径（`ANY_PUBLIC_GATEWAY_URL` + `/join/<id>`、`/connect/<id>`、`/device/<id>`），但彻底隐藏底层直连网络目标与浏览器地址栏域名需运维购买自有域名并部署 TLS 反向代理/不透明邀请网关。
2. **Windows / macOS（Apple Silicon & Intel）原生 Electron 构建与实体运行烟测**：本环境为远端 Linux VM，Electron 主进程/渲染进程代码已同步修改并通过 `node --check` 与 `test_desktop_shell.py`，但真实 Windows/macOS 原生安装包构建、睡眠唤醒实测与打包烟测需在对应 OS Runner（GitHub Actions）上执行。
3. **真实云端双机跨网、实体手机与真实邮箱/第三方 OAuth 人工 E2E**：本轮遵循不消费真实付费模型、不操作真实用户账号原则，全部使用隔离环境与受控测试桩完成闭环验证；真实公网双机与实体手机端需在合并发布前做最终人工联调。
