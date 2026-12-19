# AnY Cloud Relay V1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and deploy AnY's zero-config Cloud Relay V1 so ordinary users who sign into their AnY Cloud Account automatically obtain an opaque per-host HTTPS relay URL (`https://<slug>.35-236-170-212.sslip.io`) that works identically to `custom_domain`, with one-tap host discovery on the mobile account page and zero extra client dependencies.

**Architecture:** Supabase (`any_cloud.relay_hosts` + `any-cloud` Edge Function) serves as the control plane, assigning stable 12-char alphanumeric slugs per `(account, installation)`, minting 5-minute HMAC-SHA256 lease tokens, and listing online hosts for mobile `pair-device.html`. A zero-dependency Node.js 22+ relay server (`cloud/relay/`) behind Caddy (`on_demand_tls` gated by loopback `/internal/allow-host`) runs on the downsized Taiwan GCP VM (`e2-micro`, static IP `35.236.170.212`), multiplexing HTTP + SSE streams over a single WSS tunnel to AnY's pure-Python-stdlib client (`bridge/cloud_relay.py`), while `bridge/web_auth.py` hardens HTTPS cookies with `__Host-any_device` against `sslip.io` cookie tossing.

**Tech Stack:** PostgreSQL / Supabase Edge Functions (Deno/TypeScript), Node.js 22+ zero-dependency ESM (`node:http`, `node:crypto`, `node:net`, `node:test`), Caddy 2 (`on_demand_tls`), Python 3.11+ stdlib (`ssl`, `socket`, `struct`, `threading`, `urllib.request`), vanilla HTML/CSS/JS, GCP Compute Engine (`gcloud` CLI).

**Spec:** [docs/superpowers/specs/2026-12-19-cloud-relay-design.md](../specs/2026-12-19-cloud-relay-design.md)

## Global Constraints

- `pyproject.toml` core `dependencies` MUST remain `[]` (zero third-party runtime dependencies in `bridge/`).
- `cloud/relay/` MUST remain zero-dependency Node.js 22+ ESM (no `node_modules`).
- `any_cloud.*` tables MUST enable RLS with zero public policies; RPCs in `public` MUST grant `EXECUTE` only to `service_role` (revoked from `public`, `anon`, `authenticated`) and remain PGlite-compatible (never query `auth.users`).
- Never claim zero-knowledge E2EE in UI or policy copy; use honest copy ("全程 TLS 加密转发且云端不保存任何会话与文件").
- Never bypass `devices.py` host authorization or mark relay-forwarded traffic as `_is_local_owner()`.
- Do not bump `RUNTIME_ABI` (no Electron main/preload IPC changes).
- Run Python tests one file per process (`cd tests && python -m unittest <module>`).
- Synchronize Desktop Web UI, CLI, Terminal UI, and Mobile Account Page; preserve unrelated uncommitted files in `d:\AnY-source`.

## Review Focus

1. **`.sslip.io` cookie tossing / duplicate `Cookie` header:** `Cookie: any_device=attacker; __Host-any_device=real` and `Cookie: any_device=real; any_device=attacker` must never allow a wide-domain `any_device` cookie to shadow or authenticate on `.sslip.io` HTTPS hosts. *(Pinned in Task 3)*
2. **Sleep-wake half-open tunnel takeover:** A laptop waking from sleep and reconnecting with the same `slug` before the dead socket's 60s ping timeout must immediately replace the old tunnel without rejecting or leaking streams. *(Pinned in Task 2)*
3. **Browser SSE tab disconnect (`STREAM_RESET` cleanup):** Aborting an active `/events` SSE request on the relay must immediately send `STREAM_RESET` to Python and close the local `127.0.0.1` TCP socket so `BoundedServer` / `sse_hub` does not leak worker slots. *(Pinned in Task 4)*
4. **Non-TUN HTTP proxy (`HTTPS_PROXY` / OS proxy) + local loopback bypass:** `bridge/cloud_relay.py` must tunnel WSS through `HTTP CONNECT` to the remote relay while connecting directly (never via proxy) to `127.0.0.1:{local_port}`. *(Pinned in Task 4)*
5. **Upgraded legacy signed-in user vs new consent auto-activation (2A) & explicit logout fail-safe:** An existing `cloud-account.json` without `consent_version: "2026-12-relay"` must NOT auto-activate `cloud_relay`; and an explicit `cloud_relay` user receiving `401 signed_out` must stop the tunnel and return `preferred_public_base == ""` instead of leaking LAN IP. *(Pinned in Task 5)*

---

## File Structure

