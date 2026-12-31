"""Comprehensive regression tests for the full-stack UX, layout, onboarding, and reliability rectification."""
from __future__ import annotations

import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import test_multiroom as support  # noqa: E402

from bridge import (  # noqa: E402
    cli,
    cli_account,
    cloud_relay,
    common,
    debate,
    detached_jobs,
    network_settings,
    sanitize,
    workspace_access,
)


class RectificationSanitizationTests(unittest.TestCase):
    """Sec 2: Official cloud relay protection, log redaction, and self-hosted compatibility."""

    def test_official_relay_status_is_minimized_and_redacted(self):
        raw = {
            "enabled": True,
            "state": "connected",
            "public_url": "https://a7k9m2p4x8q1.35-236-170-212.sslip.io",
            "slug": "a7k9m2p4x8q1",
            "region": "tw-asia-east1",
            "last_error": "HTTP 503 from https://relay-node.35-236-170-212.sslip.io/register Bearer secret_tok_1234567890",
            "last_connected_at": 1760000000,
        }
        pub = cloud_relay.sanitize_public_status(raw, cloud_signed_in=True)
        self.assertTrue(pub["enabled"])
        self.assertEqual(pub["state"], "connected")
        self.assertTrue(pub["connected"])
        self.assertTrue(pub["can_reconnect"])
        self.assertNotIn("public_url", pub)
        self.assertNotIn("region", pub)
        self.assertNotIn("slug", pub)
        self.assertNotIn("last_error", pub)
        dumped = json.dumps(pub, ensure_ascii=False)
        self.assertNotIn("sslip.io", dumped)
        self.assertNotIn("tw-asia-east1", dumped)
        self.assertNotIn("35-236-170-212", dumped)
        self.assertNotIn("secret_tok", dumped)

    def test_relay_error_classification_and_log_filter(self):
        state, code, msg = sanitize.classify_relay_error(
            "HTTPSConnectionPool(host='node1.35-236-170-212.sslip.io', port=443): Read timed out."
        )
        self.assertEqual(state, "unreachable")
        self.assertEqual(code, "RELAY_CONNECT_TIMEOUT")
        self.assertNotIn("sslip.io", msg)
        self.assertNotIn("35-236-170-212", msg)

        user_err = sanitize.sanitize_user_error(
            "urlopen error: https://abc123.35-236-170-212.sslip.io/join#invite=inv_secret123456789",
            fallback="暂时无法建立远程连接。",
            error_code="RELAY_CONNECT_FAILED",
        )
        self.assertIn("暂时无法建立远程连接。", user_err)
        self.assertIn("RELAY_CONNECT_FAILED", user_err)
        self.assertNotIn("sslip.io", user_err)
        self.assertNotIn("inv_secret123456789", user_err)

        filt = sanitize.SanitizingLogFilter()
        rec = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Relay failed at https://x.35-236-170-212.sslip.io with token dev_abcdef1234567890",
            args=(),
            exc_info=None,
        )
        self.assertTrue(filt.filter(rec))
        self.assertNotIn("sslip.io", rec.getMessage())
        self.assertNotIn("dev_abcdef1234567890", rec.getMessage())

    def test_network_snapshot_distinguishes_official_relay_from_self_hosted(self):
        with patch.object(network_settings, "load", return_value={"mode": "cloud_relay", "custom_base_url": ""}):
            snap = network_settings.snapshot(
                relay_status={
                    "enabled": True,
                    "state": "connected",
                    "public_url": "https://hidden.35-236-170-212.sslip.io",
                    "slug": "hidden",
                    "region": "tw-asia-east1",
                    "connected_at": 1760000000,
                },
                cloud_signed_in=True,
            )
        self.assertTrue(snap["is_official_relay"])
        self.assertEqual(snap["entry_source"], "official_relay")
        self.assertEqual(snap["preferred_public_base"], "")
        self.assertNotIn("sslip.io", json.dumps(snap, ensure_ascii=False))

        with patch.object(network_settings, "load", return_value={
            "mode": "custom_domain", "custom_base_url": "https://my-selfhosted.example.org",
        }):
            self_snap = network_settings.snapshot()
        self.assertFalse(self_snap["is_official_relay"])
        self.assertEqual(self_snap["entry_source"], "custom_domain")
        self.assertEqual(self_snap["preferred_public_base"], "https://my-selfhosted.example.org")
        self.assertEqual(self_snap["custom_base_url"], "https://my-selfhosted.example.org")
        self.assertFalse(sanitize.is_managed_relay_url("https://my-selfhosted.example.org", entry_source="custom_domain"))
        self.assertTrue(sanitize.is_managed_relay_url("https://a.35-236-170-212.sslip.io"))


