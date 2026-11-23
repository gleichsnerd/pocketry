"""pocketry.audio -- sound for a Pocketry app.

The engine and its C modules, the audio device, samples, parameters and
MIDI, plus the components that show them. Attach it to an app:

    from pocketry.audio import Audio
    audio = Audio(app)

This layer needs the native libraries (python3 tools/build_native.py). It
builds on pocketry.core and knows nothing about pocketry.music.
"""
from .native import Engine, NativeError  # noqa: F401
from .params import ParamStore  # noqa: F401
from .service import Audio  # noqa: F401
from .mixer import Mixer, Strip, fader_db, fader_position  # noqa: F401
from .library import SampleInfo, SampleLibrary  # noqa: F401
from .browser import SampleBrowser, SampleOverview  # noqa: F401
from .ui import (ENV_IDS, AudioStatus, ChannelStrip, EnvelopeView, Fader, LfoView, MiniParam,  # noqa: F401
                 NotePads, ParamHandle, ParamKnob, ParamPages, ParamRow, SampleView, Toggle, lfo_shape, midi_tag,
                 note_name, use_audio, use_param)

__all__ = ["Audio", "Engine", "NativeError", "ParamStore", "AudioStatus", "EnvelopeView", "LfoView", "NotePads",
           "ParamHandle", "ParamKnob", "ParamPages", "ParamRow", "SampleView", "ENV_IDS", "lfo_shape", "midi_tag",
           "note_name", "use_audio", "use_param", "ChannelStrip", "Fader", "MiniParam", "Toggle", "Mixer",
           "Strip", "fader_db", "fader_position", "SampleBrowser", "SampleOverview", "SampleInfo",
           "SampleLibrary"]
