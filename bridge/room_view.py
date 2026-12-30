"""Room view. Methods bound by bridge.room.Room."""
import math
import time
from typing import TYPE_CHECKING

from . import access, agents, common, debate, devices, execution, group_semantic, registry, room_continuation, task_waits
from . import workspace as ws
from .common import get_logger, is_archived
from .guard import guard

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def summary(self: "Room"):
    """会议列表里一行：标题、状态、谁在跑、消息数、最后一条 → 用户 的编号。"""
    with self.lock:
        last_tu = next((m["id"] for m in reversed(self.messages) if m.get("to_user")), -1)
        return {"id": self.id, "title": self.meta["title"], "created": self.meta.get("created", ""),
                "status": self.meta.get("status", "open"), "archived": is_archived(self.meta.get("status")),
                "workdir": self.workdir(), "project": self.meta.get("project", ""),
                "standalone": bool(self.meta.get("standalone")) and not (self.meta.get("project") or ""),
                "participants": list(self.ais), "mode": self.mode(), "loaded": True,
                "parent_id": (self.meta.get("lineage") or {}).get("parent_id", ""),
                "running": [a for a in self.state["running"]], "queued": self.queued_count(),
                "count": len(self.messages), "last_to_user": last_tu,
                "last_time": self.messages[-1]["time"] if self.messages else ""}


def api_state(self: "Room"):
    from . import room as api
    from .members import broker
    from . import group_dispatch as group
    from . import task_branches
    gi = ws.git_info(self.workdir())   # 锁外跑 git
    with self.lock:
        cps = self.meta.get("compact_checkpoints") or {}
        ais = {}
        for a in self.ais:
            cp = cps.get(a) if isinstance(cps, dict) else None
            cp_at = cp.get("time", "") if isinstance(cp, dict) and cp.get("summary") else ""
            failure = self.turn_failures.get(a)
            failure_id = failure["id"] if failure and failure["id"] not in self.recalled else None
            pending = self.turn_approvals.get(a)
            approval_payload = None
            if pending and pending["decision"] is None:
                approval_payload = {
                    **pending["request"],
                    "remaining": max(0, int(math.ceil(pending["deadline"] - time.monotonic()))),
                }
            ais[a] = {"session": bool(self.meta.get(a + "_session")), "handed_off": self.meta["handed_off"][a],
                      "failure": failure_id,
                      "approval": approval_payload,
                      "busy": self.busy_for(a), "compacting": a in self.state["compacting"],
                      "can_compact": self._can_compact_locked(a)[0] and a not in self.state["compacting"],
                      "compact_at": cp_at, "cmd": self.handoff_cmd(a),
                      "caps": dict((registry.get(a) or {}).get("caps") or {}), "handoff": self.can_handoff(a),
                      "model": self.model_info(a), "ctx": self.ctx_info(a),
                      "tools": agents.tools_summary(a, self.meta["tools"][a])}
        stops = {}
        for ai, row in self.meta.get("last_stop", {}).items():
            if ai not in self.ais:
                continue
            confirmed = broker.stop_confirmed(self.id, ai, row.get("execution_id", ""))
            stops[ai] = {"execution": "stopped" if confirmed else row.get("execution", "unknown"),
                         "result": row["result"], "usage_status": row["usage_status"],
                         "confirmed": "member" if confirmed else "local" if row.get("local_exit") else "",
                         "requested_at": row.get("stop_at")}
        return {"meeting": self.id, "title": self.meta["title"], "status": self.meta["status"],
                "participants": list(self.ais), "agents": registry.catalog()["agents"],
                "execution": {a: execution.describe(self, a) for a in self.ais if (registry.get(a) or {}).get("kind") != "user"},
                "members": {a: dict(broker.status(a, self.id if execution.binding(self, a)["endpoint"] == "desktop" else None), transport="desktop" if execution.binding(self, a)["endpoint"] == "desktop" else "member") if execution.remote(self, a) and (registry.get(a) or {}).get("kind") != "user" else {"automatic": (registry.get(a) or {}).get("kind") != "user", "transport": "human" if (registry.get(a) or {}).get("kind") == "user" else "http" if (registry.get(a) or {}).get("driver") == "http" else "local"} for a in self.ais},
                "project": self.meta.get("project", ""), "permissions": {a: access.permissions(self, a) for a in self.ais},
                "permission_details": {a: access.detailed_permissions(self, a) for a in self.ais},
                "driver_capabilities": {a["id"]: access.driver_capabilities(a["id"]) for a in registry.catalog()["agents"]},
                "role_presets": access.ROLE_PRESETS,
                "guest_discussion": dict(self.meta.get("guest_discussion", {})),
                "guest_work_requests": [{key: req[key] for key in ("id", "user", "agent", "task", "expires")}
                                        for req in self.guest_work_requests.values()
                                        if req["state"] == "pending" and req["expires"] > time.time()],
                "dispatch_devices": list(self.meta.get("dispatch_devices", [])),
                "remote_workspace": devices.remote_workspace_allowed(self.workdir()),
                "revoked_tasks": broker.cancellation_status(self.id),
                "user_policies": self.meta.get("user_policies", {}),
                "agent_policies": self.meta.get("agent_policies", {}),
                "archived": is_archived(self.meta["status"]),
                "announcement": self.meta["announcement"], "ann_ver": self.meta["ann_ver"], "ais": ais,
                "board": self.meta["board"], "workdir": self.workdir(), "default_workdir": common.PROJECT, "stop_each": True,
                "wrapup_target": self._wrapup_target(),
                "mode": self.mode(),
                "preview_rev": self.meta.get("perm_rev", 0),
                "reply_policy": group.settings(self), "relay_requests": group.invitations(self),
                "semantic_routing": group_semantic.view(self),
                "takeovers": group.takeovers(self),
                "task_branches": task_branches.view(self),
                "task_waits": [{k: w[k] for k in ("ai", "kind", "peer", "message_id", "source", "expires")}
                               for w in task_waits.current(self)],
                "last_stop": stops,
                "observations": self.meta.get("file_observations", [])[-5:],
                "debate": debate.snapshot(self),
                "debate_proposals": dict(self.meta.get("debate_proposals") or {}),
                "lineage": self.meta.get("lineage"),
                "children": list(self.meta.get("children") or []),
                "imported_from": self.meta.get("imported_from"),
                "context_alert": room_continuation.context_alert(self),
                "steps_undone": [int(k) for k, v in self.meta["steps"].items() if v.get("undone")],
                "steps": [self.step_info(seq) for seq in sorted(map(int, self.meta["steps"]))[-40:]],
                "git": gi,
                "running": list(self.state["running"]), "queued": self.queued_count(),
                "claims": [c for c in guard.listing() if c["room"] == self.id or api.in_dir(c["shown"], self.workdir())],
                "live": self._live_snapshot()}