| Path | Action | Responsibility |
| --- | --- | --- |
| `supabase/migrations/20261219120000_any_cloud_relay.sql` | Create | Private `any_cloud.relay_hosts` table + `service_role`-only `public.any_cloud_relay` RPC |
| `supabase/functions/any-cloud/index.ts` | Modify | Dual `consent_version` (`2026-12-relay` + `2026-11-test`), HMAC lease minting, `relay_lease`/`relay_heartbeat`/`relay_offline`/`pair_hosts` |
| `static/cloud-privacy.html`, `static/cloud-terms.html` | Modify | Honest Cloud Relay TLS forwarding & zero-storage disclosure |
| `cloud/relay/protocol.mjs` | Create | 9-byte binary mux framing (`0x01`–`0x0C`) + HMAC-SHA256 lease verification |
| `cloud/relay/ws.mjs` | Create | Zero-dep RFC 6455 WebSocket server upgrade & binary frame transport |
| `cloud/relay/server.mjs` | Create | `createRelayServer(config)`: HTTP/SSE ingress, WSS tunnel registry, `/internal/allow-host`, 512 KiB flow control, 503 offline page |
| `cloud/relay/index.mjs` | Create | Process entrypoint reading `ANY_RELAY_*` environment variables |
| `cloud/relay/deploy/Caddyfile`, `any-relay.service` | Create | Production Caddy `on_demand_tls` & systemd unit templates |
| `cloud/relay/relay.test.mjs` | Create | `node --test` unit & integration suite for relay server |
| `bridge/web_auth.py` | Modify | First-value-wins `_cookies()`, `__Host-any_device` issuance on HTTPS, strict `.sslip.io` read rule |
| `bridge/cli_remote.py` | Modify | Send `__Host-any_device` on `https://` remote calls |
| `bridge/cloud_relay.py` | Create | Pure-stdlib WSS tunnel client with `HTTP CONNECT` proxy support, local HTTP/SSE bridge, lease renew, heartbeat, TLS prewarm |
| `bridge/cloud_account.py` | Modify | Persist `consent_version`, internal relay control-plane helpers, login/logout/401 hooks |
| `bridge/network_settings.py` | Modify | `mode_explicit` state machine, 2A auto-activate & sign-out rules, `cloud_relay` availability & honest copy |
| `bridge/web.py`, `bridge/routes/devices.py`, `bridge/routes/system.py` | Modify | Start `cloud_relay` monitor, expose relay snapshot, reconnect endpoint |
| `static/app/settings-center.js`, `static/app/settings.css`, `static/app/device-pairing.js` | Modify | Unlock Cloud Relay UI card, status/copy/reconnect controls, legacy opt-in banner |
| `bridge/cli.py`, `bridge/terminal_commands.py` | Modify | `any network mode cloud_relay`, status display in CLI & TUI |
| `website/pair-device.html`, `website/pair-device.js`, `website/pair-device.css` | Modify | Dynamic `consent_version`, `pair_hosts` online host list & one-tap entry |
| `tests/test_cloud_relay.py` | Create | Real relay + `BoundedServer` E2E tests (HTTP, SSE, proxy, network state machine) |
| `tests/test_devices.py`, `tests/test_harness_ui.py`, `tests/test_cli_account.py`, `tests/cloud_account_integration.mjs` | Modify | Extend unit, UI, CLI, and Supabase E2E suites |
| `docs/CLOUD_ACCOUNT.md` | Modify | Document Cloud Relay V1 architecture, cookie hardening, and ops |

---

### Task 1: Supabase Control Plane, Policy Copy & Dual Consent Compatibility

**Files:**
- Create: `supabase/migrations/20261219120000_any_cloud_relay.sql`
- Modify: `supabase/functions/any-cloud/index.ts`
- Modify: `static/cloud-privacy.html`
- Modify: `static/cloud-terms.html`
- Test: `tests/cloud_account_integration.mjs`

**Interfaces:**
- Produces (SQL RPC, `service_role` only):
  `public.any_cloud_relay(p_action text, p_token text, p_data jsonb) returns jsonb`
  - `p_action = 'lease'`: `p_data = { region, base_domain, label? }` → `{ account, installation, slug, label, public_url, online_until }`
  - `p_action = 'heartbeat'`: `p_data = { label? }` → `{ ok: true, online_until }`
  - `p_action = 'offline'`: `p_data = {}` → `{ ok: true }`
  - `p_action = 'list_hosts'`: `p_data = {}` → `{ hosts: [{ id, label, public_url, region, online, last_seen }] }`
- Produces (`any-cloud` Edge Function HTTP JSON actions):
  - `capabilities` → adds `relay: boolean`, `relay_regions: string[]`, `consent_version: "2026-12-relay"` (still accepts `"2026-11-test"` for legacy clients)
  - `relay_lease` (Bearer token) → `{ slug, public_url, tunnel_url, region, lease_token, expires_in: 300, renew_after: 150, heartbeat_interval: 60 }`
  - `relay_heartbeat` (Bearer token) → `{ ok: true, online_until }`
  - `relay_offline` (Bearer token) → `{ ok: true }`
  - `pair_hosts` (mobile CORS + Bearer token) → `{ hosts: [...] }`
  - `lease_token` format: `<base64url(JSON)>.<base64url(HMAC-SHA256(secret, payload_b64))>` where JSON is `{ v: 1, slug, acc, ins, reg, exp }` (`exp = now + 300`).

- [ ] **Step 1: Add failing E2E assertions to `tests/cloud_account_integration.mjs`**

Load `supabase/migrations/20261219120000_any_cloud_relay.sql` into PGlite, assert `anon`/`authenticated` cannot execute `public.any_cloud_relay(text,text,jsonb)`, inject `ANY_RELAY_SIGNING_SECRET`, `ANY_RELAY_BASE_DOMAIN=relay.test.local`, `ANY_RELAY_REGION=tw-asia-east1` into Deno env, and assert:
1. `capabilities` returns `relay: true`, `relay_regions: ['tw-asia-east1']`, `consent_version: '2026-12-relay'`.
2. Legacy `consent: '2026-11-test'` is still accepted on `oauth_start` / `email_send`.
3. `relay_lease` returns a 12-char `[a-z0-9]{12}` slug, `public_url === 'https://<slug>.relay.test.local'`, `tunnel_url === 'wss://relay.test.local/v1/tunnel'`, `expires_in === 300`, `renew_after === 150`, valid HMAC-SHA256 `lease_token`, and calling `relay_lease` twice for the same desktop returns the exact same `slug`.
4. `pair_hosts` from a mobile device on the same account returns that host with `online: true`; a different account receives `hosts: []`.
5. `relay_offline` flips `online: false`; revoking the desktop device causes `relay_lease` and `relay_heartbeat` to return `401 { error: 'signed_out' }` and hides the revoked device from `pair_hosts`.

- [ ] **Step 2: Run integration test to verify it fails**

