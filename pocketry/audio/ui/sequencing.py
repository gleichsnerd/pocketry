"""Components for the music service: the step grid, the transport bar and
the header's tempo readout. Pages are the app's to lay out.

A step cell:
    A                 switch the step on or off
    hold A + up/down  change its note (hold Y too: by octaves)
    hold A + l/r      change how long it holds
    X                 clear the step (notes and locks)
"""
from __future__ import annotations

from .views import note_name
from ...core.ui import Box, Column, Dot, Grid, List, Row, Text, component, use_app, use_ref, use_state, use_watch
from ..sequencing.sequencer import PATTERN_NAMES, PATTERNS

PAGE = 32  # steps on screen at once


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
def StepGrid(track, cols: int = 8, page: int | None = None):
    """The steps of the pattern a track shows, 32 at a time. `page` picks
    which 32; left unset it follows the playhead (the first page when
    stopped). A line under the grid says which page when there are more."""
    music = use_music()
    seq = music.sequencer
    pattern, length, playing_page = use_watch(
        lambda: (track.pattern, track.length,
                 (seq.current_step(track) or 0) // PAGE if music.playing else 0))
    pages = max(1, -(-length // PAGE))
    pg = max(0, min(pages - 1, playing_page if page is None else page))
    cells = [StepCell(track, i, key=f"{track.name}:{pattern}:{i}") for i in range(pg * PAGE, min(length, (pg + 1) * PAGE))]
    grid = Grid(*cells, cols=cols)
    if pages == 1:
        return grid
    return Column(grid, Text(f"STEPS {pg * PAGE + 1}-{min(length, (pg + 1) * PAGE)} OF {length}", style="caption"))


@component
def PatternRow(track):
    """A track's eight patterns. A shows one (while playing, it takes over
    when the playing one comes round); Y copies the shown pattern there
    first. Lit: shown; marked: has steps; dot: cued next."""
    music = use_music()
    seq = music.sequencer
    shown, cued, used, playing = use_watch(lambda: (
        track.pattern, track.cued, tuple(track.pattern_used(i) for i in range(PATTERNS)),
        seq.locate(track, int(music.transport.position() // track.rate))[0] if music.playing else None))

    def cell(i: int):
        def on_button(ev) -> bool:
            if ev.kind != "press" or ev.button not in ("A", "Y"):
                return False
            if ev.button == "Y" and i != track.pattern:
                track.copy_pattern(track.pattern, i)
            if music.playing and not seq.song_mode:
                track.cue(i)
            else:
                track.select(i)
            return True
        mark = "*" if used[i] else ""
        return Box(Text(PATTERN_NAMES[i] + mark, style="step.label"),
                   cued == i and Dot("accent_alt", 2),
                   style="step step.now" if playing == i else "step", active=shown == i,
                   focusable=True, focus_id=f"pattern:{track.name}:{i}", on_button=on_button, key=i)

    return Row(Text(track.name.upper(), style="seq.track"), *[cell(i) for i in range(PATTERNS)], gap="sm")


@component
def SongList():
    """The song, one row per part: each track's pattern and the repeats. A on
    a part adds a repeat (up to 16, then back to 1), X removes it; the last
    row adds the patterns shown now. The part playing is marked."""
    music = use_music()
    seq = music.sequencer
    row, set_row = use_state(0)
    entries, mode, now = use_watch(lambda: (tuple((tuple(sorted(e.patterns.items())), e.repeats) for e in seq.song),
                                            seq.song_mode, seq.playing_entry))
    names = [t.name for t in seq.tracks]
    items = []
    for i, (pats, repeats) in enumerate(entries):
        d = dict(pats)
        letters = " ".join(PATTERN_NAMES[d.get(n, 0)] for n in names)
        items.append((f"{'>' if now == i else ' '} {i + 1:>2}  {letters}", f"x{repeats}", ""))
    items.append(("  +  add the patterns shown", "", "folder"))

    def choose(i: int) -> None:
        if i >= len(seq.song):
            music.add_entry()
            set_row(len(seq.song))
        else:
            music.set_repeats(i, seq.song[i].repeats % 16 + 1)

    def on_button(ev) -> bool:
        if ev.kind == "press" and ev.button == "X" and row < len(seq.song):
            music.remove_entry(row)
            return True
        return False

    header = "SONG " + ("ON" if mode else "OFF") + "   " + " ".join(n.upper()[:4] for n in names)
    return Column(Text(header, style="caption"),
                  List(items, on_select=choose, index=row, on_change=set_row, empty=""),
                  on_button=on_button, flex=1)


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
