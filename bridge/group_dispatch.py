"""Group routing and local accounting. Mutations run under the room lock."""
import secrets
import time

from . import access, execution
from .common import mentions


def settings(room):
    return {"mode": "free", "lead": "", "limit": 4, **room.meta.get("reply_policy", {})}


def configure(room, data):
    mode, lead = data.get("mode"), data.get("lead", "")
    limit = data.get("limit", settings(room)["limit"])
    if mode not in ("free", "lead", "named") or type(limit) is not int or not 0 <= limit <= access.MAX_HANDOFFS:
        raise ValueError("请选择群聊模式，接力上限应为 0 至 %d" % access.MAX_HANDOFFS)
    if mode == "lead" and (lead not in room.ais or access.human(lead) or execution.binding(room, lead)["endpoint"] == "member"):
        raise ValueError("请选择主答成员")
    room.meta["reply_policy"] = {"mode": mode, "lead": lead if mode == "lead" else "", "limit": limit}
    room.save_meta()
    return settings(room)


def check_targets(value):
    if value is not None and (not isinstance(value, list) or len(value) > 256 or
                              any(not isinstance(a, str) or not a or len(a) > 128 for a in value)):
        raise ValueError("接收者应为成员编号列表")


def unavailable(room, ai, context):
    if ai not in room.ais or access.human(ai):
        return "成员不在会或无法自动回复"
    if error := access.can_dispatch(room, context, ai):
        return error
    if room.meta["handed_off"].get(ai):
        return "成员已交给终端"
    bound = execution.binding(room, ai)
    if bound["phase"] != "ready":
        return "执行端交接中"
    # Guest discussion runs in its own sandbox, without the owner’s connector.
    if context.is_owner() and execution.remote(room, ai):
        from .members import broker
        if not broker.status(ai, room.id if bound["endpoint"] == "desktop" else None)["automatic"]:
            return "执行端离线或尚未开启自动响应"
    return ""


def plan(room, text, reply, selected=None, relay=None):
    check_targets(selected)
    check_targets(relay)
    policy = settings(room)
    names = mentions(text)
    quoted = reply and reply["speaker"] in room.ais and reply["speaker"]
    agents = [a for a in room.ais if not access.human(a)]
    local = [a for a in agents if execution.binding(room, a)["endpoint"] != "member"]
    baseline = ([a for a in names if a in agents] if names else [quoted] if quoted else agents)
    if names:
        recommended = baseline
    elif policy["mode"] == "named":
        recommended = []
    elif quoted:
        recommended = [quoted] if quoted in local else []
    elif policy["mode"] == "lead":
        recommended = [policy["lead"]] if policy["lead"] in local else []
    else:
        recommended = local
    chosen = recommended if selected is None else list(dict.fromkeys(selected))
    allowed = relay if relay is not None else (chosen if selected is not None or policy["mode"] != "free" else local)
    return {"preview_rev": room.meta.get("perm_rev", 0), "targets": chosen, "relay": [a for a in agents if a in allowed], "limit": policy["limit"],
            "baseline_count": len(baseline), "recommended_count": len(recommended),
            "chosen_count": len(chosen), "executed_count": 0, "blocked_reasons": [],
            "relays": 0, "requests": {}, "policy": policy,
            "endpoints": {a: execution.binding(room, a)["endpoint"] for a in agents}}


def remember(room, source, plan):
    plans = room.meta.setdefault("dispatch_plans", {})
    plans[str(source)] = plan
    while len(plans) > 256:
        del plans[min(plans, key=int)]
    room.save_meta()


def find(room, source):
    return room.meta.get("dispatch_plans", {}).get(str(source))


def relay_allowed(room, source, target, context):
    p = find(room, source)
    if not p:
        return False
    if p["relays"] >= min(p["limit"], settings(room)["limit"]):
        p["blocked_reasons"].append("relay_limit")
        room.system_note("本条消息已达到自动接力上限。需要继续时请直接点名。")
        room.save_meta()
        return False
    if target not in p["relay"] or execution.binding(room, target)["endpoint"] != p["endpoints"].get(target):
        p["blocked_reasons"].append("outside_scope")
        if target not in p["requests"]:
            p["requests"][target] = context.stored()
            room.system_note("%s 希望邀请 %s 补充，未自动唤醒。可在接力请求中允许本次邀请。" % (context.caller, target))
        room.save_meta()
        return False
    if parent := room.state.get("active_executions", {}).get(context.caller):
        p.setdefault("parents", {})[target] = parent["execution_id"]
    p["relays"] += 1
    room.save_meta()
    return True


def invitations(room):
    return [{"source": int(key), "target": ai, "caller": raw["caller"]}
            for key, p in room.meta.get("dispatch_plans", {}).items()
            if int(key) not in room.recalled
            for ai, raw in p["requests"].items()]


def approve(room, data, device):
    from dataclasses import replace
    source, ai = data.get("source"), data.get("target")
    p = find(room, source)
    if (type(source) is not int or not isinstance(ai, str) or source in room.recalled or not p
            or ai not in p["requests"] or room.state.get("debate_active") or room.closed):
        raise ValueError("接力请求已失效或正在论道")
    context = access.DispatchContext.restore(p["requests"][ai])
    if not context.is_owner() or any(not room.device_can_dispatch(d) for d in context.devices()):
        raise ValueError("原派发权限已失效")
    if device:
        context = replace(context, retry_device=device)
    if error := unavailable(room, ai, context):
        raise ValueError(error)
    del p["requests"][ai]
    room.save_meta()
    room.enqueue(ai, user=True, source=source, dispatch=context)


def begin(room, ai, source, kind):
    p = find(room, source)
    if p:
        p["executed_count"] += 1
    rows = room.meta.setdefault("execution_log", [])
    row = {"schema_version": 1, "room_id": room.id, "execution_id": secrets.token_hex(12),
           "task_id": source, "member_session_id": ai, "kind": kind, "at": int(time.time()),
           "step_id": None, "parent_execution_id": None, "request_id": None,
           "execution": "running", "result": "pending", "usage_status": "unknown",
           "endpoint": execution.binding(room, ai)["endpoint"]}
    if p:
        row["request_id"] = p.get("request_id")
        if kind == "relay":
            row["parent_execution_id"] = p.get("parents", {}).get(ai)
        if kind == "retry":
            row["retry_of_execution_id"] = p.get("failed", {}).pop(ai, None)
    rows.append(row)
    if len(rows) > 256:
        rows[:] = [r for r in rows[:-256] if r["result"] == "pending"] + rows[-256:]
    room.state.setdefault("active_executions", {})[ai] = row
    room.save_meta()
    return row


def usage(raw):
    if not isinstance(raw, dict):
        return {}
    keys = ("input_tokens", "cached_input_tokens", "cache_read_input_tokens",
            "cache_creation_input_tokens", "output_tokens", "reasoning_output_tokens", "reasoning_tokens")
    return {k: raw[k] for k in keys if type(raw.get(k)) is int and raw[k] >= 0}


def finish(room, row, status, result, tokens=None):
    if not row:
        return
    row.update(execution=status, result=result)
    if counts := usage(tokens):
        row.update(usage_status="reported", usage=counts)
    p = find(room, row["task_id"])
    if p and status == "failed":
        p.setdefault("failed", {})[row["member_session_id"]] = row["execution_id"]
    room.save_meta()