Run: `cd d:\AnY-source; $env:ANY_CLOUD_TEST_DENO='D:\AnY-source\.test-tmp\cloud-tools\node_modules\@deno\win32-x64\deno.exe'; node tests/cloud_account_integration.mjs`
Expected: FAIL with missing migration file `20261219120000_any_cloud_relay.sql`.

- [ ] **Step 3: Create `supabase/migrations/20261219120000_any_cloud_relay.sql`**

Create `any_cloud.relay_hosts` with RLS enabled and no policies, plus `public.any_cloud_relay(p_action text, p_token text, p_data jsonb)` (`security definer set search_path = ''`, revoked from `public, anon, authenticated`, granted to `service_role`). Generate `slug` via `substr(encode(any_cloud.digest(gen_random_uuid()::text || clock_timestamp()::text), 'hex'), 1, 12)` (or retry loop on unique collision) using base36/hex lowercase `[a-z0-9]{12}`, and join `any_cloud.devices` in `list_hosts` so revoked/expired desktop devices are excluded.

- [ ] **Step 4: Update `supabase/functions/any-cloud/index.ts`, `static/cloud-privacy.html`, and `static/cloud-terms.html`**

In `supabase/functions/any-cloud/index.ts`:
- Set `consentVersion = "2026-12-relay"` and `acceptedConsents = new Set(["2026-12-relay", "2026-11-test"])`.
- Read `ANY_RELAY_SIGNING_SECRET` (>= 32 chars), `ANY_RELAY_BASE_DOMAIN`, `ANY_RELAY_REGION` (default `"tw-asia-east1"`), and optional `ANY_RELAY_CONTROL_URL`.
- Implement `signRelayLease(payload)` using `crypto.subtle` HMAC-SHA256 + base64url encoding.
- Add `pair_hosts` to `mobileActions` and implement `relay_lease`, `relay_heartbeat`, `relay_offline`, and `hosts` handlers calling `rpc("any_cloud_relay", ...)`.
- Update `static/cloud-privacy.html` and `static/cloud-terms.html` to clearly disclose Cloud Relay TLS forwarding, device label/URL storage for host discovery, and zero server-side storage/logging of messages, files, or keys.

- [ ] **Step 5: Run E2E integration suite to verify it passes**

Run: `cd d:\AnY-source; $env:ANY_CLOUD_TEST_DENO='D:\AnY-source\.test-tmp\cloud-tools\node_modules\@deno\win32-x64\deno.exe'; node tests/cloud_account_integration.mjs`
Expected: Exit code 0, all 5 E2E suites + new relay assertions PASS.

- [ ] **Step 6: Commit**

```powershell
git -C d:\AnY-source add supabase/migrations/20261219120000_any_cloud_relay.sql supabase/functions/any-cloud/index.ts static/cloud-privacy.html static/cloud-terms.html tests/cloud_account_integration.mjs
git -C d:\AnY-source commit -m "feat(cloud): add Supabase relay control plane and updated consent policy"
```

---

### Task 2: Zero-Dependency Node.js Cloud Relay Server (`cloud/relay/`)

**Files:**
- Create: `cloud/relay/protocol.mjs`
- Create: `cloud/relay/ws.mjs`
- Create: `cloud/relay/server.mjs`
- Create: `cloud/relay/index.mjs`
- Create: `cloud/relay/deploy/Caddyfile`
- Create: `cloud/relay/deploy/any-relay.service`
- Test: `cloud/relay/relay.test.mjs`

**Interfaces:**
- Consumes: HMAC-SHA256 `lease_token` format from Task 1 (`<b64u(json)>.<b64u(hmac)>` with `{ v: 1, slug, acc, ins, reg, exp }`).
- Produces:
  - `cloud/relay/protocol.mjs`:
    - `FRAME` constants: `REQ_HEAD=1, REQ_BODY=2, REQ_END=3, RESP_HEAD=4, RESP_BODY=5, RESP_END=6, STREAM_RESET=7, PING=8, PONG=9, LEASE_RENEW=10, LEASE_ACK=11, WINDOW_UPDATE=12`
    - `MAX_FRAME_PAYLOAD = 65536`, `INITIAL_WINDOW = 524288`
    - `encodeFrame(type, streamId, payloadBuf) -> Buffer`
    - `decodeFrame(buf) -> { type, streamId, payload }`
    - `signLease(payload, secret) -> string`, `verifyLease(token, secret, nowSec?) -> payload | null`
  - `cloud/relay/server.mjs`:
    - `createRelayServer({ baseDomain, signingSecret, region, maxHosts?, maxStreamsPerHost?, maxBodyBytes?, graceMs?, pingIntervalMs?, pingTimeoutMs? })` → `{ listen(publicPort, internalPort, host?), close(), publicAddress(), internalAddress(), stats() }`
    - Public HTTP/WSS endpoints:
      - `GET /healthz` on `baseDomain` → `200 {"ok":true,"region":"..."}`
      - `GET /v1/tunnel` (WebSocket upgrade) on `baseDomain` with `Authorization: Bearer <lease_token>`
      - Any request on `<slug>.<baseDomain>` → forwarded over tunnel or `503` (Chinese HTML for browsers, `{"error":"host_offline"}` for `/api/`)
    - Internal loopback endpoint:
      - `GET /internal/allow-host?domain=<d>` → `200` only for `baseDomain` or active/5m-grace `<slug>.<baseDomain>`, else `403`.

- [ ] **Step 1: Write failing `cloud/relay/relay.test.mjs` (`node:test`)**

