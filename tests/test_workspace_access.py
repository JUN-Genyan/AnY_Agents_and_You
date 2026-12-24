"""Batch 1A integration tests: same-account cross-device workspace access, scoping, and revocation."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import cloud_account, common, devices, network_settings, projects, web, workspace_access
from bridge import room as R


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class FakeCloudServer:
    """In-process cloud test server mirroring any_cloud_workspace + device auth semantics."""

    def __init__(self):
        self.lock = threading.RLock()
        self.accounts: dict[str, dict] = {}
        self.devices: dict[str, dict] = {}  # token -> {account, installation, label, revoked, expires_at, revoke_verified}
        self.workspace_hosts: dict[str, dict] = {}  # host_id -> record
        self.relay_hosts: dict[str, dict] = {}  # installation -> record (legacy host simulation)
        self.workspace_trust: dict[tuple[str, str], dict] = {}  # (account, installation) -> {token_hash, revoked}
        self.tickets: dict[str, dict] = {}  # ticket_hash -> record
        self.otp_codes: dict[str, str] = {}  # installation -> 6-digit code
        self.cloud_down = False
        self.session_check_calls = 0

        cloud = self

        class CloudHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code: int, payload: dict):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if cloud.cloud_down:
                    return self._send(503, {"error": "cloud_unavailable"})
                n = int(self.headers.get("Content-Length") or "0")
                data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                auth = self.headers.get("Authorization") or ""
                token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
                action = data.get("action") or ""
                with cloud.lock:
                    if action == "capabilities":
                        return self._send(200, {
                            "email": True, "device_reauth": True, "workspace_access": True,
                            "oauth": ["google"], "relay": True, "consent_version": "2026-12-relay",
                        })
                    dev = cloud.devices.get(token)
                    if not dev or dev.get("revoked") or dev.get("expires_at", 0) <= time.time():
                        return self._send(401, {"error": "signed_out"})
                    acc = dev["account"]
                    inst = dev["installation"]
                    tok_hash = _sha256(token)

                    if action == "session":
                        return self._send(200, {"account": acc, "email": cloud.accounts[acc]["email"], "display_name": cloud.accounts[acc]["name"]})

                    if action == "devices":
                        rows = [
                            {"id": d["installation"], "name": d["label"], "current": d["installation"] == inst}
                            for d in cloud.devices.values()
                            if d["account"] == acc and not d.get("revoked")
                        ]
                        return self._send(200, {"limit": 5, "devices": rows})

                    if action in ("workspace_host_register", "workspace_host_heartbeat", "workspace_host_policy"):
                        hid = str(data.get("host_id") or "")
                        if not hid.startswith("host_"):
                            return self._send(400, {"error": "invalid_request"})
                        existing = cloud.workspace_hosts.get(hid)
                        if existing and existing["account"] != acc:
                            return self._send(400, {"error": "host_bound_other_account"})
                        elif existing:
                            epoch = existing["account_epoch"] + (1 if existing["installation"] != inst else 0)
                            prev_rev = existing["policy_revision"]
                        else:
                            epoch = 1
                            prev_rev = 1
                        sharing = str(data.get("sharing_mode") or "local_only")
                        row = {
                            "host_id": hid,
                            "account": acc,
                            "installation": inst,
                            "label": str(data.get("label") or dev["label"]),
                            "sharing_mode": sharing,
                            "allow_ai": bool(data.get("allow_ai")) and sharing == "view_post",
                            "allow_create": bool(data.get("allow_create")) and sharing == "view_post",
                            "policy_revision": max(prev_rev, int(data.get("policy_revision") or 1)),
                            "account_epoch": epoch,
                            "app_version": str(data.get("app_version") or "2.8.95"),
                            "api_revision": int(data.get("api_revision") or 3),
                            "capabilities": data.get("capabilities") or {},
                            "route_url": str(data.get("route_url") or (existing["route_url"] if existing else "")),
                            "online_until": time.time() + 150,
                            "updated_at": time.time(),
                        }
                        cloud.workspace_hosts[hid] = row
                        return self._send(200, {
                            "ok": True, "host_id": hid, "account": acc,
                            "policy_revision": row["policy_revision"], "account_epoch": row["account_epoch"],
                            "sharing_mode": row["sharing_mode"], "allow_ai": row["allow_ai"],
                        })

                    if action == "workspace_host_offline":
                        hid = str(data.get("host_id") or "")
                        for row in cloud.workspace_hosts.values():
                            if row["account"] == acc and row["installation"] == inst and (not hid or row["host_id"] == hid):
                                row["online_until"] = 0
                        return self._send(200, {"ok": True})

                    if action == "workspace_hosts":
                        trust = cloud.workspace_trust.get((acc, inst))
                        trusted = bool(trust and not trust.get("revoked") and trust.get("token_hash") == tok_hash)
                        hosts = []
                        for row in cloud.workspace_hosts.values():
                            if row["account"] != acc:
                                continue
                            host_dev = next((d for d in cloud.devices.values() if d["account"] == acc and d["installation"] == row["installation"] and not d.get("revoked")), None)
                            if not host_dev:
                                continue
                            online = row["online_until"] > time.time()
                            if row["installation"] == inst:
                                st = "LOCAL"
                            elif row["sharing_mode"] == "local_only":
                                st = "SHARING_DISABLED"
                            elif not online:
                                st = "HOST_OFFLINE"
                            elif not row["route_url"]:
                                st = "RELAY_UNREACHABLE"
                            elif not trusted:
                                st = "TRUST_REQUIRED"
                            else:
                                st = "AUTHORIZED"
                            hosts.append({
                                "host_id": row["host_id"], "installation": row["installation"],
                                "label": row["label"], "current": row["installation"] == inst,
                                "sharing_mode": row["sharing_mode"], "allow_ai": row["allow_ai"],
                                "allow_create": row["allow_create"], "policy_revision": row["policy_revision"],
                                "account_epoch": row["account_epoch"], "app_version": row["app_version"],
                                "route_url": row["route_url"], "online": online, "status": st,
                            })
                        for r_inst, r_row in cloud.relay_hosts.items():
                            if r_row["account"] != acc:
                                continue
                            if any(h["installation"] == r_inst for h in hosts):
                                continue
                            hosts.append({
                                "host_id": "legacy_" + r_inst.replace("-", ""),
                                "installation": r_inst, "label": r_row["label"],
                                "current": r_inst == inst, "sharing_mode": "legacy",
                                "allow_ai": False, "allow_create": False,
                                "policy_revision": 0, "account_epoch": 0, "app_version": "",
                                "route_url": r_row["public_url"], "online": r_row["online"],
                                "status": "CLIENT_TOO_OLD" if r_row["online"] else "HOST_OFFLINE",
                            })
                        return self._send(200, {"account": acc, "trusted": trusted, "current_installation": inst, "hosts": hosts})

                    if action == "workspace_access_prepare":
                        trust = cloud.workspace_trust.get((acc, inst))
                        trusted = bool(trust and not trust.get("revoked") and trust.get("token_hash") == tok_hash)
                        return self._send(200, {"ok": True, "trusted": trusted, "installation": inst})

                    if action == "workspace_trust_send":
                        cloud.otp_codes[inst] = "123456"
                        return self._send(200, {"ok": True, "retry_after": 60})

                    if action == "workspace_trust_verify":
                        if str(data.get("code") or "") != cloud.otp_codes.get(inst):
                            return self._send(400, {"error": "invalid_code"})
                        cloud.workspace_trust[(acc, inst)] = {"token_hash": tok_hash, "revoked": False}
                        return self._send(200, {"ok": True, "trusted": True})

                    if action == "workspace_trust_approve":
                        trust = cloud.workspace_trust.get((acc, inst))
                        if not (trust and not trust.get("revoked") and trust.get("token_hash") == tok_hash):
                            return self._send(403, {"error": "TRUST_REQUIRED"})
                        target_inst = str(data.get("target_installation") or "")
                        target_tok = next((t for t, d in cloud.devices.items() if d["account"] == acc and d["installation"] == target_inst and not d.get("revoked")), "")
                        if not target_tok:
                            return self._send(403, {"error": "device_unavailable"})
                        cloud.workspace_trust[(acc, target_inst)] = {"token_hash": _sha256(target_tok), "revoked": False}
                        return self._send(200, {"ok": True, "trusted": True})

                    if action == "workspace_access_issue":
                        trust = cloud.workspace_trust.get((acc, inst))
                        if not (trust and not trust.get("revoked") and trust.get("token_hash") == tok_hash):
                            return self._send(403, {"error": "TRUST_REQUIRED"})
                        hid = str(data.get("host_id") or "")
                        row = cloud.workspace_hosts.get(hid)
                        if not row or row["account"] != acc:
                            return self._send(403, {"error": "ACCESS_REVOKED"})
                        if row["sharing_mode"] == "local_only":
                            return self._send(403, {"error": "SHARING_DISABLED"})
                        if row["online_until"] <= time.time():
                            return self._send(503, {"error": "HOST_OFFLINE"})
                        req_scope = str(data.get("scope") or row["sharing_mode"])
                        max_scope = "view_only" if (row["sharing_mode"] == "view_only" or req_scope == "view_only") else "view_post"
                        allow_ai = row["allow_ai"] and max_scope == "view_post" and bool(data.get("allow_ai"))
                        allow_create = row["allow_create"] and max_scope == "view_post"
                        ticket = "wst_" + secrets.token_hex(24)
                        cloud.tickets[_sha256(ticket)] = {
                            "account": acc, "source_installation": inst, "source_token_hash": tok_hash,
                            "source_label": dev["label"], "target_host_id": hid,
                            "max_scope": max_scope, "allow_ai": allow_ai, "allow_create": allow_create,
                            "policy_revision": row["policy_revision"], "account_epoch": row["account_epoch"],
                            "expires_at": time.time() + 60, "redeemed": False,
                        }
                        return self._send(200, {
                            "ok": True, "ticket": ticket, "host_id": hid, "route_url": row["route_url"],
                            "max_scope": max_scope, "allow_ai": allow_ai, "allow_create": allow_create,
                            "policy_revision": row["policy_revision"], "account_epoch": row["account_epoch"],
                            "expires_in": 60,
                        })

                    if action == "workspace_access_redeem":
                        hid = str(data.get("host_id") or "")
                        row = cloud.workspace_hosts.get(hid)
                        if not row or row["account"] != acc or row["installation"] != inst:
                            return self._send(403, {"error": "ACCESS_REVOKED"})
                        if row["sharing_mode"] == "local_only":
                            return self._send(403, {"error": "SHARING_DISABLED"})
                        t_hash = _sha256(str(data.get("ticket") or ""))
                        t_rec = cloud.tickets.get(t_hash)
                        if not t_rec or t_rec["redeemed"] or t_rec["expires_at"] <= time.time():
                            return self._send(403, {"error": "ACCESS_REVOKED"})
                        if (t_rec["account"] != row["account"] or t_rec["target_host_id"] != hid
                                or t_rec["policy_revision"] != row["policy_revision"]
                                or t_rec["account_epoch"] != row["account_epoch"]):
                            return self._send(403, {"error": "ACCESS_REVOKED"})
                        src_ok = any(
                            d["account"] == acc and d["installation"] == t_rec["source_installation"]
                            and _sha256(t) == t_rec["source_token_hash"] and not d.get("revoked")
                            for t, d in cloud.devices.items()
                        )
                        if not src_ok:
                            return self._send(403, {"error": "ACCOUNT_SIGNED_OUT"})
                        t_rec["redeemed"] = True
                        return self._send(200, {
                            "ok": True, "account": acc,
                            "source_installation": t_rec["source_installation"],
                            "source_label": t_rec["source_label"],
                            "max_scope": "view_only" if row["sharing_mode"] == "view_only" else t_rec["max_scope"],
                            "allow_ai": row["allow_ai"] and t_rec["allow_ai"],
                            "allow_create": row["allow_create"] and t_rec["allow_create"],
                            "policy_revision": row["policy_revision"], "account_epoch": row["account_epoch"],
                        })

                    if action == "workspace_session_check":
                        cloud.session_check_calls += 1
                        hid = str(data.get("host_id") or "")
                        src_inst = str(data.get("source_installation") or "")
                        row = cloud.workspace_hosts.get(hid)
                        if not row or row["account"] != acc or row["installation"] != inst:
                            return self._send(403, {"error": "ACCESS_REVOKED"})
                        if row["sharing_mode"] == "local_only":
                            return self._send(403, {"error": "SHARING_DISABLED"})
                        if int(data.get("policy_revision") or -1) != row["policy_revision"] or int(data.get("account_epoch") or -1) != row["account_epoch"]:
                            return self._send(403, {"error": "ACCESS_REVOKED"})
                        src_dev = next((d for d in cloud.devices.values() if d["account"] == acc and d["installation"] == src_inst and not d.get("revoked")), None)
                        if not src_dev:
                            return self._send(403, {"error": "ACCOUNT_SIGNED_OUT"})
                        return self._send(200, {
                            "ok": True, "account": acc, "source_label": src_dev["label"],
                            "sharing_mode": row["sharing_mode"], "allow_ai": row["allow_ai"],
                            "allow_create": row["allow_create"],
                            "policy_revision": row["policy_revision"], "account_epoch": row["account_epoch"],
                        })

                    if action == "logout":
                        dev["revoked"] = True
                        for row in cloud.workspace_hosts.values():
                            if row["account"] == acc and row["installation"] == inst:
                                row["online_until"] = 0
                                row["account_epoch"] += 1
                        if (acc, inst) in cloud.workspace_trust:
                            cloud.workspace_trust[(acc, inst)]["revoked"] = True
                        return self._send(200, {"ok": True})

                    return self._send(400, {"error": "channel_unavailable"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), CloudHandler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/any-cloud"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def register_device(self, account_id: str, email: str, name: str, installation: str, label: str, *, trusted: bool = False) -> str:
        with self.lock:
            self.accounts.setdefault(account_id, {"email": email, "name": name})
            token = secrets.token_hex(32)
            self.devices[token] = {
                "account": account_id, "installation": installation, "label": label,
                "revoked": False, "expires_at": time.time() + 86400,
            }
            if trusted:
                self.workspace_trust[(account_id, installation)] = {"token_hash": _sha256(token), "revoked": False}
            return token

    def revoke_device(self, account_id: str, installation: str) -> None:
        with self.lock:
            for dev in self.devices.values():
                if dev["account"] == account_id and dev["installation"] == installation:
                    dev["revoked"] = True
            if (account_id, installation) in self.workspace_trust:
                self.workspace_trust[(account_id, installation)]["revoked"] = True

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _http_call(port: int, path: str, data=None, *, headers: dict[str, str] | None = None, timeout: float = 5.0):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    hdrs = dict(headers or {})
    body = None
    if data is not None:
        hdrs["Content-Type"] = "application/json"
        body = json.dumps(data).encode("utf-8")
    try:
        conn.request("GET" if data is None else "POST", path, body, hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            parsed = {"raw": raw.decode("utf-8", "replace")}
        return resp.status, parsed
    finally:
        conn.close()


class WorkspaceAccessBatch1ATests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="any_ws_1a_")
        self.saved_env = {k: os.environ.get(k) for k in ("ANY_TEST_CLOUD_URL", "ANY_TEST_WORKSPACE_ROUTE_URL", "ANY_WORKSPACE_RECHECK_SECONDS")}
        self.saved_paths = (common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT)
        self.saved_rooms = R.rooms
        self.cloud = FakeCloudServer()
        os.environ["ANY_TEST_CLOUD_URL"] = self.cloud.url
        os.environ["ANY_WORKSPACE_RECHECK_SECONDS"] = "0.0"

        self.host_dir = os.path.join(self.tmp, "host_a")
        self.proj_dir = os.path.join(self.tmp, "proj_alpha")
        self.secret_proj_dir = os.path.join(self.tmp, "proj_secret")
        os.makedirs(self.host_dir, exist_ok=True)
        os.makedirs(self.proj_dir, exist_ok=True)
        os.makedirs(self.secret_proj_dir, exist_ok=True)

        common.LOG_DIR = self.host_dir
        common.MEET_DIR = os.path.join(self.host_dir, "meetings")
        common.ATT_BASE = self.host_dir
        common.PROJECT = self.proj_dir
        os.makedirs(common.MEET_DIR, exist_ok=True)
        R.rooms = R.Rooms()
        network_settings.save(mode="direct")

        self.server = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        os.environ["ANY_TEST_WORKSPACE_ROUTE_URL"] = f"http://127.0.0.1:{self.port}"

        # Account 1: Host A + Client B; Account 2: User C
        self.acc_a = "11111111-1111-4111-8111-111111111111"
        self.acc_c = "22222222-2222-4222-8222-222222222222"
        self.inst_a = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        self.inst_b = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        self.inst_c = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"

        self.tok_a = self.cloud.register_device(self.acc_a, "alice@example.com", "Alice", self.inst_a, "办公电脑 · Windows", trusted=True)
        self.tok_b = self.cloud.register_device(self.acc_a, "alice@example.com", "Alice", self.inst_b, "Linux 终端 B", trusted=False)
        self.tok_c = self.cloud.register_device(self.acc_c, "charlie@example.com", "Charlie", self.inst_c, "陌生设备 C", trusted=True)

        cloud_account._save({"installation": self.inst_a, "name": "办公电脑 · Windows", "token": self.tok_a, "endpoint": self.cloud.url})
        workspace_access.sync_host_registration()
        self.host_id_a = workspace_access.host_id()

        # Create projects & rooms on Host A
        self.proj_public = projects.create("AnY 项目", self.proj_dir)
        self.proj_excluded = projects.create("机密项目", self.secret_proj_dir)
        self.room_public = R.rooms.create("项目复盘", "", self.proj_dir, project=self.proj_public["id"], participants=[])
        self.room_public.add_message("你", "第一条历史消息")
        self.room_public.add_message("你", "第二条历史消息")
        self.room_standalone = R.rooms.create("独立会话讨论", "", self.proj_dir, project="", standalone=True, participants=[])
        self.room_private = R.rooms.create("私人财务笔记", "", self.proj_dir, project=self.proj_public["id"], participants=[])
        self.room_excluded_proj = R.rooms.create("机密会议", "", self.secret_proj_dir, project=self.proj_excluded["id"], participants=[])
        R.set_last(self.room_standalone.id)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.cloud.close()
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT = self.saved_paths
        R.rooms = self.saved_rooms
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cloud_post(self, token: str, action: str, data: dict | None = None):
        parsed = urlsplit(self.cloud.url)
        conn = http.client.HTTPConnection(parsed.hostname or "127.0.0.1", parsed.port or 80, timeout=5)
        payload = dict(data or {}, action=action)
        try:
            conn.request("POST", parsed.path, json.dumps(payload).encode("utf-8"), {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            })
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def _issue_and_redeem(self, client_token: str, *, scope: str = "view_post", allow_ai: bool = False):
        st, issued = self._cloud_post(client_token, "workspace_access_issue", {
            "host_id": self.host_id_a, "scope": scope, "allow_ai": allow_ai,
        })
        if st != 200:
            return st, issued
        st2, sess = _http_call(self.port, "/api/workspace/session", {"ticket": issued["ticket"]})
        return st2, sess

    def test_default_local_only_and_trust_gating_and_catalog_pruning(self):
        # 1. Default sharing_mode is local_only: B cannot access even after trusting
        st, hosts = self._cloud_post(self.tok_b, "workspace_hosts")
        self.assertEqual(st, 200)
        self.assertFalse(hosts["trusted"])
        host_a = next(h for h in hosts["hosts"] if h["host_id"] == self.host_id_a)
        self.assertEqual(host_a["status"], "SHARING_DISABLED")

        # 2. Enable sharing on Host A with private room & excluded project
        st, pol = _http_call(self.port, "/api/workspace/policy", {
            "sharing_mode": "view_post",
            "allow_ai": False,
            "private_rooms": [self.room_private.id],
            "excluded_projects": [self.proj_excluded["id"]],
        }, headers={"X-RT-Token": web.RT_TOKEN})
        self.assertEqual(st, 200)
        self.assertEqual(pol["sharing_mode"], "view_post")

        # 3. Untrusted B sees TRUST_REQUIRED and cannot issue ticket
        st, hosts = self._cloud_post(self.tok_b, "workspace_hosts")
        host_a = next(h for h in hosts["hosts"] if h["host_id"] == self.host_id_a)
        self.assertEqual(host_a["status"], "TRUST_REQUIRED")
        st, denied = self._cloud_post(self.tok_b, "workspace_access_issue", {"host_id": self.host_id_a})
        self.assertEqual(st, 403)
        self.assertEqual(denied["error"], "TRUST_REQUIRED")

        # 4. B verifies via email OTP (dedicated workspace trust, separate from revoke reauth)
        self.assertEqual(self._cloud_post(self.tok_b, "workspace_trust_send")[0], 200)
        self.assertEqual(self._cloud_post(self.tok_b, "workspace_trust_verify", {"code": "000000"})[0], 400)
        self.assertEqual(self._cloud_post(self.tok_b, "workspace_trust_verify", {"code": "123456"})[0], 200)

        # 5. B issues single-use ticket and redeems; replay MUST fail
        st, issued = self._cloud_post(self.tok_b, "workspace_access_issue", {"host_id": self.host_id_a})
        self.assertEqual(st, 200)
        st1, sess = _http_call(self.port, "/api/workspace/session", {"ticket": issued["ticket"]})
        self.assertEqual(st1, 200)
        ws_tok = sess["token"]
        self.assertTrue(ws_tok.startswith("ws_"))
        st_replay, replay_err = _http_call(self.port, "/api/workspace/session", {"ticket": issued["ticket"]})
        self.assertEqual(st_replay, 403)
        self.assertEqual(replay_err["error_code"], "ACCESS_REVOKED")

        # 6. Catalog strictly hides private rooms, excluded projects, counts, and workdir paths
        st, cat = _http_call(self.port, "/api/workspace/rooms?limit=1", headers={"Authorization": f"Bearer {ws_tok}"})
        self.assertEqual(st, 200)
        self.assertEqual(len(cat["rooms"]), 1)
        self.assertTrue(cat["next_cursor"])
        st2, cat2 = _http_call(self.port, f"/api/workspace/rooms?cursor={cat['next_cursor']}&limit=10", headers={"Authorization": f"Bearer {ws_tok}"})
        self.assertEqual(st2, 200)
        all_rooms = cat["rooms"] + cat2["rooms"]
        ids = {r["room_id"] for r in all_rooms}
        self.assertEqual(ids, {self.room_public.id, self.room_standalone.id})
        serialized = json.dumps(cat) + json.dumps(cat2)
        self.assertNotIn("私人财务笔记", serialized)
        self.assertNotIn("机密项目", serialized)
        self.assertNotIn("机密会议", serialized)
        self.assertNotIn(self.proj_dir, serialized)
        self.assertNotIn("workdir", serialized)

        # 7. Direct access to private/excluded room is denied
        st_priv, priv_err = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_private.id)}/messages", headers={"Authorization": f"Bearer {ws_tok}"})
        self.assertEqual(st_priv, 403)
        self.assertEqual(priv_err["error_code"], "ROOM_FORBIDDEN")

        # 8. ws_ token CANNOT access legacy admin routes
        for legacy_path in ("/api/rooms", f"/api/r/{quote(self.room_public.id)}/state", "/api/devices"):
            st_l, body_l = _http_call(self.port, legacy_path, headers={"X-RT-Token": ws_tok})
            self.assertEqual(st_l, 403)
            self.assertEqual(body_l.get("error_code"), "ROOM_FORBIDDEN")

        # 9. Different account C cannot issue ticket or hijack Host A via rebind=true (CWE-639)
        st_c, err_c = self._cloud_post(self.tok_c, "workspace_access_issue", {"host_id": self.host_id_a})
        self.assertEqual(st_c, 403)
        self.assertEqual(err_c["error"], "ACCESS_REVOKED")
        st_hijack, err_hijack = self._cloud_post(
            self.tok_c, "workspace_host_register",
            {"host_id": self.host_id_a, "sharing_mode": "view_post", "rebind": True},
        )
        self.assertEqual(st_hijack, 400, err_hijack)
        self.assertEqual(err_hijack.get("error"), "host_bound_other_account")
        self.assertEqual(self.cloud.workspace_hosts[self.host_id_a]["account"], self.acc_a)

    def test_messages_pagination_dedup_source_device_and_ai_isolation(self):
        # Trust B via A (already trusted peer)
        self.assertEqual(self._cloud_post(self.tok_a, "workspace_trust_approve", {"target_installation": self.inst_b})[0], 200)
        _http_call(self.port, "/api/workspace/policy", {"sharing_mode": "view_post", "allow_ai": False}, headers={"X-RT-Token": web.RT_TOKEN})
        st, sess = self._issue_and_redeem(self.tok_b)
        self.assertEqual(st, 200)
        ws_tok = sess["token"]
        ws_hdr = {"Authorization": f"Bearer {ws_tok}"}

        # Backward pagination
        st, page1 = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/messages?limit=1", headers=ws_hdr)
        self.assertEqual(st, 200)
        self.assertEqual(len(page1["messages"]), 1)
        self.assertEqual(page1["messages"][0]["text"], "第二条历史消息")
        self.assertTrue(page1["has_more"])
        st, page0 = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/messages?before={page1['next_before']}&limit=1", headers=ws_hdr)
        self.assertEqual(page0["messages"][0]["text"], "第一条历史消息")
        self.assertFalse(page0["has_more"])

        # Send human message with request_id dedup; A sees same message with source_device, NO guest duplicate, last_room untouched
        req_id = "req-cross-001"
        st1, sent1 = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/send",
                                {"text": "来自 Linux B 的消息 MARK-02", "request_id": req_id}, headers=ws_hdr)
        self.assertEqual(st1, 200)
        st2, sent2 = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/send",
                                {"text": "来自 Linux B 的消息 MARK-02", "request_id": req_id}, headers=ws_hdr)
        self.assertEqual(st2, 200)
        self.assertEqual(sent1["id"], sent2["id"])
        msgs = self.room_public.messages
        matches = [m for m in msgs if "MARK-02" in m.get("text", "")]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["speaker"], "你")
        self.assertEqual(matches[0]["source_device"]["id"], self.inst_b)
        self.assertEqual(matches[0]["source_device"]["label"], "Linux 终端 B")
        self.assertEqual(self.room_public.ais, [])  # No guest duplicate created!
        self.assertEqual(R.last_room(), self.room_standalone.id)  # Host last_room preserved!

        # Attempting trigger_ai without grant is rejected cleanly
        st_ai, err_ai = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/send",
                                   {"text": "@claude 帮我看一下", "trigger_ai": True}, headers=ws_hdr)
        self.assertEqual(st_ai, 403)
        self.assertEqual(err_ai["error_code"], "AI_GRANT_REQUIRED")

        # Host replies in original room; B receives incremental message via since=
        self.room_public.add_message("你", "主机 A 的回复 REPLY-02")
        st_inc, inc = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/messages?since={sent1['next']}", headers=ws_hdr)
        self.assertEqual(st_inc, 200)
        self.assertTrue(any("REPLY-02" in m["text"] for m in inc["messages"]))

    def test_view_only_and_revocation_and_sse_disconnect_and_legacy_revoked_message(self):
        self.assertEqual(self._cloud_post(self.tok_a, "workspace_trust_approve", {"target_installation": self.inst_b})[0], 200)
        _http_call(self.port, "/api/workspace/policy", {"sharing_mode": "view_only"}, headers={"X-RT-Token": web.RT_TOKEN})
        st, sess = self._issue_and_redeem(self.tok_b)
        self.assertEqual(st, 200)
        self.assertEqual(sess["scope"], "view_only")
        ws_hdr = {"Authorization": f"Bearer {sess['token']}"}

        # view_only rejects send & room creation
        st_s, err_s = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/send", {"text": "blocked"}, headers=ws_hdr)
        self.assertEqual(st_s, 403)
        self.assertEqual(err_s["error_code"], "ROOM_FORBIDDEN")

        # Open real SSE stream on workspace room, then disable sharing -> SSE MUST close immediately!
        sse_sock = socket.create_connection(("127.0.0.1", self.port), timeout=3.0)
        try:
            req = (
                f"GET /api/workspace/rooms/{quote(self.room_public.id)}/events HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Authorization: Bearer {sess['token']}\r\n"
                "\r\n"
            ).encode("utf-8")
            sse_sock.sendall(req)
            head = sse_sock.recv(4096)
            self.assertIn(b"200 OK", head)
            self.assertIn(b"text/event-stream", head)

            # Disable sharing on Host A -> active SSE must drop immediately
            t0 = time.monotonic()
            _http_call(self.port, "/api/workspace/policy", {"sharing_mode": "local_only"}, headers={"X-RT-Token": web.RT_TOKEN})
            sse_sock.settimeout(2.5)
            eof = False
            while time.monotonic() - t0 < 2.5:
                chunk = sse_sock.recv(4096)
                if not chunk:
                    eof = True
                    break
            self.assertTrue(eof, "SSE stream should close immediately when sharing is disabled")
            self.assertLess(time.monotonic() - t0, 2.0)
        finally:
            sse_sock.close()

        # Re-enable view_post, get fresh session, then revoke B in cloud -> next write fails with ACCOUNT_SIGNED_OUT
        _http_call(self.port, "/api/workspace/policy", {"sharing_mode": "view_post"}, headers={"X-RT-Token": web.RT_TOKEN})
        st, sess2 = self._issue_and_redeem(self.tok_b)
        self.assertEqual(st, 200)
        self.cloud.revoke_device(self.acc_a, self.inst_b)
        st_rev, err_rev = _http_call(self.port, f"/api/workspace/rooms/{quote(self.room_public.id)}/send",
                                     {"text": "after cloud signout"}, headers={"Authorization": f"Bearer {sess2['token']}"})
        self.assertEqual(st_rev, 401)
        self.assertEqual(err_rev["error_code"], "ACCOUNT_SIGNED_OUT")

        # Recovery freeze immediately blocks workspace access
        tok_b2 = self.cloud.register_device(self.acc_a, "alice@example.com", "Alice", self.inst_b, "Linux B2", trusted=True)
        st, sess3 = self._issue_and_redeem(tok_b2)
        self.assertEqual(st, 200)
        devices.set_dispatch_frozen(True)
        st_frz, err_frz = _http_call(self.port, "/api/workspace/rooms", headers={"Authorization": f"Bearer {sess3['token']}"})
        self.assertEqual(st_frz, 403)
        self.assertEqual(err_frz["error_code"], "HOST_FROZEN")

        # Legacy revoked dev_ token returns ACCESS_REVOKED message, NOT /api/post or /mcp
        devices.set_dispatch_frozen(False)
        issued_dev = devices.create_link("旧设备")
        devices.revoke(issued_dev["device"]["id"])
        st_d, err_d = _http_call(self.port, "/api/rooms", headers={"X-RT-Token": issued_dev["token"]})
        self.assertEqual(st_d, 403)
        self.assertEqual(err_d.get("error_code"), "ACCESS_REVOKED")
        self.assertNotIn("/api/post", err_d.get("error", ""))
        self.assertNotIn("/mcp", err_d.get("error", ""))

    def test_resolve_route_url_for_all_network_modes(self):
        from unittest.mock import patch
        from bridge import cloud_relay, network_settings

        prev_env = os.environ.pop("ANY_TEST_WORKSPACE_ROUTE_URL", None)
        try:
            with patch.object(cloud_relay, "public_url", return_value=""):
                # local_only never exposes any route_url
                network_settings.save(mode="local_only")
                workspace_access.set_direct_https_resolver(lambda: "https://win.tail.ts.net")
                self.assertEqual(workspace_access._resolve_route_url(), "")

                # custom_domain uses custom_base_url (regression for old "custom" typo)
                network_settings.save(mode="custom_domain", custom_base_url="https://any.example.com/")
                self.assertEqual(workspace_access._resolve_route_url(), "https://any.example.com")

                # direct mode reports HTTPS resolver URL (e.g. Tailscale Serve), ignores plain HTTP
                network_settings.save(mode="direct")
                workspace_access.set_direct_https_resolver(lambda: "https://win.tail.ts.net/")
                self.assertEqual(workspace_access._resolve_route_url(), "https://win.tail.ts.net")
                workspace_access.set_direct_https_resolver(lambda: "http://192.168.1.5:8766")
                self.assertEqual(workspace_access._resolve_route_url(), "")

            # cloud_relay public_url takes priority when active
            network_settings.save(mode="cloud_relay")
            with patch.object(cloud_relay, "public_url", return_value="https://relay.example.sslip.io/"):
                self.assertEqual(workspace_access._resolve_route_url(), "https://relay.example.sslip.io")
        finally:
            workspace_access.set_direct_https_resolver(None)
            network_settings.save(mode="direct")
            if prev_env is not None:
                os.environ["ANY_TEST_WORKSPACE_ROUTE_URL"] = prev_env


if __name__ == "__main__":
    unittest.main()
