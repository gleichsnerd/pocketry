"""Logical buttons. Apps never see raw joystick numbers: a per-device mapping
(saved as buttons.json, created by the on-device mapper screen) translates
them, and a keyboard layout covers desktop development.

Keyboard: arrows = d-pad, X = A, Z = B, S = X, A = Y, Q/W = L1/R1,
1/2 = L2/R2, Enter = START, Tab = SELECT, Esc = MENU.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pygame

BUTTONS = ["UP", "DOWN", "LEFT", "RIGHT", "A", "B", "X", "Y",
           "L1", "R1", "L2", "R2", "SELECT", "START", "MENU"]
REPEATING = {"UP", "DOWN", "LEFT", "RIGHT"}
REPEAT_DELAY, REPEAT_RATE = 0.35, 0.05

KEYMAP = {
    pygame.K_UP: "UP", pygame.K_DOWN: "DOWN", pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT",
    pygame.K_x: "A", pygame.K_z: "B", pygame.K_s: "X", pygame.K_a: "Y",
    pygame.K_q: "L1", pygame.K_w: "R1", pygame.K_1: "L2", pygame.K_2: "R2",
    pygame.K_RETURN: "START", pygame.K_TAB: "SELECT", pygame.K_ESCAPE: "MENU",
}

# A common SDL layout, used only until the user runs the mapper once.
DEFAULT_JOYMAP = {"buttons": {"0": "B", "1": "A", "2": "Y", "3": "X", "4": "L1", "5": "R1",
                              "6": "L2", "7": "R2", "8": "SELECT", "9": "START", "10": "MENU"},
                  "hat": True, "axes": {}}


@dataclass(frozen=True)
class InputEvent:
    button: str
    kind: str  # "press", "release" or "repeat"


class Input:
    def __init__(self, mapping_path=None):
        self.mapping_path = Path(mapping_path) if mapping_path else None
        self.joymap = json.loads(json.dumps(DEFAULT_JOYMAP))
        self.mapped = False
        if self.mapping_path and self.mapping_path.exists():
            try:
                self.joymap = json.loads(self.mapping_path.read_text())
                self.mapped = True
            except (OSError, ValueError):
                pass
        self._down: dict[str, float] = {}  # button -> time of next repeat
        self._joys = []
        self.raw_listener = None  # set by the mapper to capture raw events
        self.rescan()

    def rescan(self) -> None:
        self._joys = [pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())]

    @property
    def has_joystick(self) -> bool:
        return bool(self._joys)

    def held(self, button: str) -> bool:
        return button in self._down

    def save_mapping(self, joymap: dict) -> None:
        self.joymap = joymap
        self.mapped = True
        if self.mapping_path:
            self.mapping_path.write_text(json.dumps(joymap, indent=2))

    # -- translation -------------------------------------------------------
    def _set(self, out: list, button, down: bool, now: float) -> None:
        if button not in BUTTONS:
            return
        if down and button not in self._down:
            self._down[button] = now + REPEAT_DELAY
            out.append(InputEvent(button, "press"))
        elif not down and button in self._down:
            del self._down[button]
            out.append(InputEvent(button, "release"))

    def poll(self, events, now: float) -> list[InputEvent]:
        out: list[InputEvent] = []
        for ev in events:
            if ev.type in (pygame.JOYDEVICEADDED, pygame.JOYDEVICEREMOVED):
                self.rescan()
                continue
            if self.raw_listener and ev.type in (pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION,
                                                 pygame.JOYAXISMOTION, pygame.KEYDOWN):
                if self.raw_listener(ev):
                    continue
            if ev.type == pygame.KEYDOWN:
                self._set(out, KEYMAP.get(ev.key), True, now)
            elif ev.type == pygame.KEYUP:
                self._set(out, KEYMAP.get(ev.key), False, now)
            elif ev.type == pygame.JOYBUTTONDOWN:
                self._set(out, self.joymap["buttons"].get(str(ev.button)), True, now)
            elif ev.type == pygame.JOYBUTTONUP:
                self._set(out, self.joymap["buttons"].get(str(ev.button)), False, now)
            elif ev.type == pygame.JOYHATMOTION and self.joymap.get("hat", True):
                x, y = ev.value
                self._set(out, "LEFT", x < 0, now)
                self._set(out, "RIGHT", x > 0, now)
                self._set(out, "UP", y > 0, now)
                self._set(out, "DOWN", y < 0, now)
            elif ev.type == pygame.JOYAXISMOTION:
                # axes map as {"<axis>": ["NEG_BUTTON", "POS_BUTTON"]}
                pair = self.joymap.get("axes", {}).get(str(ev.axis))
                if pair:
                    self._set(out, pair[0], ev.value < -0.5, now)
                    self._set(out, pair[1], ev.value > 0.5, now)
        for button, due in list(self._down.items()):
            if button in REPEATING and now >= due:
                self._down[button] = now + REPEAT_RATE
                out.append(InputEvent(button, "repeat"))
        return out
