"""A step sequencer that schedules onto the engine's frame clock.

    seq = Sequencer(engine, params)
    bass = seq.add_track("bass", slot="fm", length=16, rate=0.25)  # 16ths
    bass.set(0, 36)                                # step 0 plays C2
    bass.set(4, 43, gate=0.9, locks={"fm.amount": 0.8})
    seq.play()
    ...  seq.advance() regularly (the Music service does it on a thread)

Every step becomes events at exact frames: note-ons, note-offs, and
parameter locks (a step's own value for a control, put back when the step
ends). A step can also carry components, small rules that change how it
plays (see COMPONENTS):

    bass.set_component(4, "repeat", 3)             # step 5 plays three times in its length
    bass.set_component(12, "fill", 4)              # step 13 only on every fourth time round `advance()` schedules everything due before a horizon a little
ahead of the engine; it can run late without the music running late, as
long as it runs before the horizon is rendered.
"""
from __future__ import annotations

import copy
import math
import random
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field

from ..host.native import SLOT_ALL
from .clock import Transport
from .transpose import Transposer

MAX_STEPS = 64
PATTERNS = 8                   # per track: A .. H, unless a track is made with more
MAX_PATTERNS = 26
PATTERN_NAMES = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SCENES = 16                    # stored arrangements: each track's pattern and mute
MAX_OFFSET = 0.49  # a step may be nudged up to just under half a step either way
RATES = {"1/4": 1.0, "1/8": 0.5, "1/16": 0.25, "1/32": 0.125}  # beats per step

# Step components: name -> (min, max, default, whole numbers?, what it does). Any number can be
# on one step; they apply in this order.
COMPONENTS = {
    "every": (2, 8, 2, True, "plays on the first of every N times round the pattern"),
    "fill": (2, 8, 4, True, "plays only on the last of every N times round (a fill), or whenever FILL is held"),
    "nofill": (1, 1, 1, True, "rests while FILL is held"),
    "octave": (-2, 2, 1, True, "moves the notes by octaves"),
    "wander": (1, 12, 3, True, "moves the notes by a random amount up to this many semitones, either way"),
    "pick": (1, 1, 1, True, "plays one note of the chord, chosen at random each time"),
    "strum": (-1.0, 1.0, 0.3, False, "spreads a chord over this share of the step (negative: top note first)"),
    "loose": (0.0, 1.0, 0.4, False, "nudges the time (up to a quarter step) and the velocity at random"),
    "repeat": (2, 8, 2, True, "plays the step this many times, evenly, in its own length"),
    "fade": (0.0, 1.0, 0.5, False, "with repeat: each repeat this much quieter than the one before"),
    "bend": (-12, 12, -2, True, "slides into the note from this many semitones away over the step"),
    "jump": (1, 64, 1, True, "after this step, carries on from step N (outside song mode)"),
    "arp": (2, 12, 4, True, "plays the chord one note at a time, cycling, this many notes in the step "
                            "(a single note alternates with its octave)"),
    "vibrato": (0.05, 2.0, 0.3, False, "wobbles each note's own pitch by up to this many semitones, "
                                       "six times a second"),
    "sweep": (-24, 24, 12, True, "slides each note's own pitch this many semitones over the step"),
}
CHAIN_MAX = 16                 # patterns in a track's chain
DIRECTIONS = ("FORWARD", "REVERSE", "PINGPONG", "RANDOM")   # which way a track walks its steps
GROOVES = {"STRAIGHT": None, "SHUFFLE": [1.34, 0.66], "LILT": [1.2, 0.8], "LIMP": [1.25, 1.25, 0.75, 0.75],
           "PUSH": [0.85, 1.15], "DRUNK": [1.1, 0.9, 1.05, 0.95, 1.15, 0.85]}


@dataclass
class Step:
    on: bool = False
    notes: list = field(default_factory=list)  # MIDI note numbers; more than one is a chord
    velocity: float = 0.8
    gate: float = 0.5                          # share of the step the notes are held; >1 ties over
    chance: float = 1.0                        # probability the step plays, 0..1
    locks: dict = field(default_factory=dict)  # param id -> value for this step
    offset: float = 0.0                        # played early (<0) or late (>0), in steps, -0.5..0.5
    comps: dict = field(default_factory=dict)  # component name -> value (see COMPONENTS)
    preset: str = ""                           # a preset of the track's engine, for this step only

    def to_dict(self) -> dict:
        d = {"on": self.on, "notes": list(self.notes), "velocity": round(self.velocity, 4),
             "gate": round(self.gate, 4), "chance": round(self.chance, 4), "locks": dict(self.locks)}
        if self.offset:
            d["offset"] = round(self.offset, 4)
        if self.comps:
            d["comps"] = {k: round(v, 4) for k, v in self.comps.items()}
        if self.preset:
            d["preset"] = self.preset
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Step":
        return cls(bool(d.get("on")), [int(n) for n in d.get("notes", [])], float(d.get("velocity", 0.8)),
                   float(d.get("gate", 0.5)), float(d.get("chance", 1.0)),
                   {str(k): float(v) for k, v in d.get("locks", {}).items()},
                   max(-MAX_OFFSET, min(MAX_OFFSET, float(d.get("offset", 0.0)))),
                   {str(k): clamp_component(str(k), float(v)) for k, v in d.get("comps", {}).items()
                    if str(k) in COMPONENTS}, str(d.get("preset", "")))

    @property
    def empty(self) -> bool:
        return not self.on and not self.notes and not self.locks and not self.comps and not self.preset


def clamp_component(name: str, value: float) -> float:
    lo, hi, _d, whole, _w = COMPONENTS[name]
    value = max(lo, min(hi, float(value)))
    return float(round(value)) if whole else value


@dataclass
class SongEntry:
    """One part of a song: which pattern each track plays, how many times,
    and which tracks are silent. A track not named plays the pattern it
    shows, muted or not as it is."""
    patterns: dict = field(default_factory=dict)  # track name -> pattern index
    repeats: int = 1
    mutes: dict = field(default_factory=dict)     # track name -> True: silent in this part

    def to_dict(self) -> dict:
        d = {"patterns": dict(self.patterns), "repeats": self.repeats}
        if self.mutes:
            d["mutes"] = dict(self.mutes)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "SongEntry":
        return cls({str(k): int(v) for k, v in d.get("patterns", {}).items()}, max(1, int(d.get("repeats", 1))),
                   {str(k): bool(v) for k, v in d.get("mutes", {}).items()})


