"""The music service: a transport and step sequencer attached to an app.

    audio = Audio(app)
    ...
    music = Music(app)                         # also reachable as app.music
    bass = music.add_track("bass", slot="fm")
    lead = music.add_track("lead", slot="string")

It schedules steps on its own thread (so a slow frame never delays a
note), saves the sequence in project files, adds play, clear and MIDI clock
items to the menu and a tempo readout to the header, and records: notes
played by hand go into the armed track's steps, and control moves become
that step's parameter locks.
"""
from __future__ import annotations

import heapq
import logging
import math
import threading
import time
from pathlib import Path

from .clock import Transport
from .sequencer import Sequencer

log = logging.getLogger("pocketry")


class MidiNoteOut:
    """Sequenced notes to MIDI out, each sent when the engine reaches its
    frame (checked every millisecond, so within a millisecond or so plus the
    audio block). "stop" drops what is queued, lets go of every note still
    sounding on that channel and sends All Notes Off."""

    def __init__(self, hub, engine, lead_frames: int = 0):
        self.hub, self.engine, self.lead = hub, engine, lead_frames
        self._heap: list = []
        self._seq = 0
        self._on: set = set()   # (channel, note) sounding
        self._lock = threading.Lock()
        self._alive = True
        self._thread = threading.Thread(target=self._loop, name="pk-midi-notes", daemon=True)
        self._thread.start()

    def __call__(self, kind: str, channel: int, note: int, velocity: float, frame: int) -> None:
        from ..host.midi import MidiMessage
        if kind == "stop":
            with self._lock:
                self._heap = [e for e in self._heap if e[3].channel != channel - 1]
                heapq.heapify(self._heap)
                held = [n for c, n in self._on if c == channel]
                self._on = {(c, n) for c, n in self._on if c != channel}
            for n in held:
                self.hub.send(MidiMessage("note_off", channel - 1, n, 0))
            self.hub.send(MidiMessage("cc", channel - 1, 123, 0))
            return
        if kind == "cc":        # note is the controller, velocity its value 0..1
            msg = MidiMessage("cc", channel - 1, int(note), max(0, min(127, int(round(velocity * 127)))))
        elif kind == "program":
            msg = MidiMessage("program", channel - 1, int(note), 0)
        else:
            msg = MidiMessage("note_on" if kind == "on" else "note_off", channel - 1, note,
                              max(1, int(round(velocity * 127))) if kind == "on" else 0)
        order = {"program": -2, "cc": -1, "off": 0}.get(kind, 1)  # at one frame: program, controllers, offs, ons
        with self._lock:
            self._seq += 1
            heapq.heappush(self._heap, (frame, order, self._seq, msg))

    def _loop(self) -> None:
        while self._alive:
            now = self.engine.frames + self.lead
            due = []
            with self._lock:
                while self._heap and self._heap[0][0] <= now:
                    due.append(heapq.heappop(self._heap)[3])
                for m in due:
                    key = (m.channel + 1, m.a)
                    if m.kind == "note_on":
                        self._on.add(key)
                    else:
                        self._on.discard(key)
            for m in due:
                self.hub.send(m)
            time.sleep(0.001)

    def close(self) -> None:
        self._alive = False
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)


