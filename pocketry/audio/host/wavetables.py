"""Wavetables for the "wavetable" module (library pk_wavetable).

    audio.load_wavetable("lead", "Formant")             # a factory table, by name
    audio.load_wavetable("lead", "/path/to/table.wav")  # or any wavetable WAV
    factory_tables()                                    # the names shipped

A wavetable WAV is single cycles one after another. The cycle length comes
from the file's "clm " chunk where it has one (as most wavetable synths
write it), else `frame` (default 2048); a file shorter than one frame is
taken as a single cycle of its own length if that is a power of two.
Up to 256 frames are used. Kept with the project, by path.
"""
from __future__ import annotations

import ctypes as C
import re
from pathlib import Path

FACTORY = Path(__file__).resolve().parent.parent / "wavetables"
MAGIC = 7178.0


def factory_tables() -> list:
    return sorted(p.stem for p in FACTORY.glob("*.wav"))


def frame_length(path, default: int = 2048) -> int:
    """The cycle length a wavetable WAV declares in its "clm " chunk, or `default`."""
    try:
        head = Path(path).read_bytes()[:4096]
    except OSError:
        return default
    at = head.find(b"clm ")
    if at >= 0:
        m = re.search(rb"<!>(\d+)", head[at:at + 64])
        if m:
            return int(m.group(1))
    return default


def resolve(name_or_path) -> Path:
    p = Path(name_or_path)
    if p.suffix.lower() != ".wav" and (FACTORY / f"{p.name}.wav").exists():
        return FACTORY / f"{p.name}.wav"
    return p


def pack(sample, flen: int):
    """The buffer the module's load_sample takes, and its length."""
    n = sample.frames
    if n < flen:
        if n >= 64 and n & (n - 1) == 0:
            flen = n
        else:
            raise ValueError(f"shorter than one {flen}-sample cycle")
    if flen < 64 or flen > 4096 or flen & (flen - 1):
        raise ValueError(f"a cycle of {flen} samples: it must be a power of two, 64 to 4096")
    count = min(256, n // flen)
    total = 2 + count * flen
    buf = (C.c_float * total)()
    buf[0], buf[1] = MAGIC, float(flen)
    C.memmove(C.addressof(buf) + 8, sample.data, 4 * count * flen)
    return buf, total, count
