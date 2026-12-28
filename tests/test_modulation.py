"""The shared envelope (pk_voice.h) and the engine's LFOs, measured; their
parameters in the store and in projects; and their views on screen.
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

from pocketry.audio import EnvelopeView, LfoView, ParamKnob, ParamPages  # noqa: E402
from pocketry.core.ui import Column, Grid  # noqa: E402
from pocketry.audio.host import native  # noqa: E402
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import peak_hz  # noqa: E402

SR = 48000
CHUNK = 64


def lfo_page(key):  # pages are the app's; these tests lay out the same ones the examples do
    ids = [f"{key}.{n}" for n in ("shape", "rate", "depth", "target", "retrig")]
    return ("LFO", Column(LfoView(key), Grid(*[ParamKnob(p, key=p) for p in ids], cols=5), flex=1), "")


def envelope_page(slot):
    ids = [f"{slot}.env_{n}" for n in ("attack", "decay", "sustain", "release")]
    return ("ENV", Column(EnvelopeView(slot), Grid(*[ParamKnob(p, key=p) for p in ids], cols=4), flex=1), "")


def rig(*modules, **params):
    e = Engine(SR, 1024)
    for _lib in ("pk_grain", "pk_osc", "pk_fx"):
        e.load_plugin(_lib)
    e.load_plugin("pk_prismo_instruments")
    store = ParamStore(e)
    for m in modules:
        store.register_slot(e.add(m))
    for pid, v in params.items():
        store.set(pid.replace("__", "."), v)
    render(e, SR // 4)
    return e, store


def render(engine, frames):
    buf = (C.c_float * (frames * 2))()
    engine.render_f32(buf, frames)
    return array.array("f", bytes(buf))


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / max(1, len(xs)))


def levels(engine, seconds, window=0.02):
    """RMS of the left channel in windows of `window` seconds."""
    n = int(SR * window)
    return [rms(render(engine, n)[0::2]) for _ in range(int(seconds / window))]


def watch(engine, frames, read):
    """Call `read` after every 64-frame chunk."""
    out = []
    for _ in range(frames // CHUNK):
        render(engine, CHUNK)
        out.append(read())
    return out


class EnvelopeTests(unittest.TestCase):
    def osc(self, **env):
        params = {"osc__detune": 0.0, "osc__shape": 0.0}
        params.update({f"osc__env_{k}": v for k, v in env.items()})
        return rig("osc", **params)

    def test_attack_rises_over_its_time(self):
        e, _ = self.osc(attack=200.0, sustain=1.0)
        e.note_on(69)
        lv = levels(e, 0.4)
        peak = max(lv)
        self.assertLess(lv[0], 0.15 * peak)                 # 0-20 ms: barely started
        self.assertAlmostEqual(lv[4] / peak, 0.45, delta=0.1)   # 80-100 ms: about half way
        self.assertGreater(lv[12], 0.97 * peak)             # 240 ms on: there
        e.close()

    def test_decay_falls_to_sustain_and_holds(self):
        held = {}
        for sustain in (1.0, 0.25):
            e, _ = self.osc(attack=1.0, decay=100.0, sustain=sustain)
            e.note_on(69)
            held[sustain] = levels(e, 1.0)
            e.close()
        lv = held[0.25]
        self.assertAlmostEqual(lv[-1] / held[1.0][-1], 0.25, delta=0.01)
        self.assertGreater(lv[0], 2 * lv[-1])                         # it started higher
        self.assertAlmostEqual(lv[-1], lv[-10], delta=lv[-1] * 0.02)  # flat while held

    def test_release_takes_its_time(self):
        e, _ = self.osc(attack=1.0, release=300.0)
        e.note_on(69)
        render(e, 4800)
        held = rms(render(e, 960)[0::2])
        e.note_off(69)
        lv = levels(e, 0.4)
        self.assertGreater(lv[4] / held, 0.1)               # 100 ms in: still sounding
        self.assertLess(lv[16] / held, 0.002)               # 320 ms: below -54 dB
        e.close()

    def test_a_quick_tap_still_sounds(self):
        e, _ = self.osc(attack=50.0, release=50.0)
        e.note_on(69)
        e.note_off(69)                                      # released before the attack began
        lv = levels(e, 0.3)
        self.assertGreater(max(lv), 0.1)                    # the attack ran to the top
        self.assertLess(lv[-1], 1e-4)                       # then it let go
        e.close()

    def test_retrigger_during_release_does_not_drop_out(self):
        e, _ = self.osc(attack=30.0, release=400.0)
        e.note_on(69)
        render(e, 9600)
        e.note_off(69)
        render(e, 4800)                                     # part way down
        before = rms(render(e, 480)[0::2])
        e.note_on(69)
        after = levels(e, 0.05, 0.005)
        self.assertGreater(min(after), 0.8 * before)        # climbs from where it was
        e.close()

    def test_grain_gate_uses_the_envelope(self):
        import struct
        import tempfile
        import wave
        from pocketry.audio.host.samples import load_wav
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tone.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 220 * i / SR)))
                                       for i in range(SR)))
            s = load_wav(path)
        e, _ = rig("grain", grain__gate=1, grain__env_attack=400.0, grain__density=60.0)
        e.load_sample(0, s.data, s.frames, s.sample_rate)
        e.note_on(60)
        lv = levels(e, 0.65, 0.1)
        self.assertLess(lv[0], 0.35 * lv[5])                # swells in
        e.close()

    def test_string_envelope_can_choke_a_pluck(self):
        tails = {}
        for sustain in (1.0, 0.0):
            e, _ = rig("string", string__env_sustain=sustain, string__env_decay=60.0, string__decay=10.0)
            e.note_on(57)
            render(e, SR // 2)
            tails[sustain] = rms(render(e, 4800))
            e.close()
        self.assertLess(tails[0.0], tails[1.0] * 0.001)


class LfoEngineTests(unittest.TestCase):
    def lfo(self, e, i=0, **fields):
        for name, v in fields.items():
            e.set_lfo(i, getattr(native, f"LFO_{name.upper()}"), v)

    def test_depth_is_in_the_parameters_own_scale(self):
        e, store = rig("filter", filter__cutoff=1000.0)
        self.lfo(e, shape=3, rate=5.0, depth=0.25, target_slot=0, target_param=0)  # square on cutoff
        live = watch(e, SR, lambda: e.param_live(0, 0))
        lo, hi = 40 * 400 ** (math.log(1000 / 40) / math.log(400) - 0.25), \
            40 * 400 ** (math.log(1000 / 40) / math.log(400) + 0.25)   # a quarter of the log range each way
        self.assertAlmostEqual(max(live), hi, delta=hi * 0.01)
        self.assertAlmostEqual(min(live), lo, delta=lo * 0.01)
        self.assertEqual(store["filter.cutoff"].value, 1000.0)          # what the user set is untouched
        self.assertAlmostEqual(e.get_param(0, 0), 1000.0)
        e.close()

    def test_letting_go_puts_the_parameter_back(self):
        e, _ = rig("filter", filter__cutoff=1000.0)
        self.lfo(e, shape=0, rate=3.0, depth=0.5, target_slot=0, target_param=0)
        render(e, 7000)
        self.assertNotAlmostEqual(e.param_live(0, 0), 1000.0, delta=50)
        self.lfo(e, target_slot=-1)
        render(e, 128)
        self.assertAlmostEqual(e.param_live(0, 0), 1000.0, places=2)
        e.close()

    def test_rate(self):
        e, _ = rig("filter")
        self.lfo(e, shape=0, rate=4.0)
        values = watch(e, SR * 2, lambda: e.lfo_value(0))
        ups = sum(1 for a, b in zip(values, values[1:]) if a < 0 <= b)
        self.assertIn(ups, (7, 8, 9))
        e.close()

    def test_shapes(self):
        for shape in range(len(native.SHAPES)):
            e, _ = rig("filter")
            self.lfo(e, shape=shape, rate=10.0)
            values = watch(e, SR, lambda: e.lfo_value(0))
            name = native.SHAPES[shape]
            self.assertTrue(all(-1.0 <= v <= 1.0 for v in values), name)
            steps = [abs(b - a) for a, b in zip(values, values[1:])]
            if name == "SQUARE":
                self.assertEqual({round(abs(v), 4) for v in values}, {1.0})
            elif name == "RANDOM":
                self.assertLessEqual(len({round(v, 6) for v in values}), 12)  # one value per cycle
            elif name in ("SAW", "RAMP", "EXP"):
                self.assertIn(sum(1 for s in steps if s > 1.5), (9, 10))       # one jump back per cycle
            elif name == "BLIP":
                self.assertEqual({round(v, 4) for v in values}, {0.0, 1.0})   # a tick, then nothing
                self.assertIn(sum(1 for s in steps if s > 0.5), (19, 20))     # up and down once a cycle
                e.close()
                continue
            else:
                self.assertLess(max(steps), 0.2, name)                         # smooth
            self.assertGreater(max(values) - min(values), 0.5, name)
            e.close()

    def test_vibrato_on_pitch_and_the_wheel_together(self):
        e, store = rig("osc", osc__detune=0.0, osc__shape=0.0)
        e.note_on(69)
        self.lfo(e, shape=3, rate=2.0, depth=1 / 12, target_slot=0, target_param=native.TARGET_PITCH)
        found = []
        for _ in range(4):  # quarter-second windows alternate between the two halves of the square
            left = render(e, SR // 4)[0::2][2400:]
            found.append(peak_hz(left, 400, 480))
        self.assertEqual(sorted(round(f) for f in found), [415, 415, 466, 466])   # a semitone either way
        e.bend(2.0)                                                   # the wheel adds on top
        self.lfo(e, target_slot=-1)                                   # and remains when the LFO lets go
        render(e, 4800)
        left = render(e, SR // 4)[0::2]
        self.assertAlmostEqual(peak_hz(left, 480, 510), 493.88, delta=0.3)
        e.close()

    def test_retrigger_restarts_the_cycle_on_each_note(self):
        e, _ = rig("osc")
        self.lfo(e, shape=2, rate=0.5, retrig=1)          # a falling saw starts at +1
        render(e, 30000)
        self.assertLess(e.lfo_value(0), 0.5)
        e.note_on(60)
        render(e, CHUNK)
        self.assertGreater(e.lfo_value(0), 0.99)
        self.lfo(e, retrig=0)
        render(e, 30000)
        was = e.lfo_value(0)
        e.note_on(62)
        render(e, CHUNK)
        self.assertAlmostEqual(e.lfo_value(0), was, delta=0.01)
        e.close()

    def test_sources_follow_levels_instead_of_a_wave(self):
        src = native.SOURCES.index
        e, _ = rig("osc")
        self.lfo(e, source=src("VELOCITY"), rate=50.0)
        e.note_on(60, 0.6)
        render(e, SR // 4)
        self.assertAlmostEqual(e.lfo_value(0), 0.6, delta=0.01)        # the last note's velocity
        self.lfo(e, source=src("NOTES"))
        render(e, SR // 4)
        self.assertGreater(e.lfo_value(0), 0.99)                        # open while a key is down
        e.note_off(60)
        render(e, SR // 4)
        self.assertLess(e.lfo_value(0), 0.01)                           # shut once it's let go
        self.lfo(e, source=src("MIX"))
        e.note_on(60)
        render(e, SR // 4)
        self.assertGreater(e.lfo_value(0), 0.05)                        # the main out is playing
        e.close()

    def test_rate_sets_how_quickly_a_source_is_followed(self):
        e, _ = rig("osc")
        took = []
        for rate in (2.0, 20.0):
            self.lfo(e, source=native.SOURCES.index("NOTES"), rate=rate)
            e.note_on(60)
            values = watch(e, SR, lambda: e.lfo_value(0))
            took.append(next(i for i, v in enumerate(values) if v > 0.5))
            e.note_off(60)
            render(e, SR)
        self.assertAlmostEqual(took[0] / took[1], 10, delta=1.5)
        e.close()

    def test_input_source_follows_what_comes_in(self):
        e, _ = rig("filter")
        self.lfo(e, source=native.SOURCES.index("INPUT"), rate=30.0)

        def feed(amp):
            for _ in range(SR // 4 // CHUNK):
                buf = (C.c_float * (CHUNK * 2))()
                inp = (C.c_float * CHUNK)(*[amp * math.sin(i * 0.3) for i in range(CHUNK)])
                e.render_duplex(buf, CHUNK, 2, inp, 1)
            return e.lfo_value(0)
        self.assertLess(feed(0.0), 0.01)
        self.assertAlmostEqual(feed(0.5), 0.5, delta=0.05)
        self.assertLess(feed(0.0), 0.01)
        e.close()

    def test_fade_brings_the_lfo_in_after_each_note(self):
        e, _ = rig("osc")
        self.lfo(e, shape=3, rate=20.0, fade=500.0)            # a square, faded in over half a second
        render(e, SR)
        self.assertAlmostEqual(abs(e.lfo_value(0)), 1.0, places=3)  # no note yet: no fade
        e.note_on(60)
        values = [abs(v) for v in watch(e, SR, lambda: e.lfo_value(0))]
        q = SR // CHUNK // 8                                    # chunks per 1/8 s
        self.assertLess(values[0], 0.02)
        self.assertAlmostEqual(values[q], 0.25, delta=0.02)
        self.assertAlmostEqual(values[2 * q], 0.5, delta=0.02)
        self.assertAlmostEqual(min(values[4 * q + 2:]), 1.0, places=3)
        e.close()

    def test_a_second_destination_moves_with_the_first(self):
        e, store = rig("filter", "osc", filter__cutoff=1000.0)
        self.lfo(e, shape=3, rate=5.0, depth=0.25, target_slot=0, target_param=0,
                 target2_slot=1, target2_param=store["osc.level"].spec.index, depth2=-0.3)
        render(e, SR // 4)
        cut, lvl = [], []
        for _ in range(SR // 2 // CHUNK):
            render(e, CHUNK)
            cut.append(e.param_live(0, 0))
            lvl.append(e.param_live(1, store["osc.level"].spec.index))
        base = store["osc.level"].value
        self.assertGreater(max(cut), 1500)
        self.assertEqual({round(v - base, 3) for v in lvl}, {-0.3, 0.3})    # its own depth, the same square
        hi = [c > 1000 for c in cut]
        lo = [v < base for v in lvl]
        self.assertEqual(hi, lo)                                              # negative depth: inverted together
        e.close()

    def test_envelope_source_follows_its_targets_sound(self):
        e, store = rig("osc", osc__env_release=50.0)
        self.lfo(e, source=native.SOURCES.index("ENVELOPE"), rate=40.0, depth=0.0,
                 target_slot=0, target_param=store["osc.shape"].spec.index)
        render(e, SR // 4)
        self.assertLess(e.lfo_value(0), 0.001)
        e.note_on(60, 1.0)
        render(e, SR // 4)
        playing = e.lfo_value(0)
        self.assertGreater(playing, 0.05)
        e.note_off(60)
        render(e, SR // 2)
        self.assertLess(e.lfo_value(0), 0.05 * playing)                      # it fell with the sound
        e.close()

    def test_stepped_parameters_move_in_steps(self):
        e, _ = rig("filter")
        self.lfo(e, shape=0, rate=5.0, depth=1.0, target_slot=0, target_param=2)  # filter mode: 0, 1, 2
        live = set(watch(e, SR, lambda: e.param_live(0, 2)))
        self.assertEqual(live, {0.0, 1.0, 2.0})
        e.close()

    def test_lfo_fields_are_clamped(self):
        e = Engine(SR)
        e.set_lfo(0, native.LFO_RATE, 1e6)
        e.set_lfo(0, native.LFO_SHAPE, 2.4)
        self.assertEqual(e.get_param(native.lfo_slot(0), native.LFO_RATE), 50.0)
        self.assertEqual(e.get_param(native.lfo_slot(0), native.LFO_SHAPE), 2.0)
        self.assertFalse(e.set_lfo(native.MAX_LFOS, native.LFO_RATE, 1.0))
        e.close()


class LfoStoreTests(unittest.TestCase):
    def test_second_target_saves_by_name_and_counts_as_modulation(self):
        e, store = rig("osc", "filter")
        key = store.register_lfo()
        store.set_lfo_target(key, "filter.cutoff")
        store.set_lfo_target(key, "osc.level", "target2")
        store.set(f"{key}.depth2", 0.5)
        self.assertEqual(store.modulation("osc.level"), 0.5)
        saved = store.to_dict()
        self.assertEqual(saved[f"{key}.target2"], "osc.level")
        e.close()
        e2, other = rig("filter", "osc")
        other.register_lfo()
        self.assertEqual(other.load_dict(saved), [])
        self.assertEqual(e2.get_param(native.lfo_slot(0), native.LFO_TARGET2_SLOT), 1.0)
        self.assertEqual(e2.get_param(native.lfo_slot(0), native.LFO_TARGET_SLOT), 0.0)
        e2.close()

    def test_targets_are_named_and_disambiguated(self):
        e, store = rig("osc", "filter")
        store.register_slot(e.add("osc", "bass"))
        targets = dict(store.targets())
        self.assertEqual(targets["off"], "OFF")
        self.assertEqual(targets["filter.cutoff"], "CUTOFF")
        self.assertEqual(targets["osc.level"], "osc LEVEL")       # two modules have a LEVEL
        self.assertEqual(targets["bass.pitch"], "bass PITCH")
        self.assertNotIn("filter.pitch", targets)                 # the filter plays no notes
        e.close()

    def test_target_survives_modules_added_later_and_saves_by_name(self):
        e, store = rig("osc")
        key = store.register_lfo()
        store.set_lfo_target(key, "osc.level")
        store.set(f"{key}.depth", -0.4)
        store.register_slot(e.add("filter"))                      # the target list grows
        self.assertEqual(store[f"{key}.target"].text(), "LEVEL")
        self.assertEqual(store.modulation("osc.level"), 0.4)
        saved = store.to_dict()
        self.assertEqual(saved[f"{key}.target"], "osc.level")
        e.close()

        e2, other = rig("filter", "osc")                           # a different module order
        other.register_lfo()
        self.assertEqual(other.load_dict(saved), [])
        self.assertEqual(other["lfo1.target"].target_id, "osc.level")
        self.assertEqual(e2.get_param(native.lfo_slot(0), native.LFO_TARGET_SLOT), 1.0)  # osc is slot 1 here
        self.assertAlmostEqual(e2.get_param(native.lfo_slot(0), native.LFO_DEPTH), -0.4, places=6)
        e2.close()

    def test_unknown_targets_are_refused_or_reported(self):
        e, store = rig("osc")
        key = store.register_lfo()
        with self.assertRaises(KeyError):
            store.set_lfo_target(key, "nope.nothing")
        self.assertEqual(store.load_dict({"lfo1.target": "gone.away"}), ["lfo1.target"])
        for _ in range(native.MAX_LFOS - 1):
            store.register_lfo()
        with self.assertRaises(ValueError):
            store.register_lfo()
        e.close()


class LfoKindTests(unittest.TestCase):
    """The service's ready-made kinds of LFO, measured through the engine."""

    def setUp(self):
        import tempfile
        from pocketry.audio import Audio
        from pocketry.core.app import App
        self._tmp = tempfile.TemporaryDirectory()
        self.app = App("Test", Path(self._tmp.name) / "app")
        self.audio = Audio(self.app, backend="null")
        for lib in ("pk_osc", "pk_fx"):
            self.audio.load_plugin(lib)
        self.audio.add("osc")
        self.e = self.audio.engine
        self.p = self.audio.params

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def field(self, key, f):
        return self.e.get_param(native.lfo_slot(self.p.lfo_index(key)), f)

    def test_tremolo_moves_pitch_and_volume_together(self):
        self.p.set("osc.shape", 0.0)
        self.p.set("osc.detune", 0.0)
        key = self.audio.add_tremolo("osc", rate=4.0, pitch=1.0, volume=0.3, shape="SQUARE")
        self.assertEqual(self.p[f"{key}.target"].target_id, "osc.pitch")
        self.assertEqual(self.p[f"{key}.target2"].target_id, "osc.level")
        self.e.note_on(69)
        render(self.e, SR // 4)
        found = []
        for _ in range(4):                             # eighth-second windows: the two halves of the square
            x = render(self.e, SR // 8)[0::2][1200:]
            found.append((round(peak_hz(x, 400, 480)), rms(x)))
        found.sort()
        self.assertEqual([f for f, _ in found], [415, 415, 466, 466])          # a semitone either way
        self.assertGreater(found[2][1], 1.5 * found[0][1])                     # louder when higher

    def test_value_random_velocity_and_element(self):
        v = self.audio.add_value_lfo("osc.shape", "RAMP", 2.0, 0.4, on_notes=True)
        self.assertEqual(self.field(v, native.LFO_SHAPE), native.SHAPES.index("RAMP"))
        self.assertEqual(self.field(v, native.LFO_RETRIG), 1.0)
        r = self.audio.add_random_lfo("osc.detune", smooth=True, fade=300)
        self.assertEqual(self.field(r, native.LFO_SHAPE), native.SHAPES.index("DRIFT"))
        self.assertEqual(self.field(r, native.LFO_FADE), 300.0)
        vel = self.audio.add_velocity_lfo("osc.shape", 0.5, volume=0.4, slot="osc")
        self.assertEqual(self.field(vel, native.LFO_SOURCE), native.SOURCES.index("VELOCITY"))
        self.assertEqual(self.p[f"{vel}.target2"].target_id, "osc.level")
        self.assertAlmostEqual(self.field(vel, native.LFO_DEPTH2), 0.4, places=6)
        el = self.audio.add_element_lfo("osc.shape", "ENVELOPE")
        self.assertEqual(self.field(el, native.LFO_SOURCE), native.SOURCES.index("ENVELOPE"))


class ModulationScreenTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.audio.add("filter")
        self.key = self.audio.add_lfo(target="filter.cutoff", shape="SINE", rate=3.0)

    def tick(self, frames=800):
        render(self.audio.engine, frames)
        return self.draw()

    def area(self, rects):
        return sum(r.width * r.height for r in rects)

    def test_knob_shows_live_value_and_only_it_repaints(self):
        self.app.push(ParamPages([("A", ["filter.cutoff", "filter.reso"], "knobs"), lfo_page(self.key)]))
        self.draw()
        self.tick()
        self.assertEqual(self.tick(), [])                   # depth 0: nothing moves, nothing repaints
        self.audio.params.set(f"{self.key}.shape", 1)  # a triangle never pauses
        self.audio.params.set(f"{self.key}.depth", 0.1)  # and stays clear of the cutoff's limits
        self.tick()
        moved = [self.tick() for _ in range(5)]
        self.assertTrue(all(moved))
        full = self.app.canvas.get_width() * self.app.canvas.get_height()
        self.assertLess(max(self.area(r) for r in moved), full * 0.05)   # just the dial

    def test_lfo_page_animates_only_while_it_moves_something(self):
        self.app.push(ParamPages([lfo_page(self.key)]))
        self.draw()
        self.assertEqual(self.tick(), [])
        self.audio.params.set(f"{self.key}.depth", 0.3)
        self.tick()
        self.assertTrue(self.tick())
        self.audio.params.set_lfo_target(self.key, "off")
        self.tick()
        self.assertEqual(self.tick(), [])

    def test_envelope_page_redraws_its_curve_when_a_control_moves(self):
        self.app.push(ParamPages([envelope_page("osc")]))
        self.draw()
        self.assertEqual(self.tick(), [])
        self.audio.params.set("osc.env_sustain", 0.2)
        self.assertTrue(self.tick())


if __name__ == "__main__":
    unittest.main()
