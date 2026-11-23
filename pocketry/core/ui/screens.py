"""Ready-made screens, each an ordinary component built from the library.
Read them as examples of how to write your own.

Button conventions:
  d-pad  move / adjust        A  confirm        B  back
  X      context action       Y  hold for fine adjustment
  L1/R1  previous / next page SELECT  MIDI learn    START  main menu
"""
from __future__ import annotations

import time
from pathlib import Path

import pygame

from ..files import FileError, human_size
from ..input import BUTTONS
from .components import Button, List, Screen, TextField
from .runtime import (Column, Row, Text, component, use_app, use_effect, use_frame, use_ref, use_state,
                   use_tick, use_tree, use_watch)


@component
def Menu(title, items, dismiss: str = "after"):
    """A list of (label, callback); `items` may be a function for menus that
    change. With dismiss="after" the menu closes once a callback returns,
    unless it returned True or opened another screen. With "before" it
    closes first, so whatever the callback opens replaces it."""
    app = use_app()
    tree = use_tree()
    if callable(items):  # a changing menu: follow its labels
        use_watch(lambda: [label for label, _cb in items()])
    rows = items() if callable(items) else items

    def choose(i: int) -> None:
        callback = rows[i][1]
        if dismiss == "before":
            app.pop()
            callback()
        elif not callback() and app.top is tree:
            app.pop()

    def on_button(ev) -> bool:
        if ev.kind == "press" and ev.button in ("B", "START"):
            app.pop()
            return True
        return False

    return Screen(List([label for label, _cb in rows], on_select=choose),
                  title=title, hints="A select   B back", on_button=on_button)


@component
def TextEntry(title, initial, on_done, max_len: int = 32):
    """An on-screen keyboard. START accepts, SELECT cancels."""
    app = use_app()
    value, set_value = use_state(str(initial)[:max_len])
    keys = ["ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ0123", "456789-_.+"]

    def type_key(ch: str):
        return lambda: set_value(lambda v: (v + ch)[:max_len])

    def on_button(ev) -> bool:
        if ev.kind == "release":
            return False
        if ev.button == "B":
            set_value(lambda v: v[:-1])
        elif ev.button == "X":
            set_value(lambda v: (v + " ")[:max_len])
        elif ev.kind != "press":
            return False
        elif ev.button == "START":
            app.pop()
            if value.strip():
                on_done(value.strip())
        elif ev.button == "SELECT":
            app.pop()
        else:
            return False
        return True

    return Screen(TextField(value),
                  Column([Row([Button(ch, type_key(ch), focus_id=f"key:{ch}", key=ch) for ch in row],
                              style="keys.row", key=row) for row in keys], style="keys"),
                  title=title, hints="A type   B delete   X space   START done   SELECT cancel",
                  on_button=on_button, gap="lg", padding=["lg", "xl"])


