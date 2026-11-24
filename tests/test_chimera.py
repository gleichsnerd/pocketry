"""CHIMERA (libpk_chimera), measured: the voice module in tune for each body,
silent before and after, the last key held winning and letting go going
back, the vowels sounding apart and MORPH between them, NASAL changing it;
speaking and singing into samples, a mismatched song refused, and the
service putting speech into a sampler slot and onto the tape. Skipped
where the library is not built (it needs cargo).
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Audio, Engine, ParamStore  # noqa: E402
from pocketry.audio.host import speech  # noqa: E402
from pocketry.core.app import App  # noqa: E402
from test_string import cents, peak_hz, rms  # noqa: E402

SR = 48000


def bright(x, fc=1500.0):
    """How much of the sound is above `fc`: a vowel's front (F2) shows here."""
    k = math.exp(-2 * math.pi * fc / SR)
    lp = hi = total = 0.0
    for v in x:
        lp = v + (lp - v) * k
        hi += (v - lp) ** 2
        total += v * v
    return hi / max(total, 1e-12)


@unittest.skipUnless(speech.available(), "libpk_chimera is not built")
class VoiceModule(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_chimera")
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add("voice", "v"))

    def tearDown(self):
        self.e.close()

    def left(self, n):
        out = array.array("f")
        for at in range(0, n, 1024):
            k = min(1024, n - at)
            buf = (C.c_float * (2 * k))()
            self.e.render_multi(buf, k, 2)
            out.extend(array.array("f", bytes(buf))[0::2])
        return out

    def test_lighter_rates(self):
        self.addCleanup(speech.set_rate, "auto")
        for name in ("half", "third"):
            speech.set_rate(name)
            self.assertEqual(speech.rate(48000), name)
            e = Engine(SR, 1024)
            self.addCleanup(e.close)
            e.load_plugin("pk_chimera")
            p = ParamStore(e)
            p.register_slot(e.add("voice", "lite"))
            p.set("lite.vibrato", 0.0)
            e.note_on(57, 0.9)
            out = array.array("f")
            for _ in range(SR // 1000):
                buf = (C.c_float * 2000)()
                e.render_multi(buf, 1000, 2)
                out.extend(array.array("f", bytes(buf))[0::2])
            x = out[SR // 2:]
            self.assertLess(abs(cents(peak_hz(x, 200.0, 240.0), 220.0)), 15, name)
            self.assertGreater(rms(x), 0.01, name)
            self.assertLess(bright(x, 15000.0), 0.002, name)   # no mirror images above the low band
        self.assertEqual(speech.rate(22050), "full")              # never below 16 kHz: 22050 stays full
        speech.set_rate("full")
        self.assertEqual(speech.rate(48000), "full")
        with tempfile.TemporaryDirectory() as d:
            app = App("Test", Path(d) / "app")
            audio = Audio(app, backend="null")
            audio.chimera_rate = "third"                           # a setting, applied at once
            self.assertEqual(speech.rate(48000), "third")
            speech.set_rate("full")
            audio.load_plugin("pk_chimera")                        # and whenever the plugin loads
            self.assertEqual(speech.rate(48000), "third")
            with self.assertRaises(ValueError):
                audio.chimera_rate = "quarter"
            audio.close()
            app.close()  # its log file too: Windows won't delete an open file

    def test_listed(self):
        ids = [p.id for p in self.e.modules["voice"].params]
        self.assertEqual(ids[:5], ["vowel_a", "vowel_b", "morph", "nasal", "body"])
        self.assertTrue(self.e.modules["voice"].accepts_notes)

    def test_in_tune_for_each_body_and_silent_around(self):
        self.assertLess(rms(self.left(4800)), 1e-6)
        for body, note, hz in ((0, 45, 110.0), (1, 57, 220.0), (2, 64, 329.63)):
            self.p.set("v.body", body)
            self.p.set("v.vibrato", 0.0)
            self.e.note_on(note, 0.9)
            x = self.left(SR)[SR // 2:]
            self.assertLess(abs(cents(peak_hz(x, hz * 0.9, hz * 1.1), hz)), 15, body)
            self.e.note_off(note)
            self.left(SR // 2)
            self.assertLess(rms(self.left(4800)), 1e-4, body)

    def test_last_key_wins_and_letting_go_returns(self):
        self.p.set("v.vibrato", 0.0)
        self.p.set("v.glide", 5.0)
        self.e.note_on(57, 0.9)
        self.left(SR // 2)
        self.e.note_on(64, 0.9)
        x = self.left(SR // 2)[SR // 4:]
        self.assertLess(abs(cents(peak_hz(x, 300, 360), 329.63)), 15)
        self.e.note_off(64)
        y = self.left(SR // 2)[SR // 4:]
        self.assertLess(abs(cents(peak_hz(y, 200, 240), 220.0)), 15)

    def test_vowels_morph_and_nasal(self):
        self.p.set("v.vibrato", 0.0)
        self.p.set("v.vowel_b", 8)                                  # OO
        self.e.note_on(50, 0.9)
        found = {}
        for name, a, m in (("AH", 4, 0.0), ("EE", 0, 0.0), ("OO", 4, 1.0), ("AH-OO", 4, 0.5)):
            self.p.set("v.vowel_a", a)
            self.p.set("v.morph", m)
            self.left(SR // 2)
            found[name] = bright(self.left(SR // 4))
        self.assertGreater(found["AH"], 2 * found["OO"])            # open and front against round and back
        self.assertGreater(found["EE"], 1.15 * found["OO"])
        self.assertTrue(found["OO"] < found["AH-OO"] < found["AH"])  # MORPH goes between
        self.p.set("v.morph", 0.0)
        self.left(SR // 2)
        plain = bright(self.left(SR // 4))
        self.p.set("v.nasal", 1.0)
        self.left(SR // 2)
        self.assertGreater(abs(bright(self.left(SR // 4)) - plain), 0.05 * plain)


@unittest.skipUnless(speech.available(), "libpk_chimera is not built")
class Speaking(unittest.TestCase):
    def test_say_and_sing(self):
        s = speech.say("Hello there.", "female")
        self.assertGreater(s.seconds, 0.6)
        self.assertGreater(rms(s.data[:s.frames]), 0.01)
        self.assertLessEqual(max(abs(v) for v in s.data[:s.frames]), 0.951)
        notes = [(60, 1), (62, 1), (0, 1), (64, 2)]
        song = speech.sing("la la la", notes, bpm=120)
        self.assertAlmostEqual(song.seconds, 5 * 0.5 + 0.6, delta=0.5)   # five beats at 120, the tails
        with self.assertRaises(ValueError):
            speech.sing("la la", notes, bpm=120)                        # two syllables, three notes

    def test_into_a_slot_and_onto_the_tape(self):
        with tempfile.TemporaryDirectory() as d:
            app = App("Test", Path(d) / "app")
            audio = Audio(app, backend="null")
            audio.load_plugin("pk_sampler")
            audio.add("sampler", "said")
            s = audio.speak("said", "One two.", background=False)
            self.assertIs(audio.samples["said"], s)
            self.assertTrue(Path(s.path).exists() and Path(s.path).name.startswith("SAY One two"))
            tape = audio.add_tape(0, minutes=0.2)
            tape.put(s, 1, 0.5)
            got = tape.read(1, 0.5, 0.5 + s.seconds)
            self.assertAlmostEqual(max(got), max(s.data[:s.frames]), places=5)
            self.assertEqual(max(abs(v) for v in tape.read(1, 0.0, 0.49)), 0.0)
            self.assertIn("Speak into (said)", [label for label, _ in audio._menu_items()])
            app.close()


@unittest.skipUnless(speech.available(), "libpk_chimera is not built")
class CrittersAndMouth(unittest.TestCase):
    def rig(self, module, **kw):
        e = Engine(SR, 1024)
        e.load_plugin("pk_chimera")
        p = ParamStore(e)
        slot = e.add(module, "m")
        p.register_slot(slot)
        for k, v in kw.items():
            p.set(f"m.{k}", v)
        self.addCleanup(e.close)
        return e, p, slot

    def left(self, e, n):
        out = array.array("f")
        for at in range(0, n, 1024):
            k = min(1024, n - at)
            buf = (C.c_float * (2 * k))()
            e.render_multi(buf, k, 2)
            out.extend(array.array("f", bytes(buf))[0::2])
        return out

    def test_every_creature_calls(self):
        for species, name in enumerate(speech.CRITTERS):
            e, p, slot = self.rig("critter", species=species)
            self.assertLess(rms(self.left(e, 4800)), 1e-4, name)                # quiet until a key
            self.assertTrue(speech.call_name(species, 0), name)
            e.note_on(60, 0.9)
            x = self.left(e, SR)
            self.assertGreater(rms(x), 0.005, name)
            self.assertLessEqual(max(abs(v) for v in x), 1.0, name)
            self.assertEqual(e.readout(slot.index, 0), float(species))
            self.assertGreaterEqual(e.readout(slot.index, 3), 1.0)               # it counted the call
        self.assertEqual(speech.call_name(0, 99), "")
        e, p, slot = self.rig("critter")                                       # one slot, switched between calls
        for species in range(4):
            p.set("m.species", species)
            e.note_on(60, 0.9)
            self.assertGreater(rms(self.left(e, SR // 2)), 0.005, species)
            e.note_off(60)

    def test_mouth_drums_and_hum(self):
        e, p, slot = self.rig("mouth")
        takes = []
        for key in (36, 37, 39):                                               # kick, hi-hat, snare
            e.note_on(key, 1.0)
            x = self.left(e, SR // 3)
            e.note_off(key)
            self.left(e, SR // 4)
            self.assertGreater(rms(x), 0.003, key)
            takes.append(x)
        kick, hat = takes[0], takes[1]
        self.assertGreater(bright(hat, 4000.0), 2 * bright(kick, 4000.0))      # the hat hisses, the kick thumps
        e.note_on(57, 0.9)                                    # above HUM FROM: a short hummed A, like the hits
        y = self.left(e, SR // 4)[SR // 8:]
        self.assertLess(abs(cents(peak_hz(y, 190, 250), 220.0)), 50)
        self.assertGreaterEqual(e.readout(slot.index, 2), 0.0)                 # a voice id: VoiceHead can draw it


if __name__ == "__main__":
    unittest.main()
