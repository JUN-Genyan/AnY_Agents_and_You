"""Room prompts. Methods bound by bridge.room.Room."""
import json
import os
from typing import TYPE_CHECKING, Any

from . import access, agents, app_settings, common, execution, model_catalog, registry, task_branches
from .common import current_mode_line, get_logger, now_str, preamble

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def _lookup_context_window(self: "Room", ai):
    from . import room as api
    try:
        caps = model_catalog.capabilities(self, ai)
        resolved = model_catalog.resolve_effective(self, ai, caps)
        active_model = resolved["effective_model"] or resolved["default_model"]
        win, src = model_catalog.resolve_context_window(ai, active_model, self.workdir(), caps)
        if win:
            return win, src
    except (OSError, ValueError, KeyError, TypeError) as exc:
        api.logger.debug("context window lookup skipped for %s: %s", ai, exc)
    return 0, ""


def ctx_info(self: "Room", ai):
    raw = self.meta.get("ctx", {}).get(ai)
    if not isinstance(raw, dict):
        return raw
    entry = dict(raw)
    used = entry.get("used") or 0
    win = entry.get("window") or 0
    src = str(entry.get("window_source") or "")
    # Refresh dynamic window when missing (e.g. historical records) or when
    # only a non-reported fallback was stored so user custom edits apply immediately.
    if used and (not win or src in ("custom", "reference")):
        looked_up, looked_src = self._lookup_context_window(ai)
        if looked_up:
            entry["window"] = int(looked_up)
            entry["window_source"] = looked_src
        elif src == "custom":
            entry["window"] = None
            entry.pop("window_source", None)
    return entry


def note_ctx(self: "Room", ai, res):
    from .group_dispatch import usage
    with self.lock:
        row = self.state.get("active_executions", {}).get(ai)
        counts = usage(res.get("turn_usage") or res.get("last_usage"))
        if row and counts:
            row.update(usage=counts, usage_status="reported" if res.get("turn_usage") else "last_only")
    used, win = res.get("ctx_used"), res.get("ctx_win")
    win_src = "reported" if win else ""
    raw_ratio = res.get("ctx_ratio")
    ratio = None
    if isinstance(raw_ratio, (int, float)) and not isinstance(raw_ratio, bool) and raw_ratio > 0:
        ratio = min(1.0, float(raw_ratio))
    if used and not win:
        looked_up, looked_src = self._lookup_context_window(ai)
        if looked_up:
            win = looked_up
            win_src = looked_src
    if used or ratio is not None:
        entry: dict[str, Any] = {"used": int(used) if used else 0, "window": int(win) if win else None, "time": now_str()}
        if win and win_src:
            entry["window_source"] = win_src
        if ratio is not None:
            entry["ratio"] = round(ratio, 4)
        self.last_ctx[ai] = entry

# ---------- 给 AI 的提示 ----------
def prompt_in_english(self: "Room", ai) -> bool:
    source = self.turn_sources.get(ai)
    while type(source) is int and 0 <= source < len(self.messages):
        message = self.messages[source]
        if message.get("ui_lang") in ("en", "zh"):
            return message["ui_lang"] == "en"
        parent = message.get("source_message")
        if type(parent) is not int or parent >= source:
            break
        source = parent
    return (getattr(self, "upstream_task", None) or {}).get("ui_lang") == "en"


def _mode_label(mode, english):
    if english:
        return "Work mode" if mode == "work" else "Discuss mode (read-only)"
    return "干活模式" if mode == "work" else "讨论模式，只读"


def _allowed_labels(perms, mode, english):
    labels = {
        "read": ("读消息", "read messages"), "post": ("发言", "post replies"),
        "trigger": ("唤起成员", "wake other members"), "board": ("改看板", "edit the board"),
        "files": ("发文件", "send files"), "work": ("修改文件/执行命令", "edit files and run commands"),
    }
    return (", " if english else "、").join(
        (en if english else zh) for key, (zh, en) in labels.items() if perms[key] and (key != "work" or mode == "work")
    ) or ("none" if english else "无")


