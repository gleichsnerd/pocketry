"""PunchPads(): the punch-in effects as pads to hold.

    hold A on a pad    that effect, for as long as it is held
    let go             back to the dry sound (a short fade)

Under the pads, DIVISION (for REPEAT and GATE) and AMOUNT. Needs
audio.add_punch_in() first. Built from public pieces only.
"""
from __future__ import annotations

from ...core.ui import Box, Column, Grid, Text, component, use_watch
from .views import ParamKnob, use_audio


@component
def PunchPads(key: str = "punch_in", cols: int = 3):
    audio = use_audio()
    if f"{key}.effect" not in audio.params:
        return Text("no punch-in effects: call audio.add_punch_in()", style="note")
    idx = audio.engine.slot(key).index
    names = audio.params[f"{key}.effect"].spec.choices[1:]
    held = use_watch(lambda: int(audio.engine.readout(idx, 0)))

    def pad(i: int, name: str):
        n = i + 1

        def on_button(ev) -> bool:
            if ev.button != "A":
                return False
            if ev.kind == "press":
                audio.punch(n, key)
            elif ev.kind == "release" and int(audio.params[f"{key}.effect"].value) == n:
                audio.punch(0, key)
            return True
        return Box(Text(name, style="step.label"), style="step step.now" if held == n else "step", active=held == n,
                   focusable=True, focus_id=f"punch:{name.lower()}", on_button=on_button, key=name)

    return Column(Grid(*[pad(i, nm) for i, nm in enumerate(names)], cols=cols),
                  Grid(ParamKnob(f"{key}.division", key="d"), ParamKnob(f"{key}.amount", key="a"), cols=2),
                  gap="sm", flex=1)


_KEYNAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@component
def ScaleLockView():
    """Hold the keys to a scale: MODE (OFF, SNAP to the nearest scale note,
    FOLD every key onto a scale step), KEY and SCALE; then pads of the scale."""
    from ...core.ui import KnobCard
    from ..sequencing.transpose import SCALE_NAMES, scale_notes
    from .views import NotePads
    audio = use_audio()
    lock = use_watch(lambda: audio.scale_lock)
    key, scale, mode = lock if lock else (0, "MAJOR", "OFF")
    modes = ("OFF", "SNAP", "FOLD")

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=lambda steps, fine: adjust(1 if steps > 0 else -1))

    def put(k=key, s=scale, m=mode):
        audio.set_scale_lock(None if m == "OFF" else k, s, "SNAP" if m == "OFF" else m)
        if m == "OFF":
            audio.scale_lock = None

    pads_from = 60 if mode == "FOLD" else 48
    pads = NotePads(list(range(60, 76)) if mode == "FOLD" else scale_notes(key, scale, pads_from, 16), cols=8,
                    key=f"{key}{scale}{mode}")
    return Column(Grid(knob("MODE", modes.index(mode) / 2, mode,
                            lambda d: put(m=modes[(modes.index(mode) + d) % 3]), "lock:mode"),
                       knob("KEY", key / 11, _KEYNAMES[key], lambda d: put(k=(key + d) % 12), "lock:key"),
                       knob("SCALE", SCALE_NAMES.index(scale) / (len(SCALE_NAMES) - 1), scale,
                            lambda d: put(s=SCALE_NAMES[(SCALE_NAMES.index(scale) + d) % len(SCALE_NAMES)]),
                            "lock:scale"),
                       cols=3),
                  pads, gap="sm")
