"""Write the factory wavetables (pocketry/audio/wavetables/*.wav): 64 frames
of 256 samples each, a few kilobytes apiece, made from harmonics so they
need no samples of anyone's.

    python3 tools/make_wavetables.py
"""
import array
import math
import struct
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "pocketry" / "audio" / "wavetables"
N, FRAMES = 256, 64


def frame(amps):
    """One cycle from (harmonic, amplitude, phase) triples, normalised."""
    x = [sum(a * math.sin(2 * math.pi * h * i / N + p) for h, a, p in amps) for i in range(N)]
    peak = max(abs(v) for v in x) or 1.0
    return [v / peak * 0.95 for v in x]


def formant(t):   # a buzz through a vowel moving from "ah" to "ee"
    f1, f2 = 7 - 4 * t, 11 + 18 * t
    return [(h, math.exp(-((h - f1) / 2.5) ** 2) + 0.6 * math.exp(-((h - f2) / 3.5) ** 2) + 0.05 / h, 0.0)
            for h in range(1, 64)]


def harmonics(t):  # the harmonic series filling in, one partial at a time
    top = 1 + t * 40
    return [(h, (1.0 / h) * max(0.0, min(1.0, top - h + 1)), 0.0) for h in range(1, 48)]


def bell(t):       # inharmonic-ish partials folded onto the cycle, brightening
    parts = (1, 2, 3, 5, 7, 9, 13, 17, 23)
    return [(h, math.exp(-k * (1.2 - t)) , k * 0.7) for k, h in enumerate(parts)]


def write(name, make):
    data = []
    for f in range(FRAMES):
        data += frame(make(f / (FRAMES - 1)))
    pcm = array.array("h", [int(max(-1.0, min(1.0, v)) * 32767) for v in data]).tobytes()
    clm = b"<!>%d 00000000 wavetable (pocketry)" % N  # the frame size, where wavetable synths look for it
    fmt = struct.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"clm " + struct.pack("<I", len(clm)) + clm
    body += b"data" + struct.pack("<I", len(pcm)) + pcm
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.wav").write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    print(name, len(pcm) // 1024, "KB")


write("Formant", formant)
write("Harmonics", harmonics)
write("Bell", bell)
