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
SOURCES = ("OFF|ENV 1|ENV 2|ENV 3|LFO 1|LFO 2|LFO 3|LFO 4|VELOCITY|KEY|MACRO 1|MACRO 2|MACRO 3|MACRO 4|NOTE RANDOM|"
           "ENV 4|LFO 5|LFO 6|LFO 7|LFO 8|LFO 9|LFO 10|MACRO 5|MACRO 6|MACRO 7|MACRO 8|PRESSURE|PITCH BEND|"
           "NOTE RANDOM 2|SLIDE|RISE|FALL").split("|")
DESTS = ("OFF|A LEVEL|A PITCH|A FINE|A POSITION|A WARP|A DETUNE|A PAN|B LEVEL|B PITCH|B FINE|B POSITION|B WARP|"
         "B DETUNE|B PAN|SUB LEVEL|NOISE LEVEL|F1 CUTOFF|F1 RESO|F1 DRIVE|F1 MIX|F2 CUTOFF|F2 RESO|F2 DRIVE|F2 MIX|"
         "LFO 1 RATE|LFO 2 RATE|LFO 3 RATE|LFO 4 RATE|AMP|PAN|PITCH|C LEVEL|C PITCH|C FINE|C POSITION|C WARP|"
         "C DETUNE|C PAN|A WARP 2|B WARP 2|C WARP 2|F1 VAR|F2 VAR|LFO 5 RATE|LFO 6 RATE|LFO 7 RATE|LFO 8 RATE|"
         "LFO 9 RATE|LFO 10 RATE|ENV 2 ATTACK|ENV 2 DECAY|ENV 2 SUSTAIN|ENV 2 RELEASE|ENV 3 ATTACK|ENV 3 DECAY|"
         "ENV 3 SUSTAIN|ENV 3 RELEASE|ENV 4 ATTACK|ENV 4 DECAY|ENV 4 SUSTAIN|ENV 4 RELEASE|A START|B START|C START|"
         "FX 1 MIX|FX 2 MIX|FX 3 MIX|FX 4 MIX|FX 5 MIX|FX 6 MIX|FX 7 MIX|FX 8 MIX|FX 1 A|FX 2 A|FX 3 A|FX 4 A|"
         "FX 5 A|FX 6 A|FX 7 A|FX 8 A|FX 1 B|FX 2 B|FX 3 B|FX 4 B|FX 5 B|FX 6 B|FX 7 B|FX 8 B|"
         "FX 9 MIX|FX 10 MIX|FX 11 MIX|FX 12 MIX|FX 9 A|FX 10 A|FX 11 A|FX 12 A|FX 9 B|FX 10 B|FX 11 B|FX 12 B|"
         "BUS 1 SEND|BUS 2 SEND|AMP ATTACK|AMP DECAY|AMP SUSTAIN|AMP RELEASE"
         "|FX 1 C|FX 2 C|FX 3 C|FX 4 C|FX 5 C|FX 6 C|FX 7 C|FX 8 C|FX 9 C|FX 10 C|FX 11 C|FX 12 C|FX 1 D|FX 2 D|FX 3 D|FX 4 D|FX 5 D|FX 6 D|FX 7 D|FX 8 D|FX 9 D|FX 10 D|FX 11 D|FX 12 D|FX 1 E|FX 2 E|FX 3 E|FX 4 E|FX 5 E|FX 6 E|FX 7 E|FX 8 E|FX 9 E|FX 10 E|FX 11 E|FX 12 E|FX 1 F|FX 2 F|FX 3 F|FX 4 F|FX 5 F|FX 6 F|FX 7 F|FX 8 F|FX 9 F|FX 10 F|FX 11 F|FX 12 F|F1 LEVEL|F2 LEVEL|NOISE COLOR|NOISE PAN|SUB PAN|SUB PITCH|A WIDTH|B WIDTH|C WIDTH|A SCAN|B SCAN|C SCAN"
         "|LFO 1 SMOOTH|LFO 2 SMOOTH|LFO 3 SMOOTH|LFO 4 SMOOTH|LFO 5 SMOOTH|LFO 6 SMOOTH|LFO 7 SMOOTH|LFO 8 SMOOTH|LFO 9 SMOOTH|LFO 10 SMOOTH|LFO 1 PHASE|LFO 2 PHASE|LFO 3 PHASE|LFO 4 PHASE|LFO 5 PHASE|LFO 6 PHASE|LFO 7 PHASE|LFO 8 PHASE|LFO 9 PHASE|LFO 10 PHASE"
         "|FX 1 LEVEL|FX 2 LEVEL|FX 3 LEVEL|FX 4 LEVEL|FX 5 LEVEL|FX 6 LEVEL|FX 7 LEVEL|FX 8 LEVEL|FX 9 LEVEL|FX 10 LEVEL|FX 11 LEVEL|FX 12 LEVEL|FX 1 LO CUT|FX 2 LO CUT|FX 3 LO CUT|FX 4 LO CUT|FX 5 LO CUT|FX 6 LO CUT|FX 7 LO CUT|FX 8 LO CUT|FX 9 LO CUT|FX 10 LO CUT|FX 11 LO CUT|FX 12 LO CUT|FX 1 HI CUT|FX 2 HI CUT|FX 3 HI CUT|FX 4 HI CUT|FX 5 HI CUT|FX 6 HI CUT|FX 7 HI CUT|FX 8 HI CUT|FX 9 HI CUT|FX 10 HI CUT|FX 11 HI CUT|FX 12 HI CUT"
         "|AMP CURVE A|AMP CURVE D|AMP CURVE R|ENV 2 CURVE A|ENV 2 CURVE D|ENV 2 CURVE R|ENV 3 CURVE A|ENV 3 CURVE D|ENV 3 CURVE R|ENV 4 CURVE A|ENV 4 CURVE D|ENV 4 CURVE R|A PHASE|B PHASE|C PHASE"
         "|A BALANCE|B BALANCE|C BALANCE|SUB BALANCE|NOISE BALANCE").split("|")
