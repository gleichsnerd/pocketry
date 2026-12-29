"""Players: sequencers that turn the keys you hold into music, rather than
playing steps written in advance. One can be active at a time
(`music.use_player(...)`); while it is, the keys go to it instead of
sounding directly.

    arp = Arpeggio("lead", type="UPDOWN", rate="1/16")
    music.use_player(arp)          # hold a chord: it is played a note at a time

    Arpeggio   a held chord a note at a time: TYPE, NOTE VALUE, NOTE LENGTH,
               a TRIGGER PATTERN that rests (PAUSE) or skips (SKIP), HOLD, SWING
    Endless    a recorded run of notes, looped and moved to the key you hold:
               DIRECTION, ROTATE, TRIGGER PATTERN, MANUAL (a step per key)
    Finger     every key has its own short pattern, played while it is held:
               PATTERN LENGTH, PLAY MODE (MONO / POLY), HOLD, SWING
    Hold       keys below a BREAK POINT stay on until cleared (MONO: one at a
               time, POLY: a chord), moved by TRANSPOSE; keys above play as usual
    Sketch     notes drawn on a loop of bars, free or snapped (DIVIDER to the
               note value, GRID to a scale); a held key moves them
    Tombola    each key drops a ball into a turning polygon; a ball plays its
               note when it hits a wall: ROTATION SPEED, HEAVINESS, SHAPE,
               BOUNCINESS, MANUAL (turn it yourself)

Players run on the transport's beat while it plays, and on their own clock
from the first key otherwise, at the transport's tempo. Like the step
sequencer they schedule ahead at exact frames. All are original designs.
"""
from __future__ import annotations

import math
import random
import threading

from ..host.native import DIVISIONS, DIVISION_BEATS

PLAYERS = ("ARPEGGIO", "ENDLESS", "FINGER", "HOLD", "SKETCH", "TOMBOLA")
SCALES = {"MAJOR": (0, 2, 4, 5, 7, 9, 11), "MINOR": (0, 2, 3, 5, 7, 8, 10),
          "PENTATONIC": (0, 2, 4, 7, 9), "CHROMATIC": tuple(range(12))}


def beats_of(value) -> float:
    """A note value ("1/16", "1/8T" ...) or a number of beats."""
    if isinstance(value, str):
        return DIVISION_BEATS[DIVISIONS.index(value.upper())]
    return float(value)


