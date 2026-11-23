"""The character effects, measured through the input: listed with their
controls, every control changes what comes out, bounded and finite at both
ends of every control, and what each is for: cwo shifts by Hz, fazer's
notches, grid/mother/spring ring on after the sound, mother's gate, nitro
opening with level, phone's narrow band, punch's thump, terminal's steps.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import random
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Engine, ParamStore  # noqa: E402
from test_string import magnitude, peak_hz, rms  # noqa: E402

SR = 48000
EFFECTS = {
    "cwo": ["frequency", "delay", "feedback", "sideband"],
    "fazer": ["frequency", "feedback", "speed", "depth"],
    "grid": ["x_size", "y_size", "z_feedback", "mix"],
    "mother": ["distance", "gate", "color", "mix"],
    "nitro": ["frequency", "follow", "feedback", "frequency2"],
    "phone": ["tone", "gsm", "baud", "telemetry"],
    "punch": ["frequency", "punch", "rounds", "power"],
    "spring": ["tone", "turns", "damping", "mix"],
    "terminal": ["rate", "bits", "model", "mix"],
}
PROBE = [60 * 2 ** (k / 3) for k in range(24)]


def program():
    """Something with hits, tones and noise in it, then silence."""
    rng = random.Random(9)
    out = []
    for i in range(SR):
        t = i / SR
        beat = (i % 12000) / SR
        hit = 0.6 * math.exp(-beat * 30) * math.sin(2 * math.pi * 90 * beat)
        tone = 0.15 * math.sin(2 * math.pi * 440 * t) + 0.08 * math.sin(2 * math.pi * 1320 * t)
        out.append(hit + tone + 0.05 * rng.uniform(-1, 1) if i < SR * 3 // 4 else 0.0)
    return out


class Fx:
    def __init__(self, module, **params):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_fxbox")
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))
        self.p.register_slot(self.e.add(module, "fx", 0))
        self.set(**params)

    def set(self, **params):
        for k, v in params.items():
            self.p.set(f"fx.{k}", v)
        self.e.reset()

    def run(self, xs):
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            chunk = xs[at:at + 1024]
            buf = (C.c_float * (2 * len(chunk)))()
            self.e.render_duplex(buf, len(chunk), 2, (C.c_float * len(chunk))(*chunk), 1)
            out.extend(array.array("f", bytes(buf)))
        return out

    def close(self):
        self.e.close()


class EveryEffect(unittest.TestCase):
    def fx(self, module, **params):
        f = Fx(module, **params)
        self.addCleanup(f.close)
        return f

    def test_listed(self):
        e = Engine(SR, 1024)
        names = e.load_plugin("pk_fxbox")
        self.assertEqual(names, list(EFFECTS))
        for module, controls in EFFECTS.items():
            self.assertEqual([p.id for p in e.modules[module].params], controls)
        e.close()

    def test_every_control_changes_it_and_both_ends_are_bounded(self):
        x = program()
        for module, controls in EFFECTS.items():
            for pid in controls:
                f = self.fx(module, **({"mix": 1.0} if "mix" in controls and pid != "mix" else {}))  # hear it all
                spec = f.p[f"fx.{pid}"].spec
                takes = []
                for v in (spec.min, spec.max):
                    f.set(**{pid: v})
                    y = f.run(x)
                    self.assertTrue(all(math.isfinite(s) for s in y), f"{module}.{pid}={v}")
                    self.assertLess(max(abs(s) for s in y), 2.0, f"{module}.{pid}={v}")
                    left = y[0::2]
                    takes.append([magnitude(left[:SR // 2], hz) for hz in PROBE] + [rms(left) * 100, rms(left[-SR // 4:]) * 100])
                a, b = takes
                diff = sum(abs(p - q) for p, q in zip(a, b)) / (sum(a) + sum(b) + 1e-9)
                tail = abs(a[-1] - b[-1]) / (a[-1] + b[-1] + 1e-9)  # what rings on after the sound stops
                self.assertTrue(diff > 0.02 or tail > 0.3, f"{module}.{pid} barely changes the sound ({diff:.4f})")


class WhatEachDoes(unittest.TestCase):
    def fx(self, module, **params):
        f = Fx(module, **params)
        self.addCleanup(f.close)
        return f

    def sine(self, hz, seconds=0.5, amp=0.3):
        return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(int(seconds * SR))]

    def test_cwo_shifts_by_hertz(self):
        for sb, want in ((1.0, 600.0), (-1.0, 280.0)):
            y = self.fx("cwo", frequency=160.0, feedback=0.0, sideband=sb).run(self.sine(440))[0::2][4800:]
            self.assertAlmostEqual(peak_hz(y, 200, 700), want, delta=4.0)
            self.assertLess(magnitude(y, 880 - want), 0.1 * magnitude(y, want))  # the other side is gone

    def test_fazer_notches(self):
        rng = random.Random(1)
        noise = [rng.uniform(-0.3, 0.3) for _ in range(SR // 2)]
        y = self.fx("fazer", frequency=1000.0, depth=0.0, feedback=0.0).run(noise)[0::2][4800:]
        mags = [magnitude(y, f) for f in range(200, 6000, 50)]
        self.assertLess(min(mags), 0.2 * (sum(mags) / len(mags)))

    def test_rooms_ring_on(self):
        for module in ("grid", "mother", "spring"):
            y = self.fx(module, mix=1.0).run(program())[0::2]
            self.assertGreater(rms(y[SR * 3 // 4 + 2400:SR * 3 // 4 + 7200]), 0.003, module)

    def test_mother_gate_shuts(self):
        open_ = self.fx("mother", mix=1.0, gate=0.0, distance=1.0).run(program())[0::2]
        shut = self.fx("mother", mix=1.0, gate=1.0, distance=1.0).run(program())[0::2]
        tail = slice(SR * 3 // 4 + 9600, SR)
        self.assertLess(rms(shut[tail]), 0.1 * rms(open_[tail]))

    def test_nitro_opens_with_level(self):
        quiet = self.fx("nitro", frequency=300.0, follow=1.0, feedback=0.0).run(self.sine(1200, amp=0.02))[0::2][4800:]
        loud = self.fx("nitro", frequency=300.0, follow=1.0, feedback=0.0).run(self.sine(1200, amp=0.5))[0::2][4800:]
        self.assertGreater(rms(loud) / 0.5, 3 * rms(quiet) / 0.02)

    def test_phone_is_narrow(self):
        f = self.fx("phone", gsm=0.0, baud=0.0)
        for hz, inside in ((100, False), (1000, True), (9000, False)):
            y = f.run(self.sine(hz))[0::2][4800:]
            ratio = rms(y) / rms(self.sine(hz))
            self.assertTrue(ratio > 0.5 if inside else ratio < 0.15, (hz, ratio))

    def test_punch_thumps(self):
        plain = self.fx("punch", punch=0.0).run(program())[0::2][:SR // 2]
        hit = self.fx("punch", punch=1.0, frequency=90.0).run(program())[0::2][:SR // 2]
        self.assertGreater(magnitude(hit, 90), 1.5 * magnitude(plain, 90))

    def test_terminal_steps(self):
        y = self.fx("terminal", bits=3, rate=0.0, mix=1.0).run(self.sine(200))[0::2][2400:]
        self.assertLessEqual(len(set(round(v, 5) for v in y)), 9)
        dry = self.fx("terminal", mix=0.0).run(self.sine(200))[0::2]
        self.assertLess(max(abs(a - b) for a, b in zip(dry, self.sine(200))), 1e-6)


if __name__ == "__main__":
    unittest.main()
