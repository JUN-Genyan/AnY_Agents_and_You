"""HTTP system handlers."""
import mimetypes
import os
import re
import sys
import tempfile
import time
import threading
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, unquote

from .. import agents, acp, app_settings, common, data_export, pal
from .. import room as R
from ..common import in_dir, kind_of
from ..version import API_REVISION, VERSION

if TYPE_CHECKING:
    from ..web import Handler


def _owner_page(self: "Handler", token, extra=None):
    from .. import web
    html = getattr(self.server, "ui_index", None)
    if html is None:
        with open(web.INDEX, "rb") as f:
            html = f.read()
    if token.startswith("dev_"):
        html = html.replace(b'<script data-workspace-script src=',
                            b'<script type="application/x-any-workspace" data-src=')
        html = html.replace(b"</head>", b'<script src="/static/workspace-bootstrap.js" defer></script>\n</head>', 1)
    html = html.replace(b"__RT_TOKEN__", token.encode("ascii"))
    html = html.replace(b"__RT_VERSION__", VERSION.encode("ascii"))
    html = html.replace(b"__RT_API_REV__", str(API_REVISION).encode("ascii"))
    return self._send(200, html, "text/html; charset=utf-8", extra)


def _static(self: "Handler", name, ctype):
    from .. import web
    if name == "member-connector.zip":
        if not self._from_browser() and not self._owner_cookie() and not self._device_cookie():
            return self._json(403, {"error": web.USER_ONLY_MSG})
        if not os.path.isfile(os.path.join(web.STATIC, name)) and not getattr(sys, "frozen", False):
            from ..member_package import build
            build()
    p = os.path.join(web.STATIC, name)
    if not os.path.isfile(p):
        return self._send(404, b"not found", "text/plain")
    body = getattr(self.server, "ui_assets", {}).get(name)
    if body is None:
        with open(p, "rb") as f:
            body = f.read()
    self._send(200, body, ctype)


def _serve_file(self: "Handler", rel, private_share=False):
    rel = unquote(rel)
    if "\x00" in rel:
        return self._send(400, b"bad", "text/plain")
    base = os.path.realpath(common.MEET_DIR)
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




def oauth(self: "Handler", path, qs):
    from .. import cloud_account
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


def server_info(self: "Handler", path, qs):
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


def page(self: "Handler", path):
    from .. import web
    if path == "/enroll":
        return self._static("enroll.html", "text/html; charset=utf-8")
    if path == "/join":
        return self._static("join.html", "text/html; charset=utf-8")
    if path in ("/", "/index.html"):
        device_token, device_info = self._device_cookie_info()
        if device_token and device_info:
            return self._owner_page(device_token, {"Set-Cookie": self._device_cookie_header(device_token, device_info["expires_at"])})
        if self._is_local_owner():
            return self._owner_page(web.RT_TOKEN, {"Set-Cookie": "rt_owner=" + web.RT_TOKEN + "; HttpOnly; SameSite=Strict; Path=/"})
        return self._static("join.html", "text/html; charset=utf-8")
    if path.startswith("/static/") and re.match(r"^/static/[\w.\-/]+$", path):
        name = path[len("/static/"):]
        if all(part not in ("", ".", "..") for part in name.split("/")):
            ctype = web.STATIC_MIME_OVERRIDES.get(os.path.splitext(name)[1].lower()) or mimetypes.guess_type(name)[0] or "application/octet-stream"
            return self._static(name, ctype)
    if path.startswith("/files/"):
        if not self._from_browser() and not self._owner_cookie() and not self._device_cookie():
            return self._json(403, {"error": web.USER_ONLY_MSG})
        return self._serve_file(path[len("/files/"):])
    return self._send(404, b"not found", "text/plain")


def get_update_check(self: "Handler", path, q):
    if os.environ.get("ROUNDTABLE_CLI_MODE") == "1":
        from ..version import CLI_VERSION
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
    from .. import updater
    return self._json(200, updater.check() if path == "/api/update/check" else updater.status())


def get_server_runtime(self: "Handler", path, q):
    from ..server_runtime import installation
    return self._json(200, {"install": installation(), "data": os.path.realpath(common.LOG_DIR)})


def get_settings_app(self: "Handler", path, q):
    if not self._is_host_owner():
        return self._json(403, {"error": "只有主机所有者可以查看应用行为设置"})
    return self._json(200, {"settings": app_settings.load(), "effective_default_workdir": common.default_workspace_dir()})