class RectificationCreateAndSandboxTests(unittest.TestCase):
    """Sec 4 & Sec 16: Idempotent room creation, create-status recovery, non-Git steps & sandbox dir."""

    def test_idempotent_room_creation_and_status_recovery(self):
        req_id = "req-idemp-test-001"
        st1, p1 = support.call("POST", "/api/rooms/new", {
            "name": "幂等创建测试",
            "mode": "work",
            "workdir": "",
            "participants": ["codex"],
            "client_request_id": req_id,
        })
        self.assertEqual(st1, 200)
        rid = p1["id"]
        self.assertFalse(p1.get("idempotent"))
        room = support.R.rooms.get(rid)
        self.assertIsNotNone(room)
        self.assertEqual(room.meta["mode"], "work")

        # Duplicate submission with same client_request_id returns the exact same room (no duplicate!)
        st2, p2 = support.call("POST", "/api/rooms/new", {
            "name": "幂等创建测试",
            "mode": "work",
            "workdir": "",
            "participants": ["codex"],
            "client_request_id": req_id,
        })
        self.assertEqual(st2, 200)
        self.assertEqual(p2["id"], rid)
        self.assertTrue(p2.get("idempotent"))

        # Lost response recovery via GET /api/rooms/create-status
        st3, p3 = support.call("GET", f"/api/rooms/create-status?client_request_id={req_id}")
        self.assertEqual(st3, 200)
        self.assertTrue(p3["exists"])
        self.assertEqual(p3["id"], rid)

        st4, p4 = support.call("GET", "/api/rooms/create-status?client_request_id=req-missing-999")
        self.assertEqual(st4, 200)
        self.assertFalse(p4["exists"])

    def test_sandbox_dir_creation_and_non_git_step_tracking(self):
        status, payload = support.call("POST", "/api/workspace/sandbox-dir", {})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        sandbox_path = Path(payload["path"])
        self.assertTrue(sandbox_path.is_dir())
        # Must NEVER auto-initialize .git without user consent
        self.assertFalse((sandbox_path / ".git").exists())
        self.assertTrue((sandbox_path / "README.txt").is_file())

        # Non-Git workdir step recording records added/modified files with undoable=False
        with tempfile.TemporaryDirectory() as nongit_dir:
            room = support.R.rooms.create("非Git追踪", "", nongit_dir, participants=["codex"])
            f_path = Path(nongit_dir) / "output_note.md"
            f_path.write_text("# Non-git output\n", encoding="utf-8")
            step_num = room.record_step("codex", None, [{"path": str(f_path), "op": "write"}], time.time() - 1, time.time())
            self.assertIsNotNone(step_num)
            step = room.meta["steps"][str(step_num)]
            self.assertTrue(step["non_git"])
            self.assertFalse(step["undoable"])
            self.assertTrue(any(c["path"].endswith("output_note.md") for c in step["files"]))


