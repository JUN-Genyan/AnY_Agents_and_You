"""Editable contact preferences. Only the owner-facing form exposes these values."""
import copy
import hashlib
import json
import os
import re
import threading
from typing import Any

from . import registry
from .common import read_json, write_json

LOCK = threading.RLock()
ARG_KEYS = ("base", "new", "resume", "read", "work", "model", "effort", "acp")
PERMISSIONS = {"read": True, "post": True, "trigger": True, "board": False, "files": False, "work": False}
EDITABLE = {"label", "bin", "args", "prompt", "context", "models", "efforts", "model_efforts",
            "context_window", "model_context_windows",
            "default", "desktop", "default_join", "default_permissions", "endpoint"}


def _path():
    return os.path.join(registry.LOG_DIR, "agent_settings.json")


def patches():
    data = read_json(_path(), {})
    return data if isinstance(data, dict) else {}


def overlay(raw, saved):
    """Apply preferences last, including to built-ins, without changing identity or driver."""
    result = dict(raw)
    patch = saved.get(raw.get("id"), {})
    if isinstance(patch, dict):
        result.update({key: copy.deepcopy(value) for key, value in patch.items() if key in EDITABLE})
        result["settings_fields"] = sorted(key for key in patch if key in EDITABLE)
    return result


def _revision(spec):
    values = {key: spec.get(key) for key in EDITABLE}
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


_drafts: dict[tuple[str, str], dict[str, Any]] = {}


def stage_desktop(pid, item, host_id):
    """Opening setup is a preview. Publish a contact only after explicit save/install."""
    desktop = {"host": host_id}
    if os.path.isabs(item.get("desktop_path") or ""):
        desktop["path"] = item["desktop_path"]
    with LOCK:
        _drafts[registry.LOG_DIR, pid] = {
            "id": pid, "label": item["label"], "driver": "external",
            "enabled": True, "desktop": desktop, "default_join": False,
        }


def _spec(pid):
    current = registry.get(pid)
    draft = _drafts.get((registry.LOG_DIR, pid))
    if not current and draft:
        return registry._norm(overlay(draft, patches()))
    return current


def _commit_draft(pid):
    draft = _drafts.get((registry.LOG_DIR, pid))
    if draft and not registry.get(pid):
        ok, error = registry.save_agent(draft)
        if not ok:
            raise ValueError(error)
    _drafts.pop((registry.LOG_DIR, pid), None)


def view(pid, *, host_override: str = "", mcp_path_override: str = ""):
    from . import connections, discovery, install, model_catalog
    spec = _spec(pid)
    if not spec or spec["kind"] == "user":
        raise ValueError("Agent 不存在")
    values = {key: copy.deepcopy(spec.get(key)) for key in EDITABLE}
    desktop = values["desktop"] or {}
    entry: dict[str, Any] = next((row for row in discovery.load_catalog() if row["id"] == pid), {})
    # Old separate desktop presets are distinct contacts, but can use the same host format.
    host_id = host_override or desktop.get("host", (entry.get("mcp_desktop") or entry.get("mcp") or {}).get("id", ""))
    if not host_id and pid.endswith("_desktop"):
        host_id = pid[:-8]
    host = next((row for row in install.HOSTS if row["id"] == host_id), {})
    desktop = dict(desktop, host=host_id, mcp_path=mcp_path_override if mcp_path_override else desktop.get("mcp_path", host.get("path", "")))
    if "path" not in desktop:
        candidates = (entry.get("desktop") or {}).get("detect", []) or spec.get("detect", [])
        desktop["path"] = next((os.path.expandvars(os.path.expanduser(p)) for p in candidates
                                if os.path.exists(os.path.expandvars(os.path.expanduser(p)))), "")
    values["desktop"] = desktop
    mcp_path = os.path.expandvars(os.path.expanduser(desktop["mcp_path"] or host.get("path", "")))
    entry_info = install.inspect_entry(dict(host, path=mcp_path), pid) if host else {
        "exists": False, "valid": False, "issue": "", "reason": "", "custom_adapter": False, "mtime": None,
    }
    connection = connections.status(pid) if registry.get(pid) else {
        "state": "unconfigured", "label": "尚未配置连接", "has_key": False,
    }
    capabilities = model_catalog.capabilities(None, pid)
    resolved = model_catalog.resolve_effective(None, pid, capabilities)
    host_rows = []
    for h in install.HOSTS:
        hp = os.path.expandvars(os.path.expanduser(h.get("path", "")))
        hm = os.path.getmtime(hp) if hp and os.path.isfile(hp) else None
        host_rows.append({"id": h["id"], "label": h["label"], "kind": h["kind"], "path": h.get("path", ""), "mtime": hm})
    return {"id": pid, "driver": spec["driver"], "builtin": spec["builtin"], "enabled": spec["enabled"],
            "cli_available": bool(spec.get("cli_available")),
            "desktop_entry": bool(entry_info["exists"]),
            "desktop_entry_valid": bool(entry_info["valid"]),
            "desktop_entry_issue": entry_info["issue"],
            "desktop_entry_reason": entry_info["reason"],
            "desktop_entry_custom": bool(entry_info["custom_adapter"]),
            "desktop_mcp_mtime": entry_info["mtime"],
            "revision": _revision(spec), "values": values, "capabilities": capabilities,
            "program_default": {"model": resolved["default_model"], "effort": resolved["default_effort"]},
            "connection": connection,
            "hosts": host_rows}


