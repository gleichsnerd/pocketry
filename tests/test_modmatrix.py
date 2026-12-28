"""The mod matrix: each source moving a control by AMOUNT (velocity and key
per slot, random new on each note, pressure, bend, the wheel from MIDI CC 1
and set_control, an LFO, notes held), a negative amount, pitch as a
target, letting go when removed, sixteen routes and no more, undo, kept
with the project; and the view by buttons.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import ModMatrixView  # noqa: E402
from pocketry.audio.host.midi import MidiMessage  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import peak_hz  # noqa: E402

SR = 48000


class Matrix(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_prismo_instruments")
        self.audio.add("chip", "lead")
        self.audio.add("osc", "pad")
        self.idx = self.audio.engine.slot("lead").index
        self.crunch = self.audio.params["lead.crunch"]

    def run_(self, n=2048):
        buf = (C.c_float * (2 * n))()
        self.audio.engine.render_f32(buf, n)
        return array.array("f", bytes(buf))[0::2]

    def live(self):
        self.run_(2048)                                                # a route eases in over a few ms
        return round(self.crunch.live(), 3)

    def test_velocity_key_random_per_slot(self):
        self.audio.params.set("lead.crunch", 0.2)
        self.run_(9600)                                                # let the knob's own move settle
        mod = self.audio.mod
        i = mod.add("VELOCITY", "lead.crunch", 0.5)
        self.audio.engine.note_on(60, 1.0, slot=self.idx)
        self.assertAlmostEqual(self.live(), 0.7, places=2)
        self.audio.engine.note_on(62, 0.2, slot=self.idx)
        self.assertAlmostEqual(self.live(), 0.3, places=2)
        self.audio.engine.note_on(64, 1.0, slot=self.audio.engine.slot("pad").index)
        self.assertAlmostEqual(self.live(), 0.3, places=2)            # another slot's note doesn't count
        mod.set_source(i, "KEY")
        self.audio.engine.note_on(72, 1.0, slot=self.idx)              # an octave above C4: KEY 0.25
        self.assertAlmostEqual(self.live(), 0.2 + 0.5 * 0.25, places=2)
        mod.set_source(i, "RANDOM")
        got = set()
        for n in range(6):
            self.audio.engine.note_on(60 + n, 1.0, slot=self.idx)
            got.add(self.live())
        self.assertGreater(len(got), 4)
        mod.set_amount(i, -0.2)                                        # a negative amount
        mod.set_source(i, "VELOCITY")
        self.audio.engine.note_on(60, 1.0, slot=self.idx)
        self.assertAlmostEqual(self.live(), 0.0, places=2)
        mod.remove(i)
        self.assertAlmostEqual(self.live(), 0.2, places=2)             # let go

    def test_wheel_pressure_bend_lfo_notes(self):
        self.audio.params.set("lead.crunch", 0.0)
        self.run_(9600)
        mod = self.audio.mod
        i = mod.add("WHEEL", "lead.crunch", 1.0)
        self.audio._midi_note(MidiMessage("cc", 0, 1, 127))
        self.assertAlmostEqual(self.live(), 1.0, places=2)
        mod.set_control(0, 0.25)
        self.assertAlmostEqual(self.live(), 0.25, places=2)
        mod.set_source(i, "PRESSURE")
        self.audio.engine.pressure(0.6, slot=self.idx)
        self.assertAlmostEqual(self.live(), 0.6, places=2)
        mod.set_source(i, "BEND")
        self.audio.engine.bend(1.0, slot=self.idx)
        self.assertAlmostEqual(self.live(), 0.5, places=2)
        mod.set_source(i, "NOTES")
        self.audio.engine.all_notes_off()
        self.assertAlmostEqual(self.live(), 0.0, places=2)
        self.audio.engine.note_on(60, 1.0, slot=self.idx)
        self.assertAlmostEqual(self.live(), 1.0, places=2)
        key = self.audio.add_lfo(target="pad.shape", shape="SQUARE", rate=2.0, depth=0.0)
        mod.set_source(i, "LFO" + key[-1])
        vals = set()
        for _ in range(30):
            vals.add(self.live())
        self.assertEqual(min(vals), 0.0)                               # the square's low half is below 0: clamped
        self.assertEqual(max(vals), 1.0)

    def test_pitch_as_a_target(self):
        self.audio.params.set("lead.arp", 0)
        self.audio.params.set("lead.wave", 2)
        self.audio.mod.add("WHEEL", "lead.pitch", 1.0)                # 1: an octave
        self.audio.mod.set_control(0, 1.0)
        self.audio.engine.note_on(57, 1.0, slot=self.idx)
        x = self.run_(SR // 2)[SR // 8:]
        self.assertAlmostEqual(peak_hz(x, 400, 480), 440.0, delta=4.0)

    def test_sixteen_undo_project(self):
        mod = self.audio.mod
        for _ in range(16):
            mod.add("VELOCITY", "lead.crunch", 0.1)
        with self.assertRaises(ValueError):
            mod.add("VELOCITY", "lead.crunch", 0.1)
        with self.assertRaises(ValueError):
            mod.add("NOPE", "lead.crunch", 0.1)
        with self.assertRaises(KeyError):
            mod.clear() or mod.add("KEY", "lead.nope", 0.1)
        i = mod.add("KEY", "lead.crunch", 0.3)
        mod.set_amount(i, 0.4)
        mod.set_amount(i, 0.5)
        self.app.history.undo()                                        # a run of amount moves is one step
        self.assertAlmostEqual(mod.routes[i].amount, 0.3)
        stored = mod.to_dict()
        mod.clear()
        mod.load(stored)
        self.assertEqual((mod.routes[i].source, mod.routes[i].target), ("KEY", "lead.crunch"))

    def test_macros_learned_by_turning(self):
        from pocketry.audio import MacroKnobs
        mod = self.audio.mod
        self.app.push(Screen(MacroKnobs()))
        self.draw()
        self.app.top.focus("macro:1")
        self.app.top.dispatch(InputEvent("Y", "press"), lambda b: False)    # wait for a control
        self.draw()
        self.assertEqual(mod.learning, (1, 0.5))
        self.audio.params.set("lead.crunch", 0.3)                           # turned anywhere
        self.assertIsNone(mod.learning)
        self.assertEqual([(t, a) for _i, t, a in mod.macro_targets(1)], [("lead.crunch", 0.5)])
        mod.learn(1)
        self.audio.params.set("lead.crunch", 0.4)                           # the same again: no second route
        self.assertEqual(len(mod.macro_targets(1)), 1)
        self.app.top.focus("macro:1")
        for _ in range(4):
            self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
            self.draw()
        self.assertAlmostEqual(mod.controls[1], 0.2)
        self.app.top.dispatch(InputEvent("X", "press"), lambda b: False)
        self.draw()
        self.assertEqual(mod.macro_targets(1), [])
        self.app.history.undo()
        self.assertEqual(len(mod.macro_targets(1)), 1)

    def test_view_by_buttons(self):
        self.app.push(Screen(ModMatrixView("lead")))
        self.draw()
        self.app.top.focus("route:add")
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)   # VELOCITY
        self.draw()
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)   # the lead's first control
        self.draw()
        r = self.audio.mod.routes[0]
        self.assertEqual((r.source, r.target.split(".")[0]), ("VELOCITY", "lead"))
        self.app.top.focus("route:0")
        self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
        self.draw()
        self.assertAlmostEqual(self.audio.mod.routes[0].amount, 0.55)
        self.app.top.dispatch(InputEvent("X", "press"), lambda b: False)
        self.draw()
        self.assertIsNone(self.audio.mod.routes[0])


if __name__ == "__main__":
    unittest.main()
