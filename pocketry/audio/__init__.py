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
from .ui import (AudioStatus, EnvelopeView, LfoView, NotePads, ParamKnob, ParamPages, ParamRow,  # noqa: F401
                 SampleView, envelope_page, lfo_page, note_name, use_audio)

__all__ = ["Audio", "Engine", "NativeError", "ParamStore", "AudioStatus", "EnvelopeView", "LfoView", "NotePads", "ParamKnob", "envelope_page", "lfo_page", "ParamPages",
           "ParamRow", "SampleView", "note_name", "use_audio"]
