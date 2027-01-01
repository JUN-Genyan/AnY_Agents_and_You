"""Room runner. Methods bound by bridge.room.Room."""
import json
import math
import queue
import subprocess
import re
import secrets
import threading
import time
from datetime import datetime
from dataclasses import replace
from typing import TYPE_CHECKING

from . import access, agents, app_settings, common, debate, detached_jobs, devices, execution, model_catalog, registry
from . import group_dispatch as group
from . import group_semantic, task_waits
from . import workspace as ws
from .common import get_logger, is_archived, kill_tree, mentions, mode_key
from .guard import guard, owner as guard_owner

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def add_turn_failure(self: "Room", ai, text, mode, source, step=None, retryable=True, receipt=None, *, dispatch=None, execution_id=""):
    with self.lock:
        if source in self.recalled:
            return
        saved = self.meta["steps"].get(str(step), {})
        can_undo = bool(saved and not saved.get("commands") and not saved.get("outside")
                        and not any(f.get("nb") for f in saved["files"]))
        context = dispatch or self.turn_dispatch.get(ai) or self.dispatch_context(source, mode)
        active = self.state.get("active_executions", {}).get(ai)
        if not execution_id and active and active["task_id"] == source:
            execution_id = active["execution_id"]
        self.add_message("系统", text or "%s 执行失败" % ai, source=source,
                         execution_id=execution_id,
                         progress=self.live.get(ai, {}).get("details"), duration=self.turn_secs(ai), receipt=receipt,
                         failure={"ai": ai, "mode": mode, "step": step, "undo_possible": can_undo,
                                  "dispatch": context.stored() if context else None,
                                  "changes": "recorded" if step is not None else "none" if mode == "discuss" else "unknown",
                                  "retryable": bool(retryable and source is not None)})


def _approval_active(self: "Room", ai):
    return (not self.closed and ai in self.state["running"] and ai not in self.state["stopped"]
            and not self.turn_recalled(ai) and not self.turn_revoked(ai)
            and self.active_member_mode(ai) == "work"
            and all(access.allowed(self, ai, perm) for perm in ("read", "post", "work")))


def request_turn_approval(self: "Room", ai, title):
    from . import room as api
    timeout = max(0.1, float(app_settings.get("approval_timeout_seconds") or api.APPROVAL_TIMEOUT))
    deadline = time.monotonic() + timeout
    expires_at = time.time() + timeout
    timed_out = False
    approval_title = title[:300]
    with self.turn_ready:
        if not self._approval_active(ai) or ai in self.turn_approvals:
            return False
        approval = {
            "id": secrets.token_urlsafe(12),
            "ai": ai,
            "title": approval_title,
            "timeout": int(math.ceil(timeout)),
            "expires_at": round(expires_at, 3),
        }
        pending = {"request": approval, "decision": None, "deadline": deadline}
        self.turn_approvals[ai] = pending
        try:
            self.add_message("系统", "%s 正在等待确认：%s" % (ai, approval["title"]),
                             source=self.turn_sources.get(ai), approval=approval)
            while self._approval_active(ai):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                if pending["decision"] is not None:
                    return pending["decision"] == "allow"
                self.turn_ready.wait(min(remaining, 0.5))
            if timed_out and pending["decision"] is None and self._approval_active(ai):
                self.system_note("%s 的工具确认已超时（%d 秒），操作已自动拒绝：%s" % (
                    ai, int(math.ceil(timeout)), approval["title"],
                ))
            return False
        finally:
            self.turn_approvals.pop(ai, None)


def resolve_turn_approval(self: "Room", approval_id, decision):
    with self.turn_ready:
        for ai, pending in self.turn_approvals.items():
            if pending["request"]["id"] != approval_id:
                continue
            if (pending["decision"] is not None or decision not in ("allow", "deny")
                    or time.monotonic() >= pending["deadline"] or not self._approval_active(ai)):
                break
            pending["decision"] = decision
            self.turn_ready.notify_all()
            return True, ""
        return False, "这项审批已失效"


def _retry_candidate(self: "Room", message_id):
    if not 0 <= message_id < len(self.messages):
        return None, None, "找不到可重试的失败消息"
    message = self.messages[message_id]
    failure = message.get("failure") or {}
    ai = str(failure.get("ai") or "")
    source = message.get("source_message")
    replacement = (group.find(self, source) or {}).get("taken_over")
    if message.get("branch_id", "") != self.meta.get("branch_id", "") or (replacement and replacement != ai):
        return None, None, "任务已切换分支或交由替补处理"
    if (not failure.get("retryable") or source in self.recalled or message_id in self.recalled
            or self.turn_failures.get(ai, {}).get("id") != message_id or not ai or ai not in self.ais):
        return None, None, "这条失败消息已失效"
    if (self.closed or is_archived(self.meta["status"]) or self.state.get("debate_active")
            or self.busy_for(ai) or self.meta["handed_off"].get(ai)
            or execution.binding(self, ai)["phase"] != "ready"
            or not access.allowed(self, ai, "read") or not access.allowed(self, ai, "post")):
        return None, None, "该成员现在无法重试"
    if self.member_mode(ai) != failure["mode"]:
        return None, None, "成员的工作模式已变化，请确认后重新发消息"
    context = access.DispatchContext.restore(failure["dispatch"]) if failure.get("dispatch") else self.dispatch_context(source, failure["mode"])
    if context and context.recalled(self.recalled):
        return None, None, "原任务引用的消息已撤回"
    if context is None or (error := access.can_dispatch(self, context, ai)):
        return None, None, "原任务的派发权限已变更" if context is None else error
    return failure, source, ""


def retry_preview(self: "Room", message_id):
    with self.lock:
        failure, _, error = self._retry_candidate(message_id)
        if not failure:
            return False, error, None
        if not failure.get("undo_possible"):
            return False, "这一步的改动无法完整撤回", None
    return self.undo_preview(failure["step"])


def retry_turn(self: "Room", message_id, action, device=""):
    with self.lock:
        failure, source, error = self._retry_candidate(message_id)
        if not failure:
            return False, error
        if action not in ("continue", "undo"):
            return False, "未知的重试方式"
        ai = failure["ai"]
        if action == "undo":
            if not failure.get("undo_possible"):
                return False, "这一步的改动无法完整撤回"
    if action == "undo":
        ok, error = self.undo_step(failure["step"])
        if not ok:
            return False, error
    with self.lock:
        failure, source, error = self._retry_candidate(message_id)
        if not failure:
            return False, error
        self.add_message("系统", "你让 %s 重试" % ai, source=source, retry_ai=ai)
        self.state["chain"] = 0
        context = access.DispatchContext.restore(failure["dispatch"]) if failure.get("dispatch") else self.dispatch_context(source, failure["mode"])
        context = context.retry(message_id, self.messages[message_id].get("execution_id", ""))
        if device:
            context = replace(context, retry_device=device)
        self.enqueue(ai, user=True, source=source, dispatch=context)
        return True, ""


