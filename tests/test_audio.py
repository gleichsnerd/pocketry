"""The audio layer: engine, device backends, parameters, MIDI.
Run with:  python3 -m unittest discover -s tests -v
Needs the native libraries for this machine: python3 tools/build_native.py
"""
import array
import ctypes as C
import json
import math
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pocketry.audio.host import blemidi  # noqa: E402
from pocketry.audio.host.device import AlsaBackend, NativeBackend, NullBackend, open_backend, render_wav  # noqa: E402
from pocketry.audio.host.midi import FdPort, MidiHub, MidiMessage, MidiParser  # noqa: E402
from pocketry.audio.host.native import Engine, NativeError, lib_ext  # noqa: E402
from pocketry.audio.host.params import ParamStore  # noqa: E402
from pocketry.audio.host.samples import load_wav  # noqa: E402

SR = 48000


def write_tone(path, seconds=1.0, sr=32000, channels=1, freq=220.0):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq * i / sr))) * channels
            for i in range(int(sr * seconds))))


def render(engine, frames):
    buf = (C.c_float * (frames * 2))()
    engine.render_f32(buf, frames)
    return array.array("f", bytes(buf))


def rms(samples):
    return math.sqrt(sum(x * x for x in samples) / max(1, len(samples)))


def make_engine(*modules):
    e = Engine(SR, 1024)
    for _lib in ("pk_grain", "pk_osc", "pk_fx"):
        e.load_plugin(_lib)
    store = ParamStore(e)
    for m in modules:
        store.register_slot(e.add(m))
    return e, store


