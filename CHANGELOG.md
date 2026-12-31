# Changelog

What changed in Pocketry, for the apps built on it. The version is `__version__` in `pocketry/__init__.py`, and a
release is the tag of the same name (`v0.26.0`). Until 1.0:

- **0.26.0 to 0.26.1** only fixes things. An app moves up as it is.
- **0.26 to 0.27** adds things, and may change or remove some. What an app has to do about it is under "Moving up".

## 0.32.3 (2026-12-31)

An app on 0.32 moves up as it is.

### Added

- A packaged app has a `licences/` folder: the licence of each library that's in it, by Pocketry, Prismo or anyone else,
  and a `NOTICE.txt` that says which is whose and whether the GPL covers the whole. `tools/licences.py` knows which.
- `ruff.toml`: one set of rules for `ruff check`, in place of a note on every line.

## 0.32.2 (2026-12-31)

An app on 0.32 moves up as it is.

### Added

- `App.spent`: the seconds that have gone into working out what's new on the screen, drawing it, and putting it on the
  display, so an app can say why its picture is slow.

### Changed

- A song's parts are measured when something in them changes, and not every time the sequencer or a picture asks where it
  has got to. With eight parts and two dozen tracks that was a third of what an app did between frames.

## 0.32.1 (2026-12-30)

An app on 0.32 moves up as it is.

### Fixed

- With a long sound streamed from disk, the mixer's channels were made on one core from then on, whatever `set_threads`
  had said, and even once the sound was gone. They're shared as they are without one. The sound is the same to the bit.
- `stream_stats` could read what the loader was changing.

## 0.32.0 (2026-12-30)

One wavetable can turn into another, and things can move as fast as sound.

An app on 0.31 moves up as it is.

### Added

- `Prismo.send_morph` and `clear_morph`: a second table for one of the synth's oscillators, that its MORPH goes to. It's
  made ready beside the music, as `send_wavetable` does.
- With the engine, synced from Prismo: `a_morph` to `c_morph`; the oscillators, sub, noise and filters as sources in the
  matrix; and LFOs with FAST, up to 1000 Hz.

## 0.31.0 (2026-12-30)

SoundFonts and `.sfz` files play with all that moves in them.

An app on 0.30 moves up as it is, unless it used what `prismo/instruments.py` kept to itself (names with a `_`). One
that reads SoundFonts or `.sfz` files needs `libpk_sampled`, even to list what's in one.

### Added

- `sampled` plays a SoundFont's or an `.sfz`'s own vibrato, tremolo and moving filters, crossfades, release sounds, and
  what the wheel, pedals, pressure, velocity and the key do to them.
- An `.sfz` with several ways of playing lists each of them (`contents`), to be read by its id.
- `instruments.files_of(path)`: every file an instrument needs, to copy it whole.
- `PK_EV_CONTROL` and `Engine.control(number, value)`: a MIDI controller, for modules with uses of their own for it. Those
  that come in from a keyboard are sent to the armed slot.
- `Zone.fade_lo`, `fade_hi`, `fade_soft` and `fade_hard`: crossfades between zones.

### Changed

- SoundFonts and `.sfz` files are read by Prismo Sampler (`prismo-sampler/fonts`, synced from Prismo), as in Prismo's
  DAW. The reader in Python is gone. Levels, envelopes and filters are closer to what the files say, so some sounds
  are louder or softer than they were.

## 0.30.1 (2026-12-29)

Only fixes. An app on 0.30 moves up as it is.

### Fixed

