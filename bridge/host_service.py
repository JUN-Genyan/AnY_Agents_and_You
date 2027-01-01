"""Headless persistent host daemon management (`any host status/start/stop/enable/disable`)."""
from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import cloud_account, common, network_settings, workspace_access
from .cli_autostart import server_ready

SYSTEMD_UNIT_NAME = "any-host.service"
LAUNCHD_LABEL = "io.any.host"


def _pid_file() -> Path:
    return Path(common.LOG_DIR) / "host-daemon.json"


def _read_daemon_meta() -> dict[str, Any]:
    try:
        raw = json.loads(_pid_file().read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_daemon_meta(meta: dict[str, Any]) -> None:
    path = _pid_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _remove_daemon_meta() -> None:
    try:
        _pid_file().unlink(missing_ok=True)
    except OSError:
        pass  # Expected: pid file may already be gone


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            return str(pid) in (res.stdout or "")
        except OSError:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pid_looks_like_any(pid: int) -> bool:
    """Verify the recorded PID belongs to an AnY python/frozen process before terminating."""
    if not _pid_alive(pid):
        return False
    if os.name == "nt":
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            low = (res.stdout or "").lower()
            return any(tok in low for tok in ("python", "any", "roundtable"))
        except OSError:
            return False
    proc_cmd = Path(f"/proc/{pid}/cmdline")
    if proc_cmd.exists():
        try:
            cmd = proc_cmd.read_bytes().decode("utf-8", errors="ignore").lower()
            return any(tok in cmd for tok in ("bridge.cli", "bridge/web", "any", "serve"))
        except OSError:
            return False
    try:
        res = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=3, check=False)
        low = (res.stdout or "").lower()
        return any(tok in low for tok in ("bridge.cli", "any", "serve", "python"))
    except OSError:
        return False


def _systemd_unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / SYSTEMD_UNIT_NAME


def _launchd_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"


def _serve_command(port: int) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--port", str(port), "serve"]
    return [sys.executable, "-X", "utf8", "-m", "bridge.cli", "--port", str(port), "serve"]


def host_status(port: int = 8765) -> dict[str, Any]:
    meta = _read_daemon_meta()
    pid = int(meta.get("pid") or 0)
    recorded_port = int(meta.get("port") or port)
    alive = bool(pid and _pid_alive(pid))
    ready = bool(server_ready(recorded_port))
    account = cloud_account.local_status()
    # This command runs in a separate process. Only the running core knows
    # whether its outbound connection is healthy.
    net = network_settings.snapshot(cloud_signed_in=bool(account.get("signed_in")))
    if ready:
        from .cli import CliError, LocalClient
        try:
            net = network_settings.public_network_status(LocalClient(recorded_port).call("/api/settings/network"))
        except CliError:
            ready = False
    if not ready and net.get("mode") == "cloud_relay":
        net["cloud_relay"] = network_settings.public_relay_status(
            {"state": "unavailable"}, enabled=True, signed_in=bool(account.get("signed_in")))

    policy = workspace_access.get_policy()
    system = platform.system().lower()
    autostart_enabled = False
    linger_hint = ""
    if system == "linux":
        autostart_enabled = _systemd_unit_path().is_file()
        user = os.environ.get("USER") or ""
        if user and not Path(f"/var/lib/systemd/linger/{user}").exists():
            linger_hint = f"如需在 SSH 退出登录后继续常驻，可运行：loginctl enable-linger {user}"
    elif system == "darwin":
        autostart_enabled = _launchd_plist_path().is_file()
    return {
        "ok": True,
        "running": alive or ready,
        "daemon_pid": pid if alive else None,
        "port": recorded_port,
        "ready": ready,
        "data_dir": str(Path(common.LOG_DIR).resolve()),
        "host_id": workspace_access.host_id(),
        "cloud_signed_in": bool(account.get("signed_in")),
        "cloud_account": account.get("label") or "",
        "sharing_mode": policy.get("sharing_mode", "local_only"),
        "allow_ai": bool(policy.get("allow_ai")),
        "allow_create": bool(policy.get("allow_create")),
        "active_workspace_sessions": (
            len(policy["active_sessions"])
            if isinstance(policy.get("active_sessions"), (list, tuple, set))
            else int(policy.get("active_sessions") or 0)
        ),
        "network_mode": net.get("mode", "direct"),
        "preferred_public_base": net.get("preferred_public_base") or "",
        "cloud_relay": net.get("cloud_relay") or {},
        "autostart_enabled": autostart_enabled,
        "platform": system,
        "linger_hint": linger_hint,
    }


