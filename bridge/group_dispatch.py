"""Group routing and local accounting. Mutations run under the room lock."""
import os
import re
import secrets
import time

from . import access, agents, execution, task_waits
from .common import mentions

_DEBATE_TRIGGER_RE = re.compile(
    r"(?:发起|开启|开始|进行|组织|主持|安排|准备|来一场|来场|搞一场|开一场|开展|就|针对|围绕)[^\n]{0,80}(?:论道|辩论)"
    r"|(?:论道|辩论)(?:一下|吧|议题|开始|启动)"
    r"|(?:\bstart\b|\brun\b|\borganize\b|\bopen\b)\s+(?:a\s+)?debate\b",
    re.I,
)
_DEBATE_META_EXCLUDE_RE = re.compile(
    r"(?:什么是|什么叫|怎么用|如何用|怎么开启|介绍一下|解释一下|上次|之前|刚才那场)\s*论道",
    re.I,
)


def detect_debate_trigger(room, text, reply, names, selected, valid_agents):
    """Detect user chat messages asking an @-mentioned agent to organize a debate."""
    if selected is not None or reply is not None or room.state.get("debate_active"):
        return None
    mentioned = [a for a in names if a in valid_agents]
    if not mentioned:
        return None
    body = (text or "").strip()
    if not body or _DEBATE_META_EXCLUDE_RE.search(body):
        return None
    if not _DEBATE_TRIGGER_RE.search(body):
        return None
    return {"orchestrator": mentioned[0], "candidates": mentioned}


def settings(room):
    return {"mode": "free", "lead": "", "limit": 4, "backups": [], **room.meta.get("reply_policy", {})}


def configure(room, data):
    mode, lead = data.get("mode"), data.get("lead", "")
    limit = data.get("limit", settings(room)["limit"])
    if mode not in ("free", "lead", "named") or type(limit) is not int or not 0 <= limit <= access.MAX_HANDOFFS:
        raise ValueError("请选择群聊模式，接力上限应为 0 至 %d" % access.MAX_HANDOFFS)
    if mode == "lead" and (lead not in room.ais or access.human(lead) or execution.binding(room, lead)["endpoint"] == "member"):
        raise ValueError("请选择主答成员")
    backups = data.get("backups", [])
    check_targets(backups)
    if not isinstance(backups, list) or len(set(backups)) != len(backups) or len(backups) > 3 or (
            backups and (mode != "lead" or lead in backups or any(
                a not in room.ais or access.human(a) or not execution.local(room, a) for a in backups))):
        raise ValueError("仅主答协作可按顺序指定至多三位不同的本机 CLI 替补，不能包含主答")
    room.meta["reply_policy"] = {"mode": mode, "lead": lead if mode == "lead" else "", "limit": limit,
                                 "backups": backups}
    room.state.pop("offline_lead", None)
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
    if access.is_shared_agent(ai):
        from . import agent_shares
        rec = agent_shares.find_received_by_contact(ai)
        if not rec or rec.get("revoked"):
            return "对方已收回此共享 Agent 的权限"
        if rec.get("expires_at") and float(rec["expires_at"]) <= time.time():
            return "此共享 Agent 已过期"
        if context.caller != context.root and not (rec.get("caps") or {}).get("allow_handoff"):
            return "跨账号共享 Agent 默认仅支持本人直接点名，已拦截自动转派"
        return ""
    # Guest discussion runs in its own sandbox, without the owner’s connector.
    if context.is_owner() and execution.remote(room, ai):
        from .members import broker
        if not broker.status(ai, room.id if bound["endpoint"] == "desktop" else None)["automatic"]:
            return "执行端离线或尚未开启自动响应"
    return ""


def _backup(room, policy, context):
    if (room.mode() != "discuss" or room.state.get("debate_active") or room.closed
            or not os.path.isdir(room.workdir()) or not os.access(room.workdir(), os.R_OK)):
        return None
    return next((a for a in policy["backups"] if a in room.ais and execution.local(room, a)
                 and not unavailable(room, a, context) and agents.agent_executable(a)), None)