OSC = ["level", "octave", "semi", "fine", "position", "warp", "warp_mode", "warp2", "warp2_mode", "warp_src", "unison",
       "detune", "blend", "width", "pan", "phase", "random", "type", "route", "start", "loop", "loop_start", "loop_end",
       "keytrack", "key_lo", "key_hi", "smp_random", "scan", "balance", "stack"]
ROUTES = 64
FX_SLOTS = 12
FX_TYPES = "OFF|REVERB|DELAY|CHORUS|FLANGER|PHASER|COMP|MULTIBAND|EQ|DISTORTION|FILTER|DIMENSION|FREQ SHIFT|UTILITY|CONVOLVE|HALL".split("|")
# what each effect's six knobs do (prism_fx.h)
FX_KNOBS = {
    "REVERB": "size decay damp pre-dly width lo-cut bloom", "HALL": "size decay damp pre-dly width lo-damp bloom", "DELAY": "time-L time-R feedback tone mode sync",
    "CHORUS": "rate depth delay feedback tone width", "FLANGER": "rate depth feedback delay stereo -",
    "PHASER": "rate depth feedback centre stages stereo", "COMP": "thresh ratio attack release makeup knee",
    "MULTIBAND": "depth threshold low mid high upward up-low up-high", "EQ": "freq-1 gain-1 q-1 freq-2 gain-2 q-2",
    "DISTORTION": "drive mode lo-cut tone bias output", "FILTER": "type cutoff reso drive slope -",
    "DIMENSION": "size rate depth - width -", "FREQ SHIFT": "shift feedback stereo - - -",
    "UTILITY": "gain width pan mono-lo flip -", "CONVOLVE": "length - lo-cut hi-cut width -",
}


