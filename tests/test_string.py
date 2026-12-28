"""The `string` module (prismo-instruments/src/string.c), tested by measuring what it
plays: pitch, partial stretch, decay, damping, stereo width, brightness and
stability. No NumPy: frequencies are found with single-bin transforms.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import random
import sys
import tempfile
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402

SR = 48000


def string(**controls):
    e = Engine(SR, 1024)
    e.load_plugin("pk_prismo_instruments")
    store = ParamStore(e)
    store.register_slot(e.add("string"))
    for name, value in controls.items():
        store.set(f"string.{name}", value)
    render(e, SR // 4)  # let the controls glide to their values
    return e, store


def render(engine, frames):
    buf = (C.c_float * (frames * 2))()
    engine.render_f32(buf, frames)
    return array.array("f", bytes(buf))


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / max(1, len(xs)))


def db(a, b):
    return 20 * math.log10(max(a, 1e-12) / max(b, 1e-12))


def magnitude(xs, hz):
    """One bin of a Hann-windowed transform (Goertzel)."""
    n = len(xs)
    k = 2 * math.cos(2 * math.pi * hz / SR)
    s1 = s2 = 0.0
    for i, x in enumerate(xs):
        s0 = x * (0.5 - 0.5 * math.cos(2 * math.pi * i / n)) + k * s1 - s2
        s2, s1 = s1, s0
    return math.sqrt(max(s1 * s1 + s2 * s2 - k * s1 * s2, 0.0))


def peak_hz(xs, lo, hi, steps=24):
    """The strongest frequency between lo and hi: a coarse scan, a finer one
    around the winner, then a parabola through the top three."""
    for _ in range(2):
        grid = [lo + (hi - lo) * i / steps for i in range(steps + 1)]
        mags = [magnitude(xs, f) for f in grid]
        k = max(range(len(mags)), key=mags.__getitem__)
        k = min(max(k, 1), steps - 1)
        lo, hi = grid[k - 1], grid[k + 1]
    step = (hi - lo) / steps
    mid = (lo + hi) / 2
    a, b, c = (math.log(magnitude(xs, mid + d * step) + 1e-30) for d in (-1, 0, 1))
    return mid + 0.5 * (a - c) / (a - 2 * b + c) * step


def cents(f, ref):
    return 1200 * math.log2(f / ref)


def hz(note):
    return 440.0 * 2 ** ((note - 69) / 12)


class StringTests(unittest.TestCase):
    def test_listed_and_plays_notes(self):
        e = Engine(SR)
        self.assertIn("string", e.load_plugin("pk_prismo_instruments"))
        spec = e.modules["string"]
        self.assertTrue(spec.accepts_notes)
        self.assertEqual([p.id for p in spec.params], ["tension", "decay", "detune", "impulse", "damp", "level",
                          "env_attack", "env_decay", "env_sustain", "env_release"])
        e.close()

    def test_in_tune_at_any_tension(self):
        for tension in (0.0, 1.0):
            for note in (45, 69):
                e, _ = string(tension=tension, detune=0.0, decay=20.0)
                e.note_on(note)
                left = render(e, SR // 2)[0::2][2400:]
                got = peak_hz(left, hz(note) * 0.985, hz(note) * 1.015)
                self.assertLess(abs(cents(got, hz(note))), 1.0, f"note {note} at tension {tension}")
                e.close()

    def test_tension_stretches_the_upper_partials(self):
        stretch = {}
        for tension in (0.0, 1.0):
            e, _ = string(tension=tension, detune=0.0, decay=20.0, impulse=1.0)
            e.note_on(45)  # 110 Hz
            left = render(e, SR // 2)[0::2][2400:]
            f1 = peak_hz(left, 108.0, 112.0)
            f8 = peak_hz(left, 8 * f1 * 0.995, 8 * f1 * 1.04)
            stretch[tension] = cents(f8, 8 * f1)
            e.close()
        self.assertLess(abs(stretch[0.0]), 2.0)          # slack: harmonic
        self.assertGreater(stretch[1.0], 25.0)           # taut: the 8th partial is clearly sharp
        self.assertLess(stretch[1.0], 70.0)              # but still a string, not a bell

    def test_decay_sets_how_long_it_rings(self):
        drop = {}
        for decay in (0.5, 8.0):
            e, _ = string(decay=decay, tension=0.5)
            e.note_on(57)
            early = rms(render(e, 4800))
            render(e, SR - 4800)
            drop[decay] = db(early, rms(render(e, 4800)))
            e.close()
        self.assertGreater(drop[0.5], 60.0)             # gone within a second
        self.assertLess(drop[8.0], 20.0)                # still ringing

    def test_letting_go_damps_the_note(self):
        e, _ = string(decay=20.0, damp=100.0)
        e.note_on(57)
        render(e, 4800)
        held = rms(render(e, 4800))
        e.note_off(57)
        render(e, SR // 2)
        self.assertGreater(db(held, rms(render(e, 4800))), 50.0)
        self.assertEqual(e.readout(0, 1), 0)              # its voice is free again
        e.close()

    def test_damp_longer_than_decay_lets_it_ring(self):
        e, _ = string(decay=2.0, damp=5000.0)
        e.note_on(57)
        e.note_off(57)
        render(e, 2400)
        self.assertGreater(e.readout(0, 1), 0)
        self.assertGreater(rms(render(e, 4800)), 0.005)
        e.close()

    def test_detune_widens_the_stereo(self):
        diff = {}
        for detune in (0.0, 40.0):
            e, _ = string(detune=detune, decay=5.0)
            e.note_on(57)
            out = render(e, SR)
            left, right = out[0::2], out[1::2]
            diff[detune] = rms([a - b for a, b in zip(left, right)]) / rms(left)
            e.close()
        self.assertLess(diff[0.0], 1e-6)                 # both strings alike: mono
        self.assertGreater(diff[40.0], 0.3)

    def test_impulse_makes_the_pluck_brighter(self):
        bright = {}
        for impulse in (0.0, 1.0):
            e, _ = string(impulse=impulse, tension=0.5)
            e.note_on(57, 0.9)
            left = render(e, 4800)[0::2]
            bright[impulse] = rms([b - a for a, b in zip(left, left[1:])]) / rms(left)  # slope vs level
            e.close()
        self.assertGreater(bright[1.0], 2 * bright[0.0])

    def test_velocity_sets_loudness(self):
        level = {}
        for vel in (1.0, 0.25):
            e, _ = string(impulse=0.5)
            e.note_on(57, vel)
            level[vel] = rms(render(e, 9600))
            e.close()
        self.assertAlmostEqual(level[0.25] / level[1.0], 0.25, delta=0.08)

    def test_same_note_again_replucks_its_own_voice(self):
        e, _ = string(decay=10.0)
        for _ in range(3):
            e.note_on(60)
            render(e, 2400)
        self.assertEqual(e.readout(0, 1), 1)
        e.close()

    def test_stable_at_the_extremes(self):
        rng = random.Random(7)
        e, store = string()
        for _ in range(12):
            for name in ("tension", "decay", "detune", "impulse", "damp", "level"):
                spec = store[f"string.{name}"].spec
                store.set(f"string.{name}", rng.choice([spec.min, spec.max]))
            e.bend(rng.choice([-24.0, 0.0, 24.0]))
            for _ in range(10):
                e.note_on(rng.randrange(0, 128), rng.random())
            out = render(e, 4800)
            self.assertFalse(any(math.isnan(x) or math.isinf(x) for x in out))
            self.assertLessEqual(max(abs(x) for x in out), 1.0)
        e.all_notes_off()
        store.set("string.damp", 10.0)
        store.set("string.decay", 0.05)
        render(e, SR)
        self.assertEqual(e.readout(0, 1), 0)
        self.assertLess(rms(render(e, 4800)), 1e-6)
        e.close()


class DemoTests(unittest.TestCase):
    def test_strings_example_renders_its_demo(self):
        sys.path.insert(0, str(ROOT / "examples" / "strings"))
        try:
            import main as strings
        finally:
            sys.path.pop(0)
            sys.modules.pop("main", None)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "demo.wav"
            strings.render_demo(path)
            with wave.open(str(path)) as w:
                frames = array.array("h", w.readframes(w.getnframes()))
                self.assertGreater(w.getnframes() / w.getframerate(), 15)
        peak = max(abs(x) for x in frames)
        self.assertGreater(peak, 3000)       # audible
        self.assertLess(peak, 32000)         # never pushed into the limiter


if __name__ == "__main__":
    unittest.main()
