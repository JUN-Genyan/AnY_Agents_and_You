# AnY 云中继（Cloud Relay）V1 设计文档

- 日期：2026-12-19
- 状态：已确认
- 关联文档：
  - [2026-12-19-cloud-relay-account-login-design.md](2026-12-19-cloud-relay-account-login-design.md)
  - [docs/CLOUD_ACCOUNT.md](../../CLOUD_ACCOUNT.md)

---

## 1. 背景与目标（Intent & Why）

AnY 的核心定位是普通开发者与非极客人群的「零配置多 AI 协同工作台」。目前 AnY 已经具备完整的远程访问与权限体系（设备授权、个人设备/只读设备、游客邀请、外部成员连接端、SSE 实时流），也已完成云账号登录闭环（Supabase Auth + Google / Microsoft / GitHub / 邮箱验证码），但远程访问目前仍卡在网络门槛上：

- `local_only`：仅限本机；
- `direct`：仅限同一局域网，或需要用户自行折腾 Tailscale；
- `custom_domain`：需要用户自己买域名、配 Nginx/Caddy/Cloudflare Tunnel/frp。

**V1 目标**：让完全不懂内网穿透的普通用户，在下载客户端并登录 AnY 云账号后，自动获得与 `custom_domain` 模式完全一致的公网 HTTPS 访问能力：

1. **零配置接入与合规升级**：同步更新隐私政策与服务条款，诚实说明云中继的 TLS 加密转发与云端零存储策略。同意新版协议后**新登录云账号的用户**（在未手动锁定其他网络模式时）自动启用 `cloud_relay`；升级前已经登录的存量用户保持原模式不变，在界面提供一键开启引导。
2. **完整复用现有能力**：设备扫码/链接接入（个人设备）、跨设备偏好同步、会议室游客邀请链接、SSE 实时流、附件上传下载、外部成员连接端（`member.py`）与 CLI 远程管理全部透明复用，无需改动现有前端 API 路径。
3. **手机端一键发现**：同一云账号在官网手机账号页（`website/pair-device.html`）可直接看到自己当前在线的电脑列表并一键跳转，免去手动复制粘贴地址。
4. **守住主机安全底线**：手机首次从云账号页进入某台电脑主机时，保留 AnY 既有的「首次主机确认」（扫码或桌面弹窗点一次允许），云账号绝不绕过本机执行权限审批。
5. **成本可控且面向演进**：V1 先面向海外/代理网络环境，复用已有台湾 GCP VM（`instance-20261218-032202`，`asia-east1-a`）并降配至 `e2-micro`（1GB 内存，静态公网 IP `35.236.170.212`）；起步零域名采用 `*.35-236-170-212.sslip.io` + Caddy 按需 TLS 并对 HTTPS 设备 Cookie 做 `__Host-` 前缀加固；协议与配置层原生支持后续无缝切换至自有泛域名（`*.relay.<domain>`）及第二批国内可直连中继节点。

---

## 2. 非目标与反目标（Non-Goals & Anti-Goals）

### 非目标（V1 不做）
- **国内免代理直连节点**：V1 仅部署海外（台湾）节点，但控制面与协议预留 `region` 与 `relay_base` 字段，供 V2 接入国内/香港/新加坡节点。
- **自有品牌域名购买与 DNS-01 泛域名证书**：V1 先以零成本 `35-236-170-212.sslip.io` 起步（若实测触发 `sslip.io` 全球 Let's Encrypt 限额，则直接切入自有域名）；中继与控制面通过环境变量 `ANY_RELAY_BASE_DOMAIN` 解耦，日后迁移自有域名接受一次性硬切（旧域名地址失效，手机重新点击账号页在线主机即可）。
- **零知识端到端加密（真 E2EE）**：V1 采用全程 TLS 传输加密（浏览器 ↔ Caddy/中继 HTTPS + 中继 ↔ 本机 WSS）+ 服务端零存储/零日志策略，不重构浏览器前端为 Service Worker 密文隧道。
- **多中继节点集群与分布式会话路由**：V1 为单机内存路由（零依赖 Node.js 单进程 + Caddy），不引入 Redis/NATS；后续扩容按 `region`/节点域名水平扩展。
- **商业化计费与流量套餐系统**：V1 仅内置基础防滥用保护（并发流数、请求体上限、连接速率限制），不实现付费墙。

