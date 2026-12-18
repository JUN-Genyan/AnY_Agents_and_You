import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge.version import API_REVISION, RUNTIME_ABI, VERSION


def _load_script(name: str):
    path = Path(__file__).resolve().parents[1] / "packaging" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"any_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AppBundleBuildTests(unittest.TestCase):
    def test_reproducible_companion_and_member_archives(self):
        import io
        import shutil
        from bridge import member_package

        app = _load_script("build_app_bundle")
        mcp = _load_script("build_mcp")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "static").mkdir()
            for src in ("bridge/z.py", "bridge/a.py", "bridge/pal/os.py", "bridge/routes/rooms.py", "bridge/catalog/c.json",
                        "bridge/presets/p.json", "LICENSE", "packaging/member-readme.md",
                        "packaging/start-member.bat", "packaging/start-member.command"):
                (root / src).parent.mkdir(exist_ok=True, parents=True)
                (root / src).write_bytes(src.encode())
            self.assertEqual(member_package.build(root).read_bytes(), app._build_member_zip_bytes(root))
            with zipfile.ZipFile(member_package.build(root)) as archive:
                self.assertIn("bridge/routes/rooms.py", archive.namelist())
            first = mcp.build(root / "first").read_bytes()
            for name in (*mcp.BRIDGE_SOURCES, "website/mcp-setup.md", "LICENSE", "pyproject.toml"):
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(mcp.ROOT / name, root / name)
            mcp.ROOT = root
            self.assertEqual(first, mcp.build(root / "second").read_bytes())
            with zipfile.ZipFile(io.BytesIO(first)) as z:
                self.assertTrue(all(entry.date_time == (1980, 1, 1, 0, 0, 0) for entry in z.infolist()))


    def test_build_bundle_contains_required_entries_and_valid_checksums(self):
        build_app_bundle = _load_script("build_app_bundle")
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            result = build_app_bundle.build_bundle(root, out_dir)
            archive_path = result["path"]
            self.assertEqual(archive_path.name, f"AnY-App-{VERSION}.zip")
            self.assertTrue(archive_path.is_file())
            self.assertEqual(result["version"], VERSION)
            self.assertEqual(result["api_revision"], API_REVISION)
            self.assertEqual(result["runtime_abi"], RUNTIME_ABI)
            self.assertEqual(result["size"], archive_path.stat().st_size)
            self.assertEqual(result["sha256"], hashlib.sha256(archive_path.read_bytes()).hexdigest())

            sha_file = out_dir / f"{archive_path.name}.sha256"
            self.assertTrue(sha_file.is_file())
            self.assertIn(result["sha256"], sha_file.read_text(encoding="utf-8"))

            with zipfile.ZipFile(archive_path, "r") as zf:
                self.assertIsNone(zf.testzip())
                names = set(zf.namelist())
                self.assertIn("BUNDLE.json", names)
                self.assertIn("CHECKSUMS.json", names)
                self.assertIn("index.html", names)
                self.assertIn("static/member-connector.zip", names)
                self.assertIn("bridge/version.py", names)
                self.assertFalse(any("__pycache__" in n or n.startswith("data/") for n in names))

                meta = json.loads(zf.read("BUNDLE.json").decode("utf-8"))
                self.assertEqual(meta["app"], "AnY")
                self.assertEqual(meta["version"], VERSION)
                self.assertEqual(meta["api_revision"], API_REVISION)
                self.assertEqual(meta["runtime_abi"], RUNTIME_ABI)

                checksums = json.loads(zf.read("CHECKSUMS.json").decode("utf-8"))
                self.assertEqual(set(checksums.keys()), names - {"CHECKSUMS.json"})
                for rel, expected_sha in checksums.items():
                    self.assertEqual(hashlib.sha256(zf.read(rel)).hexdigest(), expected_sha)

    def test_build_bundle_is_deterministic_across_repeated_runs(self):
        build_app_bundle = _load_script("build_app_bundle")
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            r1 = build_app_bundle.build_bundle(root, Path(tmp1))
            r2 = build_app_bundle.build_bundle(root, Path(tmp2))
            self.assertEqual(r1["sha256"], r2["sha256"])
            self.assertEqual(r1["path"].read_bytes(), r2["path"].read_bytes())

    def test_check_runtime_abi_accepts_current_bridge_imports(self):
        check_runtime_abi = _load_script("check_runtime_abi")
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(check_runtime_abi.check_tree(root), [])
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp)
            (fake / "bridge").mkdir()
            (fake / "bridge_boot.py").write_text("import json\n", encoding="utf-8")
            (fake / "bridge" / "__init__.py").write_text("", encoding="utf-8")
            (fake / "bridge" / "bad.py").write_text("import nonexistent_third_party_pkg\n", encoding="utf-8")
            errors = check_runtime_abi.check_tree(fake)
            self.assertEqual(len(errors), 1)
            self.assertIn("nonexistent_third_party_pkg", errors[0])

    def test_check_shell_abi_detects_shell_changes_and_blocks_stale_lock_update(self):
        check_runtime_abi = _load_script("check_runtime_abi")
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(check_runtime_abi.check_shell_abi(root), [])

        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp)
            (fake / "bridge").mkdir()
            (fake / "packaging").mkdir()
            (fake / "website").mkdir()
            (fake / "desktop_electron" / "renderer").mkdir(parents=True)
            (fake / "bridge_boot.py").write_text("print('boot')\n", encoding="utf-8")
            (fake / "roundtable.py").write_text("print('rt')\n", encoding="utf-8")
            (fake / "desktop_electron" / "core.cjs").write_text("// core\n", encoding="utf-8")
            (fake / "bridge" / "version.py").write_text('VERSION = "2.9.0"\nRUNTIME_ABI = 4\n', encoding="utf-8")
            (fake / "website" / "update.json").write_text(json.dumps({"runtime_abi": 3}), encoding="utf-8")
            check_runtime_abi.update_abi_lock(fake)
            self.assertEqual(check_runtime_abi.check_shell_abi(fake), [])

            # Editing a shell file without updating lock must fail
            (fake / "desktop_electron" / "core.cjs").write_text("// changed core\n", encoding="utf-8")
            errs = check_runtime_abi.check_shell_abi(fake)
            self.assertTrue(any("desktop_electron/core.cjs" in e for e in errs))

            # If published ABI catches up to RUNTIME_ABI, --update-abi-lock must refuse until bumped
            (fake / "website" / "update.json").write_text(json.dumps({"runtime_abi": 4}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                check_runtime_abi.update_abi_lock(fake)


if __name__ == "__main__":
    unittest.main()
