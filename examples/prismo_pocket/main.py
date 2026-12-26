# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 River Gleichsner and the Prismo contributors
"""Prismo Pocket -- Prismo's Studio in your hands: a place to make sounds.

A sound is a few pages, each a living picture and four dials, and the two
sticks are the dials: left stick across and up, right stick across and up.
Push one and its dial turns, further is faster; let go and it stays.

    d-pad, A B X Y   eight notes, in key          L1 R1   the page before, the next
    L2 R2            an octave down, up           START   play for me
    SELECT           the page's other kinds: twists, filters, what moves, toys
    hold SELECT      sticks play it (bend, brightness), L1 R1 step through sounds,
                     L2 R2 change the scale, START changes what plays for you
    MENU             all the sounds, surprise me, save, key, tempo, undo

    python3 examples/prismo_pocket/main.py
"""
import logging
import math
import random
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))

import pygame  # noqa: E402

import pictures  # noqa: E402
from player import DOTS, SCALES, TOYS, TUNES, Player, tune_notes  # noqa: E402
from studio import BLEND, HUES, PAGES, PLAYER, SURPRISE, WAVE, Dial, Studio, library, percent, shares  # noqa: E402

from pocketry.audio import Audio  # noqa: E402
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.sequencing.clock import Transport  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import (Column, Draw, List, Screen, TextEntry, component, use_app, use_state,  # noqa: E402
                              use_theme, use_watch)

log = logging.getLogger("pocketry")
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
BUTTONS = ("LEFT", "DOWN", "UP", "RIGHT", "Y", "B", "X", "A")      # lowest note first
GLYPHS = {"LEFT": "<", "DOWN": "v", "UP": "^", "RIGHT": ">"}
FIRST = "Glass keys"
CORNERS = ("Dark drone", "Glass keys", "Growling bass", "Voices")
FACTORY = {"Reese": ("Bass", "Growling bass"), "Wobble": ("Bass", "Wobble"), "Glass pad": ("Pad", "Glass pad"),
           "Wide saws": ("Lead", "Wide saws"), "Pluck": ("Pluck", "Pluck"), "Comb bell": ("Keys", "Bell")}
GROUPS = ("Yours", "Bass", "Keys", "Pad", "Lead", "Pluck", "Effect")
RATE = 0.85           # how much of a dial a stick at its edge turns in a second
AHEAD = 0.1           # seconds of notes given to the engine ahead of time
BEND = 2.0


