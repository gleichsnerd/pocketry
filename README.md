<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/pocketry-lockup-dark.svg">
    <img src="brand/pocketry-lockup-light.svg" alt="Pocketry" width="466">
  </picture>
</p>

# Pocketry

A toolkit for making apps on Linux gaming handhelds, such as the TrimUI Brick and Anbernic's RG series. It draws the
screens, reads the buttons and makes the sound, so an app is a folder of Python that runs the same on your computer and
in your pocket.

It comes in three layers. Take only the ones an app needs:

| | | Needs |
|---|---|---|
| [**pocketry.core**](docs/map.md#pocketrycore) | The app toolkit: React-style screens, themes, buttons, files, projects, undo | pygame, and nothing to build |
| [**pocketry.audio**](docs/map.md#pocketryaudio) | The sound: an audio engine in C, a mixer, instruments and effects, samples, MIDI, and a step sequencer | core, and its native libraries |
| [**pocketry.prismo**](docs/map.md#pocketryprismo) | [Prismo](https://github.com/gleichsnerd/prismo)'s synth, sampler, drums, instruments and effects | audio. It's under the GPL, where the rest is MIT |

A file manager uses core alone. A groovebox uses all three, as
[Prismo's own handheld app](https://github.com/gleichsnerd/prismo/tree/main/pocket) does.

## A look around

| | | |
|---|---|---|
| ![A moonlit gothic skyline over a row of chords](docs/images/vesper.png) | ![A step sequencer in amber and black](docs/images/sequencer.png) | ![A waveform over eight sliders](docs/images/drift.png) |
| **Vesper**, a darkwave band that plays along with you | **Pocketbox**, a groovebox, in the `dust` theme | **Drift**, a slow texture machine |
| ![A sound cut onto sixteen pads](docs/images/scrapbook.png) | ![A mixer with five faders and meters](docs/images/mixer.png) | ![One screen in four themes](docs/images/themes.png) |
| **Scrapbook**, a sampling sketchpad | **Pocketbox**'s mixer | The four [themes](docs/themes.md) it comes with |

These and the rest are in [`examples/`](examples), made to be [read and copied from](docs/examples.md).

## Try it

On a computer, with Python 3 and a C compiler:

```sh
git clone https://github.com/gleichsnerd/pocketry
cd pocketry
pip install pygame
python3 examples/checklist/main.py    # core only, so there's nothing to build

python3 tools/build_native.py         # the sound libraries
python3 examples/vesper/main.py       # press Enter to start the band
```

| Handheld | Keyboard | | Handheld | Keyboard |
|---|---|---|---|---|
| D-pad | Arrows | | L1, R1 | Q, W |
| A, B | X, Z | | L2, R2 | 1, 2 |
| X, Y | S, A | | START, SELECT, MENU | Enter, Tab, Esc |

**On a handheld**, the [latest release](https://github.com/gleichsnerd/pocketry/releases/latest) has the examples ready
to go. Unzip one into the ports folder (`/userdata/roms/ports/` on KNULLI) and refresh the Ports list.
`pocketry-playground-linux-aarch64.zip` has them all behind one menu.

**In a browser**, download `pocketry-playground.html` from the same page and open it. It's the same instruments and
effects, in one file.

## Your first app

```python
from pathlib import Path

from pocketry.core import App
from pocketry.core.ui import Button, Column, Screen, Text, component, use_state


@component
def Counter():
    count, set_count = use_state(0)
    return Screen(Column(Text(f"{count}", style="hero"),
                         Button("+", on_press=lambda: set_count(count + 1)),
                         style="center", align="center"),
                  title="COUNTER")


App("Counter", Path(__file__).parent).run(Counter())
```

Save it as `main.py` in a folder of its own under `examples/`, and run it from the top of the repo with
`PYTHONPATH=. python3 examples/counter/main.py`. Then pack it for a handheld:

```sh
python3 tools/package_port.py examples/counter --name "Counter"
```

[Making an app](docs/making-apps.md) goes on from here, to sound, projects and settings.

## The docs

| Making an app | Making sound | Going further |
|---|---|---|
| [Making an app](docs/making-apps.md) | [Instruments](docs/instruments.md) | [What's in it](docs/map.md), file by file |
| [Screens](docs/screens.md) | [Sampling](docs/sampling.md) | [Writing a module](docs/writing-a-module.md) in C |
| [Themes](docs/themes.md) | [Sequencing](docs/sequencing.md) | [What has and hasn't been tested](docs/testing.md) |
| [The example apps](docs/examples.md) | [Modulation](docs/modulation.md) | [Changelog](CHANGELOG.md) |
| [On a handheld](docs/handheld.md) | [Mixing and bouncing](docs/mixing.md) | [Licences](docs/licences.md) |

## Where it stands

Pocketry is young, and still changes between versions. Each version's [changelog](CHANGELOG.md) entry says what an app
has to do to move up, so build on a [tagged version](docs/making-apps.md#versions).

- **Handhelds:** Prismo's app is played on a TrimUI Brick Pro running KNULLI. No other device has been tried yet.
  [Pocketry Check](docs/handheld.md) measures a new one in about five minutes.
- **Linux, macOS and Windows:** CI builds the libraries and runs about a thousand tests on all three for every push,
  without a sound card.

## How the repo works

| | |
|---|---|
| [`pocketry/`](pocketry) | The toolkit, a folder for each layer |
| [`native/`](native) | The audio engine, instruments and effects, in C |
| [`examples/`](examples), [`themes/`](themes), [`web/`](web) | The example apps, the themes and the browser playground |
| [`brand/`](brand) | The logo |
| [`tools/`](tools), [`tests/`](tests) | Building, packaging and releasing, and the tests |
| `prismo-engine/`, `prismo-sampler/`, `prismo-kit/`, `prismo-instruments/` | Copies from [Prismo](https://github.com/gleichsnerd/prismo), brought across by `tools/sync_prismo_engine.sh`. Change them there, or the next sync undoes it |

```sh
python3 -m unittest discover -s tests    # the tests
ruff check                               # the style rules, in ruff.toml
python3 tools/screenshots.py             # the pictures on this page
```

## License

Pocketry is [MIT](LICENSE). The four `prismo-*` folders are GPL-3.0-or-later, and so is a build that includes them, as a
whole. `python3 tools/build_native.py --without-prismo` makes one without them. [Licences](docs/licences.md) has the
details, and everyone else's work that Pocketry uses.
