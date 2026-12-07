"""The one canonical SPIDY landing wordmark for the Textual TUI.

The ASCII art is copied verbatim from the design brief. Colour is applied per
character with Rich styles: a rose -> purple -> blue gradient on faces, a
darkened version on the extrusion/shadow glyphs, and a one-shot white shimmer.
"""

from __future__ import annotations

import colorsys
from typing import Iterable

from rich.style import Style
from rich.text import Text
from textual.widgets import Static

# Exactly 36 columns per row, including trailing spaces on the lower rows.
ASCII_LOGO: tuple[str, ...] = (
    "███████╗██████╗ ██╗██████╗ ██╗   ██╗",
    "██╔════╝██╔══██╗██║██╔══██╗╚██╗ ██╔╝",
    "███████╗██████╔╝██║██║  ██║ ╚████╔╝ ",
    "╚════██║██╔═══╝ ██║██║  ██║  ╚██╔╝  ",
    "███████║██║     ██║██████╔╝   ██║   ",
    "╚══════╝╚═╝     ╚═╝╚═════╝    ╚═╝   ",
)
LOGO_WIDTH = 36
TAGLINE = "local voice assistant · offline"
NARROW_LIMIT = 42

_FACE = frozenset("█")
_SHADOW = frozenset("╗╔║═╝╚")
_SHIMMER_TICKS = 27  # 27 * 30ms ≈ 810ms
_SHIMMER_HALF = 2


def _hue(x: int, width: int) -> float:
    return 360 - 135 * (x / max(1, width - 1))


def _hex_color(hue: float, saturation: float, lightness: float) -> str:
    red, green, blue = colorsys.hls_to_rgb(
        (hue % 360) / 360, min(1.0, max(0.0, lightness)), saturation
    )
    return "#%02x%02x%02x" % (
        round(red * 255),
        round(green * 255),
        round(blue * 255),
    )


def _char_style(
    char: str,
    x: int,
    y: int,
    row_count: int,
    shimmer_x: int | None,
    truecolor: bool,
    width: int,
) -> Style:
    if char == " ":
        return Style()
    face = char in _FACE
    shadow = char in _SHADOW
    if not face and not shadow:
        return Style()

    if not truecolor:
        return Style(bold=True) if face else Style(dim=True)

    hue = _hue(x, width)
    if face:
        saturation = 0.82
        lightness = 0.52 - (0.06 * y / max(1, row_count - 1))
    else:
        saturation = 0.65
        lightness = 0.28
    if shimmer_x is not None and abs(x - shimmer_x) <= _SHIMMER_HALF:
        lightness = min(0.99, lightness + 0.35)
    return Style(
        color=_hex_color(hue, saturation, lightness),
        bold=face,
    )


def build_logo_text(
    terminal_width: int,
    *,
    shimmer_x: int | None = None,
    truecolor: bool = True,
) -> Text:
    """Render the wordmark plus tagline for the given terminal width."""
    narrow = terminal_width < NARROW_LIMIT
    rows: Iterable[str] = ("SPIDY",) if narrow else ASCII_LOGO
    width = 5 if narrow else LOGO_WIDTH

    result = Text()
    for y, row in enumerate(rows):
        if y:
            result.append("\n")
        for x, char in enumerate(row):
            result.append(
                char,
                _char_style(char, x, y, len(tuple(rows)), shimmer_x, truecolor, width),
            )
    result.append("\n\n")
    result.append(TAGLINE, Style(dim=True))
    return result


class SpidyLogo(Static):
    """Landing wordmark with a one-shot shimmer, not a continuous animation."""

    DEFAULT_CSS = """
    SpidyLogo {
        width: 1fr;
        height: auto;
        content-align: center middle;
        text-align: center;
    }
    """

    def on_mount(self) -> None:
        console = getattr(self.app, "console", None)
        self._truecolor = getattr(console, "color_system", None) == "truecolor"
        self._tick_count = 0
        self._shimmer_timer = None
        self._render_logo()
        if self._truecolor:
            self._shimmer_timer = self.set_interval(0.03, self._shimmer_tick)

    def _terminal_width(self) -> int:
        width = self.size.width
        if not width:
            width = getattr(getattr(self.app, "console", None), "width", 80)
        return width

    def _render_logo(self, shimmer_x: int | None = None) -> None:
        self.update(
            build_logo_text(
                self._terminal_width(),
                shimmer_x=shimmer_x,
                truecolor=getattr(self, "_truecolor", False),
            )
        )

    def _shimmer_tick(self) -> None:
        self._tick_count += 1
        if self._tick_count >= _SHIMMER_TICKS:
            if self._shimmer_timer is not None:
                self._shimmer_timer.stop()
                self._shimmer_timer = None
            self._render_logo()
            return
        progress = self._tick_count / _SHIMMER_TICKS
        x = int(-_SHIMMER_HALF + progress * (LOGO_WIDTH + 2 * _SHIMMER_HALF))
        self._render_logo(x)

    def on_resize(self) -> None:
        if getattr(self, "_truecolor", False) and self._shimmer_timer is not None:
            return  # the in-flight sweep will render with the new width
        self._render_logo()


__all__ = ["ASCII_LOGO", "LOGO_WIDTH", "TAGLINE", "SpidyLogo", "build_logo_text"]
