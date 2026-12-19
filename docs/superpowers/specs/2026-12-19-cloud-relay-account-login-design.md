# AnY 云中继账号登录与桌面应用重定向设计

日期：2026-12-19  
状态：已确认（实施计划见 `docs/superpowers/plans/2026-12-19-cloud-relay-account-login.md`）  
方案：方案 1（复用现有 Supabase Auth + RFC 8252 本机回环收码 + `any://` 深链自动唤回桌面 + 真实邮箱/昵称展示 + 全渠道协议同步）

## 1. 背景与目标

AnY 面向非极客开发者与普通团队，核心定位是「零配置、开箱即用」的多 AI 协作桌面工作台。云中继（AnY 加密云中继）上线前，需要先打通与主流桌面应用一致的账号登录闭环：在桌面端一键点击登录 → 浏览器完成 Google / Microsoft / GitHub 第三方验证与授权 → 授权落地页自动重定向并把 AnY 桌面窗口唤回前台、即时显示已登录账号的真实邮箱/昵称。

仓库内已有基于 Supabase 项目 `vyqpldzqagrcmcebrlye` 的云账号 PKCE OAuth 底座（`bridge/cloud_account.py`、`supabase/functions/any-cloud/index.ts`、`static/cloud-account.js`、`bridge/cli_account.py`、`website/pair-device.js`），但目前存在四处明显断点：

1. **桌面主界面缺少直接可见的登录按键**：`static/cloud-account.js` 引用了 `#openCloudAccountBtn`，但 `index.html` 的左下角账户区（`.nav-foot` / `#accountMenu`）中并未渲染该元素，用户必须手动打开「设置 → 账号与同步」才能找到登录按钮；「设置 → 网络与访问 → AnY 加密云中继」卡片也未与当前云账号登录状态联动。
2. **登录后不显示真实邮箱/昵称**：当前 `any_cloud.device('session', ...)` 与 `any-cloud` Edge Function 只返回内部账号 UUID（`account`），不返回邮箱或昵称，前端和 CLI 只能退回到固定文案「AnY 账号」。
3. **浏览器授权回调缺少品牌化结果页与重定向体验**：`bridge/routes/system.py` 的 `/cloud/oauth/callback/<nonce>` 目前仅返回一行纯文本 `<p>请返回 AnY 查看登录结果。</p>`。
4. **桌面应用未注册自定义协议、无法被浏览器重定向唤回**：`desktop_electron/main.cjs` 未注册 `any://` 协议，也未处理 `second-instance` / `open-url` 唤回与渲染层零延迟刷新；Windows 安装包（`packaging/any-desktop.iss`）、MSIX 商店包和 macOS 应用包（`desktop_electron/package-desktop.cjs`）均未声明 `any://` URL Scheme。

### 目标（Goals）
- **复用现有 Supabase Auth（`vyqpldzqagrcmcebrlye`）**作为云账号与后续云中继的统一身份源，保持 Google / Microsoft（`azure`）/ GitHub 三个 OAuth 入口与邮箱验证码、CLI、官网手机页共用同一用户 UUID 与设备会话。
- **扩展 Supabase `any-cloud` 与数据库函数返回真实显示资料（已确认 1B）**：
  - 在 `any_cloud.accounts`（私有 schema）持久化服务端从 Supabase Auth 验证响应提取的 `email` 和 `display_name`（仅用于展示，绝不用于权限判定）；
  - `session` 与登录接口返回 `email` 和 `display_name`，并对已登录老会话通过 Edge Function 惰性回填（生产 Supabase）且完全兼容本地 PGlite 迁移测试；
  - 桌面左下角 `#accountBtn`、已登录账号卡、云中继状态条以及 `any account status` / 终端界面均能显示真实邮箱或昵称（缺省时优雅降级为「AnY 账号」）。
- **补齐桌面可见登录入口与 OAuth UI**：
  - 左下角账户区未登录时直接显示可见的「登录云账号」按键（`#navCloudLoginBtn`，登录后隐藏，改为显示账号名与头像首字）；账户菜单顶部始终提供 `#openCloudAccountBtn`（「登录 AnY 账号」/「账号与同步」）。
  - 「设置 → 网络与访问 → AnY 加密云中继」卡片展示当前账号登录状态，未登录时提供一键跳转登录按键，已登录时显示当前账号。
  - 登录面板内突出 Google / Microsoft / GitHub 三个带品牌图标的 OAuth 按钮，状态流转（待勾选协议 → 浏览器授权中 → 已返回换取会话 → 成功/取消/失败）清晰可读。
