"""Sample packs: a folder of loops, one-shots, MIDI and textures, read for
what their names say.

    pack = Pack.scan("~/packs/Night Bundle")
    for item in pack.query(kind="loop", role="chord", key="Am"):
        print(item.name, item.bpm, item.key, item.midi)
    pack.starters            # song starters: stems (and MIDI) that belong together

Packs name their files the same few ways: "Chord Loop Am 90bpm.wav",
"BASS_120_F#min_02.wav", "Keys OneShot C3.wav", with folders saying the rest
("Loops/Bass", "One Shots", "MIDI", "Textures", "Song Starters/<name>").
Pocketry reads:

  bpm   a number from 50 to 220 marked as such ("90bpm", "90 BPM"), or a
        bare one when the name also has a key or the folder says loops
  key   a note and its kind: "Am", "A min", "C#maj", "Eb", "F#m", "Bbminor"
        (minor keys are written with a lowercase "m": "Am")
  role  chord, pad, bass, lead, arp, pluck, keys, guitar, drums, perc,
        vocal, fx, texture, by words in the name or the folders
  kind  loop, oneshot, midi, texture, starter (a stem of a song starter),
        preset (files for other instruments: listed, not played)

A loop is paired with the MIDI file of the same name (anywhere in the pack,
"MIDI" words and case aside), and the MIDI with it. Nothing is guessed from
the sound; a name that says nothing leaves the field empty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .samples import EXTENSIONS

MIDI_EXT = (".mid", ".midi")
PRESET_EXT = (".serumpreset", ".fxp", ".fxb", ".vstpreset", ".nmsv", ".vital", ".h2p", ".adg", ".nki")

ROLES = {
    "chord": ("chord", "chords", "progression", "prog"),
    "pad": ("pad", "pads", "strings", "string"),
    "bass": ("bass", "sub", "808", "bassline", "reese"),
    "lead": ("lead", "leads", "melody", "melodies", "hook", "topline"),
    "arp": ("arp", "arps", "arpeggio", "sequence", "seq"),
    "pluck": ("pluck", "plucks", "bell", "bells", "mallet"),
    "keys": ("keys", "key", "piano", "rhodes", "ep", "organ", "synth"),
    "guitar": ("guitar", "gtr", "guitars"),
    "drums": ("drum", "drums", "beat", "beats", "break", "breaks", "groove", "kit", "full"),
    "perc": ("perc", "percussion", "kick", "snare", "hat", "hats", "hihat", "clap", "cymbal", "ride", "tom", "shaker",
             "rim", "top", "tops"),
    "vocal": ("vocal", "vocals", "vox", "voice", "chop", "chops", "choir"),
    "fx": ("fx", "sfx", "riser", "risers", "impact", "impacts", "sweep", "downlifter", "uplifter", "transition", "hit"),
    "texture": ("texture", "textures", "atmos", "atmosphere", "ambience", "ambient", "foley", "noise", "drone",
                "field"),
}
_ROLE_OF = {w: r for r, words in ROLES.items() for w in words}
KIND_WORDS = {
    "oneshot": ("oneshot", "oneshots", "one-shot", "one-shots", "shot", "shots", "hits", "single"),
    "loop": ("loop", "loops"),
    "texture": ("texture", "textures", "atmos", "atmospheres", "ambience"),
    "starter": ("songstarter", "songstarters", "starter", "starters", "stems", "construction", "kits"),
    "midi": ("midi",),
}
_KIND_OF = {w: k for k, words in KIND_WORDS.items() for w in words}
NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

_BPM_MARKED = re.compile(r"(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*-?\s*bpm\b", re.I)
_BPM_BARE = re.compile(r"(?<![\d.#a-z])(\d{2,3})(?![\d.]|\s*(?:hz|k|%|st|ms|s\b))", re.I)
_KEY = re.compile(r"(?<![a-z0-9])([a-g])\s*((?-i:#|♯|b|♭)|sharp|flat)?\s*"  # a flat is a small "b": "DB" is a label
                  r"(major|minor|maj|min|m(?![a-z])|(?=[\s_\-.()\[\]]|$))(?![a-z])", re.I)


def _tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[\s_\-.()\[\]&+,]+", s.lower()) if t]


def parse_bpm(text: str, loose: bool = False) -> float | None:
    """The tempo a name says: "90bpm", "90 BPM"; with `loose`, a bare 50-220 too."""
    m = _BPM_MARKED.search(text)
    if m and 40 <= float(m.group(1)) <= 300:
        return float(m.group(1))
    if loose:
        for m in _BPM_BARE.finditer(text):
            v = float(m.group(1))
            if 50 <= v <= 220:
                return v
    return None


def parse_key(text: str) -> str | None:
    """The key a name says, as "A", "Am", "C#", "F#m" (sharps), or None.
    A lone capital letter counts only when it stands apart ("Loop C 90"),
    so words aren't mistaken for keys."""
    for m in _KEY.finditer(text):
        letter, acc, kind = m.group(1), (m.group(2) or "").lower(), (m.group(3) or "")
        if not kind and not acc and not letter.isupper():
            continue  # a lowercase letter alone is a word, not a key
        pc = NOTE[letter.lower()] + (1 if acc in ("#", "♯", "sharp") else -1 if acc in ("b", "♭", "flat") else 0)
        minor = kind.lower() in ("m", "min", "minor") and not (kind == "M")
        return SHARP_NAMES[pc % 12] + ("m" if minor else "")
    return None