class Waves:
    """The oscillator's wave as the engine really makes it, at every place
    along the Wave dial, played on an engine of its own a line a frame."""
    ROWS = 14
    BARE = {"a_unison": 1, "a_random": 0, "a_phase": 0, "b_level": 0, "c_level": 0, "noise_level": 0, "a_octave": 0,
            "a_semi": 0, "a_fine": 0, "a_level": .8, "sub_octave": 0, "f1_type": 0, "f2_type": 0, "env_attack": .5,
            "env_sustain": 1, "env_release": 5, "glide": 0, "out_gain": 0, "drift": 0}

    def __init__(self, studio):
        import ctypes
        self.studio = studio
        self.engine = e = Engine(48000, 1024)
        e.load_plugin("pk_prism")
        self.slot = e.add("prism", "bench")
        self.set: dict = {}
        self.buf = (ctypes.c_float * 2048)()
        self.lines, self.now, self.peak = [None] * self.ROWS, None, 1e-4
        self.todo, self.like, self.version = [], None, 0

    def put(self, values: dict) -> None:
        specs = self.studio.specs
        for pid in set(values) | set(self.set):
            v = values.get(pid, specs[pid].default)
            if self.set.get(pid, specs[pid].default) != v:
                self.engine.set_param(self.slot.index, specs[pid].index, v)
        self.set = dict(values)

    def play(self, note: int, held: int, frames: int) -> list:
        """The left side of a note held for `held` of `frames` frames."""
        out, done = [], 0
        self.engine.note_on(note, 1.0, slot=self.slot.index)
        while done < frames:
            n = min(1024, frames - done, held - done if done < held else frames)
            self.engine.render_f32(self.buf, n)
            out += self.buf[0:2 * n:2]
            done += n
            if done == held:
                self.engine.note_off(note, slot=self.slot.index)
        return out

    def _turn(self, bare: dict, position: float) -> list:
        self.put({**bare, "a_position": position})
        turn, points = 48000 / 110, pictures.POINTS      # one turn of a low A, the fourth, once it has settled
        a = self.play(45, 1800, 1800 + 1024)
        out = []
        for j in range(points):
            i = turn * 3 + j / points * turn
            k, f = int(i), i % 1
            out.append(a[k] * (1 - f) + a[k + 1] * f)
        return out

    def step(self, sound: dict) -> None:
        """Bring the picture a little nearer to the sound: call every frame it shows."""
        bare = {k: v for k, v in sound.items() if not k.startswith(("mod", "fx"))}
        bare.update(self.BARE)
        at = self.studio.at(sound, "a_position")
        like = tuple(sorted((k, round(v, 3)) for k, v in bare.items()
                            if k.startswith(("a_warp", "sub_")) or k in ("a_type",)))
        if like != self.like:
            self.like, self.todo, self.peak = like, list(range(self.ROWS)), 1e-4
            self._at = None
        if getattr(self, "_at", None) != at:
            self._at = at
            self.now = self._scaled(self._turn(bare, at))
        elif self.todo:
            k = self.todo.pop(len(self.todo) // 2)
            self.lines[k] = self._scaled(self._turn(bare, k / (self.ROWS - 1)))

    def _scaled(self, w: list) -> list:
        self.version += 1
        self.peak = max(self.peak, max(abs(x) for x in w))
        return [x / self.peak for x in w]

    def loudness(self, sound: dict) -> float:
        """How loud held notes are, from silence: long enough for a slow sound to have
        come in, and three of them, since where a voice's waves start is by chance."""
        self.put(sound)
        total = 0.0
        for note in (52, 57, 64):
            self.engine.reset()
            a = self.play(note, 33600, 38400)
            total += sum(x * x for x in a[::7]) / (len(a) / 7)
        self.engine.reset()
        self.like = None
        return math.sqrt(total / 3)


class Pocket:
    """The instrument, and everything the screens show."""

    def __init__(self, app):
        self.app = app
        self.audio = audio = Audio(app, status=None)
        audio.load_plugin("pk_prism")
        audio.load_plugin("pk_fx")
        with app.history.paused():
            self.slot = audio.add("prism", "synth", 0)
            audio.mixer.channel(0, "strip")
            audio.add("limiter", "ceiling", "master")
            for pid, v in {"strip.level": 0.0, "ceiling.ceiling": -0.8}.items():
                audio.params.set(pid, v)
        audio.note_slot = "synth"
        self.studio = Studio({p.id: p for p in self.slot.module.params})
        self.sounds = [(g, n, self.studio.clean(v)) for g, n, v in library()]
        for p in audio.presets.list("prism"):
            if p.factory and p.name in FACTORY:
                self.sounds.append((*FACTORY[p.name], self.studio.clean(p.read()["values"])))
        self.waves = Waves(self.studio)
        self.sound: dict = {}
        self.name, self.group, self.edited = FIRST, "Keys", False
        self.page, self.version = WAVE, 0
        self.player = Player()
        self.key, self.octave, self.bpm = 9, 3, 112
        self.plays, self.playing = "A tune", False
        self.transport = Transport(audio.engine, self.bpm, latency=2 * (getattr(audio.backend, "period", 0) or 0))
        self.light, self.corner = (.5, .5), 0
        self.corners = [(n, self.find(n)[2]) for n in CORNERS]
        self.held: dict = {}         # button -> its note
        self.notes: list = []        # [key, when it's heard, when it's let go or None]
        self.level = 0.0
        self.swing = 0.0
        self.now = time.monotonic()
        self._turning: dict = {}     # dial -> where the stick has it, finer than what it's turned to
        self._idle = 0.0
        self._select = None          # SELECT is down: whether anything's been done with it
        self._bent = (0.0, 0.0)
        self._lock = threading.RLock()
        self._upto = 0.0
        self._run = True
        self.retune()
        self.transport.set_bpm(self.bpm)
        self.use(FIRST)
        app.history.clear()
        app.project_part("pocket", self.to_dict, self.load)
        app.on_frame(self.frame)
        self._thread = threading.Thread(target=self._loop, name="pocket-player", daemon=True)
        app.on_start(self._thread.start)
        app.on_shutdown(self.close)

    def close(self) -> None:
        self._run = False
        self.waves.engine.close()

    # -- sounds ---------------------------------------------------------------------------
    def all_sounds(self) -> list:
        """[(group, name, values or a preset)], yours first."""
        yours = [("Yours", p.name, p) for p in self.audio.presets.list("prism") if not p.factory]
        return yours + sorted(self.sounds, key=lambda s: GROUPS.index(s[0]))

    def find(self, name: str, group: str | None = None):
        return next(s for s in self.all_sounds() if s[1] == name and group in (None, s[0]))

    def values_of(self, entry) -> dict:
        v = entry[2]
        return v if isinstance(v, dict) else self.studio.clean(v.read().get("values", {}))

    def put(self, sound: dict) -> None:
        """Make this the sound: only what's different is sent."""
        specs, prm = self.studio.specs, self.audio.params
        with self.app.history.paused():
            for pid in set(sound) | set(self.sound):
                v = sound.get(pid, specs[pid].default)
                if prm[f"synth.{pid}"].value != v:
                    prm.set(f"synth.{pid}", v)
        self.sound = sound
        self.version += 1

    def become(self, sound: dict, label: str, merge=None, name=None, group=None, edited=True) -> None:
        """A change to the sound that can be undone."""
        was = (dict(self.sound), self.name, self.group, self.edited)
        to = (self.studio.clean(sound), name or self.name, group or self.group, edited)

        def go(state):
            self.put(dict(state[0]))
            _s, self.name, self.group, self.edited = state
            self._turning.clear()
        self.put(dict(to[0]))
        _s, self.name, self.group, self.edited = to
        self.app.history.record(label, lambda: go(was), lambda: go(to), merge=merge)

    def use(self, name: str, group: str | None = None) -> None:
        e = self.find(name, group)
        self._turning.clear()
        self.become(self.values_of(e), f"to {name}", name=name, group=e[0], edited=False)

    def step_sound(self, by: int) -> None:
        names = [(s[0], s[1]) for s in self.all_sounds()]
        if self.page == BLEND:                    # there, it's the corner's
            here = next((i for i, n in enumerate(names) if n[1] == self.corners[self.corner][0]), 0)
            g, n = names[(here + by) % len(names)]
            self.corners[self.corner] = (n, self.values_of(self.find(n, g)))
            self.move_light(0, 0)
            return
        here = names.index((self.group, self.name)) if (self.group, self.name) in names else 0
        self.use(*reversed(names[(here + by) % len(names)]))

    def surprise(self, seed: int | None = None) -> None:
        """A cousin of this sound: what shapes it most, moved by chance, and as loud as it was."""
        dice, s, at = random.Random(seed), self.studio, self.studio.at
        was = self.waves.loudness(self.sound)
        for _ in range(4):
            new = dict(self.sound)
            for pid, octaves, part in SURPRISE:
                spec = s.specs[pid]
                v = at(self.sound, pid) * 2 ** (dice.uniform(-1, 1) * octaves) + dice.uniform(-1, 1) * part * (spec.max - spec.min)
                new[pid] = min(spec.max, max(spec.min, v))
            loud = self.waves.loudness(new)
            if was < 1e-5 or loud > was * .05:    # near silent isn't a sound to give anyone
                if was > 1e-5:
                    new["out_gain"] = at(self.sound, "out_gain") + 20 * math.log10(was / loud)
                self._turning.clear()
                self.become(new, "surprise")
                return

    def save(self, name: str) -> None:
        p = self.audio.presets.save("synth", name)
        self.name, self.group, self.edited = p.name, "Yours", False
        self.version += 1
        self.app.toast(f"Kept {p.name}")

    # -- the dials --------------------------------------------------------------------------
    def dials(self) -> list:
        if self.page == BLEND:
            return [Dial(c[0], w, percent(w)) for c, w in zip(self.corners, shares(self.light))]
        if self.page == PLAYER:
            return [Dial(n, x, says) for (n, says), x in zip(self.player.words(), self.player.at)]
        return self.studio.dials(self.sound, self.page)

    def turn(self, i: int, x: float) -> None:
        if self.page == PLAYER:
            self.player.turn(i, x)
            self.version += 1
            self.app.autosave.dirty = True
            return
        name = self.dials()[i].name
        self.become({**self.sound, **self.studio.turn(self.sound, self.page, i, x)}, name.lower(),
                    merge=("dial", self.page, i))

    def move_light(self, dx: float, dy: float) -> None:
        self.light = (min(1.0, max(0.0, self.light[0] + dx)), min(1.0, max(0.0, self.light[1] + dy)))
        self.become(self.studio.blend([c[1] for c in self.corners], self.light), "blend", merge=("blend",), name="Blend",
                    group="Blend")

    def next_kind(self) -> None:
        if self.page == PLAYER:
            self.player.toy = TOYS[(TOYS.index(self.player.toy) + 1) % len(TOYS)]
            self.version += 1
        elif self.page == BLEND:
            self.corner = (self.corner + 1) % 4
            self.version += 1
        else:
            names, now = self.studio.kinds(self.sound, self.page)
            if names:
                k = (now + 1) % len(names) if now is not None else 0
                self.become({**self.sound, **self.studio.choose(self.sound, self.page, k)}, names[k].lower())
        self._turning.clear()

    def kind(self) -> str:
        if self.page == PLAYER:
            return f"{self.player.toy}   {SCALES[self.player.scale][0]}"
        if self.page == BLEND:
            return f"corner {self.corner + 1}"
        names, now = self.studio.kinds(self.sound, self.page)
        return names[now] if names and now is not None else ""

    def turn_page(self, by: int) -> None:
        self.page = PAGES[(PAGES.index(self.page) + by) % len(PAGES)]
        self._turning.clear()
        self.version += 1

    # -- playing ------------------------------------------------------------------------------
    def retune(self) -> None:
        with self._lock:
            self.player.tune(12 * (self.octave + 1) + self.key)
            self.version += 1

    def key_name(self, key: int) -> str:
        return f"{NOTES[key % 12]}{key // 12 - 1}"

    def note(self, button: str, down: bool) -> None:
        old = self.held.pop(button, None)
        if old is not None and old not in self.held.values():
            self.audio.note_off(old, slot="synth")
            for n in self.notes:
                if n[0] == old and n[2] is None:
                    n[2] = self.now
        if not down:
            return
        row = BUTTONS.index(button)
        key = self.player.keys[row]
        self.held[button] = key
        self.audio.note_on(key, .85, slot="synth")
        self.notes.append([key, self.now, None])
        if self.page == PLAYER and self.player.toy == DOTS and self.playing and self.plays == "Player":
            pace = (1, 2, 3, 4, 6, 8)[round(self.player.at[1] * 5) % 6]
            self.player.dots[round(self.beat() * pace) % self.player.steps()] ^= 1 << row    # played in
            self.app.autosave.dirty = True

    def let_go(self) -> None:
        for b in list(self.held):
            self.note(b, False)

    def heard(self) -> list:
        """[(key, seconds since it started, seconds it was held)] for the notes sounding or just gone."""
        return [(k, self.now - on, (self.now if off is None else min(self.now, off)) - on)
                for k, on, off in self.notes if on <= self.now]

    def beat(self) -> float:
        return self.transport.position()

    def toggle(self) -> None:
        if self.page == PLAYER and not self.playing:
            self.plays = "Player"
        self.stop() if self.playing else self.play()

    def play(self) -> None:
        with self._lock:
            self.transport.start()
            self._upto, self.playing = 0.0, True

    def stop(self) -> None:
        with self._lock:
            self.playing = False
            self.transport.stop()
            self.audio.engine.clear_events(self.slot.index)
            self.audio.engine.all_notes_off(slot=self.slot.index)
            self.notes = [n for n in self.notes if n[1] <= self.now]
            for n in self.notes:
                n[2] = min(n[2], self.now) if n[2] is not None else self.now

    def next_tune(self) -> None:
        kinds = (*TUNES, "Player")
        self.plays = kinds[(kinds.index(self.plays) + 1) % len(kinds)]
        if self.playing:
            self.stop()
            self.play()
        self.app.toast(f"Plays: {self.plays}")

    def set_bpm(self, bpm: int) -> None:
        self.bpm = min(200, max(40, bpm))
        self.transport.set_bpm(self.bpm)
        self.version += 1

    def _loop(self) -> None:
        while self._run:
            try:
                self.advance()
            except Exception:  # noqa: BLE001 -- a bad note mustn't stop the music
                log.exception("player")
            time.sleep(.01)

    def advance(self) -> None:
        """Give the engine what starts in the next moment, at its exact frames."""
        with self._lock:
            if not self.playing:
                return
            t, e = self.transport, self.audio.engine
            to = t.beat_at(e.frames + AHEAD * e.sample_rate)
            if to <= self._upto:
                return
            low = self.group == "Bass"
            notes = (self.player.each(self._upto, to) if self.plays == "Player" else tune_notes(self.plays, low, self._upto, to))
            self._upto = to
            heard, now = t.position(), time.monotonic()
            for key, at, length, vel in notes:
                e.note_on(key, vel, slot=self.slot.index, when=t.frame_at(at))
                e.note_off(key, slot=self.slot.index, when=t.frame_at(at + length))
                on = now + (at - heard) * 60 / self.bpm
                self.notes.append([key, on, on + length * 60 / self.bpm])

    # -- every frame ------------------------------------------------------------------------------
    def frame(self) -> None:
        now = time.monotonic()
        dt, self.now = min(.1, now - self.now), now
        self.level = max(min(1.0, max(self.audio.engine.peaks()) * 1.6), self.level * .88)
        self.swing = (self.swing + dt * self.studio.speed(self.sound, self.bpm)) % 1000
        tail = self.studio.at(self.sound, "env_release") / 1000 + 5
        with self._lock:
            self.notes = [n for n in self.notes if n[2] is None or now - n[2] < tail][-40:]
        sticks = (*self.app.input.stick("left"), *self.app.input.stick("right"))
        if self._select is not None:
            self._perform(sticks)
            return
        if self._bent != (0.0, 0.0):
            self._perform((0, 0, 0, 0))
        for a in (0, 2):                          # a push that's nearly straight turns only the dial it's along
            x, y = sticks[a], sticks[a + 1]
            if abs(x) < abs(y) * .45:
                sticks = sticks[:a] + (0.0, y) + sticks[a + 2:]
            elif abs(y) < abs(x) * .45:
                sticks = sticks[:a] + (x, 0.0) + sticks[a + 2:]
        if not any(sticks):
            self._idle += dt
            if self._idle > .25:
                self._turning.clear()
            return
        self._idle = 0.0
        by = [v * abs(v) * RATE * dt for v in sticks]
        if self.page == BLEND:
            self.move_light(by[0] + by[2], -(by[1] + by[3]))
            return
        for i, d in enumerate(by):
            if d:
                x = self._turning.get(i)
                x = min(1.0, max(0.0, (self.dials()[i].at if x is None else x) + d))
                self._turning[i] = x
                self.turn(i, x)

    def _perform(self, sticks) -> None:
        """SELECT held: the sticks play the sound instead of changing it."""
        lx, _ly, _rx, ry = sticks
        if lx or ry:
            self._select = True if self._select is not None else None      # used: letting go isn't a tap
        bent = (round(lx * BEND, 2), round(ry, 2))
        if bent != self._bent:
            e = self.audio.engine
            e.bend(bent[0], slot=self.slot.index)
            spec = self.studio.specs["f1_cutoff"]
            v = self.studio.at(self.sound, "f1_cutoff") * 2 ** (3 * bent[1])
            e.set_param(self.slot.index, spec.index, min(spec.max, max(spec.min, v)))
            self._bent = bent

    # -- projects ------------------------------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"sound": dict(self.sound), "name": self.name, "group": self.group, "edited": self.edited, "page": self.page,
                "player": self.player.to_dict(), "key": self.key, "octave": self.octave, "bpm": self.bpm, "plays": self.plays,
                "light": list(self.light), "corners": [[n, v] for n, v in self.corners]}

    def load(self, d: dict) -> None:
        clean = self.studio.clean
        self.name, self.group = str(d.get("name", FIRST)), str(d.get("group", "Keys"))
        self.edited = bool(d.get("edited"))
        self.sound = {}
        self.put(clean(d.get("sound") or {}))
        self.page = d.get("page") if d.get("page") in PAGES else WAVE
        self.player.load(d.get("player") or {})
        self.key, self.octave = int(d.get("key", 9)) % 12, min(6, max(0, int(d.get("octave", 3))))
        self.plays = d.get("plays") if d.get("plays") in (*TUNES, "Player") else "A tune"
        if len(d.get("corners") or ()) == 4:
            self.corners = [(str(n), clean(v)) for n, v in d["corners"]]
        light = d.get("light") or (.5, .5)
        self.light = (min(1.0, max(0.0, float(light[0]))), min(1.0, max(0.0, float(light[1]))))
        self.set_bpm(int(d.get("bpm", 112)))
        self.retune()


