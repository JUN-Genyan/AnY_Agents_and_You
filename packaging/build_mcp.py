"""Package the existing stdio bridge as a standalone Python zipapp."""

import argparse
import io
from pathlib import Path
import tomllib
import zipfile


ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SOURCES = (
    "bridge/__init__.py",
    "bridge/mcp_stdio.py",
    "bridge/common.py",
    "bridge/pal/__init__.py",
    "bridge/pal/_shared.py",
    "bridge/pal/_posix.py",
    "bridge/pal/_win32.py",
)


def _write(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    # ZipInfo defaults to a fixed epoch. Ignore checkout timestamps and host permissions.
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def build(output_dir: Path) -> Path:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    executable = io.BytesIO()
    with zipfile.ZipFile(executable, "w", zipfile.ZIP_DEFLATED) as app:
        _write(app, "__main__.py", b"from bridge.mcp_stdio import main\nraise SystemExit(main())\n")
        for source in BRIDGE_SOURCES:
            _write(app, source, (ROOT / source).read_bytes())
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"AnY-MCP-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        _write(bundle, "any-mcp.pyz", executable.getvalue())
        _write(bundle, "README.md", (ROOT / "website" / "mcp-setup.md").read_bytes())
        _write(bundle, "LICENSE", (ROOT / "LICENSE").read_bytes())
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    print(build(parser.parse_args().output_dir))
