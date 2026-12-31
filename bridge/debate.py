"""Run a read-only, round-based debate using the room's existing Agent sessions."""

import secrets
import threading
from typing import Any

from . import access, execution, registry
from .common import MAX_ANN, is_archived

READY = "【可总结】"
PASS = "【跳过】"
AUTO_RETRY_LIMIT = 5
RETRY_DELAYS = (2.0, 4.0, 6.0, 8.0, 10.0)


def parse_turn(raw):
    text = (raw or "").strip()
    ready = text.endswith(READY)
    body = text.removesuffix(READY).rstrip() if ready else text
    skipped = body.strip() in ("", PASS)
    if skipped:
        body = ""
    return body, ready, skipped


def _short_error(text, limit=140):
    clean = " ".join((str(text or "").strip().splitlines() or [""])[0].split())
    if not clean:
        return "未知错误"
    if len(clean) > limit:
        return clean[:limit - 1] + "…"
    return clean


def _parse_min_effective(value, max_rounds):
    if value is None or value == "":
        return None
    if type(value) is not int or value < 0:
        raise ValueError("最少有效轮数须为非负整数或留空")
    if max_rounds is not None and value > max_rounds:
        raise ValueError("最少有效轮数不能大于最多轮数")
    return value


def _needs_more_effective(state):
    target = state.get("min_effective_rounds")
    return target is not None and int(state.get("effective_rounds") or 0) < int(target)


def _min_targets_met(state):
    rounds = int(state.get("completed_rounds") or 0)
    return rounds >= int(state.get("min_rounds") or 0) and not _needs_more_effective(state)


def _finish_candidate(state, rounds, require_substantive):
    return (not require_substantive) and int(rounds) + 1 >= int(state.get("min_rounds") or 0)


def _with_ceiling(state, text):
    maximum = state.get("max_rounds")
    if maximum is None:
        return text
    return text + "本场最多进行 %d 轮，达到上限后无论是否仍有分歧都会总结。" % maximum


def _new_checkpoint(stage, round_idx):
    return {
        "stage": stage,
        "round": int(round_idx),
        "done": [],
        "ready": True,
        "substantive": False,
        "blind_results": {},
        "blind_posts": {},
        "published_agents": [],
        "failed_agents": [],
    }


def _copy_checkpoint(cp):
    if not isinstance(cp, dict):
        return None
    return {
        "stage": cp.get("stage") or "round",
        "round": int(cp.get("round") or 0),
        "done": list(cp.get("done") or ()),
        "ready": bool(cp.get("ready", True)),
        "substantive": bool(cp.get("substantive", False)),
        "blind_results": {k: dict(v) for k, v in (cp.get("blind_results") or {}).items() if isinstance(v, dict)},
        "blind_posts": {k: [list(item) for item in (v or ())] for k, v in (cp.get("blind_posts") or {}).items()},
        "published_agents": list(cp.get("published_agents") or ()),
        "failed_agents": list(cp.get("failed_agents") or ()),
    }


def _checkpoint_summary(cp):
    if not isinstance(cp, dict):
        return None
    return {
        "stage": cp.get("stage") or "round",
        "round": int(cp.get("round") or 0),
        "done": list(cp.get("done") or ()),
        "failed_agents": list(cp.get("failed_agents") or ()),
        "has_stashed_blind": bool(cp.get("blind_results")),
    }


def snapshot(room):
    value = room.meta.get("debate")
    if not value:
        return None
    raw_status = value.get("status")
    value = dict(value)
    value.setdefault("min_effective_rounds", None)
    value["effective_rounds"] = int(value.get("effective_rounds") or 0)
    cp = _checkpoint_summary(value.get("checkpoint"))
    active = bool(room.state.get("debate_active"))
    if not active and raw_status in ("running", "summarizing"):
        if cp is None:
            cp = {
                "stage": "summarizing" if raw_status == "summarizing" else "round",
                "round": int(value.get("completed_rounds") or 0),
                "done": [],
                "failed_agents": [],
                "has_stashed_blind": False,
            }
        value.update(status="interrupted", speaker=None)
    value["checkpoint"] = cp
    value["can_resume"] = (not active) and value.get("status") in ("failed", "interrupted", "cancelled")
    if value["can_resume"]:
        value["resume_id"] = value.get("resume_id") or "legacy-" + str(len(room.messages))
        value["candidates"] = _candidates(room, value)
    value["last_error"] = dict(value["last_error"]) if isinstance(value.get("last_error"), dict) else None
    if active:
        retrying_map = room.state.get("debate_retrying") or {}
        ordered = [dict(retrying_map[ai]) for ai in value.get("participants", []) if ai in retrying_map]
        for ai, item in retrying_map.items():
            if ai not in value.get("participants", []):
                ordered.append(dict(item))
        value["retrying"] = ordered
    else:
        value["retrying"] = []
    if active and "debate_blind_posts" in room.state:
        done = list(room.state.get("debate_blind_done") or ())
        done_set = set(done)
        pending = [ai for ai in value.get("participants", []) if ai not in done_set]
        value.update(blind_active=True, blind_done=done, blind_pending=pending)
    else:
        value.update(blind_active=False, blind_done=[], blind_pending=[])
    return value


