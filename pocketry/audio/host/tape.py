"""The four-track tape: recording what you play, playing it back, editing.

    tape = Tape(audio, channel=0, minutes=6)     # after the instrument on that channel
    tape.record(track=0)                         # arm track 1 and roll
    ...
    tape.stop()
    tape.locate(0.0); tape.play()

The machine itself is the C module "tape" (native/src/effects/tape.c). Its
memory lives here: one anonymous memory map, four stereo tracks one after
another, so pages cost nothing until something is recorded on them (six
minutes of all four tracks is about 550 MB once full; give a handheld
fewer `minutes`). Edits (lift, drop, erase) work on that memory directly;
the tape is stopped first, as on the real thing.

Tape tricks: loop in/out and LOOP, break (`stop`), REVERSE, CHOP (a note
value repeated under the playhead, locked to the tempo) and two memos that
remember and bring back every control's value.
"""
from __future__ import annotations

import array
import ctypes as C
import math
import mmap
import time
import wave
from pathlib import Path

TRACKS = 4
STYLES = ("STUDIO", "VINTAGE", "PORTA", "DISC")


class Tape:
    def __init__(self, audio, channel=0, minutes: float = 6.0, key: str = "tape"):
        self.audio = audio
        self.engine = audio.engine
        if "tape" not in self.engine.modules:
            self.engine.load_plugin("pk_tape")
        self.sample_rate = self.engine.sample_rate
        self.frames = int(minutes * 60 * self.sample_rate)        # per track
        self._map = mmap.mmap(-1, TRACKS * self.frames * 2 * 4)  # zero pages, made on first touch
        self._data = (C.c_float * (TRACKS * self.frames * 2)).from_buffer(self._map)
        self.key = key
        self.slot = audio.add("tape", key, channel)
        self.engine.load_sample(self.engine.slot(key).index, self._data, TRACKS * self.frames * 2,
                                float(self.sample_rate))
        self.clipboard = None                                     # interleaved floats, after lift or copy
        self.memos: dict[int, dict] = {}
        self.selected = 0                                         # the track the screen works on
        self.version = 0                                          # bumped by every edit, for views

    # -- controls ----------------------------------------------------------------
    def _set(self, name: str, value: float) -> None:
        self.audio.params.set(f"{self.key}.{name}", value)

    def _get(self, name: str) -> float:
        return self.audio.params[f"{self.key}.{name}"].value

    @property
    def index(self) -> int:
        return self.engine.slot(self.key).index

    @property
    def position(self) -> float:
        """Where the tape is, in seconds."""
        return self.engine.readout(self.index, 0)

    @property
    def length(self) -> float:
        return self.frames / self.sample_rate

    @property
    def playing(self) -> bool:
        return self._get("playing") > 0.5

    def play(self) -> None:
        self._set("playing", 1)

    def stop(self) -> None:
        """Stop (and stop recording): the "break" trick."""
        self._set("record", 0)
        self._set("playing", 0)

    def record(self, track: int | None = None, on: bool = True) -> None:
        """Record onto a track (0-3) from the playhead, rolling the tape."""
        if track is not None:
            self._set("rec_track", track)
        self._set("record", 1 if on else 0)
        if on:
            self.play()

    def locate(self, seconds: float) -> None:
        self._set("goto", round(max(0.0, min(self.length, seconds)) * 1000.0))
        self._set("goto_n", (self._get("goto_n") + 1) % 1_000_000)

    def set_loop(self, start: float, end: float, on: bool = True) -> None:
        self._set("loop_in", round(start * 1000.0))
        self._set("loop_out", round(end * 1000.0))
        self._set("loop", 1 if on else 0)

    def set_speed(self, percent: float) -> None:
        self._set("speed", percent)

    def set_reverse(self, on: bool) -> None:
        self._set("reverse", 1 if on else 0)

    def set_style(self, style: str) -> None:
        self._set("style", STYLES.index(style.upper()))

    def chop(self, division: str | None) -> None:
        """Repeat this note value ("1/8" ...) under the playhead; None lets go."""
        from .native import DIVISIONS
        self._set("chop", DIVISIONS.index(division.upper()) if division else 0)

    def memo(self, n: int) -> None:
        """Remember every control's value (the memo tricks)."""
        self.memos[n] = {pid: v for pid, v in self.audio.params.to_dict().items()
                         if not pid.startswith(self.key + ".")}

    def recall(self, n: int) -> bool:
        saved = self.memos.get(n)
        if saved is None:
            return False
        self.audio.params.load_dict(saved)
        return True

    # -- the tape itself -------------------------------------------------------
    def _halt(self) -> None:
        """Stop the tape and wait until the audio thread has (edits need it still)."""
        self.stop()
        slot, param = self.index, 0   # PLAY
        deadline = time.time() + 0.2
        while self.engine.param_live(slot, param) > 0.5 and time.time() < deadline:
            time.sleep(0.005)

    def _range(self, track: int, start: float, end: float) -> tuple[int, int]:
        if not 0 <= track < TRACKS:
            raise ValueError(f"track {track}: there are {TRACKS}")
        a = max(0, min(self.frames, round(min(start, end) * self.sample_rate)))
        b = max(0, min(self.frames, round(max(start, end) * self.sample_rate)))
        base = track * self.frames
        return (base + a) * 2, (base + b) * 2

    def peaks(self, track: int, start: float, end: float, bins: int) -> list:
        """(low, high) pairs for `bins` slices of a track between two times
        (outside the tape: silence). Cheap enough for every frame."""
        out = [(0.0, 0.0)] * bins
        if end <= start or bins < 1:
            return out
        span = (end - start) / bins
        first = 0 if start >= 0 else min(bins, math.ceil(-start / span))
        last = min(bins, int((self.length - start) / span))
        if last <= first:
            return out
        a, b = self._range(track, start + first * span, start + last * span)
        n = (b - a)
        if n < 2:
            return out
        seg = (C.c_float * n).from_buffer(self._map, a * 4)
        res = (C.c_float * (2 * (last - first)))()
        from .native import engine_lib
        engine_lib().pk_peaks(seg, n, res, last - first)
        del seg
        out[first:last] = [(res[2 * i], res[2 * i + 1]) for i in range(last - first)]
        return out

    def read(self, track: int, start: float = 0.0, end: float | None = None) -> array.array:
        """A track's stereo frames (interleaved floats) between two times."""
        a, b = self._range(track, start, self.length if end is None else end)
        return array.array("f", bytes(memoryview(self._map)[a * 4:b * 4]))

    def write(self, track: int, at: float, frames) -> None:
        """Put interleaved stereo floats onto a track from `at` seconds."""
        data = array.array("f", frames)
        a, b = self._range(track, at, at + len(data) / 2 / self.sample_rate)
        memoryview(self._map)[a * 4:b * 4] = data.tobytes()[: (b - a) * 4]
        self.version += 1

    def put(self, sample, track: int, at: float | None = None) -> None:
        """Lay a (mono) Sample onto a track from `at` (default: the playhead),
        such as one from Audio.speak. The tape stops first."""
        self._halt()
        at = self.position if at is None else at
        n = min(sample.frames, max(0, int((self.length - at) * self.sample_rate)))
        mono = array.array("f", bytes(memoryview(sample.data).cast("B")[: n * 4]))
        stereo = array.array("f", bytes(8 * n))
        stereo[0::2] = mono
        stereo[1::2] = mono
        self.write(track, at, stereo)

    def erase(self, track: int, start: float, end: float) -> None:
        self._halt()
        a, b = self._range(track, start, end)
        memoryview(self._map)[a * 4:b * 4] = bytes((b - a) * 4)
        self.version += 1

    def lift(self, track: int, start: float, end: float) -> None:
        """Take a stretch off a track into the clipboard, leaving silence."""
        self._halt()
        self.clipboard = self.read(track, start, end)
        self.erase(track, start, end)

    def copy(self, track: int, start: float, end: float) -> None:
        self.clipboard = self.read(track, start, end)

    def drop(self, track: int, at: float | None = None) -> bool:
        """Put the clipboard onto a track at `at` (default: the playhead)."""
        if self.clipboard is None:
            return False
        self._halt()
        self.write(track, self.position if at is None else at, self.clipboard)
        return True

    def export(self, path, tracks=None, start: float = 0.0, end: float | None = None) -> Path:
        """Write tracks (default: all, mixed at their levels and pans) to a
        16-bit stereo WAV file."""
        tracks = list(range(TRACKS)) if tracks is None else list(tracks)
        end = self.length if end is None else end
        parts = []
        for t in tracks:
            lv, pan = self._get(f"level{t + 1}"), self._get(f"pan{t + 1}")
            mute = self._get(f"mute{t + 1}") > 0.5 and len(tracks) > 1
            parts.append((self.read(t, start, end), 0.0 if mute else lv * min(1.0, 1.0 - pan),
                          0.0 if mute else lv * min(1.0, 1.0 + pan)))
        n = len(parts[0][0]) if parts else 0
        pcm = array.array("h", bytes(2 * n))
        for i in range(0, n, 2):
            l = sum(d[i] * gl for d, gl, _ in parts) if len(tracks) > 1 else parts[0][0][i]
            r = sum(d[i + 1] * gr for d, _, gr in parts) if len(tracks) > 1 else parts[0][0][i + 1]
            pcm[i] = int(max(-1.0, min(1.0, l)) * 32767)
            pcm[i + 1] = int(max(-1.0, min(1.0, r)) * 32767)
        path = Path(path)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(int(self.sample_rate))
            w.writeframes(pcm.tobytes())
        return path

    def close(self) -> None:
        """Only once the slot is gone: the module points into this memory."""
        del self._data
        self._map.close()
