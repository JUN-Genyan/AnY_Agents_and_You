"""Per-conversation channel binding ownership and authenticated native-session handoff.

会议里的执行端选择落到 channel id（见 bridge/channels.py）。存储行沿用旧 endpoint
字段（取值只会是 cli/desktop，与 channel id 重合）；对外的绑定视图由 _compose 组合：
channel 是主身份，endpoint 是派生兼容视图，native_session 并入同一条绑定。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import secrets
import threading
import time
from typing import Any

from . import channels, pal, registry

LOCK = threading.RLock()
HANDOFF_SECONDS = 300

# 组合进绑定视图但不进存储的计算键；写回 meta 前必须剥掉，免得存储行混入派生值。
COMPUTED = ("channel", "native_session")


def _compose(room: Any, pid: str, row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    channel = channels.resolve(pid, out.get("endpoint"))
    out["channel"] = channel
    out["endpoint"] = channels.compat_endpoint(channel)
    meta = getattr(room, "meta", None) or {}
    out["native_session"] = str(meta.get(pid + "_session") or "")
    return out


def _stored(row: dict[str, Any]) -> dict[str, Any]:
    return {key: copy.deepcopy(value) for key, value in row.items() if key not in COMPUTED}


def binding(room: Any, pid: str) -> dict[str, Any]:
    row = getattr(room, "meta", {}).get("execution", {}).get(pid)
    if not row:
        return _compose(room, pid, {"phase": "ready", "version": 0, "worker": ""})
    # Expiry restores the previous owner, never changes endpoints by availability.
    if row.get("phase") != "ready" and row.get("expires", 0) <= time.time():
        with room.lock:
            previous: dict[str, Any] = copy.deepcopy(row["previous"])
            previous["version"] = row["version"] + 1
            room.meta["execution"][pid] = previous
            room.save_meta()
            return _compose(room, pid, previous)
    return _compose(room, pid, row)


def version(room: Any, pid: str) -> int:
    return int(binding(room, pid)["version"])


def local(room: Any, pid: str) -> bool:
    row = binding(room, pid)
    return bool(row["phase"] == "ready" and row["endpoint"] == "cli")


def remote(room: Any, pid: str) -> bool:
    return binding(room, pid)["endpoint"] in ("desktop", "member")


def describe(room: Any, pid: str) -> dict[str, Any]:
    from . import devices, members, native_session
    row = binding(room, pid)
    result: dict[str, Any] = {key: row.get(key) for key in ("endpoint", "channel", "phase", "version", "worker", "target", "expires")}
    result["native_session"] = row["native_session"]
    result["handoff_supported"] = bool(native_session.provider(pid))
    if row["endpoint"] == "cli":
        identity = devices.logical_agent(pid)
        result.update({key: identity[key] for key in ("owner_id", "device_id", "agent_id", "retired")},
                      instance_id=identity["agent_id"] + "/" + identity["device_id"])
    elif row["endpoint"] == "member" and (device := devices.worker_binding(pid)):
        result.update(device_id=device["id"], instance_id=device["id"] + "/" + pid)
    if row["channel"] == channels.DESKTOP:
        status = members.broker.status(pid, room.id)
        adapter = status.get("adapter") or row.get("adapter") or ""
        online_label = {
            "claude-mod": "桌面 · Claude Mod 在线",
            "opencode-shared": "桌面 · OpenCode 共享服务在线",
            "desktop-bridge": "桌面 · 桥接在线",
        }.get(adapter, "桌面 · 待命在线")
        result.update(
            online=status["automatic"],
            adapter=adapter,
            listener_state=status.get("listener_state", ""),
            roundtrip=bool(status.get("roundtrip")),
            label=online_label if status["automatic"] else "桌面 · 离线",
        )
        result["observed"] = native_session.observed(pid, result["native_session"])
    else:
        result["label"] = channels.label(row["channel"])
    if row["phase"] != "ready":
        result["label"] = "等待桌面接管" if row.get("target") == "desktop" else "等待桌面释放"
    return result


def authorize(room: Any, pid: str, worker: str = "", token: str = "", lifecycle: bool = False) -> bool:
    row = binding(room, pid)
    if row["endpoint"] in ("member", "http") and row["phase"] == "ready":
        return True  # Legacy external principals keep their existing permissions.
    valid_phase = row["phase"] == "ready" or (lifecycle and (row.get("target") == "cli" or row["phase"] == "registering"))
    if row["endpoint"] != "desktop" or not valid_phase or not token or row.get("worker") != worker:
        return False
    matched = secrets.compare_digest(row.get("token_digest", "!"), hashlib.sha256(token.encode()).hexdigest())
    if matched and not lifecycle:
        from . import members
        return bool(members.broker.status(pid, room.id)["automatic"])
    return matched


def _check_unique(room: Any, pid: str, sid: str) -> None:
    if not sid:
        return
    from . import room as R, native_session
    kind = native_session.provider(pid)
    from .room_sqlite import read_metadata
    # Include unloaded rooms without loading their message histories or taking other room locks.
    metas: dict[str, dict[str, Any]] = {r.id: r.meta for r in R.rooms.all()}
    if os.path.isdir(R.MEET_DIR):
        for name in os.listdir(R.MEET_DIR):
            directory = os.path.join(R.MEET_DIR, name)
            if name not in metas and not os.path.islink(directory):
                try:
                    saved = read_metadata(directory)
                    if isinstance(saved, dict):
                        metas[name] = saved
                except (OSError, ValueError):
                    continue
    for rid, meta in metas.items():
        if any(sid in slot.get("sessions", {}).values() for slot in meta.get("branch_slots", {}).values()):
            raise ValueError("此会话已绑定其他任务分支")
        for other in meta.get("participants", []):
            if (rid, other) != (room.id, pid) and native_session.provider(other) == kind and meta.get(other + "_session") == sid:
                raise ValueError("该原生会话已绑定其他会议或联系人，不能重复接管")


def prepare(room: Any, pid: str, endpoint: str, expected: int) -> dict[str, Any]:
    from . import access, acp, agents, members, native_session
    if not native_session.provider(pid):
        raise ValueError("此 Agent 尚无已验证的原生会话共享适配")
    with LOCK, room.lock:
        if room.meta.get("branch_id"):
            raise ValueError("请切回主线再切换执行端")
        if pid not in room.ais or not access.allowed(room, pid):
            raise ValueError("此 Agent 不在当前会话或没有读取权限")
        row = binding(room, pid)
        if row["version"] != expected:
            raise ValueError("执行端已变更，请刷新后重试")
        if room.busy_for(pid) or room.meta["handed_off"].get(pid):
            raise ValueError("此 Agent 正在运行、排队、压缩或已交给终端，请结束后再切换")
        with members.broker.condition:
            if any(task["room"] == room.id and task["member"] == pid and task["state"] in ("queued", "claimed")
                   for task in members.broker.tasks.values()):
                raise ValueError("此原生会话仍有待处理任务，不能切换")
        if endpoint not in ("cli", "desktop"):
            raise ValueError("执行端只能选择 CLI 或桌面")
        if row["phase"] != "ready":
            raise ValueError("已有接管正在进行，请先取消或完成")
        if endpoint == row["endpoint"]:
            return {"execution": describe(room, pid)}
        if endpoint == "cli" and not agents.agent_executable(pid):
            raise ValueError("找不到配置的 CLI，请先修正程序位置")
        if endpoint == "desktop":
            if room._recall_requires_rebuild(pid):
                raise ValueError("请先在会议里 @ 此 Agent，用撤回后的会议记录新建会话")
            from . import connections
            if not connections.status(pid).get("has_key"):
                raise ValueError("请先在 Agent 设置中应用桌面 MCP 配置，再接管会话")
        sid = room.meta.get(pid + "_session") or ""
        if sid:
            native_session.locate(pid, sid)
            _check_unique(room, pid, sid)
        selected_model, selected_effort = room.own_models(pid)
        if endpoint == "desktop" and (selected_model or selected_effort):
            raise ValueError("此桌面接入没有模型写入接口，请先明确恢复会议模型默认值，再接管；不会静默丢弃当前选择")
        previous = _stored(row)
        pending: dict[str, Any] = dict(previous, phase="preparing" if endpoint == "desktop" else "releasing", target=endpoint,
                                       version=row["version"] + 1, previous=copy.deepcopy(previous), expires=time.time() + HANDOFF_SECONDS)
        challenge = secrets.token_urlsafe(24) if endpoint == "desktop" else ""
        if challenge:
            pending["challenge_digest"] = hashlib.sha256(challenge.encode()).hexdigest()
        room.meta.setdefault("execution", {})[pid] = pending
        try:
            room.save_meta()
        except OSError:
            room.meta["execution"][pid] = previous
            raise
        if endpoint == "desktop":
            agents.stop_codex(room)
            acp.stop(room, pid)
        elif not members.broker.status(pid, room.id)["automatic"]:
            return _finish_cli(room, pid, pending)
        result: dict[str, Any] = {"execution": describe(room, pid)}
        if challenge:
            args = {"room": room.id, "native_session": sid or "当前原生会话 ID", "binding_challenge": challenge}
            kind = native_session.provider(pid)
            result["instruction"] = "在同一条原生会话中调用 ai-bridge 的 any_standby，参数：" + json.dumps(args, ensure_ascii=False)
            result["desktop_adapters"] = (
                ["claude-mod", "mcp-standby"] if kind == "claude"
                else ["opencode-shared", "mcp-standby"] if kind == "opencode"
                else ["mcp-standby"]
            )
            if kind == "claude":
                result["mod_command"] = f"/any-bind {room.id} {challenge}"
            elif kind == "opencode":
                sid_part = f" --session {sid}" if sid else ""
                result["opencode_command"] = f"any desktop opencode --agent {pid} --room {room.id} --challenge {challenge}{sid_part}"
            command = agents.agent_executable(pid)
            if kind == "claude" and sid and command:
                command += list(((registry.get(pid) or {}).get("args") or {}).get("base") or []) + ["--desktop", "--resume", sid]
                result["native_command"] = pal.shell_join(command)
            else:
                result["native_command"] = ""
        return result


def cancel(room: Any, pid: str, expected: int) -> dict[str, Any]:
    with LOCK, room.lock:
        row = binding(room, pid)
        if row["version"] != expected or row["phase"] == "ready":
            raise ValueError("接管已变更或已完成，请刷新")
        previous: dict[str, Any] = copy.deepcopy(row["previous"])
        previous["version"] = row["version"] + 1
        room.meta["execution"][pid] = previous
        try:
            room.save_meta()
        except OSError:
            room.meta["execution"][pid] = _stored(row)
            raise
        return {"execution": describe(room, pid)}


def claim(
    room: Any,
    pid: str,
    worker: str,
    sid: str,
    challenge: str = "",
    token: str = "",
    *,
    transport: str = "standby",
    adapter: str = "",
) -> dict[str, Any]:
    from . import native_session
    with LOCK, room.lock:
        row = binding(room, pid)
        if authorize(room, pid, worker, token, lifecycle=True):
            if sid != room.meta.get(pid + "_session"):
                raise ValueError("待命端不能改变原生会话")
            return {"binding_token": token, "binding_version": row["version"]}
        if row["phase"] != "preparing" or row.get("target") != "desktop" or not challenge:
            raise ValueError("请先在会议室选择桌面接管，此端不能自行抢占会话")
        if not secrets.compare_digest(row.get("challenge_digest", "!"), hashlib.sha256(challenge.encode()).hexdigest()):
            raise ValueError("接管凭证不正确或已失效")
        if room._recall_requires_rebuild(pid):
            raise ValueError("会话内容已撤回，请取消接管并在会议里 @ 此 Agent 新建会话")
        original = room.meta.get(pid + "_session")
        if original and original != sid:
            raise ValueError("必须续接同一原生会话，不能新开或替换")
        _check_unique(room, pid, sid)
        if transport == "desktop_bridge":
            native_session.prove_bridge(pid, sid, adapter or "desktop-bridge", room.workdir())
        else:
            native_session.prove(pid, sid, challenge, room.workdir())
        endpoint_token = secrets.token_urlsafe(32)
        updated: dict[str, Any] = {"endpoint": "desktop", "phase": "registering", "target": "desktop", "worker": worker,
                                   "version": row["version"] + 1, "previous": row["previous"], "expires": row["expires"],
                                   "token_digest": hashlib.sha256(endpoint_token.encode()).hexdigest()}
        if adapter:
            updated["adapter"] = str(adapter)[:40]
        room.meta["execution"][pid] = updated
        room.meta[pid + "_session"] = sid
        try:
            room.save_meta()
        except OSError:
            room.meta["execution"][pid] = _stored(row)
            if original is None:
                room.meta.pop(pid + "_session", None)
            else:
                room.meta[pid + "_session"] = original
            raise
        return {"binding_token": endpoint_token, "binding_version": updated["version"]}


def activate(room: Any, pid: str, worker: str, token: str) -> int:
    """Publish readiness only after the scoped worker exists; no dispatch gap during registration."""
    with LOCK, room.lock:
        row = binding(room, pid)
        if not authorize(room, pid, worker, token, lifecycle=True):
            raise ValueError("执行端凭证已失效")
        if row["phase"] == "registering":
            if room._recall_requires_rebuild(pid):
                raise ValueError("会话内容已撤回，请取消接管并在会议里 @ 此 Agent 新建会话")
            updated: dict[str, Any] = {key: row[key] for key in ("endpoint", "worker", "token_digest", "adapter") if key in row}
            updated.update(phase="ready", version=row["version"] + 1)
            room.meta["execution"][pid] = updated
            try:
                room.save_meta()
            except OSError:
                room.meta["execution"][pid] = _stored(row)
                raise
            row = updated
        return int(row["version"])


def _finish_cli(room: Any, pid: str, row: dict[str, Any]) -> dict[str, Any]:
    from . import agents
    if not agents.agent_executable(pid):
        raise ValueError("找不到配置的 CLI，请先修正程序位置")
    room.meta["execution"][pid] = {"endpoint": "cli", "phase": "ready", "worker": "", "version": row["version"] + 1}
    try:
        room.save_meta()
    except OSError:
        room.meta["execution"][pid] = _stored(row)
        raise
    return {"execution": describe(room, pid)}


def release(room: Any, pid: str, worker: str, token: str) -> dict[str, Any]:
    with LOCK, room.lock:
        row = binding(room, pid)
        if row.get("target") != "cli" or not authorize(room, pid, worker, token, lifecycle=True):
            raise ValueError("没有此原生会话的释放权限或请求已失效")
        if room.busy_for(pid):
            raise ValueError("此 Agent 仍有任务，不能释放")
        return _finish_cli(room, pid, row)
