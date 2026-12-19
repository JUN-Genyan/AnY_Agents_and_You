# Cloud Relay Account Login & Desktop App Redirect Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the complete cloud-relay account login flow in AnY: visible desktop login buttons, Google/Microsoft/GitHub OAuth web redirect, branded callback page with `any://auth/return` automatic desktop app refocus, real user email/display name via Supabase `any-cloud`, and cross-platform packaging/ABI alignment.

**Architecture:** Reuse Supabase project `vyqpldzqagrcmcebrlye` (`any-cloud` Edge Function + `any_cloud` Postgres schema) as the single identity source. Keep RFC 8252 loopback (`http://127.0.0.1:{port}/cloud/oauth/callback/{nonce}`) for receiving the OAuth authorization code, then conditionally trigger `any://auth/return?attempt=<id>&status=<outcome>` only when the active Electron runtime actually has `any://` protocol handling registered (Windows Inno Setup, Windows MSIX, packaged macOS), while portable builds, CLI, Linux without registration, and browser sessions stay cleanly on loopback.

**Tech Stack:** Python 3.12 stdlib (`bridge/`), Vanilla ES Modules JS + CSS (`static/`, `index.html`), Electron 45 + `electron-builder` 26.18 (`desktop_electron/`), Deno TypeScript + PostgreSQL (`supabase/`), Inno Setup (`packaging/any-desktop.iss`), PGlite + Node (`tests/`).

**Spec:** `docs/superpowers/specs/2026-12-19-cloud-relay-account-login-design.md`

## Global Constraints

- `bridge/` core modules must remain Python stdlib-only (verified by `python packaging/check_runtime_abi.py`).
- OAuth `code`, PKCE `verifier`, and cloud session `token` must NEVER appear in any `any://` URL, callback HTML, or OS process `argv`.
- `email` and `display_name` must ONLY come from server-verified Supabase Auth responses and must NEVER be used for authorization, account ownership, or RLS predicates.
- `any_cloud` Postgres schema stays private (not exposed to Data API); all RPCs remain `service_role`-only and local PGlite tests must pass without `auth.users`.
- Only runtimes with active `any://` protocol registration (Windows Inno Setup, Windows MSIX, packaged macOS `.app`) may send `client: "desktop"` and trigger `any://`; portable EXE, portable Electron ZIP (`AnY-Desktop-*.zip`), macOS Python, Linux unregistered, dev mode, and CLI must send `"web"` / `"cli"` and write zero registry entries.
- Modifying `desktop_electron/main.cjs`, `preload.cjs`, `package-desktop.cjs`, or adding `desktop_electron/protocol.cjs` requires incrementing `RUNTIME_ABI` in `bridge/version.py` (`4` → `5`) and updating `packaging/runtime_abi_lock.json`.
- Python unit tests MUST be run one module per process (`cd tests && python -m unittest <module>`) because modules mutate `LOG_DIR` on import.
- Offline / signed-out local multi-AI collaboration must remain unaffected.

## Review Focus

1. **Malformed or adversarial `any://` deep links** (e.g. `any://evil/path`, `any://auth/return?attempt=../../x&code=secret`, `any://user:pass@auth/return`, oversized `attempt`): `parseAuthReturnUrl` must reject or strip non-whitelisted fields and never forward arbitrary strings or navigate. *(Pinned in Task 3)*
2. **Double callback / replay of the same OAuth nonce**: a second GET to `/cloud/oauth/callback/<nonce>` after the code was already captured must return HTTP 400 (`outcome="invalid"`), not re-trigger `any://` or overwrite `attempt.code`. *(Pinned in Task 2)*
3. **Cold-start / window-closed mid-OAuth**: closing the desktop window while the browser OAuth tab is open must keep `AnYCore` alive while `_oauth` is active, and a cold-started renderer receiving `desktop:auth-return` with `oauth === null` must still exchange the `attempt` via `oauth_poll`. *(Pinned in Tasks 2, 3, 4)*
4. **Unregistered / portable Electron (`AnY-Desktop-*.zip` or dev mode) launching OAuth**: must NOT call `app.setAsDefaultProtocolClient('any')`, must report `protocolReturnEnabled === false`, and must send `client: "web"` so the browser callback page renders zero `<script>` and zero `any://` redirect. *(Pinned in Tasks 2, 3, 4)*
5. **Existing Supabase session with null `email`/`display_name` (or non-Supabase legacy identity)**: `any-cloud` `session` must gracefully fall back without breaking or leaking internal `supabase_subject`, and UI/CLI must render `"AnY 账号"` when both fields are empty. *(Pinned in Tasks 1, 2, 4)*

---

### Task 1: Supabase Profile Display (`email` & `display_name`) Migration + Edge Function

**Files:**
- Create: `supabase/migrations/20261219000100_any_cloud_profile_display.sql`
- Modify: `supabase/functions/any-cloud/index.ts:51-90,321-338`
- Test: `tests/cloud_account_integration.mjs`

