# -*- coding: utf-8 -*-
"""干活模式：存档点、改动清单、撤回要用到的 git 小工具。都按传进来的工作文件夹干活，不认"当前会议"。"""
import weakref
import difflib, hashlib, os, re, shutil, subprocess, threading, time, unicodedata

from . import common
from .common import NO_WINDOW, get_logger, in_dir, norm

logger = get_logger(__name__)

_snap_guard = threading.Lock()
_snap_locks: weakref.WeakValueDictionary = weakref.WeakValueDictionary()


def snapshot_lock(top):
    key = os.path.normcase(os.path.realpath(top))
    with _snap_guard:
        return _snap_locks.setdefault(key, threading.Lock())


def _data_root():
    return globals().get("LOG_DIR", common.LOG_DIR)



GIT_C = ["-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "core.quotepath=false",
         "-c", "commit.gpgsign=false", "-c", "core.fsmonitor=false"]
GIT_IDENT = {"GIT_AUTHOR_NAME": "roundtable", "GIT_AUTHOR_EMAIL": "roundtable@localhost",
             "GIT_COMMITTER_NAME": "roundtable", "GIT_COMMITTER_EMAIL": "roundtable@localhost"}
ZERO_SHA = "0" * 40
STATUS_CN = {"M": "改", "A": "增", "D": "删", "T": "改"}
MAX_LIST = 40
DIFF_MAX_BYTES = 256 * 1024
DIFF_MAX_LINES = 2000
_CONVERSION_ATTRIBUTES = ("text", "eol", "crlf", "working-tree-encoding", "ident", "filter")
_WIN_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_GIT_ADD_FAIL_PATTERNS = (
    re.compile(r"^error:\s+invalid path\s+'([^']+)'$", re.MULTILINE),
    re.compile(r"^error:\s+unable to add\s+'([^']+)'\s+to index$", re.MULTILINE),
    re.compile(r"^error:\s+unable to index file\s+'([^']+)'$", re.MULTILINE),
    re.compile(r'^error:\s+open\("([^"]+)"\):', re.MULTILINE),
    re.compile(r"^error:\s+short read while indexing\s+(.+)$", re.MULTILINE),
    re.compile(r"^error:\s+(.+?):\s+failed to insert into database$", re.MULTILINE),
)


def _is_windows_invalid_relpath(rel: str) -> bool:
    """Return True if any path segment is a Windows reserved device name or NTFS-invalid."""
    for part in rel.replace("\\", "/").split("/"):
        if not part:
            continue
        if part.endswith((".", " ")) or any(ch in part for ch in ':<>"|?*'):
            return True
        if part.split(".", 1)[0].lower() in _WIN_RESERVED_NAMES:
            return True
    return False


def _unindexable_paths(top: str, err_text: str) -> list[str]:
    """Collect repo-relative paths causing git add -A to fail (e.g. Windows 'nul' files)."""
    found: list[str] = []
    seen: set[str] = set()

    def add_rel(raw: str) -> None:
        cleaned = raw.strip().replace("\\", "/")
        if cleaned.startswith("./"):
            cleaned = cleaned[2:]
        if cleaned and ".." not in cleaned.split("/") and cleaned not in seen:
            seen.add(cleaned)
            found.append(cleaned)

    untracked = git(["ls-files", "--others", "--exclude-standard", "-z"], top, check=False)
    if untracked.returncode == 0:
        for raw_entry in untracked.stdout.decode("utf-8", "replace").split("\0"):
            if raw_entry and _is_windows_invalid_relpath(raw_entry):
                add_rel(raw_entry)

    for pattern in _GIT_ADD_FAIL_PATTERNS:
        for match in pattern.finditer(err_text):
            add_rel(match.group(1))
    return found


def git(args, cwd, env_extra=None, check=True, input_data=None):
    env = dict(os.environ, **GIT_IDENT)
    if env_extra:
        env.update(env_extra)
    r = subprocess.run(["git"] + GIT_C + list(args), cwd=cwd, env=env, input=input_data,
                       capture_output=True, timeout=600, **NO_WINDOW)
    if check and r.returncode != 0:
        raise RuntimeError("git %s 失败：%s" % (args[0], r.stderr.decode("utf-8", "replace").strip()[:300]))
    return r.stdout if check else r


