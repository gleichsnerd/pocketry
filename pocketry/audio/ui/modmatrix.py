"""ModMatrixView(): the mod matrix's routes, one row each.

    left/right   the route's AMOUNT (hold Y for fine steps)
    A            the next source
    X            remove it
    + row        add a route: choose a source, then a control

Each row shows its source moving live. Built from public pieces only.
"""
from __future__ import annotations

from ...core.ui import Box, Column, Menu, Text, ValueRow, component, use_app, use_tick, use_watch
from ..host.native import MOD_SOURCES
from .views import use_audio


@component
def ModMatrixView(slot: str | None = None):
    """The routes; with `slot`, the add menu offers that slot's controls first."""
    audio, app = use_audio(), use_app()
    mod = audio.mod
    use_watch(lambda: mod.version)
    use_tick(0.1)
    rows = []
    for i, r in enumerate(mod.routes):
        if r is None:
            continue

        def on_adjust(steps: int, fine: bool, i=i, r=r) -> None:
            mod.set_amount(i, r.amount + steps * (0.01 if fine else 0.05))

        def on_button(ev, i=i, r=r) -> bool:
            if ev.kind != "press":
                return False
            if ev.button == "A":
                k = MOD_SOURCES.index(r.source) % (len(MOD_SOURCES) - 1) + 1
                mod.set_source(i, MOD_SOURCES[k])
                return True
            if ev.button == "X":
                mod.remove(i)
                return True
            return False

        live = mod.source_value(i)
        label = f"{r.source:<8} {'>':s} {r.target}   ({live:+.2f})"
        rows.append(ValueRow(label, (r.amount + 1) / 2, f"{r.amount:+.2f}", focusable=True, focus_id=f"route:{i}",
                             adjust="x", on_adjust=on_adjust, on_button=on_button, key=f"r{i}"))

    def add():
        def pick_source(source):
            def then():
                targets = mod.targets()
                if slot:
                    targets.sort(key=lambda t: not t.startswith(f"{slot}."))
                app.push(Menu(f"{source} moves which control",
                              [(t, (lambda t=t: mod.add(source, t, 0.5))) for t in targets], dismiss="before"))
            return then
        app.push(Menu("Route from", [(s, pick_source(s)) for s in MOD_SOURCES[1:]], dismiss="before"))

    full = all(r is not None for r in mod.routes)
    adder = None if full else Box(Text("+  add a route", style="item.label item.label.folder"), style="item",
                                  focusable=True, focus_id="route:add",
                                  on_button=lambda ev: ev.kind == "press" and ev.button == "A" and (add() or True),
                                  key="add")
    return Column(Text("MOD MATRIX", style="caption"), *rows, adder, gap="sm")
