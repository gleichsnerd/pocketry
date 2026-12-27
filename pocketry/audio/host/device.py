"""Audio backends.

  native  the sound card's callback runs the engine directly in C, so audio
          never waits for Python. ALSA or PulseAudio on Linux, CoreAudio on
          macOS, WASAPI on Windows. This is the one to use.
  alsa    a Python thread writing to ALSA (Linux fallback)
  sdl     pygame.mixer (fallback anywhere pygame runs; about 80 ms latency)
  null    renders and discards in real time (headless runs, CI)

`open_backend("auto")` tries them in that order. `render_wav` renders offline.
"""
from __future__ import annotations

import ctypes as C
import os
import queue
import threading
import time
import wave

from .native import LIB_EXT, Engine, native_dir

SND_PCM_STREAM_PLAYBACK = 0
SND_PCM_FORMAT_S16_LE = 2
SND_PCM_ACCESS_RW_INTERLEAVED = 3


class Backend:
    name = "base"
    inputs = 0            # input channels open (only the native backend has any)
    channels = 2          # outputs rendered: main, then output pairs (only the native backend does more)
    device_channels = 2   # outputs the hardware has

    def __init__(self, engine: Engine, sample_rate: int, block: int):
        self.engine = engine
        self.sample_rate = sample_rate
        self.block = block
        self.load = 0.0   # fraction of the block period spent rendering
        self.xruns = 0
        self._run = False
        self._thread = None
        self._rec = None  # queue of bytes while recording
        self._paused = False
        self._render_lock = threading.Lock()

    def pause(self) -> None:
        """Stop calling the engine (play silence) until resume(). Returns once
        no render is in progress, so the engine can be used offline."""
        with self._render_lock:
            self._paused = True

    def resume(self) -> None:
        with self._render_lock:
            self._paused = False

    def start(self) -> None:
        self._run = True
        self._thread = threading.Thread(target=self._guarded, name=f"pk-audio-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._run = False
        if self._thread:
            self._thread.join(timeout=2.0)
        self.stop_recording()

    def _guarded(self) -> None:
        try:
            self._loop()
        except Exception:  # an audio thread must never die silently
            import logging
            logging.getLogger("pocketry").exception("audio thread crashed")

    def _loop(self) -> None:
        raise NotImplementedError

    def _render(self, buf) -> None:
        with self._render_lock:
            if self._paused:
                C.memset(buf, 0, C.sizeof(buf))
                return
            self._render_engine(buf)

    def _render_engine(self, buf) -> None:
        t0 = time.perf_counter()
        self.engine.render_s16(buf, self.block)
        frac = (time.perf_counter() - t0) / (self.block / self.sample_rate)
        self.load += (frac - self.load) * 0.1
        rec = self._rec
        if rec is not None:
            try:
                rec.put_nowait(bytes(buf))
            except queue.Full:
                pass

    # -- recording the output to a WAV file --------------------------------
    def start_recording(self, path) -> None:
        self.stop_recording()
        q = queue.Queue(maxsize=512)
        w = wave.open(str(path), "wb")
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(self.sample_rate)

        def writer():
            while True:
                chunk = q.get()
                if chunk is None:
                    break
                w.writeframesraw(chunk)
            w.close()

        t = threading.Thread(target=writer, name="pk-recorder", daemon=True)
        t.start()
        self._rec_thread = t
        self._rec = q

    def stop_recording(self) -> None:
        q, self._rec = self._rec, None
        if q is not None:
            q.put(None)
            self._rec_thread.join(timeout=5.0)

    @property
    def recording(self) -> bool:
        return self._rec is not None


def _try_realtime() -> None:
    """Ask for real-time scheduling on the calling thread; ignore refusal."""
    try:
        os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(40))
    except (AttributeError, PermissionError, OSError):
        pass


