"""The players, against the exact schedule they write: arpeggio types,
patterns that pause or skip, HOLD, KEY trigger and running free while the
transport is stopped; endless recording, transposing, directions, rotate
and manual stepping; finger patterns per key, MONO and POLY, drums; hold's
break point, MONO and POLY, transpose and clear; sketch's snapping,
looping, moving, erasing and transposing; tombola's balls staying inside,
hitting walls, dying out without bounce, and the motor; and, through the
Music service, keys going to the active player and a player kept in a project.
python3 -m unittest discover -s tests -v
"""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Sequencer, Transport  # noqa: E402
from pocketry.audio.sequencing.players import (Arpeggio, Endless, Finger, Hold, Sketch,  # noqa: E402
                                               Tombola, make)
from test_music import FakeEngine  # noqa: E402

SR = 48000
STEP = 6000          # a sixteenth at 120 bpm


class Rig:
    def __init__(self, player, play=True):
        self.e = FakeEngine()
        self.t = Transport(self.e, 120.0)
        self.s = Sequencer(self.e, None, self.t)
        self.p = player
        self.s.player = player
        player._seq = self.s
        if play:
            self.s.play()
        self.start = self.t.frame_at(0.0)

    def run(self, steps):
        """Schedule `steps` sixteenths and return the note-ons as (note, frame
        relative to the start, in steps)."""
        self.s.advance(self.start + steps * STEP)
        return [(n, (w - self.start) / STEP) for _, n, _v, _s, w in self.e.of("on")]

    def notes(self, steps):
        return [n for n, _ in self.run(steps)]


def press(p, *notes, velocity=0.8):
    for n in notes:
        p.press(n, velocity)


class ArpeggioTests(unittest.TestCase):
    def test_types(self):
        expect = {"UP": [60, 64, 67, 60, 64, 67], "DOWN": [67, 64, 60, 67, 64, 60],
                  "UPDOWN": [60, 64, 67, 64, 60, 64], "ORDER": [64, 60, 67, 64, 60, 67]}
        for kind, want in expect.items():
            r = Rig(Arpeggio("bass", type=kind))
            press(r.p, 64, 60, 67)
            self.assertEqual(r.notes(6), want, kind)

    def test_on_the_steps_with_its_length(self):
        r = Rig(Arpeggio("bass", gate=0.5))
        press(r.p, 60, 64)
        got = r.run(4)
        self.assertEqual([at for _, at in got], [0, 1, 2, 3])
        offs = [(w - r.start) / STEP for _, _n, _s, w in r.e.of("off")]
        self.assertEqual(offs, [0.5, 1.5, 2.5, 3.5])
        self.assertTrue(all(s == 0 for _, _, _, s, _ in r.e.of("on")))      # the bass slot

    def test_a_note_value_changed_while_it_plays(self):
        r = Rig(Arpeggio("bass"))
        press(r.p, 60)
        r.run(8)
        r.p.set(rate="1/4")
        self.assertEqual([at for _, at in r.run(20)[8:]], [8, 12, 16])
        r.p.set(rate="1/16")
        self.assertEqual([at for _, at in r.run(23)[11:]], [20, 21, 22])

    def test_octaves_and_chord(self):
        r = Rig(Arpeggio(type="UP", octaves=2))
        press(r.p, 60, 67)
        self.assertEqual(r.notes(4), [60, 67, 72, 79])
        r = Rig(Arpeggio(type="CHORD"))
        press(r.p, 60, 64)
        self.assertEqual(r.run(2), [(60, 0), (64, 0), (60, 1), (64, 1)])

    def test_pattern_pauses_or_skips(self):
        r = Rig(Arpeggio(pattern=[True, False]))
        press(r.p, 60, 64, 67)
        self.assertEqual(r.run(6), [(60, 0), (67, 2), (64, 4)])        # a rest uses up its note
        r = Rig(Arpeggio(pattern=[True, False], skip=True))
        press(r.p, 60, 64, 67)
        self.assertEqual(r.run(6), [(60, 0), (64, 2), (67, 4)])        # a rest keeps it

    def test_letting_go_stops_it_and_hold_keeps_it(self):
        r = Rig(Arpeggio())
        press(r.p, 60)
        r.run(2)
        r.p.release(60)
        self.assertEqual(len(r.run(6)), 2)
        r = Rig(Arpeggio(hold=True))
        press(r.p, 60, 64)
        r.run(2)
        r.p.release(60)
        r.p.release(64)
        self.assertEqual(r.notes(4), [60, 64, 60, 64])                  # held after letting go
        press(r.p, 72)                                                  # a fresh hand replaces it
        self.assertEqual(r.notes(6)[4:], [72, 72])

    def test_key_trigger_restarts_the_run(self):
        r = Rig(Arpeggio(type="UP", trigger="KEY"))
        press(r.p, 60, 64, 67)
        r.run(2)                                                        # 60 64
        for n in (60, 64, 67):
            r.p.release(n)
        press(r.p, 60, 64, 67)
        self.assertEqual(r.notes(4)[2:], [60, 64])                      # from the bottom again

    def test_key_trigger_restarts_the_pattern_when_running_free(self):
        r = Rig(Arpeggio(trigger="KEY", pattern=[True, False, False, False]), play=False)
        for at in (0, 100000):
            r.e.frames = at
            before = len(r.e.of("on"))
            press(r.p, 60)
            r.s.advance(at + 256 + 3 * STEP)                            # three steps: the first sounds, not the rest
            self.assertEqual([w - at for *_, w in r.e.of("on")[before:]], [256])
            r.p.release(60)
            r.s.advance(at + 256 + 4 * STEP)

    def test_turning_hold_off_lets_go_of_what_it_held(self):
        r = Rig(Arpeggio(hold=True))
        press(r.p, 60, 64)
        r.p.release(60)
        r.p.set(hold=False)
        self.assertEqual(set(r.p.held), {64})                           # still under a finger
        r.p.release(64)
        self.assertEqual(r.notes(4), [])

    def test_runs_free_while_the_transport_is_stopped(self):
        r = Rig(Arpeggio(rate="1/8"), play=False)
        r.e.frames = 1000
        self.assertEqual(r.s.advance(50000), 0)
        self.assertEqual(r.e.of("on"), [])                              # nothing held: nothing at all
        press(r.p, 60, 62)
        r.s.advance(1000 + 256 + 3 * 12000)
        frames = [w for *_, w in r.e.of("on")]
        self.assertEqual(frames, [1256, 13256, 25256])                  # from the first key, eighths
        r.p.release(60)
        r.p.release(62)
        r.s.advance(10 ** 6)
        self.assertEqual(len(r.e.of("on")), 3)


