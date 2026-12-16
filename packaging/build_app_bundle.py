"""Build a deterministic, checksummed AnY-App-<version>.zip incremental bundle."""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

_FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
_CLI_ARCHIVE_INPUTS = (
    "bridge",
    "static",
    "index.html",
    "packaging/member-readme.md",
    "packaging/start-member.command",
    "packaging/start-member.bat",
    "LICENSE",
)


def _read_version_meta(version_file: Path) -> tuple[str, int, int]:
    tree = ast.parse(version_file.read_text(encoding="utf-8"))
    values: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in ("VERSION", "API_REVISION", "RUNTIME_ABI"):
                    if isinstance(node.value, ast.Constant):
                        values[target.id] = node.value.value
    version = str(values.get("VERSION") or "").strip()
    api_revision = values.get("API_REVISION")
    runtime_abi = values.get("RUNTIME_ABI")
    if not version or type(api_revision) is not int or type(runtime_abi) is not int:
        raise RuntimeError("bridge/version.py 缺少 VERSION / API_REVISION / RUNTIME_ABI")
    return version, api_revision, runtime_abi


def _build_member_zip_bytes(root: Path) -> bytes:
    sources: list[tuple[Path, str]] = [
        (p, "bridge/" + p.relative_to(root / "bridge").as_posix())
        for p in sorted((root / "bridge").glob("*.py"))
    ]
    sources += [(p, "bridge/pal/" + p.name) for p in sorted((root / "bridge" / "pal").glob("*.py"))]
    sources += [(p, "bridge/routes/" + p.name) for p in sorted((root / "bridge" / "routes").glob("*.py"))]
    sources += [(p, "bridge/presets/" + p.name) for p in sorted((root / "bridge" / "presets").glob("*.json"))]
    sources += [(p, "bridge/catalog/" + p.name) for p in sorted((root / "bridge" / "catalog").glob("*.json"))]
    sources += [
        (root / "LICENSE", "LICENSE"),
        (root / "packaging" / "member-readme.md", "README.md"),
        (root / "packaging" / "start-member.command", "start-member.command"),
        (root / "packaging" / "start-member.bat", "start-member.bat"),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for source, name in sources:
            info = zipfile.ZipInfo(name, date_time=_FIXED_ZIP_TIME)
            info.create_system = 3
            info.external_attr = (0o100755 if name.endswith(".command") else 0o100644) << 16
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def _materialize_source_ref(root: Path, source_ref: str, dest: Path) -> None:
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", source_ref + "^{commit}"],
        cwd=root,
        text=True,
    ).strip()
    archive = subprocess.check_output(
        ["git", "archive", "--format=tar", commit, "--", *_CLI_ARCHIVE_INPUTS],
        cwd=root,
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
        for member in stream:
            if member.isdir():
                continue
            name = PurePosixPath(member.name)
            if not member.isfile() or name.is_absolute() or ".." in name.parts:
                raise ValueError(f"Unexpected archive entry: {member.name}")
            target = dest.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = stream.extractfile(member)
            assert extracted is not None
            target.write_bytes(extracted.read())


def _collect_bundle_files(source_root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    index_file = source_root / "index.html"
    if not index_file.is_file():
        raise FileNotFoundError(f"缺少 index.html: {index_file}")
    files["index.html"] = index_file.read_bytes()

    for path in sorted((source_root / "static").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(source_root).as_posix()
        if rel == "static/member-connector.zip":
            continue
        files[rel] = path.read_bytes()
    files["static/member-connector.zip"] = _build_member_zip_bytes(source_root)

    for path in sorted((source_root / "bridge").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix in (".pyc", ".pyo"):
            continue
        rel = path.relative_to(source_root).as_posix()
        files[rel] = path.read_bytes()
    return files


def build_bundle(
    root: Path | None = None,
    output_dir: Path | None = None,
    *,
    source_ref: str | None = None,
) -> dict[str, Any]:
    """Build AnY-App-<version>.zip deterministically into output_dir."""
    repo_root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    out_dir = Path(output_dir or (repo_root / "dist")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if source_ref:
        with tempfile.TemporaryDirectory(prefix="any-bundle-src-") as tmp:
            clean = Path(tmp)
            _materialize_source_ref(repo_root, source_ref, clean)
            return _write_bundle(clean, out_dir)
    return _write_bundle(repo_root, out_dir)


def _write_bundle(source_root: Path, out_dir: Path) -> dict[str, Any]:
    version, api_revision, runtime_abi = _read_version_meta(source_root / "bridge" / "version.py")
    files = _collect_bundle_files(source_root)
    meta = {
        "app": "AnY",
        "version": version,
        "api_revision": api_revision,
        "runtime_abi": runtime_abi,
    }
    files["BUNDLE.json"] = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    checksums = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    files["CHECKSUMS.json"] = (json.dumps(checksums, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    target = out_dir / f"AnY-App-{version}.zip"
    tmp_path = out_dir / f".{target.name}.tmp"
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in sorted(files.items()):
                info = zipfile.ZipInfo(name, date_time=_FIXED_ZIP_TIME)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(tmp_path, "r") as check:
            if check.testzip() is not None:
                raise RuntimeError("生成的 AnY-App 压缩包损坏")
        tmp_path.replace(target)
    finally:
        tmp_path.unlink(missing_ok=True)

    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    (out_dir / f"{target.name}.sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    return {
        "path": target,
        "version": version,
        "api_revision": api_revision,
        "runtime_abi": runtime_abi,
        "sha256": digest,
        "size": len(raw),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--source-ref")
    args = parser.parse_args()
    result = build_bundle(output_dir=args.output_dir, source_ref=args.source_ref)
    print(result["path"])


if __name__ == "__main__":
    main()
