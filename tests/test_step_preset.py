"""A preset on a step: the step plays with that preset's sound and the
knobs come back after it, the step's own locks win over the preset's
values, an unknown preset plays as the knobs are, saved with the step,
undone; and the step screen choosing one by buttons.
python3 -m unittest discover -s tests -v
"""
import ctypes as C
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Music, StepPreset  # noqa: E402
from pocketry.audio.sequencing.sequencer import Step  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import PrismoCase  # noqa: E402


class StepPresetTests(PrismoCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_prismo_instruments")
        self.audio.add("struck", "bars")
        self.music = Music(self.app, bpm=120.0)
        self.track = self.music.add_track("bars", slot="bars", note=72)
        self.p = self.audio.params
        self.p.set("bars.material", 0.0)

    def tearDown(self):
        self.music.close()
        super().tearDown()

    def material_at(self, frames):
        """Play from the top and read MATERIAL as the engine has it after `frames`."""
        e = self.audio.engine
        end = e.frames + frames
        while e.frames < end:
            self.music.sequencer.advance(e.frames + 512)
            buf = (C.c_float * 1024)()
            e.render_f32(buf, 512)
        return round(self.p["bars.material"].live(), 3)

    def test_the_step_plays_the_preset_and_the_knobs_come_back(self):
        self.track.set(1, 72)
        self.music.set_step_preset(self.track, 1, "Glass bell")
        self.track.steps[1].locks = {"bars.size": 0.2}
        self.music.play()
        self.assertEqual(self.material_at(3000), 0.0)                 # step 1: as the knobs are
        self.assertEqual(self.material_at(6000), 1.0)                 # step 2: glass
        self.assertAlmostEqual(self.p["bars.size"].live(), 0.2, places=2)   # its own lock wins
        self.assertEqual(self.material_at(6000), 0.0)                 # step 3: back
        self.music.stop()

    def test_a_bounce_has_it_too(self):
        self.track.set(0, 72)
        plain = Path(self.music.bounce(self.app.user_dir / "plain.wav", bars=1, tail=0.0)[0]).read_bytes()
        self.music.set_step_preset(self.track, 0, "Glass bell")
        glass = Path(self.music.bounce(self.app.user_dir / "glass.wav", bars=1, tail=0.0)[0]).read_bytes()
        self.assertNotEqual(plain, glass)

    def test_unknown_saved_undone(self):
        self.track.set(0, 72)
        self.track.history = self.app.history
        self.music.set_step_preset(self.track, 0, "No such sound")
        self.music.play()
        self.assertEqual(self.material_at(3000), 0.0)
        self.music.stop()
        d = self.track.steps[0].to_dict()
        self.assertEqual(Step.from_dict(d).preset, "No such sound")
        self.app.history.undo()
        self.assertEqual(self.track.steps[0].preset, "")

    def test_choosing_by_buttons(self):
        self.track.set(2, 72)
        self.app.push(Screen(StepPreset(self.track, 2)))
        self.draw()
        self.app.top.focus("step:preset")
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)
        self.draw()
        self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)   # the first: Glass bell
        self.draw()
        self.assertEqual(self.track.steps[2].preset, "Glass bell")
        self.app.top.dispatch(InputEvent("X", "press"), lambda b: False)
        self.draw()
        self.assertEqual(self.track.steps[2].preset, "")


if __name__ == "__main__":
    unittest.main()