### 反目标（出现以下情况即视为失败）
- **虚假宣传安全模型**：在不是真 E2EE 的情况下继续在 UI 宣称「端到端加密」，或隐私政策未如实说明流量经中继转发。
- **破坏既有权限边界**：允许云账号会话绕过 `devices.py` 主机授权，或把经中继转发的请求误判为 `_is_local_owner()` 本机管理员。
- **忽略 `sslip.io` 非 PSL 的 Cookie 投毒风险**：未对 HTTPS 设备 Cookie 加固 `__Host-` 前缀，导致第三方 `*.sslip.io` 站点可覆盖登录态。
- **引入重依赖或破坏零依赖核心**：在 `pyproject.toml` 核心依赖引入第三方 Python 库，或要求用户额外安装 `cloudflared` 等外部代理。
- **静默覆写老用户或手动网络配置**：悄悄把升级前已登录的存量用户，或明确选过 `local_only` / `custom_domain` / `direct` 的用户强制切到公网中继。

---

## 3. 架构方案对比（Approaches）

在讨论阶段评估了三种可行路线，并已由用户确认采用 **方案 A（部署于降配后的台湾 GCP VM，先用 `sslip.io` + `__Host-` Cookie 加固起步）**：

| 方案 | 原理简述 | 主要优缺点 | 结论 |
| --- | --- | --- | --- |
| **方案 A：自建轻量化云中继（GCP 单机 + 一机一子域名 HTTPS 隧道）** | 台湾 VM（`e2-micro` + 静态 IP）运行 Caddy（按需 TLS）+ 零依赖 Node.js 轻量中继；AnY 纯 Python 标准库客户端（支持 HTTP 代理）外连 WSS 长连接，按子域名透明透传 HTTP/SSE 到本机 `127.0.0.1:{port}`；起步用 `*.35-236-170-212.sslip.io` + `__Host-any_device` 加固 | 100% 兼容现有 `custom_domain` 与 `pair-device.js`、客户端零新增依赖、可控且直接承接自有域名与国内节点；取舍是传输层为跳段 TLS（非零知识 E2EE），且 `sslip.io` 共享全球 LE 证书限额（撞限额时随时可换自有域名，未来换域名接受一次性硬切） | **已选定** |
| **方案 B：客户端内嵌 `cloudflared` 临时隧道** | 随安装包捆绑 `cloudflared` 拉起免费 `trycloudflare.com` 隧道 | 零服务器与零证书成本，但每次重启换地址、无 SLA 且有隐性限流、全平台安装包暴涨 ~35MB、无法演进至国内节点与商业化 | 淘汰 |
| **方案 C：零知识端到端加密（真 E2EE）中继** | 浏览器端加密所有 HTTP/SSE 请求走加密 WebSocket，中继仅透传密文 | 理论隐私最强，但需 Service Worker 接管整站（iOS Safari 极不稳定），破坏 `HttpOnly` Cookie、游客链接与外部成员端，工程量扩大 5–10 倍 | 淘汰（留作长期研究） |

---

## 4. 系统整体架构与数据流

系统分为三层：**控制面（Supabase）**、**数据面（台湾 GCP VM 中继）**、**客户端（AnY 本地核心 + 桌面/CLI/官网手机页）**。

```text
+-------------------------------------------------------------------+
|                     控制面：Supabase (vyqpldzqagrcmcebrlye)        |
|  - any_cloud.relay_hosts (私有表, service_role only)               |
|  - Edge Function `any-cloud`:                                     |
|      relay_lease      -> 分配/复用稳定 slug + 签发 5 分钟 HMAC 租约 |
|      relay_heartbeat  -> 刷新在线状态 (online_until)               |
|      relay_offline    -> 主动标记下线                              |
|      pair_hosts       -> 手机账号页拉取同账号在线主机列表           |
+-----------------------^-----------------------------^-------------+
                        | HTTPS (Bearer cloud token)  | HTTPS (pair_hosts)
                        |                             |
+-----------------------+-------+             +-------+---------------------+
|  AnY 本机 (Win/macOS/Linux)   |             |  远端浏览器 / 手机 / 协作者   |
|  - bridge/cloud_relay.py      |             |  - pair-device.html 发现主机 |
|    (纯标准库 WSS + 代理支持)   |             |  - 访问 https://<slug>.     |
|  - 转发到 127.0.0.1:{port}    |             |    35-236-170-212.sslip.io  |
|  - web_auth.py 按远端 HTTPS   |             +---------------+-------------+
|    + __Host-any_device 鉴权   |                             | HTTPS (443)
+---------------+---------------+                             v
                | WSS (443) /v1/tunnel        +---------------+-------------+
                +---------------------------->|  台湾 GCP VM (e2-micro)      |
                  (Authorization: Bearer      |  静态 IP: 35.236.170.212     |
                   <5m HMAC lease token>)     |  - Caddy (80/443):          |
                                              |    on_demand_tls -> ask     |
                                              |    127.0.0.1:8081/internal/ |
                                              |    allow-host               |
                                              |  - any-relay (Node, :8080): |
                                              |    内存 slug->tunnel 路由    |
                                              |    HTTP/SSE 多路复用转发     |
                                              +-----------------------------+
```

