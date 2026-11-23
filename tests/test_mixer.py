"""The mixer, measured: levels in dB, the pan law, mute and solo, post-fader
sends, buses, the master chain, separate outputs for an external mixer,
meters, and that strips are ordinary parameters. Then control surfaces:
messages in, values and lights out, soft takeover, banks.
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

from pocketry.audio import fader_db, fader_position  # noqa: E402
from pocketry.audio.host.midi import MidiMessage  # noqa: E402
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from test_screens import AppCase  # noqa: E402

SR = 48000


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / max(1, len(xs)))


class Rig:
    """An engine with a steady sine on each of the given channels."""

    def __init__(self, channels=(0,), strips=True):
        self.e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            self.e.load_plugin(_lib)
        self.p = ParamStore(self.e)
        for c in channels:
            key = f"osc{c}"
            self.p.register_slot(self.e.add("osc", key, c))
            for pid, v in {"drone": 1, "shape": 0.0, "detune": 0.0, "freq": 220.0 * (c + 1), "level": 0.5}.items():
                self.p.set(f"{key}.{pid}", v)
            if strips:
                self.p.register_slot(self.e.add_strip(c, f"ch{c}"))
        self.render(SR // 4)

    def render(self, frames, channels=2):
        buf = (C.c_float * (frames * channels))()
        self.e.render_multi(buf, frames, channels)
        return array.array("f", bytes(buf))

    def level(self, frames=4800, channels=2, which=0):
        x = self.render(frames, channels)
        return rms(x[which::channels])

    def settle(self):
        self.render(SR // 4)

    def close(self):
        self.e.close()


class StripTests(unittest.TestCase):
    def setUp(self):
        self.r = Rig()

    def tearDown(self):
        self.r.close()

    def test_no_strip_and_unity_strip_sound_the_same(self):
        plain = Rig(strips=False)
        self.assertAlmostEqual(plain.level(), self.r.level(), delta=1e-6)
        plain.close()

    def test_level_is_in_decibels_and_bottom_is_silence(self):
        self.r.p.set("osc0.level", 0.1)          # quiet enough that +6 dB stays clear of the output limiter
        self.r.settle()
        unity = self.r.level()
        for db in (-6.0, -20.0, 6.0):
            self.r.p.set("ch0.level", db)
            self.r.settle()
            self.assertAlmostEqual(20 * math.log10(self.r.level() / unity), db, delta=0.05)
        self.r.p.set("ch0.level", -70.0)
        self.r.settle()
        self.assertLess(self.r.level(), 1e-7)

    def test_pan_keeps_the_near_side_and_curves_the_far_side(self):
        def sides():
            x = self.r.render(4800)
            return rms(x[0::2]), rms(x[1::2])
        left0, right0 = sides()
        self.r.p.set("ch0.pan", -1.0)
        self.r.settle()
        left, right = sides()
        self.assertAlmostEqual(left, left0, delta=left0 * 0.001)
        self.assertLess(right, 1e-7)
        self.r.p.set("ch0.pan", 0.5)
        self.r.settle()
        left, right = sides()
        self.assertAlmostEqual(left / left0, math.cos(math.pi / 4), delta=0.002)   # equal-power curve
        self.assertAlmostEqual(right, right0, delta=right0 * 0.001)

    def test_mute_fades_rather_than_clicks(self):
        before = self.r.render(4800)[0::2]
        self.r.p.set("ch0.mute", 1)
        during = self.r.render(4800)[0::2]
        steps = [abs(b - a) for a, b in zip(during, during[1:])]
        normal = max(abs(b - a) for a, b in zip(before, before[1:]))
        self.assertLessEqual(max(steps), normal * 1.6)               # a cut would jump 30 times the wave's own
        self.assertLess(rms(self.r.render(4800)), 1e-7)

    def test_strip_params_are_parameters_like_any_other(self):
        self.assertIn("ch0.level", self.r.p)
        self.r.e.set_lfo(0, 3, self.r.e.slot("ch0").index)          # an LFO on the strip's pan
        self.r.e.set_lfo(0, 4, 1)
        self.r.e.set_lfo(0, 2, 0.5)
        self.r.e.set_lfo(0, 1, 5.0)
        pans = set()
        for _ in range(40):
            self.r.render(256)
            pans.add(round(self.r.e.param_live(self.r.e.slot("ch0").index, 1), 2))
        self.assertGreater(len(pans), 10)
        self.r.e.set_lfo(0, 3, -1)
        self.r.settle()
        at = self.r.e.frames + 4800                                  # and a step's lock on its level
        self.r.e.set_param_at(self.r.e.slot("ch0").index, 0, -70.0, at)
        x = self.r.render(9600)[0::2]
        self.assertGreater(rms(x[:4700]), 0.05)
        self.assertLess(rms(x[4900:]), 1e-6)

    def test_meter_holds_peaks_and_falls_back(self):
        slot = self.r.e.slot("ch0").index
        self.r.render(2400)
        peak = self.r.e.readout(slot, 0)
        self.assertAlmostEqual(peak, 0.5 * 0.4, delta=0.02)        # osc level 0.5, its own headroom 0.4
        self.assertEqual(self.r.e.readout(slot, 0), peak)            # reading changes nothing
        self.r.p.set("ch0.mute", 1)
        self.r.render(SR)
        fell = 20 * math.log10(self.r.e.readout(slot, 0) / peak)
        self.assertAlmostEqual(fell, -20.0, delta=2.0)               # about 20 dB in a second


class RoutingTests(unittest.TestCase):
    def test_solo_silences_other_channels_but_not_buses(self):
        r = Rig(channels=(0, 1))
        r.p.register_slot(r.e.add_strip("a", "fxa"))
        r.p.set("ch0.send_a", 1.0)
        r.p.set("ch1.solo", 1)
        r.settle()
        x = r.render(SR // 2)[0::2]
        f = lambda hz: abs(sum(v * complex(math.cos(2 * math.pi * hz * i / SR), -math.sin(2 * math.pi * hz * i / SR))  # noqa: E731
                               for i, v in enumerate(x))) / len(x)
        self.assertLess(f(220.0), 1e-5)                              # ch0 soloed out, and so is its send
        self.assertGreater(f(440.0), 0.05)
        r.p.set("ch1.solo", 0)
        r.p.set("ch0.solo", 1)
        r.settle()
        x = r.render(SR // 2)[0::2]
        self.assertGreater(f(220.0), 0.05)
        self.assertLess(f(440.0), 1e-5)
        r.close()

    def test_sends_are_post_fader_and_buses_return_to_main(self):
        r = Rig()
        dry = r.level()
        r.p.set("ch0.send_a", 0.5)                                   # a bus with nothing on it: a plain return
        r.settle()
        self.assertAlmostEqual(r.level() / dry, 1.5, delta=0.01)
        r.p.set("ch0.level", -6.0)
        r.settle()
        self.assertAlmostEqual(r.level() / dry, 1.5 * 10 ** (-6 / 20), delta=0.01)   # the send follows the fader
        r.p.register_slot(r.e.add_strip("a", "fxa"))
        r.p.set("fxa.mute", 1)
        r.settle()
        self.assertAlmostEqual(r.level() / dry, 10 ** (-6 / 20), delta=0.01)
        r.close()

    def test_effects_on_a_bus_only_hear_what_is_sent(self):
        r = Rig()
        r.p.register_slot(r.e.add("delay", "echo", "a"))
        r.p.set("echo.mix", 1.0)
        r.p.set("ch0.mute", 1)                                       # nothing dry, nothing sent
        r.settle()
        r.render(SR)
        self.assertLess(r.level(), 1e-6)
        r.close()

    def test_separate_outputs_for_an_external_mixer(self):
        r = Rig(channels=(0, 1))
        r.p.set("ch1.output", 2)                                     # OUT 5-6
        r.e.set_gain(0.5)                                            # the master volume: main only
        r.settle()
        x = r.render(4800, channels=6)
        main, pair1, pair2 = (rms(x[k::6]) for k in (0, 2, 4))
        alone = Rig()
        alone.e.set_gain(0.5)
        alone.settle()
        self.assertAlmostEqual(main, alone.level(), delta=1e-4)       # ch0 only, at half volume
        self.assertLess(pair1, 1e-9)
        self.assertGreater(pair2, 0.1)                               # ch1 at full level: no master gain
        folded = r.render(4800, channels=2)                          # a stereo device: nothing is lost
        self.assertAlmostEqual(rms(folded[0::2]), main * math.sqrt(2), delta=main * 0.02)  # two equal sines
        r.close()
        alone.close()

    def test_master_chain_processes_the_whole_mix(self):
        r = Rig(channels=(0, 1))
        before = r.level()
        r.p.register_slot(r.e.add("filter", "tone", "master"))
        r.p.set("tone.cutoff", 60.0)
        r.settle()
        self.assertLess(r.level(), before * 0.2)
        r.close()

    def test_many_channels_and_strips_fit(self):
        e = Engine(SR, 1024)
        for _lib in ("pk_grain", "pk_osc", "pk_fx"):
            e.load_plugin(_lib)
        for c in range(8):
            e.add("osc", f"o{c}", c)
            e.add_strip(c, f"s{c}")
        e.add_strip("a", "ra")
        e.add_strip("b", "rb")
        e.add("delay", "d", "a")
        e.add("reverb", "rv", "b")
        e.add("filter", "m", "master")
        self.assertEqual(len(e.slots), 21)
        with self.assertRaises(Exception):
            e.add_strip(0, "again")
        e.close()


class FaderLawTests(unittest.TestCase):
    def test_unity_at_three_quarters_and_round_trips(self):
        self.assertEqual(fader_db(0.75), 0.0)
        self.assertEqual(fader_db(0.0), -70.0)
        self.assertAlmostEqual(fader_db(1.0), 5.0, delta=0.01)
        for db in (-60.0, -24.0, -6.0, 0.0, 4.0):
            self.assertAlmostEqual(fader_db(fader_position(db)), db, places=6)


# ---------------------------------------------------------------------------
# the service, the strips on screen, control surfaces
# ---------------------------------------------------------------------------
class SurfaceCase(AppCase):
    def setUp(self):
        super().setUp()
        self.mixer = self.audio.mixer
        for c in range(3):
            self.audio.add("osc", f"o{c}", c)
            self.mixer.channel(c, f"ch{c + 1}")
        self.sent = []
        self.audio.midi.send = self.sent.append

    def feed(self, kind, channel, a, b=0):
        self.audio.midi.handle(MidiMessage(kind, channel, a, b))

    def last(self, kind, a=None, channel=None):
        for m in reversed(self.sent):
            if m.kind == kind and (a is None or m.a == a) and (channel is None or m.channel == channel):
                return m
        return None


class MixerServiceTests(SurfaceCase):
    def test_channels_are_made_once_and_named(self):
        self.assertIs(self.mixer.channel(0), self.mixer.strip("ch1"))
        self.assertEqual([s.key for s in self.mixer.strips], ["ch1", "ch2", "ch3"])
        self.assertEqual(self.mixer.output_names, ["MAIN"])          # a stereo backend
        self.mixer.channel(0).set_fader(0.75)
        self.assertEqual(self.audio.params["ch1.level"].value, 0.0)

    def test_strip_moves_are_saved_and_undoable(self):
        self.audio.params.set("ch2.pan", -0.4)
        path = self.app.save("mix")
        self.audio.params.set("ch2.pan", 0.0)
        self.app.load(path)
        self.assertAlmostEqual(self.audio.params["ch2.pan"].value, -0.4)
        self.audio.params.set("ch2.mute", 1)
        self.app.undo()
        self.assertEqual(self.audio.params["ch2.mute"].value, 0.0)

    def test_channel_strip_component_drives_the_strip(self):
        from pocketry.audio import ChannelStrip, ParamPages
        from pocketry.core.ui import Row
        self.app.push(ParamPages([("MIX", Row(ChannelStrip("ch1"), ChannelStrip("ch2"), flex=1), "")]))
        self.draw()
        self.app.top.focus("param:ch1.level")
        self.press("A")
        self.press("UP", "UP", held=("A",))
        self.assertGreater(self.audio.params["ch1.level"].value, 0.0)
        self.app.top.focus("param:ch2.mute")
        self.press("A")
        self.assertEqual(self.audio.params["ch2.mute"].value, 1.0)

    def test_meters_repaint_only_the_faders(self):
        from pocketry.audio import ChannelStrip, ParamPages
        from pocketry.core.ui import Row
        self.audio.params.set("o0.drone", 1)
        self.app.push(ParamPages([("MIX", Row(ChannelStrip("ch1"), ChannelStrip("ch2"), flex=1), "")]))
        self.draw()
        full = self.app.canvas.get_width() * self.app.canvas.get_height()
        buf = (C.c_float * 2048)()
        for _ in range(4):
            self.audio.engine.render_f32(buf, 1024)
            rects = self.draw()
            self.assertLess(sum(r.w * r.h for r in rects), full * 0.05)   # the meter bars, not the strips


class GenericSurfaceTests(SurfaceCase):
    def setUp(self):
        super().setUp()
        self.surface = self.audio.add_surface("generic")

    def test_fader_takes_hold_only_once_it_reaches_the_value(self):
        level = self.audio.params["ch1.level"]
        self.feed("cc", 0, 0, 10)                                    # far below unity: ignored
        self.assertEqual(level.value, 0.0)
        self.feed("cc", 0, 0, round(0.75 * 127))                     # at the value: takes hold
        self.feed("cc", 0, 0, 50)
        self.assertAlmostEqual(level.value, fader_db(50 / 127), places=4)
        self.audio.params.set("ch1.level", 0.0)                      # changed on screen: let go again
        self.feed("cc", 0, 0, 30)
        self.assertEqual(level.value, 0.0)

    def test_buttons_toggle_and_light(self):
        self.feed("cc", 0, 48 + 1, 127)                              # mute on strip 2
        self.assertEqual(self.audio.params["ch2.mute"].value, 1.0)
        self.feed("cc", 0, 48 + 1, 0)                                # the release does nothing
        self.assertEqual(self.audio.params["ch2.mute"].value, 1.0)
        self.audio.params.set("ch3.solo", 1)                         # changed elsewhere: lit on the surface
        self.assertEqual(self.last("cc", 32 + 2).b, 127)

    def test_its_messages_never_reach_bindings_or_notes(self):
        self.audio.midi.bindings["0:0"] = "o0.level"
        before = self.audio.params["o0.level"].value
        self.feed("cc", 0, 0, 120)
        self.assertEqual(self.audio.params["o0.level"].value, before)
        self.feed("cc", 0, 90, 64)                                   # not the surface's: passes through
        self.feed("note_on", 0, 60, 100)
        self.assertEqual(self.audio.held_notes, {60})

    def test_feedback_on_connect_and_when_values_change(self):
        self.assertEqual(self.last("cc", 0).b, round(0.75 * 127))     # faders sent on connect
        self.sent.clear()
        self.audio.params.set("ch2.level", -12.0)
        self.assertEqual(self.last("cc", 1).b, round(fader_position(-12.0) * 127))

    def test_pan_knob_absolute(self):
        self.feed("cc", 0, 16, 64)                                   # at centre: takes hold
        self.feed("cc", 0, 16, 127)
        self.assertAlmostEqual(self.audio.params["ch1.pan"].value, 1.0)


class MackieSurfaceTests(SurfaceCase):
    def setUp(self):
        super().setUp()
        for c in range(3, 8):
            self.audio.add("osc", f"o{c}", c)
            self.mixer.channel(c, f"ch{c + 1}")
        self.mixer.bus("a", "fxa")
        self.mixer.bus("b", "fxb")
        self.surface = self.audio.add_surface("mackie")

    def bend(self, channel, value):
        self.feed("bend", channel, value & 127, value >> 7)

    def test_motor_faders_jump_and_follow(self):
        self.bend(2, 4000)
        self.assertAlmostEqual(self.audio.params["ch3.level"].value, fader_db(4000 / 16383), places=4)
        self.sent.clear()
        self.bend(2, 4100)
        self.assertIsNone(self.last("bend"))                         # our own move is not echoed back
        self.audio.params.set("ch3.level", 0.0)
        m = self.last("bend", channel=2)
        self.assertEqual((m.b << 7) | m.a, round(0.75 * 16383))

    def test_buttons_are_notes_and_do_not_play(self):
        self.feed("note_on", 0, 16 + 4, 127)                         # mute strip 5
        self.assertEqual(self.audio.params["ch5.mute"].value, 1.0)
        self.assertEqual(self.audio.held_notes, set())
        self.assertEqual(self.last("note_on", 16 + 4).b, 127)        # its light
        self.feed("note_on", 0, 24 + 1, 127)                         # select strip 2
        self.assertEqual(self.surface.selected, "ch2")
        self.assertEqual(self.last("note_on", 24 + 1).b, 127)

    def test_vpots_turn_pan_relatively_with_a_ring(self):
        self.feed("cc", 0, 16, 3)                                    # three clicks clockwise
        self.assertAlmostEqual(self.audio.params["ch1.pan"].value, 0.06, places=5)
        self.feed("cc", 0, 16, 64 + 5)                               # five back
        self.assertAlmostEqual(self.audio.params["ch1.pan"].value, -0.04, places=5)
        self.assertIsNotNone(self.last("cc", 48))

    def test_banks_reach_the_buses(self):
        self.feed("note_on", 0, 47, 127)                             # bank right
        self.assertEqual([s.key for s in self.surface.visible()], ["fxa", "fxb"])
        self.bend(1, 0)
        self.assertEqual(self.audio.params["fxb.level"].value, -70.0)
        self.feed("note_on", 0, 46, 127)                             # back
        self.feed("note_on", 0, 49, 127)                             # one strip right
        self.assertEqual(self.surface.visible()[0].key, "ch2")

    def test_master_fader_is_the_volume_and_is_remembered(self):
        self.bend(8, 8192)
        self.assertAlmostEqual(self.audio.volume, 8192 / 16383, places=3)
        self.assertAlmostEqual(self.app.settings["volume"], 8192 / 16383, places=3)

    def test_choice_is_remembered_and_cycled_from_the_menu(self):
        self.assertEqual(self.app.settings["surface"], "mackie")
        self.audio._cycle_surface()
        self.assertIsNone(self.audio.surface)
        self.audio._cycle_surface()
        self.assertEqual(self.audio.surface.name, "generic")


if __name__ == "__main__":
    unittest.main()
