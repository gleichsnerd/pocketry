"""pocketry.core -- the general handheld app toolkit.

The app shell, React-style UI, themes, input, files and projects. Pure
Python on top of pygame, with no native libraries and no audio: an app that
needs only this layer runs on any machine pygame does.

    from pocketry.core import App
    from pocketry.core.ui import component, Screen, Text

    @component
    def Hello():
        return Screen(Text("hello", style="hero"), title="HELLO")

    App("Hello", app_dir).run(Hello())

This layer imports nothing from pocketry.audio or pocketry.music.
"""
from . import ui  # noqa: F401
from .app import App  # noqa: F401
from .theme import Theme, ThemeError  # noqa: F401

__all__ = ["App", "Theme", "ThemeError", "ui"]
