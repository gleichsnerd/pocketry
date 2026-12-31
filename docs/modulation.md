# Modulation

What moves a control by itself: envelopes, LFOs, the mod matrix, macros and expression.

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

```python
audio.add_tremolo("lead", rate=5, pitch=0.2, volume=0.3, shape="SINE")  # pitch and volume
audio.add_value_lfo("lead.f1_cutoff", "RAMP", 2.0, 0.4, on_notes=True)
audio.add_random_lfo("lead.a_detune", rate=4, smooth=True)
audio.add_velocity_lfo("lead.f1_cutoff", 0.5, volume=0.4, slot="lead")
audio.add_element_lfo("lead.a_warp", "INPUT")       # or "MIX", "ENVELOPE"
```

The MIDI LFO is MIDI learn (any CC to any control).

**Tempo sync.** An LFO's SYNC picks a note value (1/32 to 4 bars, with
triplets and dotted values); RATE is then ignored and the phase is taken
from the beat itself, so it stays locked through tempo changes and starts
in the same place every time the song does. The delay has the same SYNC
control for its time. The engine learns the tempo from the sequencer's
transport (`engine.set_tempo(bpm, anchor_frame, anchor_beat)` without it);
a change lands on the frame it names.

```python
lfo = audio.add_lfo(target="filter.cutoff", shape="TRI", rate=0.5, depth=0.3)
audio.params.set_lfo_target(lfo, "fm.pitch")      # vibrato instead
```

LFOs are ordinary parameters (`lfo1.rate` ...), so they are saved in
projects, shown with the usual components and MIDI-learnable. A project
stores the target by name, so it survives changes to the module list.

`LfoView("lfo1")` shows one with its shape and a dot riding it; knobs it
moves show a second dot for where the control is right now. Only those
dots repaint.

## The mod matrix

Sixteen routes, each moving any control (or a slot's
pitch) by a source times AMOUNT, on top of its knob and the LFOs.
VELOCITY, KEY, PRESSURE, RANDOM (new on each note) and BEND follow the notes
the target's slot was sent; WHEEL (MIDI CC 1) and CONTROL2-4
(`audio.mod.set_control`), LFO1-4, NOTES, INPUT and MIX are shared.

```python
audio.mod.add("VELOCITY", "lead.cutoff", 0.5)
audio.mod.add("WHEEL", "lead.pitch", 0.08)
```

Undoable, kept with the project; `ModMatrixView()` shows each source moving.
A route moves the whole slot (all its voices), not each voice on its own.

## Macros

`MacroKnobs()`: the mod wheel and CONTROL2-4 as four knobs, each moving
every control routed from it. Y on one, then turn any control anywhere, and
the route is made (`audio.mod.learn(1)`); X clears a macro's routes.

## Per-note expression

MPE: `audio.note_bend(note, semitones)` bends
one held note, `note_pressure` and `note_slide` (MPE's CC74) feed it; SLIDE
is a mod matrix source. With `audio.mpe = True` (a setting, for the
controller) MIDI channels 2-16 each carry one note's bend (48 semitones),
pressure and slide; channel 1 stays the whole instrument's.
