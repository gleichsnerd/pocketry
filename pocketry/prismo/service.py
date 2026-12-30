"""Prismo in a Pocketry app.

    audio = Audio(app)
    prismo = Prismo(audio)                          # before anything's added
    audio.load_plugin("pk_prism")
    audio.add("prism", "pad")

It looks after what a Prism slot holds besides its controls: a sample for
any of its three oscillators, the noise's sample, drawn LFO shapes and the
impulse responses of its CONVOLVE effects (native/src/prismo/prism.c).

    prismo.load_sample("pad", "b", "~/Wurli")        # a folder: a multisample
    prismo.load_sample("pad", "c", "choir.wav")      # one file: all the keys
    prismo.load_noise("pad", "vinyl.wav")
    prismo.set_lfo_shape("pad", 3, [0, 1, 0.2, -1])  # LFO 3's DRAWN shape
    prismo.load_impulse("pad", "hall.wav", fx=2)     # effect 2's impulse response

An oscillator plays its sample once its TYPE is SAMPLE (and the noise
its sample once NOISE TYPE is SAMPLE); a sample longer than the streaming
threshold, or a multisample past 16 MB, plays from disk. A project keeps
all of it (by path), and so do presets saved from the slot. The device
profile's "prism" part sets the limits a handheld needs:

    {"prism": {"threads": 3, "max_unison": 16, "max_ir_seconds": 2.0}}

THREADS is how many worker threads each Prism may play its voices on
beside the audio thread (Pocketry Check finds the best for the device);
left out, it's one less than the cores, up to three.
"""
from __future__ import annotations

import ctypes as C
import hashlib
import os
import time
from pathlib import Path

from ..audio.host.binding import Binding
from .drone import Drone
from .recorded import place32

MAGIC_COMMIT, MAGIC_LATER = 7196.0, {"a": 7197.0, "b": 7198.0, "c": 7199.0}
MAGIC_SAMPLE, MAGIC_NOISE, MAGIC_LFO, MAGIC_IR, MAGIC_LIMITS = 7191.0, 7192.0, 7193.0, 7194.0, 7195.0
MAGIC_NOISE_SIDE = 7201.0
MAGIC_SIDE = 7200.0
MAGIC_BUILTIN = 7202.0
MAGIC_MORPH = {"a": 7203.0, "b": 7204.0, "c": 7205.0}
OSCS = ("a", "b", "c")
PIN_SECONDS = 0.5
PROBLEMS = (OSError, ValueError, KeyError, EOFError, TypeError, AttributeError, RuntimeError)  # of one part of a project: the rest loads
READ_PENDING = 25  # PRISMO_READ_PENDING: wavetables still being made


def limits(profile: dict) -> tuple[int, float, int]:
    """(most unison voices, longest impulse response in seconds, worker threads) for this device."""
    p = (profile or {}).get("prism", {})
    auto = max(0, min(3, (os.cpu_count() or 1) - 1))
    return int(p.get("max_unison", 16)), float(p.get("max_ir_seconds", 12.0)), int(p.get("threads", auto))


def side_of(path, frames: int):
    """(left - right) / 2 of a stereo file, `frames` floats, or None for a mono one (or one that
    reads to another length): what a mixed-down sample lost, for Prism to put back."""
    from ..audio.host.native import engine_lib
    from ..audio.host.samples import load_sample
    try:
        st = load_sample(path, stereo=True)
    except (ValueError, OSError):
        return None
    if st.channels != 2 or st.frames != frames:
        return None
    out = (C.c_float * frames)()
    engine_lib().pk_f32_to_side_f32(st.data, frames, out)
    return out


# Prismo Instruments, all in one library. The drone has samples to look after: see drone.py
INSTRUMENTS = ("harp", "string", "bowed", "gurdy", "brass", "carnyx", "shawm", "pipes", "tube", "positive", "organ", "struck",
               "field", "forge", "moo", "goose", "frogs", "vocoder", "fm", "chip", "digital")


