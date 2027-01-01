"""Room directories, leases, recovery and per-room repository."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from . import access, agents, app_settings, common, detached_jobs, devices, registry
from . import workspace as ws
from .common import (
    MODES,
    ROOM_RE,
    atomic_writer,
    get_logger,
    norm,
    read_json,
    ref_safe,
    safe_title,
)
from .guard import guard
from .room_history import log_stats, scan, unique_name
from .sse_hub import changed
from .room_sqlite import SQLiteRepository, meta_path, read_metadata

logger = get_logger(__name__)

if TYPE_CHECKING:
    from . import room as api


class Repository(Protocol):
    def metadata(self) -> dict | None: ...
    def messages(self, since: int = 0, limit: int = -1) -> list[dict]: ...
    def recalls(self) -> list[int]: ...
    def save(self, meta: dict, *, strict_export: bool = False) -> None: ...
    def recall(self, order: list[int]) -> None: ...
    def append(self, m: dict, meta: dict | None = None) -> None: ...
    def receipts(self) -> dict: ...
    def receipt(self, key: str, digest: str) -> None: ...
    def upload(self, path: str) -> None: ...
    def collect_uploads(self) -> None: ...
    def job(self, jid: str, status: str, agent: str) -> None: ...


def repository(directory: str) -> Repository:
    return SQLiteRepository(directory)


def _persist(path, value):
    if os.path.basename(path) == "meeting.json":
        repository(os.path.dirname(path)).save(value, strict_export=True)
    else:
        from . import room
        room.write_json(path, value)


def meeting_sessions(m):
    """一场会议用过的全部会话 id：{ai: [id, ...]}（当前的 + 压缩续接换下来的旧的）。"""
    out: dict[str, list[str]] = {}
    if not isinstance(m, dict):
        return out
    keys = list(common.AIS)
    for k in m:
        if isinstance(k, str) and k.endswith("_session"):
            aid = k[:-8]
            if aid and aid not in keys:
                keys.append(aid)
    old = m.get("old_sessions")
    if isinstance(old, dict):
        for aid in old:
            if isinstance(aid, str) and aid and aid not in keys:
                keys.append(aid)
    for a in keys:
        ss = [m.get(a + "_session")] + list(((old or {}).get(a)) or [])
        ss.extend(slot.get("sessions", {}).get(a) for slot in m.get("branch_slots", {}).values())
        ids = [v for i, v in enumerate(ss) if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}", v)
               and v not in ss[:i]]
        if ids or (a + "_session") in m:     # 这场会议用过的才列（老会议没有新 agent 的字段）
            out[a] = ids
    return out


MAX_LOADED_ROOMS = 24


class CreationConflict(ValueError):
    """The client must not reuse an in-flight request for different settings."""


def creation_receipt(actor: str, data: dict) -> tuple[str, str] | None:
    if "request_id" not in data:
        return None
    request = data["request_id"]
    if not isinstance(request, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request):
        raise ValueError("无效的创建编号")
    # Deliberately exclude approval secrets and transport fields.
    settings = {key: data[key] for key in ("title", "project", "project_id", "workspace", "workdir",
                "announcement", "mode", "permissions", "participants") if key in data}
    key = hashlib.sha256(json.dumps([actor, request]).encode()).hexdigest()
    return key, hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()


class Rooms:
    """读进内存的会议（打开过的、外部发过言的）。会议在这里才会跑 AI；没读进来的只是磁盘上的目录。"""

    def __init__(self):
        self.lock = threading.RLock()
        self.loaded = {}
        self._requests = threading.local()
        self.max_loaded = MAX_LOADED_ROOMS
        self._creations: dict[str, tuple[str, str]] | None = None

    @contextmanager
    def request_scope(self):
        """Hold every room resolved by this request until its last write finishes."""
        previous = getattr(self._requests, "held", None)
        held: set[api.Room] = set()
        self._requests.held = held
        try:
            yield
        finally:
            self._requests.held = previous
            with self.lock:
                for r in held:
                    r._leases -= 1
                evicted = self._collect_evict()
            for r in evicted:
                r.close(release_guard=False)

    def _pin(self, room):
        held = getattr(self._requests, "held", None)
        if held is not None and room not in held:
            held.add(room)
            room._leases += 1

    def _collect_evict(self, keep=None):
        """需在持有 self.lock 时调用；挑选超限的最久未用空闲会议并从 loaded 移除，由调用方在锁外关闭。"""
        cap = max(1, int(getattr(self, "max_loaded", MAX_LOADED_ROOMS)))
        evicted: list[api.Room] = []
        if len(self.loaded) <= cap:
            return evicted
        for k, cand in sorted(self.loaded.items(), key=lambda kv: kv[1].touched):
            if len(self.loaded) <= cap:
                break
            if k == keep:
                continue
            with cand.lock:
                if cand._leases or cand.busy_for() or not cand.jobs.empty():
                    continue
                cand.closed = True
                self.loaded.pop(k, None)
            evicted.append(cand)
        return evicted

    def get(self, rid: str) -> api.Room | None:
        """读进来（已经在就直接给）。没有这场会议返回 None。"""
        from . import room as api
        if not rid or not ROOM_RE.match(rid) or os.path.basename(rid) != rid or rid in (".", ".."):
            return None
        evicted = []
        with self.lock:
            r = self.loaded.get(rid)
            if r is not None and not r.closed:
                r.touched = time.time()
                self._pin(r)
                return r
            d = os.path.join(common.MEET_DIR, rid)
            store = repository(d)
            if os.path.islink(d) or not api.in_dir(d, common.MEET_DIR):
                return None
            try:
                m = store.metadata()
            except (ValueError, OSError, sqlite3.Error):
                logger.exception("Failed loading room %s, original files retained", rid)
                return None
            if not isinstance(m, dict):
                return None
            msgs = store.messages()
            r = api.Room(rid, d, api.fix_meta(m), msgs, store=store)
            r._recovering = True
            self._pin(r)
            self.loaded[rid] = r
            evicted = self._collect_evict(keep=rid)
        for cand in evicted:
            cand.close(release_guard=False)
        try:
            detached_jobs.collect_for_room(r)
            detached_jobs.reconcile_interrupted(r)
            try:
                with r.lock:
                    if not r.closed:
                        store.collect_uploads()
            except OSError as exc:
                logger.warning("Upload maintenance failed for %s: %s", rid, exc)
        finally:
            with r.lock:
                r._recovering = False
        return r

    def all(self) -> list[api.Room]:
        with self.lock:
            return list(self.loaded.values())

    def device_dispatch_map(self) -> dict[str, list[str]]:
        """Return {device_id: [room_id, ...]} across active rooms without evicting loaded rooms."""
        out: dict[str, list[str]] = {}
        with self.lock:
            loaded = dict(self.loaded)
        for row in scan(common.MEET_DIR):
            rid = row["id"]
            room = loaded.get(rid)
            if room is not None:
                with room.lock:
                    devs = list(room.meta.get("dispatch_devices", []))
            elif isinstance(row.get("dispatch_devices"), list):
                devs = list(row["dispatch_devices"])
            else:
                meta = read_metadata(os.path.join(common.MEET_DIR, rid))
                raw = meta.get("dispatch_devices", []) if isinstance(meta, dict) else []
                devs = [str(d) for d in raw if isinstance(d, str)]
            for dev in devs:
                out.setdefault(dev, []).append(rid)
        return out

    def set_device_dispatch(self, device_id: str, room_ids) -> list[str]:
        """Synchronize dispatch authorization for device_id across existing rooms."""
        want = set(room_ids)
        currently_allowed = set(self.device_dispatch_map().get(device_id, []))
        known_ids = {row["id"] for row in scan(common.MEET_DIR)}
        for rid in known_ids:
            if (rid in want) != (rid in currently_allowed):
                room = self.get(rid)
                if room is not None:
                    room.set_device_dispatch(device_id, rid in want)
        return sorted(rid for rid in known_ids if rid in want)

    def creation_result(self, receipt: tuple[str, str] | None, *, lookup=False) -> str | None:
        if receipt is None:
            return None
        key, digest = receipt
        with self.lock:
            if self._creations is None:
                index: dict[str, tuple[str, str]] = {}
                # A delayed retry must not recreate a room the user trashed.
                # Active entries win if a restored room was renamed.
                scan(common.TRASH_DIR, creation_index=index)
                scan(common.MEET_DIR, creation_index=index)
                self._creations = index
            hit = self._creations.get(key)
            if not hit:
                return None
            name, original = hit
            if not lookup and digest != original:
                raise CreationConflict("该创建编号已用于其他配置，请先核对已创建的会话")
            directory = os.path.join(common.MEET_DIR, name)
            if (not os.path.isdir(directory) or os.path.islink(directory)
                    or (read_metadata(directory) or {}).get("_creation") != [key, original]):
                raise CreationConflict("原会话已移除，请核对会话列表和回收站")
            return name

    def create(self, title, ann="", wd=None, project="", participants=None, permissions=None, standalone=False,
               *, mode=None, receipt: tuple[str, str] | None = None):
        """建一场新的。别的会议照常跑，不受影响。返回 Room。"""
        from . import room as api
        now = datetime.now()
        title = (title or "").strip() or "会议"
        meta = api.default_meta(title, ann, wd)
        if mode is not None and (not isinstance(mode, str) or mode not in MODES):
            raise ValueError("请选择仅讨论或干活模式")
        initial_mode = mode or app_settings.get("default_room_mode")
        if receipt:
            meta["_creation"] = list(receipt)
        if initial_mode in MODES:
            meta["mode"] = initial_mode
            meta["mode_seen"] = {a: initial_mode for a in meta.get("mode_seen", {})}
        meta["project"] = project
        if standalone and not project:
            meta["standalone"] = True
        default_devices = devices.default_dispatch_ids()
        if default_devices:
            meta["dispatch_devices"] = default_devices
        if participants is not None:
            meta["participants"] = list(participants)
        if permissions is not None:
            if error := api.member_permissions_error(meta["participants"], permissions):
                raise ValueError(error)
        defaults = {a: (registry.get(a) or {}).get("default_permissions") or {} for a in meta["participants"]}
        if participants is not None or permissions is not None or any(defaults.values()):
            meta["permissions"] = {
                a: access.normalize_member_permissions(
                    a, (permissions or {}).get(a, {}),
                    defaults=access.normalize_member_permissions(a, defaults[a]),
                )
                for a in meta["participants"]
            }
            meta["files_perm_v2"] = True   # 新房按新默认/显式选择落定，不走存量迁移
        evicted = []
        with self.lock:
            existing = self.creation_result(receipt)
            if existing:
                prior = self.get(existing)
                if prior is None:
                    raise CreationConflict("无法读取原会话，请先核对会话列表")
                return prior
            os.makedirs(common.MEET_DIR, exist_ok=True)
            name = unique_name(common.MEET_DIR, "%s_%s" % (now.strftime("%Y-%m-%d_%H%M"), safe_title(title)))
            d = os.path.join(common.MEET_DIR, name)
            os.mkdir(d)
            try:
                os.mkdir(os.path.join(d, "files"))
                store = repository(d)
                # One initial SQL transaction for the receipt, roster and room.
                store.save(meta)
                r = api.Room(name, d, meta, [], store=store)
            except Exception:
                # Only the new directory we just reserved, before publication.
                shutil.rmtree(d, ignore_errors=True)
                raise
            if receipt and self._creations is not None:
                self._creations[receipt[0]] = (name, receipt[1])
            changed()
            self._pin(r)
            self.loaded[name] = r
            evicted = self._collect_evict(keep=name)
        for cand in evicted:
            cand.close(release_guard=False)
        set_last(name)
        return r

    def unload(self, rid):
        with self.lock:
            r = self.loaded.pop(rid, None)
        if r is not None:
            r.close()
        return r

    def listing(self):
        """全部会议（不含回收站），带状态。归档的沉到底部。"""
        with self.lock:
            loaded = dict(self.loaded)
        out = []
        for x in scan(common.MEET_DIR):
            r = loaded.get(x["id"])
            if r is not None:
                out.append(r.summary())
                continue
            n, last_tu, last_t = log_stats(os.path.join(common.MEET_DIR, x["id"]))
            x.update({"loaded": False, "running": [], "queued": 0, "count": n, "last_to_user": last_tu, "last_time": last_t})
            out.append(x)
        out.sort(key=lambda x: (x["created"], x["id"]), reverse=True)
        out.sort(key=lambda x: x["archived"])   # 稳定排序：归档的沉到底部
        return out

    def move_project(self, rid, project_id):
        """Change the room's project without rebinding its native sessions or workdir."""
        with self.lock:
            row = next((item for item in scan(common.MEET_DIR) if item["id"] == rid), None)
            if row is None:
                return False, "没有这场会议"
            r = self.loaded.get(rid)
            if r is None:
                path = os.path.join(common.MEET_DIR, rid, "meeting.json")
                meta = read_metadata(os.path.dirname(path))
                if not isinstance(meta, dict):
                    return False, "无法读取会话设置"
                updated = {**meta, "project": project_id}
                if project_id:
                    updated.pop("standalone", None)
                repository(os.path.dirname(path)).save(updated)
            else:
                with r.lock:
                    updated = {**r.meta, "project": project_id}
                    if project_id:
                        updated.pop("standalone", None)
                        r.meta.pop("standalone", None)
                    r.store.save(updated)
                    r.meta["project"] = project_id
            return True, ""

    def busy_rooms(self):
        return [r for r in self.all() if r.busy_for()]