- **实现「授权网页跳转 → 应用重定向」完整闭环**：
  - OAuth 授权码仍通过本机回环 `http://127.0.0.1:{port}/cloud/oauth/callback/{nonce}` 安全接收（符合 RFC 8252）。
  - 回调落地页渲染品牌化结果页；仅当登录由当前运行时确实启用了 `any://` 协议的桌面壳发起时，自动触发 `any://auth/return?attempt=<id>&status=<ok|cancelled|failed>` 深链重定向，并提供显式「返回 AnY」手动按钮。
  - Electron 桌面壳按运行环境动态开启 `any://` 协议唤回，捕获 `any://auth/return` 后立即恢复并置顶主窗口，通过 IPC 通知前端立刻拉取 `oauth_poll` 完成会话换取与 UI 刷新（零延迟，同时保留轮询兜底）；即使授权期间用户关闭了窗口，也能通过 Core 保活与冷启动续接完成登录。
- **全平台与多渠道同步（遵循 `AGENTS.md` 与已确认 2A）**：
  - **Windows 安装版（Inno Setup）**、**Windows MSIX 商店版**（`<uap:Protocol Name="any">` + `verify_msix.py` 校验）与 **macOS Electron（Apple Silicon & Intel DMG）**同步注册 `any://` 协议；
  - **Windows 便携版（`AnY-Portable-*.exe`）**、**Windows 便携 Electron ZIP（`AnY-Desktop-*.zip`）**、**macOS Python 版**、**Linux 未注册协议环境**与 **CLI** 保持零注册表写入、纯本机回环回调与品牌化结果页，绝不触发报错的 `any://` 弹窗。

### 非目标（Non-Goals）
- 本轮不实现 GCP 云中继服务器本体的流量转发、房间注册或加密隧道协议（`network_settings.py` 中 `cloud_relay` 仍保持 `available: false` 直到中继服务端上线）。
- 本轮不改变 Supabase OAuth 回调白名单结构（仍沿用 `http://127.0.0.1:8765/cloud/oauth/callback/*` 与 `pair-device.html`，不新增 `any://` 到 Supabase 回调白名单）。
- 本轮不取消邮箱验证码登录，不新增微信/短信正式通道。
- 本轮不执行正式发版推送（等待用户明确说「推」）。

### 反目标（Anti-Goals）
- **严禁把 OAuth `code`、PKCE `verifier` 或云账号会话 `token` 放入 `any://` URL 或进程命令行参数（`argv`）**。
- **严禁在未注册 `any://` 协议的运行时主动触发 `any://` 跳转**：便携 ZIP、便携 EXE、开发态、Linux 无注册、CLI、浏览器访问均必须发送 `client: "web"` 或 `"cli"`，避免弹出浏览器「找不到打开 `any` 的应用」报错。
- **严禁把 `email` / `display_name`（或 Supabase `user_metadata`）用于任何鉴权、归属判定或 RLS 条件**：身份归属只认服务端验证的 Supabase user UUID。
- **严禁破坏离线/免登录使用体验**：云服务不可达或用户未登录时，本地多 AI 协作功能完全不受影响。

---

## 2. 方案对比与选型（Approaches）

在动手前对比了三种落地方式：

