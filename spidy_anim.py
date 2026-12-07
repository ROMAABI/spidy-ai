#!/usr/bin/env python3
"""spidy_anim.py - spider themed "working" animations for the Spidy OS assistant TUI.

Four renderers (pure Rich, no Textual needed) + optional Textual widgets:

  1. SpiderScene     full scene: a spider walks a silk thread and wraps 4 flies
                     (4 flies = think / search / read / write). Corner webs, silk trail.
  2. SpidyLogo       SPIDY logo, a spider runs under it and the silk lights the letters
  3. SilkBar         thin 2-row braille bar (above the composer)
  4. DanglingSpider  compact 3-row braille spider on a thread + phase text (message header)

Hook it to REAL events (never fake progress):

    anim = WorkingState()
    anim.begin_turn()                       # user sent a message
    anim.set_phase(SEARCHING)               # web_search started
    anim.set_phase(READING)                 # fetching pages
    anim.set_phase(WRITING)                 # first token arrived
    anim.set_phase(TOOL, "bash cat x")      # tool call running
    anim.end_turn()                         # done / error / Esc

Run `python spidy_anim.py` for a live demo (needs textual), `--still` to print one frame,
`--bench` to time the renderers.  Truecolor terminal required (falls back to nothing here,
the app should show a plain spinner when NO_ANIMATION is set or truecolor is missing).
"""
from __future__ import annotations

import colorsys
import math
import os
import sys
import time
from functools import lru_cache

from rich.style import Style
from rich.text import Text

# The canonical wordmark lives in tui/logo.py (exact 36-column art).
from tui.logo import ASCII_LOGO as LOGO

# ----------------------------------------------------------------------------
# Theme: every colour lives here. Change hues in this block only.
# ----------------------------------------------------------------------------
SPIDER_HUE = 355          # suit red
SILK_HUE = 210            # silk / web blue-white
WEB_HUE = 215             # dim corner webs
RED_HEX = "#e23636"       # title accent

THINKING, SEARCHING, READING, WRITING, TOOL = range(5)
PHASE_NAMES = ["thinking", "searching the web", "reading pages", "writing answer", "running tool"]
PHASE_HUES = [185, 32, 320, 2, 230]
STEP_NAMES = ["think", "search", "read", "write"]
FLY_X = [34, 46, 58, 70]  # physical x of the four flies in the scene

FPS = 12
SCENE_W, SCENE_H = 64, 26

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


# ----------------------------------------------------------------------------
# colour helpers
# ----------------------------------------------------------------------------
@lru_cache(maxsize=8192)
def _hsl(h: int, s: int, l: int) -> str:
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360.0, l / 100.0, s / 100.0)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def hsl(h: float, s: float, l: float) -> str:
    return _hsl(int(round(h)) % 360, int(round(max(0, min(s, 100)))), int(round(max(0, min(l, 98)))))


@lru_cache(maxsize=16384)
def _style(fg: str | None, bg: str | None = None) -> Style:
    return Style(color=fg, bgcolor=bg)


SILK = hsl(SILK_HUE, 25, 84)
SILK_DIM = hsl(WEB_HUE, 12, 26)
WHITE = hsl(0, 0, 96)


def dseg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    ll = dx * dx + dy * dy
    u = ((px - x1) * dx + (py - y1) * dy) / ll if ll else 0.0
    u = max(0.0, min(1.0, u))
    qx, qy = x1 + u * dx, y1 + u * dy
    return math.hypot(px - qx, py - qy)


