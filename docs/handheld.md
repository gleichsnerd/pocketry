# On a handheld

Packaging an app, trying it on a device, and what to do when sound breaks up.

## Packaging an app

```sh
pip install ziglang          # provides the cross-compiler
python3 tools/package_port.py examples/drift --name "Drift" --with-bench
```

Unzip `dist/drift-linux-aarch64.zip` into the ports folder
(`/userdata/roms/ports/` on KNULLI) and refresh the Ports list. On first
launch the app asks you to press each button once and saves the mapping,
unless it knows the handheld (`core/devices.py`: the TrimUI Brick Pro).
`app.input.stick("left")` reads an analog stick.

The packager includes only the layers the app imports. Drift gets core
and audio with the handheld's libraries; `examples/checklist` gets core
alone and comes out as `checklist-any.zip`, with no native code in it.

`--with-bench` adds a second entry, "Drift Benchmark". Run it once on a
new device: it measures startup, engine speed, every note engine playing an
eight-note chord (flagging any over 10% of a core, the share each of eight
players can have), the audio device at three buffer sizes and UI frame times, shows the report and saves it to
`user/bench.txt`. On any machine: `python3 -m pocketry.bench`.

**Pocketry Check** (`examples/check`, packaged as
`pocketry-check-linux-aarch64.zip`) is the fuller version, for a new
device: about five minutes, launched from Ports. It asks for each button
(and keeps the mapping), times the screen drawing the tracker with four
tracks playing, then measures on its own: the sound card at blocks of 64
to 512 (the smallest that holds), audio in, MIDI, the card's speed and a
64 KB block's latency, a big set's memory, every engine at one and eight
notes, CHIMERA at each rate, the heaviest Drone and Prism patches, 1, 4
and 8 long sounds streamed at once in real time, and a minute's held load
(clocks, heat, battery). Each check that breaks is written down with its
traceback and the next runs. The report goes to `user/reports/` (text and
JSON), and what it found to the device profile, `~/.pocketry/device.json`
(`POCKETRY_PROFILE` moves it), which every Pocketry app reads as its
defaults: the audio block, CHIMERA's rate, the stream pool's size. An
app's own settings still win. `main.py --headless --quick` runs the
automatic part anywhere in seconds.

## Environment switches

| Variable | Effect |
|---|---|
| `PK_AUDIO=native\|alsa\|sdl\|null` | Pick the audio backend (default: try them in that order) |
| `PK_AUDIO_DEVICE_BACKEND=alsa\|pulse\|coreaudio\|wasapi\|null` | Pick the device layer inside `native` |
| `PK_ALSA_DEVICE=hw:0,0` | A specific ALSA device |
| `PK_THEME=path.json` | Try a theme |
| `PK_WINDOWED=1`, `PK_FULLSCREEN=1` | Override the display mode |
| `PK_DEBUG_PAINT=1`, `PK_FULL_PRESENT=1` | See [How updates work](screens.md#how-updates-work) |

## Where it runs

| Platform | Audio | MIDI | State |
|---|---|---|---|
| Linux handheld (aarch64) | ALSA, from C | Raw device nodes, hot-plug; Bluetooth via BlueZ | CI builds and packages it. Prismo's handheld app, which is built on Pocketry, is played on a TrimUI Brick Pro |
| Linux desktop | ALSA or PulseAudio, from C | Raw device nodes | Developed here. CI runs the tests, with a null audio device |
| macOS | CoreAudio, from C | PortMidi through pygame | CI builds it and runs the tests, with a null audio device |
| Windows | WASAPI, from C | PortMidi through pygame | CI builds it and runs the tests, with a null audio device. The libraries cross-compile too |

The same app code runs everywhere. Build for Windows from any machine with
`python3 tools/build_native.py --target windows-x86_64`. The table is about
the audio layer; a core-only app needs nothing built and runs wherever
pygame does.

## When sound breaks up

`Watch(app, audio)` (`host/watch.py`) keeps `user/perf.csv`: a line a second while there's sound, with CPU, late
blocks, clocks, temperature, whether spreading channels over cores paid, and the dearest slots. An app with a lot
to play should open `Audio` with `block=512` or so, bypass slots it isn't using (they then cost nothing), and say
`FULL_SPEED = True` in its source: `package_port.py` then has the launcher hold the processor's clocks up while
it runs, and put them back after.

## What it costs

`audio.cpu()` gives the render's share of real time (smoothed and
its worst block lately) and each slot's own; `CpuView()` lists them busiest
first. `audio.set_polyphony(slot, 4)` caps a slot's voices; a full engine
takes the oldest voice but spares the lowest and highest held notes. CHIMERA's
voice, critter and mouth stop rendering after half a second of silence (they
cost as much silent as sounding), and can run their airway at a half or a third
of the host's rate, brought back up through a low-pass (`audio.chimera_rate =
"half"`, a setting, for modules added after it; "auto", the default, is half
on ARM handhelds and full elsewhere; `PK_CHIMERA_RATE=half` in the
environment does the same). A tract costs about the square of its rate:
on this desktop, voice 42% of a core at full, 17% at half, 14% at a third;
critter 44%, 10%, 5%; mouth 13%, 8%, 6%. Half loses only breath noise above
12 kHz; a third, above 8 kHz. `python3 tools/cpu_budget.py` times every
engine with 1 and 8 notes on the machine it runs on; run it on the handheld.

**More than one core.** `audio.engine.set_threads(2)` renders the mixer's
channels side by side, on up to three threads beside the audio thread. The
sound is the same to the bit; an app with several dear channels gets it
sooner (Prismo's fullest bar takes about 60% of the time on two cores).
Give Prism slots no workers of their own then (`"prism": {"threads": 0}` in
the profile). When it doesn't pay, because other programs have the cores, the
engine goes back to one for a while by itself. `tools/race_channels.c` runs it
under ThreadSanitizer.
