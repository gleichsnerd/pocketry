"""Views for the players (sequencing/players.py). Pages are the app's.

    PlayerView()          what the active player is doing: the keys held and
                          the note it just played, its pattern with the step
                          being heard, Sketch's notes, Tombola's balls
    PlayerKnobs()         PLAYER (which one, or OFF) and the active one's
                          controls; X on PLAYER clears what it holds
    SketchPad(height)     Sketch's notes with a cursor: d-pad moves it (by the
                          note value and by semitones), A draws a note there,
                          hold A + RIGHT/LEFT
                          to make the last one longer/shorter, X erases there

All read the music service (`use_music`), so they follow whichever player
is active. Built only from public pieces.
"""
from __future__ import annotations

import math

import pygame

from ...core import paint
from ...core.ui import Column, Draw, Grid, KnobCard, Text, component, use_ref, use_theme, use_watch
from ..sequencing.players import PLAYERS, SCALES, Arpeggio, Endless
from .sequencing import use_music
from .views import note_name, use_audio

NOTE_VALUES = ("1/32", "1/16T", "1/16", "1/8T", "1/8", "1/4T", "1/4", "1/2", "1 BAR")
PATTERNS = {"ALL": [True] * 8, "X.": [True, False], "XX.": [True, True, False], "X..X": [True, False, False, True],
            "X.XX": [True, False, True, True], "XX.X.X.": [True, True, False, True, False, True, False],
            "X...": [True, False, False, False]}


def pattern_name(p) -> str:
    for name, pat in PATTERNS.items():
        if list(p) == pat:
            return name
    return "".join("X" if s else "." for s in p) or "ALL"


# Each player's controls: (label, attribute, kind, values). Kinds: "list" (a
# value from `values`), "num" (lo, hi, step), "bool", "pattern".
CONTROLS = {
    "ARPEGGIO": [("TYPE", "type", "list", Arpeggio.TYPES), ("NOTE VALUE", "rate", "list", NOTE_VALUES),
                 ("LENGTH", "gate", "num", (0.05, 1.0, 0.05)), ("OCTAVES", "octaves", "num", (1, 4, 1)),
                 ("PATTERN", "pattern", "pattern", None), ("RESTS", "skip", "bool", ("PAUSE", "SKIP")),
                 ("TRIGGER", "trigger", "list", ("FREE", "KEY")), ("HOLD", "hold", "bool", ("OFF", "ON")),
                 ("SWING", "swing", "num", (50, 75, 1))],
    "ENDLESS": [("REC", "recording", "bool", ("OFF", "ON")), ("DIRECTION", "direction", "list", Endless.DIRECTIONS),
                ("NOTE VALUE", "rate", "list", NOTE_VALUES), ("LENGTH", "gate", "num", (0.05, 1.0, 0.05)),
                ("ROTATE", "rotate", "num", (0, 15, 1)), ("PATTERN", "pattern", "pattern", None),
                ("MANUAL", "manual", "bool", ("OFF", "ON")), ("HOLD", "hold", "bool", ("OFF", "ON")),
                ("SWING", "swing", "num", (50, 75, 1))],
    "FINGER": [("NOTE VALUE", "rate", "list", NOTE_VALUES), ("LENGTH", "gate", "num", (0.05, 1.0, 0.05)),
               ("STEPS", "length", "num", (1, 32, 1)), ("PLAY MODE", "mode", "list", ("MONO", "POLY")),
               ("HOLD", "hold", "bool", ("OFF", "ON")), ("SWING", "swing", "num", (50, 75, 1))],
    "HOLD": [("BREAK POINT", "breakpoint", "num", (24, 96, 1)), ("MODE", "mode", "list", ("MONO", "POLY")),
             ("TRANSPOSE", "transpose", "num", (-24, 24, 1))],
    "SKETCH": [("BARS", "bars", "num", (1, 4, 1)), ("NOTE VALUE", "rate", "list", NOTE_VALUES),
               ("DIVIDER", "divider", "bool", ("OFF", "ON")), ("GRID", "grid", "bool", ("OFF", "ON")),
               ("SCALE", "scale", "list", tuple(SCALES)), ("HOLD", "hold", "bool", ("OFF", "ON"))],
    "TOMBOLA": [("SHAPE", "shape", "num", (3, 8, 1)), ("ROTATION", "rotation", "num", (-1.0, 1.0, 0.05)),
                ("HEAVINESS", "heaviness", "num", (0.0, 1.0, 0.05)), ("BOUNCE", "bounciness", "num", (0.0, 1.0, 0.05)),
                ("MANUAL", "manual", "bool", ("OFF", "ON"))],
}


