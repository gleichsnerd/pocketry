#!/usr/bin/env python3
"""Check that Pocketry's version and its changelog agree, and take a version's notes out.

  python3 tools/release.py                                   # the version has an entry at the top of CHANGELOG.md
  python3 tools/release.py --tag v0.26.0                     # and it's what this tag says
  python3 tools/release.py --tag v0.26.0 --notes notes.md    # and write the entry there

The version is `__version__` in pocketry/__init__.py. CI runs this on every
push; on a tag, a release is only made when all three agree.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = re.compile(r'^__version__ = "(\d+\.\d+\.\d+)"$', re.M)
ENTRY = re.compile(r"^## (\d+\.\d+\.\d+) \((\d{4}-\d\d-\d\d)\)$", re.M)


def version(root: Path = ROOT) -> str:
    found = VERSION.search((root / "pocketry" / "__init__.py").read_text(encoding="utf-8"))
    if not found:
        raise ValueError('pocketry/__init__.py has no __version__ = "x.y.z"')
    return found[1]


def entries(root: Path = ROOT) -> list[tuple[str, str]]:
    """[(version, what it says)], newest first."""
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    heads = list(ENTRY.finditer(text))
    ends = [h.start() for h in heads[1:]] + [len(text)]
    return [(h[1], text[h.end():end].strip()) for h, end in zip(heads, ends)]


def check(root: Path = ROOT, tag: str | None = None) -> str:
    """This version's notes. ValueError: what doesn't agree."""
    v, log = version(root), entries(root)
    if tag is not None and tag != f"v{v}":
        raise ValueError(f"the tag is {tag}, but pocketry/__init__.py says {v}")
    if not log:
        raise ValueError("CHANGELOG.md has no entries (## x.y.z (yyyy-mm-dd))")
    if log[0][0] != v:
        raise ValueError(f"CHANGELOG.md's newest entry is {log[0][0]}, but pocketry/__init__.py says {v}")
    if not log[0][1]:
        raise ValueError(f"CHANGELOG.md says nothing about {v}")
    return log[0][1]


def main() -> None:
    ap = argparse.ArgumentParser(description="Check that the version, the changelog and a tag agree.")
    ap.add_argument("--tag", help="the tag being released, such as v0.26.0")
    ap.add_argument("--notes", type=Path, help="write this version's changelog entry here")
    args = ap.parse_args()
    try:
        notes = check(tag=args.tag)
    except (ValueError, OSError) as exc:
        sys.exit(f"not ready to release: {exc}")
    if args.notes:
        args.notes.write_text(notes + "\n", encoding="utf-8")
    print(f"pocketry {version()}: the version and the changelog agree{' with ' + args.tag if args.tag else ''}")


if __name__ == "__main__":
    main()
