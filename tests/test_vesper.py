"""Vesper (examples/vesper) and what it brought to core: known devices
and analog sticks. The parts the band plays, levels changing on the bar, the
sticks moving the sound without becoming edits, notes let go whatever
happens, projects, and a clean, audible mix.
python3 -m unittest discover -s tests -v
"""
import array
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PK_AUDIO", "null")
HERE = Path(__file__).resolve().parent
APP = HERE.parent / "examples" / "vesper"
sys.path.insert(0, str(HERE.parent))

import pygame  # noqa: E402

from pocketry.core import devices  # noqa: E402
from pocketry.core.input import Input, InputEvent  # noqa: E402

sys.path.insert(0, str(APP))
import song  # noqa: E402
import sounds  # noqa: E402
import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("vesper_main", APP / "main.py")
vesper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vesper)
sys.path.remove(str(APP))
BRICK = "TRIMUI Brick Pro Controller"


class FakeStick:
    def get_name(self):
        return BRICK


def brick_input(path=None):
    with mock.patch("pygame.joystick.get_count", return_value=1), \
            mock.patch("pygame.joystick.Joystick", return_value=FakeStick()):
        return Input(path)


def axis(n, v):
    return pygame.event.Event(pygame.JOYAXISMOTION, axis=n, value=v)


class Devices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.display.init()
        pygame.joystick.init()

    def test_a_known_handheld_needs_no_setup(self):
        inp = brick_input()
        self.assertTrue(inp.mapped)
        got = inp.poll([pygame.event.Event(pygame.JOYBUTTONDOWN, button=6)], 0.0)
        self.assertEqual(got, [InputEvent("A", "press")])
        self.assertIsNone(devices.known(["Some other pad"]))

    def test_saved_buttons_win_and_the_sticks_stay(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "buttons.json"
            p.write_text('{"buttons": {"6": "B"}, "hat": true, "axes": {}}')
            inp = brick_input(p)
            self.assertEqual(inp.joymap["buttons"], {"6": "B"})
            inp.poll([axis(0, 1.0)], 0.0)
            self.assertEqual(inp.stick("left"), (1.0, 0.0))

    def test_sticks(self):
        inp = brick_input()
        self.assertEqual(inp.stick("left"), (0.0, 0.0))
        inp.poll([axis(0, 0.1), axis(1, 0.08)], 0.0)
        self.assertEqual(inp.stick("left"), (0.0, 0.0))        # the dead zone
        inp.poll([axis(3, -1.0), axis(2, 0.0)], 0.0)
        self.assertEqual(inp.stick("right"), (0.0, 1.0))       # pushed up is positive
        inp.poll([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_h, mod=0)], 0.0)
        self.assertGreater(inp.stick("left")[0], 0.9)          # keys stand in on a desktop
        self.assertEqual(inp.stick("middle"), (0.0, 0.0))


class Song(unittest.TestCase):
    def test_tables(self):
        for name, pattern in song.BASSES + song.ARPS:
            self.assertEqual(len(pattern), song.STEPS, name)
        for name, beat in song.BEATS:
            self.assertEqual({len(p) for p in beat.values()}, {song.STEPS}, name)
        for name, chords in song.CHORDS:
            self.assertEqual(len(chords), song.BARS, name)

    def test_everything_is_in_key(self):
        for key in range(12):
            scale = {(key + n) % 12 for n in song.MINOR}
            for _n, chords in song.CHORDS:
                parts = [song.pad_part(key, chords)] + [song.arp_part(key, chords, a) for _x, a in song.ARPS] + \
                        [song.bass_part(key, chords, b) for _x, b in song.BASSES]
                for part in parts:
                    self.assertLessEqual({n % 12 for notes, _v, _g in part.values() for n in notes}, scale)
            lead = song.lead_notes(key)
            self.assertLessEqual({n % 12 for n in lead}, scale)
            self.assertEqual(lead, sorted(set(lead)))
            self.assertTrue(55 <= lead[0] <= 69)

    def test_chords(self):
        self.assertEqual([song.chord_name(9, d) for d in (0, 5, 3, 4)], ["Am", "F", "Dm", "Em"])
        self.assertEqual(len(song.pad_part(9, (5, 4, 0, 0))), 3)   # a repeated chord is held


