"""Generate a gzip-compressed JSON blockmap alongside an installer artifact."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def _load_blockmap_module():
    spec = importlib.util.spec_from_file_location('any_blockmap', ROOT / 'bridge' / 'blockmap.py')
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules['any_blockmap'] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path, help='Installer or DMG file path')
    parser.add_argument('--output', type=Path, help='Output .blockmap path (defaults to <target>.blockmap)')
    parser.add_argument('--chunk-size', type=int, default=65536, help='Chunk size in bytes (default: 65536)')
    args = parser.parse_args(argv)

    target = args.target.resolve()
    if not target.is_file():
        print(f'File not found: {target}', file=sys.stderr)
        return 1
    output = args.output.resolve() if args.output else target.with_name(target.name + '.blockmap')

    blockmap_mod = _load_blockmap_module()
    blob = blockmap_mod.build_blockmap(target, chunk_size=args.chunk_size)
    output.write_bytes(blob)
    sha = hashlib.sha256(blob).hexdigest()
    print(f'{output} ({len(blob)} bytes, sha256={sha})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
