"""Project bundles: a project and the files it names (inside the app or
anywhere) in one zip, each file once, paths rewritten; unpacked into a new
folder in another app, the paths made its own, the project saved and
loaded; a second import beside the first; nothing outside files/ written; a
zip that is not a bundle refused. Core only, then with a real sample.
python3 -m unittest discover -s tests -v
"""
import json
import os
import struct
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from pocketry.core.app import App  # noqa: E402


def tone(path, n=4800):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<h", (i * 37) % 2000 - 1000) for i in range(n)))
    return path


class Core(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.outside = root / "elsewhere"
        self.outside.mkdir()
        self.a = App("A", root / "a", reopen_last=False)
        self.b = App("B", root / "b", reopen_last=False)
        self.got = {}
        for app, name in ((self.a, "a"), (self.b, "b")):
            app.project_part("things", lambda app=app: app.things,
                             lambda d, name=name: self.got.__setitem__(name, d))

    def test_a_name_cant_lead_out_of_the_folders(self):
        z = self.outside / "x.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("project.json", json.dumps({"format": 1, "name": "../../../up/there", "things": 1}))
            f.writestr("files/a.txt", "hello")
        target = self.b.import_bundle(z)
        self.assertEqual(target.parent, self.b.projects_dir)
        self.assertFalse((self.b.user_dir.parent / "up").exists() or (self.b.user_dir.parent.parent / "up").exists())

    def test_a_damaged_zip_is_a_value_error(self):
        z = self.outside / "x.zip"
        z.write_bytes(b"PK nothing like a zip")
        with self.assertRaises(ValueError):
            self.b.import_bundle(z)

    def tearDown(self):
        self.a.close()
        self.b.close()
        self.tmp.cleanup()

    def test_round_trip(self):
        inside = self.a.user_dir / "samples" / "kick.wav"
        inside.parent.mkdir(parents=True, exist_ok=True)
        inside.write_bytes(b"KICK")
        far = self.outside / "kick.wav"                        # same name, other file
        far.write_bytes(b"FAR")
        self.a.things = {"one": self.a.relative(inside), "two": str(far), "again": str(inside),
                         "list": [str(far), "not a file", 3], "name": "kick"}
        self.a.project_name = "Set"
        path = self.a.export_bundle()
        self.assertEqual(path.name, "Set bundle.zip")
        with zipfile.ZipFile(path) as z:
            names = sorted(z.namelist())
            doc = json.loads(z.read("project.json"))
        self.assertEqual(names, ["files/kick 2.wav", "files/kick.wav", "project.json"])   # each once
        self.assertEqual(doc["things"]["one"], doc["things"]["again"])
        self.assertEqual(doc["things"]["list"][1:], ["not a file", 3])
        target = self.b.import_bundle(path)
        got = self.got["b"]
        self.assertEqual(Path(self.b.resolve(got["one"])).read_bytes(), b"KICK")
        self.assertEqual(Path(self.b.resolve(got["two"])).read_bytes(), b"FAR")
        self.assertTrue(str(self.b.resolve(got["one"])).startswith(str(self.b.user_dir / "imported" / "Set")))
        self.assertEqual(got["name"], "kick")
        self.assertEqual(target.parent, self.b.projects_dir)
        self.assertEqual(self.b.project_name, "Set")
        self.b.import_bundle(path)                             # again: beside it, nothing replaced
        self.assertTrue((self.b.user_dir / "imported" / "Set 2" / "kick.wav").is_file())
        self.assertEqual(self.b.project_name, "Set 2")

    def test_hostile_and_wrong(self):
        evil = Path(self.tmp.name) / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("project.json", json.dumps({"name": "x", "things": {}}))
            z.writestr("files/../../escape.txt", "no")
            z.writestr("files/sub/deep.txt", "no")
            z.writestr("files/ok.txt", "yes")
        self.b.import_bundle(evil)
        folder = self.b.user_dir / "imported" / "x"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["ok.txt"])
        self.assertFalse((Path(self.tmp.name) / "escape.txt").exists())
        plain = Path(self.tmp.name) / "plain.zip"
        with zipfile.ZipFile(plain, "w") as z:
            z.writestr("readme.txt", "hi")
        with self.assertRaises(ValueError):
            self.b.import_bundle(plain)


class WithAudio(unittest.TestCase):
    def test_a_sample_travels(self):
        from pocketry.audio import Audio
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = tone(root / "loop.wav")
            a = App("A", root / "a", reopen_last=False)
            au = Audio(a, backend="null")
            au.load_plugin("pk_sampler")
            au.add("sampler", "s")
            au.load_sample("s", src)
            path = a.export_bundle(root / "set.zip")
            a.close()
            src.unlink()                                       # the original is gone: the bundle carries it
            b = App("B", root / "b", reopen_last=False)
            bu = Audio(b, backend="null")
            bu.load_plugin("pk_sampler")
            bu.add("sampler", "s")
            b.import_bundle(path)
            self.assertEqual(bu.samples["s"].frames, 4800)
            self.assertTrue(Path(bu.samples["s"].path).is_relative_to(b.user_dir / "imported"))
            b.close()


if __name__ == "__main__":
    unittest.main()
