"""Root detection, the beat grid and quantized recording, measured.

Root: pitches found within a cent (pure, harmonic, missing fundamental,
low, high, another rate), nothing claimed for noise, a drum or a chord
said to be unsure; ROOT and FINE set so the root key plays exactly in
tune; pads tuned to a note; automatic only when sure; the library shows it.
Beats: the grid, chops every sixteenth, hits snapped to the grid, a loop's
tempo, and LOOP BEATS holding a loop to whole beats as the tempo changes.
Recording: notes keep 0, 50 or 100% of their timing, play back where
they were kept, quantize afterwards, and survive saving.
python3 -m unittest discover -s tests -v
"""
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

from pocketry.audio import Sequencer, Transport, chop, pad_id  # noqa: E402
from pocketry.audio.host.kit import grid, loop_bpm  # noqa: E402
from pocketry.audio.host.pitch import detect  # noqa: E402
from pocketry.audio.host.samples import Sample  # noqa: E402
from test_library import write_wav  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_sampler import Rig, max_step, tone  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import cents, peak_hz  # noqa: E402

SR = 48000


def sample_of(fn, seconds=1.0, rate=SR):
    n = int(seconds * rate)
    return Sample((C.c_float * n)(*[fn(i / rate) for i in range(n)]), n, rate)


def sine(hz, amp=0.5):
    return lambda t: amp * math.sin(2 * math.pi * hz * t)


class DetectTests(unittest.TestCase):
    def check(self, sample, hz, within=1.0):
        found = detect(sample)
        self.assertIsNotNone(found)
        self.assertLess(abs(cents(found.hz, hz)), within)
        return found

    def test_pure_tones_low_to_high_and_other_rates(self):
        for hz in (41.2, 110.0, 452.0, 1046.5):
            self.check(sample_of(sine(hz)), hz)
        self.check(sample_of(sine(452.0), rate=22050), 452.0)
        self.check(sample_of(sine(1760.0)), 1760.0, within=2.0)

    def test_name_and_cents(self):
        found = self.check(sample_of(sine(452.0)), 452.0)
        self.assertEqual((found.name, found.nearest, round(found.cents)), ("A4", 69, 47))
        self.assertGreater(found.confidence, 0.95)

    def test_harmonic_sounds_and_a_missing_fundamental(self):
        saw = sample_of(lambda t: 0.3 * sum(math.sin(2 * math.pi * 110 * k * t) / k for k in range(1, 20)))
        self.check(saw, 110.0)
        pluck = sample_of(lambda t: 0.6 * math.exp(-t * 3) * sum(math.sin(2 * math.pi * 196 * k * t) * 0.7 ** k
                                                                for k in range(1, 8)))
        self.check(pluck, 196.0)
        strong_octave = sample_of(lambda t: 0.2 * math.sin(2 * math.pi * 330 * t) + 0.5 * math.sin(2 * math.pi * 660 * t))
        self.check(strong_octave, 330.0, within=3.0)   # not an octave up
        missing = sample_of(lambda t: 0.3 * sum(math.sin(2 * math.pi * 220 * k * t) for k in (2, 3, 4, 5)))
        self.check(missing, 220.0)                      # heard at 220, as an ear would

    def test_no_pitch_claimed_for_noise_and_silence(self):
        rng = random.Random(4)
        self.assertIsNone(detect(sample_of(lambda t: rng.uniform(-0.5, 0.5))))
        self.assertIsNone(detect(sample_of(lambda t: 0.0)))

    def test_a_chord_or_a_drum_is_unsure(self):
        chord = detect(sample_of(lambda t: 0.2 * sum(math.sin(2 * math.pi * f * t) for f in (261.63, 329.63, 392.0))))
        self.assertEqual(chord.name, "C4")              # named by its lowest note ...
        self.assertLess(chord.confidence, 0.85)         # ... but not set by itself
        kick = detect(sample_of(lambda t: 0.9 * math.exp(-t * 18) * math.sin(2 * math.pi * (55 + 90 * math.exp(-t * 30)) * t)))
        self.assertTrue(kick is None or kick.confidence < 0.85)

    def test_a_part_of_a_sample(self):
        two = sample_of(lambda t: 0.5 * math.sin(2 * math.pi * (220 if t < 0.5 else 330) * t))
        self.assertLess(abs(cents(detect(two, 0.0, 0.5).hz, 220)), 1.0)
        self.assertLess(abs(cents(detect(two, 0.5, 1.0).hz, 330)), 1.0)


class RootServiceTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_sampler")
        self.audio.add("sampler", "keys")

    def load(self, hz, name="t.wav", seconds=1.0):
        path = write_wav(self.dir / name, seconds, hz=hz)
        self.audio.load_sample("keys", path)
        return path

    def test_the_root_key_then_plays_in_tune(self):
        self.load(452.0)
        found = self.audio.detect_root("keys")
        p = self.audio.params
        self.assertEqual(p["keys.root"].value, 69)
        self.assertAlmostEqual(p["keys.fine"].value, -found.cents, places=3)
        e = self.audio.engine
        e.reset()
        e.note_on(69, 1.0, slot=e.slot("keys").index)
        buf = (C.c_float * (2 * 16384))()
        e.render_multi(buf, 16384, 2)
        x = [buf[2 * i] for i in range(2000, 16384)]
        self.assertLess(abs(cents(peak_hz(x, 420, 460), 440.0)), 1.0)
        self.app.undo()  # one step
        self.assertEqual((p["keys.root"].value, p["keys.fine"].value), (60, 0))

    def test_automatic_only_when_sure_and_allowed(self):
        self.load(110.0)
        self.assertIsNotNone(self.audio._auto_root("keys"))
        self.assertEqual(self.audio.params["keys.root"].value, 45)
        rng = random.Random(2)
        noise = self.dir / "noise.wav"
        write_wav(noise, 0.5, hz=0, amp=0.0)
        self.audio.load_sample("keys", noise)
        self.assertIsNone(self.audio._auto_root("keys"))
        self.assertEqual(self.audio.params["keys.root"].value, 45)  # left alone
        self.load(220.0)
        self.app.settings.set("sampler.auto_root", False)
        self.assertIsNone(self.audio._auto_root("keys"))
        self.app.settings.set("sampler.auto_root", True)
        self.audio.params.set("keys.mode", 1)  # a kit has pads, not a root
        self.assertIsNone(self.audio._auto_root("keys"))
        del rng

    def test_pads_tuned_to_a_note(self):
        files = [write_wav(self.dir / f"{n}.wav", 0.4, hz=hz) for n, hz in (("a", 220.0), ("b", 330.0))]
        silent = write_wav(self.dir / "s.wav", 0.4, amp=0.0)
        self.audio.load_kit("keys", files + [silent])
        self.assertEqual(self.audio.tune_pads("keys", 60), 2)
        p = self.audio.params
        for pad, hz in ((0, 220.0), (1, 330.0)):
            want = 60 - (69 + 12 * math.log2(hz / 440))
            self.assertAlmostEqual(p[pad_id("keys", pad, "tune")].value, want, delta=0.02)
        self.assertEqual(p[pad_id("keys", 2, "tune")].value, 0.0)

    def test_the_library_knows_each_samples_note(self):
        lib = self.audio.library
        write_wav(self.audio.samples_dir / "a3.wav", 0.5, hz=220.0)
        write_wav(self.audio.samples_dir / "hush.wav", 0.5, amp=0.0)
        lib.scan()
        a3 = lib.get("samples:a3.wav")
        self.assertAlmostEqual(a3.pitch, 57.0, delta=0.02)
        self.assertGreater(a3.pitch_confidence, 0.85)
        self.assertIsNone(lib.get("samples:hush.wav").pitch)
        from pocketry.audio.ui.browser import describe
        self.assertIn("A3 +0ct", describe(a3))

    def test_menu_items(self):
        self.load(220.0)
        labels = [label for label, _ in self.audio._menu_items()]
        self.assertIn("Detect root (keys)", labels)
        self.assertIn("Tune pads to root (keys)", labels)


class BeatTests(unittest.TestCase):
    def test_grid_and_loop_tempo(self):
        s = Sample((C.c_float * SR * 2)(), 2 * SR, SR)
        lines = grid(s, 120.0, 0.25)
        self.assertEqual(len(lines), 16)
        self.assertAlmostEqual((lines[1] - lines[0]) * (2 * SR - 1) / SR, 0.125, places=6)
        self.assertAlmostEqual(loop_bpm(2.0), 120.0)
        self.assertAlmostEqual(loop_bpm(1.5), 160.0)
        self.assertAlmostEqual(loop_bpm(4.8), 100.0)

    def test_chop_every_sixteenth(self):
        s = Sample((C.c_float * SR * 2)(), 2 * SR, SR)
        regions = chop(s, 16, "beats", bpm=120.0)
        self.assertEqual(len(regions), 16)
        for i, (a, b) in enumerate(regions):
            self.assertAlmostEqual(a * (2 * SR - 1) / SR, i * 0.125, places=6)
        self.assertEqual(len(chop(s, 16, "beats", bpm=120.0, division=1.0)), 4)
        with self.assertRaises(ValueError):
            chop(s, 16, "beats")

    def test_hits_snap_to_the_grid(self):
        n = 2 * SR
        data = [0.0] * n
        hits = [0.0, 0.258, 0.49, 0.77, 1.12]  # near 0.25, 0.5, 0.75; 1.12 is between lines
        for t in hits:
            at = int(t * SR)
            for i in range(4000):
                data[at + i] += 0.8 * math.exp(-i / 800) * math.sin(2 * math.pi * 180 * i / SR)
        s = Sample((C.c_float * n)(*data), n, SR)
        loose = [a * (n - 1) / SR for a, _ in chop(s, 16, "transients")]
        tight = [a * (n - 1) / SR for a, _ in chop(s, 16, "transients", bpm=120.0, division=0.5, snap=True)]
        self.assertEqual(len(loose), 5)
        for got, want in zip(tight, [0.0, 0.25, 0.5, 0.75, 1.0]):
            self.assertAlmostEqual(got, want, places=4)