def git_dirs(cwd):
    out = git(["rev-parse", "--show-toplevel", "--absolute-git-dir"], cwd).decode("utf-8", "replace").splitlines()
    return os.path.normpath(out[0]), os.path.normpath(out[1])


def snapshot_index(top):
    """私有 index 每个仓库一份（换了工作文件夹不能混用）。"""
    key = os.path.normcase(os.path.realpath(top))
    return os.path.join(_data_root(), "snapshot-%s.index" % hashlib.sha1(key.encode("utf-8")).hexdigest()[:10])


def in_git(cwd):
    try:
        return git(["rev-parse", "--show-toplevel"], cwd, check=False).returncode == 0
    except Exception:
        return False


_info_cache_lock = threading.Lock()
_info_cache: dict[str, tuple[float, dict[str, object] | None]] = {}   # 工作文件夹 -> (时间, 结果)；页面 1.5 秒拉一次状态，git 别跟着跑那么勤


def git_info(cwd, ttl=10):
    """右边面板"环境"那栏：分支、没提交的改动数。不是 git 仓库返回 None。"""
    with _info_cache_lock:
        hit = _info_cache.get(cwd)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    info = None
    try:
        r = git(["status", "--porcelain=v1", "--branch", "--untracked-files=normal"], cwd, check=False)
        if r.returncode == 0:
            lines = r.stdout.decode("utf-8", "replace").splitlines()
            head = lines[0][3:] if lines and lines[0].startswith("## ") else ""
            branch, _, track = head.partition("...")
            m = re.search(r"\[(.*)\]", track)
            info = {"branch": branch.replace("No commits yet on ", "") or "?", "changed": len(lines) - (1 if head else 0),
                    "track": m.group(1).replace("ahead", "领先").replace("behind", "落后") if m else ""}
    except Exception as error:
        logger.debug("git_info failed for %s: %s", cwd, error)
    with _info_cache_lock:
        if len(_info_cache) >= 512 and cwd not in _info_cache:
            del _info_cache[next(iter(_info_cache))]
        _info_cache[cwd] = (time.time(), info)
    return info


def _converted_paths(top, paths, *, tree=None):
    if not paths:
        return set()
    args = ["check-attr", "-z", "--stdin", *_CONVERSION_ATTRIBUTES]
    if tree:
        args[1:1] = ["--source=" + tree]
    data = git(args, top, input_data=b"\0".join(paths) + b"\0")
    fields = data.split(b"\0")
    return {path for path, value in zip(fields[0::3], fields[2::3], strict=False) if value not in (b"unspecified", b"unset")}


def legacy_snapshot_converts(top, tree, rels):
    """Detect older checkpoints whose original bytes Git may have normalized."""
    paths = [path.encode("utf-8") for path in rels]
    if not paths:
        return False
    if _converted_paths(top, paths):
        return True
    try:
        return bool(_converted_paths(top, paths, tree=tree))
    except RuntimeError:
        # Older Git lacks check-attr --source. Fail closed when this tree has rules.
        names = git(["ls-tree", "-r", "--name-only", "-z", tree], top).split(b"\0")
        return any(path.rsplit(b"/", 1)[-1] == b".gitattributes" for path in names)


def _raw_snapshot_blobs(top, env):
    """Replace filtered blobs in the private index with the actual file bytes."""
    entries = {}
    for entry in git(["ls-files", "--stage", "-z"], top, env).split(b"\0"):
        if not entry:
            continue
        header, path = entry.split(b"\t", 1)
        mode, oid, stage = header.split()
        if mode in (b"100644", b"100755") and stage == b"0":
            entries[path] = (mode, oid)
    paths = sorted(_converted_paths(top, list(entries)))
    if not paths:
        return
    # Git's stdin reader accepts its C-style quoted filenames, avoiding Windows's
    # argv length limit while preserving tabs, newlines, quotes and backslashes.
    escaped = [b'"' + path.replace(b"\\", b"\\\\").replace(b'"', b'\\"')
               .replace(b"\r", b"\\r").replace(b"\n", b"\\n") + b'"\n' for path in paths]
    oids = git(["hash-object", "-w", "--no-filters", "--stdin-paths"], top, input_data=b"".join(escaped)).splitlines()
    if len(oids) != len(paths):
        raise RuntimeError("无法读取 Git 存档的原始文件内容")
    updates = []
    for path, oid in zip(paths, oids, strict=True):
        mode, filtered = entries[path]
        if oid != filtered:
            updates.append(mode + b" " + oid + b"\t" + path + b"\0")
    if updates:
        git(["update-index", "-z", "--index-info"], top, env, input_data=b"".join(updates))


