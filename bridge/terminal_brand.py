# -*- coding: utf-8 -*-
"""Brand palette, logo rasteriser and splash screen for the AnY terminal."""
import os
import logging
import time
from functools import lru_cache

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.filter import LineFilter
from textual.app import ComposeResult
from textual.containers import Center, Vertical
from textual.screen import Screen
from textual.widgets import Static

from .terminal_appearance import (
    AppearanceConfig,
    PRESETS,
    build_theme,
    default_appearance,
    resolve_palette,
)

logger = logging.getLogger(__name__)

_COZY = PRESETS["any"]
INK = _COZY.background
PAPER = _COZY.foreground
SILVER = _COZY.secondary
GOLD = _COZY.primary
CORAL = _COZY.coral
RED = _COZY.error
MINT = _COZY.success
MUTED_TEXT = _COZY.muted
AGENT_FALLBACKS = _COZY.agent_fallbacks
GOLD_HI = "#fff0d4"
GOLD_DEEP = "#d97543"
CHROME_HI = _COZY.foreground
CHROME_LO = _COZY.muted
RAISED = _COZY.surface

TERMINAL_THEME = build_theme(AppearanceConfig(preset="any"), name="any")
TERMINAL_LIGHT_THEME = build_theme(AppearanceConfig(preset="any-light"), name="any-light")
TERMINAL_ANSI_THEME = build_theme(AppearanceConfig(preset="any-ansi"), name="any-ansi")

# RichLog keeps rendered segments across theme changes. Translate their brand
# colors at paint time so that history, live output and the sidebar switch together.
_LIGHT_COLORS = {
    PAPER: "#2b241e", SILVER: "#257a6c", GOLD: "#a86212", CORAL: "#c24e3a",
    RED: "#b83b4b", MINT: "#227966", MUTED_TEXT: "#6e6155",
    "#e6eef6": "#1d2835", "#b7d0dc": "#24546a", "#e4a832": "#795000",
    "#ff977a": "#913715", "#ff7a85": "#a42731", "#88d3b8": "#136046",
    "#a6b6c7": "#455565",
}


@lru_cache(maxsize=1024)
def _light_style(style, background):
    has_explicit_bg = bool(style.bgcolor and not style.bgcolor.is_default)
    bg = style.bgcolor.get_truecolor() if has_explicit_bg else background
    if has_explicit_bg and bg.hex in (RAISED, "#12171f"):
        style += Style(bgcolor="#efe7db")
    elif has_explicit_bg and sum(bg) < 510:
        # Keep dark code blocks, reverse badges and the splash artwork intact.
        return style
    if style.color and not style.color.is_default:
        rgb = style.color.get_truecolor()
        color = _LIGHT_COLORS.get(rgb.hex)
        if not color and (rgb.red * 299 + rgb.green * 587 + rgb.blue * 114) > 90000:
            # Member colors can be arbitrary, including white or bright cyan.
            scale = 90 / max(rgb)
            color = "#" + "".join(f"{int(v * scale):02x}" for v in rgb)
        if color:
            return style + Style(color=color, dim=False)
    return style


class LightContrast(LineFilter):
    def apply(self, segments, background):
        rgb = background.rich_color.get_truecolor()
        return [Segment(text, _light_style(style, rgb) if style else style, control)
                for text, style, control in segments]


LIGHT_CONTRAST = LightContrast()


# Logo geometry in the SVG's 256-space (design/brand/any-logo-t2).
# The brand A is vertically squashed (x0.85 around y=105): apex y 44 -> 53.15, crossbar
# y 103/121 -> 103.3/118.6. In the terminal the long thin feet read as noise, so the legs
# are cut at y=146 - just past where they exit the Y's arms (~y 139) - instead of 156.85.
def _sq(y):
    return 105.0 + (y - 105.0) * 0.85


