"""tools/serum_convert.py: Serum 2 presets read and turned into Prism ones.

No real preset is shipped here: the tests write their own, with a small
CBOR writer below, so they show the format as much as test the reader."""
import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import serum_convert as sc  # noqa: E402

try:
    import zstandard
except ImportError:  # pragma: no cover
    zstandard = None


def cbor(x) -> bytes:
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for ai, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | ai]) + n.to_bytes(size, "big")
        raise ValueError(n)
    if x is True or x is False:
        return bytes([0xF5 if x else 0xF4])
    if x is None:
        return b"\xf6"
    if isinstance(x, int):
        return head(0, x) if x >= 0 else head(1, -1 - x)
    if isinstance(x, float):
        return b"\xfb" + struct.pack(">d", x)
    if isinstance(x, str):
        b = x.encode()
        return head(3, len(b)) + b
    if isinstance(x, bytes):
        return head(2, len(x)) + x
    if isinstance(x, list):
        return head(4, len(x)) + b"".join(cbor(v) for v in x)
    if isinstance(x, dict):
        return head(5, len(x)) + b"".join(cbor(k) + cbor(v) for k, v in x.items())
    raise TypeError(type(x))


def write_preset(path: Path, doc: dict) -> None:
    meta = json.dumps({"fileType": "SerumPreset", "presetName": doc["presetName"], "product": "Serum2"}).encode()
    body = cbor(doc)
    z = zstandard.ZstdCompressor().compress(body)
    path.write_bytes(b"XferJson\0" + struct.pack("<Q", len(meta)) + meta + struct.pack("<II", len(body), 2) + z)


def two_frames():
    n = 2048
    sine = [math.sin(2 * math.pi * i / n) for i in range(n)]
    saw = [2 * i / n - 1 for i in range(n)]
    return sine + saw


def preset_doc(**over):
    d = {
        "presetName": "pad_test_one", "presetAuthor": "Someone",
        "Oscillator0": {"plainParams": {"kParamUnison": 12.0, "kParamDetune": 0.2, "kParamVolume": 0.0},
                        "WTOsc0": {"plainParams": {"kParamTablePos": 128.0, "kParamWarp": 0.3, "kParamWarpMenu": "kFM_OSC"},
                                   "relativePathToWT": "User/Mine.wav", "embeddedWTData": two_frames()}},
        "Oscillator1": {"plainParams": {"kParamEnable": 1.0, "kParamVolume": 0.4, "kParamOctave": -1.0},
                        "WTOsc1": {"plainParams": "default", "relativePathToWT": "Analog/SawRounded.wav"}},
        "Oscillator2": {"plainParams": {"kParamEnable": 1.0, "kParamType": "kOsc_Sample", "kParamVolume": 0.5}},
        "Oscillator3": {"plainParams": "default"},
        "Oscillator4": {"plainParams": {"kParamEnable": 1.0, "kParamVolume": 0.3, "kParamOctave": -2.0}},
        "Env0": {"plainParams": {"kParamAttack": 0.5, "kParamDecay": 2.0, "kParamSustain": 0.8, "kParamRelease": 3.0}},
        "Env1": {"plainParams": {"kParamDecay": 0.2, "kParamSustain": 0.0}},
        "VoiceFilter0": {"plainParams": {"kParamEnable": 1.0, "kParamFreq": 0.5, "kParamKeyTrack": 1.0, "kParamType": "MgL24"}},
        "VoiceFilter1": {"plainParams": {"kParamEnable": 1.0, "kParamType": "Allpasses"}},
        "LFO0": {"plainParams": {"kParamRate": 0.5, "kParamBeatSync": 0.0, "kParamMode": "Free"}, "curveDisplayName": "Sine"},
        "Macro0": {"name": "OPEN UP", "plainParams": "default"},
        "ModSlot0": {"source": [16, 0], "destModuleTypeString": "Oscillator", "destModuleID": 0,
                     "destModuleParamName": "kParamVolume", "plainParams": {"kParamAmount": 70.0}},
        "ModSlot1": {"source": [17, 0], "destModuleTypeString": "VoiceFilter", "destModuleID": 0,
                     "destModuleParamName": "kParamFreq", "plainParams": {"kParamAmount": 20.0}},
        "ModSlot2": {"source": [6, 0], "destModuleTypeString": "WTOsc", "destModuleID": 0,
                     "destModuleParamName": "kParamTablePos", "plainParams": {"kParamAmount": -50.0}},
        "ModSlot3": {"source": [25, 0], "destModuleTypeString": "VoiceFilter", "destModuleID": 0,
                     "destModuleParamName": "kParamFreq", "plainParams": {"kParamAmount": 40.0}},
        "ModSlot4": {"source": [6, 25], "destModuleTypeString": "Oscillator", "destModuleID": 1,
                     "destModuleParamName": "kParamFine", "plainParams": {"kParamAmount": 100.0}},
        "ModSlot5": {"source": [2, 0], "destModuleTypeString": "FXReverb", "destModuleID": 1,
                     "destModuleParamName": "kParamWet", "plainParams": {"kParamAmount": 30.0}},
        "ModSlot6": {"plainParams": "default"},
        "Global0": {"plainParams": {"kParamMonoToggle": 1.0, "kParamPortamentoTime": 0.1}},
        "FXRack0": {"FX": [{"FXReverb": {"plainParams": {"kParamWet": 30.0}}, "type": 6},
                           {"FXDelay": {"plainParams": {"kParamWet": 20.0}}, "type": 4}]},
    }
    d.update(over)
    return d


