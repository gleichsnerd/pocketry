"""The drone's screens.

    DronePages("dr")    # the drone in slot "dr": its face over pages of controls

ParamPages with a face drawn over every page and pages arranged by what
they shape: SOURCES and VOICES (four columns, one a source),
GRAIN (grains, comb, filter), LFO, BEDS and BED TONE (sixteen each), SPACE
(tape, delay, reverb), SAMPLES (what SAMPLE 1-4 play: A picks one from the
library) and AMP.

`drone_pages(slot)` gives the page list alone, for an app to add pages of its own to.
"""
from __future__ import annotations

from pathlib import Path

import pygame

from ..audio.ui.views import ParamPages, use_audio
from ..core import paint
from ..core.ui import Box, Column, Draw, Grid, Text, component, use_app, use_theme, use_watch

DRONE_TYPES = ["OFF", "CHOIR", "ORGAN", "REED", "BOWED", "GLASS", "AIR", "SMP 1", "SMP 2", "SMP 3", "SMP 4"]
DRONE_MODES = ["PLAY", "GRAIN", "FREEZE"]
BEDS = ["WIND", "RAIN", "RUMBLE", "HISS", "CRACKLE", "BELLS", "CHANT", "HUM", "WATER", "FIRE", "INSECTS", "CHAINS",
        "BREATH", "SHIMMER", "THUNDER", "VOID"]
POLY = ["level", "env_attack", "env_decay", "env_sustain", "env_release", "glide", "play_mode"]


def _frame(surf, t, rect):
    pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
    return pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))


def _ids(slot: str, names) -> list:
    return [f"{slot}.{n}" for n in names]


@component
def DroneFace(slot: str, height: int = 92):
    """Four sources (what each is, how it plays, how loud), the freeze
    filling, the two LFOs swinging and the beds that are up."""
    audio, t = use_audio(), use_theme()
    eng, idx = audio.engine, audio.engine.slot(slot).index
    p = audio.params

    def state():
        srcs = tuple((int(p[f"{slot}.s{k}_type"].value), int(p[f"{slot}.s{k}_mode"].value),
                      round(p[f"{slot}.s{k}_level"].value, 2)) for k in range(1, 5))
        beds = tuple(round(p[f"{slot}.bed{b}_level"].value, 2) for b in range(1, 17))
        return (srcs, beds, round(eng.readout(idx, 0), 2), round(eng.readout(idx, 1), 2),
                round(eng.readout(idx, 2), 2), round(eng.readout(idx, 3), 2))

    def painter(surf, rect, _states) -> None:
        srcs, beds, loud, l1, l2, frz = state()
        inner = _frame(surf, t, rect)
        w = inner.width * 0.62 / 4
        for k, (typ, mode, level) in enumerate(srcs):  # the sources: a tile each, filled to its level
            r = pygame.Rect(inner.left + k * w, inner.top, w - 4, inner.height - 18)
            on = typ != 0 and level > 0
            pygame.draw.rect(surf, t.color("bg"), r, border_radius=t.radius("md"))
            if on:
                fill = r.copy()
                fill.height = int(r.height * level)
                fill.bottom = r.bottom
                pygame.draw.rect(surf, t.color("accent" if loud > 0.02 else "track"), fill, border_radius=t.radius("md"))
            paint.label(surf, DRONE_TYPES[typ] if typ < len(DRONE_TYPES) else "?", (r.left + 3, r.top + 2, r.width - 4, 12),
                        "xs", "text" if on else "muted")
            if on:
                paint.label(surf, DRONE_MODES[mode] if mode < 3 else "?", (r.left + 3, r.top + 14, r.width - 4, 12),
                            "xs", "muted")
                if mode == 2 and 0 < frz < 1:  # filling the freeze
                    pygame.draw.rect(surf, t.color("warn"), (r.left + 3, r.bottom - 5, (r.width - 6) * frz, 3))
        # the LFOs: two needles
        cx = inner.left + inner.width * 0.62 + inner.width * 0.07
        for j, v in enumerate((l1, l2)):
            x = cx + j * inner.width * 0.09
            y0, y1 = inner.top + 6, inner.top + inner.height - 24
            pygame.draw.line(surf, t.color("track"), (x, y0), (x, y1), 2)
            paint.dot(surf, (int(x), int((y0 + y1) / 2 - v * (y1 - y0) / 2)), "accent", 4)
            paint.label(surf, f"L{j + 1}", (x - 8, y1 + 2, 16, 12), "xs", "muted", align="center")
        # the beds: sixteen bars
        bx = inner.left + inner.width * 0.86
        bw = (inner.right - bx) / 16
        for b, lv in enumerate(beds):
            h = (inner.height - 18) * lv
            pygame.draw.rect(surf, t.color("accent_alt" if lv > 0 else "track"),
                             (bx + b * bw, inner.top + inner.height - 18 - max(2, h), max(1, bw - 1), max(2, h)))
        up = [BEDS[b] for b, lv in enumerate(beds) if lv > 0]
        paint.label(surf, ("BEDS: " + " ".join(up)) if up else "NO BEDS", (inner.left, inner.bottom - 13, inner.width, 12),
                    "xs", "muted")

    return Draw(painter, watch=state, height=height)


