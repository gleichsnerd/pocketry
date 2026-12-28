"""A preset can name a player (an arpeggio, say), which starts when it loads."""
import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


class PresetPlayers(unittest.TestCase):
    """A preset naming a player makes it the active one when it loads."""

    def setUp(self):
        from test_studio_views import StudioCase
        self.case = StudioCase("run")
        self.case.setUp()
        self.audio, self.music = self.case.audio, self.case.music
        folder = self.audio.presets.dir / "osc"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "Arp.json").write_text(json.dumps({"version": 1, "module": "osc", "values": {},
                                                     "player": {"kind": "ARPEGGIO", "type": "DOWN", "rate": "1/8",
                                                                "octaves": 2, "gate": 0.3, "bogus": 1}}))
        (folder / "Plain.json").write_text(json.dumps({"version": 1, "module": "osc", "values": {}}))

    def tearDown(self):
        self.case.tearDown()

    def test_loading_starts_the_arpeggio(self):
        self.audio.presets.load("osc", "Arp")
        p = self.music.player
        self.assertEqual((p.kind, p.type, p.rate, p.octaves, p.gate, p.slot), ("ARPEGGIO", "DOWN", "1/8", 2, 0.3, "osc"))
        self.assertFalse(hasattr(p, "bogus"))
        self.audio.presets.load("osc", "Plain")                         # one without leaves it be
        self.assertIs(self.music.player, p)

    def test_it_can_be_turned_off(self):
        self.music.preset_players = False
        self.audio.presets.load("osc", "Arp")
        self.assertIsNone(self.music.player)


if __name__ == "__main__":
    unittest.main()