def _rooms() -> Rooms:
    store: Rooms = common.app_context().service("Rooms", Rooms)
    return store



def room_title_of(rid):
    r = _rooms().loaded.get(rid)
    if r is not None:
        return r.title()
    m = read_metadata(os.path.join(common.MEET_DIR, rid)) or {}
    return m.get("title") or rid


def steps_in_repo(top):
    """同一个仓库里所有会议记下的步（已加载的用内存，其他读最新存储）。返回 [(会议号, 步)]。"""
    from . import room as api
    out, seen = [], set()
    # 已发布的 steps 映射和记录不再原地修改。调用者可能持有自己的 Room.lock，
    # 这里也不拿 Rooms.lock，因为加载会议时会持有它检查其他会议是否空闲。
    for r in _rooms().loaded.copy().values():
        seen.add(r.id)
        if api.in_dir(r.workdir(), top):
            out += [(r.id, s) for s in r.meta["steps"].values()]
    for x in scan(common.MEET_DIR):
        if x["id"] in seen or not api.in_dir(x["workdir"], top):
            continue
        m = read_metadata(os.path.join(common.MEET_DIR, x["id"])) or {}
        out += [(x["id"], s) for s in (m.get("steps") or {}).values() if isinstance(s, dict)]
    return out


def last_room():
    try:
        with open(common.LAST_FILE, encoding="utf-8") as f:
            rid = f.read().strip()
    except OSError:
        return None
    return rid if rid and os.path.isfile(os.path.join(common.MEET_DIR, rid, "meeting.json")) else None


