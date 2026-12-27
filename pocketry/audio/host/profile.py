"""The device profile: settings that suit this handheld, measured once by
Pocketry Check (examples/check) and read by every Pocketry app as its
defaults. A JSON file at ~/.pocketry/device.json (POCKETRY_PROFILE moves it):

    {"device": "TrimUI Brick", "made": "2026-12-01 20:14",
     "audio": {"block": 256, "sample_rate": 32000}, "chimera": {"rate": "half"},
     "streams": {"pool_mb": 48}}

("sample_rate" only where Check found the device needs the room: 48000
otherwise. What plugs into Audio may have a part of its own, as
pocketry.prismo does.)

An app's own settings still win: the profile only fills in what nobody
chose.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def path() -> Path:
    return Path(os.environ.get("POCKETRY_PROFILE") or Path.home() / ".pocketry" / "device.json")


def load() -> dict:
    try:
        d = json.loads(path().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(profile: dict) -> Path:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    tmp.write_text(json.dumps(profile, indent=2))
    os.replace(tmp, p)
    return p


def get(section: str, key: str, default=None):
    v = load().get(section, {})
    return v.get(key, default) if isinstance(v, dict) else default
