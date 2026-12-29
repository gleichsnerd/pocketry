"""Presets: one engine's sound, kept as a small file and put back by name.

    audio.presets.save("lead", "Glass bell")       # user/presets/struck/Glass bell.json
    for p in audio.presets.list("struck"): ...      # factory ones first, then yours
    audio.presets.load("lead", "Glass bell")        # one undo step
    audio.presets.delete(preset)                    # yours only, to the trash
    audio.presets.dice("lead", 0.3)                 # a new sound near this one
    audio.presets.morph("lead", "Glass bell", "Marimba", 0.4)   # part way between two

A preset holds every control of one module by its own name (so it loads
into any slot of that module, whatever the slot is called), the module's
id, and for wavedraw its four drawings. It may also name a player to
play it with ("player": {"kind": "ARPEGGIO", "type": "UPDOWN", ...}, as
Prismo's preset converters write): the music service, if there is one, makes
that the active player when the preset loads. Factory presets come with
the Binding that looks after the module (host/binding.py; Prismo's are in
pocketry/prismo/presets/<module>/), and are read only; saving one under the
same name makes your own copy, which is listed in its place.
"""
from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path

from ...core.files import write_json_atomic

VERSION = 1


@dataclass
class Preset:
    name: str
    module: str
    path: Path
    factory: bool

    def read(self) -> dict:
        doc = json.loads(self.path.read_text())
        if not isinstance(doc, dict) or not isinstance(doc.get("values", {}), dict):
            raise ValueError(f"{self.path.name} isn't a preset")
        return doc


def _safe(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "", str(name)).strip().strip(".")
    return name[:48] or "Preset"


