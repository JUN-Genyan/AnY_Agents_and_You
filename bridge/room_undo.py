"""Room undo. Methods bound by bridge.room.Room."""
import os
import subprocess
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING

from . import workspace as ws
from .common import get_logger, now_str
from .guard import guard

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def record_step(self: "Room", ai, pre_tree, edits, t0, t1, *, raw_snapshot=True, job_id="", execution_id=""):
    """AI 跑完后，按它自己的操作记录生成这一步的改动清单（只有记录里出现的文件才算）。有改动就记一步、插系统消息。"""
    with self._step_lock:
        if job_id:
            with self.lock:
                for seq, step in self.meta["steps"].items():
                    if step.get("job_id") == job_id:
                        return int(seq)
        return self._record_step(ai, pre_tree, edits, t0, t1, raw_snapshot=raw_snapshot, job_id=job_id, execution_id=execution_id)


def _record_non_git_step(self: "Room", ai, edits, t0, t1, *, job_id, execution_id):
    wd = self.workdir()
    wd_real = os.path.realpath(wd) if wd and os.path.isdir(wd) else ""
    ncmd = sum(1 for e in edits if e.get("op") == "command")
    seen_paths: set[str] = set()
    files: list[dict] = []
    outside: list[str] = []
    for item in edits:
        if item.get("op") == "command":
            continue
        raw_path = str(item.get("path") or "").strip()
        if not raw_path:
            continue
        full = raw_path if os.path.isabs(raw_path) else (os.path.join(wd, raw_path) if wd else raw_path)
        full_norm = os.path.normpath(full)
        key = os.path.normcase(full_norm)
        if key in seen_paths:
            continue
        seen_paths.add(key)
        op = str(item.get("op") or "").lower()
        exists = os.path.exists(full_norm)
        st = "D" if (op in ("delete", "remove", "rm") or not exists) else ("A" if op in ("add", "create", "new") else "M")
        if wd_real:
            try:
                rel = os.path.relpath(os.path.realpath(full_norm) if exists else full_norm, wd_real)
            except ValueError:
                rel = ""
            if rel and not rel.startswith("..") and not os.path.isabs(rel):
                files.append({"path": rel.replace("\\", "/"), "st": st, "nb": True, "observed": True})
                continue
        outside.append(full_norm)
    if not files and not outside and not ncmd:
        return None
    with self.lock:
        if self.closed:
            return None
        seq = self.meta["step_seq"] + 1
        self.meta["step_seq"] = seq
        step = {
            "v": 2,
            "raw_snapshot": False,
            "non_git": True,
            "undoable": False,
            "ai": ai,
            "pre_tree": None,
            "ref": None,
            "files": files,
            "outside": outside,
            "commands": ncmd,
            "undone": False,
            "time": now_str(),
            "t0": t0,
            "t1": t1,
        }
        if job_id:
            step["job_id"] = job_id
        if self.meta.get("branch_id"):
            step["branch_id"] = self.meta["branch_id"]
        row = next((r for r in self.meta.get("execution_log", ()) if execution_id
                    and r["execution_id"] == execution_id and r["member_session_id"] == ai), None)
        if row:
            step.update(execution_id=execution_id, task_id=row["task_id"])
            row["step_id"] = seq
        self.meta["steps"] = {**self.meta["steps"], str(seq): step}
        parts = []
        if files:
            shown = "、".join(f"{f['st']} {f['path']}" for f in files[:8])
            if len(files) > 8:
                shown += f" 等 {len(files)} 个文件"
            parts.append(f"{ai} 本轮观察到文件改动：{shown}")
        if outside:
            parts.append("目录外文件：" + "、".join(outside[:4]))
        if ncmd:
            parts.append(f"执行命令 {ncmd} 次")
        parts.append("（当前目录未启用 Git 版本记录，改动无法自动撤回）")
        try:
            self.add_message("系统", "；".join(parts), step=seq, not_for=ai)
        except Exception:
            if row:
                row["step_id"] = None
            self.meta["steps"].pop(str(seq), None)
            self.meta["step_seq"] -= 1
            raise
    return seq


