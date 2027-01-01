"""Room members. Methods bound by bridge.room.Room."""
import copy
import secrets
from typing import TYPE_CHECKING

from . import access, agents, common, detached_jobs, devices, execution, group_semantic, model_catalog, registry
from .common import MODES, get_logger

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def own_models(self: "Room", ai):
    mo = (self.meta.get("models") or {}).get(ai) or {}
    return (mo.get("model") or "").strip(), (mo.get("effort") or "").strip()


def effective_models(self: "Room", ai):
    """实际生效的 (模型, effort)：会议自己设了用自己的，没设用会议室默认 ROOM_DEFAULTS。"""
    m, e = self.own_models(ai)
    dm, de = agents.ROOM_DEFAULTS[ai]
    options = model_catalog.capabilities(self, ai).get("efforts_by_model", {})
    if m and de and de not in options.get(m, agents.effort_options(ai, m)):
        de = ""
    return (m or dm), (e or de)


def model_label(self: "Room", ai, model_labels=None, state=None, live=None, capabilities=None, resolved=None):
    capabilities = capabilities or model_catalog.capabilities(self, ai)
    state = state or model_catalog.state(self, ai)
    if live is not None and not state.get("observed"):
        state = dict(state, observed=live)
    resolved = resolved or model_catalog.resolve_effective(self, ai, capabilities, state)
    m = resolved["effective_model"]
    e = resolved["effective_effort"]
    if model_labels is None:
        model_labels = capabilities.get("model_labels")
    shown = model_catalog.display_model_name(m, model_labels) if m else ""
    if not shown:
        return "未获取模型索引"
    return ("%s · %s" % (shown, e)) if e else shown


def model_info(self: "Room", ai):
    m, e = self.own_models(ai)
    capabilities = model_catalog.capabilities(self, ai)
    model_labels = capabilities.get("model_labels")
    state = model_catalog.state(self, ai)
    live = capabilities.get("observed")
    if live is not None:
        state["observed"] = live
    resolved = model_catalog.resolve_effective(self, ai, capabilities, state)
    effective_model = resolved["effective_model"]
    effective_effort = resolved["effective_effort"]
    default_model = resolved["default_model"]
    default_effort = resolved["default_effort"]
    if capabilities["effort_supported"]:
        for key in (effective_model, default_model):
            if key:
                capabilities["efforts_by_model"].setdefault(key, agents.effort_options(ai, key))
    label = self.model_label(ai, model_labels=model_labels, state=state, live=live, capabilities=capabilities, resolved=resolved)
    efforts = capabilities["efforts_by_model"].get(effective_model, agents.effort_options(ai, effective_model)) if capabilities["effort_supported"] else []
    default_parts = [p for p in (model_catalog.display_model_name(default_model, model_labels) if default_model else "", default_effort) if p]
    return {"model": m, "effort": e, "effective_model": effective_model, "effective_effort": effective_effort,
            "label": label, "default": " · ".join(default_parts),
            "default_model": default_model,
            "default_effort": default_effort,
            "efforts": efforts,
            **capabilities, **state}


def set_models(self: "Room", ai, model, effort):
    """改某个 AI 在这场会议的模型 / effort（空 = 恢复当前接入默认）。返回 (ok, 错误, 是否换了模型)。"""
    if ai not in self.ais:
        return False, "未知 AI", False
    model, effort = (model or "").strip(), (effort or "").strip()
    capabilities = model_catalog.capabilities(self, ai)
    if model and not capabilities["model_supported"]:
        return False, "当前执行端没有模型写入接口，会议室不能修改其模型", False
    if effort and not capabilities["effort_supported"]:
        return False, "此 Agent 的接入方式尚不支持设置思考强度", False
    if model and not agents.MODEL_RE.match(model):
        return False, "模型名不合法", False
    resolved = model_catalog.resolve_effective(self, ai, capabilities)
    cur_model = model or resolved["default_model"] or agents.ROOM_DEFAULTS[ai][0]
    if effort and (not agents.EFFORT_RE.match(effort) or effort not in capabilities["efforts_by_model"].get(cur_model, agents.effort_options(ai, cur_model))):
        return False, "effort 不在可选范围内", False
    with self.lock:
        if self.busy_for(ai):
            return False, "%s 还在回复，等它说完再改" % ai, False
        if execution.binding(self, ai)["phase"] != "ready":
            return False, "执行端正在交接，结束后再修改模型", False
        if (model or effort) and execution.binding(self, ai)["endpoint"] == "desktop":
            return False, "当前桌面接入没有模型写入接口", False
        old_m, old_e = self.own_models(ai)
        if (old_m, old_e) == (model, effort):
            return True, "", False
        self.meta["models"][ai] = {"model": model, "effort": effort}
        try:
            self.save_meta()
        except OSError:
            self.meta["models"][ai] = {"model": old_m, "effort": old_e}
            raise
        self.add_message("系统", "%s 换成了 %s" % (ai, self.model_label(ai)), quiet=True)
    return True, "", old_m != model

