"""Run a read-only, round-based debate using the room's existing Agent sessions."""

import threading

from . import access, execution, registry
from .common import MAX_ANN, is_archived

READY = "【可总结】"
PASS = "【跳过】"


def parse_turn(raw):
    text = (raw or "").strip()
    ready = text.endswith(READY)
    body = text.removesuffix(READY).rstrip() if ready else text
    skipped = body.strip() in ("", PASS)
    if skipped:
        body = ""
    return body, ready, skipped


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


def snapshot(room):
    value = room.meta.get("debate")
    if not value:
        return None
    value = dict(value)
    value.setdefault("min_effective_rounds", None)
    value["effective_rounds"] = int(value.get("effective_rounds") or 0)
    active = bool(room.state.get("debate_active"))
    if not active and value["status"] in ("running", "summarizing"):
        value.update(status="interrupted", speaker=None)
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


def start(room, data, device=""):
    topic = data.get("topic")
    if "min_rounds" in data or "max_rounds" in data:
        minimum, maximum = data.get("min_rounds", 0), data.get("max_rounds")
    else:
        from . import conn_settings
        _defs = conn_settings.effective()
        minimum, maximum = _defs.get("debate_min_rounds", 0), _defs.get("debate_max_rounds")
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
        room.meta["debate"] = {"topic": topic.strip(), "participants": list(participants), "moderator": moderator,
                               "min_rounds": minimum, "max_rounds": maximum, "min_effective_rounds": min_effective,
                               "completed_rounds": 0, "effective_rounds": 0,
                               "phase_start_round": 0, "blind_first": bool(data.get("blind_first", True)),
                               "feedback": "", "status": "running", "speaker": None, "finish_requested": False,
                               "device": device}
        room.save_meta()
        room.state["debate_active"] = True
        room.state["debate_cancelled"] = False
        room.system_note("开始论道：" + topic.strip())
        state = snapshot(room)
        threading.Thread(target=run, args=(room,), daemon=True, name="debate-" + room.id).start()
        return state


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
        }
        room.save_meta()
        room.state["debate_active"] = True
        room.state["debate_cancelled"] = False
        room.system_note("继续论道：" + prev["topic"])
        state = snapshot(room)
        threading.Thread(target=run, args=(room,), daemon=True, name="debate-" + room.id).start()
        return state


def finish(room):
    with room.lock:
        state = room.meta.get("debate") or {}
        if not room.state.get("debate_active") or state.get("status") not in ("running", "summarizing"):
            raise ValueError("没有正在进行的论道")
        state["finish_requested"] = True
        room.save_meta()
        return snapshot(room)


_PROBE_FOLLOWUP = (
    "当前尚未达到最少有效讨论轮数，暂不允许跳过或提前结束。"
    "即便你大致赞同当前方向，也请从最刁钻的边界条件、反例、隐含假设漏洞或潜在失败场景中找至少一点给出具体补充或质疑。"
    "需要查证可使用只读工具。"
)


def _blind_turn_prompt(state, rounds, require_substantive=False):
    head = (
        "【论道第 %d 轮（基于用户反馈独立表态）】议题：%s\n用户最新反馈：%s\n请结合用户最新反馈，独立说明你的立场和依据（本轮其他成员的观点将在全员完成后一并公开）。"
        % (rounds + 1, state["topic"], state["feedback"])
        if state.get("feedback") and rounds > 0
        else "【论道第 %d 轮（独立表态）】议题：%s\n请独立说明你的立场和依据（本轮其他成员的观点将在全员完成后一并公开）。"
        % (rounds + 1, state["topic"])
    )
    if require_substantive:
        eff = int(state.get("effective_rounds") or 0)
        target = int(state.get("min_effective_rounds") or 0)
        return (
            head
            + "当前尚未达到最少有效讨论轮数（当前有效 %d/%d 轮），本轮禁止跳过或提前结束。"
            "即便你认同大方向，也必须从边界条件、反例、隐含假设、失败风险或替代方案中找至少一个刁钻点展开补充或质疑。需要查证可使用只读工具。"
            % (eff, target)
        )
    return (
        head
        + "如果没有新的补充或异议，可直接只回复 %s 跳过本轮发言。"
        "如果已经可以给出最终回答，在末尾另起一行写 %s。需要查证可使用只读工具。"
        % (PASS, READY)
    )


