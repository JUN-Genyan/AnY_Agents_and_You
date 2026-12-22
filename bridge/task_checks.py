"""Compare user-confirmed checks on demand. No shell commands or model calls."""
import hashlib
import json
from pathlib import Path, PureWindowsPath
import platform
import stat
import sys
import time

from . import common, task_branches

LOCKS = ("uv.lock", "poetry.lock", "Pipfile.lock", "requirements.txt", "pyproject.toml",
         "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock",
         "Cargo.lock", "go.sum", "composer.lock", "Gemfile.lock", "global.json")
LIMIT = 128 * 1024 * 1024


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _path(name):
    if (not isinstance(name, str) or not name or len(name) > 512 or not name.isprintable()
            or PureWindowsPath(name).drive or ":" in name):
        raise ValueError("只接受工作目录内的相对文件名")
    parts = name.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") or p.lower() == ".git" or p.rstrip(" .") != p for p in parts):
        raise ValueError("文件路径无效")
    return "/".join(parts)


def _fingerprint(root, files):
    remaining = LIMIT
    result = {}
    for name in sorted(set(files).union(LOCKS)):
        path = root
        try:
            for part in name.split("/"):
                path = path / part
                entry = path.lstat()
                if stat.S_ISLNK(entry.st_mode) or getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("请使用工作目录内的普通文件，不支持符号链接或目录联接")
        except FileNotFoundError:
            if name in files:
                raise
            continue
        if not stat.S_ISREG(entry.st_mode) or not path.resolve(strict=True).is_relative_to(root):
            raise ValueError("只能核对工作目录内的普通文件")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 256):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("单次复核文件总量不能超过 128 MiB")
                digest.update(chunk)
        if path.stat().st_mtime_ns != entry.st_mtime_ns:
            raise OSError("文件正在变化")
        result[name] = (entry.st_mode, digest.hexdigest())
    return _digest(result)


def listing(room):
    # Steps reference the Git root, which may be above the room directory.
    # Conservative suffix matches only trigger rechecks, never evidence of success.
    changes: dict[str, int] = {}
    for key, step in room.meta["steps"].items():
        for entry in step.get("files", ()):
            path = entry["path"].replace("\\", "/").casefold()
            while path:
                changes[path] = max(int(key), changes.get(path, 0))
                path = path.partition("/")[2]
    result = []
    for item in room.meta.get("task_checks", ()):
        if not task_branches.current(room, item):
            continue
        watched = {p.casefold() for p in (*item["files"], *LOCKS)}
        changed = any(changes.get(p, 0) > item.get("step_seq", 0) for p in watched)
        result.append({"name": item["name"], "at": item["at"], "files": item["files"],
                       "status": "recheck" if changed else "previous"})
    return result


def check(room, data):
    op = data.get("op")
    name = data.get("name")
    environment = data.get("environment", "")
    with room.lock:
        if op == "list":
            return {"items": listing(room)}
        if op not in ("record", "compare") or not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable():
            raise ValueError("请指定不超过 80 字的复核项")
        if not isinstance(environment, str) or len(environment) > 2048:
            raise ValueError("请填写本次命令、依赖环境及构建参数")
        branch = room.meta.get("branch_id", "")
        if data.get("branch_id", "") != branch:
            raise ValueError("当前任务分支已变化")
        if room.closed or room.busy_for() or common.is_archived(room.meta["status"]):
            raise ValueError("请在会话空闲时复核")
        baseline = next((item for item in room.meta.get("task_checks", ())
                         if task_branches.current(room, item) and item["name"] == name), None)
        if op == "record":
            files = data.get("files")
            if data.get("confirmed") is not True or not environment.strip():
                raise ValueError("请先确认已验证通过，并填写命令、工具版本和构建参数")
            if not isinstance(files, list) or not 1 <= len(files) <= 128:
                raise ValueError("请指定 1 至 128 个文件，包含公共依赖和测试文件")
            files = sorted({_path(f) for f in files})
        else:
            if not baseline:
                raise ValueError("当前分支没有此复核项")
            files = baseline["files"]
            if not environment.strip():
                return {"status": "unknown", "message": "环境未知，请重新验证"}
        def version():
            return (room.meta.get("branch_rev"), room.meta.get("perm_rev"), len(room.messages),
                    room.meta.get("step_seq"), len(room.recalled), room.workdir())
        snapshot = version()
    # Hashing can be slow. Never prevent stop or recall while reading files.
    try:
        root = Path(snapshot[-1]).resolve(strict=True)
        fingerprint = _fingerprint(root, files)
        env = _digest([str(root), platform.system(), platform.release(), platform.machine(),
                       sys.version, environment.strip()])
    except (OSError, ValueError, RuntimeError) as exc:
        if op == "compare":
            return {"status": "unknown", "message": "文件缺失、不可读或正在变化，请重新验证"}
        raise ValueError("无法建立基准，请核对路径、文件类型及大小") from exc
    with room.lock:
        rows = room.meta.get("task_checks", [])
        existing = next((item for item in rows if task_branches.current(room, item) and item["name"] == name), None)
        if existing is not baseline or room.closed or room.busy_for() or version() != snapshot:
            raise ValueError("核对期间会话有变化，请重试")
        if op == "record":
            if not baseline and len(rows) >= 256:
                raise ValueError("本房间复核记录已满")
            item = {"name": name, "branch_id": branch, "files": files, "fingerprint": fingerprint,
                    "step_seq": room.meta["step_seq"],
                    "environment": env, "at": int(time.time())}
            room.meta["task_checks"] = [r for r in rows if r is not baseline] + [item]
            try:
                room.save_meta()
            except OSError:
                room.meta["task_checks"] = rows
                raise
            return {"status": "previous", "message": "已记录你确认通过的基准，未运行测试"}
        assert baseline is not None
        if env != baseline["environment"] or fingerprint != baseline["fingerprint"]:
            return {"status": "recheck", "message": "文件、依赖或环境有变化，请重新验证"}
        return {"status": "reusable", "message": "申报范围内文件及环境一致，可沿用该次结果。未重新执行测试"}
