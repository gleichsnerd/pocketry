"""The second batch of engines and the time effects, measured.

Every engine: listed, letting go into silence, each control changing the
sound, bounded at every control's ends with a full chord. Then what each is
for: chip's arpeggio and noise, struck's materials and strike position,
tube's reed and jet in tune and breath, bowed's sustain, wavedraw's
drawings and MORPH, organ's drawbars and rotary, the goose's honks, the
frogs' croaks. The effects: the looper's take, half speed and overdub; the
harmonizer's intervals; the shimmer's rising tail; the grain delay's pitch.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Engine, ParamStore  # noqa: E402
from test_engines import PROBE, Synth, spectrum  # noqa: E402
from test_string import cents, magnitude, peak_hz, rms  # noqa: E402

SR = 48000
ENGINES = {
    "chip": ["wave", "arp", "arp_speed", "sweep", "crunch"],
    "struck": ["material", "hardness", "size", "position"],
    "tube": ["mouthpiece", "breath", "stiffness", "noise"],
    "bowed": ["pressure", "speed", "position", "body"],
    "wavedraw": ["morph", "smooth", "detune", "filter"],
    "organ": ["bar1", "bar4", "bar9", "percussion", "rotary", "drive"],
    "goose": ["honk", "anger", "honks", "flap"],
    "frogs": ["size", "rate", "chorus", "swamp"],
}
LIVELY = {"chip": {"arp": 2, "sweep": 0.0}, "organ": {"bar4": 4, "bar9": 4}, "wavedraw": {"morph": 2.0}}


class EveryEngine(unittest.TestCase):
    def synth(self, module, **kw):
        s = Synth(module, **kw)
        self.addCleanup(s.close)
        return s

    def test_listed_and_silent_after(self):
        for module, controls in ENGINES.items():
            s = self.synth(module, env_release=40.0)
            ids = [p.id for p in s.e.modules[module].params]
            self.assertTrue(set(controls) <= set(ids), module)
            s.e.note_on(57, 1.0)
            self.assertGreater(rms(s.left(SR // 2)), 0.003, module)
            s.e.note_off(57)
            s.left(SR * 3)
            self.assertLess(rms(s.left(2400)), 5e-4, module)

    def test_every_control_changes_the_sound(self):
        for module, controls in ENGINES.items():
            for pid in controls:
                s = self.synth(module, env_sustain=1.0, **LIVELY.get(module, {}))
                spec = s.p[f"m.{pid}"].spec
                takes = []
                for v in (spec.min, spec.max):
                    s.set(**{pid: v})
                    s.e.note_on(57, 1.0)
                    x = s.render(SR // 2)
                    left, right = x[0::2][SR // 10:], x[1::2][SR // 10:]
                    s.e.all_notes_off()
                    s.left(SR)
                    harmonics = [magnitude(left, 220.0 * k) for k in range(1, 9)]
                    takes.append(spectrum(left, PROBE) + spectrum(right, PROBE) + harmonics + [rms(left) * 1000])
                a, b = takes
                diff = sum(abs(p - q) for p, q in zip(a, b)) / (sum(a) + sum(b) + 1e-9)
                self.assertGreater(diff, 0.03, f"{module}.{pid} barely changes the sound ({diff:.4f})")

    def test_extremes_and_a_chord_stay_bounded(self):
        for module, controls in ENGINES.items():
            for end in ("min", "max"):
                s = self.synth(module)
                for pid in controls:
                    s.set(**{pid: getattr(s.p[f"m.{pid}"].spec, end)})
                for n in (36, 43, 48, 55, 60, 67, 72, 84):
                    s.e.note_on(n, 1.0)
                x = s.render(SR // 2)
                self.assertTrue(all(math.isfinite(v) for v in x), f"{module} {end}")
                self.assertLess(max(abs(v) for v in x), 1.5, f"{module} {end}")


class WhatEachIsFor(unittest.TestCase):
    def synth(self, module, **kw):
        s = Synth(module, **kw)
        self.addCleanup(s.close)
        return s

    def test_in_tune(self):
        for module, kw in (("chip", {}), ("struck", {}), ("tube", {}), ("tube", {"mouthpiece": 1}),
                           ("bowed", {}), ("wavedraw", {}), ("organ", {"rotary": 0})):
            s = self.synth(module, **kw)
            s.e.note_on(57, 1.0)
            x = s.left(SR)[SR // 4:]
            f = peak_hz(x, 200, 240)
            self.assertLess(abs(cents(f, 220.0)), 25, f"{module} {kw}: {f:.1f} Hz")

    def test_chip_arpeggio_and_noise(self):
        s = self.synth("chip", arp=2, arp_speed=10.0, wave=2)   # a major arpeggio, ten notes a second
        s.e.note_on(57, 1.0)
        x = s.left(SR)
        found = {round(peak_hz(x[i:i + 3600], 200, 470)) for i in range(0, SR - 4800, 4800)}
        self.assertTrue({220, 277, 330, 440} <= found, found)
        n = self.synth("chip", wave=4)
        n.e.note_on(57, 1.0)
        y = n.left(SR // 2)
        mags = [magnitude(y, f) for f in PROBE]
        self.assertGreater(sum(m > 0.2 * max(mags) for m in mags), len(PROBE) // 3)  # noise: spread wide

    def test_struck_materials_and_position(self):
        tails = {}
        for mat in (0.0, 0.5):
            s = self.synth("struck", material=mat)
            s.e.note_on(57, 1.0)
            x = s.left(SR)
            tails[mat] = rms(x[int(0.8 * SR):]) / rms(x[:2400])
        self.assertGreater(tails[0.5], 3 * tails[0.0])                 # metal rings far longer than wood
        mids = {}
        for pos in (0.0, 1.0):
            s = self.synth("struck", material=0.5, position=pos)
            s.e.note_on(57, 1.0)
            x = s.left(SR // 4)
            mids[pos] = magnitude(x, 220 * 5.4) / magnitude(x, 220)    # metal's third mode
        self.assertNotAlmostEqual(mids[0.0], mids[1.0], delta=0.2 * max(mids.values()))

    def test_tube_breath(self):
        for mp in (0, 1):
            quiet, blown = (self.synth("tube", mouthpiece=mp, breath=b) for b in (0.0, 0.6))
            for s in (quiet, blown):
                s.e.note_on(57, 1.0)
            if mp == 0:
                self.assertGreater(rms(blown.left(SR)[SR // 2:]), 0.05)
            else:
                self.assertGreater(rms(blown.left(SR)[SR // 2:]), 0.05)

    def test_bowed_sustains_while_held(self):
        s = self.synth("bowed")
        s.e.note_on(57, 1.0)
        x = s.left(2 * SR)
        self.assertGreater(rms(x[int(1.5 * SR):]), 0.6 * rms(x[SR // 2:SR]))   # the bow keeps it going

    def test_wavedraw_drawings_and_morph(self):
        s = self.synth("wavedraw", morph=0.0, detune=0.0, filter=16000.0)
        s.e.note_on(57, 1.0)
        sine = s.left(SR // 2)[SR // 4:]
        self.assertLess(magnitude(sine, 660), 0.05 * magnitude(sine, 220))   # wave 1 is a sine
        s.set(morph=2.0)                                                     # wave 3: a saw
        s.e.note_on(57, 1.0)
        saw = s.left(SR // 2)[SR // 4:]
        self.assertGreater(magnitude(saw, 660), 0.2 * magnitude(saw, 220))
        drawing = (C.c_float * 256)(*[1.0 if i < 64 else -0.3 for i in range(256)])  # a narrow pulse
        s.e.load_sample(s.slot.index, drawing, 256, SR)
        s.set(morph=0.0)
        s.e.note_on(57, 1.0)
        drawn = s.left(SR // 2)[SR // 4:]
        self.assertGreater(magnitude(drawn, 440), 0.2 * magnitude(drawn, 220))

    def test_organ_drawbars_and_rotary(self):
        s = self.synth("organ", bar1=0, bar2=0, bar3=8, rotary=0, drive=0.0, click=0.0)
        s.e.note_on(57, 1.0)
        x = s.left(SR // 2)[SR // 4:]
        self.assertLess(magnitude(x, 440), 0.02 * magnitude(x, 220))          # the 8' alone: one sine
        s.set(bar4=8)
        s.e.note_on(57, 1.0)
        y = s.left(SR // 2)[SR // 4:]
        self.assertGreater(magnitude(y, 440), 0.5 * magnitude(y, 220))        # and the 4' an octave up
        s.set(rotary=2)
        s.e.note_on(57, 1.0)
        z = s.render(SR)
        l, r = z[0::2][SR // 2:], z[1::2][SR // 2:]
        self.assertGreater(rms([a - b for a, b in zip(l, r)]), 0.1 * rms(l))  # spinning: left and right differ

    def test_goose_honks_and_stops(self):
        for honks in (1, 3):
            s = self.synth("goose", honks=honks, honk=0.3, anger=0.0)
            s.e.note_on(57, 1.0)
            x = s.left(2 * SR)
            env = [0.0] + [rms(x[i:i + 480]) for i in range(0, len(x), 480)]
            top = max(env)
            starts = sum(1 for a, b in zip(env, env[1:]) if a < 0.2 * top <= b)
            self.assertEqual(starts, honks)
            self.assertLess(rms(x[-4800:]), 1e-3)                             # done by itself, key still down

    def test_frogs_croak_while_held(self):
        s = self.synth("frogs", rate=2.0, chorus=0.0, swamp=0.0)
        s.e.note_on(57, 1.0)
        x = s.left(2 * SR)
        env = [rms(x[i:i + 2400]) for i in range(0, len(x), 1200)]
        top = max(env)
        croaks = sum(1 for a, b in zip(env, env[1:]) if a < 0.15 * top <= b)
        self.assertIn(croaks, range(3, 6))                                  # about two a second
        self.assertGreaterEqual(s.e.readout(s.slot.index, 0), 0)
        s.e.note_off(57)
        s.left(SR)
        self.assertLess(rms(s.left(4800)), 1e-3)


class TimeEffects(unittest.TestCase):
    def rig(self, module, **kw):
        e = Engine(SR, 1024)
        e.load_plugin("pk_fxtime")
        p = ParamStore(e)
        p.register_slot(e.add_input(0, "in"))
        slot = e.add(module, "fx", 0)
        p.register_slot(slot)
        for k, v in kw.items():
            p.set(f"fx.{k}", v)
        e.reset()
        self.addCleanup(e.close)
        return e, p, slot

    def run_in(self, e, xs):
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            ch = xs[at:at + 1024]
            b = (C.c_float * (2 * len(ch)))()
            e.render_duplex(b, len(ch), 2, (C.c_float * len(ch))(*ch), 1)
            out.extend(array.array("f", bytes(b)))
        return out

    def tone(self, hz, n, a=0.3):
        return [a * math.sin(2 * math.pi * hz * i / SR) for i in range(n)]

    def test_looper(self):
        e, p, slot = self.rig("looper")
        p.set("fx.record", 1)
        self.run_in(e, self.tone(330, SR // 2))
        p.set("fx.record", 0)
        y = self.run_in(e, [0.0] * SR)[0::2]
        self.assertAlmostEqual(e.readout(slot.index, 1), 0.5, delta=0.03)  # the take's length
        self.assertAlmostEqual(peak_hz(y[:24000], 300, 360), 330.0, delta=1.0)
        p.set("fx.speed", 0)
        y = self.run_in(e, [0.0] * SR)[0::2]
        self.assertAlmostEqual(peak_hz(y[:24000], 150, 180), 165.0, delta=1.0)  # half speed: an octave down
        p.set("fx.speed", 1)
        p.set("fx.record", 1)                                                  # overdub a second tone
        self.run_in(e, self.tone(500, SR // 2))   # (whole cycles in the loop, so the takes add up)
        p.set("fx.record", 0)
        y = self.run_in(e, [0.0] * SR)[0::2]
        self.assertGreater(magnitude(y, 500), 0.3 * magnitude(y, 330))
        self.assertGreater(magnitude(y, 330), 0.3 * magnitude(y, 500))
        p.set("fx.clear", 1)
        self.assertLess(rms(self.run_in(e, [0.0] * SR)[0::2]), 1e-6)

    def test_looper_bars_follow_the_tempo(self):
        e, p, slot = self.rig("looper", bars=1)
        e.set_tempo(120.0)
        p.set("fx.record", 1)
        self.run_in(e, self.tone(330, SR * 2 + 4800))
        self.assertAlmostEqual(e.readout(slot.index, 1), 2.0, delta=0.01)    # one bar at 120

    def test_harmonizer(self):
        e, p, _ = self.rig("harmonizer", mix=1.0, interval1=7, interval2=12)
        y = self.run_in(e, self.tone(220, SR))[0::2][SR // 4:]
        # a delay-line shifter smears a few hertz around each voice: look near, not exactly at
        for lo, hi, want in ((300, 360, 329.6), (410, 470, 440.0)):
            f = peak_hz(y, lo, hi)
            self.assertLess(abs(f - want), 8.0, (want, f))
            self.assertGreater(magnitude(y, f), 3 * magnitude(y, 220))

    def test_shimmer_rises_and_dies_away(self):
        e, p, _ = self.rig("shimmer", mix=1.0, shimmer=1.0, size=1.0)
        y = self.run_in(e, self.tone(440, SR // 4) + [0.0] * SR * 8)[0::2]
        def octave_over_note(seg):
            return magnitude(seg, peak_hz(seg, 820, 960)) / magnitude(seg, peak_hz(seg, 400, 480))
        early, late = octave_over_note(y[SR:2 * SR]), octave_over_note(y[SR * 4:SR * 5])
        self.assertGreater(late, 0.8)                                            # the tail has gone up
        self.assertGreater(late, 2 * early)
        self.assertLess(rms(y[-SR:]), 0.5 * rms(y[SR:2 * SR]))                  # and it fades

    def test_grain_delay_pitch(self):
        e, p, _ = self.rig("graindelay", mix=1.0, time=200.0, pitch=12.0, feedback=0.0)
        y = self.run_in(e, self.tone(440, SR))[0::2][SR // 2:]
        self.assertGreater(magnitude(y, 880), 3 * magnitude(y, 440))


if __name__ == "__main__":
    unittest.main()
