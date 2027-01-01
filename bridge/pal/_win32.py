"""Windows implementation for the AnY Platform Abstraction Layer."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypedDict, cast

from ._shared import common_dot_dirs, find_command_with_dirs, is_writable_dir_target

logger = logging.getLogger(__name__)

CODEX_SANDBOX_OVERRIDE = 'windows.sandbox="unelevated"'
SHORTCUT_CACHE_MAX = 128


class _AppNamesCache(TypedDict):
    at: float
    names: frozenset[str]


_APP_NAMES: _AppNamesCache = {"at": 0.0, "names": frozenset()}
_APP_LOCK = threading.Lock()
_shortcut_targets: dict[tuple[str, int, int], str] = {}
_shortcut_targets_lock = threading.Lock()


def subprocess_kwargs() -> dict[str, Any]:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def _read_npm_prefix_dirs(home: str) -> list[str]:
    """Discover custom npm global prefix directories (e.g. D:\\npm\\global) from env or .npmrc."""
    candidates: list[str] = []
    for env_key in ("NPM_CONFIG_PREFIX", "npm_config_prefix"):
        val = (os.environ.get(env_key) or "").strip().strip("\"'")
        if val:
            candidates.append(val)
    npmrc_files = [
        os.path.join(home, ".npmrc"),
        os.path.join(os.environ.get("APPDATA", ""), "npm", "etc", "npmrc"),
    ]
    for cfg in npmrc_files:
        if not cfg or not os.path.isfile(cfg):
            continue
        try:
            with open(cfg, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    stripped = line.strip()
                    if not stripped or stripped.startswith(("#", ";")):
                        continue
                    match = re.match(r"^prefix\s*=\s*(.+)$", stripped, re.IGNORECASE)
                    if match:
                        val = match.group(1).strip().strip("\"'")
                        if val:
                            candidates.append(os.path.expandvars(os.path.expanduser(val)))
        except OSError:
            continue
    seen: set[str] = set()
    out: list[str] = []
    for path in candidates:
        norm = os.path.normcase(os.path.normpath(path))
        if norm not in seen and os.path.isdir(path):
            seen.add(norm)
            out.append(path)
    return out


def _registry() -> Any:
    if sys.platform == "win32":
        import winreg
        return winreg
    raise ImportError("Windows registry is unavailable")


_CMD_DIRS_LOCK = threading.Lock()
_CMD_DIRS_CACHE: dict[tuple[str, str, str], tuple[float, list[str]]] = {}
_CMD_DIRS_TTL = 30.0


def platform_command_dirs(home: str) -> list[str]:
    cache_key = (home, os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", ""))
    now = time.monotonic()
    with _CMD_DIRS_LOCK:
        hit = _CMD_DIRS_CACHE.get(cache_key)
        if hit is not None and now - hit[0] < _CMD_DIRS_TTL:
            return list(hit[1])
    paths = common_dot_dirs(home)
    try:
        winreg = _registry()

        for root, key in (
            (winreg.HKEY_CURRENT_USER, r"Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(root, key) as handle:
                    paths.append(os.path.expandvars(winreg.QueryValueEx(handle, "Path")[0]))
            except OSError:
                # Expected when user Environment or Path value does not exist.
                continue
    except ImportError:
        # Expected: winreg is unavailable on non-Windows Python.
        pass
    local_app = os.environ.get("LOCALAPPDATA", "")
    paths.extend([
        *_read_npm_prefix_dirs(home),
        os.path.join(home, ".grok", "bin"),
        os.path.join(home, "scoop", "shims"),
        os.path.join(home, ".qoder", "bin", "qodercli"),
        os.path.join(home, ".qoder-cn", "bin", "qoderclicn"),
        os.path.join(home, ".qoder-cn", "bin"),
        os.path.join(os.environ.get("APPDATA", ""), "npm"),
        os.path.join(local_app, "pnpm"),
        os.path.join(local_app, "Microsoft", "WinGet", "Links"),
        os.path.join(local_app, "cursor-agent"),
        os.path.join(local_app, "codebuddy", "bin"),
    ])
    with _CMD_DIRS_LOCK:
        if len(_CMD_DIRS_CACHE) >= 16:
            _CMD_DIRS_CACHE.clear()
        _CMD_DIRS_CACHE[cache_key] = (now, list(paths))
    return paths


def find_command_path(name: str, extra_paths: Sequence[str] | None = None) -> str | None:
    return find_command_with_dirs(name, platform_command_dirs, extra_paths)


def tailscale_command_path(
    which: Callable[[str], str | None] = shutil.which,
    isfile: Callable[[str], bool] = os.path.isfile,
    *,
    windows: bool | None = None,
) -> str | None:
    exe = which("tailscale")
    if exe:
        return exe
    if windows is False:
        return None
    candidate = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
    return candidate if isfile(candidate) else None


def installed_app_names(ttl: float = 30.0) -> frozenset[str]:
    now = time.time()
    with _APP_LOCK:
        if _APP_NAMES["names"] and now - float(_APP_NAMES["at"]) < ttl:
            return _APP_NAMES["names"]
    names: set[str] = set()
    try:
        winreg = _registry()

        roots = (
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        )
        for root, sub in roots:
            try:
                with winreg.OpenKey(root, sub) as key:
                    for idx in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, idx)) as child:
                                val, _ = winreg.QueryValueEx(child, "DisplayName")
                                if isinstance(val, str) and val.strip():
                                    names.add(val.strip().lower())
                        except OSError:
                            # Expected when an uninstall key lacks DisplayName.
                            continue
            except OSError:
                # Expected when registry hive or WOW6432Node subkey is absent.
                continue
    except ImportError:
        # Expected: winreg is unavailable outside Windows.
        pass
    frozen = frozenset(names)
    with _APP_LOCK:
        _APP_NAMES["at"] = now
        _APP_NAMES["names"] = frozen
    return frozen


_NODE_SCRIPT_EXTS = (".js", ".cjs", ".mjs")
_CURSOR_VERSION_RE = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})(?:-(\d{2})-(\d{2})-(\d{2}))?-[a-f0-9]+$", re.IGNORECASE)
_SHIM_TARGET_RE = re.compile(r'"(?:%dp0%|%~dp0|%SCRIPT_DIR%)\\?([^"]+)"', re.IGNORECASE)


def _find_node_binary(shim_dir: str) -> str | None:
    node = os.path.join(shim_dir, "node.exe")
    return node if os.path.isfile(node) else shutil.which("node")


def _is_node_script(path: str) -> bool:
    if path.lower().endswith(_NODE_SCRIPT_EXTS):
        return True
    try:
        with open(path, "rb") as handle:
            first_line = handle.readline(128).decode("utf-8", errors="replace").lower()
    except OSError:
        return False
    return first_line.startswith("#!") and "node" in first_line


def _has_staged_cursor_update(versions_dir: str) -> bool:
    pending_dir = os.path.join(versions_dir, "pending-launchers")
    try:
        if os.path.isdir(pending_dir) and any(n.endswith(".pending") for n in os.listdir(pending_dir)):
            return True
        return any(n.endswith(".new") for n in os.listdir(versions_dir))
    except OSError:
        return False


def _unwrap_ps1_node_launcher(ps1_path: str) -> list[str] | None:
    """Resolve PowerShell wrappers like Cursor's cursor-agent.ps1 directly to [node.exe, index.js]."""
    base_dir = os.path.dirname(ps1_path)
    versions_dir = os.path.join(base_dir, "versions")
    if os.path.isdir(versions_dir) and _has_staged_cursor_update(versions_dir):
        return None
    direct_node = os.path.join(base_dir, "node.exe")
    direct_js = os.path.join(base_dir, "index.js")
    if os.path.isfile(direct_node) and os.path.isfile(direct_js):
        return [direct_node, direct_js]
    if not os.path.isdir(versions_dir):
        return None
    try:
        entries = os.listdir(versions_dir)
    except OSError:
        return None
    best_key: tuple[int, ...] = ()
    best_cmd: list[str] | None = None
    fallback_mtime = -1.0
    fallback_cmd: list[str] | None = None
    for entry in entries:
        candidate_dir = os.path.join(versions_dir, entry)
        if not os.path.isdir(candidate_dir):
            continue
        node_bin = os.path.join(candidate_dir, "node.exe")
        index_js = os.path.join(candidate_dir, "index.js")
        cmd: list[str] | None = None
        if os.path.isfile(node_bin) and os.path.isfile(index_js):
            cmd = [node_bin, index_js]
        else:
            for native_exe in ("cursor-agent.exe", "agent.exe"):
                native_path = os.path.join(candidate_dir, native_exe)
                if os.path.isfile(native_path):
                    cmd = [native_path]
                    break
        if not cmd:
            continue
        match = _CURSOR_VERSION_RE.match(entry)
        if match:
            ver_key = tuple(int(part or 0) for part in match.groups())
            if ver_key > best_key:
                best_key = ver_key
                best_cmd = cmd
        else:
            try:
                mt = os.path.getmtime(candidate_dir)
            except OSError:
                mt = 0.0
            if mt >= fallback_mtime:
                fallback_mtime = mt
                fallback_cmd = cmd
    return best_cmd or fallback_cmd


