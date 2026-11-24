/* stage.c -- where a player stands in the hall (library pk_stage)
 *
 * Put one on a channel after its instrument and the player stands somewhere:
 * DISTANCE from the front of the stage to the back of the hall, SIDE from
 * stage left to stage right, and WALLS for what the room is made of (0: a
 * draped tent, 1: bare stone).
 *
 * What changes with distance is what an ear uses to judge it: the direct
 * sound gets quieter and duller (the air takes the highs first), the first
 * echoes off the floor and walls arrive sooner after it and nearly as loud,
 * and the player narrows to a point. Up close the echoes are late and faint
 * and the player is wide. SIDE moves the player by the arrival time and
 * level at each ear (as a head hears it), not only by level as a pan does,
 * and the walls nearest a player answer loudest.
 *
 * The direct sound is never delayed, so a band of players at different
 * distances stays in time. Six early reflections; the long tail is the hall's
 * reverb, on a send.
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

#define ST_LINE 4096
#define ST_TAPS 6
enum { ST_DISTANCE, ST_SIDE, ST_WALLS, ST_COUNT };
static const pk_param_info stage_params[ST_COUNT] = {
    {"distance", "DISTANCE", "", 0.f, 1.f, 0.3f, 0},
    {"side", "SIDE", "", -1.f, 1.f, 0.f, 0},
    {"walls", "WALLS", "", 0.f, 1.f, 0.5f, 0},
};

typedef struct {
    float sr, p[ST_COUNT];
    float line[ST_LINE];
    int w;
    float air, refl_lp[2]; /* the air's lowpass; the walls' lowpass per ear */
    float sm[ST_COUNT];           /* the controls, smoothed (no zipper as a player walks) */
    int primed;
} stage;

static void *stage_create(const pk_ctx *ctx) {
    stage *m = (stage *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < ST_COUNT; i++) m->p[i] = stage_params[i].def;
    return m;
}
static void stage_destroy(void *self) { free(self); }
static void stage_reset(void *self) {
    stage *m = (stage *)self;
    float sr = m->sr, p[ST_COUNT];
    memcpy(p, m->p, sizeof(p));
    memset(m, 0, sizeof(*m));
    m->sr = sr;
    memcpy(m->p, p, sizeof(p));
}
static void stage_set_param(void *self, int i, float v) {
    if (i >= 0 && i < ST_COUNT) ((stage *)self)->p[i] = v;
}
static inline float st_tap(const stage *m, float d) {
    float rp = (float)m->w - d;
    while (rp < 0.f) rp += ST_LINE;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return m->line[i0 & (ST_LINE - 1)] * (1.f - fr) + m->line[(i0 + 1) & (ST_LINE - 1)] * fr;
}

/* each reflection: its delay up close and far off (ms), the ear it reaches first (0 left, 1 right) */
static const float st_near_ms[ST_TAPS] = {11.f, 17.f, 23.f, 29.f, 37.f, 43.f};
static const float st_far_ms[ST_TAPS] = {3.1f, 4.7f, 6.9f, 8.3f, 11.3f, 13.9f};
static const float st_gain[ST_TAPS] = {0.8f, 0.72f, 0.6f, 0.55f, 0.45f, 0.4f};
static const int st_ear[ST_TAPS] = {0, 1, 1, 0, 0, 1};

static void stage_process(void *self, float *io, int frames) {
    stage *m = (stage *)self;
    if (!m->primed) {
        memcpy(m->sm, m->p, sizeof(m->sm));
        m->primed = 1;
    }
    const float glide = 1.f - expf(-1.f / (0.05f * m->sr));
    const float ms = m->sr / 1000.f;
    for (int i = 0; i < frames; i++) {
        for (int k = 0; k < ST_COUNT; k++) m->sm[k] += (m->p[k] - m->sm[k]) * glide;
        const float dist = clampf(m->sm[ST_DISTANCE], 0.f, 1.f);
        const float side = clampf(m->sm[ST_SIDE], -1.f, 1.f);
        const float walls = clampf(m->sm[ST_WALLS], 0.f, 1.f);

        float l = io[2 * i], r = io[2 * i + 1];
        float mid = 0.5f * (l + r), wide = 0.5f * (l - r);

        /* the direct sound: quieter and duller with distance, never later */
        float air_hz = 16000.f * (1.f - dist) * (1.f - dist) + 3800.f;
        float ak = 1.f - expf(-2.f * (float)M_PI * air_hz / m->sr);
        m->air += (mid - m->air) * ak;
        m->line[m->w] = m->air;
        float direct = m->air * (1.f / (1.f + 1.6f * dist));

        /* SIDE by the ears: the far ear hears it up to 0.6 ms later and softer;
           a distant player is a narrower point */
        float s = side * (1.f - 0.45f * dist);
        float itd = fabsf(s) * 0.6f * ms;
        float near_g = 1.f + 0.25f * fabsf(s), far_g = 1.f - 0.55f * fabsf(s);
        float late = st_tap(m, itd) * (1.f / (1.f + 1.6f * dist));
        float dl, dr;
        if (s >= 0.f) { /* stage right: the right ear first */
            dl = late * far_g;
            dr = direct * near_g;
        } else {
            dl = direct * near_g;
            dr = late * far_g;
        }
        /* the first echoes: sooner and stronger as the player steps back */
        float rl = 0.f, rr = 0.f;
        float refl = (0.12f + 0.5f * dist) * (0.35f + 0.65f * walls);
        for (int t = 0; t < ST_TAPS; t++) {
            float d_ms = st_near_ms[t] + (st_far_ms[t] - st_near_ms[t]) * dist;
            float x = st_tap(m, d_ms * ms) * st_gain[t] * refl;
            /* the wall on the player's side answers louder */
            float lean = st_ear[t] ? 1.f + 0.4f * side : 1.f - 0.4f * side;
            if (st_ear[t]) rr += x * lean;
            else rl += x * lean;
        }
        float wk = 1.f - expf(-2.f * (float)M_PI * (1800.f + 6000.f * walls) / m->sr);
        m->refl_lp[0] += (rl - m->refl_lp[0]) * wk;
        m->refl_lp[1] += (rr - m->refl_lp[1]) * wk;

        /* a stereo source (a section) keeps most of its width, a little less further back */
        float keep = wide * (1.f - 0.6f * dist) * (1.f - 0.4f * fabsf(side));
        io[2 * i] = dl + m->refl_lp[0] + keep;
        io[2 * i + 1] = dr + m->refl_lp[1] - keep;
        m->w = (m->w + 1) & (ST_LINE - 1);
    }
}
static const pk_module_desc stage_desc = {PK_ABI_VERSION, "stage", "Stage", PK_EFFECT, ST_COUNT,
                                          stage_params, stage_create, stage_destroy,
                                          stage_reset, stage_set_param, stage_process,
                                          NULL, NULL, NULL};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &stage_desc : NULL; }
