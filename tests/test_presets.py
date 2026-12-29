"""Presets: every factory preset loads into its module and changes the
sound's controls; saving, listing yours after the factory ones, loading as
one undo step into a differently named slot, a mismatched module refused,
wavedraw's drawings kept, deleting to the trash (factory ones refused); and
the browser by buttons, every frame equal to a full redraw.
python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import PresetBrowser  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from pocketry.prismo.service import Prismo  # noqa: E402
from test_screens import PrismoCase  # noqa: E402


FACTORY = Prismo.presets


class PresetTests(PrismoCase):
    def add(self, module, key):
        self.audio.need(module)
        self.audio.add(module, key)

    def test_every_factory_preset_loads(self):
        mods = sorted(p.name for p in FACTORY.iterdir() if p.is_dir())
        self.assertGreaterEqual(len(mods), 10)
        for module in mods:
            self.add(module, f"x{module}")
            presets = self.audio.presets.list(module)
            self.assertGreaterEqual(len(presets), 2, module)
            for p in presets:
                self.assertTrue(p.factory)
                self.assertEqual(self.audio.presets.load(f"x{module}", p), [], f"{module}/{p.name}")
                want = p.read()["values"]
                got = {k: self.audio.params[f"x{module}.{k}"].value for k in want}
                self.assertEqual(got, {k: float(v) for k, v in want.items()}, f"{module}/{p.name}")

    def test_save_list_load_undo_delete(self):
        self.add("chip", "lead")
        self.add("chip", "other")
        pr, prm = self.audio.presets, self.audio.params
        prm.set("lead.crunch", 0.9)
        prm.set("lead.wave", 4)
        made = pr.save("lead", "My: noise/ish")
        self.assertEqual(made.name, "My noiseish")                          # a safe file name
        self.assertEqual([p.factory for p in pr.list("chip")][-1], False)   # yours after the factory ones
        self.assertEqual(json.loads(made.path.read_text())["module"], "chip")
        before = prm["other.crunch"].value
        pr.load("other", "my noiseish")                                     # by name, any case, any slot
        self.assertEqual((prm["other.crunch"].value, prm["other.wave"].value), (0.9, 4.0))
        self.app.history.undo()                                             # one step puts it all back
        self.assertEqual(prm["other.crunch"].value, before)
        self.assertEqual(pr.next_name("lead"), "Chip 1")
        pr.delete(made)
        self.assertFalse(made.path.exists())
        with self.assertRaises(PermissionError):
            pr.delete(pr.list("chip")[0])
        self.add("organ", "org")
        with self.assertRaises(ValueError):
            pr.load("org", pr.save("lead", "Chip only"))

    def test_wavedraw_keeps_its_drawings(self):
        self.add("wavedraw", "wd")
        d = self.audio.drawings("wd")
        d.shape(0, "noise")
        saved = list(d.waves[0])
        p = self.audio.presets.save("wd", "Grit")
        d.shape(0, "sine")
        self.audio.presets.load("wd", p)
        self.assertEqual(d.waves[0], saved)

    def test_a_damaged_preset_says_so(self):
        self.add("struck", "bars")
        folder = self.audio.presets.dir / "struck"
        folder.mkdir(parents=True, exist_ok=True)
        for k, text in enumerate(("{half", "[1, 2]")):
            (folder / f"0 broken {k}.json").write_text(text)
        self.app.push(Screen(PresetBrowser("bars")))
        self.draw()
        self.app.top.focus("presets")
        names = [p.name for p in self.audio.presets.list("struck")]
        for k in range(2):
            i = names.index(f"0 broken {k}")
            for _ in range(i if k == 0 else 1):
                self.press("DOWN")
            self.app.toast("")
            self.press("A")
            self.assertIn("Cannot load", self.app._toast[0])
        (folder / "0 broken 1.json").unlink()                    # gone from under the list
        self.press("X")
        self.assertIn("Cannot delete", self.app._toast[0])

    def test_browser_by_buttons(self):
        self.add("struck", "bars")
        self.app.push(Screen(PresetBrowser("bars")))
        self.draw()
        self.app.top.focus("presets")
        self.press("DOWN")
        self.press("A")                                                    # the second: Marimba (alphabetical)
        names = [p.name for p in self.audio.presets.list("struck")]
        want = json.loads((FACTORY / "struck" / f"{names[1]}.json").read_text())["values"]["material"]
        self.assertEqual(self.audio.params["bars.material"].value, want)
        self.press("SELECT")
        self.assertIn("Struck 1", [p.name for p in self.audio.presets.list("struck")])
        self.press("X")                                                    # the new one is chosen: deleted
        self.assertNotIn("Struck 1", [p.name for p in self.audio.presets.list("struck")])

    def press(self, button):
        self.app.top.dispatch(InputEvent(button, "press"), lambda b: False)
        self.draw()


if __name__ == "__main__":
    unittest.main()
