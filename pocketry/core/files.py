"""File management for an app's user data: samples, projects, recordings.

Every operation is confined to the roots the app registered, and deleting
moves files into a per-root `.trash` folder so a slip of the thumb on a
handheld is recoverable.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

TRASH = ".trash"
# Places removable storage shows up on Linux handhelds and desktops.
MOUNT_PARENTS = ["/media", "/run/media", "/mnt", "/Volumes"]


@dataclass(frozen=True)
class Entry:
    name: str
    path: Path
    is_dir: bool
    size: int
    mtime: float


class FileError(ValueError):
    pass


class FileStore:
    def __init__(self):
        self.roots: dict[str, Path] = {}

    def add_root(self, label: str, path, create: bool = True) -> Path:
        p = Path(path)
        if create:
            p.mkdir(parents=True, exist_ok=True)
        self.roots[label] = p.resolve()
        return self.roots[label]

    def add_removable(self) -> list[str]:
        """Register mounted removable drives as read sources, e.g. a USB stick."""
        added = []
        for parent in MOUNT_PARENTS:
            base = Path(parent)
            try:
                inside = sorted(base.iterdir()) if base.is_dir() else []
            except OSError:                       # not ours to look in
                continue
            for p in inside:
                try:
                    if p.is_dir() and os.path.ismount(p):
                        label = f"USB:{p.name}"
                        self.roots[label] = p.resolve()
                        added.append(label)
                except OSError:
                    continue
        return added

    # -- safety ------------------------------------------------------------
    def root_of(self, path) -> Path:
        p = Path(path).resolve()
        for root in self.roots.values():
            if p == root or root in p.parents:
                return root
        raise FileError(f"outside the app's folders: {path}")

    def _check_name(self, name: str) -> str:
        name = name.strip()
        if not name or name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
            raise FileError("invalid name")
        return name

    # -- reading -----------------------------------------------------------
    def listdir(self, path, exts=None, show_hidden: bool = False) -> list[Entry]:
        base = Path(path)
        self.root_of(base)
        out = []
        try:
            names = os.listdir(base)
        except OSError as exc:
            raise FileError(str(exc)) from exc
        for name in names:
            if not show_hidden and name.startswith("."):
                continue
            p = base / name
            try:
                st = p.stat()
            except OSError:
                continue
            is_dir = p.is_dir()
            if not is_dir and exts and p.suffix.lower() not in exts:
                continue
            out.append(Entry(name, p, is_dir, 0 if is_dir else st.st_size, st.st_mtime))
        out.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        return out

    def free_bytes(self, path) -> int:
        return shutil.disk_usage(self.root_of(path)).free

    def unique(self, folder, stem: str, ext: str) -> Path:
        """First free name of the form stem.ext, stem 2.ext, stem 3.ext ..."""
        folder = Path(folder)
        self.root_of(folder)
        cand = folder / f"{stem}{ext}"
        n = 2
        while cand.exists():
            cand = folder / f"{stem} {n}{ext}"
            n += 1
        return cand

    # -- changing ----------------------------------------------------------
    def mkdir(self, parent, name: str) -> Path:
        self.root_of(parent)
        p = Path(parent) / self._check_name(name)
        if p.exists():
            raise FileError("already exists")
        p.mkdir()
        return p

    def rename(self, path, new_name: str) -> Path:
        src = Path(path)
        root = self.root_of(src)
        if src.resolve() == root:
            raise FileError("cannot rename a root folder")
        new_name = self._check_name(new_name)
        if src.is_file() and not Path(new_name).suffix:
            new_name += src.suffix  # keep the extension when the user omits it
        dst = src.with_name(new_name)
        if dst.exists():
            raise FileError("already exists")
        src.rename(dst)
        return dst

    def duplicate(self, path) -> Path:
        src = Path(path)
        self.root_of(src)
        dst = self.unique(src.parent, src.stem + " copy", src.suffix)
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        return dst

    def copy_into(self, path, folder) -> Path:
        """Copy a file (for instance from a USB stick) into one of the roots."""
        src, folder = Path(path), Path(folder)
        self.root_of(src)
        self.root_of(folder)
        if not src.is_file():
            raise FileError("only files can be imported")
        if shutil.disk_usage(folder).free < src.stat().st_size + (1 << 20):
            raise FileError("not enough free space")
        dst = self.unique(folder, src.stem, src.suffix)
        shutil.copy2(src, dst)
        return dst

    def delete(self, path) -> Path:
        """Move to the root's .trash folder. Returns the new location."""
        src = Path(path)
        root = self.root_of(src)
        if src.resolve() == root:
            raise FileError("cannot delete a root folder")
        trash = root / TRASH
        trash.mkdir(exist_ok=True)
        dst = trash / f"{int(time.time())}_{src.name}"
        n = 2
        while dst.exists():      # another of that name, deleted within the second
            dst = trash / f"{int(time.time())}_{n}_{src.name}"
            n += 1
        try:
            src.rename(dst)
        except OSError:  # a different filesystem, e.g. a mounted stick
            shutil.move(str(src), str(dst))
        return dst

    def restore(self, trashed, original) -> Path:
        """Put a file back from the trash where it was (or beside, if that
        name has been taken since). Returns where it went."""
        src, dst = Path(trashed), Path(original)
        dst.parent.mkdir(parents=True, exist_ok=True)   # its folder may have gone since
        if dst.exists():
            dst = self.unique(dst.parent, dst.stem, dst.suffix)
        try:
            src.rename(dst)
        except OSError:
            shutil.move(str(src), str(dst))
        return dst

    def empty_trash(self) -> int:
        n = 0
        for root in self.roots.values():
            trash = root / TRASH
            if trash.is_dir():
                for p in trash.iterdir():
                    shutil.rmtree(p) if p.is_dir() else p.unlink()
                    n += 1
        return n


def write_json_atomic(path, doc, indent: int | None = 2) -> None:
    """Write JSON so that a crash or power cut leaves either the old file or
    the new one, never half of one. SD cards and sudden power-off are a bad mix."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, indent=indent))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def human_size(n: int) -> str:
    for unit in ("B", "K", "M", "G"):
        if n < 1024 or unit == "G":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}G"