**Interfaces:**
- Consumes: Existing `any_cloud.accounts`, `any_cloud.devices`, `any_cloud.identities`, `public.any_cloud_login(text,text,uuid,text)`, `public.any_cloud_device(text,text,jsonb)` from `supabase/migrations/202611240001_any_cloud.sql` and `20261130131514_any_cloud_supabase_identity.sql`.
- Produces:
  - SQL columns `any_cloud.accounts.email text`, `any_cloud.accounts.display_name text`.
  - `any_cloud.device(p_action, p_token, p_data)`:
    - `p_action = 'profile_update'`: updates `email` (trimmed lowercase, max 254) and `display_name` (trimmed, max 80) using `coalesce(nullif(..., ''), existing)`, returns `{"ok": true}`.
    - `p_action = 'session'`: returns `{ account, topic, phone_bound, email, display_name, supabase_subject? }` (`supabase_subject` populated only when both `email` and `display_name` are null/empty so Edge Function can lazily backfill; stripped before HTTP response).
  - Edge Function `any-cloud` JSON responses:
    - `oauth_exchange` / `email_verify` / `pair_oauth_exchange` / `pair_email_verify`: keep `{ token, account, ... }` and also persist & return non-empty `email` / `display_name` extracted strictly from Supabase Auth `proof.json().user`.
    - `session`: returns `{ account, topic, phone_bound, realtime?, email, display_name }` and NEVER returns `supabase_subject`.

- [ ] **Step 1: Add failing profile-display assertions to `tests/cloud_account_integration.mjs`**

Update the local Auth fixture in `tests/cloud_account_integration.mjs` so `/auth/v1/token?grant_type=pkce` and `/auth/v1/verify` return `user: { id, email, user_metadata: { full_name } }`, load the new migration file `20261219000100_any_cloud_profile_display.sql`, add a `/auth/v1/admin/users/:id` mock route for lazy backfill, and assert:
1. After OAuth login with Google/Microsoft/GitHub, `session` returns `email === linkedEmail` and `display_name === 'Linked Tester'`, and `session.supabase_subject === undefined`.
2. Direct DB row with `email = null, display_name = null` triggers lazy backfill on `session` (or degrades gracefully to `null` when admin lookup fails) without leaking `supabase_subject`.
3. `anon` and `authenticated` still have `has_function_privilege(..., 'execute') === false` on all `public.any_cloud_*` functions.

- [ ] **Step 2: Run the integration test to confirm failure (or verify migration missing)**

Run: `node tests/cloud_account_integration.mjs` (if `@electric-sql/pglite` and `deno` are present in `.test-tmp/cloud-tools`; if missing, note availability and run after setting up or verify SQL + TS via `deno check` / syntax checks).
Expected: FAIL because `20261219000100_any_cloud_profile_display.sql` does not exist yet.

- [ ] **Step 3: Create `supabase/migrations/20261219000100_any_cloud_profile_display.sql`**

Add `alter table any_cloud.accounts add column if not exists email text, add column if not exists display_name text;`.
Replace `any_cloud.device(p_action text, p_token text, p_data jsonb)` (keeping `public.any_cloud_device` wrapper and `service_role`-only grants intact):
- In `when 'session'`, include `'email', account_row.email`, `'display_name', account_row.display_name`, and `'supabase_subject', case when coalesce(account_row.email, '') = '' and coalesce(account_row.display_name, '') = '' then (select subject from any_cloud.identities where account = device.account and provider = 'supabase' limit 1) else null end`.
- Add `when 'profile_update'`: trim/lowercase `p_data->>'email'` (require length `1..254` or set null), trim `p_data->>'display_name'` (clamp/require `1..80` or set null), update `any_cloud.accounts` with `coalesce(next_email, email)` and `coalesce(next_name, display_name)`, return `'{"ok":true}'`.

- [ ] **Step 4: Update `supabase/functions/any-cloud/index.ts`**

Add helper `extractSupabaseProfile(user: unknown): { email: string; display_name: string }`:
- `email`: string trimmed & lowercased, length `<= 254` and matching `emailPattern`.
- `display_name`: first non-empty string among `user_metadata.full_name`, `user_metadata.name`, `user_metadata.preferred_username`, `user_metadata.user_name`, trimmed, sliced to 80 chars.
Update `enrollSupabaseUser(...)`:
- Parse `body = await proof.json()`, extract `subject = body.user?.id` and `profile = extractSupabaseProfile(body.user)`.
- After `pair("claim", ...)` or `rpc("any_cloud_login", ...)` returns `enrolled` containing `token`, if `profile.email || profile.display_name`, call `await device("profile_update", enrolled.token, profile).catch(() => {})` and attach non-empty `email` / `display_name` to `enrolled`.
Update `action === "session"` block (lines 325–337):
- Capture and immediately `delete result.supabase_subject` (NEVER emit `supabase_subject` to caller).
- If `!result.error && !result.email && !result.display_name && supabaseSubject && supabase && service`, lazily fetch `GET ${supabase}/auth/v1/admin/users/${encodeURIComponent(supabaseSubject)}` with `{ apikey: service, authorization: "Bearer " + service }` and `AbortSignal.timeout(2000)`. On HTTP 200, extract profile via `extractSupabaseProfile`, persist with `device("profile_update", token, profile)`, and set `result.email` / `result.display_name`. Ignore any network/non-200 failure cleanly.

