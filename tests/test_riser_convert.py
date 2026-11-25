"""tools/riser_convert.py: theRiser presets as Prism."""
import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import riser_convert as rc  # noqa: E402
import serum_convert as sc  # noqa: E402


def tfx(vals):
    """A .tfx as theRiser writes one: a header, then each control as "d_" and a big-endian double."""
    return b"\0\0\x06T\0\0\0\x01WzootRsrtRsr" + b"".join(b"d_\0\0" + struct.pack(">d", v) + b"\0" * 4 for v in vals)


def preset(**groups):
    vals = [0.5] * 130
    for name, (b, c, cu, lfo) in groups.items():
        k = 15 + 5 * rc.RISER_GROUPS.index(name)
        vals[k:k + 5] = [b, c, cu, 0.5, lfo]
    return vals


class RiserConvert(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def convert(self, vals, **kw):
        p = self.dir / "01_Test_Sweep.tfx"
        p.write_bytes(tfx(vals))
        name, jp, notes = rc.convert(p, self.dir / "out", **kw)
        return name, json.loads(jp.read_text()), notes

    def routes(self, v):
        return [(sc.P_SOURCES[int(v[f"mod{k}_source"])], sc.P_DESTS[int(v[f"mod{k}_dest"])], v[f"mod{k}_amount"],
                 v[f"mod{k}_curve"]) for k in range(1, 65) if v[f"mod{k}_source"]]

    def test_reads_the_controls_in_order(self):
        p = self.dir / "x.tfx"
        p.write_bytes(tfx([i / 130 for i in range(130)]))
        self.assertEqual(rc.read_tfx(p)[17], 17 / 130)

    def test_begin_close_and_curve_become_rise_routes(self):
        name, doc, notes = self.convert(preset(NoiseGain=(0.2, 1.0, 0.8, 0.0), SweepFreq=(0.0, 0.9, 0.5, 1.0)), bars=4)
        v = doc["values"]
        self.assertEqual(name, "Test Sweep")
        self.assertEqual(v["rise_sync"], 5.0)                           # 4 bars
        self.assertAlmostEqual(v["noise_level"], 0.2)
        r = self.routes(v)
        self.assertIn(("RISE", "NOISE LEVEL", 0.8, 0.6), r)
        # the sweep: 20 Hz up nine octaves, past one route's four: three routes adding up
        glide = [a for s, d, a, _ in r if (s, d) == ("RISE", "A PITCH")]
        self.assertAlmostEqual(sum(glide) * 48, 12 * 0.9 * math.log2(1000), delta=0.01)   # semitones
        self.assertGreater(len(glide), 1)
        self.assertEqual(v["a_keytrack"], 0.0)
        self.assertIn(("LFO 1", "A PITCH", 0.05, 0.0), r)               # its LFO switch was on
        self.assertEqual((v["b_stack"], v["b_unison"]), (3.0, 3.0))     # the chord
        self.assertEqual(doc["wavetables"]["a"], "tables/riser shapes.wav")
        self.assertTrue((self.dir / "out" / "tables" / "riser shapes.wav").is_file())

    def test_it_plays(self):
        name, doc, _ = self.convert(preset(NoiseGain=(0.5, 1.0, 0.5, 0.0), SweepGain=(0.5, 1.0, 0.5, 0.0)))
        loud = sc.loudness(doc["values"], doc, self.dir / "out")
        self.assertGreater(loud, 0.001)


if __name__ == "__main__":
    unittest.main()