# ----------------------------------------------------------------------------
# state (driven by REAL events from the app)
# ----------------------------------------------------------------------------
class WorkingState:
    def __init__(self) -> None:
        self.t = 0
        self.cur = THINKING
        self.age = 0
        self.pac_x = -8.0        # spider x (physical units) in the scene
        self.active = False
        self.tool_label = "bash"
        self._phase_start = 0
        self._turn_start = time.monotonic()
        self._last_step = 0.0

    # --- events -----------------------------------------------------------
    def begin_turn(self) -> None:
        self.active = True
        self.cur = THINKING
        self.pac_x = -8.0
        self._phase_start = self.t
        self.age = 0
        self._turn_start = time.monotonic()

    def end_turn(self) -> None:
        self.active = False

    def set_phase(self, cur: int, tool_label: str | None = None) -> None:
        if tool_label:
            self.tool_label = tool_label
        if cur == self.cur:
            return
        if cur < self.cur:
            self.pac_x = -8.0    # wrap through the "tunnel"
        self.cur = cur
        self._phase_start = self.t

    # --- clock ------------------------------------------------------------
    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._turn_start

    @property
    def hue(self) -> int:
        return PHASE_HUES[self.cur]

    def step(self) -> None:
        self.t += 1
        self.age = self.t - self._phase_start
        cur = self.cur
        if cur == TOOL:
            tgt = FLY_X[0] - 11.8
        elif cur > 0 and self.age < 8:
            tgt = FLY_X[cur - 1] - 4
        else:
            tgt = FLY_X[cur] - 11.8
        self.pac_x += (tgt - self.pac_x) * 0.12

    def advance(self) -> None:
        """Step at most once per frame no matter how many widgets call it."""
        now = time.monotonic()
        if now - self._last_step >= 0.9 / FPS:
            self._last_step = now
            self.step()


# ----------------------------------------------------------------------------
# half-block pixel renderer  (pixel grid W x H -> W cols x H/2 rows)
# pixels are ~1.2x wider than tall, so geometry uses X=(x+0.5)*1.2, Y=y+0.5
# ----------------------------------------------------------------------------
def render_halfblock(w: int, h: int, fn) -> Text:
    out = Text(no_wrap=True, overflow="crop")
    rows = h // 2
    for cy in range(rows):
        for x in range(w):
            a = fn(x, 2 * cy)
            b = fn(x, 2 * cy + 1)
            if a is None and b is None:
                out.append(" ")
            elif a is not None and b is not None:
                out.append("▀", _style(a, b))
            elif a is not None:
                out.append("▀", _style(a))
            else:
                out.append("▄", _style(b))
        if cy < rows - 1:
            out.append("\n")
    return out


# ----------------------------------------------------------------------------
# braille canvas (2x4 dots per cell)
# ----------------------------------------------------------------------------
class BC:
    BITS = ((0x01, 0x02, 0x04, 0x40), (0x08, 0x10, 0x20, 0x80))

    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = w, h
        self.bits = [0] * (w * h)
        self.col: list[str | None] = [None] * (w * h)
        self.br = [0.0] * (w * h)

    def plot(self, x: float, y: float, color: str, br: float) -> None:
        x, y = int(round(x)), int(round(y))
        if x < 0 or y < 0 or x >= self.w * 2 or y >= self.h * 4:
            return
        i = (y >> 2) * self.w + (x >> 1)
        self.bits[i] |= self.BITS[x & 1][y & 3]
        if br >= self.br[i]:
            self.br[i] = br
            self.col[i] = color

    def lines(self) -> list[Text]:
        res: list[Text] = []
        for r in range(self.h):
            line = Text(no_wrap=True, overflow="crop")
            for c in range(self.w):
                i = r * self.w + c
                if not self.bits[i]:
                    line.append(" ")
                else:
                    line.append(chr(0x2800 + self.bits[i]), _style(self.col[i]))
            res.append(line)
        return res

    def render(self) -> Text:
        return Text("\n").join(self.lines())