def _path_key(path):
    normalized = unicodedata.normalize("NFC", path).casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class SnapshotTree(str):
    """Git tree ID plus a turn-local inventory of paths outside the private index."""
    excluded: list[str] | None

    def __new__(cls, tree, excluded=None):
        value = super().__new__(cls, tree)
        value.excluded = excluded
        return value


def _excluded_paths(top, env):
    # No --exclude-standard here. Include ignored files but collapse untracked
    # directories, so we never need to read their contents or store their names.
    result = git(["ls-files", "--others", "--directory", "-z"], top, env, check=False)
    if result.returncode or result.stderr:
        return None
    try:
        return sorted({_path_key(p.rstrip("/")) for p in result.stdout.decode("utf-8").split("\0") if p})
    except UnicodeDecodeError:
        return None


def snapshot_tree(cwd):
    """不碰用户的 index 和当前分支，把工作区现状（不含 .gitignore 忽略的、不含会议室自己的目录）拍成一棵 tree，返回 tree id。
    用一份私有 index 文件（首次从用户 index 复制，之后沿用，保住文件状态缓存，不用每次重算大文件）。"""
    top, gd = git_dirs(cwd)
    with snapshot_lock(top):
        if in_dir(top, _data_root()):
            raise ValueError("工作仓库与 AnY 数据目录重叠，请为 AnY 设置单独的数据目录")
        idx = snapshot_index(top)
        os.makedirs(_data_root(), exist_ok=True)
        if not os.path.lexists(idx + ".repo"):
            with common.atomic_writer(idx + ".repo") as marker:
                marker.write(os.path.realpath(top))
        env = {"GIT_INDEX_FILE": idx}
        spec = [":/"]
        # 会议室目录不在这个仓库里（工作文件夹换到别的盘时 relpath 会直接抛 ValueError）：不用排除，也不用算相对路径
        inside = in_dir(_data_root(), top)
        rel = os.path.relpath(os.path.realpath(_data_root()), os.path.realpath(top)).replace("\\", "/") if inside else ""
        if rel:
            spec.append(":(exclude,top,literal)" + rel)
        extra_excludes: list[str] = []
        reset_tried = False
        for _attempt in range(5):
            if not os.path.exists(idx):
                real = os.path.join(gd, "index")
                if os.path.exists(real):
                    shutil.copyfile(real, idx)
                elif git(["rev-parse", "--verify", "-q", "HEAD"], top, check=False).returncode == 0:
                    git(["read-tree", "HEAD"], top, env)
            try:
                if rel:
                    # The private index can contain already tracked data or old snapshots.
                    git(["rm", "--cached", "-r", "-f", "--ignore-unmatch", "--",
                         ":(top,literal)" + rel], top, env)
                git(["add", "-A", "--"] + spec + extra_excludes, top, env)
                break
            except RuntimeError as error:
                bad_specs = [
                    f":(exclude,top,literal){rel}"
                    for rel in _unindexable_paths(top, str(error))
                    if f":(exclude,top,literal){rel}" not in extra_excludes
                ]
                if bad_specs:
                    extra_excludes.extend(bad_specs)
                    logger.warning("Skipping unindexable paths in %s snapshot: %s", top, ", ".join(bad_specs))
                    continue
                if not reset_tried:
                    reset_tried = True
                    try:
                        os.remove(idx)
                    except OSError as rm_error:
                        logger.debug("Cleanup git snapshot index %s failed: %s", idx, rm_error)
                    continue
                raise
        else:
            raise RuntimeError("Git 存档在排除不可索引路径后仍未完成")
        _raw_snapshot_blobs(top, env)
        tree = git(["write-tree"], top, env).decode().strip()
        return SnapshotTree(tree, _excluded_paths(top, env))


