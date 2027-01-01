const env = (key: string) => Deno.env.get(key) || "";
const supabase = env("SUPABASE_URL");
const service = env("SUPABASE_SERVICE_ROLE_KEY");
const anon = env("SUPABASE_ANON_KEY");
const official = supabase === "https://vyqpldzqagrcmcebrlye.supabase.co";
const officialPage = "https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html";
const callback = env("ANY_WECHAT_TEST_CALLBACK_URL");
const testKey = env("ANY_TEST_KEY");
const wechatId = env("ANY_WECHAT_TEST_APP_ID");
const wechatSecret = env("ANY_WECHAT_TEST_APP_SECRET");
const wechatToken = env("ANY_WECHAT_TEST_CALLBACK_TOKEN");
const wechat = Boolean(callback && wechatId && wechatSecret && wechatToken);
const sms = env("ANY_TEST_SMS_ENABLED") === "1";
const authFlag = env("ANY_CLOUD_SUPABASE_AUTH_ENABLED");
const supabaseAuth = Boolean(supabase && anon && (authFlag ? authFlag === "1" : official));
const oauthProviders = ["google", "azure", "github"];
const loopbackCallback = /^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/cloud\/oauth\/callback\/[\w-]{43}$/;
const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const testEnabled = testKey.length >= 32;
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const phonePattern = /^\+[1-9]\d{7,14}$/;
const consentVersion = "2026-12-relay";
const acceptedConsents = new Set(["2026-12-relay", "2026-11-test"]);
const relaySecret = env("ANY_RELAY_SIGNING_SECRET");
const relayBaseDomain = env("ANY_RELAY_BASE_DOMAIN").trim().toLowerCase().replace(/^\.+|\.+$/g, "");
const relayRegion = (env("ANY_RELAY_REGION").trim().toLowerCase() || "tw-asia-east1");
const relayControlUrl = env("ANY_RELAY_CONTROL_URL").trim();
const relayEnabled = Boolean(supabase && service && relaySecret.length >= 32 && /^[a-z0-9.-]+$/.test(relayBaseDomain));
// The product origin is independently provisioned. Never substitute a tunnel
// hostname when the gateway wildcard has not been deployed.
const gatewayDomain = env("ANY_RELAY_GATEWAY_DOMAIN").trim().toLowerCase().replace(/^\.+|\.+$/g, "");
const gatewayEnabled = relayEnabled && gatewayDomain !== relayBaseDomain &&
  gatewayDomain.length <= 218 && /^(?:[a-z\d][a-z\d-]*\.)+[a-z]{2,63}$/.test(gatewayDomain);
const relayLeaseSeconds = 900;
const relayRenewAfterSeconds = 480;
const relayHeartbeatSeconds = 180;
const pairPage = (() => {
  try {
    const url = new URL(env("ANY_CLOUD_PAIR_PAGE") || (official ? officialPage : ""));
    const local = url.protocol === "http:" && url.hostname === "127.0.0.1" && env("ANY_TEST_PORT");
    if ((url.protocol === "https:" || local) && !url.username && !url.password && !url.search && !url.hash) return url;
  } catch { /* Pairing is opt-in. */ }
})();
const pairCode = /^[a-f\d-]{72}$/i;
const mobileEnrollment = new Set(["oauth_start", "oauth_exchange", "email_send", "email_verify"]);
const mobileActions = new Set(["pair_check", "pair_oauth_start", "pair_oauth_exchange",
  "pair_email_send", "pair_email_verify", "pair_capabilities", "pair_session", "pair_logout",
  "pair_devices", "pair_rename", "pair_revoke", "pair_revoke_send", "pair_revoke_prepare", "pair_hosts",
  "pair_workspace_hosts", "pair_workspace_access_prepare", "pair_workspace_trust_send",
  "pair_workspace_trust_verify", "pair_workspace_access_issue",
  "pair_cli_check", "pair_cli_complete"]);
const encoder = new TextEncoder();
const secret = () => crypto.randomUUID() + crypto.randomUUID();
const json = (data: unknown, status = 200) => Response.json(data, {
  status, headers: { "cache-control": "no-store" },
});

type Obj = Record<string, unknown>;
const field = (data: Obj, key: string) => typeof data[key] === "string" ? data[key] : "";
const secureEqual = (a: string, b: string) => {
  const left = encoder.encode(a);
  const right = encoder.encode(b);
  let diff = left.length ^ right.length;
  for (let i = 0; i < right.length; i++) diff |= (left[i] || 0) ^ right[i];
  return diff === 0;
};

async function rpc(name: string, args: Obj) {
  const res = await fetch(supabase + "/rest/v1/rpc/" + name, {
    method: "POST", redirect: "error", signal: AbortSignal.timeout(6000),
    headers: { apikey: service, authorization: "Bearer " + service, "content-type": "application/json" },
    body: JSON.stringify(args),
  });
  if (!res.ok) throw new Error("Cloud database unavailable");
  return await res.json();
}
const qr = (p_action: string, p_data: Obj) => rpc("any_cloud_qr", { p_action, p_data });
const device = (p_action: string, p_token: string, p_data: Obj = {}) => rpc("any_cloud_device", {
  p_action, p_token, p_data,
});
const pair = (p_action: string, p_token: string, p_data: Obj) =>
  rpc("any_cloud_device_pair", { p_action, p_token, p_data });