1. **方案 1（已选定）：RFC 8252 本机回环收码 + 授权结果页自动 `any://` 唤回桌面（混合方案）**
   - 浏览器经 Google / Microsoft / GitHub 与 Supabase 授权后，先回跳 `http://127.0.0.1:{port}/cloud/oauth/callback/{nonce}` 由本地 Core 安全收下 `code`；回调页展示品牌化状态并在支持协议唤回的桌面端自动触发 `any://auth/return?attempt=...&status=...` 唤回并聚焦 Electron 主窗口，前端收到 IPC 后立刻完成 `oauth_exchange`。
   - **选型理由**：与主流桌面客户端（Docker Desktop、Tailscale、JetBrains 等）一致；`code` 不经过操作系统命令行参数，安全性最高；无需改动 Supabase OAuth 回调白名单；天然兼容安装版/MSIX/macOS 自动唤回与便携版/CLI/浏览器的回环兜底。
   - **已知权衡**：浏览器首次唤起 `any://` 会弹一次系统级确认框（勾选「始终允许」后以后自动跳回）；改动 Electron 壳需要递增 `RUNTIME_ABI`（4 → 5）并随安装包发布生效；返回真实邮箱/昵称需要同步推送一次 Supabase 迁移与 `any-cloud` 函数更新。

2. **方案 2（弃选）：纯自定义协议直连（Supabase 直接重定向 `any://oauth/callback?code=...`）**
   - 需要修改 Supabase `loopbackCallback` 放行自定义协议并在控制台新增 `any://` Redirect URLs；便携版、macOS Python 版、CLI、纯浏览器均无法使用 `any://`，必须维护两套回调协议；授权码还会经由 Windows/Linux 命令行参数传递。

3. **方案 3（弃选）：纯本机回环（不改桌面壳、不注册 `any://`）**
   - 虽不触碰 `RUNTIME_ABI`，但浏览器授权后无法自动重定向并唤回桌面窗口，用户必须手动切回 AnY，不符合本轮「授权网页跳转与应用重定向」的核心体验目标。

---

## 3. 详细设计

### 3.1 完整交互时序

```text
用户点击桌面入口（左下角「登录云账号」 / 账户菜单 / 设置→网络与访问→云中继）
  │
  ▼
打开「设置 → 账号与同步」登录视图（Google / Microsoft / GitHub 主按钮 + 协议勾选 + 邮箱验证码）
  │
  ├─ 点击 Google / Microsoft / GitHub
  ▼
前端查询 window.anyDesktop?.getProtocolReturnEnabled()（动态按运行时判定）
POST /api/cloud/account
  { action: "oauth_start", provider: "google"|"azure"|"github",
    consent: "<version>", client: "desktop"|"web"|"cli" }
  │
  ▼
bridge/cloud_account.py:
  1. 生成 attempt_id、nonce（43 字符 urlsafe）、PKCE verifier + S256 challenge（5 分钟有效）
  2. 记录 provider、client；has_active_oauth() 变为 True（OwnerLifecycle 保活 AnYCore）
  3. 调 Supabase any-cloud oauth_start，redirect_to = http://127.0.0.1:{port}/cloud/oauth/callback/{nonce}
  4. 在系统默认浏览器打开 authorize URL，返回 { attempt: attempt_id, port_warning?: bool }
  │
  ▼
用户在系统浏览器完成 Google / Microsoft / GitHub 验证与授权
  │
  ▼
Supabase 302 重定向到 http://127.0.0.1:{port}/cloud/oauth/callback/{nonce}?code=<uuid>
  │  （或 ?error=access_denied / ?error=...）
  ▼
bridge/routes/system.py: oauth()
  1. 校验 _is_local_owner() 与 Host == 127.0.0.1:{port}
  2. 调用 cloud_account.accept_oauth_callback_detail(nonce, query) 返回结构化结果
  3. 渲染品牌化 HTML 回调页（带每请求随机 CSP nonce）：
     - 若 accepted 且 desktop_return=True：
       - 自动执行 script(nonce)：跳转 any://auth/return?attempt=<id>&status=<outcome>
       - 同时渲染显式按钮 <a href="any://auth/return?...">立即返回 AnY</a> 与关闭标签页提示
     - 若 desktop_return=False（便携版/便携 ZIP/CLI/浏览器/开发态）或无效回调：
       - 不输出 script、不触发 any://，展示清晰结果文案提示返回 AnY 或终端
  │
  ▼
Electron 主进程（desktop_electron/main.cjs）
  1. Windows/Linux：app.on('second-instance', (_e, argv) => ...) 提取 any://auth/return?...
     macOS：app.on('open-url', (e, url) => ...) 提取 any://auth/return?...
     冷启动：启动时也扫描 process.argv（Windows/Linux）或 open-url 缓存（macOS）
  2. 严格校验 URL（protocol === 'any:'、host === 'auth'、pathname === '/return'、白名单 query）
  3. 立即调用 showMainWindow({ bringToFront: true }) 恢复并置顶聚焦主窗口
  4. 推送 IPC desktop:auth-return（若页面未就绪则暂存 pendingAuthReturn，待渲染层 ready 领取）
  │
  ▼
前端 static/cloud-account.js
  1. 监听 window.anyDesktop.onAuthReturn(({ attempt, status }) => ...)
  2. 热唤起：匹配当前 oauth attempt 立即执行 oauth_poll（不等 1s 定时器）；
     冷启动/重载恢复：即使本地 oauth 为 null，只要收到有效 attempt 且尚未登录，也直接调 oauth_poll(attempt) 完成换取
  3. 后端 cloud_account.py 调 any-cloud oauth_exchange -> Supabase Auth PKCE 换会话
     -> any-cloud 提取服务端验证后的 email / display_name 写入 any_cloud.accounts 并返回
  4. 前端刷新 session（拿到真实 email / display_name）、隐藏左下角登录按键、更新账户栏与头像首字、刷新云中继卡片并提示「已登录 AnY 云账号」
  （兜底：即使浏览器拦截 any://，原有 1s 轮询仍会在 1 秒内完成步骤 3–4）
```

