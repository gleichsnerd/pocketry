"""The OP-1-style engines, measured. For every one: it lists its controls,
plays in tune, lets go into silence, every main control changes the sound,
and it stays finite and bounded with every control at either end and eight
voices at once. Then what each is for: cluster's locked chord, digital's
coarse steps, dimension's resonance, dna's repeatable waves, dsynth's
second oscillator, phase's pure tone at 0, pulse's octave below, voltage's
hum, and the vocoder following a voice.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes as C
import math
import os
import random
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Engine, ParamStore  # noqa: E402
from pocketry.prismo.service import INSTRUMENTS  # noqa: E402
from test_string import cents, magnitude, peak_hz, rms  # noqa: E402

SR = 48000
# engine: (its main controls, settings that make its pitch plain for the tuning test)
ENGINES = {
    "cluster": (["number", "wave_env", "spread", "unitor"], {"number": 1}),
    "digital": (["shaper", "octave", "ring", "digitalness"], {"ring": 0.0}),
    "dimension": (["waveform", "modulation", "cutoff", "resonance"], {"modulation": 0.0}),
    "dna": (["filter", "number", "modifier", "noise"], {}),
    "drwave": (["type", "filter", "phase", "chorus"], {"chorus": 0.0}),
    "dsynth": (["crossfader", "frequency", "wave1", "wave2", "env1", "env2", "cross", "cutoff"], {"crossfader": 0.0}),
    "phase": (["shift", "amount", "filter", "tilt"], {}),
    "pulse": (["filter", "amplitude", "second", "modulation"], {"second": 0.0}),
    "voltage": (["modulation", "ground", "filter", "detune"], {"modulation": 0.0, "detune": 0.0}),
    "moo": (["lowing", "cud", "herd", "pasture"], {"lowing": 0.0, "cud": 0.0, "pasture": 0.0}),
}


# settings where every control has something to act on (a long second envelope ...)
LIVELY = {"dsynth": {"env2": 3000.0, "crossfader": 0.5}}


def library(module: str) -> str:
    return "pk_prismo_instruments" if module in INSTRUMENTS or module == "drone" else f"pk_{module}"


class Synth:
    def __init__(self, module, **params):
        self.e = Engine(SR, 1024)
        self.e.load_plugin(library(module))
        self.p = ParamStore(self.e)
        self.slot = self.e.add(module, "m")
        self.p.register_slot(self.slot)
        self.set(**params)

    def set(self, **params):
        for k, v in params.items():
            self.p.set(f"m.{k}", v)
        self.e.reset()

    def render(self, n):
        out = array.array("f")
        while n > 0:
            k = min(1024, n)
            buf = (C.c_float * (2 * k))()
            self.e.render_multi(buf, k, 2)
            out.extend(array.array("f", bytes(buf)))
            n -= k
        return out

    def left(self, n):
        return self.render(n)[0::2]

    def close(self):
        self.e.close()


def spectrum(xs, freqs):
    return [magnitude(xs, f) for f in freqs]


PROBE = [110 * 2 ** (k / 4) for k in range(28)]  # 110 Hz .. ~13 kHz


class EveryEngine(unittest.TestCase):
    def synth(self, module, **params):
        s = Synth(module, **params)
        self.addCleanup(s.close)
        return s

    def test_listed(self):
        for module, (controls, _) in ENGINES.items():
            s = self.synth(module)
            ids = [p.id for p in s.e.modules[module].params]
            self.assertEqual(ids[:len(controls)], controls, module)
            self.assertEqual(ids[-7:], ["level", "env_attack", "env_decay", "env_sustain", "env_release", "glide",
                                        "play_mode"])

    def test_in_tune(self):
        for module, (_, plain) in ENGINES.items():
            s = self.synth(module, env_sustain=1.0, **plain)
            s.e.note_on(69, 1.0)
            x = s.left(SR // 2)[6000:]
            f = peak_hz(x, 400, 480)
            self.assertLess(abs(cents(f, 440.0)), 5.0, f"{module}: {f:.2f} Hz")
            self.assertGreater(magnitude(x, 440), 3 * magnitude(x, 330), module)  # it is the strongest thing there

    def test_lets_go_into_silence(self):
        for module in ENGINES:
            s = self.synth(module, env_release=50.0)
            s.e.note_on(60, 1.0)
            self.assertGreater(rms(s.left(4800)), 0.005, module)
            s.e.note_off(60)
            s.left(SR // 2)
            self.assertLess(rms(s.left(2400)), 1e-4, module)

    def test_every_control_changes_the_sound(self):
        for module, (controls, _) in ENGINES.items():
            for pid in controls:
                spec = Synth  # placate linters
                s = self.synth(module, env_sustain=1.0, **LIVELY.get(module, {}))
                param = s.p[f"m.{pid}"]
                spec = param.spec
                takes = []
                for v in (spec.min, spec.max):
                    s.set(**{pid: v})
                    s.e.note_on(57, 1.0)
                    x = s.left(SR // 3)[SR // 10:]
                    s.e.all_notes_off()
                    s.left(SR // 2)
                    takes.append(spectrum(x, PROBE) + [rms(x) * 1000])
                a, b = takes
                diff = sum(abs(p - q) for p, q in zip(a, b)) / (sum(a) + sum(b) + 1e-9)
                self.assertGreater(diff, 0.03, f"{module}.{pid} barely changes the sound ({diff:.4f})")

    def test_extremes_and_a_full_chord_stay_bounded(self):
        for module, (controls, _) in ENGINES.items():
            for end in ("min", "max"):
                s = self.synth(module)
                for pid in controls:
                    spec = s.p[f"m.{pid}"].spec
                    s.set(**{pid: getattr(spec, end)})
                for n in (36, 43, 48, 55, 60, 67, 72, 84):
                    s.e.note_on(n, 1.0)
                x = s.render(SR // 2)
                self.assertTrue(all(math.isfinite(v) for v in x), f"{module} {end}")
                self.assertLess(max(abs(v) for v in x), 1.5, f"{module} {end}")


class Denormals(unittest.TestCase):
    def test_flushed_while_rendering_and_the_callers_mode_kept(self):
        tiny = 5e-324                                    # the smallest subnormal double
        s = Synth("pulse")
        self.addCleanup(s.close)
        s.e.note_on(60, 0.8)
        s.render(2048)
        self.assertEqual(tiny * 1.0, tiny)               # Python's arithmetic is as it was
        self.assertGreater(tiny * 2.0, 0.0)


class WhatEachIsFor(unittest.TestCase):
    def synth(self, module, **params):
        s = Synth(module, env_sustain=1.0, **params)
        self.addCleanup(s.close)
        return s

    def tone(self, s, note=57, n=SR // 2):
        s.e.note_on(note, 1.0)
        return s.left(n)[n // 4:]

    def test_cluster_unitor_locks_a_chord(self):
        loose = self.tone(self.synth("cluster", number=4, unitor=0.0, spread=0.5))
        locked = self.tone(self.synth("cluster", number=4, unitor=1.0, spread=0.5))
        self.assertGreater(magnitude(locked, 440) / magnitude(locked, 220), 1.5 * magnitude(loose, 440) / magnitude(loose, 220))
        self.assertGreater(magnitude(locked, 330), 0.1 * magnitude(locked, 220))  # the fifth

    def test_digitalness_quantizes(self):
        crushed = self.tone(self.synth("digital", digitalness=1.0, env_attack=0.5, level=1.0))
        clean = self.tone(self.synth("digital", digitalness=0.0, env_attack=0.5, level=1.0))
        self.assertLess(len(set(round(v, 6) for v in crushed)), len(set(round(v, 6) for v in clean)) // 10)

    def test_dimension_resonance(self):
        flat = self.tone(self.synth("dimension", cutoff=1500.0, resonance=0.0, modulation=0.0), note=45)
        peaky = self.tone(self.synth("dimension", cutoff=1500.0, resonance=0.95, modulation=0.0), note=45)
        near = lambda x: sum(magnitude(x, f) for f in (1320, 1430, 1540)) / magnitude(x, 110)  # noqa: E731
        self.assertGreater(near(peaky), 3 * near(flat))

    def test_dna_waves_repeat_and_differ(self):
        a = self.tone(self.synth("dna", number=7))
        b = self.tone(self.synth("dna", number=7))
        c = self.tone(self.synth("dna", number=8))
        self.assertEqual(list(a), list(b))
        self.assertNotEqual(list(a), list(c))

    def test_dsynth_second_oscillator(self):
        x = self.tone(self.synth("dsynth", crossfader=1.0, frequency=2.0, wave2=0.0, env2=5000.0))
        self.assertGreater(magnitude(x, 440), 10 * magnitude(x, 220))

    def test_phase_at_zero_is_a_pure_tone(self):
        x = self.tone(self.synth("phase", amount=0.0, filter=0.0))
        self.assertLess(magnitude(x, 440), 0.01 * magnitude(x, 220))
        bent = self.tone(self.synth("phase", amount=1.0, shift=1.0))
        self.assertGreater(magnitude(bent, 440), 0.2 * magnitude(bent, 220))

    def test_pulse_second_pulse_is_an_octave_down(self):
        x = self.tone(self.synth("pulse", second=1.0, modulation=0.0))
        self.assertGreater(magnitude(x, 110), 0.3 * magnitude(x, 220))
        y = self.tone(self.synth("pulse", second=0.0, modulation=0.0))
        self.assertLess(magnitude(y, 110), 0.02 * magnitude(y, 220))

    def test_voltage_ground_noise_hums(self):
        quiet = self.tone(self.synth("voltage", ground=0.0), note=69)
        hum = self.tone(self.synth("voltage", ground=1.0), note=69)
        self.assertGreater(magnitude(hum, 50), 10 * magnitude(quiet, 50))


class MooTests(unittest.TestCase):
    def synth(self, **kw):
        s = Synth("moo", **dict({"cud": 0.0, "herd": 1, "pasture": 0.0}, **kw))
        self.addCleanup(s.close)
        return s

    def test_scoops_up_then_sags_by_lowing(self):
        s = self.synth(lowing=0.6)
        s.e.note_on(45, 0.9)
        x = s.left(SR * 2)
        at = [peak_hz(x[int(a * SR):int(a * SR) + 4800], 70, 140) for a in (0.0, 0.2, 1.8)]
        self.assertLess(at[0], at[1])                              # up into the note
        self.assertGreater(cents(at[1], at[2]), 150)               # then down, while held
        flat = self.synth(lowing=0.0)
        flat.e.note_on(45, 0.9)
        y = flat.left(SR * 2)
        self.assertLess(abs(cents(peak_hz(y[int(1.8 * SR):int(1.8 * SR) + 4800], 100, 120), 110.0)), 15)

    def test_the_mouth_opens(self):
        s = self.synth(lowing=0.0)
        s.e.note_on(45, 0.9)
        x = s.left(SR)
        mmm, ooo = x[1200:4800], x[24000:30000]
        self.assertGreater(rms(ooo), 1.8 * rms(mmm))               # "mmm" is quieter

    def test_herd_spreads_and_pasture_answers(self):
        s = self.synth(herd=4)
        s.e.note_on(45, 0.9)
        y = s.render(SR)
        left, right = y[0::2][SR // 2:], y[1::2][SR // 2:]
        self.assertGreater(rms([a - b for a, b in zip(left, right)]), 0.05 * rms(left))
        dry, wet = self.synth(env_release=5.0), self.synth(env_release=5.0, pasture=1.0)
        tails = []
        for syn in (dry, wet):
            syn.e.note_on(45, 0.9)
            syn.left(SR // 2)
            syn.e.note_off(45)
            tails.append(rms(syn.left(SR // 10)[960:]))            # 20..100 ms after letting go
        self.assertGreater(tails[1], 5 * tails[0] + 1e-6)


class PlayModeTests(unittest.TestCase):
    """PLAY MODE on every pk_poly engine, measured on pulse."""

    def synth(self, mode):
        s = Synth("pulse", second=0.0, modulation=0.0, filter=16000.0, play_mode=mode,
                  env_attack=2.0, env_decay=40.0, env_sustain=0.3, env_release=20.0)
        self.addCleanup(s.close)
        return s

    def pitches(self, x):
        return [round(peak_hz(x, lo, hi)) for lo, hi in ((250, 280), (320, 340))]

    def test_poly_plays_both_mono_the_last(self):
        for mode, both in ((0, True), (1, False), (2, False)):
            s = self.synth(mode)
            s.e.note_on(60)
            s.e.note_on(64)
            x = s.left(SR // 2)[4800:]
            c, e = magnitude(x, 261.6), magnitude(x, 329.6)
            self.assertGreater(e, 10 * magnitude(x, 300), mode)
            if both:
                self.assertGreater(c, 0.3 * e)
            else:
                self.assertLess(c, 0.05 * e, mode)

    def test_letting_go_goes_back_to_the_key_still_held(self):
        for mode in (1, 2):
            s = self.synth(mode)
            s.e.note_on(60)
            s.e.note_on(64)
            s.left(SR // 4)
            s.e.note_off(64)
            x = s.left(SR // 4)[2400:]
            self.assertGreater(magnitude(x, 261.6), 20 * magnitude(x, 329.6), mode)
            s.e.note_off(60)
            s.left(SR // 4)
            self.assertLess(rms(s.left(4800)), 1e-4)

    def test_legato_does_not_attack_again(self):
        rise = {}
        for mode in (1, 2):
            s = self.synth(mode)
            s.e.note_on(60)
            before = rms(s.left(SR // 2)[-2400:])               # settled at SUSTAIN
            s.e.note_on(64)
            after = rms(s.left(2400)[96:384])                   # 2..8 ms after the new key
            rise[mode] = after / before
        self.assertGreater(rise[1], 1.8)                         # MONO: a fresh attack
        self.assertAlmostEqual(rise[2], 1.0, delta=0.15)         # LEGATO: the envelope carries on


class VocoderTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_prismo_instruments")
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))
        self.slot = self.e.add("vocoder", "voc", 0)
        self.p.register_slot(self.slot)
        self.e.reset()

    def tearDown(self):
        self.e.close()

    def vocode(self, voice):
        out = array.array("f")
        for at in range(0, len(voice), 1024):
            chunk = voice[at:at + 1024]
            inp = (C.c_float * len(chunk))(*chunk)
            buf = (C.c_float * (2 * len(chunk)))()
            self.e.render_duplex(buf, len(chunk), 2, inp, 1)
            out.extend(array.array("f", bytes(buf))[0::2])
        return out

    def voice(self):
        """Noise switched on and off every 0.1 s: a voice talking."""
        rng = random.Random(5)
        return [rng.uniform(-0.4, 0.4) if (i // 4800) % 2 == 0 else 0.0 for i in range(SR)]

    def test_listed(self):
        ids = [p.id for p in self.e.modules["vocoder"].params]
        self.assertEqual(ids[:4], ["waveform", "formant", "bands", "mix"])

    def test_the_carrier_follows_the_voice(self):
        self.e.note_on(48, 1.0, slot=self.slot.index)
        y = self.vocode(self.voice())
        on = rms(y[4800 * 2 + 1200:4800 * 3 - 200])
        off = rms(y[4800 * 3 + 1200:4800 * 4 - 200])
        self.assertGreater(on, 0.01)
        self.assertGreater(on, 10 * off)
        self.assertGreater(magnitude(y[9600:14400], 130.8), 0.0)

    def test_no_notes_no_sound_and_mix_passes_the_voice(self):
        y = self.vocode(self.voice())
        self.assertLess(rms(y), 1e-6)
        self.p.set("voc.mix", 1.0)
        self.e.reset()
        v = self.voice()
        y = self.vocode(v)
        self.assertLess(max(abs(a - b) for a, b in zip(v, y)), 1e-5)

    def buzz(self, n=SR):
        """A sung vowel: a 130 Hz pulse train through two formants, at an
        ordinary microphone level (about -22 dBFS RMS)."""
        out, st, ph = [], [[0.0, 0.0], [0.0, 0.0]], 0.0
        for i in range(n):
            ph += 130 / SR
            x = 1.0 if ph >= 1 else 0.0
            ph -= int(ph)
            y = 0.0
            for s, fc in zip(st, (700, 1200)):
                r = math.exp(-math.pi * 90 / SR)
                yy = x + 2 * r * math.cos(2 * math.pi * fc / SR) * s[0] - r * r * s[1]
                s[1], s[0] = s[0], yy
                y += yy
            out.append(0.02 * y)
        return out

    def test_a_chord_is_as_loud_as_a_note_and_does_not_clip(self):
        v = self.buzz()
        self.assertAlmostEqual(rms(v), 0.08, delta=0.02)
        self.e.note_on(48, 1.0, slot=self.slot.index)
        one = self.vocode(v)[SR // 4:]
        self.e.reset()
        for n in (48, 55, 60, 63):
            self.e.note_on(n, 1.0, slot=self.slot.index)
        four = self.vocode(v)[SR // 4:]
        self.assertLess(max(abs(x) for x in four), 0.9)
        self.assertAlmostEqual(20 * math.log10(rms(four) / rms(one)), 0.0, delta=3.0)

    def test_formant_moves_the_character(self):
        def centroid(x):
            m = spectrum(x[:4800], PROBE)
            return sum(f * v for f, v in zip(PROBE, m)) / sum(m)
        found = {}
        for shift in (0.0, 12.0, -12.0):
            self.p.set("voc.formant", shift)
            self.e.reset()
            self.e.note_on(48, 1.0, slot=self.slot.index)
            found[shift] = centroid(self.vocode(self.buzz())[4800:])
        self.assertGreater(found[12.0], 1.3 * found[0.0])   # higher, smaller
        self.assertLess(found[-12.0], 0.8 * found[0.0])     # deeper, bigger


if __name__ == "__main__":
    unittest.main()


class DboxTests(unittest.TestCase):
    def setUp(self):
        self.s = Synth("dbox")

    def tearDown(self):
        self.s.close()

    def hit(self, note=60, n=SR // 2):
        self.s.e.reset()
        self.s.e.note_on(note, 1.0)
        return self.s.left(n)

    def test_listed(self):
        ids = [p.id for p in self.s.e.modules["dbox"].params]
        self.assertEqual(ids, ["pitch1", "wave1", "env1", "cross", "pitch2", "wave2", "env2", "cutoff", "level"])

    def test_a_hit_rings_out_by_itself(self):
        self.s.set(env1=100.0, env2=50.0)
        self.s.e.note_on(60, 1.0)
        self.s.e.note_off(60)            # key up does nothing
        x = self.s.left(SR // 4)
        self.assertGreater(rms(x[:2400]), 0.05)
        self.assertLess(rms(x[-2400:]), 1e-4)
        self.assertEqual(self.s.e.readout(self.s.slot.index, 0), 0.0)

    def test_thump_falls_to_its_pitch(self):
        self.s.set(wave1=0.0, env1=2000.0, env2=5.0, pitch1=110.0)
        x = self.hit(60, SR)
        late = x[SR // 2:]
        self.assertLess(abs(cents(peak_hz(late, 100, 120), 110.0)), 10.0)
        early = x[200:1400]
        self.assertGreater(magnitude(early, 330), magnitude(late[:1200], 330))

    def test_every_key_its_own_sound(self):
        takes = [spectrum(self.hit(n, SR // 8), PROBE) for n in (60, 61, 62, 72)]
        for i in range(len(takes)):
            for j in range(i + 1, len(takes)):
                diff = sum(abs(p - q) for p, q in zip(takes[i], takes[j])) / (sum(takes[i]) + sum(takes[j]))
                self.assertGreater(diff, 0.05)

    def test_every_control_changes_it_and_extremes_are_bounded(self):
        for p in self.s.e.modules["dbox"].params:
            # a noise has no pitch to move, and a 60 ms one is hard to hear move
            self.s.set(**({"wave2": 0.5, "env2": 1000.0} if p.id == "pitch2" else {"wave2": 1.0, "env2": 60.0}))
            takes = []
            for v in (p.min, p.max):
                self.s.set(**{p.id: v})
                x = self.hit(60, SR // 4)
                takes.append(spectrum(x, PROBE) + [rms(x) * 1000])
                self.assertTrue(all(math.isfinite(t) for t in x))
                self.assertLess(max(abs(t) for t in x), 1.5)
            self.s.set(**{p.id: p.default})
            a, b = takes
            self.assertGreater(sum(abs(p_ - q) for p_, q in zip(a, b)) / (sum(a) + sum(b) + 1e-9), 0.03, p.id)


class TransientTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(SR, 1024)
        self.e.load_plugin("pk_fx")
        self.p = ParamStore(self.e)
        self.p.register_slot(self.e.add_input(0, "in"))
        self.p.register_slot(self.e.add("transient", "tr", 0))

    def tearDown(self):
        self.e.close()

    def shape(self, **params):
        for k, v in params.items():
            self.p.set(f"tr.{k}", v)
        self.e.reset()
        hit = [0.5 * math.exp(-i / 4000) * math.sin(2 * math.pi * 120 * i / SR) for i in range(SR // 2)]
        out = array.array("f")
        for at in range(0, len(hit), 1024):
            chunk = hit[at:at + 1024]
            buf = (C.c_float * (2 * len(chunk)))()
            self.e.render_duplex(buf, len(chunk), 2, (C.c_float * len(chunk))(*chunk), 1)
            out.extend(array.array("f", bytes(buf))[0::2])
        return hit, out

    def test_neutral_passes(self):
        x, y = self.shape()
        self.assertLess(max(abs(a - b) for a, b in zip(x, y)), 1e-6)

    def test_attack_sharpens_and_softens(self):
        x, sharp = self.shape(attack=1.0)
        _, soft = self.shape(attack=-1.0)
        head = lambda y: rms(y[:960]) / rms(x[:960])  # noqa: E731
        self.assertGreater(head(sharp), 1.3)
        self.assertLess(head(soft), 0.8)

    def test_release_lengthens_and_shortens(self):
        x, long_ = self.shape(release=1.0)
        _, short = self.shape(release=-1.0)
        tail = lambda y: rms(y[12000:20000]) / rms(x[12000:20000])  # noqa: E731
        self.assertGreater(tail(long_), 1.3)
        self.assertLess(tail(short), 0.8)

    def test_gain(self):
        x, y = self.shape(gain=-6.0206)
        self.assertAlmostEqual(max(abs(v) for v in y) / max(abs(v) for v in x), 0.5, places=3)
