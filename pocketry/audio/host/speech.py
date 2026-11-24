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
            l.pk_chimera_shape.argtypes = [C.c_int, C.c_int, C.POINTER(C.c_float), C.c_int]
            l.pk_chimera_info.argtypes = [C.c_int, C.POINTER(C.c_float)]
            l.pk_chimera_tell.argtypes = [C.c_int, C.c_char_p, C.c_float, C.c_float]
            l.pk_chimera_call_name.argtypes = [C.c_int, C.c_int]
            l.pk_chimera_call_name.restype = C.c_char_p
            l.pk_chimera_set_divider.argtypes = [C.c_int]
            l.pk_chimera_divider.argtypes = [C.c_float]
            if DICT.exists():
                l.pk_chimera_load_dict(gzip.decompress(DICT.read_bytes()))
            _lib = l
        return _lib


RATES = ("auto", "full", "half", "third")


def set_rate(rate: str = "auto") -> None:
    """How fast CHIMERA modules created from now on run their airway:
    "full" (the host's rate), "half" or "third" (about 3x and 7x cheaper,
    losing only the top of the breath noise), or "auto" (half on ARM
    handhelds, full elsewhere; PK_CHIMERA_RATE overrides). Modules already
    playing keep theirs. Speaking and singing into samples are unaffected."""
    lib().pk_chimera_set_divider(RATES.index(rate))


def rate(sample_rate: float = 48000.0) -> str:
    """The rate a module created now at `sample_rate` would use."""
    return RATES[lib().pk_chimera_divider(float(sample_rate))]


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


# -- a live voice module ("voice"): what it looks like, and telling it to talk --------------
SHAPES = ("outer", "inner", "tongue", "velum", "upper_lip", "lower_lip", "upper_teeth", "lower_teeth", "jaw",
          "epiglottis", "nasal")


def voice_id(engine, slot_key: str) -> int:
    """Which CHIMERA voice a "voice" slot is (its readout 2)."""
    return int(round(engine.readout(engine.slot(slot_key).index, 2)))


def shapes(voice: int, max_points: int = 512) -> dict:
    """The voice's vocal tract as drawn: name -> [(x, y)] in cm, from the
    audio thread's latest picture (about 40 a second)."""
    l = lib()
    buf = (C.c_float * (2 * max_points))()
    out = {}
    for i, name in enumerate(SHAPES):
        n = l.pk_chimera_shape(voice, i, buf, max_points)
        out[name] = [(buf[2 * k], buf[2 * k + 1]) for k in range(max(0, n))]
    return out


def info(voice: int) -> dict:
    """pitch (Hz), level (0..1), body, speaking, keys held."""
    buf = (C.c_float * 5)()
    if lib().pk_chimera_info(voice, buf) != 0:
        return {}
    return {"pitch": buf[0], "level": buf[1], "body": BODIES[int(buf[2]) % 3], "speaking": buf[3] > 0.5,
            "keys": int(buf[4])}


def tell(voice: int, text: str, rate: float = 1.0, pitch: float = 1.0) -> None:
    """Make a live voice module say `text` (it starts within about 25 ms of
    the next audio block): its mouth moves on screen as it talks."""
    if lib().pk_chimera_tell(voice, text.encode("utf-8"), float(rate), float(pitch)) != 0:
        raise ValueError("no such voice")


CRITTERS = ("seal", "elephant", "alligator", "songbird")
MOUTH_SOUNDS = ("kick", "hi-hat", "open hat", "snare", "rimshot", "inward snare", "tongue click", "lip pop",
                "crash")   # from C2 (36) up; keys from HUM FROM up hum their note


def call_name(species: int, call: int) -> str:
    """The name of a creature's call ("" if there is no such call)."""
    got = lib().pk_chimera_call_name(int(species), int(call))
    return got.decode("utf-8") if got else ""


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
