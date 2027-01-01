# AnY 云账号、设备管理与偏好同步

桌面可从左下角的「登录云账号」按键或账户菜单登录，也可打开「设置 → 账号与同步」或「设置 → 网络与访问（云中继）」。手机可在网页工作台使用云账号，或通过电脑端生成的账号配对二维码登记。云账号支持查看设备、设备命名以及可选的外观和语言同步。本地协作无需云账号。收到会议室邀请时，直接打开链接即可按邀请权限加入。

## 已实现的范围

- 开启 Supabase Auth 后，桌面左下角在未登录时直接显示「登录云账号」按键（登录后切换为真实昵称/邮箱与头像首字），账户菜单顶部和「设置 → 网络与访问」的云中继卡片也提供快捷入口；设置页显示带品牌图标的 Google、Microsoft、GitHub 三个 OAuth 入口和邮箱验证码入口。OAuth 在默认系统浏览器完成，浏览器回调本机后渲染品牌化结果页。
- 桌面 OAuth 每次生成独立的 PKCE S256 验证信息和随机回调路径，有效期为五分钟。回调只接受发起登录的本机端口，结果只能领取一次，且在授权等待期间本地核心会自动保活。安装版桌面应用（Windows Inno Setup、Windows MSIX `<uap:Protocol Name="any">`、打包 macOS `CFBundleURLTypes`）会在回调结果页自动触发 `any://auth/return?attempt=...&status=...` 重定向把 AnY 窗口唤回前台并即时完成会话换取（绝不在 `any://` URL 或命令行参数中携带授权码或会话凭据）；Windows 便携版（`AnY-Portable-*.exe`）、便携 Electron ZIP（`AnY-Desktop-*.zip`）、macOS Python 版、未注册协议的 Linux、纯浏览器保留本机回环回调。Microsoft 走 Supabase `azure` provider，申请 `email` scope。
- 终端使用 `/login` 或 `any login` 选择 Google、Microsoft、GitHub 或邮箱验证码。第三方登录时，在手机或另一台电脑打开终端给出的网址，输入 5 分钟有效的设备码，核对终端名称再确认。浏览器展示协议和隐私说明，终端独立领取授权结果，不要求 Linux 主机安装浏览器或对外开放回调端口。请勿批准他人发来的设备码。CLI 登录不会自动启用云中继。
- 四个入口都以 Supabase Auth 返回的用户 UUID 归属同一个 AnY 云账号，并在私有表 `any_cloud.accounts` 记录服务端校验后的 `email` 与 `display_name`（仅作界面与 CLI 展示，不参与任何权限判定；已有老会话由 `any-cloud` 惰性回填）。只要 Supabase 已把这些身份关联到同一用户，设备列表和偏好就会复用。旧微信、手机测试身份继续使用原有账号，云登录与工作区配对凭据分别校验。
- 旧配置仍可测试微信扫码和短信登录。已登录的测试微信账号可以绑定未被占用的测试手机号。启用四个新入口的设置页使用新的登录选项。
- 每份本地数据目录保存一个随机 UUID 和可修改的设备名，服务端默认允许同一账号登录 3 台设备。新登录会轮换同一设备的旧会话。正式通道上线后还需另行确认设备上限策略。
- 「设置 → 我的设备」集中管理两种权限。「账号登录设备」用于查看登录位置、改名、添加设备和下线。「本机访问」用于授权或撤销对这台主机的访问。下线其他账号设备时，先核对目标，再验证绑定邮箱。同一登录会话验证成功后 10 分钟内可逐台确认，无需重复发码，操作不会延长窗口。重新登录须重新验证。没有可验证邮箱的账号暂时无法远程下线其他设备。
- 在「主机与连接」或终端 F6 可查找同账号的其他中继主机。命令行使用 `any hosts discover`。目标主机需在线且已启用中继，CLI 可用 `/network cloud_relay` 或 `any network mode cloud_relay` 开启。首次连接仍要获得目标主机授权。受邀访客可直接使用邀请链接，终端输入 `/join` 后粘贴即可。
- **AnY 加密云中继（V1）**：同意新版协议（`2026-12-relay`）后新登录云账号的桌面主机，若网络模式仍为默认自动档，将自动启用 `cloud_relay` 模式（升级前已登录的存量用户保持原模式，可在「设置 → 网络与访问」一键启用；手动选过「仅本机」或「自定义域名」的用户不被覆盖）。本机通过纯 Python 标准库（`bridge/cloud_relay.py`，原生支持 `HTTP CONNECT` 代理）向中继节点建立 WSS 多路复用长连接，获得稳定无语义短子域名（如 `https://<12位随机串>.35-236-170-212.sslip.io`）。浏览器 ↔ 中继与中继 ↔ 本机全程 TLS 加密，中继仅内存转发且不存储任何正文、附件或密钥。
- **共享动态域名 Cookie 加固**：HTTPS 下设备 Cookie 使用 `__Host-any_device` 前缀（绑定精确子域且带 `Secure`、`HttpOnly`、`Path=/`、无 `Domain`）；在 `.sslip.io` 等共享后缀域名下严格拒收无前缀 `any_device`，防止第三方跨子域 Cookie 投毒。
- **手机端在线主机发现**：电脑连上云中继后会在私有表 `any_cloud.relay_hosts` 维护在线心跳；手机在网页便携版账号页登录后调用 `pair_hosts` 直接列出同账号在线电脑并一键进入。首次进入仍保留本机扫码或弹窗确认授权，云账号绝不绕过本机执行权限审批。
- 手机账号页登录后显示「会议室」。首次可粘贴电脑「连接我的主机」生成的链接或收到的会议室邀请。个人主机快捷入口只保存当前浏览器里的主机地址，主机网页继续校验进入权限。切换或退出云账号会清除浏览器保存的主机快捷入口。扫码时若浏览器已有账号，先显示切换账号的操作，核验成功后才显示设备列表。
- 云设备下线后，云端读取、写入及同步都要重新通过服务端会话校验。Realtime 广播只发送会话状态变化的通知，客户端收到后重新校验。已有的主机访问授权需在对应主机的「我的设备」中撤销。
- 用户明确开启后才同步外观主题、界面语言。新设备优先恢复已有云偏好，首次启用时从当前设备初始化。设备修改不同字段时会自动合并，同一字段有冲突时由用户选保留哪份。断网期间的待同步项以账号为范围保存在本地。
- 本地请求只会转交明确列出的云账号字段，数据库再次验证偏好字段和值。模型密钥、客户端访问令牌、本机路径、会议正文和附件留在本机。云账号本身使用单独的会话凭据，服务端只保存其摘要。

