# -*- coding: utf-8 -*-
"""AI Bridge 会议室的启动入口（桌面快捷方式 open.pyw、start.bat、打出来的 AIBridge.exe 都跑它）。

    roundtable.py                 开会话室（默认）
    roundtable.py install [id]    把会议室接进别的工具（Antigravity / Cursor / Claude Code / Codex / Gemini CLI）
    roundtable.py join            把"别人怎么接进来"打出来（能直接贴的配置、能直接跑的命令）
    roundtable.py doctor [id]     验一个 agent 接没接上
    roundtable.py agents          列出读到的所有 agent

代码在 bridge 包里，见 README 的"代码结构"。"""
import os, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _attach_console():
    """GUI 程序从终端启动时接回父控制台，命令行子命令才有输出。"""
    try:
        import ctypes
        if not ctypes.windll.kernel32.AttachConsole(-1):
            return False
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        return True
    except (AttributeError, OSError):
        return False


def _reconfigure_stdio_utf8():
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        enc = str(getattr(stream, "encoding", "") or "").lower().replace("_", "-")
        try:
            is_tty = bool(stream.isatty())
        except Exception:
            is_tty = False
        try:
            if enc in ("utf-8", "utf8", "utf-8-sig", "cp65001"):
                stream.reconfigure(errors="replace")
            elif sys.platform != "win32" or not is_tty:
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (ValueError, OSError, LookupError):
            pass


def ensure_stdio():
    """没控制台时（双击打包好的应用）：先接父控制台，接不上就把输出写进 data/any.log。"""
    if os.environ.get("ROUNDTABLE_CORE_BOOT_LOG") != "1":
        if sys.stdout is not None and sys.stderr is not None:
            _reconfigure_stdio_utf8()
            return
        if _attach_console():
            return
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.environ.get("ROUNDTABLE_LOG_DIR") or os.path.join(base, "data")
    try:
        os.makedirs(log_dir, exist_ok=True)
        stream = open(os.path.join(log_dir, "any.log"), "a", encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stderr = stream


def _protect_boot_log():
    # Called after bundle activation so the packaged runtime always loads first.
    from bridge.common import diagnostic_text
    import threading
    stream = sys.stderr

    class BootLog:
        def write(self, value):
            stream.write(diagnostic_text(value))
            return len(value)

        def __getattr__(self, name):
            return getattr(stream, name)

    def report(exc_type, _exc, _tb):
        print("AnY 启动或后台服务异常（C106）", exc_type.__name__, file=sys.stderr)

    sys.stdout = sys.stderr = BootLog()
    sys.excepthook = report
    threading.excepthook = lambda args: report(args.exc_type, None, None)


_SUBCOMMANDS = frozenset(
    ("member", "member-ui", "hook-codex", "detached-job", "mcp-stdio", "install", "join", "doctor", "agents")
)


def _activate_frozen_bundle(*, track_pending: bool) -> None:
    """Activate verified hot-updated bundle before importing any bridge.* submodule."""
    if not getattr(sys, "frozen", False):
        return
    import bridge_boot

    base_abi, base_version = bridge_boot.read_base_runtime_info(
        True,
        meipass=getattr(sys, "_MEIPASS", None),
        root_dir=Path(__file__).resolve().parent,
    )
    bridge_boot.activate_bundle(
        True,
        sys.executable,
        base_abi,
        base_version=base_version or None,
        track_pending=track_pending,
    )


def main():
    ensure_stdio()
    args = sys.argv[1:]
    cmd = args[0].lower() if args else ""
    _activate_frozen_bundle(track_pending=cmd not in _SUBCOMMANDS)
    if cmd == "member":
        from bridge.member import main as member_main
        raise SystemExit(member_main(args[1:]))
    if cmd == "member-ui":
        from bridge.member_ui import main as member_ui
        raise SystemExit(member_ui())
    if cmd == "hook-codex":
        from bridge.hook_codex import main as hook
        return hook()
    if cmd == "detached-job":
        from bridge.detached_jobs import main as detached_main
        raise SystemExit(detached_main(args[1:]))
    if cmd == "mcp-stdio":
        from bridge.mcp_stdio import main as mcp_stdio_main
        raise SystemExit(mcp_stdio_main(args[1:]))
    if cmd in ("install", "join", "doctor", "agents"):
        from bridge import install, doctor, registry
        if cmd == "install":
            raise SystemExit(install.main(args[1:]))
        if cmd == "join":
            raise SystemExit(install.join(args[1:]))
        if cmd == "doctor":
            raise SystemExit(doctor.main(args[1:]))
        registry.load()
        for s in registry.all_specs():
            print("%-12s %-8s %s" % (s["id"], s["driver"], "启用" if s["enabled"] else "没启用"))
        raise SystemExit(0)
    trace_boot = os.environ.get("ROUNDTABLE_CORE_BOOT_LOG") == "1"
    if trace_boot or os.path.basename(str(getattr(sys.stderr, "name", ""))) == "any.log":
        _protect_boot_log()
    if trace_boot:
        print("正在加载 AnY 核心。", flush=True)
    try:
        from bridge.web import main as run
        if trace_boot:
            print("AnY 核心已加载，正在启动本机服务。", flush=True)
        run()
    except SystemExit as exc:
        if getattr(sys, "frozen", False) and exc.code not in (None, 0):
            import bridge_boot
            if not bridge_boot.is_boot_healthy():
                bridge_boot.rollback_active_bundle()
        raise
    except KeyboardInterrupt:
        raise
    except BaseException:
        if getattr(sys, "frozen", False):
            import bridge_boot
            if not bridge_boot.is_boot_healthy():
                bridge_boot.rollback_active_bundle()
        raise


if __name__ == "__main__":
    main()