class Player:
    """What every player shares: the held keys, a clock and scheduling."""

    kind = "PLAYER"
    fields: tuple = ()          # saved settings

    def __init__(self, slot: str | None = None, rate="1/16", gate: float = 0.5, swing: float = 50.0,
                 hold: bool = False):
        self.slot = slot
        self.rate = rate              # NOTE VALUE
        self.gate = gate              # NOTE LENGTH, a share of a step
        self.swing = swing            # percent, as the step sequencer's
        self.hold = hold              # HOLD: keys stay down after you let go, until a new set
        self.held: dict[int, float] = {}   # key -> velocity, in the order pressed
        self.dropped = 0
        self._down: set = set()       # keys physically down (the rest are held by HOLD)
        self._lock = threading.RLock()
        self._seq = None
        self._anchor = None           # frame of beat 0 when the transport is not running
        self._next = 0                # the next step to schedule
        self._sounding: dict = {}     # note -> frame its off is scheduled at
        self.last_played = None

    # -- keys ----------------------------------------------------------------
    def press(self, note: int, velocity: float = 0.8) -> None:
        with self._lock:
            if self.hold and not self._down:
                self.held.clear()     # a fresh hand replaces what HOLD kept
            self._down.add(note)
            self.held[note] = velocity
            self._pressed(note, velocity)

    def release(self, note: int) -> None:
        with self._lock:
            self._down.discard(note)
            if not self.hold:
                self.held.pop(note, None)
            self._released(note)

    def clear(self) -> None:
        with self._lock:
            self.held.clear()
            self._down.clear()

    def set(self, **fields) -> None:
        """Change settings safely while it plays: set(type="DOWN", gate=0.3)."""
        with self._lock:
            for name, value in fields.items():
                if name == "recording" and value and not getattr(self, "recording", True):
                    self.start_recording()
                at = self._next * self.step_beats() if name == "rate" else 0.0
                setattr(self, name, value)
                if name == "hold" and not value:       # only what's under a finger goes on
                    self.held = {n: v for n, v in self.held.items() if n in self._down}
                if name == "rate":     # carry on from the same beat, not the same count of other steps
                    self._next = max(0, math.ceil(at / self.step_beats() - 1e-9))

    def now_step(self, frame: int):
        """The step being heard at engine frame `frame`, or None while it is
        not running."""
        seq = self._seq
        if seq is None or (self._anchor is None and not seq.transport.playing):
            return None
        return int(math.floor(self.beat_at(frame) / self.step_beats()))

    def _pressed(self, note, velocity) -> None:
        pass

    def _released(self, note) -> None:
        pass

    # -- time ----------------------------------------------------------------
    def step_beats(self) -> float:
        return beats_of(self.rate)

    def step_beat(self, n: int) -> float:
        r = self.step_beats()
        return n * r + ((self.swing / 50.0 - 1.0) * r if n % 2 else 0.0)

    def frame_at(self, beat: float) -> int:
        t = self._seq.transport
        if t.playing:
            return t.frame_at(beat)
        return int(round(self._anchor + beat * t.frames_per_beat))

    def beat_at(self, frame: int) -> float:
        t = self._seq.transport
        if t.playing:
            return t.beat_at(frame)
        return (frame - self._anchor) / t.frames_per_beat

    def running(self) -> bool:
        """Whether there is anything to play (the clock runs only then when
        the transport is stopped)."""
        return bool(self.held)

    def start(self, seq, frame: int, beat: float = 0.0) -> None:
        """Begin at `beat` on `frame` (the sequencer calls this)."""
        self._seq = seq
        self._anchor = frame - beat * seq.transport.frames_per_beat
        r = self.step_beats()
        self._next = max(0, math.ceil(beat / r - 1e-9))

    # -- scheduling ------------------------------------------------------------
    def advance(self, seq, until: int) -> None:
        """Schedule everything due before frame `until`."""
        with self._lock:
            self._seq = seq
            if not seq.transport.playing and self._anchor is None:
                if not self.running():
                    return
                self.start(seq, seq.engine.frames + 256)   # free running from the first key
            if not seq.transport.playing and not self.running():
                self._anchor = None                          # let go: the next key starts afresh
                return
            self._schedule(until)

    def _schedule(self, until: int) -> None:
        while True:
            n = self._next
            frame = self.frame_at(self.step_beat(n))
            if frame >= until:
                return
            length = self.frame_at(self.step_beat(n + 1)) - frame
            for note, vel, gate in self.step(n):
                self.play(note, vel, frame, max(1, int(length * gate)))
            self._next += 1

    def step(self, n: int):
        """The notes of step n: (note, velocity, gate as a share of the step)."""
        return ()

    def play(self, note: int, velocity: float, frame: int, length: int) -> None:
        seq = self._seq
        note = int(note)
        if not 0 <= note <= 127:
            return
        slot = seq.engine.slot(self.slot).index if self.slot else -1
        where = {"slot": slot} if self.slot else {}
        ok = seq.engine.note_on(note, max(0.0, min(1.0, velocity)), when=frame, **where)
        ok = seq.engine.note_off(note, when=frame + length, **where) and ok
        if not ok:
            self.dropped += 1
        self._sounding[note] = frame + length
        self.last_played = (note, frame, frame + length)   # for views: what it played last, and when

    def stop(self, seq) -> None:
        """Silence it and start from the top next time."""
        with self._lock:
            self._anchor = None
            self._next = 0
            self._sounding.clear()

    # -- projects --------------------------------------------------------------
    def to_dict(self) -> dict:
        d = {"kind": self.kind, "slot": self.slot, "rate": self.rate, "gate": self.gate,
             "swing": self.swing, "hold": self.hold}
        d.update({f: _plain(getattr(self, f)) for f in self.fields})
        return d

    def load_dict(self, d: dict) -> None:
        for f in ("rate", "gate", "swing", "hold") + self.fields:
            if f in d:
                setattr(self, f, _restore(getattr(self, f), d[f]))


def _plain(v):
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def _restore(current, v):
    if isinstance(current, dict) and isinstance(v, dict):
        return {int(k) if str(k).lstrip("-").isdigit() else k: v2 for k, v2 in v.items()}
    if isinstance(current, tuple):
        return tuple(v)
    return v


