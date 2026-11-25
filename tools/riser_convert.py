#!/usr/bin/env python3
"""Convert theRiser presets (.tfx) to Prism presets.

    python tools/riser_convert.py riser/*.tfx --out converted/ [--bars 8]

A .tfx holds the plugin's controls as 0..1 values ("d_" entries, big-endian doubles). theRiser
builds a riser from three sources — a NOISE, a SWEEP oscillator gliding in frequency and a CHORD
— through a filter (the chord through its own), with effects after; nearly every control runs
from a BEGIN to a CLOSE value along a CURVE over the riser's length, and an LFO can move it.

In Prism that is:
  * RISE, a source going 0 to 1 over RISE SYNC bars (`--bars`), on routes with the CURVE each
    control's own: a control's BEGIN is where it sits, the route takes it to CLOSE;
  * the sweep on oscillator A with KEYTRACK off (it glides in Hz, whatever key is held), its
    shape a table running sine, triangle, saw, square;
  * the chord on B, its UNISON STACKed into a chord, through F2; noise and sweep through F1;
  * MACRO 8 held at 1 as a constant, for controls whose BEGIN is an offset (pan, the levels);
  * FALL, from the key's release, dropping the filter and pitch (theRiser's drops).

Which 0..1 value is which control comes from reading the presets (see RISER_GROUPS); their
units are taken as theRiser's knobs read (frequencies 20 Hz-20 kHz on a log scale, levels and
shapes linear). What isn't known yet (the order of the remaining controls: chord mode, filter
mode, reverb, delay, pumper and drop speeds) is left at Prism's riser defaults and noted.
Converted presets are for your own use and stay on your devices.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serum_convert as sc  # noqa: E402  (Prism's sources, destinations, defaults and table writer)

# BEGIN, CLOSE, CURVE, DEPTH, LFO for each, at 15 + 5 * n (their order is their ids, 1000-1012)
RISER_GROUPS = ("NoiseGain SweepGain SweepFreq SweepOscShape ChordGain FilterFreq FilterReso Pan "
                "ChordOscShape ChordFilterFreq MasterGain NoiseShape NoiseTune").split()
# BEGIN, CLOSE, CURVE at 80 + 3 * n (ids 1013-1016), and the distortion's at 114 (id 1017)
RISER_TRIPLES = ("LFORate", "LFODepth", "LFO2Depth", "EffectMix")
DIST_AT = 114
BAR_STEPS = {1: 3, 2: 4, 4: 5, 8: 6, 16: 7, 32: 8}   # Prism's RISE SYNC: 1 BAR .. 32 BARS


def read_tfx(path: Path) -> list:
    """The preset's controls, 0..1, in the order theRiser stores them."""
    b = Path(path).read_bytes()
    out, i = [], 0
    while True:
        j = b.find(b"d_\0\0", i)
        if j < 0 or j + 12 > len(b):
            break
        out.append(struct.unpack(">d", b[j + 4:j + 12])[0])
        i = j + 4
    if len(out) < DIST_AT + 3:
        raise ValueError(f"{path}: {len(out)} controls, expected 130")
    return out


def hz(x: float) -> float:
    """A 0..1 frequency knob: 20 Hz to 20 kHz, evenly in octaves."""
    return 20.0 * 1000.0 ** min(max(x, 0.0), 1.0)


def curve(c: float) -> float:
    """theRiser's CURVE (0.5 a straight line) as a Prism route's CURVE (-1..1, 0 straight)."""
    return max(-1.0, min(1.0, (c - 0.5) * 2))


def shape_table(n: int = 2048) -> list:
    """Four frames: sine, triangle, saw, square (the sweep's and chord's SHAPE runs through them)."""
    waves = (lambda p: math.sin(2 * math.pi * p), lambda p: 1 - 4 * abs(p - 0.5),
             lambda p: 2 * p - 1, lambda p: 1.0 if p < 0.5 else -1.0)
    return [w(i / n) for w in waves for i in range(n)]