### 3.2 Supabase 账号资料扩展（已确认 1B）

#### 1) 数据库迁移（新建增量迁移 `supabase/migrations/<timestamp>_any_cloud_profile_display.sql`）
- 在私有 schema 表 `any_cloud.accounts` 新增可空展示列：
  - `email text`
  - `display_name text`
- `any_cloud.login(...)` 保持原有 5 参数签名向后兼容，新增带默认值的可选参数 `p_email text default null`、`p_display_name text default null`（或通过 `p_data` / `any_cloud.update_profile` 辅助更新），对非空且合法长度的字符串（`email <= 254`、`display_name <= 80`）使用 `coalesce(nullif(trim(...), ''), existing)` 更新 `any_cloud.accounts`。
- 更新 `public.any_cloud_login`（保持既有 RPC 兼容，新增默认 `null` 参数 `p_email`、`p_display_name`）与 `any_cloud.device`：
  - `when 'session'` 返回新增字段：`'email', account_row.email, 'display_name', account_row.display_name`；
  - 新增内部动作 `'profile_sync'`（仅在 Edge Function 惰性回填时经 `service_role` 调用）或 `any_cloud_device` 的 `session` 附带 `supabase_subject` 给 Edge Function 内部惰性查表（注意 `supabase_subject` 绝不透出给客户端响应）。
- **安全与 PGlite 兼容**：
  - 不直接查询 `auth.users`，确保 `tests/cloud_account_integration.mjs` 在本地 PGlite 上完整通过全部迁移；
  - `any_cloud` schema 不暴露给 Data API，所有 RPC 仍仅授权 `service_role`；
  - `email` / `display_name` 仅来自服务端校验后的 Supabase Auth 响应，绝不取自客户端入参，且绝不参与任何权限判定。

#### 2) Edge Function 更新（`supabase/functions/any-cloud/index.ts`）
- 在 `enrollSupabaseUser(...)` 解析 `proof.json()` 时提取：
  - `email`：`user.email`（trim + lowercase，长度 ≤ 254）
  - `display_name`：依次取 `user.user_metadata?.full_name || user.user_metadata?.name || user.user_metadata?.preferred_username || user.user_metadata?.user_name || ""`（trim，长度 ≤ 80）
  - 调用 `any_cloud_login` 时透传 `p_email`、`p_display_name`（同时保留扫码 `pair("claim", ...)` 路径在认领时也能更新资料）。
- 在 `session` 返回前，若 `email` 与 `display_name` 均为空且服务端启用了 `supabase` + `service`（非本地假环境），允许惰性调用 `GET ${supabase}/auth/v1/admin/users/${subject}` 回填一次（超时 2s，失败静默降级为 `"AnY 账号"`，不阻塞登录态校验），并从响应体中剥离内部字段后再返回客户端。
- 同步更新 `tests/cloud_account_integration.mjs` 的本地 Auth 夹具，验证 Google / Microsoft / GitHub / 邮箱验证码登录后都能在桌面与手机端拿到预期 `email` / `display_name`。
- **线上部署**：在实施验证通过后，按 Supabase 流程应用迁移并部署 `any-cloud` 到官方项目 `vyqpldzqagrcmcebrlye`（若本机 CLI 缺少项目登录/令牌则明确报告并给出精确命令）。

