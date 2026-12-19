"""End-to-end tests for pure-stdlib Python Cloud Relay client against the real Node.js relay server."""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

DATA = tempfile.mkdtemp(prefix="any_cloud_relay_")
os.environ["ROUNDTABLE_LOG_DIR"] = DATA
os.environ["ROUNDTABLE_NO_PRESETS"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bridge import cloud_account, cloud_relay, devices, registry, web  # noqa: E402

SECRET = "r" * 48
BASE_DOMAIN = "35-236-170-212.sslip.io"
SLUG = "a7k9m2p4x8q1"


def sign_lease(slug: str = SLUG, exp_offset: int = 300) -> str:
    payload = {
        "v": 1,
        "slug": slug,
        "acc": "acc-test-1",
        "ins": "ins-test-1",
        "reg": "tw-asia-east1",
        "exp": int(time.time()) + exp_offset,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


class _NodeRelayHarness:
    """Boots the real production cloud/relay/server.mjs on ephemeral ports."""

    def __init__(self):
        script = f"""
import {{ createRelayServer }} from {json.dumps((ROOT / 'cloud' / 'relay' / 'server.mjs').as_uri())};
const srv = createRelayServer({{
  baseDomain: {json.dumps(BASE_DOMAIN)},
  signingSecret: {json.dumps(SECRET)},
  region: 'tw-asia-east1',
  maxBodyBytes: 4 * 1024 * 1024,
  pingIntervalMs: 5000,
  pingTimeoutMs: 15000,
}});
await srv.listen(0, 0, '127.0.0.1');
console.log(JSON.stringify({{ publicPort: srv.publicAddress().port, internalPort: srv.internalAddress().port }}));
process.stdin.resume();
process.stdin.on('end', async () => {{ await srv.close(); process.exit(0); }});
"""
        self.proc = subprocess.Popen(
            ["node", "--input-type=module", "-e", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline().strip()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"Failed to start node relay: {err}")
        info = json.loads(line)
        self.public_port = int(info["publicPort"])
        self.internal_port = int(info["internalPort"])

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=2)


class _HttpConnectProxy:
    """Minimal local HTTP CONNECT proxy to verify proxy tunneling + loopback bypass."""

    def __init__(self):
        self.connect_targets: list[str] = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self._sock.settimeout(0.2)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                client, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client: socket.socket):
        upstream = None
        try:
            client.settimeout(5)
            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 8192:
                chunk = client.recv(1024)
                if not chunk:
                    return
                buf += chunk
            first_line = buf.split(b"\r\n", 1)[0].decode("latin-1")
            parts = first_line.split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
                return
            target = parts[1]
            self.connect_targets.append(target)
            host, port_str = target.rsplit(":", 1)
            upstream = socket.create_connection((host, int(port_str)), timeout=5)
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            client.settimeout(None)
            upstream.settimeout(None)
            sockets = [client, upstream]
            while not self._stop.is_set():
                r, _, _ = select.select(sockets, [], [], 0.2)
                if not r:
                    continue
                for s in r:
                    data = s.recv(16384)
                    if not data:
                        return
                    (upstream if s is client else client).sendall(data)
        except OSError:
            pass
        finally:
            try:
                client.close()
            except OSError:
                pass
            if upstream:
                try:
                    upstream.close()
                except OSError:
                    pass

    def close(self):
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass


class CloudRelayClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registry.load()
        cls.sse_closed = threading.Event()
        cls.local_hits = []

        class _TestHandler(web.Handler):
            def do_GET(self):
                if self.path == "/test/sse":
                    cls.sse_closed.clear()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    try:
                        for idx in range(1, 50):
                            self.wfile.write(f"data: msg-{idx}\n\n".encode("utf-8"))
                            self.wfile.flush()
                            time.sleep(0.05)
                    except OSError:
                        pass
                    finally:
                        cls.sse_closed.set()
                    return
                if self.path == "/test/whoami":
                    payload = {
                        "local_owner": self._is_local_owner(),
                        "https": self._https(),
                        "host": self.headers.get("Host") or "",
                        "xff": self.headers.get("X-Forwarded-For") or "",
                    }
                    cls.local_hits.append(payload)
                    self._json(200, payload)
                    return
                if self.path == "/test/big":
                    raw = b"B" * (1024 * 1024)
                    self._send(200, raw, "application/octet-stream")
                    return
                super().do_GET()

            def do_POST(self):
                if self.path == "/test/echo-sha":
                    n = self._length()
                    raw = self.rfile.read(n)
                    self._json(200, {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
                    return
                super().do_POST()

        cls.srv = web.ExclusiveServer(("127.0.0.1", 0), _TestHandler)
        cls.local_port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def _wait_connected(self, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = cloud_relay.status()
            if st["state"] == "connected":
                return st
            time.sleep(0.05)
        self.fail(f"Relay did not connect in time: {cloud_relay.status()}")

    def test_e2e_http_cookie_sse_reset_big_body_and_lease_renew(self):
        relay = _NodeRelayHarness()
        stop = threading.Event()
        lease_calls = []

        def fake_relay_request(action, data=None, timeout=None):
            lease_calls.append(action)
            if action == "relay_lease":
                return 200, {
                    "slug": SLUG,
                    "public_url": f"https://{SLUG}.{BASE_DOMAIN}",
                    "tunnel_url": f"ws://127.0.0.1:{relay.public_port}/v1/tunnel",
                    "tunnel_host": BASE_DOMAIN,
                    "region": "tw-asia-east1",
                    "lease_token": sign_lease(),
                    "expires_in": 300,
                    "renew_after": 1,
                    "heartbeat_interval": 60,
                }
            return 200, {"ok": True}

        try:
            with patch.object(cloud_account, "is_signed_in", return_value=True), \
                 patch.object(cloud_account, "relay_request", side_effect=fake_relay_request), \
                 patch.object(cloud_relay, "_should_run", return_value=True), \
                 patch.object(cloud_relay, "_prewarm_public_url", return_value=None):
                cloud_relay.start(self.local_port, stop)
                st = self._wait_connected()
                self.assertEqual(st["public_url"], f"https://{SLUG}.{BASE_DOMAIN}")
                self.assertEqual(st["slug"], SLUG)

                # 1. HTTP GET -> arrives as remote HTTPS, never local_owner
                conn = http.client.HTTPConnection("127.0.0.1", relay.public_port, timeout=5)
                conn.request("GET", "/test/whoami", headers={"Host": f"{SLUG}.{BASE_DOMAIN}"})
                resp = conn.getresponse()
                body = json.loads(resp.read().decode("utf-8"))
                conn.close()
                self.assertEqual(resp.status, 200)
                self.assertFalse(body["local_owner"])
                self.assertTrue(body["https"])
                self.assertEqual(body["host"], f"{SLUG}.{BASE_DOMAIN}")

                # 2. Enrollment through relay sets __Host-any_device cookie
                code = devices.create_code("Relay Phone")["token"]
                conn = http.client.HTTPConnection("127.0.0.1", relay.public_port, timeout=5)
                conn.request(
                    "POST",
                    "/api/devices/enroll",
                    body=json.dumps({"code": code, "label": "Relay Phone"}).encode("utf-8"),
                    headers={"Host": f"{SLUG}.{BASE_DOMAIN}", "Content-Type": "application/json"},
                )
                enroll_resp = conn.getresponse()
                enroll_raw = enroll_resp.read()
                set_cookie = enroll_resp.getheader("Set-Cookie") or ""
                conn.close()
                self.assertEqual(enroll_resp.status, 200, enroll_raw)
                self.assertTrue(set_cookie.startswith("__Host-any_device="), set_cookie)

                # 3. Review Focus #3: SSE streaming + STREAM_RESET closes local handler
                self.sse_closed.clear()
                sse_sock = socket.create_connection(("127.0.0.1", relay.public_port), timeout=5)
                sse_sock.sendall(
                    f"GET /test/sse HTTP/1.1\r\nHost: {SLUG}.{BASE_DOMAIN}\r\nConnection: close\r\n\r\n".encode("ascii")
                )
                first_chunk = b""
                deadline = time.monotonic() + 3.0
                while b"data: msg-1\n\n" not in first_chunk and time.monotonic() < deadline:
                    first_chunk += sse_sock.recv(4096)
                self.assertIn(b"data: msg-1\n\n", first_chunk)
                sse_sock.close()
                self.assertTrue(self.sse_closed.wait(timeout=2.5), "Local SSE handler leaked after client disconnect")

                # 4. Large 1 MiB POST upload + 1 MiB GET download (512KiB flow control)
                big_payload = os.urandom(1024 * 1024)
                conn = http.client.HTTPConnection("127.0.0.1", relay.public_port, timeout=15)
                conn.request(
                    "POST",
                    "/test/echo-sha",
                    body=big_payload,
                    headers={"Host": f"{SLUG}.{BASE_DOMAIN}", "Content-Type": "application/octet-stream"},
                )
                up_resp = conn.getresponse()
                up_json = json.loads(up_resp.read().decode("utf-8"))
                conn.close()
                self.assertEqual(up_resp.status, 200)
                self.assertEqual(up_json["size"], len(big_payload))
                self.assertEqual(up_json["sha256"], hashlib.sha256(big_payload).hexdigest())

                conn = http.client.HTTPConnection("127.0.0.1", relay.public_port, timeout=15)
                conn.request("GET", "/test/big", headers={"Host": f"{SLUG}.{BASE_DOMAIN}"})
                dl_resp = conn.getresponse()
                dl_bytes = dl_resp.read()
                conn.close()
                self.assertEqual(dl_resp.status, 200)
                self.assertEqual(len(dl_bytes), 1024 * 1024)

                # 5. Lease renewal occurs automatically without dropping connection
                time.sleep(1.3)
                self.assertGreaterEqual(lease_calls.count("relay_lease"), 2)
                self.assertEqual(cloud_relay.status()["state"], "connected")
        finally:
            stop.set()
            cloud_relay.refresh()
            time.sleep(0.15)
            relay.close()

    def test_http_connect_proxy_and_local_loopback_bypass(self):
        """Review Focus #4: WSS dials relay via HTTP CONNECT proxy while local 127.0.0.1 bypasses proxy."""
        relay = _NodeRelayHarness()
        proxy = _HttpConnectProxy()
        stop = threading.Event()

        def fake_relay_request(action, data=None, timeout=None):
            if action == "relay_lease":
                return 200, {
                    "slug": SLUG,
                    "public_url": f"https://{SLUG}.{BASE_DOMAIN}",
                    "tunnel_url": f"ws://127.0.0.1:{relay.public_port}/v1/tunnel",
                    "tunnel_host": BASE_DOMAIN,
                    "region": "tw-asia-east1",
                    "lease_token": sign_lease(),
                    "expires_in": 300,
                    "renew_after": 150,
                    "heartbeat_interval": 60,
                }
            return 200, {"ok": True}

        try:
            with patch.object(cloud_account, "is_signed_in", return_value=True), \
                 patch.object(cloud_account, "relay_request", side_effect=fake_relay_request), \
                 patch.object(cloud_relay, "_should_run", return_value=True), \
                 patch.object(cloud_relay, "_prewarm_public_url", return_value=None), \
                 patch.object(cloud_relay, "_resolve_proxy", return_value=("127.0.0.1", proxy.port, "")):
                cloud_relay.start(self.local_port, stop)
                self._wait_connected()
                self.assertIn(f"127.0.0.1:{relay.public_port}", proxy.connect_targets)

                conn = http.client.HTTPConnection("127.0.0.1", relay.public_port, timeout=5)
                conn.request("GET", "/test/whoami", headers={"Host": f"{SLUG}.{BASE_DOMAIN}"})
                resp = conn.getresponse()
                body = json.loads(resp.read().decode("utf-8"))
                conn.close()
                self.assertEqual(resp.status, 200)
                self.assertFalse(body["local_owner"])
                # Local 127.0.0.1:{local_port} must NEVER be dialed through the HTTP proxy!
                self.assertNotIn(f"127.0.0.1:{self.local_port}", proxy.connect_targets)
        finally:
            stop.set()
            cloud_relay.refresh()
            time.sleep(0.15)
            proxy.close()
            relay.close()


if __name__ == "__main__":
    unittest.main()