def save_checkpoint(cwd, ref_name, seq, pre_tree, files=()):
    """把"改前"的树包成一个提交，挂在 refs/roundtable/<会议>/<序号> 上，防止被 gc（撤回要从这里取原文件）。"""
    base = "refs/roundtable/%s/%d" % (ref_name, seq)
    parents = []  # Only retain the snapshot and recorded changes under the application ref.
    # 只保留可预览文件的改后 blob，不把整份工作区再做一份快照。
    blobs = sorted({f["post_blob"] for f in files if f.get("post_blob")})
    if blobs:
        entries = "".join("100644 blob %s\t%s\n" % (oid, oid) for oid in blobs)
        post_tree = git(["mktree"], cwd, input_data=entries.encode("ascii")).decode().strip()
        post_commit = git(["commit-tree", post_tree, "-m", "roundtable recorded changes"], cwd).decode().strip()
        parents += ["-p", post_commit]
    c0 = git(["commit-tree", pre_tree] + parents + ["-m", "roundtable checkpoint"], cwd).decode().strip()
    git(["update-ref", base, c0], cwd)
    return base


def purge_refs(ref_name, cwd):
    """清掉 refs/roundtable/<ref_name>/* 的存档点引用。返回删掉的个数。"""
    r = git(["for-each-ref", "--format=%(refname)", "refs/roundtable/%s/" % ref_name], cwd, check=False)
    n = 0
    if r.returncode == 0:
        for ref in r.stdout.decode("utf-8", "replace").split():
            if git(["update-ref", "-d", ref], cwd, check=False).returncode == 0:
                n += 1
    return n


def blob_sha(data, oid=None):
    digest = hashlib.sha256 if oid and len(oid) == 64 else hashlib.sha1
    return digest(b"blob %d\0" % len(data) + data).hexdigest()


def sha256_of(data):
    return hashlib.sha256(data).hexdigest()


