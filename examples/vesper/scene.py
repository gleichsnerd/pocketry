"""Vesper's picture: a pale moon behind cloud, a row of spires, and a wet
street that gives them back upside down. The eight spires are the eight note
buttons: their windows light while they sound, and so does the water. Fog
drifts, it rains (bending a note slants it), the moon breathes with the kick.

What never moves is drawn once and kept; a frame copies it and adds the
light, the fog and the rain, thirty times a second.
"""
from __future__ import annotations

import math
import random

import pygame

TOWERS = (("LEFT", 52), ("DOWN", 78), ("UP", 60), ("RIGHT", 96), ("Y", 88), ("B", 64), ("X", 100), ("A", 56))
GLYPHS = {"LEFT": "<", "DOWN": "v", "UP": "^", "RIGHT": ">"}
STONE, EDGE = (8, 8, 15), (92, 94, 132)


class Scene:
    def __init__(self, cold, red):
        self.cold, self.red = cold, red
        self.size = None

    def _build(self, w: int, h: int) -> None:
        """Everything that never moves, for this size."""
        self.size, self.horizon = (w, h), int(h * 0.68)
        hz = self.horizon
        rng = random.Random(13)
        sky = pygame.Surface((w, hz)).convert()
        for y in range(hz):
            u = (y / hz) ** 1.4
            pygame.draw.line(sky, (int(9 + 47 * u), int(10 + 36 * u), int(24 + 66 * u)), (0, y), (w, y))
        # the moon, with its seas, and the halo it lights the cloud with
        self.moon_at = mx, my = int(w * 0.5), int(hz * 0.3)
        self.moon_r = r = int(hz * 0.17)
        pygame.draw.circle(sky, (206, 212, 226), (mx, my), r)
        for dx, dy, s in ((-.35, -.2, .3), (.25, -.4, .2), (.1, .25, .34), (-.3, .45, .16), (.5, .15, .15)):
            pygame.draw.circle(sky, (176, 183, 202), (mx + int(dx * r), my + int(dy * r)), int(s * r))
        self.halo = []
        size = r * 7
        for k in range(8):
            g = pygame.Surface((size, size))
            for i in range(18, 0, -1):
                v = (1 - i / 19) ** 2.4 * (0.35 + 0.65 * k / 7)
                pygame.draw.circle(g, (int(62 * v), int(70 * v), int(104 * v)), (size // 2,) * 2, int(size / 2 * i / 18))
            self.halo.append(g.convert())
        # fog: two soft banks, wide enough to slide round
        self.fog = []
        for bank, (count, tone) in enumerate(((16, 15), (13, 21))):
            f = pygame.Surface((w * 2, int(hz * 0.5)))
            blob = pygame.Surface((150, 44))
            for i in range(11, 0, -1):
                v = int(tone * (1 - i / 12))
                pygame.draw.ellipse(blob, (v, v, int(v * 1.35)), (75 - i * 6.8, 22 - i * 2, i * 13.6, i * 4))
            for _ in range(count):
                x, y = rng.randrange(w), rng.randrange(max(1, f.get_height() - 44))
                for wrap in (0, w):          # the second half repeats the first, so it loops
                    f.blit(blob, (x + wrap, y), special_flags=pygame.BLEND_RGB_ADD)
                    f.blit(blob, (x + wrap - w * 2, y), special_flags=pygame.BLEND_RGB_ADD)
            self.fog.append(f.convert())
        # the spires: four either side of the moon
        self.towers = {}
        tw, gap = int(w * 0.088), int(w * 0.012)
        for i, (button, tall) in enumerate(TOWERS):
            x = gap + i * (tw + gap) if i < 4 else w - (8 - i) * (tw + gap)
            top = hz - int(tall / 100 * hz * 0.86)
            eaves = top + int(tw * (1.25 if i % 2 else 0.8))
            cx = x + tw // 2
            shape = [(x, hz), (x, eaves), (x + tw * 0.2, eaves - 4), (cx, top), (x + tw * 0.8, eaves - 4), (x + tw, eaves),
                     (x + tw, hz)]
            pygame.draw.polygon(sky, STONE, shape)
            pygame.draw.lines(sky, EDGE, False, shape[1:6], 1)
            pygame.draw.line(sky, EDGE, (cx, top), (cx, top - 7))
            if i % 2:
                pygame.draw.line(sky, EDGE, (cx - 3, top - 4), (cx + 3, top - 4))
            windows = [pygame.Rect(wx, wy, 6, 12) for wy in range(eaves + 5, hz - 30, 19)
                       for wx in (x + int(tw * 0.17), cx - 3, x + int(tw * 0.83) - 6)]
            for win in windows:
                self._window(sky, win, (44, 44, 70))
            self.towers[button] = (pygame.Rect(x, top, tw, hz - top), windows, shape)
        self.sky = sky
        # the street: the sky upside down, squeezed and nearly black
        deep = h - hz
        water = pygame.transform.flip(pygame.transform.smoothscale(sky, (w, deep)), False, True)
        water.fill((92, 92, 116), special_flags=pygame.BLEND_RGB_MULT)
        self.street = water.convert()
        self.drops = [(rng.randrange(w + 80), rng.random(), rng.uniform(0.75, 1.3)) for _ in range(46)]

    @staticmethod
    def _window(surf, r, colour) -> None:
        """A lancet: a slot with a pointed head."""
        pygame.draw.polygon(surf, colour, [(r.left, r.bottom), (r.left, r.top + 4), (r.centerx, r.top),
                                           (r.right - 1, r.top + 4), (r.right - 1, r.bottom)])

    def draw(self, surf, rect, font, now, kick, held, names, lean, sweep) -> None:
        """`now` in seconds moves the weather; `kick` 0..1; `held` buttons
        down; `names` button -> its note; `lean` and `sweep` are the sticks."""
        if self.size != rect.size:
            self._build(*rect.size)
        ox, oy, w, h, hz = rect.x, rect.y, rect.width, rect.height, self.horizon
        clip = surf.get_clip()
        surf.set_clip(rect.clip(clip))
        surf.blit(self.sky, (ox, oy))
        surf.blit(self.street, (ox, oy + hz))
        breath = 0.35 + 0.1 * math.sin(now * 0.7) + 0.4 * kick + 0.15 * sweep
        halo = self.halo[max(0, min(7, int(breath * 8)))]
        surf.blit(halo, (ox + self.moon_at[0] - halo.get_width() // 2, oy + self.moon_at[1] - halo.get_height() // 2),
                  special_flags=pygame.BLEND_RGB_ADD)
        deep = h - hz
        for button, (box, windows, shape) in self.towers.items():
            if button not in held:
                continue
            colour = self.red if box.centerx < w / 2 else self.cold
            dim = tuple(c // 5 for c in colour)
            pts = [(ox + x, oy + y) for x, y in shape]
            pygame.draw.polygon(surf, dim, pts)
            for win in windows:
                self._window(surf, win.move(ox, oy), colour)
            pygame.draw.lines(surf, colour, False, pts, 2)
            for k in range(9):        # and its light broken up on the wet street
                y = oy + hz + 3 + int(deep * k / 9)
                f = 0.8 * (1 - k / 9)
                sway = math.sin(now * 3.1 + k * 1.7) * (2 + k)
                half = box.width * (0.42 - 0.02 * k + 0.05 * math.sin(now * 2.3 + k * 2.1))
                pygame.draw.line(surf, tuple(int(c * f) for c in colour), (ox + box.centerx - half + sway, y),
                                 (ox + box.centerx + half + sway, y), 2)
        for f, speed, up in ((self.fog[0], 7, 0.5), (self.fog[1], -12, 0.36)):
            shift = int(now * speed) % w
            surf.blit(f, (ox, oy + hz - int(f.get_height() * (1 - up * 0.6))), (shift, 0, w, f.get_height()),
                      special_flags=pygame.BLEND_RGB_ADD)
        pygame.draw.line(surf, (52, 54, 80), (ox, oy + hz), (ox + w, oy + hz), 1)
        slant = 5 + lean * 26       # the rain leans with the bend
        for x, phase, speed in self.drops:
            u = (phase + now * speed) % 1.0
            px, py = ox + (x + slant * u * 4) % (w + 40) - 20, oy + u * h
            pygame.draw.line(surf, (74, 80, 108), (px, py), (px + slant * 0.5, py + 11))
        for button, (box, _w, _s) in self.towers.items():
            tag = font.render(GLYPHS.get(button, button) + " " + names.get(button, ""), True,
                              (255, 255, 255) if button in held else (164, 166, 196))
            surf.blit(tag, (ox + box.centerx - tag.get_width() // 2, oy + hz - tag.get_height() - 3))
        surf.set_clip(clip)
