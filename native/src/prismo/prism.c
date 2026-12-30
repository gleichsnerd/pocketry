/* prism.c -- Prism (library pk_prism): Prismo Engine (prismo-engine/, GPL-3.0-or-later) played as
 * a Pocketry module.
 *
 * The engine is its own package with its own API (prismo-engine/include/prismo_engine.h); this
 * adapter is all Pocketry needs of it. The host smooths parameters and delivers events between
 * process calls, so values go in with prismo_set_now and events land at the next render, as
 * they would for any module. Sound data arrives as Pocketry's load_sample messages, translated
 * here into the engine's loaders:
 *
 *   [7178 | 7179 | 7190, frame length, frames...]   a wavetable for A, B or C
 *   [7197 + osc, frame length, frames...]           the same, built off to the side; [7196]
 *                                                    swaps in every one that is ready
 *   [7203 + osc, frame length, frames...]           the table MORPH goes to, off to the side too; no frames: none
 *   [7191, osc, zones, zones x (root, key lo, key hi, vel lo, vel hi, start, frames, rate),
 *    audio...]                                       a sample map
 *   [7200, osc, side...]                             a sample's side, (left - right) / 2
 *   [7192, rate, audio...], [7201, 0, side...]       the noise's sample, and its side
 *   [7193, lfo, points...]                           a drawn LFO
 *   [7194, slot, channels, rate, samples...]         an impulse response for CONVOLVE
 *   [7195, max unison, max IR seconds, worker threads]   the device's limits
 *
 * In place of the audio, [PK_STREAM_MARK, stream] names one of the host's streams.
 *
 * readouts: the engine's (prismo_engine.h, PRISMO_READ_*).
 */
#include "pocketry.h"
#include "prismo_engine.h"

#include <stddef.h>
#include <stdlib.h>

#define MAGIC_A 7178.f
#define MAGIC_B 7179.f
#define MAGIC_C 7190.f
#define MAGIC_SAMPLE 7191.f
#define MAGIC_NOISE 7192.f
#define MAGIC_LFO 7193.f
#define MAGIC_IR 7194.f
#define MAGIC_LIMITS 7195.f
#define MAGIC_COMMIT 7196.f
#define MAGIC_LATER_A 7197.f /* B 7198, C 7199 */
#define MAGIC_SIDE 7200.f
#define MAGIC_NOISE_SIDE 7201.f
#define MAGIC_BUILTIN 7202.f
#define MAGIC_MORPH_A 7203.f /* B 7204, C 7205 */

/* the engine's parameter table is handed to the host as it is */
_Static_assert(sizeof(prismo_param) == sizeof(pk_param_info) &&
                   offsetof(prismo_param, flags) == offsetof(pk_param_info, flags),
               "prismo_param and pk_param_info are laid out alike");

typedef struct {
    prismo *p;
    const pk_ctx *ctx;
    int workers; /* worker threads asked for last (a short limits message keeps them) */
} prism;

static void *prism_create(const pk_ctx *ctx) {
    prism *m = (prism *)calloc(1, sizeof(prism));
    if (!m) return NULL;
    m->ctx = ctx;
    m->p = prismo_new(ctx->sample_rate, ctx->max_block);
    if (!m->p) {
        free(m);
        return NULL;
    }
    if (ctx->host) {
        prismo_streams s = {ctx->host->block_frames, ctx->host->self, ctx->host->block, ctx->host->frames};
        prismo_set_streams(m->p, &s);
    }
    return m;
}
static void prism_destroy(void *self) {
    prism *m = (prism *)self;
    prismo_free(m->p);
    free(m);
}
static void prism_reset(void *self) { prismo_reset(((prism *)self)->p); }
static void prism_set_param(void *self, int i, float v) { prismo_set_now(((prism *)self)->p, i, v); }
static void prism_process(void *self, float *io, int frames) {
    prism *m = (prism *)self;
    if (m->ctx->bpm > 0.f) prismo_set_tempo(m->p, m->ctx->bpm);
    prismo_render_add(m->p, io, frames);
}
static float prism_readout(void *self, int what) { return prismo_readout(((prism *)self)->p, what); }

static void prism_event(void *self, const pk_event *ev) {
    prismo *p = ((prism *)self)->p;
    switch (ev->type) {
    case PK_EV_NOTE_ON: prismo_note_on(p, ev->note, ev->value); break;
    case PK_EV_NOTE_OFF: prismo_note_off(p, ev->note); break;
    case PK_EV_ALL_OFF: prismo_all_notes_off(p); break;
    case PK_EV_BEND: prismo_pitch_bend(p, ev->value); break;
    case PK_EV_PRESSURE: prismo_pressure(p, ev->note, ev->value); break;
    case PK_EV_NOTE_BEND: prismo_note_bend(p, ev->note, ev->value); break;
    case PK_EV_TUNE: prismo_tune(p, ev->note, ev->value); break;
    case PK_EV_SLIDE: prismo_slide(p, ev->note, ev->value); break;
    case PK_EV_POLYPHONY: prismo_set_polyphony(p, ev->value > 0.f ? (int)(ev->value + 0.5f) : 0); break;
    default: break;
    }
}

