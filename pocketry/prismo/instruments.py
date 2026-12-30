"""Instruments other programs made, read as zones (recorded.py) for "sampled" and "kit":

  .sf2 .sf3   SoundFonts: every preset in one
  .sfz        a text file beside its recordings
  .xpm        Akai MPC programs, keygroups and drums, beside their recordings

    for c in contents("GeneralUser.sf2"):
        print(c.id, c.name, c.drums)
    got = read("GeneralUser.sf2", "0:4")
    load_zones(engine, "s", got.zones)          # and got.values: the sampler's controls to go with them

Only what's asked for is read off the disk, so a big font costs no more than
the preset chosen. SoundFonts and .sfz files are read by Prismo Sampler's own
reader (prismo-sampler/fonts), as they are in Prismo's DAW, with their vibrato
and tremolo and what the wheel, the pedals and pressure do to them. Left out:
.sfz effects and curves, and an MPC program's envelopes and filters (its file
doesn't say what their numbers mean).
"""
from __future__ import annotations

import array
import ctypes as C
import json
import math
import os
import re
import struct
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..audio.host.multisample import root_from_name
from ..audio.host.native import LIB_EXT, engine_lib, native_dir
from ..audio.host.samples import Sample, load_sample
from .recorded import FORWARD, Zone

FONTS = (".sf2", ".sf3", ".sfz")
KINDS = (*FONTS, ".xpm")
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
    if kind in FONTS:
        with _Font(path) as f:
            return f.choices()
    if kind == ".xpm":
        return [Choice("", path.stem, _program(path).get("type", "").lower() == "drum")]
    raise ValueError(f"{path.name} isn't a SoundFont, SFZ or MPC program")


