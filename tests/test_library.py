"""The sample library: indexing and keeping the index current, what it
measures, favourites and recent use surviving rescans and a damaged index,
search, auditioning in the engine (exact output, the swap fade, freeing
buffers, never in a bounce), and the browser driven by buttons.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import json
import math
import os
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import SampleBrowser  # noqa: E402
from pocketry.audio.host import library as library_mod  # noqa: E402
from pocketry.audio.host.library import SampleLibrary  # noqa: E402
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.core.files import FileStore  # noqa: E402
from test_screens import AppCase  # noqa: E402

SR = 48000


def write_wav(path, seconds=0.25, channels=1, rate=SR, amp=0.5, hz=220.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(seconds * rate)
    data = array.array("h")
    for i in range(n):
        v = int(amp * 32767 * math.sin(2 * math.pi * hz * i / rate))
        data.extend([v] * channels)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return path


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return False


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.files = FileStore()
        self.samples = self.files.add_root("samples", self.dir / "samples")
        self.recs = self.files.add_root("recordings", self.dir / "recordings")
        self.files.add_root("projects", self.dir / "projects")  # not a sample root
        self.index = self.dir / "library.json"
        write_wav(self.samples / "drums" / "kick 808.wav", 0.5, amp=0.9)
        write_wav(self.samples / "drums" / "snare.wav", 0.25, channels=2, amp=0.25)
        write_wav(self.samples / "pad.wav", 2.0, rate=44100)
        write_wav(self.recs / "IN 1.wav", 1.0)
        write_wav(self.dir / "projects" / "not a sample.wav")
        (self.samples / "notes.txt").write_text("hi")
        write_wav(self.samples / ".hidden.wav")
        self.lib = SampleLibrary(self.files, self.index)

    def tearDown(self):
        self._tmp.cleanup()

    def names(self, items):
        return [i.name for i in items]


class IndexTests(LibraryCase):
    def test_scan_finds_samples_in_sample_roots_only(self):
        self.assertEqual(self.lib.scan(), 4)
        self.assertEqual(sorted(i.key for i in self.lib.query()),
                         ["recordings:IN 1.wav", "samples:drums/kick 808.wav", "samples:drums/snare.wav",
                          "samples:pad.wav"])

    def test_measurements(self):
        self.lib.scan()
        pad = self.lib.get("samples:pad.wav")
        self.assertEqual((pad.sample_rate, pad.channels, pad.folder), (44100, 1, ""))
        self.assertAlmostEqual(pad.seconds, 2.0, places=3)
        self.assertAlmostEqual(pad.peak_db, 20 * math.log10(0.5), delta=0.1)
        snare = self.lib.get(self.samples / "drums" / "snare.wav")  # by path too
        self.assertEqual((snare.channels, snare.folder), (2, "drums"))
        cols = snare.overview(300)
        self.assertEqual(len(cols), 300)
        self.assertAlmostEqual(max(hi for _lo, hi in cols), 0.25, delta=0.01)
        self.assertAlmostEqual(min(lo for lo, _hi in cols), -0.25, delta=0.01)

    def test_a_rescan_reads_only_what_changed(self):
        self.lib.scan()
        measured = []
        real = library_mod._measure

        def spy(path):
            measured.append(Path(path).name)
            return real(path)

        library_mod._measure = spy
        try:
            self.lib.scan()
            self.assertEqual(measured, [])
            write_wav(self.samples / "drums" / "snare.wav", 0.75)  # changed
            os.utime(self.samples / "drums" / "snare.wav", (1, 1))
            write_wav(self.samples / "new.wav")                    # added
            self.lib.scan()
            self.assertEqual(sorted(measured), ["new.wav", "snare.wav"])
            self.assertAlmostEqual(self.lib.get("samples:drums/snare.wav").seconds, 0.75, places=3)
        finally:
            library_mod._measure = real

    def test_the_index_is_kept_between_launches(self):
        self.lib.scan()
        self.lib.set_favorite(self.lib.get("samples:pad.wav"), True)
        again = SampleLibrary(self.files, self.index)
        real = library_mod._measure
        library_mod._measure = lambda p: self.fail(f"measured {p} again")
        try:
            again.scan()
        finally:
            library_mod._measure = real
        self.assertTrue(again.get("samples:pad.wav").favorite)
        self.assertAlmostEqual(again.get("samples:pad.wav").seconds, 2.0, places=3)

    def test_a_damaged_or_outdated_index_costs_a_rescan_not_favorites(self):
        self.lib.scan()
        self.lib.set_favorite(self.lib.get("samples:pad.wav"), True)
        data = json.loads(self.index.read_text())
        data["version"] = 0
        self.index.write_text(json.dumps(data))
        again = SampleLibrary(self.files, self.index)
        self.assertEqual(again.scan(), 4)
        self.assertTrue(again.get("samples:pad.wav").favorite)
        self.index.write_text("{ not json")
        self.assertEqual(SampleLibrary(self.files, self.index).scan(), 4)

    def test_deleted_files_leave_the_listing(self):
        self.lib.scan()
        (self.samples / "pad.wav").unlink()
        self.lib.scan()
        self.assertIsNone(self.lib.get("samples:pad.wav"))
        self.assertEqual(len(self.lib), 3)

    def test_an_unreadable_file_is_listed_with_its_error(self):
        (self.samples / "broken.wav").write_bytes(b"RIFF\x00\x00garbage")
        self.lib.scan()
        info = self.lib.get("samples:broken.wav")
        self.assertTrue(info.error)
        self.assertEqual(info.overview(10), [])

    def test_a_file_that_breaks_the_reader_doesnt_end_the_scan(self):
        from unittest import mock

        from pocketry.audio.host import library
        real, names = library._measure, []

        def measure(path):
            names.append(path.name)
            if len(names) == 1:
                raise RuntimeError("something nobody thought of")
            return real(path)
        with mock.patch.object(library, "_measure", measure):
            self.lib.scan()
        self.assertGreater(len(names), 1)
        self.assertEqual(sum(bool(i.error) for i in self.lib.query()), 1)

    def test_background_scan_reports_when_done(self):
        import threading
        got = threading.Event()
        counts = []
        self.lib.scan(background=True, done=lambda n: (counts.append(n), got.set()))
        self.assertTrue(got.wait(10))
        self.assertEqual(counts, [4])
        self.assertFalse(self.lib.scanning)


class QueryTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.lib.scan()

    def test_words_match_name_and_folder_in_any_order(self):
        self.assertEqual(self.names(self.lib.query("808 kick")), ["kick 808.wav"])
        self.assertEqual(self.names(self.lib.query("drums")), ["kick 808.wav", "snare.wav"])
        self.assertEqual(self.lib.query("tuba"), [])

    def test_filters_and_sorting(self):
        self.assertEqual(self.names(self.lib.query(root="recordings")), ["IN 1.wav"])
        self.assertEqual(self.names(self.lib.query(folder="drums")), ["kick 808.wav", "snare.wav"])
        self.assertEqual(self.names(self.lib.query(sort="length")),
                         ["snare.wav", "kick 808.wav", "IN 1.wav", "pad.wav"])

    def test_favorites(self):
        snare = self.lib.get("samples:drums/snare.wav")
        self.assertTrue(self.lib.toggle_favorite(snare))
        self.assertEqual(self.names(self.lib.query(favorites=True)), ["snare.wav"])
        self.assertFalse(self.lib.toggle_favorite(snare))
        self.assertEqual(self.lib.query(favorites=True), [])
        self.assertNotIn("samples:drums/snare.wav", json.loads(self.index.read_text())["user"])

    def test_recent_is_most_recent_first(self):
        self.lib.mark_used(self.samples / "pad.wav")
        time.sleep(0.01)
        self.lib.mark_used(self.samples / "drums" / "kick 808.wav")
        self.assertEqual(self.names(self.lib.query(recent=True)), ["kick 808.wav", "pad.wav"])
        self.lib.mark_used(self.dir / "elsewhere.wav")  # not in the library: ignored
        self.assertEqual(len(self.lib.query(recent=True)), 2)

    def test_the_version_moves_when_the_listing_changes(self):
        v = self.lib.version
        self.lib.toggle_favorite(self.lib.get("samples:pad.wav"))
        self.assertGreater(self.lib.version, v)


class AuditionTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)

    def tearDown(self):
        self.e.close()

    def render(self, frames):
        buf = (C.c_float * (2 * frames))()
        self.e.render_multi(buf, frames, 2)
        return array.array("f", bytes(buf))

    def ramp(self, n, start=0.0):
        return (C.c_float * n)(*[start + 0.001 * (i % 300) for i in range(n)])

    def test_it_plays_the_buffer_to_main(self):
        data = self.ramp(1000)
        self.e.audition(data, 1000, SR, gain=0.5)
        x = self.render(1200)
        for i in (0, 10, 299, 999):
            self.assertAlmostEqual(x[2 * i], 0.5 * data[i], places=6)
            self.assertAlmostEqual(x[2 * i + 1], 0.5 * data[i], places=6)
        self.assertEqual(x[2 * 1100], 0.0)  # once, not looped
        self.assertIsNone(self.e.audition_position)

    def test_another_sample_rate_is_resampled(self):
        data = self.ramp(500)
        self.e.audition(data, 500, SR // 2, gain=1.0)
        x = self.render(1100)
        self.assertAlmostEqual(x[2 * 200], data[100], places=6)
        self.assertAlmostEqual(x[2 * 201], 0.5 * (data[100] + data[101]), places=6)
        self.assertGreater(abs(x[2 * 990]), 0.0)
        self.assertEqual(x[2 * 1010], 0.0)

    def test_position_and_stop(self):
        data = self.ramp(48000, 0.1)
        self.e.audition(data, 48000, SR)
        self.render(12000)
        self.assertAlmostEqual(self.e.audition_position, 0.25, delta=0.01)
        self.e.stop_audition()
        self.render(64)  # fades out over one chunk
        self.assertEqual(max(abs(v) for v in self.render(256)), 0.0)
        self.assertIsNone(self.e.audition_position)

    def test_a_new_sample_replaces_the_old_with_a_fade(self):
        a = (C.c_float * 48000)(*([0.4] * 48000))
        b = (C.c_float * 48000)(*([-0.2] * 48000))
        self.e.audition(a, 48000, SR, gain=1.0)
        self.render(128)
        self.e.audition(b, 48000, SR, gain=1.0)
        x = self.render(64)[0::2]
        self.assertAlmostEqual(x[0], 0.4 - 0.2, places=5)            # old at full, new starting
        self.assertAlmostEqual(x[63], 0.4 / 64 - 0.2, places=5)       # old almost gone
        self.assertAlmostEqual(self.render(64)[0], -0.2, places=6)    # new alone

    def test_buffers_are_let_go_once_the_engine_is_done(self):
        bufs = [self.ramp(100) for _ in range(4)]
        for b in bufs:
            self.e.audition(b, 100, SR)
        self.assertEqual(len(self.e._auditions), 4)  # nothing rendered: every one might be in use
        self.render(64)
        self.e.audition(None, 0, 0)
        # the engine took the last request: the three before it may go, the one it plays may not
        self.assertEqual([d for _s, d in self.e._auditions], [bufs[3], None])
        self.render(64)
        self.e.audition(None, 0, 0)
        self.assertEqual([d for _s, d in self.e._auditions], [None, None])

    def test_never_in_a_bounce(self):
        self.e.audition((C.c_float * 48000)(*([0.3] * 48000)), 48000, SR)
        self.render(64)
        self.e.reset()  # what a bounce does before each pass
        self.assertEqual(max(abs(v) for v in self.render(512)), 0.0)


class BrowserTests(AppCase):
    def setUp(self):
        super().setUp()
        lib = self.audio.library
        write_wav(self.audio.samples_dir / "drums" / "kick.wav", 0.5)
        write_wav(self.audio.samples_dir / "drums" / "snare.wav", 0.25)
        write_wav(self.audio.samples_dir / "pad.wav", 1.5)
        lib.scan()
        self.picked = []

    def open(self, on_pick=True):
        self.app.push(SampleBrowser("Samples", self.picked.append if on_pick else None))
        self.draw()

    def test_moving_and_picking(self):
        self.open()  # pad.wav, drums/kick.wav, drums/snare.wav: top-level files first
        self.press("DOWN", "DOWN", "A")
        self.assertEqual(self.picked, [self.audio.samples_dir / "drums" / "snare.wav"])
        self.assertNotIn("Samples", self.titles())

    def test_y_auditions_the_highlighted_sample(self):
        self.open()
        self.press("Y")
        lib = self.audio.library
        self.assertTrue(wait_for(lambda: lib._auditioning and len(lib._auditioning) == 3))
        self.assertEqual(lib.auditioning, "samples:pad.wav")
        self.assertIsNotNone(self.audio.engine._auditions[-1][1])
        self.press("Y")  # again: stop
        self.assertIsNone(lib.auditioning)

    def test_favorites_view(self):
        self.open()
        self.press("X")
        self.pick("Add to favorites")
        self.assertTrue(self.audio.library.get("samples:pad.wav").favorite)
        self.press("R1", "A")  # FAVORITES: only pad
        self.assertEqual(self.picked, [self.audio.samples_dir / "pad.wav"])

    def test_recent_view_follows_loading(self):
        self.audio.load_sample("grain", self.audio.samples_dir / "pad.wav")
        self.open()
        self.press("L1", "A")  # RECENT (wrapping backwards)
        self.assertEqual(self.picked, [self.audio.samples_dir / "pad.wav"])

    def test_search(self):
        self.open()
        self.press("SELECT")
        self.type_text("SNA")
        self.press("START")
        self.press("A")
        self.assertEqual(self.picked, [self.audio.samples_dir / "drums" / "snare.wav"])

    def test_menu_load_sample_opens_the_library(self):
        from pocketry.audio.ui.browser import SampleBrowser as B
        self.assertIs(B, SampleBrowser)
        items = dict(self.audio._menu_items())
        label = next(k for k in items if k.startswith("Load sample"))
        self.assertTrue(label)


if __name__ == "__main__":
    unittest.main()
