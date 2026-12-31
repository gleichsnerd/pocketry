# Screens

How screens are built, how they stay cheap to draw, and how to write views of your own.

## Building screens: components

The UI works like React. A component is a function that returns elements;
state lives in hooks; and only what changed is re-rendered, laid out and
repainted (see [How updates work](#how-updates-work)). There is one optional base class
(`Component`, for people who prefer classes). Everything else is
composition.

```python
from pocketry.core.ui import component, use_state, use_app, Screen, Column, Text, Button

@component
def Counter(step=1):
    app = use_app()
    n, set_n = use_state(0)
    return Screen(
        Column(Text(f"count {n}", style="note"),
               Button("+", on_press=lambda: set_n(n + step)),
               style="center", align="center"),
        title="COUNTER", hints="A add   B back",
        on_button=lambda ev: ev.button == "B" and ev.kind == "press" and (app.pop() or True))

app.push(Counter(step=5))
```

| Piece | What it is |
|---|---|
| `Box`, `Row`, `Column` | Flex containers: `gap`, `padding`, `flex`, `width`, `height`, `align`, `justify` |
| `Text`, `Draw` | Text, and a leaf you paint yourself with `painter(surf, rect, states)` |
| `use_state`, `use_ref`, `use_memo`, `use_effect` | State, a mutable box, cached values, side effects with clean-up |
| `use_watch`, `use_tick`, `use_frame` | Re-render when an outside value changes, re-render on a timer, run a callback every frame |
| `use_app`, `use_theme`, `use_rect` | The running app, the theme, and where this component was laid out |
| `key=` | Keeps a component's state attached to an item when a list reorders |
| `focusable`, `on_press`, `on_adjust`, `on_button` | Input: the d-pad moves focus by position; A presses; unhandled buttons bubble from the focused box to the root |

Input rules worth knowing:

- `adjust="x"` (the default with `on_adjust`): left/right adjust, up/down move.
- `adjust="hold"`: the d-pad moves, and A + d-pad adjusts. Used by knobs.
- A handler that returns True stops the event; anything else lets it bubble.
- Prefer `set_n(lambda n: n + 1)` over `set_n(n + 1)` when the new value
  depends on the old one.

`pocketry/core/ui/screens.py` and `pocketry/audio/ui/views.py` are the best examples: every built-in screen
is written with the same public pieces.

## How updates work

Nothing is redrawn unless it changed. Three stages, each skipping what it can:

| Stage | Runs when | Skips |
|---|---|---|
| Render | A component's state changed, a value it watches changed, or its parent re-rendered with different arguments | Every other component. Components are memoised by default; `@component(memo=False)` opts out |
| Layout | Something rendered, or focus moved | Subtrees whose contents and position are unchanged keep their sizes and rectangles |
| Paint | A node's own look or position changed | Everything outside the changed rectangles. Only those rectangles are scaled and pushed to the display |

The rule that makes this work: **a component is a pure function of its
arguments, its state and what it watches.** Read outside data through
`use_watch`, or it will go stale:

```python
@component
def ProjectName():
    app = use_app()
    name = use_watch(lambda: app.project_name)   # re-renders when it changes
    return Text(name)
```

For things that move constantly, skip rendering altogether and let a leaf
repaint itself. `Draw(painter, watch=fn)` calls `fn` every frame and repaints
just that leaf when the result changes; `Meter` and `Waveform` accept a
function for this reason:

```python
Meter(lambda: engine_peak())                      # no re-render, tiny repaint
```

Arguments are compared with `==`, and functions and elements by identity.
So a component given a fresh `lambda` re-renders with its parent (correct,
since the lambda may have captured new values), while one given only data,
or a `use_state` setter, is skipped.

Measured on a desktop (x86_64), the main page of the first example app (a granular instrument), per frame:

| Situation | Time | Components run | Screen pushed |
|---|---|---|---|
| Everything redrawn (what the rest of this saves) | 2.2 ms | 13 | 100% |
| Idle | 0.01 ms | 0 | 0% |
| Audio playing: meters and playhead | 0.06 ms | 0 | under 1% |
| Adjusting a parameter | 0.2 ms | 1 | 2% |
| Moving focus | 0.3 ms | 0 | 13% |
| Switching page | 1.7 ms | 11 | 64% |

Switches for checking it on a device:

- `PK_DEBUG_PAINT=1` outlines each repainted rectangle and logs per-second
  counts of components run, nodes measured and nodes painted.
- `PK_FULL_PRESENT=1` pushes the whole screen whenever anything changed,
  in case a display driver mishandles partial updates.
- `tree.stats` holds the same counters for tests.

## Writing your own views

The library's views use only what an app can use, and a test holds them to
it: nothing private on another object, and no private helpers beyond pure
drawing. So a view of your own can do everything theirs do.

**A control.** `use_param(pid)` binds a component to a parameter and gives
it what ParamKnob and ParamRow are made of: the label, position, text,
MIDI tag, whether an LFO moves it, `live()` for where it is right now, and
`props()` to spread onto your element for focus, adjusting, X to reset and
SELECT to MIDI-learn. It re-renders only when its own parameter changes.

```python
@component
def Slider(pid):
    h = use_param(pid)
    return Row(Text(h.label), Bar(h.norm), Text(h.tag or h.text), **h.props("x"))

ParamPages(pages, knob=Slider)              # every knob page
("DRIVE", ["fx.drive", "fx.tone"], Slider)  # or one page
```

**A picture.** Read the service in a `Draw`'s `watch` and paint from what
the watch saw, so only your picture repaints. Painters are clipped to
their rectangle. Public pieces for the usual pictures:
`Engine.lfo_value` and `lfo_phase` with `ParamStore.lfo_index` and
`lfo_shape()` (an LFO), `Audio.playhead()` (a sample), `ENV_IDS` (an
envelope), `Engine.peaks()` and `param_live()` (levels and modulated
values), `Sequencer.current_step()` and `bar_beat_step()` (the transport).

**The header.** `Audio(app, status=Mine)` and `Music(app, status=Mine)`
put your component in the header instead of the default one; `status=None`
leaves it out.