Sound (Prismo's engines, synced):

- The hall at a SIZE under 20 could read leftover memory as sound, at random: a click, or the output stuck at full
  level. 0.27.0 to 0.30.0 have this.
- Drones with SHIMMER up grew without end in a big room. A struck bar bent down got louder. A held sampler note could
  read past its sound when its loop was changed. Numbers that aren't (NaN, infinities) are turned away.

Sound (Pocketry's own):

- Moving a sampler's END or loop under a held, looping note could make a single very loud click.
- The granulator, pitched far up on a very short sample, read past the end of it: noise, or worse. The delay and the
  grid effect could, very rarely, read one sample past the end of their memory.
- A module that gives out a broken block (NaN or infinite, as from a damaged recording) loses that moment only. It used to
  silence the channel's EQ, or a reverb it was sent to, until the app was restarted. A control told NaN keeps its value.
- Pitch detection read one sample past its window, and could miss on the lowest notes. Resampling for longer than the
  sound lasts gives silence, not what's in memory after it.

Playing and recording:

- A key is let go where it was played: arming another track, or choosing a player, with the key down left it sounding. The
  same goes for a note the sustain pedal keeps, when its key is played again somewhere else.
- Keys held on a MIDI keyboard or a gamepad that's unplugged are let go. A mistake in an app's MIDI handler no longer
  ends MIDI until the app is restarted.
- A chord recorded late in its step kept only its first note. "Every other time round" counted wrongly played backwards.
  Changing a track's or player's rate while playing carries on from the same beat. Tapping a tempo moves the MIDI clock
  sent out, too.
- A bounce that failed in an unexpected way left playback off for good.
- Players: Tombola's balls are heard straight away when the transport starts, not after as long as they'd been going. A
  Sketch made longer or shorter while it plays carries on in time, where it went quiet or played old notes in a burst.
  The arpeggio's KEY trigger starts its pattern at the top with the transport stopped, too. HOLD turned off lets go.
- A Prism multisample of more than about 16.7 million samples in all (six minutes) could be refused. A sound that can't
  be loaded leaves the streamed one that's playing as it was, and one bad part of a slot leaves the rest to load.

Projects and files:

- A damaged project leaves the open one as it was. A project without a player ends the last one's. A bundle can't write
  outside the app's folders.
- Files deleted within a second of each other under one name are both kept in the trash.
- Damaged MIDI files, presets and pack sounds say so instead of closing the app, and so does an undo that can't be done.
- A long sound whose cache was cut short by a power loss loads again.

Screens:

- `StepGrid`, `StepLocks`, `StepPreset` and `StepComponents` showed old steps after an undo, a shift or another project.
- `KitPads` lets go of a pad when the focus moved while A was held, and follows FIRST PAD.

### Changed

- `FileError` is a `ValueError`.

## 0.30.0 (2026-12-28)

Room for an app that keeps a choice of instruments ready on every track.

An app on 0.29 moves up as it is.

### Added

- An engine holds 256 slots, up from 64. Bypassed ones cost next to nothing.
- `Engine.reset_slot(index)`: one slot silent while the rest play on. A slot bypassed as it played carried on from
  there when it came back.

### Fixed

- An app that set more than 1,024 controls within one block, as opening a song can, lost the rest: they read as set
  and weren't heard. There's room for 8,192.

### Changed

- Adding many modules is quicker while there are no LFOs.

## 0.29.0 (2026-12-28)

Nine of Pocketry's synths are gone. Prism plays their sounds.

### Moving up from 0.28

An app that plays `pulse`, `dsynth`, `voltage`, `drwave`, `cluster`, `dimension`, `phase`, `dna` or `dbox` plays a
`prism` in its place, with a `Prismo(audio)` made first, and loads the preset that starts from the same sound:

| Was | Prism preset |
|---|---|
| `pulse` | Slow pulse |
| `dsynth` | Two decays |
| `voltage` | Drifting saws |
| `drwave` | Squeezed saw |
| `cluster` | Saw cluster |
| `dimension` | Wide trio |
| `phase` | Bent sine |
| `dna` | Strand seven |
| `dbox` | Drum box |

- Prism's controls have other names, so what a project or a preset of yours kept for the old module isn't carried over.
- Prism is GPL-3.0-or-later, and so is a package with it in.

An app that plays none of them moves up as it is. `osc`, `grain`, `sampler`, `multi`, `wavetable` and `wavedraw` stay.

### Removed

- `pk_pulse`, `pk_dsynth`, `pk_voltage`, `pk_drwave`, `pk_cluster`, `pk_dimension`, `pk_phase`, `pk_dna` and `pk_dbox`.
  In a checkout of yours, delete the old libraries from `pocketry/audio/_native`.

## 0.28.0 (2026-12-28)

Twenty-two of Pocketry's instruments are Prismo's now. They live in Prismo as [Prismo
Instruments](prismo-instruments), sound exactly as they did, and are played through `pocketry.prismo`.

### Moving up from 0.27

For an app that plays `bowed`, `brass`, `carnyx`, `chip`, `digital`, `drone`, `field`, `fm`, `forge`, `frogs`, `goose`,
`gurdy`, `harp`, `moo`, `organ`, `pipes`, `positive`, `shawm`, `string`, `struck`, `tube` or `vocoder`:

- One library has them all: `load_plugin("pk_fm")` and the others become `load_plugin("pk_prismo_instruments")`. The
  modules' own names and controls are the same, so projects and presets open as they were.
- Their factory presets come with a `Prismo(audio)`, and so do the drone's samples: `audio.load_drone_sample` is
  `prismo.drone.load_sample`, and `use_in_drone(audio, item)` is `prismo.drone.play(item.path)`.
- `MooView`, `GooseView`, `FrogsView`, `ChipFace`, `OrganView`, `StruckView`, `DroneFace`, `DronePages` and
  `drone_pages` come from `pocketry.prismo`.
- They are GPL-3.0-or-later, and so is a package with `libpk_prismo_instruments` in it. A build
  `--without-prismo` doesn't have them.

Build the native libraries again.

### Added

- Ten Prism presets that start where Pocketry's own synths do (Twin sines for `osc`, Slow pulse for `pulse` and so on:
  the table is in docs/instruments.md), and two factory wavetables, Squeeze and Strands. The synths are still here.
- `audio.need(module)` loads the library a module is in, if it isn't loaded.
- `Binding.libraries`, the modules a layer can supply and where they are, and `Binding.uses_for`, what it can do with a
  sound file, for the pack browser's menu.

### Changed

- Loading a Prism preset puts every control it doesn't name at its default, and the built-in wavetable back on an
  oscillator it names none for. What the last preset left there used to stay.
- `Binding.whole_presets` asks for that, and `audio.clear_wavetable(slot, osc)` does the second part.

### Removed

- `pk_wave.h`, the waveguide pieces only those instruments used (`prismo-instruments/src/wave.h`), and
  `tools/make_factory_presets.py`: the presets are kept in Prismo, as files.

## 0.27.0 (2026-12-28)

Prismo has a layer of its own. `pocketry.audio` is the sound card, the mixer, modules, MIDI, samples and sequencing,
and `pocketry.prismo` is everything that plays Prismo's engines and effects.

### Moving up from 0.26

An app that doesn't use Prism, `kit` or `sampled` moves up as it is. One that does:

- makes a `Prismo(audio)` right after its `Audio(app)`: `from pocketry.prismo import Prismo`. Without it a Prism
  still plays, but its samples, noise, drawn LFOs and impulse responses aren't loaded or saved.
- calls that for what was on `Audio`: `load_prism_sample` is `prismo.load_sample`, `load_prism_noise` is
  `prismo.load_noise`, `set_prism_lfo_shape` is `prismo.set_lfo_shape`, and `load_prism_ir(slot, fx, path)` is
  `prismo.load_impulse(slot, path, fx)`. `load_wavetable` stays on `Audio`.
- imports `PrismFace`, `PrismPages` and `prism_pages` from `pocketry.prismo`, and `recorded` and `instruments` from
  there too, not from `pocketry.audio.host`.

Projects and presets made with 0.26 open as they were. Build the native libraries again.

### Added

- **Prismo's effects** (`pk_prismo_fx`): the fifteen of its rack and its limiter, as modules.
- `Binding` (`pocketry/audio/host/binding.py`), for a layer that gives its modules data of their own and keeps it
  with projects and presets.
- `tools/build_native.py --without-prismo`, for a build under MIT alone.

### Moved to Prismo

- The preset converters for Serum 2, theRiser and AIR Iona, `serum_compare`, Prism's benchmark and its thread check:
  `engine/tools/` there.
- `examples/prismo`, the Prismo app for handhelds: `pocket/` there.

## 0.26.0 (2026-12-27)

The first tagged release: everything since 0.25.0.

### Moving up from 0.25

- Nothing in `pocketry`'s Python was removed or renamed.
- Build the native libraries again (`python3 tools/build_native.py`), your own modules too: controls per module went
  from 192 to 1024, and there are new events and modulation sources in `pocketry.h`.
- Python looks for `libpk_*` next to itself, so take Pocketry's Python and its libraries from the same version.
- A package with `libpk_prism`, `libpk_kit` or `libpk_sampled` in it is under GPL-3.0-or-later as a whole. Without
  them it stays MIT.

### Added

- **Instruments:** `prism` (Prismo Engine), `kit` (Prismo Kit's drums), `sampled` (Prismo Sampler), `drone`, and
  period instruments: harp, carnyx, forge and positive organ. Ensemble, hall and stage effects.
- **Other programs' sounds:** SoundFonts (`.sf2`, `.sf3`), `.sfz` and MPC programs (`.xpm`); `.ogg` files; sample packs
  read by their names; Serum 2, Iona and theRiser presets converted for Prism.
- **Akai MPC plugins** made with Akai's SDK, on 64-bit ARM Linux. Elsewhere the slots are there and stay empty.
- **Sequencing:** the tracker, up to 26 patterns a track, chains, directions, grooves, humanize, the arranger, the
  session grid, fills, count-in, MIDI files in and out, and songs to and from the browser tracker.
- **Playing:** tunings, per-note expression (MPE), splits, layers and chord keys, macros, dice and morph.
- **Mixing:** sidechain ducking, 64 slots, and channels rendered on several cores (`engine.set_threads`).
- **Long samples** streamed from disk, and `autosample` to turn a sound into a multisample.
- **Projects:** autosave with recovery, unsaved projects reopened, and bundles with every file a project uses.
- **Handhelds:** the TrimUI Brick Pro known by name, analog sticks, Pocketry Check, device profiles, `Watch`
  (`user/perf.csv`), and `FULL_SPEED` to hold the clocks up while an app runs.
- **Themes:** font families, corner brackets, glow and backdrops, with the `dust` theme.
- **Pocketry Playground:** the demos in one app.

### Fixed

- Helper threads could hold up the audio thread for a tenth of a second at a time. They now run just under it.
- A note as long as its pattern, or longer, plays again each time the pattern comes round.
- Decaying sounds no longer slow down as they reach silence (denormals are flushed while rendering).
- What spills out of a box on screen is cut at its edge, in repaints and full redraws alike.
- Apps with Akai plugin slots, such as Prismo, open on macOS and Windows.

### Faster

- Prism takes about half the work it did, and bypassed slots take none.
- The step grid only draws what changed, and autosaves are written in the background.
