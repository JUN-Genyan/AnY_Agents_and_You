#!/usr/bin/env python3
"""Audit or safely clean stray temp/cache artifacts in the AnY source workspace.

Default mode is read-only (--dry-run). Pass --apply to remove clearly disposable
caches/temp files and ensure _local/ category folders exist. Never deletes user
data (data/), local archives (_local/), .git/, .worktrees/, or tracked files.
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LOCAL_CATEGORIES = (
    "notes",
    "brand",
    "prototypes",
    "ops",
    "drafts",
    "reports",
    "scratch",
)

# Paths that are always safe to remove as disposable caches/temp junk.
TEMP_PATTERNS = (
    "nul",
    ".testtmp",
    ".testtmp-*",
    ".test-tmp",
    ".test-tmp*",
    ".mypy_cache",
    ".ruff_cache",
    "__pycache__",
    "Microsoft/Windows/PowerShell/ModuleAnalysisCache",
    "supabase/.temp",
)

# Larger build outputs only removed with --clean-build.
BUILD_DIRS = (
    "build",
    # dist/ includes the verified installer. release_all.keep_local_installer owns its cleanup.
    "desktop_tauri",
    "desktop_shell",
)

# Category hints for uncategorized untracked files/dirs.
CATEGORY_HINTS = {
    "notes": ("note", "research", "friction", "review", "竞品", "推广", "演示", "试用"),
    "brand": ("brand", "logo", "icon", "sig-brand"),
    "prototypes": ("prototype", "demo", "orbit", "phase"),
    "ops": ("aws", "azure", "gcp", "cloud-debug", "support_case"),
    "drafts": ("draft", "teamwork", "superpowers", "plan", "spec"),
    "reports": ("report", "audit", "site-review", "screenshot"),
    "scratch": ("tmp", "probe", "scratch", "debug", ".log"),
}


def _long_path(path: Path) -> str:
    raw = str(path.absolute())
    if os.name == "nt" and not raw.startswith("\\\\?\\"):
        return "\\\\?\\" + raw
    return raw


def _safe_path(path: Path) -> bool:
    """Skip symlinks and Windows junctions, including intermediate components."""
    if path == ROOT or not path.is_relative_to(ROOT) or ".." in path.parts:
        return False
    while path != ROOT:
        try:
            info = os.lstat(_long_path(path))
        except OSError:
            return False
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
        path = path.parent
    return True


def _dir_size(path: Path) -> int:
    lp = _long_path(path)
    if not os.path.lexists(lp):
        return 0
    if os.path.isfile(lp):
        try:
            return os.path.getsize(lp)
        except OSError:
            return 0
    total = 0
    for dirpath, dirs, filenames in os.walk(path):
        dirs[:] = [d for d in dirs if _safe_path(Path(dirpath) / d)]
        for fn in filenames:
            try:
                item = os.lstat(os.path.join(dirpath, fn))
                if stat.S_ISREG(item.st_mode):
                    total += item.st_size
            except OSError:
                pass
    return total


def _rm_readonly(func, path, _exc):
    try:
        info = os.lstat(path)
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def _remove(path: Path) -> int:
    if not _safe_path(path) or _tracked_count(path.relative_to(ROOT).as_posix()):
        raise ValueError(f"Cleanup target changed or unsafe: {path}")
    lp = _long_path(path)
    if not os.path.lexists(lp):
        return 0
    size = _dir_size(path)
    if os.path.isdir(lp) and not os.path.islink(lp):
        shutil.rmtree(lp, onerror=_rm_readonly)
    else:
        try:
            os.chmod(lp, stat.S_IWRITE)
        except OSError:
            pass
        os.unlink(lp)
    return size


def _tracked_count(rel: str) -> int:
    res = subprocess.run(
        ["git", "-C", str(ROOT), "--literal-pathspecs", "ls-files", "--", rel],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return 1  # Fail safe: assume tracked if git cannot confirm.
    return len([line for line in res.stdout.splitlines() if line.strip()])


def _find_disposable(include_build: bool) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    seen: set[str] = set()

    def add(p: Path, reason: str) -> None:
        key = str(p).lower()
        if key in seen or not _safe_path(p):
            return
        lp = _long_path(p)
        if not os.path.lexists(lp):
            return
        rel = p.relative_to(ROOT).as_posix()
        # Never touch tracked files/dirs.
        if _tracked_count(rel) > 0:
            return
        seen.add(key)
        found.append((p, reason))

    for pat in TEMP_PATTERNS:
        if "/" in pat:
            add(ROOT / pat, "disposable temp/cache")
        else:
            for match in ROOT.glob(pat):
                add(match, "disposable temp/cache")

    if include_build:
        for rel in BUILD_DIRS:
            add(ROOT / rel, "build artifact/leftover")

    return found


def _suggest_category(rel: str) -> str:
    low = rel.lower()
    for cat, needles in CATEGORY_HINTS.items():
        if any(n in low for n in needles):
            return f"_local/{cat}/"
    return "_local/scratch/ (or commit if part of the product)"


def _find_uncategorized_untracked() -> list[str]:
    res = subprocess.run(
        ["git", "-C", str(ROOT), "status", "--porcelain", "-uall"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return []
    items: list[str] = []
    for line in res.stdout.splitlines():
        if not line.startswith("?? "):
            continue
        rel = line[3:].strip().strip('"')
        if rel.startswith("_local/") or rel.startswith(".worktrees/"):
            continue
        items.append(rel)
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Delete disposable temp/cache paths and ensure _local/ structure.",
    )
    parser.add_argument(
        "--clean-build",
        action="store_true",
        help="Also include untracked build/, desktop_tauri/, desktop_shell/. Preserve dist/ installers.",
    )
    args = parser.parse_args(argv)

    disposable = _find_disposable(include_build=args.clean_build)
    total_bytes = 0
    if disposable:
        verb = "Removing" if args.apply else "Would remove"
        print(f"=== {verb} disposable temp/cache items ===")
        for path, reason in disposable:
            rel = path.relative_to(ROOT).as_posix()
            size = _dir_size(path)
            total_bytes += size
            if args.apply:
                _remove(path)
            print(f"  {rel} ({size / 1048576:.2f} MB) [{reason}]")
        print(f"Total: {total_bytes / 1048576:.2f} MB")
    else:
        print("No disposable temp/cache items found.")

    if args.apply:
        for cat in LOCAL_CATEGORIES:
            (ROOT / "_local" / cat).mkdir(parents=True, exist_ok=True)
        print("Ensured _local/ categories:", ", ".join(LOCAL_CATEGORIES))

    uncategorized = _find_uncategorized_untracked()
    if uncategorized:
        print("\n=== Uncategorized untracked files (not auto-deleted) ===")
        for rel in uncategorized[:40]:
            print(f"  {rel} -> suggest {_suggest_category(rel)}")
        if len(uncategorized) > 40:
            print(f"  ... and {len(uncategorized) - 40} more")
    else:
        print("\nNo uncategorized untracked files found.")

    if not args.apply and disposable:
        print("\nDry-run only. Re-run with --apply to clean disposable items.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
