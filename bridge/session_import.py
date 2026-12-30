"""Import native Harness sessions (Tier 1 / 2 / 3) into first-class AnY rooms.

Ownership & joint deletion rules:
- mode == "direct": binds the original native session ID into meta[f"{agent}_session"].
  Deleting the AnY room deletes the original native session together (when supported).
- mode == "fork": creates an independent native copy first and binds the forked session ID
  into meta[f"{agent}_session"]. The original session ID is stored ONLY in
  meta["imported_from"]["origin_session_id"] (excluded from meeting_sessions), so the original
  native session is never touched, while deleting the AnY room still deletes the forked copy.
- mode in ("paste", "mcp_push"): imports transcript/summary into a fresh AnY room without
  claiming or deleting any external native session.
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
from datetime import datetime
from typing import Any

from . import agents, common, harness_bridge, registry
from .common import MAX_ANN, NO_WINDOW, get_logger, now_str
from .room_history import scan
from .room_sqlite import read_metadata
from .room_store import meeting_sessions

logger = get_logger(__name__)

SID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$")
MAX_IMPORT_MESSAGES = 400
MAX_MSG_CHARS = 12000
CHECKPOINT_MSG_THRESHOLD = 24
CHECKPOINT_CHAR_THRESHOLD = 16000
CHECKPOINT_TAIL_KEEP = 16


def _is_opencode(ai_id: str, spec: dict[str, Any]) -> bool:
    bins = [str(b).lower() for b in (spec.get("bin") or ())]
    return ai_id == "opencode" or any(os.path.basename(b) in ("opencode", "opencode.exe", "opencode.cmd") for b in bins)


def _is_agy(ai_id: str, spec: dict[str, Any]) -> bool:
    bins = [str(b).lower() for b in (spec.get("bin") or ())]
    return ai_id == "antigravity" or any(os.path.basename(b) in ("agy", "agy.exe", "agy.cmd") for b in bins)


def capabilities_for(ai_id: str) -> dict[str, Any]:
    """Return honest session-import and lifecycle capabilities for a configured agent."""
    spec = registry.get(ai_id) or {}
    if not spec or spec.get("kind") == "user":
        return {
            "id": ai_id,
            "label": spec.get("label") or ai_id,
            "tier": 0,
            "list_sessions": False,
            "read_session": False,
            "fork_session": False,
            "delete_session": False,
            "bind_existing_session": False,
            "supports_direct": False,
            "supports_fork": False,
            "note": "仅支持 AI Agent 联系人",
        }
    drv = spec.get("driver") or ""
    label = spec.get("label") or ai_id
    if drv == "claude" or ai_id == "claude":
        return {
            "id": ai_id,
            "label": label,
            "tier": 1,
            "list_sessions": True,
            "read_session": True,
            "fork_session": True,
            "delete_session": True,
            "bind_existing_session": True,
            "supports_direct": True,
            "supports_fork": True,
            "note": "第一梯队完整原生支持：可浏览历史、直接迁移（随房间联删）或原生 Fork 复制（保留原会话、随房间删副本）。",
        }
    if drv == "codex" or ai_id == "codex":
        return {
            "id": ai_id,
            "label": label,
            "tier": 1,
            "list_sessions": True,
            "read_session": True,
            "fork_session": True,
            "delete_session": True,
            "bind_existing_session": True,
            "supports_direct": True,
            "supports_fork": True,
            "note": "第一梯队完整原生支持：通过 Codex 原生记录与 app-server 支持直接迁移、原生 Fork 与联删。",
        }
    if _is_opencode(ai_id, spec):
        return {
            "id": ai_id,
            "label": label,
            "tier": 1,
            "list_sessions": True,
            "read_session": True,
            "fork_session": True,
            "delete_session": True,
            "bind_existing_session": True,
            "supports_direct": True,
            "supports_fork": True,
            "note": "第一梯队原生 CLI 支持：支持会话列表、导出历史、--fork 复制与单条联删。",
        }
    if _is_agy(ai_id, spec):
        return {
            "id": ai_id,
            "label": label,
            "tier": 2,
            "list_sessions": True,
            "read_session": False,
            "fork_session": False,
            "delete_session": True,
            "bind_existing_session": True,
            "supports_direct": True,
            "supports_fork": False,
            "note": "第二梯队半原生支持：可列出、直接迁移绑定并支持联删（agy conversations clean）；暂不支持原生导出与复制分叉。",
        }
    if drv == "bridge":
        caps = spec.get("capabilities") or {}
        can_bind = bool(caps.get("bind_existing_session") or caps.get("resume_session"))
        can_fork = bool(caps.get("fork_session"))
        return {
            "id": ai_id,
            "label": label,
            "tier": 2,
            "list_sessions": bool(caps.get("list_sessions")),
            "read_session": bool(caps.get("read_session")),
            "fork_session": can_fork,
            "delete_session": bool(caps.get("delete_session")),
            "bind_existing_session": can_bind,
            "supports_direct": can_bind,
            "supports_fork": can_fork,
            "note": "通过 any-harness-bridge/1 声明的会话能力动态启用。",
        }
    if drv == "acp":
        return {
            "id": ai_id,
            "label": label,
            "tier": 2,
            "list_sessions": False,
            "read_session": False,
            "fork_session": False,
            "delete_session": False,
            "bind_existing_session": True,
            "supports_direct": True,
            "supports_fork": False,
            "note": "第二梯队 ACP 适配：支持手动输入原生 session_id 绑定续聊；删除房间时需在原端手动清理。",
        }
    if drv == "cli":
        sops = spec.get("session_ops") or {}
        args = spec.get("args") or {}
        resume_args = args.get("resume") if isinstance(args, dict) else None
        can_bind = isinstance(resume_args, list) and any("{session}" in str(x) for x in resume_args)
        can_list = isinstance(sops.get("list"), list) and bool(sops.get("list"))
        can_read = isinstance(sops.get("read"), list) and bool(sops.get("read"))
        can_fork = isinstance(sops.get("fork"), list) and bool(sops.get("fork"))
        can_del = isinstance(sops.get("delete"), list) and bool(sops.get("delete"))
        return {
            "id": ai_id,
            "label": label,
            "tier": 2,
            "list_sessions": can_list,
            "read_session": can_read,
            "fork_session": can_fork,
            "delete_session": can_del,
            "bind_existing_session": can_bind,
            "supports_direct": can_bind,
            "supports_fork": can_fork,
            "note": "第二梯队配置化 CLI：按预设 session_ops 能力启用，支持手动输入 session_id 绑定。" if can_bind else "该 CLI 无原生会话续接参数，建议使用粘贴记录导入。",
        }
    return {
        "id": ai_id,
        "label": label,
        "tier": 3,
        "list_sessions": False,
        "read_session": False,
        "fork_session": False,
        "delete_session": False,
        "bind_existing_session": False,
        "supports_direct": False,
        "supports_fork": False,
        "note": "第三梯队封闭/外部应用：请在原应用调用 MCP 工具 import_to_any 推入，或使用粘贴文本导入。",
    }


def list_providers() -> list[dict[str, Any]]:
    rows = []
    for ai_id in registry.enabled_ids():
        spec = registry.get(ai_id) or {}
        if spec.get("kind") == "user":
            continue
        rows.append(capabilities_for(ai_id))
    rows.sort(key=lambda item: (item["tier"] if item["tier"] > 0 else 99, item["id"]))
    return rows


def _bound_sessions_map() -> dict[tuple[str, str], str]:
    """Return {(agent_id, sid): room_id} across all active (non-trashed) AnY rooms."""
    bound: dict[tuple[str, str], str] = {}
    for row in scan(common.MEET_DIR):
        rid = row["id"]
        meta = read_metadata(os.path.join(common.MEET_DIR, rid)) or {}
        for ai, sids in meeting_sessions(meta).items():
            for sid in sids:
                bound[(ai, sid)] = rid
    return bound


def _extract_text_blocks(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btype = str(block.get("type") or "")
                if btype in ("text", "input_text", "output_text", ""):
                    t = block.get("text")
                    if isinstance(t, str) and t.strip():
                        parts.append(t)
        return "\n".join(parts).strip()
    return ""


def _clean_user_prompt(text: str) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    if s.startswith("<environment_context>") or s.startswith("<INSTRUCTIONS>") or s.startswith("<permissions instructions>"):
        return ""
    return s


def _codex_loaded_threads() -> set[str]:
    """Best-effort probe of currently loaded/locked Codex threads via app-server."""
    if not agents.agent_executable("codex"):
        return set()
    srv = agents.CodexServer()
    try:
        srv.start()
        res = srv.request("thread/loaded/list", {}, timeout=5)
        items = res.get("data") if isinstance(res, dict) else None
        if isinstance(items, list):
            return {str(x) for x in items if isinstance(x, str)}
    except Exception as exc:
        logger.debug("codex thread/loaded/list skipped: %s", exc)
    finally:
        srv.stop()
    return set()


def _parse_codex_jsonl(path: str, *, summary_only: bool = False) -> dict[str, Any]:
    sid = ""
    cwd = ""
    updated = ""
    title = ""
    messages: list[dict[str, str]] = []
    fallback_events: list[dict[str, str]] = []
    try:
        st = os.stat(path)
        updated = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        pass  # Expected: best-effort mtime read when file disappears or is inaccessible.
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line_idx, raw in enumerate(fh):
                if summary_only and line_idx > 120 and sid and cwd and title:
                    break
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                rtype = row.get("type")
                payload = row.get("payload") or {}
                if not isinstance(payload, dict):
                    continue
                if rtype == "session_meta":
                    sid = str(payload.get("id") or sid)
                    cwd = str(payload.get("cwd") or cwd)
                elif rtype == "turn_context":
                    cwd = str(payload.get("cwd") or cwd)
                elif rtype == "response_item" and payload.get("type") == "message":
                    role = str(payload.get("role") or "")
                    if role not in ("user", "assistant"):
                        continue
                    text = _extract_text_blocks(payload.get("content"))
                    if role == "user":
                        text = _clean_user_prompt(text)
                    if not text:
                        continue
                    if role == "user" and not title:
                        title = " ".join(text.split())[:60]
                    if not summary_only:
                        messages.append({"role": role, "text": text[:MAX_MSG_CHARS], "time": str(row.get("timestamp") or "")[:19]})
                elif rtype == "event_msg" and payload.get("type") in ("user_message", "agent_message"):
                    role = "user" if payload.get("type") == "user_message" else "assistant"
                    text = str(payload.get("message") or "").strip()
                    if role == "user":
                        text = _clean_user_prompt(text)
                    if not text:
                        continue
                    if role == "user" and not title:
                        title = " ".join(text.split())[:60]
                    if not summary_only:
                        fallback_events.append({"role": role, "text": text[:MAX_MSG_CHARS], "time": str(row.get("timestamp") or "")[:19]})
    except OSError as exc:
        logger.debug("Failed reading codex jsonl %s: %s", path, exc)
    if not sid:
        stem = os.path.splitext(os.path.basename(path))[0]
        m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", stem, re.I)
        sid = m.group(1) if m else stem
    final_msgs = messages or fallback_events
    return {
        "session_id": sid,
        "title": title or sid[:16],
        "workdir": cwd,
        "updated": updated,
        "messages": final_msgs[-MAX_IMPORT_MESSAGES:],
        "truncated": len(final_msgs) > MAX_IMPORT_MESSAGES,
    }


def _parse_claude_jsonl(path: str, *, summary_only: bool = False) -> dict[str, Any]:
    sid = os.path.splitext(os.path.basename(path))[0]
    cwd = ""
    title = ""
    updated = ""
    messages: list[dict[str, str]] = []
    try:
        st = os.stat(path)
        updated = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        pass  # Expected: best-effort mtime read when file disappears or is inaccessible.
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line_idx, raw in enumerate(fh):
                if summary_only and line_idx > 120 and cwd and title:
                    break
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                if row.get("isMeta") or row.get("isSidechain"):
                    continue
                if isinstance(row.get("cwd"), str) and row["cwd"]:
                    cwd = row["cwd"]
                if isinstance(row.get("sessionId"), str) and row["sessionId"]:
                    sid = row["sessionId"]
                if row.get("type") == "summary" and isinstance(row.get("summary"), str) and row["summary"].strip():
                    title = row["summary"].strip()[:60]
                    continue
                rtype = row.get("type")
                msg = row.get("message")
                if rtype not in ("user", "assistant") or not isinstance(msg, dict):
                    continue
                role = str(msg.get("role") or rtype)
                if role not in ("user", "assistant"):
                    continue
                text = _extract_text_blocks(msg.get("content"))
                if not text:
                    continue
                if role == "user" and not title:
                    title = " ".join(text.split())[:60]
                if not summary_only:
                    messages.append({"role": role, "text": text[:MAX_MSG_CHARS], "time": str(row.get("timestamp") or "")[:19]})
    except OSError as exc:
        logger.debug("Failed reading claude jsonl %s: %s", path, exc)
    return {
        "session_id": sid,
        "title": title or sid[:16],
        "workdir": cwd,
        "updated": updated,
        "messages": messages[-MAX_IMPORT_MESSAGES:],
        "truncated": len(messages) > MAX_IMPORT_MESSAGES,
    }


def _run_cli_cmd(exe: list[str], args: list[str], *, cwd: str | None = None, env_clean_ssh: bool = False, timeout: int = 30) -> tuple[int, str, str]:
    env = os.environ.copy()
    if env_clean_ssh:
        for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
            env.pop(k, None)
    res = subprocess.run(
        exe + args,
        cwd=cwd or None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        **NO_WINDOW,
    )
    return res.returncode, res.stdout or "", res.stderr or ""


def _resolve_exe(ai_id: str, spec: dict[str, Any]) -> list[str] | None:
    exe = agents.agent_executable(ai_id)
    if exe:
        return exe
    for b in spec.get("bin") or ():
        found = agents.resolve_cmd(b)
        if found:
            return found
    return None


def _list_opencode_sessions(ai_id: str, spec: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    exe = _resolve_exe(ai_id, spec)
    if not exe:
        return []
    try:
        rc, out, _ = _run_cli_cmd(exe, ["session", "list", "--format", "json"], timeout=20)
    except Exception:
        return []
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return []
    rows = data if isinstance(data, list) else (data.get("sessions") if isinstance(data, dict) else [])
    if not isinstance(rows, list):
        return []
    result = []
    for item in rows[:limit]:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or item.get("sessionID") or "").strip()
        if not sid:
            continue
        result.append({
            "session_id": sid,
            "title": str(item.get("title") or sid[:16])[:60],
            "workdir": str(item.get("directory") or item.get("cwd") or ""),
            "updated": str(item.get("updated") or item.get("time", {}).get("updated") or "")[:19],
        })
    return result


def _list_agy_sessions(ai_id: str, spec: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    exe = _resolve_exe(ai_id, spec)
    if not exe:
        return []
    try:
        rc, out, _ = _run_cli_cmd(exe, ["conversations", "list"], env_clean_ssh=True, timeout=20)
    except Exception:
        return []
    if rc != 0 or not out.strip():
        return []
    sessions = []
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.search(r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", s, re.I)
        if not m:
            continue
        sid = m.group(1)
        rest = (s[:m.start()] + " " + s[m.end():]).strip(" -|:\t")
        sessions.append({
            "session_id": sid,
            "title": (rest[:60] if rest else sid[:16]),
            "workdir": "",
            "updated": "",
        })
        if len(sessions) >= limit:
            break
    return sessions


def list_sessions(ai_id: str, *, workdir: str = "", limit: int = 40, probe_locks: bool = False) -> dict[str, Any]:
    """Enumerate importable native sessions for the given Harness agent."""
    caps = capabilities_for(ai_id)
    spec = registry.get(ai_id) or {}
    if not spec:
        raise ValueError(f"未找到 Agent：{ai_id}")
    drv = spec.get("driver") or ""
    limit = max(1, min(100, int(limit or 40)))
    bound_map = _bound_sessions_map()
    sessions: list[dict[str, Any]] = []
    wd_norm = os.path.normcase(os.path.realpath(workdir)) if workdir and os.path.isdir(workdir) else ""

    if drv == "codex" or ai_id == "codex":
        loaded_locks = _codex_loaded_threads() if probe_locks else set()
        files = []
        for sub in ("sessions", "archived_sessions"):
            files.extend(glob.glob(os.path.join(agents.CODEX_HOME, sub, "**", "*.jsonl"), recursive=True))
        files.sort(key=lambda p: os.path.getmtime(p) if os.path.isfile(p) else 0, reverse=True)
        for path in files:
            info = _parse_codex_jsonl(path, summary_only=True)
            sid = info["session_id"]
            if not sid:
                continue
            if wd_norm and info["workdir"] and os.path.normcase(os.path.realpath(info["workdir"])) != wd_norm:
                continue
            sessions.append({
                "session_id": sid,
                "title": info["title"],
                "workdir": info["workdir"],
                "updated": info["updated"],
                "active_lock": sid in loaded_locks,
                "already_bound_room": bound_map.get((ai_id, sid), ""),
            })
            if len(sessions) >= limit:
                break
    elif drv == "claude" or ai_id == "claude":
        files = glob.glob(os.path.join(agents.CLAUDE_HOME, "projects", "*", "*.jsonl"))
        files.sort(key=lambda p: os.path.getmtime(p) if os.path.isfile(p) else 0, reverse=True)
        for path in files:
            info = _parse_claude_jsonl(path, summary_only=True)
            sid = info["session_id"]
            if not sid:
                continue
            if wd_norm and info["workdir"] and os.path.normcase(os.path.realpath(info["workdir"])) != wd_norm:
                continue
            sessions.append({
                "session_id": sid,
                "title": info["title"],
                "workdir": info["workdir"],
                "updated": info["updated"],
                "active_lock": False,
                "already_bound_room": bound_map.get((ai_id, sid), ""),
            })
            if len(sessions) >= limit:
                break
    elif _is_opencode(ai_id, spec):
        for item in _list_opencode_sessions(ai_id, spec, limit):
            sid = item["session_id"]
            if wd_norm and item["workdir"] and os.path.normcase(os.path.realpath(item["workdir"])) != wd_norm:
                continue
            item["active_lock"] = False
            item["already_bound_room"] = bound_map.get((ai_id, sid), "")
            sessions.append(item)
    elif _is_agy(ai_id, spec):
        for item in _list_agy_sessions(ai_id, spec, limit):
            sid = item["session_id"]
            item["active_lock"] = False
            item["already_bound_room"] = bound_map.get((ai_id, sid), "")
            sessions.append(item)
    elif drv == "bridge" and caps["list_sessions"]:
        client = harness_bridge.client_from_spec(spec)
        for item in harness_bridge.list_sessions(client, workdir=workdir, limit=limit):
            sid = str(item.get("session_id") or item.get("id") or "").strip()
            if not sid:
                continue
            sessions.append({
                "session_id": sid,
                "title": str(item.get("title") or sid[:16])[:60],
                "workdir": str(item.get("workdir") or item.get("cwd") or ""),
                "updated": str(item.get("updated") or "")[:19],
                "active_lock": bool(item.get("active_lock")),
                "already_bound_room": bound_map.get((ai_id, sid), ""),
            })
    return {"agent": ai_id, "capabilities": caps, "sessions": sessions}


def _find_codex_jsonl(sid: str) -> str:
    for sub in ("sessions", "archived_sessions"):
        hits = glob.glob(os.path.join(agents.CODEX_HOME, sub, "**", f"*{sid}.jsonl"), recursive=True)
        for p in hits:
            if os.path.isfile(p):
                return p
    return ""


def _find_claude_jsonl(sid: str) -> str:
    hits = glob.glob(os.path.join(agents.CLAUDE_HOME, "projects", "*", f"{sid}.jsonl"))
    for p in hits:
        if os.path.isfile(p):
            return p
    return ""


def _read_opencode_session(ai_id: str, spec: dict[str, Any], sid: str) -> dict[str, Any]:
    exe = _resolve_exe(ai_id, spec)
    if not exe:
        raise ValueError("找不到 opencode 命令")
    rc, out, err = _run_cli_cmd(exe, ["session", "export", sid], timeout=30)
    if rc != 0 or not out.strip():
        raise ValueError(f"无法导出 OpenCode 会话：{err.strip() or f'退出码 {rc}'}")
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise ValueError("OpenCode 导出内容不是有效 JSON") from exc
    info_raw = data.get("info") if isinstance(data, dict) else {}
    info = info_raw if isinstance(info_raw, dict) else {}
    raw_messages = data.get("messages") if isinstance(data, dict) else []
    messages = []
    for row in raw_messages if isinstance(raw_messages, list) else []:
        if not isinstance(row, dict):
            continue
        raw_rinfo = row.get("info")
        rinfo = raw_rinfo if isinstance(raw_rinfo, dict) else {}
        role = str(rinfo.get("role") or row.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        parts = row.get("parts") or row.get("content")
        text = _extract_text_blocks(parts)
        if text:
            messages.append({"role": role, "text": text[:MAX_MSG_CHARS], "time": ""})
    return {
        "session_id": sid,
        "title": str(info.get("title") or sid[:16])[:60],
        "workdir": str(info.get("directory") or info.get("cwd") or ""),
        "messages": messages[-MAX_IMPORT_MESSAGES:],
        "truncated": len(messages) > MAX_IMPORT_MESSAGES,
        "active_lock": False,
        "needs_summary_handshake": False,
    }


def read_session(ai_id: str, session_id: str, *, probe_locks: bool = True) -> dict[str, Any]:
    """Read native session metadata and conversation messages for preview or import."""
    sid = str(session_id or "").strip()
    if not SID_RE.fullmatch(sid):
        raise ValueError("原生会话 ID 格式不正确")
    spec = registry.get(ai_id) or {}
    if not spec:
        raise ValueError(f"未找到 Agent：{ai_id}")
    caps = capabilities_for(ai_id)
    drv = spec.get("driver") or ""

    if drv == "codex" or ai_id == "codex":
        path = _find_codex_jsonl(sid)
        if not path:
            raise ValueError(f"本机未找到 Codex 会话：{sid}")
        parsed = _parse_codex_jsonl(path, summary_only=False)
        parsed["active_lock"] = sid in (_codex_loaded_threads() if probe_locks else set())
        parsed["needs_summary_handshake"] = False
        return parsed
    if drv == "claude" or ai_id == "claude":
        path = _find_claude_jsonl(sid)
        if not path:
            raise ValueError(f"本机未找到 Claude 会话：{sid}")
        parsed = _parse_claude_jsonl(path, summary_only=False)
        parsed["active_lock"] = False
        parsed["needs_summary_handshake"] = False
        return parsed
    if _is_opencode(ai_id, spec):
        return _read_opencode_session(ai_id, spec, sid)
    if drv == "bridge" and caps["read_session"]:
        client = harness_bridge.client_from_spec(spec)
        raw = harness_bridge.read_session(client, session_id=sid)
        msgs = []
        for item in raw.get("messages") or []:
            if isinstance(item, dict) and item.get("role") in ("user", "assistant") and str(item.get("text") or "").strip():
                msgs.append({"role": item["role"], "text": str(item["text"])[:MAX_MSG_CHARS], "time": str(item.get("time") or "")[:19]})
        return {
            "session_id": sid,
            "title": str(raw.get("title") or sid[:16])[:60],
            "workdir": str(raw.get("workdir") or raw.get("cwd") or ""),
            "messages": msgs[-MAX_IMPORT_MESSAGES:],
            "truncated": len(msgs) > MAX_IMPORT_MESSAGES,
            "active_lock": bool(raw.get("active_lock")),
            "needs_summary_handshake": False,
        }
    return {
        "session_id": sid,
        "title": f"{spec.get('label') or ai_id} · {sid[:12]}",
        "workdir": "",
        "messages": [],
        "truncated": False,
        "active_lock": False,
        "needs_summary_handshake": True,
    }


def fork_session(ai_id: str, session_id: str, workdir: str) -> str:
    """Create an independent native fork/copy of `session_id` and return the new session ID."""
    sid = str(session_id or "").strip()
    if not SID_RE.fullmatch(sid):
        raise ValueError("原生会话 ID 格式不正确")
    spec = registry.get(ai_id) or {}
    caps = capabilities_for(ai_id)
    if not caps["supports_fork"]:
        raise ValueError(f"{spec.get('label') or ai_id} 暂不支持原生复制/分叉，请使用「直接迁移」或「粘贴/MCP 导入」")
    drv = spec.get("driver") or ""

    if drv == "codex" or ai_id == "codex":
        srv = agents.CodexServer()
        try:
            srv.start()
            res = srv.request("thread/fork", {"threadId": sid}, timeout=60)
            thread = res.get("thread") if isinstance(res, dict) else None
            new_sid = str((thread or {}).get("id") or res.get("threadId") or "").strip() if isinstance(res, dict) else ""
        except Exception as exc:
            raise ValueError(f"Codex 原生复制会话失败：{exc}") from exc
        finally:
            srv.stop()
        if not new_sid or new_sid == sid:
            raise ValueError("Codex thread/fork 未返回独立的新会话 ID")
        return new_sid

    if drv == "claude" or ai_id == "claude":
        exe = _resolve_exe(ai_id, spec)
        if not exe:
            raise ValueError("找不到 claude 命令，无法执行原生复制")
        rc, out, err = _run_cli_cmd(
            exe,
            ["-p", "--resume", sid, "--fork-session", "--output-format", "json", "Reply OK to confirm forked session."],
            cwd=workdir if workdir and os.path.isdir(workdir) else None,
            timeout=90,
        )
        new_sid = ""
        for line in reversed(out.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict) and isinstance(obj.get("session_id"), str) and obj["session_id"]:
                    new_sid = obj["session_id"]
                    break
            except ValueError:
                continue
        if rc != 0 or not new_sid or new_sid == sid:
            raise ValueError(f"Claude 原生复制会话失败：{err.strip() or out.strip()[:200] or f'退出码 {rc}'}")
        return new_sid

    if _is_opencode(ai_id, spec):
        exe = _resolve_exe(ai_id, spec)
        if not exe:
            raise ValueError("找不到 opencode 命令，无法执行原生复制")
        rc, out, err = _run_cli_cmd(
            exe,
            ["run", "--session", sid, "--fork", "--format", "json", "Reply OK to confirm forked session."],
            cwd=workdir if workdir and os.path.isdir(workdir) else None,
            timeout=90,
        )
        new_sid = ""
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict) and isinstance(obj.get("sessionID"), str) and obj["sessionID"]:
                    new_sid = obj["sessionID"]
                    break
            except ValueError:
                continue
        if rc != 0 or not new_sid or new_sid == sid:
            raise ValueError(f"OpenCode 原生复制会话失败：{err.strip() or out.strip()[:200] or f'退出码 {rc}'}")
        return new_sid

    if drv == "bridge":
        client = harness_bridge.client_from_spec(spec)
        return harness_bridge.fork_session(client, session_id=sid)

    raise ValueError(f"{spec.get('label') or ai_id} 暂不支持原生复制/分叉")


def _build_import_summary(title: str, agent_label: str, messages: list[dict[str, str]], extra_summary: str = "") -> str:
    parts = [f"本会话导入自 {agent_label} 的历史对话「{title}」（共 {len(messages)} 条消息）。"]
    if extra_summary.strip():
        parts.append(extra_summary.strip())
    if messages:
        head = messages[:3]
        tail = messages[-6:] if len(messages) > 6 else []
        lines = []
        for m in head:
            snippet = " ".join(m["text"].split())[:220]
            lines.append(f"- [{m['role']}] {snippet}")
        if tail and len(messages) > 9:
            lines.append(f"- …（中间省略 {len(messages) - 9} 条历史）…")
        for m in tail:
            if m in head:
                continue
            snippet = " ".join(m["text"].split())[:240]
            lines.append(f"- [{m['role']}] {snippet}")
        parts.append("历史要点摘录：\n" + "\n".join(lines))
    return "\n\n".join(parts)[:6000]


def _parse_pasted_transcript(raw_text: str) -> list[dict[str, str]]:
    text = (raw_text or "").strip()
    if not text:
        return []
    # Try JSON array first
    if text.startswith("["):
        try:
            arr = json.loads(text)
            if isinstance(arr, list):
                out = []
                for item in arr[:MAX_IMPORT_MESSAGES]:
                    if isinstance(item, dict) and str(item.get("text") or item.get("content") or "").strip():
                        role = "user" if str(item.get("role") or "").lower() in ("user", "human", "你") else "assistant"
                        out.append({"role": role, "text": str(item.get("text") or item.get("content"))[:MAX_MSG_CHARS], "time": ""})
                if out:
                    return out
        except ValueError:
            pass  # Expected: non-JSON manual paste falls through to plain-text fallback.
    # Fallback: single imported context block
    return [{"role": "user", "text": text[:MAX_MSG_CHARS], "time": ""}]


def _attach_import_checkpoint_if_needed(room: Any, title: str, agent_label: str, messages: list[dict[str, str]], extra_summary: str = "") -> None:
    total_chars = sum(len(m.get("text") or "") for m in messages)
    if len(messages) > CHECKPOINT_MSG_THRESHOLD or total_chars > CHECKPOINT_CHAR_THRESHOLD:
        summary = _build_import_summary(title, agent_label, messages, extra_summary=extra_summary)
        upto = max(0, len(room.messages) - CHECKPOINT_TAIL_KEEP)
        room.meta["import_checkpoint"] = {
            "summary": summary,
            "upto": upto,
            "time": now_str(),
        }


def import_native_session(data: dict[str, Any]) -> Any:
    """Import a native Harness session (direct or fork) or pasted transcript into a new AnY room."""
    from . import room as R

    mode = str(data.get("mode") or "direct").strip().lower()
    if mode not in ("direct", "fork", "paste"):
        raise ValueError("导入模式仅支持 direct（直接迁移）、fork（复制导入）或 paste（文本导入）")

    agent_id = str(data.get("agent") or "").strip()
    session_id = str(data.get("session_id") or "").strip()
    enabled = registry.enabled_ids()

    if mode in ("direct", "fork"):
        if not agent_id or agent_id not in enabled:
            raise ValueError("请选择已启用的来源 Agent")
        if not SID_RE.fullmatch(session_id):
            raise ValueError("请填写有效的原生会话 ID")
        caps = capabilities_for(agent_id)
        if mode == "direct" and not caps["supports_direct"]:
            raise ValueError(f"{caps['label']} 不支持直接绑定已有原生会话")
        if mode == "fork" and not caps["supports_fork"]:
            raise ValueError(f"{caps['label']} 暂不支持原生复制导入，请改用「直接迁移」或「文本导入」")
        if mode == "direct":
            existing_room = _bound_sessions_map().get((agent_id, session_id))
            if existing_room:
                raise ValueError(f"该原生会话已绑定到 AnY 会话（{existing_room}）；如需另开独立会话，请改用「复制导入」")
        parsed = read_session(agent_id, session_id, probe_locks=(mode == "direct"))
        if mode == "direct" and parsed.get("active_lock") and not data.get("force_locked"):
            raise ValueError("该会话当前正被原 Harness 桌面/终端窗口占用；请先关闭原窗口后再直接迁移，或改用「复制导入」")
    else:
        pasted = str(data.get("pasted_text") or "").strip()
        if not pasted:
            raise ValueError("请粘贴要导入的对话记录")
        if len(pasted.encode("utf-8")) > 512 * 1024:
            raise ValueError("粘贴内容过大（上限 512 KB）")
        parsed = {
            "session_id": "",
            "title": str(data.get("title") or "导入会话").strip()[:60] or "导入会话",
            "workdir": "",
            "messages": _parse_pasted_transcript(pasted),
            "truncated": False,
            "active_lock": False,
            "needs_summary_handshake": False,
        }

    wd = str(data.get("workdir") or "").strip().strip('"') or parsed.get("workdir") or common.default_workspace_dir()
    wd = os.path.normpath(os.path.expandvars(os.path.expanduser(wd)))
    if not os.path.isabs(wd) or not os.path.isdir(wd):
        wd = common.default_workspace_dir()

    bound_sid = ""
    if mode == "fork":
        bound_sid = fork_session(agent_id, session_id, wd)
    elif mode == "direct":
        bound_sid = session_id

    raw_participants = data.get("participants")
    if isinstance(raw_participants, list) and raw_participants:
        participants = [str(p) for p in raw_participants if isinstance(p, str) and p in enabled]
        participants = list(dict.fromkeys(participants))
    else:
        participants = list(registry.default_participants())
    if agent_id and agent_id in enabled and agent_id not in participants:
        participants.insert(0, agent_id)
    if not participants:
        participants = registry.default_participants()

    title = str(data.get("title") or "").strip() or parsed.get("title") or (f"导入 · {agent_id}" if agent_id else "导入会话")
    title = title[:60]
    room_mode = str(data.get("room_mode") or "discuss")
    if room_mode not in ("discuss", "work"):
        room_mode = "discuss"
    project = str(data.get("project") or "")

    room = R.rooms.create(
        title,
        ann="",
        wd=wd,
        project=project,
        participants=participants,
        standalone=not bool(project),
        mode=room_mode,
    )
    agent_label = (registry.get(agent_id) or {}).get("label") or agent_id or "外部会话"
    msgs = parsed.get("messages") or []
    with room.lock:
        for item in msgs:
            speaker = "你" if item["role"] == "user" else (agent_id or "系统")
            room.add_message(speaker, item["text"], origin="imported")
        if mode in ("direct", "fork") and agent_id and bound_sid:
            room.meta[f"{agent_id}_session"] = bound_sid
            room.meta.setdefault("last_seen", {})[agent_id] = len(room.messages) - 1
            room.meta.setdefault("instruction_seen", {}).pop(agent_id, None)
            caps = capabilities_for(agent_id)
            joint_del = bool(caps.get("delete_session"))
            room.meta["imported_from"] = {
                "agent": agent_id,
                "mode": mode,
                "origin_session_id": session_id,
                "bound_session_id": bound_sid,
                "imported_at": now_str(),
                "joint_delete": joint_del,
            }
            if mode == "direct":
                del_note = "删除本 AnY 会话时将一并删除该原生会话。" if joint_del else "该 Harness 暂无自动删接口，删除房间时需手动清理原端。"
                room.system_note(f"已直接迁移 {agent_label} 原生会话（{bound_sid}）。两端一会话同步已就绪；{del_note}")
            else:
                del_note = "原会话完全不受影响；删除本 AnY 会话时将一并删除此副本会话。" if joint_del else "原会话不受影响。"
                room.system_note(f"已复制导入 {agent_label} 会话（新副本：{bound_sid}）。{del_note}")
            if parsed.get("needs_summary_handshake"):
                room.system_note(f"提示：{agent_label} 暂不支持原生导出历史；可直接 @{agent_id} 继续聊，邀请其他成员前可先让 @{agent_id} 用一句话总结前情。")
        else:
            room.meta["imported_from"] = {
                "agent": agent_id,
                "mode": "paste",
                "origin_session_id": "",
                "bound_session_id": "",
                "imported_at": now_str(),
                "joint_delete": False,
            }
            room.system_note("已通过粘贴记录导入对话历史，可继续邀请任意 Harness 协作或发起论道。")
        _attach_import_checkpoint_if_needed(room, title, agent_label, msgs)
        room.save_meta()
    return room


def import_from_mcp_push(pid: str, args: dict[str, Any]) -> dict[str, Any]:
    """Tier 3 closed desktop Harness push import via MCP tool `import_to_any`."""
    from . import room as R

    title = str(args.get("title") or "").strip()[:60] or f"来自 {pid} 的导入会话"
    summary = str(args.get("summary") or "").strip()
    if len(summary.encode("utf-8")) > MAX_ANN:
        raise ValueError("summary 长度不能超过 16 KB")
    wd = str(args.get("workdir") or "").strip().strip('"') or common.default_workspace_dir()
    wd = os.path.normpath(os.path.expandvars(os.path.expanduser(wd)))
    if not os.path.isabs(wd) or not os.path.isdir(wd):
        wd = common.default_workspace_dir()

    enabled = registry.enabled_ids()
    raw_participants = args.get("participants")
    if isinstance(raw_participants, list) and raw_participants:
        participants = list(dict.fromkeys(str(p) for p in raw_participants if isinstance(p, str) and p in enabled))
    else:
        participants = list(registry.default_participants())
    if pid in enabled and pid not in participants:
        participants.insert(0, pid)
    if not participants:
        participants = registry.default_participants()

    raw_msgs = args.get("messages") or []
    msgs: list[dict[str, str]] = []
    if isinstance(raw_msgs, list):
        for item in raw_msgs[:MAX_IMPORT_MESSAGES]:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                role = "user" if str(item.get("role") or "").lower() in ("user", "human", "你") else "assistant"
                msgs.append({"role": role, "text": str(item["text"])[:MAX_MSG_CHARS], "time": ""})
    if not summary and not msgs:
        raise ValueError("请至少提供 summary 或 messages")

    room = R.rooms.create(title, ann=summary[:MAX_ANN] if summary else "", wd=wd, participants=participants, standalone=True, mode="discuss")
    label = (registry.get(pid) or {}).get("label") or pid
    with room.lock:
        if summary:
            room.add_message("系统", f"【来自 {label} 的会话导入摘要】\n\n{summary}", origin="imported")
        for item in msgs:
            speaker = "你" if item["role"] == "user" else (pid if pid in room.ais else "系统")
            room.add_message(speaker, item["text"], origin="imported")
        room.meta["imported_from"] = {
            "agent": pid,
            "mode": "mcp_push",
            "origin_session_id": "",
            "bound_session_id": "",
            "imported_at": now_str(),
            "joint_delete": False,
        }
        _attach_import_checkpoint_if_needed(room, title, label, msgs, extra_summary=summary)
        room.save_meta()
    return {"room_id": room.id, "title": room.title(), "workdir": room.workdir(), "messages": len(msgs)}
