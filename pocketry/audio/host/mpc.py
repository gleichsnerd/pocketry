"""Akai MPC plugins (native/src/mpc): finding them, trying them, putting them on a slot.

    found = scan([folder], cache)            # {uid: Plugin}, each tried once in a process of its own
    give(engine, "m1", found[uid], program)  # on an "mpc" slot (an instrument) or "mpcfx" (an effect)
    values = {f"c{i}": x * FULL ...}         # its controls are the slot's, c0 up, 0..FULL

A plugin is a folder with a plugin.json, as Akai's MPC Plugin SDK makes and
an MPC keeps in "VST2 Plugins". This runs the 64-bit ARM build of one that's
been made with the SDK. The plugins Akai and others sell are locked to an
MPC, and don't come like this.

One that crashes would take the app with it, so each is first opened, played
and turned about in another process, and only one that gets through is let in.
That's also when its controls, what they say, and its programs are written down.
"""
from __future__ import annotations

import ctypes as C
import json
import logging
import math
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .native import LIB_EXT, native_dir

log = logging.getLogger("pocketry")
FULL, CONTROLS, SAYS, PROGRAMS, PATIENCE = 8192, 256, 33, 128, 30.0
MARK = 7430.0
VERSION = 1                        # of what's written down
_lib = None


def lib():
    global _lib
    if _lib is None:
        _lib = C.CDLL(str(native_dir() / f"libpk_mpc{LIB_EXT}"))
        _lib.pk_mpc_open.argtypes = [C.c_char_p, C.c_int, C.c_float, C.c_int, C.c_char_p, C.c_int]
        _lib.pk_mpc_words.argtypes = [C.c_int, C.c_int, C.c_int, C.c_char_p, C.c_int]
        _lib.pk_mpc_get.argtypes, _lib.pk_mpc_get.restype = [C.c_int, C.c_int], C.c_float
        _lib.pk_mpc_set.argtypes = [C.c_int, C.c_int, C.c_float]
        _lib.pk_mpc_about.argtypes = _lib.pk_mpc_program.argtypes = [C.c_int, C.c_int]
        _lib.pk_mpc_close.argtypes = [C.c_int]
    return _lib


@dataclass
class Plugin:
    uid: str
    name: str
    maker: str
    path: str                      # its library
    effect: bool
    controls: list = field(default_factory=list)       # [{"name", "says": [33 across its travel]}]
    programs: list = field(default_factory=list)       # [{"name", "values": [0..1]}]
    pages: list = field(default_factory=list)          # [[control]], fours, as the maker laid out the knobs
    load: float = 0.0              # of one core of this machine, playing three notes
    wrong: str = ""                # why it can't be used

    def values(self, program: int = 0) -> dict:
        """A program's settings, as the slot's."""
        if not self.programs:
            return {}
        return {f"c{i}": float(round(x * FULL)) for i, x in enumerate(self.programs[max(0, min(len(self.programs) - 1, program))]["values"])}

    def says(self, i: int, x: float) -> str:
        """What a control says at a place 0..1, to the nearest of those asked for."""
        s = self.controls[i]["says"]
        return s[round(max(0.0, min(1.0, x)) * (len(s) - 1))] if s else f"{x * 100:.0f}%"


def _says(folder: Path) -> dict:
    """What its plugin.json says."""
    try:
        doc = json.loads((folder / "plugin.json").read_text(encoding="utf-8-sig"))
        if not isinstance(doc, dict):
            raise ValueError
    except (OSError, ValueError):
        raise ValueError("its plugin.json can't be read") from None
    return doc


def _library(folder: Path, doc: dict) -> Path:
    """Its library for this machine. ValueError: why there's none."""
    if sys.platform != "linux" or platform.machine().lower() not in ("aarch64", "arm64"):
        raise ValueError("MPC plugins need 64-bit ARM Linux")
    where = doc.get("file64") or (doc.get("file") if not doc.get("file32") else None)
    if not where:
        raise ValueError("it's only made for the 32-bit MPCs")
    path = (folder / where).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        raise ValueError("its 64-bit library is missing")
    return path


def folders(places) -> list:
    out = []
    for p in places:
        try:
            out += [f for f in sorted(Path(p).iterdir()) if (f / "plugin.json").is_file()]
        except OSError:
            pass
    return out