Y_POLY = ((26.2, 38), (56.2, 38), (128, 162.3), (199.8, 38), (229.8, 38), (142, 190),
          (142, 202), (156, 202), (156, 214), (100, 214), (100, 202), (114, 202), (114, 190))
A_LEG_CUT = 146.0
A_OUTER = ((128, _sq(44)), (191.1, A_LEG_CUT), (176.6, A_LEG_CUT), (158, _sq(121)), (98, _sq(121)),
           (79.4, A_LEG_CUT), (64.9, A_LEG_CUT))
A_HOLE = ((128, _sq(69.1)), (108.4, _sq(103)), (147.6, _sq(103)))
BBOX = (26.2, 38.0, 229.8 - 26.2, 214 - 38.0)   # x, y, w, h


def _inside(poly, x, y):
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _hex_rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def _lerp(c1, c2, t):
    return tuple(a + (b - a) * t for a, b in zip(c1, c2, strict=True))


_INK_RGB = _hex_rgb(INK)
_CHROME_HI_RGB = _hex_rgb(CHROME_HI)
_CHROME_LO_RGB = _hex_rgb(CHROME_LO)
_GOLD_HI_RGB = _hex_rgb(GOLD_HI)
_GOLD_RGB = _hex_rgb(GOLD)
_GOLD_DEEP_RGB = _hex_rgb(GOLD_DEEP)
_Y_TINT = _hex_rgb("#f4f9ff")
_A_TINT = _GOLD_HI_RGB


def _gradient(shape, t):
    t = min(1.0, max(0.0, t))
    if shape == "Y":
        return _lerp(_CHROME_HI_RGB, _CHROME_LO_RGB, t)
    if t < 0.5:
        return _lerp(_GOLD_HI_RGB, _GOLD_RGB, t * 2)
    return _lerp(_GOLD_RGB, _GOLD_DEEP_RGB, (t - 0.5) * 2)


@lru_cache(maxsize=16)
def _pixels(cols, rows):
    """Sample the logo on the 2-by-4 dot grid of each terminal cell."""
    width, height = cols * 2, rows * 4
    bx, by, bw, bh = BBOX
    scale = min(width / bw, height / bh)
    ox = (width - bw * scale) / 2
    oy = (height - bh * scale) / 2
    grid = []
    for py in range(height):
        row = []
        for px in range(width):
            rs = gs = bs = 0.0
            hits = {"A": 0, "Y": 0}
            covered = 0
            for sy in range(3):
                for sx in range(3):
                    x = bx + (px + (sx + 0.5) / 3 - ox) / scale
                    y = by + (py + (sy + 0.5) / 3 - oy) / scale
                    in_y = _inside(Y_POLY, x, y)
                    in_a = _inside(A_OUTER, x, y) != _inside(A_HOLE, x, y)
                    if in_a and in_y:
                        shape = "Y" if x < 128 and 84 <= y <= 168 else "A"
                    elif in_a:
                        shape = "A"
                    elif in_y:
                        shape = "Y"
                    else:
                        continue
                    covered += 1
                    hits[shape] += 1
                    t = ((x - bx) / bw + (y - by) / bh) / 2
                    r, g, b = _gradient(shape, t)
                    rs += r
                    gs += g
                    bs += b
            coverage = covered / 9
            if covered:
                base = _lerp(_INK_RGB, (rs / covered, gs / covered, bs / covered), coverage)
                tint = _A_TINT if hits["A"] >= hits["Y"] else _Y_TINT
            else:
                base = _INK_RGB
                tint = _INK_RGB
            d = ((px + 0.5) + (py + 0.5)) / (width + height)
            row.append((base, coverage, d, tint))
        grid.append(row)
    return grid


