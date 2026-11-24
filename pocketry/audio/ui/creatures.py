"""More views with a face, one for each of the newer engines.

    GooseView("goose")      a goose in profile: the beak opens as it honks,
                            the neck stretches out with ANGER, the wings
                            lift with FLAP
    FrogsView("frogs")      a pond at night with a frog on each lily pad; a
                            frog's throat swells while it croaks, the moon
                            and fireflies come out with SWAMP
    ChipFace("chip")        a face on a little pixel screen: the eyes follow
                            the arpeggio, the mouth opens with the level, the
                            current WAVE drawn in pixels underneath
    CritterView("critter")  the CHIMERA creature now on SPECIES (a seal, an
                            elephant, an alligator or a songbird), its mouth
                            opening with the call, the call's name in a
                            balloon
    OrganView("organ")      the nine drawbars, pulled out as far as they are
                            set, and the rotary horn spinning at its speed
    StruckView("struck")    a row of bars in the MATERIAL's colour; the bar
                            last struck dips and rings with the sound
    WaveDrawEditor("wd")    draw the wavedraw engine's four waves with the
                            d-pad (see its doc)

Each repaints only while something moves. Built from public pieces only.
"""
from __future__ import annotations

import math
from pathlib import Path

import pygame

from ...core import paint
from ...core.ui import Column, Draw, component, use_app, use_ref, use_theme, use_watch
from ..host import speech
from ..host.drawings import POINTS, SHAPES, WAVES
from .views import use_audio


