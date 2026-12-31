"""Drone: the drone maker (prismo-instruments/src/drone.c) -- its sources, grains and freeze,
comb, LFOs, sixteen beds, tape, delay and reverb."""
import ctypes as C
import math
import time
import unittest

from test_engines import SR, Synth
from test_string import cents, peak_hz, rms

from pocketry.audio.host.native import NativeError

DRY = {"reverb_mix": 0.0, "lfo1_swell": 0.0, "env_attack": 1.0, "env_release": 50.0, "s2_type": 0, "beds_space": 0.0}
TYPES = ["OFF", "CHOIR", "ORGAN", "REED", "BOWED", "GLASS", "AIR", "SAMPLE 1"]


class Drone(unittest.TestCase):
    def synth(self, **params):
        s = Synth("drone", **{**DRY, **params})
        self.addCleanup(s.close)
        return s

    def hold(self, s, note=57, n=SR):
        s.e.note_on(note, 0.9)
        return s.render(n)

    def windows(self, x, k=8):
        n = len(x) // k
        return [rms(x[i * n:(i + 1) * n]) for i in range(k)]

    def quickest(self, s, tries=5):
        """(seconds, sound) of the quickest of a few renders: a busy machine only ever makes one slower."""
        best, sound = math.inf, []
        for _ in range(tries):
            t = time.perf_counter()
            x = s.render(SR)
            best = min(best, time.perf_counter() - t)
            sound.extend(x)
        return best, sound

    def test_with_nothing_playing_it_does_no_work_until_a_key(self):
        s = self.synth(reverb_mix=0.4)     # a tail to ring out first
        self.hold(s, n=SR // 4)
        s.e.note_off(57)
        s.render(SR * 12)                  # the reverb dies away, then a second of quiet
        idle, quiet = self.quickest(s)
        self.assertEqual(max(abs(v) for v in quiet), 0.0)
        s.e.note_on(60, 0.9)
        self.assertGreater(rms(s.left(SR // 2)[SR // 8:]), 0.005)   # wakes at once
        busy, _ = self.quickest(s)
        self.assertLess(idle, busy / 3)
        s.e.note_off(60)
        s2 = self.synth(bed1_level=0.6)    # a bed plays without keys: never idle
        self.assertGreater(rms(s2.left(SR * 3)[SR * 2:]), 1e-4)

    def test_every_source_sounds_and_lets_go(self):
        for t in range(1, 7):
            s = self.synth(s1_type=t, s1_beat=0.0)
            x = self.hold(s)
            left = x[0::2][SR // 4:]
            self.assertTrue(all(math.isfinite(v) for v in x), TYPES[t])
            self.assertGreater(rms(left), 0.01, TYPES[t])
            self.assertLess(max(abs(v) for v in x), 1.0, TYPES[t])
            s.e.note_off(57)
            s.render(SR // 2)
            self.assertLess(rms(s.left(4096)), 1e-4, TYPES[t])

    def test_pitched_sources_in_tune(self):
        for t, lo, hi, hz in ((2, 100.0, 120.0, 110.0), (5, 200.0, 240.0, 220.0), (3, 200.0, 240.0, 220.0)):
            s = self.synth(s1_type=t, s1_beat=0.0, s1_tone=0.0)
            x = self.hold(s)[0::2][SR // 4:]
            self.assertLess(abs(cents(peak_hz(x, lo, hi), hz)), 8, TYPES[t])   # the organ's 16' is the octave below

    def test_octave_interval_and_a_second_source(self):
        s = self.synth(s1_type=5, s1_beat=0.0, s1_tone=0.0, s1_octave=1, s1_interval=7)
        x = self.hold(s)[0::2][SR // 4:]
        hz = 440 * 2 ** (7 / 12)
        self.assertLess(abs(cents(peak_hz(x, hz * 0.95, hz * 1.05), hz)), 8)
        both = self.synth(s1_type=5, s2_type=5, s2_octave=-1, s1_beat=0.0, s2_beat=0.0)
        y = self.hold(both)[0::2][SR // 4:]
        self.assertLess(abs(cents(peak_hz(y, 100.0, 120.0), 110.0)), 8)

    def test_beat_and_spread_make_stereo(self):
        mono = self.hold(self.synth(s1_type=5, s1_beat=0.0, s1_spread=0.0))
        wide = self.hold(self.synth(s1_type=5, s1_beat=12.0, s1_spread=1.0))
        side = lambda x: sum((a - b) ** 2 for a, b in zip(x[0::2], x[1::2]))
        self.assertLess(side(mono), 1e-6)
        self.assertGreater(side(wide), 1.0)

    def test_grain_and_freeze(self):
        g = self.synth(s1_type=2, s1_mode=1, grain_size=120.0, grain_density=4.0)
        x = self.hold(g, n=SR * 2)
        self.assertGreater(rms(x[SR:]), 0.01)
        f = self.synth(s1_type=2, s1_mode=2, grain_scatter=0.8)
        f.e.note_on(57, 0.9)
        f.render(SR // 4)
        self.assertLess(f.e.readout(f.slot.index, 3), 1.0)          # still listening
        f.render(SR)
        self.assertEqual(f.e.readout(f.slot.index, 3), 1.0)         # full: frozen
        later = f.render(SR * 2)
        self.assertGreater(min(self.windows(later[0::2])), 0.005)   # and it holds
        self.assertTrue(all(math.isfinite(v) for v in later))

    def test_samples(self):
        n = SR
        tone = [0.5 * math.sin(2 * math.pi * 261.63 * i / SR) for i in range(n)]
        buf = (C.c_float * (4 + n))(7300.0, 1.0, 60.0, float(SR), *tone)
        s = self.synth(s1_type=8, s1_beat=0.0)                       # SAMPLE 2
        s.e.load_sample(s.slot.index, buf, len(buf), float(SR))
        self.assertAlmostEqual(s.e.readout(s.slot.index, 11), 1.0, places=3)
        x = self.hold(s, note=72, n=SR * 2)[0::2]                    # an octave over its root, and past its end
        self.assertLess(abs(cents(peak_hz(x[SR // 2:SR], 500.0, 560.0), 523.25)), 8)
        self.assertGreater(min(self.windows(x[SR:], 4)), 0.05)      # looping, no gap
        grains = self.synth(s1_type=8, s1_mode=1, grain_position=0.5)
        grains.e.load_sample(grains.slot.index, buf, len(buf), float(SR))
        y = self.hold(grains, note=60)[0::2][SR // 4:]
        self.assertLess(abs(cents(peak_hz(y, 240.0, 280.0), 261.63)), 15)
        empty = self.synth(s1_type=9)                                # SAMPLE 3: nothing loaded, nothing heard
        self.assertLess(rms(self.hold(empty)), 1e-6)
        bad = (C.c_float * 8)(7300.0, 7.0, 60.0, 48000.0, 0, 0, 0, 0)
        with self.assertRaises(NativeError):
            s.e.load_sample(s.slot.index, bad, 8, float(SR))

    def test_comb_filter_and_lfos(self):
        plain = self.hold(self.synth(s1_type=6, s1_tone=0.2))[0::2][SR // 4:]
        comb = self.hold(self.synth(s1_type=6, s1_tone=0.2, comb_mix=1.0, comb_feedback=0.95, comb_tune=12.0))[0::2][SR // 4:]
        self.assertNotAlmostEqual(rms(plain), rms(comb), places=3)
        dull = self.hold(self.synth(s1_type=3, filter_cutoff=300.0))[0::2][SR // 4:]
        self.assertLess(rms(dull), rms(self.hold(self.synth(s1_type=3))[0::2][SR // 4:]))
        swell = self.synth(s1_type=5, lfo1_rate=2.0, lfo1_swell=1.0)
        w = self.windows(self.hold(swell, n=SR * 2)[0::2][SR // 2:], 12)
        self.assertGreater(max(w) / max(min(w), 1e-6), 2.0)             # breathing
        self.assertGreater(swell.e.readout(swell.slot.index, 1), -1.01)

    def test_beds_alone(self):
        for b in range(1, 17):
            s = self.synth(s1_type=0, **{f"bed{b}_level": 1.0, f"bed{b}_tone": 0.9})
            x = s.render(SR * 3)                                         # no key held
            self.assertTrue(all(math.isfinite(v) for v in x), b)
            self.assertLess(max(abs(v) for v in x), 1.0, b)
            self.assertGreater(rms(x), 1e-4, b)

    def test_delay_reverb_shimmer_tape(self):
        dry = self.synth(s1_type=5)
        self.hold(dry, n=SR // 2)
        dry.e.note_off(57)
        dry.render(SR // 4)
        self.assertLess(rms(dry.render(SR // 4)), 1e-4)
        wet = self.synth(s1_type=5, reverb_mix=0.6, reverb_decay=6.0, reverb_shimmer=0.7, delay_mix=0.5,
                         tape_drive=0.6, tape_wow=0.8)
        self.hold(wet, n=SR // 2)
        wet.e.note_off(57)
        wet.render(SR // 4)
        tail = wet.render(SR)
        self.assertGreater(rms(tail), 0.002)                             # it rings on
        self.assertTrue(all(math.isfinite(v) for v in tail))
        self.assertLess(max(abs(v) for v in tail), 1.0)
        long = wet.render(SR * 30)
        self.assertLess(rms(long[-SR:]), rms(tail))                      # and dies away

    def test_everything_on_is_affordable(self):
        p = {"s1_type": 1, "s2_type": 2, "s3_type": 3, "s3_mode": 1, "s4_type": 5, "s4_mode": 2, "s3_level": 0.5,
             "s4_level": 0.5, "comb_mix": 0.3, "reverb_mix": 0.5, "reverb_shimmer": 0.5, "delay_mix": 0.3,
             "tape_wow": 0.5, "tape_drive": 0.4, "lfo1_pitch": 0.1, "lfo2_filter": 0.3}
        p.update({f"bed{b}_level": 0.4 for b in range(1, 17)})
        s = self.synth(**p)
        for n in (45, 52, 57, 64):
            s.e.note_on(n, 0.8)
        t0 = time.perf_counter()
        x = s.render(SR * 2)
        took = (time.perf_counter() - t0) / 2
        self.assertTrue(all(math.isfinite(v) for v in x))
        self.assertLessEqual(max(abs(v) for v in x), 1.0)
        self.assertLess(took, 1.0, f"{took:.2f} of real time")
        print(f"\n  drone, everything on, four notes: {100 * took:.0f}% of a core")


if __name__ == "__main__":
    unittest.main()


from test_screens import PrismoCase


class DroneInTheApp(PrismoCase):
    def test_a_sample_found_by_ear_kept_with_the_project(self):
        import tempfile
        import wave
        import array
        from pathlib import Path
        self.audio.load_plugin("pk_prismo_instruments")
        self.audio.add("drone", "dr")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "hum.wav"
            pcm = array.array("h", (int(12000 * math.sin(2 * math.pi * 220.0 * i / SR)) for i in range(SR)))
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())
            self.assertEqual(self.prismo.drone.load_sample("dr", path, 2), 57)          # heard: A3
            self.assertEqual(self.prismo.drone.load_sample("dr", path, 3, root=60), 60)
            with self.assertRaises(ValueError):
                self.prismo.drone.load_sample("dr", path, 5)
            dumped = self.prismo.drone.dump()
            self.assertEqual(sorted(dumped), ["dr:2", "dr:3"])
            self.prismo.drone.samples.clear()
            self.prismo.drone.load({"dr:2": {"path": str(path), "root": 57}})
            self.assertEqual(self.prismo.drone.samples["dr:2"][1], 57)
            slot = self.audio.engine.slot("dr").index
            self.assertAlmostEqual(self.audio.engine.readout(slot, 11), 1.0, places=2)