def system_instructions(self: "Room", ai, mode=None):
    mode = mode or self.mode()
    permissions = json.dumps(access.permissions(self, ai), ensure_ascii=False)
    if self.prompt_in_english(ai):
        base = (
            f"You are @{ai} in this AnY session. Members: {', '.join(self.ais)}. "
            f"Working directory: {self.execution_workdir(ai)}. Current mode: {_mode_label(mode, True)}.\n"
            "Keep replies short and direct. Use @user to address the user. Only @mention another member when "
            "you need them to act or reply, since an @mention starts a turn. Other members may be replying in parallel. "
            "Messages under your name may come from another instance of the same Harness. Follow the session goal "
            "and the latest mode and permissions in each turn. Read attachments from their provided local paths if needed.\n"
            "In Discuss mode, read files only and do not run commands with side effects. In Work mode, coordinate "
            "file edits with other members, announce irreversible operations before proceeding, and report the changes. "
            "Use editing tools so AnY can track and undo changes. Never bypass file locks via the shell. "
            "Use bridge claim_files and release_files for edits spanning multiple turns.\n"
            "Use the bridge tools to read the room, post progress, update the board, or manage file claims. "
            "For replies, AnY recognizes these exact line markers: 【发送】 path, 【公告】 text, "
            "【待办】 text, 【完成】 ID, and 【删】 ID. "
            f"Send at most {common.MAX_ATTACH} attachments per reply, each under "
            f"{common.MAX_UPLOAD // (1024 * 1024)} MB. Post progress during longer work.\n"
            f"Session permissions: {permissions}. False means forbidden. "
            "Server permissions and file guards still apply."
        )
    else:
        base = ("你在本会话中的身份是 @%s。\n" % ai +
                preamble(mode, self.execution_workdir(ai), self.ais, current=ai) +
                "\n本会话授予你的权限：" + permissions +
                "。false 表示禁止，不得绕过；具体工具和文件操作仍受服务端权限及文件护栏约束。")
    suffix = app_settings.prompt_suffix()
    return base + ("\n" + suffix if suffix else "")


def instruction_signature(self: "Room", ai, mode=None):
    import hashlib
    return hashlib.sha256(self.system_instructions(ai, mode).encode("utf-8")).hexdigest()


def delta_for(self: "Room", ai):
    """自 last_seen 之后、别人说的新消息（不含它自己、不含 quiet 的系统记号）。返回 (消息列表, 截止 id)。"""
    from . import room as api
    with self.lock:
        ls = self.meta["last_seen"][ai]
        upto = len(self.messages) - 1
        d = [m for m in self.messages[ls + 1:]
             if task_branches.current(self, m) and not m.get("recalled") and (m["speaker"] != ai or m.get("origin") == "external") and not m.get("quiet") and not api._hidden_from(m, ai)]
    return d, upto


