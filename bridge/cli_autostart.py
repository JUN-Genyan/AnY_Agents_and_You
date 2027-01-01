"""Start or reuse the local backend for the interactive CLI."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import time

from . import cli, pal
from .i18n import tr


def _path_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def data_directory():
    if override := (os.environ.get("ANY_CLI_INSTALL_DIR") or os.environ.get("COJAM_CLI_INSTALL_DIR")):
        return Path(override).expanduser() / "data"
    if sys.platform == "darwin":
        primary = Path.home() / "Library" / "Application Support" / "AnY"
        legacy = Path.home() / "Library" / "Application Support" / "Cojam"
        return primary if (_path_exists(primary) or not _path_exists(legacy)) else legacy
    if sys.platform == "win32":
        local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        msix_data = Path.home() / ".any" / "data"
        desktop_data = local_app / "Programs" / "AnY" / "data"
        repo_data = Path(__file__).resolve().parents[1] / "data"
        primary = local_app / "AnYCLI" / "data"
        legacy = local_app / "CojamCLI" / "data"
        # Prefer existing desktop data directory (MSIX or Inno Setup) when CLI has no separate store yet.
        if _path_exists(msix_data) and not _path_exists(primary):
            return msix_data
        if _path_exists(desktop_data) and not _path_exists(primary):
            return desktop_data
        if _path_exists(repo_data / "meetings") and not _path_exists(primary):
            return repo_data
        return primary if (_path_exists(primary) or not _path_exists(legacy)) else legacy
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    primary = xdg_data / "any-cli" / "data"
    legacy = xdg_data / "cojam-cli" / "data"
    return primary if (_path_exists(primary) or not _path_exists(legacy)) else legacy


PORT_SCAN_LIMIT = 35


def server_ready(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/api/server/info")
        response = conn.getresponse()
        info = json.loads(response.read(65536)) if response.status == 200 else {}
        return isinstance(info, dict) and info.get("app") == "AI Bridge"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _port_is_free(port):
    with socket.socket() as probe:
        if sys.platform == "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def discover_port(base_port, limit=PORT_SCAN_LIMIT):
    """Mirror desktop_electron/core.cjs port discovery: reuse running AnY or fall back to first free port."""
    for offset in range(max(1, limit)):
        candidate = base_port + offset
        if candidate > 65535:
            break
        if server_ready(candidate):
            return "ready", candidate
        if _port_is_free(candidate):
            return "free", candidate
    return "occupied", base_port


def ensure_backend(port):
    state, target_port = discover_port(port)
    if state == "ready":
        return target_port
    if state == "occupied":
        end_port = min(65535, port + PORT_SCAN_LIMIT - 1)
        raise cli.CliError(tr(
            f"无法使用端口 {port}-{end_port}。请释放端口后重试或设置 ROUNDTABLE_PORT。",
            f"Ports {port}-{end_port} are unavailable. Free a port and retry, or set ROUNDTABLE_PORT.",
        ))

    directory = Path(os.environ.get("ROUNDTABLE_LOG_DIR") or data_directory()).resolve()
    log = directory / "cli-server.log"
    env = dict(
        os.environ,
        ROUNDTABLE_LOG_DIR=str(directory),
        ROUNDTABLE_PORT=str(target_port),
        ROUNDTABLE_OWNER_LIFECYCLE="1",
        ROUNDTABLE_CLI_MODE="1",
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8:replace",
    )
    options = pal.subprocess_kwargs() if pal.IS_WINDOWS else {"start_new_session": True}
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as stream:
            child = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "bridge.cli", "--port", str(target_port), "serve"],
                                     cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                                     stdout=stream, stderr=stream, env=env, **options)
        ready = False
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                ready = server_ready(target_port)
                if ready:
                    Thread(target=child.wait, daemon=True).start()
                    return target_port
                if child.poll() is not None:
                    break
                time.sleep(0.2)
        finally:
            if not ready and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=3)
    except (OSError, subprocess.SubprocessError) as error:
        from .server_runtime import describe_lock_owner
        hint = describe_lock_owner(directory)
        raise cli.CliError(tr(
            f"无法启动 AnY 后台（{error}）{hint}。启动日志：{log}",
            f"Failed to start the AnY backend ({error}){hint}. Startup log: {log}",
        )) from error
    from .server_runtime import describe_lock_owner
    hint = describe_lock_owner(directory)
    raise cli.CliError(tr(
        f"无法启动 AnY 后台{hint}。启动日志：{log}",
        f"Failed to start the AnY backend{hint}. Startup log: {log}",
    ))


if __name__ == "__main__":
    # Existing website installations still use this module as their entry point.
    raise SystemExit(cli.main())
