"""Write final release hashes and a build report after signing and verification."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validation', type=Path, help='JSON describing the checks actually performed')
    parser.add_argument('--electron', action='store_true', help='Verify the Electron Windows layout')
    parser.add_argument('--test-build', action='store_true', help='Report on the Windows test installer')
    args = parser.parse_args()
    require_signature = os.environ.get('ANY_REQUIRE_SIGNATURE') == '1' or os.environ.get('COJAM_REQUIRE_SIGNATURE') == '1'
    if args.test_build and require_signature:
        parser.error('A test installer cannot be used for a signed release report')
    version = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
    dist = ROOT / 'dist'
    suffix = '-test' if args.test_build else ''
    installer = f'AnY-Setup-{version}{suffix}.exe'
    names = [installer, f'AnY-Desktop-{version}-win64.zip',
             f'AnY-{version}-win64.zip', f'AnY-Member-{version}.zip', f'AnY-Portable-{version}.exe']
    for optional in (f'{installer}.blockmap', f'AnY-App-{version}.zip', f'AnY-MCP-{version}.zip'):
        if (dist / optional).is_file():
            names.append(optional)
    artifacts = [{'file': name, 'bytes': (dist / name).stat().st_size,
                  'sha256': hashlib.sha256((dist / name).read_bytes()).hexdigest()} for name in names]
    signatures = {}
    if os.name == 'nt':
        paths = ['desktop_electron/dist/win-unpacked/AnY.exe',
                  'desktop_electron/dist/win-unpacked/resources/core/AnYCore.exe']
        paths.extend((f'dist/{installer}', f'dist/AnY-Portable-{version}.exe'))
        shell = shutil.which('pwsh') or 'powershell.exe'
        quoted_paths = ','.join(f"'{path}'" for path in paths)
        script = (
            "$ErrorActionPreference='Stop'; "
            f'$rows=foreach ($p in @({quoted_paths})) {{ '
            '$s=Get-AuthenticodeSignature -LiteralPath $p; '
            '@{file=$p;status=[string]$s.Status;timestamped=[bool]$s.TimeStamperCertificate} '
            '}; ConvertTo-Json -InputObject @($rows) -Compress'
        )
        rows = json.loads(subprocess.check_output(
            [shell, '-NoProfile', '-NonInteractive', '-Command', script], cwd=ROOT, text=True))
        signatures = {row['file']: {'status': row['status'], 'timestamped': row['timestamped']} for row in rows}
        if require_signature and any(
                row['status'] != 'Valid' or not row['timestamped'] for row in rows):
            raise RuntimeError('Required release signatures are missing or invalid')
    validation = json.loads(args.validation.read_text(encoding='utf-8')) if args.validation else {}
    report = {
        'version': version,
        'built_at_utc': datetime.now(timezone.utc).isoformat(),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip()),
        'environment': {'python': sys.version.split()[0], 'os': platform.platform(),
                        'electron': json.loads((ROOT / 'desktop_electron' / 'package.json').read_text(
                            encoding='utf-8'))['devDependencies']['electron']},
        'signed': bool(signatures) and all(s['status'] == 'Valid' and s['timestamped'] for s in signatures.values()),
        'signatures': signatures,
        'validation': validation,
        'artifacts': artifacts,
    }
    (dist / f'SHA256SUMS-{version}.txt').write_text(
        ''.join(f'{a["sha256"]}  {a["file"]}\n' for a in artifacts), encoding='utf-8')
    report_path = dist / f'build-report-{version}.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(report_path)


if __name__ == '__main__':
    main()