def tree_blobs(cwd, tree, rels: list[str]) -> dict[str, str | None]:
    """某棵树里这些路径各自的 blob id（树里没有 = None）。一次 git cat-file --batch-check 搞定。"""
    if not rels:
        return {}
    queries = [tree, *("%s:%s" % (tree, rel) for rel in rels)]
    if any("\n" in query or "\0" in query for query in queries):
        raise ValueError("Git 存档查询包含不支持的路径")
    encoded = [query.encode("utf-8") for query in queries]
    inp = b"\n".join(encoded) + b"\n"
    r = subprocess.run(["git"] + GIT_C + ["cat-file", "--batch-check"], cwd=cwd, input=inp, capture_output=True,
                       env=dict(os.environ, **GIT_IDENT), timeout=120, **NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("git cat-file 失败：" + r.stderr.decode("utf-8", "replace").strip()[:300])
    lines = r.stdout.split(b"\n")
    tree_info = re.fullmatch(rb"([0-9a-f]{40}|[0-9a-f]{64}) tree [0-9]+", lines[0])
    if tree_info is None or len(lines) != len(encoded) + 1 or lines[-1]:
        raise RuntimeError("无法读取 Git 存档，不能判断文件是否已存在")
    oid_size = len(tree_info[1])
    out: dict[str, str | None] = {}
    for rel, query, line in zip(rels, encoded[1:], lines[1:-1], strict=True):
        if line == query + b" missing":
            out[rel] = None
            continue
        blob = re.fullmatch(rb"([0-9a-f]+) blob [0-9]+", line)
        if blob is None or len(blob[1]) != oid_size:
            raise RuntimeError("无法读取 Git 存档中的文件：" + rel)
        out[rel] = blob[1].decode("ascii")
    return out


def snap_excluded(full):
    """AnY's local application data stays out of Git snapshots."""
    return in_dir(full, _data_root())


def is_ignored(cwd, full):
    # Only exit code 1 proves the file is not ignored.
    return git(["check-ignore", "-q", "--", full], cwd, check=False).returncode != 1


def split_edits(edits, top, wd):
    """把 AI 的操作记录里的路径规范成相对仓库根的正斜杠路径。返回 ([(rel, full)], [项目外的绝对路径])，各自去重保序。"""
    inside, outside, seen = [], [], set()
    for e in edits or []:
        p = e.get("path")
        if not p:
            continue
        full = os.path.normpath(p if os.path.isabs(p) else os.path.join(wd, p))
        key = os.path.normcase(full)
        if key in seen:
            continue
        seen.add(key)
        if in_dir(full, top):
            inside.append((os.path.relpath(full, top).replace("\\", "/"), full))
        else:
            outside.append(full)
    return inside, outside


def build_files(cwd, pre_tree, inside):
    """对 AI 记录里的每个文件：读"改前"（pre_tree 里的 blob）和"改后"（现在磁盘上的字节，存 sha256）。没变化的不算。"""
    inside = [(rel, full) for rel, full in inside if ".git" not in rel.casefold().split("/") and not snap_excluded(full)
              and (not os.path.lexists(full) or os.path.isfile(full))]
    blobs = tree_blobs(cwd, pre_tree, [r for r, _ in inside])
    excluded = getattr(pre_tree, "excluded", None)
    protected = set(excluded or ())
    if excluded is not None and any(oid is None for oid in blobs.values()):
        # Also protect aliases on case-insensitive volumes and submodule paths.
        names = git(["ls-tree", "-r", "--full-tree", "--name-only", "-z", pre_tree], cwd)
        try:
            protected.update(_path_key(p) for p in names.decode("utf-8").split("\0") if p)
        except UnicodeDecodeError:
            excluded = None
    files = []
    for rel, full in inside:
        pre = blobs.get(rel)
        data = None
        if os.path.isfile(full):
            with open(full, "rb") as fh:
                data = fh.read()
        elif os.path.lexists(full):
            continue   # 目录之类，不算
        if data is None and pre is None:
            continue
        if data is not None and pre is not None and blob_sha(data, pre) == pre:
            continue   # 它碰了但内容没变
        nb = False
        if pre is None:
            parts = rel.split("/")
            nb = (excluded is None or is_ignored(cwd, full)
                  or any(_path_key("/".join(parts[:i])) in protected for i in range(1, len(parts) + 1)))
        record = {"path": rel, "st": "A" if pre is None else ("D" if data is None else "M"), "pre": pre,
                  "post": None if data is None else sha256_of(data), "nb": nb}
        if pre is None and not nb:
            record["confirmed_new"] = True
        if not nb and data is not None and len(data) <= DIFF_MAX_BYTES and b"\0" not in data:
            try:
                record["post_blob"] = git(["hash-object", "-w", "--stdin"], cwd, input_data=data).decode().strip()
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                logger.warning("Could not preserve the recorded version of %s: %s", rel, error)
        files.append(record)
    return files


def file_diff(cwd, entry, legacy=False):
    """Preview one recorded change. Older records can use a worktree file only if its hash matches."""
    path = entry["path"]
    if entry.get("nb"):
        return "", "这份文件不在快照范围内"
    versions = []
    for oid, expected in ((entry.get("pre"), entry.get("pre")), (entry.get("post_blob"), entry.get("post"))):
        if expected is None:
            versions.append("")
            continue
        if oid:
            if int(git(["cat-file", "-s", oid], cwd)) > DIFF_MAX_BYTES:
                return "", "文件太大，无法预览"
            content = git(["cat-file", "blob", oid], cwd)
        else:
            top, _ = git_dirs(cwd)
            full = full_of(top, path)
            if not os.path.isfile(full) or os.path.islink(full):
                return "", "这一步的改后内容已不可用"
            with open(full, "rb") as fh:
                content = fh.read(DIFF_MAX_BYTES + 1)
            if len(content) > DIFF_MAX_BYTES:
                return "", "文件太大，无法预览"
            if (blob_sha(content, expected) if legacy else sha256_of(content)) != expected:
                return "", "文件后来已变更，这一步的改后内容已不可用"
        if b"\0" in content:
            return "", "二进制文件无法显示文本差异"
        try:
            versions.append(content.decode("utf-8"))
        except UnicodeDecodeError:
            return "", "该文件的编码无法显示文本差异"
    before, after = (content.splitlines(keepends=True) for content in versions)
    if max(len(before), len(after)) > DIFF_MAX_LINES:
        return "", "文件行数太多，无法预览"
    lines = difflib.unified_diff(before, after, "a/" + path, "b/" + path)
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines), ""


