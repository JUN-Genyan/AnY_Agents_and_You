"""Verify cross-platform any:// protocol registration and RUNTIME_ABI lock sync."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_runtime_abi = _load_module("any_check_runtime_abi", ROOT / "packaging" / "check_runtime_abi.py")
verify_msix = _load_module("any_verify_msix", ROOT / "packaging" / "verify_msix.py")


def _make_synthetic_msix(target: Path, *, include_protocol: bool) -> None:
    store = json.loads((ROOT / "packaging" / "msix_store.json").read_text(encoding="utf-8"))
    version = verify_msix._expected_version() + ".0"
    protocol_xml = (
        '      <Extensions>\n'
        '        <uap:Extension Category="windows.protocol">\n'
        '          <uap:Protocol Name="any" />\n'
        '        </uap:Extension>\n'
        '      </Extensions>\n'
        if include_protocol
        else ""
    )
    manifest = f'''<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities">
  <Identity Name="{store["identityName"]}" Publisher="{store["publisher"]}" Version="{version}" ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>{store["displayName"]}</DisplayName>
    <PublisherDisplayName>{store["publisherDisplayName"]}</PublisherDisplayName>
  </Properties>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
  <Applications>
    <Application Id="{store["applicationId"]}" Executable="app\\AnY.exe" EntryPoint="Windows.FullTrustApplication">
{protocol_xml}    </Application>
  </Applications>
</Package>
'''
    with zipfile.ZipFile(target, "w") as zf:
        zf.writestr("AppxManifest.xml", manifest)
        zf.writestr("app/AnY.exe", b"exe")
        zf.writestr("app/resources/core/AnYCore.exe", b"core")
        zf.writestr("app/resources/ui/index.html", b"<html></html>")
        zf.writestr("app/resources/version.py", b'VERSION = "0.0.0"\n')
        zf.writestr("app/resources/distribution.json", json.dumps(store))
        zf.writestr("assets/StoreLogo.png", b"png")
        zf.writestr("assets/Square44x44Logo.png", b"png")
        zf.writestr("assets/Square150x150Logo.png", b"png")
        zf.writestr("assets/Wide310x150Logo.png", b"png")


class ProtocolPackagingTests(unittest.TestCase):
    def test_inno_distribution_and_installer_register_any_protocol(self):
        dist_path = ROOT / "packaging" / "inno_distribution.json"
        self.assertTrue(dist_path.is_file(), "packaging/inno_distribution.json must exist")
        dist = json.loads(dist_path.read_text(encoding="utf-8"))
        self.assertEqual(dist.get("channel"), "inno_setup")
        self.assertEqual(dist.get("protocol"), "any")

        iss = (ROOT / "packaging" / "any-desktop.iss").read_text(encoding="utf-8")
        files_section = iss[iss.index("[Files]"):iss.index("[Icons]")]
        self.assertRegex(
            files_section,
            r"#ifndef TEST_BUILD\s+Source:\s+\"inno_distribution\.json\";\s+DestDir:\s+\"\{app\}\\resources\";\s+DestName:\s+\"distribution\.json\"[^\n]*\s+#endif",
        )
        self.assertIn("[Registry]", iss)
        self.assertIn('Subkey: "Software\\Classes\\any"', iss)
        self.assertIn('ValueName: "URL Protocol"', iss)
        self.assertIn('Software\\Classes\\any\\shell\\open\\command', iss)
        reg_section = iss[iss.index("[Registry]"):iss.index("[Run]")]
        self.assertIn("#ifndef TEST_BUILD", reg_section)

    def test_package_desktop_declares_top_level_any_protocol(self):
        script = (ROOT / "desktop_electron" / "package-desktop.cjs").read_text(encoding="utf-8")
        self.assertIn("protocols:", script)
        self.assertIn("schemes: ['any']", script)

    def test_verify_msix_enforces_any_protocol_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            valid_msix = Path(tmp) / "valid.msix"
            _make_synthetic_msix(valid_msix, include_protocol=True)
            report = verify_msix.verify_msix(valid_msix)
            self.assertIn("any", report.get("protocols", []))

            missing_msix = Path(tmp) / "missing.msix"
            _make_synthetic_msix(missing_msix, include_protocol=False)
            with self.assertRaisesRegex(RuntimeError, "protocol"):
                verify_msix.verify_msix(missing_msix)

    def test_runtime_abi_tracks_protocol_helper_and_lock_matches(self):
        tracked = check_runtime_abi.shell_abi_files(ROOT)
        self.assertIn("desktop_electron/protocol.cjs", tracked)
        self.assertGreaterEqual(check_runtime_abi._read_runtime_abi(ROOT), 5)
        self.assertEqual(check_runtime_abi.check_shell_abi(ROOT), [])


if __name__ == "__main__":
    unittest.main()