# ---- the screens ------------------------------------------------------------------------------------
@component
def Top(p):
    """The sound's name, and the pages."""
    t = use_theme()

    def painter(surf, r, states):
        c = HUES[p.page]
        name = t.font("lg", "light").render(p.name + (" *" if p.edited else ""), True, pictures.WHITE)
        surf.blit(name, (r.x, r.y - 2), (0, 0, int(r.w * .62), name.get_height()))
        small = t.font("xs")
        pictures.say(surf, small, f"{p.group}   {p.kind()}", (r.x, r.bottom - 8), pictures.GREY, 1)
        pictures.say(surf, t.font("md"), p.page, (r.right, r.y + 11), c, -1)
        for i, page in enumerate(PAGES):
            x = r.right - (len(PAGES) - i) * 15 + 3
            pygame.draw.line(surf, HUES[page] if page == p.page else pictures.dim(pictures.GREY, .45), (x, r.bottom - 8),
                             (x + 11, r.bottom - 8), 3 if page == p.page else 1)
    return Draw(painter, watch=lambda: p.version, height=44)


@component
def Picture(p):
    """The page's picture, thirty times a second while there's anything to see."""
    app, t = use_app(), use_theme()

    def watch():
        if p.page == WAVE:
            p.waves.step(p.sound)
        live = p.playing or p.held or p.level > .004 or p.page in ("Motion", "Space") or bool(p.waves.todo)
        return app.frame_no // 2 if live else -1, p.version, p.waves.version

    def painter(surf, r, states):
        clip = surf.get_clip()
        surf.set_clip(r.clip(clip))
        pictures.draw(p, surf, r, t.font("xs"))
        surf.set_clip(clip)
    return Draw(painter, watch=watch, flex=1)


