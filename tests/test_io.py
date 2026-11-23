"""Tempo sync, audio input and the decoder, measured: synced LFOs and delays
follow the beat, tempo changes land on their frame, the input's gain and
source modes, and WAV/FLAC/MP3 loading with mixdown and truncation.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from pocketry.audio import Audio  # noqa: E402
from pocketry.audio.host.native import DIVISIONS, LFO_RATE, LFO_SYNC, Engine  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from pocketry.audio.host.samples import load_sample  # noqa: E402
from pocketry.core.app import App  # noqa: E402

SR = 48000
QUARTER, EIGHTH = DIVISIONS.index("1/4"), DIVISIONS.index("1/8")


def render(e, frames, channels=2, inp=None, in_ch=0):
    buf = (C.c_float * (frames * channels))()
    e.render_duplex(buf, frames, channels, inp, in_ch)
    return array.array("f", bytes(buf))


class TempoTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        self.e.set_tempo(120.0)

    def tearDown(self):
        self.e.close()

    def run_to(self, frame):
        while self.e.frames < frame:
            render(self.e, min(1024, frame - self.e.frames))

    def test_the_beat_follows_the_tempo(self):
        self.run_to(12000)
        self.assertAlmostEqual(self.e.beat, 0.5, places=6)
        self.assertEqual(self.e.bpm, 120.0)

    def test_a_tempo_change_lands_on_its_frame(self):
        self.e.set_tempo(60.0, anchor_frame=24000, anchor_beat=1.0)
        self.run_to(18000)
        self.assertAlmostEqual(self.e.beat, 0.75, places=6)  # still 120 before it
        self.assertEqual(self.e.bpm, 120.0)
        self.run_to(36000)
        self.assertAlmostEqual(self.e.beat, 1.25, places=6)  # 60 after: a quarter beat in 12000
        self.assertEqual(self.e.bpm, 60.0)

    def test_a_synced_lfo_is_locked_to_the_beat(self):
        self.e.set_lfo(0, LFO_SYNC, EIGHTH)  # a cycle every half beat
        self.e.set_lfo(0, LFO_RATE, 7.3)     # ignored while synced
        for frame in (3000, 6000, 9000, 20000):
            self.run_to(frame)
            want = (frame / 24000 / 0.5) % 1.0
            got = self.e.lfo_phase(0)
            self.assertLess(min(abs(got - want), 1 - abs(got - want)), 0.01, frame)
        self.e.set_tempo(90.0, anchor_frame=self.e.frames, anchor_beat=self.e.beat)
        start_beat = self.e.beat
        self.run_to(self.e.frames + 8000)  # 8000 frames at 90 BPM = 0.25 beats = half a cycle
        want = ((start_beat + 0.25) / 0.5) % 1.0
        got = self.e.lfo_phase(0)
        self.assertLess(min(abs(got - want), 1 - abs(got - want)), 0.01)


class InputCase(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.e.load_plugin(_lib)
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))

    def tearDown(self):
        self.e.close()

    def steady(self, left, right=None, frames=9600):
        """Render with a constant input; returns the last frame (L, R)."""
        if right is None:
            inp, ch = (C.c_float * frames)(*([left] * frames)), 1
        else:
            inp, ch = (C.c_float * (2 * frames))(*([left, right] * frames)), 2
        x = render(self.e, frames, 2, inp, ch)
        return x[-2], x[-1]


class InputTests(InputCase):
    def test_source_modes(self):
        for source, want in (("MONO", (0.075, 0.075)), ("LEFT", (0.25, 0.25)),
                             ("RIGHT", (-0.1, -0.1)), ("STEREO", (0.25, -0.1))):
            self.p.set("in.source", self.p["in.source"].spec.choices.index(source))
            got = self.steady(0.25, -0.1)
            self.assertAlmostEqual(got[0], want[0], places=5, msg=source)
            self.assertAlmostEqual(got[1], want[1], places=5, msg=source)

    def test_a_mono_interface_feeds_both_sides(self):
        self.assertEqual(tuple(round(v, 5) for v in self.steady(0.2)), (0.2, 0.2))

    def test_gain_in_db(self):
        self.p.set("in.gain", 6.0)
        got = self.steady(0.1)[0]
        self.assertAlmostEqual(20 * math.log10(got / 0.1), 6.0, places=3)

    def test_no_input_is_silence(self):
        x = render(self.e, 512)
        self.assertEqual(max(abs(v) for v in x), 0.0)

    def test_on_a_mixer_channel(self):
        self.p.register_slot(self.e.add_strip(0, "ch"))
        self.p.set("ch.level", -6.0)
        got = self.steady(0.2)[0]
        self.assertAlmostEqual(20 * math.log10(got / 0.2), -6.0, places=3)


class DelaySyncTests(InputCase):
    """An impulse through the input into a delay: where the echo lands."""

    def setUp(self):
        super().setUp()
        self.p.register_slot(self.e.add("delay", "d", 0))
        for pid, v in {"d.mix": 1.0, "d.feedback": 0.0, "d.tone": 16000.0, "d.pingpong": 0,
                       "d.time": 100.0}.items():
            self.p.set(pid, v)

    def echo_at(self, bpm, frames=30000):
        self.e.set_tempo(bpm, anchor_frame=self.e.frames)
        render(self.e, 64)  # the tempo arrives with a render
        self.e.reset()      # the delay starts at its time, not sliding to it
        inp = (C.c_float * frames)()
        inp[100] = 1.0
        x = render(self.e, frames, 2, inp, 1)
        left = x[0::2]  # MIX adds the echo to what comes in: skip past the dry impulse
        return max(range(200, frames), key=lambda i: abs(left[i])) - 100

    def test_time_without_sync(self):
        self.assertAlmostEqual(self.echo_at(120.0), 4800, delta=2)

    def test_a_quarter_note_at_two_tempos(self):
        self.p.set("d.sync", QUARTER)
        self.assertAlmostEqual(self.echo_at(120.0), 24000, delta=2)  # 500 ms
        self.assertAlmostEqual(self.echo_at(150.0), 19200, delta=2)  # 400 ms

    def test_note_values_name_their_steps(self):
        self.assertEqual(self.p["d.sync"].spec.choices[QUARTER], "1/4")


class WetDryTests(InputCase):
    """MIX: the dry signal whole up to halfway, gone at 1 (fully wet, for a send bus)."""

    def through(self, module, mix):
        self.p.register_slot(self.e.add(module, "fx", 0))
        self.p.set("fx.mix", mix)
        self.e.reset()
        inp = (C.c_float * 400)()
        inp[100] = 0.4  # below the output clipper's knee
        return render(self.e, 400, 2, inp, 1)[200] / 0.4  # the impulse's own frame, before any echo

    def test_delay_low_mix_keeps_the_dry_signal(self):
        self.assertAlmostEqual(self.through("delay", 0.3), 1.0, places=5)

    def test_delay_at_one_is_fully_wet(self):
        self.assertEqual(self.through("delay", 1.0), 0.0)

    def test_reverb_at_one_is_fully_wet(self):
        self.assertEqual(self.through("reverb", 1.0), 0.0)

    def test_reverb_three_quarters_is_half_dry(self):
        self.assertAlmostEqual(self.through("reverb", 0.75), 0.5, places=5)


def write_wav(path, frames, channels=2, rate=SR, left=0.5, right=0.0):
    data = array.array("h")
    for _ in range(frames):
        data.append(int(left * 32767))
        if channels == 2:
            data.append(int(right * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


class DecoderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_stereo_wav_is_mixed_down(self):
        path = self.dir / "s.wav"
        write_wav(path, 4800, left=0.5, right=-0.1)
        s = load_sample(path)
        self.assertEqual((s.frames, s.sample_rate, s.channels, s.truncated), (4800, SR, 2, False))
        self.assertAlmostEqual(s.data[1000], 0.2, places=3)

    def test_long_files_are_cut_short(self):
        path = self.dir / "long.wav"
        write_wav(path, SR, channels=1, rate=SR)
        s = load_sample(path, max_seconds=0.25)
        self.assertEqual(s.frames, SR // 4)
        self.assertTrue(s.truncated)

    def test_garbage_is_a_value_error(self):
        path = self.dir / "junk.mp3"
        path.write_bytes(b"not audio at all" * 100)
        with self.assertRaises(ValueError):
            load_sample(path)

    def encode(self, src, ext):
        dst = self.dir / f"out{ext}"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), str(dst)], check=True)
        return dst

    def sine_wav(self, path, seconds=0.5, hz=440.0):
        n = int(seconds * SR)
        data = array.array("h", (int(0.5 * 32767 * math.sin(2 * math.pi * hz * i / SR)) for i in range(n)))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(data.tobytes())
        return load_sample(path)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg to make the files")
    def test_flac_is_lossless(self):
        src = self.dir / "a.wav"
        ref = self.sine_wav(src)
        s = load_sample(self.encode(src, ".flac"))
        self.assertEqual((s.frames, s.sample_rate), (ref.frames, SR))
        self.assertLess(max(abs(s.data[i] - ref.data[i]) for i in range(s.frames)), 1e-4)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg to make the files")
    def test_mp3_decodes_to_the_same_tone(self):
        src = self.dir / "a.wav"
        ref = self.sine_wav(src)
        s = load_sample(self.encode(src, ".mp3"))
        self.assertEqual(s.sample_rate, SR)
        self.assertLess(abs(s.frames - ref.frames), 2000)  # encoder padding
        rms = math.sqrt(sum(s.data[i] ** 2 for i in range(2000, 20000)) / 18000)
        self.assertAlmostEqual(rms, 0.5 / math.sqrt(2), delta=0.02)


class BackgroundLoadTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.app = App("Test", self.dir / "app")
        self.audio = Audio(self.app, backend="null")
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.audio.load_plugin(_lib)
        self.audio.add("grain")

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def load(self, path):
        got, result = threading.Event(), []
        self.audio.load_sample("grain", path, background=True, done=lambda r: (result.append(r), got.set()))
        self.assertTrue(got.wait(10))
        return result[0]

    def test_done_gets_the_sample(self):
        path = self.dir / "a.wav"
        write_wav(path, 4800)
        sample = self.load(path)
        self.assertEqual(sample.frames, 4800)
        self.assertIs(self.audio.samples["grain"], sample)
        self.assertEqual(self.audio.loading, set())

    def test_done_gets_the_error(self):
        path = self.dir / "bad.wav"
        path.write_bytes(b"RIFF nonsense")
        self.assertIsInstance(self.load(path), ValueError)
        self.assertEqual(self.audio.loading, set())


if __name__ == "__main__":
    unittest.main()