# ---------------------------------------------------------------------------
class Arpeggio(Player):
    """A held chord played a note at a time.

    TYPE: UP, DOWN, UPDOWN (no repeat at the turns), RANDOM, ORDER (as
    pressed), CHORD (all together). OCTAVES repeats the run higher up.
    TRIGGER PATTERN: which steps play (8 by default, all on); an off step
    rests and moves on to the next note (PAUSE) or rests and keeps it (SKIP).
    TRIGGER MODE: FREE keeps to the beat; KEY starts the run from its first
    note whenever a fresh chord is pressed."""

    kind = "ARPEGGIO"
    fields = ("type", "octaves", "pattern", "skip", "trigger")
    TYPES = ("UP", "DOWN", "UPDOWN", "RANDOM", "ORDER", "CHORD")

    def __init__(self, slot=None, type="UP", rate="1/16", gate=0.5, octaves=1, pattern=None, skip=False,
                 trigger="FREE", hold=False, swing=50.0, seed=0):
        super().__init__(slot, rate, gate, swing, hold)
        self.type = type
        self.octaves = octaves
        self.pattern = list(pattern) if pattern else [True] * 8
        self.skip = skip
        self.trigger = trigger
        self._i = 0                  # position in the run
        self.pattern_origin = 0      # the step its pattern starts from (KEY trigger moves it)
        self._rng = random.Random(seed)

    def _pressed(self, note, velocity) -> None:
        if self.trigger == "KEY" and len(self._down) == 1:
            self._i = 0                          # a fresh chord: the run and its pattern start over
            self.pattern_origin = self._next

    def start(self, seq, frame, beat=0.0):
        super().start(seq, frame, beat)
        if self.trigger == "KEY" and not seq.transport.playing:
            self.pattern_origin = self._next     # the count began again after the key was pressed

    def run(self) -> list:
        notes = list(self.held)
        if self.type != "ORDER":
            notes.sort()
        notes = [n + 12 * o for o in range(max(1, self.octaves)) for n in notes]
        if self.type == "DOWN":
            notes.reverse()
        elif self.type == "UPDOWN" and len(notes) > 2:
            notes = notes + notes[-2:0:-1]
        return notes

    def step(self, n):
        if not self.held:
            return ()
        origin = self.pattern_origin
        on = self.pattern[(n - origin) % len(self.pattern)] if self.pattern else True
        notes = self.run()
        if not on:
            if not self.skip:
                self._i += 1
            return ()
        vel = max(self.held.values())
        if self.type == "CHORD":
            return [(x, vel, self.gate) for x in notes]
        if self.type == "RANDOM":
            pick = self._rng.choice(notes)
        else:
            pick = notes[self._i % len(notes)]
        self._i += 1
        return [(pick, self.held.get(pick, vel), self.gate)]

    def stop(self, seq):
        super().stop(seq)
        self._i = 0
        self.pattern_origin = 0


# ---------------------------------------------------------------------------
class Endless(Player):
    """A run of notes you record, looped for as long as a key is held and
    moved to that key. Record with `recording = True` and play notes (or
    `rest()`); the first note recorded is the run's home.

    DIRECTION: FORWARD, BACKWARD, PINGPONG, RANDOM. ROTATE starts the run
    that many steps in. TRIGGER PATTERN rests the steps that are off.
    MANUAL: no clock; each key press plays the next step."""

    kind = "ENDLESS"
    fields = ("notes", "direction", "rotate", "pattern", "manual")
    DIRECTIONS = ("FORWARD", "BACKWARD", "PINGPONG", "RANDOM")

    def __init__(self, slot=None, notes=None, rate="1/16", gate=0.6, direction="FORWARD", rotate=0, pattern=None,
                 manual=False, hold=False, swing=50.0, seed=0):
        super().__init__(slot, rate, gate, swing, hold)
        self.notes = list(notes) if notes else []   # semitones from home, None for a rest
        self.direction = direction
        self.rotate = rotate
        self.pattern = list(pattern) if pattern else []
        self.manual = manual
        self.recording = False
        self._home = None
        self._pos = 0
        self._rng = random.Random(seed)

    def rest(self) -> None:
        if self.recording:
            self.notes.append(None)

    def _pressed(self, note, velocity) -> None:
        if self.recording:
            if self._home is None:
                self._home = note
            self.notes.append(note - self._home)
            self.held.pop(note, None)       # recording, not playing
            self._down.discard(note)
            return
        if self.manual and self._seq is not None and self.notes:
            frame = self._seq.engine.frames + 64
            got = self._at(self._pos)
            self._pos += 1
            if got is not None:
                fpb = self._seq.transport.frames_per_beat
                self.play(note + got, velocity, frame, max(1, int(self.step_beats() * fpb * self.gate)))

    def start_recording(self) -> None:
        self.notes, self._home, self.recording = [], None, True

    def running(self):
        return bool(self.held) and bool(self.notes) and not self.manual and not self.recording

    def order(self, k: int) -> int:
        """Which recorded note the k-th step plays, by DIRECTION."""
        n = len(self.notes)
        k += self.rotate
        if self.direction == "BACKWARD":
            return (n - 1 - k) % n
        if self.direction == "PINGPONG" and n > 1:
            period = 2 * n - 2
            k %= period
            return k if k < n else period - k
        if self.direction == "RANDOM":
            return self._rng.randrange(n)
        return k % n

    def _at(self, k):
        return self.notes[self.order(k)] if self.notes else None

    def step(self, n):
        if not self.running():
            return ()
        if self.pattern and not self.pattern[n % len(self.pattern)]:
            return ()
        got = self._at(n)
        if got is None:
            return ()
        key = min(self.held)          # the lowest key held is where the run goes
        return [(key + got, self.held[key], self.gate)]


