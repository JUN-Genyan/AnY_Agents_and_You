"""Read-only meeting directory and message log indexes."""
import json
import os
import stat
import sqlite3
import threading
from typing import Any

from . import common, room_sqlite
from .common import norm, is_archived, read_json


_scan_lock = threading.Lock()
_scan_cache: dict[tuple[str, str], tuple[tuple[int, ...], dict[str, Any] | None]] = {}


def _signature(path: str) -> tuple[int, int]:
    try:
        info = os.stat(path, follow_symlinks=False)
    except OSError:
        return (0, 0)
    # Opening a read-only WAL database can create an empty -wal. A zero
    # length file carries no committed state and must not churn the cache.
    return (info.st_size, info.st_mtime_ns) if stat.S_ISREG(info.st_mode) and info.st_size else (0, 0)


def scan(base, *, creation_index=None):
    out: list[dict[str, Any]] = []
    if not os.path.isdir(base):
        return out
    base_key = norm(base)
    seen = set()
    for name in os.listdir(base):
        folder = os.path.join(base, name)
        if os.path.islink(folder) or not common.in_dir(folder, base):
            continue
        p = room_sqlite.meta_path(folder)
        db = os.path.join(folder, room_sqlite.DB_NAME)
        # A committed change can exist only in WAL while projection is pending.
        sig = _signature(p) + _signature(db) + _signature(db + "-wal")
        if not any(sig) or (not sig[0] and os.path.lexists(p) and (os.path.islink(p) or not os.path.isfile(p))):
            continue
        seen.add(name)
        ckey = (base_key, name)
        with _scan_lock:
            hit = _scan_cache.get(ckey)
        if hit is not None and hit[0] == sig:
            entry = hit[1]
        else:
            try:
                m = room_sqlite.read_metadata(folder, projection=read_json(p))
            except (OSError, ValueError, sqlite3.Error) as error:
                common.get_logger(__name__).warning("Cannot read room metadata %s: %s", folder, error)
                continue
            if not isinstance(m, dict):
                entry = None
            else:
                st = m.get("status", "closed")
                entry = {"id": name, "title": m.get("title", name), "created": m.get("created", ""),
                         "status": st, "archived": is_archived(st), "workdir": m.get("workdir") or common.PROJECT,
                         "project": m.get("project", ""),
                         "standalone": bool(m.get("standalone")) and not (m.get("project") or ""),
                         "participants": m.get("participants", ["claude", "codex"]),
                         "dispatch_devices": [str(d) for d in (m.get("dispatch_devices") or []) if isinstance(d, str)],
                         "parent_id": (m.get("lineage") or {}).get("parent_id", ""),
                         "mode": m.get("mode", "discuss"), "_creation": m.get("_creation")}
            with _scan_lock:
                _scan_cache[ckey] = (sig, entry)
        if entry is not None:
            item = dict(entry)
            receipt = item.pop("_creation", None)
            if (creation_index is not None and isinstance(receipt, list) and len(receipt) == 2
                    and all(isinstance(part, str) for part in receipt)):
                creation_index[receipt[0]] = (name, receipt[1])
            if isinstance(item.get("participants"), list):
                item["participants"] = list(item["participants"])
            if isinstance(item.get("dispatch_devices"), list):
                item["dispatch_devices"] = list(item["dispatch_devices"])
            out.append(item)
    with _scan_lock:
        for k in [k for k in _scan_cache if k[0] == base_key and k[1] not in seen]:
            del _scan_cache[k]
    return out


_log_cache_lock = threading.Lock()
_log_cache: dict[str, tuple[tuple[Any, ...], int, int, str]] = {}   # 会议目录 -> (签名, 条数, 最后一条 → 用户 的编号, 最后一条的时间)


def log_stats(d):
    sig: tuple[Any, ...]
    db_path = os.path.join(d, room_sqlite.DB_NAME)
    db_sig = _signature(db_path)
    if db_sig != (0, 0):
        sig = ("db", db_sig, _signature(db_path + "-wal"))
        with _log_cache_lock:
            hit = _log_cache.get(d)
        if hit and hit[0] == sig:
            return hit[1:]
        try:
            n, last_tu, last_t = room_sqlite.stats(d)
            with _log_cache_lock:
                if len(_log_cache) >= 512 and d not in _log_cache:
                    del _log_cache[next(iter(_log_cache))]
                _log_cache[d] = (sig, n, last_tu, last_t)
            return n, last_tu, last_t
        except sqlite3.Error as error:
            common.get_logger(__name__).warning("Cannot read room index %s: %s", d, error)
    p = os.path.join(d, "log.jsonl")
    try:
        st = os.stat(p)
    except OSError:
        return 0, -1, ""
    sig = ("jsonl", st.st_size, st.st_mtime)
    with _log_cache_lock:
        hit = _log_cache.get(d)
    if hit and hit[0] == sig:
        return hit[1:]
    n, last_tu, last_t = 0, -1, ""
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                x = json.loads(line)
            except Exception:
                continue
            if x.get("to_user"):
                last_tu = n
            last_t = x.get("time", "")
            n += 1
    with _log_cache_lock:
        if len(_log_cache) >= 512 and d not in _log_cache:
            del _log_cache[next(iter(_log_cache))]
        _log_cache[d] = (sig, n, last_tu, last_t)
    return n, last_tu, last_t


def unique_name(base_dir, name):
    new, i = name, 1
    while os.path.exists(os.path.join(base_dir, new)):
        i += 1
        new = "%s_%d" % (name, i)
    return new
