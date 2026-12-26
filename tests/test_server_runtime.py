"""Deployment regressions: stale backend reuse and hot-served incompatible assets."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['ROUNDTABLE_LOG_DIR'] = tempfile.mkdtemp(prefix='bridge_runtime_')
from bridge.http_server import BoundedServer
from bridge import common, server_runtime, web
from bridge.version import VERSION, API_REVISION


class OldServer(BaseHTTPRequestHandler):
    version = VERSION
    api_revision = API_REVISION
    install = common.HERE
    busy = False
    old = False
    other = False
    stops = 0

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/':
            self.send_response(200); self.end_headers()
            self.wfile.write(b'<meta name="rt-token" content="test-key">')
            return
        if self.old:
            self.send_response(404); self.end_headers(); self.wfile.write(b'not found')
            return
        if self.path == '/api/server/info':
            value = {'app':'AI Bridge', 'version':self.version, 'api_revision':self.api_revision}
        elif self.path == '/api/server/runtime' and self.headers.get('X-RT-Token') == 'test-key':
            value = {'install':self.install, 'data':'another-directory' if self.other else common.LOG_DIR}
        else:
            self.send_response(403); self.end_headers(); return
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(value).encode())

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if self.path != '/api/server/stop' or self.headers.get('X-RT-Token') != 'test-key':
            self.send_response(403); self.end_headers(); return
        if self.busy:
            self.send_response(409); self.end_headers(); return
        type(self).stops += 1
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok":true}')
        threading.Thread(target=self.server.shutdown, daemon=True).start()


class Runtime(unittest.TestCase):
    def setUp(self):
        OldServer.version = VERSION
        OldServer.api_revision = API_REVISION
        OldServer.install = common.HERE
        OldServer.busy = OldServer.old = OldServer.other = False
        OldServer.stops = 0
        self.server = BoundedServer(('127.0.0.1',0), OldServer)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%d' % self.server.server_address[1]

    def serve(self):
        self.server.serve_forever(poll_interval=.05)
        self.server.server_close()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(4)

    def test_reuses_current_backend(self):
        self.assertEqual(server_runtime.reuse_or_stop(self.url)[0], 'reuse')
        self.assertEqual(OldServer.stops, 0)

    def test_legacy_backend_is_not_silently_opened(self):
        OldServer.old = True
        action, message = server_runtime.reuse_or_stop(self.url)
        self.assertEqual(action, 'error')
        self.assertIn('旧后台', message)
        self.assertEqual(OldServer.stops, 0)

    def test_other_data_directory_is_not_stopped(self):
        OldServer.version = 'old'
        OldServer.other = True
        self.assertEqual(server_runtime.reuse_or_stop(self.url)[0], 'error')
        self.assertEqual(OldServer.stops, 0)

    def test_busy_backend_is_not_stopped(self):
        OldServer.version = 'old'
        OldServer.busy = True
        action, message = server_runtime.reuse_or_stop(self.url)
        self.assertEqual(action, 'error')
        self.assertIn('任务', message)
        self.assertEqual(OldServer.stops, 0)

    def test_idle_same_installation_upgrades(self):
        OldServer.version = 'old'
        self.assertEqual(server_runtime.reuse_or_stop(self.url)[0], 'stopped')
        self.assertEqual(OldServer.stops, 1)

    def test_reuses_compatible_other_shell_on_same_data_dir(self):
        with tempfile.TemporaryDirectory() as other_install:
            OldServer.install = other_install
            OldServer.version = '2.9.99'
            OldServer.api_revision = API_REVISION
            self.assertEqual(server_runtime.reuse_or_stop(self.url), ('reuse', ''))
            self.assertEqual(OldServer.stops, 0)

    def test_rejects_incompatible_api_revision_from_other_shell(self):
        with tempfile.TemporaryDirectory() as other_install:
            OldServer.install = other_install
            OldServer.version = '2.9.99'
            OldServer.api_revision = API_REVISION + 1
            action, message = server_runtime.reuse_or_stop(self.url)
            self.assertEqual(action, 'error')
            self.assertIn('不兼容', message)
            self.assertEqual(OldServer.stops, 0)

    def test_running_backend_keeps_matching_ui_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            index = Path(temp, 'index.html'); index.write_bytes(b'original page')
            script = Path(temp, 'connections.js'); script.write_bytes(b'original script')
            with patch.object(web, 'INDEX', str(index)), patch.object(web, 'STATIC', temp):
                server = web.ExclusiveServer(('127.0.0.1', 0), web.Handler)
                thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
                index.write_bytes(b'incompatible page'); script.write_bytes(b'incompatible script')
                base = 'http://127.0.0.1:%d' % server.server_address[1]
                try:
                    self.assertEqual(urllib.request.urlopen(base).read(), b'original page')
                    self.assertEqual(urllib.request.urlopen(base+'/static/connections.js').read(), b'original script')
                finally:
                    server.shutdown(); thread.join(); server.server_close()

    def test_stop_application_and_idle_update_stop_acp(self):
        class FakeRoom:
            def __init__(self, busy):
                self.lock = threading.Lock()
                self.state = {"running": ["acp"] if busy else []}
                self.pending = []
                self.jobs = type("Q", (), {"empty": lambda s: True})()
                self.stopped = False
            def stop_ais(self):
                self.stopped = True

        class FakeSrv:
            def __init__(self):
                self.done = threading.Event()
            def shutdown(self):
                self.done.set()

        from bridge import acp, detached_jobs
        self.addCleanup(detached_jobs.reset_shutdown)
        idle_room = FakeRoom(False)
        srv1 = FakeSrv()
        with patch.object(web.R.rooms, "all", return_value=[idle_room]), \
             patch.object(web.R.rooms, "listing", return_value=[{"running": [], "queued": 0}]), \
             patch.object(web.agents, "stop_codex") as stop_codex, \
             patch.object(acp, "stop") as stop_acp:
            web.stop_application(srv1)
            self.assertTrue(srv1.done.is_set())
            self.assertGreaterEqual(stop_codex.call_count, 1)
            self.assertGreaterEqual(stop_acp.call_count, 1)

        detached_jobs.reset_shutdown()  # New runtime, same test process.
        srv2 = FakeSrv()
        with patch.object(web.R.rooms, "all", return_value=[idle_room]), \
             patch.object(web.R.rooms, "listing", return_value=[{"running": [], "queued": 0}]), \
             patch.object(web.agents, "stop_codex") as stop_codex2, \
             patch.object(acp, "stop") as stop_acp2:
            self.assertTrue(web.stop_idle_for_update(srv2))
            self.assertTrue(srv2.done.wait(3))
            self.assertGreaterEqual(stop_codex2.call_count, 1)
            self.assertGreaterEqual(stop_acp2.call_count, 1)

    def test_lock_owner_metadata_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            server_runtime.write_lock_owner(port=8765, mode="cli", log_dir=tmp)
            owner = server_runtime.read_lock_owner(tmp)
            self.assertIsNotNone(owner)
            self.assertEqual(owner["pid"], os.getpid())
            self.assertEqual(owner["port"], 8765)
            self.assertEqual(owner["mode"], "cli")
            hint = server_runtime.describe_lock_owner(tmp)
            self.assertIn(f"PID {os.getpid()}", hint)
            self.assertIn("8765", hint)
            self.assertIn("CLI 后台", hint)

            # Different pid must not remove current owner metadata.
            server_runtime.clear_lock_owner(tmp, pid=os.getpid() + 99999)
            self.assertIsNotNone(server_runtime.read_lock_owner(tmp))

            # Dead pid metadata must be ignored.
            with patch("bridge.pal.pid_alive", return_value=False):
                self.assertIsNone(server_runtime.read_lock_owner(tmp))
                self.assertEqual(server_runtime.describe_lock_owner(tmp), "")

            server_runtime.clear_lock_owner(tmp)
            self.assertIsNone(server_runtime.read_lock_owner(tmp))


if __name__ == '__main__':
    unittest.main()