def ai_lock(self: "Room", ai):
    with self._locks_guard:
        lk = self.ai_locks.get(ai)
        if lk is None:
            lk = self.ai_locks[ai] = threading.RLock()
        return lk


def job_tag(self: "Room", ai):
    return "%s#%d" % (self.id, self.state["epoch"].get(ai, 0))


def busy_for(self: "Room", ai=None):
    with self.lock:
        if ai is None:
            return bool(self._step_lock.locked() or self._undoing or self._recovering or self.state["running"] or self.pending or self.state["compacting"] or self.state.get("debate_active"))
        return ai in self.state["running"] or any(job[0] == ai for job in self.pending) or ai in self.state["compacting"]


def queued_count(self: "Room"):
    """排着还没开始的：等着回话的 AI + 等着压缩的 AI。"""
    return len(self.pending) + len([a for a in self.state["compacting"] if "compact:" + a not in self.state["running"]])


def dispatch_context(self: "Room", source, ceiling=None):
    if source is None:
        post = {}
    elif type(source) is int and 0 <= source < len(self.messages):
        post = self.messages[source]
    else:
        return None
    root = post.get("speaker", "你")
    return access.DispatchContext.from_speaker(root, post.get("dispatch_device", ""), ceiling or self.mode())


def enqueue(self: "Room", ai, user=False, source=None, dispatch=None):
    """排上一个 AI 的回复。已排上还没开始的不重复排（它开始时才取增量，自然会看到新消息）。
    user=True（用户发言触发）：立刻开线程，和另一个 AI 并行；
    user=False（AI 之间的对话）：进这场会议的串行队列，一个跑完下一个才开始。两种都要等自己 AI 的锁（同一个 AI 永远串行）。"""
    with self.lock:
        # 用户发话不能被串行队列挡住：它已经排在 AI 之间的队列里（前面可能是别人的长活）时，照样马上另开一个并行的。
        # 队列里那份轮到时发现该看的都看过了，会自己跳过。
        context = dispatch or self.dispatch_context(source)
        if context is None:
            return
        job = (ai, self.job_tag(ai), source, context)
        if job in self.pending and not user:
            return
        self.pending.append(job)
        if user:
            common.context_thread(target=self.run_job, args=(job, True), daemon=True).start()
        else:
            self.jobs.put(job)


def make_reply(self: "Room", mid, part=None):
    """用户引用的那条：只认会议里真有的、人或 AI 说的话；摘一段原文（太长截断）。part = 用户在那条里选中的一段（右键引用），有就只引这段。"""
    from . import room as api
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return None
    with self.lock:
        if not 0 <= mid < len(self.messages) or mid in self.recalled:
            return None
        m = self.messages[mid]
    if m["speaker"] not in ("你",) + tuple(common.AIS):
        return None
    t = re.sub(r"(\*\*|__|~~|`+|^#+\s*|^\s*[-*>]\s+)", "", m.get("text") or "", flags=re.M)   # 摘要里不要 markdown 符号
    t = " ".join(t.split())
    part = " ".join(str(part or "").split())
    if part:
        return {"id": mid, "speaker": m["speaker"], "part": True,
                "text": part[:api.QUOTE_LEN] + ("…" if len(part) > api.QUOTE_LEN else "")}
    if not t:
        t = "（附件）" if m.get("attachments") else ""
    return {"id": mid, "speaker": m["speaker"], "text": t[:api.QUOTE_LEN] + ("…" if len(t) > api.QUOTE_LEN else "")}


def send_once(self: "Room", data, device, *, allow_ai_dispatch: bool | None = None, source_device: dict | None = None):
    """Serialize a retry with its original send, including enqueue and the durable receipt."""
    selected, relay = data.get("targets"), data.get("relay_targets")
    try:
        group.check_targets(selected)
        group.check_targets(relay)
    except ValueError as exc:
        return 400, {"error": str(exc)}
    request_id = data.get("request_id")
    receipt = None
    if request_id is not None:
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id):
            return 400, {"error": "无效的发送编号"}
        key = ws.sha256_of(json.dumps([device or "", request_id]).encode())
        payload = {field: data.get(field) for field in ("text", "attachments", "reply_to", "reply_part")}
        for field in ("targets", "relay_targets", "wait_message_id", "branch_id"):
            if data.get(field) is not None:
                payload[field] = data[field]
        digest = ws.sha256_of(json.dumps(payload, sort_keys=True).encode())
        receipt = (key, digest)
    with self.lock:
        if receipt and receipt[0] in self.send_receipts:
            previous, mid = self.send_receipts[receipt[0]]
            if previous != receipt[1]:
                return 409, {"error": "该发送编号已用于另一条消息"}
            if source_device is not None:
                return 200, {"ok": True, "id": mid, "deduplicated": True}
            return 200, {"ok": True, "id": mid}
        if (("expected_room" in data and data["expected_room"] != self.id)
                or ("expected_mode" in data and data["expected_mode"] != self.mode())):
            return 409, {"code": "room_changed", "error": "会话或工作模式已变化，请重新确认后发送"}
        if ("expected_dispatch" in data and device and allow_ai_dispatch is None
                and self.device_can_dispatch(device) != data["expected_dispatch"]):
            return 409, {"code": "room_changed", "error": "设备权限已变化，请重新确认后发送"}
        if ("expected_room" in data and selected is not None
                and any(target not in self.ais for target in selected)):
            return 409, {"code": "room_changed", "error": "接收成员已变化，请重新确认后发送"}
        if (data.get("branch_id", "") != self.meta.get("branch_id", "") or
                ("branch_rev" in data and data["branch_rev"] != self.meta.get("branch_rev", 0))):
            return 409, {"error": "当前任务分支已变化，请确认分支后重新发送"}
        if "preview_rev" in data and data["preview_rev"] != self.meta.get("perm_rev", 0):
            return 409, {"error": "成员、权限或执行端已变化，请重新确认接收者"}
        text = str(data.get("text", "")).strip()
        raw = data.get("attachments", [])
        if isinstance(raw, list) and len(raw) > common.MAX_ATTACH:
            return 400, {"code": "too_many_attachments", "error": f"每条消息最多 {common.MAX_ATTACH} 个附件，请分批发送"}
        atts = self.clean_attachments(raw)
        if not isinstance(raw, list) or len(atts) != len(raw):
            return 400, {"code": "invalid_attachment", "error": "附件无效或已不可用，请移除后重新添加"}
        if not text and not atts:
            return 400, {"error": "empty"}
        reply = self.make_reply(data.get("reply_to"), data.get("reply_part")) if data.get("reply_to") is not None else None
        if reply and self.messages[reply["id"]].get("branch_id", "") != self.meta.get("branch_id", ""):
            return 409, {"error": "请切换到原任务分支再引用该消息"}
        auto = data.get("auto_preview") is True and selected is not None
        expected = None
        if self.meta.get("task_waits") or self.turn_approvals or auto or data.get("wait_message_id") is not None:
            expected = group.plan(self, text, reply, None if auto else selected)
            if expected["wait_hint"] and (not device or self.device_can_dispatch(device)):
                return 409, {"error": expected["wait_hint"]}
            if ("wait_message_id" in data and (data["wait_message_id"] != expected["wait_message_id"]
                    or (data["wait_message_id"] is not None and type(data["wait_message_id"]) is not int))):
                return 409, {"error": "等待的任务已变化，请重新确认接收者"}
            if auto and selected and not self.state.get("debate_active") and selected != expected["targets"]:
                return 409, {"error": "预览与实际成员不一致，请手动选择本次接收者"}
        if not self.handle_message("你", text, atts, reply_to=reply, dispatch_device=device, receipt=receipt,
                                   selected=selected, relay=relay, allow_ai_dispatch=allow_ai_dispatch,
                                   source_device=source_device, preview=expected if auto and selected else None,
                                   ui_lang=data.get("ui_lang")):
            return 409, {"error": "会话已关闭"}
        if receipt:
            # Slash commands may not create a message.
            if receipt[0] not in self.send_receipts:
                self.store.receipt(*receipt)
            _, mid = self.send_receipts.setdefault(receipt[0], (receipt[1], None))
            return 200, {"ok": True, "id": mid}
        return 200, {"ok": True}


