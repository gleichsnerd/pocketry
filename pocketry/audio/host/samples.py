"""Sample loading without NumPy. Samples are mono float arrays owned by
ctypes (modules take mono); `channels` remembers what the file had.

`load_sample(path)` reads WAV, FLAC and MP3 through miniaudio's decoders
when the native device library is there, and WAV in Python otherwise."""
from __future__ import annotations

import array
import ctypes as C
import sys
import wave
from dataclasses import dataclass

from .native import engine_lib

MAX_SECONDS = 300  # five minutes is about 58 MB as mono floats: plenty, on a 1 GB handheld
EXTENSIONS = {".wav", ".flac", ".mp3", ".ogg"}


@dataclass
class Sample:
    data: object  # ctypes float array
    frames: int
    sample_rate: int
    path: str = ""
    channels: int = 1     # in the file; the data is always mono
    truncated: bool = False  # the file was longer than MAX_SECONDS

    @property
    def seconds(self) -> float:
        return self.frames / self.sample_rate if self.sample_rate else 0.0

    def peaks(self, bins: int) -> list[tuple[float, float]]:
        out = (C.c_float * (bins * 2))()
        engine_lib().pk_peaks(self.data, self.frames, out, bins)
        return [(out[2 * i], out[2 * i + 1]) for i in range(bins)]


_decoder = None


def _decoder_lib():
    """The device library's decoder, or None if it is not built here."""
    global _decoder
    if _decoder is None:
        from .native import LIB_EXT, native_dir
        path = native_dir() / f"libpk_audio{LIB_EXT}"
        _decoder = False
        if path.exists():
            try:
                lib = C.CDLL(str(path))
                lib.pk_decode.restype = C.POINTER(C.c_float)
                lib.pk_decode.argtypes = [C.c_char_p, C.c_int] + [C.POINTER(C.c_int)] * 4
                lib.pk_decode_free.argtypes = [C.POINTER(C.c_float)]
                lib.pk_decode_free.restype = None
                lib.pk_decode_to_raw.restype = C.c_int
                lib.pk_decode_to_raw.argtypes = [C.c_char_p, C.c_char_p, C.c_int] + [C.POINTER(C.c_int)] * 2
                _decoder = lib
            except (OSError, AttributeError):
                _decoder = False
    return _decoder or None


def load_sample(path, max_seconds: float = MAX_SECONDS, stereo: bool = False) -> Sample:
    """Any supported file as a mono Sample. Stereo is mixed down, unless `stereo`: then a
    two-channel file stays two channels, interleaved (channels 2). Raises ValueError for a
    file that cannot be read."""
    lib = _decoder_lib()
    if lib is None:
        if str(path).lower().endswith(".wav"):
            return load_wav(path)
        raise ValueError("FLAC, MP3 and OGG need the native device library (libpk_audio)")
    frames, channels, rate, cut = C.c_int(), C.c_int(), C.c_int(), C.c_int()
    max_frames = int(max_seconds * 192000)  # the rate is not known until the file is open: cut below
    ptr = lib.pk_decode(str(path).encode(), max_frames, C.byref(frames), C.byref(channels), C.byref(rate),
                        C.byref(cut))
    if not ptr:
        raise ValueError(f"cannot read {path}: not a WAV, FLAC, MP3 or OGG file, or damaged")
    try:
        n = min(frames.value, int(max_seconds * rate.value))
        ch = channels.value
        if stereo and ch == 2:
            out = (C.c_float * (2 * n))()
            C.memmove(out, ptr, n * 8)
            return Sample(out, n, rate.value, str(path), 2, bool(cut.value) or n < frames.value)
        out = (C.c_float * n)()
        if ch == 1:
            C.memmove(out, ptr, n * 4)
        else:
            engine_lib().pk_f32_to_mono_f32(ptr, n, ch, out)
        return Sample(out, n, rate.value, str(path), ch, bool(cut.value) or n < frames.value)
    finally:
        lib.pk_decode_free(ptr)


def decode_to_raw(path, out_path, max_seconds: float = 3 * 3600) -> tuple[int, int]:
    """Any supported file, mixed to mono and written to `out_path` as raw
    32-bit floats, a piece at a time: a long file never sits in memory
    whole. Returns (frames, sample rate)."""
    lib = _decoder_lib()
    if lib is not None:
        rate, cut = C.c_int(), C.c_int()
        n = lib.pk_decode_to_raw(str(path).encode(), str(out_path).encode(), int(max_seconds * 192000),
                                 C.byref(rate), C.byref(cut))
        if n <= 0:
            raise ValueError(f"cannot read {path}: not a WAV, FLAC, MP3 or OGG file, or damaged")
        return n, rate.value
    sample = load_sample(path, max_seconds)  # no device library: whole, the slow way
    with open(out_path, "wb") as f:
        f.write(bytes(sample.data))
    return sample.frames, sample.sample_rate


def load_wav(path) -> Sample:
    try:
        w = wave.open(str(path), "rb")
    except (wave.Error, EOFError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from None
    with w:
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