- [ ] **Step 5: Run verification for Task 1**

Run: `node tests/cloud_account_integration.mjs` (or install `.test-tmp/cloud-tools` if needed per `docs/CLOUD_ACCOUNT.md` and run).
Expected: PASS with zero errors, including new profile assertions.

- [ ] **Step 6: Commit Task 1**

```powershell
git -C d:\AnY-source add supabase/migrations/20261219000100_any_cloud_profile_display.sql supabase/functions/any-cloud/index.ts tests/cloud_account_integration.mjs
git -C d:\AnY-source commit -m "feat(cloud): return verified email and display name from any-cloud session"
```

---

### Task 2: Local Backend OAuth Client Modes, Branded Callback Page, Core Keep-Alive & CLI Sync

**Files:**
- Modify: `bridge/cloud_account.py:46-225`
- Modify: `bridge/routes/system.py:113-125`
- Modify: `bridge/web.py:394-409`
- Modify: `bridge/cli_account.py:81-101,176-195`
- Modify: `bridge/terminal_account.py:398-425`
- Create: `tests/test_cloud_account_oauth.py`
- Modify: `tests/test_cli_account.py`

**Interfaces:**
- Consumes: Task 1's `email` / `display_name` fields in `session` response (optional; degrades gracefully when absent).
- Produces:
  - `bridge/cloud_account.py`:
    - `OAuthAttempt` gains `provider: str = ""`, `client: str = "web"`.
    - `has_active_oauth() -> bool` — True when `_oauth` exists, is not expired, and has neither `code` nor `error` yet (or within 15s grace after code capture while frontend polls).
    - `accept_oauth_callback_detail(nonce: str, query: dict[str, list[str]]) -> dict[str, Any]` returning `{"accepted": bool, "outcome": "ok"|"cancelled"|"failed"|"invalid", "attempt_id": str, "provider": str, "desktop_return": bool}`.
    - `accept_oauth_callback(nonce: str, query: dict[str, list[str]]) -> bool` delegates to `accept_oauth_callback_detail(...)["accepted"]`.
    - `handle({"action": "oauth_start", "provider": ..., "consent": ..., "client": "desktop"|"web"|"cli"}, callback_port=...)` returns `{"attempt": str}` plus `"port_warning": True` when `callback_port != 8765` and `ANY_TEST_CLOUD_URL` is unset.
  - `bridge/routes/system.py`:
    - `oauth(self, path, qs)` returns branded HTML page (200 on `accepted`, 400 on `invalid`) with per-request CSP nonce, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, and `any://auth/return?attempt=<id>&status=<outcome>` redirect + manual button ONLY when `desktop_return=True`.
  - `bridge/cli_account.py` & `bridge/terminal_account.py`:
    - Send `client="cli"` in `oauth_start`.

- [ ] **Step 1: Write failing tests in `tests/test_cloud_account_oauth.py` and extend `tests/test_cli_account.py`**

Create `tests/test_cloud_account_oauth.py` (following single-module isolation pattern with `tempfile.TemporaryDirectory` for `common.LOG_DIR`) with unit tests:
- `test_oauth_start_records_client_and_non_default_port_warning`: verifies `client="desktop"` sets `desktop_return=True` on callback, `client="web"` / `"cli"` / unknown defaults to `desktop_return=False`, and `callback_port=8766` (without `ANY_TEST_CLOUD_URL`) sets `port_warning=True` while `8765` omits it.
- `test_accept_oauth_callback_detail_outcomes_and_replay_rejection`: verifies `code=<uuid>` -> `outcome="ok"`, `error=access_denied` -> `outcome="cancelled"`, `error=server_error` -> `outcome="failed"`, and a second replay call with the same nonce returns `accepted=False, outcome="invalid", desktop_return=False`.
- `test_has_active_oauth_tracks_attempt_lifecycle`: True right after `oauth_start`, remains True briefly after callback capture before `oauth_poll`, False after `oauth_poll` or `oauth_cancel` or expiry.
- `test_oauth_route_renders_branded_desktop_redirect_without_leaking_code`: exercises `route_system.oauth` via mock handler for `desktop_return=True`: verifies HTTP 200, `any://auth/return?attempt=...&status=ok` present, `script-src 'nonce-...'` matches `<script nonce="...">`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, and raw OAuth `code` does NOT appear anywhere in HTML body.
- `test_oauth_route_web_and_cli_omit_script_and_scheme_redirect`: verifies `desktop_return=False` omits `<script` and `any://auth/return`, and CSP has no `script-src`.
- `test_oauth_route_invalid_returns_400_without_redirect`: verifies HTTP 400 and no `any://` redirect.
Update `tests/test_cli_account.py`:
- Update `test_oauth_uses_existing_backend_and_reports_verified_result` to expect `"client": "cli"` in `oauth_start`.
- Add `test_account_status_displays_real_email_and_display_name` verifying `account status` prints `Alice (alice@example.test)` / `alice@example.test` when returned by `session`.

- [ ] **Step 2: Run the new/updated tests to verify they fail**

