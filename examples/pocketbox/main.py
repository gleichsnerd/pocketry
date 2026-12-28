"""Pocketbox -- engines, a step sequencer, players and a tape.

An FM bass and a plucked-string lead, each with its own track and its own
mixer channel, sending to a delay bus and a reverb bus. The SEQ page edits
the armed track (L2/R2 switches); START plays. With SELECT (record) on,
notes from the KEYS page or a MIDI keyboard go into the armed track, and
moving a knob locks that value into the step being heard. The MIX page has
the four strips; a MIDI control surface can drive them (MENU > MIDI).
PLAY picks a player (arpeggio, tombola ...) that turns the KEYS into
music; SKETCH draws notes for the sketch player. TAPE records the whole
mix onto four tracks: SELECT records, START rolls, the d-pad winds and
picks a track.

A third track, ZOO, plays whichever of the newer engines its page has on
ENGINE (chip, organ, struck, tube, bowed, wavedraw, goose, frogs, and
CHIMERA's critters and mouth drums where that library is built), each with
its face. Its channel runs through a harmonizer, a grain delay, a shimmer
and a looper (Z.FX and LOOP pages); DRAW draws the wavedraw engine's waves.

    python3 examples/pocketbox/main.py                  # play it
    PK_OUTPUTS=8 python3 examples/pocketbox/main.py     # with an 8-output interface
    python3 examples/pocketbox/main.py --render out.wav # hear the pattern without a screen
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

from pocketry.audio import (Audio, ChannelStrip, EnvelopeView, LfoView, NotePads, ParamKnob,  # noqa: E402
                            ParamPages, use_audio)
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import Column, Grid, KnobCard, Row, Text, component, use_watch  # noqa: E402
from pocketry.audio import (RATES, GenerateView, MidiTrackView, Music, PatternRow, SceneRow, SongList, StepGrid, TransportBar,  # noqa: E402
                            TransposeView, use_music)
from pocketry.audio import PlayerKnobs, PlayerView, SketchPad, TapeDeck, TapeKnobs  # noqa: E402
from pocketry.audio import (CritterView, PresetBrowser, PunchPads, ScaleLockView, VoiceHead, WaveDrawEditor, ModMatrixView, MacroKnobs, WavetableView,
                            TuningView, CpuView, TrackerView, SoundLab, KeysView, SongTimeline, FillPad, ChainRow, LockLane, SessionGrid)
from pocketry.prismo import ChipFace, DroneFace, FrogsView, GooseView, OrganView, PrismFace, Prismo, StruckView  # noqa: E402

KNOB_HINTS = "A+d-pad adjust   X reset   SELECT learn"


def envelope_page(slot: str, title: str = "ENV"):
    """The engine's envelope: its curve over its four knobs."""
    ids = [f"{slot}.env_{n}" for n in ("attack", "decay", "sustain", "release")]
    body = Column(EnvelopeView(slot), Grid(*[ParamKnob(p, key=p) for p in ids], cols=4), gap="sm", flex=1)
    return (title, body, KNOB_HINTS)


def lfo_page(key: str, title: str = "LFO"):
    """One LFO: its shape over its six knobs (SYNC locks RATE to the tempo)."""
    ids = [f"{key}.{n}" for n in ("shape", "rate", "sync", "depth", "target", "retrig")]
    body = Column(LfoView(key), Grid(*[ParamKnob(p, key=p) for p in ids], cols=6), gap="sm", flex=1)
    return (title, body, KNOB_HINTS)


@component
def SeqView():
    """The SEQ page: transport bar and the armed track's steps.
    START plays, SELECT records, L2/R2 change track."""
    music = use_music()
    armed = use_watch(lambda: music.armed)

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "START":
            music.toggle()
        elif ev.button == "SELECT":
            music.recording = not music.recording
        elif ev.button in ("L2", "R2"):
            music.next_track(1 if ev.button == "R2" else -1)
        else:
            return False
        return True

    grid = StepGrid(armed, key=armed.name) if armed is not None else Text("no tracks", style="note")
    return Column(TransportBar(), grid, gap="sm", flex=1, on_button=on_button)


def _knob(label, value, text, on_adjust, focus_id):
    return KnobCard(label, value, text, False, focusable=True, focus_id=focus_id, adjust="hold",
                    on_adjust=on_adjust)


