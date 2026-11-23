"""The wavedraw engine's four drawings, kept on the host side.

    d = audio.drawings("wd")      # made on first use, with a sine, a
                                  # triangle, a saw and a square
    d.waves[0][17]                # a point, -1..1 (256 to a wave)
    d.draw(0, 40, 0.8)            # set a point and send all four to the engine
    d.paint(0, 32, 8, 0.5)        # set a run of points (a column of the editor)
    d.shape(2, "noise")           # start a wave over from a shape (SHAPES)
    d.version                     # bumps on every change, for views to watch

The drawings are saved beside the app's settings (user/drawings-<slot>.json)
and come back the next time the slot is drawn on.
"""
from __future__ import annotations

import ctypes as C
import json
import math
import random

POINTS = 256
WAVES = 4
SHAPES = ("sine", "triangle", "saw", "square", "pulse", "noise", "flat")


def make(shape: str, seed: int = 7) -> list:
    """One wave of 256 points in a named shape."""
    out = []
    rng = random.Random(seed)
    for i in range(POINTS):
        u = i / POINTS
        if shape == "sine":
            v = math.sin(2 * math.pi * u)
        elif shape == "triangle":
            v = 4 * u - 1 if u < 0.5 else 3 - 4 * u
        elif shape == "saw":
            v = 1 - 2 * u
        elif shape == "square":
            v = 1.0 if u < 0.5 else -1.0
        elif shape == "pulse":
            v = 1.0 if u < 0.2 else -0.4
        elif shape == "noise":
            v = rng.uniform(-1, 1)
        else:
            v = 0.0
        out.append(round(v, 4))
    return out


class Drawings:
    def __init__(self, audio, slot_key: str):
        self.audio = audio
        self.slot_key = slot_key
        self.version = 0
        self.path = audio.app.user_dir / f"drawings-{slot_key}.json"
        self.waves = [make(s) for s in SHAPES[:WAVES]]
        try:
            got = json.loads(self.path.read_text())
            if len(got) == WAVES and all(len(w) == POINTS for w in got):
                self.waves = [[max(-1.0, min(1.0, float(v))) for v in w] for w in got]
        except (OSError, ValueError, TypeError):
            pass
        self.send()

    def send(self) -> None:
        """Put all four drawings into the engine (and save them)."""
        flat = (C.c_float * (POINTS * WAVES))(*[v for w in self.waves for v in w])
        self.audio.engine.load_sample(self.audio.engine.slot(self.slot_key).index, flat, POINTS * WAVES, 48000.0)
        self.version += 1
        try:
            self.path.write_text(json.dumps(self.waves))
        except OSError:
            pass

    def draw(self, wave: int, point: int, value: float) -> None:
        self.waves[wave][point % POINTS] = max(-1.0, min(1.0, float(value)))
        self.send()

    def paint(self, wave: int, start: int, count: int, value: float) -> None:
        """Set `count` points from `start` (wrapping round) and send."""
        w = self.waves[wave]
        value = max(-1.0, min(1.0, float(value)))
        for k in range(count):
            w[(start + k) % POINTS] = value
        self.send()

    def shape(self, wave: int, name: str) -> None:
        self.waves[wave] = make(name, seed=wave + 1)
        self.send()
