"""Terminal entry point and local AnY HTTP client."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import importlib.util
import json
import os
import sys
import time
from http.cookies import CookieError, SimpleCookie
from secrets import token_hex
from threading import Lock
from urllib.parse import quote, urlsplit

from .version import CLI_VERSION, VERSION


class CliError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def room_path(room, action):
    return f"/api/r/{quote(room, safe='')}/{action}"


def external_contact(label, kind):
    label = label.strip()
    if not label:
        raise CliError("请填写联系人名称")
    prefix = "person" if kind == "user" else "harness"
    return {"id": f"{prefix}-{token_hex(8)}", "label": label, "kind": kind,
            "driver": "external", "enabled": True}


def _share_base(value):
    value = value.strip()
    message = "请输入对方能访问的 AnY 地址，例如 https://any.example.com"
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
        raise CliError("有效期必须是秒数（或 7d / 30d / 90d / never）") from error


def share_options(call, base="", *, days=None, read_only=False, trigger=False):
    if days is not None and not 1 <= days <= 30:
        raise CliError("邀请有效期必须为 1 到 30 天")
    if base:
        base = _share_base(base)
    else:
        info = call("/api/server/info")
        preferred = info.get("preferred_public_base")
        if preferred:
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
        raise CliError("后台未返回可用的邀请链接")
    return {"id": room, "url": result["url"], "invite": result.get("invite"), "expires": result.get("expires")}


def _add_collaboration_commands(commands):
    contact = commands.add_parser("contact", help="管理外部联系人、外部 Agent 接入向导与连通性验证")
    contact_actions = contact.add_subparsers(dest="contact_action", required=True)
    c_list = contact_actions.add_parser("list", help="列出所有外部联系人（区分账号联系人/访客/外部 Agent 与接入阶段）")
    c_list.add_argument("--json", action="store_true")
    c_show = contact_actions.add_parser("show", help="查看单个外部联系人详情与接入阶段")
    c_show.add_argument("id", help="联系人 ID")
    c_show.add_argument("--json", action="store_true")
    c_conn = contact_actions.add_parser("connect", help="一键创建/重连外部 Agent 并输出可执行接入命令")
    c_conn.add_argument("target", help="外部 Agent 名称或已有联系人 ID")
    c_conn.add_argument("--room", default="", help="顺便加入的会话 ID")
    c_conn.add_argument("--base", default="", help="指定主机对外访问地址")
    c_conn.add_argument("--json", action="store_true")
    c_ver = contact_actions.add_parser("verify", help="向外接 Agent 发送真实环回探针并等待回复")
    c_ver.add_argument("id", help="外部 Agent 联系人 ID")
    c_ver.add_argument("--room", default="", help="指定验证会话 ID")
    c_ver.add_argument("--timeout", type=float, default=8.0, help="探针超时秒数（默认 8 秒）")
    c_ver.add_argument("--json", action="store_true")
    c_rem = contact_actions.add_parser("remove", help="立即撤销外部联系人/执行端凭据")
    c_rem.add_argument("id", help="联系人 ID")
    c_rem.add_argument("--json", action="store_true")
    add = contact_actions.add_parser("add", help="添加其他设备上的 Agent 或其他用户")
    add.add_argument("label", help="联系人名称")
    add.add_argument("--kind", choices=("agent", "user"), default="agent", help="联系人类型（默认 agent）")
    key = contact_actions.add_parser("key", help="生成接入密钥，替换此前生成的联系人密钥")
    key.add_argument("id", help="联系人 ID")

    friend = commands.add_parser("friend", help="管理云账号好友与定向房间邀请")
    friend_actions = friend.add_subparsers(dest="friend_action", required=True)
    f_list = friend_actions.add_parser("list", help="列出好友、待处理申请与黑名单")
    f_list.add_argument("--json", action="store_true")
    f_req = friend_actions.add_parser("request", help="向指定用户名或账号 ID 发送好友申请")
    f_req.add_argument("target", help="对方用户名或账号 ID")
    f_req.add_argument("-m", "--message", default="", help="附言")
    f_req.add_argument("--json", action="store_true")
    f_acc = friend_actions.add_parser("accept", help="同意好友申请")
    f_acc.add_argument("request_id", help="申请 ID")
    f_acc.add_argument("--json", action="store_true")
    f_rej = friend_actions.add_parser("reject", help="拒绝好友申请")
    f_rej.add_argument("request_id", help="申请 ID")
    f_rej.add_argument("--json", action="store_true")
    f_rm = friend_actions.add_parser("remove", help="删除好友")
    f_rm.add_argument("account_id", help="好友账号 ID")
    f_rm.add_argument("--json", action="store_true")
    f_blk = friend_actions.add_parser("block", help="拉黑指定账号")
    f_blk.add_argument("account_id", help="账号 ID")
    f_blk.add_argument("--json", action="store_true")
    f_inv = friend_actions.add_parser("invite", help="向指定好友发送账号绑定定向房间邀请")
    f_inv.add_argument("room", help="会话 ID")
    f_inv.add_argument("target", help="好友用户名或账号 ID")
    f_inv.add_argument("--days", type=int, default=7, help="有效期天数（1-30）")
    f_inv.add_argument("--read-only", action="store_true", help="只读权限")
    f_inv.add_argument("--trigger", action="store_true", help="允许唤起 AI")
    f_inv.add_argument("--json", action="store_true")

    room = commands.add_parser("room", help="新建会话或生成分享链接")
    room_actions = room.add_subparsers(dest="room_action", required=True)
    new = room_actions.add_parser("new", help="新建会话，可同时生成邀请链接")
    new.add_argument("title", help="会话名称")
    location = new.add_mutually_exclusive_group()
    location.add_argument("--project", help="已有项目 ID")
    location.add_argument("--workdir", help="独立会话的工作文件夹")
    new.add_argument("--agent", action="append", default=[], help="加入已启用的联系人 ID，可重复")
    new.add_argument("--share", action="store_true", help="建好后生成访客邀请链接")
    share = room_actions.add_parser("share", help="为已有会话生成访客邀请链接")
    share.add_argument("room", help="会话 ID")
    for action in (new, share):
        action.add_argument("--base", default="", help="对方能访问的 AnY 地址，默认使用后台公布的地址")
        action.add_argument("--days", type=int, help="邀请有效期（1 到 30 天，默认跟随主机设置）")
        permissions = action.add_mutually_exclusive_group()
        permissions.add_argument("--read-only", action="store_true", help="访客只读")
        permissions.add_argument("--trigger", action="store_true", help="允许访客发言并唤起 AI")

    arch = commands.add_parser("arch", help="查看或编辑项目工程空间（拓扑、扫描、反向透视、落盘）")
    arch_actions = arch.add_subparsers(dest="arch_action", required=True)
    arch_actions.add_parser("workspaces", help="列出可访问项目的工程空间工作区")
    arch_scan = arch_actions.add_parser("scan", help="离线增量扫描项目结构")
    arch_scan.add_argument("--project", default="", help="项目 ID")
    arch_scan.add_argument("--workdir", default="", help="工作目录路径")
    arch_scan.add_argument("--force", action="store_true", help="忽略缓存全量重扫")
    arch_tree = arch_actions.add_parser("tree", help="查看当前层级节点与连线")
    arch_tree.add_argument("--project", default="", help="项目 ID")
    arch_tree.add_argument("--workdir", default="", help="工作目录路径")
    arch_tree.add_argument("--parent", default="", help="父节点 ID（留空看顶层）")
    arch_tree.add_argument("--roles", default="", help="文件角色过滤，逗号分隔，如 source,test")
    arch_node = arch_actions.add_parser("node", help="查看节点详情与导出符号")
    arch_node.add_argument("id", help="节点 ID")
    arch_node.add_argument("--project", default="", help="项目 ID")
    arch_node.add_argument("--workdir", default="", help="工作目录路径")
    arch_rev = arch_actions.add_parser("reverse", help="横向反向透视：查看节点被谁依赖及依赖了谁")
    arch_rev.add_argument("id", help="节点 ID")
    arch_rev.add_argument("--project", default="", help="项目 ID")
    arch_rev.add_argument("--workdir", default="", help="工作目录路径")
    arch_create = arch_actions.add_parser("create", help="创建规划模块节点（支持空白工程先画布后代码）")
    arch_create.add_argument("title", help="模块名称")
    arch_create.add_argument("--project", default="", help="项目 ID")
    arch_create.add_argument("--workdir", default="", help="工作目录路径")
    arch_create.add_argument("--parent", default="", help="父节点 ID")
    arch_create.add_argument("--kind", choices=("domain", "module", "group"), default="module", help="节点类型")
    arch_group = arch_actions.add_parser("group", help="组合多个节点为新容器（保留原有子节点 node_id）")
    arch_group.add_argument("title", help="新容器名称")
    arch_group.add_argument("node_ids", nargs="+", help="至少两个子节点 ID")
    arch_group.add_argument("--project", default="", help="项目 ID")
    arch_group.add_argument("--workdir", default="", help="工作目录路径")
    arch_split = arch_actions.add_parser("split", help="将容器内部分子节点拆出到新模块（保留原 node_id 与文件归属）")
    arch_split.add_argument("id", help="源容器节点 ID")
    arch_split.add_argument("move_ids", nargs="+", help="要拆出的子节点 ID")
    arch_split.add_argument("--title", default="", help="新模块名称")
    arch_split.add_argument("--project", default="", help="项目 ID")
    arch_split.add_argument("--workdir", default="", help="工作目录路径")
    arch_ungroup = arch_actions.add_parser("ungroup", help="拆散容器并保留或自动恢复关联声明边")
    arch_ungroup.add_argument("id", help="容器节点 ID")
    arch_ungroup.add_argument("--project", default="", help="项目 ID")
    arch_ungroup.add_argument("--workdir", default="", help="工作目录路径")
    arch_move = arch_actions.add_parser("move", help="移动节点到其他父容器并同步写入归属")
    arch_move.add_argument("id", help="节点 ID")
    arch_move.add_argument("--parent", default="", help="目标父节点 ID（留空移至顶层）")
    arch_move.add_argument("--project", default="", help="项目 ID")
    arch_move.add_argument("--workdir", default="", help="工作目录路径")
    arch_connect = arch_actions.add_parser("connect", help="在两节点间创建架构声明连线")
    arch_connect.add_argument("source", help="源节点 ID")
    arch_connect.add_argument("target", help="目标节点 ID")
    arch_connect.add_argument("--kind", default="planned", help="连线类型")
    arch_connect.add_argument("--label", default="", help="连线说明")
    arch_connect.add_argument("--project", default="", help="项目 ID")
    arch_connect.add_argument("--workdir", default="", help="工作目录路径")
    arch_disconnect = arch_actions.add_parser("disconnect", help="删除架构声明连线或待重连边")
    arch_disconnect.add_argument("edge_id", help="声明边 ID")
    arch_disconnect.add_argument("--project", default="", help="项目 ID")
    arch_disconnect.add_argument("--workdir", default="", help="工作目录路径")
    arch_undo = arch_actions.add_parser("undo", help="撤销上一步架构编辑")
    arch_undo.add_argument("--project", default="", help="项目 ID")
    arch_undo.add_argument("--workdir", default="", help="工作目录路径")
    arch_redo = arch_actions.add_parser("redo", help="重做已撤销的架构编辑")
    arch_redo.add_argument("--project", default="", help="项目 ID")
    arch_redo.add_argument("--workdir", default="", help="工作目录路径")
    arch_commit = arch_actions.add_parser("commit", help="将确认的架构声明无损落盘到 .any/arch.json")
    arch_commit.add_argument("--project", default="", help="项目 ID")
    arch_commit.add_argument("--workdir", default="", help="工作目录路径")
    for sub_p in (arch_create, arch_group, arch_split, arch_ungroup, arch_move, arch_connect, arch_disconnect, arch_undo, arch_redo, arch_commit):
        sub_p.add_argument("--base-revision", type=int, default=None, help="并发基线版本号（省略时自动读取最新）")
        sub_p.add_argument("--epoch", type=int, default=None, help="并发工作区 Epoch（省略时自动读取最新）")
        sub_p.add_argument("--request-id", default="", help="幂等请求 ID（省略时自动生成）")


def _arch_write_envelope(call, project: str, workdir: str, args) -> dict[str, object]:
    base_rev = getattr(args, "base_revision", None)
    epoch = getattr(args, "epoch", None)
    req_id = getattr(args, "request_id", "") or f"cli-{token_hex(8)}"
    ws_id = getattr(args, "workspace_id", "") or ""
    if not ws_id or base_rev is None or epoch is None:
        params = []
        if project:
            params.append(f"project={quote(project, safe='')}")
        if workdir:
            params.append(f"workdir={quote(workdir, safe='')}")
        snap = call("/api/arch/graph" + (("?" + "&".join(params)) if params else ""))
        ws_id = ws_id or (snap.get("workspace_id") or "")
        if base_rev is None:
            base_rev = snap.get("revision")
        if epoch is None:
            epoch = snap.get("workspace_epoch")
    return {
        "project": project,
        "workdir": workdir,
        "workspace_id": ws_id,
        "workspace_epoch": epoch,
        "base_revision": base_rev,
        "request_id": req_id,
    }


def _run_arch_command(call, args):
    act = args.arch_action
    if act == "workspaces":
        return call("/api/arch/workspaces")
    project = getattr(args, "project", "") or ""
    workdir = getattr(args, "workdir", "") or ""
    if act == "scan":
        return call("/api/arch/scan", {"project": project, "workdir": workdir, "force": bool(args.force)})
    if act == "tree":
        params = []
        if project:
            params.append(f"project={quote(project, safe='')}")
        if workdir:
            params.append(f"workdir={quote(workdir, safe='')}")
        if args.parent:
            params.append(f"parent={quote(args.parent, safe='')}")
        if args.roles:
            params.append(f"roles={quote(args.roles, safe='')}")
        qs = ("?" + "&".join(params)) if params else ""
        return call("/api/arch/graph" + qs)
    if act in ("node", "reverse"):
        params = [f"id={quote(args.id, safe='')}"]
        if project:
            params.append(f"project={quote(project, safe='')}")
        if workdir:
            params.append(f"workdir={quote(workdir, safe='')}")
        endpoint = "/api/arch/node" if act == "node" else "/api/arch/reverse"
        return call(endpoint + "?" + "&".join(params))
    env = _arch_write_envelope(call, project, workdir, args)
    if act == "create":
        return call("/api/arch/edit", {
            **env,
            "action": "create_node",
            "title": args.title,
            "kind": args.kind,
            "parent_id": args.parent or None,
            "structure_state": "planned",
            "impl_state": "missing",
        })
    if act == "group":
        return call("/api/arch/edit", {
            **env,
            "action": "group",
            "title": args.title,
            "node_ids": list(args.node_ids),
        })
    if act == "split":
        return call("/api/arch/edit", {
            **env,
            "action": "split",
            "id": args.id,
            "move_ids": list(args.move_ids),
            "new_title": args.title or "",
        })
    if act == "ungroup":
        return call("/api/arch/edit", {**env, "action": "ungroup", "id": args.id})
    if act == "move":
        return call("/api/arch/edit", {**env, "action": "move", "id": args.id, "parent_id": args.parent or None})
    if act == "connect":
        return call("/api/arch/edit", {
            **env,
            "action": "connect",
            "source": args.source,
            "target": args.target,
            "kind": args.kind,
            "label": args.label,
        })
    if act == "disconnect":
        return call("/api/arch/edit", {**env, "action": "disconnect", "edge_id": args.edge_id})
    if act in ("undo", "redo"):
        return call("/api/arch/edit", {**env, "action": act})
    if act == "commit":
        return call("/api/arch/commit", env)
    raise CliError(f"不支持的 arch 子命令：{act}")


def _run_room_command(call, args):
    sharing_existing = args.room_action == "share"
    options = None
    if sharing_existing or args.share:
        options = share_options(call, args.base, days=args.days,
                                read_only=args.read_only, trigger=args.trigger)
    elif args.base or args.days is not None or args.read_only or args.trigger:
        raise CliError("新建会话时需加 --share 才能设置邀请选项")
    if sharing_existing:
        return share_room(call, args.room, options)

    data = {"title": args.title, "participants": args.agent}
    if args.project:
        data["project"] = args.project
    if args.workdir:
        data["workdir"] = os.path.abspath(os.path.expanduser(args.workdir))
    created = call("/api/rooms/new", data)
    if options is None:
        return created
    room = created["id"]
    try:
        return share_room(call, room, options)
    except CliError as error:
        raise CliError(f"已创建会话 {room}，生成分享链接失败。可用 any room share {room} 重试。{error}") from error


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
            raise CliError(f"无法连接本机 AnY（127.0.0.1:{self.port}）。请运行 any 打开客户端，或运行 any serve 启动后台。") from error
        finally:
            conn.close()

    def call(self, path, data=None):
        with self._lock:
            if not self._token:
                status, headers, _ = self._request("/")
                cookie = SimpleCookie()
                try:
                    cookie.load(headers.get("Set-Cookie", ""))
                except CookieError as error:
                    raise CliError("无法读取 AnY 本机会话。") from error
                if status != 200 or "rt_owner" not in cookie:
                    raise CliError("这个端口没有可用的 AnY 本机会话。")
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
            detail = (payload.get("error") or payload.get("msg")) if isinstance(payload, dict) else None
            raise CliError(detail or f"AnY 请求失败（HTTP {status}）。", status)
        if not isinstance(payload, dict):
            raise CliError("AnY 返回了无法识别的响应。")
        return payload

    def upload(self, room, file_path):
        from pathlib import Path
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            raise CliError(f"找不到文件：{p}")
        size = p.stat().st_size
        if size <= 0 or size > 25 * 1024 * 1024:
            raise CliError("附件必须大于 0 字节且不超过 25 MB。")
        with self._lock:
            if not self._token:
                status, headers, _ = self._request("/")
                cookie = SimpleCookie()
                try:
                    cookie.load(headers.get("Set-Cookie", ""))
                except CookieError as error:
                    raise CliError("无法读取 AnY 本机会话。") from error
                if status != 200 or "rt_owner" not in cookie:
                    raise CliError("这个端口没有可用的 AnY 本机会话。")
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
            raise CliError(f"上传失败：{error}") from error
        finally:
            conn.close()
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            payload = None
        if not 200 <= response.status < 300 or not isinstance(payload, dict):
            detail = payload.get("error") if isinstance(payload, dict) else None
            raise CliError(detail or f"上传失败（HTTP {response.status}）。", response.status)
        return payload


def port_number(value):
    message = "端口应为 1 到 65535 之间的整数"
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
    print(f"数据目录：{report['data_dir']}")
    b_desc = f"运行中 (127.0.0.1:{found_port})" if state == "ready" else (f"未启动（可用端口 {found_port}）" if state == "free" else "端口段被占用")
    print(f"本机核心：{b_desc}")
    print("本机工具检测：")
    for name, found in tools.items():
        print(f"  - {name:<10} {'✓ ' + found if found else '✗ 未在 PATH 中找到'}")
    return 0


def _run_cli_update(*, check_only: bool, as_json: bool) -> int:
    from . import cli_updater

    result = cli_updater.check()
    if not check_only and result.get("state") == "available" and result.get("release"):
        if not result.get("can_install"):
            if as_json:
                print(json.dumps({**result, "error": "当前为源码模式，请在源码目录运行 git pull 更新。"}, ensure_ascii=False))
            else:
                print(
                    f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）。\n"
                    "当前不是通过官方终端安装脚本部署的环境，请在源码目录运行 git pull 更新。",
                    file=sys.stderr,
                )
            return 1
        try:
            installed = cli_updater.install_update(result["release"])
        except Exception as error:
            if as_json:
                print(json.dumps({**result, "state": "error", "error": str(error)}, ensure_ascii=False))
            else:
                print(f"AnY CLI 更新失败：{error}", file=sys.stderr)
            return 1
        if as_json:
            print(json.dumps(installed, ensure_ascii=False))
        else:
            print(f"AnY CLI 已更新至 v{installed['installed']}（commit {installed['commit'][:7]}），桌面端未受影响。")
            print("重新运行 any 即可使用新版 CLI。")
        return 0

    if as_json:
        out = {k: v for k, v in result.items() if k != "release"}
        print(json.dumps(out, ensure_ascii=False))
    elif result["state"] == "error":
        print(f"检查 AnY CLI 更新失败：{result['error']}", file=sys.stderr)
        return 1
    elif result["state"] == "available":
        print(f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）。")
        if result["notes"]:
            print(result["notes"])
        print("运行 any update（或在终端内输入 /update install）即可独立更新 CLI。" if result["can_install"]
              else "当前为源码模式，请在源码目录运行 git pull 更新。")
    else:
        print(f"AnY CLI 当前已是最新版本（v{result['current']}，桌面端后台 v{VERSION}，两者独立更新）。")
    return 1 if result["state"] == "error" else 0


def _add_device_commands(commands):
    device = commands.add_parser("device", help="管理这台 AnY 主机的配对设备、登录审批和执行权限")
    actions = device.add_subparsers(dest="device_action", required=True)
    actions.add_parser("list", help="列出主机连接与执行设备").set_defaults(endpoint="", fields=())
    pending = actions.add_parser("pending", help="查看待审批的设备用户登录请求")
    pending.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    add_dev = actions.add_parser("add", help="自动选用推荐地址，生成设备配对链接")
    add_dev.add_argument("--label", default="个人设备", help="设备名称")
    add_dev.add_argument("--base", default="", help="设备可访问的 AnY 地址，默认使用后台推荐主入口")
    add_dev.add_argument("--ttl", default="", help="连接有效期（如 7d / 30d / 90d / never）")
    add_dev.add_argument("--quick", action="store_true", help="扫码/打开即连，无需 6 位验证码确认（仅本机可用）")
    add_dev.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    qr_dev = actions.add_parser("qr", help="生成一次性直连二维码，作废上一个直连码（免 6 位验证码）")
    qr_dev.add_argument("--label", default="手机设备", help="设备名称")
    qr_dev.add_argument("--base", default="", help="设备可访问的 AnY 地址，默认使用后台推荐主入口")
    qr_dev.add_argument("--ttl", default="", help="连接有效期（默认 30d，可选 5m 至 90d 或 never）")
    qr_dev.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    cancel = actions.add_parser("cancel", help="作废未使用的接入码，不撤销已连接设备")
    cancel.add_argument("id", help="接入码 ID")
    pair = actions.add_parser("pair", help="生成一次性个人设备配对链接")
    pair.add_argument("base", nargs="?", default="", help="新设备可以访问的 AnY 地址（留空自动选用推荐主入口）")
    pair.add_argument("--label", default="个人设备")
    pair.add_argument("--quick", action="store_true", help="扫码/打开即连，无需 6 位验证码确认（仅本机可用）")
    pair.add_argument("--ttl", default="", help="连接有效期（如 7d / 30d / 90d / never）")
    pair.set_defaults(endpoint="/code", fields=("base", "label", "personal"), personal=True)
    status = actions.add_parser("pair-status", help="查询配对请求状态")
    status.add_argument("id")
    approve = actions.add_parser("approve", help="输入新设备上的 6 位验证码批准登录（支持 6 位码或 <code_id> <6位码>）")
    approve.add_argument("target", help="请求 ID 或配对 ID，地址登录也可仅输入 6 位码")
    approve.add_argument("check", nargs="?", default="", help="当首参为配对码 ID 时填入 6 位验证码")
    dup_group = approve.add_mutually_exclusive_group()
    dup_group.add_argument("--replace", nargs="?", const="__auto__", default="", help="替换同名已有设备（保留权限，可省略设备 ID 自动匹配）")
    dup_group.add_argument("--new", action="store_true", help="强制作为新设备添加（同名时自动编号）")
    approve.add_argument("--ttl", default="", help="连接有效期（如 7d / 30d / 90d / never）")
    reject = actions.add_parser("reject", help="拒绝待审批的设备登录请求")
    reject.add_argument("id", help="待审批请求 ID（通过 any device pending 查看）")
    revoke = actions.add_parser("revoke", help="撤销已配对设备")
    revoke.add_argument("id")
    revoke.set_defaults(endpoint="/revoke", fields=("id",))
    cfg = actions.add_parser("config", help="修改已配对设备的名称或连接有效期")
    cfg.add_argument("id", help="设备 ID")
    cfg.add_argument("--label", help="新的设备名称")
    cfg.add_argument("--ttl", help="连接有效期（秒数或 7d / 30d / 90d / never）")
    actions.add_parser("pause", help="暂停远程派活").set_defaults(endpoint="/pause", fields=())
    actions.add_parser("resume", help="在执行电脑恢复远程派活").set_defaults(endpoint="/resume", fields=())
    actions.add_parser("management-keys", help="生成或轮换审批和恢复密钥").set_defaults(endpoint="/management-keys", fields=())
    workspace = actions.add_parser("workspace", help="开放或收回指定会话工作目录的远程干活权限")
    workspace.add_argument("room")
    workspace.add_argument("decision", choices=("allow", "deny"))
    worker = actions.add_parser("worker-create", help="为多个外部 Agent 生成同一份执行设备凭证")
    worker.add_argument("label")
    worker.add_argument("agents", nargs="+")
    worker.set_defaults(endpoint="/workers/create", fields=("label", "agents"))
    worker_revoke = actions.add_parser("worker-revoke", help="撤销执行设备及其挂载的 Agent")
    worker_revoke.add_argument("id")
    worker_revoke.set_defaults(endpoint="/workers/revoke", fields=("id",))
    runner = actions.add_parser("guest-runner", help="设置隔离讨论镜像，传空字符串停用")
    runner.add_argument("id")
    runner.add_argument("image")
    transfer = actions.add_parser("agent-transfer", help="停用本机执行实例并输出目标电脑的 Agent 交接数据")
    transfer.add_argument("id")
    transfer.add_argument("target")
    accept = actions.add_parser("agent-accept", help="在目标电脑接收 Agent 交接数据")
    accept.add_argument("id")
    accept.add_argument("file", help="交接 JSON 文件，使用 - 从标准输入读取")
    actions.add_parser("cloud-bind", help="把本机加入已登录云账号的受信任主机")
    recover = actions.add_parser("cloud-recover", help="经云账号撤销所有旧主机访问凭证")
    recover.add_argument("--email", help="设备名额已用完时，用原云账号的邮箱验证码恢复")

    net = commands.add_parser("network", help="查看或切换主机网络访问模式（仅本机 / 私有网络自动直连 / 自定义域名 / 云中继）")
    net_actions = net.add_subparsers(dest="network_action")
    net_status = net_actions.add_parser("status", help="查看当前网络模式与首选主入口")
    net_status.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    net_mode = net_actions.add_parser("mode", help="切换网络模式")
    net_mode.add_argument("mode", choices=("local_only", "direct", "custom_domain", "cloud_relay"), help="目标网络模式")
    net_mode.add_argument("--url", default="", help="当 mode 为 custom_domain 时填写自定义对外域名或反代地址")
    net_mode.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    net_url = net_actions.add_parser("set-url", help="保存自定义对外域名或反代地址并切换为 custom_domain 模式")
    net_url.add_argument("url", help="例如 https://any.example.com")
    net_url.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    net.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    conn = commands.add_parser("connect", help="以设备用户身份连接远程 AnY 主机（支持主机地址或配对链接）")
    conn.add_argument("target", help="远程主机地址（如 https://any.example.com 或私有网络地址）或配对链接")
    conn.add_argument("--name", default="", help="为这台主机起个别名（用于 --host 或 any use）")
    conn.add_argument("--label", default="", help="在目标主机上显示的设备名称")
    conn.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    hosts = commands.add_parser("hosts", help="查看、切换或移除已连接的远程 AnY 主机")
    host_actions = hosts.add_subparsers(dest="hosts_action")
    discover = host_actions.add_parser("discover", help="查找同账号的云中继主机")
    discover.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    host_list = host_actions.add_parser("list", help="列出所有已保存的远程主机")
    host_list.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    host_use = host_actions.add_parser("use", help="切换默认目标主机（填 local 切回本机）")
    host_use.add_argument("alias", help="主机别名或 local")
    host_rm = host_actions.add_parser("remove", help="移除已保存的远程主机凭证")
    host_rm.add_argument("alias", help="主机别名")
    hosts.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    use_cmd = commands.add_parser("use", help="切换默认目标主机（any use <别名> 或 any use local）")
    use_cmd.add_argument("alias", help="远程主机别名，或 local 切回本机")

    join_cmd = commands.add_parser("join", help="以游客身份加入远程 AnY 邀请会话")
    join_cmd.add_argument("invite", help="房主发来的完整邀请链接")
    join_cmd.add_argument("--name", default="", help="在会话中显示的称呼")
    join_cmd.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    commands.add_parser("leave", help="退出当前游客会话并清除本地游客凭证")

    guest = commands.add_parser("guest", help="以当前已加入的游客身份查看或参与受邀会话")
    guest_actions = guest.add_subparsers(dest="guest_action", required=True)
    guest_actions.add_parser("rooms", help="列出已受邀会话")
    g_msg = guest_actions.add_parser("messages", help="读取受邀会话消息")
    g_msg.add_argument("room", help="会话 ID")
    g_msg.add_argument("--since", type=int, default=0, help="游标")
    g_send = guest_actions.add_parser("send", help="在受邀会话发言")
    g_send.add_argument("room", help="会话 ID")
    g_send.add_argument("text", help="消息内容，使用 - 从标准输入读入")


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
                str(pobj.get("name") or "独立会话"),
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
            status = ("已验证" if item.get("connected") else "待信任/配对") if is_bridge else (
                "MCP 待命中" if item.get("desktop_standby") else "MCP 已连接，未接听" if item.get("desktop_recent") else (
                    "已配置" if (item.get("desktop_configured") or item.get("mcp_configured") or item.get("mcp_installed")) else "未配置"))
            desktop.append({"id": pid, "label": item.get("desktop_label") or item.get("label") or pid, "status": status,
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
            status = "已验证" if ready else ("已配置" if item.get("cli_configured") else "未配置")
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
    if args.verify:
        pid = args.verify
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
        print(f"已发现 {payload['detected_count']} 个本机 Harness（桌面端 {len(grouped['desktop'])} · CLI 端 {len(grouped['cli'])}）")
        print("\n[桌面端]")
        if grouped["desktop"]:
            for row in grouped["desktop"]:
                print(f"  - {row['label']} (@{row['id']})  [{row['status']}]  {row['path']}")
        else:
            print("  （未检测到受支持的桌面软件）")
        print("\n[CLI 端]")
        if grouped["cli"]:
            for row in grouped["cli"]:
                print(f"  - {row['label']} (@{row['id']})  [{row['status']}]  {row['path']}")
        else:
            print("  （未检测到命令行 CLI）")
        return None
    return payload


def target_label(client):
    if getattr(client, "base", ""):
        return "远程 · " + (getattr(client, "alias", "") or client.base)
    return f"本机 · 127.0.0.1:{client.port}"


def host_status(client):
    data = client.call("/api/devices")
    network = data.get("network") or {}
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
        raise CliError(f"{target_label(client)} · 应用设置仅主机所有者可操作，请在目标电脑运行 any --host local settings list")
    current = client.call("/api/settings/app")["settings"]
    result = {"target": target_label(client), "scope": "当前主机",
              "source": client.call("/api/server/runtime").get("data", "")}
    if action == "list":
        return {**result, "settings": current}
    if key not in current:
        raise CliError("未知设置，请运行 any settings list 查看可用字段")
    if action == "set":
        if isinstance(current[key], bool):
            if value.lower() not in ("true", "false"):
                raise CliError("布尔设置只接受 true 或 false")
            value = value.lower() == "true"
        current = client.call("/api/settings/app", {key: value})["settings"]
        result["saved"] = True
    return {**result, "key": key, "value": current[key]}


def settings_text(result):
    lines = [f"{result['target']} · {result['scope']} · {result['source']}"]
    rows = result["settings"] if "settings" in result else {result["key"]: result["value"]}
    lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in rows.items())
    if result.get("saved"):
        lines.append("已保存。默认值用于后续新建的会话、邀请或审批。")
    return "\n".join(lines)


def pending_line(req):
    kind = "配对链接" if req.get("kind") == "pair" else "地址登录"
    source = req.get("source") or ""
    deadline = time.strftime("%H:%M:%S", time.localtime(req["expires"])) if req.get("expires") else "未知"
    dup = req.get("duplicate_device")
    hint = f" · --replace 将替换 {dup['label']} ({dup['id']})" if dup else ""
    return f"{req['id']}  「{req['label']}」 · {kind} {source if source != kind else ''} · {deadline} 到期{hint}"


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
            raise CliError("无法唯一确定同名设备，请用 any device pending 核对请求 ID 和替换对象")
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
        print("当前 CLI 缺少二维码组件，请使用上方链接或更新 CLI。")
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
                print("当前没有待审批的设备登录请求。")
                return None
            for req in reqs:
                print("  - " + pending_line(req))
            print("批准命令：any device approve <请求ID或配对ID> <6位验证码> [--replace | --new]")
            return None
        return res
    if args.device_action in ("add", "pair", "qr"):
        base = getattr(args, "base", "") or ""
        if base:
            base = _share_base(base)
        else:
            info = client.call("/api/server/info")
            preferred = info.get("preferred_public_base") or info.get("tailscale_serve_url") or info.get("tailscale_url") or info.get("lan_url") or ""
            base = _share_base(preferred) if preferred else ""
        if not base:
            raise CliError("未检测到远程地址。请运行 any network status 检查网络，或提供可访问的主机地址。")
        is_quick = args.device_action == "qr" or bool(getattr(args, "quick", False))
        payload = {"base": base, "label": args.label, "personal": True}
        if is_quick:
            payload["quick"] = True
        raw_ttl = getattr(args, "ttl", "") or ""
        if raw_ttl:
            payload["ttl_seconds"] = _parse_ttl_arg(raw_ttl)
        res = client.call("/api/devices/code", payload)
        if not res.get("url"):
            raise CliError("未生成可用的设备链接，请运行 any network status 检查网络。")
        if args.device_action in ("add", "qr") and not getattr(args, "json", False):
            print(f"设备{'扫码直连' if is_quick else '配对'}链接：{res['url']}")
            ttl = res.get("ttl_seconds", payload.get("ttl_seconds", 2592000))
            duration = "永不过期" if ttl is None else (f"{ttl // 86400} 天" if ttl >= 86400 else f"{ttl // 60} 分钟")
            print(f"接入码 10 分钟内一次有效，设备授权 {duration}。作废此码：any device cancel {res['id']}")
            if is_quick:
                print("此链接免确认，已替代上一张直连码。仅供本人使用。")
                _print_qr(res["url"])
            else:
                dup = res.get("duplicate_device")
                if dup:
                    print(f"提示：已存在同名设备「{dup['label']}」（{dup['id']}），确认时可加 --replace 替换旧设备。")
                print(f"确认命令：any device approve {res.get('id')} <新设备上的6位码>")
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
            raise CliError("无法读取 Agent 交接文件") from error
        if not isinstance(data, dict):
            raise CliError("无效的 Agent 交接数据")
        return client.call("/api/agents/accept-transfer", {"id": args.id, "transfer": data.get("transfer", data)})
    if args.device_action in ("cloud-bind", "cloud-recover"):
        from getpass import getpass
        from secrets import token_hex

        if args.device_action == "cloud-bind":
            approval = getpass("已有受信任主机时输入审批密钥，首次登记直接回车：")
            return client.call("/api/devices/cloud/bind", {"approval": approval})
        recovery = getpass("云端恢复密钥：")
        payload = {"recovery": recovery, "new_recovery": token_hex(32), "new_approval": token_hex(32)}
        print("请先保存新恢复密钥和新审批密钥：", file=sys.stderr)
        print(payload["new_recovery"], payload["new_approval"], sep="\n", file=sys.stderr)
        if input("输入 YES 确认恢复并撤销其他设备：").strip() != "YES":
            raise CliError("未确认恢复")
        if args.email:
            capabilities = client.call("/api/cloud/account", {"action": "capabilities"})
            consent = capabilities.get("consent_version")
            client.call("/api/cloud/account", {"action": "host_recovery_send", "email": args.email, "consent": consent})
            code = input("请输入原账号邮箱收到的验证码（明文输入）：").strip()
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
    if as_json:
        return res
    mode_labels = {
        "local_only": "仅本机（关闭远程访问）",
        "direct": "私有网络 / 自建部署（自动直连）",
        "custom_domain": "私有网络 / 自建部署（自定义域名 / 反向代理）",
        "cloud_relay": "AnY 加密云中继",
    }
    mode = res.get("mode") or "direct"
    print(f"当前网络模式：{mode_labels.get(mode, mode)} ({mode})")
    print(f"统一对外主入口：{res.get('preferred_public_base') or '（无远程入口）'}")
    relay = res.get("cloud_relay")
    if isinstance(relay, dict) and (mode == "cloud_relay" or relay.get("public_url")):
        relay_labels = {
            "connected": "已连接",
            "connecting": "连接中",
            "reconnecting": "重连中",
            "signed_out": "未登录云账号",
            "disabled": "未启用",
            "error": "连接异常",
        }
        r_state = relay_labels.get(str(relay.get("state") or ""), str(relay.get("state") or "未启用"))
        region = f" · 节点 {relay['region']}" if relay.get("region") else ""
        print(f"云中继状态：{r_state}{region}")
        if relay.get("public_url"):
            print(f"云中继地址：{relay['public_url']}")
    if res.get("custom_base_url"):
        print(f"自定义域名：{res['custom_base_url']}")
    if res.get("tailscale_serve_url"):
        print(f"Tailscale Serve：{res['tailscale_serve_url']}")
    if res.get("tailscale_url"):
        print(f"Tailscale 直连：{res['tailscale_url']}")
    if res.get("lan_url"):
        print(f"局域网地址：{res['lan_url']}")
    hint = res.get("hostname_hint")
    if isinstance(hint, dict) and hint.get("message"):
        print(f"隐私提示：{hint['message']}")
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
            raise CliError("用法 /semantic status、off、shadow 或 suggest ui=claude backend=codex")
        owners = {}
        for pair in parts[1:]:
            topic, _, ai = pair.partition("=")
            if not topic or not ai or topic in owners:
                raise CliError("每个话题指定一位成员，例如 ui=claude backend=codex")
            owners[topic] = ai.lstrip("@")
        return "dispatch/semantic", {"mode": op, "owners": owners}
    if command == "routing":
        if op not in ("free", "lead", "named") or (op == "lead" and len(parts) < 2) or (op != "lead" and value):
            raise CliError("用法 /routing free、named 或 lead 主答 [替补1 替补2]")
        return "dispatch/settings", {"mode": op, "lead": parts[1].lstrip("@") if value else "",
                                     "backups": [a.lstrip("@") for a in parts[2:]]}
    if command == "takeover":
        if len(parts) != 2 or not op.isdecimal() or len(op) > 15:
            raise CliError("用法 /takeover 失败消息编号 替补成员")
        return "dispatch/takeover", {"failure_id": int(op), "target": value.strip().lstrip("@")}
    if command == "branch":
        if op not in ("", "list", "create", "switch", "merge") or (op not in ("", "list") and not value):
            raise CliError("用法 /branch list、create 名称、switch 分支编号或 main、merge 公开结论")
        data = {"op": op or "list", "active": branch.get("active", ""), "revision": branch.get("revision", 0)}
        if value:
            data[{"create": "name", "switch": "target", "merge": "conclusion"}.get(op, "name")] = (
                "" if op == "switch" and value == "main" else value)
        return "dispatch/branch", data
    if op in ("", "list"):
        return "dispatch/check", {"op": "list"}
    fields = [s.strip() for s in value.split("|")]
    if op not in ("record", "compare") or len(fields) != (3 if op == "record" else 2):
        raise CliError("用法 /check record 名称 | 命令和环境 | 文件1,文件2 或 /check compare 名称 | 命令和环境")
    return "dispatch/check", {"op": op, "name": fields[0], "environment": fields[1],
                              "branch_id": branch.get("active", ""), "confirmed": op == "record",
                              "files": [f.strip() for f in fields[2].split(",")] if op == "record" else []}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "member":
        from .member import main as run_member
        return run_member(argv[1:] or ["--help"])
    parser = argparse.ArgumentParser(
        prog="any",
        description="AnY 终端客户端",
        epilog="完整 CLI 使用文档：https://lugen4570-hash.github.io/AnY_Agents_and_You/cli.html",
    )
    parser.add_argument("--version", action="version", version=f"AnY CLI {CLI_VERSION}")
    parser.add_argument("--port", type=port_number, default=os.environ.get("ROUNDTABLE_PORT", "8765"),
                        help="本机后台端口（默认 8765 或 ROUNDTABLE_PORT）")
    parser.add_argument("--host", default="", help="指定远程主机别名（由 any connect 保存，填 local 强制使用本机）")
    commands = parser.add_subparsers(dest="command")
    overview = commands.add_parser("status", help="查看主机、账号、设备、成员和任务状态")
    overview.add_argument("--json", action="store_true")
    settings = commands.add_parser("settings", help="查看或修改当前主机的应用设置")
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
    commands.add_parser("member", help="连接到远程 AnY 主机，可使用 --mount 挂载多个 Agent")
    meeting = commands.add_parser("open", help="打开终端界面，可指定会话")
    meeting.add_argument("room", nargs="?", help="会话 ID")
    meeting.add_argument("--room", dest="room_flag", default="", help="指定要打开的会话 ID")
    meeting.add_argument("--host", dest="sub_host", default="", help="连接到指定远程主机别名或同账号主机 ID")
    commands.add_parser("serve", help="从源码启动后台，不打开网页")
    host_cmd = commands.add_parser("host", help="管理本机无界面常驻后台（Linux / 服务器 / 本机服务）")
    host_actions = host_cmd.add_subparsers(dest="host_action")
    host_st = host_actions.add_parser("status", help="查看常驻主机后台、数据目录、共享策略与云中继状态")
    host_st.add_argument("--json", action="store_true")
    host_start = host_actions.add_parser("start", help="以无界面常驻模式启动本机 AnY 主机后台")
    host_start.add_argument("--json", action="store_true")
    host_stop = host_actions.add_parser("stop", help="停止由 any host start 启动的常驻后台")
    host_stop.add_argument("--json", action="store_true")
    host_en = host_actions.add_parser("enable", help="配置系统用户级开机常驻服务（Linux systemd --user 等）")
    host_en.add_argument("--json", action="store_true")
    host_dis = host_actions.add_parser("disable", help="禁用并移除系统用户级常驻服务")
    host_dis.add_argument("--json", action="store_true")
    ws_cmd = commands.add_parser("workspace", help="查看或修改同账号跨设备会话共享策略")
    ws_actions = ws_cmd.add_subparsers(dest="ws_action")
    ws_pol = ws_actions.add_parser("policy", help="查看或更新本机跨设备共享模式（默认 local_only）")
    ws_pol.add_argument("--mode", choices=("local_only", "view_only", "view_post"), default="", help="共享模式")
    ws_pol.add_argument("--allow-ai", choices=("on", "off"), default="", help="是否允许跨设备发言唤起 AI")
    ws_pol.add_argument("--allow-create", choices=("on", "off"), default="", help="是否允许跨设备在已有项目下新建会话")
    ws_pol.add_argument("--json", action="store_true")
    ws_rev = ws_actions.add_parser("revoke", help="立即断开当前活跃的跨设备访问会话")
    ws_rev.add_argument("--device-id", default="", help="仅断开指定设备（留空断开全部）")
    ws_rev.add_argument("--json", action="store_true")
    rooms_cmd = commands.add_parser("rooms", help="以 JSON 或摘要列出或筛选项目和会话")
    rooms_cmd.add_argument("--host", dest="sub_host", default="", help="指定远程主机别名或同账号主机 ID")
    rooms_cmd.add_argument("--all-hosts", action="store_true", help="查看本机及同账号所有已授权主机的项目与会话")
    rooms_cmd.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    rooms_cmd.add_argument("-q", "--query", default="", help="按标题、项目名、目录或成员关键词筛选")
    rooms_cmd.add_argument("-p", "--project", default="", help="按项目 ID/名称筛选（standalone 或 独立 表示独立会话）")
    rooms_cmd.add_argument("-a", "--agent", default="", help="按参与成员 ID 筛选（如 codex、claude）")
    rooms_cmd.add_argument("-m", "--mode", choices=("", "discuss", "work"), default="", help="按会议模式筛选")
    rooms_cmd.add_argument("-s", "--status", choices=("", "active", "running", "archived", "all"), default="",
                           help="按会话状态筛选（active/running/archived/all）")
    rooms_cmd.add_argument("--only", choices=("all", "projects", "standalone"), default="all",
                           help="按范围筛选：all / projects / standalone")
    send = commands.add_parser("send", help="向指定会话发言，输出 JSON")
    send.add_argument("--host", dest="sub_host", default="", help="指定远程主机别名")
    send.add_argument("room", help="会话 ID")
    send.add_argument("--preview", action="store_true", help="预览接收者，不发送消息")
    send.add_argument("--to", action="append", help="只唤醒指定成员，可重复使用")
    send.add_argument("--silent", action="store_true", help="只记录，不唤醒")
    send.add_argument("--branch", help="当前任务分支编号")
    send.add_argument("--request-id", help="网络中断后重试同一条消息时复用的发送编号")
    send.add_argument("text", help="消息文本，使用 - 从标准输入读入")
    task = commands.add_parser("task", help="管理任务分支、讨论替补与增量复核")
    task.add_argument("--host", dest="sub_host", default="")
    task.add_argument("room", help="会话 ID")
    task.add_argument("action", choices=TASK_ACTIONS)
    task.add_argument("argument", nargs="*", help="同名斜杠命令的参数，含竖线时用引号包裹")
    task.add_argument("--branch", default="", help="当前分支编号，默认主线")
    messages = commands.add_parser("messages", help="读取指定会话消息，输出 JSON")
    messages.add_argument("--host", dest="sub_host", default="", help="指定远程主机别名")
    messages.add_argument("room", help="会话 ID")
    messages.add_argument("--since", type=int, default=0, help="上次响应的 next 游标")
    login = commands.add_parser("login", help="登录 AnY 云账号")
    login.add_argument("--provider", choices=("google", "microsoft", "github", "email"), help="选择登录方式")
    commands.add_parser("logout", help="退出此后台的云账号")
    account = commands.add_parser("account", help="查看账号状态或管理已登录设备")
    account_actions = account.add_subparsers(dest="account_action")
    account_actions.add_parser("status", help="查看云账号状态").add_argument("--json", action="store_true")
    devices_cmd = account_actions.add_parser("devices", help="列出当前账号的设备")
    devices_cmd.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    rename = account_actions.add_parser("rename", help="重命名当前设备")
    rename.add_argument("name", help="设备名称")
    revoke = account_actions.add_parser("revoke", help="下线指定设备")
    revoke.add_argument("id", help="设备列表里的 ID")
    pair_cmd = account_actions.add_parser("pair", help="生成同账号添加设备的链接")
    pair_cmd.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    upd = commands.add_parser("update", help="检查或更新 AnY CLI（与桌面端更新分离）")
    upd.add_argument("--check", action="store_true", help="只检查是否有 CLI 新版本")
    upd.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    doc = commands.add_parser("doctor", help="一键诊断本机 AnY CLI 与 Harness 环境")
    doc.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    ag_cmd = commands.add_parser("agents", help="按桌面端与 CLI 端查看本机 Harness 扫描状态、验证或设置上下文窗口")
    ag_cmd.add_argument("--scan", action="store_true", help="立即重新扫描本机已安装的桌面端与 CLI 端 Harness")
    ag_cmd.add_argument("--verify", metavar="AGENT_ID", help="一键准备并检测验证指定本机 Harness")
    ag_cmd.add_argument("--set-window", nargs=2, metavar=("AGENT_ID", "TOKENS"),
                        help="设置指定 Agent 的上下文窗口上限（如 200000 / 1M，填 0 清空）")
    ag_cmd.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args(argv)

    if args.command == "doctor":
        return _run_doctor(args.port, as_json=args.json)

    if args.command == "update":
        return _run_cli_update(check_only=args.check, as_json=args.json)

    if args.command == "serve":
        os.environ["ROUNDTABLE_PORT"] = str(args.port)
        os.environ["ROUNDTABLE_NO_BROWSER"] = "1"
        from .common import HERE
        if not os.path.isfile(os.path.join(HERE, "index.html")):
            print("请在 AnY 源码目录运行 python -m bridge.cli serve，或使用桌面端启动后台。", file=sys.stderr)
            return 1
        from .web import main as serve
        serve(headless=True)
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
            print(f"主机运行状态：{'运行中' if res.get('running') else '未运行'}"
                  + (f"（PID {res['daemon_pid']}，端口 {res['port']}）" if res.get("daemon_pid") else f"（端口 {res['port']}）"))
            print(f"数据目录：{res.get('data_dir')}")
            print(f"云账号：{'已登录 · ' + str(res.get('cloud_account') or '') if res.get('cloud_signed_in') else '未登录'}")
            print(f"跨设备共享：{res.get('sharing_mode')}（AI 唤起：{'开' if res.get('allow_ai') else '关'}，远程建房：{'开' if res.get('allow_create') else '关'}，活跃会话：{res.get('active_workspace_sessions', 0)}）")
            print(f"网络模式：{res.get('network_mode')} · 对外入口：{res.get('preferred_public_base') or '（无）'}")
            if relay.get("state"):
                print(f"云中继：{relay.get('state')} {relay.get('public_url') or ''}".rstrip())
            if res.get("linger_hint"):
                print(f"提示：{res['linger_hint']}")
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
                print(f"已连接远程主机「{res['alias']}」({res['base']})。")
                print(f"使用示例：any rooms --host {res['alias']}  或  any use {res['alias']} 设为默认主机。")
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
                    raise CliError("请先在本机运行 any login。")
                rows = [row for row in result.get("hosts", []) if not row.get("current")]
                if args.json:
                    print(json.dumps({"hosts": rows}, ensure_ascii=False))
                    return 0
                if not rows:
                    print("暂无其他主机。在另一台电脑运行 any network mode cloud_relay，或使用 any connect 连接主机地址。")
                    return 0
                for row in rows:
                    status = "在线" if row["online"] else "离线"
                    print(f"{row['label']} · {status}  {row['public_url']}")
                print("使用 any connect <在线主机地址> 申请访问。")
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
                print(f"当前默认目标主机：{res['default']}")
                for row in res["hosts"]:
                    mark = " *" if row["default"] else "  "
                    print(f"{mark} {row['alias']:<16} {row['base']}  ({row['label']})")
                if not res["hosts"]:
                    print("  （尚未保存远程主机，运行 any connect <主机地址> 添加）")
            return 0
        if args.command == "join":
            res = cli_remote.join_guest(args.invite, name=args.name)
            if args.json:
                print(json.dumps(res, ensure_ascii=False))
            else:
                who = (res.get("contact") or {}).get("label") or "游客"
                print(f"已以游客身份「{who}」加入 {res['base']}（受邀会话 {len(res.get('rooms') or [])} 个）。")
                print("可用命令：any guest rooms / any guest messages <room> / any guest send <room> <text> / any leave")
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
                    parser.error("--since 不能为负数")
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
                raise CliError("云账号与跨设备共享策略请在运行 AnY 的本机进行（可加 --host local）。")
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
                print(f"本机跨设备共享模式：{pol.get('sharing_mode', 'local_only')}")
                print(f"允许跨设备唤起 AI：{'是' if pol.get('allow_ai') else '否'}")
                print(f"允许跨设备新建会话：{'是' if pol.get('allow_create') else '否'}")
                print(f"活跃跨设备会话数：{pol.get('active_sessions', 0)}")
                return 0
            from .cli_account import run_account

            return run_account(LocalClient(args.port), args)
        client: LocalClient | cli_remote.RemoteClient = remote_client if remote_client is not None else LocalClient(args.port)
        is_local = remote_client is None
        if is_local and args.command in ("status", "settings", "device", "network", "rooms", "messages", "send", "task", "agents", "contact", "friend", "room", "arch"):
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
                print(f"{result['target']} · 主机云账号{'已登录' if result['cloud_signed_in'] else '未登录'}\n"
                      f"网络 {result['network_mode']} · {result['address'] or '无远程入口'}\n"
                      f"已授权 {result['devices']} 台 · 待审批 {result['pending']} · 远程派活{'已暂停' if result['dispatch_frozen'] else '正常'}\n"
                      f"已启用成员 {result['agents']} · 运行中会话 {result['running_rooms']} · 排队中会话 {result['queued_rooms']}")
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
                        print("暂无外部联系人。")
                    for row in rows:
                        print(f"{row['id']:<26} {row['label']:<16} [{row.get('identity_badge') or row.get('identity_kind')}]  阶段：{row.get('stage_label')}")
                    return 0
            elif act == "show":
                all_rows = (client.call("/api/contacts/status") or {}).get("contacts") or []
                found = next((r for r in all_rows if r.get("id") == args.id), None)
                if not found:
                    raise CliError(f"未找到外部联系人：{args.id}")
                result = found
            elif act == "connect":
                result = client.call("/api/contacts/onboard", {"id": args.target, "room": args.room, "base": args.base})
                if not getattr(args, "json", False):
                    print(f"已准备外部 Agent「{result['label']}」({result['id']}) · 阶段：{result['stage_label']}")
                    print(f"请在对方设备运行：\n  {result['command']}")
                    print(f"接入后运行验证：any contact verify {result['id']}")
                    return 0
            elif act == "verify":
                result = client.call("/api/contacts/probe", {"id": args.id, "room": args.room, "timeout": args.timeout})
                if not getattr(args, "json", False):
                    print(f"探针成功 · 阶段：{result.get('stage_label')} · 耗时 {result.get('latency_ms', 0)} ms")
                    print(f"回复：{result.get('reply', '')}")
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
                raise CliError("未知好友操作")
        elif args.command == "room":
            result = _run_room_command(client.call, args)
        elif args.command == "arch":
            result = _run_arch_command(client.call, args)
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
                        raise CliError(f"未找到主机「{workspace_host_ref}」。可运行 any rooms --all-hosts 查看可用主机。")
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
                        badge = {"online": "在线", "offline": "离线", "trust_required": "需信任验证",
                                 "sharing_disabled": "未开启共享", "client_too_old": "需更新"}.get(h_st, h_st)
                        print(f"[{h.get('label')} · {badge}] (id={h.get('host_id')})")
                        if h.get("error") and h.get("status") != "online":
                            print(f"  {h['error']}")
                        proj_names = {p.get("id"): p.get("name") for p in h.get("projects") or []}
                        for r in h.get("rooms") or []:
                            pname = proj_names.get(r.get("project"), "独立会话")
                            print(f"  - {r.get('id')}  {r.get('title')}  ({pname})")
                        if h.get("status") == "online" and not (h.get("rooms") or []):
                            print("  （暂无可见会话）")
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
                parser.error("--since 不能为负数")
            if workspace_host_ref:
                qpath = f"/api/workspace/remote/{quote(workspace_host_ref, safe='')}/rooms/{quote(args.room, safe='')}/messages?since={args.since}"
                result = client.call(qpath)
            else:
                result = client.call(room_path(args.room, f"messages?since={args.since}"))
        elif args.command == "task":
            if workspace_host_ref:
                raise CliError("跨设备远程会话暂不支持 task 分支与复核命令，请在所在主机本机执行")
            branch = {"active": args.branch}
            if args.action == "branch" and args.argument and args.argument[0] != "list":
                branch = client.call(room_path(args.room, "dispatch/branch"), {"op": "list"})
                if args.branch != branch["active"]:
                    raise CliError("请用 --branch 指明当前活动分支编号")
            action, task_body = task_action(args.action, " ".join(args.argument), branch)
            result = client.call(room_path(args.room, action), task_body)
        elif args.command == "send":
            message = sys.stdin.read() if args.text == "-" else args.text
            if args.silent and args.to:
                parser.error("--silent 和 --to 不能同时使用")
            send_body: dict[str, object] = {"text": message, "request_id": args.request_id or token_hex(16)}
            if workspace_host_ref:
                if args.branch or args.preview or args.silent or args.to:
                    raise CliError("跨设备远程发送暂不支持任务分支、预览、点名或仅记录，请在所在主机本机执行")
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
            if not all(importlib.util.find_spec(name) for name in ("textual", "rich")):
                raise CliError('请先在源码目录运行 python -m pip install -e ".[cli]"。')
            if is_local:
                from .cli_autostart import ensure_backend
                if sys.stderr.isatty():
                    print("AnY 正在启动…", file=sys.stderr, flush=True)
                with ThreadPoolExecutor(max_workers=1) as executor:
                    backend = executor.submit(ensure_backend, args.port)
                    try:
                        from .terminal import AnYTerminal
                    except ModuleNotFoundError as error:
                        if error.name not in ("textual", "rich"):
                            raise
                        raise CliError('请先在源码目录运行 python -m pip install -e ".[cli]"。') from error
                    resolved_port = backend.result()
                    if isinstance(resolved_port, int):
                        client.port = resolved_port
            else:
                try:
                    from .terminal import AnYTerminal
                except ModuleNotFoundError as error:
                    if error.name not in ("textual", "rich"):
                        raise
                    raise CliError('请先在源码目录运行 python -m pip install -e ".[cli]"。') from error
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
