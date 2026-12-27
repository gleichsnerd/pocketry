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


@unittest.skipUnless(sys.platform == "linux", "asks Linux what its threads are")
class Helpers(unittest.TestCase):
    def test_they_never_run_ahead_of_the_thread_they_help(self):
        """A helper ahead of the audio thread, on its core, holds it up for a tenth of a second at a time."""
        import ctypes
        import os
        import threading
        before = {int(t) for t in os.listdir("/proc/self/task")}
        e = Engine(48000, 512)
        self.addCleanup(e.close)
        e.load_plugin("pk_osc")
        for c in range(3):
            e.add("osc", f"o{c}", c)
        e.set_threads(2)
        helpers = {int(t) for t in os.listdir("/proc/self/task")} - before
        self.assertEqual(len(helpers), 2)
        buf = (ctypes.c_float * 1024)()
        place = lambda t: (os.sched_getscheduler(t) & ~0x40000000, os.sched_getparam(t).sched_priority)          # noqa: E731
        e.render_f32(buf, 512)
        self.assertEqual({place(t) for t in helpers}, {(os.SCHED_OTHER, 0)})
        got = []

        def sound():
            try:
                os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(50))
            except OSError:
                return
            e.render_f32(buf, 512)
            got.extend(place(t) for t in helpers)
        t = threading.Thread(target=sound)
        t.start()
        t.join()
        self.assertIn(set(got), (set(), {(os.SCHED_FIFO, 49)}))
