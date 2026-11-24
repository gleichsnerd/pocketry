/* osc.c -- the oscillator instrument (library pk_osc)
 * Self-contained: copy it as a starting point for your own module. */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_voice.h"

#include <stdlib.h>
#include <string.h>

/* ====================================================================== */
/* osc -- polyphonic synth: two detuned oscillators per voice (SOURCE)    */
/* Plays notes; with DRONE on it also holds one voice at FREQ.            */
/* ====================================================================== */

#define OSC_VOICES 8
#define OSC_DRONE OSC_VOICES /* one extra voice, never given to a note */

enum { OP_FREQ, OP_DETUNE, OP_SHAPE, OP_LEVEL, OP_ATTACK, OP_DECAY, OP_SUSTAIN, OP_RELEASE, OP_DRONE, OP_GLIDE, OP_COUNT };
static const pk_param_info osc_params[OP_COUNT] = {
    {"freq", "FREQ", "Hz", 20.f, 2000.f, 110.f, PK_PARAM_LOG},
    {"detune", "DETUNE", "ct", 0.f, 50.f, 7.f, 0},
    {"shape", "SHAPE", "", 0.f, 1.f, 0.2f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.6f, 0},
    PK_ENV_PARAMS(5.f, 600.f, 1.f, 250.f),
    {"drone", "DRONE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    PK_GLIDE_PARAM,
};
typedef struct {
    float sr, p[OP_COUNT];
    pk_voice v[OSC_VOICES + 1];
    float ph[OSC_VOICES + 1][2];
    uint32_t clock;
    float bend;
    pk_expr x; /* tuning, per-note bend */
    pk_glide glide[OSC_VOICES];
    float last_note; /* for GLIDE; -1 before the first */
} osc_mod;

static void *osc_create(const pk_ctx *ctx) {
    osc_mod *m = (osc_mod *)calloc(1, sizeof(*m));
    if (m) {
        m->sr = ctx->sample_rate;
        m->last_note = -1.f;
    }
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
    if (pk_expr_event(&m->x, m->v, OSC_VOICES, ev)) return;
    switch (ev->type) {
    case PK_EV_NOTE_ON:
        i = pk_voice_on(m->v, pk_voices_allowed(m->x.limit, OSC_VOICES), &m->clock, ev->note, ev->value, &fresh);
        pk_expr_start(&m->x, i);
        if (fresh) m->ph[i][0] = m->ph[i][1] = 0.f;
        pk_glide_start(&m->glide[i], m->last_note, ev->note, m->p[OP_GLIDE]);
        m->last_note = (float)ev->note;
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
        float hz = vi == OSC_DRONE ? m->p[OP_FREQ]
                                   : pk_note_hz(pk_glide_step(&m->glide[vi], v->note, m->p[OP_GLIDE], frames, m->sr) +
                                                m->bend + pk_expr_pitch(&m->x, m->v, vi));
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
/* registry                                                               */
/* ====================================================================== */

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "osc", "Oscillator", PK_SOURCE, OP_COUNT, osc_params, osc_create, osc_destroy, osc_reset,
     osc_set_param, osc_process, NULL, NULL, osc_event},
};

const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
