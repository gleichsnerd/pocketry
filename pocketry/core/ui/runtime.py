"""The component runtime: elements, hooks, reconciliation, flex layout,
style resolution, focus, input dispatch, and incremental updates.

The model is React's, cut down to what a 512x384 handheld UI needs:

  * A component is a function that returns elements. Calling a component
    does not run it; it produces an element describing it.
  * Three host elements do the drawing: Box (a flex container), Text and
    Draw (custom painting). Everything else is built from those.
  * State lives in hooks and survives between renders as long as the
    component stays in the same place in the tree, or keeps the same `key`.
  * Styles are named classes from the theme plus inline overrides, with
    state variants (":focus", ":active", ":disabled") that also apply to
    everything inside the box that has the state.
  * The d-pad moves focus between focusable boxes by position. Button
    events bubble from the focused box up to the root through `on_button`.

Work is done only where something changed:

  render  A component runs again only if its own state changed, a value it
          watches (`use_watch`) changed, or its parent re-rendered and gave
          it different props. Components are memoised by default.
  layout  Runs only after a render or a focus move, and reuses the sizes
          and positions of every subtree that did not change.
  paint   Only the rectangles whose contents changed are repainted, and
          the caller is told which, so it can push just those to the
          screen. A frame where nothing changed costs a few comparisons.

A component must therefore be a pure function of its props, its state and
what it watches. Reading a changing value any other way goes stale.
"""
from __future__ import annotations

import time
from collections import Counter

import pygame

from .. import paint
from .. import theme as _theme
from ..theme import STYLE_KEYS

W, H = 512, 384
DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")
_PAINT_KEYS = ("bg", "border", "border_width", "radius", "underline", "corners", "corner_len", "glow")


# ---------------------------------------------------------------------------
# elements
# ---------------------------------------------------------------------------
class Element:
    """A description of what to render. Cheap, immutable in spirit."""
    __slots__ = ("type", "args", "props", "key")

    def __init__(self, type_, args: tuple, props: dict):
        self.key = props.pop("key", None)
        self.type = type_
        self.args = args
        self.props = props

    def __repr__(self) -> str:
        name = self.type if isinstance(self.type, str) else getattr(self.type, "__name__", "?")
        return f"<{name} key={self.key!r}>" if self.key is not None else f"<{name}>"


def _children(items, out=None) -> list:
    """Flatten nested lists; drop None, False, True and "" so that
    `cond and X(...)` works; turn other strings and numbers into Text."""
    out = [] if out is None else out
    for it in items:
        if it is None or it is False or it is True or it == "":
            continue
        if isinstance(it, (list, tuple)):
            _children(it, out)
        elif isinstance(it, Element):
            out.append(it)
        else:
            out.append(Element("text", (str(it),), {}))
    return out


def Box(*children, **props) -> Element:
    """A flex container. Layout and paint come from `style` and style props."""
    return Element("box", tuple(_children(children)), props)


def Row(*children, **props) -> Element:
    props.setdefault("direction", "row")
    return Element("box", tuple(_children(children)), props)


def Column(*children, **props) -> Element:
    props.setdefault("direction", "column")
    return Element("box", tuple(_children(children)), props)


def Text(value="", **props) -> Element:
    return Element("text", (str(value),), props)


def Draw(painter, watch=None, damage=None, **props) -> Element:
    """A leaf painted by `painter(surf, rect, states)`. Give it a size with
    width/height/flex. The painter is clipped to `rect`.

    `watch` is a function returning whatever the picture depends on. It is
    called every frame and the leaf is repainted when the result changes,
    with no re-render: use it for meters, playheads and anything animated.
    It also tells the runtime the picture is unchanged when its owner
    re-renders with the same values. Without `watch`, the leaf repaints
    whenever its owner re-renders.

    `damage(rect, old, new)` may narrow the repaint when the watched value
    goes from `old` to `new`: return a list of rectangles, or None for the
    whole leaf. A playhead uses it to repaint two thin strips."""
    if watch is not None:
        props["watch"] = watch
    if damage is not None:
        props["damage"] = damage
    return Element("draw", (painter,), props)


def Spacer(flex: float = 1, **props) -> Element:
    return Element("box", (), dict(props, flex=flex))