### 3.3 桌面入口与 UI 设计

#### 1) 左侧栏底部账户区（`index.html`、`static/app/layout.css`、`static/harness-ui.js`、`static/cloud-account.js`、`static/app/theme-i18n.js`）
- **未登录可见主按键 `#navCloudLoginBtn`**：位于 `#rooms .nav-foot` 中 `#accountBtn` 上方（默认 `hidden`，仅在 `caps?.enabled && !session` 时显示）：
  - 文案：`登录云账号`（i18n：`nav.cloudLogin` / `Sign in`），title：`登录 AnY 云账号（Google / Microsoft / GitHub），用于设备管理、偏好同步与云中继`。
  - 样式：与侧栏一致的紧凑主按钮（带轻量云账号图标，高度 34px，不挤占会话列表）。
  - 点击直接调用 `openAppSettings('cloud')`。
- **账户弹出菜单 `#accountMenu`**：
  - 在 `#openSettingsBtn` 之前补齐 `#openCloudAccountBtn`（`role="menuitem"`，默认 `hidden`，`caps?.enabled` 时显示）：
    - 未登录显示：`登录 AnY 账号`
    - 已登录显示：`账号与同步`
  - 点击调用 `openAppSettings('cloud')`。
- **账户栏 `#accountBtn` 状态反馈**：
  - 未登录显示 `本机用户` 与头像 `本`；
  - 已登录显示真实 `email` 或 `display_name`（优先级沿用 `accountDisplayLabel()`：`display_name` / `email` / 兜底「AnY 账号」— 建议显示 `display_name || email || 'AnY 账号'`，title 完整展示昵称与邮箱）及头像首字。

#### 2) 账号登录面板（`static/cloud-account.js`、`static/app/settings.css`）
- 顶部说明：「登录 AnY 云账号，用于多设备管理、偏好同步，以及即将开放的 AnY 加密云中继。本地多 AI 协作仍可免登录使用。」
- **三方 OAuth 主按键组（Google / Microsoft / GitHub）**：
  - 三个等宽带品牌 SVG 图标的按钮（「使用 Google 登录」「使用 Microsoft 登录」「使用 GitHub 登录」），适配浅色/深色主题。
  - 点击任一按钮后校验协议勾选（未勾选高亮提示并滚动定位）；授权进行中将对应按钮切换为等待态（「正在浏览器中完成 Google 授权…」），禁用其他按钮，显示「取消浏览器授权」与清晰指引。
- **邮箱验证码**：保留在三方主按钮下方切换入口，保持现有流程兼容。
- **已登录视图**：
  - 顶部显示当前账号信息卡：头像首字 + 真实昵称/邮箱 + 副行邮箱（若同时有昵称与邮箱）+ 「已就绪：设备管理 · 偏好同步 · 云中继身份」标签；下方保留设备管理、偏好同步与退出按钮。

#### 3) 云中继设置入口衔接（`static/app/settings-center.js`、`static/cloud-account.js`）
- 在「设置 → 网络与访问」的 `AnY 加密云中继（即将上线）` 卡片下方增加账号状态条（本地主机且 `caps.enabled` 时显示）：
  - 未登录：提示「云中继将使用 AnY 云账号自动识别并加密连接你的设备。」+ 按钮「登录云账号」（跳转 `openAppSettings('cloud')`）。
  - 已登录：提示「已登录云账号 `<label>`，云中继服务端上线后可直接启用。」+ 按钮「管理云账号」。
- `network_settings.py` 中 `cloud_relay` 仍保持 `available: false` 拦截，避免保存无效模式。

### 3.4 本地后端协议、保活与回调页（`bridge/cloud_account.py`、`bridge/routes/system.py`、`bridge/web.py`）

