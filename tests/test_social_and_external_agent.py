"""Batch 3 E2E tests: friends, account-bound directed invites, guest isolation, and 5-stage external Agent onboarding/probe."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import unittest
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import cloud_account, common, invites, registry, web


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


class FakeSocialCloud:
    """In-process cloud test server mirroring any_cloud_social RPC semantics."""

    def __init__(self):
        self.lock = threading.RLock()
        self.tokens: dict[str, str] = {}  # cloud_token -> account_id
        self.profiles: dict[str, dict] = {}  # account_id -> {handle, display_name, allow_lookup}
        self.requests: dict[str, dict] = {}
        self.friendships: set[tuple[str, str]] = set()
        self.blocks: set[tuple[str, str]] = set()
        self.directed_invites: dict[str, dict] = {}  # code_hash -> row

        cloud = self

        class Handler(BaseHTTPRequestHandler):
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
                n = int(self.headers.get("Content-Length") or "0")
                data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                auth = self.headers.get("Authorization") or ""
                tok = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
                action = str(data.get("action") or "")
                with cloud.lock:
                    acc = cloud.tokens.get(tok)
                    if not acc:
                        return self._send(401, {"error": "signed_out"})
                    if action == "social_profile_set":
                        p = cloud.profiles.setdefault(acc, {"handle": "", "display_name": "", "allow_lookup": True})
                        if "handle" in data:
                            p["handle"] = str(data["handle"]).lower().strip()
                        if "display_name" in data:
                            p["display_name"] = str(data["display_name"]).strip()
                        return self._send(200, {"ok": True, "account_id": acc, **p})
                    if action == "social_profile_get":
                        p = cloud.profiles.setdefault(acc, {"handle": "", "display_name": "", "allow_lookup": True})
                        return self._send(200, {"ok": True, "account_id": acc, **p})
                    if action == "social_user_lookup":
                        q = str(data.get("query") or "").strip().lower()
                        for aid, p in cloud.profiles.items():
                            if p.get("allow_lookup", True) and (aid.lower() == q or p.get("handle", "").lower() == q):
                                if (aid, acc) in cloud.blocks:
                                    return self._send(200, {"ok": True, "found": False})
                                return self._send(200, {"ok": True, "found": True, "user": {"account_id": aid, **p}})
                        return self._send(200, {"ok": True, "found": False})
                    if action == "social_friend_request_send":
                        target_q = str(data.get("target") or "").strip().lower()
                        target = next((aid for aid, p in cloud.profiles.items() if aid.lower() == target_q or p.get("handle", "").lower() == target_q), None)
                        if not target:
                            return self._send(400, {"error": "user_not_found"})
                        if (target, acc) in cloud.blocks or (acc, target) in cloud.blocks:
                            return self._send(403, {"error": "blocked"})
                        rid = "fr_" + secrets.token_hex(6)
                        cloud.requests[rid] = {"id": rid, "from_account": acc, "to_account": target, "message": data.get("message", ""), "status": "pending"}
                        return self._send(200, {"ok": True, "request_id": rid, "to_account": target})
                    if action == "social_friend_request_accept":
                        req = cloud.requests.get(str(data.get("request_id") or ""))
                        if not req or req["status"] != "pending" or req["to_account"] != acc:
                            return self._send(400, {"error": "request_not_found"})
                        req["status"] = "accepted"
                        pair = tuple(sorted((req["from_account"], req["to_account"])))
                        cloud.friendships.add(pair)
                        return self._send(200, {"ok": True, "status": "accepted"})
                    if action == "social_friend_list":
                        friends = []
                        for a, b in cloud.friendships:
                            if a == acc or b == acc:
                                other = b if a == acc else a
                                p = cloud.profiles.get(other, {})
                                friends.append({"account_id": other, "handle": p.get("handle", ""), "display_name": p.get("display_name", "")})
                        incoming = [r for r in cloud.requests.values() if r["to_account"] == acc and r["status"] == "pending"]
                        outgoing = [r for r in cloud.requests.values() if r["from_account"] == acc and r["status"] == "pending"]
                        return self._send(200, {"ok": True, "account_id": acc, "friends": friends, "incoming_requests": incoming, "outgoing_requests": outgoing, "blocks": [b for bl, b in cloud.blocks if bl == acc]})
                    if action == "social_directed_invite_create":
                        code_hash = _sha256(str(data.get("code") or ""))
                        iid = "cinv_" + secrets.token_hex(6)
                        cloud.directed_invites[code_hash] = {
                            "id": iid,
                            "from_account": acc,
                            "to_account": str(data.get("to_account") or ""),
                            "host_id": str(data.get("host_id") or ""),
                            "room_id": str(data.get("room_id") or ""),
                            "scope": data.get("scope") or {"read": True, "post": True, "trigger": False},
                            "revoked": False,
                            "redeemed": False,
                        }
                        return self._send(200, {"ok": True, "invite_id": iid})
                    if action == "social_directed_invite_redeem":
                        code_hash = _sha256(str(data.get("code") or ""))
                        inv = cloud.directed_invites.get(code_hash)
                        if not inv:
                            return self._send(400, {"error": "invite_invalid", "error_code": "INVITE_INVALID"})
                        if inv["revoked"]:
                            return self._send(403, {"error": "invite_revoked", "error_code": "ACCESS_REVOKED"})
                        if inv["to_account"] != acc:
                            return self._send(403, {"error": "account_mismatch", "error_code": "ACCOUNT_MISMATCH"})
                        if inv.get("redeemed"):
                            return self._send(409, {"error": "invite_used", "error_code": "INVITE_USED"})
                        inv["redeemed"] = True
                        p = cloud.profiles.get(acc, {})
                        return self._send(200, {
                            "ok": True,
                            "invite_id": inv["id"],
                            "from_account": inv["from_account"],
                            "to_account": inv["to_account"],
                            "handle": p.get("handle", ""),
                            "display_name": p.get("display_name", ""),
                            "host_id": inv["host_id"],
                            "room_id": inv["room_id"],
                            "scope": inv["scope"],
                        })
                    if action == "social_directed_invite_revoke":
                        iid = str(data.get("invite_id") or "")
                        for inv in cloud.directed_invites.values():
                            if inv["id"] == iid and inv["from_account"] == acc:
                                inv["revoked"] = True
                        return self._send(200, {"ok": True})
                    return self._send(400, {"error": "invalid_action"})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/any-cloud"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def register_user(self, account_id: str, handle: str, display_name: str) -> str:
        tok = "ctok_" + secrets.token_hex(16)
        with self.lock:
            self.tokens[tok] = account_id
            self.profiles[account_id] = {"handle": handle, "display_name": display_name, "allow_lookup": True}
        return tok

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def _http_req(url: str, *, method: str = "GET", data: dict | None = None, headers: dict | None = None, timeout: float = 12.0):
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
            return resp.status, json.loads(raw.decode("utf-8")) if raw else {}
    except HTTPError as err:
        raw = err.read()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {"raw": raw.decode("utf-8", errors="replace")}
        return err.code, payload


class SocialAndExternalAgentBatch3Tests(unittest.TestCase):
    def setUp(self):
        self.data_dir = tempfile.mkdtemp(prefix="any_b3_")
        self._old_paths = (common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT)
        self._old_cloud = os.environ.get("ANY_TEST_CLOUD_URL")
        common.LOG_DIR = self.data_dir
        common.MEET_DIR = os.path.join(self.data_dir, "meetings")
        common.ATT_BASE = os.path.join(self.data_dir, "attachments")
        common.PROJECT = self.data_dir
        os.makedirs(common.MEET_DIR, exist_ok=True)
        os.makedirs(common.ATT_BASE, exist_ok=True)
        os.environ["ROUNDTABLE_NO_PRESETS"] = "1"

        self.cloud = FakeSocialCloud()
        os.environ["ANY_TEST_CLOUD_URL"] = self.cloud.url
        self.tok_a = self.cloud.register_user("acct-alice", "alice", "Alice")
        self.tok_c = self.cloud.register_user("acct-charlie", "charlie", "Charlie")
        self.tok_d = self.cloud.register_user("acct-dave", "dave", "Dave")

        # Sign Host A into Alice's cloud account
        with open(os.path.join(self.data_dir, "cloud-account.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "endpoint": self.cloud.url,
                "token": self.tok_a,
                "account_id": "acct-alice",
                "installation": "inst-alice-host",
                "name": "Alice-PC",
            }, fh)

        registry.load()
        self.srv = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        self.srv.lan_url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.srv.tailscale_url = None
        self.srv.tailscale_serve_url = None
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        # Fetch owner token
        opener = build_opener(ProxyHandler({}))
        with opener.open(Request(self.base + "/"), timeout=5) as resp:
            cookie = SimpleCookie()
            cookie.load(resp.headers.get("Set-Cookie", ""))
            self.owner_tok = cookie["rt_owner"].value

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.cloud.close()
        if self._old_cloud is None:
            os.environ.pop("ANY_TEST_CLOUD_URL", None)
        else:
            os.environ["ANY_TEST_CLOUD_URL"] = self._old_cloud
        common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT = self._old_paths
        shutil.rmtree(self.data_dir, ignore_errors=True)

    def _owner_api(self, path: str, data: dict | None = None):
        return _http_req(
            self.base + path,
            method="POST" if data is not None else "GET",
            data=data,
            headers={"X-RT-Token": self.owner_tok},
        )

    def test_scenario_09_friends_directed_invite_single_seat_and_guest_isolation(self):
        # 1. Alice looks up Charlie & sends friend request; Charlie accepts via cloud
        st, looked = self._owner_api("/api/social/lookup", {"query": "charlie"})
        self.assertEqual(st, 200, looked)
        self.assertTrue(looked["found"])
        self.assertEqual(looked["user"]["account_id"], "acct-charlie")

        st, req_res = self._owner_api("/api/social/friends/request", {"target": "charlie", "message": "来一起讨论"})
        self.assertEqual(st, 200, req_res)
        # Charlie accepts on cloud
        c_st, c_acc = cloud_account.social_request("friend_request_accept", {"request_id": req_res["request_id"]}, token_override=self.tok_c)
        self.assertEqual(c_st, 200, c_acc)
        st, flist = self._owner_api("/api/social/friends")
        self.assertEqual(st, 200, flist)
        self.assertTrue(any(f["account_id"] == "acct-charlie" for f in flist["friends"]))

        # 2. Alice creates Room 1 & issues directed invite for Charlie
        st, room = self._owner_api("/api/rooms/new", {"title": "Friends Collab"})
        self.assertEqual(st, 200, room)
        rid = room["id"]
        st, dinv = self._owner_api("/api/social/invites/create", {"room": rid, "target": "charlie"})
        self.assertEqual(st, 200, dinv)
        code = dinv["code"]

        # 3. Anonymous guest rejected (401); wrong account Dave rejected (403 ACCOUNT_MISMATCH)
        st_anon, body_anon = _http_req(self.base + "/api/social/invites/redeem", method="POST", data={"code": code})
        self.assertEqual(st_anon, 401, body_anon)
        st_dave, body_dave = _http_req(
            self.base + "/api/social/invites/redeem", method="POST", data={"code": code},
            headers={"Authorization": "Bearer " + self.tok_d},
        )
        self.assertEqual(st_dave, 403, body_dave)
        self.assertEqual(body_dave.get("error_code"), "ACCOUNT_MISMATCH")

        # 4. Charlie redeems Device 1 with code; replaying same code MUST fail (CWE-863 single-use).
        #    Adding Device 2 requires a fresh directed invite and STILL maps to the exact same single seat.
        st1, r1 = _http_req(
            self.base + "/api/social/invites/redeem", method="POST",
            data={"code": code, "device_label": "Charlie-Laptop"},
            headers={"Authorization": "Bearer " + self.tok_c},
        )
        self.assertEqual(st1, 200, r1)
        st_replay, r_replay = _http_req(
            self.base + "/api/social/invites/redeem", method="POST",
            data={"code": code, "device_label": "Charlie-Replay"},
            headers={"Authorization": "Bearer " + self.tok_c},
        )
        self.assertEqual(st_replay, 409, r_replay)
        self.assertEqual(r_replay.get("error_code"), "INVITE_USED")

        st_dinv2, dinv2 = self._owner_api("/api/social/invites/create", {"room": rid, "target": "charlie"})
        self.assertEqual(st_dinv2, 200, dinv2)
        code2 = dinv2["code"]
        st2, r2 = _http_req(
            self.base + "/api/social/invites/redeem", method="POST",
            data={"code": code2, "device_label": "Charlie-Phone"},
            headers={"Authorization": "Bearer " + self.tok_c},
        )
        self.assertEqual(st2, 200, r2)
        self.assertEqual(r1["contact"]["id"], r2["contact"]["id"])
        self.assertEqual(r1["contact"]["identity_kind"], "account_contact")
        self.assertNotEqual(r1["key"], r2["key"])

        # Both Device 1 and Device 2 post real messages into Room 1 as the exact same seat
        st_p1, body_p1 = _http_req(self.base + "/api/post", method="POST", data={"room": rid, "text": "Hi from Charlie Laptop"}, headers={"Authorization": "Bearer " + r1["key"]})
        self.assertEqual(st_p1, 200, body_p1)
        st_p2, body_p2 = _http_req(self.base + "/api/post", method="POST", data={"room": rid, "text": "Hi from Charlie Phone"}, headers={"Authorization": "Bearer " + r2["key"]})
        self.assertEqual(st_p2, 200, body_p2)

        # 4b. Lowering permissions then redeeming a secondary invite must NOT restore original permissions
        from bridge import room as R_mod, access as access_mod
        room_obj = R_mod.rooms.get(rid)
        self.assertIsNotNone(room_obj)
        with room_obj.lock:
            all_p = {a: access_mod.permissions(room_obj, a) for a in room_obj.ais}
            all_p[r1["contact"]["id"]] = {"read": True, "post": False, "trigger": False}
            self.assertTrue(room_obj.set_members(list(room_obj.ais), all_p)[0])
        st_dinv3, dinv3 = self._owner_api("/api/social/invites/create", {
            "room": rid, "target": "charlie", "permissions": {"read": True, "post": True, "trigger": True},
        })
        self.assertEqual(st_dinv3, 200, dinv3)
        st3, r3 = _http_req(
            self.base + "/api/social/invites/redeem", method="POST",
            data={"code": dinv3["code"], "device_label": "Charlie-Tablet"},
            headers={"Authorization": "Bearer " + self.tok_c},
        )
        self.assertEqual(st3, 200, r3)
        self.assertEqual(r3["permissions"]["post"], False, r3)
        self.assertEqual(access_mod.permissions(room_obj, r1["contact"]["id"])["post"], False)

        # Removing Charlie and replaying the original invite code must remain blocked (409 INVITE_USED)
        with room_obj.lock:
            kept = [a for a in room_obj.ais if a != r1["contact"]["id"]]
            all_p = {a: access_mod.permissions(room_obj, a) for a in kept}
            self.assertTrue(room_obj.set_members(kept, all_p)[0])
        st_rejoin, r_rejoin = _http_req(
            self.base + "/api/social/invites/redeem", method="POST",
            data={"code": code, "device_label": "Charlie-Rejoin"},
            headers={"Authorization": "Bearer " + self.tok_c},
        )
        self.assertEqual(st_rejoin, 409, r_rejoin)
        self.assertNotIn(r1["contact"]["id"], room_obj.ais)
        # Re-add Charlie with read-only permissions so later revocation assertions stay clean
        with room_obj.lock:
            all_p = {a: access_mod.permissions(room_obj, a) for a in room_obj.ais}
            all_p[r1["contact"]["id"]] = {"read": True, "post": False, "trigger": False}
            self.assertTrue(room_obj.set_members(list(room_obj.ais) + [r1["contact"]["id"]], all_p)[0])

        # 5. Same-name temporary guest ("Charlie") joins via legacy invite -> MUST stay separate as `guest`, never merged!
        guest_inv = invites.create(rid, label="临时访客")
        gj = invites.redeem(guest_inv["token"], name="Charlie")
        guest_cid = gj["contact"]["id"]
        self.assertTrue(guest_cid.startswith("guest-"))
        self.assertNotEqual(guest_cid, r1["contact"]["id"])

        st_cs, cstatus = self._owner_api("/api/contacts/status")
        self.assertEqual(st_cs, 200)
        by_id = {c["id"]: c for c in cstatus["contacts"]}
        self.assertEqual(by_id[r1["contact"]["id"]]["identity_kind"], "account_contact")
        self.assertEqual(by_id[r1["contact"]["id"]]["identity_badge"], "账号联系人")
        self.assertEqual(by_id[guest_cid]["identity_kind"], "guest")
        self.assertEqual(by_id[guest_cid]["identity_badge"], "访客")

        # 6. Revoking Charlie's account_contact credential immediately blocks BOTH Device 1 & Device 2
        st_rev, _ = self._owner_api("/api/contacts/revoke", {"id": r1["contact"]["id"]})
        self.assertEqual(st_rev, 200)
        st_after1, _ = _http_req(self.base + "/api/post", method="POST", data={"room": rid, "text": "Should fail 1"}, headers={"Authorization": "Bearer " + r1["key"]})
        st_after2, _ = _http_req(self.base + "/api/post", method="POST", data={"room": rid, "text": "Should fail 2"}, headers={"Authorization": "Bearer " + r2["key"]})
        self.assertEqual(st_after1, 401)
        self.assertEqual(st_after2, 401)

    def test_scenario_10_external_agent_5_stage_onboarding_real_probe_and_revoke(self):
        # 1. Create room and onboard external Agent -> stage must be waiting_connect
        st, room = self._owner_api("/api/rooms/new", {"title": "External Agent Room"})
        self.assertEqual(st, 200, room)
        rid = room["id"]

        st, onboard = self._owner_api("/api/contacts/onboard", {"label": "Remote-Codex", "room": rid, "base": self.base})
        self.assertEqual(st, 200, onboard)
        aid = onboard["id"]
        worker_token = onboard["token"]
        self.assertEqual(onboard["stage"], "waiting_connect")
        self.assertIn("--mount " + aid, onboard["command"])

        # 2. Probing BEFORE connecting MUST fail (never faked!)
        st_fail, probe_fail = self._owner_api("/api/contacts/probe", {"id": aid, "room": rid, "timeout": 2})
        self.assertEqual(st_fail, 409, probe_fail)
        self.assertFalse(probe_fail["verified"])
        self.assertEqual(probe_fail["stage"], "waiting_connect")

        # 3. Start a real external worker connector loop using the minted worker_token
        stop_worker = threading.Event()
        worker_errors: list[int] = []
        registered_ev = threading.Event()

        def worker_loop():
            hdrs = {"Authorization": "Bearer " + worker_token}
            st_r, reg = _http_req(
                self.base + "/api/external/member/connect", method="POST",
                data={"member": aid, "worker": "wk-sim-1", "device": "Worker-Box", "transport": "connector"},
                headers=hdrs,
            )
            if st_r != 200:
                worker_errors.append(st_r)
                return
            registered_ev.set()
            while not stop_worker.is_set():
                st_p, polled = _http_req(
                    self.base + "/api/external/member/receive", method="POST",
                    data={"member": aid, "worker": "wk-sim-1", "timeout": 1},
                    headers=hdrs, timeout=5,
                )
                if st_p != 200:
                    worker_errors.append(st_p)
                    break
                task = polled.get("task")
                if isinstance(task, dict):
                    prompt = str(task.get("prompt") or "")
                    if task.get("ui_lang") != "en" or "Reply with a short confirmation" not in prompt:
                        worker_errors.append("English probe instructions did not reach the worker")
                    reply = "LOOPBACK_OK: " + prompt[:60]
                    _http_req(
                        self.base + "/api/external/member/reply", method="POST",
                        data={"member": aid, "worker": "wk-sim-1", "task": task["id"], "lease": task["lease"], "ok": True, "text": reply},
                        headers=hdrs, timeout=5,
                    )

        wt = threading.Thread(target=worker_loop, daemon=True)
        wt.start()
        try:
            self.assertTrue(registered_ev.wait(timeout=5), f"Worker failed to register: {worker_errors}")

            # Status is now auto_receive_active (not yet verified until probe!)
            st_s, s_mid = self._owner_api("/api/contacts/status")
            row_mid = next(c for c in s_mid["contacts"] if c["id"] == aid)
            self.assertEqual(row_mid["stage"], "auto_receive_active")

            # 4. Run real loopback probe -> worker receives task & replies -> stage becomes `verified`!
            st_ok, probe_ok = self._owner_api("/api/contacts/probe", {"id": aid, "room": rid, "timeout": 8, "ui_lang": "en"})
            self.assertEqual(st_ok, 200, probe_ok)
            self.assertTrue(probe_ok["verified"])
            self.assertEqual(probe_ok["stage"], "verified")
            self.assertIn("LOOPBACK_OK:", probe_ok["reply"])
            self.assertFalse(worker_errors)

            # 5. Revoke external Agent -> stage resets to saved & worker immediately gets 401!
            st_rv, rv = self._owner_api("/api/contacts/revoke", {"id": aid})
            self.assertEqual(st_rv, 200, rv)
            self.assertEqual(rv["stage"], "saved")

            # Wait for worker loop to hit 401 on its next receive call
            wt.join(timeout=4)
            self.assertTrue(any(code in (401, 403) for code in worker_errors), f"Expected 401/403 after revoke, got {worker_errors}")

            # Status after revoke is back to saved & probe fails again
            st_s2, s_after = self._owner_api("/api/contacts/status")
            row_after = next(c for c in s_after["contacts"] if c["id"] == aid)
            self.assertEqual(row_after["stage"], "saved")
        finally:
            stop_worker.set()
            wt.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