@dataclass
class Scene:
    """A stored arrangement: the pattern each track plays and whether it is
    muted. Recalling one while playing lands each track on its next bar."""
    patterns: dict = field(default_factory=dict)  # track name -> pattern index
    mutes: dict = field(default_factory=dict)     # track name -> muted

    def to_dict(self) -> dict:
        return {"patterns": dict(self.patterns), "mutes": dict(self.mutes)}

    @classmethod
    def from_dict(cls, d: dict) -> "Scene":
        return cls({str(k): max(0, min(MAX_PATTERNS - 1, int(v))) for k, v in d.get("patterns", {}).items()},
                   {str(k): bool(v) for k, v in d.get("mutes", {}).items()})


class Track:
    """A row of steps for one engine slot (or every note engine, slot=None)."""

    def __init__(self, name: str, slot: str | None = None, length: int = 16, rate: float = 0.25,
                 note: int = 60, patterns: int = PATTERNS):
        self.name = name
        self.stand_in = None     # stand_in(step) -> (slot, note) that plays a step's sound ready made, or None
        self.live_mute = None    # by hand, over the song's own mutes: True, False, or None to leave them
        self.live_cue = None     # (beat, what live_mute becomes there)
        self.patterns = max(1, min(MAX_PATTERNS, int(patterns)))   # how many it has
        self.slot = slot
        self._patterns = [[Step() for _ in range(MAX_STEPS)] for _ in range(self.patterns)]
        self._lengths = [max(1, min(MAX_STEPS, int(length)))] * self.patterns
        self.pattern = 0          # the pattern shown and edited (and played, outside song mode)
        self.cued = None          # a pattern to switch to when the playing one comes round
        self.cued_mute = None     # and a mute to take on then (from a scene)
        self.rate = rate          # beats per step
        self.groove = None        # step lengths relative to each other (GROOVES), cycling; None: even
        self.direction = "FORWARD"  # DIRECTIONS: the order its steps play in
        self.chain = []           # pattern indices played in turn outside song mode (a tracker's chain)
        self.humanize = 0.0       # 0..1: every step a little early or late, louder or softer (as "loose")
        self._link = 0            # where in the chain it is
        self.note = int(note)     # what a newly switched-on step plays
        self.mute = False
        self.follow = True        # moved by the sequencer's transposer (off for drums)
        self.midi_channel = None  # 1..16: also send this track's notes to MIDI out
        self.ccs: dict = {}       # controller number -> 0..1: sent to MIDI out (see set_cc), put back after a CC lock
        self.cc_slots = [74, 71, 73, 72, 1, 7, 10, 91]   # the controllers a MIDI track's page shows
        self.program = None       # 0..127: a program change sent on play
        self.local = True         # play the engine too (off: a track only for MIDI out)
        self.history = None       # a core History: step edits are recorded into it
        self._next = 0            # the next step number (counting from play) to schedule
        self._skip = set()        # step numbers already played by hand while recording
        self._taken = set()       # step numbers recorded into since play: another note there joins the chord
        self._origin = 0          # the step number the playing pattern started at
        self._rounds = 0          # times the playing pattern has come back to its first step

    @property
    def rate(self) -> float:
        """Beats per step. Changed while it plays, the track carries on from the
        same beat and the same step."""
        return self._rate

    @rate.setter
    def rate(self, value) -> None:
        value, was = float(value), getattr(self, "_rate", None)
        self._rate = value
        n = getattr(self, "_next", 0)
        if was and was != value and n:
            along = n - self._origin
            self._next = math.ceil(n * was / value - 1e-9)
            self._origin = self._next - along
            self._skip.clear()
            self._taken.clear()

    # -- patterns ------------------------------------------------------------------
    @property
    def link(self) -> int:
        """Where in its chain the track is playing."""
        return self._link

    @property
    def steps(self) -> list:
        """The steps of the pattern being shown and edited."""
        return self._patterns[self.pattern]

    @steps.setter
    def steps(self, value) -> None:
        self._patterns[self.pattern] = list(value)

    @property
    def length(self) -> int:
        return self._lengths[self.pattern]

    @length.setter
    def length(self, value) -> None:
        self._lengths[self.pattern] = max(1, min(MAX_STEPS, int(value)))

    def pattern_steps(self, p: int) -> list:
        return self._patterns[p]

    def pattern_length(self, p: int) -> int:
        return self._lengths[p]

    def pattern_used(self, p: int) -> bool:
        return any(not st.empty for st in self._patterns[p])

    def select(self, p: int) -> None:
        """Show, edit and (outside song mode) play pattern `p` from now."""
        self.pattern = max(0, min(self.patterns - 1, int(p)))
        self.cued = None
        self.cued_mute = None

    def cue(self, p: int) -> None:
        """Switch to pattern `p` when the playing one next comes round to its
        first step, so a change lands on the bar."""
        self.cued = max(0, min(self.patterns - 1, int(p)))

    def copy_pattern(self, src: int, dst: int) -> None:
        def change():
            self._patterns[dst] = copy.deepcopy(self._patterns[src])
            self._lengths[dst] = self._lengths[src]
        before = (copy.deepcopy(self._patterns[dst]), self._lengths[dst])
        change()
        after = (copy.deepcopy(self._patterns[dst]), self._lengths[dst])
        if self.history is not None:
            def put(state):
                self._patterns[dst] = copy.deepcopy(state[0])
                self._lengths[dst] = state[1]
            self.history.record(f"{self.name} copy {PATTERN_NAMES[src]} to {PATTERN_NAMES[dst]}",
                                lambda: put(before), lambda: put(after))

    # Every edit goes through _edit, which records it for undo. Changing
    # step objects directly works too, but cannot be undone. An edit belongs
    # to the pattern it was made in, whichever is shown when it is undone.
    def _edit(self, label: str, indexes, change, merge=None, pattern: int | None = None):
        steps = self._patterns[self.pattern if pattern is None else pattern]
        before = {i: copy.deepcopy(steps[i]) for i in indexes}
        result = change()
        after = {i: copy.deepcopy(steps[i]) for i in indexes}
        h = self.history
        if h is not None and before != after:
            def put(states):
                for i, s in states.items():
                    steps[i] = copy.deepcopy(s)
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

    def edit(self, index: int, merge: bool = True, pattern: int | None = None, **fields) -> Step:
        """Change some of a step's fields (on, notes, velocity, gate, chance,
        locks, offset, comps), in the shown pattern or `pattern`. Quick runs
        of edits to one step are one undo."""
        steps = self._patterns[self.pattern if pattern is None else pattern]

        def change():
            step = steps[index]
            for name, value in fields.items():
                if not hasattr(step, name):
                    raise AttributeError(f"a step has no '{name}'")
                setattr(step, name, list(value) if name == "notes" else dict(value) if name in ("locks", "comps")
                        else value)
            return step
        return self._edit(f"{self.name} step {index + 1}", [index], change,
                          merge=("step", self.name, index) if merge else None, pattern=pattern)

    def set_component(self, index: int, name: str, value: float | None = None, pattern: int | None = None,
                      merge: bool = True) -> Step:
        """Put a component on a step, at `value` or its default (see
        COMPONENTS); setting one already there changes its value."""
        if name not in COMPONENTS:
            raise KeyError(f"no step component '{name}' (there are: {', '.join(COMPONENTS)})")
        p = self.pattern if pattern is None else pattern
        v = COMPONENTS[name][2] if value is None else value
        comps = {**self._patterns[p][index].comps, name: clamp_component(name, v)}
        return self.edit(index, merge=merge, pattern=p, comps=comps)

    def remove_component(self, index: int, name: str, pattern: int | None = None) -> Step:
        p = self.pattern if pattern is None else pattern
        comps = {k: v for k, v in self._patterns[p][index].comps.items() if k != name}
        return self.edit(index, merge=False, pattern=p, comps=comps)

    def toggle(self, index: int) -> Step:
        def change():
            step = self.steps[index]
            step.on = not step.on
            if step.on and not step.notes:
                step.notes = [self.note]
            return step
        return self._edit(f"{self.name} step {index + 1}", [index], change)

    # -- whole-pattern moves (each one undo step; the shown pattern) ----------------------
    def shift(self, by: int) -> None:
        """Every step `by` places later (earlier when negative), wrapping round."""
        n = self.length
        idx = list(range(n))

        def change():
            old = [copy.deepcopy(self.steps[i]) for i in idx]
            for i in idx:
                self.steps[(i + by) % n] = old[i]
        self._edit(f"shift {self.name}", idx, change)

    def reverse(self) -> None:
        """The pattern back to front."""
        n = self.length
        idx = list(range(n))

        def change():
            old = [copy.deepcopy(self.steps[i]) for i in idx]
            for i in idx:
                self.steps[i] = old[n - 1 - i]
        self._edit(f"reverse {self.name}", idx, change)

    def double(self) -> None:
        """Twice as long, the second half a copy of the first (up to 64 steps)."""
        import contextlib
        n = self.length
        if 2 * n > MAX_STEPS:
            raise ValueError(f"{self.name} is already {n} steps: doubling passes {MAX_STEPS}")
        p = self.pattern
        h = self.history

        def set_len(v):
            self._lengths[p] = v

        with h.group(f"double {self.name}") if h is not None else contextlib.nullcontext():
            def change():
                for i in range(n):
                    self.steps[n + i] = copy.deepcopy(self.steps[i])
            self._edit(f"double {self.name}", list(range(2 * n)), change)
            set_len(2 * n)
            if h is not None:
                h.record(f"double {self.name}", lambda: set_len(n), lambda: set_len(2 * n))

    def paste(self, at: int, steps) -> None:
        """Copies of `steps` written from step `at` on (as far as the pattern
        goes), one undo step."""
        idx = [at + k for k in range(len(steps)) if at + k < self.length]

        def change():
            for k, i in enumerate(idx):
                self.steps[i] = copy.deepcopy(steps[k])
        self._edit(f"paste {self.name}", idx, change)

    def transpose(self, semitones: int) -> None:
        """Every note of the pattern moved by `semitones`."""
        idx = [i for i in range(self.length) if self.steps[i].notes]

        def change():
            for i in idx:
                st = self.steps[i]
                st.notes = [max(0, min(127, n + int(semitones))) for n in st.notes]
        self._edit(f"transpose {self.name}", idx, change)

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
        def steps_of(p):
            # (Step.empty, written out: a song has twenty thousand steps, and this is asked while it plays)
            return {str(i): s.to_dict() for i, s in enumerate(self._patterns[p]) if s.on or s.notes or s.locks or s.comps or s.preset}
        steps = [steps_of(p) for p in range(self.patterns)]
        d = {"name": self.name, "slot": self.slot, "length": self._lengths[0], "rate": self.rate,
             "note": self.note, "mute": self.mute, "steps": steps[0], "pattern": self.pattern,
             "patterns": {str(p): {"length": self._lengths[p], "steps": steps[p]}
                          for p in range(1, self.patterns) if steps[p] or self._lengths[p] != 16}}
        if self.midi_channel:
            d["midi_channel"] = self.midi_channel
        if self.ccs:
            d["ccs"] = {str(k): round(v, 4) for k, v in self.ccs.items()}
        if self.cc_slots != [74, 71, 73, 72, 1, 7, 10, 91]:
            d["cc_slots"] = list(self.cc_slots)
        if self.program is not None:
            d["program"] = self.program
        if self.groove:
            d["groove"] = list(self.groove)
        if self.direction != "FORWARD":
            d["direction"] = self.direction
        if self.chain:
            d["chain"] = list(self.chain)
        if self.humanize:
            d["humanize"] = round(self.humanize, 3)
        if not self.local:
            d["local"] = False
        if not self.follow:
            d["follow"] = False
        return d

    def load_dict(self, d: dict) -> None:
        """Pattern A is "length" and "steps" (as before patterns existed)."""
        self.rate = float(d.get("rate", self.rate))
        self.note = int(d.get("note", self.note))
        self.mute = bool(d.get("mute", False))
        ch = d.get("midi_channel")
        self.midi_channel = int(ch) if ch and 1 <= int(ch) <= 16 else None
        self.local = bool(d.get("local", True))
        self.ccs = {int(k): max(0.0, min(1.0, float(v))) for k, v in d.get("ccs", {}).items() if 0 <= int(k) < 128}
        self.cc_slots = [max(0, min(127, int(v))) for v in d.get("cc_slots", [74, 71, 73, 72, 1, 7, 10, 91])][:8]
        self.direction = d.get("direction", "FORWARD") if d.get("direction") in DIRECTIONS else "FORWARD"
        self.chain = [max(0, min(self.patterns - 1, int(x))) for x in d.get("chain", [])][:CHAIN_MAX]
        self.humanize = max(0.0, min(1.0, float(d.get("humanize", 0.0))))
        g = d.get("groove")
        self.groove = [max(0.1, float(x)) for x in g] if g else None
        prog = d.get("program")
        self.program = max(0, min(127, int(prog))) if prog is not None else None
        self.follow = bool(d.get("follow", True))
        self._patterns = [[Step() for _ in range(MAX_STEPS)] for _ in range(self.patterns)]
        self._lengths = [16] * self.patterns
        stored = {"0": {"length": d.get("length", 16), "steps": d.get("steps", {})}, **d.get("patterns", {})}
        for p, pd in stored.items():
            if not 0 <= int(p) < self.patterns:
                continue
            self._lengths[int(p)] = max(1, min(MAX_STEPS, int(pd.get("length", 16))))
            for i, sd in pd.get("steps", {}).items():
                if 0 <= int(i) < MAX_STEPS:
                    self._patterns[int(p)][int(i)] = Step.from_dict(sd)
        self.pattern = max(0, min(self.patterns - 1, int(d.get("pattern", 0))))
        self.cued = self.cued_mute = None


