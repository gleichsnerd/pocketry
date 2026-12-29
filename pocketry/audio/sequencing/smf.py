"""Standard MIDI Files: the sequence out to a .mid any DAW opens, and a .mid
in as tracks of steps.

    music.export_midi("song.mid")              # what plays: one MIDI track per track
    music.import_midi("riff.mid")              # each MIDI track onto a track of steps

Export plays a copy of the sequence, exactly as playback would (chance with
the bounce's seed, step components, the transposer, song mode, swing), into
a recorder instead of the engine, so the file holds what you hear — not just
the steps as written. Each track becomes a MIDI track on its own channel (its
MIDI OUT channel when it has one), with its program, its controllers and its
"cc:N" locks. Type 1, 480 ticks a beat, one tempo.

Import reads type 0 and 1 files (running status, any channel, note-on at
velocity 0 as note-off), quantizes each MIDI track's notes to sixteenths,
and writes them onto a track of steps — chords onto one step, the gate from
the longest note, the velocity from the loudest. A file longer than a
pattern (64 sixteenths) fills the next patterns, and becomes a song.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

PPQ = 480


# ---- writing ---------------------------------------------------------------------------------
def _vlq(n: int) -> bytes:
    n = max(0, int(n))
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _chunk(kind: bytes, body: bytes) -> bytes:
    return kind + struct.pack(">I", len(body)) + body


def _track(events: list) -> bytes:
    """events: (tick, order, bytes) — sorted, made relative, ended."""
    body = bytearray()
    last = 0
    for tick, _order, data in sorted(events, key=lambda e: (e[0], e[1])):
        body += _vlq(tick - last) + data
        last = tick
    body += _vlq(0) + b"\xff\x2f\x00"
    return _chunk(b"MTrk", bytes(body))


def _meta(kind: int, data: bytes) -> bytes:
    return bytes([0xFF, kind]) + _vlq(len(data)) + data


def write(path, bpm: float, tracks: list, ppq: int = PPQ) -> Path:
    """`tracks`: (name, channel 1-16, events) with events (beat, kind, a, b):
    "on" (note, velocity 0-1), "off" (note), "cc" (number, value 0-1),
    "program" (number)."""
    tempo = _meta(0x51, struct.pack(">I", min(0xFFFFFF, int(round(60_000_000 / bpm))))[1:])
    head = [(0, 0, _meta(0x03, b"tempo")), (0, 1, tempo), (0, 2, _meta(0x58, bytes([4, 2, 24, 8])))]
    chunks = [_track(head)]
    for name, channel, events in tracks:
        ch = (int(channel) - 1) & 0x0F
        evs = [(0, 0, _meta(0x03, name.encode("utf-8", "replace")[:127]))]
        for beat, kind, a, b in events:
            t = max(0, int(round(beat * ppq)))
            if kind == "program":
                evs.append((t, 1, bytes([0xC0 | ch, int(a) & 0x7F])))
            elif kind == "cc":
                evs.append((t, 2, bytes([0xB0 | ch, int(a) & 0x7F, max(0, min(127, round(b * 127)))])))
            elif kind == "off":
                evs.append((t, 3, bytes([0x80 | ch, int(a) & 0x7F, 0])))   # offs first: a note again restarts
            elif kind == "on":
                evs.append((t, 4, bytes([0x90 | ch, int(a) & 0x7F, max(1, min(127, round(b * 127)))])))
        chunks.append(_track(evs))
    data = _chunk(b"MThd", struct.pack(">HHH", 1, len(chunks), ppq)) + b"".join(chunks)
    path = Path(path)
    path.write_bytes(data)
    return path


# ---- reading ---------------------------------------------------------------------------------
@dataclass
class Note:
    start: float   # beats
    length: float  # beats
    note: int
    velocity: float
    channel: int   # 1-16


@dataclass
class MidiTrack:
    name: str = ""
    notes: list = field(default_factory=list)


@dataclass
class MidiFile:
    bpm: float = 120.0
    tracks: list = field(default_factory=list)

    @property
    def beats(self) -> float:
        return max((n.start + n.length for t in self.tracks for n in t.notes), default=0.0)


def read(path) -> MidiFile:
    """A MIDI file's notes and tempo. ValueError for one that isn't, or is too damaged to read."""
    try:
        return _read(Path(path).read_bytes())
    except (struct.error, IndexError):
        raise ValueError("the MIDI file is damaged") from None


def _read(data: bytes) -> MidiFile:
    if data[:4] != b"MThd":
        raise ValueError("not a MIDI file")
    hlen = struct.unpack(">I", data[4:8])[0]
    fmt, ntracks, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        raise ValueError("SMPTE timing is not supported")
    if fmt == 2:
        raise ValueError("type 2 MIDI files are not supported")
    ppq = division or PPQ
    pos = 8 + hlen
    out = MidiFile()
    tempo_set = False
    for _ in range(ntracks):
        while data[pos:pos + 4] != b"MTrk" and pos + 8 <= len(data):      # a chunk of someone else's
            pos += 8 + struct.unpack(">I", data[pos + 4:pos + 8])[0]
        if pos + 8 > len(data):
            break
        length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + length]
        pos += 8 + length
        tr = MidiTrack()
        held: dict = {}
        tick, i, status = 0, 0, 0

        def vlq():
            nonlocal i
            v = 0
            while i < len(body):
                b = body[i]
                i += 1
                v = (v << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            return v

        while i < len(body):
            tick += vlq()
            if i >= len(body):
                break
            b = body[i]
            if b & 0x80:
                status = b
                i += 1
            if status == 0xFF:
                kind = body[i]
                i += 1
                n = vlq()
                payload = body[i:i + n]
                i += n
                if kind == 0x03 and not tr.name:
                    tr.name = payload.decode("utf-8", "replace").strip()
                elif kind == 0x51 and len(payload) == 3 and any(payload) and not tempo_set:
                    out.bpm = round(60_000_000 / int.from_bytes(payload, "big"), 3)
                    tempo_set = True
                elif kind == 0x2F:
                    break
                status = 0
                continue
            if status in (0xF0, 0xF7):
                i += vlq()
                status = 0
                continue
            hi, ch = status & 0xF0, (status & 0x0F) + 1
            size = 1 if hi in (0xC0, 0xD0) else 2
            args = body[i:i + size]
            i += size
            if len(args) < size:
                break
            if hi == 0x90 and args[1] > 0:
                held.setdefault((ch, args[0]), []).append((tick, args[1]))
            elif hi == 0x80 or (hi == 0x90 and args[1] == 0):
                starts = held.get((ch, args[0]))
                if starts:
                    t0, vel = starts.pop(0)
                    tr.notes.append(Note(t0 / ppq, max(1, tick - t0) / ppq, args[0], vel / 127, ch))
        for (ch, note), starts in held.items():   # never let go: to the end of the track
            for t0, vel in starts:
                tr.notes.append(Note(t0 / ppq, max(1, tick - t0) / ppq, note, vel / 127, ch))
        if tr.notes:
            tr.notes.sort(key=lambda n: (n.start, n.note))
            out.tracks.append(tr)
    return out


# ---- the sequencer's side --------------------------------------------------------------------
class _Recorder:
    """An engine stand-in: the sequencer plays into it, and it keeps nothing
    but the frame count; the notes are taken from the MIDI side."""

    def __init__(self, engine):
        self.sample_rate = engine.sample_rate
        self.frames = 0
        self._engine = engine

    def slot(self, key):
        return self._engine.slot(key)

    def __getattr__(self, name):
        return lambda *a, **k: True


def capture(seq, beats: float, seed: int = 1) -> tuple[float, list]:
    """Play a copy of `seq` for `beats` into a recorder; returns (bpm,
    [(name, channel, events)]) for `write`."""
    rec = _Recorder(seq.engine)
    copy = seq.snapshot(seed, engine=rec)
    used = {t.midi_channel for t in copy.tracks if t.midi_channel}
    free = [c for c in range(1, 17) if c not in used]
    channels = {}
    for t in copy.tracks:
        if not t.midi_channel:
            t.midi_channel = free.pop(0) if free else 16
        t.local = False
        channels.setdefault(t.midi_channel, t.name)
    bpm = copy.transport.bpm
    per_beat = rec.sample_rate * 60.0 / bpm
    out = {}
    end = beats * per_beat
    tr = copy.transport
    starts = tr.start
    tr.start = lambda at_frame=None, beat=0.0: starts(0, beat)   # the first beat at frame 0

    def midi_out(kind, channel, a, b, frame):
        if kind == "stop" or (kind != "off" and frame >= end):
            return
        out.setdefault(channel, []).append((max(0.0, frame / per_beat), kind, a, b))

    copy.midi_out = midi_out
    copy.play(seed=seed)
    copy.advance(int(end))
    copy.end_notes()
    copy.stop()
    tracks = []
    for t in copy.tracks:
        if channels.get(t.midi_channel) == t.name:
            evs = out.get(t.midi_channel, [])
            evs = [(min(beat, beats) if kind == "off" else beat, kind, a, b) for beat, kind, a, b in evs
                   if kind != "on" or beat < beats]
            tracks.append((t.name, t.midi_channel, evs))
    return bpm, tracks
