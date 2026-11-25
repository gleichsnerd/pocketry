"""Low-level painters: the pixel-drawing behind the UI components.

App code normally uses the components in `pocketry.ui`; reach for these
only inside a `Draw(...)` element when building a new visual component.
Every painter takes its colours and sizes from the current theme.

    label      text, aligned inside a rect and shortened to fit
    bar        horizontal value bar (unipolar or centred)
    dial       rotary knob face, smooth and cached
    meter      level meter on a decibel scale
    dot        status light
    scrollbar  position marker for long lists
    toast      transient message (toast_rect says where it lands)
    waveform   min/max waveform with a playhead
"""
from __future__ import annotations

import math

import pygame

from . import theme as _theme


def _t():
    return _theme.current()


def _fit(font, s: str, max_w: int) -> str:
    if max_w <= 0 or font.size(s)[0] <= max_w:
        return s
    while len(s) > 1 and font.size(s + "..")[0] > max_w:
        s = s[:-1]
    return s + ".."


_text_cache: dict = {}


def _fast(surf, alpha: bool = False):
    """Convert a picture to the display's pixel format so later blits need no
    conversion. Before a display exists (tests, previews) it is left as is."""
    try:
        return surf.convert_alpha() if alpha else surf.convert()
    except pygame.error:
        return surf


def label(surf, s: str, rect, size="md", color="text", align: str = "left", valign: str = "center",
          upper: bool = False, family: str | None = None, glow=None) -> pygame.Rect:
    """Draw text inside `rect`. Text that is too wide is shortened with '..'. `family` picks a
    face from the theme's font.families; `glow` (a colour) puts a soft halo round it."""
    t = _t()
    rect = pygame.Rect(rect)
    f = t.font(size, family)
    if upper:
        s = s.upper()
    s = _fit(f, s, rect.width)
    rgb = t.color(color)
    halo = t.color(glow) if glow is not None else None
    key = (_theme.generation, size, family, s, rgb, halo)
    img = _text_cache.get(key)
    if img is None:  # rendering glyphs is the slow part; a blit of the kept picture is not
        if len(_text_cache) > 600:
            _text_cache.clear()
        text = f.render(s, t.antialias, rgb)
        if halo is not None:  # the glyphs in the halo's colour, faint, nudged round them: kept with the text
            soft = f.render(s, t.antialias, halo)
            soft.set_alpha(46)
            out = pygame.Surface(text.get_size(), pygame.SRCALPHA)
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
                out.blit(soft, (dx, dy))
            out.blit(text, (0, 0))
            text = out
        img = _text_cache[key] = _fast(text, alpha=True)
    r = img.get_rect()
    r.centery = rect.centery if valign == "center" else r.centery
    if valign == "top":
        r.top = rect.top
    elif valign == "bottom":
        r.bottom = rect.bottom
    if align == "right":
        r.right = rect.right
    elif align == "center":
        r.centerx = rect.centerx
    else:
        r.left = rect.left
    surf.blit(img, r)
    return r


def text_width(s: str, size="md") -> int:
    return _t().font(size).size(s)[0]


def bar(surf, rect, value: float, selected: bool = False, bipolar: bool = False) -> None:
    """`value` is 0..1. A bipolar bar fills from the centre outwards."""
    t = _t()
    rect = pygame.Rect(rect)
    value = min(1.0, max(0.0, value))
    rad = t.radius("sm")
    pygame.draw.rect(surf, t.color("track"), rect, border_radius=rad)
    color = t.color("accent" if selected else "accent_alt")
    if bipolar:
        mid = rect.left + rect.width // 2
        x = rect.left + int(rect.width * value)
        lo, hi = min(mid, x), max(mid, x)
        pygame.draw.rect(surf, color, (lo, rect.top, max(2, hi - lo), rect.height), border_radius=rad)
        pygame.draw.line(surf, t.color("muted"), (mid, rect.top), (mid, rect.bottom - 1))
    else:
        pygame.draw.rect(surf, color, (rect.left, rect.top, max(2, int(rect.width * value)), rect.height),
                         border_radius=rad)