#### 1) `oauth_start` 与 `OwnerLifecycle` 保活（工程决策）
- `_handle_oauth()` 在 `action == "oauth_start"` 时接受可选字段 `client`（白名单 `"desktop" | "web" | "cli"`，缺省/非法值回退为 `"web"`）。
- `OAuthAttempt` 增加 `provider: str`、`client: str`。
- 新增 `has_active_oauth() -> bool`（检查 `_oauth` 存在且未过期、尚未完成或取消），并接入 `bridge/web.py` 的 `OwnerLifecycle` 忙碌判定（`is_busy`），防止用户在浏览器授权中途关闭桌面窗口导致 `AnYCore` 1.5s 后退出并丢失内存中的 PKCE verifier。
- 当回调端口 `!= 8765` 且未设置 `ANY_TEST_CLOUD_URL` 时，`oauth_start` 返回 `port_warning: True`（不阻断发起），供前端在授权超时/失败时给出更清晰的端口占用排查提示。

#### 2) 结构化回调结果与品牌化回调落地页
- 保留 `accept_oauth_callback(nonce, query) -> bool` 向后兼容，新增 `accept_oauth_callback_detail(nonce, query)` 返回：
  ```python
  {
      "accepted": bool,
      "outcome": "ok" | "cancelled" | "failed" | "invalid",
      "attempt_id": str,      # 仅 accepted=True 时非空；不含任何 code/token
      "provider": str,        # google / azure / github / ""
      "desktop_return": bool, # 仅 accepted=True 且 attempt.client == "desktop" 时为 True
  }
  ```
- `bridge/routes/system.py` 的 `oauth()` 渲染完整品牌化 HTML 落地页（区分 `ok / cancelled / failed / invalid` 四种状态，兼容浅色/深色主题）：
  - `desktop_return=True` 时构造 `any://auth/return?attempt=<id>&status=<outcome>`，渲染显式「立即返回 AnY」主按钮，并通过每请求随机 128-bit `nonce` 的 `<script nonce="...">` 自动发起 `window.location.href` 跳转；严格响应头：
    - `Referrer-Policy: no-referrer`
    - `Cache-Control: no-store`
    - `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-<nonce>'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`
  - `desktop_return=False` 时不输出 `<script>`、不触发 `any://`，CSP 保持 `script-src` 禁止，提示用户关闭标签页并返回 AnY（或终端）。

### 3.5 Electron 桌面壳协议处理（`desktop_electron/main.cjs`、`preload.cjs`、`core.cjs`）

#### 1) 协议解析纯函数（`desktop_electron/protocol.cjs`）
- 抽出无 Electron 运行时依赖的纯模块 `desktop_electron/protocol.cjs`（纳入 `package-desktop.cjs` `files` 与 `check_runtime_abi.py` 锁校验，便于直接用 Node 单元测试）：
  - `parseAuthReturnUrl(rawUrl)`：严格要求 `protocol === 'any:'`、`hostname === 'auth'`、`pathname === '/return'`、无 userinfo；白名单解析 `attempt`（`/^[\w-]{16,64}$/`）与 `status`（`'ok' | 'cancelled' | 'failed'`，默认 `'ok'`）；其余全部返回 `null`。
  - `findAuthReturnInArgv(argv)`：扫描命令行参数返回首个合法结果。
  - `isProtocolReturnEligible({ isPackaged, platform, distribution, disableEnv })`：动态判定当前运行时是否启用了 `any://` 协议唤回：
    - 若 `disableEnv` 为真或 `!isPackaged` → `false`；
    - `darwin` → `true`（打包 `.app` 的 `Info.plist` 已声明 `CFBundleURLTypes`）；
    - `win32` → 仅当 `distribution?.channel === 'microsoft_store'`（MSIX 清单已声明 `<uap:Protocol Name="any">`）或 `distribution?.channel === 'inno_setup'`（Inno Setup 安装版已写入标记与注册表）→ `true`；其余（如 `AnY-Desktop-*.zip` 便携解压版）→ `false`；
    - `linux` → 仅当系统实际支持且注册成功（未配置 `.desktop` 协议注册时默认 `false`），避免无注册桌面弹出错误。

