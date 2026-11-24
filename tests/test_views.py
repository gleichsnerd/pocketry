"""Your own views plug in just as well as the library's.

Two kinds of check:
  - the library's views only use what any app can: nothing private on
    another object, and no private helpers beyond declared drawing ones;
  - a knob, a header readout and an LFO view written here, from public
    imports only, get the same behaviour as the library's.
python3 -m unittest discover -s tests -v
"""
import array
import ast
import ctypes as C
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import pygame  # noqa: E402

# public imports only, as an app would write them
from pocketry.audio import ParamKnob, ParamPages, lfo_shape, use_audio, use_param  # noqa: E402
from pocketry.core.ui import Draw, Row, Text, component  # noqa: E402
from pocketry.audio import Music, bar_beat_step, use_music  # noqa: E402
from test_screens import AppCase  # noqa: E402

VIEW_MODULES = ["pocketry/audio/ui/views.py", "pocketry/audio/ui/browser.py", "pocketry/audio/ui/sequencing.py", "pocketry/audio/ui/sampler.py",
                "pocketry/audio/ui/tape.py", "pocketry/audio/ui/players.py", "pocketry/audio/ui/faces.py", "pocketry/audio/ui/creatures.py", "pocketry/audio/ui/presets.py", "pocketry/audio/ui/perform.py", "pocketry/audio/ui/modmatrix.py", "pocketry/audio/ui/tracker.py", "pocketry/audio/ui/arrange.py"]
DRAWING_HELPERS = {"_panel", "_clock", "_keys", "_steps", "_tombola", "_roll", "_cow", "_frame", "_goose", "_frog", "_creature"}  # private helpers a view module may keep: pure drawing, no state


