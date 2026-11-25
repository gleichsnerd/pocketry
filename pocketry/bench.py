"""Measure this machine: startup, engine speed, the audio device and UI
frame times. Run it on the handheld before deciding what to optimise.

    python3 -m pocketry.bench                 # print a report
    python3 -m pocketry.bench --json out.json # also save the numbers
    python3 -m pocketry.bench --on-screen     # show progress on the display (device launcher)

Nothing here needs a sound card or a screen; with neither it uses the null
audio device and an off-screen display.
"""
from __future__ import annotations

import argparse
import ctypes as C
import json
import math
import os
import platform
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path


def _demo_wav(path: Path, sr: int = 32000, seconds: float = 3.0) -> None:
    frames = []
    for i in range(int(sr * seconds)):
        t = i / sr
        v = sum(math.sin(2 * math.pi * f * t) / (k + 1.5) for k, f in enumerate((110.0, 164.8, 220.0, 329.6)))
        frames.append(struct.pack("<h", int(max(-1.0, min(1.0, v * 0.4)) * 32000)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(frames))


def bench_startup() -> dict:
    """Time a fresh interpreter importing the framework, twice: the second
    run shows what the compiled-Python cache saves."""
    code = "import time,sys;t=time.perf_counter();import pygame;a=time.perf_counter();" \
           "import pocketry.core, pocketry.audio;b=time.perf_counter();print(a-t,b-a)"
    env = dict(os.environ, PYGAME_HIDE_SUPPORT_PROMPT="1", SDL_VIDEODRIVER="dummy")
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent) + os.pathsep + env.get("PYTHONPATH", "")
    runs = []
    for _ in range(2):
        t0 = time.perf_counter()
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        total = time.perf_counter() - t0
        try:
            pg, pk = (float(x) for x in out.stdout.split()[-2:])
        except (ValueError, IndexError):
            return {"error": (out.stderr or "import failed").strip()[-200:]}
        runs.append({"process_s": total, "import_pygame_s": pg, "import_pocketry_s": pk})
    return {"first": runs[0], "second": runs[1]}


