"""HTTP devices handlers."""
import json
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, quote

from .. import app_settings, common, devices, invites, members, network_settings, registry
from .. import room as R
from ..common import MAX_BODY

if TYPE_CHECKING:
    from ..web import Handler




def get_devices(self: "Handler", path, q):
    from .. import cloud_account, cloud_host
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


def get_devices_pending(self: "Handler", path, q):
    return self._json(200, {"requests": devices.pending_approvals()})


def get_devices_code_status(self: "Handler", path, q):
    status = devices.code_status((q.get("id") or [""])[0])
    return self._json(200, status) if status is not None else self._json(404, {"error": "接入码不存在"})


def get_settings_network(self: "Handler", path, q):
    snapshot = self._network_snapshot()
    if self._is_host_owner():
        snapshot["active_quick_code"] = devices.active_quick_code()
    return self._json(200, snapshot)


def get_invites(self: "Handler", path, q):
    if not self._can_manage_collaboration():
        return self._json(403, {"error": "此设备无权管理邀请"})
    return self._json(200, {"invites": invites.listing(), "guests": invites.guest_listing(), "defaults": app_settings.invite_defaults()})


def post_guest_redeem(self: "Handler", path):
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


def post_auth_restore(self: "Handler", path):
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


def post_devices_enroll(self: "Handler", path):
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


def post_devices_request_login(self: "Handler", path):
    from .. import web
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
    web.logger.info("Device login request %s from %s (%s)", result["id"], self._client_ip(), result["label"])
    return self._json(202, {"ok": True, **result})


def post_devices_restore(self: "Handler", path):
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


def post_devices_recover(self: "Handler", path):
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


def post_invites_resolve_owner(self: "Handler", path):
    from .. import web
    if not self._from_browser():
        return self._json(403, {"error": web.USER_ONLY_MSG})
    data = self._read_json()
    if data is None:
        return
    try:
        invite = invites.find(str(data.get("invite") or ""))
    except invites.InviteError as error:
        return self._json(error.code, {"error": str(error)})
    return self._json(200, {"room": invite.get("room") or ""})


