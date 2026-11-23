/* dsynth.c -- the dsynth instrument (library pk_dsynth)
 *
 * Two oscillators, each with its own decay. WAVEFORM 1 and 2 sweep sine,
 * triangle, saw, square. FREQUENCY sets oscillator 2 against the note (x0.5
 * to x4, snapping to whole and half ratios). ENVELOPE 1 and 2 are how long
 * each one rings (a decay, inside the main envelope). ENV CROSSFADER mixes
 * them: 0 only oscillator 1, 1 only oscillator 2. CROSS MODULATION lets
 * oscillator 2 bend oscillator 1's phase (FM). FILTER CUTOFF closes a
 * low-pass over both.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { dsynth_XFADE, dsynth_FREQ, dsynth_WAVE1, dsynth_WAVE2, dsynth_ENV1, dsynth_ENV2, dsynth_CROSS, dsynth_CUTOFF,
       dsynth_LEVEL, dsynth_A, dsynth_D, dsynth_S, dsynth_R, dsynth_GLIDE, dsynth_MODE, dsynth_COUNT };
static const pk_param_info dsynth_params[dsynth_COUNT] = {
    {"crossfader", "ENV CROSSFADER", "", 0.f, 1.f, 0.4f, 0},
    {"frequency", "FREQUENCY", "x", 0.5f, 4.f, 2.f, PK_PARAM_LOG},
    {"wave1", "WAVEFORM 1", "", 0.f, 1.f, 0.6f, 0},
    {"wave2", "WAVEFORM 2", "", 0.f, 1.f, 0.f, 0},
    {"env1", "ENVELOPE 1", "ms", 10.f, 5000.f, 2000.f, PK_PARAM_LOG},
    {"env2", "ENVELOPE 2", "ms", 10.f, 5000.f, 300.f, PK_PARAM_LOG},
    {"cross", "CROSS MOD", "", 0.f, 1.f, 0.f, 0},
    {"cutoff", "FILTER CUTOFF", "Hz", 60.f, 16000.f, 6000.f, PK_PARAM_LOG},
    PK_POLY_PARAMS(2.f, 1000.f, 1.f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[dsynth_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][2], e[PK_POLY_VOICES][2];
    pk_svf f[PK_POLY_VOICES];
} dsynth;
static void dsynth_init(dsynth *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->e, 0, sizeof(m->e));
    memset(m->f, 0, sizeof(m->f));
}
static void dsynth_start(dsynth *m, int i, int fresh) {
    m->e[i][0] = m->e[i][1] = 1.f;
    if (fresh) {
        m->ph[i][0] = m->ph[i][1] = 0.f;
        memset(&m->f[i], 0, sizeof(m->f[i]));
    }
}
static inline float ds_wave(float ph, float dt, float w) { /* sine, triangle, saw, square */
    float s = sinf(2.f * (float)M_PI * ph), t = 1.f - 4.f * fabsf(ph - 0.5f), a, b, x = w * 3.f;
    if (x < 1.f) a = s, b = t;
    else if (x < 2.f) a = t, b = pk_saw(ph, dt), x -= 1.f;
    else a = pk_saw(ph, dt), b = pk_pulse(ph, dt, 0.5f), x -= 2.f;
    return a + (b - a) * (x > 1.f ? 1.f : x);
}
static inline float ds_snap(float r) {
    float near = floorf(r * 2.f + 0.5f) * 0.5f;
    return near > 0.f && fabsf(r - near) < 0.03f * near ? near : r;
}
static void dsynth_process(void *self, float *io, int frames) {
    dsynth *m = (dsynth *)self;
    PK_POLY_ENV(dsynth, m, env);
    const float xf = m->p[dsynth_XFADE], cross = m->p[dsynth_CROSS] * 2.f, ratio = ds_snap(m->p[dsynth_FREQ]);
    const float k1 = expf(-6.9078f / (m->p[dsynth_ENV1] * 0.001f * m->sr));
    const float k2 = expf(-6.9078f / (m->p[dsynth_ENV2] * 0.001f * m->sr));
    const float g = pk_svf_g(m->p[dsynth_CUTOFF], m->sr), kq = pk_svf_k(0.2f);
    const float amp = PK_POLY_LEVEL(dsynth, m) * 0.4f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d1 = pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(dsynth, m), frames)) / m->sr;
        float d2 = fminf(0.45f, d1 * ratio);
        d1 = fminf(0.45f, d1);
        for (int i = 0; i < frames; i++) {
            float o2 = ds_wave(m->ph[vi][1], d2, m->p[dsynth_WAVE2]) * m->e[vi][1];
            float p1 = m->ph[vi][0] + cross * o2 * 0.25f;
            p1 -= floorf(p1);
            float o1 = ds_wave(p1, d1, m->p[dsynth_WAVE1]) * m->e[vi][0];
            float x = pk_svf_run(&m->f[vi], o1 * (1.f - xf) + o2 * xf, g, kq, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += x * e;
            io[2 * i + 1] += x * e;
            m->e[vi][0] *= k1;
            m->e[vi][1] *= k2;
            for (int c = 0; c < 2; c++) {
                m->ph[vi][c] += c ? d2 : d1;
                m->ph[vi][c] -= floorf(m->ph[vi][c]);
            }
        }
    }
}
PK_POLY_MODULE(dsynth, "dsynth", "DSynth")