class Music:
    def __init__(self, app, bpm: float = 120.0, lookahead: float = 0.12, status="default"):
        """`status` is the header component: "default" for MusicStatus, None
        for nothing, or your own (it can use `use_music()`)."""
        from ..ui.sequencing import MusicStatus  # here, not at the top: the views import this package

        audio = app.service("audio")
        self.app, self.audio = app, audio
        latency = getattr(audio.backend, "period", 0) or 0
        self.transport = Transport(audio.engine, bpm, latency=2 * latency)
        self.sequencer = Sequencer(audio.engine, audio.params, self.transport, lookahead)
        self._preset_cache: dict = {}
        self.sequencer.preset_values = self._preset_values
        self.note_out = MidiNoteOut(audio.midi, audio.engine) if audio.midi else None
        self.sequencer.midi_out = self.note_out
        self.armed = None           # the track recording and the on-screen keys play
        self.players: dict = {}     # kind -> the player of that kind choose_player keeps
        self.preset_players = True  # a preset that names a player (an arpeggio ...) makes it the active one
        self.recording = False
        self.count_in = 1           # bars of click before playing starts while REC is on (0: none)
        self.follow_midi = False    # take tempo and start/stop from incoming MIDI clock
        self.send_midi = False      # send MIDI clock while playing
        self._clock_out = None
        self._midi_was_running = False
        self._run = True
        self._offline = False       # a bounce is driving the sequence: the thread keeps out
        self._thread = threading.Thread(target=self._loop, name="pk-sequencer", daemon=True)

        audio.note_listeners.append(self._heard_note)
        if getattr(audio, "presets", None) is not None:
            audio.presets.loaded_listeners.append(self._preset_loaded)
        audio.params.on_change(self._heard_control)
        app.provide("music", self)
        app.project_part("sequence", self.sequencer.to_dict, self._load)
        app.add_menu(self._menu_items)
        if status is not None:
            app.add_status(MusicStatus if status == "default" else status)
        app.on_start(self._thread.start)
        app.on_frame(self._frame)
        app.on_shutdown(self.close)

    # -- building --------------------------------------------------------------
    def add_track(self, name: str, slot: str | None = None, **kw):
        track = self.sequencer.add_track(name, slot, **kw)
        track.history = self.app.history
        if self.armed is None:
            self.arm(track)
        return track

    def arm(self, track) -> None:
        """Choose the track that records and that the on-screen keys play."""
        self.armed = track
        self.audio.note_slot = track.slot

    def next_track(self, direction: int = 1) -> None:
        tracks = self.sequencer.tracks
        if tracks:
            i = tracks.index(self.armed) if self.armed in tracks else 0
            self.arm(tracks[(i + direction) % len(tracks)])

    # -- transport -------------------------------------------------------------
    @property
    def playing(self) -> bool:
        return self.sequencer.playing

    def play(self, count_in: float | None = None) -> None:
        """Start from the top. `count_in` bars of click come first (by default
        `self.count_in` bars when recording, none otherwise); with the
        metronome off it clicks for the count-in only."""
        if self._offline:
            return  # bouncing: playback comes back by itself afterwards
        bars = count_in if count_in is not None else (self.count_in if self.recording else 0)
        if bars and self.sequencer.click_slot is None:
            self.metronome(True)
            self.sequencer.click_until = 0
        self.sequencer.play(count_in=4.0 * bars)
        self.sequencer.advance()
        if self.send_midi and self.audio.midi:
            from ..host.midi import ClockOut
            self._clock_out = ClockOut(self.audio.midi, self.transport.bpm)
            self._clock_out.start()

    def stop(self) -> None:
        self.sequencer.stop()
        if self._clock_out:
            self._clock_out.stop()
            self._clock_out = None

    def toggle(self) -> None:
        self.stop() if self.playing else self.play()

    def set_bpm(self, bpm: float) -> None:
        self.sequencer.set_bpm(bpm)
        if self._clock_out:
            self._clock_out.bpm = self.transport.bpm

    def set_humanize(self, track, amount: float) -> None:
        """How loose a whole track plays, 0..1: each step moved up to a
        quarter step and its velocity up to a quarter either way, at random
        (a step's own "loose" component wins). Successive changes are one undo."""
        after = max(0.0, min(1.0, float(amount)))
        before = track.humanize

        def put(v):
            with self.sequencer._lock:
                track.humanize = v
        put(after)
        self.app.history.record(f"{track.name} humanize", lambda: put(before), lambda: put(after),
                                merge=("humanize", track.name))

    def set_chain(self, track, chain) -> None:
        """A track's chain: patterns it plays in turn outside song mode, each
        to its end ("AABC", or [0, 0, 1, 2]; up to 16; empty: just the pattern
        shown). Tracks with chains of different lengths drift against each
        other, as a tracker's do. One undo step."""
        from .sequencer import CHAIN_MAX, PATTERN_NAMES
        if isinstance(chain, str):
            chain = [PATTERN_NAMES.index(ch) for ch in chain.upper() if ch in PATTERN_NAMES[:track.patterns]]
        after = [max(0, min(track.patterns - 1, int(x))) for x in chain][:CHAIN_MAX]
        before = list(track.chain)

        def put(v):
            with self.sequencer._lock:
                track.chain = list(v)
                track._link = 0
        put(after)
        self.app.history.record(f"{track.name} chain", lambda: put(before), lambda: put(after))

    def set_direction(self, track, direction: str) -> None:
        """Which way a track walks its steps: FORWARD, REVERSE, PINGPONG
        (there and back, the ends once) or RANDOM. One undo step."""
        from .sequencer import DIRECTIONS
        direction = str(direction).upper()
        if direction not in DIRECTIONS:
            raise ValueError(f"direction one of {', '.join(DIRECTIONS)}")
        before = track.direction

        def put(v):
            with self.sequencer._lock:
                track.direction = v
        put(direction)
        self.app.history.record(f"{track.name} direction", lambda: put(before), lambda: put(direction))

    def set_fill(self, on: bool) -> None:
        """FILL, held: fill steps play every time round and "nofill" steps
        rest, from the next step scheduled (a performance control: not
        undone, not saved)."""
        with self.sequencer._lock:
            self.sequencer.filling = bool(on)

    # -- grooves ----------------------------------------------------------------------
    def set_groove(self, track, groove) -> None:
        """A track's feel: a name from GROOVES (SHUFFLE, LILT, LIMP, PUSH,
        DRUNK; STRAIGHT or None for even steps) or a list of relative step
        lengths, cycling ([2, 1]: long, short). It replaces swing on that
        track. One undo step."""
        from .sequencer import GROOVES
        if isinstance(groove, str):
            if groove.upper() not in GROOVES:
                raise ValueError(f"groove one of {', '.join(GROOVES)}, or a list of lengths")
            groove = GROOVES[groove.upper()]
        after = [max(0.1, float(x)) for x in groove] if groove else None
        before = track.groove

        def put(v):
            with self.sequencer._lock:
                track.groove = list(v) if v else None
        put(after)
        self.app.history.record(f"groove {track.name}", lambda: put(before), lambda: put(after))

    def groove_name(self, track) -> str:
        from .sequencer import GROOVES
        for name, g in GROOVES.items():
            if g == track.groove:
                return name
        return "CUSTOM"

    # -- MIDI files ------------------------------------------------------------------
    def export_midi(self, path=None, bars: float | None = None, seed: int = 1) -> Path:
        """Write what the sequence plays (`bars` of it, by default the song
        or the longest pattern) to a Standard MIDI File: one MIDI track per
        track. The path defaults to a new name in the bounces folder. See
        sequencing/smf.py."""
        from . import smf

        beats = 4.0 * bars if bars is not None else self.song_beats()
        if path is None:
            path = self.app.files.unique(self.audio.bounces_dir, time.strftime("SONG %Y%m%d %H%M%S"), ".mid")
        bpm, tracks = smf.capture(self.sequencer, beats, seed)
        return smf.write(path, bpm, tracks)

    def import_midi(self, path, slot: str | None = None, set_tempo: bool = True) -> list:
        """Read a MIDI file onto tracks of steps, one per MIDI track with notes
        (an existing track of the same name is replaced, a new one plays
        `slot`, by default the armed track's). Sixteenth steps; a file longer
        than 64 of them fills patterns A, B ... (up to H) and becomes the
        song. Patterns end on whole bars. With `set_tempo`, the file's tempo too. One undo step for the
        steps. Returns the tracks."""
        from . import smf
        from .sequencer import MAX_STEPS, PATTERNS

        f = smf.read(path)
        if not f.tracks:
            raise ValueError("no notes in the file")
        slot = slot or (self.armed.slot if self.armed else None)
        if set_tempo:
            self.set_bpm(f.bpm)
        rate = 0.25
        steps = max(1, -(-f.beats // 4)) * 16   # whole bars
        steps = int(steps)
        chunks = min(PATTERNS, -(-steps // MAX_STEPS))
        made = []
        names = set()
        with self.app.history.group(f"import {Path(path).name}"):
            for k, mt in enumerate(f.tracks):
                name = mt.name or Path(path).stem
                while name in names:
                    name = f"{name} {k + 1}"
                names.add(name)
                try:
                    t = self.sequencer.track(name)
                except KeyError:
                    t = self.add_track(name, slot=slot)
                t.rate = rate
                cells: dict = {}
                for n in mt.notes:
                    i = round(n.start / rate)
                    if i >= chunks * MAX_STEPS:
                        continue
                    cell = cells.setdefault(i, {"notes": [], "vel": 0.0, "gate": 0.0})
                    if n.note not in cell["notes"]:
                        cell["notes"].append(n.note)
                    cell["vel"] = max(cell["vel"], n.velocity)
                    cell["gate"] = max(cell["gate"], n.length / rate)
                for p in range(chunks):
                    t.select(p)
                    t.clear()
                    t.length = min(MAX_STEPS, steps - p * MAX_STEPS) if p == chunks - 1 else MAX_STEPS
                    for i, cell in cells.items():
                        if p * MAX_STEPS <= i < (p + 1) * MAX_STEPS:
                            t.set(i - p * MAX_STEPS, sorted(cell["notes"]), velocity=max(0.05, cell["vel"]),
                                  gate=max(0.05, min(cell["gate"], 16.0)))
                t.select(0)
                made.append(t)
        if chunks > 1:
            def song():
                self.sequencer.song = []
                for p in range(chunks):
                    self.sequencer.add_entry(1, {t.name: p for t in made})
                self.sequencer.song_mode = True
            self._song_edit("song from MIDI", song)
        return made

    # -- the browser tracker ---------------------------------------------------------
    def import_tracker_song(self, song) -> list:
        """A song from the browser tracker (web/tracker.html's SAVE SONG: a path
        or the parsed JSON) as tracks of steps: each track a slot of its
        engine (made on channels 0-3 when missing), its own sound and each
        row's instrument as presets, patterns A-D, its chain, the groove and
        the tempo. Effects become components and fields: VIBRATO, REPEAT,
        OCTAVE and SWEEP the step components (on chip, ARP and SWEEP its own
        controls, locked for the step), CHANCE, DELAY and LENGTH the step's
        chance, offset and gate. A note holds until the next one or a
        note-off, as it did there. One undo step for the steps."""
        import json as _json
        from .sequencer import GROOVES, MAX_STEPS
        if not isinstance(song, dict):
            song = _json.loads(Path(song).read_text())
        if not isinstance(song, dict) or song.get("format") != "pocketry-tracker":
            raise ValueError("not a song from the browser tracker")
        audio = self.audio
        length = max(1, min(MAX_STEPS, int(song.get("len", 16))))
        made = []
        with self.app.history.group("import tracker song"):
            for k, td in enumerate(song["tracks"]):
                engine = td.get("engine", "chip")
                key = td["name"].lower()
                try:
                    audio.need(engine)
                except Exception as exc:  # noqa: BLE001 - a library this build lacks
                    raise ValueError(f"no {engine} engine here: {exc}") from None
                if not audio.engine.has_slot(key):
                    audio.add(engine, key, k % 8)
                elif audio.engine.slot(key).module.id != engine:
                    raise ValueError(f"slot {key} is {audio.engine.slot(key).module.id}, the song wants {engine}")
                sound = td.get("sound")
                if sound and audio.presets.find(engine, sound):
                    audio.presets.load(key, sound)
                try:
                    t = self.sequencer.track(key)
                except KeyError:
                    t = self.add_track(key, slot=key)
                t.follow, t.rate = False, 0.25
                for p, rows in enumerate(td.get("patterns", [])[:8]):
                    t.select(p)
                    t.clear()
                    t.length = length
                    self._tracker_rows(t, rows[:length], engine, key, sound)
                t.select(0)
                t.chain = ["ABCDEFGH".index(c) for c in td.get("chain", []) if c in "ABCDEFGH"][:16]
                made.append(t)
            if song.get("groove") in GROOVES:
                for t in made:
                    self.set_groove(t, song["groove"])
        if song.get("bpm"):
            self.set_bpm(float(song["bpm"]))
        return made

    def export_tracker_song(self, path=None, tracks=None) -> Path:
        """The first four tracks (or `tracks`) as a song the browser tracker
        opens (LOAD SONG): their engines, patterns A-D, chains, notes,
        velocities, step presets as instruments and one effect per row (a
        step's vibrato, repeat, octave, sweep, arp, chance, offset, or a gate
        shorter than the gap to the next note as LENGTH or a note-off). The
        path defaults to a new name among the bounces."""
        import json as _json
        from .sequencer import GROOVES
        chosen = list(tracks or self.sequencer.tracks)[:4]
        if not chosen:
            raise ValueError("no tracks to export")
        length = max(min(64, t.pattern_length(p)) for t in chosen for p in range(4))
        groove = next((n for n, g in GROOVES.items() if g == chosen[0].groove), "STRAIGHT")
        out = {"format": "pocketry-tracker", "version": 1, "bpm": round(self.sequencer.transport.bpm, 2),
               "groove": groove if groove in ("STRAIGHT", "SHUFFLE", "LILT") else "STRAIGHT", "len": length,
               "tracks": []}
        for t in chosen:
            engine = self.audio.engine.slot(t.slot).module.id if t.slot else "chip"
            pats = [self._song_rows(t.pattern_steps(p)[:t.pattern_length(p)], length) for p in range(4)]
            chain = [p for p in (t.chain or [t.pattern]) if p < 4] or [0]
            out["tracks"].append({"name": t.name.upper()[:10], "engine": engine, "sound": None,
                                  "chain": ["ABCD"[p] for p in chain], "patterns": pats})
        while len(out["tracks"]) < 4:   # the page always has four
            out["tracks"].append({"name": f"TRACK {len(out['tracks']) + 1}", "engine": "chip", "sound": None,
                                  "chain": ["A"], "patterns": [[{"n": None} for _ in range(length)] for _p in range(4)]})
        if path is None:
            path = self.app.files.unique(self.audio.bounces_dir, time.strftime("SONG %Y%m%d %H%M%S"), ".json")
        Path(path).write_text(_json.dumps(out, indent=1))
        return Path(path)

    @staticmethod
    def _song_rows(steps, length: int) -> list:
        rows = [{"n": None, "i": None, "v": 12, "f": None, "x": 0} for _ in range(length)]
        ons = [i for i, st in enumerate(steps) if st.on and st.notes and i < length]
        for j, i in enumerate(ons):
            st = steps[i]
            row = rows[i]
            row.update(n=int(st.notes[0]), v=max(0, min(15, round(st.velocity * 16) - 1)), i=st.preset or None)
            c = st.comps
            nxt = ons[j + 1] if j + 1 < len(ons) else length
            effect = None
            for name, tag, scale in (("vibrato", "VIBRATO", 10), ("repeat", "REPEAT", 1), ("octave", "OCTAVE", 1),
                                     ("sweep", "SWEEP", 1)):
                if name in c:
                    effect = (tag, int(round(c[name] * scale)))
                    break
            if effect is None and "arp" in c:
                effect = ("ARP", 2 if len(st.notes) < 3 else 2)
            if effect is None and st.chance < 1.0:
                effect = ("CHANCE", max(1, min(9, round(st.chance * 10))))
            if effect is None and st.offset > 0:
                effect = ("DELAY", max(1, min(7, round(st.offset * 8))))
            short = st.gate < (nxt - i) * 0.9
            whole = abs(st.gate - round(st.gate)) < 0.1 and round(st.gate) >= 1
            if effect is None and short and not whole:   # a part of a row: LENGTH says it exactly
                effect = ("LENGTH", max(1, min(16, round(st.gate * 8))))
                short = False
            if effect:
                row.update(f=effect[0], x=effect[1])
            end = i + max(1, round(st.gate) if whole else int(-(-st.gate // 1)))
            if short and end < nxt and end < length:   # the note stops before the next: a note-off
                rows[end].update(n=-1)
        return rows

    def _tracker_rows(self, t, rows, engine: str, key: str, sound) -> None:
        events = [i for i, r in enumerate(rows) if r.get("n") is not None]
        step_ms = 60000.0 / self.sequencer.transport.bpm / 4
        for j, i in enumerate(events):
            r = rows[i]
            if r["n"] < 0:
                continue   # a note-off: the note before ends here (its gate stops at it)
            nxt = events[j + 1] if j + 1 < len(events) else len(rows)
            gate = max(0.25, min(16.0, float(nxt - i) * 0.98))
            fx, x = r.get("f"), r.get("x", 0)
            comps, locks = {}, {}
            chance, offset = 1.0, 0.0
            if fx == "VIBRATO":
                comps["vibrato"] = max(0.05, x / 10)
            elif fx == "REPEAT":
                comps["repeat"] = max(2, int(x))
            elif fx == "OCTAVE":
                comps["octave"] = int(x)
            elif fx == "CHANCE":
                chance = max(0.0, min(1.0, x / 10))
            elif fx == "DELAY":
                offset = max(0.0, min(0.45, x / 8))
            elif fx == "LENGTH":
                gate = max(0.125, x / 8)
            elif fx == "ARP" and engine == "chip":
                locks[f"{key}.arp"] = float(x)
            elif fx == "ARP":
                comps["arp"] = 4
            elif fx == "SWEEP" and engine == "chip":
                locks[f"{key}.sweep"] = float(x)
                locks[f"{key}.sweep_time"] = max(10.0, step_ms)
            elif fx == "SWEEP":
                comps["sweep"] = int(x)
            locks = {pid: v for pid, v in locks.items() if pid in self.audio.params}
            t.set(i, int(r["n"]), velocity=(int(r.get("v", 12)) + 1) / 16, gate=gate, chance=chance, locks=locks)
            if comps or offset:
                t.edit(i, merge=False, comps=comps, offset=offset)
            inst = r.get("i")
            if inst and inst != sound and self.audio.presets.find(engine, inst):
                self.set_step_preset(t, i, inst)

    # -- slicing ---------------------------------------------------------------------
    def slice_to_track(self, slot: str, track: str | None = None, how: str = "transients", count: int = 16,
                       sensitivity: float = 0.5, fit_tempo: bool = True, bars: int | None = None,
                       loop_bpm: float | None = None):
        """Chop the loop a sampler holds onto its pads and write a track that
        plays the slices back where they fell, so the loop plays as before but
        now as steps: change the tempo and it follows, move or mute a step,
        swap two slices. `how` is a chop: "transients" (one slice per hit,
        snapped to sixteenths), "beats" (one per sixteenth) or "even".
        With `fit_tempo` the tempo becomes the loop's own: `bars` long (1, 2,
        4 or 8; by default whichever gives a tempo nearest the current one
        between 70 and 180 BPM). Or, with `loop_bpm` (the tempo the loop was
        made at, as a pack's file name says), the tempo stays and the slices
        land on the loop's own grid, so it plays at the song's tempo. The
        track (named `track`, by default the slot's) is cleared first and
        stays out of the transposer. One undo step for the steps. Returns
        the track."""
        audio = self.audio
        sample = audio.samples.get(slot)
        if sample is None or sample.seconds <= 0:
            raise ValueError(f"no sample in {slot}")
        seconds = sample.seconds
        if loop_bpm:
            fit_tempo = False
        if fit_tempo:
            now = self.sequencer.transport.bpm
            choices = [bars] if bars else [b for b in (1, 2, 4, 8) if 70 <= b * 240 / seconds <= 180] or [1, 2, 4, 8]
            best = min(choices, key=lambda b: abs(b * 240 / seconds - now))
            self.set_bpm(round(best * 240 / seconds, 2))
        bpm = loop_bpm or self.sequencer.transport.bpm  # the grid the loop was played on
        from ..host.kit import chop
        regions = chop(sample, count, how, sensitivity, bpm, 0.25, how == "transients")
        audio.set_pads(slot, regions)
        name = track or slot
        try:
            t = self.sequencer.track(name)
        except KeyError:
            t = self.add_track(name, slot=slot)
        t.follow = False
        rate = 0.25
        while seconds / (rate * 60 / bpm) > 64.5 and rate < 4:   # longer loops: longer steps, to fit 64
            rate *= 2
        step_s = rate * 60 / bpm
        from ..host.kit import PADS
        base = int(audio.params[f"{slot}.base"].value) if f"{slot}.base" in audio.params else 36
        with self.app.history.group(f"slice {slot}"):
            t.clear()
            t.rate = rate
            t.length = max(1, min(64, round(seconds / step_s)))
            taken = set()
            for i, (a, b) in enumerate(regions[:PADS]):
                step = round(a * seconds / step_s)
                if step in taken or step >= t.length:
                    continue
                taken.add(step)
                t.set(step, base + i, velocity=0.9, gate=max(0.1, (b - a) * seconds / step_s))
        return t

    # -- bouncing ----------------------------------------------------------------
    def song_beats(self) -> float:
        """The sequence's length in beats: in song mode the whole song once,
        otherwise whole bars covering the longest track's pattern."""
        seq = self.sequencer
        if seq.song_mode and seq.song:
            return seq.song_beats()
        beats = max((t.length * t.rate for t in seq.tracks), default=4.0)
        return 4.0 * math.ceil(beats / 4.0 - 1e-9)

    # -- the song ------------------------------------------------------------------
    def _song_edit(self, label: str, change) -> None:
        import copy as _copy
        seq = self.sequencer
        before = (_copy.deepcopy(seq.song), seq.song_mode)
        change()
        after = (_copy.deepcopy(seq.song), seq.song_mode)

        def put(state):
            seq.song, seq.song_mode = _copy.deepcopy(state[0]), state[1]
        self.app.history.record(label, lambda: put(before), lambda: put(after))

    def add_entry(self, repeats: int = 1) -> None:
        """Add the patterns every track shows now to the end of the song."""
        self._song_edit("add to song", lambda: self.sequencer.add_entry(repeats))

    def jump_to_part(self, index: int, at: str = "bar") -> float | None:
        """Song mode: carry on from part `index` on the next bar (or, with
        at="part", when the part playing ends). Stopped: play starts there."""
        return self.sequencer.jump_to_part(index, at)

    def remove_entry(self, index: int) -> None:
        self._song_edit("remove from song", lambda: self.sequencer.song.pop(index))

    def set_repeats(self, index: int, repeats: int) -> None:
        def change():
            self.sequencer.song[index].repeats = max(1, int(repeats))
        self._song_edit("song repeats", change)

    def set_entry_pattern(self, index: int, track: str, pattern: int) -> None:
        """Which pattern `track` plays in song part `index`."""
        most = self.sequencer.track(track).patterns - 1

        def change():
            self.sequencer.song[index].patterns[track] = max(0, min(most, int(pattern)))
        self._song_edit("song pattern", change)

    def set_entry_mute(self, index: int, track: str, muted: bool) -> None:
        """Silence `track` in song part `index` (or let it play again)."""
        def change():
            mutes = self.sequencer.song[index].mutes
            if muted:
                mutes[track] = True
            else:
                mutes.pop(track, None)
        self._song_edit("song mute", change)

    def duplicate_entry(self, index: int) -> None:
        """A copy of song part `index` straight after it."""
        import copy as _copy

        def change():
            self.sequencer.song.insert(index + 1, _copy.deepcopy(self.sequencer.song[index]))
        self._song_edit("copy song part", change)

    def move_entry(self, index: int, to: int) -> None:
        """Move song part `index` to position `to`."""
        def change():
            song = self.sequencer.song
            song.insert(max(0, min(len(song) - 1, int(to))), song.pop(index))
        self._song_edit("move song part", change)

    # -- scenes --------------------------------------------------------------------
    def _scene_edit(self, label: str, change):
        import copy as _copy
        seq = self.sequencer
        before = _copy.deepcopy(seq.scenes)
        result = change()
        after = _copy.deepcopy(seq.scenes)

        def put(state):
            seq.scenes = _copy.deepcopy(state)
        self.app.history.record(label, lambda: put(before), lambda: put(after))
        return result

    def store_scene(self, index: int):
        """Keep every track's pattern and mute as scene `index` (one undo step)."""
        return self._scene_edit(f"store scene {index + 1}", lambda: self.sequencer.store_scene(index))

    def clear_scene(self, index: int) -> None:
        def change():
            self.sequencer.scenes[index] = None
            if self.sequencer.scene == index:
                self.sequencer.scene = None
        self._scene_edit(f"clear scene {index + 1}", change)

    def recall_scene(self, index: int) -> bool:
        """Every track to the scene's pattern and mute (on its next bar while
        playing). Not an edit: a performance move, so not undone."""
        return self.sequencer.recall_scene(index)

    def add_scene_to_song(self, index: int, repeats: int = 1) -> None:
        self._song_edit("add scene to song", lambda: self.sequencer.add_scene_to_song(index, repeats))

    # -- external gear ---------------------------------------------------------------
    def set_cc(self, track, cc: int, value: float) -> None:
        """A MIDI track's controller (0..1): sent now and on every play, and
        recorded into the step being heard while recording."""
        cc, value = int(cc), max(0.0, min(1.0, float(value)))
        track.ccs[cc] = value
        if self.sequencer.midi_out and track.midi_channel:
            self.sequencer.midi_out("cc", track.midi_channel, cc, value, self.audio.engine.frames)
        if self.recording and self.playing:
            self.sequencer.record_lock(track, f"cc:{cc}", value)

    def set_program(self, track, program) -> None:
        """A program change for a MIDI track's gear (None: send none), sent now and on play."""
        track.program = None if program is None else max(0, min(127, int(program)))
        if self.sequencer.midi_out and track.midi_channel and track.program is not None:
            self.sequencer.midi_out("program", track.midi_channel, track.program, 0.0, self.audio.engine.frames)

    # -- a preset on a step ----------------------------------------------------------
    def _preset_values(self, slot_key: str, name: str):
        """A preset's values as full parameter ids, for the sequencer (cached
        until a preset is saved or deleted). None if there is no such preset."""
        store = self.audio.presets
        key = (slot_key, name.lower(), store.version)
        if key not in self._preset_cache:
            if len(self._preset_cache) > 64:
                self._preset_cache.clear()
            try:
                module = self.audio.engine.slot(slot_key).module.id
                found = store.find(module, name)
                doc = found.read() if found else None
            except (KeyError, OSError, ValueError):
                doc = None
            self._preset_cache[key] = ({f"{slot_key}.{k}": float(v) for k, v in doc.get("values", {}).items()}
                                       if doc else None)
        return self._preset_cache[key]

    def set_step_preset(self, track, index: int, name: str) -> None:
        """Give a step a preset of its track's engine ("" takes it away): one undo step."""
        track.edit(index, merge=False, preset=str(name))

    # -- the transposer --------------------------------------------------------------
    def set_transpose(self, **fields) -> None:
        """Change the transposer (key, scale, shift, progression, bars, on)
        as one undo step for a run of moves."""
        tr = self.sequencer.transposer
        before = tr.to_dict()
        merged = {**before, **{k: (list(v) if k == "progression" else v) for k, v in fields.items()}}
        tr.load_dict(merged)
        after = tr.to_dict()
        if after != before:
            self.app.history.record("transpose", lambda: tr.load_dict(before), lambda: tr.load_dict(after),
                                    merge=("transpose", tuple(sorted(fields))))

    def transpose_to(self, note: int) -> None:
        """Shift by hand: the following tracks move to start from `note`
        (middle C is no shift). A performance move, not an edit."""
        tr = self.sequencer.transposer
        tr.shift = max(-14, min(14, tr.steps_for(int(note))))

    def set_song_mode(self, on: bool) -> None:
        """Play the song (its parts in turn, looping) instead of each track's
        shown pattern. Takes effect from the next play."""
        def change():
            self.sequencer.song_mode = bool(on) and bool(self.sequencer.song)
        self._song_edit("song mode", change)

    def bounce(self, path=None, bars: float | None = None, tail: float = 2.0, stems=False,
               background: bool = False, done=None, seed: int = 1, mix: bool = True):
        """Play the sequence from the top into a WAV (and stems), faster than
        real time: `bars` (default: the longest track, in whole bars) plus
        `tail` seconds for echoes to ring out. It plays a copy of the
        sequence as it was when the bounce began. Live playback stops for it
        and picks up again after if it was running."""
        beats = 4.0 * bars if bars is not None else self.song_beats()
        seconds = beats * 60.0 / self.transport.bpm + tail
        was_playing = self.playing
        if was_playing:
            self.stop()
        with self.sequencer._lock:
            self._offline = True  # the live sequence stays stopped until the bounce is done
        seq = self.sequencer.snapshot(seed)  # edits made while it renders are not in the file

        def prepare():
            seq.play(seed=seed)

        def before_block(frames):
            seq.advance(self.audio.engine.frames + frames)

        def finish():
            seq.stop()
            self._offline = False
            self.transport._tell_engine()  # a tempo set during the bounce reaches the engine now
            if was_playing:
                self.play()

        if not background:
            try:
                return self.audio.bounce(seconds, path, stems, prepare, before_block, mix=mix)
            finally:
                finish()

        def finished(result):
            finish()
            if done:
                done(result)

        try:
            self.audio.bounce(seconds, path, stems, prepare, before_block, background=True, done=finished,
                              mix=mix)
        except BaseException:
            finish()
            raise
        return None

    def resample(self, slot_key: str, bars: float | None = None, strip: str | None = None,
                 chop: str | None = None, seed: int = 1):
        """Play the sequence (or `bars` of it) into a sampler slot: the mix,
        or one mixer strip. No tail, so a loop stays a loop. See
        Audio.resample."""
        path = self.audio.app.files.unique(self.audio.recordings_dir,
                                           time.strftime("RESAMPLE %Y%m%d %H%M%S"), ".wav")
        paths = self.bounce(path, bars, 0.0, [strip] if strip else False, seed=seed, mix=strip is None)
        take = Path(paths[0])
        if strip:
            take.replace(path)
            take = path
        self.audio.load_sample(slot_key, take)
        if chop:
            self.audio.chop(slot_key, 16, chop)
        return take

    # -- recording -------------------------------------------------------------
    def _heard_note(self, note: int, velocity: float) -> None:
        if self.recording and self.armed is not None:
            self.sequencer.record_note(self.armed, note, velocity)

    def _heard_control(self, param) -> None:
        if not (self.recording and self.armed is not None and self.playing):
            return
        if param.slot.module.id == "lfo" and param.spec.id in ("target", "target2"):
            return  # an LFO's target is not something a step can lock
        self.sequencer.record_lock(self.armed, param.id, param.value)

    # -- the app -----------------------------------------------------------------
    def _loop(self) -> None:
        while self._run:
            try:
                with self.sequencer._lock:
                    if not self._offline:
                        self.sequencer.advance()
            except Exception:  # a bad lock or slot must not kill the clock
                log.exception("sequencer")
            time.sleep(0.01)

    def _frame(self) -> None:
        midi = self.audio.midi
        if not (self.follow_midi and midi):
            return
        if midi.bpm and abs(midi.bpm - self.transport.bpm) > 0.5:
            self.set_bpm(midi.bpm)
        if midi.running != self._midi_was_running:
            self._midi_was_running = midi.running
            if midi.running and not self.playing:
                self.play()
            elif not midi.running and self.playing:
                self.stop()

    # -- tempo ------------------------------------------------------------------
    def tap(self, now: float | None = None) -> float | None:
        """Tap tempo: call on each tap. From the second tap on, the tempo
        becomes the average of the recent gaps (taps more than two seconds
        apart start again). Returns the tempo set, or None."""
        now = time.monotonic() if now is None else now
        taps = [t for t in getattr(self, "_taps", []) if now - t < 2.0 * 4]
        if taps and now - taps[-1] > 2.0:
            taps = []
        taps = (taps + [now])[-5:]
        self._taps = taps
        if len(taps) < 2:
            return None
        gap = (taps[-1] - taps[0]) / (len(taps) - 1)
        bpm = max(20.0, min(300.0, 60.0 / gap))
        self.set_bpm(bpm)
        return bpm

    def metronome(self, on: bool = True, level: float = 0.6, sound: str = "BEEP") -> None:
        """A click on every beat while playing, louder on the bar. It goes
        on the master chain and is never part of a bounce."""
        audio = self.audio
        self.sequencer.click_until = None   # one left over from a count-in that was stopped
        if on:
            if "click" not in audio.engine.modules:
                audio.load_plugin("pk_fx")
            try:
                slot = audio.engine.slot("metronome")
            except KeyError:
                slot = audio.add("click", "metronome", "master")
            audio.params.set("metronome.sound", ("BEEP", "TICK").index(sound.upper()))
            with self.sequencer._lock:
                self.sequencer.click_level = level
                if self.sequencer.click_slot is None and self.playing:
                    self.sequencer._click_beat = math.ceil(self.transport.beat_at(audio.engine.frames
                                                                                  + self.sequencer.lookahead))
                self.sequencer.click_slot = slot.index
        else:
            self.sequencer.click_slot = None

    # -- players ----------------------------------------------------------------
    def use_player(self, player) -> None:
        """Make a player (players.Arpeggio, Tombola ...) the active one: the
        keys go to it from now on. None goes back to keys that just play.
        Its slot defaults to the armed track's."""
        with self.sequencer._lock:
            old = self.sequencer.player
            if old is not None:
                old.stop(self.sequencer)
                if old.kind == "HOLD":
                    old.clear()
            if player is not None:
                if player.slot is None and self.armed is not None:
                    player.slot = self.armed.slot
                player._seq = self.sequencer
                if player.kind == "HOLD":
                    player.attach(self.audio.engine)
                if self.playing:
                    player.start(self.sequencer, self.transport.frame_at(self.transport.position()),
                                 self.transport.beat_at(self.audio.engine.frames + self.sequencer.lookahead))
            self.sequencer.player = player
            self.audio.key_filter = self._key if player is not None else None

    @property
    def player(self):
        return self.sequencer.player

    def choose_player(self, kind: str | None):
        """Make a player of `kind` ("ARPEGGIO" ...) the active one, or none.
        One of each is kept, so switching back finds it as it was."""
        from .players import make
        if kind is None:
            self.use_player(None)
            return None
        if self.player is not None:
            self.players[self.player.kind] = self.player
        if kind not in self.players:
            self.players[kind] = make(kind)
        self.use_player(self.players[kind])
        return self.players[kind]

    def _preset_loaded(self, slot_key: str, doc: dict) -> None:
        """A preset that names a player ({"kind": "ARPEGGIO", "type": ...})
        makes one of that kind, with those settings, play that slot."""
        want = doc.get("player")
        if not self.preset_players or not isinstance(want, dict):
            return
        from .players import PLAYERS
        kind = str(want.get("kind", "")).upper()
        if kind not in PLAYERS:
            return
        player = self.choose_player(kind)
        allowed = set(player.fields) | {"rate", "gate", "swing", "hold"}
        player.set(**{k: v for k, v in want.items() if k in allowed}, slot=slot_key)

    def _key(self, note: int, velocity) -> bool:
        pl = self.sequencer.player
        if pl is None:
            return False
        if pl.kind == "HOLD" and not pl.takes(note):
            return False                       # above the break point: played as usual
        if velocity is None:
            pl.release(note)
        else:
            pl.press(note, velocity)
            if pl.kind == "ENDLESS" and pl.recording:
                return False                   # heard while recorded
        return True

    def _load(self, stored) -> None:
        stored = stored or {}
        saved = stored.get("player")
        if isinstance(saved, dict) and saved.get("kind"):
            from .players import make
            try:
                pl = make(saved["kind"], slot=saved.get("slot"))
                pl.load_dict(saved)
                self.use_player(pl)
            except (KeyError, ValueError, TypeError):
                log.info("project has a player this version does not know: %s", saved.get("kind"))
                self.use_player(None)
        elif self.player is not None:
            self.use_player(None)      # not the last project's
        unknown = self.sequencer.load_dict(stored)
        if unknown:
            log.info("project has tracks this app does not: %s", unknown)

    def _menu_items(self) -> list:
        app = self.app

        def toggle_flag(name, label):
            def flip():
                setattr(self, name, not getattr(self, name))
                app.toast(f"{label}: {'on' if getattr(self, name) else 'off'}")
                return True
            return flip

        def clear():
            if self.armed is not None:
                self.armed.clear()
                app.toast(f"Cleared {self.armed.name}")
            return True

        def bounce(stems):
            def go():
                if self.audio.bouncing:
                    app.toast("Already bouncing")
                    return True

                def done(result):
                    if isinstance(result, Exception):
                        app.toast(f"Bounce failed: {result}", 4.0)
                    else:
                        app.toast(f"Bounced {len(result)} file{'s' if len(result) != 1 else ''} to bounces/", 3.0)
                app.toast("Bouncing...", 30.0)
                self.bounce(stems=stems, background=True, done=done)
                return True
            return go

        def cycle_quantize():
            steps = (1.0, 0.75, 0.5, 0.0)
            q = self.sequencer.quantize
            nxt = steps[(min(range(len(steps)), key=lambda i: abs(steps[i] - q)) + 1) % len(steps)]
            self.sequencer.quantize = nxt
            app.toast(f"Recording snaps {nxt * 100:.0f}% to the steps")
            return True

        def quantize_track():
            if self.armed is not None:
                self.armed.quantize(1.0)
                app.toast(f"{self.armed.name} on the grid")
            return True

        def resample_into(key):
            def go():
                if self.audio.bouncing:
                    app.toast("Already bouncing")
                    return True
                try:
                    self.resample(key, chop="beats" if self.audio.params[f"{key}.mode"].value >= 0.5 else None)
                    app.toast(f"Resampled into {key}")
                except (OSError, ValueError, RuntimeError) as exc:
                    app.toast(f"Cannot resample: {exc}")
                return True
            return go

        def song_mode():
            self.set_song_mode(not self.sequencer.song_mode)
            app.toast("Song mode on" if self.sequencer.song_mode else
                      ("Song mode off" if self.sequencer.song else "The song is empty: add a part first"))
            return True

        items = [("Stop" if self.playing else "Play", lambda: self.toggle() or True)]
        items.append((f"Song mode: {'on' if self.sequencer.song_mode else 'off'}", song_mode))
        items.append(("Song: add the patterns shown", lambda: self.add_entry() or app.toast(
            f"Part {len(self.sequencer.song)} added") or True))
        if self.sequencer.tracks:
            items += [("Bounce song", bounce(False)), ("Bounce stems", bounce(True))]
            items += [(f"Resample into {s.key}", resample_into(s.key)) for s in self.audio.engine.slots
                      if s.module.id == "sampler"]

        def export_midi():
            try:
                path = self.export_midi()
            except (OSError, ValueError) as exc:
                app.toast(f"MIDI export failed: {exc}", 4.0)
            else:
                app.toast(f"Wrote {path.name} to bounces/", 3.0)
            return True

        def import_midi():
            from ...core.ui import FileBrowser

            def chosen(path):
                try:
                    made = self.import_midi(path)
                except (OSError, ValueError) as exc:
                    app.toast(f"Cannot import: {exc}", 4.0)
                else:
                    app.toast(f"{len(made)} track{'s' if len(made) != 1 else ''} from {Path(path).name}", 3.0)
            app.push(FileBrowser("MIDI file", exts={".mid", ".midi"}, on_pick=chosen))
            return True
        def import_song():
            from ...core.ui import FileBrowser

            def chosen(path):
                try:
                    made = self.import_tracker_song(path)
                except (OSError, ValueError, KeyError) as exc:
                    app.toast(f"Cannot import: {exc}", 4.0)
                else:
                    app.toast(f"{len(made)} tracks from the browser tracker", 3.0)
            app.push(FileBrowser("Browser tracker song", exts={".json"}, on_pick=chosen))
            return True
        if self.sequencer.tracks:
            items.append(("Export MIDI file", export_midi))
        items.append(("Import MIDI file", import_midi))
        items.append(("Import browser tracker song", import_song))
        from ..ui.packs import open_pack_menu_item, pack_folders  # here: the views import this package
        if pack_folders(app):
            items.append(open_pack_menu_item(app))

        def export_song():
            try:
                path = self.export_tracker_song()
            except (OSError, ValueError) as exc:
                app.toast(f"Cannot export: {exc}", 4.0)
            else:
                app.toast(f"Wrote {path.name} to bounces/: LOAD SONG in the browser tracker", 4.0)
            return True
        if self.sequencer.tracks:
            items.append(("Export song for the browser tracker", export_song))

        armed = self.armed
        if armed is not None:
            def move(fn, label):
                def go():
                    try:
                        fn()
                    except ValueError as exc:
                        app.toast(str(exc))
                        return True
                    app.toast(f"{armed.name}: {label}")
                    return True
                return go
            items += [(f"Pattern: reverse ({armed.name})", move(armed.reverse, "reversed")),
                      (f"Pattern: double ({armed.name})", move(armed.double, f"{armed.length * 2} steps")),
                      (f"Pattern: octave up ({armed.name})", move(lambda: armed.transpose(12), "an octave up")),
                      (f"Pattern: octave down ({armed.name})", move(lambda: armed.transpose(-12), "an octave down"))]

        def slice_steps(key):
            def go():
                try:
                    t = self.slice_to_track(key)
                except ValueError as exc:
                    app.toast(str(exc))
                    return True
                app.toast(f"{len([x for x in t.steps[:t.length] if x.on])} slices on {t.name} "
                          f"at {self.sequencer.transport.bpm:.1f} BPM")
                return True
            return go
        items += [(f"Slice to steps ({s.key})", slice_steps(s.key)) for s in self.audio.engine.slots
                  if s.module.id == "sampler" and s.key in self.audio.samples]
        def midi_channel():
            t = self.armed
            t.midi_channel = None if t.midi_channel == 16 else (t.midi_channel or 0) + 1
            app.toast(f"{t.name}: MIDI out " + (f"channel {t.midi_channel}" if t.midi_channel else "off"))
            return True

        def local():
            self.armed.local = not self.armed.local
            app.toast(f"{self.armed.name}: " + ("plays here too" if self.armed.local else "MIDI out only"))
            return True

        if self.armed is not None and self.audio.midi:
            ch = self.armed.midi_channel
            items.append((f"MIDI out: {self.armed.name} " + (f"ch {ch}" if ch else "off"), midi_channel))
            if ch:
                items.append((f"Play inside: {'on' if self.armed.local else 'off'}", local))
        if self.armed is not None:
            items.append((f"Clear track: {self.armed.name}", clear))
            items.append((f"Quantize track: {self.armed.name}", quantize_track))
        items.append((f"Recording quantize: {self.sequencer.quantize * 100:.0f}%", cycle_quantize))
        if self.audio.midi:
            items.append((f"Follow MIDI clock: {'on' if self.follow_midi else 'off'}",
                          toggle_flag("follow_midi", "Follow MIDI clock")))
            items.append((f"Send MIDI clock: {'on' if self.send_midi else 'off'}",
                          toggle_flag("send_midi", "Send MIDI clock")))
        return items

    def close(self) -> None:
        self._run = False
        if self.note_out:
            self.note_out.close()
        if self.playing:
            self.stop()
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)