const relayRpc = (p_action: string, p_token: string, p_data: Obj = {}) =>
  rpc("any_cloud_relay", { p_action, p_token, p_data });
const workspaceRpc = (p_action: string, p_token: string, p_data: Obj = {}) =>
  rpc("any_cloud_workspace", { p_action, p_token, p_data });

async function sha256Hex(value: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(value));
  return [...new Uint8Array(digest)].map((n) => n.toString(16).padStart(2, "0")).join("");
}

function base64UrlEncode(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function relayMac(value: string) {
  const key = await crypto.subtle.importKey(
    "raw", encoder.encode(relaySecret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, encoder.encode(value)));
}

async function gatewayFor(slug: string): Promise<string> {
  if (!gatewayEnabled || !/^[a-z0-9]{12}$/.test(slug)) return "";
  const mac = await relayMac("any-gateway-v1/" + slug);
  const alias = [...mac.slice(0, 16)].map(n => n.toString(16).padStart(2, "0")).join("");
  return "https://" + alias + "." + gatewayDomain;
}

async function signRelayLease(payload: Obj): Promise<string> {
  const body = base64UrlEncode(encoder.encode(JSON.stringify(payload)));
  return body + "." + base64UrlEncode(await relayMac(body));
}

async function auth(action: string, payload: Obj) {
  return await fetch(supabase + "/auth/v1/" + action, {
    method: "POST", redirect: "error", signal: AbortSignal.timeout(7000),
    headers: { apikey: anon, "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
}

function extractSupabaseProfile(user: unknown): { email: string; display_name: string } {
  if (!user || typeof user !== "object") return { email: "", display_name: "" };
  const record = user as Obj;
  const rawEmail = typeof record.email === "string" ? record.email.trim().toLowerCase() : "";
  const email = rawEmail.length > 0 && rawEmail.length <= 254 && emailPattern.test(rawEmail) ? rawEmail : "";
  const meta = record.user_metadata && typeof record.user_metadata === "object" ? (record.user_metadata as Obj) : {};
  let displayName = "";
  for (const key of ["full_name", "name", "preferred_username", "user_name"]) {
    const candidate = typeof meta[key] === "string" ? meta[key].trim() : "";
    if (candidate) {
      displayName = candidate.slice(0, 80);
      break;
    }
  }
  return { email, display_name: displayName };
}

async function fetchAdminSupabaseProfile(subject: string) {
  if (!supabase || !service || !uuid.test(subject)) return null;
  try {
    const res = await fetch(supabase + "/auth/v1/admin/users/" + encodeURIComponent(subject), {
      method: "GET", redirect: "error", signal: AbortSignal.timeout(2000),
      headers: { apikey: service, authorization: "Bearer " + service },
    });
    if (!res.ok) return null;
    const payload = await res.json();
    const profile = extractSupabaseProfile(payload);
    return profile.email || profile.display_name ? profile : null;
  } catch {
    return null;
  }
}

async function revokeDevice(action: string, token: string, data: Obj) {
  if (!token) return json({ error: "signed_out" }, 401);
  if (!supabaseAuth) return json({ error: "reauth_unavailable" }, 400);
  const id = field(data, "id");
  if (!uuid.test(id)) return json({ error: "invalid_request" }, 400);
  const code = field(data, "code");
  if (action === "revoke" && code && !/^\d{6,10}$/.test(code)) {
    return json({ error: "reauth_required" }, 403);
  }
  const check = (subject: string | null) => rpc("any_cloud_revoke_device", {
    p_token: token, p_id: id, p_subject: subject,
  });
  if (action === "revoke" && !code) {
    const result = await check("");
    if (result.ok) {
      try {
        await workspaceRpc("device_revoked", token, { installation: id });
      } catch {
        console.warn("Workspace trust cleanup unavailable during revoke");
      }
    }
    return finishRevoke(result);
  }
  const target = await check(null);
  if (target.error) return json(target, target.error === "signed_out" ? 401 : 400);
  if (action === "revoke_prepare" && target.verified) return json({ ok: true, verified: true });
  const profile = await fetchAdminSupabaseProfile(target.subject);
  if (!profile?.email) return json({ error: "reauth_unavailable" }, 400);
  if (action !== "revoke") {
    const sent = await auth("otp", { email: profile.email, create_user: false });
    if (sent.status === 429) return json({ error: "auth_wait" }, 429);
    return sent.ok ? json({ ok: true }) : json({ error: "email_failed" }, 502);
  }
  const proof = await auth("verify", { type: "email", email: profile.email, token: code });
  if (proof.status === 429) return json({ error: "auth_wait" }, 429);
  if (proof.status >= 500) return json({ error: "cloud_unavailable" }, 503);
  if (!proof.ok) return json({ error: "invalid_code" }, 400);
  const subject = (await proof.json())?.user?.id;
  if (typeof subject !== "string" || subject.toLowerCase() !== target.subject) {
    return json({ error: "invalid_code" }, 400);
  }
  const result = await check(subject.toLowerCase());
  if (result.ok) {
    try {
      await workspaceRpc("device_revoked", token, { installation: id });
    } catch {
      console.warn("Workspace trust cleanup unavailable during revoke");
    }
  }
  return finishRevoke(result);
}

async function finishRevoke(result: { error?: string; notify?: string; ok?: boolean }) {
  if (result.error) return json(result, result.error === "signed_out" ? 401 : 400);
  if (result.notify) await notify(result.notify);
  return json({ ok: result.ok === true });
}

async function enrollSupabaseUser(proof: Response, installation: string, name: string, invalid: string, pairing = "") {
  if (!proof.ok) {
    if (proof.status === 429) return json({ error: "auth_wait" }, 429);
    if (proof.status >= 500) return json({ error: "cloud_unavailable" }, 503);
    return json({ error: invalid }, 400);
  }
  const verified = await proof.json();
  const subject = verified?.user?.id;
  if (typeof subject !== "string" || !uuid.test(subject)) return json({ error: invalid }, 400);
  const profile = extractSupabaseProfile(verified?.user);
  // All linked Supabase identities return the same user UUID. Only Auth's
  // successful verification/exchange response is trusted, never client claims.
  const enrolled = pairing
    ? await pair("claim", "", { pairing, subject: subject.toLowerCase(), installation, name })
    : await rpc("any_cloud_login", {
      p_provider: "supabase", p_subject: subject.toLowerCase(), p_install: installation, p_label: name,
    });
  if (enrolled && typeof enrolled === "object" && typeof enrolled.token === "string" &&
      (profile.email || profile.display_name)) {
    try {
      await device("profile_update", enrolled.token, profile);
    } catch {
      console.warn("Account profile display update unavailable");
    }
  }
  return json(enrolled);
}

let access: { token: string; expires: number } | undefined;
async function wechatQR(id: string) {
  if (!access || access.expires <= Date.now()) {
    const url = new URL("https://api.weixin.qq.com/cgi-bin/token");
    url.search = new URLSearchParams({
      grant_type: "client_credential", appid: wechatId, secret: wechatSecret,
    }).toString();
    const data = await (await fetch(url, { signal: AbortSignal.timeout(6000) })).json();
    if (!data.access_token) throw new Error("WeChat token unavailable");
    access = { token: data.access_token, expires: Date.now() + (Number(data.expires_in) - 120) * 1000 };
  }
  const url = new URL("https://api.weixin.qq.com/cgi-bin/qrcode/create");
  url.searchParams.set("access_token", access.token);
  const result = await (await fetch(url, {
    method: "POST", signal: AbortSignal.timeout(6000),
    body: JSON.stringify({ expire_seconds: 240, action_name: "QR_STR_SCENE", action_info: { scene: { scene_str: id } } }),
  })).json();
  if (!result.ticket) throw new Error("WeChat QR unavailable");
  return "https://mp.weixin.qq.com/cgi-bin/showqrcode?ticket=" + encodeURIComponent(result.ticket);
}

async function acceptedCallback(url: URL) {
  const timestamp = url.searchParams.get("timestamp") || "";
  const nonce = url.searchParams.get("nonce") || "";
  if (!wechat || !/^\d{10}$/.test(timestamp) || !/^\w{1,64}$/.test(nonce) ||
      Math.abs(Date.now() / 1000 - Number(timestamp)) > 300) return false;
  const digest = await crypto.subtle.digest("SHA-1", encoder.encode([wechatToken, timestamp, nonce].sort().join("")));
  const hex = [...new Uint8Array(digest)].map((n) => n.toString(16).padStart(2, "0")).join("");
  return secureEqual(url.searchParams.get("signature") || "", hex);
}

function xmlField(xml: string, tag: string) {
  const match = xml.match(new RegExp("<" + tag + ">\\s*(?:<!\\[CDATA\\[([^<]*)\\]\\]>|([^<]*))\\s*</" + tag + ">"));
  return (match?.[1] ?? match?.[2] ?? "").trim();
}

async function wechatEvent(req: Request, url: URL) {
  if (!(await acceptedCallback(url))) return new Response("forbidden", { status: 403 });
  if (req.method === "GET") return new Response((url.searchParams.get("echostr") || "").slice(0, 128));
  if (req.method !== "POST") return new Response("method", { status: 405 });
  const xml = await req.text();
  if (xml.length > 8192 || xmlField(xml, "MsgType") !== "event") return new Response("success");
  const event = xmlField(xml, "Event").toLowerCase();
  const id = xmlField(xml, "EventKey").replace(/^qrscene_/, "");
  const from = xmlField(xml, "FromUserName");
  const to = xmlField(xml, "ToUserName");
  if (!["scan", "subscribe"].includes(event) || !uuid.test(id) ||
      !/^[\w-]{1,128}$/.test(from) || !/^[\w-]{1,128}$/.test(to)) return new Response("success");
  const approval = secret();
  const response = await qr("scan", { id, approval, subject: wechatId + ":" + from });
  if (response.status !== "scanned") return new Response("success");
  const link = new URL(callback);
  link.pathname = link.pathname.replace(/\/wechat\/?$/, "/approve");
  link.search = new URLSearchParams({ id, approval }).toString();
  return new Response(
    "<xml><ToUserName><![CDATA[" + from + "]]></ToUserName><FromUserName><![CDATA[" + to +
    "]]></FromUserName><CreateTime>" + Math.floor(Date.now() / 1000) +
    "</CreateTime><MsgType><![CDATA[text]]></MsgType><Content><![CDATA[确认登录 AnY 测试账号，请打开此链接：" +
    link.href + "]]></Content></xml>", { headers: { "content-type": "application/xml; charset=utf-8" } },
  );
}

function approvalPage(content: string) {
  return new Response('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>确认登录 AnY 测试账号</title><main><h1>确认登录 AnY 测试账号</h1>' + content + '</main>', {
    headers: {
      "content-type": "text/html; charset=utf-8", "cache-control": "no-store",
      "referrer-policy": "no-referrer", "content-security-policy": "default-src 'none'; form-action 'self'; frame-ancestors 'none'",
    },
  });
}

async function notify(topic: string) {
  try {
    const res = await fetch(supabase + "/realtime/v1/api/broadcast", {
      method: "POST", signal: AbortSignal.timeout(2000),
      headers: { apikey: service, "content-type": "application/json" },
      body: JSON.stringify({ messages: [{ topic, event: "session_changed", payload: {}, private: false }] }),
    });
    if (!res.ok) console.warn("Session notification unavailable");
  } catch {
    console.warn("Session notification unavailable");
  }
}

async function socialRpc(action: string, token: string, data: Record<string, unknown> = {}) {
  return await rpc("any_cloud_social", { p_action: action, p_token: token, p_data: data });
}

async function shareRpc(action: string, token: string, data: Record<string, unknown> = {}) {
  return await rpc("any_cloud_shares", { p_action: action, p_token: token, p_data: data });
}

async function handle(req: Request) {
  const url = new URL(req.url);
  const route = url.pathname.split("/").at(-1);
  if (route === "wechat") return await wechatEvent(req, url);
  if (route === "approve" && wechat) {
    const id = url.searchParams.get("id") || "";
    const approval = url.searchParams.get("approval") || "";
    if (!uuid.test(id) || approval.length !== 72) return json({ error: "invalid_request" }, 400);
    if (req.method === "GET") return approvalPage('<form method="post"><button>确认登录</button></form>');
    if (req.method !== "POST") return json({ error: "invalid_request" }, 405);
    const result = await qr("approve", { id, approval });
    return approvalPage(result.status === "confirmed" ? "<p>已确认，可以返回 AnY。</p>" : "<p>确认链接已失效，请返回 AnY 刷新二维码。</p>");
  }
  if (req.method !== "POST") return json({ error: "invalid_request" }, 405);
  const text = await req.text();
  if (text.length > 4096) return json({ error: "invalid_request" }, 413);
  let data: Obj;
  try {
    data = JSON.parse(text);
    if (!data || typeof data !== "object" || Array.isArray(data)) throw Error();
  } catch { return json({ error: "invalid_request" }, 400); }

  const requested = field(data, "action");
  const mobile = mobileActions.has(requested);
  const origin = req.headers.get("origin");
  if (origin && (origin !== pairPage?.origin || !mobile)) return json({ error: "invalid_request" }, 403);
  if (mobile && (!supabaseAuth || !pairPage)) return json({ error: "channel_unavailable" }, 400);
  const action = mobile ? requested.slice(5) : requested;
  const name = field(data, "name").trim();
  const installation = field(data, "installation");
  const token = req.headers.get("authorization")?.match(/^Bearer ([\da-f-]{64,72})$/i)?.[1] || "";
  const consent = acceptedConsents.has(field(data, "consent"));
  const enrollment = uuid.test(installation) && name.length > 0 && name.length <= 60 && consent;
  const allowed = testEnabled && secureEqual(req.headers.get("x-any-test-key") || "", testKey);
  const fixture = allowed && env("ANY_TEST_FIXTURES") === "1";
  if (action === "capabilities") {
    return json({ wechat: allowed && wechat, sms: allowed && sms, email: supabaseAuth,
      device_reauth: supabaseAuth,
      workspace_access: Boolean(supabase && service),
      agent_shares: Boolean(supabase && service),
      oauth: supabaseAuth ? oauthProviders : [], pairing: Boolean(supabaseAuth && pairPage),
      relay: relayEnabled, relay_sharing: gatewayEnabled,
      test: !official, consent_version: consentVersion });
  }
  if (action.startsWith("workspace_")) {
    if (!token) return json({ error: "signed_out" }, 401);
    if (!supabase || !service) return json({ error: "channel_unavailable" }, 400);
    if (["workspace_host_register", "workspace_host_heartbeat", "workspace_host_offline",
         "workspace_host_policy", "workspace_access_redeem", "workspace_session_check",
         "workspace_trust_approve"].includes(action)) {
      if (mobile) return json({ error: "invalid_request" }, 403);
      if (action === "workspace_access_redeem") {
        const ticket = field(data, "ticket");
        if (ticket.length < 32 || ticket.length > 200) return json({ error: "ACCESS_REVOKED" }, 403);
        const ticket_hash = await sha256Hex(ticket);
        const res = await workspaceRpc("access_redeem", token, { host_id: field(data, "host_id"), ticket_hash });
        return json(res, res.error === "signed_out" ? 401 : res.error ? 403 : 200);
      }
      if (action === "workspace_session_check") {
        const res = await workspaceRpc("session_check", token, data);
        return json(res, res.error === "signed_out" ? 401 : res.error ? 403 : 200);
      }
      if (action === "workspace_trust_approve") {
        const res = await workspaceRpc("trust_grant", token, {
          method: "trusted_device",
          target_installation: field(data, "target_installation"),
        });
        return json(res, res.error === "signed_out" ? 401 : res.error ? 403 : 200);
      }
      const rpcMap: Record<string, string> = {
        workspace_host_register: "register",
        workspace_host_heartbeat: "heartbeat",
        workspace_host_offline: "offline",
        workspace_host_policy: "policy",
      };
      const res = await workspaceRpc(rpcMap[action], token, data);
      return json(res, res.error === "signed_out" ? 401 : res.error ? 400 : 200);
    }
    if (action === "workspace_hosts") {
      const res = await workspaceRpc("list_hosts", token, {});
      // Browser connectors obtain their route only when redeeming an authorized ticket.
      if (mobile && Array.isArray(res.hosts)) {
        const hosts = res.hosts.map((h: Obj) => ({
          host_id: h.host_id, label: h.label, current: h.current, online: h.online,
          last_seen: h.last_seen, status: h.status, sharing_mode: h.sharing_mode,
        }));
        return json({ trusted: res.trusted === true, hosts });
      }
      return json(res, res.error === "signed_out" ? 401 : 200);
    }
    if (action === "workspace_access_prepare") {
      const res = await workspaceRpc("access_prepare", token, {});
      if (res.error) return json(res, res.error === "signed_out" ? 401 : 400);
      const { subject: _sub, ...safe } = res;
      return json(safe);
    }
    if (action === "workspace_trust_send" || action === "workspace_trust_verify") {
      const prep = await workspaceRpc("access_prepare", token, {});
      if (prep.error) return json(prep, prep.error === "signed_out" ? 401 : 400);
      if (prep.trusted) return json({ ok: true, trusted: true });
      if (!supabaseAuth) return json({ error: "reauth_unavailable" }, 400);
      const profile = await fetchAdminSupabaseProfile(typeof prep.subject === "string" ? prep.subject : "");
      if (!profile?.email) return json({ error: "reauth_unavailable" }, 400);
      if (action === "workspace_trust_send") {
        const sent = await auth("otp", { email: profile.email, create_user: false });
        if (sent.status === 429) return json({ error: "auth_wait", retry_after: 60 }, 429);
        return sent.ok ? json({ ok: true, retry_after: 60 }) : json({ error: "email_failed" }, 502);
      }
      const code = field(data, "code");
      if (!/^\d{6,10}$/.test(code)) return json({ error: "invalid_code" }, 400);
      const proof = await auth("verify", { type: "email", email: profile.email, token: code });
      if (proof.status === 429) return json({ error: "auth_wait" }, 429);
      if (proof.status >= 500) return json({ error: "cloud_unavailable" }, 503);
      if (!proof.ok) return json({ error: "invalid_code" }, 400);
      const subject = (await proof.json())?.user?.id;
      if (typeof subject !== "string" || subject.toLowerCase() !== String(prep.subject || "").toLowerCase()) {
        return json({ error: "invalid_code" }, 400);
      }
      const granted = await workspaceRpc("trust_grant", token, { method: "email_otp" });
      return json(granted, granted.error ? 400 : 200);
    }
    if (action === "workspace_access_issue") {
      const ticket = "wst_" + secret();
      const ticket_hash = await sha256Hex(ticket);
      const res = await workspaceRpc("access_issue", token, {
        host_id: field(data, "host_id"),
        scope: field(data, "scope"),
        allow_ai: data.allow_ai === true,
        purpose: field(data, "purpose"),
        ticket_hash,
      });
      if (res.error) {
        const code = res.error === "signed_out" ? 401
          : res.error === "rate_limited" ? 429
          : res.error === "HOST_OFFLINE" ? 503 : 403;
        return json(res, code);
      }
      return json({ ...res, ticket });
    }
    return json({ error: "invalid_request" }, 400);
  }
  if (["relay_lease", "relay_heartbeat", "relay_offline", "hosts"].includes(action)) {
    if (!token) return json({ error: "signed_out" }, 401);
    if (action === "hosts") {
      const result = await relayRpc("list_hosts", token, {});
      if (Array.isArray(result.hosts)) {
        result.hosts = await Promise.all(result.hosts.map(async (h: Obj) => {
          const meta = { label: h.label, online: h.online, last_seen: h.last_seen };
          if (mobile) return { ...meta, status: "CLIENT_TOO_OLD" };
          // Only this RPC represents managed relays. Do not reinterpret user URLs.
          const origin = field(h, "public_url");
          const slug = /^https:\/\/([a-z0-9]{12})\./.exec(origin)?.[1] || "";
          const gateway = await gatewayFor(slug);
          return { ...meta, id: h.id, public_url: gateway || origin };
        }));
      }
      return json(result, result.error === "signed_out" ? 401 : 200);
    }
    if (mobile) return json({ error: "invalid_request" }, 403);
    if (!relayEnabled) return json({ error: "channel_unavailable" }, 400);
    if (action === "relay_lease") {
      const label = field(data, "label").trim();
      const result = await relayRpc("lease", token, {
        base_domain: relayBaseDomain, region: relayRegion, label,
      });
      if (result.error) return json(result, result.error === "signed_out" ? 401 : 400);
      const exp = Math.floor(Date.now() / 1000) + relayLeaseSeconds;
      const leaseToken = await signRelayLease({
        v: 1, slug: result.slug, acc: result.account, ins: result.installation, reg: result.region, exp,
      });
      const tunnelUrl = relayControlUrl || ("wss://" + relayBaseDomain + "/v1/tunnel");
      return json({
        slug: result.slug,
        public_url: result.public_url,
        gateway_url: await gatewayFor(result.slug),
        tunnel_url: tunnelUrl,
        region: result.region,
        lease_token: leaseToken,
        expires_in: relayLeaseSeconds,
        renew_after: relayRenewAfterSeconds,
        heartbeat_interval: relayHeartbeatSeconds,
      });
    }
    const rpcAction = action === "relay_heartbeat" ? "heartbeat" : "offline";
    const result = await relayRpc(rpcAction, token, { label: field(data, "label").trim() });
    return json(result, result.error === "signed_out" ? 401 : result.error ? 400 : 200);
  }
  if (["host_bind", "host_poll", "host_recover"].includes(action)) {
    if (!supabase || !service || mobile || (action !== "host_poll" && !token)) return json({ error: "signed_out" }, 401);
    const result = await rpc("any_cloud_host_security", { p_action: action.slice(5), p_token: token, p_data: data });
    return json(result, result.error === "signed_out" ? 401 : result.error ? 403 : 200);
  }
  if (supabaseAuth && pairPage && action.startsWith("cli_")) {
    const operation = action.slice(4);
    const cli = (payload: Obj) => rpc("any_cloud_cli_login", { p_action: operation, p_data: payload });
    if (!mobile && operation === "create" && enrollment) {
      const provider = field(data, "provider");
      const challenge = field(data, "code_challenge");
      if (!oauthProviders.includes(provider) || !/^[\w-]{43}$/.test(challenge)) {
        return json({ error: "invalid_request" }, 400);
      }
      const key = secret();
      const user_code = crypto.randomUUID().replaceAll("-", "").slice(0, 12).toUpperCase();
      const result = await cli({ user_code, key, provider, name, challenge });
      if (!result.ok) return json({ error: "cloud_unavailable" }, 503);
      return json({ url: pairPage.href + "#cli", user_code, key });
    }
    if (!mobile && ["poll", "cancel"].includes(operation)) {
      const key = field(data, "key");
      if (pairCode.test(key)) return json(await cli({ key }));
    }
    const user_code = field(data, "user_code");
    if (mobile && /^[A-F0-9]{12}$/.test(user_code)) {
      if (operation === "check") return json(await cli({ user_code }));
      const code = field(data, "code");
      if (operation === "complete" && uuid.test(code)) return json(await cli({ user_code, code }));
    }
    return json({ error: "invalid_request" }, 400);
  }
  if (action === "pair_create" && supabaseAuth && pairPage) {
    if (!token) return json({ error: "signed_out" }, 401);
    const pairing = secret();
    const result = await pair("create", token, { pairing });
    if (result.error) return json(result, result.error === "signed_out" ? 401 : 400);
    const link = new URL(pairPage);
    link.hash = new URLSearchParams({ pairing }).toString();
    return json({ url: link.href, expires: result.expires });
  }
  const pairing = mobile && (action === "check" || mobileEnrollment.has(action)) ? field(data, "pairing") : "";
  if (mobile && (pairing || action === "check")) {
    if (!pairCode.test(pairing)) return json({ error: "pair_expired" }, 400);
    const check = await pair("check", "", { pairing });
    if (action === "check" || check.error) return json(check);
  }
  if (supabaseAuth && action === "oauth_start" && consent) {
    const provider = field(data, "provider");
    const redirect = field(data, "redirect_to");
    const challenge = field(data, "code_challenge");
    const expectedCallback = mobile ? redirect === pairPage?.href : loopbackCallback.test(redirect);
    if (!oauthProviders.includes(provider) || !expectedCallback || !/^[\w-]{43}$/.test(challenge)) {
      return json({ error: "invalid_request" }, 400);
    }
    const authorize = new URL(supabase + "/auth/v1/authorize");
    authorize.search = new URLSearchParams({
      provider, redirect_to: redirect, code_challenge: challenge, code_challenge_method: "s256",
    }).toString();
    if (provider === "azure") authorize.searchParams.set("scopes", "email");
    // Signing out of AnY leaves the browser's GitHub session intact.
    if (provider === "github") authorize.searchParams.set("prompt", "select_account");
    return json({ authorize: authorize.href });
  }
  if (supabaseAuth && action === "oauth_exchange" && enrollment) {
    const code = field(data, "code");
    const verifier = field(data, "verifier");
    if (!uuid.test(code) || !/^[\w-]{64}$/.test(verifier)) return json({ error: "invalid_callback" }, 400);
    return await enrollSupabaseUser(await auth("token?grant_type=pkce", {
      auth_code: code, code_verifier: verifier,
    }), installation, name, "invalid_callback", pairing);
  }
  if (supabaseAuth && ["email_send", "email_verify", "host_recovery_send", "host_recovery_login"].includes(action) && consent) {
    const email = field(data, "email").trim().toLowerCase();
    if (email.length > 254 || !emailPattern.test(email)) return json({ error: "invalid_request" }, 400);
    if (action === "email_send" || action === "host_recovery_send") {
      const sent = await auth("otp", { email, create_user: !pairing && action === "email_send" });
      if (sent.status === 429) return json({ error: "auth_wait", retry_after: 60 }, 429);
      return sent.ok ? json({ ok: true, retry_after: 60 }) : json({ error: "email_failed" }, 502);
    }
    const code = field(data, "code");
    if (!enrollment || !/^\d{6,10}$/.test(code)) return json({ error: "invalid_request" }, 400);
    const proof = await auth("verify", { type: "email", email, token: code });
    if (action === "host_recovery_login") {
      if (!proof.ok) return json({ error: "invalid_code" }, 400);
      const subject = (await proof.json()).user?.id;
      if (typeof subject !== "string" || !uuid.test(subject)) return json({ error: "invalid_code" }, 400);
      const result = await rpc("any_cloud_host_security", { p_action: "recover_login", p_token: "",
        p_data: { ...data, subject: subject.toLowerCase(), installation, name } });
      return json(result, result.error ? 403 : 200);
    }
    return await enrollSupabaseUser(proof, installation, name, "invalid_code", pairing);
  }
  if (action === "qr_create" && (allowed && wechat || fixture) && enrollment) {
    const key = secret();
    const result = await qr("create", { key, installation, name });
    if (!result.id) return json(result, 400);
    return json({ ...result, key, image: wechat && !fixture ? await wechatQR(result.id) : null });
  }
  if (action === "qr_poll" && allowed && (wechat || fixture)) {
    return json(await qr("poll", { id: field(data, "id"), key: field(data, "key") }));
  }
  if (action === "test_scan" && fixture) {
    const approval = secret();
    const subject = field(data, "subject");
    if (!/^[\w-]{1,80}$/.test(subject)) return json({ error: "invalid_request" }, 400);
    const state = await qr("scan", { id: field(data, "id"), subject: "fixture:" + subject, approval });
    return json({ ...state, approval: state.status === "scanned" ? approval : undefined });
  }
  if (action === "test_approve" && fixture) {
    return json(await qr("approve", { id: field(data, "id"), approval: field(data, "approval") }));
  }
  if (action === "sms_send" && allowed && sms && consent) {
    const phone = field(data, "phone");
    if (!phonePattern.test(phone)) return json({ error: "invalid_request" }, 400);
    if (!(await rpc("any_cloud_sms_reserve", { p_phone: phone }))) return json({ error: "sms_wait" }, 429);
    const res = await auth("otp", { phone, create_user: true, channel: "sms" });
    return res.ok ? json({ ok: true, retry_after: 60 }) : json({ error: "sms_failed", retry_after: 60 }, 502);
  }
  if (["sms_verify", "sms_bind"].includes(action) && allowed && sms && enrollment) {
    const phone = field(data, "phone");
    const code = field(data, "code");
    if (!phonePattern.test(phone) || !/^\d{6}$/.test(code) || (action === "sms_bind" && !token)) {
      return json({ error: "invalid_request" }, 400);
    }
    const verified = await auth("verify", { type: "sms", phone, token: code });
    if (!verified.ok) return json({ error: "invalid_code" }, 400);
    const proof = await verified.json();
    // Use only the provider-verified identity. The client's Supabase JWT is never returned.
    if (!proof.user?.id) return json({ error: "invalid_code" }, 400);
    if (action === "sms_bind") return json(await device("bind_phone", token, { subject: proof.user.id }));
    return json(await rpc("any_cloud_login", {
      p_provider: "phone-test", p_subject: proof.user.id, p_install: installation, p_label: name,
    }));
  }
  if (["revoke_send", "revoke_prepare", "revoke"].includes(action)) return await revokeDevice(action, token, data);
  if (action.startsWith("social_")) {
    if (!token) return json({ error: "signed_out" }, 401);
    const sub = action.slice("social_".length);
    if (sub === "directed_invite_prepare" || sub === "directed_invite_claim") {
      if (!gatewayEnabled) return json({ error: "host_offline" }, 503);
      const result = await rpc("any_cloud_invite_ticket", { p_action: sub, p_token: token, p_data: data });
      if (result.error) {
        const status = result.error === "signed_out" ? 401 : result.error === "host_offline" ? 503
          : result.error === "invite_used" ? 409 : result.error === "invite_expired" ? 410 : 403;
        return json({ error: result.error }, status);
      }
      if (sub === "directed_invite_claim") return json(result);
      const origin = await gatewayFor(field(result, "slug"));
      if (!origin) return json({ error: "host_offline" }, 503);
      return json({ ok: true, origin, ticket: result.ticket, invite_id: result.invite_id });
    }
    const allowedSocial = [
      "profile_get", "profile_set", "user_lookup",
      "friend_request_send", "friend_request_accept", "friend_request_reject", "friend_request_withdraw",
      "friend_list", "friend_remove", "block_add", "block_remove",
      "directed_invite_create", "directed_invite_list", "directed_invite_revoke", "directed_invite_redeem",
    ];
    if (!allowedSocial.includes(sub)) return json({ error: "invalid_action" }, 400);
    const key = sub === "friend_request_send" ? "target" : sub === "user_lookup" ? "query" : sub === "profile_set" ? "handle" : "";
    if (key && typeof data[key] === "string") data[key] = field(data, key).trim().replace(/^@/, "").trim();
    const sRes = await socialRpc(sub, token, data);
    const sCode = sRes?.error === "signed_out" ? 401
      : (sRes?.error === "account_mismatch" || sRes?.error === "blocked" || sRes?.error === "invite_revoked" || sRes?.error === "forbidden") ? 403
      : sRes?.error === "invite_used" ? 409
      : sRes?.error ? 400 : 200;
    return json(sRes, sCode);
  }
  if (action.startsWith("share_")) {
    if (!token) return json({ error: "signed_out" }, 401);
    const allowedShare = ["share_create", "share_list", "share_accept", "share_revoke"];
    if (!allowedShare.includes(action)) return json({ error: "invalid_action" }, 400);
    const shRes = await shareRpc(action, token, data);
    const shCode = shRes?.error === "signed_out" ? 401
      : (shRes?.error === "forbidden" || shRes?.error === "blocked" || shRes?.error === "share_revoked") ? 403
      : shRes?.error ? 400 : 200;
    return json(shRes, shCode);
  }
  if (!["session", "devices", "rename", "logout", "preferences", "sync"].includes(action)) {
    return json({ error: "channel_unavailable" }, 400);
  }
  if (!token) return json({ error: "signed_out" }, 401);
  if (action === "logout" && token) {
    try {
      await workspaceRpc("device_revoked", token, {});
    } catch {
      console.warn("Workspace cleanup unavailable during logout");
    }
  }
  const result = await device(action, token, {
    name, id: field(data, "id"), version: data.version, preferences: data.preferences,
  });
  if (result.notify) {
    await notify(result.notify);
    delete result.notify;
  }
  if (action === "session" && result && typeof result === "object") {
    const supabaseSubject = typeof result.supabase_subject === "string" ? result.supabase_subject : "";
    delete result.supabase_subject;
    if (!result.error && !result.email && !result.display_name && supabaseSubject) {
      const backfilled = await fetchAdminSupabaseProfile(supabaseSubject);
      if (backfilled) {
        if (backfilled.email) result.email = backfilled.email;
        if (backfilled.display_name) result.display_name = backfilled.display_name;
        try {
          await device("profile_update", token, backfilled);
        } catch {
          console.warn("Account profile backfill persistence unavailable");
        }
      }
    }
  }
  if (mobile && action === "session" && !result.error) return json({ ok: true });
  if (action === "session" && result.topic && anon && supabase.startsWith("https://")) {
    result.realtime = supabase.replace(/^https:/, "wss:") + "/realtime/v1/websocket?" +
      new URLSearchParams({ apikey: anon, vsn: "1.0.0" });
  }
  return json(result, result.error === "signed_out" ? 401 : result.error === "conflict" ? 409 : 200);
}

const testPort = env("ANY_TEST_PORT");
Deno.serve(testPort ? { hostname: "127.0.0.1", port: Number(testPort) } : { port: 8000 }, async (req) => {
  const origin = req.headers.get("origin");
  const cors = origin && origin === pairPage?.origin;
  if (req.method === "OPTIONS") {
    return new Response(null, { status: cors ? 204 : 403, headers: cors ? {
      "access-control-allow-origin": origin,
      "access-control-allow-methods": "POST",
      "access-control-allow-headers": "authorization, content-type",
      vary: "Origin",
    } : { vary: "Origin" } });
  }
  let response;
  try {
    response = await handle(req);
  } catch {
    // Provider payloads, credentials and session tokens stay out of logs.
    response = json({ error: "cloud_unavailable" }, 503);
  }
  response.headers.append("vary", "Origin");
  if (cors) response.headers.set("access-control-allow-origin", origin);
  return response;
});