@component
def TempoView():
    """Tempo, swing, and the armed track's length, rate and mute."""
    music = use_music()
    seq = music.sequencer
    bpm, swing, armed, length, rate, mute = use_watch(
        lambda: (music.transport.bpm, seq.swing, music.armed,
                 music.armed.length if music.armed else 16, music.armed.rate if music.armed else 0.25,
                 music.armed.mute if music.armed else False))
    rate_names = list(RATES)
    rate_name = next((k for k, v in RATES.items() if v == rate), f"{rate:g}")

    def bpm_adj(steps, fine):
        music.set_bpm(music.transport.bpm + (0.1 if fine else 1.0) * steps)

    def swing_adj(steps, fine):
        seq.swing = min(75.0, max(50.0, seq.swing + (1 if abs(steps) == 1 else 5) * (1 if steps > 0 else -1)))

    def length_adj(steps, fine):
        if armed is not None:
            armed.length = min(64, max(1, armed.length + (1 if abs(steps) == 1 else 4) * (1 if steps > 0 else -1)))

    def rate_adj(steps, fine):
        if armed is not None:
            i = rate_names.index(rate_name) if rate_name in rate_names else 2
            armed.rate = RATES[rate_names[min(len(rate_names) - 1, max(0, i + (1 if steps > 0 else -1)))]]

    def mute_adj(steps, fine):
        if armed is not None:
            armed.mute = steps > 0

    return Grid(_knob("BPM", (bpm - 20) / 280, f"{bpm:g}", bpm_adj, "tempo:bpm"),
                _knob("SWING", (swing - 50) / 25, f"{swing:.0f}%", swing_adj, "tempo:swing"),
                _knob("STEPS", (length - 1) / 63, str(length), length_adj, "tempo:length"),
                _knob("RATE", rate_names.index(rate_name) / 3 if rate_name in rate_names else 0, rate_name,
                      rate_adj, "tempo:rate"),
                _knob("MUTE", 1.0 if mute else 0.0, "ON" if mute else "OFF", mute_adj, "tempo:mute"),
                cols=5)


SEQ_HINTS = "A step  A+pad note/len  X clear  START play  SELECT rec  L2/R2 trk"


def sequencer_page(title: str = "SEQ"):
    return (title, SeqView(), SEQ_HINTS)


def tempo_page(title: str = "TEMPO"):
    return (title, Column(TransportBar(), TempoView(), gap="sm", flex=1), "A+d-pad adjust   Y fine")


# module, slot key, where it goes; then the strips: place, name
CHAIN = (("fm", "fm", 0), ("string", "string", 1), ("delay", "delay", "a"), ("reverb", "reverb", "b"))
STRIPS = ((0, "bass"), (1, "lead"), (2, "zoo"), ("a", "echo"), ("b", "room"))

INSTRUMENTS = "pk_prismo_instruments"

# the ZOO track's engines, all on channel 2 (only the chosen one gets notes): module,
# library, face. The time effects follow them on that channel, in this order.
ZOO = (("chip", INSTRUMENTS, ChipFace), ("organ", INSTRUMENTS, OrganView), ("struck", INSTRUMENTS, StruckView),
       ("wavetable", "pk_wavetable", WavetableView), ("tube", INSTRUMENTS, None), ("bowed", INSTRUMENTS, None), ("wavedraw", "pk_wavedraw", None),
       ("goose", INSTRUMENTS, GooseView), ("frogs", INSTRUMENTS, FrogsView),
       ("critter", "pk_chimera", CritterView), ("mouth", "pk_chimera", VoiceHead),
       ("prism", "pk_prism", PrismFace), ("drone", INSTRUMENTS, DroneFace),
       ("brass", INSTRUMENTS, None), ("shawm", INSTRUMENTS, None), ("carnyx", INSTRUMENTS, None),
       ("pipes", INSTRUMENTS, None), ("positive", INSTRUMENTS, None), ("gurdy", INSTRUMENTS, None),
       ("harp", INSTRUMENTS, None), ("field", INSTRUMENTS, None), ("forge", INSTRUMENTS, None))
# engines with more controls than a page holds show these on ZOO (the app's own pages show all)
ZOO_KNOBS = {"prism": ("macro1", "macro2", "macro3", "macro4", "a_position", "a_warp", "b_position",
                       "f1_cutoff", "f1_reso", "f1_drive", "lfo1_rate", "a_unison", "a_detune", "noise_level"),
             "drone": ("s1_type", "s2_type", "s3_type", "s4_type", "s1_level", "s2_level", "s3_level",
                       "s4_level", "grain_size", "grain_density", "comb_mix", "filter_cutoff", "reverb_mix",
                       "reverb_shimmer")}
