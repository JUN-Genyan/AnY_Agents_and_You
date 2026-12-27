"""One SQLite database per room. Never overwrite the legacy migration inputs."""
from __future__ import annotations

import ctypes
import json
import logging
import os
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import quote

from . import common

logger = logging.getLogger(__name__)
DB_NAME = "room.sqlite3"
SCHEMA = 1
DDL = """
CREATE TABLE room(room_id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
    meta TEXT NOT NULL, legacy INTEGER NOT NULL, migrated_at REAL NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1, exported INTEGER NOT NULL DEFAULT 0);
CREATE TABLE messages(room_id TEXT REFERENCES room, id INTEGER, payload TEXT NOT NULL,
    to_user INTEGER NOT NULL, stamp TEXT, PRIMARY KEY(room_id,id));
CREATE INDEX last_direct ON messages(room_id,to_user,id);
CREATE TABLE recalls(room_id TEXT REFERENCES room, id INTEGER, position INTEGER, PRIMARY KEY(room_id,id));
CREATE TABLE steps(room_id TEXT REFERENCES room, seq TEXT, job_id TEXT, payload TEXT,
    PRIMARY KEY(room_id,seq), UNIQUE(room_id,job_id));
CREATE TABLE step_files(room_id TEXT, seq TEXT, ordinal INTEGER, path TEXT, pre TEXT, post TEXT,
    PRIMARY KEY(room_id,seq,ordinal), FOREIGN KEY(room_id,seq) REFERENCES steps ON DELETE CASCADE);
CREATE TABLE receipts(room_id TEXT REFERENCES room, request_id TEXT, digest TEXT, message_id INTEGER,
    PRIMARY KEY(room_id,request_id), FOREIGN KEY(room_id,message_id) REFERENCES messages);
CREATE TABLE state(room_id TEXT REFERENCES room, kind TEXT, payload TEXT, PRIMARY KEY(room_id,kind));
CREATE TABLE uploads(room_id TEXT REFERENCES room, name TEXT, created REAL, size INTEGER,
    mtime INTEGER, referenced INTEGER, PRIMARY KEY(room_id,name));
CREATE TABLE jobs(room_id TEXT REFERENCES room, job_id TEXT, status TEXT, agent TEXT,
    PRIMARY KEY(room_id,job_id));
CREATE TABLE migration_warnings(line INTEGER PRIMARY KEY, reason TEXT);
CREATE TABLE originals(name TEXT PRIMARY KEY, content BLOB);
"""


def network_disk(path: Path) -> bool:
    if sys.platform == "win32":
        return path.anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4
    if sys.platform.startswith("linux"):
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as mounts:
            best, remote = -1, False
            for line in mounts:
                mount = Path(line.split()[4].replace("\\040", " "))
                if path.is_relative_to(mount) and len(mount.parts) > best:
                    best = len(mount.parts)
                    kind = line.split(" - ")[1].split()[0]
                    remote = kind.startswith(("nfs", "smb", "cifs", "fuse.", "9p", "ceph", "afs"))
            return remote
    if sys.platform == "darwin":
        # macOS statfs64: use the platform's local-filesystem flag through mount output.
        import subprocess
        for line in subprocess.check_output(["/sbin/mount"], text=True, timeout=3).splitlines():
            if " on " in line and " (" in line:
                mountpoint, flags = line.split(" on ", 1)[1].rsplit(" (", 1)
                if path.is_relative_to(mountpoint) and "local" not in flags:
                    return True
        return False
    return True


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def meta_path(directory):
    current = os.path.join(directory, ".meeting.current.json")
    return current if os.path.isfile(current) else os.path.join(directory, "meeting.json")


def read_metadata(directory, *, projection=None):
    """Read an unloaded room without importing legacy logs or exporting.

    A caller displaying the JSON index can use that projection when current.
    Read/modify/write callers omit it and always get the committed SQL value.
    """
    path = Path(directory) / DB_NAME
    if path.exists():
        if any(Path(str(path) + suffix).is_symlink() for suffix in ("", "-wal", "-shm", "-journal")):
            raise OSError("Refusing symlinked room database")
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA:
                row = db.execute("SELECT meta,revision=exported FROM room").fetchone()
                if not row:
                    raise ValueError("Missing room metadata")
                return projection if row[1] and isinstance(projection, dict) else json.loads(row[0])
            if version:
                raise ValueError(f"Unsupported room schema {version}")
    return projection if projection is not None else common.read_json(meta_path(directory))


