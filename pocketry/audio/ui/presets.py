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
            store.load(slot_key, found[i])
            app.toast(f"{found[i].name} loaded")

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "SELECT":
            made = store.save(slot_key, store.next_name(slot_key))
            names = [p.name for p in store.list(module.id)]
            set_cur(names.index(made.name) if made.name in names else 0)
            app.toast(f"saved {made.name}")
            return True
        if ev.button == "X" and found and not found[cur].factory:
            store.delete(found[cur])
            app.toast(f"{found[cur].name} to the trash")
            return True
        return False

    items = [(p.name, "FACTORY" if p.factory else "", "") for p in found]
    return Column(Text(f"{module.name.upper()} PRESETS", style="caption"),
                  List(items, on_select=load, index=cur, on_change=set_cur, focus_id=focus_id,
                       empty="no presets yet: SELECT saves this sound"),
                  gap="sm", flex=1, on_button=on_button)
