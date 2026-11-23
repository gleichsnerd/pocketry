/* digital.c -- the digital instrument (library pk_digital)
 *
 * A sine pushed through a wave shaper, with a second oscillator and a
 * lo-fi stage. WAVE SHAPER folds the sine back on itself, from pure to
 * buzzing. OCTAVE moves it -2..+2 octaves. DETUNE AND RING MODULATION: the
 * lower half detunes a second shaped oscillator against the first (up to
 * 30 cents, a chorus), the upper half crossfades into ring modulation
 * with it at a fifth. DIGITALNESS lowers the bit depth and the sample rate
 * together, from clean to crushed.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { digital_SHAPER, digital_OCTAVE, digital_RING, digital_DIGITAL, digital_LEVEL, digital_A, digital_D, digital_S,
       digital_R, digital_GLIDE, digital_MODE, digital_COUNT };
static const pk_param_info digital_params[digital_COUNT] = {
    {"shaper", "WAVE SHAPER", "", 0.f, 1.f, 0.3f, 0},
    {"octave", "OCTAVE", "", -2.f, 2.f, 0.f, PK_PARAM_STEPPED},
    {"ring", "DETUNE AND RING", "", 0.f, 1.f, 0.2f, 0},
    {"digitalness", "DIGITALNESS", "", 0.f, 1.f, 0.f, 0},
    PK_POLY_PARAMS(2.f, 800.f, 0.7f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[digital_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][2];
    float hold[PK_POLY_VOICES][2], cnt[PK_POLY_VOICES]; /* sample-and-hold for the lower rate */
} digital;
static void digital_init(digital *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->hold, 0, sizeof(m->hold));
    memset(m->cnt, 0, sizeof(m->cnt));
}
static void digital_start(digital *m, int i, int fresh) {
    if (fresh) m->ph[i][0] = m->ph[i][1] = m->cnt[i] = 0.f;
}
static inline float fold(float x) { /* reflect into -1..1 */
    x = (x + 1.f) * 0.25f;
    x -= floorf(x);
    return x < 0.5f ? 4.f * x - 1.f : 3.f - 4.f * x;
}
static void digital_process(void *self, float *io, int frames) {
    digital *m = (digital *)self;
    PK_POLY_ENV(digital, m, env);
    const float drive = 1.f + 6.f * m->p[digital_SHAPER];
    const float ring = m->p[digital_RING], dg = m->p[digital_DIGITAL];
    const float detune = ring < 0.5f ? ring * 2.f * 30.f : 30.f, rm = ring < 0.5f ? 0.f : (ring - 0.5f) * 2.f;
    const float levels = powf(2.f, 16.f - 13.f * dg); /* 16 bits down to 3 */
    const float every = 1.f + 31.f * dg * dg;            /* hold each value this many samples */
    const float amp = PK_POLY_LEVEL(digital, m) * 0.35f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(digital, m), frames) + 12.f * m->p[digital_OCTAVE];
        float d0 = pk_note_hz(note) / m->sr;
        float d1 = rm > 0.f ? pk_note_hz(note + 7.f) / m->sr : d0 * powf(2.f, detune / 1200.f);
        for (int i = 0; i < frames; i++) {
            float a = fold(drive * sinf(2.f * (float)M_PI * m->ph[vi][0]));
            float b = fold(drive * sinf(2.f * (float)M_PI * m->ph[vi][1]));
            float l, r;
            if (rm > 0.f) { /* the fifth multiplies in */
                float x = a * (1.f - rm) + a * b * rm;
                l = r = x;
            } else {
                l = a;
                r = b; /* detuned against each other, one each side: wide */
            }
            if (dg > 0.f) {
                if (m->cnt[vi] <= 0.f) {
                    m->hold[vi][0] = roundf(l * levels) / levels;
                    m->hold[vi][1] = roundf(r * levels) / levels;
                    m->cnt[vi] += every;
                }
                m->cnt[vi] -= 1.f;
                l = m->hold[vi][0];
                r = m->hold[vi][1];
            }
            float g = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += l * g;
            io[2 * i + 1] += r * g;
            for (int k = 0; k < 2; k++) {
                m->ph[vi][k] += k ? d1 : d0;
                m->ph[vi][k] -= floorf(m->ph[vi][k]);
            }
        }
    }
}
PK_POLY_MODULE(digital, "digital", "Digital")
