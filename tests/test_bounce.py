"""Bouncing, measured: the mix file, stems that add up to it, passes that
repeat sample for sample, the device paused for the duration, and the
music layer's song bounce (length, seeded chance, playback picked up
after).
python3 -m unittest discover -s tests -v
"""
import array
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from pocketry.audio import Audio  # noqa: E402
from pocketry.core.app import App  # noqa: E402
from pocketry.audio import Music  # noqa: E402

SR = 48000


def read(path):
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 2, SR)
        return array.array("h", w.readframes(w.getnframes()))


def peak(x):
    return max((abs(v) for v in x), default=0)


class BounceCase(unittest.TestCase):
    """Two plucked strings ("low", "high") on channels 0 and 1 (strips "lo", "hi"), both sending to a delay on bus A."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.app = App("Test", self.dir / "app")
        a = self.audio = Audio(self.app, backend="null")
        a.load_plugin("pk_prismo_instruments")
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            a.load_plugin(_lib)
        a.add("string", "low", 0)
        a.add("string", "high", 1)
        a.add("delay", "echo", "a")
        a.mixer.channel(0, "lo")
        a.mixer.channel(1, "hi")
        a.mixer.bus("a", "ret")
        for pid, v in {"low.level": 0.4, "high.level": 0.3, "lo.send_a": 0.5, "hi.send_a": 0.5, "hi.pan": 0.6,
                       "echo.mix": 1.0, "echo.time": 123.4, "echo.feedback": 0.4, "hi.output": 1}.items():
            a.params.set(pid, v)

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def notes(self):
        """Prepare: the same two notes at the start of every pass."""
        e = self.audio.engine
        e.note_on(48, 0.9, slot=e.slot("low").index)
        e.note_on(67, 0.8, slot=e.slot("high").index)


class AudioBounceTests(BounceCase):
    def test_the_mix_is_the_requested_length_and_has_sound(self):
        paths = self.audio.bounce(0.5, self.dir / "mix.wav", prepare=self.notes)
        self.assertEqual(paths, [self.dir / "mix.wav"])
        x = read(paths[0])
        self.assertEqual(len(x), 2 * SR // 2)
        self.assertGreater(peak(x), 3000)

    def test_stems_add_up_to_the_mix(self):
        paths = self.audio.bounce(0.5, self.dir / "song.wav", stems=True, prepare=self.notes)
        self.assertEqual([p.name for p in paths],
                         ["song.wav", "song - lo.wav", "song - hi.wav", "song - ret.wav"])
        mix, *stems = [read(p) for p in paths]
        for s in stems:
            self.assertGreater(peak(s), 500)  # each one carries its own part
        worst = max(abs(m - sum(s[i] for s in stems)) for i, m in enumerate(mix))
        self.assertLessEqual(worst, len(stems))  # rounding of each file, nothing more

    def test_a_stem_is_its_strip_alone(self):
        self.audio.params.set("hi.level", -70.0)  # off: its stem is silent, its send too
        self.audio.params.set("hi.send_a", 0.0)
        paths = self.audio.bounce(0.3, self.dir / "s.wav", stems=True, prepare=self.notes)
        self.assertEqual(peak(read(paths[2])), 0)
        self.assertGreater(peak(read(paths[1])), 500)

    def test_passes_repeat_exactly(self):
        a = read(self.audio.bounce(0.6, self.dir / "a.wav", prepare=self.notes)[0])
        b = read(self.audio.bounce(0.6, self.dir / "b.wav", prepare=self.notes)[0])
        self.assertEqual(a, b)

    def test_separate_outputs_are_folded_in_and_put_back(self):
        """hi goes to OUT 3-4 live; a bounce still has it in the mix, and
        the routing is as it was afterwards."""
        e = self.audio.engine
        out = self.audio.params["hi.output"]
        mix = read(self.audio.bounce(0.3, self.dir / "m.wav", prepare=self.notes)[0])
        e.reset()
        e.note_on(67, 0.8, slot=e.slot("high").index)
        import ctypes as C
        buf = (C.c_float * (1024 * 4))()
        e.render_multi(buf, 1024, 4)
        self.assertGreater(max(abs(buf[i]) for i in range(2, 4096, 4)), 0.01)  # back on its own pair
        self.assertEqual(e.param_live(out.slot.index, out.spec.index), 1.0)
        self.assertGreater(peak(mix), 3000)

    def test_the_device_is_paused_for_the_bounce_and_resumed(self):
        backend = self.audio.backend
        seen = []
        real_render = self.audio.engine.render_multi

        def spy(buf, frames, channels):
            seen.append(backend._paused)
            real_render(buf, frames, channels)

        self.audio.engine.render_multi = spy
        try:
            self.audio.bounce(0.1, self.dir / "p.wav")
        finally:
            del self.audio.engine.render_multi
        self.assertTrue(seen and all(seen))
        self.assertFalse(backend._paused)
        self.assertFalse(self.audio.bouncing)

    def test_changes_from_other_threads_wait_for_the_end(self):
        """A knob turned and a note played mid-bounce: not in the file, and
        the knob's value arrives once it is done."""
        import threading
        e = self.audio.engine
        ref = read(self.audio.bounce(0.4, self.dir / "ref.wav", prepare=self.notes)[0])
        blocks = []
        played = []

        def meddle(frames):
            blocks.append(frames)
            if len(blocks) == 10:
                def ui():
                    self.audio.params.set("lo.level", -70.0)
                    played.append(e.note_on(60, 1.0))
                t = threading.Thread(target=ui)
                t.start()
                t.join()

        got = read(self.audio.bounce(0.4, self.dir / "got.wav", prepare=self.notes, before_block=meddle)[0])
        self.assertEqual(played, [False])  # the note was refused, not queued for later
        self.assertEqual(got, ref)
        strip = self.audio.params["lo.level"]
        self.assertEqual(e.get_param(strip.slot.index, strip.spec.index), -70.0)
        self.assertFalse(e.held)

    def test_one_bounce_at_a_time(self):
        with self.audio.engine.hold():
            with self.assertRaises(RuntimeError):
                from pocketry.audio.host.bounce import bounce
                bounce(self.audio, self.dir / "x.wav", 0.1)
            self.assertFalse(self.audio.backend._paused)

    def test_a_background_bounce_reports_back(self):
        import threading
        got = threading.Event()
        result = []
        self.audio.bounce(0.2, self.dir / "bg.wav", background=True,
                          done=lambda r: (result.append(r), got.set()))
        self.assertTrue(got.wait(10))
        self.assertEqual(result[0], [self.dir / "bg.wav"])
        self.assertFalse(self.audio.bouncing)

    def test_a_background_bounce_that_breaks_reports_back(self):
        import threading
        got, result = threading.Event(), []

        def broken():
            raise KeyError("an app's own mistake")
        with self.assertLogs("pocketry", "ERROR"):
            self.audio.bounce(0.2, self.dir / "bg.wav", prepare=broken, background=True,
                              done=lambda r: (result.append(r), got.set()))
            self.assertTrue(got.wait(5))
        self.assertIsInstance(result[0], KeyError)
        self.assertFalse(self.audio.bouncing)

    def test_the_default_path_is_a_new_file_in_bounces(self):
        p1 = self.audio.bounce(0.05)[0]
        p2 = self.audio.bounce(0.05)[0]
        self.assertEqual(p1.parent, self.audio.bounces_dir)
        self.assertNotEqual(p1, p2)