Write tests covering:
1. `verifyLease` accepts valid signed lease, rejects tampered signature, expired `exp`, wrong `v`, and non-`^[a-z0-9]{12}$` slug.
2. `/internal/allow-host` returns `200` for `baseDomain`, `403` for unregistered slug, `200` for connected slug, `200` within grace window after disconnect, `403` after grace expiry.
3. End-to-end HTTP GET/POST forwarding over WSS tunnel: strips client-supplied `X-Forwarded-For`/`X-Forwarded-Proto`/`X-Forwarded-Host`, injects real `X-Forwarded-Proto: https`, `X-Forwarded-Host: <slug>.<baseDomain>`, `X-Forwarded-For: <ip>`.
4. SSE streaming: `RESP_HEAD` (`text/event-stream`) + incremental `RESP_BODY` chunks arrive immediately before `RESP_END`; aborting the HTTP client socket triggers `STREAM_RESET` on the tunnel within 500ms.
5. **Review Focus #2 (sleep-wake takeover)**: Connecting a second authenticated WSS tunnel with the same `slug` immediately supersedes the first tunnel (closing the old socket) and routes subsequent HTTP requests to the new tunnel.
6. Flow-control & limits: 512 KiB `WINDOW_UPDATE` allows >1 MiB body transfer cleanly; exceeding `maxBodyBytes` returns `413`; exceeding `maxStreamsPerHost` returns `503`; `LEASE_RENEW` extends expiration and replies `LEASE_ACK`; expired lease closes tunnel.
7. Offline host returns `503` Chinese HTML for `Accept: text/html` and `503 {"error":"host_offline"}` for `/api/ping`.

- [ ] **Step 2: Run `node --test cloud/relay/relay.test.mjs` to verify failure**

Run: `node --test d:\AnY-source\cloud\relay\relay.test.mjs`
Expected: FAIL (`ERR_MODULE_NOT_FOUND`).

- [ ] **Step 3: Implement `protocol.mjs`, `ws.mjs`, `server.mjs`, `index.mjs`, and `deploy/` templates**

- `protocol.mjs`: 9-byte big-endian framing (`uint8 type`, `uint32 streamId`, `uint32 len`), `crypto.createHmac('sha256', secret)` + `crypto.timingSafeEqual`.
- `ws.mjs`: RFC 6455 handshake (`258EAFA5-E914-47DA-95CA-C5AB0DC85B11`), client-masked binary/ping/pong/close frame decoder, unmasked server binary frame sender, max payload guard.
- `server.mjs`: In-memory `Map<slug, TunnelSession>`, per-stream 512 KiB send/recv credit window with `WINDOW_UPDATE`, hop-by-hop + `X-Forwarded-*` sanitization, zero logging of headers/cookies/queries/bodies, `flushHeaders()` on `RESP_HEAD`, `req.on('close')` → `STREAM_RESET`.
- `deploy/Caddyfile`: Control host `{$ANY_RELAY_BASE_DOMAIN}` + `:443` `tls { on_demand }` with `on_demand_tls { ask http://127.0.0.1:8081/internal/allow-host }` and `reverse_proxy 127.0.0.1:8080 { flush_interval -1 }`.
- `deploy/any-relay.service`: Hardened systemd unit (`User=anyrelay`, `EnvironmentFile=/etc/any-relay/env`, `MemoryMax=512M`, `Restart=always`).

- [ ] **Step 4: Run `node --test` and syntax checks**

Run: `node --test d:\AnY-source\cloud\relay\relay.test.mjs`
Expected: Exit code 0, all relay tests PASS.

- [ ] **Step 5: Commit**

```powershell
git -C d:\AnY-source add cloud/relay/
git -C d:\AnY-source commit -m "feat(relay): add zero-dependency Node.js multiplexed WSS cloud relay server"
```

---

### Task 3: HTTPS `__Host-any_device` Cookie Hardening

**Files:**
- Modify: `bridge/web_auth.py:46-71,152-168`
- Modify: `bridge/cli_remote.py:160-192`
- Test: `tests/test_devices.py`

**Interfaces:**
- Produces (on `Handler` via `bridge/web_auth.py`):
  - `_cookies()` preserves the *first* value per cookie name (RFC 6265 host-specific precedence).
  - `_device_cookie_header(token, expires_at)` emits `__Host-any_device=<token>; HttpOnly; SameSite=Lax; Path=/; Max-Age=...; Expires=...; Secure` when `self._https()` is True, and `any_device=<token>; ...` on plain HTTP.
  - `_device_cookie_info()` requires `__Host-any_device` strictly when `self._https()` and host ends with `.sslip.io` (or `sslip.io` / `nip.io`); prefers `__Host-any_device` with fallback to `any_device`/`cojam_device` on other HTTPS hosts and plain HTTP.

- [ ] **Step 1: Add failing cookie-hardening tests to `tests/test_devices.py`**

Add tests for:
1. **Review Focus #1**: On HTTPS (`X-Forwarded-Proto: https`, `Host: a7k9m2p4x8q1.35-236-170-212.sslip.io`), enrollment returns `Set-Cookie: __Host-any_device=...; HttpOnly; SameSite=Lax; Path=/; ...; Secure` (no `Domain=`).
2. **Review Focus #1**: On `.sslip.io` HTTPS host, sending only `Cookie: any_device=<valid_token>` is rejected (treated as unauthenticated); sending `Cookie: any_device=attacker; __Host-any_device=<valid_token>` authenticates with `<valid_token>`.
3. **Review Focus #1**: Duplicate cookie names `Cookie: __Host-any_device=<first>; __Host-any_device=<second>` keep `<first>` (not `<second>`).
4. On plain HTTP (`127.0.0.1` / LAN without `X-Forwarded-Proto: https`), enrollment still emits `any_device=...` (no `Secure`, no `__Host-`) and authenticates with `any_device`.
5. On non-shared HTTPS host (e.g. `mybox.tail123.ts.net`), legacy `Cookie: any_device=<valid_token>` still authenticates for smooth upgrade.

