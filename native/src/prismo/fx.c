/* fx.c -- Prismo's effects (library pk_prismo_fx): the fifteen of Prismo Engine's rack and its limiter
 * (prismo-engine/, GPL-3.0-or-later), each played as a Pocketry module.
 *
 *   prismo_reverb   prismo_hall    prismo_delay       prismo_convolve
 *   prismo_chorus   prismo_flanger prismo_phaser      prismo_dimension  prismo_freqshift
 *   prismo_comp     prismo_multiband  prismo_limiter  prismo_distortion
 *   prismo_eq       prismo_filter  prismo_utility
 *
 * The engine's knobs all go from 0 to 1. Here each is in the units it stands for (ms, Hz, dB) and
 * turned back into the knob, so the same settings sound the same as they do in Prismo. Every one but
 * the limiter ends with MIX, LO CUT and HI CUT: for those that play in time or space (reverb to
 * freqshift) the dry sound stays whole up to half way, and the cuts are the effect's own sound's.
 *
 * prismo_convolve's load_sample takes an impulse response: mono frames, or
 *   [7194, 0, channels, rate, samples...]   interleaved; no channels clears it
 * With none it plays a reverb.
 *
 * readouts: 0 how loud the effect's own sound is; the limiter's, how many dB it turns down.
 */
#include "pocketry.h"
#include "prismo_engine.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define KNOBS PRISMO_FX_KNOBS
#define MAGIC_IR 7194.f
#define LONGEST_IR 12.f

#define PLAIN 0
#define LOG PK_PARAM_LOG
#define STEPS PK_PARAM_STEPPED
#define SQUARE 16 /* slow about the middle: the frequency shifter's */
#define YES_NO "OFF|ON"

/* What a knob stands for: at 0 it is `lo`, at 1 `hi`. */
typedef struct {
    const char *id, *label, *unit;
    float lo, hi, def;
    int how;
} knob;

typedef struct {
    int type; /* PRISMO_FX_* */
    const char *id, *name;
    float mix;
    knob k[KNOBS];
} effect;

