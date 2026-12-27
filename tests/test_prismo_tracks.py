"""Prismo Tracks (examples/prismo_tracks): the kit, putting and moving notes,
drums a lane a pad, the four dials on every page, parts and the song, writing
by hand, copying, undo all the way back, songs that come back as they were,
the mix, a set for Prismo, and a lot of buttons pressed at random.
python3 -m unittest discover -s tests -v
"""
import ctypes
import importlib.util
import json
import os
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PK_AUDIO", "null")
ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "examples" / "prismo_tracks"
sys.path.insert(0, str(ROOT))
SHARED = [str(APP), str(APP.parent / "prismo_pocket")]
sys.path[1:1] = SHARED
spec = importlib.util.spec_from_file_location("prismo_tracks_main", APP / "main.py")
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)
import kits  # noqa: E402
import prismo_set  # noqa: E402
for p in SHARED:
    if p in sys.path:
        sys.path.remove(p)

import pygame  # noqa: E402

from pocketry.core.input import InputEvent  # noqa: E402

BUF = (ctypes.c_float * 1024)()


def render(engine, blocks):
    top = 0.0
    for _ in range(blocks):
        engine.render_f32(BUF, 512)
        top = max(top, max(map(abs, BUF)))
    return top


class Tracks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        real, here = pt.App.__init__, Path(self.tmp.name)

        def init(app, *a, **kw):
            real(app, *a, **kw)
            app.user_dir = app.projects_dir = here     # nothing kept in the example's own folder
        with mock.patch.object(pt.App, "__init__", init):
            self.app, self.d = pt.make_app()
        self.d.audio.backend.pause()
        self.engine = self.d.audio.engine
        self.app.push(pt.Main(self.d, pt.Pad(self.d)))
        self.stick = {"left": (0.0, 0.0), "right": (0.0, 0.0)}
        self.app.input.stick = lambda side: self.stick[side]

    def tearDown(self):
        self.app.shutdown()
        pygame.init()
        pygame.font.init()
        self.tmp.cleanup()

    def down(self, b):
        self.app.handle(InputEvent(b, "press"))

    def up(self, b):
        self.app.handle(InputEvent(b, "release"))

    def press(self, *buttons):
        for b in buttons:
            self.down(b)
            self.up(b)

    def holding(self, button, *buttons):
        self.down(button)
        self.press(*buttons)
        self.up(button)

    def frames(self, n, dt=.02):
        for _ in range(n):
            self.d.now = time.monotonic() - dt
            self.d.frame()

    def blank(self, col=1, page=None):
        self.d.fresh()
        self.app.history.clear()
        self.d.col = col
        self.d.page = page or pt.GRID
        self.d.settle()

    def song(self):
        d = self.d
        return json.loads(json.dumps([d.seq.to_dict()["tracks"], [e.to_dict() for e in d.seq.song], d.to_dict()["voices"],
                                      {k: v for k, v in d.params.to_dict().items() if "_ch." in k}]))

    # -- the kit -------------------------------------------------------------------
    def test_every_pad_of_every_kit_is_heard(self):
        for name, _spec in kits.KITS:
            self.d.use(self.d.voices[0], name)
            for n in range(16):
                slot = self.engine.slot("kick" if n == 0 else "kit").index
                self.engine.reset()
                self.engine.note_on(36 + n, .9, slot=slot)
                self.assertGreater(render(self.engine, 12), .01, (name, kits.PADS[n]))
        self.assertGreater(len(self.d.voices[0].sound), 10)

    # -- notes ---------------------------------------------------------------------
    def test_putting_moving_and_clearing(self):
        self.blank()
        t = self.d.voices[1].lanes[0]
        self.press("A")
        first = list(t.steps[0].notes)
        self.assertTrue(t.steps[0].on)
        self.holding("A", "UP", "UP")
        moved = t.steps[0].notes[0]
        self.assertGreater(moved, first[0])
        self.assertIn((moved - self.d.key) % 12, pt.SCALES[self.d.scale][1])
        self.holding("A", "RIGHT")
        self.assertEqual(t.steps[0].notes, [moved + 12])
        self.press("DOWN", "DOWN", "A")                      # the next is the last one again
        self.assertEqual(t.steps[2].notes, [moved + 12])
        self.press("B")
        self.assertTrue(t.steps[2].empty)
        for _ in range(12):
            self.app.undo()
        self.assertTrue(all(s.empty for s in t.steps))

    def test_the_roll_makes_chords_and_lengths(self):
        self.blank(2, pt.CLOSE)
        t = self.d.voices[2].lanes[0]
        self.press("A", "UP", "UP", "A", "UP", "UP", "A")
        self.assertEqual(len(t.steps[0].notes), 3)
        self.press("A")                                      # on one that's there: it goes
        self.assertEqual(len(t.steps[0].notes), 2)
        self.press("DOWN", "DOWN")
        self.holding("A", "RIGHT", "RIGHT", "RIGHT")         # held and pushed: longer, and still there
        self.assertEqual((len(t.steps[0].notes), t.steps[0].gate), (2, 4.0))

    def test_drums_are_a_lane_a_pad(self):
        self.blank(0, pt.CLOSE)
        d, v = self.d, self.d.voices[0]
        v.lane = 0
        self.press("A", "UP", "UP", "A")                     # a kick and a snare on the same step
        self.assertEqual([n for n, _s in v.hits(0, 0)], [0, 2])
        d.turn(0, .3)
        self.assertAlmostEqual(v.lanes[2].steps[0].velocity, .3)
        self.assertAlmostEqual(v.lanes[0].steps[0].velocity, .8)
        d.page = pt.GRID
        self.press("B")                                      # from the grid, the whole step
        self.assertEqual(v.hits(0, 0), [])

    def test_a_steps_own_controls_are_heard_and_put_back(self):
        self.blank(0, pt.CLOSE)
        d = self.d
        d.voices[0].lane = 6
        self.press("A")
        d.row = 8
        self.press("A")
        d.dialset[pt.CLOSE] = 2
        d.turn(0, 1.0)                                       # the second tom, an octave up
        self.assertIn("kit.p7_tune", d.step().locks)

        def turns(block):
            left = [block[i] for i in range(0, len(block), 2)]
            return sum(a < 0 <= b for a, b in zip(left, left[1:]))
        d.play(False)
        at = [d.music.transport.frame_at(b) for b in (0, 2)]
        got = []
        while self.engine.frames < at[1] + 6000:
            d.seq.advance()
            self.engine.render_f32(BUF, 512)
            got.extend(BUF)
        a, b = (turns(got[2 * (f + 1500):2 * (f + 5500)]) for f in at)
        self.assertGreater(b, a * 1.6)
        d.stop()
        self.assertEqual(d.dials()[0].at, 1.0)

    # -- the dials ---------------------------------------------------------------------
    def test_every_dial_on_every_page(self):
        d = self.d
        for col in (0, 3):
            for page in pt.PAGES:
                d.page, d.col = page, col
                d.row = 0
                d.settle()
                if col == 0:
                    d.voice.lane = d.voice.pad = 13
                for which in range({pt.GRID: 4, pt.CLOSE: 4, pt.MIX: 2, pt.SOUND: 2 if col == 0 else 5}.get(page, 1)):
                    if page in d.dialset:
                        d.dialset[page] = which
                    d.kitview, d.view = which % 2, pt.VIEWS[which % 5]
                    for side, axis in (("left", 0), ("left", 1), ("right", 0), ("right", 1)):
                        i = (0 if side == "left" else 2) + axis
                        if page == pt.MIX and which == 1 and i == 3 and col == 0:
                            continue                          # the drums don't make room for themselves
                        for push in (1.0, -1.0):
                            self.stick[side] = (push, 0.0) if axis == 0 else (0.0, push)
                            self.frames(70)
                            at = d.dials()[i].at
                            if which == 2 and page in d.dialset and col == 3 and i == 1 and push < 0:
                                continue                      # its wave's as low as it goes
                            far = (.6, .4) if which == 2 and page in d.dialset else (.93, .07)   # a control's own end can come first
                            self.assertTrue(at > far[0] if push > 0 else at < far[1], (page, col, which, i, push, at))
                        self.stick[side] = (0.0, 0.0)
                    self.app._draw(time.monotonic())

    # -- the song ------------------------------------------------------------------------
    def test_parts(self):
        d = self.d
        n = len(d.seq.song)
        d.page, d.col, d.part = pt.SONG, 4, 2
        self.press("X")
        self.assertEqual((len(d.seq.song), d.part), (n + 1, 3))
        self.holding("A", "UP")
        self.assertEqual((d.pattern_of(d.voice), d.pattern_of(d.voice, 2)), (1, 0))
        self.assertEqual(d.voice.lanes[0].pattern, 1)
        self.press("Y")
        self.assertTrue(d.muted(d.voice))
        self.holding("SELECT", "UP")
        self.assertEqual((d.part, d.pattern_of(d.voice, 2)), (2, 1))
        self.press("B")
        self.assertEqual(len(d.seq.song), n)
        for _ in range(5):
            self.app.undo()
        self.assertEqual(len(d.seq.song), n)
        self.assertFalse(d.muted(d.voice))

    def test_the_song_plays_from_where_it_is_told(self):
        d = self.d
        d.page, d.part = pt.SONG, 5
        self.press("START")
        self.assertTrue(d.whole)
        for _ in range(60):
            d.seq.advance()
            render(self.engine, 1)
        self.assertEqual(d.seq.playing_entry, 5)
        self.frames(1)
        self.assertIsNotNone(d.playhead(d.voices[1]))
        self.press("START")
        self.assertFalse(d.music.playing)
        d.page = pt.GRID
        self.press("START")
        self.assertFalse(d.whole)
        d.stop()

    def test_nothing_is_late_lost_or_too_loud(self):
        d = self.d
        d.part = 6
        d.play(True)
        top = 0.0
        while d.music.transport.position() < 18:
            d.seq.advance()
            top = max(top, render(self.engine, 1))
        self.assertEqual((d.seq.late, d.seq.dropped), (0, 0))
        self.assertTrue(.3 < top < 1.0, top)
        d.stop()

    # -- by hand ------------------------------------------------------------------------------
    def test_writing_step_by_step(self):
        self.blank()
        t = self.d.voices[1].lanes[0]
        self.press("Y")
        self.assertTrue(self.d.hands)
        self.press("LEFT")
        self.assertTrue(t.steps[0].empty)                    # only playing, so far
        self.press("SELECT", "LEFT")
        self.down("LEFT"), self.down("UP"), self.up("LEFT"), self.up("UP")
        self.holding("SELECT", "RIGHT")
        self.press("A")
        keys = self.d.hand_keys()
        self.assertEqual([t.steps[i].notes for i in range(4)], [[keys[0]], [keys[0], keys[2]], [], [keys[7]]])
        self.press("MENU")
        self.assertFalse(self.d.hands)
        self.assertEqual(self.d.held, {})

    def test_copying(self):
        d = self.d
        d.col, d.part, d.row = 5, 1, 0
        d.settle()
        self.holding("SELECT", "A")
        self.press("R2")
        t = d.voice.lanes[0]
        before = [s.to_dict() for s in t.pattern_steps(1)[:32]]
        self.assertFalse(d.voice.used(2))
        self.holding("SELECT", "X")
        self.assertEqual([s.to_dict() for s in t.steps[:32]], before)
        self.assertEqual(d.voice.length, 32)
        self.app.undo()
        self.assertFalse(d.voice.used(2))
        d.col, d.part = 3, 0
        d.settle()
        self.holding("SELECT", "DOWN", "DOWN", "DOWN", "A")
        self.assertEqual(d.clip[1], 4)
        d.col = 4
        d.settle()
        self.holding("SELECT", "X")                          # a step's own controls come along, for the new track
        self.assertIn("t4.f1_cutoff", d.voice.lanes[0].steps[d.row].locks)

    # -- keeping it --------------------------------------------------------------------------------
    def test_a_song_comes_back(self):
        d = self.d
        d.col = 2
        d.step_sound(1)
        d.turn(0, .4)
        was = self.song()
        self.app.save("Kept")
        d.fresh()
        self.assertNotEqual(self.song(), was)
        self.app.load(self.app.projects_dir / "Kept.json")
        self.assertEqual(self.song(), was)

    def test_a_sound_of_ones_own_and_prismo_pockets(self):
        d = self.d
        d.col = 3
        d.page, d.view = pt.SOUND, pt.VIEWS[1]
        d.turn(1, .7)
        mine = dict(d.voice.sound)
        d.keep("Mine")
        with mock.patch.object(d, "shelves", lambda: [Path(self.tmp.name) / "presets" / "prism"]):
            self.assertEqual([s[1] for s in d.all_sounds()].count("Mine"), 1)
        d.col = 1
        d.use(d.voice, "Mine", "Yours")
        for k, v in mine.items():
            self.assertAlmostEqual(d.voice.sound.get(k, v + 1), v, 4, k)

    def test_a_set_for_prismo(self):
        d = self.d
        path, lost = prismo_set.save(d, Path(self.tmp.name) / "x.prismo")
        doc = json.loads(path.read_text())
        self.assertEqual(lost, ["slides and shakes"])
        self.assertEqual([t["kind"] for t in doc["tracks"]], ["instrument"] * 8 + ["return"] * 2)
        ids = [t["id"] for t in doc["tracks"]] + [c["id"] for t in doc["tracks"] for c in t["clips"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(doc["next_id"], max(ids))
        kick = doc["tracks"][0]["clips"]
        self.assertEqual(kick[0]["start"], 32.0)             # it comes in with the third part
        self.assertEqual([n["start"] for n in kick[0]["notes"]][:4], [0, 2, 4, 6])
        for t in doc["tracks"]:
            for a in t["automation"]:
                beats = [p["beat"] for p in a["points"]]
                self.assertEqual(beats, sorted(beats))
            for c in t["clips"]:
                self.assertTrue(all(0 <= n["start"] < c["length"] and n["length"] > 0 for n in c["notes"]))

    def test_the_wav_is_the_whole_song(self):
        d = self.d
        d.seq.song = d.seq.song[:1]
        d.sync()
        got = []
        with mock.patch.object(d.music, "bounce", lambda **k: got.append((d.seq.song_mode, k["tail"]))):
            pt.render(d)
        self.assertEqual(got, [(True, 4.0)])

    # -- anything at all -----------------------------------------------------------------------------
    def test_buttons_at_random(self):
        dice, d = random.Random(7), self.d
        buttons = ("UP", "DOWN", "LEFT", "RIGHT", "A", "B", "X", "Y", "L1", "R1", "L2", "R2", "START", "SELECT")
        down = set()
        for k in range(2500):
            b = dice.choice(buttons)
            if b in down:
                down.discard(b)
                self.up(b)
            else:
                down.add(b)
                self.down(b)
            if dice.random() < .3:
                self.stick["left"] = (dice.choice((0, 1, -1)), dice.choice((0, 0, 1, -1)))
                self.stick["right"] = (dice.choice((0, 0, 1, -1)), dice.choice((0, 1, -1)))
            self.frames(1)
            if k % 5 == 0:
                d.seq.advance()
                self.assertLessEqual(render(self.engine, 1), 1.0)
                self.app._draw(time.monotonic())
            self.assertTrue(d.seq.song)
        for b in down:
            self.up(b)
        d.stop()
        d.let_go()
        while self.app.history.can_undo:                     # and all of it can be taken back
            self.app.history.undo()
        self.app._draw(time.monotonic())


if __name__ == "__main__":
    unittest.main()
