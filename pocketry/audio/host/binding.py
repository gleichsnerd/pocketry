"""What looks after a module that holds more than its controls.

Audio knows a module by its parameters. One that also plays recordings, or
tables, or shapes someone drew, needs them sent to it, kept in projects and
put in its presets. A Binding does that for the modules it names, and
`audio.bind(binding)` plugs it in:

    class Bells(Binding):
        modules = ("bells",)
        project_part = "bells"
        presets = Path(__file__).parent / "presets"    # presets/bells/*.json

        def capture(self, slot_key, relative=str): ...
        def restore(self, slot_key, doc, resolve=Path): ...

    audio = Audio(app)
    audio.bind(Bells(audio))
    audio.load_plugin("my_bells")
    audio.add("bells")

Override what the modules need; the rest does nothing. pocketry.prismo is
the one that ships.
"""
from __future__ import annotations

from pathlib import Path


class Binding:
    modules: tuple = ()                 # the module ids it looks after
    libraries: dict = {}                # others it can supply: module id -> the library it's in (Audio.need)
    project_part: str | None = None     # its name in project files; None: it keeps nothing there
    whole_presets: tuple = ()           # modules whose presets leave out what's at its default
    presets: Path | None = None         # a folder of factory presets, with a folder for each module

    def __init__(self, audio):
        self.audio = audio
        self.held: dict = {}            # slot key -> whatever that slot has been given

    def added(self, slot) -> None:
        """A slot of one of its modules was just made."""

    def capture(self, slot_key: str, relative=str) -> dict:
        """What the slot holds besides its controls, as plain JSON for a preset
        or a project; `relative` turns a file's path into what's stored."""
        return {}

    def restore(self, slot_key: str, doc: dict, resolve=Path) -> list:
        """Put back what `capture` gave (`doc` may hold other things too);
        `resolve` turns a stored path back. Returns what couldn't be, in words."""
        return []

    def send_wavetable(self, slot, osc: str, buf, count: int, rate: float) -> None:
        """Give oscillator `osc` a table packed by host/wavetables.py."""
        self.audio.engine.load_sample(slot.index, buf, count, rate)

    def clear_wavetable(self, slot, osc: str) -> None:
        """Put back the table oscillator `osc` came with."""

    def uses_for(self, path) -> list:
        """What its modules could do with a sound file, for a menu (PackBrowser's):
        pairs of a label and a function that does it and says what it did."""
        return []

    def held_samples(self) -> list:
        """The Samples its slots play, to be let go when Audio closes."""
        return []

    # -- in projects ----------------------------------------------------------------
    def dump(self) -> dict:
        kept = {key: self.capture(key, self.audio.app.relative) for key in self.held}
        return {key: doc for key, doc in kept.items() if doc}

    def load(self, stored) -> None:
        for key, doc in (stored or {}).items():
            if self.audio.engine.has_slot(key) and self.audio.engine.slot(key).module.id in self.modules:
                for problem in self.restore(key, doc, self.audio.app.resolve):
                    self.audio.app.toast(f"{self.audio.engine.slot(key).module.name} {key}: {problem}")