def bench_engine(seconds: float, sr: int = 48000) -> dict:
    from .audio.host.native import Engine
    from .audio.host.params import ParamStore
    from .audio.host.samples import load_wav

    def speed(build, label: str) -> dict:
        e = Engine(sr, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        store = ParamStore(e)
        build(e, store)
        frames = int(seconds * sr)
        buf = (C.c_int16 * 2048)()
        e.render_s16(buf, 1024)  # warm up
        t0 = time.perf_counter()
        done = 0
        while done < frames:
            e.render_s16(buf, 256)
            done += 256
        dt = time.perf_counter() - t0
        e.close()
        return {"patch": label, "x_realtime": seconds / dt, "core_percent": 100.0 * dt / seconds}

    tmp = Path(tempfile.mkdtemp()) / "bench.wav"
    _demo_wav(tmp)
    sample = load_wav(tmp)

    def chain(*mods):
        def build(e, store):
            for m in mods:
                slot = e.add(m)
                store.register_slot(slot)
                if m == "grain":
                    e.load_sample(slot.index, sample.data, sample.frames, sample.sample_rate)
            if "osc" in mods:
                store.set("osc.drone", 1)
                store.set("osc.level", 0.5)
        return build

    def densest(e, store):
        chain("grain", "osc", "filter", "delay", "reverb")(e, store)
        store.set("grain.density", 100.0)
        store.set("grain.size", 1000.0)

    out = [speed(chain("grain", "osc", "filter", "delay", "reverb"), "full chain, default patch"),
           speed(densest, "full chain, 48 overlapping grains")]
    out += [speed(chain(m), f"{m} alone") for m in ("grain", "osc", "filter", "delay", "reverb")]
    return {"sample_rate": sr, "results": out}


# A note engine should leave room for a band: with eight players and their
# effects sharing one core, each gets about this much of it at the worst.
ENGINE_BUDGET_PERCENT = 10.0


def bench_engines(seconds: float, sr: int = 48000, chord=(36, 43, 48, 55, 60, 64, 67, 72)) -> dict:
    """Every note engine built here, playing a full eight-note chord (its
    worst case) on its own: how much of a core each one takes. Engines over
    ENGINE_BUDGET_PERCENT are flagged."""
    from .audio.host.native import Engine, native_dir
    from .audio.host.params import ParamStore
    from .audio.host.native import lib_ext

    out = []
    ext = lib_ext()
    for lib_path in sorted(native_dir().glob(f"libpk_*{ext}")):
        lib = lib_path.name[3:-len(ext)]
        if lib in ("pk_audio",):
            continue
        probe = Engine(sr, 1024)
        try:
            ids = probe.load_plugin(lib)
        except Exception:  # noqa: BLE001 -- a library for another machine, or not a module library
            probe.close()
            continue
        notes = [m for m in ids if probe.modules[m].accepts_notes and probe.modules[m].kind == 0]
        probe.close()
        for module in notes:
            e = Engine(sr, 1024)
            e.load_plugin(lib)
            store = ParamStore(e)
            store.register_slot(e.add(module, "m"))
            if "m.play_mode" in store:
                store.set("m.play_mode", 0)  # every voice, not one
            for n in chord:
                e.note_on(n, 0.9)
            buf = (C.c_int16 * 2048)()
            e.render_s16(buf, 1024)
            frames = int(seconds * sr)
            t0 = time.perf_counter()
            done = 0
            while done < frames:
                e.render_s16(buf, 256)
                done += 256
            dt = time.perf_counter() - t0
            e.close()
            pct = 100.0 * dt / seconds
            out.append({"module": module, "library": lib, "core_percent": pct,
                        "over_budget": pct > ENGINE_BUDGET_PERCENT})
    out.sort(key=lambda r: -r["core_percent"])
    return {"sample_rate": sr, "budget_percent": ENGINE_BUDGET_PERCENT, "chord": list(chord), "results": out}


def bench_audio(seconds: float, sr: int = 48000) -> dict:
    """Open the real audio device if there is one (else the null device) and
    let the C callback run for a while at a few block sizes."""
    from .audio.host.device import NativeBackend
    from .audio.host.native import Engine
    from .audio.host.params import ParamStore

    results = []
    for block in (128, 256, 512):
        e = Engine(sr, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        store = ParamStore(e)
        for m in ("osc", "filter", "delay", "reverb"):
            store.register_slot(e.add(m))
        store.set("osc.level", 0.0)  # silent: this measures the plumbing, not your ears
        row = {"block": block}
        try:
            try:
                b = NativeBackend(e, sr, block)
            except OSError as exc:
                row["note"] = f"no real device ({exc}); used the null device"
                b = NativeBackend(e, sr, block, device_backend="null")
            b.start()
            time.sleep(max(1.0, seconds / 3))
            calls = b.callbacks
            row.update(device=b.device_backend, period=b.period, callbacks_per_s=calls / max(1.0, seconds / 3),
                       load_percent=100.0 * b.load, latency_ms=1000.0 * 3 * b.period / sr,
                       dropped_blocks=e.dropped)
            b.stop()
        except OSError as exc:
            row["error"] = str(exc)
        e.close()
        results.append(row)
    return {"results": results}


def bench_ui(frames: int) -> dict:
    import pygame

    from .audio import Audio, ParamPages, SampleView
    from .core import App
    from .core.input import InputEvent

    d = Path(tempfile.mkdtemp())
    app = App("Bench", d)
    audio = Audio(app, backend="null", midi=False)
    for _lib in ("pk_grain", "pk_osc", "pk_fx"):
        audio.load_plugin(_lib)
    for m in ("grain", "osc", "filter", "delay", "reverb"):
        audio.add(m)
    _demo_wav(d / "s.wav")
    audio.load_sample("grain", d / "s.wav")
    pages = [("GRAIN", ["grain.position", "grain.scan", "grain.size", "grain.density",
                        "grain.pitch", "grain.spray", "grain.spread", "grain.level"]),
             ("SPACE", ["delay.time", "delay.feedback", "delay.tone", "delay.mix",
                        "reverb.size", "reverb.damp", "reverb.mix", "delay.pingpong"], "knobs")]
    app.push(ParamPages(pages, view=SampleView("grain")))
    app._draw(0)
    app._draw(0)
    tree = app.top
    buf = (C.c_int16 * 2048)()

    def run(label: str, before) -> dict:
        times = []
        for i in range(frames):
            before(i)
            t0 = time.perf_counter()
            app._draw(0)
            times.append(time.perf_counter() - t0)
        times.sort()
        mean = sum(times) / len(times)
        return {"case": label, "mean_ms": mean * 1000, "worst_ms": times[-1] * 1000,
                "percent_of_60hz_frame": 100.0 * mean / (1 / 60)}

    def everything(i):
        tree._force = True
        tree.damage()

    out = [run("everything redrawn", everything),
           run("idle", lambda i: None),
           run("audio playing (meters, playhead)", lambda i: audio.engine.render_s16(buf, 1024)),
           run("adjusting a parameter", lambda i: tree.dispatch(InputEvent("RIGHT" if i % 2 == 0 else "LEFT", "repeat"))),
           run("moving focus", lambda i: tree.dispatch(InputEvent("DOWN", "repeat"))),
           run("switching page", lambda i: tree.dispatch(InputEvent("R1", "press")))]
    out += _bench_tracker(app, audio, frames, run)
    size = app.display.get_size()
    app.close()
    return {"display": list(size), "driver": pygame.display.get_driver(), "results": out}


def _bench_tracker(app, audio, frames: int, run) -> list:
    """The tracker with four 64-step tracks playing: the busiest page there is."""
    from .audio import Music, TrackerView
    from .core.ui import Screen
    audio.load_plugin("pk_chip")
    audio.add("chip", "bench_chip")
    music = Music(app, bpm=140.0)
    for k in range(4):
        t = music.add_track(f"t{k}", slot="bench_chip", length=64)
        for i in range(0, 64, 3):
            t.set(i, 48 + i % 24)
    app.push(Screen(TrackerView()))
    app._draw(0)
    music.play()
    buf = (C.c_float * 2048)()

    def step(i):
        music.sequencer.advance(audio.engine.frames + 4096)
        audio.engine.render_f32(buf, 800)
    result = [run("tracker, four tracks playing", step)]
    music.stop()
    app.pop()
    return result


def report(data: dict) -> str:
    L = []
    s = data["system"]
    L.append(f"Pocketry {s['pocketry']} benchmark")
    L.append(f"{s['machine']}, {s['system']}, Python {s['python']}, {s['cpus']} CPUs")
    L.append("")
    st = data["startup"]
    if "error" in st:
        L.append(f"Startup: could not measure ({st['error']})")
    else:
        for name in ("first", "second"):
            r = st[name]
            L.append(f"Startup, {name} run: {r['process_s']:.2f} s  "
                     f"(pygame {r['import_pygame_s']:.2f} s, pocketry {r['import_pocketry_s']:.2f} s)")
    L.append("")
    L.append(f"Engine at {data['engine']['sample_rate']} Hz (higher is better; below 1x cannot play)")
    for r in data["engine"]["results"]:
        L.append(f"  {r['patch']:36s} {r['x_realtime']:7.1f}x real time   {r['core_percent']:5.1f}% of a core")
    if "engines" in data:
        en = data["engines"]
        L.append("")
        L.append(f"Each note engine with an eight-note chord (budget {en['budget_percent']:.0f}% of a core each)")
        for r in en["results"]:
            flag = "  OVER BUDGET" if r["over_budget"] else ""
            L.append(f"  {r['module']:14s} {r['core_percent']:5.1f}% of a core{flag}")
    L.append("")
    L.append("Audio device, driven from C")
    for r in data["audio"]["results"]:
        if "error" in r:
            L.append(f"  block {r['block']:4d}: failed: {r['error']}")
            continue
        L.append(f"  block {r['block']:4d}: {r['device']}, period {r['period']}, about {r['latency_ms']:.0f} ms buffered, "
                 f"load {r['load_percent']:.1f}%, dropped blocks {r['dropped_blocks']}")
        if r.get("note"):
            L.append(f"              {r['note']}")
    L.append("")
    u = data["ui"]
    L.append(f"UI frames on a {u['display'][0]}x{u['display'][1]} display ({u['driver']})")
    for r in u["results"]:
        L.append(f"  {r['case']:34s} {r['mean_ms']:7.2f} ms mean  {r['worst_ms']:7.2f} ms worst  "
                 f"{r['percent_of_60hz_frame']:5.1f}% of a 60 Hz frame")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=4.0, help="audio rendered per engine test")
    ap.add_argument("--frames", type=int, default=120, help="frames per UI test")
    ap.add_argument("--json", help="also write the numbers to this file")
    ap.add_argument("--out", help="also write the report text to this file")
    ap.add_argument("--on-screen", action="store_true", help="use the real display and show the report on it")
    args = ap.parse_args(argv)
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    if not args.on_screen:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    else:
        os.environ.setdefault("PK_FULLSCREEN", "1")
    from . import __version__

    data = {"system": {"pocketry": __version__, "machine": platform.machine(), "system": platform.platform(),
                       "python": platform.python_version(), "cpus": os.cpu_count()}}
    for name, fn in (("startup", bench_startup), ("engine", lambda: bench_engine(args.seconds)),
                     ("engines", lambda: bench_engines(min(args.seconds, 2.0))),
                     ("audio", lambda: bench_audio(args.seconds)), ("ui", lambda: bench_ui(args.frames))):
        print(f"measuring {name}...", flush=True)
        data[name] = fn()
    text = report(data)
    print()
    print(text)
    if args.json:
        Path(args.json).write_text(json.dumps(data, indent=2))
    if args.out:
        Path(args.out).write_text(text + "\n")
    if args.on_screen:
        _show(text)
    return 0


def _show(text: str) -> None:
    """Put the report on the display and wait for any button."""
    import pygame
    pygame.display.init()
    pygame.font.init()
    pygame.joystick.init()
    for i in range(pygame.joystick.get_count()):
        pygame.joystick.Joystick(i)
    screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    font = pygame.font.Font(None, max(14, screen.get_height() // 36))
    screen.fill((14, 15, 18))
    y = 12
    for line in text.splitlines() + ["", "Saved to user/bench.txt. Press any button."]:
        screen.blit(font.render(line, True, (224, 226, 230)), (12, y))
        y += font.get_height() + 2
    pygame.display.flip()
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        for ev in pygame.event.get():
            if ev.type in (pygame.JOYBUTTONDOWN, pygame.KEYDOWN, pygame.QUIT):
                pygame.quit()
                return
        time.sleep(0.05)
    pygame.quit()


if __name__ == "__main__":
    sys.exit(main())