@component
def Dials(p):
    """The four dials, each with the stick direction that turns it."""
    t = use_theme()

    def watch():
        return p.page, p.version, p._select is not None, tuple(sorted(p._turning))

    def painter(surf, r, states):
        c, w, small = HUES[p.page], r.w / 4, t.font("xs")
        for i, d in enumerate(p.dials()):
            x, wide, on = r.x + i * w, w - 12, i in p._turning
            pictures.say(surf, t.font("sm"), d.name, (x, r.y + 8), pictures.WHITE if on else (190, 196, 212), 1)
            pictures.say(surf, small, d.says, (x, r.y + 23), c if on else pictures.GREY, 1)
            pictures.say(surf, small, "LR"[i // 2] + "\u2192\u2191"[i % 2], (x + wide, r.y + 8), pictures.dim(pictures.GREY, .7), -1)
            y = r.y + 35
            pygame.draw.line(surf, (38, 42, 56), (x, y), (x + wide, y))
            a, b = sorted((x + wide * (.5 if d.middle else 0), x + wide * d.at))
            pygame.draw.line(surf, pictures.dim(c, .35), (a, y), (b, y), 5 if on else 3)
            pygame.draw.line(surf, c, (a, y), (b, y), 1)
            pygame.draw.line(surf, pictures.WHITE, (x + wide * d.at, y - 5), (x + wide * d.at, y + 5), 2)
    return Draw(painter, watch=watch, height=44)


@component
def Keys(p):
    """The eight notes the buttons play, and what's playing by itself."""
    t = use_theme()

    def sounding():
        return tuple(sorted({k for k, age, held in p.heard() if age <= held + .06}))

    def watch():
        return p.version, sounding(), p.playing, p.plays, tuple(p.held)

    def painter(surf, r, states):
        c, small = HUES[p.page], t.font("xs")
        on, w = sounding(), (r.w - 92) / 8
        for i, b in enumerate(BUTTONS):
            key, box = p.player.keys[i], pygame.Rect(r.x + i * w + (4 if i > 3 else 0), r.y + 2, w - 4, r.h - 4)
            lit = key in on
            if lit:
                pygame.draw.rect(surf, pictures.dim(c, .3), box)
            pygame.draw.rect(surf, c if lit else (44, 48, 64), box, 1)
            pictures.say(surf, t.font("sm"), GLYPHS.get(b, b), (box.centerx, box.y + 10), pictures.WHITE if lit else (190, 196, 212))
            pictures.say(surf, small, p.key_name(key), (box.centerx, box.bottom - 8), c if lit else pictures.GREY)
        x, y = r.right - 78, r.y + 12
        if p.playing:
            pygame.draw.rect(surf, c, (x, y - 5, 10, 10))
        else:
            pygame.draw.polygon(surf, pictures.GREY, [(x, y - 6), (x + 10, y), (x, y + 6)])
        pictures.say(surf, t.font("sm"), p.plays, (x + 16, y), c if p.playing else (190, 196, 212), 1)
        pictures.say(surf, small, f"{NOTES[p.key]} {SCALES[p.player.scale][0].lower()} {p.bpm}", (x, r.bottom - 10), pictures.GREY, 1)
    return Draw(painter, watch=watch, height=40)


@component
def Sounds(p):
    """Every sound, heard as you come to it. A keeps it, B goes back."""
    app = use_app()
    rows = p.all_sounds()
    here = next((i for i, s in enumerate(rows) if (s[0], s[1]) == (p.group, p.name)), 0)
    at, set_at = use_state(here)
    before, _ = use_state(lambda: (dict(p.sound), p.name, p.group, p.edited))

    def hear(i):
        set_at(i)
        g, n, _v = rows[i]
        p._turning.clear()
        p.put(dict(p.values_of(rows[i])))
        p.name, p.group, p.edited = n, g, False
        if not p.playing:
            p.audio.engine.all_notes_off(slot=p.slot.index)
            key = p.player.keys[0] - (12 if g == "Bass" else 0)
            p.audio.note_on(key, .85, slot="synth")
            p.audio.note_off(key, slot="synth") if g == "Pluck" else p.audio.engine.note_off(
                key, slot=p.slot.index, when=p.audio.engine.frames + int(.7 * p.audio.sample_rate))

    def done(keep: bool):
        now = (dict(p.sound), p.name, p.group, p.edited)
        p.put(dict(before[0]))
        _s, p.name, p.group, p.edited = before
        if keep:
            p.become(now[0], f"to {now[1]}", name=now[1], group=now[2], edited=now[3])
        app.pop()

    def on_button(ev):
        if ev.kind == "release":
            return False
        if ev.button in ("L1", "R1", "LEFT", "RIGHT"):          # the kind before, or the next
            by = 1 if ev.button in ("R1", "RIGHT") else -1
            starts = [i for i, s in enumerate(rows) if i == 0 or rows[i - 1][0] != s[0]]
            k = max(j for j, i in enumerate(starts) if i <= at)
            hear(starts[(k + by) % len(starts)])
        elif ev.button in ("B", "MENU", "SELECT") and ev.kind == "press":
            done(False)
        elif ev.button == "START" and ev.kind == "press":
            p.toggle()
        elif ev.button == "X" and ev.kind == "press" and rows[at][0] == "Yours":
            p.audio.presets.delete(rows[at][2])
            app.toast(f"{rows[at][1]} is in the trash")
            done(False)
        else:
            return False
        return True
    return Screen(List([(n, g) for g, n, _v in rows], index=at, on_change=hear, on_select=lambda i: done(True)),
                  title=f"{len(rows)} sounds", hints="A keep it   B go back   left right kind   START play   X delete yours",
                  on_button=on_button)


@component
def Settings(p):
    """MENU: what isn't on a page. Left and right change a line, A does it."""
    app = use_app()
    use_watch(lambda: (p.version, p.plays, app.history.undo_label, app.history.redo_label))
    at, set_at = use_state(0)

    def key(by):
        p.key = (p.key + by) % 12
        p.retune()

    def scale(by):
        p.player.scale = (p.player.scale + by) % len(SCALES)
        p.retune()

    def surprise():
        p.surprise()
        app.pop()

    def keep():
        name = p.name if p.group == "Yours" or p.edited and p.group == "Blend" else f"{p.name} 2"
        app.push(TextEntry("Save this sound", name, p.save))
    rows = [("All the sounds", "", lambda: app.push(Sounds(p)), None), ("Surprise me", "", surprise, None),
            ("Save this sound", "", keep, None),
            ("Undo", app.history.undo_label or "nothing", app.undo, None), ("Redo", app.history.redo_label or "nothing", app.redo, None),
            ("Key", NOTES[p.key], lambda: key(1), key), ("Scale", SCALES[p.player.scale][0], lambda: scale(1), scale),
            ("Tempo", str(p.bpm), lambda: p.set_bpm(p.bpm + 1), lambda by: p.set_bpm(p.bpm + 2 * by)),
            ("Plays for me", p.plays, p.next_tune, lambda by: p.next_tune()),
            ("Songs, MIDI, recording", "", app.open_menu, None), ("Quit", "", app.quit, None)]

    def on_button(ev):
        if ev.kind == "release":
            return False
        if ev.button in ("LEFT", "RIGHT") and rows[at][3]:
            rows[at][3](1 if ev.button == "RIGHT" else -1)
        elif ev.button in ("B", "MENU") and ev.kind == "press":
            app.pop()
        elif ev.button == "START" and ev.kind == "press":
            p.toggle()
        else:
            return False
        return True
    return Screen(List([(r[0], r[1]) for r in rows], index=at, on_change=set_at, on_select=lambda i: rows[i][2]()),
                  title=p.name, hints="A choose   left right change   B back", on_button=on_button)


@component
def Main(p):
    app = use_app()

    def on_button(ev) -> bool:
        b, down = ev.button, ev.kind == "press"
        if b == "SELECT":
            if down:
                p._select = False
            elif ev.kind == "release" and p._select is not None:
                used, p._select = p._select, None
                if not used:
                    p.next_kind()
            p.version += 1
            return True
        if b in BUTTONS:
            if ev.kind != "repeat":
                p.note(b, down)
            return True
        if not down:
            return False
        with_select = p._select is not None
        if with_select:
            p._select = True
        if b in ("L1", "R1"):
            (p.step_sound if with_select else p.turn_page)(1 if b == "R1" else -1)
        elif b in ("L2", "R2"):
            by = 1 if b == "R2" else -1
            if with_select:
                p.player.scale = (p.player.scale + by) % len(SCALES)
            else:
                p.octave = min(6, max(0, p.octave + by))
            p.retune()
        elif b == "START":
            p.next_tune() if with_select else p.toggle()
        elif b == "MENU":
            p.let_go()
            p._select = None
            app.push(Settings(p))
        else:
            return False
        return True
    return Column(Column(Top(p), Picture(p), Dials(p), Keys(p), padding=[8, 10], gap="sm", flex=1), style="screen",
                  width=512, height=384, on_button=on_button)


def make_app():
    app = App("Prismo Pocket", HERE)
    app.undo_buttons = {}      # Y and L1/R1 are for playing here; undo is in the menu
    return app, Pocket(app)


def main() -> None:
    app, pocket = make_app()
    app.run(Main(pocket))


if __name__ == "__main__":
    main()