class EndlessTests(unittest.TestCase):
    def recorded(self, **kw):
        p = Endless("bass", **kw)
        p.start_recording()
        for n in (60, 62, 64):
            p.press(n)
            p.release(n)
        p.rest()
        p.press(67)
        p.release(67)
        p.recording = False
        return p

    def test_records_intervals_and_plays_them_from_the_key(self):
        p = self.recorded()
        self.assertEqual(p.notes, [0, 2, 4, None, 7])
        r = Rig(p)
        press(p, 48)
        self.assertEqual(r.run(6), [(48, 0), (50, 1), (52, 2), (55, 4), (48, 5)])

    def test_directions_and_rotate(self):
        for kw, want in (({"direction": "BACKWARD"}, [7, None, 4, 2, 0, 7]),
                         ({"direction": "PINGPONG"}, [0, 2, 4, None, 7, None, 4, 2, 0]),
                         ({"rotate": 2}, [4, None, 7, 0, 2, 4])):
            p = self.recorded(**kw)
            r = Rig(p)
            press(p, 60)
            at = {step: n for n, step in r.run(len(want))}
            notes = [at.get(i) for i in range(len(want))]
            self.assertEqual([None if n is None else n - 60 for n in notes], want, kw)

    def test_trigger_pattern_and_manual(self):
        p = self.recorded(pattern=[True, True, False])
        r = Rig(p)
        press(p, 60)
        self.assertEqual(r.run(6), [(60, 0), (62, 1), (67, 4)])        # 2 and 5 off, 3 a recorded rest
        p = self.recorded(manual=True)
        r = Rig(p)
        r.e.frames = 5000
        for n in (60, 60, 60):
            p.press(n)
            p.release(n)
        self.assertEqual(r.notes(64), [60, 62, 64])                     # a step per key, no clock


