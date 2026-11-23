"""Views for the tape. Pages are the app's to lay out.

    TapeView(tape)        four lanes of what is on the tape around the
                          playhead, the loop, the track being recorded,
                          and a line of the machine's state
    TapeDeck(tape)        TapeView with the transport on the buttons:
        START             play / stop
        SELECT            record onto the selected track (again: stop recording)
        UP / DOWN         select a track
        LEFT / RIGHT      wind back / forward a second (hold Y: a tenth)
        L2 / R2           LOOP IN / LOOP OUT at the playhead
        X                 loop on / off
        Y + A             lift the loop's stretch off the selected track
        B + A             drop what was lifted at the playhead
    TapeKnobs(tape)       SPEED, STYLE, CHOP and the selected track's
                          LEVEL, PAN and MUTE, with REC LEVEL and MONITOR

Built from public pieces only; an app can draw its own the same way.
"""
from __future__ import annotations

import pygame

from ...core import paint
from ...core.ui import Column, Draw, Grid, component, use_ref, use_theme, use_watch
from ..host.tape import STYLES, TRACKS
from .views import ParamKnob, use_audio

WINDOW = 8.0  # seconds of tape on screen, the playhead in the middle


def _clock(seconds: float) -> str:
    m, s = divmod(max(0.0, seconds), 60.0)
    return f"{int(m)}:{s:04.1f}"


@component
def TapeView(tape, height: int = 150, window: float = WINDOW):
    """The tape around the playhead: one lane per track."""
    audio = use_audio()
    t = use_theme()
    p = audio.params
    k = tape.key

    def state():
        return (round(tape.position, 2), tape.version, tape.selected, tape.playing, p[f"{k}.record"].value,
                p[f"{k}.rec_track"].value, p[f"{k}.loop"].value, p[f"{k}.loop_in"].value, p[f"{k}.loop_out"].value,
                round(p[f"{k}.speed"].value), p[f"{k}.reverse"].value, p[f"{k}.style"].value, p[f"{k}.chop"].value,
                tuple(p[f"{k}.mute{i + 1}"].value for i in range(TRACKS)),
                tuple(round(p[f"{k}.level{i + 1}"].value, 2) for i in range(TRACKS)))

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        pad = t.dim("sm")
        inner = pygame.Rect(rect).inflate(-2 * pad, -2 * pad)
        line_h = t.font("xs").get_height() + 2
        pos = tape.position
        recording = p[f"{k}.record"].value > 0.5 and tape.playing
        rec_track = int(p[f"{k}.rec_track"].value)
        status = [_clock(pos), f"{round(p[f'{k}.speed'].value)}%", STYLES[int(p[f"{k}.style"].value)]]
        if p[f"{k}.reverse"].value > 0.5:
            status.append("REV")
        if p[f"{k}.chop"].value > 0.5:
            status.append("CHOP")
        if p[f"{k}.loop"].value > 0.5:
            status.append("LOOP")
        paint.label(surf, "  ".join(status), (inner.left, inner.top, inner.width, line_h), "xs", "text")
        if recording:
            paint.label(surf, f"REC {rec_track + 1}", (inner.left, inner.top, inner.width, line_h), "xs",
                        "danger", align="right")
        elif tape.playing:
            paint.label(surf, "PLAY", (inner.left, inner.top, inner.width, line_h), "xs", "accent", align="right")
        lanes = pygame.Rect(inner.left, inner.top + line_h + 2, inner.width, inner.height - line_h - 2)
        lane_h = lanes.height // TRACKS
        start = pos - window / 2
        label_w = 16
        cols = max(8, lanes.width - label_w)

        def x(sec):
            return lanes.left + label_w + int((sec - start) / window * cols)

        if p[f"{k}.loop"].value > 0.5:  # the loop, behind the lanes
            a, b = p[f"{k}.loop_in"].value / 1000.0, p[f"{k}.loop_out"].value / 1000.0
            xa, xb = max(lanes.left + label_w, x(a)), min(lanes.right, x(b))
            if xb > xa:
                pygame.draw.rect(surf, t.color("track"), (xa, lanes.top, xb - xa, lanes.height))
        for i in range(TRACKS):
            lane = pygame.Rect(lanes.left, lanes.top + i * lane_h, lanes.width, lane_h - 2)
            mid = lane.centery
            muted = p[f"{k}.mute{i + 1}"].value > 0.5
            color = ("danger" if recording and i == rec_track else
                     "muted" if muted else "accent" if i == tape.selected else "text")
            paint.label(surf, str(i + 1), (lane.left, lane.top, label_w, lane.height), "xs",
                        "accent" if i == tape.selected else "muted")
            peaks = tape.peaks(i, start, start + window, cols)
            c = t.color(color)
            half = (lane.height - 2) / 2
            for j, (lo, hi) in enumerate(peaks):
                if hi - lo > 1e-4:
                    px = lanes.left + label_w + j
                    pygame.draw.line(surf, c, (px, mid - int(min(1.0, hi) * half)), (px, mid - int(max(-1.0, lo) * half)))
            pygame.draw.line(surf, t.color("track"), (lanes.left + label_w, lane.bottom), (lane.right, lane.bottom))
        ph = x(pos)
        pygame.draw.line(surf, t.color("danger" if recording else "text"), (ph, lanes.top), (ph, lanes.bottom), 1)

    return Draw(painter, watch=state, height=height)