class NativeBackend(Backend):
    """The engine is called from the audio device's own thread, in C. Python
    only starts and stops it and reads a few numbers."""
    name = "native"
    _lib = None

    @classmethod
    def _load(cls):
        if cls._lib is None:
            path = native_dir() / f"libpk_audio{LIB_EXT}"
            if not path.exists():
                raise OSError(f"{path.name} is not built")
            lib = C.CDLL(str(path))
            vp, i16p = C.c_void_p, C.POINTER(C.c_int16)
            sigs = {"pk_audio_open": (vp, [vp, vp, C.c_int, C.c_int, C.c_int, C.c_int, C.c_char_p, C.c_char_p,
                                           C.c_char_p, C.c_int]),
                    "pk_audio_in_channels": (C.c_int, [vp]),
                    "pk_audio_device_channels": (C.c_int, [vp]),
                    "pk_audio_start": (C.c_int, [vp]), "pk_audio_stop": (None, [vp]),
                    "pk_audio_close": (None, [vp]), "pk_audio_load": (C.c_float, [vp]),
                    "pk_audio_callbacks": (C.c_uint, [vp]), "pk_audio_rate": (C.c_int, [vp]),
                    "pk_audio_trouble": (C.c_uint, [vp, C.c_int]), "pk_audio_period": (C.c_int, [vp]), "pk_audio_backend": (C.c_char_p, [vp]),
                    "pk_audio_tap": (None, [vp, C.c_int, C.c_int]),
                    "pk_audio_tap_read": (C.c_int, [vp, C.c_int, i16p, C.c_int]),
                    "pk_audio_tap_dropped": (C.c_uint, [vp, C.c_int])}
            for name, (res, args) in sigs.items():
                fn = getattr(lib, name)
                fn.restype, fn.argtypes = res, args
            cls._lib = lib
        return cls._lib

    def __init__(self, engine, sample_rate=48000, block=256, device_backend=None, device=None, channels=2,
                 inputs=0):
        self._h = None
        self.channels = int(channels)
        self.inputs = 0  # input channels actually opened
        self._rec_run = False
        self._taps = {}  # 0 output / 1 input -> its reader: lock, wave file, watchers, thread
        super().__init__(engine, sample_rate, block)
        lib = self._load()
        device_backend = device_backend or os.environ.get("PK_AUDIO_DEVICE_BACKEND") or None
        device = device or os.environ.get("PK_ALSA_DEVICE") or None
        if device and not device_backend:
            device_backend = "alsa"  # a device name only means something to ALSA
        err = C.create_string_buffer(256)
        render = C.cast(engine.lib.pk_engine_render_duplex, C.c_void_p)
        self._h = lib.pk_audio_open(render, engine._h, sample_rate, block, self.channels, int(inputs),
                                    device_backend.encode() if device_backend else None,
                                    device.encode() if device else None, err, len(err))
        if not self._h:
            raise OSError(err.value.decode() or "could not open an audio device")
        got = lib.pk_audio_rate(self._h)
        if got != sample_rate:
            lib.pk_audio_close(self._h)
            self._h = None
            raise OSError(f"device opened at {got} Hz, wanted {sample_rate}")
        self.device_backend = lib.pk_audio_backend(self._h).decode()
        self.device_channels = lib.pk_audio_device_channels(self._h)
        self.inputs = lib.pk_audio_in_channels(self._h)
        self.period = lib.pk_audio_period(self._h)

    @property
    def load(self) -> float:
        return self._lib.pk_audio_load(self._h) if self._h else 0.0

    @load.setter
    def load(self, value) -> None:
        pass  # measured in C

    def trouble(self) -> tuple:
        """(blocks that took longer to make than they last, calls more than two blocks late) since it opened."""
        return (self._lib.pk_audio_trouble(self._h, 0), self._lib.pk_audio_trouble(self._h, 1)) if self._h else (0, 0)

    @property
    def callbacks(self) -> int:
        return self._lib.pk_audio_callbacks(self._h) if self._h else 0

    def start(self) -> None:
        if self._lib.pk_audio_start(self._h) != 0:
            raise OSError("the audio device would not start")
        self._started = True

    def pause(self) -> None:
        if self._h and getattr(self, "_started", False):
            self._lib.pk_audio_stop(self._h)  # returns once the callback has finished

    def resume(self) -> None:
        if self._h and getattr(self, "_started", False):
            self._lib.pk_audio_start(self._h)

    def stop(self) -> None:
        self.stop_recording()
        self.stop_recording("input")
        for which in list(self._taps):  # watchers left behind
            self._taps[which]["watchers"].clear()
            self._release(which)
        if self._h:
            self._lib.pk_audio_stop(self._h)
            self._lib.pk_audio_close(self._h)
            self._h = None

    def start_recording(self, path, source: str = "output") -> None:
        """Write what is played ("output", the main pair) or what comes in
        ("input") to a WAV file until stop_recording."""
        which = 1 if source == "input" else 0
        if which == 1 and not self.inputs:
            raise OSError("this device has no input open")
        self.stop_recording(source)
        w = wave.open(str(path), "wb")
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(self.sample_rate)
        tap = self._tap(which)
        with tap["lock"]:
            tap["wave"] = w
        if which == 0:
            self._rec_run, self._rec = True, True

    def stop_recording(self, source: str = "output") -> None:
        which = 1 if source == "input" else 0
        tap = self._taps.get(which)
        if tap is None or tap["wave"] is None:
            return
        with tap["lock"]:
            self._drain(which, tap)
            w, tap["wave"] = tap["wave"], None
        w.close()
        self._release(which)
        if which == 0:
            self._rec_run, self._rec = False, None

    def recording_input(self) -> bool:
        tap = self._taps.get(1)
        return bool(tap and tap["wave"] is not None)

    def watch_input(self, fn) -> None:
        """Call fn(frames) with each batch of what comes in, as interleaved
        stereo int16 bytes, from a reader thread (every 15 ms or so), until
        unwatch_input. Works alongside recording the input."""
        if not self.inputs:
            raise OSError("this device has no input open")
        tap = self._tap(1)
        with tap["lock"]:
            tap["watchers"].append(fn)

    def unwatch_input(self, fn) -> None:
        tap = self._taps.get(1)
        if tap is None:
            return
        with tap["lock"]:
            if fn in tap["watchers"]:
                tap["watchers"].remove(fn)
        self._release(1)

    # -- the taps: one reader thread each while anything uses them ----------
    def _drain(self, which, tap) -> None:
        lib, h, buf = self._lib, self._h, tap["buf"]
        while True:
            n = lib.pk_audio_tap_read(h, which, buf, len(buf) // 2)
            if n <= 0:
                return
            data = bytes(buf)[: n * 4]
            if tap["wave"] is not None:
                tap["wave"].writeframesraw(data)
            for fn in list(tap["watchers"]):
                fn(data)

    def _tap(self, which):
        tap = self._taps.get(which)
        if tap is not None:
            return tap
        tap = {"lock": threading.Lock(), "wave": None, "watchers": [], "run": True,
               "buf": (C.c_int16 * (8192 * 2))()}

        def reader() -> None:
            while tap["run"]:
                with tap["lock"]:
                    self._drain(which, tap)
                time.sleep(0.015)

        self._lib.pk_audio_tap(self._h, which, 1)
        tap["thread"] = threading.Thread(target=reader, name=f"pk-tap-{which}", daemon=True)
        self._taps[which] = tap
        tap["thread"].start()
        return tap

    def _release(self, which) -> None:
        """Stop a tap's reader once nothing uses it."""
        tap = self._taps.get(which)
        if tap is None or tap["wave"] is not None or tap["watchers"]:
            return
        del self._taps[which]
        tap["run"] = False
        tap["thread"].join(timeout=5.0)
        if self._h:
            self._lib.pk_audio_tap(self._h, which, 0)


class AlsaBackend(Backend):
    name = "alsa"

    def __init__(self, engine, sample_rate=48000, block=256, device=None, latency_ms=None):
        super().__init__(engine, sample_rate, block)
        self.device = device or os.environ.get("PK_ALSA_DEVICE", "default")
        latency_ms = latency_ms or int(os.environ.get("PK_LATENCY_MS", "24"))
        a = C.CDLL("libasound.so.2")
        a.snd_pcm_open.argtypes = [C.POINTER(C.c_void_p), C.c_char_p, C.c_int, C.c_int]
        a.snd_pcm_set_params.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_int, C.c_uint]
        a.snd_pcm_writei.argtypes = [C.c_void_p, C.c_void_p, C.c_ulong]
        a.snd_pcm_writei.restype = C.c_long
        a.snd_pcm_recover.argtypes = [C.c_void_p, C.c_int, C.c_int]
        a.snd_pcm_close.argtypes = [C.c_void_p]
        a.snd_pcm_drop.argtypes = [C.c_void_p]
        a.snd_strerror.argtypes = [C.c_int]
        a.snd_strerror.restype = C.c_char_p
        self._a = a
        self._pcm = C.c_void_p()
        err = a.snd_pcm_open(C.byref(self._pcm), self.device.encode(), SND_PCM_STREAM_PLAYBACK, 0)
        if err < 0:
            raise OSError(f"snd_pcm_open({self.device}): {a.snd_strerror(err).decode()}")
        err = a.snd_pcm_set_params(self._pcm, SND_PCM_FORMAT_S16_LE, SND_PCM_ACCESS_RW_INTERLEAVED,
                                   2, sample_rate, 1, latency_ms * 1000)
        if err < 0:
            a.snd_pcm_close(self._pcm)
            raise OSError(f"snd_pcm_set_params: {a.snd_strerror(err).decode()}")

    def _loop(self) -> None:
        _try_realtime()
        buf = (C.c_int16 * (self.block * 2))()
        a, pcm = self._a, self._pcm
        while self._run:
            self._render(buf)
            done = 0
            while done < self.block and self._run:
                n = a.snd_pcm_writei(pcm, C.byref(buf, done * 4), self.block - done)
                if n < 0:
                    self.xruns += 1
                    if a.snd_pcm_recover(pcm, int(n), 1) < 0:
                        self._run = False
                    break
                done += n

    def stop(self) -> None:
        super().stop()
        if self._pcm:
            self._a.snd_pcm_drop(self._pcm)
            self._a.snd_pcm_close(self._pcm)
            self._pcm = C.c_void_p()


