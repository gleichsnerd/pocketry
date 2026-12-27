"""Versions: Pocketry's own version and changelog agree, and a release is
stopped when the tag, the version or the changelog don't.
python3 -m unittest discover -s tests -v
"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class Release(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "pocketry").mkdir()
        self.write("1.2.0", "# Changelog\n\n## 1.2.0 (2026-01-02)\n\nNew things.\n\n## 1.1.0 (2026-01-01)\n\nOld things.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, version, log):
        (self.root / "pocketry" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        (self.root / "CHANGELOG.md").write_text(log)

    def test_this_one_agrees(self):
        self.assertTrue(release.check())

    def test_its_own_entry_is_the_notes(self):
        self.assertEqual(release.check(self.root, "v1.2.0"), "New things.")

    def test_a_tag_that_says_otherwise(self):
        for tag in ("v1.2.1", "1.2.0", "v1.2"):
            with self.assertRaisesRegex(ValueError, "the tag is"):
                release.check(self.root, tag)

    def test_a_version_nobody_wrote_about(self):
        self.write("1.3.0", "# Changelog\n\n## 1.2.0 (2026-01-02)\n\nNew things.\n")
        with self.assertRaisesRegex(ValueError, "newest entry is 1.2.0"):
            release.check(self.root)
        self.write("1.2.0", "# Changelog\n\n## 1.2.0 (2026-01-02)\n\n## 1.1.0 (2026-01-01)\n\nOld things.\n")
        with self.assertRaisesRegex(ValueError, "says nothing"):
            release.check(self.root)
        self.write("1.2.0", "# Changelog\n")
        with self.assertRaisesRegex(ValueError, "no entries"):
            release.check(self.root)


if __name__ == "__main__":
    unittest.main()
