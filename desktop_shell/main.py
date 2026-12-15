"""Orchestrate the optional native window around the AnY backend."""
import ctypes
import inspect
import os
import subprocess
import sys
import webbrowser

from . import backend

TITLE = "AnY"
BUSY_TEXT = "还有 AI 任务正在后台运行。关闭 AnY 窗口不会中断它们，重新打开后会自动接回结果。确定关闭吗？"
BUSY_UNKNOWN_TEXT = "暂时无法确认后台任务状态。正在后台运行的 AI 不会因关闭窗口而中断，重新打开后会自动同步。确定关闭吗？"


def base_url():
    return "http://127.0.0.1:%s" % os.environ.get("ROUNDTABLE_PORT", "8765")


def _message_box(text, flags):
    if sys.platform == "darwin":
        script = 'on run argv\n display dialog (item 1 of argv) with title "AnY" buttons {"取消", "确定"} default button "确定"\nend run' if flags & 0x04 else 'on run argv\n display alert "AnY" message (item 1 of argv)\nend run'
        result = subprocess.run(["/usr/bin/osascript", "-e", script, text], capture_output=True)
        return 6 if result.returncode == 0 else 2
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)


def show_error(text):
    try:
        _message_box(text, 0x10)
    except Exception:
        print(text, file=sys.stderr)


def show_confirm(text):
    try:
        return _message_box(text, 0x04 | 0x30 | 0x100) == 6
    except Exception:
        return False


def confirm_close(base, token, ask=None):
    state = backend.busy_state(base, token)
    if state == "idle":
        return True
    prompt = BUSY_TEXT if state == "busy" else BUSY_UNKNOWN_TEXT
    return (ask or show_confirm)(prompt)


def _system_dark():
    """Windows 应用主题是否为深色；页面的 prefers-color-scheme 跟随同一个设置。"""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        try:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        finally:
            winreg.CloseKey(key)
    except (ImportError, OSError):
        return False


def _colorref(hex_color):
    """'#1b1b1e' → COLORREF（DWM 要 BGR 字节序）。"""
    text = str(hex_color).lstrip("#")
    r, g, b = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    return ctypes.c_uint((b << 16) | (g << 8) | r)


def _window_hwnd():
    """找本进程里标题为主窗口的那个句柄；找不到返回 None。"""
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    found = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def collect(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            owner = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if title.value == TITLE and owner.value == pid:
                found.append(hwnd)
        return True

    user32.EnumWindows(collect, 0)
    return found[0] if found else None


def tint_title_bar(_window=None, dark=None):
    """Windows 11：标题栏 / 边框 / 标题文字染成与应用一致的深浅主题色。

    与当前暖白 / 暖灰界面配色保持一致；旧系统不支持这些属性时静默忽略。
    """
    if sys.platform != "win32":
        return
    try:
        hwnd = _window_hwnd()
        if not hwnd:
            return
        is_dark = _system_dark() if dark is None else bool(dark)
        dwm = ctypes.windll.dwmapi

        def paint(attribute, value):
            dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), 4)

        paint(20, ctypes.c_uint(1 if is_dark else 0))          # 深色标题按钮
        chrome = _colorref("#121110" if is_dark else "#f4f3f0")
        paint(35, chrome)                                      # 标题栏
        paint(36, _colorref("#f4f3f0" if is_dark else "#1c1b19"))  # 标题文字
        paint(34, chrome)                                      # 窗口边框
    except Exception:
        pass


class DesktopApi:
    """Native actions exposed only to the desktop window."""
    def __init__(self, webview):
        # pywebview recursively inspects public attributes when exposing its JS API.
        # Keep implementation objects private so it only discovers our method.
        self._webview = webview
        self._window = None

    def choose_workdir(self):
        if self._window is None:
            raise RuntimeError("桌面窗口尚未准备好")
        kinds = getattr(self._webview, "FileDialog", None)
        folder = kinds.FOLDER if kinds else self._webview.FOLDER_DIALOG
        result = self._window.create_file_dialog(folder, allow_multiple=False)
        return str(result[0]) if result else None

    def choose_agent_file(self):
        if self._window is None:
            raise RuntimeError("桌面窗口尚未准备好")
        kinds = getattr(self._webview, "FileDialog", None)
        dialog = kinds.OPEN if kinds else self._webview.OPEN_DIALOG
        result = self._window.create_file_dialog(dialog, allow_multiple=False)
        return str(result[0]) if result else None

    def set_theme(self, mode):
        tint_title_bar(self._window, dark=(str(mode or "").lower() == "dark"))
        return True