# ---------- MCP / 技能 / 插件 ----------
def tools_info(self: "Room", ai):
    return agents.tools_info(ai, self.meta["tools"][ai], self.workdir())


def set_tools(self: "Room", ai, cfg):
    """改这场会议里某个 AI 的 MCP / 技能 / 插件开关。返回 (ok, 错误)。"""
    if ai not in self.ais:
        return False, "未知 AI"
    new = agents.fix_tools(ai, cfg)
    with self.lock:
        if self.busy_for(ai):
            return False, "%s 还在回复，等它说完再改" % ai
        if new == self.meta["tools"][ai]:
            return True, ""
        self.meta["tools"][ai] = new
        self.save_meta()
        self.add_message("系统", "%s 的工具换了：%s" % (ai, agents.tools_summary(ai, new)), quiet=True)
    if ai == "codex":
        agents.stop_codex(self)   # 下一轮按新配置重起
    return True, ""

# ---------- 谁参加这场会议 ----------
def _ensure_meta_for(self: "Room", ids):
    """把一个新 agent 在这场比赛里要用的那些字段补上（老会议里没有它）。"""
    from . import room as api
    for a in ids:
        for k, empty in api.PER_AI_EMPTY.items():
            self.meta.setdefault(k, {})
            self.meta[k].setdefault(a, list() if isinstance(empty, list) else empty)
        self.meta.setdefault("models", {}).setdefault(a, {"model": "", "effort": ""})
        self.meta.setdefault("tools", {}).setdefault(a, agents.default_tools(a))
        if a not in self.keys:
            with api.keys_lock:
                self.keys[a] = secrets.token_urlsafe(18)
                common.app_context().keys[self.keys[a]] = (self.id, a)


def set_participants(self: "Room", ids, member_permissions=None, guest_discussion=None, dispatch_devices=None):
    """Change members and optional permissions in one metadata save; an empty room is valid."""
    ok_ids = registry.enabled_ids()
    if not isinstance(ids, list):
        return False, "成员必须是联系人 ID 列表"
    want = [a for a in ids if isinstance(a, str)]
    bad = [a for a in want if a not in ok_ids]
    if bad:
        return False, "没装或没启用：%s" % "、".join(bad)
    want = [a for a in ok_ids if a in want]      # 按注册表的顺序
    with self.lock:
        old = list(self.ais)
        if want == old and member_permissions is None and guest_discussion is None and dispatch_devices is None:
            return True, ""
        old_perms = {pid: access.permissions(self, pid) for pid in old}
        old_guest = dict(self.meta.get("guest_discussion", {}))
        affected: set[str] = set(old) - set(want)
        if member_permissions is not None:
            for pid in want:
                if pid in old:
                    next_perm = dict(access.HUMAN_PERMISSIONS if access.human(pid) else access.PERMISSIONS,
                                     **member_permissions.get(pid, {}))
                    if next_perm != old_perms.get(pid):
                        affected.add(pid)
        if guest_discussion is not None:
            for pid in want:
                if pid in old and bool(guest_discussion.get(pid)) != bool(old_guest.get(pid)):
                    affected.add(pid)
        busy_affected = [pid for pid in affected if self.busy_for(pid)]
        if busy_affected:
            return False, "%s 还在回复，等它说完再调整其权限或移除" % "、".join(busy_affected)
        previous = copy.deepcopy(self.meta)
        old_work = {pid: old_perms[pid]["work"] for pid in old}
        self._ensure_meta_for(want)
        self.meta["participants"] = want
        for pid in set(old) - set(want):
            self.prune_contact_policies(pid)
        if "revoked_users" in self.meta:
            self.meta["revoked_users"] = [pid for pid in self.meta["revoked_users"] if pid not in want]
        joined = self.meta.get("member_joined_at", {})
        self.meta["member_joined_at"] = {
            pid: joined.get(pid, 0) if pid in old else len(self.messages)
            for pid in want if access.human(pid)
        }
        shared = self.meta.get("guest_discussion", {}) if guest_discussion is None else guest_discussion
        self.meta["guest_discussion"] = {pid: True for pid in want if shared.get(pid) and access.guest_model(pid)}
        grants = self.meta.setdefault("guest_runner_grants", {})
        if guest_discussion is not None:
            for pid in want:
                runner = access.guest_model(pid) if shared.get(pid) else None
                if runner:
                    grants[pid] = runner["image"]
                elif pid not in self.meta.get("agent_policies", {}) or "accept_users" not in self.meta["agent_policies"][pid]:
                    grants.pop(pid, None)
        if dispatch_devices is not None:
            self.meta["dispatch_devices"] = list(dispatch_devices)
        self.meta["tools"] = {a: self.meta["tools"].get(a) or agents.default_tools(a) for a in common.AIS}
        if member_permissions is not None:
            self.meta["permissions"] = {
                pid: access.normalize_member_permissions(pid, member_permissions.get(pid, {}))
                for pid in want
            }
            self.meta["files_perm_v2"] = True
        try:
            self.save_meta()
        except OSError:
            self.meta = previous
            raise
        enabled: list[str] = []
        disabled: list[str] = []
        for pid in want:
            allowed = access.permissions(self, pid)["work"]
            if allowed != old_work.get(pid, False):
                (enabled if allowed else disabled).append(pid)
        if enabled:
            self.system_note("已允许干活：" + "、".join(enabled), text_en="Work access granted: " + ", ".join(enabled))
        if disabled:
            self.system_note("已关闭干活权限：" + "、".join(disabled), text_en="Work access revoked: " + ", ".join(disabled))
        if want == old:
            return True, ""
        added = [a for a in want if a not in old]
        gone = [a for a in old if a not in want]
        bits = ["这场会议现在有：" + "、".join(want)]
        english = ["Session members: " + ", ".join(want) if want else "No members in this session"]
        if added:
            bits.append("新加入：" + "、".join(added))
            english.append("Joined: " + ", ".join(added))
        if gone:
            bits.append("退出：" + "、".join(gone) + "（它的会话还留着，重新勾上就能接上）")
            english.append("Left: " + ", ".join(gone) + " (add them again to resume their conversations)")
        self.add_message("系统", "；".join(bits), quiet=True, text_en=" · ".join(english))
    return True, ""