def control_value(player, attr, kind, values):
    """One of CONTROLS as a knob shows it: (0..1, text)."""
    v = getattr(player, attr)
    if kind == "list":
        return (values.index(v) / max(1, len(values) - 1) if v in values else 0.0), str(v)
    if kind == "bool":
        return (1.0 if v else 0.0), values[1 if v else 0]
    if kind == "pattern":
        name = pattern_name(v)
        names = list(PATTERNS)
        return (names.index(name) / (len(names) - 1) if name in names else 0.0), name
    lo, hi, step = values
    text = f"{v:.0f}" if step >= 1 else f"{v:.2f}"
    if attr == "breakpoint":
        text = note_name(int(v))
    return (v - lo) / (hi - lo), text


def adjust_control(player, attr, kind, values, steps: int) -> None:
    """Turn one of CONTROLS by `steps` (positive: up)."""
    way = 1 if steps > 0 else -1
    if kind == "list":
        v = getattr(player, attr)
        i = values.index(v) if v in values else 0
        player.set(**{attr: values[min(len(values) - 1, max(0, i + way))]})
    elif kind == "bool":
        player.set(**{attr: steps > 0})
    elif kind == "pattern":
        names = list(PATTERNS)
        name = pattern_name(getattr(player, attr))
        i = names.index(name) if name in names else 0
        player.set(**{attr: list(PATTERNS[names[min(len(names) - 1, max(0, i + way))]])})
    else:
        lo, hi, step = values
        v = min(hi, max(lo, getattr(player, attr) + step * way * (1 if abs(steps) == 1 else 4)))
        v = round(round(v / step) * step, 4) if step < 1 else int(round(v))
        if attr == "transpose":
            player.set_transpose(int(v))
        else:
            player.set(**{attr: v})


@component
def PlayerKnobs(cols: int = 5):
    """PLAYER and the active player's controls."""
    music = use_music()
    player = use_watch(lambda: music.player)
    kind = player.kind if player is not None else "OFF"
    choices = ("OFF",) + PLAYERS
    controls = CONTROLS.get(kind, [])
    values = use_watch(lambda: tuple(control_value(player, a, k, v) for _l, a, k, v in controls) if player else ())

    def pick(steps, fine):
        i = choices.index(kind)
        nxt = choices[min(len(choices) - 1, max(0, i + (1 if steps > 0 else -1)))]
        music.choose_player(None if nxt == "OFF" else nxt)

    def on_button(ev) -> bool:
        if ev.button == "X" and ev.kind == "press" and player is not None:
            player.clear()
            return True
        return False

    cards = [KnobCard("PLAYER", choices.index(kind) / (len(choices) - 1), kind, focusable=True,
                      focus_id="player:kind", adjust="hold", on_adjust=pick, on_button=on_button)]
    for (label, attr, k, v), (norm, text) in zip(controls, values):
        cards.append(KnobCard(label, norm, text, focusable=True, focus_id=f"player:{attr}", adjust="hold",
                              on_adjust=lambda steps, fine, a=attr, k=k, v=v: adjust_control(player, a, k, v, steps),
                              key=f"{kind}:{attr}"))
    return Grid(*cards, cols=cols)


