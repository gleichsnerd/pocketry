"""Views for the sampler: the sample with what plays of it, pads to play
and pick, and the picked pad's controls.

    SamplerView("drums")          the wave; KEYS: START/END and the loop;
                                  KIT: every pad's part, the picked one lit;
                                  a line for each sounding voice
    KitPads("drums")              4x4 pads: A plays a pad and picks it
    PadKnobs("drums")             the picked pad's seven controls

Which pad is picked is shared by every view of a slot (`audio.picked_pad`),
so a pads page and a pad-editing page stay in step. Built only from public
pieces; an app can draw its own the same way.
"""
from __future__ import annotations

import pygame

from ...core import paint
from ...core.ui import Box, Draw, Grid, Text, component, use_memo, use_rect, use_ref, use_theme, use_watch
from ..host.kit import FIELDS, PADS, pad_id
from .views import ParamKnob, use_audio

VOICES = 8


def picked_pad(audio, slot_key: str) -> int:
    return audio.picked_pads.get(slot_key, 0)


def pick_pad(audio, slot_key: str, pad: int) -> None:
    audio.picked_pads[slot_key] = max(0, min(PADS - 1, int(pad)))


@component
def SamplerView(slot_key: str, height: int = 92):
    """The sampler's sample, what of it plays, and where each voice is."""
    audio = use_audio()
    t = use_theme()
    rect = use_rect()
    sample = use_watch(lambda: audio.samples.get(slot_key))
    cols = max(1, rect.width - 2 * t.dim("sm")) if rect else 1
    peaks = use_memo(lambda: sample.peaks(cols) if sample else [], (id(sample), cols))
    if sample is None:
        return Box(Text("no sample loaded", style="note"), bg="surface", radius="lg", justify="center",
                   height=height)
    p = audio.params
    slot = audio.engine.slot(slot_key).index
    ids = ["mode", "start", "end", "loop", "loop_start", "reverse"]
    pad_ids = [pad_id(slot_key, i, f) for i in range(PADS) for f in ("start", "end")]

    def state():
        voices = tuple(round(audio.engine.readout(slot, i), 3) for i in range(VOICES))
        return (tuple(round(p[f"{slot_key}.{n}"].value, 4) for n in ids),
                tuple(round(p[i].value, 4) for i in pad_ids), picked_pad(audio, slot_key), voices)

    def painter(surf, rect, states) -> None:
        paint.waveform(surf, rect, peaks, None, "")
        inner = pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))

        def x(share):
            return inner.left + int(min(1.0, max(0.0, share)) * (inner.width - 1))

        dim = pygame.Surface(inner.size, pygame.SRCALPHA)
        shade = (*t.color("bg")[:3], 150)
        mode, start, end, loop, loop_start, _rev = (p[f"{slot_key}.{n}"].value for n in ids)
        if mode < 0.5:  # KEYS: shade what does not play, mark the loop
            a, b = sorted((start, end))
            pygame.draw.rect(dim, shade, (0, 0, x(a) - inner.left, inner.height))
            pygame.draw.rect(dim, shade, (x(b) - inner.left, 0, inner.right - x(b), inner.height))
            surf.blit(dim, inner.topleft)
            if loop >= 0.5:
                lx = x(a + (b - a) * loop_start)
                pygame.draw.line(surf, t.color("accent_alt"), (lx, inner.top), (lx, inner.bottom - 1), 1)
                pygame.draw.line(surf, t.color("accent_alt"), (lx, inner.top), (x(b), inner.top), 2)
        else:  # KIT: each pad's part as a band along the bottom, the picked one lit
            picked = picked_pad(audio, slot_key)
            band = max(3, inner.height // 10)
            for i in range(PADS):
                a, b = sorted((p[pad_id(slot_key, i, "start")].value, p[pad_id(slot_key, i, "end")].value))
                if b - a <= 0:
                    continue
                color = t.color("accent") if i == picked else t.color("track" if i % 2 else "muted")
                top = inner.bottom - band - (0 if i % 2 == 0 else band // 2)
                pygame.draw.rect(surf, color, (x(a), top, max(1, x(b) - x(a)), band // 2 + 1))
            a, b = sorted((p[pad_id(slot_key, picked, "start")].value, p[pad_id(slot_key, picked, "end")].value))
            pygame.draw.rect(dim, shade, (0, 0, x(a) - inner.left, inner.height - band))
            pygame.draw.rect(dim, shade, (x(b) - inner.left, 0, inner.right - x(b), inner.height - band))
            surf.blit(dim, inner.topleft)
            paint.label(surf, f"PAD {picked + 1}", (inner.left + 4, inner.top, 80, t.font("xs").get_height()),
                        "xs", "muted")
        for i in range(VOICES):  # where each sounding voice is
            v = audio.engine.readout(slot, i)
            if v >= 0:
                vx = x(v)
                pygame.draw.line(surf, t.color("accent"), (vx, inner.top), (vx, inner.bottom - 1), 2)

    return Draw(painter, watch=state, height=height)


@component
def KitPads(slot_key: str, velocity: float = 0.9, cols: int = 4):
    """Sixteen pads from the sampler's FIRST PAD note. A plays a pad (held
    for as long as A is) and picks it for PadKnobs and SamplerView. Pads
    light while they sound, from here or from MIDI."""
    audio = use_audio()
    base = use_watch(lambda: int(audio.params[f"{slot_key}.base"].value))
    use_watch(lambda: tuple(audio.params[pad_id(slot_key, i, "choke")].value for i in range(PADS)))
    down = use_ref(set)   # notes these pads are holding
    lit = use_watch(lambda: frozenset(audio.held_notes))
    picked = use_watch(lambda: picked_pad(audio, slot_key))

    def pad(i: int):
        note = base + i
        choke = audio.params[pad_id(slot_key, i, "choke")]

        def on_button(ev) -> bool:
            if ev.button != "A":
                return False
            if ev.kind == "press":
                pick_pad(audio, slot_key, i)
                down.current.add(note)
                audio.note_on(note, velocity, slot=slot_key)
            elif ev.kind == "release":   # the focus may have moved since the press: let go of everything
                for held in list(down.current):
                    audio.note_off(held, slot=slot_key)
                down.current.clear()
            return True

        group = choke.spec.choices[int(choke.value)] if choke.value >= 0.5 else ""
        return Box(Text(f"{i + 1}{' ' + group if group else ''}", style="pad.label"), style="pad", key=i,
                   focusable=True, focus_id=f"kitpad:{i}", active=note in lit or i == picked,
                   on_button=on_button)

    return Grid(*[pad(i) for i in range(PADS)], cols=cols)


@component
def PadKnobs(slot_key: str, cols: int = 4):
    """The picked pad's controls: START, END, TUNE, LEVEL, PAN, REVERSE, CHOKE."""
    audio = use_audio()
    picked = use_watch(lambda: picked_pad(audio, slot_key))
    ids = [pad_id(slot_key, picked, f) for f in FIELDS]
    return Grid(*[ParamKnob(i, key=f) for i, f in zip(ids, FIELDS)], cols=cols)


@component
def MultiSampleView(slot_key: str, height: int = 120, low: int = 21, high: int = 108):
    """A multi slot's zones over the keys: a band for each key range (velocity
    layers stacked in it, softest at the bottom), its root marked, the zone
    the last key played lit."""
    audio, t = use_audio(), use_theme()
    idx = audio.engine.slot(slot_key).index

    def state():
        zones = tuple((z.root, z.lo, z.hi, z.vlo, z.vhi) for z in audio.multisamples.get(slot_key, ()))
        return zones, int(audio.engine.readout(idx, 1))

    def painter(surf, rect, states) -> None:
        zones, lit = state()
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))
        keys = pygame.Rect(inner.left, inner.bottom - 14, inner.width, 14)
        span = high - low + 1
        kx = lambda n: inner.left + (n - low) * inner.width / span  # noqa: E731
        for n in range(low, high + 1):                      # a little keyboard along the bottom
            black = n % 12 in (1, 3, 6, 8, 10)
            pygame.draw.rect(surf, t.color("track" if black else "muted"),
                             (int(kx(n)), keys.top + (0 if black else 4), max(1, int(inner.width / span) - 1),
                              keys.height - (6 if black else 4)))
        if not zones:
            paint.label(surf, "no zones: audio.load_multisample()", (inner.x, inner.y, inner.width, keys.top - inner.y),
                        "sm", "muted", align="center")
            return
        area = pygame.Rect(inner.left, inner.top, inner.width, keys.top - inner.top - 3)
        for k, (root, lo, hi, vlo, vhi) in enumerate(zones):
            x0, x1 = kx(max(lo, low)), kx(min(hi, high) + 1)
            y0 = area.bottom - vhi * area.height
            y1 = area.bottom - vlo * area.height
            box = pygame.Rect(int(x0) + 1, int(y0) + 1, max(2, int(x1 - x0) - 2), max(2, int(y1 - y0) - 2))
            pygame.draw.rect(surf, t.color("accent" if k == lit else "track"), box, border_radius=3)
            rx = int(kx(root) + inner.width / span / 2)
            pygame.draw.line(surf, t.color("text"), (rx, box.top + 2), (rx, box.bottom - 2), 2)

    return Draw(painter, watch=state, height=height)
