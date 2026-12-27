"""Pocketry Playground -- every Pocketry demo in one place.

A menu of small apps, each showing something the framework does. A opens
one, and quitting it (MENU, then Quit, or SELECT+MENU) comes back here. Each
runs as a program of its own, exactly as it would by itself, so one that
goes wrong can't take the others along.

    python3 examples/playground/main.py
"""
import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

import pygame  # noqa: E402

from pocketry.core import App  # noqa: E402
from pocketry.core.ui import Column, Draw, component, use_app, use_theme, use_watch  # noqa: E402

# folder, name, what it is, what to do first, its colour
DEMOS = (
    ("vesper", "Vesper", "A darkwave band that plays along with you",
     ("START sets the band off", "d-pad and A B X Y play the lead", "the sticks bend it and throw echoes"), (0xb0, 0x5c, 0xff)),
    ("drift", "Drift", "A slow texture machine: one sound turned into a bed that keeps moving",
     ("it plays by itself", "L1 R1 change page", "A and the d-pad turn a knob"), (0x4f, 0xb4, 0xd8)),
    ("strings", "Strings", "A plucked string, worked out as it rings",
     ("L1 R1 to the KEYS page, and play", "then change its TENSION"), (0xe8, 0xa8, 0x3c)),
    ("fm", "FM", "Four operators bending each other, and a picture of how they're wired",
     ("L1 R1 to the KEYS page, and play", "TOPOLOGY rewires it"), (0xff, 0x6a, 0x4d)),
    ("pocketbox", "Pocketbox", "Nearly every engine there is, with a sequencer, a mixer and a tape",
     ("START plays the pattern", "L2 R2 change track", "ENGINE on the ZOO page picks a creature"), (0x5c, 0xe0, 0x8a)),
    ("scrapbook", "Scrapbook", "A sound cut at its hits onto sixteen pads",
     ("MENU to choose a sound", "play it on PADS, or up the KEYS"), (0xff, 0x9e, 0xc4)),
    ("checklist", "Checklist", "A list, and no sound at all: the smallest whole app",
     ("A ticks, X adds, Y removes",), (0xb8, 0xc0, 0xcc)),
    ("check", "Pocketry Check", "Measures what this handheld can do, and writes a report",
     ("leave it about five minutes",), (0xff, 0xe0, 0x66)),
)


def folder(demo: str) -> Path:
    packed = HERE / "demos" / demo
    return packed if packed.is_dir() else HERE.parent / demo


class Choice:
    def __init__(self, at: int = 0, said: str = ""):
        self.at, self.said, self.opened, self.version = at, said, None, 0


def dim(c, k):
    return tuple(int(x * k) for x in c)


def wrap(font, text: str, wide: int) -> list:
    lines = [""]
    for w in text.split():
        longer = f"{lines[-1]} {w}".strip()
        if font.size(longer)[0] > wide and lines[-1]:
            lines.append(w)
        else:
            lines[-1] = longer
    return lines


@component
def Menu(choice):
    app, t = use_app(), use_theme()
    use_watch(lambda: choice.version)

    def painter(surf, r, states):
        head, name, small = t.font("md"), t.font("md"), t.font("sm")
        surf.blit(head.render("Pocketry Playground", True, t.color("muted")), (r.x, r.y))
        top, left = r.y + 34, 170
        high = min(38, (r.bottom - top - 22) // len(DEMOS))
        for i, (_f, title, _w, _h, c) in enumerate(DEMOS):
            y, on = top + i * high, i == choice.at
            if on:
                pygame.draw.rect(surf, dim(c, .22), (r.x, y, left, high - 4))
            pygame.draw.rect(surf, c if on else dim(c, .5), (r.x, y, 4, high - 4))
            words = name.render(title, True, t.color("text" if on else "muted"))
            surf.blit(words, (r.x + 14, y + (high - 4 - words.get_height()) // 2))
        _f, title, what, how, c = DEMOS[choice.at]
        box = pygame.Rect(r.x + left + 16, top, r.w - left - 16, high * len(DEMOS) - 4)
        pygame.draw.rect(surf, dim(c, .08), box)
        pygame.draw.rect(surf, dim(c, .6), box, 1)
        x, y = box.x + 16, box.y + 14
        big = t.font("lg")
        surf.blit(big.render(title, True, c), (x, y))
        y += big.get_height() + 10
        for line in wrap(name, what, box.w - 32):
            surf.blit(name.render(line, True, t.color("text")), (x, y))
            y += name.get_height() + 3
        y += 12
        for tip in how:
            for k, line in enumerate(wrap(small, tip, box.w - 48)):
                if k == 0:
                    pygame.draw.rect(surf, c, (x, y + 6, 4, 4))
                surf.blit(small.render(line, True, t.color("muted")), (x + 14, y))
                y += small.get_height() + 3
            y += 3
        foot = "Opening..." if choice.opened else choice.said or "A open    MENU quit    inside one: MENU, Quit comes back here"
        surf.blit(small.render(foot, True, c if choice.opened or choice.said else t.color("muted")), (r.x, r.bottom - small.get_height()))

    def on_button(ev) -> bool:
        if ev.kind == "release" or choice.opened:
            return True
        if ev.button in ("UP", "DOWN"):
            choice.at = (choice.at + (1 if ev.button == "DOWN" else -1)) % len(DEMOS)
            choice.said = ""
        elif ev.button in ("A", "START") and ev.kind == "press":
            choice.opened = DEMOS[choice.at][0]
        elif ev.button in ("B", "MENU") and ev.kind == "press":
            app.quit()
        choice.version += 1
        return True
    return Column(Draw(painter, watch=lambda: choice.version, flex=1), style="screen", padding=[12, 14], width=512, height=384,
                  on_button=on_button)


def ask(choice: Choice):
    """The menu, until something's chosen: its folder's name, or None to leave."""
    app = App("Pocketry Playground", HERE, reopen_last=False)
    waited = [0]

    def leave_when_chosen() -> None:
        if choice.opened:
            waited[0] += 1
            if waited[0] > 2:        # "Opening..." has been on screen
                app.running = False
    app.on_frame(leave_when_chosen)
    app.run(Menu(choice))
    return choice.opened


def open_demo(demo: str) -> int:
    """Run one to its end. Told to stop meanwhile, so is it."""
    where = folder(demo)
    (where / "user").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("PK_SCRIPT", "PK_SCREENSHOT")}
    with open(where / "user" / "launch.log", "w") as log:
        child = subprocess.Popen([sys.executable, str(where / "main.py")], cwd=where, env=env, stdout=log, stderr=log)
        was = {}

        def stop(num, _frame):
            child.terminate()
            try:
                child.wait(3)
            except subprocess.TimeoutExpired:
                child.kill()
            raise SystemExit(128 + num)
        for s in (signal.SIGTERM, signal.SIGINT):
            was[s] = signal.signal(s, stop)
        try:
            return child.wait()
        finally:
            for s, handler in was.items():
                signal.signal(s, handler)


def main() -> None:
    at, said = 0, ""
    while True:
        choice = Choice(at, said)
        demo = ask(choice)
        if demo is None:
            return
        at = choice.at
        code = open_demo(demo)
        said = "" if code == 0 else f"{DEMOS[at][1]} stopped by itself. Why is in demos/{demo}/user/launch.log"


if __name__ == "__main__":
    main()