@component
def TapeDeck(tape, height: int = 150):
    """TapeView with the transport on the buttons (see the module's doc)."""
    audio = use_audio()
    held = use_ref(lambda: set())
    k = tape.key
    use_watch(lambda: tape.selected)

    def on_button(ev) -> bool:
        b = ev.button
        if ev.kind == "release":
            held.current.discard(b)
            return b in ("Y", "B")
        if ev.kind != "press":
            return ev.kind == "repeat" and b in ("LEFT", "RIGHT") and wind(b)
        if b in ("Y", "B"):
            held.current.add(b)
            return True
        if b == "START":
            tape.stop() if tape.playing else tape.play()
        elif b == "SELECT":
            if audio.params[f"{k}.record"].value > 0.5:
                audio.params.set(f"{k}.record", 0)
            else:
                tape.record(tape.selected)
        elif b in ("UP", "DOWN"):
            tape.selected = (tape.selected + (1 if b == "DOWN" else -1)) % TRACKS
        elif b in ("LEFT", "RIGHT"):
            wind(b)
        elif b in ("L2", "R2"):
            audio.params.set(f"{k}.loop_in" if b == "L2" else f"{k}.loop_out", round(tape.position * 1000))
        elif b == "X":
            audio.params.set(f"{k}.loop", 0 if audio.params[f"{k}.loop"].value > 0.5 else 1)
        elif b == "A" and "Y" in held.current:
            a, z = audio.params[f"{k}.loop_in"].value / 1000, audio.params[f"{k}.loop_out"].value / 1000
            tape.lift(tape.selected, a, z)
        elif b == "A" and "B" in held.current:
            tape.drop(tape.selected)
        else:
            return False
        return True

    def wind(b) -> bool:
        step = 0.1 if "Y" in held.current else 1.0
        tape.locate(tape.position + (step if b == "RIGHT" else -step))
        return True

    return Column(TapeView(tape, height), focusable=True, focus_id="tape:deck", on_button=on_button)


@component
def TapeKnobs(tape, cols: int = 4):
    """The machine's controls and the selected track's."""
    sel = use_watch(lambda: tape.selected)
    k = tape.key
    ids = [f"{k}.speed", f"{k}.style", f"{k}.chop", f"{k}.reverse", f"{k}.level{sel + 1}", f"{k}.pan{sel + 1}",
           f"{k}.mute{sel + 1}", f"{k}.rec_level"]
    return Grid(*[ParamKnob(i, key=i) for i in ids], cols=cols)
