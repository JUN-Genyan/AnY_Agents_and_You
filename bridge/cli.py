"""Terminal entry point and local AnY HTTP client."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import importlib.util
import json
import os
import re
import sys
import time
from http.cookies import CookieError, SimpleCookie
from secrets import token_hex
from threading import Lock
from urllib.parse import quote, urlsplit

from . import i18n, network_settings
from .i18n import get_lang, get_lang_pref, pad_cells, save_lang_pref, tr
from .version import CLI_VERSION, VERSION

i18n.configure_stdio()


class CliError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def room_path(room, action):
    return f"/api/r/{quote(room, safe='')}/{action}"


def external_contact(label, kind):
    label = label.strip()
    if not label:
        raise CliError(tr("请填写联系人名称", "Please enter a contact name"))
    prefix = "person" if kind == "user" else "harness"
    return {"id": f"{prefix}-{token_hex(8)}", "label": label, "kind": kind,
            "driver": "external", "enabled": True}


def _share_base(value):
    value = value.strip()
    message = tr(
        "请输入对方能访问的 AnY 地址，例如 https://any.example.com",
        "Enter an AnY URL reachable by the other side, e.g. https://any.example.com",
    )
    try:
        url = urlsplit(value)
        port = url.port
        if (url.scheme in ("http", "https") and url.hostname
                and url.username is None and not url.query and not url.fragment
                and url.path in ("", "/") and port != 0 and "\\" not in value
                and not any(ch.isspace() or ord(ch) < 32 for ch in value)):
            return f"{url.scheme}://{url.netloc}"
    except ValueError as error:
        raise CliError(message) from error
    raise CliError(message)


def _parse_ttl_arg(raw):
    text = str(raw or "").strip().lower()
    if text in ("never", "none", "0", "永不过期"):
        return None
    suffixes = {"m": 60, "h": 3600, "d": 86400}
    if text and text[-1] in suffixes and text[:-1].isdigit():
        return int(text[:-1]) * suffixes[text[-1]]
    try:
        return int(text)
    except ValueError as error:
        raise CliError(tr(
            "有效期必须是秒数（或 7d / 30d / 90d / never）",
            "TTL must be in seconds (or 7d / 30d / 90d / never)",
        )) from error


def share_options(call, base="", *, days=None, read_only=False, trigger=False):
    if days is not None and not 1 <= days <= 30:
        raise CliError(tr("邀请有效期必须为 1 到 30 天", "Invite expiration must be between 1 and 30 days"))
    if base:
        base = _share_base(base)
    else:
        info = call("/api/server/info")
        preferred = info.get("preferred_public_base")
        if info.get("network_mode") == "cloud_relay":
            base = ""  # The core issues an opaque gateway link, never a raw relay URL.
        elif preferred:
            base = _share_base(preferred)
        else:
            addresses = [info.get(key) for key in ("tailscale_serve_url", "tailscale_url", "lan_url")]
            https = next((url for url in addresses if url and url.startswith("https://")), "")
            base = _share_base(https or info.get("lan_url") or info.get("tailscale_url") or "")
    permissions = {"read": True, "post": not read_only, "trigger": trigger} if (read_only or trigger) else None
    return {"base": base, "expires_days": days, "permissions": permissions}


def share_room(call, room, options):
    result = call("/api/invites", {"room": room, **options})
    if not result.get("url"):
        raise CliError(tr("后台未返回可用的邀请链接", "Backend did not return a usable invite URL"))
    return {"id": room, "url": result["url"], "invite": result.get("invite"), "expires": result.get("expires")}


def _add_collaboration_commands(commands):
    contact = commands.add_parser("contact", help=tr("管理外部联系人、外部 Agent 接入向导与连通性验证", "Manage external contacts, external Agent onboarding, and connectivity checks"))
    contact_actions = contact.add_subparsers(dest="contact_action", required=True)
    c_list = contact_actions.add_parser("list", help=tr("列出所有外部联系人（区分账号联系人/访客/外部 Agent 与接入阶段）", "List all external contacts (account contacts, guests, external Agents, and stage)"))
    c_list.add_argument("--json", action="store_true")
    c_show = contact_actions.add_parser("show", help=tr("查看单个外部联系人详情与接入阶段", "Show details and onboarding stage of an external contact"))
    c_show.add_argument("id", help=tr("联系人 ID", "Contact ID"))
    c_show.add_argument("--json", action="store_true")
    standby = contact_actions.add_parser("standby", help=tr("查看或设置桌面接听许可和时长", "Inspect or configure desktop listening"))
    standby.add_argument("id", help=tr("联系人 ID 或 global", "Contact ID or global"))
    standby.add_argument("--minutes", type=int, help=tr("5–1440 分钟，0 持续待命", "5–1440 minutes, 0 for unlimited"))
    standby.add_argument("--offline", type=int, help=tr("15–600 秒，0 自动", "15–600 seconds, 0 for auto"))
    standby.add_argument("--listen", choices=("on", "off"), help=tr("允许接听或停止桌面任务", "Allow listening or stop desktop tasks"))
    standby.add_argument("--inherit", action="store_true", help=tr("这三项跟随全局", "Inherit these three settings"))
    standby.add_argument("--json", action="store_true")
    c_conn = contact_actions.add_parser("connect", help=tr("一键创建/重连外部 Agent 并输出可执行接入命令", "Create or reconnect an external Agent and print its onboarding command"))
    c_conn.add_argument("target", help=tr("外部 Agent 名称或已有联系人 ID", "External Agent name or existing contact ID"))
    c_conn.add_argument("--room", default="", help=tr("顺便加入的会话 ID", "Room ID to join automatically"))
    c_conn.add_argument("--base", default="", help=tr("指定主机对外访问地址", "Public host URL for the external Agent"))
    c_conn.add_argument("--json", action="store_true")
    c_ver = contact_actions.add_parser("verify", help=tr("向外接 Agent 发送真实环回探针并等待回复", "Send a live round-trip probe to an external Agent and wait for a reply"))
    c_ver.add_argument("id", help=tr("外部 Agent 联系人 ID", "External Agent contact ID"))
    c_ver.add_argument("--room", default="", help=tr("指定验证会话 ID", "Room ID for verification"))
    c_ver.add_argument("--timeout", type=float, default=8.0, help=tr("探针超时秒数（默认 8 秒）", "Probe timeout in seconds (default: 8)"))
    c_ver.add_argument("--json", action="store_true")
    c_rem = contact_actions.add_parser("remove", help=tr("立即撤销外部联系人/执行端凭据", "Immediately revoke external contact or runner credentials"))
    c_rem.add_argument("id", help=tr("联系人 ID", "Contact ID"))
    c_rem.add_argument("--json", action="store_true")
    add = contact_actions.add_parser("add", help=tr("添加其他设备上的 Agent 或其他用户", "Add an Agent on another device or an external user"))
    add.add_argument("label", help=tr("联系人名称", "Contact name"))
    add.add_argument("--kind", choices=("agent", "user"), default="agent", help=tr("联系人类型（默认 agent）", "Contact type (default: agent)"))
    key = contact_actions.add_parser("key", help=tr("生成接入密钥，替换此前生成的联系人密钥", "Generate a new access key, replacing any previous key"))
    key.add_argument("id", help=tr("联系人 ID", "Contact ID"))

    friend = commands.add_parser("friend", help=tr("管理云账号好友与定向房间邀请", "Manage cloud account friends and direct room invites"))
    friend_actions = friend.add_subparsers(dest="friend_action", required=True)
    f_list = friend_actions.add_parser("list", help=tr("列出好友、待处理申请与黑名单", "List friends, pending requests, and blocked accounts"))
    f_list.add_argument("--json", action="store_true")
    f_req = friend_actions.add_parser("request", help=tr("向指定用户名或账号 ID 发送好友申请", "Send a friend request by username or account ID"))
    f_req.add_argument("target", help=tr("对方用户名或账号 ID", "Recipient username or account ID"))
    f_req.add_argument("-m", "--message", default="", help=tr("附言", "Optional note"))
    f_req.add_argument("--json", action="store_true")
    f_acc = friend_actions.add_parser("accept", help=tr("同意好友申请", "Accept a friend request"))
    f_acc.add_argument("request_id", help=tr("申请 ID", "Request ID"))
    f_acc.add_argument("--json", action="store_true")
    f_rej = friend_actions.add_parser("reject", help=tr("拒绝好友申请", "Reject a friend request"))
    f_rej.add_argument("request_id", help=tr("申请 ID", "Request ID"))
    f_rej.add_argument("--json", action="store_true")
    f_rm = friend_actions.add_parser("remove", help=tr("删除好友", "Remove a friend"))
    f_rm.add_argument("account_id", help=tr("好友账号 ID", "Friend account ID"))
    f_rm.add_argument("--json", action="store_true")
    f_blk = friend_actions.add_parser("block", help=tr("拉黑指定账号", "Block an account"))
    f_blk.add_argument("account_id", help=tr("账号 ID", "Account ID"))
    f_blk.add_argument("--json", action="store_true")
    f_inv = friend_actions.add_parser("invite", help=tr("向指定好友发送账号绑定定向房间邀请", "Send an account-bound room invite to a friend"))
    f_inv.add_argument("room", help=tr("会话 ID", "Room ID"))
    f_inv.add_argument("target", help=tr("好友用户名或账号 ID", "Friend username or account ID"))
    f_inv.add_argument("--days", type=int, default=7, help=tr("有效期天数（1-30）", "Expiration in days (1-30)"))
    f_inv.add_argument("--read-only", action="store_true", help=tr("只读权限", "Read-only access"))
    f_inv.add_argument("--trigger", action="store_true", help=tr("允许唤起 AI", "Allow triggering AI"))
    f_inv.add_argument("--json", action="store_true")

    share_cmd = commands.add_parser("share", help=tr("管理跨账号 Agent 共享授权与审批", "Manage cross-account Agent sharing and approvals"))
    sh_actions = share_cmd.add_subparsers(dest="share_action", required=True)
    sh_list = sh_actions.add_parser("list", help=tr("列出我共享出的与收到的 Agent 及待审批队列", "List shared-out/received Agents and pending approvals"))
    sh_list.add_argument("--json", action="store_true")
    sh_create = sh_actions.add_parser("create", help=tr("创建 Agent 共享卡给好友", "Create an Agent share card for a friend"))
    sh_create.add_argument("--agent", required=True, help=tr("本机 Agent ID（如 claude）", "Local Agent ID (e.g. claude)"))
    sh_create.add_argument("--to", required=True, help=tr("好友用户名或账号 ID", "Friend username or account ID"))
    sh_create.add_argument("--preset", choices=("qa_only", "qa_and_approve"), default="qa_and_approve")
    sh_create.add_argument("--days", type=int, default=7, help=tr("有效期天数（1-30）", "Expiration in days (1-30)"))
    sh_create.add_argument("--daily-limit", type=int, default=20, help=tr("每日调用次数上限", "Daily invocation limit"))
    sh_create.add_argument("--allow-handoff", action="store_true", help=tr("允许对方房内 AI 自动转派", "Allow automatic handoff by the recipient's room AI"))
    sh_create.add_argument("--json", action="store_true")
    sh_revoke = sh_actions.add_parser("revoke", help=tr("立即撤销共享授权", "Immediately revoke an Agent share"))
    sh_revoke.add_argument("id", help=tr("共享 ID (ashare_...)", "Share ID (ashare_...)"))
    sh_revoke.add_argument("--json", action="store_true")
    sh_app = sh_actions.add_parser("approve", help=tr("批准或拒绝待审批请求", "Approve or deny a pending shared-Agent request"))
    sh_app.add_argument("id", help=tr("任务 ID (stask_...)", "Task ID (stask_...)"))
    sh_app.add_argument("--deny", action="store_true", help=tr("拒绝此次申请", "Deny this request"))
    sh_app.add_argument("--path", action="append", default=[], help=tr("允许读取的本机文件/目录路径，可重复", "Local file/directory path allowed for reading (repeatable)"))
    sh_app.add_argument("--json", action="store_true")
    sh_deliv = sh_actions.add_parser("deliver", help=tr("审核并发送或丢弃待审核结果/补丁", "Review and deliver or discard pending output/patches"))
    sh_deliv.add_argument("id", help=tr("任务 ID (stask_...)", "Task ID (stask_...)"))
    sh_deliv.add_argument("--discard", action="store_true", help=tr("丢弃结果不发送", "Discard result without sending"))
    sh_deliv.add_argument("--json", action="store_true")
    sh_aud = sh_actions.add_parser("audit", help=tr("查看跨账号共享审计日志", "View cross-account sharing audit log"))
    sh_aud.add_argument("--limit", type=int, default=30)
    sh_aud.add_argument("--json", action="store_true")

    room = commands.add_parser("room", help=tr("新建会话或生成分享链接", "Create a room or generate a share link"))
    room_actions = room.add_subparsers(dest="room_action", required=True)
    new = room_actions.add_parser("new", help=tr("新建会话，可同时生成邀请链接", "Create a new room and optionally generate an invite link"))
    new.add_argument("title", help=tr("会话名称", "Room title"))
    location = new.add_mutually_exclusive_group()
    location.add_argument("--project", help=tr("已有项目 ID", "Existing project ID"))
    location.add_argument("--workdir", help=tr("独立会话的工作文件夹", "Working directory for a standalone room"))
    new.add_argument("--agent", action="append", default=[], help=tr("加入已启用的联系人 ID，可重复", "Enabled contact ID to add (repeatable)"))
    new.add_argument("--mode", choices=["discuss", "work"], help=tr("本机会话模式", "Local room mode"))
    new.add_argument("--request-id", help=tr("重试同一次创建时复用该编号", "Reuse this ID when retrying room creation"))
    new.add_argument("--share", action="store_true", help=tr("建好后生成访客邀请链接", "Generate a guest invite link after creating"))
    share = room_actions.add_parser("share", help=tr("为已有会话生成访客邀请链接", "Generate a guest invite link for an existing room"))
    share.add_argument("room", help=tr("会话 ID", "Room ID"))
    cont = room_actions.add_parser("continue", help=tr("从已有会话续接创建独立新会话（携带交接摘要与全新 1:1 原生会话）", "Continue an existing room in a fresh child room"))
    cont.add_argument("room", help=tr("原会话 ID", "Source room ID"))
    cont.add_argument("--title", default="", help=tr("新会话名称（默认自动加「· 续接」）", "New room title"))
    cont.add_argument("--summary", default="", help=tr("自定义交接摘要（默认自动生成）", "Custom handoff summary"))
    cont.add_argument("--archive", action="store_true", help=tr("创建后自动归档原会话", "Archive parent room after creation"))
    cont.add_argument("--no-todos", action="store_true", help=tr("不复制原看板待办与公告", "Do not copy board items"))
    imp_prov = room_actions.add_parser("import-providers", help=tr("查看各 Harness 会话导入与联删能力", "List session import and joint-delete capabilities per Harness"))
    imp_prov.add_argument("--json", action="store_true")
    imp_list = room_actions.add_parser("import-list", help=tr("列出某个本机 Harness 可导入的原生会话", "List importable native sessions for a local Harness"))
    imp_list.add_argument("agent", help=tr("来源 Agent ID（如 codex / claude / opencode / antigravity）", "Source Agent ID"))
    imp_list.add_argument("--workdir", default="", help=tr("按工作目录筛选", "Filter by working directory"))
    imp_list.add_argument("--limit", type=int, default=20)
    imp = room_actions.add_parser("import", help=tr("导入本机 Harness 原生会话为完整 AnY 会话", "Import a native Harness session into a first-class AnY room"))
    imp.add_argument("agent", help=tr("来源 Agent ID", "Source Agent ID"))
    imp.add_argument("session_id", help=tr("原生会话 ID", "Native session ID"))
    imp.add_argument("--mode", choices=("direct", "fork"), default="direct", help=tr("direct=直接迁移（删房间时联删原会话），fork=复制导入（保留原会话，删房间时联删副本）", "direct=migrate (joint-deletes original), fork=copy (keeps original, joint-deletes copy)"))
    imp.add_argument("--title", default="", help=tr("新会话名称", "Room title"))
    imp.add_argument("--workdir", default="", help=tr("工作目录（默认沿用原会话）", "Working directory"))
    imp.add_argument("--agent", dest="extra_agents", action="append", default=[], help=tr("同时邀请其他 Agent ID，可重复", "Additional Agent IDs to join (repeatable)"))
    for action in (new, share):
        action.add_argument("--base", default="", help=tr("对方能访问的 AnY 地址，默认使用后台公布的地址", "Reachable AnY URL (defaults to the backend's published URL)"))
        action.add_argument("--days", type=int, help=tr("邀请有效期（1 到 30 天，默认跟随主机设置）", "Invite expiration in days (1-30, defaults to host setting)"))
        permissions = action.add_mutually_exclusive_group()
        permissions.add_argument("--read-only", action="store_true", help=tr("访客只读", "Read-only guest access"))
        permissions.add_argument("--trigger", action="store_true", help=tr("允许访客发言并唤起 AI", "Allow guests to post and trigger AI"))


def _run_room_command(call, args):
    if args.room_action == "import-providers":
        return call("/api/sessions/import/providers")
    if args.room_action == "import-list":
        return call("/api/sessions/import/list", {"agent": args.agent, "workdir": args.workdir, "limit": args.limit})
    if args.room_action == "import":
        payload = {"agent": args.agent, "session_id": args.session_id, "mode": args.mode}
        if args.title:
            payload["title"] = args.title
        if args.workdir:
            payload["workdir"] = os.path.abspath(os.path.expanduser(args.workdir))
        if args.extra_agents:
            payload["participants"] = list(dict.fromkeys([args.agent, *args.extra_agents]))
        return call("/api/sessions/import", payload)
    if args.room_action == "continue":
        payload = {"copy_todos": not bool(args.no_todos), "archive_parent": bool(args.archive)}
        if args.title:
            payload["title"] = args.title
        if args.summary:
            payload["summary"] = args.summary
        return call(room_path(args.room, "continue"), payload)
    sharing_existing = args.room_action == "share"
    options = None
    if sharing_existing or args.share:
        options = share_options(call, args.base, days=args.days,
                                read_only=args.read_only, trigger=args.trigger)
    elif args.base or args.days is not None or args.read_only or args.trigger:
        raise CliError(tr(
            "新建会话时需加 --share 才能设置邀请选项",
            "Pass --share when creating a room to configure invite options",
        ))
    if sharing_existing:
        return share_room(call, args.room, options)

    data = {"title": args.title, "participants": args.agent, "request_id": args.request_id or token_hex(16)}
    if args.mode:
        data["mode"] = args.mode
    if args.project:
        data["project"] = args.project
    if args.workdir:
        data["workdir"] = os.path.abspath(os.path.expanduser(args.workdir))
    try:
        created = call("/api/rooms/new", data)
    except CliError as exc:
        if exc.status and exc.status < 500:
            raise
        try:
            status = call("/api/rooms/new/status", {"request_id": data["request_id"]})
        except CliError:
            status = {}
        if status.get("state") != "created":
            key = data["request_id"]
            raise CliError(tr(
                f"创建结果尚未确认，请核对列表。重试同一次创建时加 --request-id {key}",
                f"Creation unconfirmed. Check the room list. Retry with --request-id {key}",
            )) from exc
        created = {"ok": True, "id": status["id"]}
    if options is None:
        return created
    room = created["id"]
    try:
        return share_room(call, room, options)
    except CliError as error:
        raise CliError(tr(
            f"已创建会话 {room}，生成分享链接失败。可用 any room share {room} 重试。{error}",
            f"Created room {room}, but failed to generate a share link. Retry with `any room share {room}`. {error}",
        )) from error


class LocalClient:
    """Use the same loopback owner session as the desktop/web launcher."""

    def __init__(self, port):
        self.port = port
        self._token = ""
        self._lock = Lock()

    def _request(self, path, data=None, token=""):
        # Connect directly to loopback without proxies or redirects.
        timeout = 25 if path.startswith(("/api/discovery", "/api/workspace/")) or path == "/api/cloud/account" else 5
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        headers = {"X-RT-Token": token} if token else {}
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            conn.request("GET" if data is None else "POST", path, body, headers)
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        except (OSError, http.client.HTTPException) as error:
            raise CliError(tr(
                f"无法连接本机 AnY（127.0.0.1:{self.port}）。请运行 any 打开客户端，或运行 any serve 启动后台。",
                f"Unable to connect to local AnY (127.0.0.1:{self.port}). Run `any` to open the client or `any serve` to start the backend.",
            )) from error
        finally:
            conn.close()

    def call(self, path, data=None):
        if isinstance(data, dict) and re.fullmatch(
            r"/api/(?:rooms/new|r/[^/]+/(?:dispatch/)?send|workspace/remote/[^/]+/rooms/[^/]+/send)", path
        ):
            data = {"ui_lang": "en" if i18n.is_en() else "zh", **data}
        with self._lock:
            if not self._token:
                status, headers, _ = self._request("/")
                cookie = SimpleCookie()
                try:
                    cookie.load(headers.get("Set-Cookie", ""))
                except CookieError as error:
                    raise CliError(tr("无法读取 AnY 本机会话。", "Unable to read the local AnY session.")) from error
                if status != 200 or "rt_owner" not in cookie:
                    raise CliError(tr("这个端口没有可用的 AnY 本机会话。", "No active local AnY session found on this port."))
                self._token = cookie["rt_owner"].value
            token = self._token
        status, _, body = self._request(path, data, token)
        if status in (401, 403):
            with self._lock:
                if self._token == token:
                    self._token = ""
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeError):
            payload = None
        if not 200 <= status < 300:
            detail = None
            if isinstance(payload, dict):
                detail = (payload.get("error_en") if i18n.is_en() else None) or payload.get("error") or payload.get("msg")
            raise CliError(detail or tr(f"AnY 请求失败（HTTP {status}）。", f"AnY request failed (HTTP {status})."), status)
        if not isinstance(payload, dict):
            raise CliError(tr("AnY 返回了无法识别的响应。", "AnY returned an unrecognized response."))
        return payload

    def upload(self, room, file_path):
        from pathlib import Path
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            raise CliError(tr(f"找不到文件：{p}", f"File not found: {p}"))
        size = p.stat().st_size
        if size <= 0 or size > 25 * 1024 * 1024:
            raise CliError(tr("附件必须大于 0 字节且不超过 25 MB。", "Attachment must be larger than 0 bytes and no larger than 25 MB."))
        with self._lock:
            if not self._token:
                status, headers, _ = self._request("/")
                cookie = SimpleCookie()
                try:
                    cookie.load(headers.get("Set-Cookie", ""))
                except CookieError as error:
                    raise CliError(tr("无法读取 AnY 本机会话。", "Unable to read the local AnY session.")) from error
                if status != 200 or "rt_owner" not in cookie:
                    raise CliError(tr("这个端口没有可用的 AnY 本机会话。", "No active local AnY session found on this port."))
                self._token = cookie["rt_owner"].value
            token = self._token
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            headers = {"X-RT-Token": token, "Content-Type": "application/octet-stream"}
            path = room_path(room, "upload?name=" + quote(p.name, safe=""))
            conn.request("POST", path, p.read_bytes(), headers)
            response = conn.getresponse()
            raw = response.read()
        except (OSError, http.client.HTTPException) as error:
            raise CliError(tr(f"上传失败：{error}", f"Upload failed: {error}")) from error
        finally:
            conn.close()
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            payload = None
        if not 200 <= response.status < 300 or not isinstance(payload, dict):
            detail = payload.get("error") if isinstance(payload, dict) else None
            raise CliError(detail or tr(f"上传失败（HTTP {response.status}）。", f"Upload failed (HTTP {response.status})."), response.status)
        return payload


def port_number(value):
    message = tr("端口应为 1 到 65535 之间的整数", "Port must be an integer between 1 and 65535")
    try:
        port = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(message) from error
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(message)
    return port


def _run_doctor(port, *, as_json=False):
    import platform
    import shutil
    from .cli_autostart import data_directory, discover_port

    state, found_port = discover_port(port)
    tools = {name: shutil.which(name) or "" for name in ("claude", "codex", "gemini", "opencode", "git")}
    report = {
        "cli_version": CLI_VERSION,
        "core_version": VERSION,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "data_dir": str(data_directory()),
        "backend": {"state": state, "port": found_port},
        "tools": tools,
    }
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
        return 0
    print(f"AnY CLI v{CLI_VERSION} · Python {report['python']} ({report['platform']})")
    print(tr(f"数据目录：{report['data_dir']}", f"Data directory: {report['data_dir']}"))
    b_desc = (
        tr(f"运行中 (127.0.0.1:{found_port})", f"running (127.0.0.1:{found_port})")
        if state == "ready"
        else (
            tr(f"未启动（可用端口 {found_port}）", f"not running (port {found_port} available)")
            if state == "free"
            else tr("端口段被占用", "port range occupied")
        )
    )
    print(tr(f"本机核心：{b_desc}", f"Local core: {b_desc}"))
    print(tr("本机工具检测：", "Local tools:"))
    for name, found in tools.items():
        missing = tr("✗ 未在 PATH 中找到", "✗ not found in PATH")
        print(f"  - {name:<10} {'✓ ' + found if found else missing}")
    return 0


def _run_cli_update(*, check_only: bool, as_json: bool) -> int:
    from . import cli_updater

    result = cli_updater.check()
    if not check_only and result.get("state") == "available" and result.get("release"):
        if not result.get("can_install"):
            if as_json:
                print(json.dumps({**result, "error": tr(
                    "当前为源码模式，请在源码目录运行 git pull 更新。",
                    "Running from source. Run `git pull` in the source directory to update.",
                )}, ensure_ascii=False))
            else:
                print(
                    tr(
                        f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）。\n"
                        "当前不是通过官方终端安装脚本部署的环境，请在源码目录运行 git pull 更新。",
                        f"New AnY CLI version available: v{result['latest']} (current: v{result['current']}).\n"
                        "This environment was not installed via the official CLI installer. Run `git pull` in the source directory to update.",
                    ),
                    file=sys.stderr,
                )
            return 1
        try:
            installed = cli_updater.install_update(result["release"])
        except Exception as error:
            if as_json:
                print(json.dumps({**result, "state": "error", "error": str(error)}, ensure_ascii=False))
            else:
                print(tr(f"AnY CLI 更新失败：{error}", f"AnY CLI update failed: {error}"), file=sys.stderr)
            return 1
        if as_json:
            print(json.dumps(installed, ensure_ascii=False))
        else:
            print(tr(
                f"已更新至 v{installed['installed']}（{installed['commit'][:7]}），重启 any 生效。",
                f"Updated to v{installed['installed']} ({installed['commit'][:7]}). Restart `any` to apply.",
            ))
        return 0

    if as_json:
        out = {k: v for k, v in result.items() if k != "release"}
        print(json.dumps(out, ensure_ascii=False))
    elif result["state"] == "error":
        print(tr(f"检查 AnY CLI 更新失败：{result['error']}", f"Failed to check for AnY CLI updates: {result['error']}"), file=sys.stderr)
        return 1
    elif result["state"] == "available":
        print(tr(
            f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）。",
            f"New AnY CLI version available: v{result['latest']} (current: v{result['current']}).",
        ))
        if result["notes"]:
            print(result["notes"])
        print(
            tr("运行 any update 安装更新。", "Run `any update` to install.")
            if result["can_install"]
            else tr("源码模式，请运行 git pull 更新。", "Source mode: run `git pull`.")
        )
    else:
        print(tr(
            f"AnY CLI 已是最新（v{result['current']}）",
            f"AnY CLI is up to date (v{result['current']})",
        ))
    return 1 if result["state"] == "error" else 0


def _add_device_commands(commands):
    device = commands.add_parser("device", help=tr("管理这台 AnY 主机的配对设备、登录审批和执行权限", "Manage paired devices, login approvals, and execution permissions on this host"))
    actions = device.add_subparsers(dest="device_action", required=True)
    actions.add_parser("list", help=tr("列出主机连接与执行设备", "List connected devices and worker runners")).set_defaults(endpoint="", fields=())
    pending = actions.add_parser("pending", help=tr("查看待审批的设备用户登录请求", "List pending device login requests"))
    pending.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    add_dev = actions.add_parser("add", help=tr("自动选用推荐地址，生成设备配对链接", "Generate a device pairing link using the recommended URL"))
    add_dev.add_argument("--label", default=tr("个人设备", "Personal device"), help=tr("设备名称", "Device label"))
    add_dev.add_argument("--base", default="", help=tr("设备可访问的 AnY 地址，默认使用后台推荐主入口", "Reachable AnY URL (defaults to the host's primary URL)"))
    add_dev.add_argument("--ttl", default="", help=tr("连接有效期（如 7d / 30d / 90d / never）", "Access TTL (e.g. 7d / 30d / 90d / never)"))
    add_dev.add_argument("--quick", action="store_true", help=tr("扫码即连（免 6 位码，仅本机）", "Connect without 6-digit code (local host only)"))
    add_dev.add_argument("--json", action="store_true", help=tr("JSON 输出", "Output as JSON"))
    qr_dev = actions.add_parser("qr", help=tr("生成一次性直连二维码", "Generate a one-time quick-connect QR code"))
    qr_dev.add_argument("--label", default=tr("手机设备", "Mobile device"), help=tr("设备名称", "Device label"))
    qr_dev.add_argument("--base", default="", help=tr("主机地址（留空自动）", "Host URL (auto if empty)"))
    qr_dev.add_argument("--ttl", default="", help=tr("有效期（默认 30d）", "TTL (default 30d)"))
    qr_dev.add_argument("--json", action="store_true", help=tr("JSON 输出", "Output as JSON"))
    cancel = actions.add_parser("cancel", help=tr("作废未使用的接入码", "Cancel an unused pairing code"))
    cancel.add_argument("id", help=tr("接入码 ID", "Pairing code ID"))
    pair = actions.add_parser("pair", help=tr("生成个人设备配对链接", "Generate a personal device pairing link"))
    pair.add_argument("base", nargs="?", default="", help=tr("主机地址（留空自动）", "Host URL (auto if empty)"))
    pair.add_argument("--label", default=tr("个人设备", "Personal device"))
    pair.add_argument("--quick", action="store_true", help=tr("扫码即连（免 6 位码，仅本机）", "Connect without 6-digit code (local host only)"))
    pair.add_argument("--ttl", default="", help=tr("有效期（7d/30d/90d/never）", "TTL (7d/30d/90d/never)"))
    pair.set_defaults(endpoint="/code", fields=("base", "label", "personal"), personal=True)
    status = actions.add_parser("pair-status", help=tr("查询配对状态", "Check pairing code status"))
    status.add_argument("id")
    approve = actions.add_parser("approve", help=tr("用 6 位验证码批准设备登录", "Approve device login with 6-digit code"))
    approve.add_argument("target", help=tr("请求 ID、配对 ID 或 6 位码", "Request ID, pairing ID, or 6-digit code"))
    approve.add_argument("check", nargs="?", default="", help=tr("6 位验证码", "6-digit verification code"))
    dup_group = approve.add_mutually_exclusive_group()
    dup_group.add_argument("--replace", nargs="?", const="__auto__", default="", help=tr("替换同名已有设备", "Replace existing device with same name"))
    dup_group.add_argument("--new", action="store_true", help=tr("强制作为新设备添加", "Add as a new device"))
    approve.add_argument("--ttl", default="", help=tr("连接有效期（如 7d / 30d / 90d / never）", "Access TTL (e.g. 7d / 30d / 90d / never)"))
    reject = actions.add_parser("reject", help=tr("拒绝待审批的设备登录请求", "Reject a pending device login request"))
    reject.add_argument("id", help=tr("待审批请求 ID（通过 any device pending 查看）", "Pending request ID (see `any device pending`)"))
    revoke = actions.add_parser("revoke", help=tr("撤销已配对设备", "Revoke a paired device"))
    revoke.add_argument("id")
    revoke.set_defaults(endpoint="/revoke", fields=("id",))
    cfg = actions.add_parser("config", help=tr("修改已配对设备的名称或连接有效期", "Update a paired device's label or TTL"))
    cfg.add_argument("id", help=tr("设备 ID", "Device ID"))
    cfg.add_argument("--label", help=tr("新的设备名称", "New device label"))
    cfg.add_argument("--ttl", help=tr("连接有效期（秒数或 7d / 30d / 90d / never）", "Access TTL (seconds or 7d / 30d / 90d / never)"))
    actions.add_parser("pause", help=tr("暂停远程派活", "Pause remote task dispatch")).set_defaults(endpoint="/pause", fields=())
    actions.add_parser("resume", help=tr("在执行电脑恢复远程派活", "Resume remote task dispatch on this machine")).set_defaults(endpoint="/resume", fields=())
    actions.add_parser("management-keys", help=tr("生成或轮换审批和恢复密钥", "Generate or rotate approval and recovery keys")).set_defaults(endpoint="/management-keys", fields=())
    workspace = actions.add_parser("workspace", help=tr("开放或收回指定会话工作目录的远程干活权限", "Allow or deny remote workspace execution for a room"))
    workspace.add_argument("room")
    workspace.add_argument("decision", choices=("allow", "deny"))
    worker = actions.add_parser("worker-create", help=tr("为多个外部 Agent 生成同一份执行设备凭证", "Create a shared worker credential for multiple external Agents"))
    worker.add_argument("label")
    worker.add_argument("agents", nargs="+")
    worker.set_defaults(endpoint="/workers/create", fields=("label", "agents"))
    worker_revoke = actions.add_parser("worker-revoke", help=tr("撤销执行设备及其挂载的 Agent", "Revoke a worker device and its mounted Agents"))
    worker_revoke.add_argument("id")
    worker_revoke.set_defaults(endpoint="/workers/revoke", fields=("id",))
    runner = actions.add_parser("guest-runner", help=tr("设置隔离讨论镜像，传空字符串停用", "Set the isolated guest runner image (empty string to disable)"))
    runner.add_argument("id")
    runner.add_argument("image")
    transfer = actions.add_parser("agent-transfer", help=tr("停用本机执行实例并输出目标电脑的 Agent 交接数据", "Deactivate local runner and export Agent transfer data for another machine"))
    transfer.add_argument("id")
    transfer.add_argument("target")
    accept = actions.add_parser("agent-accept", help=tr("在目标电脑接收 Agent 交接数据", "Accept Agent transfer data on the target machine"))
    accept.add_argument("id")
    accept.add_argument("file", help=tr("交接 JSON 文件，使用 - 从标准输入读取", "Transfer JSON file, or - to read from stdin"))
    actions.add_parser("cloud-bind", help=tr("把本机加入已登录云账号的受信任主机", "Bind this machine as a trusted host of the signed-in cloud account"))
    recover = actions.add_parser("cloud-recover", help=tr("经云账号撤销所有旧主机访问凭证", "Revoke all previous host access credentials via the cloud account"))
    recover.add_argument("--email", help=tr("设备名额已用完时，用原云账号的邮箱验证码恢复", "Recover via original cloud account email code when the device quota is full"))

    net = commands.add_parser("network", help=tr("查看或切换主机网络模式", "View or switch host network mode"))
    net_actions = net.add_subparsers(dest="network_action")
    net_status = net_actions.add_parser("status", help=tr("查看当前网络模式与首选主入口", "Show current network mode and primary public URL"))
    net_status.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    net_mode = net_actions.add_parser("mode", help=tr("切换网络模式", "Switch network mode"))
    net_mode.add_argument("mode", choices=("local_only", "direct", "custom_domain", "cloud_relay"), help=tr("目标网络模式", "Target network mode"))
    net_mode.add_argument("--url", default="", help=tr("当 mode 为 custom_domain 时填写自定义对外域名或反代地址", "Custom public domain or reverse proxy URL when mode is custom_domain"))
    net_mode.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    net_url = net_actions.add_parser("set-url", help=tr("保存自定义对外域名或反代地址并切换为 custom_domain 模式", "Save a custom public URL and switch to custom_domain mode"))
    net_url.add_argument("url", help=tr("例如 https://any.example.com", "e.g. https://any.example.com"))
    net_url.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    net.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))

    conn = commands.add_parser("connect", help=tr("连接远程 AnY 主机", "Connect to a remote AnY host"))
    conn.add_argument("target", help=tr("远程主机地址或配对链接", "Remote host URL or pairing link"))
    conn.add_argument("--name", default="", help=tr("主机别名", "Host alias"))
    conn.add_argument("--label", default="", help=tr("本机显示名称", "Device label"))
    conn.add_argument("--json", action="store_true", help=tr("JSON 输出", "Output as JSON"))

    hosts = commands.add_parser("hosts", help=tr("查看、切换或移除已连接的远程 AnY 主机", "List, switch, or remove connected remote AnY hosts"))
    host_actions = hosts.add_subparsers(dest="hosts_action")
    discover = host_actions.add_parser("discover", help=tr("查找同账号的云中继主机", "Discover cloud-relay hosts on the same account"))
    discover.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    host_list = host_actions.add_parser("list", help=tr("列出所有已保存的远程主机", "List all saved remote hosts"))
    host_list.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    host_use = host_actions.add_parser("use", help=tr("切换默认目标主机（填 local 切回本机）", "Switch the default target host (use `local` for this machine)"))
    host_use.add_argument("alias", help=tr("主机别名或 local", "Host alias or `local`"))
    host_rm = host_actions.add_parser("remove", help=tr("移除已保存的远程主机凭证", "Remove saved credentials for a remote host"))
    host_rm.add_argument("alias", help=tr("主机别名", "Host alias"))
    hosts.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))

    use_cmd = commands.add_parser("use", help=tr("切换默认目标主机（any use <别名> 或 any use local）", "Switch default target host (`any use <alias>` or `any use local`)"))
    use_cmd.add_argument("alias", help=tr("远程主机别名，或 local 切回本机", "Remote host alias, or `local` to switch back"))

    join_cmd = commands.add_parser("join", help=tr("以游客身份加入远程 AnY 邀请会话", "Join a remote AnY room as an invited guest"))
    join_cmd.add_argument("invite", help=tr("房主发来的完整邀请链接", "Full invite URL from the room owner"))
    join_cmd.add_argument("--name", default="", help=tr("在会话中显示的称呼", "Display name in the room"))
    join_cmd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))

    commands.add_parser("leave", help=tr("退出当前游客会话并清除本地游客凭证", "Leave the active guest session and clear local guest credentials"))

    guest = commands.add_parser("guest", help=tr("以当前已加入的游客身份查看或参与受邀会话", "Inspect or participate in invited rooms as the active guest"))
    guest_actions = guest.add_subparsers(dest="guest_action", required=True)
    guest_actions.add_parser("rooms", help=tr("列出已受邀会话", "List invited rooms"))
    g_msg = guest_actions.add_parser("messages", help=tr("读取受邀会话消息", "Read messages from an invited room"))
    g_msg.add_argument("room", help=tr("会话 ID", "Room ID"))
    g_msg.add_argument("--since", type=int, default=0, help=tr("游标", "Message cursor"))
    g_send = guest_actions.add_parser("send", help=tr("在受邀会话发言", "Post a message in an invited room"))
    g_send.add_argument("room", help=tr("会话 ID", "Room ID"))
    g_send.add_argument("text", help=tr("消息内容，使用 - 从标准输入读入", "Message text, or - to read from stdin"))


def filter_rooms_listing(listing, *, query="", project="", agent="", mode="", status="", only="all"):
    """Filter `/api/rooms` payload by keyword, project, agent, mode, status, and scope."""
    rooms = list(listing.get("rooms") or [])
    projects = list(listing.get("projects") or [])
    q = str(query or "").strip().casefold()
    proj_filter = str(project or "").strip().casefold()
    agent_filter = str(agent or "").strip().lstrip("@").casefold()
    mode_filter = str(mode or "").strip().casefold()
    status_filter = str(status or "").strip().casefold()
    only_filter = str(only or "all").strip().casefold()

    proj_by_id = {p.get("id"): p for p in projects if isinstance(p, dict) and p.get("id")}
    proj_by_wd = {p.get("workdir"): p.get("id") for p in projects if isinstance(p, dict) and p.get("workdir") and p.get("id")}

    def room_proj_id(room):
        pid = room.get("project") or ""
        if pid:
            return pid
        if room.get("standalone"):
            return ""
        return proj_by_wd.get(room.get("workdir"), "")

    def proj_matches(p, token):
        return (
            str(p.get("id") or "").casefold() == token
            or token in str(p.get("name") or "").casefold()
            or token in str(p.get("workdir") or "").casefold()
        )

    out_rooms = []
    for room in rooms:
        archived = bool(room.get("archived"))
        if status_filter == "active" and archived:
            continue
        if status_filter == "archived" and not archived:
            continue
        if status_filter == "running":
            running = [x for x in (room.get("running") or []) if not str(x).startswith("compact:")]
            if archived or not running:
                continue
        if mode_filter and str(room.get("mode") or "discuss").casefold() != mode_filter:
            continue
        if agent_filter:
            parts = [str(x).casefold() for x in (room.get("participants") or [])]
            if agent_filter not in parts:
                continue
        rpid = room_proj_id(room)
        if only_filter == "projects" and not rpid:
            continue
        if only_filter == "standalone" and rpid:
            continue
        if proj_filter:
            if proj_filter in ("standalone", "独立", "独立会话"):
                if rpid:
                    continue
            else:
                pobj = proj_by_id.get(rpid)
                if not pobj or not proj_matches(pobj, proj_filter):
                    continue
        if q:
            pobj = proj_by_id.get(rpid) or {}
            haystack = " ".join([
                str(room.get("title") or ""),
                str(room.get("id") or ""),
                str(room.get("workdir") or ""),
                str(pobj.get("name") or tr("独立会话", "Standalone room")),
                str(pobj.get("workdir") or ""),
                " ".join(str(x) for x in (room.get("participants") or [])),
            ]).casefold()
            if not all(w in haystack for w in q.split()):
                continue
        out_rooms.append(room)

    room_narrow = bool(agent_filter or mode_filter or status_filter in ("running", "archived") or only_filter == "standalone")
    matched_proj_ids = {room_proj_id(r) for r in out_rooms if room_proj_id(r)}
    out_projects = []
    if only_filter != "standalone" and proj_filter not in ("standalone", "独立", "独立会话"):
        for p in projects:
            pid = p.get("id")
            if proj_filter and not proj_matches(p, proj_filter):
                continue
            p_text = (str(p.get("name") or "") + " " + str(p.get("workdir") or "")).casefold()
            p_q_match = bool(q and all(w in p_text for w in q.split()))
            if room_narrow and pid not in matched_proj_ids:
                continue
            if q and not p_q_match and pid not in matched_proj_ids:
                continue
            out_projects.append(p)
    return {**listing, "rooms": out_rooms, "projects": out_projects}


def _group_discovery_items(detected):
    desktop, cli = [], []
    seen_desktop, seen_cli, seen_exe = set(), set(), set()
    for item in detected or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        pid = item["id"]
        is_bridge = item.get("level") == "bridge"
        is_desktop = is_bridge or item.get("has_desktop") or item.get("level") == "mcp" or item.get("kind") in ("desktop", "both")
        is_cli = (not is_bridge) and (item.get("has_cli") or item.get("level") == "direct" or item.get("kind") in ("cli", "both"))
        if is_desktop and pid not in seen_desktop:
            seen_desktop.add(pid)
            status = (tr("已验证", "Verified") if item.get("connected") else tr("待信任/配对", "Pending trust/pairing")) if is_bridge else (
                tr("MCP 待命中", "MCP standing by") if item.get("desktop_standby") else tr("MCP 已连接，未接听", "MCP connected, idle") if item.get("desktop_recent") else (
                    tr("已配置", "Configured") if (item.get("desktop_configured") or item.get("mcp_configured") or item.get("mcp_installed")) else tr("未配置", "Not configured")))
            if not is_bridge:
                status = {"paused": tr("桌面接听已关闭", "Listening disabled"), "expired": tr("待命已到期", "Standby expired"),
                          "unconfirmed": tr("执行状态待确认", "Execution unconfirmed"), "offline": tr("接听已中断", "Disconnected"),
                          "executing": tr("正在执行任务", "Executing")}.get(str(item.get("listener_state") or ""), status)
            desktop.append({"id": item.get("desktop_member") or pid, "label": item.get("desktop_label") or item.get("label") or pid, "status": status,
                            "via": "bridge" if is_bridge else "mcp",
                            "path": item.get("desktop_path") or (item.get("bridge") or {}).get("endpoint") or ""})
        if is_cli and pid not in seen_cli:
            exe = str(item.get("exe") or "").strip()
            norm_exe = exe.lower()
            if norm_exe and norm_exe in seen_exe:
                continue
            if norm_exe:
                seen_exe.add(norm_exe)
            seen_cli.add(pid)
            ready = bool(item.get("cli_connected") or (item.get("level") == "direct" and item.get("connected")))
            status = tr("已验证", "Verified") if ready else (tr("已配置", "Configured") if item.get("cli_configured") else tr("未配置", "Not configured"))
            cli.append({"id": pid, "label": item.get("cli_label") or item.get("label") or pid, "status": status,
                        "via": item.get("cli_via") or item.get("via") or "cli", "path": exe})
    return {"desktop": desktop, "cli": cli}


def _run_agents(client, args):
    if args.set_window:
        pid, raw_win = args.set_window
        from urllib.parse import quote
        cfg = client.call("/api/agents/config?id=" + quote(pid, safe=""))
        rev = cfg.get("revision") or ""
        return client.call("/api/agents/config", {"id": pid, "revision": rev, "changes": {"context_window": raw_win}})
    if getattr(args, "connect", ""):
        raw_pid = str(args.connect).strip().lstrip("@").lower()
        disc = client.call("/api/discovery/scan", {}) if args.scan else client.call("/api/discovery")
        detected = list(disc.get("detected") or [])
        cand = next(
            (row for row in detected
             if str(row.get("id") or "").lower() == raw_pid or str(row.get("desktop_member") or "").lower() == raw_pid),
            None,
        )
        if cand is None and not args.scan:
            disc = client.call("/api/discovery/scan", {})
            detected = list(disc.get("detected") or [])
            cand = next(
                (row for row in detected
                 if str(row.get("id") or "").lower() == raw_pid or str(row.get("desktop_member") or "").lower() == raw_pid),
                None,
            )
        if not cand:
            raise CliError(tr(
                f"未检测到本机 Harness「{raw_pid}」，请先运行 any agents --scan 查看已发现列表。",
                f"Local Harness '{raw_pid}' was not detected. Run `any agents --scan` to view detected harnesses.",
            ))
        options = list(cand.get("options") or [])
        level = str(cand.get("level") or "")
        req_via = str(getattr(args, "via", "auto") or "auto").lower()
        cli_vias = ("cli", "codex", "claude")
        chosen_via = None
        if req_via == "auto":
            if level == "bridge" or "bridge" in options:
                chosen_via = "bridge"
            elif level == "mcp" and not any(m in cli_vias or m == "acp" for m in options):
                chosen_via = "mcp"
            elif cand.get("via") in options:
                chosen_via = str(cand["via"])
            elif options:
                chosen_via = str(options[0])
            elif level == "mcp":
                chosen_via = "mcp"
        elif req_via == "cli":
            chosen_via = next((m for m in options if m in cli_vias), None)
        elif req_via == "acp":
            chosen_via = "acp" if "acp" in options else None
        elif req_via == "mcp":
            chosen_via = "mcp" if ("mcp" in options or level == "mcp") else None
        elif req_via == "bridge":
            chosen_via = "bridge" if ("bridge" in options or level == "bridge") else None
        if not chosen_via:
            raise CliError(tr(
                f"「{cand['id']}」不支持接入方式 {req_via}（可用：{', '.join(options) or level or '无'}）。",
                f"'{cand['id']}' does not support connection mode '{req_via}' (available: {', '.join(options) or level or 'none'}).",
            ))
        if chosen_via == "bridge":
            binfo = cand.get("bridge") if isinstance(cand.get("bridge"), dict) else {}
            if not binfo.get("trusted"):
                mpath = str(binfo.get("path") or "")
                if not getattr(args, "trust", False):
                    raise CliError(tr(
                        f"桌面协议桥清单尚未信任：{mpath}\n请确认后加 --trust 重新运行：any agents --connect {cand['id']} --via bridge --trust",
                        f"Desktop bridge manifest is not trusted yet: {mpath}\nRe-run with --trust: any agents --connect {cand['id']} --via bridge --trust",
                    ))
                client.call("/api/discovery/trust", {"path": mpath})
        res = client.call("/api/discovery/connect", {"id": cand["id"], "via": chosen_via})
        if not args.json:
            msg = res.get("msg") or tr("接入成功", "Connected")
            print(f"{res.get('id') or cand['id']} ({res.get('via') or chosen_via}) · {msg}")
            instr = str(res.get("standby_instruction") or "").strip()
            if instr and instr != msg:
                print(instr)
            prompt = str(res.get("standby_prompt") or "").strip()
            if prompt:
                print(tr(f"待命指令：{prompt}", f"Standby command: {prompt}"))
            return None
        return res
    if args.verify:
        pid = args.verify
        if pid != "cursor_desktop":
            client.call("/api/discovery/prepare", {"id": pid})
        return client.call("/api/contacts/check", {"id": pid})
    disc = client.call("/api/discovery/scan", {}) if args.scan else client.call("/api/discovery")
    grouped = _group_discovery_items(disc.get("detected") or [])
    payload = {
        "detected_count": len(disc.get("detected") or []),
        "desktop": grouped["desktop"],
        "cli": grouped["cli"],
    }
    if not args.json:
        print(tr(
            f"已发现 {payload['detected_count']} 个本机 Harness（桌面端 {len(grouped['desktop'])} · CLI 端 {len(grouped['cli'])}）",
            f"Detected {payload['detected_count']} local Harnesses (Desktop {len(grouped['desktop'])} · CLI {len(grouped['cli'])})",
        ))
        print(tr("\n[桌面端]", "\n[Desktop]"))
        if grouped["desktop"]:
            for row in grouped["desktop"]:
                print(f"  - {row['label']} (@{row['id']})  [{row['status']}]  {row['path']}")
        else:
            print(tr("  （未检测到受支持的桌面软件）", "  (No supported desktop apps detected)"))
        print(tr("\n[CLI 端]", "\n[CLI]"))
        if grouped["cli"]:
            for row in grouped["cli"]:
                print(f"  - {row['label']} (@{row['id']})  [{row['status']}]  {row['path']}")
        else:
            print(tr("  （未检测到命令行 CLI）", "  (No CLI tools detected)"))
        return None
    return payload


def target_label(client):
    if getattr(client, "base", ""):
        return tr("远程 · ", "Remote · ") + (getattr(client, "alias", "") or client.base)
    return tr(f"本机 · 127.0.0.1:{client.port}", f"Local · 127.0.0.1:{client.port}")


def host_status(client):
    data = client.call("/api/devices")
    network = network_settings.public_network_status(data.get("network") or {})
    rooms = client.call("/api/rooms").get("rooms") or []
    agents = client.call("/api/agents?summary=1").get("agents") or []
    return {"target": target_label(client), "host_id": (data.get("host") or {}).get("device_id"),
            "cloud_signed_in": data.get("cloud_signed_in"), "network_mode": network.get("mode"),
            "address": network.get("preferred_public_base") or "",
            "devices": sum(not d.get("expired") for d in data.get("devices", [])),
            "pending": len(data.get("pending_requests", [])), "dispatch_frozen": data.get("dispatch_frozen"),
            "agents": sum(bool(a.get("enabled")) and a.get("kind") != "user" for a in agents),
            "running_rooms": sum(bool(r.get("running")) for r in rooms),
            "queued_rooms": sum(bool(r.get("queued")) for r in rooms)}


def settings_result(client, action="list", key="", value=None):
    if getattr(client, "base", ""):
        raise CliError(tr(
            f"{target_label(client)} · 应用设置仅主机所有者可操作，请在目标电脑运行 any --host local settings list",
            f"{target_label(client)} · App settings can only be changed by the host owner. Run `any --host local settings list` on that computer.",
        ))
    current = client.call("/api/settings/app")["settings"]
    result = {"target": target_label(client), "scope": tr("当前主机", "Current host"),
              "source": client.call("/api/server/runtime").get("data", "")}
    if action == "list":
        return {**result, "settings": current}
    if key not in current:
        raise CliError(tr("未知设置，请运行 any settings list 查看可用字段", "Unknown setting. Run `any settings list` to view available keys."))
    if action == "set":
        if isinstance(current[key], bool):
            if value.lower() not in ("true", "false"):
                raise CliError(tr("布尔设置只接受 true 或 false", "Boolean settings only accept true or false"))
            value = value.lower() == "true"
        current = client.call("/api/settings/app", {key: value})["settings"]
        result["saved"] = True
    return {**result, "key": key, "value": current[key]}


def settings_text(result):
    lines = [f"{result['target']} · {result['scope']} · {result['source']}"]
    rows = result["settings"] if "settings" in result else {result["key"]: result["value"]}
    lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in rows.items())
    if result.get("saved"):
        lines.append(tr("已保存。", "Saved."))
    return "\n".join(lines)


def pending_line(req):
    kind = tr("配对链接", "Pairing link") if req.get("kind") == "pair" else tr("地址登录", "Direct login")
    source = req.get("source") or ""
    deadline = time.strftime("%H:%M:%S", time.localtime(req["expires"])) if req.get("expires") else tr("未知", "unknown")
    dup = req.get("duplicate_device")
    hint = tr(
        f" · --replace 将替换 {dup['label']} ({dup['id']})",
        f" · --replace will replace {dup['label']} ({dup['id']})",
    ) if dup else ""
    src_part = source if source != kind else ""
    return tr(
        f"{req['id']}  「{req['label']}」 · {kind} {src_part} · {deadline} 到期{hint}",
        f"{req['id']}  \"{req['label']}\" · {kind} {src_part} · expires {deadline}{hint}",
    )


def approve_device(client, target, check="", replace="", **extra):
    request_id = target if check else ""
    payload = {"check": check or target, **extra}
    if request_id:
        payload["id"] = request_id
    if replace == "__auto__":
        rows = client.call("/api/devices/pending").get("requests") or []
        matches = [row for row in rows if row["id"] == request_id] if request_id else [
            row for row in rows if row.get("kind") != "pair"]
        if len(matches) != 1 or not matches[0].get("duplicate_device"):
            raise CliError(tr(
                "无法唯一确定同名设备，请用 any device pending 核对请求 ID 和替换对象",
                "Unable to uniquely identify the duplicate device. Run `any device pending` to check the request ID and target device.",
            ))
        payload["id"] = matches[0]["id"]
        replace = matches[0]["duplicate_device"]["id"]
    if replace:
        payload["replace_device_id"] = replace
    path = "/api/devices/approve" if request_id.startswith("code_") else "/api/devices/pending/approve"
    return client.call(path, payload)


def _print_qr(url):
    if not sys.stdout.isatty():
        return
    try:
        from .terminal_qr import print_qr
    except ImportError:
        print(tr("当前 CLI 缺少二维码组件，请使用上方链接或更新 CLI。", "QR code support is missing in this CLI build. Use the link above or update the CLI."))
        return
    print_qr(url)


def _run_device(client, args):
    if args.device_action == "list":
        return client.call("/api/devices")
    if args.device_action == "pending":
        res = client.call("/api/devices/pending")
        if not getattr(args, "json", False):
            reqs = res.get("requests") or []
            if not reqs:
                print(tr("当前没有待审批的设备登录请求。", "No pending device login requests."))
                return None
            for req in reqs:
                print("  - " + pending_line(req))
            print(tr(
                "批准命令：any device approve <请求ID或配对ID> <6位验证码> [--replace | --new]",
                "Approve with: any device approve <request-or-pair-id> <6-digit-code> [--replace | --new]",
            ))
            return None
        return res
    if args.device_action in ("add", "pair", "qr"):
        base = getattr(args, "base", "") or ""
        managed = False
        cloud_share_available = True
        if base:
            base = _share_base(base)
        else:
            info = client.call("/api/server/info")
            mode = info.get("network_mode") or ""
            managed = mode == "cloud_relay"
            if managed:
                cloud_share_available = bool((info.get("cloud_relay") or {}).get("share_available"))
                base = ""
            elif mode == "custom_domain" and info.get("custom_base_url"):
                base = _share_base(info.get("custom_base_url"))
            else:
                preferred = info.get("preferred_public_base") or info.get("tailscale_serve_url") or info.get("lan_url") or info.get("tailscale_url") or ""
                base = _share_base(preferred) if preferred else ""
        if managed and not cloud_share_available:
            pair = client.call("/api/cloud/account", {"action": "pair_create"})
            if not pair.get("url"):
                raise CliError(tr(
                    "当前云中继未配置独立分享域名，且生成云账号配对码失败，请运行 any network status 或 any account 检查状态。",
                    "Cloud Relay sharing gateway is unavailable and cloud pairing failed. Run `any network status` or `any account`.",
                ))
            if getattr(args, "json", False):
                return pair
            print(tr(
                f"云账号配对链接：{pair['url']}",
                f"Cloud account pairing link: {pair['url']}",
            ))
            print(tr(
                "请在新设备扫码或打开链接并登录同一 AnY 云账号（10 分钟内有效）。",
                "Scan or open the link on your other device and sign in with the same AnY cloud account (valid 10m).",
            ))
            if args.device_action == "qr" or bool(getattr(args, "quick", False)):
                _print_qr(pair["url"])
            return None
        if not base and not managed:
            raise CliError(tr(
                "未检测到远程地址。请运行 any network status 检查网络，或提供可访问的主机地址。",
                "No remote URL detected. Run `any network status` to inspect networking, or pass a reachable host URL.",
            ))
        is_quick = args.device_action == "qr" or bool(getattr(args, "quick", False))
        payload = {"base": base, "label": args.label, "personal": True}
        if is_quick:
            payload["quick"] = True
        raw_ttl = getattr(args, "ttl", "") or ""
        if raw_ttl:
            payload["ttl_seconds"] = _parse_ttl_arg(raw_ttl)
        res = client.call("/api/devices/code", payload)
        if not res.get("url"):
            raise CliError(tr(
                "未生成可用的设备链接，请运行 any network status 检查网络。",
                "Failed to generate a usable device link. Run `any network status` to check networking.",
            ))
        if args.device_action in ("add", "qr") and not getattr(args, "json", False):
            print(tr(
                f"设备{'扫码直连' if is_quick else '配对'}链接：{res['url']}",
                f"Device {'quick-connect' if is_quick else 'pairing'} link: {res['url']}",
            ))
            ttl = res.get("ttl_seconds", payload.get("ttl_seconds", 2592000))
            duration = (
                tr("永不过期", "never expires")
                if ttl is None
                else (
                    tr(f"{ttl // 86400} 天", f"{ttl // 86400} days")
                    if ttl >= 86400
                    else tr(f"{ttl // 60} 分钟", f"{ttl // 60} minutes")
                )
            )
            print(tr(
                f"接入码 10 分钟有效，授权 {duration}（作废：any device cancel {res['id']}）",
                f"Code valid 10m; access {duration} (cancel: any device cancel {res['id']})",
            ))
            if is_quick:
                print(tr("直连码免确认，仅供本人使用。", "No-confirm link; personal use only."))
                _print_qr(res["url"])
            else:
                dup = res.get("duplicate_device")
                if dup:
                    print(tr(
                        f"已存在同名设备「{dup['label']}」（{dup['id']}），可用 --replace 替换。",
                        f"Existing device \"{dup['label']}\" ({dup['id']}); pass --replace to overwrite.",
                    ))
                print(tr(
                    f"批准：any device approve {res.get('id')} <6位码>",
                    f"Approve: any device approve {res.get('id')} <6-digit-code>",
                ))
            return None
        return res
    if args.device_action == "approve":
        raw_ttl = getattr(args, "ttl", "") or ""
        ttl_patch = {"ttl_seconds": _parse_ttl_arg(raw_ttl)} if raw_ttl else {}
        return approve_device(client, args.target, args.check, args.replace, **ttl_patch)
    if args.device_action == "cancel":
        return client.call("/api/devices/code/cancel", {"id": args.id})
    if args.device_action == "reject":
        return client.call("/api/devices/pending/reject", {"id": args.id})
    if args.device_action == "config":
        payload = {"id": args.id}
        if args.label is not None:
            payload["label"] = args.label
        if args.ttl is not None:
            payload["ttl_seconds"] = _parse_ttl_arg(args.ttl)
        return client.call("/api/devices/config", payload)
    if args.device_action == "pair-status":
        return client.call("/api/devices/code/status?id=" + quote(args.id, safe=""))
    if args.device_action == "workspace":
        return client.call(room_path(args.room, "remote/workspace"), {"allow": args.decision == "allow"})
    if args.device_action == "guest-runner":
        return client.call("/api/agents/guest-runner", {"id": args.id, "image": args.image})
    if args.device_action == "agent-transfer":
        return client.call("/api/agents/transfer", {"id": args.id, "target": args.target})
    if args.device_action == "agent-accept":
        from pathlib import Path
        try:
            data = json.loads(sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise CliError(tr("无法读取 Agent 交接文件", "Unable to read the Agent transfer file")) from error
        if not isinstance(data, dict):
            raise CliError(tr("无效的 Agent 交接数据", "Invalid Agent transfer data"))
        return client.call("/api/agents/accept-transfer", {"id": args.id, "transfer": data.get("transfer", data)})
    if args.device_action in ("cloud-bind", "cloud-recover"):
        from getpass import getpass
        from secrets import token_hex

        if args.device_action == "cloud-bind":
            approval = getpass(tr("审批密钥（首次直接回车）：", "Approval key (Enter if first-time): "))
            return client.call("/api/devices/cloud/bind", {"approval": approval})
        recovery = getpass(tr("云端恢复密钥：", "Cloud recovery key: "))
        payload = {"recovery": recovery, "new_recovery": token_hex(32), "new_approval": token_hex(32)}
        print(tr("请先保存新恢复密钥和新审批密钥：", "Save your new recovery key and approval key first:"), file=sys.stderr)
        print(payload["new_recovery"], payload["new_approval"], sep="\n", file=sys.stderr)
        if input(tr(
            "输入 YES 确认恢复并撤销其他设备：",
            "Type YES to confirm recovery and revoke other devices: ",
        )).strip() != "YES":
            raise CliError(tr("未确认恢复", "Recovery not confirmed"))
        if args.email:
            capabilities = client.call("/api/cloud/account", {"action": "capabilities"})
            consent = capabilities.get("consent_version")
            client.call("/api/cloud/account", {"action": "host_recovery_send", "email": args.email, "consent": consent})
            code = input(tr(
                "请输入原账号邮箱收到的验证码（明文输入）：",
                "Enter the verification code sent to the account email (visible input): ",
            )).strip()
            return client.call("/api/cloud/account", {**payload, "action": "host_recovery_login", "email": args.email,
                                                     "code": code, "consent": consent})
        return client.call("/api/devices/cloud/recover", payload)
    return client.call("/api/devices" + args.endpoint, {key: getattr(args, key) for key in args.fields})


def _run_network(client, args):
    action = getattr(args, "network_action", None) or "status"
    as_json = bool(getattr(args, "json", False))
    if action == "status":
        res = client.call("/api/settings/network")
    elif action == "mode":
        body = {"mode": args.mode}
        if getattr(args, "url", ""):
            body["custom_base_url"] = args.url
        res = client.call("/api/settings/network", body).get("network") or {}
    elif action == "set-url":
        res = client.call("/api/settings/network", {"mode": "custom_domain", "custom_base_url": args.url}).get("network") or {}
    else:
        res = client.call("/api/settings/network")
    res = network_settings.public_network_status(res)
    if as_json:
        return res
    mode_labels = {
        "local_only": tr("仅本机（关闭远程访问）", "Local only (remote access disabled)"),
        "direct": tr("私有网络 / 自建部署（自动直连）", "Private network / self-hosted (auto direct)"),
        "custom_domain": tr("私有网络 / 自建部署（自定义域名 / 反向代理）", "Private network / self-hosted (custom domain / reverse proxy)"),
        "cloud_relay": tr("AnY 加密云中继", "AnY Encrypted Cloud Relay"),
    }
    mode = res.get("mode") or "direct"
    print(tr(
        f"当前网络模式：{mode_labels.get(mode, mode)} ({mode})",
        f"Network mode: {mode_labels.get(mode, mode)} ({mode})",
    ))
    if mode == "cloud_relay":
        label = network_settings.relay_label(res.get("cloud_relay") or {})
        print(tr(f"官方云中继：{label}", f"AnY Cloud Relay: {label}"))
    else:
        primary_url = res.get("preferred_public_base") or tr("（无远程入口）", "(none)")
        print(tr(f"统一对外主入口：{primary_url}", f"Primary public URL: {primary_url}"))
    if res.get("custom_base_url"):
        print(tr(f"自定义域名：{res['custom_base_url']}", f"Custom domain: {res['custom_base_url']}"))
    if res.get("tailscale_serve_url"):
        print(tr(f"Tailscale Serve：{res['tailscale_serve_url']}", f"Tailscale Serve: {res['tailscale_serve_url']}"))
    if res.get("tailscale_url"):
        print(tr(f"Tailscale 直连：{res['tailscale_url']}", f"Tailscale direct: {res['tailscale_url']}"))
    if res.get("lan_url"):
        print(tr(f"局域网地址：{res['lan_url']}", f"LAN URL: {res['lan_url']}"))
    hint = res.get("hostname_hint")
    if isinstance(hint, dict) and hint.get("message"):
        print(tr(f"隐私提示：{hint['message']}", f"Privacy notice: {hint['message']}"))
    return None


TASK_ACTIONS = ("routing", "branch", "check", "takeover", "semantic")


def task_action(command, argument, branch):
    parts = argument.strip().split()
    op, _, value = argument.strip().partition(" ")
    if command == "semantic":
        if op in ("", "status") and not value:
            return "dispatch/semantic", {}
        if op == "off" and not value:
            return "dispatch/semantic", {"mode": "off"}
        if op not in ("shadow", "suggest") or not value:
            raise CliError(tr(
                "用法 /semantic status、off、shadow 或 suggest ui=claude backend=codex",
                "Usage: /semantic status | off | shadow <topic=agent ...> | suggest <topic=agent ...>",
            ))
        owners = {}
        for pair in parts[1:]:
            topic, _, ai = pair.partition("=")
            if not topic or not ai or topic in owners:
                raise CliError(tr(
                    "每个话题指定一位成员，例如 ui=claude backend=codex",
                    "Assign one member per topic, e.g. ui=claude backend=codex",
                ))
            owners[topic] = ai.lstrip("@")
        return "dispatch/semantic", {"mode": op, "owners": owners}
    if command == "routing":
        if op not in ("free", "lead", "named") or (op == "lead" and len(parts) < 2) or (op != "lead" and value):
            raise CliError(tr(
                "用法 /routing free、named 或 lead 主答 [替补1 替补2]",
                "Usage: /routing free | named | lead <primary> [backup1 backup2]",
            ))
        return "dispatch/settings", {"mode": op, "lead": parts[1].lstrip("@") if value else "",
                                     "backups": [a.lstrip("@") for a in parts[2:]]}
    if command == "takeover":
        if len(parts) != 2 or not op.isdecimal() or len(op) > 15:
            raise CliError(tr(
                "用法 /takeover 失败消息编号 替补成员",
                "Usage: /takeover <failed-message-id> <backup-member>",
            ))
        return "dispatch/takeover", {"failure_id": int(op), "target": value.strip().lstrip("@")}
    if command == "branch":
        if op not in ("", "list", "create", "switch", "merge") or (op not in ("", "list") and not value):
            raise CliError(tr(
                "用法 /branch list、create 名称、switch 分支编号或 main、merge 公开结论",
                "Usage: /branch list | create <name> | switch <branch-id|main> | merge <conclusion>",
            ))
        data = {"op": op or "list", "active": branch.get("active", ""), "revision": branch.get("revision", 0)}
        if value:
            data[{"create": "name", "switch": "target", "merge": "conclusion"}.get(op, "name")] = (
                "" if op == "switch" and value == "main" else value)
        return "dispatch/branch", data
    if op in ("", "list"):
        return "dispatch/check", {"op": "list"}
    fields = [s.strip() for s in value.split("|")]
    if op not in ("record", "compare") or len(fields) != (3 if op == "record" else 2):
        raise CliError(tr(
            "用法 /check record 名称 | 命令和环境 | 文件1,文件2 或 /check compare 名称 | 命令和环境",
            "Usage: /check record <name> | <command & env> | <file1,file2>  or  /check compare <name> | <command & env>",
        ))
    return "dispatch/check", {"op": op, "name": fields[0], "environment": fields[1],
                              "branch_id": branch.get("active", ""), "confirmed": op == "record",
                              "files": [f.strip() for f in fields[2].split(",")] if op == "record" else []}


def _extract_cli_lang(argv: list[str]) -> str | None:
    """Scan root-level --lang before subcommand so --help renders in the requested language."""
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            break
        if tok.startswith("--lang="):
            val = i18n._normalize_pref(tok.split("=", 1)[1].strip())
            return val or None
        if tok == "--lang" and i + 1 < len(argv):
            val = i18n._normalize_pref(argv[i + 1].strip())
            return val or None
        if tok in ("--port", "--host"):
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        break
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "member":
        from .member import main as run_member
        return run_member(argv[1:] or ["--help"])
    cli_lang = _extract_cli_lang(list(argv))
    prev_override = getattr(i18n, "_OVERRIDE", None)
    saved_lang = [False]
    if cli_lang is not None:
        i18n.set_lang(cli_lang)
    try:
        return _main_impl(argv, saved_lang)
    finally:
        if cli_lang is not None and not saved_lang[0]:
            i18n.set_lang(prev_override)


def _main_impl(argv, saved_lang):
    parser = argparse.ArgumentParser(
        prog="any",
        description=tr("AnY 终端客户端", "AnY terminal client"),
        epilog=tr(
            "完整 CLI 使用文档：https://jun-genyan.github.io/AnY_Agents_and_You/cli.html",
            "Full CLI documentation: https://jun-genyan.github.io/AnY_Agents_and_You/cli.html",
        ),
    )
    parser.add_argument("--version", action="version", version=f"AnY CLI {CLI_VERSION}")
    parser.add_argument("--port", type=port_number, default=os.environ.get("ROUNDTABLE_PORT", "8765"),
                        help=tr("本机后台端口（默认 8765 或 ROUNDTABLE_PORT）", "Local backend port (default: 8765 or ROUNDTABLE_PORT)"))
    parser.add_argument("--host", default="", help=tr("指定远程主机别名（由 any connect 保存，填 local 强制使用本机）", "Remote host alias saved by `any connect` (use `local` for this machine)"))
    parser.add_argument("--lang", choices=("auto", "en", "zh", "zh-CN"), default=None,
                        help=tr("覆盖本次命令输出语言（auto / en / zh-CN，也支持环境变量 ANY_LANG）", "Override output language for this invocation (auto / en / zh-CN; or set ANY_LANG)"))
    commands = parser.add_subparsers(dest="command")
    overview = commands.add_parser("status", help=tr("查看主机、账号、设备、成员和任务状态", "Show host, account, device, member, and task status"))
    overview.add_argument("--json", action="store_true")
    settings = commands.add_parser("settings", help=tr("查看或修改当前主机的应用设置", "View or modify app settings on the current host"))
    operations = settings.add_subparsers(dest="operation", required=True)
    for operation in ("list", "get", "set"):
        op = operations.add_parser(operation)
        if operation != "list":
            op.add_argument("key")
        if operation == "set":
            op.add_argument("value")
        op.add_argument("--json", action="store_true")
    _add_device_commands(commands)
    _add_collaboration_commands(commands)
    commands.add_parser("member", help=tr("连接到远程 AnY 主机，可使用 --mount 挂载多个 Agent", "Connect to a remote AnY host; use --mount to attach multiple Agents"))
    meeting = commands.add_parser("open", help=tr("打开终端界面，可指定会话", "Open the terminal UI, optionally directly into a room"))
    meeting.add_argument("room", nargs="?", help=tr("会话 ID", "Room ID"))
    meeting.add_argument("--room", dest="room_flag", default="", help=tr("指定要打开的会话 ID", "Room ID to open"))
    meeting.add_argument("--host", dest="sub_host", default="", help=tr("连接到指定远程主机别名或同账号主机 ID", "Remote host alias or same-account host ID"))
    commands.add_parser("serve", help=tr("从源码启动后台，不打开网页", "Start the backend from source without opening a browser"))
    host_cmd = commands.add_parser("host", help=tr("管理本机无界面常驻后台（Linux / 服务器 / 本机服务）", "Manage the local headless background daemon (Linux / server / local service)"))
    host_actions = host_cmd.add_subparsers(dest="host_action")
    host_st = host_actions.add_parser("status", help=tr("查看常驻主机后台、数据目录、共享策略与云中继状态", "Show daemon status, data directory, sharing policy, and cloud relay state"))
    host_st.add_argument("--json", action="store_true")
    host_start = host_actions.add_parser("start", help=tr("以无界面常驻模式启动本机 AnY 主机后台", "Start the local AnY host backend in headless daemon mode"))
    host_start.add_argument("--json", action="store_true")
    host_stop = host_actions.add_parser("stop", help=tr("停止由 any host start 启动的常驻后台", "Stop the daemon started by `any host start`"))
    host_stop.add_argument("--json", action="store_true")
    host_en = host_actions.add_parser("enable", help=tr("配置系统用户级开机常驻服务（Linux systemd --user 等）", "Install and enable the user-level autostart service (e.g. systemd --user)"))
    host_en.add_argument("--json", action="store_true")
    host_dis = host_actions.add_parser("disable", help=tr("禁用并移除系统用户级常驻服务", "Disable and remove the user-level autostart service"))
    host_dis.add_argument("--json", action="store_true")
    ws_cmd = commands.add_parser("workspace", help=tr("查看或修改同账号跨设备会话共享策略", "View or update cross-device workspace sharing policy for your account"))
    ws_actions = ws_cmd.add_subparsers(dest="ws_action")
    ws_pol = ws_actions.add_parser("policy", help=tr("查看或更新本机跨设备共享模式（默认 local_only）", "View or update local cross-device sharing mode (default: local_only)"))
    ws_pol.add_argument("--mode", choices=("local_only", "view_only", "view_post"), default="", help=tr("共享模式", "Sharing mode"))
    ws_pol.add_argument("--allow-ai", choices=("on", "off"), default="", help=tr("是否允许跨设备发言唤起 AI", "Allow cross-device messages to trigger AI"))
    ws_pol.add_argument("--allow-create", choices=("on", "off"), default="", help=tr("是否允许跨设备在已有项目下新建会话", "Allow creating new rooms under existing projects from other devices"))
    ws_pol.add_argument("--json", action="store_true")
    ws_rev = ws_actions.add_parser("revoke", help=tr("立即断开当前活跃的跨设备访问会话", "Immediately disconnect active cross-device sessions"))
    ws_rev.add_argument("--device-id", default="", help=tr("仅断开指定设备（留空断开全部）", "Disconnect only the specified device (empty disconnects all)"))
    ws_rev.add_argument("--json", action="store_true")
    rooms_cmd = commands.add_parser("rooms", help=tr("以 JSON 或摘要列出或筛选项目和会话", "List or filter projects and rooms as JSON or summary"))
    rooms_cmd.add_argument("--host", dest="sub_host", default="", help=tr("指定远程主机别名或同账号主机 ID", "Remote host alias or same-account host ID"))
    rooms_cmd.add_argument("--all-hosts", action="store_true", help=tr("查看本机及同账号所有已授权主机的项目与会话", "Show projects and rooms across this machine and all authorized account hosts"))
    rooms_cmd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    rooms_cmd.add_argument("-q", "--query", default="", help=tr("按标题、项目名、目录或成员关键词筛选", "Filter by keyword across title, project, path, or participants"))
    rooms_cmd.add_argument("-p", "--project", default="", help=tr("按项目 ID/名称筛选（standalone 或 独立 表示独立会话）", "Filter by project ID/name (`standalone` for standalone rooms)"))
    rooms_cmd.add_argument("-a", "--agent", default="", help=tr("按参与成员 ID 筛选（如 codex、claude）", "Filter by participant ID (e.g. codex, claude)"))
    rooms_cmd.add_argument("-m", "--mode", choices=("", "discuss", "work"), default="", help=tr("按会议模式筛选", "Filter by room mode"))
    rooms_cmd.add_argument("-s", "--status", choices=("", "active", "running", "archived", "all"), default="",
                           help=tr("按会话状态筛选（active/running/archived/all）", "Filter by room status (active/running/archived/all)"))
    rooms_cmd.add_argument("--only", choices=("all", "projects", "standalone"), default="all",
                           help=tr("按范围筛选：all / projects / standalone", "Filter by scope: all / projects / standalone"))
    send = commands.add_parser("send", help=tr("向指定会话发言，输出 JSON", "Send a message to a room and output JSON"))
    send.add_argument("--host", dest="sub_host", default="", help=tr("指定远程主机别名", "Remote host alias"))
    send.add_argument("room", help=tr("会话 ID", "Room ID"))
    send.add_argument("--preview", action="store_true", help=tr("预览接收者，不发送消息", "Preview recipients without sending"))
    send.add_argument("--to", action="append", help=tr("只唤醒指定成员，可重复使用", "Trigger only the specified member (repeatable)"))
    send.add_argument("--silent", action="store_true", help=tr("只记录，不唤醒", "Record message without triggering any AI"))
    send.add_argument("--branch", help=tr("当前任务分支编号", "Active task branch ID"))
    send.add_argument("--request-id", help=tr("网络中断后重试同一条消息时复用的发送编号", "Idempotency key reused when retrying a message after network failure"))
    send.add_argument("text", help=tr("消息文本，使用 - 从标准输入读入", "Message text, or - to read from stdin"))
    task = commands.add_parser("task", help=tr("管理任务分支、讨论替补与增量复核", "Manage task branches, fallback routing, and incremental checks"))
    task.add_argument("--host", dest="sub_host", default="")
    task.add_argument("room", help=tr("会话 ID", "Room ID"))
    task.add_argument("action", choices=TASK_ACTIONS)
    task.add_argument("argument", nargs="*", help=tr("同名斜杠命令的参数，含竖线时用引号包裹", "Arguments matching the slash command (quote if containing `|`)"))
    task.add_argument("--branch", default="", help=tr("当前分支编号，默认主线", "Current branch ID (defaults to main)"))
    messages = commands.add_parser("messages", help=tr("读取指定会话消息，输出 JSON", "Read messages from a room and output JSON"))
    messages.add_argument("--host", dest="sub_host", default="", help=tr("指定远程主机别名", "Remote host alias"))
    messages.add_argument("room", help=tr("会话 ID", "Room ID"))
    messages.add_argument("--since", type=int, default=0, help=tr("上次响应的 next 游标", "Cursor from the previous response's `next` field"))
    login = commands.add_parser("login", help=tr("登录 AnY 云账号", "Sign in to your AnY Cloud account"))
    login.add_argument("--provider", choices=("google", "microsoft", "github", "email"), help=tr("选择登录方式", "Sign-in provider"))
    commands.add_parser("logout", help=tr("退出此后台的云账号", "Sign out of the AnY Cloud account on this backend"))
    account = commands.add_parser("account", help=tr("查看账号状态或管理已登录设备", "View cloud account status or manage signed-in devices"))
    account_actions = account.add_subparsers(dest="account_action")
    account_actions.add_parser("status", help=tr("查看云账号状态", "Show cloud account status")).add_argument("--json", action="store_true")
    devices_cmd = account_actions.add_parser("devices", help=tr("列出当前账号的设备", "List devices signed in to this account"))
    devices_cmd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    rename = account_actions.add_parser("rename", help=tr("重命名当前设备", "Rename this device"))
    rename.add_argument("name", help=tr("设备名称", "Device name"))
    revoke = account_actions.add_parser("revoke", help=tr("下线指定设备", "Sign out a device from the account"))
    revoke.add_argument("id", help=tr("设备列表里的 ID", "Device ID from `any account devices`"))
    pair_cmd = account_actions.add_parser("pair", help=tr("生成同账号添加设备的链接", "Generate a link to add another device to this account"))
    pair_cmd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    upd = commands.add_parser("update", help=tr("检查或更新 AnY CLI", "Check or install AnY CLI updates"))
    upd.add_argument("--check", action="store_true", help=tr("只检查是否有 CLI 新版本", "Only check if a newer CLI version is available"))
    upd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    doc = commands.add_parser("doctor", help=tr("一键诊断本机 AnY CLI 与 Harness 环境", "Diagnose local AnY CLI and Harness environment"))
    doc.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    ag_cmd = commands.add_parser("agents", help=tr("按桌面端与 CLI 端查看、接入或验证本机 Harness，或设置上下文窗口", "Inspect, connect, or verify local Desktop/CLI Harnesses, or set context window"))
    ag_cmd.add_argument("--scan", action="store_true", help=tr("立即重新扫描本机已安装的桌面端与 CLI 端 Harness", "Rescan installed local Desktop and CLI Harnesses"))
    ag_cmd.add_argument("--connect", metavar="AGENT_ID", help=tr("接入指定本机桌面端或 CLI Harness（支持 cli / acp / mcp / bridge）", "Connect a detected local Desktop or CLI Harness (cli / acp / mcp / bridge)"))
    ag_cmd.add_argument("--via", choices=("auto", "cli", "acp", "mcp", "bridge"), default="auto",
                        help=tr("指定接入方式（默认 auto，桌面软件可传 mcp 或 bridge）", "Connection mode (default: auto; use mcp or bridge for desktop apps)"))
    ag_cmd.add_argument("--trust", action="store_true", help=tr("信任尚未授信的本机桌面协议桥清单后自动配对（配合 --connect --via bridge）", "Trust an untrusted local bridge manifest before pairing (with --connect --via bridge)"))
    ag_cmd.add_argument("--verify", metavar="AGENT_ID", help=tr("一键准备并检测验证指定本机 Harness", "Prepare and verify a specific local Harness"))
    ag_cmd.add_argument("--set-window", nargs=2, metavar=("AGENT_ID", "TOKENS"),
                        help=tr("设置指定 Agent 的上下文窗口上限（如 200000 / 1M，填 0 清空）", "Set context window limit for an Agent (e.g. 200000 / 1M, or 0 to clear)"))
    ag_cmd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    lang_cmd = commands.add_parser("lang", help=tr("查看或切换 AnY CLI / TUI 显示语言（auto / en / zh-CN）", "View or set the AnY CLI/TUI display language (auto / en / zh-CN)"))
    lang_cmd.add_argument("value", nargs="?", choices=("auto", "en", "zh", "zh-CN"),
                          help=tr("目标语言偏好（auto 跟随系统，en 英文，zh-CN 简体中文）", "Target language preference (auto, en, or zh-CN)"))
    lang_cmd.add_argument("--json", action="store_true", help=tr("以 JSON 输出结果", "Output result as JSON"))
    desk_cmd = commands.add_parser("desktop", help=tr("跨 Harness 桌面会话接入工具（OpenCode 共享服务桥、插件包路径与校验）", "Cross-Harness desktop session bridge (OpenCode shared server adapter, plugin bundles, and validation)"))
    desk_actions = desk_cmd.add_subparsers(dest="desktop_action")
    desk_st = desk_actions.add_parser("status", help=tr("检查桌面插件包与 OpenCode 共享本地服务连通性", "Check desktop plugin bundles and OpenCode shared local server reachability"))
    desk_st.add_argument("--opencode-url", default="", help=tr("OpenCode 本地服务地址", "OpenCode local server URL"))
    desk_st.add_argument("--json", action="store_true")
    desk_pl = desk_actions.add_parser("plugins", help=tr("列出并校验 AnY 桌面插件与宿主 Mod 目录", "List and validate AnY desktop plugins and host mods"))
    desk_pl.add_argument("--validate", action="store_true", help=tr("校验 Agent Plugins v1.1.0 清单格式", "Validate Agent Plugins v1.1.0 manifest schema"))
    desk_pl.add_argument("--json", action="store_true")
    desk_oc = desk_actions.add_parser("opencode", help=tr("将已打开的 OpenCode 桌面/TUI 会话绑定到 AnY 房间（零 /any_standby）", "Bind an open OpenCode Desktop/TUI session to an AnY room without /any_standby"))
    desk_oc.add_argument("--agent", default="opencode", help=tr("AnY 中的 Agent ID（默认 opencode）", "AnY Agent ID (default: opencode)"))
    desk_oc.add_argument("--room", default="", help=tr("AnY 房间 ID", "AnY room ID"))
    desk_oc.add_argument("--challenge", default="", help=tr("AnY 桌面接管一次性 challenge", "AnY desktop handoff challenge"))
    desk_oc.add_argument("--session", default="", help=tr("OpenCode 原生 sessionID（省略则自动取当前活动会话）", "OpenCode native sessionID (defaults to active session)"))
    desk_oc.add_argument("--opencode-url", default="", help=tr("OpenCode 共享本地服务地址", "OpenCode shared local server URL"))
    desk_oc.add_argument("--opencode-token", default="", help=tr("OpenCode Bearer 令牌", "OpenCode Bearer token"))
    desk_oc.add_argument("--opencode-password", default="", help=tr("OpenCode Basic 密码", "OpenCode Basic password"))
    desk_oc.add_argument("--pair", action="store_true", help=tr("先与 OpenCode 本地服务配对", "Pair with the local OpenCode server first"))
    desk_oc.add_argument("--list-sessions", action="store_true", help=tr("仅列出 OpenCode 会话并退出", "List OpenCode sessions and exit"))
    desk_oc.add_argument("--allow-remote", action="store_true", help=tr("允许连接非本机 OpenCode 地址", "Allow non-loopback OpenCode URL"))
    desk_oc.add_argument("--server", default="", help=tr("AnY 服务地址（默认 http://127.0.0.1:<port>）", "AnY server URL"))
    desk_oc.add_argument("--key", default="", help=tr("AnY 成员接入密钥", "AnY member access key"))
    desk_oc.add_argument("--device", default="OpenCode 桌面会话", help=tr("显示在 AnY 中的设备名", "Device display name in AnY"))
    desk_oc.add_argument("--workdir", default="", help=tr("工作目录声明", "Declared working directory"))
    desk_oc.add_argument("--allow-work", action="store_true", help=tr("允许在干活模式下修改文件", "Allow file edits in work mode"))
    desk_oc.add_argument("--receipts-dir", default="", help=tr("本地持久回执目录", "Durable receipts directory"))
    args = parser.parse_args(argv)

    if args.command == "desktop":
        from . import desktop_plugins, opencode_desktop
        act = getattr(args, "desktop_action", None) or "status"
        if act == "plugins":
            bundles = desktop_plugins.bundle_paths()
            errors: list[str] = []
            if args.validate:
                errors = desktop_plugins.validate_agent_plugin(bundles["agent_plugin"]["path"])
            payload = {"bundles": bundles, "valid": not errors, "errors": errors}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False))
            else:
                for key_name, item in bundles.items():
                    mark = tr("可用", "ready") if item["exists"] else tr("缺失", "missing")
                    print(f"{key_name} ({item['format']}): {item['path']} [{mark}]")
                if args.validate:
                    if errors:
                        for err in errors:
                            print(f"ERROR: {err}", file=sys.stderr)
                    else:
                        print(tr("Agent Plugins v1.1.0 校验通过。", "Agent Plugins v1.1.0 validation passed."))
            return 0 if not errors else 1
        if act == "status":
            bundles = desktop_plugins.bundle_paths()
            oc_url = args.opencode_url or opencode_desktop.default_opencode_url()
            oc_info: dict[str, object] = {"url": oc_url, "reachable": False}
            try:
                client_oc = opencode_desktop.OpenCodeClient(oc_url, timeout=2.0)
                oc_info["info"] = client_oc.info()
                oc_info["reachable"] = True
            except Exception as err:
                oc_info["error"] = str(err)
            payload = {"bundles": bundles, "opencode_shared_server": oc_info}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False))
            else:
                print(tr("桌面接入插件包：", "Desktop integration bundles:"))
                for key_name, item in bundles.items():
                    mark = tr("已就绪", "present") if item["exists"] else tr("缺失", "missing")
                    print(f"  - {key_name} [{item['format']}] ({mark}): {item['path']}")
                oc_state = tr("在线", "reachable") if oc_info["reachable"] else tr("未检测到", "not reachable")
                print(tr(
                    f"OpenCode 共享本地服务 ({oc_url})：{oc_state}",
                    f"OpenCode shared local server ({oc_url}): {oc_state}",
                ))
            return 0
        if act == "opencode":
            oc_argv: list[str] = []
            server_url = args.server or f"http://127.0.0.1:{args.port}"
            oc_argv += ["--server", server_url]
            if args.agent:
                oc_argv += ["--agent", args.agent]
            if args.key:
                oc_argv += ["--key", args.key]
            if args.room:
                oc_argv += ["--room", args.room]
            if args.challenge:
                oc_argv += ["--challenge", args.challenge]
            if args.session:
                oc_argv += ["--session", args.session]
            if args.opencode_url:
                oc_argv += ["--opencode-url", args.opencode_url]
            if args.opencode_token:
                oc_argv += ["--opencode-token", args.opencode_token]
            if args.opencode_password:
                oc_argv += ["--opencode-password", args.opencode_password]
            if args.pair:
                oc_argv.append("--pair")
            if args.list_sessions:
                oc_argv.append("--list-sessions")
            if args.allow_remote:
                oc_argv.append("--allow-remote")
            if args.allow_work:
                oc_argv.append("--allow-work")
            if args.device:
                oc_argv += ["--device", args.device]
            if args.workdir:
                oc_argv += ["--workdir", args.workdir]
            if args.receipts_dir:
                oc_argv += ["--receipts-dir", args.receipts_dir]
            return opencode_desktop.main(oc_argv)

    if args.command == "lang":
        if args.value:
            save_lang_pref(args.value)
            saved_lang[0] = True
            payload = {"lang": get_lang(), "pref": get_lang_pref(), "saved": True}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False))
            else:
                print(tr(
                    f"已保存语言偏好：{payload['pref']}（当前生效：{payload['lang']}）。",
                    f"Saved language preference: {payload['pref']} (active: {payload['lang']}).",
                ))
            return 0
        payload = {"lang": get_lang(), "pref": get_lang_pref()}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(tr(
                f"当前语言：{payload['lang']}（偏好：{payload['pref']}）",
                f"Current language: {payload['lang']} (preference: {payload['pref']})",
            ))
        return 0

    if args.command == "doctor":
        return _run_doctor(args.port, as_json=args.json)

    if args.command == "update":
        return _run_cli_update(check_only=args.check, as_json=args.json)

    if args.command == "serve":
        os.environ["ROUNDTABLE_PORT"] = str(args.port)
        os.environ["ROUNDTABLE_NO_BROWSER"] = "1"
        from . import common
        common.PORT = args.port
        if not os.path.isfile(os.path.join(common.HERE, "index.html")):
            print(tr(
                "请在 AnY 源码目录运行 python -m bridge.cli serve，或使用桌面端启动后台。",
                "Run `python -m bridge.cli serve` from the AnY source directory, or start the backend via the desktop app.",
            ), file=sys.stderr)
            return 1
        from . import web as web_mod
        web_mod.PORT = args.port
        web_mod.main(headless=True)
        return 0

    if args.command == "host":
        from . import host_service
        act = getattr(args, "host_action", None) or "status"
        as_json = bool(getattr(args, "json", False))
        if act == "start":
            res = host_service.start_host(args.port)
        elif act == "stop":
            res = host_service.stop_host()
        elif act == "enable":
            res = host_service.enable_host(args.port)
        elif act == "disable":
            res = host_service.disable_host()
        else:
            res = host_service.host_status(args.port)
        if as_json:
            print(json.dumps(res, ensure_ascii=False))
            return 0 if res.get("ok", True) else 1
        if act == "status":
            relay = res.get("cloud_relay") or {}
            run_state = tr("运行中", "Running") if res.get("running") else tr("未运行", "Stopped")
            proc_info = (
                tr(f"（PID {res['daemon_pid']}，端口 {res['port']}）", f" (PID {res['daemon_pid']}, port {res['port']})")
                if res.get("daemon_pid")
                else tr(f"（端口 {res['port']}）", f" (port {res['port']})")
            )
            print(tr(f"主机运行状态：{run_state}{proc_info}", f"Host daemon: {run_state}{proc_info}"))
            print(tr(f"数据目录：{res.get('data_dir')}", f"Data directory: {res.get('data_dir')}"))
            cloud_desc = (
                tr("已登录 · ", "Signed in · ") + str(res.get("cloud_account") or "")
                if res.get("cloud_signed_in")
                else tr("未登录", "Signed out")
            )
            print(tr(f"云账号：{cloud_desc}", f"Cloud account: {cloud_desc}"))
            ai_flag = tr("开", "on") if res.get("allow_ai") else tr("关", "off")
            create_flag = tr("开", "on") if res.get("allow_create") else tr("关", "off")
            active_ws = res.get("active_workspace_sessions", 0)
            print(tr(
                f"跨设备共享：{res.get('sharing_mode')}（AI 唤起：{ai_flag}，远程建房：{create_flag}，活跃会话：{active_ws}）",
                f"Cross-device sharing: {res.get('sharing_mode')} (AI trigger: {ai_flag}, room create: {create_flag}, active sessions: {active_ws})",
            ))
            if res.get("network_mode") == "cloud_relay":
                label = network_settings.relay_label(relay)
                print(tr(f"官方云中继：{label}", f"AnY Cloud Relay: {label}"))
            else:
                pub_base = res.get("preferred_public_base") or tr("（无）", "(none)")
                print(tr(
                    f"网络模式：{res.get('network_mode')} · 对外入口：{pub_base}",
                    f"Network mode: {res.get('network_mode')} · Public URL: {pub_base}",
                ))
            if res.get("linger_hint"):
                print(tr(f"提示：{res['linger_hint']}", f"Tip: {res['linger_hint']}"))
            return 0
        print(res.get("message") or res.get("error") or json.dumps(res, ensure_ascii=False))
        if res.get("linger_hint"):
            print(res["linger_hint"])
        return 0 if res.get("ok", True) else 1

    try:
        from . import cli_remote

        if args.command == "connect":
            res = cli_remote.connect_host(args.target, alias=args.name, label=args.label)
            if args.json:
                print(json.dumps(res, ensure_ascii=False))
            else:
                print(tr(
                    f"已连接「{res['alias']}」({res['base']})",
                    f"Connected \"{res['alias']}\" ({res['base']})",
                ))
            return 0
        if args.command == "use":
            res = cli_remote.use_host(args.alias)
            print(json.dumps(res, ensure_ascii=False))
            return 0
        if args.command == "hosts":
            act = getattr(args, "hosts_action", None) or "list"
            if act == "discover":
                from .cli_account import cloud
                from .cli_autostart import ensure_backend
                result = cloud(LocalClient(ensure_backend(args.port)), "hosts")
                if result.get("error"):
                    raise CliError(tr("请先在本机运行 any login。", "Run `any login` on this machine first."))
                rows = [{"label": row.get("label") or tr("远程主机", "Remote host"), "online": bool(row.get("online"))}
                        for row in result.get("hosts", []) if not row.get("current")]
                if args.json:
                    print(json.dumps({"hosts": rows}, ensure_ascii=False))
                    return 0
                if not rows:
                    print(tr("暂无其他主机。", "No other hosts found."))
                    return 0
                for row in rows:
                    status = tr("在线", "Online") if row["online"] else tr("离线", "Offline")
                    print(f"{row['label']} · {status}")
                return 0
            if act == "use":
                res = cli_remote.use_host(args.alias)
                print(json.dumps(res, ensure_ascii=False))
                return 0
            if act == "remove":
                res = cli_remote.remove_host(args.alias)
                print(json.dumps(res, ensure_ascii=False))
                return 0
            res = cli_remote.list_hosts()
            if getattr(args, "json", False):
                print(json.dumps(res, ensure_ascii=False))
            else:
                print(tr(f"当前默认目标主机：{res['default']}", f"Default target host: {res['default']}"))
                for row in res["hosts"]:
                    mark = " *" if row["default"] else "  "
                    print(f"{mark} {pad_cells(row['alias'], 16)} {row['base']}  ({row['label']})")
                if not res["hosts"]:
                    print(tr("  （暂无远程主机）", "  (No saved remote hosts)"))
            return 0
        if args.command == "join":
            res = cli_remote.join_guest(args.invite, name=args.name)
            if args.json:
                print(json.dumps(res, ensure_ascii=False))
            else:
                who = (res.get("contact") or {}).get("label") or tr("游客", "Guest")
                room_cnt = len(res.get("rooms") or [])
                print(tr(
                    f"已加入 {res['base']}（{who} · {room_cnt} 个会话）",
                    f"Joined {res['base']} ({who} · {room_cnt} room(s))",
                ))
            return 0
        if args.command == "leave":
            print(json.dumps(cli_remote.leave_guest(), ensure_ascii=False))
            return 0
        if args.command == "guest":
            guest_client, _ = cli_remote.active_guest_client()
            if args.guest_action == "rooms":
                print(json.dumps(guest_client.call("/api/external/rooms"), ensure_ascii=False))
            elif args.guest_action == "messages":
                if args.since < 0:
                    parser.error(tr("--since 不能为负数", "--since must not be negative"))
                q = f"/api/external/messages?room={quote(args.room, safe='')}&since={args.since}"
                print(json.dumps(guest_client.call(q), ensure_ascii=False))
            elif args.guest_action == "send":
                message = sys.stdin.read() if args.text == "-" else args.text
                print(json.dumps(guest_client.call("/api/post", {"room": args.room, "text": message}), ensure_ascii=False))
            return 0

        host_arg = getattr(args, "sub_host", "") or getattr(args, "host", "")
        workspace_host_ref = ""
        try:
            remote_client = cli_remote.resolve_remote_client(host_arg)
        except CliError:
            # Allow --host to refer to a same-account workspace host ID/label when not a manual alias.
            if host_arg and args.command in ("rooms", "open", "messages", "send"):
                remote_client = None
                workspace_host_ref = host_arg
            else:
                raise
        if args.command in ("login", "logout", "account", "workspace"):
            if remote_client is not None:
                raise CliError(tr(
                    "云账号与跨设备共享策略请在运行 AnY 的本机进行（可加 --host local）。",
                    "Cloud account and cross-device sharing policy must be managed on the local AnY host (pass --host local).",
                ))
            if args.command == "workspace":
                local_client = LocalClient(args.port)
                from .cli_autostart import discover_port, server_ready
                if not server_ready(local_client.port):
                    state, found_port = discover_port(local_client.port)
                    if state == "ready":
                        local_client.port = found_port
                ws_act = getattr(args, "ws_action", None) or "policy"
                if ws_act == "revoke":
                    res = local_client.call("/api/workspace/sessions/revoke", {"device_id": getattr(args, "device_id", "")})
                    print(json.dumps(res, ensure_ascii=False))
                    return 0
                patch: dict[str, object] = {}
                if getattr(args, "mode", ""):
                    patch["sharing_mode"] = args.mode
                if getattr(args, "allow_ai", ""):
                    patch["allow_ai"] = args.allow_ai == "on"
                if getattr(args, "allow_create", ""):
                    patch["allow_create"] = args.allow_create == "on"
                res = local_client.call("/api/workspace/policy", patch) if patch else local_client.call("/api/workspace/policy")
                if getattr(args, "json", False):
                    print(json.dumps(res, ensure_ascii=False))
                    return 0
                pol = res.get("policy") if isinstance(res.get("policy"), dict) else res
                print(tr(
                    f"本机跨设备共享模式：{pol.get('sharing_mode', 'local_only')}",
                    f"Local cross-device sharing mode: {pol.get('sharing_mode', 'local_only')}",
                ))
                yes_no_ai = tr("是", "yes") if pol.get("allow_ai") else tr("否", "no")
                yes_no_create = tr("是", "yes") if pol.get("allow_create") else tr("否", "no")
                print(tr(f"允许跨设备唤起 AI：{yes_no_ai}", f"Allow cross-device AI trigger: {yes_no_ai}"))
                print(tr(f"允许跨设备新建会话：{yes_no_create}", f"Allow cross-device room creation: {yes_no_create}"))
                raw_active = pol.get("active_sessions")
                active_n = len(raw_active) if isinstance(raw_active, (list, tuple, set)) else (
                    int(raw_active) if isinstance(raw_active, (int, float)) and not isinstance(raw_active, bool) else 0
                )
                print(tr(f"活跃跨设备会话数：{active_n}", f"Active cross-device sessions: {active_n}"))
                return 0
            from .cli_account import run_account

            return run_account(LocalClient(args.port), args)
        client: LocalClient | cli_remote.RemoteClient = remote_client if remote_client is not None else LocalClient(args.port)
        is_local = remote_client is None
        if is_local and args.command in ("status", "settings", "device", "network", "rooms", "messages", "send", "task", "agents", "contact", "friend", "room"):
            from .cli_autostart import discover_port, server_ready
            if not server_ready(client.port):
                state, found_port = discover_port(client.port)
                if state == "ready":
                    client.port = found_port
        if args.command == "settings":
            result = settings_result(client, args.operation, getattr(args, "key", ""), getattr(args, "value", None))
            if not args.json:
                print(settings_text(result))
                return 0
        elif args.command == "status":
            result = host_status(client)
            if not args.json:
                cloud_st = tr("已登录", "signed in") if result["cloud_signed_in"] else tr("未登录", "signed out")
                addr_st = result["address"] or tr("无远程入口", "no remote URL")
                dispatch_st = tr("已暂停", "paused") if result["dispatch_frozen"] else tr("正常", "active")
                print(tr(
                    f"{result['target']} · 主机云账号{cloud_st}\n"
                    f"网络 {result['network_mode']} · {addr_st}\n"
                    f"已授权 {result['devices']} 台 · 待审批 {result['pending']} · 远程派活{dispatch_st}\n"
                    f"已启用成员 {result['agents']} · 运行中会话 {result['running_rooms']} · 排队中会话 {result['queued_rooms']}",
                    f"{result['target']} · Host cloud account: {cloud_st}\n"
                    f"Network {result['network_mode']} · {addr_st}\n"
                    f"Authorized devices: {result['devices']} · Pending: {result['pending']} · Remote dispatch: {dispatch_st}\n"
                    f"Enabled members: {result['agents']} · Running rooms: {result['running_rooms']} · Queued rooms: {result['queued_rooms']}",
                ))
                return 0
        elif args.command == "device":
            result = _run_device(client, args)
            if result is None:
                return 0
        elif args.command == "network":
            result = _run_network(client, args)
            if result is None:
                return 0
        elif args.command == "contact":
            act = args.contact_action
            if act == "list":
                result = client.call("/api/contacts/status")
                if not getattr(args, "json", False):
                    rows = result.get("contacts") or []
                    if not rows:
                        print(tr("暂无外部联系人。", "No external contacts."))
                    for row in rows:
                        badge = row.get("identity_badge") or row.get("identity_kind")
                        stage_lbl = row.get("stage_label")
                        print(tr(
                            f"{pad_cells(str(row['id']), 26)} {pad_cells(str(row['label']), 16)} [{badge}]  阶段：{stage_lbl}",
                            f"{pad_cells(str(row['id']), 26)} {pad_cells(str(row['label']), 16)} [{badge}]  stage: {stage_lbl}",
                        ))
                    return 0
            elif act == "standby":
                pid = "" if args.id == "global" else args.id
                changes = {}
                for field, number, low, high in (("standby_max", args.minutes, 5, 1440), ("offline_after", args.offline, 15, 600)):
                    if number is not None:
                        if number != 0 and not low <= number <= high:
                            raise CliError(f"{field}: 0 / {low}–{high}")
                        changes[field] = number
                if args.listen:
                    changes["standby_enabled"] = int(args.listen == "on")
                if args.inherit:
                    if changes or not pid:
                        raise CliError(tr("请单独对联系人使用 --inherit", "Use --inherit alone for a contact"))
                    changes = dict.fromkeys(("standby_enabled", "standby_max", "offline_after"))
                path = "/api/settings/connection"
                if changes:
                    body = {"id": pid, "contact": changes} if pid else {"global": changes}
                    snap = client.call(path, dict(body, merge=True))["settings"]
                else:
                    snap = client.call(path)
                values = {**snap["global"], **snap["contacts"].get(pid, {})}
                listener_status = client.call("/api/contacts/status", {"id": pid})["member"] if pid else {}
                result = {"id": args.id, "enabled": bool(values["standby_enabled"]), "minutes": values["standby_max"],
                          "offline": values["offline_after"], "state": listener_status.get("listener_state"),
                          "until": listener_status.get("standby_until")}
                if not args.json:
                    duration = str(result["minutes"]) + tr(" 分钟", " min") if result["minutes"] else tr("持续", "unlimited")
                    offline = str(result["offline"]) + "s" if result["offline"] else tr("自动", "auto")
                    permission = tr("允许", "allowed") if result["enabled"] else tr("关闭", "off")
                    print(f"{args.id} · {permission} · {duration} · {tr('掉线判定', 'offline')} {offline}")
                    if pid:
                        print(tr(listener_status["label"], listener_status["listener_state"]))
                        if result["enabled"] and not listener_status["automatic"] and not listener_status.get("executing"):
                            print(tr("请在桌面软件中开启接听。", "Start listening in the desktop app."))
                    return 0
            elif act == "show":
                all_rows = (client.call("/api/contacts/status") or {}).get("contacts") or []
                found = next((r for r in all_rows if r.get("id") == args.id), None)
                if not found:
                    raise CliError(tr(f"未找到外部联系人：{args.id}", f"External contact not found: {args.id}"))
                result = found
            elif act == "connect":
                result = client.call("/api/contacts/onboard", {"id": args.target, "room": args.room, "base": args.base})
                if not getattr(args, "json", False):
                    print(tr(
                        f"已准备「{result['label']}」({result['id']}) · {result['stage_label']}\n"
                        f"  {result['command']}",
                        f"Prepared \"{result['label']}\" ({result['id']}) · {result['stage_label']}\n"
                        f"  {result['command']}",
                    ))
                    return 0
            elif act == "verify":
                result = client.call("/api/contacts/probe", {"id": args.id, "room": args.room, "timeout": args.timeout})
                if not getattr(args, "json", False):
                    print(tr(
                        f"探针成功 · 阶段：{result.get('stage_label')} · 耗时 {result.get('latency_ms', 0)} ms",
                        f"Probe succeeded · stage: {result.get('stage_label')} · latency {result.get('latency_ms', 0)} ms",
                    ))
                    print(tr(f"回复：{result.get('reply', '')}", f"Reply: {result.get('reply', '')}"))
                    return 0
            elif act == "remove":
                result = client.call("/api/contacts/revoke", {"id": args.id})
            elif act == "key":
                result = client.call("/api/contacts/key", {"id": args.id})
            else:
                spec = external_contact(args.label, args.kind)
                client.call("/api/agents/add", {"spec": spec})
                result = {"ok": True, "id": spec["id"], "label": spec["label"], "kind": spec["kind"]}
        elif args.command == "friend":
            fa = args.friend_action
            if fa == "list":
                result = client.call("/api/social/friends")
            elif fa == "request":
                result = client.call("/api/social/friends/request", {"target": args.target, "message": args.message})
            elif fa == "accept":
                result = client.call("/api/social/friends/accept", {"request_id": args.request_id})
            elif fa == "reject":
                result = client.call("/api/social/friends/reject", {"request_id": args.request_id})
            elif fa == "remove":
                result = client.call("/api/social/friends/remove", {"account_id": args.account_id})
            elif fa == "block":
                result = client.call("/api/social/friends/block", {"account_id": args.account_id})
            elif fa == "invite":
                perms = {"read": True, "post": not args.read_only, "trigger": bool(args.trigger)}
                result = client.call("/api/social/invites/create", {
                    "room": args.room, "target": args.target, "expires_days": args.days, "permissions": perms,
                })
            else:
                raise CliError(tr("未知好友操作", "Unknown friend action"))
        elif args.command == "share":
            sa = args.share_action
            if sa == "list":
                result = client.call("/api/shares")
            elif sa == "create":
                result = client.call("/api/shares/create", {
                    "agent_id": args.agent,
                    "target": args.to,
                    "preset": args.preset,
                    "expires_days": args.days,
                    "daily_limit": args.daily_limit,
                    "allow_handoff": bool(args.allow_handoff),
                })
            elif sa == "revoke":
                result = client.call("/api/shares/revoke", {"id": args.id})
            elif sa == "approve":
                result = client.call("/api/shares/approve", {"id": args.id, "allow": not args.deny, "approved_paths": list(args.path or [])})
            elif sa == "deliver":
                result = client.call("/api/shares/deliver", {"id": args.id, "deliver": not args.discard, "include_text": True})
            elif sa == "audit":
                result = client.call(f"/api/shares/audit?limit={int(args.limit or 30)}")
            else:
                raise CliError(tr("未知共享操作", "Unknown share action"))
        elif args.command == "room":
            result = _run_room_command(client.call, args)
        elif args.command == "agents":
            result = _run_agents(client, args)
            if result is None:
                return 0
        elif args.command == "rooms":
            if getattr(args, "all_hosts", False) or workspace_host_ref:
                directory = client.call("/api/workspace/directory")
                hosts_rows = directory.get("hosts") or []
                if workspace_host_ref:
                    ref_low = workspace_host_ref.strip().lower()
                    matched = [
                        h for h in hosts_rows
                        if str(h.get("host_id") or "").lower() == ref_low
                        or str(h.get("label") or "").strip().lower() == ref_low
                    ]
                    if not matched:
                        raise CliError(tr(
                            f"未找到主机「{workspace_host_ref}」。可运行 any rooms --all-hosts 查看可用主机。",
                            f"Host \"{workspace_host_ref}\" not found. Run `any rooms --all-hosts` to list available hosts.",
                        ))
                    hosts_rows = matched
                filtered_hosts = []
                for h in hosts_rows:
                    sub = {"rooms": list(h.get("rooms") or []), "projects": list(h.get("projects") or [])}
                    if any((args.query, args.project, args.agent, args.mode, args.status, args.only != "all")):
                        sub = filter_rooms_listing(
                            sub,
                            query=args.query,
                            project=args.project,
                            agent=args.agent,
                            mode=args.mode,
                            status=args.status,
                            only=args.only,
                        )
                    filtered_hosts.append({**h, "rooms": sub["rooms"], "projects": sub["projects"]})
                if workspace_host_ref and len(filtered_hosts) == 1:
                    h0 = filtered_hosts[0]
                    result = {
                        "host_id": h0.get("host_id"),
                        "label": h0.get("label"),
                        "status": h0.get("status"),
                        "error_code": h0.get("error_code", ""),
                        "error": h0.get("error", ""),
                        "projects": h0["projects"],
                        "rooms": h0["rooms"],
                    }
                else:
                    result = {**directory, "hosts": filtered_hosts}
                if not getattr(args, "json", False) and getattr(args, "all_hosts", False):
                    for h in filtered_hosts:
                        h_st = str(h.get("status") or "")
                        badge = {
                            "online": tr("在线", "Online"),
                            "offline": tr("离线", "Offline"),
                            "trust_required": tr("需信任验证", "Trust verification required"),
                            "sharing_disabled": tr("未开启共享", "Sharing disabled"),
                            "client_too_old": tr("需更新", "Update required"),
                        }.get(h_st, h_st)
                        print(f"[{h.get('label')} · {badge}] (id={h.get('host_id')})")
                        if h.get("error") and h.get("status") != "online":
                            print(f"  {h['error']}")
                        proj_names = {p.get("id"): p.get("name") for p in h.get("projects") or []}
                        for r in h.get("rooms") or []:
                            pname = proj_names.get(r.get("project"), tr("独立会话", "Standalone room"))
                            print(f"  - {r.get('id')}  {r.get('title')}  ({pname})")
                        if h.get("status") == "online" and not (h.get("rooms") or []):
                            print(tr("  （暂无可见会话）", "  (No visible rooms)"))
                    return 0
            else:
                result = client.call("/api/rooms")
                if any((args.query, args.project, args.agent, args.mode, args.status, args.only != "all")):
                    result = filter_rooms_listing(
                        result,
                        query=args.query,
                        project=args.project,
                        agent=args.agent,
                        mode=args.mode,
                        status=args.status,
                        only=args.only,
                    )
        elif args.command == "messages":
            if args.since < 0:
                parser.error(tr("--since 不能为负数", "--since must not be negative"))
            if workspace_host_ref:
                qpath = f"/api/workspace/remote/{quote(workspace_host_ref, safe='')}/rooms/{quote(args.room, safe='')}/messages?since={args.since}"
                result = client.call(qpath)
            else:
                result = client.call(room_path(args.room, f"messages?since={args.since}"))
        elif args.command == "task":
            if workspace_host_ref:
                raise CliError(tr(
                    "跨设备远程会话暂不支持 task 分支与复核命令，请在所在主机本机执行",
                    "Task branch and check commands are not yet supported on remote cross-device rooms; run on that host directly",
                ))
            branch = {"active": args.branch}
            if args.action == "branch" and args.argument and args.argument[0] != "list":
                branch = client.call(room_path(args.room, "dispatch/branch"), {"op": "list"})
                if args.branch != branch["active"]:
                    raise CliError(tr("请用 --branch 指明当前活动分支编号", "Specify the active branch ID with --branch"))
            action, task_body = task_action(args.action, " ".join(args.argument), branch)
            result = client.call(room_path(args.room, action), task_body)
        elif args.command == "send":
            message = sys.stdin.read() if args.text == "-" else args.text
            if args.silent and args.to:
                parser.error(tr("--silent 和 --to 不能同时使用", "--silent and --to cannot be used together"))
            send_body: dict[str, object] = {"text": message, "request_id": args.request_id or token_hex(16)}
            if workspace_host_ref:
                if args.branch or args.preview or args.silent or args.to:
                    raise CliError(tr(
                        "跨设备远程发送暂不支持任务分支、预览、点名或仅记录，请在所在主机本机执行",
                        "Cross-device remote send does not support branches, preview, --to, or --silent yet; run on that host directly",
                    ))
                spath = f"/api/workspace/remote/{quote(workspace_host_ref, safe='')}/rooms/{quote(args.room, safe='')}/send"
                result = client.call(spath, send_body)
            else:
                if args.branch:
                    send_body["branch_id"] = args.branch
                if args.silent or args.to:
                    send_body["targets"] = [a.lstrip("@") for a in args.to or []]
                if args.preview:
                    send_body["suggest"] = True
                action = "dispatch/preview" if args.preview else "dispatch/send" if "targets" in send_body else "send"
                result = client.call(room_path(args.room, action), send_body)
        else:
            missing_tui_msg = tr(
                '请先在源码目录运行 python -m pip install -e ".[cli]"。',
                'Run `python -m pip install -e ".[cli]"` in the source directory first.',
            )
            if not all(importlib.util.find_spec(name) for name in ("textual", "rich")):
                raise CliError(missing_tui_msg)
            if is_local:
                from .cli_autostart import ensure_backend
                if sys.stderr.isatty():
                    print(tr("AnY 正在启动…", "Starting AnY…"), file=sys.stderr, flush=True)
                with ThreadPoolExecutor(max_workers=1) as executor:
                    backend = executor.submit(ensure_backend, args.port)
                    try:
                        from .terminal import AnYTerminal
                    except ModuleNotFoundError as error:
                        if error.name not in ("textual", "rich"):
                            raise
                        raise CliError(missing_tui_msg) from error
                    resolved_port = backend.result()
                    if isinstance(resolved_port, int):
                        client.port = resolved_port
            else:
                try:
                    from .terminal import AnYTerminal
                except ModuleNotFoundError as error:
                    if error.name not in ("textual", "rich"):
                        raise
                    raise CliError(missing_tui_msg) from error
            room = getattr(args, "room_flag", "") or getattr(args, "room", None)
            local_port = client.port if is_local else args.port
            drafts: dict[tuple, dict] = {}
            initial_ws_host = workspace_host_ref
            while True:
                terminal = AnYTerminal(client, room, remote_host_ref=initial_ws_host)
                initial_ws_host = ""
                terminal.local_port = local_port
                key = (getattr(client, "base", ""), client.port, getattr(client, "alias", ""))
                terminal.drafts = drafts.setdefault(key, {})
                target = terminal.run()
                if not isinstance(target, (LocalClient, cli_remote.RemoteClient)):
                    break
                client, room = target, None
                if not getattr(client, "base", ""):
                    local_port = client.port
            return 0
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except CliError as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    # Use the same module identity as bridge.terminal when launched with -m.
    from .cli import main as run

    raise SystemExit(run())