# ---------------------------------------------------------------------------
class Finger(Player):
    """Every key has a short pattern of its own, played on the beat while the
    key is held. A pattern is a list of PATTERN LENGTH steps, each a list of
    semitones from the key (or, with `drums`, of notes to play as they are).
    A key without one plays itself on every beat.

    PLAY MODE: MONO, only the key pressed last plays its pattern; POLY,
    every held key's pattern at once."""

    kind = "FINGER"
    fields = ("patterns", "length", "mode", "drums")

    def __init__(self, slot=None, rate="1/16", gate=0.5, length=16, mode="POLY", drums=False, hold=False,
                 swing=50.0):
        super().__init__(slot, rate, gate, swing, hold)
        self.patterns: dict[int, list] = {}
        self.length = length
        self.mode = mode
        self.drums = drums

    def set_pattern(self, key: int, steps) -> None:
        """Give a key its pattern: a list of steps, each a list of semitones
        (or drum notes), [] for a rest."""
        with self._lock:
            self.patterns[key] = [list(s) for s in steps]

    def erase(self, key: int) -> None:
        with self._lock:
            self.patterns.pop(key, None)

    def pattern_of(self, key: int) -> list:
        if key in self.patterns:
            return self.patterns[key]
        per = max(1, round(1.0 / self.step_beats()))   # once a beat
        return [[0] if (k % per == 0) else [] for k in range(self.length)]

    def step(self, n):
        keys = list(self.held)
        if self.mode == "MONO":
            keys = keys[-1:]
        out = []
        for key in keys:
            pat = self.pattern_of(key)
            if not pat:
                continue
            for x in pat[n % min(self.length, len(pat))]:
                out.append((x if self.drums else key + x, self.held[key], self.gate))
        return out


# ---------------------------------------------------------------------------
class Hold(Player):
    """Keys below BREAK POINT stay on after you let go, until `clear()`;
    keys from the break point up play as usual. MONO keeps one held note
    (a new one replaces it), POLY builds a chord (pressing a held note again
    lets it go). TRANSPOSE moves what is held. No clock: it acts at once."""

    kind = "HOLD"
    fields = ("breakpoint", "mode", "transpose")

    def __init__(self, slot=None, breakpoint=60, mode="POLY", transpose=0):
        super().__init__(slot)
        self.breakpoint = breakpoint
        self.mode = mode
        self.transpose = transpose
        self.on: set = set()             # held notes, as keys (before TRANSPOSE)
        self._engine = None

    def attach(self, engine) -> None:
        self._engine = engine

    def takes(self, note: int) -> bool:
        return note < self.breakpoint

    def _send(self, kind, note, velocity=0.8) -> None:
        e = self._engine
        if e is None:
            return
        if kind == "on":
            self.last_played = (note + self.transpose, e.frames, e.frames + 4800)
        where = {"slot": e.slot(self.slot).index} if self.slot else {}
        n = note + self.transpose
        if 0 <= n <= 127:
            (e.note_on(n, velocity, **where) if kind == "on" else e.note_off(n, **where))

    def press(self, note, velocity=0.8):
        with self._lock:
            if not self.takes(note):
                return
            if note in self.on:
                self.on.discard(note)
                self._send("off", note)
                return
            if self.mode == "MONO":
                for old in list(self.on):
                    self._send("off", old)
                self.on.clear()
            self.on.add(note)
            self._send("on", note, velocity)

    def release(self, note):
        pass                              # that is the point

    def set_transpose(self, semitones: int) -> None:
        with self._lock:
            for n in self.on:
                self._send("off", n)
            self.transpose = int(semitones)
            for n in sorted(self.on):
                self._send("on", n)

    def clear(self):
        with self._lock:
            for n in self.on:
                self._send("off", n)
            self.on.clear()

    def running(self):
        return False

    def stop(self, seq):
        pass                              # held notes outlast the transport