---

## 5. 各模块详细设计

### 5.1 控制面：Supabase 数据库迁移与 `any-cloud` Edge Function

#### 5.1.1 协议版本与隐私政策更新（用户已确认 2A）
- 同步更新 [static/cloud-privacy.html](../../static/cloud-privacy.html)、[static/cloud-terms.html](../../static/cloud-terms.html) 及官网对应副本，明确告知用户：
  - 启用云中继时，电脑名（设备标签）与中继入口地址会保存在云账号下以供同账号设备发现；
  - 远程访问流量经由 AnY 云中继服务器通过 TLS 加密转发，云端仅做内存转发、**不存储也不记录**任何会议正文、附件、模型密钥或凭证。
- `any-cloud` Edge Function 将默认下发的 `consent_version` 升级为 `"2026-12-relay"`，同时保持对旧版本 `"2026-11-test"` 的向下兼容（已发布的旧版客户端仍可正常登录，但不会自动激活云中继）；官网 `website/pair-device.js` 改为动态读取 `capabilities` 返回的 `consent_version`（保留兜底值）。

#### 5.1.2 数据库迁移（`supabase/migrations/<ts>_any_cloud_relay.sql`）
在私有 schema `any_cloud` 新增表 `any_cloud.relay_hosts`（开启 RLS，无任何公开策略，仅 `service_role` 可操作）：

```sql
create table if not exists any_cloud.relay_hosts (
  account uuid not null references any_cloud.accounts(id) on delete cascade,
  installation uuid not null,
  slug text not null unique,
  region text not null,
  public_url text not null,
  label text not null,
  online_until timestamptz not null default to_timestamp(0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (account, installation)
);
```

- **稳定 `slug` 生成规则**：每台 `(account, installation)` 首次申请租约时由服务端生成 12 位小写字母数字随机串（`^[a-z0-9]{12}$`，约 62 位熵，避免可枚举与信息泄漏），此后复用同一 `slug`，保证用户手机上的设备 Cookie、已保存主机历史与二维码在电脑重启后持续有效。
- **权限与撤销联动**：新增 `public.any_cloud_relay(p_action text, p_token text, p_data jsonb)`（`security definer set search_path = ''`，仅授权 `service_role`）：
  - 所有操作均先按 `any_cloud.devices` 校验 `p_token`（`revoked_at is null and expires_at > now()`），一旦该桌面设备在云账号中被下线，立即无法续租；
  - `lease`：UPSERT `(account, installation)`，更新 `label`、`region`、`public_url`、`online_until = now() + interval '150 seconds'`，返回 `{ account, installation, slug, label }`；
  - `heartbeat`：刷新 `online_until = now() + interval '150 seconds'` 与 `label`；
  - `offline`：将 `online_until = to_timestamp(0)`；
  - `list_hosts`：返回同一 `account` 下未撤销设备对应的桌面主机列表（按 `online desc, updated_at desc` 排序，含 `id`(=`installation`)、`label`、`public_url`、`region`、`online`(=`online_until > now()`)、`last_seen`）。
- **兼容 PGlite 本地测试**：不依赖 `auth.users`，可直接在 `tests/cloud_account_integration.mjs` 中完整执行迁移与端到端校验。

#### 5.1.3 `any-cloud` Edge Function 新增 Action
新增环境变量（配置在 Supabase Edge Function Secrets，本地测试可注入）：
- `ANY_RELAY_SIGNING_SECRET`（至少 32 字节随机密钥，与台湾 VM 的 `any-relay` 共享）；
- `ANY_RELAY_BASE_DOMAIN`（V1 为 `35-236-170-212.sslip.io`；未来换自有域名改此变量即可）；
- `ANY_RELAY_REGION`（V1 为 `tw-asia-east1`）；
- `ANY_RELAY_CONTROL_URL`（可选覆盖，默认 `wss://<ANY_RELAY_BASE_DOMAIN>/v1/tunnel`）。