def key_fits(key: str | None, song_key: str | None) -> bool:
    """Whether a loop in `key` sits in `song_key`: the same key or its relative major or minor."""
    if not key or not song_key:
        return True

    def pc(k):
        name = k[:-1] if k.endswith("m") else k
        return SHARP_NAMES.index(name), k.endswith("m")
    a, b = pc(key), pc(song_key)
    if a == b:
        return True
    major, minor = (a, b) if not a[1] else (b, a)
    return major[1] is False and minor[1] is True and (major[0] - minor[0]) % 12 == 3


@dataclass
class PackItem:
    path: Path
    kind: str                       # loop, oneshot, midi, texture, starter, preset
    name: str
    folder: str = ""                # inside the pack
    bpm: float | None = None
    key: str | None = None
    role: str | None = None
    midi: Path | None = None        # a loop's MIDI, or a MIDI file's loop
    starter: str | None = None      # the song starter it belongs to

    @property
    def detail(self) -> str:
        bits = [f"{self.bpm:g} bpm" if self.bpm else "", self.key or "", self.role or "", "MIDI" if self.midi else ""]
        return "  ".join(b for b in bits if b)


@dataclass
class Pack:
    root: Path
    items: list = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.root.name

    @classmethod
    def scan(cls, folder) -> Pack:
        root = Path(folder).expanduser()
        items = []
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.name.startswith("."):
                continue
            ext = p.suffix.lower()
            if ext not in EXTENSIONS and ext not in MIDI_EXT and ext not in PRESET_EXT:
                continue
            items.append(read_item(root, p))
        pack = cls(root, items)
        pack._pair()
        return pack

    def _pair(self) -> None:
        def norm(p: Path) -> str:
            return " ".join(t for t in _tokens(p.stem) if t not in ("midi", "mid"))
        midis = {}
        for it in self.items:
            if it.kind == "midi":
                midis.setdefault(norm(it.path), it)
        for it in self.items:
            if it.kind in ("loop", "starter") and (m := midis.get(norm(it.path))):
                it.midi = m.path
                m.midi = m.midi or it.path
        for m in midis.values():  # a song starter's MIDI is one of its parts
            if m.starter is None and m.midi is not None:
                m.starter = next((i.starter for i in self.items if i.path == m.midi), None)

    def query(self, kind: str | None = None, role: str | None = None, key: str | None = None, text: str = "",
              fits: str | None = None) -> list:
        """Items by kind, role, key (exactly), words in the name, or `fits`
        (a song key the item's key sits in)."""
        words = _tokens(text)
        out = []
        for it in self.items:
            if kind and it.kind != kind:
                continue
            if role and it.role != role:
                continue
            if key and it.key != key:
                continue
            if fits and not key_fits(it.key, fits):
                continue
            hay = (it.name + " " + it.folder).lower()
            if any(w not in hay for w in words):
                continue
            out.append(it)
        return out

    @property
    def starters(self) -> dict:
        """Song starters: their name and their parts (stems and MIDI)."""
        out: dict = {}
        for it in self.items:
            if it.starter:
                out.setdefault(it.starter, []).append(it)
        return out

    def roles(self) -> list[str]:
        return sorted({it.role for it in self.items if it.role})


def read_item(root: Path, path: Path) -> PackItem:
    rel = path.relative_to(root)
    folders = [f for f in rel.parts[:-1]]
    folder_words = [t for f in folders for t in _tokens(f)]
    name_words = _tokens(path.stem)
    ext = path.suffix.lower()
    kind = None
    if ext in MIDI_EXT:
        kind = "midi"
    elif ext in PRESET_EXT:
        kind = "preset"
    else:
        for w in name_words + folder_words[::-1]:  # the name first, then the nearest folder
            k = _KIND_OF.get(w)
            if k and k != "midi":
                kind = k
                break
    starter = None
    for i, f in enumerate(folders):  # a song starter: the folder under one named for them
        if any(_KIND_OF.get(t) == "starter" for t in _tokens(f)) and i + 1 < len(folders):
            starter = folders[i + 1]
            break
    if starter and kind in (None, "loop", "starter"):
        kind = "starter"
    role = next((_ROLE_OF[w] for w in name_words if w in _ROLE_OF), None) or \
        next((_ROLE_OF[w] for w in folder_words[::-1] if w in _ROLE_OF), None)
    looped = kind in ("loop", "starter") or "loop" in folder_words
    context = path.stem + " " + (starter or "")
    bpm = parse_bpm(context) or parse_bpm(" ".join(folders))
    key = parse_key(path.stem) or (parse_key(starter) if starter else None)
    if bpm is None and (key or looped):
        bpm = parse_bpm(path.stem, loose=True) or (parse_bpm(starter, loose=True) if starter else None)
    if kind is None:
        kind = "texture" if role == "texture" else "loop" if bpm else "oneshot"
    if kind == "oneshot" and role is None and "texture" in folder_words:
        kind = "texture"
    return PackItem(path, kind, path.stem, "/".join(folders), bpm, key, role, starter=starter)
