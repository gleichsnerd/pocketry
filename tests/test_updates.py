"""Incremental updates: what re-renders, what is re-laid-out, what is
repainted, and that the result always matches a full redraw.
   python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from collections import Counter
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from pocketry.core import theme as themes  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core import paint  # noqa: E402
from pocketry.core.ui import (Box, Column, Component, Draw, Row, Text, Tree, Waveform, component, use_frame,  # noqa: E402
                         use_state, use_watch)

pygame.display.init()
pygame.font.init()
AREA = pygame.Rect(0, 0, 300, 200)


def host_rect(tree, text):
    """The rect of the box directly containing the Text that shows `text`."""
    def walk(n):
        if n.type == "text" and n.element.args[0] == text:
            p = n.parent
            while not isinstance(p.type, str):
                p = p.parent
            return p.rect
        for c in n.children:
            got = walk(c)
            if got is not None:
                return got
    return walk(tree.root)


class Case(unittest.TestCase):
    def setUp(self):
        themes.use(themes.Theme())
        self.surf = pygame.Surface(AREA.size)
        self.renders = Counter()
        self.set = {}

    def tearDown(self):
        themes.use(themes.Theme())

    def frame(self, tree):
        """One frame, checked against a from-scratch redraw of the same tree."""
        before = tree.stats.copy()
        rects = tree.frame(self.surf, AREA)
        delta = tree.stats - before
        full = pygame.Surface(AREA.size)
        saved = tree.stats.copy()
        tree.frame(full, AREA, force=True)
        tree.stats = saved
        self.assertEqual(pygame.image.tobytes(self.surf, "RGB"), pygame.image.tobytes(full, "RGB"),
                         "incremental paint differs from a full redraw")
        return rects, delta

    def leaves(self):
        renders, setters = self.renders, self.set

        @component
        def Leaf(name):
            renders[name] += 1
            n, setters[name] = use_state(0)
            return Box(Text(f"{name}:{n}"), height=20, bg="surface", padding=[0, "md"])

        @component
        def Parent():
            renders["parent"] += 1
            return Column(Leaf("a"), Leaf("b"), Leaf("c"), gap="sm", padding="md")

        return Tree(Parent())


class RenderTests(Case):
    def test_idle_frames_do_no_work(self):
        tree = self.leaves()
        rects, delta = self.frame(tree)
        self.assertEqual((rects, delta["rendered"]), ([AREA], 4))
        rects, delta = self.frame(tree)
        self.assertEqual((rects, delta["rendered"], delta["layouts"], delta["painted"], delta["idle"]),
                         ([], 0, 0, 0, 1))

    def test_state_change_renders_one_component_and_repaints_its_box(self):
        tree = self.leaves()
        self.frame(tree)
        before = host_rect(tree, "b:0")
        self.set["b"](7)
        rects, delta = self.frame(tree)
        self.assertEqual(dict(self.renders), {"parent": 1, "a": 1, "b": 2, "c": 1})
        self.assertEqual(delta["rendered"], 1)
        self.assertEqual(len(rects), 1)
        self.assertTrue(before.contains(rects[0]))       # nothing outside b's box was touched
        self.assertLessEqual(delta["painted"], 3)        # the column behind it, the box, its text
        self.assertLessEqual(delta["measured"], 3)       # siblings kept their measurements

    def test_setting_an_equal_value_does_nothing(self):
        tree = self.leaves()
        self.frame(tree)
        self.set["a"](0)
        self.set["a"](lambda v: v)
        rects, delta = self.frame(tree)
        self.assertEqual((rects, delta["rendered"]), ([], 0))

    def test_several_changes_in_one_frame_render_each_component_once(self):
        tree = self.leaves()
        self.frame(tree)
        for v in (1, 2, 3):
            self.set["a"](v)
        self.set["c"](9)
        rects, delta = self.frame(tree)
        self.assertEqual((delta["rendered"], self.renders["a"], self.renders["c"]), (2, 2, 2))
        self.assertEqual(len(rects), 2)                  # two separate boxes, not one big area

    def test_parent_render_skips_children_whose_props_are_equal(self):
        renders = self.renders
        api = {}

        @component
        def Plain(label, items=()):
            renders["plain"] += 1
            return Text(label)

        @component
        def WithHandler(on_press=None):
            renders["handler"] += 1
            return Text("h")

        @component(memo=False)
        def Always():
            renders["always"] += 1
            return Text("always")

        @component
        def Parent():
            n, api["set"] = use_state(0)
            keep, api["set_keep"] = use_state(0)
            renders["parent"] += 1
            return Column(Text(f"n={n}"), Plain("same", items=["x", "y"]), Plain(f"n is {n}", key="dyn"),
                          WithHandler(on_press=lambda: None), WithHandler(on_press=api["set_keep"], key="stable"),
                          Always())

        tree = Tree(Parent())
        self.frame(tree)
        first = dict(renders)
        api["set"](1)
        _rects, delta = self.frame(tree)
        grew = {k: renders[k] - first[k] for k in renders}
        # parent ran; the equal-props Plain and the stable-setter WithHandler were skipped;
        # the Plain whose text changed, the fresh-lambda WithHandler and memo=False ran.
        self.assertEqual(grew, {"parent": 1, "plain": 1, "handler": 1, "always": 1})
        self.assertEqual((delta["rendered"], delta["skipped"]), (4, 2))

    def test_class_components_render_on_set_state_only(self):
        renders = self.renders
        inst = {}

        class Counter(Component):
            state = {"n": 0}

            def render(self):
                renders["c"] += 1
                inst["c"] = self
                return Text(str(self.state["n"]))

        tree = Tree(Column(Counter(), Text("static")))
        self.frame(tree)
        self.frame(tree)
        inst["c"].set_state(n=0)                          # unchanged: no render
        self.frame(tree)
        inst["c"].set_state(n=5)
        _rects, delta = self.frame(tree)
        self.assertEqual((renders["c"], delta["rendered"]), (2, 1))

    def test_watch_follows_outside_data_and_frame_callbacks_run_every_frame(self):
        renders = self.renders
        world = {"name": "one", "other": 0}
        ticks = []

        @component
        def Name():
            renders["name"] += 1
            use_frame(lambda: ticks.append(1))
            return Text(use_watch(lambda: world["name"]))

        tree = Tree(Column(Name(), Text("static")))
        self.frame(tree)
        world["other"] = 1                                # not watched
        self.frame(tree)
        self.assertEqual(renders["name"], 1)
        world["name"] = "two"
        rects, delta = self.frame(tree)
        self.assertEqual((renders["name"], delta["rendered"], len(rects)), (2, 1, 1))
        self.assertGreaterEqual(len(ticks), 3)            # once per frame even when nothing rendered

    def test_theme_change_redraws_everything_even_memoised_components(self):
        tree = self.leaves()
        self.frame(tree)
        themes.use(themes.Theme({"colors": {"surface": "#402010"}}))
        rects, delta = self.frame(tree)
        self.assertEqual((rects, delta["rendered"]), ([AREA], 4))
        box = host_rect(tree, "a:0")
        self.assertEqual(self.surf.get_at(box.center)[:3], (0x40, 0x20, 0x10))


class PaintTests(Case):
    def test_draw_with_watch_repaints_without_rendering(self):
        level = [0.2]
        painted = []

        @component
        def Meter():
            self.renders["meter"] += 1
            return Row(Text("level"),
                       Draw(lambda surf, rect, states: (painted.append(level[0]),
                                                        pygame.draw.rect(surf, (200, 50, 50),
                                                                         (rect.x, rect.y, int(rect.w * level[0]), rect.h))),
                            watch=lambda: level[0], width=100, height=10),
                       gap="md", padding="md")

        tree = Tree(Column(Meter(), Text("below")))
        self.frame(tree)
        self.frame(tree)
        n = len(painted)
        level[0] = 0.9
        rects, delta = self.frame(tree)
        self.assertEqual((self.renders["meter"], delta["rendered"], delta["layouts"]), (1, 0, 0))
        self.assertEqual((len(rects), rects[0].size), (1, (100, 10)))     # exactly the leaf
        self.assertEqual(painted[n], 0.9)
        rects, _ = self.frame(tree)
        self.assertEqual(rects, [])                                        # steady again

    def test_draw_with_watch_is_not_repainted_when_owner_rerenders_with_same_value(self):
        api = {}
        painted = []

        @component
        def Owner():
            n, api["set"] = use_state(0)
            return Column(Text(f"n={n}"),
                          Draw(lambda surf, rect, states: painted.append(1), watch=lambda: "same", height=10),
                          Draw(lambda surf, rect, states: painted.append(2), height=10))

        tree = Tree(Owner())
        tree.frame(self.surf, AREA)
        painted.clear()
        api["set"](1)
        tree.frame(self.surf, AREA)
        self.assertEqual(painted, [2])   # the leaf without a watch cannot know, so it repaints

    def test_playhead_repaints_two_thin_strips(self):
        pos = [0.25]
        peaks = [(-0.5, 0.5)] * 300
        tree = Tree(Column(Waveform(peaks, lambda: pos[0], "wave", height=80), Text("below")))
        self.frame(tree)
        pos[0] = 0.75
        rects, delta = self.frame(tree)
        self.assertEqual((delta["rendered"], len(rects)), (0, 2))
        self.assertTrue(all(r.width <= 6 and r.height == 80 for r in rects))
        pos[0] = 0.752                                  # the two strips touch: one small rectangle
        rects, _ = self.frame(tree)
        self.assertEqual(len(rects), 1)
        self.assertLess(rects[0].width, 14)

    def test_text_pictures_are_reused(self):
        paint._text_cache.clear()
        tree = Tree(Column(Text("same words"), Text("same words"), Text("other")))
        self.frame(tree)
        self.assertEqual(len(paint._text_cache), 2)
        kept = dict(paint._text_cache)
        tree.damage()
        tree.frame(self.surf, AREA)
        self.assertTrue(all(paint._text_cache[k] is v for k, v in kept.items()))
        themes.use(themes.Theme({"colors": {"text": "#ff0000"}}))   # a new theme never reuses old pictures
        tree.frame(self.surf, AREA)
        self.assertEqual(len(paint._text_cache), 4)

    def test_focus_move_repaints_two_boxes_and_renders_nothing(self):
        def cell(name):
            return Box(Text(name, style="param.label"), style="param", focusable=True, focus_id=name, height=24)

        tree = Tree(Column(cell("one"), cell("two"), cell("three"), cell("four"), gap="sm", padding="md"))
        self.frame(tree)
        tree.dispatch(InputEvent("DOWN", "press"))
        rects, delta = self.frame(tree)
        one, two = host_rect(tree, "one"), host_rect(tree, "two")
        self.assertEqual((delta["rendered"], tree.focus_id), (0, "two"))
        self.assertTrue(all(one.union(two).contains(r) for r in rects))
        self.assertFalse(any(r.colliderect(host_rect(tree, "four")) for r in rects))

    def test_removed_and_resized_content_is_cleaned_up(self):
        world = {"rows": ["a", "b", "c", "d"], "tall": False}

        @component
        def Rows():
            rows, tall = use_watch(lambda: (list(world["rows"]), world["tall"]))
            return Column([Box(Text(r), height=40 if tall and r == "a" else 20, bg="surface", key=r) for r in rows],
                          gap="sm", padding="md")

        tree = Tree(Rows())
        self.frame(tree)
        world["rows"] = ["a", "c", "d"]      # remove from the middle: the rest move up
        self.frame(tree)
        world["tall"] = True                 # grow one: the rest move down
        self.frame(tree)
        world["rows"] = []                   # remove everything
        rects, _ = self.frame(tree)
        self.assertEqual(self.surf.get_at((20, 20))[:3], themes.current().color("bg"))
        self.assertTrue(rects)

    def test_many_scattered_changes_collapse_to_few_rectangles(self):
        world = {"v": 0}

        @component
        def Cell(i):
            v = use_watch(lambda: world["v"])
            return Box(Text(f"{i}:{v}"), width=40, height=16, bg="surface")

        tree = Tree(Column([Row([Cell(r * 5 + c, key=c) for c in range(5)], gap="md", key=r) for r in range(5)],
                           gap="md", padding="md"))
        self.frame(tree)
        world["v"] = 1
        rects, delta = self.frame(tree)
        self.assertEqual(delta["rendered"], 25)
        self.assertLessEqual(len(rects), 4)

    def test_surface_that_lost_its_contents_can_be_forced(self):
        tree = self.leaves()
        self.frame(tree)
        self.surf.fill((255, 0, 255))
        self.assertEqual(tree.frame(self.surf, AREA), [])                # the tree cannot know
        self.assertEqual(tree.frame(self.surf, AREA, force=True), [AREA])
        self.assertNotEqual(self.surf.get_at((5, 5))[:3], (255, 0, 255))


class InputTimingTests(Case):
    def test_two_events_in_one_frame_both_see_current_state(self):
        api = {}

        @component
        def Counter():
            n, set_n = use_state(0)
            api["n"] = n
            return Box(Text(n), focusable=True, on_press=lambda: set_n(n + 1))   # the non-functional form

        tree = Tree(Counter())
        tree.frame(self.surf, AREA)
        for _ in range(3):                    # no frame in between
            tree.dispatch(InputEvent("A", "press"))
        tree.frame(self.surf, AREA)
        self.assertEqual(api["n"], 3)

    def test_event_reaches_a_screen_that_has_not_drawn_yet(self):
        hits = []
        tree = Tree(Box(focusable=True, on_press=lambda: hits.append(1)))
        tree.dispatch(InputEvent("A", "press"))
        self.assertEqual(hits, [1])

    def test_unmounted_tree_ignores_late_calls(self):
        tree = self.leaves()
        tree.frame(self.surf, AREA)
        tree.unmount()
        self.assertEqual(tree.frame(self.surf, AREA), [])
        self.assertFalse(tree.dispatch(InputEvent("A", "press")))
        self.assertEqual(self.renders["parent"], 1)   # it was not quietly mounted again


if __name__ == "__main__":
    unittest.main()
