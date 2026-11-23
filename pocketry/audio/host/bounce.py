"""Bouncing: the whole mix, or each mixer strip on its own (stems), to WAV
files, faster than real time.

    audio.bounce("song.wav", seconds=20)
    audio.bounce("song.wav", seconds=20, stems=True)   # also "song - bass.wav" ...

The device is paused while it runs, other threads' changes are held back
until it ends (see Engine.hold), the engine starts from silence
(modules reset, queued events dropped), and every pass is rendered the same
way, so stems line up sample for sample and sum to what the mix plays
before the master chain. A sequencer takes part through two callbacks
(`prepare` before each pass, `before_block(frames)` before each block); the
music layer's `Music.bounce` uses them.

A stem is a strip after its fader and pan, without the sends it makes:
bus returns are stems of their own. The master chain and volume apply to
the mix only.
"""
from __future__ import annotations

import ctypes as C
import wave
from pathlib import Path

from .native import SLOT_ALL

BLOCK = 512
PAIRS = 7  # output pairs per pass after main (16 outputs)


def _stem_path(path: Path, name: str) -> Path:
    return path.with_name(f"{path.stem} - {name}{path.suffix}")


def bounce(audio, path, seconds: float, stems=False, prepare=None, before_block=None, mix: bool = True) -> list:
    """Render and write; returns the paths written (the mix first). `stems`
    is True for every strip, or a list of strip keys for just those; `mix`
    False leaves the mix out (to bounce only stems)."""
    path = Path(path)
    engine = audio.engine
    lib = engine.lib
    total = int(seconds * engine.sample_rate)
    every = list(audio.mixer.strips)
    strips = every if stems is True else [s for s in every if s.key in stems] if stems else []
    groups = ([[]] if mix else []) + [strips[i:i + PAIRS] for i in range(0, len(strips), PAIRS)]
    out_slot = {s.key: (engine.slot(s.key).index, s["output"].spec.index) for s in every}

    def route(strip, pair):
        slot, param = out_slot[strip.key]
        engine.set_param(slot, param, pair)
    written = []
    hold = engine.hold()  # knobs turned and notes played meanwhile stay out of the files
    hold.__enter__()      # (raises if a bounce is already running: nothing paused yet)
    try:
        audio.backend.pause()
        for group in groups:  # the mix first, then the strips, up to seven a pass
            engine.clear_events(SLOT_ALL)
            engine.all_notes_off()
            engine.reset()
            for strip in every:  # a bounce is everything in main, whatever goes to separate outputs live
                route(strip, 0)
            for k, strip in enumerate(group):  # each strip to its own output pair, for this pass only
                route(strip, k + 1)
            channels = 2 * (1 + len(group))
            buf = (C.c_float * (BLOCK * channels))()
            pair = (C.c_int16 * (BLOCK * 2))()
            if prepare:
                prepare()
            names = [path] if not group else [_stem_path(path, s.name) for s in group]
            files = []
            for p in names:
                w = wave.open(str(p), "wb")
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(engine.sample_rate)
                files.append(w)
            try:
                done = 0
                while done < total:
                    n = min(BLOCK, total - done)
                    if before_block:
                        before_block(n)
                    engine.render_multi(buf, n, channels)
                    for k, w in enumerate(files):  # the mix is pair 0; a pass of stems uses pairs 1..
                        lib.pk_pair_to_s16(buf, n, channels, k + (1 if group else 0), pair)
                        w.writeframesraw(bytes(pair)[: n * 4])
                    done += n
            finally:
                for w in files:
                    w.close()
            written += names
    finally:
        for strip in every:
            route(strip, strip["output"].value)
        engine.clear_events(SLOT_ALL)
        engine.all_notes_off()
        try:
            hold.__exit__(None, None, None)
        finally:
            audio.backend.resume()
    return written
