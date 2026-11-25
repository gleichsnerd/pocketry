"""Components for the music service: the step grid, the transport bar and
the header's tempo readout. Pages are the app's to lay out.

A step cell:
    A                 switch the step on or off
    hold A + up/down  change its note (hold Y too: by octaves)
    hold A + l/r      change how long it holds
    X                 clear the step (notes and locks)
    Y                 its components and parameter locks (StepComponents, StepLocks)
"""
from __future__ import annotations

from .views import note_name, use_audio
from ...core.ui import (Box, Column, Dot, Grid, KnobCard, List, Menu, Row, Screen, Text, ValueRow, component, use_app,
                        use_ref,
                        use_state, use_watch)
from ..sequencing.sequencer import COMPONENTS, PATTERN_NAMES, PATTERNS, SCENES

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
    pending = use_ref(lambda: [False, False])  # [A went down and nothing was adjusted yet, A is down]
    app = use_app()
    on, notes, gate, locked, comps, now = use_watch(
        lambda: (step.on, tuple(step.notes), round(step.gate, 3), bool(step.locks or step.preset), bool(step.comps),
                 seq.current_step(track) == index))

    def on_button(ev) -> bool:
        if ev.button == "A":
            if ev.kind == "press":
                pending.current[0] = pending.current[1] = True
            elif ev.kind == "release":
                pending.current[1] = False
                if pending.current[0]:
                    pending.current[0] = False
                    track.toggle(index)
            return True
        if ev.button == "Y" and ev.kind == "press" and not pending.current[1]:  # Y alone, not the fine key
            app.push(Screen(Column(StepPreset(track, index, pattern=track.pattern),
                                   StepComponents(track, index, pattern=track.pattern),
                                   StepLocks(track, index, pattern=track.pattern), gap="md"),
                            title=f"{track.name.upper()} STEP {index + 1}",
                            hints="d-pad left/right value   X remove   B back"))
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
                   locked and Dot("accent", 2), comps and Dot("accent_alt", 2), style="step.marks"),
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
    return Column(grid, Text(f"STEPS {pg * PAGE + 1}-{min(length, (pg + 1) * PAGE)} OF {length}", style="caption"),
                  flex=1)   # so the grid can grow to fill the page, as it does with one page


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
    playing, name, bpm, rec, pos, filling = use_watch(
        lambda: (music.playing, music.armed.name if music.armed else "-", round(t.bpm, 1), music.recording,
                 bar_beat_step(t.position()) if music.playing else "", music.sequencer.filling))
    return Row(Text("PLAY" if playing else "STOP", style="seq.state"),
               Text(name.upper(), style="seq.track"),
               Text(f"{bpm:g} BPM", style="seq.info"),
               Text(pos, style="seq.info"),
               filling and Text("FILL", style="seq.rec"),
               rec and Text("REC", style="seq.rec"),
               style="seq.bar")


@component
def FillPad(height: int = 56):
    """FILL: hold A on it and fill steps play every time round ("nofill"
    steps rest); let go and the pattern is back to itself."""
    music = use_music()
    on = use_watch(lambda: music.sequencer.filling)

    def on_button(ev) -> bool:
        if ev.button != "A":
            return False
        if ev.kind == "press":
            music.set_fill(True)
        elif ev.kind == "release":
            music.set_fill(False)
        return True
    return Column(Box(Text("FILL", style="step.label"), style="step step.now" if on else "step", active=on,
                      focusable=True, focus_id="fill", on_button=on_button, flex=1), height=height)


@component
def MusicStatus():
    """The header's part: a light while playing, the tempo, and REC."""
    music = use_music()
    playing, bpm, rec = use_watch(lambda: (music.playing, round(music.transport.bpm), music.recording))
    return Row(playing and Dot("accent_alt", 4), rec and Dot("danger", 4),
               Text(str(bpm), style="header.load"), style="header.status")


