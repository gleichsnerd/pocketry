"""The mixer: channels with strips, two send buses, and output routing.

    mixer = audio.mixer
    bass = mixer.channel(0, "bass")            # a strip for channel 0, keyed "bass"
    audio.add("fm", channel=0)                 # modules go on a channel ...
    audio.add("delay", channel="a")            # ... a send bus ...
    audio.add("limiter", channel="master")     # ... or the master chain
    mixer.bus("a", "echo")                     # the delay bus's return strip
    audio.params.set("bass.send_a", 0.3)
    audio.params.set("bass.output", 1)         # out 3-4 of a multichannel interface

Strips are ordinary parameters ("bass.level", "bass.pan", "bass.mute",
"bass.solo", "bass.send_a", "bass.send_b", "bass.output"), so they are
saved in projects, undoable, MIDI-learnable, can be moved by LFOs and
locked by sequencer steps. Level is in dB (-70 is silence).

A channel with no strip plays straight into the main mix, which is how an
app that never touches the mixer behaves.
"""
from __future__ import annotations

import math

from .native import BUSES, CHANNELS

UNITY = 0.75  # where 0 dB sits on a fader's travel


def fader_db(position: float) -> float:
    """A fader position (0..1) as dB: 0 dB at three quarters, +5 at the top,
    -70 (silence) at the bottom. The same law on screen and on hardware."""
    if position <= 0.0:
        return -70.0
    return max(-70.0, min(6.0, 40.0 * math.log10(position / UNITY)))


def fader_position(db: float) -> float:
    if db <= -69.9:
        return 0.0
    return min(1.0, UNITY * 10 ** (db / 40.0))


class Strip:
    """One channel's or bus's strip."""

    def __init__(self, audio, key: str, place, name: str):
        self.audio, self.key, self.place, self.name = audio, key, place, name

    def pid(self, param: str) -> str:
        return f"{self.key}.{param}"

    def __getitem__(self, param: str):
        return self.audio.params[self.pid(param)]

    def set(self, param: str, value) -> None:
        self.audio.params.set(self.pid(param), value)

    @property
    def is_bus(self) -> bool:
        return isinstance(self.place, str)

    @property
    def fader(self) -> float:
        return fader_position(self["level"].value)

    def set_fader(self, position: float) -> None:
        self.set("level", fader_db(position))

    def duck(self, channel: int | None, db: float = 12.0, release: float = 150.0) -> None:
        """Sidechain ducking: channel `channel`'s sound (0-7, after its
        modules) pulls this strip down by up to `db`, recovering over
        `release` ms; None turns it off. A kick on channel 0 making room for
        the bass: mixer.channel(1).duck(0, 9). One undo step."""
        with self.audio.app.history.group(f"duck {self.name}"):
            if channel is None:
                self.set("duck_from", 0)
                return
            if not 0 <= int(channel) < CHANNELS or channel == self.place:
                raise ValueError("duck from another channel, 0-7")
            self.set("duck_from", int(channel) + 1)
            self.set("duck", float(db))
            self.set("duck_release", float(release))

    def meter(self) -> tuple[float, float]:
        """Meter level after the fader (left, right): peaks that fall back
        about 20 dB a second. Reading it changes nothing."""
        slot = self.audio.engine.slot(self.key).index
        return self.audio.engine.readout(slot, 0), self.audio.engine.readout(slot, 1)


class Mixer:
    def __init__(self, audio):
        self.audio = audio
        self.strips: list[Strip] = []   # in the order created: what a control surface walks through

    def channel(self, number: int, name: str | None = None) -> Strip:
        """The strip of channel `number` (0-7), made the first time."""
        if not 0 <= number < CHANNELS:
            raise ValueError(f"channels are 0-{CHANNELS - 1}")
        return self._strip(number, name or f"ch{number + 1}")

    def bus(self, which: str, name: str | None = None) -> Strip:
        """The return strip of send bus "a" or "b", made the first time."""
        if which not in ("a", "b"):
            raise ValueError("the buses are 'a' and 'b'")
        return self._strip(which, name or f"fx{which}")

    def _strip(self, place, name: str) -> Strip:
        for s in self.strips:
            if s.place == place:
                return s
        slot = self.audio.engine.add_strip(place, name)
        self.audio.params.register_slot(slot)
        strip = Strip(self.audio, name, place, name)
        self.strips.append(strip)
        return strip

    def strip(self, key: str) -> Strip:
        for s in self.strips:
            if s.key == key:
                return s
        raise KeyError(key)

    @property
    def outputs(self) -> int:
        """Outputs the engine renders (2 = stereo only)."""
        return getattr(self.audio.backend, "channels", 2)

    @property
    def output_names(self) -> list[str]:
        spec = self.audio.engine.strip_spec
        names = next(p.choices for p in spec.params if p.id == "output")
        return list(names[: max(1, self.outputs // 2)])

    def soloed(self) -> list[str]:
        return [s.key for s in self.strips if not s.is_bus and s["solo"].value > 0.5]


__all__ = ["Mixer", "Strip", "fader_db", "fader_position", "UNITY", "CHANNELS", "BUSES"]
