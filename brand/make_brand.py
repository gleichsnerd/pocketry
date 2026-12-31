#!/usr/bin/env python3
"""Write Pocketry's logo files: the screen buddy, the name and the two together, as SVG.

    python3 brand/make_brand.py

The name is drawn in the same round strokes as Prismo's, so the two sit side by side.
"""
from math import cos, radians, sin
from pathlib import Path

OUT = Path(__file__).resolve().parent
INK_DARK, INK_LIGHT = "#eef0f6", "#14151b"     # the name, on dark and on light
APRICOT, CORAL = "#ffd08a", "#ff9a7b"           # the buddy, top left to bottom right
SHOULDER = "#ef7f68"
SKY, INDIGO = "#8fa8ff", "#6a6fdc"             # the pocket
STITCH = "#d5dcff"
NIGHT, GLOW, BLUSH = "#1c1a2e", "#9df3dc", "#ff8fb0"   # the screen and the face on it
DEFS = "".join(f'<linearGradient id="{name}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{top}"/>'
               f'<stop offset="1" stop-color="{bottom}"/></linearGradient>'
               for name, top, bottom in (("body", APRICOT, CORAL), ("pocket", SKY, INDIGO)))


def line(d: str, colour: str, width: float) -> str:
    return (f'<path d="{d}" stroke="{colour}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round" '
            'fill="none"/>')


def buddy() -> str:
    """A handheld with a face for a screen, looking out of a pocket, in a 100 x 100 box."""
    return "".join([
        f'<rect x="17" y="5" width="22" height="20" rx="8" fill="{SHOULDER}"/>',        # shoulder buttons, for ears
        f'<rect x="61" y="5" width="22" height="20" rx="8" fill="{SHOULDER}"/>',
        '<rect x="10" y="11" width="80" height="70" rx="17" fill="url(#body)"/>',
        f'<rect x="19" y="20" width="62" height="46" rx="10" fill="{NIGHT}"/>',
        f'<circle cx="37" cy="36" r="5.6" fill="{GLOW}"/><circle cx="63" cy="36" r="5.6" fill="{GLOW}"/>',
        line("M44.5 42.5 Q47.25 46.5 50 42.5 Q52.75 46.5 55.5 42.5", GLOW, 3),
        f'<ellipse cx="28.5" cy="45" rx="4.4" ry="2.8" fill="{BLUSH}"/>',
        f'<ellipse cx="71.5" cy="45" rx="4.4" ry="2.8" fill="{BLUSH}"/>',
        '<path d="M8 62 L92 62 L92 74 Q92 96 70 96 L30 96 Q8 96 8 74 Z" fill="url(#pocket)" stroke="url(#pocket)" '
        'stroke-width="6" stroke-linejoin="round"/>',
        f'<path d="M12 70.5 L88 70.5" stroke="{STITCH}" stroke-width="2.6" stroke-linecap="round" stroke-dasharray="5 5.36"/>',
        f'<rect x="21" y="54" width="13" height="15" rx="6.5" fill="{APRICOT}"/>',    # paws on its edge
        f'<rect x="66" y="54" width="13" height="15" rx="6.5" fill="{APRICOT}"/>',
    ])


def arc(cx: float, cy: float, r: float, start: float, end: float) -> str:
    """The long way round a circle, anticlockwise from one angle to another (degrees, 0 to the right, up is positive)."""
    x0, y0 = cx + r * cos(radians(start)), cy - r * sin(radians(start))
    x1, y1 = cx + r * cos(radians(end)), cy - r * sin(radians(end))
    return f"M{x0:.2f} {y0:.2f} A{r} {r} 0 1 0 {x1:.2f} {y1:.2f}"


def name(ink: str) -> str:
    """pocketry, in a 350 x 90 box: baseline 60, small letters 36 tall."""
    return "".join(line(d, ink, 9) for d in (
        "M10 26 L10 80 M10 42 A18 18 0 1 1 46 42 A18 18 0 1 1 10 42",       # p
        "M61 42 A18 18 0 1 1 97 42 A18 18 0 1 1 61 42",                     # o
        arc(130, 42, 18, 48, 312),                                          # c
        "M160 8 L160 60 M181 25 L161 44 M168 38 L183 60",                   # k
        "M196 42 L232 42 " + arc(214, 42, 18, 0, 312),                      # e
        "M252 12 L252 48 Q252 60 264 60 M243 25 L264 25",                   # t
        "M281 60 L281 26 M281 42 Q281 25 298 25",                           # r
        "M310 25 L310 42 Q310 60 327 60 Q344 60 344 42 M344 25 L344 62 Q344 80 327 80 Q317 80 312 74",   # y
    ))


def svg(w: int, h: int, body: str, defs: str = DEFS) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="Pocketry"><title>Pocketry</title><defs>{defs}</defs>{body}</svg>\n')


def lockup(ink: str) -> str:
    return svg(466, 100, buddy() + f'<g transform="translate(110 10)">{name(ink)}</g>')


def social() -> str:
    """What GitHub shows where the repo is linked, 1280 x 640. It takes a PNG: see README.md."""
    return svg(1280, 640, '<rect width="1280" height="640" fill="#12111f"/><g transform="translate(174 220) scale(2)">'
               + buddy() + f'<g transform="translate(110 10)">{name(INK_DARK)}</g></g>')


FILES = {
    "pocketry-buddy.svg": svg(100, 100, buddy()),
    "pocketry-lockup-dark.svg": lockup(INK_DARK),
    "pocketry-lockup-light.svg": lockup(INK_LIGHT),
    "pocketry-social.svg": social(),
}

if __name__ == "__main__":
    for file, text in FILES.items():
        (OUT / file).write_text(text, encoding="utf-8")
        print(f"brand/{file}")
