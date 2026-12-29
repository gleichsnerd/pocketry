"""Sample packs: what names say (tempo, key, role, kind), loops paired with
their MIDI, song starters grouped, keys that fit, and each kind used: a
loop sliced on its own grid at the song's tempo, a one-shot across the
keys, MIDI onto a track, a texture into the drone, a song starter made a
song; the browser's tabs, roles, filters, preview and menu."""
import array
import math
import tempfile
import unittest
import wave
from pathlib import Path

from test_screens import PrismoCase
from test_views import texts

from pocketry.audio import Music
from pocketry.audio.host.packs import Pack, key_fits, parse_bpm, parse_key
from pocketry.audio.sequencing import smf
from pocketry.audio.ui.packs import (PackBrowser, set_song_from, use_loop, use_midi, use_oneshot,
                                     use_starter)

SR = 48000


def write_wav(path: Path, seconds: float, hz: float = 220.0, beats_at: float | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(seconds * SR)
    pcm = array.array("h")
    beat = int(60 / beats_at * SR) if beats_at else 0
    for i in range(n):
        env = math.exp(-(i % beat) / (0.05 * SR)) if beat else 1.0
        pcm.append(int(12000 * env * math.sin(2 * math.pi * hz * i / SR)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())


def write_mid(path: Path, bpm: float):
    path.parent.mkdir(parents=True, exist_ok=True)
    ev = []
    for b in range(8):
        ev += [(b, "on", 57 + (b % 3) * 3, 0.8), (b + 0.9, "off", 57 + (b % 3) * 3, 0)]
    smf.write(path, bpm, [("chords", 1, ev)])


def make_pack(root: Path) -> Path:
    p = root / "Night Bundle"
    write_wav(p / "Loops" / "Chords" / "NB Chord Loop Am 90bpm.wav", 4 * 60 / 90 * 2, 220, 90)   # two bars
    write_wav(p / "Loops" / "Bass" / "NB_Bass_120_F#min_02.wav", 2.0, 92.5, 120)
    write_mid(p / "MIDI" / "NB Chord Loop Am 90bpm.mid", 90)
    write_wav(p / "One Shots" / "Keys" / "NB Keys OneShot C3.wav", 1.0, 130.81)
    write_wav(p / "Textures" / "NB Rain Room.wav", 3.0, 300)
    starter = p / "Song Starters" / "Low Tide 100bpm Em"
    write_wav(starter / "Pad.wav", 4 * 60 / 100 * 2, 164.8, 100)
    write_wav(starter / "Bass.wav", 4 * 60 / 100 * 2, 82.4, 100)
    write_mid(starter / "Lead.mid", 100)
    (p / "Presets").mkdir()
    (p / "Presets" / "NB Lush Pad.SerumPreset").write_bytes(b"not ours to read")
    (p / "readme.txt").write_text("hello")
    return p


class Names(unittest.TestCase):
    def test_what_names_say(self):
        self.assertEqual((parse_key("Chord Loop Am 90bpm"), parse_bpm("Chord Loop Am 90bpm")), ("Am", 90.0))
        self.assertEqual((parse_key("BASS_120_F#min_02"), parse_bpm("BASS_120_F#min_02", loose=True)), ("F#m", 120.0))
        self.assertEqual(parse_key("Bbminor 128 BPM"), "A#m")
        self.assertEqual(parse_key("Ebmaj7 pad"), "D#")
        self.assertEqual(parse_key("Chords C 85"), "C")
        self.assertEqual(parse_key("DB Bass Loop Am 90bpm"), "Am")                  # a label's "DB" isn't D flat
        self.assertEqual(parse_key("Db pad"), "C#")
        for words in ("Dark Bass", "a quiet night", "Keys OneShot C3", "Brass Ensemble"):
            self.assertIsNone(parse_key(words), words)
        self.assertIsNone(parse_bpm("Pad 300Hz sweep", loose=True))
        self.assertTrue(key_fits("Am", "C") and key_fits("C", "Am") and key_fits("Am", "Am"))
        self.assertFalse(key_fits("F#m", "C"))
        self.assertTrue(key_fits(None, "C"))

    def test_a_pack_read(self):
        with tempfile.TemporaryDirectory() as d:
            pack = Pack.scan(make_pack(Path(d)))
            by = {it.name: it for it in pack.items if it.kind != "midi"}
            chord = by["NB Chord Loop Am 90bpm"]
            self.assertEqual((chord.kind, chord.role, chord.key, chord.bpm), ("loop", "chord", "Am", 90.0))
            self.assertEqual(chord.midi.suffix, ".mid")                               # paired
            bass = by["NB_Bass_120_F#min_02"]
            self.assertEqual((bass.kind, bass.role, bass.key, bass.bpm), ("loop", "bass", "F#m", 120.0))
            self.assertEqual((by["NB Keys OneShot C3"].kind, by["NB Keys OneShot C3"].role), ("oneshot", "keys"))
            self.assertEqual(by["NB Rain Room"].kind, "texture")
            self.assertEqual(by["NB Lush Pad"].kind, "preset")
            self.assertNotIn("readme", by)
            self.assertEqual(sorted(pack.starters), ["Low Tide 100bpm Em"])
            parts = pack.starters["Low Tide 100bpm Em"]
            self.assertEqual({p.kind for p in parts}, {"starter", "midi"})
            self.assertTrue(all(p.bpm == 100.0 for p in parts if p.kind == "starter"))
            self.assertEqual(by["Pad"].key, "Em")
            self.assertEqual([it.name for it in pack.query(kind="loop", fits="C")], ["NB Chord Loop Am 90bpm"])
            self.assertEqual(pack.query(text="rain")[0].name, "NB Rain Room")


class Using(PrismoCase):
    def setUp(self):
        super().setUp()
        self.music = Music(self.app)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pack = Pack.scan(make_pack(Path(self.tmp.name)))
        self.by = {it.name: it for it in self.pack.items if it.kind != "midi"}

    def test_a_loop_on_its_grid_at_the_songs_tempo(self):
        self.music.set_bpm(120.0)
        made = use_loop(self.music, self.by["NB Chord Loop Am 90bpm"])
        self.assertEqual(self.music.sequencer.transport.bpm, 120.0)          # the song's tempo stays
        track = made[0]
        self.assertEqual(track.length, 32)                                    # two bars of the loop's sixteenths
        self.assertEqual(self.audio.params[f"{track.slot}.mode"].value, 1)    # sliced onto pads
        self.assertEqual(len(made), 2)                                        # and its MIDI, on a synth
        midi_track = made[1]
        self.assertEqual(self.audio.engine.slot(midi_track.slot).module.id, "prism")
        self.assertGreater(sum(1 for s in midi_track.steps if s.on), 4)

    def test_oneshot_texture_midi(self):
        slot = use_oneshot(self.audio, self.by["NB Keys OneShot C3"])
        self.assertEqual(self.audio.params[f"{slot}.root"].value, 48)          # C3 from its name
        self.assertEqual(self.audio.params[f"{slot}.mode"].value, 0)
        dr = self.prismo.drone.play(self.by["NB Rain Room"].path, which=2)
        self.assertEqual(self.audio.params[f"{dr}.s2_type"].value, 8)        # SAMPLE 2
        self.assertIn(f"{dr}:2", self.prismo.drone.samples)
        tracks = use_midi(self.music, self.by["NB Chord Loop Am 90bpm"].midi)
        self.assertTrue(tracks)

    def test_a_song_starter_and_the_songs_key(self):
        made = use_starter(self.music, self.pack.starters["Low Tide 100bpm Em"])
        self.assertEqual(self.music.sequencer.transport.bpm, 100.0)
        self.assertEqual(len(made), 3)                                        # two stems sliced, the lead's MIDI
        said = set_song_from(self.music, self.by["NB Chord Loop Am 90bpm"])
        self.assertEqual(said, "90 BPM, Am")
        tr = self.music.sequencer.transposer
        self.assertEqual((tr.key, tr.scale), (9, "MINOR"))

    def test_opened_from_the_menu(self):
        import shutil
        shutil.copytree(self.pack.root, self.app.app_dir / "packs" / "Night Bundle")
        self.app.open_menu()
        self.draw()
        self.pick("Open a pack...")
        self.pick("Night Bundle")
        self.assertTrue(any("Night Bundle: 9 of 9" in t for t in texts(self.app.top.root)))

    def test_a_damaged_file_says_so(self):
        for p in self.pack.root.rglob("*.wav"):
            p.write_bytes(b"not a sound")
        self.app.push(PackBrowser(self.pack.root))
        self.draw()
        self.press("R1", "A")
        self.assertIn("Cannot play", self.app._toast[0])
        self.press("X")
        self.press("A")                                                      # "Onto a new track"
        self.assertIn("Cannot use", self.app._toast[0])

    def test_the_browser(self):
        self.app.push(PackBrowser(self.pack.root))
        self.draw()
        self.assertTrue(any("Night Bundle: 9 of 9" in t for t in texts(self.app.top.root)))
        self.press("R1")                                                     # LOOPS
        shown = " ".join(texts(self.app.top.root))
        self.assertIn("NB Chord Loop Am 90bpm", shown)
        self.assertNotIn("NB Rain Room", shown)
        self.press("A")                                                      # hear it at the song's tempo
        self.assertIn("_preview", {s.key for s in self.audio.engine.slots})
        self.assertEqual(self.audio.params["_preview.play"].value, 1)
        self.press("A")                                                      # and stop it
        self.press("Y")                                                      # fits the song's key (C)
        shown = " ".join(texts(self.app.top.root))
        self.assertNotIn("F#m", shown)
        self.press("X")                                                      # use it
        self.assertIn("Onto a new track", " ".join(texts(self.app.top.root)))
        self.press("B")
        self.press("R1", "R1", "R1", "R1")                                   # STARTERS
        self.assertIn("Low Tide 100bpm Em", " ".join(texts(self.app.top.root)))
        self.press("B")
        self.assertIsNone(self.app.top)                                      # B again: out of the browser


if __name__ == "__main__":
    unittest.main()