def set_last(rid):
    from . import room as api
    try:
        os.makedirs(common.LOG_DIR, exist_ok=True)
        with atomic_writer(common.LAST_FILE) as f:
            f.write(rid or "")
    except OSError as error:
        api.logger.warning("Failed writing last room marker %s: %s", common.LAST_FILE, error)


def set_archived(rid, on):
    """归档 / 取消归档：只改标记。返回 (ok, 错误)。"""
    with _rooms().lock:
        if rid not in [x["id"] for x in scan(common.MEET_DIR)]:
            return False, "没有这场会议"
        st = "archived" if on else "open"
        r = _rooms().loaded.get(rid)
        if r is not None:
            with r.lock:
                r.meta["status"] = st
                r.save_meta()
        else:
            p = os.path.join(common.MEET_DIR, rid, "meeting.json")
            m = read_metadata(os.path.dirname(p))
            if not isinstance(m, dict):
                return False, "无法读取会话设置"
            m["status"] = st
            repository(os.path.dirname(p)).save(m)
            changed()
    return True, ""


def _tag_ref_name(d, orig):
    """目录改名前，把存档点引用用的名字记在 meeting.json 里，彻底删除时才找得到。"""
    m = read_metadata(d)
    if not isinstance(m, dict):
        raise ValueError("无法读取会话设置")
    if not m.get("ref_name"):
        m["ref_name"] = ref_safe(orig)
        repository(d).save(m)


