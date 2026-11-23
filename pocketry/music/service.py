"""The music service: a transport and step sequencer attached to an app.

    audio = Audio(app)
    ...
    music = Music(app)                         # also reachable as app.music
    bass = music.add_track("bass", slot="fm")
    lead = music.add_track("lead", slot="string")

It schedules steps on its own thread (so a slow frame never delays a
note), saves the sequence in project files, adds play, clear and MIDI clock
items to the menu and a tempo readout to the header, and records: notes
played by hand go into the armed track's steps, and control moves become
that step's parameter locks.
"""
from __future__ import annotations

import logging
import threading
import time

from .clock import Transport
from .sequencer import Sequencer

log = logging.getLogger("pocketry")


class Music:
    def __init__(self, app, bpm: float = 120.0, lookahead: float = 0.12, status="default"):
        """`status` is the header component: "default" for MusicStatus, None
        for nothing, or your own (it can use `use_music()`)."""
        from .ui import MusicStatus  # here, not at the top: music.ui imports this package

        audio = app.service("audio")
        self.app, self.audio = app, audio
        latency = getattr(audio.backend, "period", 0) or 0
        self.transport = Transport(audio.engine, bpm, latency=2 * latency)
        self.sequencer = Sequencer(audio.engine, audio.params, self.transport, lookahead)
        self.armed = None           # the track recording and the on-screen keys play
        self.recording = False
        self.follow_midi = False    # take tempo and start/stop from incoming MIDI clock
        self.send_midi = False      # send MIDI clock while playing
        self._clock_out = None
        self._midi_was_running = False
        self._run = True
        self._thread = threading.Thread(target=self._loop, name="pk-sequencer", daemon=True)

        audio.note_listeners.append(self._heard_note)
        audio.params.on_change(self._heard_control)
        app.provide("music", self)
        app.project_part("sequence", self.sequencer.to_dict, self._load)
        app.add_menu(self._menu_items)
        if status is not None:
            app.add_status(MusicStatus if status == "default" else status)
        app.on_start(self._thread.start)
        app.on_frame(self._frame)
        app.on_shutdown(self.close)

    # -- building --------------------------------------------------------------
    def add_track(self, name: str, slot: str | None = None, **kw):
        track = self.sequencer.add_track(name, slot, **kw)
        track.history = self.app.history
        if self.armed is None:
            self.arm(track)
        return track

    def arm(self, track) -> None:
        """Choose the track that records and that the on-screen keys play."""
        self.armed = track
        self.audio.note_slot = track.slot

    def next_track(self, direction: int = 1) -> None:
        tracks = self.sequencer.tracks
        if tracks:
            i = tracks.index(self.armed) if self.armed in tracks else 0
            self.arm(tracks[(i + direction) % len(tracks)])

    # -- transport -------------------------------------------------------------
    @property
    def playing(self) -> bool:
        return self.sequencer.playing

    def play(self) -> None:
        self.sequencer.play()
        self.sequencer.advance()
        if self.send_midi and self.audio.midi:
            from ..audio.midi import ClockOut
            self._clock_out = ClockOut(self.audio.midi, self.transport.bpm)
            self._clock_out.start()

    def stop(self) -> None:
        self.sequencer.stop()
        if self._clock_out:
            self._clock_out.stop()
            self._clock_out = None

    def toggle(self) -> None:
        self.stop() if self.playing else self.play()

    def set_bpm(self, bpm: float) -> None:
        self.sequencer.set_bpm(bpm)
        if self._clock_out:
            self._clock_out.bpm = self.transport.bpm

    # -- recording -------------------------------------------------------------
    def _heard_note(self, note: int, velocity: float) -> None:
        if self.recording and self.armed is not None:
            self.sequencer.record_note(self.armed, note, velocity)

    def _heard_control(self, param) -> None:
        if not (self.recording and self.armed is not None and self.playing):
            return
        if param.slot.module.id == "lfo" and param.spec.id == "target":
            return  # an LFO's target is not something a step can lock
        self.sequencer.record_lock(self.armed, param.id, param.value)

    # -- the app -----------------------------------------------------------------
    def _loop(self) -> None:
        while self._run:
            try:
                self.sequencer.advance()
            except Exception:  # a bad lock or slot must not kill the clock
                log.exception("sequencer")
            time.sleep(0.01)

    def _frame(self) -> None:
        midi = self.audio.midi
        if not (self.follow_midi and midi):
            return
        if midi.bpm and abs(midi.bpm - self.transport.bpm) > 0.5:
            self.set_bpm(midi.bpm)
        if midi.running != self._midi_was_running:
            self._midi_was_running = midi.running
            if midi.running and not self.playing:
                self.play()
            elif not midi.running and self.playing:
                self.stop()

    def _load(self, stored) -> None:
        unknown = self.sequencer.load_dict(stored or {})
        if unknown:
            log.info("project has tracks this app does not: %s", unknown)

    def _menu_items(self) -> list:
        app = self.app

        def toggle_flag(name, label):
            def flip():
                setattr(self, name, not getattr(self, name))
                app.toast(f"{label}: {'on' if getattr(self, name) else 'off'}")
                return True
            return flip

        def clear():
            if self.armed is not None:
                self.armed.clear()
                app.toast(f"Cleared {self.armed.name}")
            return True

        items = [("Stop" if self.playing else "Play", lambda: self.toggle() or True)]
        if self.armed is not None:
            items.append((f"Clear track: {self.armed.name}", clear))
        if self.audio.midi:
            items.append((f"Follow MIDI clock: {'on' if self.follow_midi else 'off'}",
                          toggle_flag("follow_midi", "Follow MIDI clock")))
            items.append((f"Send MIDI clock: {'on' if self.send_midi else 'off'}",
                          toggle_flag("send_midi", "Send MIDI clock")))
        return items

    def close(self) -> None:
        self._run = False
        if self.playing:
            self.stop()
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)
