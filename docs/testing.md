# What has and hasn't been tested

About a thousand automated tests, which CI runs on Linux, macOS and Windows for every push. None of those machines has a
sound card or a handheld's buttons, so sound is measured in what the engine renders. To run them:

```sh
python3 -m unittest discover -s tests
```

## What the tests cover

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
  nothing in undo. Presets: every factory one loading exactly, saving,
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
- Cross-compiling the libraries for aarch64 Linux (needs glibc 2.27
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

## Not yet tested

- The example apps on a handheld. Prismo's handheld app, which is built on Pocketry, is played on a TrimUI Brick Pro,
  and that is where Pocketry's sound, screen and buttons have been used on a device. No other handheld has been tried.
- Real sound on macOS and Windows. CI builds and tests on both, with miniaudio's null device.
- Real MIDI devices, wired or Bluetooth. The BlueZ code in `blemidi.py` has
  never been run.
- Control surfaces: both layouts are written from published conventions
  and tested with simulated messages, not with a controller. Check the CC
  numbers against your own device; a layout is a dict.
- A real multichannel interface. Separate outputs are tested in the
  engine's render; opening more than two outputs has only run on
  miniaudio's null device.

## Known limits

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
- Drive and the fxbox effects are not oversampled: driven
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
