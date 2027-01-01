"""HTTP external handlers."""
import json
import re
from typing import TYPE_CHECKING

from .. import access, agents, connections, execution, mcp, members, registry
from .. import room as R
from ..common import MAX_BODY

if TYPE_CHECKING:
    from ..web import Handler


def _external_post(self: "Handler", recall=False):
    """给外部程序用：桌面应用里的 Claude、终端里的 Claude / Codex 等。room 不填 = 用户最近打开的那场。"""
    from .. import updater
    if updater.status().get('state') in ('installing', 'restarting'):
        return self._json(409, {"error": "AnY 正在更新，请重新打开后再操作"})
    data = self._read_json()
    if data is None:
        return
    speaker = access.identify(self._bearer())
    if not speaker:
        return self._json(401, {"error": "请使用联系人接入密钥"})
    if data.get("speaker") and data["speaker"] != speaker:
        return self._json(403, {"error": "密钥不能冒用其他联系人"})
    rid = str(data.get("room") or "").strip()
    r = R.rooms.get(rid) if rid else None
    if r is None:
        return self._json(409 if not rid else 404, {"error": "room 必填，请先列出受邀会话" if not rid else "没有这场会话：" + rid})
    if not access.allowed(r, speaker, "read") or not access.allowed(r, speaker, "post"):
        return self._json(403, {"error": "未加入此会话或没有发言权限"})
    if not access.external_allowed(r, speaker, str(data.get("worker") or self.headers.get("X-AnY-Worker") or self.headers.get("X-Cojam-Worker") or ""),
                                   str(data.get("binding_token") or self.headers.get("X-AnY-Execution") or self.headers.get("X-Cojam-Execution") or "")):
        return self._json(403, {"error": "此会话属于另一个执行端"})
    if recall:
        if (registry.get(speaker) or {}).get("kind") != "user":
            return self._json(403, {"error": "只有真人联系人能撤回自己的消息"})
        return self._recall(r, data.get("id"), speaker, external=True)
    text = str(data.get("text", "")).strip()
    if not text:
        return self._json(400, {"error": "empty"})
    if not access.human(speaker):
        active_task = members.broker.active_claimed_task(speaker, r.id)
        if active_task:
            return self._json(409, {
                "error": (
                    "当前正在执行该会话的已领取任务（task=%s），请勿使用 /api/post 重复发言；"
                    "请直接调用 reply_task 提交完整回复。"
                ) % active_task["id"],
            })
        with r.lock:
            running_turn = speaker in r.state["running"]
        if running_turn:
            return self._json(409, {
                "error": "当前正在执行该会话的直接回复轮次，请勿使用 /api/post 重复发言；请直接输出最终回复。",
            })
    dispatch_errors: list[dict[str, str]] = []
    r.handle_message(speaker, text, origin="external", dispatch_errors=dispatch_errors)
    connections.seen(speaker, self._bearer(), "http")
    return self._json(200, {"ok": True, "speaker": speaker, "origin": "external", "room": r.id,
                            "dispatch_errors": dispatch_errors})


def _external_get(self: "Handler", path, q):
    from .. import web
    pid = access.identify(self._bearer())
    if not pid:
        return self._json(401, {"error": "接入密钥无效或已撤销"})
    if path == "/api/external/rooms":
        connections.seen(pid, self._bearer(), "http")
        worker = str(self.headers.get("X-AnY-Worker") or self.headers.get("X-Cojam-Worker") or "")
        execution = str(self.headers.get("X-AnY-Execution") or self.headers.get("X-Cojam-Execution") or "")
        return self._json(200, {"contact": registry.public(registry.get(pid)), "rooms": access.visible_rooms(pid, worker, execution)})
    rid = (q.get("room") or [""])[0]
    r = R.rooms.get(rid) if rid else None
    worker = str(self.headers.get("X-AnY-Worker") or self.headers.get("X-Cojam-Worker") or "")
    execution = str(self.headers.get("X-AnY-Execution") or self.headers.get("X-Cojam-Execution") or "")
    if r is None or not access.external_allowed(r, pid, worker, execution):
        return self._json(403, {"error": "没有此会话的读取权限"})
    if path == "/api/external/messages":
        connections.seen(pid, self._bearer(), "http")
        result = r.messages_since(web._int(q, "since"), external_pid=pid)
        # External clients receive text and message metadata, never local file paths.
        is_guest = access.human(pid)
        public = []
        for message in result["messages"]:
            row = {k: message[k] for k in ("id", "time", "speaker", "text", "to_user", "recalled") if k in message}
            if is_guest:
                speaker = message["speaker"]
                if speaker == "系统":
                    row["role"] = "system"
                else:
                    row["role"] = "human" if speaker == "你" or access.human(speaker) else "ai"
            if is_guest and message.get("origin") == "shared-result":
                row["shared_attachments"] = [{"name": item["name"], "size": item["size"], "index": index}
                                             for index, item in enumerate(message.get("attachments", []))]
            public.append(row)
        result["messages"] = public
        result["self"] = pid if (registry.get(pid) or {}).get("kind") == "user" else ""
        result["permissions"] = access.permissions(r, pid)
        if access.human(pid):
            result["history_from"] = access.history_start(r, pid)
        return self._json(200, result)
    if path == "/api/external/attachment" and access.human(pid):
        try:
            message, index = int(q["message"][0]), int(q["index"][0])
        except (KeyError, ValueError):
            return self._json(400, {"error": "缺少有效的附件编号"})
        attachment = r.shared_attachment(pid, message, index)
        if attachment and attachment["url"].startswith("/files/"):
            return self._serve_file(attachment["url"][len("/files/"):], private_share=True)
        return self._json(404, {"error": "附件不存在或未分享给你"})
    return self._json(404, {"error": "unknown endpoint"})