def set_members(self: "Room", ids, permissions, guest_discussion=None, dispatch_devices=None):
    from . import room as api
    if not isinstance(ids, list) or any(not isinstance(pid, str) for pid in ids):
        return False, "成员必须是联系人 ID 列表"
    if error := api.member_permissions_error(ids, permissions):
        return False, error
    if guest_discussion is not None and (not isinstance(guest_discussion, dict) or any(
            pid not in ids or not access.guest_model(pid) or type(value) is not bool
            for pid, value in guest_discussion.items())):
        return False, "当前没有可隔离开放给外部成员的 Agent"
    with self.lock:
        codex_before = (
            "codex" in self.ais,
            copy.deepcopy(access.permissions(self, "codex")) if "codex" in self.ais else None,
            bool(self.meta.get("guest_discussion", {}).get("codex")),
        )
    ok, msg = self.set_participants(ids, permissions, guest_discussion, dispatch_devices)
    if not ok:
        return ok, msg
    with self.lock:
        codex_after = (
            "codex" in self.ais,
            copy.deepcopy(access.permissions(self, "codex")) if "codex" in self.ais else None,
            bool(self.meta.get("guest_discussion", {}).get("codex")),
        )
    if codex_before != codex_after:
        agents.stop_codex(self)
    return True, ""


def remove_external_human(self: "Room", pid):
    with self.lock:
        if not access.human(pid) or pid not in self.ais:
            return False
        previous = copy.deepcopy(self.meta)
        self.meta["participants"] = [member for member in self.ais if member != pid]
        self.meta["revoked_users"] = list(dict.fromkeys([*self.meta.get("revoked_users", []), pid]))
        for key in ("permissions", "member_joined_at"):
            self.meta.get(key, {}).pop(pid, None)
        self.prune_contact_policies(pid)
        try:
            self.save_meta()
        except OSError:
            self.meta = previous
            raise
        self.pending[:] = [job for job in self.pending if job[3].root != pid]
        self._retain_queued_replies(lambda job: job[3].root != pid)
        return True


def prune_contact_policies(self: "Room", pid):
    group_semantic.remove_owner(self.meta, pid)
    for key in ("user_policies", "agent_policies"):
        policies = self.meta.get(key, {})
        policies.pop(pid, None)
        for row in policies.values():
            for field in ("call_agents", "accept_users", "accept_agents", "handoff_targets"):
                if field in row:
                    row[field] = [value for value in row[field] if value != pid]


