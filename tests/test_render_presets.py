"""tools/render_presets.py, with a stand-in for a plugin (the real ones live
on your computer): a preset rendered note by note at one gain, named so the
multisampler maps it back, silence skipped, a drone take looped without a
seam, and the command line driving pedalboard's calls."""
import array
import importlib.util
import math
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path

from test_screens import AppCase

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("render_presets", ROOT / "tools" / "render_presets.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)
SR = 48000


class FakeSynth:
    """Plays a sine at the note with a short attack and release, louder up the keys."""
    is_instrument = True

    def __init__(self, level=0.5):
        self.level = level
        self.loaded = []
        self.calls = 0

    def load_preset(self, path):
        self.loaded.append(path)

    def __call__(self, msgs, duration, sample_rate, num_channels, reset=True):
        self.calls += 1
        on = msgs[0][0]
        note, off_at = on[1], msgs[1][1]
        hz = 440 * 2 ** ((note - 69) / 12)
        n = int(duration * sample_rate)
        out = []
        for i in range(n):
            t = i / sample_rate
            env = min(1.0, t / 0.01) * (1.0 if t < off_at else math.exp(-(t - off_at) / 0.1))
            out.append(self.level * (0.5 + note / 200) * env * math.sin(2 * math.pi * hz * t))
        return [out, out]


def read_wav(path):
    with wave.open(str(path)) as w:
        data = array.array("h", w.readframes(w.getnframes()))
        return w.getframerate(), list(data[0::2])


class Render(unittest.TestCase):
    def test_a_preset_note_by_note(self):
        with tempfile.TemporaryDirectory() as d:
            files = rp.render_preset(FakeSynth(), "Glass/Pad", Path(d), [48, 60, 72], 0.8, 1.0, 1.5, SR)
            self.assertEqual([f.name for f in files], ["Glass-Pad C3.wav", "Glass-Pad C4.wav", "Glass-Pad C5.wav"])
            peaks = []
            for f in files:
                rate, left = read_wav(f)
                self.assertEqual(rate, SR)
                self.assertLess(len(left), int(2.4 * SR))                       # the silent end trimmed
                peaks.append(max(abs(v) for v in left))
            self.assertAlmostEqual(max(peaks) / 32767, 10 ** (-1 / 20), places=2)  # the loudest at -1 dBFS
            self.assertLess(peaks[0], peaks[2])                                 # one gain: the balance kept

    def test_silence_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(rp.render_preset(FakeSynth(level=0.0), "Nothing", Path(d), [60], 0.8, 0.5, 0.5, SR), [])

    def test_a_drone_take_loops(self):
        with tempfile.TemporaryDirectory() as d:
            files = rp.render_preset(FakeSynth(), "Hum", Path(d), [48, 60, 72], 0.8, 8.0, 0.0, SR, drone=True)
            self.assertEqual(len(files), 1)                                     # one long take, middle note
            data = files[0].read_bytes()
            i = data.index(b"smpl")
            loop_start, loop_end = __import__("struct").unpack("<2I", data[i + 8 + 36 + 8:i + 8 + 36 + 16])
            rate, left = read_wav(files[0])
            self.assertAlmostEqual(loop_start / len(left), 0.25 * (8.0 * SR) / len(left), places=2)
            jump = abs(left[loop_end] - left[loop_start]) if loop_end < len(left) else abs(left[-1] - left[loop_start - 1])
            self.assertLess(jump, 3000)                                         # no click where it goes round

    def test_the_command_line(self):
        synth = FakeSynth()
        fake = types.ModuleType("pedalboard")
        fake.load_plugin = lambda path: synth
        sys.modules["pedalboard"] = fake
        self.addCleanup(sys.modules.pop, "pedalboard")
        with tempfile.TemporaryDirectory() as d:
            presets = [Path(d) / "A Pad.vstpreset", Path(d) / "B Bass.vstpreset"]
            for p in presets:
                p.write_bytes(b"x")
            code = rp.main(["Some.vst3", "--presets", *map(str, presets), "--out", str(Path(d) / "out"),
                            "--notes", "48,60", "--hold", "0.5", "--tail", "0.2"])
            self.assertEqual(code, 0)
            self.assertEqual(synth.loaded, list(map(str, presets)))
            self.assertEqual(sorted(p.name for p in (Path(d) / "out").rglob("*.wav")),
                             ["A Pad C3.wav", "A Pad C4.wav", "B Bass C3.wav", "B Bass C4.wav"])


class IntoPocketry(AppCase):
    def test_the_renders_map_back(self):
        self.audio.load_plugin("pk_multi")
        self.audio.add("multi", "m")
        with tempfile.TemporaryDirectory() as d:
            rp.render_preset(FakeSynth(), "Keys", Path(d), [48, 60, 72], 0.8, 0.6, 0.3, SR)
            zones = self.audio.load_multisample("m", Path(d) / "Keys")
            self.assertEqual(sorted(z.root for z in zones), [48, 60, 72])


if __name__ == "__main__":
    unittest.main()