class FingerTests(unittest.TestCase):
    def test_each_key_its_own_pattern(self):
        p = Finger("lead", length=4)
        p.set_pattern(60, [[0], [], [7], [0, 12]])
        r = Rig(p)
        press(p, 60)
        self.assertEqual(r.run(8), [(60, 0), (67, 2), (60, 3), (72, 3), (60, 4), (67, 6), (60, 7), (72, 7)])

    def test_mono_and_poly_and_the_default(self):
        p = Finger("lead", length=4, mode="POLY")
        p.set_pattern(60, [[0], [], [], []])
        r = Rig(p)
        press(p, 60, 50)                                               # 50 has none: once a beat
        self.assertEqual(sorted(r.run(4)), [(50, 0), (60, 0)])
        p = Finger("lead", length=4, mode="MONO")
        p.set_pattern(60, [[0], [0], [0], [0]])
        r = Rig(p)
        press(p, 60, 50)
        self.assertEqual(r.run(4), [(50, 0)])                          # only the last key pressed

    def test_drums_play_the_notes_written(self):
        p = Finger(length=4, drums=True)
        p.set_pattern(36, [[36], [42], [38, 42], [42]])
        r = Rig(p)
        press(p, 36)
        self.assertEqual(r.notes(4), [36, 42, 38, 42, 42][:5])


class HoldTests(unittest.TestCase):
    def rig(self, **kw):
        p = Hold("bass", breakpoint=60, **kw)
        e = FakeEngine()
        p.attach(e)
        return p, e

    def test_poly_builds_a_chord_that_outlasts_the_keys(self):
        p, e = self.rig()
        for n in (48, 52, 55):
            p.press(n)
            p.release(n)
        self.assertEqual([x[1] for x in e.of("on")], [48, 52, 55])
        self.assertEqual(e.of("off"), [])
        p.press(52)                                                    # again: let that one go
        self.assertEqual([x[1] for x in e.of("off")], [52])
        p.press(72)                                                    # above the break point: not its business
        self.assertEqual(len(e.of("on")), 3)
        p.clear()
        self.assertEqual(sorted(x[1] for x in e.of("off")), [48, 52, 55])

    def test_mono_replaces_and_transpose_moves(self):
        p, e = self.rig(mode="MONO")
        p.press(48)
        p.press(50)
        self.assertEqual([x[1] for x in e.of("off")], [48])
        p.set_transpose(7)
        self.assertEqual([x[1] for x in e.of("off")], [48, 50])
        self.assertEqual([x[1] for x in e.of("on")], [48, 50, 57])


class SketchTests(unittest.TestCase):
    def test_snapping(self):
        p = Sketch(divider=True, grid=True, scale="MAJOR")
        self.assertEqual(p.draw(0.3, 61, 0.2)[:3], [0.25, 0.25, 60])   # to the sixteenth, C# to C
        self.assertEqual(p.draw(1.1, 66)[2], 65)
        p.divider = p.grid = False
        self.assertEqual(p.draw(1.1, 66, 0.3)[:3], [1.1, 0.3, 66])

    def test_loops_with_the_transport_and_a_key_moves_it(self):
        p = Sketch("lead", bars=1)
        p.draw(0.0, 60, 1.0)
        p.draw(2.0, 67, 0.5)
        r = Rig(p)
        self.assertEqual(r.run(32), [(60, 0), (67, 8), (60, 16), (67, 24)])
        press(p, 62)
        self.assertEqual(r.run(48)[4:], [(62, 32), (69, 40)])
        offs = [(w - r.start) / STEP for _, n, _s, w in r.e.of("off") if n == 67]
        self.assertEqual(offs[0], 10)                                  # half a beat long

    def test_move_and_erase(self):
        p = Sketch(bars=1)
        p.draw(0.0, 60)
        p.draw(1.0, 64)
        p.move(beats=3.5, semitones=2)
        self.assertEqual([(d[0], d[2]) for d in p.drawn], [(0.5, 66), (3.5, 62)])
        self.assertEqual(p.erase(3.5), 1)
        self.assertEqual(len(p.drawn), 1)

    def test_changing_its_length_while_it_plays(self):
        for bars, to, want in ((1, 2, [(60, 64), (60, 96)]), (2, 1, [(60, 64), (60, 80), (60, 96)])):
            p = Sketch("lead", bars=bars)
            p.draw(0.0, 60, 0.5)
            r = Rig(p)
            before = len(r.run(64))
            p.set(bars=to)
            self.assertEqual(r.run(112)[before:], want)

    def test_silent_without_the_transport(self):
        p = Sketch()
        p.draw(0.0, 60)
        r = Rig(p, play=False)
        press(p, 60)
        r.s.advance(10 ** 6)
        self.assertEqual(r.e.of("on"), [])