def _move_meeting(src_base, dst_base, name):
    """name 必须是 src_base 服务端列表里的目录名；两头都要落在各自目录内。返回新目录名。"""
    from . import room as api
    if os.path.basename(name or "") != name or name not in [x["id"] for x in scan(src_base)]:
        raise ValueError("没有这场会议")
    src = os.path.join(src_base, name)
    if not api.in_dir(src, src_base) or norm(os.path.dirname(src)) != norm(src_base):
        raise ValueError("路径不安全")
    os.makedirs(dst_base, exist_ok=True)
    # Older Linux builds allowed backslashes in titles but rejected the
    # resulting room id on lookup. An explicit restore can repair that id.
    candidate = name if ROOM_RE.fullmatch(name) else safe_title(name)
    new = unique_name(dst_base, candidate)
    dst = os.path.join(dst_base, new)
    if not api.in_dir(dst, dst_base):
        raise ValueError("路径不安全")
    _tag_ref_name(src, name)
    shutil.move(src, dst)
    if norm(dst_base) == norm(common.MEET_DIR):
        try:
            # Rebase message links before the room can be listed or exported.
            if repository(dst).metadata() is None:
                raise ValueError("无法读取会话设置")
        except Exception:
            if not os.path.lexists(src):
                shutil.move(dst, src)
            raise
    changed(name, revoke="room")
    return new


