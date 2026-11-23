"""Views with a face: engines drawn as the creature that makes the sound.

    MooView("moo")        the moo engine's cows: as many as HERD, the main one's
                          mouth opening from "mmm" to "ooo", its head sagging
                          with LOWING, its jaw chewing with CUD, the field
                          widening with PASTURE, and a speech balloon as loud
                          as it is
    VoiceHead("voice")    the CHIMERA voice as a head in profile, cut open:
                          its real tongue, lips, teeth, jaw and soft palate
                          as the simulation has them, an eyebrow that rises
                          with the pitch, an eye that blinks, and what it is
                          saying in a balloon

Both repaint only while something moves. Built from public pieces only.
"""
from __future__ import annotations

import math

import pygame

from ...core import paint
from ...core.ui import Draw, component, use_app, use_theme
from ..host import speech
from .views import note_name, use_audio


# ---------------------------------------------------------------------------
# moo
# ---------------------------------------------------------------------------
def _cow(surf, t, cx, cy, s, mouth=0.0, sag=0.0, chew=0.0, blink=False, main=True) -> None:
    """One cow's head, facing us, at (cx, cy), `s` pixels to a unit."""
    white, dark = t.color("text"), t.color("bg")
    pink = t.color("accent_alt")
    cy += sag * 0.35 * s                      # a long moo hangs its head
    tilt = sag * 0.12
    # ears and horns
    for side in (-1, 1):
        ex, ey = cx + side * 1.05 * s, cy - 0.55 * s + side * tilt * s
        pygame.draw.ellipse(surf, white, (ex - 0.42 * s, ey - 0.16 * s, 0.84 * s, 0.34 * s))
        pygame.draw.ellipse(surf, pink, (ex - 0.3 * s, ey - 0.08 * s, 0.6 * s, 0.18 * s))
        hx = cx + side * 0.55 * s
        pygame.draw.polygon(surf, t.color("muted"), [(hx, cy - 0.85 * s), (hx + side * 0.18 * s, cy - 0.85 * s),
                                                    (hx + side * 0.3 * s, cy - 1.2 * s)])
    # head, with a patch
    head = pygame.Rect(0, 0, 1.5 * s, 1.75 * s)
    head.center = (cx, cy)
    pygame.draw.ellipse(surf, white, head)
    pygame.draw.ellipse(surf, dark, (cx - 0.7 * s, cy - 0.82 * s, 0.65 * s, 0.55 * s))
    # eyes: they shut while it blinks, and droop as it sags
    for side in (-1, 1):
        ex, ey = cx + side * 0.36 * s, cy - 0.2 * s + side * tilt * s
        if blink:
            pygame.draw.line(surf, dark, (ex - 0.1 * s, ey), (ex + 0.1 * s, ey), max(1, int(s * 0.05)))
        else:
            pygame.draw.circle(surf, dark, (int(ex), int(ey)), max(2, int(0.1 * s)))
            pygame.draw.circle(surf, white, (int(ex + 0.03 * s), int(ey - 0.03 * s)), max(1, int(0.03 * s)))
        # brows: worried in the middle of a long moo
        pygame.draw.line(surf, dark, (ex - 0.13 * s, ey - 0.2 * s - side * sag * 0.06 * s),
                         (ex + 0.13 * s, ey - 0.2 * s + side * sag * 0.06 * s), max(1, int(s * 0.04)))
    # muzzle, chewing sideways
    mx = cx + chew * 0.08 * s
    muzzle = pygame.Rect(0, 0, 1.25 * s, 0.75 * s + mouth * 0.12 * s)
    muzzle.center = (mx, cy + 0.6 * s)
    pygame.draw.ellipse(surf, pink, muzzle)
    for side in (-1, 1):
        pygame.draw.ellipse(surf, dark, (mx + side * 0.3 * s - 0.08 * s, cy + 0.42 * s, 0.16 * s, 0.11 * s))
    # the mouth: a line when shut, an "o" when open
    if mouth < 0.15:
        pygame.draw.line(surf, dark, (mx - 0.22 * s, cy + 0.78 * s), (mx + 0.22 * s, cy + 0.78 * s),
                         max(1, int(s * 0.04)))
    else:
        h = min(1.0, mouth) * 0.32 * s + max(0.0, mouth - 1.0) * 0.1 * s
        w = (0.22 - 0.06 * min(1.0, mouth) + 0.12 * max(0.0, mouth - 1.0)) * s
        pygame.draw.ellipse(surf, dark, (mx - w, cy + 0.78 * s - h / 2, 2 * w, max(2, h)))


