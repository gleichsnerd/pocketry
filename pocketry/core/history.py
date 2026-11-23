"""Undo and redo: `app.history`.

Anything that changes the user's work records how to take it back:

    app.history.record("CUTOFF", undo=lambda: set(old), redo=lambda: set(new),
                       merge=("param", "filter.cutoff"))

`merge` joins a quick run of changes to the same thing into one step, so
turning a knob for two seconds is one undo, not two hundred. `group()`
makes several changes one step:

    with app.history.group("Clear track"):
        ...

While an undo or redo runs, nothing new is recorded, so the setters it
calls can record freely the rest of the time. Parameters, sequencer steps
and file deletions record themselves; apps add their own the same way.
"""
from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field


@dataclass
class Entry:
    label: str
    undo: list = field(default_factory=list)   # called in reverse order
    redo: list = field(default_factory=list)   # called in order
    merge: object = None
    at: float = 0.0


class History:
    def __init__(self, depth: int = 200, merge_window: float = 1.5):
        self.depth = depth
        self.merge_window = merge_window
        self._done: list[Entry] = []
        self._undone: list[Entry] = []
        self._group: Entry | None = None
        self._group_depth = 0
        self._paused = 0
        self._listeners = []

    # -- recording ---------------------------------------------------------------
    @property
    def replaying(self) -> bool:
        """True while an undo or redo runs, or while paused."""
        return self._paused > 0

    def record(self, label: str, undo, redo, merge=None) -> None:
        if self._paused:
            return
        now = time.monotonic()
        if self._group is not None:
            self._group.undo.append(undo)
            self._group.redo.append(redo)
            return
        top = self._done[-1] if self._done else None
        if (merge is not None and top is not None and top.merge == merge and not self._undone
                and now - top.at <= self.merge_window):
            top.redo = [redo]  # the first undo stays: it goes back to before the run began
            top.at = now
        else:
            self._done.append(Entry(label, [undo], [redo], merge, now))
            del self._done[:-self.depth]
        self._undone.clear()
        self._changed()

    @contextlib.contextmanager
    def group(self, label: str):
        """Everything recorded inside is one step."""
        outer = self._group is None
        if outer:
            self._group = Entry(label, at=time.monotonic())
        self._group_depth += 1
        try:
            yield
        finally:
            self._group_depth -= 1
            if outer:
                entry, self._group = self._group, None
                if entry.undo and not self._paused:
                    self._done.append(entry)
                    del self._done[:-self.depth]
                    self._undone.clear()
                    self._changed()

    @contextlib.contextmanager
    def paused(self):
        """Record nothing inside: loading a project, applying a preset."""
        self._paused += 1
        try:
            yield
        finally:
            self._paused -= 1

    def seal(self) -> None:
        """Stop the last step from absorbing the next change."""
        if self._done:
            self._done[-1].merge = None

    def clear(self) -> None:
        self._done.clear()
        self._undone.clear()
        self._changed()

    # -- undoing -------------------------------------------------------------------
    @property
    def can_undo(self) -> bool:
        return bool(self._done)

    @property
    def can_redo(self) -> bool:
        return bool(self._undone)

    @property
    def undo_label(self) -> str:
        return self._done[-1].label if self._done else ""

    @property
    def redo_label(self) -> str:
        return self._undone[-1].label if self._undone else ""

    def undo(self) -> str | None:
        """Take back the last step; returns its label, or None if there was none."""
        if not self._done:
            return None
        entry = self._done.pop()
        with self.paused():
            for fn in reversed(entry.undo):
                fn()
        entry.merge = None
        self._undone.append(entry)
        self._changed()
        return entry.label

    def redo(self) -> str | None:
        if not self._undone:
            return None
        entry = self._undone.pop()
        with self.paused():
            for fn in entry.redo:
                fn()
        self._done.append(entry)
        self._changed()
        return entry.label

    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    def _changed(self) -> None:
        for fn in self._listeners:
            fn()
