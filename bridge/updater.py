"""Check and verify platform updates, with in-app installation on Windows."""
import hashlib
import base64
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit
import urllib.request
import zipfile

import bridge_boot
from . import blockmap, pal
from .common import get_logger
from .version import API_REVISION, RUNTIME_ABI, VERSION

logger = get_logger(__name__)

MANIFEST = 'https://jun-genyan.github.io/AnY_Agents_and_You/update.json'
DOWNLOAD_ROOT = 'https://jun-genyan.github.io/AnY_Agents_and_You/downloads/'
MACOS_MANIFEST = MANIFEST.replace('/update.json', '/macos-update.json')
MAX_INSTALLER = 256 * 1024 * 1024
MAX_BUNDLE = 32 * 1024 * 1024
CHUNK_SIZE = 128 * 1024
RANGE_THRESHOLD = 1024 * 1024
RANGE_WORKERS = 4
RANGE_RETRIES = 3
_CONTENT_RANGE_RE = re.compile(r'^bytes\s+(\d+)-(\d+)/(\d+)$')
LOCK = threading.RLock()
STATE: dict[str, Any] = {'state': 'idle', 'current': VERSION}
RELEASE: dict[str, Any] | None = None
CHECK_REVISION = 0
_BUSY_STATES = ('downloading', 'installing', 'restarting')
_CANCEL_EVENT = threading.Event()
_TRUSTED_REDIRECT_HOSTS = (
    'jun-genyan.github.io',
    'github.com',
    'objects.githubusercontent.com',
    'release-assets.githubusercontent.com',
    'raw.githubusercontent.com',
)


class _DownloadCancelled(Exception):
    pass

# Run out of process: the backend executable must exit before Inno Setup can
# replace it. All variable values are passed through environment variables.
_INSTALL_HELPER = r'''
$ErrorActionPreference = 'Stop'
function ReportFailure($message) {
  Add-Type -AssemblyName System.Windows.Forms
  $title = if ($env:ANY_UPDATE_MSG_TITLE) { $env:ANY_UPDATE_MSG_TITLE } else { 'AnY Update' }
  [System.Windows.Forms.MessageBox]::Show($message, $title) | Out-Null
}
try {
  Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class AnYUpdateWindows {
  delegate bool EnumWindowsProc(IntPtr h, IntPtr p);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumWindowsProc f, IntPtr p);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  public static void Close(int id) {
    EnumWindows(delegate(IntPtr h, IntPtr p) {
      uint pid; GetWindowThreadProcessId(h, out pid);
      if (pid == (uint)id) {
        StringBuilder title = new StringBuilder(256); GetWindowText(h, title, title.Capacity);
        string t = title.ToString();
        if (t == "AnY" || t == "合拍 Cojam" || t.EndsWith(" · AnY") || t.EndsWith(" - AnY") || t.Contains("AnY")) PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero);
      }
      return true;
    }, IntPtr.Zero);
  }
}
'@
  $target = [int]$env:ANY_UPDATE_CORE_PID
  $deadline = (Get-Date).AddSeconds(45)
  $shellPath = Join-Path $env:ANY_UPDATE_DIRECTORY 'AnY.exe'
  while ($true) {
    $shells = @(Get-Process -Name 'AnY' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $shellPath })
    $cores = @(Get-Process -Name 'AnYCore' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:ANY_UPDATE_CORE_EXECUTABLE })
    $core = Get-Process -Id $target -ErrorAction SilentlyContinue
    if (-not $core -and $cores.Count -eq 0 -and $shells.Count -eq 0) { break }
    foreach ($shell in $shells) { [AnYUpdateWindows]::Close($shell.Id) }
    if ((Get-Date) -ge $deadline) { throw $(if ($env:ANY_UPDATE_MSG_EXIT) { $env:ANY_UPDATE_MSG_EXIT } else { 'AnY could not exit cleanly. Close AnY and run the downloaded installer manually.' }) }
    Start-Sleep -Milliseconds 250
  }
  $arguments = @('/SP-', '/SILENT', '/NORESTART', '/CLOSEAPPLICATIONS',
    '/NOFORCECLOSEAPPLICATIONS', '/NORESTARTAPPLICATIONS',
    ('/DIR="' + $env:ANY_UPDATE_DIRECTORY + '"'))
  $file = [IO.File]::Open($env:ANY_UPDATE_INSTALLER, 'Open', 'Read', 'Read')
  try {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $hash = [BitConverter]::ToString($sha.ComputeHash($file)).Replace('-', '') }
    finally { $sha.Dispose() }
    if ($hash -ne $env:ANY_UPDATE_SHA256) { throw $(if ($env:ANY_UPDATE_MSG_HASH) { $env:ANY_UPDATE_MSG_HASH } else { 'Update checksum verification failed. Please download again.' }) }
    $setup = Start-Process -FilePath $env:ANY_UPDATE_INSTALLER -ArgumentList $arguments -Wait -PassThru
  } finally { $file.Dispose() }
  if ($setup.ExitCode -ne 0) { throw $(if ($env:ANY_UPDATE_MSG_FAILED) { $env:ANY_UPDATE_MSG_FAILED } else { 'Update installation did not finish. Please run the downloaded installer manually.' }) }
  Start-Process -FilePath $shellPath -WorkingDirectory $env:ANY_UPDATE_DIRECTORY | Out-Null
} catch { ReportFailure $_.Exception.Message; exit 1 }
'''

