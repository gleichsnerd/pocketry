"""Using sample packs: the browser, and what each kind of file becomes.

    app.push(PackBrowser("~/packs/Night Bundle"))

Tabs pick the kind (ALL, LOOPS, ONE-SHOTS, MIDI, TEXTURES, STARTERS); L2/R2
the role (chord, bass, pad ...); Y shows only what fits the song's key. A
plays the file: a loop at the song's tempo (a sampler stretching it), the
rest as it is; A again or B stops it. X (or START's menu) does something
with it:

  LOOPS      onto a new track, sliced on its own grid so it follows the
             song's tempo (`use_loop`); its MIDI onto a track too
  ONE-SHOTS  onto the keys of a new sampler (`use_oneshot`)
  MIDI       onto a track (`use_midi`)
  TEXTURES   and any sound: into a drone's SAMPLE 1-4 (`use_in_drone`)
  STARTERS   the lot: every stem sliced onto its track, the MIDI onto
             tracks of their own, the song at its tempo (`use_starter`)

and any item with a tempo or key can set the song's.

The `use_*` functions work without the screen.
"""
from __future__ import annotations

from pathlib import Path

from ...core.ui import Column, List, Menu, Screen, Tabs, Text, component, use_app, use_effect, use_ref, use_state
from ..host.packs import SHARP_NAMES, Pack
from .views import use_audio

KINDS = [("ALL", None), ("LOOPS", "loop"), ("ONE-SHOTS", "oneshot"), ("MIDI", "midi"), ("TEXTURES", "texture"),
         ("STARTERS", "starter")]


def _ensure(audio, lib: str) -> None:
    if lib not in getattr(audio, "_loaded_plugins", set()):
        try:
            audio.load_plugin(lib)
        except Exception:  # noqa: BLE001 -- already loaded
            pass
        audio.__dict__.setdefault("_loaded_plugins", set()).add(lib)


def _new_slot(audio, module: str, base: str) -> str:
    _ensure(audio, f"pk_{module}")
    taken = {s.key for s in audio.engine.slots}
    key, n = base, 2
    while key in taken:
        key, n = f"{base}{n}", n + 1
    audio.add(module, key)
    return key


def _tracks(made) -> str:
    return f"{len(made)} track{'s' if len(made) != 1 else ''} made"


def _name(item) -> str:
    return (item.role or item.kind or "loop").replace(" ", "")


def use_loop(music, item, slot: str | None = None, with_midi: bool = True) -> list:
    """A loop onto a track: a new sampler (or `slot`) holding it, sliced on
    the loop's own grid (its BPM from the name; else the tempo becomes the
    loop's), and its MIDI, if it has one, onto a track playing a prism."""
    audio = music.audio
    slot = slot or _new_slot(audio, "sampler", _name(item))
    audio.load_sample(slot, item.path)
    track = music.slice_to_track(slot, track=slot, how="beats" if item.role in ("chord", "pad", "texture") else
                                 "transients", loop_bpm=item.bpm, fit_tempo=item.bpm is None)
    made = [track]
    if with_midi and item.midi:
        made += use_midi(music, item.midi)
    return made


def use_midi(music, path, slot: str | None = None) -> list:
    """A MIDI file onto tracks playing `slot` (a new prism if none)."""
    slot = slot or _new_slot(music.audio, "prism", "midi")
    return music.import_midi(path, slot=slot, set_tempo=False)


def use_oneshot(audio, item, slot: str | None = None) -> str:
    """A one-shot across the keys of a new sampler (or `slot`), at its own
    pitch where its name says one."""
    from ..host import multisample as ms
    from ..host.pitch import detect
    slot = slot or _new_slot(audio, "sampler", _name(item))
    audio.load_sample(slot, item.path)
    root = ms.root_from_name(str(item.path))
    if root is None:
        found = detect(audio.samples[slot])
        root = found.nearest if found is not None else 60
    audio.params.set(f"{slot}.mode", 0)
    audio.params.set(f"{slot}.root", root)
    return slot


