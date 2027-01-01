# -*- coding: utf-8 -*-
"""Configurable appearance profiles, warm/pastel palettes, and safe ANSI fallbacks for AnY TUI."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import logging
import os
from pathlib import Path
import re
import secrets
from typing import Any

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.text import Text
from textual.theme import Theme

from .cli_remote import cli_home
from .i18n import tr

logger = logging.getLogger(__name__)

APPEARANCE_FILENAME = "appearance.json"
APPEARANCE_SCHEMA_VERSION = 1

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass(frozen=True)
class PresetSpec:
    id: str
    zh_label: str
    en_label: str
    zh_desc: str
    en_desc: str
    dark: bool
    ansi_native: bool
    background: str
    surface: str
    panel: str
    foreground: str
    primary: str
    accent: str
    secondary: str
    success: str
    warning: str
    error: str
    muted: str
    gold: str
    coral: str
    select_bg: str
    select_fg: str
    badge_fg: str
    code_theme: str
    agent_fallbacks: tuple[str, ...]

    @property
    def label(self) -> str:
        return tr(self.zh_label, self.en_label)

    @property
    def desc(self) -> str:
        return tr(self.zh_desc, self.en_desc)


PRESETS: dict[str, PresetSpec] = {
    "any": PresetSpec(
        id="any",
        zh_label="暖糖轻盈 (默认)",
        en_label="Cozy Sugar (default)",
        zh_desc="暖色深底",
        en_desc="Warm dark",
        dark=True,
        ansi_native=False,
        background="#1a1721",
        surface="#24202d",
        panel="#564c6c",
        foreground="#f6f0e8",
        primary="#ff9e6d",
        accent="#ff9e6d",
        secondary="#7fe0c8",
        success="#7fe0c8",
        warning="#ffd166",
        error="#ff758f",
        muted="#a89eb8",
        gold="#ffd166",
        coral="#ff8fab",
        select_bg="#393048",
        select_fg="#fff8f0",
        badge_fg="#1a1721",
        code_theme="monokai",
        agent_fallbacks=("#8ecae6", "#ff9ebb", "#9be5a4", "#c9b6ff", "#ffd166", "#7fe0c8"),
    ),
    "any-light": PresetSpec(
        id="any-light",
        zh_label="奶油浅色 (light)",
        en_label="Cream Light (light)",
        zh_desc="暖白浅底",
        en_desc="Warm light",
        dark=False,
        ansi_native=False,
        background="#fbf7f0",
        surface="#f2ebe0",
        panel="#d4c5b0",
        foreground="#2b241e",
        primary="#d46842",
        accent="#d46842",
        secondary="#257a6c",
        success="#257a6c",
        warning="#b46914",
        error="#c24656",
        muted="#75685b",
        gold="#a86212",
        coral="#c85a32",
        select_bg="#eadcc8",
        select_fg="#1f1914",
        badge_fg="#fbf7f0",
        code_theme="friendly",
        agent_fallbacks=("#2563eb", "#be185d", "#15803d", "#6d28d9", "#b45309", "#0f766e"),
    ),
    "any-sky": PresetSpec(
        id="any-sky",
        zh_label="晴空马卡龙 (sky)",
        en_label="Sky Macaron (sky)",
        zh_desc="冷蓝高亮",
        en_desc="Cool sky dark",
        dark=True,
        ansi_native=False,
        background="#151929",
        surface="#1e2438",
        panel="#4d5d8a",
        foreground="#eef4ff",
        primary="#7cc6fe",
        accent="#ff99c8",
        secondary="#80ed99",
        success="#80ed99",
        warning="#ffe066",
        error="#ff758f",
        muted="#96a6c8",
        gold="#ffe066",
        coral="#ff99c8",
        select_bg="#2b3656",
        select_fg="#ffffff",
        badge_fg="#151929",
        code_theme="dracula",
        agent_fallbacks=("#7cc6fe", "#ff99c8", "#80ed99", "#cdb4db", "#ffe066", "#72efdd"),
    ),
    "any-clay": PresetSpec(
        id="any-clay",
        zh_label="陶土暖阳 (clay)",
        en_label="Warm Clay (clay)",
        zh_desc="陶土暖灰",
        en_desc="Warm clay",
        dark=True,
        ansi_native=False,
        background="#1c1917",
        surface="#26221f",
        panel="#5b5148",
        foreground="#f5efe6",
        primary="#e08256",
        accent="#e08256",
        secondary="#86c7a8",
        success="#86c7a8",
        warning="#e8b85a",
        error="#e06c75",
        muted="#a89f96",
        gold="#e8b85a",
        coral="#e89474",
        select_bg="#3b322c",
        select_fg="#fffaf2",
        badge_fg="#1c1917",
        code_theme="one-dark",
        agent_fallbacks=("#7db7d9", "#e5989b", "#95c98a", "#c7b2e6", "#e8b85a", "#86c7a8"),
    ),
    "any-midnight": PresetSpec(
        id="any-midnight",
        zh_label="经典暗夜 (midnight)",
        en_label="Classic Midnight (midnight)",
        zh_desc="深蓝暗色",
        en_desc="Deep midnight",
        dark=True,
        ansi_native=False,
        background="#0b0e13",
        surface="#12171f",
        panel="#283442",
        foreground="#e6eef6",
        primary="#b7d0dc",
        accent="#b7d0dc",
        secondary="#88d3b8",
        success="#88d3b8",
        warning="#ff977a",
        error="#ff7a85",
        muted="#a6b6c7",
        gold="#e4a832",
        coral="#ff977a",
        select_bg="#22303f",
        select_fg="#f2f7fc",
        badge_fg="#0b0e13",
        code_theme="github-dark",
        agent_fallbacks=("#8ebdf4", "#e995b4", "#9ac986", "#c8b6ff", "#88d3b8"),
    ),
    "any-ansi": PresetSpec(
        id="any-ansi",
        zh_label="终端原生 ANSI (ansi)",
        en_label="Native ANSI (ansi)",
        zh_desc="16 色原生",
        en_desc="16-color ANSI",
        dark=True,
        ansi_native=True,
        background="ansi_default",
        surface="ansi_default",
        panel="ansi_bright_black",
        foreground="ansi_default",
        primary="ansi_yellow",
        accent="ansi_cyan",
        secondary="ansi_green",
        success="ansi_green",
        warning="ansi_yellow",
        error="ansi_red",
        muted="ansi_bright_black",
        gold="ansi_yellow",
        coral="ansi_magenta",
        select_bg="ansi_default",
        select_fg="ansi_default",
        badge_fg="ansi_black",
        code_theme="ansi_dark",
        agent_fallbacks=("ansi_cyan", "ansi_magenta", "ansi_green", "ansi_blue", "ansi_yellow"),
    ),
}

PRESET_ORDER: tuple[str, ...] = ("any", "any-light", "any-sky", "any-clay", "any-midnight", "any-ansi")

THEME_ALIASES: dict[str, str] = {
    "dark": "any",
    "cozy": "any",
    "any": "any",
    "light": "any-light",
    "cream": "any-light",
    "any-light": "any-light",
    "sky": "any-sky",
    "pastel": "any-sky",
    "any-sky": "any-sky",
    "clay": "any-clay",
    "warm": "any-clay",
    "any-clay": "any-clay",
    "midnight": "any-midnight",
    "classic": "any-midnight",
    "any-midnight": "any-midnight",
    "ansi": "any-ansi",
    "any-ansi": "any-ansi",
}

ACCENT_SWATCHES: list[tuple[str, str, str]] = [
    ("auto", "跟随主题", ""),
    ("peach", "蜜桃橙", "#ff9e6d"),
    ("sakura", "樱花粉", "#ff8fab"),
    ("mint", "薄荷青", "#7fe0c8"),
    ("sky", "晴空蓝", "#7cc6fe"),
    ("lavender", "熏衣草", "#c5a3ff"),
    ("honey", "蜂蜜黄", "#ffd166"),
    ("coral", "暖珊瑚", "#f4845f"),
    ("sage", "苔藓绿", "#52b788"),
]
_ACCENT_HEX_MAP = {key: hx for key, _, hx in ACCENT_SWATCHES if hx}

BG_MODES: list[tuple[str, str]] = [
    ("transparent", "透明"),
    ("solid", "纯色"),
    ("full_transparent", "全透明"),
]

BORDER_STYLES: list[tuple[str, str]] = [
    ("round", "圆角 ╭─╮"),
    ("solid", "直线 ┌─┐"),
    ("double", "双线 ╔═╗"),
    ("heavy", "粗线 ┏━┓"),
    ("none", "无框"),
]

INPUT_STYLES: list[tuple[str, str]] = [
    ("round", "圆角"),
    ("underline", "顶底线"),
    ("bar", "左竖杠"),
]

SELECT_STYLES: list[tuple[str, str]] = [
    ("soft", "柔底"),
    ("accent", "强调条"),
    ("reverse", "反白"),
]

BUTTON_STYLES: list[tuple[str, str]] = [
    ("ghost", "文字"),
    ("soft", "浅底"),
    ("solid", "实心"),
]

ICON_PACKS: list[tuple[str, str]] = [
    ("soft", "几何"),
    ("playful", "星光"),
    ("emoji", "Emoji"),
    ("ascii", "ASCII"),
]

MESSAGE_STYLES: list[tuple[str, str]] = [
    ("airy", "细线"),
    ("bubble", "卡片"),
    ("classic", "粗条"),
]

DENSITIES: list[tuple[str, str]] = [
    ("airy", "宽松"),
    ("balanced", "标准"),
    ("compact", "紧凑"),
]

COLOR_MODES: list[tuple[str, str]] = [
    ("auto", "自动"),
    ("truecolor", "TrueColor"),
    ("ansi", "ANSI 16色"),
]

MOTION_MODES: list[tuple[str, str]] = [
    ("lively", "活泼"),
    ("subtle", "柔和"),
    ("none", "关闭"),
]

CODE_THEMES: list[tuple[str, str]] = [
    ("auto", "跟随主题"),
    ("monokai", "Monokai"),
    ("dracula", "Dracula"),
    ("one-dark", "One Dark"),
    ("github-dark", "GitHub Dark"),
    ("friendly", "Friendly Light"),
    ("ansi_dark", "ANSI Dark"),
]


@dataclass(frozen=True)
class GlyphSet:
    user: str
    ai: str
    human: str
    system: str
    running: str
    idle: str
    queued: str
    archived: str
    debate: str
    pointer: str
    reply: str
    duration: str
    attach: str
    todo_open: str
    todo_done: str
    note: str
    file_lock: str
    git_branch: str
    user_bar: str
    debate_bar: str
    beats: tuple[str, ...]


GLYPH_PACKS: dict[str, GlyphSet] = {
    "soft": GlyphSet(
        user="◆", ai="●", human="○", system="─",
        running="●", idle="○", queued="○", archived="○",
        debate="✦", pointer="▸", reply="↳", duration="›", attach="📎",
        todo_open="[ ]", todo_done="[x]", note="›", file_lock="▸", git_branch="⎇",
        user_bar="│ ", debate_bar="┃ ",
        beats=("·", "✦", "●", "✦"),
    ),
    "playful": GlyphSet(
        user="✦", ai="◉", human="◌", system="┄",
        running="✦", idle="◌", queued="◦", archived="·",
        debate="✧", pointer="❯", reply="↪", duration="›", attach="📎",
        todo_open="◯", todo_done="✓", note="✧", file_lock="🔒", git_branch="⎇",
        user_bar="┆ ", debate_bar="┃ ",
        beats=("✦", "✧", "⋆", "✧"),
    ),
    "emoji": GlyphSet(
        user="✨", ai="🤖", human="👤", system="💬",
        running="⚡", idle="🫧", queued="⏳", archived="📦",
        debate="🌟", pointer="👉", reply="↩", duration="⏱", attach="📎",
        todo_open="☐", todo_done="✅", note="📌", file_lock="🔒", git_branch="🌿",
        user_bar="│ ", debate_bar="┃ ",
        beats=("✨", "🌟", "💫", "🌟"),
    ),
    "ascii": GlyphSet(
        user="*", ai="@", human="o", system="-",
        running="*", idle="o", queued="~", archived=".",
        debate="+", pointer=">", reply="->", duration=">", attach="[file]",
        todo_open="[ ]", todo_done="[x]", note=">", file_lock="!", git_branch="git:",
        user_bar="| ", debate_bar="| ",
        beats=("-", "\\", "|", "/"),
    ),
}


@dataclass(frozen=True)
class TerminalPalette:
    ink: str
    paper: str
    primary: str
    secondary: str
    silver: str
    gold: str
    coral: str
    red: str
    mint: str
    muted: str
    raised: str
    panel: str
    select_bg: str
    select_fg: str
    badge_fg: str
    code_theme: str
    agent_fallbacks: tuple[str, ...]
    dark: bool
    ansi_safe: bool


@dataclass(frozen=True)
class AppearanceConfig:
    preset: str = "any"
    bg_mode: str = "transparent"
    accent: str = "auto"
    border_style: str = "round"
    input_style: str = "round"
    select_style: str = "soft"
    button_style: str = "ghost"
    icon_pack: str = "soft"
    message_style: str = "airy"
    density: str = "airy"
    color_mode: str = "auto"
    motion: str = "lively"
    splash: bool = True
    code_theme: str = "auto"

    def to_dict(self) -> dict[str, Any]:
        return {"version": APPEARANCE_SCHEMA_VERSION, **asdict(self)}


def default_appearance() -> AppearanceConfig:
    return AppearanceConfig()


def _valid_choice(value: Any, allowed: tuple[str, ...] | list[tuple[str, str]], default: str) -> str:
    keys = allowed if isinstance(allowed, tuple) else tuple(k for k, _ in allowed)
    raw = str(value or "").strip().lower()
    return raw if raw in keys else default


def _valid_accent(value: Any) -> str:
    raw = str(value or "").strip()
    low = raw.lower()
    if low == "auto" or low in _ACCENT_HEX_MAP:
        return low
    if _HEX_RE.match(raw):
        return raw.lower()
    return "auto"


def sanitize_appearance(data: dict[str, Any] | None) -> AppearanceConfig:
    if not isinstance(data, dict):
        return default_appearance()
    preset_raw = str(data.get("preset") or "any").strip().lower()
    preset = THEME_ALIASES.get(preset_raw, "any")
    if preset not in PRESETS:
        preset = "any"
    # Support legacy boolean transparent_bg if present
    bg_raw = data.get("bg_mode")
    if bg_raw is None and "transparent_bg" in data:
        bg_raw = "transparent" if bool(data["transparent_bg"]) else "solid"
    return AppearanceConfig(
        preset=preset,
        bg_mode=_valid_choice(bg_raw, BG_MODES, "transparent"),
        accent=_valid_accent(data.get("accent")),
        border_style=_valid_choice(data.get("border_style"), BORDER_STYLES, "round"),
        input_style=_valid_choice(data.get("input_style"), INPUT_STYLES, "round"),
        select_style=_valid_choice(data.get("select_style"), SELECT_STYLES, "soft"),
        button_style=_valid_choice(data.get("button_style"), BUTTON_STYLES, "ghost"),
        icon_pack=_valid_choice(data.get("icon_pack"), ICON_PACKS, "soft"),
        message_style=_valid_choice(data.get("message_style"), MESSAGE_STYLES, "airy"),
        density=_valid_choice(data.get("density"), DENSITIES, "airy"),
        color_mode=_valid_choice(data.get("color_mode"), COLOR_MODES, "auto"),
        motion=_valid_choice(data.get("motion"), MOTION_MODES, "lively"),
        splash=bool(data.get("splash", True)),
        code_theme=_valid_choice(data.get("code_theme"), CODE_THEMES, "auto"),
    )


def appearance_path() -> Path:
    return cli_home() / APPEARANCE_FILENAME


def read_appearance(*, apply_env: bool = True) -> AppearanceConfig:
    cfg = default_appearance()
    path = appearance_path()
    try:
        raw = json.loads(path.read_text(encoding="utf8"))
        cfg = sanitize_appearance(raw)
    except FileNotFoundError:
        # Expected: first launch has no persisted appearance.json yet
        pass
    except (OSError, ValueError) as exc:
        logger.warning("无法读取外观设置，使用默认配置 · %s", exc)
    if apply_env:
        env_theme = (os.environ.get("ANY_CLI_THEME") or "").strip().lower()
        if env_theme and env_theme in THEME_ALIASES:
            cfg = replace(cfg, preset=THEME_ALIASES[env_theme])
    return cfg


def save_appearance(config: AppearanceConfig) -> Path:
    clean = sanitize_appearance(config.to_dict())
    path = appearance_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + secrets.token_hex(6))
    tmp.write_text(json.dumps(clean.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    tmp.replace(path)
    return path


def detect_low_color_terminal() -> bool:
    """Return True when running in a basic POSIX/Linux terminal that lacks TrueColor."""
    if os.environ.get("NO_COLOR"):
        return True
    colorterm = (os.environ.get("COLORTERM") or "").strip().lower()
    if colorterm in ("truecolor", "24bit"):
        return False
    if os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM"):
        return False
    if os.name == "posix":
        term = (os.environ.get("TERM") or "").strip().lower()
        if term in ("linux", "vt100", "vt220", "dumb", "xterm", "screen", "cons25"):
            return True
    return False


def effective_ansi_safe(config: AppearanceConfig) -> bool:
    if config.preset == "any-ansi" or config.color_mode == "ansi":
        return True
    if config.color_mode == "truecolor":
        return False
    return detect_low_color_terminal()


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def _blend_hex(base: str, tint: str, ratio: float) -> str:
    if not (_HEX_RE.match(base) and _HEX_RE.match(tint)):
        return base
    r1, g1, b1 = _hex_to_rgb(base)
    r2, g2, b2 = _hex_to_rgb(tint)
    r = round(r1 + (r2 - r1) * ratio)
    g = round(g1 + (g2 - g1) * ratio)
    b = round(b1 + (b2 - b1) * ratio)
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def _relative_luma(hex_color: str) -> float:
    if not _HEX_RE.match(hex_color):
        return 128.0
    r, g, b = _hex_to_rgb(hex_color)
    return 0.299 * r + 0.587 * g + 0.114 * b


def resolve_accent_hex(config: AppearanceConfig, spec: PresetSpec) -> str:
    if spec.ansi_native or effective_ansi_safe(config):
        return spec.accent if spec.ansi_native else "ansi_yellow"
    if config.accent == "auto":
        return spec.accent
    if config.accent in _ACCENT_HEX_MAP:
        chosen = _ACCENT_HEX_MAP[config.accent]
    elif _HEX_RE.match(config.accent):
        chosen = config.accent
    else:
        return spec.accent
    # On light backgrounds, darken overly bright pastel swatches so text stays legible.
    if not spec.dark and _relative_luma(chosen) > 165:
        return _blend_hex(chosen, "#2b241e", 0.42)
    return chosen


def resolve_palette(config: AppearanceConfig) -> TerminalPalette:
    ansi_safe = effective_ansi_safe(config)
    spec = PRESETS["any-ansi"] if ansi_safe else PRESETS.get(config.preset, PRESETS["any"])
    accent = resolve_accent_hex(config, spec)
    code_theme = spec.code_theme if config.code_theme == "auto" else config.code_theme
    if ansi_safe:
        return TerminalPalette(
            ink="default",
            paper="default",
            primary="yellow",
            secondary="cyan",
            silver="cyan",
            gold="yellow",
            coral="magenta",
            red="red",
            mint="green",
            muted="bright_black",
            raised="default",
            panel="bright_black",
            select_bg="default",
            select_fg="default",
            badge_fg="black",
            code_theme="ansi_dark" if config.code_theme == "auto" else code_theme,
            agent_fallbacks=("cyan", "magenta", "green", "blue", "yellow"),
            dark=True,
            ansi_safe=True,
        )
    primary = accent if config.accent != "auto" else spec.primary
    select_bg = spec.select_bg if config.accent == "auto" else _blend_hex(spec.background, accent, 0.22 if spec.dark else 0.18)
    badge_fg = "#1a1721" if _relative_luma(primary) > 130 else "#fbf7f0"
    return TerminalPalette(
        ink=spec.background,
        paper=spec.foreground,
        primary=primary,
        secondary=spec.secondary,
        silver=spec.secondary if config.preset != "any-midnight" else spec.primary,
        gold=spec.gold,
        coral=spec.coral,
        red=spec.error,
        mint=spec.success,
        muted=spec.muted,
        raised=spec.surface,
        panel=spec.panel,
        select_bg=select_bg,
        select_fg=spec.select_fg,
        badge_fg=badge_fg,
        code_theme=code_theme,
        agent_fallbacks=spec.agent_fallbacks,
        dark=spec.dark,
        ansi_safe=False,
    )


def resolve_glyphs(config: AppearanceConfig) -> GlyphSet:
    return GLYPH_PACKS.get(config.icon_pack, GLYPH_PACKS["soft"])


def default_theme_variables() -> dict[str, str]:
    """Fallback CSS variables declared on the App so stylesheets always parse cleanly."""
    return build_theme_variables(default_appearance())


def build_theme_variables(config: AppearanceConfig) -> dict[str, str]:
    ansi_safe = effective_ansi_safe(config)
    spec = PRESETS["any-ansi"] if ansi_safe else PRESETS.get(config.preset, PRESETS["any"])
    accent = resolve_accent_hex(config, spec)
    ansi_bg = "ansi_white" if (not spec.dark and not ansi_safe) else "ansi_black"
    ansi_fg = "ansi_black" if (not spec.dark and not ansi_safe) else "ansi_white"

    if ansi_safe:
        return {
            "ansi-background": ansi_bg,
            "ansi-foreground": ansi_fg,
            "border-blurred": "ansi_bright_black",
            "block-cursor-foreground": "ansi_black",
            "block-cursor-background": "ansi_white",
            "input-cursor-background": "ansi_black",
            "input-cursor-foreground": "ansi_bright_white",
            "input-cursor-text-style": "reverse",
            "any-screen-bg": "ansi_default",
            "any-surface": "ansi_default",
            "any-modal-bg": "ansi_default",
            "any-list-bg": "ansi_default",
            "any-input-bg": "ansi_default",
            "any-border": config.border_style,
            "any-border-color": "ansi_bright_black",
            "any-border-focus": "ansi_yellow",
            "any-select-bg": "ansi_default",
            "any-select-fg": "ansi_default",
            "any-select-style": "bold reverse",
            "any-tab-bg": "ansi_default",
            "any-tab-fg": "ansi_default",
            "any-tab-active-bg": "ansi_default",
            "any-tab-active-fg": "ansi_default",
            "any-tab-active-style": "bold reverse",
            "any-btn-bg": "ansi_default",
            "any-btn-fg": "ansi_cyan",
            "any-btn-hover-bg": "ansi_default",
            "any-btn-hover-fg": "ansi_yellow",
            "any-btn-hover-style": "bold reverse",
            "any-approval-border": "ansi_yellow",
            "any-approval-fg": "ansi_yellow",
            "any-danger-fg": "ansi_red",
            "any-preview-bg": "ansi_default",
        }

    # Background transparency rules:
    # - "transparent": dark themes follow terminal background; light theme keeps warm cream canvas for safety.
    # - "full_transparent": even light theme and modal/input surfaces follow terminal background.
    # - "solid": full preset background & elevated surfaces.
    use_transparent_canvas = (
        config.bg_mode == "full_transparent"
        or (config.bg_mode == "transparent" and spec.dark)
    )
    use_transparent_cards = config.bg_mode == "full_transparent"

    screen_bg = "ansi_default" if use_transparent_canvas else spec.background
    surface_bg = "ansi_default" if use_transparent_cards else spec.surface
    modal_bg = "ansi_default" if use_transparent_cards else spec.surface
    list_bg = "ansi_default" if use_transparent_canvas else spec.background
    input_bg = "ansi_default" if use_transparent_cards else spec.surface
    preview_bg = "ansi_default" if use_transparent_cards else _blend_hex(spec.background, spec.surface, 0.5)

    # Border color subtly warms toward accent
    border_color = spec.panel if config.accent == "auto" else _blend_hex(spec.panel, accent, 0.25)

    # Selection bar styling (pre-blended hex — never raw alpha that breaks on Linux 256-color!)
    if config.select_style == "reverse":
        select_bg = accent
        select_fg = "#1a1721" if _relative_luma(accent) > 130 else "#fbf7f0"
        select_style = "bold"
    elif config.select_style == "accent":
        select_bg = _blend_hex(spec.background, accent, 0.34 if spec.dark else 0.28)
        select_fg = spec.select_fg
        select_style = "bold"
    else:
        # "soft": gentle low-glare pill
        select_bg = spec.select_bg if config.accent == "auto" else _blend_hex(spec.background, accent, 0.20 if spec.dark else 0.16)
        select_fg = spec.select_fg
        select_style = "bold"

    tab_active_bg = _blend_hex(spec.surface, accent, 0.26 if spec.dark else 0.22)
    tab_active_fg = spec.select_fg

    if config.button_style == "solid":
        btn_bg = _blend_hex(spec.surface, accent, 0.24 if spec.dark else 0.18)
        btn_fg = spec.foreground
        btn_hover_bg = accent
        btn_hover_fg = "#1a1721" if _relative_luma(accent) > 130 else "#fbf7f0"
    elif config.button_style == "soft":
        btn_bg = spec.surface
        btn_fg = accent
        btn_hover_bg = tab_active_bg
        btn_hover_fg = spec.select_fg
    else:
        # "ghost": crisp airy badge with no heavy box behind it
        btn_bg = "transparent"
        btn_fg = accent
        btn_hover_bg = tab_active_bg
        btn_hover_fg = spec.select_fg

    return {
        "ansi-background": ansi_bg,
        "ansi-foreground": ansi_fg,
        "any-screen-bg": screen_bg,
        "any-surface": surface_bg,
        "any-modal-bg": modal_bg,
        "any-list-bg": list_bg,
        "any-input-bg": input_bg,
        "any-border": config.border_style,
        "any-border-color": border_color,
        "any-border-focus": accent,
        "any-select-bg": select_bg,
        "any-select-fg": select_fg,
        "any-select-style": select_style,
        "any-tab-bg": "transparent",
        "any-tab-fg": spec.muted,
        "any-tab-active-bg": tab_active_bg,
        "any-tab-active-fg": tab_active_fg,
        "any-tab-active-style": "bold",
        "any-btn-bg": btn_bg,
        "any-btn-fg": btn_fg,
        "any-btn-hover-bg": btn_hover_bg,
        "any-btn-hover-fg": btn_hover_fg,
        "any-btn-hover-style": "bold",
        "any-approval-border": spec.coral,
        "any-approval-fg": spec.coral,
        "any-danger-fg": spec.error,
        "any-preview-bg": preview_bg,
    }


def build_theme(config: AppearanceConfig, *, name: str | None = None) -> Theme:
    ansi_safe = effective_ansi_safe(config)
    spec = PRESETS["any-ansi"] if ansi_safe else PRESETS.get(config.preset, PRESETS["any"])
    accent = resolve_accent_hex(config, spec)
    theme_name = name or config.preset
    variables = build_theme_variables(config)
    if ansi_safe:
        return Theme(
            name=theme_name,
            primary="ansi_yellow",
            secondary="ansi_cyan",
            accent="ansi_cyan",
            success="ansi_green",
            warning="ansi_yellow",
            error="ansi_red",
            foreground="ansi_default",
            background="ansi_default",
            surface="ansi_default",
            panel="ansi_bright_black",
            dark=True,
            ansi=True,
            variables=variables,
        )
    primary = accent if config.accent != "auto" else spec.primary
    return Theme(
        name=theme_name,
        primary=primary,
        secondary=spec.secondary,
        accent=accent,
        success=spec.success,
        warning=spec.warning,
        error=spec.error,
        foreground=spec.foreground,
        background=spec.background,
        surface=spec.surface,
        panel=spec.panel,
        dark=spec.dark,
        ansi=True,
        variables=variables,
    )


def register_all_themes(app: Any, config: AppearanceConfig) -> None:
    """Register every preset theme using the current customization knobs."""
    for preset_id in PRESET_ORDER:
        preset_cfg = replace(config, preset=preset_id)
        app.register_theme(build_theme(preset_cfg, name=preset_id))


def appearance_classes(config: AppearanceConfig) -> dict[str, bool]:
    """App-level CSS classes toggled whenever appearance changes."""
    ansi_safe = effective_ansi_safe(config)
    return {
        "-density-airy": config.density == "airy",
        "-density-balanced": config.density == "balanced",
        "-density-compact": config.density == "compact",
        "-input-round": config.input_style == "round",
        "-input-underline": config.input_style == "underline",
        "-input-bar": config.input_style == "bar",
        "-btn-ghost": config.button_style == "ghost",
        "-btn-soft": config.button_style == "soft",
        "-btn-solid": config.button_style == "solid",
        "-border-none": config.border_style == "none",
        "-ansi-safe": ansi_safe,
    }


def rich_box_for_border(border_style: str):
    return {
        "round": box.ROUNDED,
        "solid": box.SQUARE,
        "double": box.DOUBLE,
        "heavy": box.HEAVY,
        "none": box.SIMPLE_HEAD,
    }.get(border_style, box.ROUNDED)


_OPTION_LABELS_EN: dict[str, str] = {
    "跟随主题": "Follow theme",
    "蜜桃橙": "Peach",
    "樱花粉": "Sakura",
    "薄荷青": "Mint",
    "晴空蓝": "Sky Blue",
    "熏衣草": "Lavender",
    "蜂蜜黄": "Honey",
    "暖珊瑚": "Coral",
    "苔藓绿": "Sage",
    "透明": "Transparent",
    "纯色": "Solid",
    "全透明": "Full transparent",
    "圆角 ╭─╮": "Rounded ╭─╮",
    "直线 ┌─┐": "Solid ┌─┐",
    "双线 ╔═╗": "Double ╔═╗",
    "粗线 ┏━┓": "Heavy ┏━┓",
    "无框": "Borderless",
    "圆角": "Rounded",
    "顶底线": "Underline",
    "左竖杠": "Left bar",
    "柔底": "Soft",
    "强调条": "Accent bar",
    "反白": "Reverse",
    "文字": "Ghost",
    "浅底": "Soft",
    "实心": "Solid",
    "几何": "Geometric",
    "星光": "Sparkle",
    "Emoji": "Emoji",
    "ASCII": "ASCII",
    "细线": "Airy",
    "卡片": "Bubble",
    "粗条": "Classic",
    "宽松": "Airy",
    "标准": "Balanced",
    "紧凑": "Compact",
    "自动": "Auto",
    "TrueColor": "TrueColor",
    "ANSI 16色": "ANSI 16-color",
    "活泼": "Lively",
    "柔和": "Subtle",
    "关闭": "Off",
    "透明跟随终端（默认）": "Transparent (default)",
    "主题自带底色": "Solid theme background",
    "全透明（含浅色与卡片）": "Full transparent (incl. cards)",
    "圆角轻盈 ╭─╮": "Rounded ╭─╮",
    "细直线 ┌─┐": "Solid ┌─┐",
    "复古双线 ╔═╗": "Double ╔═╗",
    "粗线条 ┏━┓": "Heavy ┏━┓",
    "极简无框": "Minimal borderless",
    "圆角轻框": "Rounded box",
    "顶底轻线": "Top/bottom rule",
    "经典左竖杠": "Classic left bar",
    "柔光微底（推荐）": "Soft glow (recommended)",
    "暖色高亮条": "Accent highlight bar",
    "高对比反白（Linux 安全）": "High-contrast reverse (Linux safe)",
    "轻盈文字徽章（默认）": "Ghost badge (default)",
    "柔和浅底块": "Soft pill",
    "实心按钮": "Solid button",
    "柔和几何（默认）": "Soft geometric (default)",
    "星光活泼": "Playful sparkle",
    "Emoji 表情": "Emoji icons",
    "纯 ASCII（老终端安全）": "ASCII only (legacy safe)",
    "轻盈细线（默认）": "Airy hairline (default)",
    "圆角卡片": "Rounded bubble",
    "经典粗条": "Classic thick bar",
    "轻盈宽松": "Airy",
    "均衡标准": "Balanced",
    "紧凑信息密": "Compact",
    "自动适配终端": "Auto-detect terminal",
    "真彩 TrueColor": "TrueColor (24-bit)",
    "16色 ANSI 高对比": "16-color ANSI",
    "活泼跳动": "Lively",
    "柔和微动": "Subtle",
    "关闭动效": "Off",
}


def format_option_label(choices: list[tuple[str, str]], value: str) -> str:
    mapping = dict(choices)
    zh = mapping.get(value, value)
    return tr(zh, _OPTION_LABELS_EN.get(zh, zh))


def format_accent_label(accent: str) -> str:
    for key, label, hx in ACCENT_SWATCHES:
        if accent == key:
            loc = tr(label, _OPTION_LABELS_EN.get(label, label))
            return f"{loc} ({hx})" if hx else loc
    return tr(f"自定义 ({accent})", f"Custom ({accent})")


def build_preview_panel(config: AppearanceConfig) -> Panel:
    """Render a compact live preview card reflecting the exact appearance config."""
    pal = resolve_palette(config)
    glyphs = resolve_glyphs(config)
    spec = PRESETS["any-ansi"] if pal.ansi_safe else PRESETS.get(config.preset, PRESETS["any"])

    head = Text()
    head.append("A", style=f"bold {pal.primary}")
    head.append("n", style=pal.muted)
    head.append("Y", style=f"bold {pal.paper}")
    head.append("  ", style=pal.muted)
    if pal.ansi_safe:
        sel_style = "bold reverse"
    elif config.select_style == "reverse":
        sel_style = f"bold {pal.badge_fg} on {pal.primary}"
    else:
        sel_style = f"bold {pal.select_fg} on {pal.select_bg}"
    head.append(tr(f" {glyphs.pointer} 当前选中 ", f" {glyphs.pointer} Selected "), style=sel_style)
    head.append(tr(f"  {glyphs.idle} 待机", f"  {glyphs.idle} Idle"), style=pal.muted)
    if config.bg_mode != "solid" and not pal.ansi_safe:
        head.append(tr("  · 透明底", "  · Transparent"), style=pal.muted)

    # Compact 1-line simulated chat snippet
    chat = Text()
    if config.message_style == "classic":
        chat.append("▌ ", style=pal.silver)
    elif config.message_style == "bubble":
        chat.append("╭ ", style=pal.primary)
    else:
        chat.append(glyphs.user_bar, style=pal.primary)
    chat.append(tr(f"{glyphs.user} 你 ", f"{glyphs.user} You "), style=f"bold {pal.silver}")
    chat.append(tr("轻盈圆角   ", "Airy rounded   "), style=pal.paper)
    ai_color = pal.agent_fallbacks[0] if pal.agent_fallbacks else pal.gold
    chat.append(f"{glyphs.ai} Claude ", style=f"bold {ai_color}")
    chat.append(format_option_label(BORDER_STYLES, config.border_style), style=f"bold {pal.primary}")
    chat.append(" · ", style=pal.muted)
    chat.append(format_option_label(SELECT_STYLES, config.select_style), style=f"bold {pal.mint}")

    border_color = pal.panel if not pal.ansi_safe else "bright_black"
    if config.border_style == "none":
        return Panel(
            Group(head, chat),
            box=box.SIMPLE,
            border_style=border_color,
            padding=(0, 1),
        )
    return Panel(
        Group(head, chat),
        title=Text(tr(f" 预览 · {spec.label} ", f" Preview · {spec.label} "), style=f"bold {pal.primary}"),
        title_align="left",
        box=rich_box_for_border(config.border_style),
        border_style=border_color,
        padding=(0, 1),
    )
