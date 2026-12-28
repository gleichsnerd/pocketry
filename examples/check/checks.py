"""The measurements Pocketry Check makes. Each check is a function taking a
Run and returning a Result; none needs the screen, so `main.py --headless`
runs them on a desktop or in CI. A check that throws is recorded as an
error with its traceback and the rest carry on.

Durations scale with Run.quick (the tests run everything in seconds).
"""
from __future__ import annotations

import array
import ctypes as C
import glob
import json
import os
import platform
import random
import shutil
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

PASS, MARGINAL, FAIL, SKIP, ERROR, INFO = "pass", "marginal", "fail", "skip", "error", "info"
SR = 48000


@dataclass
class Result:
    name: str
    status: str = INFO
    summary: str = ""
    data: dict = field(default_factory=dict)
    seconds: float = 0.0


def _scratch() -> Path:
    user = Path(__file__).resolve().parent / "user"
    try:
        user.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="pkcheck-", dir=user))
    except OSError:   # a read-only copy
        return Path(tempfile.mkdtemp(prefix="pkcheck-"))


def filesystem(path) -> tuple[str, str]:
    """(kind, device) of the filesystem a path is on: ("ext4", "/dev/mmcblk1p2")."""
    best = ("?", "?", "")
    full = str(Path(path).resolve())
    for line in (read("/proc/mounts", "") or "").splitlines():
        dev, where, kind = (line.split() + ["", "", ""])[:3]
        where = where.replace("\\040", " ")
        if (full == where or full.startswith(where.rstrip("/") + "/")) and len(where) >= len(best[2]):
            best = (kind, dev, where)
    return best[0], best[1]


@dataclass
class Run:
    quick: bool = False
    # beside the app, on the card or flash its sounds live on: a handheld's /tmp is often memory
    scratch: Path = field(default_factory=lambda: _scratch())
    progress: object = None   # fn(text): what's happening, for the screen
    results: list = field(default_factory=list)
    suggest: dict = field(default_factory=dict)   # the device profile it will write

    def say(self, text: str) -> None:
        if self.progress:
            self.progress(text)

    def secs(self, full: float, quick: float = 0.2) -> float:
        return quick if self.quick else full


def read(path, default=None):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return default


def num(path, default=None, scale=1.0):
    v = read(path)
    try:
        return float(v) * scale
    except (TypeError, ValueError):
        return default


# ---- the machine ----------------------------------------------------------------------------
def cpu_freqs() -> list:
    out = []
    for d in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq")):
        out.append({"cpu": Path(d).parent.name, "now_mhz": num(f"{d}/scaling_cur_freq", scale=0.001),
                    "max_mhz": num(f"{d}/cpuinfo_max_freq", scale=0.001), "governor": read(f"{d}/scaling_governor")})
    return out


def temps() -> dict:
    out = {}
    for d in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        t = num(f"{d}/temp", scale=0.001)
        if t is not None:
            out[read(f"{d}/type", Path(d).name)] = round(t, 1)
    return out


def battery() -> dict | None:
    for d in sorted(glob.glob("/sys/class/power_supply/*")):
        if read(f"{d}/type") == "Battery":
            return {"name": Path(d).name, "percent": num(f"{d}/capacity"), "status": read(f"{d}/status"),
                    "volts": num(f"{d}/voltage_now", scale=1e-6), "amps": num(f"{d}/current_now", scale=1e-6)}
    return None


def meminfo() -> dict:
    out = {}
    for line in (read("/proc/meminfo", "") or "").splitlines():
        k, _, v = line.partition(":")
        if v.strip().endswith("kB"):
            out[k] = int(v.split()[0]) // 1024
    return out


def rss_mb() -> float | None:
    for line in (read("/proc/self/status", "") or "").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return None


