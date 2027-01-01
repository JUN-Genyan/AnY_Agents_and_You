"""Tests for upgraded permission presets, Claude write/exec split,现网 bug fixes, and 3-stage cross-account Agent sharing."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bridge import (
    access,
    agent_shares,
    agents,
    cloud_account,
    common,
    isolated_runner,
    member,
    registry,
    room as R,
)


class PermissionsAndCrossAccountSharingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="any_shares_test_")
        self._old_paths = (common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT)
        common.LOG_DIR = self.tmp
        common.MEET_DIR = os.path.join(self.tmp, "meetings")
        common.ATT_BASE = os.path.join(self.tmp, "attachments")
        common.PROJECT = self.tmp
        os.makedirs(common.MEET_DIR, exist_ok=True)
        os.makedirs(common.ATT_BASE, exist_ok=True)
        os.environ["ROUNDTABLE_NO_PRESETS"] = "1"
        registry.load()
        registry.save_agent({"id": "claude", "label": "Claude", "kind": "agent", "driver": "claude", "enabled": True})
        registry.save_agent({"id": "codex", "label": "Codex", "kind": "agent", "driver": "codex", "enabled": True})
        registry.save_agent({"id": "alice", "label": "Alice", "kind": "user", "driver": "external", "enabled": True})
        self.room = R.rooms.create("项目 A", "", self.tmp, participants=["claude", "codex", "alice"])
        agent_shares.set_executor_override(None)

    def tearDown(self):
        agent_shares.set_executor_override(None)
        self.room.close()
        R.rooms.loaded.clear()
        common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT = self._old_paths
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cloud_failure_and_session_change_never_publish_a_card(self):
        url = "https://fixture.invalid"
        def login(name):
            cloud_account._save({"name": "Windows 设备", "installation": "host", "endpoint": url,
                                 "token": name, "account_id": name, "label": "User " + name})

        def lookup(endpoint, payload, token, **kwargs):
            self.assertNotIn("session_ref", payload)
            if payload["action"] == "social_user_lookup":
                self.assertEqual(payload["query"], "bob")
                return 200, {"ok": True, "found": True, "user": {"account_id": "b"}}
            if payload["action"] == "share_create":
                return 200, {"ok": True, "share_id": payload["share_id"]}
            return 503, {"error": "cloud_unavailable"}

        def create():
            return agent_shares.create_share("codex", "@bob", route_url="https://host.invalid")

        with patch.object(cloud_account, "endpoint", return_value=url), patch.object(cloud_account, "_call", side_effect=lookup):
            login("a")
            for failure in ((503, {"error": "cloud_unavailable"}), (200, {"ok": True, "share_id": "wrong"})):
                with patch.object(cloud_account, "share_request", return_value=failure):
                    with self.assertRaises(agent_shares.ShareError):
                        create()
                self.assertFalse(agent_shares.list_shares()["issued"])
            created = create()
            card = created["share_card"]
            self.assertEqual(card["owner_account"], "a")
            self.assertEqual(card["owner_label"], "User a")
            self.assertEqual(len(agent_shares.list_shares()["issued"]), 1)
            login("b")
            self.assertFalse(agent_shares.list_shares()["issued"])
            self.assertIsNone(agent_shares._find_issued_by_token(card["token"]))
            with self.assertRaises(agent_shares.ShareError):
                agent_shares.revoke_share(card["id"])
            with self.assertRaises(agent_shares.ShareError):
                agent_shares.accept_share(card)
            self.assertFalse(agent_shares.list_shares()["received"])
            agent_shares.on_account_event("logout", account_id="b")
            login("a")
            self.assertFalse(agent_shares.list_shares()["issued"][0]["revoked"])
            with self.assertRaisesRegex(agent_shares.ShareError, "本机已撤销"):
                agent_shares.revoke_share(card["id"])
            self.assertTrue(agent_shares.list_shares()["issued"][0]["revoked"])

            def switch(*args, **kwargs):
                login("b")
                return 200, {"ok": True, "friends": ["private"]}
            for request in (cloud_account.social_request, cloud_account.share_request):
                login("a")
                old = cloud_account.local_status()["session_ref"]
                with patch.object(cloud_account, "_call", side_effect=switch) as call:
                    self.assertEqual(request("list"), (409, {"error": "session_changed"}))
                    self.assertEqual(request("list", {"session_ref": old}), (409, {"error": "session_changed"}))
                    self.assertEqual(call.call_count, 1)

    def test_claude_write_without_exec_and_codex_rejection(self):
        ok, err = self.room.set_members(
            ["claude", "codex", "alice"],
            {
                "claude": access.permissions_for_preset("claude", "code_only"),
                "codex": access.permissions_for_preset("codex", "discuss"),
                "alice": access.permissions_for_preset("alice", "observer"),
            },
        )
        self.assertTrue(ok, err)
        self.assertEqual(access.effective_work_caps(self.room, "claude"), (True, False))
        self.assertEqual(access.preset_for("claude", access.permissions(self.room, "claude")), "code_only")
        self.assertEqual(access.preset_for("alice", access.permissions(self.room, "alice")), "observer")

        cmd = agents.build_cmd("claude", "work", None, ["claude"], room=self.room)
        self.assertIn("--disallowedTools", cmd)
        self.assertIn("Bash", cmd)
        self.assertNotIn("bypassPermissions", cmd)

        # Codex does not support split write/exec -> rejected cleanly
        ok_codex, err_codex = self.room.set_members(
            ["claude", "codex"],
            {"claude": {"work": False}, "codex": {"work": True, "ws_write": True, "ws_exec": False}},
        )
        self.assertFalse(ok_codex)
        self.assertIn("Shell", err_codex)

    def test_member_mount_parser_and_tui_bug_fixes(self):
        mounts = member.parse_mounts(["harness-abc"], default_agent="claude")
        self.assertEqual(mounts, {"harness-abc": "claude"})
        mounts2 = member.parse_mounts(["harness-abc=codex"])
        self.assertEqual(mounts2, {"harness-abc": "codex"})

        dc_src = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge", "terminal_device_center.py").read_text(encoding="utf-8")
        self.assertIn("/api/devices/workers/revoke", dc_src)
        self.assertNotIn("/api/devices/worker/revoke", dc_src)

        # Verify SQL CWE-639 and CWE-863 fixes in historical migration files
        mig_root = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "supabase", "migrations")
        ws_sql = (mig_root / "20261222120000_any_cloud_workspace_access.sql").read_text(encoding="utf-8")
        self.assertIn("CWE-639", ws_sql)
        self.assertNotIn("if not v_rebind then", ws_sql)
        fr_sql = (mig_root / "20261222130000_any_cloud_friends_and_invites.sql").read_text(encoding="utf-8")
        self.assertIn("FOR UPDATE", fr_sql)
        self.assertIn("redeemed_at IS NULL", fr_sql)

    def test_three_stage_cross_account_sharing_and_five_failure_modes(self):
        # Owner (老王) creates share card for grantee (小李)
        created = agent_shares.create_share(
            "claude",
            "acct-xiaoli",
            preset="qa_and_approve",
            expires_days=7,
            daily_limit=4,
            allow_handoff=False,
            target_label="小李",
            owner_label="老王",
            route_url="http://127.0.0.1:8765",
        )
        self.assertTrue(created["ok"])
        card = created["share_card"]
        share_id = card["id"]
        token = card["token"]

        # Grantee accepts card -> registers shared_agent contact
        accepted = agent_shares.accept_share(card, room_id=self.room.id)
        self.assertTrue(accepted["ok"])
        cid = accepted["contact_id"]
        self.assertTrue(access.is_shared_agent(cid))
        self.assertIn(cid, self.room.ais)

        # Prepare owner's project folder with normal file + sensitive .env
        owner_dir = os.path.join(self.tmp, "owner_proj")
        os.makedirs(owner_dir, exist_ok=True)
        spec_file = os.path.join(owner_dir, "order-spec.md")
        env_file = os.path.join(owner_dir, ".env")
        Path(spec_file).write_text("expired -> closed only\n", encoding="utf-8")
        Path(env_file).write_text("SECRET_KEY=sk-ant-12345678901234567890123456\n", encoding="utf-8")

        def fake_exec(req: dict):
            stage = req["stage"]
            if stage == "qa":
                self.assertEqual(req["approved_files"], [])
                return {"ok": True, "text": "接口命名建议统一使用 snake_case"}
            if stage == "read_refs":
                # Sensitive .env MUST be filtered out automatically
                self.assertEqual(req["approved_files"], ["owner_proj/order-spec.md"])
                return {"ok": True, "text": "已核对 order-spec.md，expired 只允许转到 closed"}
            if stage == "propose_patch":
                # Edit ONLY the isolated work_copy, never owner_dir
                target = Path(req["work_dir"]) / "validator.py"
                target.write_text("def check(cur, nxt):\n    if cur == 'expired' and nxt != 'closed':\n        raise ValueError()\n", encoding="utf-8")
                # Include synthetic secret in commentary to verify leak scanner warns owner!
                return {"ok": True, "text": "已生成补丁（注意检查 sk-ant-abcdefghijklmnopqrstuvwx）"}
            return {"ok": False, "error": "unexpected"}

        agent_shares.set_executor_override(fake_exec)

        # Stage 1: Pure conversation QA (auto-delivered + idempotency dedup)
        r1 = agent_shares.receive_remote_task(
            token,
            {"caller_account": "acct-xiaoli", "stage": "qa", "prompt": "命名有歧义吗？", "idempotency_key": "k1"},
            run_sync=True,
        )
        self.assertEqual(r1["task"]["state"], "delivered")
        self.assertIn("snake_case", r1["task"]["delivered"]["text"])
        r1_dup = agent_shares.receive_remote_task(
            token,
            {"caller_account": "acct-xiaoli", "stage": "qa", "prompt": "命名有歧义吗？", "idempotency_key": "k1"},
            run_sync=True,
        )
        self.assertTrue(r1_dup["deduplicated"])

        # Failure mode 4: Agent-to-agent handoff blocked by default
        with self.assertRaises(agent_shares.ShareError) as ctx_handoff:
            agent_shares.receive_remote_task(
                token,
                {"caller_account": "acct-xiaoli", "stage": "qa", "prompt": "转派任务", "caller_is_agent": True},
                run_sync=True,
            )
        self.assertEqual(ctx_handoff.exception.error_code, "HANDOFF_FORBIDDEN")

        # Stage 2: Request reading approved owner folder (.env auto-filtered) -> pending_approval -> pending_review -> delivered
        r2 = agent_shares.receive_remote_task(
            token,
            {"caller_account": "acct-xiaoli", "stage": "read_refs", "prompt": "对照 order-spec.md 核对"},
            run_sync=True,
        )
        self.assertEqual(r2["task"]["state"], "pending_approval")
        app2 = agent_shares.decide_task_approval(r2["task"]["id"], allow=True, approved_paths=[owner_dir], run_sync=True)
        self.assertEqual(app2["task"]["state"], "pending_review")
        # Caller CANNOT see unreviewed result yet
        caller_view = agent_shares.get_task_for_caller(token, r2["task"]["id"])
        self.assertNotIn("delivered", caller_view)
        agent_shares.decide_task_delivery(r2["task"]["id"], deliver=True)
        caller_after = agent_shares.get_task_for_caller(token, r2["task"]["id"])
        self.assertEqual(caller_after["state"], "delivered")
        self.assertIn("expired", caller_after["delivered"]["text"])

        # Stage 3: Request reviewable patch -> diff extracted + leak warning flagged + owner original dir untouched
        r3 = agent_shares.receive_remote_task(
            token,
            {
                "caller_account": "acct-xiaoli",
                "stage": "propose_patch",
                "prompt": "生成 validator.py 补丁",
                "target_snippets": [{"path": "validator.py", "content": "def check(cur, nxt):\n    return True\n"}],
            },
            run_sync=True,
        )
        self.assertEqual(r3["task"]["state"], "pending_approval")
        app3 = agent_shares.decide_task_approval(r3["task"]["id"], allow=True, approved_paths=[owner_dir], run_sync=True)
        self.assertEqual(app3["task"]["state"], "pending_review")
        self.assertEqual(len(app3["task"]["result"]["patches"]), 1)
        self.assertTrue(any(w["kind"] == "openai_or_anthropic_key" for w in app3["task"]["result"]["leak_warnings"]))
        # Owner's original file untouched
        self.assertEqual(Path(spec_file).read_text(encoding="utf-8"), "expired -> closed only\n")
        agent_shares.decide_task_delivery(r3["task"]["id"], deliver=True, selected_files=["validator.py"], include_text=False)
        deliv3 = agent_shares.get_task_for_caller(token, r3["task"]["id"])
        self.assertEqual(deliv3["state"], "delivered")
        self.assertEqual(deliv3["delivered"]["text"], "")
        self.assertIn("+    if cur == 'expired'", deliv3["delivered"]["patches"][0]["diff"])

        # Failure mode 5: Retry of Stage 2 requires fresh approval + hits daily quota (limit=4, used=3 -> 4th succeeds, 5th hits 429)
        r4 = agent_shares.receive_remote_task(
            token,
            {"caller_account": "acct-xiaoli", "stage": "read_refs", "prompt": "重试读资料", "retry_of": r2["task"]["id"]},
            run_sync=True,
        )
        self.assertEqual(r4["task"]["state"], "pending_approval")
        with self.assertRaises(agent_shares.ShareError) as ctx_quota:
            agent_shares.receive_remote_task(
                token,
                {"caller_account": "acct-xiaoli", "stage": "qa", "prompt": "第5次超额"},
                run_sync=True,
            )
        self.assertEqual(ctx_quota.exception.error_code, "QUOTA_EXCEEDED")

        # Failure mode 3: Workspace changed between approval & execution -> blocked!
        # Simulate by modifying spec_file right before worker runs
        agent_shares._update_task(r4["task"]["id"], lambda t: t.update(
            state="queued",
            approved_paths=[spec_file],
            workspace_fingerprint=isolated_runner.workspace_fingerprint([spec_file]),
        ))
        Path(spec_file).write_text("changed after approval\n", encoding="utf-8")
        share_row = next(r for r in agent_shares._load_list("agent_shares_issued.json", "shares") if r["id"] == share_id)
        agent_shares._run_task_worker(r4["task"]["id"], share_row, approved_paths=[spec_file])
        st_changed = agent_shares.get_task_for_caller(token, r4["task"]["id"])
        self.assertEqual(st_changed["state"], "workspace_changed")

        # Failure mode 1: Mid-flight revocation cancels running task and discards late output
        started = threading.Event()
        release = threading.Event()

        def blocking_exec(req: dict):
            started.set()
            release.wait(5)
            return {"ok": True, "text": "should be discarded"}

        agent_shares.set_executor_override(blocking_exec)
        # Create a fresh share to test mid-flight revocation cleanly
        c2 = agent_shares.create_share("claude", "acct-xiaoli", preset="qa_only", route_url="http://127.0.0.1:8765")
        t_live = agent_shares.receive_remote_task(
            c2["share_card"]["token"],
            {"caller_account": "acct-xiaoli", "stage": "qa", "prompt": "长任务"},
            run_sync=False,
        )
        self.assertTrue(started.wait(5))
        rev = agent_shares.revoke_share(c2["share_card"]["id"])
        self.assertIn(t_live["task"]["id"], rev["cancelled_tasks"])
        release.set()
        final_live = agent_shares.get_task_for_caller(c2["share_card"]["token"], t_live["task"]["id"])
        self.assertEqual(final_live["state"], "revoked")
        self.assertNotIn("delivered", final_live)

        # Audit log recorded lifecycle events
        audit = agent_shares.list_audit(limit=50)
        events = {row["event"] for row in audit}
        self.assertTrue({"share_created", "task_received", "task_approved", "task_delivered_after_review", "share_revoked"} <= events)

        # Account logout auto-revokes remaining issued shares
        agent_shares.on_account_event("logout")
        self.assertTrue(all(s["revoked"] for s in agent_shares.list_shares()["issued"]))


if __name__ == "__main__":
    unittest.main()
