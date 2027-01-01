# -*- coding: utf-8 -*-
"""HTTP 接口和启动。

会议相关的接口都带会议号：/api/r/<会议号>/<动作>，每个浏览器标签页可以开着不同的会议，互不影响。
管理员接口只认页面注入的 X-RT-Token；
外部程序用 /api/post 或 /mcp；钩子用 /api/guard/*（带钥匙）。"""
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import ssl
import sys
import tempfile
import threading
import time
import webbrowser
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from subprocess import SubprocessError
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import (
    access,
    acp,
    agent_settings,
    agents,
    app_settings,
    common,
    conn_settings,
    connections,
    data_export,
    debate,
    devices,
    discovery,
    execution,
    extensions,
    install,
    invites,
    mcp,
    members,
    model_catalog,
    network_settings,
    pal,
    projects,
    registry,
    tls,
)
from . import room as R
from .common import HERE, HOST, MAX_ANN, MAX_BODY, MAX_UPLOAD, PORT, in_dir, kind_of
from .guard import USER, guard
from .http_server import BoundedServer, page_headers
from .version import API_REVISION, VERSION

RT_TOKEN = secrets.token_urlsafe(24)   # 每次启动随机；页面加载时注入 HTML，前端每个请求带 X-RT-Token
logger = common.get_logger(__name__)
USER_ONLY_MSG = "这个接口只给网页上的用户用；外部程序请用 /api/post 或 /mcp 并写明自己的身份"
STATIC = os.path.join(HERE, "static")
INDEX = os.environ.get("ROUNDTABLE_INDEX") or os.path.join(HERE, "index.html")   # 页面；开发时可以指到别的文件
ROOM_PATH = re.compile(r"^/api/r/([^/]+)/([a-z/]+)$")
# Windows 上 mimetypes 读注册表，字体类型经常拿不准，给打包内用到的格式写死
STATIC_MIME_OVERRIDES = {".js": "text/javascript", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf"}


from . import routes, web_auth, web_io
from .routes import external as route_external
from .routes import rooms as route_rooms
from .routes import shares as route_shares
from .routes import social as route_social
from .routes import system as route_system
from .routes import workspace as route_workspace


class Handler(BaseHTTPRequestHandler):
    server: ThreadingHTTPServer
    server_version = "AIBridge"

    _device_id: str
    _read_only_device: bool
    _personal_device: bool

    _from_browser = web_auth._from_browser
    _verify_device_token = web_auth._verify_device_token
    _cookies = web_auth._cookies
    _owner_cookie = web_auth._owner_cookie
    _device_cookie_info = web_auth._device_cookie_info
    _device_cookie = web_auth._device_cookie
    _is_local_owner = web_auth._is_local_owner
    _is_host_owner = web_auth._is_host_owner
    _can_manage_collaboration = web_auth._can_manage_collaboration
    _can_expand_trust = web_auth._can_expand_trust
    _check_external_work_grants = web_auth._check_external_work_grants
    _secure_device_channel = web_auth._secure_device_channel
    _https = web_auth._https
    _client_ip = web_auth._client_ip
    _network_snapshot = web_auth._network_snapshot
    _remote_blocked = web_auth._remote_blocked
    _default_remote_base = web_auth._default_remote_base
    _device_cookie_header = web_auth._device_cookie_header
    _safe_next_path = staticmethod(web_auth._safe_next_path)
    _base_url = staticmethod(web_auth._base_url)
    _bearer = web_auth._bearer
    _auth_failure: str = ""
    authorize_write = web_auth.authorize_write

    _owner_page = route_system._owner_page
    _static = route_system._static
    _serve_file = route_system._serve_file

    _external_post = route_external._external_post
    _external_get = route_external._external_get
    _mcp = route_external._mcp
    _guard = route_external._guard

    _room_post = route_rooms._room_post
    _recall = route_rooms._recall

    def handle(self):
        with R.rooms.request_scope():
            super().handle()

    def log_message(self, *a):
        pass

    _send = web_io._send
    _json = web_io._json
    _send_file = web_io._send_file
    _length = web_io._length
    _read_chunked_body = web_io._read_chunked_body
    _read_json = web_io._read_json

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path.startswith("/cloud/oauth/callback/"):
            return route_system.oauth(self, path, qs)
        q = parse_qs(qs)
        if path == "/api/server/info":
            return route_system.server_info(self, path, qs)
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
        if not path.startswith("/api/") and path != "/mcp":
            return route_system.page(self, path)
        if path == "/api/events":
            from .sse_hub import subscribe
            return subscribe(self)
        if path == "/mcp":
            return self._json(405, {"error": "这个 MCP 服务只收 POST"}, {"Allow": "POST"})
        if path.startswith("/api/external/share/"):
            route_shares.handle_get(self, path, q)
            return
        if path.startswith("/api/external/"):
            return self._external_get(path, q)
        if path.startswith("/api/workspace/"):
            route_workspace.handle_get(self, path, q)
            return
        if path.startswith("/api/shares"):
            route_shares.handle_get(self, path, q)
            return
        if path.startswith("/api/social/") or path == "/api/contacts/status":
            route_social.handle_get(self, path, q)
            return
        if path.startswith("/api/") and not self._from_browser():
            if getattr(self, "_auth_failure", "") == "revoked":
                return self._json(403, {"error": "这台设备的访问权限已被撤销", "error_code": "ACCESS_REVOKED"})
            if getattr(self, "_auth_failure", "") == "workspace_scope":
                return self._json(403, {"error": "当前跨设备会话无权访问此管理接口", "error_code": "ROOM_FORBIDDEN"})
            return self._json(403, {"error": USER_ONLY_MSG})
        handler = routes.GET.get(path)
        if handler:
            return handler(self, path, q)
        return route_rooms.get_room(self, path, q)

    do_HEAD = do_GET

    # ---------- POST ----------
    def do_POST(self):
        path, _, qs = self.path.partition("?")
        if self._remote_blocked():
            return self._json(403, {"error": "当前主机处于「仅本机」网络模式，已关闭远程访问。"})
        if path.endswith("/upload") or path == "/api/send":
            self.connection.settimeout(120)
        if path.startswith("/api/external/share/"):
            route_shares.handle_post(self, path)
            return
        if path in ("/mcp", "/api/post") or path.startswith(("/api/guard/", "/api/external/")):
            return route_external.post(self, path)
        if path.startswith("/api/workspace/"):
            route_workspace.handle_post(self, path)
            return
        if path.startswith("/api/shares"):
            route_shares.handle_post(self, path)
            return
        if path.startswith("/api/social/") or path in ("/api/contacts/onboard", "/api/contacts/probe", "/api/contacts/revoke"):
            route_social.handle_post(self, path)
            return
        early = routes.BEFORE_JSON.get(path)
        if early:
            return early(self, path)
        if not self._from_browser():
            if getattr(self, "_auth_failure", "") == "revoked":
                return self._json(403, {"error": "这台设备的访问权限已被撤销", "error_code": "ACCESS_REVOKED"})
            if getattr(self, "_auth_failure", "") == "workspace_scope":
                return self._json(403, {"error": "当前跨设备会话无权访问此管理接口", "error_code": "ROOM_FORBIDDEN"})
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
        if not self.authorize_write(path):
            return
        handler = routes.POST.get(path)
        if handler:
            return handler(self, path, data)
        return self._send(404, b"not found", "text/plain")


def _int(q, name):
    try:
        return max(0, int((q.get(name) or ["0"])[0]))
    except ValueError:
        return 0


class ExclusiveServer(BoundedServer):
    def __init__(self, *args, **kwargs):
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


_stop_runtime = route_system._stop_runtime
_close_runtime_resources = route_system._close_runtime_resources
stop_application = route_system.stop_application
stop_idle_for_update = route_system.stop_idle_for_update


def start_lan_listener(port: int | None = None) -> tuple[ExclusiveServer | None, str | None]:
    """在同一份 Handler 上再开一个只绑局域网地址的口子。没有局域网或端口被占就 (None, None)。
    如果配置了 TLS 证书则启用 HTTPS，否则维持局域网 HTTP。"""
    ip = common.lan_ipv4()
    if not ip:
        return None, None
    explicit_env = os.environ.get("ROUNDTABLE_LAN_PORT")
    requested = int(explicit_env) if (port is None and explicit_env is not None) else (8766 if port is None else port)
    ports_to_try = [requested]
    if port is None and explicit_env is None:
        # 默认 8766 被其他程序占用时自动顺延尝试相邻端口，避免直接判定无局域网入口
        ports_to_try.extend(p for p in range(8768, 8776) if p != PORT)
    srv: ExclusiveServer | None = None
    last_error: OSError | None = None
    for candidate_port in ports_to_try:
        try:
            srv = ExclusiveServer((ip, candidate_port), Handler)
            break
        except OSError as error:
            last_error = error
    if srv is None:
        logger.warning("局域网入口没开成（%s:%s）：%s", ip, requested, last_error)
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
    common.context_thread(target=srv.serve_forever, daemon=True).start()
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
    common.context_thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.tailscale_url


def owner_lifecycle_enabled(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("ROUNDTABLE_NO_BROWSER") != "1" or env.get("ROUNDTABLE_OWNER_LIFECYCLE") == "1"


def main(*, headless: bool = False) -> None:
    from . import i18n
    i18n.configure_stdio()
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
    from .server_runtime import clear_lock_owner, describe_lock_owner, lock_data_directory, show_startup_error, write_lock_owner
    if os.environ.get("ROUNDTABLE_CORE_BOOT_LOG") == "1":
        print("AnY 本机端口已绑定：" + url, flush=True)
    try:
        lock = lock_data_directory()
    except OSError as error:
        srv.server_close()
        detail = describe_lock_owner()
        message = f"AnY 无法锁定数据目录{detail}。请连接正在使用这份数据的后台，或先结束占用进程 / 检查目录权限后重试。"
        logger.warning("%s %s", message, error)
        if headless or os.environ.get("ROUNDTABLE_NATIVE_LAUNCH") == "1":
            print(message, file=sys.stderr)
            raise SystemExit(1) from error
        show_startup_error(message)
        return
    with lock:
        write_lock_owner(port=srv.server_port)
        try:
            _serve_core(srv, url, headless=headless)
        finally:
            clear_lock_owner()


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

    def refresh(self, *, force: bool = False):
        with self.lock:
            if self.closed:
                return
            if network_settings.load()["mode"] == "local_only":
                self._stop()
                return
            if self.extras and not force:
                return
            if self.extras and force:
                self._stop()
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
    from . import cloud_account, cloud_host, cloud_relay, detached_jobs, workspace_access, workspace_directory
    cloud_stop = threading.Event()

    def _on_cloud_event(event: str, info: dict) -> None:
        if event == "login":
            network_settings.auto_activate_on_login(str(info.get("consent_version") or ""))
        elif event in ("logout", "expired"):
            network_settings.handle_sign_out()
            workspace_directory.clear_sessions()
        listeners = getattr(srv, "remote_listeners", None)
        if listeners is not None:
            listeners.refresh()
        cloud_relay.refresh()
        workspace_access.on_account_event(event, info)
        from . import agent_shares, contacts_social
        agent_shares.on_account_event(event, account_id=str(info.get("account_id") or ""))
        if event in ("logout", "expired", "revoked", "switch"):
            contacts_social.clear_directed_sessions(str(info.get("account_id") or ""))
        elif event == "login":
            contacts_social.clear_directed_sessions("")

    cloud_account.set_relay_hook(_on_cloud_event)
    common.context_thread(target=cloud_host.monitor, args=(cloud_stop,), daemon=True, name="cloud-host-security").start()
    common.context_thread(target=workspace_access.start_heartbeat_monitor, args=(cloud_stop,), daemon=True, name="workspace-host-sync").start()
    relay_thread = cloud_relay.start(srv.server_port, cloud_stop)
    if owner_lifecycle_enabled():
        from .owner_lifecycle import OwnerLifecycle
        drain = os.environ.get("ROUNDTABLE_NATIVE_LAUNCH") == "1"

        def busy():
            if cloud_account.has_active_oauth():
                return True
            return drain and any(row.get("running") or row.get("queued") for row in R.rooms.listing())

        srv.owner_lifecycle = OwnerLifecycle(lambda: stop_application(srv), is_busy=busy)
        if os.environ.get("ROUNDTABLE_OWNER_LIFECYCLE") == "1":
            lease = float(os.environ.get("ROUNDTABLE_STARTUP_LEASE", "90") or "90")
            srv.owner_lifecycle.arm(lease)
    srv.remote_listeners = RemoteListeners(srv)
    srv.remote_listeners.refresh()

    def _direct_https_url() -> str:
        for candidate in (getattr(srv, "tailscale_serve_url", None), getattr(srv, "tailscale_url", None)):
            text = str(candidate or "").strip().rstrip("/")
            if text.startswith("https://"):
                return text
        return ""

    workspace_access.set_direct_https_resolver(_direct_https_url)
    workspace_access.trigger_sync_async()
    lan_url, tailscale_url, tailscale_serve_url = srv.lan_url, srv.tailscale_url, srv.tailscale_serve_url
    common.context_thread(target=R.ws.collect_snapshot_indexes, daemon=True, name="snapshot-retention").start()
    common.context_thread(target=R.cleanup_expired_trash, daemon=True, name="trash-retention").start()
    discovery.ensure_scanned(async_scan=True)
    detached_jobs.reset_shutdown()
    common.context_thread(target=detached_jobs.recover_all, args=(R.rooms,), daemon=True, name="detached-recover").start()
    from .i18n import tr as _tr
    print(_tr("会议室已启动：", "AnY started: ") + url)
    if lan_url:
        print(_tr("同一局域网（同一个 WiFi）可扫码或打开：", "LAN (same Wi-Fi): ") + lan_url)
    if tailscale_url:
        print(_tr("Tailscale 网络可打开：", "Tailscale URL: ") + tailscale_url)
    if tailscale_serve_url:
        print(_tr("Tailscale Serve HTTPS 可打开：", "Tailscale Serve HTTPS: ") + tailscale_serve_url)
    if os.environ.get("ROUNDTABLE_NO_BROWSER") != "1":
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    if getattr(sys, "frozen", False):
        try:
            from pathlib import Path

            import bridge_boot
            bridge_boot.mark_bundle_healthy(Path(common.LOG_DIR))
        except Exception as error:
            logger.debug("Bundle health mark failed: %s", error)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        _stop_runtime()
    finally:
        cloud_stop.set()
        try:
            workspace_access.sync_host_registration(offline=True, timeout=2.0)
        except Exception:
            logger.debug("Workspace host offline announcement skipped on shutdown")
        cloud_relay.refresh()
        relay_thread.join(timeout=1.5)
        srv.server_close()
        srv.remote_listeners.close()


__getattr__ = common.legacy_path  # legacy path imports


# Keep the pre-split public import surface.
__all__ = [
    "API_REVISION", "Any", "BaseHTTPRequestHandler", "BoundedServer", "ExclusiveServer", "HERE", "HOST", "Handler",
    "INDEX", "MAX_ANN", "MAX_BODY", "MAX_UPLOAD", "Mapping", "PORT", "R", "ROOM_PATH", "RT_TOKEN",
    "RemoteListeners", "STATIC", "STATIC_MIME_OVERRIDES", "SubprocessError", "ThreadingHTTPServer", "USER",
    "USER_ONLY_MSG", "VERSION", "access", "acp", "agent_settings", "agents", "app_settings", "common",
    "conn_settings", "connections", "data_export", "debate", "devices", "discovery", "execution", "extensions",
    "formatdate", "guard", "hmac", "in_dir", "install", "invites", "io", "json", "kind_of", "logger", "main", "mcp",
    "members", "mimetypes", "model_catalog", "network_settings", "os", "owner_lifecycle_enabled", "page_headers",
    "pal", "parse_qs", "projects", "quote", "re", "registry", "secrets", "ssl", "start_lan_listener",
    "start_tailscale_listener", "stop_application", "stop_idle_for_update", "sys", "tempfile", "threading", "time",
    "tls", "unquote", "urlsplit", "webbrowser",
]
