# -*- coding: utf-8 -*-
"""会议室自己的 MCP 服务（Streamable HTTP，只回 JSON，不开 SSE），地址 http://127.0.0.1:<端口>/mcp。

两种来客：
- 会议里的 AI：会议室起 claude / codex 时把这场会议给它的钥匙放进请求头（Authorization: Bearer <钥匙>）。
  它能看目标 / 看板 / 谁占着哪些文件、中途发进度和文件、改看板、占文件 / 放开文件。
- 外部用户 / Harness：带全局联系人接入密钥，仅能列出、读取和参与受邀的会话。
  跟 /api/post 一样（消息带 origin=external），按会话检查权限。"""
from __future__ import annotations

import json, os, time
from typing import Any, Sequence

from . import access, connections, members, registry, room as R
from .common import HERE, MAX_ATTACH, poll_window
from .guard import block_text, guard, owner as guard_owner

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
from .version import VERSION
SERVER_INFO = {"name": "ai-bridge", "title": "AI Bridge 会议室", "version": VERSION}
INSTRUCTIONS = "AI Bridge 会议室的工具：看会议目标、看板、谁占着哪些文件；中途往会议里发进度和文件；占文件防止两个 AI 同时改。"


def _obj(props: dict[str, Any], req: Sequence[str] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(req), "additionalProperties": False}


ROOM_TOOLS: list[dict[str, Any]] = [
    {"name": "room_info", "title": "这场会议的情况",
     "description": "看这场会议的目标、模式、看板、谁在跑，以及同一个文件夹里谁占着哪些文件。",
     "inputSchema": _obj({}), "annotations": {"readOnlyHint": True}},
    {"name": "post", "title": "中途发一句 / 发文件",
     "description": "在一轮还没说完的时候往会议里发一句进度，或者把本机文件（图片等）发给用户看。不会叫醒别人（里面的 @ 不叫人）。"
                    "最终的回答照常直接回复，不用这个。",
     "inputSchema": _obj({"text": {"type": "string", "description": "要说的话（可空，只发文件时）"},
                          "files": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_ATTACH,
                                    "description": "本机文件路径（完整路径或相对工作文件夹）"}})},
    {"name": "board", "title": "改看板",
     "description": "看板 = 这场会议的公告和待办。op=add 加一条（kind=todo 待办 / note 公告，text 内容）；op=done / undone 勾掉 / 取消勾选（ids）；op=delete 删（ids）。",
     "inputSchema": _obj({"op": {"type": "string", "enum": ["add", "done", "undone", "delete"]},
                          "kind": {"type": "string", "enum": ["todo", "note"]},
                          "text": {"type": "string"},
                          "ids": {"type": "array", "items": {"type": "integer"}}}, ["op"])},
    {"name": "claim_files", "title": "占文件",
     "description": "先占住接下来要连着改的一批文件或文件夹（文件夹会占住里面所有文件），别的 AI（这场会议的另一个、别的会议里的）就改不了。"
                    "用编辑工具改文件时会自动占一轮，只有要跨几轮连着改时才需要明着占。写清原因和大概要多久（分钟，默认 30，最多 240）。",
     "inputSchema": _obj({"paths": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                          "minutes": {"type": "integer", "minimum": 1, "maximum": 240},
                          "reason": {"type": "string"}}, ["paths"])},
    {"name": "release_files", "title": "放开文件",
     "description": "放开自己占的文件。paths 不填 = 放开自己占的全部。",
     "inputSchema": _obj({"paths": {"type": "array", "items": {"type": "string"}}})},
    {"name": "list_claims", "title": "谁占着哪些文件",
     "description": "列出现在被占着的文件（默认只列这场会议工作文件夹里的；all=true 列全部会议的）。",
     "inputSchema": _obj({"all": {"type": "boolean"}}), "annotations": {"readOnlyHint": True}},
    {"name": "propose_debate", "title": "发起论道提案",
     "description": "当用户请求围绕某议题组织论道时调用。提交议题与参数后，若 auto_start=true 且参数齐备将在你本轮回复结束后自动开辩，否则向用户展示一键可编辑确认卡。",
     "inputSchema": _obj({
         "topic": {"type": "string", "description": "提炼后的清晰论道议题"},
         "participants": {"type": "array", "items": {"type": "string"}, "description": "参辩 Agent ID 列表（可省略，默认全部可用成员）"},
         "moderator": {"type": "string", "description": "主持人 / 最终总结人 ID（须在参辩者中）"},
         "min_rounds": {"type": "integer", "minimum": 0, "description": "最少轮数（默认 0）"},
         "max_rounds": {"type": ["integer", "null"], "minimum": 0, "description": "最多轮数（留空或 null 表示不限）"},
         "min_effective_rounds": {"type": ["integer", "null"], "minimum": 0, "description": "最少有效讨论轮数（可空）"},
         "closer": {"type": "string", "description": "由谁截至：consensus（全员共识，默认）、user（仅用户手动/达上限）、或某参辩 Agent ID"},
         "blind_first": {"type": "boolean", "description": "首轮是否盲发独立表态（默认 true）"},
         "auto_start": {"type": "boolean", "description": "用户已写全参数或明确要求直接开始时传 true，否则传 false 弹出确认卡"},
         "reason": {"type": "string", "description": "给用户的简短说明（可选）"},
     }, ["topic"])},
]

