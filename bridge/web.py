# -*- coding: utf-8 -*-
"""HTTP 接口和启动。

会议相关的接口都带会议号：/api/r/<会议号>/<动作>，每个浏览器标签页可以开着不同的会议，互不影响。
管理员接口只认页面注入的 X-RT-Token；
外部程序用 /api/post 或 /mcp；钩子用 /api/guard/*（带钥匙）。"""
import queue
import hmac, io, json, mimetypes, os, re, secrets, socket, ssl, sys, tempfile, threading, time, webbrowser
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from subprocess import SubprocessError
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import access, acp, agent_settings, agents, app_settings, common, conn_settings, connections, data_export, debate, devices, discovery, execution, extensions, install, invites, mcp, members, model_catalog, network_settings, pal, projects, registry, room as R, tls
from .common import (HERE, HOST, MAX_ANN, MAX_BODY, MAX_UPLOAD, MEET_DIR, PORT, PROJECT,
                     in_dir, kind_of)
from .guard import USER, guard
from .version import VERSION, API_REVISION

RT_TOKEN = secrets.token_urlsafe(24)   # 每次启动随机；页面加载时注入 HTML，前端每个请求带 X-RT-Token
logger = common.get_logger(__name__)
USER_ONLY_MSG = "这个接口只给网页上的用户用；外部程序请用 /api/post 或 /mcp 并写明自己的身份"
STATIC = os.path.join(HERE, "static")
INDEX = os.environ.get("ROUNDTABLE_INDEX") or os.path.join(HERE, "index.html")   # 页面；开发时可以指到别的文件
ROOM_PATH = re.compile(r"^/api/r/([^/]+)/([a-z/]+)$")
# Windows 上 mimetypes 读注册表，字体类型经常拿不准，给打包内用到的格式写死
STATIC_MIME_OVERRIDES = {".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf"}


