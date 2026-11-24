"""The transposer: notes moved within each scale (a step, an octave of
steps, down, notes outside the scale keeping their distance), the shift and
the progression adding up and following the bars, a track that doesn't
follow left alone, saved and loaded, shifting by a key, and its view by
buttons with one undo step for a run of moves.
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

from pocketry.audio import SCALES, Music, Sequencer, Transport, Transposer, TransposeView  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_screens import AppCase  # noqa: E402

BAR = 96000            # four beats at 120


class Moving(unittest.TestCase):
    def test_in_every_scale(self):
        for name, sc in SCALES.items():
            t = Transposer(key=2, scale=name)                       # D
            notes = [62 + s for s in sc]
            self.assertEqual([t.move(n, 1) for n in notes], notes[1:] + [74], name)
            self.assertEqual([t.move(n, len(sc)) for n in notes], [n + 12 for n in notes], name)
            self.assertEqual([t.move(n, -1) for n in notes], [50 + sc[-1]] + notes[:-1], name)

    def test_outside_the_scale_keeps_its_distance(self):
        t = Transposer(key=0, scale="MAJOR")
        self.assertEqual(t.move(61, 1), 63)                         # C# (a semitone above C) to D#
        self.assertEqual(t.move(127, 3), 127)                       # never past the top


class Schedule(unittest.TestCase):
    def setUp(self):
        self.e = FakeEngine()
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.bass = self.seq.add_track("bass", slot="bass", length=16)
        self.drums = self.seq.add_track("lead", slot="lead", length=16)
        self.bass.set(0, 48)
        self.drums.set(0, 36)
        self.drums.follow = False

    def heard(self, bars):
        self.seq.play()
        self.seq.advance(bars * BAR)
        return [(n, w // BAR, s) for _, n, _v, s, w in self.e.of("on")]

    def test_shift_and_progression(self):
        tr = self.seq.transposer
        tr.shift = 1
        tr.progression = [0, 3, 4, 0]                               # I IV V I, plus the shift
        got = self.heard(4)
        self.assertEqual([n for n, _b, s in got if s == 0], [50, 55, 57, 50])
        self.assertEqual([n for n, _b, s in got if s == 1], [36] * 4)   # the drums stay

    def test_bars_per_part(self):
        tr = self.seq.transposer
        tr.progression = [0, 4]
        tr.bars = 2
        self.assertEqual([n for n, _b, s in self.heard(4) if s == 0], [48, 48, 55, 55])

    def test_off_and_saved(self):
        tr = self.seq.transposer
        tr.shift = 2
        tr.on = False
        self.assertEqual([n for n, _b, s in self.heard(1) if s == 0], [48])
        d = self.seq.to_dict()
        self.seq.load_dict(d)
        self.assertEqual((self.seq.transposer.shift, self.seq.transposer.on), (2, False))
        self.assertFalse(self.seq.track("lead").follow)


class View(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.music = Music(self.app)
        self.music.add_track("synth", slot="osc", note=60)
        self.app.push(Screen(TransposeView()))
        self.draw()

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def press(self, button, held=()):
        self.app.top.dispatch(InputEvent(button, "press"), lambda b: b in held)
        self.draw()

    def test_buttons_and_undo(self):
        tr = self.music.sequencer.transposer
        self.app.top.focus("tr:shift")
        self.press("RIGHT", held=("A",))
        self.press("RIGHT", held=("A",))
        self.assertEqual(tr.shift, 2)
        self.app.history.undo()                                     # the run of moves is one step
        self.assertEqual(tr.shift, 0)
        self.app.top.focus("tr:add")
        self.press("A")
        self.assertEqual(tr.progression, [0])
        self.app.top.focus("tr:part:0")
        self.press("UP", held=("A",))
        self.assertEqual(tr.progression, [1])
        self.press("X")
        self.assertEqual(tr.progression, [])
        self.music.transpose_to(64)                                 # E: two steps of C major up
        self.assertEqual(tr.shift, 2)


if __name__ == "__main__":
    unittest.main()