当 `ANY_RELAY_SIGNING_SECRET` 和 `ANY_RELAY_BASE_DOMAIN` 均已配置时：
- `capabilities` 返回新增字段：`relay: true`、`relay_regions: [region]`（未配置时 `relay: false`）。
- `relay_lease`（需桌面 `Bearer` token）：
  - 调用 `any_cloud_relay('lease', ...)` 分配/复用 `slug`，拼出 `public_url = "https://" + slug + "." + baseDomain`；
  - **工程决策（由 AI 选定）**：签发 **5 分钟短期 HMAC-SHA256 租约令牌**（客户端每 2.5 分钟自动无感续租），在不增加 Supabase → 中继反向 Webhook 复杂度的前提下，将单台桌面设备在云账号被下线后的中继失效上限控制在 ≤5 分钟（同时本地 `devices.py` 与 5 秒轮询的 `cloud_host` 恢复纪元仍然实时守护主机权限）。
  - 令牌格式 `<base64url(json_payload)>.<base64url(hmac_sha256)>`：
    ```json
    {
      "v": 1,
      "slug": "a7k9m2p4x8q1",
      "acc": "<account_uuid>",
      "ins": "<installation_uuid>",
      "reg": "tw-asia-east1",
      "exp": 1797661000
    }
    ```
  - 返回 `{ slug, public_url, tunnel_url, region, lease_token, expires_in: 300, renew_after: 150, heartbeat_interval: 60 }`。
- `relay_heartbeat`（需桌面 `Bearer` token）：更新在线状态与设备名，返回 `{ ok: true, online_until }`。
- `relay_offline`（需桌面 `Bearer` token）：立即标记下线，返回 `{ ok: true }`。
- `pair_hosts`（加入 `mobileActions`，允许 `pairPage.origin` CORS，需手机 `Bearer` token）：调用 `any_cloud_relay('list_hosts', ...)` 返回 `{ hosts: [...] }`。

---

### 5.2 数据面：零依赖 Node.js 轻量化云中继服务（`cloud/relay/`）+ Caddy

代码放在仓库内独立目录 `cloud/relay/`（Node.js 22+ 纯 ESM，仅用内置 `node:http` / `node:crypto` / `node:net`，**零 `node_modules` 第三方依赖**，既能在本机 Windows 与 CI 直接跑 `node --test` 及真实 Python 端到端联调，也能在台湾 `e2-micro` 上以 <50MB 内存稳定常驻）。

#### 5.2.1 端口、域名路由与证书策略
- **Caddy（公网 `:80` / `:443`）**：
  - 控制域名 `35-236-170-212.sslip.io`：反向代理 `/v1/tunnel` 与 `/healthz` 到 `127.0.0.1:8080`。
  - 泛主机站点 `https://`（匹配任意 `*.35-236-170-212.sslip.io`）：开启 `tls { on_demand }`，全局 `on_demand_tls { ask http://127.0.0.1:8081/internal/allow-host }`，将匹配到的请求反向代理到 `127.0.0.1:8080`，禁用响应缓冲（`flush_interval -1`）以保证 SSE 零延迟实时推送。
- **防证书滥用闸门（`127.0.0.1:8081/internal/allow-host`）**：
  - **工程决策（由 AI 选定）**：仅监听本机回环 `127.0.0.1:8081`，不依赖 Supabase 查询。仅对以下两类域名返回 `200 OK`，其余一律 `403 Forbidden`：
    1. 精确等于 `ANY_RELAY_BASE_DOMAIN`（控制端点）；
    2. 匹配 `^[a-z0-9]{12}\.<ANY_RELAY_BASE_DOMAIN>$` 且该 `slug` 当前有活跃隧道在线（或处于 5 分钟断线重连宽限期内）。
  - 因为 Caddy 会把已签发证书持久化在 `/var/lib/caddy`（90 天有效），主机首次连接并预热后，即便之后离线，浏览器访问依然能完成 TLS 握手并看到友好的 `503` 中文离线提示页；仅对从未签过证书或证书已失效的离线主机接受直接 TLS 拒绝（若未来切到自有域名 DNS-01 泛证书，此限制自然消失）。
  - **证书限额兜底**：若实测部署阶段 `sslip.io` 触发 Let's Encrypt 全球配额导致无法签发证书，立即提示并可零代码切至自有域名（改 `ANY_RELAY_BASE_DOMAIN` + Caddy Cloudflare DNS-01 泛证书）。

