"""ctypes bindings for the native engine and module libraries."""
from __future__ import annotations

import ctypes as C
import os
import platform
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

ABI_VERSION = 3
SLOT_MASTER = -1
MAX_LFOS = 4
TARGET_PITCH = -1
(LFO_SHAPE, LFO_RATE, LFO_DEPTH, LFO_TARGET_SLOT, LFO_TARGET_PARAM, LFO_RETRIG, LFO_SYNC, LFO_SOURCE, LFO_FADE,
 LFO_TARGET2_SLOT, LFO_TARGET2_PARAM, LFO_DEPTH2) = range(12)
# note values for anything that follows the tempo: names and lengths in beats (index 0 = off)
DIVISIONS = ("OFF", "1/32", "1/16T", "1/16", "1/8T", "1/16D", "1/8", "1/4T", "1/8D", "1/4", "1/2T", "1/4D",
             "1/2", "1 BAR", "2 BAR", "4 BAR")
DIVISION_BEATS = (0.0, 0.125, 1 / 6, 0.25, 1 / 3, 0.375, 0.5, 2 / 3, 0.75, 1.0, 4 / 3, 1.5, 2.0, 4.0, 8.0, 16.0)
SHAPES = ("SINE", "TRI", "SAW", "SQUARE", "RANDOM", "DRIFT", "RAMP", "EXP", "BLIP")
SOURCES = ("WAVE", "INPUT", "MIX", "NOTES", "VELOCITY", "ENVELOPE")


CHANNELS, BUSES, MAX_OUTPUTS = 8, 2, 16
WHERE_MASTER = 32


def where(place) -> int:
    """A place for a module: a channel number (0-7), "a" or "b" for a send
    bus, or "master" for the master chain."""
    if isinstance(place, int) and 0 <= place < CHANNELS:
        return place
    if place in ("a", "b", "A", "B"):
        return 16 + "ab".index(place.lower())
    if place == "master":
        return WHERE_MASTER
    raise ValueError(f"no such place: {place!r} (a channel 0-{CHANNELS - 1}, 'a', 'b' or 'master')")


MAX_ROUTES = 16
ROUTE_SOURCE, ROUTE_SLOT, ROUTE_PARAM, ROUTE_AMOUNT = range(4)
MOD_SOURCES = ("OFF", "VELOCITY", "KEY", "PRESSURE", "RANDOM", "BEND", "WHEEL", "LFO1", "LFO2", "LFO3", "LFO4",
               "NOTES", "INPUT", "MIX", "CONTROL2", "CONTROL3", "CONTROL4", "SLIDE")


def route_slot(i: int) -> int:
    return -30 - i


def lfo_slot(i: int) -> int:
    """The engine slot number LFO i is set through."""
    return -10 - i


SLOT_ALL = -2  # events: every module that takes them
EV_NOTE_ON, EV_NOTE_OFF, EV_ALL_OFF, EV_BEND, EV_PRESSURE = 1, 2, 3, 4, 5
EV_NOTE_BEND, EV_TUNE, EV_SLIDE, EV_POLYPHONY, EV_CONTROL = 6, 7, 8, 9, 10
PARAM_LOG, PARAM_STEPPED, PARAM_TOGGLE = 1, 2, 4


def platform_tag() -> str:
    machine = platform.machine().lower()
    machine = {"arm64": "aarch64", "amd64": "x86_64"}.get(machine, machine)
    system = "darwin" if sys.platform == "darwin" else ("windows" if sys.platform == "win32" else "linux")
    return f"{system}-{machine}"


def lib_ext(tag: str | None = None) -> str:
    tag = tag or platform_tag()
    return ".dylib" if tag.startswith("darwin") else (".dll" if tag.startswith("windows") else ".so")


LIB_EXT = lib_ext()


def native_dir() -> Path:
    override = os.environ.get("PK_NATIVE_DIR")
    return Path(override) if override else Path(__file__).parent.parent / "_native" / platform_tag()


class _ParamInfo(C.Structure):
    _fields_ = [("id", C.c_char_p), ("label", C.c_char_p), ("unit", C.c_char_p),
                ("min", C.c_float), ("max", C.c_float), ("default", C.c_float), ("flags", C.c_int)]


