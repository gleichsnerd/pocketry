"""TrackerView(): the tracks as columns of rows, edited from the d-pad — the
same steps the step grid shows, read top to bottom.

    00  C-4 C ARP4 │ --- . ---- │ D#2 F ----
    01  --- . ---- │ G-3 8 VIB3 │ --- . ----

Each track shows four fields: the note (dashes when the step is off), the
instrument (a preset of the track's engine for that step only, numbered in
hex; ".." for the track's own sound), the volume as one hex digit, and an
effect (a three-letter command and its value). Rows are numbered in hex. The
playing row is lit; under the grid, the field under the cursor in words.

    UP / DOWN            move between rows (L2 / R2: a page)
    LEFT / RIGHT         move between fields and tracks
    A                    on an empty note: write the last note used (heard, when stopped)
    hold A + UP / DOWN   note a semitone (with Y: an octave), instrument, volume, effect value
    hold A + LEFT/RIGHT  note an octave; on the effect, the next command
    X                    clear the field (a note: the step goes off)
    hold Y + LEFT/RIGHT  shift the track's pattern a step; hold Y + UP/DOWN: transpose it
    keys (REC on, stopped) step entry: a key played writes its note at the cursor, a row down
    SELECT               the track's groove: STRAIGHT, SHUFFLE, LILT ... (in its heading)
    hold Y + A           mark a block: the first row, then the last (copied)
    hold Y + X           paste the block at the cursor (on the cursor's track)
    hold Y + L2 / R2     the track's humanize, in tenths (its heading shows ±)
    hold Y + SELECT      the track's direction: forward, reverse (<<), ping-pong (<>), random (??)

Effects: ARP VIB SWP (the arp, vibrato and sweep components), RPT, BND, OCT
(repeat, bend, octave), CHN (chance, in tenths), DLY (played late, in
twentieths of the step), LEN (the gate, in eighths), HOP (carry on from row
N), EVR and FIL (every Nth time round; only the last of N, a fill), NOF
(rests during a fill), STR (strum, tenths), WND (wander N semitones), PCK
(one note of the chord), RND (loose, tenths) and FAD (repeats fading, tenths). A step with more
than one shows the first, marked with "+".

Built from public pieces only.
"""
from __future__ import annotations

import copy
import time

import pygame

from ...core import paint
from ...core.ui import (Box, Column, Draw, Text, component, use_effect, use_frame, use_ref, use_state, use_theme,
                        use_watch)
from ..sequencing.sequencer import COMPONENTS, DIRECTIONS, GROOVES
from .sequencing import use_music
from .views import use_audio

NAMES = ("C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-")
FIELDS = ("note", "inst", "vol", "fx")
NF = len(FIELDS)
# (shown, how it is stored, step per press, how it reads as two characters)
EFFECTS = (
    ("ARP", "arp"), ("VIB", "vibrato"), ("SWP", "sweep"), ("RPT", "repeat"), ("BND", "bend"), ("OCT", "octave"),
    ("CHN", "chance"), ("DLY", "offset"), ("LEN", "gate"),
    ("HOP", "jump"), ("EVR", "every"), ("FIL", "fill"), ("NOF", "nofill"), ("STR", "strum"), ("WND", "wander"),
    ("PCK", "pick"), ("RND", "loose"), ("FAD", "fade"),
)
TENTHS = ("vibrato", "strum", "loose", "fade")   # shown and stepped in tenths


def note_text(step) -> str:
    if not step.on or not step.notes:
        return "---"
    n = step.notes[0]
    return f"{NAMES[n % 12]}{n // 12 - 1}" if 0 <= n // 12 - 1 <= 9 else f"{n:03d}"


def effect_of(step):
    """(index into EFFECTS, value) of the first effect a step has, and how
    many it has."""
    found = []
    for i, (_tag, key) in enumerate(EFFECTS):
        if key in COMPONENTS and key in step.comps:
            found.append((i, step.comps[key]))
        elif key == "chance" and step.chance < 1.0:
            found.append((i, step.chance))
        elif key == "offset" and step.offset > 0:
            found.append((i, step.offset))
        elif key == "gate" and step.on and abs(step.gate - 0.5) > 1e-6:
            found.append((i, step.gate))
    return (found[0] if found else None), len(found)