ZOO_FX = (("harmonizer", "harm"), ("graindelay", "grains"), ("shimmer", "shimmer"), ("looper", "looper"))
ZOO_SOUND = {"harm.mix": 0.0, "grains.mix": 0.0, "shimmer.mix": 0.0, "looper.mix": 0.9, "chip.level": 0.5,
             "chip.arp": 2, "chip.arp_speed": 12.0, "organ.level": 0.5, "zoo.send_a": 0.15, "zoo.send_b": 0.2}
SHAPE_IDS = ("level", "glide", "play_mode")
SOUND = {
    "fm.topology": 0, "fm.frequency": 1.0, "fm.amount": 0.45, "fm.fade": 300.0, "fm.feedback": 0.35,
    "fm.detune": 0.0, "fm.level": 0.9, "fm.env_attack": 1.0, "fm.env_decay": 400.0, "fm.env_sustain": 0.5,
    "fm.env_release": 60.0,
    "string.tension": 0.6, "string.decay": 2.5, "string.impulse": 0.55, "string.detune": 8.0, "string.damp": 400.0,
    "string.level": 0.6,
    "delay.time": 375.0, "delay.sync": 8, "delay.feedback": 0.35, "delay.mix": 1.0, "reverb.mix": 1.0, "reverb.size": 0.6,
    # effects on buses are fully wet; the strips' sends decide how much of each channel goes in
    "bass.send_a": 0.08, "bass.send_b": 0.12, "lead.send_a": 0.35, "lead.send_b": 0.3,
    "echo.level": -4.0, "room.level": -3.0, "lead.pan": 0.25, "bass.pan": -0.1,
}


def build(engine, params, make_strip=None):
    """The instrument on any engine. `make_strip(place, name)` gives a
    channel or bus its strip: the app's mixer, or the engine directly when
    rendering offline."""
    for lib in ("pk_fx", "pk_prismo_instruments"):
        engine.load_plugin(lib)
    for module, key, place in CHAIN:
        params.register_slot(engine.add(module, key, place))
    for module, lib, _face in ZOO:
        try:
            if module not in engine.modules:
                engine.load_plugin(lib)
        except Exception:  # noqa: BLE001 -- a library not built here (CHIMERA needs cargo): leave it out
            continue
        params.register_slot(engine.add(module, module, 2))
    engine.load_plugin("pk_fxtime")
    for module, key in ZOO_FX:
        params.register_slot(engine.add(module, key, 2))
    for place, name in STRIPS:
        if make_strip:
            make_strip(place, name)
        else:
            params.register_slot(engine.add_strip(place, name))
    for pid, value in {**SOUND, **ZOO_SOUND}.items():
        if pid in params:
            params.set(pid, value)


@component
def MixView():
    """The MIX page: a strip for each channel and bus."""
    audio = use_audio()
    show_output = audio.mixer.outputs > 2
    return Row(*[ChannelStrip(name, output=show_output, key=name) for _place, name in STRIPS],
               gap="sm", flex=1)


def zoo_engines(audio_or_engine) -> list:
    """The ZOO engines this build has: (module, face) in ENGINE order."""
    engine = getattr(audio_or_engine, "engine", audio_or_engine)
    keys = {s.key for s in engine.slots}
    return [(m, face) for m, _lib, face in ZOO if m in keys]


@component
def ZooView():
    """The ZOO page: ENGINE picks what the ZOO track plays, then that
    engine's face and its own knobs (its envelope is on Z.ENV)."""
    audio, music = use_audio(), use_music()
    track = music.sequencer.track("zoo")
    current = use_watch(lambda: track.slot)
    engines = zoo_engines(audio)
    names = [m for m, _f in engines]
    at = names.index(current) if current in names else 0
    module, face = engines[at]

    def pick(steps, fine):
        audio.engine.all_notes_off()
        track.slot = names[(at + (1 if steps > 0 else -1)) % len(names)]
        if music.armed is track:
            music.arm(track)

    ids = [f"{module}.{p.id}" for p in audio.engine.modules[module].params
           if not p.id.startswith("env_") and p.id not in SHAPE_IDS]
    if module in ZOO_KNOBS:
        ids = [f"{module}.{k}" for k in ZOO_KNOBS[module]]
    knobs = [_knob("ENGINE", at / max(1, len(names) - 1), module.upper(), pick, "zoo:engine")]
    knobs += [ParamKnob(i, key=i) for i in ids]
    parts = [Column(Grid(*knobs, cols=min(7, len(knobs))), key=f"k-{module}")]
    if face is not None:
        parts.insert(0, face(module, height=150, key=f"f-{module}"))
    return Column(*parts, gap="sm", flex=1)