#### 5.2.2 隧道多路复用协议（WSS + 精简二进制帧）
在单条 WSS（RFC 6455 binary messages）连接上运行极简多路复用协议，确保 AnY 纯 Python 标准库客户端易于实现，且原生支持 SSE 流式推送和大文件上传下载：

- **帧格式**：大端序 9 字节头 + 变长载荷（单帧载荷上限 `64 KiB`）：
  `type (uint8) | stream_id (uint32) | payload_len (uint32) | payload (bytes)`
- **帧类型**：
  - `0x01 REQ_HEAD`（Relay → Host）：JSON `{ method, path, headers: [[k, v], ...], remote_ip, host }`
  - `0x02 REQ_BODY`（Relay → Host）：请求体分片字节
  - `0x03 REQ_END`（Relay → Host）：请求体结束
  - `0x04 RESP_HEAD`（Host → Relay）：JSON `{ status, headers: [[k, v], ...] }`
  - `0x05 RESP_BODY`（Host → Relay）：响应体分片字节（SSE 每次收到即 `Flush()`）
  - `0x06 RESP_END`（Host → Relay）：响应结束
  - `0x07 STREAM_RESET`（双向）：异常中断/取消流（浏览器关闭 SSE 标签页时 Relay 立即发 `STREAM_RESET`，本机立即关闭对应本地 TCP 连接释放 `sse_hub` 槽位）
  - `0x08 PING` / `0x09 PONG`（双向）：25 秒心跳保活，超时 60 秒断链清理
  - `0x0A LEASE_RENEW`（Host → Relay）：发送新的 5 分钟 HMAC `lease_token` 在线续租，不中断现有 SSE/HTTP 流；Relay 校验合法后回 `0x0B LEASE_ACK`，租约过期未续则主动断开隧道
  - `0x0C WINDOW_UPDATE`（双向，4 字节 `uint32` 增量）：每流 512 KiB 接收窗口流控，防止慢客户端或大文件上传/下载撑爆 `e2-micro` 的 1GB 内存

