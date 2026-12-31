# -*- coding: utf-8 -*-
r"""适配器定义目录：AnY 知道的全部接入方式，以及扫描时的候选构建。

设计文档 docs/HARNESS_ADAPTERS.md 把扫描输出从 direct/mcp/unsupported 三档
升级为「候选适配器 + 能力报告」。本模块是静态那一半：

- DEFINITIONS：每种适配器的声明——通道、自动化等级、优先级分数、细粒度能力模板；
- build_* / finalize：扫描时按检测事实（找到什么程序、什么证据）组装候选列表；
- compat_view：候选列表的旧 level/via/options 兼容视图（前端与 prepare 仍在用）。

候选的状态机（扫描快照，不是连接过程态）：

    ready        有真实验证证据，现在就能自动回复
    configured   已装好/已配置，但还没有实时证据（未验证或心跳未到）
    failed       验证失败过（证据签名对得上当前配置）
    installable  检测到了，一键可以接上
    fallback     只能当兼容兜底（同一产品已有全自动候选时，辅助/手动候选标这个）
    unsupported  无法自动接入

能力表必须诚实：只声明这条路径真实做到的事，不用配置存在冒充就绪。
"""
from typing import Any

# ---- 自动化等级（设计文档「能力模型」） ----
FULL = "full"                      # 后台直接发起、观察、取消
SESSION_REQUIRED = "session_required"  # Harness 或目标会话必须保持打开
ASSISTED = "assisted"              # 需要用户点一下/调用一次（如 /any_standby）
MANUAL = "manual"                  # 只能人工参与
UNSUPPORTED = "unsupported"

# ---- 适配器 id ----
CLAUDE_CLI = "claude-cli"
CLAUDE_MOD = "claude-mod"
CODEX_CLI = "codex-cli"
OPENCODE_SHARED = "opencode-shared"
GENERIC_CLI = "generic-cli"
GENERIC_ACP = "generic-acp"
ANY_BRIDGE_V1 = "any-bridge-v1"
MCP_APP_PANE = "mcp-app-pane"
MCP_STANDBY = "mcp-standby"

# 分数即优先级，按设计文档「适配器优先级」排序：
# 官方可编程接口 > AnY Bridge 协议 > CLI/headless > MCP 待命 > UI 自动化。
# 同分时保持候选插入顺序（稳定排序）。
_DEF_CAP_CLI = {
    "submit_prompt": True, "observe_turn": True, "stream_progress": False,
    "cancel_turn": True, "resume_session": False, "native_session_verify": False,
    "launch_app": False, "set_model": False, "set_effort": False,
    "file_tools": False, "background_when_closed": True, "requires_user_open_session": False,
    "list_sessions": False, "read_session": False, "fork_session": False,
    "delete_session": False, "bind_existing_session": False,
}

