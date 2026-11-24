"""The mod matrix: sixteen routes, each moving one control by a source.

    i = audio.mod.add("VELOCITY", "lead.cutoff", 0.5)     # harder notes, brighter
    audio.mod.add("WHEEL", "lead.vibrato", 0.8)          # the mod wheel (MIDI CC 1, or set_control)
    audio.mod.add("KEY", "lead.decay", -0.3)             # higher notes, shorter
    audio.mod.add("LFO2", "pad.pitch", 0.02)             # "<slot>.pitch": the slot's pitch
    audio.mod.set_amount(i, 0.7)
    audio.mod.remove(i)

Sources (see MOD_SOURCES): VELOCITY, KEY, PRESSURE, RANDOM (new on each
note) and BEND of the notes the target's slot was sent; WHEEL and CONTROL2-4
(audio.mod.set_control), the four LFOs, NOTES (any held), INPUT and MIX
levels. AMOUNT is a share of the control's range (measured the way its knob
moves), -1..1, added on top of the control's own value and any LFO; for a
pitch, 1 is an octave. Changes are undoable and kept with the project.
The matrix moves a slot's control for all its voices together.
"""
from __future__ import annotations

from dataclasses import dataclass

from .native import MAX_ROUTES, MOD_SOURCES, ROUTE_AMOUNT, ROUTE_PARAM, ROUTE_SLOT, ROUTE_SOURCE

PITCH = -1


@dataclass
class Route:
    source: str
    target: str     # a parameter id, or "<slot>.pitch"
    amount: float

    def to_dict(self) -> dict:
        return {"source": self.source, "target": self.target, "amount": round(self.amount, 4)}


MACROS = ("WHEEL", "CONTROL2", "CONTROL3", "CONTROL4")   # the controls a hand turns: macro knobs


class ModMatrix:
    def __init__(self, audio):
        self.audio = audio
        self.routes: list = [None] * MAX_ROUTES
        self.version = 0
        self.controls = [0.0] * len(MACROS)   # where each macro knob is, 0..1
        self.learning = None                  # a macro waiting for the next control turned (see learn)
        audio.params.on_change(self._learned)

    # -- what can be routed ----------------------------------------------------------
    def targets(self) -> list:
        """Every control a route can move: parameter ids, and the pitch of
        each slot that plays notes."""
        prm = self.audio.params
        out = [pid for pid in prm.ids() if not pid.startswith("lfo")]
        for s in self.audio.engine.slots:
            if s.module.accepts_notes:
                out.append(f"{s.key}.pitch")
        return out

    def _resolve(self, target: str):
        if target.endswith(".pitch") and target not in self.audio.params:
            return self.audio.engine.slot(target[:-len(".pitch")]).index, PITCH
        p = self.audio.params[target]
        return p.slot.index, p.spec.index

    # -- editing ---------------------------------------------------------------------
    def _write(self, i: int) -> None:
        r, eng = self.routes[i], self.audio.engine
        if r is None:
            eng.set_route(i, ROUTE_AMOUNT, 0.0)
            eng.set_route(i, ROUTE_SOURCE, 0)
            return
        slot, param = self._resolve(r.target)
        eng.set_route(i, ROUTE_SLOT, slot)
        eng.set_route(i, ROUTE_PARAM, param)
        eng.set_route(i, ROUTE_SOURCE, MOD_SOURCES.index(r.source))
        eng.set_route(i, ROUTE_AMOUNT, r.amount)

    def _put(self, i: int, route, label: str, merge=None) -> None:
        before = self.routes[i]
        self.routes[i] = route
        self._write(i)
        self.version += 1
        h = self.audio.app.history
        if h is not None and before != route:
            def back(state):
                def go():
                    self.routes[i] = state
                    self._write(i)
                    self.version += 1
                return go
            h.record(label, back(before), back(route), merge=merge)

    def add(self, source: str, target: str, amount: float = 0.5) -> int:
        source = str(source).upper()
        if source not in MOD_SOURCES or source == "OFF":
            raise ValueError(f"no mod source '{source}' (there are: {', '.join(MOD_SOURCES[1:])})")
        self._resolve(target)  # a KeyError for a target that doesn't exist
        try:
            i = self.routes.index(None)
        except ValueError:
            raise ValueError(f"all {MAX_ROUTES} routes are in use") from None
        self._put(i, Route(source, target, max(-1.0, min(1.0, float(amount)))), "add route")
        return i

    def set_amount(self, i: int, amount: float) -> None:
        r = self.routes[i]
        self._put(i, Route(r.source, r.target, max(-1.0, min(1.0, float(amount)))), "route amount",
                  merge=("route", i))

    def set_source(self, i: int, source: str) -> None:
        r = self.routes[i]
        self._put(i, Route(str(source).upper(), r.target, r.amount), "route source")

    def remove(self, i: int) -> None:
        self._put(i, None, "remove route")

    def clear(self) -> None:
        for i in range(MAX_ROUTES):
            if self.routes[i] is not None:
                self.remove(i)

    # -- live values -----------------------------------------------------------------
    def set_control(self, control: int, value: float) -> None:
        """A control a route can read (0 the mod wheel, 1-3 CONTROL2-4), 0..1."""
        value = max(0.0, min(1.0, float(value)))
        if 0 <= control < len(self.controls):
            self.controls[control] = value
        self.audio.engine.set_control(control, value)

    # -- macros: one knob, many controls ----------------------------------------------
    def learn(self, macro: int | None, amount: float = 0.5) -> None:
        """The next control turned (anywhere) is routed from macro `macro`
        (0-3: WHEEL, CONTROL2-4) at `amount`; None stops waiting."""
        self.learning = None if macro is None else (int(macro), float(amount))
        self.version += 1

    def _learned(self, p) -> None:
        if self.learning is None:
            return
        pid = getattr(p, "id", None)
        if not pid or pid.startswith("lfo") or pid not in self.audio.params:
            return
        macro, amount = self.learning
        self.learning = None
        if any(r is not None and r.source == MACROS[macro] and r.target == pid for r in self.routes):
            self.version += 1
            return
        try:
            self.add(MACROS[macro], pid, amount)
        except (ValueError, KeyError):
            self.version += 1

    def macro_targets(self, macro: int) -> list:
        """(route index, target, amount) of every route from a macro."""
        return [(i, r.target, r.amount) for i, r in enumerate(self.routes) if r is not None and r.source == MACROS[macro]]

    def clear_macro(self, macro: int) -> None:
        h = self.audio.app.history
        with h.group(f"clear {MACROS[macro]}"):
            for i, _t, _a in self.macro_targets(macro):
                self.remove(i)

    def source_value(self, i: int) -> float:
        r = self.routes[i]
        if r is None:
            return 0.0
        slot, _p = self._resolve(r.target)
        return self.audio.engine.mod_source(slot, MOD_SOURCES.index(r.source))

    # -- projects --------------------------------------------------------------------
    def to_dict(self) -> list:
        return [r.to_dict() if r else None for r in self.routes]

    def load(self, stored) -> None:
        h = self.audio.app.history
        paused = h.paused() if h is not None else None
        if paused:
            paused.__enter__()
        try:
            for i in range(MAX_ROUTES):
                d = (stored or [None] * MAX_ROUTES)[i] if i < len(stored or []) else None
                route = None
                if d and d.get("source") in MOD_SOURCES:
                    try:
                        self._resolve(d["target"])
                        route = Route(d["source"], d["target"], float(d.get("amount", 0.0)))
                    except KeyError:
                        route = None
                self.routes[i] = route
                self._write(i)
            self.version += 1
        finally:
            if paused:
                paused.__exit__(None, None, None)
