"""A note as long as its pattern, or longer, when the pattern comes round: the old one's end is never after the
new one's start, whatever the tempo rounds to; and long notes still end, in the sequence, in a MIDI file, on stop.
python3 -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.audio.sequencing import smf  # noqa: E402
from pocketry.audio.sequencing.clock import Transport  # noqa: E402
from pocketry.audio.sequencing.sequencer import Sequencer  # noqa: E402


class LongNotes(unittest.TestCase):
    def setUp(self):
        self.e = Engine(48000, 512)
        self.addCleanup(self.e.close)
        self.e.load_plugin("pk_osc")
        self.e.add("osc", "o")
        self.sent = []
        on, off = self.e.note_on, self.e.note_off
        self.e.note_on = lambda n, v=1.0, **k: self.sent.append(("on", n, k["when"])) or on(n, v, **k)
        self.e.note_off = lambda n, **k: self.sent.append(("off", n, k["when"])) or off(n, **k)

    def song(self, bpm, length, gate, notes=(60,)):
        seq = Sequencer(self.e, None, Transport(self.e, bpm))
        t = seq.add_track("x", "o")
        t.length = length
        t.edit(0, on=True, notes=list(notes), gate=float(gate))
        return seq, t

    def run_for(self, seq, seconds):
        start = self.e.frames
        for k in range(int(seconds * 100)):
            seq.advance(start + k * 480 + 5760)

    def check(self, times):
        """Every start but the first has the one before it ended already, told in that order."""
        sounding = False
        for kind, _n, _w in sorted(self.sent, key=lambda x: x[2]):          # (sorted keeps the order of those at one time)
            if kind == "on":
                self.assertFalse(sounding, self.sent)
            sounding = kind == "on"
        self.assertGreaterEqual(sum(k == "on" for k, _n, _w in self.sent), times)

    def test_as_long_as_the_pattern_and_longer(self):
        for bpm in (87.3, 96, 113.7, 120, 141.9):
            for gate in (16, 20, 40):
                self.sent.clear()
                seq, _t = self.song(bpm, 16, gate)
                seq.play()
                self.run_for(seq, 12)
                self.check(3)
                seq.stop()

    def test_a_long_note_still_ends_by_itself(self):
        seq, t = self.song(120, 32, 10)
        seq.play()
        self.run_for(seq, 3)
        first = seq.transport.frame_at(0.0)
        self.assertEqual([w - first for k, _n, w in self.sent if k == "off"], [10 * 6000])
        seq.stop()

    def test_another_note_does_not_end_it(self):
        seq, t = self.song(120, 16, 12)
        t.edit(4, on=True, notes=[67], gate=2.0)
        t.edit(8, on=True, notes=[60], gate=1.0)          # the same note again, before it's done
        seq.play()
        self.run_for(seq, 1.9)
        first = seq.transport.frame_at(0.0)
        self.assertEqual([(k, n, (w - first) // 6000) for k, n, w in sorted(self.sent, key=lambda x: x[2])],
                         [("on", 60, 0), ("on", 67, 4), ("off", 67, 6), ("off", 60, 8), ("on", 60, 8), ("off", 60, 9)])
        seq.stop()

    def test_stopping_forgets_them(self):
        seq, _t = self.song(120, 16, 16)
        seq.play()
        self.run_for(seq, .5)
        seq.stop()
        self.sent.clear()
        seq.end_notes()
        self.assertEqual(self.sent, [])

    def test_in_a_midi_file(self):
        seq, _t = self.song(113.7, 16, 20)
        _bpm, tracks = smf.capture(seq, 8.0)
        notes = [(round(b, 2), kind) for b, kind, _a, _v in tracks[0][2] if kind in ("on", "off")]
        self.assertEqual(notes, [(0, "on"), (4.0, "off"), (4.0, "on"), (8.0, "off")])


if __name__ == "__main__":
    unittest.main()
