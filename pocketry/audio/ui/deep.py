"""Screens for the two deep engines: Drone and Prism.

    DronePages("dr")    # the drone in slot "dr": its face over pages of controls
    PrismPages("pr")    # the same for a prism

Each is ParamPages with a face drawn over every page and pages arranged by
what they shape. Drone: SOURCES and VOICES (four columns, one a source),
GRAIN (grains, comb, filter), LFO, BEDS and BED TONE (sixteen each), SPACE
(tape, delay, reverb), SAMPLES (what SAMPLE 1-4 play: A picks one from the
library) and AMP. Prism: OSC A, OSC B, SUB+NOISE, FILTERS, ENVELOPES, LFO,
MACROS, ROUTES 1-6, 7-12 and 13-16 (source, destination and amount, each held A
and up or down; X clears a route) and AMP.

`drone_pages(slot)` and `prism_pages(slot)` give the page lists alone, for
an app to add pages of its own to.
"""
from __future__ import annotations

import math
from pathlib import Path

import pygame

from ...core import paint
from ...core.ui import Box, Column, Draw, Grid, Row, Text, component, use_app, use_theme, use_watch
from .views import ParamPages, use_audio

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


# ---------------------------------------------------------------------------
# Drone
# ---------------------------------------------------------------------------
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
    from .browser import SampleBrowser
    app, audio = use_app(), use_audio()
    eng, idx = audio.engine, audio.engine.slot(slot).index
    rows = use_watch(lambda: tuple((audio.drone_samples.get(f"{slot}:{k}"), f"{slot}:{k}" in audio._drone_streams,
                                    round(eng.readout(idx, 9 + k), 1)) for k in range(1, 5)))

    def cell(k: int, row):
        info, streamed, secs = row
        name = Path(info[0]).stem if info else "(empty)"
        detail = f"root {info[1]}  {secs:.1f} s{'  streamed' if streamed else ''}" if info else "A: choose a sound"

        def on_button(ev) -> bool:
            if ev.kind == "press" and ev.button == "A":
                def pick(path):
                    try:
                        audio.load_drone_sample(slot, path, k)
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


# ---------------------------------------------------------------------------
# Prism
# ---------------------------------------------------------------------------
SOURCES = ["OFF", "ENV 1", "ENV 2", "ENV 3", "LFO 1", "LFO 2", "LFO 3", "LFO 4", "VELOCITY", "KEY", "MACRO 1",
           "MACRO 2", "MACRO 3", "MACRO 4", "NOTE RANDOM"]
DESTS = ["OFF", "A LEVEL", "A PITCH", "A FINE", "A POSITION", "A WARP", "A DETUNE", "A PAN", "B LEVEL", "B PITCH",
         "B FINE", "B POSITION", "B WARP", "B DETUNE", "B PAN", "SUB LEVEL", "NOISE LEVEL", "F1 CUTOFF", "F1 RESO",
         "F1 DRIVE", "F1 MIX", "F2 CUTOFF", "F2 RESO", "F2 DRIVE", "F2 MIX", "LFO 1 RATE", "LFO 2 RATE", "LFO 3 RATE",
         "LFO 4 RATE", "AMP", "PAN", "PITCH"]
OSC = ["level", "octave", "semi", "fine", "position", "warp", "unison", "detune", "width", "pan", "phase", "random"]