- [ ] **Step 2: Run `test_devices` to verify the new tests fail**

Run: `cd d:\AnY-source\tests; python -m unittest test_devices`
Expected: FAIL on the new `__Host-any_device` / `.sslip.io` / duplicate-cookie tests.

- [ ] **Step 3: Implement cookie hardening in `bridge/web_auth.py` and `bridge/cli_remote.py`**

- Update `_cookies()` to store `out.setdefault(name, value)`.
- Add helper `_is_shared_suffix_host(host)` matching `.sslip.io` / `.nip.io`.
- Update `_device_cookie_header()` and `_device_cookie_info()` per Interfaces above.
- Update `bridge/cli_remote.py` to send `__Host-any_device={self.token}` when `self.base_url.startswith("https://")`, else `any_device={self.token}`.

- [ ] **Step 4: Run `test_devices` and static checks**

Run: `cd d:\AnY-source\tests; python -m unittest test_devices`
Run: `cd d:\AnY-source; ruff check bridge/web_auth.py bridge/cli_remote.py tests/test_devices.py`
Expected: All `test_devices` PASS, `ruff` exit 0.

- [ ] **Step 5: Commit**

```powershell
git -C d:\AnY-source add bridge/web_auth.py bridge/cli_remote.py tests/test_devices.py
git -C d:\AnY-source commit -m "fix(security): harden HTTPS device cookie with __Host- prefix against shared-suffix tossing"
```

---

### Task 4: Pure-Stdlib Python Cloud Relay Client (`bridge/cloud_relay.py`)

**Files:**
- Create: `bridge/cloud_relay.py`
- Modify: `bridge/cloud_account.py`
- Test: `tests/test_cloud_relay.py`

**Interfaces:**
- Consumes:
  - Task 1 `any-cloud` actions: `relay_lease`, `relay_heartbeat`, `relay_offline`.
  - Task 2 binary mux protocol (`0x01`–`0x0C`, 9-byte header, 512 KiB window) on `wss://<base>/v1/tunnel`.
- Produces (`bridge/cloud_account.py`):
  - `relay_request(action: str, data: dict[str, Any] | None = None, timeout: float | None = None) -> tuple[int, dict[str, Any]]` (authenticated internal helper for `relay_lease`, `relay_heartbeat`, `relay_offline`, updates token on `401` and notifies relay hook).
  - `session_consent_version() -> str` (returns stored `consent_version` in `cloud-account.json`, or `""` for legacy pre-relay sessions).
  - `set_relay_hook(callback: Callable[[str, dict[str, Any]], None] | None) -> None` (called with `"login"`, `"logout"`, or `"expired"`).
- Produces (`bridge/cloud_relay.py`):
  - `status() -> dict[str, Any]` returning `{ enabled, state, public_url, slug, region, last_error, connected_at }`.
  - `public_url() -> str` (current or last stable URL for current cloud account session while `cloud_relay` mode is active, else `""`).
  - `start(local_port: int, stop_event: threading.Event) -> threading.Thread`
  - `refresh() -> None` (wakes supervisor immediately on mode/login/logout change).
  - `reconnect() -> dict[str, Any]` (forces immediate reconnect attempt and returns `status()`).

- [ ] **Step 1: Write failing `tests/test_cloud_relay.py` running real `cloud/relay/server.mjs` + real `BoundedServer`**

Write tests that spawn `node cloud/relay/server.mjs` (via a tiny inline test harness wrapper script on ephemeral ports) + a real local `BoundedServer` HTTP handler and verify:
1. Full HTTP GET & POST (including JSON body and binary response) routed through the real relay server to `127.0.0.1:{port}` arrives with `X-Forwarded-Proto: https`, `_is_local_owner() == False`, and sets `__Host-any_device` cookie.
2. **Review Focus #3 (SSE streaming + `STREAM_RESET`)**: Browser connects to `/events` via relay, receives live SSE chunks immediately, then closes the socket; local server handler observes disconnect within 1 second (no leaked worker slot).
3. **Review Focus #4 (`HTTP CONNECT` proxy + local loopback bypass)**: Start a local `HTTP CONNECT` proxy server in the test, set `HTTPS_PROXY=http://127.0.0.1:{proxy_port}`, verify `cloud_relay.py` dials the relay through the proxy (`CONNECT` request recorded) while forwarding HTTP streams directly to `127.0.0.1:{local_port}` (not through the proxy).
4. **Lease renewal & reconnect**: Tunnel sends `LEASE_RENEW` and receives `LEASE_ACK` without dropping an active SSE stream; killing the relay server triggers backoff reconnect and restores `state == "connected"` when restarted.
5. **Large body streaming**: 1 MiB POST upload and 1 MiB GET download complete intact via 512 KiB `WINDOW_UPDATE` flow control.

- [ ] **Step 2: Run `test_cloud_relay` to verify it fails**

Run: `cd d:\AnY-source\tests; python -m unittest test_cloud_relay`
Expected: FAIL (`ModuleNotFoundError: No module named 'bridge.cloud_relay'`).

- [ ] **Step 3: Update `bridge/cloud_account.py` with `consent_version` persistence, `relay_request`, and relay hooks**

- Persist `consent_version` in `cloud-account.json` inside `_finish_login` whenever a login completes (OAuth, email, QR, SMS, recovery).
- Expose `session_consent_version()`, `relay_request()`, and `set_relay_hook()`.
- Invoke the hook (outside `_LOCK` to avoid lock ordering deadlocks) on `_finish_login`, `logout`, `revoke(current=True)`, and `401 signed_out`.

- [ ] **Step 4: Implement `bridge/cloud_relay.py` (100% Python stdlib)**