class _ModuleDesc(C.Structure):
    _fields_ = [("abi", C.c_int), ("id", C.c_char_p), ("name", C.c_char_p), ("kind", C.c_int),
                ("num_params", C.c_int), ("params", C.POINTER(_ParamInfo)),
                ("create", C.c_void_p), ("destroy", C.c_void_p), ("reset", C.c_void_p),
                ("set_param", C.c_void_p), ("process", C.c_void_p),
                ("load_sample", C.c_void_p), ("readout", C.c_void_p), ("event", C.c_void_p)]


class _Event(C.Structure):
    _fields_ = [("type", C.c_int), ("note", C.c_int), ("channel", C.c_int), ("value", C.c_float)]


@dataclass(frozen=True)
class ParamSpec:
    index: int
    id: str
    label: str
    unit: str
    min: float
    max: float
    default: float
    flags: int
    choices: tuple = ()  # names for the steps of a stepped parameter

    @property
    def log(self) -> bool:
        return bool(self.flags & PARAM_LOG)

    @property
    def stepped(self) -> bool:
        return bool(self.flags & (PARAM_STEPPED | PARAM_TOGGLE))


@dataclass(frozen=True)
class ModuleSpec:
    id: str
    name: str
    kind: int  # 0 source, 1 effect
    params: tuple
    accepts_sample: bool
    _ptr: object = None
    accepts_notes: bool = False


@dataclass
class Slot:
    index: int
    key: str
    module: ModuleSpec
    where: int = 0  # the channel, bus (16, 17) or master chain (32) it runs in


def _param_spec(k: int, info) -> ParamSpec:
    """A stepped parameter can name its steps in its unit: "STACK|TWIN|FAN"."""
    unit = info.unit.decode()
    choices = tuple(unit.split("|")) if "|" in unit else ()
    return ParamSpec(k, info.id.decode(), info.label.decode(), "" if choices else unit,
                     info.min, info.max, info.default, info.flags, choices)


class NativeError(RuntimeError):
    pass


