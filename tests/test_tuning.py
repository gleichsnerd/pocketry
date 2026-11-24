"""Tunings and per-note expression. Scala files read (cents, ratios,
comments, the period), keyboard maps (unmapped keys, the reference pitch),
the built-in tunings; engines playing tuned keys (poly, FM, OSC, STRING),
a reset keeping the tuning; one note bent on its own; SLIDE in the mod
matrix; Audio's set_tuning with undo and the project; MPE from MIDI.
python3 -m unittest discover -s tests -v
"""
import math
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import TuningView  # noqa: E402
from pocketry.audio.host.midi import MidiMessage  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen  # noqa: E402
from pocketry.audio.host.native import MOD_SOURCES  # noqa: E402
from pocketry.audio.host.tuning import FACTORY, Mapping, Tuning, resolve  # noqa: E402
from test_engines import Synth  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import SR, magnitude, peak_hz  # noqa: E402


def key_hz(offsets, k):
    return 440.0 * 2 ** ((k + offsets[k] - 69) / 12)


SCL = """! test.scl
!
A small scale
 4
!
 200.0
 5/4   the third
 3/2
 2
"""


class Scala(unittest.TestCase):
    def test_read(self):
        t = Tuning.scl(SCL)
        self.assertEqual(t.name, "A small scale")
        self.assertEqual(t.size, 4)
        self.assertAlmostEqual(t.degrees[1], 386.3137, places=3)
        self.assertAlmostEqual(t.period, 1200.0)
        self.assertAlmostEqual(t.degree_cents(4), 1200.0)
        self.assertAlmostEqual(t.degree_cents(-1), 1200.0 * math.log2(1.5) - 1200.0)
        for bad in ("only a name", "x\n 3\n 100.0\n", "x\n two\n", "x\n 1\n -3/2\n"):
            with self.assertRaises(ValueError):
                Tuning.scl(bad)

    def test_default_mapping_pins_a4(self):
        off = Tuning.scl(SCL).offsets(root=60)
        self.assertAlmostEqual(key_hz(off, 69), 440.0, places=3)
        c = key_hz(off, 60)
        self.assertAlmostEqual(key_hz(off, 62) / c, 1.25, places=4)    # degree 2: 5/4
        self.assertAlmostEqual(key_hz(off, 64) / c, 2.0, places=4)     # four keys to the period
        self.assertAlmostEqual(key_hz(off, 59) / c, 0.75, places=4)

    def test_kbm(self):
        kbm = Mapping.kbm("""! a white-keys-only map
 12
 0
 127
 60
 60
 261.0
 4
 0
 x
 1
 x
 2
 3
 x
 x
 x
 x
 x
 x
""")
        t = Tuning.scl(SCL)
        t.kbm = kbm
        off = t.offsets()
        self.assertAlmostEqual(key_hz(off, 60), 261.0, places=3)
        self.assertAlmostEqual(key_hz(off, 64) / 261.0, 1.25, places=4)
        self.assertAlmostEqual(key_hz(off, 72) / 261.0, 2.0, places=4)
        self.assertEqual(off[61], 0.0)                                   # unmapped: left equal
        with self.assertRaises(ValueError):
            Mapping.kbm("3\n0\n")

    def test_factory(self):
        self.assertIsNone(resolve("EQUAL"))
        for name in FACTORY[1:]:
            off = resolve(name).offsets()
            self.assertEqual(len(off), 128, name)
            self.assertAlmostEqual(key_hz(off, 69), 440.0, places=3)
        edo19 = resolve("19-EDO").offsets()
        self.assertAlmostEqual(key_hz(edo19, 79) / key_hz(edo19, 60), 2.0, places=4)
        tri = resolve("TRITAVE").offsets()
        self.assertAlmostEqual(key_hz(tri, 73) / key_hz(tri, 60), 3.0, places=4)
        just = resolve("JUST").offsets()
        self.assertAlmostEqual(key_hz(just, 67) / key_hz(just, 60), 1.5, places=5)
        t = resolve("MEANTONE")
        self.assertEqual(Tuning.from_dict(t.to_dict()).degrees, t.degrees)
        with self.assertRaises(ValueError):
            resolve("NOPE")