# ---------------------------------------------------------------------------
class Sketch(Player):
    """Notes drawn on a loop of BARS bars: draw(beat, note, length). With
    DIVIDER on, starts and lengths snap to the note value; with GRID on,
    pitches snap to SCALE (from C). It plays whenever the transport does,
    keys or not; a held key moves it, from C4 (60) as home."""

    kind = "SKETCH"
    fields = ("drawn", "bars", "divider", "grid", "scale")

    def __init__(self, slot=None, bars=1, rate="1/16", divider=True, grid=False, scale="MAJOR", hold=False):
        super().__init__(slot, rate, 1.0, 50.0, hold)
        self.bars = bars
        self.divider = divider
        self.grid = grid
        self.scale = scale
        self.drawn: list = []                # [start beat, length beats, note, velocity]

    @property
    def beats(self) -> float:
        return 4.0 * self.bars

    def snap_pitch(self, note: int) -> int:
        if not self.grid:
            return int(note)
        degrees = SCALES[self.scale]
        octave, pc = divmod(int(note), 12)
        best = min(degrees, key=lambda d: (abs(d - pc), d))
        return octave * 12 + best

    def snap_time(self, beat: float) -> float:
        if not self.divider:
            return beat
        r = self.step_beats()
        return round(beat / r) * r

    def draw(self, beat: float, note: int, length: float | None = None, velocity: float = 0.8) -> list:
        with self._lock:
            start = self.snap_time(beat) % self.beats
            length = self.step_beats() if length is None else length
            if self.divider:
                length = max(self.step_beats(), self.snap_time(length))
            item = [start, length, self.snap_pitch(note), velocity]
            self.drawn.append(item)
            self.drawn.sort(key=lambda d: (d[0], d[2]))
            return item

    def erase(self, beat: float, note: int | None = None, tolerance: float | None = None) -> int:
        """Remove what starts near `beat` (and is `note`, if given)."""
        with self._lock:
            tol = self.step_beats() / 2 if tolerance is None else tolerance
            keep = [d for d in self.drawn
                    if not (abs(d[0] - beat) <= tol and (note is None or d[2] == note))]
            gone = len(self.drawn) - len(keep)
            self.drawn = keep
            return gone

    def set_length(self, item, beats: float) -> None:
        """Make a drawn note (as draw returned it) `beats` long."""
        with self._lock:
            item[1] = max(self.step_beats() if self.divider else 0.01, beats)

    def move(self, beats: float = 0.0, semitones: int = 0) -> None:
        """Shift everything later (move x) or higher (move y)."""
        with self._lock:
            for d in self.drawn:
                d[0] = (d[0] + beats) % self.beats
                d[2] = self.snap_pitch(d[2] + semitones)
            self.drawn.sort(key=lambda d: (d[0], d[2]))

    def running(self):
        return False                          # it follows the transport only

    def start(self, seq, frame, beat=0.0):
        super().start(seq, frame, beat)
        self._cursor = beat

    def advance(self, seq, until):
        with self._lock:
            self._seq = seq
            if not seq.transport.playing:
                return
            if self._anchor is None:
                self.start(seq, seq.transport.frame_at(0.0))
            end = self.beat_at(until)
            shift = (min(self.held) - 60) if self.held else 0
            while self._cursor < end:
                loop_start = math.floor(self._cursor / self.beats + 1e-9) * self.beats   # BARS can change as it plays
                upto = min(end, loop_start + self.beats)
                for start, length, note, vel in self.drawn:
                    b = loop_start + start
                    if self._cursor <= b < upto:
                        f = self.frame_at(b)
                        self.play(note + shift, vel, f, max(1, self.frame_at(b + length) - f))
                self._cursor = upto