class Cbor(unittest.TestCase):
    def test_what_serum_writes_reads_back(self):
        doc = {"a": [1, -5, 1.5, "x", True, None, {"n": 300}], "b": 70000, "c": b"\x01\x02"}
        self.assertEqual(sc._cbor(cbor(doc)), doc)

    def test_short_floats_and_indefinite_lengths(self):
        half = b"\xf9\x3c\x00"                      # 1.0 as a half float
        single = b"\xfa" + struct.pack(">f", 0.25)
        self.assertEqual(sc._cbor(b"\x83" + half + single + b"\x01"), [1.0, 0.25, 1])
        self.assertEqual(sc._cbor(b"\x9f\x01\x02\xff"), [1, 2])                         # [_ 1, 2]
        self.assertEqual(sc._cbor(b"\xbf\x61k\x01\xff"), {"k": 1})                       # {_ "k": 1}
        self.assertEqual(sc._cbor(b"\xc1\x1a\x00\x00\x00\x05"), 5)                        # a tag, read through


class Pieces(unittest.TestCase):
    def test_cutoff_runs_8_hz_to_22k_log(self):
        self.assertAlmostEqual(sc.cutoff_hz(0.5), math.sqrt(8 * 22000), delta=1)
        self.assertEqual(sc.cutoff_hz(1.0), 20000.0)
        self.assertEqual(sc.cutoff_hz(0.0), 20.0)

    def test_filter_families(self):
        self.assertEqual(sc.filter_type("L12"), (1, True))
        self.assertEqual(sc.filter_type("MgL24")[0], 2)
        self.assertEqual(sc.filter_type("H24")[0], 4)
        self.assertEqual(sc.filter_type("LadderAcid")[0], 2)
        self.assertEqual(sc.filter_type("Allpasses")[0], 0)    # an effect: off
        self.assertEqual(sc.filter_type("Reverb1")[0], 0)

    def test_stand_ins_follow_the_name(self):
        saw = sc.stand_in("Analog/SawRounded.wav")
        self.assertEqual(len(saw), 2048)
        self.assertGreater(saw[10], saw[2000])                  # a falling ramp after the jump
        self.assertEqual(len(sc.stand_in("Basic Shapes.wav")) % 2048, 0)
        self.assertGreater(len(sc.stand_in("Basic Shapes.wav")), 2048)