class ResampleTests(BounceCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_sampler")
        self.audio.add("sampler", "re", 2)

    def test_the_mix_into_a_sampler(self):
        path = self.audio.resample("re", 0.5, prepare=self.notes)
        self.assertEqual(path.parent, self.audio.recordings_dir)
        s = self.audio.samples["re"]
        self.assertEqual(s.frames, SR // 2)
        mix = read(self.audio.bounce(0.5, self.dir / "ref.wav", prepare=self.notes)[0])
        left = [s.data[i] for i in range(0, 2000)]
        self.assertAlmostEqual(max(abs(v) for v in left), max(abs(mix[2 * i]) for i in range(2000)) / 32767, delta=0.02)

    def test_one_strip_and_a_chop(self):
        path = self.audio.resample("re", 0.5, strip="hi", prepare=self.notes, chop="even")
        self.assertTrue(path.name.startswith("RESAMPLE"))
        self.assertEqual(len(list(path.parent.glob("*.wav"))), 1)  # no mix, no stray stem name
        self.assertEqual(self.audio.params["re.mode"].value, 1.0)
        self.assertGreater(self.audio.samples["re"].peaks(1)[0][1], 0.05)


class MusicBounceTests(BounceCase):
    def setUp(self):
        super().setUp()
        self.music = Music(self.app, bpm=120.0)
        lo = self.music.add_track("lo", slot="low")
        hi = self.music.add_track("hi", slot="high")
        for i in range(0, 16, 4):
            lo.set(i, 36 + i, velocity=0.9, gate=0.5)
        for i in range(16):
            hi.set(i, 72, velocity=0.7, gate=0.3, chance=0.5)  # chance: a seeded bounce must still repeat

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def test_length_is_whole_bars_of_the_longest_track_plus_the_tail(self):
        self.assertEqual(self.music.song_beats(), 4.0)
        self.music.sequencer.track("hi").length = 24  # 6 beats: two bars
        self.assertEqual(self.music.song_beats(), 8.0)
        x = read(self.music.bounce(self.dir / "s.wav", tail=0.5)[0])
        self.assertEqual(len(x) // 2, int((8 * 0.5 + 0.5) * SR))

    def test_stems_line_up_and_chance_repeats(self):
        paths = self.music.bounce(self.dir / "song.wav", tail=0.5, stems=True)
        mix, *stems = [read(p) for p in paths]
        self.assertGreater(peak(stems[1]), 500)
        worst = max(abs(m - sum(s[i] for s in stems)) for i, m in enumerate(mix))
        self.assertLessEqual(worst, len(stems))
        again = read(self.music.bounce(self.dir / "again.wav", tail=0.5)[0])
        self.assertEqual(again, mix)
        other = read(self.music.bounce(self.dir / "other.wav", tail=0.5, seed=99)[0])
        self.assertNotEqual(other, mix)  # a different seed rolls the chance steps differently

    def test_playback_picks_up_again(self):
        self.music.play()
        self.music.bounce(self.dir / "s.wav", tail=0.1)
        self.assertTrue(self.music.playing)
        self.assertFalse(self.music._offline)
        self.music.stop()
        self.music.bounce(self.dir / "s2.wav", tail=0.1)
        self.assertFalse(self.music.playing)

    def test_edits_during_a_bounce_are_not_in_it(self):
        ref = read(self.music.bounce(self.dir / "ref.wav", tail=0.2)[0])
        lo = self.music.sequencer.track("lo")
        calls = []
        real_bounce = self.audio.bounce

        def spy(*a, **kw):  # edit the live sequence once the bounce has its copy
            lo.clear()
            self.music.set_bpm(90.0)
            calls.append(1)
            return real_bounce(*a, **kw)

        self.audio.bounce = spy
        try:
            got = read(self.music.bounce(self.dir / "got.wav", tail=0.2)[0])
        finally:
            del self.audio.bounce
        self.assertEqual(calls, [1])
        self.assertEqual(got, ref)
        import ctypes as C
        self.audio.engine.render_multi((C.c_float * 128)(), 64, 2)
        self.assertEqual(self.audio.engine.bpm, 90.0)  # the new tempo arrives afterwards

    def test_resample_the_song_into_a_sampler(self):
        self.audio.load_plugin("pk_sampler")
        self.audio.add("sampler", "re", 2)
        take = self.music.resample("re")
        self.assertEqual(self.audio.samples["re"].frames, 2 * SR)   # one bar at 120, no tail
        self.assertEqual(Path(self.audio.samples["re"].path), take)
        self.assertIn("Resample into re", [label for label, _ in self.music._menu_items()])

    def test_menu_offers_both_bounces(self):
        labels = [label for label, _ in self.music._menu_items()]
        self.assertIn("Bounce song", labels)
        self.assertIn("Bounce stems", labels)


if __name__ == "__main__":
    unittest.main()