class Riser:
    def __init__(self, vals: list, name: str):
        self.v, self.name, self.notes = vals, name, []
        self.values = sc.prism_defaults()
        self.routes = []

    # -- what the preset says ----------------------------------------------------------------
    def group(self, name: str) -> dict:
        k = 15 + 5 * RISER_GROUPS.index(name)
        b, c, cu, d, lfo = self.v[k:k + 5]
        return {"begin": b, "close": c, "curve": curve(cu), "depth": d, "lfo": lfo >= 0.5}

    def triple(self, name: str) -> dict:
        k = 80 + 3 * RISER_TRIPLES.index(name)
        b, c, cu = self.v[k:k + 3]
        return {"begin": b, "close": c, "curve": curve(cu)}

    # -- building ------------------------------------------------------------------------------
    def route(self, src: str, dest: str, amount: float, curve_: float = 0.0, aux: str = "OFF"):
        if abs(amount) < 1e-4:
            return
        self.routes.append((src, dest, max(-1.0, min(1.0, amount)), aux, curve_))

    def ramp(self, key: str, dest: str, g: dict, lo: float = 0.0, hi: float = 1.0, scale=lambda x: x):
        """Control `key` at the BEGIN, RISE taking it to CLOSE along the CURVE."""
        b, c = scale(g["begin"]), scale(g["close"])
        self.values[key] = b
        self.route("RISE", dest, (c - b) / (hi - lo), g["curve"])

    def build(self, bars: int):
        v, R = self.values, self.route
        v.update({"rise_sync": float(BAR_STEPS.get(bars, 6)), "macro8": 1.0, "route": 1.0,   # filters side by side
                  "fall_time": 600.0, "env_attack": 2.0, "env_decay": 10.0, "env_sustain": 1.0, "env_release": 600.0})
        # the sweep: oscillator A, gliding in Hz, through F1
        g = self.group("SweepFreq")
        b, c = (12 * math.log2(hz(x) / 261.63) for x in (g["begin"], g["close"]))
        octave = max(-4, min(4, round(b / 12)))
        semi = max(-12, min(12, round(b - 12 * octave)))
        v.update({"a_keytrack": 0.0, "a_octave": float(octave), "a_semi": float(semi),
                  "a_fine": max(-100.0, min(100.0, 100 * (b - 12 * octave - semi))), "a_route": 0.0,
                  "a_unison": 1.0, "a_random": 0.0})
        left = (c - b) / 48                      # a route moves PITCH 4 octaves at most: more routes, added
        while abs(left) > 1e-4:
            step = max(-1.0, min(1.0, left))
            R("RISE", "A PITCH", step, g["curve"])
            left -= step
        if g["lfo"]:
            R("LFO 1", "A PITCH", 0.05)
        self.ramp("a_level", "A LEVEL", self.group("SweepGain"))
        self.ramp("a_position", "A POSITION", self.group("SweepOscShape"))
        # the chord: oscillator B, a major chord stacked on the key, through F2
        v.update({"b_unison": 3.0, "b_stack": 3.0, "b_detune": 8.0, "b_route": 1.0, "b_keytrack": 1.0})
        self.ramp("b_level", "B LEVEL", self.group("ChordGain"))
        self.ramp("b_position", "B POSITION", self.group("ChordOscShape"))
        self.notes.append("chord mode not yet read: a major chord")
        # noise, through F1: NOISE SHAPE its colour
        v["noise_route"] = 0.0
        self.ramp("noise_level", "NOISE LEVEL", self.group("NoiseGain"))
        self.ramp("noise_color", "NOISE COLOR", self.group("NoiseShape"), -1.0, 1.0, lambda x: 2 * x - 1)
        # the filters: F1 for noise and sweep, F2 the chord's (low-passes: theRiser's mode not yet read)
        for f, gname, reso in (("f1", "FilterFreq", "FilterReso"), ("f2", "ChordFilterFreq", None)):
            g = self.group(gname)
            v[f"{f}_type"] = 2.0
            v[f"{f}_cutoff"] = hz(g["begin"])
            R("RISE", f"{f.upper()} CUTOFF", g["close"] - g["begin"], g["curve"])   # 0..1 of a log knob: the same share
            if g["lfo"]:
                R("LFO 1", f"{f.upper()} CUTOFF", 0.15)
            if reso:
                self.ramp(f"{f}_reso", f"{f.upper()} RESO", self.group(reso), scale=lambda x: 0.9 * x)
        # where it sits and how loud: offsets from MACRO 8 (held at 1), RISE on to CLOSE
        g = self.group("Pan")
        R("MACRO 8", "PAN", 2 * g["begin"] - 1)
        R("RISE", "PAN", 2 * (g["close"] - g["begin"]), g["curve"])
        g = self.group("MasterGain")
        top = max(g["begin"], g["close"], 1e-3)
        v["level"] = 0.8 * top
        R("MACRO 8", "AMP", g["begin"] / top - 1)
        R("RISE", "AMP", (g["close"] - g["begin"]) / top, g["curve"])
        # the LFO: its rate from BEGIN to CLOSE (0.1-20 Hz)
        g = self.triple("LFORate")
        v["lfo1_rate"] = 0.1 * 200 ** g["begin"]
        R("RISE", "LFO 1 RATE", g["close"] - g["begin"], g["curve"])
        # effects: distortion, then reverb and delay whose wet follows EFFECT MIX
        g = {"begin": self.v[DIST_AT], "close": self.v[DIST_AT + 1], "curve": curve(self.v[DIST_AT + 2])}
        fx = [("DISTORTION", [g["begin"], 0.0, 0.0, 1.0, 0.5, 0.667], 1.0 if max(g["begin"], g["close"]) > 0.02 else 0.0),
              ("REVERB", [0.7, 0.7, 0.4, 0.1, 0.8, 0.2], 0.0), ("DELAY", [0.5, 0.5, 0.45, 0.6, 0.5, 9 / 15], 0.0)]
        slot = 0
        for name, knobs, mix in fx:
            if name == "DISTORTION" and not mix:
                continue
            slot += 1
            v[f"fx{slot}_type"] = float(sc.FX_TYPES.index(name))
            for j, x in enumerate(knobs):
                v[f"fx{slot}_{'abcdef'[j]}"] = x
            if name == "DISTORTION":
                v[f"fx{slot}_mix"] = 1.0
                R("RISE", f"FX {slot} A", g["close"] - g["begin"], g["curve"])
            else:
                e = self.triple("EffectMix")
                v[f"fx{slot}_mix"] = 0.5 * e["begin"]
                R("RISE", f"FX {slot} MIX", 0.5 * (e["close"] - e["begin"]), e["curve"])
        # the drop once the key is let go: filter and pitch fall (theRiser's drop speeds not yet read)
        R("FALL", "F1 CUTOFF", -0.5)
        R("FALL", "PITCH", -0.25)
        self.notes.append("drop speeds, reverb and delay settings, pumper and noise tune not yet read: defaults")
        # the routes into Prism's 64
        if len(self.routes) > sc.ROUTES:
            self.notes.append(f"{len(self.routes) - sc.ROUTES} routes past Prism's {sc.ROUTES} left out")
        for k in range(sc.ROUTES):
            s, d, a, aux, cu = self.routes[k] if k < len(self.routes) else ("OFF", "OFF", 0.0, "OFF", 0.0)
            v[f"mod{k + 1}_source"] = float(sc.P_SOURCES.index(s))
            v[f"mod{k + 1}_dest"] = float(sc.P_DESTS.index(d))
            v[f"mod{k + 1}_amount"] = round(a, 4)
            v[f"mod{k + 1}_aux"] = float(sc.P_SOURCES.index(aux))
            v[f"mod{k + 1}_bipolar"] = 0.0
            v[f"mod{k + 1}_curve"] = round(cu, 4)
        for k, x in list(v.items()):
            v[k] = float(x)
        return self


def convert(path: Path, out: Path, bars: int = 8) -> tuple:
    name = Path(path).stem.split("-", 1)[-1].lstrip("0123456789_").replace("_", " ").strip() or Path(path).stem
    r = Riser(read_tfx(path), name).build(bars)
    out.mkdir(parents=True, exist_ok=True)
    table = out / "tables" / "riser shapes.wav"
    if not table.is_file():
        sc.write_table(table, shape_table(), 2048)
    doc = {"version": 1, "module": "prism", "name": name, "values": r.values,
           "wavetables": {"a": "tables/riser shapes.wav", "b": "tables/riser shapes.wav"},
           "macro_names": [""] * 7 + ["(held at 1)"],
           "converted_from": {"from": "theRiser", "file": Path(path).name, "notes": r.notes}}
    jp = out / f"{name}.json"
    jp.write_text(json.dumps(doc, indent=1))
    return name, jp, r.notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bars", type=int, default=8, choices=sorted(BAR_STEPS), help="how long the rise takes")
    a = ap.parse_args(argv)
    for f in a.files:
        name, jp, notes = convert(f, a.out, a.bars)
        print(f"{name}  ->  {jp}")
        for n in notes:
            print(f"    - {n}")


if __name__ == "__main__":
    main()