def _offline_backup(room, policy):
    """Only substitute before dispatch. Never reinterpret contention or lost authority as offline."""
    from .members import broker
    lead = policy["lead"]
    context = access.DispatchContext.from_speaker("你", ceiling="discuss")
    bound = execution.binding(room, lead)
    if (not policy["backups"] or room.mode() != "discuss" or room.busy_for(lead)
            or bound["phase"] != "ready" or room.meta["handed_off"].get(lead)
            or access.can_dispatch(room, context, lead)):
        return None
    offline = ((bound["endpoint"] == "desktop" and not broker.status(lead, room.id)["automatic"])
               or (bound["endpoint"] == "cli" and not agents.agent_executable(lead)))
    if not offline:
        room.state.pop("offline_lead", None)
        return None
    now = time.monotonic()
    key = (lead, bound["version"], bound["endpoint"])
    if room.state.get("offline_lead", (None,))[0] != key:
        room.state["offline_lead"] = (key, now)
    if now - room.state["offline_lead"][1] < 5:
        return None
    return _backup(room, policy, context)


def plan(room, text, reply, selected=None, relay=None):
    check_targets(selected)
    check_targets(relay)
    policy = settings(room)
    names = mentions(text)
    quoted = reply and reply["speaker"] in room.ais and reply["speaker"]
    agents = [a for a in room.ais if not access.human(a)]
    local = [a for a in agents if execution.binding(room, a)["endpoint"] != "member"
             and (not room.meta.get("branch_id") or execution.local(room, a))]
    baseline = ([a for a in names if a in agents] if names else [quoted] if quoted else agents)
    wait, hint = task_waits.match(room, text, reply, names, selected, policy["mode"])
    debate_trigger = None if (hint or wait) else detect_debate_trigger(room, text, reply, names, selected, agents)
    backup = None
    automatic_lead = False
    if hint:
        recommended = []
    elif wait:
        recommended = [wait["ai"]]
    elif debate_trigger:
        recommended = [debate_trigger["orchestrator"]]
    elif names:
        recommended = baseline
    elif policy["mode"] == "named":
        recommended = []
    elif quoted:
        recommended = [quoted] if quoted in local else []
    elif policy["mode"] == "lead":
        recommended = [policy["lead"]] if policy["lead"] in local else []
        automatic_lead = bool(recommended and selected is None and policy["backups"]
                              and not reply and room.mode() == "discuss" and not room.state.get("debate_active"))
        if automatic_lead:
            backup = _offline_backup(room, policy)
            if backup:
                recommended = [backup]
    else:
        recommended = local
    chosen = recommended if selected is None or hint else list(dict.fromkeys(selected))
    allowed = relay if relay is not None else (chosen if wait or hint or selected is not None or policy["mode"] != "free" else local)
    pending = room.state.get("offline_lead") if automatic_lead and not backup else None
    delay = max(0, 5 - (time.monotonic() - pending[1])) if pending else 0
    return {"preview_rev": room.meta.get("perm_rev", 0), "targets": chosen, "relay": [a for a in agents if a in allowed], "limit": policy["limit"],
            "refresh_after_ms": int(delay * 1000) + 50 if delay else 0,
            "branch_id": room.meta.get("branch_id", ""), "branch_rev": room.meta.get("branch_rev", 0),
            "backup": backup, "automatic_lead": automatic_lead,
            "debate_trigger": debate_trigger,
            "wait_message_id": wait["message_id"] if wait else None, "wait_hint": hint,
            "wait_source": wait["source"] if wait else None,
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
    p["relays"] += 1
    room.save_meta()
    return True


def invitations(room):
    return [{"source": int(key), "target": ai, "caller": raw["caller"]}
            for key, p in room.meta.get("dispatch_plans", {}).items()
            if int(key) not in room.recalled and p.get("branch_id", "") == room.meta.get("branch_id", "")
            for ai, raw in p["requests"].items() if not access.DispatchContext.restore(raw).recalled(room.recalled)]


def approve(room, data, device):
    from dataclasses import replace
    source, ai = data.get("source"), data.get("target")
    p = find(room, source)
    if (type(source) is not int or not isinstance(ai, str) or source in room.recalled or not p
            or p.get("branch_id", "") != room.meta.get("branch_id", "")
            or ai not in p["requests"] or room.state.get("debate_active") or room.closed):
        raise ValueError("接力请求已失效或正在论道")
    context = access.DispatchContext.restore(p["requests"][ai])
    if (not context.is_owner() or context.recalled(room.recalled)
            or any(not room.device_can_dispatch(d) for d in context.devices())):
        raise ValueError("原派发权限已失效")
    if device:
        context = replace(context, retry_device=device)
    if error := unavailable(room, ai, context):
        raise ValueError(error)
    del p["requests"][ai]
    room.save_meta()
    room.enqueue(ai, user=True, source=source, dispatch=context)


def takeovers(room):
    """After sending, a new recipient always requires a new, single-use approval."""
    from . import task_handoff
    policy = settings(room)
    if not policy["backups"] or room.busy_for(policy["lead"]):
        return []
    msg = room.turn_failures.get(policy["lead"])
    if not msg or msg["id"] in room.recalled or not msg.get("execution_id"):
        return []
    source = msg.get("source_message")
    p = find(room, source)
    if (not p or not p.get("automatic_lead") or p.get("backup") or p.get("taken_over")
            or p["policy"] != policy or p["preview_rev"] != room.meta.get("perm_rev", 0)
            or p.get("branch_id", "") != room.meta.get("branch_id", "")):
        return []
    row = next((r for r in reversed(room.meta.get("execution_log", ())) if r["task_id"] == source), None)
    if (not row or row["execution_id"] != msg["execution_id"] or row["kind"] != "direct"
            or row["execution"] not in ("failed", "unclaimed") or row["result"] != "accepted"):
        return []
    context = access.DispatchContext.restore(msg["failure"]["dispatch"])
    ai = _backup(room, policy, context)
    if not ai or not context.is_owner() or not task_handoff.available(room, source, ai, context):
        return []
    return [{"source": source, "failure_id": msg["id"], "target": ai, "lead": policy["lead"]}]


def takeover(room, data, device):
    from dataclasses import replace
    options = takeovers(room)
    if (not options or type(data.get("failure_id")) is not int or data["failure_id"] != options[0]["failure_id"]
            or data.get("target") != options[0]["target"]):
        raise ValueError("这次接替已失效，请核对原任务和替补成员")
    item = options[0]
    ai, source = item["target"], item["source"]
    msg = room.messages[item["failure_id"]]
    context = access.DispatchContext.restore(msg["failure"]["dispatch"]).retry(msg["id"], msg["execution_id"])
    context = replace(context, retry_device=device)
    if error := unavailable(room, ai, context):
        raise ValueError(error)
    p = find(room, source)
    p.update(taken_over=ai, relay=[ai], requests={})
    room.save_meta()
    room.system_note("已确认由本机 %s 接替讨论任务 #%s，使用该成员额度。" % (ai, source))
    room.enqueue(ai, user=True, source=source, dispatch=context)


def begin(room, ai, source, kind, context=None):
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
    if room.meta.get("branch_id"):
        row["branch_id"] = room.meta["branch_id"]
    if context:
        row["parent_execution_id"] = context.parent_execution_id or None
        if context.wait_message_id is not None:
            row.update(wait_message_id=context.wait_message_id, wait_source=context.wait_source)
        if context.retry_message_id is not None:
            row["retry_of_execution_id"] = context.retry_of_execution_id or None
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
    # Completion and cancellation race under the room lock. The first
    # terminal decision wins, including after a detached worker reconnects.
    if row.get("result") != "pending":
        return
    row.update(execution=status, result=result, finished_at=int(time.time()))
    if counts := usage(tokens):
        row.update(usage_status="reported", usage=counts)
    room.save_meta()
