"""pocketry.core.ui: React-style components for a handheld screen.

    from pocketry.core.ui import component, use_state, Screen, Column, Text, Button

    @component
    def Counter():
        n, set_n = use_state(0)
        return Screen(Column(Text(f"Pressed {n} times", style="note"),
                             Button("+", on_press=lambda: set_n(n + 1)),
                             style="center", align="center"),
                      title="COUNTER")

    app.run(Counter())

Only what changed is re-rendered, laid out and repainted. Read values that
live outside a component with `use_watch`, so it knows when to update.
"""
from .components import (Bar, Button, Dot, Grid, Header, Knob, KnobCard, List, ListItem, Meter,  # noqa: F401
                         BatteryStatus, Screen, Tabs, TextField, ValueRow, Waveform)
from .runtime import (H, W, Box, Column, Component, Draw, Element, Row, Spacer, Text, Tree, component,  # noqa: F401
                      use_app, use_effect, use_frame, use_memo, use_rect, use_ref, use_state, use_theme,
                      use_tick, use_tree, use_watch)
from .screens import ButtonMapper, FileBrowser, Menu, TextEntry  # noqa: F401