class Handler(BaseHTTPRequestHandler):
    server: ThreadingHTTPServer
    server_version = "AIBridge"

    def log_message(self, *a):
        pass

    # ---------- 回应 ----------
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, obj, extra=None):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def _send_file(self, code, filename, ctype, extra=None):
        size = os.path.getsize(filename)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(filename, "rb") as handle:
            while chunk := handle.read(256 * 1024):
                self.wfile.write(chunk)

    def _length(self):
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return -1

    def _read_chunked_body(self, max_bytes):
        chunks = []
        total = 0
        while True:
            line = self.rfile.readline(4096)
            if not line:
                raise ValueError("incomplete chunked body")
            size_hex = line.split(b";", 1)[0].strip()
            try:
                chunk_size = int(size_hex, 16)
            except ValueError as exc:
                raise ValueError("bad chunk size") from exc
            if chunk_size < 0:
                raise ValueError("bad chunk size")
            if chunk_size == 0:
                while True:
                    trailer = self.rfile.readline(4096)
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                break
            total += chunk_size
            if total > max_bytes:
                raise ValueError("too large (max 25MB)")
            data = self.rfile.read(chunk_size)
            if len(data) != chunk_size:
                raise ValueError("incomplete chunked body")
            eol = self.rfile.readline(4)
            if eol not in (b"\r\n", b"\n"):
                raise ValueError("malformed chunk terminator")
            chunks.append(data)
        return b"".join(chunks)

    def _read_json(self):
        n = self._length()
        if n < 0 or n > MAX_BODY:
            self._json(413, {"error": "too large"})
            return None
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            self._json(400, {"error": "bad json"})
            return None
        if not isinstance(data, dict):
            self._json(400, {"error": "bad json"})
            return None
        return data

    def _from_browser(self):
        """管理员能力：进程内令牌，或请求头里的有效设备凭证。cookie 不在这里放行。"""
        tok = self.headers.get("X-RT-Token") or ""
        if not tok:
            return False
        if hmac.compare_digest(tok.encode("utf-8"), RT_TOKEN.encode("utf-8")):
            if not self._is_local_owner():
                return False
            self._device_id = ""
            self._personal_device = False
            self._read_only_device = False
            return True
        status, device = self._verify_device_token(tok)
        if status != "ok" or not device:
            return False
        self._device_id = device["id"]
        self._read_only_device = device["read_only"]
        self._personal_device = device["personal"] and not self._read_only_device
        return True

    def _verify_device_token(self, token):
        status, device = devices.verify_detail(token)
        if status == "cloud_offline":
            from . import cloud_host
            cloud_host.ensure_current(timeout=3.0)
            status, device = devices.verify_detail(token)
        return status, device

    def _cookies(self):
        out = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name:
                out[name] = value
        return out

    def _owner_cookie(self):
        return self._cookies().get("rt_owner") == RT_TOKEN

    def _device_cookie_info(self):
        token = self._cookies().get("any_device") or self._cookies().get("cojam_device") or ""
        if not token:
            return "", None
        status, device = self._verify_device_token(token)
        return (token, device) if status == "ok" and device else ("", None)

    def _device_cookie(self):
        token, _ = self._device_cookie_info()
        return token

    def _is_local_owner(self):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        forwarded = any(self.headers.get(h) for h in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP"))
        return (not forwarded and self.client_address[0] in ("127.0.0.1", "::1")
                and host in ("localhost", "127.0.0.1"))

    def _is_host_owner(self):
        return self._is_local_owner() and not getattr(self, "_device_id", "")

    def _can_manage_collaboration(self):
        return self._is_host_owner() or bool(getattr(self, "_personal_device", False))

    def _can_expand_trust(self, data):
        return self._is_host_owner() or (self._can_manage_collaboration() and self._secure_device_channel()
                                         and devices.verify_approval_key(data.get("approval_key")))

    def _check_external_work_grants(self, data, previous=None):
        permissions = data.get("permissions")
        if not isinstance(permissions, dict) or self._is_host_owner():
            return True
        expands = any(isinstance(value, dict) and value.get("work") is True
                      and (registry.get(pid) or {}).get("driver") == "external"
                      and (previous is None or not access.permissions(previous, pid)["work"])
                      for pid, value in permissions.items())
        return not expands or self._can_expand_trust(data)

    def _secure_device_channel(self):
        return isinstance(self.connection, ssl.SSLSocket) or (
            self.client_address[0] in ("127.0.0.1", "::1") and self._https())

    def _https(self):
        return isinstance(self.connection, ssl.SSLSocket) or (
            self.client_address[0] in ("127.0.0.1", "::1")
            and (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
        )

    def _client_ip(self):
        peer = str(self.client_address[0] or "")
        if peer in ("127.0.0.1", "::1"):
            forwarded = (self.headers.get("X-Forwarded-For") or self.headers.get("X-Real-IP") or "").strip()
            if forwarded:
                first = forwarded.split(",", 1)[0].strip()
                if first:
                    return first[:64]
        return peer[:64]

    def _network_snapshot(self):
        snapshot = network_settings.snapshot(
            lan_url=getattr(self.server, "lan_url", None),
            tailscale_url=getattr(self.server, "tailscale_url", None),
            tailscale_serve_url=getattr(self.server, "tailscale_serve_url", None),
        )

        snapshot.update(device_ttl_seconds=devices.DEVICE_TTL,
                        device_ttl_options=sorted(devices.DEVICE_LINK_TTLS),
                        code_ttl_seconds=devices.CODE_TTL)
        return snapshot

    def _remote_blocked(self):
        return network_settings.load()["mode"] == "local_only" and not self._is_local_owner()

    def _default_remote_base(self):
        return network_settings.preferred_public_base(
            lan_url=getattr(self.server, "lan_url", None),
            tailscale_url=getattr(self.server, "tailscale_url", None),
            tailscale_serve_url=getattr(self.server, "tailscale_serve_url", None),
        )


    def _device_cookie_header(self, token, expires_at):
        # Browser storage has its own limits even for a credential with no deadline.
        now = int(time.time())
        remaining = 31536000 if expires_at is None else max(0, int(expires_at) - now)
        expires_http = formatdate(now + remaining, usegmt=True)
        parts = [
            "any_device=" + token,
            "HttpOnly",
            "SameSite=Lax",
            "Path=/",
            "Max-Age=" + str(remaining),
            "Expires=" + expires_http,
        ]
        if self._https():
            parts.append("Secure")
        return "; ".join(parts)

    @staticmethod
    def _safe_next_path(value):
        text = str(value or "").strip()
        if not text or not text.startswith("/") or text.startswith("//") or "\\" in text or any(ord(c) < 32 for c in text):
            return "/"
        return text

    @staticmethod
    def _base_url(value):
        try:
            url = urlsplit(str(value or "").strip())
        except ValueError:
            return ""
        if url.scheme not in ("http", "https") or not url.netloc:
            return ""
        if url.username or url.password or url.query or url.fragment or url.path not in ("", "/"):
            return ""
        return "%s://%s" % (url.scheme, url.netloc)

    def _owner_page(self, token, extra=None):
        html = getattr(self.server, "ui_index", None)
        if html is None:
            with open(INDEX, "rb") as f:
                html = f.read()
        if token.startswith("dev_"):
            html = html.replace(b'<script data-workspace-script src=',
                                b'<script type="application/x-any-workspace" data-src=')
            html = html.replace(b"</head>", b'<script src="/static/workspace-bootstrap.js" defer></script>\n</head>', 1)
        html = html.replace(b"__RT_TOKEN__", token.encode("ascii"))
        html = html.replace(b"__RT_VERSION__", VERSION.encode("ascii"))
        html = html.replace(b"__RT_API_REV__", str(API_REVISION).encode("ascii"))
        return self._send(200, html, "text/html; charset=utf-8", extra)

    def _bearer(self):
        a = self.headers.get("Authorization") or ""
        if a.lower().startswith("bearer "):
            return a[7:].strip()
        return (self.headers.get("X-Bridge-Key") or "").strip()

    # ---------- 静态 ----------
    def _static(self, name, ctype):
        if name == "member-connector.zip":
            if not self._from_browser() and not self._owner_cookie() and not self._device_cookie():
                return self._json(403, {"error": USER_ONLY_MSG})
            if not os.path.isfile(os.path.join(STATIC, name)) and not getattr(sys, "frozen", False):
                from .member_package import build
                build()
        p = os.path.join(STATIC, name)
        if not os.path.isfile(p):
            return self._send(404, b"not found", "text/plain")
        body = getattr(self.server, "ui_assets", {}).get(name)
        if body is None:
            with open(p, "rb") as f:
                body = f.read()
        self._send(200, body, ctype)

    def _serve_file(self, rel, private_share=False):
        rel = unquote(rel)
        if "\x00" in rel:
            return self._send(400, b"bad", "text/plain")
        base = os.path.realpath(MEET_DIR)
        full = os.path.realpath(os.path.join(base, rel.replace("/", os.sep)))
        if not in_dir(full, base):
            return self._send(403, b"forbidden", "text/plain")
        parts = os.path.relpath(full, base).split(os.sep)
        if len(parts) < 3 or parts[1] != "files":  # 只放行 <会议>/files/ 里的东西
            return self._send(403, b"forbidden", "text/plain")
        if not os.path.isfile(full):
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        safe = kind_of(full) in ("image", "audio") or ctype == "application/pdf"
        if ctype == "image/svg+xml":
            safe = False
        total = os.path.getsize(full)
        start, end, code = 0, total - 1, 200
        mt = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range", "")).strip())
        if mt and (mt.group(1) or mt.group(2)):
            if mt.group(1):
                start = int(mt.group(1))
                if mt.group(2):
                    end = min(end, int(mt.group(2)))
            else:
                start = max(0, total - int(mt.group(2)))
            if start > end or start >= total:
                return self._send(416, b"", "text/plain", {"Content-Range": "bytes */%d" % total})
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store" if private_share else "private, max-age=3600")
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
        if not safe or private_share:
            self.send_header("Content-Disposition", "attachment")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(full, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(left, 1 << 20))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    # ---------- GET ----------
    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path.startswith("/cloud/oauth/callback/"):
            from . import cloud_account
            accepted = (self._is_local_owner()
                        and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
                        and cloud_account.accept_oauth_callback(
                            path.removeprefix(cloud_account.OAUTH_CALLBACK), parse_qs(qs, keep_blank_values=True)))
            message = "请返回 AnY 查看登录结果。" if accepted else "这次回调无效或已过期。请返回 AnY 检查登录状态。"
            page = f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>AnY 云账号</title><p>{message}</p></html>'
            return self._send(200 if accepted else 400, page.encode(), "text/html; charset=utf-8", {
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            })
        q = parse_qs(qs)
        if path == "/api/server/info":
            if self._is_local_owner() or self._from_browser():
                net = self._network_snapshot()
                return self._json(200, {
                    "app": "AI Bridge",
                    "brand": "AnY",
                    "version": VERSION,
                    "api_revision": API_REVISION,
                    "lan_url": net["lan_url"],
                    "tailscale_url": net["tailscale_url"],
                    "tailscale_serve_url": net["tailscale_serve_url"],
                    "preferred_public_base": net["preferred_public_base"],
                    "network_mode": net["mode"],
                    "device_ttl_seconds": net["device_ttl_seconds"],
                    "device_ttl_options": net["device_ttl_options"],
                    "custom_base_url": net["custom_base_url"],
                    "hostname_hint": net["hostname_hint"],
                    "native_members_supported": True,
                    "owner_devices_supported": True,
                    "login_modes": ["device", "guest"],
                })
            return self._json(200, {
                "app": "AI Bridge",
                "brand": "AnY",
                "owner_devices_supported": True,
                "login_modes": ["device", "guest"],
            })
        if self._remote_blocked():
            if path.startswith("/api/"):
                return self._json(403, {"error": "当前主机处于「仅本机」网络模式，已关闭远程访问。"})
            blocked_html = (
                '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>仅本机模式 · AnY</title><body style="font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:100dvh;margin:0;padding:24px">'
                '<main style="max-width:420px;text-align:center"><h2>此主机当前处于「仅本机」模式</h2>'
                '<p style="color:#666">已关闭局域网和远程访问。如需从其他设备连接，请在主机电脑打开 AnY → 设置 → 网络与访问 进行切换。</p></main></body></html>'
            )
            return self._send(403, blocked_html.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/enroll":
            return self._static("enroll.html", "text/html; charset=utf-8")
        if path == "/join":
            return self._static("join.html", "text/html; charset=utf-8")
        if path in ("/", "/index.html"):
            device_token, device_info = self._device_cookie_info()
            if device_token and device_info:
                return self._owner_page(device_token, {"Set-Cookie": self._device_cookie_header(device_token, device_info["expires_at"])})
            if self._is_local_owner():
                return self._owner_page(RT_TOKEN, {"Set-Cookie": "rt_owner=" + RT_TOKEN + "; HttpOnly; SameSite=Strict; Path=/"})
            return self._static("join.html", "text/html; charset=utf-8")
        if path.startswith("/static/") and re.match(r"^/static/[\w.\-/]+$", path):
            name = path[len("/static/"):]
            if all(part not in ("", ".", "..") for part in name.split("/")):
                ctype = STATIC_MIME_OVERRIDES.get(os.path.splitext(name)[1].lower()) or mimetypes.guess_type(name)[0] or "application/octet-stream"
                return self._static(name, ctype)
        if path.startswith("/files/"):
            if not self._from_browser() and not self._owner_cookie() and not self._device_cookie():
                return self._json(403, {"error": USER_ONLY_MSG})
            return self._serve_file(path[len("/files/"):])
        if path == "/mcp":
            return self._json(405, {"error": "这个 MCP 服务只收 POST"}, {"Allow": "POST"})
        if path.startswith("/api/external/"):
            return self._external_get(path, q)
        if path.startswith("/api/") and not self._from_browser():
            return self._json(403, {"error": USER_ONLY_MSG})
        if path in ("/api/update/check", "/api/update/status"):
            if os.environ.get("ROUNDTABLE_CLI_MODE") == "1":
                from .version import CLI_VERSION
                return self._json(200, {
                    "state": "cli_only",
                    "channel": "desktop",
                    "current": CLI_VERSION,
                    "desktop_version": VERSION,
                    "can_install": False,
                    "error": "",
                    "message": "当前后台由 AnY CLI 启动，桌面端与 CLI 更新已分离；请在终端运行 /update 或 any update。",
                })
            if pal.is_msix_packaged():
                store_url = (os.environ.get("ANY_STORE_URL") or "").strip() or "https://apps.microsoft.com/detail/9NZST5K4R2LT"
                return self._json(200, {
                    "state": "store_managed",
                    "channel": "microsoft_store",
                    "current": VERSION,
                    "latest": VERSION,
                    "can_install": False,
                    "store_url": store_url,
                    "error": "",
                    "message": "当前版本通过 Microsoft Store 安装，应用更新由 Microsoft Store 自动管理。",
                })
            from . import updater
            return self._json(200, updater.check() if path == "/api/update/check" else updater.status())
        if path == "/api/server/runtime":
            from .common import LOG_DIR
            from .server_runtime import installation
            return self._json(200, {"install": installation(), "data": os.path.realpath(LOG_DIR)})
        if path == "/api/rooms":
            with R.rooms.lock:
                rows = R.rooms.listing()
                for row in rows:
                    if not row.get("project") and not row.get("standalone"):
                        row["project"] = projects.legacy_id(row["workdir"])
                groups = projects.listing(rows)
            return self._json(200, {"rooms": rows, "projects": groups, "last": R.last_room(), "default_workdir": PROJECT})
        if path == "/api/trash":
            rows = R.list_trash()
            for row in rows:
                if not row.get("project") and not row.get("standalone"):
                    row["project"] = projects.legacy_id(row["workdir"])
            return self._json(200, {"trash": rows})
        if path == "/api/devices":
            from . import cloud_account, cloud_host
            dispatch_map = R.rooms.device_dispatch_map()
            rooms = [
                {"id": row["id"], "title": row["title"], "project": row.get("project", ""),
                 "standalone": bool(row.get("standalone")), "archived": bool(row.get("archived"))}
                for row in R.rooms.listing()
            ]
            device_rows = devices.listing(getattr(self, "_device_id", ""),
                                          room_ids=[row["id"] for row in rooms], dispatch_map=dispatch_map)
            return self._json(200, {"account": devices.account(), "devices": device_rows, "rooms": rooms,
                                    "pending_requests": devices.pending_approvals(),
                                    "network": self._network_snapshot(),
                                    "workers": devices.worker_devices(), "host": devices.host_identity(),
                                    "cloud_host": cloud_host.status(),
                                    "cloud_signed_in": cloud_account.is_signed_in(),
                                    "can_manage": self._can_manage_collaboration(),
                                    "local_workspace": self._is_host_owner(),
                                    "dispatch_frozen": devices.dispatch_frozen()})
        if path == "/api/devices/pending":
            return self._json(200, {"requests": devices.pending_approvals()})
        if path == "/api/devices/code/status":
            status = devices.code_status((q.get("id") or [""])[0])
            return self._json(200, status) if status is not None else self._json(404, {"error": "接入码不存在"})
        if path == "/api/settings/network":
            snapshot = self._network_snapshot()
            if self._is_host_owner():
                snapshot["active_quick_code"] = devices.active_quick_code()
            return self._json(200, snapshot)
        if path == "/api/settings/app":
            if not self._is_host_owner():
                return self._json(403, {"error": "只有主机所有者可以查看应用行为设置"})
            return self._json(200, {"settings": app_settings.load(), "effective_default_workdir": common.default_workspace_dir()})
        if path == "/api/invites":
            if not self._can_manage_collaboration():
                return self._json(403, {"error": "此设备无权管理邀请"})
            return self._json(200, {"invites": invites.listing(), "guests": invites.guest_listing(), "defaults": app_settings.invite_defaults()})
        if path == "/api/claims":
            return self._json(200, {"claims": guard.listing()})
        if path == "/api/discovery":
            if (q.get("scan") or [""])[0] in ("1", "true", "yes"):
                return self._json(200, discovery.scan())
            discovery.ensure_scanned(async_scan=False)
            return self._json(200, discovery.status())
        if path == "/api/settings/connection":
            return self._json(200, conn_settings.snapshot())
        if path == "/api/extensions":
            pid = (q.get("project_id") or [""])[0]
            ref = (q.get("refresh") or [""])[0] in ("1", "true", "yes")
            return self._json(200, extensions.list_extensions(
                pid, refresh=ref, local_host=self._is_host_owner(), conversations=R.rooms.listing()))
        if path == "/api/agents/config":
            try:
                pid = (q.get("id") or [""])[0]
                if pid:
                    model_catalog.schedule_refresh(None, pid)
                return self._json(200, agent_settings.view(pid))
            except ValueError as error:
                return self._json(404, {"error": str(error)})
        if path == "/api/agents":
            reload_agents = (q.get("reload") or [""])[0] in ("1", "true", "yes")
            if reload_agents:
                registry.load()      # 用户刚改了 data/agents.d：重读一遍，不用重启服务器
            installation_details = {} if q.get("summary") == ["1"] and not reload_agents else {
                "discovered_presets": registry.discover_hidden_presets(), "hosts": install.hosts_status(),
            }
            # 待命通道不属于某一种 driver：Claude/Codex 的桌面端也能待命，界面要能看到
            member_rows = {}
            for s in registry.all_specs():
                if s.get("kind") == "user":
                    continue
                st = members.broker.status(s["id"])
                if st["automatic"] or s["driver"] == "external":
                    member_rows[s["id"]] = st
            return self._json(200, dict(registry.catalog(), default_dir=common.default_workspace_dir(),
                                        local_workspace=self._is_host_owner(),
                                        manage_collaboration=self._can_manage_collaboration(),
                                        guest_runners={pid: devices.discussion_image(pid) if self._is_host_owner() else True
                                                       for pid in registry.enabled_ids() if access.guest_model(pid)},
                                        macos_workspace_picker=sys.platform == "darwin" and self._is_host_owner(),
                                        owner_devices=devices.listing(getattr(self, "_device_id", "")),
                                        connections=connections.catalog(), members=member_rows,
                                        discovery=discovery.status(), connection_settings=conn_settings.snapshot(),
                                        mcp_url="http://127.0.0.1:%d/mcp" % PORT, **installation_details))
        if path in ("/api/state", "/api/messages"):   # 老页面（服务器换了新版、页面还没刷新）：按最近打开的那场回
            rid = R.last_room()
            r = R.rooms.get(rid) if rid else None
            if r is None:
                return self._json(200, {"meeting": None, "messages": [], "next": 0, "running": [], "queued": 0, "reload": True})
            if path == "/api/state":
                return self._json(200, dict(r.api_state(), reload=True))
            return self._json(200, dict(r.messages_since(_int(q, "since")), reload=True))
        m = ROOM_PATH.match(path)
        if m:
            r = R.rooms.get(unquote(m.group(1)))
            if r is None:
                return self._json(404, {"error": "没有这场会议（可能删了）", "gone": True})
            act = m.group(2)
            if act == "messages":
                return self._json(200, r.messages_since(_int(q, "since"), include_live=q.get("live") == ["1"]))
            if act == "state":
                for ai in list(r.ais):
                    model_catalog.schedule_refresh(r, ai)
                return self._json(200, r.api_state())
            if act == "models/catalog":
                ai = (q.get("ai") or [""])[0]
                if ai not in r.ais:
                    return self._json(400, {"error": "请选择当前会话的 Agent"})
                model_catalog.schedule_refresh(r, ai)
                return self._json(200, r.model_info(ai))
            if act == "tools":
                ai = (q.get("ai") or [""])[0]
                if ai not in r.ais:
                    return self._json(400, {"error": "ai 只能是这场会议里的：" + "、".join(r.ais)})
                return self._json(200, r.tools_info(ai))
        return self._send(404, b"not found", "text/plain")

    do_HEAD = do_GET

    # ---------- POST ----------
    def do_POST(self):
        path, _, qs = self.path.partition("?")
        if self._remote_blocked():
            return self._json(403, {"error": "当前主机处于「仅本机」网络模式，已关闭远程访问。"})
        if path.endswith("/upload") or path == "/api/send":
            self.connection.settimeout(120)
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
        if path == "/api/guest/redeem":
            data = self._read_json()
            if data is None:
                return
            try:
                result = invites.redeem(str(data.get("invite") or ""),
                                        str(data.get("token") or ""),
                                        str(data.get("device_key") or ""),
                                        str(data.get("name") or ""),
                                        str(data.get("device") or ""))
            except invites.InviteError as error:
                return self._json(error.code, {"error": str(error)})
            return self._json(200, {"ok": True, "token": result["token"],
                                    "contact": result["contact"], "room": result["room"],
                                    "rooms": result["rooms"], "created": result["created"]})
        if path == "/auth/restore":
            n = self._length()
            if n < 0 or n > MAX_BODY:
                return self._send(303, b"", "text/plain; charset=utf-8", {"Location": "/"})
            raw = self.rfile.read(n).decode("utf-8", "replace")
            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype:
                try:
                    parsed = json.loads(raw or "{}")
                except Exception:
                    parsed = {}
                token = str(parsed.get("token") or "") if isinstance(parsed, dict) else ""
                next_url = self._safe_next_path(parsed.get("next") if isinstance(parsed, dict) else "/")
            else:
                form = parse_qs(raw, keep_blank_values=True)
                token = str((form.get("token") or [""])[0])
                next_url = self._safe_next_path((form.get("next") or ["/"])[0])
            status, device = self._verify_device_token(token)
            if status == "ok" and device:
                return self._send(
                    303,
                    b"",
                    "text/plain; charset=utf-8",
                    {
                        "Location": next_url,
                        "Set-Cookie": self._device_cookie_header(token, device["expires_at"]),
                    },
                )
            return self._send(303, b"", "text/plain; charset=utf-8", {"Location": "/"})
        if path == "/api/devices/enroll":
            data = self._read_json()
            if data is None:
                return
            try:
                result = devices.enroll(str(data.get("code") or ""), str(data.get("label") or ""),
                                        str(data.get("client_id") or ""), self._device_cookie())
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            if result.get("pending"):
                return self._json(202, result)
            return self._json(200, {"ok": True, "token": result["token"], "device": result["device"]},
                              {"Set-Cookie": self._device_cookie_header(result["token"], result["device"]["expires_at"])})
        if path == "/api/devices/request-login":
            data = self._read_json()
            if data is None:
                return
            try:
                result = devices.request_login(
                    label=str(data.get("label") or ""),
                    source=self._client_ip(),
                    client_id=str(data.get("client_id") or ""),
                )
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            logger.info("Device login request %s from %s (%s)", result["id"], self._client_ip(), result["label"])
            return self._json(202, {"ok": True, **result})
        if path == "/api/devices/restore":
            data = self._read_json()
            if data is None:
                return
            token = str(data.get("token") or "")
            status, device = self._verify_device_token(token)
            if status == "cloud_offline":
                return self._json(503, {"error": "主机正在同步云端安全状态，请稍候自动重试。", "status": "cloud_sync_pending"})
            if status != "ok" or not device:
                req_status = devices.login_request_status(token)
                if req_status == "pending":
                    return self._json(409, {"error": "等待主机确认", "status": "pending"})
                if req_status == "rejected":
                    return self._json(401, {"error": "主机已拒绝此次登录请求", "status": "rejected"})
                return self._json(401, {"error": "设备凭证无效、已过期或已撤销，请重新发起设备用户登录。", "status": "invalid"})
            return self._json(200, {"ok": True, "device": device}, {"Set-Cookie": self._device_cookie_header(token, device["expires_at"])})
        if path == "/api/devices/recover":
            if not self._secure_device_channel() and not self._is_local_owner():
                return self._json(403, {"error": "恢复设备需要通过 HTTPS 或执行电脑本机访问"})
            data = self._read_json()
            if data is None:
                return
            try:
                token, device, revoked, revoked_agents = devices.recover(data.get("key"), data.get("label"))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            for room in R.rooms.all():
                for device_id in revoked:
                    room.revoke_dispatch_device(device_id)
                if revoked_agents:
                    members.broker.cancel(room.id, revoked_agents, revoked=True)
            if self._is_local_owner():
                return self._json(200, {"ok": True, "token": token, "device": device, "local": True})
            return self._json(200, {"ok": True, "token": token, "device": device},
                              {"Set-Cookie": self._device_cookie_header(token, device["expires_at"])})
        if path == "/api/invites/resolve-owner":
            if not self._from_browser():
                return self._json(403, {"error": USER_ONLY_MSG})
            data = self._read_json()
            if data is None:
                return
            try:
                invite = invites.find(str(data.get("invite") or ""))
            except invites.InviteError as error:
                return self._json(error.code, {"error": str(error)})
            return self._json(200, {"room": invite.get("room") or ""})
        if path == "/api/agents/add":         # 页面上"手动添加"，不让人碰 json
            data = self._read_json()
            if data is None:
                return
            if not self._from_browser():
                return self._json(403, {"error": USER_ONLY_MSG})
            spec = data.get("spec")
            if not self._is_host_owner():
                if not self._can_manage_collaboration():
                    return self._json(403, {"error": "此设备无权管理外部联系人"})
                driver = str(spec.get("driver") or "").strip().lower() if isinstance(spec, dict) else ""
                if driver != "external":
                    return self._json(403, {"error": "远程设备只能添加外部接入（external）联系人；本地代理请在运行 AnY 的设备上添加。"})
                cur = registry.get(str(spec.get("id") or "").strip().lower())
                if cur is not None and cur.get("driver") != "external":
                    return self._json(403, {"error": "不能从其他设备修改或覆盖本地代理联系人。"})
            try:
                ok, msg = registry.save_agent(spec or {})
            except OSError:
                return self._json(500, {"error": "无法保存联系人，请检查应用数据目录的写入权限和剩余空间"})
            return self._json(200 if ok else 400, {"ok": ok, "error": msg, "agents": registry.catalog()["agents"]})
        if path == "/api/agents/remove":
            data = self._read_json()
            if data is None:
                return
            if not self._from_browser():
                return self._json(403, {"error": USER_ONLY_MSG})
            pid = str(data.get("id") or "")
            if not self._is_host_owner():
                if not self._can_manage_collaboration():
                    return self._json(403, {"error": "此设备无权管理外部联系人"})
                cur = registry.get(pid)
                if cur is not None and cur.get("driver") != "external":
                    return self._json(403, {"error": "不能从其他设备删除本地代理联系人。"})
            try:
                ok, msg = R.remove_contact(pid)
            except OSError:
                return self._json(500, {"error": "无法删除联系人，请检查数据目录的写入权限。"})
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if path == "/api/agents/restore":
            data = self._read_json()
            if data is None:
                return
            if not self._from_browser():
                return self._json(403, {"error": USER_ONLY_MSG})
            if not self._is_host_owner():
                return self._json(403, {"error": "不能从其他设备恢复本机代理。"})
            if not registry.restore_preset(str(data.get("id") or "")):
                return self._json(404, {"error": "未找到已安装的程序，请重新检测"})
            return self._json(200, {"ok": True})
        if path == "/api/agents/install":     # 页面上的"一键接入"，不让人碰命令行
            data = self._read_json()
            if data is None:
                return
            if not self._from_browser():
                return self._json(403, {"error": USER_ONLY_MSG})
            if not self._is_host_owner():
                return self._json(403, {"error": "不能从其他设备写入本机宿主配置。"})
            token = str(data.get("token") or "")
            if not token or access.identify(token) != str(data.get("contact") or data.get("host") or ""):
                return self._json(400, {"error": "请先生成此联系人的接入密钥"})
            ok, msg = install.host_install(str(data.get("host") or ""), token)
            return self._json(200 if ok else 409, {"ok": ok, "msg": msg, "hosts": install.hosts_status()})
        if not self._from_browser():
            return self._json(403, {"error": USER_ONLY_MSG})
        m = ROOM_PATH.match(path)
        if self._read_only_device and path != "/api/ui/session" and (not m or m.group(2) not in {"open", "step/info", "step/diff"}):
            return self._json(403, {"error": "这台设备当前仅可查看"})
        if m:
            r = R.rooms.get(unquote(m.group(1)))
            if r is None:
                return self._json(404, {"error": "没有这场会议（可能删了）", "gone": True})
            return self._room_post(r, m.group(2), qs)
        if path == "/api/upload" or path == "/api/send":
            return self._json(409, {"error": "页面是旧版的，刷新一下再发", "reload": True})
        data = self._read_json()
        if data is None:
            return
        if path in {"/api/agents/config", "/api/agents/config/mcp", "/api/agents/config/desktop", "/api/server/exit", "/api/server/stop", "/api/rooms/delete",
                    "/api/devices/code/cancel", "/api/devices/management-keys", "/api/devices/resume", "/api/devices/link", "/api/devices/config", "/api/discovery/trust",
                    "/api/devices/workers/create", "/api/devices/workers/revoke",
                    "/api/agents/guest-runner", "/api/agents/transfer", "/api/agents/accept-transfer",
                    "/api/devices/cloud/bind", "/api/devices/cloud/recover",
                    "/api/discovery/connect", "/api/discovery/prepare", "/api/settings/connection", "/api/settings/network", "/api/settings/app", "/api/settings/app/reset", "/api/data/export",
                    "/api/contacts/key", "/api/claims/release", "/api/claims/mine"} and not self._is_host_owner():
            return self._json(403, {"error": "请在运行 AnY 的电脑上进行此操作"})
        if path in {"/api/invites", "/api/invites/revoke", "/api/guests/remove", "/api/devices/code", "/api/devices/approve",
                    "/api/devices/pending/approve", "/api/devices/pending/reject",
                    "/api/devices/revoke", "/api/devices/pause", "/api/projects/delete", "/api/rooms/move", "/api/rooms/archive",
                    "/api/trash/restore", "/api/trash/purge"} and not self._can_manage_collaboration():
            return self._json(403, {"error": "请使用有管理权限的个人设备"})
        if path == "/api/cloud/account":
            if not self._is_host_owner():
                return self._json(403, {"error": "请在运行 AnY 的电脑上管理云账号"})
            from . import cloud_account
            code, response = cloud_account.handle(data, callback_port=self.server.server_port)
            return self._json(code, response)
        if path == "/api/agents/config":
            from contextlib import ExitStack
            pid = str(data.get("id") or "")
            try:
                with ExitStack() as stack:
                    for room in sorted(R.rooms.all(), key=lambda row: row.id):
                        stack.enter_context(room.lock)
                        if pid in room.meta.get("participants", []) and (room.busy_for(pid) or execution.binding(room, pid)["phase"] != "ready"):
                            return self._json(409, {"error": "此 Agent 正在回复或排队，请结束后再修改配置"})
                    result = agent_settings.save(pid, data.get("changes"), data.get("revision"))
                return self._json(200, {"ok": True, "config": result})
            except ValueError as error:
                return self._json(409 if "其他窗口" in str(error) else 400, {"error": str(error)})
            except OSError:
                return self._json(500, {"error": "无法保存 Agent 设置，请检查数据目录的写入权限和剩余空间"})
        if path == "/api/agents/guest-runner":
            from . import guest_runner
            pid = str(data.get("id") or "")
            if pid not in registry.enabled_ids() or access.human(pid):
                return self._json(400, {"error": "请选择已启用的 Agent"})
            try:
                guest_runner.configure(pid, data.get("image"))
                if not data["image"]:
                    for room in R.rooms.all():
                        room.revoke_guest_discussion(pid)
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            except OSError:
                return self._json(500, {"error": "无法保存隔离讨论设置"})
            return self._json(200, {"ok": True})
        if path in {"/api/agents/transfer", "/api/agents/accept-transfer"}:
            from contextlib import ExitStack
            pid = str(data.get("id") or "")
            spec = registry.get(pid) or {}
            if not spec.get("cli_available") or spec.get("kind") == "user":
                return self._json(400, {"error": "请选择本机已安装的 CLI Agent"})
            with R.rooms.lock, ExitStack() as locks:
                for room in sorted(R.rooms.loaded.values(), key=lambda item: item.id):
                    locks.enter_context(room.lock)
                    if pid in room.ais and (room.busy_for(pid) or room.meta.get("handed_off", {}).get(pid)
                                            or not execution.local(room, pid)):
                        return self._json(409, {"error": "请先等此 Agent 空闲，并收回其他执行端"})
                try:
                    if path.endswith("/accept-transfer"):
                        return self._json(200, {"ok": True, "identity": devices.accept_agent(pid, data.get("transfer"))})
                    return self._json(200, {"ok": True, "transfer": devices.transfer_agent(pid, data.get("target"))})
                except devices.DeviceError as error:
                    return self._json(error.code, {"error": str(error)})
        if path in {"/api/agents/config/mcp", "/api/agents/config/desktop"}:
            try:
                if path.endswith("/desktop"):
                    target = agent_settings.prepare_desktop(str(data.get("id") or ""), data.get("revision"))
                    return self._json(200, {"ok": True, "id": target})
                result = agent_settings.install_mcp(str(data.get("id") or ""), data.get("replace_key") is True,
                                                    data.get("revision"))
                return self._json(200, {"ok": True, "message": result})
            except (ValueError, OSError) as error:
                return self._json(400, {"error": str(error)})
        if path == "/api/extensions/open-folder":
            try:
                return self._json(200, extensions.open_folder(
                    str(data.get("root_id") or ""),
                    local_host=self._is_host_owner(),
                    conversations=R.rooms.listing()))
            except extensions.ExtensionError as error:
                return self._json(error.code, {"error": error.message})
        if path == "/api/extensions/import-skill":
            try:
                return self._json(200, extensions.import_skill(
                    agent_id=str(data.get("agent_id") or ""),
                    scope=str(data.get("scope") or ""),
                    project_id=str(data.get("project_id") or ""),
                    source_path=str(data.get("source_path") or ""),
                    local_host=self._is_host_owner(),
                    conversations=R.rooms.listing()))
            except extensions.ExtensionError as error:
                body = {"error": error.message}
                if error.conflict_name:
                    body["conflict_name"] = error.conflict_name
                return self._json(error.code, body)
        if path == "/api/update/download":
            if os.environ.get("ROUNDTABLE_CLI_MODE") == "1":
                return self._json(409, {"error": "当前后台由 AnY CLI 启动，请直接在终端运行 /update 或 any update。"})
            if pal.is_msix_packaged():
                return self._json(409, {"error": "当前版本由 Microsoft Store 管理更新，请在 Microsoft Store 中检查并更新。"})
            if not self._is_local_owner():
                return self._json(403, {"error": "请在运行 AnY 的电脑上下载更新"})
            from . import updater
            try:
                if data.get('auto_install') is True:
                    return self._json(200, updater.start_download(auto_install=True,
                        busy=lambda: any(row.get('running') or row.get('queued') for row in R.rooms.listing()),
                        stop_backend=lambda on_abort=None: stop_idle_for_update(self.server, on_abort=on_abort)))
                return self._json(200, updater.start_download())
            except ValueError as error:
                return self._json(409, {"error": str(error)})
        if path == "/api/update/cancel":
            if not self._is_local_owner():
                return self._json(403, {"error": "请在运行 AnY 的电脑上操作更新"})
            from . import updater
            return self._json(200, updater.cancel_download())
        if path == "/api/update/install":
            if os.environ.get("ROUNDTABLE_CLI_MODE") == "1":
                return self._json(409, {"error": "当前后台由 AnY CLI 启动，请直接在终端运行 /update install 或 any update。"})
            if pal.is_msix_packaged():
                return self._json(409, {"error": "当前版本由 Microsoft Store 管理更新，请在 Microsoft Store 中检查并更新。"})
            if not self._is_local_owner() or bool(getattr(self, "_device_id", "")):
                return self._json(403, {"error": "请在运行 AnY 的电脑上安装更新"})
            if any(row.get("running") or row.get("queued") for row in R.rooms.listing()):
                return self._json(409, {"error": "还有任务正在运行或排队，请等待完成后再更新"})
            from . import updater
            try:
                return self._json(200, updater.start_install(lambda on_abort=None: stop_idle_for_update(self.server, on_abort=on_abort)))
            except ValueError as error:
                return self._json(409, {"error": str(error)})
        if path == "/api/invites":
            room_id = str(data.get("room") or "")
            r = R.rooms.get(room_id)
            if r is None or common.is_archived(r.meta.get("status")):
                return self._json(400, {"error": "会话不存在或已归档"})
            try:
                issued = invites.create(room_id, data.get("permissions"), str(data.get("label") or "游客邀请"),
                                        data.get("expires_days"))
            except invites.InviteError as error:
                return self._json(error.code, {"error": str(error)})
            base = self._base_url(data.get("base")) or self._default_remote_base()
            url = (base.rstrip("/") + "/join#invite=" + quote(issued["token"])) if base else ""
            return self._json(200, {"ok": True, "token": issued["token"],
                                    "invite": invites.public(issued), "url": url,
                                    "expires": issued["expires"]})
        if path == "/api/invites/revoke":
            try:
                invites.revoke(str(data.get("id") or ""))
            except invites.InviteError as error:
                return self._json(error.code, {"error": str(error)})
            return self._json(200, {"ok": True})
        if path == "/api/guests/remove":
            try:
                return self._json(200, invites.remove_guest(str(data.get("id") or "")))
            except invites.InviteError as error:
                return self._json(error.code, {"error": str(error)})
        if path == "/api/ui/session":
            if getattr(self, "_device_id", ""):
                return self._json(200, {"ok": True, "tracked": False})
            lifecycle = getattr(self.server, "owner_lifecycle", None)
            if lifecycle is not None:
                try:
                    lifecycle.update(data.get("tab"), data.get("action"), data.get("instance"))
                except ValueError as error:
                    return self._json(400, {"error": str(error)})
            return self._json(200, {"ok": True})
        if path == "/api/server/exit":
            self._json(200, {"ok": True})
            threading.Thread(target=lambda: stop_application(self.server), daemon=True).start()
            return
        if path == "/api/server/stop":
            # The launcher uses this only after confirming the same installation/data.
            if any(row.get("running") or row.get("queued") for row in R.rooms.listing()):
                return self._json(409, {"error": "仍有任务运行或排队，请等待结束后再更新"})
            self._json(200, {"ok": True})
            threading.Thread(target=stop_application, args=(self.server,), daemon=True).start()
            return
        if path == "/api/devices/code/cancel":
            try:
                return self._json(200, devices.cancel_code(str(data.get("id") or "")))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
        if path == "/api/devices/code":
            quick = data.get("quick") is True
            personal = data.get("personal") is True or quick
            if network_settings.load()["mode"] == "local_only":
                return self._json(409, {"error": "主机当前仅允许本机访问，请先调整网络与访问设置"})
            if (not personal or quick) and not self._is_host_owner():
                return self._json(403, {"error": "请在主机电脑上生成扫码直连或受限接入码"})
            base = self._base_url(data.get("base")) or self._default_remote_base()
            if quick and not base:
                return self._json(409, {"error": "未检测到远程地址，请检查主机网络设置"})
            ttl_kwargs = {"ttl_seconds": data.get("ttl_seconds")} if "ttl_seconds" in data else {}
            try:
                result = devices.create_code(str(data.get("label") or ""),
                                             default_dispatch=data.get("default_dispatch") is True or quick,
                                             personal=personal,
                                             quick=quick,
                                             **ttl_kwargs)
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            enroll_suffix = "/enroll#code=" + quote(result["token"]) + ("&quick=1" if quick else "")
            return self._json(200, {"ok": True, "id": result["id"], "code": result["token"], "expires": result["expires"],
                                    "quick": quick, "ttl_seconds": data.get("ttl_seconds", devices.DEVICE_TTL),
                                    "duplicate_device": result.get("duplicate_device"),
                                    "suggested_label": result.get("suggested_label"),
                                    "url": (base.rstrip("/") + enroll_suffix) if base else ""})
        if path == "/api/devices/approve" or (
                path == "/api/devices/pending/approve" and str(data.get("id") or "").startswith("code_")):
            if not self._can_expand_trust(data):
                return self._json(403, {"error": "请在主机确认，或通过 HTTPS 提供审批密钥"})
            ttl_kwargs = {"ttl_seconds": data.get("ttl_seconds")} if "ttl_seconds" in data else {}
            try:
                device = devices.approve_code(
                    str(data.get("id") or ""),
                    data.get("check"),
                    replace_device_id=str(data.get("replace_device_id") or ""),
                    label=str(data.get("label") or ""),
                    **ttl_kwargs,
                )
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            logger.info("Personal device %s approved by %s", device["id"], getattr(self, "_device_id", "") or "local host")
            return self._json(200, {"ok": True, "device": device, "replaced": bool(data.get("replace_device_id"))})
        if path == "/api/devices/pending/approve":
            if not self._can_expand_trust(data):
                return self._json(403, {"error": "请在主机确认，或通过 HTTPS 提供审批密钥"})
            ttl_kwargs = {"ttl_seconds": data.get("ttl_seconds")} if "ttl_seconds" in data else {}
            try:
                approved = devices.approve_login_request(
                    data.get("check"),
                    request_id=str(data.get("id") or ""),
                    replace_device_id=str(data.get("replace_device_id") or ""),
                    label=str(data.get("label") or ""),
                    **ttl_kwargs,
                )
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            logger.info("Pending device %s approved by %s (replaced=%s)",
                        approved["device"]["id"], getattr(self, "_device_id", "") or "local host", approved["replaced"])
            return self._json(200, {"ok": True, "device": approved["device"], "replaced": approved["replaced"]})
        if path == "/api/devices/pending/reject":
            try:
                request_id = str(data.get("id") or "")
                result = (devices.cancel_code(request_id, pending_only=True) if request_id.startswith("code_")
                          else devices.reject_login_request(request_id))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            return self._json(200, result)
        if path == "/api/settings/app/reset":
            return self._json(200, {"ok": True, "settings": app_settings.reset()})
        if path == "/api/data/export":
            fd, tmp = tempfile.mkstemp(prefix="any-export-", suffix=".zip")
            os.close(fd)
            try:
                data_export.build(tmp)
                stamp = time.strftime("%Y%m%d-%H%M%S")
                return self._send_file(200, tmp, "application/zip", {
                    "Content-Disposition": 'attachment; filename="any-local-data-%s.zip"' % stamp,
                })
            except OSError as error:
                return self._json(500, {"error": "导出本地数据失败：%s" % error})
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass  # Expected: always remove the temporary export file
        if path == "/api/settings/app":
            try:
                saved = app_settings.save(data)
            except app_settings.AppSettingsError as error:
                return self._json(400, {"error": str(error)})
            return self._json(200, {"ok": True, "settings": saved})
        if path == "/api/settings/network":
            try:
                network_settings.save(
                    mode=data.get("mode") if "mode" in data else None,
                    custom_base_url=data.get("custom_base_url") if "custom_base_url" in data else None,
                )
            except network_settings.NetworkSettingsError as error:
                return self._json(error.code, {"error": str(error)})
            listeners = getattr(self.server, "remote_listeners", None)
            if listeners is not None:
                listeners.refresh()
            return self._json(200, {"ok": True, "network": self._network_snapshot()})
        if path == "/api/devices/management-keys":
            return self._json(200, devices.create_management_keys())
        if path in {"/api/devices/cloud/bind", "/api/devices/cloud/recover"}:
            from . import cloud_host
            try:
                if path.endswith("/bind"):
                    code, result = cloud_host.bind(data.get("approval"))
                else:
                    code, result = cloud_host.recover(data.get("recovery"), data.get("new_recovery"), data.get("new_approval"))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            return self._json(code, result)
        if path == "/api/devices/workers/create":
            agent_ids = data.get("agents")
            if not isinstance(agent_ids, list) or not agent_ids or len(agent_ids) > 32 or not all(isinstance(pid, str) for pid in agent_ids):
                return self._json(400, {"error": "请选择 1 至 32 个远端 Agent"})
            for pid in agent_ids:
                spec = registry.get(pid)
                if not spec or not spec["enabled"] or spec["driver"] != "external" or spec["kind"] == "user":
                    return self._json(400, {"error": "只能挂载已启用的外部 Agent"})
            try:
                device = devices.create_worker_device(data.get("label"), list(dict.fromkeys(agent_ids)))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            for room in R.rooms.all():
                members.broker.cancel(room.id, device["agents"], revoked=True)
            return self._json(200, device)
        if path == "/api/devices/workers/revoke":
            try:
                revoked = devices.revoke_worker_device(str(data.get("id") or ""))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            for room in R.rooms.all():
                members.broker.cancel(room.id, revoked, revoked=True)
            return self._json(200, {"ok": True})
        if path == "/api/devices/resume":
            devices.set_dispatch_frozen(False)
            return self._json(200, {"ok": True})
        if path == "/api/devices/pause":
            devices.set_dispatch_frozen(True)
            ids = [row["id"] for row in devices.listing()]
            for room in R.rooms.all():
                for device_id in ids:
                    room.revoke_dispatch_device(device_id)
            return self._json(200, {"ok": True})
        if path == "/api/devices/link":
            base = self._base_url(data.get("base")) or self._default_remote_base()
            if not base:
                return self._json(400, {"error": "请填写设备可以访问的地址"})
            try:
                result = devices.create_link(str(data.get("label") or ""),
                                             default_dispatch=data.get("default_dispatch") is True,
                                             ttl_seconds=data.get("ttl_seconds", devices.DEVICE_TTL),
                                             replace_device_id=str(data.get("replace_device_id") or ""))
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            return self._json(200, {"ok": True, "id": result["device"]["id"],
                                    "replaced": result.get("replaced", False),
                                    "expires_at": result["device"]["expires_at"],
                                    "url": base.rstrip("/") + "/enroll#device=" + quote(result["token"])})
        if path == "/api/devices/config":
            device_id = str(data.get("id") or "")
            label = data.get("label")
            default_dispatch = data.get("default_dispatch")
            dispatch_rooms = data.get("dispatch_rooms")
            if "label" in data and not isinstance(label, str):
                return self._json(400, {"error": "设备名称必须是文字"})
            if "default_dispatch" in data and not isinstance(default_dispatch, bool):
                return self._json(400, {"error": "默认派活权限必须是开关值"})
            if "read_only" in data and type(data["read_only"]) is not bool:
                return self._json(400, {"error": "只读权限必须是开关值"})
            ttl_kwargs = {}
            if "ttl_seconds" in data:
                ttl_val = data["ttl_seconds"]
                if ttl_val is not None and (type(ttl_val) is not int or ttl_val not in devices.DEVICE_LINK_TTLS):
                    return self._json(400, {"error": "请选择有效的连接有效期"})
                ttl_kwargs["ttl_seconds"] = ttl_val
            if data.get("restrict") is True and dispatch_rooms is None:
                dispatch_rooms = []
            if dispatch_rooms is not None:
                if not isinstance(dispatch_rooms, list) or any(not isinstance(rid, str) for rid in dispatch_rooms):
                    return self._json(400, {"error": "已授权会话列表格式无效"})
                known_rooms = {row["id"] for row in R.rooms.listing()}
                if any(rid not in known_rooms for rid in dispatch_rooms):
                    return self._json(400, {"error": "选择了不存在的会话"})
            try:
                updated = devices.configure(
                    device_id,
                    label=label if "label" in data else None,
                    default_dispatch=default_dispatch if "default_dispatch" in data else None,
                    dispatch_rooms=dispatch_rooms, restrict=data.get("restrict") is True,
                    read_only=data.get("read_only"),
                    **ttl_kwargs,
                )
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            if dispatch_rooms is not None and not updated["personal"]:
                try:
                    R.rooms.set_device_dispatch(device_id, dispatch_rooms)
                except OSError:
                    return self._json(500, {"error": "无法保存会话设备授权，请检查数据目录权限"})
            rows = devices.listing(room_ids=[row["id"] for row in R.rooms.listing()],
                                   dispatch_map=R.rooms.device_dispatch_map())
            updated = next((row for row in rows if row["id"] == device_id), updated)
            for room in R.rooms.all():
                if not room.device_can_dispatch(device_id):
                    room.revoke_dispatch_device(device_id)
            return self._json(200, {"ok": True, "device": updated})
        if path == "/api/devices/revoke":
            try:
                device_id = str(data.get("id") or "")
                devices.revoke(device_id)
            except devices.DeviceError as error:
                return self._json(error.code, {"error": str(error)})
            R.rooms.set_device_dispatch(device_id, ())
            for room in R.rooms.all():
                room.revoke_dispatch_device(device_id)
            logger.info("Device %s revoked by %s", device_id, getattr(self, "_device_id", "") or "local host")
            return self._json(200, {"ok": True})
        if path == "/api/discovery/scan":
            return self._json(200, discovery.scan())
        if path == "/api/discovery/connect":
            ok, res = discovery.connect(str(data.get("id") or ""), data.get("via"), data.get("replace_key") is True)
            return self._json(200 if ok else 409, res)
        if path == "/api/discovery/trust":
            ok, res = discovery.trust_manifest(str(data.get("path") or ""))
            return self._json(200 if ok else 409, res)
        if path == "/api/discovery/prepare":
            try:
                return self._json(200, dict(discovery.prepare(data.get("id"), data.get("via")), ok=True))
            except (ValueError, OSError) as error:
                return self._json(409, {"error": str(error)})
        if path == "/api/discovery/dismiss":
            return self._json(200, discovery.dismiss(str(data.get("id") or "all")))
        if path == "/api/settings/connection":
            snap = conn_settings.save(
                global_values=data.get("global") if isinstance(data.get("global"), dict) else None,
                pid=str(data.get("id") or "") or None,
                contact_values=data.get("contact") if isinstance(data.get("contact"), dict) else None,
                clear_contact=bool(data.get("clear_contact")),
            )
            return self._json(200, {"ok": True, "settings": snap})
        if path == "/api/members/standby/stop":
            pid = str(data.get("id") or "")
            if not pid:
                return self._json(400, {"error": "缺少成员 id"})
            return self._json(200, members.broker.stop_standby(pid))
        if path == "/api/contacts/key":
            try:
                token = access.credential(str(data.get("id") or ""), data.get("revoke") is True)
                return self._json(200, {"ok": True, "token": token})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/contacts/check":
            try:
                return self._json(200, {"ok": True, "connection": connections.check(str(data.get("id") or ""))})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/contacts/status":
            pid = str(data.get("id") or "")
            return self._json(200, {"connection": connections.status(pid), "member": members.broker.status(pid)})
        if path == "/api/projects/choose-workdir":
            if not self._is_host_owner():
                return self._json(403, {"error": "只能在运行 AnY 的 Mac 上选择项目文件夹。"})
            if sys.platform != "darwin":
                return self._json(404, {"error": "此系统不提供网页文件夹选择器。"})
            try:
                workdir = projects.choose_macos_workdir()
            except (OSError, SubprocessError, UnicodeError) as error:
                logger.warning("macOS folder picker failed: %s", error)
                return self._json(503, {"error": "无法打开 macOS 文件夹选择器，请重试或手动填写路径。"})
            return self._json(200, {"workdir": workdir})
        if path in ("/api/projects/new", "/api/projects/update", "/api/projects/workspaces"):
            if not self._is_host_owner():
                return self._json(403, {"error": "不能从其他设备指定这台电脑的文件夹；请在运行 AnY 的设备上管理项目。"})
            try:
                if path == "/api/projects/new":
                    p = projects.create(data.get("name"), data.get("workdir"), data.get("workdirs"))
                else:
                    pid = str(data.get("id") or "")
                    with R.rooms.lock:
                        rows = R.rooms.listing()
                        if path == "/api/projects/update":
                            p = projects.update(pid, data.get("name"), data.get("workdirs"), rows)
                        else:
                            p = next((p for p in projects.listing(rows) if p["id"] == pid), None)
                    if p is None:
                        return self._json(404, {"error": "项目不存在"})
                    if path == "/api/projects/workspaces":
                        return self._json(200, {"workspaces": projects.workspaces(p)})
                return self._json(200, {"ok": True, "project": p})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except OSError:
                return self._json(500, {"error": "无法保存项目变更，请检查数据目录的写入权限和剩余空间"})
        if path in ("/api/projects/delete", "/api/rooms/move"):
            try:
                with R.rooms.lock:
                    rows = R.rooms.listing()
                    if path == "/api/projects/delete":
                        pid = str(data.get("id") or "")
                        project_rows = [row for row in rows if (row.get("project") or ("" if row.get("standalone") else projects.legacy_id(row["workdir"]))) == pid]
                        if any(row.get("running") or row.get("queued") or ((loaded := R.rooms.loaded.get(row["id"])) is not None and loaded.busy_for())
                               for row in project_rows):
                            return self._json(409, {"ok": False, "error": "项目下有正在运行或排队的会话，请先停止后再删除"})
                        trashed_rooms: list[str] = []
                        for row in project_rows:
                            ok, msg = R.trash_meeting(row["id"])
                            if not ok:
                                return self._json(409, {"ok": False, "error": msg, "trashed_rooms": trashed_rooms})
                            trashed_rooms.append(row["id"])
                        ok, msg = projects.delete(pid, rows)
                        return self._json(200 if ok else 409, {"ok": ok, "error": msg, "trashed_rooms": trashed_rooms})
                    else:
                        pid = str(data.get("project") or "")
                        if not any(p["id"] == pid for p in projects.listing(rows)):
                            return self._json(404, {"error": "目标项目不存在"})
                        ok, msg = R.rooms.move_project(str(data.get("id") or ""), pid)
            except OSError:
                return self._json(500, {"error": "无法保存项目变更，请检查数据目录的写入权限和剩余空间"})
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if path == "/api/rooms/new":
            if not self._check_external_work_grants(data):
                return self._json(403, {"approval_required": self._can_manage_collaboration() and self._secure_device_channel(),
                                        "error": "给外部 Agent 增加干活权限需要在主机确认，或通过 HTTPS 提供审批密钥"})
            if data.get("workdir") and (not self._is_local_owner() or getattr(self, "_device_id", "")):
                return self._json(403, {"error": "不能从其他设备指定这台电脑的文件夹。"})
            ann = str(data.get("announcement", ""))
            if len(ann.encode("utf-8")) > MAX_ANN:
                return self._json(413, {"error": "too large (max 16KB)"})
            pid = str(data.get("project") or "")
            workspace = data.get("workspace")
            if workspace is not None and (not isinstance(workspace, str) or not pid):
                return self._json(400, {"error": "请选择项目里的工作目录"})
            if workspace and not self._is_host_owner() and (
                    not self._can_manage_collaboration() or not devices.remote_workspace_allowed(workspace)):
                return self._json(403, {"error": "请先在执行电脑开放此工作目录"})
            member_ids = data.get("participants")
            if member_ids is not None and (not isinstance(member_ids, list) or any(not isinstance(a, str) or a not in registry.enabled_ids() for a in member_ids)):
                return self._json(400, {"error": "请选择已有且启用的联系人"})
            try:
                if "permissions" in data and not isinstance(data["permissions"], dict):
                    raise ValueError("权限必须是对象")
                project = None
                if workspace:
                    project = next((p for p in projects.listing(R.rooms.listing()) if p["id"] == pid), None)
                    if project is None or workspace not in {w["path"] for w in projects.workspaces(project)}:
                        raise ValueError("工作目录不在项目中，或已不可用")
                with R.rooms.lock:
                    current = next((p for p in projects.listing(R.rooms.listing()) if p["id"] == pid), None)
                    if pid and current is None:
                        raise ValueError("项目不存在")
                    if workspace and current != project:
                        raise ValueError("项目工作目录已更新，请重新选择")
                    wd = workspace or (current["workdir"] if current else str(data.get("workdir") or "").strip().strip('"')) or app_settings.get("default_workdir") or common.default_workspace_dir()
                    wd = os.path.normpath(os.path.expandvars(os.path.expanduser(wd)))
                    if not os.path.isabs(wd) or not os.path.isdir(wd):
                        raise ValueError("工作文件夹不存在：" + wd)
                    r = R.rooms.create(str(data.get("title", "")), ann, wd, pid, member_ids, data.get("permissions"), standalone=not pid)
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            return self._json(200, {"ok": True, "id": r.id})
        if path == "/api/rooms/archive":
            ok, msg = R.set_archived(str(data.get("id", "")), bool(data.get("on")))
        elif path == "/api/rooms/delete":
            ok, msg = R.trash_meeting(str(data.get("id", "")))
        elif path == "/api/trash/restore":
            ok, msg, _new = R.restore_meeting(str(data.get("id", "")))
        elif path == "/api/trash/purge":
            cleanup: list[dict[str, str]] = []
            if "id" in data:
                ok, msg = R.purge_meeting(str(data.get("id") or ""), cleanup)
            else:
                ok, msg = R.purge_all(cleanup)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg, "cleanup": cleanup})
        elif path == "/api/claims/release":
            it = guard.force_release(str(data.get("key", "")))
            if it is None:
                return self._json(409, {"ok": False, "error": "已经放开了"})
            r = R.rooms.loaded.get(it["room"])
            if r is not None:
                r.add_message("系统", "你放开了 %s 占着的 %s" % (it["ai"], it["shown"]))
            return self._json(200, {"ok": True})
        elif path == "/api/claims/mine":   # 用户自己占：我在手动改这些，AI 别动
            paths = [os.path.normpath(os.path.expanduser(str(p).strip().strip('"'))) for p in data.get("paths") or [] if str(p).strip()]
            if not paths or not all(os.path.isabs(p) for p in paths):
                return self._json(400, {"error": "填完整路径"})
            res = guard.claim(("", USER), paths, data.get("minutes"), str(data.get("reason") or "用户自己在改"), "")
            return self._json(200, {"ok": True, "claimed": [p for p, ok_, _ in res if ok_],
                                    "blocked": [{"path": p, "by": hit["ai"]} for p, ok_, hit in res if not ok_]})
        else:
            return self._send(404, b"not found", "text/plain")
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})

    def _room_post(self, r, act, qs):
        device = getattr(self, "_device_id", "")
        can_dispatch = not device or r.device_can_dispatch(device)
        if not can_dispatch and act in {"mode", "turn/retry", "turn/approval", "wrapup", "compact", "undo",
                                        "debate/start", "debate/continue", "debate/finish"}:
            return self._json(403, {"error": "这台设备尚未获准在本会话派活，请在运行 AnY 的电脑上授权"})
        if device and act in {"execution", "tools", "handoff", "session/reset", "compact"}:
            return self._json(403, {"error": "请在运行 AnY 的电脑上管理执行环境"})
        if act in {"members", "participants", "participants/compare", "invite", "contact/revoke", "guest/discussion/revoke"} and not self._can_manage_collaboration():
            return self._json(403, {"error": "请使用有管理权限的个人设备管理本会话成员"})
        if act in ('send', 'turn/retry', 'compact', 'wrapup', 'debate/start', 'debate/continue'):
            from . import updater
            if updater.status().get('state') in ('installing', 'restarting'):
                return self._json(409, {"error": "AnY 正在更新，请重新打开后再操作"})
        if act == "upload":
            name = (parse_qs(qs).get("name") or [""])[0]
            te = (self.headers.get("Transfer-Encoding") or "").lower()
            if "chunked" in te:
                try:
                    body = self._read_chunked_body(MAX_UPLOAD)
                except ValueError as e:
                    code = 413 if "too large" in str(e) else 400
                    return self._json(code, {"error": str(e)})
                if not body:
                    return self._json(400, {"error": "empty"})
                try:
                    full = r.save_upload(name, io.BytesIO(body).read, len(body))
                except Exception as e:
                    return self._json(500, {"error": str(e)})
                return self._json(200, R.make_attachment(full))
            n = self._length()
            if n <= 0:
                return self._json(400, {"error": "empty"})
            if n > MAX_UPLOAD:
                return self._json(413, {"error": "too large (max 25MB)"})
            try:
                full = r.save_upload(name, self.rfile.read, n)
            except Exception as e:
                return self._json(500, {"error": str(e)})
            return self._json(200, R.make_attachment(full))
        data = self._read_json()
        if data is None:
            return
        if act == "remote/workspace":
            if not self._is_host_owner():
                return self._json(403, {"error": "请在运行 AnY 的电脑上开放工作目录"})
            if type(data.get("allow")) is not bool:
                return self._json(400, {"error": "请选择是否允许远程干活"})
            path = r.workdir()
            devices.set_remote_workspace(path, data["allow"])
            if not data["allow"]:
                for room in R.rooms.all():
                    if os.path.normcase(os.path.realpath(room.workdir())) == os.path.normcase(os.path.realpath(path)):
                        room.revoke_workspace_dispatch()
            return self._json(200, {"ok": True, "remote_workspace": data["allow"]})
        if device and (act == "undo" or (act == "turn/retry" and data.get("action") == "undo")
                       or (act == "turn/approval" and data.get("decision") == "allow")):
            if not devices.dispatch_work_allowed((device,), r.workdir()):
                return self._json(403, {"error": "请在执行电脑开放此工作目录的远程干活权限"})
        if act == "open":   # 页面打开了这场会议：记成"最近打开的"（外部程序不指定会议时发到这里）
            R.set_last(r.id)
            return self._json(200, {"ok": True})
        if act == "send":
            status, response = r.send_once(data, device)
            if status == 200:
                R.set_last(r.id)
            return self._json(status, response)
        if act == "recall":
            return self._recall(r, data.get("id"), "你")
        if act in ("rename", "session/reset"):
            try:
                if act == "rename":
                    ok, msg = r.rename(data.get("title"))
                else:
                    ok, msg = r.reset_session(str(data.get("ai") or ""))
            except OSError:
                return self._json(500, {"error": "无法保存会话，请检查数据目录权限或文件是否被占用后重试"})
            return self._json(200 if ok else 409, {"ok": ok, "error": msg, "title": r.title()})
        if act in ("debate/start", "debate/finish", "debate/continue"):
            try:
                if act == "debate/start":
                    state = debate.start(r, data, device)
                elif act == "debate/continue":
                    state = debate.continue_debate(r, data, device)
                else:
                    state = debate.finish(r)
            except ValueError as error:
                return self._json(409, {"ok": False, "error": str(error)})
            except OSError:
                return self._json(500, {"ok": False, "error": "无法保存论道状态"})
            return self._json(200, {"ok": True, "debate": state})
        if act == "announcement":
            text = str(data.get("text", ""))
            if len(text.encode("utf-8")) > MAX_ANN:
                return self._json(413, {"error": "too large (max 16KB)"})
            r.write_announcement(text)
            return self._json(200, {"ok": True})
        if act == "board":
            try:
                ids = [int(data.get("id"))] if data.get("id") is not None else []
            except (TypeError, ValueError):
                return self._json(400, {"error": "bad id"})
            res = r.board_op("你", str(data.get("op", "")), str(data.get("kind", "")), str(data.get("text", "")), ids)
            if not res:
                return self._json(400, {"error": "没改成"})
            r.board_note("你", [res])
            return self._json(200, {"ok": True})
        if act == "mode":
            ok, msg = r.set_mode(str(data.get("mode", "")))
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act in ("turn/retry", "turn/retry/preview"):
            message_id = data.get("id")
            if type(message_id) is not int:
                return self._json(400, {"ok": False, "error": "bad id"})
            if act.endswith("/preview"):
                ok, msg, plan = r.retry_preview(message_id)
                return self._json(200 if ok else 409, {"ok": ok, "error": msg, "plan": plan})
            ok, msg = r.retry_turn(message_id, data.get("action"), device)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "turn/approval":
            approval_id, decision = data.get("id"), data.get("decision")
            if not isinstance(approval_id, str) or decision not in ("allow", "deny"):
                return self._json(400, {"ok": False, "error": "bad approval"})
            ok, msg = r.resolve_turn_approval(approval_id, decision)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act in ("step/info", "step/diff"):
            seq, path = data.get("step"), data.get("path")
            if type(seq) is not int:
                return self._json(400, {"ok": False, "error": "bad step"})
            if act == "step/info":
                step = r.step_info(seq)
                return self._json(200 if step else 404, {"ok": bool(step), "step": step})
            if not isinstance(path, str):
                return self._json(400, {"ok": False, "error": "bad step or path"})
            ok, diff, reason = r.step_diff(seq, path)
            return self._json(200 if ok else 404, {"ok": ok, "diff": diff, "reason": reason})
        if act in ("undo", "undo/preview"):
            try:
                seq = int(data.get("step"))
            except (TypeError, ValueError):
                return self._json(400, {"ok": False, "error": "bad step"})
            if act == "undo/preview":
                ok, msg, plan = r.undo_preview(seq)
                return self._json(200 if ok else 409, {"ok": ok, "error": msg, "plan": plan})
            ok, msg = r.undo_step(seq)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "models":
            ok, msg, changed = r.set_models(str(data.get("ai", "")), str(data.get("model") or ""), str(data.get("effort") or ""))
            return self._json(200 if ok else 409, {"ok": ok, "error": msg, "model_changed": changed, "model": r.model_info(str(data.get("ai", ""))) if ok else None})
        if act == "models/refresh":
            ai = str(data.get("ai") or "")
            try:
                model_catalog.refresh(r, ai)
                return self._json(200, {"ok": True, "model": r.model_info(ai)})
            except ValueError as error:
                return self._json(409, {"error": str(error)})
        if act == "execution":
            pid = str(data.get("ai") or "")
            try:
                expected = data.get("version")
                if not isinstance(expected, int) or isinstance(expected, bool):
                    raise ValueError("请提供当前执行端版本")
                result = execution.cancel(r, pid, expected) if data.get("op") == "cancel" else execution.prepare(r, pid, str(data.get("endpoint") or ""), expected)
                return self._json(200, dict(result, ok=True))
            except (ValueError, OSError) as error:
                return self._json(409, {"error": str(error)})
        if act == "tools":
            ok, msg = r.set_tools(str(data.get("ai", "")), data.get("tools"))
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "handoff":
            ok, msg = r.set_handoff(str(data.get("ai", "")), bool(data.get("on")))
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "wrapup":
            ok, msg = r.request_wrapup(device)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "stop":
            who = str(data.get("ai") or "")
            if who and who not in r.ais:
                return self._json(400, {"error": "ai 只能是这场会议里的：" + "、".join(r.ais) + "；不填 = 全停"})
            return self._json(200, {"ok": True, "msg": r.stop_ais([who] if who else None)})
        if act == "participants":
            ok, msg = r.set_participants(data.get("participants"))
            return self._json(200 if ok else 409, {"ok": ok, "error": msg, "participants": list(r.ais)})
        if act == "participants/compare":
            expected, chosen = data.get("expected"), data.get("participants")
            if not all(isinstance(ids, list) and all(isinstance(pid, str) for pid in ids)
                       for ids in (expected, chosen)):
                return self._json(400, {"error": "成员必须是联系人 ID 列表"})
            try:
                with r.lock:
                    current = set(r.ais)
                    if current != set(expected):
                        ok, msg = False, "成员已在其他客户端修改，请重新打开成员窗口"
                    elif set(chosen) == current:
                        ok, msg = True, ""
                    elif current - set(registry.enabled_ids()):
                        ok, msg = False, "会话包含外部或停用的成员，请在浏览器管理"
                    else:
                        permissions = {pid: access.permissions(r, pid) if pid in current else
                                       (registry.get(pid) or {}).get("default_permissions") or {}
                                       for pid in chosen}
                        ok, msg = r.set_participants(chosen, permissions)
            except OSError:
                return self._json(500, {"error": "无法保存会话，请检查数据目录权限后重试"})
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "members":
            try:
                shared = data.get("guest_discussion")
                dispatch_devices = data.get("dispatch_devices")
                if dispatch_devices is not None:
                    if not self._is_host_owner():
                        return self._json(403, {"error": "请在运行 AnY 的电脑上管理设备派活权限"})
                    paired = {row["id"] for row in devices.listing()}
                    if not isinstance(dispatch_devices, list) or any(not isinstance(pid, str) or pid not in paired for pid in dispatch_devices):
                        return self._json(400, {"error": "请选择有效的配对设备"})
                    dispatch_devices = list(dict.fromkeys(dispatch_devices))
                with r.lock:
                    if not self._check_external_work_grants(data, r):
                        return self._json(403, {"approval_required": self._can_manage_collaboration() and self._secure_device_channel(),
                                                "error": "给外部 Agent 增加干活权限需要在主机确认，或通过 HTTPS 提供审批密钥"})
                    ok, msg = r.set_members(data.get("participants"), data.get("permissions"), shared, dispatch_devices)
            except OSError:
                return self._json(500, {"error": "无法保存会话，请检查数据目录权限或文件是否被占用后重试"})
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})
        if act == "contact/policies":
            if not self._is_host_owner():
                return self._json(403, {"error": "请在运行 AnY 的电脑上管理联系人授权"})
            try:
                r.set_contact_policy(str(data.get("contact") or ""), data.get("policy"))
            except ValueError as error:
                return self._json(409, {"error": str(error)})
            except OSError:
                return self._json(500, {"error": "无法保存联系人授权"})
            return self._json(200, {"ok": True})
        if act == "contact/revoke":
            try:
                pid = str(data.get("contact") or "")
                revoked = r.remove_external_human(pid) if access.human(pid) else r.revoke_agent(pid)
            except OSError:
                return self._json(500, {"error": "撤权操作遇到本机文件或进程错误，请查看状态"})
            return self._json(200 if revoked else 404, {"ok": revoked, "error": "" if revoked else "找不到本会话的联系人"})
        if act == "guest/discussion/revoke":
            try:
                revoked = r.revoke_guest_discussion(str(data.get("id") or ""))
            except OSError:
                return self._json(500, {"error": "无法保存本会话的撤权设置"})
            return self._json(200 if revoked else 404, {"ok": revoked, "error": "" if revoked else "找不到该 Agent"})
        if act == "guest/work/decision":
            if not self._can_manage_collaboration():
                return self._json(403, {"error": "该设备没有审批权限"})
            allow = data.get("allow")
            reference = data.get("reference", "")
            if type(allow) is not bool or not isinstance(reference, str) or len(reference.encode()) > 7000:
                return self._json(400, {"error": "请选择是否批准，提供的资料不能超过 7 KB"})
            if allow and not self._can_expand_trust(data):
                return self._json(403, {"approval_required": self._secure_device_channel(),
                                        "error": "请在执行电脑确认，或通过 HTTPS 提供审批密钥"})
            try:
                r.decide_guest_work(str(data.get("id") or ""), allow, device, reference)
            except ValueError as error:
                return self._json(409, {"error": str(error)})
            return self._json(200, {"ok": True})
        if act == "contact/share":
            if not self._is_host_owner():
                return self._json(403, {"error": "请在运行 AnY 的电脑上确认外发"})
            try:
                message = r.share_result(data.get("id"), data.get("recipients"), data.get("attachments", []),
                                         data.get("share_text", True) is True)
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            except OSError:
                return self._json(500, {"error": "无法复制并发布所选附件"})
            return self._json(200, {"ok": True, "id": message["id"]})
        if act == "invite":
            pid = str(data.get("contact") or "")
            value = data.get("permissions")
            if not isinstance(value, dict):
                return self._json(400, {"error": "请选择此联系人的会话权限"})
            if "joined" in data and not isinstance(data["joined"], bool):
                return self._json(400, {"error": "加入状态必须是布尔值"})
            if not registry.get(pid):
                return self._json(409, {"error": "联系人不存在"})
            try:
                with r.lock:
                    member_ids: list[str] = list(dict.fromkeys([str(a) for a in r.meta.get("participants", [])] + [pid]))
                    if data.get("joined") is False:
                        member_ids = [a for a in member_ids if a != pid]
                    perms: dict[str, Any] = {a: access.permissions(r, a) for a in member_ids}
                    if pid in member_ids:
                        perms[pid] = value
                    if not self._check_external_work_grants({**data, "permissions": perms}, r):
                        return self._json(403, {"approval_required": self._can_manage_collaboration() and self._secure_device_channel(),
                                                "error": "给外部 Agent 增加干活权限需要在主机确认，或通过 HTTPS 提供审批密钥"})
                    ok, msg = r.set_members(member_ids, perms)
            except OSError:
                return self._json(500, {"error": "无法保存会话，请检查数据目录权限或文件是否被占用后重试"})
            return self._json(200 if ok else 409, {"ok": ok, "error": msg})

        if act == "compact":
            who = str(data.get("ai") or "")
            if who and who not in r.ais:
                return self._json(400, {"error": "ai 只能是这场会议里的：" + "、".join(r.ais) + "；不填 = 全压"})
            todo = r.request_compact([who] if who else None)
            if not todo:
                return self._json(409, {"error": "%s已经在压缩了" % (who or "两个都")})
            return self._json(200, {"ok": True, "ais": todo})
        return self._send(404, b"not found", "text/plain")

    def _recall(self, room, mid, speaker, external=False):
        try:
            code, result = room.recall_message(mid, speaker)
        except OSError:
            return self._json(500, {"error": "无法保存撤回，请检查数据目录的写入权限"})
        if external and code == 200:
            result = dict(result)
            for key in ("draft", "restored"):
                if isinstance(result.get(key), dict):
                    result[key] = {"text": result[key].get("text", "")}
        return self._json(code, result)

    def _external_post(self, recall=False):
        """给外部程序用：桌面应用里的 Claude、终端里的 Claude / Codex 等。room 不填 = 用户最近打开的那场。"""
        from . import updater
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
        dispatch_errors: list[dict[str, str]] = []
        r.handle_message(speaker, text, origin="external", dispatch_errors=dispatch_errors)
        connections.seen(speaker, self._bearer(), "http")
        return self._json(200, {"ok": True, "speaker": speaker, "origin": "external", "room": r.id,
                                "dispatch_errors": dispatch_errors})

    def _external_get(self, path, q):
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
            result = r.messages_since(_int(q, "since"), external_pid=pid)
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

    def _mcp(self):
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

    def _guard(self, kind):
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