# ----------------------------------------------------------------------------
# sprites
# ----------------------------------------------------------------------------
def make_spider(t: int, s: float, foot_rel: float, lt: float):
    """Side-view spider walking on a thread, facing right. dx,dy relative to its centre."""
    legs = []
    for i in range(4):
        ph = t * 0.5 + i * math.pi / 2
        sg = i - 1.5
        ax, ay = -0.5 + i * 0.9, 0.6
        kx, ky = ax + sg * 1.5, ay - 2.6
        fx = ax + sg * 2.6 + 1.2 * math.cos(ph)
        fy = foot_rel - max(0.0, math.sin(ph)) * 1.3
        legs.append((ax, ay, kx, ky, fx, fy))
    c_eye = WHITE
    c_thorax = hsl(SPIDER_HUE, 80, 44)
    c_band = hsl(SPIDER_HUE, 70, 36)
    c_hi = hsl(SPIDER_HUE, 90, 60)
    c_abd = hsl(SPIDER_HUE, 85, 50)
    c_leg = hsl(SPIDER_HUE, 60, 40)

    def px(dx: float, dy: float):
        u, v = dx / s, dy / s
        if (u - 2.5) ** 2 + (v + 0.9) ** 2 < 0.35 or (u - 2.7) ** 2 + (v - 0.25) ** 2 < 0.3:
            return c_eye
        a, b = (u - 0.9) / 2.2, (v + 0.1) / 1.9
        if a * a + b * b <= 1:
            return c_thorax
        a, b = (u + 3) / 3.2, (v - 0.2) / 2.7
        if a * a + b * b <= 1:
            if abs(u + 3) < 0.5:
                return c_band
            if v < -1.2:
                return c_hi
            return c_abd
        for ax, ay, kx, ky, fx, fy in legs:
            if dseg(u, v, ax, ay, kx, ky) < lt or dseg(u, v, kx, ky, fx, fy) < lt:
                return c_leg
        return None

    return px


_HANG_LEGS = [
    [(-1, -1.5), (-3.6, -3.8), (-5.4, -2.6)],
    [(-1.2, -0.5), (-4.4, -1.6), (-6, 0.6)],
    [(-1.2, 0.6), (-4.4, 1.8), (-5.8, 4)],
    [(-1, 1.6), (-3.4, 3.8), (-4.4, 5.6)],
]


def make_hang(t: int, s: float, lt: float):
    """Spider hanging head-up on a thread."""
    legs = []
    for lg in range(4):
        for sg in (-1, 1):
            pt = _HANG_LEGS[lg]
            w = 0.6 * math.sin(t * 0.3 + lg)
            legs.append((sg * pt[0][0], pt[0][1], sg * pt[1][0], pt[1][1], sg * pt[2][0], pt[2][1] + w))
    c_head = hsl(SPIDER_HUE, 85, 54)
    c_abd = hsl(SPIDER_HUE, 85, 50)
    c_leg = hsl(SPIDER_HUE, 60, 42)

    def px(dx: float, dy: float):
        u, v = dx / s, dy / s
        if (abs(u) - 0.7) ** 2 + (v + 2.5) ** 2 <= 0.3:
            return WHITE
        if u * u + (v + 2.2) ** 2 <= 2.25:
            return c_head
        if (u / 1.9) ** 2 + ((v - 1.2) / 3.0) ** 2 <= 1:
            return c_abd
        for ax, ay, kx, ky, fx, fy in legs:
            if dseg(u, v, ax, ay, kx, ky) < lt or dseg(u, v, kx, ky, fx, fy) < lt:
                return c_leg
        return None

    return px


def fly_pix(t: int, X: float, Y: float, fx: float, fy: float, i: int, hue: int, trapped: bool):
    dx, dy = X - fx, Y - fy
    if (dx / 1.6) ** 2 + (dy / 1.1) ** 2 <= 1:
        return hsl(215, 20, 42) if trapped else hsl(hue, 90, 60)
    wy = fy - 1.5 - 0.6 * math.sin(t * 1.8 + i)
    if ((dx + 0.3) / 1.5) ** 2 + ((Y - wy) / 0.65) ** 2 <= 1:
        return hsl(200, 35, 90)
    if trapped:
        d = math.hypot(dx, dy)
        if abs(d - 3.8) < 0.5:
            return hsl(210, 20, 50)
        if d < 3.8 and (abs(dx) < 0.35 or abs(dy) < 0.35):
            return hsl(210, 18, 40)
    return None


