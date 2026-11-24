"""Tunings: Scala scale (.scl) and keyboard mapping (.kbm) files, and a few
tunings built in, turned into what the engine plays — 128 offsets from equal
temperament, one per key (pk_engine_set_tuning).

    t = Tuning.scl(Path("bp.scl").read_text())
    audio.set_tuning("lead", t, root=60)           # middle C plays degree 0
    audio.set_tuning("lead", "JUST", root=57)      # a built-in one, from A
    audio.set_tuning("lead", None)                 # back to equal temperament

A .scl lists a scale's degrees above 1/1, as cents (a number with a '.') or a
ratio ("3/2", "2"); the last is the period, usually 2/1. A .kbm says which
keys play which degree and where the pitch is pinned. With no .kbm, every key
plays the next degree, `root` plays degree 0 and A4 (key 69) keeps 440 Hz —
the pitch key 69 would have from that mapping, the reference moved to 440.

The poly engines, FM, OSC and STRING follow a tuning; samplers, drums and
the granular engines (which play pads or a pitch control, not keys) do not.
Scale lock picks the key before the tuning maps it to a pitch.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path


def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if not ln.strip().startswith("!")]


def _cents(token: str) -> float:
    token = token.split()[0]
    if "." in token:
        return float(token)
    r = Fraction(token)
    if r <= 0:
        raise ValueError(f"a ratio must be above 0: {token}")
    return 1200.0 * math.log2(float(r))


@dataclass
class Tuning:
    """A scale: `degrees` in cents above degree 0, `period` (cents) where
    it repeats. Degree 0 is 0 cents and is not in `degrees`."""
    name: str
    degrees: list[float]
    period: float = 1200.0
    text: str = ""            # the .scl it came from, for projects
    kbm: "Mapping | None" = None

    @classmethod
    def scl(cls, text: str, name: str | None = None) -> "Tuning":
        lines = _lines(text)
        if len(lines) < 2:
            raise ValueError("not a Scala file: it needs a description and a count")
        desc = lines[0]
        try:
            count = int(lines[1].split()[0])
        except (ValueError, IndexError):
            raise ValueError(f"the note count is not a number: {lines[1]!r}") from None
        pitches = [_cents(ln) for ln in lines[2:] if ln][:count]
        if len(pitches) != count:
            raise ValueError(f"{count} pitches promised, {len(pitches)} found")
        if count == 0:
            return cls(name or desc or "unison", [], 1200.0, text)
        period = pitches[-1]
        if period <= 0:
            raise ValueError("the period (the last pitch) must be above 1/1")
        return cls(name or desc or "scale", pitches[:-1], period, text)

    @classmethod
    def equal(cls, steps: int, period: float = 1200.0, name: str | None = None) -> "Tuning":
        size = period / steps
        text = (f"! {steps} equal steps\n{name or f'{steps}-EDO'}\n {steps}\n"
                + "".join(f" {size * k:.5f}\n" for k in range(1, steps + 1)))
        return cls.scl(text, name)

    @classmethod
    def load(cls, path, kbm_path=None) -> "Tuning":
        path = Path(path)
        t = cls.scl(path.read_text(encoding="utf-8", errors="replace"), path.stem)
        if kbm_path:
            t.kbm = Mapping.kbm(Path(kbm_path).read_text(encoding="utf-8", errors="replace"))
        return t

    @property
    def size(self) -> int:
        """Degrees per period, degree 0 included."""
        return len(self.degrees) + 1

    def degree_cents(self, d: int) -> float:
        n = self.size
        octave, step = divmod(d, n)
        return octave * self.period + (0.0 if step == 0 else self.degrees[step - 1])

    def offsets(self, root: int = 60, ref_key: int = 69, ref_hz: float = 440.0) -> list[float]:
        """128 offsets from equal temperament (semitones). With a .kbm, it
        decides; otherwise `root` plays degree 0 and `ref_key` sounds
        `ref_hz`. A key the mapping leaves out keeps its equal pitch."""
        m = self.kbm or Mapping(first=0, last=127, middle=root, ref_key=ref_key, ref_hz=ref_hz,
                                octave_degree=self.size, keys=[])
        ref_c = self._key_cents(m, m.ref_key)
        if ref_c is None:
            ref_c = self._key_cents(m, m.middle) or 0.0
            ref_c += 100.0 * (m.ref_key - m.middle)
        out = []
        for k in range(128):
            c = self._key_cents(m, k) if m.first <= k <= m.last else None
            if c is None:
                out.append(0.0)
                continue
            hz = m.ref_hz * 2.0 ** ((c - ref_c) / 1200.0)
            out.append(round(12.0 * math.log2(hz / 440.0) + 69.0 - k, 6))
        return out

    def _key_cents(self, m: "Mapping", k: int) -> float | None:
        if not m.keys:  # every key the next degree
            return self.degree_cents(k - m.middle)
        rounds, i = divmod(k - m.middle, len(m.keys))
        d = m.keys[i]
        if d is None:
            return None
        return self.degree_cents(rounds * m.octave_degree + d)

    def to_dict(self) -> dict:
        return {"name": self.name, "scl": self.text, "kbm": self.kbm.text if self.kbm else None}

    @classmethod
    def from_dict(cls, d: dict) -> "Tuning":
        t = cls.scl(d["scl"], d.get("name"))
        if d.get("kbm"):
            t.kbm = Mapping.kbm(d["kbm"])
        return t


@dataclass
class Mapping:
    """A Scala keyboard mapping (.kbm). `keys` holds one degree per key in
    the repeating pattern (None: the key is not mapped); empty means every
    key plays the next degree."""
    first: int = 0
    last: int = 127
    middle: int = 60
    ref_key: int = 69
    ref_hz: float = 440.0
    octave_degree: int = 12
    keys: list = field(default_factory=list)
    text: str = ""

    @classmethod
    def kbm(cls, text: str) -> "Mapping":
        lines = [ln for ln in _lines(text) if ln]
        if len(lines) < 7:
            raise ValueError("a .kbm needs seven header lines")
        h = [ln.split()[0] for ln in lines[:7]]
        try:
            size, first, last, middle, ref_key = (int(x) for x in h[:5])
            ref_hz, octave_degree = float(h[5]), int(h[6])
        except ValueError:
            raise ValueError("a .kbm header line is not a number") from None
        keys = []
        for ln in lines[7:7 + size]:
            tok = ln.split()[0]
            keys.append(None if tok.lower() == "x" else int(tok))
        keys += [None] * (size - len(keys))  # missing entries are unmapped
        if ref_hz <= 0:
            raise ValueError("the reference frequency must be above 0")
        return cls(max(0, first), min(127, last), middle, ref_key, ref_hz, octave_degree, keys, text)


def _scl(name: str, pitches: str) -> str:
    ps = pitches.split()
    return f"! built in\n{name}\n {len(ps)}\n" + "".join(f" {p}\n" for p in ps)


# Built-in tunings, as Scala text so they go through the same reader
FACTORY_TEXT = {
    "JUST": _scl("5-limit just intonation", "16/15 9/8 6/5 5/4 4/3 45/32 3/2 8/5 5/3 9/5 15/8 2/1"),
    "PYTHAGOREAN": _scl("Pythagorean", "256/243 9/8 32/27 81/64 4/3 729/512 3/2 128/81 27/16 16/9 243/128 2/1"),
    "MEANTONE": _scl("Quarter-comma meantone", "76.049 193.157 310.265 386.314 503.422 579.471 696.578 "
                                               "772.627 889.735 1006.843 1082.892 1200.0"),
    "WELL": _scl("Werckmeister III", "90.225 192.180 294.135 390.225 498.045 588.270 696.090 792.180 "
                                     "888.270 996.090 1092.180 1200.0"),
    "QUARTER": Tuning.equal(24, name="24-EDO quarter tones").text,
    "19-EDO": Tuning.equal(19, name="19-EDO").text,
    "SLENDRO": Tuning.equal(5, name="5-EDO slendro-like").text,
    "TRITAVE": Tuning.equal(13, 1200.0 * math.log2(3), name="Bohlen-Pierce (13 steps of 3/1)").text,
}
FACTORY = ("EQUAL",) + tuple(FACTORY_TEXT)


def resolve(tuning) -> Tuning | None:
    """A Tuning, a built-in name, a path to a .scl, a dict from a project, or
    None / "EQUAL" (equal temperament)."""
    if tuning is None or isinstance(tuning, Tuning):
        return tuning
    if isinstance(tuning, dict):
        return Tuning.from_dict(tuning)
    if isinstance(tuning, str) and tuning.upper() == "EQUAL":
        return None
    if isinstance(tuning, str) and tuning.upper() in FACTORY_TEXT:
        return Tuning.scl(FACTORY_TEXT[tuning.upper()], tuning.upper())
    path = Path(tuning)
    if path.suffix.lower() == ".scl" and path.is_file():
        kbm = path.with_suffix(".kbm")
        return Tuning.load(path, kbm if kbm.is_file() else None)
    raise ValueError(f"no tuning {tuning!r}: one of {', '.join(FACTORY)}, or a .scl file")
