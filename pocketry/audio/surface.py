"""MIDI control surfaces for the mixer: faders, knobs and buttons on a
controller move strips, and the strips' values are sent back so motor
faders, LED rings and button lights follow.

    surface = audio.add_surface("mackie")      # or "generic", or a layout dict
    surface.bank(1)                            # the next eight strips

Strips are taken in the order the mixer made them (channels, then buses),
eight at a time (a layout's `strips`). Messages the surface uses are
claimed before anything else sees them, so its buttons never play notes.

Two layouts come built in. Neither has been tried against hardware yet;
both are written from the published conventions.

  "generic"  8 faders on CC 0-7, 8 knobs (pan) on CC 16-23, buttons on
             CC 32-39 (solo), 48-55 (mute), 64-71 (select), banks on CC 58
             and 59, all on MIDI channel 1: the factory layout of common
             8-fader USB controllers such as the KORG nanoKONTROL2. Faders
             that do not move by themselves use soft takeover: a control
             only takes effect once it passes the strip's current value, so
             nothing jumps when you switch bank or change a value on screen.
  "mackie"   Mackie Control: faders as pitch bend on channels 1-8 (master
             on 9), V-Pots as relative CC 16-23 with LED rings on CC 48-55,
             buttons as notes (rec 0-7, solo 8-15, mute 16-23, select
             24-31), bank 46/47, channel 48/49. Motor faders and lights are
             driven by feedback, so values jump straight to the control.

A layout dict has the same shape as LAYOUTS below; any control can be
left out.
"""
from __future__ import annotations

from .midi import MidiMessage
from .mixer import fader_db

LAYOUTS = {
    "generic": {
        "strips": 8, "channel": 0, "takeover": "pickup",
        "fader": {"type": "cc", "first": 0},
        "pan": {"type": "cc", "first": 16},
        "solo": {"type": "cc", "first": 32},
        "mute": {"type": "cc", "first": 48},
        "select": {"type": "cc", "first": 64},
        "bank_left": {"type": "cc", "number": 58},
        "bank_right": {"type": "cc", "number": 59},
    },
    "mackie": {
        "strips": 8, "channel": 0, "takeover": "jump",
        "fader": {"type": "bend"},                       # channel = strip
        "master": {"type": "bend", "channel": 8},
        "pan": {"type": "cc", "first": 16, "relative": True, "ring": 48},
        "rec": {"type": "note", "first": 0},
        "solo": {"type": "note", "first": 8},
        "mute": {"type": "note", "first": 16},
        "select": {"type": "note", "first": 24},
        "bank_left": {"type": "note", "number": 46},
        "bank_right": {"type": "note", "number": 47},
        "channel_left": {"type": "note", "number": 48},
        "channel_right": {"type": "note", "number": 49},
    },
}

PICKUP = 0.03  # how close a control must come to the value to take hold of it


