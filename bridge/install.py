# -*- coding: utf-8 -*-
r"""把会议室接进别人家的工具里（一键，不用改它们的代码）。

    python -m bridge.install              # 看这台机器上哪些能接、接了没
    python -m bridge.install antigravity  # 接 Antigravity
    python -m bridge.install cursor       # 接 Cursor
    python -m bridge.install claude       # 接 Claude Code（走 claude mcp add）
    python -m bridge.install --all        # 装了的一个不落

装的是"会议室自己的 MCP 服务"（HTTP，Streamable HTTP）：
    地址 http://127.0.0.1:<端口>/mcp
接上之后，那边的 agent 就有了 list_rooms / read_room / post_to_room / wait_for_message 四个工具，
使用联系人接入密钥，只能访问受邀会话。

改别人的配置文件之前一律先备份成 <文件>.bak-<时间>；文件里有别的东西就合并，不覆盖。
"""
import json, os, re, shutil, subprocess, sys, time
import tempfile
import tomllib
from typing import Any

from .common import PORT, app_installed, get_logger, write_json

logger = get_logger(__name__)

URL = "http://127.0.0.1:%d/mcp" % PORT
SERVER_NAME = "ai-bridge"
SAMPLE_CLI = """    {
      "id": "myharness",
      "label": "My Harness",
      "driver": "cli",
      "bin": ["myharness"],
      "args": { "new": ["-p", "{prompt}"],
                "resume": ["-p", "--resume", "{session}", "{prompt}"] },
      "parse": { "type": "json", "text": "reply", "session": "session_id" }
    }"""

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    ME = "AIBridge.exe install"
elif (sys.argv and sys.argv[0].replace("\\", "/").endswith("roundtable.py")):
    ME = "python roundtable.py install"
else:
    ME = "python -m bridge.install"
HOME = os.path.expanduser("~")

# kind:
#   json  —— 往这个 json 文件的 mcpServers 里加一项（Antigravity / Cursor / Gemini CLI 都是这个形状）
#   claude —— 用 claude mcp add 命令（Claude Code 自己的配置别手改）
#   toml  —— 往 ~/.codex/config.toml 里加一段 [mcp_servers.ai-bridge]
HOSTS: list[dict[str, Any]] = [
    {"id": "antigravity", "label": "Google Antigravity", "kind": "json",
     "path": os.path.join(HOME, ".gemini", "config", "mcp_config.json"),
     "detect": [os.path.join(HOME, "AppData", "Local", "Programs", "antigravity", "resources", "bin", "language_server.exe"),
                os.path.join(HOME, "AppData", "Local", "Programs", "Antigravity", "resources", "bin", "language_server.exe"),
                "/Applications/Antigravity.app", "~/Applications/Antigravity.app",
                "/usr/bin/antigravity", "/opt/Antigravity/antigravity"],
     "uninstall": ["antigravity"],
     "restart": "重启 Antigravity（完全退出再开）"},
    {"id": "cursor", "label": "Cursor", "kind": "json",
     "path": os.path.join(HOME, ".cursor", "mcp.json"),
     # 只认真正的 Cursor 程序文件；~/.cursor 目录不算（cursor-agent CLI 也会创建它）
     "detect": [os.path.join(HOME, "AppData", "Local", "Programs", "cursor", "Cursor.exe"),
                os.path.join(HOME, "AppData", "Local", "Programs", "Cursor", "Cursor.exe"),
                "/Applications/Cursor.app", os.path.join(HOME, "Applications", "Cursor.app"),
                "/usr/share/cursor/cursor", "/opt/Cursor/cursor", "/opt/cursor/cursor", "/usr/bin/cursor"],
     # 装在别处的 Cursor（比如 D:\cursor）只能靠系统应用列表认出来
     "uninstall": ["cursor"],
     "restart": "重启 Cursor"},
    {"id": "gemini", "label": "Gemini CLI", "kind": "json",
     "path": os.path.join(HOME, ".gemini", "settings.json"),
     "bin": ["gemini"], "detect": [],
     "restart": "重开 gemini"},
    {"id": "claude", "label": "Claude Code", "kind": "claude", "bin": ["claude"],
     "restart": "重开 claude（/mcp 里能看到 ai-bridge）"},
    {"id": "codex", "label": "Codex", "kind": "toml", "bin": ["codex"],
     "path": os.path.join(HOME, ".codex", "config.toml"),
     "restart": "重开 codex"},
]