_PORTABLE_INSTALL_HELPER = r'''
$ErrorActionPreference = 'Stop'
function ReportFailure($message) {
  Add-Type -AssemblyName System.Windows.Forms
  $title = if ($env:ANY_UPDATE_MSG_TITLE) { $env:ANY_UPDATE_MSG_TITLE } else { 'AnY Update' }
  [System.Windows.Forms.MessageBox]::Show($message, $title) | Out-Null
}
try {
  $targetPid = [int]$env:ANY_UPDATE_CORE_PID
  $deadline = (Get-Date).AddSeconds(45)
  while (Get-Process -Id $targetPid -ErrorAction SilentlyContinue) {
    if ((Get-Date) -ge $deadline) { throw $(if ($env:ANY_UPDATE_MSG_EXIT) { $env:ANY_UPDATE_MSG_EXIT } else { 'AnY could not exit cleanly. Close AnY and run the downloaded portable binary manually.' }) }
    Start-Sleep -Milliseconds 200
  }
  $exe = $env:ANY_UPDATE_CORE_EXECUTABLE
  $bak = "$exe.old"
  $file = [IO.File]::Open($env:ANY_UPDATE_INSTALLER, 'Open', 'Read', 'Read')
  try {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $hash = [BitConverter]::ToString($sha.ComputeHash($file)).Replace('-', '') }
    finally { $sha.Dispose() }
    if ($hash -ne $env:ANY_UPDATE_SHA256) { throw $(if ($env:ANY_UPDATE_MSG_HASH) { $env:ANY_UPDATE_MSG_HASH } else { 'Update checksum verification failed. Please download again.' }) }
    Move-Item -LiteralPath $exe -Destination $bak -Force
    try {
      Copy-Item -LiteralPath $env:ANY_UPDATE_INSTALLER -Destination $exe -Force
      $copy = [IO.File]::OpenRead($exe)
      $sha = [Security.Cryptography.SHA256]::Create()
      try { $hash = [BitConverter]::ToString($sha.ComputeHash($copy)).Replace('-', '') }
      finally { $copy.Dispose(); $sha.Dispose() }
      if ($hash -ne $env:ANY_UPDATE_SHA256) { throw $(if ($env:ANY_UPDATE_MSG_COPY) { $env:ANY_UPDATE_MSG_COPY } else { 'Copied binary checksum verification failed.' }) }
    } catch {
      Move-Item -LiteralPath $bak -Destination $exe -Force
      throw
    }
  } finally { $file.Dispose() }
  Start-Process -FilePath $exe -WorkingDirectory (Split-Path -Parent $exe) | Out-Null
} catch { ReportFailure $_.Exception.Message; exit 1 }
'''

_PORTABLE_BUNDLE_RELAUNCH = r'''
$ErrorActionPreference = 'Stop'
try {
  $targetPid = [int]$env:ANY_UPDATE_CORE_PID
  $deadline = (Get-Date).AddSeconds(30)
  while (Get-Process -Id $targetPid -ErrorAction SilentlyContinue) {
    if ((Get-Date) -ge $deadline) { exit 1 }
    Start-Sleep -Milliseconds 200
  }
  $env:ROUNDTABLE_NO_BROWSER = '1'
  Start-Process -FilePath $env:ANY_UPDATE_CORE_EXECUTABLE -WorkingDirectory (Split-Path -Parent $env:ANY_UPDATE_CORE_EXECUTABLE) | Out-Null
} catch { exit 1 }
'''


def _current_log_dir() -> str | None:
    try:
        from . import common
        return str(common.LOG_DIR)
    except Exception:
        return None


def _is_electron_hosted_core() -> bool:
    return (
        Path(sys.executable).name.lower() in ('anycore', 'anycore.exe')
        and os.environ.get('ROUNDTABLE_OWNER_LIFECYCLE') == '1'
    )


def _bundle_root() -> tuple[Path | None, str]:
    return pal.bundle_install_root(
        frozen=getattr(sys, 'frozen', False),
        executable=sys.executable,
        platform=sys.platform,
        environ=os.environ,
        log_dir=_current_log_dir(),
    )


def version(value):
    text = str(value or '')
    if not re.fullmatch(r'(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})', text):
        raise ValueError('版本信息格式不正确')
    return tuple(map(int, text.split('.')))


class TrustedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(str(newurl or ''))
        if parsed.scheme != 'https' or (parsed.hostname or '').lower() not in _TRUSTED_REDIRECT_HOSTS:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


NoRedirect = TrustedRedirect


def _open(url, headers=None):
    target: Any = urllib.request.Request(url, headers=headers) if headers else url
    return urllib.request.build_opener(TrustedRedirect).open(target, timeout=45)


def install_root():
    return pal.desktop_update_install_root(
        platform=sys.platform,
        frozen=getattr(sys, 'frozen', False),
        executable=sys.executable,
    )


def can_install():
    if RELEASE and RELEASE.get('update_mode') == 'bundle':
        return _bundle_root()[0] is not None
    if RELEASE and RELEASE.get('portable_exe'):
        app_dir, mode = _bundle_root()
        return app_dir is not None and mode == 'portable' and not os.environ.get('PORTABLE_EXECUTABLE_DIR')
    return install_root() is not None


def _parse_bundle_entry(bundle_raw: Any) -> dict[str, Any]:
    if not isinstance(bundle_raw, dict):
        raise ValueError('增量更新信息格式无效')
    bv = str(bundle_raw.get('version') or '')
    version(bv)
    url = str(bundle_raw.get('url') or '')
    if url != DOWNLOAD_ROOT + f'AnY-App-{bv}.zip':
        raise ValueError('增量更新包地址无效')
    sha = str(bundle_raw.get('sha256') or '').lower()
    size = bundle_raw.get('size')
    runtime_abi = bundle_raw.get('runtime_abi')
    api_revision = bundle_raw.get('api_revision', API_REVISION)
    if (
        not re.fullmatch(r'[0-9a-f]{64}', sha)
        or type(size) is not int
        or not 0 < size <= MAX_BUNDLE
        or type(runtime_abi) is not int
        or runtime_abi < 1
        or type(api_revision) is not int
        or api_revision < 1
    ):
        raise ValueError('增量更新包校验信息无效')
    return {
        'version': bv,
        'api_revision': api_revision,
        'runtime_abi': runtime_abi,
        'url': url,
        'sha256': sha,
        'size': size,
        'notes': str(bundle_raw.get('notes') or '')[:1000],
    }


def _parse_blockmap_entry(blockmap_raw: Any, target_filename: str) -> dict[str, Any]:
    if not isinstance(blockmap_raw, dict):
        raise ValueError('差分索引信息格式无效')
    url = str(blockmap_raw.get('url') or '')
    if url != DOWNLOAD_ROOT + f'{target_filename}.blockmap':
        raise ValueError('差分索引地址无效')
    sha = str(blockmap_raw.get('sha256') or '').lower()
    size = blockmap_raw.get('size')
    if (
        not re.fullmatch(r'[0-9a-f]{64}', sha)
        or type(size) is not int
        or not 0 < size <= blockmap.MAX_BLOCKMAP_BYTES
    ):
        raise ValueError('差分索引校验信息无效')
    return {'url': url, 'sha256': sha, 'size': size}