class SQLiteRepository:
    def __init__(self, directory: str):
        self.root = Path(directory).resolve()
        self.path = self.root / DB_NAME
        self.rid = self.root.name
        self.ready = False

    @contextmanager
    def connection(self):
        if any(Path(str(self.path) + tail).is_symlink() for tail in ("", "-wal", "-shm", "-journal")):
            raise OSError("Refusing symlinked room database")
        if not self.path.exists():
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(self.path, isolation_level=None, timeout=5)) as db:
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            if not self.ready:
                try:
                    local = not network_disk(self.root)
                except Exception:
                    local = False
                if local:
                    try:
                        local = db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
                    except sqlite3.OperationalError:
                        local = False
                if not local:
                    db.execute("PRAGMA journal_mode=DELETE")
            yield db

    def initialize(self, meta=None):
        if self.ready:
            return True
        for filename in ("meeting.json", "log.md", "log.jsonl", "recalled.json", ".meeting.current.json"):
            if (self.root / filename).is_symlink():
                raise OSError("Refusing symlinked room state")
        with self.connection() as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    original = self.root / "meeting.json"
                    legacy = original.is_file()
                    if legacy:
                        meta = json.loads(original.read_text(encoding="utf-8-sig"))
                    if not isinstance(meta, dict):
                        return False
                    for statement in DDL.split(";"):
                        if statement.strip():
                            db.execute(statement)
                    db.execute("INSERT INTO room VALUES (?,?,?,?,?,1,0)",
                               (self.rid, SCHEMA, encode(meta), legacy, time.time()))
                    self._state(db, meta)
                    if legacy:
                        self._import(db)
                    if db.execute("PRAGMA foreign_key_check").fetchone():
                        raise ValueError("Invalid room relationships")
                    db.execute(f"PRAGMA user_version={SCHEMA}")
                elif version != SCHEMA:
                    raise ValueError(f"Unsupported room schema {version}")
                self.rid, pending = db.execute("SELECT room_id,revision!=exported FROM room").fetchone()
                if self._rebase_attachments(db):
                    db.execute("UPDATE room SET revision=revision+1")
                    pending = True
            if pending:
                self._try_export(db)
        self.ready = True
        return True

    def _rebase_attachments(self, db):
        """Repair a moved room once, retaining its stable SQL id and receipts."""
        if self.root.parent != Path(common.MEET_DIR).resolve():
            return False
        old = db.execute("SELECT payload FROM state WHERE room_id=? AND kind='attachment_dir'", (self.rid,)).fetchone()
        previous = json.loads(old[0]) if old else self.rid
        if previous == self.root.name:
            return False
        if not isinstance(previous, str) or os.path.basename(previous) != previous or previous in ("", ".", ".."):
            raise ValueError("Invalid previous attachment directory")
        from . import room

        old_dir = Path(common.MEET_DIR) / previous / "files"
        new_dir = self.root / "files"
        # Only rewrite direct children of the former room. Never look up
        # file contents in the old directory, which may belong to another room.
        rows = db.execute("SELECT id,payload FROM messages WHERE room_id=? AND instr(payload, '\"attachments\"')",
                          (self.rid,)).fetchall()
        for mid, payload in rows:
            message = json.loads(payload)
            changed = False
            for att in message.get("attachments") or []:
                if not isinstance(att, dict) or not isinstance(att.get("path"), str):
                    continue
                path = Path(room.abs_path(att))
                if path.parent != old_dir or path.name in ("", ".", ".."):
                    continue
                att["path"] = room._safe_relpath(str(new_dir / path.name), common.ATT_BASE)
                att["url"] = "/files/" + quote(f"{self.root.name}/files/{path.name}")
                changed = True
            if changed:
                db.execute("UPDATE messages SET payload=? WHERE room_id=? AND id=?", (encode(message), self.rid, mid))
        db.execute("INSERT OR REPLACE INTO state VALUES (?,?,?)", (self.rid, "attachment_dir", encode(self.root.name)))
        return True

    def _import(self, db):
        md = self.root / "log.md"
        if md.is_file() and not md.is_symlink():
            db.execute("INSERT INTO originals VALUES ('log.md',?)", (md.read_bytes(),))
        path = self.root / "log.jsonl"
        count = 0
        if path.is_file():
            with path.open("rb") as stream:
                for line, raw in enumerate(stream, 1):
                    if not raw.strip():
                        continue
                    try:
                        m = json.loads(raw)
                        if not isinstance(m, dict):
                            raise ValueError("expected message object")
                        m["id"] = count
                        self._message(db, m, importing=True)
                        count += 1
                    except (ValueError, UnicodeError) as exc:
                        logger.warning("Corrupt message %s line %d: %s", path, line, exc)
                        db.execute("INSERT INTO migration_warnings VALUES (?,?)", (line, str(exc)))
        recalls = self.root / "recalled.json"
        if recalls.is_file():
            order = json.loads(recalls.read_text(encoding="utf-8-sig"))
            if not isinstance(order, list):
                raise ValueError("Invalid recall list")
            self._recalls(db, order)
        for job in (self.root / "jobs").glob("job_*.json"):
            spec = common.read_json(str(job))
            if isinstance(spec, dict):
                self._job(db, job.stem, spec.get("status"), spec.get("ai"))
        if db.execute("SELECT count(*) FROM messages").fetchone()[0] != count:
            raise ValueError("Message count mismatch during migration")

    def _state(self, db, meta):
        db.execute("UPDATE room SET meta=?", (encode(meta),))
        db.executemany("INSERT OR REPLACE INTO state VALUES (?,?,?)",
                       [(self.rid, k, encode(meta.get(k))) for k in ("board", "debate")])
        db.execute("DELETE FROM steps")
        for seq, step in (meta.get("steps") or {}).items():
            db.execute("INSERT INTO steps VALUES (?,?,?,?)", (self.rid, seq, step.get("job_id") or None, encode(step)))
            db.executemany("INSERT INTO step_files VALUES (?,?,?,?,?,?)",
                           [(self.rid, seq, i, f.get("path"), f.get("pre"), f.get("post"))
                            for i, f in enumerate(step.get("files") or []) if isinstance(f, dict)])

    def _recalls(self, db, order):
        db.execute("DELETE FROM recalls")
        db.executemany("INSERT INTO recalls VALUES (?,?,?)",
                       [(self.rid, mid, pos) for pos, mid in enumerate(dict.fromkeys(order))])

    def _message(self, db, m, *, importing=False):
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?)",
                   (self.rid, m["id"], encode(m), bool(m.get("to_user")), m.get("time", "")))
        if m.get("send_key") and m.get("send_digest"):
            self._receipt(db, m["send_key"], m["send_digest"], m["id"], importing)
        for att in m.get("attachments") or []:
            if isinstance(att, dict):
                db.execute("UPDATE uploads SET referenced=1 WHERE name=?", (os.path.basename(att.get("path") or ""),))

    def _receipt(self, db, key, digest, mid, importing=False):
        # Legacy logs may contain duplicate deliveries. Keep every row and the last receipt.
        verb = "INSERT OR REPLACE" if importing else "INSERT"
        db.execute(verb + " INTO receipts VALUES (?,?,?,?)", (self.rid, key, digest, mid))
        if key.startswith("detached:"):
            db.execute("UPDATE jobs SET status='delivered' WHERE job_id=?", (key[9:],))

    def _job(self, db, jid, status, agent):
        db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?,?)", (self.rid, jid, status, agent))

    def job(self, jid, status, agent):
        if self.initialize():
            with self.connection() as db:
                self._job(db, jid, status, agent)

    def upload(self, path):
        self.initialize()
        info = os.stat(path)
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO uploads VALUES (?,?,?,?,?,0)",
                       (self.rid, os.path.basename(path), time.time(), info.st_size, info.st_mtime_ns))

    def collect_uploads(self, grace=7 * 86400):
        # Only collect files created by this version, never untracked legacy attachments.
        if not self.initialize():
            return
        folder = self.root / "files"
        if folder.is_symlink() or folder.resolve().parent != self.root:
            return
        with self.connection() as db, db:
            db.execute("BEGIN IMMEDIATE")
            for name, size, stamp in db.execute("SELECT name,size,mtime FROM uploads WHERE referenced=0 AND created<?",
                                                (time.time() - grace,)).fetchall():
                path = folder / name
                if name != os.path.basename(name) or path.is_symlink():
                    continue
                try:
                    info = path.stat()
                    if (info.st_size, info.st_mtime_ns) != (size, stamp):
                        continue
                    path.unlink()
                except FileNotFoundError:  # Expected: unlink succeeded before a previous interrupted commit.
                    pass
                db.execute("DELETE FROM uploads WHERE name=?", (name,))

    @contextmanager
    def transaction(self, *, strict_export=False):
        if not self.initialize():
            raise ValueError("Missing room")
        with self.connection() as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.execute("UPDATE room SET revision=revision+1")
            self._try_export(db, strict_export=strict_export)

    def _try_export(self, db, *, strict_export=False):
        try:
            self._export(db)
        except (OSError, sqlite3.Error):
            # The SQL commit already succeeded. Keep memory in sync, retry on reopen.
            logger.exception("Room projection pending for %s", self.path)
            if strict_export:
                raise

    def _export(self, db):
        # Serialize projection writers across processes. A crash leaves revision > exported.
        with db:
            db.execute("BEGIN IMMEDIATE")
            raw, legacy, pending = db.execute("SELECT meta,legacy,revision!=exported FROM room").fetchone()
            if not pending:
                return
            meta = json.loads(raw)
            from . import room
            room.write_json(str(self.root / (".meeting.current.json" if legacy else "meeting.json")), meta)
            recalled = {r[0] for r in db.execute("SELECT id FROM recalls")}
            with common.atomic_writer(str(self.root / "log.md")) as f:
                f.write("# %s\n\n创建于 %s\n\n" % (meta.get("title", ""), meta.get("created", "")))
                for item in meta.get("board") or []:
                    f.write("- [%s] %s\n" % ("x" if item.get("done") else " ", item.get("text", "")))
                for mid, payload in db.execute("SELECT id,payload FROM messages ORDER BY room_id,id"):
                    m = json.loads(payload)
                    f.write("### %s · %s%s\n" % (m.get("speaker", ""), m.get("time", ""), "（→ 用户）" if m.get("to_user") else ""))
                    if mid in recalled:
                        f.write("消息已撤回\n\n")
                        continue
                    f.write(str(m.get("text", "")) + "\n")
                    for att in m.get("attachments") or []:
                        if isinstance(att, dict):
                            f.write("附件：%s\n" % att.get("path", ""))
                    if reply := m.get("reply_to"):
                        text = "消息已撤回" if reply.get("id") in recalled else reply.get("text", "")
                        f.write("（回复 %s 的：%s）\n" % (reply.get("speaker", ""), text))
                    f.write("\n")
            db.execute("UPDATE room SET exported=revision")

    def metadata(self):
        if not self.path.exists() and not (self.root / "meeting.json").is_file():
            return None
        if not self.initialize():
            return None
        with self.connection() as db:
            return json.loads(db.execute("SELECT meta FROM room").fetchone()[0])

    def messages(self, since=0, limit=-1):
        self.initialize()
        with self.connection() as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM messages WHERE room_id=? AND id>=? ORDER BY id LIMIT ?", (self.rid, since, limit))]

    def recalls(self):
        self.initialize()
        with self.connection() as db:
            return [r[0] for r in db.execute("SELECT id FROM recalls ORDER BY position")]

    def receipts(self):
        self.initialize()
        with self.connection() as db:
            return {key: (digest, mid) for key, digest, mid in db.execute("SELECT request_id,digest,message_id FROM receipts")}

    def save(self, meta, *, strict_export=False):
        if not self.ready and not (self.root / "meeting.json").exists() and not self.path.exists():
            self.initialize(meta)
            return
        with self.transaction(strict_export=strict_export) as db:
            self._state(db, meta)

    def recall(self, order):
        with self.transaction() as db:
            self._recalls(db, order)

    def append(self, m, meta=None):
        with self.transaction() as db:
            if meta is not None:
                self._state(db, meta)
            self._message(db, m)

    def receipt(self, key, digest):
        with self.transaction() as db:
            self._receipt(db, key, digest, None)


def stats(directory):
    with closing(sqlite3.connect((Path(directory) / DB_NAME).as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("""SELECT COALESCE((SELECT max(id)+1 FROM messages WHERE room_id=r.room_id),0),
            COALESCE((SELECT max(id) FROM messages WHERE room_id=r.room_id AND to_user=1),-1),
            COALESCE((SELECT stamp FROM messages WHERE room_id=r.room_id ORDER BY id DESC LIMIT 1),'')
            FROM room r""").fetchone()
        return row or (0, -1, "")


def legacy_snapshot(directory):
    """Atomic downgrade snapshot. Never include private job files or raw DB sidecars."""
    path = Path(directory) / DB_NAME
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db, db:
        db.execute("BEGIN")
        return {
            "meeting.json": db.execute("SELECT meta FROM room").fetchone()[0],
            "log.jsonl": "".join(row[0] + "\n" for row in db.execute("SELECT payload FROM messages ORDER BY id")),
            "recalled.json": encode([r[0] for r in db.execute("SELECT id FROM recalls ORDER BY position")]),
        }
