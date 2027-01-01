# -*- coding: utf-8 -*-
"""本机 Agent 自动发现与一键连接。

启动 AnY 时（桌面客户端与同机浏览器共用同一个后台）扫描这台设备上的所有 Agent：
1. 命令行 / ACP 程序（PATH、npm 全局目录、WinGet、Scoop、各软件自带 CLI 目录）
2. 桌面软件（常见安装路径 + Windows 卸载注册表 DisplayName）
3. 已有的 MCP 配置文件

按三层连接策略归并：
- level="direct"：找到可执行程序，AnY 直接启动并驱动（优先 ACP / 内置驱动，其次无头 CLI）
- level="mcp"：只找到桌面软件，一键写入 MCP 配置 + 生成联系人密钥，再由待命模式（any_standby）接单
- level="unsupported"：既无 CLI/ACP，又不支持 MCP
"""
import glob
import json
import os
import re
import secrets
import threading
import time
from typing import Any

from . import adapters, common, connections, install, registry
from .common import read_json, write_json

logger = common.get_logger(__name__)

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG_DIR = os.path.join(HERE, "catalog")
PRESET_DIR = os.path.join(HERE, "presets")

_lock = threading.RLock()
_state: dict[str, Any] = {"scanning": False, "last_scan": 0.0, "items": []}
SCAN_TTL = 60.0   # 60 秒内重复打开「接入」不重复扫盘；手动 scan=1 立即重扫


def _seen_path():
    return os.path.join(common.LOG_DIR, "discovery_seen.json")


def _cache_path():
    return os.path.join(common.LOG_DIR, "discovery.json")


def seen_ids():
    raw = read_json(_seen_path(), [])
    return set(str(x) for x in raw if isinstance(x, str)) if isinstance(raw, list) else set()


def dismiss(pid):
    with _lock:
        s = seen_ids()
        if pid == "all":
            for item in _state["items"]:
                if item.get("present"):
                    s.add(item["id"])
        elif pid:
            s.add(str(pid))
        os.makedirs(common.LOG_DIR, exist_ok=True)
        write_json(_seen_path(), sorted(s))
        for item in _state["items"]:
            item["dismissed"] = item["id"] in s
    return status()


