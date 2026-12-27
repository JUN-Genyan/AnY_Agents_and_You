"""Deterministic end-to-end release orchestrator for AnY (all platforms + website + HANDOFF).

Implements the full release pipeline defined in AGENTS.md:
  1. preflight : verify git/gh state, ABI/version locks, ruff, mypy, and isolated unit tests
  2. bump      : update source versions across bridge/pyproject/Electron/Inno/pair-device, commit & push main
  3. build     : push tags and dispatch Windows, macOS (arm64+x86_64), Bundle, and CLI workflows in parallel
  4. publish   : publish unsigned Windows preview, macOS Electron, and macOS-Python/MCP companion releases
  5. website   : fetch exact sizes & SHA-256 digests from GitHub Releases, update website manifests/HTML, push & await Pages
  6. verify    : independently verify live GitHub Pages manifests, CLI archive SHA-256, and download Content-Lengths
  7. handoff   : append verified release record & hashes to docs/HANDOFF.md, commit & push main

Supports ``--resume`` with a state file outside the repo so an operator or OpenCode can fix a failing step
and continue cleanly without repeating completed builds or ever overwriting published release assets.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time
from typing import Any
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REPO = "JUN-Genyan/AnY_Agents_and_You"
SITE_BASE = "https://jun-genyan.github.io/AnY_Agents_and_You/"
DEFAULT_STATE_FILE = Path(tempfile.gettempdir()) / "any-release-state.json"

ALL_STEPS = ("preflight", "bump", "build", "publish", "website", "verify", "handoff")

WEBSITE_HTML_FILES = (
    "website/index.html",
    "website/download.html",
    "website/cli.html",
    "website/macos.html",
    "website/mcp.html",
    "website/support.html",
    "website/capabilities.html",
    "website/pair-device.html",
    "website/site-i18n.js",
)

PREFLIGHT_TESTS = (
    "test_cli_updater",
    "test_cli_installer_and_website",
    "test_cli",
    "test_tui_interactive_modals",
)


@dataclass
class ReleaseState:
    old_version: str = ""
    new_version: str = ""
    old_cli_version: str = ""
    new_cli_version: str = ""
    notes: str = ""
    cli_notes: str = ""
    handoff_summary: str = ""
    apple_runner: str = "macos-26"
    submit_store: bool = False
    release_commit: str = ""
    website_commit: str = ""
    completed_steps: list[str] = field(default_factory=list)
    runs: dict[str, int] = field(default_factory=dict)
    assets: dict[str, dict[str, Any]] = field(default_factory=dict)
    live_cli: dict[str, Any] = field(default_factory=dict)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "ReleaseState":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})


def read_current_versions(root: Path = ROOT) -> dict[str, Any]:
    data = runpy.run_path(str(root / "bridge" / "version.py"))
    return {
        "version": str(data["VERSION"]),
        "cli_version": str(data["CLI_VERSION"]),
        "api_revision": int(data["API_REVISION"]),
        "runtime_abi": int(data["RUNTIME_ABI"]),
    }


def next_patch_version(version: str) -> str:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version.strip())
    if not m:
        raise ValueError(f"无法解析语义版本号: {version!r}")
    return f"{m.group(1)}.{m.group(2)}.{int(m.group(3)) + 1}"


def next_minor_version(version: str) -> str:
    """Bump a major/milestone release to X.(Y+1).0."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version.strip())
    if not m:
        raise ValueError(f"无法解析语义版本号: {version!r}")
    return f"{m.group(1)}.{int(m.group(2)) + 1}.0"


