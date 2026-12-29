"""MIDI files. Written and read back (tempo, names, channels, chords,
programs and controllers); a hand-made type 0 file with running status and
velocity-0 note-offs read; refusals. Export capturing what plays — a step
with no chance left out, a component's octave and the transposer applied,
each track on its own channel, notes held over the end cut there — and
import onto tracks of steps: chords on one step, gate and velocity, the
tempo, a long file filling patterns and becoming a song, one undo step.
python3 -m unittest discover -s tests -v
"""
import os
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Music  # noqa: E402
from pocketry.audio.sequencing import smf  # noqa: E402
from test_screens import AppCase  # noqa: E402


class Files(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip(self):
        path = smf.write(self.dir / "a.mid", 93.5, [
            ("bass", 2, [(0.0, "program", 33, 0), (0.0, "cc", 74, 0.5), (0.0, "on", 36, 0.8), (0.5, "off", 36, 0),
                         (1.0, "on", 36, 1.0), (1.0, "on", 43, 0.4), (2.0, "off", 36, 0), (2.0, "off", 43, 0)]),
            ("lead", 5, [(0.25, "on", 72, 0.6), (3.75, "off", 72, 0)])])
        f = smf.read(path)
        self.assertAlmostEqual(f.bpm, 93.5, places=1)
        self.assertEqual([t.name for t in f.tracks], ["bass", "lead"])
        bass = [(n.start, n.length, n.note, round(n.velocity, 2), n.channel) for n in f.tracks[0].notes]
        self.assertEqual(bass, [(0.0, 0.5, 36, 0.8, 2), (1.0, 1.0, 36, 1.0, 2), (1.0, 1.0, 43, 0.4, 2)])
        self.assertEqual(f.beats, 3.75)                                # the last note's end
        raw = path.read_bytes()
        self.assertEqual(struct.unpack(">HHH", raw[8:14]), (1, 3, 480))
        self.assertIn(bytes([0xC1, 33]), raw)                         # the program, on channel 2
        self.assertIn(bytes([0xB1, 74, 64]), raw)

    def test_type_0_running_status(self):
        body = bytes([0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20,       # 120 BPM
                      0x00, 0x93, 60, 100,                             # channel 4
                      0x00, 64, 90,                                    # running status
                      0x83, 0x60, 60, 0,                               # 480 ticks: velocity 0 = off
                      0x00, 64, 0,
                      0x00, 0xFF, 0x2F, 0x00])
        data = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480) + b"MTrk" + struct.pack(">I", len(body)) + body
        (self.dir / "b.mid").write_bytes(data)
        f = smf.read(self.dir / "b.mid")
        self.assertAlmostEqual(f.bpm, 120.0, places=2)
        self.assertEqual([(n.start, n.length, n.note, n.channel) for n in f.tracks[0].notes],
                         [(0.0, 1.0, 60, 4), (0.0, 1.0, 64, 4)])
        (self.dir / "c.mid").write_bytes(b"RIFF....")
        with self.assertRaises(ValueError):
            smf.read(self.dir / "c.mid")