@component
def PrismFace(slot: str, height: int = 92):
    """Both oscillators' tables, the frame each reads drawn bright (dim when
    the oscillator is off), and the routes in use."""
    audio, t = use_audio(), use_theme()
    eng, idx = audio.engine, audio.engine.slot(slot).index
    p = audio.params

    def state():
        routes = sum(1 for r in range(1, 17) if p[f"{slot}.mod{r}_source"].value >= 1 and p[f"{slot}.mod{r}_dest"].value >= 1
                     and p[f"{slot}.mod{r}_amount"].value != 0)
        return (round(eng.readout(idx, 0), 3), round(eng.readout(idx, 4), 3), int(eng.readout(idx, 2)),
                int(eng.readout(idx, 3)), round(p[f"{slot}.a_level"].value, 2), round(p[f"{slot}.b_level"].value, 2),
                round(p[f"{slot}.a_position"].value, 3), round(p[f"{slot}.b_position"].value, 3),
                round(eng.readout(idx, 1), 2), routes, audio.wavetables.get(slot, ""), audio.wavetables.get(f"{slot}:b", ""))

    def painter(surf, rect, _states) -> None:
        heard_a, heard_b, fa, fb, la, lb, pa, pb, loud, routes, ta, tb = state()
        inner = _frame(surf, t, rect)
        half = inner.width / 2
        for w, (heard, frames, level, pos, table, base) in enumerate(((heard_a, fa, la, pa, ta, 100),
                                                                      (heard_b, fb, lb, pb, tb, 20100))):
            box = pygame.Rect(inner.left + w * half, inner.top, half - 6, inner.height - 14)
            pygame.draw.rect(surf, t.color("bg"), box, border_radius=t.radius("md"))
            on = level > 0
            f = int(round((heard if loud > 0.02 and on else pos) * max(0, frames - 1)))
            mid, amp = box.centery, box.height * 0.36
            pts = [(box.left + 4 + i * (box.width - 8) / 63, mid - eng.readout(idx, base + f * 64 + i) * amp)
                   for i in range(64)]
            pygame.draw.lines(surf, t.color(("accent" if loud > 0.02 else "text") if on else "track"), False, pts,
                              2 if on else 1)
            name = Path(table).stem.upper() if table else "BUILT-IN"
            paint.label(surf, f"{'AB'[w]}  {name}  {f + 1}/{frames}" + ("" if on else "  OFF"),
                        (box.left + 4, box.top + 2, box.width - 8, 12), "xs", "muted")
        paint.label(surf, f"{routes} ROUTE{'S' if routes != 1 else ''} IN USE",
                    (inner.left, inner.bottom - 12, inner.width, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)


@component
def RouteList(slot: str, first: int = 1, count: int = 6):
    """Routes `first` .. `first + count - 1` as rows of source, destination and
    amount. Hold A and press up or down on a cell to change it (Y for fine
    amounts); X clears the row."""
    audio = use_audio()
    p = audio.params
    rows = use_watch(lambda: tuple((int(p[f"{slot}.mod{r}_source"].value), int(p[f"{slot}.mod{r}_dest"].value),
                                    round(p[f"{slot}.mod{r}_amount"].value, 3))
                                   for r in range(first, first + count)))

    def cells(r: int, row):
        src, dst, amt = row
        on = src > 0 and dst > 0 and amt != 0

        def stepper(name: str, top: int):
            def on_adjust(steps: int, fine: bool) -> None:
                prm = p[f"{slot}.mod{r}_{name}"]
                prm.set(max(0, min(top, int(prm.value) + (1 if steps > 0 else -1))))
            return on_adjust

        def amount(steps: int, fine: bool) -> None:
            p[f"{slot}.mod{r}_amount"].nudge(steps, fine)

        def clear(ev) -> bool:
            if ev.kind == "press" and ev.button == "X":
                p[f"{slot}.mod{r}_source"].set(0)
                p[f"{slot}.mod{r}_amount"].set(0.0)
                return True
            return False
        style = "step step.now" if on else "step"
        return [Box(Text(f"{r}. {SOURCES[src] if src < len(SOURCES) else '?'}", style="step.label"), style=style,
                    focusable=True, focus_id=f"route:{slot}:{r}:s", adjust="hold", on_adjust=stepper("source", 14),
                    on_button=clear, key=f"{r}s"),
                Box(Text(DESTS[dst] if dst < len(DESTS) else "?", style="step.label"), style=style, focusable=True,
                    focus_id=f"route:{slot}:{r}:d", adjust="hold", on_adjust=stepper("dest", 31), on_button=clear,
                    key=f"{r}d"),
                Box(Text(f"{amt:+.2f}", style="step.label"), style=style, focusable=True, focus_id=f"route:{slot}:{r}:a",
                    adjust="hold", on_adjust=amount, on_button=clear, key=f"{r}a")]
    flat = [c for r, row in zip(range(first, first + count), rows) for c in cells(r, row)]
    return Column(Grid(*flat, cols=3), height=30 * count)


def prism_pages(slot: str) -> list:
    return [
        ("OSC A", _ids(slot, [f"a_{n}" for n in OSC]), "knobs"),
        ("OSC B", _ids(slot, [f"b_{n}" for n in OSC]), "knobs"),
        ("SUB+NOISE", _ids(slot, ["sub_level", "sub_octave", "sub_shape", "noise_level", "noise_color", "route"]),
         "knobs"),
        ("FILTERS", _ids(slot, [f"f{n}_{k}" for n in (1, 2) for k in ("type", "cutoff", "reso", "drive", "key", "mix")]),
         "knobs"),
        ("ENVELOPES", _ids(slot, ["env_attack", "env_decay", "env_sustain", "env_release"]
                           + [f"env{n}_{k}" for n in (2, 3) for k in ("attack", "decay", "sustain", "release")]), "knobs"),
        ("LFO", _ids(slot, [f"lfo{n}_{k}" for n in range(1, 5) for k in ("rate", "sync", "shape", "mode")]), "knobs"),
        ("MACROS", _ids(slot, [f"macro{n}" for n in range(1, 5)]), "knobs"),
        ("ROUTES 1-6", RouteList(slot, 1, 6), "hold A + up/down change   X clear"),
        ("ROUTES 7-12", RouteList(slot, 7, 6), "hold A + up/down change   X clear"),
        ("ROUTES 13-16", RouteList(slot, 13, 4), "hold A + up/down change   X clear"),
        ("AMP", _ids(slot, ["level", "glide", "play_mode"]), "knobs"),
    ]


@component
def PrismPages(slot: str):
    return ParamPages(prism_pages(slot), view=PrismFace(slot), cols=8)
