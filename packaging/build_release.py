"""Create explicit release artifacts; never include data or machine credentials."""
from pathlib import Path
import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT/'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
DIST = ROOT/'dist'
DIST.mkdir(exist_ok=True)


def _load_bundle_builder():
    script = ROOT / 'packaging' / 'build_app_bundle.py'
    spec = importlib.util.spec_from_file_location('any_app_bundle_builder', script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_signed(path: Path) -> None:
    """Ensure a Windows release binary has a trusted Authenticode signature with timestamp."""
    if os.environ.get('ANY_REQUIRE_SIGNATURE') != '1' and os.environ.get('COJAM_REQUIRE_SIGNATURE') != '1':
        return
    if os.name != 'nt':
        raise RuntimeError('必须在 Windows 上验证正式发行包的签名')
    shell = shutil.which('pwsh') or 'powershell.exe'
    rel = path.relative_to(ROOT).as_posix()
    script = (
        "$ErrorActionPreference='Stop'; "
        f"$s=Get-AuthenticodeSignature -LiteralPath '{rel}'; "
        "if ($s.Status -ne 'Valid' -or -not $s.TimeStamperCertificate) { exit 1 }"
    )
    result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', script], cwd=ROOT)
    if result.returncode:
        raise RuntimeError(f'正式发行包需要有效的受信任签名及时间戳：{rel}')


def write_tree(archive: zipfile.ZipFile, source_dir: Path, dest_prefix: str) -> None:
    """Recursively write a directory tree into a ZipFile under dest_prefix."""
    for root, dirs, files in os.walk(source_dir):
        dirs.sort()
        for name in sorted(files):
            full = Path(root) / name
            rel = full.relative_to(source_dir).as_posix()
            archive.write(full, f'{dest_prefix}/{rel}' if dest_prefix else rel)


verify_signed(DIST / 'AnY.exe')
portable = DIST / f'AnY-Portable-{VERSION}.exe'
shutil.copyfile(DIST / 'AnY.exe', portable)
print(portable)
connector = DIST/('AnY-Member-%s.zip' % VERSION)
shutil.copyfile(ROOT/'static'/'member-connector.zip', connector)
target = DIST/('AnY-%s-win64.zip' % VERSION)
with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
    for source, name in [('dist/AnY.exe','AnY.exe'),('LICENSE','LICENSE'),('packaging/README.txt','README.txt'),
                         ('packaging/connect-member.bat','连接其他会议室.bat'),('docs/CONTACTS.md','CONTACTS.md'),
                         ('docs/MEMBERS.md','MEMBERS.md'),('docs/PROVIDERS.md','PROVIDERS.md'),
                         ('examples/contact_client.py','contact_client.py')]:
        archive.write(ROOT/source, name)
with zipfile.ZipFile(target) as archive:
    assert archive.testzip() is None
print(target)
print(connector)
if '--electron' in sys.argv[1:] or (ROOT / 'index.html').is_file():
    app_bundle = _load_bundle_builder().build_bundle(ROOT, DIST)
    print(app_bundle['path'])
if '--electron' in sys.argv[1:]:
    electron = ROOT/'desktop_electron'/'dist'/'win-unpacked'
    verify_signed(electron/'AnY.exe')
    verify_signed(electron/'resources'/'core'/'AnYCore.exe')
    desktop = DIST/('AnY-Desktop-%s-win64.zip' % VERSION)
    with zipfile.ZipFile(desktop, 'w', zipfile.ZIP_DEFLATED) as archive:
        write_tree(archive, electron, '')
        archive.write(ROOT/'packaging'/'electron-readme.txt', 'README.txt')
        archive.write(ROOT/'LICENSE', 'LICENSE')
        archive.write(ROOT/'packaging'/'connect-member.bat', '连接其他会议室.bat')
    with zipfile.ZipFile(desktop) as archive:
        assert archive.testzip() is None
    print(desktop)
