/* pk_std.c -- standard module pack: grain, osc, filter, delay, reverb.
 * grain and osc play notes; the rest are effects.
 * Each module is self-contained; copy one as a starting point for your own.
 */
#include "pocketry.h"
#include "pk_voice.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#define TINY 1e-18f /* keeps feedback paths out of slow denormal territory */

static inline float clampf(float v, float lo, float hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

/* ====================================================================== */
/* grain -- granular sample player (SOURCE)                               */
/* Held notes transpose the grains (middle C = original pitch), shared     */
/* out between the notes in turn. With GATE on, the envelope opens with    */
/* the first held note and closes after the last; with GATE off it plays   */
/* on its own at PITCH and the envelope is not used.                       */
/* ====================================================================== */

#define GR_MAX 48
#define GR_WIN 1024

enum { GP_POSITION, GP_SCAN, GP_SIZE, GP_DENSITY, GP_PITCH, GP_SPRAY, GP_SPREAD, GP_REVERSE, GP_LEVEL, GP_GATE, GP_ATTACK, GP_DECAY, GP_SUSTAIN, GP_RELEASE, GP_COUNT };

static const pk_param_info grain_params[GP_COUNT] = {
    {"position", "POSITION", "", 0.f, 1.f, 0.25f, 0},
    {"scan", "SCAN", "x", -2.f, 2.f, 0.05f, 0},
    {"size", "SIZE", "ms", 10.f, 1000.f, 180.f, PK_PARAM_LOG},
    {"density", "DENSITY", "/s", 1.f, 100.f, 24.f, PK_PARAM_LOG},
    {"pitch", "PITCH", "st", -24.f, 24.f, 0.f, 0},
    {"spray", "SPRAY", "", 0.f, 1.f, 0.15f, 0},
    {"spread", "SPREAD", "", 0.f, 1.f, 0.7f, 0},
    {"reverse", "REVERSE", "", 0.f, 1.f, 0.f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.8f, 0},
    {"gate", "GATE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    PK_ENV_PARAMS(20.f, 500.f, 1.f, 600.f),
};

#define GR_NOTES 8

typedef struct {
    int active, delay, age, len;
    double pos, inc;
    float winc, gl, gr;
} grain_t;

typedef struct {
    float sr;
    float *buf;
    int len;
    float buf_sr;
    grain_t g[GR_MAX];
    double until_next;
    double scan_pos; /* 0..1 */
    uint32_t rng;
    float p[GP_COUNT];
    float win[GR_WIN + 1];
    struct {
        int note;
        float vel;
    } held[GR_NOTES]; /* in the order they were pressed */
    int num_held, turn;
    float bend;
    pk_voice env; /* one envelope for the whole cloud, used in GATE mode */
} grain_mod;

static inline float gr_rand(grain_mod *m) { /* 0..1 */
    uint32_t x = m->rng;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    m->rng = x;
    return (float)(x >> 8) * (1.f / 16777216.f);
}
static inline float gr_rand2(grain_mod *m) { return gr_rand(m) * 2.f - 1.f; }

static void *grain_create(const pk_ctx *ctx) {
    grain_mod *m = (grain_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    m->rng = 0x9E3779B9u;
    for (int i = 0; i <= GR_WIN; i++) m->win[i] = 0.5f - 0.5f * cosf(2.f * (float)M_PI * (float)i / GR_WIN);
    return m;
}
static void grain_destroy(void *self) {
    grain_mod *m = (grain_mod *)self;
    free(m->buf);
    free(m);
}
static void grain_reset(void *self) {
    grain_mod *m = (grain_mod *)self;
    m->rng = 0x9E3779B9u; /* the same grains every time from a reset: bounces line up */
    memset(m->g, 0, sizeof(m->g));
    m->until_next = 0;
    m->num_held = 0;
    m->bend = 0.f;
    memset(&m->env, 0, sizeof(m->env));
}
static void grain_release(grain_mod *m, int note) {
    int k = 0;
    for (int i = 0; i < m->num_held; i++)
        if (m->held[i].note != note) m->held[k++] = m->held[i];
    m->num_held = k;
}
static void grain_event(void *self, const pk_event *ev) {
    grain_mod *m = (grain_mod *)self;
    switch (ev->type) {
    case PK_EV_NOTE_ON:
        grain_release(m, ev->note);
        if (m->num_held == GR_NOTES) grain_release(m, m->held[0].note); /* the oldest gives way */
        if (m->num_held == 0) {
            m->until_next = 0; /* first note: start a grain right away */
            m->env.gate = 1;
            m->env.stage = PK_ENV_ATTACK;
        }
        m->held[m->num_held].note = ev->note;
        m->held[m->num_held].vel = ev->value;
        m->num_held++;
        break;
    case PK_EV_NOTE_OFF:
        grain_release(m, ev->note);
        if (m->num_held == 0) pk_voice_release(&m->env);
        break;
    case PK_EV_ALL_OFF:
        m->num_held = 0;
        pk_voice_release(&m->env);
        break;
    case PK_EV_BEND: m->bend = ev->value; break;
    default: break;
    }
}
static void grain_set_param(void *self, int i, float v) {
    grain_mod *m = (grain_mod *)self;
    if (i < 0 || i >= GP_COUNT) return;
    m->p[i] = v;
    if (i == GP_POSITION) m->scan_pos = v; /* moving POSITION re-seats the playhead */
}
static int grain_load_sample(void *self, const float *mono, int frames, float sr) {
    grain_mod *m = (grain_mod *)self;
    float *nb = (float *)malloc(sizeof(float) * (size_t)frames);
    if (!nb) return -1;
    memcpy(nb, mono, sizeof(float) * (size_t)frames);
    free(m->buf);
    m->buf = nb;
    m->len = frames;
    m->buf_sr = sr;
    memset(m->g, 0, sizeof(m->g));
    return 0;
}
static float grain_readout(void *self, int what) {
    grain_mod *m = (grain_mod *)self;
    if (what == 0) return (float)m->scan_pos;
    if (what == 1) {
        int n = 0;
        for (int i = 0; i < GR_MAX; i++) n += m->g[i].active;
        return (float)n;
    }
    return 0.f;
}
static void grain_spawn(grain_mod *m, int delay) {
    grain_t *g = NULL;
    for (int i = 0; i < GR_MAX; i++)
        if (!m->g[i].active) {
            g = &m->g[i];
            break;
        }
    if (!g) return;
    float size_s = m->p[GP_SIZE] * 0.001f;
    int len = (int)(size_s * m->sr);
    if (len < 16) len = 16;
    float semis = m->p[GP_PITCH] + m->bend, vel = 1.f;
    if (m->num_held) {
        int k = m->turn++ % m->num_held;
        semis += (float)(m->held[k].note - 60);
        vel = m->held[k].vel;
    }
    double inc = pow(2.0, semis / 12.0) * m->buf_sr / m->sr;
    if (gr_rand(m) < m->p[GP_REVERSE]) inc = -inc;
    double pos = m->scan_pos * m->len + gr_rand2(m) * m->p[GP_SPRAY] * 0.25 * m->len;
    pos = fmod(pos, (double)m->len);
    if (pos < 0) pos += m->len;
    float pan = 0.5f + 0.5f * gr_rand2(m) * m->p[GP_SPREAD];
    float overlap = m->p[GP_DENSITY] * size_s;
    float norm = vel / sqrtf(overlap < 1.f ? 1.f : overlap);
    g->active = 1;
    g->delay = delay;
    g->age = 0;
    g->len = len;
    g->pos = pos;
    g->inc = inc;
    g->winc = (float)GR_WIN / (float)len;
    g->gl = cosf(pan * (float)M_PI * 0.5f) * norm;
    g->gr = sinf(pan * (float)M_PI * 0.5f) * norm;
}
static void grain_process(void *self, float *io, int frames) {
    grain_mod *m = (grain_mod *)self;
    if (!m->buf || m->len < 16) return;
    if (frames > 64) { /* the envelope works in pieces of up to 64 frames */
        for (int off = 0; off < frames; off += 64)
            grain_process(self, io + 2 * off, frames - off < 64 ? frames - off : 64);
        return;
    }
    const int gated = m->p[GP_GATE] >= 0.5f;
    float env[64];
    if (gated) {
        pk_adsr a;
        pk_adsr_set(&a, m->p[GP_ATTACK], m->p[GP_DECAY], m->p[GP_SUSTAIN], m->p[GP_RELEASE], m->sr);
        for (int i = 0; i < frames; i++) env[i] = pk_voice_adsr(&m->env, &a);
    } else {
        for (int i = 0; i < frames; i++) env[i] = 1.f;
    }
    /* schedule the grains that start inside this block */
    double interval = m->sr / (double)clampf(m->p[GP_DENSITY], 0.1f, 1000.f);
    if (!gated || m->num_held || m->env.stage != PK_ENV_IDLE) { /* keep spawning through the release */
        double t = m->until_next;
        while (t < frames) {
            grain_spawn(m, (int)t);
            t += interval * (0.5 + gr_rand(m)); /* jitter avoids a pitched buzz */
        }
        m->until_next = t - frames;
    } /* else: nothing new; grains already sounding fade out by themselves */
    /* advance the playhead */
    m->scan_pos += (double)m->p[GP_SCAN] * (m->buf_sr / m->sr) * frames / m->len;
    m->scan_pos -= floor(m->scan_pos);

    const float level = m->p[GP_LEVEL];
    const float *buf = m->buf;
    const int blen = m->len;
    for (int gi = 0; gi < GR_MAX; gi++) {
        grain_t *g = &m->g[gi];
        if (!g->active) continue;
        int i = g->delay;
        g->delay = 0;
        double pos = g->pos;
        int age = g->age;
        const float gl = g->gl * level, gr = g->gr * level;
        for (; i < frames && age < g->len; i++, age++) {
            int i0 = (int)pos;
            float fr = (float)(pos - i0);
            int i1 = i0 + 1;
            if (i1 >= blen) i1 = 0;
            float s = (buf[i0] + (buf[i1] - buf[i0]) * fr) * m->win[(int)(age * g->winc)] * env[i];
            io[2 * i] += s * gl;
            io[2 * i + 1] += s * gr;
            pos += g->inc;
            if (pos >= blen) pos -= blen;
            else if (pos < 0) pos += blen;
        }
        g->pos = pos;
        g->age = age;
        if (age >= g->len) g->active = 0;
    }
}

/* ====================================================================== */
/* osc -- polyphonic synth: two detuned oscillators per voice (SOURCE)    */
/* Plays notes; with DRONE on it also holds one voice at FREQ.            */
/* ====================================================================== */

#define OSC_VOICES 8
#define OSC_DRONE OSC_VOICES /* one extra voice, never given to a note */

enum { OP_FREQ, OP_DETUNE, OP_SHAPE, OP_LEVEL, OP_ATTACK, OP_DECAY, OP_SUSTAIN, OP_RELEASE, OP_DRONE, OP_COUNT };
static const pk_param_info osc_params[OP_COUNT] = {
    {"freq", "FREQ", "Hz", 20.f, 2000.f, 110.f, PK_PARAM_LOG},
    {"detune", "DETUNE", "ct", 0.f, 50.f, 7.f, 0},
    {"shape", "SHAPE", "", 0.f, 1.f, 0.2f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.6f, 0},
    PK_ENV_PARAMS(5.f, 600.f, 1.f, 250.f),
    {"drone", "DRONE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
};
typedef struct {
    float sr, p[OP_COUNT];
    pk_voice v[OSC_VOICES + 1];
    float ph[OSC_VOICES + 1][2];
    uint32_t clock;
    float bend;
} osc_mod;

static void *osc_create(const pk_ctx *ctx) {
    osc_mod *m = (osc_mod *)calloc(1, sizeof(*m));
    if (m) m->sr = ctx->sample_rate;
    return m;
}
static void osc_destroy(void *self) { free(self); }
static void osc_reset(void *self) {
    osc_mod *m = (osc_mod *)self;
    memset(m->v, 0, sizeof(m->v));
    memset(m->ph, 0, sizeof(m->ph));
    m->bend = 0.f;
}
static void osc_set_param(void *self, int i, float v) {
    if (i >= 0 && i < OP_COUNT) ((osc_mod *)self)->p[i] = v;
}
static void osc_event(void *self, const pk_event *ev) {
    osc_mod *m = (osc_mod *)self;
    int fresh = 0, i;
    switch (ev->type) {
    case PK_EV_NOTE_ON:
        i = pk_voice_on(m->v, OSC_VOICES, &m->clock, ev->note, ev->value, &fresh);
        if (fresh) m->ph[i][0] = m->ph[i][1] = 0.f;
        break;
    case PK_EV_NOTE_OFF: pk_voice_off(m->v, OSC_VOICES, ev->note); break;
    case PK_EV_ALL_OFF: pk_voice_all_off(m->v, OSC_VOICES); break;
    case PK_EV_BEND: m->bend = ev->value; break;
    default: break;
    }
}
static inline float polyblep(float t, float dt) {
    if (t < dt) {
        t /= dt;
        return t + t - t * t - 1.f;
    }
    if (t > 1.f - dt) {
        t = (t - 1.f) / dt;
        return t * t + t + t + 1.f;
    }
    return 0.f;
}
static void osc_process(void *self, float *io, int frames) {
    osc_mod *m = (osc_mod *)self;
    const float level = m->p[OP_LEVEL] * 0.4f, shape = m->p[OP_SHAPE];
    const float ratio = powf(2.f, m->p[OP_DETUNE] / 2400.f);
    pk_adsr env;
    pk_adsr_set(&env, m->p[OP_ATTACK], m->p[OP_DECAY], m->p[OP_SUSTAIN], m->p[OP_RELEASE], m->sr);
    pk_voice *drone = &m->v[OSC_DRONE]; /* the drone goes through the envelope too */
    int want = m->p[OP_DRONE] > 0.5f;
    if (want && !drone->gate) {
        drone->gate = 1;
        drone->stage = PK_ENV_ATTACK;
        drone->vel = 1.f;
    } else if (!want) {
        pk_voice_release(drone);
    }
    for (int vi = 0; vi <= OSC_VOICES; vi++) {
        pk_voice *v = &m->v[vi];
        if (pk_voice_idle(v)) continue;
        float hz = vi == OSC_DRONE ? m->p[OP_FREQ] : pk_note_hz((float)v->note + m->bend);
        float d0 = clampf(hz / ratio / m->sr, 0.f, 0.45f), d1 = clampf(hz * ratio / m->sr, 0.f, 0.45f);
        float p0 = m->ph[vi][0], p1 = m->ph[vi][1];
        const float amp = v->vel * level;
        for (int i = 0; i < frames; i++) {
            float g = pk_voice_adsr(v, &env) * amp;
            float s0 = sinf(2.f * (float)M_PI * p0), s1 = sinf(2.f * (float)M_PI * p1);
            float w0 = 2.f * p0 - 1.f - polyblep(p0, d0), w1 = 2.f * p1 - 1.f - polyblep(p1, d1);
            io[2 * i] += (s0 + (w0 - s0) * shape) * g;
            io[2 * i + 1] += (s1 + (w1 - s1) * shape) * g;
            p0 += d0;
            if (p0 >= 1.f) p0 -= 1.f;
            p1 += d1;
            if (p1 >= 1.f) p1 -= 1.f;
        }
        m->ph[vi][0] = p0;
        m->ph[vi][1] = p1;
    }
}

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
    {PK_ABI_VERSION, "grain", "Granular", PK_SOURCE, GP_COUNT, grain_params, grain_create, grain_destroy,
     grain_reset, grain_set_param, grain_process, grain_load_sample, grain_readout, grain_event},
    {PK_ABI_VERSION, "osc", "Oscillator", PK_SOURCE, OP_COUNT, osc_params, osc_create, osc_destroy, osc_reset,
     osc_set_param, osc_process, NULL, NULL, osc_event},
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