class TombolaTests(unittest.TestCase):
    def test_balls_stay_inside_and_hit_the_walls(self):
        p = Tombola("bass", shape=5, rotation=0.5, heaviness=0.6, bounciness=0.9, seed=3)
        r = Rig(p)
        press(p, 60, 64, 67)
        self.assertEqual(len(p.balls), 3)
        self.assertEqual(p.held, {})                                   # the balls keep the notes
        for _ in range(16 * 8):                                       # eight bars, a step at a time
            r.s.advance(r.start + (_ + 1) * STEP)
            self.assertTrue(all(math.hypot(b[0], b[1]) < 1.0 for b in p.balls))
        hits = r.e.of("on")
        self.assertGreater(len(hits), 20)
        self.assertEqual({n for _, n, *_ in hits}, {60, 64, 67})
        self.assertTrue(all(0.0 < v <= 1.0 for _, _, v, *_ in hits))

    def test_balls_are_heard_when_the_transport_starts_after_running_free(self):
        p = Tombola(rotation=0.5, bounciness=1.0, seed=3)
        r = Rig(p, play=False)
        press(p, 60)
        r.s.advance(256 + 400 * STEP)                                  # a hundred beats
        before = len(r.e.of("on"))
        self.assertGreater(before, 10)
        r.e.frames = 256 + 400 * STEP
        r.s.play()
        r.s.advance(r.t.frame_at(0.0) + 32 * STEP)
        self.assertGreater(len(r.e.of("on")), before)

    def test_no_bounce_dies_out_and_clear_stops_it(self):
        p = Tombola(bounciness=0.0, rotation=0.0, heaviness=1.0, seed=1)
        r = Rig(p)
        press(p, 60)
        r.run(64)
        early = len(r.e.of("on"))
        r.run(256)
        self.assertLessEqual(len(r.e.of("on")) - early, 2)            # it lies still at the bottom
        p.clear()
        self.assertFalse(p.running())

    def test_manual_turns_only_when_told(self):
        p = Tombola(manual=True)
        Rig(p)
        p.tick()
        self.assertEqual(p.angle, 0.0)
        p.turn(90)
        self.assertAlmostEqual(p.angle, math.pi / 2)
        p.manual = False
        p.tick()
        self.assertGreater(p.angle, math.pi / 2)

    def test_same_seed_same_music(self):
        runs = []
        for _ in range(2):
            p = Tombola(seed=7)
            r = Rig(p)
            press(p, 60, 72)
            runs.append(r.run(64))
        self.assertEqual(runs[0], runs[1])


class SavingTests(unittest.TestCase):
    def test_every_player_round_trips(self):
        players = [Arpeggio("bass", type="DOWN", pattern=[True, False, True], skip=True, octaves=2),
                   Endless("bass", notes=[0, None, 5], direction="PINGPONG", rotate=1),
                   Finger("lead", length=8, mode="MONO"), Hold("bass", breakpoint=55, transpose=-12),
                   Sketch("lead", bars=2, grid=True), Tombola("bass", shape=7, rotation=-0.3)]
        players[2].set_pattern(60, [[0], [7]])
        players[4].draw(1.0, 64)
        for p in players:
            d = p.to_dict()
            q = make(d["kind"], slot=d["slot"])
            q.load_dict(d)
            self.assertEqual(q.to_dict(), d, d["kind"])


