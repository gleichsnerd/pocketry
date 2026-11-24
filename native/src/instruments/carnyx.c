/* carnyx.c -- the carnyx, a war horn (library pk_carnyx)
 *
 * A long bronze tube held upright so its mouth, cast as a beast's head,
 * sounds over the heads of an army. Lips buzz at the bottom as in any brass;
 * what makes this one is the head. GROWL is the lips not quite locking: the
 * note keeps falling into the octave below and climbing out (period
 * doubling), a rough snarl under the tone. RATTLE is the loose tongue in the
 * beast's mouth buzzing against its jaws when blown hard. HEAD is how big
 * the head is: small and bright, or a great hollow throat. Louder blows are
 * much brighter, as with every brass.
 *
 * readouts: 0 the loudest voice's brightness (0..1), 1 its level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { carnyx_GROWL, carnyx_RATTLE, carnyx_HEAD, carnyx_BLARE, carnyx_LEVEL, carnyx_A, carnyx_D, carnyx_S,
       carnyx_R, carnyx_GLIDE, carnyx_MODE, carnyx_COUNT };
static const pk_param_info carnyx_params[carnyx_COUNT] = {
    {"growl", "GROWL", "", 0.f, 1.f, 0.35f, 0},
    {"rattle", "RATTLE", "", 0.f, 1.f, 0.3f, 0},
    {"head", "HEAD", "", 0.f, 1.f, 0.5f, 0},
    {"blare", "BLARE", "", 0.f, 1.f, 0.5f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.7f, 0},
    PK_ENV_PARAMS(90.f, 400.f, 0.85f, 350.f),
    PK_GLIDE_PARAM,
    {"play_mode", "PLAY MODE", "POLY|MONO|LEGATO", 0.f, 2.f, 2.f, PK_PARAM_STEPPED},
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[carnyx_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES], wander[PK_POLY_VOICES], snarl[PK_POLY_VOICES];
    pk_svf lip[PK_POLY_VOICES][2], throat[PK_POLY_VOICES][2];
    float hp[PK_POLY_VOICES], tongue_hp, tongue_lp;
    uint32_t rng;
    float show[2];
} carnyx;
static void carnyx_init(carnyx *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->wander, 0, sizeof(m->wander));
    memset(m->snarl, 0, sizeof(m->snarl));
    memset(m->lip, 0, sizeof(m->lip));
    memset(m->throat, 0, sizeof(m->throat));
    memset(m->hp, 0, sizeof(m->hp));
    m->tongue_hp = m->tongue_lp = 0.f;
    m->rng = 0xCA21u;
    m->show[0] = m->show[1] = 0.f;
}
static void carnyx_start(carnyx *m, int i, int fresh) {
    if (fresh) {
        m->ph[i] = m->wander[i] = m->snarl[i] = m->hp[i] = 0.f;
        memset(m->lip[i], 0, sizeof(m->lip[i]));
        memset(m->throat[i], 0, sizeof(m->throat[i]));
    }
}
static void carnyx_process(void *self, float *io, int frames) {
    carnyx *m = (carnyx *)self;
    PK_POLY_ENV(carnyx, m, env);
    const float growl = m->p[carnyx_GROWL], rattle = m->p[carnyx_RATTLE], head = m->p[carnyx_HEAD];
    const float blare = m->p[carnyx_BLARE];
    const float amp = PK_POLY_LEVEL(carnyx, m) * 0.32f;
    /* the head's throat: two resonances, lower and closer as it grows */
    const float t1 = pk_svf_g(520.f - 260.f * head, m->sr), t2 = pk_svf_g(1500.f - 600.f * head, m->sr);
    const float tk = pk_svf_k(0.6f), lk = pk_svf_k(0.05f);
    const float wander_k = 1.f - expf(-1.f / (0.09f * m->sr));
    const float hp_k = 1.f - expf(-2.f * (float)M_PI * 60.f / m->sr);
    const float tongue_hp = 1.f - expf(-2.f * (float)M_PI * 900.f / m->sr);
    const float tongue_lp = 1.f - expf(-2.f * (float)M_PI * 4200.f / m->sr);
    float loud = 0.f, glare = 0.f;
    float tongue_in[64];
    for (int done = 0; done < frames; done += 64) {
        const int n = frames - done < 64 ? frames - done : 64;
        memset(tongue_in, 0, sizeof(tongue_in));
        for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
            pk_voice *v = &m->poly.v[vi];
            if (pk_voice_idle(v)) continue;
            const float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(carnyx, m), n);
            float g = 0.f, b = 0.f;
            const float hz = pk_note_hz(note), dt = hz / m->sr;
            for (int i = 0; i < n; i++) {
                float e = pk_voice_adsr(v, &env) * (0.3f + 0.7f * v->vel);
                /* the lips not locking: a slow random weight on the octave below */
                m->wander[vi] += (0.5f + 0.5f * pk_noise(&m->rng) - m->wander[vi]) * wander_k;
                float sub = growl * (0.35f + 0.65f * m->wander[vi]) * e;
                float ph = m->ph[vi] + dt * 0.5f; /* runs at half the note: the octave below */
                ph -= floorf(ph);
                m->ph[vi] = ph;
                float ph2 = ph * 2.f - floorf(ph * 2.f);
                float x = pk_saw(ph2, dt);
                /* period doubling: every other cycle pushed and pulled */
                x += sub * (ph < 0.5f ? 0.8f : -0.8f) * (0.5f + 0.5f * x);
                if ((i & 7) == 0) {
                    b = e * e * (0.3f + 1.4f * blare);
                    g = pk_svf_g(fminf(hz * (1.4f + 14.f * b), 0.45f * m->sr), m->sr);
                }
                x = pk_svf_run(&m->lip[vi][0], x, g, lk, NULL, NULL);
                x = pk_svf_run(&m->lip[vi][1], x, g, lk, NULL, NULL);
                float b1, b2;
                pk_svf_run(&m->throat[vi][0], x, t1, tk, &b1, NULL);
                pk_svf_run(&m->throat[vi][1], x, t2, tk, &b2, NULL);
                float y = x * 0.5f + 1.1f * b1 + 0.6f * b2;
                m->hp[vi] += (y - m->hp[vi]) * hp_k;
                y = pk_soft((y - m->hp[vi]) * e * 1.6f) * amp;
                tongue_in[i] += y * e;
                io[2 * (done + i)] += y;
                io[2 * (done + i) + 1] += y;
                if (fabsf(y) > loud) {
                    loud = fabsf(y);
                    glare = b;
                }
            }
        }
        if (rattle > 0.f)
            for (int i = 0; i < n; i++) { /* the tongue: it only buzzes when the head is driven hard */
                float x = tongue_in[i];
                float th = 0.12f;
                float r = fabsf(x) > th ? (x > 0.f ? x - th : x + th) * 6.f : 0.f;
                r = pk_soft(r);
                m->tongue_hp += (r - m->tongue_hp) * tongue_hp;
                float rr = r - m->tongue_hp;
                m->tongue_lp += (rr - m->tongue_lp) * tongue_lp;
                float y = m->tongue_lp * rattle * 0.45f;
                io[2 * (done + i)] += y;
                io[2 * (done + i) + 1] += y;
            }
    }
    m->show[0] = fminf(1.f, glare);
    m->show[1] = fminf(1.f, loud * 2.f);
}
static float carnyx_readout(void *self, int what) {
    carnyx *m = (carnyx *)self;
    return what >= 0 && what < 2 ? m->show[what] : 0.f;
}
PK_POLY_MODULE_READOUT(carnyx, "carnyx", "Carnyx")
