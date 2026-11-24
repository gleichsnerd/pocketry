/* brass.c -- the bugle and its valved cousins (library pk_brass)
 *
 * Lips buzzing into a cup, a long tube, a flared bell. A bugle has no
 * valves: it can only play the natural harmonics of its tube, and so
 * PITCHES set to BUGLE moves every key to the nearest one, partials 2 to 12
 * of KEY (the tube's pedal note), tuned as nature tunes them: the fifth
 * partial a little flat, the seventh well flat. That is the sound of every
 * reveille, last post and charge. VALVES plays every key as written (a
 * cornet, a field trumpet, a horn).
 *
 * LIPS is how tight the embouchure is: brighter and edgier. As with any
 * brass, louder is brighter, much more than proportionally: a soft note is
 * nearly a sine, a hard one blares. BLAT is the attack: the lips catching,
 * a scoop up into the note with a burst of noise. MUTE pushes a straight
 * mute into the bell: thin, nasal, distant.
 *
 * readouts: 0 the loudest voice's brightness (0..1), 1 its level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { brass_PITCHES, brass_KEY, brass_LIPS, brass_BLAT, brass_MUTE, brass_LEVEL, brass_A, brass_D, brass_S, brass_R,
       brass_GLIDE, brass_MODE, brass_COUNT };
static const pk_param_info brass_params[brass_COUNT] = {
    {"pitches", "PITCHES", "BUGLE|VALVES", 0.f, 1.f, 0.f, PK_PARAM_STEPPED},
    {"key", "KEY", "note", 24.f, 48.f, 34.f, PK_PARAM_STEPPED},
    {"lips", "LIPS", "", 0.f, 1.f, 0.5f, 0},
    {"blat", "BLAT", "", 0.f, 1.f, 0.4f, 0},
    {"mute", "MUTE", "", 0.f, 1.f, 0.f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.7f, 0},
    PK_ENV_PARAMS(25.f, 300.f, 0.8f, 120.f),
    PK_GLIDE_PARAM,
    {"play_mode", "PLAY MODE", "POLY|MONO|LEGATO", 0.f, 2.f, 1.f, PK_PARAM_STEPPED},
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[brass_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES], scoop[PK_POLY_VOICES], age[PK_POLY_VOICES];
    pk_svf lip[PK_POLY_VOICES][2], bell[PK_POLY_VOICES], mute[PK_POLY_VOICES];
    float hp[PK_POLY_VOICES];
    uint32_t rng;
    float show[2];
} brass;
static void brass_init(brass *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->scoop, 0, sizeof(m->scoop));
    memset(m->age, 0, sizeof(m->age));
    memset(m->lip, 0, sizeof(m->lip));
    memset(m->bell, 0, sizeof(m->bell));
    memset(m->mute, 0, sizeof(m->mute));
    memset(m->hp, 0, sizeof(m->hp));
    m->rng = 0xB0661Eu;
    m->show[0] = m->show[1] = 0.f;
}
static void brass_start(brass *m, int i, int fresh) {
    if (fresh) {
        m->ph[i] = m->hp[i] = 0.f;
        memset(m->lip[i], 0, sizeof(m->lip[i]));
        memset(&m->bell[i], 0, sizeof(m->bell[i]));
        memset(&m->mute[i], 0, sizeof(m->mute[i]));
    }
    m->scoop[i] = 1.f; /* each note is tongued: the lips catch again */
    m->age[i] = 0.f;
}
/* the natural harmonic nearest to `note`, as a fractional note: partials 2..12 of `key` */
static float brass_partial(float note, float key) {
    float want = pk_note_hz(note), f0 = pk_note_hz(key);
    int best = 2;
    float err = 1e9f;
    for (int n = 2; n <= 12; n++) {
        float d = fabsf(logf(f0 * (float)n / want));
        if (d < err) {
            err = d;
            best = n;
        }
    }
    return key + 12.f * log2f((float)best);
}
static void brass_process(void *self, float *io, int frames) {
    brass *m = (brass *)self;
    PK_POLY_ENV(brass, m, env);
    const int bugle = m->p[brass_PITCHES] < 0.5f;
    const float key = floorf(m->p[brass_KEY] + 0.5f), lips = m->p[brass_LIPS], blat = m->p[brass_BLAT];
    const float mute = m->p[brass_MUTE];
    const float amp = PK_POLY_LEVEL(brass, m) * 0.5f * (1.f - 0.45f * mute);
    const float scoop_k = expf(-1.f / (0.035f * m->sr));
    const float bell_g = pk_svf_g(1150.f + 300.f * lips, m->sr), bell_k = pk_svf_k(0.45f);
    const float mute_g = pk_svf_g(1700.f, m->sr), mute_k = pk_svf_k(0.8f);
    const float lk = pk_svf_k(0.05f);
    const float hp_k = 1.f - expf(-2.f * (float)M_PI * 120.f / m->sr);
    float loud = 0.f, glare = 0.f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(brass, m), frames);
        if (bugle) note = brass_partial(note, key) + m->poly.bend;
        float g = 0.f, b = 0.f;
        for (int i = 0; i < frames; i++) {
            float e = pk_voice_adsr(v, &env) * (0.25f + 0.75f * v->vel);
            float sc = m->scoop[vi];
            m->scoop[vi] = sc > 1e-5f ? sc * scoop_k : 0.f;
            /* the scoop: starting under the note, the lips finding it */
            float hz = pk_note_hz(note - blat * 0.9f * sc);
            float dt = hz / m->sr;
            m->ph[vi] += dt;
            m->ph[vi] -= floorf(m->ph[vi]);
            float x = pk_saw(m->ph[vi], dt);
            /* brightness grows faster than loudness: the lips' buzz sharpens as they're driven
             * (the filter is retuned every eight samples: the tangent is the costly part) */
            if ((i & 7) == 0) {
                b = e * e * (0.2f + 1.5f * lips) + 0.6f * blat * sc;
                float cut = hz * (1.2f + 16.f * b);
                g = pk_svf_g(fminf(cut, 0.45f * m->sr), m->sr);
            }
            x = pk_svf_run(&m->lip[vi][0], x, g, lk, NULL, NULL);
            x = pk_svf_run(&m->lip[vi][1], x, g, lk, NULL, NULL);
            x += blat * sc * sc * 0.4f * pk_noise(&m->rng); /* the splat of air on the attack */
            float bb;
            pk_svf_run(&m->bell[vi], x, bell_g, bell_k, &bb, NULL);
            float y = x + 0.5f * bb;
            if (mute > 0.f) { /* a straight mute: the low end gone, a nasal peak */
                float mb;
                pk_svf_run(&m->mute[vi], y, mute_g, mute_k, &mb, NULL);
                m->hp[vi] += (y - m->hp[vi]) * hp_k;
                y = y * (1.f - mute) + mute * (1.6f * mb + 0.3f * (y - m->hp[vi]));
            }
            y = pk_soft(y * e * 1.4f) * amp;
            io[2 * i] += y;
            io[2 * i + 1] += y;
            if (fabsf(y) > loud) {
                loud = fabsf(y);
                glare = b;
            }
            m->age[vi] += 1.f;
        }
    }
    m->show[0] = fminf(1.f, glare);
    m->show[1] = fminf(1.f, loud * 2.f);
}
static float brass_readout(void *self, int what) {
    brass *m = (brass *)self;
    return what >= 0 && what < 2 ? m->show[what] : 0.f;
}
PK_POLY_MODULE_READOUT(brass, "brass", "Bugle")
