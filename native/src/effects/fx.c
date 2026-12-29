/* fx.c -- the bundled effects: filter, delay, reverb, comp, drive, chorus, limiter (library pk_fx)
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

enum { DP_TIME, DP_FEEDBACK, DP_TONE, DP_PINGPONG, DP_MIX, DP_SYNC, DP_SPEED, DP_COUNT };
static const pk_param_info delay_params[DP_COUNT] = {
    {"time", "TIME", "ms", 10.f, 1500.f, 420.f, PK_PARAM_LOG},
    {"feedback", "FEEDBACK", "", 0.f, 0.95f, 0.45f, 0},
    {"tone", "TONE", "Hz", 400.f, 16000.f, 5000.f, PK_PARAM_LOG},
    {"pingpong", "PINGPONG", "", 0.f, 1.f, 1.f, PK_PARAM_TOGGLE},
    {"mix", "MIX", "", 0.f, 1.f, 0.3f, 0},
    /* OFF uses TIME; a note value follows the tempo (up to 3 seconds) */
    {"sync", "SYNC", PK_DIVISIONS, 0.f, 12.f, 0.f, PK_PARAM_STEPPED},
    /* a slow wobble of the time, like a worn tape: 0 holds it steady */
    {"speed", "SPEED", "Hz", 0.f, 8.f, 0.f, 0},
};
#define DELAY_MAX_S 3.f
typedef struct {
    const pk_ctx *ctx; /* for the tempo */
    float sr, p[DP_COUNT];
    float *buf[2];
    int size, w;
    float d;     /* current delay in samples, slewed for click-free changes */
    float lp[2]; /* feedback damping state */
    float wob;   /* SPEED's phase, 0..1 */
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
    m->wob = 0.f;
    m->w = 0;               /* the read position's rounding depends on it: same start, same echoes */
    m->d = delay_target(m); /* already at its time, not sliding there */
}
static void delay_set_param(void *self, int i, float v) {
    if (i >= 0 && i < DP_COUNT) ((delay_mod *)self)->p[i] = v;
}
static inline float delay_tap(const float *b, int size, int w, float d) {
    float rp = (float)w - d;
    if (rp < 0) rp += size;
    if (rp >= size) rp = 0.f; /* a hair under 0 rounds up to the very end */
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
    const float speed = m->p[DP_SPEED] / m->sr;
    for (int i = 0; i < frames; i++) {
        m->d += (target - m->d) * 0.0004f;
        float d = m->d;
        if (speed > 0.f) { /* +-0.4% of the time, plus a quarter millisecond */
            d *= 1.f + 0.004f * sinf(2.f * (float)M_PI * m->wob);
            d += 0.00025f * m->sr * sinf(2.f * (float)M_PI * m->wob);
            d = clampf(d, 1.f, (float)m->size - 4.f);
            m->wob += speed;
            if (m->wob >= 1.f) m->wob -= 1.f;
        }
        float yl = delay_tap(m->buf[0], m->size, m->w, d);
        float yr = delay_tap(m->buf[1], m->size, m->w, d);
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
/* comp -- compressor (EFFECT)                                            */
/* Feed-forward, stereo-linked peak detector in dB with a 6 dB soft knee.  */
/* Readout 0: gain reduction now, in dB (0 or less).                      */
/* ====================================================================== */

enum { CP_THRESHOLD, CP_RATIO, CP_ATTACK, CP_RELEASE, CP_MAKEUP, CP_MIX, CP_COUNT };
static const pk_param_info comp_params[CP_COUNT] = {
    {"threshold", "THRESHOLD", "dB", -60.f, 0.f, -18.f, 0},
    {"ratio", "RATIO", ":1", 1.f, 20.f, 4.f, PK_PARAM_LOG},
    {"attack", "ATTACK", "ms", 0.1f, 100.f, 10.f, PK_PARAM_LOG},
    {"release", "RELEASE", "ms", 10.f, 1000.f, 120.f, PK_PARAM_LOG},
    {"makeup", "MAKEUP", "dB", 0.f, 24.f, 0.f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 1.f, 0},
};
typedef struct {
    float sr, p[CP_COUNT];
    float env; /* gain reduction being applied, dB, <= 0 */
} comp_mod;
static void *comp_create(const pk_ctx *ctx) {
    comp_mod *m = (comp_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < CP_COUNT; i++) m->p[i] = comp_params[i].def;
    return m;
}
static void comp_destroy(void *self) { free(self); }
static void comp_reset(void *self) { ((comp_mod *)self)->env = 0.f; }
static void comp_set_param(void *self, int i, float v) {
    if (i >= 0 && i < CP_COUNT) ((comp_mod *)self)->p[i] = v;
}
/* the static curve: how many dB to take off a level `x` dB */
static inline float comp_curve(float x, float t, float r) {
    const float knee = 6.f;
    float over = x - t;
    if (over <= -knee / 2) return 0.f;
    if (over >= knee / 2) return over * (1.f / r - 1.f);
    float k = over + knee / 2;
    return (1.f / r - 1.f) * k * k / (2.f * knee);
}
static void comp_process(void *self, float *io, int frames) {
    comp_mod *m = (comp_mod *)self;
    const float t = m->p[CP_THRESHOLD], r = m->p[CP_RATIO];
    const float att = expf(-1.f / (m->p[CP_ATTACK] * 0.001f * m->sr));
    const float rel = expf(-1.f / (m->p[CP_RELEASE] * 0.001f * m->sr));
    const float makeup = powf(10.f, m->p[CP_MAKEUP] / 20.f), mix = m->p[CP_MIX];
    for (int i = 0; i < frames; i++) {
        float l = io[2 * i], rr = io[2 * i + 1];
        float lvl = fmaxf(fabsf(l), fabsf(rr));
        float db = lvl > 1e-6f ? 20.f * log10f(lvl) : -120.f;
        float want = comp_curve(db, t, r);       /* <= 0 */
        float c = want < m->env ? att : rel;    /* more reduction: attack; less: release */
        m->env = want + (m->env - want) * c;
        float g = powf(10.f, m->env / 20.f) * makeup;
        io[2 * i] = l + (l * g - l) * mix;
        io[2 * i + 1] = rr + (rr * g - rr) * mix;
    }
}
static float comp_readout(void *self, int what) { return what == 0 ? ((comp_mod *)self)->env : 0.f; }

/* ====================================================================== */
/* drive -- saturation (EFFECT)                                           */
/* DRIVE pushes the signal into a curve (SOFT: tanh, HARD: clipped,       */
/* FOLD: folded back), TONE smooths what comes out, LEVEL sets it back.   */
/* ====================================================================== */

enum { DV_DRIVE, DV_SHAPE, DV_TONE, DV_LEVEL, DV_MIX, DV_COUNT };
static const pk_param_info drive_params[DV_COUNT] = {
    {"drive", "DRIVE", "dB", 0.f, 36.f, 12.f, 0},
    {"shape", "SHAPE", "SOFT|HARD|FOLD", 0.f, 2.f, 0.f, PK_PARAM_STEPPED},
    {"tone", "TONE", "Hz", 500.f, 16000.f, 8000.f, PK_PARAM_LOG},
    {"level", "LEVEL", "dB", -24.f, 6.f, -6.f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 1.f, 0},
};
typedef struct {
    float sr, p[DV_COUNT];
    float lp[2];
} drive_mod;
static void *drive_create(const pk_ctx *ctx) {
    drive_mod *m = (drive_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < DV_COUNT; i++) m->p[i] = drive_params[i].def;
    return m;
}
static void drive_destroy(void *self) { free(self); }
static void drive_reset(void *self) {
    drive_mod *m = (drive_mod *)self;
    m->lp[0] = m->lp[1] = 0.f;
}
static void drive_set_param(void *self, int i, float v) {
    if (i >= 0 && i < DV_COUNT) ((drive_mod *)self)->p[i] = v;
}
static inline float drive_shape(float x, int shape) {
    switch (shape) {
    case 1: return clampf(x, -1.f, 1.f);
    case 2: { /* fold back from +-1, as often as it takes */
        float y = fmodf(x + 1.f, 4.f);
        if (y < 0.f) y += 4.f;
        return y < 2.f ? y - 1.f : 3.f - y;
    }
    default: return tanhf(x);
    }
}
static void drive_process(void *self, float *io, int frames) {
    drive_mod *m = (drive_mod *)self;
    const float in = powf(10.f, m->p[DV_DRIVE] / 20.f), out = powf(10.f, m->p[DV_LEVEL] / 20.f);
    const int shape = (int)(m->p[DV_SHAPE] + 0.5f);
    const float tc = 1.f - expf(-2.f * (float)M_PI * m->p[DV_TONE] / m->sr), mix = m->p[DV_MIX];
    for (int i = 0; i < frames; i++)
        for (int c = 0; c < 2; c++) {
            float x = io[2 * i + c];
            float y = drive_shape(x * in, shape);
            m->lp[c] += (y - m->lp[c]) * tc + TINY;
            io[2 * i + c] = x + (m->lp[c] * out - x) * mix;
        }
}

/* ====================================================================== */
/* limiter -- lookahead peak limiter (EFFECT), for the master chain        */
/* Delays the sound by LOOKAHEAD so the gain is already down when a peak  */
/* arrives: nothing passes CEILING. Readout 0: gain reduction, dB.        */
/* Its delay applies to what it processes only (on the master chain, the  */
/* main mix: separate outputs and stems are not delayed with it).         */
/* ====================================================================== */

#define LIM_MAX 512 /* frames of lookahead at most */
enum { LM_CEILING, LM_RELEASE, LM_LOOKAHEAD, LM_COUNT };
static const pk_param_info limiter_params[LM_COUNT] = {
    {"ceiling", "CEILING", "dB", -12.f, 0.f, -0.3f, 0},
    {"release", "RELEASE", "ms", 10.f, 1000.f, 100.f, PK_PARAM_LOG},
    {"lookahead", "LOOKAHEAD", "ms", 0.5f, 5.f, 1.5f, 0},
};
typedef struct {
    float sr, p[LM_COUNT];
    float buf[LIM_MAX][2];
    float need[LIM_MAX]; /* the gain each frame in the window needs */
    float sm[LIM_MAX];   /* the held gain, for the average */
    int w;
    float g;   /* gain now, <= 1 */
    float red; /* for the readout, dB */
} limiter_mod;
static void *limiter_create(const pk_ctx *ctx) {
    limiter_mod *m = (limiter_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < LM_COUNT; i++) m->p[i] = limiter_params[i].def;
    for (int i = 0; i < LIM_MAX; i++) m->need[i] = m->sm[i] = 1.f;
    m->g = 1.f;
    return m;
}
static void limiter_destroy(void *self) { free(self); }
static void limiter_reset(void *self) {
    limiter_mod *m = (limiter_mod *)self;
    memset(m->buf, 0, sizeof(m->buf));
    for (int i = 0; i < LIM_MAX; i++) m->need[i] = m->sm[i] = 1.f;
    m->w = 0;
    m->g = 1.f;
    m->red = 0.f;
}
static void limiter_set_param(void *self, int i, float v) {
    if (i >= 0 && i < LM_COUNT) ((limiter_mod *)self)->p[i] = v;
}
static void limiter_process(void *self, float *io, int frames) {
    limiter_mod *m = (limiter_mod *)self;
    const float ceil = powf(10.f, m->p[LM_CEILING] / 20.f);
    int la = (int)(m->p[LM_LOOKAHEAD] * 0.001f * m->sr);
    if (la < 1) la = 1;
    if (la > LIM_MAX) la = LIM_MAX;
    const float rel = expf(-1.f / (m->p[LM_RELEASE] * 0.001f * m->sr));
    /* the window's lowest need, and its average, kept as it moves on and not looked for afresh each frame: `line`
     * holds the frames that could still be the lowest, each needing more than the one before it. The average
     * is added up again at each start, so rounding never builds up in it. */
    int line[LIM_MAX], first = 0, count = 0;
    float sum = 0.f, g = 1.f;
    for (int k = la - 1; k > 0; k--) { /* the window as it stands, oldest first */
        const int at = (m->w - k + LIM_MAX) % LIM_MAX;
        while (count && m->need[line[(first + count - 1) % LIM_MAX]] >= m->need[at]) count--;
        line[(first + count++) % LIM_MAX] = at;
        sum += m->sm[at];
    }
    for (int i = 0; i < frames; i++) {
        const float l = io[2 * i], r = io[2 * i + 1], lvl = fmaxf(fabsf(l), fabsf(r));
        const int w = m->w;
        m->buf[w][0] = l, m->buf[w][1] = r;
        m->need[w] = lvl > ceil ? ceil / lvl : 1.f;
        while (count && m->need[line[(first + count - 1) % LIM_MAX]] >= m->need[w]) count--;
        line[(first + count++) % LIM_MAX] = w;
        /* the lowest gain the window needs, held, and let back up slowly */
        const float hold = m->need[line[first]];
        m->g = hold < m->g ? hold : hold + (m->g - hold) * rel;
        /* averaged over the window: a ramp that is all the way down when
         * the peak that asked for it comes out */
        m->sm[w] = m->g;
        sum += m->g;
        g = sum / (float)la;
        const int rd = (w - la + 1 + LIM_MAX) % LIM_MAX; /* the oldest: heard now, and gone from the window after */
        io[2 * i] = m->buf[rd][0] * g;
        io[2 * i + 1] = m->buf[rd][1] * g;
        sum -= m->sm[rd];
        if (line[first] == rd) first = (first + 1) % LIM_MAX, count--;
        m->w = (w + 1) % LIM_MAX;
    }
    if (frames > 0) m->red = 20.f * log10f(fmaxf(g, 1e-6f));
}
static float limiter_readout(void *self, int what) { return what == 0 ? ((limiter_mod *)self)->red : 0.f; }

/* ====================================================================== */
/* transient -- the drum envelope: a transient shaper (EFFECT)            */
/* Two followers, a fast and a slow one: where the fast is above the slow  */
/* a hit is starting, where it is below a sound is ringing out. ATTACK     */
/* (-1..1) softens or sharpens the hits, RELEASE (-1..1) shortens or        */
/* lengthens the tails, GAIN sets the level after, TIMING (0..1) makes     */
/* both followers slower, for longer hits.                                */
/* ====================================================================== */

enum { TR_ATTACK, TR_GAIN, TR_RELEASE, TR_TIMING, TR_COUNT };
static const pk_param_info transient_params[TR_COUNT] = {
    {"attack", "ATTACK", "", -1.f, 1.f, 0.f, 0},
    {"gain", "GAIN", "dB", -24.f, 12.f, 0.f, 0},
    {"release", "RELEASE", "", -1.f, 1.f, 0.f, 0},
    {"timing", "TIMING", "", 0.f, 1.f, 0.3f, 0},
};
typedef struct {
    float sr, p[TR_COUNT];
    float fast, slow;
} transient_mod;
static void *transient_create(const pk_ctx *ctx) {
    transient_mod *m = (transient_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < TR_COUNT; i++) m->p[i] = transient_params[i].def;
    return m;
}
static void transient_destroy(void *self) { free(self); }
static void transient_reset(void *self) {
    transient_mod *m = (transient_mod *)self;
    m->fast = m->slow = 0.f;
}
static void transient_set_param(void *self, int i, float v) {
    if (i >= 0 && i < TR_COUNT) ((transient_mod *)self)->p[i] = v;
}
static void transient_process(void *self, float *io, int frames) {
    transient_mod *m = (transient_mod *)self;
    const float a = m->p[TR_ATTACK], r = m->p[TR_RELEASE], out = powf(10.f, m->p[TR_GAIN] / 20.f);
    const float scale = powf(4.f, m->p[TR_TIMING] * 2.f - 1.f); /* x0.25 .. x4 */
    const float fa = expf(-1.f / (0.0005f * scale * m->sr)), fr = expf(-1.f / (0.02f * scale * m->sr));
    const float sa = expf(-1.f / (0.02f * scale * m->sr)), sr = expf(-1.f / (0.2f * scale * m->sr));
    for (int i = 0; i < frames; i++) {
        float lvl = fmaxf(fabsf(io[2 * i]), fabsf(io[2 * i + 1]));
        m->fast = lvl + (m->fast - lvl) * (lvl > m->fast ? fa : fr);
        m->slow = lvl + (m->slow - lvl) * (lvl > m->slow ? sa : sr);
        float g = 1.f;
        if (m->fast > 1e-6f && m->slow > 1e-6f) {
            float ratio = m->fast / m->slow;
            g = ratio > 1.f ? powf(ratio, a) : powf(1.f / ratio, r);
            g = clampf(g, 0.06f, 8.f);
        }
        io[2 * i] *= g * out;
        io[2 * i + 1] *= g * out;
    }
}

/* ====================================================================== */
/* amp -- the input's channel strip: VOLUME, COMPRESSOR, TONE, OVERDRIVE  */
/* (EFFECT). Put it straight after an input. One knob each: COMPRESSOR    */
/* lowers the threshold and raises the ratio together, with makeup;       */
/* TONE tilts around 800 Hz (+-6 dB at the ends); OVERDRIVE drives a      */
/* lopsided curve, as a small valve amp does. At their defaults nothing   */
/* but VOLUME acts, and at 0 dB the sound passes untouched.               */
/* ====================================================================== */

enum { AM_VOLUME, AM_COMP, AM_TONE, AM_DRIVE, AM_COUNT };
static const pk_param_info amp_params[AM_COUNT] = {
    {"volume", "VOLUME", "dB", -24.f, 24.f, 0.f, 0},
    {"compressor", "COMPRESSOR", "", 0.f, 1.f, 0.f, 0},
    {"tone", "TONE", "", -1.f, 1.f, 0.f, 0},
    {"overdrive", "OVERDRIVE", "", 0.f, 1.f, 0.f, 0},
};
typedef struct {
    float sr, p[AM_COUNT];
    float env, lp[2];
} amp_mod;
static void *amp_create(const pk_ctx *ctx) {
    amp_mod *m = (amp_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < AM_COUNT; i++) m->p[i] = amp_params[i].def;
    return m;
}
static void amp_destroy(void *self) { free(self); }
static void amp_reset(void *self) {
    amp_mod *m = (amp_mod *)self;
    m->env = m->lp[0] = m->lp[1] = 0.f;
}
static void amp_set_param(void *self, int i, float v) {
    if (i >= 0 && i < AM_COUNT) ((amp_mod *)self)->p[i] = v;
}
static inline float amp_curve(float x) { /* softer on the way down than up: even harmonics */
    return x >= 0.f ? x / (1.f + x) : x / (1.f - 0.7f * x);
}
static void amp_process(void *self, float *io, int frames) {
    amp_mod *m = (amp_mod *)self;
    const float vol = powf(10.f, m->p[AM_VOLUME] / 20.f), c = m->p[AM_COMP], t = m->p[AM_TONE];
    const float od = m->p[AM_DRIVE];
    const float thr = powf(10.f, (-6.f - 30.f * c) / 20.f), ratio = 1.f + 7.f * c;
    const float makeup = powf(10.f, (6.f + 30.f * c) * (1.f - 1.f / ratio) * 0.5f / 20.f);
    const float att = expf(-1.f / (0.005f * m->sr)), rel = expf(-1.f / (0.12f * m->sr));
    const float tc = 1.f - expf(-2.f * (float)M_PI * 800.f / m->sr);
    const float lo = powf(10.f, -t * 6.f / 20.f), hi = powf(10.f, t * 6.f / 20.f);
    const float pre = 1.f + 30.f * od * od, post = 1.f / sqrtf(pre);
    for (int i = 0; i < frames; i++) {
        float l = io[2 * i] * vol, r = io[2 * i + 1] * vol;
        if (c > 0.f) {
            float lvl = fmaxf(fabsf(l), fabsf(r));
            m->env = lvl + (m->env - lvl) * (lvl > m->env ? att : rel);
            float g = m->env > thr ? powf(m->env / thr, 1.f / ratio - 1.f) : 1.f;
            l *= g * makeup;
            r *= g * makeup;
        }
        if (od > 0.f) {
            l = amp_curve(l * pre) * post;
            r = amp_curve(r * pre) * post;
        }
        if (t != 0.f) {
            m->lp[0] += (l - m->lp[0]) * tc + TINY;
            m->lp[1] += (r - m->lp[1]) * tc + TINY;
            l = m->lp[0] * lo + (l - m->lp[0]) * hi;
            r = m->lp[1] * lo + (r - m->lp[1]) * hi;
        }
        io[2 * i] = l;
        io[2 * i + 1] = r;
    }
}
static float amp_readout(void *self, int what) { return what == 0 ? ((amp_mod *)self)->env : 0.f; }

/* ====================================================================== */
/* master_out -- the last stage (EFFECT, for the master chain): LEFT and  */
/* RIGHT levels (LINK: RIGHT follows LEFT), and DRIVE, which pushes the   */
/* mix up to 18 dB into a compressor whose ratio rises with it and whose  */
/* RELEASE sets how it lets go: long releases pump. Overs are rounded off */
/* by a soft clip, so high DRIVE distorts. At DRIVE 0 only the levels act.*/
/* ====================================================================== */

enum { MO_LEFT, MO_RIGHT, MO_LINK, MO_DRIVE, MO_RELEASE, MO_COUNT };
static const pk_param_info master_out_params[MO_COUNT] = {
    {"left", "LEFT", "dB", -60.f, 6.f, 0.f, 0},
    {"right", "RIGHT", "dB", -60.f, 6.f, 0.f, 0},
    {"link", "STEREO LINK", "", 0.f, 1.f, 1.f, PK_PARAM_TOGGLE},
    {"drive", "DRIVE", "", 0.f, 1.f, 0.f, 0},
    {"release", "RELEASE", "ms", 10.f, 2000.f, 200.f, PK_PARAM_LOG},
};
typedef struct {
    float sr, p[MO_COUNT];
    float env;
} master_out_mod;
static void *master_out_create(const pk_ctx *ctx) {
    master_out_mod *m = (master_out_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < MO_COUNT; i++) m->p[i] = master_out_params[i].def;
    return m;
}
static void master_out_destroy(void *self) { free(self); }
static void master_out_reset(void *self) { ((master_out_mod *)self)->env = 0.f; }
static void master_out_set_param(void *self, int i, float v) {
    if (i >= 0 && i < MO_COUNT) ((master_out_mod *)self)->p[i] = v;
}
static void master_out_process(void *self, float *io, int frames) {
    master_out_mod *m = (master_out_mod *)self;
    const float gl = powf(10.f, m->p[MO_LEFT] / 20.f);
    const float gr = m->p[MO_LINK] > 0.5f ? gl : powf(10.f, m->p[MO_RIGHT] / 20.f);
    const float dr = m->p[MO_DRIVE];
    const float pre = powf(10.f, dr * 18.f / 20.f), ratio = 1.f + 19.f * dr, thr = 0.5f;
    const float makeup = 1.f + 0.8f * dr; /* up toward full scale: louder as well as flatter */
    const float att = expf(-1.f / (0.001f * m->sr)), rel = expf(-1.f / (m->p[MO_RELEASE] * 0.001f * m->sr));
    for (int i = 0; i < frames; i++) {
        float l = io[2 * i], r = io[2 * i + 1];
        if (dr > 0.f) {
            l *= pre;
            r *= pre;
            float lvl = fmaxf(fabsf(l), fabsf(r));
            m->env = lvl + (m->env - lvl) * (lvl > m->env ? att : rel);
            float g = m->env > thr ? powf(m->env / thr, 1.f / ratio - 1.f) : 1.f;
            l = pk_soft(l * g * makeup);
            r = pk_soft(r * g * makeup);
        }
        io[2 * i] = l * gl;
        io[2 * i + 1] = r * gr;
    }
}
static float master_out_readout(void *self, int what) {
    master_out_mod *m = (master_out_mod *)self;
    if (what != 0 || m->env <= 0.5f || m->p[MO_DRIVE] <= 0.f) return 1.f;
    return powf(m->env / 0.5f, 1.f / (1.f + 19.f * m->p[MO_DRIVE]) - 1.f); /* the gain it is applying */
}

/* ====================================================================== */
/* click -- the metronome's sound (SOURCE). A note at or above 72 is the  */
/* accent (the bar), higher and brighter; velocity sets how loud. Only    */
/* notes on channel 15 count, so keys played to every module pass it by.  */
/* SOUND:                                                                 */
/* BEEP (a short sine) or TICK (a filtered noise tick).                   */
/* ====================================================================== */

enum { CK_LEVEL, CK_SOUND, CK_COUNT };
static const pk_param_info click_params[CK_COUNT] = {
    {"level", "LEVEL", "", 0.f, 1.f, 0.5f, 0},
    {"sound", "SOUND", "BEEP|TICK", 0.f, 1.f, 0.f, PK_PARAM_STEPPED},
};
typedef struct {
    float sr, p[CK_COUNT];
    float env, ph, hz, vel, bp, lp;
    uint32_t rng;
} click_mod;
static void *click_create(const pk_ctx *ctx) {
    click_mod *m = (click_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < CK_COUNT; i++) m->p[i] = click_params[i].def;
    m->rng = 0xC11Cu;
    return m;
}
static void click_destroy(void *self) { free(self); }
static void click_reset(void *self) {
    click_mod *m = (click_mod *)self;
    m->env = m->ph = m->bp = m->lp = 0.f;
    m->rng = 0xC11Cu;
}
static void click_set_param(void *self, int i, float v) {
    if (i >= 0 && i < CK_COUNT) ((click_mod *)self)->p[i] = v;
}
static void click_event(void *self, const pk_event *ev) {
    click_mod *m = (click_mod *)self;
    if (ev->type != PK_EV_NOTE_ON || ev->channel != 15) return;
    m->env = 1.f;
    m->ph = 0.f;
    m->hz = ev->note >= 72 ? 1600.f : 1000.f;
    m->vel = ev->value;
}
static void click_process(void *self, float *io, int frames) {
    click_mod *m = (click_mod *)self;
    if (m->env < 1e-4f) return;
    const float fall = expf(-1.f / (0.012f * m->sr)), g = m->p[CK_LEVEL] * m->vel;
    const int tick = m->p[CK_SOUND] > 0.5f;
    for (int i = 0; i < frames; i++) {
        float x;
        if (tick) {
            float n = pk_noise(&m->rng);
            m->lp += (n - m->lp) * 0.35f;
            x = (n - m->lp) * 0.8f;
        } else {
            x = sinf(2.f * (float)M_PI * m->ph);
            m->ph += m->hz / m->sr;
            if (m->ph >= 1.f) m->ph -= 1.f;
        }
        x *= m->env * g;
        m->env = pk_fade(m->env, fall);
        io[2 * i] += x;
        io[2 * i + 1] += x;
    }
}

/* ====================================================================== */
/* registry                                                               */
/* ====================================================================== */


/* ====================================================================== */
/* chorus -- copies of the sound on slowly moving short delays (EFFECT)    */
/* ====================================================================== */
/* RATE of the sweep, DEPTH (how far the delays move, up to 7 ms around
 * 15 ms), VOICES (1-3 copies a side, their sweeps spread apart, left and
 * right opposite), MIX. */
#define CH_LEN 4096
enum { CH_RATE, CH_DEPTH, CH_VOICES, CH_MIX, CH_COUNT };
static const pk_param_info chorus_params[CH_COUNT] = {
    {"rate", "RATE", "Hz", 0.05f, 5.f, 0.6f, PK_PARAM_LOG},
    {"depth", "DEPTH", "", 0.f, 1.f, 0.5f, 0},
    {"voices", "VOICES", "", 1.f, 3.f, 2.f, PK_PARAM_STEPPED},
    {"mix", "MIX", "", 0.f, 1.f, 0.5f, 0},
};
typedef struct {
    float sr, p[CH_COUNT];
    float buf[2][CH_LEN];
    int w;
    double ph;
} chorus_mod;
static void *chorus_create(const pk_ctx *ctx) {
    chorus_mod *m = (chorus_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < CH_COUNT; i++) m->p[i] = chorus_params[i].def;
    return m;
}
static void chorus_destroy(void *self) { free(self); }
static void chorus_reset(void *self) {
    chorus_mod *m = (chorus_mod *)self;
    memset(m->buf, 0, sizeof(m->buf));
    m->w = 0;
    m->ph = 0.0;
}
static void chorus_set_param(void *self, int i, float v) {
    if (i >= 0 && i < CH_COUNT) ((chorus_mod *)self)->p[i] = v;
}
static inline float ch_tap(const float *b, int w, float d) {
    float rp = (float)w - d;
    while (rp < 0.f) rp += CH_LEN;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return b[i0 & (CH_LEN - 1)] * (1.f - fr) + b[(i0 + 1) & (CH_LEN - 1)] * fr;
}
static void chorus_process(void *self, float *io, int frames) {
    chorus_mod *m = (chorus_mod *)self;
    const int voices = (int)(m->p[CH_VOICES] + 0.5f);
    const float base = 0.015f * m->sr, swing = 0.007f * m->sr * m->p[CH_DEPTH];
    const float mix = m->p[CH_MIX], dry = pk_dry_gain(mix), wet = mix / sqrtf((float)voices);
    const double inc = m->p[CH_RATE] / m->sr;
    for (int i = 0; i < frames; i++) {
        m->buf[0][m->w] = io[2 * i];
        m->buf[1][m->w] = io[2 * i + 1];
        float out[2] = {0.f, 0.f};
        for (int c = 0; c < 2; c++)
            for (int v = 0; v < voices; v++) {
                double ph = m->ph + ((double)v + (c ? 0.5 : 0.0)) / voices; /* the sides between each other */
                float d = base + swing * (0.5f + 0.5f * sinf((float)(2.0 * M_PI * ph)));
                out[c] += ch_tap(m->buf[c], m->w, d);
            }
        io[2 * i] = io[2 * i] * dry + out[0] * wet;
        io[2 * i + 1] = io[2 * i + 1] * dry + out[1] * wet;
        m->w = (m->w + 1) & (CH_LEN - 1);
        m->ph += inc;
        if (m->ph >= 1.0) m->ph -= 1.0;
    }
}

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "filter", "Filter", PK_EFFECT, FP_COUNT, filter_params, filter_create, filter_destroy,
     filter_reset, filter_set_param, filter_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "delay", "Delay", PK_EFFECT, DP_COUNT, delay_params, delay_create, delay_destroy,
     delay_reset, delay_set_param, delay_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "reverb", "Reverb", PK_EFFECT, RP_COUNT, reverb_params, reverb_create, reverb_destroy,
     reverb_reset, reverb_set_param, reverb_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "comp", "Compressor", PK_EFFECT, CP_COUNT, comp_params, comp_create, comp_destroy, comp_reset,
     comp_set_param, comp_process, NULL, comp_readout, NULL},
    {PK_ABI_VERSION, "drive", "Drive", PK_EFFECT, DV_COUNT, drive_params, drive_create, drive_destroy, drive_reset,
     drive_set_param, drive_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "transient", "Drum envelope", PK_EFFECT, TR_COUNT, transient_params, transient_create,
     transient_destroy, transient_reset, transient_set_param, transient_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "amp", "Amp", PK_EFFECT, AM_COUNT, amp_params, amp_create, amp_destroy, amp_reset,
     amp_set_param, amp_process, NULL, amp_readout, NULL},
    {PK_ABI_VERSION, "master_out", "Master out", PK_EFFECT, MO_COUNT, master_out_params, master_out_create,
     master_out_destroy, master_out_reset, master_out_set_param, master_out_process, NULL, master_out_readout, NULL},
    {PK_ABI_VERSION, "click", "Metronome", PK_SOURCE, CK_COUNT, click_params, click_create, click_destroy,
     click_reset, click_set_param, click_process, NULL, NULL, click_event},
    {PK_ABI_VERSION, "chorus", "Chorus", PK_EFFECT, CH_COUNT, chorus_params, chorus_create, chorus_destroy,
     chorus_reset, chorus_set_param, chorus_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "limiter", "Limiter", PK_EFFECT, LM_COUNT, limiter_params, limiter_create, limiter_destroy,
     limiter_reset, limiter_set_param, limiter_process, NULL, limiter_readout, NULL},
};

const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