def start_host(port: int = 8765) -> dict[str, Any]:
    meta = _read_daemon_meta()
    existing_pid = int(meta.get("pid") or 0)
    existing_port = int(meta.get("port") or port)
    if existing_pid and _pid_alive(existing_pid) and server_ready(existing_port):
        return {
            "ok": True,
            "already_running": True,
            "pid": existing_pid,
            "port": existing_port,
            "data_dir": str(Path(common.LOG_DIR).resolve()),
            "message": f"AnY 主机后台已在运行（PID {existing_pid}，端口 {existing_port}）。",
        }
    if server_ready(port):
        return {
            "ok": True,
            "already_running": True,
            "pid": None,
            "port": port,
            "data_dir": str(Path(common.LOG_DIR).resolve()),
            "message": f"端口 {port} 上已有正在运行的 AnY 后台，未重复启动双实例。",
        }
    log_dir = Path(common.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "host-daemon.log"
    env = dict(os.environ)
    env["ROUNDTABLE_PORT"] = str(port)
    env["ROUNDTABLE_LOG_DIR"] = str(log_dir.resolve())
    env["ROUNDTABLE_NO_BROWSER"] = "1"
    env["ROUNDTABLE_OWNER_LIFECYCLE"] = "0"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8:replace"
    cmd = _serve_command(port)
    kwargs: dict[str, Any] = {
        "env": env,
        "stdin": subprocess.DEVNULL,
        "cwd": common.HERE,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True
    with log_file.open("ab") as fh:
        kwargs["stdout"] = fh
        kwargs["stderr"] = fh
        proc = subprocess.Popen(cmd, **kwargs)
    _write_daemon_meta({
        "pid": proc.pid,
        "port": port,
        "data_dir": str(log_dir.resolve()),
        "started_at": time.time(),
        "cmd": cmd,
    })
    deadline = time.time() + 12.0
    while time.time() < deadline:
        if server_ready(port):
            break
        if proc.poll() is not None:
            _remove_daemon_meta()
            return {"ok": False, "error": f"主机后台启动失败（退出码 {proc.returncode}），请检查 {log_file}"}
        time.sleep(0.25)
    # A long-lived launcher must reap its child after stop or an early exit.
    # A daemon waiter does not tie the lifetime of the service to the CLI.
    threading.Thread(target=proc.wait, name="any-host-wait", daemon=True).start()
    ready = server_ready(port)
    return {
        "ok": ready,
        "already_running": False,
        "pid": proc.pid,
        "port": port,
        "data_dir": str(log_dir.resolve()),
        "log_file": str(log_file),
        "message": f"AnY 主机后台已启动（PID {proc.pid}，端口 {port}）。" if ready else f"主机进程已启动（PID {proc.pid}），但端口 {port} 尚未就绪。",
    }


def stop_host() -> dict[str, Any]:
    meta = _read_daemon_meta()
    pid = int(meta.get("pid") or 0)
    if not pid:
        return {"ok": True, "stopped": False, "message": "未找到由 any host start 启动的常驻主机后台。"}
    if not _pid_alive(pid):
        _remove_daemon_meta()
        return {"ok": True, "stopped": False, "message": f"记录的后台进程（PID {pid}）已退出，已清理状态文件。"}
    if not _pid_looks_like_any(pid):
        _remove_daemon_meta()
        return {"ok": False, "error": f"PID {pid} 已不是 AnY 进程，已拒绝终止并清理过期状态文件。"}
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=5, check=False)
        else:
            os.kill(pid, signal.SIGTERM)
            deadline = time.time() + 5.0
            while time.time() < deadline and _pid_alive(pid):
                time.sleep(0.2)
            if _pid_alive(pid):
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except OSError as err:
        return {"ok": False, "error": f"停止后台进程失败：{err}"}
    _remove_daemon_meta()
    return {"ok": True, "stopped": True, "pid": pid, "message": f"已停止 AnY 主机后台（PID {pid}）。"}


def enable_host(port: int = 8765) -> dict[str, Any]:
    system = platform.system().lower()
    data_dir = str(Path(common.LOG_DIR).resolve())
    cmd = _serve_command(port)
    if system == "linux":
        unit_path = _systemd_unit_path()
        unit_path.parent.mkdir(parents=True, exist_ok=True)
        exec_start = " ".join(f'"{part}"' if " " in part else part for part in cmd)
        unit = (
            "[Unit]\n"
            "Description=AnY Headless Host Service\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"WorkingDirectory={common.HERE}\n"
            f"Environment=ROUNDTABLE_PORT={port}\n"
            f"Environment=ROUNDTABLE_LOG_DIR={data_dir}\n"
            "Environment=ROUNDTABLE_NO_BROWSER=1\n"
            "Environment=ROUNDTABLE_OWNER_LIFECYCLE=0\n"
            "Environment=PYTHONUTF8=1\n"
            "Environment=PYTHONIOENCODING=utf-8:replace\n"
            f"ExecStart={exec_start}\n"
            "Restart=on-failure\n"
            "RestartSec=5\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )
        unit_path.write_text(unit, encoding="utf-8")
        systemctl = shutil.which("systemctl")
        activated = False
        detail = ""
        if systemctl:
            r1 = subprocess.run([systemctl, "--user", "daemon-reload"], capture_output=True, text=True, check=False)
            r2 = subprocess.run([systemctl, "--user", "enable", "--now", SYSTEMD_UNIT_NAME], capture_output=True, text=True, check=False)
            activated = r1.returncode == 0 and r2.returncode == 0
            detail = (r2.stderr or r2.stdout or "").strip()
        user = os.environ.get("USER") or ""
        linger = f"loginctl enable-linger {user}" if user else "loginctl enable-linger <username>"
        return {
            "ok": True,
            "platform": "linux",
            "unit_path": str(unit_path),
            "activated": activated,
            "detail": detail,
            "linger_hint": f"如需 SSH 退出后继续保持在线，请执行：{linger}",
            "message": f"已写入 systemd 用户服务 {unit_path}" + (" 并启用。" if activated else "（未检测到可用 systemd --user 会话，请登录后运行 systemctl --user enable --now any-host.service）。"),
        }
    if system == "darwin":
        plist_path = _launchd_plist_path()
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        args_xml = "".join(f"    <string>{a}</string>\n" for a in cmd)
        plist = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>\n'
            f'  <key>Label</key><string>{LAUNCHD_LABEL}</string>\n'
            f'  <key>ProgramArguments</key><array>\n{args_xml}  </array>\n'
            f'  <key>WorkingDirectory</key><string>{common.HERE}</string>\n'
            '  <key>EnvironmentVariables</key><dict>\n'
            f'    <key>ROUNDTABLE_PORT</key><string>{port}</string>\n'
            f'    <key>ROUNDTABLE_LOG_DIR</key><string>{data_dir}</string>\n'
            '    <key>ROUNDTABLE_NO_BROWSER</key><string>1</string>\n'
            '    <key>ROUNDTABLE_OWNER_LIFECYCLE</key><string>0</string>\n'
            '    <key>PYTHONUTF8</key><string>1</string>\n'
            '    <key>PYTHONIOENCODING</key><string>utf-8:replace</string>\n'
            '  </dict>\n'
            '  <key>RunAtLoad</key><true/>\n'
            '  <key>KeepAlive</key><true/>\n'
            '</dict></plist>\n'
        )
        plist_path.write_text(plist, encoding="utf-8")
        return {
            "ok": True,
            "platform": "darwin",
            "plist_path": str(plist_path),
            "message": f"已生成 LaunchAgent 配置 {plist_path}；桌面端用户也可在「设置 → 桌面应用」开启开机自启与托盘常驻。",
        }
    return {
        "ok": True,
        "platform": system,
        "message": "Windows 桌面端建议在「设置 → 桌面应用」开启“登录系统后自动启动”与“最小化到托盘”；无界面场景可使用 `any host start` 常驻运行。",
    }


def disable_host() -> dict[str, Any]:
    system = platform.system().lower()
    if system == "linux":
        unit_path = _systemd_unit_path()
        systemctl = shutil.which("systemctl")
        if systemctl:
            subprocess.run([systemctl, "--user", "disable", "--now", SYSTEMD_UNIT_NAME], capture_output=True, text=True, check=False)
        unit_path.unlink(missing_ok=True)
        return {"ok": True, "platform": "linux", "message": f"已禁用并移除 {SYSTEMD_UNIT_NAME}。"}
    if system == "darwin":
        plist_path = _launchd_plist_path()
        plist_path.unlink(missing_ok=True)
        return {"ok": True, "platform": "darwin", "message": f"已移除 {plist_path}。"}
    res = stop_host()
    return {"ok": res.get("ok", True), "platform": system, "message": res.get("message") or "已停止常驻主机后台。"}
