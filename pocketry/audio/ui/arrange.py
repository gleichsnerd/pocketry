"""SongTimeline(): the song laid out in time — a row per track, a block per
song part as wide as the part is long, each block showing the pattern that
track plays there (dim where it is muted). The part playing is marked.

    LEFT / RIGHT          move between parts        UP / DOWN   between tracks
    hold A + UP / DOWN    that track's pattern in that part
    A                     mute / unmute that track in that part
    hold A + LEFT/RIGHT   move the part earlier / later
    Y                     copy the part (the copy goes after it)
    X                     remove the part
    L2 / R2               fewer / more repeats of the part
    B                     play from that part, on the next bar (hold A: when this part ends)

Built from public pieces only.
"""
from __future__ import annotations

import pygame

from ...core import paint
from ...core.ui import Box, Column, Draw, Text, component, use_ref, use_state, use_theme, use_watch
from ..sequencing.sequencer import PATTERN_NAMES
from .sequencing import use_music


@component
def SongTimeline():
    music = use_music()
    seq = music.sequencer
    t = use_theme()
    cur = use_ref(lambda: {"part": 0, "row": 0, "a": False, "moved": False})
    _n, set_n = use_state(0)

    def state():
        tracks = tuple(x.name for x in seq.tracks)
        parts = tuple((tuple(sorted(e.patterns.items())), tuple(sorted(e.mutes.items())), e.repeats,
                       round(seq.entry_beats(e), 3)) for e in seq.song)
        found = seq.entry_at(music.transport.position()) if music.playing and seq.song_mode else None
        c = cur.current
        c["part"] = max(0, min(c["part"], len(parts) - 1))
        c["row"] = max(0, min(c["row"], len(tracks) - 1))
        return tracks, parts, found[0] if found else None, c["part"], c["row"], seq.song_mode, seq.pending_jump

    st = use_watch(state)
    tracks, parts, playing, part_c, row_c, song_mode, queued = st

    def bump():
        set_n(lambda n: n + 1)

    def on_button(ev) -> bool:
        c = cur.current
        b, kind = ev.button, ev.kind
        if b == "A":
            if kind == "press":
                c["a"], c["moved"] = True, False
            elif kind == "release":
                c["a"] = False
                if not c["moved"] and parts and tracks:
                    name = tracks[c["row"]]
                    e = seq.song[c["part"]]
                    music.set_entry_mute(c["part"], name, not e.mutes.get(name, False))
            bump()
            return True
        if kind != "press":
            return b in ("UP", "DOWN", "LEFT", "RIGHT", "X", "Y", "L2", "R2", "B")
        if not parts:
            return False
        if b == "B":
            c["moved"] = c["moved"] or c["a"]
            music.jump_to_part(c["part"], "part" if c["a"] else "bar")
            bump()
            return True
        if b in ("UP", "DOWN", "LEFT", "RIGHT"):
            if c["a"]:
                c["moved"] = True
                if b in ("UP", "DOWN") and tracks:
                    name = tracks[c["row"]]
                    tr = seq.track(name)
                    now = seq.song[c["part"]].patterns.get(name, tr.pattern)
                    music.set_entry_pattern(c["part"], name, now + (1 if b == "UP" else -1))
                else:
                    to = c["part"] + (1 if b == "RIGHT" else -1)
                    if 0 <= to < len(parts):
                        music.move_entry(c["part"], to)
                        c["part"] = to
            else:
                c["part"] += {"LEFT": -1, "RIGHT": 1}.get(b, 0)
                c["row"] += {"UP": -1, "DOWN": 1}.get(b, 0)
            bump()
            return True
        if b == "Y":
            music.duplicate_entry(c["part"])
            c["part"] += 1
        elif b == "X":
            music.remove_entry(c["part"])
        elif b in ("L2", "R2"):
            music.set_repeats(c["part"], seq.song[c["part"]].repeats + (1 if b == "R2" else -1))
        else:
            return False
        bump()
        return True

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("bg"), rect)
        font = t.font("xs")
        if not parts or not tracks:
            paint.label(surf, "no song yet: add parts from SONG or with scenes", rect, "sm", "muted", align="center")
            return
        name_w = 64
        head = font.get_height() + 4
        row_h = max(14, min(36, (rect.height - head) // max(1, len(tracks))))
        total = sum(p[3] for p in parts) or 1.0
        width = rect.width - name_w - 4
        xs, x = [], float(rect.left + name_w)
        for p in parts:
            w = max(18.0, width * p[3] / total)
            xs.append((x, w))
            x += w
        scale = width / max(1.0, x - rect.left - name_w)   # minimum widths may overflow: squeeze back
        xs = [(rect.left + name_w + (a - rect.left - name_w) * scale, w * scale) for a, w in xs]
        for i, ((bx, bw), p) in enumerate(zip(xs, parts)):
            lit = i == playing
            label = f"{i + 1}" + (f"x{p[2]}" if p[2] > 1 else "") + (" >" if i == queued else "")
            paint.label(surf, label, (int(bx) + 2, rect.top, int(bw) - 2, head), "xs",
                        "accent" if i == part_c else "text" if lit else "muted")
            if lit:
                pygame.draw.rect(surf, t.color("accent_alt"), (int(bx), rect.top + head - 3, int(bw) - 2, 2))
        for r, name in enumerate(tracks):
            y = rect.top + head + r * row_h
            paint.label(surf, name.upper()[:7], (rect.left, y, name_w - 4, row_h), "xs",
                        "accent" if r == row_c else "muted")
            for i, ((bx, bw), p) in enumerate(zip(xs, parts)):
                pats, mutes = dict(p[0]), dict(p[1])
                muted = mutes.get(name, False)
                box = pygame.Rect(int(bx), y + 1, max(4, int(bw) - 2), row_h - 2)
                color = "track" if muted else ("accent_alt" if i == playing else "surface")
                pygame.draw.rect(surf, t.color(color), box, border_radius=t.radius("sm"))
                if i == part_c and r == row_c:
                    pygame.draw.rect(surf, t.color("accent"), box, 2, border_radius=t.radius("sm"))
                pat = pats.get(name)
                text = "-" if muted else (PATTERN_NAMES[pat] if pat is not None else "·")
                paint.label(surf, text, box, "xs", "on_accent" if i == playing and not muted else
                            "muted" if muted else "text", align="center")

    total_beats = sum(p[3] for p in parts)
    hint = (f"{len(parts)} parts, {total_beats / 4:g} bars" + ("" if song_mode else "   (song mode is off)")
            if parts else "")
    return Column(Box(Draw(painter, watch=lambda: st, flex=1), flex=1, focusable=True, focus_id="timeline",
                      on_button=on_button),
                  Text(hint, style="caption"), gap="xs", flex=1)


@component
def LockLane(track, pid: str, height: int = 120):
    """One control's value on every step of a track's pattern, as bars: a
    lane to draw a filter sweep or a pan dance by hand. A bar is the step's
    lock; a step without one shows the knob's value, dimmed.

        LEFT / RIGHT        move between steps (16 shown; the lane scrolls)
        hold A + UP / DOWN  raise / lower the lock (with Y: finely)
        A                   lock the step at the knob's value (or the last one drawn)
        X                   take the lock away
        hold A + LEFT/RIGHT carry the value along: draw a ramp step by step

    Built from public pieces only."""
    from .views import use_audio
    audio = use_audio()
    music = use_music()
    t = use_theme()
    if pid not in audio.params:
        return Text(f"no control {pid}", style="note")
    param = audio.params[pid]
    cur = use_ref(lambda: {"i": 0, "a": False, "y": False, "moved": False, "last": None})
    _n, set_n = use_state(0)

    def state():
        steps = track.steps[:track.length]
        vals = tuple(round(param.norm_of(s.locks[pid]), 3) if pid in s.locks else None for s in steps)
        now = music.sequencer.current_step(track) if music.playing else None
        return vals, round(param.norm(), 3), now, cur.current["i"], track.length

    st = use_watch(state)
    vals, knob, now, at, length = st

    def bump():
        set_n(lambda n: n + 1)

    def live(i: int):
        """A step's lock now (not as last drawn: several presses can come between frames)."""
        lk = track.steps[i].locks
        return param.norm_of(lk[pid]) if pid in lk else None

    def put(i: int, n: float | None) -> None:
        steps = track.steps
        locks = {k: v for k, v in steps[i].locks.items() if k != pid}
        if n is not None:
            locks[pid] = param.from_norm(n)
            cur.current["last"] = n
        track.edit(i, locks=locks, merge=n is not None)

    def on_button(ev) -> bool:
        c = cur.current
        b, kind = ev.button, ev.kind
        i = max(0, min(track.length - 1, c["i"]))
        if b == "A":
            if kind == "press":
                c["a"], c["moved"] = True, False
            elif kind == "release":
                c["a"] = False
                if not c["moved"] and live(i) is None:
                    put(i, c["last"] if c["last"] is not None else param.norm())
            bump()
            return True
        if b == "Y":
            c["y"] = kind == "press"
            return True
        if kind == "release":
            return b in ("UP", "DOWN", "LEFT", "RIGHT", "X")
        if b in ("UP", "DOWN") and c["a"]:
            c["moved"] = True
            now = live(i)
            base = now if now is not None else param.norm()
            put(i, max(0.0, min(1.0, base + (1 if b == "UP" else -1) * (0.01 if c["y"] else 0.05))))
        elif b in ("LEFT", "RIGHT"):
            to = max(0, min(track.length - 1, i + (1 if b == "RIGHT" else -1)))
            if c["a"]:   # carry the value along
                c["moved"] = True
                now = live(i)
                put(to, now if now is not None else param.norm())
            c["i"] = to
        elif b == "X":
            put(i, None)
        else:
            return False
        bump()
        return True

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("bg"), rect)
        shown = 16
        first = max(0, min(at - shown // 2, length - shown)) if length > shown else 0
        w = rect.width / shown
        for k in range(min(shown, length - first)):
            i = first + k
            x = rect.left + int(k * w)
            bw = max(2, int(w) - 3)
            pygame.draw.rect(surf, t.color("surface"), (x, rect.top, bw, rect.height), border_radius=t.radius("sm"))
            v = vals[i]
            h = int((v if v is not None else knob) * (rect.height - 4))
            color = "accent_alt" if v is not None else "track"
            if i == now:
                color = "text"
            pygame.draw.rect(surf, t.color(color), (x, rect.bottom - 2 - h, bw, h), border_radius=t.radius("sm"))
            if i == at:
                pygame.draw.rect(surf, t.color("accent"), (x, rect.top, bw, rect.height), 2, border_radius=t.radius("sm"))
            if i % 4 == 0:
                paint.label(surf, str(i + 1), (x, rect.top + 2, bw, 14), "xs", "muted", align="center")

    i = max(0, min(length - 1, at))
    shown_v = vals[i] if i < len(vals) and vals[i] is not None else None
    text = param.text_of(param.from_norm(shown_v)) if shown_v is not None else f"{param.text_of(param.value)} (the knob)"
    label = param.spec.label
    return Column(Text(f"{track.name.upper()} · {pid.split('.')[0].upper()} {label} · STEP {i + 1}: {text}",
                       style="caption"),
                  Box(Draw(painter, watch=lambda: st, height=height), focusable=True, focus_id=f"lane:{track.name}",
                      on_button=on_button),
                  gap="xs")


@component
def SessionGrid():
    """Live: a row per track, a column per pattern (A-H). A on a cell plays
    that pattern from the track's next bar (at once when stopped); A on a
    track's name mutes or unmutes it; A on a column's letter sends every
    track to that pattern. Lit: playing; outlined: cued; dim: empty.
    Built from public pieces only."""
    music = use_music()
    seq = music.sequencer
    t = use_theme()
    cur = use_ref(lambda: {"r": 0, "c": 0})
    _n, set_n = use_state(0)

    def state():
        rows = []
        for tr in seq.tracks:
            playing = seq.locate(tr, int(music.transport.position() // tr.rate))[0] if music.playing else tr.pattern
            rows.append((tr.name, tuple(tr.pattern_used(p) for p in range(len(PATTERN_NAMES))), playing, tr.cued,
                         tr.mute))
        c = cur.current
        c["r"] = max(-1, min(c["r"], len(rows) - 1))
        c["c"] = max(-1, min(c["c"], len(PATTERN_NAMES) - 1))
        return tuple(rows), c["r"], c["c"], music.playing

    st = use_watch(state)
    rows, r_c, c_c, playing = st

    def launch(tr, p):
        if music.playing and not seq.song_mode:
            tr.cue(p)
        else:
            tr.select(p)

    def on_button(ev) -> bool:
        c = cur.current
        if ev.kind != "press":
            return ev.button in ("A", "UP", "DOWN", "LEFT", "RIGHT")
        b = ev.button
        if b in ("UP", "DOWN", "LEFT", "RIGHT"):
            c["r"] += {"UP": -1, "DOWN": 1}.get(b, 0)
            c["c"] += {"LEFT": -1, "RIGHT": 1}.get(b, 0)
        elif b == "A":
            tracks = seq.tracks
            if c["r"] < 0 and c["c"] >= 0:            # a column's letter: every track there
                for tr in tracks:
                    launch(tr, c["c"])
            elif c["r"] >= 0 and c["c"] < 0:          # a track's name: mute
                tracks[c["r"]].mute = not tracks[c["r"]].mute
            elif c["r"] >= 0:
                launch(tracks[c["r"]], c["c"])
        else:
            return False
        set_n(lambda n: n + 1)
        return True

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("bg"), rect)
        if not rows:
            paint.label(surf, "no tracks", rect, "sm", "muted", align="center")
            return
        name_w, head = 70, 22
        cols = len(PATTERN_NAMES)
        cw = (rect.width - name_w) / cols
        rh = max(18, min(42, (rect.height - head) // len(rows)))
        for p in range(cols):
            x = rect.left + name_w + int(p * cw)
            box = pygame.Rect(x + 1, rect.top, int(cw) - 2, head - 2)
            if r_c < 0 and c_c == p:
                pygame.draw.rect(surf, t.color("accent"), box, 2, border_radius=t.radius("sm"))
            paint.label(surf, PATTERN_NAMES[p], box, "xs", "text", align="center")
        for r, (name, used, now, cued, muted) in enumerate(rows):
            y = rect.top + head + r * rh
            nb = pygame.Rect(rect.left, y + 1, name_w - 4, rh - 2)
            pygame.draw.rect(surf, t.color("track" if muted else "surface"), nb, border_radius=t.radius("sm"))
            if r == r_c and c_c < 0:
                pygame.draw.rect(surf, t.color("accent"), nb, 2, border_radius=t.radius("sm"))
            paint.label(surf, ("M " if muted else "") + name.upper()[:7], nb, "xs", "muted" if muted else "text",
                        align="center")
            for p in range(cols):
                box = pygame.Rect(rect.left + name_w + int(p * cw) + 1, y + 1, int(cw) - 2, rh - 2)
                lit = p == now
                color = "accent_alt" if lit else ("track" if used[p] else "bg")
                pygame.draw.rect(surf, t.color(color), box, border_radius=t.radius("sm"))
                if not used[p] and not lit:
                    pygame.draw.rect(surf, t.color("surface"), box, 1, border_radius=t.radius("sm"))
                if cued == p:
                    pygame.draw.rect(surf, t.color("accent_alt"), box.inflate(-6, -6), 2, border_radius=t.radius("sm"))
                if r == r_c and p == c_c:
                    pygame.draw.rect(surf, t.color("accent"), box, 2, border_radius=t.radius("sm"))

    return Column(Box(Draw(painter, watch=lambda: st, flex=1), flex=1, focusable=True, focus_id="session",
                      on_button=on_button),
                  Text("A: play a pattern from the next bar · on a name: mute · on a letter: every track",
                       style="caption"), gap="xs", flex=1)