def next_major_version(version: str) -> str:
    """Bump a breaking major release to (X+1).0.0."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version.strip())
    if not m:
        raise ValueError(f"无法解析语义版本号: {version!r}")
    return f"{int(m.group(1)) + 1}.0.0"


def next_version(version: str, bump: str = "patch") -> str:
    """Compute the next version string for ``patch`` (小改), ``minor`` (大改), or ``major`` (跨代大改)."""
    if bump == "patch":
        return next_patch_version(version)
    if bump == "minor":
        return next_minor_version(version)
    if bump == "major":
        return next_major_version(version)
    raise ValueError(f"未知版本递增类型: {bump!r}")


def _replace_exact_token(text: str, old: str, new: str) -> tuple[str, int]:
    pattern = re.compile(rf"(?<![0-9.]){re.escape(old)}(?![0-9]|\.[0-9])")
    return pattern.subn(new, text)


def bump_source_versions(
    root: Path,
    *,
    old_version: str,
    new_version: str,
    old_cli_version: str,
    new_cli_version: str,
) -> list[Path]:
    """Update source version declarations prior to build tagging."""
    changed: list[Path] = []

    # 1. bridge/version.py
    ver_py = root / "bridge" / "version.py"
    text = ver_py.read_text(encoding="utf-8")
    updated = re.sub(
        r'^VERSION\s*=\s*"[^"]+"',
        f'VERSION = "{new_version}"',
        text,
        count=1,
        flags=re.M,
    )
    updated = re.sub(
        r'^CLI_VERSION\s*=\s*"[^"]+"',
        f'CLI_VERSION = "{new_cli_version}"',
        updated,
        count=1,
        flags=re.M,
    )
    if updated != text:
        ver_py.write_text(updated, encoding="utf-8")
        changed.append(ver_py)

    # 2. pyproject.toml
    pyproj = root / "pyproject.toml"
    text = pyproj.read_text(encoding="utf-8")
    updated = re.sub(
        r'^version\s*=\s*"[^"]+"',
        f'version = "{new_version}"',
        text,
        count=1,
        flags=re.M,
    )
    if updated != text:
        pyproj.write_text(updated, encoding="utf-8")
        changed.append(pyproj)

    # 3. desktop_electron/package.json
    pkg_json = root / "desktop_electron" / "package.json"
    pkg_data = json.loads(pkg_json.read_text(encoding="utf-8"))
    if pkg_data.get("version") != new_version:
        pkg_data["version"] = new_version
        pkg_json.write_text(json.dumps(pkg_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        changed.append(pkg_json)

    # 4. desktop_electron/package-lock.json
    lock_json = root / "desktop_electron" / "package-lock.json"
    lock_data = json.loads(lock_json.read_text(encoding="utf-8"))
    lock_changed = False
    if lock_data.get("version") != new_version:
        lock_data["version"] = new_version
        lock_changed = True
    root_pkg = lock_data.get("packages", {}).get("")
    if isinstance(root_pkg, dict) and root_pkg.get("version") != new_version:
        root_pkg["version"] = new_version
        lock_changed = True
    if lock_changed:
        lock_json.write_text(json.dumps(lock_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        changed.append(lock_json)

    # 5. packaging/any-desktop.iss (preserve UTF-8 BOM if present)
    iss_path = root / "packaging" / "any-desktop.iss"
    raw_bytes = iss_path.read_bytes()
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    text = raw_bytes.decode("utf-8-sig")
    updated = re.sub(
        r'^#define MyAppVersion "[^"]+"',
        f'#define MyAppVersion "{new_version}"',
        text,
        count=1,
        flags=re.M,
    )
    if updated != text:
        iss_path.write_bytes(updated.encode("utf-8-sig" if has_bom else "utf-8"))
        changed.append(iss_path)

    # 6. website/pair-device.html (?v= cache buster synced with app version)
    pair_html = root / "website" / "pair-device.html"
    if pair_html.is_file():
        text = pair_html.read_text(encoding="utf-8")
        updated, count = _replace_exact_token(text, old_version, new_version)
        if count and updated != text:
            pair_html.write_text(updated, encoding="utf-8")
            changed.append(pair_html)

    return changed


def sync_website_metadata(
    root: Path,
    *,
    old_version: str,
    new_version: str,
    old_cli_version: str,
    new_cli_version: str,
    api_revision: int,
    runtime_abi: int,
    notes: str,
    cli_notes: str,
    assets: dict[str, dict[str, Any]],
) -> list[Path]:
    """Update website/update.json, website/cli-release.json, and website HTML references."""
    changed: list[Path] = []
    setup = assets[f"AnY-Setup-{new_version}.exe"]
    setup_blockmap = assets.get(f"AnY-Setup-{new_version}.exe.blockmap")
    portable = assets[f"AnY-Portable-{new_version}.exe"]
    bundle = assets[f"AnY-App-{new_version}.zip"]
    dl_root = f"{SITE_BASE}downloads/"

    # Read currently published website versions before overwriting manifests so HTML files stay
    # clean even when an intermediate desktop/CLI version was skipped on the website.
    update_path = root / "website" / "update.json"
    cli_rel_path = root / "website" / "cli-release.json"
    published_versions = {old_version}
    published_cli_versions = {old_cli_version}
    if update_path.is_file():
        try:
            prev_ver = str(json.loads(update_path.read_text(encoding="utf-8")).get("version") or "").strip()
            if prev_ver:
                published_versions.add(prev_ver)
        except ValueError:
            pass
    if cli_rel_path.is_file():
        try:
            prev_cli = str(json.loads(cli_rel_path.read_text(encoding="utf-8")).get("version") or "").strip()
            if prev_cli:
                published_cli_versions.add(prev_cli)
        except ValueError:
            pass

    # 1. website/update.json
    update_payload = {
        "app": "AnY",
        "version": new_version,
        "url": f"{dl_root}AnY-Setup-{new_version}.exe",
        "sha256": setup["sha256"],
        "size": int(setup["size"]),
        "notes": notes[:1000],
        "windows_release": f"v{new_version}-unsigned-windows",
        "companion_version": new_version,
        "macos_version": new_version,
        "macos_release": f"v{new_version}-macos-electron",
        "runtime_abi": int(runtime_abi),
        "portable": {
            "version": new_version,
            "url": f"{dl_root}AnY-Portable-{new_version}.exe",
            "sha256": portable["sha256"],
            "size": int(portable["size"]),
        },
        "bundle": {
            "version": new_version,
            "api_revision": int(api_revision),
            "runtime_abi": int(runtime_abi),
            "url": f"{dl_root}AnY-App-{new_version}.zip",
            "sha256": bundle["sha256"],
            "size": int(bundle["size"]),
            "notes": f"适用于 ABI {runtime_abi}。终端可通过 any update 更新到 CLI {new_cli_version}。",
        },
    }
    if setup_blockmap:
        update_payload["blockmap"] = {
            "version": new_version,
            "url": f"{dl_root}AnY-Setup-{new_version}.exe.blockmap",
            "sha256": setup_blockmap["sha256"],
            "size": int(setup_blockmap["size"]),
        }
    update_path.write_text(json.dumps(update_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    changed.append(update_path)

    # 2. website/cli-release.json
    cli_rel_payload = {
        "app": "AnY-CLI",
        "version": new_cli_version,
        "notes": cli_notes[:1000],
    }
    cli_rel_path.write_text(json.dumps(cli_rel_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    changed.append(cli_rel_path)

    # 3. HTML pages: replace old & previously published versions -> new_version / new_cli_version
    for rel in WEBSITE_HTML_FILES:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        updated = text
        for prev in sorted(published_versions, key=len, reverse=True):
            if prev and prev != new_version:
                updated, _ = _replace_exact_token(updated, prev, new_version)
        for prev in sorted(published_cli_versions, key=len, reverse=True):
            if prev and prev != new_cli_version:
                updated, _ = _replace_exact_token(updated, prev, new_cli_version)
        if updated != text:
            path.write_text(updated, encoding="utf-8")
            changed.append(path)

    return changed


def format_handoff_entry(state: ReleaseState, *, now: dt.datetime | None = None) -> str:
    stamp = (now or dt.datetime.now()).strftime("%Y-%m-%d %H:%M")
    v = state.new_version
    cv = state.new_cli_version
    lines = [
        "",
        f"## {stamp}：AnY {v} / CLI {cv} 自动化全平台发布与核验",
        "",
        f"- **发布基线提交**：`{state.release_commit}`",
        f"- **官网元数据提交**：`{state.website_commit}`",
    ]
    if state.handoff_summary:
        lines.append(f"- **本轮改动摘要**：{state.handoff_summary}")
    lines.extend([
        "- **CI / Release 流水线**：",
        f"  - CLI 4-OS 校验 (`cli-v{cv}`, `apple_runner={state.apple_runner}`): run `{state.runs.get('cli', 'n/a')}` — PASS",
        f"  - Bundle (`v{v}-bundle`): run `{state.runs.get('bundle', 'n/a')}` — PUBLISHED",
        f"  - Windows 构建 (`release-windows.yml`): run `{state.runs.get('windows_build', 'n/a')}`；发布 (`v{v}-unsigned-windows`): run `{state.runs.get('windows_publish', 'n/a')}` — PUBLISHED（未签名，已验证升级与数据保留）",
        f"  - macOS Electron 构建 (`build-macos.yml`, `{state.apple_runner}` + Intel): run `{state.runs.get('macos_build', 'n/a')}`；发布 (`v{v}-macos-electron`): run `{state.runs.get('macos_publish', 'n/a')}` — PUBLISHED（ad-hoc，未公证）",
        f"  - Companion (`v{v}`): run `{state.runs.get('companion_publish', 'n/a')}` — PUBLISHED",
        *(
            [f"  - Microsoft Store MSIX 认证 (`publish-store.yml`, `commit_submission=true`): run `{state.runs.get('store_submit', 'n/a')}` — SUBMITTED"]
            if state.submit_store or "store_submit" in state.runs
            else []
        ),
        f"  - GitHub Pages (`pages.yml`): run `{state.runs.get('pages', 'n/a')}` — DEPLOYED",
        "- **实测线上产物大小与 SHA-256**：",
    ])
    ordered_names = [
        f"AnY-Setup-{v}.exe",
        f"AnY-Portable-{v}.exe",
        f"AnY-App-{v}.zip",
        f"AnY-{v}-macOS-arm64.dmg",
        f"AnY-{v}-macOS-x86_64.dmg",
        f"AnY-{v}-macOS-Python.zip",
        f"AnY-MCP-{v}.zip",
    ]
    for name in ordered_names:
        info = state.assets.get(name)
        if info:
            lines.append(f"  - `{name}`: `{info['size']}` bytes, `sha256: {info['sha256']}`")
    if state.live_cli:
        lines.append(
            f"  - `{state.live_cli.get('name', f'any-cli-{state.release_commit}.tar.gz')}`: "
            f"`{state.live_cli.get('size')}` bytes, `sha256: {state.live_cli.get('sha256')}`"
        )
    lines.append("- **线上验证**：已核对 `update.json`、`cli-release.json`、`cli/current.json`、`downloads/manifest.json`、CLI 归档完整 SHA-256 与各下载链接字节数，与 GitHub Release 一致。")
    return "\n".join(lines) + "\n"


def _run(
    cmd: list[str],
    *,
    cwd: Path = ROOT,
    capture: bool = False,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    print(f"$ {' '.join(cmd)}", flush=True)
    res = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=merged_env,
    )
    if check and res.returncode != 0:
        detail = ""
        if capture:
            detail = "\n".join(filter(None, [res.stdout.strip(), res.stderr.strip()]))
        raise RuntimeError(f"命令失败 (exit {res.returncode}): {' '.join(cmd)}\n{detail}".strip())
    return res


def _git_output(*args: str, cwd: Path = ROOT) -> str:
    return _run(["git", *args], cwd=cwd, capture=True).stdout.strip()


def _gh_json(*args: str, cwd: Path = ROOT) -> Any:
    out = _run(["gh", *args], cwd=cwd, capture=True).stdout
    return json.loads(out)


def _step_preflight(root: Path, *, skip_tests: bool = False) -> None:
    print("== [1/7] Preflight checks ==", flush=True)
    # Ensure gh auth is valid
    _run(["gh", "auth", "status"], cwd=root, capture=True)

    # Ensure no unexpected tracked modifications
    status_lines = [
        line for line in _git_output("status", "--porcelain", cwd=root).splitlines()
        if not line.endswith("supabase/.temp/") and "supabase/.temp/" not in line
    ]
    tracked_dirty = [line for line in status_lines if not line.startswith("?? ")]
    if tracked_dirty:
        raise RuntimeError("工作区存在未提交的已跟踪修改，请先提交或清理：\n" + "\n".join(tracked_dirty))

    _run([sys.executable, "packaging/check_versions.py"], cwd=root)
    _run([sys.executable, "packaging/check_runtime_abi.py"], cwd=root)
    _run([sys.executable, "-m", "ruff", "check", "bridge", "packaging", "website/install-cli.py"], cwd=root)
    _run([sys.executable, "-m", "mypy", "bridge", "bridge_boot.py"], cwd=root)
    _run(["git", "diff", "--check"], cwd=root)

    if not skip_tests:
        test_env = {
            "NO_PROXY": "127.0.0.1,localhost,::1",
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "PYTHONUTF8": "1",
        }
        for mod in PREFLIGHT_TESTS:
            _run([sys.executable, "-m", "unittest", mod], cwd=root / "tests", env=test_env)


def _step_bump(root: Path, state: ReleaseState) -> None:
    print(f"== [2/7] Bump versions ({state.old_version} -> {state.new_version}, CLI {state.old_cli_version} -> {state.new_cli_version}) ==", flush=True)
    changed = bump_source_versions(
        root,
        old_version=state.old_version,
        new_version=state.new_version,
        old_cli_version=state.old_cli_version,
        new_cli_version=state.new_cli_version,
    )
    _run([sys.executable, "packaging/check_versions.py"], cwd=root)
    if changed:
        rel_files = [str(p.relative_to(root)) for p in changed]
        _run(["git", "add", "--", *rel_files], cwd=root)
        _run(
            ["git", "commit", "-m", f"Prepare AnY {state.new_version} / CLI {state.new_cli_version}"],
            cwd=root,
        )
    _run(["git", "push", "origin", "HEAD:main"], cwd=root)
    state.release_commit = _git_output("rev-parse", "HEAD", cwd=root)
    print(f"Release commit pushed to origin/main: {state.release_commit}", flush=True)


def _find_run_id(
    workflow: str,
    *,
    head_sha: str,
    after_utc: dt.datetime,
    event: str = "",
    timeout_sec: int = 120,
) -> int:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        runs = _gh_json(
            "run",
            "list",
            "--repo",
            REPO,
            "--workflow",
            workflow,
            "--limit",
            "10",
            "--json",
            "databaseId,headSha,createdAt,status,conclusion,event",
        )
        for item in runs:
            created = dt.datetime.fromisoformat(item["createdAt"].replace("Z", "+00:00"))
            if event and item.get("event") != event:
                continue
            if item.get("headSha") == head_sha and created >= after_utc - dt.timedelta(seconds=15):
                return int(item["databaseId"])
        time.sleep(5)
    raise RuntimeError(f"等待 workflow {workflow} (sha={head_sha[:12]}, event={event or 'any'}) 创建超时")


def _wait_runs(run_map: dict[str, int], *, poll_sec: int = 20, timeout_sec: int = 3600) -> None:
    pending = dict(run_map)
    deadline = time.time() + timeout_sec
    failed: list[tuple[str, int, str]] = []
    while pending and time.time() < deadline:
        for label, run_id in list(pending.items()):
            info = _gh_json("run", "view", str(run_id), "--repo", REPO, "--json", "status,conclusion,url")
            status = info.get("status", "")
            conclusion = info.get("conclusion", "")
            if status == "completed":
                print(f"[DONE] {label} (run {run_id}): {conclusion} {info.get('url', '')}", flush=True)
                pending.pop(label)
                if conclusion != "success":
                    failed.append((label, run_id, conclusion))
        if pending:
            summary = ", ".join(f"{k}={v}" for k, v in pending.items())
            print(f"[WAIT] Still running: {summary}", flush=True)
            time.sleep(poll_sec)
    if pending:
        raise RuntimeError(f"等待以下 workflow 超时: {pending}")
    if failed:
        details: list[str] = []
        for label, run_id, conclusion in failed:
            log_res = _run(
                ["gh", "run", "view", str(run_id), "--repo", REPO, "--log-failed"],
                capture=True,
                check=False,
            )
            tail = "\n".join((log_res.stdout or log_res.stderr or "").splitlines()[-40:])
            details.append(f"--- {label} (run {run_id}, {conclusion}) ---\n{tail}")
        raise RuntimeError("以下构建/发布 workflow 失败:\n" + "\n\n".join(details))


def _ensure_tag(root: Path, tag: str, commit: str) -> None:
    existing = _run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], cwd=root, capture=True, check=False)
    if existing.returncode == 0:
        if existing.stdout.strip() != commit:
            raise RuntimeError(f"本地标签 {tag} 已指向 {existing.stdout.strip()}，与目标提交 {commit} 不一致，拒绝覆盖。")
    else:
        _run(["git", "tag", tag, commit], cwd=root)
    _run(["git", "push", "origin", f"refs/tags/{tag}"], cwd=root)


def _step_build(root: Path, state: ReleaseState, state_file: Path) -> None:
    print("== [3/7] Tag & build all platforms in parallel ==", flush=True)
    commit = state.release_commit or _git_output("rev-parse", "HEAD", cwd=root)
    state.release_commit = commit
    v = state.new_version
    cv = state.new_cli_version

    started = dt.datetime.now(dt.timezone.utc)
    _ensure_tag(root, f"v{v}-bundle", commit)
    _ensure_tag(root, f"cli-v{cv}", commit)
    _ensure_tag(root, f"v{v}-macos-electron", commit)

    if "cli" not in state.runs:
        _run(["gh", "workflow", "run", "release-cli.yml", "--repo", REPO, "--ref", "main", "-f", f"apple_runner={state.apple_runner}"], cwd=root)
    if "windows_build" not in state.runs:
        _run(["gh", "workflow", "run", "release-windows.yml", "--repo", REPO, "--ref", "main", "-f", "require_signature=false"], cwd=root)
    if "macos_build" not in state.runs:
        _run(["gh", "workflow", "run", "build-macos.yml", "--repo", REPO, "--ref", "main", "-f", f"apple_runner={state.apple_runner}"], cwd=root)

    if "bundle" not in state.runs:
        state.runs["bundle"] = _find_run_id("release-bundle.yml", head_sha=commit, after_utc=started)
    if "cli" not in state.runs:
        state.runs["cli"] = _find_run_id("release-cli.yml", head_sha=commit, after_utc=started, event="workflow_dispatch")
    if "windows_build" not in state.runs:
        state.runs["windows_build"] = _find_run_id("release-windows.yml", head_sha=commit, after_utc=started, event="workflow_dispatch")
    if "macos_build" not in state.runs:
        state.runs["macos_build"] = _find_run_id("build-macos.yml", head_sha=commit, after_utc=started, event="workflow_dispatch")
    state.save(state_file)

    _wait_runs({
        "bundle": state.runs["bundle"],
        "cli": state.runs["cli"],
        "windows_build": state.runs["windows_build"],
        "macos_build": state.runs["macos_build"],
    })


def _create_or_find_companion_draft(version: str, commit: str) -> int:
    tag = f"v{version}"
    releases = _gh_json("api", f"repos/{REPO}/releases")
    for rel in releases:
        if rel.get("tag_name") == tag and rel.get("draft") and rel.get("prerelease") and len(rel.get("assets", [])) == 0:
            if rel.get("target_commitish") == commit:
                return int(rel["id"])
    created = _gh_json(
        "api",
        f"repos/{REPO}/releases",
        "-X",
        "POST",
        "-f",
        f"tag_name={tag}",
        "-f",
        f"target_commitish={commit}",
        "-f",
        f"name=AnY {version}",
        "-f",
        f"body=AnY {version} companion packages (macOS Python + MCP).",
        "-F",
        "draft=true",
        "-F",
        "prerelease=true",
    )
    return int(created["id"])


def _step_publish(root: Path, state: ReleaseState, state_file: Path) -> None:
    print("== [4/7] Publish Windows, macOS Electron, and Companion releases ==", flush=True)
    v = state.new_version
    commit = state.release_commit
    started = dt.datetime.now(dt.timezone.utc)

    if "windows_publish" not in state.runs:
        _run([
            "gh", "workflow", "run", "publish-windows-preview.yml",
            "--repo", REPO, "--ref", "main",
            "-f", f"windows_run={state.runs['windows_build']}",
        ], cwd=root)
    if "macos_publish" not in state.runs:
        _run([
            "gh", "workflow", "run", "publish-macos-electron.yml",
            "--repo", REPO, "--ref", "main",
            "-f", f"build_run={state.runs['macos_build']}",
            "-f", f"source_tag=v{v}-macos-electron",
        ], cwd=root)
    if "companion_publish" not in state.runs:
        draft_id = _create_or_find_companion_draft(v, commit)
        _run([
            "gh", "workflow", "run", "publish-companion.yml",
            "--repo", REPO, "--ref", "main",
            "-f", f"draft_id={draft_id}",
        ], cwd=root)

    if state.submit_store and "store_submit" not in state.runs:
        _run([
            "gh", "workflow", "run", "publish-store.yml",
            "--repo", REPO, "--ref", "main",
            "-f", f"windows_run={state.runs['windows_build']}",
            "-f", "commit_submission=true",
        ], cwd=root)

    if "windows_publish" not in state.runs:
        state.runs["windows_publish"] = _find_run_id("publish-windows-preview.yml", head_sha=commit, after_utc=started)
    if "macos_publish" not in state.runs:
        state.runs["macos_publish"] = _find_run_id("publish-macos-electron.yml", head_sha=commit, after_utc=started)
    if "companion_publish" not in state.runs:
        state.runs["companion_publish"] = _find_run_id("publish-companion.yml", head_sha=commit, after_utc=started)
    if state.submit_store and "store_submit" not in state.runs:
        state.runs["store_submit"] = _find_run_id("publish-store.yml", head_sha=commit, after_utc=started, event="workflow_dispatch")
    state.save(state_file)

    wait_map = {
        "windows_publish": state.runs["windows_publish"],
        "macos_publish": state.runs["macos_publish"],
        "companion_publish": state.runs["companion_publish"],
    }
    if state.submit_store:
        wait_map["store_submit"] = state.runs["store_submit"]
    _wait_runs(wait_map)


def _collect_release_assets(version: str) -> dict[str, dict[str, Any]]:
    tags = (
        f"v{version}-unsigned-windows",
        f"v{version}-bundle",
        f"v{version}-macos-electron",
        f"v{version}",
    )
    collected: dict[str, dict[str, Any]] = {}
    for tag in tags:
        rel = _gh_json("release", "view", tag, "--repo", REPO, "--json", "isDraft,assets")
        if rel.get("isDraft"):
            raise RuntimeError(f"Release {tag} 仍处于 draft 状态")
        for asset in rel.get("assets", []):
            digest = str(asset.get("digest") or "")
            sha = digest.removeprefix("sha256:").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                continue
            collected[asset["name"]] = {
                "size": int(asset["size"]),
                "sha256": sha,
                "tag": tag,
            }
    required = (
        f"AnY-Setup-{version}.exe",
        f"AnY-Portable-{version}.exe",
        f"AnY-App-{version}.zip",
        f"AnY-{version}-macOS-arm64.dmg",
        f"AnY-{version}-macOS-x86_64.dmg",
        f"AnY-{version}-macOS-Python.zip",
        f"AnY-MCP-{version}.zip",
    )
    missing = [name for name in required if name not in collected]
    if missing:
        raise RuntimeError(f"以下 Release 附件缺失或缺少 SHA-256 摘要: {missing}")
    return collected


def _step_website(root: Path, state: ReleaseState, state_file: Path) -> None:
    print("== [5/7] Sync website manifests & HTML, push & wait for GitHub Pages ==", flush=True)
    meta = read_current_versions(root)
    state.assets = _collect_release_assets(state.new_version)
    changed = sync_website_metadata(
        root,
        old_version=state.old_version,
        new_version=state.new_version,
        old_cli_version=state.old_cli_version,
        new_cli_version=state.new_cli_version,
        api_revision=meta["api_revision"],
        runtime_abi=meta["runtime_abi"],
        notes=state.notes,
        cli_notes=state.cli_notes,
        assets=state.assets,
    )
    _run([sys.executable, "packaging/check_versions.py", "--published"], cwd=root)
    _run([sys.executable, "-m", "unittest", "test_cli_installer_and_website"], cwd=root / "tests", env={
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "",
        "HTTPS_PROXY": "",
    })

    started = dt.datetime.now(dt.timezone.utc)
    if changed:
        rel_files = [str(p.relative_to(root)) for p in changed]
        _run(["git", "add", "--", *rel_files], cwd=root)
        _run(
            ["git", "commit", "-m", f"Publish AnY {state.new_version} and CLI {state.new_cli_version} download metadata"],
            cwd=root,
        )
    _run(["git", "push", "origin", "HEAD:main"], cwd=root)
    state.website_commit = _git_output("rev-parse", "HEAD", cwd=root)
    state.runs["pages"] = _find_run_id("pages.yml", head_sha=state.website_commit, after_utc=started)
    state.save(state_file)
    _wait_runs({"pages": state.runs["pages"]})


def _http_get_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "AnY-Release-Verifier/1.0"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.read()


def _http_head_length(url: str) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"Cache-Control": "no-cache", "User-Agent": "AnY-Release-Verifier/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.headers.get("Content-Length")
        if not raw:
            raise RuntimeError(f"HEAD {url} 缺少 Content-Length")
        return int(raw)


def _download_verified(url: str, dest: Path, expected_size: int, expected_sha256: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    digest = hashlib.sha256()
    total = 0
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "AnY-Release-Verifier/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                total += len(chunk)
        actual_sha = digest.hexdigest()
        if total != expected_size or actual_sha != expected_sha256.lower():
            raise RuntimeError(
                f"本地留存安装包校验失败: actual=({total}, {actual_sha}) expected=({expected_size}, {expected_sha256})"
            )
        os.replace(tmp, dest)
        return dest
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass  # Expected: best-effort cleanup of partial download.


def keep_local_installer(root: Path, version: str, asset_info: dict[str, Any], *, platform: str | None = None) -> Path | None:
    """Keep exactly one verified latest installer in dist/ (replacing older installers)."""
    plat = sys.platform if platform is None else platform
    if plat == "win32":
        filename = f"AnY-Setup-{version}.exe"
        url = f"{SITE_BASE}downloads/{filename}"
        pattern = "AnY-Setup-*.exe"
    else:
        return None
    dist_dir = root / "dist"
    target = dist_dir / filename
    expected_size = int(asset_info["size"])
    expected_sha = str(asset_info["sha256"]).lower()
    if target.is_file() and target.stat().st_size == expected_size:
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() == expected_sha:
            print(f"[OK] 本地安装包已就绪: {target}", flush=True)
        else:
            _download_verified(url, target, expected_size, expected_sha)
            print(f"[OK] 已更新并校验本地安装包: {target}", flush=True)
    else:
        _download_verified(url, target, expected_size, expected_sha)
        print(f"[OK] 已下载并校验本地安装包: {target}", flush=True)
    for old in dist_dir.glob(pattern):
        if old.resolve() != target.resolve():
            try:
                old.unlink()
                print(f"[PRUNE] 已移除旧本地安装包: {old.name}", flush=True)
            except OSError:
                pass  # Expected: best-effort cleanup of superseded installer.
    return target


def _step_verify(state: ReleaseState, state_file: Path) -> None:
    print("== [6/7] Verify live GitHub Pages manifests, CLI archive SHA-256, and download sizes ==", flush=True)
    bust = int(time.time())
    v = state.new_version
    cv = state.new_cli_version

    live_update = json.loads(_http_get_bytes(f"{SITE_BASE}update.json?v={bust}").decode("utf-8"))
    if live_update.get("version") != v or live_update.get("sha256") != state.assets[f"AnY-Setup-{v}.exe"]["sha256"]:
        raise RuntimeError(f"线上 update.json 不匹配: {live_update}")
    if live_update["portable"]["sha256"] != state.assets[f"AnY-Portable-{v}.exe"]["sha256"]:
        raise RuntimeError("线上 update.json portable sha256 不匹配")
    if live_update["bundle"]["sha256"] != state.assets[f"AnY-App-{v}.zip"]["sha256"]:
        raise RuntimeError("线上 update.json bundle sha256 不匹配")

    live_cli_rel = json.loads(_http_get_bytes(f"{SITE_BASE}cli-release.json?v={bust}").decode("utf-8"))
    if live_cli_rel.get("version") != cv:
        raise RuntimeError(f"线上 cli-release.json 版本不匹配: {live_cli_rel}")

    live_cli_cur = json.loads(_http_get_bytes(f"{SITE_BASE}cli/current.json?v={bust}").decode("utf-8"))
    if live_cli_cur.get("version") != cv or live_cli_cur.get("commit") != state.release_commit:
        raise RuntimeError(f"线上 cli/current.json 不匹配: {live_cli_cur}")

    cli_archive_bytes = _http_get_bytes(f"{live_cli_cur['url']}?v={bust}")
    cli_sha = hashlib.sha256(cli_archive_bytes).hexdigest()
    if len(cli_archive_bytes) != int(live_cli_cur["size"]) or cli_sha != live_cli_cur["sha256"]:
        raise RuntimeError(f"线上 CLI 归档校验失败: actual=({len(cli_archive_bytes)}, {cli_sha}) manifest={live_cli_cur}")
    state.live_cli = {
        "name": Path(live_cli_cur["url"]).name,
        "size": len(cli_archive_bytes),
        "sha256": cli_sha,
    }

    url_to_asset = {
        f"{SITE_BASE}downloads/AnY-Setup-{v}.exe": f"AnY-Setup-{v}.exe",
        f"{SITE_BASE}downloads/AnY-Portable-{v}.exe": f"AnY-Portable-{v}.exe",
        f"{SITE_BASE}downloads/AnY-App-{v}.zip": f"AnY-App-{v}.zip",
        f"{SITE_BASE}downloads/AnY-macOS-arm64.dmg": f"AnY-{v}-macOS-arm64.dmg",
        f"{SITE_BASE}downloads/AnY-macOS-x86_64.dmg": f"AnY-{v}-macOS-x86_64.dmg",
        f"{SITE_BASE}downloads/AnY-macOS-Python.zip": f"AnY-{v}-macOS-Python.zip",
        f"{SITE_BASE}downloads/AnY-MCP.zip": f"AnY-MCP-{v}.zip",
    }
    for url, asset_name in url_to_asset.items():
        actual_len = _http_head_length(f"{url}?v={bust}")
        expected_len = int(state.assets[asset_name]["size"])
        if actual_len != expected_len:
            raise RuntimeError(f"线上 {url} 字节数不一致: actual={actual_len} expected={expected_len}")
        print(f"[OK] {asset_name}: {actual_len} bytes", flush=True)
    keep_local_installer(ROOT, v, state.assets[f"AnY-Setup-{v}.exe"])
    state.save(state_file)


def _step_handoff(root: Path, state: ReleaseState) -> None:
    print("== [7/7] Update docs/HANDOFF.md and push closing commit ==", flush=True)
    handoff = root / "docs" / "HANDOFF.md"
    entry = format_handoff_entry(state)
    current = handoff.read_text(encoding="utf-8") if handoff.is_file() else ""
    if f"AnY {state.new_version} / CLI {state.new_cli_version}" not in current:
        handoff.write_text(current.rstrip() + "\n" + entry, encoding="utf-8")
        _run(["git", "add", "--", "docs/HANDOFF.md"], cwd=root)
        _run(["git", "commit", "-m", f"Record AnY {state.new_version} / CLI {state.new_cli_version} release and verification"], cwd=root)
        _run(["git", "push", "origin", "HEAD:main"], cwd=root)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="", help="Target desktop version (overrides --bump)")
    parser.add_argument("--cli-version", default="", help="Target CLI version (overrides --bump)")
    parser.add_argument("--bump", choices=("patch", "minor", "major"), default="patch", help="Release kind: patch (小改 X.Y.Z), minor (大改 X.Y.0), major (X.0.0)")
    parser.add_argument("--notes", default="修复问题并改进全平台使用体验。", help="Release notes for update.json")
    parser.add_argument("--cli-notes", default="", help="Release notes for cli-release.json (defaults to --notes)")
    parser.add_argument("--handoff-summary", default="", help="Short summary recorded in docs/HANDOFF.md")
    parser.add_argument("--apple-runner", choices=("macos-15", "macos-26"), default="macos-26")
    parser.add_argument("--submit-store", action="store_true", help="Also submit verified MSIX to Microsoft Store certification (publish-store.yml commit_submission=true)")
    parser.add_argument("--step", choices=("all", *ALL_STEPS), default="all")
    parser.add_argument("--resume", action="store_true", help="Resume from an existing state file")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_FILE)
    parser.add_argument("--skip-tests", action="store_true", help="Skip unit tests in preflight (still runs ruff/mypy/version checks)")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved release plan without modifying files or pushing")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.resume and args.state_file.is_file():
        state = ReleaseState.load(args.state_file)
    else:
        cur = read_current_versions(ROOT)
        new_ver = args.version or next_version(cur["version"], args.bump)
        new_cli = args.cli_version or next_version(cur["cli_version"], args.bump)
        state = ReleaseState(
            old_version=cur["version"],
            new_version=new_ver,
            old_cli_version=cur["cli_version"],
            new_cli_version=new_cli,
            notes=args.notes,
            cli_notes=args.cli_notes or args.notes,
            handoff_summary=args.handoff_summary,
            apple_runner=args.apple_runner,
            submit_store=bool(args.submit_store),
        )

    steps_to_run = ALL_STEPS if args.step == "all" else (args.step,)
    if args.dry_run:
        print(json.dumps({
            "repo": REPO,
            "root": str(ROOT),
            "steps": list(steps_to_run),
            "state_file": str(args.state_file),
            "state": asdict(state),
        }, ensure_ascii=False, indent=2))
        return 0

    state.save(args.state_file)
    for step in steps_to_run:
        if args.resume and step in state.completed_steps:
            print(f"[SKIP] {step} (already completed in {args.state_file})", flush=True)
            continue
        if step == "preflight":
            _step_preflight(ROOT, skip_tests=args.skip_tests)
        elif step == "bump":
            _step_bump(ROOT, state)
        elif step == "build":
            _step_build(ROOT, state, args.state_file)
        elif step == "publish":
            _step_publish(ROOT, state, args.state_file)
        elif step == "website":
            _step_website(ROOT, state, args.state_file)
        elif step == "verify":
            _step_verify(state, args.state_file)
        elif step == "handoff":
            _step_handoff(ROOT, state)
        if step not in state.completed_steps:
            state.completed_steps.append(step)
        state.save(args.state_file)

    print(f"Release AnY {state.new_version} / CLI {state.new_cli_version} completed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
