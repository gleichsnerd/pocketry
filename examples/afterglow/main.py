"""Afterglow -- a synthwave band that plays along with you.

START sets off drums, bass, arpeggio and pad on four Prism synths; you play
the lead. The d-pad and A B X Y are eight notes that fit every chord, left
to right. L1 and R1 held drop or raise them an octave. L2 and R2 take parts
away and bring them in, on the bar.

The sticks are the performance: left bends the note and, pushed up, shakes
it; right opens and closes every filter up and down, and leans left into a
big room or right into echoes.

SELECT turns to the SONG page (key, tempo, chords, patterns, lead sound)
and the SOUND page; MENU has projects and "Bounce" to a WAV.

    python3 examples/afterglow/main.py                    # play it
    python3 examples/afterglow/main.py --render out.wav   # hear the band without a screen
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))

import pygame  # noqa: E402

import song  # noqa: E402
import sounds  # noqa: E402
from scene import TOWERS, Scene  # noqa: E402

from pocketry.audio import Audio, Music, use_param  # noqa: E402
from pocketry.audio.sequencing.sequencer import Step  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import (Column, Draw, Grid, KnobCard, Screen, Text, component, use_app,  # noqa: E402
                              use_ref, use_state, use_theme, use_watch)

NOTE_BUTTONS = [b for b, _ in TOWERS]      # lowest note first
TRACKS = (("pad", "pad"), ("arp", "arp"), ("bass", "bass"), ("kick", "kick"), ("hats", "drums"), ("snare", "drums"))
# what plays at each level, from L2 to R2
LEVELS = (("HAZE", {"pad"}), ("GLOW", {"pad", "arp"}), ("ROLL", {"pad", "arp", "bass", "hats"}),
          ("DRIVE", {"pad", "arp", "bass", "hats", "kick"}), ("FULL", {"pad", "arp", "bass", "hats", "kick", "snare"}))
START = {"key": 9, "bpm": 96, "chords": 0, "beat": 0, "bass": 0, "arp": 0, "lead": 0, "pump": 0.6, "level": 4}
BEND = 2.0            # semitones at the left stick's edge
EARLY = 0.2           # seconds before a bar that a new level goes in: ahead of the sequencer's own lookahead


class Band:
    """The instrument and what it is playing. The screens only read it and
    call these methods."""

    def __init__(self, app):
        self.app, self.state = app, dict(START)
        self.audio = audio = Audio(app, status=None)
        audio.load_plugin("pk_prism")
        audio.load_plugin("pk_sampler")
        audio.load_plugin("pk_fx")
        audio.load_plugin("pk_hall")
        self.version = 0
        self.held: dict = {}          # button -> the note it started
        self.sticks = {"left": (0.0, 0.0), "right": (0.0, 0.0)}
        self._sent: dict = {}
        self._live_level = None       # the level sounding; state["level"] is the one asked for
        with app.history.paused():
            for slot, module, place in sounds.CHAIN:
                audio.add(module, slot, place)
            for place, name in sounds.STRIPS:
                (audio.mixer.channel if isinstance(place, int) else audio.mixer.bus)(place, name)
            audio.load_sample("kick", HERE / "samples" / "kick.wav")
            audio.load_sample("drums", HERE / "samples" / "drums.wav")
            where = json.loads((HERE / "samples" / "drums.json").read_text())
            audio.set_pads("drums", [(a, b) for _n, a, b in where])
            base = int(audio.params["drums.base"].value)
            self.pads = {name: base + i for i, (name, _a, _b) in enumerate(where)}
            audio.params.set("drums.p3_choke", 1)     # a closed hat stops an open one
            audio.params.set("drums.p4_choke", 1)
            for slot, patch in (("bass", sounds.BASS), ("arp", sounds.ARP), ("pad", sounds.PAD)):
                self._patch(slot, patch)
            for pid, value in sounds.MIX.items():
                audio.params.set(pid, value)
        self.music = music = Music(app, bpm=START["bpm"], status=None)
        for name, slot in TRACKS:
            music.add_track(name, slot=slot, length=song.STEPS * song.BARS)
        for track in music.sequencer.tracks:
            track.history = None      # the band writes the parts: nothing to undo step by step
        audio.note_slot = "lead"
        app.project_part("afterglow", lambda: dict(self.state), self._load)
        app.on_frame(self.frame)
        self.apply()

    # -- the sound ---------------------------------------------------------------
    def _patch(self, slot: str, values: dict) -> None:
        """A Prism patch: what it names, and everything else at its default."""
        p = self.audio.params
        for spec in self.audio.engine.slot(slot).module.params:
            want = values.get(spec.id, 0.5 if spec.id == "macro1" else spec.default)
            if p[f"{slot}.{spec.id}"].value != want:
                p.set(f"{slot}.{spec.id}", want)

    def _live(self, pid: str, value: float) -> None:
        """Move a control by hand on stage: heard, but not an edit to undo or save."""
        if abs(self._sent.get(pid, 1e9) - value) > 0.004:
            self._sent[pid] = value
            p = self.audio.params[pid]
            self.audio.engine.set_param(p.slot.index, p.spec.index, value)

    # -- the song ----------------------------------------------------------------
    @property
    def chords(self) -> tuple:
        return song.CHORDS[self.state["chords"]][1]

    def change(self, name: str, value) -> None:
        self.state[name] = value
        self.app.autosave.dirty = True
        self.apply(name)

    def apply(self, what: str | None = None) -> None:
        """Make the band play what the state says (one part of it, or all)."""
        s, key = self.state, self.state["key"]
        with self.app.history.paused():
            if what in (None, "bpm"):
                self.music.set_bpm(s["bpm"])
            if what in (None, "lead"):
                self.audio.engine.all_notes_off() if what else None
                self._patch("lead", sounds.LEADS[s["lead"]][1])
                self._sent.clear()
            if what in (None, "pump"):
                for strip, share in sounds.DUCKED.items():
                    self.audio.mixer.strip(strip).duck(0, share * s["pump"] * sounds.PUMP_DB, 210)
            if what in (None, "key", "chords", "beat", "bass", "arp"):
                parts = {"pad": song.pad_part(key, self.chords),
                         "arp": song.arp_part(key, self.chords, song.ARPS[s["arp"]][1]),
                         "bass": song.bass_part(key, self.chords, song.BASSES[s["bass"]][1]),
                         **song.drum_parts(song.BEATS[s["beat"]][1], self.pads)}
                seq = self.music.sequencer
                with seq._lock:
                    for name, part in parts.items():
                        steps = seq.track(name).steps
                        for i in range(len(steps)):
                            steps[i] = Step(True, list(part[i][0]), part[i][1], part[i][2]) if i in part else Step()
            if what is None or not self.music.playing:
                self._set_level(s["level"])
        self.version += 1

    def _set_level(self, level: int) -> None:
        for name, _slot in TRACKS:
            self.music.sequencer.track(name).mute = name not in LEVELS[level][1]
        self._live_level = level

    def _load(self, stored: dict) -> None:
        for k, v in START.items():
            got = stored.get(k, v)
            self.state[k] = got if isinstance(got, (int, float)) else v
        sizes = {"key": 12, "chords": len(song.CHORDS), "beat": len(song.BEATS), "bass": len(song.BASSES),
                 "arp": len(song.ARPS), "lead": len(sounds.LEADS), "level": len(LEVELS)}
        for k, n in sizes.items():
            self.state[k] = min(n - 1, max(0, int(self.state[k])))
        self.apply()

    # -- playing -----------------------------------------------------------------
    def note(self, button: str, down: bool) -> None:
        if down:
            shift = 12 * (self.app.input.held("R1") - self.app.input.held("L1"))
            note = song.lead_notes(self.state["key"])[NOTE_BUTTONS.index(button)] + shift
            self.release(button)
            self.held[button] = note
            self.audio.note_on(note, 0.85, slot="lead")
        else:
            self.release(button)

    def release(self, button: str) -> None:
        note = self.held.pop(button, None)
        if note is not None and note not in self.held.values():
            self.audio.note_off(note, slot="lead")

    def release_all(self) -> None:
        for button in list(self.held):
            self.release(button)

    def step_level(self, by: int) -> None:
        self.change("level", min(len(LEVELS) - 1, max(0, self.state["level"] + by)))

    def beat(self) -> float:
        return self.music.transport.position()

    def frame(self) -> None:
        """Every frame: the sticks, and a new level just before its bar."""
        lx, ly = self.sticks["left"] = self.app.input.stick("left")
        rx, ry = self.sticks["right"] = self.app.input.stick("right")
        bend = round(lx * BEND, 2)
        if self._sent.get("bend", 0.0) != bend:
            self._sent["bend"] = bend
            self.audio.engine.bend(bend, slot=self.audio.engine.slot("lead").index)
        self._live("lead.macro2", max(0.0, ly))
        for slot in ("lead", "arp", "bass", "pad"):
            self._live(f"{slot}.macro1", 0.5 + 0.5 * ry)
        for strip, share in (("lead_ch", 0.6), ("arp_ch", 0.5)):
            mix = sounds.MIX
            self._live(f"{strip}.send_a", min(1.0, mix[f"{strip}.send_a"] + share * max(0.0, rx)))
            self._live(f"{strip}.send_b", min(1.0, mix[f"{strip}.send_b"] + share * max(0.0, -rx)))
        want = self.state["level"]
        if want != self._live_level and self.music.playing:
            left = (4.0 - self.beat() % 4.0) * 60.0 / self.state["bpm"]
            if left < EARLY:
                self._set_level(want)


# ---- the screens ---------------------------------------------------------------------------------
@component
def Stage(band):
    """The picture, repainted at half the screen's rate."""
    app, t = use_app(), use_theme()
    scene = use_ref(lambda: Scene(t.color("live"), t.color("accent"))).current

    def watch():
        moving = band.music.playing or band.held or band.sticks["left"] != (0, 0) or band.sticks["right"] != (0, 0)
        return app.frame_no // 2 if moving else -1, band.version

    def painter(surf, rect, states) -> None:
        beat = band.beat()
        kick = 0.0
        if band.music.playing and "kick" in LEVELS[band._live_level][1]:
            kick = max(0.0, 1.0 - (beat % 1.0) * 1.6) ** 2
        names = {b: song.NOTES[n % 12] for b, n in zip(NOTE_BUTTONS, song.lead_notes(band.state["key"]))}
        scene.draw(surf, rect, t.font("xs"), beat * 2, kick, set(band.held), names,
                   band.sticks["left"][0], band.sticks["right"][1])

    return Draw(painter, watch=watch, flex=1)