def handle_message(self: "Room", speaker, text, attachments=None, origin="room", reply_to=None, source=None,
                   dispatch_errors=None, dispatch_device="", dispatch=None, receipt=None, selected=None, relay=None,
                   execution_id="", preview=None, allow_ai_dispatch: bool | None = None, source_device: dict | None = None,
                   ui_lang=None):
    """记录一条消息并按 @ 路由。origin：room = 用户或会议室自己叫起来的 AI；external = 会议室外的 claude/codex（/api/post、MCP）。"""
    external = origin == "external"
    with self.lock:
        if self.closed or source in self.recalled or (speaker in self.state["stopped"] and not external):
            return False
        active_context = dispatch or self.turn_dispatch.get(speaker)
        if execution_id and active_context and active_context.recalled(self.recalled):
            return False
        if allow_ai_dispatch is not None:
            allow_dispatch = bool(allow_ai_dispatch)
        else:
            allow_dispatch = not dispatch_device or self.device_can_dispatch(dispatch_device)
        if external and speaker in self.state.get("debate_blind_posts", {}):
            return self.post_progress(speaker, text, attachments) is not None
        cmd = text.strip().lower().split()
        if allow_dispatch and speaker == "你" and selected is None and not attachments and cmd and cmd[0] == "/compact" and len(cmd) <= 2 and set(cmd[1:]) <= set(common.AIS):
            self.request_compact(cmd[1:] or self.ais)
            return True
        outside_human = access.human(speaker)
        human = speaker == "你" or outside_human
        plan = None
        if speaker == "你":
            plan = preview or group.plan(self, text, reply_to, selected, relay)
            if preview and relay is not None:
                plan["relay"] = [a for a in plan["relay"] if a in relay]
            targets = plan["targets"]
            plan["request_id"] = receipt[0] if receipt else None
            if allow_dispatch and not reply_to and not attachments and not external and targets:
                group_semantic.observe(self, plan, text, dispatch_device, selected is not None and preview is None)
            to_user = False
        elif human:
            names = mentions(text)
            want = [n for n in names if n != "用户"]
            targets = [n for n in want if n in self.ais]
            if want and not targets and dispatch_errors is not None:
                dispatch_errors.extend({"agent": name, "reason": "此 Agent 不在本会话"} for name in want)
            to_user = False
        elif speaker in self.ais:
            # external 的 @自己 也要叫会议室里的同名 AI，所以不排除
            names = mentions(text, exclude=None if external else speaker)
            targets = [n for n in names if n in self.ais]
            to_user = "用户" in names
        else:
            targets, to_user = [], False
        changes, send_errs = [], []
        wait = None
        proposal = None
        if speaker in self.ais:
            if execution_id and not external and not human and not self.state.get("debate_active"):
                staged_prop = (self.state.get("pending_debate_proposals") or {}).pop(speaker, None)
                text, footer_prop = debate.extract_proposal_footer(text)
                if staged_prop is not None:
                    proposal = staged_prop
                elif footer_prop is not None:
                    try:
                        proposal = debate.normalize_proposal(self, footer_prop, proposer=speaker)
                    except ValueError:
                        proposal = None
            if execution_id and not external and not human:
                text, wait = task_waits.declare(self, speaker, text, source, execution_id, active_context, targets)
            if access.permissions(self, speaker)["board"]:
                text, changes = self.apply_board_cmds(speaker, text)
            if access.permissions(self, speaker)["files"] and not execution.remote(self, speaker):
                text, sent, send_errs = self.apply_send_cmds(text, speaker)
                attachments = (attachments or []) + sent
            if (external and not outside_human) or (not outside_human and not access.permissions(self, speaker)["trigger"]):
                targets = []
            if proposal is not None:
                # Debate proposal is handled directly (auto-start or user confirmation card); do not trigger normal @ relays.
                targets = []
                if not text.strip():
                    text = "已准备好论道提案，请确认参数或直接开始。"
        message = None
        returning = waits = None
        if text or attachments or proposal or not (changes or send_errs):
            if (execution_id and not external and not human and source is not None and active_context
                    and active_context.is_owner() and not self.state.get("debate_active")):
                returning, waits = task_waits.answer(self, speaker, source, active_context, wait)
            if plan and plan["wait_message_id"] is not None and allow_dispatch:
                origin_context = access.DispatchContext.from_speaker("你", dispatch_device, self.mode())
                if not group.unavailable(self, targets[0], origin_context):
                    waits = task_waits.consume(self, plan["wait_message_id"])
            progress = self.live.get(speaker, {}).get("details") if not external else None
            message = self.add_message(speaker, text, attachments, to_user, origin="external" if external else "answer" if not human else None,
                                       reply_to=reply_to, progress=progress, duration=None if external else self.turn_secs(speaker),
                                       source=source, dispatch_device=dispatch_device, receipt=receipt, source_device=source_device,
                                       execution_id=execution_id, waits=waits, debate_proposal=proposal, ui_lang=ui_lang)
            if proposal is not None and message is not None:
                props = self.meta.setdefault("debate_proposals", {})
                props[str(message["id"])] = {"status": "pending"}
                self.save_meta()
                if proposal.get("auto_start") and allow_dispatch and active_context and active_context.is_owner():
                    self.state.setdefault("post_turn_debates", {})[speaker] = (
                        message["id"],
                        proposal,
                        active_context.device or "",
                    )
            if human:
                source = message["id"]
                if plan is not None:
                    if not allow_dispatch or self.state.get("debate_active"):
                        plan["blocked_reasons"].append("permission" if not allow_dispatch else "debate")
                    group.remember(self, source, plan)
                    if not targets and selected is None and plan["baseline_count"] and plan["policy"]["mode"] != "named":
                        self.system_note("未自动唤醒成员，请明确选择接收者。")
        self.board_note(speaker, changes, not_for=None if external else speaker)
        self.send_note(speaker, send_errs)
        if speaker == "你":
            self.state["chain"] = 0
        if self.state.get("debate_active"):
            if human and targets:
                self.system_note("论道进行中，已记录你的发言，暂不单独唤起 %s。" % "、".join(targets))
            return True  # 论道期间的发言仍进记录，调度权留给主持流程
        if not allow_dispatch:
            if targets:
                self.system_note("消息已发送。这台设备尚未获准在本会话派活，请在运行 AnY 的电脑上授权。")
            return True
        context = active_context or self.dispatch_context(source)
        if context is None:
            return True
        if plan and plan["wait_message_id"] is not None:
            context = replace(context, wait_message_id=plan["wait_message_id"], wait_source=plan["wait_source"])
        if not human:
            if (returning and message and returning["ai"] not in targets and access.allowed(self, speaker, "trigger")
                    and message["text"].strip()):
                targets.append(returning["ai"])
            context = context.handoff(speaker, execution_id, message["id"] if message else None)
        for t in targets:
            if error := group.unavailable(self, t, context):
                if dispatch_errors is not None:
                    dispatch_errors.append({"agent": t, "reason": error})
                elif t in self.ais:
                    self.system_note("%s：%s。消息已保留，可稍后点名补发或改派。" % (t, error))
                else:
                    self.system_note("所选成员不在这场会议里，请重新选择。")
                if plan:
                    plan["blocked_reasons"].append("unavailable")
                    self.save_meta()
                continue
            if not human and not group.relay_allowed(self, source, t, context):
                continue
            if plan and t == plan["backup"]:
                self.system_note("主答 %s 离线或命令不可用，本次讨论由预授权的本机 %s 接替，使用该成员额度。" % (plan["policy"]["lead"], t))
            self.enqueue(t, user=human, source=source, dispatch=context)
    return True