def _load_core() -> C.CDLL:
    path = native_dir() / f"libpocketry{LIB_EXT}"
    if not path.exists():
        raise NativeError(f"{path} not found. Run: python3 tools/build_native.py")
    lib = C.CDLL(str(path))
    f32p, i16p, vp = C.POINTER(C.c_float), C.POINTER(C.c_int16), C.c_void_p
    sigs = {
        "pk_abi_version": (C.c_int, []),
        "pk_engine_create": (vp, [C.c_float, C.c_int]),
        "pk_engine_destroy": (None, [vp]),
        "pk_engine_add": (C.c_int, [vp, C.POINTER(_ModuleDesc)]),
        "pk_engine_add_to": (C.c_int, [vp, C.POINTER(_ModuleDesc), C.c_int]),
        "pk_engine_add_strip": (C.c_int, [vp, C.c_int]),
        "pk_strip_desc": (C.POINTER(_ModuleDesc), []),
        "pk_engine_add_input": (C.c_int, [vp, C.c_int]),
        "pk_input_desc": (C.POINTER(_ModuleDesc), []),
        "pk_engine_render_duplex": (None, [vp, vp, C.c_int, C.c_int, vp, C.c_int]),
        "pk_engine_slot_where": (C.c_int, [vp, C.c_int]),
        "pk_engine_render_multi": (None, [vp, vp, C.c_int, C.c_int]),
        "pk_engine_load_sample": (C.c_int, [vp, C.c_int, f32p, C.c_int, C.c_float]),
        "pk_engine_reset": (None, [vp]),
        "pk_engine_reset_slot": (C.c_int, [vp, C.c_int]),
        "pk_engine_audition": (C.c_uint, [vp, vp, C.c_int, C.c_float, C.c_float]),
        "pk_engine_audition_done": (C.c_uint, [vp]),
        "pk_engine_audition_where": (C.c_float, [vp]),
        "pk_engine_set_param": (C.c_int, [vp, C.c_int, C.c_int, C.c_float]),
        "pk_engine_get_param": (C.c_float, [vp, C.c_int, C.c_int]),
        "pk_engine_set_bypass": (None, [vp, C.c_int, C.c_int]),
        "pk_engine_render_f32": (None, [vp, f32p, C.c_int]),
        "pk_engine_render_s16": (None, [vp, i16p, C.c_int]),
        "pk_engine_peak": (C.c_float, [vp, C.c_int]),
        "pk_engine_dropped": (C.c_uint, [vp]),
        "pk_engine_readout": (C.c_float, [vp, C.c_int, C.c_int]),
        "pk_engine_stream_pool": (C.c_int, [vp, C.c_int]),
        "pk_engine_stream_add": (C.c_int, [vp, C.c_char_p, C.c_int, C.c_int]),
        "pk_engine_stream_remove": (None, [vp, C.c_int]),
        "pk_engine_stream_pin": (C.c_int, [vp, C.c_int, C.c_int, C.c_int]),
        "pk_engine_stream_unpin": (C.c_int, [vp, C.c_int, C.c_int, C.c_int]),
        "pk_engine_stream_service": (C.c_int, [vp, C.c_int]),
        "pk_engine_stream_stats": (None, [vp, C.POINTER(C.c_int)]),
        "pk_engine_send_event": (C.c_int, [vp, C.c_int, C.POINTER(_Event), C.c_uint64]),
        "pk_engine_frames": (C.c_uint64, [vp]),
        "pk_f32_to_mono_f32": (None, [C.POINTER(C.c_float), C.c_int, C.c_int, C.POINTER(C.c_float)]),
        "pk_f32_to_side_f32": (None, [C.POINTER(C.c_float), C.c_int, C.POINTER(C.c_float)]),
        "pk_f32_to_s16": (None, [vp, C.c_int, vp]),
        "pk_pair_to_s16": (None, [vp, C.c_int, C.c_int, C.c_int, vp]),
        "pk_engine_set_param_at": (C.c_int, [vp, C.c_int, C.c_int, C.c_float, C.c_uint64, C.c_int]),
        "pk_engine_clear_events": (C.c_int, [vp, C.c_int]),
        "pk_engine_lfo_value": (C.c_float, [vp, C.c_int]),
        "pk_engine_set_control": (None, [vp, C.c_int, C.c_float]),
        "pk_engine_mod_source": (C.c_float, [vp, C.c_int, C.c_int]),
        "pk_engine_set_tuning": (C.c_int, [vp, C.c_int, C.POINTER(C.c_float)]),
        "pk_engine_load": (C.c_float, [vp, C.c_int]),
        "pk_engine_sharing": (C.c_float, [vp]),
        "pk_engine_set_threads": (C.c_int, [vp, C.c_int]),
        "pk_engine_lfo_phase": (C.c_float, [vp, C.c_int]),
        "pk_engine_set_tempo": (C.c_int, [vp, C.c_float, C.c_uint64, C.c_double]),
        "pk_engine_beat": (C.c_double, [vp]),
        "pk_engine_bpm": (C.c_float, [vp]),
        "pk_engine_param_live": (C.c_float, [vp, C.c_int, C.c_int]),
        "pk_s16_to_mono_f32": (None, [i16p, C.c_int, C.c_int, f32p]),
        "pk_peaks": (None, [f32p, C.c_int, f32p, C.c_int]),
        "pk_resample": (None, [f32p, C.c_int, C.c_double, f32p, C.c_int]),
        "pk_gain_ramp": (None, [f32p, C.c_int, C.c_float, C.c_float]),
        "pk_reverse": (None, [f32p, C.c_int]),
        "pk_yin": (C.c_float, [f32p, C.c_int, C.c_float, C.c_float, C.c_float, C.POINTER(C.c_float)]),
    }
    for name, (res, args) in sigs.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    if lib.pk_abi_version() != ABI_VERSION:
        raise NativeError("libpocketry ABI does not match this Python package")
    return lib


_core = None


def engine_lib() -> C.CDLL:
    global _core
    if _core is None:
        _core = _load_core()
    return _core


