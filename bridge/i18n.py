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
import unicodedata
from pathlib import Path
from typing import Any

_OVERRIDE: str | None = None
_VALID_PREFS = ("auto", "zh-CN", "en")


def _is_utf8_encoding(encoding: str | None) -> bool:
    norm = str(encoding or "").strip().lower().replace("_", "-")
    return norm in ("utf-8", "utf8", "utf-8-sig", "cp65001")


def configure_stdio() -> None:
    """Make CLI/backend stdin/stdout/stderr UTF-8 safe across all OSes and locales.

    - Redirected/piped streams (logs, subprocesses, JSON pipes) and POSIX C/ASCII
      locales are reconfigured to ``utf-8`` with ``errors='replace'`` so Chinese
      output is preserved as valid UTF-8 instead of crashing or turning into '?'.
    - Real Windows consoles on Python 3.6+ already use UTF-8 via ``WriteConsoleW``;
      legacy non-UTF-8 Windows consoles degrade with ``errors='replace'`` (or
      switch to UTF-8 inside modern terminals / SSH) so prints never raise
      ``UnicodeEncodeError``.
    """
    modern_win_tty = sys.platform == "win32" and any(
        os.environ.get(var)
        for var in ("WT_SESSION", "TERM_PROGRAM", "ConEmuPID", "SSH_TTY", "SSH_CONNECTION", "ANSICON")
    )
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        enc = getattr(stream, "encoding", "")
        try:
            is_tty = bool(stream.isatty())
        except Exception:
            is_tty = False
        try:
            if _is_utf8_encoding(enc):
                stream.reconfigure(errors="replace")
            elif sys.platform != "win32" or not is_tty or modern_win_tty:
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (ValueError, OSError, LookupError):
            try:
                stream.reconfigure(errors="replace")
            except (ValueError, OSError):  # Expected: redirected or closed stream may reject reconfigure.
                pass
    stdin = sys.stdin
    if stdin is not None and hasattr(stdin, "reconfigure") and not _is_utf8_encoding(getattr(stdin, "encoding", "")):
        try:
            stdin_tty = bool(stdin.isatty())
        except Exception:
            stdin_tty = False
        if sys.platform != "win32" or not stdin_tty:
            try:
                stdin.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError, LookupError):  # Expected: pipe or closed stdin may reject reconfigure.
                pass


def display_width(text: str) -> int:
    """Return terminal cell width (CJK/fullwidth = 2, combining = 0, others = 1)."""
    width = 0
    for ch in str(text or ""):
        if unicodedata.combining(ch) or unicodedata.category(ch) == "Cf":
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
    return width


def pad_cells(text: str, width: int) -> str:
    """Right-pad ``text`` with spaces to reach at least ``width`` terminal cells."""
    s = str(text or "")
    gap = width - display_width(s)
    return s + (" " * gap if gap > 0 else "")


def _normalize_pref(value: str | None) -> str:
    raw = str(value or "").strip()
    low = raw.lower().replace("_", "-")
    if low in ("en", "en-us", "en-gb", "english") or low.startswith("en-"):
        return "en"
    if low in ("zh", "cn", "zh-cn", "zh-hans", "zh-tw", "zh-hk", "zh-sg", "chinese") or low.startswith("zh-"):
        return "zh-CN"
    if low in ("auto", "system"):
        return "auto"
    return ""


def _cli_prefs_path() -> Path:
    custom = (os.environ.get("ANY_CLI_HOME") or "").strip()
    base = Path(custom).expanduser() if custom else (Path.home() / ".any")
    return base / "cli_prefs.json"


def _legacy_prefs_path() -> Path | None:
    try:
        from . import common
        return Path(common.app_context().log_dir) / "cli_prefs.json"
    except Exception:
        return None


def _prefs_path() -> Path | None:
    return _cli_prefs_path()


def _read_saved_pref() -> str:
    candidates: list[Path] = [_cli_prefs_path()]
    legacy = _legacy_prefs_path()
    if legacy is not None and legacy != candidates[0]:
        candidates.append(legacy)
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                norm = _normalize_pref(data.get("lang"))
                if norm:
                    return norm
        except Exception:
            continue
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
