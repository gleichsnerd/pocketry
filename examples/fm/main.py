"""FM -- a four-operator FM instrument.

Laid out like a four-part synth: the `fm` engine (AMOUNT, FREQUENCY,
TOPOLOGY, DETUNE), its envelope, effects, and an LFO. The picture shows how
the four operators are wired: modulators on the left push the carriers
you hear; lines thicken with AMOUNT.

    python3 examples/fm/main.py                  # play it
    python3 examples/fm/main.py --render out.wav # hear a demo without a screen
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

import pygame  # noqa: E402

from pocketry.audio import Audio, EnvelopeView, LfoView, NotePads, ParamKnob, ParamPages, use_audio  # noqa: E402
from pocketry.core import App, paint  # noqa: E402
from pocketry.core.ui import Column, Draw, Grid, component, use_theme  # noqa: E402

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

CHAIN = ("fm", "delay", "reverb")
DEFAULTS = {"delay.mix": 0.15, "delay.time": 330.0, "delay.feedback": 0.3, "reverb.mix": 0.25}

# Where each operator sits, as (column, lane), and who modulates whom, for
# each topology in fm.c (prismo-instruments/src). Lanes: 0 top, 1 middle, 2 bottom. Carriers are
# the operators that also connect to the output on the right.
LAYOUT = {
    "STACK": ({4: (0, 1), 3: (1, 1), 2: (2, 1), 1: (3, 1)}, [(4, 3), (3, 2), (2, 1)], [1], [4]),
    "TWIN": ({4: (0, 0), 3: (1, 0), 2: (0, 2), 1: (1, 2)}, [(4, 3), (2, 1)], [3, 1], [4]),
    "FAN": ({4: (0, 0), 3: (0, 1), 2: (0, 2), 1: (1, 1)}, [(4, 1), (3, 1), (2, 1)], [1], [4]),
    "BRANCH": ({4: (0, 1), 3: (1, 1), 2: (2, 0), 1: (2, 2)}, [(4, 3), (3, 2), (3, 1)], [2, 1], [4]),
    "ORGAN": ({1: (0, 1), 2: (1, 1), 3: (2, 1), 4: (3, 1)}, [], [1, 2, 3, 4], []),
    "LOOP": ({4: (0, 0), 3: (1, 0), 2: (0, 2), 1: (1, 2)}, [(4, 3), (2, 1)], [3, 1], [4, 2]),
}


@component
def TopologyView(height: int = 96):
    """How the operators are wired. Repaints only when the wiring, the ratio
    or AMOUNT changes."""
    audio, t = use_audio(), use_theme()
    params = audio.params

    def watch():
        return (params["fm.topology"].text(), round(params["fm.frequency"].value, 2),
                round(params["fm.amount"].value, 2), round(params["fm.feedback"].value, 2))

    def painter(surf, rect, states) -> None:
        name, ratio, amount, feedback = watch()
        pygame.draw.rect(surf, t.color("surface"), rect, border_radius=t.radius("lg"))
        place, links, carriers, loops = LAYOUT[name]
        cols = max(c for c, _ in place.values()) + 1
        out_x = rect.right - 22
        box_w, box_h = 40, 22
        span = out_x - rect.left - 30
        pos = {op: (rect.left + 20 + span * (c + 0.5) / cols, rect.top + rect.height * (0.22 + 0.28 * lane))
               for op, (c, lane) in place.items()}
        width = 1 + round(4 * amount)
        for src, dst in links:
            pygame.draw.line(surf, t.color("accent_alt"), pos[src], pos[dst], width)
        for op in carriers:
            x, y = pos[op]
            pygame.draw.line(surf, t.color("accent"), (x, y), (out_x, y), 2)
        pygame.draw.line(surf, t.color("accent"), (out_x, rect.top + 14), (out_x, rect.bottom - 14), 3)
        for op in loops:  # feedback: a ring above the box
            x, y = pos[op]
            pygame.draw.circle(surf, t.color("accent_alt"), (round(x), round(y - box_h / 2 - 5)), 6,
                               1 + round(2 * feedback))
        for op, (x, y) in pos.items():
            box = pygame.Rect(0, 0, box_w, box_h)
            box.center = (round(x), round(y))
            carrier = op in carriers
            pygame.draw.rect(surf, t.color("accent" if carrier else "track"), box, border_radius=t.radius("md"))
            paint.label(surf, str(op), box, "sm", "on_accent" if carrier else "text", align="center")
        paint.label(surf, f"{name}  x{ratio:g}", (rect.left + 10, rect.bottom - 20, 160, 16), "xs", "muted")

    return Draw(painter, watch=watch, height=height)


def pages():
    return [
        ("FM", ["fm.amount", "fm.frequency", "fm.topology", "fm.detune"], "knobs"),
        envelope_page("fm"),
        ("FX", ["fm.feedback", "fm.fade", "fm.level", "delay.time",
                "delay.feedback", "delay.mix", "reverb.size", "reverb.mix"], "knobs"),
        lfo_page("lfo1", "LFO"),
        ("KEYS", NotePads([48, 50, 52, 55, 57, 60, 62, 64, 67, 69, 72, 74]), "A play"),
    ]


def build(engine, params):
    engine.load_plugin("pk_fx")
    engine.load_plugin("pk_prismo_instruments")
    for module in CHAIN:
        params.register_slot(engine.add(module))


def render_demo(path: Path, sample_rate: int = 48000) -> None:
    """Five short phrases, one sound each, rendered faster than real time."""
    import tempfile
    import wave

    from pocketry.audio.host.device import render_wav
    from pocketry.audio.host.native import Engine
    from pocketry.audio.host.params import ParamStore

    engine = Engine(sample_rate, 1024)
    params = ParamStore(engine)
    build(engine, params)
    lfo = params.register_lfo()
    for pid, value in DEFAULTS.items():
        params.set(pid, value)
    beat = sample_rate // 4
    env = ("env_attack", "env_decay", "env_sustain", "env_release")
    phrases = [
        # electric piano: bright attack that fades, ratio 1
        ({"topology": 1, "frequency": 1.0, "amount": 0.55, "fade": 700, "detune": 3, "feedback": 0.1,
          **dict(zip(env, (2, 1500, 0.5, 400)))},
         [(0, 57, 0.8, 3), (0, 64, 0.7, 3), (0, 67, 0.7, 3), (4, 55, 0.8, 3), (4, 62, 0.7, 3), (4, 65, 0.7, 3),
          (8, 53, 0.9, 6), (8, 60, 0.8, 6), (8, 64, 0.8, 6)], 4.5, None),
        # bells: an off ratio, long ring
        ({"topology": 0, "frequency": 3.5, "amount": 0.7, "fade": 2500, "detune": 6, "feedback": 0.0,
          **dict(zip(env, (1, 3000, 0.0, 2500)))},
         [(i * 1.5, n, 0.8, 1) for i, n in enumerate([84, 79, 76, 72, 79, 88])], 5.0, None),
        # bass: a stack with feedback, short
        ({"topology": 0, "frequency": 1.0, "amount": 0.6, "fade": 250, "detune": 0, "feedback": 0.6,
          **dict(zip(env, (1, 300, 0.4, 80)))},
         [(i, n, 0.9, 0.7) for i, n in enumerate([36, 36, 48, 36, 43, 36, 46, 48] * 2)], 4.5, None),
        # organ, with a slow LFO on the partials
        ({"topology": 4, "frequency": 2.0, "amount": 0.8, "detune": 2,
          **dict(zip(env, (8, 100, 1.0, 120)))},
         [(0, 48, 0.8, 8), (0, 55, 0.8, 8), (0, 64, 0.8, 8), (8, 50, 0.8, 7), (8, 57, 0.8, 7), (8, 65, 0.8, 7)],
         4.5, ("fm.amount", 0.3, 0.5)),
        # a slow pad on a fan, with vibrato
        ({"topology": 2, "frequency": 2.0, "amount": 0.45, "fade": 20000, "detune": 14, "feedback": 0.2,
          **dict(zip(env, (600, 1000, 0.8, 1500)))},
         [(0, 45, 0.7, 14), (0, 52, 0.7, 14), (0, 60, 0.7, 14), (0, 64, 0.7, 14)], 6.0, ("fm.pitch", 5.0, 0.01)),
    ]
    parts = []
    with tempfile.TemporaryDirectory() as tmp:
        for k, (controls, notes, seconds, mod) in enumerate(phrases):
            for name, value in controls.items():
                params.set(f"fm.{name}", value)
            if mod:
                params.set_lfo_target(lfo, mod[0])
                params.set(f"{lfo}.rate", mod[1])
                params.set(f"{lfo}.depth", mod[2])
            else:
                params.set(f"{lfo}.depth", 0.0)
            start = engine.frames + 2048
            for at, note, vel, length in notes:
                engine.note_on(note, vel, when=start + int(at * beat))
                engine.note_off(note, when=start + int((at + length) * beat))
            part = Path(tmp) / f"{k}.wav"
            render_wav(engine, part, seconds)
            with wave.open(str(part)) as w:
                parts.append(w.readframes(w.getnframes()))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(parts))
    engine.close()


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--render":
        render_demo(Path(sys.argv[2]))
        print(f"wrote {sys.argv[2]}")
        return
    app = App("FM", HERE)
    audio = Audio(app)
    build(audio.engine, audio.params)
    for pid, value in DEFAULTS.items():
        audio.params.set(pid, value)
    audio.add_lfo(target="fm.amount", shape="TRI", rate=0.3)  # raise DEPTH on the LFO page
    app.run(ParamPages(pages(), view=TopologyView()))


if __name__ == "__main__":
    main()
