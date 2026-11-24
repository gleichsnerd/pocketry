"""Patterns made for you: Euclidean rhythms and dice.

    euclid(5, 16)                          # five hits spread as evenly as 16 steps allow
    fill_euclid(track, 5, rotate=2)        # the shown pattern becomes that rhythm (one undo step)
    dice_notes(track, seq.transposer, 0.5) # half the steps that play get new notes, in key
    dice_velocity(track, 0.8)              # velocities shaken (accents fall where they may)
    dice_rhythm(track, 0.25)               # a quarter of the steps switched the other way

Every one is a single undo step, changes only the pattern the track shows,
and takes an optional seed so the same call gives the same result.
"""
from __future__ import annotations

import copy
import random

from .transpose import SCALES


def euclid(pulses: int, steps: int, rotate: int = 0) -> list:
    """`pulses` hits over `steps`, as evenly as can be (the first on step 1),
    then turned `rotate` steps later."""
    steps = max(1, int(steps))
    pulses = max(0, min(steps, int(pulses)))
    hits = _bjorklund(pulses, steps)
    r = int(rotate) % steps
    return hits[-r:] + hits[:-r] if r else hits


def _bjorklund(pulses: int, steps: int) -> list:
    """Bjorklund's algorithm: the hits and rests paired off like Euclid's
    remainders, giving the familiar forms (x..x..x. for 3 in 8)."""
    if pulses <= 0:
        return [False] * steps
    if pulses >= steps:
        return [True] * steps
    a, b = [[True] for _ in range(pulses)], [[False] for _ in range(steps - pulses)]
    while len(b) > 1:
        n = min(len(a), len(b))
        a, b = [a[i] + b[i] for i in range(n)], (a[n:] if len(a) > n else b[n:])
    return [x for part in a + b for x in part]


def _edit(track, label: str, change) -> None:
    track._edit(label, list(range(track.length)), change)


def fill_euclid(track, pulses: int, steps: int | None = None, rotate: int = 0, note: int | None = None,
                velocity: float = 0.8) -> list:
    """The shown pattern becomes a Euclidean rhythm over `steps` (default its
    length, which it also becomes). A hit keeps a step's notes when it had
    some, else plays `note` (default the track's); every other step is
    switched off (its notes and locks stay for later)."""
    n = track.length if steps is None else max(1, min(64, int(steps)))
    hits = euclid(pulses, n, rotate)

    def change():
        for i, on in enumerate(hits):
            st = track.steps[i]
            st.on = on
            if on and not st.notes:
                st.notes = [track.note if note is None else int(note)]
                st.velocity = velocity

    label = f"{track.name} euclid {int(pulses)}/{n}"
    h, old = track.history, track.length
    group = h.group(label) if h is not None else None
    if group is not None:
        group.__enter__()
    try:
        if n != old:
            track.length = n
            if h is not None:
                p = track.pattern

                def put(v):
                    return lambda: track._lengths.__setitem__(p, v)
                h.record(label, put(old), put(n))
        track._edit(label, list(range(n)), change)
    finally:
        if group is not None:
            group.__exit__(None, None, None)
    return hits


def _scale_notes(transposer, low: int, high: int) -> list:
    sc = SCALES.get(transposer.scale, SCALES["MAJOR"]) if transposer is not None else SCALES["MAJOR"]
    key = transposer.key if transposer is not None else 0
    return [n for n in range(low, high + 1) if (n - key) % 12 in sc]


def dice_notes(track, transposer=None, amount: float = 0.5, low: int | None = None, high: int | None = None,
               seed: int | None = None) -> int:
    """New notes for `amount` of the steps that play, from the key and scale
    (the transposer's, else C major), within `low`..`high` (default an octave
    either side of the notes there now). Chords keep their shape. Returns how
    many steps changed."""
    rng = random.Random(seed)
    on = [i for i in range(track.length) if track.steps[i].on and track.steps[i].notes]
    if not on:
        return 0
    now = [n for i in on for n in track.steps[i].notes]
    low = min(now) - 12 if low is None else int(low)
    high = max(now) + 12 if high is None else int(high)
    pool = _scale_notes(transposer, max(0, low), min(127, high)) or list(range(low, high + 1))
    picked = rng.sample(on, max(1, round(len(on) * max(0.0, min(1.0, amount)))))

    def change():
        for i in picked:
            st = track.steps[i]
            root = rng.choice([n for n in pool if n != st.notes[0]] or pool)   # a new note, not the same again
            st.notes = [max(0, min(127, root + (n - st.notes[0]))) for n in st.notes]
    _edit(track, f"{track.name} dice notes", change)
    return len(picked)


def dice_velocity(track, amount: float = 0.5, seed: int | None = None) -> None:
    """Every playing step's velocity moved at random by up to `amount` of the way to soft or loud."""
    rng = random.Random(seed)
    a = max(0.0, min(1.0, amount))

    def change():
        for i in range(track.length):
            st = track.steps[i]
            if st.on:
                st.velocity = round(max(0.1, min(1.0, st.velocity + (rng.random() * 2 - 1) * a * 0.6)), 3)
    _edit(track, f"{track.name} dice velocity", change)


def dice_rhythm(track, amount: float = 0.25, seed: int | None = None) -> int:
    """Switch `amount` of the steps the other way: rests start playing (the
    track's note, or the nearest playing step's notes) and hits rest."""
    rng = random.Random(seed)
    n = track.length
    picked = rng.sample(range(n), max(1, round(n * max(0.0, min(1.0, amount)))))
    before = copy.deepcopy([track.steps[i] for i in range(n)])

    def change():
        for i in picked:
            st = track.steps[i]
            if st.on:
                st.on = False
            else:
                near = sorted((abs(i - j), j) for j in range(n) if before[j].on and before[j].notes)
                st.on = True
                if not st.notes:
                    st.notes = list(before[near[0][1]].notes) if near else [track.note]
    _edit(track, f"{track.name} dice rhythm", change)
    return len(picked)
