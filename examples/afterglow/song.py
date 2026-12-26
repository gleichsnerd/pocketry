"""What Afterglow's band plays: chords, bass, arpeggio and drums worked out
from a few choices, as notes on sixteenth steps. No sound and no screen in
here, so it is easy to test and to change.
"""
from __future__ import annotations

STEPS = 16            # to a bar
BARS = 4
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
MINOR = (0, 2, 3, 5, 7, 8, 10)
PENTA = (0, 3, 5, 7, 10)          # the lead's five notes: they sit on every chord here

# four bars each, as degrees of the minor scale (0 is home)
CHORDS = (("CRUISE", (0, 5, 2, 6)), ("DUSK", (5, 6, 0, 0)), ("CHASE", (0, 0, 5, 6)),
          ("LONGING", (0, 3, 5, 4)), ("COAST", (5, 2, 6, 0)), ("AFTER", (3, 5, 0, 6)))

# x a hit, o a softer one; hats: h closed, o open
BEATS = (
    ("DRIVE", {"kick": "x...x...x...x...", "snare": "....x.......x...", "hat": "..h...h...h...h."}),
    ("CRUISE", {"kick": "x.....x.x.......", "snare": "....x.......x...", "hat": "h.h.h.h.h.h.h.o."}),
    ("RUSH", {"kick": "x...x...x...x..o", "snare": "....x.......x...", "hat": "hhohhhohhhohhhoh"}),
    ("HALF", {"kick": "x.........x.....", "snare": "........x.......", "hat": "h...h...h...h.o."}),
)
# steps of a bar: . rest, r root, o octave up, f fifth
BASSES = (("PULSE", "r.r.r.r.r.r.r.r."), ("OCTAVE", "r.o.r.o.r.o.r.o."), ("GALLOP", "r.rrr.rrr.rrr.rr"),
          ("SIXTEEN", "rrrrrrrrrrrrrrrr"), ("SKIP", "r..r..r.r..r..o."))
# which of the chord's notes, over two octaves, each step plays (- rests)
ARPS = (("CLIMB", "0123456345234123"), ("ROLL", "0213243524135243"), ("GLASS", "0-3-5-3-2-4-6-4-"),
        ("SPIRAL", "0532064205310642"), ("OFF", "----------------"))


def names(table) -> list:
    return [n for n, _ in table]


def triad(key: int, degree: int) -> list:
    """The chord's three pitches from the scale, counted from the key's root."""
    out = []
    for third in (0, 2, 4):
        d = degree + third
        out.append(key + MINOR[d % 7] + 12 * (d // 7))
    return out


def chord_name(key: int, degree: int) -> str:
    a, b, c = triad(key, degree)
    return NOTES[a % 12] + ("dim" if c - a == 6 else "m" if b - a == 3 else "")


def voicing(key: int, degree: int, low: int = 53) -> list:
    """Four close notes from `low` up, so the pad moves little between
    chords: the triad, and the scale's seventh on it for some air."""
    d7 = degree + 6
    pcs = [p % 12 for p in triad(key, degree)] + [(key + MINOR[d7 % 7]) % 12]
    return sorted(low + (pc - low) % 12 for pc in pcs)


def bass_root(key: int, degree: int) -> int:
    """The chord's root between E1 and D#2."""
    return 28 + (triad(key, degree)[0] - 28) % 12


def lead_notes(key: int, low: int = 64) -> list:
    """The eight notes the buttons play, lowest first, from about `low`."""
    root = low + (key - low) % 12
    if root - low > 6:
        root -= 12
    return [root + PENTA[i % 5] + 12 * (i // 5) for i in range(8)]


def bass_part(key, chords, pattern) -> dict:
    """step -> (notes, velocity, gate in steps)"""
    out = {}
    for bar, degree in enumerate(chords):
        root = bass_root(key, degree)
        for i, c in enumerate(pattern):
            if c != ".":
                out[bar * STEPS + i] = ([root + {"r": 0, "o": 12, "f": 7}[c]], 0.95 if i % 4 == 0 else 0.75, 0.7)
    return out


def arp_part(key, chords, pattern) -> dict:
    out = {}
    for bar, degree in enumerate(chords):
        tones = sorted(60 + (p - 60) % 12 for p in triad(key, degree))
        ladder = [n + 12 * o for o in range(3) for n in tones]
        for i, c in enumerate(pattern):
            if c != "-":
                out[bar * STEPS + i] = ([ladder[int(c)]], 0.85 if i % 4 == 0 else 0.6, 0.6)
    return out


def pad_part(key, chords) -> dict:
    """A chord a bar, and one held through when it doesn't change."""
    out, bar = {}, 0
    while bar < len(chords):
        n = 1
        while bar + n < len(chords) and chords[bar + n] == chords[bar]:
            n += 1
        out[bar * STEPS] = (voicing(key, chords[bar]), 0.7, n * STEPS - 0.4)
        bar += n
    return out


def drum_parts(beat, pads: dict) -> dict:
    """{"kick": steps, "hats": steps, "snare": steps}; `pads` is each drum's
    note. The last bar ends on toms, and the first opens with a crash."""
    kick, hats, snare = {}, {}, {}
    for bar in range(BARS):
        last = bar == BARS - 1
        for i in range(STEPS):
            s = bar * STEPS + i
            if beat["kick"][i] != ".":
                kick[s] = ([60], 1.0 if beat["kick"][i] == "x" else 0.6, 0.9)
            h = beat["hat"][i]
            if h != ".":
                hats[s] = ([pads["open" if h == "o" else "hat"]], 0.7 if i % 4 == 2 else 0.45, 0.9)
            if beat["snare"][i] != "." and not (last and i >= 12):
                snare[s] = ([pads["snare"], pads["clap"]], 0.9, 0.9)
    end = (BARS - 1) * STEPS
    for i, (drum, v) in {12: ("tom1", .9), 13: ("tom1", .7), 14: ("tom2", .9), 15: ("tom3", 1.0)}.items():
        snare[end + i] = ([pads[drum]], v, 0.9)
    notes, v, g = snare.get(0, ([], 0.7, 0.9))
    snare[0] = (notes + [pads["crash"]], v, g)
    return {"kick": kick, "hats": hats, "snare": snare}
