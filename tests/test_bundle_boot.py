import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge_boot
from bridge import common, server_runtime


def _write_generation(
    app_dir: Path,
    dir_name: str,
    *,
    version: str = "2.9.1",
    runtime_abi: int = 1,
    bundle_sha: str = "a" * 64,
    files: dict[str, bytes] | None = None,
    write_complete: bool = True,
) -> Path:
    gen = app_dir / dir_name
    gen.mkdir(parents=True, exist_ok=True)
    payload = dict(files or {})
    payload.setdefault("index.html", b"<html><body>AnY Hot</body></html>")
    payload.setdefault("static/app.js", b"console.log('ok');")
    payload.setdefault(
        "bridge/version.py",
        f'VERSION = "{version}"\nCLI_VERSION = "2.8.55"\nAPI_REVISION = 3\nRUNTIME_ABI = {runtime_abi}\n'.encode("utf-8"),
    )
    payload.setdefault("bridge/__init__.py", b"")
    checksums: dict[str, str] = {}
    for rel, data in sorted(payload.items()):
        target = gen.joinpath(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        checksums[rel] = hashlib.sha256(data).hexdigest()
    meta = {
        "app": "AnY",
        "version": version,
        "api_revision": 3,
        "runtime_abi": runtime_abi,
    }
    meta_bytes = (json.dumps(meta, indent=2) + "\n").encode("utf-8")
    (gen / "BUNDLE.json").write_bytes(meta_bytes)
    checksums["BUNDLE.json"] = hashlib.sha256(meta_bytes).hexdigest()
    (gen / "CHECKSUMS.json").write_text(json.dumps(checksums, indent=2) + "\n", encoding="utf-8")
    if write_complete:
        (gen / ".complete").write_text(bundle_sha + "\n", encoding="utf-8")
    return gen


class BundleBootTests(unittest.TestCase):
    def test_generation_rejects_unlisted_nested_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            gen = _write_generation(Path(tmp), "release-2.9.1-aaaaaaaaaaaa")
            bridge_boot.verify_generation(gen, "a" * 64, 1)
            (gen / "bridge" / "unlisted.py").write_text("# extra", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "未登记"):
                bridge_boot.verify_generation(gen, "a" * 64, 1)

    @unittest.skipIf(os.name == "nt", "symlink creation requires Windows privileges")
    def test_generation_root_cannot_be_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp, "app")
            app.mkdir()
            gen = _write_generation(Path(tmp), "outside")
            (app / "release-linked").symlink_to(gen, target_is_directory=True)
            entry = bridge_boot._valid_entry_dir(app, {"dir": "release-linked"})
            with self.assertRaises(ValueError):
                bridge_boot.verify_generation(entry, "a" * 64, 1)

    def test_activate_skips_unfrozen_and_msix(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "data" / "app"
            _write_generation(app_dir, "release-2.9.1-aaaaaaaaaaaa")
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": "release-2.9.1-aaaaaaaaaaaa",
                            "version": "2.9.1",
                            "api_revision": 3,
                            "runtime_abi": 1,
                            "sha256": "a" * 64,
                        }
                    }
                ),
                encoding="utf-8",
            )
            env = {"ROUNDTABLE_LOG_DIR": str(Path(tmp) / "data")}
            path_list: list[str] = []
            self.assertIsNone(bridge_boot.activate_bundle(False, str(Path(tmp) / "roundtable.py"), 1, environ=env, sys_path=path_list))
            self.assertEqual(path_list, [])
            self.assertNotIn("ANY_ACTIVE_BUNDLE_DIR", env)

            msix_env = dict(env, ANY_DISTRIBUTION_CHANNEL="microsoft_store")
            self.assertIsNone(
                bridge_boot.activate_bundle(
                    True,
                    str(Path(tmp) / "WindowsApps" / "AnYCore.exe"),
                    1,
                    environ=msix_env,
                    sys_path=path_list,
                )
            )
            self.assertEqual(path_list, [])

    def test_activate_verifies_checksums_and_rejects_tampered_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "resources" / "core" / "AnYCore.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            data_dir = Path(tmp) / "data"
            app_dir = data_dir / "app"
            prev_sha = "b" * 64
            curr_sha = "a" * 64
            prev = _write_generation(app_dir, "release-2.9.0-bbbbbbbbbbbb", version="2.9.0", bundle_sha=prev_sha)
            curr = _write_generation(app_dir, "release-2.9.1-aaaaaaaaaaaa", version="2.9.1", bundle_sha=curr_sha)
            state = {
                "active": {
                    "dir": curr.name,
                    "version": "2.9.1",
                    "api_revision": 3,
                    "runtime_abi": 1,
                    "sha256": curr_sha,
                },
                "previous": {
                    "dir": prev.name,
                    "version": "2.9.0",
                    "api_revision": 3,
                    "runtime_abi": 1,
                    "sha256": prev_sha,
                },
                "pending": {"dir": curr.name, "attempts": 0},
            }
            (app_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")

            env = {"ROUNDTABLE_LOG_DIR": str(data_dir)}
            path_list = ["existing"]
            activated = bridge_boot.activate_bundle(True, str(exe), 1, environ=env, sys_path=path_list)
            self.assertEqual(activated, curr.resolve())
            self.assertEqual(path_list[0], str(curr.resolve()))
            self.assertEqual(env["ANY_ACTIVE_BUNDLE_DIR"], str(curr.resolve()))

            # Tampering a file inside the active generation forces rollback to previous.
            (curr / "index.html").write_bytes(b"<html>tampered</html>")
            env2 = {"ROUNDTABLE_LOG_DIR": str(data_dir)}
            path_list2: list[str] = []
            rolled_back = bridge_boot.activate_bundle(True, str(exe), 1, environ=env2, sys_path=path_list2)
            self.assertEqual(rolled_back, prev.resolve())
            saved = json.loads((app_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["active"]["dir"], prev.name)
            self.assertIsNone(saved.get("pending"))

    def test_runtime_abi_mismatch_clears_stale_active_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            app_dir = data_dir / "app"
            gen = _write_generation(app_dir, "release-2.9.1-aaaaaaaaaaaa", runtime_abi=1)
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": gen.name,
                            "version": "2.9.1",
                            "api_revision": 3,
                            "runtime_abi": 1,
                            "sha256": "a" * 64,
                        },
                        "pending": {"dir": gen.name, "attempts": 0},
                    }
                ),
                encoding="utf-8",
            )
            env = {"ROUNDTABLE_LOG_DIR": str(data_dir)}
            path_list: list[str] = []
            self.assertIsNone(bridge_boot.activate_bundle(True, str(Path(tmp) / "AnYCore.exe"), 2, environ=env, sys_path=path_list))
            self.assertEqual(path_list, [])
            saved = json.loads((app_dir / "state.json").read_text(encoding="utf-8"))
            self.assertIsNone(saved.get("active"))
            self.assertIsNone(saved.get("pending"))

    def test_pending_attempts_threshold_triggers_rollback_and_healthy_clears_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            app_dir = data_dir / "app"
            old = _write_generation(app_dir, "release-2.8.9-cccccccccccc", version="2.8.9", bundle_sha="c" * 64)
            prev = _write_generation(app_dir, "release-2.9.0-bbbbbbbbbbbb", version="2.9.0", bundle_sha="b" * 64)
            curr = _write_generation(app_dir, "release-2.9.1-aaaaaaaaaaaa", version="2.9.1", bundle_sha="a" * 64)
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": curr.name,
                            "version": "2.9.1",
                            "api_revision": 3,
                            "runtime_abi": 1,
                            "sha256": "a" * 64,
                        },
                        "previous": {
                            "dir": prev.name,
                            "version": "2.9.0",
                            "api_revision": 3,
                            "runtime_abi": 1,
                            "sha256": "b" * 64,
                        },
                        "pending": {"dir": curr.name, "attempts": 0},
                    }
                ),
                encoding="utf-8",
            )
            env = {"ROUNDTABLE_LOG_DIR": str(data_dir)}
            # Attempt 1 & 2 succeed in activating and incrementing attempts.
            self.assertEqual(bridge_boot.activate_bundle(True, str(Path(tmp) / "AnYCore.exe"), 1, environ=env, sys_path=[]), curr.resolve())
            self.assertEqual(json.loads((app_dir / "state.json").read_text(encoding="utf-8"))["pending"]["attempts"], 1)
            self.assertEqual(bridge_boot.activate_bundle(True, str(Path(tmp) / "AnYCore.exe"), 1, environ=env, sys_path=[]), curr.resolve())
            self.assertEqual(json.loads((app_dir / "state.json").read_text(encoding="utf-8"))["pending"]["attempts"], 2)

            # Next boot sees attempts >= 2 -> rolls back to previous.
            self.assertEqual(bridge_boot.activate_bundle(True, str(Path(tmp) / "AnYCore.exe"), 1, environ=env, sys_path=[]), prev.resolve())
            saved = json.loads((app_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["active"]["dir"], prev.name)
            self.assertIsNone(saved.get("pending"))

            # Mark healthy prunes stale release-2.8.9 while retaining active (2.9.0) and previous if any.
            bridge_boot.mark_bundle_healthy(data_dir)
            self.assertTrue(prev.is_dir())
            self.assertFalse(old.is_dir())

    def test_common_here_uses_active_bundle_dir_when_frozen(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            bundle_dir.mkdir()
            self.assertEqual(
                common.resolve_here(frozen=True, meipass=str(Path(tmp) / "_meipass"), executable=str(Path(tmp) / "AnYCore.exe"), environ={"ANY_ACTIVE_BUNDLE_DIR": str(bundle_dir)}),
                str(bundle_dir.resolve()),
            )
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(Path(tmp) / "AnYCore.exe")):
                self.assertEqual(server_runtime.installation(), os.path.realpath(sys.executable))

    def test_read_base_runtime_abi_falls_back_to_frozen_module_without_polluting_sys_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty_meipass = Path(tmp) / "meipass"
            empty_meipass.mkdir()
            fake_pkg = types.ModuleType("bridge")
            fake_ver = types.ModuleType("bridge.version")
            fake_ver.RUNTIME_ABI = 7
            with patch.dict(sys.modules, {"bridge": fake_pkg, "bridge.version": fake_ver}):
                abi = bridge_boot.read_base_runtime_abi(True, meipass=str(empty_meipass))
                self.assertEqual(abi, 7)
                self.assertNotIn("bridge", sys.modules)
                self.assertNotIn("bridge.version", sys.modules)

    def test_activate_handles_non_numeric_attempts_and_verify_checks_realpath_containment(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            app_dir = data_dir / "app"
            gen = _write_generation(app_dir, "release-2.9.1-aaaaaaaaaaaa")
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": gen.name,
                            "version": "2.9.1",
                            "api_revision": 3,
                            "runtime_abi": 1,
                            "sha256": "a" * 64,
                        },
                        "pending": {"dir": gen.name, "attempts": "bad"},
                    }
                ),
                encoding="utf-8",
            )
            env = {"ROUNDTABLE_LOG_DIR": str(data_dir)}
            activated = bridge_boot.activate_bundle(True, str(Path(tmp) / "AnYCore.exe"), 1, environ=env, sys_path=[])
            self.assertEqual(activated, gen.resolve())
            self.assertEqual(json.loads((app_dir / "state.json").read_text(encoding="utf-8"))["pending"]["attempts"], 1)

            outside = Path(tmp) / "outside.txt"
            outside.write_bytes(b"escape")
            with patch.object(Path, "resolve", return_value=outside.resolve()):
                with self.assertRaises(ValueError):
                    bridge_boot.verify_generation(gen, "a" * 64, 1)

    def test_base_version_rejects_older_bundle_even_with_matching_runtime_abi(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            app_dir = data_dir / "app"
            _write_generation(app_dir, "release-2.8.9-bbbbbbbbbbbb", version="2.8.9", runtime_abi=2, bundle_sha="b" * 64)
            _write_generation(app_dir, "release-2.9.0-aaaaaaaaaaaa", version="2.9.0", runtime_abi=2, bundle_sha="a" * 64)
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": "release-2.9.0-aaaaaaaaaaaa",
                            "version": "2.9.0",
                            "api_revision": 3,
                            "runtime_abi": 2,
                            "sha256": "a" * 64,
                        },
                        "previous": {
                            "dir": "release-2.8.9-bbbbbbbbbbbb",
                            "version": "2.8.9",
                            "api_revision": 3,
                            "runtime_abi": 2,
                            "sha256": "b" * 64,
                        },
                        "pending": None,
                    }
                ),
                encoding="utf-8",
            )
            env = {"ROUNDTABLE_LOG_DIR": str(data_dir)}
            path_list: list[str] = []
            self.assertIsNone(
                bridge_boot.activate_bundle(
                    True,
                    str(Path(tmp) / "AnYCore.exe"),
                    2,
                    environ=env,
                    sys_path=path_list,
                    base_version="2.9.0",
                )
            )
            self.assertEqual(path_list, [])
            saved = json.loads((app_dir / "state.json").read_text(encoding="utf-8"))
            self.assertIsNone(saved.get("active"))
            self.assertIsNone(saved.get("previous"))

    def test_roundtable_subcommands_activate_bundle_before_importing_bridge(self):
        import roundtable

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            app_dir = data_dir / "app"
            gen = _write_generation(
                app_dir,
                "release-9.9.9-aaaaaaaaaaaa",
                version="9.9.9",
                runtime_abi=2,
                bundle_sha="a" * 64,
                files={
                    "bridge/detached_jobs.py": b"def main(args):\n    print('HOT_DETACHED:' + ','.join(args))\n    return 0\n"
                },
            )
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": gen.name,
                            "version": "9.9.9",
                            "api_revision": 3,
                            "runtime_abi": 2,
                            "sha256": "a" * 64,
                        },
                        "previous": None,
                        "pending": {"dir": gen.name, "attempts": 0},
                    }
                ),
                encoding="utf-8",
            )
            calls: list[tuple[bool, str | None]] = []
            real_activate = bridge_boot.activate_bundle

            def spy_activate(frozen, exe, abi, **kwargs):
                calls.append((bool(kwargs.get("track_pending", True)), kwargs.get("base_version")))
                return real_activate(frozen, exe, abi, **kwargs)

            fake_mod = types.ModuleType("bridge.detached_jobs")
            fake_mod.main = lambda _args: 0
            with patch.object(roundtable, "ensure_stdio"), \
                 patch.object(sys, "frozen", True, create=True), \
                 patch.object(sys, "_MEIPASS", str(Path(tmp) / "meipass"), create=True), \
                 patch.object(sys, "argv", ["AnYCore.exe", "detached-job", "job.json"]), \
                 patch.object(bridge_boot, "read_base_runtime_info", return_value=(2, "2.8.82")), \
                 patch.object(bridge_boot, "activate_bundle", side_effect=spy_activate), \
                 patch.dict(os.environ, {"ROUNDTABLE_LOG_DIR": str(data_dir)}, clear=False), \
                 patch.dict(sys.modules, {"bridge.detached_jobs": fake_mod}):
                with self.assertRaises(SystemExit) as ctx:
                    roundtable.main()
                self.assertEqual(ctx.exception.code, 0)
            self.assertEqual(calls, [(False, "2.8.82")])
            saved = json.loads((app_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["pending"]["attempts"], 0)

    def test_activate_clears_inherited_active_bundle_dir_when_not_activated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "resources" / "core" / "AnYCore.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            meipass = root / "resources" / "core" / "_internal"
            meipass.mkdir(parents=True)
            data_dir = root / "data"
            app_dir = data_dir / "app"
            stale = _write_generation(
                app_dir,
                "release-2.8.88-aaaaaaaaaaaa",
                version="2.8.88",
                runtime_abi=3,
                bundle_sha="a" * 64,
            )
            (app_dir / "state.json").write_text(
                json.dumps(
                    {
                        "active": {
                            "dir": stale.name,
                            "version": "2.8.88",
                            "api_revision": 3,
                            "runtime_abi": 3,
                            "sha256": "a" * 64,
                        },
                        "previous": None,
                        "pending": None,
                    }
                ),
                encoding="utf-8",
            )

            # Case 1: ABI mismatch (e.g. upgrading installer from ABI 3 hot bundle to ABI 4 base)
            env = {
                "ROUNDTABLE_LOG_DIR": str(data_dir),
                "ANY_ACTIVE_BUNDLE_DIR": str(stale.resolve()),
            }
            path_list: list[str] = []
            self.assertIsNone(
                bridge_boot.activate_bundle(
                    True,
                    str(exe),
                    4,
                    environ=env,
                    sys_path=path_list,
                    base_version="2.8.90",
                )
            )
            self.assertEqual(path_list, [])
            self.assertNotIn("ANY_ACTIVE_BUNDLE_DIR", env)
            self.assertEqual(
                common.resolve_here(
                    frozen=True,
                    meipass=str(meipass),
                    executable=str(exe),
                    environ=env,
                ),
                str(meipass),
            )

            # Case 2: No active bundle in state.json (already cleared), stale env still inherited
            env_empty = {
                "ROUNDTABLE_LOG_DIR": str(data_dir),
                "ANY_ACTIVE_BUNDLE_DIR": str(stale.resolve()),
            }
            self.assertIsNone(
                bridge_boot.activate_bundle(
                    True,
                    str(exe),
                    4,
                    environ=env_empty,
                    sys_path=[],
                    base_version="2.8.90",
                )
            )
            self.assertNotIn("ANY_ACTIVE_BUNDLE_DIR", env_empty)

            # Case 3: MSIX / unfrozen still strips stale inherited variable
            env_msix = {
                "ROUNDTABLE_LOG_DIR": str(data_dir),
                "ANY_DISTRIBUTION_CHANNEL": "microsoft_store",
                "ANY_ACTIVE_BUNDLE_DIR": str(stale.resolve()),
            }
            self.assertIsNone(
                bridge_boot.activate_bundle(
                    True,
                    str(root / "WindowsApps" / "AnYCore.exe"),
                    4,
                    environ=env_msix,
                    sys_path=[],
                    base_version="2.8.90",
                )
            )
            self.assertNotIn("ANY_ACTIVE_BUNDLE_DIR", env_msix)


if __name__ == "__main__":
    unittest.main()