# -- pictures -----------------------------------------------------------------
def _keys(surf, rect, t, held, lit) -> None:
    """Two octaves of keys from the C at or below the lowest note shown."""
    notes = list(held) + ([lit] if lit is not None else [])
    low = (min(notes) // 12) * 12 if notes else 48
    low = min(low, 96)
    whites = [n for n in range(low, low + 25) if n % 12 in (0, 2, 4, 5, 7, 9, 11)]
    w = rect.width / len(whites)
    pos = {}
    for i, n in enumerate(whites):
        r = pygame.Rect(int(rect.left + i * w), rect.top, int(w) - 1, rect.height)
        pos[n] = r
        color = "accent_alt" if n == lit else "accent" if n in held else "text"
        pygame.draw.rect(surf, t.color(color), r)
    for n in range(low, low + 25):
        if n % 12 in (1, 3, 6, 8, 10) and n - 1 in pos:
            r = pygame.Rect(pos[n - 1].right - int(w * 0.3), rect.top, int(w * 0.6), int(rect.height * 0.6))
            color = "accent_alt" if n == lit else "accent" if n in held else "bg"
            pygame.draw.rect(surf, t.color(color), r)
    paint.label(surf, note_name(low), (rect.left + 2, rect.bottom - 14, 40, 12), "xs", "bg")


def _steps(surf, rect, t, pattern, now) -> None:
    n = len(pattern)
    if not n:
        return
    w = rect.width / n
    for i, on in enumerate(pattern):
        r = pygame.Rect(int(rect.left + i * w) + 1, rect.top, max(2, int(w) - 2), rect.height)
        here = now is not None and now % n == i
        pygame.draw.rect(surf, t.color("accent" if here else ("text" if on else "track")), r,
                         0 if (on or here) else 1, border_radius=2)


@component
def PlayerView(height: int = 120):
    """What the active player is doing."""
    music = use_music()
    audio = use_audio()
    t = use_theme()
    player = use_watch(lambda: music.player)
    eng = audio.engine
    latency = music.transport.latency

    def state():
        if player is None:
            return None
        lit = player.last_played
        lit = lit[0] if lit and lit[1] <= eng.frames - latency < lit[2] else None
        base = (player.kind, tuple(player.held), lit, player.now_step(eng.frames - latency))
        if player.kind == "TOMBOLA":
            return base + (round(player.angle, 3), tuple((round(b[0], 3), round(b[1], 3)) for b in player.balls))
        if player.kind == "HOLD":
            return base + (tuple(sorted(player.on)), player.transpose)
        if player.kind == "SKETCH":
            return base + (round(music.transport.position(), 2), tuple(tuple(d) for d in player.drawn))
        if player.kind == "ENDLESS":
            return base + (tuple(player.notes), player.recording)
        return base

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))
        if player is None:
            paint.label(surf, "no player: keys play as they are", inner, "sm", "muted", align="center")
            return
        head = t.font("xs").get_height() + 2
        st = state()
        lit, now = st[2], st[3]
        title = player.kind
        if player.kind == "ENDLESS" and player.recording:
            title += f"  REC {len(player.notes)}"
        paint.label(surf, title, (inner.left, inner.top, inner.width, head), "xs", "text")
        body = pygame.Rect(inner.left, inner.top + head + 2, inner.width, inner.height - head - 2)
        if player.kind == "TOMBOLA":
            _tombola(surf, body, t, player, lit)
        elif player.kind == "SKETCH":
            _roll(surf, body, t, player, music.transport.position(), None, music.playing)
        else:
            held = set(player.on) if player.kind == "HOLD" else set(player.held)
            if player.kind == "HOLD":
                held = {n + player.transpose for n in held}
            keys = pygame.Rect(body.left, body.top, body.width, int(body.height * 0.62))
            _keys(surf, keys, t, held, lit)
            row = pygame.Rect(body.left, keys.bottom + 6, body.width, body.bottom - keys.bottom - 6)
            if player.kind == "ARPEGGIO":
                _steps(surf, row, t, player.pattern, None if now is None else now - getattr(player, "_pattern_origin", 0))
            elif player.kind == "ENDLESS" and player.notes:
                _steps(surf, row, t, [x is not None for x in player.notes],
                       None if now is None else player.order(now))
            elif player.kind == "FINGER":
                keys_held = list(player.held)
                pat = player.pattern_of(keys_held[-1]) if keys_held else []
                _steps(surf, row, t, [bool(s) for s in pat[:player.length]], now)
            elif player.kind == "HOLD":
                paint.label(surf, f"BREAK {note_name(player.breakpoint)}   TRANSPOSE {player.transpose:+d}", row,
                            "xs", "muted")

    return Draw(painter, watch=state, height=height)


def _tombola(surf, rect, t, player, lit) -> None:
    r = min(rect.width, rect.height) / 2 - 2
    cx, cy = rect.centerx, rect.centery
    pts = [(cx + r * x, cy - r * y) for (x, y), _ in player.walls()]
    pygame.draw.polygon(surf, t.color("text"), pts, 2)
    rad = max(3, int(r * player.RADIUS))
    for b in list(player.balls):
        color = "accent_alt" if b[4] == lit else "accent"
        pygame.draw.circle(surf, t.color(color), (int(cx + r * b[0]), int(cy - r * b[1])), rad)


