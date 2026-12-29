"""Notes: the event path through the engine, the modules that play them,
MIDI routing in the audio service, and the on-screen pads.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from pocketry.audio import Audio, NotePads, ParamPages, note_name  # noqa: E402
from pocketry.audio.host.midi import MidiMessage  # noqa: E402
from pocketry.audio.host.native import Engine, SLOT_ALL  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from pocketry.audio.host.samples import load_wav  # noqa: E402
from pocketry.core import App, theme as themes  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402

SR = 48000


def render(engine, frames):
    buf = (C.c_float * (frames * 2))()
    engine.render_f32(buf, frames)
    return array.array("f", bytes(buf))


def rms(samples):
    return math.sqrt(sum(x * x for x in samples) / max(1, len(samples)))


def strength(samples, hz, sr=SR):
    """How much of `hz` is in a mono signal (one bin of a Fourier transform)."""
    w = 2 * math.pi * hz / sr
    re = sum(x * math.cos(w * i) for i, x in enumerate(samples))
    im = sum(x * math.sin(w * i) for i, x in enumerate(samples))
    return math.hypot(re, im) / max(1, len(samples))


def synth():
    e = Engine(SR, 1024)
    for _lib in ("pk_grain", "pk_osc", "pk_fx"):
        e.load_plugin(_lib)
    store = ParamStore(e)
    store.register_slot(e.add("osc"))
    store.set("osc.detune", 0.0)
    store.set("osc.shape", 0.0)  # pure sine: easy to measure
    render(e, 4800)
    return e, store


class EngineNoteTests(unittest.TestCase):
    def test_modules_say_whether_they_play_notes(self):
        e = Engine(SR)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        self.assertEqual({k for k, m in e.modules.items() if m.accepts_notes}, {"grain", "osc", "click"})
        e.close()

    def test_note_sounds_at_its_pitch_and_stops(self):
        e, store = synth()
        self.assertLess(rms(render(e, 4800)), 1e-9)       # silent until played
        self.assertTrue(e.note_on(69))                      # A above middle C = 440 Hz
        left = render(e, SR // 2)[0::2]
        self.assertGreater(strength(left, 440.0), 20 * strength(left, 466.16))
        self.assertGreater(strength(left, 440.0), 20 * strength(left, 220.0))
        e.note_off(69)
        render(e, SR)                                       # default release is a quarter second
        self.assertLess(rms(render(e, 4800)), 1e-6)
        e.close()

    def test_velocity_scales_loudness(self):
        loud, soft = [], []
        for vel, out in ((1.0, loud), (0.25, soft)):
            e, _ = synth()
            e.note_on(60, vel)
            out.append(rms(render(e, 9600)))
            e.close()
        self.assertAlmostEqual(soft[0] / loud[0], 0.25, delta=0.03)

    def test_chords_and_voice_stealing(self):
        e, _ = synth()
        for n in (60, 64, 67):
            e.note_on(n)
        left = render(e, SR // 2)[0::2]
        for hz in (261.63, 329.63, 392.0):
            self.assertGreater(strength(left, hz), 0.02)
        for n in range(40, 60):                             # far more notes than voices
            e.note_on(n)
        out = render(e, 9600)
        self.assertLessEqual(max(abs(x) for x in out), 1.0)
        self.assertFalse(any(math.isnan(x) for x in out))
        left = render(e, SR // 2)[0::2]
        self.assertGreater(strength(left, 440 * 2 ** ((59 - 69) / 12)), 0.02)   # the newest note won a voice
        e.all_notes_off()
        render(e, SR)
        self.assertLess(rms(render(e, 4800)), 1e-6)
        e.close()

    def test_bend_moves_every_voice(self):
        e, _ = synth()
        e.note_on(69)
        e.bend(12.0)
        left = render(e, SR // 2)[0::2]
        self.assertGreater(strength(left, 880.0), 20 * strength(left, 440.0))
        e.close()

    def test_events_can_be_scheduled_on_the_frame_clock(self):
        e, _ = synth()
        start = e.frames
        self.assertEqual(start, 4800)
        e.note_on(69, when=start + 10000)
        e.note_off(69, when=start + 20000)
        left = render(e, 30000)[0::2]
        first = next(i for i, x in enumerate(left) if abs(x) > 1e-4)
        self.assertLess(abs(first - 10000), 64)             # lands on the nearest 64-frame boundary
        self.assertLess(rms(left[:9900]), 1e-9)
        self.assertGreater(rms(left[12000:19000]), 0.1)
        self.assertGreater(rms(left[19000:20000]), 5 * rms(left[29000:]))   # released on time
        self.assertEqual(e.frames, start + 30000)
        e.close()

    def test_events_at_the_same_time_keep_their_order(self):
        e, _ = synth()
        t = e.frames + 4800
        e.note_on(60, when=t)
        e.note_off(60, when=t)
        e.note_on(72, when=t)
        e.note_off(72, when=t)
        e.note_on(69, when=t)
        left = render(e, SR)[0::2][SR // 2:]               # 60 and 72 were released at once and have died away
        self.assertGreater(strength(left, 440.0), 0.1)
        self.assertLess(strength(left, 261.63), 0.01)
        e.close()

    def test_events_only_reach_modules_that_take_them(self):
        e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        for m in ("delay", "osc"):
            e.add(m)
        self.assertFalse(e.note_on(60, slot=0))            # the delay does not play notes
        self.assertFalse(e.note_on(60, slot=9))
        self.assertTrue(e.note_on(60, slot=1))
        self.assertTrue(e.note_on(64, slot=SLOT_ALL))
        self.assertGreater(rms(render(e, 4800)), 0.01)
        e.close()

    def test_a_flood_of_events_is_refused_not_lost_silently(self):
        e, _ = synth()
        sent = sum(e.note_on(60 + i % 12) for i in range(1000))   # nothing is rendering meanwhile
        self.assertEqual(sent, 256)
        render(e, 4800)
        self.assertTrue(e.note_on(60))                      # room again once the audio thread has run
        e.close()

    def test_drone_still_works_alongside_notes(self):
        e, store = synth()
        store.set("osc.freq", 110.0)
        store.set("osc.drone", 1)
        e.note_on(69)
        left = render(e, SR // 2)[0::2]
        self.assertGreater(strength(left, 110.0), 0.05)
        self.assertGreater(strength(left, 440.0), 0.05)
        e.close()


class GrainNoteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        path = Path(self._tmp.name) / "tone.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 220.0 * i / SR)))
                                   for i in range(SR)))
        self.e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.e.load_plugin(_lib)
        self.store = ParamStore(self.e)
        self.store.register_slot(self.e.add("grain"))
        s = load_wav(path)
        self.e.load_sample(0, s.data, s.frames, s.sample_rate)

    def tearDown(self):
        self.e.close()
        self._tmp.cleanup()

    def test_free_running_until_gated(self):
        self.assertGreater(rms(render(self.e, SR // 2)), 0.01)   # plays by itself, as before
        self.store.set("grain.gate", 1)
        render(self.e, SR * 2)                                    # the last grains run out
        self.assertLess(rms(render(self.e, 4800)), 1e-9)
        self.e.note_on(60)
        out = render(self.e, 2400)
        self.assertGreater(rms(out), 0.001)                       # the first grain starts with the note
        self.e.note_off(60)
        render(self.e, SR * 2)
        self.assertLess(rms(render(self.e, 4800)), 1e-9)

    def test_notes_transpose_the_grains(self):
        self.store.set("grain.gate", 1)
        render(self.e, SR * 2)
        self.e.note_on(72)                                        # an octave above middle C
        render(self.e, SR // 4)
        left = render(self.e, SR)[0::2]
        self.assertGreater(strength(left, 440.0), 5 * strength(left, 220.0))
        self.e.note_off(72)
        self.e.note_on(60)                                        # middle C = the sample as recorded
        render(self.e, SR * 2)
        left = render(self.e, SR)[0::2]
        self.assertGreater(strength(left, 220.0), 5 * strength(left, 440.0))

    def test_a_sample_shorter_than_one_step_is_only_read_inside(self):
        """Pitched up, a grain steps over a tiny sample more than once at a time. All of it is 0.5, so its length can't be heard."""
        self.store.set("grain.pitch", 24)
        self.store.set("grain.gate", 1)
        heard = []
        for frames in (SR, 16):
            data = (C.c_float * frames)(*[0.5] * frames)
            self.e.load_sample(0, data, frames, SR)
            self.e.reset()
            self.e.note_on(108)
            heard.append(render(self.e, SR // 2))
        self.assertGreater(max(heard[0]), 0.05)
        self.assertLess(max(abs(a - b) for a, b in zip(*heard)), 1e-4)

    def test_held_notes_share_the_grains(self):
        self.store.set("grain.gate", 1)
        for n in (60, 72):
            self.e.note_on(n)
        render(self.e, SR // 4)
        left = render(self.e, SR * 2)[0::2]
        self.assertGreater(strength(left, 220.0), 0.002)
        self.assertGreater(strength(left, 440.0), 0.002)


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.app = App("Test", Path(self._tmp.name))
        self.audio = Audio(self.app, backend="null")
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.audio.load_plugin(_lib)
        for m in ("osc", "delay"):
            self.audio.add(m)
        self.audio.params.set("delay.mix", 0.0)

    def tearDown(self):
        self.app.close()
        themes.use(themes.Theme())
        self._tmp.cleanup()

    def level(self, frames=4800):
        return rms(render(self.audio.engine, frames))

    def settle(self):
        render(self.audio.engine, SR * 2)


class MidiNoteTests(ServiceCase):
    def test_midi_keyboard_plays_the_synth(self):
        midi = self.audio.midi
        midi.handle(MidiMessage("note_on", 0, 69, 100))
        self.assertEqual(self.audio.held_notes, {69})
        self.assertGreater(self.level(), 0.05)
        midi.handle(MidiMessage("note_off", 0, 69, 0))
        self.assertEqual(self.audio.held_notes, set())
        self.settle()
        self.assertLess(self.level(), 1e-6)

    def test_note_on_with_zero_velocity_is_a_note_off(self):
        midi = self.audio.midi
        midi.handle(MidiMessage("note_on", 0, 60, 90))
        midi.handle(MidiMessage("note_on", 0, 60, 0))
        self.settle()
        self.assertLess(self.level(), 1e-6)

    def test_sustain_pedal_holds_released_notes(self):
        midi = self.audio.midi
        midi.handle(MidiMessage("cc", 0, 64, 127))
        midi.handle(MidiMessage("note_on", 0, 60, 100))
        midi.handle(MidiMessage("note_off", 0, 60, 0))
        self.settle()
        self.assertGreater(self.level(), 0.05)              # still ringing: the pedal is down
        midi.handle(MidiMessage("cc", 0, 64, 0))
        self.settle()
        self.assertLess(self.level(), 1e-6)

    def test_pitch_wheel_and_all_notes_off(self):
        midi = self.audio.midi
        self.audio.params.set("osc.detune", 0.0)
        self.audio.params.set("osc.shape", 0.0)
        self.audio.bend_range = 12.0
        midi.handle(MidiMessage("note_on", 0, 69, 127))
        midi.handle(MidiMessage("bend", 0, 127, 127))       # wheel fully up
        render(self.audio.engine, 4800)
        left = render(self.audio.engine, SR // 2)[0::2]
        self.assertGreater(strength(left, 880.0 * 2 ** (-12 / 8192 / 12)), 10 * strength(left, 440.0))
        midi.handle(MidiMessage("cc", 0, 123, 0))
        self.assertEqual(self.audio.held_notes, set())
        self.settle()
        self.assertLess(self.level(), 1e-6)

    def test_notes_can_be_aimed_at_one_slot(self):
        self.audio.add("osc", "bass")
        self.audio.note_slot = "bass"
        self.audio.params.set("bass.level", 0.0)
        self.settle()                                       # let the level finish fading down
        self.audio.note_on(60)
        render(self.audio.engine, 4800)
        self.assertLess(self.level(), 1e-6)                 # only the muted one heard it
        self.audio.note_off(60)


class NotePadTests(ServiceCase):
    NOTES = [60, 62, 64, 65, 67, 69, 71, 72]

    def start(self):
        pages = [("SYNTH", ["osc.level", "osc.shape"]), ("KEYS", NotePads(self.NOTES), "A play")]
        self.app.push(ParamPages(pages))
        self.app._draw(0.0)
        self.send("R1")
        return self.app.top

    def send(self, button, kind="press"):
        self.app.top.dispatch(InputEvent(button, kind), lambda b: False)
        self.app._draw(0.0)

    def test_names(self):
        self.assertEqual([note_name(n) for n in (60, 61, 69, 36)], ["C4", "C#4", "A4", "C2"])

    def test_pads_play_while_a_is_held(self):
        tree = self.start()
        self.assertEqual(tree.focused().element.props["focus_id"], "pad:60")
        self.send("A")
        self.assertEqual(self.audio.held_notes, {60})
        self.assertGreater(self.level(), 0.05)
        self.send("A", "release")
        self.assertEqual(self.audio.held_notes, set())
        self.settle()
        self.assertLess(self.level(), 1e-6)

    def test_moving_while_holding_never_leaves_a_note_stuck(self):
        tree = self.start()
        self.send("A")
        self.send("RIGHT")
        self.assertEqual(tree.focused().element.props["focus_id"], "pad:62")
        self.send("A", "release")                           # released over a different pad
        self.assertEqual(self.audio.held_notes, set())
        self.settle()
        self.assertLess(self.level(), 1e-6)

    def test_pads_light_for_notes_from_anywhere(self):
        tree = self.start()

        def lit():
            found = []

            def walk(n):
                if isinstance(n.type, str) and n.element.props.get("style") == "pad" and "active" in n.states:
                    found.append(n.element.props["focus_id"])
                for c in n.children:
                    walk(c)
            walk(tree.root)
            return found

        self.assertEqual(lit(), [])
        self.audio.midi.handle(MidiMessage("note_on", 0, 67, 100))
        before = pygame.image.tobytes(self.app.canvas, "RGB")
        self.app._draw(0.0)
        self.assertEqual(lit(), ["pad:67"])
        self.assertNotEqual(pygame.image.tobytes(self.app.canvas, "RGB"), before)
        self.audio.midi.handle(MidiMessage("note_off", 0, 67, 0))
        self.app._draw(0.0)
        self.assertEqual(lit(), [])


if __name__ == "__main__":
    unittest.main()
