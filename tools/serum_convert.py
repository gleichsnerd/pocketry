#!/usr/bin/env python3
"""Turn Serum 2 presets (.SerumPreset) into Prism presets.

On your own computer, from your own presets: what this writes stays
yours, and nothing here ships a preset or a table. Each preset becomes
"<name>.json" in --out (a Prism preset, see host/presets.py) with its
wavetables beside it in "tables/", and a line in the report saying what
did not come across.

    python3 tools/serum_convert.py ~/presets/*.SerumPreset --out ~/prism \\
        --tables "~/Documents/Xfer/Serum 2 Presets/Tables"

    # copy --out into your Pocketry user folder's presets/prism/ (on the
    # handheld too), or point --out straight at it

Prism has two wavetable oscillators where Serum has three, four LFOs to
its ten, four macros to its eight and no effects, so a conversion keeps
the two loudest table oscillators, the LFOs, macros and envelopes the
routes use most, and the sound's core (tables, pitch, unison, filters,
envelopes, its 16 busiest routes). Sample, granular and spectral
oscillators, the effects rack and per-route curves are left out, and the
report says so per preset.

Wavetables come from, in order: the preset itself (tables it embeds),
--tables (your Serum 2 Tables folder: matched by path, then by name),
another preset in the same batch that embeds the same table, or a
stand-in drawn here from the table's name (a saw for "SawRounded"),
which the report flags.

Reading a preset needs a zstd decoder: `pip install zstandard` (Python
3.14 has one built in). The rest is the standard library.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# -- reading ---------------------------------------------------------------------------
class NotSerum(ValueError):
    pass


def _unzstd(data: bytes, size: int) -> bytes:
    try:
        import zstandard
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=max(size, 1) * 2)
    except ImportError:
        pass
    try:
        from compression import zstd  # Python 3.14+
        return zstd.decompress(data)
    except ImportError:
        raise SystemExit("reading Serum presets needs zstd: pip install zstandard") from None


def _cbor(data: bytes):
    """A CBOR document (RFC 8949), as Serum 2 writes them: maps, arrays,
    text, numbers, floats, booleans; tags are read through."""
    mv, pos = memoryview(data), 0
    unpack_from = struct.unpack_from

    def arg(ai):
        nonlocal pos
        if ai < 24:
            return ai
        n = {24: 1, 25: 2, 26: 4, 27: 8}.get(ai)
        if n is None:
            return None  # indefinite
        v = int.from_bytes(mv[pos:pos + n], "big")
        pos += n
        return v

    def item():
        nonlocal pos
        b = mv[pos]
        pos += 1
        major, ai = b >> 5, b & 31
        if major == 7:
            if ai == 25:
                v = unpack_from(">e", mv, pos)[0]; pos += 2; return v  # noqa: E702
            if ai == 26:
                v = unpack_from(">f", mv, pos)[0]; pos += 4; return v  # noqa: E702
            if ai == 27:
                v = unpack_from(">d", mv, pos)[0]; pos += 8; return v  # noqa: E702
            return {20: False, 21: True, 22: None, 23: None}.get(ai)
        n = arg(ai)
        if major == 0:
            return n
        if major == 1:
            return -1 - n
        if major == 6:
            return item()
        if major in (2, 3):
            if n is None:
                parts = []
                while mv[pos] != 0xFF:
                    parts.append(item())
                pos += 1
                return (b"" if major == 2 else "").join(parts)
            raw = bytes(mv[pos:pos + n])
            pos += n
            return raw if major == 2 else raw.decode("utf-8", "replace")
        if major == 4:
            out = []
            if n is None:
                while mv[pos] != 0xFF:
                    out.append(item())
                pos += 1
            else:
                for _ in range(n):
                    out.append(item())
            return out
        if major == 5:
            out = {}
            if n is None:
                while mv[pos] != 0xFF:
                    k = item()
                    out[k] = item()
                pos += 1
            else:
                for _ in range(n):
                    k = item()
                    out[k] = item()
            return out
        raise NotSerum(f"bad CBOR at {pos}")

    return item()


def read(path) -> dict:
    """A .SerumPreset as a dict: "XferJson\\0", a u64 length, that much JSON
    (name, author, tags), then a u32 size, a u32 version and a zstd frame
    holding the whole state as CBOR."""
    b = Path(path).read_bytes()
    if not b.startswith(b"XferJson\0"):
        raise NotSerum(f"{path}: not a Serum 2 preset")
    n = struct.unpack_from("<Q", b, 9)[0]
    meta = json.loads(b[17:17 + n])
    rest = b[17 + n:]
    size, _version = struct.unpack_from("<II", rest, 0)
    doc = _cbor(_unzstd(rest[8:], size))
    if not isinstance(doc, dict):
        raise NotSerum(f"{path}: no state in it")
    for k, v in meta.items():
        doc.setdefault(k, v)
    return doc


# -- what Serum's controls mean ----------------------------------------------------------
# Where a preset leaves a control at its default Serum 2 doesn't write it;
# these are those defaults, as far as the presets themselves show them.
OSC_DEFAULT = {"kParamVolume": 0.75, "kParamOctave": 0.0, "kParamSemi": 0.0, "kParamFine": 0.0,
               "kParamUnison": 1.0, "kParamDetune": 0.25, "kParamPan": 0.0}
ENV_DEFAULT = {"kParamAttack": 0.0005, "kParamDecay": 1.0, "kParamSustain": 1.0, "kParamRelease": 0.015}
FILTER_DEFAULT = {"kParamType": "L12", "kParamFreq": 0.5, "kParamReso": 10.0, "kParamDrive": 0.0,
                  "kParamWet": 100.0}

# mod sources: Serum's numbers
SRC_ENV = {1: 1, 2: 2, 3: 3, 4: 4}
SRC_LFO = range(6, 16)            # LFO 1-10
SRC_VEL, SRC_NOTE = 16, 17
SRC_RANDOM = {20, 21, 22, 59}     # per-note random values
SRC_MACRO = range(25, 33)         # macros 1-8

# Prism's (native/src/instruments/prism.c)
P_SOURCES = ["OFF", "ENV 1", "ENV 2", "ENV 3", "LFO 1", "LFO 2", "LFO 3", "LFO 4", "VELOCITY", "KEY",
             "MACRO 1", "MACRO 2", "MACRO 3", "MACRO 4", "NOTE RANDOM"]
P_DESTS = ["OFF", "A LEVEL", "A PITCH", "A FINE", "A POSITION", "A WARP", "A DETUNE", "A PAN", "B LEVEL",
           "B PITCH", "B FINE", "B POSITION", "B WARP", "B DETUNE", "B PAN", "SUB LEVEL", "NOISE LEVEL",
           "F1 CUTOFF", "F1 RESO", "F1 DRIVE", "F1 MIX", "F2 CUTOFF", "F2 RESO", "F2 DRIVE", "F2 MIX",
           "LFO 1 RATE", "LFO 2 RATE", "LFO 3 RATE", "LFO 4 RATE", "AMP", "PAN", "PITCH"]
FILTER_TYPES = ["OFF", "LOW 12", "LOW 24", "HIGH 12", "HIGH 24", "BAND", "NOTCH", "COMB"]
LFO_SHAPES = ["SINE", "TRIANGLE", "SAW UP", "SAW DOWN", "SQUARE", "RANDOM", "SMOOTH"]
ROUTES = 16
CUT_LO, CUT_HI = 8.0, 22000.0      # Serum's cutoff knob, 0..1, log between these
CUT_MOD = math.log(CUT_HI / CUT_LO) / math.log(20000.0 / 20.0)   # its range in Prism's


def cutoff_hz(x: float) -> float:
    return min(20000.0, max(20.0, CUT_LO * (CUT_HI / CUT_LO) ** max(0.0, min(1.0, x))))


def filter_type(name: str) -> tuple[int, bool]:
    """Prism's FILTER TYPE for a Serum filter, and whether that's exact."""
    n = str(name)
    if "Comb" in n:
        return 7, True
    if n.startswith(("H", "MgH")):
        return (4 if "24" in n else 3), n in ("H12", "H24")
    if n.startswith(("B", "MgB")):
        return 5, True
    if n.startswith(("N", "MgN")):
        return 6, True
    if re.match(r"(L\d|LN|LH|LB|MgL|Ladder|Acid)", n) or "Low" in n:
        return (2 if ("24" in n or "18" in n or "Ladder" in n) else 1), n in ("L12", "L24", "MgL24", "L6", "L18")
    return 0, False  # reverb, allpass, formant ... filters that are effects


def pp(block) -> dict:
    """A module's own controls: "default" (none changed) is {}."""
    p = (block or {}).get("plainParams")
    return p if isinstance(p, dict) else {}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