def _parse_portable_entry(portable_raw: Any) -> dict[str, Any]:
    if not isinstance(portable_raw, dict):
        raise ValueError('便携版更新信息格式无效')
    pv = str(portable_raw.get('version') or '')
    version(pv)
    url = str(portable_raw.get('url') or '')
    if url != DOWNLOAD_ROOT + f'AnY-Portable-{pv}.exe':
        raise ValueError('便携版更新地址无效')
    sha = str(portable_raw.get('sha256') or '').lower()
    size = portable_raw.get('size')
    if not re.fullmatch(r'[0-9a-f]{64}', sha) or type(size) is not int or not 0 < size <= MAX_INSTALLER:
        raise ValueError('便携版校验信息无效')
    return {'version': pv, 'url': url, 'sha256': sha, 'size': size}


def parse_manifest(data, *, macos=False, macos_arch=None):
    if not isinstance(data, dict) or data.get('app') != 'AnY':
        raise ValueError('更新信息不完整')
    v = str(data.get('version') or '')
    version(v)
    url = str(data.get('url') or '')
    if macos_arch is not None:
        if not macos or macos_arch not in ('arm64', 'x86_64'):
            raise ValueError('不支持的 macOS 芯片类型')
        filename = f'AnY-macOS-{macos_arch}.dmg'
    else:
        filename = f'AnY-{v}-macOS-Python.zip' if macos else f'AnY-Setup-{v}.exe'
    if url != DOWNLOAD_ROOT + filename:
        raise ValueError('安装包地址无效')
    sha = str(data.get('sha256') or '').lower()
    size = data.get('size')
    if not re.fullmatch(r'[0-9a-f]{64}', sha) or type(size) is not int or not 0 < size <= MAX_INSTALLER:
        raise ValueError('安装包校验信息无效')
    runtime_abi = data.get('runtime_abi')
    if runtime_abi is not None and (type(runtime_abi) is not int or runtime_abi < 1):
        raise ValueError('底座版本信息无效')
    parsed: dict[str, Any] = {
        'version': v,
        'url': url,
        'sha256': sha,
        'size': size,
        'macos': macos,
        'macos_arch': macos_arch,
        'notes': str(data.get('notes') or '')[:1000],
        'runtime_abi': runtime_abi,
        'update_mode': 'full',
        'portable_exe': False,
        'hot_restart': False,
    }
    if data.get('bundle') is not None:
        parsed['bundle'] = _parse_bundle_entry(data['bundle'])
    if data.get('portable') is not None:
        parsed['portable'] = _parse_portable_entry(data['portable'])
    if data.get('blockmap') is not None:
        parsed['blockmap'] = _parse_blockmap_entry(data['blockmap'], filename)
    return parsed


def _select_release(manifest: dict[str, Any], *, macos: bool) -> dict[str, Any]:
    app_dir, bundle_mode = _bundle_root()
    bundle = manifest.get('bundle')
    if (
        isinstance(bundle, dict)
        and app_dir is not None
        and bundle['runtime_abi'] == RUNTIME_ABI
        and (version(bundle['version']) > version(VERSION) or version(bundle['version']) >= version(manifest['version']))
    ):
        return {
            'version': bundle['version'],
            'api_revision': bundle['api_revision'],
            'url': bundle['url'],
            'sha256': bundle['sha256'],
            'size': bundle['size'],
            'notes': bundle['notes'] or manifest['notes'],
            'macos': macos,
            'macos_arch': manifest.get('macos_arch'),
            'update_mode': 'bundle',
            'bundle_runtime_abi': bundle['runtime_abi'],
            'app_dir': str(app_dir),
            'bundle_mode': bundle_mode,
            'hot_restart': bundle_mode in ('windows_electron', 'macos_electron') or _is_electron_hosted_core(),
            'portable_exe': False,
        }

    portable = manifest.get('portable')
    if (
        not macos
        and bundle_mode == 'portable'
        and app_dir is not None
        and not os.environ.get('PORTABLE_EXECUTABLE_DIR')
        and isinstance(portable, dict)
        and version(portable['version']) > version(VERSION)
    ):
        return {
            'version': portable['version'],
            'url': portable['url'],
            'sha256': portable['sha256'],
            'size': portable['size'],
            'notes': manifest['notes'],
            'macos': False,
            'macos_arch': None,
            'update_mode': 'full',
            'portable_exe': True,
            'hot_restart': False,
        }
    return manifest


def check():
    global RELEASE, CHECK_REVISION
    macos = pal.is_macos(sys.platform)
    with LOCK:
        if STATE['state'] in _BUSY_STATES:
            return status()
        CHECK_REVISION += 1
        revision = CHECK_REVISION
    try:
        macos_arch = platform.machine() if macos and getattr(sys, 'frozen', False) else None
        manifest = MACOS_MANIFEST if macos else MANIFEST
        if macos_arch:
            if macos_arch not in ('arm64', 'x86_64'):
                raise ValueError('不支持的 macOS 芯片类型')
            manifest = MACOS_MANIFEST.replace('.json', f'-{macos_arch}.json')
        with _open(manifest) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError('更新信息过大')
        parsed = parse_manifest(json.loads(raw), macos=macos, macos_arch=macos_arch)
        release = _select_release(parsed, macos=macos)
        available = version(release['version']) > version(VERSION)
        with LOCK:
            if revision != CHECK_REVISION or STATE['state'] in _BUSY_STATES:
                return status()
            existing_path = Path(STATE.get('path') or '')
            existing_ok = (
                (existing_path.is_dir() and (existing_path / '.complete').is_file())
                if release.get('update_mode') == 'bundle'
                else existing_path.is_file()
            )
            if (available and STATE['state'] == 'downloaded' and RELEASE
                    and all(RELEASE.get(field) == release.get(field)
                            for field in ('version', 'url', 'sha256', 'size', 'update_mode'))
                    and existing_ok):
                RELEASE = release
                STATE.update(notes=release['notes'])
                return status()
            RELEASE = release if available else None
            STATE.update(
                state='available' if available else 'current',
                current=VERSION,
                latest=release['version'],
                notes=release['notes'],
                error='',
                path='',
                downloaded=0,
                speed=0,
                delta_used=False,
                delta_reused=0,
                delta_download_size=0,
                size=release['size'],
                macos_dmg=bool(macos_arch) and release.get('update_mode') != 'bundle',
                update_mode=release.get('update_mode', 'full'),
                hot_restart=bool(release.get('hot_restart')),
                portable_exe=bool(release.get('portable_exe')),
            )
            return status()
    except Exception as exc:
        logger.debug("Update check failed: %s", exc)
        detail = _format_check_error(exc)
        with LOCK:
            if revision != CHECK_REVISION or STATE['state'] in (*_BUSY_STATES, 'downloaded'):
                return status()
            RELEASE = None
            STATE.update(state='error', current=VERSION, error=detail, path='', speed=0)
            return status()


