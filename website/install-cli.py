"""Install AnY CLI into an isolated Python environment and open the client."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import locale
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath


def _configure_stdio():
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


def _is_zh():
    pref = (os.environ.get("ANY_LANG") or "").strip().lower().replace("_", "-")
    if pref.startswith("en"):
        return False
    if pref.startswith("zh"):
        return True
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(var) or "").strip().lower()
        if val:
            if val.startswith("zh"):
                return True
            if val not in ("c", "posix", "c.utf-8", "c.utf8"):
                return False
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("zh") or "chinese" in loc:
            return True
        if loc and loc not in ("c", "posix"):
            return False
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import ctypes
            return (int(ctypes.windll.kernel32.GetUserDefaultUILanguage()) & 0x3FF) == 0x04
        except Exception:
            pass
    return False


def _msg(zh, en):
    return zh if _is_zh() else en

BASE = "https://jun-genyan.github.io/AnY_Agents_and_You/"
if re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/", os.environ.get("ANY_CLI_TEST_SOURCE", "")):
    BASE = os.environ["ANY_CLI_TEST_SOURCE"]


def install_root():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "AnYCLI"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "AnYCLI"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "any-cli"


def download(path, limit):
    with urllib.request.urlopen(BASE + path, timeout=40) as response:
        if not response.geturl().startswith(BASE):
            raise ValueError("下载服务返回了意外的地址。")
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError("下载文件超出预期大小。")
    return content


def source_manifest():
    data = json.loads(download("cli/current.json", 16384))
    if not isinstance(data, dict):
        raise ValueError("无法识别 CLI 发布清单。")
    commit = data.get("commit")
    digest = data.get("sha256")
    size = data.get("size")
    if (not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or type(size) is not int or not 0 < size <= 30 * 1024 * 1024):
        raise ValueError("无法识别 CLI 发布清单。")
    return commit, digest, size


def extract_source(data, destination):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for entry in archive:
            path = PurePosixPath(entry.name)
            if (not path.parts or path.parts[0] != "AnY-CLI" or ".." in path.parts
                    or "\\" in entry.name or ":" in entry.name or not (entry.isdir() or entry.isfile())):
                raise ValueError("CLI 安装文件包含意外的路径。")
            target = destination.joinpath(*path.parts)
            if entry.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)


def python_in(generation):
    return generation / ("venv/Scripts/python.exe" if sys.platform == "win32" else "venv/bin/python")


def atomic_text(path, content, executable=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(content)
    try:
        if executable:
            temporary.chmod(0o755)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_launcher(root, interpreter):
    if sys.platform == "win32":
        launcher = root / "any.cmd"
        executable = str(interpreter.relative_to(root))
        command = f'@echo off\n"%~dp0{executable}" -I -X utf8 -m bridge.cli %*\n'
        atomic_text(launcher, command)
    else:
        launcher = root / "any"
        command = f'#!/bin/sh\nexec {shlex.quote(str(interpreter))} -I -X utf8 -m bridge.cli "$@"\n'
        atomic_text(launcher, command, executable=True)
    return launcher


def _find_uv():
    found = shutil.which("uv")
    if found:
        return found
    if sys.platform == "win32":
        candidates = (install_root() / "bootstrap" / "uv.exe", Path.home() / ".local" / "bin" / "uv.exe")
    else:
        data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        candidates = (data / "any-cli" / "bootstrap" / "uv", Path.home() / ".local" / "bin" / "uv")
    return next((str(candidate) for candidate in candidates if candidate.is_file()), None)


def _setup_venv(generation, interpreter):
    venv_dir = generation / "venv"
    source_dir = generation / "AnY-CLI"
    try:
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True, stdout=sys.stderr)
        subprocess.run([str(interpreter), "-m", "pip", "--disable-pip-version-check", "install", "-e", ".[cli]"],
                       cwd=source_dir, check=True, stdout=sys.stderr)
    except subprocess.CalledProcessError:
        uv_bin = _find_uv()
        if not uv_bin:
            raise
        shutil.rmtree(venv_dir, ignore_errors=True)
        subprocess.run([uv_bin, "venv", "--python", sys.executable, str(venv_dir)], check=True, stdout=sys.stderr)
        subprocess.run([uv_bin, "pip", "install", "--python", str(interpreter), "-e", ".[cli]"],
                       cwd=source_dir, check=True, stdout=sys.stderr)


def _create_generation_dir(root, prefix):
    """Create a unique generation directory inheriting parent ACLs (avoid mkdtemp 0o700 on Windows)."""
    for _ in range(32):
        candidate = root / f"{prefix}{secrets.token_hex(4)}"
        try:
            candidate.mkdir(exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise FileExistsError(f"无法在 {root} 下创建唯一的 CLI 版本目录")


def install(root):
    root.mkdir(parents=True, exist_ok=True)
    commit, digest, size = source_manifest()
    for ready in sorted(root.glob(f"release-{commit[:12]}-*/.complete")):
        try:
            interpreter = python_in(ready.parent)
            if interpreter.is_file() and ready.read_text(encoding="utf-8") == digest:
                return interpreter, write_launcher(root, interpreter)
        except OSError:
            continue

    print(_msg("正在下载并安装 AnY CLI…", "Downloading and installing AnY CLI..."), file=sys.stderr, flush=True)
    bundle = download(f"cli/any-cli-{commit}.tar.gz", size)
    if len(bundle) != size or hashlib.sha256(bundle).hexdigest() != digest:
        raise ValueError(_msg("CLI 安装文件的校验未通过，请重试。", "CLI bundle checksum verification failed. Please retry."))
    generation = _create_generation_dir(root, f"release-{commit[:12]}-")
    interpreter = python_in(generation)
    try:
        extract_source(bundle, generation)
        _setup_venv(generation, interpreter)
        atomic_text(generation / ".complete", digest)
    except BaseException:
        shutil.rmtree(generation, ignore_errors=True)
        raise
    return interpreter, write_launcher(root, interpreter)


def main(argv=None):
    _configure_stdio()
    if sys.version_info < (3, 11):
        print(_msg("AnY CLI 需要 Python 3.11 或更新版本。", "AnY CLI requires Python 3.11 or newer."), file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-only", action="store_true", help=_msg("只安装，安装后不打开聊天界面", "Install only without opening the terminal UI"))
    parser.add_argument("--print-launcher", action="store_true", help=_msg("安装并输出启动脚本路径", "Install and print the launcher path"))
    args = parser.parse_args(argv)
    try:
        root = Path(os.environ.get("ANY_CLI_INSTALL_DIR") or os.environ.get("COJAM_CLI_INSTALL_DIR") or install_root()).expanduser().resolve()
        interpreter, launcher = install(root)
        if args.print_launcher:
            print(launcher, flush=True)
            return 0
        print(_msg(f"AnY CLI 已就绪。下次也可运行：{launcher}", f"AnY CLI is ready. Run anytime: {launcher}"), flush=True)
        if not args.install_only:
            return subprocess.call([str(interpreter), "-I", "-X", "utf8", "-m", "bridge.cli"])
        return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(_msg(f"AnY CLI 安装失败：{error}", f"AnY CLI installation failed: {error}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
