"""What Vesper's band plays: chords, bass, arpeggio and drums worked out
from a few choices, as notes on sixteenth steps. No sound and no screen in
here, so it is easy to test and to change.
"""
from __future__ import annotations

STEPS = 16            # to a bar
BARS = 4
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
MINOR = (0, 2, 3, 5, 7, 8, 10)
DARK = (0, 2, 3, 7, 8)            # the lead's five notes: two half-steps in them, so lines lean and ache

# four bars each, as degrees of the minor scale (0 is home): mostly its minor chords
CHORDS = (("VIGIL", (0, 5, 3, 4)), ("DESCENT", (0, 6, 5, 4)), ("GRAVE", (0, 0, 5, 4)),
          ("MASS", (3, 0, 4, 0)), ("ASH", (5, 4, 0, 0)), ("TRANCE", (0, 0, 0, 5)))

# x a hit, o a softer one; hats: h closed, o open; toms: 1 high, 2 middle, 3 low
BEATS = (
    ("MARCH", {"kick": "x...x...x...x...", "snare": "....x.......x...", "hat": "h.h.h.h.h.h.h.h.",
               "tom": "................"}),
    ("COLD", {"kick": "x.....x...x.....", "snare": "....x.......x...", "hat": "h.hhh.hhh.hhh.o.",
              "tom": "................"}),
    ("RITUAL", {"kick": "x.....x.x.......", "snare": "............x...", "hat": "....h.......h...",
                "tom": "..3..3.2..3.2.1."}),
    ("CRAWL", {"kick": "x.........x.....", "snare": "........x.......", "hat": "h...h...h...h...",
               "tom": "..............3."}),
)
# steps of a bar: . rest, r root, o octave up, f fifth, t the scale's third
BASSES = (("DRIVE", "r.r.r.r.r.r.r.r."), ("PICKED", "r.r.r.o.r.r.t.f."), ("STALK", "r..r..r.r..r..f."),
          ("MACHINE", "rrorrrorrrorrror"), ("TOLL", "r.......r.....f."))
# which of the chord's notes, over two octaves, each step plays (- rests)
ARPS = (("DRIP", "0--3--1--4--2-3-"), ("SPIDER", "0312-4210312-534"), ("CLOCK", "3-1-0-1-3-1-0-1-"),
        ("FALL", "5-4-3-2-1-0-2-1-"), ("OFF", "----------------"))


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


def voicing(key: int, degree: int, low: int = 45) -> list:
    """Four notes spread open: root, fifth, octave, and the third on top,
    which leaves the middle hollow."""
    a, third, fifth = triad(key, degree)
    root = low + (a - low) % 12
    return [root, root + fifth - a, root + 12, root + 12 + third - a]


def bass_root(key: int, degree: int) -> int:
    """The chord's root between E1 and D#2."""
    return 28 + (triad(key, degree)[0] - 28) % 12


def lead_notes(key: int, low: int = 62) -> list:
    """The eight notes the buttons play, lowest first, from about `low`."""
    root = low + (key - low) % 12
    if root - low > 6:
        root -= 12
    return [root + DARK[i % 5] + 12 * (i // 5) for i in range(8)]


def bass_part(key, chords, pattern) -> dict:
    """step -> (notes, velocity, gate in steps)"""
    out = {}
    for bar, degree in enumerate(chords):
        root = bass_root(key, degree)
        a, third, fifth = triad(key, degree)
        jump = {"r": 0, "o": 12, "f": fifth - a, "t": third - a}
        for i, c in enumerate(pattern):
            if c != ".":
                out[bar * STEPS + i] = ([root + jump[c]], 0.95 if i % 4 == 0 else 0.78, 0.8)
    return out


def arp_part(key, chords, pattern) -> dict:
    out = {}
    for bar, degree in enumerate(chords):
        tones = sorted(60 + (p - 60) % 12 for p in triad(key, degree))
        ladder = [n + 12 * o for o in range(3) for n in tones]
        for i, c in enumerate(pattern):
            if c != "-":
                out[bar * STEPS + i] = ([ladder[int(c)]], 0.85 if i % 4 == 0 else 0.62, 0.5)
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
    note. The last bar falls away into low toms."""
    kick, hats, snare = {}, {}, {}
    for bar in range(BARS):
        last = bar == BARS - 1
        for i in range(STEPS):
            s = bar * STEPS + i
            if beat["kick"][i] != ".":
                kick[s] = ([60], 1.0 if beat["kick"][i] == "x" else 0.6, 0.9)
            h = beat["hat"][i]
            if h != ".":
                hats[s] = ([pads["open" if h == "o" else "hat"]], 0.75 if i % 4 == 0 else 0.5, 0.9)
            notes = []
            if beat["snare"][i] != "." and not (last and i >= 12):
                notes += [pads["snare"], pads["clap"]]
            if beat["tom"][i] != "." and not (last and i >= 12):
                notes.append(pads["tom" + beat["tom"][i]])
            if notes:
                snare[s] = (notes, 0.9 if len(notes) > 1 else 0.7, 0.9)
    end = (BARS - 1) * STEPS
    for i, (drum, v) in {12: ("tom2", .85), 14: ("tom3", .95), 15: ("tom3", .7)}.items():
        snare[end + i] = ([pads[drum]], v, 0.9)
    notes, v, g = snare.get(0, ([], 0.6, 0.9))
    snare[0] = (notes + [pads["crash"]], v, g)
    return {"kick": kick, "hats": hats, "snare": snare}