class SdlBackend(Backend):
    """Good enough for building UIs and tuning sounds on a desktop.
    Latency is around 80 ms, so judge playability on the device."""
    name = "sdl"

    def __init__(self, engine, sample_rate=48000, block=1024):
        super().__init__(engine, sample_rate, block)
        import pygame
        if pygame.mixer.get_init():
            pygame.mixer.quit()
        pygame.mixer.init(frequency=sample_rate, size=-16, channels=2, buffer=1024)
        got = pygame.mixer.get_init()
        if not got or got[0] != sample_rate or got[2] != 2:
            raise OSError(f"mixer opened as {got}, wanted {sample_rate} Hz stereo")
        self._pg = pygame
        self._chan = pygame.mixer.Channel(0)

    def _loop(self) -> None:
        buf = (C.c_int16 * (self.block * 2))()
        pg, ch = self._pg, self._chan
        while self._run:
            if ch.get_queue() is None:
                self._render(buf)
                snd = pg.mixer.Sound(buffer=bytes(buf))
                if ch.get_busy():
                    ch.queue(snd)
                else:
                    ch.play(snd)
            else:
                time.sleep(0.002)

    def stop(self) -> None:
        super().stop()
        try:
            self._chan.stop()
        except Exception:
            pass


class NullBackend(Backend):
    name = "null"

    def _loop(self) -> None:
        buf = (C.c_int16 * (self.block * 2))()
        period = self.block / self.sample_rate
        nxt = time.perf_counter()
        while self._run:
            self._render(buf)
            nxt += period
            delay = nxt - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                nxt = time.perf_counter()