class LoopBeatsTests(unittest.TestCase):
    def test_the_loop_lasts_whole_beats_and_follows_the_tempo(self):
        """A rising ramp, looped from its start: each repeat begins at the
        same value, one beat apart."""
        n = 2 * SR
        ramp = [0.6 * i / n for i in range(n)]
        r = Rig(ramp, loop=1, loop_start=0.0, xfade=0.0, loop_beats=3)  # 1 beat
        try:
            r.e.set_tempo(120.0)
            r.render(64)
            r.settle()
            r.on(60)
            x = r.left(3 * SR)
            drops = [i for i in range(1, len(x)) if x[i] < x[i - 1] - 0.05]
            gaps = [b - a for a, b in zip(drops, drops[1:])]
            self.assertTrue(gaps and all(abs(g - SR // 2) <= 1 for g in gaps), gaps[:5])  # 0.5 s at 120
            r.e.set_tempo(80.0, anchor_frame=r.e.frames)
            r.render(64)
            x = r.left(3 * SR)
            drops = [i for i in range(1, len(x)) if x[i] < x[i - 1] - 0.05]
            gaps = [b - a for a, b in zip(drops, drops[1:])]
            self.assertTrue(gaps and all(abs(g - 36000) <= 1 for g in gaps), gaps[:5])  # 0.75 s at 80
        finally:
            r.close()

    def test_free_leaves_it_to_end(self):
        r = Rig(tone(437.0, 0.5), loop=1, loop_start=0.5, xfade=20.0, loop_beats=0)
        try:
            r.on(60)
            x = r.left(SR)
            self.assertLess(max_step(x[2000:]), 1.5 * 2 * math.pi * 437 / SR * 0.5)
        finally:
            r.close()


class RecordingTests(unittest.TestCase):
    """At 120 BPM a sixteenth is 6000 frames; the transport starts at 0."""

    def setUp(self):
        self.e = FakeEngine()
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.bass = self.seq.add_track("bass", slot="bass")
        self.seq.play()

    def record_at(self, frame, note=60):
        self.e.frames = frame
        return self.seq.record_note(self.bass, note, 0.9)

    def played(self, note):
        self.seq.advance(10 ** 6)
        return sorted(w for _, n, _v, _s, w in self.e.of("on") if n == note)

    def test_full_strength_snaps(self):
        self.assertEqual(self.record_at(3 * 6000 + 1500, 62), 3)   # a quarter step late
        self.assertEqual(self.bass.steps[3].offset, 0.0)
        self.assertEqual(self.played(62)[0], (16 + 3) * 6000)      # next pass, on the step

    def test_half_strength_keeps_half_the_feel(self):
        self.seq.quantize = 0.5
        self.record_at(5 * 6000 - 2000, 64)                        # a third of a step early
        self.assertAlmostEqual(self.bass.steps[5].offset, -1 / 6, places=6)
        self.assertEqual(self.played(64)[0], (16 + 5) * 6000 - 1000)

    def test_no_quantize_keeps_it_all_and_quantize_later(self):
        self.seq.quantize = 0.0
        self.record_at(7 * 6000 + 2400, 65)
        self.assertAlmostEqual(self.bass.steps[7].offset, 0.4, places=6)
        self.assertEqual(self.played(65)[0], (16 + 7) * 6000 + 2400)
        self.bass.quantize(0.5)
        self.assertAlmostEqual(self.bass.steps[7].offset, 0.2, places=6)
        self.bass.quantize()
        self.assertEqual(self.bass.steps[7].offset, 0.0)

    def test_swing_is_the_grid(self):
        self.seq.swing = 66.0                                        # odd steps 0.32 of a step late
        self.seq.quantize = 0.0
        self.record_at(1 * 6000 + 1920, 67)                          # right on the swung step 1
        self.assertAlmostEqual(self.bass.steps[1].offset, 0.0, places=6)

    def test_an_early_step_is_scheduled_in_time(self):
        self.bass.set(4, 60)
        self.bass.steps[4].offset = -0.4
        self.seq.advance(4 * 6000 - 2400 + 1)                        # the horizon just reaches it
        self.assertEqual([w for _, n, _v, _s, w in self.e.of("on")], [4 * 6000 - 2400])

    def test_offsets_and_strength_are_saved(self):
        self.seq.quantize = 0.25
        self.bass.set(2, 60)
        self.bass.steps[2].offset = 0.125
        other = Sequencer(FakeEngine(), fake_params())
        other.add_track("bass", slot="bass")
        other.load_dict(self.seq.to_dict())
        self.assertEqual((other.quantize, other.track("bass").steps[2].offset), (0.25, 0.125))


if __name__ == "__main__":
    unittest.main()
