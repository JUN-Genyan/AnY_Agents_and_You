# -*- coding: utf-8 -*-
"""路径、上限、规矩文本、小工具。数据路径由当前 AppContext 提供。"""
from __future__ import annotations

import hashlib, ipaddress, json, logging, logging.handlers, os, re, socket, subprocess, sys, tempfile, threading, time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, Sequence, TextIO

from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field

from . import pal

HOST = "127.0.0.1"
PORT = int(os.environ.get("ROUNDTABLE_PORT", "8765"))


def resolve_here(
    *,
    frozen: bool | None = None,
    meipass: str | None = None,
    executable: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Resolve the active UI/preset root directory, honoring an activated frozen bundle."""
    is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    env = os.environ if environ is None else environ
    if is_frozen:
        active_bundle = (env.get("ANY_ACTIVE_BUNDLE_DIR") or "").strip()
        if active_bundle and os.path.isdir(active_bundle):
            return os.path.realpath(active_bundle)
        if meipass is not None:
            return meipass
        exe = sys.executable if executable is None else executable
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(exe)))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# 项目根（index.html、static 在这里）。用 PyInstaller 打成 exe 之后，这些文件默认解到 _MEIPASS 里，热更时指向激活目录
HERE = resolve_here()
if getattr(sys, "frozen", False):
    _APPDIR = os.path.dirname(os.path.abspath(sys.executable))      # 数据放 exe 旁边，别放进临时目录
else:
    _APPDIR = HERE


@dataclass
class AppContext:
    """One data root and its runtime services. Child workers inherit it explicitly."""

    log_dir: str = field(default_factory=lambda: os.environ.get("ROUNDTABLE_LOG_DIR") or os.path.join(_APPDIR, "data"))
    project: str = field(default_factory=lambda: os.path.normpath(os.environ.get("ROUNDTABLE_DEFAULT_DIR") or os.path.expanduser("~")))
    participants: list[str] = field(default_factory=lambda: ["claude", "codex"], init=False)
    keys: dict[str, tuple[str, str]] = field(default_factory=dict, init=False, repr=False)
    _services: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    def service(self, name: str, factory: Callable[[], Any]) -> Any:
        with self._lock:
            if name not in self._services:
                self._services[name] = factory()
            return self._services[name]


_context: ContextVar[AppContext | None] = ContextVar("any_context", default=None)
_default_context = AppContext()


def app_context() -> AppContext:
    return _context.get() or _default_context


@contextmanager
def use_context(context: AppContext, *, ensure_registry: bool = True) -> Iterator[AppContext]:
    token = _context.set(context)
    try:
        if ensure_registry:
            from . import registry
            registry.ensure()
        yield context
    finally:
        _context.reset(token)


# Only HTTP pool threads have a wait budget. Detached jobs must not inherit it.
poll_worker = threading.local()


@contextmanager
def poll_window(seconds: int) -> Iterator[int]:
    """When all long-poll slots are busy, still check for ready results once."""
    slots = getattr(poll_worker, "slots", None)
    if slots is None or not seconds:
        yield seconds
    elif not slots.acquire(blocking=False):
        yield 0
    else:
        try:
            yield seconds
        finally:
            slots.release()


class ContextService:
    """Resolve shared services at call time, including legacy from-imports."""

    def __init__(self, factory: Callable[[], Any]) -> None:
        self._factory = factory

    def __getattr__(self, name: str) -> Any:
        factory = self._factory
        return getattr(app_context().service(factory.__name__, factory), name)


def context_thread(*, target: Callable[..., Any], args: tuple = (), **kwargs: Any) -> threading.Thread:
    return threading.Thread(target=copy_context().run, args=(target, *args), **kwargs)


def __getattr__(name: str) -> Any:
    if name in ("AIS", "EXTERNAL_SPEAKERS"):
        return app_context().participants
    return legacy_path(name)


def legacy_path(name: str) -> str:
    # Legacy module attributes remain strings for os.environ, JSON and subprocess.
    if name not in ("LOG_DIR", "PROJECT", "ATT_BASE", "MEET_DIR", "TRASH_DIR", "LAST_FILE"):
        raise AttributeError(name)
    ctx = app_context()
    root: str = globals().get("LOG_DIR", ctx.log_dir)
    project: str = globals().get("PROJECT", ctx.project)
    if name == "LOG_DIR":
        return root
    if name == "PROJECT":
        return project
    if name == "ATT_BASE":
        # Keep existing relative attachment paths readable, even across drives.
        return project if os.path.normcase(os.path.abspath(root)).startswith(os.path.normcase(os.path.abspath(project)) + os.sep) else root
    return os.path.join(root, {"MEET_DIR": "meetings", "TRASH_DIR": "trash", "LAST_FILE": "current.txt"}[name])


LOG_FILENAME = "bridge.log"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 3
_LOG_LOCK = threading.RLock()
_LOG_CONFIGURED = False


_DIAGNOSTIC_URL = re.compile(r"(?i)\b(?:https?|wss?)://[^\s<>\"']+")
_DIAGNOSTIC_SECRET = re.compile(
    r"(?i)\b(?:bearer\s+|(?:[\w-]*(?:token|secret|authorization|cookie|password|approval_key|device_key)"
    r"|invite|pairing|code|key|ticket|rt_owner)[\"']?\s*[:=]\s*[\"']?(?:bearer\s+)?)[^\s,\"';]+"
    r"|\b(?:dev|code|inv|dinv|worker|wst|ws|ashare|agent|guest|rt)_[a-z0-9._-]{12,}"
    r"|\b[a-f0-9]{48,}\b"
)
_DIAGNOSTIC_ENDPOINT = re.compile(
    r"(?i)(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?"
    r"|(?<![\w.])(?:[a-z0-9-]+\.){2,}[a-z]{2,63}(?::\d+)?"
    r"|/(?:api|cloud/oauth|v1)/[^\s\"']*"
)


def redact_credentials(text: str) -> str:
    """For exported preferences. Preserve user addresses, never credential values."""
    return _DIAGNOSTIC_SECRET.sub("[redacted]", text)


def diagnostic_text(text: str) -> str:
    """Keep operator diagnostics free of endpoints, query strings and secrets."""
    value = _DIAGNOSTIC_URL.sub("[address]", str(text))
    value = _DIAGNOSTIC_ENDPOINT.sub("[endpoint]", value)
    return redact_credentials(value)


class _DiagnosticFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Format a copy to avoid caching exception text in other handlers.
        safe = logging.makeLogRecord(record.__dict__)
        safe.msg, safe.args = diagnostic_text(record.getMessage()), ()
        if safe.exc_info and safe.exc_info[0] is not None:
            safe.msg += " (" + safe.exc_info[0].__name__ + ")"
        safe.exc_info = safe.exc_text = safe.stack_info = None
        return super().format(safe)


def reset_logging() -> None:
    """Close and detach handlers on the shared bridge logger (for tests and log rotation reset)."""
    global _LOG_CONFIGURED
    with _LOG_LOCK:
        logger = logging.getLogger("bridge")
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            try:
                handler.close()
            except OSError:
                # Expected: underlying stream may already be closed.
                pass
        _LOG_CONFIGURED = False


def setup_logging(
    log_dir: str | None = None,
    *,
    level: int = logging.INFO,
    max_bytes: int = LOG_MAX_BYTES,
    backup_count: int = LOG_BACKUP_COUNT,
    force: bool = False,
) -> logging.Logger:
    """Configure rotating structured logging to <log_dir>/bridge.log without colliding with any.log."""
    global _LOG_CONFIGURED
    with _LOG_LOCK:
        logger = logging.getLogger("bridge")
        if _LOG_CONFIGURED and not force:
            return logger
        if force:
            reset_logging()
        logger.setLevel(level)
        logger.propagate = False
        target_dir = legacy_path("LOG_DIR") if log_dir is None else log_dir
        try:
            os.makedirs(target_dir, exist_ok=True)
            handler: logging.Handler = logging.handlers.RotatingFileHandler(
                os.path.join(target_dir, LOG_FILENAME),
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
                delay=True,
            )
            handler.setFormatter(_DiagnosticFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            logger.addHandler(handler)
        except OSError:
            logger.addHandler(logging.NullHandler())
        _LOG_CONFIGURED = True
        return logger


def get_logger(name: str = "bridge") -> logging.Logger:
    """Return a module logger under the shared bridge hierarchy."""
    return logging.getLogger(name)


_logger = get_logger("bridge.common")
# 默认工作文件夹：老会议没记工作文件夹时用它，新会议弹窗没东西可带时也用它
def default_workspace_dir() -> str:
    """Return a dedicated default workspace directory instead of exposing the entire home folder."""
    explicit = (os.environ.get("ROUNDTABLE_DEFAULT_DIR") or "").strip()
    if explicit:
        return os.path.normpath(os.path.expanduser(explicit))
    home = os.path.normpath(os.path.expanduser("~"))
    project = legacy_path("PROJECT")
    if os.path.normcase(os.path.abspath(project)) != os.path.normcase(os.path.abspath(home)):
        return project
    target = os.path.normpath(os.path.join(home, "AnY-Workspace"))
    try:
        os.makedirs(target, exist_ok=True)
    except OSError:
        return project
    return target


MAX_BODY = 64 * 1024
MAX_UPLOAD = 25 * 1024 * 1024
MAX_ANN = 16 * 1024
MAX_ATTACH = 10
MAX_IMAGES = 5
TIMEOUT = 600          # 会议室自己跑的小命令（压缩之类）
# AI 一轮：多久没有任何输出就停（真卡死），加一个总上限。2026-10-15 claude 本机出图等了 30 分钟被总时长掐掉，所以改成按"没动静"算。
IDLE_LIMIT = {"discuss": 600, "work": 1200}
TOTAL_LIMIT = {"discuss": 1800, "work": 7200}
MODES = ("discuss", "work")
SID_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z\-]{7,63}$")   # 会话 id 只能是这种字符，防止拼路径拼出别的地方
ROOM_RE = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,120}$")   # 会议目录名（会议号）

# ===== 规矩（前言）=====
PREAMBLE_BASE = (
    "这是一个会议室，参与者是用户、{names}，工作目录是 {wd}。回答简短直接，用大白话。\n"
    "会议记录里署名 {ids} 的话，有些是在会议室外（用户桌面或终端里）的同名 AI 说的，你没说过的就当是它说的，接着讨论即可；"
    "只有署名“你”的才是用户本人。\n"
    "说话必须 @ 对象：对用户说就写 @用户，对别的 AI 说就写它的名字（{at}）。"
    "只在真需要对方接话或行动时才 @；只是引用、附和或评价它之前说的话时，直接写名字、前面不要加 @（比如写「codex 刚才提到的方案」，而不是「@codex 刚才提到的方案」）：@名字 会把对方叫醒跑一整轮，消耗它的额度。\n"
    "@ 自己没有用。"
    "用户没 @ 任何人时，默认叫全部：{names}。"
    "用户发言时你和别人是同时回答的，看不到对方这一轮的回答；回完后如果发现对方说的跟你冲突或需要补充，再 @ 它。\n"
    "默认先简单聊天：短答，不主动查文件、不调工具；用户要深入、要核对或要干活时再查。\n"
    "{session_note}\n"
    "这场会议有一个目标（用户写的，随时会改），以它为准安排你的事。"
    "同一时间可能还有别的会议室在跑，别的会议里的 AI 也可能在同一个文件夹里干活。\n"
    "附件给的是本机路径，用读文件工具（Read）去看，图片也可以直接读。"
)

MODE_DISCUSS = (
    "【当前是讨论模式】你只能看文件，不能改任何东西；要改的话让用户切到干活模式，或回各自的会话去做。"
    "讨论模式只接会议室自己的 bridge 工具，别的 MCP 工具不加载。"
    "（只读沙箱的 CLI 注意：命令行能用来读文件，但在只读沙箱里写不进任何东西。）"
)

MODE_WORK = (
    "【当前是干活模式】你有完整权限，跟用户平时在桌面版 / 终端里用你一样：能改文件、跑命令、联网、用 git、用技能，"
    "用户给这场会议勾选的 MCP 工具也加载了。规矩：\n"
    "1. 动手前先 @ 对方说清要改哪些文件，别和对方同时改同一个文件。\n"
    "2. 删文件、git commit / push / reset、装软件、动项目外的东西，这类撤不回的事先在会议里说清楚要做什么，用户没反对再做。\n"
    "3. 会议室按你自己的写文件操作（claude 的 Edit/Write，codex 的 apply_patch）记录每一步改了哪些文件，用户能一键撤回；"
    "用命令行写的文件不在记录里，撤不回，也躲过了文件护栏。能用编辑工具改的就别用命令写。\n"
    "4. 改完 @用户 简短汇报：改了什么、哪些文件。\n"
    "文件护栏：你用编辑工具第一次改某个文件时，会议室自动替你占住它，这一轮说完自动放开。"
    "别人（这场会议的另一个 AI，或别的会议室里的 AI）占着的文件你改不了，会被挡下并告诉你是谁在改："
    "被挡了就先做别的，或 @ 对方 / @用户 商量，绝不要换成命令行去写它。"
    "要连着几轮改同一批文件，先用 bridge 的 claim_files 占住（写清原因、大概多久），做完用 release_files 放开。"
)

BRIDGE_RULES = (
    "会议室给你接了一个 MCP 服务 bridge：room_info 看这场会议的目标、看板、谁占着哪些文件；"
    "post 在一轮中途往会议里发一句进度、或者发文件给用户看（不叫醒别人，跑很久的活用它报进度）；"
    "board 改看板；claim_files / release_files / list_claims 占文件（干活模式用）。"
    "bridge 不通时照下面的写法在回复里写，效果一样。"
)

BOARD_RULES = (
    "看板：会议室里有一块看板（公告 + 待办），用户和你们都能写。要写就在回复里单独起一行：\n"
    "【公告】内容 —— 贴一条公告；【待办】内容 —— 加一条待办；"
    "【完成】编号 —— 勾掉待办（几个编号用空格隔开）；【删】编号 —— 删掉一条。\n"
    "这几行会被会议室收走，不显示在聊天里，改动会以系统消息告诉大家。只记真要跟踪的事，别刷屏。"
)

SEND_RULES = (
    "发图片 / 文件：想把本机上的图片或文件直接给用户看，就在回复里单独起一行：【发送】文件路径"
    "（完整路径，或相对工作目录的路径；一行一个，一次最多 %d 个，单个 %d MB 内）。"
    "这行会被会议室收走，文件复制进会议附件、挂在你这条消息上，图片在页面上直接显示。"
    "没发成会有系统消息说明原因。别只写路径让用户自己去找。"
    "已经知道是哪个文件、只是发给用户时，直接写【发送】，不用先打开看（打开只是你自己看到，用户看不到，还白占上下文）；"
    "要靠看内容才能挑出来时照常看，但先用文件名和文件夹缩小范围，一次少看几张。"
    "说“出了一张图”“做好了”的时候，就用【发送】把它发出来，别只描述。\n"
    "出图：谁自带生图（比如 codex）就用它出概念图、氛围图——不占本机显卡，花的是用户账号的额度，生成的图会议室会自动发出来。"
    "本机显卡（ComfyUI 出图、渲染、训练这类重活）同一时间只能一个人用：动手前先 @ 对方说一声，对方在跑就等它跑完，别同时往上提交。\n"
    "跑很久的活：先说一句在干什么、大概要多久。会议室 %d 分钟（讨论模式 %d 分钟）收不到你任何动静就会把你停掉，"
    "等后台任务时隔一阵说一句进度，别一声不吭等太久；真要等很久就先结束这一轮，@用户 说清楚怎么接着看结果。"
    % (MAX_ATTACH, MAX_UPLOAD // (1024 * 1024), IDLE_LIMIT["work"] // 60, IDLE_LIMIT["discuss"] // 60)
)


MODE_SWITCH_NOTE = "用户会在会话中途切换讨论 / 干活模式：以每轮消息开头的【当前模式】或【AnY 模式与权限已更新】为准，它覆盖此前任何说明里的模式。"


def mode_text(mode: str) -> str:
    return ((MODE_WORK if mode == "work" else MODE_DISCUSS) + MODE_SWITCH_NOTE + "\n" + BRIDGE_RULES + "\n" + BOARD_RULES
            + "\n" + SEND_RULES)


def current_mode_line(mode: str) -> str:
    return ("【当前模式】干活模式：可以修改文件、执行命令。" if mode == "work"
            else "【当前模式】讨论模式：只读，不能修改文件或执行有副作用的命令。")


def mode_key(mode: str) -> str:
    """模式 + 规矩文本的指纹。规矩改了（比如干活模式放开），已有会话下一轮也会收到新版。"""
    return mode + ":" + hashlib.sha1(mode_text(mode).encode("utf-8")).hexdigest()[:8]


def display_name(pid: str) -> str:
    """给文字用的名字：claude（Claude Code）这样；别的 agent 用它配置里的 label。"""
    try:
        from . import registry
        s = registry.get(pid)
        label = s.get("label") if s else None
        if isinstance(label, str) and label and label.lower() != pid.lower():
            return "%s（%s）" % (pid, label)
    except Exception as error:
        _logger.debug("display_name lookup failed for %s: %s", pid, error)
    return pid


def preamble(mode: str, wd: str, ais: Sequence[str] | None = None, current: str | None = None) -> str:
    """给某个 AI 的开场说明。ais = 这场会议有谁（不传就用注册表里启用的全部）。"""
    ids = [a for a in (app_context().participants if ais is None else ais)]
    if not ids:
        ids = list(app_context().participants)
    names = "、".join(display_name(a) for a in ids)
    stateless: list[str] = []
    try:
        from . import registry
        stateless = [a for a in ([current] if current else ids) if (registry.get(a) or {}).get("context") == "full"]
    except Exception as error:
        _logger.debug("preamble registry lookup failed: %s", error)
    session_note = ("你每次都是重新接手，会议室会把到目前的整份会议记录递给你，之前的内容不在你的记忆里。"
                    if stateless else
                    "你在这场会议里有一个固定的会话：之后每次叫你，只会递给你自上次以来的新消息（格式 [发言人] 正文），"
                    "之前的内容你自己记得。")
    head = (PREAMBLE_BASE.replace("{wd}", wd).replace("{names}", names)
            .replace("{ids}", " / ".join(ids)).replace("{at}", " 或 ".join("@" + a for a in ids))
            .replace("{session_note}", session_note))
    return head + "\n" + mode_text(mode)


def timeout_for(mode: str, pid: str | None = None) -> tuple[int, int]:
    """返回 (多久没动静就停, 一轮总上限)，单位秒。总上限可在 AnY 的「连接与心跳」里按联系人设置。"""
    m = mode if mode in IDLE_LIMIT else "discuss"
    total = TOTAL_LIMIT[m]
    try:
        from . import conn_settings
        total = int(conn_settings.get("task_timeout_" + m, pid))
    except Exception as error:
        _logger.debug("timeout_for settings lookup failed for %s/%s: %s", m, pid, error)
    return min(IDLE_LIMIT[m], total), total


def timeout_text(ai: str, why: str, mode: str) -> str:
    idle, total = timeout_for(mode)
    if why == "idle":
        return "%s 超时了：%d 分钟没有任何动静，像是卡住了，已经停掉" % (ai, idle // 60)
    return "%s 超时了：这一轮超过 %d 分钟，已经停掉" % (ai, total // 60)


# ===== 局域网 =====
_RFC1918_NETS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)


def _lan_usable(ip: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    # 仅接受标准 RFC 1918 局域网段，自动排除公网、回环、链路本地、Tailscale (100.64/10)
    # 以及代理/TUN Fake-IP 虚拟网卡段 (198.18/15)。
    return any(addr in net for net in _RFC1918_NETS)


def pick_lan_ip(candidates: Iterable[str | None]) -> str | None:
    """按给出的顺序取第一个能用的私有 IPv4；公网、回环、链路本地、Tailscale、TUN 虚拟段都跳过。"""
    for ip in candidates:
        if ip and _lan_usable(ip):
            return ip
    return None


def lan_ipv4() -> str | None:
    """这台电脑在局域网里的 IPv4；没有就 None。绝不返回公网地址。"""
    # 先看默认路由，再回退探测常见私网段（代理/VPN 接管默认路由为 198.18/100.64 时仍能命中物理局域网网卡）
    for target in ("8.8.8.8", "192.168.1.1", "10.0.0.1", "172.16.0.1"):
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect((target, 80))   # 只看路由表选哪块网卡，不发包
                address = str(probe.getsockname()[0])
                if _lan_usable(address):
                    return address
            finally:
                probe.close()
        except OSError as error:
            _logger.debug("LAN UDP route probe (%s) failed: %s", target, error)
    try:
        candidates = [str(row[4][0]) for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError as error:
        _logger.debug("LAN getaddrinfo lookup failed: %s", error)
        return None
    return pick_lan_ip(candidates)


# ===== 小工具 =====
def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def write_json(path: str, obj: Any) -> None:
    with atomic_writer(path) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


@contextmanager
def atomic_writer(path: str) -> Iterator[TextIO]:
    # Windows readers / antivirus can briefly deny replacement. Use a unique
    # temporary file so concurrent writers do not share a .tmp file, and retry
    # only this transient error. The original JSON survives any failed write.
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yield f
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(.01 * (attempt + 1))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def safe_title(t: str | None) -> str:
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", t or "")
    t = re.sub(r"\s+", "_", t.strip()).strip("._")
    return t[:40] or "会议"


def ref_safe(name: str) -> str:
    n = re.sub(r"[^\w\-]", "_", name, flags=re.UNICODE)
    return n.strip("_.") or "m"


def is_archived(status: str | None) -> bool:
    return status in ("archived", "closed")   # 老数据的 closed 读作已归档


_mention_cache: dict[str, tuple[tuple[str, ...], re.Pattern[str]]] = {}


_FENCE_CODE_RE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n[\s\S]*?^[ \t]*\1[ \t]*$", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"(`+)([^\n]*?)\1")


def _strip_code_for_mentions(text: str) -> str:
    """移除 Markdown 代码块和行内反引号片段，避免技术文本中的 @ 误唤醒成员。"""
    cleaned = _FENCE_CODE_RE.sub(" ", text)
    return _INLINE_CODE_RE.sub(" ", cleaned)


def _mention_re(ids: Sequence[str]) -> re.Pattern[str]:
    """@ 后面能跟的名字：注册表里启用的 agent id + 用户。id 变了就重编一次。"""
    key = tuple(ids)
    hit = _mention_cache.get("re")
    if hit and hit[0] == key:
        return hit[1]
    names = [re.escape(x) for x in key] + ["用户", "user"]
    rx = re.compile(r"(?<![A-Za-z0-9._%+-])@(" + "|".join(names) + r")(?![A-Za-z0-9_]|[-/.][A-Za-z0-9_])", re.I)
    _mention_cache["re"] = (key, rx)
    return rx


def mentions(text: str, exclude: str | None = None) -> list[str]:
    """按出现顺序返回名字列表：注册表里的 agent id / 用户。"""
    seen: list[str] = []
    for mt in _mention_re(list(app_context().participants)).finditer(_strip_code_for_mentions(text)):
        n = mt.group(1).lower()
        if n == "user":
            n = "用户"
        if n != exclude and n not in seen:
            seen.append(n)
    return seen


IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".heif"}
AUD_EXT = {".m4a", ".mp3", ".wav", ".aac", ".ogg", ".oga", ".opus", ".caf", ".flac", ".weba"}


def kind_of(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    if ext in IMG_EXT:
        return "image"
    if ext in AUD_EXT:
        return "audio"
    return "file"


def norm(p: str) -> str:
    return os.path.normcase(os.path.realpath(p))


def in_dir(full: str, base: str) -> bool:
    full, base = norm(full), norm(base)
    try:
        return os.path.commonpath([full, base]) == base
    except ValueError:
        return False


def sanitize_name(name: str | None) -> str:
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if ord(c) >= 32 and c != "\x7f")
    name = re.sub(r"[^\w.\-() ]", "_", name, flags=re.UNICODE)
    name = name.replace("..", "_").strip(" .")
    root, ext = os.path.splitext(name or "file")
    return (root[:80] or "file") + ext[:12]


NO_WINDOW: dict[str, Any] = pal.subprocess_kwargs()


# ===== Tailscale =====
_TAILSCALE_NET = ipaddress.IPv4Network("100.64.0.0/10")


def _tailscale_ip(candidates: Iterable[str]) -> str | None:
    for ip in candidates:
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if addr in _TAILSCALE_NET:
            return str(addr)
    return None


def tailscale_ipv4() -> str | None:
    """这台电脑的 Tailscale IPv4；没装、没登录或命令失败都返回 None。"""
    import shutil
    exe = pal.tailscale_command_path(which=shutil.which, isfile=os.path.isfile, windows=(os.name == "nt"))
    if not exe:
        return None
    try:
        result = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=2, **NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    return _tailscale_ip((result.stdout or "").split())


def find_executable(name: str, extra_paths: Sequence[str] = ()) -> str | None:
    """Find a command using current paths, including newly installed Windows CLIs or explicit paths."""
    return pal.find_command_path(name, extra_paths)


def installed_app_names(ttl: float = 30.0) -> frozenset[str]:
    """Windows 卸载注册表里的软件名（小写）。

    安装路径五花八门时（比如 Cursor 装在 D:\\cursor），只按固定路径猜会漏；
    用系统应用列表兜底，扫描和「一键接插件」才不会一个说装了、一个说没装。
    """
    return pal.installed_app_names(ttl)


def app_installed(tokens: Iterable[str] | None, names: Iterable[str] | None = None) -> bool:
    """软件名里出现任意一个 token 就算装了（大小写不敏感）。"""
    toks = [str(t).strip().lower() for t in (tokens or ()) if str(t).strip()]
    if not toks:
        return False
    for name in installed_app_names() if names is None else names:
        name = name.lower()
        for tok in toks:
            if tok == "workbuddy" and re.search(r"workbuddy[ _-]*ai\b", name):
                continue
            if tok in name:
                return True
    return False


def resolve_cmd(name: str) -> list[str] | None:
    """命令的真身，返回参数列表的开头（找不到返回 None）。"""
    return pal.resolve_command(name, find_fn=find_executable)


def kill_tree(p: subprocess.Popen[Any]) -> None:
    pal.kill_process_tree(p)


def run_cmd(cmd: Sequence[str], prompt: str, cwd: str | None, timeout: float = TIMEOUT) -> subprocess.CompletedProcess[str]:
    """一次跑完的小命令（压缩之类）。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=cwd, env=env, timeout=timeout, **NO_WINDOW)


