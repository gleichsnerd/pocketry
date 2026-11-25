"""The period engines, measured: the hurdy-gurdy, the war pipes, shawms and
crumhorns, the bugle, the field drums, and the gramophone.

Every note engine: listed, sounding and then silent after release, every
control changing the sound, bounded at the ends of every control with a
full chord. Then what each is for: the gurdy's drones sounding under the
melody and its coups rattling in time; the pipes' gracenote and drones; the
crumhorn's odd harmonics against the shawm's full set; the bugle held to
its natural harmonics and brighter when louder; the drums' kit, roll, flam,
snares and muffle; the gramophone's band, mono and surface.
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

from pocketry.audio import Engine, ParamStore  # noqa: E402
from test_engines import PROBE, Synth, spectrum  # noqa: E402
from test_string import cents, magnitude, peak_hz, rms  # noqa: E402

SR = 48000
ENGINES = {
    "gurdy": ["wheel", "rosin", "drones", "drone_note", "buzz", "coup", "action"],
    "pipes": ["chanter", "drones", "drone_note", "grace", "bag"],
    "shawm": ["bore", "bite", "size", "breath", "tongue"],
    "brass": ["pitches", "key", "lips", "blat", "mute"],
    "field": ["drum", "tension", "snares", "muffle", "roll", "flam", "action"],
    "harp": ["tone", "decay", "body", "shimmer", "run", "action"],
    "carnyx": ["growl", "rattle", "head", "blare", "tongue"],
    "forge": ["strike", "metal", "weight", "damp"],
    "positive": ["stops", "chiff", "wind", "tremulant", "action"],
}
# what a control is measured against: some only show with others set
LIVELY = {"brass": {"pitches": 1}, "gurdy": {"buzz": 0.8}}
HELD = {"field": {"drum": 0}, "forge": {"strike": 0}}
# over in a moment, so measured on their own below: the pipes' gracenote, the bugle's blat
MOMENTARY = {("carnyx", "tongue"), ("shawm", "tongue"), ("harp", "action"), ("gurdy", "action"), ("field", "action"), ("positive", "action"), ("pipes", "grace"), ("brass", "blat"), ("harp", "run"), ("positive", "chiff"),
             ("positive", "tremulant")}  # a shake over time, measured below


class EveryEngine(unittest.TestCase):
    def synth(self, module, **kw):
        s = Synth(module, **kw)
        self.addCleanup(s.close)
        return s

    def test_listed_sounding_and_silent_after(self):
        for module, controls in ENGINES.items():
            s = self.synth(module, **({"env_release": 40.0} if module not in ("field", "forge") else
                                      {"drum": 0} if module == "field" else {"strike": 0}))
            ids = [p.id for p in s.e.modules[module].params]
            self.assertTrue(set(controls) <= set(ids), module)
            s.e.note_on(57, 1.0)
            self.assertGreater(rms(s.left(SR // 2)), 0.003, module)
            s.e.note_off(57)
            s.left(SR * 3)
            self.assertLess(rms(s.left(2400)), 5e-4, module)

    def test_every_control_changes_the_sound(self):
        for module, controls in ENGINES.items():
            for pid in controls:
                if (module, pid) in MOMENTARY:
                    continue
                kw = {**LIVELY.get(module, {}), **HELD.get(module, {})}
                if module not in ("field", "forge"):
                    kw["env_sustain"] = 1.0
                if (module, pid) == ("forge", "strike"):
                    kw.pop("strike", None)
                if (module, pid) == ("brass", "key"):
                    kw["pitches"] = 0  # the key is the bugle's tube: it does nothing to valves
                if module == "field" and pid in ("roll", "flam", "drum"):
                    kw.pop("drum", None)
                s = self.synth(module, **kw)
                spec = s.p[f"m.{pid}"].spec
                takes = []
                for v in (spec.min, spec.max):
                    s.set(**{pid: v})
                    s.e.note_on(57, 1.0)
                    x = s.render(SR // 2)
                    s.e.note_off(57)
                    left = x[0::2][SR // 50:]
                    s.e.all_notes_off()
                    s.left(SR * 2)
                    harmonics = [magnitude(left, 220.0 * k) for k in range(1, 9)]
                    takes.append(spectrum(left, PROBE) + harmonics + [rms(left) * 1000])
                a, b = takes
                diff = sum(abs(p - q) for p, q in zip(a, b)) / (sum(a) + sum(b) + 1e-9)
                self.assertGreater(diff, 0.03, f"{module}.{pid} barely changes the sound ({diff:.4f})")

    def test_extremes_and_a_chord_stay_bounded(self):
        for module, controls in ENGINES.items():
            for end in ("min", "max"):
                s = self.synth(module, play_mode=0) if module not in ("field", "forge") else self.synth(module)
                for pid in controls:
                    s.set(**{pid: getattr(s.p[f"m.{pid}"].spec, end)})
                for n in (36, 38, 43, 48, 55, 60, 67, 72, 84):
                    s.e.note_on(n, 1.0)
                x = s.render(SR // 2)
                self.assertTrue(all(math.isfinite(v) for v in x), f"{module} {end}")
                self.assertLess(max(abs(v) for v in x), 1.5, f"{module} {end}")


class WhatEachIsFor(unittest.TestCase):
    def synth(self, module, **kw):
        s = Synth(module, **kw)
        self.addCleanup(s.close)
        return s

    def test_in_tune(self):
        for module, kw in (("gurdy", {"drones": 0.0, "buzz": 0.0}), ("pipes", {"drones": 0.0}),
                           ("shawm", {}), ("shawm", {"bore": 1}), ("brass", {"pitches": 1}), ("harp", {}),
                           ("carnyx", {"growl": 0.0}), ("positive", {}), ("positive", {"stops": 0})):
            s = self.synth(module, **kw)
            s.e.note_on(57, 1.0)
            x = s.left(SR)[SR // 4:]
            f = peak_hz(x, 200, 240)
            self.assertLess(abs(cents(f, 220.0)), 25, f"{module} {kw}: {f:.1f} Hz")

    def test_gurdy_drones_under_the_melody(self):
        """D3 bourdon and A3 mouche sound with a melody note far from both."""
        for drones, expect in ((0.0, False), (1.0, True)):
            s = self.synth("gurdy", drones=drones, drone_note=50, buzz=0.0)
            s.e.note_on(71, 1.0)
            x = s.left(SR)[SR // 4:]
            bourdon = magnitude(x, 146.83) / (magnitude(x, 493.88) + 1e-9)
            self.assertEqual(bourdon > 0.1, expect, f"drones {drones}: {bourdon:.3f}")

    def test_gurdy_coups_in_time(self):
        """With COUP at 1/4 and 120 BPM the rattle swells twice a second."""
        s = self.synth("gurdy", coup=9, buzz=1.0, drones=0.0)
        s.e.set_tempo(120.0)
        s.e.note_on(64, 1.0)
        x = s.left(SR * 2)[SR // 2:]
        hop = 480  # 10 ms frames of high-band energy
        env = []
        for i in range(0, len(x) - hop, hop):
            seg = x[i:i + hop]
            env.append(sum(abs(seg[j] - seg[j - 1]) for j in range(1, len(seg))))
        mean = sum(env) / len(env)
        env = [e - mean for e in env]
        def power(period):  # periodicity of the rattle envelope at `period` frames
            return abs(sum(e * math.cos(2 * math.pi * k / period) for k, e in enumerate(env))) + \
                abs(sum(e * math.sin(2 * math.pi * k / period) for k, e in enumerate(env)))
        self.assertGreater(power(50), 2 * power(37))  # 0.5 s, against an unrelated period

    def test_gurdy_action_hiss_and_clack(self):
        """ACTION: rosin noise between the harmonics while the wheel turns, a clack as the key goes down."""
        got = {}
        for action in (0.0, 1.0):
            s = self.synth("gurdy", action=action, buzz=0.0, drones=0.0, env_sustain=1.0)
            s.e.note_on(57, 1.0)
            x = s.left(SR)
            onset = sum(abs(x[i] - x[i - 1]) for i in range(1, 240))
            steady = x[SR // 2:]
            between = sum(magnitude(steady, 220.0 * (k + 0.5)) for k in range(12, 22))
            got[action] = (onset, between)
        self.assertGreater(got[1.0][0], 5 * got[0.0][0] + 1e-6)
        self.assertGreater(got[1.0][1], 10 * got[0.0][1] + 1e-6)

    def test_pipes_gracenote_and_drones(self):
        s = self.synth("pipes", grace=60.0, drones=0.0, drone_note=45)
        s.e.note_on(69, 1.0)
        x = s.left(SR // 2)
        first = x[200:2600]   # within the gracenote: high G, 34 semitones over the drone
        self.assertLess(abs(cents(peak_hz(first, 700, 900), 783.99)), 50)
        later = x[SR // 4:]
        self.assertLess(abs(cents(peak_hz(later, 400, 480), 440.0)), 25)
        d = self.synth("pipes", drones=1.0, drone_note=45)
        d.e.note_on(69, 1.0)
        y = d.left(SR)[SR // 2:]
        self.assertGreater(magnitude(y, 110.0), 0.05 * magnitude(y, 440.0))  # the bass drone, A2

    def test_crumhorn_odd_harmonics(self):
        ratio = {}
        for bore in (0, 1):
            s = self.synth("shawm", bore=bore, bite=0.8)
            s.e.note_on(48, 1.0)
            x = s.left(SR)[SR // 4:]
            f0 = 130.81
            even = magnitude(x, 2 * f0) + magnitude(x, 4 * f0)
            odd = magnitude(x, 3 * f0) + magnitude(x, 5 * f0)
            ratio[bore] = even / (odd + 1e-9)
        self.assertLess(ratio[1], 0.3 * ratio[0])

    def test_bugle_natural_harmonics(self):
        """Every key lands on a partial of the tube: Bb1's 2nd to 12th."""
        f0 = 58.27
        partials = [f0 * n for n in range(2, 13)]
        for note in (50, 55, 57, 61, 64, 70):
            s = self.synth("brass", pitches=0, key=34)
            s.e.note_on(note, 1.0)
            x = s.left(SR // 2)[SR // 5:]
            want = min(partials, key=lambda p: abs(math.log(p / (440 * 2 ** ((note - 69) / 12)))))
            f = peak_hz(x, want * 0.94, want * 1.06)
            self.assertLess(abs(cents(f, want)), 15, f"key {note}: {f:.1f} not {want:.1f}")

    def test_brass_blat_scoops_into_the_note(self):
        """With BLAT the attack starts under the note and splatters; without it the note starts clean."""
        attack = {}
        for blat in (0.0, 1.0):
            s = self.synth("brass", pitches=1, blat=blat)
            s.e.note_on(57, 1.0)
            x = s.left(SR // 2)
            early = x[240:1680]          # 5 to 35 ms
            attack[blat] = (peak_hz(early, 150, 260), rms([a - b for a, b in zip(early[1:], early)]))
        self.assertLess(attack[1.0][0], attack[0.0][0] - 5)   # scooped up from below
        self.assertGreater(attack[1.0][1], 1.5 * attack[0.0][1])  # and a burst of air on top

    def test_brass_louder_is_brighter(self):
        def centroid(vel):
            s = self.synth("brass", pitches=1, blat=0.0)
            s.e.note_on(57, vel)
            x = s.left(SR // 2)[SR // 4:]
            mags = [magnitude(x, 220.0 * k) for k in range(1, 13)]
            return sum(k * m for k, m in zip(range(1, 13), mags)) / sum(mags)
        self.assertGreater(centroid(1.0), centroid(0.3) + 0.5)

    def test_kit_rolls_flams_snares_muffle(self):
        kit = self.synth("field", drum=5)
        for note, lo, hi in ((36, 40, 80), (45, 100, 120)):     # bass drum low; timpani at A2
            kit.e.note_on(note, 1.0)
            x = kit.left(SR // 2)
            kit.left(SR * 4)
            self.assertTrue(lo <= peak_hz(x[1200:], lo, hi) <= hi, note)
        self.assertLess(abs(cents(peak_hz(self._hit(drum=3, note=45), 100, 120), 110.0)), 20)
        # a held roll keeps striking; a single hit has died away by then
        roll, single = self.synth("field", drum=0, roll=0.6), self.synth("field", drum=0)
        for s in (roll, single):
            s.e.note_on(60, 0.9)
        self.assertGreater(rms(roll.left(SR)[SR // 2:]), 5 * rms(single.left(SR)[SR // 2:]))
        # a flam: two onsets a few tens of ms apart
        f = self._hit(drum=4, flam=1.0, n=SR // 8)
        env = [rms(f[i:i + 96]) for i in range(0, len(f) - 96, 96)]
        peaks = [i for i in range(1, len(env) - 1) if env[i] > env[i - 1] * 1.6 and env[i] > 0.05 * max(env)]
        self.assertGreaterEqual(len(peaks), 1)
        # snares: the wires' band; muffle: a shorter, darker hit
        on, off = self._hit(drum=0, snares=1.0), self._hit(drum=0, snares=0.0)
        self.assertGreater(magnitude(on, 5200.0), 2 * magnitude(off, 5200.0))
        open_, muffled = self._hit(drum=0), self._hit(drum=0, muffle=1.0)
        self.assertGreater(rms(open_[SR // 10:]), 2 * rms(muffled[SR // 10:]))

    def test_harp_runs_into_the_note(self):
        """RUN 6: six strings below, then the note, about 35 ms apart."""
        s = self.synth("harp", run=6)
        s.e.note_on(69, 1.0)
        x = s.left(SR // 2)
        early = x[:int(0.15 * SR)]
        late = x[int(0.3 * SR):]
        self.assertLess(peak_hz(early, 200, 430), 430)                       # the sweep is below A4
        self.assertLess(abs(cents(peak_hz(late, 420, 460), 440.0)), 25)     # and lands on it

    def test_carnyx_growls_an_octave_down(self):
        clean, growling = (self.synth("carnyx", growl=g) for g in (0.0, 1.0))
        ratios = []
        for s in (clean, growling):
            s.e.note_on(57, 1.0)
            x = s.left(SR)[SR // 4:]
            ratios.append(magnitude(x, 110.0) / magnitude(x, 220.0))
        self.assertGreater(ratios[1], 3 * ratios[0] + 0.02)

    def test_forge_kit_and_chain(self):
        kit = self.synth("forge", strike=5)
        rings = {}
        for note in (36, 38):   # the sledge is short and low; the anvil rings on, high
            kit.e.note_on(note, 1.0)
            x = kit.left(SR)
            kit.left(SR * 4)
            rings[note] = rms(x[SR // 2:]) / (rms(x[:2400]) + 1e-9)
        self.assertGreater(rings[38], 5 * rings[36])
        chain = self.synth("forge", strike=2)
        chain.e.note_on(60, 1.0)
        y = chain.left(SR // 2)
        env = [rms(y[i:i + 240]) for i in range(0, len(y) - 240, 240)]
        onsets = sum(1 for i in range(1, len(env)) if env[i] > 1.8 * env[i - 1] and env[i] > 0.01)
        self.assertGreaterEqual(onsets, 4)   # link after link

    def test_positive_chiff_speaks_high_first_and_the_flute_is_hollow(self):
        s = self.synth("positive", chiff=1.0)
        s.e.note_on(57, 1.0)
        x = s.left(SR // 2)
        early, late = x[480:2400], x[SR // 4:]
        ratio = lambda y: magnitude(y, 660.0) / (magnitude(y, 220.0) + 1e-9)
        self.assertGreater(ratio(early), 1.5 * ratio(late))      # the third harmonic before the fundamental
        flute = self.synth("positive", stops=0)
        flute.e.note_on(57, 1.0)
        y = flute.left(SR)[SR // 2:]
        self.assertLess(magnitude(y, 440.0), 0.3 * magnitude(y, 660.0))  # stopped pipe: odd harmonics

    def test_positive_tremulant_shakes_the_wind(self):
        def wobble(trem):
            s = self.synth("positive", tremulant=trem, wind=0.0)
            s.e.note_on(57, 1.0)
            x = s.left(2 * SR)[SR // 2:]
            env = [rms(x[i:i + 1920]) for i in range(0, len(x) - 1920, 960)]
            mean = sum(env) / len(env)
            return (max(env) - min(env)) / mean
        self.assertGreater(wobble(1.0), 3 * wobble(0.0) + 0.05)

    def _hit(self, note=60, n=SR // 2, **kw):
        s = self.synth("field", **kw)
        s.e.note_on(note, 1.0)
        return s.left(n)


class Gramophone(unittest.TestCase):
    def run_through(self, xs, stereo=None, **params):
        e = Engine(SR, 1024)
        self.addCleanup(e.close)
        e.load_plugin("pk_gramophone")
        p = ParamStore(e)
        p.register_slot(e.add_input(0, "in"))
        p.register_slot(e.add("gramophone", "fx", 0))
        for k, v in params.items():
            p.set(f"fx.{k}", v)
        e.reset()
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            chunk = xs[at:at + 1024]
            buf = (C.c_float * (2 * len(chunk)))()
            e.render_duplex(buf, len(chunk), 2, (C.c_float * len(chunk))(*chunk), 1)
            out.extend(array.array("f", bytes(buf)))
        return out

    def tones(self):
        return [0.2 * (math.sin(2 * math.pi * 80 * i / SR) + math.sin(2 * math.pi * 1000 * i / SR) +
                       math.sin(2 * math.pi * 9000 * i / SR)) for i in range(SR)]

    def test_band_and_mono(self):
        for medium in (0, 1, 2):
            y = self.run_through(self.tones(), medium=medium, wear=0.0, wow=0.0)
            left, right = y[0::2][SR // 4:], y[1::2][SR // 4:]
            mid = magnitude(left, 1000)
            self.assertLess(magnitude(left, 80), 0.25 * mid, medium)
            self.assertLess(magnitude(left, 9000), 0.1 * mid, medium)
            self.assertLess(max(abs(a - b) for a, b in zip(left, right)), 1e-6)

    def test_surface_and_bounds(self):
        quiet = [0.0] * SR
        worn = self.run_through(quiet, wear=1.0)
        clean = self.run_through(quiet, wear=0.0)
        self.assertGreater(rms(worn), 10 * (rms(clean) + 1e-7))
        for end in (0.0, 1.0):
            y = self.run_through(self.tones(), medium=2 * end, wear=end, wow=end, horn=end)
            self.assertTrue(all(math.isfinite(v) for v in y))
            self.assertLess(max(abs(v) for v in y), 1.5)

    def test_mix_zero_is_clean(self):
        xs = [0.25 * v for v in self.tones()]  # under the engine's limiter
        y = self.run_through(xs, mix=0.0)
        self.assertLess(max(abs(a - b) for a, b in zip(y[0::2][SR // 10:], xs[SR // 10:])), 1e-5)


if __name__ == "__main__":
    unittest.main()


class Stage(unittest.TestCase):
    """Where a player stands: duller, quieter and narrower further back, with
    the first echoes arriving sooner; SIDE by the time and level at each ear;
    the direct sound never late."""

    def run_through(self, xs, **params):
        e = Engine(SR, 1024)
        self.addCleanup(e.close)
        e.load_plugin("pk_stage")
        p = ParamStore(e)
        p.register_slot(e.add_input(0, "in"))
        p.register_slot(e.add("stage", "fx", 0))
        for k, v in params.items():
            p.set(f"fx.{k}", v)
        e.reset()
        out = array.array("f")
        for at in range(0, len(xs), 1024):
            chunk = xs[at:at + 1024]
            buf = (C.c_float * (2 * len(chunk)))()
            e.render_duplex(buf, len(chunk), 2, (C.c_float * len(chunk))(*chunk), 1)
            out.extend(array.array("f", bytes(buf)))
        return out

    def click(self):
        xs = [0.0] * (SR // 10)
        xs[100] = 0.5
        return xs

    def test_far_is_quieter_and_duller(self):
        tones = [0.2 * (math.sin(2 * math.pi * 300 * i / SR) + math.sin(2 * math.pi * 8000 * i / SR))
                 for i in range(SR // 2)]
        near = self.run_through(tones, distance=0.0, walls=0.0)[0::2][SR // 8:]
        far = self.run_through(tones, distance=1.0, walls=0.0)[0::2][SR // 8:]
        self.assertLess(magnitude(far, 300), magnitude(near, 300))
        self.assertLess(magnitude(far, 8000) / magnitude(far, 300), 0.5 * magnitude(near, 8000) / magnitude(near, 300))

    def test_direct_never_late_and_echoes_sooner_further_back(self):
        def first_echo(y):  # the first arrival after the direct sound's few samples
            left = [abs(v) for v in y[0::2]]
            peak = max(left[150:])
            return next(i for i in range(150, len(left)) if left[i] > 0.3 * peak)
        for dist in (0.0, 1.0):
            y = self.run_through(self.click(), distance=dist)
            left = [abs(v) for v in y[0::2]]
            self.assertEqual(max(range(90, 140), key=lambda i: left[i]), 100)
        self.assertLess(first_echo(self.run_through(self.click(), distance=1.0)),
                        first_echo(self.run_through(self.click(), distance=0.0)))

    def test_side_by_the_ears(self):
        y = self.run_through(self.click(), side=1.0, distance=0.0, walls=0.0)
        left, right = [abs(v) for v in y[0::2]], [abs(v) for v in y[1::2]]
        first_r = max(range(90, 140), key=lambda i: right[i])
        first_l = max(range(90, 140), key=lambda i: left[i])
        self.assertEqual(first_r, 100)
        self.assertGreater(first_l, first_r + 20)  # about 0.6 ms later
        self.assertGreater(right[first_r], 2 * left[first_l])

    def test_bounded(self):
        noise = [0.6 * math.sin(i * 0.37) * math.sin(i * 0.0011) for i in range(SR)]
        for d in (0.0, 1.0):
            for side in (-1.0, 1.0):
                y = self.run_through(noise, distance=d, side=side, walls=1.0)
                self.assertTrue(all(math.isfinite(v) for v in y))
                self.assertLess(max(abs(v) for v in y), 1.5)


class CastBells(unittest.TestCase):
    """A cast bell's overtones beat (each is a close pair), where cut wood's do not."""

    def wobble(self, material):
        s = Synth("struck", material=material, size=1.0, hardness=0.6, env_sustain=1.0)
        self.addCleanup(s.close)
        s.e.note_on(72, 1.0)
        x = s.left(SR * 2)[SR // 10:]
        hop = 960  # 20 ms
        e = [math.log(sum(v * v for v in x[i:i + hop]) / hop + 1e-12) for i in range(0, len(x) - hop, hop)]
        return sum(abs(e[i + 1] - 2 * e[i] + e[i - 1]) for i in range(1, len(e) - 1)) / (len(e) - 2)

    def test_bells_beat(self):
        self.assertGreater(self.wobble(0.5), 2 * self.wobble(0.25))


class FieldAction(unittest.TestCase):
    """ACTION: the stick's click on landing, and the snares buzzing when the bass drum sounds."""

    def hf(self, x):
        return sum(abs(x[i] - 2 * x[i - 1] + x[i - 2]) for i in range(2, len(x)))

    def take(self, **kw):
        s = Synth("field", **kw)
        self.addCleanup(s.close)
        s.e.note_on(60, 1.0)
        return s.left(SR // 2)

    def test_stick_click(self):
        on = self.take(drum=0, action=1.0, snares=0.0)[:240]
        off = self.take(drum=0, action=0.0, snares=0.0)[:240]
        self.assertGreater(self.hf(on), 1.3 * self.hf(off))

    def test_snares_answer_the_bass_drum(self):
        on = self.take(drum=2, action=1.0, snares=1.0)[SR // 20:]
        loose = self.take(drum=2, action=1.0, snares=0.0)[SR // 20:]
        self.assertGreater(self.hf(on), 2 * self.hf(loose))


class OrganAction(unittest.TestCase):
    """The organ's ACTION: a knock and a thump as a key goes down, a tick as it comes up."""

    def run_key(self, action):
        s = Synth("positive", action=action, chiff=0.0, wind=0.0, env_sustain=1.0)
        self.addCleanup(s.close)
        s.e.note_on(60, 1.0)
        down = s.left(480)
        s.left(SR // 2)
        s.e.note_off(60)
        up = s.left(480)
        return down, up

    def test_knock_and_tick(self):
        on_down, on_up = self.run_key(1.0)
        off_down, off_up = self.run_key(0.0)
        energy = lambda x: sum(abs(x[i] - x[i - 1]) for i in range(1, len(x)))
        self.assertGreater(energy(on_down), 1.2 * energy(off_down))
        self.assertGreater(energy(on_up), 1.2 * energy(off_up))


class HarpAction(unittest.TestCase):
    """The harpist's hands: a snap as the finger leaves, a palm stopping the string."""

    def take(self, action):
        s = Synth("harp", action=action, shimmer=0.0, decay=0.3, env_release=60.0)
        self.addCleanup(s.close)
        s.e.note_on(60, 1.0)
        down = s.left(480)
        s.left(SR // 4)
        s.e.note_off(60)
        return down, s.left(960)

    def test_snap_and_palm(self):
        hf = lambda x: sum(abs(x[i] - 2 * x[i - 1] + x[i - 2]) for i in range(2, len(x)))
        lo = lambda x: sum(abs(v) for v in x)
        on_d, on_u = self.take(1.0)
        off_d, off_u = self.take(0.0)
        self.assertGreater(hf(on_d), 1.2 * hf(off_d))
        self.assertGreater(lo(on_u), 1.2 * lo(off_u))


class Tonguing(unittest.TestCase):
    """TONGUE: a shawm's note begins with a push and a spit; a slurred one does not."""

    module, quiet = "shawm", {"breath": 0.0}

    def onset(self, tongue, mode=0, second=None):
        s = Synth(self.module, tongue=tongue, play_mode=mode, **self.quiet)
        self.addCleanup(s.close)
        s.e.note_on(62, 1.0)
        x = s.left(1200)
        if second is not None:  # the same first note, then the next with TONGUE at `second`
            s.left(SR // 4)
            s.p.set("m.tongue", second)  # without resetting the engine
            s.e.note_on(64, 1.0)
            x = s.left(1200)
        return sum(abs(x[i] - 2 * x[i - 1] + x[i - 2]) for i in range(2, len(x)))

    def test_tongued_and_slurred(self):
        self.assertGreater(self.onset(1.0), 1.15 * self.onset(0.0))
        self.assertGreater(self.onset(1.0, mode=1, second=1.0), 1.1 * self.onset(1.0, mode=1, second=0.0))
        slurred, still = self.onset(1.0, mode=2, second=1.0), self.onset(1.0, mode=2, second=0.0)
        self.assertLess(abs(slurred - still), 0.02 * still + 1e-6)


class CarnyxTonguing(Tonguing):
    """The carnyx's blasts are tongued the same way."""
    module, quiet = "carnyx", {}


class StrikeIn(unittest.TestCase):
    def test_first_note_squeals_then_settles(self):
        """From an empty bag the chanter's first note sounds an octave high for a moment."""
        s = Synth("pipes", grace=0.0, drones=0.0, drone_note=45, bag=0.5)
        self.addCleanup(s.close)
        s.e.note_on(69, 1.0)
        x = s.left(SR)
        early, late = x[2400:7200], x[SR // 2:]
        ratio = lambda seg: magnitude(seg, 440.0) / (magnitude(seg, 880.0) + 1e-9)
        self.assertLess(ratio(early), 0.3 * ratio(late))  # no fundamental while it squeals
        self.assertLess(abs(cents(peak_hz(late, 380, 500), 440.0)), 30)


class AnvilBeats(unittest.TestCase):
    def test_hard_steel_anvil_rings_with_a_pulse(self):
        """A hard anvil's ring pulses as its paired modes beat."""
        def wobble(metal):
            s = Synth("forge", strike=0, metal=metal, damp=0.0)
            self.addCleanup(s.close)
            s.e.note_on(72, 1.0)
            x = s.left(SR)[SR // 20:]
            hop = 960
            e = [math.log(sum(v * v for v in x[i:i + hop]) / hop + 1e-12) for i in range(0, len(x) - hop, hop)]
            return sum(abs(e[i + 1] - 2 * e[i] + e[i - 1]) for i in range(1, len(e) - 1)) / (len(e) - 2)
        self.assertGreater(wobble(1.0), 0.01)  # a perfect anvil measures about 0.003


def _through(test, lib, module, xs, **params):
    e = Engine(SR, 1024)
    test.addCleanup(e.close)
    e.load_plugin(lib)
    p = ParamStore(e)
    p.register_slot(e.add_input(0, "in"))
    p.register_slot(e.add(module, "fx", 0))
    for k, v in params.items():
        p.set(f"fx.{k}", v)
    e.reset()
    out = array.array("f")
    for at in range(0, len(xs), 1024):
        chunk = xs[at:at + 1024]
        buf = (C.c_float * (2 * len(chunk)))()
        e.render_duplex(buf, len(chunk), 2, (C.c_float * len(chunk))(*chunk), 1)
        out.extend(array.array("f", bytes(buf)))
    return out


def _corr(a, b):
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) + 1e-12
    return num / den


class Ensemble(unittest.TestCase):
    """One voice made a section: as loud, wider, never in perfect step."""

    def tone(self):
        """A bowed-ish note: a bright harmonic tone, its pitch and bow pressure never quite still."""
        out, ph = [], 0.0
        for i in range(SR):
            ph += 2 * math.pi * 330 * (1 + 0.002 * math.sin(i / 3100)) / SR
            out.append(0.2 * sum(math.sin(k * ph) / k for k in range(1, 9)) * (0.7 + 0.3 * math.sin(i / 9000)))
        return out

    def test_a_soloist_passes_untouched(self):
        xs = self.tone()
        y = _through(self, "pk_ensemble", "ensemble", xs, players=1)
        self.assertLess(max(abs(a - b) for a, b in zip(y[0::2], xs)), 1e-5)

    def test_a_section_is_as_loud_and_wider(self):
        xs = self.tone()
        rms = lambda v: math.sqrt(sum(x * x for x in v) / len(v))
        solo = _through(self, "pk_ensemble", "ensemble", xs, players=1)
        band = _through(self, "pk_ensemble", "ensemble", xs, players=5, spread=1.0, loose=0.6)
        l, r = band[0::2][SR // 4:], band[1::2][SR // 4:]
        self.assertLess(_corr(l, r), 0.9)                              # not one point any more
        self.assertLess(abs(20 * math.log10(rms(l + r) / rms(solo[0::2][SR // 4:]))), 3.0)  # each ear
        self.assertTrue(all(math.isfinite(v) for v in band))


class Hall(unittest.TestCase):
    """A long tail: bigger rooms ring longer; the ears hear it differently; it stays bounded."""

    def test_rings_longer_in_a_bigger_room_and_spreads(self):
        click = [0.0] * (SR * 3)
        click[100] = 1.0
        def tail(size):
            y = _through(self, "pk_hall", "hall", click, size=size, mix=1.0, predelay=10.0)
            l, r = y[0::2], y[1::2]
            seg = l[SR:SR + SR // 2]
            return math.sqrt(sum(v * v for v in seg) / len(seg)), _corr(l[SR // 10:SR], r[SR // 10:SR])
        small, big = tail(0.1), tail(0.9)
        self.assertGreater(big[0], 10 * small[0])
        self.assertLess(abs(big[1]), 0.5)

    def test_bounded(self):
        noise = [0.7 * math.sin(i * 0.31) * math.sin(i * 0.0007) for i in range(SR * 2)]
        y = _through(self, "pk_hall", "hall", noise, size=1.0, damp=0.0, mix=1.0)
        self.assertTrue(all(math.isfinite(v) for v in y))
        self.assertLess(max(abs(v) for v in y), 4.0)


class Weather(unittest.TestCase):
    def render(self, seconds=3.0, **params):
        e = Engine(SR, 1024)
        self.addCleanup(e.close)
        e.load_plugin("pk_weather")
        p = ParamStore(e)
        p.register_slot(e.add("weather", "wx", 0))
        for k, v in params.items():
            p.set(f"wx.{k}", v)
        out = array.array("f")
        for _ in range(int(seconds * SR / 1024)):
            buf = (C.c_float * 2048)()
            e.render_multi(buf, 1024, 2)
            out.extend(array.array("f", bytes(buf)))
        return out

    def test_every_element_sounds_alone_and_nothing_without_one(self):
        self.assertEqual(max(abs(x) for x in self.render(1.0)), 0.0)
        for el in ("rain", "wind", "guns", "dig", "woods", "fire"):
            out = self.render(4.0, **{el: 0.8})
            peak = max(abs(x) for x in out)
            self.assertGreater(peak, 0.01, el)
            self.assertLess(peak, 0.95, el)

    def test_the_beds_are_wide(self):
        out = self.render(2.0, rain=0.8, wind=0.8)
        left, right = out[0::2][SR // 2:], out[1::2][SR // 2:]
        self.assertLess(abs(_corr(left, right)), 0.5)
