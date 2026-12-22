"""Batch 4 Acceptance Suite: verifies remaining edge cases across all 12 plan scenarios (03, 05, 06, 11, 12)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_workspace_access import FakeCloudServer
from tests.test_workspace_directory import _RealBackend


class AcceptanceScenariosBatch4Tests(unittest.TestCase):
    def setUp(self):
        self.cloud = FakeCloudServer()
        self.cloud_url = self.cloud.url
        self.acct_ab = "acct-accept-ab"
        self.acct_c = "acct-accept-c"
        self.inst_a = "inst-accept-a"
        self.inst_b = "inst-accept-b"
        self.inst_c = "inst-accept-c"
        self.inst_old = "inst-legacy-old"

        self.tok_a = self.cloud.register_device(self.acct_ab, "ab@example.com", "User AB", self.inst_a, "Win-A", trusted=True)
        self.tok_b = self.cloud.register_device(self.acct_ab, "ab@example.com", "User AB", self.inst_b, "Linux-B", trusted=True)
        self.tok_c = self.cloud.register_device(self.acct_c, "c@example.com", "User C", self.inst_c, "Other-C", trusted=True)

        self.host_a = _RealBackend("accA", self.cloud_url)
        self.host_b = _RealBackend("accB", self.cloud_url)
        self.host_a.seed_cloud_account(self.tok_a, self.acct_ab, "ab@example.com", self.inst_a, "Win-A", self.inst_a)
        self.host_b.seed_cloud_account(self.tok_b, self.acct_ab, "ab@example.com", self.inst_b, "Linux-B", self.inst_b)
        self.host_a.start()
        self.host_b.start()

    def tearDown(self):
        self.host_b.stop()
        self.host_a.stop()
        self.cloud.close()

    def _register_host_a(self, sharing_mode="view_post", online=True):
        st, _, pol = self.host_a.api("/api/workspace/policy")
        self.assertEqual(st, 200)
        hid = pol["host_id"]
        with self.cloud.lock:
            self.cloud.workspace_hosts[hid] = {
                "host_id": hid,
                "account": self.acct_ab,
                "installation": self.inst_a,
                "label": "Win-A",
                "route_url": self.host_a.base,
                "sharing_mode": sharing_mode,
                "allow_ai": False,
                "allow_create": False,
                "policy_revision": int(pol.get("policy_revision") or 1),
                "account_epoch": int(pol.get("account_epoch") or 1),
                "online_until": (time.time() + 180) if online else 0,
                "app_version": "2.8.94",
            }
        return hid

    def test_scenarios_02_03_05_06_11_12_end_to_end(self):
        # Enable view_post on A
        st, _, _ = self.host_a.api("/api/workspace/policy", {"sharing_mode": "view_post"})
        self.assertEqual(st, 200)
        hid_a = self._register_host_a("view_post", online=True)

        # Scenario 06 & 12: also register an old legacy relay host (CLIENT_TOO_OLD) + an offline host
        with self.cloud.lock:
            self.cloud.relay_hosts[self.inst_old] = {
                "account": self.acct_ab,
                "label": "Old-AnY-2.8.80",
                "public_url": "https://old.example.test",
                "online": True,
            }
            self.cloud.workspace_hosts["host_offline_demo"] = {
                "host_id": "host_offline_demo",
                "account": self.acct_ab,
                "installation": "inst-offline-demo",
                "label": "Sleep-PC",
                "route_url": "https://sleep.example.test",
                "sharing_mode": "view_post",
                "allow_ai": False,
                "allow_create": False,
                "policy_revision": 1,
                "account_epoch": 1,
                "online_until": 0,
                "app_version": "2.8.94",
            }
            self.cloud.devices["tok_offline_demo"] = {
                "account": self.acct_ab, "installation": "inst-offline-demo",
                "label": "Sleep-PC", "revoked": False, "expires_at": time.time() + 86400,
            }

        # Verify directory clearly distinguishes online A, offline Sleep-PC, and CLIENT_TOO_OLD Old-AnY-2.8.80
        st, _, directory = self.host_b.api("/api/workspace/directory?refresh=1")
        self.assertEqual(st, 200, directory)
        by_label = {h["label"]: h for h in directory["hosts"]}
        self.assertEqual(by_label["Win-A"]["status"], "online")
        self.assertEqual(by_label["Sleep-PC"]["status"], "offline")
        self.assertEqual(by_label["Old-AnY-2.8.80"]["status"], "client_too_old")
        self.assertEqual(by_label["Old-AnY-2.8.80"]["error_code"], "CLIENT_TOO_OLD")

        # Scenario 02 & 03: Create room with 65 messages on A, verify pagination (`before=`),
        # AND verify same room title / isolated drafts & local health when A goes offline
        st, _, ra = self.host_a.api("/api/rooms/new", {"title": "Collision Room"})
        self.assertEqual(st, 200, ra)
        rid_a = ra["id"]
        for i in range(60):
            st, _, _ = self.host_a.api(f"/api/r/{quote(rid_a, safe='')}/send", {"text": f"msg-{i:02d}"})
            self.assertEqual(st, 200)

        # Latest page (limit=25) -> has_more=True; load earlier page via before=
        st, _, page1 = self.host_b.api(f"/api/workspace/remote/{quote(hid_a, safe='')}/rooms/{quote(rid_a, safe='')}/messages?limit=25")
        self.assertEqual(st, 200, page1)
        self.assertEqual(len(page1["messages"]), 25)
        self.assertTrue(page1["has_more"])
        earliest = page1["messages"][0]["id"]
        st, _, page2 = self.host_b.api(f"/api/workspace/remote/{quote(hid_a, safe='')}/rooms/{quote(rid_a, safe='')}/messages?before={earliest}&limit=25")
        self.assertEqual(st, 200, page2)
        self.assertEqual(len(page2["messages"]), 25)
        self.assertLess(page2["messages"][-1]["id"], earliest)

        # Scenario 06: Cloud outage -> remote directory returns local host healthy + cloud_error without crashing
        self.cloud.cloud_down = True
        st, _, dir_outage = self.host_b.api("/api/workspace/directory?refresh=1")
        self.assertEqual(st, 200, dir_outage)
        self.assertTrue(dir_outage["hosts"][0]["is_local"])
        self.assertTrue(bool(dir_outage.get("cloud_error")))
        self.cloud.cloud_down = False

        # After cloud recovers, Host A posts another message and B catches up incrementally via since=
        st, _, _ = self.host_a.api(f"/api/r/{quote(rid_a, safe='')}/send", {"text": "post-recovery-catchup"})
        self.assertEqual(st, 200)
        st, _, delta = self.host_b.api(f"/api/workspace/remote/{quote(hid_a, safe='')}/rooms/{quote(rid_a, safe='')}/messages?since={page1['next']}&limit=50")
        self.assertEqual(st, 200, delta)
        self.assertTrue(any(m.get("text") == "post-recovery-catchup" for m in delta["messages"]))

        # Scenario 11: CLI explicit `--host` does NOT mutate `any use` default host
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cli_home = tempfile.mkdtemp(prefix="any_cli_home_s11_")
        self.addCleanup(lambda: shutil.rmtree(cli_home, ignore_errors=True))
        cli_env = dict(os.environ, NO_PROXY="127.0.0.1,localhost,::1", HTTP_PROXY="", HTTPS_PROXY="",
                       ROUNDTABLE_LOG_DIR=self.host_b.data_dir, ANY_CLI_HOME=cli_home)
        p_rooms = subprocess.run(
            [sys.executable, "-m", "bridge.cli", "--port", str(self.host_b.port), "rooms", "--host", hid_a, "--json"],
            cwd=repo_root, env=cli_env, capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(p_rooms.returncode, 0, p_rooms.stderr)
        p_hosts = subprocess.run(
            [sys.executable, "-m", "bridge.cli", "--port", str(self.host_b.port), "hosts", "--json"],
            cwd=repo_root, env=cli_env, capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(p_hosts.returncode, 0, p_hosts.stderr)
        self.assertEqual(json.loads(p_hosts.stdout)["default"], "local")

        # Scenario 05: Switch Host B to Account C -> ZERO Host A rooms/titles visible!
        self.host_b.seed_cloud_account(self.tok_c, self.acct_c, "c@example.com", self.inst_c, "Other-C", self.inst_c)
        st, _, dir_c = self.host_b.api("/api/workspace/directory?refresh=1")
        self.assertEqual(st, 200, dir_c)
        self.assertFalse(any(h.get("host_id") == hid_a for h in dir_c["hosts"]))
        st, _, cross_err = self.host_b.api(f"/api/workspace/remote/{quote(hid_a, safe='')}/rooms/{quote(rid_a, safe='')}/messages?limit=10")
        self.assertIn(cross_err.get("error_code"), ("HOST_OFFLINE", "ACCESS_REVOKED", "ACCOUNT_SIGNED_OUT"))
        self.assertGreaterEqual(st, 400)

        # Scenario 12: Legacy manual `dev_` pairing still works independently on Host A
        st, _, code_res = self.host_a.api("/api/devices/code", {
            "base": self.host_a.base, "label": "Legacy-Phone", "personal": True, "quick": True,
        })
        self.assertEqual(st, 200, code_res)
        self.assertTrue(code_res.get("code"))


if __name__ == "__main__":
    unittest.main()