Run:
`Set-Location d:\AnY-source\tests; python -m unittest test_cloud_account_oauth`
`Set-Location d:\AnY-source\tests; python -m unittest test_cli_account`
Expected: FAIL (`accept_oauth_callback_detail` / `has_active_oauth` not defined; `client: "cli"` missing).

- [ ] **Step 3: Implement changes in `bridge/cloud_account.py`, `bridge/routes/system.py`, `bridge/web.py`, `bridge/cli_account.py`, `bridge/terminal_account.py`**

- `bridge/cloud_account.py`:
  - Add `provider: str = ""`, `client: str = "web"`, `callback_at: float = 0.0` to `OAuthAttempt`.
  - Add `has_active_oauth() -> bool`: under `_LOCK`, return `True` if `_oauth` is not None and `now < _oauth.expires` and (`not (_oauth.code or _oauth.error)` or `now - _oauth.callback_at <= 20.0`).
  - Implement `accept_oauth_callback_detail(nonce, query)` returning the exact dict contract above; keep `accept_oauth_callback(nonce, query)` returning `bool(accept_oauth_callback_detail(nonce, query)["accepted"])`.
  - In `_handle_oauth` `"oauth_start"`: read `raw_client = data.get("client")`, normalize `client = raw_client if raw_client in ("desktop", "web", "cli") else "web"`, store `provider` and `client` on `OAuthAttempt`. Include `"port_warning": True` in 200 payload if `port != 8765 and not os.environ.get("ANY_TEST_CLOUD_URL")`.
- `bridge/routes/system.py`:
  - Rewrite `oauth(self, path, qs)` to call `cloud_account.accept_oauth_callback_detail(...)` and render a clean branded HTML page with inline dark/light-adaptive CSS, provider label (`Google` / `Microsoft` / `GitHub`), distinct copy for `ok` / `cancelled` / `failed` / `invalid`, and—only when `detail["desktop_return"]` is True—an explicit `<a class="btn" href="any://auth/return?...">立即返回 AnY</a>` and `<script nonce="...">window.location.href=...</script>` with matching CSP header and `Cache-Control: no-store`. Escape all dynamic text with `html.escape(..., quote=True)`.
- `bridge/web.py`:
  - In `_serve_core`, import `cloud_account` alongside `cloud_host` and update `OwnerLifecycle` `busy()` callback to return `True` if `cloud_account.has_active_oauth()` else (`drain and any(row.get("running") or row.get("queued") for row in R.rooms.listing())`), always passing `is_busy=busy`.
- `bridge/cli_account.py` & `bridge/terminal_account.py`:
  - Pass `client="cli"` in `oauth_start`.
  - In `bridge/cli_account.py` `account_display_label(session)`: prefer `display_name` + `email` cleanly (e.g. `f"{name} ({email})"` if both present and distinct, else whichever is non-empty).

- [ ] **Step 4: Run tests to verify they pass**

Run (one module per command):
- `Set-Location d:\AnY-source\tests; python -m unittest test_cloud_account_oauth`
- `Set-Location d:\AnY-source\tests; python -m unittest test_cli_account`
- `Set-Location d:\AnY-source\tests; python -m unittest test_owner_lifecycle`
Expected: All PASS.

- [ ] **Step 5: Commit Task 2**

```powershell
git -C d:\AnY-source add bridge/cloud_account.py bridge/routes/system.py bridge/web.py bridge/cli_account.py bridge/terminal_account.py tests/test_cloud_account_oauth.py tests/test_cli_account.py
git -C d:\AnY-source commit -m "feat(cloud): add branded OAuth callback page, desktop return flag, and core keep-alive"
```

---

### Task 3: Electron Desktop Shell `any://` Protocol Handler & Dynamic Runtime Capability

**Files:**
- Create: `desktop_electron/protocol.cjs`
- Create: `desktop_electron/tests/protocol-return.cjs`
- Modify: `desktop_electron/main.cjs:1-60,550-796`
- Modify: `desktop_electron/preload.cjs:1-45`

**Interfaces:**
- Consumes: Task 2's `any://auth/return?attempt=<id>&status=<ok|cancelled|failed>` URL format; `readDistribution(app)` & `isMsixRuntime(app, distribution)` from `desktop_electron/core.cjs`.
- Produces:
  - `desktop_electron/protocol.cjs` exports:
    - `AUTH_PROTOCOL = 'any'`
    - `parseAuthReturnUrl(rawUrl) -> { attempt: string, status: 'ok'|'cancelled'|'failed' } | null`
    - `findAuthReturnInArgv(argv) -> { attempt: string, status: 'ok'|'cancelled'|'failed' } | null`
    - `isProtocolReturnEligible({ isPackaged, platform, distribution, isMsix, disableEnv }) -> boolean`
    - `shouldRegisterProtocolAtRuntime({ isPackaged, platform, distribution, isMsix, disableEnv }) -> boolean`
  - `window.anyDesktop` additions in `preload.cjs`:
    - `getProtocolReturnEnabled: () => Promise<boolean>` (`desktop:protocol-return-enabled`)
    - `onAuthReturn: (callback: (payload: { attempt: string, status: string }) => void) => () => void` (subscribes `desktop:auth-return` and sends `desktop:auth-return-ready`)

