"""Prismo's effects as Pocketry modules (pk_prismo_fx): each does what its controls say in ms, Hz and dB,
the limiter holds its ceiling, and an impulse response is kept with the project.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import random
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from pocketry.audio import Engine, ParamStore  # noqa: E402
from pocketry.prismo import Prismo  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import magnitude, rms  # noqa: E402

SR = 48000
RACK = ["reverb", "delay", "chorus", "flanger", "phaser", "comp", "multiband", "eq", "distortion", "filter", "dimension",
        "freqshift", "utility", "convolve", "hall"]


def db(x):
    return 20 * math.log10(max(x, 1e-9))


class Box:
    """One effect on the device's input."""

    def __init__(self, effect, **params):
        self.e = Engine(SR, 512)
        self.e.load_plugin("pk_prismo_fx")
        self.p = ParamStore(self.e)
        self.e.add_input(0)
        self.params = self.p.register_slot(self.e.add(f"prismo_{effect}", "f"))
        for k, v in params.items():
            self.p.set(f"f.{k}", v)
        self.e.reset()

    def run(self, xs):
        """A mono sound through it: left and right."""
        out = array.array("f")
        for at in range(0, len(xs), 512):
            part = xs[at:at + 512]
            buf = (C.c_float * (2 * len(part)))()
            self.e.render_duplex(buf, len(part), 2, (C.c_float * len(part))(*part), 1)
            out.extend(array.array("f", bytes(buf)))
        return out[0::2], out[1::2]


def sine(hz, seconds=0.5, amp=0.25):
    return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(int(seconds * SR))]


class Effects(unittest.TestCase):
    def box(self, effect, **params):
        b = Box(effect, **params)
        self.addCleanup(b.e.close)
        return b

    def gain(self, box, hz, amp=0.25):
        """How many dB a steady sine comes out up or down, once it has settled."""
        dry = self.box("utility").run(sine(hz, amp=amp))[0]
        wet = box.run(sine(hz, amp=amp))[0]
        return db(rms(wet[SR // 4:])) - db(rms(dry[SR // 4:]))

    def test_all_of_the_racks_are_here(self):
        e = Engine(SR, 512)
        self.addCleanup(e.close)
        e.load_plugin("pk_prismo_fx")
        self.assertEqual(sorted(e.modules), sorted(f"prismo_{x}" for x in RACK + ["limiter"]))

    def test_every_control_at_either_end_is_sound(self):
        xs = sine(220, 0.1) + [0.0] * 2400
        for effect in RACK + ["limiter"]:
            b = self.box(effect)
            for q in b.params:
                for v in (q.spec.min, q.spec.max):
                    b.p.set(q.id, v)
                    self.assertTrue(all(math.isfinite(x) and abs(x) < 8 for x in b.run(xs)[0]), (q.id, v))
                b.p.set(q.id, q.spec.default)

    def test_the_echo_comes_when_time_says(self):
        for ms in (100.0, 333.0):
            left, _right = self.box("delay", time_l=ms, time_r=ms, mode=0, feedback=0.0, mix=1.0, tone=20000.0).run(
                [0.5] * 8 + [0.0] * (SR // 2))
            at = max(range(len(left)), key=lambda i: abs(left[i]))
            self.assertAlmostEqual(at / SR * 1000, ms, delta=2.0)

    def test_pingpong_goes_from_side_to_side(self):
        left, right = self.box("delay", time_l=100.0, time_r=100.0, feedback=0.7, mix=1.0).run([0.5] * 8 + [0.0] * (SR // 2))
        near = lambda x, ms: max(abs(v) for v in x[int((ms - 5) * 48):int((ms + 8) * 48)])
        first, second = (left, right) if near(left, 100) > near(right, 100) else (right, left)
        self.assertGreater(near(first, 100), 4 * near(second, 100))
        self.assertGreater(near(second, 200), 4 * near(first, 200))

    def test_the_hall_rings_for_its_decay(self):
        rng = random.Random(1)
        burst = [rng.uniform(-0.3, 0.3) for _ in range(SR // 4)]
        for seconds in (1.0, 3.0):
            tail = self.box("hall", decay=seconds, damp=0.0, low_damp=10.0, mix=1.0).run(burst + [0.0] * 2 * SR)[0]
            a, b = tail[SR // 2:SR], tail[SR:3 * SR // 2]
            self.assertAlmostEqual(60 * 0.5 / (db(rms(a)) - db(rms(b))), seconds, delta=seconds * 0.35)

    def test_levels_are_in_db(self):
        self.assertAlmostEqual(self.gain(self.box("utility", gain=-6.0), 440), -6.0, delta=0.1)
        self.assertAlmostEqual(self.gain(self.box("eq", freq1=1000.0, gain1=9.0), 1000), 9.0, delta=0.3)
        self.assertAlmostEqual(self.gain(self.box("eq", freq1=1000.0, gain1=9.0), 8000), 0.0, delta=0.7)

    def test_glue_turns_down_what_is_over_the_threshold(self):
        b = self.box("comp", threshold=-24.0, ratio=4.0, attack=1.0, release=100.0, knee=0.0)
        loud, quiet = self.gain(b, 440, 0.5), self.gain(b, 440, 0.02)
        self.assertAlmostEqual(quiet, 0.0, delta=0.3)
        self.assertLess(loud, -8.0)                                  # 18 dB over: 13.5 at the peaks
        self.assertGreater(loud, -14.5)

    def test_the_shift_is_in_hertz(self):
        out = self.box("freqshift", shift=100.0, mix=1.0).run(sine(440, 0.5))[0][SR // 4:]
        self.assertGreater(magnitude(out, 540), 8 * magnitude(out, 440))

    def test_the_limiter_keeps_under_its_ceiling(self):
        b = self.box("limiter", gain=18.0, ceiling=-6.0)
        out = b.run([0.9 * x / 0.25 for x in sine(150)])[0]
        self.assertLessEqual(max(abs(x) for x in out), 10 ** (-6 / 20) + 1e-4)
        self.assertGreater(b.e.readout(1, 0), 10.0)                  # how much it turns down
        soft = self.box("limiter").run(sine(150))[0]
        self.assertAlmostEqual(max(abs(x) for x in soft), max(abs(x) for x in self.box("utility").run(sine(150))[0]), places=3)


class Impulse(AppCase):
    def test_a_project_keeps_the_impulse(self):
        """CONVOLVE plays the response it's given, and a saved project gives it back."""
        prismo = Prismo(self.audio)
        self.audio.load_plugin("pk_prismo_fx")
        slot = self.audio.add("prismo_convolve", "space")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ir.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
                w.writeframes(array.array("h", [0] * 4800 + [20000]).tobytes())
            prismo.load_impulse("space", path)
            kept = prismo.dump()
            self.assertIn("space", str(kept))
            self.assertIn("ir.wav", str(kept))
            prismo.load(kept)
            self.assertIn("ir.wav", str(prismo.dump()))
        self.assertEqual(slot.module.id, "prismo_convolve")


if __name__ == "__main__":
    unittest.main()