static const effect effects[] = {
    {PRISMO_FX_REVERB, "prismo_reverb", "Prismo Reverb", 0.13f,
     {{"size", "SIZE", "", 0.f, 1.f, 0.5f, PLAIN}, {"decay", "DECAY", "s", 0.3f, 20.f, 2.45f, LOG},
      {"damp", "DAMP", "", 0.f, 1.f, 0.5f, PLAIN}, {"predelay", "PREDELAY", "ms", 0.f, 250.f, 20.f, PLAIN},
      {"width", "WIDTH", "", 0.f, 1.f, 1.f, PLAIN}, {"low_cut", "LOW CUT", "Hz", 10.f, 1000.f, 100.f, LOG},
      {"bloom", "BLOOM", "ms", 0.f, 700.f, 0.f, PLAIN}}},
    {PRISMO_FX_HALL, "prismo_hall", "Prismo Hall", 0.3f,
     {{"size", "SIZE", "", 0.f, 1.f, 0.5f, PLAIN}, {"decay", "DECAY", "s", 0.3f, 20.f, 2.45f, LOG},
      {"damp", "DAMP", "", 0.f, 1.f, 0.5f, PLAIN}, {"predelay", "PREDELAY", "ms", 0.f, 250.f, 20.f, PLAIN},
      {"width", "WIDTH", "", 0.f, 1.f, 1.f, PLAIN}, {"low_damp", "LOW DAMP", "Hz", 10.f, 20000.f, 447.2f, LOG},
      {"bloom", "BLOOM", "ms", 0.f, 700.f, 0.f, PLAIN}}},
    {PRISMO_FX_DELAY, "prismo_delay", "Prismo Delay", 0.3f,
     {{"time_l", "TIME L", "ms", 1.f, 2000.f, 350.f, LOG}, {"time_r", "TIME R", "ms", 1.f, 2000.f, 350.f, LOG},
      {"feedback", "FEEDBACK", "", 0.f, 1.f, 0.35f, PLAIN}, {"tone", "TONE", "Hz", 200.f, 20000.f, 2000.f, LOG},
      {"mode", "MODE", "STEREO|PINGPONG|MONO", 0.f, 2.f, 1.f, STEPS}, {"sync", "SYNC", PK_DIVISIONS, 0.f, 15.f, 0.f, STEPS}}},
    {PRISMO_FX_CHORUS, "prismo_chorus", "Prismo Chorus", 0.5f,
     {{"rate", "RATE", "Hz", 0.05f, 5.f, 0.5f, LOG}, {"depth", "DEPTH", "ms", 0.f, 8.f, 4.f, PLAIN},
      {"delay", "DELAY", "ms", 1.f, 30.f, 15.5f, PLAIN}, {"feedback", "FEEDBACK", "", 0.f, 1.f, 0.f, PLAIN},
      {"tone", "TONE", "Hz", 500.f, 20000.f, 3162.f, LOG}, {"width", "WIDTH", "", 0.f, 2.f, 1.f, PLAIN}}},
    {PRISMO_FX_FLANGER, "prismo_flanger", "Prismo Flanger", 0.5f,
     {{"rate", "RATE", "Hz", 0.02f, 5.f, 0.316f, LOG}, {"depth", "DEPTH", "ms", 0.f, 5.f, 2.5f, PLAIN},
      {"feedback", "FEEDBACK", "", -0.95f, 0.95f, 0.f, PLAIN}, {"delay", "DELAY", "ms", 0.1f, 10.f, 5.05f, PLAIN},
      {"stereo", "STEREO", "", 0.f, 1.f, 0.5f, PLAIN}}},
    {PRISMO_FX_PHASER, "prismo_phaser", "Prismo Phaser", 0.4f,
     {{"rate", "RATE", "Hz", 0.02f, 10.f, 0.447f, LOG}, {"depth", "DEPTH", "", 0.f, 1.f, 0.5f, PLAIN},
      {"feedback", "FEEDBACK", "", 0.f, 1.f, 0.5f, PLAIN}, {"centre", "CENTRE", "Hz", 100.f, 8000.f, 894.f, LOG},
      {"stages", "STAGES", "2|4|6|8|10|12|14|16|18|20|22|24|26|28|30|32", 0.f, 15.f, 2.f, STEPS},
      {"stereo", "STEREO", "", 0.f, 1.f, 0.5f, PLAIN}}},
    {PRISMO_FX_DIMENSION, "prismo_dimension", "Prismo Dimension", 0.13f,
     {{"size", "SIZE", "ms", 3.f, 30.f, 16.5f, PLAIN}, {"rate", "RATE", "Hz", 0.05f, 2.f, 0.316f, LOG},
      {"depth", "DEPTH", "ms", 0.2f, 3.2f, 1.7f, PLAIN}, {NULL, NULL, NULL, 0.f, 1.f, 0.f, PLAIN},
      {"width", "WIDTH", "", 0.f, 1.f, 0.5f, PLAIN}}},
    {PRISMO_FX_FREQ_SHIFT, "prismo_freqshift", "Prismo Freq Shift", 0.35f,
     {{"shift", "SHIFT", "Hz", -2000.f, 2000.f, 0.f, SQUARE}, {"feedback", "FEEDBACK", "", 0.f, 1.f, 0.f, PLAIN},
      {"stereo", "STEREO", "", 0.f, 1.f, 0.f, PLAIN}}},
    {PRISMO_FX_CONVOLVE, "prismo_convolve", "Prismo Convolve", 0.19f,
     {{"length", "LENGTH", "", 0.f, 1.f, 1.f, PLAIN}, {NULL, NULL, NULL, 0.f, 1.f, 0.f, PLAIN},
      {"low_cut", "LOW CUT", "Hz", 10.f, 2000.f, 20.f, LOG}, {"high_cut", "HIGH CUT", "Hz", 500.f, 20000.f, 20000.f, LOG},
      {"width", "WIDTH", "", 0.f, 2.f, 1.f, PLAIN}}},
    {PRISMO_FX_COMP, "prismo_comp", "Prismo Glue", 1.f,
     {{"threshold", "THRESHOLD", "dB", 0.f, -60.f, -18.f, PLAIN}, {"ratio", "RATIO", ":1", 1.f, 20.f, 4.f, PLAIN},
      {"attack", "ATTACK", "ms", 0.05f, 100.f, 10.f, LOG}, {"release", "RELEASE", "ms", 5.f, 2000.f, 150.f, LOG},
      {"makeup", "MAKEUP", "dB", 0.f, 30.f, 0.f, PLAIN}, {"knee", "KNEE", "dB", 0.f, 12.f, 6.f, PLAIN}}},
    {PRISMO_FX_MULTIBAND, "prismo_multiband", "Prismo Multiband", 1.f,
     {{"depth", "DEPTH", "", 0.f, 1.f, 0.5f, PLAIN}, {"threshold", "THRESHOLD", "dB", 0.f, -48.f, -24.f, PLAIN},
      {"low", "LOW", "dB", -24.f, 24.f, 0.f, PLAIN}, {"mid", "MID", "dB", -24.f, 24.f, 0.f, PLAIN},
      {"high", "HIGH", "dB", -24.f, 24.f, 0.f, PLAIN}, {"upward", "UPWARD", "", 0.f, 1.f, 0.5f, PLAIN}}},
    {PRISMO_FX_EQ, "prismo_eq", "Prismo EQ", 1.f, /* a Q right down makes a shelf: the first a low one, the second a high one */
     {{"freq1", "FREQ 1", "Hz", 20.f, 20000.f, 200.f, LOG}, {"gain1", "GAIN 1", "dB", -24.f, 24.f, 0.f, PLAIN},
      {"q1", "Q 1", "", 0.1f, 10.f, 1.f, LOG}, {"freq2", "FREQ 2", "Hz", 20.f, 20000.f, 4000.f, LOG},
      {"gain2", "GAIN 2", "dB", -24.f, 24.f, 0.f, PLAIN}, {"q2", "Q 2", "", 0.1f, 10.f, 1.f, LOG}}},
    {PRISMO_FX_DISTORTION, "prismo_distortion", "Prismo Distortion", 1.f,
     {{"drive", "DRIVE", "dB", 0.f, 36.f, 12.f, PLAIN},
      {"shape", "SHAPE", "TUBE|SOFT|HARD|DIODE|FOLD|SINE FOLD|ASYM|CRUSH|BITS", 0.f, 8.f, 0.f, STEPS},
      {"low_cut", "LOW CUT", "Hz", 20.f, 2000.f, 20.f, LOG}, {"tone", "TONE", "Hz", 500.f, 20000.f, 20000.f, LOG},
      {"bias", "BIAS", "", -1.f, 1.f, 0.f, PLAIN}, {"output", "OUTPUT", "dB", -24.f, 12.f, -2.f, PLAIN},
      {"filter", "FILTER", "Hz", 20.f, 20000.f, 20.f, LOG}, {"filter_at", "FILTER AT", "BEFORE|AFTER", 0.f, 1.f, 0.f, STEPS}}},
    {PRISMO_FX_FILTER, "prismo_filter", "Prismo Filter", 1.f,
     {{"type", "TYPE", "LOW|BAND|HIGH|NOTCH", 0.f, 3.f, 0.f, STEPS}, {"cutoff", "CUTOFF", "Hz", 20.f, 20000.f, 2000.f, LOG},
      {"resonance", "RESO", "", 0.f, 1.f, 0.2f, PLAIN}, {"drive", "DRIVE", "", 0.f, 1.f, 0.f, PLAIN},
      {"slope", "SLOPE", "6 DB|12 DB", 0.f, 1.f, 1.f, STEPS}}},
    {PRISMO_FX_UTILITY, "prismo_utility", "Prismo Utility", 1.f,
     {{"gain", "GAIN", "dB", -24.f, 24.f, 0.f, PLAIN}, {"width", "WIDTH", "", 0.f, 2.f, 1.f, PLAIN},
      {"pan", "PAN", "", -1.f, 1.f, 0.f, PLAIN}, {"mono_below", "MONO BELOW", "Hz", 20.f, 500.f, 20.f, LOG},
      {"flip", "FLIP", YES_NO, 0.f, 1.f, 0.f, STEPS}}},
};
#define EFFECTS (int)(sizeof(effects) / sizeof(effects[0]))
#define MOST (KNOBS + 3)