# -- converting ----------------------------------------------------------------------------
class Tables:
    """Finds each Serum table the batch uses: embedded, in --tables, embedded by
    another preset of the batch, or a stand-in drawn from its name."""

    def __init__(self, dirs=()):
        self.dirs = [Path(d).expanduser() for d in dirs]
        self.embedded = {}  # relative path -> (frames, frame length)
        self._index = None

    def harvest(self, doc):
        for i in range(3):
            wt = (doc.get(f"Oscillator{i}") or {}).get(f"WTOsc{i}") or {}
            data, rel = wt.get("embeddedWTData"), wt.get("relativePathToWT")
            if isinstance(data, list) and data and rel:
                self.embedded.setdefault(self.key(rel), (data, 2048))

    @staticmethod
    def key(rel: str) -> str:
        r = str(rel).replace("\\", "/").lstrip("/")
        return r[len("S2 Tables/"):] if r.startswith("S2 Tables/") else r

    def _find(self, rel: str):
        k = self.key(rel)
        for d in self.dirs:
            for cand in (d / k, d / "S2 Tables" / k, d / str(rel).lstrip("/")):
                if cand.is_file():
                    return cand
        if self._index is None:
            self._index = {}
            for d in self.dirs:
                if d.is_dir():
                    for p in d.rglob("*.wav"):
                        self._index.setdefault(p.name.lower(), p)
        return self._index.get(Path(k).name.lower())

    def get(self, wt: dict):
        """(samples or a Path, frame length, where it came from)"""
        rel = wt.get("relativePathToWT") or wt.get("tableDisplayName") or "table"
        data = wt.get("embeddedWTData")
        if isinstance(data, list) and data:
            return data, 2048, "embedded"
        found = self._find(rel)
        if found:
            return found, 2048, "tables"
        if self.key(rel) in self.embedded:
            data, flen = self.embedded[self.key(rel)]
            return data, flen, "batch"
        return stand_in(rel), 2048, "stand-in"