- [ ] **Step 1: Write failing unit tests in `desktop_electron/tests/protocol-return.cjs`**

Test matrix using `node:assert/strict`:
- `parseAuthReturnUrl('any://auth/return?attempt=abcDEF_0123456789-xyz&status=ok')` -> `{ attempt: 'abcDEF_0123456789-xyz', status: 'ok' }`.
- `parseAuthReturnUrl('any://auth/return?attempt=abcDEF_0123456789-xyz&status=cancelled&code=LEAK')` -> strips `code`, returns `{ attempt: 'abcDEF_0123456789-xyz', status: 'cancelled' }`.
- Rejects (`null`): `'http://auth/return'`, `'any://evil/return'`, `'any://auth/other'`, `'any://user:pass@auth/return'`, `'any://auth/return?attempt=../../etc/passwd'` (returns `attempt: ''` or valid status without traversal), `''`, `null`.
- `findAuthReturnInArgv(['AnY.exe', '--flag', 'any://auth/return?attempt=valid_attempt_id_12345&status=failed'])` -> returns parsed payload.
- `isProtocolReturnEligible`:
  - `win32` + `isPackaged: true` + `distribution: { channel: 'inno_setup', protocol: true }` -> `true` (and `shouldRegisterProtocolAtRuntime` -> `true`).
  - `win32` + `isPackaged: true` + `isMsix: true` -> `true` (and `shouldRegisterProtocolAtRuntime` -> `false`, MSIX never writes HKCU).
  - `win32` + `isPackaged: true` + `distribution: null` (`AnY-Desktop-*.zip` portable) -> `false` (and `shouldRegisterProtocolAtRuntime` -> `false`).
  - `darwin` + `isPackaged: true` -> `true` (`shouldRegisterProtocolAtRuntime` -> `false`, Info.plist handles macOS).
  - `linux` + `isPackaged: true` -> `false`.
  - Any platform with `isPackaged: false` or `disableEnv: '1'` -> `false`.

- [ ] **Step 2: Run test to verify it fails**

Run: `node d:\AnY-source\desktop_electron\tests\protocol-return.cjs`
Expected: FAIL (`Cannot find module '../protocol.cjs'`).

- [ ] **Step 3: Implement `desktop_electron/protocol.cjs`, update `desktop_electron/main.cjs` and `desktop_electron/preload.cjs`**

- `desktop_electron/protocol.cjs`: implement all 5 exports cleanly using `node:url` (`URL`). Strict regex `/^[\w-]{16,64}$/` for `attempt`; reject `url.username || url.password` and any non-`any:` / non-`auth` / non-`/return`.
- `desktop_electron/main.cjs`:
  - Require `{ AUTH_PROTOCOL, findAuthReturnInArgv, isProtocolReturnEligible, parseAuthReturnUrl, shouldRegisterProtocolAtRuntime } = require('./protocol.cjs')`.
  - Compute `distribution`, `msix`, `protocolReturnEnabled` once app starts; track `pendingAuthReturn = findAuthReturnInArgv(process.argv)` and `authReturnReady = false`.
  - Register `app.on('open-url', (event, rawUrl) => { event.preventDefault(); const parsed = parseAuthReturnUrl(rawUrl); if (parsed) handleAuthReturn(parsed); })` before `app.whenReady()`.
  - In `app.on('second-instance', (_event, argv) => ...)`: extract `parsed = findAuthReturnInArgv(argv)`; if `parsed` call `handleAuthReturn(parsed)` (which calls `showMainWindow({ bringToFront: true })` and dispatches/queues `desktop:auth-return`), else `showMainWindow()`.
  - Update `showMainWindow({ bringToFront = false } = {})` so `bringToFront` on Windows briefly toggles `window.setAlwaysOnTop(true)` then `window.setAlwaysOnTop(false)` around `window.focus()` to reliably surface above the browser.
  - Inside `app.whenReady()`: if `shouldRegisterProtocolAtRuntime(...)` call `app.setAsDefaultProtocolClient(AUTH_PROTOCOL)`.
  - In `registerIpc()`:
    - `handle('protocol-return-enabled', () => protocolReturnEnabled, '/')`
    - `ipcMain.on('desktop:auth-return-ready', event => { if (!workspaceEventAllowed(event, '/')) return; authReturnReady = true; flushPendingAuthReturn(); })`
    - Reset `authReturnReady = false` before reloading workspace (`loadWorkspace`).
- `desktop_electron/preload.cjs`:
  - Expose `getProtocolReturnEnabled: () => ipcRenderer.invoke('desktop:protocol-return-enabled')` and `onAuthReturn(callback)` (which listens on `'desktop:auth-return'` and calls `ipcRenderer.send('desktop:auth-return-ready')`).

- [ ] **Step 4: Run Node & Electron tests**

Run:
- `node d:\AnY-source\desktop_electron\tests\protocol-return.cjs`
- `node --check d:\AnY-source\desktop_electron\protocol.cjs`
- `node --check d:\AnY-source\desktop_electron\main.cjs`
- `node --check d:\AnY-source\desktop_electron\preload.cjs`
Expected: All PASS.

- [ ] **Step 5: Commit Task 3**

