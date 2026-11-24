/* ensemble.c -- one player made a section (library pk_ensemble)
 *
 * A single synthesised voice sounds like one machine playing: every note
 * exactly in tune and exactly on time, from one point. A section of real
 * players never is. ENSEMBLE turns one voice into PLAYERS players: each
 * comes in a few milliseconds early or late, sits a few cents off and
 * wanders about there, plays a little louder or softer and a little
 * brighter or duller, and stands somewhere else across the stage (SPREAD).
 * LOOSE is how unalike they are: a drilled band, or a village one.
 *
 * It is not a chorus effect: no regular sweep, no shimmer; the players'
 * wander is slow and random, as people's is. One player (PLAYERS 1) passes
 * the voice through untouched. The section is balanced to sound as loud
 * as the soloist did.
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

#define EN_LINE 8192
#define EN_MAX 6
enum { EN_PLAYERS, EN_SPREAD, EN_LOOSE, EN_COUNT };
static const pk_param_info ensemble_params[EN_COUNT] = {
    {"players", "PLAYERS", "", 1.f, 6.f, 1.f, PK_PARAM_STEPPED},
    {"spread", "SPREAD", "", 0.f, 1.f, 0.6f, 0},
    {"loose", "LOOSE", "", 0.f, 1.f, 0.5f, 0},
};

typedef struct {
    float late;            /* how far behind (or ahead of) the beat this player sits, 0..1 */
    float pitch;           /* where they sit in tune, -1..1 */
    float wander, target;  /* their slow drift about it */
    int count;
    float gain, tone, lp;  /* louder or softer, brighter or duller */
    float place;           /* across the stage, -1..1 */
} en_player;

typedef struct {
    float sr, p[EN_COUNT];
    float line[EN_LINE];
    int w;
    en_player pl[EN_MAX];
    float players_sm;
    uint32_t rng;
} ensemble;

static void en_seat(ensemble *m) {
    /* the same section every time: seats fixed by their number */
    static const float late[EN_MAX] = {0.f, 0.55f, 0.25f, 0.85f, 0.4f, 0.7f};
    static const float pitch[EN_MAX] = {0.f, 0.7f, -0.6f, 0.25f, -0.9f, 0.5f};
    static const float place[EN_MAX] = {0.f, -0.8f, 0.75f, -0.35f, 0.4f, -1.f};
    static const float gain[EN_MAX] = {1.f, 0.86f, 0.92f, 0.8f, 0.88f, 0.78f};
    static const float tone[EN_MAX] = {1.f, 0.75f, 0.9f, 0.6f, 0.82f, 0.68f};
    for (int k = 0; k < EN_MAX; k++) {
        en_player *p = &m->pl[k];
        p->late = late[k];
        p->pitch = pitch[k];
        p->place = place[k];
        p->gain = gain[k];
        p->tone = tone[k];
        p->wander = p->target = 0.f;
        p->count = 0;
        p->lp = 0.f;
    }
}

static void *ensemble_create(const pk_ctx *ctx) {
    ensemble *m = (ensemble *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < EN_COUNT; i++) m->p[i] = ensemble_params[i].def;
    m->rng = 0xE5E3u;
    en_seat(m);
    m->players_sm = 1.f;
    return m;
}
static void ensemble_destroy(void *self) { free(self); }
static void ensemble_reset(void *self) {
    ensemble *m = (ensemble *)self;
    memset(m->line, 0, sizeof(m->line));
    m->w = 0;
    m->rng = 0xE5E3u;
    en_seat(m);
    m->players_sm = (float)(int)(m->p[EN_PLAYERS] + 0.5f);
}
static void ensemble_set_param(void *self, int i, float v) {
    if (i >= 0 && i < EN_COUNT) ((ensemble *)self)->p[i] = v;
}

static inline float en_tap(const ensemble *m, float d) {
    float rp = (float)m->w - d;
    while (rp < 0.f) rp += EN_LINE;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return m->line[i0 & (EN_LINE - 1)] * (1.f - fr) + m->line[(i0 + 1) & (EN_LINE - 1)] * fr;
}

