#!/usr/bin/env python3
"""Bundle an app into a zip that installs as a port on KNULLI-style firmware.

  python3 tools/package_port.py examples/drift --name "Drift"

The zip unpacks into the firmware's ports folder as:
  <Name>.sh        launcher shown in the Ports list
  <slug>/          the app and a private copy of the pocketry layers it
                   imports; with the audio layer, the native libraries for
                   the target only
  <slug>/licences/ the licences of what's in it, and NOTICE.txt to say which
                   is whose
An app that uses only pocketry.core contains no native code and runs on any
processor. The device must provide python3 and pygame (KNULLI does).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import licences

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"__pycache__", "user", ".git", "dist"}

LAUNCHER = """#!/bin/sh
# {name} -- built with pocketry {version}
HERE="$(cd "$(dirname "$0")" && pwd)"
APPDIR="$HERE/{slug}"
if [ ! -f "$APPDIR/main.py" ]; then
  echo "{name} is not installed next to this script ($APPDIR)" >&2
  exit 1
fi
cd "$APPDIR" || exit 1
mkdir -p "$APPDIR/user"
export PYTHONPATH="$APPDIR${{PYTHONPATH:+:$PYTHONPATH}}"
# Compiled Python is kept in the app's own writable folder, so only the
# first launch pays for compiling.
export PYTHONPYCACHEPREFIX="$APPDIR/user/pycache"
{run}"""

RUN = """exec python3 "$APPDIR/main.py" > "$APPDIR/user/launch.log" 2>&1
"""
# For an app that says FULL_SPEED = True: a handheld's processor idles along slower than it can go until
# it sees work, and sound is due before it has. The clocks are held up while the app runs, and put back
# as they were when it ends, however it ends. (Where that isn't allowed, nothing changes.)
RUN_FULL_SPEED = """GOVERNORS=""
for g in /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do
  [ -w "$g" ] || continue
  was="$(cat "$g")"
  grep -qw performance "${{g%governor}}available_governors" 2>/dev/null || continue
  GOVERNORS="$GOVERNORS $g=$was"
  echo performance > "$g" 2>/dev/null
done
restore() {{
  for x in $GOVERNORS; do echo "${{x#*=}}" > "${{x%%=*}}" 2>/dev/null; done
  GOVERNORS=""
}}
python3 "$APPDIR/main.py" > "$APPDIR/user/launch.log" 2>&1 &
APP=$!
trap 'kill $APP 2>/dev/null; wait $APP; restore; exit 143' INT TERM HUP
wait $APP
STATUS=$?
restore
exit $STATUS
"""

BENCH_LAUNCHER = """#!/bin/sh
# {name} benchmark -- measures this device and writes user/bench.txt
HERE="$(cd "$(dirname "$0")" && pwd)"
APPDIR="$HERE/{slug}"
cd "$APPDIR" || exit 1
mkdir -p "$APPDIR/user"
export PYTHONPATH="$APPDIR${{PYTHONPATH:+:$PYTHONPATH}}"
export PYTHONPYCACHEPREFIX="$APPDIR/user/pycache"
exec python3 -m pocketry.bench --on-screen --out "$APPDIR/user/bench.txt" \
     --json "$APPDIR/user/bench.json" > "$APPDIR/user/bench.log" 2>&1