class Damaged(unittest.TestCase):
    def test_any_damage_is_a_value_error_or_reads(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.mid"
            smf.write(p, 120, [("a", 1, [(k / 4, "on", 60 + k, .8) for k in range(4)] + [(k / 4 + .2, "off", 60 + k, 0) for k in range(4)])])
            good, rng = p.read_bytes(), random.Random(1)
            for _ in range(2000):
                b = bytearray(good)
                for _ in range(rng.randint(1, 4)):
                    b[rng.randrange(len(b))] = rng.randrange(256)
                p.write_bytes(b[:rng.randrange(len(b))] if rng.random() < .4 else b)
                try:
                    smf.read(p)
                except ValueError:
                    pass
            at = good.index(b"\xff\x51\x03") + 3
            p.write_bytes(good[:at] + b"\0\0\0" + good[at + 3:])                      # a tempo of nothing
            self.assertEqual(smf.read(p).bpm, 120.0)

    def test_chunks_it_doesnt_know_are_passed_over(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.mid"
            smf.write(p, 120, [("a", 1, [(0, "on", 60, .8), (1, "off", 60, 0)])])
            b = p.read_bytes()
            p.write_bytes(b[:14] + b"XFIH\0\0\0\x03abc" + b[14:])
            self.assertEqual([n.note for t in smf.read(p).tracks for n in t.notes], [60])


class Music_(AppCase):
    def setUp(self):
        super().setUp()
        for lib in ("pk_wavetable",):
            self.audio.load_plugin(lib)
        self.audio.add("wavetable", "lead")
        self.music = Music(self.app, bpm=110.0)
        self.lead = self.music.add_track("lead", slot="lead", note=60)
        self.bass = self.music.add_track("bass", slot="lead", note=36)

    def test_export_what_plays(self):
        lead, bass = self.lead, self.bass
        lead.set(0, [60, 64], velocity=0.5, gate=2.0)
        lead.set(4, 67, velocity=1.0)
        lead.set(8, 69, chance=0.0)                                   # never plays: not in the file
        lead.set_component(4, "octave", 1)                            # plays an octave up
        bass.set(0, 36)
        bass.set(15, 38, gate=4.0)                                    # held past the end: cut there
        bass.midi_channel = 9
        bass.program = 5
        path = self.music.export_midi(self.dir / "out.mid")
        f = smf.read(path)
        self.assertAlmostEqual(f.bpm, 110.0, places=1)
        got = {t.name: [(round(n.start, 3), n.note, n.channel) for n in t.notes] for t in f.tracks}
        self.assertEqual(got["lead"], [(0.0, 60, 1), (0.0, 64, 1), (1.0, 79, 1)])
        self.assertEqual(got["bass"], [(0.0, 36, 9), (3.75, 38, 9)])
        self.assertLessEqual(f.beats, 4.0)
        self.assertIn(bytes([0xC8, 5]), path.read_bytes())
        self.music.sequencer.transposer.load_dict({**self.music.sequencer.transposer.to_dict(),
                                                    "on": True, "progression": [2], "bars": 1})
        f = smf.read(self.music.export_midi(self.dir / "moved.mid"))
        moved = {t.name: [n.note for n in t.notes] for t in f.tracks}
        self.assertNotEqual(moved["lead"][:2], [60, 64])               # the transposer is in the file
        self.assertEqual(lead.steps[8].chance, 0.0)                    # the live sequence untouched
        self.assertTrue(lead.local)

    def test_import_onto_steps(self):
        smf.write(self.dir / "riff.mid", 96.0, [
            ("keys", 1, [(0.0, "on", 60, 0.5), (0.0, "on", 64, 0.9), (0.5, "off", 60, 0), (1.0, "off", 64, 0),
                         (2.26, "on", 67, 0.7), (2.5, "off", 67, 0)]),
            ("lead", 3, [(1.0, "on", 72, 1.0), (1.25, "off", 72, 0)])])
        before = list(self.lead.steps[:16])
        tracks = self.music.import_midi(self.dir / "riff.mid")
        self.assertAlmostEqual(self.music.sequencer.transport.bpm, 96.0, places=1)
        self.assertEqual([t.name for t in tracks], ["keys", "lead"])
        keys = tracks[0]
        self.assertEqual(keys.slot, "lead")                            # the armed track's slot
        self.assertEqual(keys.steps[0].notes, [60, 64])
        self.assertAlmostEqual(keys.steps[0].velocity, 0.9, places=2)
        self.assertAlmostEqual(keys.steps[0].gate, 4.0, places=2)      # the longer note
        self.assertEqual(keys.steps[9].notes, [67])                    # 2.26 beats: step 9
        self.assertIs(tracks[1], self.lead)                            # same name: replaced
        self.assertEqual([i for i, s in enumerate(self.lead.steps[:16]) if s.on], [4])
        self.assertEqual(keys.length, 16)                              # whole bars
        self.app.history.undo()
        self.assertEqual([s.notes for s in self.lead.steps[:16]], [s.notes for s in before])

    def test_long_file_makes_a_song(self):
        evs = []
        for bar in range(24):                                         # 96 beats: 384 sixteenths, 6 patterns
            evs += [(bar * 4.0, "on", 48 + bar, 0.8), (bar * 4.0 + 1, "off", 48 + bar, 0)]
        smf.write(self.dir / "long.mid", 120.0, [("pad", 1, evs)])
        (t,) = self.music.import_midi(self.dir / "long.mid", slot="lead", set_tempo=False)
        seq = self.music.sequencer
        self.assertEqual(len(seq.song), 6)
        self.assertTrue(seq.song_mode)
        t.select(2)
        self.assertEqual(t.steps[0].notes, [56])                      # bar 9 opens pattern C
        self.assertEqual(self.music.song_beats(), 96.0)
        with self.assertRaises(ValueError):
            smf.write(self.dir / "empty.mid", 120.0, [("x", 1, [])])
            self.music.import_midi(self.dir / "empty.mid")


if __name__ == "__main__":
    unittest.main()
