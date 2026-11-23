"""Editing samples: trim, normalize, fades, reverse, gain. Each returns a new
Sample and leaves the one it was given alone; the Audio service's
`edit_sample` writes the result as a new file next to the original and
loads it, so the original file is never changed and undo goes back to it.

Done in C (pk_gain_ramp, pk_reverse), so a five-minute sample is quick.
"""
from __future__ import annotations

import ctypes as C
import math

from .native import engine_lib
from .samples import Sample


def _copy(sample: Sample, a: int = 0, b: int | None = None) -> Sample:
    b = sample.frames if b is None else b
    n = max(1, b - a)
    out = (C.c_float * n)()
    C.memmove(out, C.addressof(sample.data) + a * 4, n * 4)
    return Sample(out, n, sample.sample_rate, sample.path, sample.channels)


def trim(sample: Sample, start: float, end: float) -> Sample:
    """Keep only the part between `start` and `end` (shares)."""
    a, b = sorted((start, end))
    last = sample.frames - 1
    return _copy(sample, int(round(a * last)), int(round(b * last)) + 1)


def peak(sample: Sample) -> float:
    out = (C.c_float * 2)()
    engine_lib().pk_peaks(sample.data, sample.frames, out, 1)
    return max(-out[0], out[1])


def gain(sample: Sample, db: float) -> Sample:
    out = _copy(sample)
    g = 10 ** (db / 20)
    engine_lib().pk_gain_ramp(out.data, out.frames, g, g)
    return out


def normalize(sample: Sample, to_db: float = -0.3) -> Sample:
    """Loudest point to `to_db` dBFS. Silence stays silence."""
    top = peak(sample)
    if top <= 0:
        return _copy(sample)
    return gain(sample, to_db - 20 * math.log10(top))


def fade(sample: Sample, fade_in: float = 0.0, fade_out: float = 0.0) -> Sample:
    """Linear fades, in seconds, at either end."""
    out = _copy(sample)
    lib = engine_lib()
    n_in = min(out.frames, int(fade_in * out.sample_rate))
    n_out = min(out.frames, int(fade_out * out.sample_rate))
    if n_in > 0:
        lib.pk_gain_ramp(out.data, n_in, 0.0, 1.0)
    if n_out > 0:
        tail = (C.c_float * n_out).from_buffer(out.data, (out.frames - n_out) * 4)
        lib.pk_gain_ramp(tail, n_out, 1.0, 0.0)
    return out


def reverse(sample: Sample) -> Sample:
    out = _copy(sample)
    engine_lib().pk_reverse(out.data, out.frames)
    return out
