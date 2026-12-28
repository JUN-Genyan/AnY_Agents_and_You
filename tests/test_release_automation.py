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
PRUNE_RELEASES = _load("packaging/prune_releases.py", "any_prune_releases")


class ReleaseAutomationTests(unittest.TestCase):
    def test_protected_tags_and_drafts_win_over_extra_removals(self):
        draft = {"draft": True, "tag_name": "v2.1.0"}
        kept, removed, versions = PRUNE_RELEASES.plan_release_cleanup([draft], protected_versions={"2.1.0"})
        self.assertEqual((kept, removed), ([draft], []))
        tags = ["v2.1.0", "cli-v2.2.0", "obsolete"]
        self.assertEqual(PRUNE_RELEASES.plan_tag_cleanup(
            tags, kept_desktop_versions=versions, kept_cli_versions={"2.2.0"}, delete_non_semver_tags=set(tags)
        ), (tags[:2], ["obsolete"]))

    def test_cleanup_only_touches_known_cache_and_never_follows_links(self):
        from unittest.mock import patch
        tidy = _load("packaging/tidy_workspace.py", "any_tidy")
        with tempfile.TemporaryDirectory() as tmp, patch.object(tidy, "_tracked_count", return_value=0):
            root = tidy.ROOT = Path(tmp)
            cache = root / "Microsoft/Windows/PowerShell/ModuleAnalysisCache"
            cache.parent.mkdir(parents=True)
            cache.write_text("cache")
            other = root / "Microsoft/notes.txt"
            other.write_text("personal")
            installer = root / "dist/AnY-Setup-2.10.2.exe"
            installer.parent.mkdir()
            installer.write_bytes(b"test")
            self.assertEqual([p for p, _ in tidy._find_disposable(True)], [cache])
            tidy._remove(cache)
            self.assertTrue(other.exists() and installer.exists())
            link = root / ".test-tmp"
            try:
                link.symlink_to(other.parent, target_is_directory=True)
            except OSError:
                self.skipTest("symlink support required")
            self.assertFalse(tidy._find_disposable(True))
            with self.assertRaises(ValueError):
                tidy._remove(link)
            self.assertTrue(other.exists())

    def test_next_version_kinds(self):
        self.assertEqual(RELEASE_ALL.next_patch_version("2.8.98"), "2.8.99")
        self.assertEqual(RELEASE_ALL.next_patch_version("2.8.99"), "2.8.100")
        self.assertEqual(RELEASE_ALL.next_version("2.8.104", "patch"), "2.8.105")
        self.assertEqual(RELEASE_ALL.next_version("2.8.104", "minor"), "2.9.0")
        self.assertEqual(RELEASE_ALL.next_version("2.8.104", "major"), "3.0.0")
        with self.assertRaises(ValueError):
            RELEASE_ALL.next_patch_version("2.8")
        with self.assertRaises(ValueError):
            RELEASE_ALL.next_version("2.8.104", "huge")

    def test_prune_releases_keeps_3_major_and_7_minor_plus_protected(self):
        majors = ["3.0.0", "2.9.0", "2.8.0", "2.7.0"]
        minors = [f"2.8.{p}" for p in (104, 102, 101, 100, 99, 98, 97, 96, 95)]
        releases = []
        for v in majors + minors:
            releases.append({"id": len(releases) + 1, "tag_name": f"v{v}", "draft": False, "assets": []})
        releases.append({"id": 999, "tag_name": "v2.8.63-unsigned-windows", "draft": True, "assets": []})
        keep_rels, del_rels, kept_vers = PRUNE_RELEASES.plan_release_cleanup(
            releases, keep_major=3, keep_minor=7, protected_versions={"2.7.0"}
        )
        # 3 newest majors (3.0.0, 2.9.0, 2.8.0) + protected (2.7.0) + 7 newest minors (104..97)
        self.assertIn("3.0.0", kept_vers)
        self.assertIn("2.9.0", kept_vers)
        self.assertIn("2.8.0", kept_vers)
        self.assertIn("2.7.0", kept_vers)
        self.assertIn("2.8.97", kept_vers)
        self.assertNotIn("2.8.96", kept_vers)
        self.assertNotIn("2.8.95", kept_vers)
        del_tags = {r["tag_name"] for r in del_rels}
        self.assertEqual(del_tags, {"v2.8.96", "v2.8.95", "v2.8.63-unsigned-windows"})
        self.assertEqual(len(keep_rels), 11)

        keep_tags, del_tags_only = PRUNE_RELEASES.plan_tag_cleanup(
            ["v3.0.0", "v2.8.96", "cli-v2.8.94", "cli-v2.8.10", "archive-gh-pages-2026-11-12"],
            kept_desktop_versions={"3.0.0"},
            kept_cli_versions={"2.8.94"},
            delete_non_semver_tags={"archive-gh-pages-2026-11-12"},
        )
        self.assertEqual(set(keep_tags), {"v3.0.0", "cli-v2.8.94"})
        self.assertEqual(set(del_tags_only), {"v2.8.96", "cli-v2.8.10", "archive-gh-pages-2026-11-12"})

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
            # The site still uses its published versions during a release build.
            # Start the simulated release from those versions in either checkout phase.
            old_v = json.loads((troot / "website/update.json").read_text(encoding="utf-8"))["version"]
            old_cv = json.loads((troot / "website/cli-release.json").read_text(encoding="utf-8"))["version"]
            new_v = RELEASE_ALL.next_patch_version(old_v)
            new_cv = RELEASE_ALL.next_patch_version(old_cv)
            RELEASE_ALL.bump_source_versions(
                troot,
                old_version=cur["version"],
                new_version=old_v,
                old_cli_version=cur["cli_version"],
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
            self.assertIn("https://get.microsoft.com/installer/download/9NZST5K4R2LT", dl_html)
            self.assertNotIn(f"AnY-Setup-{new_v}.exe", dl_html)
            self.assertNotIn(f"AnY-Portable-{new_v}.exe", dl_html)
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

    def test_keep_local_installer_replaces_old_installer_and_verifies_hash(self):
        import hashlib
        from unittest.mock import patch

        payload = b"installer-bytes-v2"
        sha = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            dist = troot / "dist"
            dist.mkdir()
            old = dist / "AnY-Setup-2.10.1.exe"
            old.write_bytes(b"old")

            def fake_download(_url, dest, expected_size, expected_sha):
                self.assertEqual(expected_size, len(payload))
                self.assertEqual(expected_sha, sha)
                dest.write_bytes(payload)
                return dest

            with patch.object(RELEASE_ALL, "_download_verified", side_effect=fake_download) as dl:
                saved = RELEASE_ALL.keep_local_installer(
                    troot, "2.10.2", {"size": len(payload), "sha256": sha}, platform="win32"
                )
                self.assertEqual(saved, dist / "AnY-Setup-2.10.2.exe")
                self.assertTrue(saved.is_file())
                self.assertFalse(old.exists())
                self.assertEqual(dl.call_count, 1)

                # Calling again with valid file on disk skips re-downloading.
                saved_again = RELEASE_ALL.keep_local_installer(
                    troot, "2.10.2", {"size": len(payload), "sha256": sha}, platform="win32"
                )
                self.assertEqual(saved_again, saved)
                self.assertEqual(dl.call_count, 1)

                # Non-Windows skips downloading Windows Setup exe.
                self.assertIsNone(
                    RELEASE_ALL.keep_local_installer(
                        troot, "2.10.2", {"size": len(payload), "sha256": sha}, platform="linux"
                    )
                )


if __name__ == "__main__":
    unittest.main()