def effect_text(step) -> str:
    got, count = effect_of(step)
    if got is None:
        return "----"
    i, v = got
    tag, key = EFFECTS[i]
    if key == "chance":
        n = round(v * 10)
    elif key == "offset":
        n = round(v * 20)
    elif key == "gate":
        n = round(v * 8)
    elif key in TENTHS:
        n = round(v * 10)
    else:
        n = int(v)
    digit = f"{n:X}" if 0 <= n <= 15 else ("+" if n > 15 else f"{abs(n) % 16:X}")
    if key in ("sweep", "bend", "octave", "strum") and n < 0:
        digit = f"{abs(n):X}"[-1]
        tag = tag[:2] + "-"
    return f"{tag}{digit}" + ("+" if count > 1 else " ")


@component
def TrackerView(tracks=None, visible: int = 3):
    """The tracks (default: every track) as columns, `visible` at a time."""
    music = use_music()
    audio = use_audio()
    seq = music.sequencer
    t = use_theme()

    def presets_of(tr) -> list:
        if not tr.slot:
            return []
        return [p.name for p in audio.presets.list(audio.engine.slot(tr.slot).module.id)]

    def inst_text(tr, step) -> str:
        if not step.on or not step.preset:
            return ".."
        names = presets_of(tr)
        return f"{names.index(step.preset) + 1:02X}" if step.preset in names else "??"
    names = tuple(x.name for x in (tracks or seq.tracks))
    cursor = use_ref(lambda: {"row": 0, "col": 0, "a": False, "y": False, "moved": False, "top": 0,
                              "shown": 16, "touched": -1e9})
    _tick, set_tick = use_state(0)

    def tracks_now():
        return [x for x in seq.tracks if x.name in names] if tracks is None else list(tracks)

    def bump():
        set_tick(lambda n: n + 1)

    def state():
        ts = tracks_now()
        c = cursor.current
        first = max(0, min(c["col"] // NF - visible + 1, len(ts) - visible)) if ts else 0
        first = min(first, c["col"] // NF)
        cols = ts[first:first + visible]
        rows = max((x.length for x in cols), default=16)
        now = tuple(seq.current_step(x) if music.playing else None for x in cols)
        shown = c["shown"]
        top = c["top"]
        follow = music.playing and time.monotonic() - c["touched"] > 2.0 and now and now[0] is not None
        if follow:   # playing and left alone: the rows follow the playhead
            top = now[0] - shown // 4
        elif c["row"] < top:
            top = c["row"]
        elif c["row"] >= top + shown:
            top = c["row"] - shown + 1
        top = max(0, min(top, max(0, rows - shown)))
        c["top"] = top
        # only the rows on screen: a 64-step pattern of four tracks is not read every frame
        cells = tuple(tuple((note_text(x.steps[i]), inst_text(x, x.steps[i]),
                             round(x.steps[i].velocity * 15) if x.steps[i].on else -1,
                             effect_text(x.steps[i])) if i < x.length else None
                            for i in range(top, min(rows, top + shown))) for x in cols)
        mark = c.get("mark")
        return (c["row"], c["col"], first, cells, now, tuple(x.name for x in cols),
                tuple((x.pattern, music.groove_name(x), x.direction, round(x.humanize, 2)) for x in cols), rows, top,
                mark, len(c.get("clip") or []))

    st = use_watch(state)
    heard = use_ref(list)   # keys played (any thread), written on the next frame
    glyphs = use_ref(dict)  # (text, colour) -> rendered: the same few dozen texts, every frame

    def text_img(font, text, color):
        key = (text, t.color(color), id(font))   # by the colour itself: a new theme gets new images
        img = glyphs.current.get(key)
        if img is None:
            if len(glyphs.current) > 2000:
                glyphs.current.clear()
            img = glyphs.current[key] = font.render(text, t.antialias, t.color(color))
        return img

    def listen():
        def took(note, velocity):
            if music.recording and not music.playing:
                heard.current.append((note, velocity))
        audio.note_listeners.append(took)
        return lambda: audio.note_listeners.remove(took) if took in audio.note_listeners else None
    use_effect(listen, ())

    def step_entry():
        if not heard.current:
            return
        got, heard.current[:] = list(heard.current), []
        tr, _i, _f = current()
        if tr is None:
            return
        c = cursor.current
        for note, velocity in got:
            i = c["row"]
            tr.edit(i, on=True, notes=[note], velocity=max(0.05, velocity), merge=False)
            tr.note = note
            c["row"] = min(tr.length - 1, i + 1)
        bump()
    use_frame(step_entry)

    def current():
        ts = tracks_now()
        if not ts:
            return None, 0, "note"
        c = cursor.current
        c["col"] = max(0, min(c["col"], NF * len(ts) - 1))
        tr = ts[c["col"] // NF]
        c["row"] = max(0, min(c["row"], tr.length - 1))
        return tr, c["row"], FIELDS[c["col"] % NF]

    def audition(tr, notes) -> None:
        """Play what was just written, briefly, unless the sequence is playing it anyway."""
        if music.playing or not tr.slot or not notes:
            return
        eng = audio.engine
        idx = eng.slot(tr.slot).index
        for n in notes:
            eng.note_on(n, 0.8, slot=idx)
            eng.note_off(n, slot=idx, when=eng.frames + eng.sample_rate // 5)

    def adjust(dx: int, dy: int) -> None:
        tr, i, field = current()
        if tr is None:
            return
        step = tr.steps[i]
        big = cursor.current["y"]
        if field == "note":
            notes = step.notes or [tr.note]
            shift = dy * (12 if big else 1) + dx * 12
            notes = [max(0, min(127, n + shift)) for n in notes]
            tr.edit(i, on=True, notes=notes)
            tr.note = notes[0]
            audition(tr, notes)
        elif field == "inst":
            names = presets_of(tr)
            if step.on and names:
                k = names.index(step.preset) + 1 if step.preset in names else 0
                k = (k + (dy or dx)) % (len(names) + 1)
                music.set_step_preset(tr, i, names[k - 1] if k else "")
        elif field == "vol":
            if step.on:
                tr.edit(i, velocity=max(1 / 15, min(1.0, step.velocity + (dy + 4 * dx) / 15)))
        else:
            if not step.on:
                return
            got, _n = effect_of(step)
            if dx or got is None:   # another command (or the first)
                k = 0 if got is None else (got[0] + (dx or 1)) % len(EFFECTS)
                if got is not None:
                    remove(tr, i, EFFECTS[got[0]][1])
                put(tr, i, EFFECTS[k][1], None)
                return
            key = EFFECTS[got[0]][1]
            if key in COMPONENTS:
                lo, hi, _d, whole, _w = COMPONENTS[key]
                stepv = 1 if whole else (0.1 if key in TENTHS else 0.05)
                put(tr, i, key, round(max(lo, min(hi, got[1] + dy * stepv)), 4))
            elif key == "chance":
                tr.edit(i, chance=max(0.0, min(1.0, step.chance + 0.1 * dy)))
            elif key == "offset":
                tr.edit(i, offset=max(0.05, min(0.45, step.offset + 0.05 * dy)))
            elif key == "gate":
                tr.edit(i, gate=max(0.125, min(8.0, step.gate + 0.125 * dy)))

    def put(tr, i, key, value):
        if key in COMPONENTS:
            tr.set_component(i, key, value)
        elif key == "chance":
            tr.edit(i, chance=0.5 if value is None else value)
        elif key == "offset":
            tr.edit(i, offset=0.25 if value is None else value)
        elif key == "gate":
            tr.edit(i, gate=1.0 if value is None else value)

    def remove(tr, i, key):
        if key in COMPONENTS:
            tr.remove_component(i, key)
        elif key == "chance":
            tr.edit(i, chance=1.0)
        elif key == "offset":
            tr.edit(i, offset=0.0)
        elif key == "gate":
            tr.edit(i, gate=0.5)

    def clear_field() -> None:
        tr, i, field = current()
        if tr is None:
            return
        step = tr.steps[i]
        if field == "note":
            if step.on:
                tr.clear(i)
        elif field == "inst":
            if step.preset:
                music.set_step_preset(tr, i, "")
        elif field == "vol":
            if step.on:
                tr.edit(i, velocity=0.8)
        else:
            got, _n = effect_of(step)
            if got is not None:
                remove(tr, i, EFFECTS[got[0]][1])

    def on_button(ev) -> bool:
        c = cursor.current
        b, kind = ev.button, ev.kind
        if b == "A" and kind == "press" and c["y"]:   # a block: its first row, then its last
            tr, i, _f = current()
            if tr is not None:
                mark = c.get("mark")
                if mark is None or mark[0] != tr.name:
                    c["mark"] = (tr.name, i)
                else:
                    lo, hi = sorted((mark[1], i))
                    c["clip"] = [copy.deepcopy(tr.steps[k]) for k in range(lo, hi + 1)]
                    c["mark"] = None
            c["a"], c["moved"] = True, True
            bump()
            return True
        if b == "X" and kind == "press" and c["y"]:
            tr, i, _f = current()
            clip = c.get("clip")
            if tr is not None and clip:
                tr.paste(i, clip)
            bump()
            return True
        if b in ("A", "Y"):
            if kind == "press":
                c["a" if b == "A" else "y"] = True
                c["moved"] = False
            elif kind == "release":
                c["a" if b == "A" else "y"] = False
                if b == "A" and not c["moved"]:
                    tr, i, field = current()
                    if tr is not None and field == "note" and not tr.steps[i].on:
                        tr.edit(i, on=True, notes=[tr.note], velocity=0.8, merge=False)
                        audition(tr, [tr.note])
                    elif tr is not None and field == "fx" and tr.steps[i].on and effect_of(tr.steps[i])[0] is None:
                        adjust(0, 0)
            bump()
            return True
        if kind == "release":
            return b in ("UP", "DOWN", "LEFT", "RIGHT", "X", "L2", "R2")
        if b in ("UP", "DOWN", "LEFT", "RIGHT"):
            dx = {"LEFT": -1, "RIGHT": 1}.get(b, 0)
            dy = {"UP": 1, "DOWN": -1}.get(b, 0)
            if c["a"]:
                c["moved"] = True
                adjust(dx, dy)
            elif c["y"]:
                tr, _i, _f = current()
                if tr is not None:
                    if dx:
                        tr.shift(dx)
                    else:
                        tr.transpose(dy)
            else:
                ts = tracks_now()
                c["touched"] = time.monotonic()
                c["col"] = max(0, min(NF * max(1, len(ts)) - 1, c["col"] + dx))
                c["row"] = max(0, c["row"] - dy)
                current()
            bump()
            return True
        if b in ("L2", "R2") and kind == "press" and c["y"]:
            tr, _i, _f = current()
            if tr is not None:
                music.set_humanize(tr, round(tr.humanize + (0.1 if b == "R2" else -0.1), 2))
            bump()
            return True
        if b in ("L2", "R2") and kind == "press":
            c["touched"] = time.monotonic()
            c["row"] = max(0, c["row"] + (16 if b == "R2" else -16))
            current()
            bump()
            return True
        if b == "SELECT" and kind == "press" and c["y"]:
            tr, _i, _f = current()
            if tr is not None:
                music.set_direction(tr, DIRECTIONS[(DIRECTIONS.index(tr.direction) + 1) % len(DIRECTIONS)])
            bump()
            return True
        if b == "SELECT" and kind == "press":
            tr, _i, _f = current()
            if tr is not None:
                order = list(GROOVES)
                now_name = music.groove_name(tr)
                k = order.index(now_name) + 1 if now_name in order else 0
                music.set_groove(tr, order[k % len(order)])
            bump()
            return True
        if b == "X" and kind == "press":
            clear_field()
            bump()
            return True
        return False

    row_c, col_c, first, cells, now, shown, patterns, rows, top, mark, clip_len = st

    def painter(surf, rect, states) -> None:
        font = t.font("xs")
        lh = font.get_height() + 1
        cw = font.size("0")[0]
        x0 = rect.left + 4
        head = lh + 2
        pygame.draw.rect(surf, t.color("bg"), rect)
        body_rows = max(1, (rect.height - head) // lh)
        if cursor.current["shown"] != body_rows:   # the first frame learns how many fit: read again next one
            cursor.current["shown"] = body_rows
            bump()
        num_w = 3 * cw
        col_w = (rect.width - 8 - num_w) // max(1, len(shown))
        for k, name in enumerate(shown):
            cx = x0 + num_w + k * col_w
            pat, groove, way, loose = patterns[k]
            arrow = {"FORWARD": "", "REVERSE": " <<", "PINGPONG": " <>", "RANDOM": " ??"}[way]
            label = f"{name.upper()[:8]} {'ABCDEFGH'[pat]}{arrow}" + ("" if groove == "STRAIGHT" else f" ~{groove}") + (f" ±{round(loose * 100)}" if loose else "")
            paint.label(surf, label, (cx + 4, rect.top, col_w - 8, lh), "xs",
                        "accent" if col_c // NF == first + k else "muted")
        for r in range(body_rows):
            i = top + r
            if i >= rows:
                break
            y = rect.top + head + r * lh
            playing = any(n == i for n in now)
            if playing:
                pygame.draw.rect(surf, t.color("track"), (rect.left, y, rect.width, lh))
            if i == row_c:
                pygame.draw.rect(surf, t.color("surface"), (rect.left, y, rect.width, lh))
                if playing:
                    pygame.draw.rect(surf, t.color("track"), (rect.left, y, rect.width, lh))
            if mark is not None and mark[0] in shown:   # the block being marked: from its first row to the cursor
                lo, hi = sorted((mark[1], row_c))
                if lo <= i <= hi:
                    k = shown.index(mark[0])
                    pygame.draw.rect(surf, t.color("accent_alt"), (x0 + num_w + k * col_w, y, 3, lh))
            num = text_img(font, f"{i:02X}", "accent" if i % 4 == 0 else "muted")
            surf.blit(num, (x0, y))
            for k, col in enumerate(cells):
                cx = x0 + num_w + k * col_w
                pygame.draw.line(surf, t.color("track"), (cx, y), (cx, y + lh - 1))
                cell = col[i - top] if 0 <= i - top < len(col) else None
                if cell is None:
                    continue
                note, inst, vol, fx = cell
                parts = (note, inst, "." if vol < 0 else f"{vol:X}", fx)
                lit = (note != "---", inst != "..", vol >= 0, fx != "----")
                px = cx + 5
                for f, text in enumerate(parts):
                    here = i == row_c and col_c == NF * (first + k) + f
                    color = "accent_alt" if f == 1 and lit[1] else "text" if lit[f] else "muted"
                    img = text_img(font, text, "on_accent" if here else color)
                    if here:
                        pygame.draw.rect(surf, t.color("accent"), (px - 2, y, img.get_width() + 4, lh),
                                         border_radius=t.radius("sm"))
                    surf.blit(img, (px, y))
                    px += img.get_width() + cw * 3 // 4
    tr, i, field = current()
    hint = "no tracks"
    if tr:
        step = tr.steps[i]
        what = {"note": note_text(step), "inst": step.preset or "the track's own sound",
                "vol": f"velocity {round(step.velocity * 100)}%" if step.on else "",
                "fx": ""}[field]
        if field == "fx":
            got, _n = effect_of(step)
            what = COMPONENTS[EFFECTS[got[0]][1]][4] if got and EFFECTS[got[0]][1] in COMPONENTS else \
                {"chance": "chance it plays", "offset": "played late", "gate": "how long it holds"}.get(
                    EFFECTS[got[0]][1], "") if got else "no effect: A adds one"
        hint = f"{tr.name.upper()} {i:02X} {field.upper()}  {what}"
        if mark is not None:
            hint = f"BLOCK from {mark[1]:02X}: Y+A on its last row"
        elif clip_len:
            hint += f"   [{clip_len} rows: Y+X pastes]"
        hint = hint if len(hint) <= 64 else hint[:63] + "…"
    return Column(Box(Draw(painter, watch=lambda: st, flex=1), flex=1, focusable=True, focus_id="tracker",
                      on_button=on_button),
                  Text(hint, style="caption"), gap="xs", flex=1)
