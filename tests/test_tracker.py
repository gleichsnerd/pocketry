"""The tracker: the new step components against the exact schedule (ARP
cycling a chord or a note and its octave across the step, VIBRATO and SWEEP
as per-note bends while each note sounds), grooves (steps long and short in
turn, swing left to the other tracks, kept with the track, undone), the
vibrato heard on a real engine; and TrackerView by buttons — writing a note,
moving it, its volume, an effect chosen and changed, clearing, moving
between tracks — every frame checked against a full redraw.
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

from pocketry.audio import GROOVES, Music, Sequencer, Transport  # noqa: E402
from pocketry.audio.ui.tracker import TrackerView, effect_text, note_text  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_screens import AppCase  # noqa: E402

STEP = 6000   # a sixteenth at 120


class Bending(FakeEngine):
    def note_bend(self, note, semis, slot=-1, when=0, **_):
        self.log.append(("nbend", note, round(semis, 3), slot, when))
        return True


class Schedule(unittest.TestCase):
    def setUp(self):
        self.e = Bending()
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.t = self.seq.add_track("lead", slot="lead", length=4)

    def run_bar(self):
        self.seq.play()
        self.seq.advance(4 * STEP)
        return [(n, w) for _, n, _v, _s, w in self.e.of("on")]

    def test_arp(self):
        self.t.set(0, [64, 60, 67], gate=1.0)
        self.t.set_component(0, "arp", 6)
        self.t.set(2, 50, gate=1.0)
        self.t.set_component(2, "arp", 4)
        on = self.run_bar()
        self.assertEqual(on[:6], [(60, 0), (64, 1000), (67, 2000), (60, 3000), (64, 4000), (67, 5000)])
        self.assertEqual(on[6:], [(50, 12000), (62, 13500), (50, 15000), (62, 16500)])   # a note and its octave
        offs = sorted(w for _, n, _s, w in self.e.of("off"))
        self.assertTrue(all(b - a == 999 for (_, a), b in zip(on[:6], offs[:6])))     # one at a time

    def test_vibrato_and_sweep(self):
        self.t.set(0, [60, 67], gate=1.0)
        self.t.set_component(0, "vibrato", 0.5)
        self.t.set(1, 72, gate=1.0)
        self.t.set_component(1, "sweep", 12)
        self.run_bar()
        bends = self.e.of("nbend")
        vib = [b for b in bends if b[1] in (60, 67)]
        self.assertEqual({b[1] for b in vib}, {60, 67})                        # each note its own
        self.assertTrue(all(abs(b[2]) <= 0.5 for b in vib))
        self.assertGreater(max(b[2] for b in vib), 0.1)
        self.assertTrue(all(0 <= b[4] <= STEP for b in vib))                   # while it sounds
        sweep = [b for b in bends if b[1] == 72]
        self.assertEqual((sweep[0][2], sweep[-1][2]), (0.0, 12.0))
        self.assertEqual([b[4] for b in sweep][0], STEP)
        self.assertLessEqual(len(sweep), 25)

    def test_fill_held(self):
        self.t.set(0, 60)
        self.t.set(1, 62)
        self.t.set_component(1, "fill", 4)                                    # only every fourth time ...
        self.t.set(2, 64)
        self.t.set_component(2, "nofill", 1)
        self.seq.play()
        self.seq.advance(4 * STEP)
        self.assertEqual([n for n, _w in [(e[1], e[4]) for e in self.e.of("on")]], [60, 64])
        self.seq.filling = True                                               # ... or while FILL is held
        self.seq.advance(8 * STEP)
        self.assertEqual([e[1] for e in self.e.of("on")][2:], [60, 62])

    def test_chains(self):
        other = self.seq.add_track("bass", slot="bass", length=4)
        other.set(0, 40)
        for p, (length, note) in enumerate(((4, 60), (2, 70), (3, 80))):
            self.t.select(p)
            self.t.length = length
            self.t.set(0, note)
        self.t.select(0)
        self.t.chain = [0, 1, 1, 2]
        self.seq.play()
        self.seq.advance(4 * STEP * 4)
        lead = [(n, w // STEP) for _, n, _v, sl, w in self.e.of("on") if sl == self.e.slot("lead").index]
        self.assertEqual(lead[:6], [(60, 0), (70, 4), (70, 6), (80, 8), (60, 11), (70, 15)])   # A B B C, round again
        self.assertEqual(self.t.to_dict()["chain"], [0, 1, 1, 2])

    def test_pattern_moves(self):
        from pocketry.core.history import History
        h = self.t.history = History()
        for i, n in ((0, 60), (1, 62), (3, 65)):
            self.t.set(i, n)
        notes = lambda: [s.notes[0] if s.on else None for s in self.t.steps[:self.t.length]]   # noqa: E731
        self.t.shift(1)
        self.assertEqual(notes(), [65, 60, 62, None])
        self.t.reverse()
        self.assertEqual(notes(), [None, 62, 60, 65])
        self.t.transpose(12)
        self.assertEqual(notes(), [None, 74, 72, 77])
        self.t.double()
        self.assertEqual(notes(), [None, 74, 72, 77, None, 74, 72, 77])
        h.undo()
        self.assertEqual(notes(), [None, 74, 72, 77])                          # length and copy: one step
        for _ in range(3):
            h.undo()
        self.assertEqual(notes(), [60, 62, None, 65])
        self.t.length = 64
        with self.assertRaises(ValueError):
            self.t.double()

    def test_count_in(self):
        self.t.set(0, 60)
        self.seq.click_slot = 7
        self.seq.click_until = 0                                              # a count-in's click only
        self.seq.play(count_in=4)
        self.seq.advance(17 * STEP)
        clicks = [w for _, n, _v, sl, w in self.e.of("on") if sl == 7]
        notes = [w for _, n, _v, sl, w in self.e.of("on") if sl != 7]
        self.assertEqual(clicks, [0, 24000, 48000, 72000])                    # a bar of beats
        self.assertEqual(notes, [96000])                                      # then the first step
        self.assertIsNone(self.seq.click_slot)                                # and the click is gone

    def test_humanize(self):
        for i in range(4):
            self.t.set(i, 60, velocity=0.8)
        self.t.humanize = 1.0
        self.seq.play(seed=3)
        self.seq.advance(16 * STEP)
        ons = [(w, v) for _, _n, v, _s, w in self.e.of("on")]
        offsets = [w - k * STEP for k, (w, _v) in enumerate(ons)]
        self.assertTrue(any(o != 0 for o in offsets))
        self.assertTrue(all(abs(o) <= STEP // 4 for o in offsets))
        self.assertGreater(len({v for _w, v in ons}), 1)
        self.assertEqual(self.t.to_dict()["humanize"], 1.0)

    def test_directions(self):
        for i in range(4):
            self.t.set(i, 60 + i)
        order = {}
        for d in ("FORWARD", "REVERSE", "PINGPONG", "RANDOM"):
            self.e.log.clear()
            self.t.direction = d
            self.seq.play()
            self.seq.advance(8 * STEP)
            order[d] = [e[1] - 60 for e in self.e.of("on")]
        self.assertEqual(order["FORWARD"], [0, 1, 2, 3, 0, 1, 2, 3])
        self.assertEqual(order["REVERSE"], [3, 2, 1, 0, 3, 2, 1, 0])
        self.assertEqual(order["PINGPONG"], [0, 1, 2, 3, 2, 1, 0, 1])
        self.assertEqual(sorted(set(order["RANDOM"])) <= [0, 1, 2, 3], True)
        self.assertNotEqual(order["RANDOM"], order["FORWARD"])
        self.assertEqual(self.t.to_dict()["direction"], "RANDOM")

    def test_grooves(self):
        other = self.seq.add_track("bass", slot="bass", length=4)
        for tr in (self.t, other):
            for i in range(4):
                tr.set(i, 60)
        self.t.groove = [2, 1]                                                 # long, short
        self.seq.swing = 60
        self.seq.play()
        self.seq.advance(4 * STEP)
        starts = {s: sorted(w for _, _n, _v, sl, w in self.e.of("on") if sl == s) for s in (0, 1)}
        lead, bass = starts[self.e.slot("lead").index], starts[self.e.slot("bass").index]
        self.assertEqual(lead, [0, 8000, 12000, 20000])
        self.assertEqual(bass, [0, 7200, 12000, 19200])                       # swing still on the others
        self.assertEqual(self.t.to_dict()["groove"], [2, 1])
        copy = self.seq.add_track("copy", slot="lead")
        copy.load_dict(self.t.to_dict())
        self.assertEqual(copy.groove, [2.0, 1.0])
        self.assertIn("SHUFFLE", GROOVES)


class Service(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_pulse")
        self.audio.add("pulse", "lead")
        self.music = Music(self.app, bpm=120.0)
        self.lead = self.music.add_track("lead", slot="lead", note=60)
        self.bass = self.music.add_track("bass", slot="lead", note=36)

    def test_sweep_heard(self):
        import ctypes as C
        from test_string import peak_hz
        p = self.audio.params
        for k, v in {"second": 0.0, "modulation": 0.0, "filter": 16000.0, "env_sustain": 1.0}.items():
            p.set(f"lead.{k}", v)
        self.music.set_bpm(60.0)                                      # a step of a quarter second
        self.lead.length = 1
        self.lead.set(0, 57, gate=1.0)
        self.lead.set_component(0, "sweep", 12)
        eng = self.audio.engine
        self.music.play()
        out = []
        buf = (C.c_float * 512)()
        while len(out) < 48000 * 0.25 + 2048:
            self.music.sequencer.advance(eng.frames + 4096)
            eng.render_f32(buf, 256)
            out += list(buf)[0::2]
        start = int(1024 + 48000 * 0.02)
        early = peak_hz(out[start:start + 2400], 200, 330)
        late = peak_hz(out[start + 9000:start + 11400], 330, 520)
        self.assertLess(early, 260)                                   # near A3 at first ...
        self.assertGreater(late, 400)                                 # ... most of an octave up by the end

    def test_fill_pad(self):
        from pocketry.audio import FillPad
        self.app.push(Screen(FillPad()))
        self.draw()
        self.app.top.focus("fill")
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertTrue(self.music.sequencer.filling)
        self.app.top.dispatch(InputEvent("A", "release"), lambda b: False)
        self.draw()
        self.assertFalse(self.music.sequencer.filling)

    def test_set_humanize(self):
        self.music.set_humanize(self.lead, 0.3)
        self.music.set_humanize(self.lead, 0.5)
        self.app.history.undo()
        self.assertEqual(self.lead.humanize, 0.0)

    def test_set_chain(self):
        self.music.set_chain(self.lead, "aabx")
        self.assertEqual(self.lead.chain, [0, 0, 1])
        self.app.history.undo()
        self.assertEqual(self.lead.chain, [])

    def test_chain_row(self):
        from pocketry.audio import ChainRow
        self.app.push(Screen(ChainRow(self.lead)))
        self.draw()
        top = self.app.top
        top.focus("chain:lead:+")
        top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        top.focus("chain:lead:+")
        top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertEqual(self.lead.chain, [0, 0])
        top.focus("chain:lead:1")
        top.dispatch(InputEvent("UP", "press"), lambda b: b == "A")
        self.draw()
        self.assertEqual(self.lead.chain, [0, 1])
        top.dispatch(InputEvent("X", "press"), lambda b: False)
        self.draw()
        self.assertEqual(self.lead.chain, [0])
        self.music.play()
        self.draw()

    def test_music_count_in(self):
        self.audio.load_plugin("pk_fx")
        self.music.recording = True
        self.music.play()
        self.assertEqual(self.music.sequencer.click_until, 0)
        self.assertLess(self.music.transport.beat_at(self.audio.engine.frames), 0)   # in the count-in
        self.music.stop()
        self.music.recording = False
        self.music.sequencer.click_slot = None
        self.music.play()
        self.assertIsNone(self.music.sequencer.click_slot)
        self.music.stop()

    def test_set_direction(self):
        self.music.set_direction(self.lead, "pingpong")
        self.assertEqual(self.lead.direction, "PINGPONG")
        self.app.history.undo()
        self.assertEqual(self.lead.direction, "FORWARD")
        with self.assertRaises(ValueError):
            self.music.set_direction(self.lead, "SIDEWAYS")

    def test_set_groove(self):
        self.music.set_groove(self.lead, "lilt")
        self.assertEqual(self.lead.groove, [1.2, 0.8])
        self.assertEqual(self.music.groove_name(self.lead), "LILT")
        self.music.set_groove(self.lead, [3, 1])
        self.assertEqual(self.music.groove_name(self.lead), "CUSTOM")
        self.app.history.undo()
        self.assertEqual(self.lead.groove, [1.2, 0.8])
        self.music.set_groove(self.lead, "STRAIGHT")
        self.assertIsNone(self.lead.groove)
        with self.assertRaises(ValueError):
            self.music.set_groove(self.lead, "NOPE")

    def test_texts(self):
        self.lead.set(0, 61)
        self.assertEqual(note_text(self.lead.steps[0]), "C#4")
        self.assertEqual(note_text(self.lead.steps[1]), "---")
        self.lead.set_component(0, "sweep", -5)
        self.assertEqual(effect_text(self.lead.steps[0]), "SW-5 ")
        self.lead.edit(0, chance=0.3)
        self.assertEqual(effect_text(self.lead.steps[0]), "SW-5+")
        self.lead.set(2, 60)
        for comp, value, shown in (("jump", 9, "HOP9"), ("every", 4, "EVR4"), ("fill", 2, "FIL2"),
                                   ("nofill", 1, "NOF1"), ("strum", -0.3, "ST-3"), ("wander", 12, "WNDC"),
                                   ("pick", 1, "PCK1"), ("loose", 0.4, "RND4"), ("fade", 0.5, "FAD5")):
            self.lead.set_component(2, comp, value)
            self.assertEqual(effect_text(self.lead.steps[2]).strip(), shown, comp)
            self.lead.remove_component(2, comp)

    def press(self, *buttons, held=()):
        for b in buttons:
            self.app.top.dispatch(InputEvent(b, "press"), lambda x: x in held)
            self.app.top.dispatch(InputEvent(b, "release"), lambda x: x in held)
            self.draw()

    def hold_a(self, *moves, y=False):
        top = self.app.top
        top.dispatch(InputEvent("A", "press"), lambda x: False)
        if y:
            top.dispatch(InputEvent("Y", "press"), lambda x: x == "A")
        for b in moves:
            top.dispatch(InputEvent(b, "press"), lambda x: x in ("A", "Y"))
            self.draw()
        if y:
            top.dispatch(InputEvent("Y", "release"), lambda x: x == "A")
        top.dispatch(InputEvent("A", "release"), lambda x: False)
        self.draw()

    def test_view_by_buttons(self):
        self.app.push(Screen(TrackerView()))
        self.draw()
        self.press("A")                                                  # an empty note: the last note used
        self.assertEqual(self.lead.steps[0].notes, [60])
        self.hold_a("UP", "UP")
        self.assertEqual(self.lead.steps[0].notes, [62])
        self.hold_a("UP", y=True)                                        # with Y: an octave
        self.assertEqual(self.lead.steps[0].notes, [74])
        self.press("RIGHT")                                              # the instrument
        self.hold_a("UP")
        names = [p.name for p in self.audio.presets.list("pulse")]
        if names:
            self.assertEqual(self.lead.steps[0].preset, names[0])
            self.press("X")
        self.assertEqual(self.lead.steps[0].preset, "")
        self.press("RIGHT")                                              # the volume
        self.hold_a("DOWN", "DOWN")
        self.assertAlmostEqual(self.lead.steps[0].velocity, 0.8 - 2 / 15, places=4)
        self.press("RIGHT")                                              # the effect
        self.press("A")                                                  # the first: ARP
        self.assertIn("arp", self.lead.steps[0].comps)
        self.hold_a("UP")
        self.assertEqual(self.lead.steps[0].comps["arp"], 5)
        self.hold_a("RIGHT")                                             # the next command: VIB
        self.assertEqual(list(self.lead.steps[0].comps), ["vibrato"])
        self.press("X")
        self.assertEqual(self.lead.steps[0].comps, {})
        self.press("DOWN", "DOWN", "LEFT", "LEFT", "LEFT")               # row 2, the note
        self.press("A")
        self.assertTrue(self.lead.steps[2].on)
        self.press("X")
        self.assertFalse(self.lead.steps[2].on)
        self.press("RIGHT", "RIGHT", "RIGHT", "RIGHT")                   # over to the bass
        self.press("A")
        self.assertEqual(self.bass.steps[2].notes, [36])
        self.press("R2")                                                 # a page down: clamped to the last row
        self.press("A")
        self.assertTrue(self.bass.steps[15].on)
        self.app.history.undo()
        self.assertFalse(self.bass.steps[15].on)
        self.press("SELECT")                                             # the bass's groove
        self.assertEqual(self.music.groove_name(self.bass), "SHUFFLE")
        self.press("SELECT")
        self.assertEqual(self.music.groove_name(self.bass), "LILT")
        top = self.app.top
        top.dispatch(InputEvent("Y", "press"), lambda x: False)
        top.dispatch(InputEvent("SELECT", "press"), lambda x: x == "Y")
        top.dispatch(InputEvent("SELECT", "release"), lambda x: x == "Y")
        top.dispatch(InputEvent("Y", "release"), lambda x: False)
        self.draw()
        self.assertEqual(self.bass.direction, "REVERSE")
        top.dispatch(InputEvent("Y", "press"), lambda x: False)
        top.dispatch(InputEvent("R2", "press"), lambda x: x == "Y")
        top.dispatch(InputEvent("R2", "press"), lambda x: x == "Y")
        top.dispatch(InputEvent("Y", "release"), lambda x: False)
        self.draw()
        self.assertAlmostEqual(self.bass.humanize, 0.2)
        self.music.play()
        self.draw()

    def test_step_entry(self):
        self.app.push(Screen(TrackerView([self.lead])))
        self.draw()
        self.audio.note_on(64, 0.5)                                       # REC off: nothing written
        self.audio.note_off(64)
        self.draw()
        self.assertFalse(self.lead.steps[0].on)
        self.music.recording = True
        for n in (64, 67, 71):
            self.audio.note_on(n, 0.9)
            self.audio.note_off(n)
        self.draw()
        self.assertEqual([s.notes for s in self.lead.steps[:4]], [[64], [67], [71], []])
        self.assertAlmostEqual(self.lead.steps[1].velocity, 0.9)
        self.audio.note_on(72, 0.9)                                       # the cursor moved on: row 3
        self.draw()
        self.assertEqual(self.lead.steps[3].notes, [72])
        self.app.pop()
        self.draw()
        self.audio.note_on(50, 0.9)                                       # the tracker gone: it no longer listens
        self.assertFalse(self.lead.steps[4].on)

    def test_block_copy_paste(self):
        for i, n in ((0, 60), (1, 62), (2, 64)):
            self.lead.set(i, n)
        self.app.push(Screen(TrackerView([self.lead, self.bass])))
        self.draw()
        top = self.app.top

        def y_and(b):
            top.dispatch(InputEvent("Y", "press"), lambda x: False)
            top.dispatch(InputEvent(b, "press"), lambda x: x == "Y")
            top.dispatch(InputEvent(b, "release"), lambda x: x == "Y")
            top.dispatch(InputEvent("Y", "release"), lambda x: False)
            self.draw()

        def press(*bs):
            for b in bs:
                top.dispatch(InputEvent(b, "press"), lambda x: False)
                top.dispatch(InputEvent(b, "release"), lambda x: False)
                self.draw()

        y_and("A")                                                        # row 0 ...
        press("DOWN", "DOWN")
        y_and("A")                                                        # ... to row 2: copied
        self.assertEqual(self.lead.steps[0].notes, [60])                  # (marking writes nothing)
        press("DOWN", "DOWN", "DOWN", "DOWN", "DOWN", "DOWN")
        y_and("X")                                                        # pasted at row 8
        self.assertEqual([s.notes for s in self.lead.steps[8:11]], [[60], [62], [64]])
        self.app.history.undo()
        self.assertFalse(self.lead.steps[8].on)
        press("RIGHT", "RIGHT", "RIGHT", "RIGHT")                         # onto the bass: the same block
        y_and("X")
        self.assertEqual(self.bass.steps[8].notes, [60])

    def test_instrument_column(self):
        from pocketry.prismo import Prismo
        Prismo(self.audio)                      # chip's own presets
        self.audio.need("chip")
        self.audio.add("chip", "chip")
        kit = self.music.add_track("kit", slot="chip", note=48)
        names = [p.name for p in self.audio.presets.list("chip")]
        self.assertIn("Tracker kick", names)
        self.app.push(Screen(TrackerView([kit])))
        self.draw()
        self.press("A", "RIGHT")
        self.hold_a("UP", "UP")
        self.assertEqual(kit.steps[0].preset, names[1])
        self.hold_a("DOWN", "DOWN")                                      # back past the first: the track's own sound
        self.assertEqual(kit.steps[0].preset, "")
        self.hold_a("DOWN")
        self.assertEqual(kit.steps[0].preset, names[-1])
        self.press("X")
        self.assertEqual(kit.steps[0].preset, "")


if __name__ == "__main__":
    unittest.main()
