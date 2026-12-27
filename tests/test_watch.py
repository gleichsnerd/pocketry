"""The record of how hard the machine's working (host/watch.py): a line a second while there's sound, none in silence.
python3 -m unittest discover -s tests -v
"""
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.host.watch import HEAD, Watch  # noqa: E402


class Record(unittest.TestCase):
    def test_lines(self):
        with tempfile.TemporaryDirectory() as t:
            e, hooks = Engine(48000, 512), []
            self.addCleanup(e.close)
            app = types.SimpleNamespace(user_dir=Path(t), name="T", on_frame=hooks.append)
            w = Watch(app, types.SimpleNamespace(engine=e, sample_rate=48000, backend=types.SimpleNamespace(name="null", block=512)), lambda: "here")
            hooks[0]()
            w.at -= 2
            hooks[0]()                               # silent: nothing to say
            self.assertEqual(len((Path(t) / "perf.csv").read_text().splitlines()), 2)
            e.load = lambda slot=None: .5
            w.at -= 2
            hooks[0]()
            lines = (Path(t) / "perf.csv").read_text().splitlines()
            self.assertEqual((lines[0] + "\n", len(lines)), (HEAD, 3))
            self.assertEqual(len(lines[2].split(",")), len(HEAD.split(",")))
            self.assertIn(",here,", lines[2])