_knob_cache: dict = {}
_KNOB_SS = 3  # knobs are drawn at 3x and scaled down, which smooths the arcs


def _arc(surf, color, cx: float, cy: float, r: float, a0: float, a1: float, width: float) -> None:
    """A round-capped arc, drawn as overlapping discs."""
    n = max(1, int(abs(a1 - a0) * r / max(1.0, width * 0.35)))
    for i in range(n + 1):
        a = a0 + (a1 - a0) * i / n
        pygame.draw.circle(surf, color, (cx + r * math.cos(a), cy + r * math.sin(a)), width / 2)


def _knob_face(t, d: int, step: int, steps: int, selected: bool, bipolar: bool) -> pygame.Surface:
    key = (id(t), d, step, selected, bipolar)
    face = _knob_cache.get(key)
    if face is not None:
        return face
    if len(_knob_cache) > 600:
        _knob_cache.clear()
    k = _KNOB_SS
    big = pygame.Surface((d * k, d * k), pygame.SRCALPHA)
    c = d * k / 2
    width = max(2.0, d / 9) * k
    r = c - width / 2 - k
    start, sweep = math.radians(135), math.radians(270)  # gap at the bottom
    value = step / steps
    _arc(big, t.color("track"), c, c, r, start, start + sweep, width)
    a = start + sweep * value
    a_from = start + sweep * 0.5 if bipolar else start
    _arc(big, t.color("accent" if selected else "accent_alt"), c, c, r, a_from, a, width)
    pygame.draw.line(big, t.color("text" if selected else "muted"),
                     (c + r * 0.30 * math.cos(a), c + r * 0.30 * math.sin(a)),
                     (c + r * 0.80 * math.cos(a), c + r * 0.80 * math.sin(a)), int(width * 0.7))
    face = _fast(pygame.transform.smoothscale(big, (d, d)), alpha=True)
    _knob_cache[key] = face
    return face