def _record_step(self: "Room", ai, pre_tree, edits, t0, t1, *, raw_snapshot, job_id, execution_id):
    from . import room as api
    edits = [{"path": e} if isinstance(e, str) else e for e in edits or [] if isinstance(e, (str, dict))]
    if pre_tree is None:
        return _record_non_git_step(self, ai, edits, t0, t1, job_id=job_id, execution_id=execution_id)
    ncmd = sum(1 for e in edits if e.get("op") == "command")
    wd = self.workdir()
    try:
        top, _ = ws.git_dirs(wd)
        inside, outside = ws.split_edits(edits, top, wd)
        files = ws.build_files(wd, pre_tree, inside) if inside else []
    except Exception as e:
        self.add_message("系统", "改动记录生成失败：%s。%s 这一步改了什么看不到，也撤不回" % (e, ai))
        return None
    if not files and not outside and not ncmd:
        return None
    seq = None
    mine = {f["path"] for f in files}
    clash: dict[str, str] = {}
    for who, o in api.steps_in_repo(top):   # 时间上重叠、又改了同一个文件（这场会议的另一个 AI，或别的会议里的 AI）
        if ((who == self.id and o["ai"] == ai and o.get("branch_id", "") == self.meta.get("branch_id", "")) or
                o.get("undone") or o.get("t0") is None):
            continue
        if o["t0"] < t1 and t0 < o["t1"]:
            for f in o["files"]:
                if f["path"] in mine:
                    clash.setdefault(f["path"], o["ai"] if who == self.id else "%s（会议「%s」）" % (o["ai"], api.room_title_of(who)))
    if files:
        with self.lock:
            if self.closed:
                return None
            seq = self.meta["step_seq"] + 1
            name = self.ref_name()
        ref = None
        try:
            ref = ws.save_checkpoint(wd, name, seq, pre_tree, files)
        except Exception as e:
            self.add_message("系统", "存档点引用没存上（%s），撤回仍可用，但 git gc 后可能失效" % e)
        with self.lock:
            self.meta["step_seq"] = seq
            step = {"v": 2, "raw_snapshot": raw_snapshot, "ai": ai, "pre_tree": pre_tree, "ref": ref, "files": files, "outside": outside,
                    "commands": ncmd, "undone": False, "time": now_str(), "t0": t0, "t1": t1}
            if job_id:
                step["job_id"] = job_id
            if self.meta.get("branch_id"):
                step["branch_id"] = self.meta["branch_id"]
            row = next((r for r in self.meta.get("execution_log", ()) if execution_id
                        and r["execution_id"] == execution_id and r["member_session_id"] == ai), None)
            if row:
                step.update(execution_id=execution_id, task_id=row["task_id"])
                row["step_id"] = seq
            self.meta["steps"] = {**self.meta["steps"], str(seq): step}
            try:
                self.add_message("系统", ws.files_text(ai, files, outside, clash, ncmd), step=seq, not_for=ai)
            except Exception:
                if row:
                    row["step_id"] = None
                self.meta["steps"].pop(str(seq), None)
                self.meta["step_seq"] -= 1
                raise
    else:
        self.add_message("系统", ws.files_text(ai, files, outside, clash, ncmd), not_for=ai)
    return seq


def step_diff(self: "Room", seq, path):
    with self.lock:
        step = self.meta["steps"].get(str(seq), {})
        if step.get("non_git"):
            return True, "", "非 Git 工作目录未保存改动前快照，无法查看差异。"
        entry = next((f for f in step.get("files", []) if f["path"] == path), None)
        if entry is None:
            return False, "", "没有找到这一步的文件"
        wd = self.workdir()
    try:
        diff, reason = ws.file_diff(wd, entry, legacy=step.get("v") != 2)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return True, "", "这一步的文件版本已不可用"
    return True, diff, reason


def step_info(self: "Room", seq):
    with self.lock:
        st = self.meta["steps"].get(str(seq))
        if st is None:
            return None
        return {
            "seq": seq,
            "ai": st.get("ai", "?"),
            "time": st.get("time", ""),
            "undone": bool(st.get("undone")),
            "non_git": bool(st.get("non_git")),
            "undoable": bool(st.get("undoable", not st.get("non_git"))),
            "files": [{"path": f.get("path", ""), "st": f.get("st", "M"), "observed": bool(f.get("observed"))} for f in st.get("files") or []],
        }


