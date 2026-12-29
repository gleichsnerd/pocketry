"""The built-in screens driven through a real (headless) App, the way a
player's button presses would.  python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from pocketry.audio import Audio, ParamPages, SampleView  # noqa: E402
from pocketry.audio.ui import views as audio_ui  # noqa: E402
from pocketry.core import App, paint, theme as themes  # noqa: E402
from pocketry.core.input import BUTTONS, InputEvent  # noqa: E402
from pocketry.core.ui import (ButtonMapper, Button, Column, FileBrowser, Menu, Screen, Text,  # noqa: E402
                              component, runtime, screens, use_app, use_state)

PAGES = [("GRAIN", ["grain.position", "grain.size", "grain.pitch"]),
         ("SPACE", ["delay.time", "delay.feedback", "delay.tone", "delay.mix", "reverb.size"], "knobs")]


class FakeTime:
    """A clock the tests control, so blinking cursors and countdowns cannot
    change between an incremental frame and the full redraw it is checked against."""
    now = 1000.0

    @classmethod
    def monotonic(cls):
        return cls.now


class AppCase(unittest.TestCase):
    def setUp(self):
        FakeTime.now = 1000.0
        self._real_time = (runtime.time, screens.time, audio_ui.time)
        runtime.time = screens.time = audio_ui.time = FakeTime
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.app = App("Test", self.dir)
        self.audio = Audio(self.app, backend="null")
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.audio.load_plugin(_lib)
        for m in ("grain", "delay", "reverb"):
            self.audio.add(m)

    def tearDown(self):
        self.app.close()
        themes.use(themes.Theme())
        runtime.time, screens.time, audio_ui.time = self._real_time
        self._tmp.cleanup()

    def draw(self, now=0.0):
        """One app frame. The canvas, built up from partial repaints, must be
        identical to drawing the current screen (and toast) from scratch."""
        app = self.app
        app._draw(now)
        full = pygame.Surface(app.canvas.get_size())
        full.fill(app.theme.color("bg"))
        if app.top:
            saved = app.top.stats.copy()
            app.top.frame(full, full.get_rect(), force=True)
            app.top.stats = saved
        if app._toast_shown:
            paint.toast(full, full.get_rect(), app._toast_shown[0])
        self.assertEqual(pygame.image.tobytes(app.canvas, "RGB"), pygame.image.tobytes(full, "RGB"),
                         "the canvas differs from a full redraw")
        return app.presented

    def press(self, *buttons, held=()):
        for b in buttons:
            self.app.top.dispatch(InputEvent(b, "press"), lambda x: x in held)
            self.draw()

    def type_text(self, text):
        """Walk the on-screen keyboard by jumping focus straight to each key."""
        for ch in text:
            self.app.top.focus(f"key:{ch}")
            self.press("A")

    def pick(self, label):
        """Move down the open menu until `label` is selected, then press A."""
        def active(n):
            if isinstance(n.type, str) and n.element.props.get("style") == "item" and "active" in n.states:
                return n.hosts[0].element.args[0]
            for c in n.children:
                got = active(c)
                if got is not None:
                    return got
        for _ in range(30):
            if active(self.app.top.root) == label:
                return self.press("A")
            self.press("DOWN")
        self.fail(f"no menu item {label!r}")

    def titles(self):
        """Screen titles from bottom to top of the stack."""
        out = []
        for tree in self.app.screens:
            def find(n):
                if isinstance(n.type, str) and n.element.props.get("style") == "header.title":
                    return n.element.args[0]
                for c in n.children:
                    got = find(c)
                    if got is not None:
                        return got
            out.append(find(tree.root) if tree.root else "?")
        return out


class PrismoCase(AppCase):
    """The same, with Prismo in it: its instruments, their presets and the drone's samples."""
    def setUp(self):
        super().setUp()
        from pocketry.prismo import Prismo
        self.prismo = Prismo(self.audio)