def check_system(run: Run) -> Result:
    import pygame
    cpu = read("/proc/cpuinfo", "") or ""
    model = next((l.split(":", 1)[1].strip() for l in cpu.splitlines()
                  if l.lower().startswith(("model name", "hardware", "cpu part"))), platform.processor())
    os_name = {}
    for line in (read("/etc/os-release", "") or "").splitlines():
        k, _, v = line.partition("=")
        os_name[k] = v.strip('"')
    firmware = (read("/usr/share/batocera/batocera.version") or read("/usr/share/knulli/knulli.version")
                or os_name.get("PRETTY_NAME"))
    box64 = shutil.which("box64") or next((p for p in ("/usr/bin/box64", "/usr/local/bin/box64")
                                           + tuple(glob.glob("/roms*/ports/PortMaster/**/box64", recursive=True))
                                           if os.path.exists(p)), None)
    mem = meminfo()
    data = {"machine": platform.machine(), "system": platform.system(), "kernel": platform.release(),
            "firmware": firmware, "cpu": model, "cores": os.cpu_count(), "freqs": cpu_freqs(),
            "python": platform.python_version(), "pygame": pygame.version.ver,
            "ram_mb": mem.get("MemTotal"), "ram_free_mb": mem.get("MemAvailable"),
            "box64": box64, "temps": temps(), "battery": battery(), "root": hasattr(os, "geteuid") and os.geteuid() == 0}
    run.suggest["device"] = firmware or platform.node()
    summary = (f"{data['machine']}, {data['cores']} cores, {data['ram_mb'] or '?'} MB RAM, "
               f"{firmware or data['system']}; box64 {'found' if box64 else 'not found'}")
    return Result("System", INFO, summary, data)


