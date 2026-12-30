"""Streams: long samples played from disk through a small pool -- the same
sound as from memory when the loader keeps up, silence (never a crash)
when it can't, memory bounded by the pool whatever the length, removal
while playing, grains reading anywhere, and the app's side: decoding a
piece at a time into the cache, choosing to stream by length, the project."""
import array
import ctypes as C
import math
import tempfile
import unittest
import wave
from pathlib import Path

from test_engines import SR
from test_string import rms

from pocketry.audio import Engine, ParamStore

SECONDS = 20
DRY = {"reverb_mix": 0.0, "lfo1_swell": 0.0, "env_attack": 1.0, "env_release": 50.0, "s2_type": 0, "beds_space": 0.0,
       "s1_type": 7, "s1_beat": 0.0, "s1_spread": 0.0}


def signal(n):
    """A tone whose loudness steps every block, so a block out of place shows."""
    return [(0.2 + 0.6 * ((i // 16384) % 5) / 4) * math.sin(2 * math.pi * 220.0 * i / SR) for i in range(n)]


class Rig:
    def __init__(self, test, pool=None, **params):
        self.e = Engine(SR, 1024)
        test.addCleanup(self.e.close)
        if pool:
            self.e.stream_pool(pool)
        self.e.load_plugin("pk_prismo_instruments")
        self.p = ParamStore(self.e)
        self.slot = self.e.add("drone", "d")
        self.p.register_slot(self.slot)
        for k, v in {**DRY, **params}.items():
            self.p.set(f"d.{k}", v)
        self.e.reset()

    def load_memory(self, xs):
        buf = (C.c_float * (4 + len(xs)))(7300.0, 0.0, 57.0, float(SR), *xs)
        self.e.load_sample(self.slot.index, buf, len(buf), float(SR))

    def load_stream(self, path, frames, pinned=16384):
        sid = self.e.stream_add(path, frames, pinned)
        buf = (C.c_float * 6)(7300.0, 0.0, 57.0, float(SR), -7301.0, float(sid))
        self.e.load_sample(self.slot.index, buf, 6, float(SR))
        return sid

    def play(self, seconds, service=True, note=57):
        self.e.note_on(note, 0.9)
        out = array.array("f")
        for _ in range(int(seconds * SR) // 1024):
            buf = (C.c_float * 2048)()
            self.e.render_multi(buf, 1024, 2)
            out.extend(array.array("f", bytes(buf)))
            if service:
                self.e.stream_service(64)
        return out


class EngineStreams(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.xs = signal(SECONDS * SR)
        cls.raw = Path(cls.tmp.name) / "long.f32"
        cls.raw.write_bytes(bytes(array.array("f", cls.xs)))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_as_from_memory(self):
        mem = Rig(self)
        mem.load_memory(self.xs)
        a = mem.play(15)
        st = Rig(self, pool=16)                                     # 1 MB: 16 blocks of a 59-block sound
        st.load_stream(self.raw, len(self.xs))
        b = st.play(15)
        self.assertEqual(max(abs(x - y) for x, y in zip(a, b)), 0.0)
        stats = st.e.stream_stats()
        self.assertEqual(stats["misses"], 0)                        # always ahead
        self.assertLessEqual(stats["used"], 16)
        self.assertGreater(stats["reads"], 40)                      # it went the length of it

    def test_starved_is_silent_not_broken(self):
        st = Rig(self, pool=16)
        st.load_stream(self.raw, len(self.xs), pinned=16384)
        x = st.play(2, service=False)                               # nobody reads ahead
        self.assertGreater(rms(x[:2 * 8000]), 0.01)                 # the pinned start plays at once
        self.assertLess(rms(x[2 * 20000:2 * 30000]), 1e-6)          # then nothing, not garbage
        self.assertGreater(st.e.stream_stats()["misses"], 0)
        st.e.stream_service(64)
        y = st.play(1)                                              # and it comes back once read
        self.assertGreater(rms(y[2 * 24000:]), 0.02)

    def test_removed_while_playing(self):
        st = Rig(self, pool=16)
        sid = st.load_stream(self.raw, len(self.xs))
        st.play(1)
        st.e.stream_remove(sid)
        self.assertEqual(st.e.stream_stats()["used"], 0)
        x = st.play(1)
        self.assertLess(rms(x[SR // 5:]), 1e-6)                       # past the filter's last ring: nothing
        sid2 = st.load_stream(self.raw, len(self.xs))               # the number comes round again
        self.assertEqual(sid2, sid)
        self.assertGreater(rms(st.play(1)[SR:]), 0.05)

    def test_grains_anywhere(self):
        st = Rig(self, pool=24, s1_mode=1, grain_scatter=1.0, grain_position=0.5, grain_size=120.0)
        st.load_stream(self.raw, len(self.xs))
        x = st.play(4)
        self.assertTrue(all(math.isfinite(v) for v in x))
        self.assertGreater(rms(x[SR * 4:]), 0.02)                  # past the first misses, it sounds
        self.assertLessEqual(st.e.stream_stats()["used"], 24)

    def test_shared_between_cores_like_any_sound(self):
        """Four streamed sounds on four channels: the crew makes them, to the bit as one thread does."""
        def play(threads):
            e = Engine(SR, 1024)
            self.addCleanup(e.close)
            e.load_plugin("pk_prismo_instruments")
            params, slots = ParamStore(e), []
            for c in range(4):
                slots.append(e.add("drone", f"d{c}", c))
                params.register_slot(slots[-1])
                for k, v in DRY.items():
                    params.set(f"d{c}.{k}", v)
                e.add_strip(c, f"s{c}")
            e.reset()
            sid = e.stream_add(self.raw, len(self.xs), 16384)
            for s in slots:
                e.load_sample(s.index, (C.c_float * 6)(7300.0, 0.0, 57.0, float(SR), -7301.0, float(sid)), 6, float(SR))
            self.assertEqual(e.set_threads(threads), threads)
            fresh, out, buf = e.sharing(), array.array("f"), (C.c_float * 2048)()
            for c, s in enumerate(slots):
                e.note_on(50 + 5 * c, .5, slot=s.index)
            for _ in range(5 * SR // 1024):
                e.render_multi(buf, 1024, 2)
                out.extend(buf)
                e.stream_service(64)
            return out, e.sharing() != fresh
        one, _ = play(0)
        self.assertGreater(rms(one), .01)
        for n in (1, 3):
            got, shared = play(n)
            self.assertTrue(shared, f"{n} threads: never used")
            self.assertEqual(got.tobytes(), one.tobytes(), f"{n} threads")

    def test_the_loader_thread_keeps_up(self):
        import time
        from pocketry.audio.host.streams import Streams
        mem = Rig(self)
        mem.load_memory(self.xs)
        a = mem.play(12)
        st = Rig(self, pool=12)
        streams = Streams(st.e, self.tmp.name)
        self.addCleanup(streams.stop)
        sid = st.load_stream(self.raw, len(self.xs))
        streams.open_streams[sid] = {}
        streams._start()                                          # a thread of its own, as on the device
        st.e.note_on(57, 0.9)
        b = array.array("f")
        for _ in range(12 * SR // 1024):                          # rendering at four times real time
            buf = (C.c_float * 2048)()
            st.e.render_multi(buf, 1024, 2)
            b.extend(array.array("f", bytes(buf)))
            time.sleep(1024 / SR / 4)
        self.assertEqual(st.e.stream_stats()["misses"], 0)
        self.assertEqual(max(abs(x - y) for x, y in zip(a, b)), 0.0)

    def test_pool_fixed_before_first_stream(self):
        e = Engine(SR, 256)
        self.addCleanup(e.close)
        e.stream_pool(8)
        e.stream_add(self.raw, len(self.xs), 0)
        with self.assertRaises(Exception):
            e.stream_pool(64)
        with self.assertRaises(Exception):
            e.stream_add(Path(self.tmp.name) / "missing.f32", 100, 0)


from test_screens import PrismoCase  # noqa: E402


class AppStreams(PrismoCase):
    def wav(self, d, name, seconds, stereo=False, hz=220.0):
        path = Path(d) / name
        n = int(seconds * SR)
        ch = 2 if stereo else 1
        pcm = array.array("h")
        for i in range(n):
            v = int(12000 * math.sin(2 * math.pi * hz * i / SR))
            pcm.extend([v, -v // 3] if stereo else [v])
        with wave.open(str(path), "wb") as w:
            w.setnchannels(ch), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())
        return path

    def test_decode_a_piece_at_a_time(self):
        from pocketry.audio.host.samples import decode_to_raw
        with tempfile.TemporaryDirectory() as d:
            src = self.wav(d, "st.wav", 3.0, stereo=True)
            frames, rate = decode_to_raw(src, Path(d) / "st.f32")
            self.assertEqual((frames, rate), (3 * SR, SR))
            raw = array.array("f", (Path(d) / "st.f32").read_bytes())
            self.assertEqual(len(raw), 3 * SR)
            i = SR // 7
            want = (12000 * math.sin(2 * math.pi * 220.0 * i / SR) * (1 - 1 / 3)) / 2 / 32768
            self.assertAlmostEqual(raw[i], want, places=3)          # the two sides mixed

    def test_a_cache_cut_short_is_made_again(self):
        from unittest import mock

        from pocketry.audio.host import streams
        with tempfile.TemporaryDirectory() as d:
            src = self.wav(d, "a.wav", 1.0)
            st = streams.Streams(self.audio.engine, Path(d) / "cache")
            raw, frames, rate = st.raw(src)
            raw.with_suffix(".rate").write_text("")                       # the power went as it was written
            self.assertEqual(st.raw(src), (raw, frames, rate))
            other = self.wav(d, "b.wav", 1.0)

            def full(path, out):
                Path(out).write_bytes(b"half")
                raise OSError("no space left")
            with mock.patch.object(streams, "decode_to_raw", full), self.assertRaises(OSError):
                st.raw(other)
            self.assertEqual(list((Path(d) / "cache").glob("*.part")), [])   # nothing left taking up room

    def test_long_sounds_stream_short_ones_dont(self):
        self.audio.load_plugin("pk_prismo_instruments")
        self.audio.add("drone", "dr")
        with tempfile.TemporaryDirectory() as d:
            short = self.wav(d, "short.wav", 2.0)
            long = self.wav(d, "long.wav", 12.0)
            self.prismo.drone.load_sample("dr", short, 1)
            self.assertNotIn("dr:1", self.prismo.drone.streams)
            self.assertEqual(self.prismo.drone.load_sample("dr", long, 2), 57)   # root by ear, from the start
            sid = self.prismo.drone.streams["dr:2"]
            self.assertIn(sid, self.audio.streams.open_streams)
            cache = self.audio.streams.cache_path(long)
            self.assertTrue(cache.exists())
            self.assertEqual(cache.stat().st_size, 12 * SR * 4)
            slot = self.audio.engine.slot("dr").index
            self.assertAlmostEqual(self.audio.engine.readout(slot, 11), 12.0, places=2)
            self.prismo.drone.load_sample("dr", long, 2)             # again: the old stream goes
            self.assertNotIn(sid, self.audio.streams.open_streams) if self.prismo.drone.streams["dr:2"] != sid else None
            self.assertEqual(len(self.audio.streams.open_streams), 1)
            self.prismo.drone.load_sample("dr", short, 2)            # a short one in its place: no streams left
            self.assertEqual(self.audio.streams.open_streams, {})
            self.prismo.drone.load_sample("dr", short, 3, stream=True)
            self.assertIn("dr:3", self.prismo.drone.streams)
            dumped = self.prismo.drone.dump()
            self.prismo.drone.load(dumped)                  # the project, again
            self.assertIn("dr:3", self.prismo.drone.streams)


if __name__ == "__main__":
    unittest.main()


class SamplerStreams(PrismoCase):
    """The sampler and the multisampler streaming long sounds."""

    def setUp(self):
        super().setUp()
        self.audio.backend.stop()          # render by hand: each run the same
        for lib in ("pk_sampler", "pk_multi"):
            self.audio.load_plugin(lib)
        self.tmpd = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpd.cleanup)
        self.d = Path(self.tmpd.name)

    def wav(self, name, seconds, hz):
        path = self.d / name
        pcm = array.array("h", (int(12000 * (0.5 + 0.5 * ((i // 20000) % 3) / 2) * math.sin(2 * math.pi * hz * i / SR))
                                for i in range(int(seconds * SR))))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())
        return path

    def play(self, slot, note, seconds, service=True):
        self.audio.engine.note_on(note, 0.9, slot=self.audio.engine.slot(slot).index)
        out = array.array("f")
        buf = (C.c_float * 2048)()
        for _ in range(int(seconds * SR) // 1024):
            self.audio.engine.render_multi(buf, 1024, 2)
            out.extend(array.array("f", bytes(buf)))
            if service:
                self.audio.streams.service(64)
        return out

    def test_sampler(self):
        from pocketry.audio.host.streams import StreamedSample
        long = self.wav("long.wav", 14.0, 220.0)
        self.audio.add("sampler", "s")
        self.audio.params.set("s.root", 57)
        self.audio.load_sample("s", long, stream=False)
        self.assertNotIsInstance(self.audio.samples["s"], StreamedSample)
        a = self.play("s", 57, 10)
        self.audio.engine.note_off(57, slot=self.audio.engine.slot("s").index)
        self.play("s", 57, 0.5)
        self.audio.engine.reset()
        self.audio.load_sample("s", long)                                   # long: streamed by itself
        sample = self.audio.samples["s"]
        self.assertIsInstance(sample, StreamedSample)
        self.assertEqual(sample.frames, 14 * SR)
        self.assertEqual(len(sample.peaks(32)), 32)                         # the overview reads it from disk
        b = self.play("s", 57, 10)
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-6)
        self.assertEqual(self.audio.engine.stream_stats()["misses"], 0)
        sid = self.audio._sample_streams["s"]
        self.audio.load_sample("s", self.wav("short.wav", 1.0, 330.0))      # short: in memory, the stream let go
        self.assertNotIn("s", self.audio._sample_streams)
        self.assertNotIn(sid, self.audio.streams.open_streams)

    def test_a_file_that_wont_load_leaves_the_sound_and_its_stream(self):
        from unittest import mock

        from pocketry.audio.host.native import NativeError
        self.audio.add("sampler", "s")
        self.audio.load_sample("s", self.wav("long.wav", 14.0, 220.0))
        sid = self.audio._sample_streams["s"]
        with mock.patch.object(self.audio.engine, "load_sample", side_effect=NativeError("no room")):
            with self.assertRaises(NativeError):
                self.audio.load_sample("s", self.wav("other.wav", 1.0, 330.0))
        self.assertEqual(self.audio._sample_streams.get("s"), sid)          # still the one that plays
        self.audio.load_sample("s", self.wav("short.wav", 1.0, 330.0))
        self.assertNotIn(sid, self.audio.streams.open_streams)              # and let go when it's replaced

    def test_a_moved_start_is_held_in_memory_too(self):
        self.audio.add("sampler", "s")
        self.audio.params.set("s.root", 57)
        for k in range(1, 17):                                               # pads, by default spread over the
            self.audio.params.set(f"s.p{k}_start", 0.0)                      # whole file, out of the way
            self.audio.params.set(f"s.p{k}_end", 1.0)
        self.audio.load_sample("s", self.wav("long.wav", 14.0, 220.0))
        sid = self.audio._sample_streams["s"]
        self.assertLess(len(self.audio._start_pins["s"]), 8)                 # the head, and before the end
        self.audio.params.set("s.start", 0.6)                                # well past the pinned head
        buf = (C.c_float * 8192)()
        self.audio.engine.render_multi(buf, 4096, 2)                         # the knob settles (it glides)
        before = self.audio.engine.stream_stats()["misses"]
        x = self.play("s", 57, 0.3, service=False)                           # no loader: only what's pinned
        self.assertEqual(self.audio.engine.stream_stats()["misses"], before)
        self.assertGreater(max(abs(v) for v in x), 0.05)
        self.audio.engine.note_off(57, slot=self.audio.engine.slot("s").index)
        held = set(self.audio._start_pins["s"])
        at = int(0.6 * (14 * SR - 1))
        self.assertIn(at // 16384, held)
        self.audio.params.set("s.start", 0.2)                                # moved again: the old place let go
        self.assertNotIn(at // 16384, self.audio._start_pins["s"])
        self.assertEqual(self.audio.engine.stream_unpin(sid, at, 1), 0)      # already let go
        self.assertEqual(self.audio.engine.stream_unpin(sid, 0, 1), 0)       # the file's start never is

    def test_sampler_stretch_streamed(self):
        self.audio.add("sampler", "s")
        self.audio.load_sample("s", self.wav("long.wav", 12.0, 220.0))
        self.audio.params.set("s.play", 1)                                  # STRETCH: two grains, aligned
        x = self.play("s", 64, 3)
        self.assertTrue(all(math.isfinite(v) for v in x))
        self.assertGreater(rms(x[SR:]), 0.02)

    def test_multisample(self):
        files = [self.wav(f"{n} {name}.wav", 8.0, hz) for n, (name, hz) in
                 enumerate((("C3", 130.81), ("C4", 261.63), ("C5", 523.25)))]
        self.audio.add("multi", "m")
        mem = self.audio.load_multisample("m", files)
        self.assertFalse(any(getattr(z.sample, "streamed", False) for z in mem))
        a = self.play("m", 72, 4)
        self.audio.engine.reset()
        self.audio.MULTI_STREAM_BYTES = 1 << 20                              # these three, streamed
        zones = self.audio.load_multisample("m", files)
        self.assertTrue(all(z.sample.streamed for z in zones))
        self.assertIn("m", self.audio._sample_streams)
        b = self.play("m", 72, 4)
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-6)
        self.audio.engine.reset()
        c = self.play("m", 60, 0.3, service=False)                          # every zone's start is in memory
        self.assertGreater(rms(c), 0.01)
        dumped = self.audio._dump_multisamples()
        self.audio._load_multisamples(dumped)                               # the project: streamed again
        self.assertIn("m", self.audio._sample_streams)
        self.assertEqual(len(self.audio.streams.open_streams), 1)