@lru_cache(maxsize=4)
def _web_mask(w: int, h: int, radius: float, arcs: tuple) -> dict:
    """Static corner webs (top-left + top-right): {(x, y): distance_from_corner}."""
    wp = w * 1.2
    sp5 = math.pi / 2 / 5
    mask: dict = {}
    for y in range(h):
        for x in range(w):
            X, Y = (x + 0.5) * 1.2, y + 0.5
            for corner in (0.0, wp):
                dx = abs(X - corner)
                dist = math.hypot(dx, Y)
                if dist > radius or dist < 2:
                    continue
                th = math.atan2(Y, dx)
                fr = (th % sp5) / sp5
                j = round(th / sp5)
                on = abs(th - j * sp5) * dist < 0.55
                if not on:
                    for a in arcs:
                        rr = a * (1 - 0.12 * math.sin(math.pi * fr))
                        if abs(dist - rr) < 0.6:
                            on = True
                            break
                if on:
                    mask[(x, y)] = dist
                    break
    return mask


def _web_color(dist: float, t: int, radius: float) -> str:
    lit = abs(dist - ((t * 0.5) % (radius + 4))) < 1.2
    return hsl(WEB_HUE, 12, 26 + (20 if lit else 0))


# ----------------------------------------------------------------------------
# text helpers (HUD)
# ----------------------------------------------------------------------------
def shimmer_text(txt: str, pos: float, hue: float) -> Text:
    out = Text(no_wrap=True)
    for i, ch in enumerate(txt):
        d = abs(i - pos)
        out.append(ch, _style(hsl(hue, 60, 52 + ((4 - d) * 9 if d < 4 else 0))))
    return out


def phase_line(S: WorkingState) -> Text:
    label = f"{S.tool_label}" if S.cur == TOOL else PHASE_NAMES[S.cur]
    hue = 200 if S.cur == TOOL else S.hue
    t = S.t
    out = Text(no_wrap=True)
    out.append(SPIN[t % 10] + " ", _style(hsl(hue, 75, 62)))
    out.append_text(shimmer_text(label, (t * 0.8) % (len(label) + 8) - 4, hue))
    out.append("." * (t % 4) + " " * (3 - t % 4), _style("#8a8a92"))
    out.append(f" {S.elapsed:0.1f}s", _style("#5c5c66"))
    return out


def hud_top(S: WorkingState) -> Text:
    fill = 10 if S.cur == TOOL else round(((S.cur + min(1.0, S.age / 70)) / 4) * 10)
    out = Text(no_wrap=True)
    out.append("SPIDY", _style(RED_HEX))
    out.append(" // OS ASSISTANT", _style("#5c5c66"))
    out.append("   SILK ", _style("#8a8a92"))
    for i in range(10):
        out.append("▰" if i < fill else "▱", _style(hsl(355 - i * 13, 80, 55) if i < fill else "#2a2a30"))
    return out


def hud_bottom(S: WorkingState) -> Text:
    out = Text(no_wrap=True)
    if S.cur == THINKING and S.age < 22:
        if S.t % 8 < 5:
            out.append("SWING!", _style(RED_HEX))
    else:
        out.append_text(phase_line(S))
    out.append("\n")
    for i in range(4):
        if i:
            out.append("   ")
        if S.cur == TOOL:
            out.append("● ", _style(hsl(215, 20, 42)))
            out.append(STEP_NAMES[i], _style("#4a4a54"))
        elif i < S.cur:
            out.append("✓ ", _style(hsl(150, 45, 40)))
            out.append(STEP_NAMES[i], _style("#6c6c76"))
        elif i == S.cur:
            out.append("● ", _style(hsl(PHASE_HUES[i], 85, 55)))
            out.append(STEP_NAMES[i], _style("#f2f2f2"))
        else:
            out.append("● ", _style(hsl(215, 20, 36)))
            out.append(STEP_NAMES[i], _style("#4a4a54"))
    return out