def _live_snapshot(self: "Room", include_answer=False):
    return {a: {"text": v["text"], "details": v.get("details", ""), "time": v["time"],
                "secs": int(time.time() - v["since"]),
                "phase": ("stopping" if a in self.interrupting else "unknown" if a in self.state["stopped"]
                          else "approval" if a in self.turn_approvals else v.get("phase", "waiting")),
                "activity": v.get("activity"), "turn": v.get("turn", "queued"),
                "observed": v.get("observed", []),
                **({"answer": v.get("answer", "")} if include_answer else {})}
            for a, v in list(self.live.items()) if a not in self.state.get("debate_blind_posts", {})}


def messages_since(self: "Room", since, external_pid=None, *, include_live=False):
    with self.lock:
        messages = self.messages[since:]
        recalled = sorted(self.recalled)
        running, queued = list(self.state["running"]), self.queued_count()
        if external_pid is not None:
            messages = [m for m in messages if access.visible_message(self, external_pid, m)]
            if access.human(external_pid):
                recalled = [mid for mid in recalled if 0 <= mid < len(self.messages)
                            and access.visible_message(self, external_pid, self.messages[mid])]
                running, queued = [], 0
        result = {"meeting": self.id, "messages": messages, "next": len(self.messages),
                  "recalled": recalled, "running": running, "queued": queued}
        if include_live and external_pid is None:
            result["live"] = self._live_snapshot(include_answer=True)
        return result
