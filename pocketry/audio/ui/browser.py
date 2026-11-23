"""SampleBrowser: the sample library on screen.

    app.push(SampleBrowser("Sample for grain", on_pick=lambda path: ...))

Three views (L1/R1): every sample, favourites, recently used. SELECT
searches by name and folder. The highlighted sample shows its overview
waveform; Y auditions it (outside the mixer), and with auto-audition on,
moving to a sample plays it. A picks it, X has the rest: favourite,
rescan, auto-audition, and a plain file browser for anything outside the
library (a USB stick, say).

Built only from public pieces (use_audio, the library, core components),
so an app can lay out its own browser the same way.
"""
from __future__ import annotations

from ...core.settings import use_setting
from ...core.ui import (Column, FileBrowser, List, Menu, Row, Screen, Tabs, Text, TextEntry, Waveform, component,
                       use_app, use_effect, use_rect, use_state, use_theme, use_watch)
from ..host.params import NOTE_NAMES
from ..host.samples import EXTENSIONS
from .views import use_audio

VIEWS = ("ALL", "FAVORITES", "RECENT")
AUTO_KEY = "library.auto_audition"


def describe(info) -> str:
    """One line about a sample: where it is and what it is."""
    if info.error:
        return f"{info.name}: cannot read"
    where = f"{info.folder}/" if info.folder else ""
    ch = "stereo" if info.channels == 2 else "mono" if info.channels == 1 else f"{info.channels}ch"
    key = ""
    if info.pitch is not None and info.pitch_confidence >= 0.85:
        n = round(info.pitch)
        key = f"   {NOTE_NAMES[n % 12]}{n // 12 - 1} {(info.pitch - n) * 100:+.0f}ct"
    tags = ("   #" + " #".join(info.tags)) if info.tags else ""
    return f"{info.root}/{where}{info.name}   {info.sample_rate / 1000:g} kHz {ch}   peak {info.peak_db:.0f} dB{key}{tags}"


def short_time(seconds: float) -> str:
    if seconds >= 60:
        return f"{int(seconds // 60)}:{int(seconds % 60):02d}"
    return f"{seconds:.1f}s" if seconds >= 1 else f"{int(seconds * 1000)}ms"


@component
def SampleOverview(info, height: int = 70):
    """A library sample's stored waveform, with the audition playhead while
    it is being heard. Draws from the index: nothing is read from disk."""
    lib = use_audio().library
    t = use_theme()
    rect = use_rect()
    cols = max(1, rect.width - 2 * t.dim("sm")) if rect else 1
    if info is None:
        return Column(Text("no samples here", style="note"), bg="surface", radius="lg", justify="center",
                      height=height)

    def playhead():
        return lib.audition_position() if lib.auditioning == info.key else None

    return Waveform(info.overview(cols), playhead, describe(info), height=height)


@component
def SampleBrowser(title: str = "Samples", on_pick=None, exts=EXTENSIONS):
    """Browse the library; `on_pick(path)` is called with the chosen file
    (and the browser closes). Without it, A auditions."""
    app, audio = use_app(), use_audio()
    lib = audio.library
    use_watch(lambda: lib.version)
    scanning = use_watch(lambda: lib.progress if lib.scanning and lib.progress[1] else None)  # files to read
    view, set_view = use_state(0)
    text, set_text = use_state("")
    row, set_row = use_state(0)
    auto, set_auto = use_setting(AUTO_KEY, False)
    use_effect(lambda: lib.scan(background=True), ())  # pick up what changed since the last look

    if VIEWS[view] == "FAVORITES":
        items = lib.query(text, favorites=True)
    elif VIEWS[view] == "RECENT":
        items = lib.query(text, recent=True)
    else:
        items = lib.query(text)
    row = min(row, max(0, len(items) - 1))
    current = items[row] if items else None

    def hear(info) -> None:
        if info is None or info.error:
            return
        if lib.auditioning == info.key:
            lib.stop_audition()
        else:
            lib.audition(info, done=lambda err: err and app.toast(f"Cannot play: {err}"))

    def move(i: int) -> None:
        set_row(i)
        if auto and 0 <= i < len(items):
            lib.audition(items[i])

    def choose(i: int) -> None:
        info = items[i]
        if on_pick is None:
            hear(info)
            return
        lib.stop_audition()
        app.pop()
        on_pick(info.path)

    def browse_files() -> None:
        def picked(path):
            app.pop()  # the library browser too: the file browser has closed itself
            on_pick(path)
        app.push(FileBrowser("Any file", None, exts, picked if on_pick else None))

    def actions() -> None:
        items_ = []
        if current is not None:
            items_.append(("Remove from favorites" if current.favorite else "Add to favorites",
                           lambda: lib.toggle_favorite(current)))
            items_.append(("Tag...", lambda: app.push(TextEntry(
                "Tags (words)", " ".join(current.tags).upper(),
                lambda s: lib.set_tags(current, s.split())))))
        for t in lib.all_tags()[:8]:
            items_.append((f"Show #{t}", lambda t=t: (set_text(t), set_row(0))))
        items_.append((f"Auto-audition: {'on' if auto else 'off'}", lambda: set_auto(not auto)))
        items_.append(("Search..." if not text else "Clear search", search if not text else lambda: set_text("")))
        items_.append(("Rescan library", lambda: lib.scan(background=True)))
        items_.append(("Browse files", browse_files))
        app.push(Menu("Samples", items_, dismiss="before"))

    def search() -> None:
        app.push(TextEntry("Search", text.upper(), lambda s: (set_text(s.strip().lower()), set_row(0))))

    def switch(step: int) -> None:
        set_view((view + step) % len(VIEWS))
        set_row(0)

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "B":
            lib.stop_audition()
            app.pop()
        elif ev.button == "Y":
            hear(current)
        elif ev.button == "X":
            actions()
        elif ev.button == "SELECT":
            search()
        elif ev.button in ("L1", "R1"):
            switch(-1 if ev.button == "L1" else 1)
        else:
            return False
        return True

    status = f"indexing {scanning[0]}/{scanning[1]}" if scanning else f"{len(items)} samples"
    if text:
        status = f'"{text}"   ' + status
    empty = {"FAVORITES": "no favorites yet: X to add one", "RECENT": "nothing loaded yet"}.get(
        VIEWS[view], "no samples: put WAV, FLAC or MP3 files in the samples folder")
    rows = [((f"{i.folder}/" if i.folder else "") + i.name, ("* " if i.favorite else "") + ("?" if i.error else short_time(i.seconds)),
             "") for i in items]
    return Screen(Tabs(VIEWS, view),
                  Row(Text(status, style="caption", flex=1)),
                  List(rows, on_select=choose, index=row, on_change=move, empty=empty),
                  SampleOverview(current, key="overview"),
                  title=title, on_button=on_button,
                  hints=("A load" if on_pick else "A hear") + "   Y hear   X more   L1/R1 view   SELECT search")