# ---- storage ---------------------------------------------------------------------------------
def check_storage(run: Run) -> Result:
    size_mb = 8 if run.quick else 64
    path = run.scratch / "speed.bin"
    block = os.urandom(1 << 20)
    t0 = time.perf_counter()
    with open(path, "wb") as f:
        for _ in range(size_mb):
            f.write(block)
        f.flush()
        os.fsync(f.fileno())
    write = size_mb / (time.perf_counter() - t0)
    cold = False
    if hasattr(os, "geteuid") and os.geteuid() == 0:  # forget the page cache so the reads come off the card
        try:
            Path("/proc/sys/vm/drop_caches").write_text("3\n")
            cold = True
        except OSError:
            pass
    t0 = time.perf_counter()
    with open(path, "rb") as f:
        while f.read(1 << 20):
            pass
    seq = size_mb / (time.perf_counter() - t0)
    lat = []
    with open(path, "rb", buffering=0) as f:
        n = (size_mb << 20) // 65536
        for _ in range(40 if run.quick else 300):
            f.seek(random.randrange(n) * 65536)
            t0 = time.perf_counter()
            f.read(65536)
            lat.append((time.perf_counter() - t0) * 1000)
    lat.sort()
    p99 = lat[int(len(lat) * 0.99) - 1]
    path.unlink()
    free = shutil.disk_usage(run.scratch).free >> 20
    # a stream block is 64 KB, 0.34 s of sound; four streams read ahead two each
    status = PASS if p99 < 40 and seq > 8 else MARGINAL if p99 < 150 else FAIL
    kind, device = filesystem(run.scratch)
    memory = kind in ("tmpfs", "ramfs")
    if memory:
        status = MARGINAL   # fast, but not what the sounds play from
    data = {"write_mb_s": round(write, 1), "read_mb_s": round(seq, 1), "cold_cache": cold,
            "block_ms_p50": round(lat[len(lat) // 2], 2), "block_ms_p99": round(p99, 2), "free_mb": free,
            "filesystem": kind, "device": device}
    return Result("Storage", status, f"{'MEMORY, not the card: ' if memory else ''}{kind} on {device}: read {seq:.0f} MB/s, a 64 KB block in {lat[len(lat) // 2]:.1f} ms "
                  f"(worst 1%: {p99:.1f} ms){'' if cold else ', page cache warm'}", data)


# ---- audio -----------------------------------------------------------------------------------
def _busy_engine(block: int):
    """An engine making a moderate noise: a chord on two instruments through a delay and reverb."""
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore
    e = Engine(SR, max(block, 1024))
    for lib in ("pk_prismo_instruments", "pk_osc", "pk_fx"):
        e.load_plugin(lib)
    store = ParamStore(e)
    for m in ("fm", "osc", "delay", "reverb"):
        store.register_slot(e.add(m))
    e.set_gain(0.05)  # quiet: it's a test, not a song
    for n in (48, 55, 60, 64):
        e.note_on(n, 0.6)
    return e


def check_audio_out(run: Run) -> Result:
    from pocketry.audio.host.device import NativeBackend
    rows, best = [], None
    for block in (64, 128, 256, 512):
        run.say(f"Audio out: blocks of {block}")
        e = _busy_engine(block)
        row = {"block": block}
        try:
            b = NativeBackend(e, SR, block)
            b.start()
            time.sleep(run.secs(3.0, 0.3))
            dur = run.secs(3.0, 0.3)
            calls = b.callbacks
            row.update(device=b.device_backend, period=b.period, outputs=b.device_channels,
                       callbacks_per_s=round(calls / dur, 1), expected_per_s=round(SR / max(1, b.period), 1),
                       load_peak=round(e.load_peak(), 3), dropped=e.dropped,
                       latency_ms=round(1000.0 * 3 * b.period / SR, 1))
            b.stop()
            ok = e.dropped == 0 and e.load_peak() < 0.85 and calls / dur > 0.9 * SR / max(1, b.period)
            row["stable"] = ok
            if ok and best is None and block >= 128:
                best = block
        except OSError as exc:
            row["error"] = str(exc)
        e.close()
        rows.append(row)
    if all("error" in r for r in rows):
        return Result("Audio out", FAIL, f"no device opened: {rows[0]['error']}", {"blocks": rows})
    if best is None:
        return Result("Audio out", MARGINAL, "every block size dropped audio", {"blocks": rows})
    run.suggest.setdefault("audio", {})["block"] = best
    r = next(r for r in rows if r["block"] == best)
    return Result("Audio out", PASS, f"{r.get('device')}: smallest steady block {best} "
                  f"(about {r.get('latency_ms')} ms), peak load {100 * r['load_peak']:.0f}%", {"blocks": rows})


def check_audio_in(run: Run) -> Result:
    from pocketry.audio.host.device import NativeBackend
    from pocketry.audio.host.native import Engine
    e = Engine(SR, 1024)
    try:
        b = NativeBackend(e, SR, 256, inputs=2)
    except OSError as exc:
        e.close()
        return Result("Audio in", INFO, f"none opened ({exc})", {"error": str(exc)})
    got = b.inputs
    b.stop()
    e.close()
    if not got:
        return Result("Audio in", INFO, "no input channels (a USB interface would add them)", {"inputs": 0})
    return Result("Audio in", PASS, f"{got} input channel{'s' if got > 1 else ''}", {"inputs": got})


def check_midi(run: Run) -> Result:
    from pocketry.audio.host.midi import list_ports
    ports = list_ports()
    return Result("MIDI", INFO, ", ".join(n for _p, n in ports) if ports else "no wired MIDI devices",
                  {"ports": [{"path": p, "name": n} for p, n in ports]})


# ---- the engines --------------------------------------------------------------------------
def _plugins():
    from pocketry.audio.host.native import LIB_EXT, native_dir
    return sorted(p.name[3:-len(LIB_EXT)] for p in native_dir().glob(f"libpk_*{LIB_EXT}")
                  if p.name[3:-len(LIB_EXT)] not in ("pk_audio",))


def _cost(e, seconds: float) -> float:
    """Share of a core spent rendering `seconds` of sound, as fast as it goes."""
    buf = (C.c_float * 512)()
    n = int(seconds * SR) // 256
    t0 = time.perf_counter()
    for _ in range(n):
        e.render_f32(buf, 256)
    return (time.perf_counter() - t0) / (n * 256 / SR)


def check_engines(run: Run) -> Result:
    from pocketry.audio.host.native import Engine
    rows, worst = [], 0.0
    for lib in _plugins():
        e = Engine(SR, 1024)
        try:
            kinds = e.load_plugin(lib)
        except Exception as exc:  # noqa: BLE001
            rows.append({"plugin": lib, "error": str(exc)})
            e.close()
            continue
        e.close()
        for kind in kinds:
            e = Engine(SR, 1024)
            e.load_plugin(lib)
            try:
                e.add(kind)
                run.say(f"Engines: {kind}")
                e.note_on(60, 0.8)
                one = _cost(e, run.secs(0.5, 0.05))
                for n in (48, 52, 55, 64, 67, 71, 74):
                    e.note_on(n, 0.8)
                eight = _cost(e, run.secs(0.5, 0.05))
                rows.append({"plugin": lib, "module": kind, "one_note": round(100 * one, 1),
                             "eight_notes": round(100 * eight, 1)})
                worst = max(worst, eight)
            except Exception as exc:  # noqa: BLE001
                rows.append({"plugin": lib, "module": kind, "error": str(exc)})
            e.close()
    rows.sort(key=lambda r: -r.get("eight_notes", 0))
    heavy = [r for r in rows if r.get("eight_notes", 0) > 50]
    status = PASS if not heavy else MARGINAL
    top = ", ".join(f"{r['module']} {r['eight_notes']:.0f}%" for r in rows[:3] if "eight_notes" in r)
    return Result("Engines", status, f"{len(rows)} modules; dearest at eight notes: {top}",
                  {"modules": rows})


def check_chimera(run: Run) -> Result:
    from pocketry.audio.host import speech
    from pocketry.audio.host.native import Engine
    if not speech.available():
        return Result("CHIMERA", SKIP, "not built for this machine")
    rows = {}
    try:
        for rate in ("full", "half", "third"):
            speech.set_rate(rate)
            for kind in ("voice", "critter", "mouth"):
                run.say(f"CHIMERA {kind} at {rate}")
                e = Engine(SR, 1024)
                e.load_plugin("pk_chimera")
                e.add(kind)
                e.note_on(57, 0.9)
                rows.setdefault(kind, {})[rate] = round(100 * _cost(e, run.secs(1.0, 0.05)), 1)
                e.close()
    finally:
        speech.set_rate("auto")
    pick = next((r for r in ("full", "half", "third") if rows["voice"][r] < 45), None)
    if pick:
        run.suggest.setdefault("chimera", {})["rate"] = pick
        return Result("CHIMERA", PASS, f"one live voice: {rows['voice'][pick]:.0f}% of a core at {pick} rate",
                      {"cost": rows, "suggested": pick})
    return Result("CHIMERA", MARGINAL, f"a live voice costs {rows['voice']['third']:.0f}% even at a third: "
                  "speak and sing into samples", {"cost": rows})


def check_heavy(run: Run) -> Result:
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore
    rows = {}

    def patch(lib, kind, params, notes):
        e = Engine(SR, 1024)
        e.load_plugin(lib)
        store = ParamStore(e)
        store.register_slot(e.add(kind, "x"))
        for k, v in params.items():
            store.set(f"x.{k}", v)
        for n in notes:
            e.note_on(n, 0.8)
        _cost(e, 0.1)  # past the attack
        c = _cost(e, run.secs(2.0, 0.1))
        e.close()
        return round(100 * c, 1)

    drone = {"s1_type": 1, "s2_type": 2, "s3_type": 3, "s3_mode": 1, "s4_type": 5, "s4_mode": 2, "s3_level": 0.5,
             "s4_level": 0.5, "comb_mix": 0.3, "reverb_mix": 0.5, "reverb_shimmer": 0.5, "delay_mix": 0.3,
             "tape_wow": 0.5, "tape_drive": 0.4}
    drone.update({f"bed{b}_level": 0.4 for b in range(1, 17)})
    run.say("Heavy patches: drone")
    rows["drone, everything on, 4 notes"] = patch("pk_prismo_instruments", "drone", drone, (45, 52, 57, 64))
    rows["drone, a preset's worth (2 sources, 3 beds), 2 notes"] = patch(
        "pk_prismo_instruments", "drone", {"s1_type": 1, "s2_type": 2, "bed1_level": 0.4, "bed6_level": 0.3, "bed13_level": 0.3},
        (45, 52))
    run.say("Heavy patches: prism")
    rows["prism, all on, 8 notes"] = patch("pk_prism", "prism", {
        "a_unison": 7, "b_level": 0.8, "b_unison": 7, "sub_level": 0.5, "noise_level": 0.3, "f1_type": 2,
        "f2_type": 7, "f1_drive": 1.0}, (36, 43, 48, 55, 60, 64, 67, 72))
    rows["prism, wide saws preset, 4 notes"] = patch("pk_prism", "prism", {
        "a_position": 0.5, "a_unison": 7, "b_level": 0.6, "b_unison": 5, "f1_type": 2}, (48, 55, 60, 64))
    worst = max(rows.values())
    status = PASS if worst < 60 else MARGINAL if worst < 95 else FAIL
    return Result("Heavy patches", status, "; ".join(f"{k}: {v:.0f}%" for k, v in rows.items()), {"cost": rows})


# ---- streams -------------------------------------------------------------------------------
def check_streams(run: Run) -> Result:
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore
    from pocketry.audio.host.streams import Streams
    seconds = 12 if run.quick else 60
    files = []
    tone = array.array("f", (0.3 * ((i * 7919) % 2000 / 1000.0 - 1.0) for i in range(SR)))  # a buzz, a second long
    for k in range(8):
        p = run.scratch / f"stream{k}.f32"
        with open(p, "wb") as f:
            for _ in range(seconds):
                f.write(bytes(tone))
        files.append(p)
    rows = []
    for count in (1, 4, 8):
        run.say(f"Streams: {count} at once")
        e = Engine(SR, 1024)
        e.stream_pool(512)
        e.load_plugin("pk_prismo_instruments")
        store = ParamStore(e)
        st = Streams(e, run.scratch)
        drones = []
        for d in range((count + 3) // 4):
            slot = e.add("drone", f"d{d}")
            store.register_slot(slot)
            drones.append(slot)
            for k, v in {"reverb_mix": 0.0, "s1_type": 0}.items():
                store.set(f"d{d}.{k}", v)
        for k in range(count):
            slot = drones[k // 4]
            sid = e.stream_add(files[k], seconds * SR, 2 * SR)
            st.open_streams[sid] = {}
            buf = (C.c_float * 6)(7300.0, float(k % 4), 57.0, float(SR), -7301.0, float(sid))
            e.load_sample(slot.index, buf, 6, float(SR))
            store.set(f"d{k // 4}.s{k % 4 + 1}_type", 7 + k % 4)
            store.set(f"d{k // 4}.s{k % 4 + 1}_level", 0.3)
        st._start()
        e.note_on(57, 0.8)
        buf = (C.c_float * 512)()
        play = run.secs(10.0, 1.0)
        t_end = time.perf_counter() + play
        nxt = time.perf_counter()
        while time.perf_counter() < t_end:  # in real time, as the sound card would ask
            e.render_f32(buf, 256)
            nxt += 256 / SR
            delay = nxt - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
        st.stop()
        stats = e.stream_stats()
        rows.append({"streams": count, **stats, "seconds": play})
        e.close()
    for p in files:
        p.unlink()
    worst = max(r["misses"] for r in rows)
    mem = meminfo().get("MemAvailable")
    pool = 32 if not mem else max(16, min(128, mem // 16))
    run.suggest.setdefault("streams", {})["pool_mb"] = int(pool)
    if worst == 0:
        return Result("Streams", PASS, f"1, 4 and 8 long sounds at once from the card, never late; pool {pool} MB suits "
                      "this much memory", {"runs": rows, "pool_mb": pool})
    late = next(r["streams"] for r in rows if r["misses"])
    return Result("Streams", MARGINAL if late > 1 else FAIL, f"late reads from {late} streams at once "
                  f"({worst} in the worst run)", {"runs": rows, "pool_mb": pool})


# ---- held load: heat and clocks ---------------------------------------------------------------
def check_sustained(run: Run) -> Result:
    e = _busy_engine(256)
    e.load_plugin("pk_prismo_instruments")
    e.add("drone")
    for n in (45, 52, 57):
        e.note_on(n, 0.8)
    secs = run.secs(60.0, 1.0)
    samples, buf = [], (C.c_float * 512)()
    bat0 = battery()
    t_end = time.perf_counter() + secs
    while time.perf_counter() < t_end:
        t0 = time.perf_counter()
        for _ in range(int(0.25 * SR) // 256):
            e.render_f32(buf, 256)
        cost = (time.perf_counter() - t0) / 0.25
        f = cpu_freqs()
        samples.append({"t": round(secs - (t_end - time.perf_counter()), 1), "cost": round(100 * cost, 1),
                        "mhz": f[0]["now_mhz"] if f else None, "temp": max(temps().values(), default=None)})
        time.sleep(max(0.0, 0.25 - cost * 0.25))  # leave the rest of the second, as a real set would
        run.say(f"Held load: {samples[-1]['t']:.0f} s")
    e.close()
    bat1 = battery()
    first = sum(s["cost"] for s in samples[:4]) / max(1, len(samples[:4]))
    last = sum(s["cost"] for s in samples[-4:]) / max(1, len(samples[-4:]))
    slower = last / first if first else 1.0
    mhz = [s["mhz"] for s in samples if s["mhz"]]
    drop = (min(mhz) / max(mhz)) if mhz else 1.0
    data = {"samples": samples, "slowdown": round(slower, 2), "clock_floor": round(drop, 2),
            "battery_before": bat0, "battery_after": bat1}
    status = PASS if slower < 1.15 and drop > 0.85 else MARGINAL if slower < 1.4 else FAIL
    note = "" if not (bat0 and bat1 and bat0.get("percent") is not None) else \
        f"; battery {bat0['percent']:.0f}% to {bat1['percent']:.0f}%"
    return Result("Held load", status, f"{secs:.0f} s at about {first:.0f}% of a core: "
                  f"{'no slowdown' if slower < 1.05 else f'{100 * (slower - 1):.0f}% slower by the end'}"
                  f"{'' if drop > 0.95 else f', clocks down to {100 * drop:.0f}%'}{note}", data)


def check_memory(run: Run) -> Result:
    """A full set loaded: what's left over."""
    from pocketry.audio.host.native import Engine
    before = rss_mb()
    e = Engine(SR, 1024)
    for lib in ("pk_prismo_instruments", "pk_prism", "pk_grain", "pk_fx"):
        e.load_plugin(lib)
    for i, m in enumerate(("drone", "drone", "prism", "prism", "fm", "grain", "delay", "reverb")):
        e.add(m, f"{m}{i}")
    e.stream_pool(512)
    after = rss_mb()
    mem = meminfo()
    e.close()
    if before is None:
        return Result("Memory", SKIP, "can't read this process's memory here")
    used = after - before
    free = mem.get("MemAvailable")
    status = PASS if free is None or free > 300 else MARGINAL if free > 150 else FAIL
    return Result("Memory", status, f"a big set (two drones, two prisms, FM, grains, effects) takes {used:.0f} MB; "
                  f"{free if free is not None else '?'} MB left", {"set_mb": round(used, 1), "free_mb": free,
                                                                   "total_mb": mem.get("MemTotal")})


def check_prism(run: Run) -> Result:
    """Prism at full size (three oscillators at sixteen-fold unison, warps, a ladder and four effects,
    eight notes): how many worker threads play it best here, and what unison keeps it under 60% of
    the audio thread's time; past that at 48 kHz, whether 32 kHz brings it back (then the device
profile's "audio" "sample_rate" says so, and the whole app runs at it). Writes the "prism" part."""
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore
    full = dict(a_unison=16, b_level=0.5, b_unison=16, c_level=0.5, c_unison=16, a_warp_mode=10, a_warp=0.5,
                b_warp2_mode=13, b_warp2=0.5, f2_type=14, fx1_type=1, fx2_type=2, fx3_type=3, fx4_type=7)

    def cost(threads: int, unison: int, rate: int = SR) -> float:
        e = Engine(rate, 256)
        try:
            e.load_plugin("pk_prism")
            p = ParamStore(e)
            slot = e.add("prism", "m")
            p.register_slot(slot)
            for k, v in full.items():
                p.set(f"m.{k}", v)
            buf = (C.c_float * 4)(7195.0, float(unison), 4.0, float(threads))
            e.load_sample(slot.index, buf, 4, float(SR))
            for n in (48, 52, 55, 60, 64, 67, 71, 72):
                e.note_on(n, 0.8)
            return _cost(e, run.secs(1.0, 0.1))
        finally:
            e.close()
    if "pk_prism" not in _plugins():
        return Result("Prism", SKIP, "not built for this machine")
    cores = os.cpu_count() or 1
    rows = {}
    for t in range(0, min(3, cores - 1) + 1):
        run.say(f"Prism on {t + 1} core{'s' if t else ''}")
        rows[t] = round(100 * cost(t, 16), 1)
    threads = min(rows, key=rows.get)
    unison, at = 16, rows[threads]
    rate = SR
    if at > 60:  # a third fewer samples to work out at 32 kHz, and a handheld's speaker can't tell
        run.say("Prism at 32 kHz")
        at32 = round(100 * cost(threads, 16, 32000), 1)
        if at32 < at:
            rate, at = 32000, at32
            run.suggest.setdefault("audio", {})["sample_rate"] = 32000
    while at > 60 and unison > 2:
        unison = {16: 12, 12: 8, 8: 6, 6: 4, 4: 2}[unison]
        run.say(f"Prism at {unison}-fold unison")
        at = round(100 * cost(threads, unison, rate), 1)
    run.suggest["prism"] = {"threads": threads, "max_unison": unison, "max_ir_seconds": 4.0 if at < 30 else 2.0}
    status = PASS if unison == 16 else MARGINAL
    return Result("Prism", status, f"full size, eight notes: {rows[threads]:.0f}% on {threads + 1} core"
                  f"{'s' if threads else ''}" + (" at 32 kHz" if rate != SR else "")
                  + ("" if unison == 16 else f"; unison held to {unison} ({at:.0f}%)"),
                  {"by_threads": rows, "threads": threads, "max_unison": unison, "at": at, "sample_rate": rate})


AUTOMATIC = [check_system, check_storage, check_audio_out, check_audio_in, check_midi, check_memory,
             check_engines, check_chimera, check_heavy, check_prism, check_streams, check_sustained]


def run_all(run: Run, checks=None) -> list:
    for fn in checks or AUTOMATIC:
        name = fn.__name__.replace("check_", "").replace("_", " ")
        run.say(name.capitalize())
        t0 = time.perf_counter()
        try:
            r = fn(run)
        except Exception as exc:  # noqa: BLE001 -- one broken check mustn't lose the rest
            r = Result(name.capitalize(), ERROR, f"{type(exc).__name__}: {exc}", {"trace": traceback.format_exc()})
        r.seconds = round(time.perf_counter() - t0, 1)
        run.results.append(r)
    shutil.rmtree(run.scratch, ignore_errors=True)
    return run.results


# ---- the report -----------------------------------------------------------------------------
MARK = {PASS: "ok  ", MARGINAL: "meh ", FAIL: "FAIL", SKIP: "skip", ERROR: "ERR ", INFO: "    "}


def report_text(run: Run, extra: list | None = None) -> str:
    lines = [f"Pocketry Check -- {time.strftime('%Y-%m-%d %H:%M')}", ""]
    for r in run.results + (extra or []):
        lines.append(f"[{MARK.get(r.status, '?')}] {r.name}: {r.summary}")
    if run.suggest:
        lines += ["", "Suggested settings (written to the device profile):", json.dumps(run.suggest, indent=2)]
    lines += ["", "Details are in the .json beside this file."]
    return "\n".join(lines)


def report_json(run: Run, extra: list | None = None) -> dict:
    return {"made": time.strftime("%Y-%m-%d %H:%M:%S"), "suggest": run.suggest,
            "results": [r.__dict__ for r in run.results + (extra or [])]}


def write_report(run: Run, folder, extra: list | None = None) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / f"check-{time.strftime('%Y%m%d-%H%M%S')}"
    stem.with_suffix(".json").write_text(json.dumps(report_json(run, extra), indent=1, default=str))
    stem.with_suffix(".txt").write_text(report_text(run, extra))
    return stem.with_suffix(".txt")


def write_profile(run: Run) -> Path | None:
    from pocketry.audio.host import profile
    if not run.suggest:
        return None
    prof = profile.load()
    for k, v in run.suggest.items():
        if isinstance(v, dict):
            prof.setdefault(k, {}).update(v)
        else:
            prof[k] = v
    prof["made"] = time.strftime("%Y-%m-%d %H:%M")
    return profile.save(prof)