class RectificationTaskStopAndDebateTests(unittest.TestCase):
    """Sec 6 & Sec 17: Task phases, stop confirmation, late events, restart cleanup & debate bounds."""

    def test_stop_ais_detail_reports_structured_confirmation(self):
        room = support.R.rooms.create("停止语义测试", "", support.WD, participants=["codex"])
        started, release = threading.Event(), threading.Event()

        def slow_caller(ai, prompt, sid, images, mode, r):
            started.set()
            release.wait(5)
            return True, "迟到回复不应入列", sid or "codex-s", []

        with patch.object(support.R, "ai_caller", slow_caller):
            st, _ = support.call("POST", support.rp(room, "send"), {"text": "@codex 执行耗时任务"})
            self.assertEqual(st, 200)
            self.assertTrue(started.wait(5))
            st_stop, res = support.call("POST", support.rp(room, "stop"), {"targets": ["codex"]})
            self.assertEqual(st_stop, 200)
            self.assertIn("running", res)
            self.assertIn("codex", res["running"])
            self.assertIn("local_stopped", res)
            self.assertIn("remote_unconfirmed", res)
            release.set()
            self.assertTrue(support.idle(room))

        # Late result from stopped turn MUST NOT be accepted into room messages
        ai_msgs = [m["text"] for m in room.messages if m["speaker"] == "codex"]
        self.assertNotIn("迟到回复不应入列", ai_msgs)

    def test_stale_detached_job_cleaned_on_restart(self):
        room = support.R.rooms.create("重启清理测试", "", support.WD, participants=["codex"])
        jdir = Path(detached_jobs.jobs_dir(room.dir))
        jdir.mkdir(parents=True, exist_ok=True)
        stale_file = jdir / "job_stale_999.json"
        stale_file.write_text(json.dumps({
            "id": "job_stale_999",
            "room_id": room.id,
            "ai": "codex",
            "pid": 99999999,  # non-existent PID
            "status": "running",
            "started_at": time.time() - 3600,
        }), encoding="utf-8")
        detached_jobs.collect_for_room(room)
        # Stale dead job must be cleaned up and must NOT leave member stuck running
        self.assertNotIn("codex", room.state["running"])
        self.assertFalse(stale_file.exists())

    def test_debate_atomic_summarizing_never_exceeds_max_rounds(self):
        room = support.R.rooms.create("论道边界测试", "", support.WD, participants=["codex", "claude"])
        observed_invalid = []

        def caller(ai, prompt, sid, images, mode, r):
            st = debate.snapshot(r)
            if st and st.get("status") == "running" and st.get("max_rounds") is not None:
                if int(st.get("completed_rounds") or 0) >= int(st["max_rounds"]):
                    observed_invalid.append((st["status"], st["completed_rounds"], st["max_rounds"]))
            if "【论道最终回答】" in prompt:
                return True, "边界测试总结", sid or f"{ai}-s", []
            return True, f"{ai} 的观点", sid or f"{ai}-s", []

        with patch.object(support.R, "ai_caller", caller):
            st, _ = support.call("POST", support.rp(room, "debate/start"), {
                "topic": "边界测试议题", "min_rounds": 1, "max_rounds": 2, "blind_first": True,
            })
            self.assertEqual(st, 200)
            self.assertTrue(support.idle(room))
        self.assertEqual(observed_invalid, [])
        final = debate.snapshot(room)
        self.assertEqual(final["status"], "completed")
        self.assertEqual(final["completed_rounds"], 2)