def files_of(path) -> list:
    """Every file an instrument needs that's there: itself, then the recordings beside it."""
    path = Path(path)
    if path.suffix.lower() in FONTS:
        with _Font(path) as f:
            return f.files()
    return list(dict.fromkeys([path, *(z.sound for z in _read(path, "", None).zones)]))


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
        here = [z for z in got.zones if z.lo <= key <= z.hi and not z.waits]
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
    if kind in FONTS:
        with _Font(path) as f:
            return f.read(choice, room)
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
                z.soft = z.fade_soft = 0.0
    while total(places) > room:
        spans = sorted({(z.lo, z.hi) for z in places})
        if len(spans) < 3:
            raise ValueError("it's too big for this machine's memory")
        kept = spans[::2]
        reach = {k: (0 if i == 0 else (kept[i - 1][1] + k[0]) // 2 + 1, 127 if i + 1 == len(kept) else (k[1] + kept[i + 1][0]) // 2)
                 for i, k in enumerate(kept)}
        places = [replace(z, lo=reach[(z.lo, z.hi)][0], hi=reach[(z.lo, z.hi)][1], fade_lo=0.0, fade_hi=0.0) for z in places if (z.lo, z.hi) in reach]
    return places


# ---- SoundFonts and .sfz: Prismo Sampler's own reader --------------------------------------------------------
_lib = None


def _reader():
    """The library the sampler's in, which reads what it plays."""
    global _lib
    if _lib is None:
        path = native_dir() / f"libpk_sampled{LIB_EXT}"
        try:
            lib = C.CDLL(str(path))
            text, handle, size = C.c_char_p, C.c_void_p, C.c_int
            for name, gives, *takes in (
                    ("open", handle, text, text, size), ("close", None, handle), ("count", size, handle), ("id", text, handle, size),
                    ("name", text, handle, size), ("file_count", size, handle), ("file", text, handle, size),
                    ("read", handle, handle, text, text, size), ("sound_free", None, handle), ("json", text, handle),
                    ("audio", size, handle, size, C.POINTER(C.c_float)), ("packed", size, handle, size, handle),
                    ("numbers", size, handle, size, C.POINTER(C.c_float), size)):
                fn = getattr(lib, f"prismo_font_{name}")
                fn.restype, fn.argtypes = gives, takes
        except (OSError, AttributeError):
            raise ValueError("SoundFonts and .sfz files need the sampler's library (libpk_sampled)") from None
        _lib = lib
    return _lib


class _Font:
    """A SoundFont or an .sfz, open."""

    def __init__(self, path: Path):
        self.lib, why = _reader(), C.create_string_buffer(200)
        self.at = self.lib.prismo_font_open(os.fsencode(path), why, len(why))
        if not self.at:
            raise ValueError(why.value.decode("utf-8", "replace"))
        self.font = path.suffix.lower() != ".sfz"

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.lib.prismo_font_close(self.at)

    def choices(self) -> list:
        lib, out = self.lib, []
        for i in range(lib.prismo_font_count(self.at)):
            id_ = lib.prismo_font_id(self.at, i).decode()
            out.append(Choice(id_, lib.prismo_font_name(self.at, i).decode("utf-8", "replace"), self._drums(id_)))
        return out

    def _drums(self, choice: str) -> bool:
        return self.font and choice.startswith("128:")

    def files(self) -> list:
        return [Path(os.path.normpath(os.fsdecode(self.lib.prismo_font_file(self.at, i)))) for i in range(self.lib.prismo_font_file_count(self.at))]

    def read(self, choice: str, room: int | None) -> Instrument:
        lib, why = self.lib, C.create_string_buffer(200)
        x = lib.prismo_font_read(self.at, choice.encode(), why, len(why))
        if not x:
            raise ValueError(why.value.decode("utf-8", "replace"))
        try:
            got = json.loads(lib.prismo_font_json(x) or b"null")
            if got is None:
                raise ValueError("there isn't the memory for it")
            got["values"].pop("polyphony", None)          # how many may sound is the machine's affair
            if room is None:
                return Instrument([], got["values"], self._drums(choice), got["missing"])
            places = [self._zone(x, i, p) for i, p in enumerate(got["places"])]
            zones, gone = _load(places, room, lambda i: self._size(got["sources"][i]), lambda i: self._sound(x, i, got["sources"][i]))
            return Instrument(zones, got["values"], self._drums(choice), got["missing"] + gone)
        finally:
            lib.prismo_font_sound_free(x)

    def _zone(self, x, i: int, p: dict) -> Zone:
        n = self.lib.prismo_font_numbers(x, i, None, 0)
        rest = (C.c_float * n)()
        self.lib.prismo_font_numbers(x, i, rest, n)
        whole = {k: int(p[k]) for k in ("source", "start", "end", "loop_mode", "loop_start", "loop_end", "choke_group", "rr_group", "rr_slot")}
        return Zone(whole["source"], p["root"], int(p["key_lo"]), int(p["key_hi"]), p["vel_lo"], p["vel_hi"], whole["start"], whole["end"],
                    whole["loop_mode"], whole["loop_start"], whole["loop_end"], p["loop_fade"], follow=p["key_track"], one_shot=bool(p["one_shot"]),
                    gain=p["gain_db"], choke=whole["choke_group"], pan=p["pan"], robin=whole["rr_group"], turn=whole["rr_slot"], tune=p["tune"],
                    fade_lo=p["key_fade_lo"], fade_hi=p["key_fade_hi"], fade_soft=p["vel_fade_lo"], fade_hard=p["vel_fade_hi"],
                    rest=rest, waits=not p["rests"])

    @staticmethod
    def _size(s: dict) -> int:
        """About how many floats a recording is."""
        if s["path"]:
            return _file_size(Path(s["path"]))
        return int(s["packed"]) * 5 or int(s["channels"] * s["frames"])

    def _sound(self, x, i: int, s: dict) -> Sample:
        if s["path"]:
            return load_sample(s["path"], LONGEST, stereo=True)
        if s["packed"]:                                    # Ogg Vorbis, whole, in the middle of the file
            data = C.create_string_buffer(int(s["packed"]))
            if self.lib.prismo_font_packed(x, i, data):
                raise ValueError("the SoundFont is damaged")
            fd, tmp = tempfile.mkstemp(".ogg")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                return load_sample(tmp, LONGEST, stereo=True)
            finally:
                os.unlink(tmp)
        channels, frames, rate = int(s["channels"]), int(s["frames"]), int(s["rate"])
        data = (C.c_float * (channels * frames))()
        if self.lib.prismo_font_audio(x, i, data):
            raise ValueError("the SoundFont is damaged")
        kept = min(frames, int(LONGEST * rate))
        if kept < frames:
            data = (C.c_float * (channels * kept)).from_buffer_copy(memoryview(data).cast("B")[:4 * channels * kept])
        return Sample(data, kept, rate, "", channels)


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


def _file_size(path: Path) -> int:
    """About how many floats a recording is, read."""
    size = path.stat().st_size
    return size // 2 if path.suffix.lower() == ".wav" else size * 3


def _load(places: list, room: int, size, read) -> tuple:
    """Read the recordings places name, each once, thinned till they fit. ([zones], how many went without)."""
    was, places, sounds, out = len(places), _fit(places, size, room), {}, []
    for z in places:
        if z.sound not in sounds:
            try:
                sounds[z.sound] = read(z.sound)
            except ValueError:
                sounds[z.sound] = None
        if sounds[z.sound] is not None:
            z.sound = sounds[z.sound]
            if z.loop_fade:                                # (a font counts it in seconds)
                z.loop_fade = int(z.loop_fade * z.sound.sample_rate)
            out.append(z)
    return out, was - len(out)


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
    zones, gone = _load(places, room, _file_size, lambda p: load_sample(p, LONGEST, stereo=True))
    return Instrument(zones, values, drums, gone + missing)
