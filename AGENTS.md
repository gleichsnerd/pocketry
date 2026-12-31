# Working on Pocketry

For coding agents, and anyone new here. [README.md](README.md) says what Pocketry is.

## How it fits together

Three layers in `pocketry/`, and each may use only those before it:

1. **`core/`**: screens, buttons, files and projects. It's Python and pygame, and knows nothing of sound.
2. **`audio/`**: the sound. Its engine, instruments and effects are C, in `native/`, and Python loads them as libraries.
   In it, `host/` never imports `sequencing/`.
3. **`prismo/`**: [Prismo](https://github.com/gleichsnerd/prismo)'s synth, sampler, drums and effects.

`examples/` are whole apps, and the best place to see how something's used. Tests hold the layers to their order.

## Where to start reading

| To change | Read |
|---|---|
| anything | [docs/map.md](docs/map.md): every part, and the file it's in |
| a screen or a component | [docs/screens.md](docs/screens.md) |
| an instrument or an effect, in C | [docs/writing-a-module.md](docs/writing-a-module.md) |
| an app | [docs/making-apps.md](docs/making-apps.md) |
| what runs on a handheld | [docs/handheld.md](docs/handheld.md) |

## Building and testing

You need Python 3, a C compiler, pygame and numpy.

```sh
python3 tools/build_native.py               # the sound libraries: again after any change to C
python3 -m unittest tests.test_files        # one file of tests
python3 -m unittest discover -s tests       # them all, which takes some minutes
ruff check                                  # the style rules, in ruff.toml
```

On a machine with no screen or sound card, put `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy` before them. CI runs the
tests on Linux, macOS and Windows for every push. [docs/testing.md](docs/testing.md) says what they cover and what they
can't.

`python3 tools/screenshots.py` takes the README's pictures again, after a change to how those apps look.

## Rules the code keeps

- **The audio callback never waits**: no locks, no allocating, no Python.
- **It has to run on a small handheld.** Redraw only what's changed, and measure what a new sound costs with
  `tools/cpu_budget.py`.
- **Projects and presets that people have still open.**
- Reference goes in `docs/`, a page for each subject, and the README stays short.
- What an app has to do to move up goes in [CHANGELOG.md](CHANGELOG.md).
- `core/` and `audio/` are MIT and `prismo/` is under the GPL, so nothing from Prismo goes in the first two.
  [docs/licences.md](docs/licences.md) has the details.

## What comes from Prismo

`prismo-engine/`, `prismo-sampler/`, `prismo-kit/` and `prismo-instruments/` are copies. **Don't change them here**: the
next sync undoes it. Make the change in [Prismo](https://github.com/gleichsnerd/prismo), and once it's in `main` there:

```sh
tools/sync_prismo_engine.sh           # or with a tag or a commit after it
```

That copies, builds, tests and commits. What joins them to Pocketry is here, in `native/src/prismo/` and
`pocketry/prismo/`, and is changed here.
