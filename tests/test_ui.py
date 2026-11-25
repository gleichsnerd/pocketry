"""Theme, painters, the component runtime and the built-in screens.
Runs headless:  python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from pocketry.core import gallery, paint, theme as themes  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import (Box, Button, Column, Component, Draw, List, Row, Text, Tree, component,  # noqa: E402
                         use_effect, use_memo, use_rect, use_ref, use_state, use_watch)
from pocketry.core.ui.runtime import resolve_style  # noqa: E402

pygame.display.init()
pygame.font.init()
SURF = pygame.Surface((512, 384))
AREA = (0, 0, 512, 384)


def press(tree, *buttons, held=()):
    for b in buttons:
        tree.dispatch(InputEvent(b, "press"), lambda x: x in held)
        tree.frame(SURF, AREA)


def count(surf, rect, color, tol=0):
    r = pygame.Rect(rect)
    return sum(1 for x in range(r.left, r.right) for y in range(r.top, r.bottom)
               if all(abs(a - b) <= tol for a, b in zip(surf.get_at((x, y))[:3], color)))


def boxes(tree, cls):
    """Rects of every host whose style prop names `cls`, in tree order."""
    out = []

    def walk(n):
        if isinstance(n.type, str) and cls in str(n.element.props.get("style", "")).split():
            out.append(n)
        for c in n.children:
            walk(c)
    walk(tree.root)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        themes.use(themes.Theme())

    def tearDown(self):
        themes.use(themes.Theme())


# ---------------------------------------------------------------------------
class ThemeTests(Base):
    def test_defaults_and_partial_override(self):
        t = themes.Theme({"colors": {"accent": "#f00", "brand": [1, 2, 3]}, "space": {"md": 10},
                          "font": {"sizes": {"md": 22, "huge": 90}}})
        self.assertEqual(t.color("accent"), (255, 0, 0))
        self.assertEqual(t.color("brand"), (1, 2, 3))
        self.assertEqual(t.color("bg"), (14, 15, 18))
        self.assertEqual((t.sp("md"), t.sp("sm")), (10, 4))
        self.assertEqual(t.font("huge").get_height(), pygame.font.Font(None, 90).get_height())
        self.assertEqual((t.dim("knob"), t.dim("md"), t.dim(7), t.dim(None, 3)), (46, 10, 7, 3))
        self.assertEqual(t.warnings, [])

    def test_bad_values_are_rejected_with_the_key_named(self):
        for bad, needle in (({"colors": {"bg": "blue"}}, "colors.bg"),
                            ({"space": {"md": -1}}, "space.md"),
                            ({"border": True}, "border"),
                            ({"font": {"sizes": {"md": 2}}}, "font.sizes.md"),
                            ({"styles": {"param": {"bg": "nope"}}}, "styles.param.bg"),
                            ({"styles": {"param": {"font": "giant"}}}, "styles.param.font"),
                            ({"styles": {"param": 3}}, "styles.param")):
            with self.assertRaises(themes.ThemeError) as ctx:
                themes.Theme(bad)
            self.assertIn(needle, str(ctx.exception))
        self.assertEqual(len(themes.Theme({"colours": {}, "styles": {"param": {"wobble": 1}}}).warnings), 2)

    def test_stylesheet_overrides_merge_per_property(self):
        t = themes.Theme({"styles": {"param": {"radius": "lg", "bg": None}, "mine": {"bg": "#123456"}}})
        self.assertEqual(t.styles["param"]["radius"], "lg")
        self.assertNotIn("bg", t.styles["param"])          # null removes a property
        self.assertEqual(t.styles["param"]["gap"], "md")   # the rest of the class is kept
        self.assertEqual(t.color(t.styles["mine"]["bg"]), (0x12, 0x34, 0x56))
        self.assertIn("bg", themes.Theme().styles["param"])  # defaults are not mutated

    def test_shipped_themes_load_and_are_readable(self):
        for name in ("default", "amber", "paper", "dust"):
            t = themes.Theme.load(ROOT / "themes" / f"{name}.json")
            self.assertEqual(t.check(), [], name)
        amber = themes.Theme.load(ROOT / "themes" / "amber.json")
        self.assertEqual(amber.font_file.name, "DejaVuSansMono-Bold.ttf")
        self.assertTrue(amber.styles["param.label"]["upper"])
        bad = themes.Theme({"colors": {"text": "#222222", "bg": "#202020"}})
        self.assertTrue(any("text on bg" in w for w in bad.check()))

    def test_font_families_corner_brackets_glow_and_a_backdrop(self):
        dust = themes.Theme.load(ROOT / "themes" / "dust.json")
        self.assertEqual(dust.font_families["display"].name, "VT323-Regular.ttf")
        self.assertIsNot(dust.font("md", "display"), dust.font("md"))        # a face of its own
        back = dust.backdrop_image((200, 150))
        self.assertIs(back, dust.backdrop_image((200, 150)))                  # made once, kept
        top_right, plain = back.get_at((199, 2))[:3], dust.color("bg")
        self.assertGreater(sum(top_right), sum(plain) + 20)                    # the haze lights a corner
        t = themes.use(themes.Theme({"colors": {"bg": "#000000", "accent": "#ff0000"},
                                     "styles": {"mine": {"corners": "accent", "corner_len": 6, "border_width": 2},
                                                "lit": {"glow": "accent"}}}))
        surf = pygame.Surface((60, 40))
        Tree(Row(Box(style="mine", width=40, height=30), style="screen")).frame(surf, (0, 0, 60, 40))
        red = (255, 0, 0)
        self.assertEqual(surf.get_at((1, 1))[:3], red)                         # a corner
        self.assertEqual(surf.get_at((5, 0))[:3], red)                         # its arm
        self.assertNotEqual(surf.get_at((20, 0))[:3], red)                     # but no full edge
        surf.fill((0, 0, 0))
        Tree(Row(Box(style="lit", width=40, height=30), style="screen")).frame(surf, (0, 0, 60, 40))
        self.assertGreater(surf.get_at((0, 15))[0], 0)                         # light at the edge
        self.assertEqual(surf.get_at((20, 15))[:3], (0, 0, 0))                 # none in the middle
        themes.use(themes.Theme())
        self.assertIsNotNone(t)

    def test_missing_font_and_broken_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "theme.json"
            p.write_text(json.dumps({"font": {"file": "nope.ttf"}}))
            self.assertIn("font file not found", themes.Theme.load(p).warnings[0])
            p.write_text("{not json")
            with self.assertRaises(themes.ThemeError):
                themes.Theme.load(p)


# ---------------------------------------------------------------------------
class PaintTests(Base):
    def setUp(self):
        self.t = themes.use(themes.Theme({"radius": {"sm": 0, "md": 0, "lg": 0}}))
        self.s = pygame.Surface((240, 120))
        self.s.fill(self.t.color("bg"))

    def test_bar_fill_follows_value(self):
        r = (10, 10, 200, 10)
        paint.bar(self.s, r, 0.25)
        self.assertEqual(count(self.s, r, self.t.color("accent_alt")), 50 * 10)
        paint.bar(self.s, r, 0.5, selected=True)
        self.assertEqual(count(self.s, r, self.t.color("accent")), 100 * 10)
        paint.bar(self.s, r, 7.0)
        self.assertEqual(count(self.s, r, self.t.color("accent_alt")), 200 * 10)
        paint.bar(self.s, r, 0.75, bipolar=True)
        self.assertEqual(self.s.get_at((30, 15))[:3], self.t.color("track"))
        self.assertEqual(self.s.get_at((140, 15))[:3], self.t.color("accent_alt"))

    def test_meter_scale_and_clip_colour(self):
        r = (10, 10, 100, 6)
        paint.meter(self.s, r, 10 ** (-24 / 20))  # -24 dB is half of a -48 dB scale
        self.assertEqual(count(self.s, r, self.t.color("accent_alt")), 50 * 6)
        paint.meter(self.s, r, 1.0)
        self.assertEqual(count(self.s, r, self.t.color("danger")), 600)

    def test_label_alignment_and_fitting(self):
        box = pygame.Rect(20, 20, 80, 30)
        self.assertEqual(paint.label(self.s, "Hi", box).left, box.left)
        self.assertEqual(paint.label(self.s, "Hi", box, align="right").right, box.right)
        self.assertEqual(paint.label(self.s, "Hi", box, align="center").centerx, box.centerx)
        self.assertLessEqual(paint.label(self.s, "a very long file name that cannot fit.wav", box).width, 80)

    def test_dial_is_cached_and_follows_value(self):
        paint._knob_cache.clear()
        cell = pygame.Rect(10, 5, 60, 60)
        paint.dial(self.s, cell, 0.8, selected=True)
        high = count(self.s, cell, self.t.color("accent"), tol=6)
        paint.dial(self.s, cell, 0.8, selected=True)
        self.assertEqual(len(paint._knob_cache), 1)
        self.s.fill(self.t.color("bg"))
        paint.dial(self.s, cell, 0.1, selected=True)
        self.assertLess(count(self.s, cell, self.t.color("accent"), tol=6), high // 2)

    def test_scroll_window(self):
        self.assertEqual([paint.scroll_window(30, s, 10) for s in (0, 15, 29)], [0, 10, 20])
        self.assertEqual(paint.scroll_window(5, 4, 10), 0)


# ---------------------------------------------------------------------------
class RuntimeTests(Base):
    def test_calling_a_component_builds_an_element_without_running_it(self):
        ran = []

        @component
        def Thing(label, big=False):
            ran.append(label)
            return Text(label)

        el = Thing("x", big=True, key="k")
        self.assertEqual((ran, el.key, el.props), ([], "k", {"big": True}))
        tree = Tree(el)
        tree.frame(SURF, AREA)
        self.assertEqual(ran, ["x"])

    def test_children_are_flattened_and_falsy_ones_dropped(self):
        el = Box("a", None, False, "", [Text("b"), [Text("c")]], 0 and Text("never"), 7)
        self.assertEqual([c.args[0] for c in el.args], ["a", "b", "c", "0", "7"])

    def test_state_survives_renders_and_setter_accepts_a_function(self):
        api = {}

        @component
        def Counter():
            n, set_n = use_state(5)
            api["set"], api["n"] = set_n, n
            return Text(n)

        tree = Tree(Counter())
        tree.frame(SURF, AREA)
        api["set"](6)
        tree.frame(SURF, AREA)
        api["set"](lambda v: v * 2)
        tree.frame(SURF, AREA)
        self.assertEqual(api["n"], 12)

    def test_keys_keep_state_when_items_move_and_position_does_not(self):
        seen = {}

        @component
        def Item(name):
            ident = use_ref(lambda: name)  # remembers who it was first rendered as
            seen[name] = ident.current
            return Text(name)

        order = ["a", "b", "c"]

        @component
        def Keyed():
            return Column([Item(n, key=n) for n in use_watch(lambda: list(order))])

        @component
        def Unkeyed():
            return Column([Item(n) for n in use_watch(lambda: list(order))])

        for comp, expect in ((Keyed, {"a": "a", "b": "b", "c": "c"}), (Unkeyed, {"c": "a", "b": "b", "a": "c"})):
            order[:] = ["a", "b", "c"]
            tree = Tree(comp())
            tree.frame(SURF, AREA)
            order[:] = ["c", "b", "a"]
            tree.frame(SURF, AREA)
            self.assertEqual(seen, expect, comp.__name__)

    def test_effects_run_on_deps_change_and_clean_up_on_unmount(self):
        log = []
        show = [True]
        dep = [1]

        @component
        def Child():
            d = use_watch(lambda: dep[0])
            use_effect(lambda: log.append(f"run{d}") or (lambda: log.append(f"clean{dep[0]}")), (d,))
            return Text("child")

        @component
        def Parent():
            return Box(use_watch(lambda: show[0]) and Child())

        tree = Tree(Parent())
        tree.frame(SURF, AREA)
        tree.frame(SURF, AREA)          # same deps: nothing happens
        dep[0] = 2
        tree.frame(SURF, AREA)          # deps changed: clean up, run again
        show[0] = False
        tree.frame(SURF, AREA)          # removed: clean up
        self.assertEqual(log, ["run1", "clean2", "run2", "clean2"])

    def test_memo_recomputes_only_when_deps_change(self):
        calls = []
        dep = [1]

        @component
        def M():
            d = use_watch(lambda: dep[0])
            use_memo(lambda: calls.append(d), (d,))
            return Text("m")

        tree = Tree(M())
        for d in (1, 1, 2, 2):
            dep[0] = d
            tree.frame(SURF, AREA)
        self.assertEqual(calls, [1, 2])

    def test_class_components_have_state_and_lifecycle(self):
        log = []

        class Counter(Component):
            state = {"n": 0}

            def did_mount(self):
                log.append("mount")

            def will_unmount(self):
                log.append(f"unmount at {self.state['n']}")

            def render(self):
                return Button(str(self.state["n"]), on_press=lambda: self.set_state(n=self.state["n"] + 1))

        tree = Tree(Counter())
        tree.frame(SURF, AREA)
        press(tree, "A", "A", "A")
        self.assertEqual(Counter.state, {"n": 0})      # instances do not share state
        tree.unmount()
        self.assertEqual(log, ["mount", "unmount at 3"])

    def test_hooks_outside_a_component_are_an_error(self):
        with self.assertRaises(RuntimeError):
            use_state(0)


# ---------------------------------------------------------------------------
class LayoutTests(Base):
    def rects(self, element, area=(0, 0, 400, 100)):
        tree = Tree(element)
        tree.frame(SURF, area)
        root = tree.root
        return [tuple(k.rect) for k in root.hosts]

    def test_row_fixed_flex_gap_and_padding(self):
        got = self.rects(Row(Box(width=50), Box(flex=1), Box(flex=3), gap=10, padding=[5, 20]))
        self.assertEqual(got, [(20, 5, 50, 90), (80, 5, 72, 90), (162, 5, 218, 90)])
        self.assertEqual(got[-1][0] + got[-1][2], 380)   # ends exactly at the right padding

    def test_column_and_token_sizes(self):
        got = self.rects(Column(Box(height="row"), Box(flex=1), gap="md", padding="sm"))
        self.assertEqual(got, [(4, 4, 392, 26), (4, 38, 392, 58)])

    def test_justify_and_align(self):
        kid = dict(width=40, height=20)
        self.assertEqual(self.rects(Row(Box(**kid), Box(**kid), justify="center", align="center")),
                         [(160, 40, 40, 20), (200, 40, 40, 20)])
        self.assertEqual(self.rects(Row(Box(**kid), Box(**kid), justify="end", align="end")),
                         [(320, 80, 40, 20), (360, 80, 40, 20)])
        self.assertEqual(self.rects(Row(Box(**kid), Box(**kid), Box(**kid), justify="between")),
                         [(0, 0, 40, 20), (180, 0, 40, 20), (360, 0, 40, 20)])

    def test_max_size_caps_a_flex_child(self):
        got = self.rects(Column(Box(flex=1, max_height=30), Box(flex=1, max_height=30)))
        self.assertEqual([r[3] for r in got], [30, 30])

    def test_text_is_measured_and_components_are_transparent_to_layout(self):
        @component
        def Wrapper(*kids):
            return kids  # a component may return several elements

        w = themes.current().font("md").size("Hello")[0]
        got = self.rects(Row(Wrapper(Text("Hello"), Box(flex=1)), Box(width=30)))
        self.assertEqual([r[2] for r in got], [w, 400 - w - 30, 30])

    def test_use_rect_is_ready_on_the_first_painted_frame(self):
        seen = []

        @component
        def Sized():
            seen.append(use_rect())
            return Box(flex=1)

        Tree(Row(Box(width=100), Sized())).frame(SURF, (0, 0, 400, 100))
        self.assertEqual((seen[0], tuple(seen[-1])), (None, (100, 0, 300, 100)))
        self.assertEqual(len(seen), 2)  # one extra render, then it is known


# ---------------------------------------------------------------------------
class StyleTests(Base):
    def test_order_class_then_variant_then_inline_then_props(self):
        t = themes.use(themes.Theme({"styles": {"x": {"bg": "surface", "gap": 1, "radius": "sm"},
                                               "x:focus": {"bg": "accent", "gap": 2}}}))
        self.assertEqual(resolve_style(t, {"style": "x"}, set())["bg"], "surface")
        s = resolve_style(t, {"style": ["x", {"gap": 3, ":focus": {"radius": "lg"}}], "gap": 4}, {"focus"})
        self.assertEqual((s["bg"], s["gap"], s["radius"]), ("accent", 4, "lg"))
        self.assertEqual(resolve_style(t, {"style": "x nonexistent"}, set())["gap"], 1)

    def test_state_on_a_box_applies_to_what_is_inside_it(self):
        tree = Tree(Column(Row(Text("a", style="param.label"), style="param", focusable=True),
                           Row(Text("b", style="param.label"), style="param", focusable=True)))
        tree.frame(SURF, AREA)
        first, second = tree.root.hosts
        self.assertEqual((first.style.get("border"), first.hosts[0].style["color"]), ("accent", "text"))
        self.assertEqual((second.style.get("border"), second.hosts[0].style["color"]), (None, "muted"))

    def test_a_theme_restyles_components_without_code_changes(self):
        el = Row(Text("a", style="param.label"), style="param", states=("focus",))
        for theme, border in ((themes.Theme(), (255, 172, 64)),
                              (themes.Theme({"styles": {"param:focus": {"border": "danger"}}}), (240, 92, 92))):
            themes.use(theme)
            SURF.fill((0, 0, 0))
            Tree(el).frame(SURF, (0, 0, 200, 30))
            self.assertEqual(SURF.get_at((100, 0))[:3], border)

    def test_draw_leaf_gets_its_rect_and_states(self):
        got = []
        tree = Tree(Row(Draw(lambda surf, rect, states: got.append((tuple(rect), set(states))), width=30),
                        focusable=True, padding=5))
        tree.frame(SURF, (0, 0, 100, 40))
        self.assertEqual(got, [((5, 5, 30, 30), {"focus"})])


# ---------------------------------------------------------------------------
class FocusTests(Base):
    def grid(self, log):
        def cell(name, **kw):
            return Box(Text(name), focusable=True, focus_id=name, flex=1,
                       on_press=lambda: log.append(name), **kw)
        return Column(Row(cell("a"), cell("b"), cell("c"), flex=1),
                      Row(cell("d"), cell("e", autofocus=True), cell("f"), flex=1))

    def test_spatial_movement_wraps_and_a_presses(self):
        log = []
        tree = Tree(self.grid(log))
        tree.frame(SURF, AREA)
        self.assertEqual(tree.focus_id, "e")           # autofocus wins over "first"
        steps = [("UP", "b"), ("RIGHT", "c"), ("RIGHT", "a"), ("DOWN", "d"), ("DOWN", "a"), ("LEFT", "c")]
        for button, expect in steps:
            press(tree, button)
            self.assertEqual(tree.focus_id, expect, button)
        press(tree, "A")
        self.assertEqual(log, ["c"])

    def test_events_bubble_from_the_focused_box_and_can_be_stopped(self):
        log = []

        def handler(name, stop):
            return lambda ev: log.append(name) or stop

        tree = Tree(Column(Box(Box(focusable=True, on_button=handler("leaf", False), on_press=lambda: log.append("press")),
                               on_button=handler("mid", False)), on_button=handler("root", False)))
        tree.frame(SURF, AREA)
        press(tree, "A")
        self.assertEqual(log, ["leaf", "mid", "root", "press"])
        log.clear()
        tree = Tree(Column(Box(Box(focusable=True, on_press=lambda: log.append("press")),
                               on_button=handler("mid", True)), on_button=handler("root", False)))
        tree.frame(SURF, AREA)
        press(tree, "A")
        self.assertEqual(log, ["mid"])                # handled: no bubbling further, no default press

    def test_adjust_modes(self):
        log = []
        row = Box(focusable=True, adjust="x", height=20,
                  on_adjust=lambda steps, fine: log.append((steps, fine)))
        tree = Tree(Column(row, Box(focusable=True, focus_id="other", height=20)))
        tree.frame(SURF, AREA)
        press(tree, "RIGHT", "LEFT")
        press(tree, "RIGHT", held=("Y",))
        self.assertEqual(log, [(1, False), (-1, False), (1, True)])
        press(tree, "DOWN")
        self.assertEqual(tree.focus_id, "other")       # the other axis still moves focus

        log.clear()
        knob = Box(focusable=True, focus_id="k", adjust="hold", flex=1,
                   on_adjust=lambda steps, fine: log.append(steps))
        tree = Tree(Row(knob, Box(focusable=True, focus_id="next", flex=1)))
        tree.frame(SURF, AREA)
        press(tree, "RIGHT", "UP", "DOWN", "LEFT", held=("A",))
        self.assertEqual((log, tree.focus_id), ([1, 5, -5, -1], "k"))
        press(tree, "RIGHT")
        self.assertEqual(tree.focus_id, "next")        # without A the d-pad moves

    def test_focus_finds_a_new_home_when_its_box_disappears(self):
        show = [True]

        @component
        def Two():
            return Column(use_watch(lambda: show[0]) and Box(focusable=True, focus_id="gone", height=10),
                          Box(focusable=True, focus_id="stay", height=10),
                          Box(focusable=True, focus_id="off", disabled=True, height=10))

        tree = Tree(Two())
        tree.frame(SURF, AREA)
        self.assertEqual(tree.focus_id, "gone")
        show[0] = False
        tree.frame(SURF, AREA)
        self.assertEqual(tree.focus_id, "stay")
        self.assertEqual([n.fid for n in tree.focusables], ["stay"])   # disabled boxes cannot take focus


# ---------------------------------------------------------------------------
class ListTests(Base):
    def test_only_visible_rows_are_built_and_scrolling_follows(self):
        picked = []
        # the root always fills the screen, so the 100 px box goes one level down
        tree = Tree(Column(Column(List([f"item {i}" for i in range(200)], on_select=picked.append), height=100)))
        tree.frame(SURF, AREA)
        rows = boxes(tree, "item")
        self.assertEqual(len(rows), 3)                 # 100 px tall, 26 px rows + 2 px gaps
        self.assertEqual(rows[0].hosts[0].element.args[0], "item 0")
        press(tree, "DOWN", "DOWN", "DOWN", "DOWN", "DOWN")
        self.assertEqual([r.hosts[0].element.args[0] for r in boxes(tree, "item")],
                         ["item 4", "item 5", "item 6"])
        press(tree, "A")
        self.assertEqual(picked, [5])
        press(tree, *["UP"] * 6)                       # wraps from the first row to the last
        self.assertEqual(boxes(tree, "item")[-1].hosts[0].element.args[0], "item 199")

    def test_controlled_index_and_tuple_items(self):
        index = [1]
        changes = []

        @component
        def Host():
            return Column(List([("docs/", "", "folder"), ("a.wav", "12K")], index=index[0],
                               on_change=lambda i: (changes.append(i), index.__setitem__(0, i))), height=100)

        tree = Tree(Host())
        tree.frame(SURF, AREA)
        rows = boxes(tree, "item")
        self.assertEqual([("active" in r.states) for r in rows], [False, True])
        self.assertEqual(rows[0].hosts[0].style["color"], "accent_alt")   # folder variant
        self.assertEqual(rows[1].hosts[1].element.args[0], "12K")
        press(tree, "DOWN")
        self.assertEqual((changes, index[0]), ([0], 0))

    def test_empty_list(self):
        tree = Tree(Column(List([], empty="(empty)"), height=100))
        tree.frame(SURF, AREA)
        press(tree, "DOWN", "A")                       # nothing to do, nothing breaks
        self.assertEqual(boxes(tree, "item"), [])


class GalleryTests(Base):
    def test_every_component_renders_in_every_shipped_theme(self):
        for name in ("default", "amber", "paper", "dust"):
            t = themes.Theme.load(ROOT / "themes" / f"{name}.json")
            sheet = gallery.render(t)
            self.assertEqual(sheet.get_at((2, 200))[:3], t.color("bg"))
            self.assertGreater(count(sheet, (0, 0, 512, 60), t.color("accent")), 50)


if __name__ == "__main__":
    unittest.main()