static void ensemble_process(void *self, float *io, int frames) {
    ensemble *m = (ensemble *)self;
    const int want = (int)(m->p[EN_PLAYERS] + 0.5f);
    const float spread = clampf(m->p[EN_SPREAD], 0.f, 1.f), loose = clampf(m->p[EN_LOOSE], 0.f, 1.f);
    const float ms = m->sr / 1000.f;
    const float glide = 1.f - expf(-1.f / (0.1f * m->sr));
    if (want <= 1 && m->players_sm < 1.001f) {
        /* a soloist: through untouched, the line kept so a section can join cleanly */
        for (int i = 0; i < frames; i++) {
            m->line[m->w] = 0.5f * (io[2 * i] + io[2 * i + 1]);
            m->w = (m->w + 1) & (EN_LINE - 1);
        }
        m->players_sm = 1.f;
        return;
    }
    /* each player's delay: their lateness (2-30 ms), plus a wander that bends
       their pitch a few cents (a delay moving at r samples/s detunes by r/sr) */
    const float base = 2.f * ms, late_ms = (6.f + 22.f * loose) * ms;
    const float cents = 2.f + 10.f * loose;                  /* how far out of tune, at most */
    const float wander_k = 1.f / (0.6f * m->sr);             /* the drift's smoothing */
    for (int i = 0; i < frames; i++) {
        m->players_sm += ((float)want - m->players_sm) * glide;
        float l = io[2 * i], r = io[2 * i + 1];
        float mid = 0.5f * (l + r);
        m->line[m->w] = mid;
        /* the first player is the voice itself, in the middle: one of the section, not its leader */
        float w0 = 1.f - 0.4f * clampf(m->players_sm - 1.f, 0.f, 1.f);
        float outl = l * w0, outr = r * w0, total = w0 * w0;
        for (int k = 1; k < EN_MAX; k++) {
            float on = clampf(m->players_sm - (float)k, 0.f, 1.f); /* players join and leave smoothly */
            en_player *p = &m->pl[k];
            if (--p->count <= 0) { /* a new place to wander toward, now and then */
                p->target = p->pitch + 0.6f * pk_noise(&m->rng);
                p->count = (int)(m->sr * (0.7f + 0.8f * (0.5f + 0.5f * pk_noise(&m->rng))));
            }
            p->wander += (p->target - p->wander) * wander_k;
            /* detune as a slowly moving delay: integrate the pitch offset into the delay */
            float detune = p->wander * cents / 1200.f * 0.6931f;   /* ratio - 1, about */
            p->late += -detune / late_ms;                          /* the delay drifts as the pitch is off */
            if (p->late < 0.05f || p->late > 1.f) {                /* kept within the player's reach */
                p->late = clampf(p->late, 0.05f, 1.f);
                p->target = -p->target;
            }
            if (on <= 0.f) continue;
            float x = en_tap(m, base + p->late * late_ms);
            p->lp += (x - p->lp) * (0.35f + 0.6f * p->tone);   /* a duller or brighter player */
            x = p->lp * p->gain * on;
            float pan = p->place * spread;                     /* equal power across the stage */
            float gl = sqrtf(0.5f * (1.f - pan)), gr = sqrtf(0.5f * (1.f + pan));
            outl += x * gl * 1.4142f;
            outr += x * gr * 1.4142f;
            total += on * p->gain * p->gain;
        }
        /* as loud as the soloist: players add up as unlike voices do */
        float norm = 1.f / sqrtf(total);
        io[2 * i] = outl * norm;
        io[2 * i + 1] = outr * norm;
        m->w = (m->w + 1) & (EN_LINE - 1);
    }
}

static const pk_module_desc ensemble_desc = {PK_ABI_VERSION, "ensemble", "Ensemble", PK_EFFECT, EN_COUNT,
                                             ensemble_params, ensemble_create, ensemble_destroy, ensemble_reset,
                                             ensemble_set_param, ensemble_process, NULL, NULL, NULL};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &ensemble_desc : NULL; }
