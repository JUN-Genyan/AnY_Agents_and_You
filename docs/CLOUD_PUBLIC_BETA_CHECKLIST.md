# AnY Cloud Public Beta Readiness Checklist (Overseas Launch)

**Audited project**: `vyqpldzqagrcmcebrlye` (`ap-northeast-1`, Postgres `17.12`, `any-cloud` v20)  
**Audit date**: 2026-12-26

## 1. Completed & Verified Automatically

- **Schema & RLS isolation**: All 20 tables under private schema `any_cloud` have RLS enabled and zero grants to `PUBLIC`, `anon`, or `authenticated`. All 12 `public.any_cloud_*` RPC functions are restricted to `service_role` only.
- **Database performance**: Added covering indexes for all 4 previously unindexed foreign keys (`idx_blocks_blocked`, `idx_friend_requests_to_account`, `idx_friendships_account_b`, `idx_workspace_tickets_target_host`) via migration `20261226093043_any_cloud_fk_indexes`.
- **Quota & heartbeat optimization (3×–4× lower Edge Function usage)**:
  - Applied migration `20261226093136_any_cloud_relay_lease_window` extending `relay_hosts.online_until` to `360s`.
  - Deployed `any-cloud` v20 (`verify_jwt: false`, `ACTIVE`) with `relayLeaseSeconds = 900`, `relayRenewAfterSeconds = 480`, `relayHeartbeatSeconds = 180`.
  - Updated `bridge/workspace_access.py` heartbeat interval from `45s` to `180s` with `lease_seconds = 300`.
- **Live endpoint & relay verification**:
  - `https://vyqpldzqagrcmcebrlye.supabase.co/functions/v1/any-cloud` `capabilities` returns `200` with `email`, `device_reauth`, `workspace_access`, `agent_shares`, `oauth: ["google","azure","github"]`, `pairing`, `relay`, `test: false`.
  - `pair_capabilities` with `Origin: https://jun-genyan.github.io` returns `200` with matching `Access-Control-Allow-Origin`.
  - GCP relay node `https://35-236-133-251.sslip.io/healthz` returns `200`.
  - Relay `OFFLINE_HTML` in `cloud/relay/server.mjs` updated to bilingual English + Chinese (needs redeploy to GCP node).
- **Supabase Auth public settings**: `disable_signup: false`, `anonymous_users: false`, `email: true`, `google: true`, `azure: true` (`/common` multi-tenant + personal), `github: true`.

## 2. External Dashboard Action Items (Must Verify Before Public Announcement)

### P0 — Critical Blocker Caught in Live `auth_logs`

- [ ] **Supabase Dashboard → Authentication → URL Configuration**:
  - Live `auth_logs` on `2026-12-26` confirmed that OAuth requests with `redirect_to=https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html` currently **fall back silently to the old Site URL** `https://lugen4570-hash.github.io/AnY_Agents_and_You/pair-device.html`!
  - **Fix**:
    1. Change **Site URL** to: `https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html`
    2. Add to **Redirect URLs**:
       - `https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html`
       - `http://127.0.0.1:*/cloud/oauth/callback/*` (or keep `http://127.0.0.1:8765/cloud/oauth/callback/*` alongside port wildcard)

### P0 — External OAuth & Email Delivery Checks

- [ ] **Google Cloud Console → Google Auth Platform → Audience**:
  - Confirm **Publishing status** is **In production** (if still in *Testing*, external overseas users get `Error 403: access_denied`).
  - Verify app name, logo, privacy policy URL (`https://jun-genyan.github.io/AnY_Agents_and_You/cloud-privacy.html`), and authorized redirect URI `https://vyqpldzqagrcmcebrlye.supabase.co/auth/v1/callback`.
- [ ] **GitHub OAuth App & Microsoft Entra ID**:
  - Update Homepage URL / branding from `lugen4570-hash` to `https://jun-genyan.github.io/AnY_Agents_and_You/`.
  - Confirm Microsoft app supports personal Microsoft accounts + work/school accounts (`common` endpoint is already active).
- [ ] **Supabase Dashboard → Authentication → Emails (Custom SMTP & Templates)**:
  - Confirm **Custom SMTP** is enabled (Supabase built-in mailer only sends to project team members and is capped to a few emails/hour).
  - Verify SPF / DKIM / DMARC for the sender domain so OTP emails do not land in Gmail/Outlook spam.
  - Ensure **Magic Link / OTP** and **Confirm signup** email templates are clear English and display `{{ .Token }}`.

### P1 — Operational & Security Hygiene

- [ ] **Supabase Dashboard → Authentication → Providers / Attack Protection**:
  - Optionally enable **Leaked Password Protection** (clears the sole remaining `WARN` in Supabase security advisors) and review Auth OTP rate limits (`email` sends per hour per IP).
- [ ] **Supabase SQL Editor (optional audit table cleanup)**:
  - Periodically prune historical keepalive rows in `any_cloud.workspace_audit` (`DELETE FROM any_cloud.workspace_audit WHERE created_at < now() - interval '30 days';`).
- [ ] **GCP Relay VM (`35.236.133.251`, `e2-micro`)**:
  - Sync updated `cloud/relay/server.mjs` (bilingual offline page) and monitor memory/tunnel count (`maxHosts = 500`) as overseas beta traffic grows; consider adding a US/EU relay region (`us-west` / `eu-central`) if transatlantic latency becomes noticeable.
