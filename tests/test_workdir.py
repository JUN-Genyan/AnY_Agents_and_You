import os, sys, tempfile, time, unittest, subprocess
import threading
from pathlib import Path
from unittest import mock
os.environ["ROUNDTABLE_LOG_DIR"] = tempfile.mkdtemp(prefix="rt_wd_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import room as R, agents, app_settings, common, workspace as ws
ROOM = None   # 这个测试文件当前在用的会议


def new_room(title, ann="", wd=None):
    global ROOM
    ROOM = R.rooms.create(title, ann, wd)
    return ROOM.id

calls = []


def fake(ai, prompt, sid, imgs, mode=None, room=None):
    calls.append((ai, mode, prompt, ROOM.workdir()))
    return True, "@用户 好了", sid or ("sid-" + ai), []


R.ai_caller = fake


def wait_idle():
    for _ in range(100):
        if not ROOM.busy_for():
            return
        time.sleep(0.05)


class T(unittest.TestCase):
    def setUp(self):
        calls.clear()

    def test_default_is_project(self):
        new_room("d%d" % time.time_ns())
        self.assertEqual(ROOM.workdir(), common.PROJECT)
        self.assertEqual(ROOM.api_state()["workdir"], common.PROJECT)

    def test_old_meeting_without_field(self):
        m = R.fix_meta({"title": "old"})
        self.assertEqual(m["workdir"], common.PROJECT)

    def test_other_folder_prompt_and_cmd(self):
        d = tempfile.mkdtemp(prefix="rt_other_")
        new_room("o%d" % time.time_ns(), "", d)
        self.assertEqual(ROOM.workdir(), d)
        ROOM.handle_message("你", "@claude 你好")
        wait_idle()
        self.assertEqual(calls[-1][3], d)
        cmd = agents.build_cmd("claude", "discuss", None, "claude", room=ROOM)
        # Native drivers receive room instructions separately from message deltas.
        self.assertIn("--append-system-prompt", cmd)
        self.assertIn("工作目录是 %s" % d, cmd[cmd.index("--append-system-prompt") + 1])
        self.assertIn("--add-dir", cmd)
        self.assertIn(common.LOG_DIR, cmd)
        self.assertIn(d, ROOM.handoff_cmd("claude"))
        self.assertEqual([m for m in R.rooms.listing() if m["id"] == ROOM.id][0]["workdir"], d)

    def test_non_git_work_mode_runs_and_warns_once(self):
        d = tempfile.mkdtemp(prefix="rt_nogit_")
        new_room("n%d" % time.time_ns(), "", d)
        self.assertFalse(ws.in_git(d))
        ROOM.set_mode("work")
        ROOM.handle_message("你", "@claude 干活")
        wait_idle()
        ROOM.handle_message("你", "@claude 再干")
        wait_idle()
        self.assertEqual([c[1] for c in calls], ["work", "work"])
        warns = [m for m in ROOM.messages if "不是 git 仓库" in m["text"]]
        self.assertEqual(len(warns), 1)


    def test_non_git_work_policy_can_block_execution(self):
        app_settings.save({"non_git_work_policy": "block"})
        try:
            d = tempfile.mkdtemp(prefix="rt_nogit_block_")
            new_room("nb%d" % time.time_ns(), "", d)
            ROOM.set_mode("work")
            ROOM.handle_message("你", "@claude 干活")
            wait_idle()
            self.assertEqual(calls, [])
            blocked = [m for m in ROOM.messages if "已阻止在非 Git 目录中执行" in m["text"]]
            self.assertEqual(len(blocked), 1)
        finally:
            app_settings.reset()

    def test_wrapup_generic_outside_project(self):
        d = tempfile.mkdtemp(prefix="rt_wrap_")
        new_room("w%d" % time.time_ns(), "", d)
        t = ROOM.wrapup_text()
        self.assertIn(d, t)
        self.assertNotIn("SKILL.md", t)
        d2 = tempfile.mkdtemp(prefix="rt_skill_")
        os.makedirs(os.path.join(d2, ".claude", "skills", "wrapup"))
        open(os.path.join(d2, ".claude", "skills", "wrapup", "SKILL.md"), "w").close()
        new_room("w2%d" % time.time_ns(), "", d2)
        self.assertIn("SKILL.md", ROOM.wrapup_text())

    def test_git_repo_elsewhere_snapshot(self):
        d = tempfile.mkdtemp(prefix="rt_repo_")
        subprocess.run(["git", "init", "-q", d], check=True)
        with open(os.path.join(d, "a.txt"), "w") as f:
            f.write("x")
        new_room("g%d" % time.time_ns(), "", d)
        self.assertTrue(ws.in_git(d))
        tree = ws.snapshot_tree(d)
        self.assertTrue(tree)
        top, _ = ws.git_dirs(d)
        self.assertTrue(os.path.basename(ws.snapshot_index(top)).startswith("snapshot-"))
        self.assertNotEqual(ws.snapshot_index(top), ws.snapshot_index(tempfile.mkdtemp()))   # 每个仓库一份

    def test_undo_step_rolls_back_on_partial_failure(self):
        d = tempfile.mkdtemp(prefix="rt_undo_")
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(["git", "-C", d, "config", "user.email", "test@example.com"], check=True)
        subprocess.run(["git", "-C", d, "config", "user.name", "Test"], check=True)
        fa = os.path.join(d, "a.txt")
        fb = os.path.join(d, "b.txt")
        with open(fa, "w", encoding="utf-8") as f:
            f.write("a-v1")
        with open(fb, "w", encoding="utf-8") as f:
            f.write("b-v1")
        subprocess.run(["git", "-C", d, "add", "a.txt", "b.txt"], check=True)
        subprocess.run(["git", "-C", d, "commit", "-q", "-m", "init"], check=True)
        new_room("undo%d" % time.time_ns(), "", d)
        pre1 = ws.snapshot_tree(d)
        with open(fa, "w", encoding="utf-8") as f:
            f.write("a-v2")
        with open(fb, "w", encoding="utf-8") as f:
            f.write("b-v2")
        seq1 = ROOM.record_step("claude", pre1, [{"path": fa}, {"path": fb}], 10.0, 11.0)
        self.assertIsNotNone(seq1)
        real_replace = os.replace
        sentinel = Path(fa + ".rt_undo.tmp")
        sentinel.write_bytes(b"user file")

        def fail_on_b(src, dst):
            if os.path.basename(dst) == "b.txt" and src.endswith(".rt_undo.tmp"):
                raise PermissionError("locked b.txt")
            return real_replace(src, dst)

        with mock.patch("bridge.room.os.replace", side_effect=fail_on_b):
            ok, err = ROOM.undo_step(seq1)
        self.assertFalse(ok)
        self.assertIn("locked b.txt", err)
        with open(fa, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "a-v2")
        with open(fb, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "b-v2")
        self.assertFalse(ROOM.meta["steps"][str(seq1)]["undone"])
        self.assertEqual(sentinel.read_bytes(), b"user file")
        self.assertFalse(os.path.exists(fb + ".rt_undo.tmp"))

        # 先删掉新建文件再覆盖已有文件时失败，应把已删的新建文件恢复
        fnew = os.path.join(d, "0_new.txt")
        pre2 = ws.snapshot_tree(d)
        with open(fnew, "w", encoding="utf-8") as f:
            f.write("created-once")
        with open(fa, "w", encoding="utf-8") as f:
            f.write("a-v3")
        seq2 = ROOM.record_step("claude", pre2, [{"path": fnew}, {"path": fa}], 12.0, 13.0)

        def fail_on_a(src, dst):
            if os.path.basename(dst) == "a.txt" and src.endswith(".rt_undo.tmp"):
                raise PermissionError("locked a.txt")
            return real_replace(src, dst)

        with mock.patch("bridge.room.os.replace", side_effect=fail_on_a):
            ok2, _ = ROOM.undo_step(seq2)
        self.assertFalse(ok2)
        with open(fnew, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "created-once")
        with open(fa, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "a-v3")

    def test_undo_protects_previously_ignored_paths_and_unverified_legacy_additions(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            ws.git(["init", "-q"], d)
            # macOS /var and Windows short temp paths may be aliases of Git's root.
            d, _ = ws.git_dirs(d)
            room = R.rooms.create("ignore changes", "", d)
            rules = Path(d, ".gitignore")
            rules.write_bytes(b"settings.txt\nprivate/\n")
            Path(d, "private").mkdir()
            old = [Path(d, "settings.txt"), Path(d, "private/key.txt")]
            new = Path(d, "new.txt")
            for item in old:
                item.write_bytes(b"original")
            before = ws.snapshot_tree(d)
            rules.write_bytes(b"")
            for item in [*old, new]:
                item.write_bytes(b"modified")
            seq = room.record_step("claude", before, list(map(str, [rules, *old, new])), 1, 2)
            self.assertIsNotNone(seq, room.messages)
            step = room.meta["steps"][str(seq)]
            for entry in step["files"][1:3]:
                self.assertTrue(entry["nb"])
                self.assertNotIn("post_blob", entry)
            added = step["files"][-1]
            self.assertTrue(added.pop("confirmed_new"))
            self.assertFalse(room.undo_step(seq)[0])
            self.assertTrue(new.exists())
            added["confirmed_new"] = True
            self.assertEqual(room.undo_step(seq), (True, ""))
            self.assertFalse(new.exists())
            self.assertEqual([item.read_bytes() for item in old], [b"modified"] * 2)

    def test_sha256_snapshot_restores_existing_files_and_rejects_old_misclassified_deletions(self):
        with tempfile.TemporaryDirectory(prefix="rt_sha256_", ignore_cleanup_errors=True) as d:
            ws.git(["init", "-q", "--object-format=sha256"], d)
            old, new, unchanged = (Path(d, name) for name in ("old.txt", "new.txt", "unchanged.txt"))
            old.write_bytes(b"before")
            unchanged.write_bytes(b"same")
            room = R.rooms.create("sha256 undo", "", d)
            before = ws.snapshot_tree(d)
            old.write_bytes(b"after")
            new.write_bytes(b"added")
            seq = room.record_step("claude", before, [str(old), str(new), str(unchanged)], 1, 2)
            ok, error, plan = room.undo_preview(seq)
            self.assertTrue(ok, error)
            self.assertEqual(plan["items"], [{"path": "old.txt", "act": "还原"}, {"path": "new.txt", "act": "删除"}])
            step = room.meta["steps"][str(seq)]
            room.meta["steps"] = {str(seq): {**step, "files": [{**step["files"][0], "st": "A", "pre": None}]}}
            ok, error = room.undo_step(seq)
            self.assertFalse(ok)
            self.assertIn("原始存档中已存在", error)
            self.assertEqual(old.read_bytes(), b"after")
            room.meta["steps"] = {str(seq): step}
            self.assertEqual(room.undo_step(seq), (True, ""))
            self.assertEqual(old.read_bytes(), b"before")
            self.assertFalse(new.exists())
            with self.assertRaisesRegex(RuntimeError, "无法读取 Git 存档"):
                ws.tree_blobs(d, "f" * 64, ["missing.txt"])

    def test_snapshot_preserves_worktree_bytes_even_when_git_normalizes_them(self):
        with tempfile.TemporaryDirectory(prefix="rt_raw_", ignore_cleanup_errors=True) as d:
            ws.git(["init", "-q"], d)
            attrs, target = Path(d, ".gitattributes"), Path(d, "换行.txt")
            attrs.write_bytes(b"*.txt text eol=crlf\n")
            original = b"first\r\nsecond\r\n"
            target.write_bytes(original)
            ws.git(["add", "--", ".gitattributes", target.name], d)
            old_tree = ws.git(["write-tree"], d).decode().strip()
            self.assertEqual(ws.git(["cat-file", "blob", old_tree + ":" + target.name], d), b"first\nsecond\n")
            room = R.rooms.create("raw snapshot undo", "", d)
            before = ws.snapshot_tree(d)
            self.assertEqual(ws.git(["cat-file", "blob", before + ":" + target.name], d), original)
            self.assertEqual(ws.git(["write-tree"], d).decode().strip(), old_tree)
            target.write_bytes(b"new line\n")
            old_seq = room.record_step("claude", old_tree, [str(target)], 1, 2, raw_snapshot=False)
            self.assertIn("旧存档", room.undo_preview(old_seq)[1])
            seq = room.record_step("claude", before, [str(target)], 3, 4)
            self.assertEqual(room.undo_step(seq), (True, ""))
            self.assertEqual(target.read_bytes(), original)

    def test_snapshot_excludes_tracked_and_untracked_local_app_data(self):
        with tempfile.TemporaryDirectory(prefix="rt_snapshot_data_", ignore_cleanup_errors=True) as d:
            ws.git(["init", "-q"], d)
            data = Path(d, "custom data [app]")
            agents_dir = data / "agents.d"
            agents_dir.mkdir(parents=True)
            tracked, untracked = agents_dir / "tracked.json", agents_dir / "local.json"
            tracked.write_bytes(b"tracked fixture")
            untracked.write_bytes(b"untracked fixture")
            keep = Path(d, "work.txt")
            keep.write_bytes(b"before")
            ws.git(["add", "--", str(tracked), str(keep)], d)
            ws.git(["commit", "-qm", "test"], d)
            index = ws.git(["ls-files", "-z"], d)
            room = R.rooms.create("snapshot data isolation", "", d)
            with mock.patch.object(ws, "LOG_DIR", str(data)):
                tree = ws.snapshot_tree(d)
                self.assertEqual(ws.git(["ls-tree", "-r", "--name-only", tree], d), b"work.txt\n")
                keep.write_bytes(b"after")
                tracked.write_bytes(b"new fixture")
                seq = room.record_step("claude", tree, [str(keep), str(tracked), str(untracked)], 1, 2)
                step = room.meta["steps"][str(seq)]
                self.assertEqual([f["path"] for f in step["files"]], ["work.txt"])
                self.assertEqual(ws.git(["ls-tree", "-r", "--name-only", step["ref"]], d), b"work.txt\n")
                self.assertNotIn(ws.git(["rev-parse", "HEAD"], d).strip(), ws.git(["rev-list", step["ref"]], d).splitlines())
                self.assertEqual(ws.git(["ls-files", "-z"], d), index)
                self.assertEqual(untracked.read_bytes(), b"untracked fixture")

    def test_undo_respects_file_claims_and_keeps_paths_reserved_until_finished(self):
        with tempfile.TemporaryDirectory(prefix="rt_guard_undo_", ignore_cleanup_errors=True) as d:
            ws.git(["init", "-q"], d)
            target = Path(d, "file.txt")
            target.write_bytes(b"before")
            first = R.rooms.create("undo guard", "", d)
            other = R.rooms.create("writer", "", d)
            owner = (other.id, "codex")
            before = ws.snapshot_tree(d)
            target.write_bytes(b"after")
            seq = first.record_step("claude", before, [str(target)], 1, 2)
            self.assertTrue(first.undo_preview(seq)[0])
            try:
                self.assertTrue(R.guard.touch(owner, str(target))[0])
                self.assertFalse(first.undo_preview(seq)[0])
                ok, error = first.undo_step(seq)
                self.assertFalse(ok)
                self.assertIn("被占用", error)
                self.assertEqual(target.read_bytes(), b"after")
            finally:
                R.guard.release_turn(owner)

            replace = os.replace
            attempts = []

            def try_edit_while_restoring(src, dst):
                if dst == str(target):
                    attempts.append(R.guard.touch(owner, str(target))[0])
                return replace(src, dst)

            try:
                with mock.patch.object(R.os, "replace", side_effect=try_edit_while_restoring):
                    self.assertEqual(first.undo_step(seq), (True, ""))
                self.assertEqual(attempts, [False])
                self.assertTrue(R.guard.touch(owner, str(target))[0])
                self.assertEqual(target.read_bytes(), b"before")
            finally:
                R.guard.release_turn(owner)

    def test_concurrent_undo_previews_in_the_same_repo_finish(self):
        with tempfile.TemporaryDirectory(prefix="rt_concurrent_undo_", ignore_cleanup_errors=True) as d:
            ws.git(["init", "-q"], d)
            first = R.rooms.create("undo one", "", d)
            second = R.rooms.create("undo two", "", d)
            steps = []
            for room, name in ((first, "first.txt"), (second, "second.txt")):
                before = ws.snapshot_tree(d)
                target = Path(d, name)
                target.write_bytes(b"new")
                steps.append(room.record_step("claude", before, [str(target)], 1, 2))
            both_have_room_locks = threading.Barrier(2, timeout=10)
            git_dirs = ws.git_dirs
            results = {}

            def synchronized_git_dirs(path):
                result = git_dirs(path)
                both_have_room_locks.wait()
                return result

            def preview(room, seq):
                results[room.id] = room.undo_preview(seq)

            with mock.patch.object(ws, "git_dirs", side_effect=synchronized_git_dirs):
                workers = [threading.Thread(target=preview, args=(room, seq), daemon=True)
                           for room, seq in zip((first, second), steps, strict=True)]
                for worker in workers:
                    worker.start()
                for worker in workers:
                    worker.join(timeout=12)
            self.assertEqual(set(results), {first.id, second.id}, "parallel previews did not finish")
            self.assertTrue(all(result[0] for result in results.values()), results)

    def test_snapshot_skips_windows_reserved_and_unindexable_paths(self):
        d = tempfile.mkdtemp(prefix="rt_nul_")
        subprocess.run(["git", "init", "-q", d], check=True)
        os.makedirs(os.path.join(d, "sub"))
        with open(os.path.join(d, "ok.txt"), "w", encoding="utf-8") as f:
            f.write("before")
        with open(os.path.join(d, "sub", "keep.py"), "w", encoding="utf-8") as f:
            f.write("v = 1\n")

        if os.name == "nt":
            for rel in ("nul", os.path.join("sub", "nul")):
                with open("\\\\?\\" + os.path.join(d, rel), "wb") as f:
                    f.write(b"x" if rel == "nul" else b"")
            try:
                tree = ws.snapshot_tree(d)
                blobs = ws.tree_blobs(d, tree, ["ok.txt", "sub/keep.py"])
                self.assertTrue(blobs["ok.txt"])
                self.assertTrue(blobs["sub/keep.py"])
            finally:
                for rel in ("nul", os.path.join("sub", "nul")):
                    try:
                        os.unlink("\\\\?\\" + os.path.join(d, rel))
                    except OSError:
                        pass
        else:
            from unittest import mock
            real_git = ws.git

            def fake_git(args, cwd, env_extra=None, check=True, input_data=None):
                if args[:2] == ["add", "-A"] and ":(exclude,top,literal)nul" not in args:
                    raise RuntimeError("git add 失败：error: invalid path 'nul'\nerror: unable to add 'nul' to index\nfatal: adding files failed")
                if args[:2] == ["add", "-A"]:
                    return b""
                return real_git(args, cwd, env_extra=env_extra, check=check, input_data=input_data)

            with mock.patch("bridge.workspace.git", side_effect=fake_git):
                tree = ws.snapshot_tree(d)
                self.assertTrue(tree)



if __name__ == "__main__":
    unittest.main()