def revoke_agent(self: "Room", pid):
    with self.turn_ready:
        if pid not in self.ais or access.human(pid):
            return False
        previous = copy.deepcopy(self.meta)
        self.meta["participants"] = [member for member in self.ais if member != pid]
        for key in ("permissions", "guest_discussion"):
            self.meta.get(key, {}).pop(pid, None)
        self.prune_contact_policies(pid)
        try:
            self.save_meta()
        except OSError:
            self.meta = previous
            raise
        self.interrupting.add(pid)
        self.state["epoch"][pid] = self.state["epoch"].get(pid, 0) + 1
        self.state["force_work"].discard(pid)
        self.pending[:] = [job for job in self.pending if job[0] != pid]
        self._retain_queued_replies(lambda job: job[0] != pid)
        if pid in self.state["running"]:
            self.state["stopped"].add(pid)
    try:
        self._interrupt_turns([pid], [pid], revoked=True)
        detached_jobs.cancel_jobs(self, [pid])
    finally:
        with self.turn_ready:
            self.interrupting.discard(pid)
            self.turn_ready.notify_all()
    self.add_message("系统", "已撤销 @%s 的本会话授权" % pid)
    return True


def revoke_guest_discussion(self: "Room", pid):
    with self.lock:
        if pid not in self.ais or access.human(pid):
            return False
        previous = copy.deepcopy(self.meta)
        self.meta.setdefault("guest_discussion", {}).pop(pid, None)
        self.meta.setdefault("guest_runner_grants", {}).pop(pid, None)
        for request in self.guest_work_requests.values():
            if request["agent"] == pid:
                request["state"] = "revoked"
        policy = self.meta.get("agent_policies", {}).get(pid, {})
        if "accept_users" in policy:
            policy["accept_users"] = []
        try:
            self.save_meta()
        except OSError:
            self.meta = previous
            raise

        def keep(job):
            return job[0] != pid or not access.human(job[3].root)

        self.pending[:] = [job for job in self.pending if keep(job)]
        self._retain_queued_replies(keep)
        context = self.turn_dispatch.get(pid)
        if context and access.human(context.root):
            self.state["stopped"].add(pid)
        return True


def revoke_dispatch_device(self: "Room", device_id):
    self._revoke_dispatch(lambda context: device_id in context.devices(), device_id)


def revoke_workspace_dispatch(self: "Room"):
    def denied(context):
        return context.ceiling == "work" and not devices.dispatch_work_allowed(context.devices(), self.workdir())

    self._revoke_dispatch(denied)


def _revoke_dispatch(self: "Room", denied, device_id=None):
    with self.turn_ready:
        running = [ai for ai, context in self.turn_dispatch.items() if denied(context)]

        def keep(job):
            return not denied(job[3])

        self.pending[:] = [job for job in self.pending if keep(job)]
        self._retain_queued_replies(keep)
        if device_id and self.state.get("debate_active") and self.meta.get("debate", {}).get("device") == device_id:
            self.cancel_debate()
        if not running:
            return
        self.interrupting.update(running)
        self.state["stopped"].update(running)
    try:
        self._interrupt_turns(running, running, revoked=True)
        for ai in running:
            detached_jobs.cancel_jobs(self, [ai])
    finally:
        with self.turn_ready:
            self.interrupting.difference_update(running)
            self.turn_ready.notify_all()


def set_device_dispatch(self: "Room", device_id, allowed):
    """Grant or revoke room dispatch authorization for a paired owner device."""
    with self.lock:
        current = list(self.meta.get("dispatch_devices", []))
        want = list(dict.fromkeys([*current, device_id])) if allowed else [pid for pid in current if pid != device_id]
        if want != current:
            previous = list(current)
            self.meta["dispatch_devices"] = want
            try:
                self.save_meta()
            except OSError:
                self.meta["dispatch_devices"] = previous
                raise
    if not allowed:
        self.revoke_dispatch_device(device_id)


def set_contact_policies(self: "Room", users, agent_policies, confirm_agent=""):
    with self.lock:
        if self.closed or self.busy_for():
            raise ValueError("请先结束正在执行的任务，再调整共享权限")
        users, agent_policies = access.normalize_policies(self, users, agent_policies)
        previous = copy.deepcopy(self.meta)
        self.meta.update(user_policies=users, agent_policies=agent_policies)
        grants = self.meta.setdefault("guest_runner_grants", {})
        for pid, policy in agent_policies.items():
            if pid != confirm_agent and policy.get("accept_users") == previous.get("agent_policies", {}).get(pid, {}).get("accept_users"):
                continue
            runner = access.guest_model(pid) if policy.get("accept_users") else None
            if runner:
                grants[pid] = runner["image"]
        try:
            self.save_meta()
        except OSError:
            self.meta = previous
            raise


