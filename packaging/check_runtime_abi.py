"""Verify bridge/ and bridge_boot.py only import frozen stdlib modules (unless CLI-only)."""
from __future__ import annotations

import ast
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
    "terminal_commands.py",
    "terminal_modals.py",
    "terminal_widgets.py",
    "terminal_account.py",
    "terminal_brand.py",
    "terminal_input.py",
})
_CLI_ONLY_PACKAGES = frozenset({"textual", "rich"})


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


def main() -> int:
    errors = check_tree()
    for line in errors:
        print(line, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
