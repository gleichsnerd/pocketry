#!/usr/bin/env python3
"""Compile the audio layer's native libraries into pocketry/audio/_native/<platform>/.

  python3 tools/build_native.py                          # for this machine
  python3 tools/build_native.py --target linux-aarch64   # for the handheld
  python3 tools/build_native.py --target windows-x86_64  # a Windows build, from anywhere

Building for another platform, or on Windows, uses `zig cc` (pip install
ziglang) unless CC is set. macOS libraries must be built on a Mac.
Extra module sources can be added with --module path/to/my_module.c (each
becomes lib<name>).

Libraries built, one per instrument so an app ships only what it plays:
  libpocketry   the engine (native/src/host)
  libpk_audio   the audio device (optional: without it apps fall back to a
                slower Python-driven backend)
  libpk_grain   the granular instrument      (native/src/instruments)
  libpk_sampled Prismo's sampler             (native/src/prismo over prismo-sampler/)
  libpk_mpc     Akai MPC plugins, hosted     (native/src/mpc; built everywhere, but plugins only run on Linux)
  libpk_kit     Prismo's drums               (native/src/prismo over prismo-kit/ and prismo-sampler/)
  libpk_prism   the Prism synth              (native/src/prismo over prismo-engine/, its own package)
  libpk_osc     the oscillator instrument
  libpk_fx      filter, delay and reverb     (native/src/effects)
  libpk_prismo_fx  Prismo's effects          (native/src/prismo over prismo-engine/)
  libpk_prismo_instruments  harp, hurdy-gurdy, drone, FM ... (native/src/prismo over prismo-instruments/)

The five over Prismo's engines (pk_prism, pk_prismo_fx, pk_prismo_instruments, pk_sampled, pk_kit) are
GPL-3.0-or-later; --without-prismo leaves them out.
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pocketry.audio.host.native import lib_ext, platform_tag  # noqa: E402

ZIG_TARGETS = {"linux-aarch64": "aarch64-linux-gnu.2.28", "linux-x86_64": "x86_64-linux-gnu.2.28",
               "linux-armv7l": "arm-linux-gnueabihf.2.28", "windows-x86_64": "x86_64-windows-gnu"}


def compiler(target: str, host: str) -> list[str]:
    if os.environ.get("CC"):
        return shlex.split(os.environ["CC"])
    if target == host and (shutil.which("cc") or not target.startswith("windows")):
        return ["cc"]  # Windows hosts rarely have one: fall through to zig
    if target.startswith("darwin"):
        sys.exit("macOS libraries have to be built on a Mac: run this script there")
    if target not in ZIG_TARGETS:
        sys.exit(f"don't know how to cross-compile for {target}; set CC")
    try:
        import ziglang  # noqa: F401
    except ImportError:
        sys.exit("cross-compiling needs zig: pip install ziglang (or set CC)")
    return [sys.executable, "-m", "ziglang", "cc", "-target", ZIG_TARGETS[target]]


# Rust modules (native/rust/<name>, crates of type cdylib): built with cargo when it is there,
# and optional: without them, the apps that use them say so. Cross builds use cargo-zigbuild
# with the same glibc floor as the C libraries.
RUST_TARGETS = {"linux-x86_64": "x86_64-unknown-linux-gnu", "linux-aarch64": "aarch64-unknown-linux-gnu",
                "linux-armv7l": "armv7-unknown-linux-gnueabihf", "windows-x86_64": "x86_64-pc-windows-gnu",
                "darwin-arm64": "aarch64-apple-darwin", "darwin-aarch64": "aarch64-apple-darwin",
                "darwin-x86_64": "x86_64-apple-darwin"}


def build_rust(target: str, host: str, out: Path, ext: str) -> tuple[int, int]:
    crates = sorted(p.parent for p in (ROOT / "native" / "rust").glob("*/Cargo.toml"))
    if not crates:
        return 0, 0
    if not shutil.which("cargo"):
        print(f"  note: cargo not found; skipping {', '.join(c.name for c in crates)}")
        return 0, len(crates)
    triple = RUST_TARGETS.get(target)
    if triple is None:
        print(f"  note: no Rust target for {target}; skipping the Rust modules")
        return 0, len(crates)
    built = 0
    for crate in crates:
        target_dir = ROOT / "native" / "rust" / "target"
        if target == host:
            cmd = ["cargo", "build", "--release", "--manifest-path", str(crate / "Cargo.toml"),
                   "--target-dir", str(target_dir)]
            made = target_dir / "release"
        else:
            if not shutil.which("cargo-zigbuild"):
                print(f"  note: cross-building {crate.name} needs cargo-zigbuild (cargo install cargo-zigbuild)")
                continue
            floor = ".2.27" if target.startswith("linux") and "gnu" in triple else ""
            cmd = ["cargo", "zigbuild", "--release", "--manifest-path", str(crate / "Cargo.toml"),
                   "--target-dir", str(target_dir), "--target", triple + floor]
            made = target_dir / triple / "release"
        print(f"{crate.name} (rust) -> {(out / f'lib{crate.name}{ext}').relative_to(ROOT)}")
        if subprocess.run(cmd).returncode != 0:
            print(f"  note: {crate.name} did not build (for {target} it needs the Rust target installed: "
                  f"rustup target add {triple})")
            continue
        name = f"{crate.name}{ext}" if target.startswith("windows") else f"lib{crate.name}{ext}"
        shutil.copy2(made / name, out / f"lib{crate.name}{ext}")
        built += 1
    return built, len(crates)


def main() -> None:
    ap = argparse.ArgumentParser()
    host = platform_tag()
    ap.add_argument("--target", default=host)
    ap.add_argument("--module", action="append", default=[], help="extra module .c file")
    ap.add_argument("--without-prismo", action="store_true",
                    help="leave out the libraries over Prismo's engines (pocketry.prismo): what's built is MIT alone")
    args = ap.parse_args()

    out = ROOT / "pocketry" / "audio" / "_native" / args.target
    out.mkdir(parents=True, exist_ok=True)
    ext = lib_ext(args.target)
    windows = args.target.startswith("windows")
    cc = compiler(args.target, host)
    flags = ["-O2", "-s", "-fno-math-errno", "-fno-trapping-math", "-std=c11", "-shared", "-fvisibility=hidden", "-Wall", "-Wextra",
             "-Wno-unused-parameter", "-I", str(ROOT / "native" / "include")]
    if not windows:
        flags.append("-fPIC")
    if args.target == "linux-aarch64":  # tuned for the handhelds' cores (Cortex-A53/A55); runs on any ARMv8-A
        flags.append("-mcpu=cortex_a53" if "ziglang" in " ".join(cc) else "-mtune=cortex-a53")
    math = [] if windows else ["-lm"]
    src = ROOT / "native" / "src"
    # (name, source or sources, extra flags, libraries, required)
    threads = [] if windows else ["-lpthread"]  # the engine spreads channels over cores, prism its voices
    jobs = [("pocketry", src / "host" / "engine.c", [], math + threads, True)]
    jobs += [(f"pk_{c.stem}", c, [], math, True) for c in sorted((src / "instruments").glob("*.c"))]
    # Prismo's engines, each its own package behind a small adapter (native/src/prismo): Prism and the
    # effects are Prismo Engine
    pe = ROOT / "prismo-engine"
    prismo = [("pk_prism", [src / "prismo" / "prism.c"] + sorted((pe / "src").rglob("*.c")),
              ["-I", str(pe / "include"), "-I", str(pe / "src")], math + threads, True)]
    prismo += [("pk_prismo_fx", [src / "prismo" / "fx.c"] + sorted((pe / "src").rglob("*.c")),
                ["-I", str(pe / "include"), "-I", str(pe / "src")], math + threads, True)]
    # and the drums are Prismo Kit, which plays recordings with Prismo Sampler
    pk, ps = ROOT / "prismo-kit", ROOT / "prismo-sampler"
    prismo += [("pk_sampled", [src / "prismo" / "sampled.c"] + sorted((ps / "src").glob("*.c")) + sorted((ps / "fonts").glob("*.c")),
              ["-I", str(ps / "include"), "-DPRISMO_SAMPLER_SHARED"], math + threads, True)]
    # the harp, the hurdy-gurdy, the drone and the rest are Prismo Instruments
    pi = ROOT / "prismo-instruments"
    prismo += [("pk_prismo_instruments", [src / "prismo" / "instruments.c"] + sorted((pi / "src").glob("*.c")),
              ["-I", str(pi / "include")], math, True)]
    jobs += [("pk_mpc", [src / "mpc" / "mpc.c"], ["-std=gnu11"], math + (["-ldl"] if args.target.startswith("linux") else []), True)]
    prismo += [("pk_kit", [src / "prismo" / "kit.c"] + sorted((pk / "src").glob("*.c")) + sorted((ps / "src").glob("*.c")),
              ["-I", str(pk / "include"), "-I", str(ps / "include")], math + threads, True)]
    jobs += [(f"pk_{c.stem}", c, [], math, True) for c in sorted((src / "effects").glob("*.c"))]
    if args.without_prismo:
        for name, *_rest in prismo:        # nor any built before
            (out / f"lib{name}{ext}").unlink(missing_ok=True)
    else:
        jobs += prismo
    jobs += [("pk_audio", src / "host" / "audio.c", ["-w", "-std=gnu11"],  # third-party header: quiet, and needs POSIX
             [] if windows or args.target.startswith("darwin") else ["-ldl", "-lpthread", "-lm"], False)]
    jobs += [(Path(m).stem, Path(m), [], math, True) for m in args.module]
    built = 0
    for name, source, extra, libs, required in jobs:
        dst = out / f"lib{name}{ext}"
        sources = source if isinstance(source, list) else [source]
        cmd = cc + flags + extra + [str(x) for x in sources] + ["-o", str(dst)] + libs
        print(f"{sources[0].name}{f' (+{len(sources) - 1})' if len(sources) > 1 else ''} -> {dst.relative_to(ROOT)}")
        result = subprocess.run(cmd)
        if result.returncode == 0:
            built += 1
        elif required:
            sys.exit(f"failed to build {name}")
        else:
            print(f"  note: {name} did not build; apps will use the Python audio backends")
    rust_built, rust_jobs = build_rust(args.target, host, out, ext)
    built += rust_built
    jobs += [None] * rust_jobs
    for junk in out.glob("*.lib"):  # import libraries the Windows linker leaves behind
        junk.unlink()
    for junk in out.glob("*.pdb"):
        junk.unlink()
    print(f"built {built} of {len(jobs)} libraries in {out}")


if __name__ == "__main__":
    main()