def _ps1_command(ps1_path: str) -> list[str]:
    pwsh = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
    return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path]


def _unwrap_batch_shim(shim_path: str) -> list[str]:
    try:
        with open(shim_path, encoding="utf-8", errors="replace") as handle:
            txt = handle.read()
    except OSError as error:
        logger.debug("resolve_command failed reading batch shim %s: %s", shim_path, error)
        return [shim_path]
    shim_dir = os.path.dirname(shim_path)
    for match in _SHIM_TARGET_RE.finditer(txt):
        target = os.path.normpath(os.path.join(shim_dir, match.group(1).replace("\\", os.sep)))
        if not os.path.isfile(target):
            continue
        lower = target.lower()
        if lower.endswith(".exe"):
            return [target]
        if lower.endswith(".ps1"):
            unwrapped = _unwrap_ps1_node_launcher(target)
            if unwrapped:
                return unwrapped
            continue
        if _is_node_script(target):
            node_bin = _find_node_binary(shim_dir)
            if node_bin:
                return [node_bin, target]
    return [shim_path]


def resolve_command(
    name: str,
    find_fn: Callable[[str], str | None] | None = None,
) -> list[str] | None:
    finder = find_command_path if find_fn is None else find_fn
    p = finder(name)
    if not p:
        return None
    lower = p.lower()
    if lower.endswith(".ps1"):
        return _unwrap_ps1_node_launcher(p) or _ps1_command(p)
    if lower.endswith((".cmd", ".bat")):
        return _unwrap_batch_shim(p)
    return [p]


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _win32_process_create_time(kernel32: Any, pid: int) -> int | None:
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        ctime = wintypes.FILETIME()
        etime = wintypes.FILETIME()
        ktime = wintypes.FILETIME()
        utime = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(ctime), ctypes.byref(etime), ctypes.byref(ktime), ctypes.byref(utime)
        ):
            return None
        return (int(ctime.dwHighDateTime) << 32) | int(ctime.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def _kernel32() -> Any:
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise OSError("kernel32 unavailable")
    api = loader("kernel32", use_last_error=True)
    handle, dword, boolean = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
    filetime = ctypes.POINTER(wintypes.FILETIME)
    entry = ctypes.POINTER(_PROCESSENTRY32W)
    for fn, args, result in (
        (api.OpenProcess, [dword, boolean, dword], handle),
        (api.CreateToolhelp32Snapshot, [dword, dword], handle),
        (api.Process32FirstW, [handle, entry], boolean),
        (api.Process32NextW, [handle, entry], boolean),
        (api.GetProcessTimes, [handle, filetime, filetime, filetime, filetime], boolean),
        (api.GetExitCodeProcess, [handle, ctypes.POINTER(dword)], boolean),
        (api.TerminateProcess, [handle, wintypes.UINT], boolean),
        (api.CloseHandle, [handle], boolean),
    ):
        fn.argtypes, fn.restype = args, result
    return api


def pid_alive(pid: int) -> bool:
    try:
        api = _kernel32()
        handle = api.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            return bool(api.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259)
        finally:
            api.CloseHandle(handle)
    except OSError:
        return False


def kill_pid_tree(pid: int) -> None:
    """Terminate a Windows process and all of its live descendants without spawning taskkill."""
    if not isinstance(pid, int) or pid <= 0:
        return
    try:
        kernel32 = _kernel32()
    except OSError as error:
        logger.debug("kill_pid_tree: kernel32 unavailable for pid=%s: %s", pid, error)
        return
    root_ctime = _win32_process_create_time(kernel32, pid)
    if root_ctime is None:
        return
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    children: dict[int, list[int]] = {}
    if snapshot != wintypes.HANDLE(-1).value:
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                children.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
                ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
    order: list[int] = [pid]
    queue: list[tuple[int, int]] = [(pid, root_ctime)]
    seen: set[int] = {pid}
    while queue:
        parent_pid, parent_ctime = queue.pop(0)
        for child_pid in children.get(parent_pid, ()):
            if child_pid in seen:
                continue
            child_ctime = _win32_process_create_time(kernel32, child_pid)
            if child_ctime is not None and child_ctime >= parent_ctime:
                seen.add(child_pid)
                order.append(child_pid)
                queue.append((child_pid, child_ctime))
    for target in reversed(order):
        handle = kernel32.OpenProcess(0x0001, False, target)  # PROCESS_TERMINATE
        if handle:
            try:
                kernel32.TerminateProcess(handle, 1)
            finally:
                kernel32.CloseHandle(handle)


def kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    if isinstance(proc, subprocess.Popen):
        kill_pid_tree(int(proc.pid))
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError as kill_error:
                logger.debug("proc.kill failed for pid=%s: %s", getattr(proc, "pid", None), kill_error)
        return
    try:
        result = subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            timeout=2,
            check=False,
            **subprocess_kwargs(),
        )
        if result.returncode == 0:
            return
        logger.debug("taskkill returned %s for pid=%s, falling back to proc.kill()", result.returncode, proc.pid)
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug("taskkill failed for pid=%s, falling back to proc.kill(): %s", getattr(proc, "pid", None), error)
    try:
        proc.kill()
    except OSError as kill_error:
        logger.debug("proc.kill fallback failed for pid=%s: %s", getattr(proc, "pid", None), kill_error)


