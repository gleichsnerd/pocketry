# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 River Gleichsner and the Prismo contributors
"""Prismo -- sounds and whole songs in your hands, on Prismo's engines: a tracker's
grid under your thumbs, four dials under the sticks, and a mixer, Prismo's
Studio and Prismo's drums behind them.

    L1 R1    the pages: Song, Grid, Notes, Sound, Mix
    sticks   the four dials along the bottom, whatever page it is
    START    play the part you're in, round and round; on Song, the song from here
    SELECT   held, the other half of the buttons (MENU, "What the buttons do")
    MENU     sounds, songs, key, a WAV, a set to open in Prismo on a computer

    python3 examples/prismo/main.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pygame  # noqa: E402

import kits  # noqa: E402
import pictures  # noqa: E402
import prismo_set  # noqa: E402
import starter  # noqa: E402
from desk import CLOSE, GRID, MIX, NOTES, PAGES, SONG, SOUND, VIEWS, WINDOW, Desk, letter  # noqa: E402
from pictures import GREY, WHITE, dim  # noqa: E402
from player import SCALES  # noqa: E402

from pocketry.audio.host.mixer import fader_position  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import (Column, Draw, List, Screen, TextEntry, component, use_app, use_state, use_theme,  # noqa: E402
                              use_watch)

HAND = ("LEFT", "DOWN", "UP", "RIGHT", "Y", "B", "X", "A")      # lowest note first
GLYPHS = {"LEFT": "<", "DOWN": "v", "UP": "^", "RIGHT": ">"}
MOVES = {"LEFT": (-1, 0), "RIGHT": (1, 0), "UP": (0, -1), "DOWN": (0, 1)}
SOFT = (190, 196, 212)
PAGE_TINT = {SONG: (0xff, 0xe6, 0x00), GRID: (0x19, 0xe8, 0xff), CLOSE: (0x2b, 0xff, 0x9a), SOUND: (0xa6, 0x6b, 0xff),
             MIX: (0xff, 0x2d, 0x78)}


# ---- drawing ------------------------------------------------------------------------------------------
_words: dict = {}


def words(surf, font, text, x, y, c, side=1):
    """`say`, remembering what it has drawn: the grids say the same few hundred things over and over."""
    key = (id(font), text, c)
    t = _words.get(key)
    if t is None:
        if len(_words) > 1500:
            _words.clear()
        t = _words[key] = font.render(text, True, c)
    surf.blit(t, (x if side > 0 else x - t.get_width() if side < 0 else x - t.get_width() // 2, y - t.get_height() // 2))


def cell_text(voice, hits) -> str:
    if voice.drums:
        return " ".join(kits.SHORT[n] for n, _s in hits[:3])
    notes = sorted(hits[0][1].notes)
    return f"{NOTES[notes[0] % 12]}{notes[0] // 12 - 1}" + (f" +{len(notes) - 1}" if len(notes) > 1 else "")


@component
def Top(d):
    t = use_theme()

    def watch():
        return d.version, d.music.playing, d.now_part

    def painter(surf, r, states):
        light, small, c = t.font("lg", "light"), t.font("xs"), PAGE_TINT[d.page]
        if d.page == SONG:
            title, under = d.app.project_name, f"{len(d.seq.song)} part{'s' * (len(d.seq.song) > 1)}   {d.seq.song_beats() * 60 / d.music.transport.bpm:.0f} s"
        elif d.page == MIX and d.col == 7:
            title, under = "All of it", "echo, room and glue"
        else:
            v = d.voice
            title = v.name + (" *" if v.edited else "")
            under = f"track {v.i + 1}   part {d.part + 1}   pattern {letter(d.pattern_of(v))}" + \
                ("   silent here" if d.muted(v) else "")
            if d.page in (GRID, CLOSE) and v.length > WINDOW:
                win = d.row // WINDOW * WINDOW
                under += f"   steps {win + 1}-{min(v.length, win + WINDOW)} of {v.length}"
            if d.page == SOUND:
                k = d.kind()
                under = f"track {v.i + 1}   {'Drums' if v.drums else v.group}   {k}"
        clip = surf.get_clip()
        surf.set_clip(pygame.Rect(r.x, r.y - 4, int(r.w * .64), r.h + 4).clip(clip))
        words(surf, light, title, r.x, r.y + 9, WHITE if d.page in (SONG, MIX) and d.col != 7 else d.tint())
        surf.set_clip(clip)
        words(surf, small, under, r.x, r.bottom - 6, GREY)
        name = d.view if d.page == SOUND and not d.voice.drums else d.page
        words(surf, t.font("md"), name, r.right, r.y + 9, c, -1)
        for i, page in enumerate(PAGES):
            x, on = r.right - (len(PAGES) - i) * 19 + 3, page == d.page
            pygame.draw.line(surf, PAGE_TINT[page] if on else dim(GREY, .45), (x, r.bottom - 6), (x + 15, r.bottom - 6), 3 if on else 1)
    return Draw(painter, watch=watch, height=40)


def draw_song(d, surf, r, t):
    small, mid = t.font("xs"), t.font("md")
    x0, w, h = r.x + 44, (r.w - 44) / 7, 26
    for v in d.voices:
        x = x0 + v.i * w
        words(surf, small, short(v.name, 9), x + 2, r.y + 7, v.tint if v.i == d.col else dim(v.tint, .6))
    many = (r.h - 16) // h
    first = max(0, min(d.part - many // 2, len(d.seq.song) - many))
    now = d.now_part
    for k in range(first, min(len(d.seq.song), first + many)):
        e, y = d.seq.song[k], r.y + 16 + (k - first) * h
        here = k == d.part
        if k == now:
            pygame.draw.rect(surf, dim(PAGE_TINT[SONG], .22), (r.x, y, r.w, h - 3))
        words(surf, mid, str(k + 1), r.x + 20, y + 11, WHITE if here else GREY, -1)
        if e.repeats > 1:
            words(surf, small, f"x{e.repeats}", r.x + 23, y + 12, PAGE_TINT[SONG] if here else dim(PAGE_TINT[SONG], .6))
        for v in d.voices:
            p, x = d.pattern_of(v, k), x0 + v.i * w
            quiet, used = d.muted(v, k), v.used(p)
            box = pygame.Rect(x, y, w - 4, h - 3)
            if used and not quiet:
                pygame.draw.rect(surf, dim(v.tint, .13 if k != now else .3), box)
            c = dim(GREY, .5) if quiet or not used else v.tint
            words(surf, mid, letter(p), x + 6, y + 11, c)
            n = v.lanes[0].pattern_length(p)
            if used:                                   # the shape of what's in it
                wide = (w - 30) / 16
                for i, high in enumerate(d.shape(v, p)):
                    if high:
                        pygame.draw.rect(surf, dim(c, .8), (x + 22 + i * wide, y + 19 - high * 14, max(1, wide - 1), 2 + (0 if v.drums else 1)))
            if n % 16:                                 # an odd length is worth knowing about
                words(surf, small, str(n), box.right - 2, y + 5, dim(c, .7), -1)
            if quiet:
                pygame.draw.line(surf, dim(GREY, .7), (x + 22, y + 12), (box.right - 4, y + 12))
            if here and v.i == d.col:
                pygame.draw.rect(surf, WHITE, box, 1)
    if first + many < len(d.seq.song):
        words(surf, small, f"{len(d.seq.song) - first - many} more", r.right, r.bottom - 2, GREY, -1)


def short(name: str, n: int) -> str:
    return name if len(name) <= n else name[:n - 1].rstrip() + "."


def draw_grid(d, surf, r, t):
    small, mono = t.font("xs"), t.font("sm", "mono")
    x0, w = r.x + 24, (r.w - 24) / 7
    top, h = r.y + 16, (r.h - 16) / WINDOW
    win = d.row // WINDOW * WINDOW
    sel = set(d.rows()) if d.mark is not None else ()
    for i in range(WINDOW):
        y = top + i * h
        if i % 4 == 0:
            pygame.draw.rect(surf, (12, 14, 23), (r.x, y, r.w, h - 1))
        words(surf, small, str(win + i + 1), x0 - 6, y + h / 2, SOFT if win + i == d.row else dim(GREY, .75 if i % 4 == 0 else .45), -1)
    for v in d.voices:
        x, p, here = x0 + v.i * w, d.pattern_of(v), v.i == d.col
        quiet, n = d.muted(v), v.length
        words(surf, small, short(v.name, 8), x + 2, r.y + 6, v.tint if here else dim(v.tint, .6))
        words(surf, small, letter(p), x + w - 6, r.y + 6, WHITE if here else GREY, -1)
        head = d.playhead(v)
        off = head // WINDOW * WINDOW if head is not None and not here else win       # the others go by as they play
        base = off if not here and head is not None else win if win < n else 0
        if head is not None and base <= head < base + WINDOW:
            pygame.draw.rect(surf, dim(v.tint, .2), (x, top + (head - base) * h, w - 3, h - 1))
        for i in range(WINDOW):
            s, y = base + i, top + i * h
            if s >= n:
                break
            hits = v.hits(p, s)
            if here and s in sel:
                pygame.draw.rect(surf, dim(v.tint, .24), (x, y, w - 3, h))
            if hits:
                loud = max(st.velocity * (.55 + .45 * st.chance) for _n, st in hits)
                c = dim(GREY, .7) if quiet else dim(v.tint, .35 + .65 * loud)
                words(surf, small if v.drums else mono, cell_text(v, hits), x + 5, y + h / 2, c)
                if not v.drums:                                      # how long it lasts, down its side
                    long = min(WINDOW - i, max(.4, hits[0][1].gate))
                    pygame.draw.line(surf, dim(c, .6), (x + 1, y + 2), (x + 1, y + long * h - 2), 2)
                marks = sum(1 for _n, st in hits if st.comps or st.locks or st.chance < 1)
                if marks:
                    pygame.draw.rect(surf, c, (x + w - 8, y + h / 2 - 1, 3, 3))
            else:
                words(surf, mono, "\u00b7", x + 5, y + h / 2, dim(GREY, .35))
            if here and s == d.row:
                pygame.draw.rect(surf, (0xff, 0x2d, 0x78) if d.hands and d.writing else WHITE, (x - 1, y - 1, w - 2, h + 1), 1)


def note_rows(d) -> list:
    """What the roll's rows are: pads, or the notes of the key and any others the pattern has."""
    v = d.voice
    if v.drums:
        return [kits.FIRST + n for n in range(16)]
    used = {n for st in v.lanes[0].steps[:v.length] if st.on for n in st.notes}
    return sorted(set(d.keys(v)) | used)


