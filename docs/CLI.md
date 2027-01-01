# AnY 终端客户端（CLI）

> 完整网页版交互式 CLI 文档（含搜索、一键复制、全部 80 条斜杠命令与示例）
> **https://jun-genyan.github.io/AnY_Agents_and_You/cli.html**

## 安装与启动

打开 [官网下载页 · CLI 终端](https://jun-genyan.github.io/AnY_Agents_and_You/download.html#cli) 或 [CLI 使用文档](https://jun-genyan.github.io/AnY_Agents_and_You/cli.html)，复制对应系统的一行命令安装：
- macOS / Linux：`curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash`
- Windows PowerShell：`irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex`
- Windows CMD：`powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex"`

本机缺少 Python 3.11+ 时，安装脚本会自动准备独立运行环境。macOS / Linux 若当前终端找不到 `any`，按提示将 `$HOME/.local/bin` 加入 `PATH`。

从源码目录安装：

```sh
python -m pip install -e ".[cli]"
```

直接运行 `any` 会自动复用本机已运行的桌面端后台（两边实时共享项目、会话与消息）；独立运行时自动启动本地 CLI 后台。也可用 `any serve` 在源码目录前台启动后台。全局参数 `--port` 与 `--host` 写在子命令之前（也可设置 `ROUNDTABLE_PORT`）。

## 环境诊断、Harness 管理与独立更新

| 命令 | 用途 |
| --- | --- |
| `any doctor [--json]` | 一键诊断 Python 环境、后台端口与本机 Harness |
| `any lang [auto\|zh-CN\|en] [--json]` | 查看或永久切换 CLI / TUI 界面语言（`auto` 跟随系统，单次可用 `--lang` 或 `ANY_LANG`） |
| `any agents [--scan] [--verify ID] [--set-window ID TOKENS] [--json]` | 按桌面端/CLI 端查看扫描状态、验证接入或设置上下文窗口 |
| `any update [--check] [--json]` | 独立检查或升级 AnY CLI（与桌面端更新互不干扰） |

## 云账号与同账号设备

无图形界面的服务器可直接输入 `/login` 或运行 `any login`。用方向键选择账号服务，按 Enter 后在手机或另一台电脑打开终端显示的网址，输入设备码并核对终端名称。授权后终端自动登录。设备码 5 分钟有效。也可选「邮箱验证码」直接在终端完成。首次下线其他设备需验证邮箱，同一登录会话验证后 10 分钟内只需逐台确认。

按 F6 可选择已保存主机、查找同账号在线主机，或按 Tab 粘贴主机地址、配对链接、会议邀请。主机审批码由目标电脑核对。受邀会议使用邀请授予的读写权限。输入 `/join` 可直接聚焦链接输入框。`/network cloud_relay` 经确认后开启中继。

全屏终端右下角显示账号状态；按 `F4` 或使用 `/account`、`/login`、`/logout` 操作。平时使用本机项目和会议室免登录。

| 命令 | 用途 |
| --- | --- |
| `any login [--provider google\|microsoft\|github\|email]` | 登录 AnY 云账号 |
| `any logout` | 退出当前后台的云账号 |
| `any account [status]` | 查看当前后台云账号状态 |
| `any account devices [--json]` | 列出当前账号的已登录设备及设备 ID |
| `any account rename "设备名称"` | 修改当前设备名称 |
| `any account revoke "设备ID"` | 下线指定设备 |
| `any account pair [--json]` | 生成一次性同账号添加设备链接 |

## 主机网络、设备配对与远程连接

| 命令 | 用途 |
| --- | --- |
| `any network status` | 查看当前网络模式与首选主入口地址 |
| `any network mode <local_only\|direct\|custom_domain\|cloud_relay>` | 切换仅本机 / 私有网络自动直连 / 自定义域名与反代 / 云中继 |
| `any network set-url https://...` | 保存自定义对外域名并切为 `custom_domain` 模式 |
| `any device list` / `any device pending [--json]` | 列出已配对设备与执行设备 / 查看待审批登录请求 |
| `any status [--json]` | 当前主机、网络、云登录、设备、成员与任务概览 |
| `any account status --json` | 本机云登录摘要，不输出令牌 |
| `any settings list` / `get 字段` / `set 字段 值` | 本机应用设置，均支持 --json。与同后台桌面共用，布尔值用 true 或 false |
| `any device qr [--ttl 30d] [--json]` | 10 分钟内一次有效，签发即作废上一张直连码。默认授权 30 天，可选 5m 到 90d 或 never |
| `any device cancel 接入码ID` | 作废未使用的接入码，保留已连接设备 |
| `any device add [--label 名称] [--base URL] [--ttl 30d]` | 自动选用推荐入口生成配对链接（支持 `7d`/`30d`/`90d`/`never`） |
| `any device pair [BASE] [--ttl ...]` / `pair-status` | 生成一次性个人设备配对链接 / 查询状态 |
| `any device approve [请求ID或配对ID] <6位码> [--replace \| --new] [--ttl ...]` | 配对链接需配对 ID，地址登录可只填验证码。先用 any device pending 核对来源、期限和替换目标 |
| `any device reject <ID>` / `revoke <ID>` / `config <ID>` | 拒绝请求、撤销已配对设备或修改名称/有效期 |
| `any device pause` / `resume` / `workspace` | 暂停/恢复远程派活或按会话开放/收回远程干活目录权限 |
| `any device worker-create` / `worker-revoke` | 创建或撤销外部 Agent 执行设备凭证 |
| `any device agent-transfer` / `agent-accept` | 跨电脑迁移执行实例与 Agent 交接数据 |
| `any hosts discover [--json]` | 查找同账号的其他云中继主机及在线状态 |
| `any rooms --all-hosts [--json]` | 查看本机与同账号所有已授权主机的项目与会话（单机离线不影响其他主机） |
| `any rooms --host <主机别名或ID> [--json]` | 查看指定远程主机或同账号主机的会话，不改动 `any use` 默认目标 |
| `any open --host <主机> --room <会话ID>` | 临时打开指定主机上的会话，保留原默认目标与本地草稿 |
| `any workspace policy [--mode local_only\|view_only\|view_post] [--allow-ai on\|off] [--allow-create on\|off]` | 查看或修改本机同账号跨设备会话共享策略（默认 `local_only`） |
| `any workspace revoke [--device-id ID]` | 立即断开活跃的跨设备访问会话 |
| `any host status\|start\|stop\|enable\|disable [--json]` | 管理无界面常驻主机后台（Linux `systemd --user` / macOS LaunchAgent / 本机常驻） |
| `any connect <主机地址或配对链接>` | 以设备用户身份连接并保存远程 AnY 主机 |
| `any hosts list` / `any hosts use <别名\|local>` / `any hosts remove <别名>` | 查看、切换或移除已保存的远程主机 |
| `any use <别名\|local>` | 快速切换默认目标主机 |

## 联系人、访客参会与跨设备成员端

| 命令 | 用途 |
| --- | --- |
| `any contact list [--json]` / `show ID` | 列出外部联系人（区分「账号联系人」「访客」「外部 Agent」与真实 5 阶段接入状态） |
| `any contact connect <名称或ID> [--room ID]` | 创建或重连外部 Agent 并输出可复制的 `any member` 接入命令 |
| `any contact verify <ID> [--room ID] [--timeout 8]` | 向外部 Agent 发送真实环回探针并等待回复 |
| `any contact remove <ID>` | 立即撤销外部联系人/执行端凭据 |
| `any contact add "名称" [--kind agent\|user]` | 添加其他设备上的 Agent 或外部用户联系人 |
| `any contact key CONTACT_ID` | 生成或轮换联系人接入密钥 |
| `any friend list\|request\|accept\|reject\|remove\|block` | 管理云账号好友、好友申请与屏蔽列表 |
| `any friend invite <会话ID> <用户名或账号ID> [--read-only\|--trigger]` | 创建账号绑定的定向房间邀请（多设备同席位，拒绝匿名或错账号） |
| `any share list\|create\|revoke\|approve\|deliver\|audit` | 跨账号 Agent 共享卡片、三阶段隔离执行审批、差异补丁交付与审计 |
| `any room new "标题" [--project ID \| --workdir 路径] [--agent ID]... [--share]` | 新建会话并可选生成访客邀请链接 |
| `any room share ROOM_ID [--base URL] [--days 1..30] [--read-only \| --trigger]` | 为已有会话生成访客邀请链接 |
| `any join <邀请链接>` / `any leave` | 以游客身份加入远程邀请会话 / 退出并清除本地游客凭证 |
| `any guest rooms` / `messages` / `send` | 以当前游客身份列出受邀会话、读消息或发言 |
| `any member [--mount ...]` | 作为跨设备成员连接端挂载一个或多个本机 Agent 到远程主机 |

外部 Agent 的接入密钥与协议详情见 [联系人接入文档](CONTACTS.md#外部-harness-主动接入http--mcp)。

## 任务协作

| 命令 | 用途 |
| --- | --- |
| `any task ROOM_ID branch list\|create\|switch\|merge` | 脚本化管理串行任务分支；切换影响整个房间，文件和看板共享 |
| `any task ROOM_ID routing lead 成员 [替补]` / `takeover ...` | 设置主答协作并在失败时确认预授权替补接替一次 |
| `any task ROOM_ID check list\|record\|compare` | 登记并比对本机验证基准（只核对申报条件，不执行命令） |
| `any task ROOM_ID semantic off\|shadow\|suggest [分工]` | 管理本地话题选人；默认关闭，shadow 只统计，suggest 在预览中给建议 |

## 全屏终端（TUI）快捷键与斜杠命令

运行 `any` 后默认播放启动动画，按任意键跳过。动画结束后选中上次会话，直接按 Enter 打开。小窗口、禁用动画或无色模式会跳过动画，也可以设置 `ANY_NO_SPLASH=1`。用 `any open "会话ID"` 直接进入指定会话。

| 场景 | 键盘操作 |
| --- | --- |
| 首页 | 按 Ctrl+F 或输入文字展开搜索，按项目名、会话名或 `@成员` 筛选，按 ↑↓ 选择、Enter 打开。输入 `/` 选择命令，Esc 清空搜索。Alt+A 归档，Alt+X 移入回收站。 |
| 会话导航 | Ctrl+N 新建会话，Ctrl+R 切换，F2 返回首页，F6 选择主机。 |
| 输入消息 | `/` 找命令，`@` 点名。出现候选项时 Tab 补全，Esc 收起。Enter 发送，Shift+Enter 或 Alt+Enter 换行。Ctrl+L 回到输入框。 |
| 看板 | Tab、F3 或 `/board` 开关看板。窗口小于 110 列时看板占满一屏。PgUp/PgDn 翻看当前看板或历史消息。 |
| 看板设置 | F5 或 `/board settings` 打开。空格勾选栏目，Enter 将选择保存在本机 CLI 目录的 `board.json`，Esc 取消。审批信息始终显示。 |
| 账号与设备 | F4 打开账号。用左右键区分主机授权和云登录，上下键选择设备，Enter 查看设备详情和操作范围。 |
| 协作 | F7 批准、F8 拒绝待审工具操作。论道时 F9 展开议题。先收起候选项和看板，再双按 Esc 停止生成。 |
| 其他 | Ctrl+F 搜索消息，F1 查看帮助，Ctrl+Q 退出。 |

按 F2 回到首页，用 `/update` 检查更新，`/update install` 安装更新。`/settings`、`/network` 和 `/device pending` 的结果在独立面板显示，Esc 返回。用 `/appearance` 或 `/theme` 打开带实时预览的外观配置工作台（可细调主题预设、透明背景、主强调色、圆角/直线边框、输入框风格、选中条风格、图标集、消息样式、密度、Linux 16 色高对比与代码高亮），配置持久化保存在 `~/.any/appearance.json`；也可用 `/theme cozy|light|sky|clay|midnight|ansi` 快捷切换。会话内的命令菜单只显示协作和导航操作。

在首页输入 `/contact-add`，按 ↑↓ 选择其他设备上的 Agent 或人类协作者，按 Enter 后填显示名称，再按 Enter 保存。进入会话后输入 `/invite` 加空格，从列表中选择联系人。本机 AI 用 `/scan` 查找，再用 `/connect` 接入。

- **常用斜杠命令（输入 `/` 实时筛选，支持中文别名；`//` 发送普通斜杠开头消息）**：
  - 会话与项目：`/new` `/resume` `/project` `/rename` `/archive` `/delete` `/trash` `/status` `/find` `/quit`
  - 成员与权限：`/scan` `/connect` `/agents` `/contact-add` `/invite` `/share` `/share-agent` `/approvals` `/kick` `/perm` `/endpoint` `/skills`
  - 群聊派发：`/preview 消息`、`/to codex,claude 消息`、`/silent 消息`、`/routing free`、`/routing named`、`/routing lead codex`。用 `/status` 查看接力和补交候选，`/relay 消息编号 成员` 仅批准一次接力，`/adopt 消息编号` 采用指定发言并恢复论道。
  - 用 `/routing lead codex claude` 让 codex 主答，讨论时预授权本机 claude 替补。省略替补可取消预授权。输入 `/status` 查看可接替的失败记录，再用 `/takeover 失败消息编号 claude` 确认一次。
  - 本地话题选人默认关闭。用 `/semantic shadow ui=claude backend=codex` 仅对比已发送的讨论消息，或用 `/semantic suggest ui=claude backend=codex` 同时启用预览建议。每次设置完整替换分工。支持界面 `ui`、后端 `backend`、测试 `test`、发布 `release`、文档 `docs` 和视觉设计 `design`。用 `/semantic status` 查看分工和统计，`/semantic off` 关闭并清空分工。
  - 自由群聊的讨论模式下，输入 `/preview 侧栏太挤了` 将本条文字交给房间主机预览，不唤醒成员。确认后用 `/to claude 侧栏太挤了` 定向发送。脚本也可用 `any task 房间编号 semantic suggest ui=claude backend=codex` 和 `any send 房间编号 --preview "侧栏太挤了"`。建议在 `suggestion` 中，直接发送仍按原规则派发。
  - 用 `/branch create Linux便携版` 创建并切入，`/branch list` 查看编号，`/branch switch main` 回到主线，`/branch switch 分支编号` 续接，`/branch merge 公开结论` 合并当前任务。切换影响整个房间，文件和看板共享。
  - 在本机实际验证通过后用 `/check record 启动 | Python3.12 pytest | app.py,shared.py,test_app.py` 登记基准。`/check list` 查看，`/check compare 启动 | Python3.12 pytest` 比对。只核对申报条件，不执行命令。
  - 脚本可用 `any task 房间编号 branch list`、`any task 房间编号 branch create Linux`、`any send 房间编号 --branch 分支编号 "继续"`。从分支切出或合并时指定当前编号，例如 `any task 房间编号 branch merge "已核对" --branch 分支编号`。同样支持 `any task 房间编号 routing lead codex claude`、`takeover` 和 `check`，含竖线的参数请整体加引号。
  - 协作与论道：`/model` `/debate` `/debate-continue` `/debate-finish` `/debate-resume` `/stop` `/retry` `/recall` `/reply` `/copy` `/attach` `/compact` `/session-reset`
  - 安全与交接：`/mode` `/approve` `/reject` `/claim` `/unclaim` `/diff` `/undo` `/wrapup` `/handoff` `/return`
  - 看板与系统：`/board` `/announce` `/note` `/todo` `/done` `/undone` `/board-del` `/account` `/login` `/logout` `/device`（交互式 5 标签设备中心） `/workspace` `/rooms` `/more` `/contacts` `/friends` `/settings` `/lang` `/hosts` `/network` `/theme` `/update` `/help`

## 脚本入口（JSON 输出）

`rooms`、`send`、`messages` 输出 UTF-8 JSON。`send` 支持 `-` 从标准输入读入多行文本，`messages` 返回的 `next` 用作下次 `--since` 游标：

```sh
any rooms --mode work --status running
any open "会话ID"
any send "会话ID" "@codex 请先总结当前目标"
any send "会话ID" "继续" --preview
any send "会话ID" "继续" --to codex
any send "会话ID" "仅记入会议" --silent
any messages "会话ID" --since 0
```

脚本如果需要在网络中断后重试，请在首次发送时就指定编号，例如 `any send "会话ID" "请检查测试覆盖" --request-id task-42`。在同一设备和会话里，原样重试会返回原消息的 `id`，不会重复派活。换一条消息请换编号，沿用旧编号提交不同内容会收到 409。旧服务端可能忽略此参数，请先同步升级服务端。


### 共用设置与设备审批

用 any status 确认当前主机，再运行 any settings get approval_timeout_seconds 或 any settings set approval_timeout_seconds 120。命令输出包含后台端口与数据目录，便于核对是否连到了同一个后台。远程连接时请在目标电脑上使用 --host local 操作设置。

终端会话支持 /settings list、/settings get 字段、/settings set 字段 值 和 /hosts。按 F6 或输入 /hosts 选择主机，/hosts 别名 或 /hosts local 立即切换并设为默认。连接失败保留原会话。切换成功进入目标主机的会话列表，文本草稿按主机分开保留到退出终端。F4 查看主机授权与登录设备，选择设备并确认后可撤销主机访问或下线云登录，/device pending 查看请求，/device approve 请求ID或配对ID 6位码 批准指定请求。使用 --replace 前核对将被替换的设备。

云账号下线、撤销主机授权和移除已保存的连接分别生效。直连码免确认，仅供本人使用。无可用入口时请先运行 any network status。