/* the audio of a message from `at` on: a stream (>= 0) or frames in place (-1) */
static int stream_at(const float *data, int frames, int at) {
    return frames - at == 2 && data[at] == PK_STREAM_MARK ? (int)data[at + 1] : -1;
}

static int prism_load(void *self, const float *data, int frames, float sr) {
    prism *m = (prism *)self;
    prismo *p = m->p;
    if (frames < 2) return -1;
    const float magic = data[0];
    if (magic == MAGIC_A || magic == MAGIC_B || magic == MAGIC_C || (magic >= MAGIC_LATER_A && magic <= MAGIC_LATER_A + 2.f)) {
        int later = magic >= MAGIC_LATER_A, flen = (int)data[1];
        int osc = later ? (int)(magic - MAGIC_LATER_A) : magic == MAGIC_A ? 0 : magic == MAGIC_B ? 1 : 2;
        int count = flen > 0 ? (frames - 2) / flen : 0;
        return later ? prismo_load_wavetable_later(p, osc, data + 2, flen, count)
                     : prismo_load_wavetable(p, osc, data + 2, flen, count);
    }
    if (magic >= MAGIC_MORPH_A && magic <= MAGIC_MORPH_A + 2.f) {
        int osc = (int)(magic - MAGIC_MORPH_A), flen = (int)data[1];
        return frames == 2 ? prismo_load_morph(p, osc, NULL, 0, 0)
                           : prismo_load_morph_later(p, osc, data + 2, flen, flen > 0 ? (frames - 2) / flen : 0);
    }
    if (magic == MAGIC_COMMIT) return prismo_commit_wavetables(p);
    if (magic == MAGIC_SAMPLE) {
        if (frames < 3) return -1;
        int osc = (int)data[1], n = (int)data[2], head = 3 + 8 * (n > 0 ? n : 0);
        if (n < 0 || n > PRISMO_MAX_ZONES || frames < head) return -1;
        prismo_zone z[PRISMO_MAX_ZONES];
        for (int k = 0; k < n; k++) {
            const float *r = data + 3 + 8 * k;
            z[k] = (prismo_zone){r[0], r[1], r[2], r[3], r[4], (int)r[5], (int)r[6], r[7]};
        }
        int stream = stream_at(data, frames, head);
        return stream >= 0 ? prismo_load_sample_stream(p, osc, z, n, stream)
                           : prismo_load_sample(p, osc, z, n, data + head, frames - head);
    }
    if (magic == MAGIC_SIDE) {
        int osc = (int)data[1], stream = stream_at(data, frames, 2);
        return stream >= 0 ? prismo_load_sample_side_stream(p, osc, stream) : prismo_load_sample_side(p, osc, data + 2, frames - 2);
    }
    if (magic == MAGIC_NOISE) {
        float rate = data[1] > 0.f ? data[1] : sr;
        int stream = stream_at(data, frames, 2);
        return stream >= 0 ? prismo_load_noise_stream(p, stream, rate) : prismo_load_noise(p, data + 2, frames - 2, rate);
    }
    if (magic == MAGIC_NOISE_SIDE) {
        int stream = stream_at(data, frames, 2);
        return stream >= 0 ? prismo_load_noise_side_stream(p, stream) : prismo_load_noise_side(p, data + 2, frames - 2);
    }
    if (magic == MAGIC_LFO) return prismo_draw_lfo(p, (int)data[1], data + 2, frames - 2);
    if (magic == MAGIC_IR) {
        if (frames < 4) return -1;
        int slot = (int)data[1], ch = (int)data[2];
        if (ch <= 0) return prismo_load_impulse(p, slot, NULL, 0, 0, 0.f);
        if ((frames - 4) / ch < 2) return -1;
        return prismo_load_impulse(p, slot, data + 4, (frames - 4) / ch, ch, data[3] > 0.f ? data[3] : sr);
    }
    if (magic == MAGIC_BUILTIN) return prismo_builtin_wavetable(p, (int)data[1]);
    if (magic == MAGIC_LIMITS) {
        if (frames >= 4) m->workers = (int)data[3];
        return prismo_set_limits(p, (int)data[1], frames >= 3 ? data[2] : 0.f, m->workers);
    }
    return -1;
}

const pk_module_desc *pk_module_entry(int index) {
    static pk_module_desc d;
    if (index != 0) return NULL;
    if (!d.abi) {
        pk_module_desc x = {PK_ABI_VERSION, "prism", "Prism", PK_SOURCE, prismo_param_count(),
                            (const pk_param_info *)(const void *)prismo_param_info(0), prism_create, prism_destroy,
                            prism_reset, prism_set_param, prism_process, prism_load, prism_readout, prism_event};
        d = x;
    }
    return &d;
}
