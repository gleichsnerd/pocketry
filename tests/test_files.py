"""File management (core layer).  python3 -m unittest discover -s tests -v"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pocketry.core.files import FileError, FileStore, write_json_atomic  # noqa: E402


class FileTests(unittest.TestCase):
    def test_operations_stay_inside_roots(self):
        with tempfile.TemporaryDirectory() as d:
            fs = FileStore()
            root = fs.add_root("samples", Path(d) / "samples")
            (root / "a.wav").write_bytes(b"1234")
            (root / "notes.txt").write_text("x")
            self.assertEqual([e.name for e in fs.listdir(root, {".wav"})], ["a.wav"])
            b = fs.rename(root / "a.wav", "KICK")
            self.assertEqual(b.name, "KICK.wav")  # extension kept
            copy = fs.duplicate(b)
            self.assertEqual(copy.name, "KICK copy.wav")
            sub = fs.mkdir(root, "DRUMS")
            self.assertTrue(fs.listdir(root)[0].is_dir)
            trashed = fs.delete(copy)
            self.assertTrue(trashed.exists() and not copy.exists())
            self.assertEqual(fs.empty_trash(), 1)
            self.assertEqual(fs.unique(root, "KICK", ".wav").name, "KICK 2.wav")
            for bad in ("../x", "a/b", "", ".."):
                with self.assertRaises(FileError):
                    fs.rename(b, bad)
            with self.assertRaises(FileError):
                fs.listdir(Path(d))  # the parent is not a registered root
            with self.assertRaises(FileError):
                fs.delete(root)
            outside = Path(d) / "outside.wav"
            outside.write_bytes(b"x")
            with self.assertRaises(FileError):
                fs.copy_into(outside, sub)

    def test_two_of_one_name_deleted_at_once_are_both_kept(self):
        with tempfile.TemporaryDirectory() as d:
            fs = FileStore()
            root = fs.add_root("samples", Path(d) / "samples")
            gone = []
            for sub in ("a", "b"):
                (root / sub).mkdir()
                (root / sub / "kick.wav").write_text(sub)
                gone.append(fs.delete(root / sub / "kick.wav"))
            self.assertEqual([p.read_text() for p in gone], ["a", "b"])
            (root / "a").rmdir()
            self.assertEqual(fs.restore(gone[0], root / "a" / "kick.wav").read_text(), "a")   # its folder too

    def test_atomic_json_write_replaces_whole_file_and_leaves_no_temp(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "deep" / "state.json"
            write_json_atomic(p, {"a": 1})
            write_json_atomic(p, {"a": 2, "b": [1, 2]})
            self.assertEqual(json.loads(p.read_text()), {"a": 2, "b": [1, 2]})
            self.assertEqual([x.name for x in p.parent.iterdir()], ["state.json"])


if __name__ == "__main__":
    unittest.main()