DEFINITIONS: dict[str, dict[str, Any]] = {
    GENERIC_ACP: {
        "label": "ACP 应用服务",
        "channel": "acp",
        "automation": FULL,
        "score": 95,
        "transport": "acp-jsonrpc",
        "via": "acp",
        "capabilities": dict(_DEF_CAP_CLI, stream_progress=True, resume_session=True,
                             native_session_verify=True, bind_existing_session=True),
    },
    ANY_BRIDGE_V1: {
        "label": "AnY 桥接协议",
        "channel": "bridge",
        "automation": FULL,
        "score": 92,
        "transport": "any-harness-bridge/1",
        "via": "bridge",
        # 桥接 Harness 的能力以 manifest 自报为准，这里只是兜底形状
        "capabilities": dict(_DEF_CAP_CLI),
    },
    CLAUDE_CLI: {
        "label": "Claude CLI 直连",
        "channel": "cli",
        "automation": FULL,
        "score": 90,
        "transport": "subprocess",
        "via": "claude",
        "capabilities": dict(_DEF_CAP_CLI, stream_progress=True, resume_session=True,
                             native_session_verify=True, set_model=True, set_effort=True,
                             file_tools=True, list_sessions=True, read_session=True,
                             fork_session=True, delete_session=True, bind_existing_session=True),
    },
    CLAUDE_MOD: {
        "label": "Claude Code / Desktop Mod（原会话共享）",
        "channel": "desktop",
        "automation": SESSION_REQUIRED,
        "score": 88,
        "transport": "native-mod",
        "via": "claude-mod",
        "capabilities": {
            "submit_prompt": True, "observe_turn": True, "stream_progress": False,
            "cancel_turn": True, "resume_session": True, "native_session_verify": True,
            "launch_app": False, "set_model": False, "set_effort": False,
            "file_tools": True, "background_when_closed": False, "requires_user_open_session": True,
            "list_sessions": False, "read_session": True, "fork_session": False,
            "delete_session": False, "bind_existing_session": True,
        },
    },
    OPENCODE_SHARED: {
        "label": "OpenCode 桌面共享服务（原会话共享）",
        "channel": "desktop",
        "automation": SESSION_REQUIRED,
        "score": 86,
        "transport": "shared-local-http",
        "via": "opencode-shared",
        "capabilities": {
            "submit_prompt": True, "observe_turn": True, "stream_progress": True,
            "cancel_turn": True, "resume_session": True, "native_session_verify": True,
            "launch_app": False, "set_model": False, "set_effort": False,
            "file_tools": True, "background_when_closed": False, "requires_user_open_session": True,
            "list_sessions": True, "read_session": True, "fork_session": True,
            "delete_session": True, "bind_existing_session": True,
        },
    },
    CODEX_CLI: {
        "label": "Codex CLI 直连",
        "channel": "cli",
        "automation": FULL,
        "score": 90,
        "transport": "subprocess",
        "via": "codex",
        "capabilities": dict(_DEF_CAP_CLI, stream_progress=True, resume_session=True,
                             native_session_verify=True, set_model=True, set_effort=True,
                             file_tools=True, list_sessions=True, read_session=True,
                             fork_session=True, delete_session=True, bind_existing_session=True),
    },
    GENERIC_CLI: {
        "label": "命令行直连",
        "channel": "cli",
        "automation": FULL,
        "score": 80,
        "transport": "subprocess",
        "via": "cli",
        "capabilities": dict(_DEF_CAP_CLI),
    },
    MCP_APP_PANE: {
        "label": "MCP App 侧栏接听（受限）",
        "channel": "desktop",
        "automation": ASSISTED,
        "score": 55,
        "transport": "mcp-app-ui",
        "via": "mcp",
        "capabilities": {
            "submit_prompt": True, "observe_turn": False, "stream_progress": False,
            "cancel_turn": False, "resume_session": True, "native_session_verify": False,
            "launch_app": False, "set_model": False, "set_effort": False,
            "file_tools": False, "background_when_closed": False, "requires_user_open_session": True,
            "list_sessions": False, "read_session": False, "fork_session": False,
            "delete_session": False, "bind_existing_session": False,
        },
    },
    MCP_STANDBY: {
        "label": "MCP 待命",
        "channel": "desktop",
        "automation": ASSISTED,
        "score": 35,
        "transport": "mcp+standby-poll",
        "via": "mcp",
        "capabilities": {
            "submit_prompt": True, "observe_turn": False, "stream_progress": False,
            "cancel_turn": False, "resume_session": True, "native_session_verify": False,
            "launch_app": False, "set_model": False, "set_effort": False,
            "file_tools": True, "background_when_closed": False, "requires_user_open_session": True,
            "list_sessions": False, "read_session": False, "fork_session": False,
            "delete_session": False, "bind_existing_session": False,
        },
    },
}

# 候选状态
READY = "ready"
CONFIGURED = "configured"
FAILED = "failed"
INSTALLABLE = "installable"
FALLBACK = "fallback"
STATE_UNSUPPORTED = "unsupported"

_AUTOMATION_LABELS = {
    FULL: "可自动回复",
    SESSION_REQUIRED: "需要保持窗口打开",
    ASSISTED: "需要一次手动确认",
    MANUAL: "只能手动参与",
    UNSUPPORTED: "不支持自动回复",
}


