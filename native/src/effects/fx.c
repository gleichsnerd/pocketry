/* fx.c -- the bundled effects: filter, delay, reverb (library pk_fx)
 * Self-contained: copy it as a starting point for your own module. */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

/* ====================================================================== */
/* filter -- state-variable filter (EFFECT)                               */
/* ====================================================================== */

enum { FP_CUTOFF, FP_RESO, FP_MODE, FP_COUNT };
static const pk_param_info filter_params[FP_COUNT] = {
    {"cutoff", "CUTOFF", "Hz", 40.f, 16000.f, 6000.f, PK_PARAM_LOG},
    {"reso", "RESO", "", 0.f, 0.95f, 0.15f, 0},
    {"mode", "MODE", "", 0.f, 2.f, 0.f, PK_PARAM_STEPPED}, /* 0 LP, 1 BP, 2 HP */
};
typedef struct {
    float sr, p[FP_COUNT];
    float k, a1, a2, a3;
    float ic1[2], ic2[2];
} filter_mod;

static void filter_coefs(filter_mod *m) {
    float fc = clampf(m->p[FP_CUTOFF], 20.f, m->sr * 0.45f);
    float g = tanf((float)M_PI * fc / m->sr);
    m->k = 2.f - 2.f * m->p[FP_RESO];
    m->a1 = 1.f / (1.f + g * (g + m->k));
    m->a2 = g * m->a1;
    m->a3 = g * m->a2;
}
static void *filter_create(const pk_ctx *ctx) {
    filter_mod *m = (filter_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    m->p[FP_CUTOFF] = 6000.f;
    filter_coefs(m);
    return m;
}
static void filter_destroy(void *self) { free(self); }
static void filter_reset(void *self) {
    filter_mod *m = (filter_mod *)self;
    m->ic1[0] = m->ic1[1] = m->ic2[0] = m->ic2[1] = 0.f;
}
static void filter_set_param(void *self, int i, float v) {
    filter_mod *m = (filter_mod *)self;
    if (i < 0 || i >= FP_COUNT) return;
    m->p[i] = v;
    if (i != FP_MODE) filter_coefs(m);
}
static void filter_process(void *self, float *io, int frames) {
    filter_mod *m = (filter_mod *)self;
    int mode = (int)(m->p[FP_MODE] + 0.5f);
    for (int c = 0; c < 2; c++) {
        float ic1 = m->ic1[c], ic2 = m->ic2[c];
        for (int i = 0; i < frames; i++) {
            float x = io[2 * i + c] + TINY;
            float v3 = x - ic2;
            float v1 = m->a1 * ic1 + m->a2 * v3;
            float v2 = ic2 + m->a2 * ic1 + m->a3 * v3;
            ic1 = 2.f * v1 - ic1;
            ic2 = 2.f * v2 - ic2;
            io[2 * i + c] = mode == 0 ? v2 : (mode == 1 ? v1 : x - m->k * v1 - v2);
        }
        m->ic1[c] = ic1;
        m->ic2[c] = ic2;
    }
}

/* ====================================================================== */
/* delay -- stereo / ping-pong delay with damped feedback (EFFECT)        */
/* ====================================================================== */

enum { DP_TIME, DP_FEEDBACK, DP_TONE, DP_PINGPONG, DP_MIX, DP_SYNC, DP_COUNT };
static const pk_param_info delay_params[DP_COUNT] = {
    {"time", "TIME", "ms", 10.f, 1500.f, 420.f, PK_PARAM_LOG},
    {"feedback", "FEEDBACK", "", 0.f, 0.95f, 0.45f, 0},
    {"tone", "TONE", "Hz", 400.f, 16000.f, 5000.f, PK_PARAM_LOG},
    {"pingpong", "PINGPONG", "", 0.f, 1.f, 1.f, PK_PARAM_TOGGLE},
    {"mix", "MIX", "", 0.f, 1.f, 0.3f, 0},
    /* OFF uses TIME; a note value follows the tempo (up to 3 seconds) */
    {"sync", "SYNC", PK_DIVISIONS, 0.f, 12.f, 0.f, PK_PARAM_STEPPED},
};
#define DELAY_MAX_S 3.f
typedef struct {
    const pk_ctx *ctx; /* for the tempo */
    float sr, p[DP_COUNT];
    float *buf[2];
    int size, w;
    float d;     /* current delay in samples, slewed for click-free changes */
    float lp[2]; /* feedback damping state */
} delay_mod;

static void *delay_create(const pk_ctx *ctx) {
    delay_mod *m = (delay_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->ctx = ctx;
    m->sr = ctx->sample_rate;
    m->size = (int)(m->sr * DELAY_MAX_S) + 8;
    m->buf[0] = (float *)calloc((size_t)m->size, sizeof(float));
    m->buf[1] = (float *)calloc((size_t)m->size, sizeof(float));
    if (!m->buf[0] || !m->buf[1]) {
        free(m->buf[0]);
        free(m->buf[1]);
        free(m);
        return NULL;
    }
    m->d = 0.42f * m->sr;
    return m;
}
static void delay_destroy(void *self) {
    delay_mod *m = (delay_mod *)self;
    free(m->buf[0]);
    free(m->buf[1]);
    free(m);
}
static float delay_target(const delay_mod *m) { /* in samples */
    int sync = (int)(m->p[DP_SYNC] + 0.5f);
    float ms = sync > 0 && sync < PK_DIVISION_COUNT && m->ctx->bpm > 0.f
                   ? pk_division_beats[sync] * 60000.f / m->ctx->bpm
                   : m->p[DP_TIME];
    return clampf(ms * 0.001f * m->sr, 1.f, (float)m->size - 4.f);
}
static void delay_reset(void *self) {
    delay_mod *m = (delay_mod *)self;
    memset(m->buf[0], 0, sizeof(float) * (size_t)m->size);
    memset(m->buf[1], 0, sizeof(float) * (size_t)m->size);
    m->lp[0] = m->lp[1] = 0.f;
    m->w = 0;               /* the read position's rounding depends on it: same start, same echoes */
    m->d = delay_target(m); /* already at its time, not sliding there */
}
static void delay_set_param(void *self, int i, float v) {
    if (i >= 0 && i < DP_COUNT) ((delay_mod *)self)->p[i] = v;
}
static inline float delay_tap(const float *b, int size, int w, float d) {
    float rp = (float)w - d;
    if (rp < 0) rp += size;
    int i0 = (int)rp;
    float fr = rp - i0;
    int i1 = i0 + 1;
    if (i1 >= size) i1 = 0;
    return b[i0] + (b[i1] - b[i0]) * fr;
}
static void delay_process(void *self, float *io, int frames) {
    delay_mod *m = (delay_mod *)self;
    float target = delay_target(m);
    float fb = m->p[DP_FEEDBACK], mix = m->p[DP_MIX];
    float tc = 1.f - expf(-2.f * (float)M_PI * m->p[DP_TONE] / m->sr);
    int pp = m->p[DP_PINGPONG] > 0.5f;
    const float dry = pk_dry_gain(mix);
    for (int i = 0; i < frames; i++) {
        m->d += (target - m->d) * 0.0004f;
        float yl = delay_tap(m->buf[0], m->size, m->w, m->d);
        float yr = delay_tap(m->buf[1], m->size, m->w, m->d);
        m->lp[0] += (yl - m->lp[0]) * tc + TINY;
        m->lp[1] += (yr - m->lp[1]) * tc + TINY;
        float inl = io[2 * i], inr = io[2 * i + 1];
        if (pp) {
            m->buf[0][m->w] = (inl + inr) * 0.5f + fb * m->lp[1];
            m->buf[1][m->w] = fb * m->lp[0];
        } else {
            m->buf[0][m->w] = inl + fb * m->lp[0];
            m->buf[1][m->w] = inr + fb * m->lp[1];
        }
        if (++m->w >= m->size) m->w = 0;
        io[2 * i] = inl * dry + yl * mix;
        io[2 * i + 1] = inr * dry + yr * mix;
    }
}

/* ====================================================================== */
/* reverb -- comb/allpass room (EFFECT)                                   */
/* ====================================================================== */

#define RV_COMBS 6
#define RV_APS 2
enum { RP_SIZE, RP_DAMP, RP_MIX, RP_COUNT };
static const pk_param_info reverb_params[RP_COUNT] = {
    {"size", "SIZE", "", 0.f, 1.f, 0.75f, 0},
    {"damp", "DAMP", "", 0.f, 1.f, 0.4f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.35f, 0},
};
typedef struct {
    float *b;
    int n, i;
    float store;
} rv_line;
typedef struct {
    float sr, p[RP_COUNT];
    rv_line comb[2][RV_COMBS], ap[2][RV_APS];
} reverb_mod;

static const int rv_comb_len[RV_COMBS] = {1103, 1201, 1297, 1399, 1499, 1601};
static const int rv_ap_len[RV_APS] = {547, 439};

static void reverb_destroy(void *self) {
    reverb_mod *m = (reverb_mod *)self;
    for (int c = 0; c < 2; c++) {
        for (int k = 0; k < RV_COMBS; k++) free(m->comb[c][k].b);
        for (int k = 0; k < RV_APS; k++) free(m->ap[c][k].b);
    }
    free(m);
}
static void *reverb_create(const pk_ctx *ctx) {
    reverb_mod *m = (reverb_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    float scale = m->sr / 44100.f;
    for (int c = 0; c < 2; c++) {
        for (int k = 0; k < RV_COMBS + RV_APS; k++) {
            rv_line *l = k < RV_COMBS ? &m->comb[c][k] : &m->ap[c][k - RV_COMBS];
            int base = k < RV_COMBS ? rv_comb_len[k] : rv_ap_len[k - RV_COMBS];
            l->n = (int)((float)(base + c * 29) * scale);
            l->b = (float *)calloc((size_t)l->n, sizeof(float));
            if (!l->b) {
                reverb_destroy(m);
                return NULL;
            }
        }
    }
    return m;
}
static void reverb_reset(void *self) {
    reverb_mod *m = (reverb_mod *)self;
    for (int c = 0; c < 2; c++) {
        for (int k = 0; k < RV_COMBS; k++) {
            memset(m->comb[c][k].b, 0, sizeof(float) * (size_t)m->comb[c][k].n);
            m->comb[c][k].store = 0.f;
        }
        for (int k = 0; k < RV_APS; k++) memset(m->ap[c][k].b, 0, sizeof(float) * (size_t)m->ap[c][k].n);
    }
}
static void reverb_set_param(void *self, int i, float v) {
    if (i >= 0 && i < RP_COUNT) ((reverb_mod *)self)->p[i] = v;
}
static void reverb_process(void *self, float *io, int frames) {
    reverb_mod *m = (reverb_mod *)self;
    float fb = 0.70f + 0.28f * m->p[RP_SIZE];
    float damp = m->p[RP_DAMP] * 0.6f;
    float mix = m->p[RP_MIX];
    float dry = pk_dry_gain(mix);
    for (int i = 0; i < frames; i++) {
        float in = (io[2 * i] + io[2 * i + 1]) * 0.03f;
        for (int c = 0; c < 2; c++) {
            float acc = 0.f;
            for (int k = 0; k < RV_COMBS; k++) {
                rv_line *l = &m->comb[c][k];
                float y = l->b[l->i];
                l->store = y * (1.f - damp) + l->store * damp + TINY;
                l->b[l->i] = in + l->store * fb;
                if (++l->i >= l->n) l->i = 0;
                acc += y;
            }
            for (int k = 0; k < RV_APS; k++) {
                rv_line *l = &m->ap[c][k];
                float bo = l->b[l->i];
                l->b[l->i] = acc + bo * 0.5f;
                if (++l->i >= l->n) l->i = 0;
                acc = bo - acc;
            }
            io[2 * i + c] = io[2 * i + c] * dry + acc * mix;
        }
    }
}


/* ====================================================================== */
/* registry                                                               */
/* ====================================================================== */

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "filter", "Filter", PK_EFFECT, FP_COUNT, filter_params, filter_create, filter_destroy,
     filter_reset, filter_set_param, filter_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "delay", "Delay", PK_EFFECT, DP_COUNT, delay_params, delay_create, delay_destroy,
     delay_reset, delay_set_param, delay_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "reverb", "Reverb", PK_EFFECT, RP_COUNT, reverb_params, reverb_create, reverb_destroy,
     reverb_reset, reverb_set_param, reverb_process, NULL, NULL, NULL},
};

const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