# ---------------------------------------------------------------------------
class Tombola(Player):
    """Balls in a turning polygon. Each key pressed drops a ball carrying
    its note into the middle; when a ball hits a wall it plays that note,
    louder the harder it hits. SHAPE is the number of walls (3-8), ROTATION
    SPEED turns per bar (negative: the other way), HEAVINESS how hard balls
    fall, BOUNCINESS how much speed a bounce keeps. MANUAL stops the motor:
    turn it with `turn(degrees)`. Up to 16 balls; `clear()` empties it."""

    kind = "TOMBOLA"
    fields = ("shape", "rotation", "heaviness", "bounciness", "manual")
    MAX_BALLS = 16
    DT = 1.0 / 96                 # simulation step, in beats
    RADIUS = 0.06                 # of a ball, the polygon's corners being at 1

    def __init__(self, slot=None, shape=5, rotation=0.25, heaviness=0.5, bounciness=0.8, manual=False,
                 gate=0.15, seed=0):
        super().__init__(slot, "1/16", gate)
        self.shape = shape
        self.rotation = rotation
        self.heaviness = heaviness
        self.bounciness = bounciness
        self.manual = manual
        self.balls: list = []     # [x, y, vx, vy, note, velocity, last hit beat]
        self.angle = 0.0          # radians
        self._t = 0.0             # simulated up to, in beats
        self._rng = random.Random(seed)
        self.hits = 0

    def _pressed(self, note, velocity):
        if len(self.balls) >= self.MAX_BALLS:
            self.balls.pop(0)
        a = self._rng.uniform(0, 2 * math.pi)
        s = 0.6 + 0.4 * velocity                   # harder keys throw harder (units per beat)
        self.balls.append([0.0, 0.0, s * math.cos(a), s * math.sin(a), note, velocity, -1.0])
        self.held.pop(note, None)                  # the ball keeps the note, not the key
        self._down.discard(note)

    def clear(self):
        with self._lock:
            self.balls.clear()

    def turn(self, degrees: float) -> None:
        with self._lock:
            self.angle += math.radians(degrees)

    def running(self):
        return bool(self.balls)

    def start(self, seq, frame, beat=0.0):
        super().start(seq, frame, beat)
        self._t = beat
        for b in self.balls:
            b[6] = beat - 1.0                      # its last hit was by another clock

    def walls(self):
        n = max(3, min(8, int(self.shape)))
        pts = [(math.cos(self.angle + 2 * math.pi * k / n), math.sin(self.angle + 2 * math.pi * k / n))
               for k in range(n)]
        return [(pts[k], pts[(k + 1) % n]) for k in range(n)]

    def tick(self):
        """One simulation step; returns the hits as (note, velocity)."""
        dt = self.DT
        omega = 0.0 if self.manual else self.rotation * 2 * math.pi / 4.0   # radians per beat
        self.angle += omega * dt
        g = 6.0 * self.heaviness                    # units per beat squared, straight down
        hits = []
        walls = self.walls()
        for b in self.balls:
            b[3] -= g * dt
            b[0] += b[2] * dt
            b[1] += b[3] * dt
            for (ax, ay), (bx, by) in walls:
                ex, ey = bx - ax, by - ay
                ln = math.hypot(ex, ey)
                nx, ny = -ey / ln, ex / ln          # inward: the polygon's corners go anticlockwise
                d = (b[0] - ax) * nx + (b[1] - ay) * ny   # distance inside this wall
                if d >= self.RADIUS:
                    continue
                # the wall's own velocity where the ball touches it (the polygon turns)
                wx, wy = -omega * b[1], omega * b[0]
                rel = (b[2] - wx) * nx + (b[3] - wy) * ny
                b[0] += (self.RADIUS - d) * nx
                b[1] += (self.RADIUS - d) * ny
                if rel < 0:
                    b[2] -= (1 + self.bounciness) * rel * nx
                    b[3] -= (1 + self.bounciness) * rel * ny
                    # a ball lying on a wall is pulled into it each step: that is not a hit
                    if self._t - b[6] > 0.05 and -rel > max(0.05, 3 * g * dt):
                        hits.append((b[4], min(1.0, b[5] * min(1.0, -rel / 1.5) + 0.15)))
                        b[6] = self._t
        self._t += dt
        return hits

    def _schedule(self, until):
        fpb = self._seq.transport.frames_per_beat
        while True:
            frame = self.frame_at(self._t)
            if frame >= until:
                return
            for note, vel in self.tick():
                self.hits += 1
                self.play(note, vel, frame, max(1, int(self.gate * fpb)))


def make(kind: str, **kw) -> Player:
    return {"ARPEGGIO": Arpeggio, "ENDLESS": Endless, "FINGER": Finger, "HOLD": Hold, "SKETCH": Sketch,
            "TOMBOLA": Tombola}[kind.upper()](**kw)
