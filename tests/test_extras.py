"""Glide, the sampler's STRETCH, library tags and sequenced MIDI out.

Glide: pitch partway between two notes early on, on the new note later,
none with GLIDE at 0, on osc, fm and the sampler. Stretch: an octave up
lasts as long, half speed lasts twice as long at the same pitch. Tags:
set, searched, listed, kept. MIDI out: notes sent when the engine reaches
their frame, in order; stop lets go and sends All Notes Off; a track for
MIDI only plays nothing inside.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Engine, ParamStore, Sequencer, Transport  # noqa: E402
from pocketry.audio.host.library import SampleLibrary  # noqa: E402
from pocketry.audio.sequencing.service import MidiNoteOut  # noqa: E402
from pocketry.core.files import FileStore  # noqa: E402
from test_library import write_wav  # noqa: E402
from test_music import FakeEngine, fake_params  # noqa: E402
from test_sampler import Rig, tone  # noqa: E402
from test_string import cents, peak_hz, rms  # noqa: E402

SR = 48000


def hz(note):
    return 440.0 * 2 ** ((note - 69) / 12)


class GlideTests(unittest.TestCase):
    def synth(self, module, lib, **params):
        e = Engine(SR, 1024)
        e.load_plugin(lib)
        p = ParamStore(e)
        p.register_slot(e.add(module, "m"))
        for k, v in params.items():
            p.set(f"m.{k}", v)
        e.reset()
        return e

    def render(self, e, n):
        buf = (C.c_float * (2 * n))()
        e.render_multi(buf, n, 2)
        return array.array("f", bytes(buf))[0::2]

    def check(self, e):
        e.note_on(60, 1.0)
        self.render(e, 4800)
        e.note_off(60)
        e.note_on(72, 1.0)
        early = self.render(e, 2400)          # 50 ms into a 300 ms glide
        self.render(e, 24000)
        late = self.render(e, 9600)
        f_early = peak_hz(early, hz(60), hz(72), 48)
        self.assertGreater(f_early, hz(61))
        self.assertLess(f_early, hz(71))
        self.assertLess(abs(cents(peak_hz(late, hz(71), hz(73)), hz(72))), 3.0)

    def test_osc(self):
        e = self.synth("osc", "pk_osc", glide=300.0, shape=0.0, detune=0.0, env_release=20.0)
        try:
            self.check(e)
        finally:
            e.close()

    def test_fm(self):
        e = self.synth("fm", "pk_prismo_instruments", glide=300.0, amount=0.0, detune=0.0, env_release=20.0)
        try:
            self.check(e)
        finally:
            e.close()

    def test_none_at_zero(self):
        e = self.synth("osc", "pk_osc", shape=0.0, detune=0.0)
        try:
            e.note_on(60, 1.0)
            self.render(e, 2400)
            e.note_on(72, 1.0)
            e.note_off(60)
            x = self.render(e, 4800)
            self.assertLess(abs(cents(peak_hz(x[1200:], hz(71), hz(73)), hz(72))), 3.0)
        finally:
            e.close()

    def test_sampler_keys(self):
        r = Rig(tone(440.0, 2.0), glide=300.0, env_release=20.0, root=69)
        try:
            r.on(57)
            r.left(4800)
            r.off(57)
            r.on(69)
            early = r.left(2400)
            r.left(24000)
            late = r.left(9600)
            f = peak_hz(early, 220, 440, 48)
            self.assertTrue(225 < f < 430, f)
            self.assertLess(abs(cents(peak_hz(late, 420, 460), 440)), 3.0)
        finally:
            r.close()


class StretchTests(unittest.TestCase):
    def length_and_pitch(self, note, speed):
        r = Rig(tone(440.0, 0.5), play=1, speed=speed, root=69, env_release=5.0)
        try:
            r.on(note)
            x = r.left(int(1.6 * SR))
            loud = [i for i in range(0, len(x) - 480, 480) if rms(x[i:i + 480]) > 0.05]
            seconds = (loud[-1] + 480 - loud[0]) / SR
            f = peak_hz(x[4800:14400], 300, 1000)
            return seconds, f
        finally:
            r.close()

    def test_pitch_without_speed(self):
        seconds, f = self.length_and_pitch(81, 1.0)  # an octave up
        self.assertAlmostEqual(seconds, 0.5, delta=0.04)
        self.assertLess(abs(cents(f, 880.0)), 3.0)

    def test_speed_without_pitch(self):
        seconds, f = self.length_and_pitch(69, 0.5)
        self.assertAlmostEqual(seconds, 1.0, delta=0.06)
        self.assertLess(abs(cents(f, 440.0)), 3.0)

    def test_resample_still_ties_them(self):
        r = Rig(tone(440.0, 0.5), root=69, env_release=5.0)
        try:
            r.on(81)
            x = r.left(SR)
            loud = [i for i in range(0, len(x) - 480, 480) if rms(x[i:i + 480]) > 0.05]
            self.assertAlmostEqual((loud[-1] + 480 - loud[0]) / SR, 0.25, delta=0.02)
        finally:
            r.close()


class TagTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        d = Path(self._tmp.name)
        self.files = FileStore()
        root = self.files.add_root("samples", d / "samples")
        write_wav(root / "a.wav", 0.1)
        write_wav(root / "b.wav", 0.1)
        self.index = d / "lib.json"
        self.lib = SampleLibrary(self.files, self.index)
        self.lib.scan()

    def tearDown(self):
        self._tmp.cleanup()

    def test_tags(self):
        a, b = self.lib.get("samples:a.wav"), self.lib.get("samples:b.wav")
        self.assertEqual(self.lib.set_tags(a, ["Dusty, Kick", "kick"]), ("dusty", "kick"))
        self.lib.add_tags(b, "dusty")
        self.assertEqual([i.name for i in self.lib.query(tag="kick")], ["a.wav"])
        self.assertEqual([i.name for i in self.lib.query("dusty")], ["a.wav", "b.wav"])   # search sees tags
        self.assertEqual(self.lib.all_tags(), ["dusty", "kick"])
        again = SampleLibrary(self.files, self.index)
        again.scan()
        self.assertEqual(again.get("samples:a.wav").tags, ("dusty", "kick"))
        self.lib.set_tags(a, [])
        self.assertEqual(self.lib.query(tag="kick"), [])


class MidiOutTests(unittest.TestCase):
    class Hub:
        def __init__(self):
            self.sent = []

        def send(self, msg):
            self.sent.append((msg.kind, msg.channel, msg.a, msg.b))

    def setUp(self):
        self.hub = self.Hub()
        self.engine = SimpleNamespace(frames=0)
        self.out = MidiNoteOut(self.hub, self.engine)

    def tearDown(self):
        self.out.close()

    def wait(self):
        time.sleep(0.02)

    def test_sent_when_the_engine_gets_there(self):
        self.out("on", 2, 60, 1.0, 1000)
        self.out("off", 2, 60, 0.0, 2000)
        self.wait()
        self.assertEqual(self.hub.sent, [])
        self.engine.frames = 1000
        self.wait()
        self.assertEqual(self.hub.sent, [("note_on", 1, 60, 127)])
        self.engine.frames = 5000
        self.wait()
        self.assertEqual(self.hub.sent[-1], ("note_off", 1, 60, 0))

    def test_a_note_off_goes_before_a_note_on_at_the_same_frame(self):
        self.out("on", 1, 62, 0.5, 500)
        self.out("off", 1, 61, 0.0, 500)
        self.engine.frames = 500
        self.wait()
        self.assertEqual([k for k, *_ in self.hub.sent], ["note_off", "note_on"])

    def test_stop_lets_go(self):
        self.out("on", 3, 64, 1.0, 0)
        self.out("off", 3, 64, 0.0, 9000)
        self.out("on", 3, 65, 1.0, 8000)
        self.wait()
        self.out("stop", 3, 0, 0.0, 0)
        self.engine.frames = 10000
        self.wait()
        self.assertEqual(self.hub.sent, [("note_on", 2, 64, 127), ("note_off", 2, 64, 0), ("cc", 2, 123, 0)])

    def test_a_midi_only_track(self):
        e = FakeEngine()
        seq = Sequencer(e, fake_params(), seed=1)
        seq.transport.start = lambda at_frame=None, beat=0.0, _t=seq.transport: Transport.start(_t, 0, beat)
        calls = []
        seq.midi_out = lambda *a: calls.append(a)
        bass = seq.add_track("bass", slot="bass")
        bass.midi_channel, bass.local = 5, False
        bass.set(0, 40, velocity=0.5)
        seq.play()
        seq.advance(6000)
        self.assertEqual(e.of("on"), [])
        self.assertEqual(calls, [("on", 5, 40, 0.5, 0), ("off", 5, 40, 0.0, 3000)])
        seq.stop()
        self.assertEqual(calls[-1], ("stop", 5, 0, 0.0, 0))
        d = bass.to_dict()
        self.assertEqual((d["midi_channel"], d["local"]), (5, False))


if __name__ == "__main__":
    unittest.main()
