#!/usr/bin/env python3
"""How much of a core Prism takes, patch by patch: the yardstick for fitting
it on a handheld. Eight notes held for three seconds per patch, rendered as
fast as this machine goes; prints each patch's share of real time.

    python3 tools/bench_prism.py                    # the built-in patches
    python3 tools/bench_prism.py ~/prism            # and every converted preset in a folder
    python3 tools/bench_prism.py --threads 3        # with voices spread over workers

A Cortex-A53 handheld (the TrimUI Brick class) runs about 4-5x slower a
core than a desktop x86 one; --a53 prints that estimate beside each.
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
sys.path.insert(0, str(ROOT / "tools"))

PATCHES = {
    "default": {},
    "3 osc x16 unison": dict(b_level=0.5, c_level=0.5, a_unison=16, b_unison=16, c_unison=16),
    "heavy": dict(b_level=0.5, c_level=0.5, a_unison=16, b_unison=16, c_unison=16, a_warp_mode=10, a_warp=0.5,
                  b_warp2_mode=13, b_warp2=0.5, c_warp_mode=1, c_warp=0.4, fx1_type=1, fx2_type=2, fx3_type=3,
                  fx4_type=7, f2_type=14),
}
A53 = 4.5


def run(values: dict, doc: dict | None = None, base: Path | None = None, seconds: float = 3.0, threads: int = 0) -> float:
    from pocketry.audio import Engine, ParamStore
    e = Engine(48000, 256)
    try:
        e.load_plugin("pk_prism")
        p = ParamStore(e)
        slot = e.add("prism", "m")
        p.register_slot(slot)
        for k, v in values.items():
            if f"m.{k}" in p:
                p.set(f"m.{k}", v)
        if doc is not None:
            import serum_convert as sc
            sc.send_extras(e, slot.index, doc, base)
        if threads:
            buf = (C.c_float * 4)(7195.0, 16.0, 4.0, float(threads))
            e.load_sample(slot.index, buf, 4, 48000.0)
        e.reset()
        for n in (48, 52, 55, 60, 64, 67, 71, 72):
            e.note_on(n, 0.8)
        buf = (C.c_float * 512)()
        for _ in range(20):
            e.render_multi(buf, 256, 2)
        t = time.perf_counter()
        blocks = int(48000 * seconds / 256)
        for _ in range(blocks):
            e.render_multi(buf, 256, 2)
        return (time.perf_counter() - t) / seconds
    finally:
        e.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", nargs="*", help="folders of Prism presets (converted ones, say)")
    ap.add_argument("--threads", type=int, default=0, help="worker threads for the voices")
    ap.add_argument("--a53", action="store_true", help="also print an estimate for a Cortex-A53 core")
    a = ap.parse_args(argv)
    rows = [(name, run(v, threads=a.threads)) for name, v in PATCHES.items()]
    for folder in a.folders:
        for jp in sorted(Path(folder).expanduser().glob("*.json")):
            doc = json.loads(jp.read_text())
            if doc.get("module") == "prism":
                rows.append((jp.stem, run(doc["values"], doc, jp.parent, threads=a.threads)))
    for name, share in rows:
        est = f"   A53 ~{share * A53 * 100:5.0f}%" if a.a53 else ""
        print(f"{name:28s} {share * 100:6.1f}%{est}")
    if len(rows) > 3:
        conv = [s for _n, s in rows[3:]]
        print(f"{'converted: mean / worst':28s} {sum(conv) / len(conv) * 100:6.1f}% / {max(conv) * 100:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
