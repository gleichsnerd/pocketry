"""PunchPads(): the punch-in effects as pads to hold.

    hold A on a pad    that effect, for as long as it is held
    let go             back to the dry sound (a short fade)

Under the pads, DIVISION (for REPEAT and GATE) and AMOUNT. Needs
audio.add_punch_in() first. Built from public pieces only.
"""
from __future__ import annotations

from ...core.ui import Box, Column, Grid, Row, Text, component, use_watch
from .views import ParamKnob, use_audio


@component
def PunchPads(key: str = "punch_in", cols: int = 3):
    audio = use_audio()
    if f"{key}.effect" not in audio.params:
        return Text("no punch-in effects: call audio.add_punch_in()", style="note")
    idx = audio.engine.slot(key).index
    names = audio.params[f"{key}.effect"].spec.choices[1:]
    held = use_watch(lambda: int(audio.engine.readout(idx, 0)))

    def pad(i: int, name: str):
        n = i + 1

        def on_button(ev) -> bool:
            if ev.button != "A":
                return False
            if ev.kind == "press":
                audio.punch(n, key)
            elif ev.kind == "release" and int(audio.params[f"{key}.effect"].value) == n:
                audio.punch(0, key)
            return True
        return Box(Text(name, style="step.label"), style="step step.now" if held == n else "step", active=held == n,
                   focusable=True, focus_id=f"punch:{name.lower()}", on_button=on_button, key=name)

    return Column(Grid(*[pad(i, nm) for i, nm in enumerate(names)], cols=cols),
                  Grid(ParamKnob(f"{key}.division", key="d"), ParamKnob(f"{key}.amount", key="a"), cols=2),
                  gap="sm", flex=1)


_KEYNAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@component
def ScaleLockView():
    """Hold the keys to a scale: MODE (OFF, SNAP to the nearest scale note,
    FOLD every key onto a scale step), KEY and SCALE; then pads of the scale."""
    from ...core.ui import KnobCard
    from ..sequencing.transpose import SCALE_NAMES, scale_notes
    from .views import NotePads
    audio = use_audio()
    lock = use_watch(lambda: audio.scale_lock)
    key, scale, mode = lock if lock else (0, "MAJOR", "OFF")
    modes = ("OFF", "SNAP", "FOLD")

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=lambda steps, fine: adjust(1 if steps > 0 else -1))

    def put(k=key, s=scale, m=mode):
        audio.set_scale_lock(None if m == "OFF" else k, s, "SNAP" if m == "OFF" else m)
        if m == "OFF":
            audio.scale_lock = None

    pads_from = 60 if mode == "FOLD" else 48
    pads = NotePads(list(range(60, 76)) if mode == "FOLD" else scale_notes(key, scale, pads_from, 16), cols=8,
                    key=f"{key}{scale}{mode}")
    return Column(Column(Grid(knob("MODE", modes.index(mode) / 2, mode,
                            lambda d: put(m=modes[(modes.index(mode) + d) % 3]), "lock:mode"),
                       knob("KEY", key / 11, _KEYNAMES[key], lambda d: put(k=(key + d) % 12), "lock:key"),
                       knob("SCALE", SCALE_NAMES.index(scale) / (len(SCALE_NAMES) - 1), scale,
                            lambda d: put(s=SCALE_NAMES[(SCALE_NAMES.index(scale) + d) % len(SCALE_NAMES)]),
                            "lock:scale"),
                       cols=3), height=78),
                  Column(pads, flex=1), gap="sm", flex=1)


