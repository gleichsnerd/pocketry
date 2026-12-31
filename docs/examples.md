# The example apps

Each is a folder in `examples/`, made to be read and copied from.

![FM: four operators wired in a row over four knobs](images/fm.png)

| App | Shows |
|---|---|
| `examples/scrapbook` | A sampling sketchpad: a caught sound cut at its hits onto sixteen pads (KitPads, PadKnobs), and the same sound played across the keys from a looping START. Two `sampler` slots on one sound. `--render demo.wav` too |
| `examples/drift` | A slow texture machine: the `grain` module reading a recording or a library sample while LFOs wander its position and filter. Input sampling, the sample library, a sample view |
| `examples/strings` | The `string` module laid out as engine, envelope, effects and LFO pages, an animated picture of the string drawn with `Draw`, pads. `--render demo.wav` plays a demo without a screen |
| `examples/fm` | The `fm` module in the same four-part layout, with a diagram of the operator wiring. `--render demo.wav` too |
| `examples/pocketbox` | The sequencer with three tracks: an FM bass, a string lead, and ZOO, which plays whichever newer engine its ENGINE knob picks (chip, organ, struck, tube, bowed, wavedraw, goose, frogs, CHIMERA's critter and mouth, Prism and Drone with a page of their main controls, and the period instruments: brass, shawm, carnyx, pipes, positive, gurdy, harp, field, forge) with its face, through a harmonizer, grain delay, shimmer and looper; Z.ENV, Z.FX, LOOP and DRAW pages. Locks, swing, chance; a project keeps the ZOO engine. `--render demo.wav` plays the pattern |
| `examples/playground` | Pocketry Playground: a menu of the demos here, packed as one port. Each runs as a program of its own and comes back to the menu when it quits |
| `examples/vesper` | A darkwave band that plays along: four Prism synths and sampled drums follow a chosen key, chords and patterns, while the buttons play a lead in the same key and the sticks bend it, open the filters and throw echoes. Its own screens and picture. `--render demo.wav` too |
| `examples/checklist` | A core-only app with its own service |
| `examples/check` | Pocketry Check: measures a new handheld, writes a report and the device profile: see [On a handheld](handheld.md) |

## In the browser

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
("Export song for the browser tracker") writes four tracks for LOAD SONG. It builds with clang (the wasm32 target and a WASI libc; with Rust's
`wasm32-wasip1` target CHIMERA is linked in too), and `node web/smoke.mjs`
checks every module sounds. CI builds it with CHIMERA and attaches it to
releases.