"""


def add_tree(z: zipfile.ZipFile, src: Path, arc: str, keep=lambda p: True) -> None:
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if any(part in SKIP_DIRS for part in rel.parts) or not p.is_file() or not keep(rel):
            continue
        z.write(p, f"{arc}/{rel.as_posix()}")


LAYERS = ("core", "audio", "prismo")  # each may use the ones before it


def detect_layers(app: Path) -> list[str]:
    """Which layers the app imports. Core is always included, and a layer
    brings the ones it builds on."""
    text = app_source(app)
    used = [i for i, layer in enumerate(LAYERS) if re.search(rf"\bpocketry\.{layer}\b", text)]
    return list(LAYERS[: max(used, default=0) + 1])


ENGINE_LIBS = {"pocketry", "pk_audio"}  # every audio app needs these


def uses(app: Path) -> list[Path]:
    """What the app takes from outside its folder: a path a line in its
    uses.txt, relative to it. A file is packed beside the app's own; a
    folder is a whole app of its own, packed as demos/<its name>."""
    listed = app / "uses.txt"
    if not listed.is_file():
        return []
    names = [ln.strip() for ln in listed.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    found = [(app / n).resolve() for n in names]
    for p in found:
        if not p.exists():
            sys.exit(f"{listed} names {p}, which isn't there")
    return found


def app_source(app: Path) -> str:
    folders = [app] + [p for p in uses(app) if p.is_dir()]
    files = [p for f in folders for p in f.rglob("*.py") if not any(part in SKIP_DIRS for part in p.relative_to(f).parts)]
    return "\n".join(p.read_text(errors="replace") for p in files + [p for p in uses(app) if p.suffix == ".py"])


def detect_plugins(app: Path) -> set | None:
    """Module libraries the app loads by name, such as {"pk_osc"}. None if a
    load_plugin call is given something other than a plain string: then the
    package carries them all, to be safe."""
    text = app_source(app)
    calls = re.findall(r"load_plugin\(", text)
    names = set(re.findall(r"load_plugin\(\s*[\"']([\w.-]+)[\"']\s*\)", text))
    if re.search(r"\.(speak|sing)\(|speech\.(say|sing)\(", text):
        names.add("pk_chimera")                      # speaking and singing use CHIMERA's library
    return names if len(calls) == len(re.findall(r"load_plugin\(\s*[\"'][\w.-]+[\"']\s*\)", text)) else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("app", help="folder containing main.py")
    ap.add_argument("--name", required=True, help='display name, e.g. "Drift"')
    ap.add_argument("--target", default="linux-aarch64")
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--layers", help="comma-separated layers to include (default: those the app imports)")
    ap.add_argument("--with-bench", action="store_true",
                    help="add a second Ports entry that benchmarks the device (needs the audio layer)")
    args = ap.parse_args()

    app = Path(args.app).resolve()
    if not (app / "main.py").is_file():
        sys.exit(f"{app} has no main.py")
    slug = re.sub(r"[^a-z0-9]+", "-", args.name.lower()).strip("-")
    layers = [x.strip() for x in args.layers.split(",")] if args.layers else detect_layers(app)
    unknown = [x for x in layers if x not in LAYERS]
    if unknown:
        sys.exit(f"unknown layer(s): {', '.join(unknown)}")
    layers = list(LAYERS[: max([LAYERS.index(x) for x in layers], default=0) + 1])  # and what they build on
    if args.with_bench and "audio" not in layers:
        layers.append("audio")
    has_audio = "audio" in layers
    native = ROOT / "pocketry" / "audio" / "_native" / args.target
    if has_audio:
        if not args.no_build:
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_native.py"), "--target", args.target],
                           check=True)
        if not any(native.glob("libpocketry.*")):
            sys.exit(f"no native libraries for {args.target} in {native}")
    plugins = detect_plugins(app)
    if plugins is not None and args.with_bench:
        plugins |= {"pk_grain", "pk_osc", "pk_fx"}  # what the benchmark plays

    run = RUN_FULL_SPEED if re.search(r"^FULL_SPEED = True", app_source(app), re.M) else RUN

    sys.path.insert(0, str(ROOT))
    from pocketry import __version__

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # an app with no native code runs on any processor
    dest = out / f"{slug}-{args.target if has_audio else 'any'}.zip"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo(f"{args.name}.sh")
        info.external_attr = 0o755 << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, LAUNCHER.format(name=args.name, slug=slug, version=__version__, run=run.format()))
        if args.with_bench:
            info = zipfile.ZipInfo(f"{args.name} Benchmark.sh")
            info.external_attr = 0o755 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, BENCH_LAUNCHER.format(name=args.name, slug=slug))
        add_tree(z, app, slug)
        for p in uses(app):
            if p.is_dir():
                add_tree(z, p, f"{slug}/demos/{p.name}")
            else:
                z.write(p, f"{slug}/{p.name}")

        def wanted(rel: Path) -> bool:
            if len(rel.parts) == 1:                      # pocketry/__init__.py, bench.py
                return rel.name != "bench.py" or has_audio
            if rel.parts[0] not in layers:
                return False
            if "_native" in rel.parts:                   # only the target's libraries
                i = rel.parts.index("_native")
                if len(rel.parts) <= i + 1 or rel.parts[i + 1] != args.target:
                    return False
                lib = rel.stem[3:] if rel.stem.startswith("lib") else rel.stem
                return plugins is None or lib in ENGINE_LIBS or lib in plugins  # only modules it loads
            if rel.name.startswith(("cmudict", "CMUDICT")):  # the speech dictionary: only with CHIMERA
                return plugins is None or "pk_chimera" in plugins
            return True

        add_tree(z, ROOT / "pocketry", f"{slug}/pocketry", wanted)
        for file, words in licences.texts(args.name, __version__, z.namelist()).items():
            z.writestr(f"{slug}/licences/{file}", words)
        z.writestr(f"{slug}/port.json", json.dumps({
            "version": 1, "name": f"{slug}.zip", "items": [f"{args.name}.sh", slug],
            "attr": {"title": args.name, "desc": f"{args.name}, built with pocketry {__version__}",
                     "arch": [args.target.split("-")[1]] if has_audio else [], "rtr": True, "runtime": None}},
            indent=2))
    note = f", modules: {', '.join(sorted(plugins)) if plugins is not None else 'all'}" if has_audio else ""
    print(f"wrote {dest} ({dest.stat().st_size / 1024:.0f} KB), layers: {', '.join(layers)}{note}")


if __name__ == "__main__":
    main()
