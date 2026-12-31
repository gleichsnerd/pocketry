# Sequencing

Steps, patterns, songs and the tracker, and players that make music from held keys.

```python
from pocketry.audio import Music
music = Music(app, bpm=104)
bass = music.add_track("bass", slot="fm")            # notes go to the fm slot only
bass.set(0, 36)                                      # step 1: C2
bass.set(6, 43, gate=0.9, locks={"fm.amount": 0.8})  # step 7, held longer, brighter
bass.set(8, [36, 43], chance=0.5)                    # a chord, half the time
music.play()
```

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

## Step components, scenes and the transposer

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

```python
bass.set_component(4, "repeat", 3)
bass.set_component(12, "fill", 4)
```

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

## Pattern makers, presets on a step and gear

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

## Playing by hand

**Scale-locked keys.** `audio.set_scale_lock(9, "MINOR PENT", "FOLD")`
holds keys played by hand to a scale: SNAP plays the nearest scale note,
FOLD makes every key a scale step from middle C. `ScaleLockView()`.

### Splits, layers and chord keys

`audio.set_key_zones([("bass", 0, 59, -12), ("pad", 60, 127)])` splits the
keys played by hand (pads, keyboard, MIDI) across slots, each zone moved by
its own transpose; overlapping zones layer. `audio.set_chord_keys("TRIAD")`
makes one key a chord: POWER, OCTAVE, SUS, STACK, or TRIAD and SEVENTH
built from the scale lock's key and scale (so every chord fits). A key lets
go of exactly what it sounded; the pedal holds it all. Kept with the
project. `KeysView()` sets them up.

**FILL.** While held (`music.set_fill(True)`, `FillPad()`, on Pocketbox's PUNCH
page), steps with the fill component play every time round, and steps marked
`nofill` rest — the drummer's fill, by hand.

## Players

Players are the guide's sequencers other than the step sequencer:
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

## Slices and MIDI files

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

## Views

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
