"""Read-only native-session adapters. Never invent a replacement conversation."""
import glob
import json
import os
import re
import threading
from typing import Any

from . import registry
from .common import get_logger

logger = get_logger(__name__)

SID = re.compile(r"^[a-zA-Z0-9_.:-]{1,120}$")
LOCK = threading.RLock()
PATHS: dict[tuple[str, str, str], str] = {}
OBSERVED: dict[str, tuple[tuple[int, int], dict[str, str]]] = {}

BRIDGE_ADAPTERS: dict[str, frozenset[str]] = {
    "claude": frozenset({"claude-mod", "desktop-bridge"}),
    "opencode": frozenset({"opencode-shared", "desktop-bridge"}),
    "codex": frozenset({"codex-desktop", "desktop-bridge"}),
}


def valid_sid(sid):
    raw = str(sid or "")
    return bool(SID.fullmatch(raw) and ".." not in raw and not raw.startswith("."))


def provider(pid):
    spec = registry.get(pid) or {}
    drv = spec.get("driver") or ""
    if drv in ("claude", "codex"):
        return drv
    if str(pid or "").lower() == "opencode" or str(spec.get("desktop_bridge") or "").lower() == "opencode":
        return "opencode"
    if (spec.get("desktop") or {}).get("adapter") == "opencode-shared":
        return "opencode"
    if drv in ("cli", "acp"):
        for item in spec.get("bin") or ():
            if os.path.splitext(os.path.basename(str(item)))[0].lower() == "opencode":
                return "opencode"
    return ""


def locate(pid, sid):
    if not valid_sid(sid):
        raise ValueError("原生会话 ID 格式不正确")
    from . import agents
    kind = provider(pid)
    if kind == "opencode":
        # OpenCode persists sessions inside SQLite/shared server rather than per-session JSONL files.
        return ""
    root = agents.CLAUDE_HOME if kind == "claude" else agents.CODEX_HOME
    cache_key = (kind, root, sid)
    with LOCK:
        cached = PATHS.get(cache_key)
    if cached and os.path.isfile(cached):
        return cached
    if kind == "claude":
        candidates = glob.glob(os.path.join(agents.CLAUDE_HOME, "projects", "*", sid + ".jsonl"))
    elif kind == "codex":
        candidates = []
        for name in ("sessions", "archived_sessions"):
            candidates += glob.glob(os.path.join(agents.CODEX_HOME, name, "**", "*" + sid + ".jsonl"), recursive=True)
    else:
        raise ValueError("此 Agent 尚无已验证的原生会话共享适配，只能使用当前执行端")
    for path in candidates:
        if os.path.isfile(path):
            with LOCK:
                if len(PATHS) > 512:
                    PATHS.clear()
                PATHS[cache_key] = path
            return path
    raise ValueError("本机未找到该原生会话；请在同一台设备、同一会话存储中打开，不能用另一条对话代替")


def tail(path):
    with open(path, "rb") as stream:
        size = stream.seek(0, 2)
        stream.seek(max(0, size - 2 * 1024 * 1024))
        lines = stream.read().decode("utf-8", "replace").splitlines()
    rows = []
    for line in lines:
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
        except ValueError:
            continue
    return rows


def _walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def prove(pid, sid, challenge, cwd):
    """A nonce in an actual native tool-call log proves which session called MCP."""
    path = locate(pid, sid)
    matched_cwd = False
    # Metadata is at the start even when a long conversation's tail no longer includes it.
    with open(path, "rb") as stream:
        first = stream.read(65536).decode("utf-8", "replace").splitlines()
    rows = tail(path)
    for line in first:
        try:
            rows.append(json.loads(line))
        except ValueError as error:
            logger.debug("Skipping malformed JSONL line in %s: %s", path, error)
    for root in rows:
        if not isinstance(root, dict):
            continue
        value = root.get("cwd")
        if root.get("type") in ("session_meta", "turn_context"):
            value = (root.get("payload") or {}).get("cwd")
        if isinstance(value, str) and os.path.normcase(os.path.realpath(value)) == os.path.normcase(os.path.realpath(cwd)):
            matched_cwd = True
    if not matched_cwd:
        raise ValueError("原生会话的工作目录与会议不一致，无法接管")
    for root in rows:
        if not isinstance(root, dict):
            continue
        calls = []
        payload = root.get("payload") or {}
        if root.get("type") == "response_item" and isinstance(payload, dict) and payload.get("type") in ("function_call", "custom_tool_call"):
            calls.append(payload)
        message = root.get("message") or {}
        if isinstance(message, dict) and message.get("role") == "assistant":
            calls += [item for item in message.get("content", []) if isinstance(item, dict) and item.get("type") == "tool_use"] if isinstance(message.get("content"), list) else []
        for item in calls:
            name = str(item.get("name") or "")
            args = item.get("input", item.get("arguments"))
            if name in ("exec", "functions.exec") and isinstance(args, str):
                # Codex's tool orchestration can log the JS invocation rather than a direct MCP item.
                pattern = r"[\"']?binding_challenge[\"']?\s*:\s*([\"'])" + re.escape(challenge) + r"\1"
                if re.search(r"(?:any_standby|cojam_standby)[^\w]{0,5}\(", args) and re.search(pattern, args):
                    return observed(pid, sid)
            if "any_standby" not in name and "cojam_standby" not in name:
                continue
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    continue
            if isinstance(args, dict) and args.get("binding_challenge") == challenge:
                return observed(pid, sid)
    raise ValueError("尚未在该原生会话的工具记录中确认接管凭证，请从指定原生会话调用待命工具后重试")


