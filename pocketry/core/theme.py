"""Design tokens: colours, type, spacing, radii and component sizes.

A theme is a JSON file layered over the defaults below, so a theme only
lists what it changes. An app gets its own look by shipping `theme.json`
next to `main.py` (see themes/ for examples and docs/themes.md for the token list).

    {"name": "amber", "colors": {"accent": "#ffb000"}, "font": {"file": "fonts/Mono.ttf"}}

Two layers:
  * tokens  -- named colours, type sizes, spacing, radii, component sizes
  * styles  -- named style classes built from tokens, like a stylesheet:
               "param": {"bg": "surface", "radius": "md"}, with state
               variants such as "param:focus": {"border": "accent"}

Components never hard-code a colour or a size; they name a style class, and
a theme can change any class without touching code.
"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path

import pygame

log = logging.getLogger("pocketry")

DEFAULTS = {
    "name": "default",
    "colors": {
        "bg": "#0e0f12",          # screen background
        "surface": "#1b1d23",     # rows, panels, key caps
        "track": "#383c46",       # empty part of bars, knobs and meters
        "text": "#e0e2e6",        # primary text
        "muted": "#7c828e",       # secondary text, unselected rows
        "accent": "#ffac40",      # selection and focus
        "accent_alt": "#5cccc0",  # values, waveforms, folders
        "danger": "#f05c5c",      # clipping, recording, MIDI learn
        "on_accent": "#0e0f12",   # text drawn on top of the accent colour
    },
    "font": {
        "file": None,             # TTF/OTF path relative to the theme file; null = built-in
        "families": {},           # more faces by name ({"display": "fonts/X.ttf"}): a style picks one by "family"
        "antialias": True,
        "sizes": {"xs": 16, "sm": 18, "md": 20, "lg": 26, "xl": 64},
    },
    "space": {"xs": 2, "sm": 4, "md": 8, "lg": 16, "xl": 24},
    "radius": {"sm": 2, "md": 3, "lg": 6},
    "border": 1,                  # outline width of the selection frame
    # drawn behind everything instead of a flat `bg` (once, then kept): soft light from points ("haze"),
    # slanting streaks ("rain", their strength 0-255) and dark scanlines ("scanlines", 0-255)
    "backdrop": None,
    "size": {
        "header": 22, "footer": 18,
        "row": 26,                # menu and file rows
        "param_row": 30,          # maximum height of a parameter row
        "key": 40,                # on-screen keyboard cell
        "knob": 46,               # knob diameter
        "tab": 18,
    },
    "styles": {
        # app frame
        "screen": {"direction": "column", "bg": "bg"},
        "header": {"direction": "row", "bg": "surface", "height": "header", "padding": [0, "md"],
                   "gap": "md", "align": "center"},
        "header.name": {"color": "accent", "font": "md", "upper": True},
        "header.title": {"color": "text", "font": "md", "text_align": "center", "flex": 1},
        "header.load": {"color": "muted", "font": "sm"},
        "header.status": {"direction": "row", "gap": "md", "align": "center"},
        "body": {"direction": "column", "flex": 1, "padding": ["sm", "md"], "gap": "sm"},
        "footer": {"height": "footer", "padding": [0, "md"], "color": "muted", "font": "xs"},
        # tabs
        "tabs": {"direction": "row", "gap": "sm", "height": "tab"},
        "tab": {"flex": 1, "align": "center", "justify": "center", "underline": "track"},
        "tab:active": {"underline": "accent"},
        "tab.label": {"color": "muted", "font": "sm"},
        "tab.label:active": {"color": "text"},
        # parameter row
        "params": {"direction": "column", "flex": 1, "gap": "xs"},
        "param": {"direction": "row", "bg": "surface", "radius": "md", "padding": [0, "md"], "gap": "md",
                  "align": "center", "flex": 1, "max_height": "param_row"},
        "param:focus": {"border": "accent"},
        "param.label": {"color": "muted", "font": "md", "width": 108},
        "param.label:focus": {"color": "text"},
        "param.value": {"color": "muted", "font": "md", "width": 88, "text_align": "right"},
        "param.value:focus": {"color": "text"},
        "param.tag": {"color": "muted", "font": "xs", "width": 40},
        "param.tag.danger": {"color": "danger"},
        "bar": {"flex": 1, "height": 12},
        # knob card
        "grid": {"direction": "column", "flex": 1, "gap": "sm"},
        "grid.row": {"direction": "row", "flex": 1, "gap": "sm", "max_height": 104},
        "card": {"direction": "column", "bg": "surface", "radius": "md", "padding": "sm", "gap": "xs",
                 "align": "center", "justify": "center", "flex": 1},
        "card:focus": {"border": "accent"},
        "knob": {"width": "knob", "height": "knob"},
        "knob.label": {"color": "muted", "font": "xs"},
        "knob.label:focus": {"color": "text"},
        "knob.value": {"color": "muted", "font": "xs"},
        "knob.value:focus": {"color": "text"},
        # lists
        "list": {"direction": "row", "flex": 1, "gap": "sm"},
        "list.rows": {"direction": "column", "flex": 1, "gap": "xs"},
        "item": {"direction": "row", "bg": "surface", "radius": "md", "padding": [0, "md"], "gap": "md",
                 "align": "center", "height": "row"},
        "item:active": {"border": "accent"},
        "item.label": {"color": "muted", "font": "md", "flex": 1},
        "item.label:active": {"color": "text"},
        "item.label.folder": {"color": "accent_alt"},
        "item.right": {"color": "muted", "font": "sm"},
        # buttons and text entry
        "button": {"bg": "surface", "radius": "lg", "align": "center", "justify": "center",
                   "width": "key", "height": "key"},
        "button:focus": {"bg": "accent"},
        "button.label": {"color": "text", "font": "lg"},
        "button.label:focus": {"color": "on_accent"},
        "pad": {"bg": "surface", "radius": "md", "align": "center", "justify": "center", "flex": 1},
        "pad:active": {"bg": "accent_alt"},
        "pad:focus": {"border": "accent"},
        "pad.label": {"color": "muted", "font": "md"},
        "pad.label:focus": {"color": "text"},
        "pad.label:active": {"color": "on_accent"},
        "step": {"direction": "column", "bg": "surface", "radius": "md", "align": "center", "justify": "center",
                 "gap": "xs", "flex": 1},
        "step:active": {"bg": "accent_alt"},
        "step:focus": {"border": "accent"},
        "step.now": {"bg": "track"},
        "step.now:active": {"bg": "accent"},
        "step.label": {"color": "muted", "font": "xs"},
        "step.label:active": {"color": "on_accent"},
        "step.marks": {"direction": "row", "gap": "xs", "align": "center", "height": 4},
        "step.gate": {"bg": "on_accent", "height": 3, "radius": "sm"},
        "seq.bar": {"direction": "row", "gap": "lg", "align": "center", "padding": [0, "md"], "height": "row",
                    "bg": "surface", "radius": "md"},
        "seq.state": {"color": "accent", "font": "sm"},
        "seq.track": {"color": "text", "font": "sm", "flex": 1},
        "seq.info": {"color": "muted", "font": "sm"},
        "seq.rec": {"color": "danger", "font": "sm"},
        "strip": {"direction": "column", "bg": "surface", "radius": "md", "padding": "sm", "gap": "xs",
                  "flex": 1, "align": "stretch"},
        "strip.name": {"color": "text", "font": "sm", "text_align": "center", "upper": True},
        "strip.fader": {"flex": 1},
        "strip.fader:focus": {"border": "accent"},
        "strip.row": {"direction": "row", "gap": "xs"},
        "toggle": {"bg": "track", "radius": "sm", "align": "center", "justify": "center", "height": 18, "flex": 1},
        "toggle:active": {"bg": "accent_alt"},
        "toggle:focus": {"border": "accent"},
        "toggle.label": {"color": "muted", "font": "xs"},
        "toggle.label:active": {"color": "on_accent"},
        "mini": {"direction": "row", "gap": "xs", "align": "center", "height": 16, "radius": "sm",
                 "padding": [0, "xs"]},
        "mini:focus": {"border": "accent"},
        "mini.label": {"color": "muted", "font": "xs", "width": 26},
        "mini.value": {"color": "text", "font": "xs", "width": 34, "text_align": "right"},
        "keys": {"direction": "column", "gap": "sm", "align": "center"},
        "keys.row": {"direction": "row", "gap": "sm"},
        "field": {"direction": "row", "bg": "surface", "radius": "lg", "border": "accent",
                  "padding": ["md", "md"], "align": "center"},
        "field.text": {"color": "text", "font": "lg", "flex": 1},
        # text
        "text": {"color": "text", "font": "md"},
        "caption": {"color": "muted", "font": "xs"},
        "note": {"color": "muted", "font": "md", "text_align": "center"},
        "title": {"color": "muted", "font": "lg", "text_align": "center"},
        "hero": {"color": "accent", "font": "xl", "text_align": "center"},
        "center": {"direction": "column", "flex": 1, "gap": "lg", "justify": "center"},
    },
}

STYLE_KEYS = {"direction", "gap", "padding", "width", "height", "max_width", "max_height", "flex",
              "align", "justify", "bg", "border", "border_width", "radius", "underline",
              "color", "font", "text_align", "upper",
              "family",                 # which font face (font.families), for text
              "corners", "corner_len",  # a frame of four corner brackets: their colour and arm length
              "glow"}                   # a soft halo in this colour: round text, or inside a box's edge
COLOR_KEYS = ("bg", "border", "underline", "color", "corners", "glow")

_SECTIONS = ("colors", "font", "space", "radius", "size")  # "styles" is merged separately


class ThemeError(ValueError):
    pass


def parse_color(value, where: str = "color") -> tuple[int, int, int]:
    if isinstance(value, str):
        s = value.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            try:
                return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
            except ValueError:
                pass
    elif isinstance(value, (list, tuple)) and len(value) == 3 and all(
            isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in value):
        return tuple(value)
    raise ThemeError(f"{where}: expected '#rrggbb' or [r, g, b], got {value!r}")


def _luminance(rgb) -> float:
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


class Theme:
    def __init__(self, data: dict | None = None, base_dir=None):
        self.base_dir = Path(base_dir) if base_dir else None
        self.warnings: list[str] = []
        merged = copy.deepcopy(DEFAULTS)
        data = dict(data or {})
        style_overrides = data.pop("styles", {})
        self._merge(merged, data)
        self.name = str(merged["name"])
        self.colors = {k: parse_color(v, f"colors.{k}") for k, v in merged["colors"].items()}
        self.space = self._ints(merged, "space")
        self.radii = self._ints(merged, "radius")
        self.sizes = self._ints(merged, "size")
        self.border = self._int(merged["border"], "border", 0, 8)
        f = merged["font"]
        self.font_sizes = {k: self._int(v, f"font.sizes.{k}", 6, 200) for k, v in f["sizes"].items()}
        self.antialias = bool(f["antialias"])
        self.font_file = None
        if f["file"]:
            p = Path(f["file"])
            if not p.is_absolute() and self.base_dir:
                p = self.base_dir / p
            if p.is_file():
                self.font_file = p
            else:
                self.warnings.append(f"font file not found, using the built-in font: {p}")
        self.font_families: dict[str, Path] = {}
        fam = f.get("families") or {}
        if not isinstance(fam, dict):
            raise ThemeError("font.families: expected an object")
        for name, file in fam.items():
            p = Path(str(file))
            if not p.is_absolute() and self.base_dir:
                p = self.base_dir / p
            if p.is_file():
                self.font_families[str(name)] = p
            else:
                self.warnings.append(f"font family {name!r} not found, using the main font: {p}")
        self._fonts: dict[tuple, pygame.font.Font] = {}
        self.backdrop = self._backdrop(merged.get("backdrop"))
        self._backdrops: dict[tuple, pygame.Surface] = {}
        self.styles = merged["styles"]
        self._merge_styles(style_overrides)

    def _merge_styles(self, over) -> None:
        """Each class is merged property by property; null removes a property."""
        if not isinstance(over, dict):
            raise ThemeError("styles: expected an object")
        for cls, props in over.items():
            if not isinstance(props, dict):
                raise ThemeError(f"styles.{cls}: expected an object")
            target = self.styles.setdefault(cls, {})
            for k, v in props.items():
                if k not in STYLE_KEYS:
                    self.warnings.append(f"unknown style property ignored: styles.{cls}.{k}")
                elif v is None:
                    target.pop(k, None)
                else:
                    target[k] = v
        for cls, props in self.styles.items():
            for k in COLOR_KEYS:
                v = props.get(k)
                if isinstance(v, str) and v not in self.colors:
                    parse_color(v, f"styles.{cls}.{k} (not a colour token either)")
            f = props.get("font")
            if isinstance(f, str) and f not in self.font_sizes:
                raise ThemeError(f"styles.{cls}.font: unknown type size {f!r}")

    # -- loading -------------------------------------------------------------
    @classmethod
    def load(cls, path) -> "Theme":
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ThemeError(f"{path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ThemeError(f"{path}: a theme must be a JSON object")
        return cls(data, path.parent)

    def _merge(self, base: dict, over: dict) -> None:
        for key, value in over.items():
            if key not in base:
                self.warnings.append(f"unknown key ignored: {key}")
            elif key in _SECTIONS:
                if not isinstance(value, dict):
                    raise ThemeError(f"{key}: expected an object")
                for k, v in value.items():
                    if key == "font" and k == "sizes":
                        if not isinstance(v, dict):
                            raise ThemeError("font.sizes: expected an object")
                        base["font"]["sizes"].update(v)  # extra size names are fine
                    elif key == "colors" or k in base[key]:
                        base[key][k] = v                 # extra colour names are fine
                    else:
                        self.warnings.append(f"unknown key ignored: {key}.{k}")
            else:
                base[key] = value

    @staticmethod
    def _int(v, where: str, lo: int, hi: int) -> int:
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise ThemeError(f"{where}: expected a whole number from {lo} to {hi}, got {v!r}")
        return v

    def _ints(self, merged: dict, section: str) -> dict:
        return {k: self._int(v, f"{section}.{k}", 0, 400) for k, v in merged[section].items()}

    # -- lookups -------------------------------------------------------------
    def color(self, c) -> tuple[int, int, int]:
        """A token name, or an (r, g, b) tuple passed straight through."""
        if not isinstance(c, str):
            return c
        got = self.colors.get(c)
        return got if got is not None else parse_color(c, "color")

    def dim(self, v, default: int = 0) -> int:
        """A length: a number, or the name of a size or spacing token."""
        if v is None:
            return default
        if isinstance(v, str):
            got = self.sizes.get(v, self.space.get(v, self.radii.get(v)))
            if got is None:
                raise ThemeError(f"unknown size token {v!r}")
            return got
        return int(v)

    def sp(self, name: str) -> int:
        return self.space[name]

    def radius(self, name: str) -> int:
        return self.radii[name]

    def size(self, name: str) -> int:
        return self.sizes[name]

    def font(self, size, family: str | None = None) -> pygame.font.Font:
        px = self.font_sizes[size] if isinstance(size, str) else int(size)
        file = self.font_families.get(family) if family else None
        file = file or self.font_file
        key = (px, str(file))
        if key not in self._fonts:
            self._fonts[key] = pygame.font.Font(str(file) if file else None, px)
        return self._fonts[key]

    # -- the backdrop ------------------------------------------------------------
    def _backdrop(self, b):
        if b is None:
            return None
        if not isinstance(b, dict):
            raise ThemeError("backdrop: expected an object")
        out = {"haze": [], "rain": self._int(b.get("rain", 0), "backdrop.rain", 0, 255),
               "scanlines": self._int(b.get("scanlines", 0), "backdrop.scanlines", 0, 255)}
        for i, h in enumerate(b.get("haze") or []):
            where = f"backdrop.haze[{i}]"
            if not isinstance(h, dict):
                raise ThemeError(f"{where}: expected an object")
            col = h.get("color", "accent")
            rgb = self.colors.get(col) if isinstance(col, str) and col in self.colors else parse_color(col, where)
            out["haze"].append({"rgb": rgb, "x": float(h.get("x", 0.5)), "y": float(h.get("y", 0.0)),
                                "radius": float(h.get("radius", 0.6)),
                                "alpha": self._int(h.get("alpha", 40), f"{where}.alpha", 0, 255)})
        return out

    def backdrop_image(self, size) -> pygame.Surface | None:
        """The screen's backdrop at this size, made once and kept (None: a flat `bg`)."""
        if self.backdrop is None:
            return None
        w, h = int(size[0]), int(size[1])
        img = self._backdrops.get((w, h))
        if img is not None:
            return img
        b = self.backdrop
        img = pygame.Surface((w, h))
        img.fill(self.colors["bg"])
        span = max(w, h)
        for hz in b["haze"]:  # rings of light, faint, widest first: a soft glow from (x, y)
            glow = pygame.Surface((w, h), pygame.SRCALPHA)
            cx, cy, rad = hz["x"] * w, hz["y"] * h, hz["radius"] * span
            steps = 24
            for k in range(steps, 0, -1):
                a = int(hz["alpha"] * (1 - k / steps) ** 1.6 / 3) + 1
                pygame.draw.circle(glow, (*hz["rgb"], a), (int(cx), int(cy)), int(rad * k / steps))
            img.blit(glow, (0, 0))
        if b["rain"]:
            rain = pygame.Surface((w, h), pygame.SRCALPHA)
            tint = (*self.colors["text"], b["rain"])
            for x0 in range(-h // 4, w, 27):  # slanting streaks, a little off upright
                pygame.draw.line(rain, tint, (x0, h), (x0 + h // 4, 0))
            img.blit(rain, (0, 0))
        if b["scanlines"]:
            lines = pygame.Surface((w, h), pygame.SRCALPHA)
            for y in range(0, h, 3):
                pygame.draw.line(lines, (0, 0, 0, b["scanlines"]), (0, y), (w, y))
            img.blit(lines, (0, 0))
        img = img.convert() if pygame.display.get_init() and pygame.display.get_surface() else img
        self._backdrops[(w, h)] = img
        return img

    # -- checks for theme authors ----------------------------------------------
    def contrast(self, fg: str, bg: str) -> float:
        a, b = _luminance(self.colors[fg]), _luminance(self.colors[bg])
        hi, lo = max(a, b), min(a, b)
        return (hi + 0.05) / (lo + 0.05)

    def check(self) -> list[str]:
        """Readability problems, as plain sentences. Empty means fine."""
        out = list(self.warnings)
        for fg, bg, need in (("text", "bg", 4.5), ("text", "surface", 4.5), ("muted", "surface", 3.0),
                             ("on_accent", "accent", 4.5), ("accent", "surface", 3.0),
                             ("accent_alt", "track", 1.8)):
            ratio = self.contrast(fg, bg)
            if ratio < need:
                out.append(f"low contrast: {fg} on {bg} is {ratio:.1f}:1, aim for {need}:1 or more")
        return out


_current: Theme | None = None
generation = 0  # bumped whenever the current theme changes, so cached styles and pictures know


def current() -> Theme:
    global _current
    if _current is None:
        _current = Theme()
    return _current


def use(theme: Theme) -> Theme:
    global _current, generation
    _current = theme
    generation += 1
    for w in theme.warnings:
        log.warning("theme %s: %s", theme.name, w)
    return theme