def component(fn=None, *, memo: bool = True):
    """Turn a function into a component. Calling it then builds an element;
    the runtime calls the function itself while rendering.

    With memo (the default) the component is skipped when its parent
    re-renders but passes equal arguments. Functions and elements compare
    by identity, so a freshly made lambda or child counts as a change.
    Use `@component(memo=False)` for one that must follow its parent."""
    def wrap(f):
        f._pk_memo = memo

        def make(*args, **props) -> Element:
            return Element(f, args, props)
        make.__name__ = getattr(f, "__name__", "component")
        make.__doc__ = f.__doc__
        make.fn = f
        return make
    return wrap(fn) if fn is not None else wrap


class _ComponentMeta(type):
    def __call__(cls, *args, **props) -> Element:
        return Element(cls, args, props)


class Component(metaclass=_ComponentMeta):
    """Optional class style, for those who prefer it to hooks:

        class Counter(Component):
            state = {"n": 0}
            def render(self):
                return Button(str(self.state["n"]),
                              on_press=lambda: self.set_state(n=self.state["n"] + 1))
    """
    state: dict = {}
    _pk_memo = True
    _pk_node = None
    _pk_tree = None

    def set_state(self, **changes) -> None:
        if any(self.state.get(k, _MISSING) != v for k, v in changes.items()):
            self.state.update(changes)
            if self._pk_tree is not None:
                self._pk_tree._dirty.add(self._pk_node)

    def did_mount(self) -> None:
        pass

    def will_unmount(self) -> None:
        pass

    def render(self):
        return None


_MISSING = object()


def _equal(a, b) -> bool:
    if a is b:
        return True
    try:
        return bool(a == b)
    except Exception:  # objects with unusual comparison count as changed
        return False


# ---------------------------------------------------------------------------
# hooks
# ---------------------------------------------------------------------------
_ctx = None  # (tree, node) of the component being rendered


def _slot(make):
    if _ctx is None:
        raise RuntimeError("hooks can only be used while a component is rendering")
    node = _ctx[1]
    i = node.hook_i
    node.hook_i += 1
    if i >= len(node.hooks):
        node.hooks.append(make())
    return node.hooks[i]


def use_state(initial):
    """`value, set_value = use_state(0)`. The setter takes a new value, or a
    function of the old one; setting an equal value does nothing. The
    setter is the same object every render, so it is safe to pass down."""
    def make():
        tree, node = _ctx
        cell = {"v": initial() if callable(initial) else initial}

        def set_value(v) -> None:
            new = v(cell["v"]) if callable(v) else v
            if not _equal(new, cell["v"]):
                cell["v"] = new
                tree._dirty.add(node)
        cell["set"] = set_value
        return cell
    cell = _slot(make)
    return cell["v"], cell["set"]


class Ref:
    __slots__ = ("current",)

    def __init__(self, value):
        self.current = value


def use_ref(initial=None) -> Ref:
    """A mutable box that keeps its contents between renders. Changing it
    does not cause a render."""
    return _slot(lambda: Ref(initial() if callable(initial) else initial))


def use_memo(compute, deps):
    """Recompute only when `deps` (a tuple) changes."""
    cell = _slot(lambda: {"deps": object(), "v": None})
    if cell["deps"] != deps:
        cell["deps"], cell["v"] = deps, compute()
    return cell["v"]


def use_effect(effect, deps=None) -> None:
    """Run `effect()` after this component renders: on every render if deps
    is None, otherwise when deps changes. If it returns a function, that
    runs before the next run and when the component is removed."""
    cell = _slot(lambda: {"effect": True, "deps": object(), "cleanup": None})
    if deps is None or cell["deps"] != deps:
        cell["deps"] = deps
        _ctx[0]._effects.append((cell, effect))


def use_watch(getter):
    """Read a value that lives outside the component, and re-render when it
    changes. `getter` is called every frame, so keep it cheap:

        name = use_watch(lambda: app.project_name)
    """
    tree, node = _ctx
    cell = _slot(lambda: {"watch": getter, "v": None})
    cell["watch"] = getter
    cell["v"] = getter()
    tree._polled.add(node)
    return cell["v"]


def use_frame(callback) -> None:
    """Call `callback()` every frame while this component is mounted,
    whether or not it renders. For timers and polling; set state from it to
    show a change."""
    tree, node = _ctx
    cell = _slot(lambda: {"frame": callback})
    cell["frame"] = callback
    tree._polled.add(node)


def use_tick(seconds: float) -> int:
    """Re-render every `seconds`. Returns a counter that goes up by one each
    time, handy for blinking cursors and countdowns."""
    return use_watch(lambda: int(time.monotonic() / seconds))


def use_app():
    """The App this tree belongs to (None in previews and tests)."""
    return _ctx[0].app


def use_tree() -> "Tree":
    return _ctx[0]


