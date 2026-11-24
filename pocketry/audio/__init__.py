"""pocketry.audio -- everything that makes sound in a Pocketry app.

  host/         the engine and module format, the audio device, parameters,
                mixer, MIDI, control surfaces, samples and the sample
                library, bouncing, and the Audio service
  sequencing/   the transport, the step sequencer and the Music service
  ui/           the components that show and play all of the above

The instruments and effects themselves are C modules, one library each
(native/src/instruments, native/src/effects), loaded by name:

    from pocketry.audio import Audio, Music
    audio = Audio(app)
    audio.load_plugin("pk_fm")
    audio.add("fm")
    music = Music(app)                    # only if the app wants a sequencer

Needs the native libraries (python3 tools/build_native.py). Builds on
pocketry.core; core knows nothing about it.
"""
from .host.native import Engine, NativeError  # noqa: F401
from .host.params import ParamStore  # noqa: F401
from .host.service import Audio  # noqa: F401
from .host.mixer import Mixer, Strip, fader_db, fader_position  # noqa: F401
from .host.library import SampleInfo, SampleLibrary  # noqa: F401
from .sequencing.clock import Transport  # noqa: F401
from .sequencing.render import render_wav  # noqa: F401
from .sequencing.transpose import SCALES, Transposer, fold, scale_notes, snap  # noqa: F401
from .sequencing.generate import dice_notes, dice_rhythm, dice_velocity, euclid, fill_euclid  # noqa: F401
from .sequencing.sequencer import COMPONENTS, DIRECTIONS, GROOVES, PATTERNS, RATES, SCENES, Scene, Sequencer, SongEntry, Step, Track  # noqa: F401
from .sequencing.service import Music  # noqa: F401
from .sequencing.players import PLAYERS, Arpeggio, Endless, Finger, Hold, Sketch, Tombola  # noqa: F401
from .host.pitch import Pitch, Tuner, detect  # noqa: F401
from .host.tape import STYLES as TAPE_STYLES, Tape  # noqa: F401
from .host.kit import build_kit, chop, pad_id  # noqa: F401
from .ui.browser import SampleBrowser, SampleOverview  # noqa: F401
from .ui.tape import TapeDeck, TapeKnobs, TapeView  # noqa: F401
from .ui.players import PlayerKnobs, PlayerView, SketchPad, TunerView  # noqa: F401
from .ui.faces import MooView, VoiceHead  # noqa: F401
from .ui.presets import PresetBrowser, SoundLab  # noqa: F401
from .ui.tracker import TrackerView  # noqa: F401
from .host.packs import Pack, PackItem  # noqa: F401
from .ui.packs import PackBrowser, set_song_from, use_in_drone, use_loop, use_midi, use_oneshot, use_starter  # noqa: F401
from .ui.deep import DroneFace, DronePages, PrismFace, PrismPages, RouteList, drone_pages, prism_pages  # noqa: F401
from .ui.arrange import LockLane, SessionGrid, SongTimeline  # noqa: F401
from .ui.perform import CpuView, KeysView, PunchPads, ScaleLockView, TuningView  # noqa: F401
from .host.tuning import Mapping, Tuning  # noqa: F401
from .ui.modmatrix import MacroKnobs, ModMatrixView  # noqa: F401
from .host.modmatrix import ModMatrix, Route  # noqa: F401
from .host.native import MOD_SOURCES  # noqa: F401
from .host.presets import Preset, Presets  # noqa: F401
from .ui.creatures import (ChipFace, CritterView, FrogsView, GooseView, OrganView, StruckView,  # noqa: F401
                           WaveDrawEditor, WavetableView)
from .host.wavetables import factory_tables  # noqa: F401
from .ui.sampler import KitPads, MultiSampleView, PadKnobs, SamplerView, pick_pad, picked_pad  # noqa: F401
from .host.multisample import Zone, root_from_name  # noqa: F401
from .ui.sequencing import (ChainRow, FillPad, MusicStatus, PatternRow, SongList, StepCell, StepComponents, StepPreset, SceneRow, StepGrid, TransposeView, GenerateView, MidiTrackView, StepLocks, TransportBar,  # noqa: F401
                            bar_beat_step, use_music)
from .ui.views import (ENV_IDS, AudioStatus, ChannelStrip, EnvelopeView, Fader, LfoView, MiniParam,  # noqa: F401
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
           "TapeDeck", "TapeKnobs", "TapeView", "PlayerKnobs", "PlayerView", "SketchPad", "TunerView", "MooView", "VoiceHead",
           "GooseView", "FrogsView", "ChipFace", "CritterView", "OrganView", "StruckView", "WaveDrawEditor", "PresetBrowser", "Preset", "Presets", "PunchPads", "MultiSampleView", "Zone", "root_from_name",
           "ModMatrixView", "ModMatrix", "Route", "MOD_SOURCES", "WavetableView", "factory_tables",
           "ScaleLockView", "TuningView", "CpuView", "TrackerView", "SoundLab", "KeysView", "SongTimeline", "FillPad", "MacroKnobs", "ChainRow", "LockLane", "SessionGrid", "Tuning", "Mapping", "snap", "fold", "scale_notes"]
