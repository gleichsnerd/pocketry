"""Sequencing: timed control changes in the engine, the transport, the
step sequencer's scheduling (to the exact frame), recording, projects, and
the SEQ and TEMPO pages.  python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio.host.native import SLOT_ALL, Engine  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Column  # noqa: E402
from pocketry.audio import Music, Sequencer, StepGrid, Transport, TransportBar, render_wav  # noqa: E402
from pocketry.audio import ParamPages  # noqa: E402
from test_screens import AppCase  # noqa: E402

SR = 48000


def import_example(name):
    sys.path.insert(0, str(HERE.parent / "examples" / name))
    try:
        import main as module
    finally:
        sys.path.pop(0)
        sys.modules.pop("main", None)
    return module


def render(engine, frames):
    buf = (C.c_float * (frames * 2))()
    engine.render_f32(buf, frames)
    return array.array("f", bytes(buf))


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / max(1, len(xs)))


class FakeEngine:
    """Records what the sequencer asks for, in order, with exact frames."""

    def __init__(self):
        self.sample_rate = SR
        self.frames = 0
        self.log = []
        self._slots = {"bass": 0, "lead": 1}

    def slot(self, key):
        return SimpleNamespace(index=self._slots[key])

    def note_on(self, note, velocity=1.0, slot=SLOT_ALL, when=0, **_):
        self.log.append(("on", note, round(velocity, 3), slot, when))
        return True

    def note_off(self, note, slot=SLOT_ALL, when=0, **_):
        self.log.append(("off", note, slot, when))
        return True

    def set_param_at(self, slot, param, value, when, glide=False):
        self.log.append(("lock", slot, param, round(value, 3), when))
        return True

    def set_param(self, slot, param, value):
        self.log.append(("set", slot, param, round(value, 3)))
        return True

    def clear_events(self, slot=SLOT_ALL):
        self.log.append(("clear", slot))
        return True

    def all_notes_off(self, slot=SLOT_ALL):
        self.log.append(("alloff", slot))
        return True

    def of(self, kind):
        return [e for e in self.log if e[0] == kind]


def fake_params():
    p = SimpleNamespace(slot=SimpleNamespace(index=0), spec=SimpleNamespace(index=3), value=0.25)
    return {"bass.amount": p}


# ---------------------------------------------------------------------------
# the engine
# ---------------------------------------------------------------------------
class TimedChangeTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.e.load_plugin(_lib)
        self.store = ParamStore(self.e)
        for m in ("osc", "filter"):
            self.store.register_slot(self.e.add(m))
        self.store.set("osc.drone", 1)
        self.store.set("osc.level", 0.0)
        render(self.e, SR // 2)

    def tearDown(self):
        self.e.close()

    def test_a_change_lands_on_its_frame_and_leaves_the_set_value_alone(self):
        at = self.e.frames + 10000
        self.assertTrue(self.e.set_param_at(0, 3, 1.0, at))     # osc.level
        left = render(self.e, 20000)[0::2]
        first = next(i for i, x in enumerate(left) if abs(x) > 1e-3)
        self.assertLess(abs(first - 10000), 64)
        self.assertGreater(rms(left[10100:10500]), 0.1)          # a jump, not a glide
        self.assertEqual(self.e.get_param(0, 3), 0.0)            # still what was set
        self.assertEqual(self.store["osc.level"].value, 0.0)

    def test_glide_eases_in(self):
        at = self.e.frames + 4800
        self.e.set_param_at(0, 3, 1.0, at, glide=True)
        left = render(self.e, 9600)[0::2]
        self.assertLess(rms(left[4860:4960]), 0.05)               # still rising
        self.assertGreater(rms(left[8000:9600]), 0.15)

    def test_changes_are_clamped_and_checked(self):
        self.assertTrue(self.e.set_param_at(1, 0, 1e9, self.e.frames))
        render(self.e, 256)
        self.assertEqual(self.e.param_live(1, 0), 16000.0)
        self.assertFalse(self.e.set_param_at(5, 0, 1.0, 0))
        self.assertFalse(self.e.set_param_at(0, 99, 1.0, 0))

    def test_lfo_fields_can_change_on_a_frame(self):
        self.e.set_lfo(0, 3, 1)  # target slot 1 (filter), param 0 (cutoff), depth 0 for now
        self.e.set_lfo(0, 4, 0)
        self.e.set_lfo(0, 1, 7.0)
        at = self.e.frames + 4800
        self.e.set_param_at(-10, 2, 0.5, at)                     # LFO 1's depth, later
        before = {round(v) for v in self.watch(64, 4800 // 64 - 1)}
        self.assertEqual(before, {6000})
        self.assertGreater(len({round(v) for v in self.watch(64, 100)}), 20)

    def watch(self, step, count):
        out = []
        for _ in range(count):
            render(self.e, step)
            out.append(self.e.param_live(1, 0))
        return out

    def test_clear_forgets_what_has_not_happened(self):
        self.store.set("osc.level", 1.0)
        self.store.set("osc.drone", 0)
        render(self.e, SR // 2)
        at = self.e.frames + 4800
        self.e.note_on(69, when=at, slot=0)
        self.e.set_param_at(1, 0, 16000.0, at)
        self.e.clear_events(0)                                    # only the osc's
        self.e.note_on(72, when=at + 9600, slot=0)                # sent after the clear: kept
        left = render(self.e, 9600)[0::2]
        self.assertLess(rms(left), 1e-6)                          # the note never came
        self.assertEqual(self.e.param_live(1, 0), 16000.0)        # the filter's change did
        self.assertGreater(rms(render(self.e, 9600)[0::2]), 0.05)  # and so did the later note
        self.e.note_on(60, when=self.e.frames + 4800)             # to every module
        self.e.clear_events(SLOT_ALL)
        render(self.e, SR)
        self.e.all_notes_off()
        render(self.e, SR)
        self.assertLess(rms(render(self.e, 4800)), 1e-6)


# ---------------------------------------------------------------------------
# the transport
# ---------------------------------------------------------------------------
class TransportTests(unittest.TestCase):
    def test_beats_and_frames(self):
        e = FakeEngine()
        t = Transport(e, 120.0)
        start = t.start(at_frame=1000)
        self.assertEqual(start, 1000)
        self.assertEqual(t.frame_at(1.0), 1000 + 24000)
        self.assertAlmostEqual(t.beat_at(1000 + 36000), 1.5)

    def test_tempo_change_keeps_the_beat_continuous(self):
        e = FakeEngine()
        t = Transport(e, 120.0)
        t.start(at_frame=0)
        t.set_bpm(60.0, at_frame=48000)                           # at beat 2
        self.assertAlmostEqual(t.beat_at(48000), 2.0)
        self.assertEqual(t.frame_at(3.0), 48000 + 48000)          # beats are twice as long now

    def test_position_accounts_for_latency_and_stops(self):
        e = FakeEngine()
        t = Transport(e, 120.0, latency=2400)
        t.start(at_frame=0)
        e.frames = 26400
        self.assertAlmostEqual(t.position(), 1.0)
        t.stop()
        e.frames = 99999
        self.assertAlmostEqual(t.position(), 1.0)


# ---------------------------------------------------------------------------
# the sequencer's schedule, exactly
# ---------------------------------------------------------------------------
class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.e = FakeEngine()
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)   # start at frame 0
        self.bass = self.seq.add_track("bass", slot="bass")

    def ons(self):
        return [(n, when) for _, n, _v, _s, when in self.e.of("on")]

    def test_sixteenths_at_120_land_on_exact_frames(self):
        for i in range(16):
            self.bass.set(i, 36 + i, gate=0.5)
        self.seq.play()
        self.seq.advance(4 * 24000)                               # one bar
        self.assertEqual(self.ons(), [(36 + i, i * 6000) for i in range(16)])
        self.assertEqual([w for *_, w in self.e.of("off")], [i * 6000 + 3000 for i in range(16)])
        self.assertTrue(all(slot == 0 for *_, slot, _w in self.e.of("on")))

    def test_patterns_loop_at_their_length(self):
        self.bass.length = 3
        self.bass.set(0, 40)
        self.seq.play()
        self.seq.advance(48000)
        self.assertEqual(self.ons(), [(40, 0), (40, 18000), (40, 36000)])

    def test_swing_delays_every_second_step(self):
        for i in range(4):
            self.bass.set(i, 50, gate=1.0)
        self.seq.swing = 75.0
        self.seq.play()
        self.seq.advance(24000)
        self.assertEqual([w for _, w in self.ons()], [0, 9000, 12000, 21000])
        self.seq.end_notes()                                      # (the last is kept back until it's due)
        self.assertEqual([w for *_, w in self.e.of("off")], [9000, 12000, 21000, 24000])  # long, short, ...

    def test_scheduling_a_little_at_a_time_matches_all_at_once(self):
        for i in (0, 3, 5, 6, 11):
            self.bass.set(i, 60)
        self.seq.play()
        for until in range(1, 96000, 1777):
            self.seq.advance(until)
        piecemeal = list(self.e.log)
        self.e.log.clear()
        self.seq.play()
        self.seq.advance(95999 + 1)
        self.assertEqual(piecemeal, self.e.log)

    def test_chords_chance_and_mute(self):
        self.bass.set(0, [48, 52, 55])
        self.bass.set(1, 60, chance=0.0)
        self.bass.set(2, 62, chance=0.5)
        self.seq.play()
        self.seq.advance(24000 * 4 * 50)                          # 50 bars
        heard = [n for n, _ in self.ons()]
        self.assertEqual(heard.count(48), 50)
        self.assertEqual(heard.count(60), 0)
        self.assertTrue(15 < heard.count(62) < 35)
        self.e.log.clear()
        self.bass.mute = True
        self.seq.advance(24000 * 4 * 52)
        self.assertEqual(self.ons(), [])

    def test_locks_apply_for_their_step_and_are_put_back(self):
        self.bass.set(1, 40, locks={"bass.amount": 0.9})
        self.bass.set(2, 40, locks={"bass.amount": 0.6})
        self.seq.play()
        self.seq.advance(24000)
        locks = self.e.of("lock")
        self.assertEqual(locks, [("lock", 0, 3, 0.9, 6000), ("lock", 0, 3, 0.25, 12000),
                                 ("lock", 0, 3, 0.6, 12000), ("lock", 0, 3, 0.25, 18000)])
        # at 12000 the put-back is queued before the next lock, so the next lock wins

    def test_stop_cancels_silences_and_puts_locks_back(self):
        self.bass.set(0, 40, locks={"bass.amount": 0.9})
        self.seq.play()
        self.seq.advance(3000)
        self.e.log.clear()
        self.seq.stop()
        self.assertEqual(self.e.log, [("clear", 0), ("alloff", 0), ("set", 0, 3, 0.25)])
        self.assertFalse(self.seq.playing)
        self.assertEqual(self.seq.advance(10 ** 9), 0)

    def test_tempo_change_applies_after_what_is_scheduled(self):
        for i in range(16):
            self.bass.set(i, 60)
        self.seq.play()
        self.seq.advance(12000)                                   # steps 0 and 1 scheduled
        self.e.frames = 6000
        self.seq.set_bpm(60.0)                                    # from frame 12000 on
        self.seq.advance(48000)
        whens = [w for _, w in self.ons()]
        self.assertEqual(whens[:3], [0, 6000, 12000])
        self.assertEqual(whens[3], 12000 + 12000)                 # sixteenths now take 12000 frames
        self.assertEqual(whens, sorted(whens))

    def test_two_tracks_with_their_own_rates_and_slots(self):
        lead = self.seq.add_track("lead", slot="lead", rate=0.5, length=2)
        self.bass.length = 1
        self.bass.set(0, 36)
        lead.set(0, 72)
        lead.set(1, 74)
        self.seq.play()
        self.seq.advance(24000)
        got = sorted((when, n, slot) for _, n, _v, slot, when in self.e.of("on"))
        self.assertEqual(got, [(0, 36, 0), (0, 72, 1), (6000, 36, 0), (12000, 36, 0), (12000, 74, 1),
                               (18000, 36, 0)])

    def test_recording_notes_into_the_nearest_step_without_doubling(self):
        self.seq.play()
        self.seq.advance(2000)
        self.e.frames = 5 * 6000 - 1000                           # played a little early for step 5
        self.assertEqual(self.seq.record_note(self.bass, 64, 0.9), 5)
        self.assertEqual(self.seq.record_note(self.bass, 67, 0.9), 5)   # a chord, same pass
        self.assertEqual(self.bass.steps[5].notes, [64, 67])
        self.seq.advance(130000)
        times = [w for n, w in self.ons() if n == 64]
        self.assertEqual(times, [(16 + 5) * 6000])               # not this pass (already heard), the next
        self.e.frames = 8 * 6000 + 100
        self.seq.record_lock(self.bass, "bass.amount", 0.7)
        self.assertEqual(self.bass.steps[8].locks, {"bass.amount": 0.7})

    def test_a_chord_played_on_the_beat_is_recorded_whole(self):
        self.seq.play()
        self.e.frames = 5 * 6000 + 200
        self.seq.advance(self.e.frames + 5760)                    # the step's already on its way
        for note in (64, 67, 71):
            self.assertEqual(self.seq.record_note(self.bass, note, 0.9), 5)
        self.assertEqual(self.bass.steps[5].notes, [64, 67, 71])
        self.e.frames = 21 * 6000 + 200                           # the next time round: a new one replaces it
        self.seq.advance(self.e.frames + 5760)
        self.seq.record_note(self.bass, 60, 0.9)
        self.assertEqual(self.bass.steps[5].notes, [60])

    def test_every_counts_rounds_the_way_the_track_walks(self):
        self.bass.length, self.bass.direction = 4, "REVERSE"
        for i in range(4):
            self.bass.set(i, 40 + i)
            self.bass.set_component(i, "every", 2)
        self.seq.play()
        self.seq.advance(16 * 6000)
        self.assertEqual([(n, w // 6000) for n, w in self.ons()],
                         [(43, 0), (42, 1), (41, 2), (40, 3), (43, 8), (42, 9), (41, 10), (40, 11)])

    def test_a_tracks_rate_changed_while_it_plays(self):
        for i in range(16):
            self.bass.set(i, 40 + i)
        self.seq.play()
        self.seq.advance(8 * 6000)
        for rate, frames in ((0.5, 12000), (0.125, 3000)):
            before = self.ons()
            at = self.seq.transport.frame_at(self.bass._next * self.bass.rate)
            self.bass.rate = rate
            self.seq.advance(at + 4 * frames)
            new = self.ons()[len(before):]
            self.assertEqual([w for _n, w in new], [at + k * frames for k in range(4)])
            self.assertEqual([n for n, _w in new], [40 + (before[-1][0] - 39 + k) % 16 for k in range(4)])

    def test_a_part_with_a_pattern_the_track_lacks(self):
        self.bass.set(0, 40)
        saved = self.seq.to_dict()
        saved["song"] = [{"patterns": {"bass": 99}, "repeats": 1}, {"patterns": {"bass": -3}}]
        saved["song_mode"] = True
        self.seq.load_dict(saved)
        self.seq.play()
        self.seq.advance(48000)
        self.assertEqual([e.patterns["bass"] for e in self.seq.song], [7, 0])

    def test_saved_and_loaded(self):
        self.bass.set(3, [40, 47], velocity=0.5, gate=0.75, chance=0.5, locks={"bass.amount": 0.1})
        self.bass.length, self.seq.swing = 12, 62.0
        self.seq.transport.bpm = 97.0
        saved = self.seq.to_dict()
        other = Sequencer(FakeEngine(), fake_params())
        o_bass = other.add_track("bass", slot="bass")
        self.assertEqual(other.load_dict(dict(saved, tracks=saved["tracks"] + [{"name": "drums"}])), ["drums"])
        self.assertEqual(o_bass.steps[3], self.bass.steps[3])
        self.assertEqual((o_bass.length, other.swing, other.transport.bpm), (12, 62.0, 97.0))


# ---------------------------------------------------------------------------
# end to end: sound
# ---------------------------------------------------------------------------
class SoundTests(unittest.TestCase):
    def test_steps_sound_on_time_and_locks_are_heard(self):
        e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        store = ParamStore(e)
        for m in ("osc", "filter"):
            store.register_slot(e.add(m))
        for pid, v in {"osc.env_attack": 0.5, "osc.env_release": 5.0, "osc.shape": 1.0, "filter.cutoff": 300.0}.items():
            store.set(pid, v)
        render(e, SR // 4)
        seq = Sequencer(e, store)
        track = seq.add_track("t", slot="osc", rate=0.5)          # eighths: 12000 frames at 120
        for i in range(4):
            track.set(i, 57, gate=0.25, locks={"filter.cutoff": 8000.0} if i == 2 else None)
        seq.play()
        start = seq.transport.frame_at(0)
        out = []
        while e.frames < start + 4 * 12000:
            seq.advance(e.frames + 256)
            out.extend(render(e, 256)[0::2])
        first = e.frames - len(out)
        onsets, quiet = [], 10 ** 9
        for i, x in enumerate(out):                               # first sound after a silence
            if abs(x) < 1e-4:
                quiet += 1
            else:
                if quiet > 2000:
                    onsets.append(i + first)
                quiet = 0
        self.assertEqual(len(onsets), 4)
        for k, t in enumerate(onsets):                 # the nearest 64-frame boundary, plus the filter's rise
            self.assertLessEqual(abs(t - (start + k * 12000)), 48)
        level = [rms(out[t - first + 300:t - first + 2500]) for t in onsets]
        self.assertGreater(level[2], 1.5 * level[1])               # the locked step is brighter
        self.assertAlmostEqual(level[3], level[1], delta=level[1] * 0.1)   # and then it is put back
        self.assertEqual(store["filter.cutoff"].value, 300.0)
        e.close()

    def test_render_wav_plays_a_sequence(self):
        import tempfile
        import wave
        e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        store = ParamStore(e)
        store.register_slot(e.add("osc"))
        seq = Sequencer(e, store)
        seq.add_track("t").set(0, 60)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.wav"
            render_wav(e, seq, path, 2.0)
            with wave.open(str(path)) as w:
                self.assertEqual(w.getnframes(), 2 * SR)
                data = array.array("h", w.readframes(w.getnframes()))
        self.assertGreater(max(abs(x) for x in data), 3000)
        e.close()


# ---------------------------------------------------------------------------
# the service and its pages
# ---------------------------------------------------------------------------
class MusicScreenTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.music = Music(self.app)
        self.track = self.music.add_track("synth", slot="osc", note=60)

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def send(self, button, kind="press", held=()):
        self.app.top.dispatch(InputEvent(button, kind), lambda b: b in held)
        return self.draw()

    def play_for(self, frames):
        engine = self.audio.engine
        end = engine.frames + frames
        while engine.frames < end:
            self.music.sequencer.advance(engine.frames + 512)
            render(engine, 512)

    def test_arming_routes_the_keys(self):
        self.assertIs(self.music.armed, self.track)
        self.assertEqual(self.audio.note_slot, "osc")
        other = self.music.add_track("other", slot="grain")
        self.music.next_track()
        self.assertIs(self.music.armed, other)
        self.assertEqual(self.audio.note_slot, "grain")

    def steps_page(self):
        return ("STEPS", Column(TransportBar(), StepGrid(self.track), flex=1), "")

    def test_editing_steps_with_buttons(self):
        self.app.push(ParamPages([self.steps_page()]))
        self.draw()
        self.assertEqual(self.app.top.focused().element.props["focus_id"], "step:synth:0")
        self.send("A")
        self.send("A", "release")
        self.assertEqual((self.track.steps[0].on, self.track.steps[0].notes), (True, [60]))
        self.send("A")                                             # hold A: adjust, then let go
        self.send("UP", held=("A",))
        self.send("UP", held=("A", "Y"))                           # an octave with Y
        self.send("LEFT", held=("A",))
        self.send("A", "release", held=())
        self.assertEqual(self.track.steps[0].notes, [73])
        self.assertTrue(self.track.steps[0].on)                    # adjusting did not switch it off
        self.assertEqual(self.track.steps[0].gate, 0.375)
        self.assertEqual(self.track.note, 73)                      # new steps start from here
        self.send("RIGHT")
        self.send("A")
        self.send("A", "release")
        self.assertEqual(self.track.steps[1].notes, [73])
        self.send("X")
        self.assertFalse(self.track.steps[1].on)

    def test_playhead_repaints_only_the_steps_it_moves_between(self):
        for i in range(16):
            self.track.set(i, 60 + i % 5, gate=0.3)
        self.app.push(ParamPages([self.steps_page()]))
        self.draw()
        self.music.play()
        full = self.app.canvas.get_width() * self.app.canvas.get_height()
        areas = []
        for _ in range(12):
            self.play_for(6000)                                    # one sixteenth at 120
            rects = self.draw()
            areas.append(sum(r.width * r.height for r in rects))
        self.assertTrue(all(areas))
        self.assertLess(max(areas), full * 0.25)                   # two cells and the position, not the page

    def test_pocketbox_seq_page_buttons(self):
        pb = import_example("pocketbox")
        other = self.music.add_track("other", slot="grain")
        self.app.push(ParamPages([pb.sequencer_page()]))
        self.draw()
        self.send("SELECT")
        self.assertTrue(self.music.recording)
        self.send("START")
        self.assertTrue(self.music.playing)
        self.send("START")
        self.assertFalse(self.music.playing)
        self.send("R2")
        self.assertIs(self.music.armed, other)
        self.send("L2")
        self.assertIs(self.music.armed, self.track)

    def test_pocketbox_tempo_page_knobs(self):
        pb = import_example("pocketbox")
        self.app.push(ParamPages([pb.tempo_page()]))
        self.draw()
        self.send("A")
        self.send("RIGHT", held=("A",))
        self.send("UP", held=("A",))
        self.assertEqual(self.music.transport.bpm, 126.0)
        self.app.top.focus("tempo:swing")
        self.send("UP", held=("A",))
        self.assertEqual(self.music.sequencer.swing, 55.0)
        self.app.top.focus("tempo:rate")
        self.send("LEFT", held=("A",))
        self.assertEqual(self.track.rate, 0.5)
        self.app.top.focus("tempo:length")
        self.send("DOWN", held=("A",))
        self.assertEqual(self.track.length, 12)

    def test_recording_notes_and_knob_moves(self):
        self.music.recording = True
        self.music.play()
        self.play_for(6000 * 3)
        self.audio.note_on(64, 0.9)
        self.audio.note_off(64)
        recorded = [i for i, s in enumerate(self.track.steps) if s.on]
        self.assertEqual(len(recorded), 1)
        self.assertEqual(self.track.steps[recorded[0]].notes, [64])
        self.audio.params.set("osc.shape", 0.9)
        locked = [i for i, s in enumerate(self.track.steps) if s.locks]
        self.assertEqual([self.track.steps[i].locks for i in locked], [{"osc.shape": 0.9}])
        self.music.recording = False
        self.audio.params.set("osc.shape", 0.1)
        self.assertEqual(sum(1 for s in self.track.steps if s.locks), 1)

    def test_sequence_is_saved_in_projects(self):
        self.track.set(2, [50, 57], locks={"osc.shape": 0.4})
        self.music.set_bpm(88.0)
        path = self.app.save("groove")
        self.track.clear()
        self.music.set_bpm(120.0)
        self.app.load(path)
        self.assertEqual(self.track.steps[2].notes, [50, 57])
        self.assertEqual(self.track.steps[2].locks, {"osc.shape": 0.4})
        self.assertEqual(self.music.transport.bpm, 88.0)

    def test_menu_offers_play_and_clear(self):
        labels = [label for label, _fn in self.music._menu_items()]
        self.assertIn("Play", labels)
        self.assertIn("Clear track: synth", labels)


class DemoTests(unittest.TestCase):
    def test_pocketbox_renders_its_pattern(self):
        import tempfile
        import wave
        pocketbox = import_example("pocketbox")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "demo.wav"
            pocketbox.render_demo(path, seconds=4.0)
            with wave.open(str(path)) as w:
                frames = array.array("h", w.readframes(w.getnframes()))
        peak = max(abs(x) for x in frames)
        self.assertGreater(peak, 3000)
        self.assertLess(peak, 32000)


if __name__ == "__main__":
    unittest.main()