def _available_agents(room):
    return [ai for ai in room.ais if (registry.get(ai) or {}).get("kind") != "user"
            and access.allowed(room, ai, "read") and access.allowed(room, ai, "post")
            and not room.is_guest(ai) and not room.meta.get("handed_off", {}).get(ai)
            and execution.binding(room, ai)["phase"] == "ready"]


def _validate_participants(available, participants, allow_single):
    if (not isinstance(participants, list) or any(not isinstance(ai, str) or ai not in available for ai in participants)
            or len(set(participants)) != len(participants) or len(participants) < (1 if allow_single else 2)):
        raise ValueError("请选择可在当前会话发言的 Agent，论道至少需要两位")


def _flush_unpublished_blind(room, state):
    """Publish any stashed blind-round replies that were not yet posted to the room."""
    if not isinstance(state, dict) or room.closed:
        return
    cp = state.get("checkpoint")
    if not isinstance(cp, dict) or cp.get("stage") != "blind":
        return
    results = cp.get("blind_results") or {}
    if not results:
        return
    posts = cp.get("blind_posts") or {}
    published = list(cp.get("published_agents") or ())
    pub_set = set(published)
    rounds = int(cp.get("round") or state.get("completed_rounds") or 0)
    require_substantive = _needs_more_effective(state)
    order = [ai for ai in state.get("participants", []) if ai in results]
    for ai in results:
        if ai not in order:
            order.append(ai)
    for ai in order:
        if ai in pub_set:
            continue
        res = results.get(ai)
        if not isinstance(res, dict):
            continue
        if res.get("skipped"):
            note = "未提出新补充，跳过发言" if require_substantive else "无异议，跳过发言"
            room.system_note("%s 第 %d 轮%s" % (ai, rounds + 1, note))
        else:
            for text, attachments in posts.get(ai, ()):
                room.post_progress(ai, text, attachments)
            room.add_message(ai, res.get("text", ""), to_user=False, origin="debate", progress=res.get("progress"),
                             duration=res.get("duration"))
        published.append(ai)
        pub_set.add(ai)
    cp["published_agents"] = published


def _activate_debate_thread(room):
    room.state["debate_active"] = True
    room.state["debate_cancelled"] = False
    room.state["debate_cancel_event"] = threading.Event()
    room.state["debate_retrying"] = {}
    threading.Thread(target=run, args=(room,), daemon=True, name="debate-" + room.id).start()


def _protect_checkpoint(room, data):
    previous = snapshot(room)
    if not previous or not previous["can_resume"]:
        return
    if not previous.get("resume_id") or data.get("replace_checkpoint") != previous["resume_id"]:
        raise ValueError("上次论道尚未完成，请从断点恢复，或明确选择放弃断点并重新讨论")


def _candidates(room, state):
    cp = state.get("checkpoint") or {}
    if cp.get("stage") not in ("round", "blind"):
        return []
    missing = set(cp.get("failed_agents", ())) - set(cp.get("done", ()))
    return [{"id": m["id"], "agent": m["speaker"]} for m in room.messages[state.get("resume_from", len(room.messages)):]
            if m["speaker"] in missing and m.get("origin") == "answer" and m.get("text", "").strip()
            and not m.get("recalled") and m.get("source_message") not in room.recalled]


def _adopt(room, raw, data, participants, cp):
    ids = data.get("adopt", [])
    if not ids:
        return
    if not isinstance(ids, list) or data.get("resume_id") != raw.get("resume_id") or data.get("finish_now"):
        raise ValueError("请刷新断点，确认要采用的补交发言")
    candidates = {item["id"]: item["agent"] for item in _candidates(room, raw)}
    for mid in ids:
        ai = candidates.get(mid) if type(mid) is int else None
        if not ai or ai not in participants or ai in cp["done"]:
            raise ValueError("补交发言已失效或重复，请重新选择")
        text, ready, skipped = parse_turn(room.messages[mid]["text"])
        if not text or skipped:
            raise ValueError("补交发言须有实际内容")
        cp["done"].append(ai)
        if cp["stage"] == "blind":
            cp["published_agents"].append(ai)
            cp["blind_results"][ai] = {"text": text, "ready": ready, "skipped": False}
        else:
            cp["ready"] = cp["ready"] and ready and not _needs_more_effective(raw)
            cp["substantive"] = True