def _format_check_error(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return '检查更新超时，请检查网络连接后重试'
    if isinstance(exc, urllib.error.HTTPError):
        return f'检查更新失败（HTTP {exc.code}），请稍后重试'
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, 'reason', '')
        if isinstance(reason, TimeoutError):
            return '检查更新超时，请检查网络连接后重试'
        return f'无法连接更新服务器（{str(reason)[:80]}），请检查网络或代理设置'
    if isinstance(exc, (ValueError, json.JSONDecodeError)):
        return f'更新清单解析失败：{str(exc)[:100]}'
    return '无法检查更新，请检查网络后重试'


def status():
    with LOCK:
        return dict(STATE, can_install=can_install(), macos=pal.is_macos(sys.platform))


def start_download(directory=None, auto_install=False, busy=None, stop_backend=None):
    global CHECK_REVISION, _CANCEL_EVENT
    with LOCK:
        if STATE['state'] in _BUSY_STATES:
            return status()
        if not RELEASE:
            raise ValueError('请先检查可用更新')
        if auto_install and not can_install():
            raise ValueError('应用内安装仅支持已安装的 Windows 桌面版或支持热更的发行版。')
        release = dict(RELEASE)
        CHECK_REVISION += 1
        # A retry can start while the cancelled worker is hashing or waiting
        # on I/O. Never clear the event still held by that worker.
        cancel = _CANCEL_EVENT = threading.Event()
        STATE.update(
            state='downloading',
            downloaded=0,
            speed=0,
            path='',
            error='',
            delta_used=False,
            delta_reused=0,
            delta_download_size=0,
            update_mode=release.get('update_mode', 'full'),
            hot_restart=bool(release.get('hot_restart')),
            portable_exe=bool(release.get('portable_exe')),
        )
    target_dir = directory if directory is not None else release.get('app_dir')
    threading.Thread(target=_download, args=(release, target_dir, auto_install, busy, stop_backend, cancel), daemon=True).start()
    return status()


def cancel_download():
    global CHECK_REVISION
    with LOCK:
        if STATE.get('state') != 'downloading':
            return status()
        _CANCEL_EVENT.set()
        CHECK_REVISION += 1
        STATE.update(state='available' if RELEASE else 'idle', downloaded=0, speed=0, path='', error='')
        return status()


