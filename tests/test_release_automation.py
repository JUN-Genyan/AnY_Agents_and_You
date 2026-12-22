"""Tests for packaging/release_all.py and packaging/release_with_opencode.py."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _load(rel: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RELEASE_ALL = _load("packaging/release_all.py", "any_release_all")
OPENCODE_RELEASE = _load("packaging/release_with_opencode.py", "any_release_with_opencode")
CHECK_VERSIONS = _load("packaging/check_versions.py", "any_check_versions")


class ReleaseAutomationTests(unittest.TestCase):
    def test_next_patch_version(self):
        self.assertEqual(RELEASE_ALL.next_patch_version("2.8.98"), "2.8.99")
        self.assertEqual(RELEASE_ALL.next_patch_version("2.8.99"), "2.8.100")
        with self.assertRaises(ValueError):
            RELEASE_ALL.next_patch_version("2.8")

    def test_bump_and_website_sync_pass_check_versions_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            # Copy minimal real files from repo to verify exact synchronization.
            rel_files = [
                "bridge/version.py",
                "pyproject.toml",
                "desktop_electron/package.json",
                "desktop_electron/package-lock.json",
                "packaging/any-desktop.iss",
                "website/update.json",
                "website/cli-release.json",
                *RELEASE_ALL.WEBSITE_HTML_FILES,
            ]
            for rel in rel_files:
                src = ROOT / rel
                dst = troot / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

            cur = RELEASE_ALL.read_current_versions(troot)
            # CI runs this suite mid-release too: after the bump commit but before
            # the website sync commit, version.py is already ahead of the version
            # tokens still present in the HTML pages. Normalize the fixture down to
            # the previous release first so the simulated cycle below always starts
            # from the same consistent state, regardless of the checkout phase.
            def _prev_patch(version: str) -> str:
                major, minor, patch = (int(part) for part in version.split("."))
                if patch > 0:
                    return f"{major}.{minor}.{patch - 1}"
                if minor > 0:
                    return f"{major}.{minor - 1}.0"
                return f"{major - 1}.0.0"

            old_v = _prev_patch(cur["version"])
            old_cv = _prev_patch(cur["cli_version"])
            new_v = cur["version"]
            new_cv = cur["cli_version"]
            RELEASE_ALL.bump_source_versions(
                troot,
                old_version=new_v,
                new_version=old_v,
                old_cli_version=new_cv,
                new_cli_version=old_cv,
            )

            changed_bump = RELEASE_ALL.bump_source_versions(
                troot,
                old_version=old_v,
                new_version=new_v,
                old_cli_version=old_cv,
                new_cli_version=new_cv,
            )
            self.assertGreaterEqual(len(changed_bump), 5)
            self.assertEqual(CHECK_VERSIONS.check_versions(troot, published=False), [])

            fake_assets = {
                f"AnY-Setup-{new_v}.exe": {"size": 158000001, "sha256": "a" * 64},
                f"AnY-Portable-{new_v}.exe": {"size": 16800002, "sha256": "b" * 64},
                f"AnY-App-{new_v}.zip": {"size": 2100003, "sha256": "c" * 64},
                f"AnY-{new_v}-macOS-arm64.dmg": {"size": 137000004, "sha256": "d" * 64},
                f"AnY-{new_v}-macOS-x86_64.dmg": {"size": 145000005, "sha256": "e" * 64},
                f"AnY-{new_v}-macOS-Python.zip": {"size": 3290006, "sha256": "f" * 64},
                f"AnY-MCP-{new_v}.zip": {"size": 29707, "sha256": "1" * 64},
            }
            changed_web = RELEASE_ALL.sync_website_metadata(
                troot,
                old_version=old_v,
                new_version=new_v,
                old_cli_version=old_cv,
                new_cli_version=new_cv,
                api_revision=cur["api_revision"],
                runtime_abi=cur["runtime_abi"],
                notes="测试发布说明",
                cli_notes="测试 CLI 说明",
                assets=fake_assets,
            )
            self.assertGreaterEqual(len(changed_web), 9)
            self.assertEqual(CHECK_VERSIONS.check_versions(troot, published=True), [])

            # Verify no stale old desktop/CLI version remains in download.html or index.html
            dl_html = (troot / "website" / "download.html").read_text(encoding="utf-8")
            self.assertNotIn(old_v, dl_html)
            self.assertNotIn(old_cv, dl_html)
            self.assertIn(f"AnY-Setup-{new_v}.exe", dl_html)
            self.assertIn(new_cv, dl_html)

            update_json = json.loads((troot / "website" / "update.json").read_text(encoding="utf-8"))
            self.assertEqual(update_json["sha256"], "a" * 64)
            self.assertEqual(update_json["portable"]["sha256"], "b" * 64)
            self.assertEqual(update_json["bundle"]["sha256"], "c" * 64)

    def test_state_roundtrip_and_handoff_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            sf = Path(tmp) / "state.json"
            st = RELEASE_ALL.ReleaseState(
                old_version="2.8.98",
                new_version="2.8.99",
                old_cli_version="2.8.88",
                new_cli_version="2.8.89",
                handoff_summary="修复 Windows mkdtemp ACL 权限问题并新增自动化发布脚本",
                release_commit="1" * 40,
                website_commit="2" * 40,
                completed_steps=["preflight", "bump"],
                runs={"cli": 101, "bundle": 102, "windows_build": 103, "windows_publish": 104, "macos_build": 105, "macos_publish": 106, "companion_publish": 107, "pages": 108},
                assets={"AnY-Setup-2.8.99.exe": {"size": 12345, "sha256": "a" * 64}},
                live_cli={"name": "any-cli-1111.tar.gz", "size": 9999, "sha256": "b" * 64},
            )
            st.save(sf)
            loaded = RELEASE_ALL.ReleaseState.load(sf)
            self.assertEqual(loaded.new_version, "2.8.99")
            self.assertEqual(loaded.runs["pages"], 108)
            md = RELEASE_ALL.format_handoff_entry(loaded, now=dt.datetime(2026, 12, 22, 20, 0))
            self.assertIn("AnY 2.8.99 / CLI 2.8.89", md)
            self.assertIn("12345", md)
            self.assertIn("a" * 64, md)

    def test_opencode_wrapper_builds_safe_command_and_prompt(self):
        prompt = OPENCODE_RELEASE.build_release_prompt(
            version="2.8.99",
            cli_version="2.8.89",
            notes="修复 Windows CLI 权限问题",
            apple_runner="macos-26",
            resume=True,
        )
        self.assertIn("packaging/release_all.py", prompt)
        self.assertIn("--version 2.8.99", prompt)
        self.assertIn("--cli-version 2.8.89", prompt)
        self.assertIn("--resume", prompt)
        cmd = OPENCODE_RELEASE.build_opencode_command(
            prompt=prompt,
            model="zhipu/glm-5.3",
            title="AnY Release 2.8.99",
            archived=True,
            opencode_bin="opencode.cmd",
        )
        self.assertEqual(cmd[:8], ["opencode.cmd", "run", "--standalone", "--auto", "--title", "AnY Release 2.8.99", "--model", "zhipu/glm-5.3"])
        self.assertIn("--archived", cmd)
        self.assertEqual(cmd[-1], prompt)


if __name__ == "__main__":
    unittest.main()
