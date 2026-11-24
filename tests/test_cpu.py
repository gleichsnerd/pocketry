"""CPU: the engine's load figures (whole render, worst block, each slot),
voice caps (POLYPHONY: fewer voices, the rest let go; a full engine taking
the oldest voice but sparing the lowest and highest notes), Audio's cpu()
and set_polyphony (undo, projects, a slot added again), and CpuView.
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

from pocketry.audio import CpuView  # noqa: E402
from pocketry.audio.host import speech  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_engines import Synth  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import SR, magnitude  # noqa: E402

CLEAN = dict(second=0.0, modulation=0.0, filter=16000.0, env_release=5.0)


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


class Engine(unittest.TestCase):
    def synth(self, module="pulse", **kw):
        s = Synth(module, **(kw or CLEAN))
        self.addCleanup(s.close)
        return s

    def sounding(self, s, notes):
        x = s.left(SR // 3)[4800:]
        top = max(magnitude(x, hz(n)) for n in notes)
        return {n for n in notes if magnitude(x, hz(n)) > 0.1 * top}

    def test_load_figures(self):
        s = self.synth()
        self.assertEqual(s.e.load(), 0.0)
        for n in (48, 55, 60, 64, 67, 72):
            s.e.note_on(n)
        s.render(SR)
        total, mine = s.e.load(), s.e.load(s.slot.index)
        self.assertGreater(mine, 0.0)
        self.assertGreater(total, mine * 0.99)
        self.assertLess(total, 1.0)                      # well inside real time here
        self.assertGreaterEqual(s.e.load_peak(), total * 0.5)
        self.assertEqual(s.e.load(99), 0.0)

    def test_cap_and_letting_go(self):
        for module, kw in (("pulse", CLEAN), ("fm", {"amount": 0.0, "env_release": 5.0}), ("osc", {"env_release": 5.0})):
            s = self.synth(module, **kw)
            s.e.set_polyphony(s.slot.index, 2)
            for n in (48, 60, 67):
                s.e.note_on(n)
            self.assertEqual(self.sounding(s, (48, 60, 67)), {60, 67}, module)   # the oldest gave way
            s.e.set_polyphony(s.slot.index, 1)
            self.assertEqual(len(self.sounding(s, (48, 60, 67))), 1, module)     # past the cap: let go
            s.e.set_polyphony(s.slot.index, 0)
            s.e.note_on(72)
            s.e.note_on(76)
            self.assertGreaterEqual(len(self.sounding(s, (60, 67, 72, 76))), 3, module)

    def test_full_engine_spares_the_outer_notes(self):
        s = self.synth()
        s.e.set_polyphony(s.slot.index, 3)
        for n in (36, 60, 72):                          # the bass first: the oldest
            s.e.note_on(n)
        s.left(2400)
        s.e.note_on(66)
        self.assertEqual(self.sounding(s, (36, 60, 66, 72)), {36, 66, 72})

    def test_reset_keeps_the_cap(self):
        s = self.synth()
        s.e.set_polyphony(s.slot.index, 1)
        s.left(1024)
        s.e.reset()
        s.e.note_on(60)
        s.e.note_on(67)
        self.assertEqual(self.sounding(s, (60, 67)), {67})


@unittest.skipUnless(speech.available(), "libpk_chimera is not built")
class Sleeping(unittest.TestCase):
    """CHIMERA's tracts cost as much silent as sounding: they sleep when quiet."""

    def test_quiet_costs_nothing_and_a_hit_wakes_it(self):
        for module in ("mouth", "voice", "critter"):
            s = Synth.__new__(Synth)
            from pocketry.audio import Engine as E, ParamStore
            s.e = E(SR, 1024)
            s.e.load_plugin("pk_chimera")
            s.p = ParamStore(s.e)
            s.slot = s.e.add(module, "m")
            s.p.register_slot(s.slot)
            s.e.reset()
            self.addCleanup(s.e.close)
            s.render(4 * SR)                               # half a second to fall asleep, then the meter settles
            self.assertLess(s.e.load(s.slot.index), 0.002, module)
            s.e.note_on(36 if module == "mouth" else 60, 0.9)
            x = s.left(SR // 4)
            s.e.note_off(36 if module == "mouth" else 60)
            self.assertGreater(max(abs(v) for v in x), 0.01, module)


class Service(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc", "lead")

    def test_cpu_and_polyphony(self):
        a = self.audio
        cpu = a.cpu()
        self.assertEqual(set(cpu), {"total", "peak", "dropped", "slots"})
        self.assertIn("lead", cpu["slots"])
        a.set_polyphony("lead", 3)
        a.set_polyphony("lead", 4)
        self.app.history.undo()                          # a run of changes: one step
        self.assertEqual(a.polyphony, {})
        self.app.history.redo()
        self.assertEqual(a.polyphony, {"lead": 4})
        stored = dict(a.polyphony)
        a._load_polyphony({})
        self.assertEqual(a.polyphony, {})
        a._load_polyphony({**stored, "gone": 2})
        self.assertEqual(a.polyphony, {"lead": 4})
        sent = []
        real = a.engine.set_polyphony
        a.engine.set_polyphony = lambda i, v: (sent.append(v), real(i, v))[1]
        a.add("osc", "lead2")
        self.assertEqual(sent, [])                        # a new key: nothing to carry over

    def test_view_by_buttons(self):
        self.app.push(Screen(CpuView()))
        self.draw()
        self.app.top.focus("cpu:lead")
        self.app.top.dispatch(InputEvent("RIGHT", "press"), lambda b: False)
        self.draw()
        self.assertEqual(self.audio.polyphony, {"lead": 1})
        self.app.top.dispatch(InputEvent("LEFT", "press"), lambda b: False)
        self.app.top.dispatch(InputEvent("LEFT", "press"), lambda b: False)
        self.draw()
        self.assertEqual(self.audio.polyphony, {"lead": 8})


if __name__ == "__main__":
    unittest.main()
