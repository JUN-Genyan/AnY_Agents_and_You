"""Generate the official update manifest from built Windows and bundle artifacts."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import tomllib
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DOWNLOAD_ROOT = 'https://jun-genyan.github.io/AnY_Agents_and_You/downloads/'


def _read_version_meta(root: Path) -> tuple[str, int, int]:
    pyproject = root / 'pyproject.toml'
    version = tomllib.loads(pyproject.read_text(encoding='utf-8'))['project']['version']
    api_revision = 3
    runtime_abi = 1
    version_py = root / 'bridge' / 'version.py'
    if version_py.is_file():
        tree = ast.parse(version_py.read_text(encoding='utf-8'))
        py_version = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                        if target.id == 'VERSION' and isinstance(node.value.value, str):
                            py_version = node.value.value
                        elif target.id == 'API_REVISION' and isinstance(node.value.value, int):
                            api_revision = int(node.value.value)
                        elif target.id == 'RUNTIME_ABI' and isinstance(node.value.value, int):
                            runtime_abi = int(node.value.value)
        if py_version is not None and py_version != version:
            raise RuntimeError(f'pyproject.toml ({version}) 与 bridge/version.py ({py_version}) 版本不一致')
    return version, api_revision, runtime_abi


def _file_entry(path: Path, version: str) -> dict[str, Any]:
    data = path.read_bytes()
    return {
        'version': version,
        'url': DOWNLOAD_ROOT + path.name,
        'sha256': hashlib.sha256(data).hexdigest(),
        'size': len(data),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--notes', default='修复问题并改进使用体验。')
    parser.add_argument('--bundle-only', action='store_true', help='Update only the bundle section while preserving base installer metadata.')
    args = parser.parse_args()

    version, api_revision, runtime_abi = _read_version_meta(ROOT)
    output = ROOT / 'website' / 'update.json'
    bundle_path = ROOT / 'dist' / f'AnY-App-{version}.zip'

    if args.bundle_only:
        if not output.is_file():
            raise FileNotFoundError(f'缺少基础清单 {output}，无法执行 --bundle-only')
        if not bundle_path.is_file():
            raise FileNotFoundError(f'缺少业务包 {bundle_path}')
        result = json.loads(output.read_text(encoding='utf-8'))
        base_abi = result.get('runtime_abi')
        if base_abi is not None and int(base_abi) != runtime_abi:
            raise RuntimeError(f'当前 RUNTIME_ABI={runtime_abi} 与基础清单 runtime_abi={base_abi} 不一致，需发布完整安装包。')
        bundle_entry = _file_entry(bundle_path, version)
        bundle_entry.update(api_revision=api_revision, runtime_abi=runtime_abi, notes=args.notes[:1000])
        result['bundle'] = bundle_entry
    else:
        installer = ROOT / 'dist' / f'AnY-Setup-{version}.exe'
        data = installer.read_bytes()
        result = {
            'app': 'AnY',
            'version': version,
            'url': DOWNLOAD_ROOT + installer.name,
            'sha256': hashlib.sha256(data).hexdigest(),
            'size': len(data),
            'notes': args.notes[:1000],
        }
        if (ROOT / 'bridge' / 'version.py').is_file():
            result['runtime_abi'] = runtime_abi
        blockmap_path = ROOT / 'dist' / f'{installer.name}.blockmap'
        if blockmap_path.is_file():
            result['blockmap'] = _file_entry(blockmap_path, version)
        portable_path = ROOT / 'dist' / f'AnY-Portable-{version}.exe'
        if portable_path.is_file():
            result['portable'] = _file_entry(portable_path, version)
        if bundle_path.is_file():
            bundle_entry = _file_entry(bundle_path, version)
            bundle_entry.update(api_revision=api_revision, runtime_abi=runtime_abi, notes=args.notes[:1000])
            result['bundle'] = bundle_entry

    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