class Presets:
    def __init__(self, audio):
        self.audio = audio
        self.dir = audio.app.files.add_root("presets", audio.app.user_dir / "presets")
        self.factory = []  # folders of presets that ship, each with a folder a module
        self.version = 0          # bumps on save and delete, for views to watch
        self.snapshots: dict = {}  # slot key -> {"A": values, "B": values}: SoundLab's two sounds to morph
        # f(slot_key, doc) after each load: the music service starts a preset's "player" (an arpeggio ...)
        self.loaded_listeners: list = []

    def _module(self, slot_key: str) -> str:
        return self.audio.engine.slot(slot_key).module.id

    def list(self, module: str) -> list[Preset]:
        """Factory presets then yours, each by name; one of yours with a
        factory name takes its place."""
        found: dict[str, Preset] = {}
        for factory, folder in [(True, f / module) for f in self.factory] + [(False, self.dir / module)]:
            if folder.is_dir():
                for f in sorted(folder.glob("*.json"), key=lambda p: p.stem.lower()):
                    found[f.stem.lower()] = Preset(f.stem, module, f, factory)
        return sorted(found.values(), key=lambda p: (not p.factory, p.name.lower()))

    def find(self, module: str, name: str) -> Preset | None:
        for p in self.list(module):
            if p.name.lower() == str(name).lower():
                return p
        return None

    def capture(self, slot_key: str) -> dict:
        """What a preset of this slot's sound holds now."""
        slot = self.audio.engine.slot(slot_key)
        prm = self.audio.params
        values = {spec.id: prm[f"{slot_key}.{spec.id}"].value for spec in slot.module.params
                  if f"{slot_key}.{spec.id}" in prm}
        doc = {"version": VERSION, "module": slot.module.id, "values": values}
        tables = {o: self.audio.wavetables[k] for o, k in (("a", slot_key), ("b", f"{slot_key}:b"), ("c", f"{slot_key}:c"))
                  if k in self.audio.wavetables}
        if tables:
            doc["wavetables"] = tables
        binding = self.audio.bindings.get(slot.module.id)
        if binding is not None:                       # its samples and drawings, by path
            doc.update(binding.capture(slot_key))
        if slot.module.id == "wavedraw" and slot_key in getattr(self.audio, "wave_drawings", {}):
            doc["drawings"] = [list(w) for w in self.audio.wave_drawings[slot_key].waves]
        return doc

    def save(self, slot_key: str, name: str) -> Preset:
        doc = self.capture(slot_key)
        doc["name"] = _safe(name)
        folder = self.dir / doc["module"]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{doc['name']}.json"
        write_json_atomic(path, doc)
        self.version += 1
        return Preset(doc["name"], doc["module"], path, False)

    def next_name(self, slot_key: str) -> str:
        """A free name for a new preset of this slot's module ("Chip 3")."""
        module = self._module(slot_key)
        taken = {p.name.lower() for p in self.list(module)}
        base = self.audio.engine.slot(slot_key).module.name
        n = 1
        while f"{base} {n}".lower() in taken:
            n += 1
        return f"{base} {n}"

    def load(self, slot_key: str, preset) -> list[str]:
        """Put a preset (a Preset, or a name) into a slot, as one undo step.
        Returns the controls it named that this module no longer has."""
        module = self._module(slot_key)
        if not isinstance(preset, Preset):
            found = self.find(module, preset)
            if found is None:
                raise KeyError(f"no {module} preset '{preset}'")
            preset = found
        doc = preset.read()
        if doc.get("module") != module:
            raise ValueError(f"'{preset.name}' is a {doc.get('module')} preset, and {slot_key} is {module}")
        prm, unknown = self.audio.params, []
        h = self.audio.app.history
        with h.group(f"preset {preset.name}"):
            values = doc.get("values", {})
            binding = self.audio.bindings.get(module)
            if binding is not None and module in binding.whole_presets:
                values = {**{p.id: p.default for p in self.audio.engine.slot(slot_key).module.params}, **values}
                for osc in ("a", "b", "c"):
                    if osc not in (doc.get("wavetables") or {}):
                        self.audio.clear_wavetable(slot_key, osc)
            for pid, v in values.items():
                full = f"{slot_key}.{pid}"
                if full in prm:
                    prm.set(full, float(v))
                else:
                    unknown.append(pid)
        for osc, table in (doc.get("wavetables") or {}).items():   # {"a": "Formant", "b": "tables/x.wav"}
            try:
                if "/" not in table and "\\" not in table:
                    path = table                                    # a factory table, by name
                elif (preset.path.parent / table).is_file():
                    path = preset.path.parent / table               # beside the preset (a converted one's are)
                else:
                    path = self.audio.app.resolve(table)
                self.audio.load_wavetable(slot_key, path, osc=osc)
            except (OSError, ValueError, KeyError, EOFError) as exc:
                unknown.append(f"wavetable {osc}: {exc}")
        if binding is not None:
            def beside(p):
                p = Path(p)
                return p if p.is_absolute() else (preset.path.parent / p if (preset.path.parent / p).exists()
                                                  else self.audio.app.resolve(str(p)))
            unknown += binding.restore(slot_key, doc, beside)
        if "drawings" in doc and module == "wavedraw":
            d = self.audio.drawings(slot_key)
            for i, w in enumerate(doc["drawings"][:len(d.waves)]):
                if len(w) == len(d.waves[i]):
                    d.waves[i] = [max(-1.0, min(1.0, float(v))) for v in w]
            d.send()
        for f in list(self.loaded_listeners):
            f(slot_key, doc)
        return unknown

    # -- new sounds from old ---------------------------------------------------------
    # Controls dice and morph leave alone: how loud, how it is played, where it goes.
    KEEP = {"level", "play_mode", "glide", "mode", "base", "oneshot", "drone", "hum_from", "species"}

    def _norm(self, spec, v: float) -> float:
        if spec.log and spec.min > 0:
            return math.log(max(v, spec.min) / spec.min) / math.log(spec.max / spec.min)
        return (v - spec.min) / (spec.max - spec.min) if spec.max > spec.min else 0.0

    def _denorm(self, spec, x: float) -> float:
        x = max(0.0, min(1.0, x))
        if spec.log and spec.min > 0:
            return spec.min * (spec.max / spec.min) ** x
        return spec.min + x * (spec.max - spec.min)

    def _controls(self, slot_key: str):
        """(spec, param id) of the controls dice and morph move: not KEEP,
        not a sampler pad's own controls."""
        slot = self.audio.engine.slot(slot_key)
        prm = self.audio.params
        return [(spec, f"{slot_key}.{spec.id}") for spec in slot.module.params
                if f"{slot_key}.{spec.id}" in prm and spec.id not in self.KEEP and not re.match(r"p\d+_", spec.id)]

    def dice(self, slot_key: str, amount: float = 0.3, seed: int | None = None) -> list[str]:
        """A new sound near the one a slot has: every control moved by up to
        `amount` of its range either way (log controls in their own steps),
        each stepped control changed with chance `amount`. Level, play mode,
        glide and the like stay. One undo step; returns what changed."""
        rng = random.Random(seed)
        amount = max(0.0, min(1.0, float(amount)))
        prm, changed = self.audio.params, []
        with self.audio.app.history.group(f"dice {slot_key}"):
            for spec, pid in self._controls(slot_key):
                v = prm[pid].value
                if spec.stepped:
                    if rng.random() < amount and spec.max > spec.min:
                        new = float(rng.randint(int(spec.min), int(spec.max)))
                    else:
                        continue
                else:
                    new = self._denorm(spec, self._norm(spec, v) + amount * rng.uniform(-1.0, 1.0))
                if new != v:
                    prm.set(pid, new)
                    changed.append(pid)
        return changed

    def _values(self, slot_key: str, preset) -> dict:
        if isinstance(preset, dict):
            return preset
        module = self._module(slot_key)
        if not isinstance(preset, Preset):
            found = self.find(module, preset)
            if found is None:
                raise KeyError(f"no {module} preset '{preset}'")
            preset = found
        return preset.read().get("values", {})

    def snapshot(self, slot_key: str, which: str) -> None:
        """Keep the slot's sound now as snapshot "A" or "B" (for morph)."""
        self.snapshots.setdefault(slot_key, {})[which] = dict(self.capture(slot_key)["values"])
        self.version += 1

    def morph(self, slot_key: str, a, b, x: float) -> None:
        """Part way between two sounds (presets, names, or {control: value}
        dicts such as capture()["values"]): x 0 is `a`, 1 is `b`; continuous
        controls glide (log controls in their own steps), stepped ones switch
        half way. Level and play mode stay. Successive moves are one undo."""
        va, vb = self._values(slot_key, a), self._values(slot_key, b)
        x = max(0.0, min(1.0, float(x)))
        prm = self.audio.params
        with self.audio.app.history.group(f"morph {slot_key}"):
            for spec, pid in self._controls(slot_key):
                if spec.id not in va or spec.id not in vb:
                    continue
                p, q = float(va[spec.id]), float(vb[spec.id])
                if spec.stepped:
                    new = p if x < 0.5 else q
                else:
                    new = self._denorm(spec, self._norm(spec, p) + (self._norm(spec, q) - self._norm(spec, p)) * x)
                prm.set(pid, new)

    def delete(self, preset: Preset) -> None:
        if preset.factory:
            raise PermissionError("factory presets can't be deleted")
        self.audio.app.files.delete(preset.path)
        self.version += 1
