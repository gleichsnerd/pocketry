/* pulse.c -- the pulse instrument (library pk_pulse)
 *
 * Two pulse waves. MODULATION sweeps the first one's width with a slow
 * oscillator (the deeper, the more it phases). SECOND PULSE blends in
 * another pulse an octave down at a different width, for weight.
 * AMPLITUDE drives the pair into a soft clipper (quiet and clean to hot
 * and squashed), and FILTER is a low-pass after it.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { pulse_FILTER, pulse_AMP, pulse_SECOND, pulse_MOD, pulse_LEVEL, pulse_A, pulse_D, pulse_S, pulse_R, pulse_GLIDE, pulse_MODE,
       pulse_COUNT };
static const pk_param_info pulse_params[pulse_COUNT] = {
    {"filter", "FILTER", "Hz", 60.f, 16000.f, 4000.f, PK_PARAM_LOG},
    {"amplitude", "AMPLITUDE", "", 0.f, 1.f, 0.3f, 0},
    {"second", "SECOND PULSE", "", 0.f, 1.f, 0.3f, 0},
    {"modulation", "MODULATION", "", 0.f, 1.f, 0.3f, 0},
    PK_POLY_PARAMS(3.f, 700.f, 0.7f, 250.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[pulse_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][2], lfo[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES];
} pulse;
static void pulse_init(pulse *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->lfo, 0, sizeof(m->lfo));
    memset(m->f, 0, sizeof(m->f));
}
static void pulse_start(pulse *m, int i, int fresh) {
    if (fresh) {
        m->ph[i][0] = m->ph[i][1] = m->lfo[i] = 0.f;
        memset(&m->f[i], 0, sizeof(m->f[i]));
    }
}
static void pulse_process(void *self, float *io, int frames) {
    pulse *m = (pulse *)self;
    PK_POLY_ENV(pulse, m, env);
    const float mod = m->p[pulse_MOD], sec = m->p[pulse_SECOND], drive = 1.f + 6.f * m->p[pulse_AMP];
    const float g = pk_svf_g(m->p[pulse_FILTER], m->sr), k = pk_svf_k(0.15f);
    const float amp = PK_POLY_LEVEL(pulse, m) * 0.35f / pk_soft(drive);
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d = fminf(0.45f, pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(pulse, m), frames)) / m->sr);
        m->lfo[vi] += (float)frames * (0.3f + 3.7f * mod) / m->sr;
        m->lfo[vi] -= floorf(m->lfo[vi]);
        float width = 0.5f - 0.42f * mod * (0.5f + 0.5f * sinf(2.f * (float)M_PI * m->lfo[vi]));
        for (int i = 0; i < frames; i++) {
            float a = pk_pulse(m->ph[vi][0], d, width);
            float b = pk_pulse(m->ph[vi][1], d * 0.5f, 0.3f);
            float x = pk_soft((a + sec * b) * drive / (1.f + sec));
            x = pk_svf_run(&m->f[vi], x, g, k, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += x * e;
            io[2 * i + 1] += x * e;
            m->ph[vi][0] += d;
            m->ph[vi][0] -= floorf(m->ph[vi][0]);
            m->ph[vi][1] += d * 0.5f;
            m->ph[vi][1] -= floorf(m->ph[vi][1]);
        }
    }
}
PK_POLY_MODULE(pulse, "pulse", "Pulse")
