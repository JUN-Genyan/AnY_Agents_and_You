# -*- coding: utf-8 -*-
"""Detached CLI job runner & dialogue collector.

AnY acts as a meeting room and conversation collector; closing or restarting
can optionally detach or terminate in-flight local CLI agent jobs depending on
runtime shutdown policy. Each CLI turn runs in its own process group that writes
live status and final parsed results to `<room_dir>/jobs/<job_id>.json`. When
AnY reopens (or while it stays open), it collects completed replies and
reattaches to still-running jobs.
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
import time
from typing import Any, Callable

from . import access, agents, common, drivers, execution, guard, pal, registry
from .common import HERE, get_logger, mode_key, now_str, read_json, write_json

logger = get_logger(__name__)

DETACH_DRIVERS = frozenset({"cli", "codex", "claude", "acp", "http", "bridge"})
_shutting_down = threading.Event()
_collect_lock = threading.Lock()


def begin_shutdown() -> None:
    """Signal AnY watchers to detach cleanly without killing running CLI workers."""
    _shutting_down.set()


def reset_shutdown() -> None:
    _shutting_down.clear()


def is_shutting_down() -> bool:
    return _shutting_down.is_set()


def should_detach(room: Any, ai: str, current_caller: Any) -> bool:
    if os.environ.get("ROUNDTABLE_DETACHED_CLI", "1") == "0":
        return False
    if current_caller is not drivers.call:
        return False
    if room is None or not getattr(room, "dir", ""):
        return False
    if execution.remote(room, ai):
        return False
    spec = registry.get(ai) or {}
    drv = spec.get("driver") or ""
    return drv in DETACH_DRIVERS


def jobs_dir(room_dir: str) -> str:
    return os.path.join(room_dir, "jobs")


pid_alive = pal.pid_alive
_launch_lock = threading.Lock()
_workers: dict[str, subprocess.Popen] = {}
_collecting: set[str] = set()


def read_job(path: str) -> dict[str, Any] | None:
    """Overlay parent-owned metadata, including legacy inline PID/status."""
    data = read_json(path)
    if not isinstance(data, dict):
        return None
    if not data.get("pid"):
        data["pid"] = read_json(path + ".pid", 0)
    if os.path.exists(path + ".cancel"):
        data["status"] = "cancelled"
    return data


def _remove_job(path: str) -> None:
    # Remove payload first so a failed deletion never resurrects a cancelled job.
    if not os.path.basename(path).startswith("job_") or not path.endswith(".json"):
        return
    for suffix in ("", ".pid", ".cancel"):
        try:
            os.unlink(path + suffix)
        except FileNotFoundError:
            continue
        except OSError as error:
            logger.warning("Failed to clean job %s: %s", path, error)
            return


def _pending_job(path: str) -> dict[str, Any] | None:
    with _launch_lock:
        data = read_job(path)
        if data and data.get("status") in ("collected", "cancelled"):
            if data.get("status") == "collected" or not pid_alive(data.get("pid") or 0):
                _remove_job(path)
            return None
        return data


def kill_pid_tree(pid: int) -> None:
    pal.kill_pid_tree(pid)


def _worker_cmd(job_path: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "detached-job", job_path]
    return [sys.executable, "-m", "bridge.detached_jobs", job_path]


def _detach_popen_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "cwd": HERE,
    }
    if sys.platform == "win32":
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    return kwargs


def spawn_job(
    room: Any,
    ai: str,
    prompt: str,
    sid: str | None,
    images: list[str],
    mode: str,
    *,
    upto: int,
    ver: int,
    pre_tree: str | None,
    t0: float,
    raw_snapshot: bool = False,
    model_revision: str = "",
    source: int | None = None,
    dispatch: dict[str, Any] | None = None,
    execution_id: str | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> str:
    """Persist job spec to disk and launch a detached worker process. Returns job_path."""
    jdir = jobs_dir(room.dir)
    os.makedirs(jdir, exist_ok=True)
    job_id = "job_" + secrets.token_hex(8)
    job_path = os.path.join(jdir, job_id + ".json")
    mo_m, mo_e = room.effective_models(ai)
    room_meta = getattr(room, "meta", None) or {}
    driver = (registry.get(ai) or {}).get("driver") or ""
    claude_enabled_plugins = None
    session_named = False
    if driver == "claude" or ai == "claude":
        cfg = (room_meta.get("tools") or {}).get("claude") or agents.default_tools("claude")
        wd = room.workdir()
        plugs = agents._cached(("cplug", wd), lambda: agents.claude_plugins(wd))
        claude_enabled_plugins = {p["id"]: agents.plugin_on(p, cfg) for p in plugs}
        for pid_k, on in (cfg.get("plugins") or {}).items():
            claude_enabled_plugins.setdefault(pid_k, on)
        session_named = bool(sid and agents.named.get(("claude", sid)) == room.session_name())
    payload: dict[str, Any] = {
        "id": job_id,
        "execution_id": execution_id,
        "room_id": room.id,
        "branch_id": room.meta.get("branch_id", ""),
        "room_dir": room.dir,
        "ai": ai,
        "mode": mode,
        "prompt": prompt,
        "sid": sid or "",
        "images": list(images or ()),
        "workdir": room.workdir(),
        "title": room.title(),
        "session_name": room.session_name(),
        "goal": room.goal(),
        "model": mo_m,
        "effort": mo_e,
        "instructions": room.system_instructions(ai, mode),
        "tools": (room_meta.get("tools") or {}).get(ai) or agents.default_tools(ai),
        "execution": {ai: execution._stored(execution.binding(room, ai))},
        "permissions": access.permissions(room, ai) if "permissions" in room_meta else None,
        "claude_enabled_plugins": claude_enabled_plugins,
        "session_named": session_named,
        "bridge_key": room.keys.get(ai, ""),
        "upto": upto,
        "ver": ver,
        "pre_tree": pre_tree,
        "snapshot_excluded": getattr(pre_tree, "excluded", None),
        "raw_snapshot": raw_snapshot,
        "t0": t0,
        "model_revision": model_revision,
        "source_message": source,
        "dispatch": dispatch,
        "status": "starting",
        "pid": 0,
        "live": "",
        "live_time": "",
        "live_tool": "",
        "live_details": "",
        "live_answer": "",
        "live_answer_item": "",
        "result": None,
        "created_at": time.time(),
    }
    worker_env = dict(os.environ, ANY_DETACHED_WORKER="1")
    worker_env["ROUNDTABLE_LOG_DIR"] = str(getattr(common, "LOG_DIR", "") or getattr(registry, "LOG_DIR", ""))
    with _launch_lock:
        if cancelled and cancelled():
            return ""
        write_json(job_path, payload)
        try:
            if getattr(room, "store", None):
                room.store.job(job_id, "starting", ai)
            proc = subprocess.Popen(_worker_cmd(job_path), env=worker_env, **_detach_popen_kwargs())
        except OSError:
            _remove_job(job_path)
            raise
        # Reap exited children even when watchers detach (kill(pid, 0) sees zombies).
        _workers[job_path] = proc

        def reap():
            proc.wait()
            with _launch_lock:
                _workers.pop(job_path, None)

        common.context_thread(target=reap, daemon=True, name="reap-" + job_id).start()
        try:
            write_json(job_path + ".pid", proc.pid)
        except OSError as error:
            # The worker also publishes its PID when it starts.
            logger.warning("Failed to save worker PID: %s", error)
    return job_path


def wait_for_job(
    job_path: str,
    *,
    on_live: Any = None,
    is_cancelled: Any = None,
    poll_interval: float = 0.25,
) -> tuple[str, dict[str, Any] | None]:
    """Wait until job finishes, is cancelled, worker dies, or AnY begins shutting down.

    Returns (state, job_data) where state is one of:
    'done' | 'detached' | 'cancelled' | 'collected' | 'dead'.
    """
    last_live = ""
    last_tool = ""
    last_answer_item = ""
    last_answer = ""
    startup_deadline = time.time() + 15.0
    while True:
        if is_shutting_down():
            return "detached", read_job(job_path)
        if is_cancelled and is_cancelled():
            return "cancelled", read_job(job_path)
        data = read_job(job_path)
        if not isinstance(data, dict):
            return ("collected" if not os.path.exists(job_path) else "dead"), None
        status = data.get("status")
        if on_live:
            live_tool = str(data.get("live_tool") or "")
            if live_tool and live_tool != last_tool:
                last_tool = live_tool
                on_live({"tool": live_tool})
            live_text = str(data.get("live") or "")
            if live_text and live_text != last_live:
                last_live = live_text
                on_live({"live": live_text})
            ans_item = str(data.get("live_answer_item") or "")
            ans_text = str(data.get("live_answer") or "")
            if ans_text and (ans_item, ans_text) != (last_answer_item, last_answer):
                if ans_item == last_answer_item and ans_text.startswith(last_answer):
                    delta = ans_text[len(last_answer):]
                else:
                    delta = ans_text
                last_answer_item, last_answer = ans_item, ans_text
                if delta:
                    on_live({"answer_item": ans_item, "answer_delta": delta})
        if status == "done":
            return "done", data
        if status in ("collected", "cancelled"):
            return status, data
        pid = int(data.get("pid") or 0)
        if (pid and not pid_alive(pid)) or (not pid and time.time() > startup_deadline):
            # Re-read once to avoid race with final write before process exit.
            data2 = read_job(job_path)
            if isinstance(data2, dict) and data2.get("status") in ("done", "cancelled", "collected"):
                return data2["status"], data2
            if not data2 and not os.path.exists(job_path):
                return "collected", None
            if time.time() > startup_deadline or status == "running":
                return "dead", data2 if isinstance(data2, dict) else data
        time.sleep(poll_interval)


def cancel_jobs(room: Any, targets: list[str] | None = None, *, source: int | None = None, confirmations=None) -> int:
    """Explicitly cancel and terminate detached jobs for targets (user clicked Stop)."""
    room_dir = getattr(room, "dir", None)
    if not room_dir:
        return 0
    jdir = jobs_dir(room_dir)
    if not os.path.isdir(jdir):
        return 0
    with _launch_lock:
        return _cancel_jobs(jdir, targets, source, confirmations)


def _cancel_jobs(jdir: str, targets: list[str] | None, source: int | None, confirmations=None) -> int:
    wanted = set(targets) if targets is not None else None
    killed = 0
    for name in sorted(os.listdir(jdir)):
        if not name.startswith("job_") or not name.endswith(".json"):
            continue
        path = os.path.join(jdir, name)
        data = read_job(path)
        if not isinstance(data, dict):
            continue
        if data.get("status") not in ("starting", "running"):
            continue
        if wanted is not None and data.get("ai") not in wanted:
            continue
        if source is not None and data.get("source_message") != source:
            dispatch = data.get("dispatch")
            if not isinstance(dispatch, dict) or not any(dispatch.get(k) == source for k in
                    ("parent_message_id", "retry_message_id", "wait_message_id", "wait_source")):
                continue
        pid = int(data.get("pid") or 0)
        write_json(path + ".cancel", True)
        # Never signal a PID read from a stale job file. After a restart the
        # detached worker watches its own cancellation marker.
        child = _workers.get(path)
        if child is not None and child.pid == pid and child.poll() is None:
            kill_pid_tree(child.pid)
        if confirmations is not None and pid:
            until = time.monotonic() + 1.5
            while pid_alive(pid) and time.monotonic() < until:
                time.sleep(.03)
            if not pid_alive(pid):
                confirmations.add(data.get("ai"))
        killed += 1
    return killed


def cancel_all(rooms: Any) -> int:
    """Cancel and terminate active detached CLI worker processes across all rooms."""
    killed = 0
    for room in rooms or ():
        try:
            killed += cancel_jobs(room)
        except OSError as error:
            logger.debug("Failed cancelling detached jobs for room %s: %s", getattr(room, "id", "?"), error)
    return killed


def has_active_jobs(room: Any) -> bool:
    jdir = jobs_dir(room.dir)
    if not os.path.isdir(jdir):
        return False
    for name in os.listdir(jdir):
        if not name.startswith("job_") or not name.endswith(".json"):
            continue
        data = read_job(os.path.join(jdir, name))
        if isinstance(data, dict) and data.get("status") in ("starting", "running"):
            pid = int(data.get("pid") or 0)
            if pid and pid_alive(pid):
                return True
    return False


def _authorized_dispatch(room, data):
    from . import devices
    if data.get("branch_id", "") != room.meta.get("branch_id", ""):
        return None
    mode = data.get("mode") or room.mode()
    try:
        context = (access.DispatchContext.restore(data["dispatch"]) if data.get("dispatch")
                   else room.dispatch_context(data.get("source_message"), mode))
    except (KeyError, TypeError, ValueError):
        return None
    if context is None or context.recalled(room.recalled) or access.can_dispatch(room, context, data.get("ai") or ""):
        return None
    if mode == "work":
        path = room.workdir()
        if (os.path.normcase(os.path.realpath(data.get("workdir") or path)) != os.path.normcase(os.path.realpath(path))
                or not devices.dispatch_work_allowed(context.devices(), path)):
            return None
    return context.limited(mode)


def apply_job_result(room: Any, job_path: str, data: dict[str, Any], *, was_stopped: bool = False) -> bool:
    """Atomically claim a finished job and apply its reply/state into `room`."""
    with _collect_lock:
        fresh = read_job(job_path)
        if not fresh or fresh.get("status") != "done" or job_path in _collecting:
            return False
        _collecting.add(job_path)
    try:
        applied = _apply_result(room, fresh, was_stopped)
        if applied:
            if getattr(room, "store", None) and fresh.get("id") and not room.closed:
                room.store.job(fresh["id"], "collected", fresh.get("ai", ""))
            _remove_job(job_path)
        return applied
    finally:
        with _collect_lock:
            _collecting.discard(job_path)


def _apply_result(room: Any, data: dict[str, Any], was_stopped: bool) -> bool:
    ai = data.get("ai") or ""
    mode = data.get("mode") or room.mode()
    res = data.get("result") or {}
    ok = bool(res.get("ok"))
    out = str(res.get("text") or "")
    new_sid = res.get("sid") or data.get("sid") or None
    edits = res.get("edits") or []
    ctx = res.get("ctx")
    upto = int(data.get("upto", -1))
    ver = int(data.get("ver", 0))
    pre_tree = data.get("pre_tree")
    if pre_tree and isinstance(data.get("snapshot_excluded"), list):
        from .workspace import SnapshotTree
        pre_tree = SnapshotTree(pre_tree, data["snapshot_excluded"])
    raw_snapshot = data.get("raw_snapshot") is True
    t0 = float(data.get("t0") or time.time())
    t1 = float(data.get("finished_at") or time.time())
    source = data.get("source_message")
    job_id = str(data.get("id") or "")
    execution_id = data.get("execution_id") or ""
    receipt = ("detached:" + job_id, job_id) if job_id else None

    def save_step():
        if pre_tree is not None:
            return room.record_step(ai, pre_tree, edits, t0, t1, raw_snapshot=raw_snapshot, job_id=job_id,
                                    execution_id=execution_id)
        return None

    if receipt:
        with room.lock:
            delivered = receipt[0] in room.send_receipts
        if delivered:
            # A crash can leave the job between the durable reply and cleanup.
            save_step()
            return True
    from . import group_dispatch as group
    with room.lock:
        context = _authorized_dispatch(room, data)
        row = next((r for r in room.meta.get("execution_log", [])
                    if r["execution_id"] == data.get("execution_id")), None)
        rejected = (was_stopped or context is None or ai in room.state.get("stopped", ()) or source in room.recalled
                    or bool(data.get("execution_id") and (not row or row["result"] == "rejected")))
        group.finish(room, row, "completed" if ok else "failed",
                     "rejected" if rejected else "accepted", res.get("usage"))
    if rejected:
        save_step()
        return True

    from . import model_catalog
    if res.get("acp_config_options"):
        model_catalog.record_acp_options(room, ai, res["acp_config_options"])
    if res.get("acp_config_accepted"):
        model_catalog.accepted(
            room,
            ai,
            str(data.get("model_revision") or "") or model_catalog.request_id(room, ai),
            "ACP 配置接口已确认",
        )
    model_catalog.result(room, ai, str(data.get("model_revision") or ""), ok, out, new_sid)

    if ok:
        if res.get("allowed_send_paths") and hasattr(room, "allow_send_paths"):
            room.allow_send_paths(res["allowed_send_paths"])
        if ai == "claude" and new_sid and data.get("session_name"):
            agents.named[("claude", new_sid)] = data["session_name"]
        with room.lock:
            room.meta[ai + "_session"] = new_sid
            room.meta["last_seen"][ai] = max(int(room.meta["last_seen"].get(ai, -1)), upto)
            room.meta["announcement_seen"][ai] = ver
            room.meta["mode_seen"][ai] = mode_key(mode)
            room.meta.setdefault("instruction_seen", {})[ai] = room.instruction_signature(ai, mode)
            room.meta["returned"][ai] = False
            if isinstance(ctx, dict) and ctx.get("used"):
                room.meta["ctx"][ai] = ctx
            room.save_meta()
            room.state["chain"] += 1
        save_step()
        room.handle_message(ai, out, source=source, dispatch=context, receipt=receipt, execution_id=execution_id)
    else:
        if new_sid and new_sid != data.get("sid"):
            with room.lock:
                room.meta[ai + "_session"] = new_sid
                room.save_meta()
        step = save_step()
        if was_stopped:
            room.add_message("系统", out or ("%s 被你打断了" % ai), receipt=receipt)
        else:
            room.add_turn_failure(ai, out or ("%s 后台任务失败" % ai), mode, source, step, receipt=receipt,
                                  dispatch=context, execution_id=execution_id)
        return True

    if receipt:
        with room.lock:
            if receipt[0] not in room.send_receipts and not room.closed:
                room.store.receipt(*receipt)
                room.send_receipts[receipt[0]] = (receipt[1], None)
    return True


def reconcile_interrupted(room: Any) -> None:
    """Release interrupted, non-resumable runs without retrying or declaring success."""
    outstanding = set()
    folder = jobs_dir(room.dir)
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name.startswith("job_") and name.endswith(".json"):
                data = read_job(os.path.join(folder, name))
                if data and data.get("status") in {"starting", "running", "done"}:
                    outstanding.add(data.get("execution_id"))
    with room.lock:
        dirty = False
        for row in room.meta.get("execution_log", ()):
            if (row.get("result") == "pending" and row.get("execution_id") not in outstanding
                    and row["member_session_id"] not in room.state["running"]):
                row.update(result="rejected", execution="unknown", interrupted=True)
                dirty = True
        if dirty:
            room.save_meta()


def collect_for_room(room: Any) -> int:
    """Collect finished detached jobs for `room` and reattach watchers for running ones."""
    jdir = jobs_dir(room.dir)
    if not os.path.isdir(jdir):
        return 0
    collected = 0
    for name in sorted(os.listdir(jdir)):
        if not name.startswith("job_") or not name.endswith(".json"):
            continue
        path = os.path.join(jdir, name)
        data = _pending_job(path)
        if not isinstance(data, dict):
            continue
        status = data.get("status")
        if status == "done":
            if apply_job_result(room, path, data):
                collected += 1
        elif status in ("starting", "running"):
            source = data.get("source_message")
            if source in room.recalled:
                cancel_jobs(room, source=source)
                continue
            pid = int(data.get("pid") or 0)
            if pid and pid_alive(pid):
                _reattach_watcher(room, path, data)
            else:
                # Re-check in case worker just finished
                fresh = read_job(path)
                if isinstance(fresh, dict) and fresh.get("status") == "done":
                    if apply_job_result(room, path, fresh):
                        collected += 1
                elif isinstance(fresh, dict) and fresh.get("status") in ("starting", "running"):
                    _remove_job(path)
                    ai = fresh.get("ai") or "AI"
                    room.add_turn_failure(ai, "%s 之前的后台任务已意外退出，未返回结果。" % ai,
                                          fresh.get("mode") or room.mode(), fresh.get("source_message"))
    return collected


_reattached: set[str] = set()
_reattach_lock = threading.Lock()


def _reattach_watcher(room: Any, job_path: str, data: dict[str, Any]) -> None:
    with _reattach_lock:
        if job_path in _reattached:
            return
        _reattached.add(job_path)
    ai = data.get("ai") or ""
    source = data.get("source_message")

    def watch() -> None:
        try:
            with room.ai_lock(ai):
                with room.turn_ready:
                    room.turn_ready.wait_for(lambda: ai not in room.interrupting)
                    context = _authorized_dispatch(room, data)
                    row = next((r for r in room.meta.get("execution_log", ())
                                if r.get("execution_id") == data.get("execution_id")), None)
                    if row and row.get("result") == "rejected":
                        cancel_jobs(room, [ai], source=source)
                        return
                    if source in room.recalled or context is None:
                        cancel_jobs(room, [ai], source=source)
                        return
                    if ai not in room.state["running"]:
                        room.state["running"].append(ai)
                    room.turn_sources[ai] = source
                    room.turn_dispatch[ai] = context
                    live_entry: dict[str, Any] = {
                        "text": data.get("live") or "",
                        "time": data.get("live_time") or "",
                        "since": float(data.get("t0") or time.time()),
                    }
                    if data.get("live_tool"):
                        live_entry["last_tool"] = data["live_tool"]
                    if data.get("live_details"):
                        live_entry["details"] = data["live_details"]
                    if data.get("live_answer"):
                        live_entry["answer"] = data["live_answer"]
                    if data.get("live_answer_item"):
                        live_entry["answer_item"] = data["live_answer_item"]
                    if row:
                        room.state.setdefault("active_executions", {})[ai] = row
                        live_entry["turn"] = row["execution_id"]
                    room.live[ai] = live_entry
                try:
                    state, final_data = wait_for_job(
                        job_path,
                        on_live=lambda rr: room.push_live(ai, rr),
                        is_cancelled=lambda: ai in room.state["stopped"] or room.turn_recalled(ai),
                    )
                    if state == "done" and isinstance(final_data, dict):
                        with room.lock:
                            was_stopped = ai in room.state["stopped"]
                            room.state["stopped"].discard(ai)
                        apply_job_result(room, job_path, final_data, was_stopped=was_stopped)
                    elif state == "dead" and isinstance(final_data, dict):
                        _remove_job(job_path)
                        room.add_message("系统", "%s 后台任务意外退出，未返回结果。" % ai)
                finally:
                    with room.turn_ready:
                        if ai in room.state["running"]:
                            room.state["running"].remove(ai)
                        room.turn_sources.pop(ai, None)
                        room.turn_dispatch.pop(ai, None)
                        room.state["stopped"].discard(ai)
                        room.live.pop(ai, None)
                        room.state.get("active_executions", {}).pop(ai, None)
                        room.turn_ready.notify_all()
                    guard.guard.release_turn(guard.owner(room, ai))
        finally:
            with _reattach_lock:
                _reattached.discard(job_path)

    common.context_thread(target=watch, daemon=True, name="reattach-" + (data.get("id") or ai)).start()


def recover_all(rooms_store: Any) -> int:
    """Scan all rooms on disk at AnY startup and collect any pending detached jobs."""
    total = 0
    for row in rooms_store.listing():
        rid = row.get("id")
        if not rid:
            continue
        # Check jobs dir directly via common.MEET_DIR to avoid loading idle rooms with no jobs.
        jdir = jobs_dir(os.path.join(common.MEET_DIR, rid))
        if not os.path.isdir(jdir):
            continue
        has_pending = False
        for name in os.listdir(jdir):
            if not name.startswith("job_") or not name.endswith(".json"):
                continue
            d = _pending_job(os.path.join(jdir, name))
            if isinstance(d, dict) and d.get("status") in ("starting", "running", "done"):
                has_pending = True
                break
        if has_pending:
            r = rooms_store.get(rid)
            if r is not None:
                total += collect_for_room(r)
    return total


# ===================== Detached Worker Runtime =====================

class _DetachedRoomProxy:
    """Minimal Room-compatible proxy used inside the detached worker process."""

    def __init__(self, job: dict[str, Any], job_path: str):
        self.id = job.get("room_id") or ""
        self._workdir = job.get("workdir") or common.PROJECT
        self._title = job.get("title") or self.id
        self._session_name = job.get("session_name") or ""
        self._goal = job.get("goal") or ""
        self._mode = job.get("mode") or "discuss"
        self._model = job.get("model") or ""
        self._effort = job.get("effort") or ""
        self._instructions = job.get("instructions") or ""
        ai = job.get("ai") or ""
        self.keys = {ai: job.get("bridge_key") or ""}
        meta: dict[str, Any] = {
            "branch_id": job.get("branch_id", ""),
            "tools": {ai: job.get("tools") or agents.default_tools(ai)},
            "execution": dict(job.get("execution") or {}),
        }
        if job.get("sid"):
            meta[ai + "_session"] = job.get("sid")
        if isinstance(job.get("permissions"), dict):
            meta["permissions"] = {ai: dict(job["permissions"])}
        self.meta = meta
        self.precomputed_claude_plugins = job.get("claude_enabled_plugins")
        self.allowed_send_paths: list[str] = []
        self.acp_config_options: list[dict[str, Any]] | None = None
        self.acp_config_accepted = False
        self.procs: dict[str, Any] = {}
        self.codex = None
        self.ctx: dict[str, Any] | None = None
        self._job_path = job_path
        self._last_live_write = 0.0
        self._live_lock = threading.Lock()
        self._live_text = ""
        self._live_tool = ""
        self._live_details = ""
        self._live_latest = ""
        self._live_answer = ""
        self._live_answer_item = ""
        self._live_time = ""

    def workdir(self) -> str:
        return self._workdir

    def title(self) -> str:
        return self._title

    def session_name(self) -> str:
        return self._session_name

    def goal(self) -> str:
        return self._goal

    def mode(self) -> str:
        return self._mode

    def effective_models(self, _ai: str) -> tuple[str, str]:
        return self._model, self._effort

    def system_instructions(self, _ai: str, _mode: str | None = None) -> str:
        return self._instructions

    def allow_send_paths(self, paths: list[str]) -> None:
        for path in paths or ():
            s = str(path or "").strip()
            if s and s not in self.allowed_send_paths:
                self.allowed_send_paths.append(s)

    def record_acp_options(self, options: list[dict[str, Any]]) -> None:
        self.acp_config_options = list(options)

    def note_acp_accepted(self) -> None:
        self.acp_config_accepted = True

    def note_ctx(self, _ai: str, res: dict[str, Any]) -> None:
        from .group_dispatch import usage
        self.usage = usage(res.get("turn_usage"))
        used = res.get("ctx_used")
        raw_ratio = res.get("ctx_ratio")
        ratio = min(1.0, float(raw_ratio)) if isinstance(raw_ratio, (int, float)) and not isinstance(raw_ratio, bool) and raw_ratio > 0 else None
        if used or ratio is not None:
            entry: dict[str, Any] = {"used": int(used) if used else 0, "window": res.get("ctx_win"), "time": now_str()}
            if ratio is not None:
                entry["ratio"] = round(ratio, 4)
            self.ctx = entry

    def push_live(self, _ai: str, res: dict[str, Any]) -> None:
        if not isinstance(res, dict):
            return
        urgent = False
        changed = False
        with self._live_lock:
            if "answer_delta" in res:
                item = str(res.get("answer_item") or "")
                delta = str(res.get("answer_delta") or "")
                urgent = item != self._live_answer_item
                previous = self._live_answer if not urgent else ""
                updated = (previous + delta)[-12000:]
                if urgent or updated != self._live_answer:
                    self._live_answer_item = item
                    self._live_answer = updated
                    self._live_time = now_str()
                    changed = True
            else:
                t = res.pop("live", None)
                tool = res.pop("tool", None)
                if tool and (title := str(tool).strip()[:300]) and title != self._live_tool:
                    self._live_tool = title
                    self._live_details = (self._live_details + ("\n\n" if self._live_details else "") + title)[-12000:]
                    self._live_latest = ""
                    self._live_text = title
                    self._live_time = now_str()
                    urgent = True
                    changed = True
                if t and (txt := str(t).strip()):
                    if txt != self._live_latest:
                        previous = self._live_details
                        if self._live_latest and txt.startswith(self._live_latest):
                            previous = previous[:-len(self._live_latest)]
                        self._live_details = (previous + ("\n\n" if previous else "") + txt)[-12000:]
                        self._live_latest = txt
                    self._live_text = txt if len(txt) <= 400 else txt[:400] + "…"
                    self._live_time = now_str()
                    changed = True
            if not changed:
                return
            now = time.time()
            if not urgent and now - self._last_live_write < 0.35:
                return
            self._last_live_write = now
            cur = read_json(self._job_path)
            if isinstance(cur, dict) and cur.get("status") == "running":
                cur["live"] = self._live_text
                cur["live_time"] = self._live_time
                cur["live_tool"] = self._live_tool
                cur["live_details"] = self._live_details
                cur["live_answer"] = self._live_answer
                cur["live_answer_item"] = self._live_answer_item
                write_json(self._job_path, cur)


def run_worker(job_path: str) -> int:
    """Entry point executed inside the detached worker process."""
    registry.ensure()
    job = read_job(job_path)
    if not isinstance(job, dict):
        return 2
    if job.get("status") != "starting":
        return 0
    job["pid"] = os.getpid()
    job["status"] = "running"
    job["started_at"] = time.time()
    write_json(job_path, job)
    if os.path.exists(job_path + ".cancel"):
        return 0

    ai = job.get("ai") or ""
    prompt = job.get("prompt") or ""
    sid = job.get("sid") or None
    images = list(job.get("images") or ())
    mode = job.get("mode") or "discuss"
    def observe_stop():
        while os.path.exists(job_path):
            if os.path.exists(job_path + ".cancel"):
                kill_pid_tree(os.getpid())
                return
            time.sleep(.25)

    common.context_thread(target=observe_stop, daemon=True, name="worker-stop").start()
    proxy = _DetachedRoomProxy(job, job_path)
    if job.get("session_named") and sid and proxy.session_name():
        agents.named[("claude", sid)] = proxy.session_name()

    try:
        res = drivers.call(ai, prompt, sid, images, mode, proxy)
        ok, out, new_sid = bool(res[0]), str(res[1] or ""), res[2]
        edits = res[3] if len(res) > 3 else []
    except Exception as error:
        ok, out, new_sid, edits = False, f"{ai} 后台任务出错：{error}", sid, []
    finally:
        # Always cleanly stop any codex/acp runtime spawned by this worker so no thread lock leaks.
        try:
            agents.stop_codex(proxy)
        except Exception as error:
            logger.debug("停止 worker 的 Codex 会话时出错: %s", error)
        try:
            from . import acp
            acp.stop(proxy)
        except Exception as error:
            logger.debug("停止 worker 的 ACP 会话时出错: %s", error)

    with proxy._live_lock:
        return _finish_job(job_path, proxy, ok, out, new_sid, edits)


def _finish_job(job_path, proxy, ok, out, new_sid, edits):
    cur = read_job(job_path)
    if not cur or cur.get("status") == "cancelled":
        return 0
    cur["status"] = "done"
    cur["finished_at"] = time.time()
    cur["result"] = {
        "ok": ok,
        "text": out,
        "sid": new_sid,
        "edits": edits,
        "ctx": proxy.ctx,
        "usage": getattr(proxy, "usage", {}),
        "allowed_send_paths": list(proxy.allowed_send_paths),
        "acp_config_options": proxy.acp_config_options,
        "acp_config_accepted": proxy.acp_config_accepted,
    }
    write_json(job_path, cur)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        return 2
    return run_worker(args[0])


if __name__ == "__main__":
    raise SystemExit(main())


__getattr__ = common.legacy_path  # legacy path imports
