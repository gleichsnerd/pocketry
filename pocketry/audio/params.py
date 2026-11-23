"""Parameters with dotted ids ("grain.density"), bound to the engine. The
audio service saves them into the app's project files."""
from __future__ import annotations

import math

from .native import Engine, ParamSpec, Slot



class Param:
    def __init__(self, store: "ParamStore", slot: Slot, spec: ParamSpec):
        self.store = store
        self.slot = slot
        self.spec = spec
        self.id = f"{slot.key}.{spec.id}"
        self.value = spec.default

    # normalised 0..1 position, logarithmic where the module asked for it
    def norm(self) -> float:
        s = self.spec
        if s.max <= s.min:
            return 0.0
        if s.log and s.min > 0:
            return math.log(self.value / s.min) / math.log(s.max / s.min)
        return (self.value - s.min) / (s.max - s.min)

    def from_norm(self, n: float) -> float:
        s = self.spec
        n = min(1.0, max(0.0, n))
        if s.log and s.min > 0:
            return s.min * (s.max / s.min) ** n
        return s.min + (s.max - s.min) * n

    def set(self, value: float) -> None:
        self.store.set(self.id, value)

    def nudge(self, steps: int, fine: bool = False) -> None:
        s = self.spec
        if s.stepped:
            self.set(round(self.value) + (1 if steps > 0 else -1))
        else:
            self.set(self.from_norm(self.norm() + steps * (0.002 if fine else 0.02)))

    def reset(self) -> None:
        self.set(self.spec.default)

    def text(self) -> str:
        s, v = self.spec, self.value
        if s.flags & 4:
            return "ON" if v >= 0.5 else "OFF"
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


class ParamStore:
    def __init__(self, engine: Engine):
        self.engine = engine
        self._params: dict[str, Param] = {}
        self._listeners = []

    def register_slot(self, slot: Slot) -> list[Param]:
        made = []
        for spec in slot.module.params:
            p = Param(self, slot, spec)
            self._params[p.id] = p
            made.append(p)
        return made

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
        p.value = value
        self.engine.set_param(p.slot.index, s.index, value)
        for fn in self._listeners:
            fn(p)

    def set_norm(self, pid: str, n: float) -> None:
        self.set(pid, self._params[pid].from_norm(n))

    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    def to_dict(self) -> dict:
        return {pid: p.value for pid, p in sorted(self._params.items())}

    def load_dict(self, values: dict) -> list[str]:
        """Apply saved values. Unknown ids are returned, not treated as errors,
        so old projects keep loading as an app's module list changes."""
        unknown = []
        for pid, v in values.items():
            if pid in self._params and isinstance(v, (int, float)):
                self.set(pid, v)
            else:
                unknown.append(pid)
        return unknown