def post_cloud_account(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上管理云账号"})
    from .. import cloud_account
    code, response = cloud_account.handle(data, callback_port=self.server.server_port)
    return self._json(code, response)


def _entry_meta(self: "Handler", explicit_base: str | None) -> tuple[str, str, bool]:
    """Return (resolved_base, entry_source, is_official_relay)."""
    custom = self._base_url(explicit_base)
    if custom:
        return custom, "self_hosted", False
    cfg = network_settings.load()
    is_official = cfg.get("mode") == "cloud_relay"
    base = self._default_remote_base()
    source = "official_relay" if is_official else ("custom_domain" if cfg.get("mode") == "custom_domain" else "self_hosted")
    return base, source, is_official


def post_invites(self: "Handler", path, data):
    from .. import sanitize
    room_id = str(data.get("room") or "")
    r = R.rooms.get(room_id)
    if r is None or common.is_archived(r.meta.get("status")):
        return self._json(400, {"error": "会话不存在或已归档"})
    try:
        issued = invites.create(room_id, data.get("permissions"), str(data.get("label") or "游客邀请"),
                                data.get("expires_days"))
    except invites.InviteError as error:
        return self._json(error.code, {"error": str(error)})
    base, entry_source, is_official = _entry_meta(self, data.get("base"))
    raw_url = (base.rstrip("/") + "/join#invite=" + quote(issued["token"])) if base else ""
    url, uses_gateway = sanitize.build_managed_share_url("join", issued["token"], raw_url) if is_official and raw_url else (raw_url, False)
    return self._json(200, {"ok": True, "token": issued["token"],
                            "invite": invites.public(issued), "url": url,
                            "entry_source": entry_source,
                            "is_official_relay": is_official,
                            "uses_official_gateway": uses_gateway,
                            "expires": issued["expires"]})


def post_invites_revoke(self: "Handler", path, data):
    try:
        invites.revoke(str(data.get("id") or ""))
    except invites.InviteError as error:
        return self._json(error.code, {"error": str(error)})
    return self._json(200, {"ok": True})


def post_guests_remove(self: "Handler", path, data):
    try:
        return self._json(200, invites.remove_guest(str(data.get("id") or "")))
    except invites.InviteError as error:
        return self._json(error.code, {"error": str(error)})


def post_devices_code_cancel(self: "Handler", path, data):
    try:
        return self._json(200, devices.cancel_code(str(data.get("id") or "")))
    except devices.DeviceError as error:
        return self._json(error.code, {"error": str(error)})


def post_devices_code(self: "Handler", path, data):
    from .. import sanitize
    quick = data.get("quick") is True
    personal = data.get("personal") is True or quick
    if network_settings.load()["mode"] == "local_only":
        return self._json(409, {"error": "主机当前仅允许本机访问，请先调整网络与访问设置"})
    if (not personal or quick) and not self._is_host_owner():
        return self._json(403, {"error": "请在主机电脑上生成扫码直连或受限接入码"})
    base, entry_source, is_official = _entry_meta(self, data.get("base"))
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
    raw_url = (base.rstrip("/") + enroll_suffix) if base else ""
    url, uses_gateway = sanitize.build_managed_share_url("connect", result["token"], raw_url) if is_official and raw_url else (raw_url, False)
    return self._json(200, {"ok": True, "id": result["id"], "code": result["token"], "expires": result["expires"],
                            "quick": quick, "ttl_seconds": data.get("ttl_seconds", devices.DEVICE_TTL),
                            "duplicate_device": result.get("duplicate_device"),
                            "suggested_label": result.get("suggested_label"),
                            "entry_source": entry_source,
                            "is_official_relay": is_official,
                            "uses_official_gateway": uses_gateway,
                            "url": url})


def post_devices_approve(self: "Handler", path, data):
    from .. import web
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
        web.logger.info("Personal device %s approved by %s", device["id"], getattr(self, "_device_id", "") or "local host")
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
        web.logger.info("Pending device %s approved by %s (replaced=%s)",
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


def post_devices_pending_reject(self: "Handler", path, data):
    try:
        request_id = str(data.get("id") or "")
        result = (devices.cancel_code(request_id, pending_only=True) if request_id.startswith("code_")
                  else devices.reject_login_request(request_id))
    except devices.DeviceError as error:
        return self._json(error.code, {"error": str(error)})
    return self._json(200, result)


def post_settings_network(self: "Handler", path, data):
    from .. import cloud_relay, workspace_access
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
    cloud_relay.refresh()
    workspace_access.trigger_sync_async()
    return self._json(200, {"ok": True, "network": self._network_snapshot()})


def post_settings_network_relay_reconnect(self: "Handler", path, data):
    from .. import cloud_relay, workspace_access
    cloud_relay.reconnect()
    workspace_access.trigger_sync_async()
    return self._json(200, {"ok": True, "network": self._network_snapshot()})


def post_settings_network_test(self: "Handler", path, data):
    target_url = str(data.get("url") or "").strip()
    if not target_url:
        cfg = network_settings.load()
        target_url = cfg.get("custom_base_url") or ""
    try:
        result = network_settings.test_self_hosted_endpoint(target_url)
    except network_settings.NetworkSettingsError as error:
        return self._json(error.code, {"ok": False, "error": str(error)})
    return self._json(200, result)


def post_devices_management_keys(self: "Handler", path, data):
    return self._json(200, devices.create_management_keys())


def post_devices_cloud_bind(self: "Handler", path, data):
    from .. import cloud_host
    try:
        if path.endswith("/bind"):
            code, result = cloud_host.bind(data.get("approval"))
        else:
            code, result = cloud_host.recover(data.get("recovery"), data.get("new_recovery"), data.get("new_approval"))
    except devices.DeviceError as error:
        return self._json(error.code, {"error": str(error)})
    return self._json(code, result)


def post_devices_workers_create(self: "Handler", path, data):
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


def post_devices_workers_revoke(self: "Handler", path, data):
    try:
        revoked = devices.revoke_worker_device(str(data.get("id") or ""))
    except devices.DeviceError as error:
        return self._json(error.code, {"error": str(error)})
    for room in R.rooms.all():
        members.broker.cancel(room.id, revoked, revoked=True)
    return self._json(200, {"ok": True})


def post_devices_resume(self: "Handler", path, data):
    devices.set_dispatch_frozen(False)
    return self._json(200, {"ok": True})


def post_devices_pause(self: "Handler", path, data):
    devices.set_dispatch_frozen(True)
    ids = [row["id"] for row in devices.listing()]
    for room in R.rooms.all():
        for device_id in ids:
            room.revoke_dispatch_device(device_id)
    return self._json(200, {"ok": True})


def post_devices_link(self: "Handler", path, data):
    from .. import sanitize
    base, entry_source, is_official = _entry_meta(self, data.get("base"))
    if not base:
        return self._json(400, {"error": "请填写设备可以访问的地址"})
    try:
        result = devices.create_link(str(data.get("label") or ""),
                                     default_dispatch=data.get("default_dispatch") is True,
                                     ttl_seconds=data.get("ttl_seconds", devices.DEVICE_TTL),
                                     replace_device_id=str(data.get("replace_device_id") or ""))
    except devices.DeviceError as error:
        return self._json(error.code, {"error": str(error)})
    raw_url = base.rstrip("/") + "/enroll#device=" + quote(result["token"])
    url, uses_gateway = sanitize.build_managed_share_url("device", result["token"], raw_url) if is_official else (raw_url, False)
    return self._json(200, {"ok": True, "id": result["device"]["id"],
                            "replaced": result.get("replaced", False),
                            "expires_at": result["device"]["expires_at"],
                            "entry_source": entry_source,
                            "is_official_relay": is_official,
                            "uses_official_gateway": uses_gateway,
                            "url": url})


def post_devices_config(self: "Handler", path, data):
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


def post_devices_revoke(self: "Handler", path, data):
    from .. import web
    try:
        device_id = str(data.get("id") or "")
        devices.revoke(device_id)
    except devices.DeviceError as error:
        return self._json(error.code, {"error": str(error)})
    R.rooms.set_device_dispatch(device_id, ())
    for room in R.rooms.all():
        room.revoke_dispatch_device(device_id)
    web.logger.info("Device %s revoked by %s", device_id, getattr(self, "_device_id", "") or "local host")
    return self._json(200, {"ok": True})
