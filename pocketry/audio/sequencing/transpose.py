"""The transposer: moves every following track's notes together, in key.

    tr = seq.transposer
    tr.key, tr.scale = 9, "MINOR"           # A minor
    tr.shift = 3                            # every note up three steps of the scale
    tr.progression = [0, 5, 3, 4]           # or: a step of the scale for each part ...
    tr.bars = 2                             # ... each lasting two bars, round and round
    seq.track("drums").follow = False       # drums stay where they are

A note is moved within the scale: its place in the scale is found (a note
outside it keeps its distance above the scale note just below), moved by the
shift, and turned back into a note, so a C major phrase shifted by one step plays the
D dorian shapes, never a wrong note. SHIFT and the progression add up. The
progression follows the transport from bar 1; while stopped, SHIFT alone.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SCALES = {
    "MAJOR": (0, 2, 4, 5, 7, 9, 11),
    "MINOR": (0, 2, 3, 5, 7, 8, 10),
    "DORIAN": (0, 2, 3, 5, 7, 9, 10),
    "MIXOLYDIAN": (0, 2, 4, 5, 7, 9, 10),
    "HARMONIC": (0, 2, 3, 5, 7, 8, 11),
    "PENTATONIC": (0, 2, 4, 7, 9),
    "MINOR PENT": (0, 3, 5, 7, 10),
    "CHROMATIC": tuple(range(12)),
}
SCALE_NAMES = tuple(SCALES)
PROGRESSION_MAX = 8


@dataclass
class Transposer:
    key: int = 0                     # 0 C .. 11 B
    scale: str = "MAJOR"
    shift: int = 0                   # steps of the scale, either way
    progression: list = field(default_factory=list)  # steps of the scale, one per part
    bars: int = 1                    # how long each part of the progression lasts
    on: bool = True

    @property
    def active(self) -> bool:
        return self.on and (self.shift != 0 or any(self.progression))

    def steps_at(self, beat: float | None) -> int:
        """The total shift, in steps of the scale, at `beat` (None: stopped)."""
        total = self.shift
        if self.progression and beat is not None:
            part = int(max(0.0, beat) // (4.0 * max(1, self.bars))) % len(self.progression)
            total += int(self.progression[part])
        return total

    def move(self, note: int, steps: int) -> int:
        """`note` moved `steps` steps of the scale (see the module's doc)."""
        if not steps:
            return note
        sc = SCALES.get(self.scale, SCALES["MAJOR"])
        n = len(sc)
        rel = note - self.key
        octave, pc = divmod(rel, 12)
        degree = max(i for i, s in enumerate(sc) if s <= pc)   # the scale note at or just below
        off = pc - sc[degree]                                  # how far above it (0 when in the scale)
        total = degree + steps
        o2, d2 = divmod(total, n)
        return max(0, min(127, self.key + 12 * (octave + o2) + sc[d2] + off))

    def steps_for(self, note: int) -> int:
        """How many steps of the scale `note` is from the key's root: what
        playing that key while transposing by hand shifts by."""
        sc = SCALES.get(self.scale, SCALES["MAJOR"])
        octave, pc = divmod(note - self.key - 60, 12)
        return octave * len(sc) + max(i for i, s in enumerate(sc) if s <= pc)

    def to_dict(self) -> dict:
        return {"key": self.key, "scale": self.scale, "shift": self.shift,
                "progression": list(self.progression), "bars": self.bars, "on": self.on}

    def load_dict(self, d: dict) -> None:
        self.key = int(d.get("key", 0)) % 12
        self.scale = d.get("scale", "MAJOR") if d.get("scale") in SCALES else "MAJOR"
        self.shift = max(-14, min(14, int(d.get("shift", 0))))
        self.progression = [max(-7, min(7, int(v))) for v in d.get("progression", [])][:PROGRESSION_MAX]
        self.bars = max(1, min(8, int(d.get("bars", 1))))
        self.on = bool(d.get("on", True))
