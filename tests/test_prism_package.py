"""Prism is its own package, Prismo Engine (prismo-engine/), played as a Pocketry module through a small
adapter (native/src/prismo) over its public API. These keep the two in step."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "prismo-engine"


class PrismPackageTest(unittest.TestCase):
    def test_engine_knows_nothing_of_pocketry(self):
        # the engine is its own: Pocketry plays it through its public API only
        import re
        for src in sorted((PKG / "src").rglob("*.[ch]")):
            for inc in re.findall(r'#include "([^"]+)"', src.read_text()):
                self.assertFalse(inc == "pocketry.h" or inc.startswith("pk_"),
                                 f"prismo-engine/{src.relative_to(PKG)} includes {inc}")

    def test_adapter_uses_the_public_api_only(self):
        import re
        for name, theirs in (("prism", "prismo_engine.h"), ("fx", "prismo_engine.h"), ("sampled", "prismo_sampler.h"), ("kit", "prismo_kit.h"),
                             ("instruments", "prismo_instruments.h")):
            adapter = (ROOT / "native" / "src" / "prismo" / f"{name}.c").read_text()
            self.assertEqual(set(re.findall(r'#include "([^"]+)"', adapter)) - {"pack.h", "prismo_fonts.h"}, {"pocketry.h", theirs}, name)

    def test_factory_patches_match(self):
        ours = {p.name for p in (ROOT / "pocketry" / "prismo" / "presets" / "prism").glob("*.json")}
        theirs = {p.name for p in (PKG / "presets").glob("*.json")}
        self.assertEqual(ours, theirs)

    @unittest.skipIf(sys.platform == "win32", "the engine's Makefile is for Linux and macOS")
    @unittest.skipUnless(shutil.which("cc") and shutil.which("make"), "needs a C compiler and make")
    def test_package_builds_on_its_own(self):
        build = subprocess.run(["make", "-s", "-C", str(PKG), "BUILD=/tmp/prismo-pkg-test", "/tmp/prismo-pkg-test/test_prismo_engine"],
                               capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr[-2000:])
        run = subprocess.run(["/tmp/prismo-pkg-test/test_prismo_engine"], capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