def _frame(surf, t, rect, pad="sm"):
    pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
    return pygame.Rect(rect).inflate(-2 * t.dim(pad), -2 * t.dim(pad))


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
# CHIMERA's creatures
# ---------------------------------------------------------------------------
def _creature(surf, t, species, cx, cy, s, mouth) -> None:
    """Our own simple drawings of the four creatures, facing right."""
    body, dark, accent = t.color("text"), t.color("bg"), t.color("accent")
    if species == 0:     # a seal, sitting up, nose to the sky
        pygame.draw.ellipse(surf, t.color("muted"), (cx - 1.0 * s, cy - 0.3 * s, 1.7 * s, 0.9 * s))
        pygame.draw.ellipse(surf, t.color("muted"), (cx - 0.1 * s, cy - 1.2 * s, 0.7 * s, 1.2 * s))
        pygame.draw.circle(surf, dark, (int(cx + 0.35 * s), int(cy - 0.95 * s)), max(1, int(0.06 * s)))
        pygame.draw.polygon(surf, t.color("muted"), [(cx + 0.45 * s, cy - 0.8 * s), (cx + 0.85 * s, cy - (0.85 + 0.15 * mouth) * s),
                                                     (cx + 0.55 * s, cy - 0.65 * s)])
        if mouth > 0.1:
            pygame.draw.line(surf, dark, (cx + 0.5 * s, cy - 0.75 * s), (cx + 0.8 * s, cy - 0.75 * s + 0.12 * mouth * s), 2)
        pygame.draw.ellipse(surf, t.color("muted"), (cx - 1.25 * s, cy + 0.25 * s, 0.6 * s, 0.25 * s))     # the tail flipper
    elif species == 1:   # an elephant, trunk raised to trumpet
        pygame.draw.ellipse(surf, t.color("muted"), (cx - 1.1 * s, cy - 0.7 * s, 1.6 * s, 1.1 * s))
        for lx in (-0.9, -0.5, 0.0, 0.25):
            pygame.draw.rect(surf, t.color("muted"), (cx + lx * s, cy + 0.2 * s, 0.25 * s, 0.45 * s))
        pygame.draw.circle(surf, t.color("muted"), (int(cx + 0.55 * s), int(cy - 0.55 * s)), int(0.45 * s))
        pygame.draw.ellipse(surf, t.color("track"), (cx + 0.15 * s, cy - 0.85 * s, 0.4 * s, 0.6 * s))     # the ear
        pts = [(cx + 0.85 * s, cy - 0.45 * s)]
        for k in range(1, 7):                                        # the trunk curls up as it calls
            a = k / 6 * (0.3 + 1.6 * mouth)
            pts.append((pts[-1][0] + 0.13 * s * math.cos(-a), pts[-1][1] + 0.13 * s * math.sin(-a) + (0.12 * s if mouth < 0.1 else 0)))
        pygame.draw.lines(surf, t.color("muted"), False, pts, max(3, int(0.14 * s)))
        pygame.draw.circle(surf, dark, (int(cx + 0.7 * s), int(cy - 0.7 * s)), max(1, int(0.05 * s)))
        pygame.draw.line(surf, body, (cx + 0.75 * s, cy - 0.3 * s), (cx + 1.0 * s, cy - 0.25 * s), 3)       # a tusk
    elif species == 2:   # an alligator, low along the ground, jaws parting
        pygame.draw.ellipse(surf, accent, (cx - 1.3 * s, cy - 0.2 * s, 1.8 * s, 0.45 * s))
        pygame.draw.polygon(surf, accent, [(cx - 1.2 * s, cy), (cx - 2.0 * s, cy + 0.1 * s), (cx - 1.2 * s, cy + 0.15 * s)])
        gape = 0.5 * mouth
        top = [(cx + 0.4 * s, cy - 0.15 * s), (cx + 1.3 * s, cy - (0.05 + gape) * s), (cx + 1.3 * s, cy + 0.02 * s - gape * s),
               (cx + 0.4 * s, cy + 0.05 * s)]
        pygame.draw.polygon(surf, accent, top)
        pygame.draw.polygon(surf, accent, [(cx + 0.4 * s, cy + 0.05 * s), (cx + 1.25 * s, cy + 0.1 * s), (cx + 1.2 * s, cy + 0.2 * s),
                                           (cx + 0.4 * s, cy + 0.2 * s)])
        for k in range(5):                                           # teeth, seen when it opens
            if gape > 0.05:
                tx = cx + (0.55 + 0.15 * k) * s
                pygame.draw.polygon(surf, body, [(tx, cy + 0.08 * s), (tx + 0.05 * s, cy + 0.0 * s), (tx + 0.1 * s, cy + 0.08 * s)])
        pygame.draw.circle(surf, body, (int(cx + 0.55 * s), int(cy - 0.22 * s - gape * 0.3 * s)), max(2, int(0.08 * s)))
        for lx in (-0.9, -0.2):
            pygame.draw.rect(surf, accent, (cx + lx * s, cy + 0.15 * s, 0.18 * s, 0.25 * s))
    else:                # a songbird on a twig, beak open as it sings
        pygame.draw.line(surf, t.color("track"), (cx - 1.2 * s, cy + 0.45 * s), (cx + 1.2 * s, cy + 0.35 * s), 3)
        pygame.draw.ellipse(surf, t.color("accent_alt"), (cx - 0.5 * s, cy - 0.35 * s, 0.9 * s, 0.7 * s))
        pygame.draw.circle(surf, t.color("accent_alt"), (int(cx + 0.35 * s), int(cy - 0.4 * s)), int(0.28 * s))
        pygame.draw.polygon(surf, t.color("accent_alt"), [(cx - 0.45 * s, cy), (cx - 1.0 * s, cy - 0.25 * s), (cx - 0.9 * s, cy + 0.1 * s)])
        bx, by = cx + 0.6 * s, cy - 0.42 * s
        pygame.draw.polygon(surf, body, [(bx, by - 0.06 * s), (bx + 0.3 * s, by - 0.05 * s - 0.15 * mouth * s), (bx, by)])
        pygame.draw.polygon(surf, body, [(bx, by + 0.01 * s), (bx + 0.25 * s, by + 0.04 * s + 0.15 * mouth * s), (bx, by + 0.06 * s)])
        pygame.draw.circle(surf, dark, (int(cx + 0.42 * s), int(cy - 0.48 * s)), max(1, int(0.05 * s)))
        for dx in (-0.1, 0.12):
            pygame.draw.line(surf, body, (cx + dx * s, cy + 0.3 * s), (cx + dx * s, cy + 0.42 * s), 2)
        if mouth > 0.1:                                              # notes in the air
            for k in range(1 + int(mouth * 3)):
                nx, ny = bx + (0.5 + 0.35 * k) * s, by - (0.2 + 0.25 * k) * s
                pygame.draw.circle(surf, body, (int(nx), int(ny)), max(2, int(0.07 * s)))
                pygame.draw.line(surf, body, (nx + 0.06 * s, ny), (nx + 0.06 * s, ny - 0.25 * s), 2)


