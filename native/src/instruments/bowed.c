/* bowed.c -- the bowed instrument (library pk_bowed)
 *
 * A string pulled by a bow. The string is two delay lines, nut side and
 * bridge side of the bow; where the bow touches, friction grips the string
 * while their speeds are close and lets it slip when they are not (stick
 * and slip), which is what keeps a bowed note sounding. BOW PRESSURE is how
 * hard the bow presses: too little and it whistles in harmonics, too much
 * and it scratches. BOW SPEED is how fast it moves (louder and brighter).
 * POSITION is where it crosses the string, from near the bridge (glassy,
 * sul ponticello) to over the fingerboard (soft). BODY is the wooden box's
 * resonance.
 *
 * A player's left hand is never still: each note drifts a little and grows
 * a slow vibrato after its first quarter second (pk_wave.h's player).
 *
 * readouts: 0 how fast the loudest voice's bow moves (0..1), 1 its level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"
#include "pk_wave.h"

#define BOW_LEN 4096
enum { bowed_PRESSURE, bowed_SPEED, bowed_POSITION, bowed_BODY, bowed_LEVEL, bowed_A, bowed_D, bowed_S, bowed_R,
       bowed_GLIDE, bowed_MODE, bowed_COUNT };
static const pk_param_info bowed_params[bowed_COUNT] = {
    {"pressure", "BOW PRESSURE", "", 0.f, 1.f, 0.5f, 0},
    {"speed", "BOW SPEED", "", 0.f, 1.f, 0.6f, 0},
    {"position", "POSITION", "", 0.f, 1.f, 0.3f, 0},
    {"body", "BODY", "", 0.f, 1.f, 0.5f, 0},
    PK_POLY_PARAMS(120.f, 300.f, 1.f, 180.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[bowed_COUNT];
    pk_poly poly;
    float neck[PK_POLY_VOICES][BOW_LEN], bridge[PK_POLY_VOICES][BOW_LEN];
    int w[PK_POLY_VOICES];
    float lp[PK_POLY_VOICES];
    pk_svf body[3][2];
    pk_drift drift[PK_POLY_VOICES];
    float show[2];
} bowed;
static void bowed_init(bowed *m) {
    memset(m->neck, 0, sizeof(m->neck));
    memset(m->bridge, 0, sizeof(m->bridge));
    memset(m->w, 0, sizeof(m->w));
    memset(m->lp, 0, sizeof(m->lp));
    memset(m->body, 0, sizeof(m->body));
    m->show[0] = m->show[1] = 0.f;
}
static void bowed_start(bowed *m, int i, int fresh) {
    pk_drift_start(&m->drift[i], 0xB0E5u * (uint32_t)(i + 1));
    if (fresh) {
        memset(m->neck[i], 0, sizeof(m->neck[i]));
        memset(m->bridge[i], 0, sizeof(m->bridge[i]));
        m->lp[i] = 0.f;
    }
}
static inline float bow_tap(const float *b, int w, float d) {
    float rp = (float)w - d;
    while (rp < 0.f) rp += BOW_LEN;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return b[i0 & (BOW_LEN - 1)] * (1.f - fr) + b[(i0 + 1) & (BOW_LEN - 1)] * fr;
}
static void bowed_process(void *self, float *io, int frames) {
    bowed *m = (bowed *)self;
    PK_POLY_ENV(bowed, m, env);
    const float slope = 5.f - 4.f * m->p[bowed_PRESSURE];   /* harder pressure: a wider grip */
    const float speed = 0.05f + 0.25f * m->p[bowed_SPEED];
    const float beta = 0.04f + 0.3f * (1.f - m->p[bowed_POSITION]) * 0.5f + 0.02f;
    const float amp = PK_POLY_LEVEL(bowed, m) * 1.6f;
    float mix[64];
    float loud = 0.f, bow_show = 0.f;
    for (int done = 0; done < frames; done += 64) {
        const int n = frames - done < 64 ? frames - done : 64;
        memset(mix, 0, sizeof(mix));
        for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
            pk_voice *v = &m->poly.v[vi];
            if (pk_voice_idle(v)) continue;
            float hand = 0.f;
            for (int k = 0; k < n; k++) hand = pk_drift_step(&m->drift[vi], m->sr, 0.3f, 0.1f, 5.3f);
            const float hz = pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(bowed, m), n) + hand);
            float total = clampf(m->sr / hz - 2.f, 8.f, (float)BOW_LEN - 4.f);
            float lb = clampf(total * beta, 1.f, total - 1.f), ln = total - lb;
            for (int i = 0; i < n; i++) {
                float e = pk_voice_adsr(v, &env) * v->vel;
                float bow_v = speed * e;
                /* waves arriving at the bow from each side, each turned back at its end */
                float from_neck = -bow_tap(m->neck[vi], m->w[vi], ln);
                float b = bow_tap(m->bridge[vi], m->w[vi], lb);
                m->lp[vi] += (b - m->lp[vi]) * 0.6f; /* the bridge takes a little top away */
                float from_bridge = -0.995f * m->lp[vi];
                float dv = bow_v - (from_neck + from_bridge);
                float f = powf(fabsf(dv * slope) + 0.75f, -4.f); /* friction: grips at small differences */
                f = clampf(f, 0.01f, 0.98f);
                float push = dv * f;
                m->neck[vi][m->w[vi]] = from_bridge + push;
                m->bridge[vi][m->w[vi]] = from_neck + push;
                m->w[vi] = (m->w[vi] + 1) & (BOW_LEN - 1);
                mix[i] += from_bridge * amp;
                if (fabsf(from_bridge) > loud) {
                    loud = fabsf(from_bridge);
                    bow_show = bow_v / 0.3f;
                }
            }
        }
        /* the body: three wooden resonances under the string */
        static const float body_hz[3] = {280.f, 460.f, 2900.f};
        const float bd = m->p[bowed_BODY], bk = pk_svf_k(0.75f);
        float bg[3];
        for (int k = 0; k < 3; k++) bg[k] = pk_svf_g(body_hz[k], m->sr);
        for (int i = 0; i < n; i++) {
            float x = mix[i], y = x * (1.f - 0.5f * bd);
            for (int k = 0; k < 3; k++) {
                float band;
                pk_svf_run(&m->body[k][0], x, bg[k], bk, &band, NULL);
                y += band * bd * 0.6f;
            }
            io[2 * (done + i)] += y;
            io[2 * (done + i) + 1] += y;
        }
    }
    m->show[0] = fminf(1.f, bow_show);
    m->show[1] = fminf(1.f, loud * 4.f);
}
static float bowed_readout(void *self, int what) {
    bowed *m = (bowed *)self;
    return what >= 0 && what < 2 ? m->show[what] : 0.f;
}
PK_POLY_MODULE_READOUT(bowed, "bowed", "Bowed")