def _mcp(self: "Handler"):
    origin = self.headers.get("Origin")
    if origin and not re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", origin):
        return self._json(403, {"error": "origin not allowed"})   # 防网页借浏览器打本机端口（DNS rebinding）
    n = self._length()
    if n < 0 or n > MAX_BODY * 4:
        return self._json(413, {"error": "too large"})
    body = self.rfile.read(n)
    # MCP polling is capped at 55s. Keep the shorter timeout for reading the body.
    self.connection.settimeout(70)
    code, resp = mcp.handle_http(body, self._bearer())
    if resp is None:
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return
    self._json(code, resp)


def _guard(self: "Handler", kind):
    """编辑前的钩子来问：能不能改这个文件。钥匙 = 会议室起 AI 时给的。"""
    who = R.who_by_key(self._bearer())
    n = self._length()
    if n < 0 or n > MAX_BODY * 16:
        return self._json(413, {"error": "too large"})
    try:
        data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
    except Exception:
        return self._json(400, {"error": "bad json"})
    if not isinstance(data, dict):
        return self._json(400, {"error": "bad json"})
    if who is None:   # 钥匙对不上（会议室重启过之类）：不挡，免得 AI 白白卡住
        return self._json(200, agents.guard_allow(kind))
    r = R.rooms.get(who[0])
    if r is not None and (execution.binding(r, who[1])["endpoint"] == "desktop" or execution.binding(r, who[1])["phase"] != "ready"
                          or not access.allowed(r, who[1], "work") or r.turn_revoked(who[1])
                          or (who[1] in r.turn_dispatch and r.active_member_mode(who[1]) != "work")):
        return self._json(200, {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "此成员没有干活权限"}})
    return self._json(200, agents.guard_decide(kind, r, who[1], data))




def post(self: "Handler", path):
    if path == "/mcp":
        return self._mcp()
    if path.startswith("/api/guard/"):
        return self._guard(path[len("/api/guard/"):])
    if path == "/api/post":
        return self._external_post()
    if path == "/api/external/work/request":
        data = self._read_json()
        if data is None:
            return
        requester = access.identify(self._bearer())
        r = R.rooms.get(str(data.get("room") or ""))
        if not requester or not access.human(requester) or not r or not access.allowed(r, requester, "trigger"):
            return self._json(403, {"error": "没有此会话的干活申请权限"})
        agent, task = data.get("agent"), data.get("task")
        if not isinstance(agent, str) or not isinstance(task, str) or not task.strip() or len(task.encode()) > 8192:
            return self._json(400, {"error": "请选择 Agent 并输入不超过 8 KB 的请求"})
        try:
            request_id = r.request_guest_work(requester, agent, task.strip())
        except ValueError as error:
            return self._json(409, {"error": str(error)})
        return self._json(202, {"ok": True, "request": request_id})
    if path == "/api/external/recall":
        return self._external_post(recall=True)
    if path.startswith("/api/external/member/"):
        data = self._read_json()
        if data is None:
            return
        key = self._bearer()
        pid = members.authenticated_member(key, data)
        if not pid:
            return self._json(401, {"error": "接入密钥无效"})
        try:
            action = path.rsplit("/", 1)[1]
            if action in {"receive", "standby"}:
                self.connection.settimeout(70)
            result = members.handle(pid, key, action, data)
            if not key.startswith("worker_"):
                connections.seen(pid, key, "member", data.get("device"))
            return self._json(200, result)
        except members.MemberError as e:
            return self._json(e.code, {"error": str(e)})
    if path == "/api/external/hello":
        data = self._read_json()
        if data is None:
            return
        key = self._bearer()
        pid = access.identify(key)
        if not pid:
            return self._json(401, {"error": "接入密钥无效或已撤销"})
        connections.seen(pid, key, "web" if data.get("client") == "AI Bridge 网页" else "http", data.get("client"))
        return self._json(200, {"ok": True, "contact": registry.public(registry.get(pid))})
    return self._send(404, b"not found", "text/plain")
