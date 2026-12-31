# Sampling

Recording, loading, chopping and stretching sounds, and playing other programs' instruments.

## The sampler

```python
audio.load_plugin("pk_sampler")
audio.add("sampler", "pads")
audio.load_sample("pads", "found.wav")
audio.chop("pads", 16, "transients")          # a pad per hit (or 16, 8, 4 equal parts)
audio.load_kit("pads", ["kick.wav", "snare.wav", "hat.wav"])   # or a kit of files
```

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

## Input and tuner

**Input.** `Audio(app, inputs=1)` (or 2) opens the interface's input in the
same callback as the output, so there is no drift between them; a device
with no input falls back to playback only. From the menu, "Sample input"
records it and "Stop sampling" loads the take into the current sampler.
`audio.add_input("mic", channel=2)` puts the input on a mixer channel, with
GAIN (dB) and SOURCE (MONO, LEFT, RIGHT, STEREO), to monitor it, effect it
and route it like anything else.

**Input.** `amp` shapes what comes in, and `audio.start_tuner()` listens
to the input and returns a Tuner: read `tuner.pitch` (a name and cents)
as often as the screen wants. It shares the input with a recording.

## Files, packs and streams

**Samples.** WAV, FLAC and MP3, stereo mixed down in C; up to five minutes held in memory, longer ones streamed (see Streams).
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

```python
for info in audio.library.query("kick", favorites=True):
    print(info.name, info.seconds, info.peak_db)
audio.library.audition(info)
engine.audition(data, frames, rate)   # any buffer, without the library
```

## Many recordings across the keys

The multisampler: `audio.load_multisample("piano", folder_or_files)`
maps recordings across the keys of a `multi` slot. Each root note comes
from the file name ("Piano C#3", "pad_60") or its pitch; keys are shared
half way between roots; files with the same root become velocity layers
(by pp ... ff, soft/hard or v1, v2 in the name, otherwise name order).
Kept with the project. `MultiSampleView(slot)` shows the zones and lights
the one playing.

**The autosampler**: `audio.autosample("lead", "frozen")` plays a slot
across the keys (every 6th from C2, `notes=` and `velocities=` to choose),
cuts each note into a file in `samples/autosampled/<name>/` and maps them
into a `multi` slot: a patch frozen into recordings, for almost no CPU.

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
