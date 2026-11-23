"""Musical time on the engine's frame clock.

The engine counts frames rendered; a Transport maps beats onto those frames
through an anchor (this beat happens at this frame) and a tempo. Anything
scheduled in beats becomes an exact frame, so timing does not depend on how
promptly Python gets round to scheduling it, only that it does so before
the frame is rendered.
"""
from __future__ import annotations

import threading


class Transport:
    """Tempo, play/stop and the beat <-> frame mapping.

    `latency` is how many frames the engine renders ahead of what is being
    heard (the audio device's buffer); `position()` subtracts it so a
    playhead on screen matches the sound.
    """

    def __init__(self, engine, bpm: float = 120.0, latency: int = 0):
        self.engine = engine
        self.sample_rate = engine.sample_rate
        self.bpm = float(bpm)
        self.latency = int(latency)
        self.playing = False
        self._anchor_frame = 0
        self._anchor_beat = 0.0
        self._stopped_at = 0.0
        self._lock = threading.RLock()

    # -- the mapping ---------------------------------------------------------
    @property
    def frames_per_beat(self) -> float:
        return self.sample_rate * 60.0 / self.bpm

    def frame_at(self, beat: float) -> int:
        with self._lock:
            return int(round(self._anchor_frame + (beat - self._anchor_beat) * self.frames_per_beat))

    def beat_at(self, frame: float) -> float:
        with self._lock:
            return self._anchor_beat + (frame - self._anchor_frame) / self.frames_per_beat

    def position(self) -> float:
        """The beat being heard now (or where it stopped)."""
        if not self.playing:
            return self._stopped_at
        return max(0.0, self.beat_at(self.engine.frames - self.latency))

    # -- control -------------------------------------------------------------
    def start(self, at_frame: int | None = None, beat: float = 0.0) -> int:
        """Start (or restart) with `beat` at `at_frame`, by default a little
        after the engine's current frame so the first step is not late."""
        with self._lock:
            self._anchor_frame = int(at_frame if at_frame is not None else self.engine.frames + 1024)
            self._anchor_beat = float(beat)
            self.playing = True
            self._tell_engine()
            return self._anchor_frame

    def stop(self) -> None:
        with self._lock:
            if self.playing:
                self._stopped_at = self.position()
            self.playing = False

    def set_bpm(self, bpm: float, at_frame: int | None = None) -> None:
        """Change tempo from `at_frame` on (default: now). Time before it is
        unchanged, so the beat stays continuous across the change."""
        bpm = min(300.0, max(20.0, float(bpm)))
        with self._lock:
            frame = self.engine.frames if at_frame is None else at_frame
            self._anchor_beat = self.beat_at(frame)
            self._anchor_frame = int(frame)
            self.bpm = bpm
            self._tell_engine()

    def _tell_engine(self) -> None:
        """Synced LFOs and delays in the engine follow the same beat."""
        set_tempo = getattr(self.engine, "set_tempo", None)
        if set_tempo is not None:
            set_tempo(self.bpm, max(0, self._anchor_frame), self._anchor_beat)