def _round_turn_prompt(state, rounds, require_substantive=False):
    head = "【论道第 %d 轮】议题：%s\n请针对已出现的观点提出反驳、补充或修正。" % (rounds + 1, state["topic"])
    if require_substantive:
        eff = int(state.get("effective_rounds") or 0)
        target = int(state.get("min_effective_rounds") or 0)
        return (
            head
            + "当前尚未达到最少有效讨论轮数（当前有效 %d/%d 轮），本轮禁止跳过或提前结束。"
            "即便没有明显异议，也必须从边界条件、反例、隐含假设、失败风险或替代路径中找至少一个刁钻点进行补充分析。需要查证可使用只读工具。"
            % (eff, target)
        )
    return (
        head
        + "如果没有新的补充或异议，可直接只回复 %s 跳过本轮发言（后续若再有异议仍可发言）。"
        "如果已经可以给出最终回答，在末尾另起一行写 %s。需要查证可使用只读工具。"
        % (PASS, READY)
    )


def _publish_blind_results(room, participants, results, posts, rounds, require_substantive=False):
    """Publish every completed blind-round reply and return (ready, has_substantive)."""
    ready = True
    has_substantive = False
    for ai in participants:
        res = results.get(ai)
        if res is None:
            continue
        if res["skipped"]:
            note = "未提出新补充，跳过发言" if require_substantive else "无异议，跳过发言"
            room.system_note("%s 第 %d 轮%s" % (ai, rounds + 1, note))
        else:
            has_substantive = True
            for text, attachments in posts.get(ai, ()):
                room.post_progress(ai, text, attachments)
            room.add_message(ai, res["text"], to_user=False, origin="debate", progress=res.get("progress"),
                             duration=res.get("duration"))
        ready = ready and (res["ready"] or res["skipped"]) and not require_substantive
    return ready, has_substantive


def _run_blind_workers(room, participants, tags, turn, require_substantive, dispatch):
    results, errors = {}, []
    results_lock = threading.Lock()
    blind_failed = threading.Event()

    def _abort_others(failed_ai):
        if room.closed or room.state.get("debate_cancelled") or blind_failed.is_set():
            return
        blind_failed.set()
        others = [p for p in participants if p != failed_ai]
        room.abort_blind_peers(others, failed_ai)

    def _worker(ai, tag):
        try:
            res = room.process_job(ai, tag, debate_prompt=turn, debate_defer=True, **dispatch)
            if (
                res is not None
                and require_substantive
                and res["skipped"]
                and not room.closed
                and not room.state.get("debate_cancelled")
            ):
                with room.lock:
                    retry_tag = room.job_tag(ai)
                res = room.process_job(ai, retry_tag, debate_prompt=_PROBE_FOLLOWUP, debate_defer=True, **dispatch)
        except Exception as exc:
            with results_lock:
                errors.append(exc)
            _abort_others(ai)
            return
        with results_lock:
            results[ai] = res
        if res is None:
            _abort_others(ai)
        else:
            with room.lock:
                done = room.state.get("debate_blind_done")
                if isinstance(done, list) and ai not in done:
                    done.append(ai)

    threads = [threading.Thread(target=_worker, args=(ai, tag), daemon=True,
                                name=f"debate-blind-{room.id}-{ai}") for ai, tag in tags]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results, errors


