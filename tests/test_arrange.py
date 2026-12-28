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
        self.audio.load_plugin("pk_wavetable")
        self.audio.add("wavetable", "lead")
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

    def test_jump_to_part(self):
        m, seq = self.music, self.seq
        m.set_entry_pattern(1, "bass", 1)
        m.add_entry()
        m.set_entry_pattern(2, "bass", 2)
        m.set_song_mode(True)
        m.play()
        seq.advance(seq.transport.frame_at(5.0))          # into the second bar of part 0 (8 bars long)
        when = m.jump_to_part(2)
        self.assertEqual(when % 4, 0)
        self.assertGreater(when, 4.0)
        self.assertEqual(seq.entry_at(when - 0.5)[0], 0)  # before it: still part 0
        self.assertEqual(seq.entry_at(when)[:1], (2,))    # from it: the top of part 2
        self.assertEqual(seq.entry_at(when)[2], 0.0)
        bass = seq.track("bass")
        n = int(when / bass.rate)
        self.assertEqual(seq.locate(bass, n), (2, 0))
        # at the end of the part instead: once part 2 is playing, after its 8 beats
        seq.advance(seq.transport.frame_at(when + 1.0))
        later = m.jump_to_part(0, at="part")
        self.assertAlmostEqual(seq.entry_at(later)[2], 0.0)
        self.assertEqual(seq.entry_at(later)[0], 0)
        self.assertEqual(seq.entry_at(later - 0.5)[0], 2)
        self.assertAlmostEqual(later, when + seq.entry_beats(seq.song[2]))
        m.stop()
        m.jump_to_part(1)                                  # stopped: where play starts
        m.play()
        self.assertEqual(seq.entry_at(0.0)[0], 1)
        m.stop()
        m.play()                                           # and only that once
        self.assertEqual(seq.entry_at(0.0)[0], 0)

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
        press("RIGHT", "B")                                           # play from part 2 on the next bar
        self.assertEqual(self.seq.pending_jump, 1)
        self.draw()

    def test_lock_lane(self):
        from pocketry.audio import LockLane
        p = self.audio.params
        p.set("lead.filter", 1000.0)
        self.app.push(Screen(LockLane(self.a, "lead.filter")))
        self.draw()
        top = self.app.top
        top.focus("lane:drums")

        def tap(b, held=()):
            top.dispatch(InputEvent(b, "press"), lambda x: x in held)
            top.dispatch(InputEvent(b, "release"), lambda x: x in held)
            self.draw()

        knob = p["lead.filter"].norm()
        top.dispatch(InputEvent("A", "press"), lambda x: False)
        top.dispatch(InputEvent("UP", "press"), lambda x: x == "A")          # raise step 1's lock
        for _ in range(3):
            top.dispatch(InputEvent("RIGHT", "press"), lambda x: x == "A")   # and carry it along
        top.dispatch(InputEvent("A", "release"), lambda x: False)
        self.draw()
        locks = [s.locks.get("lead.filter") for s in self.a.steps[:5]]
        self.assertIsNotNone(locks[3])
        self.assertIsNone(locks[4])
        self.assertAlmostEqual(p["lead.filter"].norm_of(locks[0]), knob + 0.05, places=3)
        self.assertEqual(len({round(v, 3) for v in locks[:4]}), 1)
        tap("X")                                                             # step 4's lock away
        self.assertNotIn("lead.filter", self.a.steps[3].locks)
        tap("RIGHT")
        tap("A")                                                             # an empty step: the last value drawn
        self.assertAlmostEqual(self.a.steps[4].locks["lead.filter"], locks[0], places=3)
        self.app.history.undo()
        self.assertNotIn("lead.filter", self.a.steps[4].locks)
        self.a.edit(4, locks={"lead.filter": locks[0]}, merge=False)
        top.focus("lane:drums")
        top.dispatch(InputEvent("A", "press"), lambda x: False)               # a ramp drawn fast, between frames
        for _ in range(4):
            top.dispatch(InputEvent("RIGHT", "press"), lambda x: x == "A")
            top.dispatch(InputEvent("UP", "press"), lambda x: x == "A")
        top.dispatch(InputEvent("A", "release"), lambda x: False)
        self.draw()
        ramp = [p["lead.filter"].norm_of(self.a.steps[i].locks["lead.filter"]) for i in range(4, 9)]
        self.assertEqual([round(b - a, 3) for a, b in zip(ramp, ramp[1:])], [0.05] * 4)
        self.music.play()
        self.draw()

    def test_session_grid(self):
        from pocketry.audio import SessionGrid
        self.app.push(Screen(SessionGrid()))
        self.draw()
        top = self.app.top
        top.focus("session")

        def tap(*bs):
            for b in bs:
                top.dispatch(InputEvent(b, "press"), lambda x: False)
                top.dispatch(InputEvent(b, "release"), lambda x: False)
                self.draw()

        tap("RIGHT", "A")                                  # stopped: drums show B at once
        self.assertEqual(self.a.pattern, 1)
        self.music.play()
        tap("DOWN", "RIGHT", "A")                          # playing: bass cued to C
        self.assertEqual(self.b.cued, 2)
        tap("LEFT", "LEFT", "LEFT", "A")                   # the name: muted
        self.assertTrue(self.b.mute)
        tap("UP", "UP", "RIGHT", "RIGHT", "RIGHT", "RIGHT", "A")   # the letter D: every track
        self.assertEqual((self.a.cued, self.b.cued), (3, 3))

    def test_go_to_page(self):
        from pocketry.audio import ParamPages
        from pocketry.core.ui import Text
        pages = [(f"P{i}", Text(f"page {i}"), "") for i in range(6)]
        self.app.push(ParamPages(pages))
        self.draw()
        self.app.open_menu()
        self.draw()
        menu = self.app.top
        labels = [label for p in self.app._menu_providers for label, _cb in p()]
        self.assertIn("Go to page...", labels)
        go = [cb for p in self.app._menu_providers for label, cb in p() if label == "Go to page..."][0]
        go()
        self.draw()
        self.assertIsNot(self.app.top, menu)
        self.app.top.dispatch(InputEvent("DOWN", "press"), lambda b: False)
        self.app.top.dispatch(InputEvent("DOWN", "press"), lambda b: False)
        self.app.top.dispatch(InputEvent("DOWN", "press"), lambda b: False)
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertEqual(len(self.app.screens), 1)                              # back on the pages
        from test_views import texts
        self.assertIn("page 3", texts(self.app.top.root))
        self.app.pop()
        self.draw()
        self.assertNotIn("Go to page...", [label for p in self.app._menu_providers for label, _cb in p()])


if __name__ == "__main__":
    unittest.main()