```powershell
git -C d:\AnY-source add desktop_electron/protocol.cjs desktop_electron/tests/protocol-return.cjs desktop_electron/main.cjs desktop_electron/preload.cjs
git -C d:\AnY-source commit -m "feat(desktop): add any:// auth-return protocol handler with dynamic runtime gating"
```

---

### Task 4: Desktop Login Button, Branded Google/Microsoft/GitHub OAuth UI, Cold/Hot Auth Return & Cloud Relay Status

**Files:**
- Modify: `index.html:38-43`
- Modify: `static/app/layout.css:61-78`
- Modify: `static/app/settings.css`
- Modify: `static/app/theme-i18n.js:10-30,115-135`
- Modify: `static/harness-ui.js:65-80`
- Modify: `static/cloud-account.js`
- Modify: `static/app/settings-center.js:650-730`
- Modify: `tests/test_harness_ui.py`

**Interfaces:**
- Consumes:
  - Task 1's `session.email` and `session.display_name`.
  - Task 2's `oauth_start` `client` parameter and `port_warning` response flag.
  - Task 3's `window.anyDesktop.getProtocolReturnEnabled()` and `window.anyDesktop.onAuthReturn(cb)`.
- Produces:
  - `#navCloudLoginBtn` in `index.html` `.nav-foot` (visible when `caps.enabled && !session`).
  - `#openCloudAccountBtn` in `index.html` `#accountMenu` (visible when `caps.enabled`).
  - `window.anyCloudAccount.getStatus()` returning `{ enabled: boolean, signed_in: boolean, label: string, email: string, display_name: string }` for `settings-center.js` Cloud Relay card integration.

- [ ] **Step 1: Add failing UI/contract tests in `tests/test_harness_ui.py`**

Add tests checking:
- `index.html` contains `#navCloudLoginBtn` inside `.nav-foot` and `#openCloudAccountBtn` inside `#accountMenu`.
- `static/cloud-account.js` exposes `getStatus()`, queries `getProtocolReturnEnabled()`, subscribes `onAuthReturn`, passes `client` in `oauth_start`, supports cold-start `attempt` polling when `oauth` is null, and renders Google / Microsoft / GitHub provider buttons with `data-oauth-provider` + icons.
- `static/app/settings-center.js` renders the Cloud Relay account status link inside the `network` tab pointing to `openAppSettings('cloud')`.

- [ ] **Step 2: Run `test_harness_ui` to verify new tests fail**

Run: `Set-Location d:\AnY-source\tests; python -m unittest test_harness_ui`
Expected: FAIL on the newly added assertions.

- [ ] **Step 3: Implement UI & client-side auth-return logic**

- `index.html` (`.nav-foot`):
  - Add `<button type="button" id="navCloudLoginBtn" class="nav-cloud-login" hidden>...</button>` above `#accountBtn`.
  - Add `<button type="button" id="openCloudAccountBtn" role="menuitem" hidden>...</button>` as the first button inside `#accountMenu`.
- `static/app/theme-i18n.js`:
  - Add `'nav.cloudLogin': '登录云账号'` (zh-CN) and `'nav.cloudLogin': 'Sign in'` (en).
- `static/app/layout.css`:
  - Style `.nav-cloud-login` cleanly inside `#rooms .nav-foot` (compact primary-tinted button, `min-height: 34px`, icon + label, hidden via `[hidden]{display:none}`).
- `static/harness-ui.js`:
  - Wire `#navCloudLoginBtn` and `#openCloudAccountBtn` clicks to `openAppSettings('cloud')`.
- `static/cloud-account.js`:
  - Track `protocolReturnEnabled` via `window.anyDesktop?.getProtocolReturnEnabled?.()` (default `false`).
  - Track `oauthPollTimer` so `onAuthReturn` can cancel pending wait and immediately run `pollNow()`.
  - Update `accountDisplayLabel()` to return `session.display_name || session.email || session.name || session.phone || session.account_label || 'AnY 账号'`, and `updateAccountMenu()` to toggle both `#navCloudLoginBtn` (`hidden = !caps?.enabled || active`) and `#openCloudAccountBtn` (`hidden = !caps?.enabled`, text updated cleanly without stripping icon span) and set `#accountName` + tooltip (`display_name` + `email`).
  - Upgrade `render()` login view:
    - Render crisp brand-icon buttons (`.cloud-oauth-grid` / `.cloud-oauth-btn`) for Google, Microsoft, GitHub with inline SVG icons and active-provider waiting state.
    - When `oauth_start` returns `port_warning: true`, remember it and append a helpful port-8765 hint if authorization subsequently expires/fails.
    - Render signed-in account summary card (`.cloud-profile-card`) showing avatar initial, primary label (`display_name || email`), secondary `email` if distinct, and cloud-relay identity badge.
  - Implement `handleAuthReturn({ attempt, status })`:
    - If `oauth && (!attempt || oauth.id === attempt)`: immediately cancel `oauthPollTimer` and trigger `pollNow()`.
    - Else if `!oauth && !session && attempt`: directly call `api('oauth_poll', { attempt })`; on `signed_in`, run `loginComplete()` and display status/toast; on error/cancelled, record status message and re-render if modal open.
  - Expose `getStatus()` on `window.anyCloudAccount`, and dispatch a custom `any:cloud-account-changed` window event when `session` or `caps` updates so open Settings → Network tab refreshes its Cloud Relay account bar automatically.