def post_progress(self: "Room", ai, text, atts):
    """AI 一轮中途经 bridge 发进来的一句进度 / 文件：照登，但里面的 @ 不叫人（它这一轮还没说完）。"""
    text = (text or "").strip()
    with self.lock:
        if self.turn_recalled(ai) or self.turn_revoked(ai) or ai in self.state["stopped"] or (not text and not atts):
            return None
        blind_posts = self.state.get("debate_blind_posts", {})
        if ai in blind_posts:
            blind_posts[ai].append((text, atts))
            return {"deferred": True}
        return self.add_message(ai, text, atts or None, to_user="用户" in mentions(text, exclude=ai),
                                source=self.turn_sources.get(ai))


def turn_secs(self: "Room", ai):
    since = (self.live.get(ai) or {}).get("since")
    return max(1, int(time.time() - since)) if since else None


def push_live(self: "Room", ai, res):
    """Keep user-visible commentary for the current turn and its final reply."""
    if "answer_delta" in res:
        with self.lock:
            entry = self.live.get(ai)
            if entry is not None and not self.turn_recalled(ai) and ai not in self.state["stopped"]:
                item = res["answer_item"]
                previous = entry.get("answer", "") if entry.get("answer_item") == item else ""
                entry.update(phase="executing", activity=time.time(), answer_item=item, answer=(previous + res["answer_delta"])[-12000:])
                self.events.change(self.id, "live")
        return
    with self.lock:
        t = res.pop("live", None)
        tool = res.pop("tool", None)
        entry = self.live.get(ai)
        if entry is None or self.turn_recalled(ai) or ai in self.state["stopped"]:
            return
        self.events.change(self.id, "live")
        if tool or t:
            entry.update(phase="executing", activity=time.time())
        if tool and (title := tool.strip()[:300]) and title != entry.get("last_tool"):
            entry["last_tool"] = title
            details = entry.get("details", "")
            entry["details"] = (details + ("\n\n" if details else "") + title)[-12000:]
            entry["latest"] = ""
            entry["text"] = title
            entry["time"] = datetime.now().strftime("%H:%M:%S")
        if not t or not (t := t.strip()):
            return
        previous, latest = entry.get("details", ""), entry.get("latest", "")
        if t != latest:
            if latest and t.startswith(latest):
                previous = previous[:-len(latest)]
            entry["details"] = (previous + ("\n\n" if previous else "") + t)[-12000:]
            entry["latest"] = t
        entry["text"] = t if len(t) <= 400 else t[:400] + "…"
        entry["time"] = datetime.now().strftime("%H:%M:%S")


def run_job(self: "Room", job, user):
    ai, tag, source, context = job
    try:
        self.process_job(ai, tag, user, job=job, source=source, dispatch=context)
    except Exception as e:
        if source not in self.recalled:
            self.add_message("系统", "内部错误：%s" % e)


def _worker(self: "Room"):
    while True:
        item = self.jobs.get()
        if item is None:
            return
        self.run_job(item, False)


def device_can_dispatch(self: "Room", device_id):
    return devices.can_dispatch(device_id, self.id, device_id in self.meta.get("dispatch_devices", []))


def request_guest_work(self: "Room", user, agent, task):
    import secrets

    with self.lock:
        if self.closed or is_archived(self.meta["status"]) or not access.human(user):
            raise ValueError("此会话当前无法请求隔离干活")
        if error := access.can_dispatch(self, access.DispatchContext.from_speaker(user), agent):
            raise ValueError(error)
        runner = access.guest_model(agent)
        if not runner or not self._guest_workspace_allows_work(agent):
            raise ValueError("此执行端尚未开放隔离干活")
        now = time.time()
        self.guest_work_requests = {key: value for key, value in self.guest_work_requests.items()
                                    if value["expires"] > now and value["state"] != "finished"}
        if len(self.guest_work_requests) >= 50 or any(value["user"] == user and value["state"] == "pending"
                                                    for value in self.guest_work_requests.values()):
            raise ValueError("已有待审批请求，请稍后再试")
        request_id = secrets.token_hex(16)
        self.guest_work_requests[request_id] = {"id": request_id, "user": user, "agent": agent, "task": task,
            "image": runner["image"], "workspace": self.workdir(),
            "expires": now + 600, "state": "pending"}
        self.add_message("系统", "隔离干活申请 %s · @%s 申请调用 @%s" % (request_id, user, agent), quiet=True)
        return request_id


def _guest_workspace_allows_work(self: "Room", agent):
    scoped = access.workspace_cap(self, agent)
    return (devices.remote_workspace_allowed(self.workdir()) and access.permissions(self, agent)["work"]
            and (scoped is None or (scoped["write"] and scoped["exec"])))


def _guest_work_active(self: "Room", request, state):
    if not request or request["state"] != state or request["expires"] <= time.time():
        return False
    ai, user = request["agent"], request["user"]
    runner = access.guest_model(ai)
    return bool(runner and request["image"] == runner["image"] and self.workdir() == request["workspace"]
                and self._guest_workspace_allows_work(ai)
                and (not request.get("approval_device") or self.device_can_dispatch(request["approval_device"]))
                and not access.can_dispatch(self, access.DispatchContext.from_speaker(user), ai))


