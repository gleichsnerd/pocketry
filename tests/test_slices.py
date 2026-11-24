"""Slices to steps: a drum loop chopped at its hits onto the sampler's pads
and written as a track that plays each slice where it fell — the tempo
fitted to the loop (one bar here), the steps on the hits, each slice's pad
note and gate, an existing track reused and cleared, the transposer kept
off it, a fixed tempo honoured, longer loops given longer steps, one undo
step, and refusals.
python3 -m unittest discover -s tests -v
"""
import array
import math
import os
import random
import sys
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Music  # noqa: E402
from test_screens import AppCase  # noqa: E402

SR = 48000
HITS = (0, 3, 6, 8, 12)          # sixteenths of a bar at 120 BPM


def loop(path: Path, seconds: float = 2.0, hits=HITS, step: float = 0.125):
    rnd = random.Random(3)
    n = int(seconds * SR)
    x = [0.0] * n
    for h in hits:
        at = int(h * step * SR)
        for i in range(int(0.06 * SR)):
            if at + i < n:
                x[at + i] = rnd.uniform(-0.8, 0.8) * math.exp(-i / (0.01 * SR))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(array.array("h", (int(v * 32767) for v in x)).tobytes())
    return path


class Slices(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_sampler")
        self.audio.add("sampler", "break", 1)
        self.music = Music(self.app, bpm=100.0)

    def steps(self, t):
        return {i: s for i, s in enumerate(t.steps[:t.length]) if s.on}

    def test_a_bar_of_hits_becomes_steps(self):
        self.audio.load_sample("break", loop(self.dir / "loop.wav"))
        t = self.music.slice_to_track("break")
        self.assertAlmostEqual(self.music.sequencer.transport.bpm, 120.0, places=1)   # 2 s = one bar at 120
        self.assertEqual((t.length, t.rate, t.follow, t.slot), (16, 0.25, False, "break"))
        on = self.steps(t)
        self.assertEqual(sorted(on), list(HITS))
        self.assertEqual([on[i].notes[0] for i in HITS], [36, 37, 38, 39, 40])        # pads in order
        self.assertAlmostEqual(on[0].gate, 3.0, delta=0.15)                            # up to the next hit
        self.assertEqual(self.audio.params["break.mode"].value, 1)                     # KIT
        t.set(15, 36)                                                                  # again: cleared first
        self.music.slice_to_track("break")
        self.assertEqual(sorted(self.steps(t)), list(HITS))
        self.assertEqual(len([x for x in self.music.sequencer.tracks if x.name == "break"]), 1)
        self.app.history.undo()                                                        # one step back
        self.assertIn(15, self.steps(t))

    def test_fixed_tempo_and_long_loops(self):
        self.audio.load_sample("break", loop(self.dir / "loop.wav"))
        t = self.music.slice_to_track("break", "beat", fit_tempo=False)
        self.assertEqual(self.music.sequencer.transport.bpm, 100.0)
        self.assertEqual(t.length, 13)                                  # 2 s of 0.15 s steps
        self.assertEqual(sorted(self.steps(t)), [0, 2, 5, 7, 10])       # 0, .375, .75, 1, 1.5 s
        self.audio.load_sample("break", loop(self.dir / "long.wav", 16.0, (0, 32, 64, 96)))
        t = self.music.slice_to_track("break", "long", fit_tempo=False)
        self.assertGreater(t.rate, 0.25)                                # longer steps, so it fits in 64
        self.assertLessEqual(t.length, 64)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            self.music.slice_to_track("break")                          # nothing loaded


if __name__ == "__main__":
    unittest.main()