- `static/app/settings.css`:
  - Add polished styles for `.cloud-oauth-grid`, `.cloud-oauth-btn`, `.cloud-profile-card`, `.cloud-relay-account-bar`, light/dark theme compatible.
- `static/app/settings-center.js`:
  - In `tab === 'network'`, under the `cloud_relay` mode card, render `.cloud-relay-account-bar` using `root.anyCloudAccount?.getStatus?.()`: shows sign-in CTA button (`openAppSettings('cloud')`) when signed out, or current signed-in account label + manage button when signed in.

- [ ] **Step 4: Run frontend syntax checks & unit tests**

Run:
- `node --check d:\AnY-source\static\cloud-account.js`
- `node --check d:\AnY-source\static\harness-ui.js`
- `node --check d:\AnY-source\static\app\settings-center.js`
- `Set-Location d:\AnY-source\tests; python -m unittest test_harness_ui`
Expected: All PASS.

- [ ] **Step 5: Commit Task 4**

```powershell
git -C d:\AnY-source add index.html static/app/layout.css static/app/settings.css static/app/theme-i18n.js static/harness-ui.js static/cloud-account.js static/app/settings-center.js tests/test_harness_ui.py
git -C d:\AnY-source commit -m "feat(ui): add desktop cloud login button, provider OAuth UI, and auth-return wiring"
```

---

### Task 5: Cross-Platform Protocol Packaging (Inno Setup, MSIX, macOS) & `RUNTIME_ABI` 5 Sync

**Files:**
- Create: `packaging/inno_distribution.json`
- Modify: `packaging/any-desktop.iss:95-115`
- Modify: `desktop_electron/package-desktop.cjs:35-87`
- Modify: `packaging/verify_msix.py:90-125`
- Modify: `packaging/check_runtime_abi.py:34-43`
- Modify: `bridge/version.py:1-5`
- Modify: `packaging/runtime_abi_lock.json`
- Create: `tests/test_protocol_packaging.py`

**Interfaces:**
- Consumes: Task 3's `desktop_electron/protocol.cjs` contract (`channel: 'inno_setup'`, `channel: 'microsoft_store'`, `AUTH_PROTOCOL = 'any'`).
- Produces:
  - `packaging/inno_distribution.json`: `{"channel": "inno_setup", "format": "inno", "protocol": "any"}` installed to `{app}\resources\distribution.json` by Inno Setup (and NOT present in `AnY-Desktop-*.zip`).
  - `packaging/any-desktop.iss` `[Registry]` entries under `HKCU\Software\Classes\any` (non-`TEST_BUILD`, with `uninsdeletekey`).
  - `desktop_electron/package-desktop.cjs`: top-level `protocols: [{ name: 'AnY', schemes: ['any'] }]` (generates macOS `CFBundleURLTypes` AND Windows MSIX `<uap:Extension Category="windows.protocol"><uap:Protocol Name="any">`).
  - `packaging/verify_msix.py`: asserts `<uap:Protocol Name="any">` exists in `AppxManifest.xml` and returns `"protocols": ["any"]` in report.
  - `bridge/version.py`: `RUNTIME_ABI = 5`; `packaging/runtime_abi_lock.json` updated via `python packaging/check_runtime_abi.py --update-abi-lock`.

- [ ] **Step 1: Write failing tests in `tests/test_protocol_packaging.py`**

Test:
- `packaging/inno_distribution.json` is valid JSON with `channel == "inno_setup"` and `protocol == "any"`.
- `packaging/any-desktop.iss` copies `inno_distribution.json` to `{app}\resources\distribution.json` and registers `Software\Classes\any`, `URL Protocol`, and `Software\Classes\any\shell\open\command` pointing to `"{app}\AnY.exe" "%1"` guarded by `#ifndef TEST_BUILD`.
- `desktop_electron/package-desktop.cjs` declares `schemes: ['any']` in `protocols` and includes `protocol.cjs` (via `*.cjs` glob).
- `packaging/verify_msix.py` accepts a synthetic valid MSIX zip containing `<uap:Extension Category="windows.protocol"><uap:Protocol Name="any" /></uap:Extension>` and rejects one missing that protocol element.
- `packaging/check_runtime_abi.py` `shell_abi_files()` includes `desktop_electron/protocol.cjs`.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location d:\AnY-source\tests; python -m unittest test_protocol_packaging`
Expected: FAIL.

- [ ] **Step 3: Implement packaging changes and bump `RUNTIME_ABI`**

- Create `packaging/inno_distribution.json`.
- Update `packaging/any-desktop.iss`:
  - In `[Files]`, add `Source: "inno_distribution.json"; DestDir: "{app}\resources"; DestName: "distribution.json"; Flags: ignoreversion`.
  - Add `[Registry]` section (wrapped in `#ifndef TEST_BUILD`) registering `HKCU\Software\Classes\any` (`(Default)` = `"URL:AnY Protocol"`, `URL Protocol` = `""`, `DefaultIcon` = `"{app}\AnY.exe,0"`, `shell\open\command` = `"""{app}\AnY.exe"" ""%1"""`, `Flags: uninsdeletekey`).