@component
def CritterView(slot_key: str, height: int = 170):
    """CHIMERA's creatures (see the module's doc)."""
    audio, t = use_audio(), use_theme()
    idx = audio.engine.slot(slot_key).index

    def state():
        species, loud, call, _n = [audio.engine.readout(idx, i) for i in range(4)]
        return int(species), round(min(1.0, loud * 1.5), 2), int(call)

    def painter(surf, rect, states) -> None:
        species, loud, call = state()
        inner = _frame(surf, t, rect)
        ground = inner.bottom - 12
        pygame.draw.line(surf, t.color("track"), (inner.left, ground), (inner.right, ground), 2)
        s = inner.height * 0.34
        cx, cy = inner.left + inner.width * 0.42, ground - 0.55 * s
        _creature(surf, t, species, cx, cy, s, loud)
        name = speech.CRITTERS[species] if 0 <= species < len(speech.CRITTERS) else ""
        paint.label(surf, name.upper(), (inner.left + 4, inner.top + 2, 120, 12), "xs", "muted")
        said = speech.call_name(species, call) if speech.available() else ""
        if loud > 0.08 and said:
            paint.balloon(surf, int(cx + 1.3 * s), int(cy - 1.0 * s), said.upper(), "md")

    if not speech.available():
        return Draw(lambda surf, rect, s: paint.label(surf, "CHIMERA is not built", rect, "md", "muted", align="center"),
                    height=height)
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


# ---------------------------------------------------------------------------
# drawing the wavedraw engine's waves
# ---------------------------------------------------------------------------
@component
def WaveDrawEditor(slot_key: str, height: int = 180, columns: int = 32):
    """Draw the four waves of a wavedraw slot with the d-pad.

        LEFT / RIGHT   move along the wave (one of `columns` columns)
        UP / DOWN      raise or lower the column under the cursor
        A held         and LEFT / RIGHT: draw, carrying the height along
        X              start this wave over from the next shape (SHAPES)
        Y              the next of the four waves (MORPH plays between them)

    The drawing goes to the engine as you go, and is saved."""
    audio, t = use_audio(), use_theme()
    drawings = audio.drawings(slot_key)
    version = use_watch(lambda: drawings.version)
    cur = use_ref(lambda: {"x": 0, "wave": 0, "a": False, "shape": 0})
    span = POINTS // columns

    def column_value(wave, x):
        w = drawings.waves[wave]
        return sum(w[x * span:(x + 1) * span]) / span

    def state():
        c = cur.current
        return version, c["x"], c["wave"], c["a"], round(audio.engine.readout(audio.engine.slot(slot_key).index, 0), 2)

    def painter(surf, rect, states) -> None:
        _v, x, wave, drawing, morph = state()
        inner = _frame(surf, t, rect)
        thumbs = pygame.Rect(inner.left, inner.top, inner.width, 30)
        big = pygame.Rect(inner.left, thumbs.bottom + 6, inner.width, inner.bottom - thumbs.bottom - 6)
        # the four, small, with the one being drawn and where MORPH is now
        tw = thumbs.width / WAVES
        for k in range(WAVES):
            box = pygame.Rect(int(thumbs.left + k * tw + 2), thumbs.top, int(tw - 4), thumbs.height)
            pygame.draw.rect(surf, t.color("accent" if k == wave else "track"), box, 1 if k != wave else 2, border_radius=4)
            vals = drawings.waves[k][::4] + [drawings.waves[k][0]]
            pts = [(box.left + 2 + i * (box.width - 4) / (len(vals) - 1), box.centery - v * (box.height / 2 - 3))
                   for i, v in enumerate(vals)]
            pygame.draw.lines(surf, t.color("text"), False, pts, 1)
        mx = thumbs.left + (min(morph, WAVES - 1) + 0.5) * tw
        pygame.draw.polygon(surf, t.color("accent_alt"), [(mx - 5, thumbs.bottom + 5), (mx + 5, thumbs.bottom + 5), (mx, thumbs.bottom)])
        # the one being drawn, large, as columns
        pygame.draw.line(surf, t.color("track"), (big.left, big.centery), (big.right, big.centery), 1)
        cw = big.width / columns
        for c in range(columns):
            v = column_value(wave, c)
            top = big.centery - v * (big.height / 2 - 4)
            col = pygame.Rect(int(big.left + c * cw + 1), int(min(top, big.centery)), max(1, int(cw - 2)),
                              max(1, int(abs(top - big.centery))))
            pygame.draw.rect(surf, t.color("accent" if c == x else "muted"), col)
        w = drawings.waves[wave]
        line = [(big.left + i * big.width / (POINTS - 1), big.centery - v * (big.height / 2 - 4)) for i, v in enumerate(w)]
        pygame.draw.lines(surf, t.color("text"), False, line, 2)
        cx = int(big.left + (x + 0.5) * cw)
        pygame.draw.line(surf, t.color("danger" if drawing else "accent_alt"), (cx, big.top), (cx, big.bottom), 1)
        paint.label(surf, f"WAVE {wave + 1}" + ("  DRAWING" if drawing else ""), (big.left + 4, big.top, 160, 12), "xs", "muted")

    def on_button(ev) -> bool:
        c = cur.current
        b = ev.button
        if b == "A":
            c["a"] = ev.kind != "release"
            return True
        if ev.kind not in ("press", "repeat"):
            return False
        if b in ("LEFT", "RIGHT"):
            carry = column_value(c["wave"], c["x"])
            c["x"] = (c["x"] + (1 if b == "RIGHT" else -1)) % columns
            if c["a"]:
                drawings.paint(c["wave"], c["x"] * span, span, carry)
            return True
        if b in ("UP", "DOWN"):
            v = column_value(c["wave"], c["x"]) + (0.125 if b == "UP" else -0.125)
            drawings.paint(c["wave"], c["x"] * span, span, round(v * 8) / 8)
            return True
        if b == "X" and ev.kind == "press":
            c["shape"] = (c["shape"] + 1) % len(SHAPES)
            drawings.shape(c["wave"], SHAPES[c["shape"]])
            return True
        if b == "Y" and ev.kind == "press":
            c["wave"] = (c["wave"] + 1) % WAVES
            return True
        return False

    return Column(Draw(painter, watch=state, height=height), focusable=True, focus_id=f"wavedraw:{slot_key}",
                  on_button=on_button)


