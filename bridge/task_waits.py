"""One-shot room events. Callers hold the room lock; previews never mutate state."""
import re
import time

from . import access, execution, task_handoff

MAX_PER_MEMBER = 4
TTL_SECONDS = 86400
MAX_MESSAGES = 128
SIGNALS = {"可以": "confirm", "好的": "confirm", "同意": "confirm", "确认": "confirm",
           "继续": "continue", "测试通过了": "test", "测试通过": "test",
           "测试失败了": "test", "测试失败": "test"}
KINDS = {"确认": "confirm", "继续": "continue", "测试结果": "test"}
INSTRUCTIONS = ("仅确实需要用户下一步回复时，在回答最后单独写一行【等待】确认、【等待】继续或【等待】测试结果。"
                "如本轮已明确点名另一成员且必须等其回答，可改写【等待】成员 编号（编号不带 @）。"
                "只选一种，完成后不写。等待只用于路由，不代表获得任何授权。")
INSTRUCTIONS_EN = (
    "If you genuinely need the user's next response, end your reply with exactly one of these lines: "
    "【等待】确认 (confirmation), 【等待】继续 (continue), or 【等待】测试结果 (test result). "
    "If you explicitly mentioned another member and need their reply, use 【等待】成员 ID (without @). "
    "Omit the line when done. It only routes replies and grants no authorization."
)


def _valid(room):
    now = time.time()
    return [w for w in room.meta.get("task_waits", ())
            if w["expires"] > now and len(room.messages) - w["message_id"] <= MAX_MESSAGES
            and w["rev"] == room.meta.get("perm_rev", 0)
            and w["message_id"] not in room.recalled
            and not room.recalled.intersection(w.get("dependencies", ()))
            and w["message_id"] < len(room.messages)
            and room.messages[w["message_id"]].get("execution_id") == w["execution_id"]
            and task_handoff.available(room, w["source"], w["ai"])
            and access.visible_message(room, w["ai"], room.messages[w["message_id"]])
            and access.allowed(room, w["ai"], "post")
            and execution.binding(room, w["ai"])["endpoint"] != "member"]


def current(room):
    return [w for w in _valid(room)
            if room.messages[w["source"]].get("branch_id", "") == room.meta.get("branch_id", "")]


def clear(room, members=()):
    if room.meta.get("task_waits"):
        room.meta["task_waits"] = [w for w in _valid(room)
                                   if w["ai"] not in members and w.get("peer") not in members]


def declare(room, ai, text, source, execution_id, context, targets):
    """Accept metadata only from a completed owner turn, never a progress/chat post."""
    if (not execution_id or not context or not context.is_owner() or room.state.get("debate_active")
            or execution.binding(room, ai)["endpoint"] == "member"
            or not task_handoff.available(room, source, ai, context)):
        return text, None
    body, _, footer = text.rstrip().rpartition("\n")
    if not body.strip() or body.count("```") % 2 or body.count("~~~") % 2:
        return text, None
    match = re.fullmatch(r"【等待】 *(确认|继续|测试结果|成员 +([\w.-]+))", footer)
    if not match:
        return text, None
    peer = match[2]
    if peer and (peer not in targets or peer == ai or context.trace or access.human(peer)
                 or not access.allowed(room, ai, "trigger")
                 or execution.binding(room, peer)["endpoint"] == "member"):
        return text, None
    wait = {"ai": ai, "source": source, "execution_id": execution_id,
            "kind": "peer" if peer else KINDS[match[1]], "peer": peer,
            "dependencies": [mid for mid in (context.parent_message_id, context.retry_message_id,
                                             context.wait_source, context.wait_message_id) if mid is not None],
            "rev": room.meta.get("perm_rev", 0), "expires": int(time.time()) + TTL_SECONDS}
    return body.rstrip(), wait


def answer(room, ai, source, context, wait):
    """Resolve only the exact invited child's answer, not another turn by that AI."""
    active = _valid(room)
    returning = next((w for w in active if w["peer"] == ai and w["source"] == source
                      and w["message_id"] == context.parent_message_id
                      and w["execution_id"] == context.parent_execution_id), None)
    remaining = [w for w in active if w is not returning and (w["ai"], w["source"]) != (ai, source)]
    if wait:
        own = [w for w in remaining if w["ai"] == ai]
        if len(own) >= MAX_PER_MEMBER:
            remaining.remove(own[0])
        remaining.append(dict(wait, message_id=len(room.messages)))
    return returning, remaining if remaining != room.meta.get("task_waits", []) else None


def match(room, text, reply, names, selected, mode):
    """Only exact short replies can override the default free/lead recommendation."""
    if (room.state.get("debate_active") or not (room.meta.get("task_waits") or room.turn_approvals)
            or (mode == "named" and not names and selected is None)):
        return None, ""
    if names:
        if len(names) != 1:
            return None, ""
        text = re.sub(r"^@" + re.escape(names[0]) + r"\s+", "", text.strip(), flags=re.I)
    signal = SIGNALS.get(text.strip().rstrip("。！!"))
    if not signal:
        return None, ""
    if (signal == "confirm" and not reply and not names and selected is None
            and any(a["decision"] is None for a in room.turn_approvals.values())):
        return None, "有工具审批正在等待，请使用审批按钮，或引用要回复的提问。"
    matches = [w for w in current(room) if w["kind"] == signal]
    if reply:
        matches = [w for w in matches if reply["id"] == w["message_id"]]
    if selected is not None or names:
        choice = selected if selected is not None else names
        if len(choice) != 1:
            return None, ""
        matches = [w for w in matches if w["ai"] == choice[0]]
    if len(matches) > 1:
        return None, "有多项任务正在等待，请引用具体的提问再回复。"
    return (matches[0] if matches else None), ""


def consume(room, mid):
    return [w for w in room.meta.get("task_waits", ()) if w["message_id"] != mid]
