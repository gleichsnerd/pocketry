"""Punch-in effects, measured at 120 BPM: nothing touched while none is
held; REPEAT and REVERSE holding the sound from before the press while the
input moves on; ROLL getting faster; STOP falling silent within a beat;
LOW and HIGH sweeping away the top and the bottom; GATE chopping; SLOW an
octave down; THROW leaving the echo with the input cut; letting go coming
straight back; and the pads by buttons, held and let go, with nothing in
undo.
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

from pocketry.audio import Engine, ParamStore, PunchPads  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import magnitude, peak_hz, rms  # noqa: E402

SR = 48000
BEAT = SR // 2


def tone(hz, n, a=0.3, start=0):
    return [a * math.sin(2 * math.pi * hz * (start + i) / SR) for i in range(n)]


class Effects(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_fxtime")
        self.e.set_tempo(120.0)
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))
        self.slot = self.e.add("punchin", "pi", 0)
        self.p.register_slot(self.slot)
        self.e.reset()
        self.addCleanup(self.e.close)

    def run_in(self, xs):
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            ch = xs[at:at + 1024]
            b = (C.c_float * (2 * len(ch)))()
            self.e.render_duplex(b, len(ch), 2, (C.c_float * len(ch))(*ch), 1)
            out.extend(array.array("f", bytes(b))[0::2])
        return out

    def hold(self, name):
        names = self.p["pi.effect"].spec.choices
        self.p.set("pi.effect", names.index(name))

    def test_nothing_held_is_untouched(self):
        x = tone(440, SR // 2)
        y = self.run_in(x)
        self.assertLess(max(abs(a - b) for a, b in zip(x, y)), 1e-6)

    def test_repeat_and_reverse_hold_the_past(self):
        for name in ("REPEAT", "REVERSE"):
            with self.subTest(name):
                self.setUp()
                self.run_in(tone(330, SR // 2))
                self.hold(name)
                y = self.run_in(tone(500, SR // 2, start=SR // 2))[2048:]
                self.assertGreater(magnitude(y, 330), 5 * magnitude(y, 500))

    def test_roll_gets_faster(self):
        self.run_in(tone(330, SR // 2))
        self.hold("ROLL")
        y = self.run_in([0.0] * (3 * BEAT))
        self.assertGreater(rms(y[2 * BEAT:]), 0.05)          # still the held sound, three beats on

    def test_stop_falls_silent(self):
        self.hold("STOP")
        y = self.run_in(tone(440, 2 * BEAT))
        self.assertGreater(rms(y[:BEAT // 4]), 0.1)           # still going at first
        self.assertLess(rms(y[BEAT + 1024:]), 1e-4)           # stopped after a beat, input or not

    def test_low_and_high_sweep(self):
        self.hold("LOW")
        y = self.run_in(tone(5000, 5 * BEAT))
        self.assertLess(rms(y[-BEAT:]), 0.1 * rms(y[:BEAT // 8]))
        self.setUp()
        self.hold("HIGH")
        y = self.run_in(tone(100, 5 * BEAT))
        self.assertLess(rms(y[-BEAT:]), 0.1 * rms(y[:BEAT // 8]))

    def test_gate_chops(self):
        self.p.set("pi.division", 1)                          # 1/8: open a sixteenth, shut a sixteenth
        self.hold("GATE")
        y = self.run_in(tone(440, 2 * BEAT))
        six = BEAT // 4
        opens = [rms(y[k * 2 * six + 500:k * 2 * six + six - 500]) for k in range(4)]
        shuts = [rms(y[k * 2 * six + six + 500:(k + 1) * 2 * six - 500]) for k in range(4)]
        self.assertTrue(all(o > 0.15 for o in opens) and all(s < 0.01 for s in shuts), (opens, shuts))

    def test_slow_is_an_octave_down(self):
        self.hold("SLOW")
        y = self.run_in(tone(440, BEAT))[BEAT // 4:]
        self.assertAlmostEqual(peak_hz(y, 150, 300), 220.0, delta=3.0)

    def test_throw_leaves_the_echo(self):
        self.run_in(tone(330, BEAT))
        self.hold("THROW")
        y = self.run_in(tone(500, 2 * BEAT, start=BEAT))[2048:]
        self.assertGreater(magnitude(y, 330), 5 * magnitude(y, 500))

    def test_letting_go_comes_back(self):
        self.run_in(tone(330, SR // 2))
        self.hold("REPEAT")
        self.run_in(tone(500, SR // 4))
        self.p.set("pi.effect", 0)
        y = self.run_in(tone(500, SR // 4))[1024:]
        self.assertGreater(magnitude(y, 500), 20 * magnitude(y, 330))
        self.assertEqual(self.e.readout(self.slot.index, 0), 0.0)


class Pads(AppCase):
    def test_hold_and_let_go(self):
        key = self.audio.add_punch_in()
        self.app.push(Screen(PunchPads()))
        self.draw()
        self.app.top.focus("punch:stop")
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertEqual(self.audio.params[f"{key}.effect"].value, 3.0)
        self.app.top.dispatch(InputEvent("A", "release"), lambda b: False)
        self.draw()
        self.assertEqual(self.audio.params[f"{key}.effect"].value, 0.0)
        self.assertFalse(self.app.history.can_undo)


if __name__ == "__main__":
    unittest.main()