class ParamPagesTests(AppCase):
    def test_bars_adjust_move_reset_and_fine(self):
        app = self.app
        app.push(ParamPages(PAGES))
        self.draw()
        self.assertEqual(app.top.focus_id, "param:grain.position")
        self.press("RIGHT", "RIGHT")
        self.assertAlmostEqual(app.audio.params["grain.position"].value, 0.29, places=4)
        self.assertAlmostEqual(app.audio.engine.get_param(0, 0), 0.29, places=4)   # reached the engine
        self.press("RIGHT", held=("Y",))
        self.assertAlmostEqual(app.audio.params["grain.position"].value, 0.292, places=4)
        self.press("X")
        self.assertAlmostEqual(app.audio.params["grain.position"].value, 0.25, places=4)
        self.press("DOWN", "DOWN", "LEFT")
        self.assertEqual(app.top.focus_id, "param:grain.pitch")
        self.assertLess(app.audio.params["grain.pitch"].value, 0.0)
        self.press("DOWN")                                  # wraps to the first row
        self.assertEqual(app.top.focus_id, "param:grain.position")

    def test_pages_knobs_and_midi_learn(self):
        app = self.app
        app.push(ParamPages(PAGES))
        self.draw()
        self.press("R1")
        self.assertEqual(app.top.focus_id, "param:delay.time")
        before = app.audio.params["delay.time"].value
        self.press("RIGHT")                                 # without A: moves to the next knob
        self.assertEqual((app.top.focus_id, app.audio.params["delay.time"].value), ("param:delay.feedback", before))
        self.press("RIGHT", "UP", held=("A",))             # with A: turns it, up is a big step
        self.assertAlmostEqual(app.audio.params["delay.feedback"].norm(), (0.45 / 0.95) + 0.12, places=3)
        self.press("DOWN")                                  # second row of the grid
        self.assertEqual(app.top.focus_id, "param:reverb.size")
        self.press("SELECT")
        self.assertEqual(app.audio.midi.learn_target, "reverb.size")
        self.press("SELECT")
        self.assertIsNone(app.audio.midi.learn_target)
        self.press("L1")
        self.assertEqual(app.top.focus_id, "param:grain.position")
        self.press("START")
        self.assertEqual(self.titles(), ["UNTITLED", "Test"])

    def test_sample_view_draws_the_loaded_sample(self):
        app = self.app
        p = self.dir / "t.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x40\x00\xc0" * 4000)
        app.push(ParamPages(PAGES[:1], view=SampleView("grain")))
        self.draw()                                        # nothing loaded yet: placeholder
        app.audio.load_sample("grain", p)
        self.draw()
        wave_colour = app.theme.color("accent_alt")
        hits = sum(1 for x in range(20, 490, 7) for y in range(30, 110, 3)
                   if app.canvas.get_at((x, y))[:3] == wave_colour)
        self.assertGreater(hits, 100)


class MenuAndProjectTests(AppCase):
    def test_save_closes_menu_and_writes_project(self):
        app = self.app
        app.push(ParamPages(PAGES))
        self.press("START")
        self.pick("Save project")
        self.assertEqual(self.titles(), ["UNTITLED"])
        doc = json.loads((app.projects_dir / "UNTITLED.json").read_text())
        self.assertIn("grain.position", doc["parameters"])

    def test_save_as_types_a_name_then_load_restores_values(self):
        app = self.app
        app.push(ParamPages(PAGES))
        app.audio.params.set("grain.size", 500.0)
        self.press("START")
        self.pick("Save as...")
        self.assertEqual(self.titles()[-1], "Save as")
        self.press("B", "B", "B", "B", "B", "B", "B", "B")  # clear "UNTITLED"
        self.type_text("PAD_2")
        self.press("X", "B")                                # space, then delete it again
        self.press("START")
        self.assertTrue((app.projects_dir / "PAD_2.json").is_file())
        self.assertEqual((app.project_name, self.titles()[-1]), ("PAD_2", "Test"))   # back at the menu
        app.audio.params.set("grain.size", 20.0)
        self.pick("Load project")
        self.assertEqual(self.titles()[-1], "Load project")
        self.press("A")                                     # the only project
        self.assertAlmostEqual(app.audio.params["grain.size"].value, 500.0, places=2)
        self.press("B")                                     # close the menu
        self.assertEqual(self.titles(), ["PAD_2"])          # the header now shows the project name

    def test_menu_b_backs_out_and_dynamic_items_update(self):
        app = self.app
        labels = ["one"]
        picked = []
        app.push(Menu("M", lambda: [(name, lambda n=name: picked.append(n) or True) for name in labels]))
        self.draw()
        labels.append("two")
        self.draw()                                        # the next frame picks up the new item
        self.press("DOWN", "A")
        self.assertEqual((picked, len(app.screens)), (["two"], 1))   # returned True: stays open
        self.press("B")
        self.assertEqual(app.screens, [])