#### 2) 运行时注册、冷热唤起与动态能力暴露（工程决策）
- **运行时注册**：仅当 `isProtocolReturnEligible(...)` 为 `true` 且 `platform === 'win32' && distribution?.channel === 'inno_setup'` 时，在 `app.whenReady()` 调用 `app.setAsDefaultProtocolClient('any')` 兜底修复注册表；**MSIX 不调用写注册表（由 `AppxManifest.xml` 声明），`AnY-Desktop-*.zip` 便携版绝不写注册表**。
- **热唤起与冷启动**：
  - `app.on('second-instance', (_event, argv) => ...)`（Windows/Linux）与 `app.on('open-url', (event, rawUrl) => ...)`（macOS）校验 `parseAuthReturnUrl`，调用 `showMainWindow({ bringToFront: true })`（Windows 短暂 `setAlwaysOnTop(true)` → `false` 确保切到浏览器前方）并下发 `desktop:auth-return`；
  - 启动时同步检查 `process.argv` 与启动前收到的 `open-url`，暂存 `pendingAuthReturn`，渲染层监听就绪后通过 `desktop:auth-return-ready` 领取。
- **Preload（`desktop_electron/preload.cjs`）**：
  - 暴露 `getProtocolReturnEnabled: () => ipcRenderer.invoke('desktop:protocol-return-enabled')`（由 `main.cjs` 返回当前运行时的真实布尔值，而非静态写死 `true`）；
  - 暴露 `onAuthReturn(callback)`（订阅 `desktop:auth-return` 并发送 `desktop:auth-return-ready` 领取冷启动暂存载荷）。
- **渲染层冷热续接（`static/cloud-account.js`）**：
  - 启动时异步缓存 `protocolReturnEnabled = Boolean(await window.anyDesktop?.getProtocolReturnEnabled?.())`；发起 `oauth_start` 时据此传 `client: protocolReturnEnabled ? 'desktop' : 'web'`；
  - `handleAuthReturn({ attempt, status })`：
    - 若当前有活跃 `oauth` 且 `attempt` 匹配（或未提供 `attempt`），立即执行 `oauth_poll`（取消等待定时器）；
    - 若当前 `oauth` 为空（冷启动或窗口重载后回来）且收到有效 `attempt` 且当前未登录，直接调用 `api('oauth_poll', { attempt })` 完成会话换取并走 `loginComplete()`（失败/取消时展示对应状态提示）。

### 3.6 全平台安装包、CLI 与 ABI 同步（已确认 2A）

| 渠道 / 平台 | 协议注册与行为 | 涉及文件 |
| --- | --- | --- |
| **Windows 安装版（Inno Setup）** | 非 `TEST_BUILD` 在 `[Registry]` 为 `HKCU\Software\Classes\any` 注册 `URL Protocol` 与 `shell\open\command` = `"{app}\AnY.exe" "%1"`（带 `uninsdeletekey` 卸载清理）；同时安装写入 `resources\distribution.json`（`{"channel":"inno_setup","protocol":true}`）供 `main.cjs` 识别安装版并开启 `any://` 唤回 | `packaging/any-desktop.iss`、`packaging/inno_distribution.json`（或内嵌生成）、`desktop_electron/main.cjs` |
| **Windows MSIX（商店版）** | 在 `package-desktop.cjs` 配置顶层 `protocols: [{ name: 'AnY', schemes: ['any'] }]`，由 `electron-builder` 自动生成 `<uap:Extension Category="windows.protocol"><uap:Protocol Name="any">`；`packaging/verify_msix.py` 新增对该清单扩展的强制校验；`main.cjs` 识别 `channel === 'microsoft_store'` 开启 `any://` 唤回且不写 HKCU | `desktop_electron/package-desktop.cjs`、`packaging/verify_msix.py`、`desktop_electron/main.cjs` |
| **Windows 便携 Electron（`AnY-Desktop-*.zip`）** | 无 `inno_setup` / `microsoft_store` 的 `distribution.json`，不写注册表，`protocolReturnEnabled=false`，发送 `client: "web"` 走本机回环 + 品牌化结果页 | `desktop_electron/protocol.cjs`、`desktop_electron/main.cjs` |
| **Windows 便携版（`AnY-Portable-*.exe`）** | 浏览器打开工作台，不写注册表，发送 `client: "web"` 走本机回环 + 品牌化结果页 | `bridge/cloud_account.py`、`bridge/routes/system.py` |
| **macOS Electron（arm64 & x86_64 DMG）** | 顶层 `protocols` 同步写入 `Info.plist` `CFBundleURLTypes`（`any`）；`main.cjs` 监听 `open-url` 唤起窗口并开启 `protocolReturnEnabled=true` | `desktop_electron/package-desktop.cjs`、`desktop_electron/main.cjs` |
| **macOS Python 版** | 浏览器打开工作台，走本机回环 + 品牌化结果页 | `bridge/cloud_account.py`、`bridge/routes/system.py` |
| **Linux（桌面 / CLI）** | 未完成系统 `.desktop` 协议注册时默认走本机回环；CLI（`cli_account.py` / `terminal_account.py`）显式传 `client: "cli"` 走本机回环并展示真实邮箱/昵称 | `bridge/cli_account.py`、`bridge/terminal_account.py`、`desktop_electron/protocol.cjs` |
| **RUNTIME_ABI 锁** | 因修改 `desktop_electron/main.cjs`、`preload.cjs`、`package-desktop.cjs` 及新增 `protocol.cjs`，同步将 `protocol.cjs` 加入 `packaging/check_runtime_abi.py` 监控列表，递增 `bridge/version.py` 的 `RUNTIME_ABI`（`4 → 5`），并更新 `packaging/runtime_abi_lock.json` | `packaging/check_runtime_abi.py`、`bridge/version.py`、`packaging/runtime_abi_lock.json` |

