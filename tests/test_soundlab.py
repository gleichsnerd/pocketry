"""New sounds from old: dice moving every control within AMOUNT of its
range (log controls in their own steps, stepped ones sometimes switched,
level and play mode left alone, seeded, one undo step); morph between two
presets or snapshots (ends exact, the middle between them, stepped controls
switching half way); and SoundLab by buttons.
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

from pocketry.audio import SoundLab  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import PrismoCase  # noqa: E402


class Lab(PrismoCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_prismo_instruments")
        self.audio.add("chip", "chip")
        self.p = self.audio.params
        self.pre = self.audio.presets

    def values(self):
        return dict(self.pre.capture("chip")["values"])

    def test_dice(self):
        before = self.values()
        changed = self.pre.dice("chip", 0.2, seed=3)
        after = self.values()
        self.assertTrue(changed)
        self.assertEqual(after["level"], before["level"])
        self.assertEqual(after["play_mode"], before["play_mode"])
        for pid in changed:
            spec = self.p[pid].spec
            k = pid.split(".", 1)[1]
            if not spec.stepped:
                self.assertLessEqual(abs(self.pre._norm(spec, after[k]) - self.pre._norm(spec, before[k])), 0.2001)
            self.assertTrue(spec.min <= after[k] <= spec.max)
        self.pre.dice("chip", 0.2, seed=3)
        self.app.history.undo()
        self.assertEqual(self.values(), after)                       # one step
        self.app.history.undo()
        self.assertEqual(self.values(), before)
        self.p.set("chip.crunch", 0.5)
        self.pre.dice("chip", 0.0, seed=1)
        self.assertEqual(self.p["chip.crunch"].value, 0.5)            # amount 0: nothing moves

    def test_morph(self):
        a, b = "Tracker kick", "Tracker hat"
        va = self.pre.find("chip", a).read()["values"]
        vb = self.pre.find("chip", b).read()["values"]
        self.pre.morph("chip", a, b, 0.0)
        self.assertAlmostEqual(self.p["chip.env_decay"].value, va["env_decay"], places=3)
        self.pre.morph("chip", a, b, 1.0)
        self.assertAlmostEqual(self.p["chip.env_decay"].value, vb["env_decay"], places=3)
        self.pre.morph("chip", a, b, 0.5)
        mid = self.p["chip.env_decay"].value                          # a log control: the geometric middle
        self.assertAlmostEqual(mid, (va["env_decay"] * vb["env_decay"]) ** 0.5, delta=1.0)
        self.assertEqual(self.p["chip.wave"].value, vb["wave"])       # stepped: B from half way
        self.pre.morph("chip", a, b, 0.49)
        self.assertEqual(self.p["chip.wave"].value, va["wave"])
        with self.assertRaises(KeyError):
            self.pre.morph("chip", "nope", b, 0.5)

    def test_view(self):
        self.app.push(Screen(SoundLab("chip")))
        self.draw()
        top = self.app.top

        def a_on(fid):
            top.focus(fid)
            top.dispatch(InputEvent("A", "press"), lambda b: False)
            top.dispatch(InputEvent("A", "release"), lambda b: False)
            self.draw()

        a_on("lab:a")
        before = self.values()
        a_on("lab:dice")
        self.assertNotEqual(self.values(), before)
        a_on("lab:b")
        dice = self.values()
        top.focus("lab:morph")
        for _ in range(20):                                           # to B and past it: clamped
            top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
            self.draw()
        self.assertAlmostEqual(self.values()["sweep_time"], dice["sweep_time"], places=3)
        for _ in range(20):
            top.dispatch(InputEvent("LEFT", "press"), lambda b: b == "A")
            self.draw()
        self.assertAlmostEqual(self.values()["sweep_time"], before["sweep_time"], places=3)


if __name__ == "__main__":
    unittest.main()