# ----------------------------------------------------------------------------
# 1. scene
# ----------------------------------------------------------------------------
def scene_fn(S: WorkingState):
    t, cur, age, pac = S.t, S.cur, S.age, S.pac_x
    cy_s, s = 9.2, 1.15
    foot = (15.5 - cy_s) / s
    shift = int(t * 0.4)
    spider = make_spider(t, s, foot, 0.6)
    web = _web_mask(SCENE_W, SCENE_H, 22, (6, 11, 16, 21))
    flies = []
    for i in range(4):
        vis = cur == TOOL or i >= cur or (i == cur - 1 and age < 5)
        coc = cur < 4 and (i < cur - 1 or (i == cur - 1 and age >= 9))
        flies.append((FLY_X[i] + math.sin(t / 7 + i), 9.0 + math.sin(t / 5 + i * 1.7), vis, coc, cur == TOOL or i != cur))
    burst = 0 < cur < 4 and 5 <= age < 13
    bx = FLY_X[cur - 1] if burst else 0.0
    ba = age - 5
    c_cocoon_band = hsl(210, 15, 64)
    c_rung = hsl(210, 20, 58)
    c_dew = hsl(190, 60, 78)
    c_shot = hsl(210, 30, 92)
    c_star = hsl(210, 20, 95)

    def fn(x: int, y: int):
        X, Y = (x + 0.5) * 1.2, y + 0.5
        if burst:
            bdx, bdy = X - bx, Y - 9.0
            rad = 1 + ba * 0.8
            if math.hypot(bdx, bdy) < rad and (abs(bdx) < 0.7 or abs(bdy) < 0.7 or abs(bdx - bdy) < 0.8 or abs(bdx + bdy) < 0.8):
                return c_star
        sdx, sdy = X - pac, Y - cy_s
        if abs(sdx) < 9 and -6 < sdy < 9:
            c = spider(sdx, sdy)
            if c:
                return c
        for k in range(4):
            fx, fy, vis, coc, trap = flies[k]
            if vis:
                c = fly_pix(t, X, Y, fx, fy, k, PHASE_HUES[k], trap)
                if c:
                    return c
        if cur == TOOL and t % 6 < 4:
            for k in range(4):
                if dseg(X, Y, pac + 2.5, cy_s - 0.5, flies[k][0], flies[k][1]) < 0.5:
                    return c_shot
        for k in range(4):
            if not flies[k][3]:
                continue
            cdx = X - FLY_X[k]
            if abs(cdx) < 0.45 and 15.5 <= Y < 17.5:
                return SILK
            if (cdx / 2.5) ** 2 + ((Y - 20.5) / 3.6) ** 2 <= 1:
                if abs(Y - 19.2) < 0.4 or abs(Y - 21.6) < 0.4:
                    return c_cocoon_band
                return hsl(210, 15, 88 - 8 * (cdx / 2.5))
        if y == 15:
            return SILK if X < pac else SILK_DIM
        if X < pac - 2 and (x + shift) % 6 == 0 and y in (13, 14, 16, 17):
            return c_rung
        if X > pac + 7 and (x + shift) % 9 == 0 and y == 14 and (t + x) % 12 < 6:
            return c_dew
        d = web.get((x, y))
        if d is not None:
            return _web_color(d, t, 22)
        return None

    return fn


def render_scene(S: WorkingState) -> Text:
    return Text("\n").join([hud_top(S), render_halfblock(SCENE_W, SCENE_H, scene_fn(S)), hud_bottom(S)])


# ----------------------------------------------------------------------------
# 2. logo + runner strip
# ----------------------------------------------------------------------------
LOGO_COLS = 36
STRIP_H = 10


def logo_text(S: WorkingState, pac_p: float) -> Text:
    pc = pac_p / 1.2
    out = Text(no_wrap=True, overflow="crop")
    for y, row in enumerate(LOGO):
        for x, ch in enumerate(row):
            if ch == " ":
                out.append(" ")
                continue
            face = ch == "█"
            l = (46 - y * 1.2) if face else 24
            hue = 360 - 135 * (x / 35)
            sat = 82 if face else 65
            d = pc - x
            if d >= 0:
                g = math.exp(-d / 10)
                l += (40 if face else 22) * g
                if g > 0.3:
                    hue, sat = SILK_HUE, 30
            out.append(ch, _style(hsl(hue, sat, l)))
        out.append("\n")
    return out