def _strings(value, label, limit=100):
    if not isinstance(value, list) or len(value) > limit or any(not isinstance(v, str) or len(v) > 2000 or "\x00" in v for v in value):
        raise ValueError(label + "格式不正确")
    return list(value)


def _parse_context_window_value(value: Any, label: str = "上下文窗口") -> int | None:
    if value is None or value == "" or value == 0:
        return None
    if isinstance(value, bool):
        raise ValueError(label + "格式不正确")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        s = value.strip().lower().replace(",", "").replace("_", "")
        if not s or s == "0":
            return None
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([km])?", s)
        if not m:
            raise ValueError(label + "请填写正整数，例如 200000 或 1M")
        num = float(m.group(1))
        unit = m.group(2)
        if unit == "m":
            n = int(round(num * 1_000_000))
        elif unit == "k":
            n = int(round(num * 1_000))
        else:
            n = int(round(num))
    else:
        raise ValueError(label + "格式不正确")
    if n < 1024 or n > 100_000_000:
        raise ValueError(label + "需在 1024 到 100,000,000 tokens 之间")
    return n


def validate(changes):
    if not isinstance(changes, dict) or set(changes) - EDITABLE:
        raise ValueError("包含不可修改的 Agent 字段")
    out = copy.deepcopy(changes)
    for key in ("label", "endpoint"):
        if key in out and (not isinstance(out[key], str) or "\x00" in out[key] or len(out[key]) > (40 if key == "label" else 2000)):
            raise ValueError("名称或服务地址格式不正确")
    if "label" in out and not out["label"].strip():
        raise ValueError("请填写 Agent 名称")
    if "endpoint" in out and out["endpoint"]:
        from urllib.parse import urlsplit
        url = urlsplit(out["endpoint"])
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.fragment:
            raise ValueError("请填写有效的 HTTP / HTTPS 服务地址")
    for key in ("bin", "models", "efforts", "default"):
        if key in out:
            out[key] = _strings(out[key], key)
    if "default" in out and len(out["default"]) != 2:
        raise ValueError("默认设置需要模型与 effort")
    for key in ("models", "efforts", "default"):
        if key in out and any(v and not re.fullmatch(r"[A-Za-z0-9][\w.\-:/\[\]]{0,79}", v) for v in out[key]):
            raise ValueError("模型或 effort ID 格式不正确")
    if "args" in out:
        if not isinstance(out["args"], dict) or set(out["args"]) - set(ARG_KEYS):
            raise ValueError("启动参数格式不正确")
        out["args"] = {key: _strings(value, "启动参数") for key, value in out["args"].items()}
    if "model_efforts" in out:
        if not isinstance(out["model_efforts"], dict) or len(out["model_efforts"]) > 100:
            raise ValueError("模型思考强度格式不正确")
        out["model_efforts"] = {key: _strings(value, "思考强度") for key, value in out["model_efforts"].items()}
        if any(not re.fullmatch(r"[A-Za-z0-9][\w.\-:/\[\]]{0,79}", key) for key in out["model_efforts"]):
            raise ValueError("模型 ID 格式不正确")
        if any(not re.fullmatch(r"[A-Za-z0-9_\-]{1,20}", level)
               for levels in out["model_efforts"].values() for level in levels):
            raise ValueError("effort ID 格式不正确")
    if "context_window" in out:
        out["context_window"] = _parse_context_window_value(out["context_window"], "默认上下文窗口")
    if "model_context_windows" in out:
        raw_cw = out["model_context_windows"]
        if not isinstance(raw_cw, dict) or len(raw_cw) > 100:
            raise ValueError("模型上下文窗口格式不正确")
        cleaned_cw: dict[str, int] = {}
        for key, val in raw_cw.items():
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][\w.\-:/\[\]]{0,79}", key):
                raise ValueError("模型 ID 格式不正确")
            parsed = _parse_context_window_value(val, "模型上下文窗口")
            if parsed is not None:
                cleaned_cw[key] = parsed
        out["model_context_windows"] = cleaned_cw
    for key, allowed in (("prompt", ("arg", "stdin")), ("context", ("delta", "full"))):
        if key in out and out[key] not in allowed:
            raise ValueError("提示词或上下文传递方式不正确")
    if "default_join" in out and out["default_join"] is not None and not isinstance(out["default_join"], bool):
        raise ValueError("默认加入设置不正确")
    if "default_permissions" in out:
        perms = out["default_permissions"]
        if not isinstance(perms, dict) or set(perms) - set(PERMISSIONS) or any(not isinstance(v, bool) for v in perms.values()):
            raise ValueError("默认权限格式不正确")
        out["default_permissions"] = dict(PERMISSIONS, **perms)
    if "desktop" in out:
        desktop = out["desktop"]
        if not isinstance(desktop, dict) or set(desktop) - {"path", "host", "mcp_path"}:
            raise ValueError("桌面设置格式不正确")
        if any(not isinstance(v, str) or len(v) > 2000 or "\x00" in v for v in desktop.values()):
            raise ValueError("桌面程序路径格式不正确")
        from . import install
        if desktop.get("host") and desktop["host"] not in {h["id"] for h in install.HOSTS}:
            raise ValueError("请选择受支持的桌面软件")
        for field in ("path", "mcp_path"):
            path = desktop.get(field)
            if path and not os.path.isabs(os.path.expandvars(os.path.expanduser(path))):
                raise ValueError("桌面程序和 MCP 保存位置需要完整路径")
    return out


