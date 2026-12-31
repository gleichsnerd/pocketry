# pocketry

A toolkit for building apps on Linux gaming handhelds (TrimUI Brick,
Anbernic RG series and similar) running KNULLI-style firmware, in layers:

| Layer | What it is | Needs |
|---|---|---|
| `pocketry.core` | The general app toolkit: app shell, React-style UI, themes, input, files, projects | pygame. Pure Python, no native code |
| `pocketry.audio` | Everything that makes sound: the engine host, instruments and effects, the device, mixer, samples, MIDI, and musical time (transport and step sequencer) | core, plus the native libraries |
| `pocketry.prismo` | [Prismo](https://github.com/gleichsnerd/prismo)'s synth, sampler, drums and effects, as modules for audio | audio. GPL-3.0-or-later, where the rest is MIT |

Each may use those above it, never the reverse; a test enforces this. Inside audio,
`host/` (engine, device, mixer, parameters, MIDI, samples) never imports
`sequencing/` (transport, sequencer), also enforced, so the host can serve
an app with its own sequencer. Take only what an app needs: a reader or a file manager uses
core alone and runs on any processor, an instrument adds audio.

An app is a folder plus a launcher script in the firmware's `ports` directory.

Status: 0.31, written from scratch. Tested on desktop Linux with a headless
display and a null audio device, and the Prismo app has been played on a
TrimUI Brick Pro. See "What has and hasn't been tested" below, and
[CHANGELOG.md](CHANGELOG.md) for what each version changed.

## What you get

**pocketry.core**

| Area | Module | What it does |
|---|---|---|
| App shell | `core/app.py` | Display, main loop, screens, toasts, project files, and the hooks services attach through |
| UI runtime | `core/ui/runtime.py` | React-style components: elements, hooks, keyed reconciliation, flex layout, style states, d-pad focus, event bubbling, incremental updates |
| Components | `core/ui/components.py` | Box/Row/Column/Text/Draw, Bar, Knob, Meter, Button, Tabs, List, TextField, Waveform, Grid, ValueRow, KnobCard, Header, Screen |
| Screens | `core/ui/screens.py` | Menu, FileBrowser, TextEntry, ButtonMapper, each an ordinary component |
| Theme | `core/theme.py` | Design tokens plus a stylesheet of named style classes, loaded from JSON, with validation and contrast checks |
| Painters | `core/paint.py` | The pixel drawing behind the components, for use inside a `Draw` element |
| Input | `core/input.py` | Logical buttons, key repeat, keyboard for desktop, on-device button mapper |
| Files | `core/files.py` | Sandboxed browse, rename, duplicate, delete-to-trash (undoable), import from USB storage, atomic JSON writes |
| Settings | `core/settings.py` | `app.settings`: values that last between launches, saved atomically a moment after they change; theme, last project and volume use it |
| Undo | `core/history.py` | `app.history`: undo and redo with labels, runs of changes merged into one step, groups. Parameters, steps and file deletions record themselves |

**pocketry.audio**

| Area | Module | What it does |
|---|---|---|
| Service | `audio/host/service.py` | `Audio(app)`: owns everything below and plugs it into the app |
| Audio engine | `native/src/host/engine.c` | Hosts modules on mixer channels, lock-free parameter queue, smoothing, output limiter, meters; denormals flushed to zero while it renders (x86, ARM) |
| Mixer | `native/src/host/engine.c`, `audio/host/mixer.py` | 8 channels and 2 send buses with strips (level, pan, mute, solo, sends, output), a master chain, and separate outputs for an external mixer |
| Control surfaces | `audio/host/surface.py` | MIDI controllers drive the strips, with feedback to motor faders and lights: a generic 8-fader layout and Mackie Control |
| Module ABI | `native/include/pocketry.h`, `pk_voice.h` | One C struct per module; any library exporting `pk_module_entry` plugs in. Notes arrive as timed events; `pk_voice.h` helps with voices and envelopes |
| Instruments | `native/src/instruments/` | One library each, so an app ships only what it plays: `grain` (`pk_grain`, granular; notes transpose it), `osc` (`pk_osc`, 8-voice synth with an optional drone), `sampler` (`pk_sampler`, 8 voices: a sample across the keys with loops, or a kit of 16 pads), `multi` (`pk_multi`, the multisampler: many recordings across the keys and velocities), `wavetable` (`pk_wavetable`: wavetable WAVs, band-limited per octave, unison), `prism` (`pk_prism`: [Prismo Engine](prismo-engine), its own package, played through its public API by `native/src/prismo/prism.c`: three wavetable/sample/granular/spectral oscillators, sub, noise, two filters, envelopes, LFOs, macros, a 64-route mod matrix and a twelve-slot effects rack; also usable on its own from C or Python), `kit` (`pk_kit`: [Prismo Kit](prismo-kit)'s sixteen synthesized drum pads on notes 36 to 51, each with its tune, decay, tone, snap, filter, drive, level and pan, `p1_tune` to `p16_choke`), `sampled` (`pk_sampled`: [Prismo Sampler](prismo-sampler), recordings mono or stereo by key and strength, given with `pocketry.prismo.recorded.load_zones`; `load_layers` gives `kit` recordings of its own), [Prismo Instruments](prismo-instruments)' twenty-two, all in `pk_prismo_instruments` (`string`, a plucked string; `fm`, four operators; `drone`; harp, hurdy-gurdy, horns, organs, drums and animals), and the rest of [More engines](#more-engines) |
| Effects | `native/src/effects/` | `pk_fx`: `filter`, `delay`, `reverb`, `comp` (compressor), `drive` (SOFT, HARD, FOLD), `chorus`, `transient` (drum envelope: attack, gain, release, timing), `amp` (for an input), `master_out` (drive with release), `click` (the metronome), `limiter` (lookahead, for the master chain). `pk_fxbox`: nine character effects, listed under [More engines](#more-engines). `pk_tape`: the four-track tape. `pk_fxtime`: looper, harmonizer, shimmer, grain delay, and the punch-in effects |
| Modulation | `native/include/pk_voice.h`, `native/src/host/engine.c`, `audio/host/modmatrix.py` | A shared ADSR envelope for every note engine, four engine LFOs that can move any control of any module or a note engine's pitch, and a 16-route mod matrix (velocity, key, pressure, random, bend, mod wheel, LFOs ... to any control) |
| Audio in and out | `native/src/host/audio.c`, `audio/host/device.py` | The sound card's callback runs the engine in C (ALSA, PulseAudio, CoreAudio, WASAPI), with the input in the same callback. Python fallbacks, recording the output or the input |
| Tape and tuner | `audio/host/tape.py`, `audio/host/pitch.py` | The four-track tape's memory, editing and export; the tuner on the input |
| Samples | `audio/host/samples.py` | WAV, FLAC and MP3, mixed down to mono in C, loaded in the background without interrupting the rest |
| Sample library | `audio/host/library.py`, `audio/ui/browser.py` | Every sample in the app's folders indexed with a waveform, length and level; favourites, recently used, search, auditioning; SampleBrowser on screen |
| Bouncing | `audio/host/bounce.py` | The mix, and one file per mixer strip (stems), faster than real time |
| Parameters | `audio/host/params.py` | Dotted ids (`grain.density`), log and stepped ranges |
| MIDI | `audio/host/midi.py`, `audio/host/blemidi.py` | Wired MIDI in/out (raw device nodes on the handheld with hot-plug, PortMidi on desktops), CC learn, clock in and out; Bluetooth MIDI codec and BlueZ connection (experimental) |
| Notes | `audio/host/service.py` | `audio.note_on/off`, sustain, pitch bend; MIDI keyboards play straight away (handled on the MIDI thread) |
| Components | `audio/ui/views.py` | ParamRow, ParamKnob (with a live dot while an LFO moves it), ParamPages, NotePads, SampleView, EnvelopeView, LfoView, ChannelStrip, Fader, Toggle, MiniParam, and the header's lights and meters |

**pocketry.prismo**

Prismo's engines and effects, played from Pocketry. An app that wants them makes a `Prismo(audio)` after its
`Audio(app)`; nothing in `pocketry.audio` needs it, and a package that uses it is under the GPL (see
[License](#license)).

```python
from pocketry.audio import Audio
from pocketry.prismo import Prismo

audio = Audio(app)
prismo = Prismo(audio)
audio.load_plugin("pk_prism")
audio.load_plugin("pk_prismo_fx")
audio.add("prism", "lead", place=0)
audio.add("prismo_hall", "room", place="a")
prismo.load_sample("lead", "b", "samples/choir.wav")
```

| Area | Module | What it does |
|---|---|---|
| Service | `prismo/service.py` | `Prismo(audio)`: a Prism's samples, noise, drawn LFOs and impulse responses, kept with projects and presets, and the device profile's limits |
| Drone | `prismo/drone.py` | `prismo.drone`: the samples a `drone` plays, kept with projects |
| Adapters | `native/src/prismo/` | `prism` (`pk_prism`), `kit` (`pk_kit`), `sampled` (`pk_sampled`), the instruments (`pk_prismo_instruments`) and the effects (`pk_prismo_fx`), each over the package it plays |
| Effects | `native/src/prismo/fx.c` | The fifteen of Prismo's rack, the same code the DAW's tracks play: `prismo_reverb`, `_hall`, `_delay`, `_chorus`, `_flanger`, `_phaser`, `_dimension`, `_freqshift`, `_convolve`, `_comp` (the DAW's Glue), `_multiband`, `_eq`, `_distortion`, `_filter`, `_utility`, and `prismo_limiter`. Times in ms, pitches in Hz and levels in dB, then MIX, LO CUT and HI CUT |
| Recordings | `prismo/recorded.py`, `prismo/instruments.py` | Zones for `sampled` and layers for `kit`; SoundFonts, SFZ and MPC programs |
| Components | `prismo/ui.py`, `prismo/drone_ui.py`, `prismo/faces.py` | PrismFace, PrismPages, DroneFace, DronePages; MooView, GooseView, FrogsView, ChipFace, OrganView, StruckView |
| Presets | `prismo/presets/` | Factory sounds, a folder a module |

A layer of your own that looks after modules the same way subclasses `Binding` (`audio/host/binding.py`): it names
its modules, and says what to load into one when it's added, saved or opened again.

**pocketry.audio, sequencing**

| Area | Module | What it does |
|---|---|---|
| Transport | `audio/sequencing/clock.py` | Tempo, play/stop, and the mapping between beats and the engine's frames |
| Sequencer | `audio/sequencing/sequencer.py` | Tracks of up to 64 steps, each with notes (chords too), velocity, gate, chance and parameter locks; swing; scheduled to the exact frame |
| Service | `audio/sequencing/service.py` | `Music(app)`, attached only by apps that want it: a scheduling thread, project files, menu, header, recording notes and knob moves, MIDI clock in and out |
| Components | `audio/ui/sequencing.py` | StepCell, StepGrid, TransportBar, and the header's tempo readout |
| Players | `audio/sequencing/players.py` | Arpeggio, Endless, Finger, Hold, Sketch, Tombola: held keys into music; tap tempo and metronome in the service |
| Rendering | `audio/sequencing/render.py`, `audio/sequencing/service.py` | A sequence to a WAV file, faster than real time; `music.bounce()` for the song and its stems |

**Tools**

| Area | Module | What it does |
|---|---|---|
| Benchmark | `pocketry/bench.py` | Measures startup, engine speed, the audio device and UI frame times on whatever it runs on |
| Build | `tools/build_native.py` | Compiles the audio layer's libraries, with cross-compiling for the handheld and Windows |
| Releases | `tools/release.py` | Checks that the version, `CHANGELOG.md` and a tag agree; see [Versions](#versions) |
| Packager | `tools/package_port.py`, `tools/licences.py` | Bundles an app with only the layers it imports, and what it names in a `uses.txt`: single files, or whole apps to carry as `demos/` |

No NumPy anywhere: an audio app packages to about half a megabyte, a
core-only app to under 100 KB.

## Quick start (desktop)

    pip install pygame
    python3 examples/checklist/main.py      # core only: nothing to build
    python3 tools/build_native.py           # the audio layer's libraries
    python3 examples/drift/main.py          # an instrument
    python3 -m unittest discover -s tests -v

Keyboard: arrows = d-pad, X = A, Z = B, S = X, A = Y, Q/W = L1/R1,
Enter = START, Tab = SELECT, Esc = MENU.

## Where it runs

| Platform | Audio | MIDI | State |
|---|---|---|---|
| Linux handheld (aarch64) | ALSA, from C | Raw device nodes, hot-plug; Bluetooth via BlueZ | Built and packaged here; never run on a device |
| Linux desktop | ALSA or PulseAudio, from C | Raw device nodes | The test platform (with a null audio device) |
| macOS | CoreAudio, from C | PortMidi through pygame | Written for; not built or run. Build on the Mac with `tools/build_native.py` |
| Windows | WASAPI, from C | PortMidi through pygame | Libraries cross-compile here; never run |

The same app code runs everywhere. Build for Windows from any machine with
`python3 tools/build_native.py --target windows-x86_64`. The table is about
the audio layer; a core-only app needs nothing built and runs wherever
pygame does.

## Put it on a handheld

    pip install ziglang          # provides the cross-compiler
    python3 tools/package_port.py examples/drift --name "Drift" --with-bench

Unzip `dist/drift-linux-aarch64.zip` into the ports folder
(`/userdata/roms/ports/` on KNULLI) and refresh the Ports list. On first
launch the app asks you to press each button once and saves the mapping,
unless it knows the handheld (`core/devices.py`: the TrimUI Brick Pro).
`app.input.stick("left")` reads an analog stick.

The packager includes only the layers the app imports. Drift gets core
and audio with the handheld's libraries; `examples/checklist` gets core
alone and comes out as `checklist-any.zip`, with no native code in it.

`--with-bench` adds a second entry, "Drift Benchmark". Run it once on a
new device: it measures startup, engine speed, every note engine playing an
eight-note chord (flagging any over 10% of a core, the share each of eight
players can have), the audio device at three buffer sizes and UI frame times, shows the report and saves it to
`user/bench.txt`. On any machine: `python3 -m pocketry.bench`.

**Pocketry Check** (`examples/check`, packaged as
`pocketry-check-linux-aarch64.zip`) is the fuller version, for a new
device: about five minutes, launched from Ports. It asks for each button
(and keeps the mapping), times the screen drawing the tracker with four
tracks playing, then measures on its own: the sound card at blocks of 64
to 512 (the smallest that holds), audio in, MIDI, the card's speed and a
64 KB block's latency, a big set's memory, every engine at one and eight
notes, CHIMERA at each rate, the heaviest Drone and Prism patches, 1, 4
and 8 long sounds streamed at once in real time, and a minute's held load
(clocks, heat, battery). Each check that breaks is written down with its
traceback and the next runs. The report goes to `user/reports/` (text and
JSON), and what it found to the device profile, `~/.pocketry/device.json`
(`POCKETRY_PROFILE` moves it), which every Pocketry app reads as its
defaults: the audio block, CHIMERA's rate, the stream pool's size. An
app's own settings still win. `main.py --headless --quick` runs the
automatic part anywhere in seconds.

Environment switches:

| Variable | Effect |
|---|---|
| `PK_AUDIO=native\|alsa\|sdl\|null` | Pick the audio backend (default: try them in that order) |
| `PK_AUDIO_DEVICE_BACKEND=alsa\|pulse\|coreaudio\|wasapi\|null` | Pick the device layer inside `native` |
| `PK_ALSA_DEVICE=hw:0,0` | A specific ALSA device |
| `PK_THEME=path.json` | Try a theme |
| `PK_WINDOWED=1`, `PK_FULLSCREEN=1` | Override the display mode |
| `PK_DEBUG_PAINT=1`, `PK_FULL_PRESENT=1` | See "How updates work" |

## Writing an app

With core alone:

    from pocketry.core import App
    from pocketry.core.ui import component, Screen, Text

    @component
    def Hello():
        return Screen(Text("hello", style="hero"), title="HELLO")

    App("Hello", app_dir).run(Hello())

An instrument attaches the audio service:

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

START opens the main menu: save/load project, file manager, button setup,
quit, plus whatever services add (audio adds load sample, record output and
MIDI). SELECT on a parameter starts MIDI learn. SELECT+MENU quits from anywhere.

## Versions

An app of its own should build on a tagged version of Pocketry and move up when it chooses to:

    git clone --depth 1 --branch v0.31.0 https://github.com/gleichsnerd/pocketry

`pocketry.__version__` says which one it has. A last number going up (0.26.0 to 0.26.1) only fixes things. The
middle one going up (0.26 to 0.27) adds things and may change some, and "Moving up" in
[CHANGELOG.md](CHANGELOG.md) says what an app has to do.

To make a release: set `__version__` in `pocketry/__init__.py`, write its entry at the top of `CHANGELOG.md`, and
once CI passes on `main`, push the tag (`git tag -a v0.26.1 -m "Pocketry 0.26.1"`). CI then tests it again and makes
the GitHub release, with the entry as its notes. It stops if the tag, the version and the changelog don't agree
(`python3 tools/release.py --tag v0.26.1` asks the same beforehand).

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

## Building screens: components

The UI works like React. A component is a function that returns elements;
state lives in hooks; and only what changed is re-rendered, laid out and
repainted (see "How updates work"). There is one optional base class
(`Component`, for people who prefer classes). Everything else is
composition.

    from pocketry.core.ui import component, use_state, use_app, Screen, Column, Text, Button

    @component
    def Counter(step=1):
        app = use_app()
        n, set_n = use_state(0)
        return Screen(
            Column(Text(f"count {n}", style="note"),
                   Button("+", on_press=lambda: set_n(n + step)),
                   style="center", align="center"),
            title="COUNTER", hints="A add   B back",
            on_button=lambda ev: ev.button == "B" and ev.kind == "press" and (app.pop() or True))

    app.push(Counter(step=5))

| Piece | What it is |
|---|---|
| `Box`, `Row`, `Column` | Flex containers: `gap`, `padding`, `flex`, `width`, `height`, `align`, `justify` |
| `Text`, `Draw` | Text, and a leaf you paint yourself with `painter(surf, rect, states)` |
| `use_state`, `use_ref`, `use_memo`, `use_effect` | State, a mutable box, cached values, side effects with clean-up |
| `use_watch`, `use_tick`, `use_frame` | Re-render when an outside value changes, re-render on a timer, run a callback every frame |
| `use_app`, `use_theme`, `use_rect` | The running app, the theme, and where this component was laid out |
| `key=` | Keeps a component's state attached to an item when a list reorders |
| `focusable`, `on_press`, `on_adjust`, `on_button` | Input: the d-pad moves focus by position; A presses; unhandled buttons bubble from the focused box to the root |

Input rules worth knowing:

- `adjust="x"` (the default with `on_adjust`): left/right adjust, up/down move.
- `adjust="hold"`: the d-pad moves, and A + d-pad adjusts. Used by knobs.
- A handler that returns True stops the event; anything else lets it bubble.
- Prefer `set_n(lambda n: n + 1)` over `set_n(n + 1)` when the new value
  depends on the old one.

`pocketry/core/ui/screens.py` and `pocketry/audio/ui/views.py` are the best examples: every built-in screen
is written with the same public pieces.

## How updates work

Nothing is redrawn unless it changed. Three stages, each skipping what it can:

| Stage | Runs when | Skips |
|---|---|---|
| Render | A component's state changed, a value it watches changed, or its parent re-rendered with different arguments | Every other component. Components are memoised by default; `@component(memo=False)` opts out |
| Layout | Something rendered, or focus moved | Subtrees whose contents and position are unchanged keep their sizes and rectangles |
| Paint | A node's own look or position changed | Everything outside the changed rectangles. Only those rectangles are scaled and pushed to the display |

The rule that makes this work: **a component is a pure function of its
arguments, its state and what it watches.** Read outside data through
`use_watch`, or it will go stale:

    @component
    def ProjectName():
        app = use_app()
        name = use_watch(lambda: app.project_name)   # re-renders when it changes
        return Text(name)

For things that move constantly, skip rendering altogether and let a leaf
repaint itself. `Draw(painter, watch=fn)` calls `fn` every frame and repaints
just that leaf when the result changes; `Meter` and `Waveform` accept a
function for this reason:

    Meter(lambda: engine_peak())                      # no re-render, tiny repaint

Arguments are compared with `==`, and functions and elements by identity.
So a component given a fresh `lambda` re-renders with its parent (correct,
since the lambda may have captured new values), while one given only data,
or a `use_state` setter, is skipped.

Measured on a desktop (x86_64), the main page of the first example app (a granular instrument), per frame:

| Situation | Time | Components run | Screen pushed |
|---|---|---|---|
| Everything redrawn (the previous behaviour) | 2.2 ms | 13 | 100% |
| Idle | 0.01 ms | 0 | 0% |
| Audio playing: meters and playhead | 0.06 ms | 0 | under 1% |
| Adjusting a parameter | 0.2 ms | 1 | 2% |
| Moving focus | 0.3 ms | 0 | 13% |
| Switching page | 1.7 ms | 11 | 64% |

Switches for checking it on a device:

- `PK_DEBUG_PAINT=1` outlines each repainted rectangle and logs per-second
  counts of components run, nodes measured and nodes painted.
- `PK_FULL_PRESENT=1` pushes the whole screen whenever anything changed,
  in case a display driver mishandles partial updates.
- `tree.stats` holds the same counters for tests.

## Styling: tokens and style classes

Components never hard-code a colour, font or size. They name a style class,
classes are built from tokens, and both live in the theme. So there are
three ways to change the look, from broad to narrow:

1. **Tokens**: change `accent` and every focused thing changes.
2. **Classes**: change `param:focus` and every focused parameter row changes.
3. **Inline**: pass style props to one element, `Row(..., gap="lg", bg="surface")`.

A style class can have state variants, and a state on a box also applies to
everything inside it, so the label inside a focused row can react too:

    "param":             {"bg": "surface", "radius": "md"},
    "param:focus":       {"border": "accent"},
    "param.label":       {"color": "muted"},
    "param.label:focus": {"color": "text"}

States are `focus`, `active` (set with `active=True`) and `disabled`.
Put a `theme.json` next to `main.py` (it is packaged with the app), pass
`App(..., theme="my.json")`, or try one without editing anything:

    PK_THEME=themes/amber.json python3 examples/drift/main.py

A theme lists only what it changes:

    {
      "name": "amber",
      "colors": {"bg": "#100c04", "accent": "#ffb000"},
      "font": {"file": "fonts/DejaVuSansMono-Bold.ttf",
               "sizes": {"xs": 10, "sm": 11, "md": 13, "lg": 18, "xl": 44}},
      "radius": {"sm": 0, "md": 0, "lg": 0},
      "styles": {"param.label": {"upper": true}, "button": {"radius": "sm"}}
    }

| Group | Contents |
|---|---|
| `colors` | `bg`, `surface`, `track`, `text`, `muted`, `accent`, `accent_alt`, `danger`, `on_accent`, plus any names of your own |
| `font` | `file` (TTF/OTF, relative to the theme file), `families` (more faces by name, `{"display": "fonts/X.ttf"}`, picked per class by `family`), `antialias`, `sizes` (`xs` `sm` `md` `lg` `xl`) |
| `backdrop` | Drawn once behind everything in place of a flat `bg`: `haze` (soft light from points: `color`, `x`, `y` as shares of the screen, `radius`, `alpha`), `rain` (slanting streaks, 0-255) and `scanlines` (0-255) |
| `space`, `radius`, `size` | Spacing steps, corner radii, and component sizes (`header`, `row`, `knob`, ...) |
| `styles` | Style classes. Layout: `direction` `gap` `padding` `width` `height` `max_width` `max_height` `flex` `align` `justify`. Paint: `bg` `border` `border_width` `radius` `underline` `corners` (four corner brackets in a colour) `corner_len` `glow` (a soft halo: round text, inside a box's edge) `color` `font` `family` `text_align` `upper` |

`themes/default.json` lists every token and class with its default. Classes
merge property by property, and `null` removes a property. A bad value is
rejected with the key named; the app then starts in the default theme and
logs why. Preview a theme and check its text contrast with:

    python3 -m pocketry.core.gallery themes/paper.json out.png

Four themes ship as examples: `default`, `amber` (monospaced, square),
`paper` (light) and `dust` (amber readouts in a rainy neon night: VT323 for
values, Rajdhani for labels, Share Tech Mono for data, magenta corner
brackets on what has focus, a hazy backdrop; the fonts are under the SIL
Open Font License, their licences beside them in `themes/fonts`).

## The example apps

| App | Shows |
|---|---|
| `examples/scrapbook` | A sampling sketchpad: a caught sound cut at its hits onto sixteen pads (KitPads, PadKnobs), and the same sound played across the keys from a looping START. Two `sampler` slots on one sound. `--render demo.wav` too |
| `examples/drift` | A slow texture machine: the `grain` module reading a recording or a library sample while LFOs wander its position and filter. Input sampling, the sample library, a sample view |
| `examples/strings` | The `string` module laid out as engine, envelope, effects and LFO pages, an animated picture of the string drawn with `Draw`, pads. `--render demo.wav` plays a demo without a screen |
| `examples/fm` | The `fm` module in the same four-part layout, with a diagram of the operator wiring. `--render demo.wav` too |
| `examples/pocketbox` | The sequencer with three tracks: an FM bass, a string lead, and ZOO, which plays whichever newer engine its ENGINE knob picks (chip, organ, struck, tube, bowed, wavedraw, goose, frogs, CHIMERA's critter and mouth, Prism and Drone with a page of their main controls, and the period instruments: brass, shawm, carnyx, pipes, positive, gurdy, harp, field, forge) with its face, through a harmonizer, grain delay, shimmer and looper; Z.ENV, Z.FX, LOOP and DRAW pages. Locks, swing, chance; a project keeps the ZOO engine. `--render demo.wav` plays the pattern |
| `examples/playground` | Pocketry Playground: a menu of the demos below, packed as one port. Each runs as a program of its own and comes back to the menu when it quits |
| `examples/vesper` | A darkwave band that plays along: four Prism synths and sampled drums follow a chosen key, chords and patterns, while the buttons play a lead in the same key and the sticks bend it, open the filters and throw echoes. Its own screens and picture. `--render demo.wav` too |
| `examples/checklist` | A core-only app with its own service |
| `examples/check` | Pocketry Check: measures a new handheld, writes a report and the device profile (see above) |

**The web playground** (`web/`): the same C engines and effects compiled to
WebAssembly and run in an AudioWorklet, in one self-contained HTML page.
Every note engine with knobs and a face, three effect slots, an on-screen
and computer keyboard, a 16-step sequencer per engine, presets kept in the
browser, drawing wavedraw's waves with a finger, and loading a sound for
grain, sampler and the vocoder (whose voice it becomes). `sh web/build.sh`
builds it, and `build/pocketry-tracker.html` beside it: four chip voices
written row by row in the browser, phone first, with the tracker's effects
(arp, vibrato, sweep, repeat, delay, chance, octave, length), an instrument
column of presets, patterns A-D and a chain per track, any of 18 engines
per track, grooves, 16/32/64 rows, saved in the browser. SAVE .MID writes a
MIDI file; SAVE SONG writes the whole song for `music.import_tracker_song`,
which brings it into Pocketry with its engines, sounds, patterns, chains
and effects (also in the menu). The other way: `music.export_tracker_song()`
("Export song for the browser tracker") writes four tracks for LOAD SONG. It builds with (clang with the wasm32 target and a WASI libc; with Rust's
`wasm32-wasip1` target CHIMERA is linked in too), and `node web/smoke.mjs`
checks every module sounds. CI builds it with CHIMERA and attaches it to
releases.

### How `string` works

Each voice is two strings tuned DETUNE cents apart, one leaning left and
one right. A string is a feedback loop: a delay line, a loss filter, four
dispersion allpasses and a fine-tuning allpass. A note fills the loop with
one period of shaped noise and the loop rings it out.

- **TENSION** brightens the loss filter and gives the dispersion chain a
  share of the period (up to 14%). Upper partials come round sooner and land
  sharp, as on a stiff string: at full tension the 12th partial is about
  80 cents sharp, the same at every pitch.
- **DECAY** sets how long the fundamental takes to fall 60 dB while held;
  **DAMP** sets it after release (longer than DECAY lets notes ring).
- **IMPULSE** shapes the pluck: low-passed noise, brighter with IMPULSE and
  velocity, combed to place the pluck from mid-string toward the bridge.
- The phase delay of every filter at the note's frequency is subtracted
  from the loop, so tuning holds to within a few hundredths of a cent at any
  tension (measured from 41 Hz to 2.6 kHz).

### How `fm` works

Four sine operators per voice. TOPOLOGY wires them: STACK (4→3→2→1), TWIN
(two pairs, the second an octave up), FAN (three modulators into one
carrier), BRANCH (one chain into two carriers), ORGAN (no modulation; AMOUNT
brings in partials at FREQUENCY ×1, ×2, ×3) and LOOP (two pairs whose
modulators feed back on themselves).

- **AMOUNT** is how far modulators push, linear in the knob: each quarter
  turn roughly doubles the brightness of a STACK. Velocity adds to it, and
  it is eased off on high notes, where it would only alias.
- **FREQUENCY** is the modulators' ratio to the note. It snaps to whole and
  half numbers within 3%, which keeps tones harmonic (stray energy under
  0.02%); anything else rings like a bell.
- **DETUNE** spreads the operators apart in cents. **FEEDBACK** lets the
  top operator modulate itself. **FADE** lets the modulation die away after
  the note starts: bright attack, mellow tail.

### More engines

Every engine, drum engine, effect, LFO kind and sequencer named in the
OP-1 field guide now has a counterpart here, with the guide's control
names and original insides (the guide describes controls, not workings).
Each engine is its own library except the effects pack and those that are
Prismo Instruments. The tape, the
players (its sequencers), the input amp, master out and the tuner are
described below the table.

| Module | Library | Controls |
|---|---|---|
| `digital` | `pk_prismo_instruments` | SHAPER, OCTAVE, RING, DIGITALNESS |
| `vocoder` | `pk_prismo_instruments` | WAVEFORM, FORMANT, BANDS, MIX; whatever reaches its channel is the voice |
| `moo` | `pk_prismo_instruments` | LOWING (how far each moo sags), CUD (a slow, uneven wobble), HERD (1-4 cows, detuned, late, spread), PASTURE (far-off reflections). Not in the guide: it was asked for |
| `cwo` | `pk_fxbox` | FREQUENCY, DELAY, FEEDBACK, SIDEBAND (frequency shift in a feedback delay) |
| `fazer` | `pk_fxbox` | FREQUENCY, FEEDBACK, SPEED, DEPTH |
| `grid` | `pk_fxbox` | X SIZE, Y SIZE, Z FEEDBACK, MIX |
| `mother` | `pk_fxbox` | DISTANCE, GATE, COLOR, MIX (reverb) |
| `nitro` | `pk_fxbox` | FREQUENCY, FOLLOW, FEEDBACK, FREQUENCY 2 (envelope filter) |
| `phone` | `pk_fxbox` | TONE, GSM, BAUD, TELEMETRY |
| `punch` | `pk_fxbox` | FREQUENCY, PUNCH, ROUNDS, POWER |
| `spring` | `pk_fxbox` | TONE, TURNS, DAMPING, MIX |
| `terminal` | `pk_fxbox` | RATE, BITS, MODEL (LINEAR, MU-LAW, 1-BIT), MIX |
| `delay` | `pk_fx` | the guide's RANGE is TIME, LEVEL is MIX; SPEED wobbles the time like worn tape |
| `amp` | `pk_fx` | VOLUME, COMPRESSOR, TONE, OVERDRIVE: for straight after an input |
| `master_out` | `pk_fx` | LEFT, RIGHT, STEREO LINK, DRIVE, RELEASE (long releases pump): last on the master chain |
| `tape` | `pk_tape` | four tracks: see below |

The guide's other synths are Prism presets, played with `prism` (`audio.presets.load(slot, "Slow pulse")`). Until 0.29
each was a module of its own:

| It was | Prism preset |
|---|---|
| `pulse` | Slow pulse |
| `dsynth` | Two decays |
| `voltage` | Drifting saws |
| `drwave` | Squeezed saw |
| `cluster` | Saw cluster |
| `dimension` | Wide trio |
| `phase` | Bent sine |
| `dna` | Strand seven (POSITION is the wave number, out of 99) |
| `dbox` | Drum box (without the small differences from key to key) |

Beyond the guide, more engines of our own design:

| Module | Library | Controls |
|---|---|---|
| `chip` | `pk_prismo_instruments` | WAVE (THIN, PULSE, SQUARE, TRI, NOISE, SHORT noise), ARP (OFF, OCT, MAJ, MIN, PWR, 7TH) and ARP SPEED, SWEEP and SWEEP TIME (a pitch slide into each note), CRUNCH (fewer levels, lower rate) |
| `struck` | `pk_prismo_instruments` | MATERIAL (wood, metal, glass: eight modes each), HARDNESS of the mallet, SIZE (how long it rings), POSITION (centre to edge changes which modes sound). Metal and glass are cast: each note's overtones sit a little off ideal, the same every stroke, and beat slowly like a real bell; no two strokes land on quite the same spot |
| `tube` | `pk_prismo_instruments` | MOUTHPIECE (REED, a clarinet-like bore; JET, a flute-like one), BREATH, STIFFNESS, NOISE |
| `bowed` | `pk_prismo_instruments` | BOW PRESSURE, BOW SPEED, POSITION, BODY: a stick-slip string that sustains while held |
| `wavedraw` | `pk_wavedraw` | four drawn single-cycle waves: MORPH between them, SMOOTH (lines between the 256 points, or down to 8 hard steps), DETUNE, FILTER. Draw them with `WaveDrawEditor` |
| `organ` | `pk_prismo_instruments` | nine drawbars (`bar1`-`bar9`, 16' to 1', 0-8), PERCUSSION (2ND, 3RD), CLICK, ROTARY (OFF, SLOW, FAST, speeding up and down like a real one), DRIVE |
| `goose` | `pk_prismo_instruments` | HONK, ANGER, HONKS (it honks that many times and stops, key held or not), FLAP |
| `frogs` | `pk_prismo_instruments` | SIZE, CROAK RATE, CHORUS (one to three frogs a key), SWAMP (a night hush and a cricket, fading with the frogs) |
| `critter` | `pk_chimera` | SPECIES (seal, elephant, alligator, songbird: CHIMERA's animal bodies), CALL (four each), LEVEL |
| `mouth` | `pk_chimera` | a beatbox kit from CHIMERA's mouth: kick, hi-hat, open hat, snare, rimshot, inward snare, tongue click, lip pop, crash from C2 up; keys from HUM FROM up hum their note |
| `looper` | `pk_fxtime` | RECORD (the first take sets the length, then it overdubs), PLAY, OVERDUB (how much stays each pass), SPEED (HALF, NORMAL, DOUBLE), REVERSE, BARS (FREE, or 1, 2, 4 at the tempo), CLEAR, LOOP LEVEL |
| `harmonizer` | `pk_fxtime` | INTERVAL 1 and 2 (semitones), SPREAD, MIX |
| `shimmer` | `pk_fxtime` | SIZE, SHIMMER (the tail goes up an octave each time round), DAMP, MIX |
| `graindelay` | `pk_fxtime` | TIME, SPREAD, PITCH, DENSITY, FEEDBACK, MIX |

The harmonizer and shimmer shift pitch with two crossfading read heads,
the cheap classic way: a little rough on low notes and a few hertz off the
exact interval, which is heard as a slight chorus.

The note engines also take the shared envelope, LEVEL, GLIDE and PLAY MODE
(POLY; MONO, the last key held wins and letting go returns to the one
still held; LEGATO, as MONO but a key pressed while another is held only
moves the pitch, and the envelope carries on). The mixer's 3-band EQ is
every strip's EQ (see Mixing).

**The tape.** `tape = audio.add_tape(channel=0, minutes=6)` puts a
four-track machine after whatever plays on that channel. `tape.record(1)`
records that sound onto track 2 from the playhead (punching in over what
was there; the track being recorded is not played back meanwhile),
`tape.stop()`, `tape.locate(seconds)`, `tape.play()`. Each track has
LEVEL, PAN and MUTE (the guide's mixer page); MONITOR passes the live
sound. TAPE SPEED (25-200 %) changes pitch and time together and a take
recorded at a speed plays in tune at that speed; REVERSE, LOOP IN/OUT and
LOOP; CHOP repeats a note value under the playhead, locked to the tempo,
and the tape picks up where it would have been; STYLE: STUDIO (clean),
VINTAGE, PORTA (more wow, less top, some hiss), DISC (no wow, a band limit,
coarser steps). Editing works on the tape while it is stopped: `lift`,
`copy`, `drop`, `erase`, `read`, `write`, `export` to WAV, and `memo(n)` /
`recall(n)` for every other control's value. The memory is an anonymous
map, so it costs nothing until recorded on; all four tracks full for six
minutes is about 550 MB, so give a handheld fewer minutes.

**Players** are the guide's sequencers other than the step sequencer:
they turn the keys you hold into music. One is active at a time,
`music.use_player(Arpeggio(type="UPDOWN", rate="1/16"))`, and while it is
the keys go to it. They play on the transport's beat, or on their own
clock from the first key while it is stopped, scheduled ahead at exact
frames, and a project keeps the active one.

| Player | What it does |
|---|---|
| `Arpeggio` | the held chord a note at a time: UP, DOWN, UPDOWN, RANDOM, ORDER, CHORD; OCTAVES; a TRIGGER PATTERN that rests (PAUSE) or rests and keeps its place (SKIP); TRIGGER FREE or KEY; HOLD; SWING |
| `Endless` | a run you record (`start_recording()`, play notes, `rest()`) looped while a key is held, moved to that key; DIRECTION, ROTATE, TRIGGER PATTERN, MANUAL (a step per key) |
| `Finger` | every key its own short pattern (`set_pattern(key, steps)`), played while held; PATTERN LENGTH, PLAY MODE MONO or POLY, drums |
| `Hold` | keys below BREAK POINT stay on until `clear()`; MONO or POLY; TRANSPOSE; keys above play as usual |
| `Sketch` | notes drawn on a loop of bars, free or snapped to the note value (DIVIDER) and a scale (GRID); move and erase; a held key moves it |
| `Tombola` | each key drops a ball into a turning polygon, and a ball plays its note when it hits a wall: SHAPE, ROTATION SPEED, HEAVINESS, BOUNCINESS, MANUAL |

**Tempo.** `music.tap()` on each tap sets the tempo from the recent gaps.
`music.metronome(True)` clicks every beat while playing, the bar's first
louder (a `click` module on the master chain, never in a bounce).

**Screens.** `TapeDeck(tape)` (four lanes around the playhead; START
rolls, SELECT records the selected track, UP/DOWN pick it, LEFT/RIGHT
wind, L2/R2 set the loop, X loops, Y+A lifts the loop's stretch, B+A
drops it) and `TapeKnobs(tape)`; `PlayerView()` (keys held and played,
the pattern and its step, Sketch's notes, Tombola's balls) and
`PlayerKnobs()` (a PLAYER knob that switches between them, one of each
kept, and the active one's controls); `SketchPad()` to draw; `TunerView()`.
Pocketbox has PLAY, SKETCH and TAPE pages built from them.

**A voice (CHIMERA).** `pk_chimera` wraps CHIMERA, Jameson Hodge's
physically modelled voice: air pushed through a simulated throat, mouth and
nose, no samples. The `voice` module sings the key held last (letting go
returns to the one still held): VOWEL A and VOWEL B (EE, IH, EH, AE, AH, AW,
OH, UU, OO, UH) with MORPH between them, NASAL, BODY (male, female, child),
and the source: BREATH, PRESSED, BREATHY, BRIGHT, ROUGH, VIBRATO, VIB RATE,
GLIDE. MORPH and NASAL are ordinary controls, so an LFO can make it talk.

Speech and song render into samples, off the audio thread:

    audio.speak("lead", "Hello from the pocket.", body="female")       # into a sampler slot
    audio.sing("lead", "hap-py birth-day", [(60, .75), (60, .25), (62, 1), (60, 1)], bpm=100)
    tape.put(audio.speak(None, "Take two.", background=False), track=1)  # or onto the tape

`audio.tell("voice", "Hello.")` makes a live `voice` module talk instead,
with its own mouth: `VoiceHead("voice")` draws it as a head in profile, cut
open, with the simulation's real tongue, lips, teeth, jaw and soft palate
moving as it speaks or sings, a brow that rises with the pitch, the note,
and what it is saying in a balloon. (`speech.shapes(id)` gives the outlines
in cm, `speech.info(id)` the pitch and level, for drawing your own.)

**Faces.** `MooView("moo")` draws the moo engine as its herd: as many cows
as HERD, the main one's mouth opening from "mmm" to "ooo", its head sagging
with LOWING and its jaw chewing with CUD, the field widening with PASTURE,
and a balloon that says MOOO as loud as it is. The newer engines have one
each: `GooseView` (the beak opening as it honks, the neck stretching with
ANGER, the wings lifting with FLAP), `FrogsView` (a frog on each lily pad,
its throat swelling as it croaks, the moon and fireflies out with SWAMP),
`ChipFace` (a pixel face whose eyes follow the arpeggio, the WAVE drawn
under it), `CritterView` (the creature on SPECIES calling, with the call's
name), `OrganView` (the drawbars as set, the rotary horn spinning) and
`StruckView` (the bars in their material's colour, the one struck ringing).
`WaveDrawEditor("wd")` draws the wavedraw engine's waves with the d-pad:
LEFT/RIGHT along the wave, UP/DOWN the column's height, A held to draw
along, X to start over from a shape, Y for the next of the four;
`audio.drawings("wd")` does the same from code, and they are saved. Every
one repaints only while something moves; `paint.balloon` is their speech
balloon, for your own.

Each is saved in the recordings folder; MENU has "Speak into (slot)" for
every sample slot. Words come from the CMU dictionary, with letter-to-sound
rules for the rest. It is a Rust library: `tools/build_native.py` builds it
when cargo is installed (cross builds need `rustup target add` and
`cargo install cargo-zigbuild`), and apps without it simply lack it.

**Input.** `amp` shapes what comes in, and `audio.start_tuner()` listens
to the input and returns a Tuner: read `tuner.pitch` (a name and cents)
as often as the screen wants. It shares the input with a recording.

### Period engines

Instruments from before the microphone: a medieval band, a 1916
regiment, an elven court and a dwarven forge, all of them original designs
and all part of [Prismo Instruments](prismo-instruments), whose README and
source files say more about each. The winds are waveguides: the
shawm, crumhorn and pipes are reeds on bores (after STK's Saxofony and
Clarinet), and the bugle and carnyx are lips buzzing into tubes that ring
and bloom. Every one has a player's drift and vibrato, and the drums vary a
little from stroke to stroke.

| Module | Library | Controls |
|---|---|---|
| `gurdy` | `pk_prismo_instruments` | WHEEL, ROSIN, DRONES, DRONE NOTE, BUZZ, COUP, ACTION. A hurdy-gurdy: friction strings on a wheel (the bowed engine's stick and slip), a bourdon and mouche droning while any key is held, and the trompette's buzzing bridge, jerked in time (COUP follows the tempo), and the machine itself: rosin hiss under a not-quite-round wheel and the tangents clacking onto the string (ACTION) |
| `pipes` | `pk_prismo_instruments` | CHANTER, DRONES, DRONE NOTE, GRACE, BAG. War pipes: a double-reed chanter over three cylinder drones (two tenors beating slowly), a high-G gracenote cutting each new note, the bag's wavering pressure and the drones groaning up into tune. LEGATO by default. Striking in from an empty bag, the first note squeals an octave high before the pressure settles (longer with a looser BAG) |
| `shawm` | `pk_prismo_instruments` | BORE (SHAWM, CRUMHORN), BITE, SIZE, BREATH, TONGUE. The double reeds: an open cone (every harmonic, loud) or a capped cylinder (odd harmonics, a soft buzz), brighter as they're played harder. TONGUE: each note begun with the tongue's release, a push and a spit (slurred LEGATO notes are not tongued) |
| `brass` | `pk_prismo_instruments` | PITCHES (BUGLE, VALVES), KEY, LIPS, BLAT, MUTE. A lip reed. BUGLE holds every key to the natural harmonics of KEY, as nature tunes them (the 7th well flat); louder is much brighter; BLAT scoops up into the note with a splat of air |
| `field` | `pk_prismo_instruments` | DRUM (SNARE, TABOR, BASS, TIMPANI, FRAME, KIT), TENSION, SNARES, MUFFLE, ROLL, FLAM, ACTION. Membranes at their modal ratios with stick noise and snare wires. A held key ROLLs (alternating hands); FLAM adds a grace stroke; MUFFLE is the cloth of a funeral march. KIT: C2 bass, C#2 frame, D2 and E2 snare, D#2 tabor, F2 to G3 timpani at pitch, frame above. ACTION: the stick's click as it lands (wood, felt or palm) and the snares buzzing in sympathy with the other drums |
| `harp` | `pk_prismo_instruments` | TONE, DECAY, BODY, SHIMMER, RUN, ACTION. Gut strings plucked over a soundboard; SHIMMER lets the open fifth and octaves ring along, RUN sweeps a pentatonic glissando up into each note. ACTION: the finger's snap leaving the string (flesh or nail, with TONE) and the palm stopping a string let go |
| `carnyx` | `pk_prismo_instruments` | GROWL, RATTLE, HEAD, BLARE, TONGUE. A bronze war horn with a beast's-head bell: the lips falling into the octave below (GROWL), the loose tongue buzzing in the jaws (RATTLE). TONGUE: each blast begun on the tongue, a harder push with air and spit (slurs untongued). The bugle's own BLAT does that job for brass |
| `forge` | `pk_prismo_instruments` | STRIKE (ANVIL, HAMMER, CHAIN, QUENCH, BELLOWS, KIT), METAL, WEIGHT, DAMP. The smithy as a kit: an anvil's inharmonic clang tuned by the keys, a sledge on stone, a dropped chain's links, a quench's hiss and crackle, the bellows' breath. An anvil's modes beat as it rings (the same anvil the same way each time), and each blow lands on a different spot of the face |
| `positive` | `pk_prismo_instruments` | STOPS (FLUTE, PRINCIPAL, REGAL, PLENUM), CHIFF, WIND, TREMULANT, ACTION. A carried chamber organ: flue pipes that spit as they speak (their upper harmonics first), bellows that hiss and sag under many notes, every pipe tuned a hair from its neighbours. ACTION: the keys knocking down and ticking up, and the wind chest's thump as a pallet opens |
| `gramophone` | `pk_gramophone` | MEDIUM (CYLINDER, DISC, WIRELESS), WEAR, WOW, HORN, MIX. An acoustic recording: the narrow band, mono, the horn's honk, hiss, crackle and the scratch once a turn, the motor wavering; WIRELESS fades and whistles |
| `stage` | `pk_stage` | DISTANCE, SIDE, WALLS. Where a player stands in the hall, on a channel after its instrument: further back is quieter, duller and narrower, with the first echoes off floor and walls arriving sooner and nearly as loud; SIDE places by the arrival time and level at each ear; the direct sound is never delayed, so players at different distances stay in time |
| `ensemble` | `pk_ensemble` | PLAYERS, SPREAD, LOOSE. One voice made a section: each extra player comes in a few milliseconds early or late, sits a few cents off and wanders, plays a little louder or softer, brighter or duller, and stands elsewhere across the stage. No regular sweep, so not a chorus. Balanced to sound as loud as the soloist; PLAYERS 1 passes the voice through untouched |
| `hall` | `pk_hall` | SIZE, DAMP, PREDELAY, WIDTH, MIX. A large room's long tail: four diffusing allpasses into an eight-line feedback delay network (Householder mixing, highs lost on each pass, two lines gently moving so it never rings metallic). SIZE runs from about 0.8 s to 6 s |

Factory presets: Village dance and Lament (gurdy), Highland and Lament at
dawn (pipes), Town wait, Crumhorn consort and Great bass (shawm),
Reveille, Last post and Muted cornet (brass), Regimental kit, Snare roll,
Funeral drum and Timpani (field), Elven court and Glissando (harp), War horn and
Deep hall (carnyx), Smithy, Ringing anvil and Sledge (forge), Chapel, Stopped flute, Regal and Full
plenum (positive).

### Both engines

They are original designs. Their controls were chosen after the engines in
Teenage Engineering's OP-1 field guide, which documents only control names;
nothing about how those engines work was available or used.

## Modulation: envelope and LFOs

**The envelope** lives in `pk_voice.h`, shared by every note engine.
Modules list `PK_ENV_PARAMS(...)` among their controls, which gives them
`env_attack`, `env_decay`, `env_sustain` and `env_release`, so
one envelope page (an EnvelopeView over four ParamKnobs) works for any of
them. Decay and release are
exponential and reach -60 dB in the time shown. An attack always runs to
the top, so even a note let go at once is heard.

**LFOs** live in the engine: four of them, each able to move one control of
any module, or the pitch of a module that plays notes (on top of the pitch
wheel). Shapes: sine, triangle, saw, square, random (a new value each
cycle) and drift (gliding between random values). Depth is in the
control's own terms, logarithmic for a log control, so a cutoff sweep
sounds even. The value the user set is never changed, and comes back when
the LFO lets go. RETRIG restarts the cycle on every note. Further shapes:
ramp (rising saw), exp (a falling curve) and blip (a short tick each cycle).

**Sources.** SOURCE swaps the wave for a level to follow: INPUT (the
device input), MIX (the main out), NOTES (open while any key is held) or
VELOCITY (the last note's). RATE then sets how quickly it follows. FADE IN
brings the LFO in over that many milliseconds after each note. Tremolo is
an LFO on a strip's level; an LFO on the pitch with a NOTES source and a
long FADE IN gives delayed vibrato. ENVELOPE follows how loud the LFO's
own target sounds.

**Two destinations.** TARGET 2 and DEPTH 2 move a second control by the
same value at its own depth (saved by name like the first). The guide's
LFO kinds are ready-made from these:

    audio.add_tremolo("lead", rate=5, pitch=0.2, volume=0.3, shape="SINE")  # pitch and volume
    audio.add_value_lfo("lead.f1_cutoff", "RAMP", 2.0, 0.4, on_notes=True)
    audio.add_random_lfo("lead.a_detune", rate=4, smooth=True)
    audio.add_velocity_lfo("lead.f1_cutoff", 0.5, volume=0.4, slot="lead")
    audio.add_element_lfo("lead.a_warp", "INPUT")       # or "MIX", "ENVELOPE"

The MIDI LFO is MIDI learn (any CC to any control).

**Tempo sync.** An LFO's SYNC picks a note value (1/32 to 4 bars, with
triplets and dotted values); RATE is then ignored and the phase is taken
from the beat itself, so it stays locked through tempo changes and starts
in the same place every time the song does. The delay has the same SYNC
control for its time. The engine learns the tempo from the sequencer's
transport (`engine.set_tempo(bpm, anchor_frame, anchor_beat)` without it);
a change lands on the frame it names.

    lfo = audio.add_lfo(target="filter.cutoff", shape="TRI", rate=0.5, depth=0.3)
    audio.params.set_lfo_target(lfo, "fm.pitch")      # vibrato instead

LFOs are ordinary parameters (`lfo1.rate` ...), so they are saved in
projects, shown with the usual components and MIDI-learnable. A project
stores the target by name, so it survives changes to the module list.

`LfoView("lfo1")` shows one with its shape and a dot riding it; knobs it
moves show a second dot for where the control is right now. Only those
dots repaint.

## The sampler

    audio.load_plugin("pk_sampler")
    audio.add("sampler", "pads")
    audio.load_sample("pads", "found.wav")
    audio.chop("pads", 16, "transients")          # a pad per hit (or 16, 8, 4 equal parts)
    audio.load_kit("pads", ["kick.wav", "snare.wav", "hat.wav"])   # or a kit of files

One engine, two MODEs. **KEYS** plays the sample across the keyboard: ROOT
is its own pitch, TUNE and FINE shift it, START and END pick the part that
plays. LOOP repeats from LOOP START (a share of that part) to the end,
jumping back with a CROSSFADE over the seam (FORWARD) or turning round
(BOUNCE). **KIT** gives sixteen pads from FIRST PAD upwards, each with its own
part of the sample and its own TUNE, LEVEL, PAN, REVERSE and CHOKE group (a
pad cuts off the others in its group, as a closed hat cuts an open one).
Both have eight voices, the shared envelope on every note, ONE SHOT (play
to the end whatever the key does), REVERSE and VELOCITY. Reading is 4-point
Hermite; a voice taken for a new note fades over 2 ms first.

Pad controls are ordinary parameters (`pad_id("pads", 0, "tune")` is
`pads.p1_tune`), so they are saved, undoable, MIDI-learnable, and can be
moved by LFOs and locked per step by the sequencer. A kit of files is
written end to end as one WAV in `samples/kits` (resampled to one rate, with
a little silence between), so a project keeps it like any sample.
`chop(..., "transients")` finds hits in a 5 ms loudness envelope.

Views: `SamplerView` (the sample with what plays of it: the part and loop
in KEYS, every pad's part in KIT, a line for each sounding voice),
`KitPads` (A plays a pad and picks it) and `PadKnobs` (the picked pad's
seven controls). The menu gains "Kit from folder" and "Chop to pads".

A control whose unit is `"note"` shows as a note name (ROOT: C4); modules
may now have up to 192 controls (`PK_MAX_PARAMS`).

**Root notes.** `audio.detect_root("keys")` finds the pitch of the part a
sampler plays (YIN in C, over several windows of the steady part) and sets
ROOT to the nearest note and FINE to the rest, so the root key plays it in
tune: a sample at 452 Hz becomes A4 with FINE at -47 cents. It says when it
is unsure: noise and most drums get nothing, and a chord is named by its
lowest note with a low confidence. When you load or sample into a sampler
in KEYS mode it runs by itself and applies only what it is sure of
(setting `sampler.auto_root`). `audio.tune_pads("drums", 60)` tunes every
pitched pad of a kit to one note. The library stores each sample's note,
and the browser shows it ("A3 +12ct").

**The beat grid.** `chop(..., "beats", bpm=120, division=0.25)` cuts every
sixteenth; `chop(..., "transients", snap=True)` moves each hit to the
nearest grid line within half a division, so the pads line up with the
tempo (`bpm` defaults to the engine's). `loop_bpm(seconds)` says what tempo
a loop of 1, 2, 4 or 8 bars is at. The sampler's LOOP BEATS holds a loop to
a whole number of beats at the tempo, from LOOP START, and follows tempo
changes.

**Playing.** PLAY: RESAMPLE ties pitch and speed together, as tape does;
STRETCH keeps them apart, so the part moves at SPEED (0.25 to 4) whatever
the key, and the key only sets the pitch. Stretching overlaps two 50 ms
grains, each started where it best lines up with the one already playing
(within 6 ms), which keeps the pitch steady: within 2 cents here, at
speeds from half to double and transposed. GLIDE slides each KEYS note
from the one before (osc and fm have GLIDE too; `PK_GLIDE_PARAM` and
`pk_glide` in `pk_voice.h` for your own instruments).

**Editing samples.** MENU > "Edit sample": trim to START and END,
normalize, fade in and out, reverse, and +-6 dB (`audio.edit_sample`).
Every edit writes a new file in `samples/edits`, so the original is never
changed, and one undo puts the previous sample (and START/END) back.

**Resampling.** `music.resample("pads")` plays the song into a sampler slot
(no tail, so a loop stays a loop), or `strip="bass"` for one mixer strip;
`audio.resample("pads", seconds, ...)` without the sequencer. The take is
kept in `recordings/`. MENU > "Resample into ..." chops it onto the pads in
KIT mode.

## Mixing

    mixer = audio.mixer
    audio.add("fm", "fm", channel=0)          # modules go on a channel (0-7) ...
    audio.add("delay", "delay", channel="a")  # ... a send bus ("a", "b") ...
    audio.add("filter", "tone", channel="master")   # ... or the master chain
    mixer.channel(0, "bass")                  # channel 0's strip, keyed "bass"
    mixer.bus("a", "echo")                    # bus a's return strip
    audio.params.set("bass.send_a", 0.3)

**Strips** have LEVEL (dB; -70 is silence), PAN (balance: the far side
follows an equal-power curve, centre is unity), MUTE, SOLO, SEND A, SEND B
(after the fader), OUTPUT, and an EQ before the fader: LOW (a shelf at
120 Hz), MID with MID FREQ (a bell) and HIGH (a shelf at 8 kHz), each
+-15 dB; at 0 dB the EQ is skipped and the sound is untouched bit for bit.
They are ordinary parameters, so they are
saved in projects, undoable, MIDI-learnable, and can be moved by LFOs and
locked by sequencer steps. Every gain glides across 64 frames, so nothing
clicks. Meters read peaks after the fader that fall back about 20 dB a
second; reading them changes nothing.

Channels without a strip play straight into the main mix, so an app that
never touches the mixer sounds exactly as before. Buses always return to
main, with or without effects on them. Solo silences the other channels
and their sends; buses carry on.

**An external mixer.** `Audio(app, outputs=8)` opens an 8-output interface.
A strip's OUTPUT sends it to its own pair (OUT 3-4 ... OUT 15-16) instead of
main, to mix on a hardware desk; buses can go out too. Main gets the master
volume; the other pairs do not (the desk sets their levels). On a device
with fewer outputs, a pair it does not have folds into main, so nothing is
ever lost; `audio.backend.device_channels` says what the hardware has.

**A control surface.** `audio.add_surface("generic")` or `("mackie")`, or
from the menu (MIDI > Control surface), remembered between launches. Faders,
pan knobs, mute, solo and select drive the strips in the order the mixer
made them, eight at a time, with bank buttons to reach the rest. Values go
back out to motor faders, LED rings and button lights. The generic layout
uses soft takeover for faders that do not move by themselves: a control
takes hold only once it reaches the strip's value. Messages a surface uses
never reach CC bindings or play notes. A layout is a dict, so other
controllers need no code (see `surface.py`).

The fader law is shared by the screen and the hardware: 0 dB at three
quarters of the travel, +5 at the top (`fader_db`, `fader_position`).

`ChannelStrip(key)` draws a strip from `Fader`, `MiniParam` and `Toggle`,
all built on `use_param`; the mixer page is the app's (Pocketbox has one).

## Audio in, samples and bouncing

**Input.** `Audio(app, inputs=1)` (or 2) opens the interface's input in the
same callback as the output, so there is no drift between them; a device
with no input falls back to playback only. From the menu, "Sample input"
records it and "Stop sampling" loads the take into the current sampler.
`audio.add_input("mic", channel=2)` puts the input on a mixer channel, with
GAIN (dB) and SOURCE (MONO, LEFT, RIGHT, STEREO), to monitor it, effect it
and route it like anything else.

**Samples.** WAV, FLAC and MP3, stereo mixed down in C; up to five minutes held in memory, longer ones streamed (below).
`audio.load_sample("grain", path, background=True, done=...)` reads the file
on a thread; only that module goes quiet while it takes the new sample, the
rest keeps playing.

**Packs.** A sample pack unzipped into `packs/` opens from the menu
("Open a pack..."), or `PackBrowser(folder)`. `Pack.scan(folder)` reads
what the file names say: the tempo ("90bpm", or a bare number beside a
key or in a loops folder), the key ("Am", "F#min", "Bbminor"; read in
sharps), the role (chord, pad, bass, lead, arp, pluck, keys, guitar,
drums, perc, vocal, fx, texture) and the kind (loop, one-shot, MIDI,
texture, a song starter's part, a preset for another instrument: listed,
not played); a loop is paired with the MIDI file of the same name. In the
browser, L1/R1 pick the kind, L2/R2 the role, Y keeps what fits the song's
key (the same key or its relative), A plays an item (a loop stretched to
the song's tempo) and X uses it: a loop onto a new track, sliced on its
own grid so it follows the song's tempo (`use_loop`, its MIDI onto a
prism too), a one-shot across the keys (`use_oneshot`), MIDI onto a track
(`use_midi`), any sound into the drone (`prismo.drone.play`), a whole song
starter made into tracks at its tempo (`use_starter`), or the song's tempo
and key from the name (`set_song_from`). `slice_to_track(...,
loop_bpm=90)` is the slicing underneath.

**Rendering other instruments.** `tools/render_presets.py` runs on your
computer with your own copy of a plugin (VST3, or an Audio Unit on macOS,
through `pip install pedalboard`) and turns its presets into what Pocketry
plays: a folder of WAVs per preset, one per note and named for it ("Glass
Pad C4.wav"), every note at the same gain with the loudest at -1 dBFS, for
`audio.load_multisample(slot, folder)`; or with `--drone`, one long take
per preset with a loop baked in (and named in the WAV), for a drone's
SAMPLE source. Presets come from files the plugin loads (`--presets
*.vstpreset`) or, for any plugin, from its own window (`--pick`: choose a
preset there, close it, name the take). What you render is yours, and
stays on your devices.

**Other synths' presets.** The converters for Serum 2, theRiser and AIR Iona
write patches for Prism, so they live with it, in the Prismo repo
(`engine/tools/`, described in `engine/docs/converting.md`). What they write goes
in an app's user folder, under `presets/prism/`.

**Streams.** A long sound needn't sit in memory. `audio.streams.open(path)`
decodes it once, a piece at a time, into a raw file in the user folder's
cache (named for the file's path, size and time: the next load decodes
nothing), and adds it to the engine's stream pool: its first two seconds
pinned in memory so it starts at once, the rest read from disk by a loader
thread as the audio thread asks, two blocks (0.7 s) ahead of every reader.
Memory is the pool, 32 MB by default whatever the sounds' lengths (an hour
is fine), plus the pinned starts; `audio.streams.stats()` says how full it
is, how many reads came too late (they play as silence: never a click of
garbage) and how many blocks were read. The drone and the sampler stream
any sound longer than eight seconds by themselves (`stream=True` on
`prismo.drone.load_sample` or `load_sample` forces it), so neither has a length
limit; the sampler's `samples[slot]` is then a `StreamedSample`, whose
`data` is a memory map of the cached file (overviews and chops read it
from disk through the page cache). A multisample whose files add up to
more than 16 MB goes as one stream, every zone's first half second kept
in memory so each key speaks at once (`pk_engine_stream_pin`). A
streamed sampler likewise keeps half a second in memory from its START,
LOOP START and each pad's start, and before each end (the voice reads
ahead there to fade out); move one and the old place is let go
(`pk_engine_stream_unpin`, which never lets go of the file's own start).
Projects remember which.

**The sample library** (`audio.library`) indexes every WAV, FLAC and MP3
in the factory, samples, recordings and bounces folders, subfolders
included: length, rate, channels, peak level and an overview waveform for
each. It scans on a thread at start and reads only new or changed files
(200 two-second files take about 0.1 s here the first time, 0.01 s after),
keeping the index in `user/library.json`. Favourites and recently used are
kept apart from the measurements, so a damaged index costs a rescan, never
your favourites.

Samples can be tagged (`library.set_tags`, or "Tag..." in the browser's X menu): a search
matches tags too, `query(tag=...)` filters by one, and the menu offers the
most used tags as shortcuts.

`SampleBrowser` is what "Load sample" opens: ALL, FAVORITES and RECENT
views (L1/R1), search by words in the name and folder (SELECT), the
highlighted sample's waveform from the index (nothing read from disk),
Y to audition, auto-audition while scrolling (X menu, remembered), and a
plain file browser for anything outside the library, such as a USB stick.

Auditioning plays a sample once, straight to the main output after the
master chain, outside the mixer and never in a bounce. A new sample
replaces the old with a one-chunk fade. The handoff to the audio thread is
lock-free: the audio thread never waits for it.

    for info in audio.library.query("kick", favorites=True):
        print(info.name, info.seconds, info.peak_db)
    audio.library.audition(info)
    engine.audition(data, frames, rate)   # any buffer, without the library

**Bouncing.** `music.bounce()` plays the sequence from the top into a WAV in
the bounces folder: whole bars covering the longest track, plus two seconds
for echoes. `stems=True` also writes one file per mixer strip ("song -
bass.wav" ...), each after its fader and pan, with bus returns as stems of
their own; they line up sample for sample and add up to the mix. The menu
has "Bounce song" and "Bounce stems". It runs faster than real time (a
minute of Pocketbox in well under a second here) with the device paused.
Every pass starts from the same state (`engine.reset()` settles controls,
empties delay lines and reseeds the random generators) and chance steps
use a fixed seed, so a bounce is the same every time. Without a sequencer:
`audio.bounce(seconds, path, stems, prepare=...)`.

The bounce plays a copy of the sequence as it was when it began, and the
engine is held for it (`engine.hold()`): knobs turned meanwhile reach the
engine once it is done, notes played meanwhile are dropped, so editing
while it renders never changes the file.

The output's soft clipper leaves everything below -6 dBFS untouched, so
mixes that are not driven into it sum exactly. While it renders, the engine
flushes denormal numbers to zero (SSE's FTZ/DAZ, ARM's FZ), then puts the
caller's mode back: a decaying value drifting into the subnormal range costs
tens of times more per operation, and one module forgetting to flush cost
the struck engine 20x and the organ 2x here.

**Effect MIX.** Delay and reverb share one law (`pk_dry_gain` in
`pocketry.h`, for your own effects too): the effect rises with MIX while
the dry signal stays whole up to halfway, then fades out. A little MIX on
a channel adds a touch; MIX at 1 on a send bus is fully wet.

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

    app.history.record("rename", undo=lambda: put(old), redo=lambda: put(new))
    with app.history.group("clear pattern"):
        ...

## Sequencing

    from pocketry.audio import Music
    music = Music(app, bpm=104)
    bass = music.add_track("bass", slot="fm")            # notes go to the fm slot only
    bass.set(0, 36)                                      # step 1: C2
    bass.set(6, 43, gate=0.9, locks={"fm.amount": 0.8})  # step 7, held longer, brighter
    bass.set(8, [36, 43], chance=0.5)                    # a chord, half the time
    music.play()

**Timing.** The transport maps beats onto the engine's frame counter, and
a thread schedules each step about 120 ms ahead as events at exact frames.
Python can be late without the music being late; a step only lands off
time if scheduling stalls for longer than the lookahead (`sequencer.late`
counts those). Steps land on the engine's 64-frame boundaries (1.3 ms at
48 kHz). A tempo change applies from the end of what is already scheduled,
so the beat stays continuous.

**Parameter locks.** A step can carry its own value for any control. It is
sent to the engine for that frame (`Engine.set_param_at`) and the control
is put back when the step ends. The value the user set is never changed, so
the knob does not jump around while the pattern plays.

**Stop** drops everything still queued (`Engine.clear_events`), silences the
sequenced notes and puts locked controls back.

**Recording.** With SELECT (record) on, notes played on the KEYS page or a
MIDI keyboard go into the nearest step of the armed track (a chord if
several land in one step, without being played twice), and moving a knob
locks its value into the step being heard.

**Quantize.** `sequencer.quantize` (0..1, from the menu: 100, 75, 50, 0%)
sets how hard recorded notes snap to the steps. Below 100% each step keeps
part of how early or late it was played as its `offset` (up to just under
half a step either way), and plays back there; its locks stay on the grid.
`track.quantize(strength)` pulls a track's steps in afterwards (menu:
"Quantize track"), as one undo step. Swing is part of the grid.

**Patterns and the song.** Each track has eight patterns, A to H (or
as many as 26: `add_track(..., patterns=16)`). A on a
pattern in `PatternRow` shows it; while playing, the switch waits for the
playing pattern to come round, so it lands on the bar (`track.cue`); Y
copies the shown pattern there first. A song is a list of parts, each
naming a pattern per track and how many times it repeats; a part lasts as
long as its longest pattern, and the song loops. With song mode on
(MENU), playing follows the song, recording goes into whichever pattern is
playing, and a bounce is the whole song. `SongList` edits it: A adds a
repeat, X removes a part, the last row adds the patterns shown. Pocketbox
has a SONG page. Song edits are undoable; projects keep patterns, the song
and song mode (older projects load into pattern A).

**Editing a step's locks.** Y on a step opens `StepLocks`: each lock as a
bar, left/right to change it, X to remove it, and a row to lock another
control of the track's module at its current value. The step grid shows
32 steps at a time and follows the playhead through longer tracks
(`StepGrid(track, page=1)` to pick a page).

**MIDI out.** A track can send its notes to MIDI out on a channel (MENU >
"MIDI out", 1 to 16), and with "Play inside" off it plays only there. Each
note goes out when the engine reaches its frame, checked every millisecond,
so it is as early or late as one audio block at most; stopping lets go of
every note and sends All Notes Off.

**MIDI clock.** From the menu: follow incoming clock (tempo and start/stop)
or send clock while playing. Sending runs on its own thread and is not
sample-accurate.

On a step cell: A switches it on or off; hold A and press up or down to
change its note (hold Y too for octaves), left or right to change its
length; X clears it. Pocketbox's SEQ page adds START to play, SELECT to
record and L2/R2 to change track.

### Step components, scenes, the transposer

**Step components** are small rules a step carries, any number at once,
scheduled at exact frames, saved with the step and undoable. On a step
screen (Y on a step) they are listed above its locks.

| Component | What it does |
|---|---|
| EVERY N | plays on the first of every N times round the pattern |
| FILL N | plays only on the last of every N times round |
| OCTAVE | moves the notes by octaves |
| WANDER N | moves the notes by up to N semitones either way, at random |
| PICK | plays one note of the chord, chosen each time |
| STRUM | spreads a chord over a share of the step (negative: top note first) |
| LOOSE | nudges the timing (up to a quarter step) and velocity at random |
| REPEAT N, FADE | plays the step N times in its own length, each FADE quieter |
| BEND | slides into the note from up to an octave away |
| JUMP N | after this step, carries on from step N |

    bass.set_component(4, "repeat", 3)
    bass.set_component(12, "fill", 4)

**Scenes**: sixteen stored arrangements, each track's pattern and mute.
`music.store_scene(i)`, `music.recall_scene(i)` (at once when stopped; each
track on its next bar while playing), `music.add_scene_to_song(i)` (song
parts now carry mutes too). `SceneRow()`: A recall, Y store, X clear, SELECT
add to the song.

**The transposer** moves every following track together, in key: KEY,
SCALE (major, minor, dorian, mixolydian, harmonic minor, phrygian, lydian, two pentatonics,
chromatic), SHIFT in steps of the scale, and a progression of up to eight
parts, BARS long each, following the transport. Notes move within the
scale, so a shifted phrase never lands off it. Set `track.follow = False`
for drums. `music.transpose_to(note)` shifts by hand; `TransposeView()`.

**Punch-in effects** are held for a moment: `audio.add_punch_in()` puts the
`punchin` module last on the master chain, and `audio.punch("REPEAT")` ...
`audio.punch("OFF")` (or `PunchPads()`, held with A) plays REPEAT (the last
DIVISION looped), ROLL (the loop halving every beat), STOP (the tape
slowing to a halt over a beat), LOW and HIGH (filters sweeping over a bar),
REVERSE, GATE, SLOW (an octave down) or THROW (the input cut, its echo left
ringing), with AMOUNT against the dry sound. None of it goes into undo.

**Presets** keep one engine's sound: `audio.presets.save("lead", "Glass
bell")` writes user/presets/<module>/Glass bell.json, `audio.presets.load(slot,
name)` puts it into any slot of that module as one undo step, `list(module)`
gives the factory ones (48, for nineteen engines) then yours. `PresetBrowser(slot)`:
A load, SELECT save, X delete one of yours. Wavedraw presets keep the drawings.

**The multisampler**: `audio.load_multisample("piano", folder_or_files)`
maps recordings across the keys of a `multi` slot. Each root note comes
from the file name ("Piano C#3", "pad_60") or its pitch; keys are shared
half way between roots; files with the same root become velocity layers
(by pp ... ff, soft/hard or v1, v2 in the name, otherwise name order).
Kept with the project. `MultiSampleView(slot)` shows the zones and lights
the one playing.

Pocketbox has pages for all of these: SCENE, PUNCH, KEY, and Z.PRE for the
ZOO engine's presets.

### The mod matrix, wavetables, pattern makers and gear

**The mod matrix**: sixteen routes, each moving any control (or a slot's
pitch) by a source times AMOUNT, on top of its knob and the LFOs.
VELOCITY, KEY, PRESSURE, RANDOM (new on each note) and BEND follow the notes
the target's slot was sent; WHEEL (MIDI CC 1) and CONTROL2-4
(`audio.mod.set_control`), LFO1-4, NOTES, INPUT and MIX are shared.

    audio.mod.add("VELOCITY", "lead.cutoff", 0.5)
    audio.mod.add("WHEEL", "lead.pitch", 0.08)

Undoable, kept with the project; `ModMatrixView()` shows each source moving.
A route moves the whole slot (all its voices), not each voice on its own.

**Wavetables**: the `wavetable` engine plays up to 256 frames, POSITION
blending between them, each frame kept per octave with only the harmonics
that octave can carry. WARP, UNISON (1-7, spread by DETUNE across the
stereo field), FILTER. `audio.load_wavetable(slot, "Formant")` loads a
factory table (Formant, Harmonics, Bell) or any wavetable WAV (frame size
from its "clm " chunk, else 2048). `WavetableView(slot)`.

**Prism** (`pk_prism`) is the deep one: a synth the size of the big
software ones, made to take their presets and to be played as it is, on a
desktop in full and on a handheld within its device profile's limits.
Three oscillators, A, B and C, each a WAVETABLE (its own table: OCTAVE,
SEMI, FINE, POSITION, UNISON 1-16 with DETUNE, BLEND and WIDTH, PAN, start
PHASE and RANDOM) or a SAMPLE (one file across the keys, or a multisample
of up to 64 zones, from memory or streamed from disk: START, START RANDOM,
LOOP off, on or BOUNCE between LOOP START and END, KEYTRACK; a stereo
recording plays in stereo, its side kept beside the mixed-down middle,
unless the device's profile says `"prism": {"stereo_samples": false}`; a
multisample moved by OCTAVE or SEMI reads the zone of the key it sounds,
so an octave down is the lower recordings, not these slowed), GRANULAR
(grains of the sample through a window, as long as the key is held:
POSITION where, WARP the grain size 10-500 ms, WARP 2 how many a second,
2-200, BLEND how far they wander, DETUNE and WIDTH their spread, SCAN
how fast the place moves on through the sample, 1 as recorded, round the
loop) or
SPECTRAL (the sample's spectrum, read at sixty-four moments along it at
the harmonics of its root, made a table of its own that plays at any
pitch: POSITION where in the sound, SCAN moving on through it as it
plays; a sample held in memory, not a streamed one), each with KEY
LOW and HIGH, UNISON copies on DETUNE or STACKed on octaves, fifths or a
chord (major, minor, sus4, maj7, min7, power), KEYTRACK (off: a table plays
as if every key were middle C), two warps of eighteen kinds (BEND, SYNC, PWM, ASYM, MIRROR,
FLIP, QUANTIZE, PHASE DIST, SELF FM; FM, AM and RING from another
oscillator, the sub, the noise, or a filter's output a block behind; FOLD,
DRIVE, LOW- and HIGH-PASS; EVEN/ODD, keeping the even or the odd
harmonics; DEEP FM, FM swung eight times as far, to four cycles), and a DRIFT for the whole voice: how many cents each unison copy
wanders in pitch on its own, so a wide unison isn't a set of fixed lines and a ROUTE (F1, F2, both FILTERS, or DIRECT past them) with
a BALANCE between F1 and F2 when they run side by side. A SUB (sine, triangle,
saw, square) and NOISE (white with a COLOR, or a sample of its own,
following the key or not), each routed and balanced too. Two filters of sixteen kinds
(LOW 6/12/18/24, HIGH 12/24, BAND 12/24, NOTCH, PEAK, ALLPASS, FORMANT
with a vowel, LADDER, COMB+ and COMB-, DIFFUSE) with CUTOFF, RESO, DRIVE,
KEY, MIX, VAR and a left/right SPREAD, in SERIAL or PARALLEL. ENV 2-4 with
HOLD and a curve for each stage, and the amp envelope too; ten LFOs (sine,
triangle, saws, square, random, smooth, DRAWN, and the chaotic LORENZ and
ROSSLER; FREE, per NOTE or ONCE; PHASE, RISE, SMOOTH; synced or in Hz);
RISE, going 0 to 1 over RISE TIME or RISE SYNC bars from the note's start,
and FALL, 0 to 1 over FALL TIME from its release (for risers and drops);
eight MACROs; and 64 routes, each a SOURCE, DEST, AMOUNT, an AUX source it
is multiplied by, a CURVE and BIPOLAR, onto 242 destinations (among them the amp envelope's times, sustain and
curves and the other envelopes' curves, all six knobs and the LEVEL, LO
and HI CUT of every effect, the bus sends, each filter's output level,
the noise's colour and pan, the sub's pan and pitch, each oscillator's
WIDTH, SCAN, BALANCE and the PHASE a note starts at, and each LFO's
SMOOTH and PHASE). After the voices, a rack of twelve
effects in order, each with its own LEVEL (+-24 dB), LO CUT and HI CUT
after it, each PLACEd on the main rack, one of two send buses
(BUS 1 and 2 SEND take the voices before the rack; each source and
filter also has a send of its own, A > BUS 1 and the rest on the SENDS
page, and a source ROUTEd to NONE or a filter at F1 > MAIN nothing is
heard only through those; the buses' effects run on what they're sent
and come back after it), or one of three bands
the main rack splits into at SPLIT LOW and SPLIT HIGH (they add back up
exactly, at the next MAIN slot or the end):
REVERB, DELAY (stereo, ping-pong, mono; synced), CHORUS, FLANGER, PHASER,
COMP, MULTIBAND (the "OTT" squeeze: three bands joined so they add back up,
at 120 Hz and 2.5 kHz or where the slot's WET LO and HI CUT are set, each band lifted
from below by its own amount), EQ, DISTORTION (nine shapes),
FILTER, DIMENSION, FREQ SHIFT, UTILITY, CONVOLVE with an impulse
response and HALL (a room that starts with the sound, then rings on;
its highs fade sooner as DAMP rises, its lows under LO-DAMP sooner still), each with a MIX and seven knobs A-G (its page says what each does
for the effect chosen; the REVERB's G is BLOOM, how long the sound keeps
going in, so the tail holds its first level before it falls). 840 controls. A wavetable loaded with
`audio.load_wavetable` is made ready on a thread of its own while the
old one plays on, then swapped in. `make race` in the Prismo repo's `engine/` runs it
under ThreadSanitizer (workers, views reading while it plays, tables
swapped between blocks): clean. Built to fit a handheld: tables are
read in fixed point (a shift, a mask and a lerp), each oscillator runs a
block of 32 samples per copy, a warp's curve is drawn into a table only
when its amount moves, and the voices are shared among worker threads
beside the audio thread (each takes the next voice by ticket, the audio
thread too, so it never waits on a worker that hasn't woken; the device
profile's `"threads"`, else one less than the cores, up to three). On one
desktop core, eight notes: a held chord about 1.4%, three oscillators at
sixteen-fold unison 7%, with FM, a fold, a ladder and four effects 20%
(13% with one worker beside it); the twenty Serum presets converted here
3% on average, 7% at most. `prismo-engine/tools/bench_patches.py` measures any patch or
folder of them, with `--threads` and an estimate for a Cortex-A53
(`--a53`: about 4.5x a desktop core); Pocketry Check measures Prism on
the device itself and writes the threads and unison it can carry into
the profile. The extras go in with
`audio.load_wavetable(slot, table, osc="c")` and, with `prismo = Prismo(audio)`,
`prismo.load_sample(slot, "b", file_or_folder)`, `prismo.load_noise(slot, path)`,
`prismo.set_lfo_shape(slot, lfo, points)` and `prismo.load_impulse(slot, path,
fx=2)` (pocketry/prismo/service.py); projects keep them, and so do presets
saved from the slot (`"wavetables"`, `"samples"`, `"noise"`, `"lfo_shapes"`,
`"irs"`, by path, beside the preset or not). The device profile's
`{"prism": {"max_unison": 6, "max_ir_seconds": 1.5}}` holds a handheld to
what it can play (left alone an impulse runs to 12 seconds: past its first
sixth of a second it is convolved in long blocks, a share at a time, which
costs a sixth of what four seconds used to). Six factory presets: Wide saws, Glass pad, Reese, Pluck,
Wobble, Comb bell.

**Drone** (in `pk_prismo_instruments`) makes drones. Each key held sounds up to four
sources: built-in voices (CHOIR with a vowel by TONE, ORGAN ranks from 16'
to 1', REED, BOWED with a wandering bow, GLASS, AIR rung at the pitch) or
samples (SAMPLE 1-4, `prismo.drone.load_sample(slot, path, which)`, root
note from the name or by ear, kept with the project). Each has LEVEL,
OCTAVE, INTERVAL, BEAT (three copies a few cents apart), SPREAD and TONE,
and a MODE: PLAY, GRAIN (grains of its own last 0.7 s: SIZE, DENSITY,
SCATTER, JITTER to octaves and fifths, REVERSE) or FREEZE (grains of the
first moment, held for as long as the key is). Then a comb resonator on
the note, a low-pass, two LFOs each with a depth on PITCH, COMB, SWELL,
FILTER and grain POSITION. Sixteen beds need no key: wind, rain, rumble,
hiss, crackle, bells, chant, hum, water, fire, insects, chains, breath,
shimmer, thunder and void, each with LEVEL and TONE; the pitched ones sit
on the last key played, the struck ones strike as soon as they're turned
up. TAPE (DRIVE, WOW), a ping-pong DELAY and an eight-line REVERB (SIZE,
DECAY up to 40 s, DAMP, SHIMMER an octave up) finish it. 112 controls;
everything on, four keys held: about 10% of a desktop core. Eight factory
presets: Cathedral, Hurdy drone, Moorland pipes, Frozen choir, Warped
horror, Glass fields, Night storm, Monastery.
With no key held, no bed up and its tails a second gone, it does no work at all, so a drone left in a set costs nothing until it plays.

Their screens: `DronePages(slot)` puts a face over every page (the four
sources as tiles filled to their level, what each is and how it plays, a
freeze filling, both LFOs swinging, the beds that are up) and lays the
112 controls out as SOURCES and VOICES (a column a source), GRAIN, LFO,
BEDS, BED TONE, SPACE, SAMPLES (A picks a sound from the library for
SAMPLE 1-4) and AMP. `PrismPages(slot)` draws both oscillators' tables
with the frame each reads, then OSC A, OSC B, SUB+NOISE, FILTERS,
ENVELOPES, LFO, MACROS, the sixteen routes as rows of source, destination
and amount (hold A and up or down on a cell; X clears a row) and AMP.
`drone_pages(slot)` and `prism_pages(slot)` give the page lists alone.

**Pattern makers**: `fill_euclid(track, 5, rotate=2)` spreads hits by
Bjorklund's algorithm; `dice_notes` (new notes in the transposer's key and
scale, chord shapes kept), `dice_velocity`, `dice_rhythm`; each one undo
step, seedable. `GenerateView(track)`.

**A preset on a step**: `music.set_step_preset(track, i, "Glass bell")`
plays that step with the preset's sound (as locks, back after the step; the
step's own locks win). On the step screen: the SOUND row.

**External gear**: a track with a MIDI channel keeps controller values
(`music.set_cc(track, 74, 0.6)`) and a program (`music.set_program`), sent
on play before its first note; a step can lock a controller (`"cc:74"` in
its locks), the track's value coming back after it. `MidiTrackView(track)`.

**Chorus**: `chorus` in `pk_fx`: RATE, DEPTH, VOICES (1-3 a side), MIX.

**Scale-locked keys**: `audio.set_scale_lock(9, "MINOR PENT", "FOLD")`
holds keys played by hand to a scale: SNAP plays the nearest scale note,
FOLD makes every key a scale step from middle C. `ScaleLockView()`.

Pocketbox: MOD, MAKE, GEAR and SCALE pages, and the wavetable on ZOO.

### Tunings, expression, freezing, slicing, MIDI files and CPU

**Tunings**: `audio.set_tuning("lead", "JUST", root=57)` retunes a slot's
keys: built-in JUST, PYTHAGOREAN, MEANTONE, WELL (Werckmeister III),
QUARTER (24 steps), 19-EDO, SLENDRO and TRITAVE (Bohlen-Pierce), or any
Scala `.scl` (with a `.kbm` beside it, its mapping). Without a `.kbm`, `root`
plays degree 0 and A4 stays 440 Hz. The pk_poly engines, FM, OSC and STRING
follow it (samplers and the granular engines play pads or a pitch control,
not keys). Undoable, kept with the project; scale lock picks the key, the
tuning its pitch. `TuningView(slot)` shows each key's distance from equal
temperament in cents.

**Per-note expression (MPE)**: `audio.note_bend(note, semitones)` bends
one held note, `note_pressure` and `note_slide` (MPE's CC74) feed it; SLIDE
is a mod matrix source. With `audio.mpe = True` (a setting, for the
controller) MIDI channels 2-16 each carry one note's bend (48 semitones),
pressure and slide; channel 1 stays the whole instrument's.

**The autosampler**: `audio.autosample("lead", "frozen")` plays a slot
across the keys (every 6th from C2, `notes=` and `velocities=` to choose),
cuts each note into a file in `samples/autosampled/<name>/` and maps them
into a `multi` slot: a patch frozen into recordings, for almost no CPU.

**Slices to steps**: `music.slice_to_track("break")` fits the tempo to the
loop in a sampler (1, 2, 4 or 8 bars), chops it at its hits onto the pads and
writes a track that plays each slice where it fell. Change the tempo and the
loop follows; move, mute or swap slices as steps.

**MIDI files**: `music.export_midi("song.mid")` writes what the sequence
plays (a copy of it played into a recorder: chance, components, transposer
and song mode included), a MIDI track per track with its channel, program and
controllers. `music.import_midi("riff.mid")` puts each MIDI track's notes on
a track of sixteenth steps (chords on one step); a long file fills patterns
A-H and becomes the song. Both are in the menu.

**CPU**: `audio.cpu()` gives the render's share of real time (smoothed and
its worst block lately) and each slot's own; `CpuView()` lists them busiest
first. `audio.set_polyphony(slot, 4)` caps a slot's voices; a full engine
takes the oldest voice but spares the lowest and highest held notes. CHIMERA's
voice, critter and mouth stop rendering after half a second of silence (they
cost as much silent as sounding), and can run their airway at a half or a third
of the host's rate, brought back up through a low-pass (`audio.chimera_rate =
"half"`, a setting, for modules added after it; "auto", the default, is half
on ARM handhelds and full elsewhere; `PK_CHIMERA_RATE=half` in the
environment does the same). A tract costs about the square of its rate:
on this desktop, voice 42% of a core at full, 17% at half, 14% at a third;
critter 44%, 10%, 5%; mouth 13%, 8%, 6%. Half loses only breath noise above
12 kHz; a third, above 8 kHz. `python3 tools/cpu_budget.py` times every
engine with 1 and 8 notes on the machine it runs on; run it on the handheld.

### Live: the session grid

`SessionGrid()`: a row per track, a column per pattern. A on a cell plays
that pattern from the track's next bar (at once when stopped), on a track's
name mutes it, on a column's letter sends every track there. The playing
pattern is lit, a cued one outlined, patterns with steps lighter than empty
ones. Pocketbox's LIVE page, with FILL under it.

### Lock lanes

`LockLane(track, "lead.filter")`: one control's lock on every step as a
bar (the knob's value, dimmed, where a step has none). Hold A and move up or
down to set a step, A with left/right to carry the value along and draw a
ramp, X to take a lock away. Pocketbox's LANES page has two.

### Macros and FILL

`MacroKnobs()`: the mod wheel and CONTROL2-4 as four knobs, each moving
every control routed from it. Y on one, then turn any control anywhere, and
the route is made (`audio.mod.learn(1)`); X clears a macro's routes.

FILL: while held (`music.set_fill(True)`, `FillPad()`, on Pocketbox's PUNCH
page), steps with the fill component play every time round, and steps marked
`nofill` rest — the drummer's fill, by hand.

### The arranger

`SongTimeline()` lays the song out in time: a row per track, a block per
song part as wide as it lasts, the pattern each track plays there (a dash
where it is muted), the part playing marked. From the d-pad: a track's
pattern or mute in a part, copy, move and remove parts, their repeats
(`music.set_entry_pattern`, `set_entry_mute`, `duplicate_entry`,
`move_entry`, each one undo step). B plays from the part under the cursor on
the next bar, or with A held when the playing part ends
(`music.jump_to_part(index, at="bar" | "part")`); the part waiting is marked
">". Stopped, the next play starts there.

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

### Splits, layers and chord keys

`audio.set_key_zones([("bass", 0, 59, -12), ("pad", 60, 127)])` splits the
keys played by hand (pads, keyboard, MIDI) across slots, each zone moved by
its own transpose; overlapping zones layer. `audio.set_chord_keys("TRIAD")`
makes one key a chord: POWER, OCTAVE, SUS, STACK, or TRIAD and SEVENTH
built from the scale lock's key and scale (so every chord fits). A key lets
go of exactly what it sounded; the pedal holds it all. Kept with the
project. `KeysView()` sets them up.

### Dice and morph

`audio.presets.dice("lead", 0.3)` makes a new sound near the one a slot has:
every control moved by up to 30% of its range (log controls in their own
steps), stepped ones sometimes switched; level, play mode and glide stay.
`audio.presets.morph("lead", "Glass bell", "Marimba", 0.4)` sets a sound part
way between two presets (or snapshots: `presets.snapshot(slot, "A")`).
`SoundLab(slot)`: DICE, KEEP A, KEEP B and a MORPH knob between them.

### Sidechain ducking

Every mixer strip can duck: `mixer.channel(1).duck(0, db=9, release=150)`
pulls channel 2 down by up to 9 dB whenever channel 1 sounds (fully down
from a key at -18 dBFS) and lets it back over 150 ms: the kick making room
for the bass, the pumping pad. The key is the channel after its modules and
before its own strip, so a muted kick can still duck. Strip controls DUCK
FROM, DUCK and DUCK RELEASE (Pocketbox's DUCK page).

### The tracker

`TrackerView()` shows the tracks as columns of rows, top to bottom, edited
from the d-pad without leaving the grid: a note, an instrument (a preset of
the track's engine for that step), a volume digit and an effect per row.
The same steps the step grid edits, so the two views can be used together.
Effects are step components and step fields under three-letter names: ARP
(a chord played one note at a time, or a note and its octave), VIB (each
note's own vibrato), SWP (each note's own pitch slid over the step), RPT,
BND, OCT, CHN (chance), DLY (late) and LEN (gate). VIB and SWP move one note
at a time (per-note bend), so a chord can have one note sliding.

Blocks: Y+A on a row and again on another copies the rows between; Y+X
pastes them at the cursor, on any track (`track.paste(at, steps)`).

Step entry: with REC on and the sequence stopped, a key played (pads,
keyboard, MIDI) writes its note and velocity at the tracker's cursor and
moves a row down.

Count-in: with REC on, play starts after `music.count_in` bars of click (1
by default; the metronome clicks for the count-in only if it is off);
`music.play(count_in=2)` asks for it any time.

Pattern moves: `track.shift(1)`, `reverse()`, `double()`, `transpose(12)`,
each one undo step (Y+d-pad on the tracker; reverse, double and octaves in
the menu for the armed track).

Chains: `music.set_chain(track, "AABC")` has a track play its patterns in
turn outside song mode, each to its own end, so tracks with chains of
different lengths drift against each other as a tracker's do. `ChainRow`.

Humanize: `music.set_humanize(track, 0.3)` loosens every step of a track
(time and velocity, as the `loose` component); Y+L2/R2 on the tracker.

Directions: `music.set_direction(track, "PINGPONG")` walks a track's
steps FORWARD, REVERSE, PINGPONG (there and back, the ends once) or RANDOM
(the screen showing the step the sound plays); Y+SELECT on the tracker.

Grooves: `music.set_groove(track, "SHUFFLE")` (or LILT, LIMP, PUSH, DRUNK,
or a list of relative step lengths) gives a track its own feel, in place of
swing; SELECT on the tracker cycles it. The chip engine has Tracker lead,
bass, kick, snare and hat presets, for one chip track to play a whole kit
through the instrument column.

### Writing your own views

The library's views use only what an app can use, and a test holds them to
it: nothing private on another object, and no private helpers beyond pure
drawing. So a view of your own can do everything theirs do.

**A control.** `use_param(pid)` binds a component to a parameter and gives
it what ParamKnob and ParamRow are made of: the label, position, text,
MIDI tag, whether an LFO moves it, `live()` for where it is right now, and
`props()` to spread onto your element for focus, adjusting, X to reset and
SELECT to MIDI-learn. It re-renders only when its own parameter changes.

    @component
    def Slider(pid):
        h = use_param(pid)
        return Row(Text(h.label), Bar(h.norm), Text(h.tag or h.text), **h.props("x"))

    ParamPages(pages, knob=Slider)              # every knob page
    ("DRIVE", ["fx.drive", "fx.tone"], Slider)  # or one page

**A picture.** Read the service in a `Draw`'s `watch` and paint from what
the watch saw, so only your picture repaints. Painters are clipped to
their rectangle. Public pieces for the usual pictures:
`Engine.lfo_value` and `lfo_phase` with `ParamStore.lfo_index` and
`lfo_shape()` (an LFO), `Audio.playhead()` (a sample), `ENV_IDS` (an
envelope), `Engine.peaks()` and `param_live()` (levels and modulated
values), `Sequencer.current_step()` and `bar_beat_step()` (the transport).

**The header.** `Audio(app, status=Mine)` and `Music(app, status=Mine)`
put your component in the header instead of the default one; `status=None`
leaves it out.

### Pages belong to apps

The library gives components (views, knobs, grids, the transport bar) and
`ParamPages` to hold tabs; it does not decide what an app's pages are. The
examples each lay out their own, which makes them the place to copy from:
envelope and LFO pages in all four, the sequencer and tempo pages in
Pocketbox.

## Writing a module

A module is a C struct of function pointers. Sources add into the stereo
buffer, effects process it in place. Copy any of `native/src/instruments/`
or `native/src/effects/fx.c` (`pk_dsp.h` has the small helpers they share), then:

    python3 tools/build_native.py --module my_module.c
    app.engine.load_plugin("my_module")

Rules for `process()`: no allocation, no locks, no system calls. Parameters
arrive already clamped and smoothed (about 20 ms) through `set_param`, which
the engine calls on the audio thread. `load_sample` is never called while
`process` runs. Details are in `native/include/pocketry.h`.

A module that plays long sounds can take a stream rather than the sound:
`ctx->host` (NULL where there are none, as on the web) hands out blocks of
it on the audio thread without ever waiting, and a `pk_reader` reads it a
frame at a time (`pk_reader_begin` at the top of every `process`, since a
block is only good until it returns). `drone.c` shows both ways in.

To play notes, give the module an `event` function. Note on and off, pitch
bend and pressure arrive on the audio thread between `process` calls, on a
64-frame boundary (1.3 ms at 48 kHz). `pk_voice.h` has voice allocation
(reuse, idle, quietest released, then oldest) and an attack/release
envelope; `native/src/instruments/osc.c` is a complete example.

From Python, notes go to every module that takes them, or to one:

    audio.note_on(60, 0.8)          # middle C
    audio.note_off(60)
    audio.note_slot = "lead"        # only the slot keyed "lead" hears notes
    engine.note_on(64, when=engine.frames + 24000)   # half a second from now

`when` is a position on the engine's frame clock, which is what the
sequencer schedules against.

ABI version 2 added `event`; version 3 added the tempo to `pk_ctx` (`ctx->bpm`,
for tempo-synced effects, with `pk_division_beats` for note values). Modules
built for an older version are refused with a clear error; rebuild them
against the new header. Give a module a `reset` that returns it to a known
state (empty buffers, reseeded noise): bounces rely on it.

A polyphonic note engine needs very little beyond its sound: `pk_poly.h`
handles voices, glide, the envelope, LEVEL and the module boilerplate.
Write a voice struct with `init`, `start` and `process`, list your
controls followed by `PK_POLY_PARAMS(...)`, and end the file with
`PK_POLY_MODULE(my_synth, "my_synth", "MY SYNTH")`. A whole one, a saw through a low-pass:

```c
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { my_synth_FILTER, my_synth_LEVEL, my_synth_A, my_synth_D, my_synth_S, my_synth_R, my_synth_GLIDE, my_synth_MODE,
       my_synth_COUNT };
static const pk_param_info my_synth_params[my_synth_COUNT] = {
    {"filter", "FILTER", "Hz", 60.f, 16000.f, 4000.f, PK_PARAM_LOG},
    PK_POLY_PARAMS(3.f, 700.f, 0.7f, 250.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[my_synth_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES];
} my_synth;
static void my_synth_init(my_synth *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->f, 0, sizeof(m->f));
}
static void my_synth_start(my_synth *m, int i, int fresh) { /* fresh: the voice was silent */
    if (!fresh) return;
    m->ph[i] = 0.f;
    memset(&m->f[i], 0, sizeof(m->f[i]));
}
static void my_synth_process(void *self, float *io, int frames) {
    my_synth *m = (my_synth *)self;
    PK_POLY_ENV(my_synth, m, env);
    const float g = pk_svf_g(m->p[my_synth_FILTER], m->sr), k = pk_svf_k(0.15f);
    const float amp = PK_POLY_LEVEL(my_synth, m) * 0.35f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d = fminf(0.45f, pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(my_synth, m), frames)) / m->sr);
        for (int i = 0; i < frames; i++) {
            float x = pk_svf_run(&m->f[vi], pk_saw(m->ph[vi], d), g, k, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += x * e;
            io[2 * i + 1] += x * e;
            m->ph[vi] += d;
            m->ph[vi] -= floorf(m->ph[vi]);
        }
    }
}
PK_POLY_MODULE(my_synth, "my_synth", "MY SYNTH")
```

A stepped control can name its steps in its unit, separated by `|`
(`"STACK|TWIN|FAN"`): the UI shows the names instead of numbers.

## Threads

| Thread | Does | Talks to the engine through |
|---|---|---|
| Main | UI, input, files, projects | `set_param` (queue), `load_sample` (brief lock) |
| Audio | The sound card's callback, entirely in C: Python is not involved | `render_s16` |
| MIDI | Reads ports, applies CC bindings, plays notes | `set_param`, `send_event` (serialised by a Python lock) |

If the audio thread ever finds the engine locked it outputs one silent block
and counts it (`engine.dropped`) instead of waiting.

## Other programs' instruments, and Akai's plugins

`prismo/instruments.py` reads SoundFonts (`.sf2`, `.sf3`), `.sfz` and Akai MPC programs (`.xpm`, keygroups and
drums) as zones for `sampled` or pads for `kit`; `contents(file)` lists what's in one, `read(file, id)` and
`read_pads(file, id)` fetch it, and `files_of(file)` names every file it needs. SoundFonts and `.sfz` files are read
by Prismo Sampler's own reader (`prismo-sampler/fonts`, in `libpk_sampled`), the one Prismo's DAW has, so they
keep their vibrato and tremolo, and what the wheel, the pedals, pressure and velocity do to them. `.sfz` effects and
curves are left out, and so are an MPC program's envelopes.

MIDI controllers that come in reach `sampled` by themselves. `engine.control(number, value, slot=...)` moves one from
the app (1 is the wheel, 64 the pedal; 0..1): a module gets it as `PK_EV_CONTROL`.

`pk_mpc` (`host/mpc.py`) runs plugins made with Akai's MPC Plugin SDK: `mpc` is an instrument, `mpcfx` an effect.
They are ARM64 Linux libraries in a folder called `VST2 Plugins`, as on a 64-bit MPC. Each new one is first
tried in a process of its own, and one that crashes, hangs or is only 32-bit is left out with the reason. After
that it shares the app's memory, so this is a check and not a guarantee. The plugins Akai and others sell are
locked to an MPC and don't run here. The library is built for every system, so an app with these slots opens
anywhere, but only 64-bit ARM Linux can run a plugin. One pitch wheel, two semitones either way, is all the bending they get.

## When sound breaks up

`Watch(app, audio)` (`host/watch.py`) keeps `user/perf.csv`: a line a second while there's sound, with CPU, late
blocks, clocks, temperature, whether spreading channels over cores paid, and the dearest slots. An app with a lot
to play should open `Audio` with `block=512` or so, bypass slots it isn't using (they then cost nothing), and say
`FULL_SPEED = True` in its source: `package_port.py` then has the launcher hold the processor's clocks up while
it runs, and put them back after.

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

## What has and hasn't been tested

Tested here (desktop Linux, x86_64, no sound card), 1106 automated tests; CI runs them on Linux, macOS and Windows:

- The engine and modules: level, clipping bounds, smoothing, echo, bypass.
- The mixer, measured: levels in dB, the pan law, mute without a click,
  solo (sends included, buses carrying on), post-fader sends, buses with
  and without effects, the master chain, separate output pairs with and
  without the master volume and folding into main, meters, strips moved by
  LFOs and locked by steps. Control surfaces with simulated messages: soft
  takeover, buttons and their lights, motor-fader feedback without echo,
  relative V-Pots, banks reaching the buses, the master fader, and that
  surface messages never play notes or hit CC bindings. The MIX page drives
  strips and its meters repaint only the meter bars.
- Settings: defaults, debounced and atomic saving, a damaged file, the
  theme and last project coming back. Undo: merging, groups, pauses,
  depth, parameters, LFO targets, steps, file deletes through the browser,
  the button combination and the menu, and loading not being an edit.
- Notes, measured by frequency: pitch, velocity, chords, voice stealing,
  pitch bend, release, scheduled events landing within 64 frames, the event
  queue refusing a flood, grains transposed by notes, MIDI keyboards,
  sustain pedal, and the on-screen pads (including letting go after moving).
- The string model, measured: tuning within 1 cent at both ends of TENSION,
  partial stretch, decay and damping times, stereo width from DETUNE,
  brightness from IMPULSE, velocity, re-plucking, and stability with every
  control at its limits.
- The FM engine, measured: tuning, a pure sine at AMOUNT 0 and steadily
  brighter above, harmonic and inharmonic ratios, exact snapping, all six
  topologies distinct, ORGAN partials, FADE, DETUNE, FEEDBACK, velocity,
  stability.
- Every new engine and effect: listed, in tune (note engines), silent
  after release, every control changing the output, and bounded at every
  control's limits and with a full chord. Specific checks, measured:
  DIGITALNESS quantizing; the vocoder following its voice, silent
  without notes and MIX passing the voice; the transient shaper's
  neutral setting, attack, release and gain; cwo shifting by hertz,
  fazer's notches, the rooms ringing on, mother's gate, nitro opening
  with level, phone's narrow band, punch's thump, terminal's steps.
- PLAY MODE: poly plays both keys, mono and legato only the last, letting
  go returns to the key still held, and legato keeps the envelope where
  mono attacks again. The vocoder: a chord as loud as one note and never
  pinned, and FORMANT moving a sung vowel's character up and down.
- The amp: untouched at its defaults, VOLUME in dB, COMPRESSOR narrowing a
  29.5 dB gap by more than 15, TONE tilting, OVERDRIVE's second harmonic.
  Master out: untouched at its defaults, levels and link, DRIVE lifting
  quiet sound 15 dB and holding loud sound under full scale, RELEASE
  holding the gain down longer. The delay's SPEED wobbling its echo's
  pitch. The tuner: A4, E2, +23 and -30 cents within a cent and a half,
  a string with harmonics, nothing for silence or noise, device bytes;
  listening to the input while recording it, on the null device.
- LFOs: a second destination moving with the first at its own depth and
  sign, ENVELOPE following its target's sound, TARGET 2 saved by name, and
  each ready-made kind; tremolo measured a semitone either way and louder
  on the high half.
- The players, against the exact schedule: every arpeggio type, octaves,
  chord, its length, PAUSE and SKIP, letting go, HOLD, KEY trigger, running
  free while stopped; endless recording, transposing, directions, rotate,
  trigger pattern, manual; finger patterns, POLY, MONO, the default and
  drums; hold's chord, break point, MONO, transpose, clear; sketch's
  snapping, looping, moving, erasing and transposing; tombola's balls
  staying inside, hitting walls, settling without bounce, the motor and
  repeatability; every player saved and loaded; keys going to the player
  through the service and back, hold letting high keys through, a project
  keeping its player. Tap tempo, and the metronome measured on the beats
  with the bar louder and deaf to keys.
- The new screens by buttons, each frame equal to a full redraw: the
  deck's transport, track choice, winding, loop points, lift and drop; the
  knobs following the selected track; the PLAYER knob switching and
  keeping players; every player's picture; a still picture not
  repainting; the sketch pad drawing, stretching and erasing.
- The CHIMERA voice, measured: in tune within 15 cents for each body,
  silent before and after, the last key winning and letting go returning,
  AH and EE brighter than OO, MORPH in between, NASAL changing it; speech
  and song into samples, a mismatched song refused, the service filling a
  sampler slot and the tape, and the menu item.
- The face views: the herd still until it moos and moving while it does
  (the mouth readout open), the head's tongue moving while the voice
  talks live, both equal to a full redraw every frame.
- The second batch of engines: listed, silent after release, every
  control changing the sound, bounded at the limits with a chord, and in
  tune within 25 cents (chip, struck, both tubes, bowed, wavedraw, organ).
  Chip's major arpeggio stepping through its four notes and NOISE spread
  wide; metal ringing over three times longer than wood and POSITION
  changing the modes; both tubes speaking with breath; the bow sustaining;
  wavedraw's sine, saw and a drawing sent in; the organ's 8' alone a sine,
  the 4' an octave up, the rotary making left and right differ; the goose
  honking exactly HONKS times and stopping with the key held; the frogs
  croaking about twice a second. The looper's take length, half speed an
  octave down, overdubbing, BARS at the tempo and CLEAR; the harmonizer's
  fifth and octave within 8 Hz; the shimmer's tail rising toward the
  octave and dying away; the grain delay an octave up. CHIMERA's four
  creatures calling and counting their calls, the mouth's kick, hat and
  hummed note. Every new face still while silent, moving while it plays and
  equal to a full redraw; the wave editor drawing, carrying, reshaping and
  saving, and the drawing being what sounds.
- Step components against the exact schedule: REPEAT and FADE timing and
  velocities, EVERY and FILL counting rounds, OCTAVE, PICK and WANDER,
  STRUM both ways, LOOSE within a quarter step, BEND sliding in, JUMP
  shortening the loop; saved, clamped, unknown ones dropped, undone; the
  step screen by buttons. Scenes: recalled at once when stopped and on the
  bar while playing (patterns and mutes together), unnamed tracks left
  alone, as song parts with their mutes heard, saved, undone, by buttons.
  The transposer: every scale moved a step, an octave of steps and down,
  shift plus progression over the bars, a non-following track left alone,
  saved, by buttons with undo. Punch-in effects measured at 120 BPM:
  untouched when none is held, REPEAT and REVERSE holding the past, ROLL,
  STOP silent within a beat, LOW and HIGH sweeping, GATE chopping, SLOW an
  octave down, THROW leaving the echo, letting go coming back, pads with
  nothing in undo. Presets: all 48 factory ones loading exactly, saving,
  ordering, loading by name into another slot as one undo step, mismatches
  refused, drawings kept, deleting. The multisampler: roots from names and
  pitch, key and velocity mapping, every key in tune within 5 cents from
  its nearest zone, velocity choosing the layer, a bad buffer refused,
  kept with the project, the view.
- The mod matrix: each source moving a control by AMOUNT (velocity and key
  per slot, random new each note, pressure, bend, the wheel from MIDI and
  set_control, an LFO, notes held), a negative amount, pitch as a target
  in tune, letting go, sixteen and no more, undo, the project, the view.
  The wavetable engine: in tune, the built-in table's sine, triangle, saw
  and square measured by their harmonics, nothing aliasing below G7's
  fundamental, unison width, warp, the factory tables and their frame
  size, a bad buffer refused, the project. Prism: in tune, OCTAVE SEMI
  FINE, B alone, sub and noise, low- high-pass and comb, MIX, ENV 2 on
  the cutoff, an LFO sweeping POSITION as heard, a macro on pitch,
  unison's spread, a table into B, everything on and bounded within twice
  real time, a table per oscillator kept with the project, presets
  bringing their tables. Drone: every source sounding and letting go,
  in tune with octave and interval, beat and spread making stereo, grains
  and a freeze that fills and holds, samples at pitch and looping without
  a gap, grains of a sample, an empty sample silent, comb, filter and a
  breathing swell, all sixteen beds alone and bounded, delay, reverb and
  shimmer ringing on then dying away, everything on within real time,
  a sample's root found by ear and kept with the project. Streams: the
  same sound sample for sample as from memory through a pool of 16 blocks
  for a 59-block sound, with no late reads; starved, silence after the
  pinned start and back once read; removed while playing; grains reading
  anywhere within the pool; the loader thread keeping up at four times
  real time; decoding a piece at a time with the sides mixed; long sounds
  streamed and short ones not, the old stream let go, the project; the
  sampler streamed matching it from memory, its overview read from disk,
  STRETCH's grains on a stream; a multisample streamed matching it from
  memory, every zone's start there with no reading at all, and again
  from the project.
  Pocketry Check: a quick headless run with every check reporting and
  none broken, the profile written and merged, a broken check written
  down with its traceback, apps taking the profile as defaults (their own
  settings winning), and the screens from welcome through the buttons and
  the screen test to the report. Drone and Prism screens: every page
  drawing (and repainting exactly as a full redraw), every drone control
  on a page, the face following, a sample picked from the library, routes
  edited in place and cleared, B's table readable, and a page too tall
  for the screen cut at its box the same in a repaint as in a full
  redraw. Packs: what names say
  (and that words aren't keys), a pack read with loops paired to their
  MIDI and a song starter grouped, keys that fit, a loop sliced on its own
  grid at the song's tempo with its MIDI on a prism, a one-shot rooted by
  its name, a texture into the drone, a song starter made a song, the
  song's key from a name, the browser's tabs, preview, fits-the-key and
  menu, and a pack opened from the main menu. The render tool (with a
  stand-in plugin): a preset rendered note by note at one gain and named
  so the multisampler maps it back, silence skipped, a drone take looping
  without a click, the command line loading each preset.
  Euclidean spreads (3 in 8, 5 in
  8, 5 in 16), rotation, filling with notes kept and one undo; dice in key
  with chord shapes kept, velocity bounds, rhythm flips, seeds. A preset on
  a step heard and put back, its locks winning. MIDI tracks: program and
  controllers on play, CC locks and their return, the out queue's order.
  The chorus: dry untouched, wide, still at depth 0, spread by depth,
  bounded. Scale lock: snap, fold, releases, MIDI, off, the view.
- Pocketbox's ZOO track by buttons: ENGINE switching the track's engine
  round the list and the page showing its knobs, Z.ENV following it, the
  chosen engine sounding and the shimmer ringing on after it, and a project
  keeping the choice. The web playground, in headless Chrome and Node:
  all 44 WebAssembly modules sounding, the sequencer stepping and stopping
  clean, step entry from the keys, presets saved and loaded, the vocoder
  and grain playing a loaded sound. Not tried here: Safari, a phone, or
  CHIMERA in WebAssembly (the Rust web target can't be downloaded here; CI
  builds and checks it).
- The moo engine: the scoop and the sag, the mouth opening, the herd's
  spread and the pasture's reflections.
- The tape, measured: a take back sample for sample, at half speed an
  octave down, reversed, recorded at 50 % and 200 % and in tune at that
  speed with no holes, the recording track silent while it records,
  monitoring, levels, pans and mutes, LOOP and GOTO, CHOP repeating every
  quarter second at 120 and picking up where the tape would be, STUDIO
  bit-exact and the others losing top end, lift, drop, copy, erase,
  export, memos.
- LFO sources, measured: velocity, notes held and let go, the main mix,
  the input through the duplex render, RATE setting how fast a source is
  followed, and FADE IN at a quarter, half and full after a note.
  Mutation check: removing the fade or the velocity fails them.
- The envelope's stages and their timing, a quick tap still sounding, and
  retriggering without a dropout. LFO rate, every shape, depth in the
  control's own scale, put-back on release, vibrato together with the
  pitch wheel, retrigger, stepped targets, saving targets by name, and that
  a moving LFO repaints only the dial it moves.
- The sequencer, to the exact frame: sixteenths, loop lengths, swing,
  chords, chance, mute, parameter locks and their put-back order, stop,
  tempo changes, two tracks at different rates, recording without
  doubling, saving. End to end with sound: steps heard within 48 frames of
  their time and a locked step audibly brighter. Timed control changes and
  clearing in the engine. The SEQ and TEMPO pages driven by buttons, and a
  moving playhead repainting only the cells it passes. Run in real time
  with the C audio thread: no late steps, nothing dropped.
- The C audio thread on a null device: callbacks, load, the recording tap,
  and control calls hammering the engine lock while audio runs. Duplex
  on the null device: input and output in one callback, sampling the
  input into the sampler, nothing dropped.
- Tempo sync, measured: the beat at a given frame, a tempo change landing
  on its frame, a synced LFO's phase locked to the beat across a change,
  and the delay's synced time at two tempos.
- The input: each SOURCE mode, a mono interface, GAIN in dB, and on a
  mixer channel through its strip.
- Decoding: stereo mixdown, truncation, damaged files, FLAC bit-exact and
  MP3 to the same tone (files made with ffmpeg), and background loading
  reporting the sample or the error.
- Effects, measured through the input: the strip EQ bit-exact when flat
  and each band within a dB of its setting where it acts and flat where it
  does not; the compressor's static curve (12 dB over at 4:1 comes out 3
  over), knee, makeup, mix and attack time; drive's three shapes and a dry
  mix; the limiter holding its ceiling on loud noise, passing quiet sound
  untouched and delayed by exactly its lookahead, and ramping its gain
  around a single spike.
- Patterns and the song against the exact schedule: patterns apart and
  undone in their own pattern, a cue landing on the bar, a song's parts
  with repeats and looping, a part as long as its longest pattern,
  recording into the playing pattern, saving and older projects; song
  edits undone; the pattern row, song list and paged grid by buttons.
- Editing: trim, normalize, fades, reverse and gain to exact values, the
  original left alone, edit_sample's new file with undo and redo; a step's
  locks adjusted, removed and added by buttons, and Y opening them.
- Resampling the mix, one strip (with a chop) and the song into a sampler.
- Glide on osc, fm and the sampler (between the notes early, on the new one
  later, none at 0); STRETCH keeping length when transposed and pitch when
  slowed, against RESAMPLE; tags set, searched, listed and kept; MIDI out
  sent at the engine's frame, offs before ons, stop letting go, and a
  MIDI-only track. Mutation check: removing the grain alignment fails it.
- Root detection, measured: pitches from 41 Hz to 1.7 kHz within a cent
  (two at the top), at another rate, harmonic tones, a strong octave
  partial, a missing fundamental; nothing for noise or silence; a chord
  named by its lowest note but unsure, and a kick unsure. The root key
  then plays within a cent of the note, as one undo step; automatic only
  when sure, allowed and in KEYS mode; pads tuned to a note; the library
  and browser showing it.
- The beat grid: grid lines, chops every sixteenth and every beat, hits
  snapped to the grid, loop tempos, LOOP BEATS repeating every beat to the
  sample at 120 and again after a change to 80.
- Quantized recording against the exact schedule: full strength on the
  step, half keeping half the timing, none keeping it all and played back
  there, quantizing afterwards, the swung grid, an early step scheduled in
  time, saving. Mutation checks: removing the chord rule, the step nudge or
  LOOP BEATS fails them.
- The sampler, measured: tuning within a cent at the root, transposed,
  with TUNE, FINE, ROOT and bend, from a sample at another rate; START and
  END playing only their part and stopping without a click; reverse; the
  forward loop's seam (a bare jump clicks, the crossfaded one stays within
  the tone's own slope); bounce turning without a jump; gated against one
  shot; velocity; eight voices and stealing without a click; playheads.
  KIT: each pad its part, notes off the pads, FIRST PAD, an empty pad
  silent, pad tune, level and pan, choke groups. Kits from files at three
  rates, even chops, transients found within 8 ms, the service's load_kit
  and chop as one undo step, a project keeping a kit, and the views.
  Mutation checks: removing the crossfade, the steal fade or the choke
  fails them.
- The sample library: only sample folders indexed, measurements, a rescan
  reading only changed files, the index kept between launches, a damaged
  or outdated index keeping favourites, deleted and unreadable files,
  search, favourites, recent order. Auditioning measured in the engine:
  exact output, resampling, position, stop, the swap fade, buffers freed
  only once the audio thread lets go, none after a reset. The browser
  driven by buttons: picking, auditioning, the three views, search.
- Effect MIX: dry whole up to halfway, fully wet at 1, for delay and reverb.
- Bouncing: length, stems adding up to the mix within rounding, a muted
  strip's stem silent, passes identical sample for sample (also with
  sequencer chance steps), the device paused throughout, separate outputs
  folded in and put back, and playback picking up afterwards. Knobs
  turned and notes played on another thread mid-bounce stay out of the
  file and the knob lands afterwards; step and tempo edits mid-bounce
  likewise. Mutation
  checks: undoing the delay's reset or the clipper's clean region fails
  them.
- WAV loading, projects, file operations and their sandboxing.
- MIDI parsing, CC learn, clock tempo, hot-unplug (pipes as stand-in
  ports), desktop ports (a stand-in for pygame.midi), the Bluetooth packet codec.
- Themes and stylesheets: loading, validation, fallback.
- The component runtime: state, keys, effects, flex layout, style states,
  focus movement, event bubbling.
- Incremental updates, with every test frame compared pixel for pixel
  against a from-scratch redraw.
- Every built-in screen driven by button presses, and the packaging tool.
- The layering: core never imports audio, the audio host never imports
  sequencing, core loads and runs with no
  audio layer and no native libraries, and services can join projects, the
  menu, the header and the life cycle.
- Cross-compiling all three libraries for aarch64 Linux (needs glibc 2.27
  or newer on the device) and for Windows.
- Tunings measured by pitch on four kinds of engine (a quarter-tone key at
  269.3 Hz), Scala files and keyboard maps (cents, ratios, unmapped keys,
  periods other than the octave), per-note bend moving one note of a chord,
  MPE from MIDI (a bend before its note, scale-locked keys). Voice caps and
  stealing by which notes still sound; CPU figures; CHIMERA asleep costing
  nothing and waking on a note. The autosampler's files by pitch, layers by
  level, a multi playing them; a synthetic loop sliced onto the hits it was
  made with; MIDI files written and read (running status, velocity-0 offs),
  exported with chance, components and the transposer applied, imported as a
  song.

Not yet tested:

- Anything on a real handheld: latency, CPU load, partial display updates,
  the button mapper with real buttons, fullscreen scaling, how the themes read.
- Real sound output on any platform. The code path to a real device is
  miniaudio's, which is widely used, but Pocketry has only driven its null device.
- macOS and Windows: nothing has been run there yet. The CI workflow in
  `.github/workflows/ci.yml` builds and tests on both, but it has not run
  until the code is pushed to GitHub. Every step was run here on Linux.
- Real MIDI devices, wired or Bluetooth. The BlueZ code in `blemidi.py` has
  never been run.
- Control surfaces: both layouts are written from published conventions
  and tested with simulated messages, not with a controller. Check the CC
  numbers against your own device; a layout is a dict.
- A real multichannel interface. Separate outputs are tested in the
  engine's render; opening more than two outputs has only run on
  miniaudio's null device.

Known limits:

- The per-frame figures above are from a desktop. A handheld's processor is
  several times slower; run the benchmark there.
- A component that reads changing data without `use_watch` shows stale values.
- PortMidi (desktop MIDI) only sees devices present when it starts; use
  "Rescan MIDI devices" in the MIDI menu after plugging one in.
- The input is not part of a bounce.
- Root detection reads a stack of fifths and octaves (C3 G3 C4) an octave
  low, as their common period; check ROOT on pads and chords.
- The library does not index USB sticks (browse them with
  "Browse files"), and loses a favourite mark when its file is renamed.
  Indexing MP3s on a handheld will be slower than the WAV figures above.
- The limiter delays only what it processes: on the master chain, the main
  mix is a millisecond or two behind separate outputs and stems.
- Drive, the fxbox effects, drwave and phase are not oversampled: driven
  hard or played high, they alias.
- How close any of the new engines sound to anything is untested by ear;
  the tests check behaviour, not taste.
- The tape has no split, join or merge drop, and stores 32-bit floats.
  Finger patterns are set from code (no step editor on screen yet).
- PLAY MODE is on the engines built on `pk_poly.h`; fm, osc, string and the
  sampler stay polyphonic. Drum sampler pads have no per-pad attack and
  release or stacked channels.
- The CHIMERA voice costs about a third of a desktop core at full rate
  (0.35 of real time on a 2.1 GHz Xeon); at half rate, the handheld default,
  about a sixth. Whether one live voice keeps up on a handheld is untested:
  run `tools/cpu_budget.py` there, and speak and sing into samples if not. Its handheld and
  Windows builds were not made here (the Rust targets could not be
  downloaded); CI builds them. Engine changes upstream are taken by moving
  the pinned commit on purpose.
- The OP-1's g-force, radio and FM transmitter need hardware the handheld
  does not have and are left out.
- MIDI out timing follows the audio block (5 ms at 256 frames), not the
  sample.
- LFOs run at control rate (every 64 frames, 750 times a second at 48 kHz):
  fine for sweeps and vibrato, too slow for audio-rate effects.
- Notes are not per-channel (MPE). The string engine has no GLIDE.
- The `port.json` the packager writes is a starting point, not a verified
  PortMaster submission.

## Third-party code

`native/third_party/miniaudio.h` (audio device access) is by David Reid,
public domain or MIT No Attribution, and `stb_vorbis.c` (Ogg Vorbis) by Sean
Barrett, public domain or MIT. `mpc_vst2_abi.h` is from Akai's MPC Plugin SDK
(MIT). `themes/fonts/` holds DejaVu Sans Mono Bold, Rajdhani, Share Tech Mono
and VT323, each with its licence. The `voice` module and speech
(`native/rust/pk_chimera`) are built on CHIMERA by Jameson Hodge
(github.com/jamesondh/chimera-vocal-synth, MIT,
`native/rust/pk_chimera/CHIMERA-LICENSE.txt`), fetched by cargo at a pinned
commit; `pocketry/audio/data/cmudict.txt.gz` is the CMU Pronouncing Dictionary
with its licence beside it. The reeds of the `shawm` and `pipes` instruments
follow the Synthesis ToolKit (STK) by Perry R. Cook and Gary P. Scavone
(`prismo-instruments/src/STK-LICENSE.txt`). Everything else is original.

A packaged app has a `licences/` folder with the licence of each of these
that's in it, and a `NOTICE.txt` that says which is whose and whether the GPL
covers the whole. An app's own files are its own to account for.

**More than one core.** `audio.engine.set_threads(2)` renders the mixer's
channels side by side, on up to three threads beside the audio thread. The
sound is the same to the bit; an app with several dear channels gets it
sooner (Prismo's fullest bar takes about 60% of the time on two cores).
Give Prism slots no workers of their own then (`"prism": {"threads": 0}` in
the profile). When it doesn't pay, because other programs have the cores, the
engine goes back to one for a while by itself. While a sound is streamed
from disk everything stays on the one thread. `tools/race_channels.c` runs it
under ThreadSanitizer.

## License

MIT. See `LICENSE`.

One exception: [`prismo-engine/`](prismo-engine), the Prism instrument's
engine, is [Prismo Engine](https://github.com/gleichsnerd/prismo), licensed
GPL-3.0-or-later. Builds that include `libpk_prism`, `libpk_prismo_fx`, `libpk_prismo_instruments`, `libpk_kit` or `libpk_sampled` are therefore covered by
the GPL as a whole; `tools/build_native.py --without-prismo` leaves all five out, for a build under MIT alone. The engine's
source of truth is the Prismo repo (as it is for [`prismo-kit/`](prismo-kit) and [`prismo-sampler/`](prismo-sampler), the drums, and [`prismo-instruments/`](prismo-instruments), under the same licence): `tools/sync_prismo_engine.sh` brings
changes across.