@component
def StepLocks(track, index: int, pattern: int | None = None):
    """A step's parameter locks, one row each: left/right change the value
    (hold Y for fine steps), X removes it; the last row adds a lock for a
    control of the track's module, starting from its current value. Every
    change is one undo step per run of moves."""
    audio, app = use_audio(), use_app()
    p = track.pattern if pattern is None else pattern
    step = track.pattern_steps(p)[index]
    locks = use_watch(lambda: tuple(sorted(step.locks.items())))
    store = audio.params
    shown = [(pid, v) for pid, v in locks if pid in store]

    def change(pid, value):
        track.edit(index, pattern=p, locks={**track.pattern_steps(p)[index].locks, pid: float(value)})

    def lock_row(pid, value):
        param = store[pid]

        def on_adjust(steps: int, fine: bool) -> None:
            if param.spec.stepped:
                v = max(param.spec.min, min(param.spec.max, round(value) + (1 if steps > 0 else -1)))
            else:
                v = param.from_norm(param.norm_of(value) + steps * (0.002 if fine else 0.02))
            change(pid, v)

        def on_button(ev) -> bool:
            if ev.kind == "press" and ev.button == "X":
                rest = {k: v for k, v in track.pattern_steps(p)[index].locks.items() if k != pid}
                track.edit(index, merge=False, pattern=p, locks=rest)
                return True
            return False

        label = pid.split(".", 1)[1].upper() if "." in pid else pid
        return ValueRow(f"{pid.split('.')[0].upper()} {label}", param.norm_of(value), param.text_of(value),
                        focusable=True, focus_id=f"lock:{pid}", adjust="x", on_adjust=on_adjust,
                        on_button=on_button, key=pid)

    def add():
        prefix = f"{track.slot}." if track.slot else ""
        have = set(track.pattern_steps(p)[index].locks)
        choices = [pid for pid in store.ids() if pid.startswith(prefix) and pid not in have
                   and not pid.startswith("lfo")]

        def pick(pid):
            return lambda: change(pid, store[pid].value)
        app.push(Menu("Lock which control", [(pid, pick(pid)) for pid in choices], dismiss="before"))

    adder = Box(Text("+  lock a control", style="item.label item.label.folder"), style="item",
                focusable=True, focus_id="lock:add", on_button=lambda ev: (
                    ev.kind == "press" and ev.button == "A" and (add() or True)), key="add")
    return Column(*[lock_row(pid, v) for pid, v in shown], adder, gap="sm")


@component
def StepPreset(track, index: int, pattern: int | None = None):
    """A step's own sound: A chooses a preset of the track's engine for the
    step (played like locks, back after the step), X takes it away."""
    audio, app = use_audio(), use_app()
    p = track.pattern if pattern is None else pattern
    step = track.pattern_steps(p)[index]
    name = use_watch(lambda: step.preset)
    if not track.slot:
        return None

    def choose():
        module = audio.engine.slot(track.slot).module.id
        found = audio.presets.list(module)

        def put(n):
            return lambda: track.edit(index, merge=False, pattern=p, preset=n)
        app.push(Menu("Sound for this step", [(pr.name, put(pr.name)) for pr in found] or
                      [("(no presets for this engine)", lambda: None)], dismiss="before"))

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "A":
            choose()
            return True
        if ev.button == "X" and name:
            track.edit(index, merge=False, pattern=p, preset="")
            return True
        return False

    return Box(Text(f"SOUND  {name or 'as the knobs are'}", style="item.label"), style="item", focusable=True,
               focus_id="step:preset", on_button=on_button)


