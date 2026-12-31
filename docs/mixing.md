# Mixing and bouncing

The mixer, effects held by hand, the tape, and getting a song out as files.

## The mixer

```python
mixer = audio.mixer
audio.add("fm", "fm", channel=0)          # modules go on a channel (0-7) ...
audio.add("delay", "delay", channel="a")  # ... a send bus ("a", "b") ...
audio.add("filter", "tone", channel="master")   # ... or the master chain
mixer.channel(0, "bass")                  # channel 0's strip, keyed "bass"
mixer.bus("a", "echo")                    # bus a's return strip
audio.params.set("bass.send_a", 0.3)
```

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

## Sidechain ducking

Every mixer strip can duck: `mixer.channel(1).duck(0, db=9, release=150)`
pulls channel 2 down by up to 9 dB whenever channel 1 sounds (fully down
from a key at -18 dBFS) and lets it back over 150 ms: the kick making room
for the bass, the pumping pad. The key is the channel after its modules and
before its own strip, so a muted kick can still duck. Strip controls DUCK
FROM, DUCK and DUCK RELEASE (Pocketbox's DUCK page).

## Effects

**Effect MIX.** Delay and reverb share one law (`pk_dry_gain` in
`pocketry.h`, for your own effects too): the effect rises with MIX while
the dry signal stays whole up to halfway, then fades out. A little MIX on
a channel adds a touch; MIX at 1 on a send bus is fully wet.

**Chorus.** `chorus` in `pk_fx`: RATE, DEPTH, VOICES (1-3 a side), MIX.

**Punch-in effects** are held for a moment: `audio.add_punch_in()` puts the
`punchin` module last on the master chain, and `audio.punch("REPEAT")` ...
`audio.punch("OFF")` (or `PunchPads()`, held with A) plays REPEAT (the last
DIVISION looped), ROLL (the loop halving every beat), STOP (the tape
slowing to a halt over a beat), LOW and HIGH (filters sweeping over a bar),
REVERSE, GATE, SLOW (an octave down) or THROW (the input cut, its echo left
ringing), with AMOUNT against the dry sound. None of it goes into undo.

## The tape

`tape = audio.add_tape(channel=0, minutes=6)` puts a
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

## Bouncing

`music.bounce()` plays the sequence from the top into a WAV in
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
