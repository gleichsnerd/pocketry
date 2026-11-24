/* shawm.c -- shawms and crumhorns (library pk_shawm)
 *
 * The double reeds of town bands and church processions. A reed held in the
 * lips (a shawm) opens into a wide cone: every harmonic, loud enough for an
 * outdoor wedding. A reed under a cap (a crumhorn) sits in a narrow
 * cylinder: odd harmonics only, a soft, comic buzz. BORE picks which. BITE
 * is how hard the reed is pinched (brighter, rasping), SIZE how big the
 * instrument is (its resonances lower and rounder: from a treble to a
 * great bass), BREATH the air in the tone and how unsteadily the reed
 * speaks. As with a real reed, playing louder (velocity, the envelope)
 * also plays brighter.
 *
 * readouts: 0 the loudest voice's reed opening (0..1), 1 its level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { shawm_BORE, shawm_BITE, shawm_SIZE, shawm_BREATH, shawm_LEVEL, shawm_A, shawm_D, shawm_S, shawm_R,
       shawm_GLIDE, shawm_MODE, shawm_COUNT };
static const pk_param_info shawm_params[shawm_COUNT] = {
    {"bore", "BORE", "SHAWM|CRUMHORN", 0.f, 1.f, 0.f, PK_PARAM_STEPPED},
    {"bite", "BITE", "", 0.f, 1.f, 0.5f, 0},
    {"size", "SIZE", "", 0.f, 1.f, 0.4f, 0},
    {"breath", "BREATH", "", 0.f, 1.f, 0.25f, 0},
    PK_POLY_PARAMS(30.f, 250.f, 0.85f, 90.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[shawm_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES], jit[PK_POLY_VOICES];
    pk_svf tone[PK_POLY_VOICES], form[PK_POLY_VOICES][3];
    float hp[PK_POLY_VOICES];
    uint32_t rng;
    float show[2];
} shawm;
static void shawm_init(shawm *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->jit, 0, sizeof(m->jit));
    memset(m->tone, 0, sizeof(m->tone));
    memset(m->form, 0, sizeof(m->form));
    memset(m->hp, 0, sizeof(m->hp));
    m->rng = 0x5AA7u;
    m->show[0] = m->show[1] = 0.f;
}
static void shawm_start(shawm *m, int i, int fresh) {
    if (fresh) {
        m->ph[i] = m->jit[i] = m->hp[i] = 0.f;
        memset(&m->tone[i], 0, sizeof(m->tone[i]));
        memset(m->form[i], 0, sizeof(m->form[i]));
    }
}
static void shawm_process(void *self, float *io, int frames) {
    shawm *m = (shawm *)self;
    PK_POLY_ENV(shawm, m, env);
    const int capped = m->p[shawm_BORE] > 0.5f;
    const float bite = m->p[shawm_BITE], size = m->p[shawm_SIZE], breath = m->p[shawm_BREATH];
    const float amp = PK_POLY_LEVEL(shawm, m) * (capped ? 0.3f : 0.55f);
    /* the bore's resonances: lower and closer together as the instrument grows */
    const float sz = powf(2.f, -1.6f * size);
    const float fhz[3] = {capped ? 750.f * sz + 250.f : 1250.f * sz + 300.f, 2400.f * sz + 500.f, 3800.f * sz + 900.f};
    const float fgain[3] = {capped ? 0.9f : 1.1f, capped ? 0.35f : 0.75f, 0.3f + 0.4f * bite};
    float fg[3];
    for (int k = 0; k < 3; k++) fg[k] = pk_svf_g(fhz[k], m->sr);
    const float fk = pk_svf_k(0.6f), tk = pk_svf_k(0.15f);
    const float jit_k = 1.f - expf(-1.f / (0.03f * m->sr));
    const float hp_k = 1.f - expf(-2.f * (float)M_PI * 90.f / m->sr);
    float loud = 0.f, open = 0.f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        const float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(shawm, m), frames);
        float tg = 0.f, hz = pk_note_hz(note), dt = hz / m->sr;
        for (int i = 0; i < frames; i++) {
            float e = pk_voice_adsr(v, &env) * (0.35f + 0.65f * v->vel);
            /* a reed wavers: a slow random drift in pitch, more with BREATH */
            m->jit[vi] += (pk_noise(&m->rng) - m->jit[vi]) * jit_k;
            if ((i & 7) == 0) { /* the pitch and the reed's filter, every eight samples */
                hz = pk_note_hz(note + m->jit[vi] * (0.04f + 0.25f * breath));
                dt = hz / m->sr;
                float bright = hz * (3.f + 22.f * bite * bite + 10.f * e * e);
                tg = pk_svf_g(fminf(bright, 0.45f * m->sr), m->sr);
            }
            m->ph[vi] += dt;
            m->ph[vi] -= floorf(m->ph[vi]);
            float x = capped ? pk_pulse(m->ph[vi], dt, 0.5f) : 0.7f * pk_saw(m->ph[vi], dt) + 0.3f * pk_pulse(m->ph[vi], dt, 0.2f);
            /* louder and harder bitten: the reed closes sharper, the top comes up */
            x = pk_svf_run(&m->tone[vi], x, tg, tk, NULL, NULL);
            x += breath * 0.25f * e * pk_noise(&m->rng);
            float y = 0.35f * x;
            for (int k = 0; k < 3; k++) {
                float b;
                pk_svf_run(&m->form[vi][k], x, fg[k], fk, &b, NULL);
                y += fgain[k] * b;
            }
            m->hp[vi] += (y - m->hp[vi]) * hp_k; /* a small bore carries little fundamental */
            y = pk_soft((y - 0.6f * m->hp[vi]) * e * (1.2f + bite)) * amp;
            io[2 * i] += y;
            io[2 * i + 1] += y;
            if (fabsf(y) > loud) {
                loud = fabsf(y);
                open = e;
            }
        }
    }
    m->show[0] = fminf(1.f, open);
    m->show[1] = fminf(1.f, loud * 2.f);
}
static float shawm_readout(void *self, int what) {
    shawm *m = (shawm *)self;
    return what >= 0 && what < 2 ? m->show[what] : 0.f;
}
PK_POLY_MODULE_READOUT(shawm, "shawm", "Shawm")
