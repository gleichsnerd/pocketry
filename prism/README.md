# Prism

**A deep polyphonic synthesizer in portable C.** Wavetables, samples, grains
and spectra; a modulation matrix with sixty-four routes; a twelve-slot effects
rack. No dependencies beyond the C standard library and threads, real-time
safe, and small enough for a handheld.

```c
#include "prism.h"

prism *p = prism_new(48000.f, 512);
prism_set_by_id(p, "a_unison", 7);
prism_set_choice(p, "f1_type", "LADDER");
prism_note_on(p, 60, 0.8f);
prism_render(p, buffer, 512);          /* stereo, interleaved, float */
prism_free(p);
```

```python
from prism_synth import Synth

synth = Synth(48000)
synth.load_patch("Glass pad")
synth.save_wav("pad.wav", synth.play([57, 60, 64], seconds=2, release=2))
```

---

## What's inside

| | |
|---|---|
| **Oscillators** | Three (A, B, C), each a **wavetable** (band-limited at every octave, up to 256 frames), a **sample** or multisample (up to 128 key and velocity zones), **granular** or **spectral**. Unison up to 16 with detune, blend, width and spread; two warps each from eighteen modes (sync, PWM, phase distortion, FM, AM, ring, fold…). |
| **Sub & noise** | A sub oscillator (four shapes, ±2 octaves) and a noise source (coloured white noise, or a sample of its own). |
| **Filters** | Two, serial or parallel, of seventeen kinds: low/high/band 6–24 dB, notch, peak, comb ±, allpass, formant, ladder, diffuse, ring. Drive, key tracking, stereo spread. |
| **Modulation** | Four envelopes with curves, ten LFOs (classic shapes, drawn shapes, Lorenz and Rössler attractors; free, per-note or one-shot), eight macros, velocity, key, mod wheel, pressure, slide, per-note random, rise and fall. A 64-route matrix where each route has an aux source it's scaled by and a curve. |
| **Effects** | Twelve slots of: hall, reverb, convolution, delay, chorus, flanger, phaser, dimension, frequency shifter, compressor, multiband (upward and downward), EQ, distortion (nine shapers), filter, utility. Each slot can run on the main path, a send bus, one band of a three-way split, or the mid or side. |
| **Playing** | Poly, mono and legato with glide; MPE (per-note bend, pressure, slide); microtuning; tempo sync. |
| **Performance** | Voices can be spread over worker threads; unison and impulse-response length can be capped per device. Everything allocated up front; nothing on the audio path allocates or locks. |

All 843 parameters are listed in [docs/parameters.md](docs/parameters.md).

## Building

Prism is two C files and some headers; it builds anywhere with a C11 compiler.

```sh
make              # build/libprism.a and build/libprism.so (.dylib on macOS)
make test         # C and Python tests
make examples     # build/render_chord: writes chord.wav
make install      # PREFIX=/usr/local
```

or with CMake:

```sh
cmake -B build -DBUILD_SHARED_LIBS=ON && cmake --build build && ctest --test-dir build
```

or drop `src/` and `include/` into your own project and compile `src/prism.c`
and `src/prism_engine.c` with
`-Iinclude -Isrc -Isrc/pocketry -Dpk_module_entry=prism__module_entry -DPK_EXPORT=`
(and link `-lm -lpthread`).

## Using it from C

The whole API is in [`include/prism.h`](include/prism.h). In short:

- **Parameters** by index or id: `prism_set`, `prism_set_by_id`,
  `prism_set_choice` (for stepped ones, by name), `prism_get`,
  `prism_param_info` for ranges and labels. Continuous parameters glide
  over 20 ms so automation doesn't click; `prism_set_now` jumps.
- **Notes and expression**: `prism_note_on/off`, `prism_pitch_bend`,
  `prism_note_bend`, `prism_pressure`, `prism_slide`, `prism_tune`.
- **Rendering**: `prism_render` (replace) or `prism_render_add` (mix in).
  Any length; it's split into blocks internally.
- **Sound data**: `prism_load_wavetable`, `prism_load_sample` (a zone map) or
  `prism_load_sample_simple`, `prism_load_noise`, `prism_draw_lfo`,
  `prism_load_impulse`. These copy what they're given and allocate, so call
  them between renders.
- **Small devices**: `prism_set_limits` caps unison, impulse-response length
  and worker threads.

See [`examples/render_chord.c`](examples/render_chord.c) for a complete program.

## Using it from Python

The `prism_synth` package (in [`python/`](python)) wraps the library with
`ctypes`, so it needs no compiler of its own:

```sh
make python && pip install ./python   # bundles libprism and the factory content
# or, from the source tree: make && PYTHONPATH=python python3 ...
```

```python
from prism_synth import Synth, factory_patches

synth = Synth(48000)
synth.load_patch("Reese")                      # factory patches: factory_patches()
synth["f1_cutoff"] = 400                       # parameters by id
synth.choose("fx3_type", "HALL")               # choices by name
synth.load_wavetable_file("b", "Formant")      # a factory table, or any WAV
synth.load_sample_file("c", "piano_c4.wav", root=60)
audio = synth.play(48, seconds=1.5, release=1)  # array('f'), interleaved stereo
synth.save_wav("reese.wav", audio)
synth.save_patch("my reese.json")
```

`render_numpy(frames)` returns a `(frames, 2)` array if you have NumPy.
[`examples/render_patches.py`](examples/render_patches.py) renders every
factory patch.

## Patches

A patch is a small JSON file: the parameters that differ from their defaults,
and optionally the wavetables to load.

```json
{
  "version": 1,
  "module": "prism",
  "name": "My pad",
  "values": {"a_unison": 4, "a_detune": 9, "f1_cutoff": 2400, "fx1_type": 15},
  "wavetables": {"a": "Formant"}
}
```

Six factory patches live in [`presets/`](presets), and three factory
wavetables in [`wavetables/`](wavetables). Wavetable WAVs are single cycles
back to back; the cycle length comes from the file's `clm ` chunk (as most
wavetable editors write it), else 2048.

## Documentation

- [docs/architecture.md](docs/architecture.md): how a voice and the rack are put together.
- [docs/parameters.md](docs/parameters.md): every parameter (generated by `make docs`).
- [docs/sound-data.md](docs/sound-data.md): wavetables, sample maps, streaming and the engine's data messages.

## Layout

```
include/prism.h        the public API
src/prism.c            the API, hosting the engine
src/prism_engine.c     the engine: voices, modulation, the rack's routing
src/prism_fx.h         the effects
src/prism_protocol.h   the engine's data messages
src/pocketry/          the small module ABI and DSP helpers the engine is written against
python/prism_synth/    Python bindings
presets/, wavetables/  factory content
examples/, tests/, tools/, docs/
```

## Origins

Prism was written as the flagship engine of
[Pocketry](https://github.com/gleichsnerd/pocketry), a synth framework for
handheld game consoles, and is still built there from this folder. The engine
is a module in Pocketry's small plugin ABI (`src/pocketry/pocketry.h`); the
public API in `prism.h` hosts that one module so you don't need the rest.

## License

MIT; see [LICENSE](LICENSE).