@unittest.skipIf(zstandard is None, "needs zstandard")
class Converting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.defaults = sc.prism_defaults()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.src = self.dir / "pad_test_one.SerumPreset"
        write_preset(self.src, preset_doc())

    def tearDown(self):
        self.tmp.cleanup()

    def convert(self, doc=None):
        return sc.Convert(doc or sc.read(self.src), sc.Tables(), self.defaults)

    def test_reads_the_header_and_the_state(self):
        doc = sc.read(self.src)
        self.assertEqual(doc["presetName"], "pad_test_one")
        self.assertEqual(doc["product"], "Serum2")
        self.assertEqual(len(doc["Oscillator0"]["WTOsc0"]["embeddedWTData"]), 4096)
        bad = self.dir / "x.SerumPreset"
        bad.write_bytes(b"nope")
        with self.assertRaises(sc.NotSerum):
            sc.read(bad)

    def test_oscillators_sub_and_what_is_left_out(self):
        c = self.convert()
        v = c.values
        self.assertEqual(c.name, "pad test one")
        self.assertEqual(c.where, {0: "a", 1: "b"})                 # the sample osc isn't a table
        self.assertEqual(v["a_level"], 0.0)                         # velocity raises it, below
        self.assertEqual(v["a_unison"], 7)
        self.assertAlmostEqual(v["a_detune"], 20.0)
        self.assertAlmostEqual(v["a_position"], 0.5)
        self.assertEqual(v["a_warp"], 0.0)                          # FM warp: no such thing here
        self.assertEqual((v["b_level"], v["b_octave"]), (0.4, -1))
        self.assertEqual(v["sub_level"], 0.3)
        self.assertEqual(v["sub_octave"], 0)                        # two below A
        self.assertEqual(v["noise_level"], 0.0)
        text = " | ".join(c.notes)
        for bit in ("osc C is a sample oscillator", "12 unison voices made 7", "warp FM_OSC",
                    "filter 2 (Allpasses) left out", "effects left out: reverb, delay", "route to effects"):
            self.assertIn(bit, text)

    def test_envelopes_voice_and_filter(self):
        v = self.convert().values
        self.assertEqual((v["env_attack"], v["env_decay"], v["env_sustain"], v["env_release"]),
                         (500.0, 2000.0, 0.8, 3000.0))
        self.assertEqual(v["play_mode"], 1.0)
        self.assertAlmostEqual(v["glide"], 100.0)
        self.assertEqual((v["f1_type"], v["f2_type"]), (2.0, 0.0))
        self.assertEqual(v["f1_key"], 1.0)
        # 0.5 is ~420 Hz over MIDI 0; tracked from middle C that's five octaves up,
        # and the NOTE route's share at note 60 is folded in too
        base = sc.cutoff_hz(0.5) * 32
        part = 0.2 * sc.CUT_MOD * 60 / 127
        self.assertAlmostEqual(v["f1_cutoff"], min(20000, base * 1000 ** part), delta=1)

    def test_routes(self):
        c = self.convert()
        v = c.values
        routes = [(sc.P_SOURCES[int(v[f"mod{k}_source"])], sc.P_DESTS[int(v[f"mod{k}_dest"])], v[f"mod{k}_amount"])
                  for k in range(1, 17) if v[f"mod{k}_source"]]
        self.assertIn(("VELOCITY", "A LEVEL", 0.7), routes)
        self.assertIn(("KEY", "F1 CUTOFF", round(0.2 * sc.CUT_MOD * 60 / 127, 4)), routes)
        self.assertIn(("LFO 1", "A POSITION", -0.5), routes)
        self.assertIn(("MACRO 1", "F1 CUTOFF", round(0.4 * sc.CUT_MOD, 4)), routes)
        self.assertEqual(len(routes), 4)          # the macro-scaled one is at 0, the reverb one has no home
        self.assertEqual(c.macro_names[0], "OPEN UP")
        self.assertEqual((v["lfo1_rate"], v["lfo1_mode"], v["lfo1_shape"]), (0.5, 0.0, 0.0))

    def test_all_the_way_to_files_and_back_into_prism(self):
        out = self.dir / "out"
        done = sc.convert_all([self.src], out, defaults=self.defaults, log=lambda *_: None)
        (name, jp, notes), = done
        doc = json.loads(jp.read_text())
        self.assertEqual(doc["module"], "prism")
        self.assertEqual(set(doc["values"]), set(self.defaults))   # every control, so it loads clean
        self.assertEqual(doc["wavetables"], {"a": "tables/pad test one A Mine.wav",
                                             "b": "tables/SawRounded (stand-in).wav"})
        self.assertIn("table 'SawRounded' not found: a stand-in drawn from its name", notes)
        from pocketry.audio.host import wavetables as wt
        from pocketry.audio.host.samples import load_sample
        a = out / doc["wavetables"]["a"]
        self.assertEqual(wt.frame_length(a), 2048)
        self.assertEqual(len(load_sample(a).data), 4096)
        loud = sc.loudness(doc["values"], {w: out / p for w, p in doc["wavetables"].items()})
        self.assertAlmostEqual(loud, sc.LOUDNESS, delta=sc.LOUDNESS * 0.15)   # evened out by LEVEL

    def test_a_table_another_preset_embeds_is_used(self):
        other = preset_doc(presetName="key_two")
        other["Oscillator0"]["WTOsc0"]["relativePathToWT"] = "Analog/SawRounded.wav"
        write_preset(self.dir / "key_two.SerumPreset", other)
        out = self.dir / "out"
        sc.convert_all([self.src, self.dir / "key_two.SerumPreset"], out, defaults=self.defaults,
                       log=lambda *_: None, balance=False)
        doc = json.loads((out / "pad test one.json").read_text())
        self.assertEqual(doc["wavetables"]["b"], "tables/SawRounded.wav")

    def test_your_tables_folder_is_searched(self):
        tables = self.dir / "Tables" / "Analog"
        tables.mkdir(parents=True)
        sc.write_table(tables / "SawRounded.wav", sc.stand_in("saw"), 2048)
        found = sc.Tables([self.dir / "Tables"]).get({"relativePathToWT": "/Analog/SawRounded.wav"})
        self.assertEqual(found[2], "tables")
        found = sc.Tables([self.dir / "Tables"]).get({"relativePathToWT": "Elsewhere/SawRounded.wav"})
        self.assertEqual(found[2], "tables")                   # by name when the path differs


if __name__ == "__main__":
    unittest.main()