def set_contact_policy(self: "Room", pid, policy):
    with self.lock:
        if pid not in self.ais or not isinstance(policy, dict):
            raise ValueError("请选择本会话的联系人与有效授权")
        users = copy.deepcopy(self.meta.get("user_policies", {}))
        agents = copy.deepcopy(self.meta.get("agent_policies", {}))
        (users if access.human(pid) else agents)[pid] = policy
        self.set_contact_policies(users, agents, "" if access.human(pid) else pid)


def reset_session(self: "Room", ai):
    with self.lock:
        if self.closed or ai not in self.ais:
            return False, "此 Agent 不在当前会话"
        if self.busy_for(ai) or self.meta.get("handed_off", {}).get(ai) or execution.binding(self, ai)["phase"] != "ready":
            return False, "请先等 %s 空闲并收回执行端" % ai
        sid = self.meta.get(ai + "_session")
        if not sid:
            return False, "此 Agent 没有可重开的会话"
        previous = copy.deepcopy(self.meta)
        self.meta["old_sessions"][ai].append(sid)
        self.meta.pop(ai + "_session")
        self.meta["last_seen"][ai] = -1
        self.meta["ctx"][ai] = None
        try:
            self.save_meta()
        except OSError:
            self.meta = previous
            raise
        self.system_note("已重置 %s 的会话接续，下次 @ 它时会新开会话" % ai,
                         text_en=f"{ai}'s conversation was reset. Mention it to start a new one.")
    return True, ""


def _recall_requires_rebuild(self: "Room", ai):
    previous = self.meta.get("recall_context", {}).get(ai, {})
    frontier = max(previous.get("upto", -1), self.meta["last_seen"][ai])
    return any(mid <= frontier for mid in self.recall_order[previous.get("count", 0):])


def _prepare_recall_context(self: "Room", ai):
    """Rotate a local session if its previously supplied context includes a new recall.

    Called under the room lock immediately before taking the next prompt snapshot.
    """
    if not execution.local(self, ai):
        return
    state = self.meta.setdefault("recall_context", {})
    previous = state.get(ai, {})
    rebuild = previous.get("rebuild", False) and not self.meta.get(ai + "_session")
    if self._recall_requires_rebuild(ai):
        rebuild = True
        sid = self.meta.pop(ai + "_session", None)
        if sid and sid not in self.meta["old_sessions"][ai]:
            self.meta["old_sessions"][ai].append(sid)
        self.meta["last_seen"][ai] = -1
        self.meta["ctx"][ai] = None
        self.meta.get("instruction_seen", {}).pop(ai, None)
        self.meta.get("compact_checkpoints", {}).pop(ai, None)
    state[ai] = {"count": len(self.recall_order), "upto": len(self.messages) - 1, "rebuild": rebuild}
    self.save_meta()


def member_mode(self: "Room", ai, requested=None):
    allowed = access.permissions(self, ai)["work"]
    if (registry.get(ai) or {}).get("driver") == "external":
        from .members import broker
        allowed = allowed and broker.status(ai)["allow_work"]
    return (requested or self.mode()) if allowed else "discuss"


def active_member_mode(self: "Room", ai):
    context = self.turn_dispatch.get(ai)
    return context.ceiling if context else self.member_mode(ai)


def execution_workdir(self: "Room", ai):
    if (registry.get(ai) or {}).get("driver") == "external":
        from .members import broker
        return broker.status(ai)["workdir"] or "该成员设备上配置的工作文件夹"
    return self.workdir()

# ---------- 模式 ----------
def set_mode(self: "Room", mode):
    """切模式。返回 (ok, 错误)。"""
    if mode not in MODES:
        return False, "未知模式"
    with self.lock:
        if self.meta.get("mode") == mode:
            return True, ""
        if self.busy_for():
            return False, "AI 还在回复，等它们说完再切模式"
        self.meta["mode"] = mode
        self.state["chain"] = 0
        self.save_meta()
    agents.stop_codex(self)   # 两种模式加载的工具不一样，下一轮按新模式重起
    return True, ""

# ---------- 干活模式：一步一步的改动记录、撤回 ----------
