# Making an app

An app is a folder with a `main.py`. [Screens](screens.md) and [themes](themes.md) have pages of their own.

## Writing an app

With core alone:

```python
from pocketry.core import App
from pocketry.core.ui import component, Screen, Text

@component
def Hello():
    return Screen(Text("hello", style="hero"), title="HELLO")

App("Hello", app_dir).run(Hello())
```

An instrument attaches the audio service:

```python
from pocketry.core import App
from pocketry.audio import Audio, ParamPages, SampleView

app = App("MySynth", app_dir)
audio = Audio(app)                 # also reachable as app.audio
audio.load_plugin("pk_grain")      # one library per instrument; "pk_fx" for the effects
audio.load_plugin("pk_fx")
audio.add("grain")                 # modules process in the order they are added
audio.add("delay")
audio.load_sample("grain", "samples/pad.wav")
app.run(ParamPages([("MAIN", ["grain.position", "grain.size", "delay.mix"]),
                    ("SPACE", ["delay.time", "delay.feedback", "delay.tone"], "knobs")],
                   view=SampleView("grain")))
```

START opens the main menu: save/load project, file manager, button setup,
quit, plus whatever services add (audio adds load sample, record output and
MIDI). SELECT on a parameter starts MIDI learn. SELECT+MENU quits from anywhere.

## Services: how layers attach

The core app knows nothing about sound. A layer joins an app by composition:
an object that registers itself and uses the app's hooks. `Audio` is one;
`examples/checklist` has a 25-line one for plain data.

| Hook | What a service gets |
|---|---|
| `app.provide(name, service)` | Reachable as `app.service(name)` and `app.<name>` |
| `app.project_part(key, dump, load)` | A section of every project file |
| `app.add_menu(provider)` | Items in the main menu |
| `app.add_status(make)` | A widget at the right of the header |
| `app.on_start`, `on_frame`, `on_shutdown` | A place in the app's life cycle |

Components reach a service with `use_app().service("audio")`, or the
layer's own hook, `use_audio()`.

## Pages belong to apps

The library gives components (views, knobs, grids, the transport bar) and
`ParamPages` to hold tabs; it does not decide what an app's pages are. The
examples each lay out their own, which makes them the place to copy from:
envelope and LFO pages in Strings and FM, the sequencer and tempo pages in
Pocketbox.

## Settings and undo

**Settings** (`app.settings`) last between launches: a dict of JSON values,
saved atomically a second after the last change and on exit. A damaged
file is set aside and defaults are used. The framework keeps the theme last
chosen, the last project (reopened at start; `App(reopen_last=False)` to
turn that off), the volume and the control surface there. Components use
`value, set_value = use_setting("key")`.

**Undo** (`app.history`): hold Y and press L1 to undo, R1 to redo (Ctrl+Z,
Ctrl+Shift+Z or Ctrl+Y on a desktop); the menu also offers both, with what
they will undo. Parameter changes (including mixer strips, MIDI CC moves
and surface moves), sequencer step edits and file deletions record
themselves; a quick run of changes to one thing is one step. Loading a
project starts a new history. Apps record their own changes the same way:

```python
app.history.record("rename", undo=lambda: put(old), redo=lambda: put(new))
with app.history.group("clear pattern"):
    ...
```

### Autosave and the battery

Every 45 seconds, if anything undoable changed, the project is written to
`user/autosave/` (`app.autosave.every` to change it, 0 to stop). A real save
clears it. Reopening a project whose autosave is newer loads the unsaved
work over it and says so; "Recover autosave" in the menu does it by hand. On
a handheld the header shows the battery's charge (from Linux's power-supply
class), red below 15%.

With more than four pages, `ParamPages` adds "Go to page..." to the menu: a
list of every page, so a 40-page app is one jump away. Views can add their own
items the same way: `app.add_menu(provider)` and `app.remove_menu(provider)`.

### Project bundles

`app.export_bundle()` writes the project and every file it names (samples,
multisamples, wavetables, kits — wherever they are) into one zip;
`app.import_bundle(path)` unpacks it into `user/imported/<project>/`, makes
the paths its own and loads it. For carrying a set between the desktop and
the handheld. Both are in the main menu. A core feature: it works for any
app's project parts, audio or not.

## Versions

An app of its own should build on a tagged version of Pocketry and move up when it chooses to:

```sh
git clone --depth 1 --branch v0.31.0 https://github.com/gleichsnerd/pocketry
```

The newest is at the top of [Releases](https://github.com/gleichsnerd/pocketry/releases); `pocketry.__version__` says which one an app has. A last number going up (0.26.0 to 0.26.1) only fixes things. The
middle one going up (0.26 to 0.27) adds things and may change some, and "Moving up" in
[CHANGELOG.md](../CHANGELOG.md) says what an app has to do.

To make a release: set `__version__` in `pocketry/__init__.py`, write its entry at the top of `CHANGELOG.md`, and
once CI passes on `main`, push the tag (`git tag -a v0.26.1 -m "Pocketry 0.26.1"`). CI then tests it again and makes
the GitHub release, with the entry as its notes. It stops if the tag, the version and the changelog don't agree
(`python3 tools/release.py --tag v0.26.1` asks the same beforehand).

## For an existing app (such as GrainBrick)

The pieces are separable, so adoption can be gradual:

1. **Tooling only.** Use `package_port.py` and the relocatable launcher,
   which finds its own folder instead of assuming an install path.
2. **Core pieces.** `core/input.py` (button mapper) and `core/files.py`
   stand alone; `audio/host/midi.py` and `audio/host/blemidi.py` are plain Python with
   no dependency on the engine.
3. **Core UI.** The whole of `pocketry.core` works with an app's own audio
   code: attach it as a service and keep its engine.
4. **Module ABI.** Wrap an existing DSP library in a `pk_module_desc` shim
   (create / set_param / process / destroy). No change to its internals.
5. **Audio layer.** Host those modules in the engine to get the parameter
   queue, smoothing, limiter, the C audio thread and offline rendering.
