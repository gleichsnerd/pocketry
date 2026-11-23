"""The tape, measured: recording what comes in at the playhead and playing
it back exactly, at another speed (pitch with it), reversed, recorded at a
speed and played back at that speed in tune, looping, levels, pans and
mutes, the track being recorded not playing over itself, monitoring, GOTO,
CHOP locked to the tempo and picking up afterwards, the styles, lift, drop,
erase and copy, exporting, and memos.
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

from pocketry.audio import Audio  # noqa: E402
from pocketry.core.app import App  # noqa: E402
from test_string import magnitude, peak_hz, rms  # noqa: E402

SR = 48000


def tone(hz, seconds, amp=0.4):
    return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(int(seconds * SR))]


class TapeCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.app = App("Test", self.dir / "app")
        self.audio = Audio(self.app, backend="null")
        self.audio.add_input("in", 0)
        self.tape = self.audio.add_tape(0, minutes=0.25)
        self.e = self.audio.engine
        self.e.set_tempo(120.0)

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def run_in(self, signal=None, seconds=None):
        """Render with `signal` (mono floats) coming in; returns stereo out."""
        n = len(signal) if signal is not None else int(seconds * SR)
        out = array.array("f")
        for at in range(0, n, 1024):
            k = min(1024, n - at)
            buf = (C.c_float * (2 * k))()
            inp = (C.c_float * k)(*(signal[at:at + k] if signal is not None else [0.0] * k))
            self.e.render_duplex(buf, k, 2, inp, 1)
            out.extend(array.array("f", bytes(buf)))
        return out

    def recorded(self, signal, track=0):
        self.tape.locate(0.0)
        self.tape.record(track)
        self.run_in(signal)
        self.tape.stop()
        self.run_in(seconds=0.01)
        self.tape.locate(0.0)

    def play_back(self, seconds, monitor=False):
        self.audio.params.set("tape.monitor", 1 if monitor else 0)
        self.tape.play()
        return self.run_in(seconds=seconds)


class RecordAndPlay(TapeCase):
    def test_what_is_recorded_comes_back_exactly(self):
        x = tone(440, 0.5)
        self.recorded(x)
        got = self.tape.read(0, 0.0, 0.5)[0::2]
        self.assertLess(max(abs(a - b) for a, b in zip(got, x)), 1e-6)
        self.assertEqual(max(abs(v) for v in self.tape.read(1)), 0.0)           # other tracks untouched
        y = self.play_back(0.5)[0::2]
        self.assertLess(max(abs(a - 0.8 * b) for a, b in zip(y, x)), 1e-5)      # at track LEVEL 0.8
        self.assertAlmostEqual(self.tape.position, 0.5, delta=0.01)

    def test_speed_and_reverse(self):
        self.recorded(tone(440, 0.4) + tone(660, 0.4))
        self.tape.set_speed(50)
        y = self.play_back(0.6)[0::2]
        self.assertAlmostEqual(peak_hz(y[4800:19200], 200, 240), 220.0, delta=1.0)
        self.tape.stop()
        self.tape.set_speed(100)
        self.tape.set_reverse(True)
        self.tape.locate(0.79)
        y = self.play_back(0.7)[0::2]
        self.assertAlmostEqual(peak_hz(y[1200:12000], 600, 700), 660.0, delta=2.0)   # the end comes first
        self.assertAlmostEqual(peak_hz(y[24000:33600], 400, 480), 440.0, delta=2.0)

    def test_recorded_at_a_speed_plays_in_tune_at_that_speed(self):
        for speed in (50, 200):
            self.tape.set_speed(speed)
            self.recorded(tone(440, 0.5))
            y = self.play_back(0.4)[0::2]
            self.assertAlmostEqual(peak_hz(y[2400:16800], 420, 460), 440.0, delta=1.5, msg=speed)
            self.assertGreater(rms(y[2400:16800]), 0.2)                         # no holes left
            self.tape.stop()

    def test_the_track_recording_does_not_play_over_itself(self):
        self.recorded(tone(440, 0.3))
        self.tape.locate(0.0)
        self.audio.params.set("tape.monitor", 0)
        self.tape.record(0)
        y = self.run_in(tone(660, 0.3))[0::2]
        self.assertLess(rms(y), 1e-6)                                         # its old take is not heard
        self.tape.stop()
        self.tape.locate(0.0)
        z = self.play_back(0.3)[0::2]
        self.assertAlmostEqual(peak_hz(z[2400:], 600, 700), 660.0, delta=2.0)  # the new one replaced it

    def test_monitor_passes_what_comes_in(self):
        x = tone(300, 0.2)
        self.assertLess(max(abs(a - b) for a, b in zip(self.run_in(x)[0::2], x)), 1e-6)
        self.audio.params.set("tape.monitor", 0)
        self.tape.play()
        self.assertLess(rms(self.run_in(x)[0::2]), 1e-6)

    def test_levels_pans_and_mutes(self):
        self.recorded(tone(440, 0.3), track=0)
        self.recorded(tone(660, 0.3), track=2)
        p = self.audio.params
        p.set("tape.level1", 0.5)
        p.set("tape.pan3", 1.0)
        y = self.play_back(0.3)
        left, right = y[0::2][2400:], y[1::2][2400:]     # past the controls' 20 ms glide
        self.assertAlmostEqual(magnitude(left, 440) / magnitude(right, 440), 1.0, places=3)
        self.assertLess(magnitude(left, 660), 3e-3 * magnitude(right, 660))   # panned hard right
        self.tape.stop()
        self.tape.locate(0.0)
        p.set("tape.mute3", 1)
        y = self.play_back(0.3)
        self.assertLess(magnitude(y[1::2], 660), 1e-3 * magnitude(y[1::2], 440))
        self.assertAlmostEqual(rms(y[0::2]), 0.5 * 0.4 / math.sqrt(2), delta=0.003)

    def test_loop_and_goto(self):
        self.recorded(tone(440, 1.0))
        self.tape.set_loop(0.2, 0.4)
        self.tape.locate(0.25)
        pos = []
        self.tape.play()
        for _ in range(40):
            self.run_in(seconds=0.02)
            pos.append(self.tape.position)
        self.assertTrue(all(0.2 <= p < 0.4 for p in pos))
        self.assertLess(min(pos), 0.21)


class Tricks(TapeCase):
    def test_chop_repeats_on_the_beat_and_picks_up_after(self):
        x = [min(1.0, i / SR) * 0.5 for i in range(int(0.9 * SR))]        # a ramp: the value says where
        self.recorded(x)
        self.audio.params.set("tape.monitor", 0)
        self.tape.locate(0.1)
        self.tape.chop("1/8")                                             # a quarter of a second at 120
        self.tape.play()
        y = self.run_in(seconds=0.6)[0::2]
        period = int(0.25 * SR)
        self.assertLess(max(abs(y[i] - y[i + period]) for i in range(1000, 12000)), 1e-4)
        self.tape.chop(None)
        self.run_in(seconds=0.01)
        self.assertAlmostEqual(self.tape.position, 0.71, delta=0.03)      # where it would have been

    def test_styles(self):
        x = [a + b for a, b in zip(tone(200, 0.6, 0.3), tone(9000, 0.6, 0.05))]
        self.recorded(x)
        hi = {}
        for style in ("STUDIO", "VINTAGE", "PORTA", "DISC"):
            self.tape.set_style(style)
            self.tape.locate(0.0)
            y = self.play_back(0.5)[0::2][4800:]
            self.tape.stop()
            hi[style] = magnitude(y, 9000) / magnitude(y, 200)
            if style == "STUDIO":
                self.assertLess(max(abs(a - 0.8 * b) for a, b in zip(y, x[4800:])), 1e-5)
        self.assertLess(hi["PORTA"], 0.5 * hi["STUDIO"])                  # the top end goes
        self.assertLess(hi["VINTAGE"], hi["STUDIO"])
        self.assertGreater(hi["DISC"], hi["PORTA"])

    def test_memos(self):
        self.audio.params.set("tape.level2", 0.3)
        self.audio.params.set("in.gain", 6.0)
        self.tape.memo(1)
        self.audio.params.set("in.gain", -12.0)
        self.assertTrue(self.tape.recall(1))
        self.assertEqual(self.audio.params["in.gain"].value, 6.0)
        self.assertFalse(self.tape.recall(2))


class Editing(TapeCase):
    def test_lift_drop_erase_copy(self):
        self.recorded(tone(440, 0.6))
        before = self.tape.read(0, 0.1, 0.2)
        self.tape.lift(0, 0.1, 0.2)
        self.assertEqual(max(abs(v) for v in self.tape.read(0, 0.1, 0.2)), 0.0)
        self.assertTrue(self.tape.drop(3, 1.0))
        self.assertEqual(self.tape.read(3, 1.0, 1.1), before)
        self.tape.copy(0, 0.3, 0.4)
        self.assertGreater(max(abs(v) for v in self.tape.read(0, 0.3, 0.4)), 0.3)  # copy leaves it
        self.tape.erase(0, 0.0, 1.0)
        self.assertEqual(max(abs(v) for v in self.tape.read(0)), 0.0)

    def test_export(self):
        self.recorded(tone(440, 0.3), track=1)
        path = self.tape.export(self.dir / "t.wav", tracks=[1], end=0.3)
        with wave.open(str(path)) as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getnframes()), (2, SR, int(0.3 * SR)))
            pcm = array.array("h", w.readframes(w.getnframes()))
        self.assertAlmostEqual(max(pcm) / 32767, 0.4, delta=0.01)


if __name__ == "__main__":
    unittest.main()
