"""The audio service: attach one to an app to give it sound.

    from pocketry.core import App
    from pocketry.audio import Audio

    app = App("Drift", app_dir)
    audio = Audio(app)                    # also reachable as app.audio
    audio.load_plugin("pk_grain")
    audio.add("grain")
    audio.load_sample("grain", "samples/pad.wav")

It owns the engine, the parameters, loaded samples, the audio device and the
MIDI hub, and it plugs into the app: parameters and samples are saved in
project files, the main menu gains sample, recording and MIDI items, and the
header gains status lights, a load figure and output meters.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import ctypes as C
import time
from pathlib import Path

from ...core import ui
from .device import open_backend
from .midi import MidiHub
from .native import Engine
from .params import ParamStore
from .mixer import Mixer
from .library import SampleLibrary

AUTO_ROOT_CONFIDENCE = 0.85  # how sure detection must be to set a root by itself
from .samples import EXTENSIONS, load_sample

log = logging.getLogger("pocketry")


class Audio:
    """`status` is the component shown in the header: "default" for
    AudioStatus, None for nothing, or your own (it can use `use_audio()`).
    `outputs` above 2 opens a multichannel interface, so mixer channels can
    go to their own outputs (an external mixer); see `mixer`. `inputs` (1 or
    2) opens the device's input as well: see `add_input` and `sample_input`."""

    def __init__(self, app, sample_rate: int | None = None, block: int | None = None, backend: str = "auto",
                 midi: bool = True, status="default", outputs: int = 2, inputs: int = 0):
        from ..ui.views import AudioStatus  # here, not at the top: the views import this package
        from . import profile

        self.profile = profile.load()  # what Pocketry Check measured on this device: defaults, no more
        if block is None:
            block = int(self.profile.get("audio", {}).get("block", 256))
        if sample_rate is None:  # 48 kHz, or less where Check found the device needs the room (32 kHz)
            sample_rate = int(self.profile.get("audio", {}).get("sample_rate", 48000))
        self.app = app
        self.sample_rate = sample_rate
        self.engine = Engine(sample_rate, max_block=max(block, 1024))
        self.params = ParamStore(self.engine)
        self.params.history = app.history  # every parameter change can be undone
        app.settings.define("volume", 1.0)
        self.engine.set_gain(float(app.settings["volume"]))
        self.samples: dict = {}  # slot key -> Sample
        self.picked_pads: dict = {}  # sampler slot key -> the pad its views edit
        self.samples_dir = app.files.add_root("samples", app.user_dir / "samples")
        self.recordings_dir = app.files.add_root("recordings", app.user_dir / "recordings")
        self.bounces_dir = app.files.add_root("bounces", app.user_dir / "bounces")
        self.bouncing = False
        if (app.app_dir / "samples").is_dir():
            app.files.add_root("factory", app.app_dir / "samples", create=False)
        app.settings.define("library.auto_audition", False)
        self.library = SampleLibrary(app.files, app.user_dir / "library.json", engine=self.engine)
        app.on_start(lambda: self.library.scan(background=True))
        self.midi = MidiHub(self.params, app.user_dir / "midi.json") if midi else None
        self.note_slot = None    # slot key that receives notes; None = every module that plays them
        self.bend_range = 2.0    # semitones at full pitch-wheel travel
        self.held_notes = set()  # notes currently down, from any source (for the UI)
        self.note_listeners = []  # fn(note, velocity) for every note played by hand; any thread
        self.key_filter = None    # fn(note, velocity or None for a release) -> True if it took the key (a player)
        self.scale_lock = None    # (key, scale, mode) while keys are held to a scale: see set_scale_lock
        self._locked: dict = {}   # key pressed -> note it played, so its release lets go of the same
        self.key_zones: list = []  # keys split or layered across slots: see set_key_zones
        self.chord_keys = "OFF"    # one key, a chord: see set_chord_keys
        self._fanned: dict = {}    # key pressed -> [(where, note)] it sounded, with zones or chords on
        self._sustained_fan: list = []
        self.tunings: dict = {}   # slot key -> (Tuning, root): see set_tuning
        self.polyphony: dict = {}  # slot key -> voices it may use: see set_polyphony
        app.settings.define("midi.mpe", False)  # see the mpe property
        app.settings.define("chimera.rate", str(self.profile.get("chimera", {}).get("rate", "auto")))  # see chimera_rate
        self.mpe_bend_range = 48.0  # semitones at full travel on a note's own channel (the MPE default)
        self._mpe_note: dict = {}  # MIDI channel -> the note it plays
        self._mpe_bend: dict = {}  # MIDI channel -> its bend, which may come before the note
        self._sustain = False
        self._sustained = set()
        if self.midi:
            self.midi.rt_handlers.append(self._midi_note)
        self.backend = open_backend(self.engine, backend, sample_rate, block, outputs, inputs)
        if inputs and not getattr(self.backend, "inputs", 0):
            log.warning("no audio input could be opened; inputs will be silent")
        self.sampling = None      # (slot key, path) while recording the input into a slot
        self.tuner = None         # a Tuner while start_tuner listens
        self.tape = None          # the Tape, once add_tape made one
        self.wave_drawings: dict = {}  # wavedraw slot -> Drawings
        self.multisamples: dict = {}   # multi slot -> its zones (host/multisample.py)
        self.wavetables: dict = {}     # wavetable slot -> the table's path
        self.drone_samples: dict = {}  # "<drone slot>:<n>" -> (path, root)
        self._drone_streams: dict = {}  # "<drone slot>:<n>" -> the stream it plays
        self._sample_streams: dict = {}  # slot -> the stream its sampler or multisample plays
        self._start_pins: dict = {}      # slot -> the frames pinned where its START and pads begin
        self._streams = None
        self.params.on_change(self._start_moved)
        from .presets import Presets
        from .modmatrix import ModMatrix
        self.presets = Presets(self)   # one engine's sound by name: see host/presets.py
        self.mod = ModMatrix(self)     # sources moving controls: see host/modmatrix.py
        self.told: dict = {}      # voice slot -> what it was last told to say (for views)
        self.loading: set = set()  # slot keys with a sample loading in the background
        if outputs > 2 and getattr(self.backend, "channels", 2) < outputs:
            log.warning("%d outputs asked for, %s backend plays 2: output pairs go to main",
                        outputs, self.backend.name)
        self.mixer = Mixer(self)
        self.surface = None
        log.info("audio backend: %s%s, %d Hz, block %d", self.backend.name,
                 f" ({self.backend.device_backend}, period {self.backend.period})"
                 if hasattr(self.backend, "device_backend") else "", sample_rate, block)
        self._ble = None
        self._closed = False

        app.provide("audio", self)
        app.project_part("parameters", self.params.to_dict, self._load_params)
        app.project_part("samples", self._dump_samples, self._load_samples)
        app.project_part("multisamples", self._dump_multisamples, self._load_multisamples)
        app.project_part("modmatrix", lambda: self.mod.to_dict(), lambda d: self.mod.load(d))
        app.project_part("wavetables", self._dump_wavetables, self._load_wavetables)
        from .prism_parts import PrismParts
        self.prism_parts = PrismParts(self)
        app.project_part("prism", self.prism_parts.dump, self.prism_parts.load)
        app.project_part("drone_samples", self._dump_drone_samples, self._load_drone_samples)
        app.project_part("tunings", self._dump_tunings, self._load_tunings)
        app.project_part("keys", lambda: {"zones": [dict(z) for z in self.key_zones], "chord": self.chord_keys},
                         self._load_keys)
        app.project_part("polyphony", lambda: dict(self.polyphony), self._load_polyphony)
        app.project_part("scale_lock", lambda: list(self.scale_lock) if self.scale_lock else None,
                         lambda d: self.set_scale_lock(*d) if d else self.set_scale_lock(None))
        app.add_menu(self._menu_items)
        if status is not None:
            app.add_status(AudioStatus if status == "default" else status)
        app.on_start(self.backend.start)
        app.on_start(self._restore_surface)
        if self.midi:
            app.on_frame(self._frame)
        app.on_shutdown(self.close)

    # -- building the instrument ---------------------------------------------
    def load_plugin(self, name_or_path) -> list[str]:
        ids = self.engine.load_plugin(name_or_path)
        if "pk_chimera" in str(name_or_path):
            self._apply_chimera_rate()
        return ids

    @property
    def chimera_rate(self) -> str:
        """How fast CHIMERA modules (voice, critter, mouth) added from now on
        run: "auto", "full", "half" or "third" (see speech.set_rate). A
        setting; modules already added keep theirs."""
        return str(self.app.settings["chimera.rate"])

    @chimera_rate.setter
    def chimera_rate(self, rate: str) -> None:
        from . import speech
        if rate not in speech.RATES:
            raise ValueError(f"chimera rate is one of {', '.join(speech.RATES)}")
        self.app.settings["chimera.rate"] = rate
        self._apply_chimera_rate()

    def _apply_chimera_rate(self) -> None:
        from . import speech
        if speech.available():
            speech.set_rate(self.chimera_rate if self.chimera_rate in speech.RATES else "auto")

    def add(self, module_id: str, key: str | None = None, channel=0):
        """Add a module and register its parameters. `channel` is a mixer
        channel (0-7, default 0), a send bus ("a", "b") or "master"."""
        slot = self.engine.add(module_id, key, channel)
        self.params.register_slot(slot)
        if slot.key in self.tunings:  # the same key again: it keeps its tuning
            t, root = self.tunings[slot.key]
            self.engine.set_tuning(slot.index, t.offsets(root) if t else None)
        if slot.key in self.polyphony:
            self.engine.set_polyphony(slot.index, self.polyphony[slot.key])
        if module_id == "prism":  # this device's limits (its profile's "prism" part)
            self.prism_parts.apply_limits(slot.key)
        return slot

    # -- Prism's extras (host/prism_parts.py) ----------------------------------
    def load_prism_sample(self, slot_key: str, osc: str, files, roots: dict | None = None) -> list:
        return self.prism_parts.load_sample(slot_key, osc, files, roots)

    def load_prism_noise(self, slot_key: str, path) -> int:
        return self.prism_parts.load_noise(slot_key, path)

    def set_prism_lfo_shape(self, slot_key: str, lfo: int, points) -> None:
        self.prism_parts.set_lfo_shape(slot_key, lfo, points)

    def load_prism_ir(self, slot_key: str, fx: int, path) -> float:
        return self.prism_parts.load_ir(slot_key, fx, path)

    # -- CPU -----------------------------------------------------------------
    def cpu(self) -> dict:
        """Where the audio thread's time goes, as shares of real time (1.0
        = all of it, and the sound breaks up): "total" for the whole render,
        "peak" the worst block of the last few seconds, "slots" each slot's
        own work, "dropped" blocks that came out silent so far."""
        e = self.engine
        return {"total": e.load(), "peak": e.load_peak(), "dropped": e.dropped,
                "slots": {s.key: e.load(s.index) for s in e.slots}}

    def set_polyphony(self, slot_key: str, voices: int) -> None:
        """Cap how many voices a slot plays at once (0: all it has), to
        spend less CPU; notes past the cap take the oldest voice, sparing
        the lowest and highest held. One undo step; kept in projects."""
        slot = self.engine.slot(slot_key)
        before, after = self.polyphony.get(slot_key, 0), max(0, int(voices))

        def put(v):
            if v:
                self.polyphony[slot_key] = v
            else:
                self.polyphony.pop(slot_key, None)
            self.engine.set_polyphony(slot.index, v)

        put(after)
        self.app.history.record(f"voices {slot_key}", lambda: put(before), lambda: put(after),
                                merge=f"voices {slot_key}")

    def _load_polyphony(self, stored) -> None:
        for key in list(self.polyphony):
            if key not in (stored or {}) and self.engine.has_slot(key):
                self.engine.set_polyphony(self.engine.slot(key).index, 0)
        self.polyphony = {}
        for key, v in (stored or {}).items():
            if self.engine.has_slot(key):
                self.polyphony[key] = int(v)
                self.engine.set_polyphony(self.engine.slot(key).index, int(v))

    # -- tunings -------------------------------------------------------------
    def set_tuning(self, slot_key: str, tuning, root: int = 60) -> None:
        """Tune a slot: a built-in name (see host/tuning.py FACTORY), a .scl
        path (a .kbm beside it is used too), a Tuning, or None / "EQUAL" for
        equal temperament. Without a .kbm, `root` plays degree 0 and A4
        stays 440 Hz. One undo step."""
        from .tuning import resolve

        t = resolve(tuning)
        slot = self.engine.slot(slot_key)
        before = self.tunings.get(slot_key)
        after = (t, int(root)) if t is not None else None

        def put(v):
            if v is None:
                self.tunings.pop(slot_key, None)
                self.engine.set_tuning(slot.index, None)
            else:
                self.tunings[slot_key] = v
                self.engine.set_tuning(slot.index, v[0].offsets(v[1]))

        put(after)
        self.app.history.record(f"tuning {slot_key}", lambda: put(before), lambda: put(after))

    def tuning_name(self, slot_key: str) -> str:
        v = self.tunings.get(slot_key)
        return v[0].name if v else "EQUAL"

    def _dump_tunings(self) -> dict:
        return {k: {**t.to_dict(), "root": root} for k, (t, root) in self.tunings.items()}

    def _load_tunings(self, stored) -> None:
        from .tuning import Tuning

        for key in list(self.tunings):
            if key not in (stored or {}):
                self.tunings.pop(key)
                if self.engine.has_slot(key):
                    self.engine.set_tuning(self.engine.slot(key).index, None)
        for key, d in (stored or {}).items():
            if not self.engine.has_slot(key):
                continue
            try:
                t = Tuning.from_dict(d)
            except (ValueError, KeyError) as exc:
                log.warning("tuning for %s: %s", key, exc)
                continue
            self.tunings[key] = (t, int(d.get("root", 60)))
            self.engine.set_tuning(self.engine.slot(key).index, t.offsets(int(d.get("root", 60))))

    def _restore_surface(self) -> None:
        chosen = self.app.settings.get("surface")
        if chosen and self.midi is not None and self.mixer.strips and not self.surface:
            self.add_surface(chosen)

    def add_surface(self, layout="generic", port: str | None = None):
        """Attach a MIDI control surface to the mixer ("generic", "mackie" or
        a layout dict). Replaces any surface already attached."""
        from .surface import ControlSurface
        if self.midi is None:
            raise RuntimeError("MIDI is off in this app")
        if self.surface:
            self.surface.close()
        self.surface = ControlSurface(self, layout, port)
        if isinstance(layout, str):
            self.app.settings["surface"] = layout
        return self.surface

    def remove_surface(self) -> None:
        if self.surface:
            self.surface.close()
            self.surface = None
        self.app.settings["surface"] = None

    @property
    def volume(self) -> float:
        """Output volume, 0..1, remembered between launches."""
        return float(self.app.settings["volume"])

    def set_volume(self, value: float) -> None:
        value = min(1.0, max(0.0, float(value)))
        self.app.settings["volume"] = value
        self.engine.set_gain(value)

    def playhead(self, slot_key: str) -> float:
        """Where a sample-playing module is in its sample, 0..1."""
        return self.engine.readout(self.engine.slot(slot_key).index, 0)

    def add_lfo(self, target: str | None = None, shape="SINE", rate: float | None = None,
                depth: float | None = None, retrig: bool | None = None, *, source: str | None = None,
                sync: str | None = None, fade: float | None = None, target2: str | None = None,
                depth2: float | None = None) -> str:
        """Bring in one of the engine's LFOs and return its key ("lfo1").
        `target` (and `target2`, moved by the same value at its own `depth2`)
        is a parameter id such as "string.tension", "<slot>.pitch", or None
        to leave it off; `shape` is a name from native.SHAPES, `source` one
        from native.SOURCES ("WAVE" unless it should follow a level), `sync`
        one from native.DIVISIONS, `fade` in ms."""
        from .native import DIVISIONS, SHAPES, SOURCES
        key = self.params.register_lfo()
        p = self.params
        if shape is not None:
            p.set(f"{key}.shape", SHAPES.index(shape.upper()) if isinstance(shape, str) else shape)
        if source is not None:
            p.set(f"{key}.source", SOURCES.index(source.upper()) if isinstance(source, str) else source)
        if sync is not None:
            p.set(f"{key}.sync", DIVISIONS.index(sync.upper()) if isinstance(sync, str) else sync)
        for name, v in (("rate", rate), ("depth", depth), ("fade", fade), ("depth2", depth2)):
            if v is not None:
                p.set(f"{key}.{name}", v)
        if retrig is not None:
            p.set(f"{key}.retrig", 1 if retrig else 0)
        if target:
            p.set_lfo_target(key, target)
        if target2:
            p.set_lfo_target(key, target2, "target2")
        return key

    # The kinds of LFO a sound can have, built from the engine's LFO. Each
    # returns the LFO's key, an ordinary LFO the LFO page can then show.
    def add_tremolo(self, slot: str, rate: float = 5.0, pitch: float = 0.2, volume: float = 0.3,
                    shape: str = "SINE", fade: float = 0.0) -> str:
        """Pitch (in semitones either way) and volume (a share of LEVEL)
        moved together by one wave: vibrato and tremolo at once."""
        return self.add_lfo(f"{slot}.pitch", shape, rate, pitch / 12.0, fade=fade,
                            target2=f"{slot}.level", depth2=volume)

    def add_value_lfo(self, target: str, shape: str = "SINE", rate: float = 1.0, depth: float = 0.3,
                      on_notes: bool = False, sync: str | None = None) -> str:
        """One parameter moved by a wave, running free or restarting on each note."""
        return self.add_lfo(target, shape, rate, depth, on_notes, sync=sync)

    def add_random_lfo(self, target: str, rate: float = 4.0, depth: float = 0.3, fade: float = 0.0,
                       smooth: bool = False) -> str:
        """A new value RATE times a second (gliding between them if smooth)."""
        return self.add_lfo(target, "DRIFT" if smooth else "RANDOM", rate, depth, fade=fade)

    def add_velocity_lfo(self, target: str, depth: float = 0.5, volume: float = 0.0,
                         slot: str | None = None) -> str:
        """How hard the last note was played moves `target`, and (with
        `volume`) the LEVEL of `slot` as well."""
        return self.add_lfo(target, rate=40.0, depth=depth, source="VELOCITY",
                            target2=f"{slot}.level" if slot and volume else None, depth2=volume or None)

    def add_element_lfo(self, target: str, source: str = "INPUT", depth: float = 0.5,
                        speed: float = 20.0) -> str:
        """Something heard moves `target`: "INPUT" (what comes in), "MIX"
        (the main out) or "ENVELOPE" (how loud `target`'s own module is)."""
        return self.add_lfo(target, rate=speed, depth=depth, source=source)

    def add_tape(self, channel=0, minutes: float = 6.0, key: str = "tape"):
        """A four-track tape machine after whatever is on `channel`: see Tape."""
        from .tape import Tape
        self.tape = Tape(self, channel, minutes, key)
        return self.tape

    # -- multisamples ---------------------------------------------------------------
    def load_multisample(self, slot_key: str, files, roots: dict | None = None) -> list:
        """Map recordings across the keys of a "multi" slot (see
        host/multisample.py): `files` is a list of paths or a folder;
        `roots` can name a file's root note where its name doesn't."""
        from . import multisample as ms
        from .pitch import detect
        paths = ms.files_in(files) if isinstance(files, (str, Path)) and Path(files).is_dir() else list(files)
        if not paths:
            raise ValueError("no sounds to map")
        if len(paths) > ms.MAX_ZONES:
            raise ValueError(f"at most {ms.MAX_ZONES} sounds in a multisample")
        zones = []
        big = sum(Path(p).stat().st_size for p in paths) > self.MULTI_STREAM_BYTES
        for p in paths:
            sample = self.streams.sample(p) if big else load_sample(p)
            root = (roots or {}).get(str(p))
            if root is None:
                root = ms.root_from_name(str(p))
            if root is None:
                found = detect(sample)
                root = found.nearest if found is not None else 60
            zones.append(ms.Zone(str(p), int(root), sample=sample))
        return self.set_multisample(slot_key, ms.map_zones(zones))

    MULTI_STREAM_BYTES = 16 << 20  # multisamples whose files add up to more stream from disk

    def set_multisample(self, slot_key: str, zones: list) -> list:
        """Send zones (as load_multisample made them, perhaps changed) to the
        slot. Zones of StreamedSamples go as one stream, every zone's first
        half second kept in memory so each key speaks at once."""
        import ctypes as C
        from . import multisample as ms
        slot = self.engine.slot(slot_key)
        old = self._sample_streams.pop(slot_key, None)
        if zones and all(getattr(z.sample, "streamed", False) for z in zones):
            raw, frames = self.streams.joined([z.sample for z in zones])
            sid = self.streams.add_raw(raw, frames, int(self.engine.sample_rate), pinned_seconds=0.0)
            at = 0
            for z in zones:  # each zone's start, pinned
                self.engine.stream_pin(sid, at, int(0.5 * z.sample.sample_rate))
                at += z.sample.frames
            n = 2 + 8 * len(zones)
            buf = (C.c_float * (n + 2))()  # the zones' records, then the stream instead of their sound
            buf[0], buf[1] = ms.MAGIC, float(len(zones))
            at = 0
            for k, z in enumerate(zones):
                buf[2 + 8 * k:2 + 8 * (k + 1)] = [float(z.root), float(z.lo), float(z.hi), float(z.vlo), float(z.vhi),
                                                  float(at), float(z.sample.frames), float(z.sample.sample_rate)]
                at += z.sample.frames
            buf[n], buf[n + 1] = -7301.0, float(sid)
            try:
                self.engine.load_sample(slot.index, buf, n + 2, float(self.engine.sample_rate))
            except Exception:
                self.streams.close(sid)
                raise
            self._sample_streams[slot_key] = sid
        else:
            zones = [z if not getattr(z.sample, "streamed", False) else
                     ms.Zone(z.path, z.root, z.lo, z.hi, z.vlo, z.vhi, sample=load_sample(z.path)) for z in zones]
            buf, n = ms.pack(zones)
            self.engine.load_sample(slot.index, buf, n, float(self.engine.sample_rate))
        if old is not None:
            self.streams.close(old)
        self.multisamples[slot_key] = list(zones)
        return list(zones)

    def _dump_wavetables(self) -> dict:
        from .wavetables import FACTORY
        return {k: Path(p).stem if Path(p).parent == FACTORY else self.app.relative(p)
                for k, p in self.wavetables.items()}   # a factory table by name: it moves with the app

    def _load_wavetables(self, stored) -> None:
        for key, rel in (stored or {}).items():
            slot, _, osc = key.partition(":")              # "pad:b": prism's second oscillator
            try:
                self.load_wavetable(slot, rel if "/" not in rel and "\\" not in rel and not rel.lower().endswith(".wav")
                                    else self.app.resolve(rel), osc=osc or "a")
            except (OSError, ValueError, KeyError, EOFError) as exc:
                self.app.toast(f"Missing wavetable for {key}")
                log.warning("wavetable %s: %s", key, exc)

    def _dump_multisamples(self) -> dict:
        return {key: [{**z.to_dict(), "path": self.app.relative(z.path)} for z in zones]
                for key, zones in self.multisamples.items()}

    def _load_multisamples(self, stored) -> None:
        from . import multisample as ms
        for key, zs in (stored or {}).items():
            try:
                zones = []
                for d in zs:
                    path = str(self.app.resolve(d["path"]))
                    zones.append(ms.Zone(path, int(d["root"]), int(d["lo"]), int(d["hi"]), float(d["vlo"]),
                                         float(d["vhi"]), sample=None))
                big = sum(Path(z.path).stat().st_size for z in zones) > self.MULTI_STREAM_BYTES
                for z in zones:
                    z.sample = self.streams.sample(z.path) if big else load_sample(z.path)
                self.set_multisample(key, zones)
            except (OSError, ValueError, KeyError, EOFError) as exc:
                self.app.toast(f"Missing multisample for {key}")
                log.warning("multisample %s: %s", key, exc)

    # -- wavetables --------------------------------------------------------------------
    def load_wavetable(self, slot_key: str, table, frame: int | None = None, osc: str = "a") -> int:
        """Put a wavetable (a factory name or a WAV path, see host/wavetables.py)
        into a "wavetable" slot, or a "prism" slot's oscillator `osc` ("a" or
        "b"). Returns how many frames it has."""
        from . import wavetables as wt
        if osc not in ("a", "b", "c"):
            raise ValueError('osc is "a", "b" or "c"')
        path = wt.resolve(table)
        sample = load_sample(path)
        buf, n, count = wt.pack(sample, frame or wt.frame_length(path))
        slot = self.engine.slot(slot_key)
        if slot.module.id == "prism":
            # made ready off to the side (7197-7199) while the old table plays on, then swapped in (7196)
            buf[0] = {"a": 7197.0, "b": 7198.0, "c": 7199.0}[osc]
            self.engine.load_sample(slot.index, buf, n, float(sample.sample_rate))
            deadline = time.monotonic() + 30.0
            while self.engine.readout(slot.index, 25) > 0 and time.monotonic() < deadline:
                time.sleep(0.002)
            commit = (C.c_float * 2)(7196.0, 0.0)
            self.engine.load_sample(slot.index, commit, 2, float(sample.sample_rate))
        else:
            if osc in ("b", "c"):
                buf[0] = wt.MAGIC + (1.0 if osc == "b" else 12.0)
            self.engine.load_sample(slot.index, buf, n, float(sample.sample_rate))
        self.wavetables[slot_key if osc == "a" else f"{slot_key}:{osc}"] = str(path)
        return count

    @property
    def streams(self):
        """Long samples played from disk (host/streams.py), made when first used."""
        if self._streams is None:
            from .streams import Streams
            self._streams = Streams(self.engine, self.app.user_dir / "cache" / "streams",
                                    pool_mb=float(self.profile.get("streams", {}).get("pool_mb", 32.0)))
        return self._streams

    STREAM_SECONDS = 8.0  # longer sounds are streamed from disk rather than held in memory
    STREAM_BLOCK = 16384     # frames: the engine's stream block (ST_BLOCK)
    START_PIN_SECONDS = 0.5  # held in memory where a streamed sample's START and pads begin

    def _pin_starts(self, slot_key: str) -> None:
        """Keep in memory half a second from wherever a streamed sampler starts
        playing (START, LOOP START and each pad's) and before where it ends, so
        a note there begins at once: a stream otherwise holds only the file's
        own start. Where one moved off is let go (the file's start never is)."""
        sid, sample = self._sample_streams.get(slot_key), self.samples.get(slot_key)
        if sid is None or sample is None or not hasattr(sample, "raw_path"):
            return
        block, span = self.STREAM_BLOCK, int(self.START_PIN_SECONDS * sample.sample_rate)
        want = set()  # by block, as the engine pins: two starts may share one
        for pid in self.params.ids():
            key, _dot, name = pid.partition(".")
            if key != slot_key or not (name in ("start", "end", "loop_start") or re.fullmatch(r"p\d+_(start|end)", name)):
                continue
            at = int(min(1.0, max(0.0, self.params[pid].value)) * (sample.frames - 1))
            if name.endswith("end"):  # a voice reads up to its end ahead of time, for the fade out of it
                at = max(0, at - span)
            want.update(range(at // block, min(sample.frames - 1, at + span - 1) // block + 1))
        have = self._start_pins.get(slot_key, set())
        for b in have - want:
            self.engine.stream_unpin(sid, b * block, 1)
        for b in sorted(want - have):
            self.engine.stream_pin(sid, b * block, 1)
        self._start_pins[slot_key] = want

    def _start_moved(self, p) -> None:
        if p.spec.id.endswith(("start", "end")) and p.slot.key in self._sample_streams and p.slot.key in self._start_pins:
            self._pin_starts(p.slot.key)

    # -- the drone's samples ------------------------------------------------------------
    def load_drone_sample(self, slot_key: str, path, which: int = 1, root: int | None = None,
                          stream: bool | None = None) -> int:
        """Give a "drone" slot a sound for its SAMPLE `which` (1-4) source.
        Its root note is `root`, else from its name ("C3", "_60"), else
        heard, else middle C. Sounds longer than STREAM_SECONDS (or any,
        with `stream`) play from disk, a few blocks in memory at a time,
        and may be hours long. Returns the root."""
        import ctypes as C
        from . import multisample as ms
        from .pitch import detect
        if not 1 <= which <= 4:
            raise ValueError("which is 1 to 4")
        key = f"{slot_key}:{which}"
        index = self.engine.slot(slot_key).index
        if root is None:
            root = ms.root_from_name(str(path))
        if stream is None:
            from .samples import load_sample as probe
            head = probe(path, self.STREAM_SECONDS + 0.5)  # no more than that read to decide
            stream = head.truncated
        else:
            head = None
        old = self._drone_streams.pop(key, None)
        if stream:
            sid, frames, rate = self.streams.open(path)
            if root is None:
                head = head or load_sample(path, 10.0)
                found = detect(head)
                root = found.nearest if found is not None else 60
            buf = (C.c_float * 6)(7300.0, float(which - 1), float(root), float(rate), -7301.0, float(sid))
            try:
                self.engine.load_sample(index, buf, 6, float(rate))
            except Exception:
                self.streams.close(sid)
                raise
            self._drone_streams[key] = sid
        else:
            sample = head if head is not None and not head.truncated else load_sample(path)
            if root is None:
                found = detect(sample)
                root = found.nearest if found is not None else 60
            buf = (C.c_float * (4 + sample.frames))()
            buf[0], buf[1], buf[2], buf[3] = 7300.0, float(which - 1), float(root), float(sample.sample_rate)
            C.memmove(C.addressof(buf) + 16, sample.data, 4 * sample.frames)
            self.engine.load_sample(index, buf, 4 + sample.frames, float(sample.sample_rate))
        if old is not None:  # the module has let go of it: load_sample returned
            self.streams.close(old)
        self.drone_samples[key] = (str(path), int(root))
        return int(root)

    def _dump_drone_samples(self) -> dict:
        return {k: {"path": self.app.relative(p), "root": r, "stream": k in self._drone_streams}
                for k, (p, r) in self.drone_samples.items()}

    def _load_drone_samples(self, stored) -> None:
        for key, d in (stored or {}).items():
            slot, _, which = key.rpartition(":")
            try:
                self.load_drone_sample(slot, self.app.resolve(d["path"]), int(which), int(d["root"]),
                                       stream=d.get("stream"))
            except (OSError, ValueError, KeyError, EOFError) as exc:
                self.app.toast(f"Missing drone sample for {slot}")
                log.warning("drone sample %s: %s", key, exc)

    def add_punch_in(self, key: str = "punch_in") -> str:
        """Performance effects held for a moment, last on the master chain
        (the pk_fxtime "punchin" module): hold one with PunchPads, or set
        `<key>.effect` and back to 0. Returns the slot key."""
        if "punchin" not in self.engine.modules:
            self.load_plugin("pk_fxtime")
        self.add("punchin", key, "master")
        return key

    def punch(self, effect, key: str = "punch_in") -> None:
        """Hold a punch-in effect (its name or number; "OFF" or 0 lets go).
        Not an edit: nothing goes into undo."""
        p = self.params[f"{key}.effect"]
        names = p.spec.choices or ()
        i = names.index(str(effect).upper()) if isinstance(effect, str) else int(effect)
        with self.app.history.paused():
            self.params.set(f"{key}.effect", i)

    def drawings(self, slot_key: str):
        """The wavedraw slot's four drawings (see host/drawings.py), made on
        first use and sent to the engine."""
        from .drawings import Drawings
        got = self.wave_drawings.get(slot_key)
        if got is None:
            got = self.wave_drawings[slot_key] = Drawings(self, slot_key)
        return got

    # -- kits (the sampler) ---------------------------------------------------
    def set_pads(self, slot_key: str, regions, reset: bool = True) -> None:
        """Put the sampler in KIT mode with one pad per region ((start, end)
        shares of its sample), one undo step. With `reset`, each pad's tune,
        level, pan, reverse and choke go back to their defaults, and pads
        beyond the regions are left silent at the end of the sample."""
        from .kit import PADS, pad_id

        regions = list(regions)[:PADS]
        p = self.params
        with self.app.history.group("set pads"):
            p.set(f"{slot_key}.mode", 1)
            for i in range(PADS):
                start, end = regions[i] if i < len(regions) else (1.0, 1.0)
                p.set(pad_id(slot_key, i, "start"), start)
                p.set(pad_id(slot_key, i, "end"), end)
                if reset:
                    for field in ("tune", "level", "pan", "reverse", "choke"):
                        p.set(pad_id(slot_key, i, field), p[pad_id(slot_key, i, field)].spec.default)

    def detect_root(self, slot_key: str, apply: bool = True, min_confidence: float = 0.0):
        """Find the pitch of the part of the sample a sampler plays and, with
        `apply`, set ROOT to the nearest note and FINE to the rest, so the
        keys play it in tune (one undo step). Returns the Pitch, or None
        when there is no clear pitch or it is less sure than `min_confidence`."""
        from .pitch import detect

        sample = self.samples.get(slot_key)
        if sample is None:
            return None
        p = self.params
        found = detect(sample, p[f"{slot_key}.start"].value, p[f"{slot_key}.end"].value)
        if found is None or found.confidence < min_confidence:
            return None
        if apply:
            with self.app.history.group("detect root"):
                p.set(f"{slot_key}.root", found.nearest)
                p.set(f"{slot_key}.fine", -found.cents)
        return found

    def tune_pads(self, slot_key: str, note: int = 60, min_confidence: float = 0.5) -> int:
        """Tune every pitched pad of a kit so it plays `note`; pads with no
        clear pitch keep their tuning. Returns how many were tuned."""
        from .kit import PADS, pad_id
        from .pitch import detect

        sample = self.samples.get(slot_key)
        if sample is None:
            return 0
        p = self.params
        tuned = 0
        with self.app.history.group("tune pads"):
            for i in range(PADS):
                a, b = p[pad_id(slot_key, i, "start")].value, p[pad_id(slot_key, i, "end")].value
                if abs(b - a) < 1e-6:
                    continue
                found = detect(sample, a, b)
                if found is None or found.confidence < min_confidence:
                    continue
                shift = note - found.note
                shift -= 12 * round(shift / 12) if abs(shift) > 24 else 0  # stay within the control's reach
                p.set(pad_id(slot_key, i, "tune"), max(-24.0, min(24.0, shift)))
                tuned += 1
        return tuned

    def _auto_root(self, slot_key: str):
        """After the user loads or samples into a sampler in KEYS mode: set its
        root, if the pitch is clear enough and the setting allows."""
        slot = self.engine.slot(slot_key)
        if slot.module.id != "sampler" or not self.app.settings.get("sampler.auto_root", True):
            return None
        if self.params[f"{slot_key}.mode"].value >= 0.5:
            return None
        return self.detect_root(slot_key, min_confidence=AUTO_ROOT_CONFIDENCE)

    def load_kit(self, slot_key: str, paths, name: str | None = None) -> Path:
        """Up to sixteen files as a kit: written end to end as one WAV in
        samples/kits (so projects keep it), loaded, and one pad each.
        Pads play one shot. Returns the kit's path."""
        from .kit import build_kit

        name = name or time.strftime("KIT %Y%m%d %H%M%S")
        (self.samples_dir / "kits").mkdir(parents=True, exist_ok=True)
        path = self.app.files.unique(self.samples_dir / "kits", name, ".wav")
        regions = build_kit(paths, path)
        self.load_sample(slot_key, path)
        with self.app.history.group("load kit"):
            self.set_pads(slot_key, regions)
            self.params.set(f"{slot_key}.oneshot", 1)
        if hasattr(self, "library"):
            self.library.scan(background=True)
        return path

    def chop(self, slot_key: str, count: int = 16, how: str = "even", sensitivity: float = 0.5,
             bpm: float | None = None, division: float = 0.25, snap: bool = False) -> int:
        """Chop the sample a sampler holds onto its pads: `count` equal parts
        ("even"), one pad per hit ("transients", `snap` to the beat grid),
        or a pad every `division` beats ("beats"). `bpm` defaults to the
        engine's tempo. Returns the pads used."""
        from .kit import chop

        sample = self.samples.get(slot_key)
        if sample is None:
            raise ValueError(f"no sample in {slot_key}")
        bpm = bpm or self.engine.bpm
        regions = chop(sample, count, how, sensitivity, bpm, division, snap)
        self.set_pads(slot_key, regions)
        return len(regions)

    def load_sample(self, slot_key: str, path, background: bool = False, done=None, stream: bool | None = None) -> None:
        """Load a WAV, FLAC or MP3 into a module that plays samples. Only that
        module goes quiet while it takes the new sample; the rest plays on.
        With `background`, the file is read on a thread and `done(sample or
        error)` is called when it is in (or failed).

        Into a "sampler", a sound longer than STREAM_SECONDS (or any, with
        `stream`) plays from disk through the stream pool and may be hours
        long; samples[slot_key] is then a StreamedSample (host/streams.py)."""
        slot = self.engine.slot(slot_key)

        def load():
            import ctypes as C
            go = stream
            if go is None:
                go = slot.module.id == "sampler" and load_sample(path, self.STREAM_SECONDS + 0.5).truncated
            old = self._sample_streams.pop(slot_key, None)
            if go:
                sample = self.streams.sample(path)
                sid = self.streams.add_raw(sample.raw_path, sample.frames, sample.sample_rate)
                buf = (C.c_float * 6)(7300.0, 0.0, 0.0, float(sample.sample_rate), -7301.0, float(sid))
                try:
                    self.engine.load_sample(slot.index, buf, 6, float(sample.sample_rate))
                except Exception:
                    self.streams.close(sid)
                    raise
                self._sample_streams[slot_key] = sid
                self._start_pins.pop(slot_key, None)
                self.samples[slot_key] = sample
                self._pin_starts(slot_key)
            else:
                sample = load_sample(path)
                self.engine.load_sample(slot.index, sample.data, sample.frames, sample.sample_rate)
            if old is not None:  # the module has let go of it: load_sample returned
                self.streams.close(old)
            self.samples[slot_key] = sample
            self.library.mark_used(path)
            log.info("loaded %s into %s (%.1fs%s)", path, slot_key, sample.seconds,
                     ", cut short" if sample.truncated else "")
            return sample

        if not background:
            load()
            return

        def run():
            try:
                result = load()
            except (OSError, ValueError, EOFError) as exc:
                result = exc
            finally:
                self.loading.discard(slot_key)
            if done:
                done(result)

        self.loading.add(slot_key)
        threading.Thread(target=run, name="pk-load", daemon=True).start()

    # -- speaking and singing (CHIMERA) ---------------------------------------
    def speak(self, slot_key: str | None, text: str, body: str = "male", pitch: float = 1.0,
              background: bool = True, done=None):
        """Speak English `text` into a sample (see speech.py), saved in the
        recordings folder and loaded into `slot_key` (None: just the file).
        Slow: by default it runs on a thread and calls `done(sample or error)`."""
        from . import speech
        return self._voice_job(slot_key, lambda: speech.say(text, body, pitch, int(self.engine.sample_rate)),
                               "SAY " + text, background, done)

    def sing(self, slot_key: str | None, lyrics: str, notes, bpm: float | None = None, body: str = "male",
             background: bool = True, done=None):
        """Sing `lyrics` on `notes` ((MIDI note, beats) pairs, 0 a rest) at
        `bpm` (default: the engine's tempo) into a sample, as speak does."""
        from . import speech
        bpm = bpm or self.engine.bpm or 120.0
        return self._voice_job(slot_key, lambda: speech.sing(lyrics, notes, bpm, body, int(self.engine.sample_rate)),
                               "SING " + lyrics, background, done)

    def tell(self, slot_key: str, text: str, rate: float = 1.0, pitch: float = 1.0) -> None:
        """Make a live CHIMERA "voice" module say `text` now: it talks with its
        own mouth (VoiceHead shows it). Planning takes a moment; the voice
        starts within about 25 ms of it."""
        from . import speech
        speech.tell(speech.voice_id(self.engine, slot_key), text, rate, pitch)
        self.told[slot_key] = text

    def _voice_job(self, slot_key, render, name: str, background: bool, done):
        from . import speech

        def work():
            sample = render()
            stem = "".join(c if c.isalnum() or c in " -" else "" for c in name)[:40].strip() or "VOICE"
            path = self.app.files.unique(self.recordings_dir, stem, ".wav")
            speech.save_wav(sample, path)
            if slot_key is not None:
                self.engine.load_sample(self.engine.slot(slot_key).index, sample.data, sample.frames,
                                        sample.sample_rate)
                self.samples[slot_key] = sample
            return sample

        if not background:
            return work()

        def run():
            try:
                result = work()
            except (OSError, ValueError) as exc:
                result = exc
            finally:
                if slot_key is not None:
                    self.loading.discard(slot_key)
            if done:
                done(result)

        if slot_key is not None:
            self.loading.add(slot_key)
        threading.Thread(target=run, name="pk-voice", daemon=True).start()
        return None

    # -- bouncing -------------------------------------------------------------
    def bounce(self, seconds: float, path=None, stems=False, prepare=None, before_block=None,
               background: bool = False, done=None, mix: bool = True):
        """Render `seconds` to WAV faster than real time (see audio.bounce):
        the mix, and with `stems` one file per mixer strip. The path defaults
        to a new name in the bounces folder. Returns the paths written, or
        with `background` runs on a thread and calls `done(paths or error)`."""
        from .bounce import bounce

        if self.bouncing:
            raise RuntimeError("already bouncing")
        if path is None:
            path = self.app.files.unique(self.bounces_dir, time.strftime("BOUNCE %Y%m%d %H%M%S"), ".wav")

        def work():
            self.bouncing = True
            try:
                return bounce(self, path, seconds, stems, prepare, before_block, mix)
            finally:
                self.bouncing = False

        if not background:
            return work()

        def run():
            try:
                result = work()
            except (OSError, ValueError, RuntimeError) as exc:
                log.exception("bounce")
                result = exc
            if done:
                done(result)

        self.bouncing = True  # before the thread starts: a second press must not get in
        threading.Thread(target=run, name="pk-bounce", daemon=True).start()
        return None

    def resample(self, slot_key: str, seconds: float, strip: str | None = None, prepare=None,
                 before_block=None, chop: str | None = None):
        """Bounce the mix (or one mixer strip) for `seconds` and load it into
        the sampler-like module `slot_key`: make a sound, then play it. The
        take is kept in recordings/. `chop` ("transients", "beats" ...) cuts
        it onto pads straight away. Returns the path."""
        path = self.app.files.unique(self.recordings_dir, time.strftime("RESAMPLE %Y%m%d %H%M%S"), ".wav")
        paths = self.bounce(seconds, path, [strip] if strip else False, prepare, before_block, mix=strip is None)
        take = paths[0]
        if strip:  # the stem's own name: keep just that file, under the take's name
            Path(take).replace(path)
            take = path
        self.load_sample(slot_key, take)
        if chop:
            self.chop(slot_key, 16, chop)
        return Path(take)

    def autosample(self, source: str, dest: str, notes=None, velocities=(0.8,), hold: float = 1.5,
                   release: float = 1.0, name: str | None = None, background: bool = False, done=None):
        """Freeze a slot's sound into a multisample: play `source` at each of
        `notes` (default every 6th key from C2 to C7) and `velocities`, cut
        the notes into files in samples/autosampled/<name>/ and load them into
        the "multi" slot `dest` (see host/autosample.py). Returns the zones,
        or with `background` runs on a thread and calls `done(zones or error)`."""
        from .autosample import autosample, safe_name

        if self.engine.slot(dest).module.id != "multi":
            raise ValueError(f"{dest} is not a multi slot")
        if source == dest:
            raise ValueError("a slot cannot sample itself")
        if not self.engine.slot(source).module.accepts_notes:
            raise ValueError(f"{source} does not play notes")
        notes = list(notes) if notes is not None else list(range(36, 97, 6))
        from .multisample import MAX_ZONES
        if not notes or not velocities:
            raise ValueError("no notes to sample")
        if len(notes) * len(velocities) > MAX_ZONES:
            raise ValueError(f"at most {MAX_ZONES} notes and layers together")
        if self.bouncing:
            raise RuntimeError("already bouncing")
        name = safe_name(name or source.title())
        folder = self.app.files.unique(self.samples_dir / "autosampled", name, "")

        def work():
            paths = autosample(self, source, Path(folder), name, notes, list(velocities), hold, release)
            return paths

        def load(paths):
            zones = self.load_multisample(dest, [str(p) for p in paths])
            if hasattr(self, "library"):
                self.library.scan(background=True)
            return zones

        if not background:
            return load(work())

        def run():
            try:
                result = load(work())
            except (OSError, ValueError, RuntimeError) as exc:
                log.exception("autosample")
                result = exc
            if done:
                done(result)

        self.bouncing = True  # a second press must not get in before the thread starts
        threading.Thread(target=lambda: (setattr(self, "bouncing", False), run()), name="pk-autosample",
                         daemon=True).start()
        return None

    # -- editing samples -------------------------------------------------------
    def edit_sample(self, slot_key: str, op: str, **kw) -> Path:
        """Edit the sample a module holds: "trim" (to the sampler's START and
        END, or `start`/`end`), "normalize", "fade" (`fade_in`/`fade_out`
        seconds), "reverse" or "gain" (`db`). The result is a new file in
        samples/edits; the original is never touched. One undo step puts
        the previous sample (and START/END) back. Returns the new path."""
        from . import edit
        from .kit import write_wav

        sample = self.samples.get(slot_key)
        if sample is None:
            raise ValueError(f"no sample in {slot_key}")
        p = self.params
        bounds = [f"{slot_key}.start", f"{slot_key}.end"]
        has_bounds = all(b in p for b in bounds)
        if op == "trim":
            a = kw.get("start", p[bounds[0]].value if has_bounds else 0.0)
            b = kw.get("end", p[bounds[1]].value if has_bounds else 1.0)
            new = edit.trim(sample, a, b)
        elif op == "normalize":
            new = edit.normalize(sample, kw.get("to_db", -0.3))
        elif op == "fade":
            new = edit.fade(sample, kw.get("fade_in", 0.01), kw.get("fade_out", 0.05))
        elif op == "reverse":
            new = edit.reverse(sample)
        elif op == "gain":
            new = edit.gain(sample, kw.get("db", 0.0))
        else:
            raise ValueError(f"unknown edit {op!r}")
        stem = Path(sample.path).stem.split(" EDIT")[0] if sample.path else slot_key.upper()
        folder = self.samples_dir / "edits"
        folder.mkdir(parents=True, exist_ok=True)
        path = self.app.files.unique(folder, f"{stem} EDIT {op.upper()}", ".wav")
        write_wav(path, new.data, new.frames, new.sample_rate)
        old_path = sample.path
        old_bounds = [p[b].value for b in bounds] if has_bounds else None

        def put(src, bvals):
            self.load_sample(slot_key, src)
            if bvals is not None:
                for b, v in zip(bounds, bvals):
                    p[b].value = v
                    p[b]._send(v)

        with self.app.history.paused():
            put(path, [0.0, 1.0] if (op == "trim" and has_bounds) else old_bounds)
        new_bounds = [p[b].value for b in bounds] if has_bounds else None
        self.app.history.record(f"{op} {slot_key}", lambda: put(old_path, old_bounds),
                                lambda: put(path, new_bounds))
        return path

    # -- audio input -----------------------------------------------------------
    def add_input(self, key: str = "input", channel=0):
        """Put the device's input on a mixer channel (give the channel a strip
        to monitor and route it). Needs Audio(app, inputs=1 or 2)."""
        slot = self.engine.add_input(channel, key)
        self.params.register_slot(slot)
        return slot

    @property
    def has_input(self) -> bool:
        return bool(getattr(self.backend, "inputs", 0))

    def sample_input(self, slot_key: str) -> Path:
        """Start recording the input; `stop_sampling` loads it into the slot."""
        if not self.has_input:
            raise OSError("no audio input is open")
        self.stop_sampling(load=False)
        path = self.app.files.unique(self.recordings_dir, time.strftime("IN %Y%m%d %H%M%S"), ".wav")
        self.backend.start_recording(path, source="input")
        self.sampling = (slot_key, path)
        return path

    def stop_sampling(self, load: bool = True, done=None) -> None:
        if not self.sampling:
            return
        slot_key, path = self.sampling
        self.sampling = None
        self.backend.stop_recording("input")
        if load:
            self.load_sample(slot_key, path, background=True, done=done)

    def start_tuner(self):
        """Listen to the input and return a Tuner: read `tuner.pitch` (name,
        cents) as often as the screen wants. stop_tuner ends it."""
        from .pitch import Tuner

        self.stop_tuner()
        if not self.has_input:
            raise OSError("no audio input is open")
        self.tuner = Tuner(self.backend.sample_rate)
        self.backend.watch_input(self.tuner.feed)
        return self.tuner

    def stop_tuner(self) -> None:
        t = self.tuner
        if t is not None:
            self.backend.unwatch_input(t.feed)
            self.tuner = None

    # -- playing notes -------------------------------------------------------
    def _where(self, slot: str | None = None) -> dict:
        key = slot or self.note_slot
        return {"slot": self.engine.slot(key).index} if key else {}

    # -- keys: zones and chords ----------------------------------------------
    def set_key_zones(self, zones) -> None:
        """Split or layer the keys played by hand across slots: a list of
        (slot, low, high) or (slot, low, high, transpose), or dicts with those
        names; overlapping zones layer. [] puts every key back on note_slot.
        Sequenced notes and notes for a slot are not changed."""
        out = []
        for z in zones or []:
            if isinstance(z, dict):
                slot, lo, hi, tr = z["slot"], z.get("low", 0), z.get("high", 127), z.get("transpose", 0)
            else:
                slot, lo, hi, tr = (tuple(z) + (0,))[:4]
            self.engine.slot(slot)   # an unknown slot fails here, not when a key is played
            out.append({"slot": slot, "low": max(0, int(lo)), "high": min(127, int(hi)), "transpose": int(tr)})
        self.key_zones = out

    def set_chord_keys(self, kind: str) -> None:
        """One key plays a chord: OFF, POWER, OCTAVE, TRIAD, SEVENTH (both in
        the scale lock's key and scale when it is on), SUS or STACK."""
        from .scales import CHORDS
        if kind.upper() not in CHORDS:
            raise ValueError(f"chord one of {', '.join(CHORDS)}")
        self.chord_keys = kind.upper()

    def _load_keys(self, d) -> None:
        d = d or {}
        try:
            self.set_key_zones([z for z in d.get("zones", []) if self.engine.has_slot(z.get("slot", ""))])
            self.set_chord_keys(d.get("chord", "OFF"))
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("keys in the project: %s", exc)

    def _fan(self, key: int, note: int) -> list:
        """[(where, note)] a key sounds with zones and chord keys: each zone
        holding the key (by the key pressed) gets the chord, transposed."""
        from .scales import chord
        lock = self.scale_lock
        notes = chord(note, self.chord_keys, lock[0] if lock else None, lock[1] if lock else None)
        zones = [z for z in self.key_zones if z["low"] <= key <= z["high"]]
        if self.key_zones and not zones:
            return []
        wheres = [({"slot": self.engine.slot(z["slot"]).index}, z["transpose"]) for z in zones] or \
                 [(self._where(), 0)]
        return [(w, max(0, min(127, n + tr))) for w, tr in wheres for n in notes]

    def note_on(self, note: int, velocity: float = 1.0, slot: str | None = None) -> None:
        """Start a note (middle C = 60), for `note_slot` or the given slot.
        Safe from any thread."""
        key = note
        self._sustained.discard(note)
        if slot is None and self.scale_lock is not None:
            played = self._lock_note(note)
            self._locked[note] = played
            note = played
        self.held_notes.add(note)
        velocity = max(0.0, min(1.0, velocity))
        kf = self.key_filter
        if slot is None and kf is not None and kf(note, velocity):
            return
        if slot is None and (self.key_zones or self.chord_keys != "OFF"):
            outs = self._fan(key, note)
            self._fanned[key] = outs
            for where, n in outs:
                self.engine.note_on(n, velocity, **where)
        else:
            self.engine.note_on(note, velocity, **self._where(slot))
        for fn in self.note_listeners:
            fn(note, velocity)

    def note_off(self, note: int, slot: str | None = None) -> None:
        if slot is None and note in self._fanned:   # a key that went out to zones or as a chord
            outs = self._fanned.pop(note)
            self.held_notes.discard(self._locked.pop(note, note))
            for where, n in outs:
                if self._sustain:
                    self._sustained_fan.append((where, n))
                else:
                    self.engine.note_off(n, **where)
            return
        if slot is None and note in self._locked:
            note = self._locked.pop(note)
            if note in self._locked.values():   # another key still holds the note it snapped to
                return
        self.held_notes.discard(note)
        kf = self.key_filter
        if slot is None and kf is not None and kf(note, None):
            return
        if self._sustain:
            self._sustained.add(note)  # the pedal keeps it sounding
        else:
            self.engine.note_off(note, **self._where(slot))

    def set_scale_lock(self, key: int | None, scale: str = "MAJOR", mode: str = "SNAP") -> None:
        """Hold the keys played by hand (pads, keyboard, MIDI) to a scale.
        SNAP: a key out of the scale plays the nearest scale note. FOLD: every
        key is a step of the scale (middle C the key's root), so there are no
        wrong keys. key=None lets go. Sequenced notes are not changed."""
        from .scales import SCALES
        if key is None:
            self.scale_lock = None
            return
        if scale not in SCALES or mode.upper() not in ("SNAP", "FOLD"):
            raise ValueError(f"scale one of {', '.join(SCALES)}; mode SNAP or FOLD")
        self.scale_lock = (int(key) % 12, scale, mode.upper())

    def _lock_note(self, note: int) -> int:
        from .scales import fold, snap
        key, scale, mode = self.scale_lock
        return fold(note, key, scale) if mode == "FOLD" else snap(note, key, scale)

    def all_notes_off(self) -> None:
        self._fanned.clear()
        self._sustained_fan.clear()
        self._locked.clear()
        self.held_notes.clear()
        self._sustained.clear()
        self.engine.all_notes_off()

    def sustain(self, down: bool) -> None:
        self._sustain = bool(down)
        if not down:
            for note in list(self._sustained):
                self.engine.note_off(note, **self._where())
            self._sustained.clear()
            for where, n in self._sustained_fan:
                self.engine.note_off(n, **where)
            self._sustained_fan.clear()

    # -- per-note expression (MPE) ---------------------------------------------
    @property
    def mpe(self) -> bool:
        """MIDI in as MPE: channels 2-16 each carry one note's bend,
        pressure and slide (CC74). A setting: it stays for the controller."""
        return bool(self.app.settings["midi.mpe"])

    @mpe.setter
    def mpe(self, on: bool) -> None:
        self.app.settings["midi.mpe"] = bool(on)

    def _sounding(self, key: int) -> int:
        return self._locked.get(key, key)

    def note_bend(self, note: int, semitones: float, slot: str | None = None) -> None:
        """Bend one held note only (the key pressed; scale lock followed)."""
        self.engine.note_bend(self._sounding(note) if slot is None else note, semitones, **self._where(slot))

    def note_pressure(self, note: int, value: float, slot: str | None = None) -> None:
        self.engine.pressure(max(0.0, min(1.0, value)), self._sounding(note) if slot is None else note,
                             **self._where(slot))

    def note_slide(self, note: int, value: float, slot: str | None = None) -> None:
        """The third dimension (MPE's CC74), 0..1: the mod matrix's SLIDE."""
        self.engine.slide(self._sounding(note) if slot is None else note, max(0.0, min(1.0, value)),
                          **self._where(slot))

    def _mpe_message(self, msg) -> bool:
        """MPE's lower zone: channel 1 is the instrument's, channels 2-16
        carry one note each. Takes the member channels' messages."""
        ch = msg.channel
        if not self.mpe or ch == 0:
            return False
        if msg.kind == "note_on" and msg.b > 0:
            self._mpe_note[ch] = msg.a
            self.note_on(msg.a, msg.b / 127.0)
            if self._mpe_bend.get(ch):
                self.note_bend(msg.a, self._mpe_bend[ch])
            return True
        if msg.kind in ("note_on", "note_off"):
            if self._mpe_note.get(ch) == msg.a:
                del self._mpe_note[ch]
            self.note_off(msg.a)
            return True
        note = self._mpe_note.get(ch)
        if msg.kind == "bend":
            semis = ((msg.a | (msg.b << 7)) - 8192) / 8192.0 * self.mpe_bend_range
            self._mpe_bend[ch] = semis
            if note is not None:
                self.note_bend(note, semis)
            return True
        if msg.kind == "chan_at":
            if note is not None:
                self.note_pressure(note, msg.a / 127.0)
            return True
        if msg.kind == "cc" and msg.a == 74:
            if note is not None:
                self.note_slide(note, msg.b / 127.0)
            return True
        return False

    def _midi_note(self, msg) -> None:
        """Runs on the MIDI thread, so notes do not wait for the next video frame."""
        if self.mpe and self._mpe_message(msg):
            return
        if msg.kind == "note_on" and msg.b > 0:
            self.note_on(msg.a, msg.b / 127.0)
        elif msg.kind in ("note_on", "note_off"):
            self.note_off(msg.a)
        elif msg.kind == "bend":
            self.engine.bend(((msg.a | (msg.b << 7)) - 8192) / 8192.0 * self.bend_range, **self._where())
        elif msg.kind == "cc" and msg.a == 64:
            self.sustain(msg.b >= 64)
        elif msg.kind == "cc" and msg.a == 1:          # the mod wheel, for the mod matrix
            self.engine.set_control(0, msg.b / 127.0)
        elif msg.kind == "chan_at":                     # pressure, for the mod matrix and engines that want it
            self.engine.pressure(msg.a / 127.0, -1, **self._where())
        elif msg.kind == "cc" and msg.a in (120, 123):
            self.all_notes_off()

    # -- project files -------------------------------------------------------
    def _load_params(self, values) -> None:
        unknown = self.params.load_dict(values or {})
        if unknown:
            log.info("project has %d parameters this app does not: %s", len(unknown), unknown[:8])

    def _dump_samples(self) -> dict:
        return {key: self.app.relative(s.path) for key, s in self.samples.items()}

    def _load_samples(self, stored) -> None:
        for key, rel in (stored or {}).items():
            try:
                self.load_sample(key, self.app.resolve(rel))
            except (OSError, ValueError, KeyError, EOFError) as exc:
                self.app.toast(f"Missing sample: {Path(rel).name}")
                log.warning("sample %s: %s", rel, exc)

    # -- menu ----------------------------------------------------------------
    def _menu_items(self) -> list:
        app = self.app
        items = []

        def loaded_into(key):
            def loaded(result):
                if isinstance(result, Exception):
                    app.toast(f"Cannot load: {result}")
                    return
                note = ""
                try:
                    found = self._auto_root(key)
                    note = f", root {found}" if found else ""
                except Exception:  # detection must never spoil a load
                    log.exception("root detection")
                app.toast(f"Loaded {result.seconds:.1f}s" + (" (cut short)" if result.truncated else "") + note)
            return loaded

        def pick_sample(slot):
            def chosen(path):
                app.toast("Loading...")
                self.load_sample(slot.key, path, background=True, done=loaded_into(slot.key))
            from ..ui.browser import SampleBrowser
            app.push(SampleBrowser(f"Sample for {slot.key}", chosen))
            return True

        def start_sampling(slot):
            self.sample_input(slot.key)
            app.toast(f"Sampling into {slot.key}...")
            return True

        def toggle_record():
            if self.backend.recording:
                self.backend.stop_recording()
                app.toast("Recording saved")
            else:
                path = app.files.unique(self.recordings_dir, time.strftime("REC %Y%m%d %H%M%S"), ".wav")
                self.backend.start_recording(path)
                app.toast("Recording...")

        takers = [s for s in self.engine.slots if s.module.accepts_sample]
        items += [(f"Load sample ({s.key})", lambda s=s: pick_sample(s)) for s in takers]
        multis = [s for s in self.engine.slots if s.module.id == "multi"]
        if multis:
            def freeze(src, dst):
                def finished(result):
                    if isinstance(result, Exception):
                        app.toast(f"Cannot autosample: {result}")
                    else:
                        app.toast(f"{src.key} frozen into {dst.key}: {len(result)} notes")
                app.toast(f"Autosampling {src.key}...")
                self.autosample(src.key, dst.key, background=True, done=finished)
                return True
            items += [(f"Autosample {s.key} into {m.key}", lambda s=s, m=m: freeze(s, m))
                      for s in self.engine.slots if s.module.accepts_notes and s.module.id != "multi"
                      for m in multis[:1]]
        from . import speech
        if speech.available():
            def speak_into(slot):
                def said(result):
                    if isinstance(result, Exception):
                        app.toast(f"Cannot speak: {result}")
                    else:
                        app.toast(f"Said it: {result.seconds:.1f}s in {slot.key}")

                def typed(text):
                    text = text.replace("_", " ").strip()   # the keyboard's _ is a space
                    if text:
                        app.toast("Speaking...")
                        self.speak(slot.key, text, done=said)
                from ...core.ui import TextEntry
                app.push(TextEntry("Say (_ for a space)", "", typed, max_len=60))
                return True
            items += [(f"Speak into ({s.key})", lambda s=s: speak_into(s)) for s in takers]
        def kit_from_folder(slot):
            def chosen(path):
                files = sorted(f for f in Path(path).parent.iterdir()
                               if f.suffix.lower() in EXTENSIONS and not f.name.startswith("."))[:16]
                try:
                    self.load_kit(slot.key, files, Path(path).parent.name.upper())
                    app.toast(f"Kit of {len(files)} from {Path(path).parent.name}")
                except (OSError, ValueError) as exc:
                    app.toast(f"Cannot make a kit: {exc}")
            from ..ui.browser import SampleBrowser
            app.push(SampleBrowser("Kit: any file in the folder", chosen))
            return True

        def chop_items(slot):
            def go(count, how):
                def run():
                    try:
                        n = self.chop(slot.key, count, how)
                        app.toast(f"{n} pads")
                    except ValueError as exc:
                        app.toast(str(exc))
                    return True
                return run
            def beats(division, snap=False, how="beats"):
                def run():
                    try:
                        n = self.chop(slot.key, 16, how, division=division, snap=snap)
                        app.toast(f"{n} pads at {self.engine.bpm:.0f} BPM")
                    except ValueError as exc:
                        app.toast(str(exc))
                    return True
                return run
            return [("Chop at hits", go(16, "transients")),
                    ("Chop at hits, on the beat", beats(0.25, True, "transients")),
                    ("Chop every 1/16", beats(0.25)), ("Chop every 1/8", beats(0.5)),
                    ("Chop every beat", beats(1.0)),
                    ("Chop into 16", go(16, "even")), ("Chop into 8", go(8, "even")),
                    ("Chop into 4", go(4, "even"))]

        def edit_items(slot):
            def go(op, label, **kw):
                def run():
                    try:
                        self.edit_sample(slot.key, op, **kw)
                        app.toast(label)
                    except (OSError, ValueError) as exc:
                        app.toast(f"Cannot edit: {exc}")
                    return True
                return run
            items_ = []
            if f"{slot.key}.start" in self.params:
                items_.append(("Trim to START-END", go("trim", "Trimmed")))
            items_ += [("Normalize", go("normalize", "Normalized")),
                       ("Fade in and out", go("fade", "Faded", fade_in=0.01, fade_out=0.05)),
                       ("Reverse", go("reverse", "Reversed")),
                       ("Gain -6 dB", go("gain", "-6 dB", db=-6.0)), ("Gain +6 dB", go("gain", "+6 dB", db=6.0))]
            return items_

        for s in takers:
            if s.key in self.samples:
                items.append((f"Edit sample ({s.key})",
                              lambda s=s: app.push(ui.Menu(f"Edit {s.key}", edit_items(s))) or True))
        for s in self.engine.slots:  # the sampler's pads
            if s.module.id == "sampler":
                items.append((f"Kit from folder ({s.key})", lambda s=s: kit_from_folder(s)))
                if s.key in self.samples:
                    def find_root(s=s):
                        found = self.detect_root(s.key)
                        app.toast(f"Root {found}" + (" (unsure)" if found.confidence < AUTO_ROOT_CONFIDENCE else "")
                                  if found else "No clear pitch")
                        return True

                    def pads_to(s=s):
                        n = self.tune_pads(s.key, int(self.params[f"{s.key}.root"].value))
                        app.toast(f"Tuned {n} pads")
                        return True
                    items.append((f"Detect root ({s.key})", find_root))
                    items.append((f"Tune pads to root ({s.key})", pads_to))
                if s.key in self.samples:
                    items.append((f"Chop to pads ({s.key})",
                                  lambda s=s: app.push(ui.Menu(f"Chop {s.key}", chop_items(s))) or True))
        if self.sampling:
            items.append((f"Stop sampling ({self.sampling[0]})",
                          lambda key=self.sampling[0]: self.stop_sampling(done=loaded_into(key)) or True))
        elif self.has_input:
            items += [(f"Sample input ({s.key})", lambda s=s: start_sampling(s)) for s in takers]
        if self.held_notes or self._sustained:
            items.append(("All notes off", lambda: self.all_notes_off() or True))
        items.append(("Stop recording" if self.backend.recording else "Record output", toggle_record))
        if self.midi:
            items.append(("MIDI", lambda: app.push(ui.Menu("MIDI", self._midi_items)) or True))
        return items

    def _midi_items(self) -> list:
        midi = self.midi
        items = [(f"Port: {n}", lambda: True) for n in midi.port_names()]
        if not items:
            items.append(("No MIDI ports connected", lambda: True))
        if midi.bpm:
            items.append((f"Clock in: {midi.bpm:.1f} BPM", lambda: True))
        if not os.path.isdir("/dev/snd"):  # desktops: PortMidi cannot notice new devices by itself
            items.append(("Rescan MIDI devices", self._midi_rescan))
        items.append(("Bluetooth: scan and connect", self._ble_scan))
        if self.mixer.strips:
            now = self.surface.name if self.surface else "off"
            items.append((f"Control surface: {now}", self._cycle_surface))
        items.append((f"Clear {len(midi.bindings)} CC bindings", self._clear_bindings))
        return items

    def _cycle_surface(self):
        """off -> generic -> mackie -> off, remembered between launches."""
        order = ["off", "generic", "mackie"]
        now = self.surface.name if self.surface else "off"
        nxt = order[(order.index(now) + 1) % len(order)] if now in order else "off"
        if nxt == "off":
            self.remove_surface()
        else:
            self.add_surface(nxt)
        self.app.toast(f"Control surface: {nxt}")
        return True

    def _midi_rescan(self):
        found = self.midi.rescan_desktop()
        self.app.toast(f"{len(found)} MIDI device{'s' if len(found) != 1 else ''} found")
        return True

    def _clear_bindings(self):
        self.midi.bindings = {}
        self.midi._save()
        self.app.toast("Bindings cleared")
        return True

    def _ble_scan(self):
        app = self.app

        def work():
            try:
                from .blemidi import BleMidi
                self._ble = self._ble or BleMidi()
                found = self._ble.scan(6.0)
                if not found:
                    app.toast("No Bluetooth MIDI devices found", 3.0)
                    return
                path, name = found[0]
                self.midi.add_port(f"ble:{path}", self._ble.connect(path))
                app.toast(f"Connected {name}", 3.0)
            except Exception as exc:  # BlueZ failures come in many shapes
                log.exception("bluetooth midi")
                app.toast(f"Bluetooth: {exc}", 4.0)

        app.toast("Scanning for 6 seconds...", 6.0)
        threading.Thread(target=work, name="pk-ble-scan", daemon=True).start()
        return True

    # -- lifecycle -------------------------------------------------------------
    def _frame(self) -> None:
        self.midi.rescan_wired()
        self.midi.poll()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.stop_tuner()
        self.backend.stop()
        if self.midi:
            self.midi.close()
        self.library.close()
        if self._streams is not None:
            self._streams.stop()  # before the engine: its loader reads into the engine's pool
        held = list(self.samples.values()) + [z.sample for zs in self.multisamples.values() for z in zs]
        held += [z.sample for zs in self.prism_parts.live.values() for z in zs]
        for sample in held:  # streamed samples map their cached files: let them go
            if hasattr(sample, "close"):
                sample.close()
        self.engine.close()
        if self.tape is not None:
            self.tape.close()     # after the engine: the module pointed into it