def use_theme():
    """The current theme. A theme change re-renders everything."""
    return _theme.current()


def use_rect():
    """Where this component's first box was laid out, or None before its
    first layout. The component re-renders when that changes, before
    anything is painted."""
    tree, node = _ctx
    host = _first_host(node)
    rect = host.rect if host is not None else None
    node.rect_seen = tuple(rect) if rect is not None else None
    tree._rect_users.add(node)
    return pygame.Rect(rect) if rect is not None else None


# ---------------------------------------------------------------------------
# tree
# ---------------------------------------------------------------------------
class Node:
    __slots__ = ("type", "key", "element", "parent", "children", "hooks", "hook_i", "inst", "depth",
                 "mounted", "rendered_at", "rect_seen",
                 # host nodes only
                 "rect", "style", "states", "pref", "hosts", "hosts_dirty", "pad", "fid",
                 "styled_for", "styled_gen", "self_clean", "clean", "sig", "settled")

    def __init__(self, type_, key, parent):
        self.type, self.key, self.parent = type_, key, parent
        self.depth = parent.depth + 1 if parent is not None else 0
        self.element = None
        self.children: list[Node] = []
        self.hooks: list = []
        self.hook_i = 0
        self.inst = None
        self.mounted = True
        self.rendered_at = -1
        self.rect_seen = None
        self.rect = None
        self.style: dict = {}
        self.states: frozenset = frozenset()
        self.pref = (0, 0)
        self.hosts: list[Node] = []
        self.hosts_dirty = True
        self.pad = (0, 0, 0, 0)
        self.fid = None
        self.styled_for = None
        self.styled_gen = -1
        self.self_clean = False
        self.clean = False
        self.sig = _MISSING
        self.settled = False  # styled, measured and arranged with its current contents


def _first_host(node):
    for c in node.children:
        if isinstance(c.type, str):
            return c
        got = _first_host(c)
        if got is not None:
            return got
    return None


def _collect_hosts(nodes, out) -> list:
    for n in nodes:
        if isinstance(n.type, str):
            out.append(n)
        else:
            _collect_hosts(n.children, out)
    return out


def _merge_rects(rects: list, bounds: pygame.Rect, keep: int = 4) -> list:
    """Clip to bounds, join rectangles that touch, then, while there are
    more than `keep`, join the two whose union wastes the least area: two
    meters stacked in a header become one strip without dragging in a step
    halfway down the screen."""
    out: list[pygame.Rect] = []
    for r in rects:
        r = r.clip(bounds)
        if r.width <= 0 or r.height <= 0:
            continue
        merged = True
        while merged:
            merged = False
            for i, o in enumerate(out):
                if r.inflate(2, 2).colliderect(o):
                    r = r.union(o)
                    del out[i]
                    merged = True
                    break
        out.append(r)
    if len(out) > 24:  # a burst of changes: not worth sorting out
        return [out[0].unionall(out[1:])]
    while len(out) > keep:
        best = None
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                u = out[i].union(out[j])
                waste = u.width * u.height - out[i].width * out[i].height - out[j].width * out[j].height
                if best is None or waste < best[0]:
                    best = (waste, i, j, u)
        _waste, i, j, u = best
        del out[j]
        out[i] = u
    return out