@component
def DroneSamples(slot: str):
    """What SAMPLE 1-4 play: name, root, length, and whether it streams. A
    picks one from the library; X empties nothing (a source set to OFF does)."""
    from ..audio.ui.browser import SampleBrowser
    app, audio = use_app(), use_audio()
    drone = app.service("prismo").drone
    eng, idx = audio.engine, audio.engine.slot(slot).index
    rows = use_watch(lambda: tuple((drone.samples.get(f"{slot}:{k}"), f"{slot}:{k}" in drone.streams,
                                    round(eng.readout(idx, 9 + k), 1)) for k in range(1, 5)))

    def cell(k: int, row):
        info, streamed, secs = row
        name = Path(info[0]).stem if info else "(empty)"
        detail = f"root {info[1]}  {secs:.1f} s{'  streamed' if streamed else ''}" if info else "A: choose a sound"

        def on_button(ev) -> bool:
            if ev.kind == "press" and ev.button == "A":
                def pick(path):
                    try:
                        drone.load_sample(slot, path, k)
                        app.toast(f"Sample {k}: {Path(path).stem}")
                    except (OSError, ValueError) as exc:
                        app.toast(f"Can't use that: {exc}")
                app.push(SampleBrowser(f"Sample {k}", on_pick=pick))
                return True
            return False
        return Box(Text(f"SAMPLE {k}: {name.upper()}", style="step.label"), Text(detail, style="caption"),
                   style="step", focusable=True, focus_id=f"dsmp:{slot}:{k}", on_button=on_button, key=k)

    return Column(Grid(*[cell(k, r) for k, r in zip(range(1, 5), rows)], cols=2), height=120)


def drone_pages(slot: str) -> list:
    srcs = lambda *names: [f"{slot}.s{k}_{n}" for n in names for k in range(1, 5)]  # noqa: E731 -- a column a source
    return [
        ("SOURCES", srcs("type", "level", "octave", "interval"), "knobs"),
        ("VOICES", srcs("beat", "spread", "tone", "mode"), "knobs"),
        ("GRAIN", _ids(slot, ["grain_size", "grain_density", "grain_scatter", "grain_jitter", "grain_position",
                              "grain_reverse", "comb_mix", "comb_tune", "comb_feedback", "filter_cutoff",
                              "filter_reso"]), "knobs"),
        ("LFO", _ids(slot, [f"lfo{n}_{k}" for n in (1, 2) for k in ("rate", "sync", "shape", "pitch", "comb", "swell",
                                                                     "filter", "position")]), "knobs"),
        ("BEDS", _ids(slot, [f"bed{b}_level" for b in range(1, 17)]), "knobs"),
        ("BED TONE", _ids(slot, [f"bed{b}_tone" for b in range(1, 17)]), "knobs"),
        ("SPACE", _ids(slot, ["beds_space", "beds_width", "tape_drive", "tape_wow", "delay_time", "delay_sync", "delay_feedback", "delay_tone",
                              "delay_mix", "reverb_size", "reverb_decay", "reverb_damp", "reverb_shimmer",
                              "reverb_mix"]), "knobs"),
        ("SAMPLES", DroneSamples(slot), "A choose a sound"),
        ("AMP", _ids(slot, POLY), "knobs"),
    ]


@component
def DronePages(slot: str):
    return ParamPages(drone_pages(slot), view=DroneFace(slot), cols=8)