@component
def TuningView(slot: str):
    """A slot's tuning: TUNING (equal, the built-in ones, and any .scl loaded
    by code), ROOT (the key that plays degree 0), MPE (MIDI channels 2-16
    each bend, press and slide their own note); under them, how far each key
    of the octave from ROOT sits from equal temperament, and pads to play."""
    from ...core.ui import KnobCard
    from ..host.tuning import FACTORY
    from .views import NotePads
    audio = use_audio()
    now = use_watch(lambda: audio.tunings.get(slot))
    mpe = use_watch(lambda: audio.mpe)
    name = now[0].name if now else "EQUAL"
    root = now[1] if now else 60
    names = list(FACTORY) + ([name] if name not in FACTORY else [])

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=lambda steps, fine: adjust(1 if steps > 0 else -1))

    def put(n=name, r=root):
        if n == name and now is not None:
            audio.set_tuning(slot, now[0], r)
        elif n == "EQUAL":
            audio.set_tuning(slot, None)
        else:
            audio.set_tuning(slot, n, r)

    offsets = now[0].offsets(root) if now else [0.0] * 128
    cents = [round(100 * offsets[root + k]) for k in range(12)]
    ruler = "  ".join(f"{_KEYNAMES[(root + k) % 12]}{c:+d}" for k, c in enumerate(cents))
    return Column(Column(Grid(knob("TUNING", names.index(name) / max(1, len(names) - 1), name,
                            lambda d: put(n=names[(names.index(name) + d) % len(names)]), "tune:name"),
                       knob("ROOT", (root - 48) / 23, f"{_KEYNAMES[root % 12]}{root // 12 - 1}",
                            lambda d: put(r=max(48, min(71, root + d))), "tune:root"),
                       knob("MPE", 1.0 if mpe else 0.0, "ON" if mpe else "OFF",
                            lambda d: setattr(audio, "mpe", not mpe), "tune:mpe"),
                       cols=3), height=78),
                  Text(ruler, style="note"),
                  Column(NotePads(list(range(root, root + 16)), cols=8, key=f"{name}{root}"), flex=1),
                  gap="sm", flex=1)


@component
def CpuView(every: float = 0.5):
    """Where the audio thread's time goes: the whole render and its worst
    block lately, then each slot, busiest first, as a share of real time.
    On a slot that plays notes, LEFT and RIGHT set how many voices it may
    use (ALL, or 1-8): fewer voices, less CPU."""
    from ...core.ui import Bar, use_tick
    audio = use_audio()
    use_tick(every)  # the figures move on their own: read them a couple of times a second
    caps = use_watch(lambda: dict(audio.polyphony))
    cpu = audio.cpu()

    def pct(x: float) -> str:
        return f"{round(100 * x)}%"

    def row(slot):
        load = cpu["slots"].get(slot.key, 0.0)
        cap = caps.get(slot.key, 0)
        notes = slot.module.accepts_notes

        def on_button(ev) -> bool:
            if ev.kind != "press" or ev.button not in ("LEFT", "RIGHT") or not notes:
                return False
            step = 1 if ev.button == "RIGHT" else -1
            audio.set_polyphony(slot.key, (cap + step) % 9)   # ALL, 1 .. 8, round again
            return True

        voices = ("ALL" if cap == 0 else str(cap)) if notes else ""
        return Row(Text(slot.key.upper(), style="caption", width=96),
                   Row(Bar(min(1.0, load), flex=1), height=8, flex=1),
                   Text(pct(load), style="caption", width=44),
                   Text(voices, style="caption", width=36),
                   gap="sm", focusable=notes, focus_id=f"cpu:{slot.key}", on_button=on_button, key=slot.key)

    slots = sorted(audio.engine.slots, key=lambda s: -cpu["slots"].get(s.key, 0.0))
    dropped = f"  ·  {cpu['dropped']} silent blocks" if cpu["dropped"] else ""
    return Column(Row(Text("CPU", style="caption"), Text(pct(cpu["total"])),
                      Text(f"worst {pct(cpu['peak'])}{dropped}", style="note"), gap="sm"),
                  Row(Bar(min(1.0, cpu["total"]), flex=1), height=10),
                  Text("SLOT · LOAD · VOICES (LEFT/RIGHT)", style="caption"),
                  *[row(s) for s in slots[:12]],
                  gap="sm", flex=1)
