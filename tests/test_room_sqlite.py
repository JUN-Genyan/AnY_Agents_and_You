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
from urllib.parse import unquote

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

    def test_workspace_retry_uses_receipt_even_if_another_message_arrives(self):
        from bridge import workspace_access

        r = room.rooms.create("workspace", participants=[])
        session = {"scope": "view_post", "source_installation": "laptop"}
        data = {"text": "first", "request_id": "send-once"}
        original_send = r.send_once

        def interleaved(*args, **kwargs):
            result = original_send(*args, **kwargs)
            r.add_message("你", "another message")
            return result

        with patch.object(workspace_access, "_get_visible_room", return_value=r):
            status, first = workspace_access.send_message(session, r.id, data)
            self.assertEqual(status, 200)
            self.assertFalse(first["deduplicated"])
            with patch.object(r, "send_once", side_effect=interleaved):
                status, second = workspace_access.send_message(session, r.id, data)
            self.assertEqual(status, 200)
            self.assertTrue(second["deduplicated"])
            self.assertEqual(first["message"]["id"], second["message"]["id"])
            self.assertEqual([m["text"] for m in r.messages], ["first", "another message"])

    def test_send_rejects_partial_attachment_sets_before_recording_a_receipt(self):
        r = room.rooms.create("files", participants=[])
        data = {"text": "check", "request_id": "files"}
        for invalid in ([{}] * 11, [{"path": "missing"}], "invalid"):
            self.assertEqual(r.send_once(dict(data, attachments=invalid), "")[0], 400)
            self.assertFalse(r.messages)
        self.assertEqual(r.send_once(data, "")[0], 200)

    def test_busy_export_does_not_undo_a_committed_send(self):
        r = room.rooms.create("busy", participants=[])
        data = {"text": "first", "request_id": "send-one"}
        with self.assertLogs("bridge.room_sqlite"), \
                patch.object(r.store, "_export", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertEqual(r.send_once(data, "")[0], 200)
        self.assertEqual(r.send_once(data, "")[0], 200)
        r.add_message("你", "second")
        self.assertEqual([m["text"] for m in r.messages], ["first", "second"])
        self.assertEqual([m["id"] for m in r.store.messages()], [0, 1])
        self.assertIn("first", (Path(r.dir) / "log.md").read_text(encoding="utf-8"))
        # Genuine pre-commit errors must still reach the caller.
        with patch.object(r.store, "_message", side_effect=sqlite3.OperationalError("write failed")), \
                self.assertRaises(sqlite3.OperationalError):
            r.add_message("你", "not committed")
        self.assertEqual(len(r.messages), 2)

    def test_pending_title_survives_unloaded_archive_and_project_move(self):
        r = room.rooms.create("original", participants=[])
        room.rooms.listing()  # prime the JSON index cache
        with patch.object(r.store, "_export", side_effect=OSError("disk full")), self.assertLogs("bridge.room_sqlite"):
            r.rename("saved")
        room.rooms.unload(r.id)
        self.assertEqual(next(x["title"] for x in room.rooms.listing() if x["id"] == r.id), "saved")
        self.assertEqual(room.set_archived(r.id, True), (True, ""))
        again = room.rooms.get(r.id)
        self.assertEqual((again.title(), again.meta["status"]), ("saved", "archived"))
        with patch.object(again.store, "_export", side_effect=OSError("disk full")), self.assertLogs("bridge.room_sqlite"):
            again.rename("latest")
        room.rooms.unload(again.id)
        self.assertTrue(room.rooms.move_project(r.id, "new-project")[0])
        meta = room.rooms.get(r.id).meta
        self.assertEqual((meta["title"], meta["project"]), ("latest", "new-project"))

    def test_restore_rebases_files_repeatedly_and_preserves_receipts(self):
        r = room.rooms.create("中文 同名 #", participants=[])
        attached = Path(r.save_upload("文 件.txt", io.BytesIO(b"first").read, 5))
        r.add_message("你", "original", attachments=[room.make_attachment(str(attached))], receipt=("req", "digest"))
        for _ in range(2):
            self.assertEqual(room.trash_meeting(r.id, cleanup=[]), (True, ""))
            # Occupy the old directory with a file of the exact same name.
            replacement = Path(r.dir) / "files"
            replacement.mkdir(parents=True)
            (replacement / attached.name).write_bytes(b"second")
            ok, error, new_id = room.restore_meeting(r.id)
            self.assertTrue(ok, error)
            self.assertNotEqual(new_id, r.id)
            folder = Path(common.MEET_DIR) / new_id
            snapshot = storage.legacy_snapshot(str(folder))
            item = json.loads(snapshot["log.jsonl"])["attachments"][0]
            self.assertEqual(unquote(item["url"]), f"/files/{new_id}/files/{attached.name}")
            self.assertEqual(Path(room.abs_path(item)).read_bytes(), b"first")
            self.assertIn(item["path"], (folder / "log.md").read_text(encoding="utf-8"))
            r = room.rooms.get(new_id)
            self.assertEqual(r.store.receipts()["req"], ("digest", 0))
            self.assertEqual(r.messages[0]["attachments"][0], item)

    def test_backslash_in_title_only_affects_display_text(self):
        title = r"项目\初稿"
        r = room.rooms.create(title, participants=[])
        self.assertRegex(r.id, common.ROOM_RE)
        self.assertNotIn("\\", r.id)
        room.rooms.unload(r.id)
        self.assertEqual(room.rooms.get(r.id).title(), title)

    @unittest.skipIf(os.name == "nt", "Backslash is a directory separator on Windows")
    def test_explicit_restore_recovers_an_old_invalid_linux_directory(self):
        name = r"旧\目录"
        directory = Path(common.MEET_DIR) / name
        directory.mkdir()
        storage.SQLiteRepository(str(directory)).save({"title": name, "participants": []})
        self.assertTrue(room.trash_meeting(name, cleanup=[])[0])
        ok, error, new_id = room.restore_meeting("旧目录")
        self.assertTrue(ok, error)
        self.assertEqual(room.rooms.get(new_id).title(), name)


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
