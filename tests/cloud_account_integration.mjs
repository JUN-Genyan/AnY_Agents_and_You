/* Local E2E: real Edge Function, Python owner endpoints and SQL migration.
 * PGlite supplies Postgres and a local HTTP shim stands in for Supabase gateways.
 */
import { strict as assert } from 'node:assert';
import { spawn } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { mkdtemp, mkdir, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createServer as createTCPServer } from 'node:net';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

const temporary = resolve('.test-tmp');
const modules = resolve(process.env.ANY_CLOUD_TEST_MODULES || '.test-tmp/cloud-tools/node_modules');
const { PGlite } = await import(pathToFileURL(resolve(modules, '@electric-sql/pglite/dist/index.js')).href);
const deno = process.env.ANY_CLOUD_TEST_DENO || 'deno';
const root = await mkdtemp(resolve(temporary, 'cloud-e2e-'));
const { pgcrypto } = await import(pathToFileURL(resolve(modules, '@electric-sql/pglite/dist/contrib/pgcrypto.js')).href);
const db = new PGlite({ extensions: { pgcrypto } });
const processes = [];
const localBackends = [];
const testKey = randomUUID() + randomUUID();
const store = new Map();
const mail = new Map();
const grants = new Map();
const linkedUser = randomUUID();
const linkedEmail = 'linked@example.test';
const cloudHostSubject = randomUUID();
const recoveryEmail = 'recovery@example.test';
const otp = '12345678';
const challengeFor = verifier => createHash('sha256').update(verifier).digest('base64url');
const notifications = [];
let gateway;

async function availablePort() {
  const sock = createTCPServer().listen(0, '127.0.0.1');
  await new Promise(resolve => sock.once('listening', resolve));
  const port = sock.address().port;
  await new Promise(resolve => sock.close(resolve));
  // Windows can assign low ephemeral ports such as 10080, which Fetch blocks.
  if (port <= 10080) return availablePort();
  return port;
}

function start(executable, args, env) {
  const proc = spawn(executable, args, { env: { ...process.env, ...env }, stdio: ['ignore', 'pipe', 'pipe'] });
  proc.stdout.on('data', bytes => process.stdout.write(bytes));
  proc.stderr.on('data', bytes => process.stderr.write(bytes));
  processes.push(proc);
  return proc;
}

async function waitFor(url) {
  for (let attempts = 0; attempts < 60; attempts++) {
    try { return await fetch(url); } catch (_) { await delay(250); }
  }
  throw Error('Service did not start: ' + url);
}

async function body(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return JSON.parse(Buffer.concat(chunks).toString('utf8'));
}
function reply(res, payload, code = 200) {
  res.writeHead(code, { 'Content-Type': 'application/json' }).end(JSON.stringify(payload));
}

