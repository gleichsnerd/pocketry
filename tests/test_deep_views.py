"""The Drone and Prism screens: every page draws, the faces follow the
sound, routes are edited in place and cleared, a sample is picked from the
library, and the page lists name only real controls."""
import array
import math
import tempfile
import wave
from pathlib import Path

from test_screens import AppCase
from test_views import texts

from pocketry.prismo.drone_ui import DroneFace, DronePages, drone_pages
from pocketry.core.input import InputEvent
from pocketry.prismo import Prismo, PrismPages, prism_pages

SR = 48000


class DeepViews(AppCase):
    def setUp(self):
        super().setUp()
        Prismo(self.audio)
        for lib in ("pk_prismo_instruments", "pk_prism"):
            self.audio.load_plugin(lib)
        self.audio.add("drone", "dr")
        self.audio.add("prism", "pr")
        self.audio.backend.stop()  # the faces read the engine: hold it still, so each draw matches a full one

    def render(self, seconds):
        import ctypes as C
        buf = (C.c_float * 512)()
        for _ in range(int(seconds * SR) // 256):
            self.audio.engine.render_f32(buf, 256)

    def all_pages(self, view):
        self.app.push(view)
        self.draw()
        seen = []
        n = len(drone_pages("dr")) if view.type is DronePages else len(prism_pages("pr"))
        for _ in range(n):
            seen.append(texts(self.app.top.root))
            self.press("R1")
        self.app.pop()
        return seen

    def test_pages_name_real_controls(self):
        for pages in (drone_pages("dr"), prism_pages("pr")):
            for title, ids, *_ in pages:
                if isinstance(ids, list):
                    for pid in ids:
                        self.assertIn(pid, self.audio.params, f"{title}: {pid}")
                        self.assertTrue(pid.startswith(("dr.", "pr.")))
        every = {pid for _t, ids, *_ in drone_pages("dr") if isinstance(ids, list) for pid in ids}
        self.assertEqual(len(every), 112)                                   # every drone control has a place
        every = {pid for _t, ids, *_ in prism_pages("pr") if isinstance(ids, list) for pid in ids}
        self.assertEqual(len(every), 840 - 64 * 6 - 12 * 16)                 # the routes and effects have pages of their own

    def test_drone_draws_every_page(self):
        self.audio.engine.note_on(57, 0.9)
        self.render(0.2)
        seen = self.all_pages(DronePages("dr"))
        joined = [" ".join(s) for s in seen]
        self.assertIn("S1 TYPE", joined[0])
        self.assertIn("WIND", joined[4])
        self.assertIn("SAMPLE 1: (EMPTY)", joined[7])

    def test_drone_face_follows(self):
        self.app.push(DronePages("dr"))
        self.draw()
        self.audio.params.set("dr.s3_type", 5)
        self.audio.params.set("dr.s3_mode", 2)
        self.audio.params.set("dr.bed1_level", 0.6)
        self.draw()                                                         # repaints, partially, matching a full redraw

    def test_drone_sample_from_the_library(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "C3 hum.wav"
            pcm = array.array("h", (int(9000 * math.sin(2 * math.pi * 130.81 * i / SR)) for i in range(SR)))
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())
            self.app.push(DronePages("dr"))
            self.draw()
            for _ in range(7):
                self.press("R1")
            self.app.top.focus("dsmp:dr:2")
            pushed = []
            real = self.app.push
            self.app.push = lambda el: pushed.append(el) or real(el)
            self.press("A")
            self.app.push = real
            pick = pushed[0].props["on_pick"]
            pick(str(path))
            self.draw()
            self.assertEqual(self.app.service("prismo").drone.samples["dr:2"][1], 48)       # C3, from its name
            self.app.pop()
            self.draw()
            self.assertTrue(any("SAMPLE 2: C3 HUM" in t for t in texts(self.app.top.root)))

    def test_prism_draws_every_page(self):
        self.audio.engine.note_on(60, 0.9)
        self.render(0.2)
        seen = self.all_pages(PrismPages("pr"))
        joined = [" ".join(s) for s in seen]
        self.assertIn("A POSITION", joined[0])
        self.assertIn("C START RANDOM", joined[2])
        self.assertIn("1. OFF", joined[12])
        self.assertIn("7. OFF", joined[13])
        self.assertIn("64. OFF", joined[22])
        self.assertIn("FX 1  OFF", joined[23])
        self.assertIn("FX 12 F", joined[28])
        self.assertIn("SPLIT LOW", joined[29])
        self.assertIn("F2 > MAIN", joined[30])                               # each source's own sends
        self.assertIn("CURVE R", joined[31])

    def test_an_effects_page_says_what_its_knobs_do(self):
        self.audio.params.set("pr.fx2_type", 1)                              # REVERB
        seen = self.all_pages(PrismPages("pr"))
        self.assertIn("FX 2  REVERB   A:size   B:decay", " ".join(seen[23]))

    def test_routes_in_place(self):
        p = self.audio.params
        self.app.push(PrismPages("pr"))
        self.draw()
        for _ in range(12):                                                 # past the oscillators, LFOs, macros
            self.press("R1")
        top = self.app.top
        top.focus("route:pr:3:s")

        def held_up(times=1):
            top.dispatch(InputEvent("A", "press"), lambda x: False)
            for _ in range(times):
                top.dispatch(InputEvent("UP", "press"), lambda x: x == "A")
            top.dispatch(InputEvent("A", "release"), lambda x: False)
            self.draw()
        held_up(4)                                                          # OFF -> LFO 1
        self.assertEqual(p["pr.mod3_source"].value, 4)
        top.focus("route:pr:3:d")
        held_up(17)                                                         # -> F1 CUTOFF
        self.assertEqual(p["pr.mod3_dest"].value, 17)
        top.focus("route:pr:3:a")
        held_up(6)
        self.assertGreater(p["pr.mod3_amount"].value, 0.05)
        self.assertTrue(any("3. LFO 1" in t for t in texts(top.root)))
        self.assertTrue(any("F1 CUTOFF" in t for t in texts(top.root)))
        top.dispatch(InputEvent("X", "press"), lambda x: False)
        self.draw()
        self.assertEqual((p["pr.mod3_source"].value, p["pr.mod3_amount"].value), (0, 0.0))

    def test_prism_face_shows_tables(self):
        self.audio.load_wavetable("pr", "Bell", osc="b")
        self.audio.params.set("pr.b_level", 0.8)
        self.app.push(PrismPages("pr"))
        self.draw()
        idx = self.audio.engine.slot("pr").index
        pts = [self.audio.engine.readout(idx, 20100 + i) for i in range(64)]
        self.assertGreater(max(pts) - min(pts), 0.1)                        # B's first frame, readable
        self.assertEqual(self.audio.engine.readout(idx, 20100 + 64 * 999), 0.0)


if __name__ == "__main__":
    import unittest
    unittest.main()


class Overflow(AppCase):
    def test_what_spills_out_of_a_box_is_cut_the_same_both_ways(self):
        """A page too tall for the screen: its last row spills past the box
        that holds it. A repaint that misses the box must agree with a full
        redraw (self.draw checks), so both cut the spill at the box."""
        from pocketry.audio import ParamPages
        Prismo(self.audio)
        for lib in ("pk_prismo_instruments",):
            self.audio.load_plugin(lib)
        self.audio.add("drone", "dr")
        self.audio.backend.stop()
        self.app.push(ParamPages(drone_pages("dr"), view=DroneFace("dr"), cols=4))   # four rows: too tall
        self.draw()
        for _ in range(9):
            self.press("R1")
