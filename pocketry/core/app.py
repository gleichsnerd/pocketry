"""The application shell: display, input, files, themes, screens, projects
and the main loop. It knows nothing about sound.

    from pocketry.core import App
    app = App("Notes", app_dir)
    app.run(MyScreen())

Other layers attach to an app as services, by composition:

    from pocketry.audio import Audio
    audio = Audio(app)            # adds an engine, MIDI, menu items, meters

A service uses the hooks below to take part in the app's life: saving into
project files, adding menu items and header widgets, running each frame.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

import pygame

from . import paint
from . import theme as themes
from . import ui
from .files import FileStore, write_json_atomic
from .history import History
from .input import Input, InputEvent
from .settings import Settings

log = logging.getLogger("pocketry")
PROJECT_FORMAT = 1


class App:
    def __init__(self, name: str, app_dir, fps: int = 60, theme=None, reopen_last: bool = True):
        self.name = name
        self.slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "app"
        self.app_dir = Path(app_dir).resolve()
        self.user_dir = self.app_dir / "user"
        self.user_dir.mkdir(parents=True, exist_ok=True)
        # the app's log; force=True closes one an earlier App in this process left open
        logging.basicConfig(filename=str(self.user_dir / f"{self.slug}.log"), filemode="w", force=True,
                            level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        self._log_handlers = list(logging.getLogger().handlers)
        self.fps = fps
        self.headless = bool(os.environ.get("PK_MAX_FRAMES"))
        self.settings = Settings(self.user_dir / "settings.json")
        self.history = History()
        self.reopen_last = reopen_last
        # hold Y and press one of these: undo / redo (also Ctrl+Z, Ctrl+Shift+Z, Ctrl+Y)
        self.undo_buttons = {"L1": "undo", "R1": "redo"}
        self.undo_modifier = "Y"

        # Only the subsystems we use: pygame.init() would also open the
        # mixer and could take the sound device before an audio service does.
        pygame.display.init()
        pygame.font.init()
        pygame.joystick.init()
        on_device = os.path.isdir("/userdata") or bool(os.environ.get("PK_FULLSCREEN"))
        if on_device and not os.environ.get("PK_WINDOWED"):
            self.display = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
        else:
            self.display = pygame.display.set_mode((ui.W * 2, ui.H * 2))
        pygame.display.set_caption(name)
        self.canvas = pygame.Surface((ui.W, ui.H)).convert()  # same pixel format as the display
        self.theme = self._pick_theme(theme)

        self.files = FileStore()
        self.projects_dir = self.files.add_root("projects", self.user_dir / "projects")
        self.input = Input(self.user_dir / "buttons.json")

        self.services: dict = {}
        self.status_items: list = []     # header widgets added by services
        self.project_name = "UNTITLED"
        self._project_parts: dict = {}   # key -> (dump, load)
        self._menu_providers: list = []
        self._start_hooks: list = []
        self._frame_hooks: list = []
        self._shutdown_hooks: list = []

        from .autosave import Autosave, battery
        self.autosave = Autosave(self)   # unsaved work kept every 45 s: see core/autosave.py
        if battery() is not None:        # a handheld: its charge in the header
            self.status_items.append(lambda: ui.BatteryStatus())

        self.screens: list[ui.Tree] = []  # one mounted tree per open screen
        self.running = True
        self._toast = ("", 0.0)
        self._script = [b for b in os.environ.get("PK_SCRIPT", "").split(",") if b]
        self.frame_no = 0
        self.spent = [0.0, 0.0, 0.0]    # seconds so far: working out what's new, drawing it, putting it on the display
        self.presented: list = []       # canvas rectangles pushed to the display last frame
        self._shown = None              # the screen the canvas currently shows
        self._toast_shown = None        # (message, rect) of the toast on the canvas
        self._full_present = bool(os.environ.get("PK_FULL_PRESENT"))
        self._debug_paint = bool(os.environ.get("PK_DEBUG_PAINT"))
        self._stats_at = 0.0
        if getattr(self, "_theme_error", ""):
            self.toast("Theme error, using default", 4.0)

    def _pick_theme(self, theme):
        """PK_THEME, then the theme the user last chose (settings), then the
        `theme` argument (a Theme or a path), then theme.json beside main.py,
        then the built-in default."""
        chosen = self.settings.get("theme")
        if chosen and not Path(self.resolve(chosen)).is_file():
            chosen = None
        choice = os.environ.get("PK_THEME") or (self.resolve(chosen) if chosen else None) or theme
        if choice is None and (self.app_dir / "theme.json").is_file():
            choice = self.app_dir / "theme.json"
        try:
            if isinstance(choice, themes.Theme):
                return themes.use(choice)
            if choice is not None:
                p = Path(choice)
                return themes.use(themes.Theme.load(p if p.is_absolute() or p.is_file() else self.app_dir / p))
        except themes.ThemeError as exc:
            log.warning("theme not loaded, using the default: %s", exc)
            self._theme_error = str(exc)
        return themes.use(themes.Theme())

    def set_theme(self, theme) -> None:
        """Switch theme while running (a Theme, or a path to a theme file,
        which is remembered for next time)."""
        self.theme = themes.use(theme if isinstance(theme, themes.Theme) else themes.Theme.load(theme))
        if not isinstance(theme, themes.Theme):
            self.settings["theme"] = self.relative(theme)
        self._toast_shown = None  # redraw any toast in the new colours

    # -- services and the hooks they use --------------------------------------
    def provide(self, name: str, service) -> None:
        """Register a service under a name. It is then reachable as
        `app.service(name)` and, for convenience, as `app.<name>`."""
        if name in self.services:
            raise ValueError(f"a service called '{name}' is already attached")
        if hasattr(self, name):
            raise ValueError(f"'{name}' would hide an App attribute; pick another name")
        self.services[name] = service
        setattr(self, name, service)

    def service(self, name: str):
        try:
            return self.services[name]
        except KeyError:
            raise LookupError(f"this app has no '{name}' service. Attach one before running, "
                              f"e.g. `from pocketry.{name} import ...`") from None

    def project_part(self, key: str, dump, load) -> None:
        """Take part in project files. `dump()` returns JSON-able data saved
        under `key`; `load(data)` restores it."""
        self._project_parts[key] = (dump, load)

    def add_menu(self, provider) -> None:
        """`provider()` returns [(label, callback)] to show in the main menu."""
        self._menu_providers.append(provider)

    def remove_menu(self, provider) -> None:
        if provider in self._menu_providers:
            self._menu_providers.remove(provider)

    def add_status(self, make) -> None:
        """`make()` returns an element shown at the right of the header."""
        self.status_items.append(make)

    def on_start(self, fn) -> None:
        self._start_hooks.append(fn)

    def on_frame(self, fn) -> None:
        self._frame_hooks.append(fn)

    def on_shutdown(self, fn) -> None:
        self._shutdown_hooks.append(fn)

    # -- projects ----------------------------------------------------------
    def relative(self, path) -> str:
        """A path as stored in project files: relative to the app if inside it."""
        p = Path(path).resolve()
        try:
            return str(p.relative_to(self.app_dir))
        except ValueError:
            return str(p)

    def resolve(self, stored: str) -> Path:
        return Path(stored) if os.path.isabs(stored) else self.app_dir / stored

    def _doc(self) -> dict:
        doc = {"format": PROJECT_FORMAT, "app": self.name, "name": self.project_name}
        for key, (dump, _load) in self._project_parts.items():
            doc[key] = dump()
        return doc

    def export_bundle(self, path=None) -> Path:
        """The project and every file it uses in one zip (see core/bundle.py),
        by default "<name> bundle.zip" among the projects. Returns its path."""
        from . import bundle
        if path is None:
            path = self.files.unique(self.projects_dir, f"{self.project_name} bundle", ".zip")
        out = bundle.export(self, self._doc(), path)
        self.toast(f"Bundled {self.project_name}")
        return out

    def import_bundle(self, path) -> Path:
        """Unpack a bundle (its files into user/imported/), save its project
        among the others and load it. Returns the project file."""
        from . import bundle
        doc, _folder = bundle.unpack(self, path)
        name = str(doc.get("name") or Path(path).stem)
        target = self.files.unique(self.projects_dir, name, ".json")
        doc["name"] = target.stem
        write_json_atomic(target, doc)
        self.load(target)
        return target

    def save(self, name: str | None = None) -> Path:
        """Write the project file and return its path."""
        if name:
            self.project_name = name
        doc = self._doc()
        path = self.projects_dir / f"{self.project_name}.json"
        write_json_atomic(path, doc)
        self.autosave.clear()
        self.settings["last_project"] = self.relative(path)
        self.toast(f"Saved {self.project_name}")
        return path

    def load(self, path) -> None:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or doc.get("format", 0) > PROJECT_FORMAT:
            raise ValueError("unsupported project file")
        self._load_parts(doc)
        self.history.clear()
        self.autosave.dirty = False   # just loaded: nothing to keep yet
        if self.settings.get("open_unsaved"):
            self.settings["open_unsaved"] = None
        self.project_name = Path(path).stem
        self.settings["last_project"] = self.relative(path)
        self.toast(f"Loaded {self.project_name}")

    def _load_parts(self, doc: dict) -> None:
        """Hand each part its share of a project. One it can't make sense of
        puts them all back as they were, and is a ValueError."""
        damage = (ValueError, KeyError, TypeError, AttributeError, IndexError)
        was = {}
        for key, (dump, _load) in self._project_parts.items():
            if key in doc:
                try:
                    was[key] = dump()
                except damage:   # nothing there to keep yet
                    pass
        with self.history.paused():  # loading is not an edit
            try:
                for key, (_dump, load) in self._project_parts.items():
                    if key in doc:  # a part that is missing from an older file is simply left alone
                        load(doc[key])
            except damage as exc:
                log.warning("damaged project", exc_info=True)
                for key, (_dump, load) in self._project_parts.items():
                    if key in was:
                        load(was[key])
                raise ValueError(f"the file is damaged ({exc})") from exc

    def reopen_last_project(self) -> bool:
        """Load the project last saved or loaded, if it is still there. `run`
        does this at start unless the app was made with reopen_last=False."""
        last = self.settings.get("last_project")
        name = self.settings.get("open_unsaved")
        if name and self._project_parts and not (last and self.resolve(last).stem == name and self.resolve(last).is_file()):
            try:       # one that was never saved, or not the one saved last
                if self.autosave.recover(self.autosave.path(name)):
                    self.project_name = name
                    self.toast(f"{name}, as you left it (not saved yet)", 4.0)
                    return True
            except (OSError, ValueError) as exc:
                log.warning("autosave of %s: %s", name, exc)
        if last and self._project_parts and self.resolve(last).is_file():
            path = self.resolve(last)
            self._load_guarded(path)
            auto = self.autosave.newer_than(path)
            if auto is not None:
                try:
                    self.autosave.recover(auto)
                    self.toast(f"Recovered unsaved changes to {self.project_name}", 4.0)
                except (OSError, ValueError) as exc:
                    log.warning("autosave of %s: %s", path.name, exc)
            return True
        return False

    # -- undo ----------------------------------------------------------------
    def undo(self) -> None:
        try:
            label = self.history.undo()
        except Exception as exc:  # noqa: BLE001 - what it would bring back may be gone: no reason to close the app
            log.exception("undo")
            self.toast(f"Cannot undo: {exc}", 4.0)
            return
        self.toast(f"Undo {label}" if label else "Nothing to undo")

    def redo(self) -> None:
        try:
            label = self.history.redo()
        except Exception as exc:  # noqa: BLE001
            log.exception("redo")
            self.toast(f"Cannot redo: {exc}", 4.0)
            return
        self.toast(f"Redo {label}" if label else "Nothing to redo")

    # -- screens -----------------------------------------------------------
    @property
    def top(self):
        return self.screens[-1] if self.screens else None

    def push(self, element) -> None:
        """Open a screen on top of the current one. The screen underneath
        keeps its state and reappears when this one is popped."""
        self.screens.append(ui.Tree(element, self))

    def pop(self) -> None:
        if self.screens:
            self.screens.pop().unmount()

    def toast(self, message: str, seconds: float = 2.0) -> None:
        self._toast = (message, time.monotonic() + seconds)

    def quit(self) -> None:
        self.running = False

    # -- main menu -----------------------------------------------------------
    def open_menu(self) -> None:
        items = []
        if self.history.can_undo:
            items.append((f"Undo {self.history.undo_label}", lambda: self.undo() or True))
        if self.history.can_redo:
            items.append((f"Redo {self.history.redo_label}", lambda: self.redo() or True))
        if self._project_parts:
            items += [
                ("Save project", lambda: self._guarded(self.save) and None),  # None: close the menu
                ("Save as...", lambda: self.push(ui.TextEntry("Save as", self.project_name,
                                                                      lambda name: self._guarded(lambda: self.save(name)))) or True),
                ("Load project", lambda: self.push(ui.FileBrowser(
                    "Load project", self.projects_dir, {".json"}, self._load_guarded)) or True),
                ("Export bundle", lambda: self._guarded(self.export_bundle) and None),
                *([("Recover autosave", lambda: (self._guarded(self.autosave.recover) and self.toast("Recovered")) and None)]
                  if self.autosave.path().is_file() else []),
                ("Import bundle", lambda: self.push(ui.FileBrowser(
                    "Import bundle", self.projects_dir, {".zip"},
                    lambda p: self._guarded(lambda: self.import_bundle(p)))) or True),
            ]
        for provider in self._menu_providers:
            items += provider()
        items += [
            ("Files", lambda: self.push(ui.FileBrowser("Files")) or True),
            ("Button setup", lambda: self.push(ui.ButtonMapper()) or True),
            ("Quit", self.quit),
        ]
        self.push(ui.Menu(self.name, items))

    def _guarded(self, fn):
        try:
            return fn()
        except (OSError, ValueError, KeyError) as exc:
            self.toast(f"Failed: {exc}", 4.0)
            return None

    def _load_guarded(self, path) -> None:
        try:
            self.load(path)
        except (OSError, ValueError) as exc:
            self.toast(f"Cannot load: {exc}")

    # -- main loop -----------------------------------------------------------
    def run(self, root) -> None:
        self.push(root)
        if self.input.has_joystick and not self.input.mapped and not self.headless:
            self.push(ui.ButtonMapper())
        sys.setswitchinterval(0.001)  # hand the interpreter to other threads promptly
        gc.collect()
        gc.freeze()  # startup objects never need scanning again
        if self.reopen_last:
            self.reopen_last_project()
        for fn in self._start_hooks:
            fn()
        clock = pygame.time.Clock()
        max_frames = int(os.environ.get("PK_MAX_FRAMES", "0"))
        frame = 0
        try:
            while self.running and self.screens:
                clock.tick(self.fps)
                now = time.monotonic()
                began, showing = time.perf_counter(), self.spent[2]
                events = pygame.event.get()
                if any(e.type == pygame.QUIT for e in events):
                    break
                inputs = self.input.poll(events, now)
                for e in events:  # desktop: Ctrl+Z undo, Ctrl+Shift+Z or Ctrl+Y redo
                    if e.type == pygame.KEYDOWN and e.mod & pygame.KMOD_CTRL:
                        if e.key == pygame.K_z:
                            self.redo() if e.mod & pygame.KMOD_SHIFT else self.undo()
                        elif e.key == pygame.K_y:
                            self.redo()
                if self._script and frame % 4 == 2:
                    inputs.append(InputEvent(self._script.pop(0), "press"))
                for ev in inputs:
                    self.handle(ev)
                for fn in self._frame_hooks:
                    fn()
                self.settings.tick(now)
                self.autosave.tick()
                drawing = time.perf_counter()
                self._draw(now)
                self.spent[0] += drawing - began
                self.spent[1] += time.perf_counter() - drawing - (self.spent[2] - showing)
                frame += 1
                if max_frames and frame >= max_frames:
                    shot = os.environ.get("PK_SCREENSHOT")
                    if shot:
                        pygame.image.save(self.canvas, shot)
                    break
        except Exception:
            log.exception("main loop crashed")
            raise
        finally:
            self.shutdown()

    def handle(self, ev) -> None:
        """One button event: the app's own combinations first, then the screen."""
        if ev.button == "MENU" and ev.kind == "press" and self.input.held("SELECT"):
            self.running = False
        elif ev.kind == "press" and ev.button in self.undo_buttons and self.input.held(self.undo_modifier):
            self.undo() if self.undo_buttons[ev.button] == "undo" else self.redo()
        elif self.top:
            self.top.dispatch(ev, self.input.held)

    def _draw(self, now: float) -> None:
        """Update the canvas and push only what changed to the display."""
        self.frame_no += 1
        c = self.canvas
        area = c.get_rect()
        top = self.top
        switched = top is not self._shown  # a screen opened or closed: the canvas is stale
        self._shown = top
        if top:
            rects = top.frame(c, area, force=switched)
            if self.top is not top:  # the screen closed itself while updating
                return self._draw(now)
        else:
            rects = [area] if switched else []
            if switched:
                c.fill(self.theme.color("bg"))
        # the toast is drawn over the screen, so it joins the same bookkeeping
        msg, until = self._toast
        want = (msg, paint.toast_rect(area, msg)) if msg and now < until else None
        changed = want != self._toast_shown
        if changed:
            if self._toast_shown and top and not switched:
                rects += top.repaint(c, self._toast_shown[1])  # clear the old one
            self._toast_shown = want
        if want and (changed or any(r.colliderect(want[1]) for r in rects)):
            paint.toast(c, area, msg)  # new, or something was repainted underneath it
            rects.append(want[1])
        self.presented = rects
        if rects:
            began = time.perf_counter()
            self._present(rects)
            self.spent[2] += time.perf_counter() - began
        if self._debug_paint and now - self._stats_at >= 1.0 and top:
            self._stats_at = now
            log.info("ui stats: %s", dict(top.stats))
            top.stats.clear()

    def _present(self, rects: list) -> None:
        """Scale canvas rectangles up to the display (whole-pixel scaling)."""
        c = self.canvas
        dw, dh = self.display.get_size()
        k = max(1, min(dw // ui.W, dh // ui.H))
        ox, oy = (dw - ui.W * k) // 2, (dh - ui.H * k) // 2
        whole = any(r.contains(c.get_rect()) for r in rects)
        if whole or self._full_present or self._debug_paint:
            self.display.fill((0, 0, 0))
            pygame.transform.scale(c, (ui.W * k, ui.H * k), self.display.subsurface((ox, oy, ui.W * k, ui.H * k)))
            if self._debug_paint:  # outline what was repainted this frame
                for r in rects:
                    pygame.draw.rect(self.display, (255, 0, 255), (ox + r.x * k, oy + r.y * k, r.w * k, r.h * k), 1)
            pygame.display.flip()
            return
        out = []
        for r in rects:
            dst = pygame.Rect(ox + r.x * k, oy + r.y * k, r.w * k, r.h * k)
            pygame.transform.scale(c.subsurface(r), dst.size, self.display.subsurface(dst))
            out.append(dst)
        pygame.display.update(out)

    def close(self) -> None:
        """Close screens and stop services, leaving pygame running."""
        if self.reopen_last:
            self.autosave.save()     # what's not been saved is there next time
        while self.screens:
            self.pop()
        hooks, self._shutdown_hooks = self._shutdown_hooks, []
        for fn in reversed(hooks):  # last attached, first stopped
            try:
                fn()
            except Exception:
                log.exception("a service failed to shut down")
        self.settings.save()
        root = logging.getLogger()
        for h in self._log_handlers:   # let go of the log file (Windows can't delete an open one)
            root.removeHandler(h)
            h.close()
        self._log_handlers = []

    def shutdown(self) -> None:
        try:
            self.close()
        finally:
            pygame.quit()
