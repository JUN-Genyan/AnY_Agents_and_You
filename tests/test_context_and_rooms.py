"""Context, recovery and lock boundary regression tests."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge import common, detached_jobs, members, registry, room, web, workspace
from bridge.guard import guard


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        self.enterContext(common.use_context(common.AppContext(self.tmp, self.tmp)))
        self.enterContext(patch.object(room.agents, "prewarm"))
        self.addCleanup(self.close_rooms)

    def close_rooms(self):
        for active in room.rooms.all():
            room.rooms.unload(active.id)

    def test_nested_roots_restore_rooms_registry_and_worker_paths(self):
        first = room.rooms.create("first", participants=[])
        first_registry = registry.SPECS
        first_workers = members.broker.workers
        with tempfile.TemporaryDirectory() as other, common.use_context(common.AppContext(other, other)):
            self.assertEqual(room.rooms.listing(), [])
            self.assertIsNot(first_registry, registry.SPECS)
            self.assertIsNot(first_workers, members.broker.workers)
            self.assertEqual(guard.path, os.path.join(other, "claims.json"))
            self.assertEqual(room.MEET_DIR, os.path.join(other, "meetings"))
            thread = common.context_thread(target=room.set_last, args=("other",))
            thread.start()
            thread.join(3)
            self.assertEqual(Path(common.LAST_FILE).read_text().strip(), "other")
        self.assertEqual(room.last_room(), first.id)
        self.assertIs(first_registry, registry.SPECS)

    def test_eviction_waits_for_requests_and_recovers_outside_lock(self):
        store = room.rooms
        store.max_loaded = 1
        first = store.create("one", participants=[])
        with store.request_scope():
            self.assertIs(store.get(first.id), first)
            second = store.create("two", participants=[])
            self.assertFalse(first.closed)
            first.add_message("你", "retained")
            second.touched = first.touched + 1
        self.assertTrue(first.closed)
        with patch.object(detached_jobs, "collect_for_room", side_effect=lambda _: self.assertFalse(store.lock._is_owned())):
            new = store.get(first.id)
        self.assertIsNot(first, new)
        self.assertEqual(new.messages[-1]["text"], "retained")

    def test_record_undo_and_purge_release_shared_locks(self):
        r = room.rooms.create("steps", participants=[])

        def unlocked(*args):
            self.assertFalse(r.lock._is_owned())
            self.assertFalse(room.rooms.lock._is_owned())
            return "checkpoint"

        with patch.object(workspace, "git_dirs", return_value=(self.tmp, "")), \
             patch.object(workspace, "split_edits", return_value=(["a"], [])), \
             patch.object(workspace, "build_files", return_value=[{"path": "a", "st": "M", "nb": True}]), \
             patch.object(workspace, "files_text", return_value="steps"), \
             patch.object(workspace, "save_checkpoint", side_effect=unlocked) as save:
            seq = r.record_step("ai", "tree", ["a"], 1, 2, job_id="j")
            self.assertEqual(r.record_step("ai", "tree", ["a"], 1, 2, job_id="j"), seq)
            save.assert_called_once()
        with patch.object(workspace, "git_dirs", side_effect=lambda _: (unlocked(), "")) as dirs:
            self.assertFalse(r.undo_step(seq)[0])
            dirs.assert_called_once()
        self.assertTrue(room.trash_meeting(r.id)[0])
        with patch.object(workspace, "purge_refs", side_effect=unlocked) as purge:
            self.assertTrue(room.purge_meeting(r.id)[0])
            purge.assert_called_once()

    def test_recovery_after_reply_fsync_before_job_removal(self):
        r = room.rooms.create("replay", participants=[])
        r.add_message("ai", "only once", receipt=("detached:job_test", "job_test"))
        folder = Path(r.dir, "jobs")
        folder.mkdir()
        path = folder / "job_test.json"
        common.write_json(str(path), {"id": "job_test", "ai": "ai", "status": "done",
                                      "result": {"ok": True, "text": "only once"}})
        room.rooms.unload(r.id)
        with patch.object(detached_jobs, "_authorized_dispatch") as dispatch:
            recovered = room.rooms.get(r.id)
            dispatch.assert_not_called()
        self.assertFalse(path.exists())
        self.assertEqual([m["text"] for m in recovered.messages], ["only once"])

    def test_key_cache_invalidates_on_atomic_rotation_and_removal(self):
        path = Path(self.tmp, "contact_keys.json")
        with patch.object(members.devices, "worker_digest", return_value=None), \
             patch.object(members, "read_json", wraps=common.read_json) as read:
            for value in ("aaaa", "bbbb"):
                common.write_json(str(path), {"ai": value})
                for _ in range(4):
                    self.assertEqual(members.current_digest("ai"), value)
            path.unlink()
            self.assertIsNone(members.current_digest("ai"))
            self.assertEqual(read.call_count, 2)

    def test_snapshot_lock_key(self):
        lock = workspace.snapshot_lock(self.tmp)
        self.assertIs(lock, workspace.snapshot_lock(os.path.join(self.tmp, ".")))
        self.assertIsNot(lock, workspace.snapshot_lock(os.path.join(self.tmp, "sub")))

    def test_browser_headers_and_context_in_http_workers(self):
        room.rooms.create("isolation-test", participants=[])
        with web.ExclusiveServer(("127.0.0.1", 0), web.Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
            thread.start()
            try:
                base = "http://127.0.0.1:%d" % server.server_port
                for url in ("/", "/index.html", "/join", "/enroll"):
                    with urllib.request.urlopen(base + url, timeout=5) as response:
                        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
                        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                        policy = response.headers["Content-Security-Policy"]
                        self.assertIn("script-src 'self'", policy)
                        if url in ("/join", "/enroll"):
                            self.assertIn("'sha256-", policy)
                req = urllib.request.Request(base + "/api/rooms", headers={"X-RT-Token": web.RT_TOKEN})
                with urllib.request.urlopen(req, timeout=5) as response:
                    self.assertIn(b"isolation-test", response.read())
            finally:
                server.shutdown()
                thread.join(2)


if __name__ == "__main__":
    unittest.main()