EXT_TOOLS: list[dict[str, Any]] = [
    {"name": "list_rooms", "title": "列出会议",
     "description": "列出 AI Bridge 里的会议：会议号、标题、工作文件夹、谁在跑、消息数。",
     "inputSchema": _obj({"include_archived": {"type": "boolean"}}), "annotations": {"readOnlyHint": True}},
    {"name": "read_room", "title": "读会议记录",
     "description": "读受邀会话的目标、看板和最近消息。room 必填，可先 list_rooms 获取。",
     "inputSchema": _obj({"room": {"type": "string"}, "since": {"type": "integer", "minimum": 0},
                          "limit": {"type": "integer", "minimum": 1, "maximum": 200}}), "annotations": {"readOnlyHint": True}},
    {"name": "post_to_room", "title": "往会议里发言",
     "description": "以接入密钥绑定的联系人身份，在已受邀的会话中主动发言（仅用于未开启自动待命时的手动协作）。正在处理 any_standby / receive_task 派发任务或后台直接回复轮次时不要调用此工具，应把完整回复直接提交给 reply_task（或直接输出），否则会造成重复发言。",
     "inputSchema": _obj({"room": {"type": "string"}, "speaker": {"type": "string", "description": "可省略；提供时必须与接入密钥身份相同"},
                          "text": {"type": "string"}}, ["room", "text"])},
    {"name": "wait_for_message", "title": "等新消息",
     "description": "长轮询：一直等到这场会议有新消息、或者超时（最多 55 秒）。用来等 @自己 的话，然后 read_room 看内容再 post_to_room 回。"
                    "返回新消息和下次用的 since；超时返回空。",
     "inputSchema": _obj({"room": {"type": "string"}, "since": {"type": "integer", "minimum": 0},
                          "timeout": {"type": "integer", "minimum": 1, "maximum": 55}},
                         ["since"]), "annotations": {"readOnlyHint": True}},
]