def build_prompt(self: "Room", ai, mode=None, fresh=False):
    """返回 (prompt, upto, ann_ver, images)。会话还没建 = 第一次叫，带前言和目标；否则只递增量。
    配置里 context = full 的（没有会话概念的 CLI：gemini、crush 之类）每轮都递整份会议记录，它自己没有记忆。
    fresh=True：会话刚失效、要按第一次叫重来，即使旧会话还在也带前言并递整份记录。"""
    from . import room as api
    with self.lock:
        spec = registry.get(ai) or {}
        full = spec.get("context") == "full"
        cp = (self.meta.get("compact_checkpoints") or {}).get(ai)
        cp = cp if isinstance(cp, dict) and cp.get("summary") else None
        if cp is None:
            imp_cp = self.meta.get("import_checkpoint")
            if isinstance(imp_cp, dict) and imp_cp.get("summary") and (fresh or not self.meta.get(ai + "_session")):
                cp = imp_cp
        cp_upto = int(cp.get("upto", -1)) if cp is not None else -1
        first = fresh or not self.meta.get(ai + "_session")
        rebuilding = first and self.meta.get("recall_context", {}).get(ai, {}).get("rebuild")
        d, upto = self.delta_for(ai)
        if full:                      # 没会话的：给整份记录（或压缩检查点之后的记录），太长的截掉前面
            tail = self.messages[cp_upto + 1:] if cp is not None else self.messages
            d = [m for m in tail if task_branches.current(self, m) and not m.get("recalled") and not m.get("quiet") and not api._hidden_from(m, ai)][-api.MAX_CONTEXT:]
            first = True
        elif fresh or rebuilding or (first and (cp is not None or self.meta["last_seen"].get(ai, -1) >= 0)):
            tail = self.messages[cp_upto + 1:] if cp is not None else self.messages
            d = [m for m in tail
                 if task_branches.current(self, m) and not m.get("recalled") and (rebuilding or m["speaker"] != ai or m.get("origin") == "external")
                 and not m.get("quiet") and not api._hidden_from(m, ai)][-api.MAX_CONTEXT:]
        elif first and len(d) > api.MAX_CONTEXT:
            d = d[-api.MAX_CONTEXT:]
        ver = self.meta["ann_ver"]
        parts = []
        mode = mode or self.mode()
        english = self.prompt_in_english(ai)
        native = (registry.get(ai) or {}).get("driver") in ("claude", "codex") and execution.local(self, ai)
        changed = self.meta.get("instruction_seen", {}).get(ai) != self.instruction_signature(ai, mode)
        if not native and (first or changed):
            allowed = _allowed_labels(access.permissions(self, ai), mode, english)
            title_prefix = (self.session_name() + "\n") if first else ""
            if english:
                parts.append(f"{title_prefix}[AnY] You are @{ai}. Working directory: {self.execution_workdir(ai)}. "
                             f"{_mode_label(mode, True)}. Allowed: {allowed}. Follow file guards. "
                             "Use @user to report back and @mention another member to hand off. "
                             "Use the exact markers 【发送】 path for attachments, 【公告】 or 【待办】 text "
                             "for board items, and 【完成】 ID to mark a task done.")
            else:
                parts.append(title_prefix + "【AnY】你是 @%s；工作目录：%s；%s。仅允许：%s。遵守文件护栏；用 @成员 交接、@用户 汇报。附件用【发送】路径；看板用【公告】/【待办】内容、【完成】编号。" %
                             (ai, self.execution_workdir(ai), _mode_label(mode, False), allowed))
        elif native and not first and changed:
            perms = access.permissions(self, ai)
            allowed = _allowed_labels(perms, mode, english)
            if english:
                parts.append(f"[AnY mode and permissions updated] {_mode_label(mode, True)}. Allowed: {allowed}. "
                             f"Current permissions: {json.dumps(perms)}. These replace earlier mode and permissions.")
            else:
                parts.append("【AnY 模式与权限已更新】当前为%s；最新允许：%s（最新权限：%s）。以此为准，覆盖此前会话中的旧模式/旧权限。" %
                             (_mode_label(mode, False), allowed, json.dumps(perms, ensure_ascii=False)))
        if not first and not parts:
            parts.append(f"[Current mode] {_mode_label(mode, True)}." if english else current_mode_line(mode))
        if english:
            parts.append("Follow the user's explicit reply-language request, otherwise use the language of their current "
                         "request. If the user only @mentioned a member or gave no language cue, reply in English.")
        elif self.turn_sources.get(ai) is not None:
            parts.append("遵循用户明确指定的回复语言，否则跟随用户本次请求的语言。只有点名或无法判断时，默认用中文回复。")
        if first:
            if branch := self.meta.get("branches", {}).get(self.meta.get("branch_id")):
                parts.append(f"Current branch: {branch['name']}. The room shares its working directory, goal, and board."
                             if english else "当前任务分支：" + branch["name"] + "。工作目录、目标和看板由整个房间共享。")
            if self.goal():
                parts.append(("Session goal:\n" if english else "这场会议的目标：\n") + self.goal_text())
            if self.meta.get("board"):
                parts.append(("Board:\n" if english else "看板：\n") + self.board_text())
            if cp is not None:
                parts.append(("Previous session summary:\n" if english else "此前会议摘要：\n") + cp["summary"])
        else:
            if self.meta["announcement_seen"][ai] != ver:
                parts.append(("Updated session goal:\n" if english else "会议目标改了，新的目标：\n") + self.goal_text())
            if self.meta["returned"][ai]:
                parts.append("You just worked with the user in the terminal. The following messages arrived in the meantime."
                             if english else "（你刚才在终端里跟用户单独干了一段活，那段你自己记得；下面是这期间会议室里的新消息）")
        context = self.turn_dispatch.get(ai)
        if (context and context.is_owner() and not self.state.get("debate_active")
                and self.turn_sources.get(ai) is not None and execution.binding(self, ai)["endpoint"] != "member"):
            from . import task_waits
            parts.append(task_waits.INSTRUCTIONS_EN if english else task_waits.INSTRUCTIONS)
            if context.wait_message_id is not None and context.wait_source is not None and not context.trace:
                included = {m["id"] for m in d}
                parts.append("本次回复对应任务 #%d。仅按当前权限处理，工具审批须单独确认。" % context.wait_source)
                for mid in (context.wait_source, context.wait_message_id):
                    if mid not in included and mid not in self.recalled and access.visible_message(self, ai, self.messages[mid]):
                        parts.append("此前 %s #%d 摘录：%s" % (self.messages[mid]["speaker"], mid, self.messages[mid]["text"][:480]))
        if context and context.is_owner() and (context.trace or context.retry_message_id is not None):
            from . import task_handoff
            if handoff := task_handoff.prompt(self, self.turn_sources.get(ai), ai, context, d):
                parts.append(handoff)
        if (context and context.is_owner() and not self.state.get("debate_active")
                and self.turn_sources.get(ai) is not None):
            from . import debate as debate_mod
            from . import group_dispatch as group_mod
            plan = group_mod.find(self, self.turn_sources.get(ai))
            trig = (plan or {}).get("debate_trigger") if isinstance(plan, dict) else None
            if isinstance(trig, dict) and trig.get("orchestrator") == ai:
                avail = debate_mod._available_agents(self)
                cands = [a for a in (trig.get("candidates") or []) if a in avail]
                parts.append(
                    "【论道发起统筹】用户点名由你准备本次论道。\n"
                    f"- 当前可参辩成员：{json.dumps(avail, ensure_ascii=False)}"
                    + (f"（用户提及：{json.dumps(cands, ensure_ascii=False)}）" if cands else "")
                    + "\n- 请结合上下文提炼清晰的议题（topic），并解析用户已提及的参数（participants 参辩者、moderator 主持人、min_rounds 最少轮数、max_rounds 最多轮数、min_effective_rounds 最少有效轮数、closer 截至人：consensus 全员共识 / user 仅用户手动 / 某参辩 Agent ID、blind_first 首轮盲发）。\n"
                    "- 如果用户已写明所需参数或明确要求直接开始，设 auto_start=true；否则设 auto_start=false，AnY 会在你回复下方渲染一键可编辑论道提案卡（请不要发长串文字问卷让用户手工逐条回复，除非议题本身完全缺失）。\n"
                    "- 提交方式（二选一）：若有 propose_debate 工具可直接调用；否则在回复最后单独起一行输出：\n"
                    '【论道提案】{"topic":"...","participants":[...],"moderator":"...","min_rounds":0,"max_rounds":3,"min_effective_rounds":1,"closer":"consensus","blind_first":true,"auto_start":false}'
                )
        body = "\n\n".join(api.fmt_message(m, english=english) for m in d) or (
            "(No new messages)" if english else "（没有新消息）")
        head = ("Transcript:" if first else "New messages:") if english else ("会议记录：" if first else "新消息：")
        parts.append(head + "\n" + body)
    return "\n\n".join(parts), upto, ver, api.delta_images(d)

