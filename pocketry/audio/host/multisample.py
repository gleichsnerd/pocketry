"""Multisamples: several recordings mapped across the keys for the "multi"
module (library pk_multi).

    zones = audio.load_multisample("piano", ["Piano C2.wav", "Piano C3.wav", "Piano C4.wav"])
    zones = audio.load_multisample("piano", folder)      # every sound in a folder
    audio.multisamples["piano"]                          # the zones, to show or change
    audio.set_multisample("piano", zones)                # after changing them

Each file's root note comes from its name when it says one ("C#3", "Db3",
"A4", or a MIDI number such as "_60"), otherwise from its pitch, otherwise
middle C. The keys are shared out between the roots, each zone reaching
half way to its neighbours (the lowest down to the bottom, the highest to
the top). Files with the same root become velocity layers, softest first:
by a dynamic in the name (pp p mp mf f ff, or soft/medium/hard, or v1 v2
...), otherwise in name order. Kept with the project, by path.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MAGIC = 7177.0
MAX_ZONES = 128
AUDIO_EXT = {".wav", ".flac", ".mp3"}
_NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_DYNAMICS = ["ppp", "pp", "p", "mp", "mf", "f", "ff", "fff"]
_WORDS = {"soft": 1, "quiet": 1, "light": 1, "medium": 4, "med": 4, "mid": 4, "hard": 6, "loud": 6, "heavy": 6}


@dataclass
class Zone:
    path: str
    root: int
    lo: int = 0
    hi: int = 127
    vlo: float = 0.0
    vhi: float = 1.0
    sample: object = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict:
        return {"path": self.path, "root": self.root, "lo": self.lo, "hi": self.hi, "vlo": self.vlo, "vhi": self.vhi}


def root_from_name(name: str) -> int | None:
    """The note a file name says it is, or None ("Piano C#3" 49, "pad_60" 60)."""
    stem = Path(name).stem
    m = re.findall(r"(?<![A-Za-z])([A-Ga-g])([#b]?)(-?\d)(?![\d])", stem)
    if m:
        letter, acc, octave = m[-1]
        n = _NAMES[letter.upper()] + (1 if acc == "#" else -1 if acc == "b" else 0) + 12 * (int(octave) + 1)
        if 0 <= n <= 127:
            return n
    m = re.findall(r"(?<!\d)(\d{2,3})(?!\d)", stem)
    for num in reversed(m):
        if 12 <= int(num) <= 120:
            return int(num)
    return None


def _loudness_rank(name: str, order: int) -> tuple:
    stem = Path(name).stem.lower()
    for i, d in sorted(enumerate(_DYNAMICS), key=lambda x: -len(x[1])):  # "ff" before "f"
        if re.search(rf"(?<![a-z]){d}(?![a-z])", stem):
            return (0, i, order)
    for w, rank in _WORDS.items():
        if w in stem:
            return (0, rank, order)
    m = re.search(r"(?<![a-z])v(\d+)(?!\d)", stem)
    if m:
        return (0, int(m.group(1)), order)
    return (1, order, order)


def map_zones(zones: list) -> list:
    """Share out keys and velocities (see the module's doc). Changes and
    returns the zones, ordered by root and then softest first."""
    roots = sorted({z.root for z in zones})
    for i, r in enumerate(roots):
        lo = 0 if i == 0 else (roots[i - 1] + r) // 2 + 1
        hi = 127 if i == len(roots) - 1 else (r + roots[i + 1]) // 2
        layer = [z for z in zones if z.root == r]
        layer.sort(key=lambda z: _loudness_rank(z.path, zones.index(z)))
        for k, z in enumerate(layer):
            z.lo, z.hi = lo, hi
            z.vlo = round(k / len(layer), 4)
            z.vhi = 1.0 if k == len(layer) - 1 else round((k + 1) / len(layer) - 1e-4, 4)
    return sorted(zones, key=lambda z: (z.root, z.vlo))


def pack(zones: list):
    """The buffer the multi module's load_sample takes, and its length."""
    import ctypes as C
    head = 2 + 8 * len(zones)
    total = head + sum(z.sample.frames for z in zones)
    buf = (C.c_float * total)()
    buf[0], buf[1] = MAGIC, float(len(zones))
    at = 0
    for k, z in enumerate(zones):
        s = z.sample
        buf[2 + 8 * k:2 + 8 * (k + 1)] = [float(z.root), float(z.lo), float(z.hi), float(z.vlo), float(z.vhi),
                                          float(at), float(s.frames), float(s.sample_rate)]
        C.memmove(C.addressof(buf) + 4 * (head + at), s.data, 4 * s.frames)
        at += s.frames
    return buf, total


def files_in(folder) -> list:
    return sorted(str(p) for p in Path(folder).iterdir() if p.suffix.lower() in AUDIO_EXT)
