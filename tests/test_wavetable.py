"""The wavetable engine: in tune, POSITION going sine, triangle, saw,
square, pulse in the built-in table (their harmonics measured), no
aliasing at the top of the keyboard, UNISON widening and DETUNE spreading
it, WARP leaning the shape, the factory tables loading with the frame size
from their files, a bad buffer refused, kept with the project, and the view.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import WavetableView, factory_tables  # noqa: E402
from pocketry.audio.host.wavetables import FACTORY, frame_length  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import cents, magnitude, peak_hz, rms  # noqa: E402

SR = 48000


class Wavetable(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_wavetable")
        self.audio.add("wavetable", "wt")
        self.idx = self.audio.engine.slot("wt").index
        self.p = self.audio.params

    def play(self, note=57, n=SR // 2):
        self.audio.engine.note_on(note, 1.0, slot=self.idx)
        buf = (C.c_float * (2 * n))()
        self.audio.engine.render_f32(buf, n)
        self.audio.engine.all_notes_off()
        tail = (C.c_float * (2 * SR))()
        self.audio.engine.render_f32(tail, SR)
        x = array.array("f", bytes(buf))
        return x[0::2][n // 4:], x[1::2][n // 4:]

    def harmonics(self, x, k=6):
        h = [magnitude(x, 220.0 * i) for i in range(1, k + 1)]
        return [v / h[0] for v in h]

    def test_position_through_the_built_in_table(self):
        self.p.set("wt.position", 0.0)
        x, _ = self.play()
        self.assertLess(abs(cents(peak_hz(x, 200, 240), 220.0)), 3)
        self.assertLess(max(self.harmonics(x)[1:]), 0.01)                        # a sine
        self.p.set("wt.position", 0.25)
        tri = self.harmonics(self.play()[0])
        self.assertAlmostEqual(tri[2], 1 / 9, delta=0.02)                         # triangle: 1/n^2, odd only
        self.assertLess(tri[1], 0.02)
        self.p.set("wt.position", 0.5)
        saw = self.harmonics(self.play()[0])
        self.assertAlmostEqual(saw[1], 1 / 2, delta=0.05)                         # saw: 1/n, all
        self.assertAlmostEqual(saw[2], 1 / 3, delta=0.05)
        self.p.set("wt.position", 0.75)
        sq = self.harmonics(self.play()[0])
        self.assertAlmostEqual(sq[2], 1 / 3, delta=0.05)                          # square: 1/n, odd only
        self.assertLess(sq[1], 0.03)

    def test_no_aliasing_at_the_top(self):
        self.p.set("wt.position", 0.5)                                            # a saw: harmonics everywhere
        x, _ = self.play(note=103)                                                # G7, 3136 Hz
        main = magnitude(x, 3135.96)
        stray = max(magnitude(x, f) for f in range(500, 3000, 97))
        self.assertLess(stray, 0.01 * main)

    def test_unison_detune_warp(self):
        self.p.set("wt.position", 0.5)
        l1, r1 = self.play()
        self.assertLess(rms([a - b for a, b in zip(l1, r1)]), 1e-6)              # one copy: centred
        self.p.set("wt.unison", 5)
        self.p.set("wt.detune", 25.0)
        l5, r5 = self.play()
        self.assertGreater(rms([a - b for a, b in zip(l5, r5)]), 0.1 * rms(l5))  # spread wide
        self.p.set("wt.unison", 1)
        self.p.set("wt.position", 0.0)
        self.p.set("wt.warp", 0.8)
        self.assertGreater(self.harmonics(self.play()[0])[1], 0.05)              # a bent sine gains harmonics

    def test_factory_tables_and_project(self):
        names = factory_tables()
        self.assertGreaterEqual(len(names), 3)
        for name in names:
            cycle, frames = {"Squeeze": (1024, 32), "Strands": (256, 100)}.get(name, (256, 64))
            self.assertEqual(frame_length(FACTORY / f"{name}.wav"), cycle)
            self.assertEqual(self.audio.load_wavetable("wt", name), frames)
            self.assertEqual(int(self.audio.engine.readout(self.idx, 2)), frames)
            self.assertGreater(rms(self.play()[0]), 0.02, name)
        stored = self.audio._dump_wavetables()
        self.assertEqual(stored, {"wt": names[-1]})                               # a factory table by its name
        self.audio.wavetables.clear()
        self.audio._load_wavetables(stored)
        self.assertEqual(Path(self.audio.wavetables["wt"]).stem, names[-1])
        bad = (C.c_float * 4)(1.0, 2.0, 3.0, 4.0)
        with self.assertRaises(Exception):
            self.audio.engine.load_sample(self.idx, bad, 4, SR)

    def test_view(self):
        self.app.push(Screen(WavetableView("wt")))
        self.draw()
        before = self.app.top.stats.get("painted", 0)
        self.p.set("wt.position", 0.6)
        self.play()
        self.draw()
        self.assertGreater(self.app.top.stats.get("painted", 0), before)


if __name__ == "__main__":
    unittest.main()
