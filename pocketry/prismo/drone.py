"""The samples a drone plays, looked after for Prismo (service.py makes one):

    prismo.drone.load_sample("dr", "rain.wav", 2)      # SAMPLE 2 of the drone in slot "dr"
    prismo.drone.play("rain.wav")                      # into the first drone there is, or a new one

A project keeps them, by path.
"""
from __future__ import annotations

import ctypes as C
import logging

from ..audio.host.binding import Binding

log = logging.getLogger("pocketry.prismo")

MAGIC, STREAM_MARK = 7300.0, -7301.0  # see native/src/prismo/instruments.c
SAMPLES = 4


class Drone(Binding):
    modules = ("drone",)
    libraries = {"drone": "pk_prismo_instruments"}
    project_part = "drone_samples"

    def __init__(self, audio):
        super().__init__(audio)
        self.samples: dict = {}  # "<slot>:<n>" -> (path, root)
        self.streams: dict = {}  # "<slot>:<n>" -> the stream it plays, for those on disk
        audio.bind(self)

    def load_sample(self, slot_key: str, path, which: int = 1, root: int | None = None, stream: bool | None = None) -> int:
        """Give a drone a sound for its SAMPLE `which` (1-4) source. Its root
        note is `root`, else from its name ("C3", "_60"), else heard, else
        middle C. Sounds longer than Audio.STREAM_SECONDS (or any, with
        `stream`) play from disk, a few blocks in memory at a time, and may be
        hours long. Returns the root."""
        from ..audio.host import multisample as ms
        from ..audio.host.pitch import detect
        from ..audio.host.samples import load_sample
        if not 1 <= which <= SAMPLES:
            raise ValueError(f"which is 1 to {SAMPLES}")
        a = self.audio
        key, index = f"{slot_key}:{which}", a.engine.slot(slot_key).index

        def heard(sample) -> int:
            found = detect(sample)
            return found.nearest if found is not None else 60

        if root is None:
            root = ms.root_from_name(str(path))
        head = None
        if stream is None:
            head = load_sample(path, a.STREAM_SECONDS + 0.5)  # no more than that read to decide
            stream = head.truncated
        old = self.streams.pop(key, None)
        if stream:
            sid, _frames, rate = a.streams.open(path)
            if root is None:
                root = heard(head or load_sample(path, 10.0))
            buf = (C.c_float * 6)(MAGIC, float(which - 1), float(root), float(rate), STREAM_MARK, float(sid))
            try:
                a.engine.load_sample(index, buf, 6, float(rate))
            except Exception:
                a.streams.close(sid)
                raise
            self.streams[key] = sid
        else:
            sample = head if head is not None and not head.truncated else load_sample(path)
            if root is None:
                root = heard(sample)
            buf = (C.c_float * (4 + sample.frames))()
            buf[0], buf[1], buf[2], buf[3] = MAGIC, float(which - 1), float(root), float(sample.sample_rate)
            C.memmove(C.addressof(buf) + 16, sample.data, 4 * sample.frames)
            a.engine.load_sample(index, buf, 4 + sample.frames, float(sample.sample_rate))
        if old is not None:  # the drone has let go of it: load_sample returned
            a.streams.close(old)
        self.samples[key] = (str(path), int(root))
        return int(root)

    def play(self, path, slot: str | None = None, which: int = 1) -> str:
        """Any sound into a drone's SAMPLE `which` (the first drone's, or a new
        one's), and that source set to play it. Returns the drone's slot."""
        a = self.audio
        if slot is None:
            slot = next((s.key for s in a.engine.slots if s.module.id == "drone"), None)
        if slot is None:
            slot, n = "drone", 2
            while a.engine.has_slot(slot):
                slot, n = f"drone{n}", n + 1
            a.need("drone")
            a.add("drone", slot)
        self.load_sample(slot, path, which)
        a.params.set(f"{slot}.s{which}_type", 6 + which)
        if a.params[f"{slot}.s{which}_level"].value <= 0:
            a.params.set(f"{slot}.s{which}_level", 0.6)
        return slot

    def uses_for(self, path) -> list:
        return [(f"Into the drone (sample {k})", lambda k=k: f"in {self.play(path, which=k)}") for k in (1, 2)]

    # -- in projects ----------------------------------------------------------------
    def dump(self) -> dict:
        return {k: {"path": self.audio.app.relative(p), "root": r, "stream": k in self.streams}
                for k, (p, r) in self.samples.items()}

    def load(self, stored) -> None:
        for key, d in (stored or {}).items():
            slot, _, which = key.rpartition(":")
            try:
                self.load_sample(slot, self.audio.app.resolve(d["path"]), int(which), int(d["root"]), stream=d.get("stream"))
            except (OSError, ValueError, KeyError, EOFError) as exc:
                self.audio.app.toast(f"Missing drone sample for {slot}")
                log.warning("drone sample %s: %s", key, exc)