def _style_rgb(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def logo_art(cols, rows, *, sweep=None, reveal=1.0):
    """Rasterise the AnY mark using the finer 2-by-4 Braille dot grid."""
    grid = _pixels(cols, rows)
    art = Text()
    for line in range(rows):
        if line:
            art.append("\n")
        for col in range(cols):
            dots = 0
            colors = []
            for dy, bits in enumerate(((1, 8), (2, 16), (4, 32), (64, 128))):
                for dx, bit in enumerate(bits):
                    base, coverage, d, tint = grid[line * 4 + dy][col * 2 + dx]
                    if coverage < 0.4 or d > reveal:
                        continue
                    if sweep is not None:
                        factor = max(0.0, 1 - abs(d - sweep) / 0.06)
                        base = _lerp(base, tint, factor * 0.65)
                    dots |= bit
                    colors.append(base)
            if dots:
                color = tuple(sum(c[channel] for c in colors) / len(colors) for channel in range(3))
                art.append(chr(0x2800 + dots), style=_style_rgb(color))
            else:
                art.append(" ")
    return art


class WelcomeMark(Static):
    """Compact brand mark for the home masthead: logo art, or plain text without colour."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.compact = False

    def on_mount(self):
        self.redraw()

    def redraw(self):
        app = self.app
        if getattr(app, "no_color", False):
            self.update(Text("AnY", style="bold"))
        elif self.compact:
            pal = getattr(app, "palette", None) or resolve_palette(default_appearance())
            self.update(Text.assemble(
                ("A", f"bold {pal.primary}"),
                ("n", pal.muted),
                ("Y", f"bold {pal.paper}"),
            ))
        else:
            self.update(logo_art(18, 8))

    def render(self):
        if getattr(self.app, "no_color", False):
            return Text("AnY", style="bold")
        return super().render()


class Splash(Screen):
    """Full-screen startup mark: diagonal reveal with a specular sweep, then the wordmark."""

    DURATION = 1.25

    def compose(self) -> ComposeResult:
        with Center(id="splash-center"):
            with Vertical(id="splash-box"):
                yield Static(id="splash-art")
                yield Static(id="splash-word")
                yield Static(id="splash-tag")

    def on_mount(self):
        self.started = time.monotonic()
        self.query_one("#splash-word", Static).display = False
        self.query_one("#splash-tag", Static).display = False
        self.timer = self.set_interval(1 / 30, self.tick)
        self.tick()

    def tick(self):
        try:
            t = time.monotonic() - self.started
            sweep: float | None
            if t < 0.65:
                reveal = t / 0.65
                sweep = reveal
            else:
                reveal = 1.0
                sweep = min(1.0, (t - 0.65) / 0.3) if t < 0.95 else None
            self.query_one("#splash-art", Static).update(logo_art(34, 15, sweep=sweep, reveal=reveal))
            if t >= 0.65:
                word = Text.assemble(("A", f"bold {GOLD}"), (" n ", MUTED_TEXT), ("Y", f"bold {CHROME_HI}"))
                widget = self.query_one("#splash-word", Static)
                widget.update(word)
                widget.display = True
            if t >= 0.8:
                tag = self.query_one("#splash-tag", Static)
                tag.update(Text("Agents and You", style=f"dim {MUTED_TEXT}"))
                tag.display = True
            if t >= self.DURATION:
                self.dismiss()
        except Exception:
            logger.exception("Failed to update terminal splash")

    def on_key(self, event):
        event.stop()
        event.prevent_default()
        self.dismiss(event.character if event.is_printable and not event.character.isspace() else None)

    def on_click(self, event):
        self.dismiss()

    def on_resize(self, event):
        self.tick()


def splash_enabled(app):
    if os.environ.get("ANY_NO_SPLASH") or os.environ.get("ANY_SPLASH") == "0":
        return False
    cfg = getattr(app, "appearance", None)
    if cfg is not None and (not cfg.splash or cfg.motion == "none"):
        return False
    if getattr(app, "no_color", False) or app.animation_level == "none":
        return False
    size = app.size
    return size.width >= 60 and size.height >= 22
