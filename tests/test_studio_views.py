"""The tape's and the players' views, driven by buttons, every frame
compared with a full redraw: the deck's transport, track choice, winding,
loop points and lift/drop; the knobs following the selected track; the
PLAYER knob switching players and their controls; each player's picture,
repainting only while something changes; the sketch pad drawing,
stretching and erasing; and the tuner with no input.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import (Music, PlayerKnobs, PlayerView, SketchPad, TapeDeck, TapeKnobs,  # noqa: E402
                            TunerView)
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Column, Screen  # noqa: E402
from test_screens import AppCase  # noqa: E402

SR = 48000


class StudioCase(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_osc")
        self.audio.add("osc")
        self.music = Music(self.app)
        self.music.add_track("lead", "osc")

    def render(self, frames):
        buf = (C.c_float * (2 * frames))()
        self.audio.engine.render_f32(buf, frames)
        return array.array("f", bytes(buf))

    def hold(self, button, *then):
        top = self.app.top
        top.dispatch(InputEvent(button, "press"), lambda b: False)
        for b in then:
            top.dispatch(InputEvent(b, "press"), lambda x: x == button)
        top.dispatch(InputEvent(button, "release"), lambda b: False)
        self.draw()


class TapeViews(StudioCase):
    def setUp(self):
        super().setUp()
        self.tape = self.audio.add_tape("master", minutes=0.5)
        self.app.push(Screen(Column(TapeDeck(self.tape), TapeKnobs(self.tape))))
        self.draw()
        self.app.top.focus("tape:deck")

    def test_transport_and_tracks_by_buttons(self):
        p = self.audio.params
        self.press("DOWN", "DOWN")
        self.assertEqual(self.tape.selected, 2)
        self.press("SELECT")                                   # record onto track 3, rolling
        self.assertEqual((p["tape.record"].value, p["tape.rec_track"].value, p["tape.playing"].value), (1, 2, 1))
        self.audio.params.set("osc.drone", 1)
        self.render(SR // 2)
        self.draw()
        self.press("SELECT")                                   # stop recording, keep rolling
        self.assertEqual(p["tape.record"].value, 0)
        self.press("START")
        self.render(256)
        self.assertGreater(max(abs(v) for v in self.tape.read(2, 0.05, 0.45)), 0.05)
        self.assertEqual(max(abs(v) for v in self.tape.read(0)), 0.0)
        at = self.tape.position
        self.press("LEFT")
        self.render(256)
        self.draw()
        self.assertAlmostEqual(self.tape.position, max(0.0, at - 1.0), delta=0.01)

    def test_loop_points_and_lift_drop(self):
        p = self.audio.params
        self.tape.locate(0.25)
        self.render(256)
        self.press("L2")
        self.tape.locate(0.5)
        self.render(256)
        self.press("R2", "X")
        self.assertEqual((p["tape.loop_in"].value, p["tape.loop_out"].value, p["tape.loop"].value), (250, 500, 1))
        self.tape.write(0, 0.25, [0.5] * 2 * 12000)
        self.hold("Y", "A")                                    # lift the loop's stretch off track 1
        self.assertEqual(max(abs(v) for v in self.tape.read(0, 0.25, 0.5)), 0.0)
        self.press("DOWN")
        self.hold("B", "A")                                    # and drop it on track 2 at the playhead
        self.assertAlmostEqual(max(self.tape.read(1)), 0.5)
        self.draw()

    def test_knobs_follow_the_selected_track(self):
        self.press("DOWN")
        self.draw()
        labels = []

        def walk(n):
            if n.element.type == "text":
                labels.append(n.element.args[0])
            for c in n.children:
                walk(c)
        walk(self.app.top.root)
        self.assertIn("LEVEL 2", labels)
        self.assertNotIn("LEVEL 1", labels)


class PlayerViews(StudioCase):
    def setUp(self):
        super().setUp()
        self.app.push(Screen(Column(PlayerView(), PlayerKnobs())))
        self.draw()

    def turn(self, focus_id, steps=1):
        self.app.top.focus(focus_id)
        for _ in range(abs(steps)):
            self.press("RIGHT" if steps > 0 else "LEFT", held=("A",))

    def test_the_player_knob_switches_and_keeps_each(self):
        self.assertIsNone(self.music.player)
        self.turn("player:kind")
        arp = self.music.player
        self.assertEqual(arp.kind, "ARPEGGIO")
        self.turn("player:type", 2)
        self.assertEqual(arp.type, "UPDOWN")
        self.turn("player:kind", 5)
        self.assertEqual(self.music.player.kind, "TOMBOLA")
        self.turn("player:kind", -5)
        self.assertIs(self.music.player, arp)                  # the same one, as it was
        self.assertEqual(arp.type, "UPDOWN")
        self.turn("player:kind", -1)
        self.assertIsNone(self.music.player)

    def test_every_picture(self):
        for k in range(6):
            self.turn("player:kind")
            pl = self.music.player
            self.audio.note_on(60)
            self.audio.note_on(64)
            self.music.sequencer.advance(self.audio.engine.frames + SR // 2)
            for _ in range(4):
                self.render(SR // 8)
                self.draw()
            self.audio.note_off(60)
            self.audio.note_off(64)
            self.draw()
            pl.clear()

    def test_a_still_picture_costs_nothing(self):
        self.turn("player:kind", 6)                            # tombola, empty
        self.draw()
        before = self.app.top.stats.copy()
        for _ in range(5):
            self.draw()
        self.assertEqual(self.app.top.stats.get("painted", 0), before.get("painted", 0))
        self.audio.note_on(72)                                 # a ball: it moves
        self.music.sequencer.advance(self.audio.engine.frames + SR)
        self.render(SR // 2)
        self.draw()
        self.assertGreater(self.app.top.stats.get("painted", 0), before.get("painted", 0))

    def test_the_tuner_without_an_input(self):
        self.app.push(Screen(TunerView()))
        self.draw()
        self.assertIsNone(self.audio.tuner)


class SketchViews(StudioCase):
    def test_drawing_stretching_erasing(self):
        sk = self.music.choose_player("SKETCH")
        self.app.push(Screen(SketchPad()))
        self.draw()
        self.app.top.focus("sketch:pad")
        self.press("RIGHT", "RIGHT", "UP", "UP")
        top = self.app.top
        top.dispatch(InputEvent("A", "press"), lambda b: False)
        top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
        top.dispatch(InputEvent("RIGHT", "press"), lambda b: b == "A")
        top.dispatch(InputEvent("A", "release"), lambda b: False)
        self.draw()
        self.assertEqual([d[:3] for d in sk.drawn], [[0.5, 0.75, 62]])   # a sixteenth, made three long
        self.press("X")
        self.assertEqual(sk.drawn, [])


class FaceViews(AppCase):
    def render(self, frames):
        buf = (C.c_float * (2 * frames))()
        self.audio.engine.render_f32(buf, frames)

    def test_the_herd_moves_only_while_it_moos(self):
        from pocketry.audio import MooView
        self.audio.load_plugin("pk_moo")
        self.audio.add("moo", "moo", 1)
        self.audio.params.set("moo.herd", 3)
        self.app.push(Screen(MooView("moo")))
        self.draw()
        self.draw()
        before = self.app.top.stats.get("painted", 0)
        for _ in range(3):
            self.draw()
        self.assertEqual(self.app.top.stats.get("painted", 0), before)          # still: no repaints
        self.audio.engine.note_on(45, 0.9, slot=self.audio.engine.slot("moo").index)
        for _ in range(6):
            self.render(SR // 10)
            self.draw()
        self.assertGreater(self.app.top.stats.get("painted", 0), before + 3)   # mooing: it moves
        idx = self.audio.engine.slot("moo").index
        self.assertGreater(self.audio.engine.readout(idx, 0), 0.5)              # the mouth is open
        self.assertEqual(self.audio.engine.readout(idx, 4), 1.0)                # one key

    @unittest.skipUnless(__import__("pocketry.audio.host.speech", fromlist=["x"]).available(), "no CHIMERA")
    def test_the_head_follows_the_voice(self):
        from pocketry.audio import VoiceHead
        from pocketry.audio.host import speech
        self.audio.load_plugin("pk_chimera")
        self.audio.add("voice", "voice", 1)
        self.app.push(Screen(VoiceHead("voice")))
        self.render(4800)
        self.draw()
        vid = speech.voice_id(self.audio.engine, "voice")
        tongue = speech.shapes(vid)["tongue"]
        self.assertGreater(len(tongue), 10)
        self.audio.tell("voice", "Hello there.")
        moved = False
        for _ in range(12):
            self.render(SR // 20)
            self.draw()
            moved = moved or speech.shapes(vid)["tongue"] != tongue
        self.assertTrue(moved)                                                  # it talks with its mouth
        self.assertTrue(speech.info(vid)["speaking"])
        self.assertEqual(self.audio.told["voice"], "Hello there.")


if __name__ == "__main__":
    unittest.main()
