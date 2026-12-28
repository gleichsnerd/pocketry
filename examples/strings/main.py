"""Strings -- a plucked-string instrument, and a test of the note path.

Laid out like a four-part synth: the `string` engine (TENSION, DECAY,
DETUNE, IMPULSE), its envelope, effects, and an LFO that can move any
control or the pitch. Play it from the KEYS page or a MIDI keyboard.

    python3 examples/strings/main.py                  # play it
    python3 examples/strings/main.py --render out.wav # hear a demo without a screen
"""
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

import pygame  # noqa: E402

from pocketry.audio import Audio, EnvelopeView, LfoView, NotePads, ParamKnob, ParamPages, use_audio  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.core.ui import Column, Draw, Grid, component, use_app, use_ref, use_theme  # noqa: E402

KNOB_HINTS = "A+d-pad adjust   X reset   SELECT learn"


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

CHAIN = ("string", "delay", "reverb")
DEFAULTS = {"delay.mix": 0.18, "delay.time": 380.0, "delay.feedback": 0.35, "reverb.mix": 0.3}


def pages():
    return [
        ("STRING", ["string.tension", "string.decay", "string.detune", "string.impulse"], "knobs"),
        envelope_page("string"),
        ("FX", ["delay.time", "delay.feedback", "delay.mix", "delay.pingpong",
                "reverb.size", "reverb.mix", "string.damp", "string.level"], "knobs"),
        lfo_page("lfo1", "LFO"),
        ("KEYS", NotePads([48, 50, 52, 55, 57, 60, 62, 64, 67, 69, 72, 74]), "A play"),
    ]


@component
def StringView(height: int = 96):
    """The engine's picture: a string between two bridges that shakes with
    the output level. TENSION stiffens its overtones, IMPULSE moves the
    pluck point (the dot) and brightens the shape, DETUNE adds a second
    string drifting against the first. Repaints only while there is sound
    or a control moves."""
    app, audio, t = use_app(), use_audio(), use_theme()
    params = audio.params
    held = use_ref(lambda: [0.0, -1])  # smoothed level, frame it was read

    def level() -> float:
        if held.current[1] != app.frame_no:
            held.current[0] = max(max(audio.engine.peaks()), held.current[0] * 0.92)
            held.current[1] = app.frame_no
        return held.current[0]

    def controls():
        return tuple(round(params[f"string.{n}"].value, 2) for n in ("tension", "impulse", "detune"))

    def watch():
        live = level() > 0.003
        return (app.frame_no if live else -1,) + controls()

    def shape(u: float, time: float, tension: float, impulse: float) -> float:
        pos = 0.5 - 0.38 * impulse          # where the string was plucked
        tilt = 2.2 - 1.4 * impulse          # how fast the overtones fall away
        stiff = 0.004 * tension * tension
        total = norm = 0.0
        for k in range(1, 7):
            w = math.sin(k * math.pi * pos) / k ** tilt
            total += w * math.sin(k * math.pi * u) * math.cos(2 * math.pi * time * k * math.sqrt(1 + stiff * k * k))
            norm += abs(w)
        return total / norm if norm else 0.0

    def painter(surf, rect, states) -> None:
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        tension, impulse, detune = controls()
        amp = min(1.0, level() * 2.5) * rect.height * 0.38
        x0, x1, mid = rect.left + 18, rect.right - 18, rect.centery
        time = app.frame_no / 60.0 * 2.5
        strings = [(t.color("accent"), 1.0)]
        if detune > 0.5:
            strings.insert(0, (t.color("accent_alt"), 1.0 + detune / 60.0))
        for color, drift in strings:
            pts = [(x0 + (x1 - x0) * i / 80, mid - amp * shape(i / 80, time * drift, tension, impulse))
                   for i in range(81)]
            pygame.draw.lines(surf, color, False, pts, 2)
        for x in (x0, x1):                   # the bridges
            pygame.draw.rect(surf, t.color("muted"), (x - 2, mid - 10, 4, 20), border_radius=1)
        px = x0 + (x1 - x0) * (0.5 - 0.38 * impulse)
        pygame.draw.circle(surf, t.color("muted"), (int(px), mid + 14), 3)  # the pluck point

    return Draw(painter, watch=watch, height=height)