def open_window(url, on_closing, module=None):
    webview = module or __import__("webview")
    settings = getattr(webview, "settings", None)
    if isinstance(settings, dict) and "ALLOW_DOWNLOADS" in settings:
        settings["ALLOW_DOWNLOADS"] = True
    if isinstance(settings, dict) and "OPEN_EXTERNAL_LINKS_IN_BROWSER" in settings:
        settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    api = DesktopApi(webview)
    initial_bg = "#121110" if _system_dark() else "#f4f3f0"
    window = webview.create_window(
        TITLE, url, width=1280, height=860, min_size=(960, 640),
        js_api=api, background_color=initial_bg, text_select=True,
    )
    api._window = window
    window.events.closing += on_closing
    window.events.shown += tint_title_bar
    kwargs = {}
    try:
        parameters = inspect.signature(webview.start).parameters
        if "private_mode" in parameters:
            kwargs["private_mode"] = False
        if "open_external_links_in_browser" in parameters:
            kwargs["open_external_links_in_browser"] = True
    except (TypeError, ValueError):
        pass
    webview.start(**kwargs)


def main():
    start_port = int(os.environ.get("ROUNDTABLE_PORT", "8765") or "8765")
    core = backend.find_core()
    if core is None:
        detail = ("请重新构建或解压完整的 AnY.app。" if sys.platform == "darwin"
                  else "请确认应用包完整；Windows 版需要把 AnY.exe 和 AnYCore.exe 放在同一个文件夹里。")
        show_error("找不到 AnY 后台。" + detail)
        return 2
    base, state, info, chosen_port = base_url(), "foreign", None, start_port
    for offset in range(35):
        candidate_port = start_port + offset
        if candidate_port > 65535:
            break
        candidate_base = "http://127.0.0.1:%d" % candidate_port
        cand_state, cand_info = backend.probe(candidate_base)
        if cand_state in ("any", "free"):
            base, state, info, chosen_port = candidate_base, cand_state, cand_info, candidate_port
            break
    if state in ("foreign", "timeout"):
        show_error("端口 %s 及邻近端口均被其他程序占用，AnY 无法启动。" % start_port)
        return 2
    proc = None
    if state != "any":
        command, cwd = core
        try:
            proc = backend.spawn_core(command, cwd) if chosen_port == start_port else backend.spawn_core(command, cwd, port=chosen_port)
        except OSError as error:
            show_error("AnY 后台没有启动成功。\n%s" % error)
            return 2
        info = backend.wait_ready(base, proc)
        if info is None:
            backend.stop_process(proc)
            show_error("AnY 后台没有启动成功。日志：%s" % backend.log_path(cwd))
            return 2
    try:
        token = backend.fetch_token(base)
    except Exception:
        backend.stop_process(proc)
        show_error("已运行的 AnY 后台版本不兼容，请先退出旧版再打开桌面版。")
        return 2
    tab = backend.new_tab_id()
    heartbeat = backend.TabHeartbeat(base, token, tab)
    heartbeat.start()
    url = base + "/?owner_tab=" + tab

    def on_closing():
        if not confirm_close(base, token):
            return False
        heartbeat.stop()
        return True

    try:
        open_window(url + "&native_shell=1", on_closing)
    except Exception:
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if not opened:
            heartbeat.stop()
            show_error("没能打开桌面窗口，也没能打开浏览器。")
            return 2
        heartbeat.handoff_to_browser()
        show_error("没能打开桌面窗口。已改用浏览器打开 AnY。")
        return 0
    heartbeat.stop()
    return 0