class Tree:
    """One mounted screen: an element plus the state behind it.

    `stats` counts work done, for tests and tuning: "rendered" (components
    run), "skipped" (memo hits), "layouts", "measured" (nodes whose size was
    recomputed), "painted" (host nodes drawn), "frames" and "idle" (frames
    where nothing needed drawing)."""

    def __init__(self, root: Element, app=None):
        self.element = root
        self.app = app
        self.root: Node | None = None
        self.focus_id = None
        self.focusables: list[Node] = []
        self.stats: Counter = Counter()
        self._effects: list = []
        self._dirty: set = set()        # components that must render
        self._polled: set = set()       # components with use_watch / use_frame
        self._rect_users: set = set()   # components that called use_rect
        self._live: list = []           # Draw leaves with a watch function
        self._layout_dirty = True
        self._damage: list = []
        self._full = True               # repaint everything on the next paint
        self._force = False             # render everything, ignoring memo
        self._rect = pygame.Rect(0, 0, W, H)
        self._gen = -1
        self._pass = 0
        self._dead = False              # unmounted: ignore late calls
        self._no_cache = False          # this layout must recompute every node

    # -- render ------------------------------------------------------------
    def _poll(self) -> None:
        for node in list(self._polled):
            for cell in node.hooks:
                if type(cell) is not dict:
                    continue
                getter = cell.get("watch")
                if getter is not None and not _equal(getter(), cell["v"]):
                    self._dirty.add(node)
                callback = cell.get("frame")
                if callback is not None:
                    callback()

    def _render(self) -> None:
        self._pass += 1
        self._effects = []
        if self.root is None or self._force:
            old = [self.root] if self.root else []
            self.root = self._reconcile(None, old, [self.element])[0]
        else:
            for node in sorted(self._dirty, key=lambda n: n.depth):
                if node.mounted and node.rendered_at != self._pass:
                    self._render_component(node)
                    p = node.parent  # its nearest box must re-read its children
                    while p is not None and not isinstance(p.type, str):
                        p = p.parent
                    if p is not None:
                        p.hosts_dirty = True
        self._dirty.clear()
        self._force = False
        self._layout_dirty = True
        effects, self._effects = self._effects, []
        for cell, effect in effects:
            if cell["cleanup"]:
                cell["cleanup"]()
            cell["cleanup"] = effect()

    def _reconcile(self, parent, old: list, elements: list) -> list:
        keyed = {(n.type, n.key): n for n in old if n.key is not None}
        used = set()
        out = []
        for i, el in enumerate(elements):
            match = None
            if el.key is not None:
                match = keyed.get((el.type, el.key))
            elif i < len(old) and old[i].key is None and old[i].type == el.type:
                match = old[i]
            if match is None or id(match) in used:
                match = Node(el.type, el.key, parent)
            used.add(id(match))
            self._update(match, el)
            out.append(match)
        for n in old:
            if id(n) not in used:
                self._unmount(n)
        return out

    def _update(self, node: Node, el: Element) -> None:
        """Bring `node` in line with a new element from its parent's render."""
        old = node.element
        node.element = el
        if el.type == "box":
            node.children = self._reconcile(node, node.children, list(el.args))
            node.hosts_dirty = True
            return
        if isinstance(el.type, str):
            return
        if (old is not None and not self._force and node not in self._dirty
                and getattr(el.type, "_pk_memo", True)
                and _equal(old.args, el.args) and _equal(old.props, el.props)):
            self.stats["skipped"] += 1
            return
        self._render_component(node)

    def _render_component(self, node: Node) -> None:
        global _ctx
        el = node.element
        node.rendered_at = self._pass
        self.stats["rendered"] += 1
        saved = _ctx
        _ctx = (self, node)
        node.hook_i = 0
        try:
            if isinstance(el.type, type):
                first = node.inst is None
                if first:
                    node.inst = object.__new__(el.type)
                    node.inst.state = dict(el.type.state)
                    node.inst._pk_node, node.inst._pk_tree = node, self
                node.inst.props, node.inst.children = el.props, el.args
                if first:
                    self._effects.append(({"cleanup": None}, lambda inst=node.inst: inst.did_mount()))
                out = node.inst.render()
            else:
                out = el.type(*el.args, **el.props)
        finally:
            _ctx = saved
        node.children = self._reconcile(node, node.children, _children([out]))

    def _unmount(self, node: Node) -> None:
        for c in node.children:
            self._unmount(c)
        node.mounted = False
        if isinstance(node.type, str):
            if node.rect is not None:
                self._damage_rect(node.rect)  # what it covered must be redrawn
            return
        self._dirty.discard(node)
        self._polled.discard(node)
        self._rect_users.discard(node)
        for cell in node.hooks:
            if type(cell) is dict and cell.get("effect") and cell.get("cleanup"):
                cell["cleanup"]()
                cell["cleanup"] = None
        if node.inst is not None:
            node.inst.will_unmount()

    def unmount(self) -> None:
        self._dead = True
        if self.root:
            self._unmount(self.root)
            self.root = None
        self._damage = []

    # -- style -------------------------------------------------------------
    def _style(self, node: Node, inherited: frozenset, path: str, gen: int) -> None:
        props = node.element.props
        states = inherited
        if props.get("active") or props.get("disabled") or props.get("states") or props.get("focusable"):
            extra = set(inherited)
            if props.get("active"):
                extra.add("active")
            if props.get("disabled"):
                extra.add("disabled")
            extra.update(props.get("states") or ())
            if props.get("focusable") and "disabled" not in extra:
                node.fid = props.get("focus_id") or path
                self.focusables.append(node)
                if node.fid == self.focus_id:
                    extra.add("focus")
            else:
                node.fid = None
            states = frozenset(extra)
        else:
            node.fid = None
        if (node.settled and not self._no_cache and node.styled_for is node.element
                and node.styled_gen == gen and states == node.states):
            node.self_clean = True
        else:
            t = _theme.current()
            node.states = states
            node.style = resolve_style(t, props, states)
            node.pad = _padding(t, node.style.get("padding"))
            node.styled_for, node.styled_gen = node.element, gen
            node.self_clean = False
            node.settled = False  # stays so until it has been through measure and arrange
        clean = node.self_clean
        if node.type == "box":
            if node.hosts_dirty:
                node.hosts = _collect_hosts(node.children, [])
                node.hosts_dirty = False
                node.settled = False  # its children changed, even if only by losing one
                clean = False
            for i, child in enumerate(node.hosts):
                self._style(child, states, f"{path}/{i}", gen)
                clean = clean and child.clean
        elif node.type == "draw" and "watch" in props:
            self._live.append(node)
        node.clean = clean

    # -- layout ------------------------------------------------------------
    def _measure(self, n: Node) -> tuple:
        if n.clean:
            return n.pref  # nothing in this subtree changed since it was last measured
        self.stats["measured"] += 1
        t = _theme.current()
        s = n.style
        pt, pr, pb, pl = n.pad
        if n.type == "text":
            txt = n.element.args[0]
            w, h = t.font(s.get("font", "md"), s.get("family")).size(txt.upper() if s.get("upper") else txt)
        elif n.type == "draw":
            w = h = 0
        else:
            sizes = [self._measure(k) for k in n.hosts]
            gaps = t.dim(s.get("gap")) * max(0, len(sizes) - 1)
            if s.get("direction", "column") == "row":
                w = sum(x[0] for x in sizes) + gaps
                h = max((x[1] for x in sizes), default=0)
            else:
                w = max((x[0] for x in sizes), default=0)
                h = sum(x[1] for x in sizes) + gaps
        w, h = w + pl + pr, h + pt + pb
        if s.get("width") is not None:
            w = t.dim(s["width"])
        if s.get("height") is not None:
            h = t.dim(s["height"])
        n.pref = (w, h)
        return n.pref

    def _sig(self, n: Node):
        """What this node's own painting depends on, apart from its rect."""
        s = n.style
        if n.type == "text":
            return (n.element.args[0], s)
        if n.type == "draw":
            watch = n.element.props.get("watch")
            return (watch(), n.states) if watch is not None else object()
        return tuple(s.get(k) for k in _PAINT_KEYS)

    def _arrange(self, n: Node, rect: pygame.Rect) -> None:
        old = n.rect
        moved = old != rect
        if moved:
            if old is not None:
                self._damage_rect(old)
            self._damage_rect(rect)
            n.rect = rect
            n.sig = self._sig(n)
        elif not n.self_clean:
            sig = self._sig(n)
            if not _equal(sig, n.sig):
                self._damage_rect(rect)
            n.sig = sig
        if n.clean and not moved:
            return  # same contents in the same place: the whole subtree stands
        n.settled = True
        kids = n.hosts
        if not kids:
            return
        t = _theme.current()
        s = n.style
        pt, pr, pb, pl = n.pad
        inner = pygame.Rect(rect.left + pl, rect.top + pt,
                            max(0, rect.width - pl - pr), max(0, rect.height - pt - pb))
        row = s.get("direction", "column") == "row"
        m, c = (0, 1) if row else (1, 0)  # indices of the main and cross axis
        main, cross = (inner.width, inner.height) if row else (inner.height, inner.width)
        max_key, cross_key = ("max_width", "height") if row else ("max_height", "width")
        gap = t.dim(s.get("gap"))
        flex_total = sum(k.style.get("flex") or 0 for k in kids)
        fixed = sum(k.pref[m] for k in kids if not k.style.get("flex"))
        free = main - fixed - gap * (len(kids) - 1)
        sizes = []
        for k in kids:
            f = k.style.get("flex") or 0
            size = max(0.0, free * f / flex_total) if f else k.pref[m]
            limit = k.style.get(max_key)
            if limit is not None:
                size = min(size, t.dim(limit))
            sizes.append(size)
        left_over = main - sum(sizes) - gap * (len(kids) - 1)
        pos, extra = float(inner.left if row else inner.top), 0.0
        justify = s.get("justify", "start")
        if left_over > 0:
            if justify == "center":
                pos += left_over / 2
            elif justify == "end":
                pos += left_over
            elif justify == "between" and len(kids) > 1:
                extra = left_over / (len(kids) - 1)
        align = s.get("align", "stretch")
        cross_start = inner.top if row else inner.left
        for k, size in zip(kids, sizes):
            if align == "stretch" and k.style.get(cross_key) is None:
                csize = cross
            else:
                csize = min(k.pref[c], cross)
            limit = k.style.get("max_height" if row else "max_width")
            if limit is not None:
                csize = min(csize, t.dim(limit))
            coff = {"center": (cross - csize) / 2, "end": cross - csize}.get(align, 0)
            a, b = int(round(pos)), int(round(pos + size))
            if row:
                self._arrange(k, pygame.Rect(a, int(cross_start + coff), b - a, int(csize)))
            else:
                self._arrange(k, pygame.Rect(int(cross_start + coff), a, int(csize), b - a))
            pos += size + gap + extra

    def _layout(self) -> None:
        self._layout_dirty = False
        self.stats["layouts"] += 1
        if self.root is None:
            self.focusables = []
            return
        gen = _theme.generation
        hosts = _collect_hosts([self.root], [])
        for attempt in (0, 1):
            self.focusables, self._live = [], []
            for i, host in enumerate(hosts):
                self._style(host, frozenset(), str(i), gen)
            ids = [n.fid for n in self.focusables]
            if self.focus_id in ids:
                break
            # focus left the screen: pick a new home and restyle once for it
            auto = [n.fid for n in self.focusables if n.element.props.get("autofocus")]
            new = (auto or ids or [None])[0]
            if new == self.focus_id:
                break
            self.focus_id = new
        for host in hosts:
            self._measure(host)
            self._arrange(host, pygame.Rect(self._rect))
        self._no_cache = False
        for node in self._rect_users:
            host = _first_host(node)
            now = tuple(host.rect) if host is not None and host.rect is not None else None
            if now != node.rect_seen:
                self._dirty.add(node)  # it rendered with an out-of-date size

    def update(self) -> None:
        """Poll watched values, then render and lay out whatever needs it."""
        if self._dead:
            return
        self._poll()
        passes = 0
        while (not self._dead and passes < 5
               and (self.root is None or self._dirty or self._force or self._layout_dirty)):
            if self.root is None or self._dirty or self._force:
                self._render()
            self._layout()
            passes += 1

    # -- paint -------------------------------------------------------------
    def _damage_rect(self, rect) -> None:
        if not self._full:
            self._damage.append(pygame.Rect(rect))

    def damage(self, rect=None) -> None:
        """Ask for an area (or everything) to be repainted next frame."""
        if rect is None:
            self._full = True
        else:
            self._damage_rect(rect)

    def _paint_node(self, surf, n: Node, clip) -> None:
        r = n.rect
        if r is None or r.width <= 0 or r.height <= 0:
            return
        if clip is not None and not r.colliderect(clip):
            return
        self.stats["painted"] += 1
        t = _theme.current()
        s = n.style
        if n.type == "text":  # clipped to its own rect too: a squeezed label mustn't spill where it's never repainted
            pt, pr, pb, pl = n.pad
            old = surf.get_clip()
            surf.set_clip(r.clip(old) if old else r)
            try:
                paint.label(surf, n.element.args[0], (r.left + pl, r.top + pt, r.width - pl - pr, r.height - pt - pb),
                            s.get("font", "md"), s.get("color", "text"), s.get("text_align", "left"),
                            upper=bool(s.get("upper")), family=s.get("family"), glow=s.get("glow"))
            finally:
                surf.set_clip(old)
            return
        if n.type == "draw":  # clipped to its own rect: a stray pixel cannot outlive a repaint
            old = surf.get_clip()
            surf.set_clip(r.clip(old) if old else r)
            try:
                n.element.args[0](surf, r, n.states)
            finally:
                surf.set_clip(old)
            return
        rad = s.get("radius")
        radius = t.radii.get(rad) if isinstance(rad, str) else None
        if radius is None:
            radius = t.dim(rad)
        if s.get("bg") is not None:
            pygame.draw.rect(surf, t.color(s["bg"]), r, border_radius=radius)
        if s.get("border") is not None:
            bw = t.dim(s.get("border_width"), t.border)
            if bw:
                pygame.draw.rect(surf, t.color(s["border"]), r, bw, border_radius=radius)
        if s.get("underline") is not None:
            pygame.draw.rect(surf, t.color(s["underline"]), (r.left, r.bottom - 2, r.width, 2))
        if s.get("glow") is not None:  # a soft light just inside the edge (inside: what spills out isn't repainted)
            _glow_box(surf, r, t.color(s["glow"]))
        if s.get("corners") is not None:
            _corners(surf, r, t.color(s["corners"]), t.dim(s.get("corner_len"), 10), max(1, t.dim(s.get("border_width"), 2)))
        if not n.hosts:
            return
        # children are kept inside their box: what overflows it is cut, the same in a repaint and a full redraw
        # (a repaint skips a box its damage misses, and with it anything that spilled out of it)
        inner = r if clip is None else r.clip(clip)
        if inner.width <= 0 or inner.height <= 0:
            return
        old = surf.get_clip()
        surf.set_clip(inner.clip(old) if old else inner)
        try:
            for k in n.hosts:
                self._paint_node(surf, k, inner)
        finally:
            surf.set_clip(old)

    def _paint(self, surf) -> list:
        t = _theme.current()
        bg = t.color("bg")
        back = t.backdrop_image(surf.get_size()) if t.backdrop is not None else None
        hosts = _collect_hosts([self.root], []) if self.root is not None else []
        if self._full:
            rects = [pygame.Rect(self._rect)]
            _ground(surf, self._rect, bg, back)
            for host in hosts:
                self._paint_node(surf, host, None)
        else:
            rects = _merge_rects(self._damage, self._rect)
            saved = surf.get_clip()
            for r in rects:
                surf.set_clip(r)
                _ground(surf, r, bg, back)
                for host in hosts:
                    self._paint_node(surf, host, r)
            surf.set_clip(saved)
        self._damage = []
        self._full = False
        return rects

    def frame(self, surf, rect, force: bool = False) -> list:
        """Bring the screen up to date on `surf` and return the rectangles
        that were repainted (empty when nothing changed). `surf` must keep
        its contents between calls; pass force=True if it did not."""
        self.stats["frames"] += 1
        rect = pygame.Rect(rect)
        gen = _theme.generation
        if self.root is None or force or rect != self._rect or gen != self._gen:
            self._full = True
            self._layout_dirty = True
            self._no_cache = True  # recompute all styles and layout from scratch
            if gen != self._gen and self.root is not None:
                self._force = True  # a new theme: every component and style is suspect
            self._rect, self._gen = rect, gen
        self.update()
        if self._dead:
            return []
        for n in self._live:  # animated leaves: repaint if what they show changed
            if n.rect is not None:
                sig = self._sig(n)
                if not _equal(sig, n.sig):
                    old, n.sig = n.sig, sig
                    narrow = n.element.props.get("damage")
                    parts = None
                    if narrow is not None and old is not _MISSING and old[1] == sig[1]:
                        parts = narrow(n.rect, old[0], sig[0])
                    for r in (parts if parts is not None else [n.rect]):
                        self._damage_rect(r)
        if not self._full and not self._damage:
            self.stats["idle"] += 1
            return []
        return self._paint(surf)

    def repaint(self, surf, rect) -> list:
        """Repaint one area now, e.g. after drawing an overlay on top of it."""
        self._damage_rect(rect)
        return self._paint(surf)

    # -- focus and input -----------------------------------------------------
    def focused(self) -> Node | None:
        for n in self.focusables:
            if n.fid == self.focus_id:
                return n
        return None

    def focus(self, focus_id) -> None:
        if focus_id != self.focus_id:
            self.focus_id = focus_id
            self._layout_dirty = True

    def move_focus(self, direction: str) -> bool:
        cur = self.focused()
        if cur is None or cur.rect is None:
            return False
        horizontal = direction in ("LEFT", "RIGHT")
        sign = 1 if direction in ("RIGHT", "DOWN") else -1
        cx, cy = cur.rect.center

        def offsets(n):
            dx, dy = n.rect.centerx - cx, n.rect.centery - cy
            return (dx * sign, abs(dy)) if horizontal else (dy * sign, abs(dx))

        others = [n for n in self.focusables if n is not cur and n.rect is not None]
        ahead = [(o[0] + 3 * o[1], i, n) for i, n in enumerate(others) for o in [offsets(n)] if o[0] > 1]
        if ahead:
            self.focus(min(ahead)[2].fid)
            return True
        # nothing further that way: wrap round to the far end of the same line
        behind = [(o[1], o[0], i, n) for i, n in enumerate(others) for o in [offsets(n)] if o[0] < -1]
        if behind:
            self.focus(min(behind)[3].fid)
            return True
        return False

    def dispatch(self, ev, held=lambda button: False) -> bool:
        """Deliver a button event. Returns True if something handled it."""
        # Catch up first, so the handlers we call were made from current
        # state even when two events arrive within one frame.
        self.update()
        if self.root is None:
            return False
        node = self.focused()
        chain = []
        n = node
        while n is not None:
            if n.type == "box":
                chain.append(n)
            n = n.parent
        if not chain:
            first = _first_host(self.root) if not isinstance(self.root.type, str) else self.root
            chain = [first] if first is not None else []
        for n in chain:
            handler = n.element.props.get("on_button")
            if handler and handler(ev):
                return True
        if ev.kind == "release" or node is None:
            return False
        props = node.element.props
        on_adjust = props.get("on_adjust")
        if ev.button in DIRECTIONS:
            if on_adjust:
                mode = props.get("adjust", "x")
                if mode == "x" and ev.button in ("LEFT", "RIGHT"):
                    on_adjust(1 if ev.button == "RIGHT" else -1, held("Y"))
                    return True
                if mode == "hold" and held("A"):
                    on_adjust({"RIGHT": 1, "LEFT": -1, "UP": 5, "DOWN": -5}[ev.button], held("Y"))
                    return True
            return self.move_focus(ev.button)
        if ev.button == "A" and ev.kind == "press" and props.get("on_press"):
            props["on_press"]()
            return True
        return False