static const pk_param_info after[3] = {
    {"mix", "MIX", "", 0.f, 1.f, 1.f, 0},
    {"lo_cut", "LO CUT", "Hz", 20.f, 20000.f, 20.f, PK_PARAM_LOG},
    {"hi_cut", "HI CUT", "Hz", 20.f, 20000.f, 20000.f, PK_PARAM_LOG},
};

static float knob_at(const knob *k, float v) {
    float x;
    if (k->how == LOG) x = logf(v / k->lo) / logf(k->hi / k->lo);
    else if (k->how == SQUARE) x = 0.5f + (v < 0.f ? -0.5f : 0.5f) * sqrtf(fabsf(v) / k->hi);
    else x = (v - k->lo) / (k->hi - k->lo);
    return x < 0.f ? 0.f : x > 1.f ? 1.f : x;
}

/* ---- the rack's ------------------------------------------------------------------ */
typedef struct {
    const effect *of;
    const pk_ctx *ctx;
    prismo_fx *fx;
    float knobs[KNOBS], mix, lo, hi;
    int at[MOST]; /* a parameter's place: a knob, or KNOBS + 0..2 */
} rack;

static void rack_set(void *self, int i, float v) {
    rack *m = (rack *)self;
    const int k = m->at[i];
    if (k < KNOBS) m->knobs[k] = knob_at(&m->of->k[k], v);
    else if (k == KNOBS) m->mix = v;
    else if (k == KNOBS + 1) m->lo = v;
    else m->hi = v;
}
static void rack_free(void *self) {
    prismo_fx_free(((rack *)self)->fx);
    free(self);
}
static void *rack_new(const pk_ctx *ctx, int which) {
    rack *m = (rack *)calloc(1, sizeof(rack));
    if (!m) return NULL;
    m->of = &effects[which], m->ctx = ctx;
    m->fx = prismo_fx_new(ctx->sample_rate, ctx->max_block);
    if (!m->fx) {
        free(m);
        return NULL;
    }
    int n = 0;
    for (int k = 0; k < KNOBS; k++) {
        if (!m->of->k[k].id) continue;
        m->at[n++] = k;
        m->knobs[k] = knob_at(&m->of->k[k], m->of->k[k].def);
    }
    for (int k = 0; k < 3; k++) m->at[n++] = KNOBS + k;
    m->mix = m->of->mix, m->lo = 20.f, m->hi = 20000.f;
    return m;
}
static void rack_reset(void *self) { prismo_fx_reset(((rack *)self)->fx); }
static void rack_process(void *self, float *io, int frames) {
    rack *m = (rack *)self;
    prismo_fx_process(m->fx, m->of->type, io, frames, m->knobs, m->mix, m->ctx->bpm > 0.f ? m->ctx->bpm : 120.f, m->lo, m->hi);
}
static float rack_readout(void *self, int what) { return what == 0 ? prismo_fx_peak(((rack *)self)->fx) : 0.f; }
static int rack_load(void *self, const float *data, int frames, float rate) {
    rack *m = (rack *)self;
    if (frames >= 4 && data[0] == MAGIC_IR) {
        const int channels = (int)data[2];
        if (channels <= 0) return prismo_fx_load_impulse(m->fx, NULL, 0, 0, 0.f, 0.f);
        return prismo_fx_load_impulse(m->fx, data + 4, (frames - 4) / channels, channels, data[3] > 0.f ? data[3] : rate, LONGEST_IR);
    }
    return prismo_fx_load_impulse(m->fx, data, frames, 1, rate, LONGEST_IR);
}

