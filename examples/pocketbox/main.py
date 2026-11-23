"""Pocketbox -- two engines and a step sequencer.

An FM bass and a plucked-string lead, each with its own track, into a
delay and a reverb. The SEQ page edits the armed track (L2/R2 switches);
START plays. With SELECT (record) on, notes from the KEYS page or a MIDI
keyboard go into the armed track, and moving a knob locks that value into
the step being heard.

    python3 examples/pocketbox/main.py                  # play it
    python3 examples/pocketbox/main.py --render out.wav # hear the pattern without a screen
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

from pocketry.audio import Audio, NotePads, ParamPages, envelope_page, lfo_page  # noqa: E402
from pocketry.core import App  # noqa: E402
from pocketry.music import Music, sequencer_page, tempo_page  # noqa: E402

CHAIN = ("fm", "string", "delay", "reverb")
SOUND = {
    "fm.topology": 0, "fm.frequency": 1.0, "fm.amount": 0.45, "fm.fade": 300.0, "fm.feedback": 0.35,
    "fm.detune": 0.0, "fm.level": 0.9, "fm.env_attack": 1.0, "fm.env_decay": 400.0, "fm.env_sustain": 0.5,
    "fm.env_release": 60.0,
    "string.tension": 0.6, "string.decay": 2.5, "string.impulse": 0.55, "string.detune": 8.0, "string.damp": 400.0,
    "string.level": 0.6,
    "delay.time": 375.0, "delay.feedback": 0.35, "delay.mix": 0.2, "reverb.mix": 0.22, "reverb.size": 0.6,
}


def build(engine, params):
    for lib in ("pk_std", "pk_fm", "pk_string"):
        engine.load_plugin(lib)
    for module in CHAIN:
        params.register_slot(engine.add(module))
    for pid, value in SOUND.items():
        params.set(pid, value)


def write_pattern(seq):
    """A one-bar groove: bass on the FM, an answering line on the string."""
    seq.swing = 58.0
    bass = seq.track("bass")
    for i, n in {0: 36, 3: 36, 6: 43, 8: 34, 10: 46, 11: 34, 14: 41}.items():
        bass.set(i, n, velocity=0.95 if i % 4 == 0 else 0.75, gate=0.6)
    bass.steps[6].locks = {"fm.amount": 0.8}        # two brighter notes: parameter locks
    bass.steps[14].locks = {"fm.amount": 0.75, "fm.feedback": 0.7}
    lead = seq.track("lead")
    for i, n in {2: 67, 5: 70, 7: 72, 10: 74, 13: 70, 15: 65}.items():
        lead.set(i, n, velocity=0.7, gate=0.4, chance=0.85 if i in (13, 15) else 1.0)
    lead.set(0, [55, 62, 67], velocity=0.5, gate=1.0)  # a chord on the one


def tracks(seq_or_music):
    seq_or_music.add_track("bass", slot="fm", note=36)
    seq_or_music.add_track("lead", slot="string", note=67)


def render_demo(path: Path, seconds: float = 16.0, sample_rate: int = 48000) -> None:
    from pocketry.audio.native import Engine
    from pocketry.audio.params import ParamStore
    from pocketry.music import Sequencer, render_wav

    engine = Engine(sample_rate, 1024)
    params = ParamStore(engine)
    build(engine, params)
    seq = Sequencer(engine, params, seed=7)
    seq.transport.bpm = 104.0
    tracks(seq)
    write_pattern(seq)
    render_wav(engine, seq, path, seconds)
    engine.close()


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--render":
        render_demo(Path(sys.argv[2]))
        print(f"wrote {sys.argv[2]}")
        return
    app = App("Pocketbox", HERE)
    audio = Audio(app)
    build(audio.engine, audio.params)
    music = Music(app, bpm=104.0)
    tracks(music)
    write_pattern(music.sequencer)
    audio.add_lfo(target="string.tension", shape="DRIFT", rate=0.3)
    pages = [
        sequencer_page(),
        tempo_page(),
        ("BASS", ["fm.amount", "fm.frequency", "fm.feedback", "fm.fade"], "knobs"),
        ("LEAD", ["string.tension", "string.decay", "string.impulse", "string.detune"], "knobs"),
        envelope_page("fm", "B.ENV"),
        ("FX", ["delay.time", "delay.feedback", "delay.mix", "reverb.mix"], "knobs"),
        lfo_page("lfo1", "LFO"),
        ("KEYS", NotePads([36, 38, 41, 43, 46, 48, 55, 58, 60, 62, 65, 67]), "A play"),
    ]
    app.run(ParamPages(pages))


if __name__ == "__main__":
    main()
