"""pocketry.core -- the general handheld app toolkit.

The app shell, React-style UI, themes, input, files and projects, settings
that persist (`app.settings`) and undo (`app.history`). Pure
Python on top of pygame, with no native libraries and no audio: an app that
needs only this layer runs on any machine pygame does.

    from pocketry.core import App
    from pocketry.core.ui import component, Screen, Text

    @component
    def Hello():
        return Screen(Text("hello", style="hero"), title="HELLO")

    App("Hello", app_dir).run(Hello())

This layer imports nothing from pocketry.audio.
"""
from . import ui
from .app import App
from .history import History
from .settings import Settings, use_setting
from .theme import Theme, ThemeError

__all__ = ["App", "History", "Settings", "Theme", "ThemeError", "ui", "use_setting"]
