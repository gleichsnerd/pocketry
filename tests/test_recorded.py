"""Recordings handed over in a pack (host/recorded.py): keys and strengths find
theirs, stereo stays stereo, a kit's pads take them and give them back, a bad
pack is refused, .ogg is read, and a ready-made step plays in a step's place.
python3 -m unittest discover -s tests -v
"""
import ctypes
import math
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pocketry.audio.host.native import Engine, NativeError  # noqa: E402
from pocketry.audio.host.recorded import ZONES, Zone, load_layers, load_zones, pack  # noqa: E402
from pocketry.audio.host.samples import Sample, load_sample  # noqa: E402
from pocketry.audio.sequencing.clock import Transport  # noqa: E402
from pocketry.audio.sequencing.sequencer import Sequencer  # noqa: E402

SR = 48000


def tone(hz, seconds=.5, left=.5, right=None):
    n = int(SR * seconds)
    w = [math.sin(2 * math.pi * hz * i / SR) for i in range(n)]
    data = [left * x for x in w] if right is None else [v for x in w for v in (left * x, right * x)]
    return Sample((ctypes.c_float * len(data))(*data), n, SR, "", 1 if right is None else 2)


class Recorded(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 512)
        self.e.load_plugin("pk_sampled")
        self.e.load_plugin("pk_kit")
        self.s = self.e.add("sampled", "s").index
        self.k = self.e.add("kit", "k").index
        self.addCleanup(self.e.close)

    def play(self, note, vel=.9, slot=None, blocks=20):
        self.e.reset()
        self.e.note_on(note, vel, slot=self.s if slot is None else slot)
        buf, left, right = (ctypes.c_float * 1024)(), [], []
        for _ in range(blocks):
            self.e.render_f32(buf, 512)
            left += buf[0::2]
            right += buf[1::2]
        ups = [i for i, (a, b) in enumerate(zip(left[2000:], left[2001:])) if a < 0 <= b]
        hz = (len(ups) - 1) * SR / (ups[-1] - ups[0]) if len(ups) > 2 else 0
        return hz, max(map(abs, left)), max(map(abs, right))

    def test_keys_and_strengths(self):
        load_zones(self.e, "s", [Zone(tone(200), 48, 0, 59), Zone(tone(500), 60, 60, 127, 0, .5), Zone(tone(900), 60, 60, 127, .5001, 1)])
        self.assertAlmostEqual(self.play(48)[0], 200, delta=2)
        self.assertAlmostEqual(self.play(36)[0], 100, delta=2)
        self.assertAlmostEqual(self.play(60, .3)[0], 500, delta=4)
        self.assertAlmostEqual(self.play(60, .9)[0], 900, delta=6)
        load_zones(self.e, "s", [])
        self.assertEqual(self.play(60)[1], 0)

    def test_stereo(self):
        load_zones(self.e, "s", [Zone(tone(300, left=.6, right=.15), 60)])
        _hz, left, right = self.play(60)
        self.assertAlmostEqual(right / left, .25, delta=.02)

    def test_a_kits_pads(self):
        own = self.play(38, slot=self.k)[1]
        load_layers(self.e, "k", [(2, tone(440), 0.0, 1.0, 0)])
        self.assertAlmostEqual(self.play(38, slot=self.k)[0], 440, delta=4)
        self.assertGreater(self.play(36, slot=self.k)[1], .1)      # the kick's still its own
        load_layers(self.e, "k", [])
        self.assertAlmostEqual(self.play(38, slot=self.k)[1], own, delta=.1)

    def test_bad_packs(self):
        buf, n = pack(ZONES, [tone(200)], [(0, 60, 0, 127, 0, 1)])
        buf[1] = 3.0
        with self.assertRaises(NativeError):
            self.e.load_sample(self.s, buf, n, SR)
        buf[1], buf[5] = 1.0, 1e9
        with self.assertRaises(NativeError):
            self.e.load_sample(self.s, buf, n, SR)

    def test_ogg(self):
        with zipfile.ZipFile(ROOT / "examples" / "prismo" / "recordings.zip") as z, tempfile.TemporaryDirectory() as tmp:
            s = load_sample(z.extract("harp-35a.ogg", tmp), stereo=True)
        self.assertEqual((s.sample_rate, len(s.data)), (48000, s.frames * 2))
        self.assertGreater(max(map(abs, s.data[:96000])), .05)

    def test_ready_made_steps_and_live_mutes(self):
        load_zones(self.e, "s", [Zone(tone(300), 60, one_shot=True)])
        seq = Sequencer(self.e, None, Transport(self.e, 120))
        t = seq.add_track("t", "k")
        for i in range(16):
            t.edit(i, on=True, notes=[36 + i])
        t.stand_in = lambda step: ("s", 7) if step.notes == [40] else None
        sent, real = [], self.e.note_on
        self.e.note_on = lambda k, v=1.0, **o: (sent.append((o["slot"], k, o["when"])), real(k, v, **o))[1]
        seq.play()
        t.live_cue = (2.0, True)
        buf = (ctypes.c_float * 1024)()
        while seq.transport.position() < 3.5:
            seq.advance()
            self.e.render_f32(buf, 512)
        self.assertEqual([(s, k) for s, k, _w in sent][:6], [(self.k, 36), (self.k, 37), (self.k, 38), (self.k, 39), (self.s, 7), (self.k, 41)])
        self.assertEqual(len(sent), 8)
        self.assertTrue(t.live_mute)


if __name__ == "__main__":
    unittest.main()