class Prismo(Binding):
    """Looks after every Prism in an Audio, and Prismo's convolution. `drone`
    looks after the drones' samples."""

    modules = ("prism", "prismo_convolve")
    libraries = {m: "pk_prismo_instruments" for m in INSTRUMENTS}
    project_part = "prism"
    whole_presets = ("prism",)
    presets = Path(__file__).resolve().parent / "presets"

    def __init__(self, audio):
        super().__init__(audio)  # held: slot -> {"samples": {osc: [zone dicts]}, "noise": path, "lfo": {n: points}, "irs": {n: path}}
        self.live: dict = {}     # (slot, osc) -> the Zones playing, their samples held (streamed ones map files)
        audio.bind(self)
        self.drone = Drone(audio)
        audio.synth = "prism"
        audio.app.provide("prismo", self)

    def _slot(self, slot_key: str, kind: str = "prism"):
        slot = self.audio.engine.slot(slot_key)
        if slot.module.id != kind:
            raise ValueError(f"{slot_key} is a {slot.module.id} slot, not {kind}")
        return slot

    def added(self, slot) -> None:
        if slot.module.id == "prism":
            self.apply_limits(slot.key)

    def held_samples(self) -> list:
        return [z.sample for zones in self.live.values() for z in zones]

    # -- an oscillator's wavetable (Audio.load_wavetable) ---------------------------
    def send_wavetable(self, slot, osc: str, buf, count: int, rate: float) -> None:
        """Made ready off to the side while the old table plays on, then swapped in."""
        buf[0] = MAGIC_LATER[osc]
        self._send_beside(slot, buf, count, rate)

    def send_morph(self, slot, osc: str, buf, count: int, rate: float) -> None:
        """The table an oscillator's MORPH goes to, made ready in the same way. `buf`: as for a wavetable, two
        floats and then the frames, the second how long each is."""
        buf[0] = MAGIC_MORPH[osc]
        self._send_beside(slot, buf, count, rate)

    def clear_morph(self, slot, osc: str) -> None:
        """No table to go to: MORPH does nothing."""
        self.audio.engine.load_sample(slot.index, (C.c_float * 2)(MAGIC_MORPH[osc], 0.0), 2, float(self.audio.engine.sample_rate))

    def _send_beside(self, slot, buf, count: int, rate: float) -> None:
        engine = self.audio.engine
        engine.load_sample(slot.index, buf, count, rate)
        deadline = time.monotonic() + 30.0
        while engine.readout(slot.index, READ_PENDING) > 0 and time.monotonic() < deadline:
            time.sleep(0.002)
        engine.load_sample(slot.index, (C.c_float * 2)(MAGIC_COMMIT, 0.0), 2, rate)

    def clear_wavetable(self, slot, osc: str) -> None:
        """The oscillator's built-in table again."""
        self.audio.engine.load_sample(slot.index, (C.c_float * 2)(MAGIC_BUILTIN, float(OSCS.index(osc))), 2,
                                      float(self.audio.engine.sample_rate))

    def _part(self, slot_key: str) -> dict:
        return self.held.setdefault(slot_key, {})

    def apply_limits(self, slot_key: str) -> None:
        uni, ir, threads = limits(self.audio.profile)
        buf = (C.c_float * 4)(MAGIC_LIMITS, float(uni), float(ir), float(threads))
        self.audio.engine.load_sample(self._slot(slot_key).index, buf, 4, float(self.audio.engine.sample_rate))

    # -- an oscillator's sample -----------------------------------------------------
    def load_sample(self, slot_key: str, osc: str, files, roots: dict | None = None, zones: list | None = None) -> list:
        """Give oscillator `osc` a sample: one file (it spans every key), a folder
        or list of files (a multisample, mapped as load_multisample maps them),
        or `zones` (multisample Zones, as made before). None clears it."""
        from ..audio.host import multisample as ms
        from ..audio.host.pitch import detect
        from ..audio.host.samples import load_sample
        a = self.audio
        if osc not in OSCS:
            raise ValueError('osc is "a", "b" or "c"')
        slot = self._slot(slot_key)
        key = f"{slot_key}:{osc}"
        if files is None and zones is None:
            buf = (C.c_float * 3)(MAGIC_SAMPLE, float(OSCS.index(osc)), 0.0)
            a.engine.load_sample(slot.index, buf, 3, float(a.engine.sample_rate))
            for k in (key, key + ":side"):
                old = a._sample_streams.pop(k, None)
                if old is not None:
                    a.streams.close(old)
            self._part(slot_key).get("samples", {}).pop(osc, None)
            self.live.pop((slot_key, osc), None)
            return []
        if zones is None:
            single = isinstance(files, (str, Path)) and Path(files).expanduser().is_file()
            paths = [str(Path(files).expanduser())] if single else (
                ms.files_in(Path(files).expanduser()) if isinstance(files, (str, Path)) else [str(p) for p in files])
            if not paths:
                raise ValueError("no sounds")
            if len(paths) > ms.MAX_ZONES:
                raise ValueError(f"at most {ms.MAX_ZONES} sounds")
            big = sum(Path(p).stat().st_size for p in paths) > a.MULTI_STREAM_BYTES
            zones = []
            for p in paths:
                sample = None
                if not big and len(paths) == 1:
                    head = load_sample(p, a.STREAM_SECONDS + 0.5)
                    big = head.truncated
                    sample = None if big else head
                if sample is None:
                    sample = a.streams.sample(p) if big else load_sample(p)
                root = (roots or {}).get(str(p))
                if root is None:
                    root = ms.root_from_name(str(p))
                if root is None:
                    found = detect(sample) if not getattr(sample, "streamed", False) else None
                    root = found.nearest if found is not None else 60
                zones.append(ms.Zone(str(p), int(root), sample=sample))
            zones = ms.map_zones(zones) if len(zones) > 1 else [ms.Zone(zones[0].path, zones[0].root, 0, 127, 0.0, 1.0,
                                                                          sample=zones[0].sample)]
        else:
            big = sum(Path(z.path).stat().st_size for z in zones if z.sample is None) > a.MULTI_STREAM_BYTES
            zones = [z if z.sample is not None else ms.Zone(z.path, z.root, z.lo, z.hi, z.vlo, z.vhi,
                                                             sample=a.streams.sample(z.path) if big else load_sample(z.path))
                     for z in zones]
        old = a._sample_streams.get(key)       # kept, and still playing, if this one can't be loaded
        n = 3 + 8 * len(zones)
        streamed = all(getattr(z.sample, "streamed", False) for z in zones)
        if streamed:
            raw, frames = a.streams.joined([z.sample for z in zones])
            sid = a.streams.add_raw(raw, frames, int(a.engine.sample_rate), pinned_seconds=0.0)
            total = n + 2
        else:
            zones = [z if not getattr(z.sample, "streamed", False) else
                     ms.Zone(z.path, z.root, z.lo, z.hi, z.vlo, z.vhi, sample=load_sample(z.path)) for z in zones]
            total = n + sum(z.sample.frames for z in zones)
        buf = (C.c_float * total)()
        buf[0], buf[1], buf[2] = MAGIC_SAMPLE, float(OSCS.index(osc)), float(len(zones))
        at = 0
        for k, z in enumerate(zones):
            s = z.sample
            buf[3 + 8 * k:3 + 8 * (k + 1)] = [float(z.root), float(z.lo), float(z.hi), float(z.vlo), float(z.vhi),
                                              float(place32(at)), float(place32(s.frames)), float(s.sample_rate)]
            if streamed:
                a.engine.stream_pin(sid, at, int(PIN_SECONDS * s.sample_rate))
            else:
                C.memmove(C.addressof(buf) + 4 * (n + at), s.data, 4 * s.frames)
            at += s.frames
        if streamed:
            buf[n], buf[n + 1] = -7301.0, float(sid)
        try:
            a.engine.load_sample(slot.index, buf, total, float(a.engine.sample_rate))
        except Exception:
            if streamed:
                a.streams.close(sid)
            raise
        a._sample_streams.pop(key, None)
        if streamed:
            a._sample_streams[key] = sid
        if old is not None:
            a.streams.close(old)
        self._load_side(slot, osc, key, zones, streamed)
        self._part(slot_key).setdefault("samples", {})[osc] = [z.to_dict() for z in zones]
        self.live[(slot_key, osc)] = zones
        return zones

    def _load_side(self, slot, osc: str, key: str, zones: list, streamed: bool) -> None:
        """Stereo recordings keep their width: the sample went in mixed down (the middle), and what
        that lost goes in beside it (load_sample 7200), held or streamed as the sample is. A device
        short of memory turns it off in its profile ("prism": {"stereo_samples": false})."""
        a = self.audio
        old = a._sample_streams.pop(key + ":side", None)
        try:
            if not (a.profile or {}).get("prism", {}).get("stereo_samples", True):
                return
            w = float(OSCS.index(osc))
            total = sum(z.sample.frames for z in zones)
            if streamed:
                tag = hashlib.sha1("|".join(f"{z.sample.raw_path}:{z.sample.frames}" for z in zones).encode()).hexdigest()[:20]
                out = a.streams.cache_dir / f"side-{tag}.f32"
                none = out.with_suffix(".mono")
                if none.exists():
                    return
                if not (out.exists() and out.stat().st_size == 4 * total):
                    tmp, any_side = out.with_suffix(".part"), False
                    with open(tmp, "wb") as f:
                        for z in zones:
                            side = side_of(z.path, z.sample.frames)
                            any_side |= side is not None
                            f.write(bytes(side) if side is not None else bytes(4 * z.sample.frames))
                    if not any_side:
                        os.remove(tmp)
                        none.write_text("")
                        return
                    os.replace(tmp, out)
                sid = a.streams.add_raw(out, total, int(a.engine.sample_rate), pinned_seconds=0.0)
                at = 0
                for z in zones:
                    a.engine.stream_pin(sid, at, int(PIN_SECONDS * z.sample.sample_rate))
                    at += z.sample.frames
                try:
                    a.engine.load_sample(slot.index, (C.c_float * 4)(MAGIC_SIDE, w, -7301.0, float(sid)), 4,
                                         float(a.engine.sample_rate))
                except Exception:
                    a.streams.close(sid)
                    raise
                a._sample_streams[key + ":side"] = sid
                return
            sides = [side_of(z.path, z.sample.frames) if getattr(z.sample, "channels", 1) == 2 else None for z in zones]
            if all(x is None for x in sides):
                return
            buf = (C.c_float * (2 + total))()
            buf[0], buf[1] = MAGIC_SIDE, w
            at = 0
            for z, side in zip(zones, sides):
                if side is not None:
                    C.memmove(C.addressof(buf) + 4 * (2 + at), side, 4 * z.sample.frames)
                at += z.sample.frames
            a.engine.load_sample(slot.index, buf, 2 + total, float(a.engine.sample_rate))
        except Exception:  # noqa: BLE001 -- the sample still plays, in the middle
            pass
        finally:
            if old is not None:
                a.streams.close(old)

    # -- the noise's sample -------------------------------------------------------------
    def load_noise(self, slot_key: str, path) -> int:
        """The noise source's sample (looped; NOISE PITCH makes it follow the key). None clears it."""
        from ..audio.host.samples import load_sample
        a = self.audio
        slot = self._slot(slot_key)
        key = f"{slot_key}:noise"
        old, old_side = a._sample_streams.get(key), a._sample_streams.get(key + ":side")   # kept if this one can't be loaded

        def in_place():
            a._sample_streams.pop(key, None), a._sample_streams.pop(key + ":side", None)
        if path is None:
            buf = (C.c_float * 2)(MAGIC_NOISE, 0.0)
            a.engine.load_sample(slot.index, buf, 2, float(a.engine.sample_rate))
            in_place()
            self._part(slot_key).pop("noise", None)
            frames = 0
        else:
            path = str(Path(path).expanduser())
            head = load_sample(path, a.STREAM_SECONDS + 0.5)
            if head.truncated:
                s = a.streams.sample(path)
                sid = a.streams.add_raw(s.raw_path, s.frames, s.sample_rate)
                buf = (C.c_float * 4)(MAGIC_NOISE, float(s.sample_rate), -7301.0, float(sid))
                try:
                    a.engine.load_sample(slot.index, buf, 4, float(a.engine.sample_rate))
                except Exception:
                    a.streams.close(sid)
                    raise
                in_place()
                a._sample_streams[key] = sid
                frames = s.frames
                self._load_noise_side(slot, key, path, frames, s.raw_path)
            else:
                buf = (C.c_float * (2 + head.frames))()
                buf[0], buf[1] = MAGIC_NOISE, float(head.sample_rate)
                C.memmove(C.addressof(buf) + 8, head.data, 4 * head.frames)
                a.engine.load_sample(slot.index, buf, 2 + head.frames, float(a.engine.sample_rate))
                in_place()
                frames = head.frames
                self._load_noise_side(slot, key, path, frames, None)
            self._part(slot_key)["noise"] = path
        for sid in (old, old_side):
            if sid is not None:
                a.streams.close(sid)
        return frames

    def _load_noise_side(self, slot, key: str, path, frames: int, raw_path) -> None:
        """A stereo noise keeps its width as a stereo oscillator sample does: what mixing it down
        lost goes in beside it (load_sample 7201), held, or streamed with the sample (Serum plays
        a noise's two channels: t406). Off with the profile's "stereo_samples": false."""
        a = self.audio
        try:
            if not (a.profile or {}).get("prism", {}).get("stereo_samples", True):
                return
            if raw_path is None:
                side = side_of(path, frames)
                if side is None:
                    return
                buf = (C.c_float * (2 + frames))()
                buf[0], buf[1] = MAGIC_NOISE_SIDE, 0.0
                C.memmove(C.addressof(buf) + 8, side, 4 * frames)
                a.engine.load_sample(slot.index, buf, 2 + frames, float(a.engine.sample_rate))
                return
            tag = hashlib.sha1(f"{raw_path}:{frames}".encode()).hexdigest()[:20]
            out = a.streams.cache_dir / f"side-{tag}.f32"
            if out.with_suffix(".mono").exists():
                return
            if not (out.exists() and out.stat().st_size == 4 * frames):
                side = side_of(path, frames)
                if side is None:
                    out.with_suffix(".mono").write_text("")
                    return
                tmp = out.with_suffix(".part")
                tmp.write_bytes(bytes(side))
                os.replace(tmp, out)
            sid = a.streams.add_raw(out, frames, int(a.engine.sample_rate))
            try:
                a.engine.load_sample(slot.index, (C.c_float * 4)(MAGIC_NOISE_SIDE, 0.0, -7301.0, float(sid)), 4,
                                     float(a.engine.sample_rate))
            except Exception:
                a.streams.close(sid)
                raise
            a._sample_streams[key + ":side"] = sid
        except Exception:  # noqa: BLE001 -- the noise still plays, in the middle
            pass

    # -- drawn LFOs -----------------------------------------------------------------------
    def set_lfo_shape(self, slot_key: str, lfo: int, points) -> None:
        """LFO `lfo`'s (1-10) DRAWN shape: values -1..1 spread evenly over a cycle."""
        pts = [max(-1.0, min(1.0, float(v))) for v in points]
        if not 1 <= lfo <= 10 or not pts:
            raise ValueError("an LFO 1-10 and some points")
        buf = (C.c_float * (2 + len(pts)))(MAGIC_LFO, float(lfo - 1), *pts)
        self.audio.engine.load_sample(self._slot(slot_key).index, buf, 2 + len(pts), float(self.audio.engine.sample_rate))
        self._part(slot_key).setdefault("lfo", {})[str(lfo)] = pts

    # -- impulse responses ------------------------------------------------------------------
    def load_impulse(self, slot_key: str, path, fx: int = 1) -> float:
        """An impulse response for CONVOLVE (None clears it): a Prism's effect
        `fx` (1-12), or a "prismo_convolve" slot. Returns its seconds."""
        from ..audio.host.samples import load_sample
        if not 1 <= fx <= 12:
            raise ValueError("an effect 1-12")
        engine = self.audio.engine
        slot = engine.slot(slot_key)
        if slot.module.id not in self.modules:
            raise ValueError(f"{slot_key} is a {slot.module.id} slot: it has no convolution")
        if path is None:
            engine.load_sample(slot.index, (C.c_float * 4)(MAGIC_IR, float(fx - 1), 0.0, 0.0), 4, float(engine.sample_rate))
            self._part(slot_key).get("irs", {}).pop(str(fx), None)
            return 0.0
        path = str(Path(path).expanduser())
        _uni, most, _threads = limits(self.audio.profile)
        s = load_sample(path, most + 0.1, stereo=True)   # a stereo one keeps its two sides
        n = s.frames * (2 if s.channels == 2 else 1)
        buf = (C.c_float * (4 + n))()
        buf[0], buf[1], buf[2], buf[3] = MAGIC_IR, float(fx - 1), float(min(s.channels, 2)), float(s.sample_rate)
        C.memmove(C.addressof(buf) + 16, s.data, 4 * n)
        engine.load_sample(slot.index, buf, 4 + n, float(engine.sample_rate))
        self._part(slot_key).setdefault("irs", {})[str(fx)] = path
        return s.frames / s.sample_rate

    # -- keeping it ---------------------------------------------------------------------------
    def capture(self, slot_key: str, relative=str) -> dict:
        """The slot's extras as a preset or a project holds them; `relative` turns a path into what's stored."""
        rel = relative
        part = self.held.get(slot_key, {})
        out = {}
        if part.get("samples"):
            out["samples"] = {o: [{**z, "path": rel(z["path"])} for z in zs] for o, zs in part["samples"].items()}
        if part.get("noise"):
            out["noise"] = rel(part["noise"])
        if part.get("lfo"):
            out["lfo_shapes"] = dict(part["lfo"])
        if part.get("irs"):
            out["irs"] = {k: rel(p) for k, p in part["irs"].items()}
        return out

    def restore(self, slot_key: str, doc: dict, resolve=Path) -> list:
        """Put back what capture gave; returns what couldn't be (as messages)."""
        from ..audio.host import multisample as ms
        res = resolve
        problems = []
        for osc, zs in (doc.get("samples") or {}).items():
            try:
                zones = [ms.Zone(str(res(z["path"])), int(z["root"]), int(z.get("lo", 0)), int(z.get("hi", 127)),
                                 float(z.get("vlo", 0.0)), float(z.get("vhi", 1.0))) for z in zs]
                self.load_sample(slot_key, osc, None, zones=zones)
            except PROBLEMS as exc:
                problems.append(f"sample {osc}: {exc}")
        if doc.get("noise"):
            try:
                self.load_noise(slot_key, res(doc["noise"]))
            except PROBLEMS as exc:
                problems.append(f"noise: {exc}")
        for n, pts in (doc.get("lfo_shapes") or {}).items():
            try:
                self.set_lfo_shape(slot_key, int(n), pts)
            except PROBLEMS as exc:
                problems.append(f"lfo {n}: {exc}")
        for n, p in (doc.get("irs") or {}).items():
            try:
                self.load_impulse(slot_key, res(p), int(n))
            except PROBLEMS as exc:
                problems.append(f"ir {n}: {exc}")
        return problems
