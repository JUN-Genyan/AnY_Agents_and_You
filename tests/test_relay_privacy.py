"""Managed sharing and diagnostics using a real HTTP server and local account fixtures."""
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = tempfile.TemporaryDirectory()
os.environ.update(ROUNDTABLE_LOG_DIR=DATA.name, ROUNDTABLE_NO_PRESETS="1")
from bridge import cloud_account, cloud_relay, common, devices, invites, network_settings, registry, web  # noqa: E402

GATEWAY = "https://" + "b" * 32 + ".product.test"
INTERNAL = "https://node.internal.test:9999"
PRIVATE = {"public_url": INTERNAL, "region": "test-region", "slug": "test-node",
           "gateway_url": GATEWAY, "last_error": "upstream trace", "lease_token": "fixture-token"}


class ManagedPrivacy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registry.load()
        cls.server = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        cls.server.lan_url = cls.server.tailscale_url = None
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        network_settings.save(mode="cloud_relay", cloud_signed_in=True)
        self.enterContext(patch.object(cloud_account, "is_signed_in", return_value=True))
        self.enterContext(patch.object(cloud_relay, "share_base", return_value=GATEWAY))
        self.enterContext(patch.object(cloud_relay, "public_url", return_value=INTERNAL))
        self.status = self.enterContext(patch.object(cloud_relay, "status", return_value={**PRIVATE, "state": "connected"}))

    def http(self, path, data=None, expected=200):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            headers = {"X-RT-Token": web.RT_TOKEN, "Content-Type": "application/json"}
            conn.request("POST" if data is not None else "GET", path,
                         body=json.dumps(data).encode() if data is not None else None, headers=headers)
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, expected, body[:200])
            return json.loads(body)
        finally:
            conn.close()

    def test_public_surface_is_an_allowlist_even_on_stale_or_failed_relay(self):
        for state in (*network_settings.RELAY_STATES, "arbitrary upstream"):
            self.status.return_value = {**PRIVATE, "state": state}
            settings = self.http("/api/settings/network")
            info = self.http("/api/server/info")
            dev = self.http("/api/devices")
            for payload in (settings, info, dev):
                for marker in PRIVATE.values():
                    self.assertNotIn(marker, json.dumps(payload))
            self.assertEqual(settings["preferred_public_base"], "")
            public = settings["cloud_relay"]
            self.assertEqual(public, info["cloud_relay"])
            self.assertEqual(public, dev["network"]["cloud_relay"])
            self.assertEqual(public["connected"], state == "connected")
            self.assertEqual(public["share_available"], state == "connected")
            self.assertIn(public["state"], network_settings.RELAY_STATES)
            if state in ("error", "unavailable", "signed_out", "arbitrary upstream"):
                self.assertRegex(public["public_error_code"], r"^R\d{3}$")
        network_settings.save(mode="custom_domain", custom_base_url="https://mine.test:9443/")
        net = self.http("/api/settings/network")
        self.assertEqual(net["preferred_public_base"], "https://mine.test:9443")
        self.assertEqual(net["service_source"], "user")
        self.assertEqual(net["cloud_relay"]["state"], "disabled")
        self.assertNotIn(INTERNAL, json.dumps(net))

    def test_gateway_link_has_short_claim_and_preserves_access_duration_and_scope(self):
        for lifetime in (None, 300, 2592000):
            result = self.http("/api/devices/link", {"label": "Browser", "ttl_seconds": lifetime, "base": INTERNAL})
            self.assertTrue(result["one_time"])
            self.assertLessEqual(result["expires_at"], time.time() + devices.CODE_TTL)
            self.assertTrue(result["url"].startswith(GATEWAY + "/enroll#code="))
            self.assertNotIn("dev_", result["url"])
            token = parse_qs(urlsplit(result["url"]).fragment)["code"][0]
            enrolled = self.http("/api/devices/enroll", {"code": token})
            self.assertFalse(enrolled["device"]["personal"])
            self.assertFalse(enrolled["device"]["default_dispatch"])
            if lifetime is None:
                self.assertIsNone(enrolled["device"]["expires_at"])
            else:
                self.assertAlmostEqual(enrolled["device"]["expires_at"], time.time() + lifetime, delta=3)
            self.http("/api/devices/enroll", {"code": token}, expected=410)
        result = self.http("/api/devices/code", {"quick": True})
        self.assertTrue(result["url"].startswith(GATEWAY + "/enroll#code="))
        self.http("/api/devices/code/cancel", {"id": result["id"]})
        self.http("/api/devices/enroll", {"code": result["code"]}, expected=401)

    def test_guest_scope_revoke_missing_gateway_and_manual_origin(self):
        room = self.http("/api/rooms/new", {"title": "Guest fixture", "participants": []})["id"]
        payload = {"room": room, "permissions": {"read": True, "post": False, "trigger": False}, "expires_days": 1}
        with patch.object(cloud_relay, "share_base", return_value=""):
            before = (len(invites.listing()), len(devices._codes()))
            for path in ("/api/devices/link", "/api/devices/code", "/api/invites"):
                result = self.http(path, payload, expected=409)
                self.assertIn("R402", result["error"])
            self.assertEqual(before, (len(invites.listing()), len(devices._codes())))
            private = self.http("/api/devices/code", {"base": "https://my-own.example:9443"})
            self.assertTrue(private["url"].startswith("https://my-own.example:9443/enroll#code="))
            manual = self.http("/api/invites", {**payload, "base": "http://192.168.1.9:8766/"})
            manual_token = parse_qs(urlsplit(manual["url"]).fragment)["invite"][0]
            self.assertEqual(manual["url"], "http://192.168.1.9:8766/join#invite=" + manual_token)
            self.assertEqual(invites.find(manual_token)["room"], room)
        result = self.http("/api/invites", payload)
        self.assertTrue(result["url"].startswith(GATEWAY + "/join#invite="))
        self.assertNotIn("token", result)
        slug = parse_qs(urlsplit(result["url"]).fragment)["invite"][0]
        grant = invites.find(slug)
        self.assertEqual(grant["room"], room)
        self.assertFalse(grant["permissions"]["post"])
        self.assertAlmostEqual(result["expires"], time.time() + 86400, delta=3)
        self.http("/api/invites/revoke", {"id": grant["id"]})
        with self.assertRaises(invites.InviteError):
            invites.find(slug)

    def test_host_discovery_is_not_connection_resolution(self):
        rows = {"hosts": [{**PRIVATE, "id": "internal-id", "label": "Home", "online": True}]}
        _, public = cloud_account._discovery_view("hosts", rows, "session-A", "self", None)
        self.assertEqual(len(public["hosts"]), 1)
        for value in (*PRIVATE.values(), "internal-id", "session-A"):
            self.assertNotIn(value, json.dumps(public))
        ref = public["hosts"][0]["host_ref"]
        for session, expected in (("session-B", 409), ("session-A", 200)):
            status, resolved = cloud_account._discovery_view("resolve_host", rows, session, "self", ref)
            self.assertEqual(status, expected)
            self.assertEqual(resolved.get("origin"), INTERNAL if status == 200 else None)
        rows["hosts"][0]["online"] = False
        self.assertEqual(cloud_account._discovery_view("resolve_host", rows, "session-A", "self", ref)[0], 409)

    def test_diagnostic_logs_only_contain_safe_details(self):
        logger = common.setup_logging(log_dir=DATA.name, force=True)
        try:
            try:
                raise RuntimeError("upstream details")
            except RuntimeError:
                logger.exception("R301 %s /api/request?user=identity Bearer abc123 token=secret-value "
                                 "inv_0123456789abcdef.payload 192.0.2.9:8777", INTERNAL)
        finally:
            common.reset_logging()
        log = (Path(DATA.name) / common.LOG_FILENAME).read_text(encoding="utf-8")
        self.assertIn("R301", log)
        for value in ("node.internal", "192.0.2.9", "abc123", "secret-value", "payload", "user=identity",
                      "upstream details", "Traceback", "/api/"):
            self.assertNotIn(value, log)


if __name__ == "__main__":
    unittest.main()