class Sequencer:
    def __init__(self, engine, params=None, transport: Transport | None = None, lookahead: float = 0.12,
                 seed: int | None = None):
        self.engine = engine
        self.params = params
        self.transport = transport or Transport(engine)
        self.lookahead = int(lookahead * engine.sample_rate)
        self.tracks: list[Track] = []
        self.swing = 50.0             # percent: 50 straight, 75 a heavy shuffle
        self.filling = False          # while held (a FILL button): fill steps play every time round,
                                      # and steps marked "nofill" rest
        self.quantize = 1.0           # how hard recorded notes snap to the steps, 0..1
        self.song: list[SongEntry] = []
        self.song_mode = False        # play the song (entries in turn) rather than each track's pattern
        self._jumps: list = []        # (beat, offset, part): from that beat on, the song is offset beats along
        self._lengths_now = None      # each part's beats, inside steady()
        self._measured = None     # what the parts' lengths came from last time, and what they were (_song_lengths)
        self._start_part = 0          # the part play() starts from in song mode
        self.scenes: list = [None] * SCENES   # Scene or None
        self.scene = None             # the scene last recalled (None after an edit by hand)
        self.transposer = Transposer()  # moves the following tracks' notes in key: see transpose.py
        # fn(slot key, preset name) -> {param id: value} or None: how a step's preset is found (Music sets it)
        self.preset_values = None
        self.midi_out = None          # fn(kind, channel 1-16, note, velocity 0-1, frame): see Music
        self.player = None            # a players.Player turning held keys into notes, or None
        self.click_slot = None        # the metronome's slot index while it is on (a "click" module)
        self.click_until = None       # a beat the click stops at (a count-in with the metronome off)
        self.click_level = 0.6
        self._click_beat = 0
        self.dropped = 0              # events the engine's queue refused
        self.late = 0                 # steps scheduled after their frame was rendered (a stalled scheduler)
        self._horizon = 0
        self._lock = threading.RLock()
        self._rng = random.Random(seed)
        self._ends: dict = {}         # (where, note) -> [its start, its end]: long notes whose end isn't sent yet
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
        """When step number n (counting from play) starts, in beats. A
        track's groove sets its steps' lengths (it replaces swing there);
        otherwise swing delays every second step."""
        g = track.groove
        if g:
            scale = len(g) / sum(g)
            rounds, k = divmod(n, len(g))
            return (rounds * len(g) + scale * sum(g[:k])) * track.rate
        beat = n * track.rate
        if n % 2 == 1:
            beat += (self.swing / 50.0 - 1.0) * track.rate
        return beat

    def current_step(self, track: Track) -> int | None:
        """The step being heard on a track in the pattern it shows, or None
        when stopped or when another of its patterns is playing."""
        if not self.transport.playing:
            return None
        n = int(self.transport.position() // track.rate)
        p, index = self.locate(track, n)
        return index if p == track.pattern else None

    # -- song -----------------------------------------------------------------------
    def entry_beats(self, entry: SongEntry) -> float:
        """How long a song entry lasts: its longest pattern, times its repeats."""
        longest = max((t.pattern_length(entry.patterns.get(t.name, t.pattern)) * t.rate for t in self.tracks),
                      default=4.0)
        return longest * entry.repeats

    def _song_lengths(self) -> list:
        """entry_beats of every part. It's asked for many times a second, so it's only worked out again when something
        it comes from has changed. (That's looked at each time: patterns and parts are plain lists and dicts, that
        anyone may write to.)"""
        tracks, song = self.tracks, self.song
        lengths = [t._lengths for t in tracks]
        rest = [(t.name, t._rate, t.pattern) for t in tracks]
        parts = [e.patterns for e in song]
        times = [e.repeats for e in song]
        had = self._measured
        if had is None or had[0] != lengths or had[1] != rest or had[2] != parts or had[3] != times:
            had = self._measured = ([list(x) for x in lengths], rest, [dict(x) for x in parts], times, [self.entry_beats(e) for e in song])
        return had[4]

    def song_beats(self) -> float:
        return sum(self._song_lengths())

    def add_entry(self, repeats: int = 1, patterns: dict | None = None) -> SongEntry:
        """Add a part to the end of the song: the patterns every track shows
        now (or `patterns`), `repeats` times."""
        entry = SongEntry(dict(patterns) if patterns is not None else {t.name: t.pattern for t in self.tracks},
                          max(1, int(repeats)))
        self.song.append(entry)
        return entry

    @contextmanager
    def steady(self):
        """While many questions are asked of the song at once (where every
        track is, say), its parts are measured once instead of for each.
        Holds the sequencer's lock: keep it short, and edit nothing inside."""
        with self._lock:
            was = self._lengths_now
            if was is None and self.song_mode and self.song:
                self._lengths_now = self._song_lengths()
            try:
                yield self
            finally:
                self._lengths_now = was

    def entry_at(self, beat: float):
        """(index, entry, beat within it) of the song at `beat` (beats since
        play, jumps included); the song loops."""
        lengths = self._lengths_now or self._song_lengths()
        total = sum(lengths)
        if not self.song or total <= 0:
            return None
        for at, offset, _part in reversed(self._jumps):
            if beat >= at - 1e-9:
                beat += offset
                break
        beat %= total
        start = 0.0
        for i, (e, length) in enumerate(zip(self.song, lengths)):
            if beat < start + length - 1e-9:
                return i, e, beat - start
            start += length
        return len(self.song) - 1, self.song[-1], 0.0

    # -- scenes -----------------------------------------------------------------------
    def capture_scene(self) -> Scene:
        return Scene({t.name: t.pattern if t.cued is None else t.cued for t in self.tracks},
                     {t.name: t.mute if t.cued_mute is None else t.cued_mute for t in self.tracks})

    def store_scene(self, index: int) -> Scene:
        """Keep every track's pattern and mute as scene `index` (0-15)."""
        self.scenes[index] = self.capture_scene()
        self.scene = index
        return self.scenes[index]

    def recall_scene(self, index: int) -> bool:
        """Put every track on its pattern and mute from scene `index`: at
        once when stopped, each on its next bar while playing. A track the
        scene doesn't name is left alone. False if the scene is empty."""
        sc = self.scenes[index]
        if sc is None:
            return False
        with self._lock:
            for t in self.tracks:
                if t.name not in sc.patterns and t.name not in sc.mutes:
                    continue
                p = sc.patterns.get(t.name, t.pattern)
                mute = sc.mutes.get(t.name, t.mute)
                if self.transport.playing and not self.song_mode:
                    t.cue(p)
                    t.cued_mute = mute
                else:
                    t.select(p)
                    t.mute = mute
            self.scene = index
        return True

    def add_scene_to_song(self, index: int, repeats: int = 1) -> SongEntry | None:
        """A song part from a scene: its patterns and its mutes."""
        sc = self.scenes[index]
        if sc is None:
            return None
        entry = SongEntry(dict(sc.patterns), max(1, int(repeats)), {k: v for k, v in sc.mutes.items() if v})
        self.song.append(entry)
        return entry

    def locate(self, track: Track, n: int):
        """(pattern, step index) that step number `n` of a track plays."""
        if self.song_mode and self.song:
            found = self.entry_at(n * track.rate)
            if found:
                _i, entry, local = found
                p = entry.patterns.get(track.name, track.pattern)
                return p, self._walk(track, int(round(local / track.rate)), track.pattern_length(p), n)
        return track.pattern, self._walk(track, n - track._origin, track.length, n)

    @staticmethod
    def _walk(track: Track, k: int, length: int, n: int) -> int:
        """The step index the k-th step since the pattern began plays, in the
        track's direction (RANDOM: the same step for the same n every time
        it is asked, so the screen and the sound agree)."""
        d = track.direction
        if length <= 1 or d == "FORWARD":
            return k % max(1, length)
        if d == "REVERSE":
            return length - 1 - k % length
        if d == "PINGPONG":
            k %= 2 * length - 2
            return k if k < length else 2 * length - 2 - k
        import zlib
        return zlib.crc32(f"{track.name}:{n}".encode()) % length

    def part_start(self, index: int) -> float:
        """The beat song part `index` starts on, from the top of the song."""
        return sum(self.entry_beats(e) for e in self.song[:max(0, index)])

    def jump_to_part(self, index: int, at: str = "bar") -> float | None:
        """Carry on from the start of song part `index`: on the next bar
        ("bar") or when the part playing ends ("part"). Stopped, it is where
        the next play starts. Returns the beat (since play) of the jump."""
        if not self.song:
            return None
        index = max(0, min(int(index), len(self.song) - 1))
        with self._lock:
            if not self.transport.playing:
                self._start_part = index
                return 0.0
            # notes already scheduled ahead can't be taken back: after the last of them
            ahead = max((max(self.step_beat(t, t._next), t._next * t.rate) for t in self.tracks),
                        default=self.transport.position())
            ahead = max(ahead, self.transport.position())
            if at == "part":
                found = self.entry_at(ahead - 1e-6)
                if found:
                    i, entry, local = found
                    when = round(ahead - 1e-6 - local + self.entry_beats(entry), 6)
                else:
                    when = ahead
            else:
                when = math.ceil(ahead / 4.0 - 1e-9) * 4.0
            now = self.transport.position()
            gone = [j for j in self._jumps if j[0] <= now][:-1]          # only the last one passed still counts
            self._jumps = [j for j in self._jumps if j[0] < when and j not in gone] + [(when, self.part_start(index) - when, index)]
            return when

    @property
    def pending_jump(self) -> int | None:
        """The song part a jump is waiting to go to (None if none is)."""
        if not self.transport.playing:
            return self._start_part if self._start_part else None
        now = self.transport.position()
        ahead = [j for j in self._jumps if j[0] > now + 1e-9]
        return ahead[-1][2] if ahead else None

    @property
    def playing_entry(self) -> int | None:
        """The song entry being heard, in song mode."""
        if not (self.transport.playing and self.song_mode and self.song):
            return None
        found = self.entry_at(self.transport.position())
        return found[0] if found else None

    # -- control -----------------------------------------------------------------
    @property
    def playing(self) -> bool:
        return self.transport.playing

    def play(self, seed: int | None = None, count_in: float = 0.0) -> None:
        """Start from the first step. A `seed` makes step chance repeat
        exactly (bounces use it so every pass plays the same notes).
        `count_in` beats of the metronome come first (the first step after them)."""
        with self._lock:
            if seed is not None:
                self._rng.seed(seed)
            lead = max(0.0, float(count_in))
            start = self.transport.start(beat=-lead) if lead else self.transport.start()
            if lead:
                start = self.transport.frame_at(0.0)
            self._horizon = start
            self._jumps = [(0.0, self.part_start(self._start_part), self._start_part)] if self._start_part and self.song else []
            self._start_part = 0
            for t in self.tracks:
                t._next = 0
                t._origin = 0
                t._rounds = 0
                t._skip.clear()
                t._taken.clear()
                t._link = 0
                if t.chain and not self.song_mode:
                    t.pattern = t.chain[0]
            if self.player is not None:
                self.player.stop(self)
                self.player.start(self, start, 0.0)
            self._click_beat = -int(lead)
            if self.midi_out:   # external gear: its program and controllers, before the first note
                for t in self.tracks:
                    if t.midi_channel:
                        if t.program is not None:
                            self.midi_out("program", t.midi_channel, t.program, 0.0, start)
                        for cc, v in sorted(t.ccs.items()):
                            self.midi_out("cc", t.midi_channel, cc, v, start)

    def stop(self) -> None:
        """Stop, forget what was scheduled, silence the sequenced notes and
        put locked controls back."""
        with self._lock:
            self.transport.stop()
            slots = {self._slot_index(t) for t in self.tracks}
            pl = self.player
            if pl is not None and pl.kind != "HOLD":
                slots.add(self.engine.slot(pl.slot).index if pl.slot else SLOT_ALL)
                pl.stop(self)
            self._ends.clear()
            for slot in ([SLOT_ALL] if SLOT_ALL in slots else sorted(slots)):
                self.engine.clear_events(slot)
            for slot in slots:
                self.engine.all_notes_off(slot=slot)
            if self.params is not None:
                for pid in self._held_locks:
                    p = self.params[pid]
                    self.engine.set_param(p.slot.index, p.spec.index, p.value)
            self._held_locks.clear()
            if self.midi_out:
                for ch in sorted({t.midi_channel for t in self.tracks if t.midi_channel}):
                    self.midi_out("stop", ch, 0, 0.0, 0)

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
        until = self.engine.frames + self.lookahead if until is None else until
        if self.player is not None:
            with self._lock:
                self.player.advance(self, until)
        if not self.transport.playing:
            return 0
        near: dict = {}      # tracks in step with each other are looked at once between them
        if not any(self._due(t, until, near) for t in self.tracks) and self.click_slot is None:
            self._horizon = max(self._horizon, until)
            with self._lock:
                self.end_notes(until)
            return 0
        with self.steady():
            count = 0
            if self.click_slot is not None:   # the metronome: every beat, the bar's first louder and higher
                while self.transport.frame_at(self._click_beat) < until:
                    if self.click_until is not None and self._click_beat >= self.click_until:
                        self.click_slot, self.click_until = None, None   # a count-in's click: over
                        break
                    at = self.transport.frame_at(self._click_beat)
                    accent = self._click_beat % 4 == 0
                    note = 84 if accent else 72
                    self._send(self.engine.note_on(note, self.click_level * (1.0 if accent else 0.7),
                                                   slot=self.click_slot, channel=15, when=at))
                    self._send(self.engine.note_off(note, slot=self.click_slot, channel=15, when=at + 64))
                    self._click_beat += 1
            for track in self.tracks:
                while self._due(track, until, near):
                    n = track._next
                    if track.cued is not None and not self.song_mode and (n - track._origin) % track.length == 0:
                        track.pattern, track.cued, track._origin = track.cued, None, n  # on the bar
                        track._rounds = -1 if n > 0 else 0                             # this is round 0
                        if track.cued_mute is not None:
                            track.mute, track.cued_mute = track.cued_mute, None
                    elif (track.chain and not self.song_mode and n > track._origin
                          and (n - track._origin) % track.length == 0):   # the next link of its chain
                        track._link = (track._link + 1) % len(track.chain)
                        track.pattern, track._origin, track._rounds = track.chain[track._link], n, -1
                    beat = self.step_beat(track, n)
                    frame = self.transport.frame_at(beat)
                    end = self.transport.frame_at(self.step_beat(track, n + 1))  # where the next begins
                    p, index = self.locate(track, n)
                    nudge = round(track.pattern_steps(p)[index].offset * (end - frame))
                    if min(frame, frame + nudge) >= until:  # an early step is scheduled in time for itself
                        break
                    self._emit(track, track._next, frame, max(1, end - frame), nudge)
                    track._next += 1
                    count += 1
            self.end_notes(until)
            self._horizon = max(self._horizon, until)
            return count

    # A note that lasts into later steps may meet itself: a whole pattern's note, when the pattern comes round.
    # The engine can't be told to forget an end it's been sent, so a long note's is kept here until it's due,
    # and comes sooner, just before, when the same note starts again. (Otherwise the old one's end, there or
    # a few frames on, would silence the new.)
    def _note(self, where: tuple, note: int, velocity: float, start: int, end: int, soon: int) -> None:
        """Send a note. `soon`: the earliest its track's next step could start; an end before that is sent now."""
        held = self._ends.get((*where, note))
        if held is not None:
            if start >= held[0]:
                self._note_end(where, note, min(held[1], start))
                del self._ends[(*where, note)]
            elif end > held[0]:                   # (two tracks on one sound, the later note sent first)
                end = held[0]
        if where[0] == "midi":
            self.midi_out("on", where[1], note, velocity, start)
        else:
            self._send(self.engine.note_on(note, velocity, slot=where[1], when=start))
        if end > soon and (*where, note) not in self._ends:
            self._ends[(*where, note)] = [start, end]
        else:
            self._note_end(where, note, end)

    def _note_end(self, where: tuple, note: int, end: int) -> None:
        if where[0] == "midi":
            if self.midi_out:
                self.midi_out("off", where[1], note, 0.0, end)
        else:
            self._send(self.engine.note_off(note, slot=where[1], when=end))

    def end_notes(self, until: int | None = None) -> None:
        """Send the ends of long notes due before a frame (None: all of them, when nothing more will be scheduled)."""
        for key in [k for k, (_s, end) in self._ends.items() if until is None or end < until]:
            self._note_end(key[:2], key[2], self._ends.pop(key)[1])

    def _due(self, track: Track, until: int, near: dict) -> bool:
        """Whether a track's next step could start before frame `until`: a quick look, without finding which it is."""
        n = track._next
        key = (n, track.rate) if not track.groove else track
        got = near.get(key)
        if got is None or got[0] != n:
            frame, end = (self.transport.frame_at(self.step_beat(track, k)) for k in (n, n + 1))
            got = near[key] = (n, frame - math.ceil(MAX_OFFSET * max(0, end - frame)) - 1 < until)
        return got[1]

    def _slot_index(self, track: Track) -> int:
        return self.engine.slot(track.slot).index if track.slot else SLOT_ALL

    def _send(self, ok: bool) -> None:
        if not ok:
            self.dropped += 1

    def _emit(self, track: Track, n: int, frame: int, length: int, nudge: int = 0) -> None:
        if min(frame, frame + nudge) < self.engine.frames:
            self.late += 1
        p, index = self.locate(track, n)
        step = track.pattern_steps(p)[index]
        k = n - track._origin
        around = 2 * track.length - 2 if track.direction == "PINGPONG" and track.length > 1 else track.length
        if n > 0 and k >= 0 and k % around == 0:   # back where its direction starts, whichever step that is
            track._rounds += 1
        locks = step.locks
        if step.preset and self.preset_values is not None and track.slot:   # the step's own sound, then its locks
            found = self.preset_values(track.slot, step.preset)
            if found and self.params is not None:   # only what differs from the knobs: fewer events
                locks = {**{k: v for k, v in found.items() if k in self.params and self.params[k].value != v},
                         **step.locks}
        if self.midi_out and track.midi_channel:   # CC locks: "cc:74" -> 0..1, for external gear
            for pid, value in locks.items():
                if pid.startswith("cc:"):
                    cc = int(pid[3:])
                    self.midi_out("cc", track.midi_channel, cc, value, frame)
                    if cc in track.ccs:
                        self.midi_out("cc", track.midi_channel, cc, track.ccs[cc], frame + length)
        if self.params is not None:
            for pid, value in locks.items():
                if pid not in self.params:
                    continue
                p = self.params[pid]
                self._send(self.engine.set_param_at(p.slot.index, p.spec.index, value, frame))
                # put the control back when the step ends; a lock on the next
                # step lands just after this, at the same frame, and wins
                self._send(self.engine.set_param_at(p.slot.index, p.spec.index, p.value, frame + length))
                self._held_locks[pid] = frame + length
        c = step.comps
        if step.on and "jump" in c and not self.song_mode:   # carry on from another step next
            track._origin = n + 1 - (int(c["jump"]) - 1) % track.length
        muted = track.mute
        if self.song_mode and self.song:
            found = self.entry_at(n * track.rate)
            if found and track.name in found[1].mutes:
                muted = found[1].mutes[track.name]
        if track.live_cue is not None and self.step_beat(track, n) >= track.live_cue[0] - 1e-6:
            track.live_mute, track.live_cue = track.live_cue[1], None
        if track.live_mute is not None:
            muted = track.live_mute
        if not step.on or muted or n in track._skip:
            return
        if c:
            times_round = self.times_round(track, n)
            if "every" in c and times_round % int(c["every"]) != 0:
                return
            if "nofill" in c and self.filling:
                return
            if "fill" in c and not self.filling and times_round % int(c["fill"]) != int(c["fill"]) - 1:
                return
        if step.chance < 1.0 and self._rng.random() >= step.chance:
            return
        slot = self._slot_index(track)
        at = frame + nudge  # the notes move with the step's offset; its locks stay on the grid
        notes, velocity = list(step.notes), step.velocity
        tr = self.transposer
        if track.follow and tr.active:
            k = tr.steps_at(self.step_beat(track, n))
            notes = [tr.move(n_, k) for n_ in notes]
        if c:
            rng = self._rng
            if "octave" in c:
                notes = [n_ + 12 * int(c["octave"]) for n_ in notes]
            if "wander" in c:
                w = int(c["wander"])
                notes = [n_ + rng.randint(-w, w) for n_ in notes]
            if "pick" in c and notes:
                notes = [rng.choice(notes)]
            if "loose" in c:
                at += int((rng.random() * 2 - 1) * 0.25 * c["loose"] * length)
                velocity *= 1.0 + (rng.random() - 0.5) * 0.5 * c["loose"]
        if track.humanize > 0 and "loose" not in c:   # the track's own looseness, on every step
            at += int((self._rng.random() * 2 - 1) * 0.25 * track.humanize * length)
            velocity *= 1.0 + (self._rng.random() - 0.5) * 0.5 * track.humanize
        notes = [max(0, min(127, n_)) for n_ in notes]
        velocity = max(0.05, min(1.0, velocity))
        ready = track.stand_in(step) if track.stand_in is not None else None
        if ready is not None:     # its sound, made beforehand: repeats, slides and all are in it
            self._send(self.engine.note_on(ready[1], 1.0, slot=self.engine.slot(ready[0]).index, when=at))
            self._send(self.engine.note_off(ready[1], slot=self.engine.slot(ready[0]).index, when=at + length))
            return
        repeats = int(c.get("repeat", 1))
        each = max(1, length // repeats)
        hold = max(1, int((each if repeats > 1 else length) * min(step.gate, 0.95 if repeats > 1 else step.gate)))
        order = sorted(notes, reverse=c.get("strum", 0) < 0)
        spread = abs(c.get("strum", 0.0)) * (each if repeats > 1 else length)
        if "bend" in c and track.local:   # slide in: from the bend down (or up) to the note over the step
            span = min(length, hold)
            for k in range(9):
                self._send(self.engine.bend(c["bend"] * (1 - k / 8), slot=slot, when=at + span * k // 8))
            self._send(self.engine.bend(0.0, slot=slot, when=at + span + 1))
        played = []   # (note, start, off): for the pitch components after
        if "arp" in c and notes:   # one note at a time, cycling through the chord
            cyc = sorted(notes) if len(notes) > 1 else [notes[0], min(127, notes[0] + 12)]
            count = int(c["arp"])
            span = max(1, int(length * max(0.25, step.gate)))   # the arp fills the notes' length
            each = max(1, span // count)
            for k in range(count):
                played.append((cyc[k % len(cyc)], at + k * each, at + k * each + max(1, each - 1), velocity))
        else:
            for r in range(repeats):
                v = velocity * (1.0 - c.get("fade", 0.0)) ** r
                for j, note in enumerate(order):
                    start = at + r * each + (int(spread * j / (len(order) - 1)) if len(order) > 1 else 0)
                    played.append((note, start, start + hold, v))
        for note, start, off, v in played:
            soon = frame + int((1 - MAX_OFFSET) * length)
            if track.local:
                self._note(("slot", slot), note, v, start, off, soon)
            if track.midi_channel and self.midi_out:
                self._note(("midi", track.midi_channel), note, v, start, off, soon)
        if track.local and ("vibrato" in c or "sweep" in c):
            self._pitch_moves(c, played, slot)

    def _pitch_moves(self, c: dict, played: list, slot: int) -> None:
        """VIBRATO and SWEEP: each note's own pitch moved (PK_EV_NOTE_BEND),
        about every 20 ms while it sounds, at most 24 moves a note."""
        sr = self.engine.sample_rate
        depth, sweep = c.get("vibrato", 0.0), c.get("sweep", 0.0)
        for note, start, off, _v in played:
            span = max(1, off - start)
            moves = max(2, min(24, span * 50 // sr))
            for k in range(moves + 1):
                when = start + span * k // moves
                x = k / moves
                semis = sweep * x + depth * math.sin(2 * math.pi * 6.0 * (when - start) / sr)
                self._send(self.engine.note_bend(note, semis, slot=slot, when=when))

    def times_round(self, track: Track, n: int) -> int:
        """How many times the pattern had come round before step number `n`
        (0 the first time): what EVERY and FILL count."""
        if self.song_mode and self.song:
            found = self.entry_at(n * track.rate)
            if found:
                _i, entry, local = found
                p = entry.patterns.get(track.name, track.pattern)
                return int(local // (track.pattern_length(p) * track.rate))
        return track._rounds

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
            p, index = self.locate(track, n)  # into the pattern playing there
            step = track.pattern_steps(p)[index]
            if n in track._taken and step.on:      # same pass, same step: a chord
                if note not in step.notes:
                    track.edit(index, pattern=p, notes=step.notes + [note])
            else:
                track.edit(index, merge=False, pattern=p, on=True, notes=[note], velocity=velocity, offset=offset)
            track._taken.add(n)
            if n >= track._next:                   # not scheduled yet: it was just played by hand
                track._skip.add(n)
            return index

    def record_lock(self, track: Track, pid: str, value: float) -> int | None:
        """Write a control move into the step being heard."""
        if not self.transport.playing:
            return None
        with self._lock:
            p, index = self.locate(track, int(self.transport.position() // track.rate))
            track.edit(index, pattern=p, locks={**track.pattern_steps(p)[index].locks, pid: float(value)})
            return index

    # -- projects -------------------------------------------------------------------
    def snapshot(self, seed: int | None = None, engine=None) -> "Sequencer":
        """A stopped copy with its own transport, on the same engine (or
        `engine`): what a bounce plays, so editing steps meanwhile changes
        nothing in the file."""
        from .clock import Transport
        engine = engine or self.engine
        copy = Sequencer(engine, self.params, Transport(engine, self.transport.bpm),
                         self.lookahead / self.engine.sample_rate, seed)
        with self._lock:
            copy.swing = self.swing
            copy.quantize = self.quantize
            copy.song = [SongEntry(dict(e.patterns), e.repeats, dict(e.mutes)) for e in self.song]
            copy.song_mode = self.song_mode
            copy.transposer.load_dict(self.transposer.to_dict())
            copy.preset_values = self.preset_values
            for t in self.tracks:
                copy.add_track(t.name, t.slot, patterns=t.patterns).load_dict(t.to_dict())
            pl = self.player
            if pl is not None and pl.kind in ("SKETCH",):   # the players that need no hands
                from .players import make
                copy.player = make(pl.kind, slot=pl.slot)
                copy.player.load_dict(pl.to_dict())
        return copy

    def to_dict(self) -> dict:
        return {"bpm": self.transport.bpm, "swing": self.swing, "quantize": self.quantize,
                "song": [e.to_dict() for e in self.song], "song_mode": self.song_mode,
                "scenes": {str(i): sc.to_dict() for i, sc in enumerate(self.scenes) if sc is not None},
                "transpose": self.transposer.to_dict(),
                "tracks": [t.to_dict() for t in self.tracks],
                **({"player": self.player.to_dict()} if self.player is not None else {})}

    def load_dict(self, d: dict) -> list[str]:
        """Apply a saved sequence. Tracks this app does not have are
        returned rather than treated as errors."""
        self.set_bpm(float(d.get("bpm", self.transport.bpm)))
        self.swing = min(75.0, max(50.0, float(d.get("swing", 50.0))))
        self.quantize = min(1.0, max(0.0, float(d.get("quantize", 1.0))))
        self.song = [SongEntry.from_dict(e) for e in d.get("song", [])]
        self.song_mode = bool(d.get("song_mode", False)) and bool(self.song)
        self.scenes = [None] * SCENES
        for i, sd in d.get("scenes", {}).items():
            if 0 <= int(i) < SCENES:
                self.scenes[int(i)] = Scene.from_dict(sd)
        self.scene = None
        self.transposer = Transposer()
        self.transposer.load_dict(d.get("transpose", {}))
        unknown = []
        have = {s.key for s in getattr(self.engine, "slots", ())}
        for td in d.get("tracks", []):
            try:
                track = self.track(td.get("name"))
            except KeyError:
                unknown.append(str(td.get("name")))
                continue
            track.load_dict(td)
            if td.get("slot") in have:   # a track that can switch engines keeps the one it had
                track.slot = td["slot"]
        for track in self.tracks:    # a part can only play a pattern its track has
            for entry in self.song:
                if track.name in entry.patterns:
                    entry.patterns[track.name] = max(0, min(track.patterns - 1, entry.patterns[track.name]))
        return unknown
