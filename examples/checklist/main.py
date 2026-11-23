"""Checklist -- a Pocketry app with no sound in it.

It uses only pocketry.core, so it contains no native code and runs on any
machine pygame does. It also shows the service pattern: a plain object that
owns some data, saves it into project files, and that components watch.

Run it on a desktop with:  python3 examples/checklist/main.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))

from pocketry.core import App  # noqa: E402
from pocketry.core.ui import List, Screen, Text, TextEntry, component, use_app, use_state, use_watch  # noqa: E402


class Tasks:
    """The app's data. `version` goes up on every change so components can watch it."""

    def __init__(self, app):
        self.items = [["CHARGE THE HANDHELD", True], ["BUILD SOMETHING", False]]
        self.version = 0
        app.provide("tasks", self)
        app.project_part("tasks", lambda: self.items, self._load)

    def _load(self, stored) -> None:
        self.items = [[str(text), bool(done)] for text, done in stored]
        self.version += 1

    def add(self, text: str) -> None:
        self.items.append([text, False])
        self.version += 1

    def toggle(self, i: int) -> None:
        self.items[i][1] = not self.items[i][1]
        self.version += 1

    def remove(self, i: int) -> None:
        del self.items[i]
        self.version += 1


@component
def Checklist():
    app = use_app()
    tasks = app.service("tasks")
    use_watch(lambda: tasks.version)                 # re-render when the data changes
    project = use_watch(lambda: app.project_name)
    row, set_row = use_state(0)
    row = min(row, max(0, len(tasks.items) - 1))
    left = sum(1 for _text, done in tasks.items if not done)

    def on_button(ev) -> bool:
        if ev.kind != "press":
            return False
        if ev.button == "X":
            app.push(TextEntry("New task", "", tasks.add))
        elif ev.button == "Y" and tasks.items:
            tasks.remove(row)
        elif ev.button == "START":
            app.open_menu()
        else:
            return False
        return True

    return Screen(Text(f"{left} to do, {len(tasks.items) - left} done", style="caption"),
                  List([(text, "DONE" if done else "", "folder" if done else "") for text, done in tasks.items],
                       index=row, on_change=set_row, on_select=tasks.toggle, empty="(nothing to do)"),
                  title=project, hints="A tick   X add   Y remove   START menu", on_button=on_button)


def main() -> None:
    app = App("Checklist", HERE)
    Tasks(app)
    app.run(Checklist())


if __name__ == "__main__":
    main()
