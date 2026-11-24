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
        return tracks, parts, found[0] if found else None, c["part"], c["row"], seq.song_mode

    st = use_watch(state)
    tracks, parts, playing, part_c, row_c, song_mode = st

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
            return b in ("UP", "DOWN", "LEFT", "RIGHT", "X", "Y", "L2", "R2")
        if not parts:
            return False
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
            label = f"{i + 1}" + (f"x{p[2]}" if p[2] > 1 else "")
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
