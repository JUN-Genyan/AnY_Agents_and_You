"""Rebuild a recipient's task handoff from room evidence, never from another session.

Callers hold the room lock. Only message IDs are indexed in memory. No excerpts are
persisted here, so recalls, permission changes and undo take effect on the next read.
"""
from . import access


def _visible(room, target, mid):
    if type(mid) is not int or not 0 <= mid < len(room.messages) or mid in room.recalled:
        return False
    message = room.messages[mid]
    return not message.get("recalled") and access.visible_message(room, target, message)


def available(room, source, target, context=None):
    if (room.closed or not isinstance(target, str) or not access.allowed(room, target, "read")
            or access.human(target) or not _visible(room, target, source)
            or room.messages[source]["speaker"] != "你"):
        return False
    if context is None:
        return True
    if context.wait_message_id is not None:
        if (not available(room, context.wait_source, target)
                or not _visible(room, target, context.wait_message_id)
                or room.messages[context.wait_message_id].get("source_message") != context.wait_source):
            return False
    for mid in (context.parent_message_id, context.retry_message_id):
        if mid is not None and (not _visible(room, target, mid)
                                or room.messages[mid].get("source_message") != source):
            return False
    return True


def _excerpt(message, size):
    text = message["text"].strip()
    return {"message_id": message["id"], "speaker": message["speaker"], "time": message["time"],
            "excerpt": text[:size], "truncated": len(text) > size}


def project(room, source, target):
    if not available(room, source, target):
        raise ValueError("任务不存在或当前成员无权读取")
    facts, claims = [], []
    for mid in room.task_messages.get(source, ()):
        if not _visible(room, target, mid):
            continue
        m = room.messages[mid]
        if m.get("origin") == "answer":
            claims.append({**_excerpt(m, 240), "execution_id": m.get("execution_id")})
        elif m.get("failure"):
            # A failure message does not prove the upstream worker stopped.
            facts.append({"kind": "failure_reported", "message_id": mid, "ai": m["failure"]["ai"],
                          "execution_id": m.get("execution_id")})
        elif m.get("step") is not None:
            step = room.meta["steps"].get(str(m["step"]))
            if step and step.get("task_id") == source:
                facts.append({"kind": "step", "message_id": mid, "ai": step["ai"],
                              "execution_id": step["execution_id"], "step_id": m["step"],
                              "undone": bool(step.get("undone")), "file_count": len(step["files"])})
    return {"schema_version": 1, "room_id": room.id, "task_id": source, "target": target,
            "request": _excerpt(room.messages[source], 800), "facts": facts, "claims": claims}


def prompt(room, source, target, context, delivered):
    """Small reminder for an approved relay or retry, including after context truncation."""
    if not available(room, source, target, context):
        return ""
    view = project(room, source, target)
    included = {m["id"] for m in delivered}
    lines = ["【任务交接】原始需求 #%d。以用户最新要求和当前权限为准。" % source]
    request = view["request"]
    if source not in included:
        lines.append("用户原话摘录：" + request["excerpt"] + ("…（已截断）" if request["truncated"] else ""))
    for fact in view["facts"][-5:]:
        if fact["kind"] == "step":
            lines.append("步骤 #%d，记录 %d 个文件，%s。" %
                         (fact["step_id"], fact["file_count"], "已撤回" if fact["undone"] else "未撤回"))
        else:
            lines.append("有失败报告 #%d，先核对已有改动再继续。" % fact["message_id"])
    # A delayed approval may refer to an older invitation. Keep that invitation
    # ahead of more recent, unrelated replies to the same request.
    missing = [c for c in view["claims"] if c["message_id"] not in included]
    parent = next((c for c in missing if c["message_id"] == context.parent_message_id), None)
    selected = missing[-3:]
    if parent and parent not in selected:
        selected = [parent, *selected[-2:]]
    for claim in selected:
        lines.append("成员 %s 自述 #%d（未核实）：%s%s" %
                     (claim["speaker"], claim["message_id"], claim["excerpt"], "…" if claim["truncated"] else ""))
    return "\n".join(lines)
