"""Several recordings handed to one module at once: what "sampled" (Prismo
Sampler) plays across the keys, and "kit" (Prismo Kit) on its pads.

    zones = [Zone(piano_c3, root=48, hi=53), Zone(piano_c4, root=60, lo=54)]
    load_zones(audio.engine, "t1", zones)

A Zone's `sound` is a Sample (audio/host/samples.py), mono or stereo; zones may
share one. The engine keeps its own copy, so nothing need be kept here.
"""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass

ZONES, LAYERS, PLACE = 7420.0, 7421.0, 24       # PLACE: PACK_PLACE in pack.h
OFF, FORWARD, PINGPONG, SUSTAIN = range(4)


@dataclass
class Zone:
    sound: object
    root: float = 60.0            # the note it sounds as it is, with a fraction for cents
    lo: int = 0
    hi: int = 127
    soft: float = 0.0             # the strengths it's for, 0..1
    hard: float = 1.0
    start: int = 0                # frames; end 0: to the end
    end: int = 0
    loop: int = OFF
    loop_start: int = 0
    loop_end: int = 0
    loop_fade: int = 0
    follow: float = 1.0           # its pitch follows the key
    one_shot: bool = False        # it plays to its end however short the press
    gain: float = 0.0             # dB
    choke: int = 0
    pan: float = 0.0              # -1 left .. 1 right
    robin: int = 0                # zones of one round robin take turns; turn: this one's, from 1
    turn: int = 0
    tune: float = 0.0             # semitones, whether or not its pitch follows the key
    fade_lo: float = 0.0          # keys from its lowest it fades in over, and to its highest it fades out over
    fade_hi: float = 0.0
    fade_soft: float = 0.0        # and strengths
    fade_hard: float = 0.0
    rest: object = None           # what else a font says of it (instruments.py): envelopes, vibrato, wheels and pedals
    waits: bool = False           # it isn't for a key pressed as things are: a pedal's thump, a key coming up


def place32(n: int) -> int:
    """A count of frames as the engine will read it from a float: past 2^24 not every one can be said, and one
    rounded up could be past the end."""
    spare = max(0, int(n).bit_length() - 24)
    return int(n) >> spare << spare


def pack(magic: float, sounds: list, places: list, more=()) -> tuple:
    """(buffer, how many floats): see native/src/prismo/pack.h. `more`: arrays of floats to go after the audio."""
    head = 3 + 5 * len(sounds) + PLACE * len(places)
    counts = [s.frames * max(1, min(2, _channels(s))) for s in sounds]
    total = head + sum(counts) + sum(map(len, more))
    buf = (C.c_float * max(4, total))()
    buf[0], buf[1], buf[2] = magic, float(len(sounds)), float(len(places))
    at = 0
    for i, (s, n) in enumerate(zip(sounds, counts)):
        k = 3 + 5 * i
        buf[k:k + 5] = [float(at // 65536), float(at % 65536), float(place32(s.frames)), float(n // s.frames), float(s.sample_rate)]
        C.memmove(C.byref(buf, 4 * (head + at)), s.data, 4 * n)
        at += n
    for i, p in enumerate(places):
        k = 3 + 5 * len(sounds) + PLACE * i
        buf[k:k + PLACE] = [float(x) for x in p] + [0.0] * (PLACE - len(p))
    at += head
    for x in more:
        buf[at:at + len(x)] = x
        at += len(x)
    return buf, len(buf)


def _channels(s) -> int:
    """How many its data has: a mixed-down Sample remembers its file's two, but holds one."""
    return len(s.data) // s.frames if s.frames else 1


def _once(sounds) -> tuple:
    kept, index = [], {}
    for s in sounds:
        if id(s) not in index:
            index[id(s)] = len(kept)
            kept.append(s)
    return kept, index


def load_zones(engine, slot_key: str, zones: list) -> None:
    """Give a "sampled" slot its recordings, in place of what it had. None: silence."""
    sounds, index = _once(z.sound for z in zones)
    places = [(index[id(z.sound)], z.root, z.lo, z.hi, z.soft, z.hard, z.start, z.end, z.loop, z.loop_start, z.loop_end,
               z.loop_fade, z.follow, z.one_shot, z.gain, z.choke, z.pan, z.robin, z.turn, z.tune,
               z.fade_lo, z.fade_hi, z.fade_soft, z.fade_hard) for z in zones]
    rests = [z.rest or () for z in zones]
    more = [x for r in rests for x in ((float(len(r)),), r)] if any(rests) else ()
    buf, n = pack(ZONES, sounds, places, more)
    engine.load_sample(engine.slot(slot_key).index, buf, n, float(engine.sample_rate))


def load_layers(engine, slot_key: str, layers: list) -> None:
    """Give a "kit" slot recordings to play: [(pad 0-15, sound, softest, hardest, turn)].
    A pad with none keeps its own sound."""
    sounds, index = _once(x[1] for x in layers)
    buf, n = pack(LAYERS, sounds, [(index[id(s)], pad, soft, hard, turn) for pad, s, soft, hard, turn in layers])
    engine.load_sample(engine.slot(slot_key).index, buf, n, float(engine.sample_rate))