def start(room, data, device=""):
    topic = data.get("topic")
    if "min_rounds" in data or "max_rounds" in data:
        minimum, maximum = data.get("min_rounds", 0), data.get("max_rounds")
    else:
        from . import conn_settings
        _defs = conn_settings.effective()
        minimum, maximum = _defs.get("debate_min_rounds", 0), _defs.get("debate_max_rounds")
        if maximum == 0:
            maximum = None
    if not isinstance(topic, str) or not topic.strip() or len(topic.encode("utf-8")) > MAX_ANN:
        raise ValueError("请填写议题，长度不能超过 16 KB")
    if type(minimum) is not int or minimum < 0 or (maximum is not None and (type(maximum) is not int or maximum < minimum)):
        raise ValueError("轮次下限须为非负整数，上限须大于等于下限或留空")
    min_effective = _parse_min_effective(data.get("min_effective_rounds"), maximum)
    with room.lock:
        if room.closed or is_archived(room.meta.get("status")) or room.busy_for():
            raise ValueError("会话正在忙或已归档，暂时不能开始论道")
        available = _available_agents(room)
        participants = data.get("participants", available)
        _validate_participants(available, participants, maximum == 0)
        moderator = data.get("moderator") or participants[0]
        if moderator not in participants:
            raise ValueError("主持人须为参辩 Agent")
        _protect_checkpoint(room, data)
        _flush_unpublished_blind(room, room.meta.get("debate"))
        room.meta["debate"] = {"topic": topic.strip(), "participants": list(participants), "moderator": moderator,
                               "min_rounds": minimum, "max_rounds": maximum, "min_effective_rounds": min_effective,
                               "completed_rounds": 0, "effective_rounds": 0,
                               "phase_start_round": 0, "blind_first": bool(data.get("blind_first", True)),
                               "feedback": "", "status": "running", "speaker": None, "finish_requested": False,
                               "device": device, "checkpoint": None, "last_error": None}
        room.save_meta()
        room.system_note("开始论道：" + topic.strip())
        _activate_debate_thread(room)
        return snapshot(room)


def continue_debate(room, data, device=""):
    feedback = data.get("feedback")
    if not isinstance(feedback, str) or not feedback.strip() or len(feedback.encode("utf-8")) > MAX_ANN:
        raise ValueError("请填写你的反馈或补充意见，长度不能超过 16 KB")
    add_min, add_max = data.get("min_rounds", 1), data.get("max_rounds", 3)
    if type(add_min) is not int or add_min < 0 or (add_max is not None and (type(add_max) is not int or add_max < add_min)):
        raise ValueError("轮次下限须为非负整数，上限须大于等于下限或留空")
    add_min_effective = _parse_min_effective(data.get("min_effective_rounds"), add_max)
    with room.lock:
        if room.closed or is_archived(room.meta.get("status")) or room.busy_for():
            raise ValueError("会话正在忙或已归档，暂时不能继续论道")
        prev = snapshot(room)
        if not prev or room.state.get("debate_active") or prev.get("status") in ("running", "summarizing"):
            raise ValueError("当前会话还没有可继续的论道")
        available = _available_agents(room)
        participants = data.get("participants")
        if participants is None:
            participants = [ai for ai in prev.get("participants", []) if ai in available]
        _validate_participants(available, participants, add_max == 0)
        moderator = data.get("moderator") or (prev.get("moderator") if prev.get("moderator") in participants else participants[0])
        if moderator not in participants:
            raise ValueError("主持人须为参辩 Agent")
        _protect_checkpoint(room, data)
        _flush_unpublished_blind(room, room.meta.get("debate"))
        base = int(prev.get("completed_rounds", 0))
        base_effective = int(prev.get("effective_rounds", 0))
        note = feedback.strip()
        room.add_message("你", note, origin="debate-feedback")
        room.meta["debate"] = {
            "topic": prev["topic"],
            "participants": list(participants),
            "moderator": moderator,
            "min_rounds": base + add_min,
            "max_rounds": None if add_max is None else base + add_max,
            "min_effective_rounds": None if add_min_effective is None else base_effective + add_min_effective,
            "completed_rounds": base,
            "effective_rounds": base_effective,
            "phase_start_round": base,
            "blind_first": bool(data.get("blind_first", True)),
            "feedback": note,
            "status": "running",
            "speaker": None,
            "finish_requested": False,
            "device": device,
            "checkpoint": None,
            "last_error": None,
        }
        room.save_meta()
        room.system_note("继续论道：" + prev["topic"])
        _activate_debate_thread(room)
        return snapshot(room)


