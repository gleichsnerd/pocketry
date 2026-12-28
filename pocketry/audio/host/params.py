"""Parameters with dotted ids ("grain.density"), bound to the engine. The
audio service saves them into the app's project files.

LFOs are parameters too ("lfo1.rate", "lfo1.target" ...), so they are saved,
shown and MIDI-learned like any other. An LFO's target is one of
`ParamStore.targets()`: "off", any module parameter id, or "<slot>.pitch"
for a module that plays notes. Projects store the target by that name.
"""
from __future__ import annotations

import dataclasses
import math

from . import native

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
from .native import Engine, ModuleSpec, ParamSpec, Slot

_LFO_PARAMS = (
    ParamSpec(native.LFO_SHAPE, "shape", "SHAPE", "", 0, len(native.SHAPES) - 1, 0, 2, native.SHAPES),
    ParamSpec(native.LFO_RATE, "rate", "RATE", "Hz", 0.02, 40.0, 2.0, 1),
    ParamSpec(native.LFO_DEPTH, "depth", "DEPTH", "", -1.0, 1.0, 0.0, 0),
    ParamSpec(native.LFO_TARGET_SLOT, "target", "TARGET", "", 0, 0, 0, 2, ("OFF",)),
    ParamSpec(native.LFO_RETRIG, "retrig", "RETRIG", "", 0, 1, 0, 4),
    ParamSpec(native.LFO_SYNC, "sync", "SYNC", "", 0, len(native.DIVISIONS) - 1, 0, 2, native.DIVISIONS),
    ParamSpec(native.LFO_SOURCE, "source", "SOURCE", "", 0, len(native.SOURCES) - 1, 0, 2, native.SOURCES),
    ParamSpec(native.LFO_FADE, "fade", "FADE IN", "ms", 0.0, 10000.0, 0.0, 0),
    ParamSpec(native.LFO_TARGET2_SLOT, "target2", "TARGET 2", "", 0, 0, 0, 2, ("OFF",)),
    ParamSpec(native.LFO_DEPTH2, "depth2", "DEPTH 2", "", -1.0, 1.0, 0.0, 0),
)
TARGETS = ("target", "target2")  # an LFO's destinations, each with its depth: "depth", "depth2"
LFO_MODULE = ModuleSpec("lfo", "LFO", 2, _LFO_PARAMS, False)


class Param:
    def __init__(self, store: "ParamStore", slot: Slot, spec: ParamSpec):
        self.store = store
        self.slot = slot
        self.spec = spec
        self.id = f"{slot.key}.{spec.id}"
        self.value = spec.default

    # normalised 0..1 position, logarithmic where the module asked for it
    def norm(self) -> float:
        return self.norm_of(self.value)

    def norm_of(self, value: float) -> float:
        s = self.spec
        if s.max <= s.min:
            return 0.0
        if s.log and s.min > 0:
            return math.log(max(value, s.min) / s.min) / math.log(s.max / s.min)
        return min(1.0, max(0.0, (value - s.min) / (s.max - s.min)))

    def live(self) -> float:
        """The value the module is hearing right now, LFOs included."""
        return self.store.engine.param_live(self.slot.index, self.spec.index)

    def from_norm(self, n: float) -> float:
        s = self.spec
        n = min(1.0, max(0.0, n))
        if s.log and s.min > 0:
            return s.min * (s.max / s.min) ** n
        return s.min + (s.max - s.min) * n

    def set(self, value: float) -> None:
        self.store.set(self.id, value)

    def _send(self, value: float) -> None:
        self.store.engine.set_param(self.slot.index, self.spec.index, value)

    def saved(self):
        """What goes into a project file."""
        return self.value

    def nudge(self, steps: int, fine: bool = False) -> None:
        s = self.spec
        if s.stepped:
            self.set(round(self.value) + (1 if steps > 0 else -1))
        else:
            self.set(self.from_norm(self.norm() + steps * (0.002 if fine else 0.02)))

    def reset(self) -> None:
        self.set(self.spec.default)

    def text(self) -> str:
        return self.text_of(self.value)

    def text_of(self, v: float) -> str:
        """Any value of this control as it would be shown."""
        s = self.spec
        if s.choices:
            i = int(round(v))
            return s.choices[i] if 0 <= i < len(s.choices) else "?"
        if s.flags & 4:
            return "ON" if v >= 0.5 else "OFF"
        if s.unit == "note":  # a MIDI note number, shown as its name (60 is C4)
            n = int(round(v))
            return f"{NOTE_NAMES[n % 12]}{n // 12 - 1}"
        if s.stepped:
            body = f"{int(round(v))}"
        elif abs(v) >= 1000:
            body = f"{v / 1000:.2f}k"
        elif abs(v) >= 100:
            body = f"{v:.0f}"
        elif abs(v) >= 10:
            body = f"{v:.1f}"
        else:
            body = f"{v:.2f}"
        return f"{body} {s.unit}".strip()


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class LfoTarget(Param):
    """An LFO's target (or second target): a step per entry in
    ParamStore.targets(). Its engine fields are the slot field (the spec's
    index) and the parameter field just after it."""

    def __init__(self, store, slot, spec):
        super().__init__(store, slot, spec)
        self.target_id = "off"

    def _send(self, value: float) -> None:
        ids = self.store.target_ids()
        self.target_id = ids[int(round(value))] if 0 <= int(round(value)) < len(ids) else "off"
        slot, param = self.store.resolve_target(self.target_id)
        lfo = self.slot.index
        engine = self.store.engine
        f = self.spec.index
        engine.set_param(lfo, f, -1)  # let go first: never half-retargeted
        if slot >= 0:
            engine.set_param(lfo, f + 1, param)
            engine.set_param(lfo, f, slot)

    def saved(self):
        return self.target_id


