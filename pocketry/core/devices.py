"""Handhelds Pocketry already knows: their buttons and sticks, so an app
starts without asking for each one. A device is matched by its joystick's
name. A buttons.json made with "Button setup" still wins for the buttons;
the sticks come from here, since the setup screen doesn't ask for them.

    "buttons"  joystick button number -> logical button
    "hat"      the d-pad is a hat
    "axes"     axes that act as buttons (see Input.poll)
    "sticks"   name -> [x axis, y axis]
"""
from __future__ import annotations

DEVICES = {
    # Buttons measured on a Brick Pro (TG4040) with KNULLI, 25 Dec 2026. The device reports four
    # axes; their order is the usual one (left x, y, right x, y).
    "TRIMUI Brick Pro Controller": {
        "buttons": {"6": "A", "5": "B", "7": "X", "8": "Y", "9": "L1", "10": "R1", "11": "L2", "12": "R2",
                    "15": "SELECT", "14": "START", "13": "MENU"},
        "hat": True, "axes": {}, "sticks": {"left": [0, 1], "right": [2, 3]},
    },
}


def known(names) -> dict | None:
    """The profile of the first of these joystick names Pocketry knows."""
    for name in names:
        if name in DEVICES:
            return DEVICES[name]
    return None
