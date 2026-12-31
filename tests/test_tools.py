"""The packaging tool.  python3 -m unittest discover -s tests -v"""
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import licences  # noqa: E402

TOOL = str(ROOT / "tools" / "package_port.py")


def package(app, name, *extra):
    d = tempfile.mkdtemp()
    out = subprocess.run([sys.executable, TOOL, str(ROOT / "examples" / app), "--name", name, "--no-build",
                          "--out", d, *extra], check=True, capture_output=True, text=True)
    (path,) = Path(d).glob("*.zip")
    return path, out.stdout


class PackageTests(unittest.TestCase):
    def test_audio_app_gets_core_and_audio_with_the_targets_libraries(self):
        native = ROOT / "pocketry" / "audio" / "_native" / "linux-aarch64"
        if not any(native.glob("libpocketry.*")):
            self.skipTest("no handheld build present (python3 tools/build_native.py --target linux-aarch64)")
        path, log = package("drift", "Slow Drift", "--with-bench")
        self.assertEqual(path.name, "slow-drift-linux-aarch64.zip")
        self.assertIn("layers: core, audio", log)
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            launcher = z.read("Slow Drift.sh").decode()
            bench = z.read("Slow Drift Benchmark.sh").decode()
            mode = z.getinfo("Slow Drift.sh").external_attr >> 16
        self.assertTrue({"slow-drift/main.py", "slow-drift/pocketry/__init__.py", "slow-drift/pocketry/core/app.py",
                         "slow-drift/pocketry/core/ui/runtime.py", "slow-drift/pocketry/audio/host/service.py",
                         "slow-drift/pocketry/bench.py", "slow-drift/port.json"} <= names)
        libs = sorted(n.rsplit("/", 1)[1] for n in names if "_native" in n)
        self.assertEqual(libs, ["libpk_audio.so", "libpk_fx.so", "libpk_grain.so", "libpk_osc.so",
                                "libpocketry.so"])  # Drift's two, and the benchmark's osc
        self.assertTrue(all("/audio/_native/linux-aarch64/" in n for n in names if "_native" in n))
        self.assertFalse(any("/user/" in n or "__pycache__" in n for n in names))
        self.assertEqual(mode & 0o111, 0o111)                                     # executable
        self.assertIn('PYTHONPYCACHEPREFIX="$APPDIR/user/pycache"', launcher)
        self.assertNotIn("PYTHONDONTWRITEBYTECODE", launcher)
        self.assertIn("pocketry.bench --on-screen", bench)

    def test_only_the_module_libraries_an_app_loads_are_shipped(self):
        native = ROOT / "pocketry" / "audio" / "_native" / "linux-aarch64"
        if not any(native.glob("libpk_prismo_instruments.*")):
            self.skipTest("no handheld build present (python3 tools/build_native.py --target linux-aarch64)")
        path, log = package("strings", "Strings")
        self.assertIn("modules: pk_fx, pk_prismo_instruments", log)
        with zipfile.ZipFile(path) as z:
            libs = sorted(n.rsplit("/", 1)[1] for n in z.namelist() if "_native" in n)
        self.assertEqual(libs, ["libpk_audio.so", "libpk_fx.so", "libpk_prismo_instruments.so", "libpocketry.so"])
        with tempfile.TemporaryDirectory() as d:  # a name the packager cannot read: ship them all
            app = Path(d) / "dyn"
            app.mkdir()
            (app / "main.py").write_text("import pocketry.audio\nNAME = 'pk_fx'\naudio.load_plugin(NAME)\n")
            out = subprocess.run([sys.executable, TOOL, str(app), "--name", "Dyn", "--no-build", "--out", d],
                                 check=True, capture_output=True, text=True).stdout
            self.assertIn("modules: all", out)

    def test_core_only_app_ships_no_audio_and_no_native_code(self):
        path, log = package("checklist", "Checklist")
        self.assertEqual(path.name, "checklist-any.zip")                          # runs on any processor
        self.assertIn("layers: core", log)
        self.assertNotIn("audio", log)
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
        self.assertIn("checklist/pocketry/core/app.py", names)
        self.assertFalse(any("/pocketry/audio/" in n or "/pocketry/music/" in n or "_native" in n
                             or n.endswith((".so", ".dll", ".dylib", "bench.py")) for n in names))

    def test_layers_can_be_forced_and_unknown_ones_are_refused(self):
        if not (ROOT / "pocketry" / "audio" / "_native" / "linux-aarch64").is_dir():
            self.skipTest("no handheld build present (python3 tools/build_native.py --target linux-aarch64)")
        path, log = package("checklist", "Checklist", "--layers", "core,audio")
        self.assertIn("layers: core, audio", log)
        with zipfile.ZipFile(path) as z:
            self.assertIn("checklist/pocketry/audio/sequencing/sequencer.py", z.namelist())
        bad = subprocess.run([sys.executable, TOOL, str(ROOT / "examples" / "checklist"), "--name", "X",
                              "--no-build", "--layers", "core,video"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("unknown layer", bad.stderr)


class Licences(unittest.TestCase):
    def files(self, *libs, data=()):
        return licences.texts("Test", "1.0", [f"test/pocketry/audio/_native/linux-aarch64/lib{x}.so" for x in libs] + list(data))

    def test_an_app_without_sound_is_pocketrys_alone(self):
        path, _log = package("checklist", "Checklist")
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if "/licences/" in n]
            notice = z.read("checklist/licences/NOTICE.txt").decode()
            self.assertEqual(z.read("checklist/licences/Pocketry.txt").decode(), (ROOT / "LICENSE").read_text())
        self.assertEqual(sorted(names), ["checklist/licences/NOTICE.txt", "checklist/licences/Pocketry.txt"])
        self.assertNotIn("General Public", notice)

    def test_prismos_engines_make_the_whole_gpl(self):
        for lib in licences.GPL:
            files = self.files("pocketry", lib)
            self.assertIn("GNU GENERAL PUBLIC LICENSE", files["Prismo.txt"], lib)
            self.assertIn("as a whole is under the GNU", files["NOTICE.txt"], lib)
        self.assertNotIn("Prismo.txt", self.files("pocketry", "pk_audio", "pk_osc", "pk_fx"))

    def test_every_part_by_others_brings_its_licence(self):
        files = self.files("pk_audio", "pk_mpc", "pk_chimera", "pk_prismo_instruments",
                           data=["test/pocketry/audio/data/cmudict.txt.gz"])
        for file, whose in {"miniaudio.txt": "David Reid", "stb_vorbis.txt": "Sean Barrett", "MPC-SDK.txt": "inMusic",
                            "CHIMERA.txt": "Jameson Hodge", "CHIMERA-crates.txt": "serde_json", "STK.txt": "Gary P. Scavone",
                            "CMUdict.txt": "Carnegie Mellon"}.items():
            self.assertIn(whose, files[file], file)
            self.assertIn(file, files["NOTICE.txt"])
            self.assertLess(len(files[file]), 30000, file)      # the licence, and not the source it was in

    def test_every_library_over_prismo_is_known_to_be(self):
        build = (ROOT / "tools" / "build_native.py").read_text()
        over = set(re.findall(r'prismo \+?= \[\("(\w+)"', build))
        self.assertEqual(over, licences.GPL)


if __name__ == "__main__":
    unittest.main()
