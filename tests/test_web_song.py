"""A song from the browser tracker (tests/data, written by the page's own
SAVE SONG code in web/tracker_smoke.mjs) imported into Pocketry: slots of
its engine made, their sounds loaded, patterns A and B, chains, the groove,
the tempo; held notes' gates running to the next note or note-off; effects
as components, fields and chip locks; row instruments as step presets; one
undo; refusals; and it plays.
python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.audio import Music  # noqa: E402
from test_screens import PrismoCase  # noqa: E402

SONG = HERE / "data" / "web-tracker-song.json"


class WebSong(PrismoCase):
    def setUp(self):
        super().setUp()
        self.music = Music(self.app, bpm=100.0)

    def test_import(self):
        tracks = self.music.import_tracker_song(SONG)
        self.assertEqual([t.name for t in tracks], ["drums", "bass", "lead", "chords"])
        a = self.audio
        self.assertEqual({a.engine.slot(t.slot).module.id for t in tracks}, {"chip"})
        self.assertAlmostEqual(self.music.sequencer.transport.bpm, 132.0)
        drums, bass, lead, chords = tracks
        self.assertEqual(drums.chain, [0, 0, 0, 1])
        self.assertEqual(lead.chain, [0, 1])
        self.assertEqual(a.params["bass.env_release"].value, 40.0)          # Tracker bass, the track's sound
        s = lead.steps
        self.assertEqual(s[0].notes, [76])
        self.assertAlmostEqual(s[0].comps["vibrato"], 0.4)
        self.assertAlmostEqual(s[0].gate, 3 * 0.98)                           # to the next note, row 3
        self.assertAlmostEqual(s[3].gate, 0.98)                               # a note-off on row 4
        self.assertFalse(s[4].on)
        self.assertAlmostEqual(s[14].offset, 3 / 8)                           # DELAY 3
        self.assertEqual(s[12].locks.get("lead.sweep"), 2.0)                  # SWEEP on chip: its own control
        self.assertEqual(chords.steps[0].locks.get("chords.arp"), 3.0)
        self.assertEqual(drums.steps[4].preset, "Tracker snare")              # the row's instrument
        self.assertEqual(drums.steps[0].preset, "")                           # the track's own sound: none needed
        self.assertEqual(bass.steps[0].gate, 5 / 8)                           # LENGTH 5
        self.assertEqual(self.music.groove_name(drums), "STRAIGHT")
        lead.select(1)
        self.assertEqual(lead.steps[0].notes, [81])
        lead.select(0)
        self.app.history.undo()                                               # the steps go in one step
        self.assertFalse(lead.steps[0].on)
        self.music.play()
        self.music.sequencer.advance(self.audio.engine.frames + 48000)

    def test_round_trip(self):
        tracks = self.music.import_tracker_song(SONG)
        lead = tracks[2]
        lead.edit(6, merge=False, gate=0.5)                                   # shorter than the gap
        path = self.music.export_tracker_song(self.dir / "out.json")
        doc = json.loads(path.read_text())
        self.assertEqual(doc["format"], "pocketry-tracker")
        self.assertEqual([t["engine"] for t in doc["tracks"]], ["chip"] * 4)
        self.assertEqual(doc["tracks"][0]["chain"], ["A", "A", "A", "B"])
        rows = doc["tracks"][2]["patterns"][0]
        self.assertEqual((rows[0]["n"], rows[0]["f"], rows[0]["x"]), (76, "VIBRATO", 4))
        self.assertEqual(rows[4]["n"], -1)
        self.assertEqual((rows[6]["f"], rows[6]["x"]), ("LENGTH", 4))         # half a row: said exactly
        self.assertEqual((rows[14]["f"], rows[14]["x"]), ("DELAY", 3))
        self.assertEqual(doc["tracks"][0]["patterns"][0][4]["i"], "Tracker snare")
        again = self.music.import_tracker_song(doc)                         # and back in
        self.assertEqual(again[2].steps[0].notes, [76])

    def test_refusals(self):
        with self.assertRaises(ValueError):
            self.music.import_tracker_song({"format": "something else"})
        doc = json.loads(SONG.read_text())
        doc["tracks"][0]["engine"] = "nope"
        with self.assertRaises(ValueError):
            self.music.import_tracker_song(doc)
        self.audio.load_plugin("pk_prismo_instruments")
        self.audio.add("fm", "drums")
        with self.assertRaises(ValueError):
            self.music.import_tracker_song(SONG)                              # drums is fm here, not chip


if __name__ == "__main__":
    unittest.main()