def scan(places, cache: Path) -> dict:
    """{uid: Plugin} of every plugin in these folders, the unusable ones too (`wrong` says why).
    Each is tried when it's new or has changed; what was learned is kept in `cache`."""
    try:
        doc = json.loads(cache.read_text())
        known = doc["plugins"] if doc.get("version") == VERSION else {}
    except (OSError, ValueError, KeyError, AttributeError):
        known = {}
    out, kept = {}, {}
    for f in folders(places):
        doc = {}
        try:
            doc = _says(f)
            path = _library(f, doc)
            st = path.stat()
            stamp = [st.st_size, int(st.st_mtime)]
            old = known.get(str(f))
            got = old["plugin"] if old and old["stamp"] == stamp else _try(f, path, doc)
            kept[str(f)] = {"stamp": stamp, "plugin": got}
            p = Plugin(**{**got, "path": str(path)})
        except (ValueError, OSError, TypeError, KeyError) as exc:
            p = Plugin(str(doc.get("uid") or f.name), str(doc.get("name") or f.name), str(doc.get("manufacturer") or ""), "", doc.get("kind") == "effect", wrong=str(exc))
        if p.uid not in out or out[p.uid].wrong:
            out[p.uid] = p
    if kept != known:
        from ...core.files import write_json_atomic
        cache.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(cache, {"version": VERSION, "plugins": kept})
    return out


def _try(folder: Path, path: Path, doc: dict) -> dict:
    """Try a plugin in a process of its own: what it told us, or what went wrong."""
    base = {"uid": str(doc.get("uid") or folder.name), "name": str(doc.get("name") or folder.name), "maker": str(doc.get("manufacturer") or ""),
            "path": str(path), "effect": str(doc.get("kind", "")).lower() == "effect" if "isInstrument" not in doc else not doc["isInstrument"]}
    top = str(Path(__file__).resolve().parents[3])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([top, *filter(None, [os.environ.get("PYTHONPATH")])])}
    try:
        got = subprocess.run([sys.executable, "-m", "pocketry.audio.host.mpc", str(path)], capture_output=True, timeout=PATIENCE, env=env, cwd=folder)
    except subprocess.TimeoutExpired:
        return {**base, "wrong": "it didn't answer when it was tried"}
    except OSError as exc:
        return {**base, "wrong": f"it couldn't be tried: {exc}"}
    line = next((x for x in got.stdout.decode(errors="replace").splitlines()[::-1] if x.startswith("PLUGIN ")), None)
    if got.returncode or line is None:
        log.warning("mpc: %s: exit %s: %s", folder.name, got.returncode, got.stderr.decode(errors="replace")[-600:])
        return {**base, "wrong": "it crashed when it was tried"}
    said = json.loads(line[7:])
    return {**base, **said, "pages": _pages(folder, [c["name"] for c in said.get("controls", ())])}


def _pages(folder: Path, names: list) -> list:
    """The controls in fours: as its maker laid the MPC's knobs out, then any those left out."""
    order, count = [], len(names)
    try:
        doc = json.loads((folder / "Plugin Skins" / "Q-Links.json").read_text(encoding="utf-8-sig"))
        for page in doc["Screen Mode Q-Links"]["map"]:
            links = page["Q-Links"]
            grid = [[13, 14, 15, 16], [9, 10, 11, 12], [5, 6, 7, 8], [1, 2, 3, 4]]                  # as they sit, from the top
            rows = [[links.get(f"Q-Link {k}", -1) for k in row] for row in grid]
            jumps = lambda g: sum(abs(b - a) for four in g for a, b in zip(four, four[1:]) if a >= 0 and b >= 0)          # noqa: E731
            for i in (i for four in min((rows, [list(x) for x in zip(*rows)]), key=jumps) for i in four):      # along or down: whichever keeps
                if isinstance(i, int) and 0 <= i < count and i not in order:                                   # what belongs together together
                    order.append(i)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    order += [i for i in range(count) if i not in order]
    order.sort(key=lambda i: names[i].startswith("MPE"))            # about a kind of keyboard there isn't one of here: last
    return [order[i:i + 4] for i in range(0, len(order), 4)]