def decide_guest_work(self: "Room", request_id, allow, device, reference):
    with self.lock:
        request = self.guest_work_requests.get(request_id)
        if request is None or not self._guest_work_active(request, "pending"):
            raise ValueError("请求已失效、撤回或执行权限已变更")
        if allow and device and not self.device_can_dispatch(device):
            raise ValueError("此审批设备没有本会话的派活权限")
        scoped = access.workspace_cap(self, request["agent"])
        if allow and reference and scoped is not None and not scoped["read"]:
            raise ValueError("此工作区未授予读取资料权限")
        request["state"] = "queued" if allow else "finished"
        self.add_message("系统", "隔离干活申请 %s · %s %s" % (request_id, device or "本机所有者", "批准" if allow else "拒绝"), quiet=True)
        if allow:
            request["reference"] = reference
            request["approval_device"] = device
            user = request["user"]
            context = access.DispatchContext(user, user, principal_id=user, guest_work=request_id)
            self.enqueue(request["agent"], user=True, dispatch=context)


def _run_guest_work(self: "Room", ai, context):
    from . import guest_runner

    def cancelled():
        with self.lock:
            return self.closed or ai in self.state["stopped"] or not self._guest_work_active(request, "running")

    with self.lock:
        request = self.guest_work_requests.get(context.guest_work)
        if request is None or not self._guest_work_active(request, "queued") or request["agent"] != ai or request["user"] != context.root:
            return
        request["state"] = "running"
        payload = "隔离工作请求：\n" + request["task"] + "\n\n所有者批准提供的资料：\n" + request["reference"]
        runner = access.guest_model(ai)
    try:
        result = guest_runner.discuss(runner, payload, cancelled, work=True)
    except OSError:
        result = ""
    with self.lock:
        if not cancelled() and result:
            self.add_message(ai, result, origin="guest-work-result", shared_with=[request["user"]])
        elif not cancelled():
            self.add_message("系统", "隔离干活申请 %s 未生成可审核的结果" % context.guest_work, quiet=True)
        if request["state"] == "running":
            request["state"] = "finished"


def _guest_discussion(self: "Room", ai, source, context):
    from . import guest_runner

    def cancelled():
        with self.lock:
            return (self.closed or self.turn_recalled(ai) or ai in self.state["stopped"]
                    or bool(access.can_dispatch(self, context, ai))
                    or access.guest_model(ai) != runner)

    with self.lock:
        runner = access.guest_model(ai)
        if (type(source) is not int or not 0 <= source < len(self.messages)
                or self.messages[source]["speaker"] != context.root or cancelled()):
            return
        question = str(self.messages[source]["text"])
    try:
        reply = guest_runner.discuss(runner, question, cancelled)
    except OSError:
        reply = ""
    with self.lock:
        if cancelled():
            return
        if reply:
            self.add_message(ai, reply, origin="guest-discussion", source=source)
        else:
            self.add_message(ai, "隔离讨论未收到回复。请联系 Agent 所有人检查执行端。",
                             origin="guest-discussion", source=source)