# ---------- 模型 / effort ----------


def _can_compact_locked(self: "Room", ai):
    spec = registry.get(ai) or {}
    if spec.get("kind") == "user":
        return False, "%s 是人工联系人，不用压" % ai
    if error := access.can_dispatch(self, access.DispatchContext.from_speaker("你"), ai):
        return False, error
    bound = execution.binding(self, ai)
    if bound["endpoint"] == "desktop" or bound["phase"] != "ready":
        return False, "%s 当前不由 CLI 执行，请在当前执行端压缩" % ai
    if self.meta["handed_off"][ai]:
        return False, "%s 在终端里，没压" % ai
    if not spec.get("caps", {}).get("native_compact"):
        return False, "%s 不支持原地压缩，已保留会话绑定" % ai
    if not self.meta.get(ai + "_session"):
        return False, "%s 还没建会话，不用压" % ai
    if self._recall_requires_rebuild(ai):
        return False, "%s 的上下文有已撤回的消息，当前不能压缩" % ai
    return True, ""


def request_compact(self: "Room", targets=None):
    """每个 AI 各压各的：各开一个线程，只等它自己的锁，另一个 AI 照常能叫。返回这次排上的 AI（已在压的不重复排）。"""
    targets = self.ais if targets is None else targets
    with self.lock:
        if self.state.get("debate_active"):
            return []
        todo = [a for a in self.ais if a in targets and a not in self.state["compacting"]
                and (registry.get(a) or {}).get("kind") != "user"]
        self.state["compacting"].update(todo)
        self.state.setdefault("compact_tags", {}).update({ai: self.job_tag(ai) for ai in todo})
        if todo:
            self.system_note("开始压缩：" + "、".join(todo))
    for a in todo:
        common.context_thread(target=self.process_compact, args=(a,), daemon=True).start()
    return todo


