# Writing a module

An instrument or effect of your own, in C.

A module is a C struct of function pointers. Sources add into the stereo
buffer, effects process it in place. Copy any of `native/src/instruments/`
or `native/src/effects/fx.c` (`pk_dsp.h` has the small helpers they share), then:

```sh
python3 tools/build_native.py --module my_module.c
```

and load it from the app with `app.engine.load_plugin("my_module")`.

Rules for `process()`: no allocation, no locks, no system calls. Parameters
arrive already clamped and smoothed (about 20 ms) through `set_param`, which
the engine calls on the audio thread. `load_sample` is never called while
`process` runs. Details are in `native/include/pocketry.h`.

A module that plays long sounds can take a stream rather than the sound:
`ctx->host` (NULL where there are none, as on the web) hands out blocks of
it on the audio thread without ever waiting, and a `pk_reader` reads it a
frame at a time (`pk_reader_begin` at the top of every `process`, since a
block is only good until it returns). `drone.c` shows both ways in.

To play notes, give the module an `event` function. Note on and off, pitch
bend and pressure arrive on the audio thread between `process` calls, on a
64-frame boundary (1.3 ms at 48 kHz). `pk_voice.h` has voice allocation
(reuse, idle, quietest released, then oldest) and an attack/release
envelope; `native/src/instruments/osc.c` is a complete example.

From Python, notes go to every module that takes them, or to one:

```python
audio.note_on(60, 0.8)          # middle C
audio.note_off(60)
audio.note_slot = "lead"        # only the slot keyed "lead" hears notes
engine.note_on(64, when=engine.frames + 24000)   # half a second from now
```

`when` is a position on the engine's frame clock, which is what the
sequencer schedules against.

ABI version 2 added `event`; version 3 added the tempo to `pk_ctx` (`ctx->bpm`,
for tempo-synced effects, with `pk_division_beats` for note values). Modules
built for an older version are refused with a clear error; rebuild them
against the new header. Give a module a `reset` that returns it to a known
state (empty buffers, reseeded noise): bounces rely on it.

A polyphonic note engine needs very little beyond its sound: `pk_poly.h`
handles voices, glide, the envelope, LEVEL and the module boilerplate.
Write a voice struct with `init`, `start` and `process`, list your
controls followed by `PK_POLY_PARAMS(...)`, and end the file with
`PK_POLY_MODULE(my_synth, "my_synth", "MY SYNTH")`. A whole one, a saw through a low-pass:

```c
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { my_synth_FILTER, my_synth_LEVEL, my_synth_A, my_synth_D, my_synth_S, my_synth_R, my_synth_GLIDE, my_synth_MODE,
       my_synth_COUNT };
static const pk_param_info my_synth_params[my_synth_COUNT] = {
    {"filter", "FILTER", "Hz", 60.f, 16000.f, 4000.f, PK_PARAM_LOG},
    PK_POLY_PARAMS(3.f, 700.f, 0.7f, 250.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[my_synth_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES];
} my_synth;
static void my_synth_init(my_synth *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->f, 0, sizeof(m->f));
}
static void my_synth_start(my_synth *m, int i, int fresh) { /* fresh: the voice was silent */
    if (!fresh) return;
    m->ph[i] = 0.f;
    memset(&m->f[i], 0, sizeof(m->f[i]));
}
static void my_synth_process(void *self, float *io, int frames) {
    my_synth *m = (my_synth *)self;
    PK_POLY_ENV(my_synth, m, env);
    const float g = pk_svf_g(m->p[my_synth_FILTER], m->sr), k = pk_svf_k(0.15f);
    const float amp = PK_POLY_LEVEL(my_synth, m) * 0.35f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d = fminf(0.45f, pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(my_synth, m), frames)) / m->sr);
        for (int i = 0; i < frames; i++) {
            float x = pk_svf_run(&m->f[vi], pk_saw(m->ph[vi], d), g, k, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += x * e;
            io[2 * i + 1] += x * e;
            m->ph[vi] += d;
            m->ph[vi] -= floorf(m->ph[vi]);
        }
    }
}
PK_POLY_MODULE(my_synth, "my_synth", "MY SYNTH")
```

A stepped control can name its steps in its unit, separated by `|`
(`"STACK|TWIN|FAN"`): the UI shows the names instead of numbers.

## Threads

| Thread | Does | Talks to the engine through |
|---|---|---|
| Main | UI, input, files, projects | `set_param` (queue), `load_sample` (brief lock) |
| Audio | The sound card's callback, entirely in C: Python is not involved | `render_s16` |
| MIDI | Reads ports, applies CC bindings, plays notes | `set_param`, `send_event` (serialised by a Python lock) |

If the audio thread ever finds the engine locked it outputs one silent block
and counts it (`engine.dropped`) instead of waiting.
