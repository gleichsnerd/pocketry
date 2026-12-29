"""The sample library: every sample in the app's folders, indexed once and
kept up to date, with an overview waveform, length and level for each,
favourites, recently used, search, and auditioning.

    lib = audio.library                    # made by Audio
    lib.scan()                             # on a thread at start; again whenever you like
    for info in lib.query("kick", favorites=True):
        print(info.name, info.seconds)
    lib.audition(info)                     # hear it, outside the mixer
    lib.toggle_favorite(info)

Only new or changed files are read on a rescan (size and time decide).
The index is a JSON file in the user folder, written atomically; what the
user said about a file (favourite, last used) is kept apart from what was
measured, so a damaged or outdated index costs a rescan, never favourites.

Samples are identified by root and relative path ("samples:drums/kick.wav"),
so a library survives the app folder moving. Renaming a file loses its
favourite mark, as it would in any folder-based browser.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ...core.files import write_json_atomic
from .samples import EXTENSIONS, load_sample

log = logging.getLogger("pocketry")

BINS = 256            # overview columns stored per sample
VERSION = 2           # of the measured part of the index; a change means a rescan
RECENT = 32           # recently used samples remembered
LIBRARY_ROOTS = ("factory", "samples", "recordings", "bounces")


@dataclass
class SampleInfo:
    key: str                  # "root:relative/path.wav"
    path: Path
    root: str
    folder: str               # relative folder inside the root, "" at the top
    name: str
    size: int = 0
    mtime: float = 0.0
    seconds: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    peak_db: float = -120.0
    peaks: bytes = b""        # BINS pairs of signed bytes: min, max
    error: str = ""           # set when the file could not be read
    pitch: float | None = None  # MIDI note, fractional, when the sound has a clear one
    pitch_confidence: float = 0.0
    favorite: bool = False
    used: float = 0.0         # when it was last loaded into a module (time.time())
    tags: tuple = ()          # words the user gave it: "kick", "dusty", "mine"

    def overview(self, columns: int) -> list[tuple[float, float]]:
        """(min, max) per column, for a Waveform of any width."""
        if not self.peaks or columns < 1:
            return []
        n = len(self.peaks) // 2
        out = []
        for c in range(columns):
            i = min(n - 1, c * n // columns)
            lo, hi = self.peaks[2 * i], self.peaks[2 * i + 1]
            out.append(((lo - 256 if lo > 127 else lo) / 127.0, (hi - 256 if hi > 127 else hi) / 127.0))
        return out


def _folder(rel: str) -> str:
    parent = Path(rel).parent.as_posix()
    return "" if parent == "." else parent


def _measure(path: Path) -> dict:
    sample = load_sample(path)
    pairs = sample.peaks(BINS)
    raw = bytearray()
    top = 0.0
    for lo, hi in pairs:
        raw.append(max(-127, min(127, round(lo * 127))) & 0xFF)
        raw.append(max(-127, min(127, round(hi * 127))) & 0xFF)
        top = max(top, abs(lo), abs(hi))
    from .pitch import detect
    found = detect(sample)
    return {"seconds": round(sample.seconds, 4), "rate": sample.sample_rate, "channels": sample.channels,
            "peak_db": round(20 * math.log10(top), 2) if top > 0 else -120.0, "peaks": raw.hex(),
            "pitch": round(found.note, 3) if found else None, "pconf": found.confidence if found else 0.0}


class SampleLibrary:
    def __init__(self, files, index_path, roots=LIBRARY_ROOTS, engine=None):
        """`files` is the app's FileStore; `roots` the labels of its roots to
        index (USB sticks are browsed, not indexed). `engine` is needed only
        for auditioning."""
        self.files = files
        self.index_path = Path(index_path)
        self.root_labels = tuple(roots)
        self.engine = engine
        self.version = 0          # bumped whenever the listing changes: components watch it
        self.scanning = False
        self.progress = (0, 0)    # files measured, files to measure, during a scan
        self._lock = threading.RLock()
        self._items: dict[str, SampleInfo] = {}
        self._measured: dict[str, dict] = {}   # key -> {"size", "mtime", ...measurements}
        self._user: dict[str, dict] = {}       # key -> {"favorite", "used"}
        self._auditioning = None               # (key, Sample) being heard
        self._thread = None
        self._again: list = []                 # scans asked for while one ran
        self._load_index()

    # -- the index file --------------------------------------------------------
    def _load_index(self) -> None:
        import json
        try:
            data = json.loads(self.index_path.read_text())
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if data.get("version") == VERSION and isinstance(data.get("measured"), dict):
            self._measured = data["measured"]
        if isinstance(data.get("user"), dict):
            self._user = data["user"]

    def save(self) -> None:
        with self._lock:
            data = {"version": VERSION, "measured": dict(self._measured), "user": dict(self._user)}
        try:
            write_json_atomic(self.index_path, data)
        except OSError as exc:
            log.warning("library index: %s", exc)

    # -- scanning ----------------------------------------------------------------
    def roots(self) -> dict[str, Path]:
        return {label: path for label, path in self.files.roots.items() if label in self.root_labels}

    def _walk(self) -> list[tuple[str, str, Path, os.stat_result]]:
        found = []
        for label, root in self.roots().items():
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                for name in sorted(filenames):
                    if name.startswith(".") or Path(name).suffix.lower() not in EXTENSIONS:
                        continue
                    path = Path(dirpath) / name
                    try:
                        st = path.stat()
                    except OSError:
                        continue
                    rel = path.relative_to(root).as_posix()
                    found.append((f"{label}:{rel}", label, path, st))
        return found

    def scan(self, background: bool = False, done=None):
        """Bring the index up to date with the folders. Unchanged files are
        not read again. With `background`, runs on a thread and calls
        `done(count)` at the end; returns at once."""
        if not background:
            return self._scan()
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self._again.append(done)  # one is under way: it goes round once more
                return None

            def run():
                callbacks = [done]
                while True:
                    try:
                        count = self._scan()
                    except Exception:  # a scan must never take the app down
                        log.exception("library scan")
                        count = 0
                    for fn in callbacks:
                        if fn:
                            fn(count)
                    with self._lock:
                        if not self._again:
                            self._thread = None   # whoever asks from here on starts another
                            return
                        callbacks, self._again = self._again, []

            self._thread = threading.Thread(target=run, name="pk-library", daemon=True)
            self._thread.start()
        return None

    def close(self, timeout: float = 5.0) -> None:
        """Wait for a scan under way to finish (the app is shutting down)."""
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout)

    def _scan(self) -> int:
        with self._lock:
            if self.scanning:
                return len(self._items)
            self.scanning = True
        try:
            found = self._walk()
            todo = []
            items = {}
            for key, label, path, st in found:
                m = self._measured.get(key)
                if not (m and m.get("size") == st.st_size and m.get("mtime") == st.st_mtime):
                    todo.append((key, path, st))
                items[key] = (label, path, st)
            self.progress = (0, len(todo))
            # list what is already known straight away; new files appear as they are measured
            self._publish(items)
            last_save = time.monotonic()
            for n, (key, path, st) in enumerate(todo, 1):
                try:
                    m = _measure(path)
                except Exception as exc:  # noqa: BLE001 - one odd file mustn't hide the rest
                    m = {"error": (str(exc) or type(exc).__name__)[:200]}
                m.update(size=st.st_size, mtime=st.st_mtime)
                with self._lock:
                    self._measured[key] = m
                self.progress = (n, len(todo))
                if time.monotonic() - last_save > 2.0 or n == len(todo):
                    self._publish(items)
                    self.save()
                    last_save = time.monotonic()
            with self._lock:  # forget measurements of files that are gone; favourites stay
                for key in [k for k in self._measured if k not in items]:
                    del self._measured[key]
            self._publish(items)
            if not todo:
                self.save()
            return len(self._items)
        finally:
            self.progress = (0, 0)
            self.scanning = False

    def _publish(self, items: dict) -> None:
        with self._lock:
            out = {}
            for key, (label, path, st) in items.items():
                m = self._measured.get(key, {})
                u = self._user.get(key, {})
                rel = key.split(":", 1)[1]
                out[key] = SampleInfo(
                    key=key, path=path, root=label, folder=_folder(rel), name=Path(rel).name, size=st.st_size,
                    mtime=st.st_mtime, seconds=m.get("seconds", 0.0), sample_rate=m.get("rate", 0),
                    channels=m.get("channels", 0), peak_db=m.get("peak_db", -120.0),
                    peaks=bytes.fromhex(m.get("peaks", "")), error=m.get("error", ""),
                    pitch=m.get("pitch"), pitch_confidence=m.get("pconf", 0.0),
                    favorite=bool(u.get("favorite")), used=float(u.get("used", 0.0)),
                    tags=tuple(u.get("tags", ())))
            if out != self._items:  # an unchanged listing repaints nothing
                self._items = out
                self.version += 1

    # -- finding -------------------------------------------------------------------
    def __len__(self) -> int:
        return len(self._items)

    def get(self, key_or_path) -> SampleInfo | None:
        with self._lock:
            if isinstance(key_or_path, str) and key_or_path in self._items:
                return self._items[key_or_path]
            key = self.key_of(key_or_path)
            return self._items.get(key) if key else None

    def key_of(self, path) -> str | None:
        """The library key of a file, if it lies in an indexed root."""
        try:
            p = Path(path).resolve()
        except OSError:
            return None
        for label, root in self.roots().items():
            try:
                return f"{label}:{p.relative_to(root).as_posix()}"
            except ValueError:
                continue
        return None

    def query(self, text: str = "", root: str | None = None, folder: str | None = None,
              favorites: bool = False, recent: bool = False, sort: str = "name",
              tag: str | None = None) -> list[SampleInfo]:
        """Samples matching every condition given. `text` matches words in
        the name and folder, in any order ("kick 808"). `sort` is "name",
        "length" or "recent" (recent=True sorts by recency and keeps only
        samples that have been used)."""
        words = text.lower().split()
        with self._lock:
            items = list(self._items.values())
        out = []
        for info in items:
            if root is not None and info.root != root:
                continue
            if folder is not None and info.folder != folder:
                continue
            if favorites and not info.favorite:
                continue
            if recent and not info.used:
                continue
            if tag is not None and tag.lower() not in info.tags:
                continue
            hay = f"{info.folder}/{info.name} {' '.join(info.tags)}".lower()
            if any(w not in hay for w in words):
                continue
            out.append(info)
        if recent or sort == "recent":
            out.sort(key=lambda i: -i.used)
            if recent:
                out = out[:RECENT]
        elif sort == "length":
            out.sort(key=lambda i: (i.seconds, i.name.lower()))
        else:
            out.sort(key=lambda i: (i.root, i.folder.lower(), i.name.lower()))
        return out

    # -- what the user says about a sample ---------------------------------------
    def _set_user(self, info: SampleInfo, **values) -> None:
        with self._lock:
            entry = dict(self._user.get(info.key, {}))
            entry.update(values)
            self._user[info.key] = {k: (list(v) if isinstance(v, tuple) else v) for k, v in entry.items() if v}
            if not self._user[info.key]:
                del self._user[info.key]
            for k, v in values.items():
                setattr(self._items.get(info.key, info), k, v)
            self.version += 1
        self.save()

    def set_favorite(self, info: SampleInfo, on: bool) -> None:
        self._set_user(info, favorite=bool(on))

    def set_tags(self, info: SampleInfo, tags) -> tuple:
        """Replace a sample's tags: words, lower case, each once."""
        clean = []
        for t in tags:
            for word in str(t).lower().replace(",", " ").split():
                if word not in clean:
                    clean.append(word)
        self._set_user(info, tags=tuple(clean))
        return info.tags

    def add_tags(self, info: SampleInfo, text: str) -> tuple:
        return self.set_tags(info, list(info.tags) + [text])

    def all_tags(self) -> list[str]:
        """Every tag in use, most used first."""
        counts: dict = {}
        with self._lock:
            for info in self._items.values():
                for t in info.tags:
                    counts[t] = counts.get(t, 0) + 1
        return sorted(counts, key=lambda t: (-counts[t], t))

    def toggle_favorite(self, info: SampleInfo) -> bool:
        self.set_favorite(info, not info.favorite)
        return info.favorite

    def mark_used(self, path) -> None:
        """Note that a file was loaded (the Audio service calls this)."""
        info = self.get(path)
        if info is not None:
            self._set_user(info, used=time.time())
            if len([u for u in self._user.values() if u.get("used")]) > RECENT * 4:
                self._trim_recent()

    def _trim_recent(self) -> None:
        with self._lock:
            used = sorted((u["used"], k) for k, u in self._user.items() if u.get("used"))
            for _t, k in used[:-RECENT]:
                self._user[k].pop("used", None)
                if not self._user[k]:
                    del self._user[k]

    # -- auditioning ---------------------------------------------------------------
    def audition(self, info: SampleInfo, gain: float = 0.7, done=None) -> None:
        """Play a sample once, outside the mixer. The file is read on a
        thread (the previous one stops at once); `done(error or None)`."""
        if self.engine is None:
            raise RuntimeError("the library has no engine to audition with")
        self.engine.stop_audition()
        self._auditioning = (info.key, None)

        def run():
            try:
                sample = load_sample(info.path)
            except (OSError, ValueError, EOFError) as exc:
                if done:
                    done(exc)
                return
            if self._auditioning and self._auditioning[0] == info.key:  # not moved on meanwhile
                self._auditioning = (info.key, sample, time.monotonic())
                self.engine.audition(sample.data, sample.frames, sample.sample_rate, gain)
            if done:
                done(None)

        threading.Thread(target=run, name="pk-audition", daemon=True).start()

    def stop_audition(self) -> None:
        self._auditioning = None
        if self.engine is not None:
            self.engine.stop_audition()

    @property
    def auditioning(self) -> str | None:
        """The key of the sample being heard, or None."""
        a = self._auditioning
        if a is None or self.engine is None:
            return None
        if len(a) > 2 and self.engine.audition_position is None and time.monotonic() - a[2] > 0.25:
            return None  # it played to the end (the grace covers the device not having started it yet)
        return a[0]

    def audition_position(self) -> float | None:
        return None if self.engine is None else self.engine.audition_position
