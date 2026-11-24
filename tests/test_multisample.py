"""The multisampler: roots from file names (sharps, flats, octaves, MIDI
numbers) and from pitch, keys shared half way between roots, velocity
layers by dynamic and by name order; each key playing its zone in tune
(measured), velocity choosing the layer, a bad buffer refused, silence with
no zones; kept with a project; and the zone view lighting what plays.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import MultiSampleView, Zone, root_from_name  # noqa: E402
from pocketry.audio.host.multisample import map_zones  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import cents, peak_hz, rms  # noqa: E402

SR = 48000


def write_tone(path, hz, seconds=1.0, amp=0.5, sr=SR):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(array.array("h", [int(amp * 32000 * math.sin(2 * math.pi * hz * i / sr))
                                        for i in range(int(seconds * sr))]).tobytes())


def hz_of(note):
    return 440.0 * 2 ** ((note - 69) / 12)


class Mapping(unittest.TestCase):
    def test_names(self):
        for name, want in (("Piano C4.wav", 60), ("pad_C#3.wav", 49), ("str Db3.flac", 49), ("bass A1 ff.wav", 33),
                           ("vox_60.wav", 60), ("kit-B-1.wav", 11), ("hello.wav", None)):
            self.assertEqual(root_from_name(name), want, name)

    def test_keys_and_layers(self):
        zones = map_zones([Zone("c4 ff.wav", 60), Zone("c4 pp.wav", 60), Zone("g4 v1.wav", 67), Zone("c3.wav", 48)])
        self.assertEqual([(z.root, z.lo, z.hi) for z in zones],
                         [(48, 0, 54), (60, 55, 60), (60, 55, 60), (67, 61, 127)][:1] + [(60, 55, 63)] * 2 + [(67, 64, 127)])
        c4 = [z for z in zones if z.root == 60]
        self.assertEqual([Path(z.path).stem for z in c4], ["c4 pp", "c4 ff"])     # softest first
        self.assertEqual((c4[0].vlo, c4[1].vhi), (0.0, 1.0))
        self.assertLess(c4[0].vhi, c4[1].vlo)


class Playing(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_multi")
        self.audio.add("multi", "m")
        self.idx = self.audio.engine.slot("m").index
        self.tmp = Path(tempfile.mkdtemp())

    def left(self, n):
        buf = (C.c_float * (2 * n))()
        self.audio.engine.render_f32(buf, n)
        return array.array("f", bytes(buf))[0::2]

    def play(self, note, vel=0.9):
        self.audio.engine.note_on(note, vel, slot=self.idx)
        x = self.left(SR // 2)[SR // 10:]
        self.audio.engine.note_off(note, slot=self.idx)
        self.left(SR // 2)
        return x

    def test_silent_without_zones_and_bad_buffer_refused(self):
        self.assertLess(rms(self.play(60)), 1e-6)
        bad = (C.c_float * 4)(1.0, 2.0, 3.0, 4.0)
        with self.assertRaises(Exception):
            self.audio.engine.load_sample(self.idx, bad, 4, SR)

    def test_each_key_plays_its_zone_in_tune(self):
        for note in (48, 60, 72):                                   # a "sampled instrument": three recordings
            write_tone(self.tmp / f"tone {['C3', 'C4', 'C5'][(note - 48) // 12]}.wav", hz_of(note), sr=44100)
        zones = self.audio.load_multisample("m", self.tmp)
        self.assertEqual([z.root for z in zones], [48, 60, 72])
        for note in (45, 52, 57, 64, 69, 76):
            x = self.play(note)
            f = peak_hz(x, hz_of(note) * 0.9, hz_of(note) * 1.1)
            self.assertLess(abs(cents(f, hz_of(note))), 5, note)
            want = min(range(3), key=lambda k: abs([48, 60, 72][k] - note))
            self.assertEqual(int(self.audio.engine.readout(self.idx, 1)), want, note)

    def test_velocity_picks_the_layer_and_pitch_finds_a_root(self):
        write_tone(self.tmp / "hit pp.wav", hz_of(57), amp=0.1)
        write_tone(self.tmp / "hit ff.wav", hz_of(57), amp=0.8)
        write_tone(self.tmp / "unnamed.wav", hz_of(69))             # no note in the name: found by its pitch
        zones = self.audio.load_multisample("m", sorted(str(p) for p in self.tmp.iterdir()))
        self.assertEqual(sorted(z.root for z in zones), [57, 57, 69])
        self.audio.params.set("m.velocity", 0.0)                     # level not scaled: only the layer changes
        soft, loud = rms(self.play(57, 0.2)), rms(self.play(57, 0.95))
        self.assertGreater(loud, 4 * soft)

    def test_kept_with_the_project(self):
        write_tone(self.tmp / "bell C4.wav", hz_of(60))
        self.audio.load_multisample("m", self.tmp)
        stored = self.audio._dump_multisamples()
        self.audio.multisamples.clear()
        self.audio._load_multisamples(stored)
        self.assertEqual([z.root for z in self.audio.multisamples["m"]], [60])
        self.assertGreater(rms(self.play(64)), 0.05)

    def test_view_lights_the_zone(self):
        for note in (48, 72):
            write_tone(self.tmp / f"t{note}.wav", hz_of(note))
        self.audio.load_multisample("m", self.tmp)
        self.app.push(Screen(MultiSampleView("m")))
        self.draw()
        before = self.app.top.stats.get("painted", 0)
        self.play(70)
        self.draw()
        self.assertGreater(self.app.top.stats.get("painted", 0), before)


if __name__ == "__main__":
    unittest.main()