def dial(surf, rect, value: float, selected: bool = False, bipolar: bool = False, live=None) -> None:
    """A 270-degree knob face, centred in `rect` at the largest size that fits.
    `live` (0..1, optional) marks where something else has moved the value
    to, such as an LFO: a dot on the ring."""
    t = _t()
    rect = pygame.Rect(rect)
    d = max(12, min(rect.width, rect.height))
    value = min(1.0, max(0.0, value))
    steps = 135  # two degrees per step is finer than the eye resolves at this size
    face = _knob_face(t, d, int(round(value * steps)), steps, selected, bipolar)
    surf.blit(face, (rect.centerx - d // 2, rect.centery - d // 2))
    if live is not None:
        width = max(2.0, d / 9)
        r = d / 2 - width / 2 - 1
        a = math.radians(135) + math.radians(270) * min(1.0, max(0.0, live))
        pygame.draw.circle(surf, t.color("text"), (round(rect.centerx + r * math.cos(a)),
                                                    round(rect.centery + r * math.sin(a))), max(2, round(width * 0.7)))


def meter(surf, rect, level: float, floor_db: float = -48.0) -> None:
    """`level` is linear peak amplitude (1.0 = full scale)."""
    t = _t()
    rect = pygame.Rect(rect)
    pygame.draw.rect(surf, t.color("track"), rect)
    if level <= 0:
        return
    frac = min(1.0, max(0.0, 1.0 - (20.0 * math.log10(level)) / floor_db))
    color = t.color("danger" if level > 0.98 else "accent_alt")
    if rect.height > rect.width:  # vertical
        h = int(rect.height * frac)
        pygame.draw.rect(surf, color, (rect.left, rect.bottom - h, rect.width, h))
    else:
        pygame.draw.rect(surf, color, (rect.left, rect.top, int(rect.width * frac), rect.height))


def dot(surf, center, color="accent", r: int = 4) -> None:
    pygame.draw.circle(surf, _t().color(color), center, r)


def scroll_window(count: int, selected: int, visible: int) -> int:
    """Index of the first visible item, keeping the selection near the middle."""
    return max(0, min(selected - visible // 2, count - visible))


def scrollbar(surf, rect, first: int, visible: int, total: int) -> None:
    if total <= visible:
        return
    t = _t()
    rect = pygame.Rect(rect)
    pygame.draw.rect(surf, t.color("track"), rect)
    h = max(6, int(rect.height * visible / total))
    y = rect.top + int((rect.height - h) * first / max(1, total - visible))
    pygame.draw.rect(surf, t.color("muted"), (rect.left, y, rect.width, h))


def toast_rect(canvas_rect, message: str) -> pygame.Rect:
    """Where `toast` draws, so callers can repaint just that area."""
    t = _t()
    canvas_rect = pygame.Rect(canvas_rect)
    h = t.font("md").get_height() + 2 * t.sp("md")
    w = min(canvas_rect.width - 2 * t.sp("xl"), text_width(message, "md") + 2 * t.sp("lg"))
    r = pygame.Rect(0, 0, w, h)
    r.midbottom = (canvas_rect.centerx, canvas_rect.bottom - t.size("footer") - t.sp("lg"))
    return r


def toast(surf, canvas_rect, message: str) -> None:
    t = _t()
    r = toast_rect(canvas_rect, message)
    pygame.draw.rect(surf, t.color("bg"), r, border_radius=t.radius("lg"))
    pygame.draw.rect(surf, t.color("accent"), r, max(1, t.border), border_radius=t.radius("lg"))
    label(surf, message, r.inflate(-2 * t.sp("md"), 0), "md", "text", "center")


_wave_cache: dict = {}


def pad_sm() -> int:
    """The inset between a waveform's box and its drawing area."""
    return _t().sp("sm")


def waveform(surf, rect, peaks, playhead: float | None = None, title: str = "") -> None:
    """`peaks` is a list of (min, max) pairs, one per pixel column. The wave
    itself is drawn once and kept as a picture, so moving the playhead costs
    one blit and one line instead of hundreds of lines."""
    t = _t()
    rect = pygame.Rect(rect)
    pad = t.sp("sm")
    key = (id(peaks), len(peaks), rect.size, _theme.generation, title)
    pic = _wave_cache.get(key)
    if pic is None:
        if len(_wave_cache) > 8:
            _wave_cache.clear()
        pic = pygame.Surface(rect.size)
        pic.fill(t.color("bg"))
        local = pic.get_rect()
        pygame.draw.rect(pic, t.color("surface"), local, border_radius=t.radius("lg"))
        inner = local.inflate(-2 * pad, -2 * pad)
        mid, half = inner.centery, inner.height / 2
        color = t.color("accent_alt")
        for x, (lo, hi) in enumerate(peaks[: inner.width]):
            px = inner.left + x
            pygame.draw.line(pic, color, (px, mid - hi * half), (px, mid - lo * half))
        if title:
            label(pic, title, (inner.left + pad, inner.top, inner.width - 2 * pad, t.font("xs").get_height()),
                  "xs", "muted")
        pic = _wave_cache[key] = _fast(pic)
    surf.blit(pic, rect.topleft)
    if playhead is not None:
        inner = rect.inflate(-2 * pad, -2 * pad)
        px = inner.left + int(min(1.0, max(0.0, playhead)) * (inner.width - 1))
        pygame.draw.line(surf, t.color("accent"), (px, inner.top), (px, inner.bottom - 1), 2)


def balloon(surf, x: int, y: int, text: str, size="lg") -> pygame.Rect:
    """A speech balloon whose tail points down at (x, y), kept inside the
    surface's clip. Returns the balloon's box."""
    t = _t()
    font = t.font(size)
    w, h = font.size(text)
    box = pygame.Rect(0, 0, w + 14, h + 8)
    box.midbottom = (x, y)
    box.clamp_ip(surf.get_clip())
    pygame.draw.rect(surf, t.color("text"), box, border_radius=8)
    pygame.draw.polygon(surf, t.color("text"), [(x - 6, box.bottom - 1), (x + 6, box.bottom - 1), (x - 10, box.bottom + 9)])
    surf.blit(font.render(text, True, t.color("bg")), (box.x + 7, box.y + 4))
    return box

