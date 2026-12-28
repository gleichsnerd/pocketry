"""Pocketry Playground (examples/playground): every demo it lists is there and
packed, the menu chooses one, a demo runs as a program of its own and comes
back, and one that fails says so.
python3 -m unittest discover -s tests -v
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PK_AUDIO", "null")
ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "examples" / "playground"
HANDHELD = ROOT / "pocketry" / "audio" / "_native" / "linux-aarch64"
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("playground_main", APP / "main.py")
pg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pg)

import pygame  # noqa: E402


class Playground(unittest.TestCase):
    def tearDown(self):
        pygame.init()
        pygame.font.init()

    def menu(self, script):
        choice = pg.Choice()
        with mock.patch.dict(os.environ, {"PK_SCRIPT": script, "PK_MAX_FRAMES": "60"}):
            return pg.ask(choice), choice

    def test_the_menu(self):
        self.assertEqual(self.menu("DOWN,A")[0], pg.DEMOS[1][0])
        self.assertEqual(self.menu("UP,A")[0], pg.DEMOS[-1][0])
        self.assertIsNone(self.menu("DOWN,B")[0])

    def test_every_demo_opens_and_comes_back(self):
        with mock.patch.dict(os.environ, {"PK_MAX_FRAMES": "20", "PK_SCRIPT": "A"}):
            for demo, *_rest in pg.DEMOS:
                self.assertEqual(pg.open_demo(demo), 0, demo)

    def test_one_that_fails_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "main.py").write_text("raise SystemExit(3)")
            seen = []

            def ask(choice):
                seen.append(choice.said)
                return "vesper" if len(seen) == 1 else None
            with mock.patch.object(pg, "folder", lambda d: Path(tmp)), mock.patch.object(pg, "ask", ask):
                pg.main()
        self.assertEqual(seen[0], "")
        self.assertIn("Vesper stopped", seen[1])

    @unittest.skipUnless(HANDHELD.is_dir(), "no handheld build present (python3 tools/build_native.py --target linux-aarch64)")
    def test_the_package_has_them_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(ROOT / "tools" / "package_port.py"), str(APP), "--name", "Pocketry Playground",
                            "--no-build", "--out", tmp], check=True, capture_output=True)
            names = zipfile.ZipFile(next(Path(tmp).glob("*.zip"))).namelist()
        for demo, *_rest in pg.DEMOS:
            self.assertIn(f"pocketry-playground/demos/{demo}/main.py", names)
        self.assertFalse([n for n in names if "/user/" in n])
        for lib in ("prism", "sampler", "grain", "prismo_instruments", "chimera"):
            self.assertTrue([n for n in names if n.endswith(f"libpk_{lib}.so")], lib)


if __name__ == "__main__":
    unittest.main()
