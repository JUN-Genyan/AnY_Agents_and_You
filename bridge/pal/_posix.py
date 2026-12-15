"""POSIX (macOS / Linux) implementation for the AnY Platform Abstraction Layer."""
from __future__ import annotations

import logging
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ._shared import common_dot_dirs, find_command_with_dirs, is_writable_dir_target

logger = logging.getLogger(__name__)


def platform_command_dirs(home: str) -> list[str]:
    paths = common_dot_dirs(home)
    paths.append(os.path.join(home, ".npm-global", "bin"))
    if sys.platform == "darwin":
        paths.extend(["/opt/homebrew/bin", "/usr/local/bin"])
    return paths


def find_command_path(name: str, extra_paths: Sequence[str] | None = None) -> str | None:
    return find_command_with_dirs(name, platform_command_dirs, extra_paths)


def tailscale_command_path(
    which: Callable[[str], str | None] = shutil.which,
    isfile: Callable[[str], bool] = os.path.isfile,
    *,
    windows: bool | None = None,
) -> str | None:
    if windows:
        from ._win32 import tailscale_command_path as win_tailscale

        return win_tailscale(which=which, isfile=isfile, windows=True)
    cli = which("tailscale")
    app = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    if not cli and sys.platform == "darwin" and isfile(app):
        return app
    return cli


def subprocess_kwargs() -> dict[str, Any]:
    return {}


def installed_app_names(ttl: float = 30.0) -> frozenset[str]:
    del ttl
    return frozenset()


def resolve_command(
    name: str,
    find_fn: Callable[[str], str | None] | None = None,
) -> list[str] | None:
    finder = find_command_path if find_fn is None else find_fn
    path = finder(name)
    return [path] if path else None


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False


def kill_pid_tree(pid: int) -> None:
    if not isinstance(pid, int) or pid <= 0:
        return
    killpg = getattr(os, "killpg", None)
    sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
    if killpg is not None:
        try:
            killpg(pid, sigkill)
            return
        except OSError as error:
            logger.debug("kill_pid_tree: killpg failed for pid=%s: %s", pid, error)
    try:
        os.kill(pid, sigkill)
    except OSError as error:
        logger.debug("kill_pid_tree: kill failed for pid=%s: %s", pid, error)


def kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    if sys.platform != "win32" and isinstance(proc.pid, int) and proc.pid > 0:
        try:
            if os.getpgid(proc.pid) == proc.pid and proc.pid != os.getpgrp():
                os.killpg(proc.pid, signal.SIGKILL)
                return
        except OSError as error:
            logger.debug("Process group unavailable: %s", error)
    try:
        proc.kill()
    except OSError as error:
        logger.debug("kill_process_tree: proc.kill failed for pid=%s: %s", getattr(proc, "pid", None), error)


def start_menu_dirs() -> list[str]:
    return []


def resolve_shortcut_target(path: str, modified_ns: int, size: int) -> str:
    del path, modified_ns, size
    return ""


def shell_join(argv: Sequence[str]) -> str:
    return shlex.join([str(v) for v in argv])


def cli_shell_command(executable: str, script: str) -> str:
    return shlex.join([executable, script])


def codex_platform_args() -> list[str]:
    return []


def socket_reuse_allowed() -> bool:
    return True


def apply_exclusive_socket(sock: socket.socket) -> None:
    del sock


def is_msix_packaged(
    executable: str | None = None,
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    if platform == "win32":
        from ._win32 import is_msix_packaged as win_is_msix_packaged

        return win_is_msix_packaged(executable=executable, platform=platform, environ=environ)
    del executable, environ
    return False


def desktop_update_install_root(
    frozen: bool | None = None,
    executable: str | None = None,
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    if platform == "win32":
        from ._win32 import desktop_update_install_root as win_install_root

        return win_install_root(frozen=frozen, executable=executable, platform=platform, environ=environ)
    del frozen, executable, environ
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
    if plat == "win32":
        from ._win32 import bundle_install_root as win_bundle_root

        return win_bundle_root(frozen=is_frozen, executable=executable, platform=plat, environ=env, log_dir=log_dir)
    if plat != "darwin":
        return None, "unsupported"
    if log_dir:
        base_data = Path(log_dir).resolve()
    else:
        support = Path.home() / "Library" / "Application Support"
        mac_data = support / "AnY"
        legacy = support / "Cojam"
        base_data = legacy if (not mac_data.exists() and legacy.exists()) else mac_data
    app_dir = base_data / "app"
    if not is_writable_dir_target(app_dir):
        return None, "readonly"
    return app_dir, "macos_electron"


def launch_hidden_powershell(
    encoded_command: str,
    env: Mapping[str, str],
    popen: Callable[..., Any] = subprocess.Popen,
) -> subprocess.Popen[Any]:
    del encoded_command, env, popen
    raise OSError("Windows PowerShell updater is unavailable on POSIX")


def prepend_member_gui_paths() -> None:
    if sys.platform != "darwin":
        return
    paths = [
        str(Path.home() / ".local/bin"),
        str(Path.home() / ".npm-global/bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    os.environ["PATH"] = os.pathsep.join([p for p in paths if os.path.isdir(p)] + [os.environ.get("PATH", "")])
