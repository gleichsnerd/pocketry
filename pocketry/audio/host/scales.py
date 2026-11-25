"""Scales: what the transposer, the dice and scale-locked keys share.

    SCALES["DORIAN"]            # steps of the scale, in semitones from its root
    snap(61, 0, "MAJOR")        # 60: the scale note nearest a note
    fold(62, 9, "MINOR PENT")   # every key a step of the scale, middle C the root
    scale_notes(2, "DORIAN", 60, 8)
"""
from __future__ import annotations

SCALES = {
    "MAJOR": (0, 2, 4, 5, 7, 9, 11),
    "MINOR": (0, 2, 3, 5, 7, 8, 10),
    "DORIAN": (0, 2, 3, 5, 7, 9, 10),
    "MIXOLYDIAN": (0, 2, 4, 5, 7, 9, 10),
    "HARMONIC": (0, 2, 3, 5, 7, 8, 11),
    "PHRYGIAN": (0, 1, 3, 5, 7, 8, 10),
    "LYDIAN": (0, 2, 4, 6, 7, 9, 11),
    "PENTATONIC": (0, 2, 4, 7, 9),
    "MINOR PENT": (0, 3, 5, 7, 10),
    "CHROMATIC": tuple(range(12)),
}

def snap(note: int, key: int, scale: str) -> int:
    """The scale note nearest `note` (the lower one when two are as near)."""
    sc = SCALES.get(scale, SCALES["MAJOR"])
    for d in range(12):
        for cand in (note - d, note + d):
            if 0 <= cand <= 127 and (cand - key) % 12 in sc:
                return cand
    return note


def fold(note: int, key: int, scale: str, root: int = 60) -> int:
    """Every key a step of the scale: `root` plays the key's root, the next
    key up the next scale note, and so on (no keys out of the scale, none dead)."""
    sc = SCALES.get(scale, SCALES["MAJOR"])
    octave, degree = divmod(note - root, len(sc))
    base = root - (root - key) % 12   # the key's root at or below `root`
    return max(0, min(127, base + 12 * octave + sc[degree]))


def scale_notes(key: int, scale: str, low: int = 48, count: int = 16) -> list:
    """`count` notes of the scale from `low` up (for pads that only play the scale)."""
    sc = SCALES.get(scale, SCALES["MAJOR"])
    out, n = [], low
    while len(out) < count and n <= 127:
        if (n - key) % 12 in sc:
            out.append(n)
        n += 1
    return out



CHORDS = ("OFF", "POWER", "OCTAVE", "TRIAD", "SEVENTH", "SUS", "STACK")


def chord(note: int, kind: str, key: int | None = None, scale: str | None = None) -> list:
    """The notes one key plays with chord keys on. TRIAD and SEVENTH stack
    scale steps (thirds of `scale` in `key`, so the chord fits; a note out of
    the scale is snapped first); with no scale, major and dominant shapes.
    POWER root and fifth, OCTAVE root and octave, SUS root, fourth and fifth,
    STACK three fourths."""
    kind = kind.upper()
    if kind in ("OFF", ""):
        return [note]
    fixed = {"POWER": (0, 7), "OCTAVE": (0, 12), "SUS": (0, 5, 7), "STACK": (0, 5, 10)}
    if kind in fixed:
        return [min(127, note + i) for i in fixed[kind]]
    if kind not in ("TRIAD", "SEVENTH"):
        raise ValueError(f"chord one of {', '.join(CHORDS)}")
    count = 3 if kind == "TRIAD" else 4
    if key is None or scale is None or scale == "CHROMATIC":
        shape = (0, 4, 7, 10)[:count]
        return [min(127, note + i) for i in shape]
    root = snap(note, key, scale)
    run = scale_notes(key, scale, root, 2 * count)
    return [min(127, n) for n in run[0:2 * count:2]]