def _balloon(surf, t, x, y, text, size="lg") -> None:
    font = t.font(size)
    w, h = font.size(text)
    box = pygame.Rect(0, 0, w + 14, h + 8)
    box.midbottom = (x, y)
    box.clamp_ip(surf.get_clip())
    pygame.draw.rect(surf, t.color("text"), box, border_radius=8)
    pygame.draw.polygon(surf, t.color("text"), [(x - 6, box.bottom - 1), (x + 6, box.bottom - 1), (x - 10, box.bottom + 9)])
    surf.blit(font.render(text, True, t.color("bg")), (box.x + 7, box.y + 4))


@component
def MooView(slot_key: str, height: int = 170):
    """The moo engine's herd (see the module's doc)."""
    audio, t, app = use_audio(), use_theme(), use_app()
    p = audio.params
    idx = audio.engine.slot(slot_key).index

    def state():
        r = [audio.engine.readout(idx, i) for i in range(5)]
        moving = r[4] > 0 or r[2] > 0.01
        blink = (app.frame_no // 6) % 23 == 0
        return (round(r[0], 2), round(r[1], 2), round(r[2], 2), round(r[3], 2), int(r[4]),
                int(p[f"{slot_key}.herd"].value), round(p[f"{slot_key}.pasture"].value, 2),
                round(p[f"{slot_key}.lowing"].value, 2), blink, app.frame_no if moving else 0)

    def painter(surf, rect, states) -> None:
        mouth, sag, loud, chew, keys, herd, pasture, lowing, blink, _ = state()
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("sm"), -2 * t.dim("sm"))
        # the field: the wider the pasture, the lower and further the horizon
        horizon = inner.top + int(inner.height * (0.62 - 0.22 * pasture))
        pygame.draw.line(surf, t.color("track"), (inner.left, horizon), (inner.right, horizon), 2)
        for k in range(int(4 + 14 * pasture)):
            gx = inner.left + (k * 53 + 17) % max(1, inner.width)
            gy = horizon + 6 + (k * 29) % max(1, inner.bottom - horizon - 8)
            pygame.draw.line(surf, t.color("track"), (gx, gy), (gx - 3, gy - 6), 1)
            pygame.draw.line(surf, t.color("track"), (gx, gy), (gx + 3, gy - 6), 1)
        s = inner.height * 0.36
        cx, cy = inner.centerx, inner.top + inner.height * 0.52
        # the rest of the herd, behind and smaller, further away in a bigger field
        others = [(-1.55, 0.75), (1.55, 0.75), (0.0, 0.6)][:max(0, herd - 1)]
        for k, (dx, scale) in enumerate(others):
            far = scale * (1.0 - 0.25 * pasture)
            _cow(surf, t, cx + dx * s * (1.0 + 0.3 * pasture), cy - s * (0.25 + 0.2 * pasture) * (1 if dx else 1.4),
                 s * far, mouth * (0.8 if k % 2 else 1.0), sag, -chew, blink and k == 1, False)
        _cow(surf, t, cx, cy, s, mouth, sag / max(0.01, lowing) if lowing > 0 else 0.0, chew, blink)
        if loud > 0.08 and mouth > 0.2:
            word = "M" + "O" * (2 + int(4 * min(1.0, loud * 2)))
            _balloon(surf, t, int(cx + s * 0.9), int(cy - s * 0.9), word + ("!" if keys > 1 else ""))
        paint.label(surf, f"HERD {herd}", (inner.left + 4, inner.bottom - 14, 80, 12), "xs", "muted")

    return Draw(painter, watch=state, height=height)


