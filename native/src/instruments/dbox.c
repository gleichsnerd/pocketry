/* dbox.c -- the dbox drum synth (library pk_dbox)
 *
 * Two oscillators per hit, each with its own pitch, waveform (sine,
 * triangle, square, noise) and decay, mixed and filtered. Oscillator 1
 * starts above its pitch and falls to it (the thump), oscillator 2 can
 * bend oscillator 1 (CROSS MOD: from body to metal). Every key is its own
 * sound: the key moves both pitches (a semitone per key from C4) and
 * nudges each decay and waveform by a fixed amount of its own, so a row of
 * keys is a kit. Hits play to the end of their decays (key up does
 * nothing); eight at once.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_voice.h"

#include <stdlib.h>
#include <string.h>

#define DB_VOICES 8
enum { DB_P1, DB_W1, DB_E1, DB_CROSS, DB_P2, DB_W2, DB_E2, DB_CUTOFF, DB_LEVEL, DB_COUNT };
static const pk_param_info dbox_params[DB_COUNT] = {
    {"pitch1", "PITCH 1", "Hz", 20.f, 2000.f, 55.f, PK_PARAM_LOG},
    {"wave1", "WAVEFORM 1", "", 0.f, 1.f, 0.f, 0},
    {"env1", "ENVELOPE 1", "ms", 10.f, 3000.f, 400.f, PK_PARAM_LOG},
    {"cross", "CROSS MOD", "", 0.f, 1.f, 0.f, 0},
    {"pitch2", "PITCH 2", "Hz", 20.f, 8000.f, 2000.f, PK_PARAM_LOG},
    {"wave2", "WAVEFORM 2", "", 0.f, 1.f, 1.f, 0},
    {"env2", "ENVELOPE 2", "ms", 5.f, 3000.f, 60.f, PK_PARAM_LOG},
    {"cutoff", "FILTER CUTOFF", "Hz", 100.f, 18000.f, 9000.f, PK_PARAM_LOG},
    {"level", "LEVEL", "", 0.f, 1.f, 0.8f, 0},
};
typedef struct {
    int on, note;
    float vel, ph[2], e[2], sweep, t;
    float nudge_e[2], nudge_w[2];
    pk_svf f[2];
    uint32_t born;
} db_hit;
typedef struct {
    float sr, p[DB_COUNT];
    db_hit h[DB_VOICES];
    uint32_t clock, rng;
} dbox_mod;

static void *dbox_create(const pk_ctx *ctx) {
    dbox_mod *m = (dbox_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < DB_COUNT; i++) m->p[i] = dbox_params[i].def;
    m->rng = 0xD80Cu;
    return m;
}
static void dbox_destroy(void *self) { free(self); }
static void dbox_reset(void *self) {
    dbox_mod *m = (dbox_mod *)self;
    memset(m->h, 0, sizeof(m->h));
    m->rng = 0xD80Cu;
}
static void dbox_set_param(void *self, int i, float v) {
    if (i >= 0 && i < DB_COUNT) ((dbox_mod *)self)->p[i] = v;
}
static void dbox_event(void *self, const pk_event *ev) {
    dbox_mod *m = (dbox_mod *)self;
    if (ev->type == PK_EV_ALL_OFF) {
        for (int i = 0; i < DB_VOICES; i++) m->h[i].e[0] *= 0.1f, m->h[i].e[1] *= 0.1f;
        return;
    }
    if (ev->type != PK_EV_NOTE_ON) return;
    int pick = 0;
    for (int i = 0; i < DB_VOICES; i++) { /* a silent one, else the oldest */
        if (!m->h[i].on) {
            pick = i;
            break;
        }
        if (m->h[i].born < m->h[pick].born) pick = i;
    }
    db_hit *h = &m->h[pick];
    memset(h, 0, sizeof(*h));
    h->on = 1;
    h->note = ev->note;
    h->vel = ev->value;
    h->e[0] = h->e[1] = 1.f;
    h->sweep = 1.f;
    h->born = ++m->clock;
    uint32_t s = 0x9E3779B9u * (uint32_t)(ev->note + 1); /* this key's own character */
    for (int k = 0; k < 2; k++) {
        h->nudge_e[k] = 1.f + 0.25f * pk_noise(&s);
        h->nudge_w[k] = 0.12f * pk_noise(&s);
    }
}
static inline float db_wave(float ph, float w, uint32_t *rng) { /* sine, triangle, square, noise */
    float x = clampf(w, 0.f, 1.f) * 3.f, a, b;
    float s = sinf(2.f * (float)M_PI * ph), t = 1.f - 4.f * fabsf(ph - 0.5f), q = ph < 0.5f ? 1.f : -1.f;
    if (x < 1.f) a = s, b = t;
    else if (x < 2.f) a = t, b = q, x -= 1.f;
    else a = q, b = pk_noise(rng), x -= 2.f;
    return a + (b - a) * (x > 1.f ? 1.f : x);
}
static void dbox_process(void *self, float *io, int frames) {
    dbox_mod *m = (dbox_mod *)self;
    const float sweep_k = expf(-1.f / (0.012f * m->sr)), amp = m->p[DB_LEVEL] * 0.7f;
    const float g = pk_svf_g(m->p[DB_CUTOFF], m->sr), kq = pk_svf_k(0.1f);
    for (int vi = 0; vi < DB_VOICES; vi++) {
        db_hit *h = &m->h[vi];
        if (!h->on) continue;
        float ratio = powf(2.f, (float)(h->note - 60) / 12.f);
        float d2 = fminf(0.45f, m->p[DB_P2] * ratio / m->sr);
        float k[2];
        for (int c = 0; c < 2; c++)
            k[c] = expf(-6.9078f / (m->p[c ? DB_E2 : DB_E1] * h->nudge_e[c] * 0.001f * m->sr));
        float w1 = m->p[DB_W1] + h->nudge_w[0], w2 = m->p[DB_W2] + h->nudge_w[1], cross = m->p[DB_CROSS];
        for (int i = 0; i < frames; i++) {
            float o2 = db_wave(h->ph[1], w2, &m->rng) * h->e[1];
            float d1 = fminf(0.45f, m->p[DB_P1] * ratio * (1.f + 3.f * h->sweep) / m->sr);
            float p1 = h->ph[0] + cross * o2 * 0.5f;
            p1 -= floorf(p1);
            float o1 = db_wave(p1, w1, &m->rng) * h->e[0];
            float x = (o1 + o2) * h->vel * amp;
            float l = pk_svf_run(&h->f[0], x, g, kq, NULL, NULL);
            io[2 * i] += l;
            io[2 * i + 1] += l;
            h->ph[0] += d1;
            h->ph[0] -= floorf(h->ph[0]);
            h->ph[1] += d2;
            h->ph[1] -= floorf(h->ph[1]);
            h->e[0] *= k[0];
            h->e[1] *= k[1];
            h->sweep *= sweep_k;
        }
        if (h->e[0] < 1e-4f && h->e[1] < 1e-4f) h->on = 0;
    }
}
static float dbox_readout(void *self, int what) {
    dbox_mod *m = (dbox_mod *)self;
    int n = 0;
    for (int i = 0; i < DB_VOICES; i++) n += m->h[i].on;
    return what == 0 ? (float)n : 0.f;
}
static const pk_module_desc dbox_desc = {PK_ABI_VERSION, "dbox", "DBox", PK_SOURCE, DB_COUNT, dbox_params,
                                         dbox_create, dbox_destroy, dbox_reset, dbox_set_param, dbox_process,
                                         NULL, dbox_readout, dbox_event};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &dbox_desc : NULL; }
