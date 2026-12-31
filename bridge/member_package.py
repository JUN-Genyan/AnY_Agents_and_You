"""Build a source-only member bundle, never including runtime data or keys."""
from pathlib import Path
import threading
import zipfile

LOCK = threading.Lock()
_SKIP_PARTS = frozenset({"__pycache__", "node_modules", "receipts"})
_SKIP_FILES = frozenset({"config.json"})


def collect_sources(root: Path) -> list[tuple[Path, str]]:
    sources: list[tuple[Path, str]] = [
        (p, "bridge/" + p.relative_to(root / "bridge").as_posix())
        for p in sorted((root / "bridge").glob("*.py"))
    ]
    sources += [(p, "bridge/pal/" + p.name) for p in sorted((root / "bridge" / "pal").glob("*.py"))]
    sources += [(p, "bridge/routes/" + p.name) for p in sorted((root / "bridge" / "routes").glob("*.py"))]
    sources += [(p, "bridge/presets/" + p.name) for p in sorted((root / "bridge" / "presets").glob("*.json"))]
    sources += [(p, "bridge/catalog/" + p.name) for p in sorted((root / "bridge" / "catalog").glob("*.json"))]
    for extra_dir in ("plugins", "harness-mods"):
        base = root / extra_dir
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if not p.is_file():
                    continue
                rel_parts = p.relative_to(base).parts
                if any(part in _SKIP_PARTS for part in rel_parts) or p.name in _SKIP_FILES:
                    continue
                sources.append((p, extra_dir + "/" + p.relative_to(base).as_posix()))
    sources += [
        (root / "LICENSE", "LICENSE"),
        (root / "packaging" / "member-readme.md", "README.md"),
        (root / "packaging" / "start-member.command", "start-member.command"),
        (root / "packaging" / "start-member.bat", "start-member.bat"),
    ]
    return sources


def build(root=None):
    root = Path(root or Path(__file__).resolve().parents[1])
    target = root / "static" / "member-connector.zip"
    with LOCK:
        sources = collect_sources(root)
        temp = target.with_suffix('.zip.tmp')
        try:
            with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED) as archive:
                for source, name in sources:
                    info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = (0o100755 if name.endswith('.command') else 0o100644) << 16
                    archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            temp.replace(target)
        finally:
            if temp.exists():
                temp.unlink()
    return target


if __name__ == '__main__':
    print(build())
