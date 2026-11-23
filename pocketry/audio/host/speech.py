"""Speaking and singing into samples, with CHIMERA (libpk_chimera): a voice
made by simulating air through a throat, mouth and nose, by Jameson Hodge
(github.com/jamesondh/chimera-vocal-synth, MIT).

    from pocketry.audio.host.speech import say, sing
    s = say("Hello from the pocket.", body="female")       # a Sample
    s = sing("twin-kle twin-kle", [(60, 1), (60, 1), (67, 1), (67, 1)], bpm=100)

Rendering takes a while (a few times faster than real time on a desktop,
slower than real time on a handheld): call these off the UI and audio
threads, as Audio.speak and Audio.sing do. English words come from the CMU
pronouncing dictionary (pocketry/audio/data, loaded the first time), and
letter-to-sound rules for anything it lacks.
"""
from __future__ import annotations

import ctypes as C
import gzip
import threading
import wave
from pathlib import Path

from .native import LIB_EXT, native_dir
from .samples import Sample

BODIES = ("male", "female", "child")
DICT = Path(__file__).resolve().parent.parent / "data" / "cmudict.txt.gz"

_lib = None
_lock = threading.Lock()


def available() -> bool:
    return (native_dir() / f"libpk_chimera{LIB_EXT}").exists()


def lib():
    """The library, with the dictionary loaded into it (once)."""
    global _lib
    with _lock:
        if _lib is None:
            path = native_dir() / f"libpk_chimera{LIB_EXT}"
            if not path.exists():
                raise OSError("libpk_chimera is not built (python3 tools/build_native.py, with cargo)")
            l = C.CDLL(str(path))
            fp = C.POINTER(C.POINTER(C.c_float))
            l.pk_chimera_load_dict.argtypes = [C.c_char_p]
            l.pk_chimera_say.argtypes = [C.c_char_p, C.c_int, C.c_float, C.c_float, fp]
            l.pk_chimera_sing.argtypes = [C.c_char_p, C.POINTER(C.c_float), C.c_int, C.c_float, C.c_int, C.c_float, fp]
            l.pk_chimera_free.argtypes = [C.POINTER(C.c_float), C.c_int]
            if DICT.exists():
                l.pk_chimera_load_dict(gzip.decompress(DICT.read_bytes()))
            _lib = l
        return _lib


def _take(l, ptr, frames: int, sample_rate: int, label: str) -> Sample:
    data = (C.c_float * frames)()
    C.memmove(data, ptr, frames * 4)
    l.pk_chimera_free(ptr, frames)
    peak = max((abs(x) for x in data), default=0.0)
    if peak > 0.95:  # the model can be loud on plosives: keep the sample under full scale
        g = 0.95 / peak
        for i in range(frames):
            data[i] *= g
    return Sample(data, frames, sample_rate, label)


def _body(body) -> int:
    return BODIES.index(body) if isinstance(body, str) else int(body)


def say(text: str, body="male", pitch: float = 1.0, sample_rate: int = 48000) -> Sample:
    """English `text` spoken by `body`, its pitch scaled by `pitch`."""
    l = lib()
    out = C.POINTER(C.c_float)()
    n = l.pk_chimera_say(text.encode("utf-8"), _body(body), float(sample_rate), float(pitch), C.byref(out))
    if n <= 0:
        raise ValueError(f"could not speak {text!r}")
    return _take(l, out, n, sample_rate, "")


def sing(lyrics: str, notes, bpm: float = 100.0, body="male", sample_rate: int = 48000) -> Sample:
    """`lyrics` sung one syllable per note: `notes` is (MIDI note, beats)
    pairs, a note of 0 being a rest. Hyphens split words into syllables."""
    l = lib()
    flat = (C.c_float * (2 * len(notes)))(*[float(x) for n in notes for x in n])
    out = C.POINTER(C.c_float)()
    n = l.pk_chimera_sing(lyrics.encode("utf-8"), flat, len(notes), float(bpm), _body(body), float(sample_rate),
                          C.byref(out))
    if n == -2:
        raise ValueError("the lyrics' syllables and the notes do not match one for one")
    if n <= 0:
        raise ValueError(f"could not sing {lyrics!r}")
    return _take(l, out, n, sample_rate, "")


def save_wav(sample: Sample, path) -> Path:
    path = Path(path)
    pcm = (C.c_int16 * sample.frames)(*[int(max(-1.0, min(1.0, x)) * 32767) for x in sample.data])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sample.sample_rate))
        w.writeframes(bytes(pcm))
    sample.path = str(path)
    return path