@component
def ZooEnvelope():
    """The envelope of whichever engine ZOO plays now."""
    audio, music = use_audio(), use_music()
    track = music.sequencer.track("zoo")
    module = use_watch(lambda: track.slot)
    if f"{module}.env_attack" not in audio.params:
        return Text(f"{module.upper()} has no envelope: its calls and hits shape themselves", style="note")
    ids = [f"{module}.env_{n}" for n in ("attack", "decay", "sustain", "release")] + \
          [f"{module}.{n}" for n in SHAPE_IDS if f"{module}.{n}" in audio.params]
    return Column(EnvelopeView(module, key=f"e-{module}"),
                  Column(Grid(*[ParamKnob(p, key=p) for p in ids], cols=len(ids)), key=f"g-{module}"), gap="sm", flex=1)


@component
def ZooPresets():
    """The presets of whichever engine ZOO plays now."""
    music = use_music()
    track = music.sequencer.track("zoo")
    module = use_watch(lambda: track.slot)
    return PresetBrowser(module, key=f"p-{module}")


@component
def ArmedMidi():
    """External gear for whichever track is armed."""
    music = use_music()
    armed = use_watch(lambda: music.armed)
    return MidiTrackView(armed, key=armed.name) if armed is not None else Text("no tracks", style="note")


@component
def ArmedGenerate():
    """The pattern maker for whichever track is armed (L2/R2 on SEQ)."""
    music = use_music()
    armed = use_watch(lambda: music.armed)
    return GenerateView(armed, key=armed.name) if armed is not None else Text("no tracks", style="note")


def write_pattern(seq):
    """A one-bar groove: bass on the FM, an answering line on the string."""
    seq.swing = 58.0
    bass = seq.track("bass")
    for i, n in {0: 36, 3: 36, 6: 43, 8: 34, 10: 46, 11: 34, 14: 41}.items():
        bass.set(i, n, velocity=0.95 if i % 4 == 0 else 0.75, gate=0.6)
    bass.steps[6].locks = {"fm.amount": 0.8}        # two brighter notes: parameter locks
    bass.steps[14].locks = {"fm.amount": 0.75, "fm.feedback": 0.7}
    lead = seq.track("lead")
    for i, n in {2: 67, 5: 70, 7: 72, 10: 74, 13: 70, 15: 65}.items():
        lead.set(i, n, velocity=0.7, gate=0.4, chance=0.85 if i in (13, 15) else 1.0)
    lead.set(0, [55, 62, 67], velocity=0.5, gate=1.0)  # a chord on the one


def tracks(seq_or_music):
    seq_or_music.add_track("bass", slot="fm", note=36)
    seq_or_music.add_track("lead", slot="string", note=67)
    seq_or_music.add_track("zoo", slot="chip", note=60)


