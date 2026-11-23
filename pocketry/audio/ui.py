"""Components that show and control the audio service: parameter rows and
knobs bound to the engine, the sample view, and the header's audio status.

They are ordinary components built from pocketry.core.ui, and they use only
what any app can use: `use_audio()`, `use_param()`, and the public methods
of the service, its ParamStore and Engine. A view written outside the
library can do everything these do; see "Writing your own views" in the
README.
"""
from __future__ import annotations

import math
import random
import time
from pathlib import Path

import pygame

from ..core.ui import (Box, Column, Dot, Draw, Grid, KnobCard, Meter, Row, Screen, Tabs, Text, ValueRow, Waveform,
                       component, use_app, use_memo, use_rect, use_ref, use_state, use_theme, use_watch)


def use_audio():
    """The app's audio service."""
    return use_app().service("audio")


class ParamHandle:
    """Everything a view needs to show and control one parameter, as
    returned by `use_param`. The library's ParamRow and ParamKnob are built
    from this and nothing else.

    Values (fixed for this render; the component re-renders when they change):
        param      the Param (spec, value, norm(), text(), live() ...)
        label      the parameter's name, e.g. "CUTOFF"
        norm       its position, 0..1 (logarithmic where the module asks)
        text       its value as text, e.g. "1.20k Hz"
        bipolar    True when its range spans zero (draw from the middle)
        tag        "CC74" when MIDI-bound, "LEARN" while learning, else ""
        learning   True while waiting for a MIDI control
        modulated  True while an LFO moves it
    Actions:
        live()            where an LFO has it right now, 0..1 (read it in a
                          Draw's watch, so only that repaints)
        adjust(steps, fine), reset(), learn()
        on_button(ev)     the standard buttons: X resets, SELECT learns
        props(adjust)     focus and button props to spread onto your element:
                          adjust="x" for left/right, "hold" for hold-A
    """

    def __init__(self, app, audio, pid: str, tag: str, modulated: bool):
        p = audio.params[pid]
        self._app, self._audio = app, audio
        self.pid, self.param = pid, p
        self.label, self.norm, self.text = p.spec.label, p.norm(), p.text()
        self.bipolar = p.spec.min < 0 < p.spec.max
        self.tag, self.learning, self.modulated = tag, tag == "LEARN", modulated

    def live(self) -> float:
        return self.param.norm_of(self.param.live())

    def adjust(self, steps: int, fine: bool = False) -> None:
        self.param.nudge(steps, fine)

    def reset(self) -> None:
        self.param.reset()

    def learn(self) -> None:
        """SELECT's action: start learning, or cancel it, or clear a binding."""
        midi = self._audio.midi
        if midi is None:
            return
        if midi.learn_target == self.pid:
            midi.learn(None)
        elif midi.binding_for(self.pid):
            midi.unbind(self.pid)
            self._app.toast("MIDI binding cleared")
        else:
            midi.learn(self.pid)
            self._app.toast("Move a MIDI control...")

    def on_button(self, ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "X":
            self.reset()
            return True
        if ev.button == "SELECT" and self._audio.midi is not None:
            self.learn()
            return True
        return False

    def props(self, adjust: str = "hold") -> dict:
        return {"focusable": True, "focus_id": f"param:{self.pid}", "adjust": adjust,
                "on_adjust": self.adjust, "on_button": self.on_button}


def midi_tag(audio, pid: str) -> str:
    """How a parameter is reached over MIDI: "CC74", "LEARN" or ""."""
    midi = audio.midi
    if midi is None:
        return ""
    if midi.learn_target == pid:
        return "LEARN"
    bound = midi.binding_for(pid)
    return "CC" + bound.split(":")[1] if bound else ""


def use_param(pid: str) -> ParamHandle:
    """Bind a component to a parameter. It re-renders when the value, its
    MIDI tag or whether an LFO moves it changes, and never otherwise."""
    app, audio = use_app(), use_audio()
    p = audio.params[pid]
    _value, tag, modulated = use_watch(lambda: (p.value, midi_tag(audio, pid), audio.params.modulation(pid) > 0))
    return ParamHandle(app, audio, pid, tag, modulated)


@component
def ParamRow(pid: str):
    """A parameter as a bar. Left/right adjust (hold Y for fine steps)."""
    h = use_param(pid)
    return ValueRow(h.label, h.norm, h.text, h.tag, h.learning, h.bipolar, **h.props("x"))


@component
def ParamKnob(pid: str):
    """A parameter as a knob. Hold A and use the d-pad to turn it. While an
    LFO moves it, a dot on the ring shows where it is right now."""
    h = use_param(pid)
    return KnobCard(h.label, h.norm, h.tag or h.text, h.bipolar, h.live if h.modulated else None, **h.props("hold"))


@component
def ParamPages(pages, view=None, knob=ParamKnob, row=ParamRow, cols: int = 4):
    """Pages of parameters: `(title, [param ids])` for bars, or
    `(title, [param ids], "knobs")` for a knob grid. A page can also be
    `(title, element, hints)` to show anything else, such as `NotePads`.
    `view` is an optional element shown above every page, such as
    `SampleView("grain")`.

    `knob` and `row` are the components drawn for each id, so an app can
    use its own (`use_param` gives them the same behaviour); a page can
    also name one for itself: `(title, [ids], MyKnob)`."""
    app = use_app()
    project = use_watch(lambda: app.project_name)
    page, set_page = use_state(0)
    page = min(page, len(pages) - 1)
    ids = pages[page][1]
    kind = pages[page][2] if len(pages[page]) > 2 else None
    knobs = kind == "knobs" or (callable(kind) and kind is not None)
    each = kind if callable(kind) else (knob if knobs else row)

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button in ("L1", "R1"):
            set_page((page + (1 if ev.button == "R1" else -1)) % len(pages))
        elif ev.button in ("START", "MENU"):  # MENU too, for pages that use START themselves
            app.open_menu()
        else:
            return False
        return True

    if not isinstance(ids, (list, tuple)):
        body = ids
        given = pages[page][2] if len(pages[page]) > 2 else ""
        hints = given + ("   L1/R1 page" if "START" in given else "   L1/R1 page   START menu")
    elif knobs:
        body = Grid(*[each(pid, key=pid) for pid in ids], cols=cols)
        hints = "A+d-pad adjust   L1/R1 page   X reset   SELECT learn   START menu"
    else:
        body = Column([each(pid, key=pid) for pid in ids], style="params")
        hints = "L1/R1 page   Y fine   X reset   SELECT learn   START menu"
    return Screen(len(pages) > 1 and Tabs([p[0] for p in pages], page), view, body,
                  title=project, hints=hints, on_button=on_button)


ENV_IDS = ("env_attack", "env_decay", "env_sustain", "env_release")


def _panel(surf, rect, t):
    pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
    pad = t.dim("md")
    return pygame.Rect(rect).inflate(-2 * pad, -2 * pad)


@component
def EnvelopeView(slot_key: str, height: int = 64):
    """The shape of a module's envelope (the shared ADSR controls). Times are
    drawn on a log scale so short and long settings both read well."""
    audio, t = use_audio(), use_theme()
    params = [audio.params[f"{slot_key}.{n}"] for n in ENV_IDS]

    def watch():
        return tuple(round(p.value, 3) for p in params)

    def painter(surf, rect, states) -> None:
        box = _panel(surf, rect, t)
        a, d, s, r = (p.value for p in params)
        span = [math.log10(1 + a / 4), math.log10(1 + d / 4), 0.8, math.log10(1 + r / 4)]
        scale = box.width / sum(span)
        x, pts = float(box.left), [(box.left, box.bottom)]

        def y(level):
            return box.bottom - level * box.height

        x += span[0] * scale
        pts.append((x, y(1.0)))
        for i in range(1, 21):  # decay: falls to sustain
            pts.append((x + span[1] * scale * i / 20, y(s + (1 - s) * math.exp(-6.9 * i / 20))))
        x += span[1] * scale + span[2] * scale
        pts.append((x, y(s)))
        for i in range(1, 21):  # release: falls to nothing
            pts.append((x + span[3] * scale * i / 20, y(s * math.exp(-6.9 * i / 20))))
        pygame.draw.polygon(surf, t.color("track"), pts + [(box.right, box.bottom)])
        pygame.draw.lines(surf, t.color("accent"), False, pts, 2)

    return Draw(painter, watch=watch, height=height)


def lfo_shape(shape: int, p: float, seed: int = 0) -> float:
    """An LFO shape at phase p (0..1), -1..1, as the engine draws it. For
    the random shapes it is a fixed sample of what they do, for previews."""
    if shape == 1:
        return 4 * p - 1 if p < 0.5 else 3 - 4 * p
    if shape == 2:
        return 1 - 2 * p
    if shape == 3:
        return 1.0 if p < 0.5 else -1.0
    if shape in (4, 5):  # a fixed sample of what the random shapes do
        steps = [random.Random(seed + k).uniform(-1, 1) for k in range(5)]
        i = min(int(p * 4), 3)
        f = p * 4 - i
        if shape == 4:
            return steps[i]
        k = f * f * (3 - 2 * f)
        return steps[i] + (steps[i + 1] - steps[i]) * k
    return math.sin(2 * math.pi * p)


@component
def LfoView(lfo_key: str, height: int = 64):
    """An LFO's shape, scaled by its depth, with a dot riding it while it
    moves something. Idle LFOs show their shape dimmed and cost nothing."""
    app, audio, t = use_app(), use_audio(), use_theme()
    params = audio.params
    index = params.lfo_index(lfo_key)
    shape_p, depth_p, target_p = (params[f"{lfo_key}.{n}"] for n in ("shape", "depth", "target"))

    def active() -> bool:
        return target_p.target_id != "off" and depth_p.value != 0

    def watch():
        base = (int(shape_p.value), round(depth_p.value, 3), target_p.target_id)
        return base + ((app.frame_no,) if active() else ())

    def painter(surf, rect, states) -> None:
        box = _panel(surf, rect, t)
        mid = box.centery
        pygame.draw.line(surf, t.color("track"), (box.left, mid), (box.right, mid), 1)
        on = active()
        amp = box.height / 2 * (abs(depth_p.value) if on else 1.0)
        sign = -1 if depth_p.value < 0 else 1
        shape = int(shape_p.value)
        pts = [(box.left + box.width * i / 96, mid - sign * amp * lfo_shape(shape, i / 96, index))
               for i in range(97)]
        pygame.draw.lines(surf, t.color("accent" if on else "muted"), False, pts, 2)
        if on:
            ph, v = audio.engine.lfo_phase(index), audio.engine.lfo_value(index)
            if shape >= 4:  # random: the drawn curve is only a sample, so show the real value
                pygame.draw.circle(surf, t.color("text"), (round(box.left + box.width * ph), round(mid - sign * amp * v)), 4)
            else:
                pygame.draw.circle(surf, t.color("text"), (round(box.left + box.width * ph),
                                                           round(mid - sign * amp * lfo_shape(shape, ph))), 4)

    return Draw(painter, watch=watch, height=height)


NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_name(note: int) -> str:
    """60 -> "C4"."""
    return f"{NOTE_NAMES[note % 12]}{note // 12 - 1}"


@component
def NotePads(notes, cols: int = 4, velocity: float = 0.8):
    """A grid of pads that play notes: move with the d-pad, hold A to play.
    `notes` are MIDI note numbers (middle C = 60). Pads light up for any
    note that is sounding, including ones arriving over MIDI.
    Classes: pad, pad:focus, pad:active, pad.label."""
    audio = use_audio()
    down = use_ref(set)  # notes this grid is holding
    lit = use_watch(lambda: frozenset(audio.held_notes))

    def pad(note: int):
        def on_button(ev) -> bool:
            if ev.button != "A":
                return False
            if ev.kind == "press":
                down.current.add(note)
                audio.note_on(note, velocity)
            elif ev.kind == "release":  # the focus may have moved since the press: let go of everything
                for held in list(down.current):
                    audio.note_off(held)
                down.current.clear()
            return True
        return Box(Text(note_name(note), style="pad.label"), style="pad", key=note, focusable=True,
                   focus_id=f"pad:{note}", active=note in lit, on_button=on_button)

    return Grid(*[pad(n) for n in notes], cols=cols)


@component
def SampleView(slot_key: str, height: int = 92):
    """The sample loaded in an engine slot, with its playhead. The playhead
    moves by repainting two thin strips of the waveform."""
    audio = use_audio()
    t = use_theme()
    rect = use_rect()
    sample = use_watch(lambda: audio.samples.get(slot_key))
    cols = max(1, rect.width - 2 * t.dim("sm")) if rect else 1
    peaks = use_memo(lambda: sample.peaks(cols) if sample else [], (id(sample), cols))
    if sample is None:
        return Column(Text("no sample loaded", style="note"), bg="surface", radius="lg",
                      justify="center", height=height)
    return Waveform(peaks, lambda: audio.playhead(slot_key),
                    f"{Path(sample.path).name}  {sample.seconds:.1f}s", height=height)


@component
def AudioStatus():
    """The audio part of the header: MIDI and recording lights, the audio
    thread's load, and output meters. The meters repaint on their own; the
    rest re-renders only when a light or the load figure changes."""
    app, audio = use_app(), use_audio()
    t = use_theme()
    held = use_ref(lambda: [0.0, 0.0, -1])  # left, right, frame last updated

    def level(ch: int):
        def read() -> float:
            frame = app.frame_no
            if held.current[2] != frame:  # decay once per frame, whoever asks first
                peaks = audio.engine.peaks()
                held.current[0] = max(peaks[0], held.current[0] * 0.85)
                held.current[1] = max(peaks[1], held.current[1] * 0.85)
                held.current[2] = frame
            return held.current[ch]
        return read

    read_left, read_right = use_memo(lambda: (level(0), level(1)), ())
    load = use_watch(lambda: int(audio.backend.load * 100))
    midi_lit = use_watch(lambda: audio.midi is not None and time.monotonic() - audio.midi.last_activity < 0.15)
    recording = use_watch(lambda: audio.backend.recording)
    bar_h = max(2, (t.dim("header") - 3 * t.dim("sm")) // 2)
    return Row(midi_lit and Dot("accent", 4),
               recording and Dot("danger", 5),
               Text(f"{load}%", style="header.load"),
               Column(Meter(read_left, height=bar_h), Meter(read_right, height=bar_h), gap="sm", width=40),
               style="header.status")
