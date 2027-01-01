"""Batch 1B integration tests: real dual-backend cross-device directory, proxy, CLI & host daemon."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from http.cookies import SimpleCookie
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_workspace_access import FakeCloudServer


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _loopback_req(url: str, *, method: str = "GET", data: dict | None = None, headers: dict | None = None, timeout: float = 10.0):
    hdrs = dict(headers or {})
    body = None
    if data is not None:
        hdrs["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body, headers=hdrs, method=method)
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, dict(resp.headers.items()), json.loads(raw.decode("utf-8")) if raw else {}
    except HTTPError as err:
        raw = err.read()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {"raw": raw.decode("utf-8", errors="replace")}
        return err.code, dict(err.headers.items()), payload


class _RealBackend:
    """Isolated real AnY backend subprocess with its own LOG_DIR and port."""

    def __init__(self, name: str, cloud_url: str):
        self.name = name
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.data_dir = tempfile.mkdtemp(prefix=f"any_b1b_{name}_")
        self.cloud_url = cloud_url
        self.proc: subprocess.Popen | None = None
        self.owner_token = ""

    def seed_cloud_account(self, cloud_token: str, account_id: str, email: str, device_id: str, device_name: str, installation_id: str):
        path = os.path.join(self.data_dir, "cloud-account.json")
        os.makedirs(self.data_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "endpoint": self.cloud_url,
                "token": cloud_token,
                "account_id": account_id,
                "email": email,
                "label": email,
                "device_id": device_id,
                "name": device_name,
                "device_name": device_name,
                "installation": installation_id,
                "installation_id": installation_id,
                "consent_version": "2026-12-relay",
            }, fh)

    def start(self):
        env = dict(os.environ)
        env["ROUNDTABLE_PORT"] = str(self.port)
        env["ROUNDTABLE_LOG_DIR"] = self.data_dir
        env["ROUNDTABLE_NO_BROWSER"] = "1"
        env["ROUNDTABLE_NO_PRESETS"] = "1"
        env["ROUNDTABLE_OWNER_LIFECYCLE"] = "0"
        env["ANY_TEST_CLOUD_URL"] = self.cloud_url
        env["ANY_TEST_ALLOW_HTTP_HOST"] = "1"
        env["NO_PROXY"] = "127.0.0.1,localhost,::1"
        env["HTTP_PROXY"] = ""
        env["HTTPS_PROXY"] = ""
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.log_path = os.path.join(self.data_dir, "server.log")
        self._log_fh = open(self.log_path, "wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "bridge.cli", "--port", str(self.port), "serve"],
            cwd=repo_root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log_fh,
            stderr=self._log_fh,
        )
        deadline = time.time() + 18.0
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self._log_fh.close()
                log = open(self.log_path, "r", encoding="utf-8", errors="replace").read()
                raise RuntimeError(f"Backend {self.name} exited early ({self.proc.returncode}):\n{log}")
            try:
                req = Request(self.base + "/", method="GET")
                opener = build_opener(ProxyHandler({}))
                with opener.open(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        cookie = SimpleCookie()
                        cookie.load(resp.headers.get("Set-Cookie", ""))
                        if "rt_owner" in cookie:
                            self.owner_token = cookie["rt_owner"].value
                            return
            except Exception:  # Expected: server still booting
                time.sleep(0.2)
        raise TimeoutError(f"Backend {self.name} did not become ready on {self.base}")

    def api(self, path: str, data: dict | None = None):
        return _loopback_req(
            self.base + path,
            method="POST" if data is not None else "GET",
            data=data,
            headers={"X-RT-Token": self.owner_token},
            timeout=15.0,
        )

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if hasattr(self, "_log_fh") and not self._log_fh.closed:
            self._log_fh.close()
        shutil.rmtree(self.data_dir, ignore_errors=True)


class WorkspaceDirectoryBatch1BTests(unittest.TestCase):
    def setUp(self):
        self.cloud = FakeCloudServer()
        self.cloud_url = self.cloud.url

        self.acct = "acct-dual-1"
        self.email = "dual@example.com"
        self.inst_a = "inst-host-a"
        self.inst_b = "inst-host-b"
        self.tok_a = self.cloud.register_device(self.acct, self.email, "User Dual", self.inst_a, "Desktop-A", trusted=True)
        self.tok_b = self.cloud.register_device(self.acct, self.email, "User Dual", self.inst_b, "Laptop-B", trusted=False)

        self.host_a = _RealBackend("hostA", self.cloud_url)
        self.host_b = _RealBackend("hostB", self.cloud_url)
        self.host_a.seed_cloud_account(self.tok_a, self.acct, self.email, self.inst_a, "Desktop-A", self.inst_a)
        self.host_b.seed_cloud_account(self.tok_b, self.acct, self.email, self.inst_b, "Laptop-B", self.inst_b)
        self.host_a.start()
        self.host_b.start()

    def tearDown(self):
        self.host_b.stop()
        self.host_a.stop()
        self.cloud.close()

    def _register_host_a_in_cloud(self, sharing_mode: str = "local_only", allow_ai: bool = False):
        st, _, pol = self.host_a.api("/api/workspace/policy")
        self.assertEqual(st, 200)
        host_a_id = pol["host_id"]
        with self.cloud.lock:
            self.cloud.workspace_hosts[host_a_id] = {
                "host_id": host_a_id,
                "account": self.acct,
                "installation": self.inst_a,
                "label": "Desktop-A",
                "route_url": self.host_a.base,
                "sharing_mode": sharing_mode,
                "allow_ai": allow_ai,
                "allow_create": bool(pol.get("allow_create")),
                "policy_revision": int(pol.get("policy_revision") or 1),
                "account_epoch": int(pol.get("account_epoch") or 1),
                "online_until": time.time() + 180,
                "app_version": "2.8.94",
            }
        return host_a_id

    def test_real_dual_backend_discovery_trust_read_send_dedup_and_revoke(self):
        # 1. Create a public project + room and a private room on Host A
        proj_dir = tempfile.mkdtemp(prefix="any_proj_a_")
        self.addCleanup(lambda: shutil.rmtree(proj_dir, ignore_errors=True))
        st, _, proj = self.host_a.api("/api/projects/new", {"name": "AlphaProj", "workdir": proj_dir})
        self.assertEqual(st, 200, proj)
        proj_id = (proj.get("project") or proj).get("id")
        self.assertTrue(proj_id, proj)
        st, _, pub_room = self.host_a.api("/api/rooms/new", {"title": "Alpha Main Room", "project": proj_id})
        self.assertEqual(st, 200, pub_room)
        st, _, priv_room = self.host_a.api("/api/rooms/new", {"title": "Secret Diary", "project": proj_id})
        self.assertEqual(st, 200, priv_room)
        st, _, _ = self.host_a.api(f"/api/workspace/rooms/{quote(priv_room['id'], safe='')}/private", {"private": True})
        self.assertEqual(st, 200)
        # Seed a message on Host A
        st, _, _ = self.host_a.api(f"/api/r/{quote(pub_room['id'], safe='')}/send", {"text": "Host A initial note"})
        self.assertEqual(st, 200)

        # 2. Register Host A with default local_only -> Host B sees sharing_disabled and ZERO rooms
        host_a_id = self._register_host_a_in_cloud("local_only")
        st, _, directory = self.host_b.api("/api/workspace/directory?refresh=1")
        self.assertEqual(st, 200, directory)
        self.assertTrue(directory["hosts"][0]["is_local"])
        remote_a = next((h for h in directory["hosts"] if h["host_id"] == host_a_id), None)
        self.assertIsNotNone(remote_a)
        self.assertEqual(remote_a["status"], "sharing_disabled")
        self.assertEqual(remote_a["rooms"], [])

        # 3. Host A enables view_post -> Host B sees trust_required (not yet trusted)
        st, _, _ = self.host_a.api("/api/workspace/policy", {"sharing_mode": "view_post", "allow_ai": False})
        self.assertEqual(st, 200)
        self._register_host_a_in_cloud("view_post", allow_ai=False)
        st, _, directory = self.host_b.api("/api/workspace/directory?refresh=1")
        self.assertEqual(st, 200)
        remote_a = next(h for h in directory["hosts"] if h["host_id"] == host_a_id)
        self.assertEqual(remote_a["status"], "trust_required")
        self.assertEqual(remote_a["rooms"], [])

        # 4. Host B completes in-place trust verification via local proxy -> Host B immediately sees Alpha Main Room (and NOT Secret Diary)
        st, _, send_res = self.host_b.api("/api/workspace/trust/send", {"host_id": host_a_id})
        self.assertEqual(st, 200, send_res)
        code = self.cloud.otp_codes[self.inst_b]
        st, _, ver_res = self.host_b.api("/api/workspace/trust/verify", {"host_id": host_a_id, "code": code})
        self.assertEqual(st, 200, ver_res)
        for query, deferred in [("summary=1", True), ("summary=1&host=other", True),
                                ("summary=1&host=" + quote(host_a_id, safe=""), False)]:
            st, _, directory = self.host_b.api("/api/workspace/directory?" + query)
            self.assertEqual(st, 200)
            item = next(h for h in directory["hosts"] if h["host_id"] == host_a_id)
            self.assertEqual(bool(item.get("deferred")), deferred)
            self.assertEqual([r["id"] for r in item["rooms"]], [] if deferred else [pub_room["id"]])

        st, _, directory = self.host_b.api("/api/workspace/directory?refresh=1")
        self.assertEqual(st, 200, directory)
        remote_a = next(h for h in directory["hosts"] if h["host_id"] == host_a_id)
        self.assertEqual(remote_a["status"], "online", remote_a)
        room_ids = [r["id"] for r in remote_a["rooms"]]
        self.assertIn(pub_room["id"], room_ids)
        self.assertNotIn(priv_room["id"], room_ids)

        # 5. Host B reads Host A's room messages and posts a human message with dedup
        st, _, msgs = self.host_b.api(f"/api/workspace/remote/{quote(host_a_id, safe='')}/rooms/{quote(pub_room['id'], safe='')}/messages?limit=50")
        self.assertEqual(st, 200, msgs)
        self.assertTrue(any("Host A initial note" in (m.get("text") or "") for m in msgs["messages"]))

        remote = f"/api/workspace/remote/{quote(host_a_id, safe='')}/rooms/{quote(pub_room['id'], safe='')}"
        self.assertEqual(msgs["account_scope"], directory["account_scope"])
        self.assertNotIn(self.email, msgs["account_scope"])
        self.assertNotEqual(msgs["account_scope"], self.inst_b)
        for fields, expected in [
            ({"account_scope": "different-session"}, 403),
            ({"expected_mode": "work" if msgs["mode"] == "discuss" else "discuss"}, 409),
            ({"preview_rev": msgs["preview_rev"] + 1}, 409),
        ]:
            status, _, _ = self.host_b.api(remote + "/send", {"text": "do not deliver", **fields})
            self.assertEqual(status, expected)
        for fields in ({"expected_room": priv_room["id"]}, {"expected_room": pub_room["id"], "targets": ["not-a-member"]}):
            status, _, _ = self.host_a.api(f"/api/r/{quote(pub_room['id'], safe='')}/send",
                                           {"text": "do not deliver", **fields})
            self.assertEqual(status, 409)

        req_id = "dual-dedup-001"
        st1, _, sent1 = self.host_b.api(
            f"/api/workspace/remote/{quote(host_a_id, safe='')}/rooms/{quote(pub_room['id'], safe='')}/send",
            {"text": "Hello from Laptop B", "request_id": req_id, "ui_lang": "en"},
        )
        self.assertEqual(st1, 200, sent1)
        self.assertEqual(sent1["message"]["speaker"], "你")
        self.assertEqual(sent1["message"]["source_device"]["label"], "Laptop-B")

        st2, _, sent2 = self.host_b.api(
            f"/api/workspace/remote/{quote(host_a_id, safe='')}/rooms/{quote(pub_room['id'], safe='')}/send",
            {"text": "Hello from Laptop B", "request_id": req_id},
        )
        self.assertEqual(st2, 200, sent2)
        self.assertTrue(sent2.get("deduplicated"))
        self.assertEqual(sent2["message"]["id"], sent1["message"]["id"])

        status, _, batch = self.host_b.api(remote + "/messages?since=0&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(batch["next"], 1)
        self.assertTrue(batch["has_more"])
        status, _, rest = self.host_b.api(remote + "/messages?since=1")
        self.assertEqual(status, 200)
        self.assertNotIn("do not deliver", [m["text"] for m in batch["messages"] + rest["messages"]])
        self.assertIn(sent1["message"]["id"], [m["id"] for m in rest["messages"]])

        # Verify Host A really received the message once and created zero guest contacts
        st, _, host_a_msgs = self.host_a.api(f"/api/r/{quote(pub_room['id'], safe='')}/messages?since=0")
        self.assertEqual(st, 200)
        b_msgs = [m for m in host_a_msgs["messages"] if m.get("text") == "Hello from Laptop B"]
        self.assertEqual(len(b_msgs), 1)
        self.assertEqual(b_msgs[0]["ui_lang"], "en")
        st, _, host_a_agents = self.host_a.api("/api/agents")
        self.assertFalse(any(str(a.get("id", "")).startswith("guest-") for a in host_a_agents.get("agents", [])))

        # 6. CLI `any rooms --all-hosts --json` works against Host B without mutating any default host
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cli_env = dict(os.environ, NO_PROXY="127.0.0.1,localhost,::1", HTTP_PROXY="", HTTPS_PROXY="",
                       ROUNDTABLE_LOG_DIR=self.host_b.data_dir)
        proc = subprocess.run(
            [sys.executable, "-m", "bridge.cli", "--port", str(self.host_b.port), "rooms", "--all-hosts", "--json"],
            cwd=repo_root, env=cli_env, capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_dir = json.loads(proc.stdout)
        cli_remote_a = next((h for h in cli_dir["hosts"] if h["host_id"] == host_a_id), None)
        self.assertIsNotNone(cli_remote_a)
        self.assertEqual(cli_remote_a["status"], "online")

        def cli_remote(action, *args):
            return subprocess.run(
                [sys.executable, "-m", "bridge.cli", "--port", str(self.host_b.port),
                 action, "--host", host_a_id, pub_room["id"], *args],
                cwd=repo_root, env=cli_env, capture_output=True, text=True, timeout=20, check=False,
            )

        history = cli_remote("messages")
        self.assertEqual(history.returncode, 0, history.stderr)
        self.assertIn("Host A initial note", history.stdout)
        self.assertNotIn("Secret Diary", history.stdout)
        for _ in range(2):
            reply = cli_remote("send", "--request-id", "dual-cli-20261228", "终端回执")
            self.assertEqual(reply.returncode, 0, reply.stderr)
        history = cli_remote("messages")
        self.assertEqual(history.returncode, 0, history.stderr)
        self.assertEqual(history.stdout.count("终端回执"), 1)

        # 7. Host A turns sharing off -> Host B immediately blocked on remote room while Host B's local API stays healthy
        st, _, _ = self.host_a.api("/api/workspace/policy", {"sharing_mode": "local_only"})
        self.assertEqual(st, 200)
        self._register_host_a_in_cloud("local_only")
        st, _, blocked = self.host_b.api(f"/api/workspace/remote/{quote(host_a_id, safe='')}/rooms/{quote(pub_room['id'], safe='')}/messages?limit=50")
        self.assertEqual(st, 403, blocked)
        self.assertEqual(blocked.get("error_code"), "SHARING_DISABLED")

        denied = cli_remote("messages")
        self.assertNotEqual(denied.returncode, 0)
        self.assertNotIn("Host A initial note", denied.stdout + denied.stderr)
        self.assertNotEqual(cli_remote("send", "撤权后拦截").returncode, 0)

        # Host B local host is completely unaffected
        st, _, local_rooms = self.host_b.api("/api/rooms")
        self.assertEqual(st, 200, local_rooms)
        self.assertIn("rooms", local_rooms)

    def test_remote_creation_recovery_checks_origin_and_visibility(self):
        status, _, _ = self.host_a.api("/api/workspace/policy", {"sharing_mode": "view_post", "allow_create": True})
        self.assertEqual(status, 200)
        host = self._register_host_a_in_cloud("view_post")
        self.host_b.api("/api/workspace/directory?refresh=1")
        self.host_b.api("/api/workspace/trust/send", {"host_id": host})
        self.host_b.api("/api/workspace/trust/verify", {"host_id": host, "code": self.cloud.otp_codes[self.inst_b]})
        _, _, directory = self.host_b.api("/api/workspace/directory?refresh=1")
        path = f"/api/workspace/remote/{host}/rooms/new"
        body = {"request_id": "remote-creation", "account_scope": directory["account_scope"], "title": "异地讨论"}
        self.assertEqual(self.host_b.api(path, dict(body, account_scope="other"))[0], 403)
        self.assertEqual(self.host_b.api(path, dict(body, workdir="/tmp"))[0], 403)
        status, _, created = self.host_b.api(path, body)
        self.assertEqual(status, 200, created)
        rid = created["room_id"]
        self.assertEqual(self.host_b.api(path, body)[2]["room_id"], rid)
        lookup = dict(request_id=body["request_id"], account_scope=body["account_scope"], lookup_only=True)
        self.assertEqual(self.host_b.api(path, lookup)[2]["room_id"], rid)
        self.assertEqual(self.host_b.api(path, dict(body, title="另一个标题"))[0], 409)
        self.assertEqual(len(self.host_a.api("/api/rooms")[2]["rooms"]), 1)
        self.assertEqual(self.host_b.api("/api/rooms")[2]["rooms"], [])
        self.host_a.api(f"/api/workspace/rooms/{quote(rid, safe='')}/private", {"private": True})
        self.assertEqual(self.host_b.api(path, lookup)[0], 403)

    def test_identical_host_names_do_not_resolve_to_first_match(self):
        host = self._register_host_a_in_cloud()
        self.cloud.register_device(self.acct, self.email, "User Dual", "another", "Desktop-A")
        with self.cloud.lock:
            self.cloud.workspace_hosts["second"] = dict(
                self.cloud.workspace_hosts[host], host_id="second", installation="another"
            )
        self.host_b.api("/api/workspace/directory?refresh=1&summary=1")
        status, _, data = self.host_b.api("/api/workspace/remote/Desktop-A/rooms/r/messages")
        self.assertEqual(status, 409)
        self.assertEqual(data["error_code"], "AMBIGUOUS_HOST")

    def test_host_service_start_status_stop_lifecycle(self):
        from bridge import common, host_service
        tmp_dir = tempfile.mkdtemp(prefix="any_host_svc_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))
        old_log_dir = common.LOG_DIR
        common.LOG_DIR = tmp_dir
        port = _free_port()
        try:
            st0 = host_service.host_status(port)
            self.assertFalse(st0["running"])
            res_start = host_service.start_host(port)
            self.assertTrue(res_start["ok"], res_start)
            self.assertGreater(int(res_start["pid"] or 0), 0)
            st1 = host_service.host_status(port)
            self.assertTrue(st1["running"])
            self.assertEqual(st1["port"], port)
            # Second start does not spawn duplicate daemon
            res_dup = host_service.start_host(port)
            self.assertTrue(res_dup["already_running"])
            res_stop = host_service.stop_host()
            self.assertTrue(res_stop["ok"], res_stop)
            self.assertTrue(res_stop["stopped"])
        finally:
            try:
                host_service.stop_host()
            except Exception:  # Expected: best-effort cleanup
                pass
            common.LOG_DIR = old_log_dir


if __name__ == "__main__":
    unittest.main()