def run(room):
    state = room.meta["debate"]
    device = state.get("device", "")
    context = access.DispatchContext.from_speaker("你", device) if device else None
    dispatch = {"dispatch": context} if context else {}
    status = "failed"
    try:
        while True:
            with room.lock:
                rounds = state["completed_rounds"]
                if room.state["debate_cancelled"]:
                    return
                if rounds == state["max_rounds"] or (state["finish_requested"] and _min_targets_met(state)):
                    break
                is_blind = bool(state.get("blind_first", True)) and rounds == int(state.get("phase_start_round", 0))
                require_substantive = _needs_more_effective(state)
            ready = True
            round_substantive = False
            if is_blind:
                with room.lock:
                    if room.state["debate_cancelled"]:
                        return
                    participants = list(state["participants"])
                    tags = [(ai, room.job_tag(ai)) for ai in participants]
                    room.state["debate_blind_posts"] = {ai: [] for ai in participants}
                    room.state["debate_blind_done"] = []
                    state["speaker"] = "、".join(participants)
                    room.save_meta()
                turn = _blind_turn_prompt(state, rounds, require_substantive=require_substantive)
                results, errors = _run_blind_workers(room, participants, tags, turn, require_substantive, dispatch)
                with room.lock:
                    posts = room.state.pop("debate_blind_posts", {})
                    room.state.pop("debate_blind_done", None)
                    if not room.closed:
                        ready, round_substantive = _publish_blind_results(
                            room, participants, results, posts, rounds, require_substantive=require_substantive
                        )
                    if room.closed or room.state["debate_cancelled"] or errors or any(results.get(ai) is None for ai in participants):
                        if errors:
                            raise errors[0]
                        return
            else:
                turn = _round_turn_prompt(state, rounds, require_substantive=require_substantive)
                for ai in state["participants"]:
                    with room.lock:
                        if room.state["debate_cancelled"]:
                            return
                        state["speaker"] = ai
                        tag = room.job_tag(ai)
                    reply = room.process_job(ai, tag, debate_prompt=turn, **dispatch)
                    if not reply:
                        return
                    _, is_ready, is_skipped = parse_turn(reply)
                    if require_substantive and is_skipped:
                        with room.lock:
                            if room.state["debate_cancelled"]:
                                return
                            retry_tag = room.job_tag(ai)
                        reply = room.process_job(ai, retry_tag, debate_prompt=_PROBE_FOLLOWUP, **dispatch)
                        if not reply:
                            return
                        _, is_ready, is_skipped = parse_turn(reply)
                    if is_skipped:
                        note = "未提出新补充，跳过发言" if require_substantive else "无异议，跳过发言"
                        room.system_note("%s 第 %d 轮%s" % (ai, rounds + 1, note))
                    else:
                        round_substantive = True
                    ready = ready and (is_ready or is_skipped) and not require_substantive
            with room.lock:
                state["completed_rounds"] += 1
                if round_substantive:
                    state["effective_rounds"] = int(state.get("effective_rounds") or 0) + 1
                elif _needs_more_effective(state):
                    room.system_note("第 %d 轮全员跳过，未计入有效讨论轮数（当前有效 %d/%d 轮）" % (
                        state["completed_rounds"], int(state.get("effective_rounds") or 0), int(state["min_effective_rounds"])))
                room.save_meta()
                if ready and _min_targets_met(state):
                    break
        ai = state["moderator"]
        with room.lock:
            if room.state["debate_cancelled"]:
                return
            state.update(status="summarizing", speaker=ai)
            room.save_meta()
            tag = room.job_tag(ai)
        prompt = ("【论道最终回答】议题：%s\n请综合本次论道，给出可以直接交给用户的最终答案，"
                  "说明采纳的观点和理由、仍存在的分歧。若没有进行辩论，直接作答。需要查证可使用只读工具。"
                  % state["topic"])
        if state.get("feedback"):
            prompt += "\n请回应用户本次补充的意见：\n" + state["feedback"]
        if room.process_job(ai, tag, debate_prompt=prompt, debate_summary=True, **dispatch):
            status = "completed"
    except Exception as error:
        room.system_note("论道运行失败：%s" % error)
    finally:
        with room.lock:
            room.state.pop("debate_blind_posts", None)
            room.state.pop("debate_blind_done", None)
            room.state.pop("blind_aborted", None)
            if room.state["debate_cancelled"]:
                status = "cancelled"
            state.update(status=status, speaker=None)
            room.state["debate_active"] = False
            room.save_meta()
            if status == "failed":
                room.system_note("论道未完成。已收到的发言仍在会话中，可检查 Agent 状态后重试。")
