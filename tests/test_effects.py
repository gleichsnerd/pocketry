"""The new effects, measured through the input: strip EQ (flat is bit-exact,
each band where it should be), the compressor's curve and timing, drive's
three shapes, and the limiter holding a ceiling with its lookahead.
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
from test_string import magnitude  # noqa: E402

SR = 48000


class Rig:
    def __init__(self, *modules, strip=False):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_fx")
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))
        self.slots = {}
        for m in modules:
            slot = self.e.add(m, m, 0)
            self.slots[m] = slot
            self.p.register_slot(slot)
        if strip:
            self.p.register_slot(self.e.add_strip(0, "ch"))

    def set(self, **values):
        for k, v in values.items():
            self.p.set(k.replace("__", "."), v)
        self.e.reset()

    def run(self, xs):
        """Mono input through the chain; returns the left output."""
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            chunk = xs[at:at + 1024]
            inp = (C.c_float * len(chunk))(*chunk)
            buf = (C.c_float * (2 * len(chunk)))()
            self.e.render_duplex(buf, len(chunk), 2, inp, 1)
            out.extend(array.array("f", bytes(buf))[0::2])
        return out

    def close(self):
        self.e.close()


def sine(hz, seconds=0.5, amp=0.1):
    return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(int(seconds * SR))]


def peak(xs):
    return max(abs(x) for x in xs)


def db(a, b):
    return 20 * math.log10(a / b)


class EqTests(unittest.TestCase):
    def setUp(self):
        self.r = Rig(strip=True)

    def tearDown(self):
        self.r.close()

    def gain_at(self, hz):
        x = sine(hz)
        y = self.r.run(x)
        return db(magnitude(y[SR // 10:], hz), magnitude(x[SR // 10:], hz))

    def test_flat_is_untouched(self):
        x = sine(1000)
        self.assertEqual(list(self.r.run(x)), list(array.array("f", x)))

    def test_each_band(self):
        self.r.set(ch__eq_low=12.0)
        self.assertAlmostEqual(self.gain_at(40), 12.0, delta=0.7)
        self.assertAlmostEqual(self.gain_at(2000), 0.0, delta=0.3)
        self.r.set(ch__eq_low=0.0, ch__eq_mid=-9.0, ch__eq_freq=1000.0)
        self.assertAlmostEqual(self.gain_at(1000), -9.0, delta=0.3)
        self.assertAlmostEqual(self.gain_at(100), 0.0, delta=0.5)
        self.r.set(ch__eq_mid=0.0, ch__eq_high=6.0)
        self.assertAlmostEqual(self.gain_at(16000), 6.0, delta=0.5)
        self.assertAlmostEqual(self.gain_at(200), 0.0, delta=0.3)


class CompTests(unittest.TestCase):
    def setUp(self):
        self.r = Rig("comp")

    def tearDown(self):
        self.r.close()

    def test_the_curve(self):
        """A sine peaking at -6 dBFS, threshold -18, ratio 4: 12 dB over
        becomes 3 dB over, so it peaks at -15."""
        self.r.set(comp__threshold=-18.0, comp__ratio=4.0, comp__attack=1.0, comp__release=500.0)
        y = self.r.run(sine(200, 1.0, amp=10 ** (-6 / 20)))
        self.assertAlmostEqual(20 * math.log10(peak(y[SR // 2:])), -15.0, delta=0.3)
        self.assertAlmostEqual(self.r.e.readout(self.r.slots["comp"].index, 0), -9.0, delta=0.4)

    def test_below_the_knee_it_does_nothing(self):
        self.r.set(comp__threshold=-6.0)
        x = sine(200, 0.3, amp=10 ** (-20 / 20))
        y = self.r.run(x)
        self.assertLess(max(abs(a - b) for a, b in zip(x[2000:], y[2000:])), 1e-6)

    def test_makeup_and_mix(self):
        self.r.set(comp__threshold=0.0, comp__makeup=6.0, comp__mix=0.5)
        x = sine(200, 0.3, amp=0.1)
        y = self.r.run(x)
        self.assertAlmostEqual(peak(y[4000:]) / 0.1, 0.5 + 0.5 * 10 ** (6 / 20), delta=0.01)

    def test_attack_time(self):
        """A step from quiet to loud: the reduction reaches most of its 9 dB
        after a few attack times, not at once."""
        self.r.set(comp__threshold=-18.0, comp__ratio=4.0, comp__attack=20.0)
        quiet, loud = [0.0] * 4800, [10 ** (-6 / 20)] * 9600
        y = self.r.run(quiet + loud)
        early = 20 * math.log10(abs(y[4800 + 48]) / loud[0])     # 1 ms in
        late = 20 * math.log10(abs(y[4800 + 9000]) / loud[0])    # 187 ms in
        self.assertGreater(early, -1.0)
        self.assertAlmostEqual(late, -9.0, delta=0.3)


class DriveTests(unittest.TestCase):
    def setUp(self):
        self.r = Rig("drive")

    def tearDown(self):
        self.r.close()

    def test_shapes(self):
        x = sine(100, 0.3, amp=0.5)
        self.r.set(drive__drive=24.0, drive__shape=1, drive__level=-6.0206, drive__tone=16000.0)
        hard = self.r.run(x)
        self.assertAlmostEqual(peak(hard[2000:]), 0.5, delta=0.03)      # clipped at full scale, then -6 dB
        self.r.set(drive__shape=0)
        soft = self.r.run(x)
        self.assertLess(peak(soft[2000:]), 1.0)
        self.assertGreater(magnitude(soft[2000:], 300), 0.05 * magnitude(soft[2000:], 100))  # odd harmonics
        self.r.set(drive__shape=2, drive__level=-12.0)
        fold = self.r.run(x)
        self.assertLessEqual(peak(fold[2000:]), 10 ** (-12 / 20) + 1e-3)

    def test_mix_zero_is_dry(self):
        self.r.set(drive__mix=0.0)
        x = sine(300, 0.2, amp=0.2)
        y = self.r.run(x)
        self.assertLess(max(abs(a - b) for a, b in zip(x, y)), 1e-6)


class LimiterTests(unittest.TestCase):
    def setUp(self):
        self.r = Rig("limiter")

    def tearDown(self):
        self.r.close()

    def test_holds_the_ceiling(self):
        rng = random.Random(3)
        x = [rng.uniform(-1, 1) * (1.4 if (i // 3000) % 2 else 0.2) for i in range(SR)]
        self.r.set(limiter__ceiling=-3.0)
        y = self.r.run(x)
        self.assertLessEqual(peak(y), 10 ** (-3 / 20) + 1e-4)
        self.assertLess(self.r.e.readout(self.r.slots["limiter"].index, 0), 0.0)

    def test_quiet_passes_delayed_and_untouched(self):
        self.r.set(limiter__lookahead=1.5)
        x = sine(440, 0.2, amp=0.3)
        y = self.r.run(x)
        la = int(1.5 * 0.001 * SR)
        self.assertLess(max(abs(y[i + la - 1] - x[i]) for i in range(len(x) - la)), 1e-6)

    def test_a_single_spike_is_ramped_not_stepped(self):
        x = [0.1] * 2000 + [2.0] + [0.1] * 2000
        self.r.set(limiter__ceiling=-1.0)
        y = self.r.run(x)
        self.assertLessEqual(peak(y), 10 ** (-1 / 20) + 1e-4)
        steps = [abs(y[i + 1] - y[i]) for i in range(1500, 2060) if abs(y[i + 1]) < 0.2 and abs(y[i]) < 0.2]
        self.assertLess(max(steps), 0.01)   # the gain on the quiet part around it moves smoothly


if __name__ == "__main__":
    unittest.main()
