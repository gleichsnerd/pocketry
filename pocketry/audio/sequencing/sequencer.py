"""A step sequencer that schedules onto the engine's frame clock.

    seq = Sequencer(engine, params)
    bass = seq.add_track("bass", slot="fm", length=16, rate=0.25)  # 16ths
    bass.set(0, 36)                                # step 0 plays C2
    bass.set(4, 43, gate=0.9, locks={"fm.amount": 0.8})
    seq.play()
    ...  seq.advance() regularly (the Music service does it on a thread)

Every step becomes events at exact frames: note-ons, note-offs, and
parameter locks (a step's own value for a control, put back when the step
ends). `advance()` schedules everything due before a horizon a little
ahead of the engine; it can run late without the music running late, as
long as it runs before the horizon is rendered.
"""
from __future__ import annotations

import copy
import random
import threading
from dataclasses import dataclass, field

from ..host.native import SLOT_ALL
from .clock import Transport

MAX_STEPS = 64
MAX_OFFSET = 0.49  # a step may be nudged up to just under half a step either way
RATES = {"1/4": 1.0, "1/8": 0.5, "1/16": 0.25, "1/32": 0.125}  # beats per step


@dataclass
class Step:
    on: bool = False
    notes: list = field(default_factory=list)  # MIDI note numbers; more than one is a chord
    velocity: float = 0.8
    gate: float = 0.5                          # share of the step the notes are held; >1 ties over
    chance: float = 1.0                        # probability the step plays, 0..1
    locks: dict = field(default_factory=dict)  # param id -> value for this step
    offset: float = 0.0                        # played early (<0) or late (>0), in steps, -0.5..0.5

    def to_dict(self) -> dict:
        d = {"on": self.on, "notes": list(self.notes), "velocity": round(self.velocity, 4),
             "gate": round(self.gate, 4), "chance": round(self.chance, 4), "locks": dict(self.locks)}
        if self.offset:
            d["offset"] = round(self.offset, 4)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Step":
        return cls(bool(d.get("on")), [int(n) for n in d.get("notes", [])], float(d.get("velocity", 0.8)),
                   float(d.get("gate", 0.5)), float(d.get("chance", 1.0)),
                   {str(k): float(v) for k, v in d.get("locks", {}).items()},
                   max(-MAX_OFFSET, min(MAX_OFFSET, float(d.get("offset", 0.0)))))

    @property
    def empty(self) -> bool:
        return not self.on and not self.notes and not self.locks


class Track:
    """A row of steps for one engine slot (or every note engine, slot=None)."""

    def __init__(self, name: str, slot: str | None = None, length: int = 16, rate: float = 0.25,
                 note: int = 60):
        self.name = name
        self.slot = slot
        self.length = max(1, min(MAX_STEPS, int(length)))
        self.rate = float(rate)   # beats per step
        self.note = int(note)     # what a newly switched-on step plays
        self.mute = False
        self.steps = [Step() for _ in range(MAX_STEPS)]
        self.history = None       # a core History: step edits are recorded into it
        self._next = 0            # the next step number (counting from play) to schedule
        self._skip = set()        # step numbers already played by hand while recording

    # Every edit goes through _edit, which records it for undo. Changing
    # step objects directly works too, but cannot be undone.
    def _edit(self, label: str, indexes, change, merge=None):
        before = {i: copy.deepcopy(self.steps[i]) for i in indexes}
        result = change()
        after = {i: copy.deepcopy(self.steps[i]) for i in indexes}
        h = self.history
        if h is not None and before != after:
            def put(states):
                for i, s in states.items():
                    self.steps[i] = copy.deepcopy(s)
            h.record(label, lambda: put(before), lambda: put(after), merge=merge)
        return result

    def set(self, index: int, notes, velocity: float = 0.8, gate: float = 0.5, chance: float = 1.0,
            locks: dict | None = None) -> Step:
        """Switch a step on with these notes (one number or a list)."""
        notes = [notes] if isinstance(notes, int) else list(notes)

        def change():
            self.steps[index] = Step(True, notes, velocity, gate, chance, dict(locks or {}))
            return self.steps[index]
        return self._edit(f"{self.name} step {index + 1}", [index], change)

    def edit(self, index: int, merge: bool = True, **fields) -> Step:
        """Change some of a step's fields (on, notes, velocity, gate, chance,
        locks). Quick runs of edits to one step are one undo."""
        def change():
            step = self.steps[index]
            for name, value in fields.items():
                if not hasattr(step, name):
                    raise AttributeError(f"a step has no '{name}'")
                setattr(step, name, list(value) if name == "notes" else dict(value) if name == "locks" else value)
            return step
        return self._edit(f"{self.name} step {index + 1}", [index], change,
                          merge=("step", self.name, index) if merge else None)

    def toggle(self, index: int) -> Step:
        def change():
            step = self.steps[index]
            step.on = not step.on
            if step.on and not step.notes:
                step.notes = [self.note]
            return step
        return self._edit(f"{self.name} step {index + 1}", [index], change)

    def quantize(self, strength: float = 1.0) -> None:
        """Pull every step towards the grid: 1.0 puts them all on it, 0.5
        halves how early or late each is. One undo step."""
        keep = 1.0 - max(0.0, min(1.0, strength))
        indexes = [i for i, st in enumerate(self.steps) if st.offset]

        def change():
            for i in indexes:
                self.steps[i].offset *= keep
        self._edit(f"quantize {self.name}", indexes, change)

    def clear(self, index: int | None = None) -> None:
        indexes = list(range(MAX_STEPS)) if index is None else [index]

        def change():
            for i in indexes:
                self.steps[i] = Step()
        label = f"clear {self.name}" if index is None else f"{self.name} step {index + 1}"
        self._edit(label, indexes, change)

    def to_dict(self) -> dict:
        return {"name": self.name, "slot": self.slot, "length": self.length, "rate": self.rate,
                "note": self.note, "mute": self.mute,
                "steps": {str(i): s.to_dict() for i, s in enumerate(self.steps) if not s.empty}}

    def load_dict(self, d: dict) -> None:
        self.length = max(1, min(MAX_STEPS, int(d.get("length", self.length))))
        self.rate = float(d.get("rate", self.rate))
        self.note = int(d.get("note", self.note))
        self.mute = bool(d.get("mute", False))
        self.clear()
        for i, s in d.get("steps", {}).items():
            if 0 <= int(i) < MAX_STEPS:
                self.steps[int(i)] = Step.from_dict(s)