# ---------------------------------------------------------------------------
# styles
# ---------------------------------------------------------------------------
_STATE_ORDER = ("active", "focus", "disabled")


def resolve_style(t, props: dict, states) -> dict:
    """Class styles, then their state variants, then inline `style` dicts,
    then style props given directly (`Box(gap="md")`). Later wins."""
    out: dict = {}
    sheet = t.styles
    spec = props.get("style")
    items = spec if isinstance(spec, (list, tuple)) else (spec,)
    active = [s for s in _STATE_ORDER if s in states]
    for item in items:
        if isinstance(item, str):
            for name in item.split():
                base = sheet.get(name)
                if base:
                    out.update(base)
                for st in active:
                    variant = sheet.get(f"{name}:{st}")
                    if variant:
                        out.update(variant)
        elif isinstance(item, dict):
            out.update((k, v) for k, v in item.items() if not k.startswith(":"))
            for st in active:
                variant = item.get(":" + st)
                if variant:
                    out.update(variant)
    for k in STYLE_KEYS:
        if k in props:
            out[k] = props[k]
    return out


def _padding(t, v) -> tuple:
    """-> (top, right, bottom, left). Accepts one value, [vertical,
    horizontal] or [top, right, bottom, left]; each a number or a token."""
    if v is None:
        return (0, 0, 0, 0)
    if not isinstance(v, (list, tuple)):
        d = t.dim(v)
        return (d, d, d, d)
    if len(v) == 2:
        a, b = t.dim(v[0]), t.dim(v[1])
        return (a, b, a, b)
    if len(v) == 4:
        return tuple(t.dim(x) for x in v)
    raise ValueError(f"padding takes 1, 2 or 4 values, got {v!r}")


