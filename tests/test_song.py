"""Patterns and the song, against the exact schedule: patterns kept apart
(and their undo), a cued pattern landing on the bar, a song's parts in
turn with repeats and looping, a part as long as its longest pattern,
recording into the pattern playing, saving (and loading the older format),
the service's song edits with undo, bounce length, and the views: pattern
row, song list, a step grid paging past 32.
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

from pocketry.audio import Music, PatternRow, Sequencer, SongList, StepGrid, Transport  # noqa: E402
from pocketry.core.ui import Column, Screen  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_screens import AppCase  # noqa: E402

STEP = 6000  # a sixteenth at 120 BPM
BAR = 16 * STEP


class Lengths(unittest.TestCase):
    def test_a_songs_length_follows_whatever_it_comes_from(self):
        """It's remembered between askings; written to in any way there is, it's right the next time."""
        seq = Sequencer(FakeEngine(), fake_params(), seed=1)
        a, b = seq.add_track("a", slot="bass"), seq.add_track("b", slot="bass")
        part, _other = seq.add_entry(1, {"a": 0, "b": 0}), seq.add_entry(1, {"a": 1})

        def check(want):
            self.assertAlmostEqual(seq.song_beats(), want)
            self.assertAlmostEqual(sum(seq.entry_beats(e) for e in seq.song), want)
            with seq.steady():
                self.assertEqual(seq.entry_at(want - .01)[0], len(seq.song) - 1)
        seq.song_mode = True
        check(8)
        part.repeats = 3
        check(16)
        a._lengths[1] = 32
        check(20)
        part.patterns["b"] = 2
        b._lengths[2] = 64
        check(56)
        b.rate = .5
        check(104)
        b.pattern = 2                       # what a part that doesn't name it plays
        check(128)
        del seq.song[0]
        check(32)
        seq.add_track("c", slot="bass")._lengths[0] = 64
        seq.tracks[-1].rate = 1.0
        check(64)


class PatternTests(unittest.TestCase):
    def setUp(self):
        self.e = FakeEngine()
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.bass = self.seq.add_track("bass", slot="bass")
        self.bass.set(0, 60)              # A
        self.bass.select(1)
        self.bass.set(0, 62)              # B
        self.bass.select(0)

    def ons(self, until):
        self.seq.advance(until)
        return [(n, w) for _, n, _v, _s, w in self.e.of("on")]

    def test_patterns_are_kept_apart(self):
        self.assertEqual(self.bass.steps[0].notes, [60])
        self.assertEqual(self.bass.pattern_steps(1)[0].notes, [62])
        self.assertTrue(self.bass.pattern_used(1))
        self.assertFalse(self.bass.pattern_used(2))

    def test_an_edit_is_undone_in_its_own_pattern(self):
        from pocketry.core.history import History
        h = self.bass.history = History()
        self.bass.select(1)
        self.bass.edit(0, notes=[64])
        self.bass.select(0)
        h.undo()
        self.assertEqual(self.bass.pattern_steps(1)[0].notes, [62])
        self.assertEqual(self.bass.steps[0].notes, [60])

    def test_a_cue_lands_on_the_bar(self):
        self.seq.play()
        self.seq.advance(3 * STEP)
        self.bass.cue(1)
        self.assertEqual(self.ons(2 * BAR), [(60, 0), (62, BAR)])
        self.assertEqual(self.bass.pattern, 1)

    def test_select_switches_at_once(self):
        self.bass.set(8, 61)
        self.bass.select(1)
        self.bass.set(8, 63)
        self.bass.select(0)
        self.seq.play()
        self.seq.advance(STEP)
        self.bass.select(1)
        self.assertEqual(self.ons(BAR), [(60, 0), (63, 8 * STEP)])

    def test_a_song_plays_its_parts_in_turn_and_loops(self):
        self.seq.add_entry(2, {"bass": 0})
        self.seq.add_entry(1, {"bass": 1})
        self.seq.song_mode = True
        self.assertEqual(self.seq.song_beats(), 12.0)
        self.seq.play()
        self.assertEqual(self.ons(4 * BAR), [(60, 0), (60, BAR), (62, 2 * BAR), (60, 3 * BAR)])

    def test_a_part_lasts_its_longest_pattern(self):
        lead = self.seq.add_track("lead", slot="lead", rate=0.5)
        lead.length = 16                  # 8 beats: two bars
        lead.set(0, 72)
        self.seq.add_entry(1, {"bass": 0, "lead": 0})
        self.seq.add_entry(1, {"bass": 1, "lead": 0})
        self.seq.song_mode = True
        self.assertEqual(self.seq.song_beats(), 16.0)
        self.seq.play()
        bass = [(n, w) for n, w in self.ons(4 * BAR) if n < 70]
        self.assertEqual(bass, [(60, 0), (60, BAR), (62, 2 * BAR), (62, 3 * BAR)])  # the short one repeats

    def test_recording_goes_into_the_pattern_playing(self):
        self.seq.add_entry(1, {"bass": 0})
        self.seq.add_entry(1, {"bass": 1})
        self.seq.song_mode = True
        self.seq.play()
        self.e.frames = BAR + 4 * STEP    # in the second part: pattern B
        self.assertEqual(self.seq.record_note(self.bass, 67, 0.9), 4)
        self.assertEqual(self.bass.pattern_steps(1)[4].notes, [67])
        self.assertFalse(self.bass.steps[4].on)   # A, the one shown, untouched

    def test_saved_and_loaded_and_the_older_format(self):
        self.bass.select(1)
        self.bass.length = 12
        self.seq.add_entry(3, {"bass": 1})
        self.seq.song_mode = True
        d = self.seq.to_dict()
        other = Sequencer(FakeEngine(), fake_params())
        o = other.add_track("bass", slot="bass")
        other.load_dict(d)
        self.assertEqual((o.pattern, o.length, o.pattern_steps(1)[0].notes, o.pattern_steps(0)[0].notes),
                         (1, 12, [62], [60]))
        self.assertEqual((other.song[0].repeats, other.song[0].patterns, other.song_mode), (3, {"bass": 1}, True))
        old = {"tracks": [{"name": "bass", "length": 8, "steps": {"2": {"on": True, "notes": [50]}}}]}
        other.load_dict(old)
        self.assertEqual((o.pattern, o.length, o.steps[2].notes, other.song), (0, 8, [50], []))


class SongServiceTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.music = Music(self.app)
        self.track = self.music.add_track("synth", slot="osc", note=60)

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def test_song_edits_undo_and_bounce_follows_the_song(self):
        m = self.music
        m.add_entry(2)
        self.track.select(1)
        m.add_entry()
        m.set_repeats(1, 3)
        self.assertEqual([(e.patterns, e.repeats) for e in m.sequencer.song],
                         [({"synth": 0}, 2), ({"synth": 1}, 3)])
        self.app.undo()
        self.assertEqual(m.sequencer.song[1].repeats, 1)
        m.set_song_mode(True)
        self.assertEqual(m.song_beats(), 12.0)
        m.remove_entry(0)
        self.assertEqual(len(m.sequencer.song), 1)
        self.app.undo()
        self.assertEqual(len(m.sequencer.song), 2)
        labels = [label for label, _ in m._menu_items()]
        self.assertIn("Song mode: on", labels)

    def test_views_driven_by_buttons(self):
        self.app.push(Screen(Column(PatternRow(self.track), SongList(), flex=1)))
        self.draw()
        self.app.top.focus("pattern:synth:2")
        self.press("A")
        self.assertEqual(self.track.pattern, 2)
        self.track.select(0)
        self.track.set(0, 60)
        self.draw()
        self.app.top.focus("pattern:synth:3")
        self.press("Y")                    # copy A into D and show it
        self.assertEqual((self.track.pattern, self.track.steps[0].notes), (3, [60]))
        self.app.top.focus("list")
        self.press("A")                    # the only row: add a part
        self.assertEqual(len(self.music.sequencer.song), 1)
        self.press("UP", "A")              # the part: one more repeat
        self.assertEqual(self.music.sequencer.song[0].repeats, 2)
        self.press("X")
        self.assertEqual(self.music.sequencer.song, [])

    def test_the_step_grid_pages_past_32(self):
        self.track.length = 48
        self.track.set(40, 70)
        self.app.push(Screen(StepGrid(self.track, page=1)))
        self.draw()
        ids = set()

        def walk(n):
            fid = n.element.props.get("focus_id") if hasattr(n, "element") else None
            if fid:
                ids.add(fid)
            for c in getattr(n, "children", []):
                walk(c)
        walk(self.app.top.root)
        self.assertIn("step:synth:40", ids)
        self.assertNotIn("step:synth:0", ids)
        self.assertEqual(len([i for i in ids if i.startswith("step:")]), 16)


if __name__ == "__main__":
    unittest.main()