def _int(q, name):
    try:
        return max(0, int((q.get(name) or ["0"])[0]))
    except ValueError:
        return 0


class ExclusiveServer(ThreadingHTTPServer):
    """端口独占：已经有会议室在跑时绑定失败，而不是两个进程悄悄共用一个端口。"""
    allow_reuse_address = pal.socket_reuse_allowed()   # Windows 的 SO_REUSEADDR 会允许重复绑定；别的系统上它只管 TIME_WAIT，留着
    daemon_threads = True
    # A browser behind an HTTPS proxy can open many upstream sockets during a cold page load.
    request_queue_size = 64
    max_workers = 64
    request_timeout = 15.0
    lan_url: str | None = None
    tailscale_url: str | None = None
    tailscale_serve_url: str | None = None
    tls_context: ssl.SSLContext | None = None
    tls_redirect_base: str | None = None
    owner_lifecycle: Any = None

    def __init__(self, *args, **kwargs):
        self._requests: queue.Queue = queue.Queue(maxsize=self.max_workers)
        self._pool_lock = threading.Lock()
        self._workers = 0
        self._inflight = 0
        self._closing = False
        # Keep one UI/backend generation together until restart. Previously an
        # old process hot-served a new UI from disk and silently lost its APIs.
        with open(INDEX, "rb") as f:
            self.ui_index = f.read()
        self.ui_assets = {}
        for root, _dirs, files in os.walk(STATIC):
            for name in files:
                if not name.endswith((".js", ".css", ".html")):
                    continue
                full = os.path.join(root, name)
                rel = os.path.relpath(full, STATIC).replace(os.sep, "/")
                with open(full, "rb") as f:
                    self.ui_assets[rel] = f.read()
        super().__init__(*args, **kwargs)

    def server_bind(self):
        pal.apply_exclusive_socket(self.socket)
        # HTTPServer.server_bind performs reverse DNS, which can stall startup
        # before the desktop window can connect. The listener already has an IP.
        TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)

    def _redirect_plain_http(self, conn: socket.socket) -> None:
        base = (self.tls_redirect_base or "").rstrip("/")
        if not base:
            return
        path = "/"
        try:
            raw = conn.recv(4096).decode("latin-1", errors="ignore")
            first_line = raw.split("\r\n", 1)[0]
            parts = first_line.split()
            if len(parts) >= 2 and parts[1].startswith("/") and not parts[1].startswith("//"):
                cand = parts[1].replace("\r", "").replace("\n", "")
                if cand:
                    path = cand
        except OSError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass
        location = base + path
        payload = (
            f"HTTP/1.1 308 Permanent Redirect\r\n"
            f"Location: {location}\r\n"
            f"Content-Length: 0\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        try:
            conn.sendall(payload)
        except OSError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass

    def process_request(self, request, client_address):
        # Grow on demand, bounding both live handlers and queued sockets.
        # Daemon workers let the app exit while member requests are polling.
        with self._pool_lock:
            if self._closing or self._inflight >= self.max_workers:
                self.shutdown_request(request)
                return
            if self._workers == self._inflight:
                threading.Thread(target=self._worker, daemon=True, name="any-http").start()
                self._workers += 1
            self._inflight += 1
            self._requests.put_nowait((request, client_address))

    def _worker(self):
        while True:
            item = self._requests.get()
            if item is None:
                self._requests.task_done()
                return
            request, client_address = item
            try:
                self.process_request_thread(request, client_address)
            except Exception:
                self.handle_error(request, client_address)
                self.close_request(request)
            finally:
                with self._pool_lock:
                    self._inflight -= 1
                self._requests.task_done()

    def server_close(self):
        super().server_close()
        with self._pool_lock:
            if self._closing:
                return
            self._closing = True
        for _ in range(self._workers):
            self._requests.put(None)

    def process_request_thread(self, request, client_address):
        conn = request
        if self.tls_context is not None:
            try:
                conn.settimeout(3.0)
                head = conn.recv(1, socket.MSG_PEEK)
            except OSError:
                self.close_request(conn)
                return
            if not head:
                self.close_request(conn)
                return
            if head != b"\x16":
                self._redirect_plain_http(conn)
                self.close_request(conn)
                return
            try:
                conn.settimeout(15.0)
                conn = self.tls_context.wrap_socket(conn, server_side=True)
            except (ssl.SSLError, OSError) as err:
                logger.debug("TLS 握手失败（%s）：%s", client_address[0], err)
                self.close_request(conn)
                return
        try:
            conn.settimeout(self.request_timeout)
            self.finish_request(conn, client_address)
        except Exception:
            self.handle_error(conn, client_address)
        finally:
            self.shutdown_request(conn)


_shutdown_lock = threading.Lock()


def _stop_runtime(*, idle_update: bool = False) -> None:
    """Close AnY-owned idle handles while keeping detached harness workers alive by default."""
    from . import detached_jobs
    with _shutdown_lock:
        if detached_jobs.is_shutting_down():
            return
        detached_jobs.begin_shutdown()
        keep_detached = idle_update or os.environ.get("ROUNDTABLE_KEEP_DETACHED_ON_EXIT", "1") != "0"
        _close_runtime_resources(keep_detached)


def _close_runtime_resources(keep_detached: bool) -> None:
    from . import detached_jobs
    snapshot = R.rooms.all()
    for room in snapshot:
        try:
            if not keep_detached:
                with room.lock:
                    busy = bool(room.state["running"] or room.pending or not room.jobs.empty())
                if busy:
                    room.stop_ais()
                detached_jobs.cancel_jobs(room)
        except Exception as error:
            logger.warning("退出时停止会话失败: %s", error, exc_info=True)
        for stop_room in (agents.stop_codex, acp.stop):
            try:
                stop_room(room)
            except Exception as error:
                logger.warning("退出时停止会话子进程失败: %s", error, exc_info=True)
    for stop_all in (agents.stop_all_codex, acp.stop):
        try:
            stop_all()
        except Exception as error:
            logger.warning("退出时停止后台 Agent 会话失败: %s", error, exc_info=True)


def stop_application(server: Any) -> None:
    _stop_runtime()
    server.shutdown()


def stop_idle_for_update(server: Any, on_abort: Any = None) -> bool:
    """Do not interrupt work if it started while an update was downloading."""
    if any(row.get('running') or row.get('queued') for row in R.rooms.listing()):
        return False
    def shutdown():
        # Unlike the normal exit action, never stop active work during update.
        snapshot = R.rooms.all()
        for room in snapshot:
            with room.lock:
                if room.state['running'] or room.pending or not room.jobs.empty():
                    if callable(on_abort):
                        try:
                            on_abort()
                        except Exception as err:
                            logger.debug("Update abort callback failed: %s", err)
                    return
        _stop_runtime(idle_update=True)
        server.shutdown()
    threading.Thread(target=shutdown, daemon=True).start()
    return True


def start_lan_listener(port: int | None = None) -> tuple[ExclusiveServer | None, str | None]:
    """在同一份 Handler 上再开一个只绑局域网地址的口子。没有局域网或端口被占就 (None, None)。
    如果配置了 TLS 证书则启用 HTTPS，否则维持局域网 HTTP。"""
    ip = common.lan_ipv4()
    if not ip:
        return None, None
    port = int(os.environ.get("ROUNDTABLE_LAN_PORT", "8766")) if port is None else port
    try:
        srv = ExclusiveServer((ip, port), Handler)
    except OSError as error:
        logger.warning("局域网入口没开成（%s:%s）：%s", ip, port, error)
        return None, None
    cert_pair = tls.explicit_cert_pair()
    if cert_pair:
        try:
            srv.tls_context = tls.build_server_context(*cert_pair)
            srv.tls_redirect_base = "https://%s:%d" % (ip, srv.server_address[1])
            srv.lan_url = srv.tls_redirect_base
        except (OSError, ssl.SSLError) as error:
            logger.warning("局域网 HTTPS 证书加载失败，回退 HTTP：%s", error)
    if not srv.lan_url:
        srv.lan_url = "http://%s:%d" % (ip, srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.lan_url


def start_tailscale_listener(
    port: int | None = None,
    *,
    local_port: int | None = None,
) -> tuple[ExclusiveServer | None, str | None]:
    """在 Tailscale 地址上再开一个入口；若 Tailscale 已启用 HTTPS 证书则自动走 HTTPS。"""
    ip = common.tailscale_ipv4()
    if not ip:
        return None, None
    port = int(os.environ.get("ROUNDTABLE_TAILSCALE_PORT", "8767")) if port is None else port
    try:
        srv = ExclusiveServer((ip, port), Handler)
    except OSError as error:
        logger.warning("Tailscale 入口没开成（%s:%s）：%s", ip, port, error)
        return None, None
    explicit = tls.explicit_cert_pair()
    ts_status = tls.tailscale_https_status(local_port=local_port)
    srv.tailscale_serve_url = ts_status.get("serve_url")
    cert_domain = ts_status.get("cert_domain")
    if explicit:
        tls_host = (os.environ.get("ROUNDTABLE_TLS_HOST") or "").strip() or cert_domain or ip
        try:
            srv.tls_context = tls.build_server_context(*explicit)
            srv.tls_redirect_base = "https://%s:%d" % (tls_host, srv.server_address[1])
            srv.tailscale_url = srv.tls_redirect_base
        except (OSError, ssl.SSLError) as error:
            logger.warning("Tailscale 自定义 HTTPS 证书加载失败，回退 HTTP：%s", error)
    elif cert_domain and ip in (ts_status.get("ips") or []):
        ts_cert = tls.ensure_tailscale_cert(cert_domain)
        if ts_cert:
            try:
                srv.tls_context = tls.build_server_context(*ts_cert)
                srv.tls_redirect_base = "https://%s:%d" % (cert_domain, srv.server_address[1])
                srv.tailscale_url = srv.tls_redirect_base
            except (OSError, ssl.SSLError) as error:
                logger.warning("Tailscale HTTPS 证书加载失败，回退 HTTP：%s", error)
    if not srv.tailscale_url:
        srv.tailscale_url = "http://%s:%d" % (ip, srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.tailscale_url


def owner_lifecycle_enabled(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("ROUNDTABLE_NO_BROWSER") != "1" or env.get("ROUNDTABLE_OWNER_LIFECYCLE") == "1"


def main(*, headless: bool = False) -> None:
    common.setup_logging()
    url = "http://%s:%d/" % (HOST, PORT)
    try:
        srv = ExclusiveServer((HOST, PORT), Handler)
    except OSError:
        if os.environ.get("ROUNDTABLE_NATIVE_LAUNCH") == "1":
            # The native launcher re-probes the port. Never replace a core on a startup race.
            raise
        from .server_runtime import reuse_or_stop, show_startup_error
        action, message = reuse_or_stop(url)
        if action == "reuse":
            if os.environ.get("ROUNDTABLE_NO_BROWSER") != "1":
                webbrowser.open(url)
            return
        if action != "stopped":
            if headless:
                print(message, file=sys.stderr)
                raise SystemExit(1) from None
            show_startup_error(message)
            return
        try:
            srv = ExclusiveServer((HOST, PORT), Handler)
        except OSError:
            if headless:
                print("旧后台尚未退出，请稍后重新启动 AnY。", file=sys.stderr)
                raise SystemExit(1) from None
            show_startup_error("旧后台尚未退出，请稍后重新打开 AI Bridge。")
            return
    from .server_runtime import lock_data_directory, show_startup_error
    if os.environ.get("ROUNDTABLE_CORE_BOOT_LOG") == "1":
        print("AnY 本机端口已绑定：" + url, flush=True)
    try:
        lock = lock_data_directory()
    except OSError as error:
        srv.server_close()
        message = "AnY 无法锁定数据目录。请连接正在使用这份数据的后台，或检查目录权限后重试。"
        logger.warning("%s %s", message, error)
        if headless or os.environ.get("ROUNDTABLE_NATIVE_LAUNCH") == "1":
            print(message, file=sys.stderr)
            raise SystemExit(1) from error
        show_startup_error(message)
        return
    with lock:
        _serve_core(srv, url, headless=headless)


class RemoteListeners:
    """Own the secondary HTTP servers throughout network mode changes."""
    def __init__(self, server):
        self.server = server
        self.lock = threading.Lock()
        self.extras = []
        self.closed = False

    def _stop(self):
        for extra in self.extras:
            extra.shutdown()
            extra.server_close()
        self.extras.clear()
        self.server.lan_url = self.server.tailscale_url = self.server.tailscale_serve_url = None

    def refresh(self):
        with self.lock:
            if self.closed:
                return
            if network_settings.load()["mode"] == "local_only":
                self._stop()
                return
            if self.extras:
                return
            port = self.server.server_port
            lan, lan_url = start_lan_listener()
            ts, ts_url = start_tailscale_listener(local_port=port)
            serve_url = ts.tailscale_serve_url if ts else tls.tailscale_https_status(local_port=port).get("serve_url")
            self.extras = [item for item in (lan, ts) if item is not None]
            for item in [self.server, *self.extras]:
                item.lan_url = lan_url
                item.tailscale_url = ts_url
                item.tailscale_serve_url = serve_url
                if hasattr(self.server, "owner_lifecycle"):
                    item.owner_lifecycle = self.server.owner_lifecycle

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()


def _serve_core(srv, url, *, headless):
    from . import cloud_host, detached_jobs
    cloud_stop = threading.Event()
    threading.Thread(target=cloud_host.monitor, args=(cloud_stop,), daemon=True, name="cloud-host-security").start()
    if owner_lifecycle_enabled():
        from .owner_lifecycle import OwnerLifecycle
        drain = os.environ.get("ROUNDTABLE_NATIVE_LAUNCH") == "1"

        def busy():
            return any(row.get("running") or row.get("queued") for row in R.rooms.listing())

        srv.owner_lifecycle = OwnerLifecycle(lambda: stop_application(srv), is_busy=busy if drain else None)
        if os.environ.get("ROUNDTABLE_OWNER_LIFECYCLE") == "1":
            lease = float(os.environ.get("ROUNDTABLE_STARTUP_LEASE", "90") or "90")
            srv.owner_lifecycle.arm(lease)
    srv.remote_listeners = RemoteListeners(srv)
    srv.remote_listeners.refresh()
    lan_url, tailscale_url, tailscale_serve_url = srv.lan_url, srv.tailscale_url, srv.tailscale_serve_url
    agents.start_reaper()
    threading.Thread(target=R.cleanup_expired_trash, daemon=True, name="trash-retention").start()
    discovery.ensure_scanned(async_scan=True)
    detached_jobs.reset_shutdown()
    threading.Thread(target=detached_jobs.recover_all, args=(R.rooms,), daemon=True, name="detached-recover").start()
    print("会议室已启动：" + url)
    if lan_url:
        print("同一局域网（同一个 WiFi）可扫码或打开：" + lan_url)
    if tailscale_url:
        print("Tailscale 网络可打开：" + tailscale_url)
    if tailscale_serve_url:
        print("Tailscale Serve HTTPS 可打开：" + tailscale_serve_url)
    if os.environ.get("ROUNDTABLE_NO_BROWSER") != "1":
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    if getattr(sys, "frozen", False):
        try:
            import bridge_boot
            from pathlib import Path
            bridge_boot.mark_bundle_healthy(Path(common.LOG_DIR))
        except Exception as error:
            logger.debug("Bundle health mark failed: %s", error)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        _stop_runtime()
    finally:
        cloud_stop.set()
        srv.server_close()
        srv.remote_listeners.close()