def prove_bridge(pid, sid, adapter, cwd=""):
    """Authenticate native-session binding for trusted desktop-bridge adapters
    (such as Claude Code Mod reading $.session.id or OpenCode Shared Server
    binding a verified sessionID), without requiring an LLM any_standby call."""
    if not valid_sid(sid):
        raise ValueError("原生会话 ID 格式不正确")
    kind = provider(pid)
    allowed = BRIDGE_ADAPTERS.get(kind, frozenset())
    if not kind or adapter not in allowed:
        raise ValueError("此桌面桥接适配器不支持该 Agent 的原生会话绑定")
    if kind in ("claude", "codex"):
        try:
            path = locate(pid, sid)
        except ValueError:
            path = ""
        if path and cwd:
            with open(path, "rb") as stream:
                first = stream.read(65536).decode("utf-8", "replace").splitlines()
            rows = tail(path)
            for line in first:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
            seen_cwds = []
            for root in rows:
                if not isinstance(root, dict):
                    continue
                val = root.get("cwd")
                if root.get("type") in ("session_meta", "turn_context"):
                    val = (root.get("payload") or {}).get("cwd")
                if isinstance(val, str) and val.strip():
                    seen_cwds.append(os.path.normcase(os.path.realpath(val)))
            if seen_cwds and os.path.normcase(os.path.realpath(cwd)) not in seen_cwds:
                raise ValueError("原生会话的工作目录与会议不一致，无法接管")
            return observed(pid, sid)
    return {"model": "", "effort": "", "source": "桌面桥接"}


def observed(pid, sid):
    if provider(pid) == "opencode" or not sid:
        return {"model": "", "effort": "", "source": "未回报"}
    try:
        path = locate(pid, sid)
        if not path:
            return {"model": "", "effort": "", "source": "未回报"}
        stat = os.stat(path)
        signature = (stat.st_mtime_ns, stat.st_size)
        with LOCK:
            cached = OBSERVED.get(path)
        if cached and cached[0] == signature:
            return dict(cached[1])
        rows = tail(path)
    except (ValueError, OSError):
        return {"model": "", "effort": "", "source": "未回报"}
    model = effort = ""
    ctx_used = ctx_win = 0
    for row in rows:
        if row.get("type") == "turn_context":
            item = row.get("payload") or {}
            model = item.get("model") or model
            effort = item.get("effort") or item.get("reasoning_effort") or effort
        if row.get("type") == "event_msg":
            payload = row.get("payload") or {}
            if isinstance(payload, dict) and payload.get("type") == "token_count":
                info = payload.get("info") or {}
                if isinstance(info, dict):
                    last_u = info.get("last_token_usage") or info.get("total_token_usage") or {}
                    if isinstance(last_u, dict) and last_u.get("total_tokens"):
                        ctx_used = int(last_u["total_tokens"])
                    if info.get("model_context_window"):
                        ctx_win = int(info["model_context_window"])
        message = row.get("message") or {}
        if isinstance(message, dict) and message.get("role") == "assistant":
            model = message.get("model") or model
            u = message.get("usage")
            if isinstance(u, dict) and not row.get("parent_tool_use_id"):
                n = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                      "cache_creation_input_tokens", "output_tokens"))
                if n > 0:
                    ctx_used = n
    result: dict[str, Any] = {"model": model, "effort": effort, "source": "原生会话记录" if model else "未回报"}
    if ctx_used:
        result["ctx_used"] = ctx_used
    if ctx_win:
        result["ctx_win"] = ctx_win
    with LOCK:
        if len(OBSERVED) > 512:
            OBSERVED.clear()
        OBSERVED[path] = (signature, result)
    return dict(result)