## 配置四个登录入口

本轮在线只读检查的项目为 `vyqpldzqagrcmcebrlye`。三个第三方应用都填同一个服务商回调地址。

```text
https://vyqpldzqagrcmcebrlye.supabase.co/auth/v1/callback
```

| 入口 | 服务商后台 | Supabase Authentication → Sign In / Providers |
| --- | --- | --- |
| Google | Google Auth Platform → Clients → Create client，选 **Web application**。在 **Authorized redirect URIs** 填上面的回调。应用处于 Testing 时，在 Audience 中添加联调用户。 | 启用 **Google**，填写 **Client ID** 和 **Client Secret**。 |
| Microsoft | Microsoft Entra ID → App registrations → New registration，按测试范围选 **Supported account types**，添加 **Web Redirect URI**。在 Certificates & secrets → Client secrets 创建密钥。 | 启用 **Azure**，填 **Application (client) ID** 和密钥 **Value**。单租户填 **Azure Tenant URL** `https://login.microsoftonline.com/<tenant-id>`，个人与组织账号按应用支持类型使用 `https://login.microsoftonline.com/common`。 |
| GitHub | GitHub → Settings → Developer settings → OAuth Apps → New OAuth App，填 **Application name**、**Homepage URL**，在 **Authorization callback URL** 填上面的回调。 | 启用 **GitHub**，填写 **Client ID** 和 **Client Secret**。 |
| 邮箱验证码 | 邮件服务商确认发件域名并提供 SMTP 凭据。 | 启用 **Email**，保留邮箱确认，OTP 长度可配置为 6 至 10 位。Authentication → Emails → SMTP Settings 开启 **Custom SMTP**，填写 **Sender email address**、**Sender name**、**Host**、**Port**、**Username**、**Password**。 |