def use_in_drone(audio, item, slot: str | None = None, which: int = 1) -> str:
    """Any sound into a drone's SAMPLE `which`, that source set to play it."""
    if slot is None:
        drones = [s.key for s in audio.engine.slots if s.module.id == "drone"]
        slot = drones[0] if drones else _new_slot(audio, "drone", "drone")
    audio.load_drone_sample(slot, item.path, which)
    audio.params.set(f"{slot}.s{which}_type", 6 + which)
    if audio.params[f"{slot}.s{which}_level"].value <= 0:
        audio.params.set(f"{slot}.s{which}_level", 0.6)
    return slot


def use_starter(music, parts: list) -> list:
    """A song starter: the tempo its parts say, then every stem sliced onto a
    track of its own and every MIDI part onto one."""
    bpm = next((p.bpm for p in parts if p.bpm), None)
    if bpm:
        music.set_bpm(bpm)
    made = []
    for p in parts:
        if p.kind == "midi":
            if p.midi is None:  # paired MIDI comes with its stem
                made += use_midi(music, p.path)
        elif p.kind in ("starter", "loop"):
            made += use_loop(music, p, with_midi=True)
    return made


def set_song_from(music, item) -> str:
    """The song's tempo, and its transposer's key, from an item's name."""
    said = []
    if item.bpm:
        music.set_bpm(item.bpm)
        said.append(f"{item.bpm:g} BPM")
    if item.key:
        minor = item.key.endswith("m")
        root = SHARP_NAMES.index(item.key[:-1] if minor else item.key)
        music.set_transpose(key=root, scale="MINOR" if minor else "MAJOR")
        said.append(item.key)
    return ", ".join(said) or "nothing to set"