class ControlSurface:
    def __init__(self, audio, layout="generic", port: str | None = None):
        self.audio = audio
        self.mixer = audio.mixer
        self.hub = audio.midi
        self.layout = LAYOUTS[layout] if isinstance(layout, str) else layout
        self.name = layout if isinstance(layout, str) else "custom"
        self.port = port               # only listen to ports whose name contains this
        self.offset = 0                # first strip shown
        self.selected = None           # key of the strip last selected on the surface
        self._held = {}                # (kind, index) -> True when a pickup control has hold of its value
        self._own = None               # param id being set by this surface right now
        self._closed = False
        self.hub.claimers.append(self._claim)
        audio.params.on_change(self._changed)
        self.refresh()

    # -- which strip is where ------------------------------------------------------
    @property
    def width(self) -> int:
        return int(self.layout.get("strips", 8))

    def visible(self) -> list:
        return self.mixer.strips[self.offset:self.offset + self.width]

    def bank(self, direction: int, step: int | None = None) -> None:
        """Move by a whole bank (or by `step` strips)."""
        step = self.width if step is None else step
        most = max(0, len(self.mixer.strips) - 1)
        self.offset = min(most, max(0, self.offset + direction * step))
        self._held.clear()
        self.refresh()

    # -- incoming ---------------------------------------------------------------------
    def _match(self, msg, control: dict, index_ok=True):
        """The strip index a message is for under this control, or None."""
        kind = control.get("type")
        channel = control.get("channel", self.layout.get("channel", 0))
        if kind == "bend":
            if msg.kind != "bend":
                return None
            if "channel" in control:
                return 0 if msg.channel == control["channel"] else None
            return msg.channel if msg.channel < self.width else None
        if msg.channel != channel:
            return None
        if kind == "cc" and msg.kind == "cc" or kind == "note" and msg.kind in ("note_on", "note_off"):
            if "number" in control:
                return 0 if msg.a == control["number"] else None
            i = msg.a - control["first"]
            return i if 0 <= i < self.width else None
        return None

    def _claim(self, msg) -> bool:
        if self._closed or (self.port and self.port not in (msg.port or "")):
            return False
        lay = self.layout
        for name in ("bank_left", "bank_right", "channel_left", "channel_right"):
            if name in lay and self._match(msg, lay[name]) is not None:
                if self._pressed(msg):
                    self.bank(-1 if name.endswith("left") else 1, None if name.startswith("bank") else 1)
                return True
        if "master" in lay and self._match(msg, lay["master"]) is not None:
            self.audio.set_volume(self._value(msg))
            return True
        for name in ("fader", "pan", "mute", "solo", "select", "rec"):
            control = lay.get(name)
            if not control:
                continue
            i = self._match(msg, control)
            if i is None:
                continue
            strips = self.visible()
            if i < len(strips):
                self._apply(name, i, strips[i], msg, control)
            return True  # claimed even with no strip there: it is the surface's control
        return False

    @staticmethod
    def _pressed(msg) -> bool:
        return (msg.kind == "note_on" and msg.b > 0) or (msg.kind == "cc" and msg.b >= 64)

    @staticmethod
    def _value(msg) -> float:
        if msg.kind == "bend":
            return ((msg.b << 7) | msg.a) / 16383.0
        return msg.b / 127.0

    def _apply(self, name: str, i: int, strip, msg, control: dict) -> None:
        if name == "fader":
            self._take(("fader", i), strip, "level", fader_db(self._value(msg)), self._value(msg), strip.fader)
        elif name == "pan":
            if control.get("relative"):
                step = msg.b if msg.b < 64 else -(msg.b - 64)  # Mackie V-Pot: 1-63 clockwise, 65-127 back
                self._set(strip, "pan", strip["pan"].value + step * 0.02)
            else:
                target = self._value(msg) * 2 - 1
                self._take(("pan", i), strip, "pan", target, self._value(msg), (strip["pan"].value + 1) / 2)
        elif name in ("mute", "solo"):
            if self._pressed(msg):
                self._set(strip, name, 0.0 if strip[name].value > 0.5 else 1.0)
        elif name == "select":
            if self._pressed(msg):
                self.selected = strip.key
                self.refresh()
        # "rec" is claimed so it does not play a note, and otherwise left to apps

    def _take(self, held_key, strip, param, value, position, current) -> None:
        """Soft takeover: with pickup, a control moves its value only once it
        has come close to where the value already is."""
        if self.layout.get("takeover") == "pickup" and not self._held.get(held_key):
            if abs(position - current) > PICKUP:
                return
            self._held[held_key] = True
        self._set(strip, param, value)

    def _set(self, strip, param: str, value: float) -> None:
        self._own = strip.pid(param)
        try:
            self.audio.params.set(self._own, value)
        finally:
            self._own = None

    # -- outgoing -------------------------------------------------------------------------
    def _changed(self, param) -> None:
        """A parameter changed anywhere: if it is on the surface, show it there."""
        if self._closed:
            return
        for i, strip in enumerate(self.visible()):
            if param.slot.key == strip.key:
                if param.id == self._own and param.spec.id in ("level", "pan"):
                    return  # moved by the hand on it: sending it back would fight that hand
                if param.id == self._own:  # a button: light it, nothing else to do
                    self._send_strip(i, strip, only=param.spec.id)
                    return
                for k in list(self._held):  # a change from elsewhere: pickup has to catch it again
                    if k[1] == i and k[0] in ("fader", "pan"):
                        del self._held[k]
                self._send_strip(i, strip, only=param.spec.id)
                return

    def refresh(self) -> None:
        """Send every visible strip's state (after a bank change, or on connect)."""
        strips = self.visible()
        for i in range(self.width):
            if i < len(strips):
                self._send_strip(i, strips[i])
            else:
                self._send_blank(i)

    def _send_strip(self, i: int, strip, only: str | None = None) -> None:
        lay = self.layout

        def want(name):
            return only is None or only == name

        if want("level") and "fader" in lay:
            self._send_value(lay["fader"], i, strip.fader)
        if want("pan") and "pan" in lay:
            pan = lay["pan"]
            if pan.get("relative"):
                if "ring" in pan:  # an LED ring: one dot of eleven, centre for no pan
                    pos = 1 + round((strip["pan"].value + 1) / 2 * 10)
                    self._send(MidiMessage("cc", lay.get("channel", 0), pan["ring"] + i, pos))
            else:
                self._send_value(pan, i, (strip["pan"].value + 1) / 2)
        for name in ("mute", "solo"):
            if want(name) and name in lay:
                self._send_light(lay[name], i, strip[name].value > 0.5)
        if only is None and "select" in lay:
            self._send_light(lay["select"], i, strip.key == self.selected)

    def _send_blank(self, i: int) -> None:
        lay = self.layout
        if "fader" in lay:
            self._send_value(lay["fader"], i, 0.0)
        for name in ("mute", "solo", "select"):
            if name in lay:
                self._send_light(lay[name], i, False)

    def _send_value(self, control: dict, i: int, value: float) -> None:
        channel = control.get("channel", self.layout.get("channel", 0))
        if control.get("type") == "bend":
            v = max(0, min(16383, round(value * 16383)))
            self._send(MidiMessage("bend", channel if "channel" in control else i, v & 127, v >> 7))
        elif control.get("type") == "cc":
            self._send(MidiMessage("cc", channel, control["first"] + i, max(0, min(127, round(value * 127)))))

    def _send_light(self, control: dict, i: int, on: bool) -> None:
        channel = control.get("channel", self.layout.get("channel", 0))
        number = control["first"] + i
        if control.get("type") == "note":
            self._send(MidiMessage("note_on", channel, number, 127 if on else 0))
        else:
            self._send(MidiMessage("cc", channel, number, 127 if on else 0))

    def _send(self, msg) -> None:
        self.hub.send(msg)

    def close(self) -> None:
        self._closed = True
        if self._claim in self.hub.claimers:
            self.hub.claimers.remove(self._claim)

