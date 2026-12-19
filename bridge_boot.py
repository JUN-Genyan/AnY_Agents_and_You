"""Pure-stdlib bootloader for verified incremental AnY app bundles."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from collections.abc import Mapping, MutableMapping
from pathlib import Path, PurePosixPath
from typing import Any

_SAFE_GEN_DIR_RE = re.compile(r"^release-[0-9A-Za-z._-]+$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CHUNK_SIZE = 128 * 1024
_MAX_PENDING_ATTEMPTS = 2
_BOOT_HEALTHY = False


def _is_msix_runtime(executable: str, environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    if (env.get("ANY_DISTRIBUTION_CHANNEL") or "").strip().lower() == "microsoft_store":
        return True
    exe_str = str(executable or "")
    if "\\windowsapps\\" in exe_str.replace("/", "\\").lower():
        return True
    try:
        core = Path(exe_str).resolve()
        if core.parent.name.lower() == "core" and core.parent.parent.name.lower() == "resources":
            meta_path = core.parent.parent / "distribution.json"
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and (
                    meta.get("format") == "msix" or meta.get("channel") == "microsoft_store"
                ):
                    return True
    except (OSError, ValueError):
        pass
    return False


def resolve_data_dir(
    frozen: bool,
    executable: str,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Resolve the active AnY data directory before bridge.common is imported."""
    env = os.environ if environ is None else environ
    override = (env.get("ROUNDTABLE_LOG_DIR") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if not frozen:
        return Path(__file__).resolve().parent / "data"
    exe = Path(executable).resolve()
    if sys.platform == "darwin":
        support = Path.home() / "Library" / "Application Support"
        mac_data = support / "AnY"
        legacy_mac = support / "Cojam"
        return legacy_mac if (not mac_data.exists() and legacy_mac.exists()) else mac_data
    if exe.parent.name.lower() == "core" and exe.parent.parent.name.lower() == "resources":
        return (exe.parent.parent.parent / "data").resolve()
    return (exe.parent / "data").resolve()


def _version_key(raw: Any) -> tuple[int, ...] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    parts = text.split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _is_newer_version(candidate: Any, base_version: str | None) -> bool:
    if not base_version:
        return True
    cand_key = _version_key(candidate)
    base_key = _version_key(base_version)
    if cand_key is None or base_key is None:
        return False
    return cand_key > base_key


def read_base_runtime_info(
    frozen: bool,
    *,
    meipass: str | None = None,
    root_dir: Path | None = None,
) -> tuple[int, str]:
    """Read (RUNTIME_ABI, VERSION) from the frozen base or repo without leaving bridge.* in sys.modules."""
    base = Path(meipass) if (frozen and meipass) else (root_dir or Path(__file__).resolve().parent)
    version_file = base / "bridge" / "version.py"
    if version_file.is_file():
        try:
            tree = ast.parse(version_file.read_text(encoding="utf-8"))
            abi_val: int | None = None
            ver_val = ""
            for node in tree.body:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                            if target.id == "RUNTIME_ABI" and isinstance(node.value.value, int):
                                abi_val = int(node.value.value)
                            elif target.id == "VERSION" and isinstance(node.value.value, str):
                                ver_val = str(node.value.value).strip()
            if abi_val is not None:
                return abi_val, ver_val
        except (OSError, SyntaxError, ValueError):
            pass
    if frozen:
        try:
            import bridge.version as base_version

            abi = getattr(base_version, "RUNTIME_ABI", 1)
            ver = getattr(base_version, "VERSION", "")
            return (int(abi) if isinstance(abi, int) else 1), (str(ver).strip() if isinstance(ver, str) else "")
        except Exception:
            return 1, ""
        finally:
            sys.modules.pop("bridge.version", None)
            sys.modules.pop("bridge", None)
    return 1, ""


def read_base_runtime_abi(
    frozen: bool,
    *,
    meipass: str | None = None,
    root_dir: Path | None = None,
) -> int:
    """Read RUNTIME_ABI from the frozen base or repo without leaving bridge.* in sys.modules."""
    return read_base_runtime_info(frozen, meipass=meipass, root_dir=root_dir)[0]


def read_state(app_dir: Path) -> dict[str, Any]:
    """Read <data>/app/state.json safely, returning an empty dict on error."""
    state_path = app_dir / "state.json"
    if not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state_atomic(app_dir: Path, state: dict[str, Any]) -> None:
    """Atomically persist <data>/app/state.json."""
    app_dir.mkdir(parents=True, exist_ok=True)
    state_path = app_dir / "state.json"
    payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=app_dir)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(10):
            try:
                tmp_path.replace(state_path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(.01 * (attempt + 1))
    finally:
        tmp_path.unlink(missing_ok=True)


def _is_safe_rel_path(rel: str) -> PurePosixPath | None:
    if not isinstance(rel, str) or not rel or "\\" in rel or ":" in rel or rel.startswith("/"):
        return None
    posix = PurePosixPath(rel)
    if posix.is_absolute() or ".." in posix.parts or not posix.parts:
        return None
    return posix


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _is_link(path: Path) -> bool:
    # Include Windows junctions on Python 3.11 (before Path.is_junction).
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def verify_generation(
    gen_dir: Path,
    expected_sha256: str,
    base_runtime_abi: int,
    *,
    base_version: str | None = None,
) -> dict[str, Any]:
    """Verify .complete, BUNDLE.json, and all CHECKSUMS.json entries for a bundle generation."""
    if not gen_dir.is_dir() or _is_link(gen_dir):
        raise ValueError("热更目录不存在或无效")
    expected_hex = str(expected_sha256 or "").strip().lower()
    if not _SHA256_RE.fullmatch(expected_hex):
        raise ValueError("热更包 SHA-256 格式无效")

    complete_path = gen_dir / ".complete"
    if not complete_path.is_file() or complete_path.is_symlink():
        raise ValueError("热更目录缺少 .complete 标记")
    recorded_sha = complete_path.read_text(encoding="utf-8", errors="replace").strip().lower()
    if recorded_sha != expected_hex:
        raise ValueError("热更目录 .complete 校验不匹配")

    bundle_path = gen_dir / "BUNDLE.json"
    checksums_path = gen_dir / "CHECKSUMS.json"
    if not bundle_path.is_file() or bundle_path.is_symlink():
        raise ValueError("热更目录缺少 BUNDLE.json")
    if not checksums_path.is_file() or checksums_path.is_symlink():
        raise ValueError("热更目录缺少 CHECKSUMS.json")

    meta = json.loads(bundle_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict) or meta.get("app") != "AnY":
        raise ValueError("BUNDLE.json 标识无效")
    if meta.get("runtime_abi") != base_runtime_abi:
        raise ValueError("BUNDLE.json runtime_abi 与底座不兼容")
    version = str(meta.get("version") or "").strip()
    api_revision = meta.get("api_revision")
    if not version or type(api_revision) is not int or api_revision < 1:
        raise ValueError("BUNDLE.json 版本信息无效")
    if not _is_newer_version(version, base_version):
        raise ValueError("BUNDLE.json 版本不高于当前底座")

    checksums = json.loads(checksums_path.read_text(encoding="utf-8"))
    if not isinstance(checksums, dict) or not checksums:
        raise ValueError("CHECKSUMS.json 格式无效")
    for required in ("BUNDLE.json", "index.html", "bridge/version.py"):
        if required not in checksums:
            raise ValueError(f"CHECKSUMS.json 缺少关键条目: {required}")

    allowed = set(checksums) | {".complete", "CHECKSUMS.json"}
    pending = [gen_dir]
    while pending:
        for entry in pending.pop().iterdir():
            if _is_link(entry):
                raise ValueError(f"热更目录含链接: {entry.name}")
            if entry.is_dir():
                pending.append(entry)
            elif not entry.is_file() or entry.relative_to(gen_dir).as_posix() not in allowed:
                raise ValueError(f"热更目录含未登记文件: {entry.name}")

    gen_root = gen_dir.resolve()
    for rel, digest in checksums.items():
        posix = _is_safe_rel_path(rel)
        if posix is None or rel in (".complete", "CHECKSUMS.json"):
            raise ValueError(f"CHECKSUMS.json 含非法路径: {rel}")
        expected_file_sha = str(digest or "").strip().lower()
        if not _SHA256_RE.fullmatch(expected_file_sha):
            raise ValueError(f"CHECKSUMS.json 哈希无效: {rel}")
        target = gen_dir.joinpath(*posix.parts)
        if not target.is_file() or target.is_symlink():
            raise ValueError(f"热更文件缺失或非法: {rel}")
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(gen_root):
            raise ValueError(f"热更文件越界或含符号链接目录: {rel}")
        if _sha256_file(resolved_target) != expected_file_sha:
            raise ValueError(f"热更文件校验失败: {rel}")

    return meta


def _safe_attempts(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _valid_entry_dir(app_dir: Path, entry: Any) -> Path | None:
    if not isinstance(entry, dict):
        return None
    name = str(entry.get("dir") or "")
    if not _SAFE_GEN_DIR_RE.fullmatch(name):
        return None
    return app_dir.resolve() / name  # Keep the leaf intact for the link check.


def _entry_matches_base(entry: Any, base_runtime_abi: int, base_version: str | None = None) -> bool:
    return (
        isinstance(entry, dict)
        and entry.get("runtime_abi") == base_runtime_abi
        and _is_newer_version(entry.get("version"), base_version)
    )


def _rollback_state(
    state: dict[str, Any],
    app_dir: Path,
    base_runtime_abi: int,
    base_version: str | None = None,
) -> dict[str, Any]:
    prev = state.get("previous")
    next_state = dict(state)
    next_state["pending"] = None
    if _entry_matches_base(prev, base_runtime_abi, base_version):
        next_state["active"] = prev
        next_state["previous"] = None
    else:
        next_state["active"] = None
        next_state["previous"] = None
    write_state_atomic(app_dir, next_state)
    return next_state


def activate_bundle(
    frozen: bool,
    executable: str,
    base_runtime_abi: int,
    environ: MutableMapping[str, str] | None = None,
    sys_path: list[str] | None = None,
    *,
    base_version: str | None = None,
    track_pending: bool = True,
) -> Path | None:
    """Validate and activate the current bundle generation before bridge.* is imported."""
    env = os.environ if environ is None else environ
    path_list = sys.path if sys_path is None else sys_path
    # Never trust a bundle path inherited from a parent/updater process; only set it if
    # this process actually verifies and activates a generation below.
    env.pop("ANY_ACTIVE_BUNDLE_DIR", None)
    if not frozen or _is_msix_runtime(executable, env):
        return None

    data_dir = resolve_data_dir(frozen, executable, env)
    app_dir = data_dir / "app"
    state = read_state(app_dir)
    active = state.get("active")
    if not isinstance(active, dict):
        return None

    if not _entry_matches_base(active, base_runtime_abi, base_version):
        prev = state.get("previous")
        candidate = prev if _entry_matches_base(prev, base_runtime_abi, base_version) else None
        cleaned = {
            "active": candidate,
            "previous": None,
            "pending": None,
        }
        try:
            write_state_atomic(app_dir, cleaned)
        except OSError:
            pass
        state = cleaned
        active = state.get("active")
        if not isinstance(active, dict):
            return None

    pending = state.get("pending")
    if isinstance(pending, dict) and pending.get("dir") == active.get("dir"):
        attempts = _safe_attempts(pending.get("attempts"))
        if attempts >= _MAX_PENDING_ATTEMPTS:
            state = _rollback_state(state, app_dir, base_runtime_abi, base_version)
            active = state.get("active")
            if not isinstance(active, dict):
                return None

    for _attempt in range(2):
        active = state.get("active")
        if not isinstance(active, dict):
            return None
        gen_dir = _valid_entry_dir(app_dir, active)
        try:
            if gen_dir is None:
                raise ValueError("热更目录名无效")
            verify_generation(gen_dir, str(active.get("sha256") or ""), base_runtime_abi, base_version=base_version)
        except (OSError, ValueError):
            state = _rollback_state(state, app_dir, base_runtime_abi, base_version)
            continue

        pending = state.get("pending")
        if track_pending and isinstance(pending, dict) and pending.get("dir") == active.get("dir"):
            updated = dict(state)
            updated["pending"] = {"dir": active["dir"], "attempts": _safe_attempts(pending.get("attempts")) + 1}
            try:
                write_state_atomic(app_dir, updated)
            except OSError:
                pass

        resolved_str = str(gen_dir)
        while resolved_str in path_list:
            path_list.remove(resolved_str)
        if path_list is sys.path:
            sys.dont_write_bytecode = True  # Never add unlisted .pyc files to a verified generation.
        path_list.insert(0, resolved_str)
        env["ANY_ACTIVE_BUNDLE_DIR"] = resolved_str
        return gen_dir
    return None


def mark_bundle_healthy(data_dir: Path | None = None) -> None:
    """Clear pending state once the core server binds successfully, and prune stale generations."""
    global _BOOT_HEALTHY
    _BOOT_HEALTHY = True
    root_data = data_dir if data_dir is not None else resolve_data_dir(
        getattr(sys, "frozen", False), sys.executable
    )
    app_dir = Path(root_data) / "app"
    if not app_dir.is_dir():
        return
    state = read_state(app_dir)
    if not state:
        return
    if state.get("pending") is not None:
        updated = dict(state)
        updated["pending"] = None
        try:
            write_state_atomic(app_dir, updated)
            state = updated
        except OSError:
            pass

    keep: set[str] = set()
    for key in ("active", "previous"):
        entry = state.get(key)
        if isinstance(entry, dict) and isinstance(entry.get("dir"), str):
            keep.add(entry["dir"])
    for child in app_dir.glob("release-*"):
        if child.is_dir() and child.name not in keep:
            shutil.rmtree(child, ignore_errors=True)


def is_boot_healthy() -> bool:
    return _BOOT_HEALTHY


def rollback_active_bundle(data_dir: Path | None = None, base_runtime_abi: int | None = None) -> bool:
    """Revert active bundle to previous when startup fails before mark_bundle_healthy()."""
    frozen = getattr(sys, "frozen", False)
    if data_dir is None and not frozen:
        return False
    root_data = data_dir if data_dir is not None else resolve_data_dir(frozen, sys.executable)
    app_dir = Path(root_data) / "app"
    state = read_state(app_dir)
    pending = state.get("pending")
    active = state.get("active")
    if not isinstance(active, dict) or not isinstance(pending, dict) or pending.get("dir") != active.get("dir"):
        return False
    abi = base_runtime_abi if base_runtime_abi is not None else int(active.get("runtime_abi") or 1)
    _rollback_state(state, app_dir, abi)
    return True
