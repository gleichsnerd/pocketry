"""The autosampler: play one slot's sound across the keys (and at several
velocities), cut each note into a file, and load the files into a "multi"
slot as a multisample — a synth patch frozen into recordings, to play for
almost no CPU, carry to another project, or layer.

    zones = audio.autosample("lead", "frozen")                 # every 6th key, C2 to C7
    zones = audio.autosample("pad", "frozen", notes=range(36, 97, 3),
                             velocities=(0.3, 0.7, 1.0), hold=3.0, release=2.0)

Rendering is a bounce (faster than real time, the device paused): every note
in one pass, spaced `hold + release` apart, only `source` sent notes. What is
recorded is what that slot sounds like in the mix — its channel's effects and
the master chain included. Each cut keeps its level (velocity layers stay
soft and loud), ends where the sound has died away, and gets a 5 ms fade at
each end. The files go in samples/autosampled/<name>/ and are named with
their note and layer ("Lead C3 v2.wav"), so they load again by name anywhere.
"""
from __future__ import annotations

import array
import math
import re
import wave
from pathlib import Path

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
SILENT = 10 ** (-70 / 20)   # below this the tail is cut


def note_name(n: int) -> str:
    return f"{NAMES[n % 12]}{n // 12 - 1}"


def plan(notes, velocities, hold: float, release: float, sample_rate: int) -> list:
    """(note, velocity, layer, start frame, off frame, end frame) for each cut."""
    span = int((hold + release) * sample_rate)
    out = []
    i = 0
    for layer, vel in enumerate(velocities):
        for note in notes:
            start = i * span + int(0.05 * sample_rate)   # a little air first: the first note's attack is whole
            out.append((int(note), float(vel), layer, start, start + int(hold * sample_rate), start + span))
            i += 1
    return out


def cut(frames: array.array, start: int, end: int, sample_rate: int) -> array.array:
    """Stereo int16 frames [start, end), the silent tail dropped, faded in
    and out over 5 ms."""
    seg = frames[2 * start:2 * end]
    last = len(seg) // 2
    floor = SILENT * 32767
    while last > 0 and max(abs(seg[2 * last - 2]), abs(seg[2 * last - 1])) < floor:
        last -= 1
    last = min(len(seg) // 2, last + int(0.01 * sample_rate))
    seg = seg[:2 * last]
    fade = min(int(0.005 * sample_rate), max(1, last // 4))
    for i in range(fade):
        g_in, g_out = i / fade, i / fade
        for c in range(2):
            seg[2 * i + c] = int(seg[2 * i + c] * g_in)
            j = 2 * (last - 1 - i) + c
            seg[j] = int(seg[j] * g_out)
    return seg


def autosample(audio, source: str, folder: Path, name: str, notes, velocities, hold: float,
               release: float) -> list[Path]:
    """Render, cut and write; returns the files, lowest note and softest layer first."""
    engine = audio.engine
    sr = engine.sample_rate
    slot = engine.slot(source).index
    cuts = plan(notes, velocities, hold, release, sr)
    total = cuts[-1][5] + int(0.05 * sr)
    folder.mkdir(parents=True, exist_ok=True)
    take = folder / ".take.wav"
    events = sorted([(c[3], "on", c[0], c[1]) for c in cuts] + [(c[4], "off", c[0], 0.0) for c in cuts])
    pos = {"done": 0, "next": 0}

    def before_block(n: int) -> None:
        # this block's notes, at their frames: the bounce thread may send while others are held back
        here = engine.frames
        while pos["next"] < len(events) and events[pos["next"]][0] < pos["done"] + n:
            at, kind, note, vel = events[pos["next"]]
            when = here + max(0, at - pos["done"])
            if kind == "on":
                engine.send_event(1, note, vel, slot=slot, when=when)
            else:
                engine.send_event(2, note, 0.0, slot=slot, when=when)
            pos["next"] += 1
        pos["done"] += n

    def prepare() -> None:
        pos["done"] = pos["next"] = 0

    audio.bounce(total / sr, take, prepare=prepare, before_block=before_block)
    with wave.open(str(take), "rb") as w:
        frames = array.array("h", w.readframes(w.getnframes()))
    take.unlink(missing_ok=True)
    layers = len(velocities)
    paths = []
    for note, vel, layer, start, _off, end in cuts:
        seg = cut(frames, start, end, sr)
        label = f" v{layer + 1}" if layers > 1 else ""
        path = folder / f"{name} {note_name(note)}{label}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(seg.tobytes())
        paths.append(path)
    return paths


def safe_name(text: str) -> str:
    """A folder- and file-safe name, without note-like words a loader would misread."""
    text = re.sub(r"[^A-Za-z0-9 _-]+", "", text).strip() or "Sound"
    return re.sub(r"(?<![A-Za-z])([A-Ga-g][#b]?-?\d)(?![\d])", "", text).strip() or "Sound"


def peak_db(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        a = array.array("h", w.readframes(w.getnframes()))
    pk = max((abs(x) for x in a), default=0) / 32767
    return 20 * math.log10(pk) if pk > 0 else -120.0