def resume(room, data=None, device=""):
    data = data if isinstance(data, dict) else {}
    finish_now = bool(data.get("finish_now", False))
    with room.lock:
        if room.closed or is_archived(room.meta.get("status")) or room.busy_for():
            raise ValueError("会话正在忙或已归档，暂时不能恢复论道")
        raw = room.meta.get("debate")
        prev = snapshot(room)
        if not raw or not prev or room.state.get("debate_active"):
            raise ValueError("当前会话没有可恢复的论道")
        if not prev.get("can_resume"):
            raise ValueError("当前论道已完成，如需补充意见再辩请使用「继续论道」")
        raw_status = raw.get("status")
        cp = _copy_checkpoint(raw.get("checkpoint"))
        if cp is None:
            cp = _new_checkpoint(
                "summarizing" if raw_status == "summarizing" else "round",
                int(raw.get("completed_rounds") or 0),
            )
        available = _available_agents(room)
        participants = data.get("participants")
        if participants is None:
            participants = [ai for ai in raw.get("participants", []) if ai in available]
        allow_single = finish_now or cp.get("stage") == "summarizing" or raw.get("max_rounds") == 0
        _validate_participants(available, participants, allow_single)
        moderator = data.get("moderator") or (raw.get("moderator") if raw.get("moderator") in participants else participants[0])
        if moderator not in participants:
            raise ValueError("主持人须为参辩 Agent")
        if data.get("resume_id") is not None and data["resume_id"] != prev["resume_id"]:
            raise ValueError("断点已更新，请重新打开恢复面板")
        _adopt(room, raw, data, participants, cp)
        removed = [ai for ai in raw.get("participants", []) if ai not in participants]
        if finish_now and cp.get("stage") != "summarizing":
            _flush_unpublished_blind(room, raw)
            cp = _new_checkpoint("summarizing", int(raw.get("completed_rounds") or 0))
        else:
            cp["failed_agents"] = []
        raw["participants"] = list(participants)
        raw["moderator"] = moderator
        raw["checkpoint"] = cp
        raw["last_error"] = None
        raw["speaker"] = None
        raw["status"] = "summarizing" if cp.get("stage") == "summarizing" else "running"
        if finish_now:
            raw["finish_requested"] = True
        if device:
            raw["device"] = device
        room.save_meta()
        room.system_note("恢复论道：" + raw["topic"])
        if removed and finish_now:
            room.system_note("已移出 %s，跳过剩余轮次，由 %s 直接总结。" % ("、".join(removed), moderator))
        elif removed:
            room.system_note("已移出 %s，从断点继续论道。" % "、".join(removed))
        elif finish_now:
            room.system_note("已跳过剩余轮次，由 %s 直接总结。" % moderator)
        _activate_debate_thread(room)
        return snapshot(room)


def finish(room):
    with room.lock:
        state = room.meta.get("debate") or {}
        if not room.state.get("debate_active") or state.get("status") not in ("running", "summarizing"):
            raise ValueError("没有正在进行的论道")
        state["finish_requested"] = True
        room.save_meta()
        return snapshot(room)


_PROBE_FOLLOWUP = (
    "本场论道仍处于强制深挖阶段，暂不允许跳过或提前结束。"
    "即便你大致赞同当前方向，也请从最刁钻的边界条件、反例、隐含假设漏洞或潜在失败场景中找至少一点给出具体补充或质疑。"
    "需要查证可使用只读工具。"
)


def _blind_turn_prompt(state, rounds, require_substantive=False, finish_candidate=False):
    head = (
        "【论道第 %d 轮（基于用户反馈独立表态）】议题：%s\n用户最新反馈：%s\n请结合用户最新反馈，独立说明你的立场和依据（本轮其他成员的观点将在全员完成后一并公开）。"
        % (rounds + 1, state["topic"], state["feedback"])
        if state.get("feedback") and rounds > 0
        else "【论道第 %d 轮（独立表态）】议题：%s\n请独立说明你的立场和依据（本轮其他成员的观点将在全员完成后一并公开）。"
        % (rounds + 1, state["topic"])
    )
    if require_substantive:
        return _with_ceiling(
            state,
            head
            + "本轮处于强制深挖阶段，禁止跳过或提前结束。"
            "即便你认同大方向，也必须从边界条件、反例、隐含假设、失败风险或替代方案中找至少一个刁钻点展开补充或质疑。需要查证可使用只读工具。",
        )
    if not finish_candidate:
        return _with_ceiling(
            state,
            head
            + "如果没有新的补充或异议，可直接只回复 %s 跳过本轮发言；跳过只表示你本轮无补充，不会让论道收尾。本轮暂不接受提前收尾请求，即使你认为已经可以总结，也请继续讨论或跳过。需要查证可使用只读工具。"
            % PASS,
        )
    return _with_ceiling(
        state,
        head
        + "如果没有新的补充或异议，可直接只回复 %s 跳过本轮发言；若全员都没有新增异议，本场可能进入总结。"
        "如果已经可以给出最终回答，在末尾另起一行写 %s。需要查证可使用只读工具。"
        % (PASS, READY),
    )