def files_text(ai, files, outside=(), clash=None, ncmd=0):
    lines = ["%s 改了这些文件：" % ai if files else "%s 的操作记录：" % ai]
    for f in files[:MAX_LIST]:
        lines.append("%s %s%s" % (STATUS_CN.get(f["st"], f["st"]), f["path"], "（被 git 忽略 / 不在存档范围，撤不回）" if f.get("nb") else ""))
    if len(files) > MAX_LIST:
        lines.append("…另有 %d 个" % (len(files) - MAX_LIST))
    for o in list(outside)[:MAX_LIST]:
        lines.append("⚠ 改了项目外的文件：%s（撤不回）" % o)
    for p, other in (clash or {}).items():
        lines.append("⚠ 和 %s 同时改了这个文件：%s" % (other, p))
    if ncmd:
        lines.append("⚠ 它还跑了 %d 条命令，命令写的文件不在记录里" % ncmd)
    return "\n".join(lines)


def full_of(top, rel):
    full = os.path.normpath(os.path.join(top, rel))
    if not in_dir(full, top) or in_dir(full, _data_root()):
        raise ValueError("路径不安全：" + rel)
    return full


def remove_empty_dirs(full, top):
    d = os.path.dirname(full)
    while in_dir(d, top) and norm(d) != norm(top):
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)


__getattr__ = common.legacy_path  # legacy path imports


def collect_snapshot_indexes(grace=7 * 86400):
    """Only remove a tracked private index when its original repository is gone."""
    from pathlib import Path
    for marker in Path(_data_root()).glob("snapshot-*.index.repo"):
        try:
            if marker.is_symlink():
                continue
            top = marker.read_text(encoding="utf-8")
            index = marker.with_suffix("")
            if not os.path.isabs(top) or index != Path(snapshot_index(top)) or index.is_symlink():
                continue
            with snapshot_lock(top):
                if time.time() - marker.stat().st_mtime < grace or Path(str(index) + ".lock").exists():
                    continue
                try:
                    os.stat(os.path.join(top, ".git"))
                except FileNotFoundError:
                    if not Path(top).parent.is_dir():
                        continue
                    if index.exists() and time.time() - index.stat().st_mtime < grace:
                        continue
                    index.unlink(missing_ok=True)
                    marker.unlink(missing_ok=True)
        except (OSError, ValueError) as error:
            logger.debug("Snapshot maintenance skipped %s: %s", marker, error)


def file_stamps(folder, limit=256):
    """One bounded directory listing, no file reads, links or partial deletions."""
    if not folder or norm(folder) in {norm(os.path.expanduser("~")), norm(common.LOG_DIR)}:
        return None
    if os.path.dirname(os.path.abspath(folder)) == os.path.abspath(folder):
        return None
    stamps = {}
    try:
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= limit:
                    return None
                if entry.name.startswith(".") or not entry.is_file(follow_symlinks=False):
                    continue
                stat = entry.stat(follow_symlinks=False)
                stamps[entry.name] = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None
    return stamps


def observed_changes(before, after):
    if before is None or after is None:
        return []
    result = []
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name):
            continue
        change = "added" if name not in before else "removed" if name not in after else "modified"
        result.append({"name": name, "change": change, "mtime": after[name][0] / 1e9 if name in after else None})
    return result


def observe_turn(room, ai, folder, execution_id):
    """Best effort observations, never undo evidence or permission to open a path."""
    before = file_stamps(folder)
    if before is None:
        return None
    stopped = threading.Event()

    def update(final=False):
        after = file_stamps(folder)
        with room.lock:
            if not final and stopped.is_set():
                return
            entry = room.live.get(ai)
            if entry is None:
                return
            items = observed_changes(before, after) if after is not None else entry.get("observed", [])
            if items != entry.get("observed", []):
                entry["observed"] = items
                room.events.change(room.id, "live")
            if items and final:
                history = room.meta.setdefault("file_observations", [])
                history.append({"member": ai, "execution_id": execution_id, "time": time.time(), "items": items})
                del history[:-20]
                room.save_meta()

    def watch():
        while not stopped.wait(1):
            update()

    def finish():
        stopped.set()
        update(True)

    common.context_thread(target=watch, daemon=True, name="workspace-observation").start()
    return finish
