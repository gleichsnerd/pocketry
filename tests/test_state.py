"""Settings that persist (app.settings) and undo (app.history): the pieces on
their own, then wired into the app, parameters, sequencer steps and files.
python3 -m unittest discover -s tests -v
"""
import json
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

from pocketry.core import App, History, Settings  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from test_screens import AppCase  # noqa: E402


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "settings.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_defaults_values_and_saving_after_a_pause(self):
        s = Settings(self.path, delay=0.5)
        s.define("speed", 3)
        self.assertEqual(s["speed"], 3)
        s["speed"] = 5
        s["speed"] = 6                                      # a burst of changes ...
        s.tick(time.monotonic())
        self.assertFalse(self.path.exists())                # ... is not written straight away
        s.tick(time.monotonic() + 1.0)
        self.assertEqual(json.loads(self.path.read_text()), {"speed": 6})
        again = Settings(self.path)
        again.define("speed", 3)
        self.assertEqual(again["speed"], 6)
        again.forget("speed")
        self.assertEqual(again["speed"], 3)

    def test_refuses_what_cannot_be_saved_and_survives_a_damaged_file(self):
        s = Settings(self.path)
        with self.assertRaises(TypeError):
            s["bad"] = object()
        self.path.write_text("{ not json")
        s = Settings(self.path)
        self.assertEqual(s.get("anything", 1), 1)
        self.assertTrue(self.path.with_suffix(".bad.json").exists())

    def test_listeners_hear_changes_only(self):
        s = Settings(self.path)
        heard = []
        s.on_change(lambda k, v: heard.append((k, v)))
        s["a"] = 1
        s["a"] = 1
        s["a"] = 2
        self.assertEqual(heard, [("a", 1), ("a", 2)])


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.h = History(merge_window=10.0)
        self.value = 0

    def change(self, new, merge=None, label="x"):
        old, self.value = self.value, new
        self.h.record(label, lambda: setattr(self, "value", old), lambda: setattr(self, "value", new), merge)

    def test_undo_redo_and_a_new_change_drops_the_redo(self):
        self.change(1)
        self.change(2)
        self.assertEqual(self.h.undo(), "x")
        self.assertEqual(self.value, 1)
        self.h.redo()
        self.assertEqual(self.value, 2)
        self.h.undo()
        self.change(9)
        self.assertFalse(self.h.can_redo)
        self.h.undo()
        self.h.undo()
        self.assertEqual(self.value, 0)
        self.assertIsNone(self.h.undo())

    def test_a_run_of_changes_to_one_thing_is_one_step(self):
        for v in range(1, 50):
            self.change(v, merge="knob")
        self.change(100, merge="other")
        self.h.undo()
        self.assertEqual(self.value, 49)
        self.h.undo()
        self.assertEqual(self.value, 0)                     # all 49 moves at once
        self.h.redo()
        self.assertEqual(self.value, 49)

    def test_the_merge_window_and_seal_end_a_run(self):
        h = History(merge_window=0.0)
        self.h = h
        self.change(1, merge="k")
        time.sleep(0.01)
        self.change(2, merge="k")
        h.undo()
        self.assertEqual(self.value, 1)
        self.h = History(merge_window=10.0)
        self.value = 0
        self.change(1, merge="k")
        self.h.seal()
        self.change(2, merge="k")
        self.h.undo()
        self.assertEqual(self.value, 1)

    def test_groups_and_pauses(self):
        with self.h.group("both"):
            self.change(1)
            self.change(2)
        with self.h.paused():
            self.change(3)
        self.assertEqual(self.h.undo_label, "both")
        self.h.undo()
        self.assertEqual(self.value, 0)
        self.assertFalse(self.h.can_undo)

    def test_depth_is_bounded(self):
        h = History(depth=5)
        self.h = h
        for v in range(20):
            self.change(v)
        undone = 0
        while h.undo():
            undone += 1
        self.assertEqual(undone, 5)


