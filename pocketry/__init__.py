"""Pocketry -- a toolkit for apps on Linux handhelds, in two layers.

    pocketry.core    app shell, React-style UI, themes, input, files
    pocketry.audio   everything that makes sound: engine host, instruments
                     and effects, device, mixer, samples, MIDI, sequencing

Audio may use core; core never uses audio. Import what you need from the
layer itself, e.g. `from pocketry.core import App`.
"""
__version__ = "0.26.0"