def draw_close(d, surf, r, t):
    small, v = t.font("xs"), d.voice
    x0, rows = r.x + 62, note_rows(d)
    many = min(len(rows), 15)
    w, h = (r.w - 62) / WINDOW, r.h / many
    at = v.lane if v.drums else rows.index(d.pitch) if d.pitch in rows else 0
    d.bottom = max(0, min(len(rows) - many, min(max(d.bottom, at - many + 1), at)))
    shown = rows[d.bottom:d.bottom + many]
    y_of = {n: r.bottom - (i + 1) * h for i, n in enumerate(shown)}
    win, head = d.row // WINDOW * WINDOW, d.playhead(v)
    sel = set(d.rows()) if d.mark is not None else ()
    for i, n in enumerate(shown):
        y, root = y_of[n], not v.drums and n % 12 == d.key
        if root or (v.drums and i % 4 == 0):
            pygame.draw.rect(surf, (13, 15, 25), (x0, y, r.right - x0, h - 1))
        on = d.bottom + i == at
        words(surf, small, kits.PADS[n - kits.FIRST] if v.drums else d.key_name(n), x0 - 7, y + h / 2,
              v.tint if on else SOFT if root else dim(GREY, .8), -1)
        pygame.draw.line(surf, (22, 25, 37), (x0, y + h - 1), (r.right, y + h - 1))
    for i in range(WINDOW):
        x, s = x0 + i * w, win + i
        pygame.draw.line(surf, (44, 48, 64) if i % 4 == 0 else (20, 23, 34), (x, r.y), (x, r.bottom))
        if s == head:
            pygame.draw.rect(surf, dim(v.tint, .2), (x, r.y, w, r.h))
        if s in sel:
            pygame.draw.rect(surf, dim(v.tint, .16), (x, r.y, w, r.h))
        if s >= v.length:
            pygame.draw.rect(surf, (8, 9, 15), (x + 1, r.y, w, r.h))
    p, off = d.pattern_of(v), [0, 0]
    for s in range(win, min(v.length, win + WINDOW)):
        for _n, st in v.hits(p, s):
            c = dim(GREY, .7) if d.muted(v) else dim(v.tint, (.35 + .65 * st.velocity) * (.5 + .5 * st.chance))
            for key in st.notes:
                x = x0 + (s - win) * w
                if key not in y_of:
                    off[key > shown[-1]] += 1
                    continue
                y, times = y_of[key], int(st.comps.get("repeat", 1))
                wide = w - 2 if v.drums else min(r.right - x - 1, max(5, st.gate * w - 2))
                for k in range(times):
                    pygame.draw.rect(surf, c, (x + 1 + k * (w - 1) / times, y + 1, max(2, (w - 1) / times - 1) if times > 1 else wide, h - 3))
                if st.locks or [k for k in st.comps if k != "repeat"]:
                    pygame.draw.rect(surf, WHITE, (x + 3, y + 3, 3, 3))
    for k, y, word in ((1, r.y + 7, "above"), (0, r.bottom - 8, "below")):
        if off[k]:
            words(surf, small, f"{off[k]} {word}", r.right - 3, y, WHITE, -1)
    y = y_of[shown[at - d.bottom]]
    pygame.draw.rect(surf, (0xff, 0x2d, 0x78) if d.hands and d.writing else WHITE, (x0 + (d.row - win) * w, y - 1, w + 1, h + 1), 1)


