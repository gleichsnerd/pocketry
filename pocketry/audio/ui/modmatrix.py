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


@component
def MacroKnobs():
    """Four macro knobs (the mod wheel and CONTROL2-4), each moving every
    control routed from it. A+d-pad turns one; Y on one waits for the next
    control you turn, anywhere, and routes it; X clears its routes. Under
    each, what it moves."""
    from ...core.ui import Grid, KnobCard
    from ..host.modmatrix import MACROS
    audio = use_audio()
    mod = audio.mod
    state = use_watch(lambda: (mod.version, tuple(round(v, 3) for v in mod.controls), mod.learning))
    _v, values, learning = state

    def card(i: int):
        targets = mod.macro_targets(i)
        waiting = learning is not None and learning[0] == i
        label = ["WHEEL", "MACRO 2", "MACRO 3", "MACRO 4"][i]
        text = "LEARN..." if waiting else f"{round(values[i] * 100)}%"

        def on_button(ev) -> bool:
            if ev.kind != "press":
                return ev.button in ("X", "Y")
            if ev.button == "Y":
                mod.learn(None if waiting else i)
                return True
            if ev.button == "X":
                mod.clear_macro(i)
                return True
            return False
        names = ", ".join(t.split(".", 1)[1].upper()[:8] if "." in t else t for _r, t, _a in targets[:3])
        more = f" +{len(targets) - 3}" if len(targets) > 3 else ""
        return Column(KnobCard(label, values[i], text, False, focusable=True, focus_id=f"macro:{i}", adjust="hold",
                               on_adjust=lambda steps, fine: mod.set_control(
                                   i, values[i] + (1 if steps > 0 else -1) * (0.01 if fine else 0.05)),
                               on_button=on_button, height=78),
                      Text((names + more) or "nothing yet: Y, then turn a control", style="note"),
                      gap="xs", key=f"m{i}")
    return Column(Grid(*[card(i) for i in range(len(MACROS))], cols=2), gap="sm", flex=1)
