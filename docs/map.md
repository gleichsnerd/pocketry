# What's in it

Every part of Pocketry, by layer, and the file it lives in. Paths under a layer's name are inside `pocketry/`.

Each layer may use those before it, never the reverse. Inside audio, `host/` (engine, device, mixer, parameters, MIDI,
samples) never imports `sequencing/` (transport, sequencer), so the host can serve an app with a sequencer of its own.
Tests enforce both.

## pocketry.core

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

## pocketry.audio

| Area | Module | What it does |
|---|---|---|
| Service | `audio/host/service.py` | `Audio(app)`: owns everything below and plugs it into the app |
| Audio engine | `native/src/host/engine.c` | Hosts modules on mixer channels, lock-free parameter queue, smoothing, output limiter, meters; denormals flushed to zero while it renders (x86, ARM) |
| Mixer | `native/src/host/engine.c`, `audio/host/mixer.py` | 8 channels and 2 send buses with strips (level, pan, mute, solo, sends, output), a master chain, and separate outputs for an external mixer |
| Control surfaces | `audio/host/surface.py` | MIDI controllers drive the strips, with feedback to motor faders and lights: a generic 8-fader layout and Mackie Control |
| Module ABI | `native/include/pocketry.h`, `pk_voice.h` | One C struct per module; any library exporting `pk_module_entry` plugs in. Notes arrive as timed events; `pk_voice.h` helps with voices and envelopes |
| Instruments | `native/src/instruments/` | One library each, so an app ships only what it plays: `grain` (`pk_grain`, granular; notes transpose it), `osc` (`pk_osc`, 8-voice synth with an optional drone), `sampler` (`pk_sampler`, 8 voices: a sample across the keys with loops, or a kit of 16 pads), `multi` (`pk_multi`, the multisampler: many recordings across the keys and velocities), `wavetable` (`pk_wavetable`: wavetable WAVs, band-limited per octave, unison), `prism` (`pk_prism`: [Prismo Engine](../prismo-engine), its own package, played through its public API by `native/src/prismo/prism.c`: three wavetable/sample/granular/spectral oscillators, sub, noise, two filters, envelopes, LFOs, macros, a 64-route mod matrix and a twelve-slot effects rack; also usable on its own from C or Python), `kit` (`pk_kit`: [Prismo Kit](../prismo-kit)'s sixteen synthesized drum pads on notes 36 to 51, each with its tune, decay, tone, snap, filter, drive, level and pan, `p1_tune` to `p16_choke`), `sampled` (`pk_sampled`: [Prismo Sampler](../prismo-sampler), recordings mono or stereo by key and strength, given with `pocketry.prismo.recorded.load_zones`; `load_layers` gives `kit` recordings of its own), [Prismo Instruments](../prismo-instruments)' twenty-two, all in `pk_prismo_instruments` (`string`, a plucked string; `fm`, four operators; `drone`; harp, hurdy-gurdy, horns, organs, drums and animals), and the rest of [More engines](instruments.md#more-engines) |
| Effects | `native/src/effects/` | `pk_fx`: `filter`, `delay`, `reverb`, `comp` (compressor), `drive` (SOFT, HARD, FOLD), `chorus`, `transient` (drum envelope: attack, gain, release, timing), `amp` (for an input), `master_out` (drive with release), `click` (the metronome), `limiter` (lookahead, for the master chain). `pk_fxbox`: nine character effects, listed under [More engines](instruments.md#more-engines). `pk_tape`: the four-track tape. `pk_fxtime`: looper, harmonizer, shimmer, grain delay, and the punch-in effects |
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

## pocketry.prismo

Prismo's engines and effects, played from Pocketry. An app that wants them makes a `Prismo(audio)` after its
`Audio(app)`; nothing in `pocketry.audio` needs it, and a package that uses it is under the GPL (see
[Licences](licences.md)).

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

## pocketry.audio, sequencing

| Area | Module | What it does |
|---|---|---|
| Transport | `audio/sequencing/clock.py` | Tempo, play/stop, and the mapping between beats and the engine's frames |
| Sequencer | `audio/sequencing/sequencer.py` | Tracks of up to 64 steps, each with notes (chords too), velocity, gate, chance and parameter locks; swing; scheduled to the exact frame |
| Service | `audio/sequencing/service.py` | `Music(app)`, attached only by apps that want it: a scheduling thread, project files, menu, header, recording notes and knob moves, MIDI clock in and out |
| Components | `audio/ui/sequencing.py` | StepCell, StepGrid, TransportBar, and the header's tempo readout |
| Players | `audio/sequencing/players.py` | Arpeggio, Endless, Finger, Hold, Sketch, Tombola: held keys into music; tap tempo and metronome in the service |
| Rendering | `audio/sequencing/render.py`, `audio/sequencing/service.py` | A sequence to a WAV file, faster than real time; `music.bounce()` for the song and its stems |

## Tools

| Area | Module | What it does |
|---|---|---|
| Benchmark | `pocketry/bench.py` | Measures startup, engine speed, the audio device and UI frame times on whatever it runs on |
| Build | `tools/build_native.py` | Compiles the audio layer's libraries, with cross-compiling for the handheld and Windows |
| Releases | `tools/release.py` | Checks that the version, `CHANGELOG.md` and a tag agree; see [Versions](making-apps.md#versions) |
| Packager | `tools/package_port.py`, `tools/licences.py` | Bundles an app with only the layers it imports, and what it names in a `uses.txt`: single files, or whole apps to carry as `demos/` |

No NumPy anywhere: an audio app packages to about half a megabyte, a
core-only app to under 100 KB.