def _load_catalog_hosts():
    cat_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog")
    if not os.path.isdir(cat_dir):
        return
    known = {h["id"] for h in HOSTS}
    for name in sorted(os.listdir(cat_dir)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(cat_dir, name), encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            continue
        items = raw.get("agents") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        for entry in items or []:
            for key in ("mcp", "mcp_desktop"):
                m = entry.get(key) if isinstance(entry, dict) else None
                if not isinstance(m, dict) or not m.get("id") or m["id"] in known:
                    continue
                known.add(m["id"])
                desktop = entry.get("desktop") if isinstance(entry.get("desktop"), dict) else {}
                path = (m.get("macos_path") if sys.platform == "darwin" else None) or m.get("path") or ""
                HOSTS.append({
                    "id": m["id"],
                    "label": m.get("label") or entry.get("label") or m["id"],
                    "kind": m.get("kind") or "json",
                    "path": os.path.expandvars(os.path.expanduser(path)),
                    "bin": list(m.get("bin") or []),
                    "detect": [os.path.expandvars(os.path.expanduser(p)) for p in (m.get("detect") or [])],
                    "uninstall": list(m.get("uninstall") or desktop.get("uninstall") or []),
                    "restart": m.get("restart") or ("重启 " + (m.get("label") or m["id"])),
                })


_load_catalog_hosts()


def _backup(path):
    if os.path.exists(path):
        dst = "%s.bak-%s" % (path, time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns()))
        shutil.copy2(path, dst)
        return dst
    return None