def load_catalog() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not os.path.isdir(CATALOG_DIR):
        return entries
    for path in sorted(glob.glob(os.path.join(CATALOG_DIR, "*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        rows = data.get("agents") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for row in rows or []:
            if isinstance(row, dict) and row.get("id"):
                entries.append(row)
    return entries


def _uninstall_names():
    """Windows 卸载注册表里的软件名（小写）；和 install.present() 用同一份数据。"""
    return set(common.installed_app_names())


def _is_cursor_agent_wrapper(path):
    if not path or not os.path.isfile(path):
        return False
    sibling = os.path.join(os.path.dirname(path), "cursor-agent.ps1")
    if os.path.isfile(sibling):
        return True
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head = handle.read(1024).lower()
        return "cursor-agent" in head
    except OSError:
        return False


def _find_cli(cli_cfg, pid=None):
    if not isinstance(cli_cfg, dict):
        return None
    extra = cli_cfg.get("paths") or []
    for p in extra:
        exp = os.path.expandvars(os.path.expanduser(str(p)))
        if os.path.isfile(exp):
            return exp
    for b in cli_cfg.get("bin") or []:
        got = common.find_executable(b, extra_paths=extra)
        if got:
            return got
    if pid == "cursor":
        agent_cmd = common.find_executable("agent", extra_paths=extra)
        if agent_cmd and _is_cursor_agent_wrapper(agent_cmd):
            return agent_cmd
    return None


def _find_desktop(desktop_cfg, installed_names):
    if not isinstance(desktop_cfg, dict):
        return None
    for p in desktop_cfg.get("detect") or []:
        exp = os.path.expandvars(os.path.expanduser(str(p)))
        if os.path.exists(exp):
            return exp
    for shortcut in desktop_cfg.get("shortcuts") or []:
        target = registry._shortcut_present_path(shortcut)
        if target:
            return target
    if common.app_installed(desktop_cfg.get("uninstall"), installed_names):
        return "已安装（系统应用列表）"
    return None


def _host_for(entry, has_cli, has_desktop):
    mcp_cfg = entry.get("mcp") if isinstance(entry.get("mcp"), dict) else None
    mcp_desk = entry.get("mcp_desktop") if isinstance(entry.get("mcp_desktop"), dict) else None
    if has_desktop and mcp_desk:
        return mcp_desk.get("id")
    if mcp_cfg:
        return mcp_cfg.get("id")
    if mcp_desk:
        return mcp_desk.get("id")
    return None


def _claude_mod_installed():
    """Passive filesystem check for an installed AnY Claude Code mod (no binary execution)."""
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".claude", "plugins", "any-bridge", "hooks", "register.js"),
        os.path.join(home, ".claude", "plugins", "cache", "any-bridge", "hooks", "register.js"),
    ]
    return any(os.path.isfile(path) for path in candidates)


def _cli_candidate_state(via, spec, conn):
    """cli/acp 族候选的状态：只看真实验证证据，程序存在本身不算就绪。"""
    if spec and spec.get("enabled") and spec.get("driver") == via:
        state = (conn or {}).get("state")
        if state == "ready":
            return adapters.READY
        if state == "failed":
            return adapters.FAILED
        return adapters.CONFIGURED
    return adapters.INSTALLABLE


def _inspect_entry(entry, installed_names, specs, conn_cat, host_map, dismissed):
    pid = entry["id"]
    spec = specs.get(pid)
    cli_cfg = entry.get("cli") if isinstance(entry.get("cli"), dict) else None
    acp_cfg = entry.get("acp") if isinstance(entry.get("acp"), dict) else None
    cli_exe = _find_cli(cli_cfg, pid=pid)
    acp_exe = _find_cli({"bin": acp_cfg.get("bin"), "paths": (cli_cfg or {}).get("paths")}) if acp_cfg else None
    desktop_loc = _find_desktop(entry.get("desktop"), installed_names)
    if pid == "cursor" and not cli_exe and desktop_loc and os.path.isabs(desktop_loc):
        desk_dir = os.path.dirname(desktop_loc)
        for cand in ("cursor-agent.cmd", "cursor-agent.exe", "agent.cmd"):
            cand_path = os.path.join(desk_dir, cand)
            if os.path.isfile(cand_path):
                cli_exe = cand_path
                break
    if spec and "bin" in spec.get("settings_fields", []) and spec.get("driver") in ("cli", "acp", "claude", "codex"):
        configured = registry.exe_of(spec)
        cli_exe = configured[0] if configured else None
        acp_exe = cli_exe if spec["driver"] == "acp" else None
    desktop = (spec or {}).get("desktop") or {}
    if desktop.get("path"):
        desktop_loc = _find_desktop({"detect": [desktop["path"]]}, installed_names)
    host_id = desktop.get("host") or _host_for(entry, bool(cli_exe or acp_exe), bool(desktop_loc))
    has_direct = bool(cli_exe or acp_exe)
    has_desktop = bool(desktop_loc)
    present = has_direct or has_desktop

    conn = conn_cat.get(pid) or {}
    desktop_pid = pid
    if pid == "cursor" and host_id == pid and (spec or {}).get("driver") == "cli":
        candidate = specs.get("cursor_desktop") or {}
        if candidate.get("driver") == "external" and (candidate.get("desktop") or {}).get("host") == pid:
            desktop_pid = "cursor_desktop"
    desktop_spec = specs.get(desktop_pid) or {}
    desktop_conn = conn_cat.get(desktop_pid) or {}
    desktop = desktop_spec.get("desktop") or desktop
    host = dict(host_map[host_id]) if host_map.get(host_id, {}).get("kind") else None
    if host and desktop.get("mcp_path"):
        host["path"] = os.path.expandvars(os.path.expanduser(desktop["mcp_path"]))
    entry_info = install.inspect_entry(host, desktop_pid) if host else {
        "exists": False, "valid": False, "issue": "", "reason": "", "custom_adapter": False, "mtime": None,
    }
    mcp_installed = bool(entry_info["valid"]) if host else bool(host_map.get(host_id, {}).get("installed"))
    member_status = {}

    # ---- 候选适配器（主模型）；level/via/options 只是它的兼容视图 ----
    standby_live = False
    member_live = False
    standby_roundtrip = False
    bridge_live = False
    bridge_adapter = ""
    bridge_roundtrip = False
    if (host_id or pid in ("claude", "opencode")) and (has_desktop or has_direct or mcp_installed):
        from . import members
        member_status = members.broker.status(desktop_pid)
        # mcp-standby 候选的就绪只看 standby 传输自己的心跳；
        # desktop_bridge 候选的就绪只看 desktop_bridge 传输自己的心跳；
        # connector 传输的心跳证明的是成员连接端那条路，不能借给待命候选。
        member_live = bool(desktop_spec.get("enabled") and member_status["automatic"])
        standby_live = bool(member_live and member_status.get("standby"))
        standby_roundtrip = bool(standby_live and member_status.get("roundtrip"))
        bridge_live = bool(member_status.get("automatic") and member_status.get("desktop_bridge"))
        bridge_adapter = str(member_status.get("adapter") or "") if bridge_live else ""
        bridge_roundtrip = bool(bridge_live and member_status.get("roundtrip"))

    cands = []
    cli_drv = (cli_cfg or {}).get("driver")
    if cli_drv in ("claude", "codex") and cli_exe:
        aid = adapters.CLAUDE_CLI if cli_drv == "claude" else adapters.CODEX_CLI
        cands.append(adapters.candidate(aid, _cli_candidate_state(cli_drv, spec, conn)))
    else:
        if acp_exe:
            cands.append(adapters.candidate(adapters.GENERIC_ACP, _cli_candidate_state("acp", spec, conn)))
        if cli_exe:
            preset = _preset_spec((cli_cfg or {}).get("preset")) if (cli_cfg or {}).get("preset") else None
            args = (preset or {}).get("args") or (cli_cfg or {}).get("args") or {}
            parse = (preset or {}).get("parse") or (cli_cfg or {}).get("parse") or {}
            cands.append(adapters.candidate(adapters.GENERIC_CLI, _cli_candidate_state("cli", spec, conn),
                                            capabilities=adapters.cli_capabilities(args, parse)))
    if pid == "claude" and (has_desktop or _claude_mod_installed() or (bridge_live and bridge_adapter == "claude-mod")):
        mod_live = bridge_live and bridge_adapter == "claude-mod"
        mod_state = adapters.READY if mod_live else (adapters.CONFIGURED if _claude_mod_installed() else adapters.INSTALLABLE)
        mod_cand = adapters.candidate(adapters.CLAUDE_MOD, mod_state)
        if mod_live:
            mod_cand["evidence"] = {"heartbeat": True, "worker_registered": True, "roundtrip": bridge_roundtrip}
        cands.append(mod_cand)
    elif pid == "opencode" and (has_desktop or has_direct or (bridge_live and bridge_adapter == "opencode-shared")):
        oc_live = bridge_live and bridge_adapter == "opencode-shared"
        oc_state = adapters.READY if oc_live else adapters.INSTALLABLE
        oc_cand = adapters.candidate(adapters.OPENCODE_SHARED, oc_state)
        if oc_live:
            oc_cand["evidence"] = {"heartbeat": True, "worker_registered": True, "roundtrip": bridge_roundtrip}
        cands.append(oc_cand)
    if pid in ("antigravity", "cursor") and has_desktop and host_id:
        pane_state = adapters.READY if standby_live else (adapters.CONFIGURED if mcp_installed else adapters.INSTALLABLE)
        pane_cand = adapters.candidate(adapters.MCP_APP_PANE, pane_state)
        if pane_state == adapters.READY:
            pane_cand["evidence"] = {"heartbeat": True, "worker_registered": True, "roundtrip": standby_roundtrip}
        cands.append(pane_cand)
    if host_id and (has_desktop or has_direct or mcp_installed):
        if desktop_spec.get("enabled") and desktop_spec.get("driver") == "external" and standby_live:
            mcp_state = adapters.READY
        elif mcp_installed:
            mcp_state = adapters.CONFIGURED
        else:
            mcp_state = adapters.INSTALLABLE
        mcand = adapters.candidate(adapters.MCP_STANDBY, mcp_state)
        if mcp_state == adapters.READY:
            mcand["evidence"] = {"heartbeat": True, "worker_registered": True, "roundtrip": standby_roundtrip}
        cands.append(mcand)

    if present and entry.get("discovery_only") and not (spec or {}).get("user"):
        cands = []
    cands = adapters.finalize(cands)
    level, via, options = adapters.compat_view(
        cands, present=present, default_level="direct" if (cli_cfg or acp_cfg) else "mcp")

    kind = "both" if (has_direct and has_desktop) else ("desktop" if has_desktop else "cli")

    cli_connected = bool(spec and spec.get("enabled") and spec.get("driver") in ("claude", "codex", "acp", "cli")
                         and conn.get("state") == "ready")
    cli_configured = bool(spec and spec.get("enabled") and spec.get("driver") in ("claude", "codex", "acp", "cli")
                          and (spec.get("user") or spec.get("settings_fields") or conn.get("state") in ("ready", "failed", "configured")))
    cli_via = "acp" if via == "acp" else (cli_drv if cli_drv in ("claude", "codex") else ("acp" if acp_exe else ("cli" if cli_exe else "")))
    desktop_configured = mcp_installed

    if level == "direct":
        connected = cli_connected
    elif level == "mcp":
        connected = member_live
    else:
        connected = False

    verified = bool((cli_cfg or {}).get("verified") or (acp_cfg or {}).get("verified") or (spec and spec.get("verified")))
    reason = ""
    if level == "direct":
        reason = "已找到命令行程序，可由 AnY 直接调用"
    elif level == "mcp":
        reason = "已检测到桌面软件，可一键写入 MCP 插件并在软件内开启待命模式"
    elif level == "unsupported":
        reason = "已检测到桌面软件，AnY 尚未适配其自动接入方式"

    base_label = entry.get("label") or pid
    cli_label = entry.get("cli_label") or base_label
    mcp_desk_label = (entry.get("mcp_desktop") or {}).get("label") if isinstance(entry.get("mcp_desktop"), dict) else None
    mcp_label = (entry.get("mcp") or {}).get("label") if isinstance(entry.get("mcp"), dict) else None
    desktop_label = ((entry.get("desktop_label") if has_desktop else None)
                     or (mcp_desk_label if has_desktop else None)
                     or mcp_label
                     or entry.get("desktop_label")
                     or base_label)

    return {
        "id": pid,
        "label": base_label,
        "cli_label": cli_label,
        "desktop_label": desktop_label,
        "color": entry.get("color") or "#4285f4",
        "product": pid,
        "installation": {
            "path": acp_exe or cli_exe or (desktop_loc if os.path.isabs(str(desktop_loc or "")) else "") or "",
            "version": conn.get("version") or None,
            "desktop_path": desktop_loc or "",
        },
        "candidates": cands,
        "automation": cands[0]["automation"] if cands else adapters.UNSUPPORTED,
        "automation_label": adapters.automation_badge(cands),
        "present": present,
        "kind": kind,
        "has_cli": has_direct,
        "has_desktop": has_desktop or (bool(host_id) and mcp_installed),
        "cli_via": cli_via,
        "cli_connected": cli_connected,
        "cli_configured": cli_configured,
        "desktop_standby": standby_live,
        "desktop_configured": desktop_configured,
        "desktop_recent": bool(desktop_conn.get("mcp_recent")),
        "desktop_member": desktop_pid,
        "listener_state": member_status.get("listener_state"),
        "level": level,
        "via": via,
        "options": options,
        "exe": acp_exe or cli_exe or "",
        "desktop_path": desktop_loc or "",
        "mcp_host": host_id or "",
        "mcp_installed": mcp_installed,
        "mcp_configured": mcp_installed,
        "mcp_entry_exists": bool(entry_info["exists"]),
        "mcp_entry_issue": entry_info["issue"],
        "mcp_entry_reason": entry_info["reason"],
        "mcp_mtime": entry_info["mtime"],
        "connected": connected,
        "verified": verified,
        "dismissed": pid in dismissed,
        "reason": reason,
        "install_hint": entry.get("install_hint") or "",
    }


def _scan_bridge_items(specs, conn_cat, dismissed):
    """Discover any-harness-bridge/1 manifests. Scanning never executes or
    contacts anything; pairing happens only after explicit trust."""
    import hashlib

    from . import harness_bridge
    items = []
    by_fp = {}
    by_endpoint = {}
    for pid, s in specs.items():
        if s.get("driver") != "bridge":
            continue
        meta = s.get("bridge") or {}
        if meta.get("fingerprint"):
            by_fp[str(meta["fingerprint"])] = (pid, s)
        if s.get("endpoint"):
            by_endpoint[str(s["endpoint"])] = (pid, s)
    for row in harness_bridge.scan_manifests():
        if not row.get("valid"):
            digest = hashlib.sha256(str(row.get("path") or "").encode()).hexdigest()[:10]
            items.append({
                "id": "invalid-manifest-" + digest,
                "label": os.path.basename(str(row.get("path") or "manifest")),
                "color": "#8a8f98",
                "present": True,
                "kind": "bridge",
                "level": "unsupported",
                "via": "none",
                "options": [],
                "product": "any-harness-bridge",
                "installation": {"path": str(row.get("path") or ""), "version": None, "desktop_path": ""},
                "candidates": [],
                "automation": adapters.UNSUPPORTED,
                "automation_label": "暂不支持自动回复",
                "exe": "", "desktop_path": "", "mcp_host": "", "mcp_installed": False,
                "connected": False, "verified": False, "dismissed": False,
                "reason": "Harness 清单无效：" + str(row.get("error") or ""),
                "install_hint": "",
            })
            continue
        manifest = row["manifest"]
        fp = row["fingerprint"]
        matched = by_fp.get(fp) or by_endpoint.get(manifest["transport"]["url"])
        pid = matched[0] if matched else str(manifest.get("id") or "").strip()
        if not pid:
            pid = re.sub(r"[^a-z0-9_\-]+", "-", manifest["name"].lower()).strip("-")[:24] or "harness"
        trusted = harness_bridge.is_trusted(fp)
        conn = (conn_cat.get(pid) or {}) if matched else {}
        connected = bool(matched and conn.get("state") == "ready")
        caps = manifest["capabilities"]
        missing = [key for key in ("submit_prompt", "observe_turn") if not caps.get(key)]
        if connected:
            bstate = adapters.READY
        elif matched:
            bstate = adapters.CONFIGURED
        else:
            bstate = adapters.INSTALLABLE
        if missing:
            bstate = adapters.STATE_UNSUPPORTED
        bcaps = {
            "submit_prompt": bool(caps.get("submit_prompt")),
            "observe_turn": bool(caps.get("observe_turn")),
            "stream_progress": bool(caps.get("stream_progress")),
            "cancel_turn": bool(caps.get("cancel_turn")),
            "resume_session": bool(caps.get("resume_session")),
            "native_session_verify": bool(caps.get("native_session")),
        }
        breason = ""
        if missing:
            breason = "Harness 未声明必要能力：" + "、".join(missing)
        elif not trusted:
            breason = "清单尚未信任"
        bcand = adapters.candidate(adapters.ANY_BRIDGE_V1, bstate, capabilities=bcaps, reason=breason)
        bcand["automation"] = adapters.FULL if not missing else adapters.UNSUPPORTED
        bcand = adapters.finalize([bcand])
        if connected:
            reason = "已通过桥协议验证，可在会话中自动回复"
        elif not trusted:
            reason = "发现 any-harness-bridge/1 清单；确认信任后才能配对接入"
        elif not matched:
            reason = "清单已信任，可配对接入此 Harness"
        elif missing:
            reason = "Harness 未声明必要能力：" + "、".join(missing)
        else:
            reason = "已配对，等待连接验证"
        items.append({
            "id": pid,
            "label": str(manifest.get("label") or manifest["name"]),
            "cli_label": "",
            "desktop_label": str(manifest.get("label") or manifest["name"]),
            "color": str(manifest.get("color") or "#7c5cff"),
            "present": True,
            "kind": "bridge",
            "has_cli": False,
            "has_desktop": True,
            "cli_via": "",
            "cli_connected": False,
            "cli_configured": False,
            "desktop_standby": connected,
            "desktop_configured": bool(matched),
            "level": "bridge",
            "via": "bridge",
            "options": ["bridge"],
            "product": str(manifest.get("id") or pid),
            "installation": {"path": row["path"], "version": str(manifest.get("version") or "") or None, "desktop_path": ""},
            "candidates": bcand,
            "automation": bcand[0]["automation"],
            "automation_label": adapters.automation_badge(bcand),
            "exe": "", "desktop_path": "", "mcp_host": "", "mcp_installed": False,
            "connected": connected,
            "verified": False,
            "dismissed": pid in dismissed,
            "reason": reason,
            "install_hint": "",
            "bridge": {
                "fingerprint": fp,
                "trusted": trusted,
                "paired": bool(matched),
                "name": manifest["name"],
                "version": manifest["version"],
                "endpoint": manifest["transport"]["url"],
                "path": row["path"],
                "capabilities": caps,
            },
        })
    return items


def scan():
    """立即扫描本机所有 Agent，更新缓存并返回完整状态。"""
    with _lock:
        _state["scanning"] = True
    try:
        from . import members
        registry.load()
        specs = {s["id"]: s for s in registry.all_specs()}
        conn_cat = connections.catalog()
        host_map = {h["id"]: h for h in install.HOSTS}
        dismissed = seen_ids()
        installed_names = _uninstall_names()
        items = []
        catalog_ids = set()
        for entry in load_catalog():
            catalog_ids.add(entry["id"])
            items.append(_inspect_entry(entry, installed_names, specs, conn_cat, host_map, dismissed))
        items.extend(_scan_bridge_items(specs, conn_cat, dismissed))
        # 用户自己在 agents.d 里加的自定义 Agent 也列进发现结果
        listed = {x["id"] for x in items}
        listed.update(x["desktop_member"] for x in items if x.get("desktop_member") and x.get("present"))
        for pid, s in specs.items():
            if pid in catalog_ids or pid in listed or s.get("kind") == "user" or not s.get("user"):
                continue
            conn = conn_cat.get(pid) or {}
            uconn = bool(s.get("enabled") and (members.broker.status(pid)["automatic"] if s.get("driver") == "external" else conn.get("state") == "ready"))
            ucands = []
            umap = {"claude": adapters.CLAUDE_CLI, "codex": adapters.CODEX_CLI,
                    "cli": adapters.GENERIC_CLI, "acp": adapters.GENERIC_ACP}
            if s.get("driver") in umap:
                ustate = adapters.READY if uconn else (
                    adapters.FAILED if conn.get("state") == "failed" else adapters.CONFIGURED)
                ucaps = adapters.cli_capabilities(s.get("args"), s.get("parse")) if s.get("driver") == "cli" else None
                ucands = adapters.finalize([adapters.candidate(umap[s["driver"]], ustate, capabilities=ucaps)])
            items.append({
                "id": pid,
                "label": s.get("label") or pid,
                "cli_label": s.get("label") or pid,
                "desktop_label": s.get("label") or pid,
                "color": s.get("color") or "#4285f4",
                "product": pid,
                "installation": {"path": (registry.exe_of(s) or [""])[0], "version": conn.get("version") or None, "desktop_path": ""},
                "candidates": ucands,
                "automation": ucands[0]["automation"] if ucands else adapters.UNSUPPORTED,
                "automation_label": adapters.automation_badge(ucands) if ucands else "暂不支持自动回复",
                "present": bool(s.get("enabled")),
                "kind": "cli" if s.get("driver") in ("cli", "acp", "claude", "codex") else "desktop",
                "has_cli": s.get("driver") in ("cli", "acp", "claude", "codex"),
                "has_desktop": s.get("driver") == "external",
                "cli_via": s.get("driver") if s.get("driver") in ("cli", "acp", "claude", "codex") else "",
                "cli_connected": uconn if s.get("driver") in ("cli", "acp", "claude", "codex") else False,
                "cli_configured": s.get("driver") in ("cli", "acp", "claude", "codex"),
                "desktop_standby": bool(s.get("driver") == "external" and members.broker.status(pid).get("standby")),
                "desktop_configured": bool(s.get("driver") == "external" and conn.get("has_key")),
                "level": "direct" if s.get("driver") in ("cli", "acp", "claude", "codex", "http") else "mcp",
                "via": s.get("driver"),
                "options": [s.get("driver")],
                "exe": registry.exe_of(s)[0] if registry.exe_of(s) else "",
                "desktop_path": "",
                "mcp_host": "",
                "mcp_installed": False,
                "connected": uconn,
                "verified": bool(s.get("verified")),
                "dismissed": pid in dismissed,
                "reason": "自定义配置的 Agent",
                "install_hint": "",
            })
        now = time.time()
        with _lock:
            _state.update(scanning=False, last_scan=now, items=items)
            try:
                os.makedirs(common.LOG_DIR, exist_ok=True)
                write_json(_cache_path(), {"last_scan": now, "items": items})
            except OSError as error:
                logger.warning("Failed writing discovery cache: %s", error)
        return status()
    finally:
        with _lock:
            _state["scanning"] = False


def ensure_scanned(async_scan=False):
    with _lock:
        fresh = bool(_state["last_scan"]) and time.time() - _state["last_scan"] < SCAN_TTL
        if fresh or _state["scanning"]:
            return
        if async_scan:
            _state["scanning"] = True
            threading.Thread(target=scan, daemon=True, name="any-discovery").start()
            return
    scan()


def status():
    with _lock:
        items = [dict(x) for x in _state["items"]]
        detected = [x for x in items if x.get("present")]
        pending = [x for x in detected if not x.get("dismissed") and not x.get("connected") and
                   not x.get("mcp_configured") and x.get("level") in ("direct", "mcp", "bridge")]
        return {
            "scanning": _state["scanning"],
            "last_scan": _state["last_scan"],
            "items": items,
            "detected": detected,
            "pending": pending,
            "pending_count": len(pending),
        }


def _preset_spec(name):
    path = os.path.join(PRESET_DIR, name + ".json")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as error:
            logger.warning("Failed reading discovery preset %s: %s", path, error)
    return None


def _build_direct_spec(entry, via, exe):
    pid = entry["id"]
    cli_cfg = entry.get("cli") or {}
    acp_cfg = entry.get("acp") or {}
    if via == "acp" and acp_cfg:
        preset_name = cli_cfg.get("preset") or pid
        base = _preset_spec(preset_name) if preset_name else None
        return {
            "id": pid,
            "label": entry.get("label") or pid,
            "color": entry.get("color") or "#4285f4",
            "driver": "acp",
            "bin": [exe] if exe else list(acp_cfg.get("bin") or [pid]),
            "args": {"acp": list(acp_cfg.get("args") or ["acp"])},
            "models": list((base or {}).get("models") or []),
            "efforts": list((base or {}).get("efforts") or []),
            "model_efforts": dict((base or {}).get("model_efforts") or {}),
            "verified": bool(acp_cfg.get("verified")),
        }
    preset_name = cli_cfg.get("preset")
    base = _preset_spec(preset_name) if preset_name else None
    if base:
        spec = dict(base)
        spec["id"] = pid
        if exe:
            spec["bin"] = [exe]
        return spec
    return {
        "id": pid,
        "label": entry.get("label") or pid,
        "color": entry.get("color") or "#4285f4",
        "driver": cli_cfg.get("driver") or "cli",
        "bin": [exe] if exe else list(cli_cfg.get("bin") or [pid]),
        "args": dict(cli_cfg.get("args") or {"new": ["-p", "{prompt}"]}),
        "parse": dict(cli_cfg.get("parse") or {"type": "text"}),
        "context": cli_cfg.get("context") or "full",
        "verified": bool(cli_cfg.get("verified")),
    }


def prepare(pid, via=None):
    """Create a candidate once, then use the same editable settings as every other entrypoint."""
    from . import agent_settings
    pid = str(pid or "").strip().lower()
    if not _state["items"]:
        scan()
    entry = next((e for e in load_catalog() if e["id"] == pid), None)
    item = next((x for x in _state["items"] if x["id"] == pid), None)
    if not item or not item.get("present"):
        raise ValueError("未找到已安装的 Agent")
    chosen = str(via or item.get("via") or "cli").lower()
    allowed_mcp = chosen == "mcp" and bool(item.get("has_desktop") or item.get("mcp_host") or item.get("kind") in ("desktop", "both"))
    allowed_cli = chosen in ("cli", "acp", "claude", "codex") and bool(item.get("has_cli") or item.get("exe"))
    if chosen not in item.get("options", []) and chosen != item.get("via") and not allowed_mcp and not allowed_cli:
        raise ValueError("此 Agent 未检测到所选接入方式")
    if chosen == "mcp":
        host_id = item.get("mcp_host") or ((registry.get(pid) or {}).get("desktop") or {}).get("host")
        if not host_id or not any(h["id"] == host_id for h in install.HOSTS):
            if pid == "opencode":
                raise ValueError("OpenCode 桌面版请使用 OpenCode 共享服务接入")
            raise ValueError("此程序暂不支持一键写入 MCP，请选择其他接入方式")
    registry.restore_preset(pid)
    current = registry.get(pid)
    if not current or (chosen != "mcp" and current.get("driver") == "external" and not current.get("user")):
        if chosen == "mcp":
            agent_settings.stage_desktop(pid, item, host_id)
            return {"id": pid, "via": chosen, "tab": "desktop"}
        elif entry:
            spec = _build_direct_spec(entry, chosen, item.get("exe") or "")
        else:
            raise ValueError("请在接入界面添加此程序")
        ok, error = registry.save_agent(spec)
        if not ok:
            raise ValueError(error)
    if chosen == "mcp":
        if pid == "cursor" and current and current.get("driver") == "cli":
            pid = agent_settings.prepare_desktop(pid, agent_settings.view(pid)["revision"])
        config = agent_settings.view(pid)
        desktop = dict(config["values"].get("desktop") or {})
        desktop["host"] = desktop.get("host") or item.get("mcp_host") or ""
        if not desktop.get("path") and os.path.isabs(item.get("desktop_path") or ""):
            desktop["path"] = item["desktop_path"]
        if desktop != config["values"].get("desktop"):
            agent_settings.save(pid, {"desktop":desktop}, config["revision"])
    return {"id":pid, "via":chosen, "tab":"desktop" if chosen == "mcp" else "cli"}


def trust_manifest(path):
    """Owner explicitly trusts one manifest file; re-scan so the UI refreshes."""
    from . import harness_bridge
    try:
        result = harness_bridge.trust_manifest(str(path or ""))
    except (ValueError, OSError) as error:
        return False, {"ok": False, "error": str(error), "discovery": status()}
    scan()
    return True, {"ok": True, "fingerprint": result["fingerprint"],
                  "name": result["manifest"]["name"], "discovery": status()}


def _unique_bridge_id(base, fingerprint):
    base = (base or "harness")[:24]
    pid = base
    n = 2
    while registry.get(pid):
        row = registry.get(pid) or {}
        meta = row.get("bridge") or {}
        if row.get("driver") == "bridge" and meta.get("fingerprint") == fingerprint:
            return pid
        pid = (base[:20] + "-" + str(n))[:24]
        n += 1
    return pid


def connect_bridge(fingerprint):
    """Pair with a trusted bridge Harness and verify a real protocol roundtrip.

    Pairing happens once per manifest fingerprint: the manifest is re-read and
    its fingerprint re-checked, then bridge/hello + bridge/pair authenticate
    this AnY instance to the Harness before the contact is saved.
    """
    from . import harness_bridge
    try:
        if not _state["items"]:
            scan()
        item = next((x for x in _state["items"]
                     if x.get("level") == "bridge" and (x.get("bridge") or {}).get("fingerprint") == fingerprint), None)
        if not item:
            return False, {"ok": False, "error": "未找到此 Harness 清单，请重新扫描", "discovery": status()}
        binfo = item["bridge"]
        manifest, fp = harness_bridge.load_trusted_manifest(binfo["path"])
        if fp != fingerprint:
            raise harness_bridge.BridgeError("清单内容与扫描时不一致，请重新扫描并确认信任")
        endpoint = manifest["transport"]["url"]
        pid = _unique_bridge_id(item["id"], fp)
        existing = registry.get(pid)
        token = secrets.token_urlsafe(32)
        client = harness_bridge.BridgeClient(endpoint)
        hello = harness_bridge.hello(client)
        caps = hello["capabilities"]
        missing = [key for key in ("submit_prompt", "observe_turn") if not caps.get(key)]
        if missing:
            raise harness_bridge.BridgeError("Harness 未声明必要能力：" + "、".join(missing))
        harness_bridge.pair(client, token=token, contact_id=pid,
                            label=str(manifest.get("label") or manifest["name"]))
        spec = {
            "id": pid,
            "label": str(manifest.get("label") or manifest["name"]),
            "color": str(manifest.get("color") or "#7c5cff"),
            "driver": "bridge",
            "endpoint": endpoint,
            "token": token,
            "enabled": True,
            "bridge": {
                "protocol": harness_bridge.PROTOCOL,
                "fingerprint": fp,
                "name": manifest["name"],
                "version": manifest["version"],
                "capabilities": caps,
                "manifest_path": binfo["path"],
                "paired_at": time.time(),
            },
        }
        if existing and existing.get("driver") == "bridge":
            for key in ("models", "efforts", "model_efforts", "default", "default_join", "default_permissions"):
                if existing.get(key) not in (None, "", [], {}):
                    spec[key] = existing[key]
        ok, error = registry.save_agent(spec)
        if not ok:
            raise harness_bridge.BridgeError(error or "保存联系人失败")
        connection = connections.check(pid)
        scan()
        result = {"ok": connection.get("state") == "ready", "id": pid, "via": "bridge",
                  "connection": connection, "msg": connection.get("detail") or connection.get("label"),
                  "discovery": status()}
        return result["ok"], result
    except (ValueError, OSError) as error:
        scan()
        return False, {"ok": False, "error": str(error), "discovery": status()}


def connect(pid, via=None, replace_key=False):
    """Compatibility route; preserve saved drivers, and use the transactional settings installer."""
    from . import agent_settings
    try:
        if str(via or "") == "bridge":
            item = next((x for x in (_state["items"] or []) if x["id"] == pid and x.get("level") == "bridge"), None)
            fp = ((item or {}).get("bridge") or {}).get("fingerprint")
            if fp:
                return connect_bridge(fp)
        prepared = prepare(pid, via)
        pid, chosen = prepared["id"], prepared["via"]
        if chosen == "mcp":
            config = agent_settings.view(pid)
            message = agent_settings.install_mcp(pid, replace_key, config["revision"])
            # ok 只表示「配置写入」这一步成功；能自动回复要等真实待命心跳，
            # 配置文件存在从来不是连接证据（设计文档：MCP 待命普通适配器化）。
            result = {"ok":True,"id":pid,"via":"mcp","msg":message,"staged":True,
                      "state":"awaiting_standby","ready":False,
                      "standby_prompt":"/any_standby",
                      "standby_instruction":"请调用 any_standby，按会议室给出的会话接管参数连接。"}
            if config["values"]["desktop"].get("host") == "cursor":
                result.update(standby_instruction=message)
            if config["values"]["desktop"].get("host") == "antigravity":
                result.update(standby_prompt="", standby_instruction=message, state="awaiting_connection")
        else:
            connection = connections.check(pid)
            result = {"ok":connection.get("state") == "ready", "id":pid,"via":chosen,
                      "connection":connection,"msg":connection.get("detail") or connection.get("label")}
        scan()
        result["discovery"] = status()
        return result["ok"], result
    except (ValueError, OSError) as error:
        return False, {"ok":False,"error":str(error),"discovery":status()}


__getattr__ = common.legacy_path  # legacy path imports
