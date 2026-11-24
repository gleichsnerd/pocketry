"""Sidechain ducking on a mixer strip: off by default; a key channel's hits
pulling the strip down by DUCK dB and letting it back over DUCK RELEASE; a
later channel keyed by an earlier one and the other way round; the key's own
fader not mattering; refusals; undo.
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

from test_screens import AppCase  # noqa: E402

SR = 48000


def db(x):
    return 20 * math.log10(max(x, 1e-9))


class Duck(AppCase):
    def setUp(self):
        super().setUp()
        a = self.audio
        a.load_plugin("pk_osc")
        a.add("osc", "pad", 1)       # a drone on channel 2
        a.add("osc", "kick", 0)      # hits on channel 1
        p = a.params
        p.set("pad.drone", 1)
        p.set("pad.frequency", 220.0) if "pad.frequency" in p else None
        p.set("kick.env_attack", 1.0)
        p.set("kick.env_decay", 40.0)
        p.set("kick.env_sustain", 0.0)
        p.set("kick.env_release", 10.0)
        self.pad = a.mixer.channel(1)
        self.kick = a.mixer.channel(0)
        self.k = a.engine.slot("kick").index
        a.engine.reset()

    def level(self, seconds, hit_at=None):
        """The pad strip's meter-free level: render and read the mix, the kick
        muted at its strip so only the pad is heard."""
        e = self.audio.engine
        out = []
        buf = (C.c_float * 512)()
        n = int(seconds * SR / 256)
        for b in range(n):
            if hit_at is not None and b == int(hit_at * SR / 256):
                e.note_on(60, 1.0, slot=self.k)
            if hit_at is not None and b == int(hit_at * SR / 256) + 2:
                e.note_off(60, slot=self.k)
            e.render_f32(buf, 256)
            out.append(max(abs(v) for v in buf))
        return out

    def test_ducking(self):
        self.kick.set("mute", 1)                     # the key works from before its own strip
        steady = self.level(0.3)[-1]
        self.assertGreater(steady, 0.01)
        self.assertEqual(self.pad["duck_from"].value, 0)
        trace = self.level(0.4, hit_at=0.05)         # no ducking yet: the hit changes nothing
        self.assertAlmostEqual(db(min(trace)), db(steady), delta=0.5)
        self.pad.duck(0, db=12, release=100)
        trace = self.level(0.6, hit_at=0.05)
        low = min(trace)
        self.assertLess(db(low), db(steady) - 8)     # pulled down by most of 12 dB
        self.assertAlmostEqual(db(trace[-1]), db(steady), delta=1.0)   # and back
        self.app.history.undo()
        self.assertEqual(self.pad["duck_from"].value, 0)
        with self.assertRaises(ValueError):
            self.pad.duck(1)                         # not from itself
        with self.assertRaises(ValueError):
            self.pad.duck(9)

    def test_a_later_channel_keys_an_earlier_one(self):
        a = self.audio
        a.add("osc", "late", 5)
        p = a.params
        for k, v in {"env_attack": 1.0, "env_decay": 40.0, "env_sustain": 0.0, "env_release": 10.0}.items():
            p.set(f"late.{k}", v)
        a.mixer.channel(5).set("mute", 1)
        self.kick.set("mute", 1)
        self.k = a.engine.slot("late").index
        steady = self.level(0.3)[-1]
        self.pad.duck(5, db=12, release=100)
        trace = self.level(0.5, hit_at=0.05)
        self.assertLess(db(min(trace)), db(steady) - 8)


if __name__ == "__main__":
    unittest.main()
