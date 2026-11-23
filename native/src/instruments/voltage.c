/* voltage.c -- the voltage instrument (library pk_voltage)
 *
 * An imperfect analog-style voice: two saws, each wandering in pitch on its
 * own. MODULATION is how far they wander (and a touch of vibrato). GROUND
 * NOISE adds the hum and hiss of a real circuit (50 Hz and its harmonics
 * plus noise), which also nudges the pitch. PHASE FILTER is a low-pass
 * whose cutoff follows the note, with phase-shifted feedback around it for
 * an edge. DETUNE pulls the two saws apart, one each side.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { voltage_MOD, voltage_GROUND, voltage_FILTER, voltage_DETUNE, voltage_LEVEL, voltage_A, voltage_D, voltage_S,
       voltage_R, voltage_GLIDE, voltage_MODE, voltage_COUNT };
static const pk_param_info voltage_params[voltage_COUNT] = {
    {"modulation", "MODULATION", "", 0.f, 1.f, 0.2f, 0},
    {"ground", "GROUND NOISE", "", 0.f, 1.f, 0.f, 0},
    {"filter", "PHASE FILTER", "", 0.f, 1.f, 0.6f, 0},
    {"detune", "DETUNE", "ct", 0.f, 50.f, 8.f, 0},
    PK_POLY_PARAMS(5.f, 800.f, 0.8f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[voltage_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][2], drift[PK_POLY_VOICES][2], vib[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES][2];
    float hum;
    uint32_t rng;
} voltage;
static void voltage_init(voltage *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->drift, 0, sizeof(m->drift));
    memset(m->vib, 0, sizeof(m->vib));
    memset(m->f, 0, sizeof(m->f));
    m->hum = 0.f;
    m->rng = 0xC0FFEEu;
}
static void voltage_start(voltage *m, int i, int fresh) {
    if (fresh) {
        m->ph[i][0] = 0.f;
        m->ph[i][1] = 0.5f;
        memset(m->f[i], 0, sizeof(m->f[i]));
    }
}
static void voltage_process(void *self, float *io, int frames) {
    voltage *m = (voltage *)self;
    PK_POLY_ENV(voltage, m, env);
    const float mod = m->p[voltage_MOD], gnd = m->p[voltage_GROUND], det = m->p[voltage_DETUNE];
    const float k = pk_svf_k(0.3f + 0.5f * m->p[voltage_FILTER]), amp = PK_POLY_LEVEL(voltage, m) * 0.35f;
    const float dt = (float)frames / m->sr, hum0 = m->hum, hum_inc = 50.f / m->sr;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(voltage, m), frames);
        m->vib[vi] += dt * 5.1f;
        m->vib[vi] -= floorf(m->vib[vi]);
        float d[2];
        for (int c = 0; c < 2; c++) { /* each saw wanders on its own: a slow random walk, pulled home */
            m->drift[vi][c] += (pk_noise(&m->rng) * 0.6f - m->drift[vi][c] * 0.05f) * mod;
            float cents = m->drift[vi][c] * 12.f + mod * 6.f * sinf(2.f * (float)M_PI * m->vib[vi]) +
                          (c ? det : -det) * 0.5f + gnd * pk_noise(&m->rng) * 3.f;
            d[c] = fminf(0.45f, pk_note_hz(note + cents * 0.01f) / m->sr);
        }
        float hz = pk_note_hz(note);
        float g = pk_svf_g(fminf(18000.f, hz * (1.f + 30.f * m->p[voltage_FILTER] * m->p[voltage_FILTER])), m->sr);
        for (int i = 0; i < frames; i++) {
            float s[2];
            for (int c = 0; c < 2; c++) {
                float x = pk_saw(m->ph[vi][c], d[c]);
                float band;
                float lp = pk_svf_run(&m->f[vi][c], x, g, k, &band, NULL);
                s[c] = lp + band * 0.3f * m->p[voltage_FILTER]; /* the phase-shifted part, for edge */
                m->ph[vi][c] += d[c];
                m->ph[vi][c] -= floorf(m->ph[vi][c]);
            }
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            float h = 0.f;
            if (gnd > 0.f) {
                float hp = 2.f * (float)M_PI * (hum0 + hum_inc * (float)i);
                h = gnd * (0.15f * sinf(hp) + 0.08f * sinf(3.f * hp) + 0.04f * sinf(5.f * hp) +
                           0.06f * pk_noise(&m->rng));
            }
            io[2 * i] += (s[0] + h) * e;
            io[2 * i + 1] += (s[1] + h) * e;
        }
    }
    m->hum = hum0 + hum_inc * (float)frames;
    m->hum -= floorf(m->hum);
}
PK_POLY_MODULE(voltage, "voltage", "Voltage")