# ---------------------------------------------------------------------------
# wavetable
# ---------------------------------------------------------------------------
@component
def WavetableView(slot_key: str, height: int = 170):
    """A wavetable slot's frames, stacked back to front, the one POSITION is
    on drawn bright; it lights up as notes play."""
    audio, t = use_audio(), use_theme()
    idx = audio.engine.slot(slot_key).index
    eng = audio.engine

    def state():
        return (round(eng.readout(idx, 0), 3), int(eng.readout(idx, 2)), round(eng.readout(idx, 1), 1),
                audio.wavetables.get(slot_key, ""))

    def painter(surf, rect, states) -> None:
        pos, frames, loud, _path = state()
        inner = _frame(surf, t, rect)
        frames = max(1, frames)
        shown = sorted({int(round(k * (frames - 1) / 11)) for k in range(12)}) if frames > 12 else list(range(frames))
        depth = inner.height * 0.45
        for f in reversed(shown):                               # far frames first
            u = 1 - (shown.index(f) / max(1, len(shown) - 1))
            ox, oy = u * inner.width * 0.18, -u * depth
            amp = inner.height * 0.22
            base = inner.top + inner.height * 0.62
            pts = [(inner.left + 8 + ox + i * (inner.width * 0.78) / 63, base + oy - eng.readout(idx, 100 + f * 64 + i) * amp)
                   for i in range(64)]
            pygame.draw.lines(surf, t.color("track"), False, pts, 1)
        f = int(round(pos * (frames - 1)))
        u = 1 - (min(range(len(shown)), key=lambda j: abs(shown[j] - f)) / max(1, len(shown) - 1)) if shown else 0
        ox, oy = u * inner.width * 0.18, -u * depth
        base = inner.top + inner.height * 0.62
        pts = [(inner.left + 8 + ox + i * (inner.width * 0.78) / 63,
                base + oy - eng.readout(idx, 100 + f * 64 + i) * inner.height * 0.22) for i in range(64)]
        pygame.draw.lines(surf, t.color("accent" if loud > 0.05 else "text"), False, pts, 3)
        name = Path(audio.wavetables.get(slot_key, "")).stem if audio.wavetables.get(slot_key) else "BUILT-IN"
        paint.label(surf, f"{name.upper()}  {frames} FRAMES  POSITION {f + 1}", (inner.left + 4, inner.bottom - 14,
                                                                               inner.width, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)
