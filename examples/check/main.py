"""Pocketry Check -- what this handheld can do, measured once.

Launch it from Ports and leave it about five minutes. It asks you to press
each button, watches the screen draw the busiest page there is, then
measures on its own: the sound card (the smallest block that holds), audio
in, MIDI, memory, the card's speed, what every engine costs, CHIMERA at each
rate, the heaviest patches, long sounds streamed from the card, and a
minute's held load (does it heat up and slow down; the battery). Nothing
fatal: a check that fails is written down and the next one runs.

At the end it writes a report into user/reports (text and JSON: send them
over) and the settings it found into the device profile
(~/.pocketry/device.json), which every Pocketry app reads as its defaults:
the audio block, CHIMERA's rate, the stream pool's size.

    python3 examples/check/main.py                       # on the device
    python3 examples/check/main.py --headless [--quick]  # no screen: the automatic part
"""
import argparse
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "pocketry").is_dir():  # running from the repo, not a packaged port
    sys.path.insert(0, str(HERE.parent.parent))
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))  # for checks.py (appended: never in front of anyone else's main)

import checks  # noqa: E402


# ---- the screens -----------------------------------------------------------------------------
def build(app, run: checks.Run):
    from pocketry.core.input import BUTTONS
    from pocketry.core.ui import (
        ButtonMapper,
        Column,
        List,
        Screen,
        Text,
        component,
        use_app,
        use_frame,
        use_ref,
        use_tick,
        use_watch,
    )

    extra: list = []          # the interactive checks' results
    state = {"phase": "welcome", "now": "", "report": None, "version": 0}

    def bump(**kw):
        state.update(kw)
        state["version"] += 1

    # -- buttons
    def buttons_done():
        import pygame
        joymap = app.input.joymap
        seen = set(joymap.get("buttons", {}).values()) | {b for pair in joymap.get("axes", {}).values() for b in pair}
        if joymap.get("hat"):
            seen |= {"UP", "DOWN", "LEFT", "RIGHT"}
        missing = [b for b in BUTTONS if b not in seen]
        pads = []
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            pads.append({"name": j.get_name(), "guid": getattr(j, "get_guid", lambda: "")(),
                         "buttons": j.get_numbuttons(), "axes": j.get_numaxes(), "hats": j.get_numhats()})
        status = checks.PASS if not missing else checks.MARGINAL
        extra.append(checks.Result("Buttons", status, "all " + str(len(BUTTONS)) + " found" if not missing else
                                   f"not found: {', '.join(missing)}", {"mapping": joymap, "pads": pads,
                                    "known": bool(app.input.device)}))
        app.push(ScreenTest())

    # -- the screen
    @component
    def ScreenTest():
        from pocketry.audio import Audio, Music, TrackerView
        st = use_ref(lambda: {"t0": None, "frames": [], "done": False})
        s = st.current
        holder = use_ref(None)
        if holder.current is None:
            own = "audio" not in app.services  # silent: it's the drawing being timed, not the sound
            audio = Audio(app, backend="null", midi=False, status=None) if own else app.service("audio")
            audio.load_plugin("pk_prismo_instruments")
            audio.add("chip", "c")
            music = Music(app, bpm=140.0)
            for k in range(4):
                t = music.add_track(f"t{k}", slot="c", length=64)
                for i in range(0, 64, 3):
                    t.set(i, 48 + i % 24)
            music.play()
            holder.current = (audio, music, own)
        seconds = run.secs(5.0, 0.5)

        def tick():
            now = time.perf_counter()
            if s["t0"] is None:
                s["t0"] = now
            s["frames"].append(now)
            if not s["done"] and now - s["t0"] > seconds:
                s["done"] = True
                gaps = sorted(b - a for a, b in zip(s["frames"], s["frames"][1:])) or [1.0]
                fps = (len(s["frames"]) - 1) / (s["frames"][-1] - s["frames"][0]) if len(s["frames"]) > 1 else 0
                worst = gaps[int(len(gaps) * 0.99) - 1] * 1000
                audio, music, own = holder.current
                music.stop()
                if own:
                    audio.close()  # the sound card is the next check's
                status = checks.PASS if fps > 50 else checks.MARGINAL if fps > 30 else checks.FAIL
                extra.append(checks.Result("Screen", status, f"the tracker playing four tracks: {fps:.0f} frames a "
                                           f"second, worst 1% {worst:.0f} ms", {"fps": round(fps, 1),
                                                                                "worst_ms": round(worst, 1)}))
                app.pop()
                start_automatic()
        use_frame(tick)
        use_tick(1 / 120)  # draw every frame: that is what is being measured
        return Screen(TrackerView(), title="Screen test", hints="drawing the busiest page...")

    # -- the automatic part, on a thread of its own
    def start_automatic():
        bump(phase="running")
        run.progress = lambda text: bump(now=text)

        def work():
            checks.run_all(run)
            path = checks.write_report(run, app.user_dir / "reports", extra)
            try:
                checks.write_profile(run)
            except OSError as exc:
                run.results.append(checks.Result("Profile", checks.ERROR, str(exc)))
            bump(phase="done", report=path)
        threading.Thread(target=work, name="pocketry-check", daemon=True).start()

    @component
    def Main():
        app_ = use_app()
        use_watch(lambda: state["version"])
        use_tick(0.5)
        rows = [(r.name, checks.MARK[r.status].strip() or "-") for r in extra + run.results]
        if state["phase"] == "welcome":
            def on_button(ev):
                if ev.kind != "press":
                    return False
                if ev.button == "A":
                    bump(phase="buttons")
                    if app_.input.device:       # one Pocketry knows: nothing to ask
                        buttons_done()
                    else:
                        app_.push(ButtonMapper(on_done=buttons_done))
                elif ev.button == "B":
                    app_.quit()
                else:
                    return False
                return True
            return Screen(Column(Text("Pocketry Check", style="title"),
                                 Text("About five minutes. It asks for each button if it doesn't know this device, then measures "
                                      "everything else by itself: leave it be until it says done.", style="note"),
                                 style="center"),
                          title="CHECK", hints="A start   B quit", on_button=on_button)
        if state["phase"] == "done":
            def on_button(ev):
                if ev.kind == "press" and ev.button in ("B", "START"):
                    app_.quit()
                    return True
                return False
            return Screen(Text(f"Report: {state['report'].name if state['report'] else '?'} in user/reports",
                               style="caption"), List(rows), title="DONE",
                          hints="B quit (the profile is saved)", on_button=on_button)
        return Screen(Text(state["now"] or "...", style="caption"), List(rows), title="CHECKING",
                      hints="leave it be: this takes a few minutes")

    return Main


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--headless", action="store_true", help="no screen: run the automatic checks and print the report")
    ap.add_argument("--quick", action="store_true", help="seconds, not minutes (for trying it out)")
    ap.add_argument("--out", help="where to write the report (default: user/reports)")
    ap.add_argument("--no-profile", action="store_true", help="don't write the device profile")
    args = ap.parse_args(argv)
    run = checks.Run(quick=args.quick)
    if args.headless:
        run.progress = lambda text: print(f"  {text}", file=sys.stderr)
        checks.run_all(run)
        path = checks.write_report(run, args.out or HERE / "user" / "reports")
        if not args.no_profile:
            checks.write_profile(run)
        print(checks.report_text(run))
        print(f"\n(written to {path})")
        return 0 if not any(r.status == checks.ERROR for r in run.results) else 1
    from pocketry.core import App
    app = App("Pocketry Check", HERE, reopen_last=False)
    app.run(build(app, run)())
    return 0


if __name__ == "__main__":
    sys.exit(main())
