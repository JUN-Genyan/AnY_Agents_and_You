"""Owner-controlled export of local AnY data without credentials or access tokens."""
from __future__ import annotations

import json
import os
import time
import zipfile

from . import common, room_sqlite
from .version import VERSION

CONFIG_FILES = (
    "agents.json",
    "agent_settings.json",
    "app_settings.json",
    "claims.json",
    "conn_settings.json",
    "connection_settings.json",
    "discovery.json",
    "discovery_seen.json",
    "hidden_presets.json",
    "member_roundtrips.json",
    "member_tasks.json",
    "network_settings.json",
    "projects.json",
)
TEXT_FILES = ("current.txt",)
EXCLUDED_SECRET_FILES = (
    "account.json", "cloud-account.json", "contact_keys.json", "device_codes.json",
    "device_login_requests.json", "devices.json", "guests.json", "invites.json",
)
SENSITIVE_KEY_PARTS = ("token", "password", "secret", "api_key", "api-key", "apikey", "access_key", "authorization", "cookie")
SENSITIVE_EXACT_KEYS = {"key", "auth", "bridge_key", "approval", "recovery", "ticket", "pairing", "device_key"}
REDACTED_CONFIG_FILES = set(CONFIG_FILES) - {"projects.json", "hidden_presets.json"}


def _redacted(value):
    """Remove credential-shaped fields while keeping portable connection configuration useful."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in SENSITIVE_EXACT_KEYS or any(part in lowered for part in SENSITIVE_KEY_PARTS):
                out[key] = "<redacted>"
            else:
                out[key] = _redacted(item)
        return out
    if isinstance(value, list):
        return [_redacted(item) for item in value]
    if isinstance(value, str):
        return common.redact_credentials(value)
    return value


def _write_config(zf: zipfile.ZipFile, full: str, name: str) -> int:
    if name in REDACTED_CONFIG_FILES:
        try:
            with open(full, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError, UnicodeError):
            data = {}
        payload = json.dumps(_redacted(data), ensure_ascii=False, indent=2).encode("utf-8")
        zf.writestr("config/" + name, payload)
        return len(payload)
    zf.write(full, "config/" + name)
    return os.path.getsize(full)


def _add_tree(zf: zipfile.ZipFile, root: str, arc_root: str, counters: dict) -> None:
    root = os.path.normpath(root)
    if not os.path.isdir(root):
        return
    for base, dirs, files in os.walk(root):
        # A room's jobs/ contains private worker specs, prompts and bridge keys.
        room_root = os.path.dirname(base) == root
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                         and not (room_root and d.casefold() == "jobs")
                         and not os.path.islink(os.path.join(base, d))
                         and not (hasattr(os.path, "isjunction") and os.path.isjunction(os.path.join(base, d))))
        if room_root and room_sqlite.DB_NAME in files and not os.path.islink(os.path.join(base, room_sqlite.DB_NAME)):
            snapshot = room_sqlite.legacy_snapshot(base)
            for name, content in snapshot.items():
                payload = content.encode("utf-8")
                zf.writestr(f"{arc_root}/{os.path.basename(base)}/{name}", payload)
                counters["files"] += 1
                counters["bytes"] += len(payload)
            files = [name for name in files if name not in snapshot]
        for name in sorted(files):
            if room_root and name.startswith(room_sqlite.DB_NAME):
                continue
            if name.startswith(".") or name.endswith((".tmp", ".lock")):
                continue
            full = os.path.join(base, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            zf.write(full, arc_root + "/" + rel)
            counters["files"] += 1
            counters["bytes"] += os.path.getsize(full)


def build(path: str) -> dict:
    """Write a zip export to *path*. Credential stores are deliberately excluded."""
    counters = {"files": 0, "bytes": 0}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        _add_tree(zf, common.MEET_DIR, "meetings", counters)
        _add_tree(zf, common.TRASH_DIR, "trash", counters)
        exported_config = []
        for name in CONFIG_FILES + TEXT_FILES:
            full = os.path.join(common.LOG_DIR, name)
            if not os.path.islink(full) and os.path.isfile(full):
                size = _write_config(zf, full, name)
                exported_config.append(name)
                counters["files"] += 1
                counters["bytes"] += size
        manifest = {
            "app": "AnY",
            "version": VERSION,
            "created": int(time.time()),
            "contents": {
                "meetings": "会议记录与附件",
                "trash": "回收站中的会议记录与附件",
                "config": exported_config,
            },
            "excluded_secret_files": list(EXCLUDED_SECRET_FILES),
            "note": "此导出包不含设备密钥、邀请票、云账号凭据或联系人访问密钥；联系人配置中的密钥字段已脱敏。请仍按敏感数据妥善保管。",
            **counters,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest
