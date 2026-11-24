#!/usr/bin/env python3
"""Render a plugin's presets into multisamples Pocketry can play.

On your own computer, with your own copy of the plugin (VST3 on macOS,
Windows or Linux; Audio Units on macOS), through Spotify's pedalboard
(`pip install pedalboard`). Each preset becomes a folder of WAVs, one per
note ("Glass Pad C3.wav" ...), which `audio.load_multisample(slot, folder)`
maps across the keys, or, with --drone, one long take for a drone's SAMPLE
source. What you render stays yours: nothing here is shared or shipped.

    # presets the plugin can load from files (.vstpreset, .aupreset)
    python3 tools/render_presets.py "/Library/Audio/Plug-Ins/VST3/Some Synth.vst3" \\
        --presets ~/presets/*.vstpreset --out ~/renders

    # any plugin, any preset: its own window opens; pick a preset in it,
    # close the window, name the take; an empty name ends it
    python3 tools/render_presets.py "/Library/Audio/Plug-Ins/VST3/Some Synth.vst3" --pick --out ~/renders

    # drones: one long note each, looped so it can be held forever
    python3 tools/render_presets.py ".../Drone Thing.vst3" --pick --drone --hold 24 --out ~/renders

Options: --notes (default every octave from C1 to C6, at the note and a
fifth above: 36,43,48,55 ... 84), --velocity, --hold (seconds held), --tail
(seconds after letting go), --rate, --peak (dBFS the loudest note is set to,
the same gain for every note of a preset so their balance stays).
"""
from __future__ import annotations

import argparse
import math
import re
import struct
import sys
import wave
from pathlib import Path

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
DEFAULT_NOTES = [36, 43, 48, 55, 60, 67, 72, 79, 84]


def note_name(n: int) -> str:
    """A note as Pocketry reads it back from a name: 60 is "C4" (and 48 "C3")."""
    return f"{NAMES[n % 12]}{n // 12 - 1}"


def safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", name).strip() or "preset"


def render_note(plugin, note: int, velocity: float, hold: float, tail: float, rate: int):
    """One note through `plugin` (pedalboard's instrument call): (left, right) lists."""
    vel = max(1, min(127, round(velocity * 127)))
    msgs = [(bytes([0x90, note, vel]), 0.0), (bytes([0x80, note, 0]), hold)]
    audio = plugin(msgs, duration=hold + tail, sample_rate=rate, num_channels=2, reset=True)
    rows = [list(map(float, ch)) for ch in audio]
    if len(rows) == 1:
        rows = rows * 2
    return rows[0], rows[1]


def trim_tail(left, right, rate, floor_db=-70.0):
    """Cut the silence the tail ends in (keep 50 ms past the last sound)."""
    floor = 10 ** (floor_db / 20)
    last = 0
    for i in range(len(left) - 1, -1, -1):
        if abs(left[i]) > floor or abs(right[i]) > floor:
            last = i
            break
    end = min(len(left), last + int(0.05 * rate))
    return left[:end], right[:end]


def loop_take(left, right, rate, fade_s: float = 1.0):
    """A long held take made to loop: the last `fade_s` folded into the
    first part of the held middle, so playing from the start to the end and
    jumping back to the loop start never clicks. Returns (left, right,
    loop_start, loop_end) in frames."""
    n = len(left)
    f = int(fade_s * rate)
    start = int(n * 0.25)
    if n - start < 3 * f:
        return left, right, 0, n
    end = n - f
    out_l, out_r = list(left[:end]), list(right[:end])
    for i in range(f):  # the end fades into what follows the loop start
        t = i / f
        a = math.cos(t * math.pi / 2)
        b = math.sin(t * math.pi / 2)
        j = end - f + i
        out_l[j] = left[j] * a + left[start - f + i] * b if start - f + i >= 0 else left[j]
        out_r[j] = right[j] * a + right[start - f + i] * b if start - f + i >= 0 else right[j]
    return out_l, out_r, start, end


