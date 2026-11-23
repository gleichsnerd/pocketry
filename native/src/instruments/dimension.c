/* dimension.c -- the dimension instrument (library pk_dimension)
 *
 * The classic subtractive voice, made wide. WAVEFORM sweeps saw, square,
 * triangle. MODULATION adds the "dimension": two more copies of the wave,
 * slowly drifting in pitch and spread left and right, from nothing to a
 * deep ensemble. FILTER CUTOFF and RESONANCE drive a 12 dB low-pass.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { dimension_WAVE, dimension_MOD, dimension_CUTOFF, dimension_RESO, dimension_LEVEL, dimension_A, dimension_D,
       dimension_S, dimension_R, dimension_GLIDE, dimension_MODE, dimension_COUNT };
static const pk_param_info dimension_params[dimension_COUNT] = {
    {"waveform", "WAVEFORM", "", 0.f, 1.f, 0.f, 0},
    {"modulation", "MODULATION", "", 0.f, 1.f, 0.3f, 0},
    {"cutoff", "FILTER CUTOFF", "Hz", 40.f, 16000.f, 3000.f, PK_PARAM_LOG},
    {"resonance", "RESONANCE", "", 0.f, 1.f, 0.2f, 0},
    PK_POLY_PARAMS(5.f, 600.f, 0.7f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[dimension_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][3], lfo[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES][2];
} dimension;
static void dimension_init(dimension *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->lfo, 0, sizeof(m->lfo));
    memset(m->f, 0, sizeof(m->f));
}
static void dimension_start(dimension *m, int i, int fresh) {
    if (fresh) {
        memset(m->ph[i], 0, sizeof(m->ph[i]));
        memset(m->f[i], 0, sizeof(m->f[i]));
        m->lfo[i] = 0.13f * (float)i;
    }
}
static inline float dim_wave(float ph, float dt, float w) {
    float saw = pk_saw(ph, dt), sq = pk_pulse(ph, dt, 0.5f);
    float tri = 1.f - 4.f * fabsf(ph - 0.5f);
    return w < 0.5f ? saw + (sq - saw) * w * 2.f : sq + (tri - sq) * (w - 0.5f) * 2.f;
}
static void dimension_process(void *self, float *io, int frames) {
    dimension *m = (dimension *)self;
    PK_POLY_ENV(dimension, m, env);
    const float w = m->p[dimension_WAVE], mod = m->p[dimension_MOD];
    const float k = pk_svf_k(m->p[dimension_RESO]), amp = PK_POLY_LEVEL(dimension, m) * 0.4f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(dimension, m), frames);
        float base = pk_note_hz(note) / m->sr;
        m->lfo[vi] += (float)frames * 0.6f / m->sr;
        m->lfo[vi] -= floorf(m->lfo[vi]);
        float drift = mod * 12.f * sinf(2.f * (float)M_PI * m->lfo[vi]); /* cents */
        float d[3] = {base, base * powf(2.f, (7.f * mod + drift) / 1200.f), base * powf(2.f, (-7.f * mod - drift) / 1200.f)};
        float gc = pk_svf_g(m->p[dimension_CUTOFF], m->sr);
        for (int i = 0; i < frames; i++) {
            float a = dim_wave(m->ph[vi][0], d[0], w), b = 0.f, c = 0.f;
            if (mod > 0.f) {
                b = dim_wave(m->ph[vi][1], d[1], w);
                c = dim_wave(m->ph[vi][2], d[2], w);
            }
            float l = a + mod * (b * 0.9f + c * 0.3f), r = a + mod * (b * 0.3f + c * 0.9f);
            l = pk_svf_run(&m->f[vi][0], l, gc, k, NULL, NULL);
            r = pk_svf_run(&m->f[vi][1], r, gc, k, NULL, NULL);
            float g = pk_voice_adsr(v, &env) * v->vel * amp / (1.f + mod);
            io[2 * i] += l * g;
            io[2 * i + 1] += r * g;
            for (int j = 0; j < 3; j++) {
                m->ph[vi][j] += d[j];
                if (m->ph[vi][j] >= 1.f) m->ph[vi][j] -= 1.f;
            }
        }
    }
}
PK_POLY_MODULE(dimension, "dimension", "Dimension")
