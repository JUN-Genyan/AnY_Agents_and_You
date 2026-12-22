"""One active task per room. Switch only between turns, never fork the workspace."""
import copy
import secrets
import time

from . import access, acp, agents, common, debate, detached_jobs, execution
from .guard import guard

DEFAULTS = {"last_seen": -1, "announcement_seen": 0, "returned": False,
            "mode_seen": "discuss", "ctx": None}
OPTIONAL = ("compact_checkpoints", "instruction_seen", "recall_context", "goal_synced")


def current(room, message):
    return message.get("branch_id", "") == room.meta.get("branch_id", "")


def view(room):
    return {"active": room.meta.get("branch_id", ""), "revision": room.meta.get("branch_rev", 0),
            "items": [{"id": key, **item} for key, item in room.meta.get("branches", {}).items()
                      if not item.get("merged")]}


def _archive(meta, sessions):
    for ai, sid in sessions.items():
        old = meta["old_sessions"].setdefault(ai, [])
        if sid and sid not in old:
            old.append(sid)


def invalidate(meta, *, permissions):
    for slot in meta.get("branch_slots", {}).values():
        slot.pop("compact_checkpoints", None)
        if permissions:
            _archive(meta, slot.pop("sessions", {}))
            slot.clear()


def _rotate(room, previous, target, merge):
    meta = room.meta
    slots = meta.setdefault("branch_slots", {})
    incoming = slots.pop(target, {})
    outgoing: dict[str, dict] = {"sessions": {}}
    if "debate" in meta:
        outgoing["debate"] = meta.pop("debate")
    if "debate" in incoming:
        meta["debate"] = incoming["debate"]
    # Removed members may rejoin. Their previous native sessions must also stay
    # in their own branch, even if they were absent at the time of the switch.
    for ai in set(meta["last_seen"]).union(room.ais):
        if access.human(ai) or not execution.local(room, ai):
            continue
        if sid := meta.pop(ai + "_session", None):
            outgoing["sessions"][ai] = sid
        if resume := incoming.get("sessions", {}).pop(ai, None):
            meta[ai + "_session"] = resume
        for field in (*DEFAULTS, *OPTIONAL):
            values = meta.setdefault(field, {})
            if ai in values:
                outgoing.setdefault(field, {})[ai] = values.pop(ai)
            if ai in incoming.get(field, {}):
                values[ai] = incoming[field][ai]
            elif field in DEFAULTS:
                values[ai] = DEFAULTS[field]
    _archive(meta, incoming.get("sessions", {}))
    if not merge:
        slots[previous] = outgoing
    else:
        _archive(meta, outgoing["sessions"])
    meta["branch_id"] = target
    meta["branch_rev"] = meta.get("branch_rev", 0) + 1


def change(room, data):
    with room.lock:
        before = room.meta.get("branch_id", "")
        if data.get("active") != before or data.get("revision") != room.meta.get("branch_rev", 0):
            raise ValueError("任务分支已变化，请刷新再操作")
        if (room.closed or common.is_archived(room.meta["status"]) or room.busy_for() or room.interrupting
                or detached_jobs.has_active_jobs(room) or any(room.meta["handed_off"].values())
                or any(execution.binding(room, a)["phase"] != "ready" for a in room.ais)
                or any(r["result"] == "pending" for r in room.meta.get("execution_log", ()))
                or any(r["state"] != "finished" for r in room.guest_work_requests.values()
                       if r["expires"] > time.time())):
            raise ValueError("请先结束执行、排队、终端交接或待审批任务")
        if (debate.snapshot(room) or {}).get("can_resume"):
            raise ValueError("请先完成或结束上次论道")
        op = data.get("op")
        merge = op == "merge"
        target = data.get("target")
        branches = room.meta.get("branches", {})
        name = data.get("name")
        conclusion = data.get("conclusion")
        if op == "create":
            if not isinstance(name, str) or not name.strip() or len(name) > 60 or not name.isprintable():
                raise ValueError("请输入 1 至 60 个字符的任务名称")
            if any(b["name"] == name.strip() for b in view(room)["items"]) or len(view(room)["items"]) >= 12:
                raise ValueError("分支名称重复或已达到 12 个活动分支")
            target = secrets.token_hex(6)
        elif op == "switch":
            if (not isinstance(target, str) or target == before
                    or (target and (target not in branches or branches[target].get("merged")))):
                raise ValueError("请选择另一个尚未合并的分支")
        elif merge:
            if not before or not isinstance(conclusion, str) or not conclusion.strip() or len(conclusion) > 2000:
                raise ValueError("请在任务分支中填写确认公开到主线的结论，最多 2000 字")
            target = ""
        else:
            raise ValueError("未知的分支操作")
        # No persistent process should keep the previous thread as its implicit default.
        agents.stop_codex(room)
        acp.stop(room)
        saved = copy.deepcopy(room.meta)
        try:
            if op == "create":
                room.meta.setdefault("branches", {})[target] = {"name": name.strip()}
            _rotate(room, before, target, merge)
            if merge:
                steps = [key for key, step in room.meta["steps"].items()
                         if step.get("branch_id") == before and not step.get("undone")]
                branches[before]["merged"] = True
                room.meta["task_waits"] = [w for w in room.meta.get("task_waits", ())
                                           if room.messages[w["source"]].get("branch_id") != before]
                note = "分支「%s」已合入主线。记录的未撤回步骤共 %d 项%s。确认结论：%s" % (
                    branches[before]["name"], len(steps), "，最近编号 " + "、".join(steps[-10:]) if steps else "",
                    conclusion.strip())
                room.add_message("你", note, origin="branch-merge", commit_meta=True)
            else:
                room.save_meta()
        except Exception:
            room.meta = saved
            raise
        if merge:
            guard.release_branch(room.id, before)
        room.last_ctx.clear()
        room.turn_failures.clear()
        for msg in room.messages:
            if current(room, msg):
                room._index_failure(msg)
        return view(room)