@component
def StepComponents(track, index: int, pattern: int | None = None):
    """A step's components, one row each: left/right change the value, X
    takes it off; the last row puts another on. Each says what it does."""
    app = use_app()
    p = track.pattern if pattern is None else pattern
    step = track.pattern_steps(p)[index]
    comps = use_watch(lambda: tuple(sorted(step.comps.items())))

    def row(name, value):
        lo, hi, _d, whole, what = COMPONENTS[name]

        def on_adjust(steps: int, fine: bool) -> None:
            move = (1 if steps > 0 else -1) if whole else steps * (0.01 if fine else 0.05)
            track.set_component(index, name, value + move, pattern=p)

        def on_button(ev) -> bool:
            if ev.kind == "press" and ev.button == "X":
                track.remove_component(index, name, pattern=p)
                return True
            return False

        text = str(int(value)) if whole else f"{value:+.2f}" if lo < 0 else f"{value:.2f}"
        if name == "jump":
            text = f"STEP {int(value)}"
        elif name == "pick":
            text = "ONE NOTE"
        return Column(ValueRow(name.upper(), (value - lo) / (hi - lo) if hi > lo else 1.0, text,
                               focusable=True, focus_id=f"comp:{name}", adjust="x", on_adjust=on_adjust,
                               on_button=on_button),
                      Text(what, style="caption"), key=name)

    def add():
        have = set(track.pattern_steps(p)[index].comps)

        def put(name):
            return lambda: track.set_component(index, name, pattern=p, merge=False)
        app.push(Menu("Add a step component", [(f"{n.upper()}  {COMPONENTS[n][4]}", put(n))
                                               for n in COMPONENTS if n not in have], dismiss="before"))

    adder = Box(Text("+  add a component", style="item.label item.label.folder"), style="item",
                focusable=True, focus_id="comp:add", on_button=lambda ev: (
                    ev.kind == "press" and ev.button == "A" and (add() or True)), key="add")
    return Column(*[row(n, v) for n, v in comps], adder, gap="sm")


@component
def SceneRow(cols: int = 8):
    """The sixteen scenes. A recalls one (each track on its next bar while
    playing), Y stores what plays now there, X clears it, SELECT adds it to
    the end of the song. Lit: the last recalled; marked: stored."""
    music = use_music()
    seq = music.sequencer
    stored, current = use_watch(lambda: (tuple(sc is not None for sc in seq.scenes), seq.scene))

    def cell(i: int):
        def on_button(ev) -> bool:
            if ev.kind != "press":
                return False
            if ev.button == "A":
                music.recall_scene(i)
            elif ev.button == "Y":
                music.store_scene(i)
            elif ev.button == "X" and stored[i]:
                music.clear_scene(i)
            elif ev.button == "SELECT" and stored[i]:
                music.add_scene_to_song(i)
            else:
                return False
            return True
        return Box(Text(f"{i + 1}" + ("*" if stored[i] else ""), style="step.label"),
                   style="step", active=current == i, focusable=True, focus_id=f"scene:{i}",
                   on_button=on_button, key=i)

    return Column(Text("SCENES", style="caption"), Grid(*[cell(i) for i in range(SCENES)], cols=cols), gap="sm")