def strip_fn(S: WorkingState, pac_p: float):
    t = S.t
    s, cy_s = 0.75, 3.5
    foot = (7.5 - cy_s) / s
    spider = make_spider(t, s, foot, 0.8)
    fx, fy = pac_p + 13, 3.6 + 0.6 * math.sin(t / 5)
    shift = int(t * 0.4)
    tr = S.cur == TOOL
    hue = S.hue
    c_shot = hsl(210, 30, 92)
    c_rung = hsl(210, 20, 58)

    def fn(x: int, y: int):
        X, Y = (x + 0.5) * 1.2, y + 0.5
        sdx, sdy = X - pac_p, Y - cy_s
        if abs(sdx) < 8 and -5 < sdy < 7:
            c = spider(sdx, sdy)
            if c:
                return c
        c = fly_pix(t, X, Y, fx, fy, 1, hue, tr)
        if c:
            return c
        if tr and t % 6 < 4 and dseg(X, Y, pac_p + 2, cy_s - 0.4, fx, fy) < 0.45:
            return c_shot
        if y == 7:
            return SILK if X < pac_p else SILK_DIM
        if X < pac_p - 2 and (x + shift) % 6 == 0 and y in (6, 8):
            return c_rung
        return None

    return fn


def render_logo(S: WorkingState) -> Text:
    pac_p = (S.t * 1.0) % 66 - 10
    return Text("\n").join([logo_text(S, pac_p), render_halfblock(LOGO_COLS, STRIP_H, strip_fn(S, pac_p))])


# ----------------------------------------------------------------------------
# 3. silk bar (60 cols x 2 rows, braille)
# ----------------------------------------------------------------------------
def render_silk_bar(S: WorkingState, cols: int = 60) -> Text:
    t = S.t
    b = BC(cols, 2)
    wd = cols * 2
    px = (t * 1.6) % (wd + 40) - 12
    tr = S.cur == TOOL
    c_rung = hsl(210, 20, 58)
    for x in range(wd):
        if x < px:
            b.plot(x, 7, SILK, 1)
        elif x % 4 == 0:
            b.plot(x, 7, SILK_DIM, 0.5)
        if x < px - 2 and x % 7 == 0:
            b.plot(x, 5, c_rung, 0.8)
            b.plot(x, 6, c_rung, 0.8)
    spider = make_spider(t, 0.55, 4 / 0.55, 1.3)
    for y in range(8):
        for x in range(int(px - 10), int(px + 10) + 1):
            c = spider((x - px) * 1.2, y - 3)
            if c:
                b.plot(x, y, c, 3)
    fx = px + 18
    fl = round(math.sin(t * 1.5))
    body = hsl(215, 20, 55) if tr else hsl(S.hue, 90, 62)
    wing = hsl(200, 35, 90)
    b.plot(fx, 3, body, 2)
    b.plot(fx + 1, 3, body, 2)
    b.plot(fx, 2 - fl, wing, 1.5)
    b.plot(fx + 1, 1 - fl, wing, 1.5)
    if tr and t % 6 < 4:
        x = int(round(px + 4))
        while x < fx:
            b.plot(x, 3, hsl(210, 30, 92), 1.8)
            x += 2
    return b.render()


# ----------------------------------------------------------------------------
# 4. dangling spider (compact header)
# ----------------------------------------------------------------------------
def render_dangling(S: WorkingState) -> Text:
    t = S.t
    b = BC(8, 3)
    cx = 8
    yc = 5.5 + 2.2 * (0.5 + 0.5 * math.sin(t * 0.1))
    y = 0
    while y < yc - 2.2:
        b.plot(cx, y, SILK, 1)
        y += 1
    spider = make_hang(t, 0.7, 1.3)
    for y in range(12):
        for x in range(cx - 6, cx + 7):
            c = spider((x - cx) * 1.2, y - yc)
            if c:
                b.plot(x, y, c, 3)
    lines = b.lines()
    lines[1].append("  ")
    lines[1].append_text(phase_line(S))
    return Text("\n").join(lines)