def remove_contact(pid):
    """Detach a contact everywhere before removing it; keep historical messages."""
    from . import acp, connections, members
    from . import room as api
    with _rooms().lock, ExitStack() as locks:
        affected = [r for r in _rooms().loaded.values() if pid in r.meta.get("participants", [])]
        for r in sorted(affected, key=lambda item: item.id):
            locks.enter_context(r.lock)
        locks.enter_context(access.LOCK)
        busy = [r.title() for r in affected if r.busy_for(pid) or r.meta.get("handed_off", {}).get(pid) or
                r.meta.get("execution", {}).get(pid, {}).get("phase", "ready") != "ready"]
        if busy:
            return False, "此联系人还有任务或会话交接未结束：" + "、".join(busy)
        spec = registry.get(pid)
        if not spec:
            return False, "联系人不存在"
        updates = []
        for base in (common.MEET_DIR, common.TRASH_DIR):
            for row in scan(base):
                path = os.path.join(base, row["id"], "meeting.json")
                loaded = _rooms().loaded.get(row["id"]) if base == common.MEET_DIR else None
                old = copy.deepcopy(loaded.meta if loaded is not None else read_metadata(os.path.dirname(path)) or {})
                if pid not in old.get("participants", []):
                    continue
                new = copy.deepcopy(old)
                new["participants"] = [member for member in old["participants"] if member != pid]
                from . import group_semantic, task_branches
                group_semantic.remove_owner(new, pid)
                task_branches.invalidate(new, permissions=True)
                new.pop("task_waits", None)
                new.pop("compact_checkpoints", None)
                new["perm_rev"] = new.get("perm_rev", 0) + 1
                for key in ("permissions", "execution", "instruction_seen", "guest_discussion", "agent_policies", "user_policies"):
                    if isinstance(new.get(key), dict):
                        new[key].pop(pid, None)
                updates.append((path, old, new, loaded))
        key_path = os.path.join(common.LOG_DIR, "contact_keys.json")
        old_keys = read_json(key_path) or {}
        if pid in old_keys:
            new_keys = dict(old_keys)
            new_keys.pop(pid)
            updates.append((key_path, old_keys, new_keys, None))
        written = []
        try:
            for path, old, new, _loaded in updates:
                written.append((path, old))
                _persist(path, new)
            devices.forget_agent_binding(pid)
            ok, message = registry.remove_agent(pid)
            if not ok:
                for path, old in reversed(written):
                    _persist(path, old)
                return False, message
        except (OSError, sqlite3.Error):
            for path, old in reversed(written):
                _persist(path, old)
            raise
        changed(revoke="guest", identity=pid)
        for _path, _old, new, loaded in updates:
            if loaded is not None:
                loaded.meta = new
                with api.keys_lock:
                    common.app_context().keys.pop(loaded.keys.pop(pid, ""), None)
                try:
                    guard.release((loaded.id, pid))
                    for branch in loaded.meta.get("branches", {}):
                        guard.release((loaded.id, pid, branch))
                except OSError as error:
                    api.logger.warning("Contact %s removed but claim persistence failed: %s", pid, error)
                try:
                    acp.stop(loaded, pid)
                except OSError as error:
                    api.logger.warning("Contact %s removed but ACP cleanup failed: %s", pid, error)
    # Broker operations must run after room/credential locks are released.
    members.broker.stop_standby(pid)
    try:
        connections.forget(pid)
    except OSError as error:
        api.logger.warning("Contact %s removed but connection cache cleanup failed: %s", pid, error)
    return True, ""


