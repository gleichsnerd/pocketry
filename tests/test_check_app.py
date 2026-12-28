"""Pocketry Check (examples/check): the automatic checks on this machine,
its report and the device profile it writes, every Pocketry app reading
that profile as defaults, and the on-screen run from welcome to done."""
import importlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import pygame

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "examples" / "check"
sys.path.insert(0, str(CHECK))
checks = importlib.import_module("checks")
sys.path.remove(str(CHECK))


def check_main():
    """The app's main.py under a name of its own: other tests import their examples' "main"."""
    spec = importlib.util.spec_from_file_location("pocketry_check_main", CHECK / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

from test_screens import AppCase, FakeTime  # noqa: E402

from pocketry.core.input import BUTTONS, InputEvent  # noqa: E402


class Headless(unittest.TestCase):
    def test_a_quick_run(self):
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "POCKETRY_PROFILE": str(Path(d) / "device.json"), "SDL_VIDEODRIVER": "dummy",
                   "SDL_AUDIODRIVER": "dummy"}
            out = subprocess.run([sys.executable, str(CHECK / "main.py"), "--headless", "--quick", "--out", d],
                                 capture_output=True, text=True, env=env, timeout=600)
            self.assertIn("Pocketry Check", out.stdout, out.stderr[-2000:])
            for name in ("System", "Storage", "Engines", "CHIMERA", "Heavy patches", "Streams", "Held load",
                         "Memory", "MIDI", "Audio out", "Audio in", "Prism"):
                self.assertIn(f"] {name}:", out.stdout)
            self.assertNotIn("[ERR ]", out.stdout)
            report = json.loads(next(Path(d).glob("check-*.json")).read_text())
            self.assertEqual(len(report["results"]), 12)
            engines = next(r for r in report["results"] if r["name"] == "Engines")["data"]["modules"]
            self.assertIn("drone", {m.get("module") for m in engines})
            profile = json.loads((Path(d) / "device.json").read_text())
            self.assertIn("pool_mb", profile["streams"])
            self.assertIn(profile["chimera"]["rate"], ("full", "half", "third"))
            self.assertIn("threads", profile["prism"])                      # what Prism plays its voices on

    def test_a_broken_check_is_written_down(self):
        run = checks.Run(quick=True)

        def boom(run):
            raise RuntimeError("no such thing")
        checks.run_all(run, [boom, checks.check_midi])
        self.assertEqual([r.status for r in run.results], [checks.ERROR, checks.INFO])
        self.assertIn("no such thing", run.results[0].summary)
        self.assertIn("Traceback", run.results[0].data["trace"])


class TheProfile(AppCase):
    def test_apps_take_it_as_defaults(self):
        from pocketry.audio import Audio
        from pocketry.audio.host import profile
        from pocketry.core import App
        with tempfile.TemporaryDirectory() as d:
            os.environ["POCKETRY_PROFILE"] = str(Path(d) / "device.json")
            self.addCleanup(os.environ.pop, "POCKETRY_PROFILE")
            profile.save({"audio": {"block": 128}, "chimera": {"rate": "third"}, "streams": {"pool_mb": 48}})
            app = App("P", Path(d) / "app")
            audio = Audio(app, backend="null", midi=False)
            self.assertEqual(audio.backend.block, 128)
            self.assertEqual(audio.chimera_rate, "third")
            self.assertEqual(audio.streams.pool_mb, 48)
            app.settings["chimera.rate"] = "full"                       # the app's own choice wins
            self.assertEqual(audio.chimera_rate, "full")
            self.assertEqual(audio.sample_rate, 48000)                  # none in the profile: 48 kHz
            audio.close()
            app.close()
            run = checks.Run(quick=True)
            run.suggest = {"audio": {"block": 256}}
            checks.write_profile(run)                                   # merged, not replaced
            self.assertEqual(profile.load()["chimera"]["rate"], "third")
            self.assertEqual(profile.load()["audio"]["block"], 256)
            profile.save({"audio": {"block": 128, "sample_rate": 32000}})
            app = App("P", Path(d) / "app2")
            audio = Audio(app, backend="null", midi=False)
            self.assertEqual((audio.sample_rate, audio.engine.sample_rate), (32000, 32000))
            audio.close()
            app.close()
            app = App("P", Path(d) / "app3")
            audio = Audio(app, sample_rate=44100, backend="null", midi=False)
            self.assertEqual(audio.sample_rate, 44100)                  # an app's own rate wins
            audio.close()
            app.close()


class OnScreen(AppCase):
    def test_welcome_buttons_screen_checks_done(self):
        main = check_main()
        run = checks.Run(quick=True)
        saved = checks.AUTOMATIC
        checks.AUTOMATIC = [checks.check_system, checks.check_midi]
        self.addCleanup(setattr, checks, "AUTOMATIC", saved)
        with tempfile.TemporaryDirectory() as d:
            os.environ["POCKETRY_PROFILE"] = str(Path(d) / "device.json")
            self.addCleanup(os.environ.pop, "POCKETRY_PROFILE")
            self.app.push(main.build(self.app, run)())
            self.draw()
            self.app.top.dispatch(InputEvent("A", "press"), lambda b: False)     # start
            self.draw()
            for i, _b in enumerate(BUTTONS):                                     # press each as asked
                FakeTime.now += 0.5
                self.app.input.raw_listener(pygame.event.Event(pygame.JOYBUTTONDOWN, button=i, joy=0, instance_id=0))
                self.app._draw(0)
            self.assertEqual(self.app.input.joymap["buttons"]["13"], BUTTONS[13])
            deadline = time.monotonic() + 60                                     # the screen test, then the checks
            while time.monotonic() < deadline and not list((self.app.user_dir / "reports").glob("*.txt")):
                self.app._draw(0)  # (not self.draw: the tracker plays on its own thread, mid-comparison)
                time.sleep(0.01)
            for t in threading.enumerate():                                      # it writes the device's profile after
                if t.name == "pocketry-check":
                    t.join(30)
            text = next((self.app.user_dir / "reports").glob("*.txt")).read_text()
            self.assertIn("[ok  ] Buttons: all 15 found", text)
            self.assertIn("] Screen: the tracker playing four tracks", text)
            self.assertIn("] System:", text)
            for _ in range(5):
                self.app._draw(0)
            self.app.top.dispatch(InputEvent("B", "press"), lambda b: False)


if __name__ == "__main__":
    unittest.main()