def open_backend(engine: Engine, kind: str = "auto", sample_rate: int = 48000, block: int = 256,
                 channels: int = 2, inputs: int = 0) -> Backend:
    """`channels` above 2 needs the native backend; the others play the main
    pair, and the engine folds every output pair into it."""
    kind = os.environ.get("PK_AUDIO", kind)
    errors = []
    order = [kind] if kind != "auto" else ["native", "alsa", "sdl", "null"]
    for k in order:
        try:
            if k == "native":
                return NativeBackend(engine, sample_rate, block, channels=channels, inputs=inputs)
            if k == "alsa":
                return AlsaBackend(engine, sample_rate, block)
            if k == "sdl":
                return SdlBackend(engine, sample_rate, max(block, 1024))
            if k == "null":
                return NullBackend(engine, sample_rate, block)
            raise ValueError(f"unknown backend '{k}'")
        except Exception as exc:
            errors.append(f"{k}: {exc}")
    raise OSError("no audio backend available: " + "; ".join(errors))


def render_wav(engine: Engine, path, seconds: float, block: int = 256) -> None:
    """Render offline, faster than real time. Useful for tests and bounces."""
    buf = (C.c_int16 * (block * 2))()
    total = int(seconds * engine.sample_rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(engine.sample_rate)
        done = 0
        while done < total:
            n = min(block, total - done)
            engine.render_s16(buf, n)
            w.writeframesraw(bytes(buf)[: n * 4])
            done += n
