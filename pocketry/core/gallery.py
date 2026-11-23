"""Render the component library in a theme to a PNG and report readability
problems. For theme authors:

    python3 -m pocketry.core.gallery                      # default theme
    python3 -m pocketry.core.gallery themes/amber.json out.png

The gallery is itself a component, so it doubles as a usage example.
"""
from __future__ import annotations

import math
import os
import sys

import pygame

from . import paint
from . import theme as themes
from .ui import (Box, Button, Column, Dot, Grid, KnobCard, List, Meter, Row, Tabs, Text, TextField, Tree,
                 ValueRow, Waveform, component, use_theme)

W, H = 512, 470
FOCUS = ("focus",)  # force the focused look, since a preview has no real focus


@component
def Gallery():
    t = use_theme()
    peaks = [(-(0.2 + 0.7 * abs(math.sin(i / 23.0))) * abs(math.sin(i / 3.1)),
              (0.2 + 0.7 * abs(math.sin(i / 23.0))) * abs(math.cos(i / 2.7))) for i in range(W)]
    return Column(
        Row(Text(f"theme: {t.name}", style="header.name"), Text("", style="header.title"),
            Dot("accent", 4), Dot("danger", 5),
            Column(Meter(0.25, height=5), Meter(1.0, height=5), gap="sm", width=40), style="header"),
        Column(
            Tabs(["GRAIN", "TONE", "SPACE"], 1),
            Waveform(peaks, 0.37, "waveform  6.0s", height=56),
            Column(ValueRow("POSITION", 0.25, "0.25", states=FOCUS),
                   ValueRow("PITCH", 0.7, "9.60 st", "CC21", bipolar=True),
                   ValueRow("DENSITY", 0.6, "24.0 /s", "LEARN", True),
                   gap="xs", height=3 * t.dim("param_row")),
            Box(Grid(KnobCard("TIME", 0.75, "420 ms"), KnobCard("FEEDBACK", 0.5, "0.48", states=FOCUS),
                     KnobCard("PAN", 0.3, "-0.40", True), KnobCard("MIX", 0.0, "0.00")), height=96),
            Row(Box(List(["Save project", ("DRUMS/", "", "folder"), ("KICK 2.wav", "375.0K"), "four", "five",
                          "six", "seven"]), flex=1, height=3 * t.dim("row") + 2 * t.dim("xs")),
                Column(TextField("MY PATCH"),
                       Row([Button(ch, states=FOCUS if ch == "B" else (), key=ch) for ch in "ABCDE"], gap="sm"),
                       flex=1, gap="sm"),
                gap="md"),
            style="body"),
        Text("A select   B back", style="footer"),
        style="screen")


def render(theme: themes.Theme) -> pygame.Surface:
    themes.use(theme)
    surf = pygame.Surface((W, H))
    surf.fill(theme.color("bg"))
    Tree(Gallery()).frame(surf, (0, 0, W, H))
    paint.toast(surf, (0, 0, W, H), "Saved MY PATCH")
    return surf


def main(argv: list[str]) -> int:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.display.init()
    pygame.font.init()
    try:
        theme = themes.Theme.load(argv[1]) if len(argv) > 1 else themes.Theme()
    except themes.ThemeError as exc:
        print(f"theme error: {exc}")
        return 2
    out = argv[2] if len(argv) > 2 else f"gallery-{theme.name}.png"
    pygame.image.save(pygame.transform.scale(render(theme), (W * 2, H * 2)), out)
    print(f"wrote {out}")
    problems = theme.check()
    for p in problems:
        print("  note:", p)
    if not problems:
        print("  no readability problems found")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