def draw_pads(d, surf, r, t):
    """The kit: sixteen pads, lit as they're hit."""
    v, w, h = d.voice, r.w / 4, r.h / 4
    kick, kit = d.audio.engine.slot("kick").index, d.audio.engine.slot("kit").index
    for n in range(16):
        x, y = r.x + n % 4 * w, r.bottom - (n // 4 + 1) * h
        hit = max(0.0, min(1.0, d.audio.engine.readout(kick if n == 0 else kit, n)))
        box, on = pygame.Rect(x + 3, y + 3, w - 6, h - 6), n == v.pad
        pygame.draw.rect(surf, dim(v.tint, .06 + .5 * hit), box)
        pygame.draw.rect(surf, v.tint if on else (44, 48, 64), box, 2 if on else 1)
        words(surf, t.font("sm"), kits.PADS[n], box.x + 8, box.y + 12, WHITE if on else SOFT)
        # its shape: how fast it dies away, brighter with more tone
        val = lambda k: v.sound.get(f"p{n + 1}_{k}", d.kit_specs[f"p{n + 1}_{k}"].default)      # noqa: E731
        long, high = min(1.0, .15 + val("decay") ** .5 * .6), (h - 34) * (.55 + .45 * (val("tune") + 24) / 48)
        pts = [(box.x + 8 + k / 20 * (w - 24), box.bottom - 6 - high * max(0.0, 1 - k / 20 / long) ** 2) for k in range(21)]
        pygame.draw.aalines(surf, dim(v.tint, .4 + .6 * max(hit, .4 * on)), False, pts)


def draw_mix(d, surf, r, t):
    small, w = t.font("xs"), r.w / 8
    for i in range(8):
        x, here = r.x + i * w, i == d.col
        box = pygame.Rect(x + 2, r.y, w - 4, r.h)
        c = WHITE if i == 7 else d.voices[i].tint
        if here:
            pygame.draw.rect(surf, (14, 16, 27), box)
            pygame.draw.rect(surf, c, box, 1)
        words(surf, small, "All of it" if i == 7 else short(d.voices[i].name, 8), box.x + 5, r.y + 11, c if here else dim(c, .65))
        top, tall = r.y + 26, r.h - 66
        rail = box.x + 15
        pygame.draw.line(surf, (38, 42, 56), (rail, top), (rail, top + tall))
        if i == 7:
            got = [min(1.0, x_) for x_ in d.audio.engine.peaks()]
            place, off, solo = .75, False, False
        else:
            v = d.voices[i]
            place = fader_position(d._ch(v, "level"))
            got = [max(m) for m in zip(*(d.audio.mixer.strip(s).meter() for s in v.strips))]
            off, solo = d._ch(v, "mute") > .5, d._ch(v, "solo") > .5
        for k, m in enumerate(got[:2]):
            m = max(0.0, min(1.0, m)) ** .5
            pygame.draw.rect(surf, dim(c, .85) if m < .97 else (0xff, 0x2d, 0x78), (box.x + 26 + k * 9, top + tall * (1 - m), 6, tall * m + 1))
        y = top + tall * (1 - place)
        pygame.draw.rect(surf, dim(WHITE, .35) if off else c, (rail - 9, y - 4, 18, 8))
        pygame.draw.line(surf, pictures.NIGHT, (rail - 7, y), (rail + 6, y))
        if i < 7:
            pan = d._ch(v, "pan")
            mid = box.centerx
            pygame.draw.line(surf, (38, 42, 56), (box.x + 6, r.bottom - 28), (box.right - 6, r.bottom - 28))
            pygame.draw.circle(surf, c, (mid + pan * (w / 2 - 9), r.bottom - 28), 3)
            say_ = "silent" if off else "alone" if solo else ""
            for k, (what, tint) in enumerate((("send_a", pictures.HUES["Space"]), ("send_b", pictures.HUES["Light"]))):
                pygame.draw.rect(surf, tint, (box.x + 6, r.bottom - 17 + k * 5, d._ch(v, what) * (w - 16) + 1, 3))
            if say_:
                words(surf, small, say_, box.right - 5, top + 6, (0xff, 0x2d, 0x78) if off else PAGE_TINT[SONG], -1)


class StudioView:
    """The desk, as the Studio's pictures know it: their page is its view."""

    def __init__(self, d):
        self._d = d

    def __getattr__(self, name):
        return self._d.view if name == "page" else getattr(self._d, name)


@component
def Body(d):
    app, t = use_app(), use_theme()

    def watch():
        if d.page == SOUND and d.view == "Wave" and not d.voice.drums:
            d.waves.step(d.sound)
        if d.page == SOUND:
            live = d.music.playing or d.held or d.level > .004 or d.view in ("Motion", "Space", "Player") or bool(d.waves.todo)
            return d.version, d.waves.version, app.frame_no // 2 if live else -1
        if d.page == MIX:
            return d.version, app.frame_no // 3 if d.level > .002 else -1
        heads = tuple(d.playhead(v) for v in d.voices) if d.page != SONG else ()
        return d.version, heads, d.now_part

    def painter(surf, r, states):
        clip = surf.get_clip()
        surf.set_clip(r.clip(clip))
        if d.page == SOUND and not d.voice.drums:
            pictures.draw(StudioView(d), surf, r, t.font("xs"))
        else:
            {SONG: draw_song, GRID: draw_grid, CLOSE: draw_close, SOUND: draw_pads, MIX: draw_mix}[d.page](d, surf, r, t)
        surf.set_clip(clip)
    return Draw(painter, watch=watch, flex=1)


@component
def Dials(d):
    """The four dials, and which stick turns each."""
    t = use_theme()

    def watch():
        return d.version, tuple(sorted(d._turning))

    def painter(surf, r, states):
        c = pictures.HUES[d.view] if d.page == SOUND and not d.voice.drums else d.tint()
        w, small = r.w / 4, t.font("xs")
        for i, dial in enumerate(d.dials()):
            x, wide, on = r.x + i * w, w - 12, i in d._turning
            words(surf, t.font("sm"), dial.name, x, r.y + 8, WHITE if on else SOFT)
            words(surf, small, dial.says or "nothing here", x, r.y + 23, c if on else dim(GREY, 1 if dial.says else .5))
            words(surf, small, "LR"[i // 2] + "\u2192\u2191"[i % 2], x + wide, r.y + 8, dim(GREY, .7), -1)
            y = r.y + 35
            pygame.draw.line(surf, (38, 42, 56), (x, y), (x + wide, y))
            if not dial.says:
                continue
            a, b = sorted((x + wide * (.5 if dial.middle else 0), x + wide * dial.at))
            pygame.draw.line(surf, dim(c, .35), (a, y), (b, y), 5 if on else 3)
            pygame.draw.line(surf, c, (a, y), (b, y), 1)
            pygame.draw.line(surf, WHITE, (x + wide * dial.at, y - 5), (x + wide * dial.at, y + 5), 2)
    return Draw(painter, watch=watch, height=42)


HINTS = {SONG: "A open, or hold + ^v pattern   X add part   B remove   Y silence",
         GRID: "A put, or hold + ^v<> change   B clear   Y play   X {}",
         CLOSE: "A put or take, hold + ^v<> move   B clear   Y play   X {}",
         MIX: "A alone   B silent   ^v level   X {}"}
MORE = {SONG: "^v move the part   SELECT held",
        GRID: "^v mark   A copy   B cut   X paste   Y undo   L1R1 sound   START song",
        CLOSE: "<> mark   A copy   B cut   X paste   Y undo   L1R1 sound   START song",
        SOUND: "<> track   L1R1 sound   L2R2 octave   sticks bend and open it",
        "Blend": "<> track   L1R1 this corner's sound   L2R2 octave",
        "Player": "START puts it in the pattern   <> track   L1R1 sound   L2R2 octave",
        MIX: "START song"}


@component
def Foot(d):
    """What's playing, what the buttons do here, and how hard the Brick is working."""
    t = use_theme()
    use_watch(lambda: (d.page, d.hands, d.col == 0))       # with keys to show, it's taller

    def sounding():
        return tuple(sorted({k for k, age, held in d.heard() if age <= held + .06})) if keyed() else ()

    def keyed():
        return (d.page == SOUND and not d.voice.drums) or (d.hands and d.page in (GRID, CLOSE))

    def watch():
        pos = int(d.music.transport.position() * 4) if d.music.playing else -1
        return d.version, d.select is not None, pos, round(d._load_said, 2), sounding()

    def painter(surf, r, states):
        small = t.font("xs")
        words(surf, small, f"{d._load_said * 100:.0f}%", r.right, r.bottom - 6, (0xff, 0x2d, 0x78) if d._load_said > .75 else dim(GREY, .8), -1)
        x, y = r.x, r.bottom - 6
        if d.music.playing:
            pygame.draw.polygon(surf, PAGE_TINT[MIX] if d.writing and d.hands else PAGE_TINT[CLOSE], [(x, y - 5), (x + 8, y), (x, y + 5)])
            bar = d.music.transport.position() / 4
            where = f"part {(d.now_part or 0) + 1}" if d.whole else "round"
            words(surf, small, f"{where}  {int(bar) + 1}.{int(bar % 1 * 4) + 1}", x + 13, y, SOFT)
        else:
            pygame.draw.rect(surf, dim(GREY, .7), (x, y - 4, 8, 8))
        if keyed():
            on, c, w = sounding(), d.tint(), (r.w - 86) / 8
            for i, (b, key) in enumerate(zip(HAND, d.hand_keys())):
                box, lit = pygame.Rect(r.x + 80 + i * w, r.y, w - 4, 26), key in on
                if lit:
                    pygame.draw.rect(surf, dim(c, .3), box)
                pygame.draw.rect(surf, c if lit else (44, 48, 64), box, 1)
                words(surf, small, GLYPHS.get(b, b), box.x + 6, box.centery, WHITE if lit else SOFT)
                words(surf, small, kits.SHORT[key - 36] if d.voice.drums else d.key_name(key), box.right - 4, box.centery, c if lit else GREY, -1)
            if d.hands:
                words(surf, small, "Writing" if d.writing else "Playing", r.x, r.y + 7, PAGE_TINT[MIX] if d.writing else SOFT)
                hint = "SELECT write or just play   SELECT+<> step   MENU done"
            else:
                what = {"Blend": "corner   sticks move it", "Player": "toy   START play"}.get(d.view, "kind")
                hint = MORE.get(d.view, MORE[SOUND]) if d.select is not None else f"SELECT {what}   L2R2 picture   hold SELECT: more"
        elif d.page == SOUND:
            hint = "<>v^ pad   A hit   L2R2 dials   SELECT next kit   SELECT+<> track"
        elif d.select is not None:
            hint = MORE[d.page]
        else:
            sets = d.set_names()
            hint = HINTS[d.page].format("dials: " + sets[(d.dialset.get(d.page, 0) + 1) % len(sets)] if len(sets) > 1 else "")
        words(surf, small, hint, r.x + 80, r.bottom - 6, dim(GREY, .9) if d.select is None else SOFT)
    return Draw(painter, watch=watch, height=42 if keyed() else 14)


# ---- MENU -----------------------------------------------------------------------------------------------
@component
def Sounds(d):
    """Every sound, heard as you come to it. A keeps it, B goes back."""
    app, v = use_app(), d.voice
    rows = [("Drums", k[0], None) for k in kits.KITS] if v.drums else d.all_sounds()
    here = next((i for i, s in enumerate(rows) if s[1] == v.name and s[0] in (v.group, "Drums")), 0)
    at, set_at = use_state(here)
    before, _ = use_state(lambda: (dict(v.sound), v.name, v.group, v.edited, v.octave))

    def hear(i):
        set_at(i)
        g, n, _v = rows[i]
        d._turning.clear()
        d.put_sound(v, dict(kits.kit(n) if v.drums else d.values_of(rows[i])))
        v.name, v.group, v.edited = n, g, False
        if not d.music.playing:
            if v.drums:
                for k, key in enumerate((36, 40, 38, 40)):
                    e = d.audio.engine
                    e.note_on(key, .85, slot=e.slot(d.slot_for(v, key)).index, when=e.frames + int(k * .16 * e.sample_rate))
            else:
                d.audio.engine.all_notes_off(slot=d.audio.engine.slot(v.slot).index)
                d.hear(v, [d.key + 12 * (2 if g == "Bass" else 4)], .7)

    def done(keep: bool):
        now = (dict(v.sound), v.name, v.group, v.edited)
        d.put_sound(v, dict(before[0]))
        _s, v.name, v.group, v.edited, v.octave = before
        if keep:
            from desk import OCTAVES
            v.octave = OCTAVES.get(now[2], v.octave)
            d.become(v, now[0], f"to {now[1]}", name=now[1], group=now[2], edited=now[3])
        app.pop()

    def on_button(ev):
        if ev.kind == "release":
            return False
        if ev.button in ("L1", "R1", "LEFT", "RIGHT"):          # the kind before, or the next
            by = 1 if ev.button in ("R1", "RIGHT") else -1
            starts = [i for i, s in enumerate(rows) if i == 0 or rows[i - 1][0] != s[0]]
            hear(starts[(max(j for j, i in enumerate(starts) if i <= at) + by) % len(starts)])
        elif ev.button in ("B", "MENU") and ev.kind == "press":
            done(False)
        elif ev.button == "START" and ev.kind == "press":
            d.toggle(False)
        else:
            return False
        return True
    return Screen(List([(n, g) for g, n, _v in rows], index=at, on_change=hear, on_select=lambda i: done(True)),
                  title=f"track {v.i + 1}", hints="A keep it   B go back   left right kind   START play", on_button=on_button)


GUIDE = (("L1  R1", "the pages: Song, Grid, Notes, Sound, Mix"), ("Sticks", "the four dials at the bottom"),
         ("L2  R2", "pattern before, next; pictures on Sound"), ("START", "play this part; on Song, the song"),
         ("SELECT + START", "play the song from this part"), ("A", "put a note; hold it and push < > ^ v to change it"),
         ("B", "clear"), ("X", "the next four dials: Step, Moves, Colour, Pattern"),
         ("Y", "play notes with the eight buttons"), ("  then SELECT", "write what you play, or stop writing"),
         ("SELECT + ^ v", "mark steps"), ("SELECT + A  B  X", "copy, cut, paste (nothing marked: all of it)"),
         ("SELECT + Y", "undo"), ("SELECT + L1  R1", "another sound for this track"), ("SELECT", "silence the track in this part"),
         ("On Sound: SELECT", "the picture's other kinds, corners or toys"),
         ("On Player: SELECT + START", "put what the toy plays in the pattern"))


@component
def Guide():
    app = use_app()
    return Screen(List(list(GUIDE), index=0, on_select=lambda i: app.pop()), title="What the buttons do", hints="A back")


@component
def Songs(d):
    app = use_app()
    files = sorted(app.projects_dir.glob("*.json"), key=lambda f: -f.stat().st_mtime)
    rows = [(f.stem, "") for f in files]

    def go(i):
        d.stop()
        app._load_guarded(files[i])
        app.pop()
        app.pop()
    return Screen(List(rows or [("No songs kept yet", "")], index=0, on_select=go if files else lambda i: app.pop()),
                  title="Open a song", hints="A open   B back")


@component
def Settings(d):
    """MENU: left and right change a line, A does it."""
    app = use_app()
    use_watch(lambda: (d.version, app.history.undo_label, app.history.redo_label, app.project_name))
    at, set_at = use_state(0)
    v = d.voices[min(d.col, 6)]

    def key(by):
        d.change("key", lambda: d.key, lambda x: setattr(d, "key", x), (d.key + by) % 12, ("key",))

    def scale(by):
        d.change("scale", lambda: d.scale, lambda x: setattr(d, "scale", x), (d.scale + by) % len(SCALES), ("scale",))

    def tempo(by):
        d.change("tempo", lambda: d.music.transport.bpm, d.music.set_bpm, min(180.0, max(60.0, d.music.transport.bpm + by)), ("tempo",))

    def leave(fn):
        def go():
            app.pop()
            fn()
        return go

    def new():
        d.fresh()
        app.history.clear()
        app.project_name = "New song"
        app.pop()

    def demo():
        starter.write(d)
        app.history.clear()
        app.project_name = "Night bus"
        app.pop()

    def sound(fn):
        def go():
            d.col = v.i
            fn()
        return go
    rows = [("Sounds for this track", v.name, sound(lambda: app.push(Sounds(d))), None),
            ("Surprise me", "", sound(leave(d.surprise)), None),
            *([] if v.drums else [("Keep this sound", "", sound(lambda: app.push(TextEntry("Keep this sound", v.name if v.group == "Yours" else f"{v.name} 2", d.keep))), None)]),
            ("Undo", app.history.undo_label or "nothing", app.undo, None), ("Redo", app.history.redo_label or "nothing", app.redo, None),
            ("Key", NOTES[d.key], lambda: key(1), key), ("Scale", SCALES[d.scale][0], lambda: scale(1), scale),
            ("Tempo", f"{d.music.transport.bpm:.0f}", lambda: tempo(1), tempo),
            ("Save the song", app.project_name, lambda: app.push(TextEntry("Save as", app.project_name, app.save)), None),
            ("Open a song", "", lambda: app.push(Songs(d)), None), ("New song", "", new, None), ("The song it came with", "", demo, None),
            ("Make a WAV", "the whole song", leave(lambda: render(d)), None),
            ("Open in Prismo on a computer", "makes a .prismo", leave(lambda: to_prismo(d)), None),
            ("What the buttons do", "", lambda: app.push(Guide()), None), ("MIDI and the rest", "", app.open_menu, None),
            ("Quit", "", app.quit, None)]

    def on_button(ev):
        if ev.kind == "release":
            return False
        if ev.button in ("LEFT", "RIGHT") and rows[at][3]:
            rows[at][3](1 if ev.button == "RIGHT" else -1)
        elif ev.button in ("B", "MENU") and ev.kind == "press":
            app.pop()
        elif ev.button == "START" and ev.kind == "press":
            d.toggle(False)
        else:
            return False
        return True
    return Screen(List([(r[0], r[1]) for r in rows], index=min(at, len(rows) - 1), on_change=set_at, on_select=lambda i: rows[i][2]()),
                  title=app.project_name, hints="A choose   left right change   B back", on_button=on_button)


def render(d) -> None:
    """The whole song into a WAV, faster than it plays."""
    d.stop()
    d.seq.song_mode = True
    d.app.toast("Making the WAV...", 30)

    def done(result):
        d.seq.song_mode = False
        d.app.toast(f"Made {Path(result[0]).name} in user/bounces" if result and not isinstance(result, BaseException) else "The WAV couldn't be made", 5)
    d.music.bounce(background=True, done=done, tail=4.0)


def to_prismo(d) -> None:
    folder = d.app.user_dir / "prismo"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        path, lost = prismo_set.save(d, folder / f"{d.app.project_name}.prismo")
    except OSError as exc:
        d.app.toast(f"It couldn't be written: {exc}", 5)
        return
    d.app.toast(f"Made {path.name} in user/prismo" + (f" (without {', '.join(lost)})" if lost else ""), 6)


# ---- the buttons ------------------------------------------------------------------------------------------
class Pad:
    """What each button does, page by page."""

    def __init__(self, desk):
        self.d = desk
        self.a = None            # A is down: whether anything's been done with it
        self.was_on = False      # and whether there was a note there already

    def __call__(self, ev) -> bool:
        d, b, press = self.d, ev.button, ev.kind == "press"
        if b == "SELECT":
            return self.select(ev)
        hands = d.select is None and ((d.page == SOUND and not d.voice.drums) or (d.hands and d.page in (GRID, CLOSE)))
        if b in HAND and (hands or b in d.held):
            if ev.kind != "repeat":
                d.note(b, HAND.index(b), press)
            return True
        if ev.kind == "release":
            if b == "A" and self.a is not None:
                used, self.a = self.a, None
                self.a_up(used)
            return b == "A"
        if b == "START" and press:
            if d.select is not None:
                d.select = True
                if d.page == SOUND and d.toying:
                    d.write_toy()
                else:
                    d.play(True)
            else:
                d.toggle()
            return True
        if b == "MENU" and press:
            if d.hands and d.page in (GRID, CLOSE):
                d.let_go()
                d.hands = d.writing = False
                d.version += 1
                return True
            d.let_go()
            d.select = self.a = None
            d.app.push(Settings(d))
            return True
        if d.select is not None:
            d.select = True
            return self.with_select(b, press)
        if b in ("L1", "R1") and press:
            d.let_go()
            d.hands = d.writing = False
            self.a = None
            d.page = PAGES[(PAGES.index(d.page) + (1 if b == "R1" else -1)) % len(PAGES)]
            if d.page != MIX:
                d.col = min(d.col, 6)
            d.settle()
            return True
        if b in ("L2", "R2"):
            self.shoulder(1 if b == "R2" else -1)
            return True
        return getattr(self, {SONG: "song", GRID: "grid", CLOSE: "close", SOUND: "pads", MIX: "mix"}[d.page])(b, press)

    def select(self, ev) -> bool:
        d = self.d
        if ev.kind == "press":
            d.select = False
        elif ev.kind == "release" and d.select is not None:
            used, d.select = d.select, None
            if not used:
                if d.page == SOUND:
                    d.next_kind()
                elif d.hands and d.page in (GRID, CLOSE):
                    d.writing = not d.writing
                elif d.page in (GRID, CLOSE, SONG):
                    d.mark = None
                    d.set_mute(d.voice, not d.muted(d.voice))
        d.version += 1
        return True

    def with_select(self, b, press) -> bool:
        d = self.d
        x, y = MOVES.get(b, (0, 0))
        if b in ("L1", "R1"):
            if d.page == SOUND and d.view == "Blend" and not d.voice.drums:
                d.step_corner(1 if b == "R1" else -1)
            elif d.col < 7:
                d.step_sound(1 if b == "R1" else -1)
        elif b in ("L2", "R2"):
            self.octave(1 if b == "R2" else -1)
        elif d.page == SONG and y:
            d.move_part(y)
        elif d.page == SOUND and x:
            d.col = (d.col + x) % 7
            d.settle()
        elif d.hands and d.page in (GRID, CLOSE):
            if x or y:
                d.row = (d.row + (x or y)) % d.voice.length
            elif b == "B":
                d.take()
            d.version += 1
        elif d.page in (GRID, CLOSE):
            if x or y:
                if d.mark is None:
                    d.mark = d.row
                by = y if d.page == GRID else x
                d.row = max(0, min(d.voice.length - 1, d.row + by))
            elif press and b == "A":
                d.copy()
            elif press and b == "B":
                if d.mark is None:
                    d.mark, d.row = 0, d.voice.length - 1
                rows = d.mark
                d.copy_quiet()
                d.take()
                d.row = min(rows, d.row)
            elif press and b == "X":
                d.paste()
            elif press and b == "Y":
                d.app.undo()
            d.version += 1
        elif press and b == "Y":
            d.app.undo()
        return True

    def octave(self, by: int) -> None:
        v = self.d.voices[min(self.d.col, 6)]
        self.d.let_go()
        v.octave = min(6, max(0, v.octave + by))
        self.d.touch()

    def shoulder(self, by: int) -> None:
        d = self.d
        if d.page == SOUND:
            if d.voice.drums:
                d.kitview = (d.kitview + 1) % len(kits.DIALS)
            else:
                d.view = VIEWS[(VIEWS.index(d.view) + by) % len(VIEWS)]
            d._turning.clear()
        elif d.page == MIX:
            d.dialset[MIX] = (d.dialset[MIX] + 1) % 2
        elif d.hands and d.page in (GRID, CLOSE):
            self.octave(by)
        else:
            d.set_pattern(d.voice, d.pattern_of(d.voice) + by)
        d.version += 1

    # -- one page each
    def song(self, b, press) -> bool:
        d = self.d
        x, y = MOVES.get(b, (0, 0))
        if x or y:
            if self.a is not None:
                self.a = True
                d.set_pattern(d.voice, d.pattern_of(d.voice) - y if y else d.pattern_of(d.voice) + x)
            else:
                d.col = (d.col + x) % 7
                d.part = max(0, min(len(d.seq.song) - 1, d.part + y))
                d.sync()
        elif not press:
            return True
        elif b == "A":
            self.a = False
        elif b == "X":
            d.add_part()
        elif b == "B":
            d.drop_part()
        elif b == "Y":
            d.set_mute(d.voice, not d.muted(d.voice))
        d.version += 1
        return True

    def a_up(self, used: bool) -> None:
        d = self.d
        if d.page == SONG and not used:
            d.page = GRID
        elif d.page == CLOSE and not used and self.was_on:
            d.toggle_note(d.pitch if not d.voice.drums else kits.FIRST + d.voice.lane)
        d.version += 1

    def grid(self, b, press) -> bool:
        d, v = self.d, self.d.voice
        x, y = MOVES.get(b, (0, 0))
        if x or y:
            if self.a is not None:
                self.a = True
                d.nudge(-y or x, octave=bool(x))
            else:
                if x:
                    d.mark = None
                    d.col = (d.col + x) % 7
                    d.settle()
                else:
                    d.row = (d.row + y) % v.length
                if d.voice.drums:                 # the cursor's on whatever is hit there
                    hits = d.voice.hits(d.pattern_of(d.voice), min(d.row, d.voice.length - 1))
                    if hits and d.voice.lane not in [n for n, _s in hits]:
                        d.voice.lane = d.voice.pad = hits[0][0]
        elif not press:
            return True
        elif b == "A":
            self.a = False
            if v.drums or not d.step().on:
                if not d.step().on:
                    d.put()
                else:
                    d.hear(v, d.step().notes)
            else:
                v.last = list(d.step().notes)
                d.hear(v, v.last)
        elif b == "B":
            d.take()
        else:
            return self.both(b)
        d.version += 1
        return True

    def close(self, b, press) -> bool:
        d, v = self.d, self.d.voice
        x, y = MOVES.get(b, (0, 0))
        key = kits.FIRST + v.lane if v.drums else d.pitch
        if x or y:
            if self.a is not None:
                self.a = True
                d.nudge(-y) if y else d.stretch(x)
            else:
                d.row = (d.row + x) % v.length
                if y and v.drums:
                    v.lane = v.pad = (v.lane - y) % 16
                elif y:
                    rows = note_rows(d)
                    i = rows.index(d.pitch) if d.pitch in rows else 0
                    d.pitch = rows[max(0, min(len(rows) - 1, i - y))]
        elif not press:
            return True
        elif b == "A":
            self.a = False
            st = d.step()
            self.was_on = st.on and key in st.notes
            if self.was_on:
                d.hear(v, st.notes)
            else:
                d.toggle_note(key)
        elif b == "B":
            d.take()
        else:
            return self.both(b)
        d.version += 1
        return True

    def both(self, b) -> bool:
        d = self.d
        if b == "X":
            d.dialset[d.page] = (d.dialset[d.page] + 1) % 4
            d._turning.clear()
        elif b == "Y":
            d.hands, d.mark, self.a = True, None, None
        else:
            return False
        d.version += 1
        return True

    def pads(self, b, press) -> bool:
        d, v = self.d, self.d.voice
        x, y = MOVES.get(b, (0, 0))
        if x or y:
            v.pad = v.lane = (v.pad // 4 - y) % 4 * 4 + (v.pad % 4 + x) % 4
            d._turning.clear()
        elif press and b == "A":
            key = kits.FIRST + v.pad
            d.audio.note_on(key, .85, slot=d.slot_for(v, key))
        d.version += 1
        return True

    def mix(self, b, press) -> bool:
        d = self.d
        x, y = MOVES.get(b, (0, 0))
        if x:
            d.col = (d.col + x) % 8
            d._turning.clear()
        elif y and d.col < 7:
            db = d._ch(d.voice, "level")
            d._set_ch(d.voice, "level", max(-70.0, min(6.0, (db if db > -60 else -36) - y)))
        elif press and b in ("A", "B") and d.col < 7:
            what = "solo" if b == "A" else "mute"
            d._set_ch(d.voice, what, 0.0 if d._ch(d.voice, what) > .5 else 1.0)
        elif press and b == "X":
            d.dialset[MIX] = (d.dialset[MIX] + 1) % 2
            d._turning.clear()
        d.touch()
        return True


@component
def Main(d, pad):
    use_watch(lambda: (d.page, d.hands, d.col == 0))
    return Column(Column(Top(d), Body(d), Dials(d), Foot(d), padding=[8, 10], gap="sm", flex=1), style="screen",
                  width=512, height=384, on_button=pad)


def make_app():
    app = App("Prismo", HERE)
    app.undo_buttons = {}      # undo is SELECT+Y here, and in the menu
    desk = Desk(app)
    starter.write(desk)
    app.history.clear()
    app.project_name = "Night bus"
    return app, desk


def main() -> None:
    app, desk = make_app()
    app.run(Main(desk, Pad(desk)))


if __name__ == "__main__":
    main()