def _roll(surf, rect, t, player, beat, cursor, playing=False) -> None:
    """Sketch's notes over its bars; the playhead; a cursor (beat, note) if given."""
    notes = [d[2] for d in player.drawn] + ([cursor[1]] if cursor else [])
    mid = (min(notes) + max(notes)) // 2 if notes else 60
    span = 24
    low = mid - span // 2
    beats = player.beats
    row_h = rect.height / span

    def xy(b, n):
        return rect.left + int(b / beats * rect.width), rect.bottom - int((n - low + 1) * row_h)

    for bar in range(int(player.bars) + 1):
        x = rect.left + int(bar * 4 / beats * rect.width)
        pygame.draw.line(surf, t.color("track"), (x, rect.top), (x, rect.bottom), 1)
    for n in range(low, low + span):
        if n % 12 == 0:
            y = xy(0, n)[1] + int(row_h)
            pygame.draw.line(surf, t.color("track"), (rect.left, y), (rect.right, y), 1)
    for start, length, n, _v in player.drawn:
        x, y = xy(start, n)
        pygame.draw.rect(surf, t.color("accent"), (x, y, max(2, int(length / beats * rect.width) - 1),
                                                   max(2, int(row_h) - 1)))
    if cursor is not None:
        x, y = xy(cursor[0], cursor[1])
        pygame.draw.rect(surf, t.color("text"), (x - 1, y - 1, max(4, int(player.step_beats() / beats * rect.width) + 2),
                                                 max(4, int(row_h) + 2)), 1)
        paint.label(surf, note_name(cursor[1]), (rect.right - 40, rect.top, 40, 12), "xs", "muted", align="right")
    if beat is not None and playing:
        x = rect.left + int((beat % beats) / beats * rect.width)
        pygame.draw.line(surf, t.color("accent_alt"), (x, rect.top), (x, rect.bottom), 1)


@component
def SketchPad(height: int = 140):
    """Sketch's notes with a cursor to draw and erase them (see the module's doc)."""
    music = use_music()
    t = use_theme()
    player = use_watch(lambda: music.player)
    cursor = use_ref(lambda: [0.0, 60])
    a_down = use_ref(lambda: [False, None])        # A held, the note drawn while it is
    if player is None or player.kind != "SKETCH":
        return Text("choose SKETCH on the PLAYER knob", style="note")

    def state():
        return (tuple(cursor.current), tuple(tuple(d) for d in player.drawn), round(music.transport.position(), 2),
                music.playing)

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))
        _roll(surf, inner, t, player, music.transport.position(), tuple(cursor.current), music.playing)

    def on_button(ev) -> bool:
        b = ev.button
        if b == "A":
            if ev.kind == "press":
                a_down.current[0] = True
                a_down.current[1] = player.draw(cursor.current[0], cursor.current[1])
            elif ev.kind == "release":
                a_down.current = [False, None]
            return True
        if ev.kind not in ("press", "repeat"):
            return False
        if b in ("LEFT", "RIGHT"):
            if a_down.current[0] and a_down.current[1] is not None:   # stretch the note just drawn
                item = a_down.current[1]
                player.set_length(item, item[1] + player.step_beats() * (1 if b == "RIGHT" else -1))
                return True
            step = player.step_beats()
            cursor.current[0] = (cursor.current[0] + step * (1 if b == "RIGHT" else -1)) % player.beats
        elif b in ("UP", "DOWN"):
            cursor.current[1] = max(0, min(127, cursor.current[1] + (1 if b == "UP" else -1)))
        elif b == "X" and ev.kind == "press":
            player.erase(cursor.current[0], cursor.current[1])
        else:
            return False
        return True

    return Column(Draw(painter, watch=state, height=height), focusable=True, focus_id="sketch:pad",
                  on_button=on_button)


@component
def TunerView(height: int = 110):
    """The input's note, large, and how far off it is on a needle. Starts
    the tuner while it is on screen."""
    from ...core.ui import use_effect
    audio = use_audio()
    t = use_theme()

    def start():
        if audio.has_input and audio.tuner is None:
            audio.start_tuner()
            return audio.stop_tuner
        return None
    use_effect(start, ())

    def state():
        tu = audio.tuner
        p = tu.pitch if tu is not None else None
        return (p.name, round(p.cents)) if p else None

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("md"), -2 * t.dim("md"))
        got = state()
        if not audio.has_input:
            paint.label(surf, "no input open", inner, "md", "muted", align="center")
            return
        name, cents = got if got else ("--", 0)
        paint.label(surf, name, (inner.left, inner.top, inner.width, inner.height - 24), "xl",
                    "accent" if got and abs(cents) <= 3 else "text", align="center")
        bar = pygame.Rect(inner.left, inner.bottom - 14, inner.width, 10)
        pygame.draw.rect(surf, t.color("track"), bar, border_radius=3)
        pygame.draw.line(surf, t.color("muted"), (bar.centerx, bar.top - 3), (bar.centerx, bar.bottom + 3), 1)
        if got:
            x = bar.centerx + int(cents / 50 * bar.width / 2)
            pygame.draw.rect(surf, t.color("accent" if abs(cents) <= 3 else "danger"), (x - 3, bar.top - 3, 6, 16))
        paint.label(surf, f"{cents:+d} ct" if got else "", (inner.left, inner.bottom - 30, 60, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)