_KEYS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@component
def TransposeView():
    """The transposer: KEY, SCALE, SHIFT, BARS a part, ON, then the
    progression, one cell a part: hold A and up/down to change a part's
    step, A on + to add one, X to take one out."""
    from ..sequencing.transpose import PROGRESSION_MAX, SCALE_NAMES
    music = use_music()
    tr = music.sequencer.transposer
    key, scale, shift, prog, bars, on, now = use_watch(lambda: (
        tr.key, tr.scale, tr.shift, tuple(tr.progression), tr.bars, tr.on,
        int(music.transport.position() // (4.0 * tr.bars)) % len(tr.progression)
        if music.playing and tr.progression else None))

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=lambda steps, fine: adjust(1 if steps > 0 else -1))

    knobs = Grid(
        knob("KEY", key / 11, _KEYS[key], lambda d: music.set_transpose(key=(key + d) % 12), "tr:key"),
        knob("SCALE", SCALE_NAMES.index(scale) / (len(SCALE_NAMES) - 1), scale,
             lambda d: music.set_transpose(scale=SCALE_NAMES[(SCALE_NAMES.index(scale) + d) % len(SCALE_NAMES)]),
             "tr:scale"),
        knob("SHIFT", (shift + 14) / 28, f"{shift:+d}", lambda d: music.set_transpose(shift=shift + d), "tr:shift"),
        knob("BARS", (bars - 1) / 7, str(bars), lambda d: music.set_transpose(bars=bars + d), "tr:bars"),
        knob("ON", 1.0 if on else 0.0, "ON" if on else "OFF", lambda d: music.set_transpose(on=d > 0), "tr:on"),
        cols=5)

    def cell(i: int):
        if i < len(prog):
            def on_adjust(steps: int, fine: bool) -> None:
                p = list(tr.progression)
                p[i] = max(-7, min(7, p[i] + (1 if steps > 0 else -1)))
                music.set_transpose(progression=p)

            def on_button(ev) -> bool:
                if ev.kind == "press" and ev.button == "X":
                    music.set_transpose(progression=[v for k, v in enumerate(tr.progression) if k != i])
                    return True
                return False
            return Box(Text(f"{prog[i]:+d}" if prog[i] else "0", style="step.label"),
                       style="step step.now" if now == i else "step", active=True, focusable=True,
                       focus_id=f"tr:part:{i}", adjust="hold", on_adjust=on_adjust, on_button=on_button, key=f"p{i}")
        if i == len(prog):
            return Box(Text("+", style="step.label"), style="step", focusable=True, focus_id="tr:add",
                       on_button=lambda ev: ev.kind == "press" and ev.button == "A" and (
                           music.set_transpose(progression=list(tr.progression) + [0]) or True), key=f"a{i}")
        return Box(Text("", style="step.label"), style="step", key=f"e{i}")

    return Column(knobs, Text("PROGRESSION: a step of the scale for each part", style="caption"),
                  Column(Grid(*[cell(i) for i in range(PROGRESSION_MAX)], cols=PROGRESSION_MAX), height=48),
                  gap="sm")



@component
def GenerateView(track):
    """Make a pattern for `track`: PULSES and ROTATE with A on EUCLID spreads
    hits over the track's steps; AMOUNT with A on NOTES, VELOCITY or RHYTHM
    rolls the dice on the steps there. Each is one undo step."""
    from ..sequencing.generate import dice_notes, dice_rhythm, dice_velocity, euclid, fill_euclid
    music = use_music()
    pulses, set_pulses = use_state(4)
    rotate, set_rotate = use_state(0)
    amount, set_amount = use_state(0.5)
    length = use_watch(lambda: track.length)
    pulses = min(pulses, length)

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=lambda steps, fine: adjust(1 if steps > 0 else -1))

    def button(label, action, fid):
        return Box(Text(label, style="step.label"), style="step", focusable=True, focus_id=fid,
                   on_button=lambda ev: ev.kind == "press" and ev.button == "A" and (action() or True), key=fid)

    preview = "".join("x" if h else "." for h in euclid(pulses, length, rotate))
    return Column(
        Grid(knob("PULSES", pulses / max(1, length), str(pulses),
                  lambda d: set_pulses(max(0, min(length, pulses + d))), "gen:pulses"),
             knob("ROTATE", rotate / max(1, length - 1), str(rotate),
                  lambda d: set_rotate((rotate + d) % max(1, length)), "gen:rotate"),
             knob("AMOUNT", amount, f"{int(amount * 100)}%",
                  lambda d: set_amount(round(max(0.05, min(1.0, amount + 0.05 * d)), 2)), "gen:amount"),
             cols=3),
        Text(preview, style="caption"),
        Column(Grid(button("EUCLID", lambda: fill_euclid(track, pulses, rotate=rotate), "gen:euclid"),
                    button("NOTES", lambda: dice_notes(track, music.sequencer.transposer, amount), "gen:notes"),
                    button("VELOCITY", lambda: dice_velocity(track, amount), "gen:velocity"),
                    button("RHYTHM", lambda: dice_rhythm(track, amount), "gen:rhythm"),
                    cols=4), height=48),
        gap="sm")