def stand_in(rel: str, n: int = 2048) -> list:
    """A table drawn from a factory table's name: its shapes, not its sound."""
    name = Path(str(rel)).stem.lower()

    def saw(t):
        return sum(math.sin(2 * math.pi * k * t) / k for k in range(1, 40)) * 0.55

    def square(t):
        return sum(math.sin(2 * math.pi * k * t) / k for k in range(1, 40, 2)) * 0.8

    def tri(t):
        return sum((-1) ** (k // 2) * math.sin(2 * math.pi * k * t) / (k * k) for k in range(1, 40, 2)) * 0.8

    def sine(t):
        return math.sin(2 * math.pi * t)

    if "saw" in name and "square" in name:
        shapes = [saw, square]
    elif "saw" in name:
        shapes = [saw]
    elif "square" in name or "pwm" in name:
        shapes = [square]
    elif "shape" in name or "basic" in name:
        shapes = [sine, tri, saw, square]
    elif "sin" in name or "flute" in name:
        shapes = [sine]
    else:
        shapes = [sine, saw]
    frames = []
    steps = 4 if len(shapes) > 1 else 1
    for s in range(len(shapes) - 1 if len(shapes) > 1 else 1):
        a, b = shapes[s], shapes[min(s + 1, len(shapes) - 1)]
        for j in range(steps):
            x = j / steps
            frames.append([(1 - x) * a(i / n) + x * b(i / n) for i in range(n)])
    if len(shapes) > 1:
        frames.append([shapes[-1](i / n) for i in range(n)])
    return [v for f in frames for v in f]


def write_table(path: Path, samples: list, flen: int, rate: int = 44100) -> None:
    """A mono 32-bit float WAV with a "clm " chunk saying its cycle length."""
    data = struct.pack(f"<{len(samples)}f", *samples)
    clm = f"<!>{flen} 00000000 wavetable (Pocketry)".encode()
    fmt = struct.pack("<HHIIHH", 3, 1, rate, rate * 4, 4, 32)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"clm " + struct.pack("<I", len(clm)) + clm + (b"\0" if len(clm) % 2 else b"")
    body += b"data" + struct.pack("<I", len(data)) + data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def safe(name: str) -> str:
    return re.sub(r"[^\w\- .()]+", "_", name).strip() or "preset"


class Convert:
    """One Serum 2 preset as Prism values. `values` holds every control set,
    `tables` maps "a"/"b" to (samples or Path, frame length, source),
    `notes` says what didn't come across, `macro_names` Prism's four."""

    def __init__(self, doc: dict, tables: Tables, defaults: dict | None = None):
        self.doc, self.T = doc, tables
        self.values = dict(defaults or {})
        self.tables, self.notes, self.macro_names = {}, [], ["", "", "", ""]
        self.name = str(doc.get("presetName") or "Serum preset").replace("_", " ")
        self._dropped = {}
        self.run()

    def note(self, s: str):
        if s not in self.notes:
            self.notes.append(s)

    def drop(self, kind: str):
        self._dropped[kind] = self._dropped.get(kind, 0) + 1

    # what each Serum oscillator is
    def osc(self, i):
        o = self.doc.get(f"Oscillator{i}") or {}
        p = {**OSC_DEFAULT, **pp(o)}
        on = i == 0 if "kParamEnable" not in pp(o) else pp(o)["kParamEnable"] >= 0.5
        return o, p, on

    def slots(self):
        return [k for k in sorted(self.doc) if k.startswith("ModSlot") and pp(self.doc[k])]

    def run(self):
        d, v = self.doc, self.values
        slots = [self.doc[k] for k in self.slots()]
        # the table oscillators, loudest first (a level the routes raise counts)
        cands = []
        for i in range(3):
            o, p, on = self.osc(i)
            if not on:
                continue
            kind = p.get("kParamType", "kOsc_WT")
            if kind not in ("kOsc_WT", "kOsc_Wavetable"):
                self.note(f"osc {'ABC'[i]} is a {kind.replace('kOsc_', '').lower()} oscillator: left out")
                continue
            raise_ = sum(max(0.0, pp(s).get("kParamAmount", 0.0)) / 100.0 for s in slots
                         if s.get("destModuleTypeString") == "Oscillator" and s.get("destModuleID") == i
                         and s.get("destModuleParamName") == "kParamVolume")
            loud = p["kParamVolume"] + raise_
            if loud > 1e-3:
                cands.append((loud, i))
        keep = sorted(i for _l, i in sorted(cands, reverse=True)[:2])
        for _l, i in sorted(cands, reverse=True)[2:]:
            self.note(f"osc {'ABC'[i]} left out (Prism has two table oscillators)")
        self.where = {i: "ab"[k] for k, i in enumerate(keep)}   # Serum osc -> Prism osc
        if not keep:
            v["a_level"] = 0.0
        if len(keep) < 2:
            v["b_level"] = 0.0
        for i, w in self.where.items():
            self.set_osc(i, w)
        # noise and sub
        o, p, on = self.osc(3)
        if on and p["kParamVolume"] > 0:
            v["noise_level"] = clamp(p["kParamVolume"] * 0.5, 0, 1)
            src = (o.get("NoiseOsc3") or {}).get("relativePathToNoiseSample")
            if src:
                self.note(f"noise sample '{Path(src).stem}' played as plain noise")
        else:
            v["noise_level"] = 0.0
        o, p, on = self.osc(4)
        if on and p["kParamVolume"] > 0:
            v["sub_level"] = clamp(p["kParamVolume"], 0, 1)
            a_oct = v.get("a_octave", 0.0)
            v["sub_octave"] = clamp(round(p["kParamOctave"] - a_oct) + 2, 0, 2)
        else:
            v["sub_level"] = 0.0
        # amp envelope, filters, voice
        e = {**ENV_DEFAULT, **pp(d.get("Env0"))}
        v["env_attack"] = clamp(e["kParamAttack"] * 1000, 0.5, 5000)
        v["env_decay"] = clamp(e["kParamDecay"] * 1000, 5, 10000)
        v["env_sustain"] = clamp(e["kParamSustain"], 0, 1)
        v["env_release"] = clamp(e["kParamRelease"] * 1000, 5, 10000)
        for k in (0, 1):
            self.set_filter(k)
        g = pp(d.get("Global0"))
        if g.get("kParamMonoToggle", 0) >= 0.5:
            v["play_mode"] = 2.0 if g.get("kParamLegato", 0) >= 0.5 else 1.0
        if g.get("kParamPortamentoTime"):
            v["glide"] = clamp(g["kParamPortamentoTime"] * 1000, 0, 2000)
        v["route"] = 0.0
        self.routes(slots)
        fx = [next((x for x in f if x.startswith("FX")), "?")[2:].lower()
              for r in range(3) for f in (d.get(f"FXRack{r}") or {}).get("FX", [])]
        if fx:
            self.note("effects left out: " + ", ".join(dict.fromkeys(fx)))
        for kind, n in self._dropped.items():
            self.note(f"{n} route{'s' if n > 1 else ''} {kind}")

    def set_osc(self, i, w):
        o, p, _on = self.osc(i)
        v = self.values
        wt = o.get(f"WTOsc{i}") or {}
        q = pp(wt)
        v[f"{w}_level"] = clamp(p["kParamVolume"], 0, 1)
        v[f"{w}_octave"] = clamp(round(p["kParamOctave"]), -4, 4)
        v[f"{w}_semi"] = clamp(round(p["kParamSemi"]), -12, 12)
        v[f"{w}_fine"] = clamp(p["kParamFine"], -100, 100)
        uni = int(round(p["kParamUnison"]))
        if uni > 7:
            self.note(f"osc {'ABC'[i]}: {uni} unison voices made 7")
        v[f"{w}_unison"] = clamp(uni, 1, 7)
        v[f"{w}_detune"] = clamp(p["kParamDetune"] * 100, 0, 100)
        v[f"{w}_pan"] = clamp(p["kParamPan"] / 100 if abs(p["kParamPan"]) > 1 else p["kParamPan"], -1, 1)
        v[f"{w}_position"] = clamp(q.get("kParamTablePos", 0.0) / 256.0, 0, 1)
        if "kParamInitialPhase" in q:
            v[f"{w}_phase"] = clamp(q["kParamInitialPhase"] / 100, 0, 1)
        if "kParamRandomPhase" in q:
            v[f"{w}_random"] = clamp(q["kParamRandomPhase"] / 100, 0, 1)
        warp, menu = q.get("kParamWarp", 0.0), q.get("kParamWarpMenu")
        v[f"{w}_warp"] = 0.0
        if warp:
            if menu in ("kPD_OSC", "kSelfPD", "kBendPos", "kBend", "kBendPlus"):
                v[f"{w}_warp"] = clamp(warp, -1, 1)
            elif menu == "kBendNeg":
                v[f"{w}_warp"] = clamp(-warp, -1, 1)
            else:
                self.note(f"osc {'ABC'[i]}: warp {str(menu or 'mode').replace('k', '', 1)} left out")
        if q.get("kParamWarp2"):
            self.note(f"osc {'ABC'[i]}: second warp left out")
        self.tables[w] = self.T.get(wt) + (str(wt.get("relativePathToWT") or "table"),)

    def set_filter(self, k):
        f, v = self.doc.get(f"VoiceFilter{k}"), self.values
        q = pp(f)
        n = f"f{k + 1}"
        if q.get("kParamEnable", 0) < 0.5:
            v[f"{n}_type"] = 0.0
            return
        q = {**FILTER_DEFAULT, **q}
        t, exact = filter_type(q["kParamType"])
        if t == 0:
            self.note(f"filter {k + 1} ({q['kParamType']}) left out")
            v[f"{n}_type"] = 0.0
            return
        if not exact:
            self.note(f"filter {k + 1} {q['kParamType']} made {FILTER_TYPES[t].lower()}")
        v[f"{n}_type"] = float(t)
        v[f"{n}_cutoff"] = cutoff_hz(q["kParamFreq"])
        v[f"{n}_reso"] = clamp(q["kParamReso"] / 100, 0, 1)
        v[f"{n}_drive"] = clamp(q["kParamDrive"] / 100, 0, 1)
        v[f"{n}_mix"] = clamp(q["kParamWet"] / 100, 0, 1)
        # Serum's key tracking holds the cutoff to the note played (at 100% the
        # knob is a ratio over the note's pitch from MIDI 0); Prism's turns
        # about middle C, so the same filter starts five octaves higher
        kt = q.get("kParamKeyTrack", 0.0)
        kt = clamp(kt / 100 if kt > 1 else kt, 0, 1)
        v[f"{n}_key"] = kt
        v[f"{n}_cutoff"] = clamp(v[f"{n}_cutoff"] * 2 ** (5 * kt), 20, 20000)

    # -- modulation --------------------------------------------------------------------
    def routes(self, slots):
        v, d = self.values, self.doc
        used = {}
        # a route scaled by a macro sitting at zero does nothing
        def aux_scale(s):
            src = s.get("source") or [0, 0]
            aux = src[1] if len(src) > 1 else 0
            if aux in SRC_MACRO:
                val = pp(d.get(f"Macro{aux - 25}")).get("kParamValue", 0.0)
                return val / 100 if val > 1 else val
            return 1.0
        plan = []
        for s in slots:
            src = (s.get("source") or [0])[0]
            amt = pp(s).get("kParamAmount", 0.0) / 100.0 * aux_scale(s)
            if pp(s).get("kParamBypass", 0) >= 0.5 or abs(amt) < 1e-3:
                self.drop("switched off or scaled to nothing")
                continue
            dest = self.dest(s)
            if dest is None:
                continue
            dname, scale = dest
            plan.append((src, dname, clamp(amt * scale, -1, 1)))
        # count what the kept routes use, most used first
        for kind, rng in (("lfo", SRC_LFO), ("macro", SRC_MACRO), ("env", (2, 3, 4))):
            counts = {}
            for src, _d, _a in plan:
                if src in rng:
                    counts[src] = counts.get(src, 0) + 1
            used[kind] = sorted(counts, key=lambda x: (-counts[x], x))
        lfos = sorted(used["lfo"][:4])
        macros = sorted(used["macro"][:4])
        envs = sorted(used["env"][:2])
        for x in used["lfo"][4:]:
            self.note(f"LFO {x - 5} left out (Prism has four)")
        for x in used["macro"][4:]:
            self.note(f"macro {x - 24} left out (Prism has four)")
        for k, x in enumerate(lfos):
            self.set_lfo(k, x - 6)
        for k, x in enumerate(macros):
            m = d.get(f"Macro{x - 25}") or {}
            self.macro_names[k] = str(m.get("name") or f"MACRO {x - 24}").strip()
            val = pp(m).get("kParamValue", 0.0)
            v[f"macro{k + 1}"] = clamp(val / 100 if val > 1 else val, 0, 1)
        for k, x in enumerate(envs):
            e = {**ENV_DEFAULT, **pp(d.get(f"Env{x - 1}"))}
            n = f"env{k + 2}"
            v[f"{n}_attack"] = clamp(e["kParamAttack"] * 1000, 0.5, 10000)
            v[f"{n}_decay"] = clamp(e["kParamDecay"] * 1000, 5, 20000)
            v[f"{n}_sustain"] = clamp(e["kParamSustain"], 0, 1)
            v[f"{n}_release"] = clamp(e["kParamRelease"] * 1000, 5, 20000)

        def psrc(src):
            if src == 1:
                return "ENV 1"
            if src in envs:
                return f"ENV {envs.index(src) + 2}"
            if src in lfos:
                return f"LFO {lfos.index(src) + 1}"
            if src in macros:
                return f"MACRO {macros.index(src) + 1}"
            if src == SRC_VEL:
                return "VELOCITY"
            if src == SRC_NOTE:
                return "KEY"
            if src in SRC_RANDOM:
                return "NOTE RANDOM"
            return None

        out = []
        for src, dname, amt in plan:
            s = psrc(src)
            if s is None:
                self.drop("from sources Prism lacks" if src not in (*SRC_LFO, *SRC_MACRO, 2, 3, 4)
                          else "from an LFO, envelope or macro past Prism's count")
                continue
            if s == "KEY":
                self.recentre(dname, amt)
                amt = clamp(amt * 60 / 127, -1, 1)
            out.append((s, dname, amt))
        if len(out) > ROUTES:
            self.note(f"{len(out) - ROUTES} routes past Prism's {ROUTES} left out")
        for k in range(ROUTES):
            s, dname, amt = out[k] if k < len(out) else ("OFF", "OFF", 0.0)
            v[f"mod{k + 1}_source"] = float(P_SOURCES.index(s))
            v[f"mod{k + 1}_dest"] = float(P_DESTS.index(dname))
            v[f"mod{k + 1}_amount"] = round(amt, 4)

    # Prism's dests and the control each moves (linear: by its range; log: by octaves)
    BASE = {"CUTOFF": ("cutoff", "log"), "RESO": ("reso", 1.0), "DRIVE": ("drive", 1.0), "MIX": ("mix", 1.0),
            "LEVEL": ("level", 1.0), "POSITION": ("position", 1.0), "WARP": ("warp", 2.0),
            "PAN": ("pan", 2.0), "FINE": ("fine", 200.0), "DETUNE": ("detune", 100.0)}

    def recentre(self, dname, amt):
        """A Serum NOTE route adds amt*note/127 to its control; Prism's KEY is 0 at
        note 60, so the control takes the part it gets at note 60 into itself."""
        part = amt * 60 / 127
        head, _sp, what = dname.partition(" ")
        if dname in ("SUB LEVEL", "NOISE LEVEL"):
            k, scale = ("sub_level" if dname[0] == "S" else "noise_level"), 1.0
        elif what in self.BASE:
            k = ("f1_" if head == "F1" else "f2_" if head == "F2" else f"{head.lower()}_") + self.BASE[what][0]
            scale = self.BASE[what][1]
        else:
            return
        if k not in self.values:
            return
        if scale == "log":
            self.values[k] = clamp(self.values[k] * 1000.0 ** part, 20, 20000)
        else:
            lo, hi = {"pan": (-1, 1), "warp": (-1, 1), "fine": (-100, 100), "detune": (0, 100)}.get(k.split("_")[-1], (0, 1))
            self.values[k] = clamp(self.values[k] + part * scale, lo, hi)

    def dest(self, s):
        """Prism's destination for a route and how to scale its amount, or None."""
        kind, i, name = s.get("destModuleTypeString"), s.get("destModuleID"), s.get("destModuleParamName")
        if kind == "Oscillator":
            if i == 3:
                return ("NOISE LEVEL", 0.5) if name == "kParamVolume" else self._no("to the noise")
            if i == 4:
                return ("SUB LEVEL", 1.0) if name == "kParamVolume" else self._no("to the sub")
            w = self.where.get(i)
            if w is None:
                return self._no("to an oscillator left out")
            W = w.upper()
            table = {"kParamVolume": (f"{W} LEVEL", 1.0), "kParamPan": (f"{W} PAN", 1.0),
                     "kParamFine": (f"{W} FINE", 1.0), "kParamDetune": (f"{W} DETUNE", 1.0),
                     "kParamOctave": (f"{W} PITCH", 2.0), "kParamSemi": (f"{W} PITCH", 0.5)}
            return table.get(name) or self._no(f"to oscillator {name[6:].lower()}")
        if kind == "WTOsc":
            w = self.where.get(i)
            if w is None:
                return self._no("to an oscillator left out")
            if name == "kParamTablePos":
                return (f"{w.upper()} POSITION", 1.0)
            if name == "kParamWarp" and self.values.get(f"{w}_warp"):
                return (f"{w.upper()} WARP", 1.0)
            return self._no(f"to {name[6:].lower()}")
        if kind == "VoiceFilter" and i in (0, 1):
            if self.values.get(f"f{i + 1}_type", 0) == 0:
                return self._no("to a filter that's off")
            table = {"kParamFreq": ("CUTOFF", CUT_MOD), "kParamReso": ("RESO", 1.0),
                     "kParamDrive": ("DRIVE", 1.0), "kParamWet": ("MIX", 1.0)}
            if name in table:
                return (f"F{i + 1} {table[name][0]}", table[name][1])
            return self._no(f"to filter {name[6:].lower()}")
        if kind and kind.startswith("FX"):
            return self._no("to effects")
        return self._no(f"to {(kind or '?').lower()} {str(name)[6:].lower()}")

    def _no(self, why):
        self.drop(why)
        return None

    def set_lfo(self, k, serum_i):
        l, v = self.doc.get(f"LFO{serum_i}") or {}, self.values
        q = pp(l)
        n = f"lfo{k + 1}"
        v[f"{n}_rate"] = clamp(q.get("kParamRate", 2.0), 0.02, 40)
        v[f"{n}_sync"] = 0.0
        if q.get("kParamBeatSync", 1.0) >= 0.5 and "kParamRate" in q:
            self.note(f"LFO {serum_i + 1}: tempo-synced rate taken as Hz")
        v[f"{n}_mode"] = 0.0 if q.get("kParamMode") == "Free" else 1.0
        shape = (l.get("curveDisplayName") or "").lower()
        kind = str(q.get("kParamType", ""))
        if kind in ("RandomSH",):
            s = 5
        elif kind in ("Lorenz", "Rossler"):
            s = 6
        elif "sine" in shape or "sin" == shape:
            s = 0
        elif "saw" in shape or "ramp" in shape:
            s = 2
        elif "square" in shape or "pulse" in shape:
            s = 4
        else:
            s = 1
            if l.get("curveData") and shape not in ("", "triangle", "tri"):
                self.note(f"LFO {serum_i + 1}: drawn shape made a triangle")
        v[f"{n}_shape"] = float(s)

    def preset(self, table_paths: dict) -> dict:
        doc = {"version": 1, "module": "prism", "name": self.name,
               "values": {k: float(x) for k, x in sorted(self.values.items())}}
        if table_paths:
            doc["wavetables"] = table_paths
        if any(self.macro_names):
            doc["macro_names"] = self.macro_names
        doc["converted_from"] = {"format": "Serum 2", "author": self.doc.get("presetAuthor", ""),
                                 "notes": self.notes}
        return doc


def prism_defaults() -> dict:
    """Every Prism control at its default, so a converted preset sets them all."""
    sys.path.insert(0, str(ROOT))
    from pocketry.audio import Engine, ParamStore
    e = Engine(48000, 256)
    try:
        e.load_plugin("pk_prism")
        p = ParamStore(e)
        return {prm.spec.id: float(prm.spec.default) for prm in p.register_slot(e.add("prism", "p"))}
    finally:
        e.close()


def loudness(values: dict, tables: dict, seconds: float = 1.5) -> float:
    """How loud Prism plays these values: the loudest 0.1 s of a held C major
    chord (so a pluck counts by its strike, not its tail)."""
    import array
    import ctypes as C
    sys.path.insert(0, str(ROOT))
    from pocketry.audio import Engine, ParamStore
    from pocketry.audio.host import wavetables as wt
    from pocketry.audio.host.samples import load_sample
    sr, block = 48000, 512
    e = Engine(sr, block)
    try:
        e.load_plugin("pk_prism")
        p = ParamStore(e)
        slot = e.add("prism", "m")
        p.register_slot(slot)
        for k, x in values.items():
            p.set(f"m.{k}", x)
        for osc, path in tables.items():
            s = load_sample(path)
            buf, n, _count = wt.pack(s, wt.frame_length(path))
            if osc == "b":
                buf[0] = wt.MAGIC + 1.0
            e.load_sample(slot.index, buf, n, float(s.sample_rate))
        e.reset()
        for note in (48, 55, 60, 64):
            e.note_on(note, 0.8)
        win, acc, count, best = int(0.1 * sr), 0.0, 0, 0.0
        for _ in range(int(seconds * sr / block)):
            buf = (C.c_float * (2 * block))()
            e.render_multi(buf, block, 2)
            xs = array.array("f", bytes(buf))
            acc += sum(x * x for x in xs)
            count += len(xs) // 2
            if count >= win:
                best, acc, count = max(best, math.sqrt(acc / (2 * count))), 0.0, 0
        return best
    finally:
        e.close()


LOUDNESS = 0.1  # the loudest 0.1 s of a converted preset's chord, set by its LEVEL


def convert_all(paths, out, table_dirs=(), defaults=None, log=print, balance: bool = True) -> list:
    """Convert presets into `out`; returns [(name, json path, notes)]."""
    out = Path(out).expanduser()
    tables = Tables(table_dirs)
    docs = []
    for p in paths:
        try:
            docs.append((p, read(p)))
        except (NotSerum, OSError, ValueError, struct.error) as exc:
            log(f"skip {p}: {exc}")
    for _p, doc in docs:
        tables.harvest(doc)
    if defaults is None:
        defaults = prism_defaults()
    done = []
    for _p, doc in docs:
        c = Convert(doc, tables, defaults)
        paths_ = {}
        for w, (src, flen, how, rel) in c.tables.items():
            stem = safe(Path(Tables.key(rel)).stem)
            if how == "embedded":
                stem = safe(f"{c.name} {w.upper()} {stem}")
            elif how == "stand-in":
                stem = safe(f"{stem} (stand-in)")
                c.note(f"table '{Path(rel).stem}' not found: a stand-in drawn from its name")
            dest = out / "tables" / f"{stem}.wav"
            if isinstance(src, Path):
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(src.read_bytes())
            elif not dest.exists() or how == "embedded":
                write_table(dest, src, flen)
            paths_[w] = f"tables/{dest.name}"
        if balance:
            got = loudness(c.values, {w: out / t for w, t in paths_.items()})
            if got > 1e-5:
                lvl = c.values.get("level", 0.7) * LOUDNESS / got
                if lvl > 1.0:
                    c.note("quiet: LEVEL at full and still under the others")
                c.values["level"] = clamp(lvl, 0.05, 1.0)
            else:
                c.note("silent when played: check it")
        jp = out / f"{safe(c.name)}.json"
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(c.preset(paths_), indent=1))
        done.append((c.name, jp, c.notes))
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("presets", nargs="+", help=".SerumPreset files (or folders of them)")
    ap.add_argument("--out", required=True, help="where the Prism presets go")
    ap.add_argument("--tables", action="append", default=[], help="your Serum 2 Tables folder (repeatable)")
    ap.add_argument("--no-balance", action="store_true", help="don't even out how loud the presets are")
    a = ap.parse_args(argv)
    paths = []
    for p in a.presets:
        p = Path(p).expanduser()
        paths += sorted(p.rglob("*.SerumPreset")) if p.is_dir() else [p]
    done = convert_all(paths, a.out, a.tables, balance=not a.no_balance)
    for name, jp, notes in done:
        print(f"{name}  ->  {jp}")
        for n in notes:
            print(f"    - {n}")
    print(f"{len(done)} converted")
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