EXT_TOOLS += [
    {"name": "any_standby", "title": "进入 AnY 待命模式（自动接单与心跳）",
     "description": "给桌面 IDE / 客户端里的 Agent 使用：调用即自动注册、续心跳并长轮询等待 AnY 派发任务。无需手填 worker ID。收到 status='task' 时执行任务并调用 reply_task 提交回复，随后再次调用 any_standby；收到 status='idle' 时立即再次调用 any_standby；收到 status='stopped' 或 'expired' 时结束循环。",
     "inputSchema": _obj({"workdir": {"type": "string", "description": "当前工作目录（可选）"},
                          "allow_work": {"type": "boolean", "description": "是否允许在干活模式下修改文件（默认 false：只读参与；需要改文件时显式传 true）"},
                          "timeout": {"type": "integer", "minimum": 0, "maximum": 55, "description": "单次等待秒数（可选，默认按 AnY 设置）"}}, [])},
    {"name": "receive_task", "title": "接收本成员的任务", "description": "启用自动响应并领取任务。只返回用户已邀请本成员的会话任务。保持稳定的 worker ID；按任务中 member 的身份回复，不冒充本机的其他 AI。",
     "inputSchema": _obj({"worker": {"type": "string"}, "device": {"type": "string"}, "workdir": {"type": "string"},
                          "allow_work": {"type": "boolean"}, "timeout": {"type": "integer", "minimum": 0, "maximum": 55}}, ["worker"])},
    {"name": "reply_task", "title": "回复成员任务", "description": "提交任务结果，会议室自动记录并处理回复中的 @。必须使用 receive_task 或 any_standby 返回的 worker、task id 和 lease。重复提交同一结果不会重复发言。",
     "inputSchema": _obj({"worker": {"type": "string"}, "task": {"type": "string"}, "lease": {"type": "string"},
                          "ok": {"type": "boolean"}, "text": {"type": "string"}, "session": {"type": "string"},
                          "usage": {"type": "object"}, "ctx_used": {"type": "integer"}, "ctx_win": {"type": "integer"},
                          "context_usage_ratio": {"type": "number"}}, ["worker", "task", "lease", "ok", "text"])},
    {"name": "member_heartbeat", "title": "成员心跳与取消检查", "description": "按 AnY 心跳间隔调用，保持自动响应连接并检查当前任务是否已取消。任务取消后停止工作，不再提交回复。",
     "inputSchema": _obj({"worker": {"type": "string"}, "task": {"type": "string"}, "lease": {"type": "string"}}, ["worker"])},
    {"name": "task_progress", "title": "汇报成员任务进度", "description": "当前任务中途汇报进度并续心跳，不触发其他成员。",
     "inputSchema": _obj({"worker": {"type": "string"}, "task": {"type": "string"}, "lease": {"type": "string"}, "text": {"type": "string"}}, ["worker", "task", "lease", "text"])}
]

# Scoped desktop sessions use an endpoint credential in addition to the contact key.
ENDPOINT_FIELDS = {"room": {"type": "string"}, "worker": {"type": "string"},
                   "binding_token": {"type": "string"}}
for _tool in EXT_TOOLS:
    if _tool["name"] in ("list_rooms", "read_room", "post_to_room", "wait_for_message", "member_heartbeat", "any_standby"):
        _tool["inputSchema"]["properties"].update(ENDPOINT_FIELDS)
    if _tool["name"] == "any_standby":
        _tool["inputSchema"]["properties"].update(native_session={"type": "string"}, binding_challenge={"type": "string"})
        _tool["description"] += " 桌面接管需从指定原生会话传入 room/native_session/binding_challenge；后续调用携带返回的 worker/binding_token 以及 room/native_session。status=release 时调用 release_session 并结束循环。"
EXT_TOOLS.append({"name": "release_session", "title": "释放共享原生会话给 CLI",
                  "description": "会议室请求切换 CLI 后停止待命并释放会话，成功后不要再读取或执行。",
                  "inputSchema": _obj(ENDPOINT_FIELDS, ["room", "worker", "binding_token"])})
EXT_TOOLS.append({"name": "import_to_any", "title": "将当前对话导入到 AnY 新建协作会话",
                  "description": "适合无法被外部直接读取历史的桌面客户端（如 Windsurf / Trae 等）：把当前对话标题、工作目录、摘要与近期消息推送到 AnY 创建全新多 Agent 协作会话，可立即邀请其他 Harness 参与或发起论道。",
                  "inputSchema": _obj({
                      "title": {"type": "string", "description": "新会话标题"},
                      "workdir": {"type": "string", "description": "当前项目工作目录（可选）"},
                      "summary": {"type": "string", "description": "当前对话的背景与阶段性结论摘要"},
                      "messages": {"type": "array", "items": {"type": "object", "properties": {
                          "role": {"type": "string", "enum": ["user", "assistant"]},
                          "text": {"type": "string"}
                      }}, "description": "近期关键消息列表（可选）"},
                      "participants": {"type": "array", "items": {"type": "string"}, "description": "希望同时加入的 AnY Agent ID 列表（可选）"}
                  }, ["title"])})

