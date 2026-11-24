"""Presets: one engine's sound, kept as a small file and put back by name.

    audio.presets.save("lead", "Glass bell")       # user/presets/struck/Glass bell.json
    for p in audio.presets.list("struck"): ...      # factory ones first, then yours
    audio.presets.load("lead", "Glass bell")        # one undo step
    audio.presets.delete(preset)                    # yours only, to the trash

A preset holds every control of one module by its own name (so it loads
into any slot of that module, whatever the slot is called), the module's
id, and for wavedraw its four drawings. Factory presets ship in
pocketry/audio/presets/<module>/ and are read only; saving one under the
same name makes your own copy, which is listed in its place.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ...core.files import write_json_atomic

FACTORY = Path(__file__).resolve().parent.parent / "presets"
VERSION = 1


@dataclass
class Preset:
    name: str
    module: str
    path: Path
    factory: bool

    def read(self) -> dict:
        return json.loads(self.path.read_text())


def _safe(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "", str(name)).strip().strip(".")
    return name[:48] or "Preset"


class Presets:
    def __init__(self, audio):
        self.audio = audio
        self.dir = audio.app.files.add_root("presets", audio.app.user_dir / "presets")
        self.version = 0          # bumps on save and delete, for views to watch

    def _module(self, slot_key: str) -> str:
        return self.audio.engine.slot(slot_key).module.id

    def list(self, module: str) -> list[Preset]:
        """Factory presets then yours, each by name; one of yours with a
        factory name takes its place."""
        found: dict[str, Preset] = {}
        for factory, folder in ((True, FACTORY / module), (False, self.dir / module)):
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
            for pid, v in doc.get("values", {}).items():
                full = f"{slot_key}.{pid}"
                if full in prm:
                    prm.set(full, float(v))
                else:
                    unknown.append(pid)
        if "drawings" in doc and module == "wavedraw":
            d = self.audio.drawings(slot_key)
            for i, w in enumerate(doc["drawings"][:len(d.waves)]):
                if len(w) == len(d.waves[i]):
                    d.waves[i] = [max(-1.0, min(1.0, float(v))) for v in w]
            d.send()
        return unknown

    def delete(self, preset: Preset) -> None:
        if preset.factory:
            raise PermissionError("factory presets can't be deleted")
        self.audio.app.files.delete(preset.path)
        self.version += 1