# ----------------------------------------------------------------------------
# optional Textual widgets
# ----------------------------------------------------------------------------
try:  # pragma: no cover - UI glue
    from textual.app import App, ComposeResult
    from textual.widgets import Footer, Static

    class _AnimWidget(Static):
        DEFAULT_CSS = "_AnimWidget { width: auto; height: auto; }"
        render_fn = staticmethod(lambda S: Text(""))

        def __init__(self, anim: WorkingState, **kw) -> None:
            super().__init__("", **kw)
            self.anim = anim

        def on_mount(self) -> None:
            self.set_interval(1 / FPS, self._tick)

        def _tick(self) -> None:
            if not self.anim.active:
                return
            self.anim.advance()
            self.update(type(self).render_fn(self.anim))

    class SpiderScene(_AnimWidget):
        render_fn = staticmethod(render_scene)

    class SpidyLogo(_AnimWidget):
        render_fn = staticmethod(render_logo)

    class SilkBar(_AnimWidget):
        render_fn = staticmethod(render_silk_bar)

    class DanglingSpider(_AnimWidget):
        render_fn = staticmethod(render_dangling)

    class Demo(App):
        CSS = "Screen { background: #0b0b0d; } Static { margin: 1 2; }"
        BINDINGS = [
            ("q", "quit", "quit"),
            ("a", "auto", "auto"),
            ("1", "phase(0)", "think"),
            ("2", "phase(1)", "search"),
            ("3", "phase(2)", "read"),
            ("4", "phase(3)", "write"),
            ("5", "phase(4)", "tool"),
        ]

        def compose(self) -> ComposeResult:
            self.anim = WorkingState()
            self.anim.begin_turn()
            self.auto = True
            yield SpiderScene(self.anim)
            yield SpidyLogo(self.anim)
            yield SilkBar(self.anim)
            yield DanglingSpider(self.anim)
            yield Footer()

        def on_mount(self) -> None:
            self.set_interval(1 / FPS, self._auto)

        def _auto(self) -> None:
            if self.auto:
                self.anim.set_phase(int(self.anim.t / 70) % 4)

        def action_phase(self, n: int) -> None:
            self.auto = False
            self.anim.set_phase(n, "bash cat /etc/os-release" if n == TOOL else None)

        def action_auto(self) -> None:
            self.auto = True

    HAS_TEXTUAL = True
except Exception:  # textual not installed: renderers still work
    HAS_TEXTUAL = False


# ----------------------------------------------------------------------------
# CLI: demo / still / bench
# ----------------------------------------------------------------------------
def _still() -> None:
    from rich.console import Console

    con = Console(color_system="truecolor", force_terminal=True)
    S = WorkingState()
    S.begin_turn()
    S.set_phase(SEARCHING)
    for _ in range(60):
        S.step()
    for fn in (render_scene, render_logo, render_silk_bar, render_dangling):
        con.print(fn(S))
        con.print()


def _bench() -> None:
    S = WorkingState()
    S.begin_turn()
    for name, fn in (("scene", render_scene), ("logo", render_logo), ("bar", render_silk_bar), ("dangling", render_dangling)):
        for ph in range(5):
            S.set_phase(ph)
            S.step()
            fn(S)
        n = 30
        t0 = time.perf_counter()
        for _ in range(n):
            S.step()
            fn(S)
        print(f"{name:9s} {(time.perf_counter() - t0) / n * 1000:6.1f} ms/frame")


if __name__ == "__main__":
    if "--bench" in sys.argv:
        _bench()
    elif "--still" in sys.argv or not HAS_TEXTUAL or os.environ.get("NO_ANIMATION"):
        _still()
    else:
        Demo().run()
