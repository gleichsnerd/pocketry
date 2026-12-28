"""The layering itself: who may import whom, and that the core stands alone.
   python3 -m unittest discover -s tests -v
"""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pocketry.core import App, theme as themes  # noqa: E402
from pocketry.core.input import InputEvent  # noqa: E402
from pocketry.core.ui import Screen, Text, component, use_app, use_watch  # noqa: E402

LAYERS = ["core", "audio", "prismo"]  # each may import the ones before it, never the ones after


def imported_layers(path: Path, layer: str) -> set:
    """The pocketry layers a source file imports, resolving relative imports."""
    pkg = ["pocketry"] + list(path.relative_to(ROOT / "pocketry").parts[:-1])
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        targets = []
        if isinstance(node, ast.Import):
            targets = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[: len(pkg) - node.level + 1]
                targets = [".".join(base + ([node.module] if node.module else []))]
                targets += [f"{targets[0]}.{a.name}" for a in node.names]
            elif node.module:
                targets = [node.module]
        for t in targets:
            parts = t.split(".")
            if parts[0] == "pocketry" and len(parts) > 1 and parts[1] in LAYERS:
                found.add(parts[1])
    return found


class DependencyTests(unittest.TestCase):
    def test_layers_only_import_downwards(self):
        problems = []
        for i, layer in enumerate(LAYERS):
            allowed = set(LAYERS[: i + 1])
            for path in sorted((ROOT / "pocketry" / layer).rglob("*.py")):
                extra = imported_layers(path, layer) - allowed
                if extra:
                    problems.append(f"{path.relative_to(ROOT)} imports {sorted(extra)}")
        self.assertEqual(problems, [])

    def test_the_host_never_imports_sequencing(self):
        """Inside audio: the host stands on its own, so an app (or another
        app's sequencer) can use it without the transport and step sequencer."""
        problems = []
        for path in sorted((ROOT / "pocketry" / "audio" / "host").rglob("*.py")):
            pkg = ["pocketry"] + list(path.relative_to(ROOT / "pocketry").parts[:-1])
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    base = pkg[: len(pkg) - node.level + 1] if node.level else []
                    name = ".".join(base + ([node.module] if node.module else []))
                    names = [name] + [f"{name}.{a.name}" for a in node.names]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                else:
                    continue
                if any(n.startswith("pocketry.audio.sequencing") or n.startswith("pocketry.audio.ui.sequencing")
                       for n in names):
                    problems.append(str(path.relative_to(ROOT)))
        self.assertEqual(problems, [])

    def test_audio_names_none_of_prismos_modules(self):
        """The audio layer is anyone's: what Prismo's need of it goes through a Binding."""
        ids = {"prism", "sampled", "pk_prism", "pk_kit", "pk_sampled", "pk_prismo_fx", "pk_prismo_instruments", "drone_samples",
               "gurdy", "carnyx", "shawm", "positive", "goose", "frogs", "moo", "struck"}
        for path in sorted((ROOT / "pocketry" / "audio").rglob("*.py")):
            said = {n.value for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            self.assertEqual(said & ids, set(), path.relative_to(ROOT))

    def test_importing_core_loads_nothing_from_other_layers(self):
        code = ("import sys, pocketry.core, pocketry.core.gallery; "
                "print([m for m in sys.modules if m.startswith('pocketry.') and not m.startswith('pocketry.core')])")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                             env=dict(os.environ, PYGAME_HIDE_SUPPORT_PROMPT="1"))
        self.assertEqual(out.stdout.strip().splitlines()[-1], "[]", out.stderr[-300:])

    def test_core_works_without_the_native_libraries(self):
        """Point the audio layer at an empty folder: core must not notice."""
        code = ("import os, sys; os.environ['PK_NATIVE_DIR'] = sys.argv[1]; "
                "sys.argv = ['main.py']; os.environ['PK_MAX_FRAMES'] = '8'; "
                "import runpy; runpy.run_path('examples/checklist/main.py', run_name='__main__'); print('ran')")
        with tempfile.TemporaryDirectory() as d:
            out = subprocess.run([sys.executable, "-c", code, d], capture_output=True, text=True, cwd=ROOT,
                                 env=dict(os.environ, PYGAME_HIDE_SUPPORT_PROMPT="1", SDL_VIDEODRIVER="dummy"))
        self.assertIn("ran", out.stdout, out.stderr[-400:])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.app = App("Plain", self._tmp.name)

    def tearDown(self):
        self.app.close()
        themes.use(themes.Theme())
        self._tmp.cleanup()

    def press(self, *buttons):
        for b in buttons:
            self.app.top.dispatch(InputEvent(b, "press"))
            self.app._draw(0)

    def labels(self):
        out = []

        def walk(n):
            if n.type == "text" and "item.label" in str(n.element.props.get("style", "")):
                out.append(n.element.args[0])
            for c in n.children:
                walk(c)
        walk(self.app.top.root)
        return out

    def test_an_app_with_no_services_has_a_plain_menu_and_header(self):
        app = self.app
        app.push(Screen(Text("hi"), title="T"))
        app._draw(0)
        self.assertEqual(app.services, {})
        app.open_menu()
        app._draw(0)
        self.assertEqual(self.labels(), ["Files", "Button setup", "Quit"])   # no project items: nothing to save
        self.assertEqual(sorted(app.files.roots), ["projects"])
        with self.assertRaises(LookupError) as ctx:
            app.service("audio")
        self.assertIn("pocketry.audio", str(ctx.exception))

    def test_a_service_joins_projects_menu_header_and_lifecycle(self):
        app = self.app
        log = []

        class Counter:
            def __init__(self, app):
                self.n = 0
                app.provide("counter", self)
                app.project_part("counter", lambda: {"n": self.n}, lambda d: setattr(self, "n", d["n"]))
                app.add_menu(lambda: [(f"Count is {self.n}", lambda: True)])
                app.add_status(CounterBadge)
                app.on_start(lambda: log.append("start"))
                app.on_frame(lambda: log.append("frame"))
                app.on_shutdown(lambda: log.append("stop"))

        @component
        def CounterBadge():
            c = use_app().service("counter")
            return Text(f"#{use_watch(lambda: c.n)}", style="header.load")

        counter = Counter(app)
        self.assertIs(app.counter, counter)
        with self.assertRaises(ValueError):
            app.provide("counter", object())             # a name is taken once
        with self.assertRaises(ValueError):
            app.provide("files", object())               # and may not hide part of the App

        app.push(Screen(Text("hi"), title="T"))
        app._draw(0)

        def header_texts():
            out = []

            def walk(n):
                if n.type == "text" and str(n.element.props.get("style", "")).startswith("header."):
                    out.append(n.element.args[0])
                for ch in n.children:
                    walk(ch)
            walk(app.top.root)
            return out

        self.assertEqual(header_texts(), ["Plain", "T", "#0"])
        counter.n = 7
        rects_before = app.top.stats["rendered"]
        app._draw(0)
        self.assertEqual(header_texts()[-1], "#7")       # the status widget watched its service
        self.assertEqual(app.top.stats["rendered"] - rects_before, 1)

        app.open_menu()
        app._draw(0)
        self.assertEqual(self.labels(), ["Save project", "Save as...", "Load project", "Export bundle", "Import bundle", "Count is 7",
                                         "Files", "Button setup", "Quit"])
        self.press("A")                                  # Save project
        doc = json.loads((app.projects_dir / "UNTITLED.json").read_text())
        self.assertEqual((doc["app"], doc["counter"]), ("Plain", {"n": 7}))
        counter.n = 0
        app.load(app.projects_dir / "UNTITLED.json")
        self.assertEqual(counter.n, 7)

        os.environ["PK_MAX_FRAMES"] = "3"
        try:
            app.pop()
            app.run(Screen(Text("run"), title="R"))      # run() ends by shutting pygame down
        finally:
            del os.environ["PK_MAX_FRAMES"]
            import pygame
            pygame.display.init()
            pygame.font.init()
        self.assertEqual(log, ["start", "frame", "frame", "frame", "stop"])

    def test_project_from_an_app_with_more_parts_still_loads(self):
        app = self.app
        got = {}
        app.project_part("mine", lambda: {"x": 1}, got.update)
        p = app.projects_dir / "OLD.json"
        p.write_text(json.dumps({"format": 1, "name": "OLD", "mine": {"x": 5}, "parameters": {"a.b": 1}}))
        app.load(p)
        self.assertEqual((got, app.project_name), ({"x": 5}, "OLD"))
        p.write_text(json.dumps({"format": 99}))
        with self.assertRaises(ValueError):
            app.load(p)


if __name__ == "__main__":
    unittest.main()