def _ground(surf, r, bg, back) -> None:
    """What lies under everything in `r`: the theme's backdrop, else its flat background."""
    if back is None:
        surf.fill(bg, r)
    else:
        surf.blit(back, r, area=r)


def _corners(surf, r, rgb, arm: int, width: int) -> None:
    """Four L-shaped brackets on a box's corners (a frame that only marks them)."""
    arm = max(2, min(arm, r.width // 2, r.height // 2))
    for x, y, dx, dy in ((r.left, r.top, 1, 1), (r.right - 1, r.top, -1, 1),
                         (r.left, r.bottom - 1, 1, -1), (r.right - 1, r.bottom - 1, -1, -1)):
        hx = x if dx > 0 else x - arm + 1
        vy = y if dy > 0 else y - arm + 1
        pygame.draw.rect(surf, rgb, (hx, y if dy > 0 else y - width + 1, arm, width))
        pygame.draw.rect(surf, rgb, (x if dx > 0 else x - width + 1, vy, width, arm))


_glow_cache: dict = {}


def _glow_box(surf, r, rgb) -> None:
    """Three faint rings inside a box's edge, brightest at the edge."""
    key = (r.width, r.height, rgb)
    img = _glow_cache.get(key)
    if img is None:
        if len(_glow_cache) > 64:
            _glow_cache.clear()
        img = pygame.Surface((r.width, r.height), pygame.SRCALPHA)
        for i, a in enumerate((70, 38, 18)):
            pygame.draw.rect(img, (*rgb, a), (i, i, r.width - 2 * i, r.height - 2 * i), 1)
        _glow_cache[key] = img
    surf.blit(img, r)
