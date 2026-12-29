"""Autosave and recovery: nothing written until something changes, then
once per interval; a real save clearing it; reopening a project with a newer
autosave loading the unsaved state (and saying so) under the project's name;
an older autosave ignored; loading a project not counting as a change;
recovering by hand from the menu. The battery read from a stand-in
power-supply folder, and its header widget.
python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.core.app import App  # noqa: E402
from pocketry.core.autosave import battery  # noqa: E402


class Saves(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def app(self):
        a = App("T", self.dir, reopen_last=False)
        a.state = {"n": 0}

        def put(d):
            a.state = dict(d)
        a.project_part("state", lambda: dict(a.state), put)
        return a

    def change(self, a, n):
        old = a.state["n"]
        a.state = {"n": n}
        a.history.record("n", lambda: a.state.update(n=old), lambda: a.state.update(n=n))

    def test_a_damaged_project_leaves_the_open_one_as_it_was(self):
        a = self.app()

        def strict(d):
            a.other = d["must"]["have"]
        a.other = 7
        a.project_part("other", lambda: {"must": {"have": a.other}}, strict)
        self.change(a, 3)
        bad = a.projects_dir / "Bad.json"
        bad.write_text('{"format": 1, "state": {"n": 9}, "other": null}')
        with self.assertRaises(ValueError):
            a.load(bad)
        self.assertEqual((a.state, a.other, a.project_name), ({"n": 3}, 7, "UNTITLED"))
        self.assertTrue(a.history.can_undo)
        a._load_guarded(bad)                                 # from the menu, or at start: said, not a crash
        a.close()

    def test_interval_save_and_recover(self):
        a = self.app()
        auto = a.autosave
        auto.every = 10
        self.assertFalse(auto.tick(1000.0))                  # nothing changed: nothing written
        a.project_name = "Song"
        a.save()
        self.change(a, 1)
        self.assertFalse(auto.tick(auto.last + 5))           # not yet
        self.assertTrue(auto.tick(auto.last + 11))
        auto.settle()
        self.assertTrue(auto.path().is_file())
        self.assertFalse(auto.tick(auto.last + 30))          # nothing new since
        self.change(a, 2)
        auto.save()
        a.close()
        future = time.time() + 5                             # the autosave is newer than the project file
        os.utime(auto.path(), (future, future))
        b = self.app()
        b.settings["last_project"] = b.relative(b.projects_dir / "Song.json")
        self.assertTrue(b.reopen_last_project())
        self.assertEqual(b.state, {"n": 2})
        self.assertEqual(b.project_name, "Song")
        self.assertTrue(b.autosave.recovered)
        self.assertIn("Recovered", b._toast[0])
        b.save()                                             # saved for real: the autosave goes
        self.assertFalse(b.autosave.path().is_file())
        b.close()

    def test_written_beside_the_picture(self):
        a = self.app()
        a.autosave.dirty = True
        a.autosave.every = 1
        a.autosave.last -= 5
        self.assertTrue(a.autosave.tick())
        a.autosave.settle()
        self.assertTrue(a.autosave.path().is_file())
        a.autosave.dirty = True
        a.autosave.last -= 5
        a.autosave.tick()
        a.autosave.clear()                                    # one still being written doesn't come back after
        self.assertFalse(a.autosave.path().is_file())
        a.close()                                             # Windows keeps the folder while the log is open

    def test_older_autosave_ignored_and_menu(self):
        a = self.app()
        a.project_name = "Old"
        self.change(a, 5)
        a.autosave.save()
        past = time.time() - 100
        os.utime(a.autosave.path(), (past, past))
        a.state = {"n": 7}
        path = a.save()
        os.utime(path, None)
        a.autosave.dirty = True
        a.autosave.save()
        os.utime(a.autosave.path(), (past, past))
        a.load(path)
        self.assertFalse(a.autosave.dirty)                    # loading is not a change
        self.assertIsNone(a.autosave.newer_than(path))
        labels = []
        a.push = lambda menu: labels.append(menu)
        a.open_menu()
        a.state = {"n": 0}
        self.assertTrue(a.autosave.recover())
        self.assertEqual(a.state, {"n": 7})
        a.close()


class Battery(unittest.TestCase):
    def test_power_supply(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertIsNone(battery(root))
            ac = root / "AC"
            ac.mkdir()
            (ac / "type").write_text("Mains\n")
            self.assertIsNone(battery(root))
            bat = root / "BAT0"
            bat.mkdir()
            (bat / "type").write_text("Battery\n")
            (bat / "capacity").write_text("57\n")
            (bat / "status").write_text("Discharging\n")
            self.assertEqual(battery(root), (57, False))
            (bat / "status").write_text("Charging\n")
            self.assertEqual(battery(root), (57, True))
            (bat / "capacity").write_text("junk")
            self.assertIsNone(battery(root))
            self.assertIsNone(battery(root / "missing"))


if __name__ == "__main__":
    unittest.main()
