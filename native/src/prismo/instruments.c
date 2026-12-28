/* instruments.c -- Prismo Instruments (library pk_prismo_instruments): Prismo's harp, hurdy-gurdy,
 * war horns, drone, frogs and the rest (prismo-instruments/, GPL-3.0-or-later), each a Pocketry
 * module under its own id.
 *
 * The drone's load_sample: [0] 7300, [1] which sample (0-3), [2] its root note, [3] its sample
 * rate, then the sound (mono); or [4] PK_STREAM_MARK and [5] a stream.
 */
#include "pocketry.h"
#include "prismo_instruments.h"

#include <stdlib.h>
#include <string.h>

#define MOST 128
#define MAGIC 7300.f

typedef struct {
    const pk_ctx *ctx;
    prismo_instrument *p;
    prismo_instrument_streams streams;
} player;

static void *make(int index, const pk_ctx *ctx) {
    player *m = (player *)calloc(1, sizeof(player));
    if (!m) return NULL;
    m->ctx = ctx;
    m->p = prismo_instrument_new(prismo_instruments_id(index), ctx->sample_rate, ctx->max_block);
    if (!m->p) {
        free(m);
        return NULL;
    }
    if (ctx->host) {
        m->streams = (prismo_instrument_streams){ctx->host->self, ctx->host->block_frames, ctx->host->block, ctx->host->frames};
        prismo_instrument_set_streams(m->p, &m->streams);
    }
    return m;
}
static void destroy(void *self) {
    prismo_instrument_free(((player *)self)->p);
    free(self);
}
static void reset(void *self) { prismo_instrument_reset(((player *)self)->p); }
static void set_param(void *self, int i, float v) { prismo_instrument_set(((player *)self)->p, i, v); }
static void process(void *self, float *io, int frames) {
    player *m = (player *)self;
    prismo_instrument_set_tempo(m->p, m->ctx->bpm);
    prismo_instrument_render_add(m->p, io, frames);
}
static float readout(void *self, int what) { return prismo_instrument_readout(((player *)self)->p, what); }
static void event(void *self, const pk_event *ev) {
    prismo_instrument *p = ((player *)self)->p;
    switch (ev->type) {
    case PK_EV_NOTE_ON: prismo_instrument_note_on(p, ev->note, ev->value); break;
    case PK_EV_NOTE_OFF: prismo_instrument_note_off(p, ev->note); break;
    case PK_EV_ALL_OFF: prismo_instrument_all_off(p); break;
    case PK_EV_BEND: prismo_instrument_bend(p, ev->value); break;
    case PK_EV_PRESSURE: prismo_instrument_pressure(p, ev->note, ev->value); break;
    case PK_EV_NOTE_BEND: prismo_instrument_note_bend(p, ev->note, ev->value); break;
    case PK_EV_TUNE: prismo_instrument_tune(p, ev->note, ev->value); break;
    case PK_EV_SLIDE: prismo_instrument_slide(p, ev->note, ev->value); break;
    case PK_EV_POLYPHONY: prismo_instrument_polyphony(p, (int)(ev->value + 0.5f)); break;
    default: break;
    }
}
static int load(void *self, const float *b, int n, float rate) {
    prismo_instrument *p = ((player *)self)->p;
    (void)rate;
    if (n < 5 || b[0] != MAGIC) return -1;
    if (n >= 6 && b[4] == PK_STREAM_MARK) return prismo_instrument_load_stream(p, (int)b[1], (int)b[5], b[3], (int)b[2]);
    return prismo_instrument_load_sample(p, (int)b[1], b + 4, n - 4, b[3], (int)b[2]);
}

/* create() isn't told which module it is making, so each has one of its own */
#define EACH(X)                                                                                                 \
    X(0) X(1) X(2) X(3) X(4) X(5) X(6) X(7) X(8) X(9) X(10) X(11) X(12) X(13) X(14) X(15) X(16) X(17) X(18)   \
    X(19) X(20) X(21) X(22) X(23) X(24) X(25) X(26) X(27) X(28) X(29) X(30) X(31)
#define CREATE(n) static void *create_##n(const pk_ctx *ctx) { return make(n, ctx); }
#define NAME(n) create_##n,
EACH(CREATE)
static void *(*const create[])(const pk_ctx *) = {EACH(NAME)};
#define ROOM (int)(sizeof(create) / sizeof(create[0]))

const pk_module_desc *pk_module_entry(int index) {
    static pk_module_desc d[ROOM];
    static pk_param_info params[ROOM][MOST]; /* the same table as the engine's, in Pocketry's own type */
    if (index < 0 || index >= prismo_instruments_count() || index >= ROOM) return NULL;
    if (!d[index].abi) {
        const prismo_instrument_param *q = prismo_instruments_params(index);
        const int n = prismo_instruments_param_count(index);
        if (n > MOST) return NULL;
        for (int i = 0; i < n; i++) {
            const int flags = (q[i].flags & PRISMO_INSTRUMENT_LOG ? PK_PARAM_LOG : 0) |
                              (q[i].flags & PRISMO_INSTRUMENT_STEPPED ? PK_PARAM_STEPPED : 0) |
                              (q[i].flags & PRISMO_INSTRUMENT_TOGGLE ? PK_PARAM_TOGGLE : 0);
            params[index][i] = (pk_param_info){q[i].id, q[i].label, q[i].unit, q[i].min, q[i].max, q[i].def, flags};
        }
        d[index] = (pk_module_desc){PK_ABI_VERSION, prismo_instruments_id(index), prismo_instruments_name(index), PK_SOURCE,
                                    n, params[index], create[index], destroy, reset, set_param, process,
                                    prismo_instruments_samples(index) ? load : NULL, readout, event};
    }
    return &d[index];
}