def save(pid, changes, revision):
    with LOCK:
        with registry._locker():
            registry.load()
            spec = _spec(pid)
            if not spec or spec["kind"] == "user":
                raise ValueError("Agent 不存在")
            if revision != _revision(spec):
                raise ValueError("配置已在其他窗口更新，请重新打开设置")
            patch = validate(changes)
            saved = patches()
            previous = saved.get(pid, {})
            merged = dict(previous, **patch)
            candidate = registry._norm(overlay(spec, {pid: merged}))
            model, effort = candidate["default"]
            choices = candidate["model_efforts"].get(model)
            if choices is None and "efforts" not in patch:
                from . import model_catalog
                choices = model_catalog.capabilities(None, pid).get("efforts_by_model", {}).get(model)
            if choices is None:
                choices = candidate["efforts"]
            if pid == "codex" and model not in candidate["model_efforts"]:
                from . import agents
                choices = dict(agents.codex_catalog()).get(model, choices)
            if effort and any(key in patch for key in ("default", "efforts", "model_efforts")) and effort not in choices:
                raise ValueError("默认 effort 不在此模型的可选范围内")
            _commit_draft(pid)
            saved[pid] = merged
            write_json(_path(), saved)
            registry.load()
        return view(pid)


def prepare_desktop(pid, revision):
    """Create a separate invited member. Never retarget the existing CLI's rooms or key."""
    config = view(pid)
    with LOCK, registry._locker():
        registry.load()
        source = registry.get(pid)
        if not source or source.get("driver") not in ("cli", "acp", "codex", "claude") or _revision(source) != revision or config["revision"] != revision:
            raise ValueError("请重新打开本机 Agent 设置")
        desktop = config["values"]["desktop"]
        labels = {"antigravity": "Antigravity", "cursor": "Cursor"}
        if pid not in labels or desktop.get("host") != pid:
            raise ValueError("请检查桌面软件是否与本机 Agent 匹配")
        target = pid + "_desktop"
        current = registry.get(target)
        if current:
            if (current.get("kind") == "user" or current.get("driver") != "external"
                    or (current.get("desktop") or {}).get("host") != pid):
                raise ValueError("桌面成员 ID 已被占用，请先检查联系人")
            if current.get("user") and not current.get("enabled"):
                raise ValueError("桌面成员已停用，请先检查联系人")
            # The shipped desktop preset has no installation-specific paths.
            # Carry them over only on first setup, never replace user settings.
            if (not current.get("user") and target not in patches()
                    and (desktop.get("path") or desktop.get("mcp_path"))):
                save(target, {"desktop": desktop, "default_join": False}, _revision(current))
            return target
        if (target in registry._hidden_ids() or target in patches()
                or os.path.exists(os.path.join(registry.LOG_DIR, "agents.d", target + ".json"))):
            raise ValueError("已有同名桌面成员配置，请先恢复或检查原联系人")
        ok, error = registry.save_agent({"id": target, "driver": "external", "label": labels[pid] + " 桌面",
                                         "desktop": desktop, "enabled": True, "default_join": False})
        if not ok:
            raise ValueError(error)
        return target


