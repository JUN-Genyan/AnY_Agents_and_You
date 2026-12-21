"""Recovery and portability invariants for the per-room SQLite repository."""
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bridge import common, data_export, room, room_sqlite as storage, workspace


class RoomDatabase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(common.use_context(common.AppContext(str(self.root), str(self.root))))
        self.enterContext(patch.object(room.agents, "prewarm"))
        self.addCleanup(self.close_rooms)
        self.folder = self.root / "meetings" / "legacy"
        self.folder.mkdir(parents=True)
        self.repo = storage.SQLiteRepository(str(self.folder))

    def close_rooms(self):
        for r in room.rooms.all():
            room.rooms.unload(r.id)

    def legacy(self, size):
        files = {"meeting.json": json.dumps({"title": "old", "participants": []}),
                 "log.jsonl": "broken\n" + "".join(json.dumps({"id": i, "speaker": "你", "text": f"内容 {i}"}) + "\n"
                                                   for i in range(size)),
                 "recalled.json": "[1]", "log.md": "my original notes"}
        for name, content in files.items():
            (self.folder / name).write_text(content, encoding="utf-8")
        return {k: (self.folder / k).read_bytes() for k in files}

    def test_legacy_reopen_unmodified_inputs_and_downgrade_export(self):
        original = self.legacy(4)
        with self.assertLogs("bridge.room_sqlite", level="WARNING") as logs:
            r = room.rooms.get("legacy")
        self.assertIn("line 1", "".join(logs.output))
        self.assertTrue(r.messages[1]["recalled"])
        r.add_message("你", "later", reply_to={"id": 0, "speaker": "你", "text": "内容 0"})
        r.recall_message(0, "你")
        r.board_op("你", "add", kind="todo", text="board text")
        r.rename("changed")
        room.rooms.unload(r.id)
        r = room.rooms.get("legacy")
        self.assertEqual((r.title(), len(r.messages), r.recalled), ("changed", 5, {0, 1}))
        self.assertEqual(r.messages[-1]["reply_to"]["text"], "消息已撤回")
        md = (self.folder / "log.md").read_text(encoding="utf-8")
        self.assertNotIn("内容 0", md)
        self.assertIn("board text", md)
        with self.repo.connection() as db:
            self.assertEqual(db.execute("SELECT content FROM originals").fetchone()[0], original.pop("log.md"))
            self.assertEqual(db.execute("SELECT line FROM migration_warnings").fetchall(), [(1,)])
        for name, raw in original.items():
            self.assertEqual((self.folder / name).read_bytes(), raw)
        archive = self.root / "backup.zip"
        data_export.build(str(archive))
        with zipfile.ZipFile(archive) as z:
            self.assertFalse(any("sqlite3" in n for n in z.namelist()))
            self.assertEqual(len(z.read("meetings/legacy/log.jsonl").splitlines()), 5)
            self.assertEqual(json.loads(z.read("meetings/legacy/recalled.json")), [1, 0])
            self.assertEqual(json.loads(z.read("meetings/legacy/meeting.json"))["title"], "changed")

    def test_ten_thousand_indexed_page(self):
        self.legacy(10_000)
        self.repo.initialize()
        start = time.perf_counter()
        for _ in range(10):
            page = self.repo.messages(9950, 50)
            self.assertEqual([row["id"] for row in page], list(range(9950, 10000)))
        elapsed = time.perf_counter() - start
        print("50-row page mean ms", round(elapsed * 100, 3))
        self.assertLess(elapsed, 3)
        self.assertEqual(self.repo.messages(9999)[0]["text"], "内容 9999")
        with self.repo.connection() as db:
            plan = db.execute("EXPLAIN QUERY PLAN SELECT payload FROM messages WHERE room_id=? AND id>=? ORDER BY id LIMIT 50",
                              (self.repo.rid, 9950)).fetchone()
            self.assertIn("SEARCH", plan[-1])
            for key, expected in [("foreign_keys", 1), ("synchronous", 2), ("busy_timeout", 5000)]:
                self.assertEqual(db.execute("PRAGMA " + key).fetchone()[0], expected)

    def test_process_dies_inside_transaction(self):
        self.repo.save({"title": "before"})
        code = """
import os, sys
from bridge.room_sqlite import SQLiteRepository
repo = SQLiteRepository(sys.argv[1])
with repo.transaction() as db:
    repo._message(db, {"id":0, "send_key":"detached:one", "send_digest":"one"})
    repo._recalls(db, [0])
    repo._state(db, {"steps":{"1":{"job_id":"one"}}})
    os._exit(7)
"""
        result = subprocess.run([sys.executable, "-c", code, str(self.folder)], cwd=ROOT)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(self.repo.messages(), [])
        with self.repo.connection() as db:
            for table in ("messages", "recalls", "steps", "receipts"):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_network_fallback_and_interrupted_projection(self):
        with patch.object(storage, "network_disk", return_value=True):
            self.repo.save({"title": "net"})
            with self.repo.connection() as db:
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            with patch.object(common, "atomic_writer", side_effect=OSError("disk full")), self.assertLogs("bridge.room_sqlite"):
                self.repo.append({"id": 0, "text": "committed"})
            other = storage.SQLiteRepository(str(self.folder))
            other.initialize()
            self.assertIn("committed", (self.folder / "log.md").read_text(encoding="utf-8"))

    def test_concurrent_requests_recalls_and_unique_steps(self):
        r = room.rooms.create("parallel", participants=[])
        def submit(i):
            result = r.send_once({"text": str(i % 8), "request_id": str(i % 8)}, "")
            r.store.messages(0, 5)
            return result[0]
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(submit, range(40))), [200] * 40)
            self.assertEqual(len(r.messages), 8)
            self.assertTrue(all(code == 200 for code, _ in pool.map(lambda i: r.recall_message(i % 3, "你"), range(12))))
        self.assertEqual(set(r.store.recalls()), {0, 1, 2})
        self.assertEqual(len(r.store.receipts()), 8)
        self.repo.save({"steps": {"1": {"job_id": "job", "files": [{"path": "a", "post": "abc"}]}}})
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.save({"steps": {"1": {"job_id": "job"}, "2": {"job_id": "job"}}})
        with self.repo.connection() as db:
            self.assertEqual(db.execute("SELECT post FROM step_files").fetchone()[0], "abc")

    def test_context_and_tracked_garbage_only(self):
        r = room.rooms.create("same", participants=[])
        with tempfile.TemporaryDirectory() as tmp, common.use_context(common.AppContext(tmp, tmp)):
            other = room.rooms.create("same", participants=[])
            other.add_message("你", "private")
            self.assertEqual(len(other.store.messages()), 1)
            room.rooms.unload(other.id)
        self.assertFalse(r.store.messages())
        keep, orphan = [Path(r.save_upload(name, io.BytesIO(b"abc").read, 3)) for name in ("a", "b")]
        old = keep.parent / "old"
        old.write_bytes(b"old")
        r.add_message("你", "keep", attachments=[room.make_attachment(str(keep))])
        r.store.collect_uploads()
        self.assertTrue(orphan.exists())
        r.store.collect_uploads(grace=0)
        self.assertTrue(keep.exists() and old.exists())
        self.assertFalse(orphan.exists())
        top = self.root / "gone"
        index = Path(workspace.snapshot_index(str(top)))
        index.touch()
        marker = Path(str(index) + ".repo")
        marker.write_text(str(top), encoding="utf-8")
        # Windows can round fresh filesystem timestamps ahead of time.time().
        expired = time.time() - 60
        for path in (index, marker):
            os.utime(path, (expired, expired))
        workspace.collect_snapshot_indexes(grace=0)
        self.assertFalse(index.exists())


if __name__ == "__main__":
    unittest.main()
