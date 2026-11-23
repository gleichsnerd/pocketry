"""Components for the music service: the step grid, the transport bar and
the header's tempo readout. Pages are the app's to lay out.

A step cell:
    A                 switch the step on or off
    hold A + up/down  change its note (hold Y too: by octaves)
    hold A + l/r      change how long it holds
    X                 clear the step (notes and locks)
"""
from __future__ import annotations

from ..audio.ui import note_name
from ..core.ui import Box, Dot, Grid, Row, Text, component, use_app, use_ref, use_watch


def use_music():
    """The app's music service."""
    return use_app().service("music")


@component
def StepCell(track, index: int):
    """One step. Re-renders only when this step, or whether the playhead is
    on it, changes."""
    music = use_music()
    seq = music.sequencer
    step = track.steps[index]
    pending = use_ref(lambda: [False])  # A went down here and nothing was adjusted yet
    on, notes, gate, locked, now = use_watch(
        lambda: (step.on, tuple(step.notes), round(step.gate, 3), bool(step.locks),
                 seq.current_step(track) == index))

    def on_button(ev) -> bool:
        if ev.button == "A":
            if ev.kind == "press":
                pending.current[0] = True
            elif ev.kind == "release" and pending.current[0]:
                pending.current[0] = False
                track.toggle(index)
            return True
        if ev.button == "X" and ev.kind == "press":
            track.clear(index)
            return True
        return False

    def on_adjust(steps: int, fine: bool) -> None:
        pending.current[0] = False
        s = track.steps[index]
        notes = s.notes or [track.note]
        if abs(steps) == 5:  # up / down: the note
            shift = (12 if fine else 1) * (1 if steps > 0 else -1)
            notes = [min(127, max(0, n + shift)) for n in notes]
            track.edit(index, on=True, notes=notes)
            track.note = notes[0]  # new steps start from here
        else:                # left / right: how long it holds
            track.edit(index, on=True, notes=notes, gate=min(1.0, max(0.125, s.gate + 0.125 * steps)))

    if on and notes:
        label = note_name(notes[0]) + ("+" if len(notes) > 1 else "")
    else:
        label = str(index + 1)
    style = "step step.now" if now else "step"
    return Box(Text(label, style="step.label"),
               Row(Box(style="step.gate", width=max(2, int(30 * gate))) if on else None,
                   locked and Dot("accent", 2), style="step.marks"),
               style=style, active=on, focusable=True, focus_id=f"step:{track.name}:{index}",
               adjust="hold", on_adjust=on_adjust, on_button=on_button)


@component
def StepGrid(track, cols: int = 8):
    """A track's steps, up to 32 on screen."""
    count = min(track.length, 32)
    return Grid(*[StepCell(track, i, key=f"{track.name}:{i}") for i in range(count)], cols=cols)


def bar_beat_step(beat: float) -> str:
    """A beat count as "bar.beat.sixteenth", counting from 1: 5.25 -> "2.2.2"."""
    bar, rest = divmod(beat, 4.0)
    return f"{int(bar) + 1}.{int(rest) + 1}.{int((rest % 1) * 4) + 1}"


@component
def TransportBar():
    """Playing or stopped, the armed track, tempo, position and recording."""
    music = use_music()
    t = music.transport
    playing, name, bpm, rec, pos = use_watch(
        lambda: (music.playing, music.armed.name if music.armed else "-", round(t.bpm, 1), music.recording,
                 bar_beat_step(t.position()) if music.playing else ""))
    return Row(Text("PLAY" if playing else "STOP", style="seq.state"),
               Text(name.upper(), style="seq.track"),
               Text(f"{bpm:g} BPM", style="seq.info"),
               Text(pos, style="seq.info"),
               rec and Text("REC", style="seq.rec"),
               style="seq.bar")


@component
def MusicStatus():
    """The header's part: a light while playing, the tempo, and REC."""
    music = use_music()
    playing, bpm, rec = use_watch(lambda: (music.playing, round(music.transport.bpm), music.recording))
    return Row(playing and Dot("accent_alt", 4), rec and Dot("danger", 4),
               Text(str(bpm), style="header.load"), style="header.status")