def render_demo(path: Path, seconds: float = 16.0, sample_rate: int = 48000) -> None:
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore
    from pocketry.audio import Sequencer, render_wav

    engine = Engine(sample_rate, 1024)
    params = ParamStore(engine)
    build(engine, params)
    seq = Sequencer(engine, params, seed=7)
    seq.transport.bpm = 104.0
    tracks(seq)
    write_pattern(seq)
    render_wav(engine, seq, path, seconds)
    engine.close()


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--render":
        render_demo(Path(sys.argv[2]))
        print(f"wrote {sys.argv[2]}")
        return
    app = App("Pocketbox", HERE)
    audio = Audio(app, outputs=int(os.environ.get("PK_OUTPUTS", "2")))
    Prismo(audio)
    mixer = audio.mixer
    build(audio.engine, audio.params,
          lambda place, name: mixer.channel(place, name) if isinstance(place, int) else mixer.bus(place, name))
    music = Music(app, bpm=104.0)
    tracks(music)
    write_pattern(music.sequencer)
    audio.add_lfo(target="string.tension", shape="DRIFT", rate=0.3)
    audio.add_punch_in()   # before the tape, so the tape hears them
    tape = audio.add_tape("master", minutes=float(os.environ.get("PK_TAPE_MINUTES", "3")))
    pages = [
        sequencer_page(),
        ("SONG", Column(PatternRow(music.sequencer.track("bass")), PatternRow(music.sequencer.track("lead")),
                        PatternRow(music.sequencer.track("zoo")), SongList(), gap="sm", flex=1),
         "A pattern / add   Y copy here   X remove part   MENU song mode"),
        ("CHAIN", Column(*[ChainRow(music.sequencer.track(n)) for n in ("bass", "lead", "zoo")], gap="md", flex=1),
         "A on + adds   A+up/down pattern   X removes"),
        ("LANES", Column(LockLane(music.sequencer.track("bass"), "fm.amount", height=96),
                         LockLane(music.sequencer.track("lead"), "string.tension", height=96), gap="md", flex=1),
         "left/right step  A+up/down value  A+left/right draw along  X remove"),
        ("LIVE", Column(SessionGrid(), FillPad(height=40), gap="sm", flex=1),
         "A: pattern from the next bar · on a name: mute · on a letter: all · hold FILL"),
        ("ARRANGE", SongTimeline(), "A mute  A+up/down pattern  A+left/right move  Y copy  X remove  L2/R2 repeats"),
        ("MAKE", ArmedGenerate(), "A+d-pad knobs   A on a button: euclid or dice (undo: Y+L1)"),
        ("GEAR", ArmedMidi(), "A+d-pad: channel, local, program, controllers"),
        ("SCENE", SceneRow(), "A recall   Y store   X clear   SELECT add to song"),
        ("PUNCH", Column(PunchPads(), FillPad(), gap="sm", flex=1), "hold A on a pad   let go to come back"),
        ("KEY", TransposeView(), "A+d-pad adjust   A on + adds a part   X removes one"),
        tempo_page(),
        ("BASS", ["fm.amount", "fm.frequency", "fm.feedback", "fm.fade"], "knobs"),
        ("LEAD", ["string.tension", "string.decay", "string.impulse", "string.detune"], "knobs"),
        envelope_page("fm", "B.ENV"),
        ("LAB", SoundLab("fm"), "A: DICE, KEEP A, KEEP B   A+d-pad: AMOUNT, MORPH"),
        ("MIX", MixView(), "A+d-pad adjust   A mute/solo   X reset"),
        ("DUCK", ["lead.duck_from", "lead.duck", "lead.duck_release", "zoo.duck_from", "zoo.duck",
                  "zoo.duck_release"], "knobs"),
        ("FX", ["delay.time", "delay.sync", "delay.feedback", "reverb.size", "reverb.damp"], "knobs"),
        lfo_page("lfo1", "LFO"),
        ("MOD", ModMatrixView(), "A+d-pad amount   A source   X remove"),
        ("MACRO", MacroKnobs(), "A+d-pad turn   Y learn: then turn any control   X clear"),
        ("KEYS", NotePads([36, 38, 41, 43, 46, 48, 55, 58, 60, 62, 65, 67]), "A play"),
        ("ZONES", KeysView(), "A+d-pad: mode, split, slots, octave, chord   A on a pad plays"),
        ("SCALE", ScaleLockView(), "A+d-pad: mode, key, scale   A on a pad plays"),
        ("TRACK", TrackerView(), "d-pad move  A+d-pad edit  X clear  SELECT groove"),
        ("TUNE", TuningView("string"), "A+d-pad: tuning, root, MPE   A on a pad plays"),
        ("CPU", CpuView(), "LEFT/RIGHT on a slot: how many voices it may use"),
        ("PLAY", Column(PlayerView(), PlayerKnobs(), gap="sm", flex=1), "A+d-pad adjust   X let go of held notes"),
        ("SKETCH", SketchPad(), "d-pad cursor   A draw (+R longer)   X erase"),
        ("ZOO", ZooView(), "A+d-pad adjust   L2/R2 on SEQ picks the ZOO track"),
        ("Z.ENV", ZooEnvelope(), KNOB_HINTS),
        ("Z.PRE", ZooPresets(), "A load   SELECT save   X delete yours"),
        ("Z.FX", ["harm.interval1", "harm.interval2", "harm.mix", "grains.pitch", "grains.mix", "shimmer.size",
                  "shimmer.shimmer", "shimmer.mix"], "knobs"),
        ("LOOP", ["looper.record", "looper.play", "looper.overdub", "looper.speed", "looper.reverse",
                  "looper.bars", "looper.clear", "looper.mix"], "knobs"),
        ("DRAW", WaveDrawEditor("wavedraw"), "d-pad draw  A+left/right carry  X shape  Y next wave"),
        ("TAPE", Column(TapeDeck(tape), TapeKnobs(tape), gap="sm", flex=1),
         "START roll  SELECT rec  d-pad trk/wind  L2/R2 loop  X loop"),
    ]
    app.run(ParamPages(pages))


if __name__ == "__main__":
    main()