def _room_has_handed_off_agent(m):
    return any(bool(v) for v in ((m or {}).get("handed_off") or {}).values())


def _unused_sessions(meta, exclude_dir=None):
    """Return (unused_sids, shared_pairs) excluding sessions still referenced by other rooms."""
    sids = meeting_sessions(meta)
    used: set[tuple[str, str]] = set()
    excluded = norm(exclude_dir) if exclude_dir else ""
    for base in (common.MEET_DIR, common.TRASH_DIR):
        for x in scan(base):
            room_dir = os.path.join(base, x["id"])
            if excluded and norm(room_dir) == excluded:
                continue
            mm = read_metadata(room_dir) or {}
            for a, ss in meeting_sessions(mm).items():
                used.update((a, v) for v in ss)
    shared = [(a, v) for a, ss in sids.items() for v in ss if (a, v) in used]
    unused = {a: [v for v in ss if (a, v) not in used] for a, ss in sids.items()}
    return unused, shared


def trash_meeting(rid, cleanup=None):
    """移进回收站。这场会议的 AI 在跑时不行（别的会议在跑没关系）。若无成员交给终端运行，同时清理各 Agent 端会话。"""
    from . import room as api
    with _rooms().lock:
        r = _rooms().loaded.get(rid)
        if r is not None and r.busy_for():
            return False, "这场会议的 AI 还在回复，等它们说完再删"
        if rid not in [x["id"] for x in scan(common.MEET_DIR)]:
            return False, "没有这场会议"
        if r is not None:
            _rooms().unload(rid)
        else:
            guard.release_room(rid)
        try:
            new = _move_meeting(common.MEET_DIR, common.TRASH_DIR, rid)
        except Exception as e:
            return False, str(e)
        d = os.path.join(common.TRASH_DIR, new)
        m = repository(d).metadata() or {}
        m["trashed_at"] = time.time()
        try:
            repository(d).save(m)
        except OSError as error:
            api.logger.debug("failed stamping trash time for %s: %s", new, error)
        title = m.get("title") or new
        handed_off = _room_has_handed_off_agent(m)
        sids, shared = ({}, []) if handed_off else _unused_sessions(m, exclude_dir=d)
    if last_room() is None:
        set_last("")
    if not handed_off and any(sids.values()):
        if cleanup is None:
            common.context_thread(target=delete_sessions, args=(title, sids), name="trash-session-cleanup").start()
        else:
            cleanup.extend(delete_sessions(title, sids))
    elif cleanup is not None and shared:
        cleanup.extend({"room": title, "ai": a, "session": v, "status": "shared", "message": "其他会话仍在使用，已保留"}
                       for a, v in shared)
    return True, ""


def cleanup_expired_trash(cleanup=None):
    """Purge trash older than the host-configured retention period.

    Legacy entries without a trash timestamp are stamped first, so enabling the
    policy never silently deletes pre-existing trash before its first grace period.
    """
    from . import room as api
    try:
        days = int(app_settings.get("trash_retention_days") or 0)
    except (TypeError, ValueError):
        days = 0
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    purged = 0
    for row in scan(common.TRASH_DIR):
        name = row.get("id") or ""
        d = os.path.join(common.TRASH_DIR, name)
        m = read_metadata(d, projection=read_json(meta_path(d)))
        if not isinstance(m, dict):
            continue
        try:
            trashed_at = float(m.get("trashed_at") or 0)
        except (TypeError, ValueError):
            trashed_at = 0
        if not trashed_at:
            m = read_metadata(d)
            if not isinstance(m, dict):
                continue
            m["trashed_at"] = time.time()
            try:
                repository(d).save(m)
            except OSError as error:
                api.logger.debug("failed backfilling trash time for %s: %s", name, error)
            continue
        if trashed_at > cutoff:
            continue
        try:
            ok, msg = purge_meeting(name, cleanup)
        except Exception as error:
            ok, msg = False, str(error)
        if ok:
            purged += 1
        else:
            api.logger.warning("failed purging expired trash %s: %s", name, msg)
    return purged


def list_trash():
    cleanup_expired_trash()
    out = scan(common.TRASH_DIR)
    out.sort(key=lambda x: (x["created"], x["id"]), reverse=True)
    return out


