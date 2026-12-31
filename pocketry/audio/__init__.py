"""pocketry.audio -- everything that makes sound in a Pocketry app.

  host/         the engine and module format, the audio device, parameters,
                mixer, MIDI, control surfaces, samples and the sample
                library, bouncing, and the Audio service
  sequencing/   the transport, the step sequencer and the Music service
  ui/           the components that show and play all of the above

The instruments and effects themselves are C modules in libraries of their
own (native/src/instruments, native/src/effects), loaded by name. Prismo's
are in pocketry.prismo.

    from pocketry.audio import Audio, Music
    audio = Audio(app)
    audio.load_plugin("pk_osc")
    audio.add("osc")
    music = Music(app)                    # only if the app wants a sequencer

Needs the native libraries (python3 tools/build_native.py). Builds on
pocketry.core; core knows nothing about it.
"""
from .host.native import Engine, NativeError
from .host.params import ParamStore
from .host.service import Audio
from .host.mixer import Mixer, Strip, fader_db, fader_position
from .host.library import SampleInfo, SampleLibrary
from .sequencing.clock import Transport
from .sequencing.render import render_wav
from .sequencing.transpose import SCALES, Transposer, fold, scale_notes, snap
from .sequencing.generate import dice_notes, dice_rhythm, dice_velocity, euclid, fill_euclid
from .sequencing.sequencer import COMPONENTS, DIRECTIONS, GROOVES, PATTERNS, RATES, SCENES, Scene, Sequencer, SongEntry, Step, Track
from .sequencing.service import Music
from .sequencing.players import PLAYERS, Arpeggio, Endless, Finger, Hold, Sketch, Tombola
from .host.pitch import Pitch, Tuner, detect
from .host.tape import STYLES as TAPE_STYLES, Tape
from .host.kit import build_kit, chop, pad_id
from .ui.browser import SampleBrowser, SampleOverview
from .ui.tape import TapeDeck, TapeKnobs, TapeView
from .ui.players import PlayerKnobs, PlayerView, SketchPad, TunerView
from .ui.faces import VoiceHead
from .ui.presets import PresetBrowser, SoundLab
from .ui.tracker import TrackerView
from .host.packs import Pack, PackItem
from .ui.packs import PackBrowser, set_song_from, use_loop, use_midi, use_oneshot, use_starter
from .ui.arrange import LockLane, SessionGrid, SongTimeline
from .ui.perform import CpuView, KeysView, PunchPads, ScaleLockView, TuningView
from .host.tuning import Mapping, Tuning
from .ui.modmatrix import MacroKnobs, ModMatrixView
from .host.modmatrix import ModMatrix, Route
from .host.native import MOD_SOURCES
from .host.presets import Preset, Presets
from .ui.creatures import CritterView, WaveDrawEditor, WavetableView
from .host.wavetables import factory_tables
from .ui.sampler import KitPads, MultiSampleView, PadKnobs, SamplerView, pick_pad, picked_pad
from .host.multisample import Zone, root_from_name
from .ui.sequencing import (ChainRow, FillPad, MusicStatus, PatternRow, SongList, StepCell, StepComponents, StepPreset, SceneRow, StepGrid, TransposeView, GenerateView, MidiTrackView, StepLocks, TransportBar,
                            bar_beat_step, use_music)
from .ui.views import (ENV_IDS, AudioStatus, ChannelStrip, EnvelopeView, Fader, LfoView, MiniParam,
                       NotePads, ParamHandle, ParamKnob, ParamPages, ParamRow, SampleView, Toggle, lfo_shape,
                       midi_tag, note_name, use_audio, use_param)

__all__ = ["Audio", "Engine", "NativeError", "ParamStore", "Mixer", "Strip", "fader_db", "fader_position",
           "SampleInfo", "SampleLibrary", "Transport", "render_wav", "RATES", "Sequencer", "Step", "Track",
           "Music", "SampleBrowser", "SampleOverview", "MusicStatus", "StepCell", "StepGrid", "TransportBar",
           "bar_beat_step", "use_music", "AudioStatus", "EnvelopeView", "LfoView", "NotePads", "ParamHandle",
           "ParamKnob", "ParamPages", "ParamRow", "SampleView", "ENV_IDS", "lfo_shape", "midi_tag", "note_name",
           "use_audio", "use_param", "ChannelStrip", "Fader", "MiniParam", "Toggle", "build_kit", "chop", "pad_id",
           "KitPads", "PadKnobs", "SamplerView", "pick_pad", "picked_pad", "PatternRow", "SongList", "StepLocks", "StepComponents", "StepPreset", "SceneRow", "Scene", "SCENES", "TransposeView", "Transposer", "SCALES", "GenerateView", "MidiTrackView", "euclid", "fill_euclid", "dice_notes",
           "dice_velocity", "dice_rhythm", "COMPONENTS", "DIRECTIONS", "GROOVES", "PATTERNS",
           "SongEntry", "Pitch", "Tuner", "detect", "Tape", "TAPE_STYLES",
           "PLAYERS", "Arpeggio", "Endless", "Finger", "Hold", "Sketch", "Tombola",
           "TapeDeck", "TapeKnobs", "TapeView", "PlayerKnobs", "PlayerView", "SketchPad", "TunerView", "VoiceHead",
           "CritterView", "WaveDrawEditor", "PresetBrowser", "Preset", "Presets", "PunchPads", "MultiSampleView", "Zone", "root_from_name",
           "ModMatrixView", "ModMatrix", "Route", "MOD_SOURCES", "WavetableView", "factory_tables",
           "ScaleLockView", "TuningView", "CpuView", "TrackerView", "SoundLab", "KeysView", "SongTimeline", "FillPad", "MacroKnobs", "ChainRow", "LockLane", "SessionGrid", "Tuning", "Mapping", "snap", "fold", "scale_notes"]
