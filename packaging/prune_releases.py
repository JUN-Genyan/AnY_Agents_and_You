#!/usr/bin/env python3
"""Prune old GitHub Releases, tags, and Actions artifacts using AnY's retention policy.

Retention policy (default):
- Distinguish major updates (``X.Y.0``) and minor/patch updates (``X.Y.Z``, ``Z > 0``).
- Keep the newest 3 major updates and newest 7 minor/patch updates.
- Always protect the currently published desktop version (``website/update.json``)
  and CLI version (``website/cli-release.json``).
- Optionally delete obsolete draft releases, orphan tags, and expired/old Actions artifacts.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = "lugen4570-hash/AnY_Agents_and_You"

_SEMVER_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-(.+))?$")
_CLI_TAG_RE = re.compile(r"^cli-v(\d+)\.(\d+)\.(\d+)$")


@dataclass(frozen=True, order=True)
class SemVer:
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @property
    def is_major_update(self) -> bool:
        """A major/minor release ends with .0 (e.g., 2.9.0 or 3.0.0)."""
        return self.patch == 0

    @classmethod
    def parse(cls, text: str) -> "SemVer | None":
        m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
        if not m:
            return None
        return cls(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def read_protected_versions(root: Path = ROOT) -> tuple[set[str], set[str]]:
    """Return (protected_desktop_versions, protected_cli_versions) from website manifests."""
    desktop: set[str] = set()
    cli: set[str] = set()

    update_path = root / "website" / "update.json"
    if update_path.is_file():
        data = json.loads(update_path.read_text(encoding="utf-8"))
        for key in ("version", "companion_version", "macos_version"):
            val = data.get(key)
            if isinstance(val, str) and SemVer.parse(val):
                desktop.add(val.strip())
        bundle = data.get("bundle")
        if isinstance(bundle, dict) and isinstance(bundle.get("version"), str):
            val = bundle["version"].strip()
            if SemVer.parse(val):
                desktop.add(val)

    cli_path = root / "website" / "cli-release.json"
    if cli_path.is_file():
        data = json.loads(cli_path.read_text(encoding="utf-8"))
        val = data.get("version")
        if isinstance(val, str) and SemVer.parse(val):
            cli.add(val.strip())

    return desktop, cli


def select_kept_versions(
    versions: list[SemVer],
    *,
    keep_major: int = 3,
    keep_minor: int = 7,
    protected: set[str] | None = None,
) -> set[SemVer]:
    """Keep newest ``keep_major`` major (.0) versions and newest ``keep_minor`` patch versions."""
    unique = sorted(set(versions), reverse=True)
    majors = [v for v in unique if v.is_major_update]
    minors = [v for v in unique if not v.is_major_update]

    kept: set[SemVer] = set(majors[: max(0, keep_major)])
    kept.update(minors[: max(0, keep_minor)])

    if protected:
        for p in protected:
            sv = SemVer.parse(p)
            if sv is not None:
                kept.add(sv)
    return kept


def plan_release_cleanup(
    releases: list[dict[str, Any]],
    *,
    keep_major: int = 3,
    keep_minor: int = 7,
    protected_versions: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[str]]:
    """Return (keep_releases, delete_releases, kept_version_strings)."""
    published_versions: list[SemVer] = []
    for rel in releases:
        if rel.get("draft"):
            continue
        m = _SEMVER_RE.match(str(rel.get("tag_name", "")))
        if not m:
            continue
        published_versions.append(SemVer(int(m.group(1)), int(m.group(2)), int(m.group(3))))

    kept_sv = select_kept_versions(
        published_versions,
        keep_major=keep_major,
        keep_minor=keep_minor,
        protected=protected_versions,
    )
    kept_strs = {str(v) for v in kept_sv}

    keep_list: list[dict[str, Any]] = []
    delete_list: list[dict[str, Any]] = []
    for rel in releases:
        tag = str(rel.get("tag_name", ""))
        m = _SEMVER_RE.match(tag)
        if not m:
            keep_list.append(rel)
            continue
        ver_str = f"{int(m.group(1))}.{int(m.group(2))}.{int(m.group(3))}"
        if rel.get("draft") or ver_str not in kept_strs:
            delete_list.append(rel)
        else:
            keep_list.append(rel)
    return keep_list, delete_list, kept_strs


def plan_tag_cleanup(
    tags: list[str],
    *,
    kept_desktop_versions: set[str],
    kept_cli_versions: set[str],
    delete_non_semver_tags: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Return (keep_tags, delete_tags)."""
    keep_tags: list[str] = []
    delete_tags: list[str] = []
    explicit_del = delete_non_semver_tags or set()

    for tag in tags:
        if tag in explicit_del:
            delete_tags.append(tag)
            continue
        cm = _CLI_TAG_RE.match(tag)
        if cm:
            ver_str = f"{int(cm.group(1))}.{int(cm.group(2))}.{int(cm.group(3))}"
            (keep_tags if ver_str in kept_cli_versions else delete_tags).append(tag)
            continue
        m = _SEMVER_RE.match(tag)
        if m:
            ver_str = f"{int(m.group(1))}.{int(m.group(2))}.{int(m.group(3))}"
            (keep_tags if ver_str in kept_desktop_versions else delete_tags).append(tag)
            continue
        keep_tags.append(tag)
    return keep_tags, delete_tags