def start_menu_dirs() -> list[str]:
    roots = [
        os.path.join(os.environ.get(key) or "", "Microsoft", "Windows", "Start Menu", "Programs")
        for key in ("APPDATA", "ProgramData")
    ]
    return [root for root in roots if root and os.path.isdir(root)]


def _parse_lnk_target(path: str) -> str:
    """Fast pure-Python MS-SHLLINK (.lnk) local target extractor (<1ms, avoids spawning powershell.exe)."""
    import struct

    try:
        with open(path, "rb") as handle:
            data = handle.read(65536)
    except OSError:
        return ""
    if len(data) < 0x4C:
        return ""
    header_size, clsid_low = struct.unpack_from("<I4s", data, 0)
    if header_size != 0x4C or data[4:20] != b"\x01\x14\x02\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46":
        return ""
    flags = struct.unpack_from("<I", data, 0x14)[0]
    has_id_list = bool(flags & 0x01)
    has_link_info = bool(flags & 0x02)
    pos = 0x4C
    if has_id_list:
        if pos + 2 > len(data):
            return ""
        id_list_size = struct.unpack_from("<H", data, pos)[0]
        pos += 2 + id_list_size
    if has_link_info and pos + 28 <= len(data):
        info_size, info_hdr_size, info_flags = struct.unpack_from("<III", data, pos)
        if info_size >= 28 and pos + info_size <= len(data) and (info_flags & 0x01):
            local_base_off = struct.unpack_from("<I", data, pos + 16)[0]
            common_suffix_off = struct.unpack_from("<I", data, pos + 24)[0]
            # Prefer Unicode offsets when LinkInfoHeaderSize >= 0x24
            if info_hdr_size >= 0x24 and pos + 36 <= len(data):
                u_base_off, u_suffix_off = struct.unpack_from("<II", data, pos + 28)
                if u_base_off and pos + u_base_off < pos + info_size:
                    raw_base = data[pos + u_base_off : pos + info_size]
                    end = raw_base.find(b"\x00\x00")
                    if end >= 0:
                        end += end % 2
                        base = raw_base[:end].decode("utf-16le", errors="ignore")
                        suffix = ""
                        if u_suffix_off and pos + u_suffix_off < pos + info_size:
                            raw_suf = data[pos + u_suffix_off : pos + info_size]
                            send = raw_suf.find(b"\x00\x00")
                            if send >= 0:
                                send += send % 2
                                suffix = raw_suf[:send].decode("utf-16le", errors="ignore")
                        candidate = (base + suffix).strip()
                        if candidate:
                            return candidate
            if local_base_off and pos + local_base_off < pos + info_size:
                raw_base = data[pos + local_base_off : pos + info_size]
                end = raw_base.find(b"\x00")
                if end > 0:
                    base = raw_base[:end].decode("mbcs", errors="ignore") if sys.platform == "win32" else raw_base[:end].decode("latin-1", errors="ignore")
                    suffix = ""
                    if common_suffix_off and pos + common_suffix_off < pos + info_size:
                        raw_suf = data[pos + common_suffix_off : pos + info_size]
                        send = raw_suf.find(b"\x00")
                        if send > 0:
                            suffix = raw_suf[:send].decode("mbcs", errors="ignore") if sys.platform == "win32" else raw_suf[:send].decode("latin-1", errors="ignore")
                    candidate = (base + suffix).strip()
                    if candidate:
                        return candidate
    return ""


