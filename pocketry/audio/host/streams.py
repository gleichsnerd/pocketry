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

import hashlib
import logging
import os
import threading
import time
from pathlib import Path

from .samples import decode_to_raw

log = logging.getLogger(__name__)

PINNED_SECONDS = 2.0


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
        if out.exists() and meta.exists():
            rate = int(meta.read_text())
            return out, out.stat().st_size // 4, rate
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        frames, rate = decode_to_raw(path, tmp)
        os.replace(tmp, out)
        meta.write_text(str(rate))
        return out, frames, rate

    # -- streams ---------------------------------------------------------------------
    def open(self, path) -> tuple[int, int, int]:
        """Stream `path`: (stream number, frames, sample rate)."""
        raw, frames, rate = self.raw(path)
        with self._lock:
            if not self.open_streams:
                try:
                    self.engine.stream_pool(max(16, int(self.pool_mb * 1048576 / (4 * self.engine.STREAM_BLOCK))))
                except Exception:  # noqa: BLE001 -- the pool is already made: its size stands
                    pass
            sid = self.engine.stream_add(raw, frames, int(PINNED_SECONDS * rate))
            self.open_streams[sid] = {"path": str(path), "frames": frames, "rate": rate}
        self._start()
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
