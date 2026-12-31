"""Prism, all of it: a third oscillator, samples and multisamples on any of
them, warps, sampled noise, every filter kind, ENV 4 with hold and curves,
ten LFOs (drawn, chaotic, once), 32 routes with AUX, CURVE and BIPOLAR, the
eight-slot effects rack and the device's limits; and in the app, the
extras kept in projects and presets."""
import array
import ctypes as C
import json
import math
import tempfile
import time
import unittest
import wave
from pathlib import Path

from test_engines import SR, Synth
from test_screens import AppCase
from test_string import peak_hz, rms

from pocketry.audio.host.native import NativeError
from pocketry.prismo import Prismo

SRC = "OFF|ENV 1|ENV 2|ENV 3|LFO 1|LFO 2|LFO 3|LFO 4|VELOCITY|KEY|MACRO 1|MACRO 2|MACRO 3|MACRO 4|NOTE RANDOM|ENV 4|LFO 5|LFO 6|LFO 7|LFO 8|LFO 9|LFO 10|MACRO 5|MACRO 6|MACRO 7|MACRO 8|PRESSURE|PITCH BEND|NOTE RANDOM 2|SLIDE|RISE|FALL|MOD WHEEL|ALTERNATE|ONE".split("|")
FX = "OFF|REVERB|DELAY|CHORUS|FLANGER|PHASER|COMP|MULTIBAND|EQ|DISTORTION|FILTER|DIMENSION|FREQ SHIFT|UTILITY|CONVOLVE|HALL".split("|")
WARPS = "OFF|BEND|SYNC|PWM|ASYM|MIRROR|FLIP|QUANTIZE|PHASE DIST|SELF FM|FM|AM|RING|FOLD|DRIVE|LOW-PASS|HIGH-PASS|EVEN/ODD|DEEP FM".split("|")
FILTERS = "OFF|LOW 12|LOW 24|HIGH 12|HIGH 24|BAND|NOTCH|COMB|LOW 6|LOW 18|BAND 24|PEAK|ALLPASS|FORMANT|LADDER|COMB-|DIFFUSE|RING".split("|")


def dest(name):
    from test_prism_full import DESTS
    return DESTS.index(name)


DESTS = ("OFF|A LEVEL|A PITCH|A FINE|A POSITION|A WARP|A DETUNE|A PAN|B LEVEL|B PITCH|B FINE|B POSITION|B WARP|"
         "B DETUNE|B PAN|SUB LEVEL|NOISE LEVEL|F1 CUTOFF|F1 RESO|F1 DRIVE|F1 MIX|F2 CUTOFF|F2 RESO|F2 DRIVE|F2 MIX|"
         "LFO 1 RATE|LFO 2 RATE|LFO 3 RATE|LFO 4 RATE|AMP|PAN|PITCH|C LEVEL|C PITCH|C FINE|C POSITION|C WARP|"
         "C DETUNE|C PAN|A WARP 2|B WARP 2|C WARP 2|F1 VAR|F2 VAR|LFO 5 RATE|LFO 6 RATE|LFO 7 RATE|LFO 8 RATE|"
         "LFO 9 RATE|LFO 10 RATE|ENV 2 ATTACK|ENV 2 DECAY|ENV 2 SUSTAIN|ENV 2 RELEASE|ENV 3 ATTACK|ENV 3 DECAY|"
         "ENV 3 SUSTAIN|ENV 3 RELEASE|ENV 4 ATTACK|ENV 4 DECAY|ENV 4 SUSTAIN|ENV 4 RELEASE|A START|B START|C START|"
         "FX 1 MIX|FX 2 MIX|FX 3 MIX|FX 4 MIX|FX 5 MIX|FX 6 MIX|FX 7 MIX|FX 8 MIX|FX 1 A|FX 2 A|FX 3 A|FX 4 A|"
         "FX 5 A|FX 6 A|FX 7 A|FX 8 A|FX 1 B|FX 2 B|FX 3 B|FX 4 B|FX 5 B|FX 6 B|FX 7 B|FX 8 B").split("|")
QUIET_FX = {f"fx{n}_type": 0 for n in range(1, 9)}


def tone_at(x, hz, sr=SR):
    """How much of x is at hz (Goertzel), as an amplitude."""
    k = 2 * math.cos(2 * math.pi * hz / sr)
    a = b = 0.0
    for v in x:
        a, b = v + k * a - b, a
    return math.sqrt(max(0.0, a * a + b * b - k * a * b)) / len(x)


def sine(hz, seconds, sr=SR, amp=0.8):
    return [amp * math.sin(2 * math.pi * hz * i / sr) for i in range(int(seconds * sr))]