def restore_meeting(name):
    with _rooms().lock:
        try:
            new = _move_meeting(common.TRASH_DIR, common.MEET_DIR, name)
            _rooms()._creations = None
        except Exception as e:
            return False, str(e), None
    return True, "", new


def purge_all(cleanup=None):
    """清空回收站。返回 (ok, 错误)。"""
    for n in [x["id"] for x in scan(common.TRASH_DIR)]:
        ok, msg = purge_meeting(n, cleanup)
        if not ok:
            return False, msg
    return True, ""


def purge_meeting(name, cleanup=None):
    """彻底删除回收站里的一场。返回 (ok, 错误)。"""
    from . import room as api
    with _rooms().lock:
        item = next((x for x in scan(common.TRASH_DIR) if x["id"] == name), None)
        if os.path.basename(name or "") != name or not item:
            return False, "回收站里没有这场会议"
        d = os.path.join(common.TRASH_DIR, name)
        if not api.in_dir(d, common.TRASH_DIR) or norm(os.path.dirname(d)) != norm(common.TRASH_DIR):
            return False, "路径不安全"
        m = repository(d).metadata() or {}
        ref_name = m.get("ref_name") or ref_safe(name)
        wd = m.get("workdir") or common.PROJECT
        handed_off = _room_has_handed_off_agent(m)
        raw_sids = meeting_sessions(m)
        shutil.rmtree(d)
        title = m.get("title") or name
        sids, shared = ({}, []) if handed_off else _unused_sessions(m)
    try:
        if os.path.isdir(wd):
            ws.purge_refs(ref_name, wd)
    except Exception as error:
        api.logger.debug("purge_refs failed for room %s (%s): %s", ref_name, wd, error)
    if handed_off:
        if cleanup is not None:
            cleanup.extend({"room": title, "ai": a, "session": v, "status": "handed_off",
                            "message": "已有 Agent 交给终端运行，已保留"}
                           for a, ss in raw_sids.items() for v in ss)
        return True, ""
    if cleanup is not None:
        cleanup.extend({"room": title, "ai": a, "session": v, "status": "shared", "message": "其他会话仍在使用，已保留"}
                       for a, v in shared)
    if any(sids.values()):
        if cleanup is None:
            common.context_thread(target=delete_sessions, args=(title, sids), daemon=True).start()
        else:
            cleanup.extend(delete_sessions(title, sids))
    return True, ""


def delete_sessions(title, sids):
    """删除会议后在后台删各 AI 的会话，返回清理结果列表。"""
    results = []
    for agent_id, ids in (sids or {}).items():
        if not ids:
            continue
        spec = registry.get(agent_id) or {}
        drv = spec.get("driver") or agent_id
        bins = [str(b).lower() for b in (spec.get("bin") or ())]
        is_opencode = agent_id == "opencode" or any(os.path.basename(b) in ("opencode", "opencode.exe", "opencode.cmd") for b in bins)
        is_agy = agent_id == "antigravity" or any(os.path.basename(b) in ("agy", "agy.exe", "agy.cmd") for b in bins)
        has_custom_del = isinstance((spec.get("session_ops") or {}).get("delete"), list) and bool((spec.get("session_ops") or {}).get("delete"))
        for sid in ids:
            try:
                if drv == "claude" or agent_id == "claude":
                    n = agents.delete_claude_session(sid)
                    status, message = ("deleted", "已删除 %d 项" % n) if n else ("missing", "本机没找到")
                elif drv == "codex" or agent_id == "codex":
                    ok, why = agents.delete_codex_thread(sid)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                elif is_opencode:
                    ok, why = agents.delete_opencode_session(sid, spec)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                elif is_agy:
                    ok, why = agents.delete_agy_session(sid, spec)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                elif drv == "bridge" and (spec.get("capabilities") or {}).get("delete_session"):
                    ok, why = agents.delete_bridge_session(sid, spec)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                elif has_custom_del:
                    ok, why = agents.delete_custom_cli_session(sid, spec)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                else:
                    status = "manual"
                    message = "无清理接口，需要在 Agent 端手动清理"
            except Exception as error:
                status, message = "failed", "没删成（%s）" % error
            results.append({"room": title, "ai": agent_id, "session": sid, "status": status, "message": message})
    return results
