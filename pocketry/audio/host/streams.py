"""Streams: long samples played from disk, a few blocks in memory at a time.

    st = audio.streams                        # made by Audio when first used
    sid, frames, rate = st.open("field recording.flac")
    ...                                       # hand sid to a module (see pk_host in pocketry.h)
    st.close(sid)

A sound is decoded once, a piece at a time, into a file of raw floats in
the user folder's cache (named for the file's path, size and time, so the
next load reads nothing but that), then added to the engine's stream pool:
its first seconds pinned in memory so it starts at once, the rest read by a
loader thread as the audio thread asks, two blocks ahead of every reader.
Memory is the pool (32 MB by default, `pool_mb` before the first stream)
plus the pinned starts, whatever the sounds' lengths.
"""
from __future__ import annotations

import ctypes as C
import hashlib
import logging
import mmap
import os
import threading
import time
from pathlib import Path

from .samples import decode_to_raw

log = logging.getLogger(__name__)

PINNED_SECONDS = 2.0


class StreamedSample:
    """A sound kept on disk, standing in for a Sample: the same frames,
    sample_rate, seconds and peaks(), and `data` read through the operating
    system's page cache (a memory map of the raw file), so whatever reads it
    (an overview, a chop, root finding) never brings it all into memory."""

    streamed = True
    channels = 1
    truncated = False

    def __init__(self, raw_path, frames: int, sample_rate: int, path: str = ""):
        self.raw_path, self.frames, self.sample_rate, self.path = Path(raw_path), int(frames), int(sample_rate), str(path)
        self._map = None
        self._data = None

    @property
    def seconds(self) -> float:
        return self.frames / self.sample_rate if self.sample_rate else 0.0

    @property
    def data(self):
        if self._data is None:
            with open(self.raw_path, "rb") as f:
                self._map = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY)  # pages in as read, never written
            self._data = (C.c_float * self.frames).from_buffer(self._map)
        return self._data

    def close(self) -> None:
        """Let go of the file (Windows won't delete a mapped one)."""
        self._data = None
        if self._map is not None:
            try:
                self._map.close()
            except BufferError:  # something still holds the data: the map goes when it does
                pass
            self._map = None

    def peaks(self, bins: int) -> list[tuple[float, float]]:
        from .native import engine_lib
        out = (C.c_float * (bins * 2))()
        engine_lib().pk_peaks(self.data, self.frames, out, bins)
        return [(out[2 * i], out[2 * i + 1]) for i in range(bins)]


class Streams:
    def __init__(self, engine, cache_dir, pool_mb: float = 32.0):
        self.engine = engine
        self.cache_dir = Path(cache_dir)
        self.pool_mb = pool_mb
        self.open_streams: dict[int, dict] = {}
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # -- the raw files ---------------------------------------------------------------
    def cache_path(self, path) -> Path:
        p = Path(path).resolve()
        st = p.stat()
        key = hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:20]
        return self.cache_dir / f"{key}.f32"

    def raw(self, path) -> tuple[Path, int, int]:
        """The decoded file for `path` (made if it isn't there): (raw path, frames, rate)."""
        out = self.cache_path(path)
        meta = out.with_suffix(".rate")
        try:
            rate, frames = int(meta.read_text()), out.stat().st_size // 4
            if rate > 0 and frames > 0:
                return out, frames, rate
        except (OSError, ValueError):
            pass                                  # not there, or cut short as it was written: made again
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        try:
            frames, rate = decode_to_raw(path, tmp)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        os.replace(tmp, out)
        meta.write_text(str(rate))
        return out, frames, rate

    def sample(self, path) -> StreamedSample:
        """`path` decoded into the cache (once) and stood in for by a StreamedSample."""
        raw, frames, rate = self.raw(path)
        return StreamedSample(raw, frames, rate, str(path))

    def joined(self, samples: list) -> tuple[Path, int]:
        """One raw file holding `samples` (StreamedSamples) end to end, in the
        cache: a multisample's zones as one stream. (path, frames)"""
        key = hashlib.sha1("|".join(f"{s.raw_path}:{s.frames}" for s in samples).encode()).hexdigest()[:20]
        out = self.cache_dir / f"joined-{key}.f32"
        frames = sum(s.frames for s in samples)
        if not (out.exists() and out.stat().st_size == 4 * frames):
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".part")
            with open(tmp, "wb") as f:
                for s in samples:
                    with open(s.raw_path, "rb") as src:
                        while chunk := src.read(1 << 20):
                            f.write(chunk)
            os.replace(tmp, out)
        return out, frames

    def add_raw(self, raw, frames: int, rate: int, pinned_seconds: float = PINNED_SECONDS) -> int:
        """Stream a raw file already in the cache (see joined)."""
        with self._lock:
            if not self.open_streams:
                try:
                    self.engine.stream_pool(max(16, int(self.pool_mb * 1048576 / (4 * self.engine.STREAM_BLOCK))))
                except Exception:  # noqa: BLE001 -- the pool is already made: its size stands
                    pass
            sid = self.engine.stream_add(raw, frames, int(pinned_seconds * rate))
            self.open_streams[sid] = {"path": str(raw), "frames": frames, "rate": rate}
        self._start()
        return sid

    # -- streams ---------------------------------------------------------------------
    def open(self, path) -> tuple[int, int, int]:
        """Stream `path`: (stream number, frames, sample rate)."""
        raw, frames, rate = self.raw(path)
        sid = self.add_raw(raw, frames, rate)
        self.open_streams[sid]["path"] = str(path)
        log.info("streaming %s (%.0f s) as %d", path, frames / rate, sid)
        return sid, frames, rate

    def close(self, sid: int) -> None:
        with self._lock:
            if self.open_streams.pop(sid, None) is not None:
                self.engine.stream_remove(sid)

    def stats(self) -> dict:
        return {**self.engine.stream_stats(), "streams": len(self.open_streams)}

    # -- the loader ------------------------------------------------------------------
    def service(self, budget: int = 64) -> int:
        """Read what the audio thread asked for (the loader thread does this on its own)."""
        return self.engine.stream_service(budget)

    def _start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="pocketry-streams", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            n = self.engine.stream_service(64)  # the GIL is let go while it reads
            if not n:
                time.sleep(0.003)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