def resolve_shortcut_target(path: str, modified_ns: int, size: int) -> str:
    key = (path, modified_ns, size)
    with _shortcut_targets_lock:
        if key in _shortcut_targets:
            return _shortcut_targets[key]
    fast = _parse_lnk_target(path)
    if fast:
        with _shortcut_targets_lock:
            if len(_shortcut_targets) >= SHORTCUT_CACHE_MAX:
                _shortcut_targets.clear()
            _shortcut_targets[key] = fast
        return fast
    quoted = path.replace("'", "''")
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('" + quoted + "'); "
        "[Console]::Out.Write($s.TargetPath)"
    )
    exe = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )
    try:
        result = subprocess.run(
            [exe, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=4,
            check=False,
            **subprocess_kwargs(),
        )
        target = result.stdout.decode("utf-8", "replace").strip() if result.returncode == 0 else ""
        if target:
            with _shortcut_targets_lock:
                if len(_shortcut_targets) >= SHORTCUT_CACHE_MAX:
                    _shortcut_targets.clear()
                _shortcut_targets[key] = target
        return target
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug("resolve_shortcut_target failed for %s: %s", path, error)
        return ""


def shell_join(argv: Sequence[str]) -> str:
    return "& " + " ".join("'" + str(value).replace("'", "''") + "'" for value in argv)


def cli_shell_command(executable: str, script: str) -> str:
    exe = executable.replace("\\", "/")
    scr = script.replace("\\", "/")
    return f'& "{exe}" "{scr}"'


def codex_platform_args() -> list[str]:
    return ["-c", CODEX_SANDBOX_OVERRIDE]


def socket_reuse_allowed() -> bool:
    return False


def apply_exclusive_socket(sock: socket.socket) -> None:
    option = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if option is not None:
        sock.setsockopt(socket.SOL_SOCKET, option, 1)


def is_msix_packaged(
    executable: str | None = None,
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Return True when running from a Microsoft Store / MSIX packaged installation."""
    plat = sys.platform if platform is None else platform
    if plat != "win32":
        return False
    env = os.environ if environ is None else environ
    if (env.get("ANY_DISTRIBUTION_CHANNEL") or "").strip().lower() == "microsoft_store":
        return True
    exe_str = str(sys.executable if executable is None else executable)
    if "\\windowsapps\\" in exe_str.replace("/", "\\").lower():
        return True
    try:
        core = Path(exe_str).resolve()
        if core.parent.name.lower() == "core" and core.parent.parent.name.lower() == "resources":
            meta_path = core.parent.parent / "distribution.json"
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and (
                    meta.get("format") == "msix" or meta.get("channel") == "microsoft_store"
                ):
                    return True
    except (OSError, ValueError):
        # Expected: distribution.json may be missing, unreadable, or invalid on non-Store builds.
        pass
    return False


def desktop_update_install_root(
    frozen: bool | None = None,
    executable: str | None = None,
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    """Install root passed to the update installer, or None when in-app install is unsupported."""
    plat = sys.platform if platform is None else platform
    is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    if plat != "win32" or not is_frozen:
        return None
    env = os.environ if environ is None else environ
    # Portable builds unpack to a temporary directory, so overwriting it never updates the real program.
    if env.get("PORTABLE_EXECUTABLE_DIR"):
        return None
    # Microsoft Store / MSIX builds are updated by the Store; never run an external .exe installer.
    if is_msix_packaged(executable=executable, platform=plat, environ=env):
        return None
    core = Path(sys.executable if executable is None else executable).resolve()
    if core.name.lower() != "anycore.exe":
        return None
    # Electron desktop: <root>/resources/core/AnYCore.exe with the shell at <root>/AnY.exe.
    if core.parent.name.lower() == "core" and core.parent.parent.name.lower() == "resources":
        root = core.parent.parent.parent
        if (root / "AnY.exe").is_file():
            return root
    # Classic desktop: core and shell side by side in the install root.
    if (core.parent / "AnY.exe").is_file():
        return core.parent
    return None


def can_install_desktop_update(
    frozen: bool | None = None,
    executable: str | None = None,
    *,
    platform: str | None = None,
) -> bool:
    return desktop_update_install_root(frozen=frozen, executable=executable, platform=platform) is not None


def bundle_install_root(
    frozen: bool | None = None,
    executable: str | None = None,
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
    log_dir: str | None = None,
) -> tuple[Path | None, str]:
    plat = sys.platform if platform is None else platform
    is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    if not is_frozen:
        return None, "source"
    env = os.environ if environ is None else environ
    if is_msix_packaged(executable=executable, platform=plat, environ=env):
        return None, "msix"
    if plat == "darwin":
        from ._posix import bundle_install_root as posix_bundle_root

        return posix_bundle_root(frozen=is_frozen, executable=executable, platform=plat, environ=env, log_dir=log_dir)
    if plat != "win32":
        return None, "unsupported"
    exe = Path(sys.executable if executable is None else executable).resolve()
    portable_dir = (env.get("PORTABLE_EXECUTABLE_DIR") or "").strip()
    is_electron_core = (
        exe.name.lower() == "anycore.exe"
        and not portable_dir
        and (
            (
                exe.parent.name.lower() == "core"
                and exe.parent.parent.name.lower() == "resources"
                and (exe.parent.parent.parent / "AnY.exe").is_file()
            )
            or (exe.parent / "AnY.exe").is_file()
        )
    )
    mode = "windows_electron" if is_electron_core else "portable"
    if log_dir:
        base_data = Path(log_dir).resolve()
    elif is_electron_core and exe.parent.name.lower() == "core" and exe.parent.parent.name.lower() == "resources":
        base_data = (exe.parent.parent.parent / "data").resolve()
    else:
        base_data = (exe.parent / "data").resolve()
    app_dir = base_data / "app"
    if not is_writable_dir_target(app_dir):
        return None, "readonly"
    return app_dir, mode


def launch_hidden_powershell(
    encoded_command: str,
    env: Mapping[str, str],
    popen: Callable[..., Any] = subprocess.Popen,
) -> subprocess.Popen[Any]:
    powershell = str(
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    return cast(
        subprocess.Popen[Any],
        popen(
            [powershell, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded_command],
            env=dict(env),
            close_fds=True,
            **subprocess_kwargs(),
        ),
    )


def prepend_member_gui_paths() -> None:
    return None
