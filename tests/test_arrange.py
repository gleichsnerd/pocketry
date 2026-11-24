"""The arranger: song parts edited one track at a time (a pattern, a mute),
copied, moved, removed, repeated, each one undo; and SongTimeline by
buttons, frames checked against full redraws.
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

from pocketry.audio import Music, SongTimeline  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402


class Arrange(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_pulse")
        self.audio.add("pulse", "lead")
        self.music = Music(self.app)
        self.a = self.music.add_track("drums", slot="lead")
        self.b = self.music.add_track("bass", slot="lead", length=32)
        for t in (self.a, self.b):
            t.set(0, 60)
        self.music.add_entry()
        self.music.add_entry(2)
        self.seq = self.music.sequencer

    def test_methods(self):
        m, seq = self.music, self.seq
        m.set_entry_pattern(1, "bass", 3)
        self.assertEqual(seq.song[1].patterns["bass"], 3)
        m.set_entry_mute(0, "drums", True)
        self.assertTrue(seq.song[0].mutes["drums"])
        m.duplicate_entry(1)
        self.assertEqual(len(seq.song), 3)
        self.assertEqual(seq.song[2].patterns["bass"], 3)
        m.move_entry(2, 0)
        self.assertEqual(seq.song[0].patterns["bass"], 3)
        self.app.history.undo()
        self.assertEqual(seq.song[0].mutes, {"drums": True})
        m.set_entry_mute(0, "drums", False)
        self.assertEqual(seq.song[0].mutes, {})

    def test_view(self):
        self.app.push(Screen(SongTimeline()))
        self.draw()
        top = self.app.top

        def press(*bs):
            for b in bs:
                top.dispatch(InputEvent(b, "press"), lambda x: False)
                top.dispatch(InputEvent(b, "release"), lambda x: False)
                self.draw()

        def with_a(*bs):
            top.dispatch(InputEvent("A", "press"), lambda x: False)
            for b in bs:
                top.dispatch(InputEvent(b, "press"), lambda x: x == "A")
                self.draw()
            top.dispatch(InputEvent("A", "release"), lambda x: False)
            self.draw()

        press("A")                                                    # mute drums in part 1
        self.assertTrue(self.seq.song[0].mutes.get("drums"))
        press("DOWN", "RIGHT")
        with_a("UP", "UP")                                            # bass in part 2: pattern C
        self.assertEqual(self.seq.song[1].patterns["bass"], 2)
        press("R2")
        self.assertEqual(self.seq.song[1].repeats, 3)
        press("Y")                                                    # a copy after it, the cursor on it
        self.assertEqual(len(self.seq.song), 3)
        with_a("LEFT", "LEFT")                                        # moved to the front
        self.assertEqual(self.seq.song[0].patterns["bass"], 2)
        press("X")
        self.assertEqual(len(self.seq.song), 2)
        self.music.set_song_mode(True)
        self.music.play()
        self.draw()


if __name__ == "__main__":
    unittest.main()
