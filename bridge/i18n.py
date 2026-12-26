# -*- coding: utf-8 -*-
"""Lightweight bilingual (zh-CN / en) localization helper for AnY CLI, TUI, and backend.

Resolution priority:
1. Runtime override set via ``set_lang()`` (used by TUI live switching / tests)
2. Environment variable ``ANY_LANG`` (``en``, ``zh-CN``, or ``auto``)
3. Persisted preference in ``<log_dir>/cli_prefs.json`` (``lang`` key)
4. System locale (``LC_ALL``, ``LC_MESSAGES``, ``LANG``, ``locale.getlocale()``,
   or Windows UI language): Chinese locales resolve to ``zh-CN``; all other
   locales resolve to ``en``.
"""
from __future__ import annotations

import json
import locale
import os
import sys
from pathlib import Path
from typing import Any

_OVERRIDE: str | None = None
_VALID_PREFS = ("auto", "zh-CN", "en")


def _normalize_pref(value: str | None) -> str:
    raw = str(value or "").strip()
    low = raw.lower().replace("_", "-")
    if low in ("en", "en-us", "en-gb") or low.startswith("en-"):
        return "en"
    if low in ("zh", "zh-cn", "zh-hans", "zh-tw", "zh-hk", "zh-sg") or low.startswith("zh-"):
        return "zh-CN"
    if low == "auto":
        return "auto"
    return ""


def _prefs_path() -> Path | None:
    try:
        from . import common
        return Path(common.app_context().log_dir) / "cli_prefs.json"
    except Exception:
        return None


def _read_saved_pref() -> str:
    path = _prefs_path()
    if path is None or not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return _normalize_pref(data.get("lang"))
    except Exception:
        return ""
    return ""


def _detect_system_lang() -> str:
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(var) or "").strip().lower()
        if val:
            if val.startswith("zh"):
                return "zh-CN"
            if val not in ("c", "posix", "c.utf-8", "c.utf8"):
                return "en"
    try:
        loc = locale.getlocale()[0] or ""
        low = loc.lower().replace("_", "-")
        if low.startswith("zh") or "chinese" in low:
            return "zh-CN"
        if low and low not in ("c", "posix"):
            return "en"
    except (locale.Error, ValueError, OSError):
        pass  # Expected: fallback when system locale is unavailable or malformed.
    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # Primary language ID 0x04 is Chinese (Simplified/Traditional/HK/SG/MO).
            if (int(lang_id) & 0x3FF) == 0x04:
                return "zh-CN"
            return "en"
        except (AttributeError, OSError, ValueError):
            pass  # Expected: fallback when Windows UI language API is unavailable.
    return "en"


def get_lang_pref() -> str:
    """Return the active language preference: ``'auto'``, ``'zh-CN'``, or ``'en'``."""
    if _OVERRIDE in _VALID_PREFS:
        return _OVERRIDE
    env_pref = _normalize_pref(os.environ.get("ANY_LANG"))
    if env_pref:
        return env_pref
    saved = _read_saved_pref()
    if saved:
        return saved
    return "auto"


def get_lang() -> str:
    """Return the resolved UI language: ``'zh-CN'`` or ``'en'``."""
    pref = get_lang_pref()
    if pref in ("zh-CN", "en"):
        return pref
    return _detect_system_lang()


def is_en() -> bool:
    """Return True when English output is active."""
    return get_lang() == "en"


def set_lang(pref: str | None) -> str:
    """Override language for the current process (pass None to clear override)."""
    global _OVERRIDE
    if pref is None:
        _OVERRIDE = None
    else:
        norm = _normalize_pref(pref)
        _OVERRIDE = norm if norm in _VALID_PREFS else "auto"
    return get_lang()


def save_lang_pref(pref: str) -> str:
    """Persist language preference to ``cli_prefs.json`` and apply immediately."""
    norm = _normalize_pref(pref) or "auto"
    path = _prefs_path()
    if path is not None:
        try:
            data: dict[str, Any] = {}
            if path.is_file():
                existing = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    data = existing
            data["lang"] = norm
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except (OSError, ValueError, TypeError):
            pass  # Expected: read-only data dir or invalid prefs file; runtime override still applies.
    return set_lang(norm)


def tr(zh: str, en: str) -> str:
    """Return ``en`` when English is active, otherwise ``zh``."""
    return en if is_en() else zh