@component
def MidiTrackView(track):
    """A track for external gear: CHANNEL (OFF or 1-16), LOCAL (play the
    engine too), PROGRAM, and eight controller knobs (their numbers in
    track.cc_slots), each sent as it moves and recorded into steps while
    recording."""
    music = use_music()
    ch, local, prog, ccs = use_watch(lambda: (track.midi_channel, track.local, track.program,
                                              tuple(track.ccs.get(c, 0.0) for c in track.cc_slots)))

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=adjust)

    def set_channel(steps, fine):
        n = (ch or 0) + (1 if steps > 0 else -1)
        track.midi_channel = None if n <= 0 else min(16, n)

    def set_prog(steps, fine):
        n = (-1 if prog is None else prog) + (1 if abs(steps) == 1 else 8) * (1 if steps > 0 else -1)
        music.set_program(track, None if n < 0 else min(127, n))

    def cc_knob(i, cc):
        v = ccs[i]
        return knob(f"CC {cc}", v, str(int(round(v * 127))),
                    lambda steps, fine: music.set_cc(track, cc, v + (1 if fine else 4) * steps / 127.0 /
                                                     (5 if abs(steps) == 5 else 1)), f"midi:cc{i}")

    return Column(
        Grid(knob("CHANNEL", (ch or 0) / 16, str(ch) if ch else "OFF", set_channel, "midi:channel"),
             knob("LOCAL", 1.0 if local else 0.0, "ON" if local else "OFF",
                  lambda steps, fine: setattr(track, "local", steps > 0), "midi:local"),
             knob("PROGRAM", (prog or 0) / 127, "--" if prog is None else str(prog + 1), set_prog, "midi:program"),
             cols=3),
        Grid(*[cc_knob(i, cc) for i, cc in enumerate(track.cc_slots)], cols=8),
        gap="sm")


@component
def ChainRow(track):
    """A track's chain: the patterns it plays in turn outside song mode. A on
    "+" adds a link (the last one again); hold A + up/down changes a link's
    pattern; X removes one. The link playing is lit."""
    music = use_music()
    chain, link, playing = use_watch(lambda: (tuple(track.chain), track.link, music.playing))

    def cell(i: int):
        if i == len(chain):
            def add(ev) -> bool:
                if ev.button == "A" and ev.kind == "press":
                    music.set_chain(track, list(chain) + [chain[-1] if chain else track.pattern])
                    return True
                return False
            return Box(Text("+", style="step.label"), style="step", focusable=True, focus_id=f"chain:{track.name}:+",
                       on_button=add, key="+")

        def on_adjust(steps: int, fine: bool) -> None:
            c = list(track.chain)
            c[i] = max(0, min(PATTERNS - 1, c[i] + (1 if steps > 0 else -1)))
            music.set_chain(track, c)

        def on_button(ev) -> bool:
            if ev.button == "X" and ev.kind == "press":
                music.set_chain(track, [p for k, p in enumerate(track.chain) if k != i])
                return True
            return False
        now = playing and i == link
        return Box(Text(PATTERN_NAMES[chain[i]], style="step.label"), style="step step.now" if now else "step",
                   active=now, focusable=True, focus_id=f"chain:{track.name}:{i}", adjust="hold",
                   on_adjust=on_adjust, on_button=on_button, key=i)
    from ..sequencing.sequencer import CHAIN_MAX
    cells = [cell(i) for i in range(len(chain))] + ([cell(len(chain))] if len(chain) < CHAIN_MAX else [])
    return Column(Text(f"{track.name.upper()} CHAIN" + ("" if chain else ": just the pattern shown"),
                       style="caption"),
                  Column(Grid(*cells, cols=8), height=44 * ((len(cells) + 7) // 8)), gap="xs")