/* a module's create isn't told which it is, so each effect has its own */
#define MAKE(n) static void *new_##n(const pk_ctx *c) { return rack_new(c, n); }
MAKE(0) MAKE(1) MAKE(2) MAKE(3) MAKE(4) MAKE(5) MAKE(6) MAKE(7) MAKE(8) MAKE(9) MAKE(10) MAKE(11) MAKE(12) MAKE(13) MAKE(14)
static void *(*const makes[])(const pk_ctx *) = {new_0, new_1, new_2,  new_3,  new_4,  new_5,  new_6, new_7,
                                                 new_8, new_9, new_10, new_11, new_12, new_13, new_14};
_Static_assert(sizeof(makes) / sizeof(makes[0]) == sizeof(effects) / sizeof(effects[0]), "each effect has its maker");
_Static_assert(sizeof(effects) / sizeof(effects[0]) == PRISMO_FX_TYPES - 1, "every effect of the rack is here");

/* ---- the limiter ------------------------------------------------------------------- */
enum { LM_GAIN, LM_CEILING, LM_RELEASE, LM_COUNT };
static const pk_param_info limiter_params[LM_COUNT] = {
    {"gain", "GAIN", "dB", 0.f, 24.f, 0.f, 0},
    {"ceiling", "CEILING", "dB", -12.f, 0.f, -0.3f, 0},
    {"release", "RELEASE", "ms", 10.f, 1000.f, 100.f, PK_PARAM_LOG},
};
typedef struct {
    prismo_limiter *l;
    float p[LM_COUNT];
} limiter;
static void *limiter_new(const pk_ctx *ctx) {
    limiter *m = (limiter *)calloc(1, sizeof(limiter));
    if (!m) return NULL;
    for (int i = 0; i < LM_COUNT; i++) m->p[i] = limiter_params[i].def;
    m->l = prismo_limiter_new(ctx->sample_rate);
    if (m->l) return m;
    free(m);
    return NULL;
}
static void limiter_free(void *self) {
    prismo_limiter_free(((limiter *)self)->l);
    free(self);
}
static void limiter_reset(void *self) { prismo_limiter_reset(((limiter *)self)->l); }
static void limiter_set(void *self, int i, float v) { ((limiter *)self)->p[i] = v; }
static void limiter_process(void *self, float *io, int frames) {
    limiter *m = (limiter *)self;
    prismo_limiter_process(m->l, io, frames, m->p[LM_GAIN], m->p[LM_CEILING], m->p[LM_RELEASE]);
}
static float limiter_readout(void *self, int what) { return what == 0 ? prismo_limiter_reduction(((limiter *)self)->l) : 0.f; }

