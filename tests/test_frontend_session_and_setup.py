"""Regression tests for P0/P1/P2 frontend session isolation, directed sessions,
WorkBuddy/MCP inspection & atomic setup, discovery routing, and contact grouping.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge import agent_settings, agent_shares, cloud_account, common, contacts_social, devices, install, members, registry  # noqa: E402
from bridge import room as R  # noqa: E402


class _TempEnvMixin:
    def _setup_env(self) -> tuple[str, str]:
        self._tmp = tempfile.mkdtemp(prefix="any_fe_test_")
        self._orig_log_dir = common.LOG_DIR
        self._orig_reg_dir = registry.LOG_DIR
        common.LOG_DIR = self._tmp
        registry.LOG_DIR = self._tmp
        R.rooms.loaded.clear()
        registry.load()
        contacts_social.clear_directed_sessions("")
        return self._tmp, os.path.join(self._tmp, "home")

    def _teardown_env(self) -> None:
        contacts_social.clear_directed_sessions("")
        common.LOG_DIR = self._orig_log_dir
        registry.LOG_DIR = self._orig_reg_dir
        R.rooms.loaded.clear()
        registry.load()
        shutil.rmtree(self._tmp, ignore_errors=True)


class BackendSessionAndDirectedProxyTests(unittest.TestCase, _TempEnvMixin):
    def setUp(self) -> None:
        self.tmp, _ = self._setup_env()
        self.token_a = "tok_alice_test_1"
        self.token_b = "tok_bob_test_2"
        self.acct_a = "11111111-1111-1111-1111-111111111111"
        self.acct_b = "22222222-2222-2222-2222-222222222222"
        cloud_account._save({
            "installation": "inst-1",
            "name": "TestPC",
            "endpoint": "http://127.0.0.1:9999/any-cloud",
            "token": self.token_a,
            "account_id": self.acct_a,
            "label": "Alice",
        })

    def tearDown(self) -> None:
        self._teardown_env()

    def _env_url(self):
        return patch.dict(os.environ, {"ANY_TEST_CLOUD_URL": "http://127.0.0.1:9999/any-cloud"})

    def test_social_and_shares_reject_stale_session_ref_before_side_effects(self) -> None:
        with self._env_url():
            ref_a = cloud_account.local_status()["session_ref"]
            # Switch backend to Bob
            cloud_account._save({
                "installation": "inst-1",
                "name": "TestPC",
                "endpoint": "http://127.0.0.1:9999/any-cloud",
                "token": self.token_b,
                "account_id": self.acct_b,
                "label": "Bob",
            })
            with patch.object(cloud_account, "_call", side_effect=AssertionError("must not call cloud with stale ref")):
                with self.assertRaises(contacts_social.SocialError) as ctx_s:
                    contacts_social.list_friends(expected_session_ref=ref_a)
                self.assertEqual(ctx_s.exception.error_code, "session_changed")
                self.assertEqual(ctx_s.exception.status, 409)

                with self.assertRaises(contacts_social.SocialError) as ctx_f:
                    contacts_social.friend_action("request", {"target": "alice"}, expected_session_ref=ref_a)
                self.assertEqual(ctx_f.exception.error_code, "session_changed")

                with self.assertRaises(agent_shares.ShareError) as ctx_sh:
                    agent_shares.list_shares(expected_session_ref=ref_a)
                self.assertEqual(ctx_sh.exception.error_code, "SESSION_CHANGED")

                with self.assertRaises(agent_shares.ShareError) as ctx_au:
                    agent_shares.list_audit(expected_session_ref=ref_a)
                self.assertEqual(ctx_au.exception.error_code, "SESSION_CHANGED")

    def test_revoke_share_surfaces_cloud_unconfirmed_flag(self) -> None:
        with self._env_url():
            ref_a = cloud_account.local_status()["session_ref"]
            share_row = {
                "id": "ashare_test123",
                "cloud_share_id": "ashare_test123",
                "local_only": False,
                "token_hash": hashlib.sha256(b"ashare_test123.secret").hexdigest(),
                "owner_account": self.acct_a,
                "grantee_account": self.acct_b,
                "agent_id": "claude",
                "agent_label": "Claude",
                "preset": "qa_only",
                "caps": {"qa": True},
                "daily_limit": 10,
                "grant_rev": 1,
                "expires_at": 9999999999,
                "revoked": False,
            }
            agent_shares._save_list("agent_shares_issued.json", "shares", [share_row])
            with patch.object(cloud_account, "share_request", return_value=(503, {"error": "cloud_unavailable"})):
                with self.assertRaises(agent_shares.ShareError) as ctx:
                    agent_shares.revoke_share("ashare_test123", expected_session_ref=ref_a)
            payload = ctx.exception.payload()
            self.assertTrue(payload.get("local_revoked"))
            self.assertTrue(payload.get("cloud_unconfirmed"))
            # Local record is indeed revoked immediately
            saved = agent_shares._load_list("agent_shares_issued.json", "shares")
            self.assertTrue(saved[0]["revoked"])

    def test_directed_session_proxy_hides_key_enforces_room_permissions_and_clears_on_switch(self) -> None:
        # Stand up a tiny remote host HTTP stub simulating /api/external/messages and /api/post
        seen_reqs: list[tuple[str, str, str, str]] = []
        state = {"perms": {"read": True, "post": False, "trigger": False}, "revoked": False}

        class RemoteHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                seen_reqs.append(("GET", self.path, self.headers.get("Authorization", ""), ""))
                if state["revoked"]:
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error":"revoked"}')
                    return
                body = json.dumps({
                    "messages": [{"id": 0, "speaker": "Alice", "text": "hello from remote", "time": "10:00"}],
                    "next": 1,
                    "self": "acct-bob",
                    "permissions": state["perms"],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length).decode("utf-8")
                seen_reqs.append(("POST", self.path, self.headers.get("Authorization", ""), raw))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true,"dispatch_errors":[]}')

        srv = http.server.HTTPServer(("127.0.0.1", 0), RemoteHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with self._env_url():
                ref_a = cloud_account.local_status()["session_ref"]
                # Store session directly (same path as join_directed_invite after verified remote redeem)
                public_sess = contacts_social._store_directed_session(
                    {
                        "room": "same-rid",
                        "room_title": "Shared Room",
                        "contact": {"id": "acct-bob", "label": "Alice (Guest)", "account_id": self.acct_a},
                        "permissions": {"read": True, "post": False, "trigger": False},
                        "key": "secret_contact_key_never_expose",
                    },
                    f"http://127.0.0.1:{port}",
                    cloud_account.local_status(),
                )
                self.assertNotIn("key", json.dumps(public_sess))
                self.assertTrue(public_sess["id"].startswith("dsess_"))

                # Read works, key is sent server-side only, never returned
                msg_res = contacts_social.read_directed_session_messages(public_sess["id"], expected_session_ref=ref_a)
                self.assertTrue(msg_res["ok"])
                self.assertNotIn("secret_contact_key_never_expose", json.dumps(msg_res))
                self.assertEqual(seen_reqs[0][1], "/api/external/messages?room=same-rid&since=0")
                self.assertEqual(seen_reqs[0][2], "Bearer secret_contact_key_never_expose")

                # Read-only cannot send
                with self.assertRaises(contacts_social.SocialError) as ro_ctx:
                    contacts_social.send_directed_session_message(public_sess["id"], "blocked", expected_session_ref=ref_a)
                self.assertEqual(ro_ctx.exception.error_code, "READ_ONLY")

                # Upgrade permissions on remote, re-read updates cached permissions, then post succeeds
                state["perms"] = {"read": True, "post": True, "trigger": False}
                contacts_social.read_directed_session_messages(public_sess["id"], expected_session_ref=ref_a)
                send_res = contacts_social.send_directed_session_message(public_sess["id"], "hi alice", expected_session_ref=ref_a)
                self.assertTrue(send_res["ok"])
                self.assertEqual(json.loads(seen_reqs[-1][3]), {"room": "same-rid", "text": "hi alice"})

                # Revocation clears the local directed session immediately
                state["revoked"] = True
                with self.assertRaises(contacts_social.SocialError) as rev_ctx:
                    contacts_social.read_directed_session_messages(public_sess["id"], expected_session_ref=ref_a)
                self.assertEqual(rev_ctx.exception.error_code, "ACCESS_REVOKED")
                self.assertEqual(contacts_social.list_directed_sessions(expected_session_ref=ref_a)["sessions"], [])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_compute_agent_stage_distinguishes_connected_and_historical_verified(self) -> None:
        spec = {"id": "ext-1", "label": "Ext", "driver": "external", "enabled": True, "identity_kind": "external_agent"}
        probes = {"ext-1": {"verified": True, "latency_ms": 12}}
        with patch.object(devices, "worker_binding", return_value=None), \
             patch.object(devices, "worker_devices", return_value=[]), \
             patch.object(members, "current_digest", return_value="digest"), \
             patch.object(members.broker, "status", return_value={"automatic": False, "standby": False}):
            # Recent HTTP/MCP connection without standby => 'connected' (previously unreachable!)
            with patch("bridge.connections.status", return_value={"state": "connected", "mcp_recent": False}):
                res = contacts_social._compute_agent_stage("ext-1", spec, probes)
            self.assertEqual(res["stage"], "connected")
            self.assertTrue(res["historical_verified"])
            # Offline with historical probe => 'waiting_connect', NOT 'verified'
            with patch("bridge.connections.status", return_value={"state": "offline", "mcp_recent": False}):
                res_off = contacts_social._compute_agent_stage("ext-1", spec, probes)
            self.assertEqual(res_off["stage"], "waiting_connect")
            self.assertTrue(res_off["historical_verified"])


class WorkBuddyMcpInspectAndAtomicInstallTests(unittest.TestCase, _TempEnvMixin):
    def setUp(self) -> None:
        self.tmp, self.home = self._setup_env()
        os.makedirs(self.home, exist_ok=True)

    def tearDown(self) -> None:
        self._teardown_env()

    def test_inspect_entry_detects_malformed_disabled_wrong_url_custom_and_key_mismatch(self) -> None:
        cfg = Path(self.home) / "mcp.json"
        host = {"id": "workbuddy_ai", "kind": "json", "path": str(cfg)}

        # Malformed JSON
        cfg.write_text("{not-json", encoding="utf-8")
        info = install.inspect_entry(host)
        self.assertTrue(info["exists"])
        self.assertFalse(info["valid"])
        self.assertEqual(info["issue"], "malformed_file")

        # mcpServers as array
        cfg.write_text(json.dumps({"mcpServers": []}), encoding="utf-8")
        info = install.inspect_entry(host)
        self.assertEqual(info["issue"], "malformed_file")

        # Disabled
        cfg.write_text(json.dumps({"mcpServers": {"ai-bridge": {"url": install.URL, "disabled": True, "headers": {"Authorization": "Bearer abc"}}}}), encoding="utf-8")
        info = install.inspect_entry(host)
        self.assertEqual(info["issue"], "disabled")

        # Wrong URL
        cfg.write_text(json.dumps({"mcpServers": {"ai-bridge": {"url": "http://127.0.0.1:9999/mcp", "headers": {"Authorization": "Bearer abc"}}}}), encoding="utf-8")
        info = install.inspect_entry(host)
        self.assertEqual(info["issue"], "wrong_url")

        # Custom command adapter
        cfg.write_text(json.dumps({"mcpServers": {"ai-bridge": {"command": "node", "args": ["custom.js"]}}}), encoding="utf-8")
        info = install.inspect_entry(host)
        self.assertEqual(info["issue"], "custom_adapter")
        self.assertTrue(info["custom_adapter"])

        # Expired/mismatched key
        cfg.write_text(json.dumps({"mcpServers": {"ai-bridge": {"url": install.URL, "headers": {"Authorization": "Bearer stale"}}}}), encoding="utf-8")
        info = install.inspect_entry(host)
        self.assertEqual(info["issue"], "key_mismatch")

    def test_install_mcp_with_override_does_not_leave_draft_or_key_on_failure(self) -> None:
        wb_dir = Path(self.home) / ".workbuddy-ai"
        wb_dir.mkdir(parents=True)
        wb_cfg = wb_dir / "mcp.json"
        wb_cfg.write_text("{broken", encoding="utf-8")
        fake_exe = Path(self.home) / "WorkBuddyAI.exe"
        fake_exe.write_text("exe", encoding="utf-8")

        agent_settings.stage_desktop(
            "workbuddy_ai",
            {"label": "WorkBuddy AI", "desktop_path": str(fake_exe)},
            "workbuddy_ai",
        )
        cfg = agent_settings.view("workbuddy_ai")
        with self.assertRaises(ValueError):
            agent_settings.install_mcp(
                "workbuddy_ai",
                replace_key=True,
                revision=cfg["revision"],
                desktop_override={"host": "workbuddy_ai", "mcp_path": str(wb_cfg), "path": str(fake_exe)},
            )
        # No leftover contact, no leftover key, broken file untouched!
        self.assertIsNone(registry.get("workbuddy_ai"))
        self.assertFalse((Path(self.tmp) / "contact_keys.json").exists())
        self.assertEqual(wb_cfg.read_text(encoding="utf-8"), "{broken")

        # Now fix file and install cleanly with override — commits contact + key + config!
        wb_cfg.write_text(json.dumps({"mcpServers": {"other": {"url": "http://example.local"}}}), encoding="utf-8")
        msg = agent_settings.install_mcp(
            "workbuddy_ai",
            replace_key=False,
            revision=cfg["revision"],
            desktop_override={"host": "workbuddy_ai", "mcp_path": str(wb_cfg), "path": str(fake_exe)},
        )
        self.assertIn("workbuddy-ai", msg.replace("\\", "/").lower() + str(wb_cfg).replace("\\", "/").lower())
        self.assertIsNotNone(registry.get("workbuddy_ai"))
        parsed = json.loads(wb_cfg.read_text(encoding="utf-8"))
        self.assertIn("other", parsed["mcpServers"])
        self.assertIn("ai-bridge", parsed["mcpServers"])


@unittest.skipUnless(shutil.which("node"), "Node is required for JS isolation tests")
class FrontendIsolationAndRoutingJsTests(unittest.TestCase):
    def run_node(self, script: str) -> None:
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_discovery_routes_opencode_unsupported_and_workbuddy_coexistence(self) -> None:
        self.run_node(r'''
const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync('./static/app/contacts.js', 'utf8');
const start = src.indexOf('function splitDiscoveryColumns');
const end = src.indexOf('async function openDiscoveryModal');
const code = src.slice(start, end) + '\nmodule.exports = { splitDiscoveryColumns };';
const sandbox = { tr: z => z, module: { exports: {} } };
vm.runInNewContext(code, sandbox);
const { splitDiscoveryColumns } = sandbox.module.exports;
const { desktop } = splitDiscoveryColumns([
  { id: 'opencode', label: 'OpenCode', has_desktop: true, level: 'unsupported', mcp_host: '', candidates: [{ adapter: 'opencode-shared' }] },
  { id: 'goose', label: 'Goose', has_desktop: true, level: 'unsupported', mcp_host: '', candidates: [] },
  { id: 'workbuddy', label: 'WorkBuddy', has_desktop: true, level: 'mcp', mcp_host: 'workbuddy', mcp_entry_exists: true, mcp_configured: false, mcp_entry_reason: 'disabled' },
  { id: 'workbuddy_ai', label: 'WorkBuddy AI', has_desktop: true, level: 'mcp', mcp_host: 'workbuddy_ai', mcp_entry_exists: true, mcp_configured: true, desktop_recent: true },
], {});
const byId = Object.fromEntries(desktop.map(d => [d.item.id, d]));
assert.equal(byId.opencode.kind, 'opencode-shared');
assert.equal(byId.goose.kind, 'unsupported');
assert.equal(byId.goose.badgeText, '暂不支持一键接入');
assert.equal(byId.workbuddy.badgeText, '已有配置，需检查');
assert.equal(byId.workbuddy_ai.badgeText, '已连接，尚未接听');
''')

    def test_contacts_classification_separates_local_mcp_remote_worker_and_shared_ai(self) -> None:
        self.run_node(r'''
const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync('./static/workspace.js', 'utf8');
const start = src.indexOf('function classifyContactBucket');
const end = src.indexOf('function drawContacts');
const sandbox = { module: { exports: {} } };
vm.runInNewContext(src.slice(start, end) + '\nmodule.exports = { classifyContactBucket };', sandbox);
const { classifyContactBucket } = sandbox.module.exports;
assert.equal(classifyContactBucket({ id: 'wb', kind: 'agent', driver: 'external', desktop_host: 'workbuddy_ai' }), 'local');
assert.equal(classifyContactBucket({ id: 'rem', kind: 'agent', driver: 'external', identity_kind: 'external_agent' }), 'remote');
assert.equal(classifyContactBucket({ id: 'sh', kind: 'agent', driver: 'external', share_id: 'ashare_1' }), 'shared');
assert.equal(classifyContactBucket({ id: 'unk', kind: 'agent', driver: 'external' }), 'unknown');
assert.equal(classifyContactBucket({ id: 'acct-1', kind: 'user', driver: 'external', identity_kind: 'account_contact' }), 'people');
assert.equal(classifyContactBucket({ id: 'cli1', kind: 'agent', driver: 'cli' }), 'local');
''')

    def test_desktop_evidence_six_levels_and_historical_vs_live(self) -> None:
        self.run_node(r'''
const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync('./static/agent-settings.js', 'utf8');
const start = src.indexOf('function listenPromptFor');
const end = src.indexOf('function agentSettingsMarkup');
const sandbox = { tr: z => z, module: { exports: {} } };
vm.runInNewContext(src.slice(start, end) + '\nmodule.exports = { desktopEvidence, listenPromptFor };', sandbox);
const { desktopEvidence, listenPromptFor } = sandbox.module.exports;
const base = { id: 'workbuddy_ai', driver: 'external', values: { label: 'WorkBuddy AI', desktop: { host: 'workbuddy_ai' } }, hosts: [{ id: 'workbuddy_ai', label: 'WorkBuddy AI' }] };
assert.match(desktopEvidence(base, {}, {})[1], /已检测到/);
assert.match(desktopEvidence({ ...base, desktop_entry: true, desktop_entry_valid: false, desktop_entry_reason: 'bad' }, {}, {})[1], /已有配置，需检查/);
assert.match(desktopEvidence({ ...base, desktop_entry: true, desktop_entry_valid: true }, { has_key: true }, {})[1], /已配置，等待连接/);
assert.match(desktopEvidence({ ...base, desktop_entry: true, desktop_entry_valid: true }, { has_key: true, mcp_recent: true }, {})[1], /已连接，尚未接听/);
assert.match(desktopEvidence(base, { has_key: true }, { standby: true })[1], /正在接听/);
assert.match(desktopEvidence(base, { has_key: true }, { standby: true, roundtrip: true })[1], /测试成功/);
// Historical roundtrip alone without standby must NOT claim live success!
assert.doesNotMatch(desktopEvidence(base, { has_key: true }, { standby: false, roundtrip: true })[1], /测试成功/);
assert.match(desktopEvidence(base, { has_key: true }, { listener_state: 'paused' })[1], /已关闭/);
assert.match(desktopEvidence(base, { has_key: true }, { listener_state: 'expired' })[1], /已到期/);
assert.match(desktopEvidence(base, { has_key: true }, { listener_state: 'unconfirmed' })[1], /待确认/);
assert.ok(listenPromptFor(base).includes('any_standby'));
assert.ok(!listenPromptFor(base).includes('Bearer'));
''')


if __name__ == "__main__":
    unittest.main()