def _create_stage_dir(app_dir: Path, prefix: str = '.stage-') -> Path:
    """Create a unique staging directory inheriting parent ACLs (avoid mkdtemp 0o700 on Windows)."""
    for _ in range(32):
        candidate = app_dir / f'{prefix}{secrets.token_hex(4)}'
        try:
            candidate.mkdir(exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise FileExistsError(f'无法在 {app_dir} 下创建临时更新目录')


def _extract_bundle_zip(zip_path: Path, app_dir: Path, expected_sha256: str, version_str: str, runtime_abi: int,
                        cancel: threading.Event) -> Path:
    stage = _create_stage_dir(app_dir, prefix='.stage-')
    try:
        with zipfile.ZipFile(zip_path, 'r') as archive:
            for info in archive.infolist():
                if cancel.is_set():
                    raise _DownloadCancelled()
                raw_name = info.filename
                mode_bits = (info.external_attr >> 16) & 0o170000
                if mode_bits == 0o120000:
                    raise ValueError('增量包包含不安全的符号链接')
                posix = PurePosixPath(raw_name)
                if (
                    not raw_name
                    or raw_name.startswith('/')
                    or '\\' in raw_name
                    or ':' in raw_name
                    or '..' in posix.parts
                    or not posix.parts
                    or raw_name == '.complete'
                ):
                    raise ValueError('增量包包含不安全路径')
                target = stage.joinpath(*posix.parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, 'r') as src, target.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
        (stage / '.complete').write_text(expected_sha256 + '\n', encoding='utf-8')
        bridge_boot.verify_generation(stage, expected_sha256, runtime_abi)
        gen_dir = app_dir / f'release-{version_str}-{expected_sha256[:12]}'
        with LOCK:
            if cancel.is_set():
                raise _DownloadCancelled()
            if gen_dir.exists():
                try:
                    bridge_boot.verify_generation(gen_dir, expected_sha256, runtime_abi)
                    return gen_dir
                except (OSError, ValueError):
                    shutil.rmtree(gen_dir, ignore_errors=True)
            stage.replace(gen_dir)
        return gen_dir
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _relaunch_environment(**extra: str) -> dict[str, str]:
    """Build a child env for installer/relaunch helpers without leaking the old bundle dir."""
    env = dict(os.environ, **extra)
    env.pop('ANY_ACTIVE_BUNDLE_DIR', None)
    return env


def _start_bundle_install(release: dict[str, Any], stop_backend: Any) -> dict[str, Any]:
    app_dir, bundle_mode = _bundle_root()
    if app_dir is None:
        raise ValueError('当前运行环境不支持业务包热更新。')
    if stop_backend is None:
        raise ValueError('无法安全退出当前后台，请手动重启后再更新。')
    gen_dir = Path(STATE.get('path') or '')
    runtime_abi = int(release.get('bundle_runtime_abi') or RUNTIME_ABI)
    bridge_boot.verify_generation(gen_dir, release['sha256'], runtime_abi)

    old_state = bridge_boot.read_state(app_dir)
    old_active = old_state.get('active')
    previous = (
        old_active
        if isinstance(old_active, dict) and old_active.get('dir') != gen_dir.name
        else old_state.get('previous')
    )
    next_state = {
        'active': {
            'dir': gen_dir.name,
            'version': release['version'],
            'api_revision': int(release.get('api_revision') or API_REVISION),
            'runtime_abi': runtime_abi,
            'sha256': release['sha256'],
        },
        'previous': previous if isinstance(previous, dict) else None,
        'pending': {'dir': gen_dir.name, 'attempts': 0},
    }
    bridge_boot.write_state_atomic(app_dir, next_state)

    def revert_bundle_state() -> None:
        with LOCK:
            if STATE.get('state') != 'restarting':
                return
            if proc is not None:
                try:
                    proc.terminate()
                except OSError as error:
                    logger.debug("Updater relauncher terminate failed: %s", error)
            bridge_boot.write_state_atomic(app_dir, old_state)
            STATE.update(state='downloaded', error='有新任务开始运行，已取消自动重启，请稍后手动应用更新。')

    proc = None
    try:
        electron_hosted = bundle_mode in ('windows_electron', 'macos_electron') or _is_electron_hosted_core()
        if electron_hosted:
            if os.environ.get('ROUNDTABLE_OWNER_LIFECYCLE') != '1':
                raise ValueError('当前窗口壳未托管后台进程，请退出后重新打开完成更新。')
        elif bundle_mode == 'portable':
            environment = _relaunch_environment(
                ANY_UPDATE_CORE_PID=str(os.getpid()),
                ANY_UPDATE_CORE_EXECUTABLE=str(Path(sys.executable).resolve()),
            )
            encoded = base64.b64encode(_PORTABLE_BUNDLE_RELAUNCH.encode('utf-16le')).decode('ascii')
            proc = pal.launch_hidden_powershell(encoded, environment, popen=subprocess.Popen)
        else:
            raise ValueError('当前窗口壳未托管后台进程，请退出后重新打开完成更新。')

        STATE.update(state='restarting', error='')
        try:
            import inspect
            try:
                params = inspect.signature(stop_backend).parameters.values()
                accepts_abort = any(
                    p.name == 'on_abort' or p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in params
                )
            except (TypeError, ValueError):
                accepts_abort = False
            stopped = stop_backend(on_abort=revert_bundle_state) if accepts_abort else stop_backend()
        except Exception:
            stopped = False
        if not stopped:
            raise ValueError('后台无法安全退出，请确认任务已完成后再更新。')
        if proc is not None:
            threading.Thread(target=_watch_install, args=(proc,), daemon=True).start()
        return dict(STATE)
    except Exception:
        if proc is not None:
            try:
                proc.terminate()
            except OSError as error:
                logger.debug("Updater relauncher terminate failed: %s", error)
        bridge_boot.write_state_atomic(app_dir, old_state)
        STATE.update(state='downloaded')
        raise


def start_install(stop_backend=None):
    """Launch the verified installer or activate a verified incremental bundle."""
    global CHECK_REVISION
    with LOCK:
        release_snapshot = dict(RELEASE) if RELEASE else None
    if release_snapshot and release_snapshot.get('update_mode') == 'bundle':
        with LOCK:
            if STATE.get('state') != 'downloaded' or not RELEASE:
                raise ValueError('请先下载并校验更新。')
            CHECK_REVISION += 1
            return _start_bundle_install(dict(RELEASE), stop_backend)
    if release_snapshot and release_snapshot.get('portable_exe'):
        app_dir, mode = _bundle_root()
        if app_dir is None or mode != 'portable' or os.environ.get('PORTABLE_EXECUTABLE_DIR'):
            raise ValueError('应用内安装仅支持可写目录中的 Windows 便携版。')
        if stop_backend is None:
            raise ValueError('无法安全退出当前后台，请手动运行新版本程序。')
        with LOCK:
            if STATE.get('state') != 'downloaded' or not RELEASE:
                raise ValueError('请先下载并校验更新。')
            release = dict(RELEASE)
            installer = Path(STATE.get('path') or '')
            if not installer.is_file() or installer.stat().st_size != release['size']:
                raise ValueError('便携版新程序已丢失或被更改，请重新下载。')
            if _hash_file(str(installer))[1] != release['sha256']:
                raise ValueError('便携版新程序校验失败，请重新下载。')
            from .i18n import tr as _tr
            environment = _relaunch_environment(
                ANY_UPDATE_CORE_PID=str(os.getpid()),
                ANY_UPDATE_CORE_EXECUTABLE=str(Path(sys.executable).resolve()),
                ANY_UPDATE_SHA256=release['sha256'], ANY_UPDATE_INSTALLER=str(installer),
                ANY_UPDATE_MSG_TITLE=_tr('AnY 更新', 'AnY Update'),
                ANY_UPDATE_MSG_EXIT=_tr('AnY 未能安全退出，请关闭 AnY 后手动运行已下载的新版程序。', 'AnY could not exit cleanly. Close AnY and run the downloaded portable binary manually.'),
                ANY_UPDATE_MSG_HASH=_tr('更新包校验失败，请重新下载。', 'Update checksum verification failed. Please download again.'),
                ANY_UPDATE_MSG_COPY=_tr('复制校验失败。', 'Copied binary checksum verification failed.'),
            )
            encoded = base64.b64encode(_PORTABLE_INSTALL_HELPER.encode('utf-16le')).decode('ascii')
            proc = pal.launch_hidden_powershell(encoded, environment, popen=subprocess.Popen)
            CHECK_REVISION += 1
            STATE.update(state='installing', error='')
            try:
                stopped = stop_backend()
            except Exception:
                stopped = False
            if not stopped:
                try:
                    proc.terminate()
                except OSError as error:
                    logger.debug("Portable updater terminate failed: %s", error)
                STATE.update(state='downloaded', error='后台无法安全退出，请确认任务已完成后再更新。')
                raise ValueError(STATE['error'])
            threading.Thread(target=_watch_install, args=(proc,), daemon=True).start()
            return dict(STATE)

    root = install_root()
    if root is None:
        raise ValueError('应用内安装仅支持 Windows 桌面版，请手动运行安装程序。')
    if stop_backend is None:
        raise ValueError('无法安全退出当前后台，请手动运行安装程序。')
    core = Path(sys.executable).resolve()
    with LOCK:
        if STATE.get('state') != 'downloaded' or not RELEASE:
            raise ValueError('请先下载并校验更新。')
        release = dict(RELEASE)
        installer = Path(STATE.get('path') or '')
        try:
            if not installer.is_file() or installer.stat().st_size != release['size']:
                raise ValueError('安装包已丢失或被更改，请重新下载。')
            digest = hashlib.sha256()
            with installer.open('rb') as stream:
                for chunk in iter(lambda: stream.read(128 * 1024), b''):
                    digest.update(chunk)
            if digest.hexdigest() != release['sha256']:
                raise ValueError('安装包校验失败，请重新下载。')
            from .i18n import tr as _tr
            environment = _relaunch_environment(
                ANY_UPDATE_CORE_PID=str(os.getpid()), ANY_UPDATE_CORE_EXECUTABLE=str(core),
                ANY_UPDATE_SHA256=release['sha256'], ANY_UPDATE_INSTALLER=str(installer), ANY_UPDATE_DIRECTORY=str(root),
                ANY_UPDATE_MSG_TITLE=_tr('AnY 更新', 'AnY Update'),
                ANY_UPDATE_MSG_EXIT=_tr('AnY 未能安全退出，请关闭 AnY 后手动运行已下载的安装程序。', 'AnY could not exit cleanly. Close AnY and run the downloaded installer manually.'),
                ANY_UPDATE_MSG_HASH=_tr('更新包校验失败，请重新下载。', 'Update checksum verification failed. Please download again.'),
                ANY_UPDATE_MSG_FAILED=_tr('更新安装未完成，请手动运行已下载的安装程序。', 'Update installation did not finish. Please run the downloaded installer manually.'),
            )
            encoded = base64.b64encode(_INSTALL_HELPER.encode('utf-16le')).decode('ascii')
            proc = pal.launch_hidden_powershell(encoded, environment, popen=subprocess.Popen)
        except OSError as error:
            raise ValueError('无法启动安装程序，请手动运行已下载的安装包。') from error
        CHECK_REVISION += 1
        STATE.update(state='installing', error='')
        try:
            stopped = stop_backend()
        except Exception:
            stopped = False
        if not stopped:
            try:
                proc.terminate()
            except OSError as error:
                logger.debug("Updater process terminate failed: %s", error)
            STATE.update(state='downloaded', error='后台无法安全退出，请确认任务已完成后再更新。')
            raise ValueError(STATE['error'])
        threading.Thread(target=_watch_install, args=(proc,), daemon=True).start()
        return dict(STATE)


def _watch_install(proc):
    """If this backend survives, surface installer failure or completion."""
    try:
        code = proc.wait()
    except OSError:
        code = -1
    with LOCK:
        if STATE.get('state') != 'installing':
            return
        if code:
            STATE.update(state='downloaded', error='安装未完成，请重试或手动运行已下载的安装包。')
        else:
            STATE.update(state='installed', error='')


class _ProgressTracker:
    """Thread-safe download progress and transfer speed tracker."""

    def __init__(self, limit: int, cancel: threading.Event | None = None) -> None:
        self.abort = threading.Event()
        self.cancel = cancel or threading.Event()
        self.limit = limit
        self.total = 0
        self.started = time.monotonic()
        self.last_report = 0.0
        self.lock = threading.Lock()

    def add(self, count: int, force: bool = False) -> None:
        with self.lock:
            self.total += count
            if self.total > self.limit:
                raise ValueError('安装包大小不符')
            now = time.monotonic()
            if force or now - self.last_report >= 0.2:
                self.last_report = now
                speed = int(self.total / max(now - self.started, 0.1))
                total = self.total
            else:
                return
        with LOCK:
            if self.cancel.is_set():
                raise _DownloadCancelled()
            STATE['downloaded'] = total
            STATE['speed'] = speed


def _parse_content_range(response: Any, expected_start: int, expected_end: int, expected_size: int) -> bool:
    if getattr(response, 'status', None) != 206:
        return False
    headers = getattr(response, 'headers', None)
    raw = headers.get('Content-Range', '') if headers else ''
    match = _CONTENT_RANGE_RE.fullmatch(str(raw).strip())
    if not match:
        return False
    start, end, total = int(match.group(1)), int(match.group(2)), int(match.group(3))
    return start == expected_start and end == expected_end and total == expected_size


def _write_slice_response(
    response: Any,
    out: Any,
    file_lock: threading.Lock,
    pos: int,
    end: int,
    tracker: _ProgressTracker,
) -> Iterator[int]:
    """Publish the committed offset after each chunk, even if the next read fails."""
    expected = end - pos + 1
    written = 0
    while written < expected:
        if tracker.cancel.is_set() or tracker.abort.is_set():
            raise _DownloadCancelled()
        chunk = response.read(min(CHUNK_SIZE, expected - written))
        if not chunk:
            break
        with file_lock:
            out.seek(pos + written)
            out.write(chunk)
        written += len(chunk)
        tracker.add(len(chunk))
        yield pos + written


def _download_slice(
    url: str,
    start: int,
    end: int,
    total_size: int,
    out: Any,
    file_lock: threading.Lock,
    tracker: _ProgressTracker,
    initial_response: Any = None,
) -> None:
    pos = start
    response = initial_response
    for attempt in range(RANGE_RETRIES + 1):
        try:
            if response is None:
                if tracker.abort.is_set() or tracker.cancel.is_set():
                    raise _DownloadCancelled()
                response = _open(url, headers={'Range': f'bytes={pos}-{end}'})
            with response:
                if not _parse_content_range(response, pos, end, total_size):
                    raise ValueError('分片响应无效')
                for offset in _write_slice_response(response, out, file_lock, pos, end, tracker):
                    pos = offset
            if pos > end:
                return
            raise ValueError('分片下载未完成')
        except _DownloadCancelled:
            raise
        except Exception:
            if tracker.cancel.is_set() or tracker.abort.is_set():
                raise _DownloadCancelled() from None
            if attempt >= RANGE_RETRIES or pos > end:
                raise
            response = None
            if tracker.abort.wait(0.3 * (attempt + 1)):
                raise _DownloadCancelled() from None


def _stream_single(response: Any, out: Any, limit: int, tracker: _ProgressTracker) -> None:
    while True:
        if tracker.cancel.is_set():
            raise _DownloadCancelled()
        chunk = response.read(CHUNK_SIZE)
        if not chunk:
            break
        tracker.add(len(chunk))
        out.write(chunk)
    tracker.add(0, force=True)


def _download_to_temp(url: str, size: int, fd: int, cancel: threading.Event | None = None) -> None:
    limit = min(size, MAX_INSTALLER)
    tracker = _ProgressTracker(limit, cancel)
    with os.fdopen(fd, 'wb+') as out:
        if tracker.cancel.is_set():
            raise _DownloadCancelled()
        if size < RANGE_THRESHOLD:
            with _open(url) as response:
                _stream_single(response, out, limit, tracker)
            return

        workers = min(RANGE_WORKERS, max(1, size // (512 * 1024)))
        span = (size + workers - 1) // workers
        ranges = [(i * span, min(size - 1, (i + 1) * span - 1)) for i in range(workers) if i * span < size]
        start0, end0 = ranges[0]
        first = _open(url, headers={'Range': f'bytes={start0}-{end0}'})
        if len(ranges) == 1 or not _parse_content_range(first, start0, end0, size):
            with first:
                _stream_single(first, out, limit, tracker)
            return

        file_lock = threading.Lock()
        errors: list[BaseException] = []

        def run_slice(s: int, e: int, resp: Any = None) -> None:
            try:
                _download_slice(url, s, e, size, out, file_lock, tracker, initial_response=resp)
            except BaseException as exc:
                with file_lock:
                    errors.append(exc)
                    tracker.abort.set()

        threads = [threading.Thread(target=run_slice, args=(s, e), daemon=True) for s, e in ranges[1:]]
        for thread in threads:
            thread.start()
        run_slice(start0, end0, first)
        for thread in threads:
            thread.join()
        if errors:
            raise errors[0]
        tracker.add(0, force=True)


def _hash_file(path: str) -> tuple[int, str]:
    total = 0
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        while chunk := stream.read(CHUNK_SIZE):
            total += len(chunk)
            digest.update(chunk)
    return total, digest.hexdigest()


def _target_name_parts(release: dict[str, Any]) -> tuple[str, str]:
    if arch := release.get('macos_arch'):
        return f"AnY-{release['version']}-macOS-{arch}", '.dmg'
    if release.get('macos'):
        return f"AnY-{release['version']}-macOS-Python", '.zip'
    if release.get('portable_exe'):
        return 'AnY-Portable-' + release['version'], '.exe'
    return 'AnY-Setup-' + release['version'], '.exe'


def _find_delta_candidates(folder: Path, release: dict[str, Any]) -> list[Path]:
    if release.get('macos_arch'):
        arch = release['macos_arch']
        pattern = f'AnY-*-macOS-{arch}.dmg'
        ver_re = re.compile(rf'^AnY-(\d+\.\d+\.\d+)-macOS-{re.escape(arch)}\.dmg$')
    elif release.get('portable_exe'):
        pattern = 'AnY-Portable-*.exe'
        ver_re = re.compile(r'^AnY-Portable-(\d+\.\d+\.\d+)\.exe$')
    elif not release.get('macos'):
        pattern = 'AnY-Setup-*.exe'
        ver_re = re.compile(r'^AnY-Setup-(\d+\.\d+\.\d+)\.exe$')
    else:
        return []

    current_name, current_ext = _target_name_parts(release)
    current_full = current_name + current_ext
    ranked: list[tuple[tuple[int, ...], float, Path]] = []
    try:
        entries = list(folder.glob(pattern))
    except OSError:
        return []
    for item in entries:
        if item.name == current_full or not item.is_file():
            continue
        try:
            st = item.stat()
        except OSError:
            continue
        if not (1024 * 1024 <= st.st_size <= MAX_INSTALLER):
            continue
        match = ver_re.fullmatch(item.name)
        ver_key = version(match.group(1)) if match else (0, 0, 0)
        ranked.append((ver_key, st.st_mtime, item))
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in ranked[:2]]


def _fetch_verified_blockmap(release: dict[str, Any], cancel: threading.Event) -> dict[str, Any]:
    bm_meta = release['blockmap']
    limit = int(bm_meta['size'])
    chunks: list[bytes] = []
    total = 0
    with _open(bm_meta['url']) as response:
        while True:
            if cancel.is_set():
                raise _DownloadCancelled()
            part = response.read(CHUNK_SIZE)
            if not part:
                break
            total += len(part)
            if total > limit:
                raise ValueError('差分索引大小不符')
            chunks.append(part)
    raw = b''.join(chunks)
    if total != limit or hashlib.sha256(raw).hexdigest() != bm_meta['sha256']:
        raise ValueError('差分索引校验失败')
    return blockmap.parse_blockmap(raw, expected_size=release['size'], expected_sha256=release['sha256'])


def _fetch_delta_span(
    url: str,
    total_size: int,
    span_start: int,
    span_end: int,
    group: list[tuple[int, int, str]],
    out: Any,
    file_lock: threading.Lock,
    tracker: _ProgressTracker,
) -> None:
    expected = span_end - span_start + 1
    for attempt in range(RANGE_RETRIES + 1):
        try:
            if tracker.abort.is_set() or tracker.cancel.is_set():
                raise _DownloadCancelled()
            buf = bytearray()
            with _open(url, headers={'Range': f'bytes={span_start}-{span_end}'}) as response:
                if not _parse_content_range(response, span_start, span_end, total_size):
                    raise ValueError('分片响应无效')
                while len(buf) < expected:
                    if tracker.abort.is_set() or tracker.cancel.is_set():
                        raise _DownloadCancelled()
                    part = response.read(min(CHUNK_SIZE, expected - len(buf)))
                    if not part:
                        break
                    buf.extend(part)
                    tracker.add(len(part))
            if len(buf) != expected:
                raise ValueError('分片下载未完成')
            view = memoryview(buf)
            for off, length, chunk_sha in group:
                rel = off - span_start
                if hashlib.sha256(view[rel : rel + length]).hexdigest() != chunk_sha:
                    raise ValueError('差分分块校验失败')
            with file_lock:
                out.seek(span_start)
                out.write(buf)
            return
        except _DownloadCancelled:
            raise
        except Exception:
            if tracker.cancel.is_set() or tracker.abort.is_set():
                raise _DownloadCancelled() from None
            if attempt >= RANGE_RETRIES:
                raise
            # Roll back bytes reported during the failed attempt so progress stays accurate.
            with tracker.lock:
                tracker.total = max(0, tracker.total - len(buf))
            if tracker.abort.wait(0.3 * (attempt + 1)):
                raise _DownloadCancelled() from None


def _try_delta_download(
    release: dict[str, Any],
    folder: Path,
    temp_file: str,
    cancel: threading.Event,
) -> bool:
    if not release.get('blockmap'):
        return False
    candidates = _find_delta_candidates(folder, release)
    if not candidates:
        return False
    parsed = _fetch_verified_blockmap(release, cancel)
    plan = blockmap.plan_reconstruction(parsed, candidates, cancel_check=cancel.is_set)
    if cancel.is_set():
        raise _DownloadCancelled()
    if plan is None:
        return False

    reused_bytes = int(plan['reused_bytes'])
    remote_bytes = int(plan['remote_bytes'])
    with LOCK:
        if cancel.is_set():
            raise _DownloadCancelled()
        STATE.update(
            delta_used=True,
            delta_reused=reused_bytes,
            delta_download_size=remote_bytes,
            downloaded=0,
            speed=0,
        )

    tracker = _ProgressTracker(max(remote_bytes, 1), cancel)
    file_lock = threading.Lock()
    with open(temp_file, 'wb+') as out:
        out.truncate(release['size'])
        handles = [p.open('rb') for p in plan['candidates']]
        try:
            for cand_idx, src_off, dst_off, length in plan['local_ops']:
                if cancel.is_set():
                    raise _DownloadCancelled()
                src = handles[cand_idx]
                src.seek(src_off)
                data = src.read(length)
                if len(data) != length:
                    raise ValueError('本地缓存读取不完整')
                out.seek(dst_off)
                out.write(data)
        finally:
            for fh in handles:
                fh.close()

        spans = plan['remote_spans']
        if spans:
            errors: list[BaseException] = []
            next_idx = 0
            idx_lock = threading.Lock()

            def worker() -> None:
                nonlocal next_idx
                while True:
                    if tracker.abort.is_set() or tracker.cancel.is_set():
                        return
                    with idx_lock:
                        if next_idx >= len(spans):
                            return
                        span_start, span_end, group = spans[next_idx]
                        next_idx += 1
                    try:
                        _fetch_delta_span(
                            release['url'], release['size'], span_start, span_end,
                            group, out, file_lock, tracker,
                        )
                    except BaseException as exc:
                        with file_lock:
                            errors.append(exc)
                            tracker.abort.set()
                        return

            worker_count = min(RANGE_WORKERS, len(spans))
            threads = [threading.Thread(target=worker, daemon=True) for _ in range(worker_count)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            if errors:
                raise errors[0]
        tracker.add(0, force=True)
    return True


def _download(release, directory=None, auto_install=False, busy=None, stop_backend=None, cancel=None):
    cancel = cancel or threading.Event()
    temp: str | None = None
    created = None
    try:
        is_bundle = release.get('update_mode') == 'bundle'
        if directory or (is_bundle and release.get('app_dir')):
            folder = Path(directory or release['app_dir'])
        elif release.get('macos'):
            folder = Path.home() / 'Downloads'
        else:
            folder = Path(_current_log_dir() or Path.home() / '.any') / 'updates'
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temp_file = tempfile.mkstemp(prefix='.any-update-', suffix='.tmp', dir=folder)
        temp = temp_file
        used_delta = False
        if not is_bundle and release.get('blockmap'):
            os.close(fd)
            try:
                used_delta = _try_delta_download(release, folder, temp_file, cancel)
            except _DownloadCancelled:
                raise
            except Exception as delta_err:
                logger.debug("Delta download unavailable, falling back to full download: %s", delta_err)
                used_delta = False
                with LOCK:
                    if not cancel.is_set():
                        STATE.update(delta_used=False, delta_reused=0, delta_download_size=0, downloaded=0, speed=0)
            if not used_delta:
                fd = os.open(temp_file, os.O_RDWR | os.O_TRUNC)
                _download_to_temp(release['url'], release['size'], fd, cancel)
        else:
            _download_to_temp(release['url'], release['size'], fd, cancel)
        if cancel.is_set():
            raise _DownloadCancelled()
        total, digest_hex = _hash_file(temp_file)
        if used_delta and (total != release['size'] or digest_hex != release['sha256']):
            logger.debug("Delta reconstructed file checksum mismatch; falling back to full download")
            with LOCK:
                if not cancel.is_set():
                    STATE.update(delta_used=False, delta_reused=0, delta_download_size=0, downloaded=0, speed=0)
            fd = os.open(temp_file, os.O_RDWR | os.O_TRUNC)
            _download_to_temp(release['url'], release['size'], fd, cancel)
            if cancel.is_set():
                raise _DownloadCancelled()
            total, digest_hex = _hash_file(temp_file)
        if cancel.is_set():
            raise _DownloadCancelled()
        if total != release['size'] or digest_hex != release['sha256']:
            raise ValueError('安装包校验失败')
        if is_bundle:
            runtime_abi = int(release.get('bundle_runtime_abi') or RUNTIME_ABI)
            gen_dir = _extract_bundle_zip(Path(temp_file), folder, digest_hex, release['version'], runtime_abi, cancel)
            os.unlink(temp_file)
            temp = None
            target_path = gen_dir
        install_error = ''
        if cancel.is_set():
            raise _DownloadCancelled()
        if auto_install:
            try:
                if busy and busy():
                    raise ValueError('还有任务正在运行或排队，请等待完成后再更新。')
            except ValueError as error:
                install_error = str(error)
        with LOCK:
            if cancel.is_set():
                raise _DownloadCancelled()
            if not is_bundle:
                name, extension = _target_name_parts(release)
                for i in range(1000):
                    path = folder / (name + (('-%d' % i) if i else '') + extension)
                    try:
                        # Reserve a fresh filename without overwriting existing files, then move atomically.
                        with open(path, 'xb'):
                            created = path
                        os.replace(temp_file, path)
                        temp = None
                        break
                    except FileExistsError:
                        continue
                else:
                    raise ValueError('下载目录中已有太多同名文件')
                target_path = path
            STATE.update(state='downloaded', path=str(target_path), speed=0, error=install_error)
            if auto_install and not install_error:
                try:
                    start_install(stop_backend)
                except ValueError as error:
                    STATE.update(state='downloaded', error=str(error))
    except _DownloadCancelled:
        # cancel_download has already published the cancellation. A newer
        # download may now own STATE, its files and its progress.
        return
    except Exception as error:
        logger.debug("Update download/install failed: %s", error)
        if created:
            try:
                created.unlink(missing_ok=True)
            except OSError as cleanup_err:
                logger.debug("Cleanup temp installer %s failed: %s", created, cleanup_err)
        with LOCK:
            if not cancel.is_set():
                STATE.update(state='error', error='下载失败或文件校验未通过，请重试', path='', speed=0)
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