@component
def FileBrowser(title, start=None, exts=None, on_pick=None):
    """Browse the app's folders. With `on_pick`, choosing a file calls it
    and closes; without it this is a file manager. X opens file actions."""
    app = use_app()
    files = app.files
    path, set_path = use_state(Path(start) if start else None)  # None = list of locations
    row, set_row = use_state(0)
    stamp, set_stamp = use_state(0)  # bumped to re-read the folder after a change
    use_tick(2.0)                    # and re-read now and then: a USB stick may appear
    error = ""
    if path is None:
        files.add_removable()
        entries = [(label, root, True, "") for label, root in files.roots.items()]
    else:
        try:
            entries = [(e.name + ("/" if e.is_dir else ""), e.path, e.is_dir,
                        "" if e.is_dir else human_size(e.size)) for e in files.listdir(path, exts)]
        except FileError as exc:
            entries, error = [], str(exc)
    row = min(row, max(0, len(entries) - 1))

    def refresh() -> None:
        set_stamp(stamp + 1)

    def go(new_path) -> None:
        set_path(lambda _old: new_path)
        set_row(0)

    def up() -> None:
        if path is None:
            app.pop()
        else:
            go(None if path.resolve() == files.root_of(path) else path.parent)

    def choose(i: int) -> None:
        _name, target, is_dir, _size = entries[i]
        if is_dir:
            go(target)
        elif on_pick:
            app.pop()
            on_pick(target)
        else:
            actions()

    def guarded(fn):
        def run(*args):
            try:
                fn(*args)
            except (FileError, OSError) as exc:
                app.toast(str(exc))
            refresh()
        return run

    def actions() -> None:
        cur = entries[row][1] if entries else None
        items = []
        if cur is not None:
            items.append(("Rename", lambda: app.push(TextEntry(
                "Rename", cur.stem.upper(), guarded(lambda name: files.rename(cur, name))))))
            items.append(("Duplicate", guarded(lambda: files.duplicate(cur))))
            for label, root in files.roots.items():
                if not label.startswith("USB:") and cur.is_file() and files.root_of(cur) != root:
                    items.append((f"Copy to {label}", guarded(lambda root=root: (
                        files.copy_into(cur, root), app.toast("Copied")))))
            def delete():
                trashed = files.delete(cur)
                where = {"now": trashed, "was": cur}

                def undo():  # back out of the trash (gone if the trash was emptied since)
                    if where["now"].exists():
                        where["was"] = files.restore(where["now"], cur)
                    refresh()

                def redo():
                    if where["was"].exists():
                        where["now"] = files.delete(where["was"])
                    refresh()

                app.history.record(f"delete {cur.name}", undo, redo)
                app.toast("Moved to trash")
            items.append(("Delete (to trash)", guarded(delete)))
        items.append(("New folder", lambda: app.push(TextEntry(
            "New folder", "", guarded(lambda name: files.mkdir(path, name))))))
        items.append(("Empty trash", guarded(lambda: app.toast(f"Removed {files.empty_trash()} items"))))
        app.push(Menu("File actions", items, dismiss="before"))

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "B":
            up()
        elif ev.button == "X" and path is not None:
            actions()
        else:
            return False
        return True

    free = ""
    if path is not None:
        try:
            free = human_size(files.free_bytes(path)) + " free"
        except (FileError, OSError):
            pass
    return Screen(Row(Text("Locations" if path is None else str(path), style="caption", flex=1),
                      Text(free, style="caption")),
                  List([(name, size, "folder" if is_dir else "") for name, _p, is_dir, size in entries],
                       on_select=choose, index=row, on_change=set_row, empty=error or "(empty)"),
                  title=title, on_button=on_button,
                  hints=("A choose" if on_pick else "A open") + "   B up   X actions")


@component
def ButtonMapper(on_done=None):
    """Asks for each button once and saves the result, so an app works on a
    handheld nobody has tested it on."""
    app = use_app()
    timeout = 6.0
    st = use_ref(lambda: {"i": 0, "joymap": {"buttons": {}, "hat": False, "axes": {}},
                          "deadline": time.monotonic() + timeout, "quiet": 0.0, "done": False})
    s = st.current

    def advance(count: int = 1) -> None:
        s["i"] += count
        now = time.monotonic()
        s["deadline"], s["quiet"] = now + timeout, now + 0.25
        if s["i"] >= len(BUTTONS) and not s["done"]:
            s["done"] = True
            app.input.save_mapping(s["joymap"])
            app.pop()
            app.toast("Buttons saved")
            if on_done:
                on_done()

    def raw(ev) -> bool:
        if s["done"] or time.monotonic() < s["quiet"]:
            return True
        want = BUTTONS[s["i"]]
        if ev.type == pygame.KEYDOWN:
            advance()  # keyboards are already mapped; any key skips
        elif ev.type == pygame.JOYBUTTONDOWN:
            if str(ev.button) not in s["joymap"]["buttons"]:
                s["joymap"]["buttons"][str(ev.button)] = want
                advance()
        elif ev.type == pygame.JOYHATMOTION and ev.value != (0, 0) and want in BUTTONS[:4]:
            s["joymap"]["hat"] = True
            advance(4 - s["i"])  # the hat covers all four directions
        elif ev.type == pygame.JOYAXISMOTION and abs(ev.value) > 0.7:
            pair = s["joymap"]["axes"].setdefault(str(ev.axis), ["", ""])
            side = 0 if ev.value < 0 else 1
            if not pair[side]:
                pair[side] = want
                advance()
        return True

    def capture():
        app.input.raw_listener = raw

        def release() -> None:
            app.input.raw_listener = None
        return release

    def tick() -> None:
        if not s["done"] and time.monotonic() > s["deadline"]:
            advance()

    use_effect(capture, ())  # take raw input while this screen exists
    use_frame(tick)          # every frame: skip a button nobody pressed
    use_watch(lambda: (s["i"], s["done"]))   # show the next button when one is captured
    use_tick(0.25)                           # and keep the countdown moving
    if s["done"]:
        return Screen(title="Button setup")
    left = max(0.0, s["deadline"] - time.monotonic())
    return Screen(Column(Text("Press", style="title"), Text(BUTTONS[s["i"]], style="hero"),
                         Text(f"{s['i'] + 1} of {len(BUTTONS)}   skipping in {left:.0f}s", style="note"),
                         style="center"),
                  title="Button setup", hints="press the button shown, or wait to skip it")
