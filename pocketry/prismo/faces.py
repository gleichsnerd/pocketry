"""Faces for Prismo's instruments: each drawn as the creature or thing that makes the sound.

    MooView("moo")          the moo's cows: as many as HERD, the main one's
                            mouth opening from "mmm" to "ooo", its head sagging
                            with LOWING, its jaw chewing with CUD, the field
                            widening with PASTURE, and a speech balloon as loud
                            as it is
    GooseView("goose")      a goose in profile: the beak opens as it honks,
                            the neck stretches out with ANGER, the wings
                            lift with FLAP
    FrogsView("frogs")      a pond at night with a frog on each lily pad; a
                            frog's throat swells while it croaks, the moon
                            and fireflies come out with SWAMP
    ChipFace("chip")        a face on a little pixel screen: the eyes follow
                            the arpeggio, the mouth opens with the level, the
                            current WAVE drawn in pixels underneath
    OrganView("organ")      the nine drawbars, pulled out as far as they are
                            set, and the rotary horn spinning at its speed
    StruckView("struck")    a row of bars in the MATERIAL's colour; the bar
                            last struck dips and rings with the sound

Each repaints only while something moves. The drone's screens are in drone_ui.py.
"""
from __future__ import annotations

import math

import pygame

from ..audio.ui.views import use_audio
from ..core import paint
from ..core.ui import Draw, component, use_app, use_theme


def _frame(surf, t, rect, pad="sm"):
    pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
    return pygame.Rect(rect).inflate(-2 * t.dim(pad), -2 * t.dim(pad))


# ---------------------------------------------------------------------------
# moo
# ---------------------------------------------------------------------------
def _cow(surf, t, cx, cy, s, mouth=0.0, sag=0.0, chew=0.0, blink=False, main=True) -> None:
    """One cow's head, facing us, at (cx, cy), `s` pixels to a unit."""
    white, dark = t.color("text"), t.color("bg")
    pink = t.color("accent_alt")
    cy += sag * 0.35 * s                      # a long moo hangs its head
    tilt = sag * 0.12
    # ears and horns
    for side in (-1, 1):
        ex, ey = cx + side * 1.05 * s, cy - 0.55 * s + side * tilt * s
        pygame.draw.ellipse(surf, white, (ex - 0.42 * s, ey - 0.16 * s, 0.84 * s, 0.34 * s))
        pygame.draw.ellipse(surf, pink, (ex - 0.3 * s, ey - 0.08 * s, 0.6 * s, 0.18 * s))
        hx = cx + side * 0.55 * s
        pygame.draw.polygon(surf, t.color("muted"), [(hx, cy - 0.85 * s), (hx + side * 0.18 * s, cy - 0.85 * s),
                                                    (hx + side * 0.3 * s, cy - 1.2 * s)])
    # head, with a patch
    head = pygame.Rect(0, 0, 1.5 * s, 1.75 * s)
    head.center = (cx, cy)
    pygame.draw.ellipse(surf, white, head)
    pygame.draw.ellipse(surf, dark, (cx - 0.7 * s, cy - 0.82 * s, 0.65 * s, 0.55 * s))
    # eyes: they shut while it blinks, and droop as it sags
    for side in (-1, 1):
        ex, ey = cx + side * 0.36 * s, cy - 0.2 * s + side * tilt * s
        if blink:
            pygame.draw.line(surf, dark, (ex - 0.1 * s, ey), (ex + 0.1 * s, ey), max(1, int(s * 0.05)))
        else:
            pygame.draw.circle(surf, dark, (int(ex), int(ey)), max(2, int(0.1 * s)))
            pygame.draw.circle(surf, white, (int(ex + 0.03 * s), int(ey - 0.03 * s)), max(1, int(0.03 * s)))
        # brows: worried in the middle of a long moo
        pygame.draw.line(surf, dark, (ex - 0.13 * s, ey - 0.2 * s - side * sag * 0.06 * s),
                         (ex + 0.13 * s, ey - 0.2 * s + side * sag * 0.06 * s), max(1, int(s * 0.04)))
    # muzzle, chewing sideways
    mx = cx + chew * 0.08 * s
    muzzle = pygame.Rect(0, 0, 1.25 * s, 0.75 * s + mouth * 0.12 * s)
    muzzle.center = (mx, cy + 0.6 * s)
    pygame.draw.ellipse(surf, pink, muzzle)
    for side in (-1, 1):
        pygame.draw.ellipse(surf, dark, (mx + side * 0.3 * s - 0.08 * s, cy + 0.42 * s, 0.16 * s, 0.11 * s))
    # the mouth: a line when shut, an "o" when open
    if mouth < 0.15:
        pygame.draw.line(surf, dark, (mx - 0.22 * s, cy + 0.78 * s), (mx + 0.22 * s, cy + 0.78 * s),
                         max(1, int(s * 0.04)))
    else:
        h = min(1.0, mouth) * 0.32 * s + max(0.0, mouth - 1.0) * 0.1 * s
        w = (0.22 - 0.06 * min(1.0, mouth) + 0.12 * max(0.0, mouth - 1.0)) * s
        pygame.draw.ellipse(surf, dark, (mx - w, cy + 0.78 * s - h / 2, 2 * w, max(2, h)))