---

## 4. 验证策略

1. **后端单元测试（按模块单独运行）**：
   - 覆盖 `client="desktop"|"web"|"cli"`、`accept_oauth_callback_detail()`（`ok / cancelled / failed / invalid`）、回调页 HTML 与严格 CSP nonce（无 `code`/`token` 泄露）、`has_active_oauth()` 与 `OwnerLifecycle` 保活、`port != 8765` 提示、`cli_account.py` 传 `client="cli"` 与真实邮箱/昵称展示。
   - 回归 `test_cli_account`、`test_devices`、`test_harness_ui`、`test_cli`、`test_owner_lifecycle`、`test_runtime_hardening`。
2. **Supabase 与端到端云账号集成测试**：
   - 扩展并运行 `tests/cloud_account_integration.mjs`（PGlite + 本地 Deno Edge Function + 模拟 OAuth/Email 夹具），验证新迁移、`email` / `display_name` 持久化与返回、设备登记与下线、偏好同步及免登录回归。
   - 核查线上 Supabase 项目 `vyqpldzqagrcmcebrlye` 的迁移应用与 `any-cloud` 部署状态（若需用户本机登录或确认则明确报告）。
3. **桌面壳与打包校验**：
   - 新增 `desktop_electron/tests/protocol-return.cjs` 覆盖 `parseAuthReturnUrl`、`findAuthReturnInArgv` 与 `isProtocolReturnEligible`（包含 Inno Setup / MSIX / 便携 ZIP / macOS / Linux / 开发态 / 禁用环境变量全矩阵）。
   - 运行 `desktop_electron/tests/smoke.cjs`、`bundle-hot-restart.cjs`、`node --check`、`ruff check`、`mypy bridge bridge_boot.py`、`python packaging/check_versions.py`、`python packaging/check_runtime_abi.py`。
   - 检查 `packaging/any-desktop.iss` 与 `packaging/verify_msix.py` 语法及断言（如本地有 MSIX/Inno 工具可实测打包产物，无工具则如实标注待 CI/发版实测）。

---

## 5. 留给实施阶段的细节（Builder's Call）

- Google / Microsoft / GitHub 三个品牌按钮的精确 SVG 路径、间距、悬停配色与深浅主题 token 细节，沿用 `static/app/settings.css` 现有设计语言。
- 品牌化回调落地页的响应式排版、浅色/深色自适应（`prefers-color-scheme`）与动效细节。
- 已登录账号显示名与邮箱同时存在时的截断与提示排布（优先 `display_name`，副行或 tooltip 展示完整 `email`）。