- Update `desktop_electron/package-desktop.cjs`:
  - Add `protocols: [{ name: 'AnY', schemes: ['any'] }]` at top-level `config` (applies to both macOS `Info.plist` and Windows MSIX `AppxManifest.xml`).
- Update `packaging/verify_msix.py`:
  - Verify `root.findall(".//uap:Extension[@Category='windows.protocol']/uap:Protocol", NS)` includes `Name == "any"`, raise `RuntimeError` if missing, and include `"protocols": protocols` in returned dict.
- Update `packaging/check_runtime_abi.py`:
  - Add `"desktop_electron/protocol.cjs"` to `_SHELL_ABI_STATIC`.
- Update `bridge/version.py`:
  - Bump `RUNTIME_ABI = 5`.
- Run `python packaging/check_runtime_abi.py --update-abi-lock` to refresh `packaging/runtime_abi_lock.json`.

- [ ] **Step 4: Run packaging & ABI verification**

Run:
- `Set-Location d:\AnY-source\tests; python -m unittest test_protocol_packaging`
- `python d:\AnY-source\packaging\check_runtime_abi.py`
- `python d:\AnY-source\packaging\check_versions.py`
- `node --check d:\AnY-source\desktop_electron\package-desktop.cjs`
Expected: All PASS with zero errors.

- [ ] **Step 5: Commit Task 5**

```powershell
git -C d:\AnY-source add packaging/inno_distribution.json packaging/any-desktop.iss desktop_electron/package-desktop.cjs packaging/verify_msix.py packaging/check_runtime_abi.py bridge/version.py packaging/runtime_abi_lock.json tests/test_protocol_packaging.py
git -C d:\AnY-source commit -m "build(packaging): register any:// protocol across Windows/MSIX/macOS and bump RUNTIME_ABI 5"
```

---

### Task 6: Documentation, Full Regression Verification & Supabase Deployment Check

**Files:**
- Modify: `docs/CLOUD_ACCOUNT.md`

**Interfaces:**
- Consumes: All deliverables from Tasks 1–5.
- Produces: Updated `docs/CLOUD_ACCOUNT.md` documenting desktop login entrypoints, `any://auth/return` redirect behavior per distribution channel, real email/display name fields, and verification/deployment status.

- [ ] **Step 1: Update `docs/CLOUD_ACCOUNT.md`**

Document:
- Left-bottom `#navCloudLoginBtn` & `#openCloudAccountBtn` desktop entrypoints and Cloud Relay account status link.
- `any://auth/return` automatic app redirect for Windows Inno Setup, Windows MSIX, and macOS Electron; zero-registry loopback behavior for portable EXE, `AnY-Desktop-*.zip`, macOS Python, Linux unregistered, and CLI.
- `email` / `display_name` storage in private `any_cloud.accounts` and lazy backfill behavior.

- [ ] **Step 2: Run full verification suite (one Python test module per invocation)**

Run and confirm every check passes with zero failures:
- `python d:\AnY-source\packaging\check_runtime_abi.py`
- `python d:\AnY-source\packaging\check_versions.py`
- `ruff check d:\AnY-source\bridge d:\AnY-source\tests\test_cloud_account_oauth.py d:\AnY-source\tests\test_cli_account.py d:\AnY-source\tests\test_harness_ui.py d:\AnY-source\tests\test_protocol_packaging.py d:\AnY-source\packaging\check_runtime_abi.py d:\AnY-source\packaging\verify_msix.py`
- `mypy d:\AnY-source\bridge d:\AnY-source\bridge_boot.py`
- `node d:\AnY-source\desktop_electron\tests\protocol-return.cjs`
- `node d:\AnY-source\desktop_electron\tests\bundle-hot-restart.cjs`
- `Set-Location d:\AnY-source\desktop_electron; npx electron tests/smoke.cjs` (or `.\node_modules\.bin\electron.cmd tests/smoke.cjs`)
- Python modules individually: `test_cloud_account_oauth`, `test_cli_account`, `test_harness_ui`, `test_protocol_packaging`, `test_devices`, `test_owner_lifecycle`, `test_cli`, `test_runtime_hardening`.
- `node d:\AnY-source\tests\cloud_account_integration.mjs` (if Deno/PGlite available; if not, report clearly).

- [ ] **Step 3: Check Supabase CLI availability & deploy status for `vyqpldzqagrcmcebrlye`**

Check `supabase --version` / auth status (non-destructive). If authenticated to `vyqpldzqagrcmcebrlye` and user authorizes deployment, apply the new migration and deploy `any-cloud`; otherwise report exact commands needed to push the migration and deploy `any-cloud` so production starts returning `email` / `display_name` immediately.

- [ ] **Step 4: Commit docs**

```powershell
git -C d:\AnY-source add docs/CLOUD_ACCOUNT.md
git -C d:\AnY-source commit -m "docs(cloud): document desktop login entrypoints, any:// redirect, and profile display"
```
