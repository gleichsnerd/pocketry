"""WAV loading without NumPy. Samples are mono float arrays owned by ctypes."""
from __future__ import annotations

import array
import ctypes as C
import sys
import wave
from dataclasses import dataclass

from .native import engine_lib

MAX_SECONDS = 120  # refuse absurdly long files on a 1 GB handheld


@dataclass
class Sample:
    data: object  # ctypes float array
    frames: int
    sample_rate: int
    path: str = ""

    @property
    def seconds(self) -> float:
        return self.frames / self.sample_rate if self.sample_rate else 0.0

    def peaks(self, bins: int) -> list[tuple[float, float]]:
        out = (C.c_float * (bins * 2))()
        engine_lib().pk_peaks(self.data, self.frames, out, bins)
        return [(out[2 * i], out[2 * i + 1]) for i in range(bins)]


def load_wav(path) -> Sample:
    with wave.open(str(path), "rb") as w:
        ch, width, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        if ch < 1 or sr < 1 or n < 1:
            raise ValueError("empty or invalid WAV")
        n = min(n, MAX_SECONDS * sr)
        raw = w.readframes(n)
    n = len(raw) // (width * ch)
    out = (C.c_float * n)()
    if width == 2:
        pcm = (C.c_int16 * (n * ch)).from_buffer_copy(raw[: n * ch * 2])
        engine_lib().pk_s16_to_mono_f32(pcm, n, ch, out)
        return Sample(out, n, sr, str(path))
    # Less common widths take a slower pure-Python path.
    if width == 1:
        vals = [(b - 128) / 128.0 for b in raw]
    elif width == 3:
        vals = [int.from_bytes(raw[i:i + 3], "little", signed=True) / 8388608.0
                for i in range(0, n * ch * 3, 3)]
    elif width == 4:
        a = array.array("i")
        a.frombytes(raw[: n * ch * 4])
        if sys.byteorder == "big":
            a.byteswap()
        vals = [v / 2147483648.0 for v in a]
    else:
        raise ValueError(f"unsupported sample width: {width * 8} bit")
    for i in range(n):
        out[i] = sum(vals[i * ch:(i + 1) * ch]) / ch
    return Sample(out, n, sr, str(path))
