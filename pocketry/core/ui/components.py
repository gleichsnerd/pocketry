"""The component library: presentational pieces that take plain values and
work anywhere, including previews, then the app frame (`Header`, `Screen`).
Components bound to a service live with that service, e.g. pocketry.audio.ui.

Every component takes its look from style classes in the theme, named in
each docstring, so a theme can restyle it and an app can pass `style=` to
swap or extend the class.
"""
from __future__ import annotations

from .. import paint
from .runtime import (H, W, Box, Column, Draw, Row, Spacer, Text, component, use_app, use_rect, use_state,
                      use_theme, use_tick, use_watch)


# ---------------------------------------------------------------------------
# presentational
# ---------------------------------------------------------------------------
def Bar(value: float, bipolar: bool = False, style="bar", **props):
    """A value bar, 0..1. Bipolar bars fill from the centre. Class: bar.
    It lights up when it, or a box around it, has focus."""
    return Draw(lambda surf, rect, states: paint.bar(surf, rect, value, "focus" in states, bipolar),
                watch=lambda: (value, bipolar), style=style, **props)


def Knob(value: float, bipolar: bool = False, live=None, style="knob", **props):
    """A rotary dial, 0..1. Class: knob (sets its size). `live` is an
    optional function returning 0..1, or None, read every frame: where
    something else (an LFO) has moved the value to, shown as a dot. Only
    the dial repaints as it moves."""
    seen = {"live": None}

    def watch():
        seen["live"] = live() if live else None
        return (value, bipolar, None if seen["live"] is None else round(seen["live"] * 270))

    return Draw(lambda surf, rect, states: paint.dial(surf, rect, value, "focus" in states, bipolar, seen["live"]),
                watch=watch, style=style, **props)


def Meter(level, **props):
    """A level meter. `level` is linear peak amplitude, or a function
    returning it: a function is read every frame and the meter repaints
    itself when its reading moves, without re-rendering anything.
    A tall box is vertical."""
    read = level if callable(level) else (lambda: level)
    seen = {"v": None}

    def watch():
        seen["v"] = round(read(), 3)  # what is checked is exactly what gets painted
        return seen["v"]

    return Draw(lambda surf, rect, states: paint.meter(surf, rect, seen["v"] if seen["v"] is not None else read()),
                watch=watch, **props)


def Dot(color="accent", radius: int = 4):
    """A status light."""
    return Draw(lambda surf, rect, states: paint.dot(surf, rect.center, color, radius),
                watch=lambda: (color, radius), width=radius * 2 + 2, height=radius * 2 + 2)


@component
def Button(label, on_press=None, variant: str = "", focus_id=None, **props):
    """A focusable button. Classes: button, button.label, plus
    button.<variant> if you pass a variant and define that class."""
    cls = "button" + (f" button.{variant}" if variant else "")
    return Box(Text(label, style="button.label"), style=cls, focusable=True,
               focus_id=focus_id, on_press=on_press, **props)


@component
def Tabs(titles, active: int = 0):
    """Page tabs with the active one underlined. Classes: tabs, tab, tab.label."""
    return Row([Box(Text(t, style="tab.label"), style="tab", active=i == active, key=t)
                for i, t in enumerate(titles)], style="tabs")


def ListItem(label, right: str = "", variant: str = "", active: bool = False, **props):
    """One row of a list. Classes: item, item.label, item.right, and
    item.label.<variant> (the built-in variant is "folder")."""
    label_cls = "item.label" + (f" item.label.{variant}" if variant else "")
    return Row(Text(label, style=label_cls), right and Text(right, style="item.right"),
               style="item", active=active, **props)


