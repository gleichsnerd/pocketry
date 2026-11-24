#!/usr/bin/env python3
"""What each engine costs: every instrument plays 1 and then 8 held notes
for a few seconds, rendered as fast as it goes, and the time it took is
reported as a share of real time (100% = one core, flat out). Run it on the
machine you mean to play on; a handheld's slower cores cost several times
what a desktop's do, so this is the number to plan a set around.

    python3 tools/cpu_budget.py                 # every instrument
    python3 tools/cpu_budget.py fm wavetable    # just these
    python3 tools/cpu_budget.py --json out.json
"""
from __future__ import annotations

import argparse
import ctypes as C
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pocketry.audio.host.native import Engine  # noqa: E402

SR, BLOCK = 48000, 256
CHORD = (48, 55, 60, 64, 67, 71, 74, 79)


def plugins() -> list[str]:
    from pocketry.audio.host.native import LIB_EXT, native_dir  # the libraries this machine built
    return sorted(p.name[: -len(LIB_EXT)].removeprefix("lib") for p in native_dir().glob(f"*pk_*{LIB_EXT}")
                  if p.name != f"libpocketry{LIB_EXT}")


def measure(module: str, notes: int, seconds: float) -> float | None:
    e = Engine(SR, BLOCK)
    try:
        for lib in plugins():
            try:
                e.load_plugin(lib)
            except Exception:  # noqa: BLE001 - a library this build lacks
                pass
        try:
            slot = e.add(module, "m")
        except Exception:  # noqa: BLE001
            return None
        if not slot.module.accepts_notes:
            return None
        e.reset()
        for n in CHORD[:notes]:
            e.note_on(n, 0.8, slot=slot.index)
        buf = (C.c_float * (2 * BLOCK))()
        blocks = int(seconds * SR / BLOCK)
        for _ in range(8):  # warm up
            e.render_f32(buf, BLOCK)
        t0 = time.perf_counter()
        for _ in range(blocks):
            e.render_f32(buf, BLOCK)
        return (time.perf_counter() - t0) / (blocks * BLOCK / SR)
    finally:
        e.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("modules", nargs="*")
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--json")
    args = ap.parse_args()
    probe = Engine(SR, BLOCK)
    for lib in plugins():
        try:
            probe.load_plugin(lib)
        except Exception:  # noqa: BLE001
            pass
    names = args.modules or sorted(m for m, spec in probe.modules.items() if spec.accepts_notes)
    probe.close()
    rows = {}
    print(f"{'engine':<14}{'1 note':>9}{'8 notes':>9}{'per voice':>11}")
    for m in names:
        one, eight = measure(m, 1, args.seconds), measure(m, 8, args.seconds)
        if one is None or eight is None:
            print(f"{m:<14}{'—':>9}")
            continue
        per = max(0.0, (eight - one) / 7)
        rows[m] = {"one": one, "eight": eight, "per_voice": per}
        print(f"{m:<14}{one:>8.1%}{eight:>9.1%}{per:>10.2%}")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