class AppStateTests(AppCase):
    def test_parameter_moves_undo_as_one_step_and_redo(self):
        p = self.audio.params
        for v in (0.2, 0.3, 0.4, 0.5):
            p.set("delay.mix", v)
        p.set("reverb.mix", 0.9)
        self.app.undo()
        self.assertEqual(p["reverb.mix"].value, p["reverb.mix"].spec.default)
        self.app.undo()
        self.assertEqual(p["delay.mix"].value, p["delay.mix"].spec.default)
        self.app.redo()
        self.assertEqual(p["delay.mix"].value, 0.5)
        self.assertAlmostEqual(self.audio.engine.get_param(self.audio.engine.slot("delay").index,
                                                          p["delay.mix"].spec.index), 0.5)

    def test_undo_and_redo_from_buttons_keys_and_menu(self):
        p = self.audio.params
        p.set("delay.mix", 0.9)
        self.app.push(__import__("pocketry.core.ui", fromlist=["Text"]).Text("x"))
        self.app.input.held = lambda b: b == "Y"
        self.app.handle(InputEvent("L1", "press"))         # hold Y, press L1
        self.assertEqual(p["delay.mix"].value, p["delay.mix"].spec.default)
        self.app.handle(InputEvent("R1", "press"))
        self.assertEqual(p["delay.mix"].value, 0.9)
        self.app.input.held = lambda b: False
        self.app.open_menu()
        self.draw()
        labels = [n.element.args[0] for n in _texts(self.app.top.root)]
        self.assertIn("Undo MIX", labels)

    def test_loading_a_project_is_not_an_edit_and_clears_history(self):
        p = self.audio.params
        p.set("delay.mix", 0.7)
        path = self.app.save("s")
        p.set("delay.mix", 0.1)
        self.app.load(path)
        self.assertFalse(self.app.history.can_undo)

    def test_lfo_targets_undo_by_name(self):
        p = self.audio.params
        key = self.audio.add_lfo()
        p.set_lfo_target(key, "delay.mix")
        self.app.history.seal()                             # two quick changes would merge into one step
        p.set_lfo_target(key, "reverb.mix")
        self.app.undo()
        self.assertEqual(p[f"{key}.target"].target_id, "delay.mix")

    def test_sequencer_steps_undo(self):
        from pocketry.audio import Music
        music = Music(self.app)
        track = music.add_track("t", slot="grain")
        track.set(0, 60)
        track.toggle(1)
        for n in (61, 62, 63):
            track.edit(0, notes=[n])                         # quick edits to one step: one undo
        with self.app.history.group("pattern"):
            track.set(4, 40)
            track.set(5, 41)
        track.clear()
        self.app.undo()
        self.assertTrue(track.steps[4].on and track.steps[5].on)
        self.app.undo()
        self.assertFalse(track.steps[4].on or track.steps[5].on)
        self.app.undo()
        self.assertEqual(track.steps[0].notes, [60])
        self.app.undo()
        self.assertFalse(track.steps[1].on)
        self.app.redo()
        self.assertTrue(track.steps[1].on)
        music.close()

    def test_deleting_a_file_can_be_undone(self):
        from pocketry.core.ui import FileBrowser
        f = self.app.projects_dir / "keep.json"
        f.write_text("{}")
        self.app.push(FileBrowser("Files", self.app.projects_dir))
        self.draw()
        self.press("X")                                     # the file's actions
        self.pick("Delete (to trash)")
        self.assertFalse(f.exists())
        self.assertEqual(self.app.history.undo_label, "delete keep.json")
        self.app.undo()
        self.assertEqual(f.read_text(), "{}")
        self.app.redo()
        self.assertFalse(f.exists())

    def test_volume_is_remembered(self):
        self.audio.set_volume(0.4)
        self.app.settings.save()
        from pocketry.audio import Audio
        app2 = App("Test", self.dir)
        audio2 = Audio(app2, backend="null")
        self.assertAlmostEqual(audio2.engine.get_param(-1, 0), 0.4)
        app2.close()


def _texts(node):
    out = [node] if node.type == "text" else []
    for c in node.children:
        out.extend(_texts(c))
    return out


class ReopenTests(unittest.TestCase):
    def test_theme_and_last_project_come_back_at_start(self):
        from pocketry.audio import Audio
        from pocketry.core import theme as themes
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            theme = Path(__file__).resolve().parent.parent / "themes" / "amber.json"
            app = App("R", d)
            audio = Audio(app, backend="null")
            for _lib in ("pk_grain", "pk_osc", "pk_fx"):
                audio.load_plugin(_lib)
            audio.add("delay")
            app.set_theme(theme)
            audio.params.set("delay.mix", 0.66)
            app.save("song")
            app.close()

            try:
                app = App("R", d)
                self.assertEqual(app.theme.color("accent"), themes.Theme.load(theme).color("accent"))
                audio = Audio(app, backend="null")
                for _lib in ("pk_grain", "pk_osc", "pk_fx"):
                    audio.load_plugin(_lib)
                audio.add("delay")
                self.assertTrue(app.reopen_last_project())          # what run() does at start
                self.assertEqual(app.project_name, "song")
                self.assertAlmostEqual(audio.params["delay.mix"].value, 0.66)
                app.close()
            finally:
                themes.use(themes.Theme())


if __name__ == "__main__":
    unittest.main()