class Sequencer:
    def __init__(self, engine, params=None, transport: Transport | None = None, lookahead: float = 0.12,
                 seed: int | None = None):
        self.engine = engine
        self.params = params
        self.transport = transport or Transport(engine)
        self.lookahead = int(lookahead * engine.sample_rate)
        self.tracks: list[Track] = []
        self.swing = 50.0             # percent: 50 straight, 75 a heavy shuffle
        self.quantize = 1.0           # how hard recorded notes snap to the steps, 0..1
        self.dropped = 0              # events the engine's queue refused
        self.late = 0                 # steps scheduled after their frame was rendered (a stalled scheduler)
        self._horizon = 0
        self._lock = threading.RLock()
        self._rng = random.Random(seed)
        self._held_locks: dict = {}   # param id -> frame its lock ends, to put back on stop

    # -- tracks ----------------------------------------------------------------
    def add_track(self, name: str, slot: str | None = None, **kw) -> Track:
        if any(t.name == name for t in self.tracks):
            raise ValueError(f"track '{name}' already exists")
        track = Track(name, slot, **kw)
        self.tracks.append(track)
        return track

    def track(self, name: str) -> Track:
        for t in self.tracks:
            if t.name == name:
                return t
        raise KeyError(name)

    # -- timing ------------------------------------------------------------------
    def step_beat(self, track: Track, n: int) -> float:
        """When step number n (counting from play) starts, in beats. Swing
        delays every second step."""
        beat = n * track.rate
        if n % 2 == 1:
            beat += (self.swing / 50.0 - 1.0) * track.rate
        return beat

    def current_step(self, track: Track) -> int | None:
        """The step being heard on a track, or None when stopped."""
        if not self.transport.playing:
            return None
        n = int(self.transport.position() // track.rate)
        return n % track.length

    # -- control -----------------------------------------------------------------
    @property
    def playing(self) -> bool:
        return self.transport.playing

    def play(self, seed: int | None = None) -> None:
        """Start from the first step. A `seed` makes step chance repeat
        exactly (bounces use it so every pass plays the same notes)."""
        with self._lock:
            if seed is not None:
                self._rng.seed(seed)
            start = self.transport.start()
            self._horizon = start
            for t in self.tracks:
                t._next = 0
                t._skip.clear()

    def stop(self) -> None:
        """Stop, forget what was scheduled, silence the sequenced notes and
        put locked controls back."""
        with self._lock:
            self.transport.stop()
            slots = {self._slot_index(t) for t in self.tracks}
            for slot in ([SLOT_ALL] if SLOT_ALL in slots else sorted(slots)):
                self.engine.clear_events(slot)
            for slot in slots:
                self.engine.all_notes_off(slot=slot)
            if self.params is not None:
                for pid in self._held_locks:
                    p = self.params[pid]
                    self.engine.set_param(p.slot.index, p.spec.index, p.value)
            self._held_locks.clear()

    def set_bpm(self, bpm: float) -> None:
        """Change tempo for everything not yet scheduled, keeping the beat
        continuous from there."""
        with self._lock:
            if self.transport.playing:
                self.transport.set_bpm(bpm, at_frame=max(self._horizon, self.engine.frames))
            else:
                self.transport.set_bpm(bpm)

    # -- scheduling --------------------------------------------------------------
    def advance(self, until: int | None = None) -> int:
        """Schedule every step that starts before frame `until` (default: the
        engine's frame plus the lookahead). Returns the number of steps."""
        if not self.transport.playing:
            return 0
        with self._lock:
            until = self.engine.frames + self.lookahead if until is None else until
            count = 0
            for track in self.tracks:
                while True:
                    beat = self.step_beat(track, track._next)
                    frame = self.transport.frame_at(beat)
                    end = self.transport.frame_at(self.step_beat(track, track._next + 1))  # where the next begins
                    nudge = round(track.steps[track._next % track.length].offset * (end - frame))
                    if min(frame, frame + nudge) >= until:  # an early step is scheduled in time for itself
                        break
                    self._emit(track, track._next, frame, max(1, end - frame), nudge)
                    track._next += 1
                    count += 1
            self._horizon = max(self._horizon, until)
            return count

    def _slot_index(self, track: Track) -> int:
        return self.engine.slot(track.slot).index if track.slot else SLOT_ALL

    def _send(self, ok: bool) -> None:
        if not ok:
            self.dropped += 1

    def _emit(self, track: Track, n: int, frame: int, length: int, nudge: int = 0) -> None:
        if min(frame, frame + nudge) < self.engine.frames:
            self.late += 1
        step = track.steps[n % track.length]
        if self.params is not None:
            for pid, value in step.locks.items():
                if pid not in self.params:
                    continue
                p = self.params[pid]
                self._send(self.engine.set_param_at(p.slot.index, p.spec.index, value, frame))
                # put the control back when the step ends; a lock on the next
                # step lands just after this, at the same frame, and wins
                self._send(self.engine.set_param_at(p.slot.index, p.spec.index, p.value, frame + length))
                self._held_locks[pid] = frame + length
        if not step.on or track.mute or n in track._skip:
            return
        if step.chance < 1.0 and self._rng.random() >= step.chance:
            return
        slot = self._slot_index(track)
        at = frame + nudge  # the notes move with the step's offset; its locks stay on the grid
        off = at + max(1, int(length * step.gate))
        for note in step.notes:
            self._send(self.engine.note_on(note, step.velocity, slot=slot, when=at))
            self._send(self.engine.note_off(note, slot=slot, when=off))

    # -- recording ------------------------------------------------------------------
    def record_note(self, track: Track, note: int, velocity: float) -> int | None:
        """Write a note played by hand into the nearest step. How far it was
        from the grid is kept as the step's offset, scaled by 1 - `quantize`
        (1.0, the default, snaps it exactly; 0.5 keeps half the feel; 0
        keeps all of it). Returns the step index, or None when stopped."""
        if not self.transport.playing:
            return None
        with self._lock:
            pos = self.transport.position()
            guess = int(round(pos / track.rate))
            n = min((k for k in (guess - 1, guess, guess + 1) if k >= 0),
                    key=lambda k: abs(pos - self.step_beat(track, k)))  # nearest, swing included
            offset = (pos - self.step_beat(track, n)) / track.rate * (1.0 - self.quantize)
            offset = max(-MAX_OFFSET, min(MAX_OFFSET, offset))
            index = n % track.length
            step = track.steps[index]
            if n in track._skip and step.on:       # same pass, same step: a chord
                if note not in step.notes:
                    track.edit(index, notes=step.notes + [note])
            else:
                track.edit(index, merge=False, on=True, notes=[note], velocity=velocity, offset=offset)
            if n >= track._next:                   # not scheduled yet: it was just played by hand
                track._skip.add(n)
            return index

    def record_lock(self, track: Track, pid: str, value: float) -> int | None:
        """Write a control move into the step being heard."""
        if not self.transport.playing:
            return None
        with self._lock:
            index = self.current_step(track)
            track.edit(index, locks={**track.steps[index].locks, pid: float(value)})
            return index

    # -- projects -------------------------------------------------------------------
    def snapshot(self, seed: int | None = None) -> "Sequencer":
        """A stopped copy with its own transport, on the same engine: what a
        bounce plays, so editing steps meanwhile changes nothing in the file."""
        from .clock import Transport
        copy = Sequencer(self.engine, self.params, Transport(self.engine, self.transport.bpm),
                         self.lookahead / self.engine.sample_rate, seed)
        with self._lock:
            copy.swing = self.swing
            copy.quantize = self.quantize
            for t in self.tracks:
                copy.add_track(t.name, t.slot).load_dict(t.to_dict())
        return copy

    def to_dict(self) -> dict:
        return {"bpm": self.transport.bpm, "swing": self.swing, "quantize": self.quantize,
                "tracks": [t.to_dict() for t in self.tracks]}

    def load_dict(self, d: dict) -> list[str]:
        """Apply a saved sequence. Tracks this app does not have are
        returned rather than treated as errors."""
        self.set_bpm(float(d.get("bpm", self.transport.bpm)))
        self.swing = min(75.0, max(50.0, float(d.get("swing", 50.0))))
        self.quantize = min(1.0, max(0.0, float(d.get("quantize", 1.0))))
        unknown = []
        for td in d.get("tracks", []):
            try:
                self.track(td.get("name")).load_dict(td)
            except KeyError:
                unknown.append(str(td.get("name")))
        return unknown
