# -*- coding: utf-8 -*-
r"""执行通道：联系人调用 Harness 走的那条实际路径。

Channel 是稳定的执行路径身份。同一个联系人可以同时拥有多条通道
（比如 claude 的 CLI 直连和桌面接管）；会议里的执行端选择落到 channel id，
旧 cli/desktop/member/http endpoint 视图由 compat_endpoint() 派生，只做兼容。

    cli      本机 CLI 直连子进程（driver cli / claude / codex 在本地起进程）
    acp      ACP app-server，长驻 JSON-RPC
    desktop  桌面原生会话接管（验证过的待命 worker 续接同一条原生会话）
    member   远程成员连接端
    bridge   any-harness-bridge/1 本机 Harness 桥
    http     自建 HTTP 服务

注意 endpoint 一词在代码里有两个意思：联系人 spec 里的 endpoint 是服务地址（URL）；
execution 绑定里的 endpoint 是执行端兼容视图。这里管的是后者，与服务地址无关。
"""
import os
from . import registry

CLI = "cli"
ACP = "acp"
DESKTOP = "desktop"
MEMBER = "member"
BRIDGE = "bridge"
HTTP = "http"

ALL = (CLI, ACP, DESKTOP, MEMBER, BRIDGE, HTTP)

# 单通道 driver：通道身份由 driver 静态决定，绑定行里没有选择余地。
# claude / codex 以及支持桌面共享会话桥接的宿主（如 opencode）不在此列——
# 它们有 cli/acp 与 desktop 双通道，靠绑定行解析。
DRIVER_STATIC = {
    "cli": CLI,
    "acp": ACP,
    "http": HTTP,
    "bridge": BRIDGE,
    "external": MEMBER,
}

# 旧 endpoint 兼容视图：acp 以前被笼统算作 cli，bridge 以前被笼统算作 http。
COMPAT_ENDPOINT = {
    CLI: "cli",
    ACP: "cli",
    DESKTOP: "desktop",
    MEMBER: "member",
    BRIDGE: "http",
    HTTP: "http",
}

# 执行发生在宿主机直接控制之外的通道：文件护栏、git 快照、后台任务剥离都不适用。
REMOTE = frozenset({DESKTOP, MEMBER})

# 通道在界面上的称呼。
LABELS = {
    CLI: "CLI 直连",
    ACP: "ACP 应用服务",
    DESKTOP: "桌面",
    MEMBER: "外部成员",
    BRIDGE: "Harness 桥接",
    HTTP: "HTTP 服务",
}

DESKTOP_BRIDGE_ADAPTERS = frozenset({"claude-mod", "opencode-shared", "desktop-bridge"})


def _spec(pid):
    return registry.get(pid) or {}


def _is_opencode_spec(pid, spec):
    if str(pid or "").lower() == "opencode":
        return True
    if str(spec.get("desktop_bridge") or "").lower() == "opencode":
        return True
    if (spec.get("desktop") or {}).get("adapter") == "opencode-shared":
        return True
    if (spec.get("driver") or "") in ("cli", "acp"):
        for item in spec.get("bin") or ():
            stem = os.path.splitext(os.path.basename(str(item)))[0].lower()
            if stem == "opencode":
                return True
    return False


def desktop_capable(pid, spec=None):
    """Whether this contact can own a verified desktop native-session channel."""
    spec = spec if spec is not None else _spec(pid)
    if not spec or spec.get("kind") == "user":
        return False
    driver = spec.get("driver") or ""
    if driver in ("claude", "codex"):
        return True
    if _is_opencode_spec(pid, spec):
        return True
    if spec.get("desktop_bridge") or ((spec.get("desktop") or {}).get("adapter") in DESKTOP_BRIDGE_ADAPTERS):
        return driver in ("cli", "acp")
    return False


def _base_local_channel(spec):
    return ACP if (spec.get("driver") or "") == "acp" else CLI


def catalog(pid):
    """联系人可用的执行通道 id 列表。人工联系人没有执行通道。

    claude / codex / opencode（及声明桌面桥接的宿主）有本地（cli/acp）与 desktop 两条：
    desktop 是潜在通道，激活要走 execution 的验证接管流程；这里只描述能力，不代表已就绪。
    """
    spec = _spec(pid)
    if spec.get("kind") == "user":
        return []
    driver = spec.get("driver") or ""
    if desktop_capable(pid, spec):
        return [_base_local_channel(spec), DESKTOP]
    fixed = DRIVER_STATIC.get(driver)
    return [fixed] if fixed else []


def static(pid):
    """单通道 driver 的固定通道 id；多通道（claude/codex/opencode）或未知联系人返回 ""。"""
    spec = _spec(pid)
    if spec.get("kind") == "user":
        return ""
    if desktop_capable(pid, spec):
        return ""
    return DRIVER_STATIC.get(spec.get("driver") or "", "")


def resolve(pid, endpoint):
    """由绑定行里存的执行端值解析 channel id。

    单通道 driver 永远解析到它的固定通道——绑定行对这些联系人没有选择权。
    多通道宿主按行的 endpoint 值在本地通道（cli/acp）与 desktop 之间取。
    """
    fixed = static(pid)
    if fixed:
        return fixed
    if endpoint == DESKTOP:
        return DESKTOP
    return _base_local_channel(_spec(pid))


def compat_endpoint(channel):
    """channel id 的旧 endpoint 兼容视图。"""
    return COMPAT_ENDPOINT.get(channel, channel)


def remote(channel):
    """执行是否发生在宿主机直接控制之外（设备/文件护栏不适用）。"""
    return channel in REMOTE


def native_shared(pid, channel):
    """这条通道是否续接联系人 Harness 的同一条原生会话。"""
    spec = _spec(pid)
    return bool(desktop_capable(pid, spec) and channel in (CLI, ACP, DESKTOP))


def model_write_blocked(channel):
    """这条通道是否没有模型/effort 写入接口（桌面原生会话只能读不能写）。"""
    return channel == DESKTOP


def label(channel):
    return LABELS.get(channel, channel)
