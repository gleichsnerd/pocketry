"""Prismo Pocket (examples/prismo_pocket): the library's sounds all play, the
sticks turn the dials and each turn is one undo, notes are always let go, the
toys give the engine every note once, sounds and songs come back as they were,
and nothing goes over full scale.
python3 -m unittest discover -s tests -v
"""
import ctypes
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PK_AUDIO", "null")
APP = Path(__file__).resolve().parent.parent / "examples" / "prismo_pocket"
sys.path.insert(0, str(APP.parent.parent))
sys.path.insert(0, str(APP))
spec = importlib.util.spec_from_file_location("prismo_pocket_main", APP / "main.py")
pp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pp)
sys.path.remove(str(APP))

import pygame  # noqa: E402

from pocketry.core.input import InputEvent  # noqa: E402

BUF = (ctypes.c_float * 2048)()


def peak(engine, blocks):
    top = 0.0
    for _ in range(blocks):
        engine.render_f32(BUF, 1024)
        top = max(top, max(map(abs, BUF)))
    return top


class Pocket(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        real, here = pp.App.__init__, Path(self.tmp.name)

        def init(app, *a, **kw):
            real(app, *a, **kw)
            app.user_dir = app.projects_dir = here     # nothing kept in the example's own folder
        with mock.patch.object(pp.App, "__init__", init):
            self.app, self.p = pp.make_app()
        self.p.audio.backend.pause()
        self.engine = self.p.audio.engine
        self.app.push(pp.Main(self.p))
        self.stick = {"left": (0.0, 0.0), "right": (0.0, 0.0)}
        self.app.input.stick = lambda side: self.stick[side]

    def tearDown(self):
        self.app.shutdown()
        pygame.init()
        pygame.font.init()
        self.tmp.cleanup()

    def press(self, *buttons):
        for b in buttons:
            self.app.handle(InputEvent(b, "press"))
            self.app.handle(InputEvent(b, "release"))

    def frames(self, n, dt=.02):
        for _ in range(n):
            self.p.now = time.monotonic() - dt
            self.p.frame()

    def go(self, page):
        while self.p.page != page:
            self.press("R1")

    def test_every_sound_is_heard_and_none_clips(self):
        for g, n, _v in self.p.all_sounds():
            self.p.use(n, g)
            self.engine.render_f32(BUF, 1024)
            for k in (45, 52, 57):
                self.engine.note_on(k, .85, slot=self.p.slot.index)
            top = peak(self.engine, 40)
            self.engine.all_notes_off(slot=self.p.slot.index)
            self.assertGreater(top, .01, n)
            self.assertLess(top, 1.0, n)

    def test_a_stick_turns_its_dial_and_one_turn_is_one_undo(self):
        self.go("Light")
        was, others = self.p.dials()[0].at, [d.at for d in self.p.dials()[1:]]
        depth = len(self.app.history._undo) if hasattr(self.app.history, "_undo") else None
        self.stick["left"] = (-1.0, .1)            # nearly straight across: only the first dial
        self.frames(20)
        self.stick["left"] = (0.0, 0.0)
        self.assertLess(self.p.dials()[0].at, was - .1)
        self.assertEqual([d.at for d in self.p.dials()[1:]], others)
        self.assertTrue(self.p.edited)
        if depth is not None:
            self.assertEqual(len(self.app.history._undo), depth + 1)
        self.app.undo()
        self.assertAlmostEqual(self.p.dials()[0].at, was, 5)
        self.assertFalse(self.p.edited)

    def test_every_dial_goes_both_ways_and_stays_in_range(self):
        for page in pp.PAGES:
            self.go(page)
            for side, axis in (("left", 0), ("left", 1), ("right", 0), ("right", 1)):
                for push in (1.0, -1.0):
                    self.stick[side] = (push, 0.0) if axis == 0 else (0.0, push)
                    self.frames(70)
                    self.assertTrue(all(0 <= d.at <= 1 for d in self.p.dials()), page)
                    if page not in ("Blend",):
                        i = (0 if side == "left" else 2) + axis
                        self.assertGreater(self.p.dials()[i].at, .97) if push > 0 else \
                            self.assertLess(self.p.dials()[i].at, .03, (page, i))
                    self.stick[side] = (0.0, 0.0)
            self.app._draw(time.monotonic())

    def test_select_is_a_tap_or_a_way_to_play(self):
        self.go("Light")
        first = self.p.kind()
        self.press("SELECT")
        self.assertNotEqual(self.p.kind(), first)
        kind, sound = self.p.kind(), dict(self.p.sound)
        self.app.handle(InputEvent("SELECT", "press"))
        self.stick["left"] = (1.0, 0.0)
        self.frames(3)
        self.assertEqual(self.p._bent[0], pp.BEND)
        self.app.handle(InputEvent("SELECT", "release"))
        self.stick["left"] = (0.0, 0.0)
        self.frames(1)
        self.assertEqual(self.p._bent, (0.0, 0.0))
        self.assertEqual((self.p.kind(), self.p.sound), (kind, sound))

    def test_notes_are_let_go_across_octaves_and_the_menu(self):
        self.app.handle(InputEvent("A", "press"))
        self.press("R2")
        self.app.handle(InputEvent("A", "release"))
        self.app.handle(InputEvent("LEFT", "press"))
        self.press("MENU")
        self.assertEqual(self.p.held, {})
        self.assertTrue(all(n[2] is not None for n in self.p.notes))
        self.app.handle(InputEvent("LEFT", "release"))
        self.press("B")
        self.p.use("Pluck", "Pluck")
        peak(self.engine, 400)
        self.assertLess(peak(self.engine, 4), .001)

    def test_playing_gives_each_note_once_and_stop_is_silent(self):
        self.p.use("Pluck", "Pluck")
        for toy in pp.TOYS:
            self.p.player.toy, self.p.plays = toy, "Player"
            sent = []
            real = self.engine.note_on
            with mock.patch.object(self.engine, "note_on", lambda k, *a, **o: (sent.append((k, o["when"])), real(k, *a, **o))):
                self.p.play()
                start = self.p.transport.frame_at(0)
                for _ in range(300):
                    self.p.advance()
                    self.engine.render_f32(BUF, 1024)
            self.assertGreater(len(sent), 3, toy)
            self.assertEqual(len(sent), len(set(sent)), toy)
            self.assertTrue(all(w >= start for _k, w in sent), toy)
            self.p.stop()
            peak(self.engine, 300)
            self.assertLess(peak(self.engine, 4), .001, toy)

    def test_playing_into_the_dots(self):
        self.go("Player")
        self.p.player.toy = pp.DOTS
        self.press("START")
        self.assertEqual(self.p.plays, "Player")
        before = list(self.p.player.dots)
        self.press("A")
        self.assertEqual(sum(a != b for a, b in zip(before, self.p.player.dots)), 1)

    def test_browsing_keeps_or_puts_back(self):
        was = (self.p.name, dict(self.p.sound))
        for keep in (False, True):
            self.press("MENU", "A", "R1", "DOWN", "DOWN")
            heard = self.p.name
            self.assertNotEqual(heard, was[0])
            self.press("A" if keep else "B", "B")
            self.assertEqual(self.p.name, heard if keep else was[0])
        self.app.undo()
        self.assertEqual((self.p.name, self.p.sound), was)

    def test_surprise_is_new_as_loud_and_undone(self):
        was = dict(self.p.sound)
        loud = self.p.waves.loudness(was)
        for seed in range(6):
            self.p.surprise(seed)
            self.assertNotEqual(self.p.sound, was)
            self.assertAlmostEqual(self.p.waves.loudness(self.p.sound) / loud, 1, delta=.35)
            self.app.undo()
            self.assertEqual(self.p.sound, was)

    def test_a_kept_sound_and_a_song_come_back(self):
        self.go("Shape")
        self.p.turn(0, .6)
        self.p.save("Mine")
        self.assertIn(("Yours", "Mine"), [(g, n) for g, n, _ in self.p.all_sounds()])
        mine = dict(self.p.sound)
        self.go("Blend")
        self.p.move_light(-.3, .2)
        self.p.next_tune()
        song = json.loads(json.dumps(self.p.to_dict()))
        self.p.use("Growling bass", "Bass")
        self.p.load(song)
        self.assertEqual(json.loads(json.dumps(self.p.to_dict())), song)
        self.p.use("Mine", "Yours")
        for k, v in mine.items():
            self.assertAlmostEqual(self.p.sound.get(k, v + 1), v, 4, k)

    def test_the_waves_fill_in(self):
        for _ in range(40):
            self.p.waves.step(self.p.sound)
        self.assertFalse(self.p.waves.todo)
        self.assertTrue(all(len(w) == 48 for w in self.p.waves.lines))


if __name__ == "__main__":
    unittest.main()
