"""Verify bridge/ stdlib imports and enforce RUNTIME_ABI bumps when shell/booter files change."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import runpy
import sys
from pathlib import Path

_EXTRA_STDLIB = frozenset({
    "winreg",
    "msvcrt",
    "fcntl",
    "termios",
    "pty",
    "pwd",
    "grp",
    "resource",
    "_winapi",
})
_CLI_ONLY_FILES = frozenset({
    "terminal.py",
    "terminal_appearance.py",
    "terminal_commands.py",
    "terminal_device_center.py",
    "terminal_modals.py",
    "terminal_pickers.py",
    "terminal_settings.py",
    "terminal_widgets.py",
    "terminal_account.py",
    "terminal_brand.py",
    "terminal_input.py",
})
_CLI_ONLY_PACKAGES = frozenset({"textual", "rich"})

_SHELL_ABI_STATIC = (
    "bridge_boot.py",
    "roundtable.py",
    "desktop_electron/core.cjs",
    "desktop_electron/main.cjs",
    "desktop_electron/preload.cjs",
    "desktop_electron/protocol.cjs",
    "desktop_electron/package-desktop.cjs",
    "desktop_electron/startup-fallback.html",
)


def _hash_normalized(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def shell_abi_files(repo: Path) -> dict[str, str]:
    files: list[Path] = []
    for rel in _SHELL_ABI_STATIC:
        candidate = repo / rel
        if candidate.is_file():
            files.append(candidate)
    renderer_dir = repo / "desktop_electron" / "renderer"
    if renderer_dir.is_dir():
        files.extend(sorted(p for p in renderer_dir.rglob("*") if p.is_file()))
    return {
        file_path.relative_to(repo).as_posix(): _hash_normalized(file_path)
        for file_path in sorted(files)
    }


def _read_runtime_abi(repo: Path) -> int:
    meta = runpy.run_path(str(repo / "bridge" / "version.py"))
    return int(meta.get("RUNTIME_ABI", 1))


def _read_published_abi(repo: Path) -> int | None:
    manifest = repo / "website" / "update.json"
    if not manifest.is_file():
        return None
    data = json.loads(manifest.read_text(encoding="utf-8"))
    raw = data.get("runtime_abi")
    return int(raw) if isinstance(raw, int) else None


def check_shell_abi(root: Path | None = None) -> list[str]:
    repo = Path(root or Path(__file__).resolve().parents[1]).resolve()
    lock_path = repo / "packaging" / "runtime_abi_lock.json"
    if not lock_path.is_file():
        return []
    errors: list[str] = []
    runtime_abi = _read_runtime_abi(repo)
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("runtime_abi") != runtime_abi:
        errors.append(
            f"packaging/runtime_abi_lock.json runtime_abi={lock.get('runtime_abi')!r} "
            f"does not match bridge/version.py RUNTIME_ABI={runtime_abi!r}"
        )
    actual = shell_abi_files(repo)
    expected = lock.get("files") or {}
    if actual != expected:
        changed = sorted(set(actual) ^ set(expected)) + sorted(
            k for k in set(actual) & set(expected) if actual[k] != expected[k]
        )
        errors.append(
            "桌面壳或冻结启动器文件已变更（"
            + ", ".join(changed)
            + "）：请确保递增 bridge/version.py 中的 RUNTIME_ABI 超过已发布版本，"
            + "并运行 python packaging/check_runtime_abi.py --update-abi-lock。"
        )
    return errors


def update_abi_lock(root: Path | None = None) -> Path:
    repo = Path(root or Path(__file__).resolve().parents[1]).resolve()
    runtime_abi = _read_runtime_abi(repo)
    published_abi = _read_published_abi(repo)
    if published_abi is not None and runtime_abi <= published_abi:
        raise SystemExit(
            f"Refusing to update runtime_abi_lock.json: RUNTIME_ABI ({runtime_abi}) "
            f"must exceed published website/update.json runtime_abi ({published_abi})."
        )
    lock_path = repo / "packaging" / "runtime_abi_lock.json"
    payload = {
        "runtime_abi": runtime_abi,
        "files": shell_abi_files(repo),
    }
    lock_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return lock_path


def check_tree(root: Path | None = None) -> list[str]:
    repo = Path(root or Path(__file__).resolve().parents[1]).resolve()
    allowed = set(sys.stdlib_module_names) | _EXTRA_STDLIB | {"bridge", "bridge_boot"}
    errors: list[str] = []

    files: list[Path] = []
    boot_file = repo / "bridge_boot.py"
    if boot_file.is_file():
        files.append(boot_file)
    bridge_dir = repo / "bridge"
    if bridge_dir.is_dir():
        files.extend(sorted(bridge_dir.rglob("*.py")))

    for file_path in files:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        file_allowed = allowed | (_CLI_ONLY_PACKAGES if file_path.name in _CLI_ONLY_FILES else set())
        if file_path.name == "terminal_qr.py":
            file_allowed = file_allowed | {"qrcode"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top not in file_allowed:
                        errors.append(f"{file_path.relative_to(repo)}:{node.lineno} imports non-stdlib '{alias.name}'")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    continue
                if node.module:
                    top = node.module.split(".", 1)[0]
                    if top not in file_allowed:
                        errors.append(f"{file_path.relative_to(repo)}:{node.lineno} imports non-stdlib '{node.module}'")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-abi-lock", action="store_true", help="Refresh packaging/runtime_abi_lock.json")
    args = parser.parse_args(argv)
    if args.update_abi_lock:
        path = update_abi_lock()
        print(f"Updated {path}")
        return 0
    errors = check_tree() + check_shell_abi()
    for line in errors:
        print(line, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
