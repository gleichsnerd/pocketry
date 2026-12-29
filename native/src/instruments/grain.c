/* grain.c -- the granular instrument (library pk_grain)
 * Self-contained: copy it as a starting point for your own module. */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_voice.h"

#include <stdlib.h>
#include <string.h>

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
/* a place in the sample, going round it as often as it takes (a short one played high does, every step) */
static inline double grain_wrap(double pos, int len) {
    if (pos >= 0 && pos < len) return pos;
    pos = fmod(pos, (double)len);
    if (pos < 0) pos += len;
    return pos < len ? pos : 0.0; /* a hair under 0 rounds up to the very end */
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
    pos = grain_wrap(pos, m->len);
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
            pos = grain_wrap(pos + g->inc, blen);
        }
        g->pos = pos;
        g->age = age;
        if (age >= g->len) g->active = 0;
    }
}


/* ====================================================================== */
/* registry                                                               */
/* ====================================================================== */

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "grain", "Granular", PK_SOURCE, GP_COUNT, grain_params, grain_create, grain_destroy,
     grain_reset, grain_set_param, grain_process, grain_load_sample, grain_readout, grain_event},
};

const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
