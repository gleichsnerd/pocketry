# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 River Gleichsner and the Prismo contributors
"""A song as a Prismo set (a .prismo file, see docs/set-format.md there): the
same engines play it in the DAW, so it opens sounding as it did, laid out on
the Timeline to carry on with. Tracks become tracks, parts clips and markers,
a step's own controls automation; the echo and the room are returns, and
what makes room for the kick is a compressor listening to it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path


ECHO, ROOM = 90, 91              # the returns' ids
SILENT = -60.0


def _db(gain: float) -> float:
    return max(SILENT, 20 * math.log10(max(1e-4, gain)))


def notes_of(desk, voice, lane, part: int, start: float) -> tuple:
    """([note], [(control, beat, until, value)]) one lane plays in a part, in beats from its start."""
    seq, t, e = desk.seq, lane, desk.seq.song[part]
    if e.mutes.get(t.name):
        return [], []
    p, beats = e.patterns.get(t.name, 0), seq.entry_beats(e)
    length, notes, locks = t.pattern_length(p), [], []
    first = int(round(start / t.rate))
    for k in range(int(round(beats / t.rate))):
        n = first + k
        i = seq._walk(t, k, length, n)
        st = t.pattern_steps(p)[i]
        at, end = seq.step_beat(t, n) - start, seq.step_beat(t, n + 1) - start
        for pid, value in st.locks.items():
            locks.append((pid, at, end, value))
        if not st.on:
            continue
        c, times = st.comps, k // length
        if "every" in c and times % int(c["every"]):
            continue
        long = (end - at) * st.gate
        repeats = int(c.get("repeat", 1))
        each = (end - at) / repeats
        order = sorted(st.notes, reverse=c.get("strum", 0) < 0)
        spread = abs(c.get("strum", 0)) * (each if repeats > 1 else end - at)
        for r in range(repeats):
            for j, key in enumerate(order):
                late = spread * j / (len(order) - 1) if len(order) > 1 else 0.0
                note = {"key": key, "start": round(max(0.0, at + r * each + late), 5),
                        "length": round(max(.02, min(each * min(st.gate, .95), long) if repeats > 1 else long), 5),
                        "velocity": round(st.velocity, 3)}
                if st.chance < 1:
                    note["chance"] = round(st.chance, 3)
                if note["start"] < beats - 1e-6:
                    notes.append(note)
    return notes, locks


def _lane(target: dict, base: float, moves: list) -> dict:
    """Automation that jumps to each step's own value and back."""
    points, moves = [(0.0, base)], sorted(moves)
    for k, (at, end, value) in enumerate(moves):
        if points[-1][0] < at - .002:
            points.append((at - .001, points[-1][1]))
        points.append((max(at, points[-1][0]), value))
        points.append((end - .002, value))
        if k + 1 == len(moves) or moves[k + 1][0] > end + .001:
            points.append((end, base))
    return {"target": target, "points": [{"beat": round(b, 5), "value": round(v, 5)} for b, v in points], "on": True}


