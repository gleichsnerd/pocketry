/* cluster.c -- the cluster instrument (library pk_cluster)
 *
 * A stack of up to twelve saw waves per note. WAVE NUMBER is how many.
 * SPREAD is how far they are detuned from each other. UNITOR pulls each one
 * from its free detuning towards a chord of unisons, octaves and fifths, so
 * at the top the stack is a rich, locked organ-like tone. WAVE ENVELOPE
 * moves the spread during a note: below the middle it starts wide and
 * narrows, above it starts narrow and opens, over the envelope's DECAY.
 * Odd waves lean left, even right.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

#define CL_MAX 12
enum { cluster_NUMBER, cluster_WENV, cluster_SPREAD, cluster_UNITOR, cluster_LEVEL, cluster_A, cluster_D, cluster_S,
       cluster_R, cluster_GLIDE, cluster_MODE, cluster_COUNT };
static const pk_param_info cluster_params[cluster_COUNT] = {
    {"number", "WAVE NUMBER", "", 1.f, 12.f, 6.f, PK_PARAM_STEPPED},
    {"wave_env", "WAVE ENVELOPE", "", -1.f, 1.f, 0.f, 0},
    {"spread", "SPREAD", "", 0.f, 1.f, 0.35f, 0},
    {"unitor", "UNITOR", "", 0.f, 1.f, 0.f, 0},
    PK_POLY_PARAMS(5.f, 1500.f, 0.8f, 400.f),
};
/* each wave's free detune (-1..1 of SPREAD) and the chord tone UNITOR pulls it to, in semitones */
static const float cl_free[CL_MAX] = {0.f, 0.37f, -0.41f, 0.83f, -0.77f, 0.19f, -0.23f, 0.61f, -0.59f, 0.97f, -0.93f, 0.05f};
static const float cl_lock[CL_MAX] = {0.f, 12.f, -12.f, 7.f, 19.f, 0.f, 12.f, -5.f, 24.f, 7.f, -12.f, 0.f};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[cluster_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES][CL_MAX];
    float age[PK_POLY_VOICES]; /* seconds since the note began */
    uint32_t rng;
} cluster;
static void cluster_init(cluster *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->age, 0, sizeof(m->age));
    m->rng = 0x1234567u;
}
static void cluster_start(cluster *m, int i, int fresh) {
    m->age[i] = 0.f;
    if (fresh)
        for (int k = 0; k < CL_MAX; k++) m->ph[i][k] = 0.5f + 0.5f * pk_noise(&m->rng); /* no phasey attack */
}
static void cluster_process(void *self, float *io, int frames) {
    cluster *m = (cluster *)self;
    PK_POLY_ENV(cluster, m, env);
    const int n = (int)(m->p[cluster_NUMBER] + 0.5f);
    const float uni = m->p[cluster_UNITOR], we = m->p[cluster_WENV];
    const float amp = PK_POLY_LEVEL(cluster, m) * 0.5f / sqrtf((float)n);
    const float decay_s = m->p[cluster_D] * 0.001f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(cluster, m), frames);
        float t = fminf(1.f, m->age[vi] / fmaxf(0.01f, decay_s)); /* how far through the wave envelope */
        /* opening (we > 0): from narrow to SPREAD; closing (we < 0): from wide to SPREAD */
        float factor = we >= 0.f ? (1.f - we) + we * t : 1.f + (-we) * (1.f - t);
        float spread = m->p[cluster_SPREAD] * factor;
        float inc[CL_MAX], pan[CL_MAX];
        for (int k = 0; k < n; k++) {
            float semis = (1.f - uni) * cl_free[k] * spread * 0.6f + uni * cl_lock[k];
            inc[k] = pk_note_hz(note + semis) / m->sr;
            if (inc[k] > 0.45f) inc[k] = 0.45f;
            pan[k] = (k & 1) ? 0.3f : 0.7f;
        }
        for (int i = 0; i < frames; i++) {
            float g = pk_voice_adsr(v, &env) * v->vel * amp, l = 0.f, r = 0.f;
            for (int k = 0; k < n; k++) {
                float ph = m->ph[vi][k], x = pk_saw(ph, inc[k]);
                ph += inc[k];
                if (ph >= 1.f) ph -= 1.f;
                m->ph[vi][k] = ph;
                l += x * (1.f - pan[k]);
                r += x * pan[k];
            }
            io[2 * i] += l * g * 1.4f;
            io[2 * i + 1] += r * g * 1.4f;
        }
        m->age[vi] += (float)frames / m->sr;
    }
}
PK_POLY_MODULE(cluster, "cluster", "Cluster")