Implement:
- Proxy-aware TCP+TLS dialer using `urllib.request.getproxies()` / `urllib.request.proxy_bypass()` + `HTTP CONNECT` handshake (supporting `ws://` for local non-TLS test servers and `wss://` with `ssl.create_default_context()` in production; `ANY_TEST_RELAY_INSECURE=1` strictly limited to `127.0.0.1`/`::1`).
- RFC 6455 masked client WebSocket reader/writer + 9-byte binary mux dispatcher matching `cloud/relay/protocol.mjs`.
- Local HTTP/1.1 streaming bridge to `127.0.0.1:{local_port}` (explicitly bypassing any proxy): streams request body with `Transfer-Encoding: chunked` or `Content-Length`, parses response headers + incremental chunked/identity body directly to `RESP_HEAD` / `RESP_BODY` / `RESP_END`, respects 512 KiB send/recv `WINDOW_UPDATE`, immediately closes local socket on `STREAM_RESET`.
- Background supervisor loop: requests `relay_lease`, opens WSS tunnel, spawns best-effort background TLS prewarm (`HEAD <public_url>/api/health`), renews lease every `renew_after` seconds via `LEASE_RENEW`, sends `relay_heartbeat` every `heartbeat_interval` seconds, sends best-effort `relay_offline` on clean stop/logout, exponential backoff `1, 2, 5, 10, 30s` + jitter on transient failure.

- [ ] **Step 5: Run `test_cloud_relay`, `test_cloud_account_oauth`, `ruff`, and `mypy`**

Run: `cd d:\AnY-source\tests; python -m unittest test_cloud_relay`
Run: `cd d:\AnY-source\tests; python -m unittest test_cloud_account_oauth`
Run: `cd d:\AnY-source; ruff check bridge/cloud_relay.py bridge/cloud_account.py tests/test_cloud_relay.py; mypy bridge/cloud_relay.py bridge/cloud_account.py`
Expected: All tests PASS, `ruff` and `mypy` exit 0.

- [ ] **Step 6: Commit**

```powershell
git -C d:\AnY-source add bridge/cloud_relay.py bridge/cloud_account.py tests/test_cloud_relay.py
git -C d:\AnY-source commit -m "feat(relay): add pure-stdlib WSS cloud relay client with HTTP proxy support"
```

---

### Task 5: Network Settings State Machine & Server Wiring

**Files:**
- Modify: `bridge/network_settings.py`
- Modify: `bridge/web.py`
- Modify: `bridge/web_auth.py`
- Modify: `bridge/routes/devices.py`
- Modify: `bridge/routes/system.py`
- Test: `tests/test_cloud_relay.py`
- Test: `tests/test_devices.py`

**Interfaces:**
- Consumes: `bridge/cloud_relay` (`status`, `public_url`, `start`, `refresh`, `reconnect`), `bridge/cloud_account` (`is_signed_in`, `session_consent_version`, `set_relay_hook`).
- Produces (`bridge/network_settings.py`):
  - `load() -> dict` includes `mode`, `custom_base_url`, `mode_explicit: bool`, `cloud_relay_ready: bool`.
  - `save(*, mode=None, custom_base_url=None, mode_explicit=True, cloud_signed_in=None) -> dict` (validates `cloud_signed_in` when `mode == "cloud_relay"`).
  - `auto_activate_on_login(consent_version: str) -> bool` (activates `mode="cloud_relay", mode_explicit=False` ONLY when `consent_version == "2026-12-relay"` and current config is untouched default `direct` with `mode_explicit == False`).
  - `handle_sign_out() -> dict` (if `mode == "cloud_relay"` and `not mode_explicit`, reverts to `direct`; if `mode_explicit` is True, preserves `mode == "cloud_relay"`).
  - `preferred_public_base(..., relay_url: str | None = None, cloud_signed_in: bool | None = None) -> str` (returns `relay_url` when `mode == "cloud_relay"` and signed in; returns `""` when `mode == "cloud_relay"` and signed out or no URL yet — never leaks LAN IP).
  - `snapshot(..., relay_status: dict | None = None, cloud_signed_in: bool = False, legacy_relay_opt_in: bool = False) -> dict`.
- Produces (HTTP routes):
  - `GET /api/settings/network` and `GET /api/info` include `cloud_relay` status dict, `cloud_relay_ready`, and `legacy_relay_opt_in: bool`.
  - `POST /api/settings/network/relay/reconnect` (local owner only) triggers `cloud_relay.reconnect()` and returns updated network snapshot.

- [ ] **Step 1: Add failing state-machine & wiring tests to `tests/test_cloud_relay.py` and `tests/test_devices.py`**

Cover:
1. **Review Focus #5**: New login with `consent_version == "2026-12-relay"` when `network_settings.json` is absent auto-switches to `mode="cloud_relay", mode_explicit=False`; signing out reverts to `direct`.
2. **Review Focus #5**: Existing signed-in user with legacy `cloud-account.json` (no `consent_version` or `"2026-11-test"`) stays on `direct` on startup and gets `legacy_relay_opt_in == True` in `network_settings.snapshot()`.
3. User who explicitly saved `local_only`, `custom_domain`, or `direct` (`mode_explicit=True`) is NOT overridden on login.
4. **Review Focus #5**: User who explicitly saved `mode="cloud_relay"` (`mode_explicit=True`) and then signs out / gets `401` keeps `mode="cloud_relay"` with `preferred_public_base == ""` (does NOT fall back to `lan_url`).
5. `POST /api/settings/network` with `mode="cloud_relay"` returns `400` when signed out, `200` when signed in; `RemoteListeners` keeps LAN/Tailscale open in `cloud_relay` mode (parity with `custom_domain`).
6. `snapshot()` mode description for `cloud_relay` does NOT contain `"端到端加密"` and contains `"TLS"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd d:\AnY-source\tests; python -m unittest test_cloud_relay`
Run: `cd d:\AnY-source\tests; python -m unittest test_devices`
Expected: FAIL (`cloud_relay` rejected by `network_settings.save`).

