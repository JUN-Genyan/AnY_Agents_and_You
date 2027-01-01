"""HTTP agents handlers."""
import sys
from typing import TYPE_CHECKING

from .. import (
    access,
    agent_settings,
    app_settings,
    common,
    conn_settings,
    connections,
    devices,
    discovery,
    execution,
    extensions,
    install,
    members,
    model_catalog,
    registry,
)
from .. import room as R
from ..common import PORT

if TYPE_CHECKING:
    from ..web import Handler




def get_discovery(self: "Handler", path, q):
    if (q.get("scan") or [""])[0] in ("1", "true", "yes"):
        return self._json(200, discovery.scan())
    discovery.ensure_scanned(async_scan=False)
    return self._json(200, discovery.status())


def get_settings_connection(self: "Handler", path, q):
    return self._json(200, conn_settings.snapshot())


def get_extensions(self: "Handler", path, q):
    pid = (q.get("project_id") or [""])[0]
    ref = (q.get("refresh") or [""])[0] in ("1", "true", "yes")
    return self._json(200, extensions.list_extensions(
        pid, refresh=ref, local_host=self._is_host_owner(), conversations=R.rooms.listing()))


def get_agents_config(self: "Handler", path, q):
    try:
        pid = (q.get("id") or [""])[0]
        if pid:
            model_catalog.schedule_refresh(None, pid)
        host_ov = (q.get("host") or [""])[0]
        path_ov = (q.get("mcp_path") or [""])[0]
        return self._json(200, agent_settings.view(pid, host_override=host_ov, mcp_path_override=path_ov))
    except ValueError as error:
        return self._json(404, {"error": str(error)})


def get_agents(self: "Handler", path, q):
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
                                default_room_mode=app_settings.get("default_room_mode") if self._is_host_owner() else "discuss",
                                local_workspace=self._is_host_owner(),
                                manage_collaboration=self._can_manage_collaboration(),
                                guest_runners={pid: devices.discussion_image(pid) if self._is_host_owner() else True
                                               for pid in registry.enabled_ids() if access.guest_model(pid)},
                                macos_workspace_picker=sys.platform == "darwin" and self._is_host_owner(),
                                owner_devices=devices.listing(getattr(self, "_device_id", "")),
                                connections=connections.catalog(), members=member_rows,
                                discovery=discovery.status(), connection_settings=conn_settings.snapshot(),
                                mcp_url="http://127.0.0.1:%d/mcp" % PORT, **installation_details))


def post_agents_add(self: "Handler", path):
    from .. import web
    data = self._read_json()
    if data is None:
        return
    if not self._from_browser():
        return self._json(403, {"error": web.USER_ONLY_MSG})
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


def post_agents_remove(self: "Handler", path):
    from .. import web
    data = self._read_json()
    if data is None:
        return
    if not self._from_browser():
        return self._json(403, {"error": web.USER_ONLY_MSG})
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


def post_agents_restore(self: "Handler", path):
    from .. import web
    data = self._read_json()
    if data is None:
        return
    if not self._from_browser():
        return self._json(403, {"error": web.USER_ONLY_MSG})
    if not self._is_host_owner():
        return self._json(403, {"error": "不能从其他设备恢复本机代理。"})
    if not registry.restore_preset(str(data.get("id") or "")):
        return self._json(404, {"error": "未找到已安装的程序，请重新检测"})
    return self._json(200, {"ok": True})


def post_agents_install(self: "Handler", path):
    from .. import web
    data = self._read_json()
    if data is None:
        return
    if not self._from_browser():
        return self._json(403, {"error": web.USER_ONLY_MSG})
    if not self._is_host_owner():
        return self._json(403, {"error": "不能从其他设备写入本机宿主配置。"})
    token = str(data.get("token") or "")
    if not token or access.identify(token) != str(data.get("contact") or data.get("host") or ""):
        return self._json(400, {"error": "请先生成此联系人的接入密钥"})
    ok, msg = install.host_install(str(data.get("host") or ""), token)
    return self._json(200 if ok else 409, {"ok": ok, "msg": msg, "hosts": install.hosts_status()})


def post_agents_config(self: "Handler", path, data):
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