@component
def PrismFace(slot: str, height: int = 92):
    """The three oscillators: each table with the frame it reads drawn bright
    (dim when the oscillator is off), or its sample and how many zones; and
    the routes and effects in use."""
    audio, t = use_audio(), use_theme()
    eng, idx = audio.engine, audio.engine.slot(slot).index
    p = audio.params

    def state():
        routes = sum(1 for r in range(1, ROUTES + 1) if p[f"{slot}.mod{r}_source"].value >= 1
                     and p[f"{slot}.mod{r}_dest"].value >= 1 and p[f"{slot}.mod{r}_amount"].value != 0)
        fx = tuple(FX_TYPES[int(p[f"{slot}.fx{n}_type"].value)] for n in range(1, 9) if p[f"{slot}.fx{n}_type"].value >= 1)
        oscs = tuple((round(eng.readout(idx, (0, 4, 6)[w]), 3), int(eng.readout(idx, (2, 3, 5)[w])),
                      round(p[f"{slot}.{o}_level"].value, 2), round(p[f"{slot}.{o}_position"].value, 3),
                      int(p[f"{slot}.{o}_type"].value), int(eng.readout(idx, 7 + w)),
                      audio.wavetables.get(slot if o == "a" else f"{slot}:{o}", ""))
                     for w, o in enumerate("abc"))
        return oscs, round(eng.readout(idx, 1), 2), routes, fx

    def painter(surf, rect, _states) -> None:
        oscs, loud, routes, fx = state()
        inner = _frame(surf, t, rect)
        third = inner.width / 3
        for w, (heard, frames, level, pos, kind, zones, table) in enumerate(oscs):
            box = pygame.Rect(inner.left + w * third, inner.top, third - 6, inner.height - 14)
            pygame.draw.rect(surf, t.color("bg"), box, border_radius=t.radius("md"))
            on = level > 0
            if kind == 1:
                name = f"SAMPLE  {zones} ZONE{'S' if zones != 1 else ''}" if zones else "SAMPLE  NONE"
                pygame.draw.line(surf, t.color("accent" if on and zones else "track"), (box.left + 4, box.centery),
                                 (box.right - 4, box.centery), 2 if on else 1)
            else:
                f = int(round((heard if loud > 0.02 and on else pos) * max(0, frames - 1)))
                mid, amp = box.centery, box.height * 0.36
                base = 100 + 20000 * w
                pts = [(box.left + 4 + i * (box.width - 8) / 63, mid - eng.readout(idx, base + f * 64 + i) * amp)
                       for i in range(64)]
                pygame.draw.lines(surf, t.color(("accent" if loud > 0.02 else "text") if on else "track"), False, pts,
                                  2 if on else 1)
                name = f"{Path(table).stem.upper() if table else 'BUILT-IN'}  {f + 1}/{frames}"
            paint.label(surf, f"{'ABC'[w]}  {name}" + ("" if on else "  OFF"), (box.left + 4, box.top + 2, box.width - 8, 12),
                        "xs", "muted")
        tail = f"{routes} ROUTE{'S' if routes != 1 else ''}" + (f"   FX: {' > '.join(fx)}" if fx else "")
        paint.label(surf, tail, (inner.left, inner.bottom - 12, inner.width, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)


@component
def RouteList(slot: str, first: int = 1, count: int = 6):
    """Routes `first` .. `first + count - 1` as rows of source, destination,
    amount and AUX (the source the route is scaled by). Hold A and press up or
    down on a cell to change it (Y for fine amounts); X clears the row."""
    audio = use_audio()
    p = audio.params
    rows = use_watch(lambda: tuple((int(p[f"{slot}.mod{r}_source"].value), int(p[f"{slot}.mod{r}_dest"].value),
                                    round(p[f"{slot}.mod{r}_amount"].value, 3), int(p[f"{slot}.mod{r}_aux"].value))
                                   for r in range(first, first + count)))

    def cells(r: int, row):
        src, dst, amt, aux = row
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
                p[f"{slot}.mod{r}_aux"].set(0)
                return True
            return False
        style = "step step.now" if on else "step"
        name = lambda xs, i: xs[i] if i < len(xs) else "?"  # noqa: E731
        return [Box(Text(f"{r}. {name(SOURCES, src)}", style="step.label"), style=style,
                    focusable=True, focus_id=f"route:{slot}:{r}:s", adjust="hold",
                    on_adjust=stepper("source", len(SOURCES) - 1), on_button=clear, key=f"{r}s"),
                Box(Text(name(DESTS, dst), style="step.label"), style=style, focusable=True,
                    focus_id=f"route:{slot}:{r}:d", adjust="hold", on_adjust=stepper("dest", len(DESTS) - 1),
                    on_button=clear, key=f"{r}d"),
                Box(Text(f"{amt:+.2f}", style="step.label"), style=style, focusable=True, focus_id=f"route:{slot}:{r}:a",
                    adjust="hold", on_adjust=amount, on_button=clear, key=f"{r}a"),
                Box(Text(f"x {name(SOURCES, aux)}" if aux else "-", style="step.label"), style=style, focusable=True,
                    focus_id=f"route:{slot}:{r}:x", adjust="hold", on_adjust=stepper("aux", len(SOURCES) - 1),
                    on_button=clear, key=f"{r}x")]
    flat = [c for r, row in zip(range(first, first + count), rows) for c in cells(r, row)]
    return Column(Grid(*flat, cols=4), height=30 * count)


@component
def FxSlots(slot: str, first: int = 1, count: int = 2):
    """Effect slots `first`.. with their knobs, each row headed by what its A-F do for the effect chosen."""
    from .views import ParamKnob
    audio = use_audio()
    p = audio.params
    types = use_watch(lambda: tuple(int(p[f"{slot}.fx{n}_type"].value) for n in range(first, first + count)))
    parts = []
    for n, ty in zip(range(first, first + count), types):
        kind = FX_TYPES[ty] if ty < len(FX_TYPES) else "?"
        help_ = "   ".join(f"{k}:{w}" for k, w in zip("ABCDEFGH", FX_KNOBS.get(kind, "- - - - - - - -").split()) if w != "-")
        parts.append(Text(f"FX {n}  {kind}   {help_}" if ty else f"FX {n}  OFF", style="caption", key=f"h{n}"))
        parts.append(Grid(*[ParamKnob(f"{slot}.fx{n}_{k}", key=f"{n}{k}")
                            for k in ("type", "place", "mix", "a", "b", "c", "d", "e", "f", "g", "h", "out", "lo", "hi", "wlo", "whi")], cols=7))
    return Column(*parts, gap="sm")


def prism_pages(slot: str) -> list:
    hint = "hold A + up/down change   X clear"
    lfo = lambda ns: _ids(slot, [f"lfo{n}_{k}" for n in ns for k in ("rate", "sync", "shape", "mode", "phase", "rise", "smooth")])  # noqa: E731
    env = lambda n: [f"env{n}_{k}" for k in ("attack", "hold", "decay", "sustain", "release", "curve_a", "curve_d", "curve_r")]  # noqa: E731
    return [
        ("OSC A", _ids(slot, [f"a_{n}" for n in OSC]), "knobs"),
        ("OSC B", _ids(slot, [f"b_{n}" for n in OSC]), "knobs"),
        ("OSC C", _ids(slot, [f"c_{n}" for n in OSC]), "knobs"),
        ("SUB+NOISE", _ids(slot, ["sub_level", "sub_octave", "sub_shape", "sub_route", "sub_balance", "sub_follow", "noise_level",
                                  "noise_color", "noise_type", "noise_pitch", "noise_route", "noise_phase", "noise_random",
                                  "noise_balance", "route"]), "knobs"),
        ("FILTERS", _ids(slot, [f"f{n}_{k}" for n in (1, 2) for k in ("type", "cutoff", "reso", "drive", "key", "mix",
                                                                       "var", "spread")]), "knobs"),
        ("ENV 1+2", _ids(slot, ["env_attack", "env_decay", "env_sustain", "env_release"] + env(2)), "knobs"),
        ("ENV 3+4", _ids(slot, env(3) + env(4)), "knobs"),
        ("LFO 1-3", lfo((1, 2, 3)), "knobs"),
        ("LFO 4-6", lfo((4, 5, 6)), "knobs"),
        ("LFO 7-9", lfo((7, 8, 9)), "knobs"),
        ("LFO 10", lfo((10,)), "knobs"),
        ("MACROS", _ids(slot, [f"macro{n}" for n in range(1, 9)]), "knobs"),
        *[(f"ROUTES {a}-{min(a + 5, ROUTES)}", RouteList(slot, a, min(6, ROUTES - a + 1)), hint)
          for a in range(1, ROUTES + 1, 6)],                       # six rows fit the screen
        *[(f"FX {a}-{a + 1}", FxSlots(slot, a, 2), "knobs") for a in range(1, FX_SLOTS + 1, 2)],
        ("BUSES+SPLIT", _ids(slot, ["bus1_send", "bus2_send", "split_low", "split_high", "split_slope", "rack_drive", "bus_return", "mod_wheel", "out_gain", "main_send", "drift"]), "knobs"),
        ("SENDS", _ids(slot, ["a_bus1", "a_bus2", "b_bus1", "b_bus2", "c_bus1", "c_bus2", "sub_bus1", "sub_bus2", "noise_bus1", "noise_bus2", "f1_bus1", "f1_bus2", "f2_bus1", "f2_bus2", "f1_out", "f2_out"]), "knobs"),
        ("AMP", _ids(slot, ["level", "glide", "play_mode", "amp_hold", "amp_curve_a", "amp_curve_d", "amp_curve_r",
                            "rise_time", "rise_sync", "fall_time"]),
         "knobs"),
    ]


@component
def PrismPages(slot: str):
    return ParamPages(prism_pages(slot), view=PrismFace(slot), cols=8)
