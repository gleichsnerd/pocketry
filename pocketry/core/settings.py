"""Settings that last between launches: `app.settings`.

    app.settings.define("swing_display", "percent")   # a default for your own key
    app.settings["volume"] = 0.8                      # saved a moment later
    value, set_value = use_setting("swing_display")   # in a component

Values must be JSON-able. Saving is debounced (a burst of changes, such as
a knob being turned, is one write) and atomic (a power cut leaves either
the old file or the new one). A damaged file is set aside and the defaults
are used, so a bad write never stops an app from starting.

Keys the framework itself uses:
    theme         path of the theme file last chosen
    last_project  the project last saved or loaded, reopened at start
    volume        output volume, 0..1 (the audio service)
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from .files import write_json_atomic

log = logging.getLogger("pocketry")


class Settings:
    def __init__(self, path, delay: float = 1.0):
        self.path = Path(path)
        self.delay = delay
        self._defaults: dict = {}
        self._values: dict = {}
        self._listeners = []
        self._dirty_since = None
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
            self._values = data
        except (OSError, ValueError) as exc:
            bad = self.path.with_suffix(".bad.json")
            log.warning("settings unreadable (%s); set aside as %s", exc, bad.name)
            try:
                self.path.replace(bad)
            except OSError:
                pass

    # -- reading and writing ---------------------------------------------------
    def define(self, key: str, default) -> None:
        """Give a key its default. Stored values win over defaults."""
        self._defaults[key] = default

    def get(self, key: str, default=None):
        if key in self._values:
            return self._values[key]
        return self._defaults.get(key, default)

    def __getitem__(self, key: str):
        return self.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._values or key in self._defaults

    def set(self, key: str, value) -> None:
        json.dumps(value)  # refuse what cannot be saved, now rather than at save time
        if self._values.get(key, object()) == value:
            return
        self._values[key] = value
        if self._dirty_since is None:
            self._dirty_since = time.monotonic()
        for fn in self._listeners:
            fn(key, value)

    def __setitem__(self, key: str, value) -> None:
        self.set(key, value)

    def forget(self, key: str) -> None:
        """Go back to the default."""
        if key in self._values:
            del self._values[key]
            self._dirty_since = self._dirty_since or time.monotonic()
            for fn in self._listeners:
                fn(key, self.get(key))

    def on_change(self, fn) -> None:
        """`fn(key, value)` after every change."""
        self._listeners.append(fn)

    # -- saving ----------------------------------------------------------------
    @property
    def dirty(self) -> bool:
        return self._dirty_since is not None

    def save(self) -> None:
        if self._dirty_since is None:
            return
        try:
            write_json_atomic(self.path, self._values)
            self._dirty_since = None
        except OSError as exc:
            log.warning("settings not saved: %s", exc)
            self._dirty_since = time.monotonic()   # try again in a while, not every frame

    def tick(self, now: float | None = None) -> None:
        """Save if a change has settled for `delay` seconds. The app calls
        this every frame."""
        if self._dirty_since is not None and (now or time.monotonic()) - self._dirty_since >= self.delay:
            self.save()


def use_setting(key: str, default=None):
    """(value, set_value) for a setting; the component re-renders when it
    changes."""
    from .ui.runtime import use_app, use_watch  # the runtime imports little; keep this module light

    app = use_app()
    value = use_watch(lambda: app.settings.get(key, default))
    return value, lambda v: app.settings.set(key, v)