class Engine:
    """Owns the native engine. All control calls must come from one thread
    at a time; `set_param` takes a lock so MIDI threads can share it."""

    def __init__(self, sample_rate: int = 48000, max_block: int = 1024):
        self.lib = engine_lib()
        self.sample_rate = int(sample_rate)
        self.max_block = int(max_block)
        self._h = self.lib.pk_engine_create(float(sample_rate), int(max_block))
        if not self._h:
            raise NativeError("pk_engine_create failed")
        self.modules: dict[str, ModuleSpec] = {}
        self.slots: list[Slot] = []
        self._plugins = []  # keep CDLLs alive
        self._lock = threading.Lock()
        self._holder = None           # the thread an offline render (a bounce) belongs to
        self._held: dict = {}         # other threads' changes, kept for when it ends
        self._free = threading.Event()
        self._free.set()
        self._auditions: list = []    # (request number, buffer): kept alive until the engine lets go

    # -- holding: an offline render keeps the live world out ------------------
    @contextmanager
    def hold(self):
        """For the duration, only the calling thread reaches the engine.
        Other threads' control changes are kept and applied when the hold
        ends (last value wins), their notes and timed changes are dropped,
        and their sample loads wait. A bounce runs inside one, so turning a
        knob while it renders changes the sound afterwards, not the file."""
        with self._lock:
            if self._holder is not None:
                raise RuntimeError("the engine is already held")
            self._holder = threading.get_ident()
            self._held = {}
            self._free.clear()
        try:
            yield
        finally:
            with self._lock:
                held, self._held = self._held, {}
                self._holder = None
                for (slot, param), value in held.items():
                    self.lib.pk_engine_set_param(self._h, slot, param, float(value))
                self._free.set()

    @property
    def held(self) -> bool:
        return self._holder is not None

    def _outsider(self) -> bool:
        """Called with the lock held: is this another thread during a hold?"""
        return self._holder is not None and self._holder != threading.get_ident()

    # -- modules ---------------------------------------------------------
    def load_plugin(self, name_or_path) -> list[str]:
        """Load a module library. A bare name such as "pk_fm" is looked up
        in the native directory as libpk_fm.so."""
        p = Path(name_or_path)
        if not p.exists():
            p = native_dir() / f"lib{name_or_path}{LIB_EXT}"
        if not p.exists():
            raise NativeError(f"module library not found: {name_or_path}")
        lib = C.CDLL(str(p))
        lib.pk_module_entry.restype = C.POINTER(_ModuleDesc)
        lib.pk_module_entry.argtypes = [C.c_int]
        self._plugins.append(lib)
        found = []
        i = 0
        while True:
            ptr = lib.pk_module_entry(i)
            if not ptr:
                break
            d = ptr.contents
            if d.abi != ABI_VERSION:
                raise NativeError(f"{p.name}: module ABI {d.abi}, expected {ABI_VERSION}")
            params = tuple(_param_spec(k, d.params[k]) for k in range(d.num_params))
            spec = ModuleSpec(d.id.decode(), d.name.decode(), d.kind, params, bool(d.load_sample), ptr, bool(d.event))
            self.modules[spec.id] = spec
            found.append(spec.id)
            i += 1
        return found

    def add(self, module_id: str, key: str | None = None, place=0) -> Slot:
        """Add a module to a channel (0-7, default 0), a send bus ("a", "b")
        or the master chain ("master")."""
        spec = self.modules.get(module_id)
        if spec is None:
            raise NativeError(f"unknown module '{module_id}' (load its library first)")
        key = key or module_id
        if any(s.key == key for s in self.slots):
            raise NativeError(f"slot key '{key}' already in use")
        w = where(place)
        idx = self.lib.pk_engine_add_to(self._h, spec._ptr, w)
        if idx < 0:
            raise NativeError(f"adding {module_id} failed with {idx}")
        slot = Slot(idx, key, spec, w)
        self.slots.append(slot)
        return slot

    def add_strip(self, place, key: str) -> Slot:
        """Give a channel or bus its mixer strip (level, pan, mute, solo,
        sends, output)."""
        if any(s.key == key for s in self.slots):
            raise NativeError(f"slot key '{key}' already in use")
        w = where(place)
        idx = self.lib.pk_engine_add_strip(self._h, w)
        if idx < 0:
            raise NativeError(f"{place!r} cannot have a strip ({'it already has one' if idx == -8 else idx})")
        slot = Slot(idx, key, self.strip_spec, w)
        self.slots.append(slot)
        return slot

    def add_input(self, place=0, key: str = "input") -> Slot:
        """An input module (the device's input: gain, source) on a channel."""
        if any(s.key == key for s in self.slots):
            raise NativeError(f"slot key '{key}' already in use")
        w = where(place)
        idx = self.lib.pk_engine_add_input(self._h, w)
        if idx < 0:
            raise NativeError(f"adding an input failed with {idx}")
        slot = Slot(idx, key, self._builtin_spec("input", "Input", self.lib.pk_input_desc()), w)
        self.slots.append(slot)
        return slot

    def _builtin_spec(self, mid: str, name: str, ptr) -> ModuleSpec:
        d = ptr.contents
        return ModuleSpec(mid, name, d.kind, tuple(_param_spec(k, d.params[k]) for k in range(d.num_params)),
                          False, ptr, False)

    @property
    def strip_spec(self) -> ModuleSpec:
        ptr = self.lib.pk_strip_desc()
        d = ptr.contents
        return ModuleSpec("strip", "Strip", d.kind, tuple(_param_spec(k, d.params[k]) for k in range(d.num_params)),
                          False, ptr, False)

    def slot(self, key: str) -> Slot:
        for s in self.slots:
            if s.key == key:
                return s
        raise KeyError(key)

    def has_slot(self, key: str) -> bool:
        return any(s.key == key for s in self.slots)

    # -- control ---------------------------------------------------------
    def set_param(self, slot_index: int, param_index: int, value: float) -> bool:
        with self._lock:
            if self._outsider():
                self._held[(slot_index, param_index)] = float(value)
                return True
            return self.lib.pk_engine_set_param(self._h, slot_index, param_index, float(value)) == 0

    def get_param(self, slot_index: int, param_index: int) -> float:
        return self.lib.pk_engine_get_param(self._h, slot_index, param_index)

    def set_gain(self, gain: float) -> None:
        self.set_param(SLOT_MASTER, 0, gain)

    def set_bypass(self, slot_index: int, on: bool) -> None:
        self.lib.pk_engine_set_bypass(self._h, slot_index, 1 if on else 0)

    # -- notes -----------------------------------------------------------
    def send_event(self, kind: int, note: int = 0, value: float = 0.0, slot: int = SLOT_ALL,
                   channel: int = 0, when: int = 0) -> bool:
        """Queue an event for one slot or, by default, every module that
        plays notes. `when` is a position on the engine's frame clock (see
        `frames`); 0 means as soon as possible. Safe from any thread."""
        ev = _Event(kind, int(note), int(channel), float(value))
        with self._lock:
            if self._outsider():
                return False  # a note played during a bounce is not part of it, nor held over
            return self.lib.pk_engine_send_event(self._h, slot, C.byref(ev), int(when)) == 0

    def set_param_at(self, slot_index: int, param_index: int, value: float, when: int, glide: bool = False) -> bool:
        """Change a parameter at a frame, in order with the notes around it.
        A performance change: `get_param` and the ParamStore keep the value
        that was set, and the next ordinary change replaces it."""
        with self._lock:
            if self._outsider():
                return False
            return self.lib.pk_engine_set_param_at(self._h, slot_index, param_index, float(value), int(when),
                                                   1 if glide else 0) == 0

    def clear_events(self, slot: int = SLOT_ALL) -> bool:
        """Forget queued events and timed changes that have not happened yet."""
        with self._lock:
            if self._outsider():
                return False
            return self.lib.pk_engine_clear_events(self._h, slot) == 0

    def note_on(self, note: int, velocity: float = 1.0, **where) -> bool:
        return self.send_event(EV_NOTE_ON, note, velocity, **where)

    def note_off(self, note: int, **where) -> bool:
        return self.send_event(EV_NOTE_OFF, note, 0.0, **where)

    def all_notes_off(self, **where) -> bool:
        return self.send_event(EV_ALL_OFF, **where)

    def bend(self, semitones: float, **where) -> bool:
        return self.send_event(EV_BEND, 0, semitones, **where)

    # -- modulation ------------------------------------------------------
    def set_lfo(self, lfo: int, field: int, value: float) -> bool:
        """Set one field of an LFO (LFO_SHAPE ... LFO_RETRIG)."""
        return self.set_param(lfo_slot(lfo), field, value)

    def set_route(self, route: int, field: int, value: float) -> bool:
        """Set one field of a mod matrix route (ROUTE_SOURCE ... ROUTE_AMOUNT)."""
        return self.set_param(route_slot(route), field, value)

    def set_control(self, control: int, value: float) -> None:
        """A control the mod matrix reads, 0..1 (0 is the mod wheel)."""
        self.lib.pk_engine_set_control(self._h, int(control), float(value))

    def mod_source(self, slot: int, source: int) -> float:
        return self.lib.pk_engine_mod_source(self._h, int(slot), int(source))

    def pressure(self, value: float, note: int = -1, **where) -> bool:
        return self.send_event(EV_PRESSURE, note, value, **where)

    def control(self, number: int, value: float, **where) -> bool:
        """A MIDI controller moved to 0..1 (1 the wheel, 64 the pedal), for modules that do something of their own with it."""
        return self.send_event(EV_CONTROL, number, value, **where)

    def note_bend(self, note: int, semitones: float, **where) -> bool:
        """Bend one sounding note only (MPE), on top of the slot's bend."""
        return self.send_event(EV_NOTE_BEND, note, semitones, **where)

    def slide(self, note: int, value: float, **where) -> bool:
        """The third MPE dimension (CC74), 0..1; the mod matrix's SLIDE."""
        return self.send_event(EV_SLIDE, note, value, **where)

    def load(self, slot_index: int | None = None) -> float:
        """CPU: the share of real time spent making sound, smoothed (1.0 =
        all of it). One slot's own work, or with None the whole render."""
        return self.lib.pk_engine_load(self._h, -1 if slot_index is None else int(slot_index))

    def set_threads(self, threads: int) -> int:
        """Render the mixer's channels on up to 3 threads beside the audio
        thread: the same sound to the bit, sooner, when several channels are
        dear to play. (Modules with workers of their own are best given none then.)
        Returns how many run."""
        return self.lib.pk_engine_set_threads(self._h, int(threads))

    def sharing(self) -> float:
        """Channels' time side by side as a share of one after another; -1 given up for now, 0 no threads."""
        return float(self.lib.pk_engine_sharing(self._h))

    def load_peak(self) -> float:
        """The worst whole block of the last few seconds, as a share of its time."""
        return self.lib.pk_engine_load(self._h, -2)

    def set_polyphony(self, slot_index: int, voices: int) -> bool:
        """How many voices a slot may use (0: all it has); the rest let go."""
        return self.send_event(EV_POLYPHONY, 0, float(max(0, int(voices))), slot=int(slot_index))

    def set_tuning(self, slot_index: int, offsets=None) -> bool:
        """128 offsets from equal temperament in semitones, one per key, or
        None for equal temperament. Lands at the start of the next block."""
        arr = None
        if offsets is not None:
            vals = [float(x) for x in offsets]
            if len(vals) != 128:
                raise ValueError("a tuning has 128 offsets")
            arr = (C.c_float * 128)(*vals)
        with self._lock:
            return self.lib.pk_engine_set_tuning(self._h, int(slot_index), arr) == 0

    def lfo_value(self, lfo: int) -> float:
        """The LFO's latest output, -1..1."""
        return self.lib.pk_engine_lfo_value(self._h, lfo)

    def set_tempo(self, bpm: float, anchor_frame: int = 0, anchor_beat: float = 0.0) -> bool:
        """Tempo, and the frame a given beat falls on. Synced LFOs and delays
        follow it; the music layer's transport keeps it current."""
        with self._lock:
            if self._outsider():
                return False
            return self.lib.pk_engine_set_tempo(self._h, float(bpm), int(anchor_frame), float(anchor_beat)) == 0

    @property
    def beat(self) -> float:
        """The beat at the last frame rendered."""
        return self.lib.pk_engine_beat(self._h)

    @property
    def bpm(self) -> float:
        return self.lib.pk_engine_bpm(self._h)

    def lfo_phase(self, lfo: int) -> float:
        """Where the LFO is in its cycle, 0..1."""
        return self.lib.pk_engine_lfo_phase(self._h, lfo)

    def param_live(self, slot_index: int, param_index: int) -> float:
        """A parameter as the module last heard it: smoothed and modulated."""
        return self.lib.pk_engine_param_live(self._h, slot_index, param_index)

    @property
    def frames(self) -> int:
        """Frames rendered so far: the clock that `when` refers to."""
        return self.lib.pk_engine_frames(self._h)

    def load_sample(self, slot_index: int, data, frames: int, sample_rate: float) -> None:
        if self._holder is not None and self._holder != threading.get_ident():
            self._free.wait()  # after the bounce: taking the engine's lock mid-render would drop a block
        r = self.lib.pk_engine_load_sample(self._h, slot_index, data, int(frames), float(sample_rate))
        if r != 0:
            raise NativeError(f"load_sample failed with {r}")

    # -- streams: long samples read from disk a block at a time ---------------------------
    STREAM_BLOCK = 16384  # frames

    def stream_pool(self, blocks: int) -> None:
        """The pool's size in blocks of STREAM_BLOCK frames, before the first stream."""
        if self.lib.pk_engine_stream_pool(self._h, int(blocks)) != 0:
            raise NativeError("the stream pool is already made, or too small")

    def stream_add(self, path, frames: int, pinned: int = 0) -> int:
        """A file of raw 32-bit floats (mono), `frames` long, its first `pinned` kept in memory."""
        r = self.lib.pk_engine_stream_add(self._h, os.fsencode(str(path)), int(frames), int(pinned))
        if r < 0:
            raise NativeError(f"stream_add failed with {r}")
        return r

    def stream_pin(self, stream: int, first: int, frames: int) -> int:
        """Keep frames [first, first + frames) in memory too. Returns the blocks pinned."""
        return self.lib.pk_engine_stream_pin(self._h, int(stream), int(first), int(frames))

    def stream_unpin(self, stream: int, first: int, frames: int) -> int:
        """Let go of what stream_pin kept (never the stream's start). Returns the blocks let go."""
        return self.lib.pk_engine_stream_unpin(self._h, int(stream), int(first), int(frames))

    def stream_remove(self, stream: int) -> None:
        self.lib.pk_engine_stream_remove(self._h, int(stream))

    def stream_service(self, budget: int = 16) -> int:
        """Read what the audio thread asked for: at most `budget` blocks. Returns how many."""
        return self.lib.pk_engine_stream_service(self._h, int(budget))

    def stream_stats(self) -> dict:
        out = (C.c_int * 4)()
        self.lib.pk_engine_stream_stats(self._h, out)
        return {"blocks": out[0], "used": out[1], "misses": out[2], "reads": out[3]}

    def reset(self) -> None:
        self.lib.pk_engine_reset(self._h)

    def reset_slot(self, slot_index: int) -> bool:
        """One slot silent, the rest playing on: a slot bypassed as it played
        would carry on from there when it's brought back."""
        return self.lib.pk_engine_reset_slot(self._h, slot_index) == 0

    # -- audition ----------------------------------------------------------
    def audition(self, data, frames: int, sample_rate: float, gain: float = 0.7) -> bool:
        """Play a mono float buffer once, straight to the main output (after
        the master chain, at the master volume, outside the mixer and never
        in a bounce), replacing what was auditioning. Returns False during
        another thread's hold."""
        with self._lock:
            if self._outsider():
                return False
            seq = self.lib.pk_engine_audition(self._h, data, int(frames), float(sample_rate), float(gain))
            self._auditions.append((seq, data))
            done = self.lib.pk_engine_audition_done(self._h)
            # a buffer may go once a later request has been taken; numbers wrap at 2**32
            self._auditions = [(s, d) for s, d in self._auditions if ((done - s) & 0xFFFFFFFF) == 0 or
                               ((done - s) & 0xFFFFFFFF) > 0x7FFFFFFF]
            return True

    def stop_audition(self) -> bool:
        return self.audition(None, 0, 0.0)

    @property
    def audition_position(self) -> float | None:
        """0..1 through what is auditioning, or None when nothing is."""
        v = self.lib.pk_engine_audition_where(self._h)
        return None if v < 0 else v

    # -- audio -----------------------------------------------------------
    def render_s16(self, buf, frames: int) -> None:
        self.lib.pk_engine_render_s16(self._h, buf, frames)

    def render_f32(self, buf, frames: int) -> None:
        self.lib.pk_engine_render_f32(self._h, buf, frames)

    def render_duplex(self, buf, frames: int, channels: int, inp=None, in_channels: int = 0) -> None:
        """render_multi with `inp` (interleaved floats, 1 or 2 channels) as the
        device input for the same frames."""
        self.lib.pk_engine_render_duplex(self._h, buf, frames, channels, inp, in_channels if inp is not None else 0)

    def render_multi(self, buf, frames: int, channels: int) -> None:
        """`channels` interleaved outputs: main first, then output pairs."""
        self.lib.pk_engine_render_multi(self._h, buf, frames, channels)

    def peaks(self) -> tuple[float, float]:
        return self.lib.pk_engine_peak(self._h, 0), self.lib.pk_engine_peak(self._h, 1)

    @property
    def dropped(self) -> int:
        return self.lib.pk_engine_dropped(self._h)

    def readout(self, slot_index: int, what: int = 0) -> float:
        return self.lib.pk_engine_readout(self._h, slot_index, what)

    def close(self) -> None:
        if self._h:
            self.lib.pk_engine_destroy(self._h)
            self._h = None
