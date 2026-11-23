"""Kits for the sampler: sixteen pads, each a part of one sample.

    regions = build_kit(["kick.wav", "snare.wav", ...], "kits/house.wav")
    regions = chop(sample, 16)                 # sixteen equal parts
    regions = chop(sample, 16, "transients")   # a part per hit

A region is (start, end) as shares of the whole sample, which is what the
sampler's P1 START .. P16 END controls hold. Most apps use the Audio
service's `load_kit` and `chop`, which do this and set the pads.

Several files become one sample laid end to end, with a short silence
between them so no pad can hear its neighbour, resampled to one rate. It is
written as a WAV so projects keep it like any other sample.
"""
from __future__ import annotations

import ctypes as C
import wave
from pathlib import Path

from .native import engine_lib
from .samples import Sample, load_sample

PADS = 16
FIELDS = ("start", "end", "tune", "level", "pan", "reverse", "choke")
GAP = 0.01        # seconds of silence between the files of a kit
PREROLL = 0.002   # a transient region starts this much before the hit it found


def pad_id(slot: str, pad: int, field: str) -> str:
    """The parameter id of one pad's control: pad_id("drums", 0, "tune") is
    "drums.p1_tune"."""
    if not 0 <= pad < PADS or field not in FIELDS:
        raise ValueError(f"no pad control {pad}/{field}")
    return f"{slot}.p{pad + 1}_{field}"


def resample(sample: Sample, rate: int) -> Sample:
    if sample.sample_rate == rate:
        return sample
    n = max(1, round(sample.frames * rate / sample.sample_rate))
    out = (C.c_float * n)()
    engine_lib().pk_resample(sample.data, sample.frames, rate / sample.sample_rate, out, n)
    return Sample(out, n, rate, sample.path, sample.channels, sample.truncated)


def write_wav(path, data, frames: int, rate: int) -> Path:
    """Mono float data to a 16-bit WAV, atomically."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (C.c_int16 * frames)()
    engine_lib().pk_f32_to_s16(data, frames, pcm)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(pcm))
    tmp.replace(path)
    return path


def build_kit(paths, out_path, rate: int | None = None) -> list[tuple[float, float]]:
    """Up to sixteen files into one WAV at `out_path`, one per pad in order.
    `rate` defaults to the first file's. Returns each file's region."""
    paths = list(paths)[:PADS]
    if not paths:
        raise ValueError("a kit needs at least one file")
    samples = [load_sample(p) for p in paths]
    rate = rate or samples[0].sample_rate
    samples = [resample(s, rate) for s in samples]
    gap = int(GAP * rate)
    total = sum(s.frames for s in samples) + gap * (len(samples) + 1)
    data = (C.c_float * total)()
    spans, at = [], gap
    for s in samples:
        C.memmove(C.byref(data, at * 4), s.data, s.frames * 4)
        spans.append((at, at + s.frames))
        at += s.frames + gap
    write_wav(out_path, data, total, rate)
    last = total - 1
    return [(a / last, (b - 1) / last) for a, b in spans]


def chop(sample: Sample, count: int = PADS, how: str = "even", sensitivity: float = 0.5,
         bpm: float | None = None, division: float = 0.25, snap: bool = False) -> list[tuple[float, float]]:
    """Regions for up to `count` pads across a whole sample:

      "even"        equal parts
      "transients"  one per hit (`sensitivity` 0..1: higher finds quieter
                    hits); with `snap` and a `bpm`, each cut moves to the
                    nearest `division` of a beat when one is within half a
                    division, so the parts line up with the tempo
      "beats"       a part every `division` beats at `bpm` (0.25: sixteenths)
    """
    count = max(1, min(PADS, int(count)))
    if how == "even":
        return [(i / count, (i + 1) / count) for i in range(count)]
    if how == "beats":
        if not bpm or bpm <= 0:
            raise ValueError("chopping by beats needs a tempo")
        cuts = [c for c in grid(sample, bpm, division)[:count]]
    elif how == "transients":
        cuts = transients(sample, count, sensitivity)
        if snap and bpm:
            lines = grid(sample, bpm, division)
            step = lines[1] - lines[0] if len(lines) > 1 else 1.0
            moved = []
            for c in cuts:
                near = min(lines, key=lambda g: abs(g - c))
                moved.append(near if abs(near - c) <= step / 2 else c)
            cuts = sorted(set(moved))
    else:
        raise ValueError(f"unknown way to chop: {how!r}")
    ends = cuts[1:] + [1.0]
    return list(zip(cuts, ends))


def grid(sample: Sample, bpm: float, division: float = 0.25) -> list[float]:
    """Where every `division` of a beat falls in the sample at `bpm`, as
    shares of it, from 0."""
    frames_per = division * 60.0 / bpm * sample.sample_rate
    last = max(1, sample.frames - 1)
    out, k = [], 0
    while k * frames_per < last - 1:
        out.append(k * frames_per / last)
        k += 1
    return out


def loop_bpm(seconds: float, low: float = 80.0, high: float = 160.0) -> float | None:
    """The tempo a loop of `seconds` is at, if it is 1, 2, 4 or 8 bars of
    4/4: the one that lands between `low` and `high` BPM."""
    for bars in (1, 2, 4, 8, 0.5):
        bpm = bars * 4 * 60.0 / seconds if seconds > 0 else 0
        if low <= bpm <= high:
            return bpm
    return None


def transients(sample: Sample, most: int = PADS, sensitivity: float = 0.5) -> list[float]:
    """Where the hits are, as shares of the sample: rises in a ~5 ms
    loudness envelope against the level just before them. Always starts with
    0. The strongest `most` are kept, at least 40 ms apart."""
    hop = max(1, int(sample.sample_rate * 0.005))
    bins = max(1, sample.frames // hop)
    env = [max(-lo, hi) for lo, hi in sample.peaks(bins)]
    top = max(env) or 1.0
    floor = top * (0.25 - 0.22 * sensitivity)          # ignore anything quieter than this
    ratio = 3.0 - 1.8 * sensitivity                     # how much louder than just before
    cands = []
    for i in range(1, bins):
        before = max(env[max(0, i - 4):i])
        if env[i] >= floor and env[i] > before * ratio + 1e-6:
            cands.append((env[i] - before, i))
    gap_bins = max(1, int(0.04 * sample.sample_rate / hop))
    chosen = [0]
    for _strength, i in sorted(cands, reverse=True):
        if len(chosen) >= most:
            break
        if all(abs(i - j) >= gap_bins for j in chosen):
            chosen.append(i)
    pre = PREROLL * sample.sample_rate
    last = max(1, sample.frames - 1)
    return sorted({0.0} | {max(0.0, (i * hop - pre) / last) for i in chosen if i})