# ---------------------------------------------------------------------------
# the CHIMERA voice
# ---------------------------------------------------------------------------
@component
def VoiceHead(slot_key: str, height: int = 220, text: str = ""):
    """The CHIMERA voice in profile, cut open (see the module's doc). `text`
    is shown in a balloon while it speaks (Audio.tell remembers what it was
    told, so the default shows that)."""
    audio, t, app = use_audio(), use_theme(), use_app()
    if not speech.available():
        return Draw(lambda surf, rect, s: paint.label(surf, "CHIMERA is not built", rect, "md", "muted",
                                                       align="center"), height=height)
    vid = speech.voice_id(audio.engine, slot_key)

    def state():
        shapes = speech.shapes(vid, 128)
        inf = speech.info(vid)
        sig = tuple(round(v, 2) for name in ("tongue", "upper_lip", "lower_lip", "velum", "jaw")
                    for pt in shapes[name][::4] for v in pt)
        blink = (app.frame_no // 5) % 29 == 0
        return (sig, round(inf.get("pitch", 0.0), 1), round(inf.get("level", 0.0), 2), inf.get("speaking", False),
                inf.get("keys", 0), blink, audio.told.get(slot_key, "") if text == "" else text)

    def painter(surf, rect, states) -> None:
        shapes = speech.shapes(vid, 512)
        inf = speech.info(vid)
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        inner = pygame.Rect(rect).inflate(-2 * t.dim("md"), -2 * t.dim("md"))
        # the head's frame in cm: glottis at the bottom, lips at the front (right)
        x0, x1, y0, y1 = -6.6, 10.4, -3.4, 22.2
        k = min(inner.width * 0.62 / (x1 - x0), inner.height / (y1 - y0))
        ox = inner.left + 8 - x0 * k
        oy = inner.bottom - 4 + y0 * k

        def P(x, y):
            return (ox + x * k, oy - y * k)

        jaw_drop = 0.0
        lower = shapes["lower_lip"]
        if lower:
            jaw_drop = min(y for _x, y in lower)
        # the outside of the head, our own drawing around the simulated inside
        chin_y = min(2.2, jaw_drop - 1.6)
        outline = [P(-2.9, -3.3), P(-3.1, 2.5), P(-4.8, 6.5), P(-6.0, 11.0), P(-5.8, 15.5), P(-4.2, 19.2),
                   P(-1.0, 21.4), P(3.0, 21.8), P(6.4, 20.0), P(8.2, 17.2), P(7.9, 15.6), P(8.2, 14.4),
                   P(9.7, 11.9), P(8.7, 11.3), P(7.6, 11.0)]
        if shapes["upper_lip"]:
            outline += [P(x + 0.15, y) for x, y in shapes["upper_lip"][::3]]
        if lower:
            outline += [P(x + 0.15, y) for x, y in lower[::3]]
        outline += [P(7.1, chin_y + 1.3), P(6.6, chin_y), P(4.2, chin_y - 0.7), P(2.4, 0.4), P(2.3, -3.3)]
        for _ in range(3):  # round the corners off (Chaikin's corner cutting)
            outline = [outline[0]] + [q for a, b in zip(outline, outline[1:])
                                      for q in ((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]),
                                                (0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))] + [outline[-1]]
        pygame.draw.lines(surf, t.color("muted"), False, outline, 2)
        # inside: the airway's walls, then the solid parts
        for name, color, width in (("nasal", "track", 2), ("outer", "text", 2), ("inner", "muted", 1)):
            pts = [P(x, y) for x, y in shapes[name]]
            if len(pts) > 1:
                pygame.draw.lines(surf, t.color(color), False, pts, width)
        for name, color in (("tongue", "danger"), ("upper_lip", "accent"), ("lower_lip", "accent")):
            pts = [P(x, y) for x, y in shapes[name]]
            if len(pts) > 2:
                pygame.draw.polygon(surf, t.color(color), pts)
        for name in ("upper_teeth", "lower_teeth"):
            pts = [P(x, y) for x, y in shapes[name]]
            if len(pts) > 2:
                pygame.draw.polygon(surf, t.color("text"), pts)
        velum = [P(x, y) for x, y in shapes["velum"]]
        if len(velum) > 1:
            open_nose = f"{slot_key}.nasal" in audio.params and audio.params[f"{slot_key}.nasal"].value > 0.3
            pygame.draw.lines(surf, t.color("danger" if open_nose else "accent"), False, velum, 3)
        jaw = [P(x, y) for x, y in shapes["jaw"]]
        if len(jaw) > 1:
            pygame.draw.lines(surf, t.color("track"), False, jaw, 2)
        # a face: the eye blinks, the brow rises with the pitch
        pitch = inf.get("pitch", 0.0)
        lift = max(-0.5, min(1.2, math.log2(max(pitch, 20.0) / 120.0) * 0.8)) if inf.get("level", 0) > 0.02 else 0.0
        ex, ey = P(6.0, 15.4)
        if (app.frame_no // 5) % 29 == 0:
            pygame.draw.line(surf, t.color("text"), (ex - 6, ey), (ex + 6, ey), 2)
        else:
            pygame.draw.circle(surf, t.color("text"), (int(ex), int(ey)), 6)
            pygame.draw.circle(surf, t.color("bg"), (int(ex + 2), int(ey)), 3)
        bx, by = P(5.9, 16.8 + lift)
        pygame.draw.line(surf, t.color("text"), (bx - 9, by + 2), (bx + 8, by - 2 - lift * 3), 3)
        # sound leaving the lips, as loud as it is
        level = inf.get("level", 0.0)
        if shapes["upper_lip"] and level > 0.02:
            lx, ly = P(max(x for x, _y in shapes["upper_lip"]) + 0.8, (jaw_drop + 9.0) / 2)
            for r in range(1, 1 + min(4, int(level * 10) + 1)):
                pygame.draw.arc(surf, t.color("accent"), (lx - r * 7, ly - r * 8, r * 14, r * 16), -0.9, 0.9, 2)
        # what it is saying, and the note
        label_x = int(P(9.8, 0)[0]) + 10
        side = pygame.Rect(label_x, inner.top, inner.right - label_x, inner.height)
        if pitch > 0 and level > 0.02:
            n = 69 + 12 * math.log2(pitch / 440.0)
            paint.label(surf, note_name(int(round(n))), (side.x, side.bottom - 40, side.width, 30), "xl", "text")
        paint.label(surf, inf.get("body", "").upper(), (side.x, side.bottom - 54, side.width, 12), "xs", "muted")
        said = audio.told.get(slot_key, "") if text == "" else text
        if inf.get("speaking") and said:
            words = said.split()
            lines, cur = [], ""
            for w in words:
                if t.font("sm").size((cur + " " + w).strip())[0] > side.width - 16 and cur:
                    lines.append(cur)
                    cur = w
                else:
                    cur = (cur + " " + w).strip()
            lines.append(cur)
            lh = t.font("sm").get_height() + 2
            box = pygame.Rect(side.x, side.y + 8, side.width - 4, lh * len(lines[:5]) + 10)
            pygame.draw.rect(surf, t.color("text"), box, border_radius=8)
            tail = P(9.2, 10.4)
            pygame.draw.polygon(surf, t.color("text"), [(box.x + 4, box.bottom - 14), (box.x + 4, box.bottom - 2), tail])
            for i, line in enumerate(lines[:5]):
                surf.blit(t.font("sm").render(line, True, t.color("bg")), (box.x + 8, box.y + 5 + i * lh))

    return Draw(painter, watch=state, height=height)
