"""Channels on more than one core (Engine.set_threads): the same sound to the
bit as on one, through notes, ducking, sends and controls moving; threads
come and go while it plays; and an engine closes with them running.
python3 -m unittest discover -s tests -v
"""
import array
import ctypes
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pocketry.audio.host.native import Engine  # noqa: E402


def band():
    e = Engine(48000, 512)
    for lib in ("pk_prismo_instruments", "pk_prismo_instruments", "pk_osc", "pk_fx", "pk_kit"):
        e.load_plugin(lib)
    parts = [e.add(m, f"p{i}", i) for i, m in enumerate(("fm", "string", "osc", "fm", "kit"))]
    strips = [e.add_strip(i, f"s{i}") for i in range(6)]      # the last with nothing on it
    e.add("delay", "echo", "a")
    ids = {p.id: p.index for p in e.strip_spec.params}
    for s in strips:
        e.set_param(s.index, ids["send_a"], .3)
    e.set_param(strips[0].index, ids["duck_from"], 5)         # after it in order: last chunk's
    e.set_param(strips[0].index, ids["duck"], 12)
    e.set_param(strips[3].index, ids["duck_from"], 1)
    e.set_param(strips[3].index, ids["duck"], 9)
    return e, parts, strips, ids


def play(threads, change=()):
    e, parts, strips, ids = band()
    running = e.set_threads(threads)
    out, buf = array.array("f"), (ctypes.c_float * 1024)()
    for k in range(240):
        if k in change:
            e.set_threads(change[k])
        if k % 12 == 0:
            for i, p in enumerate(parts):
                e.note_on(36 + (k // 12) % 8 if i == 4 else 45 + 7 * i + k // 12, .8, slot=p.index)
        if k % 12 == 9:
            for p in parts:
                e.all_notes_off(slot=p.index)
        if k % 20 == 0:
            e.set_param(strips[k // 20 % 5].index, ids["level"], -float(k // 20))
        e.render_f32(buf, 512)
        out.extend(buf)
    e.close()
    return out, running


class Threads(unittest.TestCase):
    def test_the_same_to_the_bit(self):
        one, none = play(0)
        self.assertEqual(none, 0)
        self.assertGreater(max(one), .05)
        for n in (1, 2, 3):
            got, running = play(n)
            self.assertEqual(running, n)
            self.assertEqual(got.tobytes(), one.tobytes(), f"{n} threads")

    def test_changing_how_many_while_it_plays(self):
        one, _ = play(0)
        got, _ = play(1, {40: 3, 90: 0, 130: 2, 200: 1})
        self.assertEqual(got.tobytes(), one.tobytes())
        self.assertLessEqual(play(9)[1], 3)

    def test_controls_from_another_thread(self):
        e, parts, _s, _i = band()
        e.set_threads(2)
        buf, stop = (ctypes.c_float * 1024)(), threading.Event()

        def fiddle():
            k = 0
            while not stop.is_set():
                e.set_threads(k % 4)
                e.note_on(40 + k % 40, .5, slot=parts[k % 5].index)
                k += 1
        t = threading.Thread(target=fiddle)
        t.start()
        for _ in range(1500):
            e.render_f32(buf, 512)
            self.assertTrue(all(abs(x) <= 1 for x in buf[::101]))
        stop.set()
        t.join()
        e.close()


if __name__ == "__main__":
    unittest.main()