const pk_module_desc *pk_module_entry(int index) {
    static pk_module_desc descs[EFFECTS + 1];
    static pk_param_info params[EFFECTS][MOST];
    if (index < 0 || index > EFFECTS) return NULL;
    pk_module_desc *d = &descs[index];
    if (d->abi) return d;
    if (index == EFFECTS) {
        *d = (pk_module_desc){PK_ABI_VERSION, "prismo_limiter", "Prismo Limiter", PK_EFFECT, LM_COUNT, limiter_params, limiter_new,
                              limiter_free, limiter_reset, limiter_set, limiter_process, NULL, limiter_readout, NULL};
        return d;
    }
    const effect *e = &effects[index];
    pk_param_info *p = params[index];
    int n = 0;
    for (int i = 0; i < KNOBS; i++) {
        const knob *k = &e->k[i];
        if (k->id) p[n++] = (pk_param_info){k->id, k->label, k->unit, fminf(k->lo, k->hi), fmaxf(k->lo, k->hi), k->def, k->how & ~SQUARE};
    }
    memcpy(p + n, after, sizeof(after));
    p[n].def = e->mix;
    *d = (pk_module_desc){PK_ABI_VERSION, e->id, e->name, PK_EFFECT, n + 3, p, makes[index], rack_free, rack_reset, rack_set,
                          rack_process, e->type == PRISMO_FX_CONVOLVE ? rack_load : NULL, rack_readout, NULL};
    return d;
}