在 Supabase 的 **Authentication → Emails → Templates**，将 **Magic Link / OTP** 模板正文设为包含 `<p>Your AnY verification code is: {{ .Token }}</p>`。如果项目启用邮箱确认，同样把 **Confirm signup** 模板改成显示 `{{ .Token }}`，以覆盖首次注册。验证码有效期在 Email provider 的 **Email OTP expiration** 设置。错误和过期验证码都提示重新核对或获取新码。Supabase 内置邮件服务仅向项目团队成员地址发信，普通联调邮箱使用自定义 SMTP。 [邮箱验证码](https://supabase.com/docs/guides/auth/auth-email-passwordless) [自定义 SMTP](https://supabase.com/docs/guides/auth/auth-smtp)

在 Supabase 的 **Authentication → URL Configuration → Redirect URLs** 加入下面这条。AnY 默认使用本机 `8765` 端口，通配符覆盖每次生成的单段随机值。自定义 `ROUNDTABLE_PORT` 的联调实例可加一条对应实际端口的规则。服务商后台填写上面的 HTTPS 回调。 [Supabase 回调白名单](https://supabase.com/docs/guides/auth/redirect-urls)

```text
http://127.0.0.1:8765/cloud/oauth/callback/*
```

## Supabase 部署

官方客户端和官网使用 AnY 的 Supabase 项目。官方项目默认开放账号预览和手机配对，设置 `ANY_CLOUD_SUPABASE_AUTH_ENABLED=0` 可以暂停新登录和手机账号页接口。桌面上已有会话仍可管理云设备。其他项目默认关闭登录入口。独立测试时应用 `supabase/migrations/`，部署 `any-cloud`，根据下表配置函数。本机通过 `ANY_TEST_CLOUD_URL` 覆盖官方地址，空值关闭云入口。账号、会话和偏好表在私有 schema，API RPC 只对服务角色开放。

| 测试配置 | 放置位置 |
| --- | --- |
| `ANY_CLOUD_SUPABASE_AUTH_ENABLED=1` | 测试环境 Edge Function 密钥，配置好四个 Auth provider 后开启 |
| `ANY_CLOUD_PAIR_PAGE` | 手机账号页的完整 HTTPS 地址。其他项目填写后才开放手机端 |
| `ANY_TEST_KEY` | Edge Function 密钥，设为随机 32 字符以上 |
| `ANY_WECHAT_TEST_APP_ID`、`ANY_WECHAT_TEST_APP_SECRET`、`ANY_WECHAT_TEST_CALLBACK_TOKEN` | Edge Function 密钥，仅用公众号测试号 |
| `ANY_WECHAT_TEST_CALLBACK_URL` | 测试回调公网 HTTPS URL，以 `/any-cloud/wechat` 结尾 |
| `ANY_TEST_SMS_ENABLED=1` | 已配置 Supabase Auth 测试号码或测试短信渠道时，在 Edge Function 开启 |
| `ANY_TEST_CLOUD_URL`、`ANY_TEST_CLOUD_KEY` | AnY 本地后台环境变量，分别为测试函数 URL、与服务端对应的测试访问密钥 |

通过本地运行的 Edge Function 联调时，cloudflared 只代理 Edge 测试服务。把隧道给出的回调 URL 配到公众号测试号，并用同一 URL 配置函数环境变量。首次验证分别使用一个已经关注测试号的微信账号和一个首次关注的账号，观察 `SCAN`、带场景值的 `subscribe`、扫码确认链接和过期刷新。真实测试号事件和微信中的确认链接仍需实测。公众号测试号与微信开放平台的正式网站应用扫码属于不同通道。

`ANY_TEST_FIXTURES=1` 只用于下面的本地自动化，允许持测试密钥的夹具触发模拟扫码与确认。接真实测试号时使用单独部署并保持夹具关闭。不要把服务角色密钥、微信密钥或测试访问密钥放进网页、安装包或提交。

官网的手机页为 `website/pair-device.html`，静态资源和它同目录。官网构建会复制桌面端的云账号测试协议和隐私政策。另行部署时也将 `static/cloud-terms.html` 和 `static/cloud-privacy.html` 复制到配对页同目录。将页面实际的 HTTPS 地址同时配置为 `ANY_CLOUD_PAIR_PAGE` 和 Supabase Redirect URLs 的精确回调地址。页面目前指向现有 Supabase 测试项目。使用其他项目时，把 HTML 中的公开函数 URL 和 CSP 的 `connect-src` 一起改为对应地址。Edge Function 只向配对页来源开放手机端接口。

```text
https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html
```

配对码在链接片段中传递，数据库仅存摘要；重新生成会替换该电脑的旧码。只有服务端验证为相同 Supabase 用户、设备登记成功后才核销。手机会话凭据保存在浏览器，使用官网测试时与该域名下其他页面同源。正式上线时应将配对页放在独立域名或子域，并再次确认浏览器会话存储方案。

## 切换 GitHub 账号与核对设备

退出 AnY 后，系统浏览器可能仍登录着原来的 GitHub 账号。重新授权时请核对 GitHub 用户名。若没有出现选择页，可先在默认浏览器切换到目标 GitHub 账号，再回到 AnY 登录。云函数在 GitHub 授权请求中加入 [GitHub 的账号选择参数](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps) `prompt=select_account`，桌面、手机和终端设备码登录共用此入口。

在两台电脑上打开「设置 → 我的设备 → 账号登录设备」，或运行 `any account status`。核对名字与账号 ID 前 8 位。前缀不同表示登录了不同的 AnY 账号。前缀仅用于辅助辨认，不能作为授权依据。切换账号时无需下线其他设备。桌面和 CLI 共用后台时，旧页面的设备操作可能被拒绝，重新打开页面并核对账号即可。

## 本地复验

本地测试通过实际 Python 后台、Edge Function HTTP 接口和 PGlite 上的 PostgreSQL 迁移。第三方 OAuth、邮件投递、Supabase Auth 网关、微信和短信由本地夹具模拟。OAuth 夹具按 S256 验证 verifier，并为已关联的入口返回同一用户 UUID。

```powershell
npm.cmd install --prefix .test-tmp/cloud-tools --no-audit --no-fund @electric-sql/pglite deno playwright-core
$env:ANY_CLOUD_TEST_DENO = 'deno'
node tests/cloud_account_integration.mjs
```

可以将 `ANY_CLOUD_TEST_DENO` 设为 Deno 可执行文件路径，并设置 `ANY_CLOUD_TEST_CHROME` 为本机 Chromium 或 Chrome 路径以开启浏览器验收。测试覆盖三个 OAuth 入口和邮箱验证码、同账号配对、不同账号拒绝、过期和旧码拒绝、并发仅能登记一次、设备下线，以及本地免登录。浏览器额外验证手机浏览器独立登记、电脑刷新与下线、主机授权确认和撤销范围。

## 线上检查与真实联调

2026-11-30 只读检查显示项目健康，`any-cloud` 线上版本为 1，仅应用 `202611240001` 迁移。

2026-12-01 至 12-02 在 Windows 默认浏览器分别实测 Google、Microsoft 和 GitHub 授权，Supabase 返回的授权码通过 PKCE 换取会话。Google 的一次拒绝授权回调也已识别为取消。自定义 SMTP 已实际投递到测试邮箱，Outlook 收到的八位验证码已通过 Supabase Auth 验证；真实服务上的错误验证码也被拒绝。这些验证覆盖到 Supabase Auth，尚未通过新版 `any-cloud` 在线验证 AnY 云设备登记、偏好同步或真实过期验证码。

账号设备配对已通过本地浏览器联调。手机 OAuth 使用账号页的 HTTPS 回调，桌面 OAuth 使用本机环回地址。2026-12-02 线上项目已应用账号身份和设备配对迁移，`any-cloud` 第 3 版通过手机与桌面 OAuth 跳转检查。2.8.55 便携版和官网账号页均通过官方默认入口检查。新版 Edge Function 的真实账号回调、实体手机登录与扫码仍待实测。[2.8.55 发布验证](HANDOFF.md#any-2855-云账号预览)

2026-12-03 已将官方项目的 Site URL 改为官网账号页，并把该页加入 Redirect URLs，保留桌面本机回跳。线上用取消授权流程复测了 Google、Microsoft 和 GitHub 的实际手机回跳，以及 GitHub 的桌面和默认回跳。

联调时，先用同一个已验证邮箱登录，登记一台设备并开启偏好同步。分别用同一 Supabase 用户下已关联的 Google、Microsoft 和 GitHub 登录，核对 Auth Users 中的用户 UUID、AnY 设备列表与偏好。使用第二台设备核对下线，再验证本地打开工作区。分别验证错误邮件码、超过配置有效期的邮件码，以及在服务商授权页拒绝的回调。 [Supabase 身份关联](https://supabase.com/docs/guides/auth/auth-identity-linking)

参考 [Supabase 数据库函数](https://supabase.com/docs/guides/database/functions)、[Supabase Realtime 广播](https://supabase.com/docs/guides/realtime/broadcast)。