- [ ] **Step 3: Implement state machine in `bridge/network_settings.py` and wire `web.py`, `web_auth.py`, `routes/devices.py`, `routes/system.py`**

- Update `network_settings.py` per Interfaces above; preserve backward compatibility when reading existing `network_settings.json` lacking `mode_explicit` (infer `mode_explicit = (mode != "direct")`).
- In `bridge/web.py`: register `cloud_account.set_relay_hook(...)` to run `network_settings.auto_activate_on_login` / `handle_sign_out` + `cloud_relay.refresh()`, and start `cloud_relay.start(port, cloud_stop)` alongside `cloud_host.monitor`.
- In `bridge/web_auth.py`: pass `relay_status=cloud_relay.status()`, `cloud_signed_in=cloud_account.is_signed_in()`, and `legacy_relay_opt_in` into `network_settings.snapshot()` and `preferred_public_base()`.
- In `bridge/routes/devices.py` & `bridge/web.py`: wire `POST /api/settings/network/relay/reconnect` and call `cloud_relay.refresh()` after `post_settings_network`.
- In `bridge/routes/system.py`: expose `cloud_relay` status in `/api/info`.

- [ ] **Step 4: Run Python tests, `ruff`, and `mypy`**

Run: `cd d:\AnY-source\tests; python -m unittest test_cloud_relay`
Run: `cd d:\AnY-source\tests; python -m unittest test_devices`
Run: `cd d:\AnY-source\tests; python -m unittest test_owner_lifecycle`
Run: `cd d:\AnY-source; ruff check bridge/network_settings.py bridge/web.py bridge/web_auth.py bridge/routes/devices.py bridge/routes/system.py; mypy bridge/network_settings.py bridge/cloud_relay.py bridge/routes/system.py`
Expected: All PASS, exit 0.

- [ ] **Step 5: Commit**

```powershell
git -C d:\AnY-source add bridge/network_settings.py bridge/web.py bridge/web_auth.py bridge/routes/devices.py bridge/routes/system.py tests/test_cloud_relay.py tests/test_devices.py
git -C d:\AnY-source commit -m "feat(relay): enable cloud_relay network mode and lifecycle wiring"
```

---

### Task 6: Desktop UI, CLI, Terminal UI, Mobile Account Page & Docs

**Files:**
- Modify: `static/app/settings-center.js`
- Modify: `static/app/settings.css`
- Modify: `static/app/device-pairing.js`
- Modify: `bridge/cli.py`
- Modify: `bridge/terminal_commands.py`
- Modify: `website/pair-device.html`
- Modify: `website/pair-device.js`
- Modify: `website/pair-device.css`
- Modify: `docs/CLOUD_ACCOUNT.md`
- Test: `tests/test_harness_ui.py`
- Test: `tests/test_cli_account.py`
- Test: `tests/cloud_account_integration.mjs`

**Interfaces:**
- Consumes: `/api/settings/network` (`cloud_relay`, `legacy_relay_opt_in`, `modes`), `POST /api/settings/network/relay/reconnect`, `any-cloud` `pair_hosts` & dynamic `capabilities.consent_version`.
- Produces:
  - Settings → Network UI: selectable `cloud_relay` mode card, live status pill (`已连接` / `连接中` / `重连中` / `请登录`), relay HTTPS URL copy button, manual reconnect button, and one-click opt-in banner when `legacy_relay_opt_in === true`.
  - CLI: `any network mode cloud_relay` succeeds when signed in; `any network status` & `any status` print Cloud Relay state, region, and public URL.
  - Mobile `website/pair-device.html`: 「我的在线主机」 section (`#cloud-hosts` list) populated via `pair_hosts` with online indicator and one-tap「进入主机」link; dynamic `consent_version` from `capabilities`.

- [ ] **Step 1: Add failing UI, CLI, and mobile E2E tests**

- `tests/test_harness_ui.py`: verify `settings-center.js` renders selectable `cloud_relay`, live relay status/URL/reconnect controls, `legacy_relay_opt_in` banner, and honest copy (no `"端到端加密"`).
- `tests/test_cli_account.py`: verify `any network mode cloud_relay` and `any network status` format relay status & URL cleanly.
- `tests/cloud_account_integration.mjs`: verify `website/pair-device.html` reads dynamic `consent_version` and renders online hosts from `pair_hosts` with clickable `https://<slug>.relay.test.local` links (and clears them on logout/account switch).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd d:\AnY-source\tests; python -m unittest test_harness_ui`
Run: `cd d:\AnY-source\tests; python -m unittest test_cli_account`
Expected: FAIL on the new relay UI/CLI assertions.

- [ ] **Step 3: Implement Desktop UI, CLI, TUI, Mobile page, and `docs/CLOUD_ACCOUNT.md` updates**

- `static/app/settings-center.js` & `static/app/settings.css`: unlock `cloud_relay` radio option; render live `#networkCloudRelayStatus` (badge + URL + copy + reconnect); show `#networkLegacyRelayBanner` when `net.legacy_relay_opt_in` is True with one-click switch to `cloud_relay`; refresh network snapshot on `any:cloud-account-changed`.
- `static/app/device-pairing.js`: display `云中继（当前首选主入口）` in host address selector when `network_mode === 'cloud_relay'`.
- `bridge/cli.py` & `bridge/terminal_commands.py`: print Cloud Relay status/region/URL in `network status` and `status`.
- `website/pair-device.html`, `website/pair-device.js`, `website/pair-device.css`: fetch `capabilities.consent_version` dynamically (fallback `'2026-12-relay'`), call `api('hosts', {}, token)` after login and on refresh, render `#cloud-hosts` list with online/offline status and direct links (validating origin with `workspaceUrl`), clear on `hideSession()`.
- `docs/CLOUD_ACCOUNT.md`: update Cloud Relay section with actual V1 architecture, `__Host-any_device` cookie hardening, and `pair_hosts` flow.

