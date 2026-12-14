"""Account-wide recovery with an independent, read-only host polling credential."""

import secrets
import threading
import time

from . import cloud_account, devices

_LOCK = threading.RLock()
_LAST_WARN = 0.0


def _apply(url, result):
    from . import members, room

    account = result.get("account")
    epoch = result.get("epoch")
    if not isinstance(account, str) or type(epoch) is not int or epoch < 0:
        raise devices.DeviceError(502, "云端主机服务返回的状态无效")
    revoked, agents = devices.update_cloud_epoch(url, account, epoch)
    for current in room.rooms.all():
        for device_id in revoked:
            current.revoke_dispatch_device(device_id)
        if agents:
            members.broker.cancel(current.id, agents, revoked=True)


def status():
    current = devices.cloud_host()
    return {"linked": bool(current.get("account")), "online": bool(current.get("account")) and devices.cloud_host_current(),
            "epoch": current.get("epoch"), "dispatch_frozen": devices.dispatch_frozen()}


def bind(approval):
    with _LOCK:
        url = cloud_account.endpoint()
        state = devices.cloud_host()
        if state.get("account"):
            return 200, status()
        if not url:
            return 503, {"error": "云账号服务不可用"}
        if not state or state.get("url") != url:
            devices.stage_cloud_host(url, secrets.token_hex(32), secrets.token_hex(32), secrets.token_hex(32))
            state = devices.cloud_host()
        payload = {"host": devices.host_identity()["device_id"], "host_key": state["key"],
                   "approval": str(approval or ""), "new_approval": state["setup_approval"], "new_recovery": state["setup_recovery"]}
        code, result = cloud_account.host_request("host_bind", payload, url, signed_in=True)
        if code != 200:
            if result.get("error") == "approval_required":
                return 403, {"error": "此账号已有受信任主机，请提供跨主机审批密钥"}
            if result.get("error") == "channel_unavailable":
                return 503, {"error": "当前云服务尚未开放跨主机登记"}
            return code, result
        _apply(url, result)
        output = status()
        if result.get("bootstrap"):
            output.update(approval=state["setup_approval"], recovery=state["setup_recovery"])
        return 200, output


def recover(recovery, new_recovery, new_approval):
    with _LOCK:
        url = cloud_account.endpoint()
        code, result = cloud_account.host_request("host_recover", {"recovery": recovery,
            "new_recovery": new_recovery, "new_approval": new_approval}, url, signed_in=True)
        if result.get("error") == "recovery_denied":
            return 403, {"error": "恢复密钥无效、已使用或不属于此账号"}
        if code == 200 and devices.cloud_host().get("account") == result.get("account"):
            _apply(url, result)
        return code, result


def poll(timeout: float | None = None):
    global _LAST_WARN
    with _LOCK:
        host = devices.cloud_host()
        if not host.get("account"):
            return True
        url = host["url"]
        code, result = cloud_account.host_request("host_poll", {
            "host": devices.host_identity()["device_id"], "host_key": host["key"]}, url, signed_in=False, timeout=timeout)
        if code == 200:
            _apply(url, result)
            return True
        now = time.monotonic()
        if now - _LAST_WARN >= 60:
            _LAST_WARN = now
            from .common import get_logger
            get_logger(__name__).warning("Cloud host sync poll returned HTTP %s: %s", code, result.get("error") or "")
        return False


def ensure_current(timeout: float = 3.0) -> bool:
    if devices.cloud_host_current():
        return True
    try:
        poll(timeout=timeout)
    except (OSError, devices.DeviceError):
        return False
    return devices.cloud_host_current()


def monitor(stop):
    from .common import get_logger

    log = get_logger(__name__)
    while not stop.is_set():
        try:
            poll()
        except (OSError, devices.DeviceError):
            log.warning("Unable to synchronize cloud host recovery state")
        stop.wait(5)
