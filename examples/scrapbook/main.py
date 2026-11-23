"""Scrapbook -- a sampling sketchpad, and the pocketry example for the sampler.

Catch a sound (MENU > Sample input with an interface, or any file from the
sample library) and it is cut at its hits onto sixteen pads straight away.
Play them on PADS, shape the one you last hit on PAD, and play the same
sound up and down the keys on KEYS, from wherever its START is, looping.

Two sampler slots share the sound: "pads" in KIT mode and "keys" in KEYS
mode. MENU > "Re-cut the pads" chops again after you load something new.

    python3 examples/scrapbook/main.py
    PK_INPUTS=1 python3 examples/scrapbook/main.py
    python3 examples/scrapbook/main.py --render demo.wav
"""
import math
import os
import random
import struct
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

from pocketry.audio import (Audio, EnvelopeView, KitPads, NotePads, PadKnobs, ParamKnob, ParamPages,  # noqa: E402
                            SamplerView)
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import Column, Grid  # noqa: E402

DEMO = "FOUND.wav"
SR = 32000
HITS = 8           # the demo's hits come first ...
HUM_FROM = 0.62    # ... and a sustained hum fills the rest, for the keys


def make_demo_sample(path: Path, seconds: float = 5.0) -> None:
    """Things knocked about a room, then a hum: something to cut up."""
    rng = random.Random(11)
    n = int(SR * seconds)
    out = [0.0] * n

    def add(at, length, fn):
        start = int(at * SR)
        for i in range(min(int(length * SR), n - start)):
            out[start + i] += fn(i / SR)

    sounds = [
        (0.35, lambda t: 0.9 * math.exp(-t * 18) * math.sin(2 * math.pi * (55 + 90 * math.exp(-t * 30)) * t)),
        (0.12, lambda t: 0.6 * math.exp(-t * 60) * rng.uniform(-1, 1)),
        (0.30, lambda t: 0.5 * math.exp(-t * 9) * (math.sin(2 * math.pi * 523 * t) + 0.6 * math.sin(2 * math.pi * 1307 * t))),
        (0.20, lambda t: 0.45 * math.exp(-t * 25) * rng.uniform(-1, 1) * (0.5 + 0.5 * math.sin(2 * math.pi * 40 * t))),
        (0.25, lambda t: 0.8 * math.exp(-t * 22) * math.sin(2 * math.pi * (140 + 60 * math.exp(-t * 40)) * t)),
        (0.10, lambda t: 0.7 * math.exp(-t * 90) * math.sin(2 * math.pi * 2200 * t + rng.uniform(-0.3, 0.3))),
        (0.35, lambda t: 0.5 * math.exp(-t * 6) * math.sin(2 * math.pi * 392 * t) * math.cos(2 * math.pi * 3 * t)),
        (0.25, lambda t: 0.6 * math.exp(-t * 30) * (rng.uniform(-1, 1) + math.sin(2 * math.pi * 180 * t))),
    ]
    span = HUM_FROM * seconds / HITS
    for i, (length, fn) in enumerate(sounds):
        add(i * span + 0.02, length, fn)
    hum_start = HUM_FROM * seconds
    add(hum_start, seconds - hum_start, lambda t: 0.3 * min(1.0, t / 0.01) * min(1.0, (seconds - hum_start - t) / 0.2) * (
        math.sin(2 * math.pi * 130.81 * t) + 0.5 * math.sin(2 * math.pi * 196.0 * t + 0.3 * math.sin(2 * math.pi * 0.7 * t))
        + 0.25 * math.sin(2 * math.pi * 261.6 * t)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32000)) for v in out))


def setup(audio, sample_path) -> None:
    """The instrument: two samplers on one sound, into a little room."""
    audio.load_plugin("pk_sampler")  # named plainly, so the packager ships just these two
    audio.load_plugin("pk_fx")
    audio.add("sampler", "pads")
    audio.add("sampler", "keys")
    audio.add("delay")
    audio.add("reverb")
    audio.note_slot = "keys"  # keyboards and the KEYS page play the keys; pads play themselves
    p = audio.params
    for pid, v in {"pads.oneshot": 1, "pads.mode": 1, "keys.start": HUM_FROM, "keys.loop": 1,
                   "keys.loop_start": 0.3, "keys.xfade": 60.0, "keys.root": 60, "keys.env_attack": 15.0,
                   "keys.env_release": 400.0, "delay.mix": 0.18, "delay.feedback": 0.35, "reverb.mix": 0.22,
                   "reverb.size": 0.6}.items():
        p.set(pid, v)
    use_sound(audio, sample_path)


def use_sound(audio, path) -> int:
    """Load a sound into both samplers and cut it at its hits."""
    audio.load_sample("pads", path)
    audio.load_sample("keys", path)
    return audio.chop("pads", 16, "transients")