class PublicOnlyTests(unittest.TestCase):
    def test_views_touch_nothing_private_on_other_objects(self):
        for rel in VIEW_MODULES:
            tree = ast.parse((ROOT / rel).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__"):
                    owner = node.value.id if isinstance(node.value, ast.Name) else None
                    self.assertEqual(owner, "self", f"{rel}:{node.lineno} reaches into .{node.attr}")
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        self.assertFalse(alias.name.startswith("_"), f"{rel}:{node.lineno} imports {alias.name}")

    def test_private_helpers_are_only_for_drawing(self):
        for rel in VIEW_MODULES:
            tree = ast.parse((ROOT / rel).read_text())
            private = {n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("_")}
            self.assertLessEqual(private, DRAWING_HELPERS, f"{rel} keeps helpers an app could not use")


# ---------------------------------------------------------------------------
# views written outside the library
# ---------------------------------------------------------------------------
SEEN = {"renders": {}}


@component
def SliderKnob(pid: str):
    """An app's own control: a flat slider with its value beside it."""
    h = use_param(pid)
    SEEN["renders"][pid] = SEEN["renders"].get(pid, 0) + 1
    live = {"v": None}

    def watch():
        live["v"] = round(h.live(), 3) if h.modulated else None
        return (h.norm, live["v"])

    def paint(surf, rect, states):
        pygame.draw.rect(surf, (40, 40, 40), rect)
        pygame.draw.rect(surf, (220, 120, 40), (rect.x, rect.y, int(rect.w * h.norm), rect.h))
        if live["v"] is not None:
            pygame.draw.line(surf, (255, 255, 255), (rect.x + int(rect.w * live["v"]), rect.y),
                             (rect.x + int(rect.w * live["v"]), rect.bottom))

    return Row(Text(h.label), Draw(paint, watch=watch, width=60, height=10), Text(h.tag or h.text), **h.props("hold"))


@component
def TinyStatus():
    audio = use_audio()
    return Text("MY " + ("MIDI" if audio.midi else "-"))


@component
def TinyMusicStatus():
    music = use_music()
    return Text(f"T{music.transport.bpm:.0f}")


def texts(node):
    out = []
    if node.type == "text":
        out.append(str(node.element.args[0]))
    for c in node.children:
        out.extend(texts(c))
    return out


class PlugInTests(AppCase):
    def setUp(self):
        super().setUp()
        SEEN["renders"].clear()

    def render(self, frames):
        buf = (C.c_float * (frames * 2))()
        self.audio.engine.render_f32(buf, frames)
        return array.array("f", bytes(buf))

    def page(self, kind=None, **kw):
        ids = ["delay.time", "delay.feedback", "delay.mix", "reverb.mix"]
        pages = [("MINE", ids, kind) if kind else ("MINE", ids, "knobs")]
        self.app.push(ParamPages(pages, **kw))
        self.draw()

    def test_a_custom_knob_adjusts_resets_and_learns_like_the_library_one(self):
        results = {}
        for name, knob in (("library", ParamKnob), ("mine", SliderKnob)):
            self.audio.params["delay.time"].reset()
            self.page(knob=knob)
            self.app.top.focus("param:delay.time")
            self.press("A")
            self.press("RIGHT", "RIGHT", "UP", held=("A",))
            adjusted = self.audio.params["delay.time"].value
            self.press("X")
            reset = self.audio.params["delay.time"].value
            self.press("SELECT")
            learning = self.audio.midi.learn_target
            self.press("SELECT")
            results[name] = (adjusted, reset, learning, self.audio.midi.learn_target)
            self.app.pop()
        self.assertEqual(results["mine"], results["library"])
        self.assertEqual(results["mine"][2], "delay.time")

    def test_a_page_can_name_its_own_knob(self):
        self.page(kind=SliderKnob)
        self.assertIn("FEEDBACK", texts(self.app.top.root))
        self.assertGreater(SEEN["renders"]["delay.feedback"], 0)

    def test_custom_knob_shows_midi_tag_and_only_re_renders_itself(self):
        self.page(knob=SliderKnob)
        before = dict(SEEN["renders"])
        self.audio.params.set("delay.mix", 0.9)
        self.draw()
        changed = {pid for pid, n in SEEN["renders"].items() if n != before.get(pid)}
        self.assertEqual(changed, {"delay.mix"})
        self.app.top.focus("param:delay.mix")
        self.press("SELECT")
        self.assertIn("LEARN", texts(self.app.top.root))

    def test_custom_knob_sees_lfo_movement_and_repaints_just_its_slider(self):
        self.page(knob=SliderKnob)
        lfo = self.audio.add_lfo(target="delay.mix", shape="TRI", rate=4.0, depth=0.2)
        self.render(1024)
        self.draw()
        full = self.app.canvas.get_width() * self.app.canvas.get_height()
        for _ in range(5):
            self.render(800)
            rects = self.draw()
            self.assertTrue(rects)
            self.assertLess(sum(r.w * r.h for r in rects), full * 0.03)
        self.audio.params.set(f"{lfo}.depth", 0.0)
        self.render(1024)
        self.draw()
        self.render(800)
        self.assertEqual(self.draw(), [])

    def test_header_readouts_can_be_replaced_or_left_out(self):
        from pocketry.audio import Audio
        from pocketry.core import App
        for k, (status, want) in enumerate((("default", None), (TinyStatus, "MY MIDI"), (None, None))):
            app = App("Status", self.dir / f"status{k}")   # (a name a Windows folder can have)
            Audio(app, backend="null", status=status)
            app.push(Text("x"))
            app._draw(0.0)
            labels = [label for make in app.status_items for label in [make]]
            if status is None:
                self.assertEqual(labels, [])
            elif status == "default":
                self.assertEqual(len(labels), 1)
            else:
                self.assertEqual(labels, [TinyStatus])
            app.close()

    def test_music_header_readout_too(self):
        music = Music(self.app, status=TinyMusicStatus)
        self.assertIn(TinyMusicStatus, self.app.status_items)
        music.close()
        self.assertEqual(bar_beat_step(5.25), "2.2.2")

    def test_an_lfo_view_can_be_built_from_public_pieces(self):
        lfo = self.audio.add_lfo(target="delay.mix", shape="TRI", rate=3.0, depth=0.1)
        index = self.audio.params.lfo_index(lfo)
        engine = self.audio.engine
        for shape in (0, 1, 2, 3):  # the periodic shapes: the public drawing matches the engine
            self.audio.params.set(f"{lfo}.shape", shape)
            for _ in range(20):
                self.render(173)
                self.assertAlmostEqual(lfo_shape(shape, engine.lfo_phase(index)), engine.lfo_value(index), delta=1e-3)

    def test_playhead_is_public(self):
        import math
        import struct
        import wave
        path = self.dir / "s.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(48000)))
        self.audio.load_sample("grain", path)
        seen = set()
        for _ in range(10):
            self.render(2400)
            seen.add(round(self.audio.playhead("grain"), 2))
        self.assertGreater(len(seen), 3)
        self.assertTrue(all(0.0 <= v <= 1.0 for v in seen))


if __name__ == "__main__":
    unittest.main()
