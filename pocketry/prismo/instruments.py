"""Instruments other programs made, read as zones (recorded.py) for "sampled" and "kit":

  .sf2 .sf3   SoundFonts: every preset in one
  .sfz        a text file beside its recordings
  .xpm        Akai MPC programs, keygroups and drums, beside their recordings

    for c in contents("GeneralUser.sf2"):
        print(c.id, c.name, c.drums)
    got = read("GeneralUser.sf2", "0:4")
    load_zones(engine, "s", got.zones)          # and got.values: the sampler's controls to go with them

Only what's asked for is read off the disk, so a big font costs no more than
the preset chosen. What the sampler has one of for the whole instrument
(envelope, filter) is taken from the zone nearest middle C. Left out: a
SoundFont's own LFOs and modulators, .sfz effects and curves, and an MPC
program's envelopes and filters (its file doesn't say what their numbers mean).
"""
from __future__ import annotations

import array
import ctypes as C
import math
import mmap
import os
import re
import struct
import tempfile
import wave  # noqa: F401 -- the plain reader load_sample falls back on
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..audio.host.multisample import root_from_name
from ..audio.host.native import engine_lib
from .recorded import FORWARD, OFF, SUSTAIN, Zone
from ..audio.host.samples import Sample, load_sample

KINDS = (".sf2", ".sf3", ".sfz", ".xpm")
ROOM = 16_000_000                  # floats an instrument may take in memory: 64 MB
LONGEST = 30.0                     # seconds of any one recording
# General MIDI's drums in the order of sixteen pads: kick, rim, snare, clap, closed hat, open hat, three toms,
# crash, ride, cowbell, shaker, deep kick, second snare, pedal hat
GM_PADS = (36, 37, 38, 39, 42, 46, 45, 47, 50, 49, 51, 56, 70, 35, 40, 44)


@dataclass(frozen=True)
class Choice:
    id: str
    name: str
    drums: bool = False


@dataclass
class Instrument:
    zones: list
    values: dict = field(default_factory=dict)     # the sampler's controls: amp_attack, cutoff ...
    drums: bool = False
    left_out: int = 0                              # places left out to fit in memory, or whose recording's missing


def contents(path) -> list:
    """What a file has in it: [Choice]. Quick: no sound is read."""
    path = Path(path)
    kind = path.suffix.lower()
    if kind in (".sf2", ".sf3"):
        with _Font(path) as f:
            return f.presets()
    if kind == ".xpm":
        return [Choice("", path.stem, _program(path).get("type", "").lower() == "drum")]
    if kind == ".sfz":
        return [Choice("", path.stem)]
    raise ValueError(f"{path.name} isn't a SoundFont, SFZ or MPC program")


def settings(path, choice: str = "") -> dict:
    """The sampler's controls an instrument asks for, without reading its sound."""
    return _read(Path(path), choice, None).values


def read(path, choice: str = "", room: int = ROOM) -> Instrument:
    got = _read(Path(path), choice, room)
    if not got.zones:
        raise ValueError("none of its recordings could be found" if got.left_out else "there's nothing in it to play")
    return got


def read_pads(path, choice: str = "", room: int = ROOM) -> list:
    """An instrument as sixteen drum pads: [(pad, sound, softest, hardest, turn)] for recorded.load_layers."""
    got = read(path, choice, room)
    first = 36
    keys = [first + i for i in range(16)] if Path(path).suffix.lower() == ".xpm" else GM_PADS
    out = []
    for pad, key in enumerate(keys):
        here = [z for z in got.zones if z.lo <= key <= z.hi]
        edges = sorted({z.soft for z in here} | {min(1.0, z.hard + 1e-4) for z in here if z.hard < .999})
        for i, soft in enumerate(edges):
            hard = edges[i + 1] - 1e-4 if i + 1 < len(edges) else 1.0
            mid = (soft + hard) / 2
            on = [z for z in here if z.soft <= mid <= z.hard]
            for turn in sorted({z.turn for z in on if z.robin}) or [0]:
                together = [z for z in on if not z.robin or z.turn == turn]
                if together:
                    out.append((pad, _together(together, key), soft, hard, turn))
    if not out:
        raise ValueError("it has no drums where drums go")
    return out


