"""Editing on screen and of samples: trim, normalize, fades, reverse and
gain (exact values), edit_sample writing a new file and undoing back to
the old one, and a step's parameter locks driven by buttons.
python3 -m unittest discover -s tests -v
"""
import ctypes as C
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Music, StepGrid, StepLocks  # noqa: E402
from pocketry.audio.host import edit  # noqa: E402
from pocketry.audio.host.samples import Sample, load_sample  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_library import write_wav  # noqa: E402
from test_screens import AppCase  # noqa: E402


def ramp(n=100, rate=100):
    return Sample((C.c_float * n)(*[0.5 * i / (n - 1) for i in range(n)]), n, rate)


class EditTests(unittest.TestCase):
    def test_trim(self):
        s = edit.trim(ramp(), 0.25, 0.5)
        self.assertEqual(s.frames, 26)
        self.assertAlmostEqual(s.data[0], 0.5 * 25 / 99, places=6)

    def test_normalize_and_gain(self):
        s = edit.normalize(ramp(), 0.0)
        self.assertAlmostEqual(edit.peak(s), 1.0, places=5)
        self.assertAlmostEqual(edit.peak(edit.gain(ramp(), -6.0206)), 0.25, places=4)
        silent = Sample((C.c_float * 10)(), 10, 10)
        self.assertEqual(edit.peak(edit.normalize(silent)), 0.0)

    def test_fades_and_reverse(self):
        flat = Sample((C.c_float * 100)(*([0.5] * 100)), 100, 100)
        f = edit.fade(flat, 0.1, 0.2)
        self.assertEqual(f.data[0], 0.0)
        self.assertAlmostEqual(f.data[9], 0.5, places=6)
        self.assertAlmostEqual(f.data[50], 0.5, places=6)
        self.assertEqual(f.data[99], 0.0)
        self.assertAlmostEqual(f.data[89], 0.5 * 10 / 19, places=5)
        r = edit.reverse(ramp())
        self.assertAlmostEqual(r.data[0], 0.5, places=6)
        self.assertEqual(r.data[99], 0.0)

    def test_the_original_is_left_alone(self):
        s = ramp()
        edit.reverse(s)
        edit.normalize(s)
        self.assertEqual(s.data[0], 0.0)


class EditSampleTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_sampler")
        self.audio.add("sampler", "s")
        self.orig = write_wav(self.dir / "orig.wav", 1.0, hz=220.0, amp=0.25)
        self.audio.load_sample("s", self.orig)
        self.before = self.orig.read_bytes()

    def test_trim_to_start_end_then_undo_and_redo(self):
        p = self.audio.params
        p.set("s.start", 0.5)
        p.set("s.end", 0.75)
        path = self.audio.edit_sample("s", "trim")
        self.assertEqual(path.parent, self.audio.samples_dir / "edits")
        self.assertEqual(self.audio.samples["s"].frames, int(0.25 * 47999) + 1)
        self.assertEqual((p["s.start"].value, p["s.end"].value), (0.0, 1.0))
        self.assertEqual(self.orig.read_bytes(), self.before)       # never touched
        self.app.undo()
        self.assertEqual(Path(self.audio.samples["s"].path), self.orig)
        self.assertEqual((p["s.start"].value, p["s.end"].value), (0.5, 0.75))
        self.app.redo()
        self.assertEqual(Path(self.audio.samples["s"].path), path)

    def test_normalize_writes_a_louder_file(self):
        path = self.audio.edit_sample("s", "normalize")
        self.assertAlmostEqual(edit.peak(load_sample(path)), 10 ** (-0.3 / 20), delta=0.002)
        self.assertIn("Edit sample (s)", [label for label, _ in self.audio._menu_items()])

    def test_unknown_edit(self):
        with self.assertRaises(ValueError):
            self.audio.edit_sample("s", "melt")


class StepLockTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.music = Music(self.app)
        self.track = self.music.add_track("synth", slot="osc", note=60)
        self.track.set(3, 60, locks={"osc.shape": 0.5})

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def test_adjust_remove_and_add(self):
        self.app.push(Screen(StepLocks(self.track, 3)))
        self.draw()
        self.app.top.focus("lock:osc.shape")
        self.press("RIGHT")
        self.assertAlmostEqual(self.track.steps[3].locks["osc.shape"], 0.52, places=6)
        self.press("X")
        self.assertEqual(self.track.steps[3].locks, {})
        self.app.top.focus("lock:add")
        self.press("A")
        self.pick("osc.level")
        self.assertEqual(self.track.steps[3].locks, {"osc.level": self.audio.params["osc.level"].value})
        self.app.undo()
        self.assertEqual(self.track.steps[3].locks, {})

    def test_grid_shows_steps_changed_from_elsewhere(self):
        t = self.track
        self.app.push(Screen(StepGrid(t)))
        self.draw()

        def shown(i):
            self.draw()
            cell = next(n for n in self.app.top.focusables if n.fid == f"step:{t.name}:{i}")
            return cell.hosts[0].element.args[0]
        t.clear(0), t.clear(1)
        self.app.history.clear()
        t.edit(0, on=True, notes=[60])
        self.assertEqual(shown(0), "C4")
        self.app.history.undo()
        self.assertEqual(shown(0), "1")
        self.app.history.redo()
        t.shift(1)
        self.assertEqual((shown(0) == "C4", shown(1)), (False, "C4"))
        saved = self.music.sequencer.to_dict()
        t.edit(1, notes=[64])
        self.assertEqual(shown(1), "E4")
        self.music._load(saved)                                 # another project
        self.assertEqual(shown(1), "C4")

    def test_y_on_a_step_opens_its_locks(self):
        self.app.push(Screen(StepGrid(self.track)))
        self.draw()
        self.app.top.focus("step:synth:3")
        self.press("Y")
        self.assertEqual(self.titles()[-1], "SYNTH STEP 4")
        depth = len(self.titles())
        self.app.pop()
        self.draw()
        self.app.top.focus("step:synth:3")
        self.press("A")                # A down on the step ...
        self.press("Y")                # ... makes Y the fine key: no new screen
        self.assertEqual(len(self.titles()), depth - 1)


if __name__ == "__main__":
    unittest.main()
