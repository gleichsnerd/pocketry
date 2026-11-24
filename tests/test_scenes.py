"""Scenes against the exact schedule: stored and recalled at once while
stopped, landing on each track's next bar while playing (patterns and mutes
together), a track the scene doesn't name left alone, an empty scene
refused, a scene made into a song part with its mutes heard, saved and
loaded, storing undone; and the scene row by buttons.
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

from pocketry.audio import Music, SceneRow, Sequencer, Transport  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_screens import AppCase  # noqa: E402

BAR = 4 * 6000          # sixteen sixteenths at 120


class Schedule(unittest.TestCase):
    def setUp(self):
        self.e = FakeEngine()
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.bass = self.seq.add_track("bass", slot="bass", length=4)
        self.lead = self.seq.add_track("lead", slot="lead", length=4)
        for t, base in ((self.bass, 30), (self.lead, 60)):
            for p in range(2):
                t.select(p)
                t.set(0, base + p)                       # pattern A plays base, B base + 1
            t.select(0)

    def notes(self, start, end):
        return sorted(n for _, n, _v, _s, w in self.e.of("on") if start <= w < end)

    def test_stopped_recall_is_immediate(self):
        self.seq.store_scene(0)                           # A A, nothing muted
        self.bass.select(1)
        self.lead.mute = True
        self.seq.store_scene(1)
        self.assertTrue(self.seq.recall_scene(0))
        self.assertEqual((self.bass.pattern, self.lead.mute), (0, False))
        self.assertFalse(self.seq.recall_scene(5))

    def test_playing_recall_lands_on_the_bar(self):
        self.bass.select(1)
        self.lead.mute = True
        self.seq.store_scene(3)
        self.bass.select(0)
        self.lead.mute = False
        self.seq.play()
        self.seq.advance(BAR // 2)                        # half way through the first bar
        self.seq.recall_scene(3)
        self.seq.advance(2 * BAR)
        self.assertEqual(self.notes(0, BAR), [30, 60])    # the first bar as it was
        self.assertEqual(self.notes(BAR, 2 * BAR), [31])  # then B on the bass, the lead silent
        self.assertEqual(self.seq.scene, 3)

    def test_unnamed_track_left_alone(self):
        self.seq.store_scene(0)
        del self.seq.scenes[0].patterns["lead"]
        del self.seq.scenes[0].mutes["lead"]
        self.lead.select(1)
        self.seq.recall_scene(0)
        self.assertEqual(self.lead.pattern, 1)

    def test_scene_as_song_part_with_mutes(self):
        self.lead.mute = True
        self.seq.store_scene(0)
        self.lead.mute = False
        self.seq.add_scene_to_song(0, repeats=1)
        self.seq.add_entry(1)                             # a second part, everything playing
        self.seq.song_mode = True
        self.seq.play()
        self.seq.advance(2 * BAR)
        self.assertEqual(self.notes(0, BAR), [30])
        self.assertEqual(self.notes(BAR, 2 * BAR), [30, 60])

    def test_saved_and_loaded(self):
        self.bass.select(1)
        self.seq.store_scene(7)
        d = self.seq.to_dict()
        self.seq.scenes[7] = None
        self.seq.load_dict(d)
        self.assertEqual(self.seq.scenes[7].patterns, {"bass": 1, "lead": 0})


class SceneButtons(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.music = Music(self.app)
        self.track = self.music.add_track("synth", slot="osc", note=60)
        self.app.push(Screen(SceneRow()))
        self.draw()

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def press(self, button):
        self.app.top.dispatch(InputEvent(button, "press"), lambda b: False)
        self.draw()

    def test_store_recall_clear_song_undo(self):
        seq = self.music.sequencer
        self.track.select(2)
        self.app.top.focus("scene:4")
        self.press("Y")                                   # store
        self.assertEqual(seq.scenes[4].patterns, {"synth": 2})
        self.track.select(0)
        self.press("A")                                   # recall (stopped: at once)
        self.assertEqual(self.track.pattern, 2)
        self.press("SELECT")                              # into the song
        self.assertEqual(seq.song[-1].patterns, {"synth": 2})
        self.press("X")
        self.assertIsNone(seq.scenes[4])
        self.app.history.undo()
        self.assertIsNotNone(seq.scenes[4])


if __name__ == "__main__":
    unittest.main()
