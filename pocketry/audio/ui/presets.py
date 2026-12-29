"""PresetBrowser("lead"): the presets of a slot's engine, to load and keep.

    up/down   choose          A        load it into the slot (one undo step)
    SELECT    save the sound as a new preset of yours
    X         delete one of yours (to the trash; factory ones stay)

Built from public pieces only.
"""
from __future__ import annotations

from ...core.ui import Column, List, Text, component, use_app, use_state, use_watch
from .views import use_audio


@component
def PresetBrowser(slot_key: str, focus_id: str = "presets"):
    """The presets for the module in `slot_key` (see the module's doc)."""
    audio, app = use_audio(), use_app()
    store = audio.presets
    module = audio.engine.slot(slot_key).module
    use_watch(lambda: store.version)
    found = store.list(module.id)
    cur, set_cur = use_state(0)
    cur = min(cur, max(0, len(found) - 1))

    def load(i: int) -> None:
        if 0 <= i < len(found):
            try:
                store.load(slot_key, found[i])
            except (OSError, ValueError, KeyError, TypeError) as exc:
                app.toast(f"Cannot load {found[i].name}: {exc}", 4.0)
            else:
                app.toast(f"{found[i].name} loaded")

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "SELECT":
            try:
                made = store.save(slot_key, store.next_name(slot_key))
            except OSError as exc:
                app.toast(f"Cannot save: {exc}", 4.0)
                return True
            names = [p.name for p in store.list(module.id)]
            set_cur(names.index(made.name) if made.name in names else 0)
            app.toast(f"saved {made.name}")
            return True
        if ev.button == "X" and found and not found[cur].factory:
            try:
                store.delete(found[cur])
            except (OSError, ValueError) as exc:
                app.toast(f"Cannot delete {found[cur].name}: {exc}", 4.0)
            else:
                app.toast(f"{found[cur].name} to the trash")
            return True
        return False

    items = [(p.name, "FACTORY" if p.factory else "", "") for p in found]
    return Column(Text(f"{module.name.upper()} PRESETS", style="caption"),
                  List(items, on_select=load, index=cur, on_change=set_cur, focus_id=focus_id,
                       empty="no presets yet: SELECT saves this sound"),
                  gap="sm", flex=1, on_button=on_button)


@component
def SoundLab(slot_key: str):
    """New sounds from the one a slot has: DICE moves every control by up to
    AMOUNT (A on it; Y+L1 undoes); KEEP A and KEEP B take the sound now as
    two snapshots, and MORPH slides between them."""
    from ...core.ui import Box, Grid, KnobCard, Row
    audio = use_audio()
    pre = audio.presets
    amount, set_amount = use_state(0.25)
    morph, set_morph = use_state(0.0)
    have = use_watch(lambda: (pre.version, tuple(sorted(pre.snapshots.get(slot_key, {})))))[1]

    def button(label, fid, act, lit=False):
        def on_button(ev) -> bool:
            if ev.button == "A" and ev.kind == "press":
                act()
                return True
            return False
        return Box(Text(label, style="step.label"), style="step step.now" if lit else "step", focusable=True,
                   focus_id=fid, on_button=on_button, key=fid)

    def knob(label, value, text, adjust, fid):
        return KnobCard(label, value, text, False, focusable=True, focus_id=fid, adjust="hold",
                        on_adjust=lambda steps, fine: adjust((1 if steps > 0 else -1) * (0.01 if fine else 0.05)))

    def turn_morph(d):
        x = max(0.0, min(1.0, morph + d))
        set_morph(x)
        snaps = pre.snapshots.get(slot_key, {})
        if "A" in snaps and "B" in snaps:
            pre.morph(slot_key, snaps["A"], snaps["B"], x)

    return Column(
        Column(Grid(knob("AMOUNT", amount, f"{round(amount * 100)}%", lambda d: set_amount(max(0.05, min(1.0, amount + d))),
                         "lab:amount"),
                    knob("MORPH", morph, "A" if morph <= 0 else "B" if morph >= 1 else f"{round(morph * 100)}%",
                         turn_morph, "lab:morph"), cols=2), height=78),
        Row(button("DICE", "lab:dice", lambda: pre.dice(slot_key, amount)),
            button("KEEP A", "lab:a", lambda: pre.snapshot(slot_key, "A"), "A" in have),
            button("KEEP B", "lab:b", lambda: pre.snapshot(slot_key, "B"), "B" in have), gap="sm", height=56),
        Text("MORPH slides between A and B once both are kept" if len(have) < 2 else
             "MORPH: 0 is A, 100% is B", style="note"),
        gap="sm", flex=1)