def post_update_download(self: "Handler", path, data):
    from .. import web
    if os.environ.get("ROUNDTABLE_CLI_MODE") == "1":
        return self._json(409, {"error": "当前后台由 AnY CLI 启动，请直接在终端运行 /update 或 any update。"})
    if pal.is_msix_packaged():
        return self._json(409, {"error": "当前版本由 Microsoft Store 管理更新，请在 Microsoft Store 中检查并更新。"})
    if not self._is_local_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上下载更新"})
    from .. import updater
    try:
        if data.get('auto_install') is True:
            return self._json(200, updater.start_download(auto_install=True,
                busy=lambda: any(row.get('running') or row.get('queued') for row in R.rooms.listing()),
                stop_backend=lambda on_abort=None: web.stop_idle_for_update(self.server, on_abort=on_abort)))
        return self._json(200, updater.start_download())
    except ValueError as error:
        return self._json(409, {"error": str(error)})


def post_update_cancel(self: "Handler", path, data):
    if not self._is_local_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上操作更新"})
    from .. import updater
    return self._json(200, updater.cancel_download())


def post_update_install(self: "Handler", path, data):
    from .. import web
    if os.environ.get("ROUNDTABLE_CLI_MODE") == "1":
        return self._json(409, {"error": "当前后台由 AnY CLI 启动，请直接在终端运行 /update install 或 any update。"})
    if pal.is_msix_packaged():
        return self._json(409, {"error": "当前版本由 Microsoft Store 管理更新，请在 Microsoft Store 中检查并更新。"})
    if not self._is_local_owner() or bool(getattr(self, "_device_id", "")):
        return self._json(403, {"error": "请在运行 AnY 的电脑上安装更新"})
    if any(row.get("running") or row.get("queued") for row in R.rooms.listing()):
        return self._json(409, {"error": "还有任务正在运行或排队，请等待完成后再更新"})
    from .. import updater
    try:
        return self._json(200, updater.start_install(lambda on_abort=None: web.stop_idle_for_update(self.server, on_abort=on_abort)))
    except ValueError as error:
        return self._json(409, {"error": str(error)})


def post_ui_session(self: "Handler", path, data):
    if getattr(self, "_device_id", ""):
        return self._json(200, {"ok": True, "tracked": False})
    lifecycle = getattr(self.server, "owner_lifecycle", None)
    if lifecycle is not None:
        try:
            lifecycle.update(data.get("tab"), data.get("action"), data.get("instance"))
        except ValueError as error:
            return self._json(400, {"error": str(error)})
    return self._json(200, {"ok": True})


def post_server_exit(self: "Handler", path, data):
    from .. import web
    self._json(200, {"ok": True})
    common.context_thread(target=lambda: web.stop_application(self.server), daemon=True).start()
    return


def post_server_stop(self: "Handler", path, data):
    from .. import web
    if any(row.get("running") or row.get("queued") for row in R.rooms.listing()):
        return self._json(409, {"error": "仍有任务运行或排队，请等待结束后再更新"})
    self._json(200, {"ok": True})
    common.context_thread(target=web.stop_application, args=(self.server,), daemon=True).start()
    return


def post_settings_app_reset(self: "Handler", path, data):
    return self._json(200, {"ok": True, "settings": app_settings.reset()})


def post_data_export(self: "Handler", path, data):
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


def post_settings_app(self: "Handler", path, data):
    try:
        saved = app_settings.save(data)
    except app_settings.AppSettingsError as error:
        return self._json(400, {"error": str(error)})
    return self._json(200, {"ok": True, "settings": saved})


logger = common.get_logger("bridge.web")  # Preserve the shutdown log channel.
_shutdown_lock = threading.Lock()


def _stop_runtime(*, idle_update: bool = False) -> None:
    """Close AnY-owned idle handles while keeping detached harness workers alive by default."""
    from .. import detached_jobs
    with _shutdown_lock:
        if detached_jobs.is_shutting_down():
            return
        detached_jobs.begin_shutdown()
        keep_detached = idle_update or os.environ.get("ROUNDTABLE_KEEP_DETACHED_ON_EXIT", "1") != "0"
        _close_runtime_resources(keep_detached)


def _close_runtime_resources(keep_detached: bool) -> None:
    from .. import detached_jobs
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
    common.context_thread(target=shutdown, daemon=True).start()
    return True