def _round_turn_prompt(state, rounds, require_substantive=False, finish_candidate=False):
    head = "【论道第 %d 轮】议题：%s\n请针对已出现的观点提出反驳、补充或修正。" % (rounds + 1, state["topic"])
    if require_substantive:
        return _with_ceiling(
            state,
            head
            + "本轮处于强制深挖阶段，禁止跳过或提前结束。"
            "即便没有明显异议，也必须从边界条件、反例、隐含假设、失败风险或替代路径中找至少一个刁钻点进行补充分析。需要查证可使用只读工具。",
        )
    if not finish_candidate:
        return _with_ceiling(
            state,
            head
            + "如果没有新的补充或异议，可直接只回复 %s 跳过本轮发言；跳过只表示你本轮无补充，不会让论道收尾。本轮暂不接受提前收尾请求，即使你认为已经可以总结，也请继续讨论或跳过。需要查证可使用只读工具。"
            % PASS,
        )
    return _with_ceiling(
        state,
        head
        + "如果没有新的补充或异议，可直接只回复 %s 跳过本轮发言；若全员都没有新增异议，本场可能进入总结。"
        "如果已经可以给出最终回答，在末尾另起一行写 %s。需要查证可使用只读工具。"
        % (PASS, READY),
    )


def _publish_blind_results(room, participants, results, posts, rounds, require_substantive=False, already_published=(), allow_finish=False):
    """Publish every unpublished blind-round reply and return (ready, has_substantive)."""
    ready = True
    has_substantive = False
    pub_set = set(already_published or ())
    for ai in participants:
        res = results.get(ai)
        if res is None:
            continue
        if ai not in pub_set:
            if res["skipped"]:
                note = "未提出新补充，跳过发言" if require_substantive else "无异议，跳过发言" if allow_finish else "无补充，跳过发言"
                room.system_note("%s 第 %d 轮%s" % (ai, rounds + 1, note))
            else:
                for text, attachments in posts.get(ai, ()):
                    room.post_progress(ai, text, attachments)
                room.add_message(ai, res["text"], to_user=False, origin="debate", progress=res.get("progress"),
                                 duration=res.get("duration"))
        if not res["skipped"]:
            has_substantive = True
        ready = ready and (res["ready"] or res["skipped"]) and not require_substantive and allow_finish
    return ready, has_substantive


def _wait_retry(room, delay):
    if delay <= 0:
        return not (room.closed or room.state.get("debate_cancelled"))
    ev = room.state.get("debate_cancel_event")
    if ev is not None:
        ev.wait(delay)
    else:
        threading.Event().wait(delay)
    return not (room.closed or room.state.get("debate_cancelled"))