def post_agents_guest_runner(self: "Handler", path, data):
    from .. import guest_runner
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


def post_agents_transfer(self: "Handler", path, data):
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


def post_agents_config_mcp(self: "Handler", path, data):
    try:
        if path.endswith("/desktop"):
            target = agent_settings.prepare_desktop(str(data.get("id") or ""), data.get("revision"))
            return self._json(200, {"ok": True, "id": target})
        desktop_ov = data.get("desktop") if isinstance(data.get("desktop"), dict) else None
        result = agent_settings.install_mcp(
            str(data.get("id") or ""),
            data.get("replace_key") is True,
            data.get("revision"),
            desktop_override=desktop_ov,
        )
        return self._json(200, {"ok": True, "message": result})
    except (ValueError, OSError) as error:
        return self._json(400, {"error": str(error)})


def post_extensions_open_folder(self: "Handler", path, data):
    try:
        return self._json(200, extensions.open_folder(
            str(data.get("root_id") or ""),
            local_host=self._is_host_owner(),
            conversations=R.rooms.listing()))
    except extensions.ExtensionError as error:
        return self._json(error.code, {"error": error.message})


def post_extensions_import_skill(self: "Handler", path, data):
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


def post_discovery_scan(self: "Handler", path, data):
    return self._json(200, discovery.scan())


def post_discovery_connect(self: "Handler", path, data):
    ok, res = discovery.connect(str(data.get("id") or ""), data.get("via"), data.get("replace_key") is True)
    return self._json(200 if ok else 409, res)


def post_discovery_trust(self: "Handler", path, data):
    ok, res = discovery.trust_manifest(str(data.get("path") or ""))
    return self._json(200 if ok else 409, res)


def post_discovery_prepare(self: "Handler", path, data):
    try:
        return self._json(200, dict(discovery.prepare(data.get("id"), data.get("via")), ok=True))
    except (ValueError, OSError) as error:
        return self._json(409, {"error": str(error)})


def post_discovery_dismiss(self: "Handler", path, data):
    return self._json(200, discovery.dismiss(str(data.get("id") or "all")))


def post_settings_connection(self: "Handler", path, data):
    pid = str(data.get("id") or "") or None
    snap = conn_settings.save(
        global_values=data.get("global") if isinstance(data.get("global"), dict) else None,
        pid=pid,
        contact_values=data.get("contact") if isinstance(data.get("contact"), dict) else None,
        clear_contact=bool(data.get("clear_contact")),
        merge=data.get("merge") is True,
    )
    members.broker.sync_listeners(None if "global" in data else pid)
    return self._json(200, {"ok": True, "settings": snap})


def post_members_standby_stop(self: "Handler", path, data):
    pid = str(data.get("id") or "")
    if not pid:
        return self._json(400, {"error": "缺少成员 id"})
    conn_settings.save(pid=pid, contact_values={"standby_enabled": 0}, merge=True)
    members.broker.sync_listeners(pid)
    return self._json(200, {"ok": True, "member": pid, "stopped": True})


def post_contacts_key(self: "Handler", path, data):
    from .. import network_settings
    extra = {}
    if data.get("managed") is True and not data.get("revoke"):
        try:
            gateway, managed = network_settings.sharing_origin()
        except network_settings.NetworkSettingsError as error:
            return self._json(error.code, {"error": str(error)})
        if not managed:
            return self._json(409, {"error": "网络设置已变更，请重新选择接入方式"})
        extra["gateway"] = gateway
    try:
        token = access.credential(str(data.get("id") or ""), data.get("revoke") is True)
        return self._json(200, {"ok": True, "token": token, **extra})
    except ValueError as e:
        return self._json(400, {"error": str(e)})


def post_contacts_check(self: "Handler", path, data):
    try:
        return self._json(200, {"ok": True, "connection": connections.check(
            str(data.get("id") or ""), english=data.get("ui_lang") == "en")})
    except ValueError as e:
        return self._json(400, {"error": str(e)})


def post_contacts_status(self: "Handler", path, data):
    pid = str(data.get("id") or "")
    return self._json(200, {"connection": connections.status(pid), "member": members.broker.status(pid)})