class RectificationWorkspaceAccessAndCliTests(unittest.TestCase):
    """Sec 12, 13, 18: Cross-device policy enforcement, per-device revoke, CLI headless login & CJK width."""

    def test_cross_device_policy_excludes_projects_and_private_rooms_and_revokes_per_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(common, "LOG_DIR", tmp), \
                 patch.object(workspace_access, "trigger_sync_async"):
                workspace_access.update_policy({
                    "sharing_mode": "view_post",
                    "allow_ai": True,
                    "excluded_projects": ["proj-secret"],
                    "private_rooms": ["room-private"],
                })
                pol = workspace_access.get_policy()
                self.assertEqual(pol["excluded_projects"], ["proj-secret"])
                self.assertEqual(pol["private_rooms"], ["room-private"])
                self.assertFalse(workspace_access.is_room_visible("room-private", "proj-public", pol))
                self.assertFalse(workspace_access.is_room_visible("room-normal", "proj-secret", pol))
                self.assertTrue(workspace_access.is_room_visible("room-normal", "proj-public", pol))

                # Seed two active device sessions and revoke ONLY dev-a
                now = int(time.time())
                with workspace_access.LOCK:
                    workspace_access._save_sessions_locked([
                        {
                            "id": "ws-sess-a",
                            "token_hash": workspace_access._digest("ws_tok_a"),
                            "source_installation": "dev-a",
                            "source_label": "Phone A",
                            "scope": "view_post",
                            "allow_ai": True,
                            "allow_create": False,
                            "created_at": now,
                            "last_seen": now,
                            "expires_at": now + 3600,
                            "revoked": False,
                        },
                        {
                            "id": "ws-sess-b",
                            "token_hash": workspace_access._digest("ws_tok_b"),
                            "source_installation": "dev-b",
                            "source_label": "Laptop B",
                            "scope": "view_post",
                            "allow_ai": True,
                            "allow_create": False,
                            "created_at": now,
                            "last_seen": now,
                            "expires_at": now + 3600,
                            "revoked": False,
                        },
                    ])
                self.assertEqual(len(workspace_access.list_sessions()), 2)
                revoked = workspace_access.revoke_sessions(device_id="dev-a")
                self.assertEqual(revoked, 1)
                remaining = workspace_access.list_sessions()
                self.assertEqual([s["source_installation"] for s in remaining], ["dev-b"])

    def test_cli_headless_oauth_regenerates_expired_link_and_cjk_padding(self):
        self.assertEqual(cli._display_width("中文AB"), 6)
        self.assertEqual(cli._display_width(cli._pad_display("中文", 10)), 10)

        class FakeClient:
            def __init__(self):
                self.calls = []
                self.starts = 0

            def call(self, path, data=None):
                self.calls.append((path, data))
                act = (data or {}).get("action")
                if act == "oauth_start":
                    self.starts += 1
                    return {
                        "attempt": f"att-{self.starts}",
                        "url": f"https://example.test/pair/{self.starts}",
                        "user_code": "111122223333" if self.starts == 1 else "444455556666",
                    }
                if act == "oauth_poll":
                    if data["attempt"] == "att-1":
                        return {"status": "expired"}
                    return {"status": "ok", "signed_in": True}
                return {"ok": True}

        fake = FakeClient()
        out = io.StringIO()
        with patch("builtins.input", return_value="y"), \
             patch("bridge.cli_account.sys.stdin.isatty", return_value=True), \
             patch("bridge.cli_account.sleep"):
            from contextlib import redirect_stdout
            with redirect_stdout(out):
                res = cli_account.oauth_login(fake, "github", "v1")
        self.assertTrue(res["signed_in"])
        self.assertEqual(fake.starts, 2)
        self.assertIn("1111-2222-3333", out.getvalue())
        self.assertIn("4444-5555-6666", out.getvalue())


class RectificationFrontendContractTests(unittest.TestCase):
    """Sec 3, 7, 14, 15, 19: Verify static JS syntax, safe AI file cards, glossary & synonyms."""

    def test_all_modified_js_assets_pass_node_syntax_check(self):
        js_files = [
            "static/app-core.js",
            "static/app-runtime.js",
            "static/app-chat.js",
            "static/app-meeting.js",
            "static/workspace.js",
            "static/harness-ui.js",
            "static/connections.js",
            "static/cloud-account.js",
            "static/guide-center.js",
            "static/app/composer-bar.js",
            "static/app/inspector-tabs.js",
            "static/app/workspace-directory.js",
            "static/app/settings-center.js",
            "static/app/device-pairing.js",
            "static/app/host-connections.js",
            "static/app/agent-shares.js",
            "website/pair-device.js",
            "desktop_electron/core.cjs",
            "desktop_electron/main.cjs",
            "desktop_electron/renderer/startup.js",
            "desktop_electron/renderer/workspace.js",
        ]
        for rel in js_files:
            res = subprocess.run(["node", "--check", str(ROOT / rel)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"node --check failed for {rel}: {res.stderr}")

    def test_safe_file_card_and_guide_glossary_contracts(self):
        chat_src = (ROOT / "static/app-chat.js").read_text(encoding="utf-8")
        self.assertIn("function renderSafeFileCard", chat_src)
        self.assertIn("该文件位于另一台设备，当前没有访问权限。", chat_src)
        self.assertNotIn('href="file://', chat_src)

        guide_src = (ROOT / "static/guide-center.js").read_text(encoding="utf-8")
        self.assertIn("GLOSSARY_TERMS", guide_src)
        self.assertIn("GUIDE_SYNONYMS", guide_src)
        for term in ("Harness", "CLI", "ACP", "MCP", "Token", "Git"):
            self.assertIn(term, guide_src)
        for state in ("unseen", "viewed", "in_progress", "completed", "skipped"):
            self.assertIn(f"'{state}'", guide_src)

        settings_src = (ROOT / "static/app/settings-center.js").read_text(encoding="utf-8")
        self.assertNotIn("relayInfo.public_url", settings_src)
        self.assertNotIn("relayInfo.region", settings_src)
        self.assertNotIn("relayInfo.last_error", settings_src)


if __name__ == "__main__":
    unittest.main()