def write_wav(path: Path, left, right, rate: int, gain: float = 1.0, loop: tuple | None = None) -> None:
    """16-bit stereo, with a "smpl" chunk naming the loop when there is one."""
    import array
    frames = array.array("h")
    for a, b in zip(left, right):
        frames.append(max(-32767, min(32767, int(a * gain * 32767))))
        frames.append(max(-32767, min(32767, int(b * gain * 32767))))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(frames.tobytes())
    if loop:
        start, end = loop
        body = struct.pack("<9I", 0, 0, int(1e9 / rate), 60, 0, 0, 0, 1, 0)
        body += struct.pack("<6I", 0, 0, int(start), int(end - 1), 0, 0)
        chunk = b"smpl" + struct.pack("<I", len(body)) + body
        data = path.read_bytes()
        riff = data[:4] + struct.pack("<I", len(data) - 8 + len(chunk)) + data[8:] + chunk
        path.write_bytes(riff)


def render_preset(plugin, name: str, out: Path, notes, velocity: float, hold: float, tail: float, rate: int,
                  peak_db: float = -1.0, drone: bool = False) -> list:
    """Render one preset (already loaded into `plugin`). Returns the files written."""
    takes = []
    for n in ([notes[len(notes) // 2]] if drone else notes):
        left, right = render_note(plugin, n, velocity, hold, 0.0 if drone else tail, rate)
        if not drone:
            left, right = trim_tail(left, right, rate)
        takes.append((n, left, right))
    loudest = max((max(max(map(abs, l), default=0.0), max(map(abs, r), default=0.0)) for _n, l, r in takes),
                  default=0.0)
    if loudest < 1e-5:
        print(f"  {name}: silent, skipped", file=sys.stderr)
        return []
    gain = 10 ** (peak_db / 20) / loudest
    folder = out / safe(name)
    files = []
    for n, left, right in takes:
        loop = None
        if drone:
            left, right, ls, le = loop_take(left, right, rate)
            loop = (ls, le)
        path = folder / f"{safe(name)} {note_name(n)}.wav"
        write_wav(path, left, right, rate, gain, loop)
        files.append(path)
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plugin", help="the plugin: a .vst3 or .component (an Audio Unit)")
    ap.add_argument("--presets", nargs="*", default=[], help="preset files the plugin can load (.vstpreset ...)")
    ap.add_argument("--pick", action="store_true", help="pick each preset in the plugin's own window")
    ap.add_argument("--out", default="renders", help="where the folders go")
    ap.add_argument("--notes", default=",".join(map(str, DEFAULT_NOTES)))
    ap.add_argument("--velocity", type=float, default=0.8)
    ap.add_argument("--hold", type=float, default=3.0)
    ap.add_argument("--tail", type=float, default=2.0)
    ap.add_argument("--rate", type=int, default=48000)
    ap.add_argument("--peak", type=float, default=-1.0)
    ap.add_argument("--drone", action="store_true", help="one long looped take per preset, for a drone")
    args = ap.parse_args(argv)
    try:
        from pedalboard import load_plugin
    except ImportError:
        print("needs pedalboard: pip install pedalboard", file=sys.stderr)
        return 2
    plugin = load_plugin(args.plugin)
    if not getattr(plugin, "is_instrument", True):
        print(f"{args.plugin} is not an instrument", file=sys.stderr)
        return 2
    out = Path(args.out).expanduser()
    notes = [int(n) for n in args.notes.split(",") if n.strip()]
    hold = args.hold if not args.drone or args.hold > 8 else 20.0
    done = 0
    for preset in args.presets:
        plugin.load_preset(str(preset))
        files = render_preset(plugin, Path(preset).stem, out, notes, args.velocity, hold, args.tail, args.rate,
                              args.peak, args.drone)
        done += bool(files)
        print(f"{Path(preset).stem}: {len(files)} files")
    while args.pick:
        print("Pick a preset in the plugin's window, then close it.")
        plugin.show_editor()
        name = input("Name for this one (empty to finish): ").strip()
        if not name:
            break
        files = render_preset(plugin, name, out, notes, args.velocity, hold, args.tail, args.rate, args.peak,
                              args.drone)
        done += bool(files)
        print(f"{name}: {len(files)} files")
    print(f"{done} preset{'s' if done != 1 else ''} rendered into {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