PANEL_URI = "ui://any/desktop-listener.html"
PANEL_RESOURCE = {"uri": PANEL_URI, "name": "AnY 自动接听", "mimeType": "text/html;profile=mcp-app"}
PANEL_TOOLS = [
    {"name": "any_desktop", "title": "AnY 自动接听",
     "description": "用户要在 Antigravity 桌面应用里接听 AnY 消息时打开此侧栏。保持打开，默认把任务发回当前打开的对话（也可勾选改为每任务新开对话）。侧栏模式不支持宿主侧强制中断已开始的生成。不要在任务中再次打开。",
     "inputSchema": _obj({}),
     "_meta": {"ui": {"resourceUri": PANEL_URI},
               "com.google.antigravity/ui": {"entrypoints": [{"type": "aux_pane", "title": "AnY 自动接听"}]}}},
    {"name": "desktop_listen", "description": "仅供 AnY 侧栏接听或断开。模型请勿调用。",
     "inputSchema": _obj({"worker": {"type": "string"}, "disconnect": {"type": "boolean"}}, ["worker"]),
     "_meta": {"ui": {"visibility": ["app"]}}},
    {"name": "desktop_task", "description": "读取 AnY 侧栏通知中指定的任务。只讨论，不操作文件或运行命令。用返回的 worker、task.id 和 task.lease 调用 reply_task 回复一次。",
     "inputSchema": _obj({"task": {"type": "string"}}, ["task"])},
]


def _panel_host(pid: str | tuple[str, str] | None) -> str:
    if not isinstance(pid, str):
        return ""
    spec = registry.get(pid) or {}
    if spec.get("driver") != "external" or spec.get("kind") == "user":
        return ""
    host = (spec.get("desktop") or {}).get("host")
    return str(host) if host in ("antigravity", "cursor") else ""


def _panel_call(pid: str, key: str, name: str, args: dict[str, Any]) -> str:
    host = _panel_host(pid)
    if not host:
        raise ToolError("请先在 AnY 中配置独立的桌面成员")
    cursor = host == "cursor"
    if name == "any_desktop":
        if cursor:
            return "请在 Cursor 目标对话中打开 AnY 接听面板并确认开始。若未显示面板，请调用 any_standby。"

        return "在 Antigravity App 的会话侧栏打开「AnY 自动接听」，保持侧栏加载。无侧栏时可使用本机 CLI 直连。"
    try:
        if name == "desktop_task":
            result = members.broker.desktop_task(pid, key, str(args.get("task") or ""))
        else:
            worker = str(args.get("worker") or "")
            if not worker.startswith("panel-") or not members.ID.fullmatch(worker):
                raise ToolError("无效的侧栏实例")
            if args.get("disconnect") is True:
                result = members.handle(pid, key, "disconnect", {"worker": worker})
            else:
                res = members.handle(pid, key, "standby", {"worker": worker, "device": "Cursor 自动接听" if cursor else "Antigravity 自动接听",
                                                            "timeout": 10, "allow_work": False})
                # Keep task contents and leases out of the panel and chat notification.
                result = {"status": res["status"], "task": (res.get("task") or {}).get("id")}
        return json.dumps(result, ensure_ascii=False)
    except members.MemberError as exc:
        raise ToolError(str(exc)) from exc


STANDBY_PROMPTS = [
    {
        "name": "any_standby",
        "title": "开启 AnY 待命模式",
        "description": "让当前 Agent 持续接听 AnY 会议室里的 @ 和任务，收到任务后自动执行并回复到会议室。",
        "arguments": [],
    }
]


class ToolError(Exception):
    pass