class ParamStore:
    def __init__(self, engine: Engine):
        self.engine = engine
        self._params: dict[str, Param] = {}
        self._order = None
        self.unsaved: set = set()     # slots whose controls an app keeps in its projects itself
        self._listeners = []
        self.lfos: list[str] = []  # keys: "lfo1", ...
        self.history = None         # a core History: changes are recorded into it

    def register_slot(self, slot: Slot) -> list[Param]:
        made = []
        for spec in slot.module.params:
            p = Param(self, slot, spec)
            self._params[p.id] = p
            made.append(p)
        self.refresh_targets()
        return made

    # -- LFOs ------------------------------------------------------------------
    def register_lfo(self) -> str:
        """Bring the engine's next LFO into the store; returns its key."""
        i = len(self.lfos)
        if i >= native.MAX_LFOS:
            raise ValueError(f"the engine has {native.MAX_LFOS} LFOs")
        slot = Slot(native.lfo_slot(i), f"lfo{i + 1}", LFO_MODULE)
        for spec in LFO_MODULE.params:
            p = (LfoTarget if spec.id in TARGETS else Param)(self, slot, spec)
            self._params[p.id] = p
            p._send(p.value)
        self.lfos.append(slot.key)
        self.refresh_targets()
        return slot.key

    def lfo_index(self, lfo_key: str) -> int:
        """Which of the engine's LFOs a key names ("lfo1" -> 0), for
        Engine.lfo_value and Engine.lfo_phase."""
        return self.lfos.index(lfo_key)

    def _module_slots(self) -> list:
        seen, out = set(), []
        for p in self._params.values():
            if p.slot.module is not LFO_MODULE and p.slot.key not in seen:
                seen.add(p.slot.key)
                out.append(p.slot)
        return out

    def targets(self) -> list[tuple[str, str]]:
        """What an LFO can move, as (id, label): "off", every module
        parameter, and "<slot>.pitch" for modules that play notes."""
        slots = self._module_slots()
        raw = [("off", "OFF")]
        for slot in slots:
            if slot.module.accepts_notes:
                raw.append((f"{slot.key}.pitch", "PITCH"))
            raw += [(f"{slot.key}.{spec.id}", spec.label) for spec in slot.module.params]
        counts = {}
        for _id, label in raw:
            counts[label] = counts.get(label, 0) + 1
        # a label two modules share gets its slot's name in front
        return [(tid, label if counts[label] == 1 or tid == "off" else f"{tid.split('.')[0]} {label}")
                for tid, label in raw]

    def target_ids(self) -> list[str]:
        return [tid for tid, _label in self.targets()]

    def resolve_target(self, target_id: str) -> tuple[int, int]:
        """(slot index, parameter index or TARGET_PITCH), or (-1, 0) for off."""
        if target_id == "off" or "." not in target_id:
            return -1, 0
        key, name = target_id.split(".", 1)
        for slot in self._module_slots():
            if slot.key == key:
                if name == "pitch" and slot.module.accepts_notes:
                    return slot.index, native.TARGET_PITCH
                for spec in slot.module.params:
                    if spec.id == name:
                        return slot.index, spec.index
        return -1, 0

    def refresh_targets(self) -> None:
        """Keep every LFO's list of targets current as modules are added,
        without changing what each one is aimed at."""
        if not self.lfos:                   # (each looks when it's made)
            return
        targets = self.targets()
        labels = tuple(label for _id, label in targets)
        ids = [tid for tid, _label in targets]
        for key in self.lfos:
            for name in TARGETS:
                p = self._params[f"{key}.{name}"]
                p.spec = dataclasses.replace(p.spec, max=len(labels) - 1, choices=labels)
                p.value = float(ids.index(p.target_id)) if p.target_id in ids else 0.0

    def set_lfo_target(self, lfo_key: str, target_id: str, which: str = "target") -> None:
        """Aim an LFO's first destination ("target") or its second ("target2")."""
        ids = self.target_ids()
        if target_id not in ids:
            raise KeyError(f"no such target: {target_id} (have {', '.join(ids)})")
        self.set(f"{lfo_key}.{which}", ids.index(target_id))

    def modulation(self, pid: str) -> float:
        """How far LFOs can move a parameter: the sum of their depths."""
        return sum(abs(self._params[f"{k}.{d}"].value) for k in self.lfos
                   for t, d in (("target", "depth"), ("target2", "depth2"))
                   if self._params[f"{k}.{t}"].target_id == pid)

    def __getitem__(self, pid: str) -> Param:
        return self._params[pid]

    def __contains__(self, pid: str) -> bool:
        return pid in self._params

    def ids(self) -> list[str]:
        return list(self._params)

    def set(self, pid: str, value: float) -> None:
        p = self._params[pid]
        s = p.spec
        value = min(s.max, max(s.min, float(value)))
        if s.stepped:
            value = float(round(value))
        old = p.value
        is_target = isinstance(p, LfoTarget)
        old_target = p.target_id if is_target else None
        p.value = value
        p._send(value)
        h = self.history
        if h is not None and old != value and not h.replaying:
            if is_target:  # undone by name: the list of targets can change in between
                key, new_target, which = p.slot.key, p.target_id, p.spec.id
                h.record(s.label, lambda: self.set_lfo_target(key, old_target, which),
                         lambda: self.set_lfo_target(key, new_target, which), merge=("param", pid))
            else:
                h.record(s.label, lambda: self.set(pid, old), lambda: self.set(pid, value), merge=("param", pid))
        for fn in self._listeners:
            fn(p)

    def set_norm(self, pid: str, n: float) -> None:
        self.set(pid, self._params[pid].from_norm(n))

    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    def to_dict(self) -> dict:
        if self._order is None or self._order[0] != len(self._params):         # (this is asked while the music plays)
            self._order = len(self._params), [(pid, p) for pid, p in sorted(self._params.items()) if pid.partition(".")[0] not in self.unsaved]
        return {pid: p.saved() for pid, p in self._order[1]}

    def load_dict(self, values: dict) -> list[str]:
        """Apply saved values. Unknown ids are returned, not treated as errors,
        so old projects keep loading as an app's module list changes."""
        unknown = []
        paused = self.history.paused() if self.history is not None else _nothing()
        with paused:
            self._load(values, unknown)
        return unknown

    def _load(self, values: dict, unknown: list) -> None:
        for pid, v in values.items():
            p = self._params.get(pid)
            if isinstance(p, LfoTarget) and isinstance(v, str) and v in self.target_ids():
                self.set_lfo_target(p.slot.key, v, p.spec.id)
            elif p is not None and not isinstance(p, LfoTarget) and isinstance(v, (int, float)):
                self.set(pid, v)
            else:
                unknown.append(pid)
