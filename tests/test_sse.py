import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge import common, devices, room, web


class EventStreams(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(common.use_context(common.AppContext(tmp, tmp)))
        self.enterContext(patch.object(room.agents, "prewarm"))
        self.server = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        self.worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path="/api/events", **headers):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        self.addCleanup(conn.close)
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        self.addCleanup(response.close)
        return response

    def event(self, response):
        line = response.readline()
        self.assertTrue(line.startswith(b"id: "), line)
        data = json.loads(response.readline().removeprefix(b"data: "))
        self.assertEqual(data["version"], int(line[4:]))
        self.assertEqual(set(data), {"version", "topic"})
        self.assertEqual(response.readline(), b"\n")
        return data

    def test_more_than_pool_and_shutdown(self):
        headers = {"X-RT-Token": web.RT_TOKEN}
        streams = [self.request(**headers) for _ in range(72)]
        for response in streams:
            self.assertEqual(response.status, 200)
            self.assertEqual(self.event(response)["topic"], "rooms")
        self.assertEqual(self.request("/api/rooms", **headers).status, 200)
        hub = self.server.stream_hub()
        hub.limit = 72
        self.assertEqual(self.request(**headers).status, 503)
        before = time.monotonic()
        self.server.shutdown()
        self.server.server_close()
        self.assertLess(time.monotonic() - before, 2)
        self.assertFalse(hub.thread.is_alive())
        self.assertEqual(streams[0].read(), b"")

    def test_notifications_only_and_revoke(self):
        self.assertEqual(self.request().status, 403)
        self.assertEqual(self.request("/api/events?token=forbidden").status, 400)
        target = room.rooms.create("房间", participants=[])
        self.addCleanup(room.rooms.unload, target.id)
        link = devices.create_link()
        headers = {"Cookie": "any_device=" + link["token"], "X-RT-Room": quote(target.id)}
        response = self.request(**headers)
        first = self.event(response)
        target.add_message("你", "PRIVATE")
        self.assertEqual(self.event(response)["topic"], "rooms")
        message = self.event(response)
        self.assertGreater(message["version"], first["version"])
        self.assertEqual(message["topic"], f"room:{target.id}:msg")
        again = self.request(**headers, **{"Last-Event-ID": str(message["version"])})
        self.assertGreater(self.event(again)["version"], message["version"])
        devices.revoke(link["device"]["id"])
        self.assertEqual(response.read(), b"")
        self.assertEqual(again.read(), b"")
        self.assertEqual(self.request(**headers).status, 403)

    def test_guest_scope_and_permission_change(self):
        target = room.rooms.create("guest", participants=[])
        self.addCleanup(room.rooms.unload, target.id)
        headers = {"Authorization": "Bearer test", "X-RT-Room": quote(target.id)}
        self.assertEqual(self.request(**headers).status, 403)
        with patch("bridge.access.identify", return_value="person"), patch("bridge.access.external_allowed", return_value=True):
            response = self.request(**headers)
            self.assertEqual(self.event(response)["topic"], f"room:{target.id}:state")
            target.events.change("unrelated")
            target.events.change(target.id, "live")
            target.events.change(target.id, "msg")
            self.assertEqual(self.event(response)["topic"], f"room:{target.id}:msg")
            target.meta["permissions"] = {"person": {"read": False}}
            target.save_meta()
            self.assertEqual(response.read(), b"")


if __name__ == "__main__":
    unittest.main()