def _gh_json(endpoint: str) -> list[Any]:
    out = subprocess.check_output(
        ["gh", "api", endpoint, "--paginate", "--slurp"],
        text=True,
        encoding="utf-8",
    )
    pages = json.loads(out)
    items: list[Any] = []
    for page in pages:
        if isinstance(page, list):
            items.extend(page)
        elif isinstance(page, dict) and "artifacts" in page:
            items.extend(page["artifacts"])
        else:
            items.append(page)
    return items


def _gh_delete(endpoint: str, *, retries: int = 3) -> None:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            subprocess.check_call(
                ["gh", "api", "-X", "DELETE", endpoint],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except subprocess.CalledProcessError as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    if last_err is not None:
        raise last_err


def _delete_tags_batch(tags: list[str], *, chunk_size: int = 40) -> int:
    """Delete remote git tags in batches via git push (far faster than 1 REST call per tag)."""
    errors = 0
    for i in range(0, len(tags), chunk_size):
        chunk = tags[i : i + chunk_size]
        try:
            subprocess.check_call(
                ["git", "push", "origin", "--delete", *chunk],
                cwd=ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(f"  Deleted tags: {min(i + chunk_size, len(tags))}/{len(tags)}", flush=True)
        except subprocess.CalledProcessError:
            # Fall back to single-tag deletion for this chunk (handles race/already-deleted tags).
            for tag in chunk:
                try:
                    _gh_delete(f"repos/{DEFAULT_REPO}/git/refs/tags/{tag}")
                except subprocess.CalledProcessError as exc:
                    errors += 1
                    print(f"  [ERR] tag {tag}: {exc}", file=sys.stderr, flush=True)
    return errors


def _fmt_gb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 ** 3):.2f} GB"