def _write_text_atomic(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".install_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError as error:
                logger.debug("Cleanup temp install file %s failed: %s", tmp, error)


def _read_json(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def install_json(host):
    def build(token):
        item: dict[str, Any] = {"url": URL}
        if token:
            item["headers"] = {"Authorization": "Bearer " + token}
        return item
    return _install_json_variant(host, "mcpServers", build)


def install_claude(host):
    exe = shutil.which("claude")
    if not exe:
        return False, "找不到 claude 命令。手动接的话：\n  claude mcp add --transport http %s %s" % (SERVER_NAME, URL)
    cmd = [exe, "mcp", "add", "--transport", "http", SERVER_NAME, URL]
    token = host.get("token") or os.environ.get("AI_BRIDGE_TOKEN")
    if token and entry_exists(host):
        return False, "Claude 已有 ai-bridge 配置，请在 Claude 的 MCP 设置中更新 Authorization 密钥；或移除该项后重新配置"
    if token:
        cmd += ["--header", "Authorization: Bearer " + token]
    r = subprocess.run(cmd,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    ok = r.returncode == 0
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
    msg = tail[-1] if tail else ""
    if not ok and "already" in msg.lower():
        return False, "Claude 已有 ai-bridge 配置，请检查现有服务"
    if token:
        msg = msg.replace(token, "***")
    return ok, msg or ("claude mcp add 退出码 %s" % r.returncode)


def install_toml(host):
    path = host["path"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    block = '\n[mcp_servers.%s]\nurl = "%s"\n' % (SERVER_NAME, URL)
    token = host.get("token") or os.environ.get("AI_BRIDGE_TOKEN")
    if token:
        block += 'http_headers = { Authorization = %s }\n' % json.dumps("Bearer " + token)
    txt = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            txt = f.read()
    try:
        servers = tomllib.loads(txt).get("mcp_servers", {})
    except ValueError:
        return False, "无法解析 TOML，已保留原文件"
    if not isinstance(servers, dict):
        return False, "mcp_servers 不是配置表，已保留原文件"
    if SERVER_NAME in servers:
        if host.get("replace_key") is False:
            return False, "配置中已有 ai-bridge，请确认备份并替换原连接"
        if not token:
            return True, "已经接过了（%s 里有 [mcp_servers.%s]）；请在联系人接入页复制含密钥的配置" % (path, SERVER_NAME)
        if "[mcp_servers.%s." % SERVER_NAME in txt:
            return False, "已有嵌套配置，请在工具中手动更新 Authorization 密钥"
        bak = _backup(path)
        pattern = r'(?ms)^\[mcp_servers\.ai-bridge\][^\n]*\n.*?(?=^\[|\Z)'
        section = re.search(pattern, txt)
        if not section:
            return False, "无法识别已有的 ai-bridge 配置，请手动更新"
        old = section.group(0)
        header = re.search(r'(?m)^http_headers\s*=\s*(.*)$', old)
        if header and not header.group(1).rstrip().endswith("}"):
            return False, "已有多行认证配置，请手动更新 Authorization"
        rest = re.sub(r'(?m)^(?:url|http_headers|bearer_token_env_var)\s*=.*\n?', '', old.split('\n', 1)[1])
        replacement = block.lstrip() + rest + ('\n' if rest and not rest.endswith('\n') else '')
        txt = txt[:section.start()] + replacement + txt[section.end():]
        try:
            updated = tomllib.loads(txt)
        except ValueError:
            return False, "无法安全更新 TOML，已保留原文件"
        if not _valid_entry("toml", updated["mcp_servers"][SERVER_NAME], token=token):
            return False, "请先检查已有配置中的启动方式或启用状态"
        _write_text_atomic(path, txt)
        return True, "已更新接入密钥，原配置已备份：%s" % bak
    bak = _backup(path)
    new_txt = (txt + ("\n" if txt and not txt.endswith("\n") else "")) + block
    try:
        tomllib.loads(new_txt)
    except ValueError:
        return False, "无法安全合并 TOML，已保留原文件"
    _write_text_atomic(path, new_txt)
    return True, "写好了：%s%s" % (path, ("（备份在 %s）" % os.path.basename(bak)) if bak else "")


def _stdio_command():
    if FROZEN:
        return sys.executable, ["mcp-stdio"]
    if sys.platform == "darwin":
        source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "roundtable.py")
        if os.path.isfile(source):
            return sys.executable, [source, "mcp-stdio"]
    return sys.executable, ["-m", "bridge.mcp_stdio"]


def _install_json_variant(host, root_key="mcpServers", entry_builder=None):
    path = host["path"]
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    try:
        data = _read_json(path)
    except Exception as e:
        return False, "%s 现在不是合法 JSON（%s），不敢动它。手动加吧：\n%s" % (path, e, _sample())
    if not isinstance(data, dict):
        return False, "%s 顶层不是对象，不敢动它。手动加吧：\n%s" % (path, _sample())
    servers = data.get(root_key, {})
    if not isinstance(servers, dict):
        return False, "%s 中的 %s 不是对象，已保留原文件" % (path, root_key)
    if SERVER_NAME in servers and host.get("replace_key") is False:
        return False, "配置中已有 ai-bridge，请确认备份并替换原连接"
    bak = _backup(path)
    token = host.get("token") or os.environ.get("AI_BRIDGE_TOKEN")
    servers[SERVER_NAME] = entry_builder(token)
    data[root_key] = servers
    write_json(path, data)
    return True, "写好了：%s%s" % (path, ("（原文件备份在 %s）" % os.path.basename(bak)) if bak else "")


def install_json_servers(host):
    def build(token):
        item: dict[str, Any] = {"type": "http", "url": URL}
        if token:
            item["headers"] = {"Authorization": "Bearer " + token}
        return item
    return _install_json_variant(host, "servers", build)


def install_json_serverurl(host):
    def build(token):
        item: dict[str, Any] = {"serverUrl": URL}
        if token:
            item["headers"] = {"Authorization": "Bearer " + token}
        return item
    return _install_json_variant(host, "mcpServers", build)


def install_json_stdio(host):
    def build(token):
        cmd, args = _stdio_command()
        env = {"AI_BRIDGE_URL": URL}
        if token:
            env["AI_BRIDGE_TOKEN"] = token
        return {"command": cmd, "args": args, "env": env}
    return _install_json_variant(host, "mcpServers", build)


def _sample():
    return json.dumps({"mcpServers": {SERVER_NAME: {"url": URL}}}, ensure_ascii=False, indent=2)


INSTALLERS = {
    "json": install_json,
    "json-servers": install_json_servers,
    "json-serverurl": install_json_serverurl,
    "json-stdio": install_json_stdio,
    "claude": install_claude,
    "toml": install_toml,
}


def _entries(host):
    kind = host["kind"]
    try:
        if kind == "toml":
            with open(host["path"], "rb") as stream:
                roots = [tomllib.load(stream)]
            key = "mcp_servers"
        else:
            path = os.path.join(HOME, ".claude.json") if kind == "claude" else host["path"]
            data = _read_json(path)
            roots = [data]
            if kind == "claude" and isinstance(data, dict) and isinstance(data.get("projects"), dict):
                roots.extend(data["projects"].values())
            key = "servers" if kind == "json-servers" else "mcpServers"
        for root in roots:
            servers = root.get(key) if isinstance(root, dict) else None
            if isinstance(servers, dict) and SERVER_NAME in servers:
                yield servers[SERVER_NAME]
    except (OSError, ValueError, KeyError):
        return


def entry_exists(host):
    """Even disabled, malformed or foreign entries need replacement consent."""
    return any(True for _ in _entries(host))


def inspect_entry(host, pid=None):
    """Inspect a host MCP config file safely (never returns secrets)."""
    if not host or not isinstance(host, dict):
        return {"exists": False, "valid": False, "issue": "", "reason": "", "custom_adapter": False, "mtime": None}
    kind = host.get("kind") or ""
    path = os.path.join(HOME, ".claude.json") if kind == "claude" else str(host.get("path") or "")
    mtime = None
    if path and os.path.isfile(path):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
    if not path or not os.path.isfile(path):
        return {"exists": False, "valid": False, "issue": "", "reason": "", "custom_adapter": False, "mtime": None}
    try:
        if kind == "toml":
            with open(path, "rb") as stream:
                roots = [tomllib.load(stream)]
            key = "mcp_servers"
        else:
            data = _read_json(path)
            if not isinstance(data, dict):
                return {"exists": True, "valid": False, "issue": "malformed_file",
                        "reason": "配置文件根节点不是对象", "custom_adapter": False, "mtime": mtime}
            roots = [data]
            if kind == "claude" and isinstance(data.get("projects"), dict):
                roots.extend(data["projects"].values())
            key = "servers" if kind == "json-servers" else "mcpServers"
    except (OSError, ValueError, KeyError):
        return {"exists": True, "valid": False, "issue": "malformed_file",
                "reason": "配置文件无法解析，已保留原文件，请先检查语法", "custom_adapter": False, "mtime": mtime}
    entries = []
    for root in roots:
        if not isinstance(root, dict):
            continue
        servers = root.get(key)
        if servers is not None and not isinstance(servers, dict):
            return {"exists": True, "valid": False, "issue": "malformed_file",
                    "reason": f"{key} 字段结构异常（应为对象）", "custom_adapter": False, "mtime": mtime}
        if isinstance(servers, dict) and SERVER_NAME in servers:
            entries.append(servers[SERVER_NAME])
    if not entries:
        return {"exists": False, "valid": False, "issue": "", "reason": "", "custom_adapter": False, "mtime": mtime}
    for item in entries:
        if _valid_entry(kind, item, pid):
            return {"exists": True, "valid": True, "issue": "", "reason": "", "custom_adapter": False, "mtime": mtime}
    item = entries[0]
    if not isinstance(item, dict):
        return {"exists": True, "valid": False, "issue": "malformed_entry",
                "reason": "ai-bridge 配置项不是对象", "custom_adapter": False, "mtime": mtime}
    if item.get("disabled", False) is not False or item.get("enabled", True) is not True:
        return {"exists": True, "valid": False, "issue": "disabled",
                "reason": "已有的 ai-bridge 服务处于禁用状态", "custom_adapter": False, "mtime": mtime}
    if kind == "json-stdio":
        if (item.get("command"), item.get("args")) != _stdio_command():
            return {"exists": True, "valid": False, "issue": "custom_adapter",
                    "reason": "检测到自定义 STDIO 转接命令，无法仅凭文件自动验证，请按需保留或确认替换",
                    "custom_adapter": True, "mtime": mtime}
        env = item.get("env")
        if not isinstance(env, dict) or env.get("AI_BRIDGE_URL") != URL:
            return {"exists": True, "valid": False, "issue": "wrong_url",
                    "reason": "ai-bridge 地址与当前 AnY 不一致", "custom_adapter": False, "mtime": mtime}
        value = env.get("AI_BRIDGE_TOKEN")
    else:
        if item.get("command"):
            return {"exists": True, "valid": False, "issue": "custom_adapter",
                    "reason": "检测到自定义转接命令，无法仅凭文件自动验证，请按需保留或确认替换",
                    "custom_adapter": True, "mtime": mtime}
        url_key = "serverUrl" if kind == "json-serverurl" else "url"
        if item.get(url_key) != URL:
            return {"exists": True, "valid": False, "issue": "wrong_url",
                    "reason": f"ai-bridge 地址与当前 AnY 不一致（应为 {URL}）", "custom_adapter": False, "mtime": mtime}
        headers = item.get("http_headers" if kind == "toml" else "headers")
        auth = headers.get("Authorization") if isinstance(headers, dict) else None
        if not isinstance(auth, str) or not auth.startswith("Bearer "):
            return {"exists": True, "valid": False, "issue": "key_mismatch",
                    "reason": "缺少有效的 Bearer 接入密钥", "custom_adapter": False, "mtime": mtime}
        value = auth[7:]
    if not isinstance(value, str) or not value.strip():
        return {"exists": True, "valid": False, "issue": "key_mismatch",
                "reason": "ai-bridge 接入密钥为空", "custom_adapter": False, "mtime": mtime}
    return {"exists": True, "valid": False, "issue": "key_mismatch",
            "reason": "ai-bridge 接入密钥与当前联系人不匹配或已过期", "custom_adapter": False, "mtime": mtime}


def _valid_entry(kind, item, pid=None, token=None):
    if not isinstance(item, dict) or item.get("disabled", False) is not False or item.get("enabled", True) is not True:
        return False
    if kind == "json-stdio":
        env = item.get("env")
        if (item.get("command"), item.get("args")) != _stdio_command():
            return False
        if not isinstance(env, dict) or env.get("AI_BRIDGE_URL") != URL:
            return False
        value = env.get("AI_BRIDGE_TOKEN")
    else:
        if item.get("command") or item.get("url" if kind != "json-serverurl" else "serverUrl") != URL:
            return False
        headers = item.get("http_headers" if kind == "toml" else "headers")
        auth = headers.get("Authorization") if isinstance(headers, dict) else None
        if not isinstance(auth, str) or not auth.startswith("Bearer "):
            return False
        value = auth[7:]
    if not isinstance(value, str) or not value.strip():
        return False
    if token is not None:
        return value == token
    from . import access
    owner = access.identify(value)
    return bool(owner and (pid is None or owner == pid))


def installed(host, pid=None):
    return any(_valid_entry(host["kind"], item, pid) for item in _entries(host))


def present(host):
    for b in host.get("bin") or []:
        if shutil.which(b):
            return True
    for p in host.get("detect") or []:
        if os.path.exists(os.path.expandvars(os.path.expanduser(p))):
            return True
    # 装在非默认目录的软件，只能靠系统应用列表认；扫描用同一份数据，避免两边结论相反
    return app_installed(host.get("uninstall"))


def join(argv):
    """Print authenticated external connection instructions without exposing credentials."""
    base = "http://127.0.0.1:%d" % PORT
    alive = False
    try:
        import urllib.request
        with urllib.request.urlopen(base + "/join", timeout=2) as response:
            alive = response.status == 200
    except Exception as error:
        logger.debug("Join probe on %s failed: %s", base, error)
    print("AI Bridge %s: %s" % ("正在运行" if alive else "尚未启动", base))
    print("1. 本机首页：参与人 ＋ → 添加联系人 → 接入 → 生成接入密钥。")
    print("2. 在会话的成员与权限中邀请该联系人并设置权限。")
    print("3. 其他用户打开 %s/join 并输入密钥。" % base)
    print("4. Harness 使用下面的 MCP 配置（将占位符替换为密钥）：")
    print(json.dumps({"mcpServers": {SERVER_NAME: {"url": URL,
          "headers": {"Authorization": "Bearer <联系人接入密钥>"}}}}, ensure_ascii=False, indent=2))
    print("HTTP: Authorization: Bearer <联系人接入密钥>")
    print("GET  %s/api/external/rooms" % base)
    print('POST %s/api/post {"room":"受邀会话 ID","text":"消息"}' % base)
    print("身份由密钥决定，不能自行加入会话或冒用其他联系人。")
    print("CLI 安装前可先设置 AI_BRIDGE_TOKEN 环境变量；或在接入页一键配置。")
    print("完整说明：docs/CONTACTS.md；示例客户端：examples/contact_client.py")
    return 0 if alive else 1


def hosts_status():
    """界面上"一键接入"那一栏用：每个宿主装没装、接没接。"""
    return [{"id": h["id"], "label": h["label"], "present": present(h), "installed": bool(installed(h))}
            for h in HOSTS]


def host_install(hid, token=None):
    """界面点一下就走这里：不让人碰命令行。返回 (ok, 说明)。"""
    host = next((h for h in HOSTS if h["id"] == hid), None)
    if not host:
        return False, "不认识这个工具：%s" % hid
    if not present(host):
        return False, "这台机器上没装 %s" % host["label"]
    ok, detail = INSTALLERS[host["kind"]](dict(host, token=token, replace_key=False))
    if not ok:
        return False, detail
    return True, "%s：接好了。\n%s\n%s" % (host["label"], host["restart"], detail)


def main(argv):
    args = [a for a in argv if not a.startswith("-")]
    all_flag = "--all" in argv
    if not args and not all_flag:
        print("会议室 MCP 地址：%s\n" % URL)
        print("这台机器上能接的：")
        for h in HOSTS:
            state = ("已接" if installed(h) else "没接") if present(h) else "没装"
            print("  %-12s %-20s %s" % (h["id"], h["label"], state))
        print("\n接一个：%s antigravity" % ME)
        return 0
    ids = [h["id"] for h in HOSTS] if all_flag else args
    bad = [i for i in ids if i not in [h["id"] for h in HOSTS]]
    if bad:
        print("不认识：%s。能用的：%s" % ("、".join(bad), "、".join(h["id"] for h in HOSTS)))
        return 2
    rc = 0
    for hid in ids:
        host = next(h for h in HOSTS if h["id"] == hid)
        print("\n== %s ==" % host["label"])
        if not present(host):
            if all_flag:
                continue
            print("  这台机器上好像没装（没找到 %s）" % ((host.get("bin") or host.get("detect") or ["-"])[0]))
            rc = 1
            continue
        ok, msg = INSTALLERS[host["kind"]](dict(host, replace_key=False))
        print(("  OK " if ok else "  失败 ") + msg)
        if ok:
            print("  下一步：%s" % host["restart"])
            print("  然后在会议室的\"参会者\"里勾上它（Antigravity 这种会外参与者，会议室不主动叫，")
            print("  是你在 Antigravity 里让它用 read_room / post_to_room 发言）。")
        else:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