def main() -> None:
    demo = HERE / "samples" / DEMO
    if not demo.exists():
        make_demo_sample(demo)
    if len(sys.argv) == 3 and sys.argv[1] == "--render":
        render_demo(demo, Path(sys.argv[2]))
        print(f"wrote {sys.argv[2]}")
        return

    app = App("Scrapbook", HERE)
    audio = Audio(app, inputs=int(os.environ.get("PK_INPUTS", "0")))
    setup(audio, demo)

    def recut():
        n = audio.chop("pads", 16, "transients")
        app.toast(f"{n} pads")
        return True

    def share():
        sample = audio.samples.get("pads")
        if sample:
            audio.load_sample("keys", sample.path)
            app.toast("KEYS plays the pads' sound")
        return True

    app.add_menu(lambda: [("Re-cut the pads", recut), ("Give KEYS the pads' sound", share)])

    pages = [
        ("PADS", Column(SamplerView("pads"), KitPads("pads"), gap="sm", flex=1), "A play   d-pad move"),
        ("PAD", Column(SamplerView("pads"), PadKnobs("pads"), gap="sm", flex=1), "A+d-pad adjust   X reset"),
        ("KEYS", Column(SamplerView("keys"), NotePads([48, 51, 53, 55, 58, 60, 63, 65, 67, 70, 72, 75]),
                        gap="sm", flex=1), "A play"),
        ("SOUND", ["keys.start", "keys.end", "keys.loop", "keys.loop_start",
                   "keys.xfade", "keys.tune", "keys.fine", "keys.reverse"]),
        ("SHAPE", Column(EnvelopeView("keys"), Grid(*[ParamKnob(f"keys.env_{n}", key=n) for n in
                                                      ("attack", "decay", "sustain", "release")], cols=4),
                         gap="sm", flex=1), "A+d-pad adjust   X reset"),
        ("ROOM", ["pads.level", "keys.level", "pads.tune", "pads.velocity",
                  "delay.time", "delay.feedback", "delay.mix", "reverb.mix"], "knobs"),
    ]
    app.run(ParamPages(pages))


def render_demo(sample_path: Path, out: Path, sample_rate: int = 48000) -> None:
    """A short tour without a screen: the pads in a pattern, then the keys."""
    import ctypes as C

    from pocketry.audio import Engine, ParamStore

    class Offline:  # the parts of Audio that setup() uses, over a bare engine
        def __init__(self):
            self.engine = Engine(sample_rate, 1024)
            self.params = ParamStore(self.engine)
            self.samples = {}
            self.note_slot = None
            self.load_plugin = self.engine.load_plugin

        def add(self, module, key=None, channel=0):
            self.params.register_slot(self.engine.add(module, key, channel))

        def load_sample(self, key, path):
            from pocketry.audio.host.samples import load_sample
            s = load_sample(path)
            self.engine.load_sample(self.engine.slot(key).index, s.data, s.frames, s.sample_rate)
            self.samples[key] = s

        def chop(self, key, count, how):
            from pocketry.audio.host.kit import chop, pad_id
            regions = chop(self.samples[key], count, how)
            for i, (a, b) in enumerate(regions + [(1.0, 1.0)] * (16 - len(regions))):
                self.params.set(pad_id(key, i, "start"), a)
                self.params.set(pad_id(key, i, "end"), b)
            return len(regions)

    audio = Offline()
    setup(audio, sample_path)
    e = audio.engine
    pads, keys = e.slot("pads").index, e.slot("keys").index
    step = int(sample_rate * 60 / 100 / 4)  # sixteenths at 100 BPM
    pattern = [0, None, 4, 1, 2, None, 0, 5, 0, 3, 4, None, 2, 6, 1, 7]
    events = []
    for bar in range(2):
        for i, pad in enumerate(pattern):
            if pad is not None:
                events.append(((bar * 16 + i) * step, "on", pads, 36 + pad))
    for i, note in enumerate([60, 63, 67, 70]):
        at = 32 * step + i * 4 * step
        events += [(at, "on", keys, note), (at + 3 * step, "off", keys, note)]
    for at, kind, slot, note in events:
        if kind == "on":
            e.note_on(note, 0.9, slot=slot, when=at + 1024)
        else:
            e.note_off(note, slot=slot, when=at + 1024)
    total = 52 * step
    buf = (C.c_int16 * (2 * 1024))()
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        done = 0
        while done < total:
            n = min(1024, total - done)
            e.render_s16(buf, n)
            w.writeframesraw(bytes(buf)[: n * 4])
            done += n
    e.close()


if __name__ == "__main__":
    main()
