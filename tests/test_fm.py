"""The `fm` module (prismo-instruments/src/fm.c), tested by measuring what it plays:
pitch, harmonic and inharmonic ratios, brightness against AMOUNT, the six
topologies, FADE, DETUNE, velocity, stability. No NumPy.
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

from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from test_string import cents, magnitude, peak_hz  # noqa: E402

SR = 48000
TOPOLOGIES = ("STACK", "TWIN", "FAN", "BRANCH", "ORGAN", "LOOP")


def fm(**controls):
    e = Engine(SR, 1024)
    e.load_plugin("pk_prismo_instruments")
    store = ParamStore(e)
    store.register_slot(e.add("fm"))
    base = {"detune": 0.0, "feedback": 0.0, "fade": 20000.0}
    base.update(controls)
    for name, value in base.items():
        store.set(f"fm.{name}", value)
    render(e, SR // 4)
    return e, store


def render(engine, frames):
    buf = (C.c_float * (frames * 2))()
    engine.render_f32(buf, frames)
    return array.array("f", bytes(buf))


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / max(1, len(xs)))


def brightness(xs):
    """Slope against level: rises with high partials."""
    return rms([b - a for a, b in zip(xs, xs[1:])]) / max(rms(xs), 1e-12)


def note(velocity=1.0, **controls):
    e, _ = fm(**controls)
    e.note_on(57, velocity)  # 220 Hz
    render(e, 2400)
    left = render(e, 12000)[0::2]
    e.close()
    return left


class FmTests(unittest.TestCase):
    def test_listed_with_named_topologies(self):
        e = Engine(SR)
        self.assertIn("fm", e.load_plugin("pk_prismo_instruments"))
        spec = e.modules["fm"]
        self.assertTrue(spec.accepts_notes)
        topo = next(p for p in spec.params if p.id == "topology")
        self.assertEqual(topo.choices, TOPOLOGIES)
        self.assertEqual(topo.unit, "")
        self.assertEqual([p.id for p in spec.params][-5:], ["env_attack", "env_decay", "env_sustain", "env_release", "glide"])
        e.close()

    def test_in_tune(self):
        e, _ = fm(amount=0.5)
        e.note_on(69)
        render(e, 2400)
        left = render(e, SR // 2)[0::2]
        self.assertLess(abs(cents(peak_hz(left, 430, 450), 440.0)), 1.0)
        e.close()

    def test_amount_zero_is_a_sine_and_more_is_brighter(self):
        shine = [brightness(note(amount=a)) for a in (0.0, 0.25, 0.5, 0.75, 1.0)]
        sine = 2 * math.sin(math.pi * 220 / SR)            # the slope of a pure 220 Hz sine
        self.assertAlmostEqual(shine[0], sine, delta=sine * 0.02)
        self.assertEqual(shine, sorted(shine))
        self.assertGreater(shine[-1], 5 * shine[0])

    def test_whole_and_half_ratios_are_harmonic_and_others_are_not(self):
        def stray(ratio):  # a sideband that only appears when the ratio is not harmonic
            left = note(amount=0.6, frequency=ratio)
            return magnitude(left, 220 * (1 + 1.414)) / magnitude(left, 220.0)
        self.assertLess(stray(2.0), 0.002)
        self.assertLess(stray(1.97), 0.002)                   # snapped to 2
        self.assertGreater(stray(1.414), 0.05)

    def test_snapping_is_exact(self):
        self.assertEqual(note(amount=0.6, frequency=1.97), note(amount=0.6, frequency=2.0))
        self.assertNotEqual(note(amount=0.6, frequency=1.9), note(amount=0.6, frequency=2.0))

    def test_every_topology_sounds_different(self):
        heard = {name: note(amount=0.6, topology=i) for i, name in enumerate(TOPOLOGIES)}
        for name, left in heard.items():
            self.assertGreater(rms(left), 0.02, name)
        names = list(heard)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                diff = rms([x - y for x, y in zip(heard[a], heard[b])])
                self.assertGreater(diff, 0.01, f"{a} vs {b}")

    def test_organ_amount_brings_in_partials_without_modulation(self):
        plain, full = note(topology=4, amount=0.0), note(topology=4, amount=1.0, frequency=2.0)
        self.assertAlmostEqual(brightness(plain), 2 * math.sin(math.pi * 220 / SR), delta=0.001)
        for h in (2, 4, 6):                                  # partials at FREQUENCY x 1, 2, 3
            self.assertGreater(magnitude(full, 220 * h) / magnitude(full, 220), 0.1)
        self.assertLess(magnitude(full, 220 * 3) / magnitude(full, 220), 0.002)   # nothing between

    def test_fade_lets_the_brightness_die_away(self):
        e, _ = fm(amount=0.8, fade=150.0)
        e.note_on(57)
        early = brightness(render(e, 960)[0::2])
        render(e, SR)
        late = brightness(render(e, 4800)[0::2])
        self.assertGreater(early, 1.5 * late)
        self.assertAlmostEqual(late, 2 * math.sin(math.pi * 220 / SR), delta=0.002)   # a sine again
        e.close()

    def test_detune_and_feedback_change_the_sound(self):
        base = note(amount=0.5)
        self.assertGreater(rms([a - b for a, b in zip(base, note(amount=0.5, detune=40.0))]), 0.01)
        self.assertGreater(brightness(note(amount=0.5, feedback=1.0)), 1.2 * brightness(base))

    def test_velocity_sets_loudness_and_brightness(self):
        # loudness without modulation (with it, a harmonic ratio also changes
        # the carrier's average level: that is FM, not velocity)
        self.assertAlmostEqual(rms(note(amount=0.0, velocity=0.3)) / rms(note(amount=0.0)), 0.3, delta=0.005)
        self.assertGreater(brightness(note(amount=0.6)), 1.2 * brightness(note(amount=0.6, velocity=0.3)))

    def test_stable_at_the_extremes(self):
        rng = random.Random(3)
        e, store = fm()
        for _ in range(12):
            for p in ("amount", "frequency", "topology", "detune", "feedback", "fade", "level",
                      "env_attack", "env_decay", "env_sustain", "env_release"):
                spec = store[f"fm.{p}"].spec
                store.set(f"fm.{p}", rng.choice([spec.min, spec.max]))
            e.bend(rng.choice([-24.0, 24.0]))
            for _ in range(10):
                e.note_on(rng.randrange(0, 128), rng.random())
            out = render(e, 4800)
            self.assertFalse(any(math.isnan(x) or math.isinf(x) for x in out))
            self.assertLessEqual(max(abs(x) for x in out), 1.0)
        e.all_notes_off()
        store.set("fm.env_release", 5.0)
        render(e, SR // 2)
        self.assertEqual(e.readout(0, 1), 0)
        e.close()


class DemoTests(unittest.TestCase):
    def test_fm_example_renders_its_demo(self):
        import tempfile
        import wave
        sys.path.insert(0, str(HERE.parent / "examples" / "fm"))
        try:
            import main as fm_app
        finally:
            sys.path.pop(0)
            sys.modules.pop("main", None)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "demo.wav"
            fm_app.render_demo(path)
            with wave.open(str(path)) as w:
                frames = array.array("h", w.readframes(w.getnframes()))
                self.assertGreater(w.getnframes() / w.getframerate(), 20)
        peak = max(abs(x) for x in frames)
        self.assertGreater(peak, 3000)
        self.assertLess(peak, 32000)


if __name__ == "__main__":
    unittest.main()
