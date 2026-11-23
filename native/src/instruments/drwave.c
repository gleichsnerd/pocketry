/* drwave.c -- the dr wave instrument (library pk_drwave)
 *
 * WAVE TYPE AND LENGTH: below the middle a saw that plays for only part of
 * each cycle and is silent for the rest (the shorter, the more nasal);
 * above it the same with a sine. FILTER is a resonant low-pass. PHASE
 * adds a second copy of the wave shifted by up to half a cycle and
 * subtracts it, hollowing the tone. CHORUS spreads two slightly detuned
 * copies left and right.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { drwave_TYPE, drwave_FILTER, drwave_PHASE, drwave_CHORUS, drwave_LEVEL, drwave_A, drwave_D, drwave_S, drwave_R,
       drwave_GLIDE, drwave_MODE, drwave_COUNT };
static const pk_param_info drwave_params[drwave_COUNT] = {
    {"type", "WAVE TYPE/LENGTH", "", 0.f, 1.f, 0.2f, 0},
    {"filter", "FILTER", "Hz", 60.f, 16000.f, 5000.f, PK_PARAM_LOG},
    {"phase", "PHASE", "", 0.f, 1.f, 0.f, 0},
    {"chorus", "CHORUS", "", 0.f, 1.f, 0.3f, 0},
    PK_POLY_PARAMS(3.f, 700.f, 0.7f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[drwave_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][2];
    pk_svf f[PK_POLY_VOICES][2];
} drwave;
static void drwave_init(drwave *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->f, 0, sizeof(m->f));
}
static void drwave_start(drwave *m, int i, int fresh) {
    if (fresh) {
        m->ph[i][0] = 0.f;
        m->ph[i][1] = 0.31f;
        memset(m->f[i], 0, sizeof(m->f[i]));
    }
}
/* one cycle: the wave squeezed into the first `len` of it, then silence */
static inline float dw_wave(float ph, float type) {
    int sine = type >= 0.5f;
    float t = sine ? (type - 0.5f) * 2.f : type * 2.f;
    float len = 1.f - 0.85f * t;
    if (ph >= len) return 0.f;
    float q = ph / len;
    return sine ? sinf(2.f * (float)M_PI * q) : 1.f - 2.f * q;
}
static void drwave_process(void *self, float *io, int frames) {
    drwave *m = (drwave *)self;
    PK_POLY_ENV(drwave, m, env);
    const float type = m->p[drwave_TYPE], shift = 0.5f * m->p[drwave_PHASE], ch = m->p[drwave_CHORUS];
    const float g = pk_svf_g(m->p[drwave_FILTER], m->sr), k = pk_svf_k(0.35f);
    const float amp = PK_POLY_LEVEL(drwave, m) * 0.4f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float hz = pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(drwave, m), frames));
        float d0 = hz / m->sr, d1 = d0 * powf(2.f, 9.f * ch / 1200.f);
        for (int i = 0; i < frames; i++) {
            float o[2];
            for (int c = 0; c < 2; c++) {
                float ph = m->ph[vi][c], s = ph + shift;
                s -= floorf(s);
                o[c] = dw_wave(ph, type) - (shift > 0.f ? dw_wave(s, type) * fminf(1.f, shift * 4.f) : 0.f);
            }
            float l = o[0] + ch * o[1] * 0.4f, r = o[0] * (1.f - ch * 0.6f) + ch * o[1];
            l = pk_svf_run(&m->f[vi][0], l, g, k, NULL, NULL);
            r = pk_svf_run(&m->f[vi][1], r, g, k, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += l * e;
            io[2 * i + 1] += r * e;
            m->ph[vi][0] += d0;
            m->ph[vi][0] -= floorf(m->ph[vi][0]);
            m->ph[vi][1] += d1;
            m->ph[vi][1] -= floorf(m->ph[vi][1]);
        }
    }
}
PK_POLY_MODULE(drwave, "drwave", "Dr Wave")
