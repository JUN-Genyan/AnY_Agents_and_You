"""HTTP system handlers."""
import hashlib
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
        html = html.replace(b'<script type="module" src=',
                            b'<script type="application/x-any-workspace" data-src=')
        html = html.replace(b"</head>", b'<script src="/static/workspace-bootstrap.js" defer></script>\n</head>', 1)
    if token == web.RT_TOKEN:
        # The same port may be reused by a different data directory. Bind a
        # live tab to the original workspace without handing it a local path.
        context = hashlib.sha256(os.fsencode(os.path.normcase(os.path.realpath(common.LOG_DIR)))).hexdigest()
        marker = f'<meta name="rt-owner-context" content="{context}">'.encode("ascii")
        html = html.replace(b"</head>", marker + b"</head>", 1)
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
    if name == "enroll.html":
        from .. import network_settings
        source = b"managed" if network_settings.load()["mode"] == "cloud_relay" else b"user"
        body = body.replace(b"__SERVICE_SOURCE__", source)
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
    # Deletions and revoked access must take effect when an attachment is reopened.
    self.send_header("Cache-Control", "no-store")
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




def _render_oauth_callback_page(detail: dict, accept_language: str = "") -> tuple[int, str, dict[str, str]]:
    import html as html_lib
    import json as json_lib
    import secrets as secrets_lib
    from urllib.parse import quote as url_quote
    from .. import i18n

    al = str(accept_language or "").strip().lower()
    if al:
        first_lang = al.split(",", 1)[0].split(";", 1)[0].strip()
        en = not first_lang.startswith("zh")
    else:
        en = i18n.is_en()
    pick = (lambda zh, en_text: en_text if en else zh)

    accepted = bool(detail.get("accepted"))
    outcome = str(detail.get("outcome") or "invalid")
    provider_map = {"google": "Google", "azure": "Microsoft", "github": "GitHub"}
    provider_label = provider_map.get(str(detail.get("provider") or ""), pick("第三方账号", "third-party account"))
    desktop_return = bool(accepted and detail.get("desktop_return") and detail.get("attempt_id"))

    if outcome == "ok":
        tone = "ok"
        badge = "✓"
        heading = pick("授权已完成", "Authorization Complete")
        desc = (
            pick(f"已完成 {provider_label} 验证，正在返回 AnY。", f"{provider_label} verification succeeded. Returning to AnY.")
            if desktop_return
            else pick(f"已完成 {provider_label} 验证，可关闭此标签页。", f"{provider_label} verification succeeded. You can close this tab.")
        )
    elif outcome == "cancelled":
        tone = "warn"
        badge = "!"
        heading = pick("已取消授权", "Authorization Cancelled")
        desc = (
            pick(f"你取消了 {provider_label} 授权，正在返回 AnY。如需登录可重新选择方式。", f"You cancelled {provider_label} sign-in. Returning to AnY.")
            if desktop_return
            else pick(f"你取消了 {provider_label} 授权。你可以关闭此标签页并返回 AnY。", f"You cancelled {provider_label} sign-in. You can close this tab and return to AnY.")
        )
    elif outcome == "failed":
        tone = "err"
        badge = "×"
        heading = pick("授权未完成", "Authorization Failed")
        desc = (
            pick(f"{provider_label} 授权返回了错误，请返回 AnY 重新发起登录。", f"{provider_label} returned an error. Return to AnY and try signing in again.")
            if desktop_return
            else pick(f"{provider_label} 授权返回了错误。请关闭此标签页并返回 AnY 重试。", f"{provider_label} returned an error. Close this tab and try again in AnY.")
        )
    else:
        tone = "err"
        badge = "×"
        heading = pick("链接无效或已过期", "Link Invalid or Expired")
        desc = pick("这次授权回调已失效或已被使用。请返回 AnY 重新发起登录。", "This authorization link is invalid or already used. Return to AnY and start sign-in again.")

    return_url = ""
    action_html = ""
    script_html = ""
    headers = {
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }
    if desktop_return:
        attempt_id = str(detail["attempt_id"])
        return_url = f"any://auth/return?attempt={url_quote(attempt_id, safe='')}&status={url_quote(outcome, safe='')}"
        script_nonce = secrets_lib.token_urlsafe(16)
        action_html = (
            f'<div class="actions">'
            f'<a class="btn" id="openApp" href="{html_lib.escape(return_url, quote=True)}">{html_lib.escape(pick("立即返回 AnY", "Return to AnY"))}</a>'
            f'</div>'
            f'<p class="sub">{html_lib.escape(pick("若浏览器弹出「打开 AnY」确认框，勾选始终允许后以后将自动切回应用。", "If your browser asks to open AnY, check Always allow so future sign-ins return automatically."))}</p>'
        )
        script_html = f'<script nonce="{script_nonce}">window.location.href={json_lib.dumps(return_url)};</script>'
        headers["Content-Security-Policy"] = (
            f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{script_nonce}'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
    else:
        headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )

    html_lang = "en" if en else "zh-CN"
    page_title = pick("AnY 云账号", "AnY Cloud Account")
    brand_label = pick("AnY · 云账号", "AnY · Cloud Account")
    page = (
        f'<!doctype html><html lang="{html_lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f'<title>{html_lib.escape(page_title)}</title>'
        '<style>'
        ':root{--bg:#f4f3f0;--card:#ffffff;--fg:#1d1c1a;--mut:#62605b;--line:#e4e1d9;'
        '--pri:#1d1c1a;--pri-fg:#ffffff;--ok:#2f7d4d;--warn:#b7791f;--err:#c93d2b}'
        '@media(prefers-color-scheme:dark){:root{--bg:#121110;--card:#1b1a18;--fg:#eceae3;--mut:#a6a29a;--line:#2d2b28;'
        '--pri:#eceae3;--pri-fg:#141311;--ok:#47a76c;--warn:#e0a448;--err:#e56b5b}}'
        '*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;'
        'background:var(--bg);color:var(--fg);font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}'
        'main{width:100%;max-width:440px;background:var(--card);border:1px solid var(--line);border-radius:16px;'
        'padding:28px 26px;text-align:center;box-shadow:0 12px 32px rgba(0,0,0,.08)}'
        '.brand{font-size:12px;font-weight:700;letter-spacing:.08em;color:var(--mut);margin:0 0 14px}'
        '.badge{width:46px;height:46px;border-radius:50%;margin:0 auto 14px;display:grid;place-items:center;'
        'font-size:22px;font-weight:700;color:#fff;background:var(--ok)}'
        '.badge.warn{background:var(--warn)}.badge.err{background:var(--err)}'
        'h1{margin:0 0 10px;font-size:20px;line-height:1.3}'
        'p{margin:0;color:var(--mut);font-size:14px}'
        '.actions{margin-top:22px;display:flex;justify-content:center}'
        '.btn{display:inline-flex;align-items:center;justify-content:center;min-height:40px;padding:0 20px;'
        'border-radius:10px;background:var(--pri);color:var(--pri-fg);text-decoration:none;font-weight:600;font-size:14px}'
        '.sub{margin-top:14px;font-size:12px}'
        '</style></head><body><main>'
        f'<p class="brand">{html_lib.escape(brand_label)}</p>'
        f'<div class="badge {tone}" aria-hidden="true">{badge}</div>'
        f'<h1>{html_lib.escape(heading)}</h1>'
        f'<p>{html_lib.escape(desc)}</p>'
        f'{action_html}'
        '</main>'
        f'{script_html}'
        '</body></html>'
    )
    return (200 if accepted else 400), page, headers


