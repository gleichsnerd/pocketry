"""MIDI that goes wrong: a handler that fails, a keyboard unplugged with keys down, bindings that can't be read."""
import os
import tempfile
import time
import unittest
from pathlib import Path

from pocketry.audio.host.midi import FdPort, MidiHub, PmPort


class Raw:
    """A device file's end of a cable (Linux): pulled out, its reads come back empty."""

    def __init__(self, hub, key="keys"):
        r, self.w = os.pipe()
        hub.add_port(key, FdPort(key, r))

    def play(self, *msgs):
        os.write(self.w, bytes(b for m in msgs for b in m))

    def pull(self):
        os.close(self.w)


class Desktop:
    """The same through pygame.midi, as on Windows and a Mac."""

    def __init__(self, hub, key="keys"):
        self.hub, self.key, self.waiting = hub, key, []
        hub.add_port(key, PmPort(key, self))

    def play(self, *msgs):
        self.waiting.extend(([*m, 0], 0) for m in msgs)

    def pull(self):
        self.hub.remove_port(self.key)

    def poll(self):
        return bool(self.waiting)

    def read(self, n):
        out, self.waiting[:n] = self.waiting[:n], []
        return out

    def close(self):
        pass


CABLES = (Raw, Desktop) if os.name == "posix" else (Desktop,)     # select can't wait on a pipe on Windows


class Ports(unittest.TestCase):
    def hub(self, **kw):
        hub = MidiHub(**kw)
        self.addCleanup(hub.close)
        return hub

    def heard(self, got, n, seconds=3.0):
        end = time.time() + seconds
        while len(got) < n and time.time() < end:
            time.sleep(0.005)
        return [(m.kind, m.channel, m.a) for m in got]

    def test_a_handler_that_fails_doesnt_end_midi(self):
        for cable in CABLES:
            with self.subTest(cable.__name__):
                hub, got = self.hub(), []

                def broken(msg):
                    if msg.a == 60:
                        raise KeyError("an app's own mistake")
                    got.append(msg)
                hub.rt_handlers.append(broken)
                keys = cable(hub)
                self.addCleanup(keys.pull)
                with self.assertLogs("pocketry", "ERROR"):
                    keys.play((0x90, 60, 100), (0x90, 62, 100))
                    self.assertEqual(self.heard(got, 1), [("note_on", 0, 62)])

    def test_keys_down_on_a_port_thats_unplugged_are_let_go(self):
        for cable in CABLES:
            with self.subTest(cable.__name__):
                hub, got = self.hub(), []
                hub.rt_handlers.append(got.append)
                keys = cable(hub)
                keys.play((0x91, 60, 100), (0x91, 64, 100), (0x81, 64, 0), (0xB1, 64, 127))
                self.assertEqual(len(self.heard(got, 4)), 4)
                del got[:]
                keys.pull()
                self.assertEqual(self.heard(got, 2), [("note_off", 1, 60), ("cc", 1, 64)])
                self.assertEqual(got[1].b, 0)                    # and the pedal's up
                self.assertEqual(hub.port_names(), [])

    def test_bindings_that_arent(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "bindings.json"
            path.write_text("[1, 2]")
            self.assertEqual(self.hub(bindings_path=path).bindings, {})

    def test_tempo_after_the_clock_stopped_and_came_back(self):
        from unittest import mock

        from pocketry.audio.host.midi import MidiMessage
        hub, now = self.hub(), [0.0]
        with mock.patch("pocketry.audio.host.midi.time.perf_counter", lambda: now[0]):
            for _ in range(30):
                hub.handle(MidiMessage("clock"))
                now[0] += 60 / 120 / 24
            now[0] += 20.0
            for _ in range(14):
                hub.handle(MidiMessage("clock"))
                now[0] += 60 / 90 / 24
        self.assertAlmostEqual(hub.bpm, 90.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