const queries = {
  any_cloud_login: ['p_provider', 'p_subject', 'p_install', 'p_label'],
  any_cloud_device: ['p_action', 'p_token', 'p_data'],
  any_cloud_revoke_device: ['p_token', 'p_id', 'p_subject'],
  any_cloud_device_pair: ['p_action', 'p_token', 'p_data'],
  any_cloud_host_security: ['p_action', 'p_token', 'p_data'],
  any_cloud_relay: ['p_action', 'p_token', 'p_data'],
  any_cloud_workspace: ['p_action', 'p_token', 'p_data'],
  any_cloud_invite_ticket: ['p_action', 'p_token', 'p_data'],
  any_cloud_social: ['p_action', 'p_token', 'p_data'],
  any_cloud_shares: ['p_action', 'p_token', 'p_data'],
  any_cloud_cli_login: ['p_action', 'p_data'],
  any_cloud_qr: ['p_action', 'p_data'],
  any_cloud_sms_reserve: ['p_phone'],
};
try {
  await db.exec('create role anon; create role authenticated; create role service_role;');
  await db.exec('create schema extensions; create extension pgcrypto with schema extensions;');
  for (const migration of (await readdir('supabase/migrations')).filter(name => name.endsWith('.sql')).sort()) {
    await db.exec(await readFile(resolve('supabase/migrations', migration), 'utf8'));
  }
  for (const role of ['anon', 'authenticated']) {
    for (const fn of ['public.any_cloud_device(text,text,jsonb)', 'public.any_cloud_login(text,text,uuid,text)',
      'public.any_cloud_device_pair(text,text,jsonb)', 'public.any_cloud_host_security(text,text,jsonb)',
      'public.any_cloud_workspace(text,text,jsonb)', 'public.any_cloud_invite_ticket(text,text,jsonb)', 'public.any_cloud_social(text,text,jsonb)',
      'public.any_cloud_shares(text,text,jsonb)', 'public.any_cloud_cli_login(text,jsonb)', 'public.any_cloud_relay(text,text,jsonb)', 'public.any_cloud_revoke_device(text,uuid,text)']) {
      assert.equal((await db.query('select has_function_privilege($1, $2, \'execute\') as allowed', [role, fn])).rows[0].allowed, false);
    }
  }
  gateway = createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://127.0.0.1');
      if (req.method === 'GET' && /^\/(?:pair-device\.(?:html|css|js)|site-i18n\.js)$/.test(url.pathname)) {
        const type = url.pathname.split('.').at(-1);
        const content = await readFile('website' + url.pathname, 'utf8');
        return res.writeHead(200, { 'Content-Type': { html: 'text/html; charset=utf-8', css: 'text/css', js: 'text/javascript' }[type] })
          .end(content.replace('https://vyqpldzqagrcmcebrlye.supabase.co/functions/v1/any-cloud', edge)
            // Production permits only HTTPS. The fixture's Edge process uses an ephemeral loopback port.
            .replace('connect-src https:;', 'connect-src https: ' + new URL(edge).origin + ';'));
      }
      if (req.method === 'GET' && url.pathname === '/auth/v1/authorize') {
        const redirect = new URL(url.searchParams.get('redirect_to'));
        const provider = url.searchParams.get('provider');
        assert.ok(['google', 'azure', 'github'].includes(provider));
        assert.equal(url.searchParams.get('code_challenge_method'), 's256');
        assert.equal(url.searchParams.get('scopes'), provider === 'azure' ? 'email' : null);
        assert.equal(url.searchParams.get('prompt'), provider === 'github' ? 'select_account' : null);
        const code = randomUUID();
        grants.set(code, { challenge: url.searchParams.get('code_challenge'), provider });
        redirect.searchParams.set('code', code);
        return res.writeHead(302, { Location: redirect.href }).end();
      }
      if (req.method === 'GET' && url.pathname.startsWith('/auth/v1/admin/users/')) {
        if (req.headers.apikey !== 'local-service' || req.headers.authorization !== 'Bearer local-service') return reply(res, {}, 403);
        const uid = decodeURIComponent(url.pathname.slice('/auth/v1/admin/users/'.length));
        if (uid === linkedUser) {
          return reply(res, { id: linkedUser, email: linkedEmail, user_metadata: { full_name: 'Backfilled User' } });
        }
        return reply(res, { error: 'not_found' }, 404);
      }
      if (req.method === 'GET') return reply(res, {}, 404);
      const data = await body(req);
      const name = req.url.split('/').at(-1);
      if (req.url.startsWith('/rest/v1/rpc/') && queries[name]) {
        if (req.headers.apikey !== 'local-service') return reply(res, {}, 403);
        const keys = queries[name];
        const args = keys.map(key => key === 'p_data' ? JSON.stringify(data[key]) : data[key]);
        const { rows } = await db.query('select public.' + name + '(' + keys.map((_, i) => '$' + (i + 1)).join(',') + ') as value', args);
        return reply(res, rows[0].value);
      }
      if (url.pathname.startsWith('/auth/v1/') && req.headers.apikey !== 'local-anon') return reply(res, {}, 403);
      if (req.url === '/auth/v1/otp') {
        if (data.email) {
          assert.equal(typeof data.create_user, 'boolean');
          if (mail.has(data.email)) return reply(res, { code: 'over_email_send_rate_limit' }, 429);
          mail.set(data.email, { expires: Date.now() + 60000 });
          return reply(res, {});
        }
        if (!store.has(data.phone)) store.set(data.phone, randomUUID());
        return reply(res, {});
      }
      if (req.url === '/auth/v1/verify') {
        if (data.type === 'email') {
          const message = mail.get(data.email);
          if (data.token !== otp || !message || message.expires <= Date.now()) return reply(res, { code: 'otp_expired' }, 403);
          mail.delete(data.email);
          const id = data.email === linkedEmail ? linkedUser : data.email === recoveryEmail ? cloudHostSubject : randomUUID();
          return reply(res, { access_token: 'supabase-access', refresh_token: 'supabase-refresh', user: { id, email: linkedEmail } });
        }
        if (data.token !== '123456' || !store.has(data.phone)) return reply(res, {}, 400);
        return reply(res, { user: { id: store.get(data.phone) } });
      }
      if (req.url === '/auth/v1/token?grant_type=pkce') {
        const grant = grants.get(data.auth_code);
        if (!grant || challengeFor(data.code_verifier) !== grant.challenge) return reply(res, { code: 'bad_code_verifier' }, 400);
        grants.delete(data.auth_code);
        return reply(res, { access_token: 'supabase-access', refresh_token: 'supabase-refresh', user: {
          id: linkedUser, email: grant.provider + '@different.test',
          user_metadata: { full_name: 'Linked Tester' },
          app_metadata: { provider: grant.provider },
        } });
      }
      if (req.url === '/realtime/v1/api/broadcast') {
        notifications.push(...data.messages);
        return reply(res, {});
      }
      return reply(res, {}, 404);
    } catch (error) {
      console.error(error);
      reply(res, {}, 500);
    }
  }).listen(0, '127.0.0.1');
  await new Promise(resolve => gateway.once('listening', resolve));
  const edgePort = await availablePort();
  const edge = 'http://127.0.0.1:' + edgePort + '/any-cloud';
  const pairPage = 'http://127.0.0.1:' + gateway.address().port + '/pair-device.html';
  const relaySecret = 'r'.repeat(48);
  start(deno, ['run', '--allow-net', '--allow-env', 'supabase/functions/any-cloud/index.ts'], {
    SUPABASE_URL: 'http://127.0.0.1:' + gateway.address().port,
    SUPABASE_SERVICE_ROLE_KEY: 'local-service', SUPABASE_ANON_KEY: 'local-anon',
    ANY_CLOUD_SUPABASE_AUTH_ENABLED: '1',
    ANY_CLOUD_PAIR_PAGE: pairPage,
    ANY_RELAY_SIGNING_SECRET: relaySecret,
    ANY_RELAY_BASE_DOMAIN: 'relay.test.local',
    ANY_RELAY_GATEWAY_DOMAIN: 'product.test',
    ANY_RELAY_REGION: 'tw-asia-east1',
    ANY_TEST_KEY: testKey, ANY_TEST_FIXTURES: '1', ANY_TEST_SMS_ENABLED: '1', ANY_TEST_PORT: String(edgePort),
  });
  await waitFor(edge);

  async function client(name, cloud = true) {
    const port = await availablePort();
    const dataDir = resolve(root, name);
    await mkdir(dataDir);
    // Capture the system-browser handoff without changing the production launcher.
    const core = `
import os, runpy, webbrowser
from pathlib import Path
def open_browser(url):
    Path(os.environ['ROUNDTABLE_LOG_DIR'], 'opened-url').write_text(url, encoding='utf-8')
    return True
webbrowser.open = open_browser
# Route only the test gateway alias to the issuing Python core.
import urllib.request, json
original_open = urllib.request.OpenerDirector.open
def local_gateway(self, req, *args, **kwargs):
    if isinstance(req, urllib.request.Request) and req.host.endswith('.product.test') and (req.selector == '/api/social/invites/redeem' or req.selector.startswith('/api/external/messages') or req.selector == '/api/post'):
        if req.selector == '/api/social/invites/redeem':
            assert not req.has_header('Authorization')
            assert set(json.loads(req.data)) == {'code', 'ticket', 'device_label'}
        base = Path(os.environ['ROUNDTABLE_LOG_DIR'], 'invite-target').read_text()
        assert base.startswith('http://127.0.0.1:')
        req.full_url = base + req.selector
    return original_open(self, req, *args, **kwargs)
urllib.request.OpenerDirector.open = local_gateway
runpy.run_path('roundtable.py', run_name='__main__')
`;
    start(process.env.ANY_CLOUD_TEST_PYTHON || 'python', ['-c', core], {
      PYTHONUTF8: '1', ROUNDTABLE_PORT: String(port), ROUNDTABLE_LOG_DIR: dataDir,
      ROUNDTABLE_NO_BROWSER: '1', ROUNDTABLE_OWNER_LIFECYCLE: '0',
      ANY_TEST_CLOUD_URL: cloud ? edge : '', ANY_TEST_CLOUD_KEY: cloud ? testKey : '',
    });
    const base = 'http://127.0.0.1:' + port;
    const html = await (await waitFor(base)).text();
    let token = html.match(/name="rt-token" content="([^"]+)"/)[1];
    const backend = {
      base, dataDir, get token() { return token; },
      async call(action, data = {}) {
        const send = () => fetch(base + '/api/cloud/account', {
          method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': token },
          body: JSON.stringify({ action, ...data }),
        });
        let response = await send();
        if (response.status === 403) {
          const page = await (await waitFor(base)).text();
          const refreshed = page.match(/name="rt-token" content="([^"]+)"/)?.[1];
          if (refreshed && refreshed !== token) {
            token = refreshed;
            response = await send();
          }
        }
        return await response.json();
      },
    };
    localBackends.push(backend);
    return backend;
  }

  async function fixture(action, data) {
    return await (await fetch(edge, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Any-Test-Key': testKey },
      body: JSON.stringify({ ...data, action }),
    })).json();
  }

  const [first, second, third] = await Promise.all([client('a'), client('b'), client('c')]);
  const consent = { consent: '2026-11-test' };
  assert.equal((await first.call('capabilities')).wechat, false);
  assert.equal((await first.call('session')).error, 'signed_out');
  assert.equal((await first.call('qr_create')).error, 'channel_unavailable');
  const expired = await first.call('qr_create', consent);
  await db.exec("update any_cloud.qr set expires_at = now() - interval '1 second'");
  assert.equal((await first.call('qr_poll', expired)).status, 'expired');

  async function login(client, subject) {
    const created = await client.call('qr_create', consent);
    assert.ok(created.attempt);
    assert.equal(created.key, undefined);
    assert.equal((await client.call('qr_poll', created)).status, 'pending');
    const persisted = JSON.parse(await readFile(resolve(client.dataDir, 'cloud-account.json')));
    const { rows } = await db.query('select id from any_cloud.qr where installation = $1 order by expires_at desc', [persisted.installation]);
    const id = rows[0].id;
    const { approval } = await fixture('test_scan', { id, subject });
    assert.ok(approval);
    assert.equal((await client.call('qr_poll', created)).status, 'scanned');
    assert.equal((await fixture('test_approve', { id, approval: 'invalid' })).error, 'invalid_request');
    assert.equal((await fixture('test_approve', { id, approval })).status, 'confirmed');
    const result = await client.call('qr_poll', created);
    assert.equal(result.token, undefined);
    return result;
  }

  const a = await login(first, 'account-a');
  assert.ok(a.signed_in);
  assert.ok((await first.call('rename', { name: '开发机' })).ok);
  const empty = await first.call('preferences');
  const initial = await first.call('sync', { version: empty.version, preferences: { theme: 'dark', language: 'zh-CN' } });
  assert.equal(initial.version, 1);
  const b = await login(second, 'account-a');
  assert.equal(b.account, a.account);
  assert.deepEqual(await second.call('preferences'), initial);
  const devices = await first.call('devices');
  assert.equal(devices.devices[0].name, '开发机');
  assert.equal(devices.devices.length, 2);

  await db.query('update any_cloud.accounts set device_limit = 2 where id = $1', [a.account]);
  assert.equal((await login(third, 'account-a')).error, 'device_limit');
  const c = await login(third, 'account-b');
  assert.ok(c.signed_in && c.account !== a.account);
  assert.deepEqual(await third.call('preferences'), { version: 0, preferences: {} });

  async function ownerPost(core, path, data) {
    const res = await fetch(core.base + '/api/' + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': core.token },
      body: JSON.stringify(data),
    });
    return await res.json();
  }
  assert.ok((await first.call('social_profile_set', { handle: 'alice' })).ok);
  assert.ok((await third.call('social_profile_set', { handle: '@bob' })).ok);
  const sent = await ownerPost(first, 'social/friends/request', { target: '@bob' });
  assert.equal(sent.to_account, c.account);
  assert.ok((await third.call('social_friend_request_accept', { request_id: sent.request_id })).ok);
  const room = await ownerPost(first, 'rooms/new', { title: 'Invite test' });
  const invite = await ownerPost(first, 'social/invites/create', { room: room.id, target: '@bob' });
  assert.ok(invite.code, invite.error);
  const redeem = (core, code) => ownerPost(core, 'social/invites/redeem', { code });
  assert.equal((await redeem(second, invite.code)).error_code, 'account_mismatch');
  assert.equal((await redeem(third, invite.code)).error_code, 'host_offline');
  const issuer = JSON.parse(await readFile(resolve(first.dataDir, 'cloud-account.json')));
  assert.equal(issuer.account_id, a.account);
  await db.query("insert into any_cloud.workspace_hosts(host_id, account, installation, label, online_until) select host_id, from_account, $1, 'Test', now()+interval '5 minutes' from any_cloud.directed_invites where id=$2 on conflict(host_id) do update set online_until=excluded.online_until", [issuer.installation, invite.cloud_invite_id]);
  await db.query("insert into any_cloud.relay_hosts(account, installation, slug, region, public_url, label, online_until) values ($1, $2, 'test12345678', 'test', 'https://test12345678.relay.test.local', 'Test', now()+interval '5 minutes') on conflict(account,installation) do update set online_until=excluded.online_until", [a.account, issuer.installation]);
  const edgeAs = async (core, action, args) => {
    const { token } = JSON.parse(await readFile(resolve(core.dataDir, 'cloud-account.json')));
    return await (await fetch(edge, {
      method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, ...args }),
    })).json();
  };
  const prepared = await edgeAs(third, 'social_directed_invite_prepare', { code: invite.code });
  assert.ok(prepared.ticket && prepared.origin && !prepared.slug);
  const hostId = (await db.query('select host_id from any_cloud.directed_invites where id=$1', [invite.cloud_invite_id])).rows[0].host_id;
  const claim = { code: invite.code, ticket: prepared.ticket, invite_id: invite.cloud_invite_id, host_id: hostId };
  assert.equal((await edgeAs(second, 'social_directed_invite_claim', claim)).error, 'ticket_invalid');
  await db.query("update any_cloud.directed_invites set ticket_until = now()-interval '1 second' where id=$1", [invite.cloud_invite_id]);
  assert.equal((await edgeAs(first, 'social_directed_invite_claim', claim)).error, 'ticket_invalid');
  await writeFile(resolve(third.dataDir, 'invite-target'), first.base);
  const joined = await redeem(third, invite.code);
  assert.ok(joined.ok && !joined.key && joined.directed_session?.id, joined.error);
  assert.equal(joined.room, room.id);
  assert.equal(joined.contact.account_id, c.account);
  const dsessMsgs = await (await fetch(third.base + '/api/social/invites/sessions/' + encodeURIComponent(joined.directed_session.id) + '/messages?since=0', {
    headers: { 'X-RT-Token': third.token },
  })).json();
  assert.ok(dsessMsgs.ok && Array.isArray(dsessMsgs.messages), dsessMsgs.error);
  assert.equal((await redeem(third, invite.code)).error_code, 'invite_used');
  const withdrawn = await ownerPost(first, 'social/invites/create', { room: room.id, target: 'bob' });
  assert.ok((await ownerPost(first, 'social/invites/revoke', { id: withdrawn.id })).ok);
  assert.equal((await redeem(third, withdrawn.code)).error_code, 'invite_revoked');
  const shareId = 'ashare_' + randomUUID().replaceAll('-', '').slice(0, 24);
  const shared = await edgeAs(first, 'share_create', {
    share_id: shareId, grantee_account: c.account, owner_host_id: hostId,
    owner_route_url: 'https://test.invalid', agent_id: 'test', agent_label: 'Test',
  });
  assert.equal(shared.share_id, shareId);
  const card = { id: shareId, token: shareId + '.test', owner_route_url: 'https://test.invalid',
    owner_account: a.account, grantee_account: c.account, agent_id: 'test', cloud_share_id: shareId };
  assert.equal((await ownerPost(second, 'shares/accept', card)).error_code, 'ACCOUNT_MISMATCH');
  const acceptedCard = await ownerPost(third, 'shares/accept', card);
  assert.ok(acceptedCard.ok, acceptedCard.error);
  assert.ok((await edgeAs(first, 'share_revoke', { share_id: shareId })).ok);
  assert.equal((await ownerPost(third, 'shares/accept', card)).error_code, 'SHARE_REVOKED');
  console.log('Friends, directed invitation and share acceptance E2E passed across two cores');

  const next = await first.call('sync', { version: 1, preferences: { theme: 'light' } });
  assert.equal(next.version, 2);
  const conflict = await second.call('sync', { version: 1, preferences: { theme: 'system' } });
  assert.equal(conflict.error, 'conflict');
  assert.equal(conflict.preferences.theme, 'light');
  assert.equal((await second.call('sync', { version: 2, preferences: { language: 'en' } })).preferences.theme, 'light');
  assert.equal((await first.call('sync', { version: 3, preferences: { token: 'dummy' } })).error, 'invalid_request');

  const otherDevice = devices.devices.find(row => !row.current).id;
  const targetSession = await second.call('session');
  assert.equal((await third.call('revoke_send', { id: otherDevice })).error, 'device_unavailable');
  assert.equal((await second.call('session')).account, a.account);
  assert.equal((await first.call('revoke_send', { id: otherDevice })).error, 'reauth_unavailable');
  assert.ok((await second.call('logout')).ok);
  assert.equal(notifications.at(-1).topic, targetSession.topic);
  assert.equal((await second.call('session')).error, 'signed_out');
  assert.equal((await second.call('capabilities')).signed_in, false);
  assert.equal((await fetch(second.base + '/api/server/info')).status, 200);
  assert.equal((await second.call('preferences')).error, 'signed_out');

  const phone = '+15555550101';
  assert.ok((await first.call('sms_send', { ...consent, phone })).ok);
  assert.equal((await first.call('sms_send', { ...consent, phone })).error, 'sms_wait');
  assert.equal((await first.call('sms_bind', { ...consent, phone, code: '654321' })).error, 'invalid_code');
  assert.ok((await first.call('sms_bind', { ...consent, phone, code: '123456' })).ok);
  assert.equal((await first.call('session')).phone_bound, true);
  assert.equal((await second.call('sms_verify', { ...consent, phone, code: '123456' })).account, a.account);
  console.log('Cloud E2E passed: QR confirmation, two clients, preference conflict/recovery, cap, revocation, isolation and SMS binding');

  const offline = await client('offline', false);
  assert.deepEqual(await offline.call('capabilities'), { enabled: false });
  assert.equal((await fetch(offline.base + '/api/rooms', { headers: { 'X-RT-Token': offline.token } })).status, 200);
  for (const device of [first, second, third]) assert.ok((await device.call('logout')).ok);
  const caps = await first.call('capabilities');
  assert.deepEqual(caps.oauth, ['google', 'azure', 'github']);
  assert.equal(caps.email, true);
  assert.equal(caps.relay, true);
  assert.equal(Object.hasOwn(caps, 'relay_regions'), false);
  assert.equal(typeof caps.relay_sharing, 'boolean');
  assert.equal(caps.consent_version, '2026-12-relay');

  async function browserUrl(client, after) {
    for (let i = 0; i < 60; i++) {
      const value = await readFile(resolve(client.dataDir, 'opened-url'), 'utf8').catch(() => '');
      if (value.startsWith('http://') && value !== after) return new URL(value);
      await delay(50);
    }
    throw Error('OAuth URL was not handed to the browser');
  }
  async function beginOAuth(client, provider) {
    const previous = await readFile(resolve(client.dataDir, 'opened-url'), 'utf8').catch(() => '');
    const start = await client.call('oauth_start', { ...consent, provider });
    assert.deepEqual(Object.keys(start), ['attempt']);
    return { start, authorize: await browserUrl(client, previous) };
  }
  async function grant(authorize) {
    const response = await fetch(authorize, { redirect: 'manual' });
    assert.equal(response.status, 302);
    return response.headers.get('location');
  }
  const email = { ...consent, email: linkedEmail };
  assert.equal((await first.call('email_send', { email: linkedEmail })).ok, undefined);
  assert.ok((await first.call('email_send', email)).ok);
  assert.equal((await first.call('email_send', email)).error, 'auth_wait');
  assert.equal((await first.call('email_verify', { ...email, code: '654321' })).error, 'invalid_code');
  mail.get(linkedEmail).expires = Date.now() - 1;
  assert.equal((await first.call('email_verify', { ...email, code: otp })).error, 'invalid_code');
  assert.equal((await first.call('session')).error, 'signed_out');
  mail.delete(linkedEmail);
  assert.ok((await first.call('email_send', email)).ok);
  const firstLogin = await first.call('email_verify', { ...email, code: otp, user_id: randomUUID() });
  assert.deepEqual(Object.keys(firstLogin).sort(), ['account', 'signed_in']);
  const cloudAccount = firstLogin.account;
  const { rows: identities } = await db.query('select provider, subject from any_cloud.identities where account = $1', [cloudAccount]);
  assert.deepEqual(identities, [{ provider: 'supabase', subject: linkedUser }]);
  const saved = await first.call('sync', { version: 0, preferences: { theme: 'light', language: 'en' } });
  assert.equal(saved.version, 1);
  const localState = JSON.parse(await readFile(resolve(first.dataDir, 'cloud-account.json')));
  assert.equal((await fetch(first.base + '/api/rooms', { headers: { 'X-RT-Token': localState.token } })).status, 403);
  assert.equal((await fetch(first.base + '/api/rooms', { headers: { 'X-RT-Token': first.token } })).status, 200);

  const origin = new URL(pairPage).origin;
  const preflight = await fetch(edge, { method: 'OPTIONS', headers: { Origin: origin } });
  assert.equal(preflight.status, 204);
  assert.equal(preflight.headers.get('access-control-allow-origin'), origin);
  assert.equal((await fetch(edge, { method: 'OPTIONS', headers: { Origin: 'https://elsewhere.test' } })).status, 403);
  async function mobile(action, data = {}, token = '') {
    const headers = { Origin: origin, 'Content-Type': 'application/json' };
    if (token) headers.Authorization = 'Bearer ' + token;
    return (await fetch(edge, {
      method: 'POST', headers, body: JSON.stringify({ ...data, action: 'pair_' + action }),
    })).json();
  }
  async function issuePairing() {
    const invite = await first.call('pair_create');
    const url = new URL(invite.url);
    const pairing = new URLSearchParams(url.hash.slice(1)).get('pairing');
    assert.equal(url.origin + url.pathname, pairPage);
    assert.ok(Date.parse(invite.expires) > Date.now());
    assert.ok(!invite.url.includes(localState.token) && !invite.url.includes(cloudAccount));
    return pairing;
  }
  assert.equal((await second.call('pair_create')).error, 'signed_out');
  const stalePair = await issuePairing();
  const expiredPair = await issuePairing();
  assert.equal((await mobile('check', { pairing: stalePair })).error, 'pair_expired');
  await db.exec("update any_cloud.device_pairings set expires_at = now() - interval '1 second'");
  assert.equal((await mobile('check', { pairing: expiredPair })).error, 'pair_expired');

  const pairing = await issuePairing();
  const phoneInstall = randomUUID();
  const phoneEnrollment = { ...consent, pairing, name: '测试手机', installation: phoneInstall };
  const mismatchEmail = 'pair-mismatch@example.test';
  // This fixture represents a second provider-verified identity.
  mail.set(mismatchEmail, { expires: Date.now() + 60000 });
  assert.equal((await mobile('email_verify', {
    ...phoneEnrollment, email: mismatchEmail, code: otp, user_id: linkedUser,
  })).error, 'pair_account_mismatch');
  assert.equal((await first.call('devices')).devices.length, 1);
  assert.ok((await mobile('check', { pairing })).ok);
  assert.ok((await mobile('email_send', { ...email, pairing })).ok);
  assert.equal((await mobile('email_verify', {
    ...phoneEnrollment, email: linkedEmail, code: '654321',
  })).error, 'invalid_code');
  const mobileLogin = await mobile('email_verify', { ...phoneEnrollment, email: linkedEmail, code: otp });
  assert.equal(mobileLogin.account, cloudAccount);
  assert.ok(mobileLogin.token && mobileLogin.token !== localState.token);
  assert.equal((await mobile('check', { pairing })).error, 'pair_expired');
  assert.deepEqual(await mobile('session', {}, mobileLogin.token), { ok: true });
  assert.equal((await fetch(first.base + '/api/rooms', { headers: { 'X-RT-Token': mobileLogin.token } })).status, 403);
  assert.equal((await first.call('devices')).devices.find(row => row.id === phoneInstall).name, '测试手机');
  assert.equal((await first.call('revoke', { id: phoneInstall })).error, 'reauth_required');
  assert.ok((await first.call('revoke_send', { id: phoneInstall })).ok);
  assert.equal((await first.call('revoke', { id: phoneInstall, code: '99999999' })).error, 'invalid_code');
  assert.deepEqual(await mobile('session', {}, mobileLogin.token), { ok: true });
  assert.ok((await first.call('revoke', { id: phoneInstall, code: otp })).ok);
  assert.equal((await mobile('session', {}, mobileLogin.token)).error, 'signed_out');
  assert.equal((await first.call('session')).account, cloudAccount);

  assert.equal((await mobile('capabilities')).email, true);
  assert.equal((await mobile('devices')).error, 'signed_out');
  const standalone = { ...consent, email: linkedEmail, installation: randomUUID(), name: '直接登录手机' };
  assert.ok((await mobile('email_send', standalone)).ok);
  const standaloneLogin = await mobile('email_verify', { ...standalone, code: otp });
  assert.equal(standaloneLogin.account, cloudAccount);
  const standaloneDevices = await mobile('devices', {}, standaloneLogin.token);
  assert.equal(standaloneDevices.devices.length, 2);
  assert.equal(standaloneDevices.devices.find(row => row.current).name, standalone.name);

  // Cloud Relay control plane: stable slug, 15m HMAC lease, heartbeat, offline, mobile host discovery & revocation.
  async function relayCall(action, data = {}, bearer = '') {
    const headers = { 'Content-Type': 'application/json' };
    if (bearer) headers.Authorization = 'Bearer ' + bearer;
    const response = await fetch(edge, { method: 'POST', headers, body: JSON.stringify({ action, ...data }) });
    return { status: response.status, body: await response.json() };
  }
  const { createHmac } = await import('node:crypto');
  assert.equal((await relayCall('relay_lease')).status, 401);
  const lease1 = await relayCall('relay_lease', { label: '我的台式机' }, localState.token);
  assert.equal(lease1.status, 200);
  assert.match(lease1.body.slug, /^[a-z0-9]{12}$/);
  assert.equal(lease1.body.public_url, `https://${lease1.body.slug}.relay.test.local`);
  assert.equal(lease1.body.tunnel_url, 'wss://relay.test.local/v1/tunnel');
  assert.equal(lease1.body.region, 'tw-asia-east1');
  const alias = createHmac('sha256', relaySecret).update('any-gateway-v1/' + lease1.body.slug).digest('hex').slice(0, 32);
  assert.equal(lease1.body.gateway_url, 'https://' + alias + '.product.test');
  assert.ok(!lease1.body.gateway_url.includes(lease1.body.slug));
  assert.equal(lease1.body.expires_in, 900);
  assert.equal(lease1.body.renew_after, 480);
  assert.equal(lease1.body.heartbeat_interval, 180);
  const [payloadB64, sigB64] = String(lease1.body.lease_token || '').split('.');
  assert.ok(payloadB64 && sigB64);
  const expectedSig = createHmac('sha256', relaySecret).update(payloadB64).digest('base64url');
  assert.equal(sigB64, expectedSig);
  const leasePayload = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8'));
  assert.equal(leasePayload.v, 1);
  assert.equal(leasePayload.slug, lease1.body.slug);
  assert.equal(leasePayload.acc, cloudAccount);
  assert.equal(leasePayload.ins, localState.installation);
  assert.equal(leasePayload.reg, 'tw-asia-east1');
  const lease2 = await relayCall('relay_lease', { label: '我的台式机' }, localState.token);
  assert.equal(lease2.body.slug, lease1.body.slug);
  assert.equal(lease2.body.gateway_url, lease1.body.gateway_url);
  const hb = await relayCall('relay_heartbeat', { label: '工作站' }, localState.token);
  assert.equal(hb.status, 200);
  assert.equal(hb.body.ok, true);
  const discovered = await mobile('hosts', {}, standaloneLogin.token);
  assert.equal(discovered.hosts.length, 1);
  assert.deepEqual(Object.keys(discovered.hosts[0]).sort(), ['label', 'last_seen', 'online', 'status']);
  assert.ok(!JSON.stringify(discovered).includes(lease1.body.public_url));
  assert.ok(!JSON.stringify(discovered).includes(lease1.body.region));
  assert.equal(discovered.hosts[0].label, '工作站');
  assert.equal(discovered.hosts[0].online, true);
  const off = await relayCall('relay_offline', {}, localState.token);
  assert.equal(off.status, 200);
  assert.equal((await mobile('hosts', {}, standaloneLogin.token)).hosts[0].online, false);
  // Cross-account isolation & revoked device exclusion.
  const otherAccInstall = randomUUID();
  const otherAccRow = (await db.query(
    "select public.any_cloud_login('supabase', $1, $2, $3) as value",
    [randomUUID(), otherAccInstall, '他人手机'],
  )).rows[0].value;
  assert.deepEqual((await mobile('hosts', {}, otherAccRow.token)).hosts, []);
  const disposableInstall = randomUUID();
  const disposableRow = (await db.query(
    "select public.any_cloud_login('supabase', $1, $2, $3) as value",
    [linkedUser, disposableInstall, '临时电脑'],
  )).rows[0].value;
  const dispLease = await relayCall('relay_lease', { label: '临时电脑' }, disposableRow.token);
  assert.equal(dispLease.status, 200);
  assert.equal((await mobile('hosts', {}, standaloneLogin.token)).hosts.length, 2);
  assert.equal((await mobile('revoke', { id: disposableInstall }, standaloneLogin.token)).error, 'reauth_required');
  assert.ok((await mobile('revoke_send', { id: disposableInstall }, standaloneLogin.token)).ok);
  assert.ok((await mobile('revoke', { id: disposableInstall, code: otp }, standaloneLogin.token)).ok);
  assert.equal((await relayCall('relay_lease', {}, disposableRow.token)).status, 401);
  assert.equal((await relayCall('relay_heartbeat', {}, disposableRow.token)).status, 401);
  assert.equal((await mobile('hosts', {}, standaloneLogin.token)).hosts.length, 1);
  const otherPhone = { ...standalone, installation: randomUUID(), name: '备用手机' };
  assert.ok((await mobile('email_send', otherPhone)).ok);
  const otherLogin = await mobile('email_verify', { ...otherPhone, code: otp });
  assert.equal(otherLogin.account, cloudAccount);
  assert.equal((await mobile('revoke', { id: otherPhone.installation, code: otp }, standaloneLogin.token)).error, 'invalid_code');
  assert.equal((await mobile('revoke_prepare', { id: otherPhone.installation }, standaloneLogin.token)).verified, true);
  assert.equal(mail.has(linkedEmail), false);
  await db.exec("update any_cloud.devices set verified_until = now() - interval '1 minute'");
  assert.equal((await mobile('revoke', { id: otherPhone.installation }, standaloneLogin.token)).error, 'reauth_required');
  assert.ok((await mobile('revoke_send', { id: otherPhone.installation }, standaloneLogin.token)).ok);
  assert.ok((await mobile('revoke', { id: otherPhone.installation, code: otp }, standaloneLogin.token)).ok);
  assert.equal((await mobile('session', {}, otherLogin.token)).error, 'signed_out');
  assert.deepEqual(await mobile('session', {}, standaloneLogin.token), { ok: true });
  assert.ok((await mobile('logout', {}, standaloneLogin.token)).ok);

  const racePair = await issuePairing();
  const verifier = 'a'.repeat(64);
  const oauthPair = { pairing: racePair, ...consent, name: 'OAuth 手机', verifier };
  const oauthStart = { ...oauthPair, provider: 'google', redirect_to: pairPage, code_challenge: challengeFor(verifier) };
  assert.equal((await mobile('oauth_start', { ...oauthStart, redirect_to: pairPage + '?other=1' })).error, 'invalid_request');
  const concurrent = await Promise.all([1, 2].map(async () => {
    const { authorize } = await mobile('oauth_start', oauthStart);
    const code = new URL(await grant(authorize)).searchParams.get('code');
    return mobile('oauth_exchange', { ...oauthPair, code, installation: randomUUID() });
  }));
  assert.equal(concurrent.filter(result => result.token).length, 1);
  assert.equal(concurrent.filter(result => result.error === 'pair_expired').length, 1);
  assert.ok((await mobile('logout', {}, concurrent.find(result => result.token).token)).ok);
  console.log('Device pairing E2E passed: same-account proof, mismatch, expiry, rotation, concurrent redemption, revocation, CORS and workspace isolation');

  const cancelled = await beginOAuth(second, 'google');
  const cancelledCallback = cancelled.authorize.searchParams.get('redirect_to');
  assert.equal((await fetch(cancelledCallback + '?error=access_denied')).status, 200);
  assert.equal((await second.call('oauth_poll', cancelled.start)).error, 'oauth_cancelled');

  const abandoned = await beginOAuth(second, 'github');
  assert.ok((await second.call('oauth_cancel', abandoned.start)).ok);
  assert.equal((await fetch(await grant(abandoned.authorize))).status, 400);
  assert.equal((await second.call('oauth_poll', abandoned.start)).error, 'oauth_expired');

  const mismatch = await beginOAuth(second, 'azure');
  assert.equal((await second.call('oauth_exchange', { ...consent, code: randomUUID() })).error, 'invalid_request');
  mismatch.authorize.searchParams.set('code_challenge', challengeFor('mismatched verifier'));
  assert.equal((await fetch(await grant(mismatch.authorize))).status, 200);
  assert.equal((await second.call('oauth_poll', mismatch.start)).error, 'invalid_callback');
  assert.equal((await second.call('session')).error, 'signed_out');

  async function oauthLogin(client, provider) {
    const { start, authorize } = await beginOAuth(client, provider);
    const redirect = new URL(await grant(authorize));
    const code = redirect.searchParams.get('code');
    assert.equal((await fetch(redirect, { headers: { 'X-Forwarded-Host': 'example.test' } })).status, 400);
    assert.equal((await fetch(redirect.href.replace(redirect.pathname, '/cloud/oauth/callback/' + 'a'.repeat(43)))).status, 400);
    assert.equal((await fetch(redirect.href + '&code=' + code)).status, 400);
    assert.equal((await client.call('oauth_poll', start)).status, 'pending');
    const response = await fetch(redirect);
    assert.equal(response.status, 200);
    assert.ok(!(await response.text()).includes(code));
    assert.equal((await fetch(redirect)).status, 400);
    assert.deepEqual(await client.call('oauth_poll', start), { account: cloudAccount, signed_in: true });
    assert.equal((await client.call('oauth_poll', start)).error, 'oauth_expired');
    assert.deepEqual(await client.call('preferences'), saved);
    assert.ok((await client.call('devices')).devices.some(device => !device.current));
  }
  await oauthLogin(second, 'google');
  const googleSession = await second.call('session');
  assert.equal(googleSession.email, 'google@different.test');
  assert.equal(googleSession.display_name, 'Linked Tester');
  assert.equal(googleSession.supabase_subject, undefined);
  await db.query('update any_cloud.accounts set email = null, display_name = null where id = $1', [cloudAccount]);
  const backfilledSession = await second.call('session');
  assert.equal(backfilledSession.email, linkedEmail);
  assert.equal(backfilledSession.display_name, 'Backfilled User');
  assert.equal(backfilledSession.supabase_subject, undefined);
  await oauthLogin(third, 'azure');
  assert.ok((await third.call('logout')).ok);
  await oauthLogin(third, 'github');
  const thirdDevice = (await third.call('devices')).devices.find(row => row.current).id;
  assert.ok((await first.call('revoke_send', { id: thirdDevice })).ok);
  assert.ok((await first.call('revoke', { id: thirdDevice, code: otp })).ok);
  assert.equal((await third.call('preferences')).error, 'signed_out');
  assert.equal((await fetch(third.base + '/api/rooms', { headers: { 'X-RT-Token': third.token } })).status, 200);
  const unlinkedEmail = { ...consent, email: 'unlinked@example.test' };
  assert.ok((await third.call('email_send', unlinkedEmail)).ok);
  assert.notEqual((await third.call('email_verify', { ...unlinkedEmail, code: otp })).account, cloudAccount);
  assert.deepEqual(await third.call('preferences'), { version: 0, preferences: {} });
  console.log('Supabase Auth E2E passed: email success/wrong/expired, three linked OAuth providers, cancellation, PKCE mismatch, invalid/replayed callbacks, device revocation and local access');

  async function signedInHost(name, subject = cloudHostSubject) {
    const host = await client(name);
    const installation = randomUUID();
    const result = await db.query("select public.any_cloud_login('supabase', $1, $2, $3) as value",
      [subject, installation, name]);
    const { token } = result.rows[0].value;
    await writeFile(resolve(host.dataDir, 'cloud-account.json'), JSON.stringify({ installation, name, token, endpoint: edge }));
    return host;
  }
  async function hostCall(host, path, data) {
    const headers = { 'Content-Type': 'application/json', 'X-RT-Token': host.token };
    return await (await fetch(host.base + '/api/devices' + path,
      { headers, ...(data === undefined ? {} : { method: 'POST', body: JSON.stringify(data) }) })).json();
  }
  const hostA = await signedInHost('recovery-host-a');
  const hostB = await signedInHost('recovery-host-b');
  const foreignHost = await signedInHost('recovery-unrelated', randomUUID());
  const hostSecurity = await hostCall(hostA, '/cloud/bind', {});
  assert.ok(hostSecurity.linked && hostSecurity.approval && hostSecurity.recovery);
  assert.ok((await hostCall(hostB, '/cloud/bind', {})).error);
  assert.ok((await hostCall(hostB, '/cloud/bind', { approval: hostSecurity.approval })).linked);
  assert.ok((await hostCall(foreignHost, '/cloud/recover', { recovery: hostSecurity.recovery })).error);
  const oldLink = await hostCall(hostB, '/link', { base: hostB.base });
  const oldToken = new URLSearchParams(new URL(oldLink.url).hash.slice(1)).get('device');
  assert.ok(oldToken);
  assert.ok((await hostCall(hostA, '/cloud/recover', {
    recovery: hostSecurity.recovery, new_recovery: hostSecurity.recovery,
    new_approval: createHash('sha256').update(randomUUID()).digest('hex'),
  })).error);
  const replacementRecovery = createHash('sha256').update(randomUUID()).digest('hex');
  const reset = await hostCall(hostA, '/cloud/recover', {
    recovery: hostSecurity.recovery, new_approval: createHash('sha256').update(randomUUID()).digest('hex'),
    new_recovery: replacementRecovery,
  });
  assert.equal(reset.epoch, 1);
  assert.ok((await hostCall(hostA, '/cloud/recover', { recovery: hostSecurity.recovery })).error);
  let hostBState;
  for (let attempt = 0; attempt < 25; attempt++) {
    hostBState = await hostCall(hostB, '');
    if (hostBState.cloud_host.epoch === 1) break;
    await delay(300);
  }
  assert.equal(hostBState.cloud_host.epoch, 1);
  assert.equal(hostBState.dispatch_frozen, true);
  assert.equal((await fetch(hostB.base + '/api/rooms', { headers: { 'X-RT-Token': oldToken } })).status, 403);
  assert.equal((await hostB.call('session')).error, 'signed_out');
  await db.query('update any_cloud.accounts set device_limit=1 where id=$1', [reset.account]);
  const stranded = await client('recovery-new-device');
  const emailPayload = {...consent, email: recoveryEmail};
  assert.ok((await stranded.call('email_send', emailPayload)).ok);
  assert.equal((await stranded.call('email_verify', {...emailPayload, code: otp})).error, 'device_limit');
  assert.ok((await stranded.call('host_recovery_send', emailPayload)).ok);
  const recovered = await stranded.call('host_recovery_login', {...emailPayload, code: otp,
    recovery: replacementRecovery, new_recovery: createHash('sha256').update(randomUUID()).digest('hex'),
    new_approval: createHash('sha256').update(randomUUID()).digest('hex'),
  });
  assert.equal(recovered.signed_in, true);
  assert.equal(recovered.epoch, 2);
  assert.equal((await hostA.call('session')).error, 'signed_out');
  assert.equal((await stranded.call('session')).account, reset.account);
  console.log('Host recovery E2E passed: separate approval, account isolation, cross-host revocation and local freeze');

  const cliBackend = await client('terminal');
  let terminalOutput = '';
  function any(...args) {
    const terminal = spawn(process.env.ANY_CLOUD_TEST_PYTHON || 'python', [
      '-m', 'bridge.cli', '--port', new URL(cliBackend.base).port, ...args,
    ], { env: { ...process.env, PYTHONIOENCODING: 'utf-8', ROUNDTABLE_LOG_DIR: cliBackend.dataDir,
      ANY_TEST_CLOUD_URL: edge, ANY_TEST_CLOUD_KEY: testKey, ROUNDTABLE_NO_BROWSER: '1' } });
    const output = [], errors = [];
    terminal.stdout.on('data', chunk => {
      terminalOutput += chunk.toString();
      output.push(chunk);
    });
    terminal.stderr.on('data', chunk => errors.push(chunk));
    terminal.stdin.end();
    return new Promise((resolve, reject) => {
      terminal.on('error', reject);
      terminal.on('close', code => {
        if (code) reject(Error(args.join(' ') + ': ' + Buffer.concat(errors).toString()));
        else resolve(Buffer.concat(output).toString());
      });
    });
  }
  const terminalLogin = any('login', '--provider', 'github');
  for (let retries = 0; retries < 100 && !terminalOutput.includes('设备码'); retries++) await delay(100);
  const user_code = terminalOutput.match(/[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}/)?.[0].replaceAll('-', '');
  assert.ok(user_code && terminalOutput.includes(pairPage + '#cli'));
  const info = await mobile('cli_check', { user_code });
  assert.equal(info.provider, 'github');
  assert.equal(info.key, undefined);
  if (process.env.ANY_CLOUD_TEST_CHROME) {
    const { chromium } = await import(pathToFileURL(resolve(modules, 'playwright-core/index.mjs')).href);
    const browser = await chromium.launch({ executablePath: process.env.ANY_CLOUD_TEST_CHROME });
    try {
      const page = await browser.newPage({ locale: 'zh-CN' });
      await page.goto(pairPage + '#cli');
      await page.locator('#cli-code').fill(user_code);
      await page.getByRole('button', { name: '核对设备' }).click();
      await page.locator('#cli-authorize').click();
      await page.getByText('已提交授权，请回到终端查看登录结果。').waitFor();
      assert.equal(await page.evaluate(() => localStorage.getItem('any-mobile-session')), null);
    } finally {
      await browser.close();
    }
  } else {
    const start = await mobile('oauth_start', { ...consent, provider: info.provider,
      redirect_to: pairPage, code_challenge: info.challenge });
    const code = new URL(await grant(start.authorize)).searchParams.get('code');
    assert.ok((await mobile('cli_complete', { user_code, code })).ok);
  }
  assert.equal((await mobile('cli_complete', { user_code, code: randomUUID() })).error, 'oauth_expired');
  assert.match(await terminalLogin, /已登录 AnY 云账号/);
  assert.equal((await cliBackend.call('session')).account, cloudAccount);
  await any('account', 'rename', '终端测试设备');
  assert.ok(JSON.parse(await any('account', 'devices', '--json')).devices.some(row => row.current && row.name === '终端测试设备'));
  assert.ok((await first.call('devices')).devices.some(row => !row.current && row.name === '终端测试设备'));
  assert.equal(new URL(JSON.parse(await any('account', 'pair', '--json')).url).pathname, '/pair-device.html');
  await any('logout');
  assert.equal((await cliBackend.call('session')).error, 'signed_out');
  assert.equal((await first.call('session')).account, cloudAccount);
  assert.ok((await first.call('devices')).devices.every(row => row.name !== '终端测试设备'));
  console.log('CLI account E2E passed: browser OAuth, shared session and device list, rename, pairing and logout');

  if (process.env.ANY_CLOUD_TEST_CHROME) {
    const { chromium } = await import(pathToFileURL(resolve(modules, 'playwright-core/index.mjs')).href);
    const browser = await chromium.launch({ executablePath: process.env.ANY_CLOUD_TEST_CHROME,
      args: ['--host-resolver-rules=MAP any-host.test 127.0.0.1', '--no-proxy-server'],
    });
    try {
      await db.exec("update any_cloud.devices set verified_until = now() - interval '1 minute'");
      // The conflict scenario above persisted English. Use the real sync path
      // to select Chinese for the localized browser workflow below.
      const beforeUI = await first.call('preferences');
      assert.equal(beforeUI.preferences.language, 'en');
      const localized = await first.call('sync', { version: beforeUI.version, preferences: { language: 'zh-CN' } });
      assert.equal(localized.preferences.language, 'zh-CN');
      const pages = await Promise.all([browser.newPage({ locale: 'zh-CN' }), browser.newPage({ locale: 'zh-CN' })]);
      const [pageA, pageB] = pages;
      async function verifyDeviceRevocation(page, verified = false) {
        const dialog = page.getByRole('alertdialog');
        await dialog.getByRole('button', { name: '确认下线', exact: true }).click();
        if (verified) return;
        await dialog.locator('.any-dialog-input').fill(otp);
        await dialog.getByRole('button', { name: '验证并下线', exact: true }).click();
      }
      const apiPath = '**/api/cloud/account';
      for (const [index, page] of pages.entries()) {
        await page.goto([first, second][index].base);
        await page.locator('#accountBtn').click();
        await page.locator('#openSettingsBtn').click();
        await page.locator('[data-settings-tab="cloud"]').click();
        await page.locator('[data-enable-sync]').click();
        await page.getByText('已恢复云端偏好。').waitFor({ state: 'visible' });
        assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
      }
      assert.equal(await pageA.locator('[data-devices]').count(), 0);
      await pageA.locator('[data-manage-logins]').click();
      await pageA.getByRole('button', { name: '添加登录设备' }).click();
      await pageA.locator('[aria-label="账号设备配对二维码"] canvas').waitFor({ state: 'attached' });
      const pairLink = await pageA.getByLabel('账号设备配对链接').inputValue();
      const phoneContext = await browser.newContext({ locale: 'zh-CN', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
      const phone = await phoneContext.newPage();
      await phone.goto(pairLink);
      await phone.getByText('配对码有效，请选择登录方式。').waitFor();
      assert.equal(await phone.getByRole('heading', { name: '我的主机', exact: true }).isVisible(), false);
      assert.equal(new URL(phone.url()).hash, '');
      await phone.locator('#consent').check();
      await phone.getByLabel('设备名称', { exact: true }).fill('浏览器联调手机');
      await phone.getByRole('button', { name: '使用 GitHub 登录' }).click();
      await phone.getByText('此设备已添加。回到电脑可刷新设备列表。').waitFor();
      await phone.getByRole('heading', { name: '账号登录设备' }).waitFor();
      await phone.getByText('浏览器联调手机（当前设备）', { exact: true }).waitFor();
      await pageA.getByRole('button', { name: '刷新设备列表' }).click();
      await pageA.getByText('浏览器联调手机', { exact: true }).waitFor();
      const anotherPair = new URL(pairPage);
      anotherPair.hash = new URLSearchParams({ pairing: await issuePairing() }).toString();
      const pairingTab = await phoneContext.newPage();
      await pairingTab.goto(anotherPair.href);
      await pairingTab.getByText('当前浏览器已有账号登录。切换账号后可继续扫码。').waitFor();
      assert.equal(await pairingTab.getByText('浏览器联调手机（当前设备）', { exact: true }).isVisible(), false);
      assert.equal(await pairingTab.getByRole('heading', { name: '我的主机', exact: true }).isVisible(), false);
      await pairingTab.close();
      const newRoom = await (await fetch(first.base + '/api/rooms/new', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': first.token },
        body: JSON.stringify({ title: '手机账号入口联调会议室' }),
      })).json();
      assert.ok(newRoom.ok);
      // Resolve locally while using a host name that requires a paired device.
      const phoneBase = first.base.replace('127.0.0.1', 'any-host.test');
      const hostLink = await (await fetch(first.base + '/api/devices/code', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': first.token },
        body: JSON.stringify({ label: '本地主机手机', base: phoneBase, personal: true }),
      })).json();
      assert.ok(hostLink.ok);
      const restoreRequests = [];
      phone.on('request', request => {
        if (new URL(request.url()).pathname === '/api/devices/restore') restoreRequests.push(request);
      });
      await phone.getByRole('heading', { name: '我的主机', exact: true }).waitFor();
      assert.equal(await phone.getByLabel('连接链接').isVisible(), false);
      await phone.getByText('使用连接链接', { exact: true }).click();
      await phone.getByLabel('连接链接').fill(first.base + '/unrelated');
      await phone.getByRole('button', { name: '打开链接' }).click();
      assert.equal(await phone.getByLabel('连接链接').evaluate(input => input.validity.customError), true);
      await phone.getByLabel('连接链接').fill(hostLink.url);
      await Promise.all([
        phone.waitForURL(url => url.origin === phoneBase && url.pathname === '/enroll'),
        phone.getByRole('button', { name: '打开链接' }).click(),
      ]);
      assert.match(await phone.locator('#address').textContent(), /目标主机/);
      assert.equal(restoreRequests.length, 0);
      await phone.getByRole('button', { name: '连接主机' }).click();
      const pairingNotice = phone.getByRole('status').filter({ hasText: '请在主机上输入此验证码' });
      await pairingNotice.waitFor({ state: 'visible' });
      const check = (await pairingNotice.textContent()).replace(/\s+/g, '').match(/\d{6}$/)?.[0];
      assert.ok(check, 'Expected all six digits of the grouped device approval code');
      const approved = await (await fetch(first.base + '/api/devices/approve', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': first.token },
        body: JSON.stringify({ id: hostLink.id, check }),
      })).json();
      assert.ok(approved.ok, approved.error);
      assert.equal(approved.device.personal, true);
      assert.equal(approved.device.default_dispatch, true);
      async function checkMobileRoom() {
        await phone.locator('#mobileWorkbench [data-panel="rooms"]').click();
        await phone.locator('#roomList').getByText('手机账号入口联调会议室', { exact: true }).waitFor();
        await phone.locator('#navClose').click();
      }
      await phone.waitForURL(phoneBase + '/');
      await checkMobileRoom();
      await phone.locator('#mobileWorkbench [data-panel="hosts"]').click();
      await phone.locator('#hostFacts').filter({ hasText: '可管理协作' }).waitFor();
      assert.match(await phone.locator('#hostIdentity').textContent(), /any-host\.test/);
      assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await phone.locator('#hostAddress').fill(phoneBase + '/invalid');
      await phone.locator('#hostConnect button[type=submit]').click();
      await phone.locator('#hostError').filter({ hasText: '完整配对链接' }).waitFor();
      await phone.locator('#settingsCloseBtn').click();
      await phone.locator('#mobileWorkbench [data-panel="inbox"]').click();
      await phone.locator('#mobileDone').click();
      await phone.locator('#mobileWorkbench [data-panel="profile"]').click();
      await phone.locator('#appSettingsModal[data-active-tab="cloud"]').waitFor();
      await phone.locator('#settingsCloseBtn').click();
      await phone.locator('#mobileWorkbench [data-panel="rooms"]').click();
      await phone.locator('body.nav-open').waitFor();
      await phone.locator('#navClose').click();
      const hostToken = await phone.evaluate(() => localStorage.getItem('any_owner_device_token'));
      assert.ok(hostToken);
      await phone.goto(pairPage);
      const workspaceLink = phone.getByRole('link', { name: '打开最近的主机' });
      await workspaceLink.waitFor();
      assert.equal(await workspaceLink.getAttribute('href'), phoneBase + '/');
      assert.equal(await phone.evaluate(() => localStorage.getItem('any-mobile-workspace-origin')), phoneBase);
      assert.deepEqual(await phone.evaluate(() => JSON.parse(localStorage.getItem('any-mobile-recent-hosts'))), [phoneBase]);
      await phone.locator('#recent-workspaces summary').click();
      assert.equal(await phone.locator('#workspace-history a').textContent(), phoneBase);
      await workspaceLink.click();
      await phone.waitForURL(phoneBase + '/');
      await checkMobileRoom();
      const roomInvite = await (await fetch(first.base + '/api/invites', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': first.token },
        body: JSON.stringify({ room: newRoom.id, base: phoneBase }),
      })).json();
      assert.ok(roomInvite.ok);
      await phone.goto(pairPage);
      await phone.getByText('使用其他连接链接', { exact: true }).click();
      await phone.getByLabel('连接链接').fill(roomInvite.url);
      await phone.getByRole('button', { name: '打开链接' }).click();
      await phone.waitForURL(url => url.origin === phoneBase && url.pathname === '/join');
      await phone.locator('#nameConfirm').click();
      await phone.locator('#guestShell #title').filter({ hasText: '手机账号入口联调会议室' }).waitFor();
      await phone.locator('#feedState').filter({ hasText: '暂无可见消息' }).waitFor();
      await pageA.getByRole('button', { name: '下线 浏览器联调手机' }).click();
      await verifyDeviceRevocation(pageA);
      await pageA.getByText('设备已下线。').waitFor();
      assert.equal((await fetch(first.base + '/api/devices/restore', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: hostToken }),
      })).status, 200);
      await phone.goto(pairPage);
      await phone.getByText('请选择登录方式。', { exact: true }).waitFor();
      await phone.locator('#consent').check();
      await phone.getByRole('button', { name: '使用 GitHub 登录' }).click();
      await phone.getByText('此设备已登录 AnY 云账号。').waitFor();
      await phone.getByRole('heading', { name: '账号登录设备' }).waitFor();
      await phone.getByText('浏览器（当前设备）', { exact: true }).waitFor();
      const previousDeviceNames = await phone.locator('#devices span').allTextContents();
      assert.ok(previousDeviceNames.length > 1);
      const otherTab = await phoneContext.newPage();
      await otherTab.goto(pairPage);
      await otherTab.getByRole('heading', { name: '账号登录设备' }).waitFor();
      await phone.getByRole('button', { name: '切换账号' }).click();
      await phone.getByText('请选择要登录的账号。').waitFor();
      await otherTab.getByText('请选择登录方式。', { exact: true }).waitFor();
      assert.equal(await otherTab.locator('#devices span').count(), 0);
      await phone.getByText('使用邮箱验证码', { exact: true }).click();
      await phone.locator('#consent').check();
      await phone.getByLabel('设备名称', { exact: true }).fill('另一个账号的手机');
      await phone.getByLabel('邮箱', { exact: true }).fill('second-mobile@example.test');
      await phone.getByRole('button', { name: '发送验证码' }).click();
      await phone.getByText('验证码已发送，请查收邮件。').waitFor();
      await phone.getByLabel('验证码', { exact: true }).fill(otp);
      await phone.getByRole('button', { name: '登录', exact: true }).click();
      await phone.getByText('另一个账号的手机（当前设备）', { exact: true }).waitFor();
      assert.deepEqual(await phone.locator('#devices span').allTextContents(), ['另一个账号的手机（当前设备）']);
      await otherTab.getByText('另一个账号的手机（当前设备）', { exact: true }).waitFor();
      assert.deepEqual(await otherTab.locator('#devices span').allTextContents(), ['另一个账号的手机（当前设备）']);
      await otherTab.close();
      await phone.getByRole('button', { name: '退出此设备的云账号' }).click();
      await phone.getByText('已退出此设备的云账号。').waitFor();
      await phoneContext.close();
      await pageB.route(apiPath, route => route.abort());
      await pageB.locator('[data-settings-tab="general"]').click();
      await pageB.locator('[data-theme-choice="dark"]').click();
      await pageA.locator('[data-settings-tab="general"]').click();
      await pageA.locator('[data-theme-choice="system"]').click();
      for (let attempts = 0; attempts < 40; attempts++) {
        if ((await first.call('preferences')).preferences.theme === 'system') break;
        await delay(150);
      }
      assert.equal((await first.call('preferences')).preferences.theme, 'system');
      await pageB.unroute(apiPath);
      await pageB.locator('[data-settings-tab="cloud"]').click();
      await pageB.evaluate(() => window.dispatchEvent(new Event('online')));
      await pageB.locator('[data-keep]').click();
      await pageB.getByText('偏好已同步。').waitFor({ state: 'visible' });
      assert.equal((await first.call('preferences')).preferences.theme, 'dark');
      await pageA.locator('[data-settings-tab="cloud"]').click();
      await pageA.locator('[data-manage-logins]').click();
      await pageA.locator('[data-devices] button').click();
      await verifyDeviceRevocation(pageA, true);
      await pageA.getByText('设备已下线。').waitFor({ state: 'visible' });
      await pageB.evaluate(() => window.dispatchEvent(new Event('online')));
      await pageB.getByText('此设备的云账号已退出，可以继续使用本地功能。').waitFor({ state: 'visible' });

      await pageB.getByRole('button', { name: '邮箱验证码' }).click();
      await pageB.locator('[data-send-code]').click();
      await pageB.getByRole('status').filter({ hasText: '请先阅读并勾选用户协议和隐私政策，再继续登录。' }).waitFor();
      await pageB.locator('[data-consent]').check();
      let previous = (await browserUrl(second)).href;
      await pageB.getByRole('button', { name: '使用 Microsoft 登录' }).click();
      const canceledAuthorize = await browserUrl(second, previous);
      assert.equal(canceledAuthorize.searchParams.get('provider'), 'azure');
      await pageB.getByText('请在系统浏览器中完成授权，然后返回 AnY。').waitFor({ state: 'visible' });
      await pageB.getByRole('button', { name: '取消浏览器授权' }).click();
      await pageB.getByText('已取消浏览器授权。').waitFor({ state: 'visible' });
      previous = canceledAuthorize.href;
      await pageB.getByRole('button', { name: '使用 GitHub 登录' }).click();
      const authorize = await browserUrl(second, previous);
      assert.equal(authorize.searchParams.get('provider'), 'github');
      assert.equal((await fetch(await grant(authorize))).status, 200);
      await pageB.locator('[data-manage-logins]').click();
      await pageB.getByText('已登录 2 / 3 台设备').waitFor({ state: 'visible' });
      await pageB.locator('[data-settings-tab="cloud"]').click();
      await pageB.getByRole('button', { name: '退出云账号' }).click();
      await pageB.getByRole('button', { name: '邮箱验证码' }).click();
      await pageB.locator('[data-consent]').check();
      await pageB.getByLabel('邮箱地址').fill('browser@example.test');
      await pageB.locator('[data-send-code]').click();
      await pageB.getByRole('button', { name: /秒后重发/ }).waitFor({ state: 'visible' });
      assert.ok(await pageB.locator('[data-send-code]').isDisabled());
      await pageB.locator('[name="code"]').fill('654321');
      await pageB.locator('[data-email-form] [type="submit"]').click();
      await pageB.getByText('验证码有误或已过期，请核对后再试。').waitFor({ state: 'visible' });
      await pageB.locator('[name="code"]').fill(otp);
      await pageB.locator('[data-email-form] [type="submit"]').click();
      await pageB.locator('[data-manage-logins]').click();
      await pageB.getByText('已登录 1 / 3 台设备').waitFor({ state: 'visible' });
      // Another client sharing this core changes the login while the devices tab stays open.
      const beforeSwitch = await second.call('session');
      const accountLine = pageB.locator('[data-device-account]');
      assert.ok((await accountLine.innerText()).includes(beforeSwitch.account.slice(0, 8)));
      assert.ok((await second.call('logout')).ok);
      const signIn = await beginOAuth(second, 'github');
      assert.equal((await fetch(await grant(signIn.authorize))).status, 200);
      assert.equal((await second.call('oauth_poll', signIn.start)).account, cloudAccount);
      const afterSwitch = await second.call('session');
      assert.notEqual(beforeSwitch.session_ref, afterSwitch.session_ref);
      assert.equal((await second.call('rename', { session_ref: beforeSwitch.session_ref, name: 'stale' })).error, 'session_changed');
      await pageB.evaluate(() => window.dispatchEvent(new Event('focus')));
      await pageB.getByText('已登录 2 / 3 台设备').waitFor({ state: 'visible' });
      assert.ok((await accountLine.innerText()).includes(cloudAccount.slice(0, 8)));
      assert.equal(await pageB.locator('#accountName').textContent(), afterSwitch.display_name);
      assert.equal(await pageB.locator('[data-devices] li').count(), 2);
      await pageB.locator('[data-settings-tab="cloud"]').click();
      await pageB.locator('.cloud-profile-name').filter({ hasText: afterSwitch.display_name }).waitFor();
      await pageB.locator('[data-manage-logins]').click();
      await pageB.getByText('已登录 2 / 3 台设备').waitFor({ state: 'visible' });
      await second.call('logout');
      await pageB.locator('[data-refresh-devices]').click();
      await pageB.locator('[data-login]').waitFor();
      assert.equal(await pageB.locator('[data-devices]').count(), 0);
      console.log('Browser E2E passed: mobile workspace entry, room invite, account switching and tab isolation, device revocation, preferences, OAuth and email');
    } finally {
      await browser.close();
    }
  }
} finally {
  await Promise.allSettled(localBackends.map(async backend => {
    const payload = await (await fetch(backend.base, { signal: AbortSignal.timeout(2000) })).text();
    const token = payload.match(/name="rt-token" content="([^"]+)"/)?.[1];
    if (token) await fetch(backend.base + '/api/server/exit', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RT-Token': token },
      body: '{}', signal: AbortSignal.timeout(2000),
    });
  }));
  for (const proc of processes) proc.kill();
  gateway?.closeAllConnections();
  gateway?.close();
  await db.close();
  await rm(root, { recursive: true, force: true, maxRetries: 3 }).catch(console.error);
}
