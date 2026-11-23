"""The input amp, the master out stage, the delay's SPEED and the tuner.

amp: untouched at its defaults, VOLUME in dB, COMPRESSOR narrowing the gap
between loud and quiet, TONE tilting, OVERDRIVE adding even harmonics.
master_out: untouched at its defaults, LEFT/RIGHT and LINK, DRIVE making
quiet things louder while loud ones stay bounded, RELEASE setting how fast
it lets go. delay SPEED wobbling the echo's pitch. The tuner: notes and
cents, nothing for silence or noise, and listening to a device's input
while that input is being recorded.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import random
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Engine, ParamStore, Tuner  # noqa: E402
from pocketry.audio.host.device import NativeBackend  # noqa: E402
from test_string import magnitude, peak_hz, rms  # noqa: E402

SR = 48000


def sine(hz, amp, n=SR // 2):
    return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(n)]


def db(x):
    return 20 * math.log10(max(x, 1e-12))


class Fx:
    def __init__(self, module, **params):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_fx")
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))
        self.slot = self.e.add(module, "fx", 0)
        self.p.register_slot(self.slot)
        self.set(**params)

    def set(self, **params):
        for k, v in params.items():
            self.p.set(f"fx.{k}", v)
        self.e.reset()

    def run(self, left, right=None):
        right = left if right is None else right
        out = array.array("f")
        for at in range(0, len(left), 1024):
            k = len(left[at:at + 1024])
            inp = (C.c_float * (2 * k))()
            inp[0::2] = left[at:at + k]
            inp[1::2] = right[at:at + k]
            buf = (C.c_float * (2 * k))()
            self.e.render_duplex(buf, k, 2, inp, 2)
            out.extend(array.array("f", bytes(buf)))
        return out

    def close(self):
        self.e.close()


class Case(unittest.TestCase):
    def fx(self, module, **params):
        f = Fx(module, **params)
        self.addCleanup(f.close)
        return f


class AmpTests(Case):
    def test_listed(self):
        f = self.fx("amp")
        self.assertEqual([p.id for p in f.e.modules["amp"].params], ["volume", "compressor", "tone", "overdrive"])

    def test_defaults_pass_untouched_and_volume_is_in_db(self):
        x = sine(440, 0.3)
        f = self.fx("amp")
        y = f.run(x)[0::2]
        self.assertEqual(list(y), list(array.array("f", x)))
        f.set(volume=6.0)
        y = f.run(x)[0::2]
        self.assertAlmostEqual(db(rms(y[4800:]) / rms(x[4800:])), 6.0, delta=0.05)

    def test_compressor_brings_loud_and_quiet_closer(self):
        loud, quiet = sine(440, 0.9), sine(440, 0.03)
        f = self.fx("amp", compressor=1.0)
        gap = db(rms(f.run(loud)[0::2][12000:]) / rms(f.run(quiet)[0::2][12000:]))
        self.assertLess(gap, db(0.9 / 0.03) - 15)          # 29.5 dB in, much less out

    def test_tone_tilts(self):
        f = self.fx("amp", tone=1.0)
        lo = db(rms(f.run(sine(80, 0.2))[0::2][4800:]) / rms(sine(80, 0.2)[4800:]))
        hi = db(rms(f.run(sine(8000, 0.2))[0::2][4800:]) / rms(sine(8000, 0.2)[4800:]))
        self.assertLess(lo, -4.0)
        self.assertGreater(hi, 4.5)
        f.set(tone=-1.0)
        self.assertLess(db(rms(f.run(sine(8000, 0.2))[0::2][4800:]) / 0.1414), -4.0)

    def test_overdrive_adds_even_harmonics_and_stays_bounded(self):
        x = sine(220, 0.5)
        f = self.fx("amp")
        clean = f.run(x)[0::2][4800:]
        f.set(overdrive=0.8)
        y = f.run(x)[0::2][4800:]
        self.assertLess(magnitude(clean, 440), 1e-3 * magnitude(clean, 220))
        self.assertGreater(magnitude(y, 440), 0.03 * magnitude(y, 220))   # lopsided: a second harmonic
        self.assertLess(max(abs(v) for v in y), 1.0)


class MasterOutTests(Case):
    def test_defaults_pass_untouched(self):
        x = sine(440, 0.45)                              # under the engine's own soft clip
        f = self.fx("master_out")
        self.assertEqual(list(f.run(x)[0::2]), list(array.array("f", x)))

    def test_levels_and_link(self):
        x = sine(440, 0.5)
        f = self.fx("master_out", left=-6.0, right=-20.0)
        y = f.run(x)
        self.assertAlmostEqual(db(rms(y[0::2]) / rms(x)), -6.0, delta=0.05)
        self.assertAlmostEqual(db(rms(y[1::2]) / rms(x)), -6.0, delta=0.05)   # linked: RIGHT follows LEFT
        f.set(link=0.0)
        y = f.run(x)
        self.assertAlmostEqual(db(rms(y[1::2]) / rms(x)), -20.0, delta=0.05)

    def test_drive_lifts_quiet_and_holds_loud(self):
        f = self.fx("master_out", drive=1.0)
        quiet = f.run(sine(440, 0.02))[0::2][12000:]
        self.assertGreater(db(rms(quiet) / (0.02 / math.sqrt(2))), 15.0)
        loud = f.run(sine(440, 0.9))[0::2][12000:]
        self.assertLessEqual(max(abs(v) for v in loud), 1.0)
        f.set(drive=0.3)
        mid = f.run(sine(440, 0.9))[0::2][12000:]
        self.assertGreater(rms(loud), rms(mid))            # louder and more compact

    def test_release_sets_how_fast_it_lets_go(self):
        burst = sine(440, 0.9, SR // 4) + sine(440, 0.05, SR // 2)
        after = {}
        for ms in (20.0, 1500.0):
            f = self.fx("master_out", drive=0.6, release=ms)
            y = f.run(burst)[0::2]
            after[ms] = rms(y[SR // 4 + 2400:SR // 4 + 7200])   # 50..150 ms after the burst
        self.assertGreater(db(after[20.0] / after[1500.0]), 6.0)  # the long release still holds it down


class DelaySpeedTests(Case):
    def test_speed_wobbles_the_echo(self):
        x = sine(1000, 0.4, SR * 2)
        found = {}
        for speed in (0.0, 2.0):
            f = self.fx("delay", time=200.0, feedback=0.0, mix=1.0, pingpong=0.0, speed=speed)
            y = f.run(x)[0::2]
            found[speed] = [peak_hz(y[a:a + 4800], 960, 1040) for a in range(SR // 2, SR * 2 - 4800, 2400)]
        self.assertLess(max(found[0.0]) - min(found[0.0]), 0.5)
        self.assertGreater(max(found[2.0]) - min(found[2.0]), 8.0)     # a few cents' wow either way


class TunerTests(unittest.TestCase):
    def read(self, signal, sr=SR):
        t = Tuner(sr)
        for at in range(0, len(signal), 720):           # 15 ms batches, as the tap delivers
            t.feed(signal[at:at + 720])
            p = t.pitch
        return p

    def test_notes_and_cents(self):
        for hz, name, cents in ((440.0, "A4", 0), (82.41, "E2", 0), (446.0, "A4", 23.4), (261.63 * 2 ** (-30 / 1200), "C4", -30)):
            p = self.read(sine(hz, 0.3, SR // 2))
            self.assertEqual(p.name, name, hz)
            self.assertAlmostEqual(p.cents, cents, delta=1.5)
            self.assertGreater(p.confidence, 0.8)

    def test_a_string_with_harmonics(self):
        x = [0.2 * sum(math.sin(2 * math.pi * 110 * k * i / SR) / k for k in range(1, 8)) for i in range(SR // 2)]
        self.assertEqual(self.read(x).name, "A2")

    def test_nothing_for_silence_or_noise(self):
        self.assertIsNone(self.read([0.0] * SR))
        rng = random.Random(1)
        self.assertIsNone(self.read([rng.uniform(-0.3, 0.3) for _ in range(SR // 2)]))

    def test_device_bytes(self):
        pcm = array.array("h")
        for v in sine(196.0, 0.4, SR // 2):
            pcm.extend((int(v * 32767), int(v * 32767)))
        t = Tuner(SR)
        data = pcm.tobytes()
        for at in range(0, len(data), 2880):
            t.feed(data[at:at + 2880])
            p = t.pitch
        self.assertEqual(p.name, "G3")
        self.assertAlmostEqual(p.cents, 0, delta=1.5)


class WatchInputTests(unittest.TestCase):
    def test_listening_and_recording_the_input_together(self):
        e = Engine(SR, 1024)
        try:
            b = NativeBackend(e, SR, 256, device_backend="null", inputs=1)
        except OSError as exc:
            e.close()
            self.skipTest(f"native audio library not available: {exc}")
        heard = []
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "in.wav"
            b.start()
            b.watch_input(lambda data: heard.append(len(data) // 4))
            b.start_recording(path, source="input")
            time.sleep(0.4)
            b.stop_recording("input")
            self.assertTrue(b._taps)                      # the watcher keeps its reader
            listened = sum(heard)
            b.unwatch_input(b._taps[1]["watchers"][0])
            self.assertFalse(b._taps)                     # nothing left using it: the reader stops
            with wave.open(str(path)) as w:
                recorded = w.getnframes()
            b.stop()
        e.close()
        self.assertGreater(listened, SR * 0.3)
        self.assertGreater(recorded, SR * 0.25)
        self.assertLessEqual(recorded, listened)          # both from the same reads


if __name__ == "__main__":
    unittest.main()
