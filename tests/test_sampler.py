"""The sampler, measured: tuning in both modes, the part that plays,
reverse, loops (the forward seam crossfaded, bounce turning round), gated
against one shot, velocity, choke groups, stealing without a click, pad
tune/level/pan; then kits and chopping in Python, the Audio service's
entry points, projects keeping a kit, and the views driven by buttons.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Engine, KitPads, PadKnobs, ParamStore, SamplerView, build_kit, chop, pad_id  # noqa: E402
from pocketry.audio.host.kit import resample, transients  # noqa: E402
from pocketry.audio.host.samples import Sample, load_sample  # noqa: E402
from test_library import write_wav  # noqa: E402
from test_screens import AppCase  # noqa: E402
from test_string import cents, magnitude, peak_hz, rms  # noqa: E402

SR = 48000


def tone(hz, seconds, rate=SR, amp=0.5):
    n = int(seconds * rate)
    return [amp * math.sin(2 * math.pi * hz * i / rate) for i in range(n)]


def parts(freqs, seconds_each, rate=SR):
    """A sample made of steady tones one after another: easy to tell apart."""
    out = []
    for f in freqs:
        out += tone(f, seconds_each, rate)
    return out


def max_step(xs):
    return max(abs(xs[i + 1] - xs[i]) for i in range(len(xs) - 1))


class Rig:
    def __init__(self, data, rate=SR, **params):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_sampler")
        self.p = ParamStore(self.e)
        self.slot = self.e.add("sampler", "s")
        self.p.register_slot(self.slot)
        self.buf = (C.c_float * len(data))(*data)
        self.e.load_sample(self.slot.index, self.buf, len(data), rate)
        for k, v in {"velocity": 0.0, "env_attack": 0.5, "env_release": 5.0, **params}.items():
            self.p.set(f"s.{k}", v)
        self.settle()

    def settle(self):
        """Controls land at once (no glide), so measurements see their values."""
        self.e.reset()

    def render(self, frames):
        out = array.array("f")
        while frames > 0:
            n = min(1024, frames)
            buf = (C.c_float * (2 * n))()
            self.e.render_multi(buf, n, 2)
            out.extend(array.array("f", bytes(buf)))
            frames -= n
        return out

    def left(self, frames):
        return self.render(frames)[0::2]

    def on(self, note, vel=1.0):
        self.e.note_on(note, vel, slot=self.slot.index)

    def off(self, note):
        self.e.note_off(note, slot=self.slot.index)

    def close(self):
        self.e.close()


class RigCase(unittest.TestCase):
    def setUp(self):
        self.rigs = []

    def tearDown(self):
        for r in self.rigs:
            r.close()

    def rig(self, data, rate=SR, **params):
        r = Rig(data, rate, **params)
        self.rigs.append(r)
        return r


class KeysTests(RigCase):

    def test_root_plays_the_sample_at_its_pitch_and_keys_transpose(self):
        r = self.rig(tone(440.0, 2.0, rate=44100), rate=44100)  # another rate: converted on the way
        for note, want in ((60, 440.0), (67, 440.0 * 2 ** (7 / 12)), (48, 220.0), (61, 440.0 * 2 ** (1 / 12))):
            r.on(note)
            x = r.left(12000)[2000:]
            r.off(note)
            r.left(4000)
            self.assertLess(abs(cents(peak_hz(x, want * 0.9, want * 1.1), want)), 1.0, note)

    def test_tune_fine_root_and_bend(self):
        r = self.rig(tone(440.0, 2.0), tune=12, fine=-50, root=62)
        r.e.bend(1.0)
        r.on(62)
        want = 440.0 * 2 ** ((12 - 0.5 + 1.0) / 12)
        x = r.left(12000)[2000:]
        self.assertLess(abs(cents(peak_hz(x, want * 0.9, want * 1.1), want)), 1.0)

    def test_start_and_end_pick_the_part(self):
        r = self.rig(parts([200, 400, 600, 800], 0.25), start=0.25, end=0.5)
        r.on(60)
        x = r.left(SR)
        heard = x[1000:11000]
        self.assertGreater(magnitude(heard, 400), 20 * magnitude(heard, 200))
        self.assertGreater(magnitude(heard, 400), 20 * magnitude(heard, 600))
        self.assertGreater(rms(x[11000:11900]), 0.1)       # still playing just before the end ...
        self.assertEqual(max(abs(v) for v in x[12100:]), 0.0)  # ... and silent after its quarter
        self.assertLess(max_step(x[11800:12200]), 0.05)     # with no click where it stops

    def test_pulling_the_end_in_under_a_held_loop_does_not_spike(self):
        r = self.rig(tone(220.0, 1.0), loop=1, loop_start=0.25, xfade=1.0)
        r.on(60)
        r.left(36000)  # three quarters in ...
        r.p.set("s.end", 0.5)  # ... which is now well past the end
        self.assertLess(max(abs(v) for v in r.left(12000)), 0.6)

    def test_reverse_plays_backwards(self):
        r = self.rig(parts([200, 800], 0.25), reverse=1)
        r.on(60)
        x = r.left(SR // 2)
        first, second = x[1000:10000], x[14000:23000]
        self.assertGreater(magnitude(first, 800), 20 * magnitude(first, 200))
        self.assertGreater(magnitude(second, 200), 20 * magnitude(second, 800))

    def test_gated_lets_go_and_one_shot_plays_on(self):
        r = self.rig(tone(300, 1.0), env_release=20.0)
        r.on(60)
        r.left(4800)
        r.off(60)
        r.left(4800)  # 100 ms: past a 20 ms release
        self.assertLess(rms(r.left(2400)), 1e-4)
        r.p.set("s.oneshot", 1)
        r.settle()
        r.on(60)
        r.left(4800)
        r.off(60)
        self.assertGreater(rms(r.left(4800)), 0.1)       # the key is up, the sample goes on
        r.left(SR)
        self.assertLess(rms(r.left(2400)), 1e-4)         # until its end

    def test_forward_loop_is_seamless_with_a_crossfade(self):
        """440 Hz does not fit a whole number of times into the loop, so a
        bare jump clicks; the crossfade removes it."""
        smooth = 2 * math.pi * 440 / SR * 0.5  # the largest step the tone itself takes
        steps = {}
        for xfade in (0.0, 20.0):  # the loop is 0.25 s: 109.25 cycles of 437 Hz
            r = self.rig(tone(437.0, 0.5), loop=1, loop_start=0.5, xfade=xfade)
            r.on(60)
            x = r.left(3 * SR // 2)  # three times the sample: loops many times
            self.assertGreater(rms(x[-4800:]), 0.2)
            steps[xfade] = max_step(x[2000:])
        self.assertGreater(steps[0.0], 3 * smooth)    # the bare seam clicks ...
        self.assertLess(steps[20.0], 1.5 * smooth)    # ... the crossfaded one does not

    def test_bounce_turns_round_without_a_jump(self):
        smooth = 2 * math.pi * 440 / SR * 0.5
        r = self.rig(tone(440.0, 0.25), loop=2, loop_start=0.4)
        r.on(60)
        x = r.left(SR)
        self.assertGreater(rms(x[-4800:]), 0.2)
        self.assertLess(max_step(x[2000:]), 2.2 * smooth)  # a turn is a kink, never a jump

    def test_velocity_sets_the_level_as_much_as_asked(self):
        for amount, want in ((1.0, 0.5), (0.0, 1.0), (0.5, 0.75)):
            r = self.rig(tone(300, 1.0), velocity=amount)
            r.on(60, 1.0)
            loud = rms(r.left(4800)[1000:])
            r.off(60)
            r.left(4800)
            r.on(60, 0.5)
            quiet = rms(r.left(4800)[1000:])
            self.assertAlmostEqual(quiet / loud, want, delta=0.01)

    def test_eight_voices_and_stealing_without_a_click(self):
        """The oldest voice is loud and the rest quiet and low: cutting it
        dead would jump by up to 0.5; the 2 ms fade keeps every step small."""
        r = self.rig(tone(55, 2.0), env_release=1000.0, velocity=1.0)
        r.on(60, 1.0)
        for n in (40, 41, 42, 43, 44, 45, 46):
            r.on(n, 0.05)
        r.left(4800)
        self.assertEqual(r.e.readout(r.slot.index, 8), 8.0)
        r.on(39, 0.05)  # a ninth: the loud, oldest voice gives way
        after = r.left(4800)
        self.assertEqual(r.e.readout(r.slot.index, 8), 8.0)
        self.assertLess(max_step(after), 0.02)
        self.assertLess(rms(after[-1000:]), 0.05)  # and it is gone

    def test_playheads(self):
        r = self.rig(tone(220, 1.0), start=0.5)
        self.assertEqual(r.e.readout(r.slot.index, 0), -1.0)
        r.on(60)
        r.left(SR // 4)
        self.assertAlmostEqual(r.e.readout(r.slot.index, 0), 0.75, delta=0.01)


class KitTests(RigCase):
    def kit(self, **params):
        """Sixteen parts at 100, 200 ... 1600 Hz, one per pad."""
        return self.rig(parts([100 * (i + 1) for i in range(16)], 0.25), mode=1, **params)

    def hit(self, r, pad, frames=4800):
        r.on(36 + pad)
        x = r.left(frames)
        r.off(36 + pad)
        return x

    def test_each_pad_plays_its_part(self):
        r = self.kit()
        for pad in (0, 5, 15):
            f = 100 * (pad + 1)
            x = self.hit(r, pad)[500:4500]
            self.assertLess(abs(cents(peak_hz(x, f * 0.9, f * 1.1), f)), 2.0)
            r.left(4800)

    def test_notes_off_the_pads_play_nothing(self):
        r = self.kit()
        r.on(35)
        r.on(52)
        self.assertEqual(max(abs(v) for v in r.left(4800)), 0.0)

    def test_an_empty_pad_is_silent(self):
        r = self.kit()
        r.p.set(pad_id("s", 4, "start"), 1.0)
        r.p.set(pad_id("s", 4, "end"), 1.0)
        r.settle()
        r.on(40)
        self.assertEqual(max(abs(v) for v in r.left(2400)), 0.0)

    def test_first_pad_moves_the_pads(self):
        r = self.kit(base=60)
        r.on(61)
        x = r.left(4800)[500:]
        self.assertLess(abs(cents(peak_hz(x, 180, 220), 200)), 2.0)

    def test_pad_tune_level_pan_reverse(self):
        r = self.kit()
        plain = self.hit(r, 2)
        r.left(4800)
        r.p.set(pad_id("s", 2, "tune"), 12)
        r.p.set(pad_id("s", 2, "level"), -6.0206)
        r.p.set(pad_id("s", 2, "pan"), 1.0)
        r.settle()
        r.on(38)
        out = r.render(4800)
        left, right = out[0::2][500:], out[1::2][500:]
        self.assertLess(abs(cents(peak_hz(right, 540, 660), 600)), 2.0)
        self.assertAlmostEqual(rms(right) / rms(plain[500:]), 0.5, delta=0.02)
        self.assertLess(rms(left), 1e-6)

    def test_choke_groups(self):
        r = self.kit(oneshot=1)
        r.p.set(pad_id("s", 0, "choke"), 1)
        r.p.set(pad_id("s", 1, "choke"), 1)
        r.p.set(pad_id("s", 2, "choke"), 2)
        r.settle()
        r.on(36)
        r.on(38)  # another group: both sound
        r.left(2400)
        r.on(37)  # same group as pad 1: pad 1 is cut within a few ms
        r.left(960)
        x = r.left(4800)
        self.assertLess(magnitude(x, 100), 0.02 * magnitude(x, 200))
        self.assertGreater(magnitude(x, 300), 0.3 * magnitude(x, 200))


class KitBuildingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_resample_keeps_pitch(self):
        s = Sample((C.c_float * 44100)(*tone(1000, 1.0, 44100)), 44100, 44100)
        r = resample(s, 48000)
        self.assertEqual((r.frames, r.sample_rate), (48000, 48000))
        x = [r.data[i] for i in range(2000, 30000)]
        self.assertLess(abs(cents(peak_hz(x, 950, 1050), 1000)), 0.5)

    def test_build_kit_lays_files_end_to_end(self):
        paths = [write_wav(self.dir / f"{i}.wav", 0.1 + 0.05 * i, hz=hz, rate=rate)
                 for i, (hz, rate) in enumerate([(200, 48000), (500, 44100), (900, 22050)])]
        regions = build_kit(paths, self.dir / "kit.wav")
        kit = load_sample(self.dir / "kit.wav")
        self.assertEqual(kit.sample_rate, 48000)
        self.assertEqual(len(regions), 3)
        last = kit.frames - 1
        for (a, b), hz, secs in zip(regions, (200, 500, 900), (0.1, 0.15, 0.2)):
            self.assertAlmostEqual((b - a) * last / 48000, secs, delta=0.001)
            x = [kit.data[i] for i in range(int(a * last) + 200, int(b * last) - 200)]
            self.assertLess(abs(cents(peak_hz(x, hz * 0.9, hz * 1.1), hz)), 3.0)
        self.assertTrue(all(regions[i][1] < regions[i + 1][0] for i in range(2)))  # silence between

    def test_chop_even(self):
        s = Sample((C.c_float * 1000)(), 1000, SR)
        self.assertEqual(chop(s, 4), [(0.0, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 1.0)])

    def test_transients_find_the_hits(self):
        """Five decaying hits at known times, over a little noise."""
        import random
        rng = random.Random(1)
        n = 2 * SR
        data = [0.01 * rng.uniform(-1, 1) for _ in range(n)]
        hits = [0.0, 0.31, 0.62, 1.0, 1.43]
        for t in hits:
            at = int(t * SR)
            for i in range(int(0.2 * SR)):
                if at + i < n:
                    data[at + i] += 0.8 * math.exp(-i / 2000) * math.sin(2 * math.pi * 180 * i / SR)
        s = Sample((C.c_float * n)(*data), n, SR)
        found = transients(s, 16)
        self.assertEqual(len(found), 5)
        for want, got in zip(hits, found):
            self.assertAlmostEqual(got * (n - 1) / SR, want, delta=0.008)
        regions = chop(s, 16, "transients")
        self.assertEqual(len(regions), 5)
        self.assertEqual(regions[-1][1], 1.0)
        self.assertEqual(len(transients(s, 3)), 3)  # at most what was asked


class ServiceTests(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.load_plugin("pk_sampler")
        self.audio.add("sampler", "drums")
        self.files = [write_wav(self.dir / "in" / f"{n}.wav", 0.2, hz=hz)
                      for n, hz in (("kick", 60), ("snare", 200), ("hat", 900))]

    def test_load_kit_sets_the_pads_in_one_step(self):
        path = self.audio.load_kit("drums", self.files, "HOUSE")
        self.assertEqual(path.parent, self.audio.samples_dir / "kits")
        p = self.audio.params
        self.assertEqual((p["drums.mode"].value, p["drums.oneshot"].value), (1.0, 1.0))
        self.assertGreater(p[pad_id("drums", 2, "end")].value, p[pad_id("drums", 2, "start")].value)
        self.assertEqual(p[pad_id("drums", 3, "start")].value, 1.0)  # unused pads are empty
        self.app.undo()  # the pads and ONE SHOT together
        self.assertEqual(p["drums.oneshot"].value, 0.0)

    def test_chop_and_its_menu(self):
        self.audio.load_sample("drums", self.files[1])
        self.assertEqual(self.audio.chop("drums", 8), 8)
        self.assertAlmostEqual(self.audio.params[pad_id("drums", 1, "start")].value, 0.125)
        labels = [label for label, _ in self.audio._menu_items()]
        self.assertIn("Kit from folder (drums)", labels)
        self.assertIn("Chop to pads (drums)", labels)

    def test_a_project_keeps_the_kit(self):
        self.audio.load_kit("drums", self.files, "KEEP")
        self.audio.params.set(pad_id("drums", 1, "tune"), 5.0)
        saved = self.app.save("kitproj")
        self.audio.params.set(pad_id("drums", 1, "tune"), 0.0)
        self.audio.params.set("drums.mode", 0)
        self.app.load(saved)
        p = self.audio.params
        self.assertEqual((p[pad_id("drums", 1, "tune")].value, p["drums.mode"].value), (5.0, 1.0))
        self.assertTrue(Path(self.audio.samples["drums"].path).name.startswith("KEEP"))

    def test_a_pad_is_let_go_after_the_focus_moved(self):
        from pocketry.core.input import InputEvent
        from pocketry.core.ui import Screen
        self.audio.load_kit("drums", self.files, "MOVE")
        self.app.push(Screen(KitPads("drums")))
        self.draw()
        self.app.top.focus("kitpad:2")
        self.press("A", "RIGHT")
        self.app.top.dispatch(InputEvent("A", "release"), lambda b: False)
        self.assertEqual(self.audio.held_notes, set())
        self.audio.params.set("drums.base", 48)                 # FIRST PAD moved with the pads on screen
        self.draw()
        self.app.top.focus("kitpad:0")
        self.press("A")
        self.assertEqual(self.audio.held_notes, {48})

    def test_views(self):
        from pocketry.core.ui import Column
        from pocketry.core.ui import Screen
        self.audio.load_kit("drums", self.files, "VIEW")
        self.app.push(Screen(Column(SamplerView("drums"), KitPads("drums"), PadKnobs("drums"))))
        self.draw()
        self.app.top.focus("kitpad:2")
        self.press("A")  # plays pad 3 and picks it
        self.assertIn(38, self.audio.held_notes)
        self.assertEqual(self.audio.picked_pads["drums"], 2)
        from pocketry.core.input import InputEvent
        self.app.top.dispatch(InputEvent("A", "release"), lambda b: False)
        self.draw()
        self.assertNotIn(38, self.audio.held_notes)
        self.audio.params.set("drums.mode", 0)  # KEYS: the region and loop view
        self.audio.params.set("drums.loop", 1)
        self.draw()


if __name__ == "__main__":
    unittest.main()