class FileBrowserTests(AppCase):
    def test_manage_files_with_buttons(self):
        app = self.app
        (app.audio.samples_dir / "KICK.wav").write_bytes(b"x" * 10)
        app.push(FileBrowser("Files", app.audio.samples_dir))
        self.draw()
        self.assertEqual(self.titles(), ["Files"])
        self.press("X")
        self.pick("New folder")
        self.assertEqual(self.titles(), ["Files", "New folder"])   # the actions menu got out of the way
        self.type_text("DRUMS")
        self.press("START")
        self.assertTrue((app.audio.samples_dir / "DRUMS").is_dir())
        self.press("DOWN")                                  # DRUMS/ sorts first; move to KICK.wav
        self.press("X")
        self.pick("Rename")
        self.press(*["B"] * 4)
        self.type_text("SNARE")
        self.press("START")
        self.assertTrue((app.audio.samples_dir / "SNARE.wav").is_file())   # extension kept
        self.press("X")
        self.pick("Duplicate")
        self.assertTrue((app.audio.samples_dir / "SNARE copy.wav").is_file())
        self.press("X")
        self.pick("Delete (to trash)")
        left = sorted(p.name for p in app.audio.samples_dir.iterdir())
        self.assertEqual(len([n for n in left if n.endswith(".wav")]), 1)
        self.assertEqual(len(list((app.audio.samples_dir / ".trash").iterdir())), 1)
        self.press("B", "B")                                # up to locations, then close
        self.assertEqual(app.screens, [])

    def test_pick_mode_returns_the_file_and_filters_by_extension(self):
        app = self.app
        (app.audio.samples_dir / "a.wav").write_bytes(b"1")
        (app.audio.samples_dir / "notes.txt").write_text("x")
        got = []
        app.push(FileBrowser("Pick", app.audio.samples_dir, {".wav"}, got.append))
        self.draw()
        self.press("A")
        self.assertEqual(([p.name for p in got], app.screens), (["a.wav"], []))


class UndoTests(AppCase):
    def test_an_undo_that_cant_be_done_says_so(self):
        from pocketry.core.files import FileError

        def gone():
            raise FileError("the file is gone")
        self.app.history.record("delete a.wav", gone, gone)
        self.app.undo()
        self.assertIn("the file is gone", self.app._toast[0])
        self.assertFalse(self.app.history.can_undo)            # the step before it can still be taken back


class MapperTests(AppCase):
    def test_maps_buttons_hat_and_skips_on_timeout(self):
        app = self.app
        if True:
            done = []
            app.push(ButtonMapper(on_done=lambda: done.append(True)))
            self.draw()
            raw = app.input.raw_listener
            self.assertIsNotNone(raw)
            raw(pygame.event.Event(pygame.JOYHATMOTION, value=(0, 1)))      # d-pad is a hat: 4 at once
            for n in range(len(BUTTONS) - 4 - 1):                           # every button but the last
                FakeTime.now += 0.3
                raw(pygame.event.Event(pygame.JOYBUTTONDOWN, button=n))
            FakeTime.now += 0.3
            raw(pygame.event.Event(pygame.JOYBUTTONDOWN, button=0))         # a repeat is ignored
            self.assertEqual(len(app.screens), 1)
            FakeTime.now += 7.0                                                 # nobody presses MENU: skipped
            self.draw()
            self.assertEqual((app.screens, done), ([], [True]))
            self.assertIsNone(app.input.raw_listener)
            saved = json.loads((app.user_dir / "buttons.json").read_text())
            self.assertTrue(saved["hat"])
            self.assertEqual(saved["buttons"]["0"], "A")
            self.assertEqual(len(saved["buttons"]), len(BUTTONS) - 5)