def run_stream(
    cmd: Sequence[str],
    prompt: str | None,
    on_line: Callable[[str], Any] | None = None,
    timeout: float | tuple[float, float] = (TIMEOUT, TIMEOUT),
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    reg: Callable[[subprocess.Popen[bytes]], Any] | None = None,
) -> tuple[int | None, str, str, str | None]:
    """边跑边逐行读 stdout（让 on_line 能在 AI 中途就拿到它的操作记录；超时/崩了也不丢）。
    timeout = (多久没输出就停, 总上限)。env = 额外的环境变量。reg(进程) 在起来后马上被调一次（"停"的时候要杀它）。
    返回 (退出码, stdout 全文, stderr 全文, 超时原因 None / "idle" / "total")。"""
    idle, total = timeout if isinstance(timeout, tuple) else (timeout, timeout)
    t0, last = time.time(), [time.time()]
    full_env = dict(os.environ, PYTHONIOENCODING="utf-8")
    full_env.update(env or {})
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=cwd, env=full_env, **pal.agent_process_kwargs())
    if reg:
        reg(p)
    lines: list[str] = []
    errs: list[bytes] = []

    def rd_out() -> None:
        if p.stdout is None:
            return
        with p.stdout:
            for raw in p.stdout:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                last[0] = time.time()
                lines.append(line)
                if on_line:
                    try:
                        on_line(line)
                    except Exception as error:
                        _logger.warning("run_stream on_line callback error: %s", error, exc_info=True)

    def rd_err() -> None:
        if p.stderr is not None:
            with p.stderr:
                errs.append(p.stderr.read())

    def wr_in() -> None:
        if p.stdin is None:
            return
        try:
            with p.stdin:
                if prompt:
                    p.stdin.write(prompt.encode("utf-8"))
        except (OSError, ValueError):
            # Expected: child process may close stdin before prompt finishes writing.
            pass

    ts = [context_thread(target=rd_out, daemon=True),
          context_thread(target=rd_err, daemon=True),
          context_thread(target=wr_in, daemon=True)]
    for t in ts:
        t.start()
    timed_out = None
    while p.poll() is None:
        now = time.time()
        if now - last[0] > idle:
            timed_out = "idle"
        elif now - t0 > total:
            timed_out = "total"
        if timed_out:
            break
        time.sleep(1)
    if timed_out:
        kill_tree(p)
        try:
            p.wait(timeout=15)
        except Exception as error:
            _logger.debug("Process wait after kill_tree failed: %s", error)
    for t in ts:
        t.join(10)
    return p.returncode, "\n".join(lines), b"".join(errs).decode("utf-8", "replace"), timed_out