class Full(unittest.TestCase):
    def synth(self, **params):
        s = Synth("prism", **params)
        self.addCleanup(s.close)
        return s

    def play(self, s, note=57, n=SR // 2, vel=0.9):
        s.e.note_on(note, vel)
        return s.left(n)

    def load(self, s, data):
        buf = (C.c_float * len(data))(*data)
        s.e.load_sample(s.slot.index, buf, len(data), float(SR))

    def finite_and_heard(self, x, what, least=0.003):
        self.assertTrue(all(math.isfinite(v) for v in x), what)
        self.assertGreater(rms(x), least, what)
        self.assertLess(max(abs(v) for v in x), 4.0, what)

    # -- oscillators --------------------------------------------------------------------
    def test_a_third_oscillator(self):
        s = self.synth(a_level=0.0, c_level=0.8, c_octave=1, f1_type=0)
        x = self.play(s, 57, SR // 2)[SR // 10:]
        self.assertAlmostEqual(peak_hz(x, 300, 1500), 440.0, delta=8)   # note 57 is 220 Hz
        self.assertEqual(s.e.readout(s.slot.index, 5), 64)

    def test_an_oscillator_keeps_to_its_keys(self):
        s = self.synth(a_level=0.0, c_level=0.8, c_key_lo=70, f1_type=0)
        self.assertLess(rms(self.play(s, 57, SR // 4)), 1e-5)      # below C's keys: nothing
        s.e.all_notes_off()
        s.left(SR // 2)
        self.finite_and_heard(self.play(s, 72, SR // 4), "in its keys")

    def test_sixteen_copies_and_the_devices_limit(self):
        s = self.synth(a_unison=16, a_detune=40, f1_type=0)
        wide = self.play(s, 57, SR // 4)
        self.finite_and_heard(wide, "16 copies")
        s.e.all_notes_off()
        s.left(SR // 2)
        self.load(s, [7195.0, 1.0, 1.0])  # a handheld that plays one copy: detune no longer beats
        x = self.play(s, 57, SR // 2)[SR // 10:]
        windows = [rms(x[i:i + 2400]) for i in range(0, len(x) - 2400, 2400)]
        self.assertLess(max(windows) - min(windows), 0.02)

    def test_every_warp_sounds_and_changes_it(self):
        base = None
        for mode in range(len(WARPS)):
            s = self.synth(a_warp_mode=mode, a_warp=0.6, b_level=0.4, f1_type=0, a_random=0.0, b_random=0.0)
            x = self.play(s, 57, SR // 4)
            self.finite_and_heard(x, WARPS[mode])
            if mode == 0:
                base = x
            elif mode not in (WARPS.index("LOW-PASS"), WARPS.index("HIGH-PASS"), WARPS.index("QUANTIZE")):
                self.assertGreater(max(abs(a - b) for a, b in zip(x, base)), 0.01, WARPS[mode])
        s = self.synth(a_warp_mode=0, a_warp2_mode=WARPS.index("SYNC"), a_warp2=0.8, f1_type=0)
        self.finite_and_heard(self.play(s), "second warp")

    def test_a_silent_sub_or_noise_still_drives_a_warp(self):
        plain = self.play(self.synth(f1_type=0, a_random=0.0, sub_level=0.0, noise_level=0.0), 57, SR // 4)
        for src in (3, 4):  # SUB, NOISE: out of the mix, but there for the warp
            s = self.synth(f1_type=0, a_random=0.0, sub_level=0.0, noise_level=0.0,
                           a_warp_mode=WARPS.index("FM"), a_warp=0.6, a_warp_src=src)
            x = self.play(s, 57, SR // 4)
            self.finite_and_heard(x, f"warp from {src}")
            self.assertGreater(max(abs(a - b) for a, b in zip(x, plain)), 0.01, src)

    def test_granular_grains_of_a_sample(self):
        snd = sine(261.63, 2.0)                         # middle C, two seconds
        zone = [7191.0, 0.0, 1.0, 60, 0, 127, 0.0, 1.0, 0, len(snd), SR] + snd
        s = self.synth(a_type=2, a_level=0.8, f1_type=0, a_position=0.5, a_warp=0.0, a_warp2=0.4)
        self.load(s, zone)
        x = self.play(s, 72, SR)                        # an octave up, the grains as long as it's held
        self.finite_and_heard(x[SR // 2:], "grains, long after the sample would have ended at this speed")
        self.assertAlmostEqual(peak_hz(x[SR // 4:], 300, 800), 523.25, delta=10)
        sparse = self.synth(a_type=2, a_level=0.8, f1_type=0, a_warp=-1.0, a_warp2=-1.0)   # 10 ms, 2 a second
        self.load(sparse, zone)
        y = self.play(sparse, 60, SR)
        blocks = [rms(y[i:i + 480]) for i in range(0, len(y) - 480, 480)]
        self.assertGreater(sum(b < 1e-4 for b in blocks) / len(blocks), 0.8)    # mostly gaps between grains

    def test_spectral_plays_a_sound_at_any_pitch(self):
        low = sine(220.0, 1.0)                          # its first half A3 ...
        both = [a + 0.5 * math.sin(2 * math.pi * 660.0 * i / SR) * (i > len(low) // 2) for i, a in enumerate(low)]
        s = self.synth(a_type=3, a_level=0.8, f1_type=0, a_position=0.0)   # ... the second adds the fifth up an octave
        self.load(s, [7191.0, 0.0, 1.0, 57, 0, 127, 0.0, 1.0, 0, len(both), SR] + both)
        self.assertEqual(s.e.readout(s.slot.index, 26), 64.0)
        x = self.play(s, 69, SR // 2)                   # 440 Hz: the sound's own pitch left behind
        self.assertAlmostEqual(peak_hz(x[SR // 10:], 300, 1000), 440.0, delta=8)
        thirds = lambda v: tone_at(v, 1320.0)
        s.e.all_notes_off()
        s.left(SR // 4)
        s.set(a_position=1.0)
        y = self.play(s, 69, SR // 2)
        self.assertGreater(thirds(y[SR // 10:]), 3 * thirds(x[SR // 10:]))       # the scan reaches the added harmonic

    def test_scan_moves_grains_and_frames_through_the_sample(self):
        low = sine(220.0, 1.0)                          # A3, then the fifth up an octave joins half way
        both = [a + 0.5 * math.sin(2 * math.pi * 660.0 * i / SR) * (i > len(low) // 2) for i, a in enumerate(low)]
        for kind in (3, 2):                             # SPECTRAL, GRANULAR
            held = self.synth(a_type=kind, a_level=0.8, f1_type=0, a_position=0.0)
            moving = self.synth(a_type=kind, a_level=0.8, f1_type=0, a_position=0.0, a_scan=1.0)
            for s in (held, moving):
                self.load(s, [7191.0, 0.0, 1.0, 57, 0, 127, 0.0, 1.0, 0, len(both), SR] + both)
            x, y = self.play(held, 57, SR), self.play(moving, 57, SR)
            late = slice(int(0.7 * SR), SR)              # by now a real-time scan is in the second half
            self.assertGreater(tone_at(y[late], 660.0), 3 * tone_at(x[late], 660.0), kind)

    def test_a_sample_on_an_oscillator(self):
        s = self.synth(a_type=1, a_level=0.8, f1_type=0, a_loop=0)
        snd = sine(261.63, 0.5)                         # middle C, half a second
        self.load(s, [7191.0, 0.0, 1.0, 60, 0, 127, 0.0, 1.0, 0, len(snd), SR] + snd)
        self.assertEqual(s.e.readout(s.slot.index, 7), 1)
        x = self.play(s, 72, SR)                        # an octave up: twice as fast, done in a quarter second
        self.assertAlmostEqual(peak_hz(x[2400:9600], 300, 800), 523.25, delta=8)
        self.assertLess(rms(x[SR // 2:]), 1e-4)          # LOOP OFF: it ends
        s.e.all_notes_off()
        s.left(SR // 2)
        s.set(a_loop=1, a_loop_start=0.2, a_loop_end=0.8)
        x = self.play(s, 72, SR)
        self.assertGreater(rms(x[SR // 2:]), 0.05)       # LOOP ON: it goes on
        s.set(a_keytrack=0)
        s.e.all_notes_off()
        s.left(SR // 2)
        x = self.play(s, 72, SR // 2)
        self.assertAlmostEqual(peak_hz(x[2400:], 150, 800), 261.63, delta=6)   # KEYTRACK OFF: its own pitch

    def test_a_multisample_picks_by_key_and_velocity(self):
        s = self.synth(a_type=1, a_level=0.8, f1_type=0, a_loop=1)
        lo, hi = sine(220.0, 0.3), sine(1000.0, 0.3)
        recs = [57, 0, 70, 0.0, 1.0, 0, len(lo), SR, 84, 71, 127, 0.0, 1.0, len(lo), len(hi), SR]
        self.load(s, [7191.0, 0.0, 2.0] + recs + lo + hi)
        self.assertEqual(s.e.readout(s.slot.index, 7), 2)
        self.assertAlmostEqual(peak_hz(self.play(s, 57, SR // 4)[2400:], 100, 2000), 220.0, delta=5)
        s.e.all_notes_off()
        s.left(SR // 2)
        self.assertAlmostEqual(peak_hz(self.play(s, 84, SR // 4)[2400:], 100, 2000), 1000.0, delta=12)

    def test_a_transposed_multisample_reads_the_zone_it_sounds_in(self):
        s = self.synth(a_type=1, a_level=0.8, f1_type=0, a_loop=1, a_octave=-1)
        lo, hi = sine(220.0, 0.3), sine(1000.0, 0.3)   # the zones' own sounds, each at its root
        recs = [57, 0, 70, 0.0, 1.0, 0, len(lo), SR, 84, 71, 127, 0.0, 1.0, len(lo), len(hi), SR]
        self.load(s, [7191.0, 0.0, 2.0] + recs + lo + hi)
        # key 84 an octave down sounds 72: still the upper zone, its 1000 Hz at half speed
        self.assertAlmostEqual(peak_hz(self.play(s, 84, SR // 4)[2400:], 100, 2000), 500.0, delta=8)
        s.e.all_notes_off()
        s.left(SR // 2)
        # key 81 sounds 69: the lower zone's sound at its own speed, not the upper one slowed
        self.assertAlmostEqual(peak_hz(self.play(s, 81, SR // 4)[2400:], 100, 2000), 440.0, delta=8)

    def test_a_stereo_sample_keeps_its_two_sides(self):
        s = self.synth(a_type=1, a_level=0.8, f1_type=0, a_loop=1, a_random=0.0)
        mid = sine(261.63, 0.5)
        self.load(s, [7191.0, 0.0, 1.0, 60, 0, 127, 0.0, 1.0, 0, len(mid), SR] + mid)
        s.e.note_on(60, 0.9)
        x = s.render(SR // 4)
        self.assertAlmostEqual(rms(x[4800::2]), rms(x[4801::2]), delta=1e-4)    # mixed down: the same both sides
        s.e.all_notes_off()
        s.left(SR // 2)
        self.load(s, [7200.0, 0.0] + [0.5 * v for v in mid])                    # its side: left 1.5, right 0.5
        s.e.note_on(60, 0.9)
        x = s.render(SR // 4)
        self.assertAlmostEqual(rms(x[4800::2]) / rms(x[4801::2]), 3.0, delta=0.05)
        with self.assertRaises(NativeError):                                     # a side of another length is refused
            self.load(s, [7200.0, 0.0] + mid[:100])
        self.load(s, [7191.0, 0.0, 1.0, 60, 0, 127, 0.0, 1.0, 0, len(mid), SR] + mid)   # a new sample drops it
        s.e.note_on(60, 0.9)
        x = s.render(SR // 4)
        self.assertAlmostEqual(rms(x[4800::2]), rms(x[4801::2]), delta=1e-4)

    def test_deep_fm_goes_eight_times_as_far(self):
        def bright(**k):
            s = self.synth(a_level=0.8, f1_type=0, a_random=0.0, sub_level=0.0, a_warp_src=3, **k)
            x = self.play(s, 57, SR // 2)[SR // 10:]
            return rms([b - a for a, b in zip(x, x[1:])]) / rms(x)   # more highs, more change a sample
        fm, deep = bright(a_warp_mode=WARPS.index("FM"), a_warp=0.8), bright(a_warp_mode=WARPS.index("DEEP FM"), a_warp=0.1)
        self.assertAlmostEqual(deep, fm, delta=0.02 * fm)                        # 0.1 x 4 cycles = 0.8 x 0.5
        self.assertGreater(bright(a_warp_mode=WARPS.index("DEEP FM"), a_warp=0.6), 2 * fm)

    def test_drift_lets_each_unison_copy_wander(self):
        def line(**k):   # how much of the sound sits right on the outer copy's own pitch
            s = self.synth(a_level=0.8, f1_type=0, a_random=0.0, a_unison=4, a_detune=30.0, **k)
            x = self.play(s, 57, 2 * SR)[SR // 2:]
            return tone_at(x, 220.0 * 2 ** (30 / 1200)) / rms(x)
        self.assertLess(line(drift=20.0), 0.7 * line())           # still: a line there; wandering: smeared about it
        s = self.synth(a_level=0.8, f1_type=0, drift=30.0)        # one copy wanders too, and stays in tune on the whole
        self.assertAlmostEqual(peak_hz(self.play(s, 57, SR)[2400:], 150, 300), 220.0, delta=4)

    def test_noise_from_a_sample(self):
        s = self.synth(a_level=0.0, noise_level=1.0, noise_type=1, f1_type=0)
        snd = sine(700.0, 0.4)
        self.load(s, [7192.0, float(SR)] + snd)
        x = self.play(s, 60, SR // 2)
        self.assertAlmostEqual(peak_hz(x[2400:], 200, 2000), 700.0, delta=10)
        s.set(noise_pitch=1)
        s.e.all_notes_off()
        s.left(SR // 2)
        x = self.play(s, 72, SR // 2)                   # NOISE PITCH: up an octave with the key
        self.assertAlmostEqual(peak_hz(x[2400:], 200, 2000), 1400.0, delta=20)

    def test_a_velocity_between_layers_takes_the_nearer(self):
        """A velocity in no layer's range (0.8 between a layer to 101 and one from 102, say) plays
        the layer nearest in velocity on that key, not whichever zone happens to come first."""
        lo, hi = sine(220.0, 0.5), sine(440.0, 0.5)
        n = len(lo)
        s = self.synth(a_type=1, a_level=0.8, f1_type=0, a_loop=1, a_random=0.0)
        self.load(s, [7191.0, 0.0, 2.0, 57, 0, 127, 0.0, 0.4, 0, n, SR, 57, 0, 127, 0.6, 1.0, n, n, SR] + lo + hi)
        self.assertAlmostEqual(peak_hz(self.play(s, 57, SR // 2, vel=0.55)[2400:], 100, 1000), 440.0, delta=8)
        s.e.all_notes_off()
        s.left(SR // 2)
        self.assertAlmostEqual(peak_hz(self.play(s, 57, SR // 2, vel=0.45)[2400:], 100, 1000), 220.0, delta=8)

    def test_a_stereo_noise_keeps_its_width(self):
        """A noise sample goes in mixed down; its side (7201) beside it puts the width back, as
        Serum plays a noise's two channels (t406). A new noise drops it; another length is refused."""
        s = self.synth(a_level=0.0, noise_level=1.0, noise_type=1, f1_type=0)
        mid = sine(700.0, 0.4)
        self.load(s, [7192.0, float(SR)] + mid)
        s.e.note_on(60, 0.9)
        x = s.render(SR // 4)
        self.assertAlmostEqual(rms(x[4800::2]), rms(x[4801::2]), delta=1e-4)
        s.e.all_notes_off()
        s.left(SR // 2)
        self.load(s, [7201.0, 0.0] + [0.5 * v for v in mid])                  # left 1.5, right 0.5
        s.e.note_on(60, 0.9)
        x = s.render(SR // 4)
        self.assertAlmostEqual(rms(x[4800::2]) / rms(x[4801::2]), 3.0, delta=0.05)
        with self.assertRaises(NativeError):
            self.load(s, [7201.0, 0.0] + mid[:100])
        s.e.all_notes_off()
        s.left(SR // 2)
        self.load(s, [7192.0, float(SR)] + mid)
        s.e.note_on(60, 0.9)
        x = s.render(SR // 4)
        self.assertAlmostEqual(rms(x[4800::2]), rms(x[4801::2]), delta=1e-4)

    def test_voices_on_worker_threads_sound_the_same(self):
        patch = dict(a_unison=12, b_level=0.5, b_unison=8, c_level=0.4, c_warp_mode=WARPS.index("FM"), c_warp=0.4,
                     noise_level=0.2, f1_type=FILTERS.index("LADDER"), fx1_type=FX.index("REVERB"))
        outs = []
        for workers in (0, 3, 1):
            s = self.synth(**patch)
            if workers:
                self.load(s, [7195.0, 16.0, 4.0, float(workers)])
            for n in (48, 52, 55, 59, 62, 66):
                s.e.note_on(n, 0.8)
            outs.append(s.render(SR // 2))
        for other in outs[1:]:
            self.assertLess(max(abs(a - b) for a, b in zip(outs[0], other)), 1e-4)
        self.assertGreater(rms(outs[0]), 0.01)
        s = self.synth(**patch)                                      # workers come and go while it plays
        for workers in (2, 0, 4, 1):
            self.load(s, [7195.0, 16.0, 4.0, float(workers)])
            s.e.note_on(50 + workers, 0.8)
            self.finite_and_heard(s.left(SR // 8), f"{workers} workers")

    # -- filters, envelopes, LFOs, routes ---------------------------------------------------
    def test_every_filter_kind(self):
        outs = {}
        for t in range(1, len(FILTERS)):
            s = self.synth(f1_type=t, f1_cutoff=900.0, f1_reso=0.5, f1_var=0.3, f1_spread=0.2)
            x = self.play(s, 69, SR // 3)
            self.finite_and_heard(x, FILTERS[t], least=0.001)
            outs[t] = x
        f = FILTERS.index("FORMANT")
        s = self.synth(f1_type=f, f1_var=0.9, f1_cutoff=900.0, f1_reso=0.5, f1_spread=0.2)
        self.assertGreater(max(abs(a - b) for a, b in zip(self.play(s, 69, SR // 3), outs[f])), 0.01)  # another vowel

    def test_osc_routes_past_the_filter(self):
        s = self.synth(f1_type=1, f1_cutoff=20.0, f1_reso=0.0)
        shut = rms(self.play(s, 57, SR // 4)[2400:])
        s2 = self.synth(f1_type=1, f1_cutoff=20.0, f1_reso=0.0, a_route=3)   # DIRECT
        self.assertGreater(rms(self.play(s2, 57, SR // 4)[2400:]), shut * 20)

    def test_env4_holds_and_curves(self):
        common = dict(f1_type=0, mod1_source=SRC.index("ENV 4"), mod1_dest=DESTS.index("AMP"), mod1_amount=-1.0,
                      env4_attack=1.0, env4_decay=50.0, env4_sustain=1.0)
        s = self.synth(env4_hold=300.0, **common)        # AMP pulled to nothing while ENV 4 is held up
        x = self.play(s, 57, SR // 2)
        self.assertLess(rms(x[2400:SR // 4]), 0.005)
        s = self.synth(env4_hold=0.0, env4_sustain=0.0, **{k: v for k, v in common.items() if k != "env4_sustain"})
        x = self.play(s, 57, SR // 2)
        self.assertGreater(rms(x[SR // 4:]), 0.02)        # decayed away, the AMP comes back

    def test_ten_lfos_drawn_chaos_and_once(self):
        s = self.synth(f1_type=0, lfo9_shape=7, lfo9_rate=2.0, lfo9_mode=0, mod1_source=SRC.index("LFO 9"),
                       mod1_dest=DESTS.index("AMP"), mod1_amount=0.5)
        self.load(s, [7193.0, 8.0] + [1.0] * 16)          # LFO 9 drawn flat at the top: a steady 1.5x
        steady = self.play(s, 57, SR // 2)[SR // 10:]
        windows = [rms(steady[i:i + 4800]) for i in range(0, len(steady) - 4800, 4800)]
        self.assertLess(max(windows) - min(windows), 0.01)
        for shape in (8, 9):                               # LORENZ, ROSSLER: bounded, moving
            s = self.synth(f1_type=0, lfo10_shape=shape, lfo10_rate=4.0, mod1_source=SRC.index("LFO 10"),
                           mod1_dest=DESTS.index("A PITCH"), mod1_amount=0.05)
            self.finite_and_heard(self.play(s, 57, SR), f"shape {shape}")
        s = self.synth(f1_type=0, lfo5_shape=2, lfo5_mode=2, lfo5_rate=10.0, mod1_source=SRC.index("LFO 5"),
                       mod1_dest=DESTS.index("AMP"), mod1_amount=-0.9)
        x = self.play(s, 57, SR)                           # ONCE: a ramp up, then held at the top: quiet
        self.assertLess(rms(x[SR // 2:]), rms(x[:2400]) * 0.5)

    def test_routes_aux_bipolar_curve(self):
        base = dict(f1_type=0, mod32_source=SRC.index("VELOCITY"), mod32_dest=DESTS.index("AMP"), mod32_amount=-1.0)
        s = self.synth(**base)
        cut = rms(self.play(s, 57, SR // 4, vel=1.0)[2400:])
        s = self.synth(mod32_aux=SRC.index("MACRO 8"), macro8=0.0, **base)   # scaled by a macro at 0: nothing
        whole = rms(self.play(s, 57, SR // 4, vel=1.0)[2400:])
        self.assertGreater(whole, cut + 0.02)
        s = self.synth(mod32_bipolar=1, **base)          # velocity 0.5 made 0: nothing
        mid = rms(self.play(s, 57, SR // 4, vel=0.5)[2400:])
        s = self.synth(**base)
        self.assertGreater(mid, rms(self.play(s, 57, SR // 4, vel=0.5)[2400:]) * 1.2)
        linear = rms(self.synth(**base) and self.play(self.synth(**base), 57, SR // 4, vel=0.5)[2400:])
        s = self.synth(mod32_curve=1.0, **base)          # bent up: 0.5 counts for more (0.5 ** 0.25), so more is cut
        self.assertLess(rms(self.play(s, 57, SR // 4, vel=0.5)[2400:]), linear * 0.8)

    # -- the rack ------------------------------------------------------------------------------
    def test_every_effect(self):
        for t in range(1, len(FX)):
            s = self.synth(f1_type=0, fx1_type=t, fx1_mix=0.7)
            x = self.play(s, 57, SR // 3)
            self.finite_and_heard(x, FX[t], least=0.001)

    def test_reverb_and_delay_ring_on(self):
        s = self.synth(f1_type=0, fx1_type=FX.index("REVERB"), fx1_mix=0.5, fx1_b=0.6, env_release=10.0)
        self.play(s, 57, SR // 4)
        s.e.note_off(57)
        s.left(SR // 10)
        self.assertGreater(rms(s.left(SR // 4)), 0.002)
        s = self.synth(f1_type=0, fx3_type=FX.index("DELAY"), fx3_mix=1.0, fx3_a=math.log(300 / 1) / math.log(2000),
                       fx3_c=0.0, fx3_d=1.0, fx3_f=0.0, env_release=5.0, env_attack=0.5)
        s.e.note_on(57, 0.9)
        s.left(480)
        s.e.note_off(57)
        x = s.left(SR // 2)
        loud = [i for i, v in enumerate(x) if abs(v) > 0.02]
        self.assertTrue(loud)
        self.assertAlmostEqual(loud[-1] / SR, 0.31, delta=0.03)    # one echo, 300 ms on

    def test_the_hall_starts_at_once_rings_on_and_damps(self):
        """HALL lets the sound through at once (Serum's does for its first 30-40 ms), rings on
        after it, and DAMP takes the highs out of the tail."""
        def tail(damp):
            s = self.synth(f1_type=0, fx1_type=FX.index("HALL"), fx1_mix=1.0, fx1_b=0.6, fx1_c=damp, fx1_d=0.0,
                           env_release=0.01)
            head = self.play(s, 69, SR // 20)
            s.e.note_off(69)
            s.left(SR // 10)
            return head, s.left(SR // 4)
        head, t0 = tail(0.0)
        self.assertGreater(rms(head), 0.01)
        self.assertGreater(rms(t0), 0.002)
        hi = lambda x: rms([b - a for a, b in zip(x, x[1:])])
        _, t1 = tail(1.0)
        self.assertLess(hi(t1) / rms(t1), hi(t0) / rms(t0))

    def test_a_small_hall_smears_the_notes_it_rings(self):
        """At SIZE 0 the lines drift far and fast, so the tail is a wash rather than the notes
        played (Serum's small hall: t406); at half its notes still stand out."""
        import numpy as np
        def peaks(size):
            s = self.synth(f1_type=0, fx1_type=FX.index("HALL"), fx1_mix=1.0, fx1_a=size, fx1_b=0.4, fx1_d=0.0,
                           env_release=0.01)
            self.play(s, 64, SR // 20)
            s.e.note_off(64)
            s.left(SR // 10)
            x = np.array(s.left(SR // 2))
            S = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
            f = np.fft.rfftfreq(len(x), 1 / SR)
            f0 = 329.63
            on = sum(S[(f > f0 * (h - 0.06)) & (f < f0 * (h + 0.06))].sum() for h in range(1, 7))
            off = sum(S[(f > f0 * (h + 0.25)) & (f < f0 * (h + 0.75))].sum() for h in range(1, 7))
            return 10 * np.log10(on / off)
        self.assertLess(peaks(0.0), peaks(0.5) - 6)

    def test_the_distortions_low_pass_cuts_the_top(self):
        hi = lambda x: rms([b - a for a, b in zip(x, x[1:])])
        def top(g):
            s = self.synth(f1_type=0, fx1_type=FX.index("DISTORTION"), fx1_mix=1.0, fx1_a=0.9, fx1_g=g, fx1_h=0.75)
            x = self.play(s, 57, SR // 4)[SR // 8:]
            return hi(x) / rms(x)
        self.assertLess(top(0.3), top(0.0) * 0.5)   # a 400 Hz low-pass after the shaper

    def test_the_phaser_cuts_a_notch_for_every_two_stages(self):
        """Held still with no feedback, PHASER beside the dry is a chain of equal first-order
        allpasses: 4 stages centred on 1 kHz notch 414 Hz and 2414 Hz and leave 1 kHz whole."""
        def level(hz, **k):
            s = self.synth(f1_type=1, f1_cutoff=min(hz * 1.3, 20000.0), fx3_type=FX.index("PHASER"), fx3_b=0.0, fx3_c=0.0,
                           fx3_d=math.log(1000 / 100) / math.log(80), **k)
            note = 69 + 12 * math.log2(hz / 440)
            s.e.note_on(int(round(note)), 0.9)
            return rms(s.left(SR // 2)[SR // 4:])
        for stages_knob, notches in ((1 / 15, (414.2, 2414.2)), (3 / 15, (198.9, 668.2, 1496.6, 5027.3))):
            for hz in notches:
                dry, wet = level(hz, fx3_mix=0.0, fx3_e=stages_knob), level(hz, fx3_mix=0.5, fx3_e=stages_knob)
                self.assertLess(20 * math.log10(wet / dry), -6.0, (stages_knob, hz))
            dry, wet = level(1000.0, fx3_mix=0.0, fx3_e=stages_knob), level(1000.0, fx3_mix=0.5, fx3_e=stages_knob)
            self.assertGreater(20 * math.log10(wet / dry), 3.0)        # the dry and the copy together at the centre

    def test_grains_of_a_stereo_sample_keep_its_two_sides(self):
        s = self.synth(a_type=2, a_level=0.8, f1_type=0, a_width=0.0, a_detune=0.0)
        mid = sine(261.63, 0.5)
        self.load(s, [7191.0, 0.0, 1.0, 60, 0, 127, 0.0, 1.0, 0, len(mid), SR] + mid)
        s.e.note_on(60, 0.9)
        x = s.render(SR // 2)
        self.assertAlmostEqual(rms(x[9600::2]) / rms(x[9601::2]), 1.0, delta=0.02)   # mixed down: the same both sides
        s.e.all_notes_off()
        s.left(SR // 2)
        self.load(s, [7200.0, 0.0] + [0.5 * v for v in mid])                         # its side: left 1.5, right 0.5
        s.e.note_on(60, 0.9)
        x = s.render(SR // 2)
        self.assertAlmostEqual(rms(x[9600::2]) / rms(x[9601::2]), 3.0, delta=0.15)

    def test_a_delay_takes_the_wet_cuts_inside_its_loop(self):
        """WET LO and HI CUT are, for a delay, one gentle band every repeat goes through again: a
        low note's second echo loses a good deal more than its first, and the band's middle nothing."""
        def echoes(note, **k):
            s = self.synth(f1_type=0, fx3_type=FX.index("DELAY"), fx3_mix=1.0, fx3_a=math.log(200 / 1) / math.log(2000),
                           fx3_c=0.6, fx3_d=1.0, fx3_f=0.0, env_release=5.0, env_attack=0.5, **k)
            s.e.note_on(note, 0.9)
            s.left(2400)
            s.e.note_off(note)
            x = s.left(SR)
            return [rms(x[int(t * SR) - 2400:int(t * SR) + 2400]) for t in (0.2, 0.4)]
        low, low_cut = echoes(45), echoes(45, fx3_wlo=880.0, fx3_whi=3520.0)      # A2, well under the band
        first, second = (20 * math.log10(c / o) for c, o in zip(low_cut, low))
        self.assertLess(first, -6)
        self.assertLess(second, first - 8)                                        # again, on the way round
        mid, mid_cut = echoes(93), echoes(93, fx3_wlo=880.0, fx3_whi=3520.0)      # A6, 1760 Hz: its middle
        self.assertAlmostEqual(20 * math.log10(mid_cut[1] / mid[1]), 0.0, delta=1.5)

    def test_sources_send_the_buses_themselves(self):
        """A > BUS 1 sends oscillator A alone to bus 1; routed to NONE it is heard only through that,
        and a filter at F1 > MAIN nothing likewise."""
        base = dict(f1_type=0, b_level=0.0, c_level=0.0, sub_level=0.0, noise_level=0.0)
        loud = rms(self.play(self.synth(**base)))
        self.assertGreater(loud, 0.01)
        self.assertLess(rms(self.play(self.synth(a_route=4, **base))), 1e-6)                    # NONE: nowhere
        via = rms(self.play(self.synth(a_route=4, a_bus1=1.0, **base)))                          # but through bus 1
        self.assertAlmostEqual(20 * math.log10(via / loud), 0.0, delta=0.5)
        half = rms(self.play(self.synth(a_route=4, a_bus1=0.5, **base)))
        self.assertAlmostEqual(20 * math.log10(half / loud), -6.0, delta=0.5)
        self.assertLess(rms(self.play(self.synth(a_route=4, b_bus1=1.0, **base))), 1e-6)         # B's send is B's alone
        filt = dict(base, f1_type=1, f1_cutoff=20000.0, a_route=0)
        through = rms(self.play(self.synth(**filt)))
        self.assertLess(rms(self.play(self.synth(f1_out=0.0, **filt))), 1e-6)
        self.assertAlmostEqual(20 * math.log10(rms(self.play(self.synth(f1_out=0.0, f1_bus2=1.0, **filt))) / through), 0.0, delta=0.5)

    def test_convolution_with_an_impulse(self):
        s = self.synth(f1_type=0, fx2_type=FX.index("CONVOLVE"), fx2_mix=1.0, fx2_a=1.0, fx2_c=0.0, fx2_d=1.0, fx2_e=0.5)
        ir = [0.0] * 4800
        ir[2400] = 1.0                                    # a single tap, 50 ms in
        self.load(s, [7194.0, 1.0, 1.0, float(SR)] + ir)
        s.e.note_on(57, 0.9)
        s.left(240)
        s.e.note_off(57)
        x = s.left(SR // 4)
        loud = [i for i, v in enumerate(x) if abs(v) > 0.005]
        self.assertTrue(loud)
        self.assertGreater(loud[-1] + 240, 2400)          # the tap, late by its 50 ms (and the block)

    def test_a_long_impulse_rings_to_its_end(self):
        """Past its first sixth of a second an impulse is taken in long blocks, a share at a time:
        taps a second, three and seven seconds in come back when they are due and as loud."""
        s = self.synth(f1_type=0, fx2_type=FX.index("CONVOLVE"), fx2_mix=1.0, fx2_a=1.0, fx2_c=0.0, fx2_d=1.0, fx2_e=0.5,
                       env_release=5.0, env_attack=0.5)
        taps = {2400: 1.0, SR: 0.8, 3 * SR + 1234: 0.6, 7 * SR + 77: 0.5}
        ir = [0.0] * (7 * SR + 4800)
        for at in range(9600, len(ir), 9600):            # (a quiet tap every fifth of a second keeps the rack awake)
            ir[at] = 0.05
        for at, g in taps.items():
            ir[at] = g
        self.load(s, [7194.0, 1.0, 1.0, float(SR)] + ir)
        s.e.note_on(57, 0.9)
        s.left(480)
        s.e.note_off(57)
        x = s.left(8 * SR)
        def burst(at):   # the 10 ms blip, as it comes back for the tap `at` samples in
            return rms(x[at - 480:at + 960])
        first = burst(2400)
        self.assertGreater(first, 0.001)
        for at, g in taps.items():
            self.assertAlmostEqual(burst(at) / first, g, delta=0.03)
        for at in (2 * SR + 9600, 5 * SR + 9600, 6 * SR + 19200):           # and the quiet ones between, as quiet
            self.assertAlmostEqual(burst(at) / first, 0.05, delta=0.01)
        self.assertLess(rms(x[2 * SR + 2400:2 * SR + 7200]), first * 0.005)  # with nothing where there is none

    def test_a_stereo_impulse_keeps_its_two_sides(self):
        s = self.synth(f1_type=0, a_unison=1, fx2_type=FX.index("CONVOLVE"), fx2_mix=1.0, fx2_a=1.0, fx2_c=0.0,
                       fx2_d=1.0, fx2_e=0.5)
        ir = [0.0] * (2 * 4800)
        ir[2 * 100] = 1.0                                 # left: a tap at 100 samples
        ir[2 * 1300 + 1] = 1.0                            # right: one at 1300
        self.load(s, [7194.0, 1.0, 2.0, float(SR)] + ir)
        s.e.note_on(57, 0.9)
        x = s.render(SR // 4)
        side = [a - b for a, b in zip(x[0::2], x[1::2])]
        self.assertGreater(rms(side[SR // 10:]), 0.01)    # the two sides differ: not summed to one

    def test_routes_reach_the_rack(self):
        s = self.synth(f1_type=0, fx1_type=FX.index("UTILITY"), fx1_mix=1.0, fx1_a=0.5,
                       mod1_source=SRC.index("MACRO 1"), mod1_dest=DESTS.index("FX 1 A"), mod1_amount=-0.5, macro1=1.0)
        quiet = rms(self.play(s, 57, SR // 4)[2400:])     # gain knob down by half its range: -24 dB
        s = self.synth(f1_type=0, fx1_type=FX.index("UTILITY"), fx1_mix=1.0, fx1_a=0.5)
        self.assertLess(quiet, rms(self.play(s, 57, SR // 4)[2400:]) * 0.2)

    def test_idle_with_effects_costs_nothing_once_quiet(self):
        s = self.synth(f1_type=0, fx1_type=FX.index("REVERB"), fx1_mix=0.4, env_release=5.0)
        self.play(s, 57, SR // 10)
        s.e.note_off(57)
        s.left(SR * 25)                                   # the tail dies (decay at its middle: a few seconds)
        self.assertEqual(max(abs(v) for v in s.left(SR // 2)), 0.0)
        self.finite_and_heard(self.play(s, 57, SR // 4), "wakes")


    # -- the amp envelope's hold and curves ----------------------------------------------
    def test_the_amp_envelope_holds_and_curves(self):
        plain = self.synth(f1_type=0, env_attack=200.0, env_sustain=1.0, env_release=50.0)
        curved = self.synth(f1_type=0, env_attack=200.0, env_sustain=1.0, env_release=50.0, amp_curve_a=0.8)
        early_plain = rms(self.play(plain, 57, SR // 20))
        early_curved = rms(self.play(curved, 57, SR // 20))
        self.assertGreater(early_curved, early_plain * 1.5)           # a curved-up attack rises sooner
        held = self.synth(f1_type=0, env_attack=1.0, env_decay=20.0, env_sustain=0.0, amp_hold=300.0)
        x = self.play(held, 57, SR // 4)
        self.assertGreater(rms(x[int(SR * 0.2):]), 0.01)              # still up 200 ms in: the hold
        held.e.note_off(57)
        held.left(SR // 2)
        self.assertEqual(held.e.readout(held.slot.index, 1), 0.0)     # and the voice comes free after

    def test_the_low_pass_warp_opens_as_it_turns_up(self):
        """As Serum's: LOW-PASS warp 0 is shut (about 50 Hz), 1 wide open, 24 dB an octave."""
        def hi(a):
            x = self.play(self.synth(f1_type=0, a_warp_mode=WARPS.index("LOW-PASS"), a_warp=a), 57, SR // 4)
            return tone_at(x[SR // 10:], 220.0)
        self.assertLess(hi(0.1), hi(0.7) * 0.1)          # 48 Hz-ish: the note's own pitch is cut deep
        self.assertGreater(hi(0.7), hi(0.3) * 1.5)

    def test_wet_cuts_band_only_the_wet(self):
        """WET LO and HI CUT shape what an effect adds, not the dry sound under it."""
        def echo(**k):
            s = self.synth(f1_type=0, env_attack=1.0, env_decay=50.0, env_sustain=0.0, env_release=10.0,
                           **{**QUIET_FX, "fx1_type": FX.index("DELAY")}, fx1_mix=0.5, fx1_a=0.75, fx1_c=0.0,
                           fx1_f=0.0, **k)
            x = self.play(s, 57, SR // 4)
            s.e.note_off(57)
            return rms(x[: SR // 20]), rms(s.left(SR // 2))
        dry, wet = echo()
        dry_cut, wet_cut = echo(fx1_wlo=4000.0, fx1_whi=6000.0)
        self.assertAlmostEqual(dry_cut, dry, delta=dry * 0.05)          # the note itself untouched
        self.assertLess(wet_cut, wet * 0.3)                             # its echo banded away

    def test_rack_drive_pushes_the_rack_not_the_loudness(self):
        """RACK DRIVE: the effects meet a hotter signal and give back as much less."""
        base = {**QUIET_FX, "f1_type": 0}
        plain = rms(self.play(self.synth(**base), 57, SR // 4))
        self.assertAlmostEqual(rms(self.play(self.synth(**base, rack_drive=20.0), 57, SR // 4)), plain, delta=plain * 0.02)
        comp = {**base, "fx1_type": FX.index("COMP"), "fx1_mix": 1.0, "fx1_a": 0.2, "fx1_b": 1.0, "fx1_e": 0.0}
        self.assertLess(rms(self.play(self.synth(**comp, rack_drive=24.0), 57, SR // 4)),
                        rms(self.play(self.synth(**comp), 57, SR // 4)) * 0.7)      # the limiter bites harder

    def test_route_bipolar_uni_moves_one_way(self):
        """BIPOLAR UNI squeezes a swinging LFO to 0..1: a pitch route then only bends upward."""
        k = {**QUIET_FX, "f1_type": 0, "lfo1_rate": 4.0, "lfo1_shape": 0.0,
             "mod1_source": float(SRC.index("LFO 1")), "mod1_dest": float(dest("A PITCH")),
             "mod1_amount": 1.0 / 48}
        hz0 = 440 * 2 ** ((57 - 69) / 12)
        for bip, lo, hi in ((0.0, -1.5, 1.5), (2.0, -0.2, 1.5)):
            x = self.play(self.synth(**k, mod1_bipolar=bip), 57, SR)
            seg = SR // 8
            semis = [12 * math.log2(peak_hz(x[i:i + seg], hz0 * 0.8, hz0 * 1.25) / hz0) for i in range(0, len(x) - seg, seg)]
            self.assertGreater(min(semis), lo - 0.3)
            if bip == 2.0:
                self.assertGreater(min(semis), -0.3)          # never below the note
                self.assertGreater(max(semis), 0.6)           # but up to a semitone above

    def test_split_slope_24(self):
        """SPLIT SLOPE 24 dB: the bands still add up whole, and a band muted cuts the other side harder."""
        base = {**QUIET_FX, "f1_type": 0, "split_low": 1000.0, "split_high": 16000.0}
        whole = self.play(self.synth(**base), 45, SR // 2)[SR // 10:]
        util = {"fx1_type": FX.index("UTILITY"), "fx1_mix": 1.0, "fx1_out": 0.0, "fx1_place": 3.0}
        for slope in (0.0, 1.0):   # an effect that does nothing on LOW: the split alone, summed back
            x = self.play(self.synth(**{**base, **util, "split_slope": slope}), 45, SR // 2)[SR // 10:]
            self.assertAlmostEqual(rms(x) / rms(whole), 1.0, delta=0.05)
        cut = {**util, "fx1_out": -24.0}   # LOW all the way down: silent
        gentle = self.play(self.synth(**{**base, **cut}), 45, SR // 2)[SR // 10:]
        steep = self.play(self.synth(**{**base, **cut, "split_slope": 1.0}), 45, SR // 2)[SR // 10:]
        self.assertLess(rms(steep), rms(gentle) * 0.25)   # a sine three octaves under the crossover
        hi = self.play(self.synth(**{**base, **cut, "split_slope": 1.0}), 93, SR // 2)[SR // 10:]
        hi0 = self.play(self.synth(**base), 93, SR // 2)[SR // 10:]
        self.assertAlmostEqual(rms(hi) / rms(hi0), 1.0, delta=0.1)   # a sine above it goes by

    def test_slot_level_at_the_bottom_is_silent(self):
        k = {**QUIET_FX, "f1_type": 0, "fx1_type": FX.index("UTILITY"), "fx1_mix": 1.0}
        self.assertLess(rms(self.play(self.synth(**{**k, "fx1_out": -24.0}), 57, SR // 4)), 1e-6)
        self.assertGreater(rms(self.play(self.synth(**{**k, "fx1_out": -23.0}), 57, SR // 4)), 1e-3)

    def test_mid_and_side_places(self):
        """PLACE M and S run an effect on the mid or the side alone: a centred note has no side, so a
        utility turned all the way down on S leaves it be, and on M takes it away."""
        base = {**QUIET_FX, "f1_type": 0, "fx1_type": FX.index("UTILITY"), "fx1_mix": 1.0, "fx1_out": -24.0}
        whole = rms(self.play(self.synth(**{**base, "fx1_type": 0}), 57, SR // 2)[SR // 10:])
        side = rms(self.play(self.synth(**base, fx1_place=7.0), 57, SR // 2)[SR // 10:])
        mid = rms(self.play(self.synth(**base, fx1_place=6.0), 57, SR // 2)[SR // 10:])
        self.assertAlmostEqual(side / whole, 1.0, delta=0.05)
        self.assertLess(mid / whole, 0.1)

    def test_alternate_source(self):
        """ALTERNATE is 1 on the first note, 0 on the next, 1 on the one after."""
        s = self.synth(**QUIET_FX, f1_type=0, mod1_source=float(SRC.index("ALTERNATE")),
                       mod1_dest=float(dest("A PITCH")), mod1_amount=12.0 / 48)
        hz0 = 440 * 2 ** ((57 - 69) / 12)
        got = []
        for _ in range(3):
            x = self.play(s, 57, SR // 4)
            got.append(peak_hz(x[SR // 10:], hz0 * 0.8, hz0 * 2.5) / hz0)
            s.e.note_off(57)
            s.left(SR // 4)
        self.assertAlmostEqual(got[0], 2.0, delta=0.08)
        self.assertAlmostEqual(got[1], 1.0, delta=0.04)
        self.assertAlmostEqual(got[2], 2.0, delta=0.08)

    def test_ring_filter(self):
        """RING multiplies the sound by a sine at the cutoff: a 220 Hz sine ringed at 100 Hz is 120 and 320."""
        s = self.synth(**QUIET_FX, a_position=0.0, a_random=0.0, f1_type=FILTERS.index("RING"), f1_cutoff=100.0,
                       f1_key=0.0, f1_var=0.0)
        x = self.play(s, 57, SR // 2)[SR // 10:]
        self.assertGreater(tone_at(x, 120.0), tone_at(x, 220.0) * 10)
        self.assertGreater(tone_at(x, 320.0), tone_at(x, 220.0) * 10)

    def test_mod_wheel_source(self):
        """MOD WHEEL is a held 0..1 source: with the wheel up a pitch route bends the note."""
        k = {**QUIET_FX, "f1_type": 0, "mod1_source": float(SRC.index("MOD WHEEL")),
             "mod1_dest": float(dest("A PITCH")), "mod1_amount": 12.0 / 48}
        hz0 = 440 * 2 ** ((57 - 69) / 12)
        down = peak_hz(self.play(self.synth(**k), 57, SR // 2), hz0 * 0.8, hz0 * 2.5)
        up = peak_hz(self.play(self.synth(**k, mod_wheel=1.0), 57, SR // 2), hz0 * 0.8, hz0 * 2.5)
        self.assertAlmostEqual(down / hz0, 1.0, delta=0.03)
        self.assertAlmostEqual(up / hz0, 2.0, delta=0.06)

    def test_route_to_the_wet_band(self):
        """FX n WET HI is a route destination: a macro closing it darkens only the effect's wet."""
        base = {**QUIET_FX, "f1_type": 0, "fx1_type": FX.index("DISTORTION"), "fx1_mix": 1.0, "fx1_a": 0.6,
                "mod1_source": float(SRC.index("MACRO 1")), "mod1_dest": float(self.synth().p["m.mod1_dest"].spec.choices.index("FX 1 WET HI")),
                "mod1_amount": -0.8}
        hi = lambda x: rms([x[i] - x[i - 1] for i in range(1, len(x))])
        open_ = self.play(self.synth(**base, macro1=0.0), 45, SR // 2)
        shut = self.play(self.synth(**base, macro1=1.0), 45, SR // 2)
        self.assertLess(hi(shut), 0.3 * hi(open_))

    def test_fx_filter_slope(self):
        """SLOPE low: the FX filter's low-pass falls 6 dB an octave, gentler than its 12 dB."""
        base = {**QUIET_FX, "f1_type": 0, "fx1_type": FX.index("FILTER"), "fx1_mix": 1.0,
                "fx1_a": 0.0, "fx1_b": math.log(200 / 20) / math.log(1000), "fx1_c": 0.0}
        steep = self.play(self.synth(**base), 57, SR // 2)
        gentle = self.play(self.synth(**base, fx1_e=0.0), 57, SR // 2)
        hz = 440 * 2 ** ((57 - 69) / 12)
        # far above the cutoff the 6 dB slope keeps much more of the harmonics
        self.assertGreater(tone_at(gentle, hz * 16), tone_at(steep, hz * 16) * 3)

    def test_bus_return_into_the_main_rack(self):
        """BUS RETURN INTO: what a bus gives back goes through the main rack's effects too."""
        # a bus with nothing on it but a level change, and a main-rack utility that mutes
        k = {**QUIET_FX, "f1_type": 0, "bus1_send": 1.0,
             "fx1_type": FX.index("UTILITY"), "fx1_place": 1.0, "fx1_mix": 1.0, "fx1_a": 0.5,
             "fx2_type": FX.index("UTILITY"), "fx2_mix": 1.0, "fx2_a": 0.0}
        after = rms(self.play(self.synth(**k), 57, SR // 4))
        into = rms(self.play(self.synth(**k, bus_return=1.0), 57, SR // 4))
        self.assertGreater(after, 0.01)          # beside the rack: the bus still sounds
        self.assertLess(into, after * 0.2)       # into it: the main utility turns it down too

    def test_unison_spread_crowds_the_middle(self):
        """SPREAD 1 sets UNISON's copies evenly across DETUNE; 2 (Serum's exponential) squares
        where they sit, so the inner ones beat slower."""
        def inner_beat(spread):
            s = self.synth(**QUIET_FX, f1_type=0, a_unison=4, a_detune=36.0, a_spread=spread, a_width=0.0)
            x = self.play(s, 69, SR)[SR // 10:]
            return rms(x)
        self.assertNotAlmostEqual(inner_beat(1.0), inner_beat(2.0), places=3)

    def test_dimension_spreads_a_mono_sound(self):
        s = self.synth(**{**QUIET_FX, "fx1_type": FX.index("DIMENSION")}, f1_type=0, a_unison=1, fx1_mix=0.5, fx1_c=0.8, fx1_e=1.0)
        s.e.note_on(57, 0.9)
        x = s.render(SR // 2)[SR // 5:]
        side = [a - b for a, b in zip(x[0::2], x[1::2])]
        self.assertGreater(rms(side), rms(x[0::2]) * 0.05)              # left and right part ways
        s = self.synth(**{**QUIET_FX, "fx1_type": FX.index("DIMENSION")}, f1_type=0, a_unison=1, fx1_mix=1.0, fx1_e=0.45)
        s.e.note_on(57, 0.9)
        x = s.render(SR // 2)[SR // 5:]
        left, right = x[0::2], x[1::2]
        mid = [(a + b) / 2 for a, b in zip(left, right)]
        side = [(a - b) / 2 for a, b in zip(left, right)]
        dry = self.synth(**QUIET_FX, f1_type=0, a_unison=1)
        dry.e.note_on(57, 0.9)
        d = dry.render(SR // 2)[SR // 5:]
        # all wet it keeps the middle whole (sums back to the dry in mono) and the side under it
        self.assertAlmostEqual(rms(mid) / rms([(a + b) / 2 for a, b in zip(d[0::2], d[1::2])]), 1.0, delta=0.1)
        self.assertLess(rms(side), rms(mid))

    def test_a_curved_envelope_moves_smoothly(self):
        """A curved stage is stepped per block and drawn across it: no steps at the block edges,
        which came out as a grainy hiss over every note."""
        def edge(**k):
            x = self.play(self.synth(f1_type=0, a_unison=1, env_attack=1.0, env_decay=800.0, env_sustain=0.0, **k),
                          57, SR // 2)[SR // 20:]
            d = [x[i] - 2 * x[i - 1] + x[i - 2] for i in range(2, len(x))]
            return rms(d) / rms(x)
        self.assertLess(edge(amp_curve_d=0.5), edge(amp_curve_d=0.0) * 1.5)

    # -- 64 routes, 12 effect slots, the buses and the splitter ---------------------------
    def test_route_64_and_slot_12_work(self):
        s = self.synth(f1_type=0, mod64_source=8, mod64_dest=29, mod64_amount=-1.0)   # VELOCITY -> AMP, all down
        self.assertLess(rms(self.play(s, 57, SR // 4, vel=1.0)), 1e-4)
        t = self.synth(f1_type=0, fx12_type=13, fx12_mix=1.0, fx12_a=0.0)          # UTILITY at -24 dB, last slot
        u = self.synth(f1_type=0)
        self.assertLess(rms(self.play(t, 57, SR // 4)), rms(self.play(u, 57, SR // 4)) * 0.2)

    def test_routes_move_the_amp_envelope(self):
        # VELOCITY -> AMP ATTACK (103): a hard note's attack stretched from 1 ms toward 5 s
        slow = self.synth(f1_type=0, env_attack=1.0, mod1_source=8, mod1_dest=103, mod1_amount=1.0)
        fast = self.synth(f1_type=0, env_attack=1.0)
        a, b = self.play(slow, 57, SR // 10, vel=1.0), self.play(fast, 57, SR // 10, vel=1.0)
        self.assertLess(rms(a), rms(b) * 0.3)
        # and AMP SUSTAIN (105) pulled to nothing: a held note dies away
        gone = self.synth(f1_type=0, env_decay=50.0, env_sustain=1.0, mod1_source=8, mod1_dest=105, mod1_amount=-1.0)
        x = self.play(gone, 57, SR // 2, vel=1.0)
        self.assertLess(rms(x[-SR // 10:]), 1e-3)

    def test_routes_reach_every_effect_knob_and_the_new_places(self):
        def lr(s):
            s.e.note_on(57, 1.0)
            x = s.render(SR // 4)
            return rms(x[0::2]), rms(x[1::2])
        # VELOCITY -> FX 1 C (107): a UTILITY's pan, all the way right
        l, r = lr(self.synth(f1_type=0, fx1_type=13, fx1_mix=1.0, mod1_source=8, mod1_dest=107, mod1_amount=0.5))
        self.assertLess(l, r * 0.2)
        # SUB PAN (159) and NOISE PAN (158) to the left; F1 LEVEL (155) to nothing
        l, r = lr(self.synth(a_level=0.0, sub_level=0.8, f1_type=0, mod1_source=8, mod1_dest=159, mod1_amount=-1.0))
        self.assertLess(r, l * 0.05)
        l, r = lr(self.synth(a_level=0.0, noise_level=0.8, f1_type=0, mod1_source=8, mod1_dest=158, mod1_amount=-1.0))
        self.assertLess(r, l * 0.05)
        self.assertLess(lr(self.synth(f1_type=1, mod1_source=8, mod1_dest=155, mod1_amount=-1.0))[0], 1e-4)
        # SUB PITCH (160): up an octave
        x = self.play(self.synth(a_level=0.0, sub_level=0.8, sub_octave=2, f1_type=0, mod1_source=8, mod1_dest=160,
                                 mod1_amount=0.25), 57, SR // 2, vel=1.0)[SR // 10:]
        self.assertAlmostEqual(peak_hz(x, 100, 1200), 440.0, delta=10)

    def test_the_sub_follows_osc_a_or_the_key(self):
        # OSC A: A's octave and semitones move the sub; KEY: the note alone
        for follow, hz in ((0, 220.0 * 2 ** (5 / 12)), (1, 220.0)):
            x = self.play(self.synth(a_level=0.0, a_semi=5, sub_level=0.8, sub_octave=2, sub_follow=follow, f1_type=0),
                          57, SR // 2, vel=1.0)[SR // 10:]
            self.assertAlmostEqual(peak_hz(x, 100, 1200), hz, delta=8)

    def test_routes_move_an_lfos_phase_and_smoothing(self):
        base = dict(f1_type=0, lfo1_rate=4.0, lfo1_shape=3, lfo1_mode=1, mod1_source=4, mod1_dest=31, mod1_amount=0.05)
        plain = self.play(self.synth(**base), 57, SR // 4, vel=1.0)
        for dest, amt in ((177, 0.5), (167, 1.0)):      # LFO 1 PHASE half a cycle on; LFO 1 SMOOTH all the way
            x = self.play(self.synth(**base, mod2_source=8, mod2_dest=dest, mod2_amount=amt), 57, SR // 4, vel=1.0)
            self.finite_and_heard(x, dest)
            self.assertGreater(max(abs(a - b) for a, b in zip(x, plain)), 0.01, dest)

    def test_main_takes_the_voices_off_the_main_rack(self):
        full = rms(self.play(self.synth(f1_type=0), 57, SR // 4))
        none = rms(self.play(self.synth(f1_type=0, main_send=0.0), 57, SR // 4))
        sent = rms(self.play(self.synth(f1_type=0, main_send=0.0, bus1_send=1.0, fx1_type=13, fx1_place=1,
                                        fx1_mix=1.0), 57, SR // 4))
        self.assertLess(none, full * 1e-3)
        self.assertGreater(sent, full * 0.5)     # still heard through a bus

    def test_the_multiband_squeezes_from_its_threshold(self):
        base = dict(f1_type=0, fx1_type=7, fx1_mix=1.0, fx1_a=1.0, fx1_c=0.5, fx1_d=0.5, fx1_e=0.5, fx1_f=0.0)
        top = rms(self.play(self.synth(**base, fx1_b=0.0), 57, SR // 2)[SR // 4:])        # at 0 dB: hardly touched
        low = rms(self.play(self.synth(**base, fx1_b=1.0), 57, SR // 2)[SR // 4:])        # at -48 dB: held down
        self.assertLess(low, top * 0.25)
        up = rms(self.play(self.synth(**dict(base, fx1_b=0.0, fx1_d=0.75)), 57, SR // 2)[SR // 4:])   # the mid +12 dB
        self.assertGreater(up, top * 2.0)

    def test_the_multiband_lifts_each_band_by_its_own(self):
        # a quiet note lifted from below: G and H hold the low and high bands to their own BELOW
        base = dict(f1_type=0, a_level=0.05, fx1_type=7, fx1_mix=1.0, fx1_a=1.0, fx1_b=0.4, fx1_c=0.5,
                    fx1_d=0.5, fx1_e=0.5, fx1_f=1.0)
        all_up = rms(self.play(self.synth(**base), 45, SR // 2)[SR // 4:])
        low_held = rms(self.play(self.synth(**base, fx1_g=1 / 256), 45, SR // 2)[SR // 4:])   # the low band: none
        self.assertLess(low_held, all_up * 0.7)

    def test_the_multiband_bands_join_without_a_bump(self):
        # threshold at 0 dB, nothing squeezed: equal gains give the sound back at every pitch, and
        # the top band alone up 12 dB lifts what is well above its join (2.5 kHz), not what is below
        def level(note, **k):
            s = self.synth(f1_type=0, **k)
            s.e.note_on(note, 0.9)
            return rms(s.left(SR // 2)[SR // 4:])
        base = dict(fx1_type=7, fx1_mix=1.0, fx1_a=1.0, fx1_b=0.0, fx1_c=0.5, fx1_d=0.5, fx1_f=0.0)
        for note in (33, 45, 57, 79, 93, 96, 99, 115):       # through both joins (120 Hz and 2.5 kHz)
            self.assertAlmostEqual(20 * math.log10(level(note, **base, fx1_e=0.5) / level(note)), 0.0, delta=0.3, msg=note)
        self.assertAlmostEqual(20 * math.log10(level(79, **base, fx1_e=0.75) / level(79)), 0.0, delta=0.5)
        self.assertAlmostEqual(20 * math.log10(level(115, **base, fx1_e=0.75) / level(115)), 12.0, delta=1.0)

    def test_every_slot_has_its_own_level_and_cuts(self):
        base = dict(f1_type=0, fx1_type=13, fx1_mix=1.0, fx1_a=0.5)   # a UTILITY doing nothing
        plain = rms(self.play(self.synth(**base), 57, SR // 4))
        down = rms(self.play(self.synth(**base, fx1_out=-12.0), 57, SR // 4))
        self.assertAlmostEqual(20 * math.log10(down / plain), -12.0, delta=0.5)
        bright = dict(base, a_warp_mode=0)                              # the default saw, 220 Hz
        x = self.play(self.synth(**bright), 57, SR // 2)[SR // 10:]
        lo = self.play(self.synth(**bright, fx1_lo=2000.0), 57, SR // 2)[SR // 10:]
        hi = self.play(self.synth(**bright, fx1_hi=40.0), 57, SR // 2)[SR // 10:]
        self.assertLess(tone_at(lo, 220.0), tone_at(x, 220.0) * 0.1)     # LO CUT takes the note away from below
        self.assertLess(tone_at(hi, 220.0), tone_at(x, 220.0) * 0.1)     # and HI CUT from above
        # a route moves them: VELOCITY -> FX 1 LEVEL (187) all the way down
        quiet = rms(self.play(self.synth(**base, mod1_source=8, mod1_dest=187, mod1_amount=-0.5), 57, SR // 4, vel=1.0))
        self.assertLess(quiet, plain * 0.1)

    def test_routes_move_curves_and_the_start_phase(self):
        base = dict(f1_type=0, env_attack=400.0, amp_hold=0.0)
        plain = self.play(self.synth(**base), 57, SR // 4, vel=1.0)
        bent = self.play(self.synth(**base, mod1_source=8, mod1_dest=223, mod1_amount=0.8), 57, SR // 4, vel=1.0)
        self.assertGreater(abs(rms(bent) - rms(plain)), 0.005)          # AMP CURVE A bends the rise
        a = self.play(self.synth(f1_type=0, a_random=0.0, env_attack=0.5), 57, SR // 10, vel=1.0)[SR // 20:]
        b = self.play(self.synth(f1_type=0, a_random=0.0, env_attack=0.5, mod1_source=8, mod1_dest=235, mod1_amount=0.5),
                      57, SR // 10, vel=1.0)[SR // 20:]
        self.assertGreater(max(abs(p - q) for p, q in zip(a, b)), 0.05) # A PHASE: the note starts elsewhere

    def test_even_odd_keeps_one_half_of_the_harmonics(self):
        saw = [7178.0, 2048.0] + [2 * i / 2048 - 1 for i in range(2048)]    # a saw: every harmonic

        def play(**k):
            s = self.synth(f1_type=0, a_random=0.0, **k)
            self.load(s, saw)
            return self.play(s, 57, SR // 2)[SR // 10:]
        x, ev, od = play(a_warp_mode=0), play(a_warp_mode=17, a_warp=1.0), play(a_warp_mode=17, a_warp=-1.0)
        self.assertLess(tone_at(ev, 220.0), tone_at(x, 220.0) * 0.05)     # +: the odd ones (the note itself) gone
        self.assertLess(tone_at(od, 440.0), tone_at(x, 440.0) * 0.05)     # -: the even ones gone

    def test_balance_shares_a_source_between_side_by_side_filters(self):
        base = dict(route=1, f1_type=1, f1_cutoff=200.0, f2_type=3, f2_cutoff=4000.0, a_random=0.0)
        f1_only = self.play(self.synth(**base, a_balance=0.0), 57, SR // 2)[SR // 10:]
        f2_only = self.play(self.synth(**base, a_balance=1.0), 57, SR // 2)[SR // 10:]
        self.assertGreater(tone_at(f1_only, 220.0), tone_at(f2_only, 220.0) * 10)   # through the low-pass
        # A BALANCE (238) moved by a route: all the way to F2
        moved = self.play(self.synth(**base, a_balance=0.0, mod1_source=8, mod1_dest=238, mod1_amount=1.0), 57, SR // 2,
                          vel=1.0)[SR // 10:]
        self.assertLess(tone_at(moved, 220.0), tone_at(f1_only, 220.0) * 0.1)

    def test_a_warp_from_a_filter(self):
        base = dict(f1_type=1, f1_cutoff=800.0, a_random=0.0)
        plain = self.play(self.synth(**base), 57, SR // 4)
        for src, mode in ((5, "FM"), (6, "RING")):
            x = self.play(self.synth(**base, f2_type=1, a_warp_mode=WARPS.index(mode), a_warp=0.7, a_warp_src=src), 57, SR // 4)
            self.finite_and_heard(x, (src, mode))
            self.assertGreater(max(abs(a - b) for a, b in zip(x, plain)), 0.01, (src, mode))

    def test_rise_and_fall_and_a_stacked_chord(self):
        # RISE (30) on A's pitch: an octave up (12 of PITCH's 48) over the 0.25 s RISE TIME, then held
        s = self.synth(f1_type=0, a_random=0.0, rise_time=250.0, mod1_source=30, mod1_dest=2, mod1_amount=0.25)
        x = self.play(s, 57, SR // 2, vel=1.0)
        self.assertAlmostEqual(peak_hz(x[: SR // 20], 100, 1000), 220.0, delta=30)
        self.assertAlmostEqual(peak_hz(x[int(0.35 * SR):], 100, 1000), 440.0, delta=8)
        # FALL (31): nothing while held, then a drop once let go
        s = self.synth(f1_type=0, a_random=0.0, fall_time=100.0, mod1_source=31, mod1_dest=29, mod1_amount=-1.0,
                       env_release=2000.0)
        held = rms(self.play(s, 57, SR // 4))
        s.e.note_off(57)
        after = rms(s.left(SR // 4)[SR // 8:])
        self.assertGreater(held, 0.01)
        self.assertLess(after, held * 0.05)
        # STACK MAJOR on three copies: the note, its third and fifth
        s = self.synth(f1_type=0, a_random=0.0, a_unison=3, a_detune=0.0, a_stack=3, a_width=0.0)
        x = self.play(s, 57, SR // 2)[SR // 10:]
        for hz in (220.0, 277.18, 329.63):
            self.assertGreater(tone_at(x, hz), 0.02, hz)
        # KEYTRACK off: a table plays middle C whatever the key
        s = self.synth(f1_type=0, a_random=0.0, a_keytrack=0)
        self.assertAlmostEqual(peak_hz(self.play(s, 45, SR // 2)[SR // 10:], 100, 1000), 261.63, delta=6)

    def test_a_send_bus_rings_on_its_own(self):
        dry = self.synth(f1_type=0, env_release=5.0)
        sent = self.synth(f1_type=0, env_release=5.0, bus1_send=1.0, fx1_type=2, fx1_place=1, fx1_mix=1.0,
                          fx1_a=0.6, fx1_b=0.6, fx1_c=0.6, fx1_f=0.0)                 # a delay on bus 1
        for s in (dry, sent):
            self.play(s, 57, SR // 10)
            s.e.note_off(57)
            s.left(SR // 10)                                                        # the note itself gone
        self.assertLess(rms(dry.left(SR // 2)), 1e-4)
        self.finite_and_heard(sent.left(SR // 2), "the echoes, after the note")
        quiet = self.synth(f1_type=0, env_release=5.0, fx1_type=2, fx1_place=1, fx1_mix=1.0, fx1_f=0.0)
        self.play(quiet, 57, SR // 10)
        quiet.e.note_off(57)
        quiet.left(SR // 10)
        self.assertLess(rms(quiet.left(SR // 2)), 1e-4)                             # nothing sent: no echo

    def test_the_split_bands_add_back_up(self):
        whole = self.synth(f1_type=0, a_position=0.5)
        bands = self.synth(f1_type=0, a_position=0.5, fx1_type=13, fx1_place=4, fx1_mix=1.0, fx1_a=0.5)  # 0 dB on mid
        a, b = self.play(whole, 45, SR // 4), self.play(bands, 45, SR // 4)
        self.assertLess(max(abs(p - q) for p, q in zip(a, b)), 1e-3)
        lows_off = self.synth(f1_type=0, a_position=0.5, fx1_type=13, fx1_place=3, fx1_mix=1.0, fx1_a=0.0,
                              split_low=400.0)
        c = self.play(lows_off, 45, SR // 4)[SR // 10:]                              # 110 Hz: mostly lows
        self.assertLess(rms(c), rms(a[SR // 10:]) * 0.7)
        self.assertGreater(peak_hz(c, 300, 3000), 300)                              # what's left is higher up

    def test_a_table_made_off_to_the_side_plays_on_until_swapped(self):
        s = self.synth(a_level=1.0)
        self.addCleanup(s.close)
        n, count = 2048, 200
        frames = [math.sin(2 * math.pi * (i % n) / n * (1 + (i // n) % 5)) for i in range(n * count)]
        buf = (C.c_float * (2 + len(frames)))(7197.0, float(n), *frames)
        s.e.note_on(57, 0.8)
        s.e.load_sample(s.slot.index, buf, len(buf), float(SR))
        self.assertEqual(s.e.readout(s.slot.index, 2), 64.0)              # the built-in table, still
        self.finite_and_heard(s.left(SR // 10), "plays on while the new one is made")
        for _ in range(5000):
            if s.e.readout(s.slot.index, 25) == 0:
                break
            time.sleep(0.002)
        self.assertEqual(s.e.readout(s.slot.index, 2), 64.0)              # ready, not yet swapped
        s.e.load_sample(s.slot.index, (C.c_float * 2)(7196.0, 0.0), 2, float(SR))
        self.assertEqual(s.e.readout(s.slot.index, 2), float(count))
        self.finite_and_heard(s.left(SR // 10), "the new one")

    def test_a_second_table_before_the_first_is_ready_wins(self):
        s = self.synth()
        self.addCleanup(s.close)
        for count in (100, 7):
            frames = [math.sin(2 * math.pi * (i % 256) / 256) for i in range(256 * count)]
            buf = (C.c_float * (2 + len(frames)))(7198.0, 256.0, *frames)
            s.e.load_sample(s.slot.index, buf, len(buf), float(SR))
        while s.e.readout(s.slot.index, 25) > 0:
            time.sleep(0.002)
        s.e.load_sample(s.slot.index, (C.c_float * 2)(7196.0, 0.0), 2, float(SR))
        self.assertEqual(s.e.readout(s.slot.index, 3), 7.0)


class InTheApp(AppCase):
    def setUp(self):
        super().setUp()
        self.audio.backend.stop()
        self.prismo = Prismo(self.audio)
        self.audio.load_plugin("pk_prism")
        self.audio.add("prism", "pad")
        self.tmpd = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpd.cleanup)
        self.d = Path(self.tmpd.name)

    def wav(self, name, hz, seconds):
        path = self.d / name
        pcm = array.array("h", (int(16000 * math.sin(2 * math.pi * hz * i / SR)) for i in range(int(seconds * SR))))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())
        return path

    def test_a_multisample_too_long_for_a_float_to_count(self):
        from pocketry.audio.host.multisample import Zone
        from pocketry.audio.host.samples import Sample
        long, short = (1 << 24) + 3, 4800                    # as a float the first's length rounds up, past its end
        tone = (C.c_float * short)(*sine(220.0, 0.1))
        zones = [Zone("long", 48, 0, 59, sample=Sample((C.c_float * long)(), long, SR)),
                 Zone("short", 69, 60, 127, sample=Sample(tone, short, SR))]
        self.assertEqual(len(self.prismo.load_sample("pad", "a", None, zones=zones)), 2)

    def test_one_that_cant_be_loaded_leaves_the_stream_that_plays(self):
        a = self.audio
        a.STREAM_SECONDS = 0.2
        self.prismo.load_noise("pad", self.wav("hum.wav", 60.0, 1.5))
        playing = a._sample_streams["pad:noise"]
        with self.assertRaises((ValueError, OSError)):
            self.prismo.load_noise("pad", self.d / "gone.wav")
        self.assertEqual(a._sample_streams.get("pad:noise"), playing)
        self.prismo.load_noise("pad", None)
        self.assertNotIn("pad:noise", a._sample_streams)

    def test_a_part_that_makes_no_sense_leaves_the_rest(self):
        wrong = self.prismo.restore("pad", {"samples": {"a": [7]}, "lfo_shapes": {"2": [0, None], "3": [0, 1, -1]}})
        self.assertEqual(len(wrong), 2)
        self.assertIn("3", self.prismo.held["pad"]["lfo"])

    def test_extras_load_and_come_back_with_the_project(self):
        a = self.audio
        self.prismo.load_sample("pad", "b", self.wav("Keys C4.wav", 261.63, 0.5))
        folder = self.d / "multi"
        folder.mkdir()
        for name, hz in (("Wurli C3.wav", 130.81), ("Wurli C5.wav", 523.25)):
            (folder / name).write_bytes(self.wav(name, hz, 0.3).read_bytes())
        zones = self.prismo.load_sample("pad", "c", folder)
        self.assertEqual([z.root for z in zones], [48, 72])
        self.prismo.load_noise("pad", self.wav("hum.wav", 60.0, 0.5))
        self.prismo.set_lfo_shape("pad", 7, [0, 1, 0, -1])
        self.assertGreater(self.prismo.load_impulse("pad", self.wav("ir.wav", 1000.0, 0.2), fx=2), 0.19)
        idx = a.engine.slot("pad").index
        self.assertEqual((a.engine.readout(idx, 8), a.engine.readout(idx, 9)), (1, 2))
        dumped = self.prismo.dump()
        self.assertEqual(set(dumped["pad"]), {"samples", "noise", "lfo_shapes", "irs"})
        self.prismo.held.clear()
        self.prismo.load(dumped)
        self.assertEqual(self.prismo.capture("pad")["lfo_shapes"], {"7": [0.0, 1.0, 0.0, -1.0]})
        self.assertEqual(len(self.prismo.capture("pad")["samples"]["c"]), 2)

    def test_a_stereo_file_plays_in_stereo(self):
        a = self.audio
        path = self.d / "left C4.wav"                     # all of it on the left
        pcm = array.array("h")
        for i in range(SR // 2):
            pcm.extend((int(16000 * math.sin(2 * math.pi * 261.63 * i / SR)), 0))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(2), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())

        def sides():
            self.prismo.load_sample("pad", "a", path)
            for k, v in dict(a_type=1, a_level=0.8, f1_type=0, a_random=0.0, b_level=0.0).items():
                a.params.set(f"pad.{k}", v)
            idx = a.engine.slot("pad").index
            a.engine.note_on(60, 0.9, slot=idx)
            buf, out = (C.c_float * 2048)(), array.array("f")
            for _ in range(8):
                a.engine.render_multi(buf, 1024, 2)
                out.extend(array.array("f", bytes(buf)))
                a.streams.service(64)
            a.engine.note_off(60, slot=idx)
            return rms(out[2048::2]), rms(out[2049::2])
        left, right = sides()
        self.assertGreater(left, 0.02)
        self.assertLess(right, 0.02 * left)
        folder = self.d / "wide"                          # a multisample big enough to stream: its side streams too
        folder.mkdir()
        (folder / "left C4.wav").write_bytes(path.read_bytes())
        (folder / "tone C6.wav").write_bytes(self.wav("t.wav", 1046.5, 0.3).read_bytes())
        a.MULTI_STREAM_BYTES, path = 0, folder
        left, right = sides()
        self.assertIn("pad:a:side", a._sample_streams)
        self.assertGreater(left, 0.02)
        self.assertLess(right, 0.05 * left)
        a.profile = {**(a.profile or {}), "prism": {"stereo_samples": False}}   # a device that keeps them mono
        left, right = sides()
        self.assertNotIn("pad:a:side", a._sample_streams)
        self.assertAlmostEqual(left, right, delta=0.01 * left)

    def test_a_preset_carries_them(self):
        a = self.audio
        self.prismo.load_sample("pad", "a", self.wav("tone.wav", 440.0, 0.4))
        a.params.set("pad.a_type", 1)
        a.load_wavetable("pad", "Bell", osc="c")
        doc = a.presets.capture("pad")
        self.assertIn("samples", doc)
        self.assertEqual(doc["wavetables"]["c"].endswith("Bell.wav"), True)
        from pocketry.audio.host.presets import Preset
        path = self.d / "p.json"
        path.write_text(json.dumps({**doc, "name": "p"}))
        self.prismo.load_sample("pad", "a", None)
        self.assertNotIn("samples", self.prismo.capture("pad"))
        self.assertEqual(a.presets.load("pad", Preset("p", "prism", path, False)), [])
        self.assertEqual(len(self.prismo.capture("pad")["samples"]["a"]), 1)

    def test_the_device_profile_limits_unison(self):
        from pocketry.prismo.service import limits
        self.assertEqual(limits({"prism": {"max_unison": 4, "max_ir_seconds": 1.5, "threads": 2}}), (4, 1.5, 2))
        uni, ir, threads = limits({})
        self.assertEqual((uni, ir), (16, 12.0))   # long impulses are taken in two stages now
        self.assertTrue(0 <= threads <= 3)                          # one less than the cores, at most three

    def test_streamed_voices_on_workers(self):
        a = self.audio
        self.prismo.load_sample("pad", "a", self.wav("long.wav", 220.0, 12.0))
        for k, v in (("a_type", 1), ("f1_type", 0), ("a_unison", 16)):
            a.params.set(f"pad.{k}", v)
        idx = a.engine.slot("pad").index
        buf4 = (C.c_float * 4)(7195.0, 16.0, 4.0, 3.0)
        a.engine.load_sample(idx, buf4, 4, float(SR))
        for n in (45, 52, 57, 64):
            a.engine.note_on(n, 0.9, slot=idx)
        buf = (C.c_float * 2048)()
        out = array.array("f")
        for _ in range(int(SR * 1.0) // 1024):
            a.engine.render_multi(buf, 1024, 2)
            out.extend(array.array("f", bytes(buf)))
            a.streams.service(64)
        self.assertTrue(all(math.isfinite(v) for v in out))
        self.assertGreater(rms(out[0::2][SR // 2:]), 0.02)

    def test_a_long_sample_streams(self):
        a = self.audio
        long = self.wav("long.wav", 220.0, 12.0)
        self.prismo.load_sample("pad", "a", long)
        self.assertIn("pad:a", a._sample_streams)
        a.params.set("pad.a_type", 1)
        a.params.set("pad.f1_type", 0)
        idx = a.engine.slot("pad").index
        a.engine.note_on(57, 0.9, slot=idx)
        buf = (C.c_float * 2048)()
        out = array.array("f")
        for _ in range(int(SR * 0.5) // 1024):
            a.engine.render_multi(buf, 1024, 2)
            out.extend(array.array("f", bytes(buf)))
            a.streams.service(64)
        self.assertGreater(rms(out[0::2][4800:]), 0.02)


if __name__ == "__main__":
    unittest.main()
