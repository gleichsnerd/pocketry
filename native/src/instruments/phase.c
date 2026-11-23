/* phase.c -- the phase instrument (library pk_phase)
 *
 * Phase distortion: a cosine read with a bent clock. PHASE SHIFT is where
 * the bend is (late is gentle, early is sharp, buzzy). DISTORTION AMOUNT
 * mixes the bent reading in over the plain one, so 0 is a pure tone.
 * PHASE FILTER multiplies in a fast inner cycle under a falling window: a
 * resonance that sweeps up as it rises. PHASE TILT leans the bend towards
 * the end or the start of the cycle, darker or brighter.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { phase_SHIFT, phase_AMOUNT, phase_FILTER, phase_TILT, phase_LEVEL, phase_A, phase_D, phase_S, phase_R,
       phase_GLIDE, phase_MODE, phase_COUNT };
static const pk_param_info phase_params[phase_COUNT] = {
    {"shift", "PHASE SHIFT", "", 0.f, 1.f, 0.5f, 0},
    {"amount", "DISTORTION", "", 0.f, 1.f, 0.6f, 0},
    {"filter", "PHASE FILTER", "", 0.f, 1.f, 0.f, 0},
    {"tilt", "PHASE TILT", "", -1.f, 1.f, 0.f, 0},
    PK_POLY_PARAMS(2.f, 900.f, 0.6f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[phase_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES];
} phase;
static void phase_init(phase *m) { memset(m->ph, 0, sizeof(m->ph)); }
static void phase_start(phase *m, int i, int fresh) {
    if (fresh) m->ph[i] = 0.f;
}
static void phase_process(void *self, float *io, int frames) {
    phase *m = (phase *)self;
    PK_POLY_ENV(phase, m, env);
    /* the knee: where the bent clock reaches half a cycle */
    const float knee = clampf(0.5f - 0.48f * m->p[phase_SHIFT] + 0.2f * m->p[phase_TILT], 0.02f, 0.98f);
    const float amt = m->p[phase_AMOUNT], res = 1.f + 14.f * m->p[phase_FILTER];
    const float amp = PK_POLY_LEVEL(phase, m) * 0.4f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d = pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(phase, m), frames)) / m->sr;
        for (int i = 0; i < frames; i++) {
            float ph = m->ph[vi];
            float bent = ph < knee ? 0.5f * ph / knee : 0.5f + 0.5f * (ph - knee) / (1.f - knee);
            float q = ph + (bent - ph) * amt;
            float x = -cosf(2.f * (float)M_PI * q);
            if (res > 1.f) { /* the resonance: an inner cycle under a window that falls across the period */
                float win = 1.f - ph;
                float inner = -cosf(2.f * (float)M_PI * ph * res);
                x = x * (1.f - m->p[phase_FILTER]) + inner * win * m->p[phase_FILTER] * 1.5f;
            }
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += x * e;
            io[2 * i + 1] += x * e;
            m->ph[vi] = ph + d - floorf(ph + d);
        }
    }
}
PK_POLY_MODULE(phase, "phase", "Phase")