def build(desk) -> tuple:
    """(the set as a dict, [what it couldn't carry])"""
    seq, prm = desk.seq, desk.params
    ids = iter(range(100, 10 ** 6))
    starts, beat = [], 0.0
    for e in seq.song:
        starts.append(beat)
        beat += seq.entry_beats(e)
    lost, tracks = set(), []

    def track(tid, name, color, kind, instrument, strip, clips, automation=(), devices=()):
        val = lambda what: prm[f"{strip}.{what}"].value              # noqa: E731
        eq = [val(w) for w in ("eq_low", "eq_mid", "eq_high")]
        chain = []
        if any(abs(x) > .05 for x in eq):       # as a two-band EQ and a bell can't be told from the strip's by ear
            lost.add("the exact tone controls")
            chain.append({"id": next(ids), "kind": "eq", "on": True,
                          "params": [1.0, .26, .5 + eq[0] / 48, .3, .87, .5 + eq[2] / 48, .3]})
        return {"id": tid, "name": name, "color": color, "kind": kind, "instrument": instrument, "devices": chain + list(devices),
                "volume": round(max(SILENT, val("level")), 2), "pan": round(val("pan"), 3), "mute": val("mute") > .5,
                "solo": kind == "instrument" and val("solo") > .5, "arm": False,
                "sends": [] if kind != "instrument" else
                [{"to": to, "level": round(_db(val(w)), 2), "pre": False} for to, w in ((ECHO, "send_a"), (ROOM, "send_b"))],
                "clips": clips, "automation": list(automation), "folded": False}

    def ducked(strip):
        amount = prm[f"{strip}.duck"].value if prm[f"{strip}.duck_from"].value > .5 else 0
        if amount < .3:
            return []
        return [{"id": next(ids), "kind": "compressor", "on": True, "sidechain": 1,
                 "params": [-18.0 - amount * .6, 3.0, .5, prm[f"{strip}.duck_release"].value, 6.0, 0.0, 1.0]}]

    for v in desk.voices:
        for part_of in (("Kick", v.lanes[:1], "kick_ch"), (f"{v.name} drums", v.lanes[1:], "kit_ch")) if v.drums else \
                ((v.name, v.lanes, v.strips[0]),):
            name, lanes, strip = part_of
            tid = 1 if name == "Kick" and v.drums else v.i + 2
            clips, moves = [], {}
            for k, e in enumerate(seq.song):
                notes = []
                for lane in lanes:
                    got, locks = notes_of(desk, v, lane, k, starts[k])
                    notes += got
                    for pid, a, b, x in locks:
                        moves.setdefault(pid, []).append((starts[k] + a, starts[k] + b, x))
                    for st in lane.pattern_steps(e.patterns.get(lane.name, 0))[:lane.pattern_length(e.patterns.get(lane.name, 0))]:
                        if st.on and {"bend", "vibrato"} & set(st.comps):
                            lost.add("slides and shakes")
                    if lane.humanize:
                        lost.add("looseness")
                if notes:
                    clips.append({"id": next(ids), "name": f"{k + 1} {'ABCDEFGHIJKLMNOP'[desk.pattern_of(v, k)]}", "start": starts[k],
                                  "length": seq.entry_beats(e), "notes": sorted(notes, key=lambda n: (n["start"], n["key"])), "mute": False})
            auto = []
            for pid, m in moves.items():
                slot, _, what = pid.partition(".")
                if what in ("send_a", "send_b"):
                    auto.append(_lane({"of": "send", "to": ECHO if what == "send_a" else ROOM}, _db(prm[pid].value), [(a, b, _db(x)) for a, b, x in m]))
                else:
                    target = f"pad{what[1:].replace('_', '.', 1)}" if v.drums else what
                    auto.append(_lane({"of": "instrument", "id": target}, prm[pid].value, m))
            if v.drums:
                values = [[k if k == "volume" else f"pad{k[1:].replace('_', '.', 1)}", x] for k, x in sorted(v.sound.items())]
                instrument = {"kind": "kit", "values": values}
            else:
                instrument = {"kind": "prism", "patch": None, "values": [[k, x] for k, x in sorted(v.sound.items())]}
            tracks.append(track(tid, name, v.i, "instrument", instrument, strip, clips, auto, [] if v.drums else ducked(strip)))
    hz = lambda x, lo, hi: math.log(x / lo) / math.log(hi / lo)          # noqa: E731
    none = {"kind": "kit", "values": []}
    tracks.append(track(ECHO, "Echo", 5, "return", none, "echo_bus", [], devices=[
        {"id": next(ids), "kind": "delay", "on": True,
         "params": [1.0, .5, .5, prm["echo.feedback"].value, hz(prm["echo.tone"].value, 200, 20000), .5, prm["echo.sync"].value / 15]}]))
    size = prm["room.size"].value
    tracks.append(track(ROOM, "Room", 6, "return", none, "room_bus", [], devices=[
        {"id": next(ids), "kind": "reverb", "on": True,
         "params": [1.0, size, .15 + size * .5, prm["room.damp"].value, prm["room.predelay"].value / 250, 1.0, .5]},
        *ducked("room_bus")]))
    glue = [{"id": next(ids), "kind": "compressor", "on": True,
             "params": [prm["glue.threshold"].value, prm["glue.ratio"].value, prm["glue.attack"].value, prm["glue.release"].value, 6.0,
                        prm["glue.makeup"].value, 1.0]},
            {"id": next(ids), "kind": "limiter", "on": True, "params": [0.0, prm["ceiling.ceiling"].value, 100.0]}]
    master = {"id": 0, "name": "Master", "color": 0, "kind": "master", "instrument": none, "devices": glue, "volume": 0.0, "pan": 0.0,
              "mute": False, "solo": False, "arm": False, "sends": [], "clips": [], "automation": [], "folded": False}
    return {"version": 2, "name": desk.app.project_name, "tempo": desk.music.transport.bpm, "beats_per_bar": 4, "tempo_changes": [],
            "meters": [], "markers": [{"beat": s, "name": f"Part {k + 1}"} for k, s in enumerate(starts)], "swing": 0.0,
            "loop_start": 0.0, "loop_end": beat, "looping": False, "metronome": False, "count_in": 0, "punch": False,
            "tracks": tracks, "master": master, "sounds": [], "next_id": next(ids), "snap": 1.0}, sorted(lost)


def save(desk, path) -> tuple:
    doc, lost = build(desk)
    Path(path).write_text(json.dumps(doc))
    return Path(path), lost


__all__ = ["build", "save", "notes_of"]
