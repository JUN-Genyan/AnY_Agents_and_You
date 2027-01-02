# AnY 交接摘要

## 本机新建进度与接入验证语言（2.12.3 之后的源码）

- 本机新建经 `/api/rooms/new` 保存会话与成员配置。旧界面在请求满 3 秒时与远端共用「等待主机」文案。本机现在显示「正在保存会话」，独立检查原创建编号以找回已保存但回复延迟的会话。远端新建显示所选设备名。停止等待时保留表单，重试先核对原请求，后台正在核对时短时间内继续查询。
- 英文界面的空标题使用 `Untitled session`。补齐本机创建错误、联系人状态、CLI 和 ACP 验证结果、干活权限变更与会话接续重置提示。远端 Agent 的测试回复向导传递英文设置并验证任务到达连接器。CLI 能显示本机创建的英文错误。
- Windows 使用隔离后台和 Chrome 验证本机延迟响应恢复、英文创建和远端创建。联系人测试在沙箱路径大小写不一致时失败，脱离该沙箱的隔离复测全绿。已核对 Windows、macOS（Apple 芯片及 Intel）、Linux 上桌面、CLI、便携与成员连接器的共用实现。安装包与各平台实机验收留待发版。
- 创建计时提示能反映浏览器尚未收到返回，原始机器上的具体阻塞位置仍缺现场耗时数据。高级 ACP 异常、部分论道和历史系统消息仍有中文文本。

## 首次接入提示与 Harness 语言（2.12.3 之后的源码）

- 新的成员变更消息自带两种语言。桌面及便携网页按当前界面语言渲染，切换语言时同步刷新已显示的系统提示。历史纯文本消息保留原样。
- 普通消息和同账号跨设备消息携带发送端语言。后端按触发消息生成对应语言的 Harness 开场说明及回复提示。仅点名时默认使用发送端语言，明确指定的回复语言及实际提问语言仍优先。CLI 和终端发送共用出口，成员连接器随任务接收语言。协议标记沿用现有格式。
- Windows Chrome 连接隔离后台，实测成员提示在英文、中文之间切换以及模拟 Harness 收到英文提示。普通派发、同账号远程消息重试、成员连接器、CLI、OpenCode 适配器和应用包内容通过测试。跨设备模块的停止后台用例在受限环境失败，隔离复测全模块通过。
- 已核对 Windows、macOS（Apple 芯片和 Intel）、Linux 的共用源代码与发布入口。此轮发布状态为源码修复，独立安装包、便携版及成员连接包待下一次发布。真实 OpenCode 模型以及 macOS、Linux 客户端待实机验收。

## 前端隔离、定向邀请远端会话、WorkBuddy AI 首次配置与新手走查（2027-01-01，2.12.2 之后的源码）

- **P0 会话代次隔离**：`static/cloud-account.js` 暴露只读本地会话代次 `getSessionGeneration()`、内存并发校验 `getSessionRef()` 与 `account_prefix`（不把令牌或 `session_ref` 写入 DOM/事件/URL/本地存储）；`any:cloud-account-changed` 携带整数 `generation` 与 8 位前缀。`static/app/agent-shares.js`、`static/app/workspace-directory.js` 与 `static/app/settings-center.js` 在换号/退出（含同名账号与 A→退出→A）时立即中止请求、清空旧数据与复制按钮并阻止旧写操作重放；`bridge/routes/social.py`、`bridge/routes/shares.py`、`bridge/contacts_social.py` 与 `bridge/agent_shares.py` 支持可选 `session_ref`，在首次副作用前及多步操作间返回 `409 session_changed`/`SESSION_CHANGED`，且 `cloud_account._account_request` 在 `401` 时同步清除失效令牌并触发 `expired` 钩子。
- **P0 好友、定向邀请与安全远端房间代理**：好友页未登录时直达登录并支持返回；接受 `bob` / `@bob` / 账号 ID，展示收到/已发申请（含撤回）、好友与已发邀请（含状态与撤销），修复同意/拒绝忽略错误直接重开的问题；定向邀请生成前可选目标会话、权限与有效期并锁定提交房间；将「输入邀请码（`dinv_…`）」置于显眼位置并区分四种码及各类错因恢复提示。浏览器端 `POST /api/social/invites/redeem` 改为通过 `join_directed_invite(..., expose_key=False)` 在后台内存保管凭据，仅返回不透明引用 `directed_session.id`（不向前端返回 `key`）；新增 `/api/social/invites/sessions`、`/messages`、`/send`、`/leave` 代理（锁死经验证的 `origin`/`room`、`NoRedirect`、校验 `account_id`/`session_ref` 与 `post` 权限，退出/换号/401/403 立即销毁）。远端房间界面显示远端主机、加入身份、权限、将房主「你」映射为「房主」、自己消息显示为「你」，支持返回本机原会话（清理隐藏 DOM），兑换后打开失败可「重新打开」不重复消费邀请码。
- **P0 共享、审批、设备与主机排查**：共享资格改为按能力判断；云端未确认时清空卡片并禁用复制；区分账号卡/离线卡/过期/撤销/本机已撤销但云端未确认（`local_revoked`/`cloud_unconfirmed`）；审批与外发结果分别二次确认。`账号登录设备` 明确显示登录名额占用（非在线数）并用设备短 ID 区分重名设备；`本机访问` 说明独立于登录名额；`主机与连接` 补齐账号 ID 前 8 位、拆清未发现主机的 4 种状态，并新增「我想连接另一台电脑」「我要让其他设备访问本机」6 步排查清单与跳转返回。
- **P1 发现路由、WorkBuddy AI 样板与统一 6 级状态**：`bridge/install.py` 新增 `inspect_entry` 区分畸形 JSON/数组/禁用/错地址/自定义转接/密钥不匹配；`bridge/agent_settings.py` 与 `bridge/routes/agents.py` 支持 `host`/`mcp_path` 预览复核及 `install_mcp(..., desktop_override=...)`，不再在写入前调用 `save(true)`，预览取消/Esc 或写入失败不会留下联系人或密钥。`bridge/registry.py` 暴露非敏感来源字段，`static/workspace.js` 改用身份/宿主/共享元数据分组；`static/app/contacts.js` 按候选与适配器路由（`opencode-shared` 与未适配桌面程序不走 `mcp` 准备），卡片、设置页与联系人统一 6 级证据状态并分离历史验证与当前在线；修复 `bridge/contacts_social.py` `_compute_agent_stage` 中不可达的 `connected` 分支。`WorkBuddy AI` 写入成功后首屏切换为「已写入，下一步打开 WorkBuddy AI」+ 4 步清单 +「复制接听说明」与「检查连接」。
- **P2 教学与版本说明**：更新 `static/app/guide-content.js` 中的旧入口路径（改为「联系人 → 添加联系人 → 接入本机 AI」「添加好友与查看申请」「接入远程 AI」等），补齐 6 类新手目标、准备条件、操作设备、完成标准与失败恢复；`static/guide-center.js` 将阅读进度改为「已阅读 X / 7」并说明与实际连接状态分开。
- **官网自动部署提示（本轮未改 `website/`）**：`.github/workflows/pages.yml` 在 `main` 推送 `website/**` 时会自动触发 Pages 部署。为遵守本轮不部署生产/官网的边界，建议后续单独发版或更新官网时同步修改：
  1. `website/mcp-setup.md` 第 17 行：将「`联系人 → ＋ 接入 → Harness 接入`」改为「`联系人 → 添加联系人 → 接入本机 AI`」，并补充「写入成功后在目标对话粘贴 AnY 给出的接听说明（不含密钥）」。
  2. `website/mcp.html` 第 73 行（及 `site-i18n.js` 对应英文项）：同步将「`联系人 → ＋ 接入 → Harness 接入`」改为「`联系人 → 添加联系人 → 接入本机 AI`」。
- **本轮验证与环境边界**：
  - 静态检查：`node --check` 12 个修改/相关 JS 文件、`ruff check` 15 个修改 Python/测试文件、`python -m mypy bridge`（114 个源文件 0 错误）、`packaging/check_runtime_abi.py`（ABI 12 未变更）、`packaging/check_versions.py` 通过。
  - Python 单测（Windows 按文件独立进程共 20 个模块全绿）：`test_frontend_session_and_setup`（9/9）、`test_frontend_runtime`（47/47）、`test_simplified_frontend`（3/3）、`test_guide_center`（7/7）、`test_harness_ui`（11/11）、`test_agent_settings`（21/21）、`test_discovery`（14/14）、`test_adapters`（16/16）、`test_contacts_access`（31/31）、`test_social_and_external_agent`（2/2）、`test_agent_shares_and_permissions`（4/4）、`test_cloud_account_oauth`（8/8）、`test_devices`（47/47）、`test_workspace_access`（4/4）、`test_workspace_directory`（4/4）、`test_tui_device_center`（2/2）、`test_cli_account`（8/8）、`test_cli`（26/26）、`test_members`（24/24）、`test_opencode_desktop`（6/6）。
  - 真实浏览器走查（`_local/scratch/live_e2e_walkthrough.py`）：使用两个独立 Python AnY 后台、模拟 `any-cloud` HTTP 网关、隔离 `HOME` 下共存的假 WorkBuddy / WorkBuddy AI 目录与 Chrome Playwright 走通 7 项端到端场景（含延迟同名换号隔离、定向邀请兑换与双主机消息往返、云端 503 未确认禁复制、登录名额与重名设备区分、主机 6 步排查清单、WorkBuddy AI 替换确认失效/4 步成功引导、390px 窄屏无横向溢出），脱敏截图留存于 `_local/reports/01-*.png` 至 `08-*.png`。
  - **版本与部署状态**：源码为 `2.12.2` 之后提交；本机已安装桌面版仍为 `D:\AnY` AnY `2.12.2`，`PATH` 下 `any --version` 为 `2.10.6`（缺少 `--connect`）。本轮**未升版本、未构建安装包/便携版/成员连接端、未部署数据库迁移或 `any-cloud`、未发布官网**；上线仍依赖先应用 `20270101090000_any_cloud_directed_invite_ticket.sql` 并重新部署 `any-cloud`（含 `19e6176` GitHub 账号选择与 `e037500` 定向邀请凭证）。
  - **未实测项**：本机无 `deno` 与 PGlite 依赖，未重跑 `tests/cloud_account_integration.mjs`；未在真实 macOS（Apple 芯片 / Intel）、Linux、独立便携版、实体手机、真实 WorkBuddy AI 进程（模型回复）及真实跨机云端环境验收。

## 接入与账号隔离后端（2027-01-01，2.12.2 之后的源码）

- WorkBuddy 与 WorkBuddy AI 使用独立宿主和配置目录。双版本共存时分别显示。保留已有联系人、自定义路径和旧文件，不自动迁移或撤销旧密钥。新发现的桌面 MCP 联系人在打开设置时仅预览，保存设置或一键安装时创建。缺少宿主的桌面程序不再创建空白 MCP 联系人。
- MCP 扫描解析 JSON、TOML 和 Claude 配置，检查启用状态、本机服务地址和密钥归属，实际接听仍以心跳为准。已有同名服务需要确认替换，结构错误时停止写入。厂商的自定义转接命令无法靠文件验证，仍需实际接听测试。
- 会话切换后丢弃旧请求结果，区分撤销后退出与换号。账号名与设备名分开。好友搜索和申请接受带 @ 的用户名。共享卡创建和接收等云端确认后才写本地记录，撤销先在本机生效。共享、审批、审计与定向邀请按账号筛选。旧共享记录如果缺少可靠归属，保留原文件并停止展示，必要时重新签发。明确标记的离线卡仅在退出账号时使用。
- 先应用迁移 `20270101090000_any_cloud_directed_invite_ticket.sql`，再部署 `any-cloud` 并更新双方客户端。受邀者在本机输入邀请码后，通过已上线的托管共享入口向签发主机提交 60 秒单次凭证。两端各自验证登录，保留旧版显式来宾令牌入口。仅本机、离线和仅自建地址的主机无法通过这个自动定位流程加入。普通会话链接、同账号工作区授权及 Tailscale 网络设置未改动。
- 后续前端需清理已打开的好友与共享弹窗旧数据，处理兑换后打开远端房间，调整联系人分组、配置步骤和教学入口。当前未修改客户端界面、已安装版本或生产服务，未替换真实 WorkBuddy AI 的配置。
- Windows 按文件分进程验证 17 个模块共 225 个用例。后台启停在沙箱外单独复测通过，终端设备中心在并行负载下曾报控件不存在，独立复测通过。Ruff 检查改动文件，mypy 检查 bridge，Deno 检查云函数。隔离联调用真实 Python 后台、Deno、PGlite 与 Chrome，模拟身份提供方和网关转发。覆盖双主机好友申请、定向邀请、错号、离线、凭证过期、撤销、重复兑换及共享卡接收。浏览器下线提示曾超时，补充并发失效与换号的区分后，完整联调复跑通过，包括浏览器换号、设备下线、手机页面、CLI 和主机恢复。
- 已核对桌面版、CLI、便携版与成员连接端入口及打包清单。Windows、macOS Apple 芯片与 Intel、Linux 使用对应的共用后台及目录配置。成员连接端无独立云账号管理。未构建或发布，未在独立便携版、macOS、Linux、真实手机及真实跨机新版应用上验收。

## GitHub 换号与设备列表（2027-01-01，2.12.2 之后的源码）

- GitHub 授权入口请求显示账号选择页，桌面、手机和 CLI 设备码共用。账号与同步、账号登录设备及终端账号状态增加 AnY 账号 ID 前 8 位，仅用于跨设备核对。未修改身份映射、设备配额或本机访问授权。
- 桌面与便携版每次打开或刷新登录设备时重新核对会话，换号后清空旧界面和偏好状态，丢弃迟到的响应。共用后台对携带旧登录标识的操作返回 `session_changed`。CLI 下线确认与交互终端的设备管理也校验登录标识。偏好同步跳过相同的语言和主题，避免重建设置页时清掉提示。
- Windows 上分进程验证账号、终端、主机切换、前端、设备凭据、成员连接与打包约定。跨主机测试的后台停止用例在沙箱内失败，沙箱外单独复测通过。Chrome 隔离联调用本地后台、Deno、PGlite 与模拟的第三方授权，覆盖两个客户端共用后台换号、旧页面改名被拒、手机配对与下线。版本、运行时 ABI、Electron 热重启、mypy 和改动文件的 Ruff 通过。发布脚本的符号链接用例在本机跳过。全仓 Ruff 仍报告 `tests/test_opencode_desktop.py` 原有的未使用导入 `os`。
- Windows 安装版及便携版、macOS Apple 芯片与 Intel、Linux 共用对应账号实现。成员连接端没有独立云账号管理入口。此次只提交源码，未重建或发布各端产物，未在 macOS、Linux 或真实跨机环境验收。GitHub 选择页需部署 `any-cloud` 后用真实授权复核，客户端改动需安装新版本。

## 桌面接听与 Cursor 独立接入（2026-12-31，2.11.1 发布后源码）

- 联系人基础页增加「连接与自动响应」。允许接听、待命总时长、掉线判定、成员连接端自动重连及任务上限可直接调整。高级保留心跳、单次等待、退避与回收。论道默认轮数另设入口。按字段更新并继承全局，保留用户明确设置过的旧值。
- 默认 MCP 最长待命 8 小时，可选持续。普通 MCP 单次等待仍为 55 秒，需宿主主动续接，可能消耗额度。自动判定使用桌面 180 秒、连接端 60 秒。停止接听会持久关闭桌面许可，已领任务在静默时等待原租约，过期、撤权或停止后拒绝迟到回复。连接端仍按自身心跳与重连配置运行。
- Cursor 桌面成员与后台 CLI 分开，支持复制接听指令。实验面板仅在支持工具、消息能力和用户确认后接收讨论任务。没有面板时用 any_standby。补齐 Linux 常见路径。CLI 使用 any contact standby，详见 [MEMBERS.md](MEMBERS.md)。
- Windows 分文件回归覆盖接听、连接、执行、发现、权限、前端、CLI、成员连接端及打包约定。test_contacts_access 的工作树路径用例在沙箱临时目录遇到大小写差异，改用仓库 .test-tmp 后 31 项通过。Ruff、mypy、版本、运行时 ABI、Electron 热重启检查通过。Chrome 1100 / 380 像素宽度的隔离表单与模拟宿主检查通过。
- 首次推送 b5a8769 的 CI 在 mypy 2.5.0 发现 CLI 的状态变量与其他命令的字符串变量共名，已改为独立变量。Windows 本地 mypy 2.4.1 此前未检出。远端结果以修正提交对应的 CI 为准。
- 未验证真实 Cursor 空闲唤醒、持续 8 小时接听、真实模型费用、电脑休眠与宿主重启恢复。当前依赖宿主继续运行面板或调用工具。未实现无 MCP 的当前 IDE 对话唤醒。Windows 安装版、便携版、成员连接端、macOS 双架构及 Linux 本次均未构建、发布或真机验收。2.11.1 的既有安装包不含这些修改。

## 窄窗布局溢出修复、Cursor 模型索引与 CodeBuddy 全量接入（2026-12-31）

针对用户实测反馈的三项问题完成根因修复：

1. **窄窗/固定右侧栏 UI 布局溢出重叠**：
   - `static/app/appearance.css` 为 `#mainCard` 补齐 `grid-template-columns: minmax(0, 1fr)` 与 `overflow: hidden`（原缺失导致隐式列按顶部成员胶囊的 `min-content` 撑宽，使顶栏工作模式红线、成员胶囊与空会话居中输入框整块向右溢出并覆盖在固定右侧 `#side` 之上）；修正 `body.chat-empty footer > *` 宽度上限为 `min(700px, 100%)`。
   - `static/app/layout.css`、`static/app/workbench.css`、`static/app/composer.css` 同步为顶栏与 `.header-roster-pills` 增加溢出裁剪/横向滚动（`<=1280px` 且固定右侧栏时自动隐藏顶栏冗余胶囊，保留标题最小宽度），输入框操作栏 `.composer-bar` 改为允许换行，弹出菜单按 `#mainCard` 宽度收敛。
2. **Cursor 模型索引探测与 Windows 启动器修复**：
   - `bridge/pal/_win32.py` 修复 `_SHIM_TARGET_RE` 以兼容不带额外反斜杠的 `"%~dp0cursor-agent.ps1"` 写法，扩充 `versions/` 目录回退查找（兼容命名变化与原生 exe），并将无法解包的 `.ps1` 安全包装为 `powershell -NoProfile -ExecutionPolicy Bypass -File` 避免 `[WinError 193]`。
   - `bridge/model_catalog.py` 升级 `_ANSI_RE` 为完整 ECMA-48 CSI/OSC 清理（原正则未清理 Cursor Ink spinner 输出的 `\x1b[?25l` / `\x1b[?25h` 与盲文加载符），剥离 `(default)` / `(current)` 组合标记，为 `_run_probe` 与 `connections._local_check` 补齐 `stdin=subprocess.DEVNULL`，Cursor 探测支持 `--list-models` 失败自动回退 `models`（超时 25s）并在未登录/出错时透出可执行诊断提示（如 `cursor-agent login`）；`bridge/agents.py` 在 `cli-config.json` 为 `default` 时保留 `auto` 可用模型；`bridge/presets/cursor.json` 与 `bridge/catalog/agents.json` 补齐 `agent.exe` / `.ps1` / `~/.local/bin/agent` 路径。
3. **CodeBuddy CLI / ACP / 桌面 IDE 发现与预设升级**：
   - 新增 `bridge/presets/codebuddy.json`（支持 `codebuddy` / `cbc`、`%LOCALAPPDATA%\codebuddy\bin`、`npm` 与 `~/.local/bin`，支持 `-p --output-format json`、`--resume`、`--model`、`--permission-mode plan` / `--dangerously-skip-permissions`），并在 `bridge/catalog/agents.json` 补齐 ACP（`--acp`）、CodeBuddy IDE / CodeBuddy CN / WorkBuddy 桌面检测（路径 + 快捷方式 + 卸载表）及 MCP 宿主配置（`~/.codebuddy/.mcp.json`）。
   - `bridge/pal/_win32.py` 将 `%LOCALAPPDATA%\codebuddy\bin` 加入扫描目录；`bridge/agents.py` 与 `bridge/model_catalog.py` 支持读取 `~/.codebuddy/settings.json` 与 `models.json`；`bridge/drivers.py` 将 `codebuddy` / `cbc` 加入长提示词 stdin 投递列表。

### 验证与边界说明

- **本机 Windows 已验证**：`ruff check` 0 错误、`mypy bridge bridge_boot.py`（113 源文件）0 错误、`packaging/check_runtime_abi.py` 与 `packaging/check_versions.py` 通过、`git diff --check` 通过；独立进程跑通 `test_pal`（15/15）、`test_model_catalog`（18/18）、`test_model_settings`（2/2）、`test_discovery`（13/13）、`test_connections`（16/16）、`test_logging_and_errors`（8/8）、`test_frontend_runtime`（46/46）、`test_meeting_navigation`（10/10）、`test_ui_ux_batch1~3`（30/30）、`test_app_bundle_build`（5/5）。
- **多端与实机边界（诚实标注）**：本机未安装真实的 `cursor-agent` 与 `codebuddy` / CodeBuddy IDE，上述 CLI 输出解析、Windows 批处理/PS1 解包与 IDE 发现均经仿真单测覆盖，尚未在装有真实 Cursor CLI / CodeBuddy 的设备上做真机联调；本轮仅提交推送源码至 `main`，尚未触发 `2.11.1` 全平台构建与发布（「推」），Windows 安装版/便携版/MSIX、macOS 双架构与 Linux CLI 线上产物仍停留在 `2.11.0`。

## 续接会话、Harness 会话导入与论道 Harness 触发（2026-12-30）

设计落盘：[docs/superpowers/specs/2026-12-30-continuation-import-debate-trigger-design.md](superpowers/specs/2026-12-30-continuation-import-debate-trigger-design.md) 与 [docs/HARNESS_ADAPTERS.md](HARNESS_ADAPTERS.md)。

1. **论道 Harness 触发与内联提案卡**：
   - `bridge/debate.py` 新增 `closer`（截至人：`consensus` 全员共识 / `user` 仅用户手动或达上限 / 指定参辩 Agent ID），支持断点恢复与继续论道；新增 `extract_proposal_footer`、`normalize_proposal`、`dismiss_proposal`。
   - `bridge/group_dispatch.py` 本地预检 `@agent ... 论道` 触发意图，默认只唤醒首位被 `@` 的可用 Agent 统筹提案（前端 `previewMentions` 同步保持预览一致，并支持通过「回复设置」手工覆写）。
   - 双通道提案：`bridge/mcp.py` 在 `ROOM_TOOLS` 新增 `propose_debate`，`bridge/room_runner.py` 同步解析页脚指令 `【论道提案】{json}`，在 `process_job` 释放 `ai_lock` 与 `running` 后支持 `auto_start=true` 自动直启或回退渲染内联可编辑提案卡（`static/app-meeting.js` / `static/app-chat.js` / `static/studio.css`）；TUI 同步支持 `/debate-accept`、`/debate-dismiss` 与 `DebateForm` `closer` 选择。
2. **续接会话（Plan A：父子独立子 Room）**：
   - 新增 `bridge/room_continuation.py` 与 `POST /api/r/{room}/continue/preview`、`POST /api/r/{room}/continue`，生成毫秒级可编辑交接摘要、继承工作目录/权限/模型/工具/未完成看板，并为所有成员建立全新 1:1 原生会话（不拷贝旧原生 `session_id`、不抢占父会话桌面接管），严格保持两端一会话同步与独立删除生命周期；在 `room_view.py` 透出 `lineage`、`children` 与 `context_alert`（≥80% 上下文占用提醒）。
   - 桌面/Web 新增侧栏「续接新会话」弹窗、父子面包屑跳转与上下文提醒条；TUI 新增 `/continue-room`；CLI 新增 `any room continue <room>`。
3. **导入 Harness 原生会话与二三梯队适配**：
   - `bridge/adapters.py`、`bridge/harness_bridge.py` 统一扩充 5 项会话生命周期能力键（`list_sessions`、`read_session`、`fork_session`、`delete_session`、`bind_existing_session`）及可选 `session/list|read|fork|delete` 协议方法；`bridge/presets/antigravity.json` 与 `opencode.json` 补齐声明式 `session_ops`。
   - 新增 `bridge/session_import.py` 与 `/api/sessions/import/{providers,list,preview}`、`/api/sessions/import`：
     - **直接迁移（`direct`）**：绑定原 `session_id` 到 `meta[f"{ai}_session"]` 并跳过已导入历史重喂，删除 AnY 会话时通过 `delete_sessions` 一并删除原原生会话；重复绑定同一原生会话或 Codex 桌面锁占用时安全拦截。
     - **复制导入（`fork`）**：原生 Fork（Codex `thread/fork`、Claude `--fork-session`、OpenCode `run --fork`、Bridge `session/fork`）生成独立副本并绑定副本 ID，原会话 ID 仅存于只读 `imported_from.origin_session_id`（不进 `meeting_sessions`），实现「原会话不受影响，删 AnY 会话时联删副本」。
     - **二三梯队适配与联删**：`agents.delete_agy_session` 接入实测可用的 `agy conversations clean --yes <sid>`、`delete_bridge_session` 与 `delete_custom_cli_session` 接入 `room_store.delete_sessions`；第三梯队封闭桌面应用新增 MCP 外部工具 `import_to_any`（推入式导入）与手动粘贴导入。
     - **长历史防爆**：`bridge/room_prompts.py` 在导入长会话后启用 `import_checkpoint` 与首轮 `MAX_CONTEXT` 截断，防止后续新接入其他 Harness 或开论道时上下文溢出。
   - 桌面/Web 新增侧栏「导入」弹窗，TUI 新增 `/import-session`，CLI 新增 `any room import-providers / import-list / import`。

### 验证与多端状态

- **本机 Windows 已验证**：`ruff check` 0 错误、`mypy bridge bridge_boot.py`（113 文件）0 错误、`node --check` 与 `bundle-hot-restart.cjs` 通过、`packaging/check_runtime_abi.py` 与 `packaging/check_versions.py` 通过；`python tests/run_all.py` 全量 994 项单测 0 失败模块（含新增 `test_debate_trigger` 6/6、`test_room_continuation` 3/3、`test_session_import` 5/5，及更新的 `test_guard_mcp`、`test_multiroom`、`test_purge_part`、`test_cli_installer_and_website`、`test_meeting_navigation`、`test_logging_and_errors`）。
- **多端与发布状态（诚实标注）**：已于同日以 **`AnY 2.11.0 / CLI 2.11.0`** 完成全平台正式发布（「推」，详见文末 `2026-12-30 23:25` 核验记录）；桌面/Web、TUI、CLI、便携版、成员连接端（`AnY-Member-2.11.0.zip`）、macOS 双架构（`arm64` / `x86_64`）及 Microsoft Store MSIX 均已同步构建与发布。仍需说明的边界：Windows 安装包未签名、macOS 为临时签名未公证、MSIX 已提交微软商店认证等待审核、Linux 沿用 CLI/源码渠道（无独立 Linux 桌面安装包）；本机 `claude.exe` 缺失，Claude `--fork-session` 真机子进程调用仅经单测与参数校验覆盖，未在本机实跑真实 Claude CLI。

## 本机连接横幅的立即重试（2026-12-29）

- “主机响应较慢”（C504）时，立即重试也调用 Electron 的独立回环恢复流程。点击时若后台核对正在进行，先等它结束，仍未恢复时运行用户触发的核对。Windows 通过四个模拟场景和共享后端的 13 项回归。安装版、便携版、MSIX、macOS 双架构和 Linux/成员 Web 入口的实机复验及新产物仍待发布流程。CLI 无此桌面横幅。
- 已从本机 2.10.8 核心包确认 Codex 回复和压缩使用退出 app-server 的生命周期。该修复释放 AnY 当轮启动的进程。现场认证健康检查连续五次成功，截图出现时的超时来源及原生会话当前写入者尚未确认。

## Codex 原生会话释放与桌面关窗（2026-12-28）

- Windows 本机用 Codex CLI 0.177.3 和隔离会话复现了 `thread/unsubscribe` 返回 `unsubscribed` 后仍报 `active writer`。原 app-server 退出后，另一个进程可接续同一原生 ID。AnY 现在在回复及压缩结束时退出自己启动的 app-server，并修复了更换执行配置时重复获取进程锁的死锁。真实隔离验证未发送模型任务。
- Electron 关窗改用独立回环请求检查已加载会话的后台活动。确认有活动时才提示，状态查询失败时允许关闭窗口，由现有核心生命周期处理后台任务。桌面运行时 ABI 升为 11，需要新版桌面包。
- Windows 已通过隔离的桌面关窗验证，模拟状态查询失败时窗口直接关闭，未弹确认框。共用后端、CLI 和成员连接端相关回归通过。完整 Electron 烟测在更早的主动关闭核心并等待重连横幅环节超时。Windows 安装版、便携版、MSIX、macOS Apple 芯片与 Intel、Linux CLI 和成员连接端的新产物仍待构建与发布。本机现用安装包及会议数据未替换。

## AnY 2.8.98 / CLI 2.8.88 · CLI 全屏终端全命令键盘交互化与生产云端上线发布（2026-12-22）

[交互改造提交 4b320d8](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/4b320d8bc5afb8a78c4638df498be87ef26f2f7a) · [去重修复与发布标签 6c8b781](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/6c8b781853e7564b112cb780e902703ee1f33307) · [官网清单 4216fd1](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/4216fd1cd4a8577e4a1f45426925cc2e8caee1a6) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

本轮针对 CLI 全屏交互终端（TUI）做了全命令键盘交互化改造，同时补齐生产 Supabase 云后端部署：

- **生产云端上线（`vyqpldzqagrcmcebrlye`）**：核对并确认两份增量迁移（`20261222054335` `any_cloud_workspace_access`、`20261222054402` `any_cloud_friends_and_invites`）及 9 张表、2 个 RPC 已在库；部署 `any-cloud` v17（`verify_jwt: false`，`ezbr_sha256: 421347f52cf4ea892646993d1215ac4b1b04231d6c5fa7baef3000658d3f033d`）。线上实测 `capabilities` 返回 `200` 且包含 `"workspace_access": true`，`workspace_*` / `social_*` / `pair_workspace_hosts` 均已打通至 Postgres RPC。
- **TUI 全命令键盘交互化（保留所有带参快捷写法向后兼容）**：
  - **补全与别名**：会话内输入前缀可直接补全并执行 `/account`、`/settings`、`/device`、`/network`、`/workspace`、`/friends`、`/update` 等全局命令且不再踢回首页；新增 `/setting`、`/设置`、`/friend`、`/agent`、`/host`、`/room`、`/skill`、`/contact`、`/devices`、`/perms`、`/branches`、`/checks` 别名。
  - **核心设置与账号（`bridge/terminal_settings.py`、`bridge/terminal_account.py`、`bridge/terminal_device_center.py`、`bridge/terminal_modals.py`）**：`/settings`、`/network`、`/workspace`、`/theme` 统一为 `SettingsCenterModal` 四页设置中心（`← →` 切分类、`↑↓` 选项目、`Enter/Space` 即时开关/切枚举/弹窗编辑）；`/account` 已登录总览页改为可 `↑↓ + Enter` 操作的动作列表、新增「跨设备共享」分页与待审批直达入口；`/device`（含 `list` / `pending`）与 `/contacts` 自动聚焦并支持回车快捷操作菜单；`/hosts` 修正提示并支持按钮 `← →` 切换；`/update` 发现新版时支持回车一键安装。
  - **协作与进阶命令（`bridge/terminal_pickers.py`、`bridge/terminal_commands.py`）**：`/friends`、`/perm`、`/done` / `/undone` / `/board-del`、`/trash`、`/agents`、`/scan` / `/connect`、`/invite`、`/kick`、`/handoff`、`/return`、`/session-reset`、`/endpoint`、`/to`、`/rename`、`/unclaim`、`/relay`、`/takeover`、`/adopt`、多目标下的 `/approve` / `/reject` / `/compact` / `/retry` / `/undo` / `/diff` / `/recall` / `/reply` / `/copy`，以及 `/routing`、`/semantic`、`/branch`、`/check`、`/arch` 全部提供无参交互选择器或导航弹窗。
  - **CI 拦截并顺手修复边界 Bug**：`2.8.97` 在 macOS Intel CI 检出轮询产生重复消息 ID 时 `/recall` 触发 `ChoicePickerModal` `DuplicateID`，已在 `6c8b781` 补齐 `ChoicePickerModal` 与消息选择器 ID 去重，并递增至 `2.8.98 / CLI 2.8.88` 正式发布（未覆盖已有 `2.8.97` 附件）。

### 验证与发布

- **本地静态与键盘回归**：`packaging/check_runtime_abi.py`（`RUNTIME_ABI = 6`，已登记 `terminal_settings.py` 与 `terminal_pickers.py`）、`packaging/check_versions.py --published`、`ruff`、`mypy bridge bridge_boot.py`（113 源文件 0 错误）、`git diff --check` 全部通过；10 个 TUI / CLI 独立测试进程全绿，含新增 [tests/test_tui_interactive_modals.py](https://github.com/lugen4570-hash/AnY_Agents_and_You/blob/main/tests/test_tui_interactive_modals.py)（3/3）、`test_tui_device_center.py`（2/2）、`test_terminal_keyboard.py`（4/4）、`test_host_switch.py`（3/3）、`test_cli_account.py`（7/7）、`test_cli.py`（24/24）、`test_ui_ux_batch1~3.py`（28/28）、`test_cli_installer_and_website.py`（8/8）。
- **产品 CI**：[51035458633](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51035458633) 中 Windows、Ubuntu、macOS Intel 三平台已全绿通过（Apple Silicon `macos-15` 托管机因 GitHub 资源池排队超时正在重跑中，Apple Silicon 运行与 CLI 验证已由 `macos-26` 在下方构建与 CLI 流水线通过）；官网清单提交对应 [CI 51046784473](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51046784473) 排队运行中。
- **CLI 验证**：[51041060758](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51041060758)（`cli-v2.8.88`，Apple Silicon 采用 `macos-26`）四平台全绿（Ubuntu + Docker 隔离、Windows、macOS Apple 芯片、macOS Intel）。
- **Windows**：[构建 51035483153](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51035483153) 与 [未签名发布 51041027428](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51041027428)（[v2.8.98-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98-unsigned-windows)）成功，通过托管 Python、Electron 窗口烟测、安装数据保留、`2.8.96 → 2.8.98` 覆盖升级数据保留与 MSIX 运行烟测；仍为未签名渠道，MSIX 未提交 Microsoft Store。
- **macOS**：[双架构构建 51041051716](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51041051716)（`macos-26 arm64` + `macos-15-intel x86_64`）与 [Electron 发布 51046286990](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51046286990)（[v2.8.98-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98-macos-electron)）成功，双架构 DMG/ZIP 均通过签名校验与安装烟测（临时签名、未公证）。
- **热更与配套包**：[业务包 51035469977](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51035469977)（[v2.8.98-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98-bundle)）与 [macOS Python/MCP 配套包 51041042920](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51041042920)（[v2.8.98](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98)）成功，跨 Release 产物哈希完全一致。
- **Linux 渠道**：沿用 CLI/源码发行渠道（无独立 Linux 桌面安装包），Ubuntu CI 与 CLI Docker 隔离验证均已通过。
- **官网与线上核验**：[Pages 部署 51046784262](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/51046784262) 成功上线并完成部署后全量双向 SHA-256 与 CLI 解压版本校验；本机独立回读 `update.json`、`cli/current.json`、`macos-update-arm64.json`、`macos-update-x86_64.json`、`macos-update.json`、`downloads/manifest.json`、`index.html`、`download.html`、`cli.html`、`support.html`、`pair-device.html`，并核验 CLI、热更包、MCP、macOS Python 全量 SHA-256 及安装版、便携版、双架构 DMG 的 `HEAD Content-Length`，均与 GitHub Release 一致。

### 官网下载核验（AnY 2.8.98 / CLI 2.8.88 / ABI 6）

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.98.exe` | 158655212 | `f4a909e12f64011717b4fc49f1058a77788be86d651c5c6777b85f8d6daacb59` |
| `AnY-Portable-2.8.98.exe` | 16818708 | `df9fc27254c523ba9a53a04f7a88434a64a79d55ffe2212c1a78db51a8a5bc28` |
| `AnY-App-2.8.98.zip` | 2103933 | `939c3850bc8c80aef65e0a0f0f9a6bfb2c41264c83adfa2ad707ff1c15ea7c9b` |
| `any-cli-6c8b781853e7564b112cb780e902703ee1f33307.tar.gz` | 1373496 | `c3e6d85d7388974d53e15c069f7a4ca471c31067e6cc72e657e41b6b5e1953ed` |
| `AnY-macOS-arm64.dmg` | 137697061 | `e7d9503880a61027ee6eb6d27412bddb123aa793ae6420a9b178a6c424729885` |
| `AnY-macOS-x86_64.dmg` | 145832165 | `02cd0796ccbf2f305a8e47d89cb97d2f03d46f60f7bf61d0f085667c760511ad` |
| `AnY-macOS-Python.zip` | 3298590 | `2973953323a57d14239c986efe2f658bce02313a5d2eb20c92134348d631107f` |
| `AnY-MCP.zip` | 29720 | `39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f` |

<details>
<summary>GitHub Release 附件核验（2.8.98）</summary>

[v2.8.98-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.98-win64.zip` | 16565971 | `374b815e74584d199d99f22817d7015e339b8e08319b9cae64ffb0cc34d4e245` |
| `AnY-App-2.8.98.zip` | 2103933 | `939c3850bc8c80aef65e0a0f0f9a6bfb2c41264c83adfa2ad707ff1c15ea7c9b` |
| `AnY-Desktop-2.8.98-win64.zip` | 176865102 | `9b29c77e449d2f7509ed8186fedd43d6ba77ef9ac814430d7f4633d432887a1f` |
| `AnY-Member-2.8.98.zip` | 656071 | `fb5114d7c97411627bdf1bb7aa22499de57e50e291c339fd83a3792de1a936a1` |
| `AnY-Portable-2.8.98.exe` | 16818708 | `df9fc27254c523ba9a53a04f7a88434a64a79d55ffe2212c1a78db51a8a5bc28` |
| `AnY-Setup-2.8.98.exe` | 158655212 | `f4a909e12f64011717b4fc49f1058a77788be86d651c5c6777b85f8d6daacb59` |

[v2.8.98-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98-macos-electron)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.98-macOS-arm64.dmg` | 137697061 | `e7d9503880a61027ee6eb6d27412bddb123aa793ae6420a9b178a6c424729885` |
| `AnY-2.8.98-macOS-arm64.zip` | 132977775 | `b1b4764a17236f56af5055835cb192bfd510810fd2c13c17b06e45041cbbccca` |
| `AnY-2.8.98-macOS-x86_64.dmg` | 145832165 | `02cd0796ccbf2f305a8e47d89cb97d2f03d46f60f7bf61d0f085667c760511ad` |
| `AnY-2.8.98-macOS-x86_64.zip` | 141136554 | `15eed4f4977c85287608f296f154f045702e0d29040c6a4732fc0c111242fb04` |
| `AnY-2.8.98-macOS-Python.zip` | 3298590 | `2973953323a57d14239c986efe2f658bce02313a5d2eb20c92134348d631107f` |

[v2.8.98](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.98)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-MCP-2.8.98.zip` | 29720 | `39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f` |
| `AnY-2.8.98-macOS-Python.zip` | 3298590 | `2973953323a57d14239c986efe2f658bce02313a5d2eb20c92134348d631107f` |

</details>

### 未完成和限制

- 真实邮箱投递、第三方 OAuth、实体手机跨网及真实双机登录后的跨设备会话/好友定向邀请全链路人工实测待补。
- `CI 51035458633` 的 `macos-15` 作业（以及网站清单提交的 `CI 51046784473`）在落盘时仍在托管机执行中（Apple Silicon 打包与 CLI 验证已由 `macos-26` 通过）。
- Windows 安装包未签名，macOS 安装包未公证，MSIX 未提交 Microsoft Store；延续既有渠道，非本轮回归。

## AnY 2.8.96 / CLI 2.8.86 · 智能群聊 V2/V3、工程空间与跨设备能力整合发布（2026-12-22）

[整合提交 f99c555](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/f99c5557d2bd4f05bb258d6042ae7a95daad4ada) · [版本与发布标签 69553e7](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/69553e74cc760e51ab5f2e273439738d449294db) · [Windows 构建源 e70207e](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/e70207e8026462db2f2a14cc47a800b1b3ab10d1) · [官网清单 d8aee7b](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/d8aee7bbf6f1d763b6315e3a3dfdf4ec457923c2) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

本轮把 `origin/main` 2.8.95 的跨设备会话、设备中心、好友定向邀请和外部 Agent 接入，与本地智能群聊 V2/V3、工程空间画布整合到同一发布线并正式发布。工程空间覆盖离线扫描、拓扑和反向透视、分组/拆分/移动、声明连线、撤销重做以及 `.any/arch.json` 无损落盘；桌面画布、HTTP API、CLI `any arch` 和交互终端 `/arch` 均已接入。智能群聊覆盖任务接力、定向等待、串行任务分支、增量复核、语义选人建议和本地话题选人。合并后另外修复了 mypy 类型收窄、工程空间写操作键名、CLI 文档命令数和 Windows 中文环境 CLI 安装器兼容。

### 验证与发布

- **本地与源码验证**：`python tests/run_all.py` 共 935 项、3 项跳过、0 个失败模块；`tests/test_cli_installer_and_website.py` 8/8 通过。`ruff`、`mypy bridge bridge_boot.py`（111 个源文件）、46 个发布关键 JS/CJS 语法检查、`bundle-hot-restart.cjs`、`protocol-return.cjs`、云中继 Node 测试（4/4）、版本与 ABI 检查、空白差异检查均通过。`tests/test_workspace_directory.py` 为核对一次 CI 抖动另连续运行 5 次，全部通过。
- **产品 CI**：[50995645202](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50995645202) 第二次尝试四平台全绿（Windows、Ubuntu、macOS Apple 芯片、macOS Intel）。首轮 Ubuntu 曾在跨设备发送去重时序用例失败，重跑通过；官网清单提交对应的 [CI 50998190353](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50998190353) 第二次尝试同样四平台全绿；首轮 macOS Intel 命中既有 `test_owner_lifecycle` 0.15 秒宽限抖动。
- **CLI 验证**：[50995223071](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50995223071)（`cli-v2.8.86`）第二次尝试四平台全绿，含 Ubuntu Docker 隔离测试、Windows、macOS Apple 芯片与 Intel；首轮 macOS Intel 为既有终端键盘焦点时序抖动。CLI 归档解压后实测 `python3 -m bridge.cli --version` 输出 `AnY CLI 2.8.86`。
- **Windows**：[构建 50995673989](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50995673989) 与 [未签名发布 50997503729](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50997503729)（[v2.8.96-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96-unsigned-windows)）成功。构建报告确认托管 Python、Electron 窗口烟测、安装数据保留、Python 回归、运行中安装/卸载保护、静态检查、未签名安装烟测和 `2.8.94 → 2.8.96` 覆盖升级数据保留均通过；MSIX 已构建并做运行烟测，但未提交 Microsoft Store。Windows 仍为未签名发布。
- **macOS**：[双架构构建 50995833095](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50995833095) 与 [Electron 发布 50996997760](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50996997760)（[v2.8.96-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96-macos-electron)）成功，`arm64` 与 `x86_64` 的 DMG / ZIP 均已构建、签名校验、安装烟测并发布；沿用现有临时签名渠道，未公证。
- **热更与配套包**：[业务包 50995202797](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50995202797)（[v2.8.96-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96-bundle)）和 [macOS Python/MCP 配套包 50996498528](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50996498528)（[v2.8.96](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96)）成功。Windows 构建产出的 `AnY-App-2.8.96.zip` 与独立业务包 Release 哈希一致。
- **Linux 渠道**：本项目当前 Linux 发行渠道为 CLI/源码，无单独 Linux 桌面安装包；Ubuntu 产品 CI 与 CLI Docker 隔离测试均已通过。
- **官网与线上核验**：[Pages 部署 50998190378](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50998190378) 成功。部署流水线在线上完整下载并校验两个 macOS DMG、Windows 安装版/便携版、CLI 归档、热更包、MCP 和 macOS Python 包的尺寸与 SHA-256，并解压 CLI 验证版本。随后本机又独立回读 `update.json`、`cli/current.json`、`macos-update-arm64.json`、`macos-update-x86_64.json`、`macos-update.json`、`downloads/manifest.json`、`index.html`、`download.html`、`cli.html`、`support.html`、`pair-device.html`、云端隐私与条款页；完整下载并核验 CLI、热更包、MCP、macOS Python 包，且核验安装版、便携版与两个 DMG 的线上 `HEAD Content-Length`。
- **生产云后端部署与核验（2026-12-22 补齐）**：核对 Supabase 生产项目 `vyqpldzqagrcmcebrlye`，确认两份增量迁移（`20261222054335` `any_cloud_workspace_access`、`20261222054402` `any_cloud_friends_and_invites`）、对应 9 张 `any_cloud.*` 数据表以及 `public.any_cloud_workspace` / `public.any_cloud_social` RPC 已落库；使用 `--no-verify-jwt --use-api` 将 `supabase/functions/any-cloud/index.ts` 部署为 **`any-cloud` v17**（`ACTIVE`，`ezbr_sha256: 421347f52cf4ea892646993d1215ac4b1b04231d6c5fa7baef3000658d3f033d`）。线上实测 `https://vyqpldzqagrcmcebrlye.supabase.co/functions/v1/any-cloud`：`capabilities` 返回 `200` 且包含 `"workspace_access": true`（保留 `email` / `device_reauth` / `oauth` / `pairing` / `relay`）；`workspace_hosts`、`workspace_access_prepare`、`workspace_access_issue`、`social_friend_list`、`social_directed_invite_list`、`pair_workspace_hosts`（携带官网 Origin）均已打通至 Postgres RPC，无登录态或无效 token 稳定返回 `401 {"error":"signed_out"}`。

### 官网下载核验（AnY 2.8.96 / CLI 2.8.86 / ABI 6）

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.96.exe` | 158599530 | `3cc334f97a786116a8efd65c8312fd8c0e788a0326b6135c4fee3a8a2d21881b` |
| `AnY-Portable-2.8.96.exe` | 16790583 | `7c2fca4becc140c65bf7f4d5e63030953e1d4c84a39c7104ef620afb1c68230e` |
| `AnY-App-2.8.96.zip` | 2047913 | `ca5625718c8694a22406a192a5164e21c7413ae45479a3d04b5ab659508565fd` |
| `any-cli-69553e74cc760e51ab5f2e273439738d449294db.tar.gz` | 1346703 | `1e3f035cd300ad41a840fbf46e4d7f1b491b2b10fced56565f86e33918a04933` |
| `AnY-macOS-arm64.dmg` | 138991522 | `56dfc7a069d25a60e745447ec9a22d708b6685d1949debe43cf4166e987f466d` |
| `AnY-macOS-x86_64.dmg` | 145808837 | `441d6b59cd91e58e964cac2453993b86155a1a009a2921e8033e113f7a09282b` |
| `AnY-macOS-Python.zip` | 3242561 | `8eec315513d5013301ea871c9ae5a251f06466735f7389d8c2e84fed9fcc5539` |
| `AnY-MCP.zip` | 29720 | `39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f` |

<details>
<summary>GitHub Release 附件核验</summary>

[v2.8.96-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.96-win64.zip` | 16536898 | `f5c6211c5acf44376760f31a3e7c0cf53757c1f96a0a43ce8761c84325f9327d` |
| `AnY-App-2.8.96.zip` | 2047913 | `ca5625718c8694a22406a192a5164e21c7413ae45479a3d04b5ab659508565fd` |
| `AnY-Desktop-2.8.96-win64.zip` | 176810088 | `d3078728b4247e95b082f42048c85997e338a132b78283c7fabeb931b4597afd` |
| `AnY-Member-2.8.96.zip` | 628025 | `d39658d2eba24e122b66b7d5a9cfda953914b7c31bf3fc25312856ad22db4bf8` |
| `AnY-Portable-2.8.96.exe` | 16790583 | `7c2fca4becc140c65bf7f4d5e63030953e1d4c84a39c7104ef620afb1c68230e` |
| `AnY-Setup-2.8.96.exe` | 158599530 | `3cc334f97a786116a8efd65c8312fd8c0e788a0326b6135c4fee3a8a2d21881b` |

[v2.8.96-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96-macos-electron)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.96-macOS-arm64.dmg` | 138991522 | `56dfc7a069d25a60e745447ec9a22d708b6685d1949debe43cf4166e987f466d` |
| `AnY-2.8.96-macOS-arm64.zip` | 134314980 | `17450a8209ae569ac5595c75742944db2cb96fc3768f6e69d0fef0d85fba6cfd` |
| `AnY-2.8.96-macOS-x86_64.dmg` | 145808837 | `441d6b59cd91e58e964cac2453993b86155a1a009a2921e8033e113f7a09282b` |
| `AnY-2.8.96-macOS-x86_64.zip` | 141079674 | `b42f347311cb905f1d0dc1fa63aac901a6b19a4f790dcd24aa5efa675966b610` |
| `AnY-2.8.96-macOS-Python.zip` | 3242561 | `8eec315513d5013301ea871c9ae5a251f06466735f7389d8c2e84fed9fcc5539` |

[v2.8.96](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.96)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-MCP-2.8.96.zip` | 29720 | `39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f` |
| `AnY-2.8.96-macOS-Python.zip` | 3242561 | `8eec315513d5013301ea871c9ae5a251f06466735f7389d8c2e84fed9fcc5539` |

</details>

### 版本溯源说明

发布标签指向 `69553e7`；Windows 正式构建使用其后一个提交 `e70207e`。两者唯一差异是删除 `tests/test_arch_store.py` 中一个未使用 import，产品源码一致；两边产出的热更包哈希同为 `ca5625718c8694a22406a192a5164e21c7413ae45479a3d04b5ab659508565fd`。官网清单提交 `d8aee7b` 只改 9 个网站文件，不改产品源码。

### 未完成和限制

- **生产云端真实账号全链路实测待补**：生产数据库迁移与 `any-cloud` v17 已上线并通过 `capabilities` 与无态/无效 token 的 RPC 链路核验（原云端未部署阻塞已解除），但真实邮箱投递、第三方 OAuth、实体手机跨网与真实双机登录后的跨设备会话/好友定向邀请手动验收尚未执行。
- 本机没有 `deno` 与 PGlite 依赖，`tests/cloud_account_integration.mjs` 本轮未运行。
- Windows 安装包未签名，macOS 安装包未公证，MSIX 未提交 Microsoft Store；这些延续现有发布渠道，不是本轮新增回归。

## AnY 2.8.94 / CLI 2.8.84 · 桌面重连、我的设备与终端登录

桌面会先核验本机核心是否失联。设置的「我的设备」统一入口并区分「本机访问」和「账号登录设备」。下线账号设备首次须验邮箱，同一登录会话 10 分钟内可逐台确认。无浏览器的终端可用 /login 打开设备码授权或选择邮箱验证码。桌面和 CLI 都可发现同账号主机和加入外部邀请。

Windows 安装版、便携版、成员连接端、macOS 双架构桌面、CLI、热更新包和 MCP 已发布。新版运行时为 ABI 6，旧运行时需要完整安装包。Windows 未签名，macOS 安装包未公证。官网线上下载已核验字节数和 SHA-256。现场弹窗日志、真实邮箱与第三方 OAuth、手机跨网仍有待独立实测。[实测与发布记录](ACCOUNT_CONNECTION_UX_PLAN.md) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

## AnY 2.8.93 / CLI 2.8.83 · 登录、设备与访客体验修复

官网已撤下账号登录入口，配对二维码和 OAuth 回调仍可用。访客从邀请直接进入受邀会话，下线其他云设备需验证绑定邮箱，「我的设备」支持留在原页重试。Windows 安装版、便携版、成员连接端、macOS 双架构、CLI 与配套包已发布。官网实际下载文件已通过字节数和 SHA-256 校验。现场整页重连原因仍待定位，实体手机与生产 OAuth、邮件投递尚未完整实测。[实测与发布记录](ACCOUNT_CONNECTION_UX_PLAN.md) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

## 智能群聊 V3 本地开发与验证

新增 `bridge/group_semantic.py` 和 `tests/test_group_v3.py`，依赖当前工作树的 V2。房间按需启用本地中英文话题分类，可先对比已发送消息，或由用户主动查看并采纳建议。默认关闭。桌面与便携版的接收者设置、交互 CLI 的 `/semantic` 及脚本 CLI 的 `any task` 共享权限和候选过滤逻辑。详见[群聊说明](GROUP_REPLY_AND_USAGE_2026-12-17.md)和[命令说明](CLI.md)。

- Windows 工作树按模块分进程运行 16 个模块，305 项通过，含设备测试最新一次 45 项。V3 专项覆盖 24 个自编分类样例、跨话题放弃建议、权限及分工变化、重启、撤回、重复发送和缓存复用。另有 Node 交互测试以及 CLI 子进程、终端和真实 HTTP 路由测试。自编样例无法证明真实用户的选人准确率或额度收益。
- Ruff、Mypy、JS 语法、运行时 ABI 和差异空白检查通过。按本地工作树收集应用包内容，核对 10 个相关 Python 文件在应用和内嵌成员连接包中的字节，并核对聊天脚本。外部成员连接端不参与建议。未构建或安装 Windows 桌面与便携、macOS Apple 芯片和 Intel、Linux 各渠道的正式产物，未做真实账号、实体设备或线上验证。
- 同一工作区的 `7205b96` 已包含 `tests/test_devices.py` 的 V3 接口断言，单独检出 `579fdfa` 尚无相应接口，预计该用例会失败。上述通过结果仅针对含 V2/V3 的工作树。未改写这些提交，未发起发布。

## 智能群聊 V2 本地开发与验证

本地工作树包含任务接力包、定向等待、讨论替补、串行任务分支与增量复核。操作入口和限制见 [群聊设计与实现](GROUP_REPLY_AND_USAGE_2026-12-17.md) 和 [CLI 命令](CLI.md)。新增模块 `bridge/task_handoff.py`、`bridge/task_waits.py`、`bridge/task_branches.py`、`bridge/task_checks.py` 及测试 `tests/test_group_v2.py` 均属于本次源码。未改版本号，未进行正式发布，以下历史版本记录不包含本次改动。

- Windows 源码环境逐文件运行 22 个测试模块，377 项通过。覆盖群聊 V1/V2、房间存储、断线、接管、成员端、权限、文件护栏、工作目录、论道、桌面脚本、CLI 与应用包。Windows 临时目录位于仓库内时，运行 `test_workdir` 需将 `GIT_CEILING_DIRECTORIES` 指向临时目录上级，避免非仓库用例误识别父仓库。Ruff、Mypy、JavaScript 语法、运行时 ABI 和差异空白检查通过。
- 桌面与便携版使用相同的接收者设置和任务面板。脚本 CLI 有 `any task`，交互终端有 `/branch`、`/check`、`/routing`、`/takeover`。核对了当前工作树应用资源与内嵌成员连接包的模块字节。外部成员不参与自动替补，不在任务分支派发。分支只分开模型会话与输入记录，工作区和看板共享。
- 本轮仅做本地源码迭代。模型响应和断线由测试模拟，未核实所有厂商会话续接、等待标记遵循率与真实用量。核对了 Windows、macOS Apple 芯片和 Intel、Linux 的现有构建入口，未进行各平台安装包构建、安装升级、真实桌面与便携版点验或线上发布。需在后续正式发布前完成对应渠道验证。

## AnY 2.8.91 / CLI 2.8.81 · 桌面云账号登录、免配置云中继 V1、热更升级残留修复与全平台同步发布（2026-12-19）

[发布源码 5105dd1](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/5105dd1c8b6f1b4222a6d7447f49525c7d02b664) · [官网清单 1bd22b8](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/1bd22b826f5903c44c09e5cac64a284dacdfdbd9) · [云账号说明](CLOUD_ACCOUNT.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- **桌面云账号登录与 `any://` 回跳（`RUNTIME_ABI = 5`）**：新增桌面端登录按钮与 Google / Microsoft / GitHub 第三方 OAuth 授权跳转、品牌化本地回调页、个人邮箱/昵称展示以及 Windows / MSIX / macOS 协议注册（`any://` 动态运行态门禁）；同步递增 `bridge/version.py` 至 `VERSION = "2.8.91"`、`CLI_VERSION = "2.8.81"`、`RUNTIME_ABI = 5`（`API_REVISION = 3` 不变）并刷新 `packaging/runtime_abi_lock.json`。
- **AnY 云中继 V1（海外零配置公网 HTTPS 通道）**：
  - 控制面与节点上线：Supabase `vyqpldzqagrcmcebrlye` 已应用迁移 `20261219060004` / `20261219075441` 并部署 `any-cloud` v8（`relay: true`、`relay_regions: ["tw-asia-east1"]`、`consent_version: "2026-12-relay"`，向后兼容 `2026-11-test`）；GCP 台湾 `asia-east1-a` 虚拟机 `jun-gen-yan` 降配至 `e2-micro`（1 GB RAM + 1 GB swap）绑定静态 IP `35.236.133.251`，部署零依赖 Node.js 22 多路复用 WSS 中继服务（`cloud/relay/`）与 Caddy 按需 TLS（`*.35-236-133-251.sslip.io`，`/internal/allow-host` 活跃隧道门禁），实测 `https://35-236-133-251.sslip.io/healthz` 返回 `200`。
  - 多端接入与安全加固：新增零第三方依赖纯 Python 标准库 WSS 客户端（`bridge/cloud_relay.py`，支持 `HTTP/HTTPS CONNECT` 代理、SSE 流式转发与 `STREAM_RESET`），新登录用户默认自动启用 `cloud_relay`、老用户保留手动开启横幅；桌面设置页、CLI（`any network`）、交互终端（`/network`）与手机设备页（`website/pair-device.html`）全端同步；HTTPS 设备 Cookie 升级为 `__Host-any_device` 防止 `.sslip.io`/`.nip.io` 非 PSL 子域 Cookie 投毒。
- **修复应用内升级残留 `ANY_ACTIVE_BUNDLE_DIR` 导致远程扫码 404**：`bridge_boot.py` 启动激活前清除继承的 `ANY_ACTIVE_BUNDLE_DIR`、`bridge/updater.py` 三处安装包/便携版重启助手统一剥离该变量、`desktop_electron/core.cjs` 的 `coreEnvironment()` 同步删除该继承变量，避免从热更版本升级高 ABI 安装包后，静态目录指向已清理旧热更目录。
- **干净工作树本地验证**：在独立干净工作树（不含工作区未提交的群聊 V2/V3 改动）通过 37 个 JS/CJS `node --check`、`node --test cloud/relay/relay.test.mjs`（4/4）、`bundle-hot-restart.cjs`、`protocol-return.cjs`、`tests/cloud_account_integration.mjs`（5/5 E2E 套件）、`check_versions.py`、`check_runtime_abi.py`、`ruff`、`mypy bridge bridge_boot.py`（91 文件），以及 `tests/run_all.py`（879 项中本机因本地 TUN 代理延时导致 `test_ui_ux_batch1` 端口探活超时 1 项，该用例在 GitHub Actions 四平台 CI 中均通过；`test_logging_and_errors` 补齐 12 处异常处理规范后 8/8 通过）。
- **GitHub Actions 全平台构建与发布（无渠道缺口）**：
  - [产品 CI 50546248547](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50546248547)：`ubuntu-latest`、`windows-latest`、`macos-15`（Apple 芯片）首跑通过，`macos-15-intel` 重跑既有 `test_owner_lifecycle` 时序抖动后通过，四平台全绿。
  - [CLI 验证 50546256176](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50546256176)（`cli-v2.8.81`）：`ubuntu-latest`（含 Docker 隔离测试）、`windows-latest`、`macos-15`、`macos-15-intel` 全部通过。
  - [Windows 构建 50546258223](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50546258223) 与 [Windows 发布 50547389963](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50547389963)（[v2.8.91-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91-unsigned-windows)）：涵盖 Core、Electron 壳、安装版、便携版、成员连接端、MSIX 烟测（未提交商店）及 `2.8.90 → 2.8.91` 覆盖升级与数据保留实测，全部通过；沿用未签名渠道。
  - [macOS 双架构构建 50546262451](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50546262451) 与 [macOS Electron 发布 50547016339](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50547016339)（[v2.8.91-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91-macos-electron)）：`arm64`（`macos-15`）与 `x86_64`（`macos-15-intel`）双架构 DMG / ZIP 全部构建、签名校验、安装烟测并发布通过（沿用临时签名、未公证）。
  - [业务包 50546255807](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50546255807)（[v2.8.91-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91-bundle)）与 [配套包 50547022805](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50547022805)（[v2.8.91](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91)）全部发布并核对哈希一致。
- **官网与线上核验**：[Pages 部署 50547861561](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50547861561) 成功上线（含部署后双向 `sha256sum` 与 CLI 归档解压校验）。本机实测回读线上 `update.json`、`cli/current.json`、`macos-update-arm64.json`、`macos-update-x86_64.json`、`pair-device.html`、`cloud-privacy.html`、`cloud-terms.html`、`download.html`、`index.html` 与以下全部下载文件 `HEAD Content-Length` / `.sha256` 均与 GitHub Release 一致。

### 官网下载核验（全平台同步 2.8.91 / CLI 2.8.81 / ABI 5）

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.91.exe` | 158034323 | `e849bf1793753f959367df220ad0fbcee6d5b1f1953aa354067b3f0e9aab8722` |
| `AnY-Portable-2.8.91.exe` | 16382624 | `5981728183821e4a9c0067ce202f7f6c417b32250af779830ddfe4c092c7e8f3` |
| `AnY-App-2.8.91.zip` | 1743425 | `f6e8cdbf67180973f659cc411c6c53f284b3543d09fbf1a0fefec01ab4c56b47` |
| `any-cli-5105dd1c8b6f1b4222a6d7447f49525c7d02b664.tar.gz` | 1188953 | `a2f559c8bac49bbbe031d79b0d8eee24c93e5ac14bfda4faadfb5be5c0fd3fff` |
| `AnY-macOS-arm64.dmg` | 138434955 | `7c3bff72a30cc68b46dc2761017022d5bfa3e203c40f8ee3f751c90c36987ed2` |
| `AnY-macOS-x86_64.dmg` | 145206541 | `df2c9c5110a64b2ad872f02ea18caa44d797b0407ccc2e7f01b6a813b0635d50` |
| `AnY-macOS-Python.zip` | 2937832 | `20419650bb95d346ff87212e5ffc0e38730ba8ab9dda9a2ea190c3d14d374fc4` |
| `AnY-MCP.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |

<details>
<summary>GitHub Release 附件核验</summary>

[v2.8.91-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.91-win64.zip` | 16130312 | `93acbf62b6febc9b3d5c3a812f9204c4ad6450150276d800fb6d0f8d28bc8a8b` |
| `AnY-App-2.8.91.zip` | 1743425 | `f6e8cdbf67180973f659cc411c6c53f284b3543d09fbf1a0fefec01ab4c56b47` |
| `AnY-Desktop-2.8.91-win64.zip` | 176231042 | `c62ffb3d963ec8a93b3d9fc17c97191c875ea27963635c29c2f6589eeb9764e1` |
| `AnY-Member-2.8.91.zip` | 495415 | `16b4149895074b4ab60eddda7bf54652c6984509562a3cec24f6fc2458e5e700` |
| `AnY-Portable-2.8.91.exe` | 16382624 | `5981728183821e4a9c0067ce202f7f6c417b32250af779830ddfe4c092c7e8f3` |
| `AnY-Setup-2.8.91.exe` | 158034323 | `e849bf1793753f959367df220ad0fbcee6d5b1f1953aa354067b3f0e9aab8722` |
| `build-report-2.8.91.json` | 2371 | `9d75d6e2ce97c9f41d60fb20454ebec6b979995f1b5fdaba81a3482d44d1b5bb` |
| `SHA256SUMS-2.8.91.txt` | 538 | `65789557129c519d4eb76b736517d721a26a749e7893ac433266ead167ad6784` |

[v2.8.91-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91-macos-electron)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.91-macOS-arm64.dmg` | 138434955 | `7c3bff72a30cc68b46dc2761017022d5bfa3e203c40f8ee3f751c90c36987ed2` |
| `AnY-2.8.91-macOS-arm64.zip` | 133733742 | `e9ee897d55fbeeab7ba8d01022b1406a6a88328304a0e6d59ddc5d348a2cc8de` |
| `AnY-2.8.91-macOS-x86_64.dmg` | 145206541 | `df2c9c5110a64b2ad872f02ea18caa44d797b0407ccc2e7f01b6a813b0635d50` |
| `AnY-2.8.91-macOS-x86_64.zip` | 140500522 | `481f9147d6a82541c62cd8352f9da7a450c1aeb10e1eb8702f268546` |
| `AnY-2.8.91-macOS-Python.zip` | 2937832 | `20419650bb95d346ff87212e5ffc0e38730ba8ab9dda9a2ea190c3d14d374fc4` |
| `build-report-2.8.91-macOS-Electron.json` | 1121 | `d60978e5d161a557a4d4c232afbe1ec962bcbc74ae2c1a3ec4ed2d0165b70590` |
| `SHA256SUMS-2.8.91.txt` | 468 | `107b0e5d9b41a622669ff1eb28c6148363022c28858f9a6daff3af8a13929ad2` |

[v2.8.91-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91-bundle)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-App-2.8.91.zip` | 1743425 | `f6e8cdbf67180973f659cc411c6c53f284b3543d09fbf1a0fefec01ab4c56b47` |
| `AnY-App-2.8.91.zip.sha256` | 86 | `33a7ffbcec2b9b349c4e28971dff6efa344c0b61aa71779524dd8aef0304f518` |

[v2.8.91](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.91)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.91-macOS-Python.zip` | 2937832 | `20419650bb95d346ff87212e5ffc0e38730ba8ab9dda9a2ea190c3d14d374fc4` |
| `AnY-MCP-2.8.91.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `build-report-2.8.91-macOS-Python.json` | 435 | `9912caba7b122bea0d0040aa56268f4255fd00e08ead1722118c0590049de86e` |
| `SHA256SUMS-2.8.91.txt` | 283 | `7ac050edc785e8c05fa504e950c15253d6a9b76c03761b08eab2cca8e59d8fba` |

</details>

## AnY 2.8.90 / CLI 2.8.80 · 桌面重连容错、ABI 4 锁校验与全平台发布收尾（2026-12-18）

[发布源码 1bb3b07](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/1bb3b07716723b112c332955b6b7b031d705cfe2)（含重连容错与 ABI 锁 [63a4876](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/63a4876)，汇总 [2.8.89](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.89-unsigned-windows) 群聊派发与论道断点功能） · [官网清单 8bcc8c7](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/8bcc8c7bd9fcafe4ede2f71ff08ef8a7e84b6393) · [CLI 使用说明](CLI.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- **桌面端重连与心跳容错**：`desktop_electron/core.cjs` 记录已拉起子进程端口 `childPort`，将非启动期的 `identity()` 探测超时从 `750ms` 放宽至 `2500ms` 并在遇到 `TimeoutError` 时重试 1 次；`connectAttempt()` 优先探测 `childPort`，端口回退且 `childPort !== port` 时先终止并清理旧 `child` 再拉起新核心，避免误切 `8766` 后卡死 60 秒启动超时。`desktop_electron/main.cjs` 增加 `heartbeatMisses` 计数容错，连续 3 次心跳未命中才退回 `startup.html`。
- **升级至 `RUNTIME_ABI = 4` 与壳层校验**：`bridge/version.py` 递增 `VERSION = "2.8.90"`、`CLI_VERSION = "2.8.80"`、`RUNTIME_ABI = 4`（`API_REVISION = 3` 不变）；`packaging/check_runtime_abi.py` 与 `packaging/runtime_abi_lock.json` 对 `bridge_boot.py`、`roundtable.py`、`desktop_electron/core.cjs`、`main.cjs`、`preload.cjs`、`package-desktop.cjs`、`startup-fallback.html` 及 `desktop_electron/renderer/*` 做 CRLF 规范化 SHA-256 校验，确保壳层改动必须递增 `RUNTIME_ABI`（从而使旧版自动走完整安装包覆盖更新与重启）。
- **本地验证**：推前按模块逐一运行并通过 `check_versions.py`、`check_runtime_abi.py`、`node --check`、`node desktop_electron/tests/bundle-hot-restart.cjs`、`ruff check`、`mypy bridge bridge_boot.py`（90 文件）、`electron desktop_electron/tests/smoke.cjs`，以及 `test_app_bundle_build`（5/5）、`test_bundle_boot`（11 项、1 skipped）、`test_updater`（31/31）、`test_update_ui`（9/9）、`test_cli_installer_and_website`（8/8）、`test_cli_updater`（8/8）、`test_cli_account`（5/5）、`test_cli`（22/22）、`test_terminal_keyboard`（4/4）、`test_host_switch`（2/2）、`test_server_runtime`（9/9）、`test_owner_lifecycle`（12/12）、`test_macos_distribution`（1/1）、`test_members`（24/24）。
- **GitHub Actions 构建与发布**：
  - [Windows 构建 50263033153](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50263033153) 与 [Windows 发布 50264681617](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50264681617)（[v2.8.90-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.90-unsigned-windows)）均通过，涵盖 Core、Electron 壳、安装包、便携版、成员连接端、MSIX 构建与烟测（未提交商店）及从 `2.8.89` 覆盖升级与数据保留验证；沿用未签名渠道。
  - [业务包 50263029377](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50263029377)（[v2.8.90-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.90-bundle)）与 [配套包 50263976698](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50263976698)（[v2.8.90](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.90)）均通过，发布 `AnY-App-2.8.90.zip`（ABI 4）、`AnY-2.8.90-macOS-Python.zip` 与 `AnY-MCP-2.8.90.zip` 并核对字节数与 SHA-256。
  - [产品 CI 50270084117](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50270084117) 与 `aabab1c` 的 [产品 CI 50225263859](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50225263859) 中 `ubuntu-latest`、`windows-latest`、`macos-15-intel` 均通过（`1bb3b07` 上的 [CLI 验证 50265961916](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50265961916) 中 `ubuntu-latest` 含 Docker、`windows-latest` 与 `macos-15-intel` 全部通过；此前 [50263016466](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50263016466) `macos-15-intel` 首跑曾出现 `test_cli`/`test_owner_lifecycle` 时序抖动，重跑后通过）。
- **发布缺口（macOS Apple Silicon 托管机容量阻塞）**：[macOS 构建 50263041432](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50263041432)（`macos-15-intel` x86_64 已于 9m12s 通过）与备用 [macOS 构建 50265973969](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50265973969)（`macos-15-intel` x86_64 已于 7m37s 通过）中的 Apple Silicon 任务（`macos-15` 排队 21m49s、`macos-26` 排队 23m53s），以及 `CLI 验证` [50263030258](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50263030258) / [50265961916](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50265961916) 和 `CI` 中的 Apple Silicon 任务均因 GitHub 托管运行器容量排队超时取消。因此本轮暂未发布 `2.8.90` macOS 双架构 Electron DMG（`v2.8.90-macos-electron` 标签已打在 `1bb3b07`，尚无对应 Release）；官网双架构 DMG 与 `macos-update-*.json` 底座保留 `2.8.89`（ABI 3，不会误拉 ABI 4 热更包）；`AnY-2.8.90-macOS-Python.zip` 与 `any-cli`（`CLI 2.8.80`）源码归档均已同步更新至 `2.8.90`。待 Apple Silicon 托管机容量恢复后，重跑 `build-macos.yml` 并执行 `publish-macos-electron.yml` 即可补齐 `2.8.90` 双架构 DMG。
- **官网与线上核验**：[Pages 部署 50270084114](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50270084114)（含线上双向 `sha256sum` 校验）已成功上线。本机实测回读 `update.json`、`cli/current.json`、`downloads/manifest.json`、`macos-update.json`、`macos-update-arm64.json`、`macos-update-x86_64.json`、完整下载校验 `AnY-App-2.8.90.zip`、`any-cli-1bb3b07716723b112c332955b6b7b031d705cfe2.tar.gz`、`AnY-2.8.90-macOS-Python.zip`、`AnY-MCP.zip`，并结合 Pages `deploy` 实测 `sha256sum` 与本地 `HEAD` `Content-Length` 核对以下全部线上文件一致。

### 官网下载核验（两份 DMG 底座保留 2.8.89）

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.90.exe` | 157962864 | `70c5987a40c0cdb406827bd00d23d3ec0032e5a150c9e3b3c57d4fee92a43eb2` |
| `AnY-Portable-2.8.90.exe` | 16333860 | `f1029879a2ba2c45a2305081d3a9bd4a475ed03803369f4cdc0013d83ef568a2` |
| `AnY-App-2.8.90.zip` | 1711394 | `8dd36620a082a1af2084445c7649c864f3218561bd158302402404c3c11a8d07` |
| `any-cli-1bb3b07716723b112c332955b6b7b031d705cfe2.tar.gz` | 1168948 | `c95463f82dd13584e495d350f2b4600d47f58c2eae77c14e0db7e8a7dfc741f8` |
| `AnY-macOS-arm64.dmg` | 138361255 | `fdc90c6d92f60567960c726d2e6d8f1d976266328db6fdcdebc2c07b5ae54934` |
| `AnY-macOS-x86_64.dmg` | 145139352 | `a57eb61bb9c7b24974c60b18b0df5dc407cad9a04b5761a9db7798e4ba87970c` |
| `AnY-2.8.90-macOS-Python.zip` | 2905711 | `2aebac0e9f0cd8ef99f3741b7c090b7cd556c12a717118fb4e3cfd44a48f9e34` |
| `AnY-MCP.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |

<details>
<summary>GitHub Release 附件核验</summary>

[v2.8.90-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.90-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.90-win64.zip` | 16081081 | `b179aad7579a8162f28298e3741be066f211269fbbf21122d4f2ea3ffd8141d2` |
| `AnY-App-2.8.90.zip` | 1711394 | `8dd36620a082a1af2084445c7649c864f3218561bd158302402404c3c11a8d07` |
| `AnY-Desktop-2.8.90-win64.zip` | 176160008 | `7a4061fd3056eced0f0aed16299f38ee2675690fd94dfb9c815270837dcb3c78` |
| `AnY-Member-2.8.90.zip` | 482049 | `5802f85d523e523bb248020af1b5b18720f1b3b6dcbac2d5b15dcc99afe9de71` |
| `AnY-Portable-2.8.90.exe` | 16333860 | `f1029879a2ba2c45a2305081d3a9bd4a475ed03803369f4cdc0013d83ef568a2` |
| `AnY-Setup-2.8.90.exe` | 157962864 | `70c5987a40c0cdb406827bd00d23d3ec0032e5a150c9e3b3c57d4fee92a43eb2` |
| `build-report-2.8.90.json` | 2371 | `dc23fd90b53e4d062c11a73414b9e01046f1257317002c24074105d536b91568` |
| `SHA256SUMS-2.8.90.txt` | 538 | `b70ed896f01480a3dc85eb281c8752918112a36c98031de817c186693fa0fb90` |

[v2.8.90-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.90-bundle)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-App-2.8.90.zip` | 1711394 | `8dd36620a082a1af2084445c7649c864f3218561bd158302402404c3c11a8d07` |
| `AnY-App-2.8.90.zip.sha256` | 86 | `2ddfee6f3e1ca1a40a37ffe971397a111635d2a52c7c4a882422715ebab60933` |

[v2.8.90](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.90)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.90-macOS-Python.zip` | 2905711 | `2aebac0e9f0cd8ef99f3741b7c090b7cd556c12a717118fb4e3cfd44a48f9e34` |
| `AnY-MCP-2.8.90.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `build-report-2.8.90-macOS-Python.json` | 435 | `79d9098a602f3f821a8a8452b6ce7bf530b7be242814947eeaaf108a16581fe` |
| `SHA256SUMS-2.8.90.txt` | 283 | `42b3d35fba60a4af3973a50f19bafb0f17bbf9c0cce111ba1c23f8a89c002c91` |

</details>

## AnY 2.8.89 / CLI 2.8.79 · 群聊派发、停止和论道恢复（2026-12-18）

[发布源码 a905f9c](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/a905f9c93a5272420a54507f316eeef2a8fccc22) · [群聊规则](GROUP_REPLY_AND_USAGE_2026-12-17.md) · [命令行入口](CLI.md)

- 桌面、便携版、Web 与 CLI 共用房间派发逻辑。默认自由群聊，可选主答协作或严格点名。手选对象覆盖正文提及，空选仅记录。成员连接端需要明确选择。每条消息自动接力默认最多 4 次，越界邀请需确认。选人控制唤醒，消息可见性仍由权限决定。
- 摘要留到下一次派活再带入新会话。撤回或权限变化会让过期摘要失效。取消后拒收迟到结果，执行状态、结果处理与用量分开记录。上游未确认时不能断言已停扣。论道保护未完成断点，可按消息编号采用补交并只补缺席成员。
- 本地用模拟成员验证了浏览器预览、取消正文点名和空选不唤醒。按模块单独运行群聊 12 项、论道 22 项等回归。[跨平台 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50212839302) 与 [CLI 标签验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50212915152) 均通过 Windows、Linux、macOS Apple 芯片及 Intel。未用真实订阅测算节省金额，未逐台验证所有第三方客户端的上游取消行为。
- [Windows 未签名发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.89-unsigned-windows) 通过桌面窗口、旧版升级、数据保留、安装与卸载保护测试。构建报告与 GitHub 附件的大小和 SHA-256 相符，安装包 157963197 字节、便携版 16334361 字节、成员连接端 482048 字节。[macOS 双架构](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.89-macos-electron) DMG 分别为 138361255 和 145139352 字节，使用临时签名，未经 Apple 公证。[应用包](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.89-bundle) 与本地重建的 SHA-256 均为 `0aeb2b8ef45febeabdf5f63b525b5e13faa810252af09c3e9e50677a6e9449a6`。[MCP 和 macOS Python 配套包](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.89) 已发布。
- [网站清单 e24e810](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/e24e81011998422fdcb937d11ea630d8a97bf2d4) 合入主线时源码已升至 2.8.90。Pages 跳过了版本不匹配的部署，复查时官网仍为 2.8.88、CLI 2.8.78 和 macOS 桌面版 2.8.86。2.8.89 的发布依据为上述 GitHub 附件，官网升级由后续版本承接。

## AnY 2.8.88 / CLI 2.8.78 · 跨壳同数据目录复用、论道自动重试与断点恢复（2026-12-18）

[产品源码 4887ada](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/4887ada12908dbf9839f7392997b7b14cb1842a6)（含跨壳复用 [d4213b3](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/d4213b31a3c45c003ca129d092996bfcd8916d2c) 与论道重试恢复 [951d18e](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/951d18ea59a218dbf494972fa07f27a2026ce6ef)） · [官网清单 b8dce84](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/b8dce842475efff8a83be1f6418c00c269bf8746) · [CLI 使用说明](CLI.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- **跨壳同数据目录复用**：修复先启动 AnY CLI 后打开 Electron 桌面端时，因 `runtime.install` 路径或独立更新导致的客户端小版本不一致而被误拒（提示「端口上已有另一份 AnY」）的问题。`desktop_electron/core.cjs` 与 `bridge/server_runtime.py` 改为先校验 `api_revision` 与 `runtime.data`，仅在同安装来源时检查精确 `version`，共享同一 `data` 目录且协议代（`API_REVISION=3`）兼容的 CLI / Python 壳可直接挂载复用；不同 `data` 目录仍严格隔离。
- **论道 5 次自动重试与断点恢复 + 静态/文档同步**：包含 `951d18e` 的跨 Web / 桌面端 / CLI 论道自动重试与断点恢复；修复 `bridge/debate.py` 与 `bridge/terminal_modals.py` 的 3 处 `mypy` 报错，补齐 `docs/CLI.md`、`website/cli.html` 与 `website/support.html` 的 `/debate-resume` 及 60 条斜杠命令说明。`API_REVISION=3`、`RUNTIME_ABI=3` 不变。
- **本地验证**：在干净的发布工作树通过 `check_versions.py`、`check_runtime_abi.py`、`node desktop_electron/tests/bundle-hot-restart.cjs`（含 CLI 先启跨壳挂载及拒绝用例）、`mypy bridge bridge_boot.py`（89 文件）、`ruff check`、`test_cli_installer_and_website`（8/8）、`test_runtime_hardening`（17 项、1 skipped）、`test_debate`（22/22）、`test_server_runtime`（9/9），以及 `electron desktop_electron/tests/smoke.cjs`、`test_update_ui`（9/9）、`test_cli`（22/22）、`test_cli_updater`（8/8）、`test_owner_lifecycle`（12/12）与 CLI 先启核心 + `core.cjs` 挂载端到端实测。
- **GitHub Actions 构建与发布**：
  - [Windows 构建 50210222443](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50210222443) 与 [Windows 发布 50211625714](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50211625714)（[v2.8.88-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.88-unsigned-windows)）均通过，涵盖安装版、便携版、Electron 壳、核心程序、成员连接端、MSIX 构建与运行烟测（未提交商店）及从 `2.8.87` 覆盖升级与数据保留验证；沿用未签名渠道。
  - [业务包 50210207184](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50210207184)（[v2.8.88-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.88-bundle)）与 [配套包 50210858948](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50210858948)（[v2.8.88](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.88)）通过，发布 `AnY-App-2.8.88.zip`、`AnY-2.8.88-macOS-Python.zip` 与 `AnY-MCP-2.8.88.zip` 并核对字节数与 SHA-256。
  - [产品 CI 50210147196](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50210147196) 中 `ubuntu-latest` 与 `windows-latest`（843 项，3 skipped，0 失败）通过；[CLI 验证 50210220721](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50210220721)（`cli-v2.8.78`）中 `ubuntu-latest` 与 `windows-latest` 通过。`macos-15-intel` 在 `CI` 出现 1 次 `test_owner_lifecycle` 偶发失败（`test_terminal_keyboard` 通过），在 `CLI 验证` 出现 1 次 `test_terminal_keyboard` 时序断言失败。
- **发布缺口（macOS Apple Silicon 托管机容量阻塞）**：[macOS 构建 50210228538](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50210228538) 中 `build (macos-15-intel, x86_64)` 已于 5m53s 通过，但 `build (macos-15, arm64)` 与 `CLI 验证` 的 `verify (macos-15)`、`CI` 的 `check (macos-15)` 均在排队约 15 分钟后被 GitHub 托管运行器自动取消；补触发的 `macos-26` 构建 [50211982641](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50211982641) 亦持续处于排队状态。因此未发布 `2.8.88` macOS 双架构 Electron DMG，官网双架构 DMG 及 `macos-update-*.json` 的底座版本保持 `2.8.86`（仍可通过 `AnY-App-2.8.88.zip` 热更新获得核心与前端更新，macOS Electron 壳 `core.cjs` 的 CLI 先启复用修复待 Apple Silicon 恢复后发布双架构 `DMG` 生效）；`AnY-2.8.88-macOS-Python.zip` 已同步更新至 `2.8.88`（含 `server_runtime.py` 复用修复）。
- **官网与线上核验**：[Pages 部署 50212153990](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50212153990) 已将 `b8dce84` 发布上线（后续因并发分支 `1720c9c` 将 `bridge/version.py` 升至 `2.8.89` 触发了 `50212305417`，`pages.yml` 版本门禁自动跳过覆盖，保留了已发布的 `2.8.88` 线上站）。从 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测拉取 `update.json`、`cli/current.json`、`downloads/manifest.json`、`macos-update.json`、`macos-update-arm64.json`、`macos-update-x86_64.json`、`index.html`、`download.html` 及下列全部线上包并核对大小与 SHA-256 完全一致。

### 官网下载核验（两份 DMG 底座保留 2.8.86，可热更至 2.8.88 业务包）

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.88.exe` | 157932821 | `1beabe3f3a4f0883ea5291d2bd9e87088e7e1ddf197c859f977a90b68bcac998` |
| `AnY-Portable-2.8.88.exe` | 16312301 | `b9af15bf245a2bc5bdba9dd9423374d44d23094550b52a51f7a1c834c0b27d89` |
| `AnY-App-2.8.88.zip` | 1696865 | `4cd5d91cd4fb060f5d2b37dc577e2c0ee2516f92f68e940dda631c4646f5b2f3` |
| `any-cli-4887ada12908dbf9839f7392997b7b14cb1842a6.tar.gz` | 1161781 | `f9afaa6bb48496c7b7d63dc171071400c5b213d03706803f581014b4a043de4f26` |
| `AnY-macOS-arm64.dmg` | 138322596 | `333061061524417cbd4de868246d93db742ebc685a25e03e571e2944f67396ce` |
| `AnY-macOS-x86_64.dmg` | 145060864 | `1ce33bddea3111c44d2026586b1958ebd61a8283641aaaeb5de83fd8d995b547` |
| `AnY-2.8.88-macOS-Python.zip` | 2891181 | `f7d47015cece8c7b1cc4e64a14374f3ba0e0604edcc9d547a1c3f15468f3104b` |
| `AnY-MCP.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |

<details>
<summary>GitHub Release 附件核验</summary>

[v2.8.88-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.88-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.88-win64.zip` | 16059738 | `4c01ca9085d7b5341a72eebbcb23ab1d247b85061f0094770aa752ce40f3a40b` |
| `AnY-App-2.8.88.zip` | 1696865 | `4cd5d91cd4fb060f5d2b37dc577e2c0ee2516f92f68e940dda631c4646f5b2f3` |
| `AnY-Desktop-2.8.88-win64.zip` | 176128795 | `89973735bf350b6372f42c1b3c361c54dc435d773a435acfa06fec881dafa188` |
| `AnY-Member-2.8.88.zip` | 475953 | `4c637c8c173a0b4cd617635b5d7890e4c04aab944fd8f3ed4711660069aa097c` |
| `AnY-Portable-2.8.88.exe` | 16312301 | `b9af15bf245a2bc5bdba9dd9423374d44d23094550b52a51f7a1c834c0b27d89` |
| `AnY-Setup-2.8.88.exe` | 157932821 | `1beabe3f3a4f0883ea5291d2bd9e87088e7e1ddf197c859f977a90b68bcac998` |
| `build-report-2.8.88.json` | 2371 | `61eea433cc81738274b3e1219b19d2f713d95c6be0844215aeefbebb177e12df` |
| `SHA256SUMS-2.8.88.txt` | 538 | `13cc520b79bc645281333ed46405e6bc4fbda715bed2afc421a1390c015e1230` |

[v2.8.88-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.88-bundle)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-App-2.8.88.zip` | 1696865 | `4cd5d91cd4fb060f5d2b37dc577e2c0ee2516f92f68e940dda631c4646f5b2f3` |
| `AnY-App-2.8.88.zip.sha256` | 86 | `6635a3cbc2f7ffb6e9672e12fbbf066585ce2524987f274125e627f597aa0a03` |

[v2.8.88](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.88)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.88-macOS-Python.zip` | 2891181 | `f7d47015cece8c7b1cc4e64a14374f3ba0e0604edcc9d547a1c3f15468f3104b` |
| `AnY-MCP-2.8.88.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `build-report-2.8.88-macOS-Python.json` | 435 | `b746445ab53fcd10d6252465a922015ea24d8c6262cdc1341b1a161cf30c5d76` |
| `SHA256SUMS-2.8.88.txt` | 283 | `7a36d265fcc9719b1556d3d1eb1d655d86a7da90296b6af239cd401bc57b37c5` |

</details>

## AnY 2.8.87 / CLI 2.8.77 · 终端首页、论道总结和浅色主题（2026-12-17）

[产品源码 69e2d50](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/69e2d50d3a10767912d2ebdc93c01b99d7d3b6b7) · [官网清单 4071e3f](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/4071e3fa585803c21f537a3c933d139d1a4b6885) · [CLI 使用说明](CLI.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- 默认恢复 AnY 启动动画，按键跳过，输入 `/` 可直接进入命令列表。默认选中会话，输入时才展开搜索。首页负责设备、网络、设置、更新和联系人等操作，输出进入可滚动面板。聊天区移除主机地址和账号底栏。首页的 `/contact-add` 先选类型、再填显示名，保留完整命令。保存后进入会话，用 `/invite` 加空格选择联系人。
- 对带 `origin=debate-summary` 的总结显示贯穿正文的边线和结束标记，已撤回消息除外。浅色主题在渲染时处理历史记录、成员自定义色、看板、系统消息和背景。只改 CLI 交互，不改桌面与便携版的图形操作、服务端权限、API 3 或 ABI 3。Linux 沿用 CLI 与源码渠道。
- 本地逐文件验证 CLI 22 项、键盘 4 项、账号 5 项、主机切换 2 项、更新器 8 项、安装器及官网 8 项、成员端 23 项、macOS 分发 1 项及三组 UI 用例。备用端口发现测试在复用旧用户目录时一次超时，全新隔离目录及预加载后该文件各 12 项通过。未调整端口逻辑。未操作真实云账号和设备，未在每种终端和输入法实机验证。
- 逐个比对业务包、macOS Python、候选 CLI 的 9 个终端模块与源码。解包后用 Textual 验证 60×18、80×24、109×25、110×26、145×34 五档布局和联系人、看板、账号及草稿流程。另检查浅色主题实际输出、聊天记录与论道总结首尾。
- [产品 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50013314237) 的 Windows、Ubuntu 和 Intel Mac 各 835 项，跳过 3 项，失败模块 0。[CLI 验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50013314032) 上述三平台通过。旧版 2.8.76 的更新器在 Windows 独立临时目录读取线上清单、下载、校验、安装并切换到 2.8.77，原安装目录保留，`any --help` 和新版本再次检查均通过。
- [Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50013316393) 和 [Windows 发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50014617867) 通过，包含核心程序、Electron 壳、便携版、成员连接端、安装卸载、从 2.8.86 覆盖升级及数据保留。沿用未签名下载渠道。MSIX 只构建测试，未提交应用商店。
- **发布缺口**　[macOS 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50013324723) 的 Intel 版通过，Apple 芯片托管机器容量不足，未能分配到运行器。重试 macOS 15，并通过 [macOS 26 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50014625686) 及 [macOS 26 CLI 验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50014633476) 验证备用运行环境，Apple 芯片任务同样因容量限制取消。CLI 的 Apple 芯片安装、交互、完整回归和 macOS arm64 的 DMG 安装、运行尚未完成。未单独发布 Intel 桌面包。下载页与两份更新清单保留 2.8.86 版 DMG。两个架构的 CLI 共用 2.8.77 归档，macOS Python 配套包为 2.8.87。
- 恢复后在同一产品提交上补齐 CLI、CI 和 Apple 芯片构建。使用两种架构都通过的构建编号和 `v2.8.87-macos-electron` 标签运行 `publish-macos-electron.yml`。核对七份附件，更新 `website/update.json`、下载及支持页，确认 Pages 重新部署，再核对双架构更新清单和下载哈希。
- [业务包](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50013373780) 与 [macOS Python 及 MCP](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50014410056) 已发布。三个 GitHub Release 的 14 份附件逐个回读核对大小和 SHA-256。[Pages 部署及验收](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/50016858973) 成功。另从官网回读首页、下载页、CLI 文档、支持页、更新清单和下列 8 份文件，核对 CLI 归档与本地按标签生成的文件一致，其余各包与 Release 哈希一致。

### 官网下载核验（两份 DMG 为 2.8.86）

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.87.exe` | 157909385 | `7ea65d96360692729b88bec2b589272f9c3741e0bd0fbee8b60d4affbb42a19f` |
| `AnY-Portable-2.8.87.exe` | 16296401 | `6c6c310158840d77f4d2442051d0e4a1e3f583cf2d46732c0a0eb6435a7bc9f8` |
| `AnY-App-2.8.87.zip` | 1685868 | `6e731d4c58efc9550c9eb0acace99b767e882754568ff0e1a210eb6b1e0f171a` |
| `any-cli-69e2d50d3a10767912d2ebdc93c01b99d7d3b6b7.tar.gz` | 1155578 | `c8324586e12940de184fc44acfcc569e4437f6be9fdbdc54a6830d5599d91fb3` |
| `AnY-macOS-arm64.dmg` | 138322596 | `333061061524417cbd4de868246d93db742ebc685a25e03e571e2944f67396ce` |
| `AnY-macOS-x86_64.dmg` | 145060864 | `1ce33bddea3111c44d2026586b1958ebd61a8283641aaaeb5de83fd8d995b547` |
| `AnY-2.8.87-macOS-Python.zip` | 2880175 | `1682bc7d3f09dd5fa22f6748ceac219738841896ae315153951d90fb97257339` |
| `AnY-MCP.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |

<details>
<summary>GitHub Release 附件核验</summary>

[v2.8.87-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.87-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.87-win64.zip` | 16043601 | `d4c45507d9307b887c34c893951d8edb0eca5f28b093e7f0f3f6134d84a66826` |
| `AnY-App-2.8.87.zip` | 1685868 | `6e731d4c58efc9550c9eb0acace99b767e882754568ff0e1a210eb6b1e0f171a` |
| `AnY-Desktop-2.8.87-win64.zip` | 176105225 | `0239e615ab6b5781eee8c6bfbd6e5acc552eca24353ac0113e4dd967cf09439c` |
| `AnY-Member-2.8.87.zip` | 471206 | `765abe156ca52ed98b6174077f71e47ed9c5837cbefa8b54018aba9b8b06fef6` |
| `AnY-Portable-2.8.87.exe` | 16296401 | `6c6c310158840d77f4d2442051d0e4a1e3f583cf2d46732c0a0eb6435a7bc9f8` |
| `AnY-Setup-2.8.87.exe` | 157909385 | `7ea65d96360692729b88bec2b589272f9c3741e0bd0fbee8b60d4affbb42a19f` |
| `build-report-2.8.87.json` | 2371 | `e868ca36620e4860d99d36d1f388d96dda16ed18d4109b10de49aec5ebb67281` |
| `SHA256SUMS-2.8.87.txt` | 538 | `64a789b7a35adf03b601c400bce54e04821450f43d7fb98040776af70b500105` |

[v2.8.87-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.87-bundle)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-App-2.8.87.zip` | 1685868 | `6e731d4c58efc9550c9eb0acace99b767e882754568ff0e1a210eb6b1e0f171a` |
| `AnY-App-2.8.87.zip.sha256` | 86 | `e390e756b1fe3d1950f12b4e56ac9b8f965ef2e4b5893755371aba52d27d5a7e` |

[v2.8.87](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.87)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.87-macOS-Python.zip` | 2880175 | `1682bc7d3f09dd5fa22f6748ceac219738841896ae315153951d90fb97257339` |
| `AnY-MCP-2.8.87.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `build-report-2.8.87-macOS-Python.json` | 435 | `954a639d11ca5684d7a905c0b95958aa8531873ac3576c4c36c13c85b6e2c1c7` |
| `SHA256SUMS-2.8.87.txt` | 283 | `4f6b4263bfead61d200c814de27a7ac8c900c2e79a40f892f780f076d93fd6b3` |

</details>

## AnY 2.8.86 / CLI 2.8.76 · 终端键盘交互重设计（2026-12-17）

[产品源码 dd41bef](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/dd41bef94c8b076dc75f8049872ce82c8d7b2c05) · [官网清单 617095f](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/617095fb0efa8ad88862ccf0fd077b1e79aea63d) · [CLI 使用说明](CLI.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- 首页直接输入关键字或 `/`，方向键选中，Enter 打开。Alt+A 归档，Alt+X 删除。启动动画改为 `ANY_SPLASH=1` 开启。会话里 Tab 切换看板，有候选时补全，弹窗内切换控件。110 列起并排显示。F5 或 `/board settings` 自选栏目，存放于本机 CLI 目录的 `board.json`，审批信息始终显示。F9 展开论道。消息标题、正文和成员信息增加留白。字体与物理行高沿用用户的终端设置。
- F4 将账号概览、主机授权和云登录分开。已登录时用左右键切换，设备列表隐藏完整 ID，Enter 查看详情，撤权确认默认选取消。未更改服务端权限、API 3 或运行时 ABI 3。桌面和便携版沿用图形界面，Linux 沿用 CLI 和源码入口。
- 首个候选 2.8.85 / CLI 2.8.75 因看板配置读取的异常处理检查未通过，未切换正式下载。修正版区分首次使用和文件异常，配置损坏时保留原文件并记录警告。
- [产品 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49972693583) 在 Windows、Ubuntu、macOS arm64 和 x86_64 各 833 项，跳过 3，失败模块 0。[CLI 安装与交互验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49972693840) 四平台通过。逐文件回归包含 CLI 主测试、账号、主机切换、更新器、安装器、成员端和键盘测试。解包候选 CLI 核对 9 个终端模块与业务包一致，Textual 模拟会话通过 60×18、80×24、109×25、110×26、145×34 五档尺寸。未使用真实云账号执行撤权，未逐个测试终端模拟器和中文输入法。
- 本机原用户环境下，端口发现测试首次加载 Agent 注册表耗时 4.58 秒，超过 1 秒探测时限。预加载和隔离 Windows 用户目录分别复测该文件均 12/12 通过。保留此冷启动风险，未改端口探测逻辑。截图中的 WinError 267 未独立复现。
- [Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49972695471) 和 [Windows 发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49973732722) 通过，含核心、Electron 壳、便携版、成员连接端、安装卸载、从 2.8.84 覆盖升级及数据保留。沿用未签名下载渠道。MSIX 仅构建和运行测试，未提交应用商店。[双架构 macOS 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49972701200) 验证 DMG 挂载、安装及窗口启动退出，[macOS 发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49973602533) 通过，使用临时签名，未获 Apple 公证。
- [业务包](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49972693951) 与 [macOS Python 及 MCP](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49973430573) 已发布。四个 GitHub Release 的 21 份附件逐个回读核对大小和 SHA-256。[Pages 部署及验收](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49974369555) 成功。另从官网回读首页、下载页、CLI 文档、支持页、更新清单和下列 8 份文件，核对 CLI 归档与本地按标签生成的文件一致，其余各包与 Release 哈希一致。

### 官网下载核验

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.86.exe` | 157906424 | `b926a3a65c7a7ca4fbdc047707c1061e363a5c2fae83cef5a17bf072a9547cbb` |
| `AnY-Portable-2.8.86.exe` | 16290786 | `2edfa1037c04fcf4f1d44d8bdf75fd9ea8ac525fd931dd958f6dd5433b5c2580` |
| `AnY-App-2.8.86.zip` | 1680164 | `2bea018a1f12c5b3c1905e6a88ea5143308258e093b26aa7177c95b4ec24da01` |
| `any-cli-dd41bef94c8b076dc75f8049872ce82c8d7b2c05.tar.gz` | 1152843 | `b9d9caebdd8fd6543fdc2bae15bf14c4ecfa2854295fcc635e1acecbaca4b5c9` |
| `AnY-macOS-arm64.dmg` | 138322596 | `333061061524417cbd4de868246d93db742ebc685a25e03e571e2944f67396ce` |
| `AnY-macOS-x86_64.dmg` | 145060864 | `1ce33bddea3111c44d2026586b1958ebd61a8283641aaaeb5de83fd8d995b547` |
| `AnY-2.8.86-macOS-Python.zip` | 2874478 | `a88817964f1736889b0c6436f0f4b3bf4e0c2e2b9d8e0ea7c9a9203b9dcc1e35` |
| `AnY-MCP.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |

<details>
<summary>GitHub Release 附件核验</summary>

[v2.8.86-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.86-unsigned-windows)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.86-win64.zip` | 16038683 | `591e726d4c858db80c94c20965a2db5088272ab9917c632bdee89be69bede7e2` |
| `AnY-App-2.8.86.zip` | 1680164 | `2bea018a1f12c5b3c1905e6a88ea5143308258e093b26aa7177c95b4ec24da01` |
| `AnY-Desktop-2.8.86-win64.zip` | 176102054 | `1ed7f68975e2c318364552c91f68064e04007f2e1351375ca4b9fb1e060f82a9` |
| `AnY-Member-2.8.86.zip` | 468315 | `89351ca4bc5159d26e10e56e77990fce749479886687376a2900d669d1a6f6ff` |
| `AnY-Portable-2.8.86.exe` | 16290786 | `2edfa1037c04fcf4f1d44d8bdf75fd9ea8ac525fd931dd958f6dd5433b5c2580` |
| `AnY-Setup-2.8.86.exe` | 157906424 | `b926a3a65c7a7ca4fbdc047707c1061e363a5c2fae83cef5a17bf072a9547cbb` |
| `build-report-2.8.86.json` | 2371 | `ba0ddcc114ef04672ae6097ea1b75b00a348bf2e5ee69b3959becebb24e5a437` |
| `SHA256SUMS-2.8.86.txt` | 538 | `636629580c5fc6790f6e8f4fb63bd502465f45bbeb14365fc1a541775b470449` |

[v2.8.86-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.86-bundle)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-App-2.8.86.zip` | 1680164 | `2bea018a1f12c5b3c1905e6a88ea5143308258e093b26aa7177c95b4ec24da01` |
| `AnY-App-2.8.86.zip.sha256` | 86 | `f0f634a42818986143caeae0f75b47db72be348be1a3a64a441e3c795d393ec2` |

[v2.8.86-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.86-macos-electron)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.86-macOS-arm64.dmg` | 138322596 | `333061061524417cbd4de868246d93db742ebc685a25e03e571e2944f67396ce` |
| `AnY-2.8.86-macOS-arm64.zip` | 133603798 | `fd491d55a95713a070aaf1024834675b7abf82ccfafcdecd7358e67370e6ee69` |
| `AnY-2.8.86-macOS-Python.zip` | 2874478 | `a88817964f1736889b0c6436f0f4b3bf4e0c2e2b9d8e0ea7c9a9203b9dcc1e35` |
| `AnY-2.8.86-macOS-x86_64.dmg` | 145060864 | `1ce33bddea3111c44d2026586b1958ebd61a8283641aaaeb5de83fd8d995b547` |
| `AnY-2.8.86-macOS-x86_64.zip` | 140370519 | `a9b5de39cc69470bbb2299a491fe1f8b2f682d50b9e7228be67aa242c4a4e0df` |
| `build-report-2.8.86-macOS-Electron.json` | 1121 | `42fa89f53626fd4a70f6ca1d75293332e291c74e2396dca4ef580ce2fe85dd94` |
| `SHA256SUMS-2.8.86.txt` | 468 | `a4903dcd9ff7303402e6bce78d7d13174dbadd8b538c5d8f375a32d4533faa9d` |

[v2.8.86](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.86)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.86-macOS-Python.zip` | 2874478 | `a88817964f1736889b0c6436f0f4b3bf4e0c2e2b9d8e0ea7c9a9203b9dcc1e35` |
| `AnY-MCP-2.8.86.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `build-report-2.8.86-macOS-Python.json` | 435 | `93daa85995548caf6f7d6d853c6e07ee13d36757652eb1b91709bcce80ded418` |
| `SHA256SUMS-2.8.86.txt` | 283 | `d58c325cba6b5611d95ecf8b22feb3e6e1d5591d8c08eb673a02ac5f2493e561` |

</details>

## AnY 2.8.84 / CLI 2.8.74 · 阶段三（2026-12-16）

[产品源码 73916ed](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/73916ed) · [官网清单 f2521a0](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/f2521a0) · [逐里程碑文件、验证命令和附件校验表](ARCHITECTURE_PHASE3_2026-12-16.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- 依次完成 847c644 关服和引导下载修复、d351e6b 收敛 Electron、28b891f 后端拆分、879b1c0 单房 SQLite 和 73916ed SSE 与原生模块。API 3 不变，桌面壳和运行时 ABI 升至 3。旧底座需完整升级。更新沿用 HTTPS 与 SHA-256，FileGuard 默认 fail-open。
- 先退出使用同一数据目录的所有客户端并备份整个目录。首次打开旧会话会迁移数据，原 meeting.json、log.jsonl 和 recalled.json 保留，旧版不会读到后续写入。需要回退请从新版本导出，解压到空目录复核。已实测旧版创建、三个解包版本依次打开及旧版读回。不要交替写同一目录。
- 五轮本地完整门禁依次为 854、820、820、827、831 项，含 6、5、5、5、5 项跳过，最终每轮 0 失败模块、0 ResourceWarning。M3 修复了 test_rt 掩盖退出码的问题，用修正后的测试回测前三个版本各 15/15。[产品 CI 49741213273](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741213273) 在 Ubuntu、Windows 与 Intel Mac 各 831 项，跳过 3，失败 0。[CLI 验证 49741214694](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741214694) 同三平台均通过。
- [Windows 构建 49741214571](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741214571) 通过安装、卸载保留数据和 MSIX 运行测试，[Windows 发布 49742804248](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49742804248) 通过 2.8.83 到 2.8.84 覆盖升级，沿用未签名预发布渠道。MSIX 保存在 [Actions 构建附件](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741214571/artifacts/16973221940)，未提交商店。[业务包 49741215240](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741215240) 和 [macOS Python 与 MCP 49742132413](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49742132413) 发布成功。14 份 Release 附件均回下载并通过大小与 SHA-256 校验。
- [macOS 桌面构建 49741218896](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741218896) 的 Intel DMG 校验、挂载安装、原生窗口和退出通过。[Intel 构建附件](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49741218896/artifacts/16972838698)。GitHub 注明 ARM64 托管运行器容量不足。macos-26 的桌面构建和 macos-15 的产品 CI、CLI 验证均多次等待分配后取消，未执行任何步骤。这三条工作流整体为失败。未发布 2.8.84 双架构 DMG，官网保留 2.8.77，macOS Python 版已更新。运行器恢复后应以 v2.8.84-macos-electron 标签重跑 build-macos.yml，待双架构均通过再运行 publish-macos-electron.yml 并更新官网。
- [Pages 49743328568](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49743328568) 已部署并实测线上更新清单、Windows 安装与便携、业务包、CLI、MCP、macOS Python 及保留的两种 DMG。八个下载文件均通过大小和 SHA-256 核验。CLI 对应 73916ed6ac4225961ad8380521690297e44e7d0e，线上 SHA-256 与云机 git archive 一致。
- 云机直接读取 Actions 附件存储及官网域名受网络限制。构建结果依据 GitHub Actions 日志和 Release 下载实测。未使用实体手机、真实模型账号或 Apple Silicon 真机。

## AnY 2.8.83 / CLI 2.8.73 · 热更激活、缓存清理与底座 ABI 2 升级（2026-12-16）

[最终产品源码 d18c420](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/d18c420a990923ee1dd549d2cac8141f991f8519) · [官网发布 09d18d8](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/09d18d8) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- 修复热更新与热启动未能完整覆盖更新内容的根因：`roundtable.py` 在子命令（`detached-job`、`mcp-stdio`、`hook-codex`、`member`、`member-ui`、`install`、`join`、`doctor`、`agents`）分派前即调用 `bridge_boot.activate_bundle(..., track_pending=False)`；`bridge_boot.py` 与 `desktop_electron/core.cjs` 增加热更包版本必须严格高于底座版本的校验，防止全量安装包升级后被旧 `state.json` 反向覆盖；`desktop_electron/main.cjs` 为 `any-desktop://app` 静态/HTML 响应强制设置 `Cache-Control: no-store`，并在热重启与 `activeAssets()` 切换前清理 `session` HTTP 缓存与 V8 Code Cache；`core.cjs` 修复外部核心热重启等待提前跳出问题；`bridge/updater.py` 与 `static/update.js` 修复便携 Electron 壳双拉起与快速关停状态误报问题。
- 因改动涉及冻结启动器（`roundtable.py`、`bridge_boot.py`）和 Electron 壳（`main.cjs`、`core.cjs`），本轮将 `RUNTIME_ABI` 由 `1` 升至 `2`（`API_REVISION` 保持 `3`），确保老版本桌面端通过完整安装包升级。

### 验收与发布

- 本机同步至 `origin/main`（`e18d59e -> d18c420`）后通过：`check_versions.py`、`check_runtime_abi.py`、`node desktop_electron/tests/bundle-hot-restart.cjs`、`electron desktop_electron/tests/smoke.cjs`、`mypy bridge bridge_boot.py`（67 文件）、`ruff check`，以及分模块单进程 Python 单测 `test_bundle_boot`（11 项，1 skipped）、`test_updater`（31/31）、`test_update_ui`（9/9）、`test_app_bundle_build`（4/4）、`test_desktop_shell`（37/37）、`test_runtime_hardening`（16 项，1 skipped）、`test_cli_updater`（8/8）、`test_cli`（22/22）、`test_cli_installer_and_website`（8/8）。
- [Windows 构建 49718285926](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49718285926) 与 [发布校验 49719481025](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49719481025) 均通过（含 `2.8.82 -> 2.8.83` 覆盖升级与数据保留检查），发布未签名通道 [v2.8.83-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.83-unsigned-windows)。
- [业务包 49718285382](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49718285382)（[v2.8.83-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.83-bundle)）与 [配套包 49718960632](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49718960632)（[v2.8.83](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.83)）均通过，字节数及 SHA-256 逐一核对一致。
- [CI 49718255388](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49718255388) 中 `ubuntu-latest` 与 `macos-15-intel` 通过；`windows-latest` 跑过 70 个测试模块中其余全部（831 项，3 skipped），仅 `test_cli.py` 在 Runner 上触发 120s 超时（已在本机单跑 `22/22` 通过，且 [CLI 发布校验 49718284439](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49718284439) 的 `windows-latest`、`ubuntu-latest`、`macos-15-intel` 均通过）。
- macOS 阻塞说明：`build-macos.yml` 中 `macos-15-intel (x86_64)` 在 [49718291013](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49718291013) 与 [49719875419](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49719875419) 均通过，[arm64 交叉构建 49720475792](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49720475792)（pywebview 备用形态）也已通过；但 GitHub 托管 `macos-15` 与 `macos-26` Apple Silicon 原生运行器持续排队/被系统取消（影响 `build-macos.yml`、`release-cli.yml` 与 `CI` 的 `arm64` 作业），未执行原生 arm64 Electron 验证，故本次未发布 2.8.83 双架构 DMG，官网 macOS 桌面 DMG 仍保留未经公证的 `2.8.77`（macOS Python 源码包已同步发布 `2.8.83`）。待 Apple Silicon 容量恢复后需补跑同一 `d18c420` 源码的双架构 DMG 构建与验收。
- [Pages 49721474287](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49721474287) 已部署成功，并由本机直接请求 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 核对 `update.json`、`cli/current.json`、`macos-update-*.json`、HTML 页面及下载包大小与 SHA-256。

### 发行文件

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.83-win64.zip` | 15921635 | `98304a3a4103660775fe318d31e0ffe9e681b13ba94679f6bc92ff4da0da861f` |
| `AnY-App-2.8.83.zip` | 1584116 | `435d077c1734ea61d592bd1613cba28588c05e5037f352f155f045919b6b4309` |
| `AnY-Desktop-2.8.83-win64.zip` | 175920310 | `bba83d9817932a23775f4615160c57a6e27d29b2263d4ce5ac4bc6bd4c8ec75e` |
| `AnY-Member-2.8.83.zip` | 432054 | `64c86979f24841c1addc2f4697467e8fc0d3464ad10f9d3e1c491dd47a877405` |
| `AnY-Portable-2.8.83.exe` | 16172896 | `92b39f6c9613f48fd2c4b42a55a14cf4a9a7924ebc7c30208e596c2132d5d43f` |
| `AnY-Setup-2.8.83.exe` | 157751428 | `bc58b03242be2417c04d806d5563036d3b33d5f3c413493a7c1ce124fd9b7b9e` |
| `AnY-2.8.83-macOS-Python.zip` | 2788086 | `0dc2cf06307ffb34027daf28e49357f0f7ebf8ce6ca8869ce8329563a0feb0e5` |
| `AnY-MCP-2.8.83.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `any-cli-d18c420a990923ee1dd549d2cac8141f991f8519.tar.gz` | 1119355 | `366f6dad67427f5346ad79e5b9a2790c08c83a5666751bbfa5cc14b2e0fb8bd3` |

## AnY 2.8.82 / CLI 2.8.72 · 架构加固与发布（2026-12-16）

[最终产品源码 5c4955b](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/5c4955b6a97bcde57798930a63b9a99f44b6490b) · [第一阶段按文件记录](ARCHITECTURE_PHASE1_2026-12-15.md) · [第二、三阶段及发布前复核](ARCHITECTURE_PHASE2_3_2026-12-15.md) · [下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

- 上一正式版为 2.8.80 / 2.8.70。中间版本 2.8.81 / 2.8.71 的公开附件未覆盖。最终 Windows、CLI、业务包、MCP、成员端、macOS Python 及 Mac 桌面构建标签都指向 5c4955b。安装器与冻结启动器的改动需完整安装，已有桌面壳仅更新业务包时不会获得全部加固。
- 后台任务写入和回收、房间锁与请求引用、按仓库快照锁、AppContext 隔离、进程树和原子保存已调整。后台回复及步骤按任务 ID 去重，附件、白板等副作用仍无跨文件事务。长轮询达到 48 个等待名额后检查一次并返回，常规请求保留容量。页面 CSP 与动态弹窗已复测。
- API 3、ABI 1、HTTPS + SHA-256 与文件护栏默认 fail-open 保持。未迁移原有 `data/`。SQLite WAL 和 SSE 仅在临时数据上评估，保留文件与轮询。正式桌面发行用 Electron，保留仍有构建依赖的历史入口。拆分历史索引、HTTP 传输、终端过滤器和部分 DOM 渲染，保留其余经典脚本加载顺序。

### 验收与发布

- Linux x86_64 两轮 `python tests/run_all.py` 按 70 个文件独立运行，每轮共 849 项，4 项跳过，无失败或 ResourceWarning。另行启用 Docker 客体测试通过，剩余 3 项限 Windows。Ruff、mypy（Linux / win32 / darwin）、JS 语法、热启动、ABI、版本和发布清单检查通过。Chromium 和 Linux Electron 45.5.0 在临时配置下实测消息、邀请、配对、附件预览和错误弹窗。未连接实体手机和付费模型，未实测 Linux arm64 或 musl。
- [产品 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49703336213) 中 Windows 共 849 项、3 项跳过，Ubuntu 849 项、4 项跳过，均无失败。Intel Mac 首轮发现测试问题，后续只改测试的 [bd16c6d](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/bd16c6d98afc8b104b409e397358d5df580ca1b1) 分平台验证日志目录和错误提示，实测心跳与过期逻辑，改用无需反向 DNS 的本地监听器。[复跑 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49704852815) 以及[官网提交的 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49705165215) 中 Windows、Ubuntu、Intel macOS 均通过。Intel Mac 共 849 项，845 项通过、4 项跳过，未再出现上述失败。
- [Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49703335508) 与 [发布校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49704812853) 均通过。核心、Electron 启动与恢复、2.8.80 原目录升级、安装卸载保护、数据保留和便携版均核对。MSIX 通过构建校验，未提交商店。沿用[未签名 Windows 渠道](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.82-unsigned-windows)，未验证签名版升级。
- [业务包](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.82-bundle) 和 [MCP 与 macOS Python 配套包](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.82) 重新下载后与本地构建逐字节一致。Windows 8 个附件和配套 4 个附件均按 GitHub 元数据核对字节数与 SHA-256。Windows、业务包和 Python 包中的成员端 ZIP 逐字节一致，内含 83 项。解包后验证 MCP initialize、ping、tools/list 及成员端帮助。Linux 托管 Python 全新安装通过，用标签导出的 CLI 与解压后的 Python 核心实测状态、设置双向读写、恢复原值和退出。
- [CLI 发布验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49703349240) 的 Windows、Ubuntu、Intel macOS 通过。[macOS 26](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49703341873) 与 [macOS 15](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49704107502) 两轮中的 Intel 作业均通过 DMG 校验、挂载安装与 Electron 窗口验证。[交叉构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49704103914) 在 Intel 上验证了备用 arm64 包架构、签名结构、挂载与校验和。备用包使用 pywebview，不能代替原生 Electron 启动验证。macOS 26 和 15 的 Apple 芯片原生构建、产品提交的 arm64 CI 与 CLI 作业都未获 GitHub 托管运行器，由 GitHub 自动取消，未执行原生验收。未发布 2.8.82 双架构 Electron 安装包。两款 DMG 仍为未经 Apple 公证的 2.8.77，业务包可更新至 2.8.82。后续需在容量恢复后重跑同一源码标签的双架构构建和 CLI、CI 验证，均通过后再更新官网 Mac 安装包。
- [官网 2d12c40](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/2d12c404da2da2f152f0334c548cf9c185d20a47) 已由 [Pages 49705165056](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49705165056/job/153112311030) 发布。部署作业实际请求了官网、下载页、更新清单和 8 个官网下载文件。Windows 安装包、便携版、CLI、业务包、MCP、macOS Python 和两份旧版 DMG 的字节数与 SHA-256 通过。CLI 归档与本地按标签导出的 SHA-256 相同。云工作区不能直接访问 Pages 域名，线上回读使用 GitHub 托管运行器。Latest 已指向 `v2.8.82-unsigned-windows`。

### 发行文件

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.82-win64.zip` | 15919932 | `61f0499fcd631a253bb7b05eec674fa0d02b96fbd75f57b09bf00919f6121834` |
| `AnY-App-2.8.82.zip` | 1583850 | `033c6f9fe80f8eb419aee4ced42bc47ea961231a5ae8a4cf98d8d836ee32e291` |
| `AnY-Desktop-2.8.82-win64.zip` | 175918574 | `dc1090971075f665c0fc365b8d6a46cecaa6f3059e09b2d9723cd9c813911947` |
| `AnY-Member-2.8.82.zip` | 431976 | `8c144b55c2afd8c0df902d76111a1d6704f012c7a841be78eeb33a601c4da6fc` |
| `AnY-Portable-2.8.82.exe` | 16170627 | `591578bc8dd75a221e1b86a4076378f00a16dece1fb57fe712c87aa34dce793c` |
| `AnY-Setup-2.8.82.exe` | 157748743 | `6b2f8349a68dbe7707fca4c4570d0298896eda86f07a4f16046dc18b07eefaa3` |
| `AnY-2.8.82-macOS-Python.zip` | 2787158 | `ebb80f20da5f84502cd2f4bb311d051fd7f8f0272f40b0e0ae103a392422292c` |
| `AnY-MCP-2.8.82.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `any-cli-5c4955b6a97bcde57798930a63b9a99f44b6490b.tar.gz` | 1118194 | `2ef3ad0f4222511a6f343baba846badfa0aedbecde7ece269695661e523662bd` |
| `AnY-2.8.77-macOS-arm64.dmg` | 138042956 | `f25ef0f1f35b24f066c19afb333cc22c46d896f7b139021fac7338e7bfb75c8f` |
| `AnY-2.8.77-macOS-x86_64.dmg` | 144820650 | `208f374d315b4c38c1de96cd29f8963b2db2df3e836e545b2fa6195ebc2dcab3` |

## 团队协作与桌面自动回复调研（2026-12-15）

- [团队协作与研究组设计](AnY-团队协作与研究组设计-2026-12-15.md) 保留云端讨论原稿。文中的成熟度为主观估计，最后一段描述原稿写作时的状态。
- [桌面自动回复可行性与验证](DESKTOP_AUTO_REPLY_2026-12-15.md) 对照 12 项桌面预设。Windows 上使用真实 Codex App Server 和本地模拟模型，已完成 AnY 房间两轮点名与回帖。尚未验证真实桌面窗口和在线模型。此次仅整理文档，无客户端版本变更。

## AnY 2.8.80 / CLI 2.8.70 · 修复设置页与 Antigravity 桌面自动接听（2026-12-14）

[源码 8b2f2e0](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/8b2f2e02795b7bc73c449b5c0f6ce158507bef40) · [接入步骤](../website/mcp-setup.md) · [Antigravity MCP Apps](https://antigravity.google/docs/mcp-apps/) · [下载与更新](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

### 桌面接入

- 要直接接收 @，本机安装并登录 agy 后将 `@antigravity` 加入目标会话。原有本机 CLI 路由保持不变。
- 要让 Antigravity App 处理讨论，在「桌面 / MCP → 配置独立桌面成员」中写入配置，邀请 `@antigravity_desktop`。若已有 ai-bridge 条目，需确认备份并替换对应连接。原 CLI 密钥和会话仍保留。打开或刷新 App 的 MCP 后，在会话侧栏打开「AnY 自动接听」。每次侧栏加载后自动接听，无需手动输入待命命令。
- 侧栏依赖 App 2.34+ 的 MCP Apps 及消息能力。每个新任务仅通知一次，向当前项目的新对话发送任务编号，模型通过 `desktop_task` 获取有权读取的任务、用 `reply_task` 提交结果。模型调用可能消耗额度。侧栏按讨论权限领取，未开启干活。点击停止可断开，直接关闭宿主可能要等心跳过期。旧版、IDE 和仅提供普通 MCP 的软件不能靠握手唤醒模型，仍可用 CLI 或原来的待命入口。
- 设置页移除装饰加号，给关闭按钮留出独立间距，底部操作栏遮挡已修正。切换接入方式会确认是否放弃未保存内容。发现列表与 CLI 区分 MCP 最近通信与待命心跳，单靠写入配置或握手不会声称正在接听。

### 本地验收

- Edge 在 1280、768、390、320 px 无横向溢出，标题前置伪元素为空，宽屏关闭按钮底部离切换栏 18 px。隔离配置覆盖新写入、已有 ai-bridge 迁移、原 CLI 身份保留、握手未接听、接听中、触发一条独立消息、回传和停止。
- 测试使用真实 AnY HTTP 服务、真实侧栏页面和模拟 Antigravity 宿主。另用 Node 验证缺少消息能力、其他宿主、拒收、重复任务、主动停止。使用发布包内 Python 核心与 MCP zipapp 跑通中文任务、并发 ping、回复和断开。未修改个人 MCP 配置，未调用付费模型。仍需真实 Antigravity App 验收侧栏加载、新建对话和模型按要求回传，实体手机未复测。
- Python 各模块单独执行。设置 18、待命与 stdio 9、权限 31、MCP 与护栏 19、适配器 16、发现 12、执行端接管 15、前端运行 41、简化界面 3、Harness 界面 9、CLI 22、安装与官网 8、macOS 分发 1 项均通过。mypy 64 个文件、Ruff、运行时 ABI 与 Electron 热重启检查通过。

### 发布与验证

源码的四个版本标签 `v2.8.80`、`v2.8.80-bundle`、`v2.8.80-macos-electron` 和 `cli-v2.8.70` 均指向 `8b2f2e02795b7bc73c449b5c0f6ce158507bef40`。macOS 标签仅用于定位源码，当前没有对应的双架构正式 DMG。API 修订号 3，运行时 ABI 1。

- [Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49286977201)首轮 MSIX 测试在 60 秒内未拿到启动凭据，进程尚未退出。同一提交完整重跑通过。本地从该提交的 Git 归档独立构建 MSIX 并通过启动、迁移与商店托管更新测试。未提交商店审核。
- [Windows 发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49290353781)从 2.8.79 覆盖升级通过，历史数据保留。沿用[未签名分发](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.80-unsigned-windows)，本轮未使用 Azure 签名。GitHub 上传资产按字节和 SHA-256 校验。
- [热更业务包](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49287119112)按文件独立执行共 822 项，跳过 1 项，0 个失败模块。GitHub、Windows 发布包与本地重建的业务包一致。[MCP 与 macOS Python](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.80)四项发布附件大小及 SHA-256 已核对。
- CLI 两次验证（[macOS 15](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49287128292)、[macOS 26](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49287389653)）的 Windows、Linux 和 Intel Mac 均通过。Apple 芯片因 GitHub 托管运行器容量不足未执行。
- macOS Electron [15](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49287139529) 和 [26](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49286986725) 两组构建中的 Intel 安装与窗口测试成功，Apple 芯片任务均未取得运行器并被 GitHub 取消。[Intel 交叉构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49287541170)通过备用 arm64 包的架构、签名结构、挂载与校验和检查。该备用包使用另一套桌面壳，未在 arm64 上启动，不替代 Electron 验收。官网双架构 DMG 保持 2.8.77，支持更新业务包至 2.8.80。Python 源码包独立发布 2.8.80。
- 后续待 GitHub 原生 arm64 能执行时，重跑同一标签的桌面与 CLI 验证，取得双架构通过记录后再发布 `v2.8.80-macos-electron`，同步官网并复核实际下载。
- [官网变更 d5df814](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/d5df814bc6ea343c3f79cde22ea591dad14495ae) 已通过 [Pages 49293635019](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49293635019) 部署。线上实下载通过 Windows 安装包、便携版、CLI、业务包与两个 2.8.77 DMG 校验。另行核对首页、下载页、CLI、MCP 接入说明与各更新清单，核对 Python 2.8.80 与 MCP 2.8.80 下载清单和 Release 内容。
- 本机从官网取回 CLI 和 MCP，按线上清单核对哈希。CLI 与从源码标签重新导出的压缩包字节一致。本机隔离打包核心配合相同哈希的 CLI 通过状态查询与设置读写恢复，直接使用官网下载的 MCP 通过 stdio 读取接听侧栏。成员连接端运行命令帮助与隐藏窗口启动测试，包内 80 个文件与 Python 版内置成员包一致。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.80.exe` | 157716077 | `36eb1722d96cf373b884820336bf2fb286748a8ca0e58e2d9d12f1c7b745e740` |
| `AnY-Desktop-2.8.80-win64.zip` | 175885572 | `eb2f3044456f1ca5d5446a941d5456b9ac8af2d6344301a6dafce52764db3a60` |
| `AnY-Portable-2.8.80.exe` | 16143382 | `b741635879a7bb6b50e92b6c3592ae4163e0be77289063320a685d1e66824085` |
| `AnY-2.8.80-win64.zip` | 15891996 | `4d4fd30a2020ea96c37d04c3f9e8bce466e6b4460a44eedaa0aa87058570a915` |
| `AnY-App-2.8.80.zip` | 1567986 | `08007492cf7a9428e69979acc1472acb0924ad4d005400376853a755e7d3d29c` |
| `AnY-Member-2.8.80.zip` | 426748 | `108ae14e073c2c9a4fcf2903bf8ada274d02e47fcf2572b9ee0ad8c3a26ca7f1` |
| `any-cli-8b2f2e02795b7bc73c449b5c0f6ce158507bef40.tar.gz` | 1107982 | `aeaf0096e723a08b19fb900ab30902c95e984ab501c526ddfd63420c9530f689` |
| `AnY-MCP.zip` | 28319 | `ab9fb81c742a6f1614ec06eeccb0c5d1f2b04f032fc87aedce2503223428a932` |
| `AnY-2.8.80-macOS-Python.zip` | 2769243 | `e91efb790d103225014fb644f9bc93587ec6e362f30878b8be0b364648b90b72` |
| `AnY-macOS-arm64.dmg` | 138042956 | `f25ef0f1f35b24f066c19afb333cc22c46d896f7b139021fac7338e7bfb75c8f` |
| `AnY-macOS-x86_64.dmg` | 144820650 | `208f374d315b4c38c1de96cd29f8963b2db2df3e836e545b2fa6195ebc2dcab3` |

## AnY 2.8.79 / CLI 2.8.69 · 论道收拢与独立总结、主机切换、手机工作台与作用域撤权（2026-12-14）

[审查基线](UI_UX_AUDIT_2026-12-14.md) → [桌面主机管理](assets/ui-ux-2026-12-14/hosts-desktop.png) · [手机工作台](assets/ui-ux-2026-12-14/mobile-start.png) · [手机主机管理](assets/ui-ux-2026-12-14/hosts-phone.png) · [命令说明](CLI.md) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

### 已交付与主要改动

- **论道收拢与独立总结展示（`1869eeb`）**：论道进行中保持顶部/详情提示；结束后自动隐藏桌面 `#debateBar` 与终端 `#debate-bar`，将议题与轮次记录收拢进右侧栏（桌面「看板 → 论道记录」`#sideDebateCard` 默认折叠、支持「定位到总结」与「继续论道」；终端收纳在右侧 `#details` 栏）。聊天区将 `origin === 'debate-summary'` 渲染为独立结论卡片（桌面 `.msg.ai.debate-summary-card` 金色顶边横幅 + `✦ 论道总结`，终端 Rich 金边 `Panel`），不再混入普通对话气泡。
- **远程认证持久化与扫码直连（`1869eeb`）**：设备令牌同时镜像到 `localStorage` 与 `IndexedDB`，后端在云同步短时离线时 `/api/devices/restore` 返回 HTTP `503`（`cloud_sync_pending`）由前端退避重试而非误清登录态，新增顶部导航回退 `/auth/restore`；设置页「我的设备」置顶扫码直连卡片（一次有效、10 分钟过期、90 天持久记住并按 `client_id` 去重，关闭页面或升级重启保持登录）。
- **主机切换、移动端导航与按作用域撤权（`11ebe80` / `8ddbd53` / `418eee9`）**：桌面顶栏与设置新增「主机与连接」（独立沙箱窗口打开其他主机，保留最近主机历史）；窄屏新增首页快捷入口与底部四分栏导航；终端 `F6` / `/hosts` 支持运行中切换主机（聊天编辑器内亦优先响应 `F6`，失败保留原会话，按主机隔离草稿）；`F4` 与手机账号页区分撤销主机访问和下线云端登录设备并增加确认弹窗。

### 发布依据与阻塞说明

- **源码与版本**：功能与修正提交为 `1869eeb`、`11ebe80`、`8ddbd53`、`418eee9`（补齐 `test_host_switch` 切换前完成一次完整消息轮询的回归测试）、官网发布元数据 [e8d4755](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/e8d4755)。源码标签 `v2.8.79`、`v2.8.79-bundle`、`v2.8.79-macos-electron`、`cli-v2.8.69` 与未签名 Windows Release 标签 `v2.8.79-unsigned-windows` 均指向 `8ddbd53172a0e0f6c45dbb7dbaf20503368fac1e`，`RUNTIME_ABI = 1`，`API_REVISION = 3`。
- **本机回归与静态检查（基于 `main` / `418eee9` + `e8d4755`）**：`check_runtime_abi.py`、`ruff`、`mypy`（64 个源文件）、`node --check`（9 个前端与桌面脚本）全部通过；按文件隔离实测通过 `test_debate`（16）、`test_meeting_navigation`（10）、`test_devices`（44）、`test_host_switch`（2）、`test_frontend_runtime`（41）、`test_cli`（22）、`test_cli_account`（5）、`test_cli_updater`（8）、`test_updater`（30）、`test_update_ui`（8）、`test_ui_ux_batch1`（12）、`test_ui_ux_batch2`（8）、`test_ui_ux_batch3`（8）、`test_app_settings`（5）、`test_agent_parity_and_sidebar`（16）、`test_simplified_frontend`（3）；`test_cli_installer_and_website` 7/8 通过（`test_cmd_install_command_executes_via_cmd_exe` 在本机受 Defender 策略拦截返回 `WinError 5`，Windows CI 已通过）。
- **Windows（未签名，[v2.8.79-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.79-unsigned-windows)）**：[Windows 构建 `49257644621`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49257644621) 与[发布 `49259220765`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49259220765) 通过（构建报告 `source_dirty=false`、`electron_window_smoke=true`、`installer_data_retention=true`、`unsigned_installer_previous_upgrade=true`，从 `v2.8.77-unsigned-windows` 覆盖升级验证通过）。[签名编排 `49257704518`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49257704518) 的 `windows / build` 因未配置官方 `ANY_SIGN_*` 凭据按预期在签名检查步失败。
- **热更业务包与配套 MCP（[v2.8.79-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.79-bundle) · [v2.8.79](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.79)）**：[Bundle CI `49257693027`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49257693027) 通过，`AnY-App-2.8.79.zip` 与 Windows 构建内同名资产字节及 SHA-256 一致。Pre-release `v2.8.79` 携带 `AnY-MCP-2.8.79.zip` 与 `AnY-2.8.79-macOS-Python.zip`。
- **macOS Electron 阻塞说明（官网暂留 [v2.8.77-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.77-macos-electron)）**：[macOS 构建 `49257653266`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49257653266) 中 `build (macos-15-intel, x86_64)` 已通过并上传产物，但 `build (macos-15, arm64)` 连同 `49257704518` 均因 GitHub Actions 托管 `macos-15`（Apple Silicon）runner 容量受限未能分配机器（重试队列约 15 分钟后再次报错 `The job was not acquired by Runner of type hosted even after multiple attempts`）。由于 `publish-macos-electron.yml` 要求 `arm64` 与 `x86_64` 双架构同时成功，`v2.8.79-macos-electron` 本轮未发布；官网 `macos_version` 诚实保持 `2.8.77`，同时 `macos-update-arm64.json` / `macos-update-x86_64.json` 已挂接 `AnY-App-2.8.79.zip`（`RUNTIME_ABI = 1`，热更新包在旧壳缺少 `openHost` IPC 时自动回退为新窗口/浏览器打开）。待 GitHub `macos-15` arm64 runner 恢复后重跑 `49257653266` 并触发 `publish-macos-electron.yml` 即可补发 `2.8.79` DMG。
- **CLI 验证阻塞说明（`cli-v2.8.69` / Linux·Windows·macOS Intel 通过，macOS Apple Silicon 受阻）**：`cli-v2.8.69` 初跑 [`49257681324`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49257681324) 通过 `ubuntu-latest` 与 `windows-latest`，修复 `test_host_switch` 竞态后在 `main`（`418eee9`，无 CLI 源码差异）运行的 [CLI 验证 `49259292929`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49259292929)（含重试）通过 `ubuntu-latest`（含 Docker 隔离测试）、`windows-latest` 与 `macos-15-intel`，仅 `verify (macos-15)` 因同一 GitHub Apple Silicon runner 容量受限未能分配机器；Linux 继续通过 CLI 渠道分发。
- **官网同步与线上实下载核对（[Pages 部署 `49270505031`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49270505031)）**：build+deploy 及工作流内置的线上 Windows / macOS / CLI 校验全部通过。本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测：
  - `update.json`（`version = 2.8.79`、`portable = 2.8.79`、`bundle = 2.8.79`、`companion_version = 2.8.79`、`macos_version = 2.8.77`）、`macos-update-arm64.json` / `macos-update-x86_64.json`（`version = 2.8.77`、`bundle = 2.8.79`）、`cli/current.json`（`version = 2.8.69`、`commit = 8ddbd53172a0e0f6c45dbb7dbaf20503368fac1e`）均准确。
  - 全量下载并校验 SHA-256 与压缩包/执行内容：`downloads/AnY-App-2.8.79.zip`（含 `sideDebateCard`、`debate-summary-card`、`VERSION = "2.8.79"`）、`downloads/AnY-MCP.zip`、`cli/any-cli-8ddbd53172a0e0f6c45dbb7dbaf20503368fac1e.tar.gz`（解压实测 `python -m bridge.cli --version` 输出 `AnY CLI 2.8.69`，含 `#debate-bar`）与 `downloads/AnY-Portable-2.8.79.exe`。
  - `HEAD` 200 及字节数校验通过：`AnY-Setup-2.8.79.exe`、`AnY-macOS-arm64.dmg`（2.8.77）、`AnY-macOS-x86_64.dmg`（2.8.77）、`AnY-macOS-Python.zip`（2.8.77）；`index.html`、`download.html`、`support.html`、`cli.html` 均 200 并无旧 `2.8.67` 残留。

| 发布文件 | 字节 | SHA-256 | 渠道状态 |
| --- | ---: | --- | --- |
| `AnY-Setup-2.8.79.exe` | 157700567 | `1c9a9fe119591ec5c71ff570a012d1c624188841b49af41490f05f8bc9c1cc00` | 已发布（`v2.8.79-unsigned-windows`，未签名） |
| `AnY-Desktop-2.8.79-win64.zip` | 175868502 | `b6ce43673bdeaae15e1774db59187838282877e193d1a242e183222f5a1e3b05` | 已发布（`v2.8.79-unsigned-windows`） |
| `AnY-Portable-2.8.79.exe` | 16131375 | `22cf31526e9e95c8c902653a15ee81957a65f8270892bf59870ee31be2918404` | 已发布（`v2.8.79-unsigned-windows`） |
| `AnY-2.8.79-win64.zip` | 15879485 | `5f1003da6041829260ab88446eef69523e332538af1d9059f4f0fd1768b687f2` | 已发布（`v2.8.79-unsigned-windows`） |
| `AnY-App-2.8.79.zip` | 1559367 | `9fbc89e3857d634904279361b193fc3d686e2784b6b74243a1d8c8e9436e78fe` | 已发布（`v2.8.79-bundle` 与 Windows Release） |
| `AnY-Member-2.8.79.zip` | 424367 | `c0d0dc5d82120e33e4be25f8ff12e6be6826e2f66e63b2f0474f1a0945385235` | 已发布（`v2.8.79-unsigned-windows`） |
| `AnY-MCP-2.8.79.zip` | 27908 | `e3dd945c7c5fe6bc1544cd64284ab6171a6a9e591937d29dd086d611dd82fbb4` | 已发布（`v2.8.79` 与官网 `AnY-MCP.zip`） |
| `AnY-2.8.79-macOS-Python.zip` | 2760606 | `6010fda35f0386b56c41c6ba7847daddef6869dca30b10c7de2907281f8c3290` | 已发布（`v2.8.79` Pre-release） |
| `any-cli-8ddbd53172a0e0f6c45dbb7dbaf20503368fac1e.tar.gz` | 1103199 | `8ba4d6906ff5078d4ef8dc4dc50ffb93b36cc5b1601e730ee72d4df44f9ea374` | 已发布（官网 CLI `2.8.69`；arm64 CI 受阻） |
| `AnY-2.8.77-macOS-arm64.dmg` | 138042956 | `f25ef0f1f35b24f066c19afb333cc22c46d896f7b139021fac7338e7bfb75c8f` | 官网暂留（`v2.8.77-macos-electron`，2.8.79 arm64 受阻） |
| `AnY-2.8.77-macOS-x86_64.dmg` | 144820650 | `208f374d315b4c38c1de96cd29f8963b2db2df3e836e545b2fa6195ebc2dcab3` | 官网暂留（`v2.8.77-macos-electron`；2.8.79 Intel 已过构建未单独出包） |
| `AnY-2.8.77-macOS-Python.zip` | 2752970 | `28f4ccd9522dd042d65b16bb558b472fa1c8b8b342eca3464d7b00c57a5ea421` | 官网暂留（随 `v2.8.77-macos-electron`） |

## AnY 2.8.77 / CLI 2.8.67 · 设置、账号与设备连接（2026-12-14）

[审查基线](UI_UX_AUDIT_2026-12-14.md) → [桌面设置截图](assets/ui-ux-2026-12-14/after-personal.png) · [窄屏设置截图](assets/ui-ux-2026-12-14/after-narrow.png) · [命令说明](CLI.md) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

### 已交付与操作边界

- 桌面设置按账号与设备、工作台、协作与执行、AI 与扩展、支持与更新分组，支持搜索。窄屏改用单个页签选择框。协作与执行设置支持切页保留草稿、保存和放弃修改。
- 本地使用仍可免登录。云账号登录、主机授权、会话邀请和执行权限分别生效。退出云账号、撤销设备授权、移除连接记录分别处理。主机撤权后设备列表立即刷新。
- 在「设置 → 我的设备」主动生成直连码。仅本人使用，扫码后免二次确认。一次有效，10 分钟过期，新码作废上一个。作废未用码不影响已连接设备。设备授权默认 30 天，可选 5 分钟到 90 天或永不过期。仅本机模式冷启动后切换网络可重新开启监听。手机账号页能识别快捷链接、普通配对、会话邀请和主机地址。
- `any status --json` 核对目标，`any account status --json` 查看云登录摘要。用 `any settings list`、`get`、`set` 操作本机应用设置。与桌面共用设置的条件是同一后台，先核对端口和数据目录。远程会话不开放主机设置写入。
- `any device qr`、`cancel` 管理直连码，`any device pending` 区分地址登录和配对请求，`any device approve <ID> <验证码>` 指定申请。全屏终端显示远程目标，F4 分列主机授权与云登录设备，新增 `/settings` 与 `/hosts`。`/hosts 别名` 只改变下次启动的默认目标。官网覆盖 58 条斜杠命令。

### 发布依据

- 功能 `76c6caf`，审批轮询与命令文档 `22d43e3`，撤权刷新、回归测试及最终版本 `8725b01`，官网清单 `050b716`。2.8.75 验证时发现命令文档缺项，2.8.76 出包后复测发现撤销列表刷新异常，已保留既有附件。官网从 2.8.74 直接更新到 2.8.77。四个源码标签均指向 `8725b01ea6f13f144cb24cace27cc2cd83c4ff11`，运行时 ABI 1，API 修订号 3。
- [业务包 CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49223590986) 按文件隔离运行，共 818 项，跳过 1 项，失败模块 0。本地 Windows 的 `test_members` 已知子进程用例失败，CI 对应模块通过。静态检查、运行时 ABI、前端脚本与官网命令覆盖检查通过。
- [Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49223567189)和[发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49251545074)通过，源工作树干净。验证 Electron 启动与恢复、安装卸载保护、数据保留及从 2.8.74 覆盖升级。[签名编排](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49223613089)在检查官方签名配置时失败，未执行签名发布。使用现有[未签名 Windows 渠道](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.77-unsigned-windows)，已核对 6 个包和构建报告的字节数及 SHA-256。
- [macOS 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49223572785)与[发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49251553653)通过，Apple 芯片与 Intel 均验证 DMG、安装与窗口启动。[双架构附件](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.77-macos-electron)使用临时签名，未经过 Apple 公证。[CLI 验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49223583695)在 Windows、macOS arm64、macOS x86_64 与 Ubuntu 通过。Linux 本轮沿用 CLI 渠道。
- [Pages 部署及线上实下载](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/49252287633)通过，Windows 安装版、便携版、两种 DMG、CLI、[热更新包](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.77-bundle)均通过线上哈希检查。另行读回首页、下载页、CLI 说明、手机配对脚本、[更新清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json)、[下载清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/downloads/manifest.json)、三个 macOS 清单和 CLI 清单。已下载复核 CLI、便携版、热更新包、MCP 与 macOS Python 包。

| 发布文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-Setup-2.8.77.exe` | 157686070 | `7f507ced20cf099d7719d98e39a5c910bbca37901f3167c5587b80332f701c2a` |
| `AnY-Desktop-2.8.77-win64.zip` | 175854203 | `758e6b0f9770ad29a14a71e303b66c8defc0becc2da80dc65db4aa0d06f9e01d` |
| `AnY-Portable-2.8.77.exe` | 16123295 | `cc002ff2c646ab2d1915e5cd7e1948398a28fc18a4a5c86bf31bfb7e8aa4ae87` |
| `AnY-2.8.77-win64.zip` | 15872669 | `8e2a949b3d84a56ce4dbaaceaca92c5351088540147f7d0983e2aef975711d01` |
| `AnY-App-2.8.77.zip` | 1551644 | `4020e3b4aa3ba874789b230473dac5a5d7a5e6335ae12cd2dfbffd072483ad5c` |
| `AnY-Member-2.8.77.zip` | 422599 | `b26c27abaf12f46d78f510db9009a5cc69102e3b02f4b1610b7fb73b6db185e2` |
| `AnY-2.8.77-macOS-arm64.dmg` | 138042956 | `f25ef0f1f35b24f066c19afb333cc22c46d896f7b139021fac7338e7bfb75c8f` |
| `AnY-2.8.77-macOS-x86_64.dmg` | 144820650 | `208f374d315b4c38c1de96cd29f8963b2db2df3e836e545b2fa6195ebc2dcab3` |
| `AnY-2.8.77-macOS-arm64.zip` | 133355178 | `c203f8df5e5f74ab56a6cdf46916a1b06a754274f4c4fd420376799c196a2255` |
| `AnY-2.8.77-macOS-x86_64.zip` | 140120348 | `9dceabee50ae6c3467bd3a1b9947ec17997eb20b81831993e77586b2ddafd449` |
| `AnY-macOS-Python.zip` | 2752970 | `28f4ccd9522dd042d65b16bb558b472fa1c8b8b342eca3464d7b00c57a5ea421` |
| `AnY-MCP.zip` | 27908 | `f270ecefb0eb72ea6208f5b8c63dba99f2058033ef272b356fb25193f262bbd3` |
| `any-cli-8725b01ea6f13f144cb24cace27cc2cd83c4ff11.tar.gz` | 1097108 | `9f62844512066a8d0503f839d7746582474c7dcf798a4e12374c29965938e90a` |

[配套 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.77)也提供 macOS Python 压缩包。上表采用官网对应的 macOS 发布渠道版本。已比较两个归档的 152 个条目，仅内嵌成员包和其校验记录不同。展开后，两个成员包与 Windows 发布的独立成员包所含 80 个文件逐项相同。

### 实测与后续验收

- 隔离的 Windows 本机后台与 Edge 验证桌面和 CLI 双向读写、搜索「扫码」、生成与作废、同时两条申请分别批准和拒绝、撤权后授权计数归零和空列表即时更新。1440、1024、768、390 像素宽度未观察到横向溢出。截图使用测试地址。
- 本地 Deno、PGlite、模拟身份网关、Python 后台和 Edge 完成云同步、配对、登录、主机恢复、CLI 账号及浏览器六组端到端测试。浏览器切页时本机 HTTP 写响应曾记录 WinError 10053，断言均通过，进程退出码 0。未使用真实邮箱、第三方生产登录或变更线上云服务。
- 官网便携版在隔离目录以仅本机模式启动，报告 2.8.77，首页加载的设置脚本与源码一致。官网 CLI 归档运行显示 2.8.67，连接该便携版后查询状态、读取审批超时、写入 150 秒、读回并还原原值，便携版自动退出码 0。官网 MCP 程序在标准输入关闭后正常退出。成员连接端已从发布包导入模块，启动并关闭隐藏的 Tk 窗口，核对 `member --help`。未在实体异机发起挂载或执行。
- 后续仍需真机验证手机相机扫码、跨网断开重连、不同系统登录与长时间后台恢复。桌面多主机切换器、手机底部导航和 F4 内直接撤权尚未实现。当前通过设备管理页或命令撤权，切换主机后重新启动终端进入目标。

## 跨端 UI/UX 审查记录（2026-12-14）

- [桌面设置、CLI、账号与设备连接审查](UI_UX_AUDIT_2026-12-14.md)收录 6 张界面截图、问题复现、整合建议和分端验收清单。审查基于本地 `1869eeb` 加当时的版本改动，包含尚未发布的功能。
- 优先复核手机粘贴快捷链接、远程终端主机标识、扫码开关影响范围和两种验证码审批流程。此条记录为实施前的审查快照。后续修复和验证见上方 2.8.77 记录。

## AnY 2.8.74（Windows / macOS / 热更业务包 / MCP）/ CLI 2.8.64 · CLI /model 交互式选择器与会议 @ 引用约束（2026-12-12）

- **范围与源码提交**：
  - `57367aa`：CLI `/model` 改为 Claude Code 风格交互式选择器（成员→模型→思考强度三级，方向键导航、Enter 确认、Esc 逐级返回/取消，当前值 ● 标记，思考强度按模型过滤并附中文说明，保留刷新模型索引项；`/model 成员` 与单成员房间自动跳过成员步）；同步移除 `/model` 行内补全菜单（补全会吞掉 Enter 导致选择器永远打不开，其他命令补全不受影响）；完整参数 `/model 成员 模型 [强度]` 直接执行不变。会议接入规则明确：引用、附和或评价他人发言直接写名字不加 @（@ 会唤醒对方跑一整轮消耗额度），只有真需要对方接话或行动才 @。
  - `9679119`：递增发布版本至 `AnY 2.8.74` / `CLI 2.8.64`（`RUNTIME_ABI = 1`、`API_REVISION = 3` 不变），同步 `bridge/version.py`、`pyproject.toml`、Tauri / Electron 配置、Inno 安装脚本与 `website/cli-release.json`。标签 `v2.8.74`、`v2.8.74-bundle`、`v2.8.74-macos-electron`、`cli-v2.8.64` 初始均指向该提交，逐个推送触发（多标签同推不触发 Actions 的教训继续有效）。
  - `66bab0a`：测试修正——`test_agent_parity_and_sidebar` 原断言 `/model` 行内补全包含 refresh/无占位描述，按新设计改为断言 `/model` 不再返回行内补全且选择器默认进模型步；仅测试改动，产品代码与 `9679119` 一致。
  - `dafac79`：同步官网 `update.json`、`download.html`、`index.html`、`support.html`、`cli.html`、`capabilities.html`、`macos.html`、`mcp.html`。
- **发布前验证**：本地按文件独立运行 `test_cli`（20，含新增 `test_terminal_model_picker_flow` 真实服务器端到端：输入 `/model` 弹选择器、逐级选择提交正确负载、Esc 不提交、完整参数不弹窗）、`test_rt` 前言约束断言、`test_agent_parity_and_sidebar`（16）、`test_updater`（30）、`test_update_ui`（8）、`test_cli_updater`（8）全部通过；CI 同口径 mypy 10 文件干净；选择器四交互流 pilot 实测与三步界面 SVG 渲染快照核对通过。`test_cli_installer_and_website` 的 `test_cmd_install_command_executes_via_cmd_exe` 在本机因 Windows Defender 拦截 `irm|iex` 下载执行模式（WinError 5）失败，涉及文件与 HEAD 完全一致、属环境性拦截非回归。
- **流水线过程**：首轮 Windows 构建 `48960395768` 与 bundle `48960347749` 因上述测试断言失败；修复后 bundle 标签重指 `66bab0a` 重推（原标签发布未产出、无下游消费），重跑全部通过。编排器（v2.8.74 tag，`48960335633`）内 cli-linux 与 macOS 双架构成功、`windows/build` 因缺 `ANY_SIGN_*` 按预期失败、publish 跳过，与上轮一致。注意：功能提交 `57367aa` 推送时 Pages 组装曾因源码版本仍等于 update.json bundle 版本而按 HEAD 重建 bundle 哈希不符失败（`48959153471`），版本递增后自动恢复——源码版本与已发布 bundle 版本相等期间不应推送产品代码改动。
- **已验证并发布的跨平台渠道与 GitHub Release**：
  - **Windows（未签名，[v2.8.74-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.74-unsigned-windows)）**：[Windows 构建 `48961217144`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48961217144) 成功（构建报告 `source_dirty=false`、源提交 `66bab0a`、安装/便携/桌面 exe 均 NotSigned）；[Windows 发布 `48962750399`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48962750399) 成功，含覆盖安装验证：
    - `AnY-Setup-2.8.74.exe`：`157653132` 字节，SHA-256 `48a25ecebf79747fa2d1f0c9a2755afe23fd0a59182a9ecd881fb5eb46640c8f`
    - `AnY-Desktop-2.8.74-win64.zip`：`175819959` 字节，SHA-256 `7fe6dbf78a016c4fff0718693d227ac8abe570c0caf0af6ca9e548511baddf3f`
    - `AnY-Portable-2.8.74.exe`：`16103544` 字节，SHA-256 `2019047f791b0cdf194a3972eab5d59d5ac2683a588beca045bec19081d9e038`
    - `AnY-2.8.74-win64.zip`：`15852771` 字节，SHA-256 `6764424e646c467828f503520a60e736d781627cf2a5a791ae7a5664116ec3e6`
    - `AnY-App-2.8.74.zip`：`1532092` 字节，SHA-256 `ab77557af0811921399819878e3c31dc486f5fb0fb0d863bcf178ba74fb415ac`
    - `AnY-Member-2.8.74.zip`：`416578` 字节，SHA-256 `4bb666296da8910b4d099e127096b43324218040efbbd930dc1246244789c017`
  - **macOS Apple Silicon 与 Intel（[v2.8.74-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.74-macos-electron)）**：[macOS 构建 `48960400252`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48960400252) 双架构成功；[macOS 发布 `48961394259`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48961394259) 成功。安装包为 ad-hoc 签名、尚未 Apple 公证：
    - `AnY-2.8.74-macOS-arm64.dmg`：`138016758` 字节，SHA-256 `3a73639537c2e605dc42c5b78cbed6ee2a3df15d91b738ba1ccafcbfc1e3ddd7`
    - `AnY-2.8.74-macOS-arm64.zip`：`133321457` 字节，SHA-256 `6641a8aebf7b9f26167e54d5bee0de955a6e8aedc1c715a65cf1b781d15cf972`
    - `AnY-2.8.74-macOS-x86_64.dmg`：`144777627` 字节，SHA-256 `25fa695c296b2df21cc45b2e0db089228b370f68da80761d3ec1e6136c5b4433`
    - `AnY-2.8.74-macOS-x86_64.zip`：`140086478` 字节，SHA-256 `451d5ca50a368115304ad293171bc9f3d592c302041b9d54b90a2de6b564ba94`
    - `AnY-2.8.74-macOS-Python.zip`：`2733293` 字节，SHA-256 `82911bcecb3b8290eaa5c65db01414863965937f46bba550696fb5d6630a267d`（官网消费此 CI 校验产物）
  - **轻量热更业务包（[v2.8.74-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.74-bundle)）**：[Bundle 发布 `48961232958`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48961232958) 成功，`AnY-App-2.8.74.zip` `1532092` 字节，SHA-256 `ab77557af0811921399819878e3c31dc486f5fb0fb0d863bcf178ba74fb415ac`（与 Windows Release 内同名单字节一致）；实测内含 `VERSION = "2.8.74"` / `CLI_VERSION = "2.8.64"`、`ModelPicker` 与 @ 引用约束文本。
  - **CLI（`cli-v2.8.64`，四端通过）**：[CLI CI `48960384786`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48960384786) 在 Ubuntu（含 Docker 隔离测试）、Windows、macOS Apple Silicon、macOS Intel 全部通过。官网 `cli/current.json` 指向 commit `9679119302cb6e2b5417695a9458885e17d9b930`（标签提交，CLI 源码与 `66bab0a` 字节一致），线上 `any-cli-9679119302cb6e2b5417695a9458885e17d9b930.tar.gz` 为 `1081010` 字节，SHA-256 前缀 `76d39ec172fd805e`，实测内含 `VERSION = "2.8.74"` / `CLI_VERSION = "2.8.64"` 与 `ModelPicker`。
  - **MCP / companion（[v2.8.74](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.74)，Pre-release）**：本机 `packaging/build_mcp.py` 与 `packaging/build_macos_python.py`（源提交 `9679119`）构建并手动创建，携带 `AnY-MCP-2.8.74.zip`（`27908` 字节，SHA-256 `8906d30430de96d2cb048ab8c2819046f58fa93b4aabc07de380d124788ec657`）、本机 macOS Python 源码包（`2733196` 字节，SHA-256 `5f6af85acab661be6ad5d8abe0c8a332a55a1b10a44bda6ce81af87c52610487`）、构建报告与 SHA256SUMS。
- **官网同步与线上复核**：[Pages 部署 `48963767273`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48963767273) 成功（assemble 门禁通过说明 update.json 哈希与各 Release 资产一致）。本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测：
  - `update.json`：`version = 2.8.74`、`portable = 2.8.74`、`bundle = 2.8.74`、`macos_version = 2.8.74`；`macos-update-arm64.json` / `macos-update-x86_64.json` 均为 `version = 2.8.74`；`cli/current.json` 为 `2.8.64`。
  - 下载并校验线上 `downloads/AnY-App-2.8.74.zip`（大小/SHA-256/zip 完整性通过）、`downloads/AnY-MCP.zip`（大小/SHA-256 通过）、CLI tar.gz（大小/内部版本/ModelPicker 通过）。
  - `HEAD` 确认 `AnY-Setup-2.8.74.exe`（`157653132`）、`AnY-Portable-2.8.74.exe`（`16103544`）、`AnY-macOS-arm64.dmg`（`138016758`）、`AnY-macOS-x86_64.dmg`（`144777627`）、`AnY-macOS-Python.zip`（`2733293`）均 200 且大小一致；`index.html`、`download.html`、`support.html`、`cli.html` 均 200 并展示 `2.8.74` / `CLI 2.8.64`，无残留旧版本号。
  - 实际下载线上 `AnY-Portable-2.8.74.exe`（`16103544` 字节）全量校验 SHA-256 与 Release 一致；`AnY-Setup-2.8.74.exe` 按惯例以 HEAD 核对大小（本机对 GitHub Pages 直连仅约 12KB/s，157MB 全量下载不经济；发布流水线已用同一实物完成覆盖安装验证，assemble 门禁已校验其哈希与 update.json 一致）。
- **签名状态**：Windows 安装包未签名、macOS 未公证，与官网文案一致；未绕过签名门禁。

## AnY 2.8.73（Windows / macOS / 热更业务包 / MCP）/ CLI 2.8.63 · 撤回与导出护栏、任务撤权执行与发送重试去重（2026-12-12）

- **范围与源码提交**：
  - `1028fc2`：加固按步撤回保护（保护原本被忽略的路径与未核验历史新增）、本地数据导出与凭据脱敏保护、执行任务撤权（降级/撤权后终止对应远程工作）与发送重试去重（CLI 支持 `--request-id` 与交互终端安全重试）。
  - `37baf07`：递增发布版本至 `AnY 2.8.73` / `CLI 2.8.63`（`RUNTIME_ABI = 1`、`API_REVISION = 3`），同步 `bridge/version.py`、`pyproject.toml`、Tauri / Electron 配置、Inno 安装脚本与 `website/cli-release.json`。标签 `v2.8.73`、`v2.8.73-bundle`、`v2.8.73-macos-electron`、`cli-v2.8.63` 均指向该提交。
  - `6bf2e73`：修复 CLI 回归夹具隔离（`test_workdir` 别名路径与 `TEMP`/`GIT_CEILING_DIRECTORIES`、`test_detached_jobs` / `test_devices` 脱离本机已装 Harness），仅涉及测试与 CLI 工作流配置，产品源码与 `37baf07` 一致。
  - `f4d2344`：同步官网 `update.json`、`download.html`、`index.html`、`support.html`、`cli.html`、`capabilities.html`、`macos.html`、`mcp.html` 及静态资源缓存版本。
- **发布前与续推验证**：
  - 官网与更新器回归（`NO_PROXY='127.0.0.1,localhost'` 单模块运行）：`test_cli_installer_and_website`（8）、`test_cli_updater`（8）、`test_updater`（30）、`test_update_ui`（8）全部通过。
  - Windows CI（[`48938216692`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48938216692)，基于 `main` / `76bedee`）通过静态检查、`tests/run_all.py` 全量回归、CLI 独立托管 Python 烟测、Electron 窗口/恢复/安装保留数据与 MSIX 构建校验；先前从 tag `--ref v2.8.73` 触发 `publish-windows-preview.yml` 的两次尝试（`48937022864`、`48937371602`）在 `gh release create` 时遭遇 GitHub Actions `HTTP 403: Resource not accessible by integration`（且中途曾留下无 Release 关联的孤立 tag `v2.8.73-unsigned-windows`，触发 `48937369609` 后取消），已清理孤立 tag 并在 `main` 重跑 Windows 构建与发布恢复正常。
- **已验证并发布的跨平台渠道与 GitHub Release**：
  - **Windows（未签名，[v2.8.73-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.73-unsigned-windows)）**：[Windows 构建 `48938216692`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48938216692) 与 [Windows 发布 `48938873015`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48938873015) 通过从 `v2.8.72-unsigned-windows` 到 `2.8.73` 的真实覆盖安装与数据保留验证：
    - `AnY-Setup-2.8.73.exe`：`157647254` 字节，SHA-256 `bf2e7b90aa040652ccb9ebe644809300441ab763c0e851a7d3408c802b6e8f9d`
    - `AnY-Desktop-2.8.73-win64.zip`：`175814992` 字节，SHA-256 `bed882367ee0644b4634b6be92e1cf9e0807a66a6a9acb298db94c921747a3ae`
    - `AnY-Portable-2.8.73.exe`：`16100352` 字节，SHA-256 `92bae3a816b12dc88077c442d9a2d37707d05752a884b83af269250c5303e162`
    - `AnY-2.8.73-win64.zip`：`15848833` 字节，SHA-256 `ecd0d8428390c398cb1cc766e5af9793c4efc7dc64cfa8b2abcb1df27d7f6996`
    - `AnY-App-2.8.73.zip`：`1527670` 字节，SHA-256 `3b233c9c808c6e375163d90ebbce7c6b5583d13d125f133fd8bb3d44c5d066c4`
    - `AnY-Member-2.8.73.zip`：`414365` 字节，SHA-256 `b970e3e90df0fbeae199557eec5cca125012c6c1a461e8af1ab1ea7958406dc5`
  - **macOS Apple Silicon 与 Intel（[v2.8.73-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.73-macos-electron)）**：[macOS 构建 `48936106833`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48936106833) 双架构成功；[macOS 发布 `48936844750`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48936844750) 成功。安装包为 ad-hoc 签名、尚未 Apple 公证：
    - `AnY-2.8.73-macOS-arm64.dmg`：`138008953` 字节，SHA-256 `9d9d8fc417bf762932dc55206c73d1725a4d09acce12bf336f860b7909856b76`
    - `AnY-2.8.73-macOS-arm64.zip`：`133316579` 字节，SHA-256 `90f8464d58b1822e4f85201a21c4b367fc7a453bcebb3165ce2fe55f94e81562`
    - `AnY-2.8.73-macOS-x86_64.dmg`：`144771091` 字节，SHA-256 `7f532ad10464ad2d004b9e848c8bb4df2207114d1f1aa4e225689790e9db7752`
    - `AnY-2.8.73-macOS-x86_64.zip`：`140083243` 字节，SHA-256 `28ec577d933f5d081dfb40c6ae182683a0a716bc3657aa6380fae5e503323622`
    - `AnY-2.8.73-macOS-Python.zip`：`2728828` 字节，SHA-256 `6735194ba015bef825a8d0ec53d1b9aa45a416fd03e2c3fe44e87d98a76bc454`（官网消费此 CI 校验产物）
  - **轻量热更业务包（[v2.8.73-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.73-bundle)）**：[Bundle 发布 `48936090366`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48936090366) 成功，`AnY-App-2.8.73.zip` `1527670` 字节，SHA-256 `3b233c9c808c6e375163d90ebbce7c6b5583d13d125f133fd8bb3d44c5d066c4`（`RUNTIME_ABI = 1`、`API_REVISION = 3`）。
  - **CLI（`cli-v2.8.63`，四端通过）**：`cli-v2.8.63` 首次 run `48936090352` 因测试夹具路径别名失败；`6bf2e73` 修复测试后，[CLI CI `48936385548`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48936385548) 在 Ubuntu（含 Docker 隔离测试）、Windows、macOS Apple Silicon、macOS Intel 全部通过。官网 `cli/current.json` 指向 `cli-v2.8.63`（commit `37baf075d27d2d7759b85e0c40b06f3ac1e87974`，与 `main` 打包清单字节一致），线上 `any-cli-37baf075d27d2d7759b85e0c40b06f3ac1e87974.tar.gz` 为 `1079196` 字节，SHA-256 `8177163a492841a851134bd6210b4635321e34cf434a9c7b2e7623731c95a6e9`，实测内含 `VERSION = "2.8.73"` / `CLI_VERSION = "2.8.63"`。
  - **MCP / companion（[v2.8.73](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.73)，Pre-release）**：签名通道 [run `48936089906`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48936089906) 内 `cli-linux` 与 macOS 双架构通过，`windows / build` 因缺 `ANY_SIGN_*` 配置按预期失败；companion Pre-release 携带 `AnY-MCP-2.8.73.zip`（`27794` 字节，SHA-256 `ab01a40962b78cfe0c5467970968421f48cc29452222f739551cca4d1807da11`）与 `AnY-2.8.73-macOS-Python.zip`。
- **官网同步与线上复核**：[Pages 部署 `48939235594`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48939235594) 完成 `build`、`deploy` 与线上 macOS / Windows / CLI 校验。本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测：
  - `update.json`：`version = 2.8.73`、`portable = 2.8.73`、`bundle = 2.8.73`、`macos_version = 2.8.73`；`macos-update-arm64.json` / `macos-update-x86_64.json` 均为 `version = 2.8.73`。
  - 下载并校验线上 `downloads/AnY-App-2.8.73.zip`、`cli/any-cli-37baf075d27d2d7759b85e0c40b06f3ac1e87974.tar.gz`、`downloads/AnY-MCP.zip` 的大小、SHA-256、压缩包完整性与内部版本号均通过。
  - `HEAD` 确认 `AnY-Setup-2.8.73.exe`（`157647254`）、`AnY-Portable-2.8.73.exe`（`16100352`）、`AnY-macOS-arm64.dmg`（`138008953`）、`AnY-macOS-x86_64.dmg`（`144771091`）、`AnY-macOS-Python.zip`（`2728828`）均 200 且大小一致；`index.html`、`download.html`、`support.html`、`cli.html` 均 200 并展示 `2.8.73` / `CLI 2.8.63`。
- **签名状态**：Windows 安装包未签名、macOS 未公证，与官网文案一致；未绕过签名门禁。

## AnY 2.8.72（Windows / macOS / 热更业务包 / MCP）/ CLI 2.8.62 · LaTeX 数学公式渲染与品牌标识对齐（2026-12-12）

- **范围与源码提交**：
  - `46414a5`：修复论道与消息中 LaTeX 源码裸露（用户反馈“斜杠命令”）：vendor KaTeX 0.16.47（MIT，含 LICENSE 与 20 个 woff2 字体），在转义优先的 markdown 管线中支持行首 `\[...\]`/`$$...$$` 展示公式与 `\(...\)`/`$...$` 行内公式（pandoc 式货币守卫，金额不误判；代码块/行内代码不渲染；非法公式回退原文；避开 lookbehind 兼容老 iOS Safari）；Python 核心与 Electron 壳 `/static/` 路由支持带穿越防护的嵌套路径并修正 woff2 MIME；侧边栏品牌标识内边距调整，左边缘与下方导航图标对齐（x=20）、不再紧贴窗口角落。
  - `f55054e`：递增发布版本至 `AnY 2.8.72` / `CLI 2.8.62`（`RUNTIME_ABI = 1`、`API_REVISION = 3` 不变），同步 `bridge/version.py`、`pyproject.toml`、Tauri / Electron 配置、Inno 安装脚本与 `website/cli-release.json`。CLI 为同步发布，终端行为无变化。
  - `17e0e37`：同步官网 `update.json`、下载页/首页/support/macOS/CLI/capabilities/mcp 页面及静态资源缓存版本。
  - 标签 `v2.8.72`、`cli-v2.8.62`、`v2.8.72-bundle`、`v2.8.72-macos-electron` 均指向 `f55054e`。**注意：一次 push 多个标签不会触发 GitHub Actions，已删除后逐个重推才触发**，后续发布务必逐个推送。
- **发布前验证**：本地按文件独立运行并通过 `test_math_rendering`（6）、`test_frontend_runtime`（41）、`test_harness_ui`、`test_multiroom`（20）、`test_devices`（35）、`test_meeting_navigation`（10）、`test_ui_ux_batch2/3`、`test_app_bundle_build`、`test_desktop_shell`；本机起隔离实例实机截图核对：展示公式居中排版（ℝ³、下标、≤、ε 正确）、金额与代码保持原文、logo 与导航图标对齐。Windows CI 通过静态检查、`tests/run_all.py` 全量回归、CLI 独立托管 Python 烟测、Electron 窗口/恢复/安装保留数据与 MSIX 构建校验。
- **已验证并发布的跨平台渠道与 GitHub Release**：
  - **Windows（未签名，[v2.8.72-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.72-unsigned-windows)）**：[Windows 构建 `48934465191`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48934465191) 成功；[Windows 发布 `48935378648`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48935378648) 通过从 `v2.8.71-unsigned-windows` 到 `2.8.72` 的真实覆盖安装/数据保留升级测试：
    - `AnY-Setup-2.8.72.exe`：`157638212` 字节，SHA-256 `14d92c31521267b84aecce172c8c675515cdd2e2a295cad9d3a16cbb90cc2e80`
    - `AnY-Desktop-2.8.72-win64.zip`：`175804561` 字节
    - `AnY-Portable-2.8.72.exe`：`16095007` 字节，SHA-256 `e374fb36c9c26cba91b9e7208ec789175e5c866255852b29c7173687e982642e`
    - `AnY-2.8.72-win64.zip`：`15844181` 字节
    - `AnY-App-2.8.72.zip`：`1522693` 字节，SHA-256 `632f3f481de53a656c8faf28982afe2b4b5b8abf0d16578096b303142d47e996`
    - `AnY-Member-2.8.72.zip`：`412104` 字节
  - **macOS Apple Silicon 与 Intel（[v2.8.72-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.72-macos-electron)）**：[macOS 构建 `48934469786`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48934469786) 双架构成功；[macOS 发布 `48935387572`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48935387572) 成功。安装包为 ad-hoc 签名、尚未 Apple 公证：
    - `AnY-2.8.72-macOS-arm64.dmg`：`137995442` 字节，SHA-256 `871625d05840564cdb85a34912e2ef8ac25694c168c9a3bcba70f037836319e2`
    - `AnY-2.8.72-macOS-arm64.zip`：`133305484` 字节，SHA-256 `f3a13924cb79299abe0fba751af9d3d28fbcda140c3c2e3366865247f96a8915`
    - `AnY-2.8.72-macOS-x86_64.dmg`：`144780637` 字节，SHA-256 `f57d5fd8921148ddac2d6f17e06913f426fe7df2434cb04d82f842e10e88b213`
    - `AnY-2.8.72-macOS-x86_64.zip`：`140071808` 字节，SHA-256 `83466c88fcceed3dcaff1bee3b0df02e1abfd914180ddd60cb0b91db90eb1483`
    - `AnY-2.8.72-macOS-Python.zip`：`2723819` 字节，SHA-256 `2fe37a4b88a9509282286f90b3267651841ed5e83bf0620f1274c788074c1935`（官网消费此 CI 校验产物）
  - **轻量热更业务包（[v2.8.72-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.72-bundle)）**：[Bundle 发布 `48934371414`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48934371414) 成功，`AnY-App-2.8.72.zip` `1522693` 字节，SHA-256 `632f3f481de53a656c8faf28982afe2b4b5b8abf0d16578096b303142d47e996`（较 2.8.71 增加约 346KB，为 KaTeX vendor）；实测包内含 `static/vendor/katex/` 与 `VERSION = "2.8.72"` / `CLI_VERSION = "2.8.62"`。
  - **CLI（`cli-v2.8.62`，四端通过）**：[CLI CI `48934352129`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48934352129) 中 Ubuntu（含 Docker 隔离测试）、Windows、macOS Apple Silicon、macOS Intel 全部成功。官网 `cli/current.json` 指向 commit `f55054ea8ce11281d2c1b81a28c51ddc146c9494`，线上 `any-cli-f55054ea8ce11281d2c1b81a28c51ddc146c9494.tar.gz` 为 `1076976` 字节，SHA-256 `2b9ba3e83fc984e77b4f6317289265b5d9353648cc89086f650d22ce0ba870a9`，实测内含 `CLI_VERSION = "2.8.62"`。
  - **MCP / companion（[v2.8.72](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.72)）**：统一签名发布通道 `publish-release.yml` 强制要求 Windows 受信时间戳签名（run `48935392517` 按预期拒绝未签名产物），沿用上轮模式在本机用 `packaging/build_macos_python.py` 与 `packaging/build_mcp.py` 构建并手动创建 companion Release：携带 `AnY-MCP-2.8.72.zip`（`27794` 字节，SHA-256 `3d37c34e81e50790ce9710d1cd8e7c266ff4c0fd54e2207b80aa6ff128f290e2`）、本机构建的 macOS Python 源码包、构建报告与 SHA256SUMS。签名通道 run `48934334488` 内 `cli-linux` 与 macOS 双架构 job 均成功，`windows / build` 因缺 `ANY_SIGN_*` 配置按预期失败。
- **官网同步与线上复核**：[Pages 部署 `48935885446`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48935885446) build+deploy 成功（assemble 门禁通过说明 update.json 哈希与 Release 资产一致）。本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测：
  - `update.json`：`version = 2.8.72`、`portable = 2.8.72`、`bundle = 2.8.72`、`macos_version = 2.8.72`；`macos-update-arm64.json` / `macos-update-x86_64.json` 均为 `version = 2.8.72`、`bundle = 2.8.72`。
  - 下载线上 `downloads/AnY-App-2.8.72.zip` 校验大小/SHA-256/zip 完整性及内部版本通过，确认包含 `static/vendor/katex/`；下载线上 CLI tar.gz 校验大小/SHA-256/内部版本通过；`downloads/AnY-MCP.zip` 可下载（`27794` 字节）。
  - `HEAD` 确认 `AnY-Setup-2.8.72.exe`（`157638212`）、`AnY-Portable-2.8.72.exe`（`16095007`）、`AnY-macOS-arm64.dmg`（`137995442`）、`AnY-macOS-x86_64.dmg`（`144780637`）、`AnY-macOS-Python.zip`（`2723819`）均 200 且大小一致；`index.html`、`download.html`、`support.html`、`cli.html` 均 200 并展示 2.8.72。
- **签名状态**：Windows 安装包未签名、macOS 未公证，与官网文案一致；未绕过签名门禁。

## AnY 2.8.71（Windows / macOS / 热更业务包 / MCP）/ CLI 2.8.61 · 空白工作台与 AnY 安全协作设置（2026-12-12）

- **范围与源码提交**：
  - `3c2bb74`：空项目/删除最后会话后落到干净的空白工作台，不再插入「创建一个会话」式引导；扩展设置面板基础能力。
  - `422b120`：设置信息架构改为围绕 AnY 的工作台、协作、安全、本地数据与远程协同，而非照搬 Claude。
  - `f3b7e08`：让 AnY 特有设置真实生效：文件护栏时长、非 Git 目录执行策略、邀请默认有效期/权限（Web / API / CLI）、本地数据导出（凭据字段脱敏）、回收站保留策略与主机协作/执行设置重置。
  - `e5b650c`：递增发布版本至 `AnY 2.8.71` / `CLI 2.8.61`（`RUNTIME_ABI = 1`、`API_REVISION = 3`），同步 `bridge/version.py`、`pyproject.toml`、Tauri / Electron 配置、Inno 安装脚本与 `website/cli-release.json`；修复版本同步、静默异常约束与审批超时测试。发布标签 `v2.8.71`、`cli-v2.8.61`、`v2.8.71-bundle`、`v2.8.71-macos-electron` 均指向该提交。
  - `5d113af`：修复 `publish-macos-electron.yml` 对 macOS 双架构 job 名称排序的校验（实际 `sort` 顺序为 `macos-15, arm64` 在前），只影响发布流水线，不改变产品代码。
  - `26ea156`：同步官网 `update.json`、CLI 元数据、下载页/首页/support/macOS/CLI 页面及静态资源缓存版本。
- **发布前验证**：本地按文件独立运行并通过 `test_app_settings`（5）、`test_guard_mcp`（19）、`test_workdir`（14）、`test_multiroom`（20）、`test_harness_ui`（9）、`test_frontend_runtime`（41）、`test_invites`（18）、`test_connections`（16）及 CLI 分享命令定向测试；相关 Python `py_compile`、JS `node --check` 与 `git diff --check` 通过。Windows CI 中还通过静态检查、`tests/run_all.py` 全量回归、CLI 独立托管 Python 烟测、Electron 窗口/恢复/安装保留数据与 MSIX 构建校验。
- **已验证并发布的跨平台渠道与 GitHub Release**：
  - **Windows（未签名，完整通过并发布 [v2.8.71-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.71-unsigned-windows)）**：[Windows 构建 `48923213472`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48923213472) 成功；[Windows 发布 `48923922185`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48923922185) 通过从 `v2.8.69-unsigned-windows` 到 `2.8.71` 的真实覆盖安装/数据保留升级测试。构建报告显示 `signed=false`、安装/便携/桌面 exe 均 `NotSigned`，`python_regression`、`electron_window_smoke`、`installer_data_retention`、`unsigned_installer_smoke`、`unsigned_installer_previous_upgrade` 均为 true：
    - `AnY-Setup-2.8.71.exe`：`156962614` 字节，SHA-256 `9509426b6c494bc43f50a141067a3513212a350f8eee629cb77aeef5ad11030b`
    - `AnY-Desktop-2.8.71-win64.zip`：`175111286` 字节，SHA-256 `d4336d86285ec1b72e21b2b65822200a9641dcad12d49ef7b6e9e99b374e5f3f`
    - `AnY-Portable-2.8.71.exe`：`15751417` 字节，SHA-256 `31e83daa9c70f598150844d4fd0cc90f49be1a3ef3035dae8fcde6040aeef701`
    - `AnY-2.8.71-win64.zip`：`15501365` 字节，SHA-256 `318466b4e50b88b69e80eb67dc000c0cf8ed263866bb04193f9eef02084cdf18`
    - `AnY-App-2.8.71.zip`：`1176697` 字节，SHA-256 `a6855fee471806262dd94dd1c12e3a759074c2bf662eb1d40d3088707a9cadcf`
    - `AnY-Member-2.8.71.zip`：`411867` 字节，SHA-256 `11a528ca73f0dfef9931d2dd53eb28e886e322c848fed62b6c488d3c338d33ed`
  - **macOS Apple Silicon 与 Intel（[v2.8.71-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.71-macos-electron)）**：[macOS 构建 `48923222603`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48923222603) 双架构成功；首次发布 `48924041285` 被 job 名称排序校验挡住，修复后 [macOS 发布 `48924209023`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48924209023) 成功。安装包为 ad-hoc 签名、尚未 Apple 公证：
    - `AnY-2.8.71-macOS-arm64.dmg`：`137373923` 字节，SHA-256 `e4a8417dfcfe4cc1779950d107962f7b083e023e4835132dfcf3c0d1b92fd828`
    - `AnY-2.8.71-macOS-arm64.zip`：`132617366` 字节，SHA-256 `93339683c7047d53b0cd5f66c7a4f4e16cafd8df1ec8450b63b2e8b88236f5a9`
    - `AnY-2.8.71-macOS-x86_64.dmg`：`144078923` 字节，SHA-256 `8b1b2a683c8f95df3ea25c10bec4a7739a63e8e074335ddf620936de460d928d`
    - `AnY-2.8.71-macOS-x86_64.zip`：`139384043` 字节，SHA-256 `eef752679517288c6c0353c1c78d1ce2e4d906380a9e48ee55171d86c188b8b0`
    - `AnY-2.8.71-macOS-Python.zip`：`2377697` 字节，SHA-256 `1e02cba488b301013345c0026d93b608f67931d3937c96c392e08566fc483cc4`
  - **轻量热更业务包（[v2.8.71-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.71-bundle)）**：[Bundle 发布 `48923250393`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48923250393) 成功，`AnY-App-2.8.71.zip` 为 `1176697` 字节，SHA-256 `a6855fee471806262dd94dd1c12e3a759074c2bf662eb1d40d3088707a9cadcf`，`api_revision=3`、`runtime_abi=1`。
  - **CLI（`cli-v2.8.61`，四端通过）**：[CLI CI `48922458709`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48922458709) 中 Ubuntu（含 Docker 隔离测试）、Windows、macOS Apple Silicon、macOS Intel 全部成功。官网 `cli/current.json` 指向 commit `e5b650ccff90cfb476a15fd4b4ff21d459c8401a`，线上 `any-cli-e5b650ccff90cfb476a15fd4b4ff21d459c8401a.tar.gz` 为 `732053` 字节，SHA-256 `e7bef23fd2228599944d4152bd3bb1001f147c4c3a5329d08aabfb6c0c2659fd`。
  - **MCP / companion（[v2.8.71](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.71)）**：因统一签名 Release 通道缺少签名配置，本轮用 `v2.8.71` companion Release 携带当前 MCP 包；官网实际消费 `AnY-MCP-2.8.71.zip`（`27794` 字节，SHA-256 `c910dde8f7ddde584f20077fe9cb621d34874547bf9c3dc926b6fb174e95a021`）。macOS Python 源码包的官网下载来自 `v2.8.71-macos-electron` 中经 CI 校验的同名产物。
- **签名与失败标签说明**：`v2.8.70` 首次正式发布尝试因安装器版本残留、异常卫生测试和审批超时测试失败而未发布，未覆盖该标签。`v2.8.71` 的统一签名 Release run `48922416351` 中 Windows 构建和测试已通过，但 `ANY_SIGN_ENDPOINT`、`ANY_SIGN_ACCOUNT`、`ANY_SIGN_PROFILE`、`ANY_SIGN_CLIENT`、`ANY_SIGN_TENANT`、`ANY_SIGN_SUBSCRIPTION` 均为空，签名门禁按预期失败；本轮沿用项目既有、已验证的 `*-unsigned-windows` 正式下载通道，没有绕过或伪造签名。Windows 安装包未签名、macOS 安装包未公证，官网文案已明确提示。
- **官网同步与线上复核**：[Pages 部署与校验 `48924606626`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48924606626) 通过 `build`、`deploy`、`Verify the live macOS manifests and downloads` 与 `Verify the live Windows packages and CLI archive`。本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测：
  - `update.json`：`version = 2.8.71`，Windows 安装包大小/哈希与 Release 一致；`portable = 2.8.71`、`bundle = 2.8.71`（`1176697` 字节，SHA-256 `a6855fee471806262dd94dd1c12e3a759074c2bf662eb1d40d3088707a9cadcf`）。
  - `macos-update-arm64.json` / `macos-update-x86_64.json`：均为 `version = 2.8.71`、`bundle = 2.8.71`，DMG 哈希与 Release 一致。
  - 下载线上 `downloads/AnY-App-2.8.71.zip` 校验大小、SHA-256、zip 完整性及内部 `VERSION = "2.8.71"` / `CLI_VERSION = "2.8.61"` 通过；下载线上 CLI tar.gz 校验大小、SHA-256 和内部 CLI 版本通过；下载线上 `AnY-MCP.zip` 校验 SHA-256 与 zip 完整性通过。
  - `HEAD` 确认 `downloads/AnY-Setup-2.8.71.exe`（`156962614`）、`downloads/AnY-Portable-2.8.71.exe`（`15751417`）、`downloads/AnY-macOS-arm64.dmg`（`137373923`）、`downloads/AnY-macOS-x86_64.dmg`（`144078923`）、`downloads/AnY-macOS-Python.zip`（`2377697`）均为 200 且大小一致；`/index.html`、`/download.html`、`/support.html`、`/cli.html` 均为 200 并展示 2.8.71 / CLI 2.8.61。


## AnY 2.8.69（Windows + 热更业务包）/ CLI 2.8.60 · 全 Harness 退出保活与独立进程修复（2026-12-11）

- **范围与源码提交**：
  - `957847f`：实现所有 Harness 关闭 AnY 后保持后台继续工作（同时保留主动「停止」与消息「撤回」打断），修复独立进程与上下文相关疏漏：
    - `bridge/web.py`（`_stop_runtime`）：`ROUNDTABLE_KEEP_DETACHED_ON_EXIT` 默认保留独立后台任务（`!= "0"`），退出 AnY 时只执行 `detached_jobs.begin_shutdown()` 脱离观察，不再调用 `room.stop_ais()` 或 `detached_jobs.cancel_jobs(room)`。
    - `bridge/detached_jobs.py`、`bridge/acp.py`、`bridge/agents.py`：将 `DETACH_DRIVERS` 扩充至 `{"cli", "codex", "claude", "acp", "http", "bridge"}`；`spawn_job` 向下游子进程透传当前 `ROUNDTABLE_LOG_DIR`、权限快照、执行端绑定、预计算 Claude 插件列表及 `session_named` 标记；补回 `_DetachedRoomProxy` 的生图外发白名单（`allow_send_paths`）、`answer_delta` / `tool` / `live` 流式转发与 `.pop()` 语义、ACP `configOptions`/配置接受状态回写，以及 `_reattach_watcher` 收尾时的 `turn_ready.notify_all()` 与 `guard.guard.release_turn((room.id, ai))`。
    - `bridge/common.py`、`bridge/presets/cursor.json`、`bridge/room.py`：`mentions()` 过滤 Markdown 围栏/行内代码块及邮箱、`-`/`/`/`. ` 连接词；`cursor.json` 从 `"full"` 改为 `"delta"`（`grok.json` 保持 `"full"`）；`build_prompt` 在 `rebuilding` 与无 `session_id` 回退分支补齐 `[-MAX_CONTEXT:]`。
    - `desktop_shell/main.py`、`desktop_tauri/src-tauri/src/backend.rs`、`desktop_electron/main.cjs`：同步更新关闭确认提示文案（明确关闭窗口不会中断后台 AI）。
    - 本地按单文件独立进程全部通过：`test_detached_jobs`（7 项）、`test_server_runtime`（7 项）、`test_harness_bridge`（16 项）、`test_acp`（15 项）、`test_rt`（13 项）、`test_desktop_shell`（37 项），以及 Tauri `cargo test`（8 项）。
  - `441ad41`：递增发布版本至 `AnY 2.8.69` / `CLI 2.8.60`（`RUNTIME_ABI = 1`、`API_REVISION = 3`），同步 `bridge/version.py`、`pyproject.toml`、`desktop_electron/package.json`、`desktop_electron/package-lock.json`、`desktop_tauri/src-tauri/tauri.conf.json`、`packaging/any-desktop.iss`、`packaging/any.iss` 与 `website/cli-release.json`。
  - `6224e8b`：对齐 `tests/test_owner_lifecycle.py`（退出默认保留后台 worker）与清理 `tests/test_detached_jobs.py` 中的插件预热缓存（`test_owner_lifecycle` 12 项与 `test_detached_jobs` 7 项本地复验通过）。
  - `f66b814`：在 `.github/workflows/build-macos.yml`、`.github/workflows/publish-macos-electron.yml` 与 `.github/workflows/release-cli.yml` 中将 `macos-26` 切换为 `macos-15`。
  - `66f2a48`：同步 `website/update.json` 与官网页面（Windows `2.8.69`、热更业务包 `2.8.69`、CLI `2.8.60`、静态资源 `?v=2.8.69`；`macos_version` 暂保持已验证的 `2.8.68`）。
- **已验证并发布的跨平台渠道与 GitHub Release**：
  - **Windows（完整通过并发布 [v2.8.69-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.69-unsigned-windows)）**：
    - [Windows 构建 `48787630682`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48787630682) 通过静态检查、`tests/run_all.py` 全量回归、CLI 独立托管 Python 烟测、Electron 窗口/恢复/安装保留数据及 MSIX 构建校验；[Windows 发布 `48789197801`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48789197801) 通过 `v2.8.68-unsigned-windows -> 2.8.69` 真实升级测试并发布正式产物（未代码签名）：
      - `AnY-Setup-2.8.69.exe`：`156921688` 字节，SHA-256 `2016d4be3b0a7ac9f050c8ecf8076b1956545b452d2945a4c332dd3e6714b463`
      - `AnY-Desktop-2.8.69-win64.zip`：`175070525` 字节，SHA-256 `252fb55b5270d21104222e2284b34e20ac3b4e5178a0682e583719791acab53a`
      - `AnY-Portable-2.8.69.exe`：`15725116` 字节，SHA-256 `1e27daaa21fc5a32113cda49f4dde6fa22f3c1eeb1b759ed748602909120b3a5`
      - `AnY-2.8.69-win64.zip`：`15475733` 字节，SHA-256 `92002d394cad38d63e4483476218a945584193fae97a1c7676fa44fae8175176`
      - `AnY-Member-2.8.69.zip`：`405603` 字节，SHA-256 `8b76ea9e57a0ec4134cbc4da13a1730c195cf14399204b4dc955f8642700b900`
      - `AnY-App-2.8.69.zip`：`1157466` 字节，SHA-256 `2c0952749bc39977a390fddafe48a1ba7c5274c3d58b64ecfe3000c5e0501bf8`
  - **轻量热更业务包（[v2.8.69-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.69-bundle)）**：[Bundle 发布 `48787629234`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48787629234) 通过静态检查与 `tests/run_all.py` 全量测试，发布 `AnY-App-2.8.69.zip`（`1157466` 字节，SHA-256 `2c0952749bc39977a390fddafe48a1ba7c5274c3d58b64ecfe3000c5e0501bf8`）。
  - **CLI（`cli-v2.8.60`，部分平台通过）**：[CLI CI `48793105271`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48793105271)（基于 `f66b814`）中 `verify (ubuntu-latest)`（含 Docker 隔离测试）、`verify (windows-latest)` 与 `verify (macos-15-intel)` 三端通过；线上已发布 `cli/current.json` 指向 `f66b814c6fc61f97106a0ecfe38e70fb20f33d72`。
  - **macOS Intel（x86_64）Electron 构建验证通过**：[macOS 构建 `48787638588`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48787638588) 与 [`48793113778`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48793113778) 中的 `build (macos-15-intel, x86_64)` 均构建、DMG 校验与 Electron 窗口烟测通过。
- **阻塞与未完成渠道（如实记录）**：
  - **macOS Apple Silicon（`arm64`）桌面安装包（`v2.8.69-macos-electron`）与 CLI Apple Silicon CI**：因 GitHub Actions 托管 macOS arm64 Runner 容量不足，`macos-26` 与 `macos-15` 连续 3 次在排队 15 分钟后被平台自动取消（未进入 `Set up job`，GitHub API 提示 `Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times / The job was not acquired by Runner of type hosted even after multiple attempts`，涉及 `48787638588`、`48787629257`、`48793113778`、`48793105271`）。
  - **影响**：本轮未发布 `v2.8.69-macos-electron` Release；官网 `macos_version` 暂保持已验证的 `2.8.68` DMG，但 `macos-update-arm64.json` / `macos-update-x86_64.json` 已随本次更新下发 `bundle = 2.8.69`（`AnY-App-2.8.69.zip`），macOS 2.8.68 客户端可通过热更同步全部 `2.8.69` 后端修复，仅 `desktop_electron/main.cjs` 关闭提示文案需待 `v2.8.69-macos-electron` 补发；CLI 已完成 Linux / Windows / macOS Intel 验证，尚缺 Apple Silicon runner 实测。
  - **后续补发命令**：待 GitHub Actions macOS arm64 Runner 容量恢复后执行 `gh run rerun 48793113778 --failed` 与 `gh run rerun 48793105271 --failed`，通过后触发 `publish-macos-electron.yml`（`build_run=48793113778`, `source_tag=v2.8.69-macos-electron`），再同步 `website/update.json` 与 HTML 页面 `macos_version` 至 `2.8.69`。
- **官网同步与线上复核**：[Pages 部署与校验 `48796038982`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48796038982) 通过 `build`、`deploy`、`Verify the live macOS manifests and downloads` 与 `Verify the live Windows packages and CLI archive`；本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测全部一致：
  - `update.json`：`200`，`version = 2.8.69`（`156921688`）、`portable = 2.8.69`（`15725116`）、`macos_version = 2.8.68`、`bundle = 2.8.69`（`api_revision = 3`、`runtime_abi = 1`、`1157466` 字节，SHA-256 `2c0952749bc39977a390fddafe48a1ba7c5274c3d58b64ecfe3000c5e0501bf8`）。
  - `macos-update-arm64.json` 与 `macos-update-x86_64.json`：均为 `200`，`version = 2.8.68`、`bundle = 2.8.69`，SHA-256 与 Release 一致。
  - 下载线上 `downloads/AnY-App-2.8.69.zip` 校验 `1157466` 字节与 SHA-256 通过，确认包内含 `VERSION = "2.8.69"`、`ROUNDTABLE_KEEP_DETACHED_ON_EXIT", "1"` 与 `"acp"`。
  - `cli/current.json`：`200`，`version = 2.8.60`、`commit = f66b814c6fc61f97106a0ecfe38e70fb20f33d72`；下载 `cli/any-cli-f66b814c6fc61f97106a0ecfe38e70fb20f33d72.tar.gz`（`720300` 字节，SHA-256 `f97c3d4e6ee1d295367755a0a577df306353b0b2bf791f9fad759e5e81cd3cf8`）并验证内含 `CLI_VERSION = "2.8.60"`。
  - `HEAD` 确认 `downloads/AnY-Setup-2.8.69.exe`（`156921688`）、`downloads/AnY-Portable-2.8.69.exe`（`15725116`）、`downloads/AnY-macOS-arm64.dmg`（`135869340`）、`downloads/AnY-macOS-x86_64.dmg`（`144022517`）、`downloads/AnY-macOS-Python.zip`（`2354871`）、`downloads/AnY-MCP.zip`（`24830`）及 `/index.html`、`/download.html`、`/support.html`、`/cli.html` 均为 `200`。

## AnY 2.8.68 全平台安装包与业务热更包 / CLI 2.8.59 · 论道有效讨论轮数与顶部可折叠状态栏（2026-12-11）

- **范围与源码提交**：
  - `01c1757`：补充论道首轮盲等根因说明、修复与 `debate` 会话行为对齐。
  - `cc42b50`：实现**论道有效讨论轮数**与**顶部可折叠论道状态栏**（网页端、桌面端与 CLI `bridge/terminal.py` 同步）：
    - `bridge/debate.py`：新增 `min_effective_rounds` 可选参数（支持留空不限制），仅当至少 1 位 Agent 做出实质发言时计入 1 轮有效讨论；未达到最少有效轮数前提示词明确禁止 `【跳过】` / `【可总结】` 并要求无异议时从薄弱或边界角度补充；若仍全部跳过则单次自动追问（`_PROBE_FOLLOWUP`）并推进有效计数。
    - `index.html`、`static/app-chat.js`、`static/app-meeting.js`、`static/harness-ui.css`、`static/studio.css`、`bridge/terminal.py`：将原内嵌在聊天消息流中的大卡片改为聊天区顶部紧凑可折叠状态栏 `#debateBar` / CLI `#debate-bar`（包含进度、最少有效轮数输入、「展开主题与规则」折叠区、「继续论道 / 结束论道」按钮），消息流仅保留紧凑状态事件。
    - 补充/更新 `tests/test_debate.py`（16 项通过）、`tests/test_meeting_navigation.py`（10 项通过）、`tests/test_cli.py`（18 项通过）及相关前端测试。
  - `fc14e28`：统一递增发布版本至 `AnY 2.8.68` / `CLI 2.8.59`（`RUNTIME_ABI = 1`、`API_REVISION = 3`），同步 `bridge/version.py`、`pyproject.toml`、`desktop_electron/package.json`、`desktop_electron/package-lock.json`、`desktop_tauri/src-tauri/tauri.conf.json`、`packaging/any-desktop.iss`、`packaging/any.iss` 与 `website/cli-release.json`。
  - `a0bbdc8` & `989a84e`：修复 Windows CI 缺少 `textual`/`rich` 依赖且避免 `-e .` 生成未忽略 `.egg-info` 导致 `source_dirty: true` 的问题（`.github/workflows/release-windows.yml`）；修复 `macos-26` arm64 Electron 窗口首调 `/api/server/runtime` 的页面加载竞态并输出详细异常信息（`desktop_electron/tests/install-macos.cjs`）。
  - `c1c6ddf`：同步 `website/update.json` 与官网各 HTML 页面下载链接、版本号及静态资源缓存参数 `?v=2.8.68`。
- **跨平台构建、验证与 GitHub Release 状态（全平台齐全）**：
  - **Windows（完整通过并发布 [v2.8.68-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.68-unsigned-windows)）**：
    - [Windows 构建 `48750077053`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48750077053) / [最终干净构建 `48753179858`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48753179858) 通过静态检查、`tests/run_all.py` 全量回归、CLI 独立托管 Python 烟测、Electron 窗口/恢复/安装保留数据及 MSIX 构建校验（`source_dirty: false`）；[Windows 发布 `48754778659`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48754778659) 通过 `v2.8.65-unsigned-windows -> 2.8.68` 真实升级测试并发布正式安装包（未代码签名）：
      - `AnY-Setup-2.8.68.exe`：`156915366` 字节，SHA-256 `c7dc8578d32b6fd39eef9ec03ffb22ed4bfe70f4bfd8a7ce9e87ce1c6642f664`
      - `AnY-Desktop-2.8.68-win64.zip`：`175064187` 字节，SHA-256 `178c8b714f345ca9149d3a1aa190219fb251a9aaafd0cd6b73748b97e553b543`
      - `AnY-Portable-2.8.68.exe`：`15718947` 字节，SHA-256 `e83581593fae2ea26cdf36ef7c6655dc21b579bc2bacc8ac694ed6de73ab81fe`
      - `AnY-2.8.68-win64.zip`：`15468937` 字节，SHA-256 `5850452777b5153d9deb543ea8dd6404bfe49f6feabcdbd0b2ce8bc6a0430d33`
      - `AnY-Member-2.8.68.zip`：`403779` 字节，SHA-256 `3fe49fe5ddcd09f2ebc7b021aa3abb6b93006f0ba58d60e1a80f5d049d590cf8`
      - `AnY-App-2.8.68.zip`：`1153817` 字节，SHA-256 `0ca8606df5902e2466baee104b26f2b6a8d7c68f5e924b82319c274fc67206b8`
  - **macOS 双架构 Electron（Apple Silicon + Intel + Python 源码包，完整通过并发布 [v2.8.68-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.68-macos-electron)）**：
    - [macOS 构建 `48750083453`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48750083453) 同时通过 `macos-26 (arm64)` 与 `macos-15-intel (x86_64)` DMG 校验、安装与 Electron 窗口/账号/CLI 一致性烟测；[macOS 发布 `48751721428`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48751721428) 发布全部双架构与源码包附件（ad-hoc 签名，未经 Apple 公证）：
      - `AnY-2.8.68-macOS-arm64.dmg`：`135869340` 字节，SHA-256 `9a599aca3aef089fa3ea5636bd506b444e1eab6f08af24b1fca6945737b4b326`
      - `AnY-2.8.68-macOS-arm64.zip`：`131180567` 字节，SHA-256 `86c5de17bee677d1711e7a819b71b46bed05845a942f3718f8d4ba6550974cfd`
      - `AnY-2.8.68-macOS-x86_64.dmg`：`144022517` 字节，SHA-256 `44966f248cb6dd1f1d8642f2e75a8c8b59d281d1957cdb34ae81431b584c6bab`
      - `AnY-2.8.68-macOS-x86_64.zip`：`139335578` 字节，SHA-256 `ae838b079065de3b0fa7f4ee0b1f43d6a2a49c1041a499847dcfabc2db2c5496`
      - `AnY-2.8.68-macOS-Python.zip`：`2354871` 字节，SHA-256 `765cb559e64dbd9e6f6ec5b895a8ac34b6f72a346d442052336a22ebc896beae`
  - **轻量热更业务包（[v2.8.68-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.68-bundle)）**：[Bundle 发布 `48748628885`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48748628885) 通过全部检查并发布 `AnY-App-2.8.68.zip`（`1153817` 字节，SHA-256 `0ca8606df5902e2466baee104b26f2b6a8d7c68f5e924b82319c274fc67206b8`）。
  - **CLI（`cli-v2.8.59` 四端全部通过）**：[CLI CI `48748629188`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48748629188) 在 `ubuntu-latest`（含 Docker 隔离干活）、`windows-latest`、`macos-26`（Apple Silicon）与 `macos-15-intel` 四端全部通过。
- **官网同步与线上复核**：[Pages 部署与校验 `48755416882`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48755416882) 通过 `build`、`deploy`、`Verify the live macOS manifests and downloads` 与 `Verify the live Windows packages and CLI archive`；本机直连 `https://lugen4570-hash.github.io/AnY_Agents_and_You/` 实测全部一致：
  - `update.json`：`200`，`version = 2.8.68`（`156915366`）、`portable = 2.8.68`（`15718947`）、`macos_version = 2.8.68`、`bundle = 2.8.68`（`api_revision = 3`、`runtime_abi = 1`、`1153817` 字节，SHA-256 `0ca8606df5902e2466baee104b26f2b6a8d7c68f5e924b82319c274fc67206b8`）。
  - `macos-update-arm64.json` 与 `macos-update-x86_64.json`：均为 `200`，`version = 2.8.68`、`bundle = 2.8.68`，大小与 SHA-256 与 Release 完全一致。
  - 下载线上 `downloads/AnY-App-2.8.68.zip` 校验 `1153817` 字节与 SHA-256 通过，确认包内 `bridge/debate.py` 含 `min_effective_rounds` 且 `index.html` 含 `debateBar`。
  - `cli/current.json`：`200`，`version = 2.8.59`、`commit = fc14e284ccb67e33d7db02485e8dd00d8cb45276`；下载 `cli/any-cli-fc14e284ccb67e33d7db02485e8dd00d8cb45276.tar.gz`（`718653` 字节，SHA-256 `7a3a1452aa0838783f028ce806bb1056577527901f2f9c82b9f15179beac0218`）并验证内含 `CLI_VERSION = "2.8.59"`。
  - `HEAD` 确认 `downloads/AnY-Setup-2.8.68.exe`（`156915366`）、`downloads/AnY-Portable-2.8.68.exe`（`15718947`）、`downloads/AnY-macOS-arm64.dmg`（`135869340`）、`downloads/AnY-macOS-x86_64.dmg`（`144022517`）、`downloads/AnY-macOS-Python.zip`（`2354871`）、`downloads/AnY-MCP.zip`（`24830`）及 `/index.html`、`/download.html`、`/support.html`、`/cli.html` 均为 `200`。

## AnY 2.8.67 业务热更包 / CLI 2.8.58 · 远程接入三档收拢与去除通用 Tailscale 文案（2026-12-11）

- **范围与源码提交**：
  - `9e57bf7`：按用户确认将「设置 → 网络与访问 → 远程接入模式」收拢为 **仅本机 / 私有网络 / 自建部署（默认，二级切换自动直连或自定义域名反代） / AnY 加密云中继（即将上线）** 三档结构，保持后端 `NETWORK_MODES` 与现有配置完全兼容；移除桌面端设置、引导中心（`static/guide-center.js`）、接入向导（`static/connections.js`）、后端模式描述（`bridge/network_settings.py`）、CLI 帮助与文档（`bridge/cli.py`、`docs/CLI.md`、`website/cli.html`）通用文案中的 `Tailscale` 字样，并补充 `tests/test_devices.py` 与 `tests/test_harness_ui.py` 回归测试。
  - `b05bd68`：递增业务包版本至 `2.8.67`、CLI 至 `2.8.58`（`RUNTIME_ABI = 1`、`API_REVISION = 3`，Windows 底座沿用 `2.8.65`、macOS 底座沿用 `2.8.66`），同步 `pyproject.toml`、`desktop_electron/package*.json`、`tauri.conf.json`、`packaging/any*.iss` 与 `website/cli-release.json`。
  - `06bd720`：同步 `website/update.json`（`bundle = 2.8.67`）及官网页面版本与静态缓存参数。
- **跨平台构建、验证与 GitHub Release 状态（全平台齐全）**：
  - **轻量热更业务包 `v2.8.67-bundle`（全量 769 项测试通过并发布）**：[Bundle 发布 `48712877791`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48712877791)（5m18s）在 `windows-latest` 通过前端语法检查、`desktop_electron/tests/bundle-hot-restart.cjs`、`packaging/check_runtime_abi.py`、定向 `mypy`（10 文件 0 问题）、`ruff` 与 `tests/run_all.py`（`769 tests; 0 failing modules`），并使用 `--source-ref HEAD` 生成与发布 [v2.8.67-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.67-bundle)（Windows `2.8.65` 安装版/便携版与 macOS `2.8.66` 双架构桌面版均按 `RUNTIME_ABI = 1` 自动热更至 `2.8.67`）：
    - `AnY-App-2.8.67.zip`：`1145113` 字节，SHA-256 `a6accd6caa8696d01c9fa25e6c12ba5d36a797eaa43ffc7a10d712f1c96398cd`
  - **CLI（`cli-v2.8.58` 四端全部通过）**：[CLI CI `48712878147`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48712878147) 跨 `ubuntu-latest`（含 Docker 隔离干活）、`windows-latest`、`macos-26`（Apple Silicon）与 `macos-15-intel` 四端全部通过。
- **官网同步与线上复核**：[Pages 部署与校验 `48713661235`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48713661235) 通过 `build`、`deploy`、`Verify the live macOS manifests and downloads` 与 `Verify the live Windows packages and CLI archive`；本机直连官网复核全部一致：
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json`：`200`，`version = 2.8.65`（`156832096` 字节）、`portable = 2.8.65`（`15672567` 字节）、`macos_version = 2.8.66`、`bundle = 2.8.67`（`api_revision = 3`、`runtime_abi = 1`、`1145113` 字节，SHA-256 `a6accd6caa8696d01c9fa25e6c12ba5d36a797eaa43ffc7a10d712f1c96398cd`）。
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/macos-update-arm64.json` 与 `macos-update-x86_64.json`：均为 `200`，`version = 2.8.66`，`bundle = 2.8.67`（SHA-256 与 `update.json` 一致）。
  - 下载线上 `/downloads/AnY-App-2.8.67.zip`（`1145113` 字节，SHA-256 校验通过）并验证包内 `static/harness-ui.js` 含三档 `networkScope` 且 `bridge/network_settings.py` 已移除通用 `Tailscale` 文案。
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json`：`200`，`version = 2.8.58`，`commit = b05bd68cc8bb301a6bea60563084792bb633d802`，下载归档核对 `713046` 字节、SHA-256 `6fe8ade41066b252fd9fde9e1bf8c80fbfbd243950d6ddeb5ec2a9eb74db68dd` 一致。
  - `HEAD` 确认 `/downloads/AnY-Setup-2.8.65.exe`（`156832096`）、`/downloads/AnY-Portable-2.8.65.exe`（`15672567`）、`/downloads/AnY-macOS-arm64.dmg`（`135843809`）、`/downloads/AnY-macOS-x86_64.dmg`（`144011260`）、`/downloads/AnY-macOS-Python.zip`（`2344908`）及 `/index.html`、`/download.html`、`/support.html`、`/cli.html` 均为 `200`。

## AnY 2.8.65 底座 + 2.8.66 业务包与 macOS 双架构 / CLI 2.8.57 · 轻量热更架构、弹窗控件修复与交互式引导中心全平台发布（2026-12-10 ~ 2026-12-11）

- **范围与源码提交**：
  - `c48b662` / `9c14c19` / `0fd51cb` / `6f1d406` / `e9c2c07` / `2f68b36` / `3234deb`：落地「方案 1 进阶」轻量增量更新体系，将 Electron + Python 运行时底座（`RUNTIME_ABI = 1`）与轻量应用包 `AnY-App-<ver>.zip`（约 1.1 MB）解耦：
    - **运行时 ABI 与引导加载器**（`bridge/version.py`、`bridge_boot.py`、`roundtable.py`、`bridge/common.py`、`bridge/web.py`）：纯标准库引导器校验 `BUNDLE.json`、`CHECKSUMS.json`、真实路径包容性与启动健康标记，失败自动递增尝试次数并回滚至上一可用代或内置底座；
    - **确定性打包与更新引擎**（`packaging/build_app_bundle.py`、`packaging/check_runtime_abi.py`、`bridge/pal/*`、`bridge/updater.py`）：Windows/macOS 冻结版优先按 `RUNTIME_ABI` 走轻量 `AnY-App` 热更新并支持 `portable` 便携版底座升级回退；
    - **Electron 壳热切换与前端反馈**（`desktop_electron/core.cjs`、`desktop_electron/main.cjs`、`static/update.js`）：解析当前激活代静态资源、完整校验文件 SHA-256、触发 `restarting` 态应用内核心重启与页面重连，`pages.yml` 与 `release-bundle.yml` 支持纯业务包发版。
  - `af2da8f`：修复弹窗内通用表单输入框样式规则将单选框/复选框宽度误拉满的问题（`static/app.css`、`static/harness-ui.css`、`tests/test_harness_ui.py`）。
  - `4b0a7e3`：版本递增至 `2.8.65` / `CLI 2.8.56`（统一 `bridge/version.py`、`pyproject.toml`、`desktop_electron/package*.json`、`tauri.conf.json`、`packaging/any*.iss`、`website/cli-release.json`），并在 `.github/workflows/publish-windows-preview.yml` 纳入 `AnY-App` 产物校验与上传。
  - `4f9780b` / `78129fc` / `1f862ce` / `0c01a91` / `345c64f`：在 `4b0a7e3` 之后合入设置内交互式引导中心与导览引擎（`static/guide-center.js`、`static/guide-center.css`、`static/harness-ui.js`、`index.html`）以及官网独立 CLI 全景文档（`website/cli.html`）与 `docs/CLI.md`/TUI 帮助互链；同步更新 `tests/test_frontend_runtime.py` 静态资产清单与版本一致性（`d619372`、`0c4c1c1`、`8386a0f`、`29c6cc4`、`8b760cb`、`3b03315`）。
  - `59a745d` / `e6261cc` / `959066a`：同步官网全部页面与 `website/update.json`（Windows 基础底座 `2.8.65`、热更业务包 `v2.8.66-bundle`、macOS 双架构 `v2.8.66-macos-electron`、CLI `2.8.57`），并将 `.github/workflows/release-cli.yml` 的 Apple Silicon 验证节点由持续排队超时的 `macos-15` 对齐至 `macos-26`。
- **跨平台构建、验证与 GitHub Release 状态（全平台齐全）**：
  - **Windows 基础底座 `2.8.65`（完整通过并发布）**：[Windows CI `48562348937`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48562348937) 通过静态检查、`run_all.py` 全量回归、CLI 独立托管 Python 烟测、Electron 窗口/恢复/安装保留数据及 MSIX 构建校验；[Windows 发布 `48564258471`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48564258471) 通过 `2.8.64 -> 2.8.65` 真实覆盖升级验证并发布 [v2.8.65-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.65-unsigned-windows)：
    - `AnY-Setup-2.8.65.exe`：`156832096` 字节，SHA-256 `729bac9355b0fe3d7fc13fc25040148774bfec8f891fb5ffc0edf798ac4b637e`
    - `AnY-Desktop-2.8.65-win64.zip`：`174977584` 字节，SHA-256 `04c61c53c30e5b68328de222701a404c30724d34b4ad62092941c9511cc76ba5`
    - `AnY-Portable-2.8.65.exe`：`15672567` 字节，SHA-256 `d4bab1b057ad0e659bd61381c3fbb5dedc1e85721695121ad19d011de1b30cc4`
    - `AnY-2.8.65-win64.zip`：`15422886` 字节，SHA-256 `79b58ca77b28a9086fa5da2db8f8c415064eea6c0134848f83d645e6d32c8aa0`
    - `AnY-App-2.8.65.zip`：`1109334` 字节，SHA-256 `4564a7c7a1ca89da002be354b979691b688b4fd75ee5a32cbd103930f448255e`
    - `AnY-Member-2.8.65.zip`：`400330` 字节，SHA-256 `ed58eefeac1af1d93af618d1ccf4ce3144f6fe550f3094a97602b8084da75c72`
  - **轻量热更业务包 `v2.8.66-bundle`（全量 769 项测试通过并发布）**：为把 `4b0a7e3` 之后合并的引导中心与 CLI 文档联动完整推送给已安装 `2.8.65` 的用户并验证增量发布链路，[Bundle 发布 `48583477933`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48583477933) 在 `windows-latest` 跑通全部静态检查、Electron 热切换测试、定向 `mypy`/`ruff` 与 `tests/run_all.py`（769 tests; 0 failing modules），并发布 [v2.8.66-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.66-bundle)：
    - `AnY-App-2.8.66.zip`：`1144037` 字节，SHA-256 `979680765e5483f26d9204db90081b4b734a8877e9001f813f98e3d24ed0c77b`
  - **macOS 桌面端 `2.8.66` 双架构（Apple Silicon 与 Intel 均已构建验证并发布）**：2026-12-11 补跑通过 [macOS 构建 `48600611165`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48600611165)（`build (macos-26, arm64)` `3m26s` + `build (macos-15-intel, x86_64)` `8m54s`，双架构均完成 CLI 托管 Python 烟测、DMG 校验、安装、签名检查与 Electron 窗口冒烟），并通过 [macOS 发布 `48701710003`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48701710003) 核对全部附件哈希后发布 [v2.8.66-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.66-macos-electron)（对应提交 `8a412a6`）：
    - `AnY-2.8.66-macOS-arm64.dmg`：`135843809` 字节，SHA-256 `f02d3307a216a7d0994ba7db63bbc6182a4942887d314345c7c5c7d15d1e3148`
    - `AnY-2.8.66-macOS-arm64.zip`：`131164645` 字节，SHA-256 `31b0d533f25308bf96d0f3434657afd1fe42e9b1b507cbd4eb3cd09785891046`
    - `AnY-2.8.66-macOS-x86_64.dmg`：`144011260` 字节，SHA-256 `b8c8a9725e32f64e6c568ca1e47d59fe45cfb7dab70302044723226da4e2b4d9`
    - `AnY-2.8.66-macOS-x86_64.zip`：`139317475` 字节，SHA-256 `7793eed299d56588f6a77ebc57a366b6fb99d540a6335f10b8ba595faadb081d`
    - `AnY-2.8.66-macOS-Python.zip`：`2344908` 字节，SHA-256 `228ce71e95cbc8ad35881b3e2521d233af92c0c496dc6a0b51376c26d395edf7`
  - **CLI（`cli-v2.8.57` 四端全部通过）**：原 tag 触发的 [CLI CI `48577523598`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48577523598) 中 `ubuntu-latest`（含 Docker 隔离干活）、`windows-latest`、`macos-15-intel` 已通过，而旧版 `macos-15` 节点连续排队 15 分钟超时；2026-12-11 在 `959066a` 将 `release-cli.yml` 的 Apple Silicon 节点对齐为 `macos-26` 后，[CLI CI `48703180839`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48703180839) 四端全部通过（`ubuntu-latest` `30s`、`windows-latest` `1m0s`、`macos-15-intel` `1m17s`、`macos-26` `1m18s`，含 Linux Docker 隔离干活与双架构 macOS 终端键盘交互测试）。
- **官网同步与线上复核**：2026-12-11 [Pages 部署与全量校验 `48701976092`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48701976092) 通过 `build`、`deploy`、`Verify the live macOS manifests and downloads` 与 `Verify the live Windows packages and CLI archive`；本机直连官网复核全部一致（确认线上 `AnY-App-2.8.66.zip` 已包含 `345c64f` 全部引导中心修复与 `flex: none` 舞台样式，线上 `/cli.html` 已包含 `CLI 2.8.57`、`56 个斜杠命令` 与 `local_only`，首页/下载页/支持页均已同步至 macOS `2.8.66` 且无残留 `2.8.63`）：
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json`：`200`，`version = 2.8.65`（`156832096` 字节，SHA-256 `729bac9355b0fe3d7fc13fc25040148774bfec8f891fb5ffc0edf798ac4b637e`），`portable = 2.8.65`（`15672567` 字节，SHA-256 `d4bab1b057ad0e659bd61381c3fbb5dedc1e85721695121ad19d011de1b30cc4`），`bundle = 2.8.66`（`api_revision = 3`、`runtime_abi = 1`、`1144037` 字节，SHA-256 `979680765e5483f26d9204db90081b4b734a8877e9001f813f98e3d24ed0c77b`），`macos_version = 2.8.66`，`macos_release = v2.8.66-macos-electron`；
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json`：`200`，`version = 2.8.57`，`commit = 3b03315648c939ef3d8c8dd6a5dc59cd3d1f59a1`，完整下载归档核对 `710796` 字节、SHA-256 `35f0364ddd564f2a3396e580a1798a3f50731a49d39465eea06d726d47b2e1cd` 一致；
  - 线上 `HEAD` 确认 `/downloads/AnY-Setup-2.8.65.exe`（`156832096`）、`/downloads/AnY-Portable-2.8.65.exe`（`15672567`）、`/downloads/AnY-App-2.8.66.zip`（`1144037`）、`/downloads/AnY-macOS-arm64.dmg`（`135843809`）、`/downloads/AnY-macOS-x86_64.dmg`（`144011260`）、`/downloads/AnY-macOS-Python.zip`（`2344908`）及 `/index.html`、`/download.html`、`/support.html`、`/cli.html` 均为 `200`。
- **说明（Store 与本地遗留目录）**：Windows MSIX 已在 `48562348937` 构建并校验通过，Microsoft Store 提审仍需配置 Partner Center secrets 后由 `publish-store.yml` 单独提交；工作区本地既有的未跟踪资料（`.agents/`、`design/`、`docs/brand/`、`reports/`、`any-ux-friction.txt` 等）按约定保持未上传。

## AnY 2.8.64 / CLI 2.8.55 · 多端设备用户登录、4 档网络模式、远程 CLI 直连与双栏 Harness 标签拆分发布（2026-12-10）

- **范围与源码提交**：
  - `2add428`：移除 Harness 接入中心弹窗顶栏多余的居中 `+ Harness 接入` 眉标；在 `bridge/catalog/agents.json`、`bridge/discovery.py`、`bridge/cli.py` 与 `static/connections.js` 拆分 `cli_label` / `desktop_label`（如 CLI 端显示 `Claude Code`，桌面端显示 `Claude Desktop`），避免组合标签串栏。
  - `390d8a5`：统一多端用户接入与重连体验（桌面端、远程 Web、CLI 主机端与远程 CLI 客户端同步落地）：
    - **后端双向 6 位验证码登录与重名处理**（`bridge/devices.py`、`bridge/web.py`）：新增 `POST /api/devices/request-login`、`GET /api/devices/pending`、`POST /api/devices/pending/approve`、`POST /api/devices/pending/reject`（5 分钟过期、IP 频控，列表不暴露验证码与哈希）；支持重名设备**替换并重连**（保留设备 ID 与既有派活权限、旧凭证失效）或自动编号新建（如 `iPhone (2)`）。
    - **4 档网络模式与未登录隐私收紧**（`bridge/network_settings.py`、`bridge/web.py`）：支持 `local_only`（仅本机，立即拦截远程请求）、`direct`（默认局域网/Tailscale 直连）、`custom_domain`（自定义域名/反向代理，统一对外主入口 `preferred_public_base`）与预留的 `cloud_relay`；检测 Tailscale 默认设备名（`laptop-...` 等）给出改名轻提示；收紧 `GET /api/server/info`，未登录外部请求不再泄露 `lan_url`、`tailscale_url`、`tailscale_serve_url` 或精确版本号。
    - **远程未登录页与游客协作重构**（`static/join.html`、`static/guest.css`、`static/enroll.html`）：未登录访问隐藏聊天区和未登录态的「申请隔离干活」，改为「设备用户登录 / 游客登录」双标签页；清历史后 10 秒 6 位码重连，紧急恢复密钥折叠在底部；游客进入具唤起权限会话后才以大白话展示「向房主申请让 `@Agent` 隔离干活」。
    - **桌面端「我的设备」大瘦身与设置分舱**（`static/connections.js`、`static/harness-ui.js`、`static/harness-ui.css`、`index.html`）：弹窗更名「我的设备」，置顶待确认登录卡片与重名选择、输入设备名实时重名提醒，移除桌面端无效的「恢复主机访问」裸链；新增顶部实时审批提醒横幅 `#devicePendingBanner`；新增 **设置 → 网络与访问** 标签页；将「生成恢复与审批密钥」和（仅登录云账号时显示的）「云账号主机登记与恢复」收纳至 **设置 → 账号与同步 → 紧急恢复（高级）**，将「执行设备（挂载远端 Agent）」收纳至 **设置 → Agent 与连接**。
    - **CLI / TUI 全线同步**（`bridge/cli.py`、`bridge/cli_remote.py`、`bridge/terminal.py`、`bridge/terminal_input.py`）：主机端新增 `any device pending|approve|reject|add`、`any network [status|mode|set-url]` 及 TUI `/device`、`/network` 与待审批通知；远程客户端新增 `any connect`（走同一套 6 位码流程，凭证存 `~/.any/hosts.json`）、`any hosts`、`any use`、`--host` 跨主机操作，以及 `any join` / `any guest rooms|messages|send` / `any leave` 游客命令。
  - `e980ede`：版本递增至桌面端 `2.8.64` / CLI `2.8.55`（`API_REVISION = 3`），消除改动文件新增 `mypy` 告警，同步 `pyproject.toml`、`desktop_electron/package*.json`、`tauri.conf.json`、`packaging/any*.iss` 与 `website/cli-release.json`。
  - `33f429a`：同步官网 Windows `2.8.64` 与 CLI `2.8.55` 下载链接及 `website/update.json`（macOS 在 Apple Silicon 节点恢复前诚实保持 `2.8.63`）。
- **跨平台构建、验证与 GitHub Release 状态**：
  - **Windows（完整通过并发布）**：[Windows CI `48507446038`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48507446038) 6m2s 全部通过（静态检查、`run_all.py` 全量回归、CLI 独立 Python 烟测、Electron 启动/恢复与安装保留数据验证、生产安装版与 MSIX 构建校验）；[Windows 发布 `48508500266`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48508500266) 2m2s 通过 `2.8.63 -> 2.8.64` 覆盖升级实测并发布 [v2.8.64-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.64-unsigned-windows)：
    - `AnY-Setup-2.8.64.exe`：`155158440` 字节，SHA-256 `e546679b24bdffa595f27c93496963704f137ab0032d2c83a9d20dfb25060945`
    - `AnY-Desktop-2.8.64-win64.zip`：`173169690` 字节，SHA-256 `83a155bb3dc78dbf0a8d8f5c1b8cb4e5968a9d34a99f9d8d5e0e845091985bc0`
    - `AnY-Portable-2.8.64.exe`：`13873895` 字节，SHA-256 `5a55bc0daabeb0a93ae02f70c82e07307623246c07f20f3c7b61cf549fd86b17`
    - `AnY-2.8.64-win64.zip`：`13626072` 字节，SHA-256 `5d3a86025486637216576422645c24ab4ee72ed50be8841061b18fe921ec7498`
    - `AnY-Member-2.8.64.zip`：`395931` 字节，SHA-256 `5c03f753394c923370ee5e39f5686c333811039d4a16477aae7e1f5532b767ff`
  - **CLI（`cli-v2.8.55` 三端已通过，Apple Silicon 运行器排队受阻）**：[CLI CI `48507444293`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48507444293) 中 `ubuntu-latest`（含 Docker 隔离干活）、`windows-latest`、`macos-15-intel` 三端全部通过；`verify (macos-15)` 连续两次因 GitHub Actions Apple Silicon 节点排队 15 分钟无可用机器被平台自动取消（0 步执行，非代码失败）。因 CLI 为纯 Python 归档，官网已发布 `2.8.55` 并完成完整 SHA-256 核验，待 Apple Silicon 节点恢复后可补跑 `gh run rerun 48507444293 --failed` 补齐 arm64 验签。
  - **macOS 桌面端（阻塞：Apple Silicon 节点排队受阻，暂未发布 `v2.8.64-macos-electron`）**：[macOS 构建 `48507453106`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48507453106) 中 `build (macos-15-intel, x86_64)` 已在 6m46s 完整通过 DMG 构建、校验与 Electron 窗口冒烟，但 `build (macos-26, arm64)` 连续两次因 GitHub Actions Apple Silicon 节点排队 15 分钟超限被平台自动取消（0 步执行）。因此本轮**未发布** `v2.8.64-macos-electron`，官网 `update.json`、`download.html`、`index.html`、`support.html` 保持 macOS 下载指向已验证的 `v2.8.63-macos-electron`。待 GitHub Actions Apple Silicon 队列恢复后，依次执行：`gh run rerun 48507453106 --failed` → `gh workflow run publish-macos-electron.yml --ref main -f build_run=48507453106 -f source_tag=v2.8.64-macos-electron` → 将 `website/update.json` 的 `macos_version`/`macos_release` 与官网 macOS 文案更新至 `2.8.64` 即可补齐。
- **官网同步与线上复核**：[Pages 部署与全量校验 `48512857422`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48512857422) 通过 `Assemble site`、`deploy-pages`、`Verify the live macOS manifests and downloads` 与 `Verify the live Windows packages and CLI archive`；本机直连官网复核全部一致：
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json`：`200`，`version = 2.8.64`，`size = 155158440`，SHA-256 `e546679b24bdffa595f27c93496963704f137ab0032d2c83a9d20dfb25060945`，`windows_release = v2.8.64-unsigned-windows`，`macos_version = 2.8.63`，`macos_release = v2.8.63-macos-electron`；
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json`：`200`，`version = 2.8.55`，`commit = e980ede5f185db8c75c70b31ac5f566022cac38d`，完整下载归档核对 `673082` 字节、SHA-256 `cd2a1d7e2accb2dbbb5eb3a919b3e305d9f5e9bc6b0600252410bb380a54c9f5` 一致；
  - 线上 `HEAD` 确认 `/downloads/AnY-Setup-2.8.64.exe`（`155158440`）、`/downloads/AnY-Portable-2.8.64.exe`（`13873895`）、`/downloads/AnY-macOS-arm64.dmg`（`134350164`，2.8.63）、`/downloads/AnY-macOS-x86_64.dmg`（`142451034`，2.8.63）、`/downloads/AnY-macOS-Python.zip`（`2258365`，2.8.63）均为 `200`；`/index.html`、`/download.html`、`/support.html` 均已生效。
- **说明（Store 渠道）**：Windows MSIX 已在 `48507446038` 构建并校验通过，Microsoft Store 提审仍需在配置好 Partner Center secrets 后由 `publish-store.yml` 单独提交。

## AnY 2.8.63 / CLI 2.8.54（含 2.8.61/2.8.62）· 统一双栏 Harness 接入、轻量配置、上下文窗口与 CLI 分享全平台发布（2026-12-09）

- **范围与源码提交**：
  - `94ab6b7`：
    - **上下文窗口自定义与参考上限（方案 1A）**：`bridge/model_catalog.py` 按「CLI 实测 > 用户自定义（单模型 / Agent 默认）> 本地元数据 > 主流模型族参考上限」解析上下文窗口并附来源标记（`reported/custom/metadata/reference`）；`bridge/room.py` 的 `ctx_info()` 动态回填历史 `window=None` 记录；`bridge/registry.py`、`bridge/agent_settings.py` 支持 `context_window` 与 `model_context_windows`；桌面端（`static/harness-ui.js`、`static/app-meeting.js`）与 TUI（`bridge/terminal.py`）明确区分「参考上限」「自定义上限」及无上限柔和虚线环提示。
    - **统一双栏「Harness 接入中心」**：`static/connections.js`、`static/harness-ui.css` 与 `static/harness-ui.js` 将联系人 `+`、设置 → Agent 管理、空房引导与 `/scan` 统一收口到同一双栏界面（顶部「↻ 一键扫描」+ 左栏桌面端 MCP/Bridge + 右栏 CLI 端/无 CLI 破冰 + 底部「＋ 自定义」折叠手动 CLI/ACP、其他设备 Harness、HTTP 服务），撤销原「本机/其他设备」「CLI/桌面端」前置选择墙；修复 `Qoder CLI` 重复映射与状态徽章拉宽样式。
    - **轻量单页配置 + 详细高级参数**：`static/agent-settings.js` 重构为顶部一键检测/一键写入 MCP 主卡片 + 基础表单 + 默认收起的详细高级参数折叠区（备用命令、启动参数、模型目录与单模型上下文窗口、默认权限、已有会话与心跳/超时）。
    - **CLI 同步**：`bridge/cli.py` 新增 `any agents` 子命令（`--scan` 按桌面端/CLI 端分组查看、`--verify` 一键验证、`--set-window` 设置上下文窗口、`--json`）。
  - `8098923`（`2.8.61` / `CLI 2.8.52`）：发布 [v2.8.61-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.61-macos-electron)；Windows `2.8.61` 发布（[48243176900](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48243176900)）在上传阶段遇到 `HTTP 403`，期间主分支并发合入 `4938cda`（`2.8.62` / `CLI 2.8.53`，新增 CLI 外部联系人配置、创建会话与 `/contact-add`/`/share` 命令）与 `2cead0e`（`2.8.63` / `CLI 2.8.54`，处理无效分享地址异常），随后完整发布 `2.8.63` / `CLI 2.8.54` 覆盖全部渠道并同步官网（`9a6671c`）。
- **跨平台构建、验证与 GitHub Release 状态（全平台齐全）**：
  - **Windows（完整通过并发布）**：[Windows CI `48244031901`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48244031901) 通过静态检查、`run_all.py`（733 项测试全部通过）、CLI 独立 Python 烟测、Electron 窗口与安装保留数据验证及 MSIX 构建校验；[Windows 发布 `48245007968`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48245007968) 通过 `2.8.60 -> 2.8.63` 覆盖升级实测并发布 [v2.8.63-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.63-unsigned-windows)：
    - `AnY-Setup-2.8.63.exe`：`155091228` 字节，SHA-256 `b3717f78118273bfd0569ae8572d2a6ef142f42c2e1e5a9896bb733b45e94770`
    - `AnY-Desktop-2.8.63-win64.zip`：`173102650` 字节，SHA-256 `5a7a4117b8344a21e2befc9c320e2befb1a4b4ecddd7310c3e428c064c4fc980`
    - `AnY-Portable-2.8.63.exe`：`13833277` 字节，SHA-256 `f7f7447ab407ef525ae1c95054ce60d38c117c2f909355d9cac9d2f266e751aa`
    - `AnY-2.8.63-win64.zip`：`13586577` 字节，SHA-256 `30e4ac198f14bf59eeadc3efb2690e1d636b3e28ca1fa56109f274d9ba31e432`
    - `AnY-Member-2.8.63.zip`：`379428` 字节，SHA-256 `2738756aea80c2fb621a78492dcb7b5bb6bcaf9df149bfcfbea10d94e9796557`
  - **macOS 双架构（Apple Silicon 与 Intel 均已构建验证并发布）**：[macOS 构建 `48244039105`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48244039105) 双架构均完成 DMG 构建、校验、安装与 Electron 窗口冒烟，并通过 [macOS 发布 `48245013350`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48245013350) 发布 [v2.8.63-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.63-macos-electron)：
    - `AnY-2.8.63-macOS-arm64.dmg`：`134350164` 字节，SHA-256 `47b72e72821fc8a0e5954482a5c27f70d66640607658898a39998b4cd9880c01`
    - `AnY-2.8.63-macOS-arm64.zip`：`129644339` 字节，SHA-256 `3b5fb5b29843f5ac576e14797b4d9a2004c3cdd5851311aaef49a573e25f160c`
    - `AnY-2.8.63-macOS-x86_64.dmg`：`142451034` 字节，SHA-256 `ed2054453974f6f4ec22aa267bdc6c2f87c31b282b6fb940b88b0d6991577069`
    - `AnY-2.8.63-macOS-x86_64.zip`：`137744134` 字节，SHA-256 `76cece62be2c17c018e4e9345b90745025184b1f701baa8089f9abd25ad70546`
    - `AnY-2.8.63-macOS-Python.zip`：`2258365` 字节，SHA-256 `f8967092a851e4c8a216bad37311b0e7439b49408a36bc6315e78f6b84228874`
  - **CLI（`cli-v2.8.54` 四端全部通过）**：[CLI CI `48244030507`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48244030507) 中 `ubuntu-latest`（含 Docker 隔离干活）、`windows-latest`、`macos-15`（Apple Silicon）与 `macos-15-intel` 四端全部通过。
- 本机通过新增 CLI 命令和交互终端专项测试、18 项访客邀请、31 项联系人访问、41 项网页运行及 6 项 CLI 安装与官网测试。改动模块通过静态检查，全库 mypy 仍报告旧版本已有的类型错误。[CLI 用法](CLI.md)
- **官网同步与线上复核**：[Pages 部署 `48245525318`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48245525318) 与 [全量下载校验 `48246617474`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48246617474) 均已通过。
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json`：`200`，`version = 2.8.63`，`size = 155091228`，SHA-256 `b3717f78118273bfd0569ae8572d2a6ef142f42c2e1e5a9896bb733b45e94770`，`macos_version = 2.8.63`，`macos_release = v2.8.63-macos-electron`；
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json`：`200`，`version = 2.8.54`，`commit = 2cead0e6f29e4789cb991c3352cc24f59384ee48`，完整下载归档核对 `648012` 字节、SHA-256 `64d9536f078aa477eb8a00ea5a77fb075fef3a61904d0673b93665c117d9ea8a` 一致；
  - 线上 `HEAD` 确认 `/downloads/AnY-Setup-2.8.63.exe`（`155091228`）、`/downloads/AnY-Portable-2.8.63.exe`（`13833277`）、`/downloads/AnY-macOS-arm64.dmg`（`134350164`）、`/downloads/AnY-macOS-x86_64.dmg`（`142451034`）、`/downloads/AnY-macOS-Python.zip`（`2258365`）均为 `200`，大小与 GitHub Release 一致。Pages 从官网下载 Windows 安装版、便携版、两个 macOS DMG 和 CLI 归档，逐个核对完整 SHA-256。本机另外完整下载并核对 macOS Python 包，也用官网归档在隔离目录安装了 CLI 2.8.54 并验证新增命令入口。官网首页、下载页和支持页均已更新至 2.8.63。
- **说明（Store 渠道）**：Windows MSIX 已在 `48244031901` 构建并校验通过，Microsoft Store 提审仍需在配置好 Partner Center secrets 后由 `publish-store.yml` 单独提交。

## AnY 2.8.60 / CLI 2.8.51 · 模型直显、全 Agent 上下文、交互精修与会话/项目筛选全平台发布（2026-12-08 ~ 2026-12-09）

- **范围与源码提交**：
  - `5217177`：所有 Agent（桌面端、CLI TUI、Agent 设置）移除「默认模型 / 跟随接入设置 / 由 Agent 决定 / 由程序决定 / 思考强度未回报」占位文案，直接显示具体生效模型与思考强度并支持后台去重自动拉取模型索引（`bridge/model_catalog.py`、`room.py`、`web.py`、`agent_settings.py`、`terminal.py` 及前端模型面板）；全 Agent 真实上下文采集与窗口上限元数据补齐（覆盖 Antigravity `step_update.usage`、Cursor `cacheReadTokens` + `cli-config.json` `272k`、OpenCode `limit.context`、Qoder CLI `-o json` + `context_usage_ratio`、Gemini、ACP、HTTP、Harness Bridge、桌面 MCP 与成员连接端）。
  - `1767c05`：侧边栏项目会话数量右对齐并与悬浮按钮平滑切换；设备配置补齐「连接有效期」设置（后端 `devices.configure` / `/api/devices/config` + 桌面端 `#devCfgTtl` + CLI `any device config --ttl`）并修复「只允许查看」复选框对齐；重构设置页「使用教学」排版覆盖 `#mbox h3` 巨型标题与双重套框；聊天顶栏成员胶囊升级为 18×18 SVG 上下文圆弧圈（满载闭合）+ 工作/空闲/断联内芯填充色 + 悬浮轻量浮窗 `#headerRosterPopover`（点击不再弹出配置大窗）。
  - `e16c632`：新增项目与会话多维筛选功能——桌面端侧边栏 `#roomFilterBtn` / `#roomFilterPanel` / `#roomFilterBar`（支持范围、状态/模式、指定项目、参与成员、排序与已归档直达）；CLI `any rooms` 新增 `-q/-p/-a/-m/-s/--only` 参数；TUI `Ctrl+R` 支持 `p:项目`、`@成员`、`m:work|discuss`、`s:running|archived|active|all` 结构化筛选。
  - `54a87e0` / `ddd926c`：版本递增至桌面端 `2.8.60` / CLI `2.8.51`（`API_REVISION = 3`），修复 CI 在无可选 `rich`/`textual` 依赖及无本机 CLI 环境下的 4 处单测隔离问题，并消除改动文件的 mypy 告警；`182184d` 同步 Windows/CLI 官网下载；`4d76766` 在 macOS 双架构补发后同步官网 macOS `2.8.60` 下载链接与 `website/update.json`。
- **跨平台构建、验证与 GitHub Release 状态（全平台齐全）**：
  - **Windows（完整通过并发布）**：[Windows CI `48077231075`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48077231075) 跑通静态检查、全量 62 模块回归测试、CLI 独立 Python 安装烟测、Electron 窗口与安装保留数据验证、MSIX 构建校验；[Windows 发布 `48078949851`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48078949851) 通过 `2.8.59 -> 2.8.60` 覆盖升级实测并发布 [v2.8.60-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.60-unsigned-windows)：
    - `AnY-Setup-2.8.60.exe`：`155062866` 字节，SHA-256 `8c70b656a7614ade1ea7d0954786ebf0c054a9749d3ab6bc214141e6c26b5c8a`
    - `AnY-Desktop-2.8.60-win64.zip`：`173073513` 字节，SHA-256 `cb89dbe093f362383c84ed8160c03bc62ecf52561224e15fdfc1c7cf748743ba`
    - `AnY-Portable-2.8.60.exe`：`13816488` 字节，SHA-256 `2b913f6d81ea75a8e5aabbd0ff3cb47995cae6d847c73db77c9e2df80cd8b808`
    - `AnY-2.8.60-win64.zip`：`13569467` 字节，SHA-256 `2d497dbd6ae19d6c3f92fbd939548e84eec3162524171a7a7a6d4e4b2366d116`
    - `AnY-Member-2.8.60.zip`：`374016` 字节，SHA-256 `c3a59a572ce0d83eb7b8142c498d8896acae80000c0686877839a21aaef3a7ce`
  - **macOS 双架构（Apple Silicon 与 Intel 均已构建验证并发布）**：2026-12-09 补跑通过 [macOS 构建 `48077244586`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48077244586)（`macos-26 arm64` 3m44s + `macos-15-intel x86_64` 5m32s，双架构均完成 DMG 校验、安装与 Electron 窗口冒烟），并通过 [macOS 发布 `48211574307`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48211574307) 核对全部附件哈希后发布 [v2.8.60-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.60-macos-electron)：
    - `AnY-2.8.60-macOS-arm64.dmg`：`134309466` 字节，SHA-256 `582fa2ace483a575f5e81f8860a9b3377cee127065d7cda8ad2232cd66fcb42a`
    - `AnY-2.8.60-macOS-arm64.zip`：`129614236` 字节，SHA-256 `d1b7ca1449d9abf8d18742851985f0d7ec9fcde06a98195429a1f00de0a09087`
    - `AnY-2.8.60-macOS-x86_64.dmg`：`142395056` 字节，SHA-256 `10331ba72acd4e5df948635a9f2dd5cf31e3e9dd2c98b448b1507e9a3be872d1`
    - `AnY-2.8.60-macOS-x86_64.zip`：`137713529` 字节，SHA-256 `c19f789467da71713d8bb52104bdabe04047142512f49a0dabf9f5c5cd4fb023`
    - `AnY-2.8.60-macOS-Python.zip`：`2240577` 字节，SHA-256 `a8add09e646ad61bf6cfc5c7cea33bb97455f395d9e00d94cdb4cf0d197f5d92`
  - **CLI（`cli-v2.8.51` 四端全部通过）**：[CLI CI `48077220750`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48077220750) 中 `ubuntu-latest`（含 Docker 隔离干活）、`windows-latest`、`macos-15-intel` 与 2026-12-09 补跑的 `macos-15`（Apple Silicon）四端全部通过。
- **官网同步与线上复核**：[Pages 部署与校验 `48211760571`](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48211760571) 部署并自动通过 macOS 清单与下载核验，本机直连官网二次复核全部通过：
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json`：`200`，`version = 2.8.60`，`size = 155062866`，SHA-256 `8c70b656a7614ade1ea7d0954786ebf0c054a9749d3ab6bc214141e6c26b5c8a`，`macos_version = 2.8.60`，`macos_release = v2.8.60-macos-electron`；
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json`：`200`，`version = 2.8.51`，`commit = ddd926c289c18307be9da8b64f0e9c4a89448a4e`，SHA-256 `9117636c8196233d63406dbea634a4a5e82e6668b1d079688a7d7aa8c4e69551`；
  - 线上 `HEAD` 确认 `/downloads/AnY-Setup-2.8.60.exe`（`155062866`）、`/downloads/AnY-Portable-2.8.60.exe`（`13816488`）、`/downloads/AnY-macOS-arm64.dmg`（`134309466`）、`/downloads/AnY-macOS-x86_64.dmg`（`142395056`）、`/downloads/AnY-macOS-Python.zip`（`2240577`）均为 `200` 且与 GitHub Release 逐字节一致；`/index.html`、`/download.html`、`/support.html` 均已更新为 `2.8.60` 且无残留 `2.8.59`。
- **说明（Store 渠道）**：Windows MSIX（`AnY-2.8.60-win-x64.msix`）已在 `48077231075` 构建并校验通过，Microsoft Store 提审仍需在配置好 Partner Center secrets 后由 `publish-store.yml` 单独提交。

## AnY 2.8.59 / CLI 2.8.50 · 桌面端与 CLI UI/UX 三批全量同步升级与发布（2026-12-08）

- **范围与源码提交**：按 `docs/UI_UX_PARITY_AUDIT_2026-12-08.md` 完成第一批（`2c11cd4`）及第二、三批与版本递增（`9127198`，桌面端 `2.8.59` / CLI `2.8.50` / `API_REVISION = 3`），随后同步官网下载与更新清单（`9bd357e`）：
  - **桌面端（D7–D18）**：OS 原生系统通知 + 任务栏闪烁/Dock 弹跳 + 点击直达对应会话（`desktop:notify` / `desktop:focus-room`）；窗口尺寸/位置多屏边界校验持久化（`desktop-prefs.json`）；可选最小化到系统托盘（`Tray` + 设置项）；缩放菜单与标准快捷键（`Ctrl/⌘+B`/`\`/`N`/`,`/`F`/`K`）及关于页快捷键表；顶栏核心状态浮层（端口/路径/重启/打开数据目录）；本地工作目录一键复制/打开文件夹/打开终端；顶栏紧凑成员状态胶囊；`@` 提及自动补全；流式 120ms 节流 Markdown + 代码块语言标注与轻量语法高亮；会话内全文搜索（`Ctrl/⌘+F`）与未读/回到底部悬浮条；非 Git 目录干活提示横幅与带行号、`+N -M` 统计、放大弹窗的 Diff 视图；3 套建房模板、会话置顶、Markdown 导出与全局命令面板（`Ctrl/⌘+K`），语言标注 `English (Beta)`。
  - **CLI（P3/P4/P7–P13、C4–C10）**：新增 `/retry`、`/diff [step] [path]`（Rich 高亮）、`/archive`、`/delete`、`/trash [restore]`、`/claim`、`/unclaim`、`/note`、`/undone`、`/board-del`、`/kick`、`/perm`、建房表单目标与成员选择、`/attach` 与 `/reply`（`#quote-bar`）、`/skills` 与 `/` 技能补全、`/session-reset`（带二次确认）与 `/endpoint`；独立固定审批横幅 `#approval-bar`（本地每秒倒计时 + 终端 Bell/OSC 9 提醒）；右侧详情栏显示 Git 分支/改动摘要与 AI 上下文水位；`PageUp`/`PageDown` 滚动记录与超 1000 行裁剪提示；首页 `a`/`x` 快捷键与 `F1` 帮助弹窗；`/copy`（OSC 52 + 系统剪贴板）与 `/find`（`Ctrl+F`）；浅色/深色/ANSI 三主题（`/theme`）与 `any doctor [--json]`。
- **测试与静态检查**：新增 `tests/test_ui_ux_batch1.py`（12 项）、`tests/test_ui_ux_batch2.py`（8 项）、`tests/test_ui_ux_batch3.py`（8 项）；修复 `bridge/terminal.py` 异常注释使 `tests/test_logging_and_errors.py` 全过（8/8）；本机与 Windows CI 完整跑通 `tests/run_all.py` 62 个模块、Electron `npm run test:smoke`、所有改动 JS/CJS `node --check`、`ruff` 与改动文件 `mypy`（0 新增错误）。
- **跨平台构建、验证与 GitHub Release**：
  - **Windows**（核心、安装版、便携版、桌面压缩包、成员连接端、MSIX 全量构建及 `2.8.58 -> 2.8.59` 真实安装布局覆盖升级测试通过）：[Windows CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48006547306) · [Windows 发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48007790354) · [v2.8.59-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.59-unsigned-windows)
    - `AnY-Setup-2.8.59.exe`：`155009509` 字节，SHA-256 `877719b451e06cbe09a4ae0c4a9ddce57151141f04981ca234f1190de886ab41`
    - `AnY-Desktop-2.8.59-win64.zip`：`173018505` 字节，SHA-256 `df972496ff706fbbd96a025a146180b2c19689a903e7b1b5c33fe4d93faf2b57`
    - `AnY-Portable-2.8.59.exe`：`13778884` 字节，SHA-256 `270810b219b91c0813515088f01cd3574a9f748c6766340bb7e148a15d8e5ef0`
    - `AnY-2.8.59-win64.zip`：`13531425` 字节，SHA-256 `577c8f5f16d297075c184f4d2cc89a40bf2cdf95067e69bddff586c2922ab123`
    - `AnY-Member-2.8.59.zip`：`364929` 字节，SHA-256 `db3506650de3262e81bec78e6ebf1962931b2bed62ea2c166b232bda1cc4d949`
  - **macOS 双架构**（Apple Silicon 与 Intel 均完成 DMG 校验、安装与窗口冒烟）：[macOS CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48006553184) · [macOS 发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48007727976) · [v2.8.59-macos-electron](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.59-macos-electron)
    - `AnY-2.8.59-macOS-arm64.dmg`：`134241594` 字节，SHA-256 `007a476494c8dd9965d3a4e9fd2e4d69741f311b374a42e05879ad73f6d16e3f`
    - `AnY-2.8.59-macOS-arm64.zip`：`129559811` 字节，SHA-256 `2ad5a91162dafe6344651253a9cde06907f2c0f9fabdd5d08fa0e6ef16726287`
    - `AnY-2.8.59-macOS-x86_64.dmg`：`142347311` 字节，SHA-256 `ded9cdd135218ae0e58adad658b349c7de3ae4e795dcaa00685cd708d9ecd8c1`
    - `AnY-2.8.59-macOS-x86_64.zip`：`137661579` 字节，SHA-256 `b5ff31ed7aa3a45db9b126f77c8854c5b602664b19b8a71cd07bd4ad17dc9fad`
    - `AnY-2.8.59-macOS-Python.zip`：`2213096` 字节，SHA-256 `054bc7abb9f73e49f731698ab7bb8d4edfcc8cd1639b46985a54dd7e8c6cda57`
  - **CLI 跨四端验证**（`cli-v2.8.50`，覆盖 Linux 含 Docker 隔离干活、Windows、macOS arm64、macOS x86_64）：[CLI CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48006543764)
- **官网同步与线上复核**：[Pages 部署与校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/48008371115) 组装阶段逐项核对 Windows、macOS 双架构与 CLI 归档 SHA-256，部署后自动通过 macOS 清单与下载核验；本机二次直连官网复核确认：
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json` 为 `2.8.59`、`155009509` 字节、SHA-256 与 Windows Release 一致；
  - `https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json` 为 `2.8.50`，线上完整下载 `any-cli-9127198305f083d179263a5e1c34595b89daad64.tar.gz` 核对为 `616088` 字节、SHA-256 `3503e3fbe027c4b0921d4deccd1884eb9586ccf0ca7a67d712292555fb96f0af` 一致；
  - 线上 `HEAD` 确认 `/downloads/AnY-Setup-2.8.59.exe`（`155009509`）、`/downloads/AnY-Portable-2.8.59.exe`（`13778884`）、`/downloads/AnY-macOS-arm64.dmg`（`134241594`）、`/downloads/AnY-macOS-x86_64.dmg`（`142347311`）均为 `200` 且长度与 Release 逐字节一致。
- **未纳入本轮/待独立推进项**：
  - `docs/UI_UX_PARITY_AUDIT_2026-12-08.md` 中 `P14`（TUI 外部访客与桌面 MCP 协作流）及 `P15` 中 TUI 内设备列表/配对界面暂未实现（对应能力目前由 `any account devices/pair` CLI 子命令与桌面端提供）；
  - Windows MSIX（`AnY-2.8.59-win-x64.msix`）已在 Windows CI `48006547306` 完成构建与校验，但 Microsoft Store Partner Center 提审因 secrets 尚未配置仍需通过 `publish-store.yml` 或人工单独提交；
  - 工作区内既有的无关未提交变更（如 `bridge/agent_settings.py` 等）保持原样未纳入本次提交。

## 桌面端与 CLI UI/UX 第一批同步修复落地（2026-12-08）

- 按 `docs/UI_UX_PARITY_AUDIT_2026-12-08.md` 第一批计划，同步完成桌面端（Electron 壳 + Web 工作台）与终端 CLI 的跨端基础修复与体验对齐：
  - **桌面端（D1–D6）**：`openNew()` 遵循显式 `default_join === true` 预选（保留推荐默认不强勾选）；统一侧栏快捷键 `Ctrl/⌘+B` 与提示文案、macOS 自动显示 `⌘ K`/`⌘B` 并移除 Electron 重复 `Ctrl+K` 监听；统一右侧详情栏固定与 `#sidePin` 断点至 `1100px`；Electron 通过 `desktop-prefs.json` 持久化主题并按深浅色初始化 `BrowserWindow` 与标题栏按钮、`desktop:titlebar-theme` 放行启动页、`startup.css`/`startup.js` 完整支持深色模式；恢复干活模式顶栏 `var(--work)` 警戒线与 `#modeTag` 视觉高亮；拖拽上传改为监听 `any:upload-result` 按真实结果反馈并去重 `desktop_electron/renderer/workspace.css`。
  - **CLI（P1/P2/P5/P6/P16、P4 撤回预览、P15 账号身份与明文验证码、C1–C3）**：`bridge/cli_autostart.py` 同步 Electron 的 35 端口（`8765–8799`）扫描发现与自动回退逻辑，非交互命令与交互终端均可自动发现回退端口上的本机核心；TUI 轮询 `messages?live=1` 并新增 `#live-preview` 实时流式预览；用户与人类成员消息启用 Markdown 渲染；`any account status` 与 TUI 显示真实邮箱/昵称，TUI 验证码输入与 `any device cloud-recover --email` 改为明文输入；非交互命令 JSON 输出改为 `ensure_ascii=False`；`/stop`/`/compact`/`/handoff`/`/return`/`/model`/`/invite` 剥离前导 `@`，补 `/停`、`/exit` 别名与无参 `/mode` 切换；`Esc` 改为 2.5s 双按确认防误停，新增 `ConfirmModal` 覆盖 `/undo`（前置调 `/undo/preview` 展示改动清单）、`/recall`（确认后自动回填原文草稿）与 `/wrapup`；右侧详情栏改为 `_details_wrap_width()` 动态折行。
- **跨端/跨平台核对状态**：
  - 源码实现覆盖 Windows、macOS（Apple Silicon & Intel）、Linux 的 Electron 桌面端、便携版（同源打包）与 CLI；成员连接端（`bridge/member.py`）不受本次 UI/UX 改动影响。
  - 验证结果：新增 `tests/test_ui_ux_batch1.py`（12 项）全过；`python tests/run_all.py` 全量 60 个模块 707 项测试全部通过（0 失败）；Electron `npm run test:smoke` 通过；所有改动 JS/CJS 文件 `node --check` 通过。
  - 尚未发版：本次仅提交推送源码、测试与文档，未重建 Windows/macOS 安装包、便携包、GitHub Release 或官网更新清单（待用户确认「推」或完成后续批次后统一同步发布）。
- 工作区内既有的无关未提交变更（如 `bridge/agent_settings.py` 等）保持原样未纳入提交。

## 桌面端与 CLI UI/UX 及跨端同步审计落盘（2026-12-08）

- 基于 `b78df95`（桌面端 `v2.8.58` / CLI `v2.8.49`）完成全量代码走查，覆盖 Electron 桌面壳、前端工作台与终端 CLI，并将详细条目、代码位置与三批同步迭代计划落盘至 `docs/UI_UX_PARITY_AUDIT_2026-12-08.md`。
- 桌面端主要发现：新建会话弹窗硬编码 `selected=false` 忽略 Agent `default_join`；`Ctrl+K` 侧栏提示与行为错配且 Electron/Web 重复监听、macOS 仍显示 `Ctrl K`；右侧栏固定存在 `850/1100/1200px` 三套断点冲突；深色模式启动闪白且启动页未同步标题栏配色；干活模式顶部警戒线被 `box-shadow:none!important` 覆盖；拖拽上传提前弹虚假成功 Toast；并整理了 OS 通知/任务栏防漏 90s 审批、窗口记忆、系统托盘、缩放与快捷键、顶栏成员态势、`@` 补全、全文搜索与流式 Markdown 等优化项。
- CLI 与桌面端不同步及 CLI 自身问题：CLI 未同步 `8765–8799` 端口自动回退与核心发现；未带 `messages?live=1` 缺流式预览；缺 `/retry`、`/diff`、`/undo/preview`、撤回草稿回填、用户消息 Markdown、引用/附件上传、会话归档/回收站、文件锁占放、成员权限编辑与建房选成员、`/` 技能补全；多个命令未剥离参数前导 `@`，`Esc`/`/undo`/`/recall`/`/wrapup` 缺防误触确认；TUI 验证码框仍为 `password=True`、非交互命令输出 ASCII 转义 JSON；右侧栏换行硬编码 35 列且缺上下文水位与 Git 状态。
- 本次仅为审计记录落盘，未修改产品源码或发布新版本；工作区内既有的未提交变更保持原样。

## Microsoft Store 自动提交管线准备（2026-12-07）

- 用户已安装 Microsoft Store Developer CLI；本机实测 `msstore` 为 `0.4.4.3+4fa163e6db`，Azure CLI 为 `2.93.0`。公开商店页与微软直装链接可访问，但商店线上仍为 2.8.56，官网 EXE/macOS 为 2.8.58；Store 每次更新仍需新提交与认证，自动提交只能减少手工操作，不能消除审核滞后。
- 新增 `.github/workflows/publish-store.yml`：手动输入成功的 `Build AnY (Windows)` run id，复用该 run 的 Windows artifact，不重新构建；核对 run 结论、artifact 名、源码提交、build report、`packaging/verify_msix.py`、文件大小与 SHA-256，再通过固定版本的 `microsoft-store-apppublisher`（v1.4）调用 `msstore publish`。默认 `commit_submission=false`，使用 `--noCommit` 只生成 Partner Center 草稿；熟悉后可改为直接提交认证。
- `docs/MSIX_STORE.md` 补充 Entra 应用、Partner Center Manager 授权、GitHub `microsoft-store-publish` 环境 secrets 与每次提交步骤。公开 `msstore` 0.4.4 尚无 `--replacePackages`，工作流未使用；草稿包列表仍需人工核对。
- 验证：YAML 解析通过，9 个步骤 PowerShell AST 解析通过；运行解析逻辑对真实成功 run `47629190776` 实测可解析出 `any-2.8.58-windows`、版本 2.8.58、源码 `6335896f4dade65b232a57555985f22df82b51be`。未做真实上传端到端验证，因为 Partner Center secrets 尚未配置；官网 Windows 主下载形态仍未改动，待直发 MSIX / Store 双轨决策。

## AnY 2.8.58 / CLI 2.8.49 · 个人设备接入（2026-12-06）

- 复核 `0b723d3`、`2bda8b0`、`687ce85`。本地账号集成测试运行实际 Python 后台、Deno Edge Function 与 PGlite，使用测试邮件和身份服务。设备名额已满时可用原邮箱验证码与恢复密钥登录，旧会话被吊销，已登记主机冻结远程派活。Chrome 模拟手机通过主机确认个人设备、默认派活权限、受邀进房，以及云账号会话与主机授权独立撤销的测试。
- Chrome 复验发现连接页把访客页脚本中的 `rt-token` 字样误判为已配对。`4e9c7cf` 改为读取 HTML 凭证元数据。设备、联系人授权与前端运行时单测合计 104 项通过，账号集成测试含 CLI 与 Chrome 扩展通过。
- 发布源码 `6335896`。Windows 核心、安装版、便携版、成员连接端及 MSIX 构建验证通过，官网安装版通过覆盖升级测试。安装包为 154963351 字节，SHA-256 为 `8065e0d0f9966b7116afaa813e26b7509217230e1b9257f109c31c55c7bd8068`。成员 ZIP 已重新下载并检查完整性和哈希。[Windows CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47629190776) · [Windows Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.58-unsigned-windows)
- macOS Apple 芯片和 Intel 两版均从 DMG 安装并通过窗口和账号冒烟。CLI 验证覆盖 Windows、Linux 和 macOS 双架构，Linux 通过真实 Docker 隔离执行测试。[macOS CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47629181272) · [macOS Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.58-macos-electron) · [CLI CI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47629173932)
- 官网下载和更新清单指向 2.8.58 与 CLI 2.8.49。Pages 组装阶段核对完整 Windows 哈希，本地通过公开地址确认安装版与便携版的长度和文件头，完整下载因本地带宽超时。Pages 部署后从官网完整下载并校验两个 DMG。CLI 官网归档已完整校验并确认包含手机修复，595170 字节，SHA-256 为 `1715a6e6fd687075cbfcd522f5df0ef19769336f9683869fc10849fcaf6cc023`。发布说明的中文编码已在 `0971788` 修正。[官网部署与校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47630194826)
- 正式 Supabase 已识别恢复请求，并拒绝未授权的主机轮询。当前 CLI 会话缺 Supabase 管理认证，正式迁移历史和函数版本待管理端核对。正式邮箱全流程恢复、离线 iOS 设备的跨网联调及 Microsoft Store 审核仍待验收。

## 模式切换同步与工作耗时显示，2.8.57 / 2.8.58 发布（2026-12-06）

- 问题：讨论→干活后 AI 嘴上仍说只读、实际已改文件；误切讨论再切回干活，AI 停在讨论。根因两处：被打断或失败的讨论轮已把模式说明送进会话，但 `instruction_seen` 只在成功后更新，切回干活时签名不变不再通知；Codex `thread/resume` 不应用新的 `developerInstructions`（上游 openai/codex#19045），续接线程沿用开线程时的旧模式。修复：派发前清掉 `instruction_seen`，成功后再记；会话型 Agent 每轮开头带一行【当前模式】，规则文本声明以该行为准（`bridge/common.py` `current_mode_line` / `MODE_SWITCH_NOTE`）。前端 `/state` 加请求序号丢弃晚到旧响应，模式按钮在切换中或有 AI 运行 / 排队 / 论道时禁用。
- 过程展示：运行中「› 工作中 23s」每秒计时、默认折叠，完成后在回复头下方显示「› 已工作 1m 18s」，点开看过程。消息新增 `duration` 字段（秒），CLI 实时行显示耗时、回复显示「› 已工作 …」。
- 验证：新增 `tests/test_mode_sync.py`（HEAD 上失败、修复后通过）；`tests/run_all.py` 59 个模块 695 项全过；mypy 18 项为 HEAD 既有；隔离实例加假 Agent 用 Chrome 实测计时、折叠、展开、忙碌禁用与连点。
- 发布：源码 `65b2200`、`dc1d286`（2.8.57 / CLI 2.8.48）。CLI 验证、Windows 构建与发布、macOS 双架构构建与发布均成功，Release `v2.8.57-unsigned-windows`（安装版 154963724 字节，SHA-256 `d684a3d5fed847a2acb4bc641ef67aaec2e82fecc66130a20d6029595dbbb766`）与 `v2.8.57-macos-electron` 附件齐全。官网更新前，另一会话已在其上发布 2.8.58 / CLI 2.8.49（`6335896`，含本轮修复与 `4e9c7cf`），官网直接从 2.8.56 升到 2.8.58，2.8.57 只保留 GitHub Release。
- 修正：2.8.58 发布写入的 `website/update.json` 与 `website/cli-release.json` 更新说明是一串问号，`0971788` 改回中文说明，Pages 部署成功；线上 `update.json` 为 2.8.58（154963351 字节，哈希与 Release 一致），`cli/current.json` 为 2.8.49。
- 工作区内 `bridge/agent_settings.py`、`tests/cloud_account_integration.mjs` 的未提交修改不属于本轮，未动。

## Windows Microsoft Store MSIX 配置与首包验证（2026-12-06）

- 按用户在 Microsoft Partner Center 注册的产品标识（`FD3CD186.AnYagentsandyou`、`CN=24AE7AE8-0275-4797-AEB8-AFFD8B11DF9C`、`蔡庚衍`、Store ID `9NZST5K4R2LT`）完成 Windows MSIX 运行时适配、打包脚本与 CI 集成（单一真源 `packaging/msix_store.json`，说明见 `docs/MSIX_STORE.md`）。
- 运行时适配：`desktop_electron/core.cjs` 识别 MSIX/Store 渠道并将数据写入非虚拟化目录 `%USERPROFILE%\.any\data`（卸载保留数据、对外部 Harness CLI 可见），首次启动自动一次性非破坏性复制迁移旧版 Inno Setup 的 `%LOCALAPPDATA%\Programs\AnY\data`；`desktop_electron/main.cjs` 在 MSIX 下跳过手动 AUMID 覆盖；`bridge/cli_autostart.py` 同步优先发现 `~/.any/data` 保持桌面与 CLI 共享；`bridge/pal/_win32.py`、`bridge/web.py` 与 `static/update.js` 对 Store 版返回 `store_managed` 并拦截 `/api/update/download` 与 `/api/update/install`（返回 409），满足 Microsoft Store 政策 10.2.1。
- 构建与验证：新增 `packaging/make_msix_assets.py`（11 项无分片 PRI 的 T2 图标与无底板任务栏图标）、`packaging/verify_msix.py`、`build_msix.ps1` 与 `desktop_electron/tests/msix-runtime.cjs`，并接入 `.github/workflows/release-windows.yml`。本机实测生成 `dist/AnY-2.8.56-win-x64.msix`（179140316 字节，SHA-256 `e231e0d642ff80ae9a03e2e5965f86d1d62193a029ca35e9bc59f6b1d60470aa`），清单校验通过（4 段版本 `2.8.56.0`、`runFullTrust`、单一 `resources.pri`、无 `SampleAppx` 占位图）；隔离端到端实测通过（数据目录迁移、`store_managed`、409 拦截）；`test_pal`（15）、`test_updater`（20）、`test_update_ui`（5）、`test_cli_updater`（8）、`test_cli`（11）、Electron `test:smoke`、`mypy bridge`、`ruff` 与 `node --check` 全部通过。
- 尚未切换官网：Microsoft Store 商店页与直装链接（`9NZST5K4R2LT`）须待 Partner Center 提交审核通过后才生效，当前未改动官网 Windows 下载入口以避免线上 404；待商店过审后再切换官网下载与 `pages.yml`，macOS / CLI / MCP 渠道本次保持不变。

## 体验审计清单 34 项全闭环（2026-12-05）

- 对 `any-ux-friction.txt` 剩余 6 项逐条代码实证复核，更正此前验收汇报的低估：#9、#19、#22、#24、#29 在 2.8.56 变更集（`67ca733`）中均已修复——账号身份显示真实邮箱、CLI 验证码明文输入与设备列表中文化、弹窗复制反馈与忙碌自动解锁、标注器裁剪确认与滚轮缩放焦点陷阱、建房弹窗权限矩阵默认折叠且 external 滤掉干活权限组并明示接入要求。#32 发货矩阵随三端统一 2.8.56 大部化解，`build_electron_macos.sh` 已为 macOS 生产构建路径。
- 结论：34 项无待修产品代码，不发 2.8.57 空转版本。#32 余项为纯文档：官网下载页已补跨端版本搭配说明（桌面包内置同源核心、CLI/MCP 独立通道按接口版本协商）、macOS Python 源码包标注未经实机验收并引导使用 DMG，顺带修正下载页滞留的 CLI 2.8.43 字样为 2.8.47。提交 `9da9909` 走 Pages 部署，不涉及客户端发版。
- 审计清单内已批注每项最终状态，作为后续审计基线。


## AnY 2.8.56 / CLI 2.8.47 首轮体验大修（2026-12-05）

- 对照审计清单 `any-ux-friction.txt` 的首轮体验大修（43 个文件、+1612 行，外部完成后由本机逐项验收）：首启空态引导恢复渲染、空房间开场白与新手引导前置、无 CLI 时安装向导、工具审批三端闭环（CLI 新增 `/approve` `/reject` 与 F7/F8、看板倒计时、Web 审批卡实时读秒与超时明示）、落盘按钮按真实收回状态解锁、全房连坐锁改为按成员粒度、多 @ 保留、弹窗未保存守卫与全套自制对话框替代原生 confirm、用户消息 markdown 渲染、Windows 与 macOS 两壳端口占用自动避让（35 端口扫描）、断连横幅与流式回复预览、移动端与成员连接端打磨、「会议室」改「会话」等术语收口。默认工作目录改 `~/AnY-Workspace`，版本校验改 meta 注入不再硬编码。
- 验收：隔离实例加真实浏览器实测确认首启引导、空房引导、默认目录、markdown 渲染与版本机制；静态 diff 逐条核对审批簇、落盘、锁粒度、模态守卫等；7 个重点测试文件 116 项全过。验收中发现并修复空房引导区与副标题 10px 叠字（`.greet-guide` 负 margin）。
- 版本递增 `VERSION 2.8.56` / `CLI_VERSION 2.8.47` / `API_REVISION 3`，同步 `any.iss` 与 `tauri.conf.json`。本地全套 682 项测试、57 个模块全绿，mypy 与 ruff 通过。清单中 #9/#19/#22/#24/#29/#32 等条目本轮未动，留待后续。
- CI 两轮失败的修复：`test_agent_parity_and_sidebar.py` JS 夹具未跟上成员行折叠新 markup（补 classList 与正则）；Electron 烟测仍断言「端口被占必须报错」旧语义，与本轮端口自动避让直接冲突，重写为占用端口常驻、验证落到备用端口并核对连接来源。两轮修复均属测试对齐，非产品回归。
- 最终源码 `39ef217`。Windows 构建与发布成功，Release `v2.8.56-unsigned-windows` 七项附件齐全：安装版 154866694 字节，SHA-256 `1760de9a9128d4dbd4136734f94d7dd4e7a75b0cc68e079b9e24ecb6e10e7bcc`；便携版 13688592 字节。[Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47517674409) · [发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47518447887)
- macOS 双架构构建与发布成功，Release `v2.8.56-macos-electron` 含 Apple 芯片与 Intel 的 DMG/ZIP、Python 包及校验单。arm64 DMG 134121329 字节，x86_64 DMG 142198815 字节。[macOS 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47517679624) · [发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47518136689)
- CLI `cli-v2.8.47` 标签与版本一致性验证通过，官网 CLI 清单由 Pages 从标签自动组装为 2.8.47。
- 官网提交 `39ef217` 部署成功。线上 `update.json` 核对为 2.8.56、SHA-256 与大小和 Release 一致；`cli/current.json` 为 2.8.47。Pages 组装流水线在安装包落地前逐项校验 SHA-256（不匹配即失败），本轮部署成功即代表官网副本与 Release 逐字节一致；另独立核对官网安装版与便携版的 Content-Length 分别为 154866694 与 13688592 字节，与 Release 附件一致且区别于 2.8.55，排除缓存滞留。本机全量下载复核因带宽不足未完成，留待补验。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47519012580)


## macOS CLI 键盘验证（2026-12-04）

- macOS 使用官网同一份 CLI 2.8.46 归档。Intel Mac 已验证全新安装、Tab 看板开关、候选补全和宽窄窗口，Windows 与 Linux 发布检查通过。Apple 芯片的 macOS 15 与 26 运行器排队未分配，运行中的 macOS 15 验证见 [Actions](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47323248264)。
- CLI 发布流程已加入 Apple 芯片与 Intel Mac，使用独立键盘用例。此前整场会议测试在 Intel 的邀请成员步骤超时，该问题尚未定位。

## CLI 看板快捷键 2.8.46（2026-12-04）

- 会议室输入框没有补全候选时，Tab 展开或收起看板与成员。候选出现时 Tab 仍用于补全，F3 继续可用，弹窗保留 Tab 焦点切换。桌面端已有看板入口。
- 源码 `74861328272d7690be1aeeeac3cea6531f2d5e09`，本地 CLI 全套 10 项、安装器 6 项及宽窄窗口和草稿保留测试通过。Windows 与 Linux 发布验证通过。[CLI 验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47319922737)
- 官网 CLI 2.8.46 已部署，下载包 552508 字节，SHA-256 `649ca91b511cfa6c0d30125c672ef5e4eaff1d820a50e8c8d2806b238478d036`，与更新清单一致。本机通过官方更新器升级，版本和安装路径的 Tab 绑定均已核验。[官网部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47319880147)

## macOS Electron 桌面版 2.8.55（2026-12-04）

- Apple 芯片和 Intel 的桌面安装包已改用 Electron，内置 AnYCore，支持 macOS 13 或更新版本。应用使用临时签名，尚未经过 Apple 公证。Electron 浏览器配置单独保存，继续读取 `~/Library/Application Support/AnY/` 或旧版的 `Cojam/`。
- 两种 Mac runner 均从 DMG 复制并启动应用，通过架构、签名、窗口与后台启停、已有项目和会话读取，并用隔离账号服务验证邮箱登录、退出及 CLI 状态同步。另用 2.8.50 源码生成项目和会话，确认新核心可读。Windows 上的共享 Electron 窗口烟测通过。[双架构构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47291479644)
- 发布标签 `v2.8.55-macos-electron` 对应源码 `1df193a91e6dcb479d9bcd19cdb193543a20977c`。发布任务比对了七项附件的大小和 SHA-256，并检查了两个安装镜像和三个 ZIP。正式构建报告和校验清单随 Release 提供。[GitHub Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.55-macos-electron) · [发布任务](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47292534181)
- 官网提交 `4dc39d78145dc6cb8353e73eb190dcda58d7903d` 已上线。部署后实际下载两份 DMG，字节数和 SHA-256 与 Release 一致。Apple 芯片版为 134057259 字节，SHA-256 为 `c0b6b1c774ed97fabac08b2d7ed986cb4a6c939c96acdb0c4b68992673727f05`。Intel 版为 142179795 字节，SHA-256 为 `bbd627edc04ca7550d4b28104d27aace7284147eb6fab4dcc070a842d73c6b86`。另核对首页、下载页、下载总清单和三个 macOS 更新清单。[Pages 部署与公网校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47292750190)

## 全屏 CLI 账号入口（2026-12-04）

- CLI 2.8.45 在项目首页和会议室右下角显示账号状态，点按状态或按 `F4` 打开账号面板。会议室支持 `/account`、`/login`、`/logout`。面板沿用桌面账号接口，支持浏览器授权和邮箱验证码。桌面账号入口通过浏览器联调。
- Windows 和 Linux 通过发布验证与全新安装烟测。终端界面测试覆盖首页按钮、快捷键、会议室斜杠命令、邮箱登录和退出后的状态更新。本机完整 CLI 套件复跑通过 10 项。[CLI 发布验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47284677394)
- 官网 CLI 2.8.45 对应源码 `aaa402ac632f3c2960308bedda1d6b0d454903d0`。已下载并核对线上清单、版本标签、归档中的终端源码和 SHA-256。归档为 552363 字节，SHA-256 为 `829bc940cc3aa7621aa371e3f3b4c40c00bc28c48fee68f6bc3d59e8c2aa205d`。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47284905600) · [CLI 更新清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json)
- 本机已用官方更新器从 CLI 2.8.44 升级到 2.8.45。安装路径里的终端账号测试通过 4 项，升级前后业务数据目录 445 个文件的路径、大小和 SHA-256 一致。

## 桌面与 CLI 账号功能同步（2026-12-03）

- 按用户要求，在 `AGENTS.md` 记录桌面与 CLI 同步实现、分别验收、同步发布的约定。本轮补齐 CLI 账号功能。`any login` 支持 Google、Microsoft、GitHub 和邮箱验证码，另有 `any account` 查看账号及设备、重命名、下线、生成添加设备链接和 `any logout`。连接同一个本机后台时，两端使用同一登录状态和设备权限。账号跨网直连仍待两端实现。
- CLI 源码 `7ea27c38c422dd9b4e72c1e436003170eb8678c9`。隔离联调通过终端 OAuth、桌面和终端的设备管理及账号状态、退出，以及既有手机入口和账号隔离。正式 Windows 桌面 2.8.55 的后台也通过了和新 CLI 共用官方账号接口的验证。Windows 与 Linux 通过 CLI 发布测试和全新安装烟测。[CLI 发布验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47103637549)
- 官网已发布 CLI 2.8.44。线上更新清单与标签指向同一提交，下载的源码归档 549137 字节，SHA-256 为 `6419224533781961ce75c81c376d840c7484df23bffb462df94b75b69fee8d49`。独立校验归档字节和账号入口源码。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47103892096) · [CLI 更新清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/cli/current.json)
- 本机 CLI 已通过官网更新器升级到 2.8.44。`any login --help` 与 `any account --help` 从正式安装路径运行成功，`D:\AnY\data` 内 445 个文件的路径、大小及 SHA-256 在升级前后完全一致。

## 手机账号页会议室入口和账号切换（2026-12-03）

- 手机账号页登录后显示「会议室」，可打开主机连接或会议室邀请。已有主机地址的浏览器可从账号页直接打开主机，进入仍沿用主机授权。官网只在浏览器保存主机地址。切换或退出账号清除快捷入口，账号跨网中继待实现。
- 已登录的浏览器扫描配对码时先提示切换账号，再继续配对，不显示此前账号的设备。切换账号同步清理其他标签页上的旧列表。只读检查确认线上设备接口校验有效设备会话并按所属账号筛选。用两个独立测试账号验证了切换与标签页隔离，并验证主机授权、记住地址后重开、会议室邀请直达。实体手机上的两组实际账号待复验。
- 官网源码提交 `fe8fb0bcd77563f98d8b847a630b63706948d1ae` 已部署。线上 HTML、CSS 和 JS 与源码一致，匿名设备请求返回 401，移动视口用真实公开接口打开了登录页，并用隔离的模拟会话验证了登录后的入口。更新为官网静态页变更，Windows 下载仍为 2.8.55。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/47037070108)

## AnY 2.8.55 云账号预览

- 桌面左下角可打开「登录 AnY 账号」或「账号与同步」。官网账号页支持直接登录和扫码登记，手机可以查看并下线其他设备。登录支持 Google、Microsoft、GitHub 和邮箱验证码。本地协作仍可免登录，桌面可选同步主题与语言。
- 2026-12-02 官方 Supabase `any-cloud` 已部署第 3 版，在线能力接口已返回四个登录入口及扫码登记。手机工作区访问仍由主机连接授权提供，账号到工作区的跨网中继待实现。[云账号行为与验证](CLOUD_ACCOUNT.md)
- 用本地 Python 后台、Deno 函数、PostgreSQL 和 Chrome 跑通三种 OAuth、邮箱验证码、直接登录、扫码同账号核验、设备相互下线、偏好同步与撤销后的隔离。线上验证三种 OAuth 的桌面与手机入口均可跳转至服务商，未登录设备列表返回 HTTP 401。用移动视口打开实际官网账号页，四种登录方式正常显示。新版 Edge Function 仍待实体手机及真实账号完成登录回调复验。[手机账号页](https://lugen4570-hash.github.io/AnY_Agents_and_You/pair-device.html)
- Windows 构建源码为 `752fb1c26f5c035d32d054b71af4f47d8d433d6d`。Windows 回归、静态检查、Electron 启动和恢复、安装与卸载运行保护、数据保留检查通过。生产布局的未签名安装包通过从 2.8.54 覆盖升级检查。七项附件上传后复核大小和 SHA-256，重新下载核对全部附件并检验三个 ZIP 的 CRC 和包内资源。本机已下载 2.8.55，隔离启动并正常退出便携版，确认默认可连接官方账号服务。本机已有 AnY 实例在运行，正式安装目录仍为 2.8.53。[Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46862046583) · [覆盖升级与发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46863360969) · [GitHub Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.55-unsigned-windows)
- 官网提交 `a2f4b0659c85fc40bda4d8f123167e0bcad95652` 已部署。首页、更新清单、下载清单与两个实际下载文件均核对通过。安装版为 154803368 字节，SHA-256 为 `4bb31442adf86526666a2100e6c07daba5e1332925d4e9e15a8f9ac6219e1e4f`。便携版为 13656780 字节，SHA-256 为 `d93bbc4d25555791cb005f3ddeac9f4318225a41675b84d9655b1d57d1d474b9`。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46863794050)

## AnY 2.8.54 Windows 桌面界面重作与应用内更新

- 2026-12-02，桌面端界面重做为浅色悬浮卡片结构（窗口画布、圆角主卡、发丝描边，深色主题同结构），修复邀请页二维码与复制按钮遮挡、关闭弹窗后「＋」高亮残留、拖拽侧栏误选文字、项目内新建会话错显独立会话文件夹四个界面问题。API Key 直连按产品定位取消（`bridge/direct_model.py` 与凭据库删除，老用户 direct 联系人数据保留并显示已停用）。
- 应用内更新机制修复：设置页「检查更新」现在直接打开统一更新弹窗并实时同步左下角更新入口，后台检查失败重试缩短到约 15 分钟；Electron 壳不再屏蔽核心既有的覆盖安装能力，进入安装状态后壳停止重连、跳过关闭确认并主动退出，避免拉起旧核心锁住文件，安装助手装完自动重开。更新器正确识别 Electron 安装布局（`resources/core/`），便携版排除在应用内安装外。注意：从 2.8.53 及更早版本升级到 2.8.54 仍走旧版手动下载逻辑，应用内自动覆盖安装从 2.8.54 之后的版本开始生效。
- 合并远端 2.8.53 设备配对工作线时处理了三个语义冲突：`index.html` 叠加 v5 DOM 重构与上游 `data-workspace-script` 脚本加载机制，`connections.js` 保持 direct 类型删除，`docs/CLOUD_ACCOUNT.md` 取上游状态。本地过时的云账号/设备配对半成品让位上游，副本留存于 `reports/stash-supabase/`。正式发布前修复两处递增遗漏：`bridge/pal/__init__.py` 返回类型标注（mypy）与 `static/connections.js`/`test_simplified_frontend.py` 硬编码版本号同步。
- 构建源码为 `249ed31ff7204db90b923ad6e24f1af5f656fb79`。首轮构建因上述两处递增遗漏失败后修复重跑，Windows 677 项回归、静态检查（mypy 54 文件）、Electron 窗口烟测、运行期间安装与卸载保护、数据保留通过，最终未签名安装包通过从官网 2.8.53 覆盖升级检查，`source_dirty: false`。[Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46842931853) · [安装与发布校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46844544039)
- 官网提交已部署，`update.json`、首页、下载页与下载清单均指向 2.8.54。实际从官网重新下载安装版与便携版核对大小与 SHA-256 一致：安装版 154803454 字节，SHA-256 为 `282e6daaf93c9567f14628e680932f0f7c281f22be0a25a887ba28b3fdd1100b`；便携版 13655911 字节，SHA-256 为 `33ba3e06a4369c48bd2be95b24a00affbe998a4f4df6ea301ba630dbba05da01`。Release 核心 ZIP 哈希一致且完整性通过。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46846225666) · [GitHub Release 与构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.54-unsigned-windows)
- 未在本机做便携版启动验证（8765 端口被本机运行中的实例占用），启动与安装行为以 CI 验证为准。手机端实体复测、 macOS 与 CLI 仍停留在各自既有版本。

## AnY 2.8.53 Windows 手机项目与会话加载修复

- 2026-12-02，本机已从 2.8.52 覆盖安装到 2.8.53，并启动桌面端。安装前后 410 个数据文件的路径、大小及 SHA-256 一致。启动后确认核心使用原数据目录，本机接口返回 2 个项目和 8 个会话，现有 Tailscale HTTPS 入口报告版本为 2.8.53。实体手机刷新后能否正常显示列表仍待确认。
- 2026-12-02，在实际 Tailscale Serve HTTPS 路径上复现 2.8.52 的工作区空白。多个初始化脚本请求返回 HTTP 502，导致项目与会话列表未发起加载。配对设备页面现按顺序加载脚本，单个下载失败会重试，主机也提高了监听队列容量。列表接口暂时失败时显示重新加载入口，连接恢复后自动打开现有会话。
- 用模拟手机对实际 Tailscale HTTPS 做了三次全新浏览器会话测试，每次都显示 1 个项目和 18 个测试会话，脚本请求均未出现 502。使用发布的 2.8.53 便携版再验证一次，主动中断核心脚本后成功重试并打开最后一个会话。实体手机待复测。
- 构建源码为 `cde5c1614db460f9477ca1e2bc4344863e2fc8ea`。Windows 674 项回归通过，桌面启动、恢复、运行期间安装与卸载保护和数据保留检查通过。最终未签名安装包通过从官网 2.8.52 覆盖升级的检查。[Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46810526730) · [安装与发布校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46811349499)
- 官网提交 `67796a129587e7780a8488fd4fabba242c3786ca` 已部署。首页、下载页、更新清单和下载清单均指向 2.8.53。重新下载七项附件验证大小与 SHA-256，并检验三个 ZIP 的完整性与资源。官网安装包为 154808950 字节，SHA-256 为 `ad0086829fb4f10f712572d0af9df34599bc89d95ca352ffbd5928ca09e6d47c`。便携版为 13666009 字节，SHA-256 为 `ba408e6180dc7309eccb379b6e4eb95e109bc8c3be701129ed6de6514260be13`。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46811644894) · [GitHub Release 与构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.53-unsigned-windows)

## AnY 2.8.52 Windows 官网更新

- 2026-12-02，Windows 官网安装版和便携版切换到 2.8.52 未签名版。构建源码为 `323f0ce84b0d3ea7ea6b53efac78cd0e7e889a36`。Windows 跑完 672 项回归，Electron 启动、恢复、运行期间安装与卸载保护、覆盖安装及卸载保留数据均通过。最终安装包通过从线上 2.8.51 未签名版的覆盖升级检查。[Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46803259678) · [覆盖升级与发布校验](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46804017598)
- Release 上传后核对了七项附件的大小和 SHA-256。重新下载桌面、核心和成员连接端三个 ZIP，验证归档完整性、核心程序、主机确认页面和成员启动脚本。官网下载的安装版为 154805901 字节，SHA-256 为 `1f153b4891fde2f615d564192d55e2b160ecba69c6a213d8548f3d1b62c22777`。便携版为 13665067 字节，SHA-256 为 `3dcaa8a6640ca842ae5493f599d618337d3ddb7b00d5f2a717d6c412173f672b`。两者与 GitHub 附件一致。[GitHub Release 与构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.52-unsigned-windows)
- 官网提交 `084ce6462137ef089b76d169c74bb7114edc3caf` 部署成功。线上首页与下载页、`update.json` 和下载清单均指向同一版本。官网下载的便携版在隔离目录中通过启动、版本、包内资源和退出验证。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46804515171) · [官网更新清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/update.json)
- 本地 Chrome 通过账号设备二维码、同账号登记、设备撤销和主机连接确认联调。官网已提供手机配对页。新版 Supabase 函数、迁移和手机回调仍待测试部署，官网安装包默认关闭云账号测试入口。实体手机跨网扫码和公开启用待验证。[云账号配置与验证](CLOUD_ACCOUNT.md)

## AnY 2.8.51 Windows 官网更新

- 2026-12-01，Windows 安装版和便携版已切换为 2.8.51 未签名版。安装包沿用正式安装 ID，Windows 托管运行器通过了从线上 2.8.50 覆盖升级、启动、运行期间安装与卸载保护，以及卸载保留数据检查。GitHub 预发布上传后逐件核对了大小与 SHA-256，Pages 重新下载并校验后部署。[覆盖升级验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46575408102) · [Windows 下载附件](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.51-unsigned-windows) · [官网部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46575840768)
- 2026-12-01，Electron 主进程改用 Chromium 网络栈向本机核心转发请求，避开 Node 内置 Undici 在响应读取暂停时遇到连接关闭所触发的断言。在干净基线叠加本次改动后，用 Windows Electron 45.5.0 跑通了端口占用重试、附件上传和延迟读取分段下载、核心重连及关闭窗口烟测。`test_workdir` 单独运行 13 项测试和 Ruff F401 检查均通过。
- [本次 Windows 候选构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46561421757/attempts/2) 对应 `c0ddb05a2b6f47016df884f165d42f6b0ccb5329`。首轮成员连接子进程在 `tests/test_members.py:383` 等待注册超时，同提交重跑后 672 项 Python 测试、Electron 烟测、安装后启动、运行保护、覆盖安装及卸载数据保留均通过。CI 生成并上传了构建报告和 SHA-256 清单。本机下载归档超时，独立校验待完成。[候选产物和校验清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46561421757/artifacts/15446129705)
- 联系人接入新增「加入其他 AnY 会议室」，可用目标主机地址或邀请链接打开浏览器访客页。个人设备链接可在生成时选择有效期，默认 30 天，可选 5 分钟至 90 天或永不过期。已有凭证沿用签发时的期限，恢复 Cookie 不会续期。设备列表显示到期时间或「永不过期」，任何链接都可随时撤销。
- 含有效期菜单的 [Windows 测试构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46400198453) 对应 `38434063ab1297e77115d15796062d0c70f801af`。Chrome 实测选择并签发 5 分钟和永久链接，Windows 672 项回归、Electron 启动与恢复、覆盖安装和卸载保留数据均通过。下载后独立核对了归档与五个产物的大小和 SHA-256，并用便携版签发永久凭证、验证资源并正常退出。测试安装包为 154794912 字节，SHA-256 为 `88b97a01a3744dfa1c351a5e0b42e8a3625a07a4b1826caebef821e1db4647af`。[该次测试产物与校验清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46400198453/artifacts/15368999557)
- 2026-11-30，用两个独立的本机 AnY 实例在 Chrome 验证了从联系人入口打开对方的会议室、兑换邀请并发言。[Windows 测试构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46394401492) 对应干净源码 `d562a2ba12fa759d5bbf6054607c6a014f98837b`，671 项回归、Electron 启动与恢复、安装后启动、运行期间安装与卸载保护、覆盖安装及卸载保留数据均通过。
- 下载 [Windows 测试产物](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46394401492/artifacts/15366070437) 后独立核对了归档 SHA-256、五个产物的大小与哈希、三个 ZIP 的完整性及桌面包和成员包资源。便携版正常启动，提供更新后的前端资源，经本地 API 正常退出。实际通过安装测试的 `AnY-Setup-2.8.51-test.exe` 为 154791055 字节，SHA-256 为 `f06b7225f7a9cfd4cb164e0f82bbf1976f582a92af1186bb248712783bf01790`，构建报告和校验清单随同下载。
- 官网 Windows 更新清单、首页及下载页已检查为 2.8.51。macOS 两个架构、macOS 源码包和 MCP 下载沿用 2.8.50，CLI 使用现有独立发布版本。GitHub 最新正式 Release 为 2.8.50。Windows 签名暂缓，后续签名版本的升级检查从官网实际发布的 Windows 附件读取上一版。
- 从官网完整下载 Windows 安装版和便携版，两者大小与 SHA-256 均与 GitHub 附件一致。安装版为 154794903 字节，SHA-256 为 `ca8b5a41462b3cb36f7ecfa0aa71a20fc3e89eef8d4993e3dda4f5bf5cb3120b`。便携版为 13656068 字节，SHA-256 为 `fa480bd6ca530c599f5f147ffee9b76707045b6ddcab51e208c1846b838c22d2`。
- Git 撤回识别 SHA-1 和 SHA-256 存档，删除前复核原始存档。普通撤回和撤回后重试共用文件护栏，执行期间占住目标路径。跨房间读取步骤时使用已发布的记录，避免互等房间锁。
- ACP 将实际监听端口和该 Agent 的房间密钥交给会话。Windows 本地验证了普通房间和成员连接端的 MCP `room_info` 调用。Pages 从已核验的附件生成首页和下载页的 Windows 静态链接，dry-run 验证了版本更新及过期清单拒绝。
- 新快照以磁盘原始字节保留经过 Git 属性转换的文件，并排除 AnY 数据目录。无法确认原始字节的旧存档会阻止撤回。旧 Git 引用和既有备份仍按原样保留。更新检查会丢弃过时的响应，并保留同一版本已经校验完成的下载。
- 模型 API 联系人的密钥由系统凭据库保护。旧版应用内明文配置仅在系统凭据库写入成功后替换。已有备份和手工管理的外部配置不在迁移范围内。Windows 安装文档已同步 Electron 流程，仓库不再纳入 PowerShell 模块缓存。
- Windows 正式工作流要求签名、时间戳、最终安装包启动和从上一线上版本升级的证据。发布会将构建报告和待上传文件逐件核对。仓库尚缺 `windows-release-signing` 环境及对应 Microsoft Entra / Artifact Signing 配置，正式签名和正式安装包烟测待配置后执行。设置见 [Windows 签名流程](SIGNING.md)。
- Windows 本机构建的便携核心和桌面核心通过启动、API 和正常退出烟测，浏览器 ZIP 与成员 ZIP 通过完整性检查。签名发布门禁使用模拟报告验证了签名、时间戳、升级记录和文件哈希。macOS 钥匙串与 Linux Secret Service 的本机集成仍待对应平台验证。

## AnY 2.8.50 正式发布

- Windows 发布用 Electron 桌面壳。Harness 串行回归测试改为先阻塞第一个任务，再验证第二个任务处于排队状态。桌面壳等待核心时允许短暂探测超时，打包核心直接把启动过程写入 `data/any.log`。Windows 安装测试现在用文件系统解析后的路径判断核心和数据目录，兼容 CI 临时目录的 8.3 短路径。
- `v2.8.50` 对应源码 `188fb04edef09dc16c762301a448ccdc6ba71443`。重跑 Windows 任务后，659 项 Python 测试、Electron 窗口启动与重试、安装后启动核心、运行时安装与卸载保护、覆盖安装及卸载保留数据都通过。macOS Intel 和 Apple Silicon 两种构建、Linux CLI 安装也通过。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46287921583) · [Windows 验证](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46287921583/job/141426011628)
- GitHub Release 共 13 个附件。发布任务核验了各附件的上传大小和 SHA-256，另用公开下载核对安装包和清单。官网部署成功，首页、自动更新及下载清单已指向 2.8.50。官网实际下载的 Windows 安装包为 154773463 字节，SHA-256 为 `47094c2e266cdf2c2c3bdd1f8ffebb7e94bd951cc04a88a343b2391217fafb23`，与 GitHub 正式附件相同。[正式 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.50) · [官网部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/46305484419)
- 构建报告记录源码干净，Windows 可执行文件未签 Authenticode。Apple Silicon 包通过架构、签名和 DMG 内容检查，原生启动待单独验收。

最近更新：2026-11-29。

## any-harness-bridge/1 第四五六阶段：发现重写、待命适配器化、Claude mod 打样（待发布）

- 第四阶段（0fab5b8）`bridge/adapters.py`（新）：适配器定义目录与候选构建，发现输出从 direct/mcp/unsupported 升级为候选适配器+能力报告。候携带 adapter id/自动化等级/分数（优先级梯子：ACP 95>桥协议 92>内置 CLI 90>通用 CLI 80>MCP 待命 35）/状态/细粒度能力表，服务器端产出简单体验层状态词（可自动回复/需要保持窗口打开等），发现界面行内展示。`level`/`via`/`options` 由候选派生只做兼容（test_discovery 11 项原样过）。`tests/test_adapters.py` 16 项语义矩阵钉死候选状态机。
- 第五阶段（b5cc251）MCP 待命普通适配器化：待命只是分数 35 的普通候选，配置文件存在从来不是连接证据；`discovery.connect(via=mcp)` 显式区分 staged（配置写入）与 ready（能自动回复）。任务闭环证据落地：broker 持久化 member_roundtrips.json——心跳只证明通道活着，完成过真实任务才证明执行链路；按联系人×传输分开记录（standby 候选的就绪只看 standby 传输自己的心跳，不能借 connector 的），连接详情对未闭环通道明确提示。坑：证据跨测试泄漏是正确行为（证据就该持久），测试要用独立联系人。
- 第六阶段（42a2429）Claude mod 打样：`harness-mods/any-bridge/` 真实 Claude Code 插件形态原型——mod 在会话内跑成员协议 worker，$.prompt.submit 注入任务、turn.complete 回收、租约死亡即 $.turn.abort、结构性串行。`hooks/worker.js` 宿主无关可测，`hooks/register.js` 接真实 mods API。验证：`tests/claude_mod_contract.js` 13 项合同测试（node 直跑）+ `tests/test_claude_mod.py` 完整接管仪式端到端（真实服务器+node 子进程+伪造 transcript，prepare→challenge→transcript 证明→作用域注册→派发→回复落房→闭环证据）。打样发现的两个诚实性事实：用户 Esc 后宿主拒绝一切机器输入直到用户亲自输入（mod 有界重试后诚实失败）；回复 session 与绑定原生会话不一致时服务器正确拒绝（假宿主一开始回报假 session 被抓到）。调试坑：@提及解析按注册表 id 构建正则，测试联系人 pid 不能以预置名（claude 等）开头否则被前缀抢先匹配；test_members 的 @member-a 其实解析为空、靠「无 @ 派全房间」隐性通过。
- mod 产品化剩余（下一轮）：会话内 challenge 自取链路（用户把接管说明贴进会话、mod 从会话内容读取，目前经 config/env 手工传入）、发现界面 claude-mod 候选接入（需先解决 mod 安装状态的诚实检测）、真机 Claude Code 加载验证（mods API v2.1.290+，部分语义 304/326+）、回复捕获结构化（目前取最后一条助手正文）。
- 路线图整体状态：步骤 1-5 已完成，步骤 6（Codex/ACP/CLI 统一 Channel）与 7（any-harness-bridge/1 SDK 化）部分完成——派发统一已落地，剩余是 codex 桌面 mod 等价物、多通道优先级编排、SDK 打包成形（素材都在仓库内）；步骤 8 生态化是商务/基建范畴。详见 docs/HARNESS_ADAPTERS.md 渐进改造路径节。

## any-harness-bridge/1 第三阶段：Channel/SessionBinding 派活统一（待发布）

- `bridge/channels.py`（新）：执行通道身份层。channel id（cli/acp/desktop/member/bridge/http）是执行端选择的主身份；通道目录由 driver 推导——claude/codex 拥有 cli+desktop 双通道（desktop 是潜在通道，激活仍走验证接管流程），其余 driver 静态单通道且绑定行无选择权。旧 endpoint 视图由 `compat_endpoint` 派生只做兼容：acp 以前被笼统算作 cli、bridge 以前被笼统算作 http，现在身份诚实（界面标签随之更正为「ACP 应用服务」「Harness 桥接」）。注意 endpoint 一词有两个意思：联系人 spec 的 endpoint 是服务地址，执行绑定的 endpoint 是执行端兼容视图，互不相关。
- `bridge/execution.py` 绑定组合反转：`binding()` 返回的 SessionBinding 视图把房间×联系人×channel×原生会话×绑定版本×worker×生命周期状态组合成一条——channel 是主身份、endpoint 是派生兼容视图、native_session 并入同一绑定。存储行沿用旧格式零迁移（取值本就只会是 cli/desktop，与 channel id 重合），写路径一律经 `_stored` 剥掉计算键（channel/native_session 绝不落盘，有测试钉死）。`_compose` 对无 meta 的驱动测试替身房间保持防御（test_acp 的 FakeAcpRoom 抓住过这个回归）。
- `bridge/drivers.py` 派发统一：`drivers.call` 按 channel id 解析传输路径——desktop/member 走成员 broker、bridge 走 harness_bridge、acp/http/cli 各归其位，driver 只在 cli 通道内区分内置（claude/codex）与配置驱动；成员 broker 与工作区 scope 推导同步通道化。行为与原 driver 枚举完全等价（异常覆盖范围也逐条对齐）。
- 测试：`tests/test_channels.py` 12 项（通道矩阵 9 项 + 绑定组合 3 项）；`tests/test_execution.py` 新增存储纯度测试（接管全程存储行不混入派生键），15 项全过；回归 multiroom/contacts_access/model_catalog/debate/acp/direct_model/detached_jobs/compact/guard_mcp/agents_registry/board/connections/agent_settings/harness_ui 全过，members 20/21（唯一失败仍为既有 subprocess 用例），harness_bridge 16 项全过；mypy/ruff 干净。
- 未做（下一轮候选）：多通道优先级与发现输出重写、MCP 待命普通适配器化、桌面原生会话接管（Claude mod 打样）、Channel 密钥与 SessionBinding 密钥授权细化、stream 推送式事件通道、远程 transport、SDK。
## any-harness-bridge/1 第二阶段：AdapterRuntime 抽取（待发布）

- `bridge/adapter_runtime.py`（新）：执行侧共享运行时，把四条安全规矩落成可复用原语——`Receipts`（每任务持久化回执，running/finished 两态；任何已存在的回执包括崩溃残留都禁止重跑，因为有副作用的修改无法回滚）、`SerialWorker`（单任务 worker，协作式取消；取消后线程不死的僵死状态永久拒开新任务）、`SerialQueue`（单派发线程队列，串行与僵死保护是结构性的：任务卡死则后排永不启动，`skip_if` 支持排队中取消）、租约形状与工作区绑定校验。
- `bridge/member.py` 迁移：`Client._execute` 的线程生命周期改用 `SerialWorker`，`LocalExecutor` 的回执逻辑改用 `Receipts`；`test_members` 20/21 回归不变（唯一失败仍为干净 HEAD 上就有的 subprocess 用例），证明语义抽取无损。
- `examples/harness_bridge_stub.py` 升级为正式参考实现：`turn/start` 幂等去重（同 task id + lease 重发返回既有 turn，换 lease 拒绝，已完成任务在 Harness 重启后凭回执直接合成终态应答）、回执先于排队落盘（崩溃也无法重跑）、串行队列执行（两 turn 绝不并发，排队中可取消）。修复过程中发现并解决了真 bug：worker 线程在自身 finally 里泵队列时 `busy()` 恒真导致队列死锁——这正是 `SerialQueue` 存在的意义。
- 测试：`tests/test_adapter_runtime.py` 12 项原语单测（回执跨重启、去重不重跑、中断拒跑、串行、取消、僵死、租约/工作区校验、队列顺序与跳过）；`tests/test_harness_bridge.py` 新增 3 项合同测试（幂等去重含重启后回执应答、中断任务拒跑、串行不重叠），全套通过；mypy 无新增错误，ruff 通过。
- 未做（下一轮候选）：AnY 侧 Channel/SessionBinding 派活统一抽象、桌面原生会话接管（Claude mod 打样）、推送式事件流、远程 transport。

## any-harness-bridge/1 连接协议第一阶段（待发布）

- 新协议落地：`bridge/harness_bridge.py` 实现 manifest 校验（schema、能力表、仅本机回环地址）、按内容指纹的信任存储（文件改动即失效）、JSON-RPC 2.0 客户端、真实 roundtrip 连接验证（hello → pair → session/open → turn/start → turn/status 轮询 → cancel/close，不以 manifest 存在冒充就绪）和房间任务执行。`driver = bridge` 联系人经 `drivers.call` 统一分派，遵守 lease 校验、取消与 idle/total 超时；要求恢复的会话被掉包时报错而非静默丢上下文。
- 发现接入：扫描固定 manifest 目录（`%APPDATA%/AnY/harnesses` 等，可用 `ANY_HARNESS_MANIFEST_DIR` 覆盖）只读文件、不执行不联网；发现界面分「待信任 / 已信任 / 已配对 / 已验证」四态，信任视图显式展示名称、版本、地址、能力、文件路径和指纹，信任与配对均限定宿主机操作，信任接口拒绝清单目录以外的路径。
- 参考实现与合同：`examples/harness_bridge_stub.py`（内存会话、回声、进度事件、取消、恢复）+ `examples/myharness.bridge.json`；`tests/test_harness_bridge.py` 13 项合同测试覆盖线格式、认证拒绝、lease 不匹配拒绝、篡改失效和真实房间端到端派活；前端回归覆盖信任确认视图与两个 API 调用顺序。文档见 `docs/PROVIDERS.md` 的 driver = bridge 一节与 `docs/HARNESS_ADAPTERS.md` 实现状态节。
- 验证：harness_bridge 13 项、discovery 11 项、frontend_runtime 37 项、contacts_access 28 项、members 20/21（`test_connector_subprocess_executes_in_its_own_folder_and_keeps_session` 在干净 HEAD 同样失败，为本机既有问题）、multiroom 17 项、board 6 项、agents_registry 47 项、connections 16 项、execution 14 项、agent_settings 16 项、harness_ui 8 项、acp 14 项通过；mypy 仅剩 `bridge/server_runtime.py` 既有 fcntl 平台错误（来自未提交的前序工作）；ruff 通过。测试需按文件单独运行，同进程混跑会因 LOG_DIR 串扰假失败。
- 未做（按设计文档长期方向）：AdapterRuntime/Channel/SessionBinding 对象模型重写、桌面原生会话接管、推送式事件流、远程 transport、SDK。下一轮建议先抽 AdapterRuntime 的租约/回执语义并接入 Claude mod 打样。

## 输入框点名和模式切换（待发布）

- GUI 输入框和 CLI 补全一次只保留一个显式 @ 对象。再次选同一个对象取消，选别的对象替换。发送时也会处理手输或粘贴的多个点名。无点名时沿用会话的普通发言规则。
- 界面按钮和 `/mode` 切换模式时不再显示解释弹窗，也不再往聊天记录插入切换提示。后台权限和切换失败反馈仍生效。
- Chrome 验证了点名替换、取消、发送内容及两种切换方式。CLI、Harness UI、前端运行和多会话测试通过。朋友设备的 Windows PowerShell 图像显示了重复绘制和字符错位，但尚未在相同控制台与字体环境复现。

## 联系人接入界面重构（待发布）

- 联系人向导从「用户接入」和「Harness 接入」进入。「我的设备」移到「设置 → 个人设置」，保留个人设备链接和撤销功能。
- 本机 Harness 分 CLI 和桌面端。CLI 直接列出检索结果，手动添加 CLI / ACP、自建服务和验证在同一流程内。桌面端打开官网 MCP 下载与配置页，并生成接入地址和密钥。其他设备先填写可达地址，再选择 CLI 成员连接端或桌面 MCP。
- 向导用顶部返回按钮逐级切回，不重新请求联系人。内容区域可以单独滚动。前端及设备接入共 63 项测试通过，Chrome 验证了普通及窄窗口、长列表和返回流程，并用隔离后端验证桌面 MCP 密钥生成、认证和保存联系人。尚未构建新安装包。

## AnY 2.8.39 正式发布（2026-11-26）

- CLI 动态 Logo 改为更细的 2×4 点阵，保留扫光动画和配色；CLI 9 项测试、本地 mypy 与 Ruff 均通过。发布源码为 `f3b141926f84e5a0498a1eed6f493160fad9f581`。[发布流程](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45780307793)
- Windows 构建、安装和数据保留验证、双架构 macOS 构建及 Linux CLI 安装通过。13 个 Release 附件已核对大小、SHA-256 和 ZIP 完整性；实下载的 Windows 便携版与桌面核心完成启动退出，便携版完成 MCP 认证调用。Windows 包未签名，Tauri 原生窗口交互与 Apple Silicon 实机启动仍待验收。[Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.39)
- 官网提交 `28e59f9750ba45557305fd42c70750c8791d63f9` 已部署；更新清单、Windows、macOS、MCP 文件和 CLI 源码包均已线上核验。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45782067384) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

## AnY 2.8.38 正式发布（2026-11-26）

- 本版包含 CLI 启动画面、欢迎面板和流式对话布局，GUI 侧栏、输入区和消息布局调整，以及公开 Agent 扫描名单扩充。GUI 账号行仍显示「本机用户」。官网设计稿保留在工作区，本次官网仅更新正式下载版本。
- 首次 2.8.37 构建发现 CLI 启动画面的类型及异常处理检查失败，未发布 Release。修复后递增至 2.8.38，发布源码为 `1d0073629ebb44bd7dfc247eefa64b0067849bc1`。Windows 全量回归、安装卸载数据保留、运行中安装保护、核心启动退出、双架构 macOS 构建与 Linux CLI 安装通过。[发布流程](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45764653651)
- 已下载 Release 全部 13 个附件并核对大小与 SHA-256，ZIP 完整性通过；实下载的 Windows 便携版和桌面核心完成启动、资源读取及退出验证，便携版与 MCP ZIP 完成认证调用。Windows 包未签名，Tauri 原生窗口交互及 Apple Silicon 实机启动仍待验收。[Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.38) · [构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.38/build-report-2.8.38.json)
- 官网提交 `e0b44d0fae451ca040b6ca04bceaaed19f86fef5` 已通过 Pages 部署。更新清单、Windows 和 macOS 下载、MCP 包及 CLI 源码包已线上核验，文件大小与哈希一致。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45765749746) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

## AnY 2.8.36 正式发布（2026-11-26）

- 「添加联系人 → 本机 Agent」和「通过 MCP 手动参与」已移除官网下载链接。官网首页与下载页继续提供 MCP 入口，支持提示词配置与 ZIP 下载；本机程序验证和 MCP 手动接入流程照常可用。[官网下载 MCP](https://lugen4570-hash.github.io/AnY_Agents_and_You/mcp.html)
- 源码标签 `v2.8.36` 对应 `bc36539083c4aa4146eeab04fcc09f04fde7e1a5`。Windows 静态检查、Rust 与 Python 回归、安装与卸载数据保留、运行中安装保护、核心启动退出、双架构 macOS 构建和 CLI 安装均通过。13 个 Release 附件已下载核对大小和 SHA-256，ZIP 完整性通过。实下载的 Windows 便携版与桌面核心已验证启动、联系人向导资源和退出，便携版与官网下载同版 MCP 包完成带联系人密钥的 `list_rooms` 验证。Windows 产物未签名。Tauri 窗口交互及 Apple Silicon 原生启动待真机验收。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45744716345) · [Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.36)
- 官网提交 `05256bf41b4d9e391dd9b34666fef0f8fe9dcd88` 已部署，已核对首页、MCP 页面、更新与下载清单，实下载文件与 Release 一致，CLI 源码包与标签一致。MCP ZIP 为 24,806 字节，SHA-256 为 `9c2462eaca41485472ad36691148da045968431fbc19a06131a74c5a26cad225`。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45745905802) · [官网下载清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/downloads/manifest.json)

## AnY 2.8.35 正式发布（2026-11-26）

- 官网首页和下载页新增「MCP」入口。用户可选择 Codex、Claude Code、Claude Desktop、Cursor 或其他 STDIO 客户端，复制提示词请 Harness 配置，也可下载 ZIP 参照样例手动安装。ZIP 内的 `any-mcp.pyz` 复用 AnY 的 STDIO 转发程序，需要 Python 3.11+ 与运行中的 AnY。接入凭据从 AnY 生成，在本机配置中填写。[MCP 下载页](https://lugen4570-hash.github.io/AnY_Agents_and_You/mcp.html)
- 「添加联系人 → 本机 Agent」移除根据已保存外部联系人生成的「配置 Devin」「配置 Qoder」等按钮，替换为统一 MCP 入口。「通过 MCP 手动参与」也提供同一个入口。浏览器验证了 320、390、768、1024、1440px 下的 MCP 页面、模式切换、复制和下载。独立 MCP 包已用真实 AnY 后端验证初始化、工具列表、会话可见权限和错误密钥拒绝。
- 发布源码为 `a333456e5b590a7bcfc06dd12a0819576daed618`。Windows Rust 与 Python 全量回归、安装与卸载数据保留、运行中安装保护、核心启动退出、双架构 macOS 构建和 CLI 安装检查均已通过。Windows 产物未签名。Tauri 原生界面交互与 Apple Silicon 真机启动未在本轮验收。本机有一项后台工作进程启动测试在 2.8.35 和 2.8.34 基线复现，正式 Windows CI 通过。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45742751294) · [构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.35/build-report-2.8.35.json)
- 实际下载并复核 Release 全部 13 个附件的大小和 SHA-256，所有 ZIP 通过完整性检查。实下载的 Windows 便携版与桌面核心均正常启动、加载本机 Agent 向导并退出，便携版同时与实下载的 MCP ZIP 完成带联系人密钥的 `list_rooms` 验证。官网提交 `44e9ff77808a8b896329583fad103d63496174e5` 已部署成功。已核对首页与下载页 MCP 入口、Windows 和 macOS 更新清单、总下载清单、MCP SHA-256 和 CLI 清单，实际下载并逐字节比对官网 Windows 安装版与便携版、双架构 macOS DMG、macOS Python ZIP 与 MCP ZIP，另校验了 CLI 源码包。[GitHub Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.35) · [Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45744002516) · [下载清单](https://lugen4570-hash.github.io/AnY_Agents_and_You/downloads/manifest.json)
- MCP ZIP 为 24,806 字节，SHA-256 为 `34a015ce57f7764b135a6391690a106c9774c5549392d8771479476736b29da7`。[MCP ZIP](https://lugen4570-hash.github.io/AnY_Agents_and_You/downloads/AnY-MCP.zip)

## AnY 2.8.34 正式发布（2026-11-25）

- 三端全面升级为 T2 蓝宝石光学座舱视觉（`Y` 冷银代表人、`A` 18K 金代表 AI，珊瑚橙用于权限确认与护栏提示，绯红用于失败或撤回）。官网采用全站暗场、半连笔花体签名字标与 `Agents and You` 副标，背景改用 Canvas 竖向落雨（随机速度与疏密分布的金色字节流 + 冷银人类协作短句，支持一键暂停与系统减弱动态效果）；GUI 同步深浅双主题、访客/接入页与桌面壳启动底色；CLI 更新主题与 `WelcomeMark`，并在 [bridge/terminal.py](../bridge/terminal.py) 修复退出时 `refresh_backend` 竞态导致的 `NoMatches` 错误。
- 发布源码为 `235122f6f0c9af6df5c63043444650fdee6d595d`。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45642711275)一次通过 Windows Rust 8 项与 Python 全量回归、静态检查、安装与卸载数据保留、运行中安装保护、双架构 macOS 安装包和三种系统的 CLI 安装测试；`build-report-2.8.34.json` 标记 `source_dirty: false`。Windows 产物未签名，Tauri 桌面窗口及 macOS 实体机原生启动待真机验收。[构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.34/build-report-2.8.34.json)
- [v2.8.34 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.34) 的 12 个附件均已实际下载，大小与 SHA-256 与 GitHub 元数据及 [SHA-256 清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.34/SHA256SUMS-2.8.34.txt) 一致；4 份发布 ZIP 完整性通过；下载后的 `AnYCore.exe`（`18875`）与 `AnY-Portable-2.8.34.exe`（`18876`）通过隔离数据目录启动、`/api/server/info`（`2.8.34` / `api_revision=3`）、6 份前端核心资源与 `v2.8.34` 标签逐字节比对及 `/api/server/exit` 正常退出验收。
- 官网提交 `29204d4c7058595dc10700369e025037d43bf512` 已通过 [Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45646692095)。已核对首页、下载页、`update.json`、三份 macOS 更新清单、`downloads/manifest.json` 与 `cli/current.json`，并实际下载验证 Windows 安装版、便携版、双架构 macOS DMG、两条 macOS Python ZIP 地址及 CLI 源码包，大小和 SHA-256 全部一致。[官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

| 官网文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Windows 安装版 | 13664719 | `5530610226c519b9dbcd64a0d0e19e882b472991bdb2d0454eca149436623f77` |
| Windows 便携版 | 13501666 | `7b9a1b67580ac9b3a9429a7a6c25ecc76bb2cad66243f1747ffed60c36099ade` |
| macOS Apple 芯片 DMG | 32309523 | `84b9c12d24ee2b93d6c9b16e5fe0d7b5a7afa4f97e197d9338695789b351fd36` |
| macOS Intel DMG | 27035673 | `2be54cc648a8a682dbc63155294e07c3114d8504c2e273185101925eb915c0e6` |
| macOS Python ZIP | 1986154 | `ba658d0aa931f75b4e1615993021a96aa84d0c0a1a628e90a6a23b9a1eb84bcd` |
| CLI 源码包 | 472711 | `f6161557e2ed95a97fd72bb1300f62dce1cf33ce31d75a24c41991836b2b9097` |

## AnY 2.8.33 正式发布（2026-11-25）

- 新建会话、会话成员与权限和 Agent 与连接优先用已有联系人资料显示，日常轮询只读取联系人和连接状态，主动查找已安装 Agent 时仍执行完整扫描。隔离复测中，三个入口显示内容耗时为 6–302 毫秒，轻量联系人请求为 31–34 毫秒。
- 2.8.32 首次发布流程在 Windows 全量回归中发现成员权限测试夹具缺少已加载目录，未生成正式 Release。补齐夹具后递增到 2.8.33，保留旧标签。发布源码为 `67d79ea67d4a76615d844bfa76f5d149dc3acd83`。[2.8.32 首次流程](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45635649726) · [2.8.33 发布流程](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45636863055)
- 2.8.33 的 Windows Rust 和 Python 全量回归、静态检查、安装与卸载数据保留、运行中安装保护、Windows/macOS/Linux CLI 安装均通过。两种 Mac 架构的 DMG 内容、架构和签名校验通过，Intel 构建还通过了后台启动、资源读取和退出检查。Apple 芯片版的原生启动尚未在 Apple Silicon 实机验证。Windows 构建报告标记源码干净、产物未签名。[构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.33/build-report-2.8.33.json)
- 实际下载 GitHub Release 的全部 12 个附件并核对大小及 SHA-256，ZIP 完整性检查通过。下载后的 Windows 便携版和桌面核心用隔离数据目录验证了 `2.8.33 / api_revision=3`、轻量联系人接口、三份前端资源及正常退出。桌面包打开了真实的 Tauri 窗口。首次关闭时后台未在 7 秒观察窗口内退出，等待界面初始化 3 秒后复测，关闭窗口后后台约 3.3 秒退出。[GitHub Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.33) · [SHA-256 清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.33/SHA256SUMS-2.8.33.txt)
- 官网提交 `5f57e944390a40e6479f0036356d0a6086d609d9` 部署成功。线上首页指向本版下载页，核对了 Windows 更新清单、三份 macOS 更新清单、下载总清单和 CLI 版本清单。实际下载了 Windows 安装版和便携版、两种 Mac DMG、两个 macOS Python ZIP 地址及 CLI 源码包，大小与 SHA-256 均一致，CLI 源码包对应发布标签。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45638857499) · [官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

| 官网文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Windows 安装版 | 13665773 | `e8abfa5e07ae2b41be51918c1e2602bc68c84a02bd5d3c75a198fa6d6497f2a6` |
| Windows 便携版 | 13494322 | `0a179af50aa50eb407220e75fbbf2b14071e2fc8bf5018036469520a23515236` |
| macOS Apple 芯片 DMG | 32571847 | `5a4c3b09b2af44ab2bff69b88d57c8a181d158e033e48a177284086ceafc8193` |
| macOS Intel DMG | 27028150 | `055983d1fb3ddfaa8e9071a1c2d6c2a50a383bbe2936e12591de82f3446e94d4` |
| macOS Python ZIP | 1980002 | `b5822e1dae26820750abf1f023e072e35c068a46463c9d42f4f53fc9f4b039a5` |

## AnY 2.8.31 正式发布（2026-11-25）

- 本版包含 `2.8.30` 新增的二级/多级弹窗返回导航（[app-core.js](../static/app-core.js) 弹窗返回栈、`← 返回` 顶部按钮及保存/取消回退，覆盖设置、Agent 管理与详情、自动发现、接入引导、心跳设置、模型与执行端跳转、项目设置与改名等路径，并在 [test_simplified_frontend.py](../tests/test_simplified_frontend.py) 补齐回归用例），以及 `7a274cc` 更新的新版 T2 蓝宝石图标资源。
- 发布源码为 `b2b8a8ddc96cd0fced311ed0409c8bf5585d7812`。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45573428751)首次运行时 Windows 任务在 `tests/test_members.py` 出现 1 次并发轮询时机失败，重跑失败任务后通过 Windows Rust 8 项、Python 全量回归 569 项、静态检查、安装与运行保护、卸载保留数据、双架构 macOS 安装包和三种系统的 CLI 安装测试；`build-report-2.8.31.json` 标记 `source_dirty: false`。Windows 构建未签名，Tauri 桌面窗口及 macOS 实体机原生启动待真机验收。
- [v2.8.31 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.31) 的 12 个附件均已实际下载，大小与 SHA-256 与 GitHub 元数据及 [SHA-256 清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.31/SHA256SUMS-2.8.31.txt) 一致；4 份发布 ZIP 完整性通过；下载后的 `AnYCore.exe`（`18875`）与 `AnY-Portable-2.8.31.exe`（`18876`）通过隔离数据目录启动、`/api/server/info`（`2.8.31` / `api_revision=3`）、11 份前端资源与 `v2.8.31` 标签逐字节比对及 `/api/server/exit` 正常退出验收。[构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.31/build-report-2.8.31.json)
- 官网提交 `eac74ae` 已通过 [Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45576478403)。已核对首页、下载页、`update.json`、三份 macOS 更新清单、`downloads/manifest.json` 与 `cli/current.json`，并实际下载验证 Windows 安装版、便携版、双架构 macOS DMG、两条 macOS Python ZIP 及 CLI 源码包，大小和 SHA-256 全部一致。[官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

| 官网文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Windows 安装版 | 13664172 | `a3b9dcf7033268cb53cf4f21881a0ff768f2749fb0b717d70fbcc5ccc21358a6` |
| Windows 便携版 | 13494145 | `8454f23332e3579bd24813cb2492ed5648ee4c9cf0d0c149ff920b21bd99f078` |
| macOS Apple 芯片 DMG | 32572037 | `8a128113842ea39aae692c03e80aa3a880975f837b37afe97fb6ba3cf9fe3220` |
| macOS Intel DMG | 25715793 | `c0e2ef62bbf0f45e8bcbe0700830b90cbf4ed96cacc811947e8a190c49b48b9c` |
| macOS Python ZIP | 1979362 | `a8bbec7a1953ba309bc121baf42e343995730ada531d018481669c41a8aca680` |
| CLI 源码包 | 471167 | `142369674be3a66a49ded8ed07bc97fb826625db44005c143135dc1e0505f237` |

## AnY 2.8.30 过渡发布（2026-11-25）

- 源码 `c5089a4` 与版本提交 `80327c5` 实现并验证了二级/多级弹窗返回导航。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45571809517)全量通过并发布 [v2.8.30 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.30)，本地已核对 12 个附件哈希、4 份 ZIP 完整性及 `AnYCore.exe` / `AnY-Portable-2.8.30.exe` 启停与资源一致。因同期 `main` 已合入 `2.8.31`，官网与 `update.json` 直接对齐至 `2.8.31`。

## AnY 2.8.29 正式发布（2026-11-25）

- 本版在「会话成员与权限」增加双向调用与转派、设备工作区绑定、远端停止回执和指定接收人分享。外部用户可调用获授权的直连模型。跨账号认领原生 CLI、官方云托管和离线持久排队仍待实现。[权限架构与使用说明](ROOM_CONTACT_PERMISSIONS.md)
- 发布源码为 `296c6e1502bac5d846a4de428e874a40f420735f`。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45550933776)通过 Windows Rust 8 项、Python 全量回归 568 项、静态检查、安装与锁定保护、卸载保留数据、macOS 两种架构的安装包和三种系统的 CLI 安装测试。Apple 芯片构建首次在生成 DMG 时遇到 `Resource busy`，同标签重跑成功，已核对 arm64 架构、签名和 DMG 内容，原生启动待验收。
- [v2.8.29 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.29) 的 12 个附件均已实际下载。各文件大小和 SHA-256 与 GitHub 元数据一致，校验清单内 11 项一致，ZIP 完整性通过。桌面核心和便携版通过独立数据目录启动、版本与 API 修订校验、新权限状态 API、四份前端文件、内置连接端源码包及退出关闭端口的验收。Windows 构建未签名，构建报告标记了构建过程中的工作树改动。本机未单独验收 Tauri 窗口交互。[SHA-256 清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.29/SHA256SUMS-2.8.29.txt) · [构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.29/build-report-2.8.29.json)
- 官网提交 `2754462c525a0a8679781cfa9642dd55308d011d` 已通过 [Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45552798963)。已核对首页、下载页、Windows 和三份 macOS 更新清单。实际下载 Windows 安装版与便携版、两份 DMG、两条 macOS Python ZIP 链接和 CLI 源码包，全部与对应清单的大小和 SHA-256 一致。前六条链接与 Release 对应附件一致，CLI 清单和归档源码与发布标签一致。[官网下载](https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html)

| 官网文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Windows 安装版 | 13410078 | `c3e06a4e1d6dde3624b2ab683e0c5b63f501f381c45f5b73ba038e3a22fc45ba` |
| Windows 便携版 | 13383441 | `19e67432380545ef363088aea117a262ad045c888a2e95f9afabac3eb56af9a5` |
| CLI 源码包 | 435982 | `75765d5d221307ac0b8d75afde73d6b14d93a3aa8bf88fc683995eb053a3ec65` |

## AnY 2.8.28 正式发布（2026-11-24）

- 输入 `/` 即显示内置命令，Agent 技能在后台加载。桌面聊天区移除顶部横幅，左栏分为「会话」和「联系人」，手机端保留一行导航。小改动完成必要验证后直接提交推送的约定已写入 [AGENTS.md](../AGENTS.md)。
- 构建源码为 `07b230c8907f5aae0f77a422682d186d7331cf2e`。[发布流水线](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45425570124)通过 Windows Rust 8 项、Python 全量回归 559 项（0 个失败模块）、静态检查、安装保护、卸载保留数据、双架构 macOS 安装包验证及 Linux、Intel macOS、Windows 的 CLI 安装测试。Apple Silicon 通过交叉构建后的架构、签名和 DMG 检查，原生启动待验收。
- [v2.8.28 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.28) 的 12 个附件已全部实际下载并核对大小和 SHA-256，Windows 三份 ZIP 完整性通过。下载后的 `AnYCore.exe` 和便携版通过隔离启动、版本 `2.8.28` / API 修订 `3`、四份变更前端资源核对以及退出后端口关闭。Windows 二进制未签名，构建报告记录了打包工作树有改动。[校验清单](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.28/SHA256SUMS-2.8.28.txt) · [构建报告](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.28/build-report-2.8.28.json)
- 官网提交 `784702a07d6e1be9e68d7e6767dd3075a13f5dab` 的 [Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45427198624)成功。线上首页、下载页、Windows 及三份 macOS 更新清单均已核对。实际下载的 Windows 安装版、便携版、两份 macOS DMG 以及两条 macOS Python ZIP 链接均与 Release 附件大小及哈希一致。CLI 源码包为 `423119` 字节，SHA-256 为 `cf5d4a5c590b7144a9cde4754ccdf6508833ca553765b434cdd8ed53005701bd`，清单、归档源码和发布标签一致。

## AnY 2.8.27 发布与云账号测试交接（2026-11-24）

### 下载安装与首次本地协作

- 官网 macOS 安装指南第四步已换成新版「新建项目」截图，图注采用「添加文件夹」。源码提交 `ec4e7ce`，已核验线上页面引用及图片与原图字节一致。[Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45415139646)
- [v2.8.27 正式 Release](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.27) 已发布，构建源码为 `5d05205d02a357b8d405e7092532be3757fbd2fe`。[Windows 构建](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45403832347)、[双架构 Mac 与 Linux CLI](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45402590052) 的对应任务及[汇总发布](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45405853942)通过。Release 的 12 个附件均实际下载并核对大小及 SHA-256，Windows 3 份 ZIP 完整性通过。[完整 SHA-256](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/download/v2.8.27/SHA256SUMS-2.8.27.txt)。
- [官网 Pages 部署](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45406292697)完成，部署提交 `afe7cbc444e65fdd8e5541b93b9cfd8ca39dbc46`。官网安装包、便携版和双架构 DMG 实际下载与 Release 一致；2.8.20 更新器实测可解析 2.8.27 的 Windows 清单及兼容 macOS Python ZIP 清单。
- 从官网下载 2.8.27 Windows 便携版，在独立临时数据目录中启动。免登录创建会话并同时发给已安装的 Codex、Claude，两者均实际回复，程序正常退出。Windows 安装版在 CI 独立 AppId 下验证安装、运行中防覆盖和防卸载、后台正常退出与卸载保留数据。Rust 8 项和 Python 557 项通过。
- Windows 构建报告标记构建工作树有变化；从指定标签检出后，构建脚本会重生成图标。比对安装载荷中的 32 个跟踪前端资源，5 个图标文件与 Git 字节不同，其余一致。Windows 二进制未签名。
- Intel Mac runner 通过 DMG 挂载、Intel 可执行文件架构、应用版本、签名、后台启动和退出及成员连接 ZIP 校验。Apple Silicon 版在 Intel runner 上用官方 universal2 Python 交叉构建，通过双可执行文件 arm64 架构、签名、应用版本、DMG 挂载和资源检查。两个官网 DMG 确认与上述构建同 SHA-256。两种实体 Mac 的 Finder 拖拽安装和门禁弹窗待验收，Apple Silicon 的原生启动及 CLI 待验收。
- CLI 在 Windows、Intel macOS、Linux 分别验证了从空运行目录自动安装托管 Python，再运行 `any --help`。部署后复验官网 `irm … | iex`，在独立目录成功安装并通过 `any --help` 和 `any --version`。官网 CLI 源码包实际下载为 `422666` 字节，SHA-256 `70b2717ccf32a81bb2c4a391d6ce57c83a93ea6987c9b1e70732fc409676e900`，源码来自同一发布标签。

| 官网文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Windows 安装版 | 13370698 | `860e8deef9b80958c7ffe248bba90866320e48744e1b9f809f7f58f62e24eade` |
| Windows 便携版 | 13345251 | `7de7915b5f0b9a0f1393003080f52255b6bb481cd097ed45639db43a08b621c4` |
| macOS Apple 芯片 DMG | 31365268 | `dd1b98ceedf470d01f2c044c51e65325e802a1c2df2d5631b767e918281d9fcc` |
| macOS Intel DMG | 25911397 | `87c8a5138307f557434a9140af310aef1a436efbb8f3a01fad8501b212fa8660` |
| 兼容 macOS 源码 ZIP | 787045 | `d424d0f913b315c954b65a34acb076e544b139d6321d2d35190a054dfbda1e04` |

### 云账号测试状态

- 可选账号、随机安装 ID、设备命名、服务端设备上限和会话撤销、偏好白名单及版本冲突处理已提交 `60c0b6f`。本地 Edge Function、PostgreSQL 迁移和多客户端浏览器测试通过换机恢复、断网编辑与冲突处理、账号隔离、超限、下线后的重连校验、协议提示和短信倒计时。
- 正式版可直接使用本地协作，云账号入口默认关闭。扫码事件、短信和 Realtime 网关使用测试夹具。本地确认了撤销会生成通知，客户端重连会拒绝撤销后的会话。还需真实 Supabase 项目及 Realtime、微信测试号与 cloudflared 回调、正式微信资质和短信通道、正式协议及隐私政策。部署方式和测试边界见 [CLOUD_ACCOUNT.md](CLOUD_ACCOUNT.md)。

## AnY 2.8.20 正式发布（2026-11-24）

- **本版改动**：
  - **项目设置与多目录 / 分支支持**：侧栏项目头（`⚙`）与「项目与会话管理 → 设置」支持项目改名与编辑多个工作目录（1–32 个）；新建会话时通过 `/api/projects/workspaces` 读取项目目录与同仓 Git Worktree 并展示各自检出分支，已有会话保留创建时目录。
  - **教学移入设置与界面精简**：空会话不再自动弹出协作引导卡，原 3 步协作引导集成至「设置 → 使用教学」；「继续论道」按钮从底部输入栏移至最近一次论道的最后一条相关消息下方；新建会话与模型弹出层移除「默认模型 / 默认强度 / 会话默认模型」字样，未单独指定时展示「模型 / 跟随接入设置 / 由 Agent 决定」。
  - **论道盲发轮修复**：合并并保留首轮独立表态期间暂存实时进度与外发消息、全员结束后一并公开的修复。
- **构建与验证**：构建源码提交为 [`0f79d58`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/0f79d58457e636ecd7832c7cc38dbf997f8e19d0)。`mypy bridge`（47 个源文件）、`ruff check`、`node --check`（JS 文件）、`cargo test --locked`（8 项通过）与 `tests/run_all.py`（49 个测试模块共 552 项全部通过）均通过。在隔离发布工作树中完成构建：打包后的 `AnYCore.exe`（端口 `18765`）与 `AnY-Portable-2.8.20.exe`（端口 `18766`）完成隔离启动、`/api/server/info`（`2.8.20` / `api_revision=3`）、静态资源逐字节一致与 `/api/server/exit` 零残留退出验证；`AnY-Setup-2.8.20-test.exe` 完成静默安装、运行中核心防覆盖/防卸载保护、静默卸载、`{E49FBE28-CC82-4E08-B5CD-E48A2C894472}_is1` 清理与 `data/sentinel.txt` 保留验证；3 份发布 ZIP 完整性及零私人数据校验通过。
- **GitHub Release**：[v2.8.20](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.20) 已上传并核对全部 7 个附件（Windows 程序未签名）：
  - `AnY-Setup-2.8.20.exe`：`13,457,695` 字节，SHA-256 `a976702ef1743eb6d9d4b78f3d7179c0f2c1dca00db2d6bfbb3f1ac3fa27793e`
  - `AnY-Desktop-2.8.20-win64.zip`：`16,001,384` 字节，SHA-256 `dfc91652cd759cf40536cb26de3d08ba8fe19df985eb2ce3a6addff7469dca90`
  - `AnY-2.8.20-win64.zip`：`13,154,958` 字节，SHA-256 `b01f80d0d545b1ace664fce821d9d4548b73c538e60c55a9d901b383afad22ae`
  - `AnY-Member-2.8.20.zip`：`267,333` 字节，SHA-256 `e5ef9f1393cc20b2da49731b7631dd0cd6802e065de6207b92824d80a6ad2ea0`
  - `AnY-Portable-2.8.20.exe`：`13,417,523` 字节，SHA-256 `b64e127bba1d4ff7f170fbd8d4c2232d6d546b77cbd93378562bb2c1342dd25e`
  - `SHA256SUMS-2.8.20.txt`（`452` 字节，SHA-256 `69657a36a7dfe9b349d1680d150509dd211d1f390f5db3501d1a6346dfacbc39`）与 `build-report-2.8.20.json`（`1,779` 字节，SHA-256 `ca6a85c9d411a02a97bdf32cf9ad57b2d2266cfb721913099902baf6e1fc2578`）
- **官网与在线核对**：官网提交 [`2796661`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/27966613a27f6c873f4b08c8cceb4f59f907e81e) 触发 [GitHub Pages 部署 45366055780](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45366055780) 成功。实测 `download.html`、`update.json`、`macos-update.json` 与 `cli/current.json` 返回 HTTP 200，并实际下载核对了线上 `AnY-Setup-2.8.20.exe`、`AnY-Portable-2.8.20.exe`、`AnY-2.8.20-macOS-Python.zip`（`773,039` 字节，SHA-256 `111adcc521f43688dd50565264be55744588270f796c73eda1cf5ce742014c4c`）、`AnY-macOS-Python.zip` 与 `cli/any-cli-27966613a27f6c873f4b08c8cceb4f59f907e81e.tar.gz`（`414,250` 字节，SHA-256 `1362f3d76a8db77388e8e948aca4f3fdbb518ebd4ec8fc839936f929b03f7c02`）。

## 项目设置与会话界面（2026-11-24）

- 项目侧栏的设置按钮支持改名和编辑多个工作目录，第一行作为新会话的默认目录。创建会话时可选择项目目录或仓库中已存在的 Git worktree，并查看各自检出的分支。已有会话保留创建时的目录。
- 首次协作教学移至「设置 → 使用教学」。论道结束后，「继续论道」出现在该次论道最后一条相关消息下。
- 会话没有单独选择模型时，模型选项显示「跟随接入设置」。显式选择和执行端实际回报的模型名称仍可查看。
- 2026-11-24 全量验证：`tests/run_all.py` 49 个模块共 552 项通过，`mypy bridge`（47 个源文件）、`ruff check`、`node --check` 与 `cargo test --locked`（8 项）通过。

## AnY 2.8.19 正式发布（2026-11-24）

- **更名与核心改动**：应用、桌面壳、安装包、命令行工具（`any`）、Cookie/环境变量与文档统一更名为 **AnY（Agents and You）**，保留历史 `Cojam` 数据与配置兼容；合并并保留了 2.8.18 撤回重建、API Key 直连文字模型、房间失败反馈/审批预览与零残留退出路径。
- **构建与验证**：构建源码为 [`fc953d9`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/fc953d926631ce81957652395937fcb144e81de5)。`mypy bridge`（47 个源文件）、`ruff check`、`node --check`、`cargo test --locked`（8 项通过）与 `tests/run_all.py`（49 个测试模块共 549 项通过）均在隔离发布工作树中通过。打包后的 `AnYCore.exe`（端口 `18765`）与 `AnY-Portable-2.8.19.exe`（端口 `18766`）完成隔离启动、`/api/server/info`（`2.8.19` / `api_revision=3`）、静态资源逐字节一致与 `/api/server/exit` 零残留退出验证；`AnY-Setup-2.8.19-test.exe` 完成静默安装、覆盖升级、静默卸载、`{E49FBE28-CC82-4E08-B5CD-E48A2C894472}_is1` 清理与 `data/` 保留验证。
- **GitHub Release**：[v2.8.19](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.19) 已上传并核对全部 7 个附件（Windows 程序未签名）：
  - `AnY-Setup-2.8.19.exe`：`13,452,900` 字节，SHA-256 `83442904c17d4aba273cce1c20e192856e98d16be84c8e95feac9dd50d9e841c`
  - `AnY-Desktop-2.8.19-win64.zip`：`15,994,328` 字节，SHA-256 `52b3a263c31d54dcbff307c79834d017e244a54570591563f45cdb50caae56d6`
  - `AnY-2.8.19-win64.zip`：`13,146,642` 字节，SHA-256 `9a43a17c62f7058570301a3863f5af0efebd69eec6ab62b9460f14b2b523b2c0`
  - `AnY-Member-2.8.19.zip`：`266,000` 字节，SHA-256 `b5281ca4f5718c84e31bc13cc5299c7dc2ddff1203d6040fdbebcfcce83ee14f`
  - `AnY-Portable-2.8.19.exe`：`13,409,730` 字节，SHA-256 `866eedf2221ba765e16518cdfd8e167e417da03cf5ea02d8aa513ec4152aa755`
  - `SHA256SUMS-2.8.19.txt`（`452` 字节）与 `build-report-2.8.19.json`（`3,170` 字节）
- **官网与在线核对**：官网提交 [`d2dd14d`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/d2dd14d029ac1a9db2812f589bde6332c6ddb615) 触发 [GitHub Pages 部署 45324486997](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45324486997) 成功。实测 `download.html`、`support.html`、`install-cli.py`、`update.json`、`macos-update.json` 与 `cli/current.json` 返回 HTTP 200，并实际下载核对了线上 `AnY-Setup-2.8.19.exe`、`AnY-Portable-2.8.19.exe`、`AnY-2.8.19-macOS-Python.zip`（`769,204` 字节，SHA-256 `837dd14d233bb3613f02f50d58e4cd9b17d3398bc416b04782a7bd0f4a843350`）、`AnY-macOS-Python.zip` 与 `cli/any-cli-d2dd14d029ac1a9db2812f589bde6332c6ddb615.tar.gz`（`411,846` 字节，SHA-256 `d1676a871ceaf2521d6f0d170a8d206a1e18c7e0af4c8fc8155b234a772c4c9e`）。

## API Key 直连文字模型（2026-11-24）

- 空房间「接入 AI」新增「API Key 直连」。填 OpenAI 兼容的 Chat Completions 地址、模型名称和 Key，收到测试回复后即可加入会话。加入后，房间对话文字会发送给用户选择的模型服务。该联系人仅参与文字讨论。
- Windows 使用当前用户的系统凭据加密保存 Key；其他系统复用应用的本机私有配置文件。修改接入地址或模型需重新确认 Key 并测试。
- 用本机模拟服务通过 HTTP 验证了保存、重载、回复、无效 Key 和重定向。隔离 Chrome 会话跑通了测试回复、加入会话和房间内发送。
- 无 CLI、无 Key 的新用户入口和空白 Windows 的两分钟真实账号验收仍待完成。

## 房间失败反馈、审批和改动预览（2026-11-23）

- Agent 的失败消息携带成员 ID、来源消息和本步改动状态。`turn/retry/preview` 会检查文件锁和现有撤回条件，`turn/retry` 执行前再检查一遍。工具没报告的工作区改动显示为无法确认。
- 房间状态和消息会报告 ACP 提交的一次性审批请求。`turn/approval` 只处理仍有效的请求，允许仅对当前请求生效。其他驱动按各自的权限机制运行。
- `step/diff` 按记录的步骤和路径读取文本差异。新记录保留可预览文件的改后版本，旧记录仅在当前文件仍匹配当时哈希时显示差异。二进制文件和超过上限的文本返回说明。
- 首次接入卡通过房间发送测试消息，按来源消息统计各 AI 的结果。扫描不到本机程序时可打开官方安装与登录指引。失败和审批操作在原消息内处理，宽屏可固定「改动」侧栏查看文件差异、占用和撤回预览。Chrome 使用两个测试执行端验证了首次回复、改动审查、宽屏固定、窄屏抽屉、撤回重试与实时审批。
- 空白 Windows 的无 CLI、无 Key 接入仍待选择服务方和验证。上述浏览器测试使用模拟执行端，未计入真实账号登录和模型响应耗时。

## Agent 回复随原消息撤回（2026-11-23）

- 撤回真人消息会一并撤回已记录触发来源的 Agent 回复与进度，同一因果链中的回复使用相同的来源 ID。旧日志没有来源时，不自动归属。
- 本机 CLI 和 ACP 下一轮会在需要时新建会话，使用过滤后的合拍记录重建上下文，并丢弃可能包含撤回内容的压缩摘要。旧原生会话文件保留，外部已打开的会话由其执行端管理。

## AnY (Cojam) 2.8.18 正式发布（2026-11-23）

- 撤回自己的消息会一并撤回能确认来源的 Agent 回复和进度，取消正在排队或执行的对应任务。读过撤回内容的本机 Agent 下一轮会用过滤后的会议记录重建上下文。终端和桌面接管会拦住需要重建的旧会话。旧原生会话文件保留。
- 构建源码为 [`27983cc`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/27983ccbfd91f6720372c15f03c324ea7df3648b)。170 项 Python 测试通过。Windows 核心、桌面壳和便携版启动退出通过，43 项包内资源与源码逐字节相符。打包后的核心实际验证了连带撤回和无关回复保留。隔离安装包通过安装、覆盖安装、卸载与数据保留验证。
- [GitHub Release v2.8.18](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.18) 的 7 个附件均已重新下载并核对大小和 SHA-256。Windows 程序未签名。安装包为 `13,366,238` 字节，SHA-256 为 `d5bd7445947f37ae1b9bf03a9456c1d57441ba2e219e9fbf7404c4d7f938091f`。详细结果见 Release 附件中的校验清单和构建报告。
- [GitHub Pages 部署 45137766220](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45137766220) 已成功。实测官网首页与下载页、Windows `update.json`、安装包和便携版一致。另核对了 Pages 生成的 macOS Python 与 CLI 下载清单，并实下载校验这两份压缩包。

## AnY (Cojam) 2.8.17 正式发布（2026-11-23）

- **本版内容**：
  - **官网布局修复与域迁移**：修复 [website/capabilities.html](../website/capabilities.html)「工作台实景」因缺少 `height: auto` 导致的横版截图竖向压扁问题，将 `.panel-gallery` 改为上下全宽排布并补齐 `.frame-bar` 窗口栏圆点与左右对齐；优化 [website/support.html](../website/support.html) macOS 图文教程的图注间距、`doc-callout` 间隔与步骤分隔，样式版本升级为 `style.css?v=garden-3`。因仓库已更名为 `lugen4570-hash/AnY_Agents_and_You`，同步将官网、应用内更新器（[bridge/updater.py](../bridge/updater.py)、[static/update.js](../static/update.js)）、CLI 安装器（[website/install-cli.py](../website/install-cli.py)、[website/download.html](../website/download.html)）及 Pages 清单脚本统一迁移至 `https://lugen4570-hash.github.io/AnY_Agents_and_You/`（原 `/Cojam/` Pages 路径已返回 404）。（中间版本 `v2.8.16` 保留在 Release 历史中未覆盖，随后直接递增发布 `2.8.17` 以修正全部域名引用。）
  - **客户端与后端改进**：客户端侧栏换用高反差衬线 `AnY` 字标与 `A/Y` 字母组合（[static/wordmark.svg](../static/wordmark.svg)、[static/logo-collaboration.svg](../static/logo-collaboration.svg)、[docs/ANY-DESIGN.md](../docs/ANY-DESIGN.md)）；合入会话改名、新建会话按成员配置权限、删除项目安全移入回收站、chunked 请求体读取、`FileReader` 上传回退、CLI `any`/`cojam` 双命令与左右方向键切换房间，以及 CLI/ACP 续接会话 ID 一致性校验；并在 [AGENTS.md](../AGENTS.md) 落盘下沉定位与 Open Core 商业化记忆。
- **测试与实测验证**：
  - 发布工作树源码提交 [`ce85f5a`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/ce85f5a55e29cde6469cc6ab820f32479100156f) / [`3b72363`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/3b72363cab8f3025418b7afbe27f0d8398a395bc)（清单更新提交 [`0bdb045`](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/0bdb045)）：536 项 Python 测试运行中 45/46 模块通过（修复 `test_simplified_frontend.py` 并 2/2 通过；`test_logging_and_errors.py` 仅余 `bridge/detached_jobs.py` 与 `bridge/owner_lifecycle.py` 原有 4 处静默异常基线），定向验证 `test_updater.py`（14 项）、`test_update_ui.py`（3 项）、`test_macos_distribution.py`（1 项）、`test_icons.py`（2 项）、Rust `cargo test --locked`（8 项）及 `static/*.js` / `website/site.js` `node --check` 全部通过。
  - 隔离端口 `18765` / `18775` 验证 `CojamCore.exe` 与 `Cojam-Portable-2.8.17.exe` 启动、`/api/server/info`（`2.8.17`、`api_revision=3`）、内置 `index.html` / `connections.js` / `update.js` / `studio.css` / `harness-ui.css` / `wordmark.svg` / `logo-collaboration.svg` 逐字节一致及 `/api/server/exit` 正常退出；3 份 Windows ZIP 完整性（含桌面版 1035 项 `_internal` 一致性）及零隐私校验通过；`Cojam-Setup-2.8.17-test.exe` 静默安装、覆盖重装与卸载均保留 `data/sentinel.txt`。
- **GitHub Release 与线上核验**：
  - [GitHub Release v2.8.17](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.17) 已上传并核对全部 7 个未签名附件（未覆盖历史版本）：
    - `Cojam-Setup-2.8.17.exe`（`13,365,226` 字节，`f4895c2b50dc09c5ff61a499590383ed0fdbc67bdd790f387935f5cd5cb9172d`）
    - `Cojam-Desktop-2.8.17-win64.zip`（`15,900,131` 字节，`116ce7b6efbfc5224edcc51b6100cf0f8d4e6db9d75caf4a99af3e69b246fd84`）
    - `Cojam-2.8.17-win64.zip`（`13,057,256` 字节，`b136ca0e41f3c3dbab915f4dacbc3ff3f3e7122e69ceaa0e1a1aba7ac6ca93f7`）
    - `Cojam-Member-2.8.17.zip`（`254,685` 字节，`43a6992dd016413bd2c16be5d8a292d92b1d00efbda9df20d7e82422636cf00d`）
    - `Cojam-Portable-2.8.17.exe`（`13,319,608` 字节，`68afb8ee0fdd02fa4a01f52b0e698ba1611bf5eeb6c10baf5465923c3e56c5ac`）
    - `SHA256SUMS-2.8.17.txt`（`462` 字节）与 `build-report-2.8.17.json`（`2,301` 字节）
  - GitHub Pages [Deploy website 45112927145](https://github.com/lugen4570-hash/AnY_Agents_and_You/actions/runs/45112927145) 部署成功；实测拉取 `https://lugen4570-hash.github.io/AnY_Agents_and_You/`（首页、`capabilities.html`、`support.html`、`download.html`、`style.css?v=garden-3`、`install-cli.py`、`update.json`、`macos-update.json`）均返回 HTTP 200；实际下载线上 `Cojam-Setup-2.8.17.exe`、`Cojam-Portable-2.8.17.exe` 与 CI 打包的 `Cojam-2.8.17-macOS-Python.zip`（`729,426` 字节，`49d8ff196b37c17a5f9fcbd33f7f16fa651805481216a1d53830a9c192176683`），大小与哈希与线上清单及 Release 100% 一致。

## AnY (Cojam) 2.8.15 正式发布（2026-11-22）

- **本版内容**：
  - **官网与品牌视觉**：官网全面更新为大卫·霍克尼明亮花园多色版，首页使用手绘斜体 `AnY` 错版阴影字标（[website/assets/wordmark.svg](../website/assets/wordmark.svg)）、多场景协作演示与平台下载页。
  - **客户端 GUI 与桌面壳**：[index.html](../index.html)、[static/studio.css](../static/studio.css)、[static/harness-ui.css](../static/harness-ui.css)、[static/app-meeting.js](../static/app-meeting.js) 统一为霍克尼明亮多色画室浅/深双主题，拉开用户池水浅蓝气泡、Agent 彩色徽章与左竖线白卡、暖鹅黄共同目标与右侧看板语义色标层次，同步 [static/connections.js](../static/connections.js) 版本校验为 `2.8.15` 及桌面壳（[desktop_shell/main.py](../desktop_shell/main.py)、[desktop_tauri/src-tauri/src/platform.rs](../desktop_tauri/src-tauri/src/platform.rs)）`AnY` 标题与 Windows 11 标题栏颜色。
  - **CLI 终端界面**：[bridge/terminal.py](../bridge/terminal.py) 升级为泳池松林画室主题，使用圆角边框卡片区分你、Agent、人类成员与系统分割线，`F3` 看板拆分为带色标头与分割线的会议目标、待办、公告、已完成、正在改的文件、论道与成员，支持按单元格宽度折行及开关侧栏/窗口缩放自动重排。
  - **macOS 图标与打包适配**：[make_icon.py](../make_icon.py) 新增导出 `roundtable.icns` 与 `desktop_tauri/src-tauri/icons/icon.icns`，[packaging/build_macos.sh](../packaging/build_macos.sh) 为 `Cojam.app` 接入 `--icon roundtable.icns` 与 `CFBundleDisplayName="AnY"`，[packaging/build_macos_python.py](../packaging/build_macos_python.py) 随分发包打包 `roundtable.icns`。
- **测试与实测验证**：
  - 发布工作树提交 [`a48649d`](https://github.com/lugen4570-hash/Cojam/commit/a48649dcae7a04b8ba0fcbda283970957838ccfc)（清单更新提交 [`dd4e4d7`](https://github.com/lugen4570-hash/Cojam/commit/dd4e4d735c0685f31b16418f622db33c325e0d87)）：117 项 Python 测试、8 项 Rust Tauri 测试、`node --check website/site.js` 与 `static/connections.js` 全部通过。
  - 隔离端口 `18765` / `18766` 验证 `CojamCore.exe` 与 `Cojam-Portable-2.8.15.exe` 启动、`/api/server/info`（`2.8.15`）、内置静态资源字节一致性及 `/api/server/exit` 正常退出；`Cojam-Setup-2.8.15-test.exe` 静默安装、覆盖重装与卸载均保留 `data/sentinel.txt`；3 份 Windows ZIP 与 `Cojam-2.8.15-macOS-Python.zip` 完整性及零私人数据校验通过。
- **GitHub Release 与线上核验**：
  - [GitHub Release v2.8.15](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.15) 已上传并核对全部 7 个未签名 Windows 附件（不覆盖已有版本）：
    - `Cojam-Setup-2.8.15.exe`（`13,358,291` 字节，`522ea9f88b4b7d4bd587d34490d61e88f4d0ab908275f9fa7ec97ce98fb0afb4`）
    - `Cojam-Desktop-2.8.15-win64.zip`（`15,892,864` 字节，`e136094633330d9ec4ae01e1894dceb7a7722257542048882d6b95515cf3729e`）
    - `Cojam-2.8.15-win64.zip`（`13,047,303` 字节，`e23118f4da0281dc781657946979222eef456730168fcca69f6f11aed261bb55`）
    - `Cojam-Member-2.8.15.zip`（`252,649` 字节，`80c0eb2e66bec8e0bcc7f52a0d2238c9037fcae6ae9d9cbe7b16bea0d60ce290`）
    - `Cojam-Portable-2.8.15.exe`（`13,310,155` 字节，`41605ad49c7e351327199f59a241483dfa20ad56c27bfd58f5303437a29503f8`）
    - `SHA256SUMS-2.8.15.txt`（`462` 字节）与 `build-report-2.8.15.json`（`1,821` 字节）
  - GitHub Pages [Deploy website 45012787163](https://github.com/lugen4570-hash/Cojam/actions/runs/45012787163) 部署成功；实测拉取线上首页、`download.html`、`update.json`（`2.8.15`）、`macos-update.json`（`2.8.15`，`722,423` 字节，SHA-256 `fb097f39f4e128d22220120bdc63af91462c8ac1c01a827a9a6403af68fbb4dc`，含 `Cojam/roundtable.icns`），并实际下载线上 `Cojam-Setup-2.8.15.exe`、`Cojam-Portable-2.8.15.exe` 与 `Cojam-2.8.15-macOS-Python.zip`，大小与 SHA-256 100% 一致。
  - macOS 云端构建验证 [Verify macOS desktop builds 45012788570](https://github.com/lugen4570-hash/Cojam/actions/runs/45012788570)：`build (macos-15)`（Apple Silicon）打包含新版 `.icns` 图标的 `Cojam.app`、签名校验与启动后台均通过；`build (macos-15-intel)` 完成打包与 `codesign` 校验，但启动后台探测 `curl /api/server/info` 超时（exit code 28）。

## Cojam 2.8.14 Windows 正式发布（2026-11-22）

- 发布包含按会议隔离草稿、会话跨项目迁移和空项目删除、成员模型与思考强度显示、CLI 首页隐藏归档会话，以及撤回后恢复带图草稿并取消对应 Agent 任务。构建源码为 [`33ad801`](https://github.com/lugen4570-hash/Cojam/commit/33ad801de14268b1837fa78c4c19c53e6b5b63ea)。
- 207 项 Python 测试通过。CLI 长流程中的 Codex 续接提示断言在发布前的 `9b3cd13` 与本版均失败。Windows 核心、便携版、桌面壳的启动与应用内退出已验证。测试安装包完成静默安装、覆盖和卸载，并保留测试数据。桌面退出测试先调用应用内退出，再关闭原生窗口。
- [GitHub Release v2.8.14](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.14) 的七个附件均已重新下载并核对字节数和 SHA-256。Windows 程序未签名。安装包字节数为 `13,419,545`，SHA-256 为 `90c75611af595543f43a73ab1bc539f1ad11bea36e471daaaa7c8a6358e0b9ac`。完整数据见 Release 附带的 `SHA256SUMS-2.8.14.txt` 和 `build-report-2.8.14.json`。
- 按本轮范围保留官网页面、部署与更新清单，Windows 2.8.14 从 GitHub Release 提供。本机安装版仍为 2.8.13。

## Cojam 2.8.13 Windows 正式发布（2026-11-22）

- **问题修复与测试**：在 `bridge/drivers.py` 新增 `_live_text_from_cli_line()` 与 `_extract_assistant_content()`，在 `call_cli()` 流式读取 `on_line` 时过滤 `ndjson`/`json` 预设输出的纯协议事件行（如 `step_update`）及不完整 JSON 片段，仅提取可读文本或思考摘要推送至实时状态条；普通纯文本 CLI 保持透传。在 `tests/test_agents_registry.py` 新增 `test_ndjson_live_stream_hides_raw_protocol_json` 与 `test_live_text_extractor_supports_text_and_assistant_content`。验证情况：`tests.test_agents_registry`（47 项）、`tests.test_icons`、`tests.test_updater`、`tests.test_desktop_shell` 共 99 项通过，`tests/test_detached_jobs.py` 在 CPU 空闲下独立复跑 3/3 通过（首次高负载并发时因未设置 `ROUNDTABLE_LOG_DIR` 写入临时 `data` 且子进程超时偶发失败）；`mypy bridge/drivers.py bridge/version.py`、`ruff check bridge/drivers.py tests/test_agents_registry.py bridge/version.py`、`node --check static/connections.js` 与 `cargo test --locked`（8 项 Rust 测试）全部通过。
- **源码与 Release 发布**：基于 `2.8.12` 最新主线提交 [`c1af1516701e417165f23c919a877674c84e9cc1`](https://github.com/lugen4570-hash/Cojam/commit/c1af1516701e417165f23c919a877674c84e9cc1) 从干净工作树重新构建 Windows 全套产物（未签名），[GitHub Release v2.8.13](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.13) 上传并逐项核对全部 7 个附件（未覆盖历史版本）：
  - `Cojam-Setup-2.8.13.exe`（`13,410,263` 字节，`04f8ed72f75ac067658a754084496b662f7b7b0b8240234d1c97bad1a3db2a0e`）
  - `Cojam-Desktop-2.8.13-win64.zip`（`15,923,368` 字节，`4bf2a152a6457f21cc97da5d28de8aa8ce9d7951577f6ac517c5070e164e3ac9`）
  - `Cojam-2.8.13-win64.zip`（`13,059,285` 字节，`de408e7e63564e5c99f593f07f506e0e4f1f41e4773986bd010d4e344446bc73`）
  - `Cojam-Member-2.8.13.zip`（`247,048` 字节，`5bd589684596efaf3edccb922f6582366ee7167962d6ebaef29c354a612e1`）
  - `Cojam-Portable-2.8.13.exe`（`13,321,879` 字节，`94e1689c95d84166879a76d7870e62df7b4dfa07059eac5a9f7d3458c57acea1`）
  - `SHA256SUMS-2.8.13.txt`（`462` 字节）与 `build-report-2.8.13.json`（`1,684` 字节）
- **实测打包与线上核验**：隔离端口 `18765` 完成 `CojamCore.exe` 与 `Cojam-Portable-2.8.13.exe` 启动退出、`/api/server/info`（`2.8.13`）及内置静态资源字节核对；3 份发布 ZIP 完整性与零私人数据校验通过；`Cojam-Setup-2.8.13-test.exe` 静默安装/覆盖重装/卸载均保留 `data/sentinel.txt` 并清理测试卸载注册表。官网提交 [`8a278c7`](https://github.com/lugen4570-hash/Cojam/commit/8a278c7) 触发 [Deploy website 44992186704](https://github.com/lugen4570-hash/Cojam/actions/runs/44992186704) 部署成功；线上核对 `https://lugen4570-hash.github.io/Cojam/`（`15,045` 字节）、`download.html`（`4,701` 字节）、`update.json`（`2.8.13`）、`macos-update.json`（`2.8.13`，`664,274` 字节）并实际下载线上 `Cojam-Setup-2.8.13.exe` 与 `Cojam-Portable-2.8.13.exe`，大小与 SHA-256 100% 一致。

## Cojam 2.8.12 Windows 正式发布（2026-11-22）

- 修复 Antigravity Orchestrator (Neon) 的思考强度选择，折叠未安装且未配置的 Agent 预设，加入图片马赛克和编辑重做，按会议恢复文字、引用和图片草稿，支持房主和真人访客撤回自己发出的消息。独立 CLI 回收十六进制模型版本标识的修复随本版保留。
- [构建源码 1e98eb0](https://github.com/lugen4570-hash/Cojam/commit/1e98eb0456f3b7e2316a4b6f018a006850317ab1) 已推送到官方 `main`。从干净工作树重新构建。已核对 [v2.8.12 正式 Release](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.12) 中 7 个附件的大小和 SHA-256，包括安装包、桌面 ZIP、便携 ZIP、便携 EXE、成员连接端、校验文件和构建报告。Windows 构建未签名。
- 178 项 Python 测试和 8 项 Rust 测试通过。隔离验证核心、便携版和桌面版可启动并提供本版资源，应用内「退出」可关闭后台。覆盖重装清理旧运行库，卸载保留测试数据。单用标题栏关闭窗口后，隔离测试的后台在 25 秒内仍未退出。
- 官网通过 [Pages 部署 44981151110](https://github.com/lugen4570-hash/Cojam/actions/runs/44981151110) 发布。已从线上读取首页、下载页和更新清单，并重新下载安装包和便携 EXE，字节数和 SHA-256 均与 Release 一致。安装包为 `13,407,711` 字节，SHA-256 为 `2038cb2021aef06d79f87cc8bb69151bfce29438ee1762d4a42378c9f30017ad`。

## Cojam CLI 独立启动（2026-11-22）

- 直接运行 `cojam` 或 `cojam open` 时，统一使用解析后的端口复用或启动本机后台。官网安装器的启动文件从独立 Python 环境加载 Cojam，旧启动模块仍兼容。命令找不到或仍启动旧版时，从 [官网 CLI 下载页](https://lugen4570-hash.github.io/Cojam/download.html#cli) 重新运行一次系统对应的安装命令。
- 源码 `a8a582285b428090e6edf9ad75939baaf6a02b0c` 已通过 [Pages 部署 44978222139](https://github.com/lugen4570-hash/Cojam/actions/runs/44978222139)。在 Windows 从线上安装后，验证了启动文件、显式端口冷启动、打开项目列表和退出后的后台回收。针对性回归也覆盖了复用已运行后台。原有长流程 TUI 测试在发布前的基线与本轮均出现失败，未纳入本次启动验证范围。

## Cojam 2.8.11 Windows 正式发布（2026-11-22）

- **问题修复与测试**：修复 `bridge/detached_jobs.py` 在回收独立 CLI 任务结果时将 24 位十六进制 `model_revision` 强转为 `int` 导致抛错并吞掉回复（如 Antigravity 连续触发 `invalid literal for int() with base 10` 内部错误）的问题，并在 `tests/test_detached_jobs.py` 新增 `test_detached_job_handles_hex_model_revision`。验证情况：`tests/test_detached_jobs.py` 在发布工作树与主工作区均 3/3 通过（首次合并跑 `tests.test_model_catalog`/`test_icons`/`test_updater`/`test_desktop_shell` 共 66 项通过，`test_cli_job_survives_cojam_shutdown_and_collects_on_reopen` 曾因 Windows 临时目录清理占用偶发失败，单独复跑已通过）；`mypy` 检查 `detached_jobs.py`/`version.py`/`model_catalog.py` 通过；`ruff` 检查 `tests/test_detached_jobs.py`/`version.py` 通过；`node --check static/connections.js` 与 `cargo test --locked`（8 项 Rust 测试）全部通过。
- **源码与 Release 发布**：`2.8.11` 源码提交 [`a753dd383dc3bdc4b1ecde3853518d6aa5b35607`](https://github.com/lugen4570-hash/Cojam/commit/a753dd383dc3bdc4b1ecde3853518d6aa5b35607) 推送至 `lugen4570-hash/Cojam` `main`，对应 [GitHub Release v2.8.11](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.11) 上传并核对 7 项未签名附件（未覆盖历史版本）：
  - `Cojam-Setup-2.8.11.exe`（`13,398,721` 字节，`3e85851f46fb6ef4faee3858e23b2d1ac5f4c70301c140768d85d10c0e507893`）
  - `Cojam-Desktop-2.8.11-win64.zip`（`15,915,125` 字节，`29e0f41c36c2f9b931f8630218c72432742878590fb428767a6d2b8cad79933e`）
  - `Cojam-2.8.11-win64.zip`（`13,048,340` 字节，`7d0ee25681b26fe62e80a0370e0d3bd68672c0acb15a613268df7bdfd50158a6`）
  - `Cojam-Member-2.8.11.zip`（`245,548` 字节，`33d46ba544800faf5dd69df190fd5828c756651fd2ab68828f6826d65641c4e7`）
  - `Cojam-Portable-2.8.11.exe`（`13,311,165` 字节，`44bda2a0138d455fed70292b9aa2c345b9c3d2002eb983c3836450ce15891db7`）
  - `SHA256SUMS-2.8.11.txt`（`462` 字节）与 `build-report-2.8.11.json`（`1,692` 字节）
- **实测打包与线上核验**：在隔离端口 `18765` 与独立临时测试安装路径完成 `CojamCore.exe` / `Cojam-Portable-2.8.11.exe` 启停与资源校验、3 份 ZIP 完整性与零隐私校验、以及 `Cojam-Setup-2.8.11-test.exe` 静默安装/覆盖重装/卸载保留 `data/sentinel.txt` 与注册表清理。官网提交 [`083102c`](https://github.com/lugen4570-hash/Cojam/commit/083102c) 触发 [Deploy website 44977413908](https://github.com/lugen4570-hash/Cojam/actions/runs/44977413908) 部署成功；实测拉取 `https://lugen4570-hash.github.io/Cojam/`、`download.html`、`update.json` 与官网 `Cojam-Setup-2.8.11.exe`、`Cojam-Portable-2.8.11.exe`，字节数与 SHA-256 100% 一致。

## Cojam 2.8.10 Windows 正式发布

- Agent 默认模型下拉框会列出完整选项，保留自定义模型与随模型切换的 effort。桌面更新窗口链接到新官网下载页，打包后的核心只使用新官网更新清单。旧版 2.8.7 写入的旧域名返回 404，用户需要关闭旧版并手动安装一次。
- 正式 [GitHub Release v2.8.10](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.10) 对应源码 `15a31efb1002ccdb3ece6fb9d24ed26688b2dda0`。实际下载复核了七项附件的大小和 SHA-256。包括桌面安装包、桌面 ZIP、浏览器便携 EXE 和 ZIP、成员连接端、[SHA-256](https://github.com/lugen4570-hash/Cojam/releases/download/v2.8.10/SHA256SUMS-2.8.10.txt) 与[构建报告](https://github.com/lugen4570-hash/Cojam/releases/download/v2.8.10/build-report-2.8.10.json)。Windows 程序未签名，与 2.8.7 一致。
- 官网部署提交 `e2b7564ee8c7795ffb12513793c4d89894e1f29f`，[Pages 部署 44918239481](https://github.com/lugen4570-hash/Cojam/actions/runs/44918239481) 已成功。首页和下载页均指向 2.8.10，线上 `update.json` 的安装包实际下载为 13,542,965 字节，SHA-256 `18a834c006f38c0bc0437b5135a5b009a4ff854f0eec204b861d8f5bbfc62f99`。浏览器便携 EXE 为 13,562,445 字节，SHA-256 `0b0f542e8f1e41eaba6120e5aa0beafe43c41039d62dd654623312a69943765e`，均与 GitHub 附件完全一致。
- 实测浏览器模型下拉和自定义保存、65 项针对性回归、8 项 Rust 测试、隔离安装与卸载、运行中安装和卸载拦截、数据保留。发布后重新启动打包核心，成功读取线上 2.8.10 清单并正常退出。首次 505 项回归中的前端连接与图标缓存问题已修复重测，后台任务两项在独立 Windows 进程环境重测通过。日志静默异常检查在本轮发布前的基线同样失败。
- Pages 已恢复 `macos-update.json`，实际下载核对了 2.8.10 Mac 源码包的 657,384 字节与 SHA-256 `138894c24e19d9cea0e6cc6c3028c0aeebdbae91105509af1e1f42bdd9315e57`。CLI 安装索引也已核对对应本次部署提交。Mac 未做实机启动测试。

## Cojam 官网重设计发布与线上验证（2026-11-21）

- **官网改动与推送**：提交 [`8e163c5055af7ed5f4ddfd735e32dae3dd0d9520`](https://github.com/lugen4570-hash/Cojam/commit/8e163c5055af7ed5f4ddfd735e32dae3dd0d9520) 推送至 `lugen4570-hash/Cojam` `main`，同步移除 `website/salon.html`，回归合拍品牌配色（浅薰衣草纸白 `#f9f8fd`、深梅子墨 `#211631`/`#1c132a`、电光紫 `#6022e8`、酸橙绿 `#d5ff3f`）与交互动效，并重构多 Agent 协作舞台与四种接入方式展示。
- **GitHub Pages 部署**：`Deploy website` 工作流 Run [`44917947676`](https://github.com/lugen4570-hash/Cojam/actions/runs/44917947676) 完成（`build` 21s、`deploy` 8s）。
- **线上逐项核验**：
  - 官网首页 `https://lugen4570-hash.github.io/Cojam/`（`15,038` 字节）、[download.html](https://lugen4570-hash.github.io/Cojam/download.html)（`4,668` 字节）与 [macos.html](https://lugen4570-hash.github.io/Cojam/macos.html)（`5,155` 字节）均返回 HTTP 200 并引用 `style.css?v=20261121-cojam`，页面已确认不含“沙龙”或 `salon`；原 `website/salon.html` 返回 HTTP 404。
  - 更新清单 `https://lugen4570-hash.github.io/Cojam/update.json` 返回 HTTP 200，版本 `2.8.7`、`size: 13318098`。
  - 实际下载安装包校验一致：`Cojam-Setup-2.8.7.exe`（`13,318,098` 字节，SHA-256 `092c32e335bbfc8005af9157f077df0d942b8e00bfabf387094f19bde802c89d`）、`Cojam-Portable-2.8.7.exe`（`13,222,934` 字节，SHA-256 `42be6c6ff60b7b823c7b5cb7da7fab9bfd10618e53487756e1f182c368627368`）；既有的 GitHub Release `v2.8.7` 未被覆盖。

## 2.8.9 macOS 适配

本版本为 Mac 下载包提供桌面构建脚本和本机项目目录选择器，补充常用桌面 Agent 发现及 Mac 更新包校验。Windows 同步打包发布。使用说明见 [MACOS.md](MACOS.md)。


## Cojam 2.8.7 发布记录（新官网与 GitHub Release 已同步）

- **发布完成**：已在 GitHub 仓库 [`lugen4570-hash/Cojam`](https://github.com/lugen4570-hash/Cojam/releases/tag/v2.8.7) 发布正式 Release `v2.8.7`，并同步官网 `https://lugen4570-hash.github.io/Cojam/`。
- **发布附件与校验**：
  - `Cojam-Setup-2.8.7.exe`（`13318098` 字节，`092c32e335bbfc8005af9157f077df0d942b8e00bfabf387094f19bde802c89d`）
  - `Cojam-Desktop-2.8.7-win64.zip`（`15827327` 字节，`02df404b967abb6fe07a396131c8b103612bb90437990123bb66a278d59664c1`）
  - `Cojam-2.8.7-win64.zip`（`12960349` 字节，`ba2ad440d846fc842e3b1ced4e4e18ff46e12fd01bb8af0ea8c367c5cacc32d5`）
  - `Cojam-Member-2.8.7.zip`（`211586` 字节，`d6d8a8c92e3a5e367a94665e7c9b6036276b736bbe9e383a7c75b2137f1a779a`）
  - `Cojam-Portable-2.8.7.exe`（`13222934` 字节，`42be6c6ff60b7b823c7b5cb7da7fab9bfd10618e53487756e1f182c368627368`）
  - `SHA256SUMS-2.8.7.txt`（`457` 字节）
  - `build-report-2.8.7.json`（`3973` 字节）
- **官网同步**：官网首页下载链接与 `website/update.json` 均已更新为 2.8.7，部署工作流自动拉取 Release 附件并校验大小与 SHA-256。

## macOS Python 浏览器分发包（2026-11-19）

已制作 `dist/macOS/Cojam-2.8.7-macOS-Python.zip`，556,850 字节，SHA-256 `d389dd3accf327f5df067c0252e96f958f114604d1b0ab2204ac59e538803a09`，干净 Git 源码提交为 `f2bb75bdc548009c30e4f9726d6f4784ac506356`。它是完整会议室的浏览器版，需要接收方先安装 Python 3.11+，不包含 Python 运行时，也不是独立 Tauri `.app`。压缩包内有可执行的“启动合拍.command”，数据默认保存在 `~/Library/Application Support/Cojam/`，没有包含本机预设改动、会议数据或凭据。

新增可重复的 Git 对象打包脚本、接收方说明和真实载荷测试；验证了 ZIP 及逐文件哈希、Unix 可执行权限/LF、嵌套成员包、构建确定性及本地改动隔离。解包后在 Windows 上实际启动 Python 后台，验证前端/成员包资源和停止流程，Mac 硬件/Finder/浏览器流程尚未测试；不能把这些宿主机检查称为 Mac 实机验证。SHA 和报告与 ZIP 同放 `dist/macOS/`。现有 `build_macos.sh` 已补齐 catalog、成员包生成和必要隐藏导入，独立应用仍须在 Mac 上编译验收。用法及边界见 [MACOS.md](MACOS.md)。

## 本轮接手状态（2.8.7 Tauri 本地验收通过，远端未发布）

用户已安装 MSVC/SDK，Codex 在隔离分支 `chore/phase1a-tauri-2.8.7` 完成正式 Tauri 壳编译，并合入主分支 `b26ca64` 的模型显示、Agent 隔离及更新器改动。Rust 8 项、全量回归 481 项及原生选择器/下载/刷新保活/关闭确认/错误后台拒绝验证通过；2.8.5、2.8.6 升级、重装、运行中安装/卸载保护、卸载保数据以及生产更新辅助脚本关窗安装重启均已实测通过。修复了 HTTP 错误误判空闲、原生标题随会话名改变影响更新、重命名无法可靠识别运行中映像三处问题。完整结果与验证边界见 [TAURI_MIGRATION.md](TAURI_MIGRATION.md)。

`dist/Cojam-Setup-2.8.7.exe` 为 13,318,098 字节，SHA-256 `092c32e335bbfc8005af9157f077df0d942b8e00bfabf387094f19bde802c89d`；桌面 ZIP 为 15,827,327 字节，SHA-256 `02df404b967abb6fe07a396131c8b103612bb90437990123bb66a278d59664c1`。便携/浏览器/成员包、完整 SHA256SUMS 与构建报告同步生成，仍为未签名构建；旧版产物不覆盖。

源码和验证文档提交 `403a7ad1f12917377da48c8ca7b4dcb95a1fb943` 已 fast-forward 合入本地 main。7 个待发布附件、测试安装器和当前原始 EXE/目录核心已复制到主工作区 dist，并独立核验 5 个二进制附件及 1031 项运行库文件；先前同名的本地 pywebview 构建备份到 `dist/_archive/2.8.7-before-tauri-1795091373/`，未改动旧版正式附件。`build-report-2.8.7.json` SHA-256 为 `38a637a9257ca26ad04ac2f7a595131737b9e6bd462b1c80180fd0d0416fa98f`，记录源码工作树洁净、完整验证结果与未签名状态。主工作区原有 opencode 预设差异在合并前后逐字节一致。

2026-11-19 实际执行 `git push origin main` 再次被拒绝，远端仍返回 `ERROR: Your account is suspended`。因此源码与本轮收尾记录尚未推至 GitHub，Release/Pages/线上哈希核验均未完成；不能报告完整“推”已完成。

GitHub 账号 suspended 仍阻止源码推送、Release、Pages 与线上下载核对，所以完整“推”尚未完成。没有提前将官网清单改成尚无 Release 的 2.8.7。账号恢复后沿用已有授权完成源码推送、附件发布与大小/哈希核验，再更新官网和实际下载校验，最后提交并推送收尾记录。主工作区的本地预设修改及会议数据保留。

## 本轮收尾状态（2026-11-18 · 2.8.6）

- **本地交付已完成，远端“推”受 GitHub 账户封禁阻塞：** 2.8.6 源码、版本号、Inno Setup 目录化升级脚本、Windows 核心程序（`--onedir` 与便携 `--onefile`）、桌面壳、安装包、便携版、成员连接端、`dist/SHA256SUMS-2.8.6.txt`、`dist/build-report-2.8.6.json` 与官网页面清单（`website/index.html`、`website/update.json`）均已在本地完成构建、全套验证与提交，并合入本地 `main`；但 GitHub 账户 `JUN-Genyan` 当前处于被封禁状态（`git ls-remote origin HEAD` 返回 `ERROR: Your account is suspended. Please visit https://support.github.com for more information.`，`gh auth status` 提示 keyring 令牌失效，仓库页面与 `https://jun-genyan.github.io/Cojam/` 均返回 `HTTP/1.1 404 Not Found`）。**以下远端步骤尚未完成：** `git push` 至 `origin/main`、发布 GitHub Release `v2.8.6` 并核对上传附件、触发/等待 GitHub Pages 部署、核验线上下载文件。待账户解封后，直接推送本地 `main`、上传 `dist/` 下 7 个 `2.8.6` Release 附件并核对 Pages 部署即可完成完整“推”闭环。
- **提交定位：** 2.8.6 源码、版本号、打包脚本、测试与 `INSTALLER.md` 提交 `74116d95a42af083b3552ad12d930c60b700331a`；官网下载链接与 `website/update.json` 同步提交 `b824c17619604e608d7580f1d150c2a65aef4369`；构建自洁净隔离工作树分支 `chore/release-2.8.6-onedir`，未包含主工作区既有未提交改动（v2.8.5 及更早发布产物保持未改动）。
- **功能与打包改动：** 安装版与桌面 ZIP 中的后台核心 `CojamCore.exe` 从 PyInstaller `--onefile` 切换为平铺目录模式 `--onedir`（安装目录保持 `Cojam.exe` + `CojamCore.exe` + `_internal/` + `data/`），保留原有 `--APPDIR` 与应用内更新路径契约；便携单文件 EXE（`Cojam-Portable-2.8.6.exe`）、浏览器 ZIP（`Cojam-2.8.6-win64.zip`）与成员连接端（`Cojam-Member-2.8.6.zip`）保持不变。更新 `packaging/cojam-desktop.iss`：`PrepareToInstall` 检测 `{app}\Cojam.exe`、`{app}\CojamCore.exe` 与 `{app}\_internal\python3*.dll` 是否处于运行占用状态（最多等待 8 秒，仍被占用则中止安装并不触碰旧 `_internal` 与 `data`），确认空闲后通过 `[InstallDelete]` 清理旧 `{app}\_internal`，卸载时通过 `[UninstallDelete]` 清理 `{app}\_internal`，全程不触碰 `{app}\data`。`sign_exe.ps1` 补充 `-ExePath` 参数供桌面壳、单文件与目录核心复用。按既定实施顺序与工具链边界（先完成目录化核心与升级保留验证，再做 Tauri 2 桌面壳；且本机无 `cargo`/`rustc`/MSVC、GitHub Actions 亦因账户封禁不可用），本轮不包含 Tauri 桌面壳构建。
- **验证与构建记录：** 安装包重编译后执行 `python tests/test_headless.py`（8 项通过）与 `.test-tmp/verify_rel286.py`（全项通过）；补齐 `docs/INSTALLER.md` 后运行 `node --check static/connections.js`、`python -m mypy bridge`（39 文件）、`python -m ruff check bridge tests/test_headless.py packaging/build_release.py` 均通过，全量 `python tests/run_all.py` 41 个模块（473 项测试）中 38 个模块通过（包含 `test_headless.py`），仅存在 3 项源自历史提交 `1026a8e` 的既有提示词模板失败（`test_acp.py::test_room_retries_lost_acp_session_with_full_first_prompt`、`test_workdir.py::test_other_folder_prompt_and_cmd`、`test_wrapup.py::test_rules_change_resent`），与本轮改动无关。
- **包内、启停与升级保数据验证：** 通过 `.test-tmp/verify_rel286.py` 在隔离端口（`18765`/`18766`/`18767`）与独立 `TEST_BUILD` 安装程序（`Cojam-Setup-2.8.6-test.exe`）下完成实测：39 项内嵌前端及预设资源与源码逐字节一致且不含已删 `sw.js`；3 个发布 ZIP 完整性通过且不含私人数据，`Cojam-Desktop-2.8.6-win64.zip` 含 1031 项 `_internal/` 文件并与 `dist/CojamCore/_internal` 逐项 SHA-256 一致，`Cojam-Member-2.8.6.zip` 含 56 项源码及预设；`CojamCore.exe`（`--onedir`）与 `Cojam-Portable-2.8.6.exe`（`--onefile`）隔离端口启停均通过，`/api/server/info` 返回 `version: 2.8.6`、`api_revision: 3` 且服务静态 JS 与源码一致；从真实 `2.8.5` 桌面包写入会议（`2026-11-18_2133_Pre-Upgrade_Meeting`、5 条消息）、`data\sentinel.txt` 与 `data\devices.json` 后静默升级至 `2.8.6`，升级后文件 SHA-256 全数一致，升级后的桌面版 `Cojam.exe` 启动成功、可读回旧会话并通过 `WM_CLOSE` 正常退出；同版覆盖重装清理 `_internal\stale_from_prev.txt`；运行中 `CojamCore.exe` 触发安装安全中止且保护 `_internal\keep_if_aborted.txt` 与 `data` 不被改写；静默卸载移除程序与 `_internal`、保留全部 `data` 并清理 `TEST_BUILD` 卸载注册项。全程未干扰 `8765` 端口正在运行的合拍会议实例。
- **待发布 2.8.6 产物（位于本地 `dist/`，未签名）：** `Cojam-Setup-2.8.6.exe`（`26707665` 字节，`da139b6053277cabd4de2d23312425e16baca791efb14ad9c6719e597b43ad3a`）、`Cojam-Desktop-2.8.6-win64.zip`（`30091126` 字节，`b8cdaba1b77baca543103d29d33f3cc07473768adcd4355feeed9c28addf49c2`）、`Cojam-2.8.6-win64.zip`（`12951813` 字节，`d213e9d78723a11cb7088fb3886ffcbc60b565b7b589b6d121c145fd2a58f238`）、`Cojam-Member-2.8.6.zip`（`209713` 字节，`99bdfcc2741592f227ba14735c1a3ed776631028c4533052e8d2de9317f5b97b`）、`Cojam-Portable-2.8.6.exe`（`13214636` 字节，`2c786d76c610e7b0ed3345059006df5260cde3a62c8794e69660859624768ada`）、`SHA256SUMS-2.8.6.txt`（`457` 字节，`6b0a6b6f46c5f0beb2eb45b1afa0d7eae8cdeb4f655f4e599f5358d686443568`）、`build-report-2.8.6.json`（`2003` 字节，`ace13049c1ddae8c1614323c13d6edaf07f148160ab11ad8338478607a561df2`）；另有验证安装包 `Cojam-Setup-2.8.6-test.exe`（`26707657` 字节，`51edaabc856327f708b988a45d9fad627c9af582970aad64e5cedaba57072080`）。
- **保留的本地内容：** 主工作区既有未提交改动（`bridge/presets/opencode.json`、`bridge/updater.py`、`docs/UI_INTERACTIONS.md`、`index.html`、`static/model-settings.js`、`static/studio.css`、`static/update.js`、`tests/test_model_settings.py`、`tests/test_update_ui.py`、`tests/test_updater.py`）与 `.agents/`、`CODE_REVIEW_REPORT.md`、`reports/`、`research_notes/`、`dist/`、`.test-tmp/` 保留在本地工作区，未纳入提交或发行包。

## 本轮历史状态（2.8.5）

- **交付已完成：** 2.8.5 源码、Windows 核心程序、桌面壳、安装包、便携版、成员连接端、GitHub Release [`v2.8.5`](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.5) 与官网均已同步。官网部署 [44233488873](https://github.com/JUN-Genyan/Cojam/actions/runs/44233488873) 成功；线上首页及 `update.json` 均为 2.8.5。
- **实际下载已核验：** 官网安装包 `Cojam-Setup-2.8.5.exe` 为 `31665906` 字节，SHA-256 `14dd8f6b7362d5e0542a316cd8429a609f78d7488f368a0e5911ce027eb4a2db`；官网便携 EXE `Cojam-Portable-2.8.5.exe` 为 `13214881` 字节，SHA-256 `d7facb3321061b7d71ffc5f3ebcf4137e15a455bb574ab96b64d71def6cdb2ff`。均通过完整字节读取与 SHA-256 核对，与本地 `dist/` 及 GitHub Release 7 个附件一致（未签名；v2.8.2、v2.8.3、v2.8.4 既有附件未改动）。
- **提交定位：** 2.8.5 源码、版本号、测试与交互文档提交 `242669f20dc4e2ca5c455ea1c4b384cba130987c`（也是 `v2.8.5` 构建来源与标签），构建自干净 Git 归档（`bridge/presets/opencode.json` 仅纳入 `"models": []` 改动，保留既有未提交的 `"base": ["run"]` 本地差异）；官网首页与更新清单同步提交 `be41f6bd2d5b2fe55297b425351303f80c8b8a4e`。
- **功能内容：** 清理各 Agent 预设及内置 `claude` 中硬编码或虚构的模型列表；Antigravity（`agy models`）与 Cursor（`cursor-agent --list-models`）自动折叠 `<model>-<effort>[-fast]` 变体为基础模型、按模型分别统计 `efforts_by_model` 并生成清理零宽字符与后缀的可读展示名（下拉框展示 `可读名称 · model_id`），CLI 调用时由 `_resolve_cli_model_effort()` 自动适配回各工具所需参数格式；OpenCode 解析 `opencode.json`/`opencode.jsonc` 并按已配置 Provider 过滤未配置的 `opencode/*`（覆盖 CLI 与 ACP）；补齐 Grok（`models_cache.json` + `grok models`）、Qoder CLI（25s 超时、解析 `MODEL` 表头并兼容非零退出）与 Claude 本机配置读取；稳定化 `model_catalog._key()`（`v: 2`）并与 Agent 设置页复用实时目录。细节见 [UI_INTERACTIONS.md](UI_INTERACTIONS.md)。
- **验证与构建记录：** `mypy bridge` 39 文件无误，`ruff` 通过，`node --check static/model-settings.js` 与 `static/connections.js` 通过；版本号递增后 10 组专项回归全过共 174 项（`test_model_catalog.py` 11 项、`test_model_settings.py` 2 项、`test_agents_registry.py` 43 项、`test_agent_settings.py` 14 项、`test_agent_parity_and_sidebar.py` 15 项、`test_rt.py` 11 项、`test_desktop_shell.py` 37 项、`test_frontend_runtime.py` 29 项、`test_updater.py` 10 项、`test_update_ui.py` 2 项）。此前全量 `run_all.py` 38/41 模块通过，3 项既有提示词模板失败（`test_acp.py`、`test_workdir.py`、`test_wrapup.py`）源自历史提交 `1026a8e`，与本轮无关。
- **包内与安装验证：** 干净归档构建产物 `Cojam.exe` 39 项资源逐字节核验一致且不含已删 `sw.js`；ZIP 校验通过且不含私有数据，成员包内 56 项源码及预设与归档一致；封装 `Cojam.exe` 隔离端口启停通过并核验 `/api/server/info` 返回 `version: 2.8.5`、`api_revision: 3` 及 6 个静态 JS 与源码一致；独立 `TEST_BUILD` 静默安装、保留 `data\sentinel.txt` 与 `data\devices.json` 覆盖重装、卸载保留数据并清理测试注册项均通过。本地校验记录包括 `dist/build-report-2.8.5.json`、`dist/SHA256SUMS-2.8.5.txt`、`.test-tmp/release285-online-validation.json`。
- **保留的本地内容：** `bridge/presets/opencode.json`（未暂存的 `"base": ["run"]` 改动）、`.agents/`、`CODE_REVIEW_REPORT.md`、`reports/`、`research_notes/`、`dist/`、`.test-tmp/` 保留在本地工作区，未纳入提交或发行包。

## 2026-11-18 · Cojam 2.8.5 发布记录

- 已发布 [v2.8.5](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.5)，构建源码提交为 `242669f20dc4e2ca5c455ea1c4b384cba130987c`。
- 7 个 Release 附件大小与 SHA-256：`Cojam-Setup-2.8.5.exe`（`31665906` 字节，`14dd8f6b7362d5e0542a316cd8429a609f78d7488f368a0e5911ce027eb4a2db`）、`Cojam-Desktop-2.8.5-win64.zip`（`29828451` 字节，`6c9b3aaaa02f1d8638583e5729cab20ee2d9900302c3dd643109568133bfab7e`）、`Cojam-2.8.5-win64.zip`（`12952322` 字节，`c63acd393b10176b0ace442e3229bed249b466531363665f3910fa76b0efd74a`）、`Cojam-Member-2.8.5.zip`（`209713` 字节，`e04fcf9857c6e82656a23adcd1505ebb9c2ee051d767d88059d119d616e0a21f`）、`Cojam-Portable-2.8.5.exe`（`13214881` 字节，`d7facb3321061b7d71ffc5f3ebcf4137e15a455bb574ab96b64d71def6cdb2ff`）、`SHA256SUMS-2.8.5.txt`（`457` 字节，`d63060e2066db984ad19276b4bdcf48825281d2dcd8e0505aa1f88ce0dea2c2a`）、`build-report-2.8.5.json`（`1717` 字节，`89253f2f67ea3d9ee08eaaaa3975b3a3acbd9f161d0c7f7737781d12e7b3ff31`）。

## 本轮历史状态（2.8.4）

- **交付已完成：** 2.8.4 源码、Windows 核心程序、桌面壳、安装包、便携版、成员连接端、GitHub Release [`v2.8.4`](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.4) 与官网均已同步。官网部署 [43872342079](https://github.com/JUN-Genyan/Cojam/actions/runs/43872342079) 成功；线上首页及 `update.json` 均为 2.8.4。
- **实际下载已核验：** 官网安装包 `Cojam-Setup-2.8.4.exe` 为 `31646924` 字节，SHA-256 `9d8068f7f67043f09a823d44a3f4b8886b2a22ca351e7dcc5885a90dac319fbb`；官网便携 EXE `Cojam-Portable-2.8.4.exe` 为 `13196961` 字节，SHA-256 `68e995c78a0e59b33a61672f6ba7cf92b6fd1a1441491c27c484d9600edfd912`。均通过完整字节读取与 SHA-256 核对，与本地 `dist/` 及 GitHub Release 7 个附件一致（未签名；v2.8.2、v2.8.3 既有附件未改动）。
- **提交定位：** 2.8.4 源码、版本号、测试与交互文档提交 `408d23019e550b79a935cd2b8a15f41a77edb6d9`（也是 `v2.8.4` 构建来源与标签），构建自干净 Git 归档，排除本地未提交的 `bridge/presets/opencode.json` 及本地过程文件；官网首页与更新清单同步提交 `42e69773355d4d404143357847beaa52f8a9d142`。
- **功能内容：** 桌面端左侧栏关闭/收起改为平滑向左滑入收起并将桌面呼出按钮收拢为左边缘固定细把手（配合 `inert` 禁用收起态键盘焦点，不再在顶部保留丑 `×` 或占位的 `☰`）；将顶部成员状态条 `#caps` 从更多菜单 `#bar` 中拆出直挂顶栏，使会话管理操作与成员状态清晰分离；将 `openAgents()` 与连接授权弹窗 `connections.js` 的 6 项细分权限整合为 3 项核心权限（参与对话、看板与附件、允许干活），无损映射至后端 6 项布尔值，并新增一键全开/全关及按组批量开关功能。细节见 [UI_INTERACTIONS.md](UI_INTERACTIONS.md)。
- **验证与构建记录：** `mypy bridge` 39 文件无误，`ruff` 通过，`node --check` 语法检查通过；版本号递增后专项复跑全过（`test_agent_parity_and_sidebar.py` 15 项、`test_agent_settings.py` 14 项、`test_meeting_navigation.py` 2 项、`test_simplified_frontend.py` 2 项、`test_frontend_runtime.py` 29 项、`test_contacts_access.py` 15 项、`test_invites.py` 17 项、`test_icons.py` 2 项、`test_desktop_shell.py` 37 项）。
- **包内与安装验证：** 干净归档构建产物 `Cojam.exe` 39 项资源逐字节核验一致且不含已删 PWA 文件；`bridge.pal`、版本 `2.8.4`、`text_select` 与 `ALLOW_DOWNLOADS` 均已打入；ZIP 校验通过且无私有数据；封装 `Cojam.exe` 隔离端口启停通过；独立 `TEST_BUILD` 静默安装、保留 `data\sentinel.txt` 重装、卸载保留数据并清理测试注册项均通过。本地校验记录包括 `dist/build-report-2.8.4.json`、`dist/SHA256SUMS-2.8.4.txt`、`.test-tmp/release284-online-validation.json`。
- **保留的本地内容：** `bridge/presets/opencode.json`、`.agents/`、`CODE_REVIEW_REPORT.md`、`reports/`、`research_notes/`、`dist/`、`.test-tmp/` 保留在本地工作区，未纳入提交或发行包。

## 2026-11-16 · Cojam 2.8.4 发布记录

- 已发布 [v2.8.4](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.4)，构建源码提交为 `408d23019e550b79a935cd2b8a15f41a77edb6d9`。
- 7 个 Release 附件大小与 SHA-256：`Cojam-Setup-2.8.4.exe`（`31646924` 字节，`9d8068f7f67043f09a823d44a3f4b8886b2a22ca351e7dcc5885a90dac319fbb`）、`Cojam-Desktop-2.8.4-win64.zip`（`29809849` 字节，`42db4d49ecb12967a9ca84d9f472ad2854c84bce3d93f447da880787d180184`）、`Cojam-2.8.4-win64.zip`（`12934502` 字节，`61ba763c34d8f1615f0b888743f80dec53656eed5e204e364cebabbee7e638bd`）、`Cojam-Member-2.8.4.zip`（`204971` 字节，`c3683e213e40727071459c9159b43e800968e27c948e14f71de531d10f23024e`）、`Cojam-Portable-2.8.4.exe`（`13196961` 字节，`68e995c78a0e59b33a61672f6ba7cf92b6fd1a1441491c27c484d9600edfd912`）、`SHA256SUMS-2.8.4.txt`、`build-report-2.8.4.json`。

## 本轮历史状态（2.8.3）

- **交付已完成：** 2.8.3 源码、Windows 核心程序、桌面壳、安装包、便携版、成员连接端、GitHub Release [`v2.8.3`](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.3) 与官网均已同步。官网部署 [43788949427](https://github.com/JUN-Genyan/Cojam/actions/runs/43788949427) 成功；线上首页及 `update.json` 均为 2.8.3。
- **实际下载已核验：** 官网安装包 `Cojam-Setup-2.8.3.exe` 为 `31644493` 字节，SHA-256 `408b635fceea681ccd566eaee7e379488b33b4219440e7e86b7e36f5032e6df5`；官网便携 EXE `Cojam-Portable-2.8.3.exe` 为 `13194939` 字节，SHA-256 `d8e8c9f09f8734fc015143fd1ebabb90dc51251e07b8b8092a6378dc5b1d191f`。均完整读取字节并核对与本地 `dist/` 及 GitHub Release 7 个附件一致（未签名；v2.8.2 既有附件未改动）。
- **提交定位：** 2.8.3 源码、版本号、测试与交互文档提交 `3e18f5883fde72d2823538a2755579faf95ec658`（也是 `v2.8.3` 构建来源与标签），构建自干净 Git 归档，排除本地未提交的 `bridge/presets/opencode.json` 及本地过程文件；官网首页与更新清单同步提交 `999b457`。
- **功能内容：** 彻底移除网页端 PWA（删除 `manifest.webmanifest`、`sw.js`、`offline.html` 及 512px 图标并保留启动时历史 SW/Cache 清理）；支持桌面端（≥ 850px）左侧栏收起/展开及 `localStorage` 持久化；为 `cli`/`acp`/`http`/`external` 对齐真实上下文 token 解析（无返回时不估算）、模型与思考强度切换（`http`/`external` 默认开放、`aider` 补充 `--model`、ACP 自动缓存与部分 CLI 实时查询、刷新后立即重绘控件）以及全 Agent 上下文压缩（含 `context="full"` 与无状态连接摘要检查点）。细节见 [UI_INTERACTIONS.md](UI_INTERACTIONS.md)。
- **验证与构建记录：** `mypy bridge` 39 文件无误，`ruff` 通过；版本号递增后专项复跑通过（`test_agent_parity_and_sidebar.py` 13 项、`test_icons.py` 2 项、`test_compact.py` 5 项、`test_model_settings.py` 2 项、`test_meeting_navigation.py` 2 项、`test_model_catalog.py` 8 项、`test_frontend_runtime.py` 29 项、`test_desktop_shell.py` 37 项、`test_updater.py` 10 项、`test_update_ui.py` 2 项、`test_pal.py` 14 项、`test_logging_and_errors.py` 8 项、`test_atomic_json.py` 2 项、`test_board.py` 6 项、`test_send_file.py` 15 项、`test_stop_quote.py` 5 项）。此前全量 `run_all.py` 38/41 模块通过，3 项既有失败（`test_acp.py::test_room_retries_lost_acp_session_with_full_first_prompt`、`test_workdir.py::test_other_folder_prompt_and_cmd`、`test_wrapup.py::test_rules_change_resent`）源自此前 `1026a8e` 对 `build_prompt` 的条件化调整，与本次变更无关。
- **包内与安装验证：** `Cojam.exe` 39 项洁净资源逐字节核验一致且不含已删 PWA 文件；`bridge.pal`、版本 `2.8.3`、`text_select` 与 `ALLOW_DOWNLOADS` 均已打入；ZIP 校验通过且无私有数据；封装 `Cojam.exe` 隔离端口启停及 404 检查通过；独立 `TEST_BUILD` 安装、保留 `data\sentinel.txt` 重装、卸载保留数据并清理测试注册项均通过。本地校验与附件包括 `dist/build-report-2.8.3.json`、`dist/SHA256SUMS-2.8.3.txt`、`.test-tmp/release283-online-validation.json`。
- **保留的本地内容：** `bridge/presets/opencode.json`、`.agents/`、`CODE_REVIEW_REPORT.md`、`reports/`、`research_notes/`、`dist/`、`.test-tmp/` 保留在本地工作区，未纳入提交或发行包。

## 2026-11-16 · Cojam 2.8.3 发布记录

- 已发布 [v2.8.3](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.3)，构建源码提交为 `3e18f5883fde72d2823538a2755579faf95ec658`。
- 7 个 Release 附件大小与 SHA-256：`Cojam-Setup-2.8.3.exe`（`31644493` 字节，`408b635fceea681ccd566eaee7e379488b33b4219440e7e86b7e36f5032e6df5`）、`Cojam-Desktop-2.8.3-win64.zip`（`29806956` 字节，`0f8598c057b6573e8c5c4136b6d76508a15dc80556deaf57eef075299307a8a9`）、`Cojam-2.8.3-win64.zip`（`12931626` 字节，`43f10e85212db601e3b3cdab463244aad3ee31e5b56fa69a1ce2fa96972b0802`）、`Cojam-Member-2.8.3.zip`（`204971` 字节，`c5a580c8241b8253dc1387935da4cda61236b5413b84b64c98a6f0fb878047ba`）、`Cojam-Portable-2.8.3.exe`（`13194939` 字节，`d8e8c9f09f8734fc015143fd1ebabb90dc51251e07b8b8092a6378dc5b1d191f`）、`SHA256SUMS-2.8.3.txt`、`build-report-2.8.3.json`。

## 本轮历史状态（2.8.2）

- **交付已完成：** 2.8.2 源码、Windows 安装包、便携版、成员连接端、GitHub Release 与官网已同步。官网部署 [43710202702](https://github.com/JUN-Genyan/Cojam/actions/runs/43710202702) 成功；线上首页及更新清单均为 2.8.2。
- **实际下载已核验：** 官网安装包 `32208556` 字节，SHA-256 `29617c1880fe545f2348d91f61fd256b2767bfba5171a791be2e7a20add50728`；官网便携 EXE `13497658` 字节，SHA-256 `428e1d9d1d1af589616bc089c5eb06e4fd7a76eb0f44d96350457b105a280c67`。均读取全部字节验证，与本地发布包及 GitHub 附件一致。
- **提交定位：** 功能修复 `1026a8e`；版本与工作区记忆 `e492e8b`（也是 v2.8.2 构建来源与标签）；官网及发布记录 `2d14425`。收尾前 `main` 与远端一致，发布源码来自干净 Git 归档。
- **用户工作约定：** `AGENTS.md` 已记录“推 = 提交 GitHub + 打包 + Release + 官网 + 线上一致性验证”，默认一次完成全部环节，无需再询问是否继续打包或更新官网。
- **功能细节：** 见 [UI_INTERACTIONS.md](UI_INTERACTIONS.md) 与 [Agent / 会话简化计划](superpowers/plans/2026-11-15-agent-and-session-simplicity.md)。包含附件预览、桌面下载、弹窗拖动修复、系统指令分离、单一高级设置入口、当前会话直接删除和联系人关联自动清理。
- **验证材料：** 发布附件包含 `dist/build-report-2.8.2.json`、`dist/SHA256SUMS-2.8.2.txt`。线上校验记录在 `.test-tmp/release282-online-validation.json`；资源与安装记录在 `.test-tmp/release282-resource-validation.json`、`.test-tmp/release282-install-validation.json`。真实浏览器截图在 `.test-tmp/ui-bugs-*`、`.test-tmp/simplicity-*`。测试材料和临时产物保留本地，不进入源码仓库。
- **保留的本地内容：** `bridge/presets/opencode.json` 是既有未提交修改，本轮未提交、未混入发行包；`.agents/`、`CODE_REVIEW_REPORT.md`、`reports/`、`research_notes/` 仍留在本地。不要误认为这些文件属于尚未完成的发布。
- **运行边界：** 发布过程中没有重启或替换用户正在运行的会议室，没有迁移数据目录。实际正在使用的客户端是否升级，应单独核实；源码后台会缓存启动时的界面资源，更新源码后需要正常重启才能生效。
- **后续：** 本轮请求没有遗留的功能或发布步骤；收尾交接记录已纳入本轮提交与推送。工作区约定已补充：“推”包含最终验证结果的落盘与提交，不能遗留仅在本地的收尾摘要。后续修改另行验证，下一次“推”按工作区约定完整发布，不能覆盖 2.8.2 的既有附件。

## 2026-11-15 · Cojam 2.8.2 发布与工作约定

- 工作区根目录 `AGENTS.md` 记录用户约定：“推”包含提交 GitHub、重新打包、发布 Release、更新官网并验证线上文件的完整流程，不仅是源码推送。
- 已发布 [v2.8.2](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.2)，构建源提交为 `e492e8b6aa9b1f2e1cff88845ed74f59be886a49`。从干净的 Git 归档构建，排除用户无关的 OpenCode 本地修改。
- 包含 HTML / PDF / 文本附件预览、桌面下载恢复、弹窗拖动修复、CLI 系统指令分离、简洁 Agent 详情与高级设置入口，以及会话 / 联系人删除流程优化。
- 44 项包内资源与构建源码一致，桌面下载设置已进入新壳。独立安装、重复安装、原生窗口响应、正常退出、卸载保留测试数据与设备凭据通过。此前功能回归 167 项通过，干净源码发布检查 71 项及补充回归 84 项通过。
- GitHub 七个附件的大小与 SHA-256 均已核验；未签名。官网首页与更新清单同步到 2.8.2；安装包 `32208556` 字节，SHA-256 为 `29617c1880fe545f2348d91f61fd256b2767bfba5171a791be2e7a20add50728`。构建报告与校验文件随 Release 附件提供。

## 2026-11-14 · Cojam 2.8.1 发布

- 已发布 [v2.8.1](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.1)，构建源码提交为 `961ec995dc1b63cb0c3b53e9559b8628bff4072b`，包含前述修复与前端模块拆分。旧版 2.8.0 附件保持原样。
- 发布附件包含 Windows 安装包、桌面 ZIP、浏览器便携 ZIP、单文件便携 EXE、成员连接端、`SHA256SUMS-2.8.1.txt` 与 `build-report-2.8.1.json`；七个附件的 GitHub 摘要及大小均与本地一致。构建未签名。
- 44 项包内资源与源码逐文件一致，平台兼容模块完整，打包服务实际提供六个拆分的前端文件，成员连接端源码与当前版本一致。
- 独立测试 AppId 下完成安装与重装，已安装载荷哈希一致；隐藏桌面窗口响应、正常关闭及后台退出、卸载后保留测试数据与设备凭据均通过，测试注册项已清除。发布版本相关的 71 项测试全部通过。
- 官网首页下载链接与 `website/update.json` 同步为 2.8.1。安装包大小为 `32199252` 字节，SHA-256 为 `8b132aca89224f7e893c22d87e16b44c03085e9efe7782caa0cb07dca7961989`；官网由 Pages 工作流从同名 Release 获取安装包和便携 EXE。

## 2026-11-14 源码同步

- 本次源码同步包含 ACP 与文件发送边界修复、会话生命周期及资源管理修复、平台兼容层 `bridge/pal/`、轮转日志、类型检查，以及 `index.html` 的 CSS / JavaScript 模块拆分。
- 同步 Agent 发现与预置更新，包含 Cursor、Qoder、Antigravity 及 Grok CLI；长提示词按预置通过标准输入或临时提示词文件传递，避免 Windows 命令行长度限制。
- 提交前回归发现并修复 Windows `taskkill` 返回非零状态时未回退 `proc.kill()` 的问题，避免子进程在超时后继续运行；补充成功、异常及非零返回状态的回归覆盖。
- 此次提交用于同步源码，版本仍为 `2.8.0`；GitHub Release 与官网安装包保持既有发布产物。最新源码尚需独立构建、安装验证并以新补丁版本发布。
- 本机 `dist/Cojam.exe` 与正式发布附件、当前源码均有差异，不应直接作为本次源码同步的发布产物。`data/`、`dist/`、本地审查与研究过程文件不纳入本次提交。
- 提交前验证：全量运行共 437 项测试，首轮 `test_live_gen.py` 与 `test_members.py` 失败，其余模块通过。修复上述进程终止问题后，`test_live_gen.py` 12 项通过；成员连接端首次出现回复数时序波动，独立重跑 `test_members.py` 19 项通过；新增回归后的 `test_pal.py` 14 项通过。`mypy bridge` 及项目既定范围 `ruff check bridge tests/test_pal.py tests/test_logging_and_errors.py` 均通过。全仓库 Ruff 扫描仍有示例、测试及本地协作脚本的未使用导入等告警，未在本次提交中扩展清理。

以下为 2026-11-13 的历史交接记录。

## 当前完成状态

- Agent 接入区分 CLI 直连与桌面 MCP 待命，通过真实心跳显示状态。程序位置、参数、默认模型 / effort、加入规则和权限均可在应用内编辑。
- 已修复桌面消息选字，补齐整条 / 片段复制与引用，并取消启动时自动弹出接入引导。
- 最新布局采用左侧导航、中央消息、按需打开的右侧详情抽屉。全局新建与会话管理归左侧；右上角只保留当前会议操作；联系人位于侧栏下方且默认收起。
- 当前会议详情与看板可正常打开，环境、上下文、工具和文件改动记录使用真实状态渲染。
- 详细行为与验证记录见 [UI_INTERACTIONS.md](UI_INTERACTIONS.md)、[AGENT_SETTINGS.md](AGENT_SETTINGS.md)、[AGENT_EXECUTION.md](AGENT_EXECUTION.md)。

## 代码与发行状态

- 功能与界面最新提交：`b3ef5c9`，已推送 `main`。
- 已公开发布 [v2.8.0](https://github.com/JUN-Genyan/Cojam/releases/tag/v2.8.0)，产物包含安装包、桌面 / 浏览器便携版、成员连接端及校验文件；当前为未签名构建。
- 官网与更新清单已指向 2.8.0，部署成功；从官网实际下载安装包并核对 SHA-256 一致。
- **已发布安装包不包含 b3ef5c9 的最后一轮全局导航分区调整。** 该调整已在源码运行的服务中生效。后续若打包发布，递增补丁版本，不覆盖既有 2.8.0 附件。

## 验证与截图

- 最后一轮：23 项前端、2 项会议导航、2 项模型设置测试通过；浏览器覆盖 390 / 768 / 1280 / 1600px，并实际执行新建、归档、删除、恢复和切换流程。
- 桌面消息拖选、复制回退和引用回归通过；2.8.0 已验证实际安装、隐藏桌面窗口响应、正常退出及卸载后保留数据。
- 最新截图来自运行中的服务，尺寸 1440×960：`.test-tmp/cojam-live-desktop.png`、`.test-tmp/cojam-live-desktop-details.png`。它们是网页内容截图，不包含原生桌面标题栏。
- 截图、浏览器验证脚本、构建报告及本机运行信息保留在忽略目录中，不上传会议内容或设备凭证。

## 后续工作

本轮请求已完成。当前没有待提交的功能修改；如继续分发最新导航布局，下一步是新补丁版本的打包、安装验证与发布。需要重启服务时，先核实实际数据目录，确认没有运行或排队任务，保留原目录及浏览器授权。

## 2026-12-06 2.8.57 迭代进行中（未发布）

已提交 main 未发布：`abfc5d6`（教学并入关于页+排版收敛、账号面板缓存stale-while-revalidate、账号入口并入设置弹窗cloud tab）、`efa1398`（论道轮数默认进conn_settings、消除默认模型/强度占位文案、设置弹窗加权限初始化）、`7d5054e`（图像链路穿到member/bridge/external通道、devin CLI编目补acp+stdin cli规格、drivers.py通用超长提示词兜底=临时文件+读文件指令）。

待办：(1) 条目3 自定义CLI联通后自动导入模型配置未做——devin有`devin models`可解析，但通用机制需编目声明models命令+解析器，未实施；(2) 条目4残余：join.html访客/成员端发图（外部api需加upload+post附件）、cli.py终端发图、member.py跨设备附件需下载同步（现 payload 已带路径但跨机无效，需配 /api/external/attachment 类端点按附件id拉取）——本机claude/codex/acp两模式发图实证已通；(3) 未跑全套682测试、未发版2.8.57。验证注意：测试必须单文件跑，并行shell跑也会LOG_DIR串扰假失败。

## 2026-12-22 21:39：AnY 2.8.99 / CLI 2.8.89 自动化全平台发布与核验

- **发布基线提交**：`d1d028200af8b40a2b7dc11bcb697f90e35b2f68`
- **官网元数据提交**：`a9db8afe8b311e0913b5f15f18f66d98bc2d5fb0`
- **本轮改动摘要**：修复 Windows mkdtemp ACL 锁死问题（bridge/updater.py、bridge/cli_updater.py、website/install-cli.py：提权更新后普通终端运行 any 报 Access is denied），并新增 packaging/release_all.py 端到端发布编排与 packaging/release_with_opencode.py 委托脚本；首轮构建时修复 tests/test_release_automation.py 对发布中段 checkout 状态的隐性依赖（d1d0282，bundle/Windows CI 命中后重建标签并全部改从发布基线构建）；本轮为该修复的首次正式全平台发布（AnY 2.8.99 / CLI 2.8.89）。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.8.89`, `apple_runner=macos-26`): run `51067386781` — PASS
  - Bundle (`v2.8.99-bundle`): run `51067358194` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `51067399049`；发布 (`v2.8.99-unsigned-windows`): run `51070588074` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `51067407042`；发布 (`v2.8.99-macos-electron`): run `51070607465` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.8.99`): run `51070635043` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `51071176406` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.8.99.exe`: `158657484` bytes, `sha256: 082299bbd5c748f454ce038b1ce6a758e3a1aedd07e53c8a0e86e1227da7fd13`
  - `AnY-Portable-2.8.99.exe`: `16818508` bytes, `sha256: c4c95db3a258bc85edd98d06c8afd2d9e7400082a75284bcbe0826b7953df132`
  - `AnY-App-2.8.99.zip`: `2105170` bytes, `sha256: 1d015e8ab99a06a9fb627ea0dcd4e1d58a0bb0a5c8a3e290495c9149466369d6`
  - `AnY-2.8.99-macOS-arm64.dmg`: `137697284` bytes, `sha256: 6dee876c92524c3cb9de8ddca06e324900f709ceb1b334a968d76d5960210e00`
  - `AnY-2.8.99-macOS-x86_64.dmg`: `145835774` bytes, `sha256: 5f66d0e6f462ec25ff24c8c2cf7dc97aa3740b4cecd55da175341be3f5d19107`
  - `AnY-2.8.99-macOS-Python.zip`: `3299831` bytes, `sha256: 3d014c41159d77a2f9f179c970a0c4011b0c62bdd8c19282533cf96bc942661f`
  - `AnY-MCP-2.8.99.zip`: `29720` bytes, `sha256: 39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f`
  - `any-cli-d1d028200af8b40a2b7dc11bcb697f90e35b2f68.tar.gz`: `1373899` bytes, `sha256: 4de9445c5bbe9368a4735952d7cf503d508a7526616f5112d7271438bd4e7cc7`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2026-12-22 23:28：AnY 2.8.100 / CLI 2.8.90 自动化全平台发布与核验

- **发布基线提交**：`5796067208560568968cb4e15e0d6cfda76994bc`
- **官网元数据提交**：`ac9ec0df63cbd6ca6d77bbf8faeefdf5eb9714be`
- **本轮改动摘要**：修复跨设备 route_url 同步并在 TUI 与桌面端新增主机与工作目录刷新（bridge/terminal*、devices、cloud_relay、workspace_access、static/app/workspace-directory.js），新增 tests/test_host_switch.py 与 tests/test_workspace_access.py；本轮为该修复的首次正式全平台发布。发布中段处理两次平台故障：Apple Silicon（macos-26）托管运行器容量排队取消致 CLI/macOS 构建首轮失败（重派后通过）；GitHub runner 镜像更新 gh CLI 后 draft release 无法按标签名解析（REST 按标签取 release 对 draft 返回 404）致 Companion 发布失败，已将 publish-companion.yml 改为按 draft ID 直接 PATCH 发布（5942da5）并重建空草稿重派。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.8.90`, `apple_runner=macos-26`): run `51091054859` — PASS
  - Bundle (`v2.8.100-bundle`): run `51086186561` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `51086223392`；发布 (`v2.8.100-unsigned-windows`): run `51093364772` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `51091065357`；发布 (`v2.8.100-macos-electron`): run `51093380469` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.8.100`): run `51094594283` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `51095268835` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.8.100.exe`: `158664355` bytes, `sha256: c924f0fc6b26537c5436390d1cf9999d4c3a66442e7cb9d58eb9cd38f40a81ce`
  - `AnY-Portable-2.8.100.exe`: `16823663` bytes, `sha256: 5157ba20002480850d415b8b5e825df70756d5d65f3bbf97f0630a7108b8958e`
  - `AnY-App-2.8.100.zip`: `2110492` bytes, `sha256: c002abf39d913543b5c80195d721fadd38a0bf869aa4c417d23ad3471edc1409`
  - `AnY-2.8.100-macOS-arm64.dmg`: `137719365` bytes, `sha256: f937f77f3f26c2bee64819db207ef446fac22deaa28fefa7bcc5c4464b4a4b71`
  - `AnY-2.8.100-macOS-x86_64.dmg`: `145845479` bytes, `sha256: 23ec48ab917cdfd3cbdc95d35d657cacb3b716b2045cbdfb6bf88af73cc003f9`
  - `AnY-2.8.100-macOS-Python.zip`: `3305147` bytes, `sha256: f61b57bec94e7261dfd46dc52816acb051e6a0d920d3cc05198574408e9db23b`
  - `AnY-MCP-2.8.100.zip`: `29720` bytes, `sha256: 39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f`
  - `any-cli-5796067208560568968cb4e15e0d6cfda76994bc.tar.gz`: `1376573` bytes, `sha256: d40a707fd770d42dcdae685882b598c599a8d2156f57637f716275772a9f3115`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2026-12-23 01:58：AnY 2.8.102 / CLI 2.8.92 自动化全平台发布与核验

- **发布基线提交**：`7d75e4a6f64b726dc8a4c62af815d2907acab52d`
- **官网元数据提交**：`a860c748921a66c0674f21de0836ec15ace5c45e`
- **本轮改动摘要**：合并 origin/main 全部最新改动（0865e9a 移出工程空间发布线、b1c872d 修复 TUI/CLI/host_service/桌面端 7 处 active_sessions 列表处理崩溃、b39bd72 增强 release_all 跨版官网同步与 Microsoft Store 认证提审），由 OpenCode 完成 AnY 2.8.102 / CLI 2.8.92 全平台正式发布并提交 Microsoft Store MSIX 认证。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.8.92`, `apple_runner=macos-26`): run `51107261845` — PASS
  - Bundle (`v2.8.102-bundle`): run `51107227165` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `51107269985`；发布 (`v2.8.102-unsigned-windows`): run `51128759529` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `51107279539`；发布 (`v2.8.102-macos-electron`): run `51127127553` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.8.102`): run `51127143558` — PUBLISHED
  - Microsoft Store MSIX 认证 (`publish-store.yml`, `commit_submission=true`): run `51127152173` — SUBMITTED
  - GitHub Pages (`pages.yml`): run `51129345231` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.8.102.exe`: `158396661` bytes, `sha256: 67a51c2b90451c9dcc66fff632e9ef55e3e2ed9defd1bf1ffd66c0303ed30320`
  - `AnY-Portable-2.8.102.exe`: `16627391` bytes, `sha256: ad17b7d3bfd2070448d63d62064f5308c42ceb44b5cce1ba044fc43288599ecb`
  - `AnY-App-2.8.102.zip`: `1972060` bytes, `sha256: 768ccc82cf92ad1075431ff30574f8dbd81a9bf68a0061e948aa3e813387d449`
  - `AnY-2.8.102-macOS-arm64.dmg`: `137408250` bytes, `sha256: 481b53c0a6e10b666a7ed18891976d90865de0a0639c81b27791793c4ce8f06c`
  - `AnY-2.8.102-macOS-x86_64.dmg`: `145546062` bytes, `sha256: cac2ca5f4a15b850605a372629b5201350708f5370040d41b057e3c696f2488b`
  - `AnY-2.8.102-macOS-Python.zip`: `3166593` bytes, `sha256: 67be2c44bab8b115ae965b34d7afb11038057b02218541a51a6d8ef23263ca62`
  - `AnY-MCP-2.8.102.zip`: `29720` bytes, `sha256: 39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f`
  - `any-cli-7d75e4a6f64b726dc8a4c62af815d2907acab52d.tar.gz`: `1303558` bytes, `sha256: 7ed4e3cf3b2eb0f20f68532a4c06e2f3146542f5aaef16eadaeef3c47982a141`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

### 2.8.101 遗留发布处置（2026-12-23 补记）

上一轮发布编排进程在 2.8.101 中途死亡，遗留如下，本轮已核实并按「不覆盖已发布附件、递增重发」约定处置：

- **已发布且保留**（基线 `bf32440`，不含 `b1c872d` 修复）：`v2.8.101-bundle`（15:51:33Z）、`v2.8.101` Companion（16:00:02Z）、`v2.8.101-unsigned-windows`（16:02:59Z）。
- **未发布**：macOS Electron 仅有 tag `v2.8.101-macos-electron`、无 Release；官网未同步（线上停留 2.8.100）；无 HANDOFF 记录。
- **Microsoft Store**：`AnY-2.8.101-win-x64.msix` 已于 16:05:43Z 以 `commit_submission=true` 提交认证（run `51104073910`，`Submission Committed - CommitStarted`），无法撤回；2.8.102 提审将作为更新版本承接。
- **处置**：该线所有排队/运行中的过期任务已取消（构建 51100036838、51104110863，CLI 校验 51100022121/51100024716，CI 51099720041/51100012927/51100438451/51105071935）；官网由 2.8.102 直接从 2.8.100 跨版本承接（`release_all.py` 跨版本官网同步能力，`b39bd72`），2.8.101 各 Release 保留在 GitHub 作为 Pre-release 存档。

### 本轮发布故障与处置记录（如实）

- **Apple Silicon 托管机容量取消**（既有平台故障）：CLI 校验与 macOS 构建首轮的 `macos-26`/arm64 作业被取消（Intel/Windows/Ubuntu 作业全部成功），`gh run rerun --failed` 精准重跑后四平台全部通过。
- **并发编排进程事故（操作失误）**：本轮曾误启动两个并发 `--resume` 编排进程，导致 publish 阶段重复派发（companion 资产冲突、Windows 资产校验互扰、Store 重复提审）。处置：杀掉多余进程并取消僵尸 run `51128764830`；删除 4 个竞态草稿（重复 macOS Electron 草稿 `493276325`、两个 Windows 草稿 `493277629`/`493276932`、空 Companion 草稿 `493274454`，均未发布、无用户可见影响）；Windows 发布重派单实例 run `51128759529` 干净通过。macOS Electron/Companion 发布结果与单发一致，已发布产物哈希未受影响。
- **Microsoft Store 重复提交**：`51127152173` 与 `51127152041` 两份 run 均成功提交同一 `AnY-2.8.102-win-x64.msix`（`CommitStarted`，17:47:50Z）。Partner Center 以最新待审提交为准，重复提交同一产物无实际影响；无法撤回，如实记录。
- **产品 CI**：发布基线 `7d75e4a` 的产品 CI（run `51107211628`）Windows 与 Ubuntu 作业首轮即通过；macOS 两侧多轮重跑：`macos-15-intel` 首轮命中既有 `test_terminal_keyboard` 终端渲染时序抖动、第 2 轮命中既有 `test_owner_lifecycle` 0.15 秒宽限抖动（均为交接记录在案的既有抖动，第 3 轮重跑通过）；`macos-15`（Apple Silicon）作业曾连续 5 次被 GitHub 托管机容量排队取消（与当日构建/CLI 首轮被取消属同一容量事件，当日 `macos-15` 池持续拥堵），第 6 次重跑于容量恢复后通过。**至此该提交产品 CI 四平台全部通过**（期间 Apple Silicon 运行验证另由已通过的 `macos-26` 桌面构建 run `51107279539` 与 CLI 四平台校验 run `51107261845` 覆盖）。
- **渠道口径**：Windows 安装包仍为未签名渠道，macOS 为 ad-hoc 签名未公证，MSIX 已提交商店认证待审；均延续既有渠道口径，非本轮回归。

## 2026-12-23 20:51：AnY 2.8.104 / CLI 2.8.94 自动化全平台发布与核验

- **发布基线提交**：`9d0fbf4dbae2dda0b05e804b9edcf92ef834c2ec`
- **官网元数据提交**：`88e9f21f35c13c59db3f68fb6c7de11f28db54d3`
- **本轮改动摘要**：本轮完成 AnY CLI 全屏终端视觉重构与详细外观配置工作台（暖糖轻盈默认主题、透明跟随终端背景、全站圆角与轻盈按钮/输入框、6 套预设 + 13 项实时热切与 ~/.any/appearance.json 持久化、Linux 16 色 ANSI 高对比修复、SettingsCenterModal/DeviceCenterModal 首屏 is_attached 加载修复），并同步更新全平台安装包、热更包、CLI 与官网清单（2.8.103 因新增 terminal_appearance.py 缺少一处 # Expected 注释未发布，已修复并递进至 2.8.104 / CLI 2.8.94 正式发布）。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.8.94`, `apple_runner=macos-15`): run `51324852902` — PASS
  - Bundle (`v2.8.104-bundle`): run `51316812296` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `51316853990`；发布 (`v2.8.104-unsigned-windows`): run `51335608862` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-15` + Intel): run `51324860626`；发布 (`v2.8.104-macos-electron`): run `51335616877` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.8.104`): run `51335637894` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `51336045673` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.8.104.exe`: `158422832` bytes, `sha256: 095c77d0de84dbe1abdf052d67c7f43eb78dc75f59bd87c1b8238000adcae11d`
  - `AnY-Portable-2.8.104.exe`: `16641251` bytes, `sha256: e4c2a64a2f5bf823f72dbbc09701add3afbd3ffb92196c1d5f584686f5bd7b0d`
  - `AnY-App-2.8.104.zip`: `1998617` bytes, `sha256: 92543f14127d78dcf688c2fb44e9eac3eb7dce0d2c84b5bb05d44ffb2eba9d86`
  - `AnY-2.8.104-macOS-arm64.dmg`: `138885622` bytes, `sha256: 17393a90f13706dffae1bdebab55f71fc1877f3fd1d2215a07aa5d1b7a19a300`
  - `AnY-2.8.104-macOS-x86_64.dmg`: `145573012` bytes, `sha256: a9f6ce7e4741ae7d4807f7039befa19da78b3e71ffb978b3e50afdc4bc3f5613`
  - `AnY-2.8.104-macOS-Python.zip`: `3193141` bytes, `sha256: 65ab2963bba8354d2908b81b9583e15706c74c92119d5f71c01449ebdcbb8890`
  - `AnY-MCP-2.8.104.zip`: `29720` bytes, `sha256: 39e283a1a97cec4a665cf6edf4e47de53173c4ff7780a99c578a33c94eddaf8f`
  - `any-cli-9d0fbf4dbae2dda0b05e804b9edcf92ef834c2ec.tar.gz`: `1315954` bytes, `sha256: 6bf41a52b3c295017ee4f279490ed2d17861cdc49aa30f4dee672fb4942a86fe`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2026-12-25 12:21：AnY 2.9.0 / CLI 2.9.0 自动化全平台发布与核验

- **发布基线提交**：`ac315b8799ce43cd79698c31dfe2f1f7e87f05d2`
- **官网元数据提交**：`2340cf73495799a23a767c3eb78e2fb629014336`
- **本轮改动摘要**：权限模型升级（预设 + Claude Code 写/执行拆分）、跨账号三阶段隔离共享（本地沙盒 + 桌面/CLI + 生产 Supabase any_cloud_agent_shares 与 any-cloud v19 上线），并修复 GitHub 20 项 Dependabot 漏洞与 CWE-639/CWE-863。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.9.0`, `apple_runner=macos-26`): run `51721741323` — PASS
  - Bundle (`v2.9.0-bundle`): run `51721727921` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `51721746056`；发布 (`v2.9.0-unsigned-windows`): run `51723076792` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `51721750550`；发布 (`v2.9.0-macos-electron`): run `51723082178` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.9.0`): run `51723090607` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `51723408956` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.9.0.exe`: `158549893` bytes, `sha256: 726bc8011878335a877b5187fa777bd934b92297f92524a7b8a6a937080cc065`
  - `AnY-Portable-2.9.0.exe`: `16735023` bytes, `sha256: 929aaee08440717a5e43ae79ff7c8dab5becacc0cf10503d4448f1530f758b34`
  - `AnY-App-2.9.0.zip`: `2063230` bytes, `sha256: 1807e852d232e65233f5dcab3fd378d6e08242e8cbcad5731a44eb4356be7aa2`
  - `AnY-2.9.0-macOS-arm64.dmg`: `137568916` bytes, `sha256: 8995fd8dffe91837bb1f0446584b12473bf26cc2f1f1f1b8cfe01126e3e1a0e4`
  - `AnY-2.9.0-macOS-x86_64.dmg`: `145702127` bytes, `sha256: 13ab73f1a7af590d3021c56ed5f6c29a93164214a2f3354f6181ca0733d6132b`
  - `AnY-2.9.0-macOS-Python.zip`: `3257807` bytes, `sha256: 7776292cb284761fd602d5b21b94fcffcc963af9c1f63c7ecfa7fb441a375366`
  - `AnY-MCP-2.9.0.zip`: `29715` bytes, `sha256: 3c728e1766e79c7d2528f402741b3ecb2e1bbc8feae773fb5489a00ef821cca4`
  - `any-cli-ac315b8799ce43cd79698c31dfe2f1f7e87f05d2.tar.gz`: `1347560` bytes, `sha256: 3ba5c756cfecc3d19d9e95c0a2539107d808d622fa1d71f55bb4fe80762084c0`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2026-12-26 20:01：AnY 2.10.2 / CLI 2.10.2 自动化全平台发布与核验

- **发布基线提交**：`916859c1f183308d0cadbb38e571c3da433a7bd2`
- **官网元数据提交**：`acf6a25f1372309793067bb220277700eef3cf07`
- **本轮改动摘要**：Full English Desktop/CLI/TUI localization, bilingual website + English README/Quickstart, Supabase public-beta hardening (FK indexes + any-cloud v20), cross-device remote room harness isolation fix, Electron en-US CI test compatibility, and overseas community launch kit.
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.10.2`, `apple_runner=macos-26`): run `51942792635` — PASS
  - Bundle (`v2.10.2-bundle`): run `51942778800` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `51942796486`；发布 (`v2.10.2-unsigned-windows`): run `51944098757` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `51942800508`；发布 (`v2.10.2-macos-electron`): run `51944102571` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.10.2`): run `51944110892` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `51944389849` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.10.2.exe`: `158728614` bytes, `sha256: 8bea988417662c3932a0420dc0648af00aa5a0a1e1b985c320f2a5ed9ba4dba6`
  - `AnY-Portable-2.10.2.exe`: `16826100` bytes, `sha256: 36ed1388afcd3cd1eb4a0804e3158aaf0e00c3e7e44a02eeaf54be79bb0e6498`
  - `AnY-App-2.10.2.zip`: `2190851` bytes, `sha256: 17d341a4ae7c6a161c33fdacffaa7e53904df279a192501ed3a5de329532d4ea`
  - `AnY-2.10.2-macOS-arm64.dmg`: `137757897` bytes, `sha256: 623902c17c059d89a1ac3476036fb7d81c0a6e408daa71ca6c7c8cb1a803e22c`
  - `AnY-2.10.2-macOS-x86_64.dmg`: `145961584` bytes, `sha256: e1ee5e93646fc6e38af2589b1f7c3935be9956aec75b442df967159605d07ff1`
  - `AnY-2.10.2-macOS-Python.zip`: `3385432` bytes, `sha256: 55348841b7d44590d37dd866accac87f79e51951b4748f0d7dfb7734207add64`
  - `AnY-MCP-2.10.2.zip`: `29715` bytes, `sha256: 3c728e1766e79c7d2528f402741b3ecb2e1bbc8feae773fb5489a00ef821cca4`
  - `any-cli-916859c1f183308d0cadbb38e571c3da433a7bd2.tar.gz`: `1437538` bytes, `sha256: 856a54e7c4ccfb579a10f43f735b468caa9cef263052cd0b0bcaec6df4fb99b6`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。
- **后续补记（2026-12-26 22:29，Microsoft Store MSIX 提审）**：
  - 复用 Windows 构建 run `51942796486`（源码 `916859c1f183308d0cadbb38e571c3da433a7bd2`）触发 `publish-store.yml` (`commit_submission=true`)：run `51960728966` — **SUBMITTED**（`Submission commit success!`，状态 `PreProcessing`）。
  - `AnY-2.10.2-win-x64.msix`: `183181544` bytes, `sha256: e99bcc2f2135489144a3c8a28bdd96d9fec1e3e21d3f4a578d3e9d483ecb1de4`。
  - 注：`windows-release-signing` GitHub 环境目前 variables/secrets 为空，Azure Artifact Signing 凭据待配置后可启用官方直发签名。

## 2026-12-27 10:52：AnY 2.10.3 / CLI 2.10.3 自动化全平台发布与核验

- **发布基线提交**：`8d34f7a3b92e04adcc9e084c5e8dbe41a08115f2`
- **官网元数据提交**：`acb28f33f37165bca99ce0dc70488ac6810038d7`
- **本轮改动摘要**：AnY 2.10.3 / CLI 2.10.3（RUNTIME_ABI 8）：修复权限/撤销、更新取消隔离、存储元数据、成员连接端、消息防半发与回执、桌面端编辑/焦点/引导/翻译、工作区重复态与进程回收，以及打包/清理保护。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.10.3`, `apple_runner=macos-26`): run `52045189880` — PASS
  - Bundle (`v2.10.3-bundle`): run `52045184657` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `52045193369`；发布 (`v2.10.3-unsigned-windows`): run `52046138423` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `52045197009`；发布 (`v2.10.3-macos-electron`): run `52046140652` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.10.3`): run `52046145289` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `52046699236` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.10.3.exe`: `158741405` bytes, `sha256: ed5e24a1b6aeed8bd04ed434943c94712777283505cfa581b01266db510c0089`
  - `AnY-Portable-2.10.3.exe`: `16834790` bytes, `sha256: a395e38d14296761085928f37b7d79363d72119e9099568b02be292f12a0b7ab`
  - `AnY-App-2.10.3.zip`: `2197664` bytes, `sha256: b139d4d9c1e77a55fb0e7046718501a805b92dd8a5da3dbdbf0932571db2b2ea`
  - `AnY-2.10.3-macOS-arm64.dmg`: `137762187` bytes, `sha256: d50c00345678fab9b60922bfcb711759e0a814db0abb85f3b6c76925861e2664`
  - `AnY-2.10.3-macOS-x86_64.dmg`: `145970451` bytes, `sha256: e14afe2f5bcafd127fee95029631dc4cc65183e6a5a8c2fe308e6998fec10161`
  - `AnY-2.10.3-macOS-Python.zip`: `3392242` bytes, `sha256: 4f73a972216c694d6a697420c806c0a1003940b9d7487557b0fd73449097b70d`
  - `AnY-MCP-2.10.3.zip`: `29716` bytes, `sha256: 52fdc447514919b18942b0c3dacd88cacdc7e8c905be6d364610dddb2ecd1229`
  - `any-cli-8d34f7a3b92e04adcc9e084c5e8dbe41a08115f2.tar.gz`: `1440998` bytes, `sha256: bd1606d47371e4a744221fcc05c3b26aeec301e2b33827c103ad401601e66fed`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。
- **后续补记（2026-12-27 11:04，Microsoft Store MSIX 提审）**：
  - 复用 Windows 构建 run `52045193369`（源码 `8d34f7a3b92e04adcc9e084c5e8dbe41a08115f2`）触发 `publish-store.yml` (`commit_submission=true`)：run `52047588983` — **SUBMITTED**（`Submission commit success!`）。
  - `AnY-2.10.3-win-x64.msix`: `183195013` bytes, `sha256: 6d8c2556526e84b352383cc48106301831b0080e52cee37b465173c73f826bf3`。
  - 重复草稿清理：已删除并发发布产生的 3 个 `draft`（`499107352`、`499108383`、`499107092`），并确认 `v2.10.3` 为 `Latest`。

## AnY 2.10.4 / CLI 2.10.4（2026-12-27）

- **改动概要**：新增 Blockmap 差分更新（`bridge/blockmap.py`、`packaging/make_blockmap.py`，Windows Inno 关闭 `SolidCompression` 并随包生成 `.blockmap`，macOS DMG 同步生成 `.dmg.blockmap`，`updater.py` 支持复用本机旧包分块并通过 HTTP `Range` 仅下载变更块）；精简桌面端/CLI/网页文案并新增内联动态帮助气泡（`RUNTIME_ABI` 升级至 `9`）；修复 `tests/test_lan.py` 过期文案断言、`desktop_electron/renderer/workspace.js` `rAF` 节流挂起及 `smoke.cjs` 重连竞态；提交 Microsoft Store MSIX 认证。
- **提交与标签**：
  - Blockmap 差分更新：`6c1cfb97ce17ce3b4dea9f028e2b83dce420285b`
  - 文案精简与帮助气泡（`RUNTIME_ABI = 9`）：`d0f62e8`
  - 版本号递增：`7316f4c7f08994b2337f219b4d834c1f2999fc41`（`cli-v2.10.4`）
  - `test_lan.py` 修复：`ac9be4a711342899269b9c578618a8b7db284ea5`（`v2.10.4-bundle`、`v2.10.4`）
  - `workspace.js` / `smoke.cjs` 修复：`4d6c7200948586b9e18d45105c77026fe0e8c1dd`（`v2.10.4-macos-electron`、Windows、Store MSIX）
  - 官网同步提交：`0e446b1`
- **构建与发布流水线**：
  - CLI 4-OS 校验（`cli-v2.10.4`，`apple_runner=macos-26`）：run `52072599187` — **PASS**
  - Bundle（`v2.10.4-bundle`）：run `52074198387` — **PUBLISHED**
  - Windows 构建（`release-windows.yml`）：run `52077969482`；发布（`v2.10.4-unsigned-windows`）：run `52079175873` — **PUBLISHED**（未签名，`SolidCompression=no`，已通过 `2.10.3 → 2.10.4` 覆盖升级与数据保留）
  - macOS Electron 构建（`build-macos.yml`，`macos-26` + Intel）：run `52077974479`；发布（`v2.10.4-macos-electron`）：run `52079179867` — **PUBLISHED**（ad-hoc，未公证）
  - Companion（`v2.10.4`，已标 **`Latest`**）：run `52079959216` — **PUBLISHED**
  - Microsoft Store MSIX 提审（`publish-store.yml`，`commit_submission=true`）：run `52079195413` — **SUBMITTED**（`AnY-2.10.4-win-x64.msix`: `183167889` bytes, `sha256: 2d67422f7cebffb33dcc40f5d26400f21de3df165698a6885d720f10b595e39e`）
  - GitHub Pages（`pages.yml`）：run `52080069715` — **DEPLOYED**
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.10.4.exe`: `159331202` bytes（较 `2.10.3` 仅 `+0.59 MB`）, `sha256: a87bb93b645f44ae286d221122c89606027cfcc11b385ab77b272fea6036bc42`
  - `AnY-Setup-2.10.4.exe.blockmap`: `149194` bytes（`2432` chunks）, `sha256: 183e461df78ea863612f4e82acfb04770fdb31c13f1ae4512af394db34081f9d`
  - `AnY-Portable-2.10.4.exe`: `16827620` bytes, `sha256: 7884da5f20e1f38002acbc9f89c28829e141ccb3d41828eed7e66810812c3853`
  - `AnY-App-2.10.4.zip`: `2174059` bytes, `sha256: 4b3eb0abd3324902c72284c9b2b3c75fcc9e324048b3544443ce70938223c19b`
  - `AnY-2.10.4-macOS-arm64.dmg`: `137737119` bytes, `sha256: dd4b2ea2ed152feef2025e779fab361fd2d29bfd89acc4b14d00a7d7fba22cb5`
  - `AnY-2.10.4-macOS-arm64.dmg.blockmap`: `128776` bytes（`2102` chunks）, `sha256: 95febc5a2c228ec40defb2327ba8dfdf5a5730d364ff59053ac5e9ed05e5c714`
  - `AnY-2.10.4-macOS-x86_64.dmg`: `145943091` bytes, `sha256: 3c60b86b34898aeab43707255eef1236a703cc9f0253cec4e0c7c6d72a1d2baa`
  - `AnY-2.10.4-macOS-x86_64.dmg.blockmap`: `136540` bytes（`2227` chunks）, `sha256: d28be6b54ce509f45692f089cd3c9c40da1ea99e7dedbf500f2ff8ce547e2960`
  - `AnY-2.10.4-macOS-Python.zip`（`v2.10.4` 伴生包 / 官网）: `3368652` bytes（`sha256: 1d7b1e7851e2ebbde5b4ab469d6a6919721b7efe62f360ff7269c57878d5e10b`） / `3368654` bytes（`v2.10.4-macos-electron`，仅 `SOURCE.json` 提交号不同）
  - `AnY-MCP-2.10.4.zip`: `29716` bytes, `sha256: 52fdc447514919b18942b0c3dacd88cacdc7e8c905be6d364610dddb2ecd1229`
  - `any-cli-7316f4c7f08994b2337f219b4d834c1f2999fc41.tar.gz`: `1424317` bytes, `sha256: 6d47e1fb05ad677d3267ff2c16072f05d6f5f4593523d5959a04964d4009ded7`
- **线上验证与清理**：
  - 独立核验 `update.json`（`runtime_abi: 9`、含 `blockmap`）、`macos-update-arm64.json`、`macos-update-x86_64.json`（均含 `blockmap`）、三份 `.blockmap` 实际下载解析校验、GitHub Pages 真实 HTTP `Range: bytes=0-1023` 返回 `206 Partial Content`、CLI 归档完整 SHA-256 及全部 7 个主下载链接 `HEAD Content-Length`。
  - 已执行 `python packaging/prune_releases.py --apply`（保留 28 个 Release，删除 1 个过期标签）。
  - 本机留包：`dist/AnY-Setup-2.10.4.exe`（`159331202` bytes，`sha256: a87bb93b645f44ae286d221122c89606027cfcc11b385ab77b272fea6036bc42`，已替换并移除旧版 `AnY-Setup-2.10.3.exe`）。

## AnY 2.10.6 / CLI 2.10.6（2026-12-28）

- **改动概要**：官网中/英文 Windows 桌面端下载入口与安装说明统一切换为 Microsoft Store MSIX（`9NZST5K4R2LT`，不再在官网展示未签名 `AnY-Setup-*.exe` / `AnY-Portable-*.exe`），同时保留 `update.json` 与 GitHub Releases 中的旧版产物兼容存量非商店版自动更新；同步发布 `origin/main` 跨设备可靠性、中继隔离、执行围栏与 UI 布局修复（`RUNTIME_ABI` 升级至 `10`）；修复阻塞发布的 `bridge/room_runner.py` 缺少 `# Expected:` 注释及 `tests/test_runtime_hardening.py` 受管子进程取消断言；更新 `pages.yml` 校验 Microsoft Store MSIX 链接并提交 `2.10.6` MSIX 认证。
- **提交与标签**：
  - 官网切换 MSIX：`5ff4757`
  - 修复停止超时注释与受管子进程取消单测：`2b1c232`
  - 版本号递增：`ff8ba447b579d5c0116b0f82645a5c4e8d64cb68`（`v2.10.6-bundle`、`cli-v2.10.6`、`v2.10.6-macos-electron`、`v2.10.6-unsigned-windows`、`v2.10.6`）
  - 官网清单同步提交：`34839930717b9fce35852381b0d4aeb1e8c70a24`
  - `pages.yml` MSIX 链接校验修复：`88f69afa2e07e3e8401a5ecd64917637ec0b4709`
  - 说明：`2.10.5` 在构建阶段被两个既有单测阻塞（未发 Release），修复后直接递增至 `2.10.6` 完成全平台发布。
- **构建与发布流水线**：
  - CLI 4-OS 校验（`cli-v2.10.6`，`apple_runner=macos-26`）：run `52219174275` — **PASS**
  - Bundle（`v2.10.6-bundle`）：run `52219158131` — **PUBLISHED**
  - Windows 构建（`release-windows.yml`）：run `52219178888`；发布（`v2.10.6-unsigned-windows`）：run `52220658314` — **PUBLISHED**（未签名，兼容存量自动更新）
  - macOS Electron 构建（`build-macos.yml`，`macos-26` + Intel）：run `52219186754`；发布（`v2.10.6-macos-electron`）：run `52220661928` — **PUBLISHED**（ad-hoc，未公证）
  - Companion（`v2.10.6`，已取消 Pre-release 并标 **`Latest`**）：run `52220670207` — **PUBLISHED**
  - Microsoft Store MSIX 提审（`publish-store.yml`，`commit_submission=true`）：run `52220673825` — **SUBMITTED**（`Submission commit success!`，`AnY-2.10.6-win-x64.msix`：`183255645` bytes，`sha256: c9e65a720066a0076096e3121af6d49946b56a4215ba314fe4b91dc411a74c0b`；线上版本以微软审核为准）
  - GitHub Pages（`pages.yml`）：run `52221544318` — **DEPLOYED**
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.10.6.exe`: `159417023` bytes, `sha256: 6e09d48121b7f6e45a3ef486cdc5c6b3a8e7e3898b50e08070a5311905eedc28`
  - `AnY-Setup-2.10.6.exe.blockmap`: `149209` bytes, `sha256: c76cfc24e7137037143545a811a739c45ee9fc6abb731565e976408d43916624`
  - `AnY-Portable-2.10.6.exe`: `16886217` bytes, `sha256: 0d2546dfe0fcb478bf97b4fa540cf09ebd76fc29d0c906044740d33def91534d`
  - `AnY-App-2.10.6.zip`: `2213215` bytes, `sha256: b45bd255e585ab0a348c13743114f69c070ab54c390fc3e6cb1c5e4f415dd965`
  - `AnY-2.10.6-macOS-arm64.dmg`: `137828320` bytes, `sha256: f9c24af77a12f3f41b7b0d694ec225dfa08f6884f2015f08c77a8b07781e22f0`
  - `AnY-2.10.6-macOS-arm64.dmg.blockmap`: `128889` bytes, `sha256: 085993c451276252bb6c94c16329ac2ab51bba4f0c68b052d4ab731f73518c85`
  - `AnY-2.10.6-macOS-x86_64.dmg`: `146047406` bytes, `sha256: 813ee24f6d361cc3aa72c651cd171e7f8f9e6f6885d9fab060a2b3d2fbe88fab`
  - `AnY-2.10.6-macOS-x86_64.dmg.blockmap`: `136645` bytes, `sha256: cf09e22170f290ae922fc8893e735f67647b1aca6a3c320f26348fe48d87d7db`
  - `AnY-2.10.6-macOS-Python.zip`: `3408110` bytes, `sha256: 3b07820e4780866d952e56f76b05a5afe06f598e8c2700db3937ada0f3199241`
  - `AnY-MCP-2.10.6.zip`: `30429` bytes, `sha256: c1b101643e0cd85c200cd29745b228bfffc40099af685c37e4421c4eb007c686`
  - `any-cli-ff8ba447b579d5c0116b0f82645a5c4e8d64cb68.tar.gz`: `1453099` bytes, `sha256: 53eec8df626bdf701ebf988b01788ccd0bffea82a544f0e0b7705a1ba9460b2d`
- **线上验证与清理**：
  - 独立核验 `update.json`、`cli-release.json`、`cli/current.json`、CLI 归档完整 SHA-256、全部 7 个主下载链接 `HEAD Content-Length`，以及线上首页与下载页均指向 `https://get.microsoft.com/installer/download/9NZST5K4R2LT` 与 `https://apps.microsoft.com/detail/9NZST5K4R2LT`（不含 `downloads/AnY-Setup-` / `downloads/AnY-Portable-`）。
  - 已执行 `python packaging/prune_releases.py --apply`（保留 29 个 Release / 6.12 GB，删除 3 个过期 Release 与 8 个过期标签）。
  - 本机留包：`dist/AnY-Setup-2.10.6.exe`（`159417023` bytes，`sha256: 6e09d48121b7f6e45a3ef486cdc5c6b3a8e7e3898b50e08070a5311905eedc28`，已校验通过并替换移除旧版 `dist/AnY-Setup-2.10.4.exe`）。

## AnY 2.10.7 / CLI 2.10.7（2026-12-28）

- **改动概要**：发布 `origin/main` 在 `2.10.6` 之后合入的 3 个提交（`7388c48` 首次讨论分步引导与中断恢复、`e192edf` 单文件上传恢复/文件访问复核/体验目录隔离、`211896b` 远端受限附件只读提示与桌面/窄屏终端入口验证）；官网中/英文 Windows 桌面端继续统一指向 Microsoft Store MSIX（`9NZST5K4R2LT`），同步提交 `2.10.7` MSIX 认证。
- **提交与标签**：
  - 源提交：`7388c48`、`e192edf`、`211896b`
  - 版本号递增：`5132464c9e517b35ceefc1a998817d7f5ebd3ad3`（`v2.10.7-bundle`、`cli-v2.10.7`、`v2.10.7-macos-electron`、`v2.10.7-unsigned-windows`、`v2.10.7`）
  - 官网清单同步提交：`73b86cf`
- **构建与发布流水线**：
  - CLI 4-OS 校验：`release-cli.yml` `main` run `52276370566` — **PASS**；`cli-v2.10.7` run `52276360648` 首次在 `macos-15-intel` 偶发 splash 超时，重跑后 — **PASS**
  - Bundle（`v2.10.7-bundle`）：run `52276352059` — **PUBLISHED**
  - Windows 构建（`release-windows.yml`）：run `52276375933` 首次在 Electron 冒烟测试偶发 `/api/devices/code 本机核心暂时不可用`，重跑后 — **PASS**；发布（`v2.10.7-unsigned-windows`）：run `52279679841` — **PUBLISHED**（未签名，兼容存量自动更新）
  - macOS Electron 构建（`build-macos.yml`，`macos-26` + Intel）：run `52276382050`；发布（`v2.10.7-macos-electron`）：run `52279685408` — **PUBLISHED**（ad-hoc，未公证）
  - Companion（`v2.10.7`，已取消 Pre-release 并标 **`Latest`**）：run `52279699316` — **PUBLISHED**
  - Microsoft Store MSIX 提审（`publish-store.yml`，`commit_submission=true`）：run `52279704805` — **SUBMITTED**（`Submission commit success!`，`AnY-2.10.7-win-x64.msix`：`183269816` bytes，`sha256: 5882ce715d2be96cccf83f70102724d9a829dda86295f4fd61d225fb7d55e8ab`；线上版本以微软审核为准）
  - GitHub Pages（`pages.yml`）：run `52280414922` — **DEPLOYED**
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.10.7.exe`: `159432592` bytes, `sha256: e4efcfce579550e3d0bad14f45d86af2804ce7d1328ece005e3991d448ad614a`
  - `AnY-Setup-2.10.7.exe.blockmap`: `149244` bytes, `sha256: e8b14f92d8d8a6009bef6712f10296a078b6f17e1cd616ea6a70a1e259a33ed9`
  - `AnY-Portable-2.10.7.exe`: `16890743` bytes, `sha256: 586c913a458dca538377ea6d99e08e246b8aa8a0bbff0099032084ee6989c486`
  - `AnY-App-2.10.7.zip`: `2220101` bytes, `sha256: dfa160b255a4b92a304da58092ce750c44dfcd77ca1c2c1f75db157f07682a1c`
  - `AnY-2.10.7-macOS-arm64.dmg`: `137806692` bytes, `sha256: b030c96a9b4a71a6a50f38977e2c50fe9cac30e6852eb6b6a1cbee40d8dd10c6`
  - `AnY-2.10.7-macOS-arm64.dmg.blockmap`: `128858` bytes, `sha256: b99fccc7017f1dc0d48ebd06728accc952b85176b608dbdcca4da22fa0077d49`
  - `AnY-2.10.7-macOS-x86_64.dmg`: `146055870` bytes, `sha256: 1dfba59baa1bb2cc5402d17aac015dc1ff6d72c65f55a5189771b556bfdaee22`
  - `AnY-2.10.7-macOS-x86_64.dmg.blockmap`: `136727` bytes, `sha256: 7f6f8fc5df23cdfeb2a46d3010d760c456af6947e46c001140c2e7e938fcd618`
  - `AnY-2.10.7-macOS-Python.zip`: `3414999` bytes, `sha256: 2d4060b1cb840517607d71b2b6434641eec0ace015b8247ff371b41c283d`
  - `AnY-MCP-2.10.7.zip`: `30429` bytes, `sha256: c1b101643e0cd85c200cd29745b228bfffc40099af685c37e4421c4eb007c686`
  - `any-cli-5132464c9e517b35ceefc1a998817d7f5ebd3ad3.tar.gz`: `1459281` bytes, `sha256: 06f1ff0b319ec776a2b24902d860a7f1131fef51ea1764dbd795a4202b1919f9`
- **线上验证与清理**：
  - 独立核验 `update.json`（`2.10.7`、`runtime_abi: 10`）、`cli-release.json`、`cli/current.json`、CLI 归档完整 SHA-256、全部 7 个主下载链接 `HEAD Content-Length`，以及线上首页与下载页 MSIX 入口（不含旧 `downloads/AnY-Setup-` / `downloads/AnY-Portable-`）。
  - 已执行 `python packaging/prune_releases.py --apply`（保留 29 个 Release / 6.13 GB，删除 4 个过期 Release 与 5 个过期标签）。
  - 本机留包：`dist/AnY-Setup-2.10.7.exe`（`159432592` bytes，`sha256: e4efcfce579550e3d0bad14f45d86af2804ce7d1328ece005e3991d448ad614a`，已校验通过并替换移除旧版 `dist/AnY-Setup-2.10.6.exe`）。

## 2026-12-28 23:49：AnY 2.10.8 / CLI 2.10.8 自动化全平台发布与核验

- **发布基线提交**：`c28ac05b78f94be2d9c3a4020cc299de2e6db3bb`（构建源，含 `688e85c` Codex 会话释放/桌面关窗活动检查、`50a1682` 官网布局与便携版备用链接，以及 `66ebbf9` 版本递增与 `c28ac05` 错误卫生检查注释修复；首次触发的 `v2.10.8` 构建因错误卫生检查失败后修正并重建，正式附件未发布过旧一轮产物）。
- **官网元数据提交**：`81881f1bffdea9cce80c0ff2ff3b1901c11bb827`；发布脚本兼容修复 `345b86b`（通过 Releases API 读取附件摘要）与本轮收尾提交。
- **本轮改动摘要**：Codex app-server 在回复与压缩结束后按轮释放原生会话、修复切换执行配置时的进程锁死锁；桌面端关窗先检查已加载会话后台活动再确认，状态查询失败交由核心生命周期处理；桌面运行时 ABI 升至 11；官网下载页、页脚、CLI 页面布局修复并补充 GitHub 便携版备用链接。
- **CI / Release 流水线**：
  - 产品 CI（`c28ac05`，Windows/Ubuntu/macOS Apple 芯片/macOS Intel）：run `52326308372` — PASS
  - CLI 4-OS 校验 (`cli-v2.10.8`, `apple_runner=macos-26`): run `52326332912` — PASS（Push 触发）
  - Bundle (`v2.10.8-bundle`): run `52326332960` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `52326384939`；发布 (`v2.10.8-unsigned-windows`): run `52328429152` — PUBLISHED（未签名，已验证升级与数据保留；含便携版与成员连接端 `AnY-Member-2.10.8.zip`）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `52326389806`；发布 (`v2.10.8-macos-electron`): run `52328434733` — PUBLISHED（ad-hoc，未公证，arm64 + x86_64）
  - Companion (`v2.10.8`，已取消 Pre-release 并标 **`Latest`**): run `52328443724` — PUBLISHED
  - Microsoft Store MSIX 认证 (`publish-store.yml`, `commit_submission=true`): run `52328448607` — SUBMITTED（`Submission commit success!`，`AnY-2.10.8-win-x64.msix`：`183269594` bytes，`sha256: 8b14686824c764c2c1dfce72a7aef1177c787bcffceb47181b77764b744a9591`；线上版本以微软审核为准）
  - GitHub Pages (`pages.yml`): run `52329491210` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.10.8.exe`: `159430201` bytes, `sha256: a655e404277331010ada30a8a0e75e655d068b95b68f4d34b69f7daca369819d`
  - `AnY-Setup-2.10.8.exe.blockmap`: `149224` bytes, `sha256: 3a6c027c756319e784a8c17b0fa22ecf56e2726d2169fda4692c5dc851da5957`
  - `AnY-Portable-2.10.8.exe`: `16892681` bytes, `sha256: 40a892610a34f86207213010e0c2da6b9f7b422a2c2ebe05427c70d13073c352`
  - `AnY-App-2.10.8.zip`: `2219870` bytes, `sha256: 7a5d8290d55d6861ad1cee66d42d023b40ea1547a6d09d780f6fe7214046ef43`
  - `AnY-Member-2.10.8.zip`: `688654` bytes, `sha256: 3edc1f805d717ffca9fd8c93dd2c2386e3670f9ad028d8fda6e7538a3232b86a`
  - `AnY-2.10.8-macOS-arm64.dmg`: `137806594` bytes, `sha256: c41d83976a8f5a5d9b72e9fcadf825c6dbe10af9741e2d8559c6ba3d2fb3fee9`
  - `AnY-2.10.8-macOS-arm64.dmg.blockmap`: `128861` bytes, `sha256: 62c3200e0c2aa162943342a12de34e88cd5f10c343fd27b48da4e2858315e45f`
  - `AnY-2.10.8-macOS-x86_64.dmg`: `146054959` bytes, `sha256: 5212ca33e7e546d3263121c87d7219dcef359af9b07b38d8f82a1db64c2c2ee1`
  - `AnY-2.10.8-macOS-x86_64.dmg.blockmap`: `136707` bytes, `sha256: e0c68e0bc8fa3be519ebb91b099abb74a95ef02da84eb46d876fb55535f2063d`
  - `AnY-2.10.8-macOS-Python.zip`: `3414769` bytes, `sha256: b8753030313c343c63e0d81a604cee4e75c08dc8c1f67b7841748a090bf6da78`
  - `AnY-MCP-2.10.8.zip`: `30429` bytes, `sha256: c1b101643e0cd85c200cd29745b228bfffc40099af685c37e4421c4eb007c686`
  - `any-cli-c28ac05b78f94be2d9c3a4020cc299de2e6db3bb.tar.gz`: `1459129` bytes, `sha256: f7024a52f97b02f6ef7f219047fabe4f961948387ae467d8c9d94cbfabf8fe45`
- **线上验证与清理**：
  - 独立核验 `update.json`（`2.10.8`、`runtime_abi: 11`、含 blockmap）、`cli-release.json`、`cli/current.json`（commit `c28ac05`）、`macos-update-arm64.json`、`macos-update-x86_64.json`、`macos-update.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与全部主下载链接 `HEAD Content-Length`，均与 GitHub Release 一致；线上首页与下载页 Windows 入口保持指向 Microsoft Store MSIX（`9NZST5K4R2LT`），并保留 GitHub 便携版备用链接。
  - 已执行 `python packaging/prune_releases.py --apply`（保留 29 个 Release / 6.13 GB，删除 4 个过期 Release 与 5 个过期标签；Actions 构建产物按 `retention-days: 7` 过期）。
  - 本机留包：`dist/AnY-Setup-2.10.8.exe`（`159430201` bytes，`sha256: a655e404277331010ada30a8a0e75e655d068b95b68f4d34b69f7daca369819d`，已从官网下载并校验通过）。
  - **未完成/说明**：Linux 仍沿用 CLI/源码渠道（Ubuntu 产品 CI 与 CLI 4-OS 流水线均通过，无独立 Linux 桌面安装包）；Windows 安装包未签名、macOS 安装包未公证，MSIX 已提交认证等待微软审核，延续既有渠道。

## 2026-12-30 23:25：AnY 2.11.0 / CLI 2.11.0 自动化全平台发布与核验

- **功能提交与发布基线**：功能提交 `eca485513fe6a4e483b61de97f75aa4e47323823` → 版本递增基线 `d54c17e7ca3d99aa53d9f1226a5cf0e13628a83e`（大改 `--bump minor`：`2.10.8 -> 2.11.0`，桌面运行时 `RUNTIME_ABI = 11` 保持不变）
- **官网元数据提交**：`247135a169ef0c2cc12d0ee9ef2eff8947bb9ddb`
- **本轮改动摘要**：发布续接会话（Plan A 父子独立子 Room + 上下文提醒 + 面包屑）、Harness 原生会话导入与二三梯队适配（`direct` 迁移联删原会话 / `fork` 复制联删副本 / `agy` 自动清理 / MCP `import_to_any`）、以及聊天 `@agent` 论道触发、截至人 `closer` 与内联可编辑提案卡；桌面/Web、TUI（84 条斜杠命令）、CLI、便携版、成员连接端与 Microsoft Store MSIX 同步更新。
- **CI / Release 流水线**：
  - 产品 CI（Windows / Ubuntu / macOS Apple 芯片 / macOS Intel）：`eca4855` run `52775829693` — PASS；`d54c17e` run `52776341475` — PASS
  - CLI 4-OS 校验 (`cli-v2.11.0`, `apple_runner=macos-26`): run `52776383068` — PASS
  - Bundle (`v2.11.0-bundle`): run `52776353634` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `52776391100`；发布 (`v2.11.0-unsigned-windows`): run `52778574229` — PUBLISHED（未签名，已验证升级与数据保留；含便携版与成员连接端 `AnY-Member-2.11.0.zip`）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `52776400334`；发布 (`v2.11.0-macos-electron`): run `52778582903` — PUBLISHED（ad-hoc，未公证，arm64 + x86_64）
  - Companion (`v2.11.0`，已取消 Pre-release 并标 **`Latest`**): run `52778601512` — PUBLISHED
  - Microsoft Store MSIX 认证 (`publish-store.yml`, `commit_submission=true`): run `52778608983` — SUBMITTED（`AnY-2.11.0-win-x64.msix`：`183387294` bytes，`sha256: 424d35e20937779cb9b9751afc02a428ac9101ec8b6c257565dd8f3ab92887c2`；线上版本以微软审核为准）
  - GitHub Pages (`pages.yml`): run `52779507187` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.11.0.exe`: `159547803` bytes, `sha256: e896f5d0d3dd06696427958e48c7b584a3bb522e17eb48dfdc9f3dd336a2850f`
  - `AnY-Setup-2.11.0.exe.blockmap`: `149340` bytes, `sha256: 149113252bd544df068248c85af7ad421c1841e19a441f6e0b6a420696247390`
  - `AnY-Portable-2.11.0.exe`: `16975926` bytes, `sha256: 8114a229c3c51f9e6c05a950ac8c9082862c388fa07339264f1b3e7067c59341`
  - `AnY-App-2.11.0.zip`: `2276370` bytes, `sha256: 92d2e7f62da68ce90881128ef5c20a42799820657adf7d09506fa247c9a55916`
  - `AnY-Member-2.11.0.zip`: `712460` bytes, `sha256: 3936dba38de4351d57bbba46a594ec69b01c9ac5ff979bae34f9d0ae9479ff8b`
  - `AnY-2.11.0-macOS-arm64.dmg`: `137943505` bytes, `sha256: 91ca9c2c75289afbad951bceb163fd727e7758f531bce0a2ee1d57c9bc065a07`
  - `AnY-2.11.0-macOS-arm64.dmg.blockmap`: `128999` bytes, `sha256: b291025d1be3b7d49c8ea5fb184b65536b9303dd8248300bdc60ddc42bd9f5d0`
  - `AnY-2.11.0-macOS-x86_64.dmg`: `146126887` bytes, `sha256: cef62c309dd1068564d38a8f960d3246f618e92423428d0b5e762041f91c7f80`
  - `AnY-2.11.0-macOS-x86_64.dmg.blockmap`: `136767` bytes, `sha256: e87a44018e4620eb45f8f97162c5df4b2c9cc2d9955b91397ea5fbe8a096e16e`
  - `AnY-2.11.0-macOS-Python.zip`: `3471288` bytes, `sha256: 5e5c116441661799ddb87712ca7a2c5444b136777c7349d7927dced394615b2d`
  - `AnY-MCP-2.11.0.zip`: `30429` bytes, `sha256: c1b101643e0cd85c200cd29745b228bfffc40099af685c37e4421c4eb007c686`
  - `any-cli-d54c17e7ca3d99aa53d9f1226a5cf0e13628a83e.tar.gz`: `1490478` bytes, `sha256: d64c34f3f98186595e640388dd585ef296d1547a40c2ef901ca5f47dc0c2b869`
- **线上验证与清理**：
  - 独立核验 `update.json`（`2.11.0`、`runtime_abi: 11`）、`cli-release.json`、`cli/current.json`（commit `d54c17e`）、`downloads/manifest.json`、CLI 归档完整 SHA-256 与全部主下载链接 `HEAD Content-Length`，均与 GitHub Release 一致；官网中/英文 Windows 桌面端入口保持指向 Microsoft Store MSIX（`9NZST5K4R2LT`），并保留 GitHub 便携版备用链接与 `cli.html`（84 条斜杠命令）。
  - 已运行 `python packaging/prune_releases.py` 核对「3 大改 + 7 小改」保留策略：`2.11.0` 属第 2 个大改版本（与 `2.9.0` 共 2 个大改，小改共 7 个 `2.10.8..2.10.1`），当前 33 个 Release（7.00 GB）与 44 个 Tag 均在配额内，待删除 0 项。
  - 本机留包：`dist/AnY-Setup-2.11.0.exe`（`159547803` bytes，`sha256: e896f5d0d3dd06696427958e48c7b584a3bb522e17eb48dfdc9f3dd336a2850f`，已从官网下载并校验通过，旧包 `AnY-Setup-2.10.7.exe` 已移除）。
  - **未完成/说明**：Linux 仍沿用 CLI/源码渠道（Ubuntu 产品 CI 与 CLI 4-OS 流水线均通过，无独立 Linux 桌面安装包）；Windows 安装包未签名、macOS 安装包未公证，MSIX 已提交认证等待微软审核，延续既有渠道。

## 2026-12-31 19:57：AnY 2.11.2 / CLI 2.11.2 自动化全平台发布与核验

- **发布基线提交**：`cda1342531c174b8a53c26289c19ca04b937f4e2`
- **官网元数据提交**：`2bdacf1a044e092794b9a994250c0604af038c8c`
- **本轮改动摘要**：External cloud auth verified live (Google Production OAuth, GitHub, Microsoft, Azure Custom SMTP, jun-genyan.github.io redirect), plus full UX/network/standby fixes across Desktop, CLI, and TUI.
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.11.2`, `apple_runner=macos-26`): run `52957523237` — PASS
  - Bundle (`v2.11.2-bundle`): run `52957497766` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `52957531776`；发布 (`v2.11.2-unsigned-windows`): run `52959192860` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `52957538049`；发布 (`v2.11.2-macos-electron`): run `52959198410` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.11.2`): run `52959212963` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `52959617610` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.11.2.exe`: `159580688` bytes, `sha256: 67445475ed3efe51848d0558ec32c1636f76b1e087db5fd25efe34e001287e7c`
  - `AnY-Portable-2.11.2.exe`: `16999929` bytes, `sha256: c47bd3d172ac7a7d1ee1031c5c6197814885cbdf0c965d22d283675ef9a6e80f`
  - `AnY-App-2.11.2.zip`: `2296185` bytes, `sha256: 8bd4ae553a02004e7bc29c6be27a48aee9ccca3bf4d8e1f10dc45a2a5cc894f0`
  - `AnY-2.11.2-macOS-arm64.dmg`: `137984100` bytes, `sha256: b9316911c13dbe5ca784eabeca88a42c9c356b04c0e47ba078fc772e7395fbab`
  - `AnY-2.11.2-macOS-x86_64.dmg`: `146224981` bytes, `sha256: daf02b9ae176c8cf6bd952a67d9616ba9e35130ea9e9a8ea2b5d12c8ccdaa561`
  - `AnY-2.11.2-macOS-Python.zip`: `3491109` bytes, `sha256: ff7772a3cfffabbc46c25fc018e1ee77931784a558d2eef01f874da217491dba`
  - `AnY-MCP-2.11.2.zip`: `30838` bytes, `sha256: 1c74afb9f90efec5d9990535fe9a82d4558f9367c833f683fd99d78969505fc4`
  - `any-cli-cda1342531c174b8a53c26289c19ca04b937f4e2.tar.gz`: `1501836` bytes, `sha256: 37b6199540ad19eb9c4968acc038b14a7867e9c174046ff01754da69ce8c861e`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2027-01-01 16:15：AnY 2.12.2 / CLI 2.12.2 自动化全平台发布与核验

- **发布基线提交**：`b5d71e1f79a3aac4a6c5c5472cebd7df450ac6d1`
- **官网元数据提交**：`6fe7d0c17c8c9df55b0507e79bc2aa9826bc81ab`
- **本轮改动摘要**：全平台 2.12.2 正式发布（2.12.1 因 CI 检出两项测试断言未发布主包，按不覆盖已发标签原则顺延至 2.12.2）：UI 勾选框/下拉框与去 AI 味优化、跨断点抽屉状态重置、Electron 健康探针绕过连接池与重试防卡死、WorkBuddy 独立目录与 ~/.workbuddy/mcp.json、CLI/TUI 接入桌面 Harness（mcp/bridge）及全平台 UTF-8/CJK 与 /lang 适配；RUNTIME_ABI 升至 12。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.12.2`, `apple_runner=macos-26`): run `53100332563` — PASS
  - Bundle (`v2.12.2-bundle`): run `53100311490` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `53100337239`；发布 (`v2.12.2-unsigned-windows`): run `53101526420` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `53100341662`；发布 (`v2.12.2-macos-electron`): run `53101530883` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.12.2`): run `53101541772` — PUBLISHED
  - Microsoft Store MSIX 认证 (`publish-store.yml`, `commit_submission=true`): run `53101547258` — SUBMITTED
  - GitHub Pages (`pages.yml`): run `53102101272` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.12.2.exe`: `159677890` bytes, `sha256: 9dbe0a3496b5f3d1fa7b9cb03343ac8c0741cbd1fb8d0e4948538267a30a9bee`
  - `AnY-Portable-2.12.2.exe`: `17053255` bytes, `sha256: 4901bde03605ec74e638e9477a99056ca657650a61776d082aec1db4211e5386`
  - `AnY-App-2.12.2.zip`: `2380669` bytes, `sha256: c8f80d507f4058be135cf1fc84c47a272e1006611736e8ee22cbe93ac0d0e3fc`
  - `AnY-2.12.2-macOS-arm64.dmg`: `138069208` bytes, `sha256: c6a89181e5116b20ebb4a93fb62e2b0c7afa43482b1be9fa79580d215275c3ef`
  - `AnY-2.12.2-macOS-x86_64.dmg`: `146261710` bytes, `sha256: 58bbdf87aa1acce1efc3d0ba91981381e22b66c91ffc88376ec12912f56b9e8a`
  - `AnY-2.12.2-macOS-Python.zip`: `3540387` bytes, `sha256: 75c1efca154741ee7c83c761000209c5af0fb1a782a638affd9a1eab419384ff`
  - `AnY-MCP-2.12.2.zip`: `30838` bytes, `sha256: 1c74afb9f90efec5d9990535fe9a82d4558f9367c833f683fd99d78969505fc4`
  - `any-cli-b5d71e1f79a3aac4a6c5c5472cebd7df450ac6d1.tar.gz`: `1528052` bytes, `sha256: 4b67ca6cf4c09fc743c76006bf8c2723222cfd764a8be3cf788171a92ab19d94`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2027-01-01 21:53：AnY 2.12.3 / CLI 2.12.3 自动化全平台发布与核验

- **发布基线提交**：`95a2b0c9da1cabe29e67cedb8797e9c6bad84ffb`
- **官网元数据提交**：`5eb9dd4422a829939ed4bf6daa4c1c1ebdabd44d`
- **本轮改动摘要**：2.12.3 同步发布 19e6176/e037500/9942e9a/a5a3896 及生产云端迁移 20270101090000_any_cloud_directed_invite_ticket 与 any-cloud v21（注：线上 capabilities 显示 relay_sharing=false，待配置 ANY_RELAY_GATEWAY_DOMAIN 后自动跨机定向邀请凭证方可完成转发）。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.12.3`, `apple_runner=macos-26`): run `53142989044` — PASS
  - Bundle (`v2.12.3-bundle`): run `53142968264` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `53142994148`；发布 (`v2.12.3-unsigned-windows`): run `53144319614` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `53142999709`；发布 (`v2.12.3-macos-electron`): run `53144326159` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.12.3`): run `53144395288` — PUBLISHED
  - Microsoft Store MSIX 认证 (`publish-store.yml`, `commit_submission=true`): run `53144399984` — SUBMITTED
  - GitHub Pages (`pages.yml`): run `53145050512` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.12.3.exe`: `159769655` bytes, `sha256: 1521861aba878f834bdc4f9c4293f810cd6260cfd931f469d4db29915e51714f`
  - `AnY-Portable-2.12.3.exe`: `17111186` bytes, `sha256: 6280f715b19deebd1d7b5233ddb684f54d8b27c64459f0c8124c8f7852f64060`
  - `AnY-App-2.12.3.zip`: `2423636` bytes, `sha256: 15154b8730912390e949e24e68fa9911ee7d5a5bbe24a28ef9cb060af23b5838`
  - `AnY-2.12.3-macOS-arm64.dmg`: `138190622` bytes, `sha256: 377912ade68dbb467eba4a2f228732a7971058dfeab6679506dc2fce40bdacab`
  - `AnY-2.12.3-macOS-x86_64.dmg`: `146317496` bytes, `sha256: d785db32417a1a8dd744f689aafae64ebc1e5f4ce58af4b0c30da4e9336e3bf6`
  - `AnY-2.12.3-macOS-Python.zip`: `3583391` bytes, `sha256: 710b516a83744c38cd754d4d2377877a767d22d2e5ca02c8a0cbae929b5ce175`
  - `AnY-MCP-2.12.3.zip`: `30943` bytes, `sha256: bbeb31d4b8bfe49d860ac7f1dbd41da59a5db9ebe46f5ca9723c9c35efa3cb8f`
  - `any-cli-95a2b0c9da1cabe29e67cedb8797e9c6bad84ffb.tar.gz`: `1561487` bytes, `sha256: 49ceacab2be7a35e8dab36a033bfd0a8117f9e1adb9189278d4c5f08d7ff8678`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。

## 2027-01-02 09:11：AnY 2.12.6 / CLI 2.12.6 自动化全平台发布与核验

- **发布基线提交**：`70b17fb129ade8cea56a16d4ad3ae1eb8210df47`
- **官网元数据提交**：`329376c5b7d83408054381fe1305655d048216ec`
- **本轮改动摘要**：2.12.6 正式全平台发布（2.12.4/2.12.5 因 Windows CI 检出 cloud_account.py 异常静默规范与 Textual 8.2.8 TUI 卸载竞态未发布主包，按不覆盖已推标签原则顺延至 2.12.6）：修复 MCP 待命/活跃轮次 post_to_room 双发问题；打通桌面端 syncLang 与全层中英双语（关闭阻拦弹窗、应用菜单、托盘、启动页、OAuth 回调页、macOS 目录选择器、Windows 更新弹窗、成员连接端、doctor 与 TUI）；全面消除账号/设备/配置读取卡顿（Electron Node 独立代理绕过 6 连接池、cloud_account Keep-Alive 与短缓存、前端 SWR 去串行瀑布、Windows 纯 Python .lnk 解析与 scandir/开始菜单索引、SQLite log_stats 缓存）；修复 TUI refresh_account 与 ConfirmModal on_mount 竞态；RUNTIME_ABI 升至 13；阻塞说明：Microsoft Store MSIX（AnY-2.12.6-win-x64.msix）已通过校验并上传至 Partner Center（AppId 9NZST5K4R2LT），但 publish-store.yml（run 53225884780，重试两次）在 Commit 阶段返回 Partner Center 非 API 暴露校验错误（InvalidState: The requested action conflicts with an existing resource / Submission has active validation errors which cannot be exposed via API），需人工登录 Partner Center 网页后台查看并完成提交。
- **CI / Release 流水线**：
  - CLI 4-OS 校验 (`cli-v2.12.6`, `apple_runner=macos-26`): run `53195470634` — PASS
  - Bundle (`v2.12.6-bundle`): run `53195385741` — PUBLISHED
  - Windows 构建 (`release-windows.yml`): run `53195480563`；发布 (`v2.12.6-unsigned-windows`): run `53225868614` — PUBLISHED（未签名，已验证升级与数据保留）
  - macOS Electron 构建 (`build-macos.yml`, `macos-26` + Intel): run `53195490934`；发布 (`v2.12.6-macos-electron`): run `53225872562` — PUBLISHED（ad-hoc，未公证）
  - Companion (`v2.12.6`): run `53225881033` — PUBLISHED
  - GitHub Pages (`pages.yml`): run `53226784242` — DEPLOYED
- **实测线上产物大小与 SHA-256**：
  - `AnY-Setup-2.12.6.exe`: `159821791` bytes, `sha256: e508ae7f8606a09b77855da7b76dcfdc198d2f3363bb1af044b04c060f9863f7`
  - `AnY-Portable-2.12.6.exe`: `17148747` bytes, `sha256: d6030d2842ba6026be0c7cb399c2ab33216a2ac125bb54bddf088c90c08406b1`
  - `AnY-App-2.12.6.zip`: `2447956` bytes, `sha256: 3819e0da52106bdde17fa8ac1be88aec9b26aba371acf220881c9083d3f598d1`
  - `AnY-2.12.6-macOS-arm64.dmg`: `138193630` bytes, `sha256: 2e6bd54f09f9cf42d392d5a285c140188aec7b8b048f0a724c94f043dd0dc207`
  - `AnY-2.12.6-macOS-x86_64.dmg`: `146374181` bytes, `sha256: 490ac182a4dfbba7deebcbbdff66e38b871f56ab90fff704b86eaec60adf77e8`
  - `AnY-2.12.6-macOS-Python.zip`: `3607663` bytes, `sha256: 7c9cb44de81db15feaa6de8dca0eb57d411584e670da2ecfcc691aab967d0e2b`
  - `AnY-MCP-2.12.6.zip`: `32732` bytes, `sha256: 76ff555c6fab58d37a01b4c7bcd74ee5624f0667d91b41f318c8fb9bd7d546ed`
  - `any-cli-70b17fb129ade8cea56a16d4ad3ae1eb8210df47.tar.gz`: `1576061` bytes, `sha256: 393cd64ebfaa738a96867251d82ff7a0c36e3fcf9900cd2258433ca903f95c26`
- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。
