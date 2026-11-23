"""Drift -- a slow texture machine, and the pocketry example for samples.

Give it a sound (a recording from the input, or anything in the sample
library) and it turns it into a bed that keeps moving: the grain engine
reads the sound in small overlapping pieces while an LFO wanders the read
position, so it never quite repeats. It plays on its own; keys and a MIDI
keyboard re-pitch the cloud (turn GATE on to play it as notes instead).

    python3 examples/drift/main.py
    PK_INPUTS=1 python3 examples/drift/main.py     # MENU > Sample input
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

from pocketry.audio import Audio, EnvelopeView, LfoView, NotePads, ParamKnob, ParamPages, SampleView  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import Column, Grid  # noqa: E402

KNOB_HINTS = "A+d-pad adjust   X reset   SELECT learn"
DEMO = "SHORE.wav"


def envelope_page(slot: str, title: str = "ENV"):
    """The engine's envelope: its curve over its four knobs."""
    ids = [f"{slot}.env_{n}" for n in ("attack", "decay", "sustain", "release")]
    body = Column(EnvelopeView(slot), Grid(*[ParamKnob(p, key=p) for p in ids], cols=4), gap="sm", flex=1)
    return (title, body, KNOB_HINTS)


def lfo_page(key: str, title: str = "LFO"):
    """One LFO: its shape over its six knobs (SYNC locks RATE to the tempo)."""
    ids = [f"{key}.{n}" for n in ("shape", "rate", "sync", "depth", "target", "retrig")]
    body = Column(LfoView(key), Grid(*[ParamKnob(p, key=p) for p in ids], cols=6), gap="sm", flex=1)
    return (title, body, KNOB_HINTS)


def make_demo_sample(path: Path, sr: int = 32000, seconds: float = 8.0) -> None:
    """Synthesise something to drift through: waves of filtered noise with
    a low open fifth under them, so the app makes sound out of the box."""
    rng = random.Random(3)
    lp = 0.0
    out = []
    for i in range(int(sr * seconds)):
        t = i / sr
        swell = 0.5 - 0.5 * math.cos(2 * math.pi * t / 4.0)        # a wave every four seconds
        lp += (rng.uniform(-1, 1) - lp) * (0.02 + 0.2 * swell)      # brighter as it breaks
        tone = 0.35 * math.sin(2 * math.pi * 73.4 * t) + 0.25 * math.sin(2 * math.pi * 110.0 * t)
        fade = min(1.0, t / 0.5, (seconds - t) / 0.5)
        v = (2.2 * lp * swell + tone * (0.6 + 0.4 * swell)) * 0.45 * fade
        out.append(struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32000)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(out))


def main() -> None:
    demo = HERE / "samples" / DEMO
    if not demo.exists():
        make_demo_sample(demo)

    app = App("Drift", HERE)
    audio = Audio(app, inputs=int(os.environ.get("PK_INPUTS", "0")))  # 1 or 2: MENU > Sample input
    audio.load_plugin("pk_grain")
    audio.load_plugin("pk_fx")
    for module in ("grain", "filter", "delay", "reverb"):  # processed in this order
        audio.add(module)
    if "grain" not in audio.samples:  # a reopened project brings its own sound
        audio.load_sample("grain", demo)
    for pid, value in {"grain.size": 180.0, "grain.density": 14.0, "grain.scan": 0.0, "grain.spray": 0.3,
                       "grain.spread": 0.8, "filter.cutoff": 2400.0, "delay.mix": 0.25, "delay.feedback": 0.5,
                       "reverb.size": 0.9, "reverb.mix": 0.45}.items():
        audio.params.set(pid, value)
    audio.add_lfo(target="grain.position", shape="DRIFT", rate=0.07, depth=0.35)   # the drift itself
    audio.add_lfo(target="filter.cutoff", shape="SINE", rate=0.03, depth=0.15)

    pages = [
        ("SOUND", ["grain.position", "grain.size", "grain.density", "grain.spray",
                   "grain.pitch", "grain.spread", "grain.scan", "grain.level"]),
        lfo_page("lfo1", "DRIFT"),
        ("TONE", ["filter.cutoff", "filter.reso", "filter.mode", "grain.reverse"]),
        lfo_page("lfo2", "SWAY"),
        ("SPACE", ["delay.time", "delay.feedback", "delay.tone", "delay.mix",
                   "reverb.size", "reverb.damp", "reverb.mix", "delay.pingpong"], "knobs"),
        ("PLAY", NotePads([43, 48, 50, 55, 57, 60, 62, 64, 67, 69, 72, 74]), "A play"),
        envelope_page("grain", "GATE ENV"),
        ("MORE", ["grain.gate"]),
    ]
    app.run(ParamPages(pages, view=SampleView("grain")))


if __name__ == "__main__":
    main()
