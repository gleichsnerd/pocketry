"""Components for the music service: the step grid, the transport bar, the
tempo knobs and the header's tempo readout, plus ready-made pages.

On the SEQ page:
    A                 switch the step on or off
    hold A + up/down  change its note (hold Y too: by octaves)
    hold A + l/r      change how long it holds
    X                 clear the step (notes and locks)
    START             play / stop          SELECT  record on / off
    L2 / R2           previous / next track   MENU  the menu
"""
from __future__ import annotations

from ..audio.ui import note_name
from ..core.ui import Box, Column, Dot, Grid, KnobCard, Row, Text, component, use_app, use_ref, use_watch
from .sequencer import RATES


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
        if not s.on:
            track.toggle(index)
        if abs(steps) == 5:  # up / down: the note
            shift = (12 if fine else 1) * (1 if steps > 0 else -1)
            s.notes = [min(127, max(0, n + shift)) for n in s.notes] or [track.note]
            track.note = s.notes[0]  # new steps start from here
        else:                # left / right: how long it holds
            s.gate = min(1.0, max(0.125, s.gate + 0.125 * steps))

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


def _position(beat: float) -> str:
    bar, rest = divmod(beat, 4.0)
    return f"{int(bar) + 1}.{int(rest) + 1}.{int((rest % 1) * 4) + 1}"


@component
def TransportBar():
    """Playing or stopped, the armed track, tempo, position and recording."""
    music = use_music()
    t = music.transport
    playing, name, bpm, rec, pos = use_watch(
        lambda: (music.playing, music.armed.name if music.armed else "-", round(t.bpm, 1), music.recording,
                 _position(t.position()) if music.playing else ""))
    return Row(Text("PLAY" if playing else "STOP", style="seq.state"),
               Text(name.upper(), style="seq.track"),
               Text(f"{bpm:g} BPM", style="seq.info"),
               Text(pos, style="seq.info"),
               rec and Text("REC", style="seq.rec"),
               style="seq.bar")


@component
def SeqView():
    """The SEQ page: transport bar and the armed track's steps."""
    music = use_music()
    armed = use_watch(lambda: music.armed)

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "START":
            music.toggle()
        elif ev.button == "SELECT":
            music.recording = not music.recording
        elif ev.button in ("L2", "R2"):
            music.next_track(1 if ev.button == "R2" else -1)
        else:
            return False
        return True

    grid = StepGrid(armed, key=armed.name) if armed is not None else Text("no tracks", style="note")
    return Column(TransportBar(), grid, gap="sm", flex=1, on_button=on_button)


def _knob(label, value, text, on_adjust, focus_id):
    return KnobCard(label, value, text, False, focusable=True, focus_id=focus_id, adjust="hold",
                    on_adjust=on_adjust)


@component
def TempoView():
    """Tempo, swing, and the armed track's length, rate and mute."""
    music = use_music()
    seq = music.sequencer
    bpm, swing, armed, length, rate, mute = use_watch(
        lambda: (music.transport.bpm, seq.swing, music.armed,
                 music.armed.length if music.armed else 16, music.armed.rate if music.armed else 0.25,
                 music.armed.mute if music.armed else False))
    rate_names = list(RATES)
    rate_name = next((k for k, v in RATES.items() if v == rate), f"{rate:g}")

    def bpm_adj(steps, fine):
        music.set_bpm(music.transport.bpm + (0.1 if fine else 1.0) * steps)

    def swing_adj(steps, fine):
        seq.swing = min(75.0, max(50.0, seq.swing + (1 if abs(steps) == 1 else 5) * (1 if steps > 0 else -1)))

    def length_adj(steps, fine):
        if armed is not None:
            armed.length = min(64, max(1, armed.length + (1 if abs(steps) == 1 else 4) * (1 if steps > 0 else -1)))

    def rate_adj(steps, fine):
        if armed is not None:
            i = rate_names.index(rate_name) if rate_name in rate_names else 2
            armed.rate = RATES[rate_names[min(len(rate_names) - 1, max(0, i + (1 if steps > 0 else -1)))]]

    def mute_adj(steps, fine):
        if armed is not None:
            armed.mute = steps > 0

    return Grid(_knob("BPM", (bpm - 20) / 280, f"{bpm:g}", bpm_adj, "tempo:bpm"),
                _knob("SWING", (swing - 50) / 25, f"{swing:.0f}%", swing_adj, "tempo:swing"),
                _knob("STEPS", (length - 1) / 63, str(length), length_adj, "tempo:length"),
                _knob("RATE", rate_names.index(rate_name) / 3 if rate_name in rate_names else 0, rate_name,
                      rate_adj, "tempo:rate"),
                _knob("MUTE", 1.0 if mute else 0.0, "ON" if mute else "OFF", mute_adj, "tempo:mute"),
                cols=5)


@component
def MusicStatus():
    """The header's part: a light while playing, the tempo, and REC."""
    music = use_music()
    playing, bpm, rec = use_watch(lambda: (music.playing, round(music.transport.bpm), music.recording))
    return Row(playing and Dot("accent_alt", 4), rec and Dot("danger", 4),
               Text(str(bpm), style="header.load"), style="header.status")


SEQ_HINTS = "A step  A+pad note/len  X clear  START play  SELECT rec  L2/R2 trk"


def sequencer_page(title: str = "SEQ"):
    return (title, SeqView(), SEQ_HINTS)


def tempo_page(title: str = "TEMPO"):
    return (title, Column(TransportBar(), TempoView(), gap="sm", flex=1), "A+d-pad adjust   Y fine")