@contextmanager
def _undo_operation(self: "Room"):
    with self._step_lock:
        with self.turn_ready:
            self._undoing = True
        try:
            yield
        finally:
            with self.turn_ready:
                self._undoing = False
                self.turn_ready.notify_all()


def _undo_target(self: "Room", seq):
    with self.lock:
        st = self.meta["steps"].get(str(seq))
        if not st or self.closed:
            return "没有这一步", None, None, None
        if st.get("non_git") or st.get("undoable") is False:
            return "当前目录未启用 Git 版本记录，这一步改动不支持自动撤回。", None, None, None
        if st.get("undone"):
            return "这一步已经撤回过了", None, None, None
        if self.busy_for(st["ai"]):
            return "%s 还在回复，等它说完再撤回" % st["ai"], None, None, None
    try:
        top, _ = ws.git_dirs(self.workdir())
        paths = {f["path"]: ws.full_of(top, f["path"]) for f in st["files"] if not f.get("nb")}
    except Exception as e:
        return "撤回出错：%s" % e, None, None, None
    if not paths:
        return "这一步的文件都撤不回（被 git 忽略或不在存档范围）", None, None, None
    return "", st, top, paths


def _undo_plan(self: "Room", st, top, paths):
    """核对存档、跨会议的改动和当前文件，生成撤回清单。"""
    # 别的 AI（这场会议的另一个，或别的会议里的）时间上重叠、改了同一个文件：这一步的"改前"是自己开工那一刻拍的，
    # 不含对方同时写进去的东西，撤回会把对方的改动一起抹掉。不管哪一步先记下，只要对方那步还没撤，就整步拒绝
    from . import room as api
    mine = {os.path.normcase(path) for path in paths}
    shared, who_set = [], set()
    if st.get("t0") is not None:
        for who, o in api.steps_in_repo(top):
            if (o is st or (who == self.id and o["ai"] == st["ai"] and o.get("branch_id") == st.get("branch_id"))
                    or o.get("undone") or o.get("t0") is None):
                continue
            if o["t0"] < st["t1"] and st["t0"] < o["t1"]:
                for f in o["files"]:
                    if os.path.normcase(f["path"]) in mine and f["path"] not in shared:
                        shared.append(f["path"])
                        who_set.add(o["ai"] if who == self.id else "%s（会议「%s」）" % (o["ai"], api.room_title_of(who)))
    if shared:
        return False, "%s 同时也改过这些文件，撤回会把它的改动一起抹掉，不能撤：" % "、".join(sorted(who_set)) \
            + "、".join(shared[:8]) + ("…" if len(shared) > 8 else ""), None
    legacy = st.get("v") != 2   # 旧版（整体快照差异）的步：改后用 git blob sha1 比
    try:
        tree = st.get("pre_tree") or ((st["ref"] + "^{tree}") if st.get("ref") else None)
        if not st.get("raw_snapshot"):
            restores = [f["path"] for f in st["files"] if not f.get("nb") and f["pre"] is not None]
            if restores and (not tree or ws.legacy_snapshot_converts(top, tree, restores)):
                return False, "旧存档无法确认文件的原始字节，请从文件差异中手动还原。", None
        # 旧版会把 SHA-256 仓库中的已有文件误记为新增，删除前再核对原始存档。
        deletions = [f["path"] for f in st["files"] if not f.get("nb") and f["pre"] is None]
        if deletions:
            if not tree:
                return False, "没有原始存档，无法确认哪些文件是这一步新增的", None
            for path, oid in ws.tree_blobs(top, tree, deletions).items():
                if oid is not None:
                    return False, "该文件在原始存档中已存在，不能按新增文件撤回：" + path, None
            if any(f.get("confirmed_new") is not True for f in st["files"]
                   if not f.get("nb") and f["pre"] is None):
                return False, "旧存档无法确认新增文件，不能自动删除，请手动核对。", None
        items, conflicts = [], []
        for f in st["files"]:
            if f.get("nb"):
                items.append({"path": f["path"], "act": "撤不回"})
                continue
            full = paths[f["path"]]
            if os.path.islink(full):
                return False, "无法安全撤回符号链接：" + f["path"], None
            if f["post"] is None:
                ok = not os.path.lexists(full)
            else:
                ok = False
                if os.path.isfile(full):
                    with open(full, "rb") as fh:
                        data = fh.read()
                    ok = (ws.blob_sha(data, f["post"]) if legacy else ws.sha256_of(data)) == f["post"]
            if not ok:
                conflicts.append(f["path"])
            items.append({"path": f["path"], "act": "删除" if f["pre"] is None else "还原"})
    except Exception as e:
        return False, "撤回出错：%s" % e, None
    if conflicts:
        return False, "这些文件在这一步之后又被改过（不是这个 AI 这一步的结果了），不能撤：" + "、".join(conflicts[:8]) + ("…" if len(conflicts) > 8 else ""), None
    return True, "", {"ai": st["ai"], "items": items, "outside": st.get("outside") or []}


