# Instruments

The engines that play notes, the effects that came with them, and the sounds that ship.
[Prismo's own docs](../prismo-engine/README.md) say more about the synth.

## Presets

Presets keep one engine's sound: `audio.presets.save("lead", "Glass
bell")` writes user/presets/<module>/Glass bell.json, `audio.presets.load(slot,
name)` puts it into any slot of that module as one undo step, `list(module)`
gives the factory ones (77, for twenty-one engines) then yours. `PresetBrowser(slot)`:
A load, SELECT save, X delete one of yours. Wavedraw presets keep the drawings.

### Dice and morph

`audio.presets.dice("lead", 0.3)` makes a new sound near the one a slot has:
every control moved by up to 30% of its range (log controls in their own
steps), stepped ones sometimes switched; level, play mode and glide stay.
`audio.presets.morph("lead", "Glass bell", "Marimba", 0.4)` sets a sound part
way between two presets (or snapshots: `presets.snapshot(slot, "A")`).
`SoundLab(slot)`: DICE, KEEP A, KEEP B and a MORPH knob between them.

## Prism

Prism (`pk_prism`) is the deep one: a synth the size of the big
software ones, made to take their presets and to be played as it is, on a
desktop in full and on a handheld within its device profile's limits.

**Oscillators.** Three, A, B and C, each a WAVETABLE (its own table: OCTAVE,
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
a BALANCE between F1 and F2 when they run side by side.

**Sub and noise.** A SUB (sine, triangle,
saw, square) and NOISE (white with a COLOR, or a sample of its own,
following the key or not), each routed and balanced too.

**Filters.** Two, each of sixteen kinds
(LOW 6/12/18/24, HIGH 12/24, BAND 12/24, NOTCH, PEAK, ALLPASS, FORMANT
with a vowel, LADDER, COMB+ and COMB-, DIFFUSE) with CUTOFF, RESO, DRIVE,
KEY, MIX, VAR and a left/right SPREAD, in SERIAL or PARALLEL.

**Movement.** ENV 2-4 with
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
SMOOTH and PHASE).

**Effects.** After the voices, a rack of twelve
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
going in, so the tail holds its first level before it falls). That makes 840 controls in all.

**Speed.** A wavetable loaded with
`audio.load_wavetable` is made ready on a thread of its own while the
old one plays on, then swapped in. `make race` in the Prismo repo's `engine/` runs it
under ThreadSanitizer (workers, views reading while it plays, tables
swapped between blocks): clean. It's built to fit a handheld: tables are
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
the profile.

**Loading its extras.** They go in with
`audio.load_wavetable(slot, table, osc="c")` and, with `prismo = Prismo(audio)`,
`prismo.load_sample(slot, "b", file_or_folder)`, `prismo.load_noise(slot, path)`,
`prismo.set_lfo_shape(slot, lfo, points)` and `prismo.load_impulse(slot, path,
fx=2)` (pocketry/prismo/service.py); projects keep them, and so do presets
saved from the slot (`"wavetables"`, `"samples"`, `"noise"`, `"lfo_shapes"`,
`"irs"`, by path, beside the preset or not). The device profile's
`{"prism": {"max_unison": 6, "max_ir_seconds": 1.5}}` holds a handheld to
what it can play (left alone an impulse runs to 12 seconds: past its first
sixth of a second it is convolved in long blocks, a share at a time, which
costs a sixth of what four seconds used to). Sixteen factory presets: Wide saws, Glass pad,
Reese, Pluck, Wobble, Comb bell, and ten that start where Pocketry's own synths did (listed under
[More engines](#more-engines)).

## Drone

Drone (in `pk_prismo_instruments`) makes drones. Each key held sounds up to four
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
SAMPLE 1-4) and AMP. `PrismPages(slot)` draws the oscillators' tables
with the frame each reads, over pages for OSC A, B and C, SUB+NOISE, the
filters, envelopes and LFOs, the macros, the routes as rows of source,
destination, amount and AUX (hold A and up or down on a cell; X clears a
row), the effects, the sends and AMP.
`drone_pages(slot)` and `prism_pages(slot)` give the page lists alone.

## Wavetables

The `wavetable` engine plays up to 256 frames, POSITION
blending between them, each frame kept per octave with only the harmonics
that octave can carry. WARP, UNISON (1-7, spread by DETUNE across the
stereo field), FILTER. `audio.load_wavetable(slot, "Formant")` loads a
factory table (Formant, Harmonics, Bell) or any wavetable WAV (frame size
from its "clm " chunk, else 2048). `WavetableView(slot)`.

## String and FM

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

## More engines

Every engine, drum engine, effect, LFO kind and sequencer named in the
OP-1 field guide now has a counterpart here, with the guide's control
names and original insides (the guide describes controls, not workings).
Each engine is its own library except the effects pack and those that are
Prismo Instruments. [The tape](mixing.md#the-tape), the
[players](sequencing.md#players) (its sequencers) and the [tuner](sampling.md#input-and-tuner)
have their own places.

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
| `tape` | `pk_tape` | four tracks: see [The tape](mixing.md#the-tape) |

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
every strip's EQ (see [Mixing](mixing.md)).

## A voice

`pk_chimera` wraps CHIMERA, Jameson Hodge's
physically modelled voice: air pushed through a simulated throat, mouth and
nose, no samples. The `voice` module sings the key held last (letting go
returns to the one still held): VOWEL A and VOWEL B (EE, IH, EH, AE, AH, AW,
OH, UU, OO, UH) with MORPH between them, NASAL, BODY (male, female, child),
and the source: BREATH, PRESSED, BREATHY, BRIGHT, ROUGH, VIBRATO, VIB RATE,
GLIDE. MORPH and NASAL are ordinary controls, so an LFO can make it talk.

Speech and song render into samples, off the audio thread:

```python
audio.speak("lead", "Hello from the pocket.", body="female")       # into a sampler slot
audio.sing("lead", "hap-py birth-day", [(60, .75), (60, .25), (62, 1), (60, 1)], bpm=100)
tape.put(audio.speak(None, "Take two.", background=False), track=1)  # or onto the tape
```

`audio.tell("voice", "Hello.")` makes a live `voice` module talk instead,
with its own mouth: `VoiceHead("voice")` draws it as a head in profile, cut
open, with the simulation's real tongue, lips, teeth, jaw and soft palate
moving as it speaks or sings, a brow that rises with the pitch, the note,
and what it is saying in a balloon. (`speech.shapes(id)` gives the outlines
in cm, `speech.info(id)` the pitch and level, for drawing your own.)

Each is saved in the recordings folder; MENU has "Speak into (slot)" for
every sample slot. Words come from the CMU dictionary, with letter-to-sound
rules for the rest. It is a Rust library: `tools/build_native.py` builds it
when cargo is installed (cross builds need `rustup target add` and
`cargo install cargo-zigbuild`), and apps without it simply lack it.

## Faces

`MooView("moo")` draws the moo engine as its herd: as many cows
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

## Period engines

Instruments from before the microphone: a medieval band, a 1916
regiment, an elven court and a dwarven forge, all of them original designs
and all part of [Prismo Instruments](../prismo-instruments), whose README and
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

## Where the designs come from

`string` and `fm` are original designs. Their controls were chosen after the engines in
Teenage Engineering's OP-1 field guide, which documents only control names;
nothing about how those engines work was available or used.

## Tunings

`audio.set_tuning("lead", "JUST", root=57)` retunes a slot's
keys: built-in JUST, PYTHAGOREAN, MEANTONE, WELL (Werckmeister III),
QUARTER (24 steps), 19-EDO, SLENDRO and TRITAVE (Bohlen-Pierce), or any
Scala `.scl` (with a `.kbm` beside it, its mapping). Without a `.kbm`, `root`
plays degree 0 and A4 stays 440 Hz. The pk_poly engines, FM, OSC and STRING
follow it (samplers and the granular engines play pads or a pitch control,
not keys). Undoable, kept with the project; scale lock picks the key, the
tuning its pitch. `TuningView(slot)` shows each key's distance from equal
temperament in cents.
