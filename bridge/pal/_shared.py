"""Shared helpers for AnY Platform Abstraction Layer."""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
import tempfile

_DEFAULT_WHICH = shutil.which
_DIR_INDEX_LOCK = threading.Lock()
_DIR_INDEX: dict[str, tuple[float, dict[str, str]]] = {}
_DIR_INDEX_TTL = 10.0


def _dir_files(directory: str) -> dict[str, str] | None:
    """Return {normcase_name: actual_name} for files in directory, cached for 10s."""
    key = os.path.normcase(os.path.normpath(directory))
    now = time.monotonic()
    with _DIR_INDEX_LOCK:
        hit = _DIR_INDEX.get(key)
        if hit is not None and now - hit[0] < _DIR_INDEX_TTL:
            return hit[1]
    try:
        entries: dict[str, str] = {}
        with os.scandir(directory) as it:
            for entry in it:
                name = entry.name
                entries[os.path.normcase(name)] = name
    except OSError:
        entries = {}
    with _DIR_INDEX_LOCK:
        if len(_DIR_INDEX) >= 512:
            _DIR_INDEX.clear()
        _DIR_INDEX[key] = (now, entries)
    return entries


def is_writable_dir_target(target_dir: Path) -> bool:
    """Check whether target_dir (or its nearest existing ancestor) can be written to."""
    probe_dir = target_dir
    while not probe_dir.exists():
        parent = probe_dir.parent
        if parent == probe_dir:
            return False
        probe_dir = parent
    if not probe_dir.is_dir():
        return False
    try:
        with tempfile.NamedTemporaryFile(prefix=".any-write-probe-", dir=probe_dir, delete=True):
            return True
    except OSError:
        return False


def common_dot_dirs(home: str) -> list[str]:
    return [
        os.path.join(home, ".gemini", "bin"),
        os.path.join(home, ".local", "bin"),
        os.path.join(home, ".cargo", "bin"),
        os.path.join(home, ".bun", "bin"),
        os.path.join(home, ".opencode", "bin"),
        os.path.join(home, ".cursor", "bin"),
    ]


def find_command_with_dirs(
    name: str,
    dir_provider: Callable[[str], list[str]],
    extra_paths: Sequence[str] | None = None,
) -> str | None:
    cleaned_name = str(name or "").strip().strip("\"'")
    expanded_name = os.path.expandvars(os.path.expanduser(cleaned_name))
    if not expanded_name:
        return None
    if os.path.dirname(expanded_name) and os.path.isfile(expanded_name):
        return expanded_name
    home = os.path.expanduser("~")
    raw_entries = [os.environ.get("PATH", ""), *dir_provider(home)]
    for path_item in extra_paths or ():
        cleaned_item = str(path_item or "").strip().strip("\"'")
        if not cleaned_item:
            continue
        exp = os.path.expandvars(os.path.expanduser(cleaned_item))
        if os.path.isfile(exp):
            return exp
        if os.path.isdir(exp):
            raw_entries.append(exp)
    # Deduplicate overlapping PATH / registry directories to avoid scanning each folder twice.
    seen: set[str] = set()
    deduped: list[str] = []
    for chunk in raw_entries:
        if not chunk:
            continue
        for entry in str(chunk).split(os.pathsep):
            item = entry.strip().strip('"')
            if not item:
                continue
            norm = os.path.normcase(os.path.normpath(item))
            if norm not in seen:
                seen.add(norm)
                deduped.append(item)
    if shutil.which is not _DEFAULT_WHICH:
        return shutil.which(expanded_name, path=os.pathsep.join(deduped))
    # Fast path: index each PATH directory once via os.scandir (10s TTL) to avoid
    # O(dirs * PATHEXT * queries) stat storms during registry.load() / discovery.scan().
    if sys.platform == "win32":
        pathext_raw = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
        exts = [ext.lower() for ext in pathext_raw.split(os.pathsep) if ext]
        lower_cmd = os.path.normcase(expanded_name)
        has_ext = any(lower_cmd.endswith(ext) for ext in exts)
        candidates = [lower_cmd] if has_ext else [lower_cmd, *(lower_cmd + ext for ext in exts)]
    else:
        candidates = [os.path.normcase(expanded_name)]
    for directory in deduped:
        files = _dir_files(directory)
        if not files:
            continue
        for cand in candidates:
            actual = files.get(cand)
            if not actual:
                continue
            full = os.path.join(directory, actual)
            if os.path.isfile(full) and os.access(full, os.F_OK | os.X_OK):
                return full
    return None
