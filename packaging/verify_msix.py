"""Verify a built Microsoft Store MSIX package against packaging/msix_store.json."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
STORE_CONFIG_PATH = ROOT / "packaging" / "msix_store.json"
VERSION_PATH = ROOT / "bridge" / "version.py"

NS = {
    "appx": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
}


def _expected_version() -> str:
    for line in VERSION_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith("VERSION"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("Could not read VERSION from bridge/version.py")


def verify_msix(msix_path: Path, *, expected_arch: str = "x64", expected_display_name: str | None = None) -> dict[str, object]:
    if not msix_path.is_file():
        raise FileNotFoundError(f"MSIX file not found: {msix_path}")
    store = json.loads(STORE_CONFIG_PATH.read_text(encoding="utf-8"))
    app_version = _expected_version()
    expected_msix_version = f"{app_version}.0"
    display_name = expected_display_name or store["displayName"]

    with zipfile.ZipFile(msix_path, "r") as archive:
        bad = archive.testzip()
        if bad is not None:
            raise RuntimeError(f"Corrupted ZIP entry in MSIX: {bad}")
        names = set(archive.namelist())
        required_files = (
            "AppxManifest.xml",
            "app/AnY.exe",
            "app/resources/core/AnYCore.exe",
            "app/resources/ui/index.html",
            "app/resources/version.py",
            "app/resources/distribution.json",
            "assets/StoreLogo.png",
            "assets/Square44x44Logo.png",
            "assets/Square150x150Logo.png",
            "assets/Wide310x150Logo.png",
        )
        missing = [item for item in required_files if item not in names]
        if missing:
            raise RuntimeError(f"MSIX is missing required entries: {missing}")

        placeholders = [n for n in names if "sampleappx" in n.lower()]
        if placeholders:
            raise RuntimeError(f"MSIX contains SampleAppx placeholder assets: {placeholders}")

        split_pris = [n for n in names if n.startswith("resources.") and n != "resources.pri"]
        if split_pris:
            raise RuntimeError(f"Single MSIX must not contain split PRI files (Partner Center rejects them): {split_pris}")

        manifest_xml = archive.read("AppxManifest.xml").decode("utf-8")
        root = ET.fromstring(manifest_xml)

        identity = root.find("appx:Identity", NS)
        if identity is None:
            raise RuntimeError("AppxManifest.xml missing <Identity>")
        checks = {
            "Identity.Name": (identity.attrib.get("Name"), store["identityName"]),
            "Identity.Publisher": (identity.attrib.get("Publisher"), store["publisher"]),
            "Identity.Version": (identity.attrib.get("Version"), expected_msix_version),
            "Identity.ProcessorArchitecture": (identity.attrib.get("ProcessorArchitecture"), expected_arch),
        }
        props = root.find("appx:Properties", NS)
        if props is None:
            raise RuntimeError("AppxManifest.xml missing <Properties>")
        checks["Properties.DisplayName"] = (
            (props.findtext("appx:DisplayName", default="", namespaces=NS)),
            display_name,
        )
        checks["Properties.PublisherDisplayName"] = (
            (props.findtext("appx:PublisherDisplayName", default="", namespaces=NS)),
            store["publisherDisplayName"],
        )

        mismatches = [f"{k}: got {actual!r}, expected {expected!r}" for k, (actual, expected) in checks.items() if actual != expected]
        if mismatches:
            raise RuntimeError("AppxManifest.xml identity mismatch:\n  " + "\n  ".join(mismatches))

        caps = [elem.attrib.get("Name") for elem in root.findall(".//rescap:Capability", NS)]
        if "runFullTrust" not in caps:
            raise RuntimeError(f"AppxManifest.xml missing rescap:Capability runFullTrust (found: {caps})")

        app_elem = root.find(".//appx:Application", NS)
        if app_elem is None or app_elem.attrib.get("Executable") != r"app\AnY.exe":
            raise RuntimeError(f"Unexpected Application Executable in AppxManifest.xml: {app_elem.attrib if app_elem is not None else None}")

        protocols = [
            elem.attrib.get("Name", "")
            for elem in root.findall(".//uap:Extension[@Category='windows.protocol']/uap:Protocol", NS)
            if elem.attrib.get("Name")
        ]
        if "any" not in protocols:
            raise RuntimeError(f"AppxManifest.xml missing uap:Protocol Name='any' for windows.protocol (found: {protocols})")

        dist_meta = json.loads(archive.read("app/resources/distribution.json").decode("utf-8"))
        if dist_meta.get("channel") != "microsoft_store" or dist_meta.get("storeId") != store["storeId"]:
            raise RuntimeError(f"Unexpected distribution.json in MSIX: {dist_meta}")

    digest = hashlib.sha256()
    with msix_path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    size = msix_path.stat().st_size
    return {
        "file": str(msix_path),
        "size": size,
        "sha256": digest.hexdigest(),
        "version": expected_msix_version,
        "identityName": store["identityName"],
        "publisher": store["publisher"],
        "publisherDisplayName": store["publisherDisplayName"],
        "displayName": display_name,
        "storeId": store["storeId"],
        "protocols": protocols,
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: python packaging/verify_msix.py <path-to-msix> [arch]", file=sys.stderr)
        return 2
    msix_path = Path(argv[1]).resolve()
    arch = argv[2] if len(argv) > 2 else "x64"
    result = verify_msix(msix_path, expected_arch=arch)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