@component
def MooView(slot_key: str, height: int = 170):
    """The moo engine's herd (see the module's doc)."""
    audio, t, app = use_audio(), use_theme(), use_app()
    p = audio.params
    idx = audio.engine.slot(slot_key).index

    def state():
        r = [audio.engine.readout(idx, i) for i in range(5)]
        moving = r[4] > 0 or r[2] > 0.01
        blink = (app.frame_no // 6) % 23 == 0
        return (round(r[0], 2), round(r[1], 2), round(r[2], 2), round(r[3], 2), int(r[4]),
                int(p[f"{slot_key}.herd"].value), round(p[f"{slot_key}.pasture"].value, 2),
                round(p[f"{slot_key}.lowing"].value, 2), blink, app.frame_no if moving else 0)

    def painter(surf, rect, states) -> None:
        mouth, sag, loud, chew, keys, herd, pasture, lowing, blink, _ = state()
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))
        # the field: the wider the pasture, the lower and further the horizon
        horizon = inner.top + int(inner.height * (0.62 - 0.22 * pasture))
        pygame.draw.line(surf, t.color("track"), (inner.left, horizon), (inner.right, horizon), 2)
        for k in range(int(4 + 14 * pasture)):
            gx = inner.left + (k * 53 + 17) % max(1, inner.width)
            gy = horizon + 6 + (k * 29) % max(1, inner.bottom - horizon - 8)
            pygame.draw.line(surf, t.color("track"), (gx, gy), (gx - 3, gy - 6), 1)
            pygame.draw.line(surf, t.color("track"), (gx, gy), (gx + 3, gy - 6), 1)
        s = inner.height * 0.36
        cx, cy = inner.centerx, inner.top + inner.height * 0.52
        # the rest of the herd, behind and smaller, further away in a bigger field
        others = [(-1.55, 0.75), (1.55, 0.75), (0.0, 0.6)][:max(0, herd - 1)]
        for k, (dx, scale) in enumerate(others):
            far = scale * (1.0 - 0.25 * pasture)
            _cow(surf, t, cx + dx * s * (1.0 + 0.3 * pasture), cy - s * (0.25 + 0.2 * pasture) * (1 if dx else 1.4),
                 s * far, mouth * (0.8 if k % 2 else 1.0), sag, -chew, blink and k == 1, False)
        _cow(surf, t, cx, cy, s, mouth, sag / max(0.01, lowing) if lowing > 0 else 0.0, chew, blink)
        if loud > 0.08 and mouth > 0.2:
            word = "M" + "O" * (2 + int(4 * min(1.0, loud * 2)))
            paint.balloon(surf, int(cx + s * 0.9), int(cy - s * 0.9), word + ("!" if keys > 1 else ""))
        paint.label(surf, f"HERD {herd}", (inner.left + 4, inner.bottom - 14, 80, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)


# ---------------------------------------------------------------------------
# goose
# ---------------------------------------------------------------------------
def _goose(surf, t, x, y, s, beak=0.0, anger=0.0, wings=0.0) -> None:
    """A goose facing right, feet at (x, y), `s` pixels to a unit."""
    body_c, dark, orange = t.color("text"), t.color("bg"), t.color("accent_alt")
    # feet and legs
    for dx in (-0.25, 0.15):
        pygame.draw.line(surf, orange, (x + dx * s, y - 0.6 * s), (x + dx * s, y), max(2, int(s * 0.06)))
        pygame.draw.polygon(surf, orange, [(x + dx * s, y), (x + (dx + 0.25) * s, y), (x + dx * s, y - 0.1 * s)])
    # body
    body = pygame.Rect(0, 0, 1.9 * s, 1.0 * s)
    body.midbottom = (x - 0.1 * s, y - 0.5 * s)
    pygame.draw.ellipse(surf, body_c, body)
    pygame.draw.polygon(surf, body_c, [(body.left + 0.1 * s, body.centery), (body.left - 0.35 * s, body.top + 0.05 * s),
                                       (body.left + 0.3 * s, body.top + 0.2 * s)])          # the tail
    # the wing: folded, or lifted as it flaps
    lift = wings * 0.9
    wing = [(body.centerx - 0.6 * s, body.centery - 0.05 * s), (body.centerx + 0.35 * s, body.centery - 0.1 * s),
            (body.centerx - 0.1 * s, body.centery - (0.25 + lift) * s), (body.centerx - 0.75 * s, body.centery - (0.15 + 0.7 * lift) * s)]
    pygame.draw.polygon(surf, t.color("muted"), wing)
    # the neck: upright when calm, stretched forward and low when angry
    base = (body.right - 0.35 * s, body.top + 0.25 * s)
    head = (base[0] + (0.25 + 0.75 * anger) * s, base[1] - (1.25 - 0.6 * anger) * s)
    mid = ((base[0] + head[0]) / 2 + 0.1 * s * (1 - anger), (base[1] + head[1]) / 2)
    for a, b in ((base, mid), (mid, head)):
        pygame.draw.line(surf, body_c, a, b, max(3, int(s * 0.32)))
    pygame.draw.circle(surf, dark if anger > 0.6 else body_c, (int(head[0]), int(head[1])), max(3, int(0.22 * s)))
    pygame.draw.circle(surf, body_c, (int(head[0]), int(head[1])), max(2, int(0.2 * s)))
    # the eye, with a brow that slants as it gets cross
    ex, ey = head[0] + 0.05 * s, head[1] - 0.05 * s
    pygame.draw.circle(surf, dark, (int(ex), int(ey)), max(1, int(0.05 * s)))
    pygame.draw.line(surf, dark, (ex - 0.1 * s, ey - 0.08 * s - 0.08 * anger * s), (ex + 0.1 * s, ey - 0.1 * s + 0.06 * anger * s),
                     max(1, int(s * 0.04)))
    # the beak: two halves that part as it honks
    open_ = beak * 0.22 * s
    bx, by = head[0] + 0.15 * s, head[1] + 0.02 * s
    pygame.draw.polygon(surf, orange, [(bx, by - 0.08 * s), (bx + 0.42 * s, by - open_ * 0.6), (bx, by)])
    pygame.draw.polygon(surf, orange, [(bx, by + 0.01 * s), (bx + 0.36 * s, by + open_), (bx, by + 0.08 * s)])


@component
def GooseView(slot_key: str, height: int = 170):
    """The goose engine (see the module's doc)."""
    audio, t = use_audio(), use_theme()
    p, idx = audio.params, audio.engine.slot(slot_key).index

    def state():
        loud, anger, wings = [audio.engine.readout(idx, i) for i in range(3)]
        return round(loud, 2), round(max(anger, p[f"{slot_key}.anger"].value * 0.3), 2), round(wings, 2)

    def painter(surf, rect, states) -> None:
        loud, anger, wings = state()
        inner = _frame(surf, t, rect)
        ground = inner.bottom - 14
        pygame.draw.line(surf, t.color("track"), (inner.left, ground), (inner.right, ground), 2)
        s = inner.height * 0.3
        x = inner.left + inner.width * 0.42
        _goose(surf, t, x, ground, s, min(1.0, loud * 1.5), anger, wings)
        if loud > 0.1:
            word = "HONK" + "!" * (1 + int(anger * 3))
            paint.balloon(surf, int(x + 1.6 * s), int(ground - 2.2 * s), word, "lg" if anger < 0.5 else "xl")
        paint.label(surf, f"ANGER {int(p[f'{slot_key}.anger'].value * 100)}%", (inner.left + 4, inner.top + 2, 120, 12),
                    "xs", "muted")

    return Draw(painter, watch=state, height=height)


# ---------------------------------------------------------------------------
# frogs
# ---------------------------------------------------------------------------
def _frog(surf, t, cx, cy, s, throat=0.0, blink=False) -> None:
    green, dark, light = t.color("accent_alt"), t.color("bg"), t.color("text")
    pygame.draw.ellipse(surf, green, (cx - 0.7 * s, cy - 0.45 * s, 1.4 * s, 0.9 * s))          # body
    for side in (-1, 1):                                                                         # back legs
        pygame.draw.ellipse(surf, green, (cx + side * 0.55 * s - 0.3 * s, cy - 0.05 * s, 0.6 * s, 0.35 * s))
    # the throat sac, swelling as it croaks
    if throat > 0.05:
        r = (0.18 + 0.32 * throat) * s
        pygame.draw.ellipse(surf, t.color("accent"), (cx - r, cy - 0.05 * s, 2 * r, r * 1.3))
    for side in (-1, 1):                                                                         # eyes on top
        ex, ey = cx + side * 0.32 * s, cy - 0.45 * s
        pygame.draw.circle(surf, green, (int(ex), int(ey)), max(2, int(0.2 * s)))
        if blink:
            pygame.draw.line(surf, dark, (ex - 0.12 * s, ey), (ex + 0.12 * s, ey), max(1, int(s * 0.05)))
        else:
            pygame.draw.circle(surf, light, (int(ex), int(ey)), max(2, int(0.13 * s)))
            pygame.draw.circle(surf, dark, (int(ex), int(ey)), max(1, int(0.07 * s)))
    pygame.draw.arc(surf, dark, (cx - 0.35 * s, cy - 0.4 * s, 0.7 * s, 0.45 * s), math.pi + 0.3, 2 * math.pi - 0.3,
                    max(1, int(s * 0.04)))                                                       # a wide mouth


@component
def FrogsView(slot_key: str, height: int = 170, frogs: int = 6):
    """The frogs engine (see the module's doc): `frogs` pads are drawn, the
    first voices' frogs sitting on them."""
    audio, t, app = use_audio(), use_theme(), use_app()
    p, idx = audio.params, audio.engine.slot(slot_key).index

    def state():
        throats = tuple(round(audio.engine.readout(idx, 2 + k), 2) for k in range(frogs))
        swamp = round(p[f"{slot_key}.swamp"].value, 2)
        flies = app.frame_no // 4 if swamp > 0.05 and any(throats) else 0
        return throats, swamp, any(throats) and (app.frame_no // 6) % 31 == 0, flies

    def painter(surf, rect, states) -> None:
        throats, swamp, blink, flies = state()
        inner = _frame(surf, t, rect)
        water = inner.top + int(inner.height * 0.35)
        pygame.draw.rect(surf, t.color("bg"), (inner.left, water, inner.width, inner.bottom - water), border_radius=6)
        if swamp > 0.05:                                                       # the night comes out
            pygame.draw.circle(surf, t.color("text"), (inner.right - 30, inner.top + 22), int(8 + 6 * swamp))
            pygame.draw.circle(surf, t.color("surface"), (inner.right - 25, inner.top + 19), int(7 + 6 * swamp))
            for k in range(int(2 + 6 * swamp)):
                fx = inner.left + (k * 71 + flies * (3 + k)) % max(1, inner.width)
                fy = inner.top + 8 + (k * 37 + int(6 * math.sin(flies * 0.3 + k))) % max(1, water - inner.top)
                pygame.draw.circle(surf, t.color("accent"), (fx, fy), 2)
        cols = max(1, (frogs + 1) // 2)
        s = min(inner.width / (cols * 2.4), inner.height * 0.2)
        for k in range(frogs):
            row, col = divmod(k, cols)
            cx = inner.left + (col + 0.5 + 0.35 * row) * inner.width / (cols + 0.35)
            cy = water + (0.35 + 0.4 * row) * (inner.bottom - water)
            pygame.draw.ellipse(surf, t.color("track"), (cx - 1.0 * s, cy - 0.1 * s, 2.0 * s, 0.7 * s))   # the pad
            _frog(surf, t, cx, cy, s, throats[k], blink and k % 2 == 0)

    return Draw(painter, watch=state, height=height)


# ---------------------------------------------------------------------------
# chip
# ---------------------------------------------------------------------------
_WAVE_PIX = {0: "1100000011000000", 1: "1111000011110000", 2: "1111111100000000", 3: "0123432101234321",
             4: "3140231402413023", 5: "1302130213021302"}   # a tiny picture of each WAVE, eight rows high


@component
def ChipFace(slot_key: str, height: int = 150):
    """The chip engine (see the module's doc)."""
    audio, t = use_audio(), use_theme()
    p, idx = audio.params, audio.engine.slot(slot_key).index

    def state():
        step, level = [audio.engine.readout(idx, i) for i in range(2)]
        return int(step), round(min(1.0, level * 3), 1), int(p[f"{slot_key}.wave"].value), round(p[f"{slot_key}.crunch"].value, 1)

    def painter(surf, rect, states) -> None:
        step, level, wave, crunch = state()
        inner = _frame(surf, t, rect)
        cells_x, cells_y = 16, 12
        px = max(2, min(inner.width // cells_x, inner.height // cells_y) - int(crunch * 2))
        gx = inner.centerx - cells_x * px // 2
        gy = inner.centery - cells_y * px // 2
        on, off = t.color("accent"), t.color("track")

        def cell(cx, cy, lit=True):
            pygame.draw.rect(surf, on if lit else off, (gx + cx * px, gy + cy * px, px - 1, px - 1))

        for cx in range(cells_x):                   # the screen's dark pixels
            for cy in range(cells_y):
                cell(cx, cy, False)
        look = (-1, 0, 1, 0)[step % 4] if level > 0 else 0
        for ex in (4, 10):                           # eyes, glancing with the arpeggio
            for dx in (0, 1):
                for dy in (0, 1):
                    cell(ex + dx + look, 2 + dy)
        mouth = int(round(level * 3))                # a mouth as tall as it is loud
        for mx in range(5, 11):
            cell(mx, 6 + mouth)
        for my in range(mouth):
            cell(5, 6 + my)
            cell(10, 6 + my)
        pic = _WAVE_PIX.get(wave, _WAVE_PIX[0])      # the wave, in the bottom rows
        for k, ch in enumerate(pic):
            h = int(ch)
            cell(k, cells_y - 1 - h if h < 4 else cells_y - 1)
        names = p[f"{slot_key}.wave"].spec.choices or ()
        paint.label(surf, names[wave] if wave < len(names) else "", (inner.left, inner.top, 80, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)


# ---------------------------------------------------------------------------
# organ
# ---------------------------------------------------------------------------
_BAR_FEET = ("16'", "5'", "8'", "4'", "3'", "2'", "1.6", "1.3", "1'")   # footage, rounded to fit


@component
def OrganView(slot_key: str, height: int = 170):
    """The organ engine (see the module's doc)."""
    audio, t = use_audio(), use_theme()
    p, idx = audio.params, audio.engine.slot(slot_key).index

    def state():
        horn, loud = [audio.engine.readout(idx, i) for i in range(2)]
        rotary = int(p[f"{slot_key}.rotary"].value)
        bars = tuple(int(p[f"{slot_key}.bar{k}"].value) for k in range(1, 10))
        return bars, rotary, round(horn, 2) if rotary else 0.0, round(min(1.0, loud * 3), 1)

    def painter(surf, rect, states) -> None:
        bars, rotary, horn, loud = state()
        inner = _frame(surf, t, rect)
        board = pygame.Rect(inner.left, inner.top, int(inner.width * 0.66), inner.height)
        w = board.width / 9
        shade = ("text", "muted", "text", "text", "accent", "text", "accent", "accent", "text")  # brown, black, white
        for k, v in enumerate(bars):
            x = int(board.left + k * w + w * 0.2)
            out = int((board.height - 30) * v / 8)
            pygame.draw.rect(surf, t.color("track"), (x, board.top, int(w * 0.6), board.height - 16), border_radius=3)
            pygame.draw.rect(surf, t.color(shade[k]), (x, board.top, int(w * 0.6), 10 + out), border_radius=3)
            for notch in range(1, v + 1):
                y = board.top + 10 + int((board.height - 30) * notch / 8)
                pygame.draw.line(surf, t.color("bg"), (x + 2, y - 2), (x + int(w * 0.6) - 3, y - 2), 1)
            paint.label(surf, _BAR_FEET[k], (int(board.left + k * w), board.bottom - 13, int(w), 12), "xs", "muted",
                        align="center")
        # the rotary cabinet: a horn turning round, seen from above
        cab = pygame.Rect(0, 0, int(inner.width * 0.28), int(inner.width * 0.28))
        cab.center = (int(inner.right - inner.width * 0.16), inner.centery)
        pygame.draw.ellipse(surf, t.color("track"), cab, 2)
        a = horn * 2 * math.pi
        r = cab.width * 0.45
        for side in (1, -1):
            tip = (cab.centerx + side * r * math.cos(a), cab.centery + side * r * math.sin(a))
            pygame.draw.line(surf, t.color("accent" if side > 0 else "muted"), cab.center, tip, 4 if side > 0 else 2)
            if side > 0:
                pygame.draw.circle(surf, t.color("accent"), (int(tip[0]), int(tip[1])), 3 + int(loud * 4))
        paint.label(surf, ("STILL", "SLOW", "FAST")[max(0, min(2, rotary))], (cab.left, cab.bottom + 2, cab.width, 12),
                    "xs", "muted", align="center")

    return Draw(painter, watch=state, height=height)


# ---------------------------------------------------------------------------
# struck
# ---------------------------------------------------------------------------
@component
def StruckView(slot_key: str, height: int = 150, low: int = 48, high: int = 72):
    """The struck engine (see the module's doc): one bar for each white key
    from `low` to `high`."""
    audio, t = use_audio(), use_theme()
    p, idx = audio.params, audio.engine.slot(slot_key).index
    keys = [n for n in range(low, high + 1) if n % 12 in (0, 2, 4, 5, 7, 9, 11)]

    def state():
        note, loud = [audio.engine.readout(idx, i) for i in range(2)]
        return int(note), round(loud, 2), round(p[f"{slot_key}.material"].value, 1), round(p[f"{slot_key}.position"].value, 1)

    def painter(surf, rect, states) -> None:
        note, loud, material, position = state()
        inner = _frame(surf, t, rect)
        colour = t.color("accent_alt" if material < 0.34 else "muted" if material < 0.67 else "accent")
        w = inner.width / len(keys)
        for k, n in enumerate(keys):
            h = inner.height * (0.95 - 0.5 * k / max(1, len(keys) - 1))      # low bars are long
            hit = n == note and loud > 0.02
            dip = 3 * loud if hit else 0
            bar = pygame.Rect(int(inner.left + k * w + 2), int(inner.centery - h / 2 + dip), max(2, int(w - 4)), int(h))
            pygame.draw.rect(surf, t.color("text") if hit else colour, bar, border_radius=3)
            for y in (bar.top + bar.height * 0.22, bar.bottom - bar.height * 0.22):  # where the cord holds it
                pygame.draw.circle(surf, t.color("bg"), (bar.centerx, int(y)), 2)
            if hit:                                                          # the mallet's mark, and rings
                my = bar.top + bar.height * (0.5 - 0.45 * position)
                pygame.draw.circle(surf, t.color("danger"), (bar.centerx, int(my)), 4)
                for r in range(1, 1 + int(loud * 4)):
                    pygame.draw.circle(surf, t.color("accent"), (bar.centerx, int(my)), 6 + 6 * r, 1)

    return Draw(painter, watch=state, height=height)