def build(engine, params):
    """The instrument, on any engine: the app's, or an offline one."""
    engine.load_plugin("pk_fx")
    engine.load_plugin("pk_prismo_instruments")
    for module in CHAIN:
        params.register_slot(engine.add(module)) if params else engine.add(module)


def render_demo(path: Path, sample_rate: int = 48000) -> None:
    """Four short phrases that walk the controls, rendered faster than real time."""
    from pocketry.audio.host.device import render_wav
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore

    engine = Engine(sample_rate, 1024)
    params = ParamStore(engine)
    build(engine, params)
    lfo = params.register_lfo()
    params.set(f"{lfo}.rate", 5.0)
    params.set_lfo_target(lfo, "string.pitch")
    for pid, value in DEFAULTS.items():
        params.set(pid, value)
    beat = sample_rate // 4  # an eighth note at 120 BPM
    phrases = [
        # (controls, [(beat, note, velocity, length in beats)], seconds)
        ({"tension": 0.15, "impulse": 0.15, "decay": 2.5, "detune": 4},       # soft and round
         [(i, n, 0.8, 2) for i, n in enumerate([48, 55, 60, 64, 67, 64, 60, 55])], 4.5),
        ({"tension": 0.55, "impulse": 0.6, "decay": 3.0, "detune": 8},        # a strummed chord, then another
         [(i * 0.08, n, 0.9, 6) for i, n in enumerate([43, 50, 55, 59, 62, 67])]
         + [(8 + i * 0.08, n, 0.9, 6) for i, n in enumerate([45, 52, 57, 60, 64, 69])], 5.0),
        ({"tension": 1.0, "impulse": 0.9, "decay": 7.0, "detune": 3},         # taut and metallic
         [(i * 1.5, n, 0.85, 5) for i, n in enumerate([72, 79, 76, 84, 83, 79, 74])], 5.5),
        ({"tension": 0.4, "impulse": 0.35, "decay": 12.0, "detune": 35, "damp": 900},  # wide and held
         [(i * 0.12, n, 0.7, 10) for i, n in enumerate([41, 48, 57, 60, 64])], 5.5),
        ({"tension": 0.3, "impulse": 0.1, "decay": 20.0, "detune": 10, "damp": 600,     # bowed: a slow
          "env_attack": 450.0, "env_release": 700.0, "lfo1.depth": 0.012},              # swell, vibrato
         [(0, 55, 0.8, 7), (8, 62, 0.8, 7), (16, 59, 0.8, 7), (24, 67, 0.8, 9)], 8.5),
    ]
    with_parts = []
    import tempfile
    import wave
    with tempfile.TemporaryDirectory() as tmp:
        for k, (controls, notes, seconds) in enumerate(phrases):
            for name, value in controls.items():
                params.set(name if "." in name else f"string.{name}", value)
            start = engine.frames + 2048
            for at, note, vel, length in notes:
                engine.note_on(note, vel, when=start + int(at * beat))
                engine.note_off(note, when=start + int((at + length) * beat))
            part = Path(tmp) / f"{k}.wav"
            render_wav(engine, part, seconds)
            with wave.open(str(part)) as w:
                with_parts.append(w.readframes(w.getnframes()))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(with_parts))
    engine.close()


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--render":
        render_demo(Path(sys.argv[2]))
        print(f"wrote {sys.argv[2]}")
        return
    app = App("Strings", HERE)
    audio = Audio(app)
    build(audio.engine, audio.params)
    for pid, value in DEFAULTS.items():
        audio.params.set(pid, value)
    audio.add_lfo(target="string.tension", shape="DRIFT", rate=0.4)  # raise DEPTH on the LFO page
    app.run(ParamPages(pages(), view=StringView()))


if __name__ == "__main__":
    main()
