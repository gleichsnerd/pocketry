"""Project bundles: a project and every file it uses, in one zip — to carry a
set from the desktop to the handheld (or back) on a card or a cable.

    path = app.export_bundle()               # projects/<name> bundle.zip
    app.import_bundle(path)                  # unpacked into imported/<name>/ and loaded

A bundle holds project.json and files/. Export goes through the project as
saved: any text in it naming a file that exists (relative to the app, or a
full path) is copied in and the text rewritten to "bundle:files/<name>".
Import puts the files in user/imported/<project>/ (a new folder each time:
nothing already there is replaced), writes the paths back as the app's own,
saves the project among the others and loads it. A file that appears twice
is stored once. Nothing outside files/ is read from a bundle.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path, PurePosixPath

PREFIX = "bundle:"
FORMAT = 1


def safe_name(name) -> str:
    """A project's name as a file's: a bundle comes from anywhere, and "../x" would be written elsewhere."""
    return "".join("-" if c in '/\\\0' else c for c in str(name)).strip(" .") or "project"


def _walk(doc, fn):
    """A copy of a JSON value with every string passed through fn."""
    if isinstance(doc, dict):
        return {k: _walk(v, fn) for k, v in doc.items()}
    if isinstance(doc, list):
        return [_walk(v, fn) for v in doc]
    if isinstance(doc, str):
        return fn(doc)
    return doc


def export(app, doc: dict, path) -> Path:
    path = Path(path)
    files: dict[Path, str] = {}   # real file -> its name in the bundle
    used: set[str] = set()

    def take(text: str) -> str:
        if not text or len(text) > 1024 or "\n" in text:
            return text
        try:
            real = app.resolve(text)
            if not real.is_file():
                return text
            real = real.resolve()
        except (OSError, ValueError):
            return text
        if real not in files:
            name, n = real.name, 2
            while name.lower() in used:
                name = f"{real.stem} {n}{real.suffix}"
                n += 1
            used.add(name.lower())
            files[real] = name
        return f"{PREFIX}files/{files[real]}"

    packed = _walk(doc, take)
    packed["bundle"] = FORMAT
    tmp = path.with_suffix(path.suffix + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(packed, indent=1))
        for real, name in files.items():
            z.write(real, f"files/{name}")
    tmp.replace(path)
    return path


def unpack(app, path) -> tuple[dict, Path]:
    """The project in a bundle, its files written out; (doc, folder)."""
    try:
        packed = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ValueError("not a bundle: the zip is damaged") from None
    with packed as z:
        try:
            doc = json.loads(z.read("project.json"))
        except KeyError:
            raise ValueError("not a bundle: no project.json") from None
        if not isinstance(doc, dict) or doc.get("bundle", 0) > FORMAT:
            raise ValueError("a bundle from a newer version")
        name = safe_name(doc.get("name") or Path(path).stem)
        doc["name"] = name
        base = app.user_dir / "imported"
        folder, n = base / name, 2
        while folder.exists():
            folder = base / f"{name} {n}"
            n += 1
        folder.mkdir(parents=True)
        for info in z.infolist():
            p = PurePosixPath(info.filename)
            if info.is_dir() or len(p.parts) != 2 or p.parts[0] != "files" or p.name in ("", ".", ".."):
                continue   # only plain files directly under files/
            (folder / p.name).write_bytes(z.read(info))

    def put_back(text: str) -> str:
        if text.startswith(PREFIX + "files/"):
            local = folder / PurePosixPath(text[len(PREFIX):]).name
            return app.relative(local)
        return text

    doc = _walk(doc, put_back)
    doc.pop("bundle", None)
    return doc, folder