# ---------------------------------------------------------------------------
# the browser
# ---------------------------------------------------------------------------
@component
def PackBrowser(folder):
    app, audio = use_app(), use_audio()
    music = app.service("music") if "music" in app.services else None
    pack = use_ref(None)
    if pack.current is None:
        pack.current = Pack.scan(folder)
    pk = pack.current
    tab, set_tab = use_state(0)
    role_i, set_role = use_state(0)
    fits, set_fits = use_state(False)
    row, set_row = use_state(0)
    playing = use_ref(None)
    roles = [None] + pk.roles()

    def song_key():
        if music is None:
            return None
        tr = music.sequencer.transposer
        try:
            return SHARP_NAMES[int(tr.key) % 12] + ("m" if str(tr.scale).upper() == "MINOR" else "")
        except (AttributeError, TypeError, ValueError):
            return None

    kind = KINDS[tab][1]
    if kind == "starter":
        starters = pk.starters
        rows_src = [(name, parts) for name, parts in sorted(starters.items())]
        items = [(name, f"{len(parts)} parts  " + next((f"{p.bpm:g} bpm" for p in parts if p.bpm), ""), "folder")
                 for name, parts in rows_src]
    else:
        found = pk.query(kind=kind, role=roles[role_i % len(roles)], fits=song_key() if fits else None)
        rows_src = found
        items = [(it.name, it.detail) for it in found]

    def stop_preview():
        if playing.current is not None:
            audio.engine.note_off(playing.current[1], slot=audio.engine.slot("_preview").index)
            playing.current = None

    use_effect(lambda: stop_preview, ())

    def preview(i: int) -> None:
        if not rows_src:
            return
        it = rows_src[i] if kind != "starter" else rows_src[i][1][0]
        if it.kind in ("midi", "preset"):
            app.toast("MIDI and presets play through an instrument: X to use it")
            return
        was = playing.current
        stop_preview()
        if was is not None and was[0] == it.path:
            return  # A again: stopped
        if "_preview" not in {s.key for s in audio.engine.slots}:
            _ensure(audio, "pk_sampler")
            audio.add("sampler", "_preview")
        audio.load_sample("_preview", it.path)
        p = audio.params
        p.set("_preview.mode", 0)
        p.set("_preview.root", 60)
        p.set("_preview.oneshot", 1)
        bpm_now = music.sequencer.transport.bpm if music else None
        if it.bpm and bpm_now:  # a loop at the song's tempo: speed apart from pitch
            p.set("_preview.play", 1)
            p.set("_preview.speed", max(p["_preview.speed"].spec.min, min(p["_preview.speed"].spec.max, bpm_now / it.bpm)))
        else:
            p.set("_preview.play", 0)
        audio.engine.note_on(60, 0.9, slot=audio.engine.slot("_preview").index)
        playing.current = (it.path, 60)

    def act(i: int) -> None:
        if not rows_src:
            return
        stop_preview()
        if kind == "starter":
            name, parts = rows_src[i]
            choices = [("Make the song from it", lambda: done(_tracks(use_starter(music, parts)), music))]
        else:
            it = rows_src[i]
            choices = []
            if it.kind in ("loop", "starter"):
                choices.append(("Onto a new track", lambda: done(_tracks(use_loop(music, it)), music)))
            if it.kind == "midi":
                choices.append(("Onto a track", lambda: done(_tracks(use_midi(music, it.path)), music)))
            if it.kind in ("oneshot", "texture", "loop", "starter"):
                choices.append(("Across the keys", lambda: done(f"in {use_oneshot(audio, it)}")))
                choices += [(f"Into the drone (sample {k})", lambda k=k: done(f"in {use_in_drone(audio, it, which=k)}"))
                            for k in (1, 2)]
            if (it.bpm or it.key) and music:
                choices.append(("Set the song from it", lambda: done(set_song_from(music, it))))
        app.push(Menu("Use it", choices, dismiss="before"))

    def done(text, needs=True):
        if needs is None:
            app.toast("no sequencer in this app")
            return True
        app.toast(text)
        return True

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button in ("L1", "R1"):
            stop_preview()
            set_tab((tab + (1 if ev.button == "R1" else -1)) % len(KINDS))
            set_row(0)
        elif ev.button in ("L2", "R2"):
            set_role((role_i + (1 if ev.button == "R2" else -1)) % len(roles))
            set_row(0)
        elif ev.button == "Y":
            set_fits(not fits)
            set_row(0)
        elif ev.button == "X":
            act(row)
        elif ev.button == "B":
            if playing.current is not None:
                stop_preview()
            else:
                app.pop()
        else:
            return False
        return True

    filt = []
    if kind != "starter" and roles[role_i % len(roles)]:
        filt.append(roles[role_i % len(roles)].upper())
    if fits:
        filt.append(f"FITS {song_key() or '?'}")
    caption = f"{pk.name}: {len(items)} of {len(pk.items)}" + (f"   {'  '.join(filt)}" if filt else "")
    return Screen(Tabs([k for k, _ in KINDS], tab), Text(caption, style="caption"),
                  List(items, on_select=preview, index=row, on_change=set_row, empty="nothing here",
                       focus_id="pack"),
                  title="PACK", hints="A play   X use   L1/R1 kind   L2/R2 role   Y fits key   B back",
                  on_button=on_button)


def pack_folders(app) -> list:
    """The packs an app can open: the folders in its packs/ folder (and the
    user folder's), where a pack is unzipped as it came."""
    out = []
    for base in (app.app_dir / "packs", app.user_dir / "packs"):
        if base.is_dir():
            out += sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))
    return out


def open_pack_menu_item(app):
    """A main menu item: "Open a pack...", listing packs/ (see pack_folders)."""
    def go():
        app.pop()
        folders = pack_folders(app)
        if not folders:
            app.toast("Unzip a pack into the packs folder first", 4.0)
            return True
        app.push(Menu("Open a pack", [(f.name, lambda f=f: app.push(PackBrowser(f))) for f in folders],
                      dismiss="before"))
        return True
    return ("Open a pack...", go)