class Engines(unittest.TestCase):
    def synth(self, module, **kw):
        s = Synth(module, **kw)
        self.addCleanup(s.close)
        return s

    def quarter_sharp_c(self):
        off = [0.0] * 128
        off[60] = 0.5
        return off

    def test_every_kind_of_engine_follows(self):
        want = 440 * 2 ** ((60.5 - 69) / 12)                        # 269.3 Hz
        for module, kw in (("pulse", dict(second=0.0, modulation=0.0, filter=16000.0)), ("osc", {}),
                           ("fm", dict(amount=0.0)), ("string", {})):
            s = self.synth(module, **kw)
            s.e.set_tuning(s.slot.index, self.quarter_sharp_c())
            s.e.note_on(60)
            x = s.left(SR // 2)[4800:]
            self.assertAlmostEqual(peak_hz(x, 250, 290), want, delta=1.5, msg=module)
            s.e.set_tuning(s.slot.index, None)
            s.e.note_off(60)
            s.left(SR // 2)
            s.e.note_on(60)
            x = s.left(SR // 2)[4800:]
            self.assertAlmostEqual(peak_hz(x, 250, 290), 261.6, delta=1.5, msg=module)

    def test_reset_keeps_the_tuning(self):
        s = self.synth("pulse", second=0.0, modulation=0.0, filter=16000.0)
        s.e.set_tuning(s.slot.index, self.quarter_sharp_c())
        s.left(1024)
        s.e.reset()
        s.e.note_on(60)
        x = s.left(SR // 2)[4800:]
        self.assertAlmostEqual(peak_hz(x, 250, 290), 269.3, delta=1.5)
        with self.assertRaises(ValueError):
            s.e.set_tuning(s.slot.index, [0.0] * 12)

    def test_one_note_bent_alone(self):
        for module in ("pulse", "fm"):
            s = self.synth(module, **({"second": 0.0, "modulation": 0.0, "filter": 16000.0}
                                      if module == "pulse" else {"amount": 0.0}))
            s.e.note_on(60)
            s.e.note_on(64)
            s.left(4800)
            s.e.note_bend(64, 2.0)                                    # E up to F#
            x = s.left(SR // 2)[2400:]
            self.assertGreater(magnitude(x, 261.6), 0.3 * magnitude(x, 370.0), module)   # C stays
            self.assertGreater(magnitude(x, 370.0), 10 * magnitude(x, 329.6), module)    # E moved
            s.e.note_off(64)
            s.e.note_on(64)                                           # a new note starts unbent
            x = s.left(SR // 2)[4800:]
            self.assertGreater(magnitude(x, 329.6), 10 * magnitude(x, 370.0), module)


class Service(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.add("osc", "lead")
        self.tuned = []
        eng = self.audio.engine
        real = eng.set_tuning
        eng.set_tuning = lambda i, off=None: (self.tuned.append(off), real(i, off))[1]

    def test_set_undo_project_readd(self):
        a = self.audio
        a.set_tuning("lead", "JUST", root=57)
        self.assertEqual(a.tuning_name("lead"), "JUST")
        self.assertAlmostEqual(key_hz(self.tuned[-1], 64) / key_hz(self.tuned[-1], 57), 1.5, places=5)
        a.set_tuning("lead", None)
        self.assertIsNone(self.tuned[-1])
        self.assertEqual(a.tuning_name("lead"), "EQUAL")
        self.app.history.undo()
        self.assertEqual(a.tuning_name("lead"), "JUST")
        stored = a._dump_tunings()
        self.assertEqual(stored["lead"]["root"], 57)
        a._load_tunings({})
        self.assertEqual(a.tunings, {})
        self.assertIsNone(self.tuned[-1])
        a._load_tunings(stored)
        self.assertAlmostEqual(key_hz(self.tuned[-1], 64) / key_hz(self.tuned[-1], 57), 1.5, places=5)
        a._load_tunings({"lead": {"scl": "broken"}, "gone": stored["lead"]})   # bad and unknown: skipped
        path = self.dir / "small.scl"
        path.write_text(SCL)
        a.set_tuning("lead", str(path))
        self.assertEqual(a.tuning_name("lead"), "small")

    def test_slide_is_a_mod_source(self):
        self.assertEqual(MOD_SOURCES[-1], "SLIDE")
        idx = self.audio.engine.slot("lead").index
        self.audio.note_on(60, 0.8, slot="lead")
        self.audio.note_slide(60, 0.7, slot="lead")
        self.audio.engine.render_f32((__import__("ctypes").c_float * 512)(), 256)
        self.assertAlmostEqual(self.audio.engine.mod_source(idx, MOD_SOURCES.index("SLIDE")), 0.7, places=5)

    def test_mpe_from_midi(self):
        a = self.audio
        sent = []
        eng = a.engine
        eng.note_bend = lambda n, s, **w: sent.append(("bend", n, round(s, 3)))
        eng.pressure = lambda v, n=-1, **w: sent.append(("press", n, round(v, 3)))
        eng.slide = lambda n, v, **w: sent.append(("slide", n, round(v, 3)))
        eng.bend = lambda s, **w: sent.append(("all", round(s, 3)))
        a.mpe = True
        a._midi_note(MidiMessage("bend", 2, 0, 96))                    # before the note: kept for it
        a._midi_note(MidiMessage("note_on", 2, 60, 100))
        a._midi_note(MidiMessage("note_on", 3, 64, 100))
        a._midi_note(MidiMessage("bend", 3, 0, 32))                    # -32 * 128 / 8192 * 48 = -24
        a._midi_note(MidiMessage("chan_at", 3, 64, 0))
        a._midi_note(MidiMessage("cc", 2, 74, 127))
        a._midi_note(MidiMessage("bend", 0, 0, 96))                    # the instrument's channel: everyone
        self.assertEqual(sent, [("bend", 60, 24.0), ("bend", 64, -24.0), ("press", 64, 0.504),
                                ("slide", 60, 1.0), ("all", 1.0)])
        a._midi_note(MidiMessage("note_off", 3, 64, 0))
        a._midi_note(MidiMessage("bend", 3, 0, 64))                    # no note on the channel now
        self.assertEqual(len(sent), 5)
        a.set_scale_lock(0, "MAJOR", "SNAP")                           # bends follow the note a key played
        a._midi_note(MidiMessage("note_on", 4, 61, 100))
        a._midi_note(MidiMessage("bend", 4, 0, 72))
        self.assertEqual(sent[-1], ("bend", 60, 6.0))
        a.mpe = False
        a._midi_note(MidiMessage("bend", 4, 0, 72))
        self.assertEqual(sent[-1], ("all", 0.25))

    def test_view_by_buttons(self):
        a = self.audio
        self.app.push(Screen(TuningView("lead")))
        self.draw()

        def turn(fid, button="RIGHT"):
            self.app.top.focus(fid)
            self.app.top.dispatch(InputEvent(button, "press"), lambda b: b == "A")
            self.draw()

        turn("tune:name")
        self.assertEqual(a.tuning_name("lead"), "JUST")
        turn("tune:root")
        self.assertEqual(a.tunings["lead"][1], 61)
        turn("tune:name", "LEFT")
        self.assertEqual(a.tuning_name("lead"), "EQUAL")
        turn("tune:mpe")
        self.assertTrue(a.mpe)
        self.assertTrue(self.app.settings["midi.mpe"])


if __name__ == "__main__":
    unittest.main()