def _together(zones: list, key: int) -> Sample:
    """What these zones sound like at one key, as one recording."""
    parts = []
    for z in zones[:4]:
        s, end = z.sound, z.end or z.sound.frames
        ch = len(s.data) // max(1, s.frames)
        a = array.array("f")
        a.frombytes(memoryview(s.data).cast("B")[4 * ch * z.start:4 * ch * end])
        rate = s.sample_rate * 2 ** (((key - z.root) * z.follow + z.tune) / 12)
        parts.append((a, ch, rate, 10 ** (z.gain / 20), z.pan))
    rate = parts[0][2]
    if len(parts) == 1 and abs(parts[0][3] - 1) < .01 and abs(parts[0][4]) < .05:
        a, ch = parts[0][:2]
        return Sample((C.c_float * len(a)).from_buffer(a), len(a) // ch, rate, "", ch)
    lib, n = engine_lib(), max(int(len(a) / ch * rate / r) for a, ch, r, _g, _p in parts)
    out = array.array("f", bytes(8 * n))
    for a, ch, r, gain, pan in parts:
        for side in (0, 1):
            one = a[side::2] if ch == 2 else a[:]
            if abs(r - rate) > .5:
                m = min(n, int(len(one) * rate / r))
                to = array.array("f", bytes(4 * m))
                lib.pk_resample((C.c_float * len(one)).from_buffer(one), len(one), rate / r, (C.c_float * m).from_buffer(to), m)
                one = to
            g = gain * min(1.0, 1 + pan if side == 0 else 1 - pan)
            was = out[side::2]
            for i, x in enumerate(one[:n]):
                was[i] += g * x
            out[side::2] = was
    return Sample((C.c_float * len(out)).from_buffer(out), n, rate, "", 2)


def _read(path: Path, choice: str, room: int | None) -> Instrument:
    kind = path.suffix.lower()
    if kind in (".sf2", ".sf3"):
        with _Font(path) as f:
            return f.read(choice, room)
    if kind == ".sfz":
        return _sfz(path, room)
    if kind == ".xpm":
        return _xpm(path, room)
    raise ValueError(f"{path.name} isn't a SoundFont, SFZ or MPC program")


def _strength(lo: int, hi: int) -> tuple:
    """MIDI strengths as the sampler's 0..1, meeting half way between two of them."""
    return 0.0 if lo <= 1 else (lo - .5) / 127, 1.0 if hi >= 127 else (hi + .4999) / 127


def _fit(places: list, size, room: int) -> list:
    """Fewer places, until their recordings fit: strengths go first (the hardest stay), then every
    other key, its neighbours reaching across. `places`: Zones whose sound isn't read yet."""
    def total(zs):
        return sum({z.sound: size(z.sound) for z in zs}.values())
    while total(places) > room and len({(z.soft, z.hard) for z in places}) > 1:
        soft = min({(z.soft, z.hard) for z in places})
        gone = [z for z in places if (z.soft, z.hard) == soft]
        places = [z for z in places if (z.soft, z.hard) != soft]
        for z in places:                                    # who's above it takes its strengths too
            if z.soft <= soft[1] + .01 and any(g.lo <= z.hi and z.lo <= g.hi for g in gone):
                z.soft = 0.0
    while total(places) > room:
        spans = sorted({(z.lo, z.hi) for z in places})
        if len(spans) < 3:
            raise ValueError("it's too big for this machine's memory")
        kept = spans[::2]
        reach = {k: (0 if i == 0 else (kept[i - 1][1] + k[0]) // 2 + 1, 127 if i + 1 == len(kept) else (k[1] + kept[i + 1][0]) // 2)
                 for i, k in enumerate(kept)}
        places = [replace(z, lo=reach[(z.lo, z.hi)][0], hi=reach[(z.lo, z.hi)][1]) for z in places if (z.lo, z.hi) in reach]
    return places


# ---- SoundFonts ------------------------------------------------------------------------------------------
_START, _END, _LOOP, _LOOPEND, _START_C, _FC, _FQ, _END_C, _PAN = 0, 1, 2, 3, 4, 8, 9, 12, 17
_DELAY, _ATTACK, _HOLD, _DECAY, _SUSTAIN, _RELEASE = 33, 34, 35, 36, 37, 38
_INSTRUMENT, _KEYS, _VELS, _LOOP_C, _ATTEN, _LOOPEND_C, _COARSE, _FINE, _SAMPLE, _MODES = 41, 43, 44, 45, 48, 50, 51, 52, 53, 54
_SCALE, _CHOKE, _ROOT = 56, 57, 58
_PLAIN = {_FC: 13500, _DELAY: -12000, _ATTACK: -12000, _HOLD: -12000, _DECAY: -12000, _RELEASE: -12000, _SCALE: 100, _ROOT: -1}
_NOT_IN_A_PRESET = {_START, _END, _LOOP, _LOOPEND, _START_C, _END_C, _LOOP_C, _LOOPEND_C, _MODES, _CHOKE, _ROOT}


class _Font:
    """A SoundFont, open. Its tables are read a record at a time, where they lie."""

    def __init__(self, path: Path):
        self.path = path
        self.file = open(path, "rb")
        try:
            self.m = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            self.file.close()
            raise ValueError("the file is empty") from None
        try:
            if self.m[:4] != b"RIFF" or self.m[8:12] != b"sfbk":
                raise ValueError("it isn't a SoundFont")
            self.at = {}
            self._walk(12, min(len(self.m), 8 + struct.unpack_from("<I", self.m, 4)[0]))
            if not {b"phdr", b"pbag", b"pgen", b"inst", b"ibag", b"igen", b"shdr", b"smpl"} <= set(self.at):
                raise ValueError("the SoundFont is incomplete")
        except (struct.error, ValueError):
            self.close()
            raise

    def _walk(self, at: int, end: int) -> None:
        while at + 8 <= end:
            name, n = self.m[at:at + 4], struct.unpack_from("<I", self.m, at + 4)[0]
            if name == b"LIST":
                self._walk(at + 12, min(end, at + 8 + n))
            else:
                self.at[name] = (at + 8, min(n, len(self.m) - at - 8))
            at += 8 + n + (n & 1)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.close()

    def close(self) -> None:
        self.m.close()
        self.file.close()

    def _row(self, table: bytes, fmt: str, i: int) -> tuple:
        at, n = self.at[table]
        size = struct.calcsize(fmt)
        if not 0 <= i < n // size:
            raise ValueError("the SoundFont is damaged")
        return struct.unpack_from(fmt, self.m, at + i * size)

    def _count(self, table: bytes, size: int) -> int:
        return self.at[table][1] // size

    PHDR, INST, SHDR = "<20sHHHIII", "<20sH", "<20s5IBbHH"

    def presets(self) -> list:
        out = []
        for i in range(self._count(b"phdr", 38) - 1):                 # (the last is a full stop)
            name, prog, bank = self._row(b"phdr", self.PHDR, i)[:3]
            out.append((bank, prog, Choice(f"{bank}:{prog}", _text(name) or f"{bank}:{prog}", bank == 128)))
        return [c for _b, _p, c in sorted(out, key=lambda x: x[:2])]

    def _bags(self, bags: bytes, gens: bytes, a: int, b: int) -> list:
        """The zones from one bag to another, each {what: value}, with what's said for all of them put in."""
        out, common = [], {}
        last = _INSTRUMENT if bags == b"pbag" else _SAMPLE
        for i in range(a, b):
            g0, g1 = self._row(bags, "<HH", i)[0], self._row(bags, "<HH", i + 1)[0]
            zone = {}
            for g in range(g0, g1):
                what, value = self._row(gens, "<Hh", g)
                zone[what] = value & 0xffff if what in (_KEYS, _VELS, last) else value
            if last in zone:
                out.append({**common, **zone})
            elif i == a:
                common = zone
        return out

    def read(self, choice: str, room: int | None) -> Instrument:
        bank, _, prog = choice.partition(":")
        rows = [self._row(b"phdr", self.PHDR, i) for i in range(self._count(b"phdr", 38))]
        i = next((i for i, r in enumerate(rows[:-1]) if (str(r[2]), str(r[1])) == (bank, prog)), None)
        if i is None:
            raise ValueError("that sound isn't in the SoundFont any more")
        found = []
        for p in self._bags(b"pbag", b"pgen", rows[i][3], rows[i + 1][3]):
            n = p[_INSTRUMENT]
            for z in self._bags(b"ibag", b"igen", self._row(b"inst", self.INST, n)[1], self._row(b"inst", self.INST, n + 1)[1]):
                keys, vels = _meet(p.get(_KEYS), z.get(_KEYS)), _meet(p.get(_VELS), z.get(_VELS))
                if keys and vels:
                    g = {**_PLAIN, **z}
                    for what, x in p.items():
                        if what not in _NOT_IN_A_PRESET and what not in (_KEYS, _VELS, _INSTRUMENT, _SAMPLE):
                            g[what] = g.get(what, 0) + x
                    found.append((keys, vels, g))
        places, gens = [], []
        for keys, vels, g in found:
            head = self._row(b"shdr", self.SHDR, g[_SAMPLE])
            _n, start, end, loop, loopend, rate, root, cents, _link, kind = head
            if kind & 0x8000 or end <= start or not rate:             # a sound in a card's own memory
                continue
            packed = bool(kind & 0x10)                                 # .sf3: its loop's from its own start
            base = 0 if packed else start
            a = g.get(_START, 0) + 32768 * g.get(_START_C, 0)
            b = 0 if packed else end - start + g.get(_END, 0) + 32768 * g.get(_END_C, 0)
            la = loop - base + g.get(_LOOP, 0) + 32768 * g.get(_LOOP_C, 0)
            lb = loopend - base + g.get(_LOOPEND, 0) + 32768 * g.get(_LOOPEND_C, 0)
            mode = {1: FORWARD, 3: SUSTAIN}.get(g.get(_MODES, 0) & 3, OFF)
            note = g[_ROOT] if 0 <= g[_ROOT] <= 127 else root if root <= 127 else 60
            soft, hard = _strength(*vels)
            z = Zone((g[_SAMPLE],), note, keys[0], keys[1], soft, hard,
                     max(0, a), max(0, b), mode if lb > la + 1 else OFF, max(0, la), max(0, lb), follow=g[_SCALE] / 100, tune=g.get(_COARSE, 0) + (g.get(_FINE, 0) + cents) / 100,
                     gain=-.04 * max(0, g.get(_ATTEN, 0)), choke=g.get(_CHOKE, 0), pan=max(-1.0, min(1.0, g.get(_PAN, 0) / 500)))
            places.append(z)
            gens.append(g)
        drums = bank == "128"
        values = self._values(places, gens, drums)
        if room is None or not places:
            return Instrument(places, values, drums)
        places = self._pairs(places)
        was = len(places)
        places = _fit(places, lambda k: self._size(k), room)
        sounds = {}
        for z in places:
            if z.sound not in sounds:
                sounds[z.sound] = self._sound(z.sound)
            z.sound = sounds[z.sound]
        return Instrument(places, values, drums, was - len(places))

    @staticmethod
    def _values(places: list, gens: list, drums: bool) -> dict:
        if not places:
            return {}
        _z, g = min(zip(places, gens), key=lambda x: (not x[0].lo <= 60 <= x[0].hi, abs(x[0].lo + x[0].hi - 120), -x[0].hard))
        secs = lambda what: 0.0 if g[what] <= -11950 else 2 ** (g[what] / 1200)          # noqa: E731
        out = {"amp_attack": max(.001, secs(_ATTACK)), "amp_hold": secs(_HOLD), "amp_sustain": 10 ** (-max(0, g.get(_SUSTAIN, 0)) / 200),
               "amp_decay": max(.001, .6 * secs(_DECAY)), "amp_release": max(.01, .6 * secs(_RELEASE)),     # they count to -100 dB, it to -60
               "vel_amp": 1.0, "filter": 1.0}
        if out["amp_sustain"] < .001:
            out["amp_sustain"] = 0.0
        if g[_FC] < 13500:
            out["cutoff"] = min(20000.0, 8.176 * 2 ** (g[_FC] / 1200))
            out["resonance"] = min(.9, max(0.0, g.get(_FQ, 0) / 10 / 40))
        return {k: round(v, 5) for k, v in out.items()}

    def _pairs(self, places: list) -> list:
        """A left and a right that go together become one stereo place: half the work to play."""
        out, waiting = [], {}
        for z in places:
            head = self._row(b"shdr", self.SHDR, z.sound[0])
            if head[9] & 0x10 or not head[9] & 6 or abs(z.pan) < .9:
                out.append(z)
                continue
            same = (z.lo, z.hi, z.soft, z.hard, z.root, round(z.tune, 3), z.start, z.end, z.loop, z.loop_start, z.loop_end, round(z.gain, 1), head[5])
            other = waiting.pop((*same, head[8]), None)
            if other is None:
                waiting[(*same, z.sound[0])] = z
                out.append(z)
            elif other.pan * z.pan < 0:
                left, right = (other, z) if other.pan < 0 else (z, other)
                out[out.index(other)] = replace(left, sound=(left.sound[0], right.sound[0]), pan=0.0)
            else:
                out.append(z)
        return out

    def _size(self, key: tuple) -> int:
        return sum((h := self._row(b"shdr", self.SHDR, i))[2] - h[1] if not self._row(b"shdr", self.SHDR, i)[9] & 0x10 else
                   10 * (self._row(b"shdr", self.SHDR, i)[2] - self._row(b"shdr", self.SHDR, i)[1]) // 2 for i in key)

    def _sound(self, key: tuple) -> Sample:
        parts, rate = [], 44100
        for i in key:
            _n, start, end, _a, _b, rate, _r, _c, _l, kind = self._row(b"shdr", self.SHDR, i)
            at, n = self.at[b"smpl"]
            if kind & 0x10:                                   # Ogg Vorbis, whole, in the middle of the file
                fd, tmp = tempfile.mkstemp(".ogg")
                try:
                    with os.fdopen(fd, "wb") as f:
                        f.write(self.m[at + start:at + min(n, end)])
                    s = load_sample(tmp, LONGEST)
                finally:
                    os.unlink(tmp)
                return s
            end = min(end, n // 2, start + int(LONGEST * rate))
            if end <= start:
                raise ValueError("the SoundFont is damaged")
            raw = self.m[at + 2 * start:at + 2 * end]
            f = (C.c_float * (end - start))()
            engine_lib().pk_s16_to_mono_f32((C.c_int16 * (end - start)).from_buffer_copy(raw), end - start, 1, f)
            parts.append(f)
        if len(parts) == 1:
            return Sample(parts[0], len(parts[0]), rate)
        n = min(map(len, parts))
        both = array.array("f", bytes(8 * n))
        for side, f in enumerate(parts):
            one = array.array("f")
            one.frombytes(memoryview(f).cast("B")[:4 * n])
            both[side::2] = one
        return Sample((C.c_float * (2 * n)).from_buffer(both), n, rate, "", 2)


def _text(b: bytes) -> str:
    return b.split(b"\0")[0].decode("latin-1").strip()


def _meet(a: int | None, b: int | None) -> tuple | None:
    """Two ranges (low byte, high byte) both hold: (lowest, highest), or None if they don't touch."""
    lo, hi = 0, 127
    for r in (a, b):
        if r is not None:
            lo, hi = max(lo, r & 0xff), min(hi, r >> 8)
    return (lo, hi) if lo <= hi else None


# ---- recordings beside a file ------------------------------------------------------------------------------
class _Beside:
    """Finds an instrument's recordings, whatever case or slashes they were written with."""

    def __init__(self, home: Path):
        self.home, self.folders = home, {}

    def _names(self, folder: Path) -> dict:
        if folder not in self.folders:
            try:
                self.folders[folder] = {p.name.lower(): p for p in sorted(folder.iterdir())}
            except OSError:
                self.folders[folder] = {}
        return self.folders[folder]

    def find(self, name: str, endings=("",)) -> Path | None:
        at, parts = self.home, [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
        for i, p in enumerate(parts):
            if p == "..":
                at = at.parent
                continue
            last = i + 1 == len(parts)
            at = next((x for e in (endings if last else ("",)) if (x := self._names(at).get((p + e).lower()))), None)
            if at is None:
                return None
        return at if at.is_file() else None


def _smpl(path: Path) -> dict:
    """What a WAV says of itself: {"root", "loop": (first, one past the last)}. Empty for anything else."""
    out = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"RIFF" or f.read(8)[4:] != b"WAVE":
                return out
            while len(head := f.read(8)) == 8:
                n = struct.unpack("<I", head[4:])[0]
                if head[:4] == b"smpl":
                    b = f.read(min(n, 60))
                    if len(b) >= 36:
                        unity, fraction, _f, _o, loops = struct.unpack_from("<5I", b, 12)
                        if 0 < unity <= 127:
                            out["root"] = unity + fraction / 2 ** 32
                        if loops and len(b) >= 60:
                            a, z = struct.unpack_from("<2I", b, 44)
                            if z > a:
                                out["loop"] = (a, z + 1)
                    return out
                f.seek(n + (n & 1), 1)
    except (OSError, struct.error):
        pass
    return out


def _load(places: list, room: int) -> tuple:
    """Read the recordings places name by path. ([zones], how many went without)."""
    def size(p):
        return p.stat().st_size // 2 if p.suffix.lower() == ".wav" else p.stat().st_size * 3
    was, places, sounds, out = len(places), _fit(places, size, room), {}, []
    for z in places:
        if z.sound not in sounds:
            try:
                sounds[z.sound] = load_sample(z.sound, LONGEST, stereo=True)
            except ValueError:
                sounds[z.sound] = None
        if sounds[z.sound] is not None:
            z.sound = sounds[z.sound]
            out.append(z)
    return out, was - len(out)


# ---- .sfz ---------------------------------------------------------------------------------------------------
_TAG = re.compile(r"<(\w+)>|([\w$]+)=(.*?)(?=\s+[\w$]+=|\s*<\w+>|\s*$)", re.M)


def _note(text: str, else_: int = -1) -> int:
    text = text.strip()
    try:
        return int(float(text))
    except ValueError:
        m = re.fullmatch(r"([a-gA-G])([#b]?)(-?\d+)", text)
        return {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}[m[1].lower()] + {"#": 1, "b": -1}.get(m[2], 0) + 12 * int(m[3]) + 12 if m else else_


def _sfz_text(path: Path, files: _Beside, defined: dict, deep: int = 0) -> str:
    text = re.sub(r"/\*.*?\*/", " ", path.read_text(encoding="utf-8", errors="replace"), flags=re.S)
    out = []
    for line in text.splitlines():
        line = line.split("//")[0].rstrip()
        for m in re.finditer(r"#define\s+\$(\w+)\s+(\S+)", line):
            defined[m[1]] = m[2]
        line = re.sub(r"#define\s+\$\w+\s+\S+", "", line)
        for k in sorted(defined, key=len, reverse=True):
            line = line.replace(f"${k}", defined[k])
        m = re.search(r'#include\s+"([^"]+)"', line)
        if m:
            at = files.find(m[1])
            if at and deep < 8:
                out.append(_sfz_text(at, files, defined, deep + 1))
        elif line:
            out.append(line)
    return "\n".join(out)


def _sfz(path: Path, room: int | None) -> Instrument:
    files = _Beside(path.parent)
    levels = ("global", "master", "group", "region")
    said, regions, control, where = {k: {} for k in levels}, [], {}, None
    for tag, key, value in _TAG.findall(_sfz_text(path, files, {})):
        if tag:
            where = tag
            if tag in levels:
                for k in levels[levels.index(tag):]:
                    said[k] = {}
                if tag == "region":
                    said["region"] = {"_": 1}
                    regions.append([said["global"], said["master"], said["group"], said["region"], dict(control)])
        elif where == "control":
            control[key.lower()] = value.strip()
        elif where in levels:
            said[where][key.lower()] = value.strip()
    places, first, missing = [], None, 0
    chokes: dict = {}
    for g, m, group, r, ctl in regions:
        o = {**g, **m, **group, **r}
        name = o.get("sample", "")
        if not name or name.startswith("*") or o.get("trigger", "attack") not in ("attack", "first") or o.get("end") == "-1":
            continue
        if "sw_last" in o and _note(o["sw_last"]) != _note(o.get("sw_default", o["sw_last"])):
            continue                                                    # another way of playing it, behind a switch
        if any(k.startswith("locc") and _num(v) > 0 for k, v in o.items()):
            continue                                                    # waiting for a knob or a pedal
        at = files.find(ctl.get("default_path", "") + name)
        if at is None:
            missing += 1
            continue
        own = _smpl(at)
        key = _note(o["key"]) if "key" in o else None
        lo, hi = (_note(o.get("lokey", str(key if key is not None else 0)), 0), _note(o.get("hikey", str(key if key is not None else 127)), 127))
        if hi < 0 or lo > hi:
            continue
        centre = o.get("pitch_keycenter")
        root = own.get("root", 60) if centre == "sample" else _note(centre, 60) if centre else key if key is not None else 60
        up = ctl.get("note_offset", "0")
        shift = int(_num(up)) + 12 * int(_num(ctl.get("octave_offset", "0")))
        mode = o.get("loop_mode", o.get("loopmode", "loop_continuous" if own.get("loop") else "no_loop"))
        loop = (int(_num(o.get("loop_start", o.get("loopstart", str(own.get("loop", (0, 0))[0]))))),
                int(_num(o["loop_end"] if "loop_end" in o else o["loopend"])) + 1 if "loop_end" in o or "loopend" in o else own.get("loop", (0, 0))[1])
        soft, hard = _strength(int(_num(o.get("lovel", "1"))), int(_num(o.get("hivel", "127"))))
        turns = int(_num(o.get("seq_length", "1")))
        z = Zone(at, root + shift, max(0, lo + shift), min(127, hi + shift), soft, hard,
                 int(_num(o.get("offset", "0"))), int(_num(o["end"])) + 1 if "end" in o else 0,
                 {"loop_continuous": FORWARD, "loop_sustain": SUSTAIN}.get(mode, OFF), loop[0], loop[1],
                 follow=_num(o.get("pitch_keytrack", "100")) / 100, one_shot=mode == "one_shot",
                 tune=_num(o.get("transpose", "0")) + _num(o.get("tune", o.get("pitch", "0"))) / 100, gain=_num(o.get("volume", "0")),
                 pan=max(-1.0, min(1.0, _num(o.get("pan", "0")) / 100)))
        if o.get("off_by") and o.get("group") == o["off_by"]:
            z.choke = chokes.setdefault(o["group"], len(chokes) + 1)
        if turns > 1:
            z.robin, z.turn = 1 + hash((lo, hi, soft)) % 30000, int(_num(o.get("seq_position", "1")))
        places.append(z)
        if first is None or abs(lo + hi - 120) < first[0]:
            first = (abs(lo + hi - 120), o)
    values = {"filter": 1.0}
    if first:
        o = first[1]
        for ours, theirs, else_ in (("amp_attack", "ampeg_attack", .001), ("amp_hold", "ampeg_hold", 0), ("amp_decay", "ampeg_decay", .001),
                                    ("amp_release", "ampeg_release", .03)):
            values[ours] = max(else_, _num(o.get(theirs, str(else_))))
        values["amp_sustain"] = min(1.0, max(0.0, _num(o.get("ampeg_sustain", "100")) / 100))
        values["vel_amp"] = min(1.0, max(0.0, _num(o.get("amp_veltrack", "100")) / 100))
        if _num(o.get("cutoff", "0")) > 0 and o.get("fil_type", "lpf_2p").startswith("lpf"):
            values["cutoff"], values["resonance"] = min(20000.0, _num(o["cutoff"])), min(.9, max(0.0, _num(o.get("resonance", "0")) / 40))
    if room is None:
        return Instrument(places, values)
    zones, gone = _load(places, room)
    return Instrument(zones, values, False, gone + missing)


def _num(text: str) -> float:
    m = re.match(r"\s*[-+]?(\d+\.?\d*|\.\d+)", text)
    return float(m[0]) if m else 0.0


# ---- Akai MPC programs ---------------------------------------------------------------------------------------
def _program(path: Path):
    try:
        root = ET.fromstring(path.read_bytes())
    except ET.ParseError:
        raise ValueError("it isn't an MPC program this can read") from None
    p = root if root.tag == "Program" else root.find(".//Program")
    if p is None or p.get("type", "").lower() not in ("keygroup", "drum"):
        raise ValueError("only an MPC's drum and keygroup programs have recordings in them")
    return p


def _xpm(path: Path, room: int | None) -> Instrument:
    p, files = _program(path), _Beside(path.parent)
    drums = p.get("type", "").lower() == "drum"

    def get(el, name, else_=0.0):
        t = (el.findtext(name) or "").strip()
        return {"true": 1.0, "false": 0.0}[t.lower()] if t.lower() in ("true", "false") else _num(t) if t else else_
    places, missing = [], 0
    count = int(get(p, "KeygroupNumKeygroups", 128)) or 128
    for n, ins in enumerate(p.findall("./Instruments/Instrument")[:16 if drums else count]):
        lo, hi = (36 + n, 36 + n) if drums else (int(get(ins, "LowNote")), int(get(ins, "HighNote", 127)))
        play = int(get(ins, "ZonePlay", 1))
        layers = [x for x in ins.findall("./Layers/Layer") if get(x, "Active", 1) and (x.findtext("SampleName") or x.findtext("SampleFile") or "").strip()]
        for k, x in enumerate(layers):
            name = (x.findtext("SampleName") or "").strip()
            at = files.find(name, ("", ".wav", ".WAV", ".flac", ".mp3", ".ogg")) if name else None
            if at is None and (f := (x.findtext("SampleFile") or "").strip()):
                at = files.find(f.replace("\\", "/").rsplit("/", 1)[-1])
            if at is None:
                missing += 1
                continue
            own = _smpl(at)
            root = int(get(x, "RootNote"))                   # one more than the note; 0: the recording's own
            note = root - 1 if root > 0 else own.get("root") or root_from_name(at.name) or 60
            up = get(ins, "TuneCoarse") + get(x, "TuneCoarse") + get(x, "Pitch") + (get(ins, "TuneFine") + get(x, "TuneFine")) / 100
            soft, hard = _strength(int(get(x, "VelStart")), int(get(x, "VelEnd", 127))) if play == 1 else (0.0, 1.0)
            z = Zone(at, lo if drums else note, max(0, lo), min(127, hi), soft, hard, follow=1.0 if drums or get(x, "KeyTrack", 1) else 0.0,
                     one_shot=bool(get(ins, "OneShot", 0)) if not drums else True, gain=max(1e-4, get(x, "Volume", 1.0) * max(1e-4, get(ins, "Volume", 1.0))),
                     choke=int(get(ins, "MuteGroup")), tune=up, pan=max(-1.0, min(1.0, 2 * get(x, "Pan", .5) + 2 * get(ins, "Pan", .5) - 2)))
            if int(get(x, "SliceIndex", 128)) == 129:
                z.start, z.end = int(get(x, "SliceStart")), int(get(x, "SliceEnd"))
                if get(x, "SliceLoop") and z.end > (a := int(get(x, "SliceLoopStart"))) + 1:
                    z.loop, z.loop_start, z.loop_end = FORWARD, a, z.end
            elif own.get("loop") and not drums:
                z.loop, (z.loop_start, z.loop_end) = FORWARD, own["loop"]
            if play != 1 and len(layers) > 1:
                z.robin, z.turn = n + 1, k + 1
            places.append(z)
    loudest = max((z.gain for z in places), default=1.0)
    for z in places:
        z.gain = 20 * math.log10(z.gain / loudest)
    values = {"filter": 1.0, "amp_release": .05 if drums else .2}
    if room is None:
        return Instrument(places, values, drums)
    zones, gone = _load(places, room)
    return Instrument(zones, values, drums, gone + missing)
