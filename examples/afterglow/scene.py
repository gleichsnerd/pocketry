"""Afterglow's picture: a low sun over a city and a road. The eight towers
are the eight note buttons, lit while they sound; the road runs at the
tempo, the sun swells with the kick, and bending a note leans the road.

The sky, sun and towers are drawn once and kept; a frame copies them and
draws only the road, the lit windows and the glow, thirty times a second.
"""
from __future__ import annotations

import math
import random

import pygame

TOWERS = (("LEFT", 46), ("DOWN", 74), ("UP", 58), ("RIGHT", 90), ("Y", 82), ("B", 62), ("X", 96), ("A", 52))
GLYPHS = {"LEFT": "<", "DOWN": "v", "UP": "^", "RIGHT": ">"}
SKY = ((12, 6, 34), (58, 18, 92), (168, 38, 120), (255, 118, 104))
SUN = ((255, 226, 130), (255, 122, 104), (255, 52, 150))
ROAD = (13, 6, 30)


def _mix(stops, u):
    u = max(0.0, min(0.9999, u)) * (len(stops) - 1)
    a, b, f = stops[int(u)], stops[int(u) + 1], u % 1
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))


class Scene:
    def __init__(self, cyan, pink):
        self.cyan, self.pink = cyan, pink
        self.size = None

    def _build(self, w: int, h: int) -> None:
        """Everything that never moves, for this size."""
        self.size, self.horizon = (w, h), int(h * 0.62)
        hz = self.horizon
        self.back = back = pygame.Surface((w, h)).convert()
        for y in range(hz):
            pygame.draw.line(back, _mix(SKY, (y / hz) ** 1.5), (0, y), (w, y))
        rng = random.Random(8)
        for _ in range(60):
            x, y, v = rng.randrange(w), int(rng.random() ** 1.6 * hz * 0.7), rng.randrange(110, 240)
            back.set_at((x, y), (v, v, 255))
        self.sun_r = r = int(hz * 0.6)
        self.sun_at = cx, cy = w // 2, int(hz * 0.72)
        sun = pygame.Surface((2 * r, 2 * r), pygame.SRCALPHA)
        for y in range(2 * r):
            half = int(math.sqrt(max(0, r * r - (y - r) ** 2)))
            u = y / (2 * r)
            band = (u - 0.45) * 9
            if u > 0.45 and band % 1 > 1.0 - (0.14 + 0.42 * (u - 0.45) / 0.55):
                continue   # the dark bands, thicker lower down
            pygame.draw.line(sun, _mix(SUN, u), (r - half, y), (r + half, y))
        back.blit(sun, (cx - r, cy - r))
        self.glow = []         # the sun's halo at eight strengths
        for k in range(8):
            g = pygame.Surface((3 * r, 3 * r))
            for i in range(14, 0, -1):
                v = (1 - i / 15) ** 2 * k / 7
                pygame.draw.circle(g, (int(110 * v), int(28 * v), int(70 * v)), (int(1.5 * r),) * 2, int(1.5 * r * i / 14))
            self.glow.append(g.convert())
        # the towers: four either side of the sun
        self.towers = {}
        tw = int(w * 0.088)
        gap = int(w * 0.012)
        for i, (button, tall) in enumerate(TOWERS):
            x = gap + i * (tw + gap) if i < 4 else w - (8 - i) * (tw + gap)
            th = int(tall / 100 * hz * 0.82)
            rect = pygame.Rect(x, hz - th, tw, th)
            pygame.draw.rect(back, (17, 8, 38), rect)
            pygame.draw.rect(back, (74, 38, 120), rect, 1)
            if i % 3 == 1:
                pygame.draw.line(back, (74, 38, 120), (rect.centerx, rect.top), (rect.centerx, rect.top - 9))
            windows = [pygame.Rect(wx, wy, 5, 4) for wy in range(rect.top + 7, hz - 24, 10)
                       for wx in range(rect.left + 6, rect.right - 8, 9)]
            for win in windows:
                if rng.random() < 0.3:
                    pygame.draw.rect(back, (104, 62, 120), win)
            self.towers[button] = (rect, windows)
        pygame.draw.rect(back, ROAD, (0, hz, w, h - hz))

    def draw(self, surf, rect, font, beat, kick, held, names, lean, sweep) -> None:
        """`beat` moves the road; `kick` 0..1; `held` buttons down; `names`
        button -> its note; `lean` and `sweep` are the sticks, -1..1."""
        if self.size != rect.size:
            self._build(*rect.size)
        ox, oy, w, h, hz = rect.x, rect.y, rect.width, rect.height, self.horizon
        surf.blit(self.back, rect)
        level = min(7, int((0.25 + 0.75 * kick) * 7 * (0.7 + 0.3 * sweep)))
        r = self.sun_r
        sky = pygame.Rect(ox, oy, w, hz)
        clip = surf.get_clip()
        surf.set_clip(sky.clip(clip))
        surf.blit(self.glow[max(0, level)], (ox + self.sun_at[0] - int(1.5 * r), oy + self.sun_at[1] - int(1.5 * r)),
                  special_flags=pygame.BLEND_RGB_ADD)
        for button, (tower, windows) in self.towers.items():
            t = tower.move(ox, oy)
            lit = button in held
            colour = self.pink if tower.centerx < w / 2 else self.cyan
            if lit:
                pygame.draw.rect(surf, tuple(c // 4 for c in colour), t)
                for win in windows:
                    pygame.draw.rect(surf, colour, win.move(ox, oy))
                pygame.draw.rect(surf, colour, t, 2)
            tag = font.render(GLYPHS.get(button, button) + " " + names.get(button, ""), True,
                              (255, 255, 255) if lit else (176, 156, 216))
            surf.blit(tag, (t.centerx - tag.get_width() // 2, t.bottom - tag.get_height() - 2))
        surf.set_clip(pygame.Rect(ox, oy + hz, w, h - hz).clip(clip))
        # the road: lines to a vanishing point that leans with the bend, and rungs that come nearer
        depth = h - hz
        vx = ox + w / 2 + lean * w * 0.16
        dim = tuple(int(c * 0.62) for c in self.pink)
        for i in range(-9, 10):
            pygame.draw.line(surf, dim, (vx + i * w * 0.028, oy + hz), (ox + w / 2 + i * w * 0.17, oy + h), 1)
        for i in range(10):
            z = (i + 1 - (beat % 1.0)) / 10
            y = oy + hz + int(depth * 0.1 / max(0.1, z)) - int(depth * 0.1)
            if y < oy + h:
                f = 0.35 + 0.65 * (1 - z)
                pygame.draw.line(surf, tuple(int(c * f) for c in self.pink), (ox, y), (ox + w, y), 2 if z < 0.3 else 1)
        pygame.draw.line(surf, self.cyan, (ox, oy + hz), (ox + w, oy + hz), 2)
        surf.set_clip(clip)