def _text(s: str, err: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": s}], "isError": bool(err)}


def _room_for(rid: str | None) -> R.Room:
    rid = rid or R.last_room()
    r = R.rooms.get(rid) if rid else None
    if r is None:
        raise ToolError("没有这场会议：%s" % (rid or "（还没打开过会议）"))
    return r


def _claims_text(items: Sequence[dict[str, Any]]) -> str:
    if not items:
        return "（现在没人占着文件）"
    out = []
    for c in items:
        how = "这一轮自动占着" if c["kind"] == "auto" else "明着占着，还有约 %s 分钟%s" % (c["mins_left"], "，原因：" + c["reason"] if c["reason"] else "")
        out.append("- %s%s：%s（%s）" % (c["shown"], "（整个文件夹）" if c["dir"] else "", c["who"], how))
    return "\n".join(out)


def call_room_tool(rid: str, ai: str, name: str, args: dict[str, Any]) -> str:
    r = R.rooms.get(rid)
    if r is None:
        raise ToolError("这场会议已经不在了")
    from . import execution
    owner = execution.binding(r, ai)
    if owner["endpoint"] == "desktop" or owner["phase"] != "ready":
        raise ToolError("此原生会话已交给桌面或正在接管，原 CLI 工具凭据不可继续读取和执行")
    try:
        access.require(r, ai)
        needed = {"post": "post", "board": "board", "claim_files": "work", "release_files": "work", "propose_debate": "post"}.get(name)
        if needed:
            access.require(r, ai, needed)
        if name == "post" and args.get("files"):
            access.require(r, ai, "files")
    except PermissionError as e:
        raise ToolError(str(e)) from e
    who = guard_owner(r, ai)
    if (registry.get(ai) or {}).get("driver") == "external" and name in ("claim_files", "release_files"):
        raise ToolError("成员的文件护栏由执行设备管理，不能占用会议室宿主文件")
    if (registry.get(ai) or {}).get("driver") == "external" and name == "post" and args.get("files"):
        raise ToolError("跨设备附件尚未启用，不能读取会议室宿主的本机文件")
    if name == "room_info":
        st = r.api_state()
        lines = ["会议：%s（%s）" % (r.title(), "干活模式" if r.mode() == "work" else "讨论模式"),
                 "工作文件夹：%s" % r.workdir(), "目标：\n" + r.goal_text(), "看板：\n" + r.board_text(),
                 "在跑：%s" % ("、".join(st["running"]) or "没有"),
                 "这个文件夹里被占着的文件：\n" + _claims_text(st["claims"])]
        return "\n\n".join(lines)
    if name == "post":
        atts, errs = [], []
        files = args.get("files", [])
        if not isinstance(files, list) or len(files) > MAX_ATTACH:
            raise ToolError(f"请使用文件列表，每条消息最多 {MAX_ATTACH} 个附件")
        for p in files:
            try:
                path = r.send_path(str(p))
                if not access.workspace_path_allowed(r, ai, "read", path):
                    raise ValueError("此附件不在获准读取的工作区范围内")
                atts.append(r.send_file(path))
            except Exception as e:
                errs.append(str(e))
        m = r.post_progress(ai, str(args.get("text") or ""), atts)
        if m is None and not errs:
            raise ToolError("没写内容也没给文件")
        status = "已暂存，盲发轮结束后随发言公开" if m and m.get("deferred") else "发出去了"
        return (status + ("（%d 个文件）" % len(atts) if atts else "")) + ("；没发成：" + "；".join(errs) if errs else "")
    if name == "board":
        op = str(args.get("op") or "")
        ids = [int(x) for x in args.get("ids") or [] if isinstance(x, int) or str(x).isdigit()]
        if op == "add":
            res = r.board_op(ai, "add", str(args.get("kind") or "todo"), str(args.get("text") or ""))
        elif op in ("done", "undone", "delete"):
            res = r.board_op(ai, "del" if op == "delete" else op, ids=ids)
        else:
            raise ToolError("op 只能是 add / done / undone / delete")
        if not res:
            raise ToolError("没改成（检查编号、内容；看板最多 100 条）")
        r.board_note(ai, [res])   # 两个 AI 都能看到（它自己下一轮也看到，确认改上了）
        return res
    if name == "claim_files":
        paths = [r.send_path(str(p)) for p in args.get("paths") or [] if str(p).strip()]
        if not paths:
            raise ToolError("paths 不能为空")
        if r.active_member_mode(ai) != "work":
            raise ToolError("讨论模式下不能改文件，用不着占")
        if not all(access.workspace_path_allowed(r, ai, "write", p) for p in paths):
            raise ToolError("所选路径超出获准写入的工作区范围")
        res = guard.claim(who, paths, args.get("minutes"), str(args.get("reason") or ""), r.title())
        ok = [p for p, good, _ in res if good]
        bad = [(p, hit) for p, good, hit in res if not good]
        out = []
        if ok:
            out.append("占住了：\n" + "\n".join("- " + p for p in ok))
            r.system_note("%s 占住了 %d 个路径：%s" % (ai, len(ok), "、".join(os.path.basename(p.rstrip("\\/")) or p for p in ok[:6])))
        for p, hit in bad:
            out.append(block_text(p, hit))
        return "\n".join(out)
    if name == "release_files":
        paths = [r.send_path(str(p)) for p in args.get("paths") or [] if str(p).strip()]
        n = guard.release(who, paths or None)
        return "放开了 %d 个" % n
    if name == "list_claims":
        items = guard.listing()
        if not args.get("all"):
            from .common import in_dir
            items = [c for c in items if c["room"] == r.id or in_dir(c["shown"], r.workdir())]
        return _claims_text(items)
    if name == "propose_debate":
        from . import debate
        with r.lock:
            if r.state.get("debate_active"):
                raise ToolError("当前已有正在进行的论道，请先结束")
            try:
                proposal = debate.normalize_proposal(r, args, proposer=ai)
            except ValueError as e:
                raise ToolError(str(e)) from e
            r.state.setdefault("pending_debate_proposals", {})[ai] = proposal
        if proposal.get("auto_start"):
            return "已登记自动启动的论道提案（议题：%s），你完成本轮回复后将自动开始论道。" % proposal["topic"]
        return "已生成论道提案（议题：%s），你完成本轮回复后将在对话中展示一键可编辑确认卡。" % proposal["topic"]
    raise ToolError("没有这个工具：%s" % name)


def call_ext_tool(name: str, args: dict[str, Any], pid: str | None = None, key: str = "") -> str:
    if not pid:
        raise ToolError("请使用联系人接入密钥")
    if name in ("any_desktop", "desktop_listen", "desktop_task"):
        return _panel_call(pid, key, name, args)
    actions = {"receive_task": "receive", "reply_task": "reply", "member_heartbeat": "heartbeat",
               "task_progress": "progress", "any_standby": "standby", "cojam_standby": "standby", "release_session": "release"}
    if name in actions:
        try:
            if name == "receive_task":
                members.handle(pid, key, "connect", args)
            return json.dumps(members.handle(pid, key, actions[name], args), ensure_ascii=False)
        except members.MemberError as e:
            raise ToolError(str(e)) from e
    r: R.Room | None = None
    if name == "import_to_any":
        from . import session_import
        try:
            res = session_import.import_from_mcp_push(pid, args)
        except ValueError as e:
            raise ToolError(str(e)) from e
        return json.dumps({"ok": True, **res}, ensure_ascii=False)
    if name != "list_rooms":
        rid = str(args.get("room") or "")
        if not rid:
            raise ToolError("room 必填，请先 list_rooms")
        r = _room_for(rid)
        if not access.external_allowed(r, pid, str(args.get("worker") or ""), str(args.get("binding_token") or "")):
            raise ToolError("未加入此会话或没有读取权限")
    if name == "list_rooms":
        out = []
        for x in access.visible_rooms(pid, str(args.get("worker") or ""), str(args.get("binding_token") or "")):
            if x["archived"] and not args.get("include_archived"):
                continue
            out.append("- %s：%s（%s%s，%d 条消息%s）" % (x["id"], x["title"], x["workdir"], "，已归档" if x["archived"] else "",
                                                     x["count"], "，在跑：" + "、".join(x["running"]) if x["running"] else ""))
        return "\n".join(out) or "（还没有会议）"
    if name == "read_room":
        r = _room_for(str(args.get("room") or ""))
        try:
            limit = max(1, min(200, int(args.get("limit") or 30)))
            since = max(0, int(args.get("since") or 0))
        except (TypeError, ValueError):
            raise ToolError("since / limit 要是整数") from None
        snapshot = r.messages_since(since, external_pid=pid)
        msgs = snapshot["messages"][-limit:]
        if access.human(pid):
            body = "\n\n".join("#%d %s [%s] %s" % (m["id"], m["time"], m["speaker"], m["text"]) for m in msgs)
            return "会议：%s（%s）\n下次从 since=%d 读起\n\n%s" % (r.title(), r.id, snapshot["next"], body or "（没有消息）")
        body = "\n\n".join("#%d %s %s" % (m["id"], m["time"], R.fmt_message(m)) for m in msgs) or "（没有消息）"
        return "会议：%s（%s）\n目标：\n%s\n\n看板：\n%s\n\n消息（共 %d 条，下次从 since=%d 读起）：\n%s" % (
            r.title(), r.id, r.goal_text(), r.board_text(), len(r.messages), len(r.messages), body)
    if name == "post_to_room":
        sp = pid
        if args.get("speaker") and args["speaker"] != pid:
            raise ToolError("密钥不能冒用其他联系人")
        assert r is not None
        if not access.allowed(r, pid, "post"):
            raise ToolError("没有发言权限")
        if not sp:
            raise ToolError("speaker 必填（你以谁的身份发言）")
        text = str(args.get("text") or "").strip()
        if not text:
            raise ToolError("text 不能为空")
        r = _room_for(str(args.get("room") or ""))
        if not access.human(sp):
            active_task = members.broker.active_claimed_task(sp, r.id)
            if active_task:
                raise ToolError(
                    "当前正在执行该会话的已领取任务（task=%s），请勿使用 post_to_room 重复发言；"
                    "请直接将完整回复提交给 reply_task（使用领取任务时的 worker/task/lease），中途汇报请使用 task_progress。"
                    % active_task["id"]
                )
            with r.lock:
                running_turn = sp in r.state["running"]
            if running_turn:
                raise ToolError(
                    "当前正在执行该会话的直接回复轮次，请勿使用 post_to_room 重复发言；"
                    "请直接输出你的完整最终回复，会议室会自动记录。"
                )
        errors: list[dict[str, str]] = []
        r.handle_message(sp, text, origin="external", dispatch_errors=errors)
        result = "发到「%s」了（以 %s 的身份）" % (r.title(), sp)
        return "\n".join([result] + ["@%s：%s" % (row["agent"], row["reason"]) for row in errors])
    if name == "wait_for_message":
        r = _room_for(str(args.get("room") or ""))
        try:
            since = max(0, int(args.get("since") or 0))
            wait = max(1, min(55, int(args.get("timeout") or 30)))
        except (TypeError, ValueError):
            raise ToolError("since / timeout 要是整数") from None
        with poll_window(wait) as wait:
            end = time.monotonic() + wait
            while True:
                if not access.external_allowed(r, pid, str(args.get("worker") or ""), str(args.get("binding_token") or "")):
                    raise ToolError("会话权限已撤销")
                snapshot = r.messages_since(since, external_pid=pid)
                msgs = snapshot["messages"]
                if msgs or time.monotonic() >= end:
                    break
                time.sleep(0.5)
        if not msgs:
            return "（%d 秒内没有新消息，下次还是从 since=%d 读）" % (wait, since)
        if access.human(pid):
            body = "\n\n".join("#%d %s [%s] %s" % (m["id"], m["time"], m["speaker"], m["text"]) for m in msgs)
            return "新消息 %d 条（下次从 since=%d 读）：\n%s" % (len(msgs), snapshot["next"], body)
        body = "\n\n".join("#%d %s %s" % (m["id"], m["time"], R.fmt_message(m)) for m in msgs)
        return "新消息 %d 条（下次从 since=%d 读）：\n%s" % (len(msgs), len(r.messages), body)
    raise ToolError("没有这个工具：%s" % name)


def _result(rid: Any, res: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "result": res}


def _error(rid: Any, code: int, msg: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": msg}}


def handle_one(msg: Any, who: tuple[str, str] | str | None, key: str = "") -> dict[str, Any] | None:
    """处理一条 JSON-RPC。who = (会议号, ai) 或 None（外面来的）。返回回应（通知 / 回应类的返回 None）。"""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _error(None, -32600, "invalid request")
    if "method" not in msg:
        return None   # 客户端回给我们的（我们不发请求），忽略
    mid, meth, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None   # 通知：notifications/initialized 之类
    panel_host = _panel_host(who) if meth in ("initialize", "tools/list", "resources/list", "resources/read") else ""
    if meth == "initialize":
        want = str(params.get("protocolVersion") or "")
        caps: dict[str, Any] = {"tools": {"listChanged": False}, "prompts": {"listChanged": False}}
        if panel_host:
            caps["resources"] = {"listChanged": False, "subscribe": False}
        return _result(mid, {"protocolVersion": want if want in VERSIONS else VERSIONS[0],
                             "capabilities": caps,
                             "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
    if meth == "ping":
        return _result(mid, {})
    if meth == "tools/list":
        if panel_host:
            tools = PANEL_TOOLS
            if panel_host == "cursor":
                panel = dict(PANEL_TOOLS[0], description="用户请求在 Cursor 中接听 AnY 时打开实验面板。只讨论，必须手动确认开始。",
                             _meta={"ui": {"resourceUri": PANEL_URI}})
                tools = [panel, *PANEL_TOOLS[1:]]
            return _result(mid, {"tools": EXT_TOOLS + tools})
        return _result(mid, {"tools": ROOM_TOOLS if isinstance(who, tuple) else EXT_TOOLS})
    if meth == "resources/list" and panel_host:
        return _result(mid, {"resources": [PANEL_RESOURCE]})
    if meth == "resources/read":
        if params.get("uri") != PANEL_URI or not panel_host:
            return _error(mid, -32002, "没有此资源")
        try:
            with open(os.path.join(HERE, "static", "desktop-listener.html"), encoding="utf-8") as stream:
                return _result(mid, {"contents": [{"uri": PANEL_URI, "mimeType": PANEL_RESOURCE["mimeType"],
                                                  "text": stream.read().replace("__ANY_PANEL_HOST__", panel_host)}]})
        except OSError:
            return _error(mid, -32603, "自动接听面板缺失，请更新 AnY")
    if meth in ("resources/list", "resources/templates/list"):
        return _result(mid, {"resources": []} if meth == "resources/list" else {"resourceTemplates": []})
    if meth == "prompts/list":
        return _result(mid, {"prompts": [] if isinstance(who, tuple) else STANDBY_PROMPTS})
    if meth == "prompts/get":
        pname = str(params.get("name") or "")
        if pname not in ("any_standby", "cojam_standby"):
            return _error(mid, -32602, "未知提示词：%s" % pname)
        return _result(mid, {
            "description": "开启 AnY 待命模式",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        "请立即调用 ai-bridge 的 any_standby 工具进入 AnY 待命模式，并遵循以下循环：\n"
                        "1. 调用 any_standby。\n"
                        "2. 如果返回 status='task'，认真按 task.prompt 执行任务，完成后直接调用 reply_task 提交完整最终回复（带上返回的 worker、task.id 和 task.lease，ok=true，text=你的完整回复；不要再用 post_to_room 往会议室重复发送），然后立即回到第 1 步再次调用 any_standby。\n"
                        "3. 如果返回 status='idle'，不要输出冗余解释，立即再次调用 any_standby。\n"
                        "4. 如果返回 status='release'，调用 release_session 释放会话并结束循环。\n"
                        "5. 如果返回 status='stopped' 或 'expired'，停止循环并告知我待命已结束。\n"
                        "桌面接管需使用会议室提供的参数，在指定原生会话调用；后续待命和读取一直携带 room、worker、binding_token。"
                    ),
                },
            }],
        })
    if meth == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _error(mid, -32602, "arguments 要是对象")
        try:
            if isinstance(who, tuple):
                text = call_room_tool(who[0], who[1], name, args)
            else:
                text = call_ext_tool(name, args, who, key)
            return _result(mid, _text(text))
        except ToolError as e:
            return _result(mid, _text(str(e), err=True))
        except Exception as e:
            return _result(mid, _text("会议室内部错误：%s" % e, err=True))
    return _error(mid, -32601, "不支持 %s" % meth)


def handle_http(body: bytes | str, key: str) -> tuple[int, Any]:
    """POST /mcp 的正文。返回 (状态码, 回应对象或 None)。"""
    try:
        data = json.loads(body.decode("utf-8") if isinstance(body, bytes) else body)
    except Exception:
        return 400, _error(None, -32700, "parse error")
    who = R.who_by_key(key) or access.identify(key)
    if who is None:
        return 401, _error(None, -32001, "需要有效的联系人接入密钥")
    if isinstance(who, str) and isinstance(data, (dict, list)):
        first = data if isinstance(data, dict) else next((m for m in data if isinstance(m, dict)), {})
        params = first.get("params") or {}
        client = (params.get("clientInfo") or {}).get("name", "") if isinstance(params, dict) and isinstance(params.get("clientInfo") or {}, dict) else ""
        connections.seen(who, key, "mcp", client)
    if isinstance(data, list):   # 老版本允许批量
        out = [x for x in (handle_one(m, who, key) for m in data) if x is not None]
        return (200, out) if out else (202, None)
    resp = handle_one(data, who, key)
    return (200, resp) if resp is not None else (202, None)
