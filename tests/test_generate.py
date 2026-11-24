"""Euclidean rhythms and dice: the classic spreads (3 in 8, 5 in 8, 5 in
16), rotation, filling a track (keeping notes it had, length and steps one
undo step), dice on notes staying in key and keeping chord shapes, dice on
velocity within bounds, dice on rhythm flipping the share asked, seeds
repeating; and the view by buttons.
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

from pocketry.audio import (GenerateView, Music, Transposer, dice_notes, dice_rhythm, dice_velocity, euclid,  # noqa: E402
                            fill_euclid)
from pocketry.audio.sequencing.sequencer import Track  # noqa: E402
from pocketry.core.history import History  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402


def pattern(hits):
    return "".join("x" if h else "." for h in hits)


class Generators(unittest.TestCase):
    def test_classic_spreads_and_rotation(self):
        self.assertEqual(pattern(euclid(3, 8)), "x..x..x.")      # the tresillo
        self.assertEqual(pattern(euclid(5, 8)), "x.xx.xx.")
        self.assertEqual(sum(euclid(5, 16)), 5)
        self.assertEqual(pattern(euclid(3, 8, rotate=1)), ".x..x..x")
        self.assertEqual(pattern(euclid(0, 4)), "....")
        self.assertEqual(pattern(euclid(9, 4)), "xxxx")

    def test_fill_keeps_notes_and_is_one_undo(self):
        t = Track("t", length=16)
        t.history = h = History()
        t.set(3, [50, 54])
        fill_euclid(t, 3, steps=8)
        self.assertEqual(t.length, 8)
        self.assertEqual(pattern(st.on for st in t.steps[:8]), "x..x..x.")
        self.assertEqual(t.steps[3].notes, [50, 54])                         # kept
        self.assertEqual(t.steps[0].notes, [t.note])
        h.undo()
        self.assertEqual(t.length, 16)
        self.assertEqual([i for i in range(16) if t.steps[i].on], [3])

    def test_dice_notes_in_key_and_shape(self):
        t = Track("t", length=16)
        for i in range(0, 16, 2):
            t.set(i, [57, 60, 64] if i == 0 else 57)
        tr = Transposer(key=9, scale="MINOR PENT")
        changed = dice_notes(t, tr, 1.0, seed=4)
        self.assertEqual(changed, 8)
        pent = {9, 0, 2, 4, 7}
        roots = [t.steps[i].notes[0] for i in range(0, 16, 2)]
        self.assertTrue(all(n % 12 in pent for n in roots), roots)
        self.assertEqual([n - t.steps[0].notes[0] for n in t.steps[0].notes], [0, 3, 7])
        again = Track("u", length=16)
        for i in range(0, 16, 2):
            again.set(i, [57, 60, 64] if i == 0 else 57)
        dice_notes(again, tr, 1.0, seed=4)
        self.assertEqual([st.notes for st in again.steps[:16]], [st.notes for st in t.steps[:16]])

    def test_dice_velocity_and_rhythm(self):
        t = Track("t", length=16)
        for i in range(16):
            t.set(i, 60, velocity=0.5)
        dice_velocity(t, 1.0, seed=1)
        vs = [st.velocity for st in t.steps[:16]]
        self.assertTrue(all(0.1 <= v <= 1.0 for v in vs) and len(set(vs)) > 8)
        flipped = dice_rhythm(t, 0.25, seed=2)
        self.assertEqual(flipped, 4)
        self.assertEqual(sum(st.on for st in t.steps[:16]), 12)


class View(AppCase):
    def test_buttons(self):
        self.audio.add("osc")
        music = Music(self.app)
        track = music.add_track("synth", slot="osc", note=60)
        self.app.push(Screen(GenerateView(track)))
        self.draw()
        self.app.top.focus("gen:pulses")
        for _ in range(1):
            self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")   # 5 pulses
            self.draw()
        self.app.top.focus("gen:euclid")
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertEqual(sum(st.on for st in track.steps[:16]), 5)
        self.app.top.focus("gen:notes")
        before = [list(st.notes) for st in track.steps[:16]]
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.assertNotEqual([st.notes for st in track.steps[:16]], before)
        self.app.history.undo()
        self.assertEqual([st.notes for st in track.steps[:16]], before)
        music.close()


if __name__ == "__main__":
    unittest.main()