def _release_size(rel: dict[str, Any]) -> int:
    return sum(int(a.get("size", 0)) for a in rel.get("assets", []))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--keep-major", type=int, default=3, help="Keep N newest X.Y.0 major updates")
    parser.add_argument("--keep-minor", type=int, default=7, help="Keep N newest X.Y.Z (Z>0) minor/patch updates")
    parser.add_argument("--delete-tag", action="append", default=[], help="Extra non-semver tag to delete")
    parser.add_argument("--delete-artifacts", action="store_true", help="Delete all GitHub Actions artifacts")
    parser.add_argument("--workers", type=int, default=6, help="Concurrent delete workers for releases/artifacts")
    parser.add_argument("--apply", action="store_true", help="Actually delete; default is dry-run")
    args = parser.parse_args(argv)

    protected_desktop, protected_cli = read_protected_versions(ROOT)
    print(f"Protected desktop versions: {sorted(protected_desktop)}")
    print(f"Protected CLI versions:     {sorted(protected_cli)}")

    releases = _gh_json(f"repos/{args.repo}/releases?per_page=100")
    keep_rels, del_rels, kept_desktop_vers = plan_release_cleanup(
        releases,
        keep_major=args.keep_major,
        keep_minor=args.keep_minor,
        protected_versions=protected_desktop,
    )
    del_rel_bytes = sum(_release_size(r) for r in del_rels)
    keep_rel_bytes = sum(_release_size(r) for r in keep_rels)

    tag_objs = _gh_json(f"repos/{args.repo}/tags?per_page=100")
    tag_names = [str(t["name"]) for t in tag_objs]
    cli_vers = []
    for t in tag_names:
        cm = _CLI_TAG_RE.match(t)
        if cm:
            cli_vers.append(SemVer(int(cm.group(1)), int(cm.group(2)), int(cm.group(3))))
    kept_cli_vers = {
        str(v)
        for v in select_kept_versions(
            cli_vers,
            keep_major=args.keep_major,
            keep_minor=args.keep_minor,
            protected=protected_cli,
        )
    }

    keep_tags, del_tags = plan_tag_cleanup(
        tag_names,
        kept_desktop_versions=kept_desktop_vers,
        kept_cli_versions=kept_cli_vers,
        delete_non_semver_tags=set(args.delete_tag),
    )

    print(f"\nReleases: keep {len(keep_rels)} ({_fmt_gb(keep_rel_bytes)}), delete {len(del_rels)} ({_fmt_gb(del_rel_bytes)})")
    print(f"  Kept desktop versions: {sorted(kept_desktop_vers, key=lambda s: SemVer.parse(s) or SemVer(0,0,0), reverse=True)}")
    print(f"Tags: keep {len(keep_tags)}, delete {len(del_tags)}")
    print(f"  Kept CLI versions:     {sorted(kept_cli_vers, key=lambda s: SemVer.parse(s) or SemVer(0,0,0), reverse=True)}")

    del_artifacts: list[dict[str, Any]] = []
    if args.delete_artifacts:
        all_arts = _gh_json(f"repos/{args.repo}/actions/artifacts?per_page=100")
        del_artifacts = [a for a in all_arts if not a.get("expired")]
        art_bytes = sum(int(a.get("size_in_bytes", 0)) for a in del_artifacts)
        print(f"Artifacts: delete {len(del_artifacts)} ({_fmt_gb(art_bytes)})")

    if not args.apply:
        print("\n[DRY-RUN] Pass --apply to execute deletions.")
        return 0

    errors = 0
    workers = max(1, min(12, args.workers))

    def _run_parallel_deletes(label: str, items: list[tuple[str, str]]) -> int:
        if not items:
            return 0
        errs = 0
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(_gh_delete, ep): name for name, ep in items}
            for fut in as_completed(futs):
                name = futs[fut]
                done += 1
                try:
                    fut.result()
                except subprocess.CalledProcessError as exc:
                    errs += 1
                    print(f"  [ERR] {label} {name}: {exc}", file=sys.stderr, flush=True)
                if done % 25 == 0 or done == len(items):
                    print(f"  Deleted {label}: {done}/{len(items)}", flush=True)
        return errs

    errors += _run_parallel_deletes(
        "releases",
        [(str(r["tag_name"]), f"repos/{args.repo}/releases/{r['id']}") for r in del_rels],
    )
    if del_tags:
        if args.repo == DEFAULT_REPO:
            errors += _delete_tags_batch(del_tags)
        else:
            errors += _run_parallel_deletes(
                "tags",
                [(t, f"repos/{args.repo}/git/refs/tags/{t}") for t in del_tags],
            )
    errors += _run_parallel_deletes(
        "artifacts",
        [(str(a["id"]), f"repos/{args.repo}/actions/artifacts/{a['id']}") for a in del_artifacts],
    )

    if errors:
        print(f"\nCompleted with {errors} errors.", file=sys.stderr)
        return 1
    print("\nCleanup complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