class AppUpdateTests(AppCase):
    def rows(self):
        self.app.push(ParamPages(PAGES, view=SampleView("grain")))
        self.draw()
        return self.app.top

    def test_idle_frames_present_nothing(self):
        tree = self.rows()
        tree.stats.clear()
        for _ in range(5):
            self.assertEqual(self.draw(), [])
        self.assertEqual((tree.stats["rendered"], tree.stats["painted"], tree.stats["idle"]), (0, 0, 5))

    def test_adjusting_a_parameter_touches_only_its_row(self):
        tree = self.rows()
        row = tree.focused().rect
        tree.stats.clear()
        self.press("RIGHT")
        self.assertEqual(tree.stats["rendered"], 1)                 # just that ParamRow
        self.assertTrue(self.app.presented and all(row.contains(r) for r in self.app.presented))
        area = sum(r.w * r.h for r in self.app.presented)
        self.assertLess(area, 0.06 * 512 * 384)                     # a few percent of the screen

    def test_moving_focus_renders_nothing_and_repaints_two_rows(self):
        tree = self.rows()
        first = tree.focused().rect
        tree.stats.clear()
        self.press("DOWN")
        second = tree.focused().rect
        self.assertEqual(tree.stats["rendered"], 0)
        self.assertTrue(all(first.union(second).contains(r) for r in self.app.presented))

    def test_changing_page_keeps_header_and_waveform(self):
        tree = self.rows()
        tree.stats.clear()
        self.press("R1")
        header = pygame.Rect(0, 0, 512, self.app.theme.size("header"))
        self.assertGreater(tree.stats["skipped"], 0)                # Header and SampleView were not re-run
        self.assertFalse(any(r.colliderect(header) for r in self.app.presented))

    def test_meters_and_playhead_move_without_rendering(self):
        import ctypes
        app = self.app
        tree = self.rows()
        p = self.dir / "t.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x40\x00\xc0" * 8000)
        app.audio.load_sample("grain", p)
        app.audio.params.set("grain.scan", 2.0)
        self.draw()
        tree.stats.clear()
        buf = (ctypes.c_int16 * 2048)()
        app.audio.engine.render_s16(buf, 1024)       # audio happens: peaks rise, playhead moves
        rects = self.draw()
        self.assertEqual(tree.stats["rendered"], 0)
        header = pygame.Rect(0, 0, 512, app.theme.size("header"))
        rows_top = min(n.rect.top for n in tree.focusables)
        self.assertTrue(rects)
        self.assertTrue(all(r.bottom <= rows_top for r in rects))   # header meters and waveform only
        self.assertTrue(any(header.contains(r) and r.w <= 40 for r in rects))

    def test_toast_appears_changes_and_clears_cleanly(self):
        app = self.app
        self.rows()
        t0 = time.monotonic()                                       # toasts expire on the real clock
        app.toast("Saved", 2.0)
        first = self.draw(now=t0)
        self.assertEqual(first, [paint.toast_rect(app.canvas.get_rect(), "Saved")])
        self.assertEqual(self.draw(now=t0 + 0.5), [])               # still showing: nothing to do
        app.toast("A much longer message than before", 2.0)
        self.assertTrue(self.draw(now=t0 + 0.6))
        self.press("RIGHT")                                         # a change elsewhere on screen
        cleared = self.draw(now=t0 + 10.0)                          # expired
        self.assertEqual(len(cleared), 1)
        self.assertIsNone(app._toast_shown)
        self.assertEqual(self.draw(now=t0 + 10.1), [])

    def test_opening_and_closing_a_screen_repaints_fully(self):
        app = self.app
        self.rows()
        self.press("START")
        self.assertEqual(app.presented, [app.canvas.get_rect()])
        self.press("B")
        self.assertEqual(app.presented, [app.canvas.get_rect()])
        self.assertEqual(self.draw(), [])


class CustomScreenTests(AppCase):
    def test_an_app_defined_component_with_state_and_app_access(self):
        @component
        def Counter(step=1):
            app = use_app()
            n, set_n = use_state(0)
            return Screen(Column(Text(f"count {n}", style="note"),
                                 Button("+", on_press=lambda: (set_n(n + step), app.toast(f"now {n + step}"))),
                                 style="center", align="center"),
                          title="COUNTER", hints="A add   B back",
                          on_button=lambda ev: ev.button == "B" and ev.kind == "press" and (app.pop() or True))

        app = self.app
        app.push(ParamPages(PAGES))
        self.draw()
        app.push(Counter(step=5))
        self.press("A", "A")
        self.assertEqual((self.titles(), app._toast[0]), (["UNTITLED", "COUNTER"], "now 10"))
        self.press("B")
        self.assertEqual(self.titles(), ["UNTITLED"])

    def test_theme_can_change_while_running_and_bad_theme_falls_back(self):
        app = self.app
        app.push(ParamPages(PAGES))
        self.draw()
        self.assertEqual(app.canvas.get_at((3, 200))[:3], (14, 15, 18))
        app.set_theme(ROOT / "themes" / "paper.json")
        self.draw()
        self.assertEqual(app.canvas.get_at((3, 200))[:3], (242, 239, 230))
        bad = self.dir / "bad.json"
        bad.write_text('{"colors": {"bg": "nope"}}')
        other = App("Other", self.dir / "o", theme=bad)
        try:
            self.assertEqual(other.theme.name, "default")
            self.assertIn("Theme error", other._toast[0])
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
