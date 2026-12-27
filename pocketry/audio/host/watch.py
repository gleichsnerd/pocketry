"""A record of how hard the machine's working while an app plays, for finding out why sound breaks up.

    Watch(app, audio)            # user/perf.csv: a line a second while anything sounds

A line has: the time; CPU (the share of real time spent making sound, mean and worst); blocks that were
late, calls that came late, and blocks dropped, each in that second; whether spreading channels over cores
paid (under 1: yes; -1: it had been given up); the clocks (MHz) and temperature; the picture's frames, and
the longest wait between two of them (ms); what the app says it was doing; and
the slots that cost most. It's kept to the last few thousand lines. Costs a file write a second.
"""
from __future__ import annotations

import time
from pathlib import Path

HEAD = "time,cpu,worst,late,gaps,dropped,sharing,mhz,temp,fps,hitch,what,dearest\n"
MOST = 400_000                     # bytes, then the older half goes


def _read(path, scale: float = 1.0) -> float:
    try:
        return float(Path(path).read_text()) / scale
    except (OSError, ValueError):
        return 0.0


class Watch:
    def __init__(self, app, audio, what=lambda: ""):
        self.app, self.audio, self.what = app, audio, what
        self.hitch, self.seen = 0.0, time.monotonic()
        self.late = 0                          # blocks that broke up in the last second, for the screen
        self.path = app.user_dir / "perf.csv"
        self.at, self.frames, self.was = time.monotonic(), 0, self._counts()
        self.clocks = sorted(Path("/sys/devices/system/cpu/cpufreq").glob("policy*/scaling_cur_freq"))
        self.heat = next((p.parent / "temp" for p in sorted(Path("/sys/class/thermal").glob("thermal_zone*/type"))
                          if "cpu" in _text(p)), None)
        try:
            if self.path.exists() and self.path.stat().st_size > MOST:
                kept = self.path.read_text().splitlines(keepends=True)
                self.path.write_text(HEAD + "".join(kept[len(kept) // 2:]))
            elif not self.path.exists():
                self.path.write_text(HEAD)
            governor = _text(self.clocks[0].parent / "scaling_governor") if self.clocks else "?"
            backend = audio.backend
            self._write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} {app.name}: {backend.name}, block {getattr(backend, 'period', backend.block)}, "
                        f"{audio.sample_rate} Hz, clocks {governor}\n")
        except OSError:
            self.path = None
        app.on_frame(self.frame)

    def _counts(self) -> tuple:
        trouble = getattr(self.audio.backend, "trouble", lambda: (0, 0))()
        return (*trouble, self.audio.engine.dropped)

    def _write(self, line: str) -> None:
        with open(self.path, "a") as f:
            f.write(line)

    def frame(self) -> None:
        self.frames += 1
        now = time.monotonic()
        self.hitch, self.seen = max(self.hitch, now - self.seen), now
        if now - self.at < 1.0:
            return
        fps, self.frames, self.at = self.frames / (now - self.at), 0, now
        hitch, self.hitch = self.hitch * 1000, 0.0
        e, counts = self.audio.engine, self._counts()
        new, self.was = [a - b for a, b in zip(counts, self.was)], counts
        self.late = max(new)
        load = e.load()
        if self.path is None or (load < .02 and not any(new)):
            return
        dear = sorted(((e.load(s.index), s.key) for s in e.slots), reverse=True)[:5]
        mhz = "/".join(f"{_read(c, 1000):.0f}" for c in self.clocks) or "0"
        try:
            self._write(f"{time.strftime('%H:%M:%S')},{load:.3f},{e.load_peak():.3f},{new[0]},{new[1]},{new[2]},{e.sharing():.2f},{mhz},"
                        f"{_read(self.heat, 1000) if self.heat else 0:.0f},{fps:.0f},{hitch:.0f},{self.what()},{' '.join(f'{k}={x:.3f}' for x, k in dear)}\n")
        except OSError:
            self.path = None                   # a full card: nothing's worth stopping the music for


def _text(p) -> str:
    try:
        return Path(p).read_text().strip()
    except OSError:
        return ""
