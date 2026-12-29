"""Logical buttons. Apps never see raw joystick numbers: a per-device mapping
(saved as buttons.json, created by the on-device mapper screen) translates
them, and a keyboard layout covers desktop development.

Keyboard: arrows = d-pad, X = A, Z = B, S = X, A = Y, Q/W = L1/R1,
1/2 = L2/R2, Enter = START, Tab = SELECT, Esc = MENU. F/H/T/G push the left
stick and J/L/I/K the right one.

Analog sticks: `app.input.stick("left")` is (x, y), each -1..1, y up, zero
inside a small dead zone; (0, 0) on a device without one.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import pygame

from . import devices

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

# key -> (stick, axis, direction)
STICK_KEYS = {
    pygame.K_f: ("left", 0, -1), pygame.K_h: ("left", 0, 1), pygame.K_t: ("left", 1, 1), pygame.K_g: ("left", 1, -1),
    pygame.K_j: ("right", 0, -1), pygame.K_l: ("right", 0, 1), pygame.K_i: ("right", 1, 1), pygame.K_k: ("right", 1, -1),
}
STICK_DEAD = 0.15   # of full travel, all round: a stick at rest rarely reads exactly zero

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
        self._axes: dict[int, float] = {}   # axis number -> where it was last seen
        self._stick_keys: set = set()       # STICK_KEYS held down
        self.device = None                  # the profile in core/devices.py, for a handheld it knows
        self.raw_listener = None  # set by the mapper to capture raw events
        self.rescan()

    def rescan(self) -> None:
        self._joys = [pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())]
        self._axes.clear()
        self.device = devices.known(j.get_name() for j in self._joys)
        if self.device and not self.mapped:
            self.joymap = json.loads(json.dumps(self.device))
            self.mapped = True   # nothing to ask

    def stick(self, name: str = "left") -> tuple[float, float]:
        """Where an analog stick is: (x, y), -1..1, right and up positive."""
        x = y = 0.0
        pair = (self.joymap.get("sticks") or (self.device or {}).get("sticks") or {}).get(name)
        if pair:
            x, y = self._axes.get(pair[0], 0.0), -self._axes.get(pair[1], 0.0)   # SDL's y points down
        for key in self._stick_keys:
            stick, axis, way = STICK_KEYS[key]
            if stick == name:
                x, y = (x + way, y) if axis == 0 else (x, y + way)
        r = math.hypot(x, y)
        if r <= STICK_DEAD:
            return 0.0, 0.0
        k = min(1.0, (r - STICK_DEAD) / (1.0 - STICK_DEAD)) / r   # from 0 at the zone's edge
        return max(-1.0, min(1.0, x * k)), max(-1.0, min(1.0, y * k))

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
                if ev.type == pygame.JOYDEVICEREMOVED:   # what was held down on it never says it was let go
                    for button in list(self._down):
                        self._set(out, button, False, now)
                continue
            if ev.type == pygame.JOYAXISMOTION:
                self._axes[ev.axis] = ev.value
            elif ev.type == pygame.KEYDOWN and ev.key in STICK_KEYS:
                self._stick_keys.add(ev.key)
            elif ev.type == pygame.KEYUP:
                self._stick_keys.discard(ev.key)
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
