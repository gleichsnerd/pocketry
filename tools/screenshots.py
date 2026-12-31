#!/usr/bin/env python3
"""Take the pictures the README and docs show, from the apps themselves.

    python3 tools/screenshots.py            # all of them, into docs/images
    python3 tools/screenshots.py vesper     # one

Each app runs without a screen or a sound card in a copy of its own, so nothing saved in its folder shows, and is
played by a list of button presses. Build the native libraries first (tools/build_native.py).
"""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
SCALE = 2

# picture: (app, frames to run, buttons pressed, theme)
SHOTS = {
    "vesper": ("vesper", 400, "START", None),
    "sequencer": ("pocketbox", 260, "START", "dust"),
    "mixer": ("pocketbox", 420, "START" + ",R1" * 16, None),
    "drift": ("drift", 300, "", None),
    "scrapbook": ("scrapbook", 200, "A,RIGHT,A,DOWN,A", None),
    "fm": ("fm", 120, "", None),
}
THEMES = ("default", "amber", "paper", "dust")


def shoot(name: str, tmp: Path) -> None:
    app, frames, buttons, theme = SHOTS[name]
    folder = tmp / name
    shutil.copytree(ROOT / "examples" / app, folder, ignore=shutil.ignore_patterns("user", "__pycache__"))
    shot = tmp / f"{name}.png"
    env = {**os.environ, "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy", "PK_AUDIO": "null",
           "PYTHONPATH": str(ROOT), "PK_MAX_FRAMES": str(frames), "PK_SCRIPT": buttons, "PK_SCREENSHOT": str(shot)}
    if theme:
        env["PK_THEME"] = str(ROOT / "themes" / f"{theme}.json")
    subprocess.run([sys.executable, str(folder / "main.py")], env=env, check=True, stdout=subprocess.DEVNULL)
    save(load(shot), name)


def load(path: Path):
    import pygame
    return pygame.image.load(str(path))


def save(picture, name: str) -> None:
    import pygame
    w, h = picture.get_size()
    OUT.mkdir(parents=True, exist_ok=True)
    pygame.image.save(pygame.transform.scale(picture, (w * SCALE, h * SCALE)), str(OUT / f"{name}.png"))
    print(f"docs/images/{name}.png")


def themes(tmp: Path) -> None:
    """The component gallery in each theme, two by two."""
    import pygame
    pictures = []
    for name in THEMES:
        shot = tmp / f"theme-{name}.png"
        subprocess.run([sys.executable, "-m", "pocketry.core.gallery", str(ROOT / "themes" / f"{name}.json"), str(shot)],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        pictures.append(load(shot))
    w, h = pictures[0].get_size()
    sheet = pygame.Surface((w * 2, h * 2))
    for i, picture in enumerate(pictures):
        sheet.blit(picture, (i % 2 * w, i // 2 * h))
    OUT.mkdir(parents=True, exist_ok=True)
    pygame.image.save(pygame.transform.smoothscale(sheet, (w * 3 // 2, h * 3 // 2)), str(OUT / "themes.png"))
    print("docs/images/themes.png")


def main() -> int:
    wanted = sys.argv[1:] or [*SHOTS, "themes"]
    unknown = [name for name in wanted if name not in SHOTS and name != "themes"]
    if unknown:
        print(f"no picture called {', '.join(unknown)}; there are {', '.join([*SHOTS, 'themes'])}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(3) as pool:   # each is a program of its own, waited for here
            list(pool.map(lambda name: themes(Path(tmp)) if name == "themes" else shoot(name, Path(tmp)), wanted))
    return 0


if __name__ == "__main__":
    sys.exit(main())
