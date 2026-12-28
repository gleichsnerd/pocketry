"""CHIMERA's animals, and the waves of wavedraw and wavetable.

    CritterView("critter")  the CHIMERA creature now on SPECIES (a seal, an
                            elephant, an alligator or a songbird), its mouth
                            opening with the call, the call's name in a
                            balloon
    WaveDrawEditor("wd")    draw the wavedraw engine's four waves with the
                            d-pad (see its doc)

Each repaints only while something moves. Built from public pieces only.
"""
from __future__ import annotations

import math
from pathlib import Path

import pygame

from ...core import paint
from ...core.ui import Column, Draw, component, use_ref, use_theme, use_watch
from ..host import speech
from ..host.drawings import POINTS, SHAPES, WAVES
from .views import use_audio


def _frame(surf, t, rect, pad="sm"):
    pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
    return pygame.Rect(rect).inflate(-2 * t.dim(pad), -2 * t.dim(pad))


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
