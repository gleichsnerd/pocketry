"""Numbers that aren't, and sound that ends where the reading doesn't: one mistake stays one mistake."""
import ctypes as C
import math
import unittest

from pocketry.audio.host.native import Engine, engine_lib

SR = 48000
NAN = float("nan")


def floats(xs):
    return (C.c_float * len(xs))(*xs)


def tone(hz, n, amp=0.5):
    return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(n)]


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        self.addCleanup(self.e.close)

    def peak(self, frames=9600):
        top = 0.0
        while frames > 0:
            n = min(1024, frames)
            buf = (C.c_float * (2 * n))()
            self.e.render_multi(buf, n, 2)
            top = max(top, max(abs(x) for x in buf))
            frames -= n
        return top

    def test_a_control_told_nan_keeps_its_value(self):
        self.e.load_plugin("pk_osc")
        slot = self.e.add("osc")
        level = next(s for s in slot.module.params if not s.stepped and s.id == "level")
        lib, h = self.e.lib, self.e._h
        self.assertTrue(self.e.set_param(slot.index, level.index, 0.5))
        self.peak()
        self.assertFalse(self.e.set_param(slot.index, level.index, NAN))
        self.assertNotEqual(lib.pk_engine_set_param_at(h, slot.index, level.index, NAN, 0, 0), 0)
        self.peak()
        self.assertAlmostEqual(lib.pk_engine_param_live(h, slot.index, level.index), 0.5, places=3)

    def test_a_broken_sound_doesnt_silence_its_channel_for_good(self):
        self.e.load_plugin("pk_sampler")
        slot = self.e.add("sampler")
        strip = self.e.add_strip(0, "ch0")
        low = next(s for s in strip.module.params if s.id == "eq_low")
        self.e.set_param(strip.index, low.index, 3.0)       # the EQ remembers what went through it
        self.e.load_sample(slot.index, floats([NAN] * SR), SR, SR)
        self.e.note_on(60, 1.0, slot=slot.index)
        self.assertEqual(self.peak(), 0.0)
        self.e.load_sample(slot.index, floats(tone(220.0, SR)), SR, SR)
        self.e.note_on(60, 1.0, slot=slot.index)
        self.assertGreater(self.peak(), 0.1)


class EdgeTests(unittest.TestCase):
    def test_the_lowest_pitch_looked_for_doesnt_read_past_the_window(self):
        longest = 481                                        # samples: the period of the lowest note, rounded up
        n = 2 * longest + 1
        ap = C.c_float()
        hz = engine_lib().pk_yin(floats(tone(SR / longest, n) + [1e6]), n, float(SR), 100.0, 1000.0, C.byref(ap))
        self.assertAlmostEqual(hz, SR / longest, delta=0.1)

    def test_resampling_for_longer_than_the_sound_gives_silence(self):
        out = (C.c_float * 200)()
        engine_lib().pk_resample(floats([0.1] * 50 + [1000.0] * 200), 50, 2.0, out, 200)
        self.assertLess(max(abs(x) for x in out), 0.2)
        self.assertEqual(max(abs(x) for x in out[104:]), 0.0)


if __name__ == "__main__":
    unittest.main()