def give(engine, slot_key: str, plugin: Plugin | None, program: int = 0) -> None:
    """Put a plugin on a slot, set to a program (None: take away what's there). Slow: not for the audio thread."""
    n = -1
    if plugin is not None:
        why = C.create_string_buffer(300)
        n = lib().pk_mpc_open(plugin.path.encode(), program, float(engine.sample_rate), engine.max_block, why, 300)
        if n < 0:
            raise ValueError(why.value.decode(errors="replace") or "it didn't start")
    try:
        engine.load_sample(engine.slot(slot_key).index, (C.c_float * 2)(MARK, n), 2, float(engine.sample_rate))
    except Exception:
        lib().pk_mpc_close(n)
        raise
    lib().pk_mpc_sweep()


# ---- in the process of its own --------------------------------------------------------------------------------
def _probe(path: str) -> dict:
    from .native import Engine
    e = Engine(48000, 512)
    e.load_plugin("pk_mpc")
    m, why = lib(), C.create_string_buffer(300)
    n = m.pk_mpc_open(path.encode(), 0, 48000.0, 512, why, 300)
    if n < 0:
        return {"wrong": why.value.decode(errors="replace")}
    b = C.create_string_buffer(256)

    def words(what, i=0):
        b.value = b""
        m.pk_mpc_words(n, what, i, b, 256)
        return b.value.decode("utf-8", errors="replace").strip()
    count, programs, synth = min(CONTROLS, m.pk_mpc_about(n, 0)), m.pk_mpc_about(n, 1), bool(m.pk_mpc_about(n, 4))
    names = [words(2, i) or f"Control {i + 1}" for i in range(count)]
    kept = []
    for k in range(min(PROGRAMS, programs)):
        m.pk_mpc_program(n, k)
        kept.append({"name": words(5, k) or f"Program {k + 1}", "values": [round(max(0.0, min(1.0, m.pk_mpc_get(n, i))), 5) for i in range(count)]})
    if not kept:
        kept = [{"name": "As it comes", "values": [round(max(0.0, min(1.0, m.pk_mpc_get(n, i))), 5) for i in range(count)]}]
    controls = []
    for i in range(count):
        was, says = m.pk_mpc_get(n, i), []
        for k in range(SAYS):
            m.pk_mpc_set(n, i, k / (SAYS - 1))
            text, unit = words(3, i), words(4, i)
            says.append(f"{text} {unit}".strip() if unit and unit.lower() not in text.lower() else text)
        m.pk_mpc_set(n, i, was)
        controls.append({"name": names[i], "says": says if any(says) else []})
    m.pk_mpc_close(n)
    # played as it will be, first as it comes and then with everything turned about
    kind = "mpc" if synth else "mpcfx"
    slot = e.add(kind, "x").index
    me = Plugin("", "", "", path, not synth)
    give(e, "x", me)
    buf, top, busy = (C.c_float * 1024)(), 0.0, 0.0
    for go in range(3):
        for i in range(count if go else 0):
            e.set_param(slot, i, FULL * ((i * 7 + go * 5) % 11) / 10)
        for k, note in enumerate((48, 60, 67)):
            e.note_on(note, .5 + k * .2, slot=slot) if synth else None
        t = time.perf_counter()
        for k in range(60):
            e.render_f32(buf, 512)
            top = max(top, max(buf), -min(buf))
        if go == 0:
            busy = (time.perf_counter() - t) / (60 * 512 / 48000)
        if synth:
            e.all_notes_off(slot=slot)
        for _ in range(10):
            e.render_f32(buf, 512)
    if not math.isfinite(top):
        return {"wrong": "it made a sound that isn't one"}
    e.reset()
    give(e, "x", None)
    return {"effect": not synth, "controls": controls, "programs": kept, "load": round(busy, 4)}


if __name__ == "__main__":
    try:
        said = _probe(sys.argv[1])
    except Exception as exc:  # noqa: BLE001 -- told to whoever asked
        said = {"wrong": str(exc) or type(exc).__name__}
    sys.stdout.flush()
    print("\nPLUGIN " + json.dumps(said), flush=True)
    os._exit(0)                    # past whatever a plugin does on the way out
