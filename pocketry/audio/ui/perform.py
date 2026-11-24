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
