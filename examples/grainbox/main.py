"""GrainBox -- the pocketry example instrument.

A granular player and a small synth into a filter, delay and reverb. Play it
from the KEYS page (hold A, on a desktop the X key) or a MIDI keyboard.
Run it on a desktop with:  python3 examples/grainbox/main.py
"""
import math
import struct
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

from pocketry.audio import Audio, NotePads, ParamPages, SampleView, envelope_page, lfo_page  # noqa: E402
from pocketry.core import App  # noqa: E402


def make_demo_sample(path: Path, sr: int = 32000, seconds: float = 6.0) -> None:
    """Synthesise a slowly evolving chord so the app makes sound out of the box."""
    notes = [110.0, 164.81, 220.0, 277.18, 329.63]
    frames = []
    for i in range(int(sr * seconds)):
        t = i / sr
        env = math.sin(math.pi * t / seconds) ** 2
        v = sum(math.sin(2 * math.pi * f * t + 0.6 * math.sin(2 * math.pi * (0.11 + 0.07 * k) * t)) / (k + 1.5)
                for k, f in enumerate(notes))
        frames.append(struct.pack("<h", int(max(-1.0, min(1.0, v * 0.45 * env)) * 32000)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(frames))


def main() -> None:
    demo = HERE / "samples" / "DEMO CHORD.wav"
    if not demo.exists():
        make_demo_sample(demo)

    app = App("GrainBox", HERE)
    audio = Audio(app)
    audio.load_plugin("pk_std")
    for module in ("grain", "osc", "filter", "delay", "reverb"):  # processed in this order
        audio.add(module)
    audio.load_sample("grain", demo)
    audio.add_lfo(target="filter.cutoff", shape="SINE", rate=0.25)  # raise DEPTH on the LFO page

    pages = [
        ("GRAIN", ["grain.position", "grain.scan", "grain.size", "grain.density",
                   "grain.pitch", "grain.spray", "grain.spread", "grain.level"]),
        ("SYNTH", ["osc.level", "osc.shape", "osc.detune", "filter.cutoff", "filter.reso", "filter.mode"]),
        envelope_page("osc"),
        lfo_page("lfo1", "LFO"),
        ("KEYS", NotePads([48, 50, 52, 55, 57, 60, 62, 64, 67, 69, 72, 74]), "A play"),
        ("MORE", ["grain.gate", "grain.reverse", "osc.drone", "osc.freq"]),
        ("SPACE", ["delay.time", "delay.feedback", "delay.tone", "delay.mix",
                   "reverb.size", "reverb.damp", "reverb.mix", "delay.pingpong"], "knobs"),
    ]
    app.run(ParamPages(pages, view=SampleView("grain")))


if __name__ == "__main__":
    main()
