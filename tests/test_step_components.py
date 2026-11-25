"""Step components against the exact schedule: repeat and fade, every and
fill counting rounds, octave, wander, pick, strum both ways, loose staying
within a quarter step, bend sliding in, jump shortening the loop; saved,
loaded and undone; and the step screen adding, changing and removing them
by buttons, every frame equal to a full redraw.
python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import COMPONENTS, Music, Sequencer, StepComponents, Transport  # noqa: E402
from pocketry.core.history import History  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_screens import AppCase  # noqa: E402

SR = 48000
STEP = 6000   # a sixteenth at 120


class BendingEngine(FakeEngine):
    def bend(self, semitones, slot=0, when=0, **_):
        self.log.append(("bend", round(semitones, 3), slot, when))
        return True


class Schedule(unittest.TestCase):
    def setUp(self):
        self.e = BendingEngine()
        self.seq = Sequencer(self.e, fake_params(), seed=3)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.t = self.seq.add_track("bass", slot="bass", length=4)

    def ons(self):
        return [(n, v, w) for _, n, v, _s, w in self.e.of("on")]

    def run_bars(self, bars):
        self.seq.play()
        self.seq.advance(bars * 4 * STEP)

    def test_repeat_and_fade(self):
        self.t.set(0, 40, velocity=1.0, gate=0.5)
        self.t.set_component(0, "repeat", 3)
        self.t.set_component(0, "fade", 0.5)
        self.run_bars(1)
        self.assertEqual([w for *_, w in self.ons()], [0, 2000, 4000])
        self.assertEqual([v for _n, v, _w in self.ons()], [1.0, 0.5, 0.25])
        offs = [w for *_, w in self.e.of("off")]
        self.assertTrue(all(off - on < 2000 for off, on in zip(offs, [0, 2000, 4000])))   # each ends before the next

    def test_every_and_fill_count_rounds(self):
        self.t.set(0, 40)
        self.t.set(2, 50)
        self.t.set_component(0, "every", 2)
        self.t.set_component(2, "fill", 4)
        self.run_bars(8)
        self.assertEqual([w // (4 * STEP) for n, _v, w in self.ons() if n == 40], [0, 2, 4, 6])
        self.assertEqual([w // (4 * STEP) for n, _v, w in self.ons() if n == 50], [3, 7])

    def test_turns_pick_times_round_in_a_cycle(self):
        """turns: a mask of the times round a cycle of `cycle` that the step plays."""
        self.t.set(0, 40)
        self.t.set(1, 50)
        self.t.set(2, 60)
        self.t.set_component(0, "cycle", 3)
        self.t.set_component(0, "turns", 2)          # only the second time round of three
        self.t.set_component(1, "cycle", 3)
        self.t.set_component(1, "turns", 1 | 4)      # the first and the third
        self.t.set_component(2, "turns", 2)          # cycle defaults to two
        self.run_bars(6)
        self.assertEqual([w // (4 * STEP) for n, _v, w in self.ons() if n == 40], [1, 4])
        self.assertEqual([w // (4 * STEP) for n, _v, w in self.ons() if n == 50], [0, 2, 3, 5])
        self.assertEqual([w // (4 * STEP) for n, _v, w in self.ons() if n == 60], [1, 3, 5])

    def test_octave_wander_pick(self):
        self.t.set(0, [48, 52, 55])
        self.t.set_component(0, "octave", -1)
        self.run_bars(1)
        self.assertEqual(sorted(n for n, _v, _w in self.ons()), [36, 40, 43])
        self.e.log.clear()
        self.t.remove_component(0, "octave")
        self.t.set_component(0, "pick")
        self.run_bars(8)
        self.assertEqual(len(self.ons()), 8)                                    # one note each time
        self.assertGreater(len({n for n, _v, _w in self.ons()}), 1)            # not always the same one
        self.e.log.clear()
        self.t.remove_component(0, "pick")
        self.t.set(0, 60)
        self.t.set_component(0, "wander", 3)
        self.run_bars(16)
        got = {n for n, _v, _w in self.ons()}
        self.assertTrue(got <= set(range(57, 64)) and len(got) > 3, got)

    def test_strum_both_ways(self):
        self.t.set(0, [60, 64, 67], gate=1.0)
        self.t.set_component(0, "strum", 0.5)
        self.run_bars(1)
        self.assertEqual([(n, w) for n, _v, w in self.ons()], [(60, 0), (64, 1500), (67, 3000)])
        self.e.log.clear()
        self.t.set_component(0, "strum", -0.5)
        self.run_bars(1)
        self.assertEqual([(n, w) for n, _v, w in self.ons()], [(67, 0), (64, 1500), (60, 3000)])

    def test_loose_stays_near(self):
        for i in range(4):
            self.t.set(i, 60, velocity=0.6)
            self.t.set_component(i, "loose", 1.0)
        self.run_bars(8)
        times = [w for *_, w in self.ons()]
        drift = [abs(w - round(w / STEP) * STEP) for w in times]
        self.assertTrue(all(d <= STEP // 4 for d in drift))
        self.assertGreater(len(set(drift)), 5)
        self.assertGreater(len({v for _n, v, _w in self.ons()}), 5)

    def test_bend_slides_in(self):
        self.t.set(0, 60, gate=0.5)
        self.t.set_component(0, "bend", -2)
        self.run_bars(1)
        bends = self.e.of("bend")
        self.assertEqual((bends[0][1], bends[0][3]), (-2.0, 0))
        self.assertEqual(bends[-1][1], 0.0)
        self.assertLessEqual(bends[-1][3], 3001)

    def test_jump_shortens_the_loop(self):
        self.t.length = 8
        for i in range(8):
            self.t.set(i, 40 + i)
        self.t.set_component(2, "jump", 1)                                      # 1 2 3 1 2 3 ...
        self.seq.play()
        self.seq.advance(9 * STEP)
        self.assertEqual([n for n, _v, _w in self.ons()], [40, 41, 42, 40, 41, 42, 40, 41, 42])

    def test_saved_loaded_undone(self):
        self.t.history = h = History()
        self.t.set(1, 50)
        self.t.set_component(1, "repeat", 4)
        self.t.set_component(1, "repeat", 99)                                   # clamped
        self.assertEqual(self.t.steps[1].comps, {"repeat": 8.0})
        d = self.t.to_dict()
        self.t.clear()
        self.t.load_dict(d)
        self.assertEqual(self.t.steps[1].comps, {"repeat": 8.0})
        self.t.remove_component(1, "repeat")
        h.undo()
        self.assertEqual(self.t.steps[1].comps, {"repeat": 8.0})
        d["steps"]["1"]["comps"]["nonsense"] = 3                               # unknown ones are dropped
        self.t.load_dict(d)
        self.assertEqual(set(self.t.steps[1].comps), {"repeat"})
        with self.assertRaises(KeyError):
            self.t.set_component(1, "nonsense")


class StepScreen(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.music = Music(self.app)
        self.track = self.music.add_track("synth", slot="osc", note=60)
        self.track.set(0, 60)
        self.app.push(Screen(StepComponents(self.track, 0)))
        self.draw()

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def press(self, button, held=()):
        self.app.top.dispatch(InputEvent(button, "press"), lambda b: b in held)
        self.draw()

    def test_add_change_remove(self):
        self.app.top.focus("comp:add")
        self.press("A")                                                        # the menu of components
        self.press("A")                                                        # the first: EVERY
        self.assertEqual(self.track.steps[0].comps, {"every": COMPONENTS["every"][2]})
        self.app.top.focus("comp:every")
        self.press("RIGHT", held=("A",))
        self.assertEqual(self.track.steps[0].comps["every"], 3)
        self.press("X")
        self.assertEqual(self.track.steps[0].comps, {})


if __name__ == "__main__":
    unittest.main()