@component
def ChordBar(band):
    """The four chords, the one sounding filled as it goes by, and the level."""
    t = use_theme()

    def watch():
        on = band.music.playing
        return int(band.beat() % 16 * 4) if on else -1, band.version, band._live_level

    def painter(surf, rect, states) -> None:
        on, beat = band.music.playing, band.beat() % 16
        cell = int(rect.width * 0.155)
        font, small = t.font("lg"), t.font("xs")
        for i, degree in enumerate(band.chords):
            box = pygame.Rect(rect.x + i * (cell + 6), rect.y, cell, rect.height)
            now = on and int(beat // 4) == i
            pygame.draw.rect(surf, t.color("surface"), box)
            if now:
                pygame.draw.rect(surf, t.color("lock"), (box.x, box.y, int(cell * (beat % 4 + 0.25) / 4), box.height))
            pygame.draw.rect(surf, t.color("accent" if now else "frame"), box, 2)
            label = font.render(song.chord_name(band.state["key"], degree), True, t.color("text" if now else "muted"))
            surf.blit(label, label.get_rect(center=box.center))
        x, want, live = rect.x + 4 * (cell + 6) + 8, band.state["level"], band._live_level
        label = small.render(LEVELS[want][0] + ("" if want == live else "  next bar"), True, t.color("live"))
        surf.blit(label, (x, rect.y))
        w = (rect.right - x - 4 * 4) // 5
        for i in range(5):
            bar = pygame.Rect(x + i * (w + 4), rect.bottom - 8 - i * 3, w, 6 + i * 3)
            pygame.draw.rect(surf, t.color("live") if i <= live else t.color("track"), bar)
            if i == want != live:
                pygame.draw.rect(surf, t.color("live"), bar, 1)

    return Draw(painter, watch=watch, height=42)


def _choice(band, name, table, label=None):
    """A knob that steps through a table of names."""
    now, n = band.state[name], len(table)

    def adjust(steps, fine):
        band.change(name, (now + (1 if steps > 0 else -1)) % n)
    return KnobCard(label or name, now / max(1, n - 1), table[now], focusable=True, focus_id=f"song:{name}",
                    adjust="hold", on_adjust=adjust)


@component
def SongPage(band):
    use_watch(lambda: band.version)
    s = band.state

    def bpm(steps, fine):
        band.change("bpm", min(160, max(60, s["bpm"] + steps)))

    def pump(steps, fine):
        band.change("pump", min(1.0, max(0.0, round(s["pump"] + 0.05 * steps, 2))))
    return Grid(
        _choice(band, "key", [n + " min" for n in song.NOTES]),
        KnobCard("tempo", (s["bpm"] - 60) / 100, str(s["bpm"]), focusable=True, focus_id="song:bpm", adjust="hold",
                 on_adjust=bpm),
        _choice(band, "chords", song.names(song.CHORDS)),
        _choice(band, "beat", song.names(song.BEATS)),
        _choice(band, "bass", song.names(song.BASSES)),
        _choice(band, "arp", song.names(song.ARPS)),
        _choice(band, "lead", song.names(sounds.LEADS)),
        KnobCard("pump", s["pump"], f"{s['pump'] * 100:.0f}%", focusable=True, focus_id="song:pump", adjust="hold",
                 on_adjust=pump),
        cols=4)


SOUND_KNOBS = (("lead tone", "lead.f1_cutoff"), ("lead bite", "lead.f1_reso"), ("lead width", "lead.a_detune"),
               ("lead level", "lead_ch.level"), ("arp tone", "arp.f1_cutoff"), ("arp level", "arp_ch.level"),
               ("pad tone", "pad.f1_cutoff"), ("pad level", "pad_ch.level"), ("bass tone", "bass.f1_cutoff"),
               ("bass level", "bass_ch.level"), ("drum level", "drums_ch.level"), ("echo tail", "echo.feedback"))


@component
def NamedKnob(label, pid):
    """A control under the name it has here, not the engine's."""
    h = use_param(pid)
    props = h.props("hold")
    theirs = props.pop("on_button", None)

    def on_button(ev):      # SELECT turns the page here; a knob would take it for MIDI learn
        return bool(theirs) and ev.button != "SELECT" and theirs(ev)
    return KnobCard(label, h.norm, h.text, h.bipolar, on_button=on_button, **props)


@component
def SoundPage():
    return Grid(*[NamedKnob(name, pid, key=pid) for name, pid in SOUND_KNOBS], cols=4)


PAGES = ("PLAY", "SONG", "SOUND")
HINTS = ("START band  L2/R2 parts  L1/R1 octave  SELECT page",
         "A+d-pad change   START band   SELECT page",
         "A+d-pad change   X reset   START band   SELECT page")


@component
def Main(band):
    app = use_app()
    page, set_page = use_state(0)
    use_watch(lambda: (band.state["key"], band.state["bpm"]))

    def on_button(ev) -> bool:
        if ev.button in NOTE_BUTTONS and (page == 0 or ev.button in band.held):
            if ev.kind != "repeat":
                band.note(ev.button, ev.kind == "press")
            return True
        if ev.kind != "press":
            return False
        if ev.button == "START":
            band.music.toggle()
        elif ev.button == "SELECT":
            band.release_all()
            set_page((page + 1) % len(PAGES))
        elif ev.button == "MENU":
            band.release_all()
            app.open_menu()
        elif ev.button in ("L2", "R2"):
            band.step_level(1 if ev.button == "R2" else -1)
        else:
            return False
        return True

    if page == 0:
        body = Column(Stage(band), ChordBar(band), gap="sm", flex=1)
    else:
        body = Column(SongPage(band) if page == 1 else SoundPage(), ChordBar(band), gap="sm", flex=1)
    title = f"{song.NOTES[band.state['key']]} MIN  {band.state['bpm']}" if page == 0 else PAGES[page]
    return Screen(Column(body, key=PAGES[page], flex=1), title=title, hints=HINTS[page], on_button=on_button)


def make_app():
    app = App("Afterglow", HERE)
    app.undo_buttons = {}      # Y and L1/R1 are notes here; undo stays in the menu
    return app, Band(app)


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--render":
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ["PK_AUDIO"] = "null"
        app, band = make_app()
        band.music.bounce(Path(sys.argv[2]).resolve(), bars=8)
        app.shutdown()
        print(f"wrote {sys.argv[2]}")
        return
    app, band = make_app()
    app.run(Main(band))




if __name__ == "__main__":
    main()
