"""Write the factory presets (pocketry/audio/presets/<module>/<name>.json)
from each module's defaults and the changes below. Run after changing a
module's controls, then check the presets still sound as named.

    python3 tools/make_factory_presets.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pocketry.audio.host.native import Engine  # noqa: E402

PRESETS = {
    "chip": {"Arcade arpeggio": {"wave": 1, "arp": 2, "arp_speed": 14.0, "crunch": 0.3},
             "Laser drop": {"wave": 2, "sweep": -24.0, "sweep_time": 300.0, "env_release": 200.0},
             "Noise snare": {"wave": 4, "env_decay": 120.0, "env_sustain": 0.0, "env_release": 60.0}},
    "organ": {"Full stops": {f"bar{i}": 8 for i in range(1, 10)} | {"rotary": 1},
              "Jazz club": {"bar1": 8, "bar2": 8, "bar3": 8, "percussion": 2, "click": 0.4, "rotary": 1},
              "Spinning gospel": {"bar1": 8, "bar3": 8, "bar4": 8, "bar6": 4, "rotary": 2, "drive": 0.5}},
    "struck": {"Marimba": {"material": 0.0, "hardness": 0.4, "size": 0.5, "position": 0.3},
               "Vibes": {"material": 0.5, "hardness": 0.5, "size": 0.8, "position": 0.25},
               "Glass bell": {"material": 1.0, "hardness": 0.8, "size": 1.0, "position": 0.15}},
    "tube": {"Clarinet": {"mouthpiece": 0, "breath": 0.6, "stiffness": 0.5, "noise": 0.1},
             "Breathy flute": {"mouthpiece": 1, "breath": 0.5, "stiffness": 0.4, "noise": 0.45}},
    "bowed": {"Cello": {"pressure": 0.55, "speed": 0.5, "position": 0.2, "body": 0.7},
              "Scratchy fiddle": {"pressure": 0.9, "speed": 0.8, "position": 0.08, "body": 0.3}},
    "goose": {"Polite": {"anger": 0.0, "honks": 1}, "Furious": {"anger": 1.0, "honks": 5, "flap": 0.8}},
    "frogs": {"Bullfrog": {"size": 1.0, "rate": 0.8, "chorus": 0.0, "swamp": 0.3},
              "Spring peepers": {"size": 0.0, "rate": 4.0, "chorus": 1.0, "swamp": 0.8}},
    "moo": {"Lonely cow": {"herd": 1, "lowing": 0.8, "pasture": 0.6},
            "Busy barn": {"herd": 4, "lowing": 0.4, "cud": 0.6, "pasture": 0.2}},
    "string": {"Nylon": {"tension": 0.5, "decay": 2.0, "impulse": 0.35},
               "Bright steel": {"tension": 0.7, "decay": 4.0, "impulse": 0.85, "detune": 6.0}},
    "gurdy": {"Village dance": {"wheel": 0.65, "rosin": 0.55, "drones": 0.55, "drone_note": 43, "buzz": 0.6, "coup": 6},
              "Lament": {"wheel": 0.4, "rosin": 0.4, "drones": 0.7, "drone_note": 38, "buzz": 0.0, "coup": 0,
                         "env_attack": 250.0, "env_release": 600.0}},
    "pipes": {"Highland": {"chanter": 0.65, "drones": 0.55, "drone_note": 45, "grace": 32.0, "bag": 0.2},
              "Lament at dawn": {"chanter": 0.4, "drones": 0.75, "drone_note": 43, "grace": 55.0, "bag": 0.45}},
    "shawm": {"Town wait": {"bore": 0, "bite": 0.6, "size": 0.35, "breath": 0.2},
              "Crumhorn consort": {"bore": 1, "bite": 0.45, "size": 0.5, "breath": 0.15},
              "Great bass": {"bore": 0, "bite": 0.4, "size": 1.0, "breath": 0.3, "play_mode": 1}},
    "brass": {"Reveille": {"pitches": 0, "key": 34, "lips": 0.6, "blat": 0.45, "mute": 0.0},
              "Last post": {"pitches": 0, "key": 34, "lips": 0.35, "blat": 0.2, "env_attack": 60.0,
                            "env_release": 400.0},
              "Muted cornet": {"pitches": 1, "lips": 0.5, "blat": 0.3, "mute": 0.8}},
    "field": {"Regimental kit": {"drum": 5, "tension": 0.5, "snares": 0.75},
              "Snare roll": {"drum": 0, "tension": 0.55, "snares": 0.85, "roll": 0.6},
              "Funeral drum": {"drum": 0, "tension": 0.35, "snares": 0.0, "muffle": 0.8},
              "Timpani": {"drum": 3, "tension": 0.5}},
    "harp": {"Elven court": {"tone": 0.35, "decay": 6.0, "body": 0.6, "shimmer": 0.5, "run": 0},
             "Glissando": {"tone": 0.5, "decay": 4.0, "body": 0.4, "shimmer": 0.7, "run": 6}},
    "carnyx": {"War horn": {"growl": 0.45, "rattle": 0.4, "head": 0.6, "blare": 0.6},
               "Deep hall": {"growl": 0.2, "rattle": 0.1, "head": 1.0, "blare": 0.3, "env_attack": 250.0}},
    "forge": {"Smithy": {"strike": 5, "metal": 0.6, "weight": 0.5},
              "Ringing anvil": {"strike": 0, "metal": 1.0, "weight": 0.3},
              "Sledge": {"strike": 1, "weight": 1.0}},
    "positive": {"Chapel": {"stops": 1, "chiff": 0.45, "wind": 0.35},
                 "Stopped flute": {"stops": 0, "chiff": 0.7, "wind": 0.25},
                 "Regal": {"stops": 2, "chiff": 0.1, "wind": 0.3},
                 "Full plenum": {"stops": 3, "chiff": 0.4, "wind": 0.45, "tremulant": 0.0}},
    "fm": {"Electric piano": {"topology": 0, "frequency": 1.0, "amount": 0.35, "fade": 600.0, "feedback": 0.1},
           "Bell": {"topology": 0, "frequency": 3.5, "amount": 0.6, "fade": 1500.0}},
}
LIBS = {m: f"pk_{m}" for m in PRESETS}

engine = Engine(48000, 1024)
out = ROOT / "pocketry" / "audio" / "presets"
for module, presets in PRESETS.items():
    if module not in engine.modules:
        engine.load_plugin(LIBS[module])
    spec = engine.modules[module]
    ids = {p.id: p for p in spec.params}
    for name, changes in presets.items():
        bad = set(changes) - set(ids)
        if bad:
            raise SystemExit(f"{module} '{name}': no control {', '.join(sorted(bad))}")
        values = {pid: float(changes.get(pid, p.default)) for pid, p in ids.items()}
        for pid, v in values.items():
            p = ids[pid]
            values[pid] = max(p.min, min(p.max, v))
        folder = out / module
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.json").write_text(json.dumps({"version": 1, "module": module, "name": name,
                                                         "values": values}, indent=1) + "\n")
        print(f"{module}/{name}")
engine.close()
