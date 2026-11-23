/* dna.c -- the dna instrument (library pk_dna)
 *
 * Waves grown from a number. WAVE NUMBER (0..99) seeds a set of sixteen
 * harmonic strengths and phases, so every number is a different, repeatable
 * timbre. WAVE MODIFIER morphs towards the next number's wave and, past
 * the middle, sharpens the result. NOISE blends in noise that follows the
 * envelope. FILTER is a low-pass over it all.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

#define DNA_TAB 512
#define DNA_HARM 16
enum { dna_FILTER, dna_NUMBER, dna_MODIFIER, dna_NOISE, dna_LEVEL, dna_A, dna_D, dna_S, dna_R, dna_GLIDE, dna_MODE, dna_COUNT };
static const pk_param_info dna_params[dna_COUNT] = {
    {"filter", "FILTER", "Hz", 60.f, 16000.f, 8000.f, PK_PARAM_LOG},
    {"number", "WAVE NUMBER", "", 0.f, 99.f, 7.f, PK_PARAM_STEPPED},
    {"modifier", "WAVE MODIFIER", "", 0.f, 1.f, 0.f, 0},
    {"noise", "NOISE", "", 0.f, 1.f, 0.f, 0},
    PK_POLY_PARAMS(3.f, 900.f, 0.7f, 300.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[dna_COUNT];
    pk_poly poly;
    float tab[DNA_TAB + 1];
    float made_for[2]; /* number and modifier the table holds */
    float ph[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES];
    uint32_t rng;
} dna;
/* the harmonics a number grows into */
static void dna_genes(int number, float *amp, float *phase) {
    uint32_t s = 0x9E3779B9u ^ (uint32_t)(number + 1) * 2654435761u;
    for (int h = 0; h < DNA_HARM; h++) {
        float r = 0.5f + 0.5f * pk_noise(&s), q = 0.5f + 0.5f * pk_noise(&s);
        amp[h] = h == 0 ? 1.f : r * r / (1.f + 0.35f * (float)h);
        phase[h] = q;
    }
}
static void dna_build(dna *m) {
    int n = (int)(m->p[dna_NUMBER] + 0.5f);
    float mod = m->p[dna_MODIFIER];
    float a0[DNA_HARM], p0[DNA_HARM], a1[DNA_HARM], p1[DNA_HARM];
    dna_genes(n, a0, p0);
    dna_genes((n + 1) % 100, a1, p1);
    float blend = fminf(1.f, mod * 2.f), sharp = fmaxf(0.f, mod * 2.f - 1.f);
    float top = 1e-6f;
    for (int i = 0; i <= DNA_TAB; i++) {
        float x = (float)i / DNA_TAB, y = 0.f;
        for (int h = 0; h < DNA_HARM; h++) {
            float a = a0[h] + (a1[h] - a0[h]) * blend, ph = p0[h] + (p1[h] - p0[h]) * blend;
            a *= 1.f + sharp * (float)h * 0.25f;
            y += a * sinf(2.f * (float)M_PI * ((float)(h + 1) * x + ph));
        }
        m->tab[i] = y;
        if (fabsf(y) > top) top = fabsf(y);
    }
    for (int i = 0; i <= DNA_TAB; i++) m->tab[i] /= top;
    m->made_for[0] = m->p[dna_NUMBER];
    m->made_for[1] = mod;
}
static void dna_init(dna *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->f, 0, sizeof(m->f));
    m->rng = 0x51ED270Bu;
    m->made_for[0] = -1.f;
}
static void dna_start(dna *m, int i, int fresh) {
    if (fresh) {
        m->ph[i] = 0.f;
        memset(&m->f[i], 0, sizeof(m->f[i]));
    }
}
static void dna_process(void *self, float *io, int frames) {
    dna *m = (dna *)self;
    if (m->made_for[0] != m->p[dna_NUMBER] || m->made_for[1] != m->p[dna_MODIFIER]) dna_build(m);
    PK_POLY_ENV(dna, m, env);
    const float nz = m->p[dna_NOISE], amp = PK_POLY_LEVEL(dna, m) * 0.4f;
    const float g = pk_svf_g(m->p[dna_FILTER], m->sr), k = pk_svf_k(0.1f);
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d = pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(dna, m), frames)) / m->sr;
        if (d > 0.45f) d = 0.45f;
        for (int i = 0; i < frames; i++) {
            float x = m->ph[vi] * DNA_TAB;
            int j = (int)x;
            float t = m->tab[j] + (m->tab[j + 1] - m->tab[j]) * (x - (float)j);
            t = t * (1.f - nz) + pk_noise(&m->rng) * nz;
            t = pk_svf_run(&m->f[vi], t, g, k, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += t * e;
            io[2 * i + 1] += t * e;
            m->ph[vi] += d;
            if (m->ph[vi] >= 1.f) m->ph[vi] -= 1.f;
        }
    }
}
PK_POLY_MODULE(dna, "dna", "DNA")