def oauth(self: "Handler", path, qs):
    from .. import cloud_account
    if self._is_local_owner() and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
        detail = cloud_account.accept_oauth_callback_detail(
            path.removeprefix(cloud_account.OAUTH_CALLBACK), parse_qs(qs, keep_blank_values=True),
        )
    else:
        detail = {"accepted": False, "outcome": "invalid", "attempt_id": "", "provider": "", "desktop_return": False}
    status, page, headers = _render_oauth_callback_page(detail, accept_language=self.headers.get("Accept-Language") or "")
    return self._send(status, page.encode("utf-8"), "text/html; charset=utf-8", headers)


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
            "service_source": net["service_source"],
            "cloud_relay": net.get("cloud_relay"),
            "cloud_relay_ready": bool(net.get("cloud_relay_ready")),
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


def get_server_health(self: "Handler", path, q):
    # Authentication is checked in do_GET. Do not enumerate hosts, touch the
    # room registry, wait for an agent or consult a cloud provider here.
    return self._json(200, {"app": "AnY", "api_revision": API_REVISION, "version": VERSION})


def get_server_activity(self: "Handler", path, q):
    if not self._is_local_owner():
        return self._json(403, {"error": "只有本机所有者可以查询后台任务状态"})
    return self._json(200, {"busy": bool(R.rooms.busy_rooms())})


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