class EngineTests(unittest.TestCase):
    def test_modules_listed(self):
        e = Engine(SR)
        self.assertEqual(e.load_plugin("pk_fx"), ["filter", "delay", "reverb", "comp", "drive", "transient",
                                                         "amp", "master_out", "click", "chorus", "limiter"])
        self.assertEqual(e.load_plugin("pk_grain"), ["grain"])
        self.assertTrue(e.modules["grain"].accepts_sample)
        self.assertFalse(e.modules["delay"].accepts_sample)
        e.close()

    def test_unknown_module_and_duplicate_key(self):
        e, _ = make_engine("osc")
        with self.assertRaises(NativeError):
            e.add("nope")
        with self.assertRaises(NativeError):
            e.add("osc")
        e.close()

    def test_silent_until_asked(self):
        e, _ = make_engine("grain", "osc", "filter", "delay", "reverb")
        self.assertLess(rms(render(e, 4800)), 1e-9)  # no sample, osc level 0 (only the anti-denormal offset)
        e.close()

    def test_osc_makes_sound_within_limits(self):
        e, store = make_engine("osc")
        store.set("osc.drone", 1)
        store.set("osc.level", 1.0)
        out = render(e, SR)
        self.assertGreater(rms(out), 0.05)
        self.assertLessEqual(max(abs(x) for x in out), 1.0)
        self.assertFalse(any(math.isnan(x) for x in out))
        e.close()

    def test_output_never_exceeds_full_scale(self):
        e, store = make_engine("osc")
        store.set("osc.drone", 1)
        store.set("osc.level", 1.0)
        store.set("osc.shape", 1.0)
        e.set_gain(4.0)
        out = render(e, SR)
        self.assertLessEqual(max(abs(x) for x in out), 1.0)
        e.close()

    def test_param_changes_are_smoothed(self):
        e, store = make_engine("osc")
        store.set("osc.freq", 50.0)
        store.set("osc.drone", 1)
        store.set("osc.level", 0.0)
        render(e, 4800)
        store.set("osc.level", 1.0)
        out = render(e, 256)
        left = out[0::2]
        self.assertLess(max(abs(x) for x in left[:64]), 0.15)  # still fading in

    def test_param_clamped(self):
        e, store = make_engine("filter")
        store.set("filter.cutoff", 1e9)
        self.assertEqual(store["filter.cutoff"].value, 16000.0)
        self.assertAlmostEqual(e.get_param(0, 0), 16000.0)
        store.set("filter.mode", 1.4)
        self.assertEqual(store["filter.mode"].value, 1.0)
        e.close()

    def test_grain_plays_loaded_sample(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tone.wav"
            write_tone(p, 1.0, 32000, channels=2)
            s = load_wav(p)
            self.assertEqual((s.frames, s.sample_rate), (32000, 32000))
            self.assertEqual(len(s.peaks(100)), 100)
            e, store = make_engine("grain", "delay", "reverb")
            e.load_sample(0, s.data, s.frames, s.sample_rate)
            out = render(e, SR * 2)
            self.assertGreater(rms(out), 0.01)
            self.assertLessEqual(max(abs(x) for x in out), 1.0)
            self.assertGreater(e.readout(0, 1), 0)  # active grains
            # both channels carry signal and they differ (random panning)
            self.assertGreater(rms(out[0::2]), 0.005)
            self.assertNotEqual(out[0::2].tobytes(), out[1::2].tobytes())
            e.close()

    def test_bypass(self):
        e, store = make_engine("osc")
        store.set("osc.drone", 1)
        store.set("osc.level", 1.0)
        e.set_bypass(0, True)
        self.assertEqual(rms(render(e, 4800)), 0.0)
        e.set_bypass(0, False)
        self.assertGreater(rms(render(e, 4800)), 0.0)
        e.close()

    def test_a_slot_brought_back_starts_silent(self):
        e, _store = make_engine("osc")
        e.note_on(60, 1.0)
        self.assertGreater(rms(render(e, 4800)), 0.0)
        e.set_bypass(0, True)
        render(e, 4800)
        self.assertTrue(e.reset_slot(0))
        e.set_bypass(0, False)
        self.assertEqual(rms(render(e, 4800)), 0.0)
        e.note_on(60, 1.0)
        self.assertGreater(rms(render(e, 4800)), 0.0)
        self.assertFalse(e.reset_slot(1))
        e.close()

    def test_a_song_of_controls_set_at_once_all_arrive(self):
        e, _store = make_engine("osc")
        spec = next(p for p in e.slot("osc").module.params if p.id == "detune")
        slots = [e.slot("osc")] + [e.add("osc", f"o{n}", n % 8) for n in range(100)]
        for n in range(4000):
            e.set_param(slots[n % 101].index, spec.index, 0.0)
        for s in slots:
            e.set_param(s.index, spec.index, 20.0)
        render(e, 48000)
        self.assertEqual({round(e.param_live(s.index, spec.index), 1) for s in slots}, {20.0})
        e.close()

    def test_room_for_a_choice_of_instruments_a_track(self):
        e, _store = make_engine("osc")
        for n in range(200):
            e.set_bypass(e.add("osc", f"more{n}", n % 8).index, True)
        e.note_on(60, 1.0, slot=0)
        self.assertGreater(rms(render(e, 4800)), 0.0)
        e.close()

    def test_delay_produces_echo(self):
        e, store = make_engine("osc", "delay")
        store.set("delay.time", 100.0)
        store.set("delay.mix", 1.0)
        store.set("osc.drone", 1)
        store.set("osc.level", 1.0)
        render(e, SR // 2)
        store.set("osc.level", 0.0)
        render(e, 2400)                    # let the level fade out
        tail = render(e, 2400)             # still inside the 100 ms echo
        self.assertGreater(rms(tail), 0.01)
        e.close()

    def test_render_wav_and_s16(self):
        e, store = make_engine("osc")
        store.set("osc.drone", 1)
        store.set("osc.level", 0.8)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "out.wav"
            render_wav(e, p, 0.5)
            with wave.open(str(p)) as w:
                self.assertEqual((w.getnchannels(), w.getframerate(), w.getnframes()), (2, SR, SR // 2))
        e.close()


class BackendTests(unittest.TestCase):
    def test_null_backend_runs_and_records(self):
        e, store = make_engine("osc")
        store.set("osc.drone", 1)
        store.set("osc.level", 0.5)
        b = NullBackend(e, SR, 256)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "rec.wav"
            b.start()
            b.start_recording(p)
            time.sleep(0.3)
            b.stop()
            with wave.open(str(p)) as w:
                self.assertGreater(w.getnframes(), 2000)
        self.assertGreater(b.load, 0.0)
        e.close()

    def test_alsa_backend_on_null_device(self):
        e, store = make_engine("osc")
        try:
            b = AlsaBackend(e, SR, 256, device="null")
        except OSError as exc:
            self.skipTest(f"ALSA not usable here: {exc}")
        b.start()
        time.sleep(0.2)
        b.stop()
        self.assertEqual(b.xruns, 0)
        e.close()


class NativeBackendTests(unittest.TestCase):
    """The C audio thread, exercised on miniaudio's null device."""

    def open(self, block=256):
        e, store = make_engine("osc")
        store.set("osc.drone", 1)
        store.set("osc.level", 0.5)
        try:
            return e, NativeBackend(e, SR, block, device_backend="null")
        except OSError as exc:
            e.close()
            self.skipTest(f"native audio library not available: {exc}")

    def test_callback_runs_in_c_and_reports_load(self):
        e, b = self.open()
        self.assertEqual((b.name, b.device_backend, b.period), ("native", "Null", 256))
        b.start()
        time.sleep(0.4)
        calls = b.callbacks
        self.assertGreater(calls, 30)                    # 48000/256 is 187 a second
        self.assertGreater(b.load, 0.0)
        self.assertLess(b.load, 0.5)
        self.assertGreater(max(e.peaks()), 0.1)          # the engine really is being rendered
        self.assertEqual(e.dropped, 0)
        b.stop()
        time.sleep(0.05)
        e.close()

    def test_control_calls_while_audio_runs_do_not_deadlock(self):
        e, b = self.open(128)
        b.start()
        deadline = time.time() + 0.5
        n = 0
        while time.time() < deadline:                    # hammer the lock from the control side
            e.set_param(0, 0, 100.0 + n % 500)
            e.reset()
            n += 1
        self.assertGreater(n, 100)
        self.assertGreater(b.callbacks, 20)
        b.stop()
        e.close()

    def test_recording_through_the_tap(self):
        e, b = self.open()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "rec.wav"
            b.start()
            b.start_recording(p)
            self.assertTrue(b.recording)
            time.sleep(0.5)
            b.stop_recording()
            self.assertFalse(b.recording)
            with wave.open(str(p)) as w:
                frames = w.getnframes()
                data = w.readframes(frames)
            self.assertGreater(frames, SR * 0.35)        # about half a second, none lost
            self.assertLess(frames, SR * 0.7)
            samples = array.array("h", data)
            self.assertGreater(max(abs(x) for x in samples), 3000)
            b.stop()
        e.close()

    def test_auto_falls_back_when_no_device_can_open(self):
        e, _ = make_engine("osc")
        old = os.environ.get("PK_AUDIO")
        os.environ["PK_AUDIO"] = "null"
        try:
            self.assertEqual(open_backend(e).name, "null")
        finally:
            if old is None:
                del os.environ["PK_AUDIO"]
            else:
                os.environ["PK_AUDIO"] = old
        with self.assertRaises(OSError):
            NativeBackend(e, SR, 256, device_backend="nonsense")
        e.close()

    def test_library_names_per_platform(self):
        self.assertEqual([lib_ext(t) for t in ("linux-aarch64", "darwin-arm64", "windows-x86_64")],
                         [".so", ".dylib", ".dll"])


class ParamTests(unittest.TestCase):
    def test_values_round_trip_and_unknown_ids_are_reported(self):
        e, store = make_engine("grain", "delay")
        store.set("grain.density", 55.0)
        store.set("delay.pingpong", 0.0)
        saved = json.loads(json.dumps(store.to_dict()))      # as it would come back from a project file
        saved["gone.param"] = 1.0
        saved["grain.size"] = "not a number"
        store.set("grain.density", 3.0)
        unknown = store.load_dict(saved)
        self.assertAlmostEqual(store["grain.density"].value, 55.0, places=3)
        self.assertEqual(store["delay.pingpong"].value, 0.0)
        self.assertEqual(sorted(unknown), ["gone.param", "grain.size"])
        e.close()

    def test_log_param_norm_round_trip(self):
        e, store = make_engine("filter")
        p = store["filter.cutoff"]
        self.assertAlmostEqual(p.from_norm(0.0), 40.0, places=3)
        self.assertAlmostEqual(p.from_norm(1.0), 16000.0, places=1)
        store.set_norm("filter.cutoff", 0.5)
        self.assertAlmostEqual(p.value, math.sqrt(40.0 * 16000.0), places=1)
        self.assertAlmostEqual(p.norm(), 0.5, places=4)
        e.close()


class MidiTests(unittest.TestCase):
    def test_parser_running_status_realtime_and_sysex(self):
        p = MidiParser()
        data = bytes([0x90, 60, 100, 62, 0,          # note on, then running-status note with vel 0
                      0xF0, 1, 2, 3, 0xF7,           # sysex is skipped
                      0xB1, 74, 0xF8, 64,            # clock in the middle of a CC
                      0xE0, 0, 64])
        kinds = [(m.kind, m.channel, m.a, m.b) for m in p.feed(data)]
        self.assertEqual(kinds, [("note_on", 0, 60, 100), ("note_off", 0, 62, 0), ("clock", 0, 0, 0),
                                 ("cc", 1, 74, 64), ("bend", 0, 0, 64)])

    def test_parser_split_across_reads(self):
        p = MidiParser()
        self.assertEqual(p.feed(bytes([0xB0, 7])), [])
        self.assertEqual(p.feed(bytes([127]))[0], MidiMessage("cc", 0, 7, 127))

    def test_message_bytes(self):
        self.assertEqual(MidiMessage("cc", 2, 10, 5).to_bytes(), bytes([0xB2, 10, 5]))
        self.assertEqual(MidiMessage("program", 0, 9).to_bytes(), bytes([0xC0, 9]))
        self.assertEqual(MidiMessage("clock").to_bytes(), bytes([0xF8]))

    def test_ble_decode_encode(self):
        # header, ts, note on, [running status data], ts, cc
        pkt = bytes([0x80, 0x81, 0x90, 60, 100, 64, 90, 0x82, 0xB0, 1, 2])
        self.assertEqual(blemidi.decode(pkt), bytes([0x90, 60, 100, 64, 90, 0xB0, 1, 2]))
        back = blemidi.encode(bytes([0x90, 60, 100]), now_ms=0x1234)
        self.assertEqual(blemidi.decode(back), bytes([0x90, 60, 100]))
        self.assertTrue(back[0] & 0x80 and back[1] & 0x80 and not back[0] & 0x40)

    @unittest.skipIf(sys.platform == "win32", "raw MIDI device ports are a Linux path; Windows select() takes sockets only")
    def test_hub_learn_binding_clock_and_ports(self):
        e, store = make_engine("filter")
        with tempfile.TemporaryDirectory() as d:
            hub = MidiHub(store, Path(d) / "midi.json")
            try:
                # a pipe stands in for a wired port; a second one for BLE framing
                r, w = os.pipe()
                hub.add_port("wired", FdPort("pipe", r))
                hub.learn("filter.cutoff")
                os.write(w, bytes([0xB0, 21, 127]))
                deadline = time.time() + 2
                while store["filter.cutoff"].value < 15999 and time.time() < deadline:
                    time.sleep(0.01)
                self.assertAlmostEqual(store["filter.cutoff"].value, 16000.0, places=1)
                self.assertEqual(hub.binding_for("filter.cutoff"), "0:21")
                self.assertIsNone(hub.learn_target)
                self.assertEqual(json.loads((Path(d) / "midi.json").read_text()), {"0:21": "filter.cutoff"})

                r2, w2 = os.pipe()
                hub.add_port("ble", FdPort("ble", r2, decode=blemidi.decode))
                os.write(w2, blemidi.encode(bytes([0xB0, 21, 0])))
                deadline = time.time() + 2
                while store["filter.cutoff"].value > 41 and time.time() < deadline:
                    time.sleep(0.01)
                self.assertAlmostEqual(store["filter.cutoff"].value, 40.0, places=2)
                self.assertEqual([m.kind for m in hub.poll()], ["cc", "cc"])

                from pocketry.audio.host import midi as midi_mod
                real, fake = midi_mod.time, [1000.0]
                midi_mod.time = type("T", (), {"perf_counter": staticmethod(lambda: fake[0]),
                                               "monotonic": staticmethod(real.monotonic)})
                try:  # 120 BPM = 48 clock ticks per second, on a clock the test controls (no sleeping)
                    for _ in range(25):
                        hub.handle(MidiMessage("clock"))
                        fake[0] += 1 / 48
                finally:
                    midi_mod.time = real
                self.assertAlmostEqual(hub.bpm, 120.0, delta=0.5)

                os.close(w)  # unplug
                deadline = time.time() + 2
                while "wired" in hub.ports and time.time() < deadline:
                    time.sleep(0.01)
                self.assertNotIn("wired", hub.ports)
                os.close(w2)
            finally:
                hub.close()
        e.close()

    def test_desktop_ports_through_pygame_midi(self):
        """A stand-in for pygame.midi with one keyboard that has both directions."""
        sent, queue, state = [], [], {"inits": 0, "closed": 0}

        class FakeIn:
            def __init__(self, i):
                self.i = i

            def poll(self):
                return bool(queue)

            def read(self, n):
                out = queue[:n]
                del queue[:n]
                return out

            def close(self):
                state["closed"] += 1

        class FakeOut(FakeIn):
            def write_short(self, status, d1=0, d2=0):
                sent.append((status, d1, d2))

        class FakePm:
            Input, Output = FakeIn, FakeOut

            @staticmethod
            def init():
                state["inits"] += 1

            @staticmethod
            def quit():
                pass

            @staticmethod
            def get_count():
                return 3

            @staticmethod
            def get_device_info(i):
                return [(b"x", b"Keys", 1, 0, 0), (b"x", b"Keys", 0, 1, 0), (b"x", b"Out only", 0, 1, 0)][i]

        e, store = make_engine("filter")
        hub = MidiHub(store)
        try:
            self.assertEqual(hub.rescan_desktop(FakePm), ["Keys", "Out only"])
            self.assertEqual(sorted(hub.ports), ["pm:Keys", "pm:Out only"])
            hub.learn("filter.cutoff")
            queue.extend([[[0xB0, 74, 127, 0], 1], [[0xF8, 0, 0, 0], 2],          # a CC, then clock
                          [[0xF0, 1, 2, 3], 3], [[4, 5, 0xF7, 0], 4],              # sysex is skipped
                          [[0x90, 60, 100, 0], 5], [[0xC2, 9, 0, 0], 6]])
            deadline = time.time() + 2
            got = []
            while len(got) < 3 and time.time() < deadline:
                got += hub.poll()
                time.sleep(0.005)
            self.assertEqual([(m.kind, m.channel, m.a, m.b) for m in got],
                             [("cc", 0, 74, 127), ("note_on", 0, 60, 100), ("program", 2, 9, 0)])
            self.assertAlmostEqual(store["filter.cutoff"].value, 16000.0, places=1)
            hub.send(MidiMessage("note_on", 1, 64, 90))
            hub.send(MidiMessage("clock"))
            self.assertEqual(sent, [(0x91, 64, 90)] * 2 + [(0xF8, 0, 0)] * 2)     # both outputs
            self.assertEqual(hub.rescan_desktop(), ["Keys", "Out only"])           # a rescan reopens cleanly
            self.assertEqual((state["inits"], state["closed"]), (2, 3))
        finally:
            hub.close()
        e.close()

    def test_port_send_uses_encoder(self):
        r, w = os.pipe()
        port = FdPort("out", os.dup(r), w, encode=lambda b: b"<" + b + b">")
        self.assertTrue(port.send(b"abc"))
        self.assertEqual(os.read(r, 16), b"<abc>")
        port.close()
        os.close(r)


if __name__ == "__main__":
    unittest.main()