def process_job(self: "Room", ai, tag, user=False, *, debate_prompt=None, debate_summary=False, debate_defer=False, debate_outcome=None, job=None, source=None, dispatch=None):
    """叫一次 AI。整个过程持有这个 AI 自己的锁（同一个 AI 永远串行）；增量在拿到锁之后才取快照。"""
    from . import room as api
    with self.ai_lock(ai):
        with self.turn_ready:
            self.turn_ready.wait_for(lambda: ai not in self.interrupting and not self._undoing)
            if job is not None:
                if job not in self.pending:
                    return
                self.pending.remove(job)
            forced = ai in self.state["force_work"]   # 先取走：下面提前返回时也不能留到下一轮
            self.state["force_work"].discard(ai)
            if self.closed or source in self.recalled or ai not in self.ais or not access.allowed(self, ai, "read") or not access.allowed(self, ai, "post") or tag != self.job_tag(ai) or self.meta.get("handed_off", {}).get(ai):
                if debate_outcome is not None:
                    if self.closed or self.state.get("debate_cancelled"):
                        debate_outcome.update(stopped=True, retryable=False, error="论道已取消")
                    else:
                        debate_outcome.update(retryable=False, error="%s 当前不可发言或已交接终端" % ai)
                return
            if debate_prompt and self.state.get("debate_cancelled"):
                if debate_outcome is not None:
                    debate_outcome.update(stopped=True, retryable=False, error="论道已取消")
                return
            planned = group.find(self, source)
            if source is not None and (type(source) is not int or not 0 <= source < len(self.messages)
                                       or self.messages[source].get("branch_id", "") != self.meta.get("branch_id", "")):
                self.system_note("任务分支已变化，未继续派发。")
                return
            if planned and ai in (planned.get("backup"), planned.get("taken_over")) and not debate_prompt:
                if (self.mode() != "discuss" or forced or planned["policy"] != group.settings(self)
                        or planned["preview_rev"] != self.meta.get("perm_rev", 0) or not execution.local(self, ai)
                        or not agents.agent_executable(ai)):
                    self.system_note("替补条件已变化，未继续派发。请重新确认。")
                    return
            if planned and planned.get("endpoints", {}).get(ai) != execution.binding(self, ai)["endpoint"]:
                self.system_note("%s 已切换执行端，请确认额度归属后重新点名。" % ai)
                return
            if execution.binding(self, ai)["phase"] != "ready":
                if debate_outcome is not None:
                    debate_outcome.update(retryable=True, error="%s 正在交接或重连执行端" % ai)
                else:
                    self.system_note("%s 正在交接执行端，本条消息已保留；接管完成后再 @ 它处理" % ai)
                return
            context = dispatch or self.dispatch_context(source, "work" if forced else None)
            if context is None:
                if debate_outcome is not None:
                    debate_outcome.update(retryable=False, error="无法获取调度上下文")
                return
            if error := access.can_dispatch(self, context, ai):
                if debate_outcome is not None:
                    debate_outcome.update(retryable=False, error=error)
                else:
                    self.system_note("@%s：%s" % (ai, error))
                return
            mode = access.effective_mode(self, context, ai, "discuss" if debate_prompt else "work" if forced else self.mode())
            if mode == "work" and not devices.dispatch_work_allowed(context.devices(), self.workdir()):
                self.system_note("@%s：请在执行电脑确认开放此工作目录的远程干活权限" % ai)
                return
            context = context.limited(mode)
            if context.is_owner() and not user and not debate_prompt and self.meta.get(ai + "_session") and not self.delta_for(ai)[0]:
                return   # AI 之间的对话排到它时，该看的它已经看过了，不白叫
            self.state["running"].append(ai)
            self.turn_sources[ai] = source
            self.turn_dispatch[ai] = context
            self.live[ai] = {"text": "", "time": "", "since": time.time(), "phase": "starting",
                             "turn": secrets.token_hex(12)}
            self.meta.get("last_stop", {}).pop(ai, None)
            observation = None
        try:
            if context.guest_work:
                self._run_guest_work(ai, context)
                return
            if not context.is_owner():
                self._guest_discussion(ai, source, context)
                return
            if access.is_shared_agent(ai):
                self.live[ai]["phase"] = "waiting"
                from . import agent_shares
                with self.lock:
                    question = str(self.messages[source]["text"]) if (type(source) is int and 0 <= source < len(self.messages)) else ""
                    recent = [
                        f"{m.get('speaker')}: {str(m.get('text') or '')[:300]}"
                        for m in self.messages[max(0, len(self.messages) - 6):]
                        if not m.get("recalled") and not m.get("quiet") and m.get("id") != source
                    ]
                    excerpt = "\n".join(recent)
                try:
                    task = agent_shares.invoke_received_share(
                        ai,
                        room_id=self.id,
                        room_title=self.title(),
                        prompt=question,
                        stage="qa",
                        context_excerpt=excerpt,
                        caller_is_agent=(context.caller != context.root),
                    )
                except agent_shares.ShareError as err:
                    self.add_turn_failure(ai, str(err), "discuss", source)
                    return
                if ai in self.state["stopped"] or self.turn_recalled(ai) or self.turn_revoked(ai):
                    return
                state = task.get("state")
                if state == "delivered" and isinstance(task.get("delivered"), dict):
                    reply_text = str(task["delivered"].get("text") or "").strip()
                    if reply_text:
                        self.add_message(ai, reply_text, origin="shared-agent-reply", source=source)
                    else:
                        self.add_turn_failure(ai, "共享 Agent 未返回有效内容", "discuss", source)
                elif state == "pending_approval":
                    self.system_note(f"已向 @{ai} 的资源所有人发起审批（任务 {task.get('id')}），等待对方批准后执行。")
                else:
                    self.add_turn_failure(ai, str(task.get("reason") or f"共享 Agent 调用未完成（{state}）"), "discuss", source)
                return
            if forced and mode == "work":
                self.live[ai]["forced_work"] = True
            wd = self.workdir()
            remote = execution.remote(self, ai)
            pre = None
            t0 = time.time()
            if mode == "work" and not remote and not ws.in_git(wd):
                if app_settings.get("non_git_work_policy") == "block":
                    self.add_turn_failure(ai, "工作文件夹 %s 不是 git 仓库，无法拍摄快照与按步撤回；当前执行安全设置已阻止在非 Git 目录中执行。可改用 Git 项目目录，或在设置里放宽非 Git 目录策略。" % wd, mode, source)
                    return
                with self.lock:
                    warn = not self.meta.get("nogit_warned")
                    self.meta["nogit_warned"] = True
                    self.save_meta()
                if warn:
                    self.add_message("系统", "这个文件夹不是 git 仓库，尚未启用版本记录。AI 可以修改文件，但部分改动可能无法自动撤回。")
            elif mode == "work" and not remote:
                try:
                    pre = ws.snapshot_tree(wd)   # 只用来取"改前"原文件；改了哪些文件以 AI 自己的操作记录为准
                except Exception as e:
                    self.add_turn_failure(ai, "存档点拍不出来：%s。干活模式下不叫 %s" % (e, ai), mode, source)
                    return
            with self.lock:
                if self.turn_recalled(ai) or self.turn_revoked(ai):
                    return
                if context.trace or context.retry_message_id is not None or context.wait_message_id is not None:
                    from . import task_handoff
                    if not task_handoff.available(self, source, ai, context):
                        self.system_note("原任务或接力消息已失效，未继续派发。")
                        return
                self._prepare_recall_context(ai)
                prompt, upto, ver, imgs = self.build_prompt(ai, mode)
                sid = self.meta.get(ai + "_session")
                # 这轮成功才记"已告知"；失败、被打断时会话里可能已收到本轮的模式说明，下轮无条件重发最新模式
                self.meta.get("instruction_seen", {}).pop(ai, None)
            if debate_prompt:
                prompt += "\n\n" + debate_prompt
            with self.lock:
                if ai in self.state["stopped"] or self.turn_recalled(ai) or self.turn_revoked(ai):
                    return
                kind = "debate" if debate_prompt else "relay" if context.trace else "direct"
                if kind == "direct" and context.wait_message_id is not None:
                    kind = "resume"
                if context.retry_message_id is not None:
                    kind = "retry"
                row = group.begin(self, ai, source, kind, context)
                self.live[ai]["phase"] = "waiting"
            if mode == "work" and not remote:
                observation = ws.observe_turn(self, ai, wd, row["execution_id"])
            model_revision = model_catalog.request_id(self, ai)
            if not debate_prompt and detached_jobs.should_detach(self, ai, api.ai_caller):
                with self.lock:
                    if ai in self.state["stopped"] or self.turn_recalled(ai) or self.turn_revoked(ai):
                        return
                job_path = detached_jobs.spawn_job(
                    self, ai, prompt, sid, imgs, mode,
                    upto=upto, ver=ver, pre_tree=pre, raw_snapshot=pre is not None, t0=t0, model_revision=model_revision, source=source,
                    execution_id=row["execution_id"], dispatch=context.stored(),
                    cancelled=lambda: ai in self.state["stopped"] or source in self.recalled or context.recalled(self.recalled) or self.closed,
                )
                if not job_path:
                    return
                jstate, jdata = detached_jobs.wait_for_job(
                    job_path,
                    on_live=lambda rr: self.push_live(ai, rr),
                    is_cancelled=lambda: ai in self.state["stopped"] or self.turn_recalled(ai),
                )
                if jstate in ("detached", "collected"):
                    # The watcher detached or another collector already applied the reply.
                    return
                if jstate == "done" and isinstance(jdata, dict):
                    with self.lock:
                        was_stopped = ai in self.state["stopped"]
                    detached_jobs.apply_job_result(self, job_path, jdata, was_stopped=was_stopped)
                    return
                if jstate == "cancelled":
                    with self.lock:
                        self.state["stopped"].discard(ai)
                    if not self.turn_recalled(ai):
                        self.add_message("系统", "%s 被你打断了" % ai)
                    return
                self.add_turn_failure(ai, "%s 后台任务意外退出，未返回结果。" % ai, mode, source)
                return
            try:
                if self.turn_recalled(ai) or self.turn_revoked(ai) or ai in self.state["stopped"]:
                    return
                res = api.ai_caller(ai, prompt, sid, imgs, mode, self)   # 明着传：落盘那一轮是强制干活模式，跟会议的模式不一样
            except Exception as error:
                api.logger.exception("Agent %s failed in %s", ai, self.id)
                if ai in self.state["stopped"]:
                    return
                if debate_outcome is not None:
                    debate_outcome.update(retryable=False, error="执行状态未知：%s" % error)
                else:
                    self.add_turn_failure(ai, "内部错误：%s" % error, mode, source)
                return
            ok, out, new_sid = res[0], res[1], res[2]
            edits = res[3] if len(res) > 3 else []
            if self.turn_recalled(ai) or self.turn_revoked(ai):
                if pre is not None:
                    self.record_step(ai, pre, edits, t0, time.time(), execution_id=row["execution_id"])
                return
            with self.lock:
                self.live[ai]["phase"] = "finishing"
                was_stopped = ai in self.state["stopped"]
                was_blind_aborted = ai in self.state.get("blind_aborted", ())
                rejected = was_stopped or self.turn_recalled(ai) or self.turn_revoked(ai)
                status = "completed" if ok else "unknown" if rejected or remote else "failed"
                if remote and not ok and not rejected:
                    from .members import Unclaimed
                    if isinstance(out, Unclaimed):
                        status = "unclaimed"
                group.finish(self, row, status, "rejected" if rejected else "accepted")
                if not rejected:
                    model_catalog.result(self, ai, model_revision, ok, out, new_sid)
            if rejected:
                if pre is not None:
                    self.record_step(ai, pre, edits, t0, time.time(), execution_id=row["execution_id"])
                if debate_outcome is not None:
                    debate_outcome.update(stopped=True, retryable=False, error="%s 已被中止" % ai)
                if was_stopped and not was_blind_aborted:
                    self.system_note("%s 被你打断了，本轮结果已拒收" % ai)
                return
            if ok:
                with self.lock:
                    self.meta[ai + "_session"] = new_sid
                    self.meta["last_seen"][ai] = upto
                    self.meta["announcement_seen"][ai] = ver
                    self.meta["mode_seen"][ai] = mode_key(mode)
                    self.meta.setdefault("instruction_seen", {})[ai] = self.instruction_signature(ai, mode)
                    self.meta["returned"][ai] = False
                    if ai in self.last_ctx:
                        self.meta["ctx"][ai] = self.last_ctx.pop(ai)
                    self.save_meta()
                    if not debate_prompt:
                        self.state["chain"] += 1
                if debate_prompt:
                    if (was_stopped and not was_blind_aborted) or (not debate_defer and self.state.get("debate_cancelled")) or not out.strip():
                        if debate_outcome is not None:
                            if (was_stopped and not was_blind_aborted) or self.state.get("debate_cancelled"):
                                debate_outcome.update(stopped=True, retryable=False, error="%s 被打断" % ai)
                            else:
                                debate_outcome.update(retryable=True, error="%s 返回了空回复" % ai)
                        return
                    progress = self.live.get(ai, {}).get("details")
                    if debate_summary:
                        self.add_message(ai, out, to_user=True, origin="debate-summary", progress=progress, duration=self.turn_secs(ai))
                        return out
                    text, is_ready, is_skipped = debate.parse_turn(out)
                    if debate_defer:
                        return {"raw": out, "text": text, "ready": is_ready, "skipped": is_skipped, "progress": progress,
                                "duration": self.turn_secs(ai)}
                    if is_skipped:
                        return out
                    self.add_message(ai, text, to_user=False, origin="debate", progress=progress, duration=self.turn_secs(ai))
                    return out
                else:
                    # Commit the evidence before handle_message can enqueue a relay.
                    if pre is not None:
                        self.record_step(ai, pre, edits, t0, time.time(), execution_id=row["execution_id"])
                    self.handle_message(ai, out, source=source, execution_id=row["execution_id"])
            else:
                if new_sid and new_sid != sid:   # 会话建好了但回复出错（比如额度不足）：记下会话 id，下轮接着用，不再开新的
                    with self.lock:
                        self.meta[ai + "_session"] = new_sid
                        self.save_meta()
                step = self.record_step(ai, pre, edits, t0, time.time(), execution_id=row["execution_id"]) if pre is not None else None
                if debate_outcome is not None:
                    debate_outcome.update(
                        stopped=bool(was_stopped),
                        retryable=not remote and not was_stopped and not self.state.get("debate_cancelled"),
                        error=(out or "").strip() or ("%s 调用失败" % ai),
                    )
                    if was_stopped:
                        self.add_message("系统", out)
                elif was_stopped or debate_prompt:
                    self.add_message("系统", out)
                else:
                    self.add_turn_failure(ai, out, mode, source, step)
                return
        finally:
            if observation:
                try:
                    observation()
                except Exception:
                    logger.warning("Could not finalize workspace observation")
            with self.turn_ready:
                if ai in self.state["running"]:
                    self.state["running"].remove(ai)
                active = self.state.get("active_executions", {}).pop(ai, None)
                if active and active["result"] == "pending" and not detached_jobs.is_shutting_down():
                    group.finish(self, active, "unknown", "rejected")
                self.turn_sources.pop(ai, None)
                self.turn_dispatch.pop(ai, None)
                self.state["stopped"].discard(ai)
                if "blind_aborted" in self.state:
                    self.state["blind_aborted"].discard(ai)
                (self.state.get("pending_debate_proposals") or {}).pop(ai, None)
                self.live.pop(ai, None)
                self.turn_ready.notify_all()
                guard.release_turn(guard_owner(self, ai))
    # Outside ai_lock and after ai is removed from running: trigger any auto-start debate proposal.
    staged_debate = None
    with self.lock:
        staged_debate = (self.state.get("post_turn_debates") or {}).pop(ai, None)
    if staged_debate is not None and not self.closed:
        prop_mid, prop_data, prop_device = staged_debate
        try:
            debate.start(self, {**prop_data, "proposal_message_id": prop_mid}, device=prop_device)
        except ValueError as exc:
            debate.mark_proposal(self, prop_mid, "pending", str(exc))
            self.system_note("未能自动开启论道（%s），已在提案卡中保留参数，可调整后手动启动。" % exc)

