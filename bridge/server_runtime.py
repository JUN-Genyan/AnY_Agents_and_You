"""Reuse a matching backend; upgrade an idle backend from this installation only."""
import json
import os
import re
import sys
import time
import urllib.request

from .version import VERSION, API_REVISION


OWNER_META_NAME = ".any-core.owner.json"


def _owner_meta_path(log_dir=None):
    if log_dir is None:
        from .common import LOG_DIR
        log_dir = LOG_DIR
    return os.path.join(str(log_dir), OWNER_META_NAME)


def write_lock_owner(*, port: int | None = None, mode: str | None = None, log_dir=None) -> None:
    """Write advisory lock owner metadata alongside .any-core.lock (never inside the locked file)."""
    path = _owner_meta_path(log_dir)
    if mode is None:
        mode = "cli" if os.environ.get("ROUNDTABLE_CLI_MODE") == "1" else "desktop"
    payload = {
        "pid": os.getpid(),
        "port": int(port) if port is not None else None,
        "version": VERSION,
        "mode": mode,
        "started_at": int(time.time()),
    }
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass  # Expected: best-effort cleanup of temp metadata file.


def clear_lock_owner(log_dir=None, *, pid: int | None = None) -> None:
    """Remove advisory lock owner metadata if it belongs to this process (or pid)."""
    path = _owner_meta_path(log_dir)
    expected = os.getpid() if pid is None else pid
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and int(data.get("pid") or 0) not in (0, expected):
            return
    except (OSError, ValueError, TypeError):
        pass  # Expected: metadata may already be absent or unreadable.
    try:
        os.remove(path)
    except OSError:
        pass  # Expected: best-effort cleanup.


def read_lock_owner(log_dir=None) -> dict | None:
    """Return live owner metadata dict from .any-core.owner.json, or None if missing/stale."""
    from . import pal
    path = _owner_meta_path(log_dir)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        pid = int(data.get("pid") or 0)
    except (ValueError, TypeError):
        return None
    if pid <= 0 or not pal.pid_alive(pid):
        return None
    return data


def describe_lock_owner(log_dir=None) -> str:
    """Format a concise human-readable hint describing the live process holding the data dir lock."""
    owner = read_lock_owner(log_dir)
    if not owner:
        return ""
    parts = [f"PID {owner['pid']}"]
    if owner.get("port"):
        parts.append(f"端口 {owner['port']}")
    if owner.get("version"):
        parts.append(f"v{owner['version']}")
    mode = str(owner.get("mode") or "")
    if mode == "cli":
        parts.append("CLI 后台")
    elif mode == "desktop":
        parts.append("桌面端后台")
    return "（当前占用进程：" + "，".join(parts) + "）"


def lock_data_directory():
    """Hold one kernel lock per data directory until the returned handle closes."""
    from .common import LOG_DIR

    os.makedirs(LOG_DIR, exist_ok=True)
    lock = open(os.path.join(LOG_DIR, ".any-core.lock"), "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise
    return lock


def installation():
    from .common import HERE
    return os.path.realpath(sys.executable if getattr(sys, 'frozen', False) else HERE)


def reuse_or_stop(url):
    from .common import LOG_DIR
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path, token=None, body=None):
        headers = {"X-RT-Token": token} if token else {}
        req = urllib.request.Request(url.rstrip("/") + path, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
        with opener.open(req, timeout=3) as response:
            return response.read()
    try:
        info = json.loads(request("/api/server/info"))
        if info.get("app") != "AI Bridge":
            raise ValueError("another application")
        html = request("/").decode("utf-8")
        match = re.search(r'name="rt-token" content="([^"]+)"', html)
        if not match:
            raise ValueError("owner page unavailable")
        token = match.group(1)
        runtime = json.loads(request("/api/server/runtime", token))
        same_path = lambda a, b: os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
        if not same_path(runtime.get("data", ""), LOG_DIR):
            return "error", "端口上已有另一份 AnY。请先退出原来的程序，再打开这一份，以免混用会话数据。"
        if not same_path(runtime.get("install", ""), installation()):
            if info.get("api_revision") == API_REVISION:
                return "reuse", ""
            return "error", "端口上已有另一份 AnY，且接口版本不兼容。请先退出原来的程序再重试。"
        if info.get("version") == VERSION and info.get("api_revision") == API_REVISION:
            return "reuse", ""
        request("/api/server/stop", token, {})
        for _ in range(30):
            time.sleep(.1)
            try:
                request("/api/server/info")
            except OSError:
                return "stopped", ""
        return "error", "旧后台尚未退出，请稍后重新打开 AnY。"
    except Exception as e:
        if getattr(e, "code", None) == 409:
            return "error", "旧后台还有任务运行或排队。请等待任务结束，再重新打开 AnY 更新。"
        return "error", "端口上仍有旧后台或其他程序，当前版本无法启动。请先退出原来运行的 AnY（关闭网页不会退出后台），再重新打开。不要继续在旧网页里配置接入。"


def show_startup_error(message):
    print(message)
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("AnY 启动未完成", message, parent=root)
        root.destroy()
    except Exception as error:
        from .common import get_logger
        get_logger(__name__).debug("Tk startup dialog failed: %s", error)
