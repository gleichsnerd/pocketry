"""The licences that go with a packaged app: which of them its libraries and files call for, and their words."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GPL = {"pk_prism", "pk_prismo_fx", "pk_prismo_instruments", "pk_sampled", "pk_kit"}   # the ones over Prismo's engines

NOTICE = """{name} was built with Pocketry {version}: https://github.com/gleichsnerd/pocketry

What Pocketry put in it, and the terms each part is under. The whole of each licence is in this folder.

"""
PRISMO = """
Prismo's engines are in it, so {name} as a whole is under the GNU General Public License, version 3 or later:
you may use it, change it and pass it on, with its source. There's no warranty. The source is Pocketry's, at the
address above, with Prismo's engines in it (their home is https://github.com/gleichsnerd/prismo).
"""


def last_comment(source: str) -> str:
    """The licence at the end of a single-file library, which is the last comment in it."""
    return source[source.rindex("/*") + 2:source.rindex("*/")].strip() + "\n"


def needed(shipped: list[str]) -> list[tuple[str, str, Path]]:
    """(file here, what it covers, where its words are), for the files a package has."""
    libs = {Path(n).stem.removeprefix("lib") for n in shipped if "_native" in n}
    third, chimera = ROOT / "native" / "third_party", ROOT / "native" / "rust" / "pk_chimera"
    found = [("Pocketry.txt", "Pocketry: MIT", ROOT / "LICENSE")]
    if libs & GPL:
        found.append(("Prismo.txt", "Prismo's engines: GNU General Public License, version 3 or later",
                      ROOT / "prismo-engine" / "LICENSE"))
    if "pk_prismo_instruments" in libs:
        found.append(("STK.txt", "the reeds of the shawm and the pipes, after the Synthesis ToolKit: MIT",
                      ROOT / "prismo-instruments" / "src" / "STK-LICENSE.txt"))
    if "pk_audio" in libs:
        found.append(("miniaudio.txt", "miniaudio, by David Reid: public domain, or MIT No Attribution",
                      third / "miniaudio.h"))
        found.append(("stb_vorbis.txt", "stb_vorbis, by Sean Barrett: public domain, or MIT", third / "stb_vorbis.c"))
    if "pk_mpc" in libs:
        found.append(("MPC-SDK.txt", "the plugin interface of Akai's MPC Plugin SDK: MIT", third / "mpc-LICENSE.txt"))
    if "pk_chimera" in libs:
        found.append(("CHIMERA.txt", "CHIMERA, by Jameson Hodge: MIT", chimera / "CHIMERA-LICENSE.txt"))
        found.append(("CHIMERA-crates.txt", "the Rust crates CHIMERA is built with: MIT", chimera / "CRATES-LICENSE.txt"))
    if any(Path(n).name.startswith("cmudict") for n in shipped):
        found.append(("CMUdict.txt", "the CMU Pronouncing Dictionary: BSD",
                      ROOT / "pocketry" / "audio" / "data" / "CMUDICT-LICENSE.txt"))
    return found


def texts(name: str, version: str, shipped: list[str]) -> dict[str, str]:
    """{file name: what's in it}, for the package's licences folder."""
    found = needed(shipped)
    notice = NOTICE.format(name=name, version=version)
    notice += "".join(f"  {file:20}{what}\n" for file, what, _where in found)
    if any(file == "Prismo.txt" for file, *_rest in found):
        notice += PRISMO.format(name=name)
    files = {"NOTICE.txt": notice}
    for file, _what, where in found:
        words = where.read_text(encoding="utf-8")
        files[file] = last_comment(words) if where.suffix in (".c", ".h") else words
    return files
