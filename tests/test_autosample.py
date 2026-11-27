"""The autosampler: a slot played across the keys and velocities, cut into
files named by note and layer (each at its note's pitch, louder layers
louder, the silent tail dropped, faded at both ends), loaded into a multi
slot that then plays the frozen sound; the planning and cutting on their
own; refusals; in the background.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import os
import sys
import threading
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio.host.autosample import cut, note_name, peak_db, plan, safe_name  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import SR, peak_hz  # noqa: E402


def left(path):
    with wave.open(str(path), "rb") as w:
        a = array.array("h", w.readframes(w.getnframes()))
    return [x / 32767 for x in a[0::2]]


class Pieces(unittest.TestCase):
    def test_plan_and_names(self):
        p = plan([48, 60], [0.5, 1.0], 1.0, 0.5, 1000)
        self.assertEqual([(c[0], c[2]) for c in p], [(48, 0), (60, 0), (48, 1), (60, 1)])
        self.assertEqual(p[1][3] - p[0][3], 1500)                       # hold + release apart
        self.assertEqual(p[0][4] - p[0][3], 1000)                       # let go after hold
        self.assertEqual(note_name(61), "C#4")
        self.assertEqual(safe_name("Pad: A2 warm!"), "Pad  warm")       # no note-like word left to misread
        self.assertEqual(safe_name("///"), "Sound")

    def test_cut_trims_and_fades(self):
        loud = array.array("h", [10000, -10000] * 2000 + [0, 0] * 3000)
        seg = cut(loud, 0, 5000, 48000)
        self.assertLess(len(seg) // 2, 2000 + 0.011 * 48000)            # the silence went (10 ms kept)
        self.assertEqual(seg[0], 0)                                     # faded in
        self.assertEqual(abs(seg[-1]), 0)                               # and out


class Freeze(AppCase):
    def setUp(self):
        super().setUp()
        for lib in ("pk_pulse", "pk_multi"):
            self.audio.load_plugin(lib)
        self.audio.add("pulse", "lead")
        self.audio.add("multi", "frozen", 1)
        p = self.audio.params
        for k, v in {"second": 0.0, "modulation": 0.0, "filter": 16000.0}.items():
            p.set(f"lead.{k}", v)

    def test_frozen_across_keys_and_layers(self):
        zones = self.audio.autosample("lead", "frozen", notes=(48, 60, 72), velocities=(0.3, 1.0),
                                      hold=0.5, release=0.3, name="Buzz")
        names = [Path(z.path).name for z in zones]
        self.assertEqual(sorted(names), sorted(f"Buzz {n} v{k}.wav" for n in ("C3", "C4", "C5") for k in (1, 2)))
        self.assertEqual(Path(zones[0].path).parent.parent.name, "autosampled")
        for z in zones:
            x = left(z.path)
            self.assertLess(len(x), int(0.85 * SR))                     # no more than hold + release + air
            want = 440 * 2 ** ((z.root - 69) / 12)
            self.assertAlmostEqual(peak_hz(x[2400:SR // 3], want * 0.9, want * 1.1), want, delta=want * 0.01)
        by = {(z.root, z.vlo < 0.5): z for z in zones}
        self.assertGreater(peak_db(Path(by[(60, False)].path)), peak_db(Path(by[(60, True)].path)) + 6)
        self.assertEqual(self.audio.multisamples["frozen"], zones)
        eng = self.audio.engine                                         # the multi plays it back
        self.audio.params.set("lead.level", 0.0)
        eng.note_on(67, 0.9, slot=eng.slot("frozen").index)
        buf = (C.c_float * (2 * 1024))()
        out = []
        for _ in range(12):
            eng.render_f32(buf, 1024)
            out += list(buf)[0::2]
        self.assertAlmostEqual(peak_hz(out[2400:], 380, 405), 392.0, delta=4)

    def test_refusals_and_background(self):
        a = self.audio
        with self.assertRaises(ValueError):
            a.autosample("lead", "lead")                                # not a multi
        with self.assertRaises(ValueError):
            a.autosample("frozen", "frozen")                            # itself
        with self.assertRaises(ValueError):
            a.autosample("lead", "frozen", notes=range(0, 128), velocities=(0.5, 1.0))
        got = []
        ev = threading.Event()
        a.autosample("lead", "frozen", notes=(60,), hold=0.2, release=0.1,
                     background=True, done=lambda r: (got.append(r), ev.set()))
        self.assertTrue(ev.wait(30))
        self.assertEqual(len(got[0]), 1)


if __name__ == "__main__":
    unittest.main()
