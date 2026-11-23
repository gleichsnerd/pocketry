"""What note a sample is: its pitch, for setting a sampler's root.

    p = detect(sample)                  # or detect(sample, start, end) for a part
    if p:                               # None: no clear pitch (drums, noise, chords)
        print(p.name, p.cents, p.confidence)   # "A3", +12.0, 0.97

Several windows across the steady part (after the attack, where it is
loud enough) each get a YIN estimate (C, pk_yin). The answer is their
median, and only if most windows agree within 40 cents and the sound is
clearly periodic; `confidence` says how clearly.
"""
from __future__ import annotations

import ctypes as C
import math
from dataclasses import dataclass

from .native import engine_lib

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
LOW, HIGH = 40.0, 2000.0     # Hz searched
WINDOWS = 7
CLEAR = 0.25                 # aperiodicity a window must beat to count


@dataclass
class Pitch:
    hz: float
    note: float          # MIDI note, fractional: 69.12 is A4 twelve cents sharp
    confidence: float    # 0..1

    @property
    def nearest(self) -> int:
        return int(round(self.note))

    @property
    def cents(self) -> float:
        """How far from the nearest note, -50..+50."""
        return (self.note - self.nearest) * 100.0

    @property
    def name(self) -> str:
        n = self.nearest
        return f"{NAMES[n % 12]}{n // 12 - 1}"

    def __str__(self) -> str:
        return f"{self.name} {self.cents:+.0f}ct"


def note_of(hz: float) -> float:
    return 69.0 + 12.0 * math.log2(hz / 440.0)


def detect(sample, start: float = 0.0, end: float = 1.0, low: float = LOW, high: float = HIGH) -> Pitch | None:
    """The pitch of the part of `sample` between `start` and `end` (shares)."""
    sr = sample.sample_rate
    a = int(min(start, end) * (sample.frames - 1))
    b = int(max(start, end) * (sample.frames - 1))
    span = int(2 * sr / low) + 2            # two periods of the lowest note
    if b - a < span:
        return None
    hop = max(1, int(0.01 * sr))            # a 10 ms loudness envelope
    bins = max(1, (b - a) // hop)
    seg = (C.c_float * (b - a)).from_buffer(sample.data, a * 4) if a or b - a != sample.frames else sample.data
    out = (C.c_float * (2 * bins))()
    lib = engine_lib()
    lib.pk_peaks(seg, b - a, out, bins)
    env = [max(-out[2 * i], out[2 * i + 1]) for i in range(bins)]
    top = max(env)
    if top <= 1e-4:
        return None
    peak = env.index(top)
    first = min(bins - 1, peak + max(1, int(0.03 * sr / hop)))  # past the attack
    loud = [i for i in range(first, bins) if env[i] >= 0.2 * top and i * hop + span <= b - a]
    if not loud:
        loud = [i for i in range(peak, bins) if i * hop + span <= b - a]
    if not loud:
        return None
    picks = [loud[int(k * (len(loud) - 1) / max(1, WINDOWS - 1))] for k in range(min(WINDOWS, len(loud)))]
    notes, aps = [], []
    ap = C.c_float()
    for i in sorted(set(picks)):
        at = a + i * hop
        win = (C.c_float * span).from_buffer(sample.data, at * 4)
        hz = lib.pk_yin(win, span, float(sr), low, high, C.byref(ap))
        if hz > 0 and ap.value < CLEAR:
            notes.append(note_of(hz))
            aps.append(ap.value)
    if len(notes) < max(2, (len(set(picks)) + 1) // 2):
        return None
    notes.sort()
    mid = notes[len(notes) // 2]
    agree = [n for n in notes if abs(n - mid) < 0.4]
    if len(agree) < max(2, len(notes) * 2 // 3):
        return None
    note = sum(agree) / len(agree)
    confidence = (len(agree) / len(set(picks))) * (1.0 - sorted(aps)[len(aps) // 2])
    hz = 440.0 * 2 ** ((note - 69) / 12)
    # A chord is periodic too, at a "fundamental" octaves below anything you
    # hear (C E G repeat together at a low C). If nothing below the 4th
    # harmonic is there, it is notes, not a tone: name the octave of the
    # lowest one, and say so through a lower confidence.
    mid_win = sorted(set(picks))[len(set(picks)) // 2]
    lowest = _lowest_harmonic(sample, a + mid_win * hop, span, hz)
    if lowest >= 4:
        octaves = int(math.log2(lowest))
        note += 12 * octaves
        hz *= 2 ** octaves
        confidence *= 0.6
    return Pitch(hz, note, round(max(0.0, min(1.0, confidence)), 3))


def _lowest_harmonic(sample, at: int, n: int, hz: float) -> int:
    """The lowest of the first eight harmonics of `hz` with real energy."""
    sr = sample.sample_rate
    xs = [sample.data[at + i] * (0.5 - 0.5 * math.cos(2 * math.pi * i / n)) for i in range(n)]
    mags = []
    for k in range(1, 9):
        f = hz * k
        if f >= sr / 2:
            break
        c = 2 * math.cos(2 * math.pi * f / sr)
        s1 = s2 = 0.0
        for x in xs:
            s1, s2 = x + c * s1 - s2, s1
        mags.append(math.sqrt(max(s1 * s1 + s2 * s2 - c * s1 * s2, 0.0)))
    top = max(mags) if mags else 0.0
    for k, m in enumerate(mags, 1):
        if m >= 0.25 * top:
            return k
    return 1