# ---------- 压缩 ----------


def turn_recalled(self: "Room", ai):
    with self.lock:
        context = self.turn_dispatch.get(ai)
        return self.turn_sources.get(ai) in self.recalled or bool(context and context.recalled(self.recalled))


def turn_revoked(self: "Room", ai):
    with self.lock:
        context = self.turn_dispatch.get(ai)
        return ai not in self.ais or bool(context and (
            any(not self.device_can_dispatch(device) for device in context.devices())
            or (context.ceiling == "work" and not devices.dispatch_work_allowed(context.devices(), self.workdir()))))


def register_process(self: "Room", ai, proc):
    with self.lock:
        self.procs[ai] = proc
        cancelled = self.turn_recalled(ai) or ai in self.state["stopped"]
    if cancelled and proc.poll() is None:
        kill_tree(proc)


def _retain_queued_replies(self: "Room", keep):
    retained = []
    while True:
        try:
            job = self.jobs.get_nowait()
        except queue.Empty:
            break
        if job is None or keep(job):
            retained.append(job)
    for job in retained:
        self.jobs.put(job)


def _interrupt_turns(self: "Room", running, targets, revoked=False):
    from . import acp
    from .members import broker
    confirmed = set()
    broker.cancel(self.id, targets, revoked=revoked)
    for ai in running:
        proc = self.procs.get(ai)
        if proc is not None and proc.poll() is None:
            kill_tree(proc)
            try:
                proc.wait(timeout=1)
                confirmed.add(ai)
            except (OSError, TimeoutError, subprocess.TimeoutExpired):
                pass  # Expected: keep unconfirmed exit out of confirmed so stop does not over-claim.
        if ai == "codex" and agents.stop_codex(self):
            confirmed.add(ai)
        if acp.stop(self, ai):
            confirmed.add(ai)
    return confirmed