def undo_preview(self: "Room", seq):
    """给确认框用：返回 (ok, 错误, 清单)。"""
    with self._undo_operation():
        error, st, top, paths = self._undo_target(seq)
        if error:
            return False, error, None
        if blocked := guard.conflicting_path(paths.values()):
            return False, "文件现在被占用，不能撤回：" + os.path.relpath(blocked, top), None
        return self._undo_plan(st, top, paths)


def undo_step(self: "Room", seq):
    """撤回某一步：只动这个 AI 这一步记录里的文件。返回 (ok, 错误)。"""
    from . import room as api
    with self._undo_operation(), ExitStack() as reservation:
        error, st, top, paths = self._undo_target(seq)
        if error:
            return False, error
        blocked = reservation.enter_context(guard.reserve_undo(paths.values(), self.id, self.title()))
        if blocked:
            return False, "文件现在被占用，不能撤回：" + os.path.relpath(blocked, top)
        ok, err, _ = self._undo_plan(st, top, paths)
        if not ok:
            return False, err
        ai = st["ai"]
        applied = []
        try:
            todo = [f for f in st["files"] if not f.get("nb")]
            olds = {}
            for f in todo:
                if f["pre"] is not None:
                    olds[f["path"]] = ws.git(["cat-file", "blob", f["pre"]], top)
            for f in todo:
                full = paths[f["path"]]
                existed = os.path.lexists(full)
                backup = None
                if existed:
                    if os.path.islink(full):
                        raise ValueError("无法安全撤回符号链接：" + f["path"])
                    with open(full, "rb") as fh:
                        backup = fh.read()
                if backup is None:
                    matches = f["post"] is None
                else:
                    digest = ws.sha256_of(backup) if st.get("v") == 2 else ws.blob_sha(backup, f["post"])
                    matches = digest == f["post"]
                if not matches:
                    raise ValueError("文件已变更，请重新核对：" + f["path"])
                if f["pre"] is None:
                    if existed:
                        os.remove(full)
                    ws.remove_empty_dirs(full, top)
                else:
                    api._replace_undo_file(full, olds[f["path"]], ".rt_undo.tmp")
                applied.append((full, backup))
        except Exception as e:
            for full, backup in reversed(applied):
                try:
                    if backup is None:
                        if os.path.lexists(full):
                            os.remove(full)
                        ws.remove_empty_dirs(full, top)
                    else:
                        api._replace_undo_file(full, backup, ".rt_undo_rb.tmp")
                except Exception as rb_err:
                    api.logger.warning("Undo rollback failed for %s: %s", self.id, rb_err, exc_info=True)
            return False, "撤回出错：%s" % e
        with self.lock:
            self.meta["steps"] = {**self.meta["steps"], str(seq): {**st, "undone": True}}
            self.save_meta()
        nb = len(st["files"]) - len(todo)
    self.add_message("系统", "已撤回 %s 的这一步（%d 个文件%s）" % (ai, len(todo), "，另有 %d 个撤不回" % nb if nb else ""))
    return True, ""

# ---------- 发言、排队、叫 AI ----------