def _run_turn_with_retry(room, ai, prompt, *, debate_summary=False, debate_defer=False, dispatch=None):
    """Execute one debate turn with up to AUTO_RETRY_LIMIT automatic retries on transient failures.

    Returns (result, ok, error_message, cancelled).
    """
    dispatch = dispatch or {}
    max_retries = max(0, int(AUTO_RETRY_LIMIT))
    for attempt in range(max_retries + 1):
        if room.closed or room.state.get("debate_cancelled"):
            return None, False, "论道已取消", True
        with room.lock:
            if room.closed or room.state.get("debate_cancelled"):
                return None, False, "论道已取消", True
            if debate_defer and attempt > 0:
                blind_posts = room.state.get("debate_blind_posts")
                if isinstance(blind_posts, dict) and ai in blind_posts:
                    blind_posts[ai] = []
            tag = room.job_tag(ai)
        outcome: dict[str, Any] = {}
        try:
            res = room.process_job(
                ai,
                tag,
                debate_prompt=prompt,
                debate_summary=debate_summary,
                debate_defer=debate_defer,
                debate_outcome=outcome,
                **dispatch,
            )
        except Exception as exc:
            res = None
            outcome.update(retryable=False, error="执行状态未知：%s" % exc)
        with room.lock:
            retrying = room.state.get("debate_retrying")
            if isinstance(retrying, dict) and retrying.pop(ai, None) is not None and hasattr(room, "events"):
                room.events.change(room.id)
        if res:
            if attempt > 0 and not room.closed:
                room.system_note("%s 第 %d 次自动重试成功，继续论道" % (ai, attempt))
            return res, True, "", False
        if room.closed or room.state.get("debate_cancelled") or outcome.get("stopped"):
            return None, False, outcome.get("error") or "论道已取消", True
        err_msg = (outcome.get("error") or "").strip() or ("%s 调用失败" % ai)
        if outcome.get("retryable") and attempt < max_retries:
            delay = float(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]) if RETRY_DELAYS else 0.0
            next_try = attempt + 1
            with room.lock:
                room.state.setdefault("debate_retrying", {})[ai] = {
                    "ai": ai,
                    "attempt": next_try,
                    "max_retries": max_retries,
                    "error": _short_error(err_msg),
                }
                if hasattr(room, "events"):
                    room.events.change(room.id)
            delay_label = "%g" % delay
            room.system_note(
                "%s 发言失败（%s），%s 秒后自动重试（%d/%d）…"
                % (ai, _short_error(err_msg), delay_label, next_try, max_retries)
            )
            if not _wait_retry(room, delay):
                with room.lock:
                    retrying = room.state.get("debate_retrying")
                    if isinstance(retrying, dict):
                        retrying.pop(ai, None)
                return None, False, "论道已取消", True
            continue
        if attempt > 0:
            room.system_note("%s 自动重试 %d 次后仍失败：%s" % (ai, attempt, _short_error(err_msg, 240)))
        else:
            room.system_note("%s 无法发言：%s" % (ai, _short_error(err_msg, 240)))
        return None, False, err_msg, False
    return None, False, "%s 调用失败" % ai, False


