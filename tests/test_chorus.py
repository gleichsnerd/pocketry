"""The chorus: MIX 0 untouched, a mono sound made wide (left and right
differ, both as loud as the dry), DEPTH 0 a still copy (the sides alike),
DEPTH spreading a tone's spectrum, every setting's extremes bounded.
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
from test_string import magnitude, rms  # noqa: E402

SR = 48000


class Chorus(unittest.TestCase):
    def rig(self, **kw):
        e = Engine(SR, 1024)
        e.load_plugin("pk_fx")
        p = ParamStore(e)
        p.register_slot(e.add_input(0, "in"))
        p.register_slot(e.add("chorus", "ch", 0))
        for k, v in kw.items():
            p.set(f"ch.{k}", v)
        e.reset()
        self.addCleanup(e.close)
        return e

    def run_in(self, e, xs):
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            ch = xs[at:at + 1024]
            b = (C.c_float * (2 * len(ch)))()
            e.render_duplex(b, len(ch), 2, (C.c_float * len(ch))(*ch), 1)
            out.extend(array.array("f", bytes(b)))
        return out[0::2], out[1::2]

    tone = [0.3 * math.sin(2 * math.pi * 1000 * i / SR) for i in range(SR)]

    def test_dry_wide_still(self):
        l, r = self.run_in(self.rig(mix=0.0), self.tone)
        self.assertLess(max(abs(a - b) for a, b in zip(l, self.tone)), 1e-6)
        l, r = self.run_in(self.rig(mix=0.5, depth=0.7, voices=2), self.tone)
        l, r = l[SR // 4:], r[SR // 4:]
        self.assertGreater(rms([a - b for a, b in zip(l, r)]), 0.1 * rms(l))
        self.assertGreater(rms(l), 0.5 * rms(self.tone))
        l, r = self.run_in(self.rig(mix=1.0, depth=0.0, voices=1), self.tone)
        self.assertLess(rms([a - b for a, b in zip(l[SR // 4:], r[SR // 4:])]), 1e-4)

    def test_depth_spreads_a_tone(self):
        def spread(depth):
            l, _ = self.run_in(self.rig(mix=1.0, depth=depth, voices=1, rate=2.0), self.tone)
            x = l[SR // 4:]
            return sum(magnitude(x, f) for f in (985, 990, 1010, 1015)) / magnitude(x, 1000)
        self.assertGreater(spread(1.0), 3 * spread(0.0) + 0.01)

    def test_extremes_bounded(self):
        for kw in ({"rate": 0.05, "depth": 1.0, "voices": 3, "mix": 1.0}, {"rate": 5.0, "depth": 1.0, "voices": 1, "mix": 1.0}):
            l, r = self.run_in(self.rig(**kw), self.tone)
            self.assertTrue(all(math.isfinite(v) and abs(v) < 1.0 for v in list(l) + list(r)))


if __name__ == "__main__":
    unittest.main()
