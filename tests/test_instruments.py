"""Instruments other programs made (host/instruments.py) and Akai MPC plugins (host/mpc.py): a SoundFont,
an .sfz and MPC programs written here from what their formats say, played and measured; damaged ones
refused; and a plugin written here too, tried, played, and kept out when it crashes.
python3 -m unittest discover -s tests -v
"""
import ctypes
import json
import math
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pocketry.audio.host import mpc  # noqa: E402
from pocketry.audio.host.native import Engine  # noqa: E402
from pocketry.prismo import instruments  # noqa: E402
from pocketry.prismo.recorded import load_layers, load_zones  # noqa: E402

SR = 44100


def sine(hz, seconds=.5, loud=.5):
    return array("h", (int(32767 * loud * math.sin(2 * math.pi * hz * i / SR)) for i in range(int(SR * seconds))))


def wav(path, hz, seconds=.5, loud=.5, unity=None, loop=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes(sine(hz, seconds, loud).tobytes())
    if unity is not None:
        b = bytearray(path.read_bytes())
        chunk = struct.pack("<9I", 0, 0, 0, unity, 0, 0, 0, 1 if loop else 0, 0) + (struct.pack("<6I", 0, 0, loop[0], loop[1], 0, 0) if loop else b"")
        b += b"smpl" + struct.pack("<I", len(chunk)) + chunk
        b[4:8] = struct.pack("<I", len(b) - 8)
        path.write_bytes(b)


def font(path):
    """Two presets: 0:0 "Two halves" (200 Hz at C3 below C4, 400 Hz at C5 above, looped, a soft layer) and 128:0 "Kit"."""
    sounds = [("low", sine(200), 48), ("high", sine(400), 72), ("left", sine(300, loud=.4), 60), ("right", sine(300, loud=.2), 60)]
    smpl, shdr, at = b"", b"", 0
    for i, (n, a, root) in enumerate(sounds):
        kind, link = (4, 3) if n == "left" else (2, 2) if n == "right" else (1, 0)
        shdr += struct.pack("<20s5IBbHH", n.encode(), at, at + len(a), at + 441, at + 441 * 40, SR, root, 0, link, kind)
        smpl += a.tobytes() + bytes(92)
        at += len(a) + 46
    shdr += struct.pack("<20s5IBbHH", b"EOS", 0, 0, 0, 0, 0, 0, 0, 0, 0)
    keys = lambda lo, hi: (43, lo | hi << 8)          # noqa: E731
    izones = [[(38, -1200)], [keys(0, 59), (54, 1), (53, 0)], [keys(60, 127), (52, 50), (54, 1), (53, 1)],       # a global one first
              [keys(38, 38), (17, -500), (53, 2)], [keys(38, 38), (17, 500), (53, 3)], [keys(36, 36), (53, 0)]]
    igen, ibag = [], []
    for z in izones:
        ibag.append(len(igen))
        igen += z
    ibag.append(len(igen))
    pgen, pbag = [(41, 0), (41, 1)], [0, 1, 2]
    parts = {b"phdr": b"".join(struct.pack("<20sHHHIII", n, p, b, bag, 0, 0, 0) for n, p, b, bag in ((b"Two halves", 0, 0, 0), (b"Kit", 0, 128, 1), (b"EOP", 0, 0, 2))),
             b"pbag": b"".join(struct.pack("<HH", x, 0) for x in pbag), b"pmod": bytes(10),
             b"pgen": b"".join(struct.pack("<Hh", w, struct.unpack("<h", struct.pack("<H", v & 0xffff))[0]) for w, v in pgen + [(0, 0)]),
             b"inst": struct.pack("<20sH", b"halves", 0) + struct.pack("<20sH", b"kit", 3) + struct.pack("<20sH", b"EOI", 6),
             b"ibag": b"".join(struct.pack("<HH", x, 0) for x in ibag), b"imod": bytes(10),
             b"igen": b"".join(struct.pack("<Hh", w, struct.unpack("<h", struct.pack("<H", v & 0xffff))[0]) for w, v in igen + [(0, 0)]), b"shdr": shdr}
    chunk = lambda n, d: n + struct.pack("<I", len(d)) + d + bytes(len(d) & 1)          # noqa: E731
    lists = [b"LIST" + struct.pack("<I", len(x)) + x for x in (b"INFO" + chunk(b"ifil", struct.pack("<HH", 2, 1)), b"sdta" + chunk(b"smpl", smpl),
                                                              b"pdta" + b"".join(chunk(k, v) for k, v in parts.items()))]
    body = b"sfbk" + b"".join(lists)
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def program(kind, instruments_, extra=""):
    layers = lambda ls: "".join("<Layer number=\"%d\">%s</Layer>" % (i + 1, "".join(f"<{k}>{v}</{k}>" for k, v in x.items())) for i, x in enumerate(ls))          # noqa: E731
    ins = "".join("<Instrument number=\"%d\">%s<Layers>%s</Layers></Instrument>" % (i + 1, "".join(f"<{k}>{v}</{k}>" for k, v in head.items()), layers(ls))
                  for i, (head, ls) in enumerate(instruments_))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<MPCVObject><Version/><Program type="{kind}"><ProgramName>x</ProgramName>{extra}<Instruments>{ins}</Instruments></Program></MPCVObject>'


class Files(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.e = Engine(48000, 512)
        self.addCleanup(self.e.close)
        self.e.load_plugin("pk_sampled")
        self.e.load_plugin("pk_kit")
        self.s, self.k = self.e.add("sampled", "s"), self.e.add("kit", "k")

    def play(self, note, vel=.9, slot=None, blocks=24, skip=2000):
        """(Hz, loudest left, loudest right)"""
        self.e.reset()
        self.e.note_on(note, vel, slot=(slot or self.s).index)
        buf, left, right = (ctypes.c_float * 1024)(), [], []
        for _ in range(blocks):
            self.e.render_f32(buf, 512)
            left += buf[0::2]
            right += buf[1::2]
        x = left[skip:] if max(map(abs, left[skip:])) > 1e-4 else right[skip:]
        ups = [i + a / (a - b) for i, (a, b) in enumerate(zip(x, x[1:])) if a < 0 <= b]
        return (len(ups) - 1) * 48000 / (ups[-1] - ups[0]) if len(ups) > 2 else 0, max(map(abs, left)), max(map(abs, right))

    def test_a_soundfont(self):
        f = self.dir / "t.sf2"
        font(f)
        self.assertEqual([(c.id, c.name, c.drums) for c in instruments.contents(f)], [("0:0", "Two halves", False), ("128:0", "Kit", True)])
        got = instruments.read(f, "0:0")
        load_zones(self.e, "s", got.zones)
        self.assertAlmostEqual(self.play(48)[0], 200, delta=.5)
        self.assertAlmostEqual(self.play(36)[0], 100, delta=.5)
        self.assertAlmostEqual(self.play(72)[0], 400 * 2 ** (50 / 1200), delta=1)          # tuned up half a semitone
        self.assertGreater(self.play(48, blocks=150, skip=60000)[1], .1)                    # looped: still there past its end
        self.assertAlmostEqual(got.values["amp_release"], .3, delta=.02)                    # half a second to -100 dB
        self.assertEqual(instruments.settings(f, "0:0"), got.values)

    def test_a_soundfonts_drums(self):
        f = self.dir / "t.sf2"
        font(f)
        pads = instruments.read_pads(f, "128:0")
        self.assertEqual(sorted({p[0] for p in pads}), [0, 2])                              # the kick and the snare
        snare = next(p[1] for p in pads if p[0] == 2)
        self.assertEqual(snare.channels, 2)                                                 # its left and right together
        load_layers(self.e, "k", pads)
        _hz, left, right = self.play(38, slot=self.k)
        self.assertAlmostEqual(left / right, 2, delta=.2)

    def test_damaged_files_are_refused(self):
        f = self.dir / "t.sf2"
        font(f)
        whole = f.read_bytes()
        for cut in (0, 11, 40, 3000, len(whole) - 300):
            f.write_bytes(whole[:cut])
            with self.assertRaises(ValueError):
                instruments.contents(f)
                instruments.read(f, "0:0")
        for seed in range(200):                                  # nonsense in its tables: refused or played, never worse
            b = bytearray(whole)
            for k in range(6):
                b[len(b) - 1 - (seed * 7919 + k * 104729) % 1100] = (seed * 31 + k * 97) % 256
            f.write_bytes(b)
            try:
                for c in instruments.contents(f):
                    load_zones(self.e, "s", instruments.read(f, c.id).zones)
                    self.play(60, blocks=2, skip=0)
            except (ValueError, OSError, RuntimeError):
                pass
        for name, text in (("a.xpm", "<nope"), ("b.xpm", "<Program type=\"Plugin\"/>"), ("c.sfz", "<region> sample=gone.wav")):
            (self.dir / name).write_text(text)
            with self.assertRaises(ValueError):
                instruments.read(self.dir / name)

    def test_an_sfz(self):
        wav(self.dir / "Samples" / "Low C3.wav", 200)
        wav(self.dir / "Samples" / "hi.wav", 400, unity=72, loop=(441, 441 * 20 - 1))
        wav(self.dir / "Samples" / "soft.wav", 1000)
        (self.dir / "more.txt").write_text("<region> sample=$WHICH.wav pitch_keycenter=sample lokey=60 hikey=127 lovel=64\n")
        (self.dir / "t.sfz").write_text("""// a comment
<control> default_path=samples\\..\\samples\\
#define $WHICH HI
<global> ampeg_release=0.7 ampeg_attack=.01
<group> /* and another */ lokey=0 hikey=b3
<region> sample=Low C3.wav pitch_keycenter=c3 tune=100
<group>
#include "more.txt"
<region> sample=soft.wav key=60 lokey=60 hikey=127 hivel=63
<region> sample=soft.wav trigger=release
<region> sample=*sine key=20
""")
        got = instruments.read(self.dir / "t.sfz")
        self.assertEqual([z.waits for z in got.zones], [False, False, False, True])          # the last's for a key coming up
        self.assertAlmostEqual(got.values["amp_release"], .7, delta=1e-4)
        needs = instruments.files_of(self.dir / "t.sfz")                                    # (HI.wav is hi.wav on a Mac's disk)
        self.assertEqual([f.name.lower() for f in needs], ["t.sfz", "more.txt", "low c3.wav", "hi.wav", "soft.wav"])
        self.assertTrue(all(f.is_file() and ".." not in f.parts for f in needs))
        load_zones(self.e, "s", got.zones)
        self.assertAlmostEqual(self.play(48)[0], 200 * 2 ** (1 / 12), delta=1)
        self.assertAlmostEqual(self.play(72)[0], 400, delta=1)
        self.assertGreater(self.play(72, blocks=150, skip=60000)[1], .1)                    # the loop's the recording's own
        self.assertAlmostEqual(self.play(60, .2)[0], 1000, delta=3)

    def test_what_moves_in_an_sfz(self):
        wav(self.dir / "a.wav", 400, seconds=2)
        (self.dir / "t.sfz").write_text("<region> sample=a.wav lfo01_freq=5 lfo01_pitch_oncc1=100 volume_oncc20=-20 amplitude_oncc11=100\n"
                                        "<region> sample=a.wav on_locc64=64 on_hicc64=127 volume=-6\n")
        load_zones(self.e, "s", instruments.read(self.dir / "t.sfz").zones)

        def heard(**moved):
            for cc, x in moved.items():
                self.e.control(int(cc[2:]), x, slot=self.s.index)
            self.e.reset()
            self.e.note_on(60, 1.0, slot=self.s.index)
            buf, left = (ctypes.c_float * 1024)(), []
            for _ in range(90):
                self.e.render_f32(buf, 512)
                left += buf[0::2]
            left = left[4800:]
            ups = [i + a / (a - b) for i, (a, b) in enumerate(zip(left, left[1:])) if a < 0 <= b]
            hz = [48000 * 8 / (b - a) for a, b in zip(ups, ups[8:])]
            return 1200 * math.log2(max(hz) / min(hz)), max(left)
        still, loud = heard()
        self.assertLess(still, 5)
        self.assertGreater(heard(cc1=1.0)[0], 120)                                           # the wheel's vibrato, a semitone either way
        self.assertAlmostEqual(20 * math.log10(heard(cc1=0.0, cc20=1.0)[1] / loud), -20, delta=1)
        self.assertLess(heard(cc20=0.0)[0], 5)
        self.e.all_notes_off(slot=self.s.index)
        buf = (ctypes.c_float * 1024)()
        for _ in range(20):
            self.e.render_f32(buf, 512)
        self.assertLess(max(buf), 1e-4)
        self.e.control(64, 1.0, slot=self.s.index)                                           # the pedal's own noise
        self.e.render_f32(buf, 512)
        self.e.render_f32(buf, 512)
        self.assertGreater(max(buf), .05)
        load_zones(self.e, "s", instruments.read(self.dir / "t.sfz").zones)                   # another in its place begins afresh
        self.assertAlmostEqual(heard()[1], loud, delta=.01)

    def test_ways_of_playing_an_sfz(self):
        wav(self.dir / "a.wav", 200)
        wav(self.dir / "b.wav", 400)
        (self.dir / "t.sfz").write_text("<global> sw_lokey=24 sw_hikey=25 sw_default=24\n<region> sample=a.wav sw_last=24 sw_label=Bowed\n"
                                        "<region> sample=b.wav sw_last=25 sw_label=Plucked\n")
        self.assertEqual([(c.id, c.name) for c in instruments.contents(self.dir / "t.sfz")], [("24", "t (Bowed)"), ("25", "t (Plucked)")])
        for id_, hz in (("", 200), ("25", 400)):
            load_zones(self.e, "s", instruments.read(self.dir / "t.sfz", id_).zones)
            self.assertAlmostEqual(self.play(60)[0], hz, delta=1)

    def test_an_mpc_keygroup_program(self):
        wav(self.dir / "Bass C2.WAV", 100)
        wav(self.dir / "Top.wav", 400)
        (self.dir / "t.xpm").write_text(program("Keygroup", [
            ({"LowNote": 0, "HighNote": 47, "TuneCoarse": 0}, [{"SampleName": "bass c2", "RootNote": 0, "KeyTrack": "True", "VelStart": 0, "VelEnd": 127, "Volume": 1.0}]),
            ({"LowNote": 48, "HighNote": 127, "TuneCoarse": -12}, [{"SampleName": "Top", "RootNote": 73, "KeyTrack": "True", "VelStart": 0, "VelEnd": 127, "Volume": .5, "Pan": 1.0},
                                                                 {"SampleName": "", "VelStart": 0, "VelEnd": 127}]),
            ({"LowNote": 0, "HighNote": 127}, [{"SampleName": "past the last", "RootNote": 0}])], "<KeygroupNumKeygroups>2</KeygroupNumKeygroups>"))
        self.assertEqual([c.drums for c in instruments.contents(self.dir / "t.xpm")], [False])
        got = instruments.read(self.dir / "t.xpm")
        self.assertEqual((len(got.zones), got.left_out), (2, 0))
        self.assertEqual({f.name for f in instruments.files_of(self.dir / "t.xpm")}, {"t.xpm", "Bass C2.WAV", "Top.wav"})
        load_zones(self.e, "s", got.zones)
        self.assertAlmostEqual(self.play(36)[0], 100, delta=.5)                             # its note's in its name
        hz, left, right = self.play(72)
        self.assertAlmostEqual(hz, 200, delta=1)                                            # stored one over, tuned an octave down
        self.assertLess(left, right * .05)

    def test_an_mpc_drum_program(self):
        for n, hz in (("k", 100), ("s", 300), ("s2", 600), ("a", 900), ("b", 1200)):
            wav(self.dir / f"{n}.wav", hz)
        full = {"RootNote": 0, "VelStart": 0, "VelEnd": 127, "Volume": 1.0}
        (self.dir / "t.xpm").write_text(program("Drum", [
            ({}, [{**full, "SampleName": "k"}]), ({}, [{**full, "SampleName": "s", "VelEnd": 63}, {**full, "SampleName": "s2", "VelStart": 64}]),
            ({"ZonePlay": 0}, [{**full, "SampleName": "a"}, {**full, "SampleName": "b"}]),
            ({"TuneCoarse": 12}, [{**full, "SampleName": "k", "SliceIndex": 129, "SliceStart": 0, "SliceEnd": 4410}])]))
        self.assertTrue(instruments.contents(self.dir / "t.xpm")[0].drums)
        pads = instruments.read_pads(self.dir / "t.xpm")
        load_layers(self.e, "k", pads)
        near = lambda note, hz, vel=.9: self.assertAlmostEqual(self.play(note, vel, self.k, blocks=8, skip=600)[0], hz, delta=hz * .1)          # noqa: E731
        base = self.play(36, .9, self.k, blocks=8, skip=600)[0]          # (the kit tunes its pads: they're compared with each other)
        near(37, base * 6)
        near(37, base * 3, .3)
        near(39, base * 2)
        self.assertEqual(len([p for p in pads if p[0] == 2]), 2)                            # two taking turns
        self.assertEqual(next(p[1].frames for p in pads if p[0] == 3), 4410)

    def test_a_big_one_is_thinned_to_fit(self):
        f = self.dir / "t.sf2"
        font(f)
        got = instruments.read(f, "0:0", room=60_000)
        self.assertTrue(got.zones)
        with self.assertRaises(ValueError):
            instruments.read(f, "0:0", room=1000)


PLUGIN = r'''
#include "%s"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
typedef struct { struct AEffect fx; float p[2], phase, on, hz; } me;
static VstIntPtr talk(struct AEffect *e, VstInt32 op, VstInt32 i, VstIntPtr v, void *ptr, float opt) {
    me *m = (me *)e->object;
    if (op == effClose) free(m);
    else if (op == effGetParamName) strcpy(ptr, i ? "Tone" : "Volume");
    else if (op == effGetParamDisplay) sprintf(ptr, "%%d", (int)(m->p[i] * 100));
    else if (op == effGetParamLabel) strcpy(ptr, "%%");
    else if (op == effGetProgramNameIndexed) return strcpy(ptr, i ? "Quiet" : "Loud"), 1;
    else if (op == effSetProgram) m->p[0] = v ? .1f : .5f;
    else if (op == effProcessEvents) {
        struct VstEvents *x = ptr;
        for (int k = 0; k < x->numEvents; k++) {
            struct VstMidiEvent *n = (struct VstMidiEvent *)x->events[k];
            int s = n->midiData[0] & 0xf0;
            if (s == 0x90) m->on = 1, m->hz = 440 * powf(2, (n->midiData[1] - 69) / 12.f);
            if (s == 0x80) m->on = 0;
        }
    }
    return 0;
}
static void set(struct AEffect *e, VstInt32 i, float x) { ((me *)e->object)->p[i] = x; if (CRASH && x > .9f) *(volatile int *)0 = 1; }
static float get(struct AEffect *e, VstInt32 i) { return ((me *)e->object)->p[i]; }
static void run(struct AEffect *e, float **in, float **out, VstInt32 n) {
    me *m = (me *)e->object;
    for (int i = 0; i < n; i++) {
        float x = SYNTH ? m->on * sinf(6.2831853f * m->phase) : in[0][i];
        m->phase += m->hz / 48000; m->phase -= floorf(m->phase);
        out[0][i] = out[1][i] = x * m->p[0];
    }
}
__attribute__((visibility("default"))) struct AEffect *VSTPluginMain(audioMasterCallback host) {
    me *m = calloc(1, sizeof *m);
    if (host(&m->fx, audioMasterVersion, 0, 0, 0, 0) != 2400) return 0;
    m->fx = (struct AEffect){.magic = kEffectMagic, .dispatcher = talk, .setParameter = set, .getParameter = get, .numPrograms = 2, .numParams = 2,
        .numInputs = SYNTH ? 0 : 2, .numOutputs = 2, .flags = effFlagsCanReplacing | (SYNTH ? effFlagsIsSynth : 0), .object = m, .processReplacing = run};
    m->p[0] = .5f;
    return &m->fx;
}
'''


@unittest.skipUnless(platform.machine() in ("aarch64", "arm64") and sys.platform == "linux" and shutil.which("gcc"), "MPC plugins are ARM64 Linux's")
class Plugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name, uid, synth, crash in (("Tone", "TsTn", 1, 0), ("Half", "TsHf", 0, 0), ("Boom", "TsBm", 1, 1)):
            f = cls.dir / "VST2 Plugins" / f"Test - VST - {name}"
            (f / "VST").mkdir(parents=True)
            (f / "x.c").write_text(PLUGIN % (ROOT / "native" / "third_party" / "mpc_vst2_abi.h"))
            subprocess.run(["gcc", "-shared", "-fPIC", "-O1", f"-DSYNTH={synth}", f"-DCRASH={crash}", "-o", f / "VST" / "x.so", f / "x.c", "-lm"], check=True, capture_output=True)
            (f / "plugin.json").write_text(json.dumps({"name": name, "manufacturer": "Test", "uid": uid, "kind": "instrument" if synth else "effect", "file64": "VST/x.so"}))
        old = cls.dir / "VST2 Plugins" / "Test - VST - Old"
        old.mkdir()
        (old / "plugin.json").write_text(json.dumps({"name": "Old", "uid": "TsOl", "file32": "VST/x.so"}))
        cls.cache = cls.dir / "cache" / "akai.json"
        cls.found = mpc.scan([cls.dir / "VST2 Plugins"], cls.cache)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_what_is_found(self):
        self.assertEqual({p.name: bool(p.wrong) for p in self.found.values()}, {"Tone": False, "Half": False, "Boom": True, "Old": True})
        t = self.found["TsTn"]
        self.assertEqual([c["name"] for c in t.controls], ["Volume", "Tone"])
        self.assertEqual([p["name"] for p in t.programs], ["Loud", "Quiet"])
        self.assertEqual(t.says(0, .5), "50 %")
        self.assertEqual((t.effect, self.found["TsHf"].effect), (False, True))
        self.assertIn("crashed", self.found["TsBm"].wrong)
        self.assertIn("32-bit", self.found["TsOl"].wrong)

    def test_known_ones_are_not_tried_again(self):
        was = mpc._try
        mpc._try = lambda *a: self.fail("tried again")
        try:
            self.assertEqual(len(mpc.scan([self.dir / "VST2 Plugins"], self.cache)), 4)
        finally:
            mpc._try = was

    def test_played(self):
        e = Engine(48000, 512)
        self.addCleanup(e.close)
        e.load_plugin("pk_mpc")
        s, x = e.add("mpc", "m"), e.add("mpcfx", "x")
        buf = (ctypes.c_float * 1024)()

        def top():
            for _ in range(4):
                e.render_f32(buf, 512)
            return max(buf)
        e.note_on(69, .9, slot=s.index)
        self.assertEqual(top(), 0)                                   # nothing's there yet
        mpc.give(e, "m", self.found["TsTn"], 0)
        self.assertEqual(top(), 0)
        e.note_on(69, .9, slot=s.index)
        self.assertAlmostEqual(top(), .5, delta=.01)
        e.set_param(s.index, 0, .25 * mpc.FULL)
        self.assertAlmostEqual(top(), .25, delta=.01)
        mpc.give(e, "x", self.found["TsHf"])
        self.assertAlmostEqual(top(), .125, delta=.01)               # and an effect after it
        mpc.give(e, "m", self.found["TsTn"], 1)
        e.note_on(69, .9, slot=s.index)
        self.assertAlmostEqual(top(), .125, delta=.01)               # another program, but the control's where it was put
        e.note_off(69, slot=s.index)
        self.assertEqual(top(), 0)
        mpc.give(e, "x", None)
        mpc.give(e, "m", None)
        self.assertEqual(top(), 0)
        self.assertRaises(ValueError, mpc.give, e, "m", self.found["TsOl"])


if __name__ == "__main__":
    unittest.main()
