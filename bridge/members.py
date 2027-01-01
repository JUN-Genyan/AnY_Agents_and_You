"""One conversation scheduler, with leased tasks for members on other devices.

Tasks are never replayed after a server restart or an expired lease: executing a
coding task twice can have side effects. Only a live, authenticated receiver can
advertise automatic replies. The journal contains metadata, never task prompts.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import threading
import time
from typing import Any, Collection, cast

from . import common
from . import access, conn_settings, devices, registry
from .common import read_json, write_json, timeout_for

WORKER_TTL = 60   # 仅作默认值；实际按 conn_settings 的 offline_after（可按联系人设置）
STANDBY_STOP_COOLDOWN = 30    # 点了「停止待命」后短冷却，用于截停正在跑的旧循环而不长时间锁死手动重连
MAX_ACTIVE_TASKS = 100
MAX_RETAINED_TASKS = 200
MAX_MEMBER_REPLY_BYTES = 48 * 1024
MAX_SESSION_ID_LEN = 200
REVOCATION_STATES = ("revoked_pending_ack", "revoked", "stop_pending_ack", "stopped")


def ttl(pid: str, transport: str = "connector") -> int:
    try:
        return int(conn_settings.offline_seconds(pid, transport))
    except Exception:
        return WORKER_TTL
ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")


class Unclaimed(str):
    """Only emitted by the broker before a lease has been issued."""


class MemberError(Exception):
    def __init__(self, message: str, code: int = 409) -> None:
        super().__init__(message)
        self.code = code


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


_key_stamp: tuple[str, int, int, int, int] | None = None
_key_cache: dict[str, str] = {}


def current_digest(pid: str) -> str | None:
    assigned = devices.worker_digest(pid)
    if assigned is not None:
        return assigned or None
    with access.LOCK:
        global _key_stamp, _key_cache
        path = os.path.join(common.LOG_DIR, "contact_keys.json")
        try:
            st = os.stat(path)
        except OSError:
            _key_stamp, _key_cache = None, {}
            return None
        stamp = (path, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        if stamp != _key_stamp:
            entries = read_json(path)
            if not isinstance(entries, dict):
                _key_stamp, _key_cache = None, {}
                return None
            _key_stamp, _key_cache = stamp, entries
        val = _key_cache.get(pid)
        return str(val) if isinstance(val, str) else None


def authenticated_member(key: str, data: dict[str, Any]) -> str | None:
    if key.startswith("worker_"):
        pid = str(data.get("member") or "")
        spec = registry.get(pid)
        if (spec and spec["enabled"] and spec["driver"] == "external" and spec["kind"] != "user"
                and not data.get("room") and data.get("transport") in (None, "connector")
                and devices.verify_worker(key, pid)):
            return pid
        return None
    return access.identify(key)


def _key_is_current(pid: str, key: str) -> bool:
    digest = current_digest(pid)
    return bool(digest and secrets.compare_digest(digest, fingerprint(key)))


class Broker:
    def __init__(self) -> None:
        self.condition = threading.Condition(threading.RLock())
        self.workers: dict[str | tuple[str, str], dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.standby_stopped: dict[str, float] = {}   # pid -> 点「停止待命」的时间；冷却期内不自动复活
        saved = read_json(os.path.join(common.LOG_DIR, "member_tasks.json"))
        self.revocations = {row["id"]: row for row in saved if isinstance(row, dict) and row.get("id")
                            and row.get("state") in REVOCATION_STATES} if isinstance(saved, list) else {}
        # 任务闭环证据：{pid: {transport: 首次完成时间}}。心跳只证明通道活着，
        # 完成过真实任务才证明这条通道的执行链路真能跑通。
        raw_roundtrips = read_json(os.path.join(common.LOG_DIR, "member_roundtrips.json"))
        self.roundtrips: dict[str, dict[str, float]] = {
            str(pid): {str(tr): float(ts) for tr, ts in rows.items() if isinstance(ts, (int, float))}
            for pid, rows in raw_roundtrips.items() if isinstance(rows, dict)
        } if isinstance(raw_roundtrips, dict) else {}

    def _journal(self) -> None:
        os.makedirs(common.LOG_DIR, exist_ok=True)
        rows = [{k: t[k] for k in ("id", "room", "member", "state", "created", "updated", "reason")}
                for t in list(self.tasks.values())[-100:] if t["id"] not in self.revocations]
        write_json(os.path.join(common.LOG_DIR, "member_tasks.json"), rows + list(self.revocations.values()))

    def _record_roundtrip(self, pid: str, transport: str) -> None:
        rows = self.roundtrips.setdefault(pid, {})
        if rows.get(transport):
            return
        rows[transport] = time.time()
        try:
            os.makedirs(common.LOG_DIR, exist_ok=True)
            write_json(os.path.join(common.LOG_DIR, "member_roundtrips.json"), self.roundtrips)
        except OSError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass   # 证据写盘失败不影响任务闭环本身

    def _state(self, task: dict[str, Any], state: str, reason: str = "") -> None:
        task.update(state=state, reason=reason, updated=time.time())
        if state in REVOCATION_STATES:
            receipt = {key: task[key] for key in ("id", "room", "member", "state", "created", "updated", "reason", "worker", "digest")}
            receipt["execution_id"] = task.get("execution_id", "")
            receipt["lease_digest"] = fingerprint(task["lease"]) if task.get("lease") else ""
            self.revocations[task["id"]] = receipt
            if len(self.revocations) > 100:
                self.revocations.pop(next(iter(self.revocations)))
        self.condition.notify_all()
        self._journal()

    def _registered(
        self, pid: str, worker: str, key: str, room: str = "", token: str = "", leased: bool = False
    ) -> dict[str, Any]:
        w = self.workers.get((pid, room)) if room else self.workers.get(pid)
        if not w or w["id"] != worker or w["digest"] != fingerprint(key):
            raise MemberError("成员连接已失效，请重新连接", 403)
        if room and not leased:
            from . import execution, room as R
            r = R.rooms.get(room)
            if not r or not execution.authorize(r, pid, worker, token, lifecycle=True):
                raise MemberError("会话不属于此执行端或执行端凭证已失效", 403)
        return w

    def register(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        spec = registry.get(pid)
        if not spec or spec.get("kind") == "user":
            raise MemberError("只有成员可以领取自动响应任务", 403)
        worker = str(data.get("worker") or "")
        if not ID.fullmatch(worker):
            raise MemberError("worker 必须是 1–80 位字母数字、横线或下划线", 400)
        scope = str(data.get("room") or "")
        req_transport = str(data.get("transport") or "")
        req_adapter = str(data.get("adapter") or "").strip()[:40]
        room: Any = None
        registration: dict[str, Any] = {}
        if scope:
            if req_transport not in ("standby", "desktop_bridge"):
                raise MemberError("会话独占接入需要使用 any_standby 或受信任的桌面桥接适配器", 400)
            from . import execution, room as R
            room = R.rooms.get(scope)
            if not room or not access.allowed(room, pid):
                raise MemberError("未加入此会话或没有读取权限", 403)
            try:
                registration = execution.claim(
                    room, pid, worker, str(data.get("native_session") or ""),
                    str(data.get("binding_challenge") or ""), str(data.get("binding_token") or ""),
                    transport=req_transport, adapter=req_adapter,
                )
            except (ValueError, OSError) as error:
                raise MemberError(str(error), 409) from error
        slot: str | tuple[str, str] = (pid, scope) if scope else pid
        with self.condition:
            old = self.workers.get(slot)
            transport = str(req_transport or (old.get("transport") if old and old["id"] == worker else "") or "connector")
            adapter = req_adapter or (old.get("adapter", "") if old and old["id"] == worker else "")
            # 待命通道与桌面桥接通道任何驱动都能用（Claude/Codex/OpenCode 桌面端、ACP、external）；
            # 普通「自动响应端」仍然只给 Harness 成员，避免把本机 CLI 误当成远程执行端。
            if spec["driver"] != "external" and transport not in ("standby", "desktop_bridge"):
                raise MemberError("只有 Harness 成员可以领取自动响应任务", 403)
            if transport in ("standby", "desktop_bridge") and not conn_settings.get("standby_enabled", pid):
                raise MemberError("桌面自动接听已关闭", 403)
            if (old and old["digest"] == fingerprint(key) and old["id"] != worker
                    and (self._available(pid, old, time.time()) or self._claimed(pid, old))):
                raise MemberError("此联系人已有自动响应端；不同 Harness 请分别添加为成员")
            if old and (old["id"] != worker or old["digest"] != fingerprint(key)):
                for task in self.tasks.values():
                    if task["member"] == pid and (not scope or task["room"] == scope) and task["state"] in ("queued", "claimed"):
                        self._state(task, "cancelled", "执行端已更换，旧任务不会重复执行")
            now = time.time()
            started = old.get("started", now) if (old and not old.get("expired") and old["id"] == worker and old["digest"] == fingerprint(key)) else now
            default_device = (
                "桌面会话桥接" if transport == "desktop_bridge"
                else "本机 MCP 待命" if transport == "standby"
                else "未命名设备"
            )
            self.workers[slot] = {"id": worker, "member": pid, "room": scope,
                                 "native_session": str(data.get("native_session") or ""),
                                 "digest": fingerprint(key), "seen": now, "started": started,
                                 "transport": transport,
                                 "adapter": adapter,
                                 "device": str(data.get("device") or default_device)[:80],
                                 "workdir": str(data.get("workdir") or "成员自己的工作文件夹")[:500],
                                 "allow_work": data.get("allow_work") is True}
            self.condition.notify_all()
        if scope:
            try:
                registration["binding_version"] = execution.activate(room, pid, worker, registration["binding_token"])
            except (ValueError, OSError) as error:
                with self.condition:
                    self.workers.pop(slot, None)
                raise MemberError(str(error), 409) from error
        cfg_transport = "connector" if transport == "desktop_bridge" else transport
        cfg = conn_settings.member_config(pid, cfg_transport)
        return {"ok": True, "member": pid, "protocol": 1, "heartbeat_interval": cfg["heartbeat_interval"],
                "execution_instance": worker,
                "settings": cfg, "settings_rev": cfg["rev"], **registration}

    def _claimed(self, pid: str, worker: dict[str, Any]) -> bool:
        return any(t["member"] == pid and t["state"] == "claimed" and t["worker"] == worker["id"]
                   and t["digest"] == worker["digest"]
                   and (t["room"] if t.get("binding_version") is not None else "") == worker.get("room", "")
                   for t in self.tasks.values())

    @staticmethod
    def _expires(pid: str, worker: dict[str, Any] | None) -> float | None:
        if worker and worker.get("transport") == "standby":
            minutes = conn_settings.get("standby_max", pid)
            if minutes:
                return float(worker["started"] + minutes * 60)
        return None

    def _available(self, pid: str, worker: dict[str, Any], now: float) -> bool:
        tr = worker.get("transport", "connector")
        if tr == "standby":
            until = self._expires(pid, worker)
            if worker.get("expired") or not conn_settings.get("standby_enabled", pid) or (until and now >= until):
                return False
        elif tr == "desktop_bridge":
            if worker.get("expired") or not conn_settings.get("standby_enabled", pid):
                return False
            return now - float(worker["seen"]) < ttl(pid, "connector")
        return now - float(worker["seen"]) < ttl(pid, tr)

    def status(self, pid: str, room: str | None = None) -> dict[str, Any]:
        digest = current_digest(pid)
        with self.condition:
            w = self.workers.get((pid, room)) if room else self.workers.get(pid)
            now = time.time()
            if not room and (not w or w["digest"] != digest or not self._available(pid, w, now)):
                scoped = [value for slot, value in self.workers.items() if isinstance(slot, tuple)
                          and slot[0] == pid and value["digest"] == digest]
                if scoped:
                    w = next((value for value in scoped if self._available(pid, value, now)), w or scoped[0])
            if w and w["digest"] != digest:
                w = None
            live_worker = w if w and self._available(pid, w, now) else None
            until = self._expires(pid, w)
            busy = bool(w and self._claimed(pid, w))
            paused = not conn_settings.get("standby_enabled", pid)
            state = ("executing" if live_worker else "unconfirmed") if busy else (
                "listening" if live_worker else "paused" if paused else "expired" if w and (w.get("expired") or (until and now >= until))
                else "offline" if w else "waiting")
            transport = live_worker.get("transport", "connector") if live_worker else ""
            adapter = live_worker.get("adapter", "") if live_worker else (w.get("adapter", "") if w else "")
            standby = bool(live_worker and transport == "standby")
            desktop_bridge = bool(live_worker and transport == "desktop_bridge")
            roundtrip_at = (self.roundtrips.get(pid) or {}).get(transport, 0.0) if live_worker else 0.0
            bridge_label = {
                "claude-mod": "Claude Mod 已连接",
                "opencode-shared": "OpenCode 桌面已连接",
            }.get(adapter, "桌面桥接已连接")
            default_label = (
                bridge_label if desktop_bridge
                else "MCP 待命中" if standby
                else ("自动响应已连接" if live_worker else "等待成员开启自动响应")
            )
            return {"automatic": bool(live_worker), "standby": standby, "desktop_bridge": desktop_bridge,
                    "transport": transport, "adapter": adapter,
                    "listener_state": state, "executing": busy, "standby_until": until,
                    "last_seen": w.get("seen") if w else None, "standby_enabled": not paused,
                    "worker": live_worker["id"] if live_worker else "",
                    "device": live_worker["device"] if live_worker else "", "workdir": live_worker["workdir"] if live_worker else "",
                    "allow_work": bool(live_worker and live_worker["allow_work"]),
                    "roundtrip": bool(roundtrip_at), "roundtrip_at": roundtrip_at or None,
                    "label": {"paused": "桌面接听已关闭", "expired": "待命已到期", "executing": "正在执行任务",
                              "unconfirmed": "执行状态待确认，仍在等待原任务回复", "offline": "接听已中断"}.get(
                                  state, default_label)}

    def _valid(self, task: dict[str, Any]) -> bool:
        # Do not acquire a room lock while holding the broker lock.
        from . import room as R
        r = R.rooms.get(task["room"])
        from . import execution
        return bool(r and not r.closed and access.allowed(r, task["member"], "read") and access.allowed(r, task["member"], "post")
                    and all(r.device_can_dispatch(device) for device in task.get("dispatch_devices", ()))
                    and (task.get("binding_version") is None or (execution.version(r, task["member"]) == task["binding_version"]
                         and execution.binding(r, task["member"])["phase"] == "ready"))
                    and r.job_tag(task["member"]) == task["epoch"] and current_digest(task["member"]) == task["digest"])

    def call(
        self, pid: str, prompt: str, session: str | None, mode: str, room: Any, images: tuple = (),
        *, english: bool | None = None
    ) -> tuple[bool, str, str | None, list[Any]]:
        if not access.allowed(room, pid, "read") or not access.allowed(room, pid, "post"):
            return False, "此成员未加入会话或没有读取、发言权限", session, []
        from . import execution
        bound = execution.binding(room, pid)
        scope = room.id if bound["channel"] == "desktop" else ""
        status = self.status(pid, scope or None)
        if not status["automatic"]:
            if status["listener_state"] == "paused":
                return False, Unclaimed("已关闭桌面接听。请在联系人「连接与自动响应」中允许接听，再在桌面软件中开启。"), session, []
            if status["listener_state"] == "unconfirmed":
                return False, "仍在等待原任务回复，暂不重复派发。", session, []
            if ((registry.get(pid) or {}).get("desktop") or {}).get("host") == "antigravity" and not scope:
                return False, "请在 Antigravity App 的会话侧栏打开「AnY 自动接听」，或改用本机 CLI 联系人。", session, []
            return False, Unclaimed("%s 尚未开启自动响应；请在该软件里输入 /any_standby（或调用 ai-bridge 的 any_standby 工具）开启待命，或运行成员连接端。" % pid), session, []
        mode = room.member_mode(pid, mode)
        # 待命端默认只读：会话是干活模式，也要这个联系人自己允许改文件才真的进 work。
        if mode == "work" and not status.get("allow_work"):
            mode = "discuss"
        workspace = room.meta.get("agent_policies", {}).get(pid, {}).get("workspace")
        if workspace is not None:
            if not all(workspace.get(action) for action in access.WORKSPACE_ACTIONS):
                return False, "该执行端不支持强制落实选定的工作区限制", session, []
            if workspace.get("worker") != status["worker"] or workspace.get("path") != status["workdir"]:
                return False, "执行设备或目录已变更，请重新授权工作区", session, []
        digest = current_digest(pid)
        now = time.time()
        with self.condition:
            assigned = self.workers.get((pid, scope) if scope else pid)
            if (not assigned or assigned["id"] != status["worker"] or assigned["digest"] != digest
                    or not self._available(pid, assigned, now)):
                return False, Unclaimed("此会话未接听或执行端已更换，请检查连接。"), session, []
            if getattr(room, "turn_recalled", lambda _: False)(pid) or getattr(room, "turn_revoked", lambda _: False)(pid):
                return False, "", session, []
            # Bound both active jobs and retained completions.
            active = sum(t["state"] in ("queued", "claimed") for t in self.tasks.values())
            if active >= MAX_ACTIVE_TASKS:
                return False, "会议室待处理任务过多，请稍后重试", session, []
            for tid, old in list(self.tasks.items()):
                if len(self.tasks) <= MAX_RETAINED_TASKS:
                    break
                if old["state"] not in ("queued", "claimed"):
                    self.tasks.pop(tid)
            tid = secrets.token_urlsafe(18)
            task = {"id": tid, "room": room.id, "member": pid, "state": "queued", "created": now, "updated": now,
                    "reason": "", "digest": digest, "epoch": room.job_tag(pid), "worker": None, "transport": status["transport"],
                    "payload": {"protocol": 1, "id": tid, "room": room.id, "member": pid, "title": room.title(),
                                "goal": room.goal(), "prompt": prompt, "session": session or "", "mode": mode,
                                "board": [dict(b) for b in room.meta.get("board", [])],
                                "permissions": access.permissions(room, pid), "model": room.effective_models(pid)[0] if not scope else "",
                                "effort": room.effective_models(pid)[1] if not scope else "", "allow_work": bool(status.get("allow_work")),
                                "execution": {"location": "member", "workdir": status["workdir"]},
                                "images": [str(p) for p in images or ()]}}
            if english is None:
                english = getattr(room, "prompt_in_english", lambda _: False)(pid)
            if english:
                task["payload"]["ui_lang"] = "en"
            context = getattr(room, "turn_dispatch", {}).get(pid)
            if context is not None:
                task["dispatch_devices"] = context.devices()
            if workspace is not None:
                task["payload"]["workspace_binding"] = {"worker": workspace["worker"], "path": workspace["path"]}
            if scope:
                task["binding_version"] = bound["version"]
                task["payload"]["execution"].update(location="desktop", binding_version=bound["version"], worker=bound["worker"])
            task["execution_id"] = getattr(room, "state", {}).get("active_executions", {}).get(pid, {}).get("execution_id", "")
            task["deadline"] = now + timeout_for(mode, pid)[1]
            self.tasks[tid] = task
            self._state(task, "queued")
        while True:
            valid = self._valid(task)
            revoked = not valid and getattr(room, "turn_revoked", lambda _: False)(pid)
            online = self.status(pid, scope or None)["automatic"]
            with self.condition:
                if task["state"] == "completed":
                    result = task["result"]
                    if not valid:
                        return False, "成员权限或任务已变更，已丢弃迟到的回复", session, []
                    if result["ok"] and hasattr(room, "note_ctx"):
                        if result.get("ctx_used") or result.get("ctx_ratio"):
                            room.note_ctx(pid, result)
                        elif task.get("binding_version") is not None:
                            from . import native_session
                            if native_session.provider(pid):
                                actual = native_session.observed(pid, result.get("session") or session or "")
                                if actual.get("ctx_used"):
                                    room.note_ctx(pid, actual)
                    return result["ok"], result["text"], result.get("session") or session, []
                if task["state"] in ("cancelled", "failed", *REVOCATION_STATES):
                    return False, task["reason"] or "成员任务已取消", session, []
                # MCP hosts can be silent for an entire model turn. Only the original
                # lease may still reply. Never offer new tasks on a stale heartbeat.
                waiting_reply = task["state"] == "claimed" and task.get("transport") == "standby"
                timed_out = time.time() >= task["deadline"]
                if not valid or (not online and not waiting_reply) or timed_out:
                    if revoked:
                        self._revoke(task)
                        return False, task["reason"], session, []
                    if not valid and task["state"] == "claimed":
                        self._stop(task)
                        return False, task["reason"], session, []
                    reason = "成员权限或会话状态已变更" if not valid else "成员任务超时" if timed_out else "成员连接中断，任务已停止；不会自动重复执行"
                    if valid and task["state"] == "queued" and not task["worker"]:
                        reason = Unclaimed(reason)
                    self._state(task, "cancelled", reason)
                    return False, reason, session, []
                self.condition.wait(.2)

    def active_claimed_task(self, pid: str, room_id: str) -> dict[str, Any] | None:
        """Return active claimed task metadata if pid is currently executing a leased turn in room_id."""
        now = time.time()
        with self.condition:
            for t in self.tasks.values():
                if (t["member"] == pid and t["room"] == room_id and t["state"] == "claimed"
                        and now < t["deadline"]):
                    return {"id": t["id"], "worker": t.get("worker") or "", "transport": t.get("transport") or ""}
        return None

    def _leased_task(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        with self.condition:
            task = self.tasks.get(str(data.get("task") or ""))
            if not task:
                raise MemberError("任务已过期或会议室已重启，不要重复执行", 410)
            if task["member"] != pid or task["digest"] != fingerprint(key) or task.get("worker") != data.get("worker"):
                raise MemberError("不能访问其他成员或连接端的任务", 403)
            if not secrets.compare_digest(task.get("lease", "!"), str(data.get("lease") or "")):
                raise MemberError("任务租约不匹配", 403)
        return task

    def _task(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        task = self._leased_task(pid, key, data)
        if task["state"] in REVOCATION_STATES:
            raise MemberError("任务已撤权，请停止执行", 410)
        if not self._valid(task):
            raise MemberError("任务已取消，禁止继续执行", 410)
        return task

    def desktop_task(self, pid: str, key: str, tid: str) -> dict[str, Any]:
        """Resolve only a live, read-only panel dispatch for this contact."""
        with self.condition:
            t = self.tasks.get(tid)
            if (not t or t["member"] != pid or t["state"] != "claimed" or t.get("binding_version") is not None
                    or not t["worker"].startswith("panel-") or t["payload"]["mode"] != "discuss"):
                raise MemberError("没有可读取的侧栏任务", 410)
            args = {"worker": t["worker"], "task": tid, "lease": t["lease"]}
        task = self._task(pid, key, args)
        with self.condition:
            registered = self._registered(pid, args["worker"], key)
            if task["state"] != "claimed" or time.time() >= task["deadline"] or time.time() - registered["seen"] >= ttl(pid, "standby"):
                raise MemberError("侧栏任务已结束", 410)
            return {"worker": args["worker"], "task": dict(task["payload"], lease=args["lease"])}

    def receive(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        try:
            wait = max(0, min(55, int(data.get("timeout", conn_settings.get("long_poll", pid)))))
        except (TypeError, ValueError):
            raise MemberError("timeout 必须是整数", 400) from None
        with common.poll_window(wait) as duration:
            return self._receive(pid, key, data, duration)

    def _receive(self, pid: str, key: str, data: dict[str, Any], wait: int) -> dict[str, Any]:
        end = time.monotonic() + wait
        scope = str(data.get("room") or "")
        worker_id = str(data.get("worker") or "")
        while True:
            if not _key_is_current(pid, key):
                raise MemberError("接入密钥已失效", 401)
            with self.condition:
                w = self.workers.get((pid, scope) if scope else pid)
                if pid in self.standby_stopped and (not w or w.get("transport") in ("standby", "desktop_bridge")):
                    return {"task": None, "stopped": True, "settings_rev": conn_settings.rev()}
                # Authorization can acquire a room lock, so perform it outside the broker lock.
            w = self._registered(pid, worker_id, key, scope, str(data.get("binding_token") or ""))
            if scope:
                from . import execution, room as R
                r = R.rooms.get(scope)
                row = execution.binding(r, pid)
                if row.get("target") == "cli":
                    return {"task": None, "release": True, "settings_rev": conn_settings.rev()}
            with self.condition:
                if w.get("transport") in ("standby", "desktop_bridge"):
                    if not conn_settings.get("standby_enabled", pid):
                        return {"task": None, "stopped": True, "settings_rev": conn_settings.rev()}
                    until = self._expires(pid, w)
                    if until and time.time() >= until:
                        return {"task": None, "expired": True, "settings_rev": conn_settings.rev()}
                w["seen"] = time.time()
                candidates = [t for t in self.tasks.values() if t["member"] == pid and
                              (t["room"] == scope if scope else t.get("binding_version") is None) and t["state"] in ("queued", "claimed")]
            for task in candidates:
                if not self._valid(task):
                    continue
                with self.condition:
                    if self.workers.get((pid, scope) if scope else pid) is not w or not self._available(pid, w, time.time()):
                        break
                    if w.get("transport") in ("standby", "desktop_bridge") and self._claimed(pid, w):
                        break
                    if task["transport"] != w.get("transport") or time.time() >= task["deadline"]:
                        continue
                    if task["state"] not in ("queued", "claimed"):
                        continue
                    workspace = task["payload"].get("workspace_binding")
                    if workspace and (workspace["worker"] != w["id"] or workspace["path"] != w["workdir"]):
                        self._state(task, "cancelled", "当前执行设备或工作目录不符合授权")
                        continue
                    if task["payload"]["mode"] == "work" and not w["allow_work"]:
                        self._state(task, "cancelled", "执行端已关闭干活权限")
                        continue
                    if task["state"] == "claimed" and task["worker"] != w["id"]:
                        continue
                    if task["state"] == "queued":
                        task.update(worker=w["id"], transport=w.get("transport", "connector"),
                                    lease=secrets.token_urlsafe(24))
                        self._state(task, "claimed")
                    return {"task": dict(task["payload"], lease=task["lease"]), "settings_rev": conn_settings.rev()}
            with self.condition:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return {"task": None, "settings_rev": conn_settings.rev()}
                self.condition.wait(min(.5, remaining))

    def heartbeat(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        task = self._task(pid, key, data) if data.get("task") else None
        scope = task["room"] if task and task.get("binding_version") is not None else str(data.get("room") or "")
        w = self._registered(pid, str(data.get("worker") or ""), key, scope, str(data.get("binding_token") or ""), leased=task is not None)
        with self.condition:
            w["seen"] = time.time()
        if data.get("task"):
            task = self._task(pid, key, data)
            return {"ok": True, "state": task["state"], "settings_rev": conn_settings.rev()}
        return {"ok": True, "settings_rev": conn_settings.rev()}

    def complete(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        task = self._task(pid, key, data)
        if not isinstance(data.get("ok"), bool) or not isinstance(data.get("text"), str) or not data["text"].strip():
            raise MemberError("ok 必须是布尔值，text 必须为非空回复", 400)
        if len(data["text"].encode()) > MAX_MEMBER_REPLY_BYTES or len(str(data.get("session") or "")) > MAX_SESSION_ID_LEN:
            raise MemberError("回复或 session 过长", 413)
        from . import drivers
        usage_res: dict[str, Any] = {}
        drivers.extract_ctx_usage(data, usage_res)
        result = {"ok": data["ok"], "text": data["text"], "session": str(data.get("session") or "")}
        if usage_res.get("ctx_used"):
            result["ctx_used"] = usage_res["ctx_used"]
        if usage_res.get("ctx_win"):
            result["ctx_win"] = usage_res["ctx_win"]
        if usage_res.get("ctx_ratio"):
            result["ctx_ratio"] = usage_res["ctx_ratio"]
        if task.get("binding_version") is not None:
            expected = task["payload"]["session"]
            if result["session"] and result["session"] != expected:
                raise MemberError("桌面端不能替换共享的原生会话", 409)
            result["session"] = expected
        with self.condition:
            if task["state"] == "completed":
                if task["result"] != result:
                    raise MemberError("任务已完成，不能用不同结果覆盖")
                return {"ok": True, "duplicate": True}
            if task["state"] != "claimed" or time.time() >= task["deadline"]:
                raise MemberError("任务已经停止，迟到的回复不会进入会话", 410)
            task["result"] = result
            self._state(task, "completed")
            self._record_roundtrip(pid, str(task.get("transport") or "connector"))
        return {"ok": True, "duplicate": False}

    def progress(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        task = self._task(pid, key, data)
        with self.condition:
            if task["state"] != "claimed":
                raise MemberError("任务已经停止", 410)
            scope = task["room"] if task.get("binding_version") is not None else ""
            self.workers[(pid, scope) if scope else pid]["seen"] = time.time()
        text = str(data.get("text") or "").strip()
        if not text or len(text.encode()) > 16000:
            raise MemberError("进度文字为空或过长", 400)
        from .room import rooms
        r = rooms.get(task["room"])
        if r is None:
            raise MemberError("会议已关闭或不存在", 410)
        r.post_progress(pid, text, [])
        return {"ok": True}

    def live(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        task = self._task(pid, key, data)
        if task["state"] != "claimed":
            raise MemberError("任务已经停止", 410)
        from .room import rooms
        r = rooms.get(task["room"])
        if r is None:
            raise MemberError("会议已关闭或不存在", 410)
        r.push_live(pid, {"live":str(data.get("text") or "")[:400]})
        return {"ok":True}

    def cancellation_status(self, room: str) -> list[dict[str, str]]:
        with self.condition:
            return [{"member": task["member"], "state": task["state"], "reason": task["reason"]}
                    for task in self.revocations.values() if task["room"] == room and task["state"].startswith("revoked")]

    def stop_confirmed(self, room: str, member: str, execution_id: str) -> bool:
        with self.condition:
            return bool(execution_id) and any(
                receipt["room"] == room and receipt["member"] == member and receipt["state"] == "stopped"
                and receipt.get("execution_id") == execution_id for receipt in self.revocations.values()
            )

    def acknowledge_stop(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        with self.condition:
            task_id = str(data.get("task") or "")
            receipt = self.revocations.get(task_id)
            if receipt is None:
                task = self._leased_task(pid, key, data)
                return {"ok": True, "state": task["state"]}
            if (receipt["member"] != pid or receipt.get("worker") != data.get("worker")
                    or not secrets.compare_digest(receipt.get("digest", ""), fingerprint(key))
                    or not secrets.compare_digest(receipt.get("lease_digest", ""), fingerprint(str(data.get("lease") or "")))):
                raise MemberError("不能确认其他任务的停止回执", 403)
            if receipt["state"] in ("revoked_pending_ack", "stop_pending_ack"):
                state = "revoked" if receipt["state"] == "revoked_pending_ack" else "stopped"
                reason = ("已撤权，" if state == "revoked" else "") + "执行端已确认停止"
                if live_task := self.tasks.get(task_id):
                    self._state(live_task, state, reason)
                else:
                    receipt.update(state=state, reason=reason, updated=time.time())
                    self._journal()
            return {"ok": True, "state": self.revocations[task_id]["state"]}

    def _stop(self, task: dict[str, Any]) -> None:
        claimed = task["state"] == "claimed"
        self._state(task, "stop_pending_ack" if claimed else "stopped",
                    "已停止接收结果，执行端是否结束尚未确认。" if claimed else "已清除未领取任务")

    def _revoke(self, task: dict[str, Any]) -> None:
        claimed = task["state"] == "claimed"
        self._state(task, "revoked_pending_ack" if claimed else "revoked",
                    "已撤权，停止待确认" if claimed else "已撤权，任务尚未领取")

    def cancel(self, room: str, members: Collection[str], revoked: bool = False) -> None:
        with self.condition:
            for task in self.tasks.values():
                if task["room"] == room and task["member"] in members and task["state"] in ("queued", "claimed"):
                    if revoked:
                        self._revoke(task)
                    else:
                        self._stop(task)

    def disconnect(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        scope = str(data.get("room") or "")
        registered = self._registered(pid, str(data.get("worker") or ""), key, scope, str(data.get("binding_token") or ""))
        with self.condition:
            slot = (pid, scope) if scope else pid
            if self.workers.get(slot) is not registered:
                raise MemberError("连接端已更换")
            self.workers.pop(slot, None)
            for task in self.tasks.values():
                if task["member"] == pid and (not scope or task["room"] == scope) and task["state"] in ("queued", "claimed"):
                    self._state(task, "cancelled", "成员已断开连接")
        return {"ok": True}

    def sync_listeners(self, pid: str | None = None) -> None:
        """Apply the owner's preferences immediately, including to pending polls."""
        with self.condition:
            targets = {w["member"] for w in self.workers.values() if w.get("transport") in ("standby", "desktop_bridge")}
            for member in ({pid} if pid else targets | set(self.standby_stopped)):
                if conn_settings.get("standby_enabled", member):
                    self.standby_stopped.pop(member, None)
                else:
                    self.stop_standby(member, all_transports=False)
            self.condition.notify_all()

    def stop_standby(self, pid: str, *, all_transports: bool = True) -> dict[str, Any]:
        now = time.time()
        with self.condition:
            self.standby_stopped[pid] = now
            # 顺手清掉已经过期的标记，避免这个集合无限长
            for old, at in list(self.standby_stopped.items()):
                if now - at >= STANDBY_STOP_COOLDOWN:
                    self.standby_stopped.pop(old, None)
            for slot, w in list(self.workers.items()):
                if w["member"] == pid and (all_transports or w.get("transport") in ("standby", "desktop_bridge")):
                    self.workers.pop(slot, None)
            for task in self.tasks.values():
                if task["member"] == pid and (all_transports or task.get("transport") in ("standby", "desktop_bridge")) and task["state"] in ("queued", "claimed"):
                    self._state(task, "cancelled", "AnY 端已停止此成员的待命状态")
            self.condition.notify_all()
        return {"ok": True, "member": pid, "stopped": True, "resume_after": STANDBY_STOP_COOLDOWN}

    def standby(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        scope = str(data.get("room") or "")
        worker = str(data.get("worker") or ("standby-" + fingerprint(key + scope)[:16]))
        with self.condition:
            if not conn_settings.get("standby_enabled", pid):
                return {"status": "stopped", "member": pid, "worker": worker,
                        "next_step": "已关闭桌面接听，请停止调用。可在联系人基础设置中重新允许接听。"}
            stopped_at = self.standby_stopped.get(pid)
            if stopped_at is not None:
                left = int(STANDBY_STOP_COOLDOWN - (time.time() - stopped_at))
                if left > 0:
                    wait_hint = ("%d 分钟" % max(1, left // 60)) if left >= 60 else ("%d 秒" % left)
                    return {"status": "stopped", "member": pid, "worker": worker, "resume_after": left,
                            "next_step": "AnY 端已停止待命（%s内不会恢复）。请停止循环调用 any_standby 并告知用户待命已结束。" % wait_hint}
                self.standby_stopped.pop(pid, None)
        reg_data = {
            "worker": worker,
            "transport": "standby",
            "device": str(data.get("device") or "本机 MCP 待命"),
            "workdir": str(data.get("workdir") or os.getcwd()),
            "allow_work": data.get("allow_work") is True,
            "room": scope, "native_session": data.get("native_session"),
            "binding_challenge": data.get("binding_challenge"), "binding_token": data.get("binding_token"),
        }
        # A release request must be acknowledged without trying to register a new owner.
        if scope:
            from . import execution, room as R
            r = R.rooms.get(scope)
            if r and execution.binding(r, pid).get("target") == "cli" and execution.authorize(r, pid, worker, str(data.get("binding_token") or ""), lifecycle=True):
                return {"status": "release", "room": scope, "worker": worker,
                        "next_step": "会议室请求释放此会话。停止执行任务，调用 release_session(room, worker, binding_token)，之后结束待命循环。"}
        registration = self.register(pid, key, reg_data)
        scoped_fields: dict[str, Any] = {
            k: registration[k] for k in ("binding_token", "binding_version") if k in registration
        }
        poll = data.get("timeout", conn_settings.get("standby_poll", pid))
        res = self.receive(pid, key, {"worker": worker, "timeout": poll, "room": scope,
                                    "binding_token": registration.get("binding_token") or data.get("binding_token")})
        if res.get("expired"):
            with self.condition:
                slot = (pid, scope) if scope else pid
                w = self.workers.get(slot)
                if w and w["id"] == worker:
                    w["expired"] = True
            return {"status": "expired", "member": pid, "worker": worker,
                    "next_step": "已达到最长待命时长，请结束循环并告知用户。"}
        if res.get("release"):
            return {"status": "release", "room": scope, "worker": worker, **scoped_fields,
                    "next_step": "停止接单，调用 release_session(room, worker, binding_token) 释放原生会话，然后结束待命。"}
        if res.get("stopped"):
            left = int(STANDBY_STOP_COOLDOWN - (time.time() - self.standby_stopped.get(pid, 0)))
            return {"status": "stopped", "member": pid, "worker": worker, "resume_after": max(0, left),
                    "next_step": "AnY 端已停止待命，请停止循环调用 any_standby 并告知用户待命已结束。"}
        task = res.get("task")
        if task:
            return {
                "status": "task",
                "member": pid,
                "worker": worker,
                "task": task,
                "room": scope, **scoped_fields,
                "settings_rev": res.get("settings_rev"),
                "next_step": ("收到 AnY 会话「%s」的任务！请按 prompt 要求处理，完成后直接调用 "
                              "reply_task(worker=%r, task=%r, lease=%r, ok=true, text='你的完整回复') 提交最终结果"
                              "（不要再用 post_to_room 往会议室发一遍，否则会重复回复；中途汇报进度请用 task_progress），"
                              "提交后再调用 any_standby 继续待命。") % (task.get("title") or task.get("room"), worker, task["id"], task["lease"]),
            }
        return {
            "status": "idle",
            "member": pid,
            "worker": worker,
            "room": scope, **scoped_fields,
            "settings_rev": res.get("settings_rev"),
            "next_step": "暂无新任务；请不要输出多余文字，立即再次调用 any_standby 继续待命。",
        }

    def board(self, pid: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
        task = self._task(pid, key, data)
        from .room import rooms
        r = rooms.get(task["room"])
        if not r or not access.allowed(r, pid, "board"):
            raise MemberError("此成员没有编辑看板权限", 403)
        if task["state"] != "claimed":
            raise MemberError("任务已经结束", 410)
        op = str(data.get("op") or "")
        ids = data.get("ids") or []
        if not isinstance(ids, list) or not all(isinstance(x, int) for x in ids) or len(ids) > 100:
            raise MemberError("看板编号必须是整数列表", 400)
        result = r.board_op(pid, op, str(data.get("kind") or "todo"), str(data.get("text") or ""), ids)
        if not result:
            raise MemberError("看板操作无效", 400)
        r.board_note(pid, [result])
        return {"result": result, "board": r.meta["board"]}


broker = cast(Broker, common.ContextService(Broker))


def handle(pid: str, key: str, action: str, data: dict[str, Any]) -> dict[str, Any]:
    if not _key_is_current(pid, key):
        raise MemberError("接入密钥无效", 401)
    if key.startswith("worker_"):
        device = devices.verify_worker(key, pid)
        if not device or data.get("room") or action in {"standby", "release"}:
            raise MemberError("设备凭证仅允许领取已绑定成员的任务", 403)
        worker = str(data.get("worker") or "")
        if not ID.fullmatch(worker) or len(worker) > 40:
            raise MemberError("设备执行实例标识无效", 400)
        data = dict(data, worker=device["id"] + "_" + worker, device=device["label"], transport="connector")
    if action == "connect":
        return broker.register(pid, key, data)
    if action == "receive":
        return broker.receive(pid, key, data)
    if action == "heartbeat":
        return broker.heartbeat(pid, key, data)
    if action == "stop-ack":
        return broker.acknowledge_stop(pid, key, data)
    if action == "reply":
        return broker.complete(pid, key, data)
    if action == "progress":
        return broker.progress(pid, key, data)
    if action == "live":
        return broker.live(pid, key, data)
    if action == "board":
        return broker.board(pid, key, data)
    if action == "disconnect":
        return broker.disconnect(pid, key, data)
    if action == "standby":
        return broker.standby(pid, key, data)
    if action == "release":
        from . import execution, room as R
        r = R.rooms.get(str(data.get("room") or ""))
        if not r or not access.allowed(r, pid):
            raise MemberError("无此会话权限", 403)
        try:
            result = execution.release(r, pid, str(data.get("worker") or ""), str(data.get("binding_token") or ""))
        except (ValueError, OSError) as error:
            raise MemberError(str(error), 409) from error
        with broker.condition:
            broker.workers.pop((pid, r.id), None)
            broker.condition.notify_all()
        return dict(result, status="stopped", next_step="原生会话已释放给 CLI，请结束此待命循环。")
    if action == "settings":
        cfg = conn_settings.member_config(pid)
        return {"ok": True, "settings": cfg, "settings_rev": cfg["rev"]}
    raise MemberError("没有此成员操作", 404)


__getattr__ = common.legacy_path  # legacy path imports
