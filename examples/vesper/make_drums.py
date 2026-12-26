"""Makes Vesper's drums from sines and noise: samples/kick.wav and
samples/drums.wav (the rest, end to end), with where each one lies in
samples/drums.json. Run it after changing a sound; the app only reads the
files. Needs numpy (the app doesn't).

    python3 examples/vesper/make_drums.py
"""
import json
import wave
from pathlib import Path

import numpy as np

SR = 48000
OUT = Path(__file__).resolve().parent / "samples"
rng = np.random.default_rng(84)


def t(sec):
    return np.arange(int(sec * SR)) / SR


def noise(sec):
    return rng.standard_normal(int(sec * SR))


def band(x, lo, hi, order=2):
    """A gentle band-pass, in the frequency domain."""
    f = np.fft.rfftfreq(len(x), 1 / SR)
    g = 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** (2 * order)) / np.sqrt(1 + (f / hi) ** (2 * order))
    return np.fft.irfft(np.fft.rfft(x) * g, len(x))


def tone(sec, f0, f1, drop):
    """A sine falling from f0 to f1 Hz."""
    x = t(sec)
    return np.sin(2 * np.pi * np.cumsum(f1 + (f0 - f1) * np.exp(-x / drop)) / SR)


def finish(x, peak=0.9, drive=1.0):
    x = np.tanh(x * drive)
    n = int(0.004 * SR)
    x[-n:] *= np.linspace(1, 0, n)
    return x / np.max(np.abs(x)) * peak


def room(x, sec, decay):
    """x in a dense burst of early reflections: the big room a gate then cuts off."""
    ir = band(noise(sec), 250, 7000) * np.exp(-t(sec) / decay)
    ir /= np.sqrt(np.sum(ir ** 2))
    n = len(x) + len(ir)
    return np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)


def gated(x, hold, fall):
    """Open for `hold` seconds, then shut."""
    s = np.arange(len(x)) / SR
    return x * np.where(s < hold, 1.0, np.exp(-(s - hold) / fall))


def kick():
    x = t(0.42)
    body = tone(0.42, 165, 43, 0.034) * np.exp(-x / 0.13)
    click = band(noise(0.42), 900, 5000) * np.exp(-x / 0.005) * 0.6
    return finish(body * 1.6 + click, drive=1.3)


def snare():
    x = t(0.62)
    shell = (tone(0.62, 205, 148, 0.025) + 0.5 * tone(0.62, 330, 262, 0.02)) * np.exp(-x / 0.1)
    wires = band(noise(0.62), 700, 6000) * np.exp(-x / 0.13) * 0.8
    dry = shell + wires
    wet = band(room(dry, 0.6, 0.4)[:len(dry)], 150, 4200)
    wet /= np.max(np.abs(wet))
    return finish(gated(dry * 0.6 + wet * 1.1, 0.34, 0.02)[:int(0.48 * SR)], drive=1.6)


def clap():
    x = np.zeros(int(0.35 * SR))
    for at, amp in ((0, .7), (.011, .8), (.023, .9), (.034, 1)):
        i = int(at * SR)
        n = band(noise(0.3), 500, 3600) * np.exp(-t(0.3) / (0.09 if at > .03 else 0.006)) * amp
        x[i:i + len(n)] += n[:len(x) - i]
    return finish(x, 0.75, 1.0)


def hat(decay, sec):
    x = t(sec)
    metal = sum(np.sign(np.sin(2 * np.pi * f * x)) for f in (3170, 4210, 5423, 6270, 7411, 8893))
    return finish(band(metal * 0.25 + noise(sec), 5200, 10500, 3) * np.exp(-x / decay), 0.6)


def tom(f):
    x = t(0.6)
    dry = tone(0.6, f * 1.7, f, 0.05) * np.exp(-x / 0.2) + band(noise(0.6), 400, 4000) * np.exp(-x / 0.03) * 0.3
    wet = room(dry, 0.4, 0.25)[:len(dry)]
    return finish(gated(dry + wet / np.max(np.abs(wet)) * 0.5, 0.36, 0.03)[:int(0.5 * SR)], 0.85, 1.3)


def crash():
    x = t(1.8)
    metal = sum(np.sin(2 * np.pi * f * x + rng.uniform(0, 6)) for f in rng.uniform(2500, 11000, 40)) / 12
    return finish((band(noise(1.8), 1800, 8500) + metal * 0.6) * np.exp(-x / 0.5), 0.55)


def write(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def main():
    OUT.mkdir(exist_ok=True)
    write(OUT / "kick.wav", kick())
    parts = [("snare", snare()), ("clap", clap()), ("hat", hat(0.022, 0.09)), ("open", hat(0.13, 0.4)),
             ("tom1", tom(124)), ("tom2", tom(92)), ("tom3", tom(66)), ("crash", crash())]
    gap = np.zeros(int(0.01 * SR))
    whole, at, where = [], 0, []
    for name, x in parts:
        where.append([name, at, at + len(x)])
        whole += [x, gap]
        at += len(x) + len(gap)
    write(OUT / "drums.wav", np.concatenate(whole))
    (OUT / "drums.json").write_text(json.dumps([[n, a / at, b / at] for n, a, b in where], indent=1))


if __name__ == "__main__":
    main()