def compact_one(self: "Room", ai):
    """压缩一个 AI 的会话。返回给人看的结果描述。"""
    from . import room as api
    with self.lock:
        ok_can, reason = self._can_compact_locked(ai)
        if not ok_can:
            return reason
        revision = (len(self.recall_order), self.meta.get("perm_rev", 0), self.job_tag(ai))
        sid = self.meta.get(ai + "_session")

    def obsolete():
        return (self.closed or sid != self.meta.get(ai + "_session") or
                revision != (len(self.recall_order), self.meta.get("perm_rev", 0), self.job_tag(ai)))

    stale = "%s 压缩已取消，记录、权限或会话状态已更改" % ai
    if sid and api.ai_native_compact(ai, sid, self):
        with self.lock:
            if obsolete():
                return stale
            self.meta["ctx"][ai] = None   # 压完多少不知道，下一轮回话后再显示
            if isinstance(self.meta.get("compact_checkpoints"), dict):
                self.meta["compact_checkpoints"].pop(ai, None)
            self.save_meta()
        return "%s 压缩好了" % ai
    if ai == "codex" and agents.CODEX_BACKEND == "exec":
        return "codex（exec 方式）不支持手动压缩，它快装不下时会自己压"
    return "%s 没压成（没看到原生压缩记录），已保留会话绑定" % ai


def process_compact(self: "Room", ai):
    """压一个 AI：等它手上的活干完（它自己的锁），压完插一条系统消息。"""
    try:
        with self.ai_lock(ai):
            with self.lock:
                if self.closed or self.state.get("compact_tags", {}).pop(ai, None) != self.job_tag(ai):
                    return
                self.state["running"].append("compact:" + ai)
            try:
                r = self.compact_one(ai)
            except Exception as e:
                r = "%s 压缩出错：%s" % (ai, e)
            finally:
                with self.lock:
                    if "compact:" + ai in self.state["running"]:
                        self.state["running"].remove("compact:" + ai)
                    self.state["stopped"].discard(ai)
        self.system_note(r)
    finally:
        with self.lock:
            self.state["compacting"].discard(ai)

# ---------- 落盘 ----------
def _wrapup_target(self: "Room"):
    ais = self.ais
    candidates = [a for a in ("claude", "codex") if a in ais] + [a for a in ais if a not in ("claude", "codex")]
    for a in candidates:
        if (registry.get(a) or {}).get("kind") != "user" and access.allowed(self, a, "work"):
            return a
    return None


def wrapup_text(self: "Room", target="claude"):
    from . import room as api
    if os.path.isfile(os.path.join(self.workdir(), ".claude", "skills", "wrapup", "SKILL.md")):
        text = api.WRAPUP_TEXT
    else:
        text = api.WRAPUP_GENERIC.replace("{wd}", self.workdir())
    return text if target == "claude" else text.replace("@claude", "@" + target)


def request_wrapup(self: "Room", device=""):
    """叫负责落盘的 AI（优先 claude，无则选本场可用的 AI）按 wrapup 落盘并提交推送；这一轮强制干活模式。返回 (ok, 错误)。"""
    with self.lock:
        if self.state.get("debate_active"):
            return False, "请先结束论道"
        target = self._wrapup_target()
        if not target:
            return False, "没有可用来落盘（且有干活权限）的 AI 参与者"
        if self.meta.get("handed_off", {}).get(target):
            return False, "%s 现在在终端里，先收回再落盘" % target
        if self.busy_for(target):
            return False, "%s 还在回复或排队，等它说完再落盘" % target
        self.state["force_work"].add(target)
        others = [a for a in self.ais if a != target]
        not_for = others[0] if len(others) == 1 else (others if others else None)
        self.add_message("系统", self.wrapup_text(target), not_for=not_for)
        self.enqueue(target, user=True, dispatch=access.DispatchContext.from_speaker("你", device, "work"))
    return True, ""

# ---------- 停 ----------
