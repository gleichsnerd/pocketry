"""Pocketry -- a toolkit for apps on Linux handhelds, in layers.

    pocketry.core    app shell, React-style UI, themes, input, files
    pocketry.audio   engine, audio device, samples, parameters, MIDI
    pocketry.music   tempo, sequencing, voices (not built yet)

Each layer may use the ones above it in this list and never the ones below.
Import what you need from the layer itself, e.g. `from pocketry.core import App`.
"""
__version__ = "0.10.0"