def install_mcp(pid, replace_key, revision, *, desktop_override=None):
    """Stage a host write before replacing the contact credential.
    Accepts optional unsaved desktop_override so preview-then-install never leaves a half-created contact on failure.
    """
    import secrets
    from . import access, install, members
    with LOCK:
        config = view(pid)
        if config["revision"] != revision:
            raise ValueError("配置已更新，请重新打开设置")
        desktop = dict(config["values"]["desktop"] or {})
        override_patch = None
        if isinstance(desktop_override, dict):
            cleaned = validate({"desktop": {k: str(v or "") for k, v in desktop_override.items() if k in ("path", "host", "mcp_path")}})
            desktop.update(cleaned["desktop"])
            if desktop != config["values"]["desktop"]:
                override_patch = cleaned["desktop"]
        host = next((dict(h) for h in install.HOSTS if h["id"] == desktop.get("host")), None)
        if not host:
            raise ValueError("请先选择桌面软件并保存设置")
        listener = members.broker.status(pid)
        if listener.get("automatic") or listener.get("executing"):
            raise ValueError("请先停止此 Agent 的待命或成员连接，再应用 MCP 配置")
        if desktop.get("path"):
            host["detect"] = [os.path.expandvars(os.path.expanduser(desktop["path"]))] + host.get("detect", [])
        if desktop.get("mcp_path"):
            host["path"] = os.path.expandvars(os.path.expanduser(desktop["mcp_path"]))
        entry_info = install.inspect_entry(host, pid)
        if entry_info["exists"] and not replace_key:
            raise ValueError("配置中已有 ai-bridge，请确认备份并替换原连接")
        if config["connection"].get("has_key") and not replace_key:
            raise ValueError("应用 MCP 需要更换已有接入密钥，请先确认")
        if not install.present(host):
            raise ValueError("未找到桌面程序，请检查程序位置")
        path = str(host.get("path") or "")
        original = b""
        existed = bool(path) and os.path.isfile(path)
        if existed:
            with open(path, "rb") as stream:
                original = stream.read()
        token = secrets.token_urlsafe(32)
        # Credential resets and incoming authentication cannot race with this commit.
        with registry._locker(), access.LOCK:
            current = _spec(pid)
            if not current or _revision(current) != revision:
                raise ValueError("配置已更新，请重新打开设置")
            key_path = os.path.join(registry.LOG_DIR, "contact_keys.json")
            keys = read_json(key_path, {}) or {}
            if keys.get(pid) and not replace_key:
                raise ValueError("接入密钥已更新，请重新打开设置并确认")
            if not replace_key and install.entry_exists(host):
                raise ValueError("配置中已有 ai-bridge，请确认备份并替换原连接")
            try:
                ok, message = install.INSTALLERS[host["kind"]](dict(host, token=token, replace_key=replace_key))
                if not ok:
                    raise ValueError(message)
                updated = dict(keys, **{pid: hashlib.sha256(token.encode()).hexdigest()})
                write_json(key_path, updated)
                try:
                    _commit_draft(pid)
                    if override_patch is not None:
                        saved = patches()
                        prev = saved.get(pid, {})
                        saved[pid] = dict(prev, desktop=dict(desktop))
                        write_json(_path(), saved)
                        registry.load()
                except Exception:
                    write_json(key_path, keys)
                    raise
            except Exception:
                if path and existed:
                    with open(path, "rb") as stream:
                        changed = stream.read() != original
                    if changed:
                        with open(path, "wb") as stream:
                            stream.write(original)
                elif path and os.path.isfile(path):
                    os.remove(path)
                raise
        if host["id"] == "cursor":
            if config["driver"] != "external":
                return message + "。本机联系人仍由 CLI 执行。桌面接听请配置独立桌面成员。"
            return message + "。刷新 Cursor 的 MCP 后，在目标对话中调用 any_desktop 尝试接听面板。无面板时调用 any_standby。"
        if host["id"] == "antigravity":
            if config["driver"] == "external":
                return message + "。刷新 MCP 后，在 Antigravity App 会话侧栏打开「AnY 自动接听」，保持加载即可。"
            return message + "。本机联系人由 CLI 接收 @，无需待命命令。要由桌面回复，请配置独立桌面成员。"
        return message + "。请重启桌面软件，并在要接入的会话中开启 /any_standby。"