def definition(aid):
    return DEFINITIONS.get(aid) or {}


def automation_label(level):
    return _AUTOMATION_LABELS.get(level, level)


def candidate(aid, state, capabilities=None, reason="", score=None):
    """组装一个候选适配器条目。capabilities 可按实例覆盖静态模板。"""
    dfn = DEFINITIONS[aid]
    caps = dict(dfn["capabilities"])
    if capabilities:
        caps.update({k: bool(v) for k, v in capabilities.items()})
    return {
        "adapter": aid,
        "label": dfn["label"],
        "channel": dfn["channel"],
        "automation": dfn["automation"],
        "score": dfn["score"] if score is None else int(score),
        "state": state,
        "via": dfn["via"],
        "capabilities": caps,
        "reason": str(reason or ""),
    }


def cli_capabilities(args, parse):
    """generic-cli 按实例的命令模板修正能力：有 resume 模板才会接续，
    parse 配置了 session 字段才算能核对原生会话，有 model/effort 模板才能写模型。"""
    args = args if isinstance(args, dict) else {}
    parse = parse if isinstance(parse, dict) else {}
    return {
        "resume_session": bool(args.get("resume")),
        "native_session_verify": bool(args.get("resume") and parse.get("session")),
        "set_model": bool(args.get("model")),
        "set_effort": bool(args.get("effort")),
    }


def automation_badge(candidates):
    """简单体验层的状态词（设计文档：可自动回复 / 需要保持窗口打开 /
    需要一次手动确认 / 不支持），按首选候选的状态与自动化等级归并。
    已连接的用词说「现在的能力」，未连接的用词说「接上需要什么」。"""
    usable = [c for c in candidates if c["state"] != STATE_UNSUPPORTED]
    if not usable:
        return "暂不支持自动回复"
    best = usable[0]
    auto = best["automation"]
    state = best["state"]
    if state == READY:
        if auto == FULL:
            return "可自动回复"
        if auto in (SESSION_REQUIRED, ASSISTED):
            return "已连接，需要保持窗口打开"
        return "可自动回复"
    if state == FAILED:
        return "连接验证失败"
    if state == CONFIGURED:
        if auto in (SESSION_REQUIRED, ASSISTED):
            return "需要在软件内开启待命"
        return "已配置，待验证"
    # installable / fallback
    if auto == FULL:
        return "可一键接入"
    if auto in (SESSION_REQUIRED, ASSISTED):
        return "接入需要一次手动确认"
    return "只能手动参与"


def finalize(candidates):
    """按分数排序并应用兜底规则：列表里已有全自动候选时，
    未就绪的辅助/手动候选标 fallback——不是不能用，是不该当主推路径。"""
    ordered = sorted(candidates, key=lambda c: -c["score"])
    has_full = any(c["automation"] == FULL for c in ordered)
    for c in ordered:
        if has_full and c["automation"] in (ASSISTED, MANUAL) and c["state"] in (INSTALLABLE,):
            c["state"] = FALLBACK
    return ordered


def compat_view(candidates, present=True, default_level="mcp"):
    """候选列表的旧 level/via/options 兼容视图。

    level 归并规则与重写前一致：
    - 首选候选是 cli/acp 族 → direct；是 mcp → mcp；是 bridge → bridge；
    - 没有任何候选：产品在场 → unsupported（检测到但无法自动化）；
      产品缺席 → default_level（历史上按 catalog 形状猜的归并，仅用于缺席项）。
    via/options 取候选的兼容 token，顺序即分数顺序。
    """
    usable = [c for c in candidates if c["state"] != STATE_UNSUPPORTED]
    options = []
    for c in usable:
        if c["via"] not in options:
            options.append(c["via"])
    if not usable:
        if present:
            return "unsupported", "none", []
        return (default_level or "unsupported"), "none", []
    first = usable[0]
    if first["channel"] in ("cli", "acp"):
        level = "direct"
    elif first["via"] == "mcp" or first["channel"] == "desktop":
        level = "mcp"
    elif first["via"] == "bridge":
        level = "bridge"
    else:
        level = "direct"
    return level, first["via"], options
