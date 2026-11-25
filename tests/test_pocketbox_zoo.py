"""Pocketbox's ZOO track: ENGINE switches what the track plays (by buttons),
the page shows that engine's face and knobs, Z.ENV follows it, the chosen
engine sounds through the channel's time effects, and the choice is kept
in a project.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Audio, Music, ParamPages  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from test_music import import_example  # noqa: E402
from test_string import rms  # noqa: E402

SR = 48000


class ZooTrack(unittest.TestCase):
    def setUp(self):
        self.pb = pb = import_example("pocketbox")
        self._tmp = tempfile.TemporaryDirectory()
        self.app = App("Pocketbox", Path(self._tmp.name))
        self.audio = Audio(self.app, backend="null")
        mixer = self.audio.mixer
        pb.build(self.audio.engine, self.audio.params,
                 lambda place, name: mixer.channel(place, name) if isinstance(place, int) else mixer.bus(place, name))
        self.music = Music(self.app, bpm=104.0)
        pb.tracks(self.music)
        self.zoo = self.music.sequencer.track("zoo")
        self.app.push(ParamPages([("ZOO", pb.ZooView(), ""), ("Z.ENV", pb.ZooEnvelope(), "")]))
        self.draw()

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def draw(self):
        self.app._draw(0.0)

    def press(self, button, held=()):
        self.app.top.dispatch(InputEvent(button, "press"), lambda b: b in held)
        self.draw()

    def has(self, fid):
        self.app.top.focus(fid)
        self.draw()
        node = self.app.top.focused()
        return node is not None and node.fid == fid

    def left(self, frames):
        buf = (C.c_float * (2 * frames))()
        self.audio.engine.render_f32(buf, frames)
        return array.array("f", bytes(buf))[0::2]

    def test_engine_knob_switches_the_track(self):
        names = [m for m, _f in self.pb.zoo_engines(self.audio)]
        self.assertEqual(names[:9], ["chip", "organ", "struck", "wavetable", "tube", "bowed", "wavedraw", "goose", "frogs"])
        self.app.top.focus("zoo:engine")
        self.press("RIGHT", held=("A",))
        self.assertEqual(self.zoo.slot, "organ")
        self.assertTrue(self.has("param:organ.bar1"))                 # the page now has the organ's knobs
        self.app.top.focus("zoo:engine")
        self.press("LEFT", held=("A",))
        self.press("LEFT", held=("A",))
        self.assertEqual(self.zoo.slot, names[-1])                     # round the end

    def test_the_chosen_engine_sounds_through_the_channel(self):
        p = self.audio.params
        for module in ("organ", "goose", "struck"):
            self.zoo.slot = module
            self.draw()
            idx = self.audio.engine.slot(module).index
            self.audio.engine.note_on(60, 0.9, slot=idx)
            self.assertGreater(rms(self.left(SR // 4)), 0.003, module)
            self.audio.engine.all_notes_off()
            self.left(SR)
        p.set("shimmer.mix", 0.6)                                      # the time effects are on its channel
        self.zoo.slot = "struck"
        self.audio.engine.note_on(72, 0.9, slot=self.audio.engine.slot("struck").index)
        self.left(SR // 10)
        self.audio.engine.all_notes_off()
        self.left(SR)
        self.assertGreater(rms(self.left(SR // 2)), 0.001)              # the shimmer's tail rings on

    def test_the_newer_engines_are_on_it_too(self):
        names = [m for m, _f in self.pb.zoo_engines(self.audio)]
        for m in ("prism", "drone", "brass", "shawm", "carnyx", "pipes", "positive", "gurdy", "harp", "field", "forge"):
            self.assertIn(m, names)
        for module in ("prism", "drone", "harp"):
            self.zoo.slot = module
            self.draw()
            idx = self.audio.engine.slot(module).index
            self.audio.engine.note_on(60, 0.9, slot=idx)
            self.assertGreater(rms(self.left(SR // 2)), 0.002, module)
            self.audio.engine.all_notes_off()
            self.left(SR)
        self.zoo.slot = "prism"                                        # a page's worth of its controls, not 125
        self.draw()
        self.assertTrue(self.has("param:prism.macro1"))
        self.assertFalse(self.has("param:prism.mod16_amount"))

    def test_envelope_page_follows(self):
        self.zoo.slot = "chip"
        self.press("R1")
        self.assertTrue(self.has("param:chip.env_attack"))
        self.zoo.slot = "organ"
        self.draw()
        self.assertTrue(self.has("param:organ.env_attack"))

    def test_kept_in_a_project(self):
        self.zoo.slot = "frogs"
        d = self.music.sequencer.to_dict()
        self.zoo.slot = "chip"
        self.music.sequencer.load_dict(d)
        self.assertEqual(self.music.sequencer.track("zoo").slot, "frogs")


if __name__ == "__main__":
    unittest.main()
