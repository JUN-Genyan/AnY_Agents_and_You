"""Check source versions without coupling independent platform release schedules."""
import argparse
import json
from pathlib import Path
import re
import runpy
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def check_versions(root=ROOT, *, published=False):
    source = runpy.run_path(str(root / "bridge/version.py"))
    desktop = source["VERSION"]
    errors = []

    def check(name, value, expected=desktop):
        if value != expected:
            errors.append(f"{name} has {value!r}, expected {expected!r}")

    def read_json(path):
        return json.loads((root / path).read_text(encoding="utf-8"))

    def read_toml(path):
        return tomllib.loads((root / path).read_text(encoding="utf-8"))

    check("pyproject.toml", read_toml("pyproject.toml")["project"]["version"])
    check("Electron", read_json("desktop_electron/package.json")["version"])
    lock = read_json("desktop_electron/package-lock.json")
    check("Electron lock", lock["version"])
    check("Electron root package", lock["packages"][""]["version"])
    tauri = "desktop_tauri/src-tauri/"
    check("Tauri", read_json(tauri + "tauri.conf.json")["version"])
    crate = read_toml(tauri + "Cargo.toml")["package"]
    check("Cargo.toml", crate["version"])
    versions = [p["version"] for p in read_toml(tauri + "Cargo.lock")["package"] if p["name"] == crate["name"]]
    check("Cargo.lock", versions, [desktop])
    for path in ("packaging/any.iss", "packaging/any-desktop.iss"):
        defines = re.findall(r'^#define MyAppVersion "([^"]+)"', (root / path).read_text(encoding="utf-8-sig"), re.M)
        check(path, defines, [desktop])

    # Release metadata is committed after the binaries have been built.
    if published:
        check("CLI release", read_json("website/cli-release.json")["version"], source["CLI_VERSION"])
        manifest = read_json("website/update.json")
        check("Windows", manifest["version"])
        check("portable", manifest["portable"]["version"])
        check("bundle", manifest["bundle"]["version"])
        check("bundle API", manifest["bundle"]["api_revision"], source["API_REVISION"])
        check("bundle ABI", manifest["bundle"]["runtime_abi"], source["RUNTIME_ABI"])
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="also compare current download metadata")
    problems = check_versions(published=parser.parse_args().published)
    if problems:
        raise SystemExit("\n".join(problems))
    print("Version checks passed.")
