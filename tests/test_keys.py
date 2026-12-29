"""Keys played by hand: split across slots, layered, transposed; one key
playing a chord (fixed shapes, and triads and sevenths in the scale lock's
key and scale); releases letting go of exactly what a key sounded, the
pedal holding them; sequenced and slot notes untouched; kept with the
project; refusals.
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

from pocketry.audio import KeysView  # noqa: E402
from pocketry.audio.host.scales import chord  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402


class Chords(AppCase):
    def test_shapes(self):
        self.assertEqual(chord(60, "OFF"), [60])
        self.assertEqual(chord(60, "POWER"), [60, 67])
        self.assertEqual(chord(60, "TRIAD"), [60, 64, 67])
        self.assertEqual(chord(62, "TRIAD", 0, "MAJOR"), [62, 65, 69])          # D minor in C major
        self.assertEqual(chord(71, "SEVENTH", 0, "MAJOR"), [71, 74, 77, 81])    # B half-diminished
        self.assertEqual(chord(61, "TRIAD", 0, "MAJOR"), [60, 64, 67])          # out of the scale: snapped
        with self.assertRaises(ValueError):
            chord(60, "NOPE")


class Keys(AppCase):
    def setUp(self):
        super().setUp()
        a = self.audio
        a.load_plugin("pk_osc")
        a.add("osc", "bass")
        a.add("osc", "pad")
        self.sent = []
        eng = a.engine
        names = {eng.slot("bass").index: "bass", eng.slot("pad").index: "pad"}
        eng.note_on = lambda n, v=1.0, slot=-1, **w: self.sent.append(("on", names.get(slot, "all"), n))
        eng.note_off = lambda n, slot=-1, **w: self.sent.append(("off", names.get(slot, "all"), n))

    def test_split_layer_transpose(self):
        a = self.audio
        a.set_key_zones([("bass", 0, 59, -12), ("pad", 60, 127), ("bass", 72, 127)])
        a.note_on(48, 0.8)
        a.note_on(72, 0.8)                                       # both pad and bass up there: layered
        self.assertEqual(self.sent, [("on", "bass", 36), ("on", "pad", 72), ("on", "bass", 72)])
        self.sent.clear()
        a.note_off(72)
        a.note_off(48)
        self.assertEqual(self.sent, [("off", "pad", 72), ("off", "bass", 72), ("off", "bass", 36)])
        a.set_key_zones([("pad", 60, 72)])
        self.sent.clear()
        a.note_on(40, 0.8)                                       # outside every zone: silent
        a.note_off(40)
        self.assertEqual(self.sent, [])
        a.note_on(50, 0.8, slot="bass")                          # a note for a slot: as it was
        self.assertEqual(self.sent, [("on", "bass", 50)])
        with self.assertRaises(KeyError):
            a.set_key_zones([("nope", 0, 127)])

    def test_a_key_is_let_go_where_it_was_played(self):
        a = self.audio
        a.note_slot = "bass"
        a.note_on(48, 0.8)
        a.note_slot = "pad"                                      # another track armed with the key still down
        a.note_off(48)
        self.assertEqual(self.sent, [("on", "bass", 48), ("off", "bass", 48)])
        self.sent.clear()
        a.sustain(True)
        a.note_on(50, 0.8, slot="bass")
        a.note_off(50, slot="bass")
        a.note_on(52, 0.8)
        a.note_off(52)
        a.note_slot = "bass"
        a.sustain(False)
        self.assertEqual(sorted(self.sent[2:]), [("off", "bass", 50), ("off", "pad", 52)])
        self.sent.clear()
        a.note_on(55, 0.8)
        a.key_filter = lambda note, velocity: True               # a player chosen with the key down
        a.note_off(55)
        self.assertEqual(self.sent, [("on", "bass", 55), ("off", "bass", 55)])

    def test_the_same_key_again_somewhere_else(self):
        a = self.audio
        a.note_slot = "bass"
        a.sustain(True)
        a.note_on(48, 0.8)
        a.note_off(48)
        a.note_slot = "pad"                                      # the pedal keeps it on the bass; now the pad has it too
        a.note_on(48, 0.8)
        a.note_off(48)
        a.sustain(False)
        self.assertEqual(sorted(self.sent[2:]), [("off", "bass", 48), ("off", "pad", 48)])
        self.sent.clear()
        a.sustain(True)
        a.note_on(50, 0.8)
        a.note_off(50)
        a.key_filter = lambda note, velocity: True               # a player takes the key this time
        a.note_on(50, 0.8)
        a.note_off(50)
        a.sustain(False)
        self.assertEqual(self.sent, [("on", "pad", 50), ("off", "pad", 50)])
        a.key_filter = None
        self.sent.clear()
        a.note_on(52, 0.8)                                       # two keyboards on one note, another track armed between
        a.note_slot = "bass"
        a.note_on(52, 0.8)
        a.note_off(52)
        a.note_off(52)
        self.assertIn(("off", "pad", 52), self.sent)
        self.assertIn(("off", "bass", 52), self.sent)

    def test_chords_lock_pedal_project(self):
        a = self.audio
        a.set_scale_lock(9, "MINOR", "SNAP")
        a.set_chord_keys("triad")
        a.set_key_zones([("pad", 0, 127)])
        a.note_on(60, 0.8)                                       # C in A minor: C E G
        self.assertEqual(self.sent, [("on", "pad", 60), ("on", "pad", 64), ("on", "pad", 67)])
        self.sent.clear()
        a.sustain(True)
        a.note_off(60)
        self.assertEqual(self.sent, [])                          # the pedal holds all three
        a.sustain(False)
        self.assertEqual(sorted(self.sent), [("off", "pad", 60), ("off", "pad", 64), ("off", "pad", 67)])
        self.assertEqual(a.held_notes, set())
        stored = self.app._project_parts["keys"][0]()
        a.set_key_zones([])
        a.set_chord_keys("off")
        self.app._project_parts["keys"][1](stored)
        self.assertEqual((a.chord_keys, a.key_zones[0]["slot"]), ("TRIAD", "pad"))
        self.app._project_parts["keys"][1]({"zones": [{"slot": "gone"}], "chord": "POWER"})
        self.assertEqual((a.chord_keys, a.key_zones), ("POWER", []))
        with self.assertRaises(ValueError):
            a.set_chord_keys("NOPE")

    def test_view(self):
        a = self.audio
        self.app.push(Screen(KeysView(["bass", "pad"])))
        self.draw()

        def turn(fid, button="RIGHT", times=1):
            self.app.top.focus(fid)
            for _ in range(times):
                self.app.top.dispatch(InputEvent(button, "press"), lambda b: b == "A")
                self.draw()

        turn("keys:mode")
        self.assertEqual([(z["slot"], z["low"], z["high"]) for z in a.key_zones], [("bass", 0, 59), ("pad", 60, 127)])
        turn("keys:split", "LEFT", 5)
        self.assertEqual(a.key_zones[1]["low"], 55)
        turn("keys:oct", "LEFT")
        self.assertEqual(a.key_zones[0]["transpose"], -12)
        turn("keys:mode")
        self.assertEqual([(z["low"], z["high"]) for z in a.key_zones], [(0, 127), (0, 127)])   # LAYER
        turn("keys:chord", times=3)
        self.assertEqual(a.chord_keys, "TRIAD")
        turn("keys:mode")
        self.assertEqual(a.key_zones, [])


if __name__ == "__main__":
    unittest.main()