def stop_ais(self: "Room", targets=None, *, expected=None):
    """Fence late results under the room lock. Only acknowledge a verified exit."""
    with self.lock:
        targets = list(dict.fromkeys(a for a in (self.ais if targets is None else targets) if a in self.ais))
        if expected is not None:
            if not isinstance(expected, dict):
                raise ValueError("请刷新任务状态")
            targets = [a for a in targets if a in expected]
            for a in targets:
                if self.busy_for(a) and self.live.get(a, {}).get("turn", "queued") != expected[a]:
                    raise ValueError("任务已切换，请确认当前任务后再停止")
        if any(a in self.interrupting for a in targets):
            return "正在请求停止，请稍后核对。"
        if (targets and not self.state.get("debate_active") and not any(job[0] in targets for job in self.pending)
                and all(a in self.meta.get("last_stop", {}) and (a in self.state["stopped"] or not self.busy_for(a)) for a in targets)):
            return "之前已停止接收结果，请查看停止回执。"
        queued = [job for job in self.pending if job[0] in targets]
        if self.state.get("debate_active") and set(targets).intersection(self.meta["debate"]["participants"]):
            self.cancel_debate()
        for a in targets:
            self.state["epoch"][a] = self.state["epoch"].get(a, 0) + 1     # 已经排上的（队列里、等锁的）开跑时对不上计数，自己放弃
        self.pending[:] = [job for job in self.pending if job[0] not in targets]
        self._retain_queued_replies(lambda job: job[0] not in targets)
        running = [a for a in targets if a in self.state["running"] or "compact:" + a in self.state["running"]]
        active = self.state.get("active_executions", {})
        # Do not interrupt a completed turn while it is publishing its result.
        running = [a for a in running if active.get(a, {}).get("result") != "accepted"]
        self.state["stopped"].update(running)
        task_waits.clear(self, targets)
        for a in targets:
            self.state.get("compact_tags", {}).pop(a, None)
            for p in self.meta.get("dispatch_plans", {}).values():
                p["requests"] = {k: v for k, v in p["requests"].items() if a not in (k, v["caller"])}
            if a in running:
                row = active.get(a) or {"usage_status": "unknown"}
                row.update(execution="unknown", result="rejected", stop_requested=True, stop_at=time.time())
                self.meta.setdefault("last_stop", {})[a] = row
        self.events.change(self.id, "state")
        self.save_meta()
        for a in targets:
            self.state["force_work"].discard(a)
        self.interrupting.update(targets)
    try:
        confirmed: set[str] = set()
        detached_jobs.cancel_jobs(self, targets, confirmations=confirmed)
        confirmed.update(self._interrupt_turns(running, targets) or ())
    finally:
        with self.turn_ready:
            self.interrupting.difference_update(targets)
            self.turn_ready.notify_all()
            for a in running:
                row = self.meta["last_stop"][a]
                row["local_exit"] = a in confirmed
                if a in confirmed:
                    row["execution"] = "stopped"
            self.save_meta()
            self.events.change(self.id, "state")
    parts = []
    for a in running:
        result = "已确认本地进程退出。" if a in confirmed else "已停止接收结果，执行端是否结束尚未确认。"
        parts.append(a + " · " + result)
    if queued:
        parts.append("已清除 %d 条排队任务。" % len(queued))
    if not parts:
        return "任务已结束或没有待停止的任务。"
    msg = " ".join(parts) + " 已有改动不会自动撤销。"
    self.add_message("系统", msg)
    return msg


def abort_blind_peers(self: "Room", others, failed_ai):
    """盲发首轮有成员失败时，提前中止仍在跑的其余参辩成员，避免空等。"""
    with self.lock:
        done = set(self.state.get("debate_blind_done") or ())
        targets = [a for a in others if a in self.ais and a not in done]
        if not targets:
            return []
        for a in targets:
            self.state["epoch"][a] = self.state["epoch"].get(a, 0) + 1
        running = [a for a in self.state["running"] if a in targets]
        self.state.setdefault("blind_aborted", set()).update(running)
        self.state["stopped"].update(running)
    detached_jobs.cancel_jobs(self, targets)
    self._interrupt_turns(running, targets)
    if running:
        self.system_note("%s 本轮未完成，已提前中止其余参辩成员（%s）以避免空等" % (failed_ai, "、".join(running)))
    return running

# ---------- 交给终端 ----------
def set_handoff(self: "Room", ai, on):
    """返回 (ok, 错误或提示)。"""
    if ai not in self.ais:
        return False, "未知 AI"
    if on and (error := access.can_dispatch(self, access.DispatchContext.from_speaker("你"), ai)):
        return False, error
    with self.lock:
        if on == self.meta["handed_off"][ai]:
            return True, ""
        if on:
            if not execution.local(self, ai):
                return False, "当前执行端不是 CLI，不能再交给终端"
            if not (registry.get(ai) or {}).get("caps", {}).get("handoff"):
                return False, "这个 AI 不支持交给终端"
            if not self.meta.get(ai + "_session"):
                if self.meta.get("compact_checkpoints", {}).get(ai):
                    return False, "已压缩，下次发送消息建立新会话后即可交给终端"
                return False, "还没叫过它，先在会议里 @ 它一次"
            if self.busy_for(ai):
                return False, "它正在跑或排着队，等它说完再交"
            if self._recall_requires_rebuild(ai):
                return False, "请先在会议里 @ 此 Agent，用撤回后的会议记录新建会话"
            self.meta["handed_off"][ai] = True
            self.save_meta()
            self.system_note("%s 去终端了" % ai)
        else:
            self.meta["handed_off"][ai] = False
            self.meta["returned"][ai] = True
            self.save_meta()
            self.system_note("%s 回到会议室" % ai)
    return True, ""


def can_handoff(self: "Room", ai):
    """这个 AI 能不能"交给终端"：得有会话，而且驱动支持（配置里给了 handoff 命令模板）。"""
    spec = registry.get(ai) or {}
    return (execution.local(self, ai) and bool(self.meta.get(ai + "_session"))
            and bool((spec.get("caps") or {}).get("handoff")) and not self._recall_requires_rebuild(ai))


def handoff_cmd(self: "Room", ai):
    """在终端里接着聊这个会话的命令；不支持返回 None。"""
    sid = self.meta.get(ai + "_session")
    spec = registry.get(ai) or {}
    if not sid or not (spec.get("caps") or {}).get("handoff") or self._recall_requires_rebuild(ai):
        return None
    if ai == "claude":
        line = "claude --resume " + sid
    elif ai == "codex":
        line = "codex resume " + sid
    else:
        tpl = spec.get("handoff") or ""
        if not tpl:
            return None
        line = tpl.replace("{session}", sid)
    return "cd \"%s\"; %s" % (self.workdir(), line)

# ---------- 给页面 ----------