class Band(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        with mock.patch.object(vesper.App, "__init__", autospec=True, side_effect=self._init(vesper.App.__init__)):
            self.app, self.band = vesper.make_app()

    def _init(self, real):
        def init(app, name, app_dir, **kw):
            real(app, name, app_dir, **kw)
            app.user_dir = Path(self.dir.name)
            app.projects_dir = Path(self.dir.name)
        return init

    def tearDown(self):
        self.app.shutdown()
        self.dir.cleanup()
        pygame.display.init()     # shutdown closed these; the tests after ours expect them
        pygame.font.init()

    def mutes(self):
        return {t.name for t in self.band.music.sequencer.tracks if not t.mute}

    def test_levels_change_on_the_bar(self):
        band = self.band
        self.assertEqual(self.mutes(), vesper.LEVELS[4][1])
        with mock.patch.object(type(band.music), "playing", True), \
                mock.patch.object(band, "beat", return_value=1.0) as beat:
            band.step_level(-1)
            band.frame()
            self.assertEqual(self.mutes(), vesper.LEVELS[4][1])   # mid-bar: not yet
            beat.return_value = 3.9
            band.frame()
            self.assertEqual(self.mutes(), vesper.LEVELS[3][1])

    def test_sticks_play_but_do_not_edit(self):
        band, app = self.band, self.app
        app.history.clear()
        before = band.audio.params["lead.macro1"].value
        with mock.patch.object(app.input, "stick", side_effect=lambda n: (1.0, 1.0)):
            band.frame()
        slot = band.audio.engine.slot("lead")
        p = band.audio.params["lead.macro1"]
        self.assertAlmostEqual(band.audio.engine.get_param(slot.index, p.spec.index), 1.0, places=2)
        self.assertEqual(p.value, before)
        self.assertFalse(app.history.can_undo)

    def test_a_held_note_survives_a_key_change(self):
        band = self.band
        band.note("A", True)
        first = band.held["A"]
        band.change("key", 2)
        with mock.patch.object(band.audio, "note_off") as off:
            band.note("A", False)
        off.assert_called_once_with(first, slot="lead")
        self.assertFalse(band.held)

    def test_every_choice_plays(self):
        band = self.band
        for name, n in (("chords", len(song.CHORDS)), ("beat", len(song.BEATS)), ("bass", len(song.BASSES)),
                        ("arp", len(song.ARPS)), ("lead", len(sounds.LEADS)), ("key", 12)):
            for i in range(n):
                band.change(name, i)

    def test_project(self):
        self.band.change("key", 4)
        self.band.change("lead", 3)
        self.band.change("bpm", 110)
        path = self.app.save("night")
        for k, v in (("key", 0), ("lead", 0), ("bpm", 80)):
            self.band.change(k, v)
        self.app.load(path)
        self.assertEqual([self.band.state[k] for k in ("key", "lead", "bpm")], [4, 3, 110])
        self.band._load({"key": 99, "lead": "x"})      # a damaged project
        self.assertEqual((self.band.state["key"], self.band.state["lead"]), (11, 0))

    def test_mix(self):
        out = self.band.music.bounce(Path(self.dir.name) / "mix.wav", bars=4)
        with wave.open(str(out[0] if isinstance(out, list) else out)) as w:
            a = array.array("h", w.readframes(w.getnframes()))
        peak = max(abs(x) for x in a) / 32768
        rms = (sum(x * x for x in a[::7]) / len(a[::7])) ** 0.5 / 32768
        self.assertTrue(0.3 < peak < 0.97, peak)
        self.assertTrue(0.05 < rms < 0.4, rms)

    def test_screens_draw(self):
        from pocketry.core.ui import Tree
        canvas = pygame.Surface((512, 384))
        tree = Tree(vesper.Main(self.band), self.app)
        tree.frame(canvas, canvas.get_rect(), force=True)     # as the app does: drawn before any button
        for button in ("SELECT", "SELECT", "SELECT", "X", "R2", "L2"):
            tree.dispatch(InputEvent(button, "press"))
            tree.frame(canvas, canvas.get_rect(), force=True)
        self.assertIn("X", self.band.held)


if __name__ == "__main__":
    unittest.main()
