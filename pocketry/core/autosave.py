"""Autosave and recovery: a handheld's battery runs out, an app gets killed;
the work since the last save should not go with it.

    app.autosave.every = 45        # seconds between autosaves (0: off)
    app.autosave.save()            # now, if anything changed

Every `every` seconds, if anything was changed (anything undoable), the
project is written to user/autosave/<project>.json. Saving the project for
real clears it. When the app starts and reopens its last project, an
autosave newer than that project file is loaded over it, and a toast says
so. A project that was never saved comes back too, if it was the one open
(the setting "open_unsaved" remembers its name), and what's unsaved when the
app closes is autosaved first. "Recover autosave" in the main menu loads it by hand, and the autosave
is kept until the next real save, so nothing is lost by recovering.

The regular one is written on a thread of its own: only taking the project down holds up the picture,
not the card.

Battery: `battery()` reads Linux's power-supply class (handhelds), returning
(percent, charging) or None on a machine without one; `BatteryStatus` shows
it in the header.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from .files import write_json_atomic

log = logging.getLogger("pocketry")
POWER = Path("/sys/class/power_supply")


class Autosave:
    def __init__(self, app, every: float = 45.0):
        self.app = app
        self.every = float(every)
        self.dir = app.user_dir / "autosave"
        self.dirty = False
        self.last = time.monotonic()
        self.saved_at = None      # wall time of the last autosave written
        self._writing = None      # the thread writing one now
        self.recovered = False    # the project open now came from an autosave
        app.history.on_change(self._changed)

    def _changed(self) -> None:
        self.dirty = True

    def path(self, name: str | None = None) -> Path:
        return self.dir / f"{name or self.app.project_name}.json"

    def tick(self, now: float | None = None) -> bool:
        """Called every frame by the app: autosave when due. True if it wrote."""
        now = time.monotonic() if now is None else now
        if self.every <= 0 or not self.dirty or now - self.last < self.every:
            return False
        return self.save(now, beside=True)

    def settle(self) -> None:
        """Wait for one that's being written."""
        t, self._writing = self._writing, None
        if t is not None:
            t.join()

    def save(self, now: float | None = None, beside: bool = False) -> bool:
        """Autosave now if anything changed. `beside`: written on a thread; otherwise it's written on return."""
        self.settle()
        if not self.app._project_parts or not self.dirty:
            return False
        path, doc = self.path(), self.app._doc()

        def write() -> bool:
            try:
                write_json_atomic(path, doc, None)
                return True
            except OSError as exc:
                log.warning("autosave: %s", exc)
                self.dirty = True
                return False
        if beside:
            self._writing = threading.Thread(target=write, name="pk-autosave", daemon=True)
            self._writing.start()
        elif not write():
            return False
        self.app.settings["open_unsaved"] = self.app.project_name
        self.dirty = False
        self.last = time.monotonic() if now is None else now
        self.saved_at = time.time()
        return True

    def clear(self, name: str | None = None) -> None:
        """A real save happened: the autosave is behind it now."""
        self.settle()
        self.dirty = False
        if self.app.settings.get("open_unsaved"):
            self.app.settings["open_unsaved"] = None
        try:
            self.path(name).unlink()
        except OSError:
            pass

    def newer_than(self, project: Path) -> Path | None:
        """The autosave of `project`, if there is one written after it."""
        auto = self.path(project.stem)
        try:
            if auto.is_file() and (not project.is_file() or auto.stat().st_mtime > project.stat().st_mtime):
                return auto
        except OSError:
            pass
        return None

    def recover(self, auto: Path | None = None) -> bool:
        """Load the autosave of the project open now (or `auto`), keeping the
        project's name. False when there is none."""
        self.settle()
        auto = auto or self.path()
        if not auto.is_file():
            return False
        name = self.app.project_name
        with open(auto, "r", encoding="utf-8") as f:
            doc = json.load(f)
        with self.app.history.paused():
            for key, (_dump, load) in self.app._project_parts.items():
                if key in doc:
                    load(doc[key])
        self.app.history.clear()
        self.app.project_name = name
        self.recovered = True
        self.dirty = True          # unsaved until saved for real
        return True


def battery(root: Path = POWER):
    """(percent 0-100, charging) of the first battery found, or None."""
    try:
        supplies = sorted(root.iterdir())
    except OSError:
        return None
    for d in supplies:
        try:
            if (d / "type").read_text().strip().lower() != "battery":
                continue
            pct = int((d / "capacity").read_text().strip())
            status = (d / "status").read_text().strip().lower() if (d / "status").exists() else ""
            return max(0, min(100, pct)), status in ("charging", "full")
        except (OSError, ValueError):
            continue
    return None