class MusicTests(unittest.TestCase):
    def setUp(self):
        from pocketry.audio import Audio, Music
        from pocketry.core.app import App
        self._tmp = tempfile.TemporaryDirectory()
        self.app = App("Test", Path(self._tmp.name) / "app")
        self.audio = Audio(self.app, backend="null")
        self.audio.load_plugin("pk_osc")
        self.audio.add("osc")
        self.music = Music(self.app)
        self.music.add_track("lead", "osc")

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def test_keys_go_to_the_player_and_come_back(self):
        sent = []
        real = self.audio.engine.note_on
        self.audio.engine.note_on = lambda *a, **k: sent.append(a) or real(*a, **k)
        arp = Arpeggio()
        self.music.use_player(arp)
        self.assertEqual(arp.slot, "osc")                              # the armed track's
        self.audio.note_on(60)
        self.assertEqual(sent, [])                                     # not played straight away
        self.assertEqual(list(arp.held), [60])
        self.audio.note_off(60)
        self.assertEqual(arp.held, {})
        self.music.use_player(None)
        self.audio.note_on(62)
        self.assertEqual(sent[-1][0], 62)

    def test_hold_lets_high_keys_through(self):
        sent = []
        real = self.audio.engine.note_on
        self.audio.engine.note_on = lambda *a, **k: sent.append(a[0]) or real(*a, **k)
        self.music.use_player(Hold(breakpoint=60))
        self.audio.note_on(48)
        self.audio.note_off(48)
        self.audio.note_on(72)
        self.assertEqual(sent, [48, 72])

    def test_a_project_keeps_its_player(self):
        arp = Arpeggio(type="UPDOWN", rate="1/8")
        self.music.use_player(arp)
        saved = self.music.sequencer.to_dict()
        self.music.use_player(None)
        self.music._load(saved)
        self.assertIsInstance(self.music.player, Arpeggio)
        self.assertEqual((self.music.player.type, self.music.player.rate), ("UPDOWN", "1/8"))

    def test_a_project_without_a_player_ends_the_last_ones(self):
        saved = self.music.sequencer.to_dict()
        self.music.use_player(Arpeggio())
        self.music._load(saved)
        self.assertIsNone(self.music.player)
        self.assertIsNone(self.audio.key_filter)                       # the keys play again


class TempoTests(MusicTests):
    def test_tap_tempo(self):
        m = self.music
        self.assertIsNone(m.tap(10.0))
        self.assertAlmostEqual(m.tap(10.5), 120.0)
        self.assertAlmostEqual(m.tap(11.0), 120.0)
        self.assertAlmostEqual(m.tap(11.4), 3 * 60 / 1.4, places=3)        # the average of the gaps
        self.assertAlmostEqual(m.transport.bpm, 3 * 60 / 1.4, places=3)
        self.assertIsNone(m.tap(20.0))                                      # a long pause starts again
        self.assertAlmostEqual(m.tap(20.75), 80.0)

    def test_metronome_clicks_on_the_beats(self):
        import array
        import ctypes as C
        m, e = self.music, self.audio.engine
        m.metronome(True, level=0.8)
        m.sequencer.play()
        start = m.transport.frame_at(0.0)
        m.sequencer.advance(start + 2 * SR - 100)                          # beats 0-3, not the 4th
        n = start + 2 * SR
        buf = (C.c_float * (2 * n))()
        e.render_f32(buf, n)
        x = array.array("f", bytes(buf))[0::2]
        onsets = [i for i in range(1, n) if abs(x[i]) > 0.02 and max(abs(v) for v in x[max(0, i - 2000):i]) < 0.02]
        self.assertEqual([round((i - start) / 24000, 2) for i in onsets], [0.0, 1.0, 2.0, 3.0])
        loud = [max(abs(v) for v in x[i:i + 2000]) for i in onsets]
        self.assertGreater(loud[0], 1.2 * loud[1])                          # the bar's first beat
        m.metronome(False)
        self.assertIsNone(m.sequencer.click_slot)
        self.audio.engine.note_on(60, slot=e.slot("metronome").index)      # a key, not on its channel
        buf = (C.c_float * 9600)()
        e.render_f32(buf, 4800)
        self.assertLess(max(abs(v) for v in array.array("f", bytes(buf))), 1e-6)   # not the click's


if __name__ == "__main__":
    unittest.main()
