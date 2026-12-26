# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 River Gleichsner and the Prismo contributors
"""Brings Prismo's synth sounds across: reads daw/src/sounds.rs in a Prismo
checkout and writes library.txt beside this file, a sound a line.

    python3 examples/prismo_pocket/make_library.py /path/to/prismo
"""
import re
import subprocess
import sys
from pathlib import Path


def main() -> None:
    root = Path(sys.argv[1])
    src = (root / "daw" / "src" / "sounds.rs").read_text()
    a = src.index("pub const SYNTH")
    rows = re.findall(r'\(\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]*)",?\s*\)', src[a:src.index("\n];", a)])
    if not rows:
        sys.exit("no sounds found: has sounds.rs changed shape?")
    at = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    out = [f"# Prismo's synth sounds (daw/src/sounds.rs at {at.stdout.strip()}), GPL-3.0-or-later. Made by make_library.py."]
    out += ["|".join(r) for r in rows]
    (Path(__file__).resolve().parent / "library.txt").write_text("\n".join(out) + "\n")
    print(f"{len(rows)} sounds")


if __name__ == "__main__":
    main()