- [ ] **Step 4: Run all automated verification checks**

Run:
- `cd d:\AnY-source\tests; python -m unittest test_harness_ui`
- `cd d:\AnY-source\tests; python -m unittest test_cli_account`
- `cd d:\AnY-source\tests; python -m unittest test_cloud_relay`
- `cd d:\AnY-source\tests; python -m unittest test_devices`
- `cd d:\AnY-source; node --check static/app/settings-center.js; node --check static/app/device-pairing.js; node --check website/pair-device.js`
- `cd d:\AnY-source; $env:ANY_CLOUD_TEST_DENO='D:\AnY-source\.test-tmp\cloud-tools\node_modules\@deno\win32-x64\deno.exe'; node tests/cloud_account_integration.mjs`
- `cd d:\AnY-source; python packaging/check_runtime_abi.py; python packaging/check_versions.py`
Expected: Every command exits 0.

- [ ] **Step 5: Commit**

```powershell
git -C d:\AnY-source add static/app/settings-center.js static/app/settings.css static/app/device-pairing.js bridge/cli.py bridge/terminal_commands.py website/pair-device.html website/pair-device.js website/pair-device.css docs/CLOUD_ACCOUNT.md tests/test_harness_ui.py tests/test_cli_account.py tests/cloud_account_integration.mjs
git -C d:\AnY-source commit -m "feat(relay): wire Cloud Relay into desktop UI, CLI, terminal, and mobile account page"
```

---

### Task 7: Live Production Deployment (Supabase + Taiwan GCP VM) & End-to-End Smoke Verification

**Files:**
- Modify (timestamp sync only): `supabase/migrations/<deployed_ts>_any_cloud_relay.sql` & `tests/cloud_account_integration.mjs` (if remote MCP timestamp differs)

**Interfaces:**
- Consumes: Task 1 Supabase migration & Edge Function, Task 2 `cloud/relay/` + `deploy/` configs, Task 4–6 AnY client.
- Produces: Live `https://35-236-170-212.sslip.io` Cloud Relay on `e2-micro` Taiwan VM + live Supabase `any-cloud` v8 with `relay: true`.

- [ ] **Step 1: Deploy Supabase control plane via `supabase_mcp`**

1. Generate a 32-byte random hex `ANY_RELAY_SIGNING_SECRET` (never print or commit it).
2. Apply migration via `supabase_mcp:apply_migration` (`name: "any_cloud_relay"`), sync local migration filename timestamp + `tests/cloud_account_integration.mjs` if needed.
3. Set Edge Function secrets via `supabase_mcp:create_edge_function_secret`:
   - `ANY_RELAY_SIGNING_SECRET`
   - `ANY_RELAY_BASE_DOMAIN=35-236-170-212.sslip.io`
   - `ANY_RELAY_REGION=tw-asia-east1`
4. Deploy `any-cloud` Edge Function via `supabase_mcp:deploy_edge_function` (`verify_jwt: false`).
5. Verify `POST https://vyqpldzqagrcmcebrlye.supabase.co/functions/v1/any-cloud` with `{"action":"capabilities"}` returns `relay: true`, `relay_regions: ["tw-asia-east1"]`, `consent_version: "2026-12-relay"`.

- [ ] **Step 2: Reserve static IP, fix SSH admin access, downsize Taiwan VM to `e2-micro`, and open `80/443`**

Validate each `gcloud` leaf command with `gcloud help` first; run one command per step with `--project=any-cloud-lugen4570 --quiet`:
1. Reserve `35.236.170.212` as static regional address `any-relay-tw-ip` in `asia-east1`.
2. Verify/attach valid Linux SSH user (`anyadmin`) via instance metadata so SSH + `sudo` works cleanly without touching `tailscaled`.
3. Stop `instance-20261218-032202` (`asia-east1-a`), run `set-machine-type --machine-type=e2-micro`, start instance, verify external IP is still `35.236.170.212` and `tailscaled` is active.
4. Add network tag `any-relay` to VM and create VPC firewall rule `any-relay-https` allowing `tcp:80,tcp:443` from `0.0.0.0/0` to target tag `any-relay`.

- [ ] **Step 3: Deploy Caddy + `any-relay` on Taiwan VM**

1. Install Node.js 22 LTS and Caddy 2 on `instance-20261218-032202`.
2. Create system user `anyrelay`, upload `cloud/relay/*.mjs` to `/opt/any-relay/`, write `/etc/any-relay/env` (`0600`, owned by `anyrelay`) with the matching `ANY_RELAY_SIGNING_SECRET`, `ANY_RELAY_BASE_DOMAIN=35-236-170-212.sslip.io`, `ANY_RELAY_REGION=tw-asia-east1`.
3. Install `any-relay.service` and `/etc/caddy/Caddyfile`, enable and start both services.
4. Verify `https://35-236-170-212.sslip.io/healthz` returns `200 {"ok":true,"region":"tw-asia-east1"}` over valid Let's Encrypt HTTPS, and verify an unregistered random slug `https://zzzzzzzzzzzz.35-236-170-212.sslip.io/` is rejected by `allow-host` (no cert issued).

- [ ] **Step 4: Live end-to-end verification & final commit**

1. Run live smoke test against `https://35-236-170-212.sslip.io` (and verify `git status` + `cloud_account_integration.mjs` if migration filename synced).
2. Commit any synced migration filename update.
