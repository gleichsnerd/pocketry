"""Prism: the deep wavetable synth (pk_prism)."""
import ctypes as C
import math
import time
import unittest

from test_engines import SR, Synth
from test_string import cents, magnitude, peak_hz, rms


def bright(xs, cut=4000.0):
    """Share of energy above `cut` Hz, by a first difference against the whole."""
    probe = [cut * 2 ** (k / 2) for k in range(5)]
    low = [110 * 2 ** (k / 2) for k in range(10)]
    hi = sum(magnitude(xs, f) for f in probe)
    return hi / (hi + sum(magnitude(xs, f) for f in low) + 1e-12)


class Prism(unittest.TestCase):
    def synth(self, **params):
        s = Synth("prism", **params)
        self.addCleanup(s.close)
        return s

    def play(self, s, note=57, n=SR // 2, vel=0.9):
        s.e.note_on(note, vel)
        return s.left(n)

    def test_in_tune_and_quiet_after(self):
        s = self.synth(a_position=0.0, f1_type=0)          # a sine, unfiltered
        x = self.play(s)[SR // 8:]
        self.assertLess(abs(cents(peak_hz(x, 200.0, 240.0), 220.0)), 5)
        s.e.note_off(57)
        s.left(SR)
        self.assertLess(rms(s.left(4096)), 1e-5)

    def test_oscillator_pitch_controls(self):
        for params, hz in (({"a_octave": 1}, 440.0), ({"a_semi": 7}, 220 * 2 ** (7 / 12)), ({"a_fine": 50}, 220 * 2 ** (0.5 / 12))):
            s = self.synth(a_position=0.0, f1_type=0, **params)
            x = self.play(s)[SR // 8:]
            self.assertLess(abs(cents(peak_hz(x, hz * 0.9, hz * 1.1), hz)), 6, params)

    def test_b_adds_and_b_alone(self):
        s = self.synth(a_level=0.0, b_level=0.8, b_position=0.0, b_octave=-1, f1_type=0)
        x = self.play(s)[SR // 8:]
        self.assertLess(abs(cents(peak_hz(x, 100.0, 120.0), 110.0)), 6)
        silent = self.synth(a_level=0.0, b_level=0.0)
        self.assertLess(rms(self.play(silent)), 1e-6)

    def test_sub_and_noise(self):
        s = self.synth(a_level=0.0, sub_level=0.8, f1_type=0)
        x = self.play(s)[SR // 8:]
        self.assertLess(abs(cents(peak_hz(x, 100.0, 120.0), 110.0)), 6)   # an octave under A
        n = self.synth(a_level=0.0, noise_level=0.8, f1_type=0)
        self.assertGreater(rms(self.play(n)), 0.01)

    def test_filters(self):
        saw = {"a_position": 0.5}                           # the table's saw: plenty above 4 kHz
        open_ = bright(self.play(self.synth(f1_type=0, **saw), note=45))
        low = bright(self.play(self.synth(f1_type=2, f1_cutoff=500.0, **saw), note=45))
        high = self.play(self.synth(f1_type=4, f1_cutoff=3000.0, **saw), note=45)
        self.assertLess(low, open_ * 0.2)
        self.assertGreater(bright(high), open_)
        comb = self.play(self.synth(f1_type=7, f1_cutoff=300.0, f1_reso=0.9, **saw), note=45)
        self.assertGreater(rms(comb), 0.005)
        mixed = bright(self.play(self.synth(f1_type=2, f1_cutoff=500.0, f1_mix=0.5, **saw), note=45))
        self.assertGreater(mixed, low)                      # MIX lets some through untouched

    def test_routes(self):
        # ENV 2 opens the filter: bright at the start, dull after the decay
        s = self.synth(a_position=0.5, f1_type=2, f1_cutoff=200.0, env2_attack=0.5, env2_decay=150.0,
                       env2_sustain=0.0, mod1_source=2, mod1_dest=17, mod1_amount=0.9)
        x = self.play(s, note=45, n=SR)
        self.assertGreater(bright(x[:4096]), bright(x[SR // 2:SR // 2 + 4096]) * 3)
        # LFO 1 moves A's position as heard
        s = self.synth(lfo1_rate=4.0, mod1_source=4, mod1_dest=4, mod1_amount=0.5)
        s.e.note_on(57, 0.9)
        seen = []
        for _ in range(24):
            s.left(1000)
            seen.append(s.e.readout(s.slot.index, 0))
        self.assertGreater(max(seen) - min(seen), 0.3)      # swept, as heard
        self.assertGreater(max(s.e.readout(s.slot.index, 10) for _ in range(1)), -1.01)
        # a MACRO routed to pitch: a whole step up at 1/24
        s = self.synth(a_position=0.0, f1_type=0, macro1=1.0, mod1_source=10, mod1_dest=31, mod1_amount=2 / 48)
        x = self.play(s)[SR // 8:]
        self.assertLess(abs(cents(peak_hz(x, 230.0, 260.0), 220 * 2 ** (2 / 12))), 8)

    def test_unison_spreads(self):
        s = self.synth(a_unison=7, a_detune=30.0, a_width=1.0)
        s.e.note_on(57, 0.9)
        st = s.render(SR // 2)
        left, right = st[0::2], st[1::2]
        diff = sum((a - b) ** 2 for a, b in zip(left, right))
        self.assertGreater(diff, 1e-3)                      # the copies spread out

    def test_one_table_morphs_to_another(self):
        """To one an octave up, made beside the sound and taken away again."""
        from pocketry.prismo.service import MAGIC_COMMIT, MAGIC_MORPH, READ_PENDING
        s = self.synth(a_position=0.0, a_random=0, f1_type=0, a_morph=1)

        def tell(*what):
            s.e.load_sample(s.slot.index, (C.c_float * len(what))(*what), len(what), float(SR))

        def heard():
            """How much there is of the note, and of the octave over it."""
            s.e.reset()
            x = self.play(s)[SR // 8:]
            return magnitude(x, 220.0), magnitude(x, 440.0)
        low, high = heard()
        self.assertGreater(low, 20 * high)
        tell(MAGIC_MORPH["a"], 512.0, *(math.sin(4 * math.pi * i / 512) for i in range(512)))
        until = time.monotonic() + 10
        while s.e.readout(s.slot.index, READ_PENDING) > 0 and time.monotonic() < until:
            time.sleep(.002)
        tell(MAGIC_COMMIT, 0.0)
        low, high = heard()
        self.assertGreater(high, 20 * low)
        tell(MAGIC_MORPH["a"], 0.0)
        low, high = heard()
        self.assertGreater(low, 20 * high)

    def test_wavetable_into_b(self):
        n = 2048
        frames = []
        for f in range(4):
            frames += [math.sin(2 * math.pi * (f + 1) * i / n) for i in range(n)]
        buf = (C.c_float * (2 + len(frames)))(7179.0, float(n), *frames)
        s = self.synth(a_level=0.0, b_level=0.8, b_position=1.0, f1_type=0)
        s.e.load_sample(s.slot.index, buf, len(buf), float(SR))
        x = self.play(s)[SR // 8:]
        self.assertLess(abs(cents(peak_hz(x, 800.0, 960.0), 880.0)), 6)    # the fourth frame: 4x the pitch

    def test_bounded_and_affordable(self):
        import time
        s = self.synth(a_unison=7, b_level=0.8, b_unison=7, sub_level=0.5, noise_level=0.3, f1_type=2,
                       f2_type=7, f1_reso=1.0, f2_reso=1.0, f1_drive=1.0)
        for n in (36, 43, 48, 55, 60, 64, 67, 72):
            s.e.note_on(n, 1.0)
        t0 = time.perf_counter()
        x = s.render(SR)
        took = time.perf_counter() - t0
        self.assertTrue(all(math.isfinite(v) for v in x))
        self.assertLessEqual(max(abs(v) for v in x), 1.0)
        self.assertLess(took, 2.0)                          # eight voices, everything on: under twice real time


if __name__ == "__main__":
    unittest.main()


from test_screens import AppCase  # noqa: E402

from pocketry.prismo import Prismo  # noqa: E402


class PrismInTheApp(AppCase):
    def setUp(self):
        super().setUp()
        Prismo(self.audio)
        self.audio.load_plugin("pk_prism")
        self.audio.add("prism", "pad")

    def test_a_table_for_each_oscillator(self):
        self.assertEqual(self.audio.load_wavetable("pad", "Formant", osc="b"), self.audio.engine.readout(
            self.audio.engine.slot("pad").index, 3))
        self.assertEqual(self.audio.engine.readout(self.audio.engine.slot("pad").index, 2), 64)   # A: still built in
        self.assertEqual(self.audio._dump_wavetables(), {"pad:b": "Formant"})
        with self.assertRaises(ValueError):
            self.audio.load_wavetable("pad", "Formant", osc="d")
        self.audio.wavetables.clear()
        self.audio._load_wavetables({"pad:b": "Bell"})
        self.assertIn("pad:b", self.audio.wavetables)

    def test_presets_bring_their_tables(self):
        import json
        import tempfile
        from pathlib import Path
        from pocketry.audio.host.presets import Preset
        doc = {"version": 1, "module": "prism", "name": "t", "values": {"a_level": 0.5},
               "wavetables": {"a": "Harmonics", "b": "Bell"}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.json"
            path.write_text(json.dumps(doc))
            self.assertEqual(self.audio.presets.load("pad", Preset("t", "prism", path, False)), [])
        self.assertEqual(sorted(self.audio.wavetables), ["pad", "pad:b"])
        self.assertEqual(self.audio.params["pad.a_level"].value, 0.5)

    def test_a_preset_starts_from_the_defaults(self):
        # a patch names only what differs (docs/patch-format.md in Prismo), so nothing of the last one stays
        self.audio.presets.load("pad", "Strand seven")
        slot = self.audio.engine.slot("pad").index
        self.assertEqual(self.audio.engine.readout(slot, 2), 100)
        self.audio.params.set("pad.fx3_type", 2.0)
        self.audio.presets.load("pad", "Bent sine")
        self.assertEqual(self.audio.engine.readout(slot, 2), 64)   # the built-in table again
        self.assertNotIn("pad", self.audio.wavetables)
        self.assertEqual(self.audio.params["pad.fx3_type"].value, 0.0)
        self.assertEqual(self.audio.params["pad.f1_type"].value, 0.0)

    def test_a_presets_own_tables_sit_beside_it(self):
        import json
        import tempfile
        from pathlib import Path
        from pocketry.audio.host import wavetables as wt
        from pocketry.audio.host.presets import Preset
        with tempfile.TemporaryDirectory() as d:
            src = wt.resolve("Bell")
            (Path(d) / "tables").mkdir()
            (Path(d) / "tables" / "mine.wav").write_bytes(Path(src).read_bytes())
            path = Path(d) / "t.json"
            path.write_text(json.dumps({"version": 1, "module": "prism", "name": "t", "values": {},
                                        "wavetables": {"b": "tables/mine.wav"}}))
            self.assertEqual(self.audio.presets.load("pad", Preset("t", "prism", path, False)), [])
            self.assertEqual(self.audio.wavetables["pad:b"], str(Path(d) / "tables" / "mine.wav"))
