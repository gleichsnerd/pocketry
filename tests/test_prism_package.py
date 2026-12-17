"""Prism is its own package, Prismo Engine (prismo-engine/); Pocketry builds its engine as a module like the others.
These keep the two in step."""
import filecmp
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "prismo-engine"


class PrismPackageTest(unittest.TestCase):
    def test_vendored_headers_match_pocketrys(self):
        # the package carries copies of the module ABI headers it needs; they must not drift
        vendored = sorted((PKG / "src" / "pocketry").glob("*.h"))
        self.assertTrue(vendored)
        for h in vendored:
            self.assertTrue(filecmp.cmp(h, ROOT / "native" / "include" / h.name, shallow=False),
                            f"prismo-engine/src/pocketry/{h.name} differs from native/include/{h.name}: copy it over")

    def test_engine_includes_only_vendored_headers(self):
        import re
        have = {h.name for h in (PKG / "src" / "pocketry").glob("*.h")} | {"engine_fx.h", "engine_protocol.h"}
        for src in ("engine.c", "engine_fx.h"):
            for inc in re.findall(r'#include "([^"]+)"', (PKG / "src" / src).read_text()):
                self.assertIn(inc, have, f"{src} includes {inc}, which the package doesn't carry")
        for h in (PKG / "src" / "pocketry").glob("*.h"):
            for inc in re.findall(r'#include "([^"]+)"', h.read_text()):
                self.assertIn(inc, have, f"{h.name} includes {inc}, which the package doesn't carry")

    def test_factory_patches_match(self):
        ours = {p.name for p in (ROOT / "pocketry" / "audio" / "presets" / "prism").glob("*.json")}
        theirs = {p.name for p in (PKG / "presets").glob("*.json")}
        self.assertEqual(ours, theirs)

    @unittest.skipUnless(shutil.which("cc") and shutil.which("make"), "needs a C compiler and make")
    def test_package_builds_on_its_own(self):
        build = subprocess.run(["make", "-s", "-C", str(PKG), "BUILD=/tmp/prismo-pkg-test", "/tmp/prismo-pkg-test/test_prismo_engine"],
                               capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr[-2000:])
        run = subprocess.run(["/tmp/prismo-pkg-test/test_prismo_engine"], capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
