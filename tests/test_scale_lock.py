"""Keys held to a scale: SNAP to the nearest scale note (the lower when
two are as near), FOLD every key onto a scale step from middle C, release
letting go of the note a key played (and not of a note another key still
holds), MIDI keys too, sequenced notes untouched, off again, kept with the
project; and the view by buttons.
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

from pocketry.audio import ScaleLockView, fold, scale_notes, snap  # noqa: E402
from pocketry.audio.host.midi import MidiMessage  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402


class Functions(unittest.TestCase):
    def test_snap_fold_notes(self):
        self.assertEqual([snap(n, 0, "MAJOR") for n in range(60, 72)], [60, 60, 62, 62, 64, 65, 65, 67, 67, 69, 69, 71])
        self.assertEqual([fold(n, 9, "MINOR PENT") for n in range(60, 66)], [57, 60, 62, 64, 67, 69])
        self.assertEqual(fold(59, 9, "MINOR PENT"), 55)
        self.assertEqual(scale_notes(2, "DORIAN", 60, 4), [60, 62, 64, 65])


class Lock(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc")
        self.sent = []
        eng = self.audio.engine
        real_on, real_off = eng.note_on, eng.note_off
        eng.note_on = lambda n, v=1.0, **w: (self.sent.append(("on", n)), real_on(n, v, **w))[1]
        eng.note_off = lambda n, **w: (self.sent.append(("off", n)), real_off(n, **w))[1]

    def test_snap_fold_release_midi_off(self):
        self.audio.set_scale_lock(0, "MAJOR", "SNAP")
        self.audio.note_on(61, 0.8)                        # C# -> C
        self.audio.note_on(60, 0.8)                        # C, also C
        self.audio.note_off(61)
        self.assertEqual(self.sent, [("on", 60), ("on", 60)])   # C still held by the other key
        self.audio.note_off(60)
        self.assertEqual(self.sent[-1], ("off", 60))
        self.audio.set_scale_lock(9, "MINOR PENT", "FOLD")
        self.audio._midi_note(MidiMessage("note_on", 0, 62, 100))
        self.assertEqual(self.sent[-1], ("on", 62))       # the third step of A minor pentatonic
        self.audio._midi_note(MidiMessage("note_off", 0, 62, 0))
        self.assertEqual(self.sent[-1], ("off", 62))
        self.audio.note_on(61, 0.8, slot="osc")            # notes for a slot (sequenced, players): untouched
        self.assertEqual(self.sent[-1], ("on", 61))
        stored = self.audio.scale_lock
        self.audio.set_scale_lock(None)
        self.audio.note_on(61, 0.8)
        self.assertEqual(self.sent[-1], ("on", 61))
        self.audio.set_scale_lock(*stored)
        self.assertEqual(self.audio.scale_lock, (9, "MINOR PENT", "FOLD"))
        with self.assertRaises(ValueError):
            self.audio.set_scale_lock(0, "NOPE")

    def test_view(self):
        self.app.push(Screen(ScaleLockView()))
        self.draw()
        self.app.top.focus("lock:mode")
        self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
        self.draw()
        self.assertEqual(self.audio.scale_lock, (0, "MAJOR", "SNAP"))
        self.app.top.focus("lock:scale")
        self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
        self.draw()
        self.assertEqual(self.audio.scale_lock[1], "MINOR")
        self.app.top.focus("pad:62")
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertIn(("on", 62), self.sent)
        self.app.top.dispatch(InputEvent("A", "release"), lambda b: False)
        self.draw()


if __name__ == "__main__":
    unittest.main()