def _run_blind_workers(room, pending_ais, cp, turn, require_substantive, dispatch):
    failed_errors = {}
    errors_lock = threading.Lock()

    def _worker(ai):
        res, ok, err, cancelled = _run_turn_with_retry(
            room, ai, turn, debate_defer=True, dispatch=dispatch
        )
        if ok and require_substantive and res["skipped"] and not room.closed and not room.state.get("debate_cancelled"):
            res, ok, err, cancelled = _run_turn_with_retry(
                room, ai, _PROBE_FOLLOWUP, debate_defer=True, dispatch=dispatch
            )
        if not ok:
            if not cancelled:
                with errors_lock:
                    failed_errors[ai] = err
            elif room.state.get("debate_cancelled") and hasattr(room, "abort_blind_peers"):
                others = [p for p in pending_ais if p != ai]
                if others:
                    room.abort_blind_peers(others, ai)
            return
        with room.lock:
            if room.closed or room.state.get("debate_cancelled"):
                return
            posts = room.state.get("debate_blind_posts", {}).get(ai, ())
            cp["blind_results"][ai] = res
            cp["blind_posts"][ai] = [[text, atts] for text, atts in posts]
            if ai not in cp["done"]:
                cp["done"].append(ai)
            done = room.state.get("debate_blind_done")
            if isinstance(done, list) and ai not in done:
                done.append(ai)
            room.save_meta()

    threads = [
        threading.Thread(target=_worker, args=(ai,), daemon=True, name=f"debate-blind-{room.id}-{ai}")
        for ai in pending_ais
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return failed_errors


def run(room):
    state = room.meta["debate"]
    device = state.get("device", "")
    context = access.DispatchContext.from_speaker("你", device) if device else None
    dispatch = {"dispatch": context} if context else {}
    status = "failed"
    try:
        while True:
            with room.lock:
                if room.state["debate_cancelled"]:
                    return
                cp = state.get("checkpoint")
                if isinstance(cp, dict) and cp.get("stage") == "summarizing":
                    break
                rounds = state["completed_rounds"]
                if state["max_rounds"] is not None and rounds >= state["max_rounds"]:
                    if state["max_rounds"] == 0:
                        room.system_note("最多轮数为 0，直接由总结人作答")
                    else:
                        room.system_note("已达到最多轮数，进入论道总结")
                    break
                if state["finish_requested"] and _min_targets_met(state):
                    room.system_note("已按你的收尾请求进入论道总结")
                    break
                if isinstance(cp, dict) and cp.get("round") == rounds and cp.get("stage") in ("blind", "round"):
                    is_blind = cp["stage"] == "blind"
                else:
                    is_blind = bool(state.get("blind_first", True)) and rounds == int(state.get("phase_start_round", 0))
                    cp = None
                require_substantive = _needs_more_effective(state)
                finish_candidate = _finish_candidate(state, rounds, require_substantive)
            ready = True
            round_substantive = False
            if is_blind:
                with room.lock:
                    if room.state["debate_cancelled"]:
                        return
                    participants = list(state["participants"])
                    if not isinstance(cp, dict) or cp.get("stage") != "blind" or cp.get("round") != rounds:
                        cp = _new_checkpoint("blind", rounds)
                        state["checkpoint"] = cp
                    else:
                        cp["failed_agents"] = []
                    already_done = [ai for ai in participants if ai in cp["done"]]
                    pending_ais = [ai for ai in participants if ai not in cp["done"]]
                    if pending_ais:
                        room.state["debate_blind_posts"] = {ai: [] for ai in pending_ais}
                        room.state["debate_blind_done"] = list(already_done)
                        state["speaker"] = "、".join(pending_ais)
                    room.save_meta()
                failed_errors = {}
                if pending_ais:
                    turn = _blind_turn_prompt(state, rounds, require_substantive=require_substantive,
                                              finish_candidate=finish_candidate)
                    failed_errors = _run_blind_workers(room, pending_ais, cp, turn, require_substantive, dispatch)
                with room.lock:
                    room.state.pop("debate_blind_posts", None)
                    room.state.pop("debate_blind_done", None)
                    if room.closed:
                        return
                    if room.state["debate_cancelled"]:
                        _flush_unpublished_blind(room, state)
                        room.save_meta()
                        return
                    missing = [ai for ai in participants if ai not in cp["done"]]
                    if missing:
                        cp["failed_agents"] = missing
                        first_ai = missing[0]
                        state["last_error"] = {
                            "ai": first_ai,
                            "stage": "blind",
                            "message": _short_error(failed_errors.get(first_ai) or ("%s 本轮未完成" % first_ai), 240),
                            "retries": AUTO_RETRY_LIMIT,
                        }
                        room.save_meta()
                        return
                    ready, round_substantive = _publish_blind_results(
                        room,
                        participants,
                        cp["blind_results"],
                        cp["blind_posts"],
                        rounds,
                        require_substantive=require_substantive,
                        already_published=cp.get("published_agents"),
                        allow_finish=finish_candidate,
                    )
                    pub = list(cp.get("published_agents") or ())
                    for ai in participants:
                        if ai not in pub:
                            pub.append(ai)
                    cp["published_agents"] = pub
            else:
                with room.lock:
                    if room.state["debate_cancelled"]:
                        return
                    participants = list(state["participants"])
                    if not isinstance(cp, dict) or cp.get("stage") != "round" or cp.get("round") != rounds:
                        cp = _new_checkpoint("round", rounds)
                        state["checkpoint"] = cp
                    else:
                        cp["failed_agents"] = []
                    done_set = set(cp["done"])
                    ready = bool(cp.get("ready", True)) and finish_candidate
                    round_substantive = bool(cp.get("substantive", False))
                    room.save_meta()
                turn = _round_turn_prompt(state, rounds, require_substantive=require_substantive,
                                          finish_candidate=finish_candidate)
                for ai in participants:
                    if ai in done_set:
                        continue
                    with room.lock:
                        if room.state["debate_cancelled"]:
                            return
                        state["speaker"] = ai
                        room.save_meta()
                    reply, ok, err, cancelled = _run_turn_with_retry(room, ai, turn, dispatch=dispatch)
                    if not ok:
                        if not cancelled:
                            with room.lock:
                                cp["failed_agents"] = [ai]
                                state["last_error"] = {
                                    "ai": ai,
                                    "stage": "round",
                                    "message": _short_error(err, 240),
                                    "retries": AUTO_RETRY_LIMIT,
                                }
                                room.save_meta()
                        return
                    _, is_ready, is_skipped = parse_turn(reply)
                    if require_substantive and is_skipped:
                        with room.lock:
                            if room.state["debate_cancelled"]:
                                return
                        reply, ok, err, cancelled = _run_turn_with_retry(room, ai, _PROBE_FOLLOWUP, dispatch=dispatch)
                        if not ok:
                            if not cancelled:
                                with room.lock:
                                    cp["failed_agents"] = [ai]
                                    state["last_error"] = {
                                        "ai": ai,
                                        "stage": "round",
                                        "message": _short_error(err, 240),
                                        "retries": AUTO_RETRY_LIMIT,
                                    }
                                    room.save_meta()
                            return
                        _, is_ready, is_skipped = parse_turn(reply)
                    if is_skipped:
                        note = "未提出新补充，跳过发言" if require_substantive else "无异议，跳过发言" if finish_candidate else "无补充，跳过发言"
                        room.system_note("%s 第 %d 轮%s" % (ai, rounds + 1, note))
                    else:
                        round_substantive = True
                    ready = ready and (is_ready or is_skipped) and not require_substantive and finish_candidate
                    with room.lock:
                        if room.state["debate_cancelled"]:
                            return
                        if ai not in cp["done"]:
                            cp["done"].append(ai)
                        cp["ready"] = ready
                        cp["substantive"] = round_substantive
                        cp["failed_agents"] = []
                        room.save_meta()
            with room.lock:
                if room.state["debate_cancelled"]:
                    return
                state["completed_rounds"] += 1
                if round_substantive:
                    state["effective_rounds"] = int(state.get("effective_rounds") or 0) + 1
                elif _needs_more_effective(state):
                    room.system_note("第 %d 轮全员跳过，未计入有效讨论轮数；本场仍处强制深挖阶段" % state["completed_rounds"])
                state["checkpoint"] = None
                state["last_error"] = None
                hit_ready = ready and _min_targets_met(state)
                hit_max = state["max_rounds"] is not None and state["completed_rounds"] >= state["max_rounds"]
                hit_finish = state["finish_requested"] and _min_targets_met(state)
                if hit_ready or hit_max or hit_finish:
                    # Transition atomically to summarizing so clients never observe
                    # running state with completed_rounds >= max_rounds (e.g. 4/3).
                    state.update(
                        status="summarizing",
                        speaker=state["moderator"],
                        checkpoint=_new_checkpoint("summarizing", state["completed_rounds"]),
                    )
                    room.save_meta()
                    if hit_ready:
                        room.system_note("本轮全员可总结或无新增异议，进入论道总结")
                    elif hit_max:
                        room.system_note("已达到最多轮数，进入论道总结")
                    else:
                        room.system_note("已按你的收尾请求进入论道总结")
                    break
                room.save_meta()
        with room.lock:
            if room.state["debate_cancelled"]:
                return
            ai = state["moderator"]
            cp = state.get("checkpoint")
            if not isinstance(cp, dict) or cp.get("stage") != "summarizing":
                cp = _new_checkpoint("summarizing", state["completed_rounds"])
            state.update(status="summarizing", speaker=ai, checkpoint=cp)
            room.save_meta()
        prompt = ("【论道最终回答】议题：%s\n请综合本次论道，给出可以直接交给用户的最终答案，"
                  "说明采纳的观点和理由、仍存在的分歧。若没有进行辩论，直接作答。需要查证可使用只读工具。"
                  % state["topic"])
        if state.get("feedback"):
            prompt += "\n请回应用户本次补充的意见：\n" + state["feedback"]
        _, ok, err, cancelled = _run_turn_with_retry(room, ai, prompt, debate_summary=True, dispatch=dispatch)
        if ok:
            status = "completed"
            with room.lock:
                state["checkpoint"] = None
                state["last_error"] = None
        elif not cancelled:
            with room.lock:
                cp["failed_agents"] = [ai]
                state["last_error"] = {
                    "ai": ai,
                    "stage": "summarizing",
                    "message": _short_error(err, 240),
                    "retries": AUTO_RETRY_LIMIT,
                }
    except Exception as error:
        room.system_note("论道运行失败：%s" % error)
        with room.lock:
            state["last_error"] = {
                "ai": state.get("speaker") or "",
                "stage": (state.get("checkpoint") or {}).get("stage") or "round",
                "message": _short_error(error, 240),
                "retries": 0,
            }
    finally:
        with room.lock:
            room.state.pop("debate_blind_posts", None)
            room.state.pop("debate_blind_done", None)
            room.state.pop("blind_aborted", None)
            room.state.pop("debate_retrying", None)
            room.state.pop("debate_cancel_event", None)
            if room.state["debate_cancelled"]:
                status = "cancelled"
            state.update(status=status, speaker=None)
            if status != "completed":
                state.update(resume_id=secrets.token_hex(12), resume_from=len(room.messages))
            room.state["debate_active"] = False
            room.save_meta()
            if status == "failed":
                cp = state.get("checkpoint")
                stashed = [a for a in (cp.get("done") or ()) if a not in set(cp.get("published_agents") or ())] if isinstance(cp, dict) and cp.get("stage") == "blind" else []
                if stashed:
                    room.system_note(
                        "论道未完成（已保留断点与 %s 的首轮独立发言）。检查 Agent 状态后可点击「从断点恢复」，或移出离线成员继续。"
                        % "、".join(stashed)
                    )
                else:
                    room.system_note("论道未完成（已保留断点）。已收到的发言仍在会话中，检查 Agent 状态后可点击「从断点恢复」，或移出离线成员继续。")
