"""Rendering a sequence to a WAV file, faster than real time."""
from __future__ import annotations

import ctypes as C
import wave


def render_wav(engine, sequencer, path, seconds: float, block: int = 256) -> None:
    """Play `sequencer` from the start for `seconds` and write the result.
    Each block's steps are scheduled just before it is rendered, so the
    timing is exactly what a live device would play."""
    buf = (C.c_int16 * (block * 2))()
    total = int(seconds * engine.sample_rate)
    if not sequencer.playing:
        sequencer.play()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(engine.sample_rate)
        done = 0
        while done < total:
            n = min(block, total - done)
            sequencer.advance(engine.frames + n)
            engine.render_s16(buf, n)
            w.writeframesraw(bytes(buf)[: n * 4])
            done += n
