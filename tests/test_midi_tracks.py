"""Tracks for external gear: notes, the program and controllers sent on
play before the first note, a CC lock sent at its step and the track's own
value put back after it, a CC lock with no track value left as it is, local
off sending only MIDI, saved and loaded; the MIDI out queue ordering a
program, then controllers, then notes at one frame; and the view by buttons.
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

from pocketry.audio import MidiTrackView, Music, Sequencer, Transport  # noqa: E402
from pocketry.audio.sequencing.service import MidiNoteOut  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_screens import AppCase  # noqa: E402

STEP = 6000


class Schedule(unittest.TestCase):
    def setUp(self):
        self.e = FakeEngine()
        self.out = []
        self.seq = Sequencer(self.e, fake_params(), seed=1)
        self.seq.midi_out = lambda kind, ch, n, v, frame: self.out.append((kind, ch, n, round(v, 3), frame))
        self.seq.transport.start = lambda at_frame=None, beat=0.0, _t=self.seq.transport: \
            Transport.start(_t, 0 if at_frame is None else at_frame, beat)
        self.t = self.seq.add_track("synth", slot="bass", length=4)
        self.t.midi_channel = 3
        self.t.local = False

    def test_program_ccs_and_locks(self):
        self.t.program = 12
        self.t.ccs = {74: 0.5}
        self.t.set(0, 60)
        self.t.set(1, 62, locks={"cc:74": 1.0, "cc:20": 0.25})
        self.seq.play()
        self.seq.advance(4 * STEP)
        self.assertEqual(self.out[:2], [("program", 3, 12, 0.0, 0), ("cc", 3, 74, 0.5, 0)])
        ccs = [o for o in self.out if o[0] == "cc"][1:]
        self.assertIn(("cc", 3, 74, 1.0, STEP), ccs)
        self.assertIn(("cc", 3, 74, 0.5, 2 * STEP), ccs)                  # its own value back after the step
        self.assertIn(("cc", 3, 20, 0.25, STEP), ccs)
        self.assertFalse(any(o[2] == 20 and o[4] == 2 * STEP for o in ccs))   # no value of its own: left
        self.assertEqual([o[2] for o in self.out if o[0] == "on"], [60, 62])
        self.assertEqual(self.e.of("on"), [])                               # local off: the engine plays nothing

    def test_saved(self):
        self.t.program, self.t.ccs, self.t.cc_slots = 5, {1: 0.75}, [1, 2, 3, 4, 5, 6, 7, 8]
        d = self.t.to_dict()
        self.t.program, self.t.ccs = None, {}
        self.t.load_dict(d)
        self.assertEqual((self.t.program, self.t.ccs, self.t.cc_slots[0]), (5, {1: 0.75}, 1))


class Queue(unittest.TestCase):
    def test_one_frame_in_order(self):
        sent = []
        hub = type("Hub", (), {"send": lambda self, m: sent.append((m.kind, m.a, m.b))})()
        eng = type("E", (), {"frames": 0})()
        q = MidiNoteOut(hub, eng)
        try:
            q("on", 1, 60, 1.0, 100)
            q("cc", 1, 74, 0.5, 100)
            q("program", 1, 3, 0.0, 100)
            eng.frames = 200
            import time
            for _ in range(200):
                if len(sent) == 3:
                    break
                time.sleep(0.005)
            self.assertEqual(sent, [("program", 3, 0), ("cc", 74, 64), ("note_on", 60, 127)])
        finally:
            q.close()


class View(AppCase):
    def test_buttons(self):
        self.audio.add("osc")
        music = Music(self.app)
        track = music.add_track("synth", slot="osc")
        self.app.push(Screen(MidiTrackView(track)))
        self.draw()
        self.app.top.focus("midi:channel")
        self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
        self.draw()
        self.assertEqual(track.midi_channel, 1)
        self.app.top.focus("midi:cc0")
        self.app.top.dispatch(InputEvent("UP", "press"), lambda b: b == "A")
        self.draw()
        self.assertGreater(track.ccs[74], 0.0)
        music.close()


if __name__ == "__main__":
    unittest.main()