#### 5.2.3 HTTP 透传与安全规则
- **严格覆写代理头**：Relay 向 Host 发送 `REQ_HEAD` 前，先剥离客户端伪造的 `Forwarded`、`X-Forwarded-For`、`X-Forwarded-Host`、`X-Forwarded-Proto`、`X-Real-IP` 及 hop-by-hop 头（`Connection`、`Keep-Alive`、`Upgrade`、`Transfer-Encoding` 等），再注入真实的：
  - `X-Forwarded-Proto: https`
  - `X-Forwarded-Host: <slug>.<base_domain>`
  - `X-Forwarded-For: <real_client_ip>`
  确保 AnY 侧 [web_auth.py](../../bridge/web_auth.py#L73-L113) 稳定识别为「远端 HTTPS 访问」，绝不误判为 `_is_local_owner()`。
- **主机离线友好页**：当浏览器访问当前离线（或不存在）的 `<slug>` 时，返回 `503 Service Unavailable`（对浏览器返回简洁中文 HTML 提示页「该 AnY 主机当前不在线，请确认电脑已开机并打开 AnY」；对 `/api/` 返回 JSON `{"error": "host_offline"}`），不泄露任何内部状态。
- **资源与滥用护栏**（面向 `e2-micro` 1GB 内存设计）：
  - 单主机最大并发流 `64`（与 `BoundedServer.max_workers` 对齐）；
  - 单请求体上限 `64 MiB` 流式转发，单请求头总大小上限 `32 KiB`；
  - 全局最大同时在线主机数与每 IP 连接速率限制可由环境变量配置（默认 `MAX_HOSTS=500`）；
  - 同 `slug` 新连接鉴权通过后，优雅顶掉旧死连接（解决电脑休眠唤醒后旧 TCP 半开卡死问题）；
  - 日志严禁打印 `Authorization`、`Cookie`、`X-RT-Token`、查询参数及任何请求/响应正文。

---

### 5.3 客户端：Cookie 安全加固、本地隧道、网络设置与多端同步

#### 5.3.1 HTTPS 设备 Cookie `__Host-` 前缀加固（用户已确认 1A）
为彻底免疫 `sslip.io` 非 PSL 带来的第三方同站 Cookie 投毒风险，改造 [bridge/web_auth.py](../../bridge/web_auth.py) 与 [bridge/cli_remote.py](../../bridge/cli_remote.py)：
- `_cookies()`：改为「同名 Cookie 保留首次出现值」（符合 RFC 6265 中浏览器将更精确的主机级 Cookie 排在前面的规范，防止尾部宽域 Cookie 覆盖）；
- `_device_cookie_header()`：
  - 当 `self._https()` 为真时，下发 `__Host-any_device=<token>; HttpOnly; SameSite=Lax; Path=/; Secure; ...`（无 `Domain` 属性，浏览器强制绑定到精确子域名，任何 `evil.sslip.io` 均无法伪造或覆盖）；
  - 当为普通 HTTP（如局域网 `:8766`）时，保持原有 `any_device=<token>`，不影响局域网免证书访问。
- `_device_cookie_info()`：
  - 当 `self._https()` 为真且请求 Host 位于共享动态域名（如 `.sslip.io`）时，**仅接受** `__Host-any_device`（绝不回退读取普通 `any_device`，彻底杜绝 Cookie 覆盖）；
  - 在其他 HTTPS 站点（如已有 Tailscale Serve / 用户自定义域名）上，优先读取 `__Host-any_device`，兼容回退读取旧 `any_device` / `cojam_device`，不打断老用户已有登录态；
  - 普通 HTTP 场景保持读取 `any_device` / `cojam_device`。
- `bridge/cli_remote.py`：在请求 `https://` 主机时同时带上 `X-RT-Token` 与 `__Host-any_device` Cookie（普通 HTTP 保持 `any_device`）。

#### 5.3.2 纯标准库隧道客户端（`bridge/cloud_relay.py`）
- **零外部依赖 + HTTP/HTTPS 代理支持（工程决策，由 AI 选定）**：
  - 使用 Python 3.11+ 标准库 `ssl`、`socket`、`struct`、`hashlib`、`base64`、`json`、`threading`、`urllib.request.getproxies`、`urllib.request.proxy_bypass` 实现 RFC 6455 WSS 客户端与二进制帧多路复用器；
  - **原生支持 `HTTP CONNECT` 代理**：自动读取 `HTTPS_PROXY` / `HTTP_PROXY` / `NO_PROXY` 以及 Windows 注册表 / macOS 系统代理设置（与 `bridge/cloud_account.py` 的 `urllib` 保持完全一致的出网行为），避免使用 Clash/v2ray 等非 TUN HTTP 代理的用户出现「能登录 Supabase 却连不上云中继」的问题。
  - 允许测试环境变量 `ANY_TEST_RELAY_INSECURE` 仅在回环 `127.0.0.1` 自动化测试时跳过证书校验。
- **本地桥接**：收到 `REQ_HEAD` 后，在工作线程中直连 `127.0.0.1:{local_port}`，使用原始 HTTP/1.1 发送请求头与流式请求体（带 `Connection: close`），增量读取响应头与响应体（支持 `Content-Length`、`Transfer-Encoding: chunked` 与关闭流）并立刻通过 `RESP_HEAD` / `RESP_BODY` 回传。遇到 `STREAM_RESET` 立即关闭对应本地 socket。
- **生命周期与自动重连**：
  - 由 `bridge/web.py` 在启动时拉起后台管理器线程（随 `cloud_stop` 退出），响应登录/登出与网络模式切换事件；
  - 断线指数退避重连：`1s -> 2s -> 5s -> 10s -> 30s`（加随机抖动）；租约每 2.5 分钟通过 `LEASE_RENEW` 无缝续期；每 60 秒发一次 `relay_heartbeat`；
  - **首次 TLS 证书预热**：隧道建连后在后台发起一次轻量 `HEAD https://<slug>.<base_domain>/api/health`（同样走代理配置），触发 Caddy 提前签发并缓存证书，用户随后用手机扫码秒开；
  - **状态快照 API**：`cloud_relay.status()` 返回 `{ enabled, state, public_url, slug, region, last_error, connected_at }`（`state`：`disabled | signed_out | connecting | connected | reconnecting | error`）。

#### 5.3.3 网络模式状态机与兼容规则（`bridge/network_settings.py`）
- `network_settings.json` 增加 `mode_explicit: bool`（区分「未手动改过的默认档」和「用户明确保存过的模式」）；`cloud-account.json` 记录本次登录时同意的 `consent_version`（旧版存量登录文件无该字段）。
- **自动启用规则（用户已确认 2A）**：
  - **新登录用户**（同意 `"2026-12-relay"` 完成登录时）：若 `network_settings.json` 不存在或 `mode == "direct"` 且 `mode_explicit` 不为 `True`，自动将网络模式设为 `mode = "cloud_relay"`, `mode_explicit = False` 并立即建连；
  - **升级前已登录的存量用户**（无新版 `consent_version`）：升级后保持原网络模式不变，不静默暴露到公网；在「设置 → 网络与访问」展示一键启用云中继的引导按钮（点击保存即切换并开启）；
  - **已明确选过 `local_only` / `custom_domain` / 手动 `direct` 的用户**：`mode_explicit = True`，登录时绝不覆盖其设置。
- **监听器与登出行为（工程决策，由 AI 选定）**：
  - `cloud_relay` 模式下，`RemoteListeners` 保持局域网（`:8766`）与 Tailscale（`:8767`）监听开启（与 `custom_domain` 完全一致，避免已有局域网/Tailscale 配对设备断连）；
  - 当 **自动启用（`mode_explicit = False`）** 的用户退出云账号或收到 `401 signed_out` 时，停止隧道并自动退回 `direct`；
  - 当 **明确选择（`mode_explicit = True`）** `cloud_relay` 的用户退出云账号或收到 `401 signed_out` 时，停止隧道并保留 `mode = "cloud_relay"`（此时 `preferred_public_base` 为空串，界面提示「请重新登录云账号以恢复云中继」，不悄悄退回局域网 IP，重新登录后自动恢复）。
- `save(mode="cloud_relay")` 校验：未登录云账号时返回 `400` 提示先登录；已登录时保存 `mode = "cloud_relay"`、`mode_explicit = True` 并触发 `cloud_relay.refresh()`。
- `preferred_public_base(...)`：有效模式为 `cloud_relay` 且已登录时，优先返回当前（或最近一次稳定）`relay_url`，避免短暂重连期间二维码闪退成局域网 IP。
- `cloud_relay` 模式文案更新为诚实表述：
  - 标题：`AnY 加密云中继`
  - 描述：`免配置公网直连：登录云账号自动获得专属 HTTPS 入口，全程 TLS 加密转发且云端不保存任何会话与文件，不暴露设备名与内网 IP。`

#### 5.3.4 多端与跨平台同步覆盖
遵循仓库同步约定，所有入口共用同一后端状态与语义：
1. **桌面 Web UI（Windows / macOS / Linux / 便携版共用）**：
   - `static/app/settings-center.js`：「设置 → 网络与访问」解锁 `cloud_relay` 卡片，显示实时连接状态徽标（已连接 / 连接中 / 重连中 / 需登录）、专属 HTTPS 地址 + 复制按钮 + 手动重连按钮；对升级前已登录的存量用户展示一键开启云中继提示条；监听 `any:cloud-account-changed` 实时刷新；
   - `static/app/device-pairing.js` & `static/connections.js`：「连接我的主机」二维码、快捷连接码、游客邀请链接、外部成员配置自动采用云中继 `preferred_public_base`。
2. **CLI 与终端界面（`bridge/cli.py`, `bridge/terminal_commands.py`）**：
   - `any network mode cloud_relay` 正式可用；
   - `any network status` / `any status` 输出云中继连接状态、区域与专属入口地址；
   - 终端快捷命令同步展示云中继状态。
3. **官网手机账号页（`website/pair-device.html`, `website/pair-device.js`）**：
   - 登录后在「会议室」区域调用 `pair_hosts` 展示「我的在线主机」列表（显示电脑名称、在线状态点、一键「进入主机」按钮）；
   - 点击「进入主机」直接跳转到 `https://<slug>.<base_domain>/` 并记入本地历史；首次访问按 AnY 既有流程由主机扫码或弹窗一键批准，之后靠 `__Host-any_device` Cookie 免登直进；
   - 保留现有「使用连接链接」折叠区作为兼容兜底；`consent_version` 改为读取 `capabilities` 动态值。
4. **打包与运行环境（Windows 安装包/MSIX/便携版、macOS arm64 & Intel DMG/Python、Linux/CLI）**：
   - 新增逻辑全部在 `bridge/`、`static/` 与 `website/`，无 Electron 主进程/IPC 变更，**不需要提升 `RUNTIME_ABI`**，无新增第三方包。

---

### 5.4 台湾 GCP VM 改造与部署方案

目标实例：`any-cloud-lugen4570` / `asia-east1-a` / `instance-20261218-032202`（当前 `e2-standard-2`，临时 IP `35.236.170.212`）。

- **既有负载确认**：该 VM 为本轮之前新创建的测试实例，目前仅安装 `tailscaled`，无业务占用 TCP `80`/`443`，可接受短暂停机降配，`e2-micro`（1GB RAM）足以同时承载 `tailscaled` + Caddy + Node.js `any-relay`（合计常驻内存 ~100MB）。

部署顺序（所有变更命令按 `gcloud` 安全规范逐条验证后执行）：
1. **固定静态公网 IP**：在 `asia-east1` 将 `35.236.170.212` 保留为静态区域地址（`any-relay-tw-ip`），避免停机降配或重启后 IP 变更。
2. **修复管理 SSH 入口并保留现有 Tailscale**：使用有效 Linux 用户名（如 `anyadmin`）通过 GCP 元数据/OS Login 确认免障 SSH + `sudo` 权限，不动既有 `tailscaled` 服务。
3. **降配省成本**：停止实例 → `set-machine-type e2-micro`（约 \$7–8/月，较 `e2-standard-2` 节省 >80%）→ 启动实例并核对公网 IP 仍为 `35.236.170.212`。
4. **配置防火墙**：给实例打上网络标签 `any-relay`，创建仅针对该标签放行 `tcp:80,tcp:443` 的入站防火墙规则（`any-relay-https`），不暴露 `8080`/`8081`。
5. **部署 Caddy + `any-relay`**：
   - 将 `cloud/relay/` 零依赖 `.mjs` 文件部署至 `/opt/any-relay/`（VM 安装 Node.js 22 LTS）；
   - 生成 32 字节随机 `ANY_RELAY_SIGNING_SECRET`，分别写入 VM `/etc/any-relay/env`（权限 `0600`）与 Supabase Edge Function Secrets（`ANY_RELAY_SIGNING_SECRET`、`ANY_RELAY_BASE_DOMAIN=35-236-170-212.sslip.io`、`ANY_RELAY_REGION=tw-asia-east1`）；
   - 配置 `systemd` 托管 `any-relay.service` 与 `caddy.service`（开机自启 + 自动重启 + 内存上限保护）。

---

## 6. 测试与验收标准

1. **中继服务端单测与集成测试（`cloud/relay/`，`node --test`）**：
   - 5 分钟 HMAC 租约签发/验签/续租/过期/非法 slug 拒绝；
   - `allow-host` 闸门仅放行控制域名与活跃 slug；
   - 多路复用并发 HTTP 请求、SSE 流式实时推送与浏览器断连 `STREAM_RESET` 清理、大请求体/流控背压、同 slug 断线重连顶号、离线 503 响应。
2. **Supabase + Python 端到端集成测试**：
   - 扩展 `tests/cloud_account_integration.mjs`：验证新版与旧版 `consent_version` 兼容、`relay_lease` 稳定 slug 分配、`relay_heartbeat` / `relay_offline`、撤销设备后拒发租约、`pair_hosts` 账号隔离。
   - 新增 Python 单元测试 `tests/test_cloud_relay.py`：本地起模拟 WSS 中继（含 `HTTP CONNECT` 代理用例）+ 真实 `BoundedServer`，端到端验证 HTTP GET/POST、`__Host-any_device` Cookie 与 `sslip.io` 防投毒隔离、`_is_local_owner() == False`、SSE 实时事件、断线退避重连、新登录自动启用 vs 存量用户不静默开启 vs 显式登出保留 `cloud_relay` 不回落局域网 IP。
   - 扩展 `tests/test_devices.py` / `tests/test_harness_ui.py` / CLI 测试：验证 `network_settings` 新模式保存、状态快照、UI 卡片渲染与 `any network mode cloud_relay`。
3. **线上真机端到端验收**：
   - 台湾 `e2-micro` 上 `https://35-236-170-212.sslip.io/healthz` 返回 200；
   - 本机 AnY 登录云账号后自动连上云中继，拿到 `https://<slug>.35-236-170-212.sslip.io`；
   - 手机或外部浏览器通过 `pair-device.html` 看到在线电脑 → 点击进入 → 触发一次主机确认 → 批准后验证 `__Host-any_device` 生效、正常收发消息、触发 AI 实时 SSE 输出、发一条游客邀请链接并在无痕窗口验证可用。

---

## 7. 留给实现阶段决定的细节（Left to the Builder）

- Node.js 中继内部模块拆分与轻量健康指标字段；
- Python `bridge/cloud_relay.py` 内部线程模型与局部缓存数据结构；
- Caddyfile 的细粒度日志轮转与超时参数；
- 官网手机页「我的在线主机」卡片与桌面存量用户引导条的具体样式排版（沿用现有 CSS 风格）。