@component
def List(items, on_select=None, index=None, on_change=None, empty: str = "(nothing here)",
         focus_id: str = "list"):
    """A scrolling list that only builds the rows it can show, so long
    folders stay cheap. `items` are labels or (label, right, variant)
    tuples. Up/down move, A calls `on_select(i)`. Leave `index` unset to
    let the list keep its own position. Classes: list, list.rows, item."""
    t = use_theme()
    own, set_own = use_state(0)
    rect = use_rect()
    controlled = index is not None
    count = len(items)
    cur = min(max(index if controlled else own, 0), max(0, count - 1))

    def go(i: int) -> None:
        if not controlled:
            set_own(i)
        if on_change:
            on_change(i)

    def on_button(ev) -> bool:
        if ev.kind == "release" or not count:
            return False
        if ev.button == "UP":
            go((cur - 1) % count)
        elif ev.button == "DOWN":
            go((cur + 1) % count)
        elif ev.button == "A" and ev.kind == "press" and on_select:
            on_select(cur)
        else:
            return False
        return True

    if not count:
        return Column(Text(empty, style="note"), style="center", focusable=True, focus_id=focus_id,
                      on_button=on_button)
    pitch = t.dim("row") + t.dim(t.styles["list.rows"].get("gap"))
    visible = max(1, (rect.height + pitch - t.dim("row")) // pitch) if rect else 1
    first = paint.scroll_window(count, cur, visible)
    rows = []
    for i in range(first, min(count, first + visible)):
        it = items[i]
        label, right, variant = (it, "", "") if isinstance(it, str) else (tuple(it) + ("", ""))[:3]
        rows.append(ListItem(label, right, variant, active=i == cur, key=i))
    bar = Draw(lambda surf, r, states: paint.scrollbar(surf, r, first, visible, count),
               watch=lambda: (first, visible, count), width=3)
    return Row(Column(rows, style="list.rows"), count > visible and bar, style="list",
               focusable=True, focus_id=focus_id, autofocus=True, on_button=on_button)


@component
def TextField(value: str):
    """A single-line entry box with a blinking cursor. Classes: field, field.text."""
    cursor = "_" if use_tick(0.5) % 2 == 0 else " "
    return Row(Text(value + cursor, style="field.text"), style="field")


def Waveform(peaks, playhead=None, title: str = "", **props):
    """A min/max waveform. `peaks` holds one (min, max) pair per pixel
    column. `playhead` is a position 0..1, or a function returning one: a
    function is read every frame, and as it moves only two thin strips are
    repainted (where the line was and where it is now)."""
    read = playhead if callable(playhead) else (lambda: playhead)
    seen = {"v": None, "set": False}  # the value that was polled is the value that gets drawn

    def watch():
        v = read()
        seen["v"], seen["set"] = v, True
        return (id(peaks), None if v is None else round(v * 4000), title)

    def painter(surf, rect, states) -> None:
        paint.waveform(surf, rect, peaks, seen["v"] if seen["set"] else read(), title)

    def strips(rect, old, new):
        if old[0] != new[0] or old[2] != new[2] or old[1] is None or new[1] is None:
            return None  # a different wave or title: repaint it all
        inner = rect.inflate(-2 * paint.pad_sm(), -2 * paint.pad_sm())
        return [(inner.left + int(min(1.0, max(0.0, v / 4000)) * (inner.width - 1)) - 2, rect.top, 6, rect.height)
                for v in (old[1], new[1])]

    return Draw(painter, watch=watch, damage=strips, **props)


def ValueRow(label, value: float, text: str, tag: str = "", tag_danger: bool = False,
             bipolar: bool = False, **props):
    """A labelled value bar with a readout. Classes: param, param.label,
    param.value, param.tag, bar."""
    tag_cls = "param.tag" + (" param.tag.danger" if tag_danger else "")
    return Row(Text(label, style="param.label"), Bar(value, bipolar), Text(tag, style=tag_cls),
               Text(text, style="param.value"), style="param", **props)


def KnobCard(label, value: float, text: str, bipolar: bool = False, live=None, **props):
    """A knob with its name above and readout below. Classes: card, knob,
    knob.label, knob.value. `live` as for Knob."""
    return Column(Text(label, style="knob.label"), Knob(value, bipolar, live), Text(text, style="knob.value"),
                  style="card", **props)


def Grid(*children, cols: int = 4):
    """Children in rows of `cols`; cells share the width equally if their
    class has flex (as `card` does). Classes: grid, grid.row."""
    cells = [c for c in children if c is not None and c is not False]
    rows = []
    for i in range(0, len(cells), cols):
        row = list(cells[i:i + cols])
        row += [Spacer(key=f"pad{n}") for n in range(cols - len(row))]
        rows.append(Row(row, style="grid.row", key=i))
    return Column(rows, style="grid")


# ---------------------------------------------------------------------------
# the app frame
# ---------------------------------------------------------------------------
@component
def Header(title: str = ""):
    """App name, screen title, and whatever status widgets services have
    added with `app.add_status` (the audio service adds lights and meters).
    Classes: header, header.name, header.title, header.status."""
    app = use_app()
    count = use_watch(lambda: len(app.status_items))
    return Row(Text(app.name, style="header.name"),
               Text(title, style="header.title"),
               [app.status_items[i]() for i in range(count)],
               style="header")


@component
def Screen(*children, title: str = "", hints: str = "", on_button=None, **body_style):
    """The app frame: header, a body for your content, and a hint line.
    `on_button` sees any button the focused control did not use.
    Classes: screen, body, footer."""
    return Column(Header(title), Column(*children, style="body", **body_style),
                  Text(hints, style="footer"), style="screen", width=W, height=H, on_button=on_button)


@component
def BatteryStatus(every: float = 20.0):
    """The battery's charge in the header ("+" while charging), read every
    `every` seconds; red below 15%."""
    from ..autosave import battery
    use_tick(every)
    found = battery()
    if found is None:
        return None
    pct, charging = found
    return Text(f"{pct}%{'+' if charging else ''}", style="header.load" if pct >= 15 or charging else "seq.rec")
