/* gramophone.c -- an old recording (library pk_gramophone)
 *
 * What a sound becomes on its way through an acoustic recording: one horn,
 * one needle, no microphone. MEDIUM picks the carrier: CYLINDER (wax, the
 * narrowest band, about 300 Hz to 2.5 kHz), DISC (shellac, a little
 * wider), or WIRELESS (a crystal set: narrow, with a whistle and fading).
 * The result is mono, as every such recording was.
 *
 * WEAR is the surface: hiss, crackle, and the tick of a scratch once a
 * revolution. WOW is the turntable or the clockwork motor wavering in
 * speed: a slow wow and a quick flutter. HORN is the acoustic horn's
 * resonances, the honk of the period. MIX blends with the clean sound
 * (1: all gramophone).
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

#define GR_LINE 4096
enum { GR_MEDIUM, GR_WEAR, GR_WOW, GR_HORN, GR_MIX, GR_COUNT };
static const pk_param_info gramophone_params[GR_COUNT] = {
    {"medium", "MEDIUM", "CYLINDER|DISC|WIRELESS", 0.f, 2.f, 1.f, PK_PARAM_STEPPED},
    {"wear", "WEAR", "", 0.f, 1.f, 0.35f, 0},
    {"wow", "WOW", "", 0.f, 1.f, 0.3f, 0},
    {"horn", "HORN", "", 0.f, 1.f, 0.5f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 1.f, 0},
};
typedef struct {
    float sr, p[GR_COUNT];
    float line[GR_LINE];
    int w;
    float wow_ph, flut_ph, rev_ph, fade_ph, whistle_ph;
    float click, click_lp, hiss_lp;
    pk_svf hp[2], lp[2], horn[2], click_f;
    uint32_t rng;
} gramophone;

static void *gramophone_create(const pk_ctx *ctx) {
    gramophone *m = (gramophone *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < GR_COUNT; i++) m->p[i] = gramophone_params[i].def;
    m->rng = 0x78E7u;
    return m;
}
static void gramophone_destroy(void *self) { free(self); }
static void gramophone_reset(void *self) {
    gramophone *m = (gramophone *)self;
    float sr = m->sr, p[GR_COUNT];
    memcpy(p, m->p, sizeof(p));
    memset(m, 0, sizeof(*m));
    m->sr = sr;
    memcpy(m->p, p, sizeof(p));
    m->rng = 0x78E7u;
}
static void gramophone_set_param(void *self, int i, float v) {
    if (i >= 0 && i < GR_COUNT) ((gramophone *)self)->p[i] = v;
}
static inline float gr_tap(const gramophone *m, float d) {
    float rp = (float)m->w - d;
    while (rp < 0.f) rp += GR_LINE;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return m->line[i0 & (GR_LINE - 1)] * (1.f - fr) + m->line[(i0 + 1) & (GR_LINE - 1)] * fr;
}
static void gramophone_process(void *self, float *io, int frames) {
    gramophone *m = (gramophone *)self;
    const int medium = (int)(m->p[GR_MEDIUM] + 0.5f);
    const float wear = m->p[GR_WEAR], wow = m->p[GR_WOW], horn = m->p[GR_HORN], mix = m->p[GR_MIX];
    static const float lo_hz[3] = {320.f, 180.f, 400.f}, hi_hz[3] = {2500.f, 4200.f, 3000.f};
    static const float rpm[3] = {160.f, 78.f, 0.f};
    const float hpg = pk_svf_g(lo_hz[medium], m->sr), lpg = pk_svf_g(hi_hz[medium], m->sr), bk = pk_svf_k(0.25f);
    const float h1 = pk_svf_g(medium == 0 ? 750.f : 620.f, m->sr), h2 = pk_svf_g(medium == 0 ? 1700.f : 1450.f, m->sr);
    const float hk = pk_svf_k(0.82f);
    const float cg = pk_svf_g(2400.f, m->sr), ck = pk_svf_k(0.5f);
    const float wow_inc = 0.55f / m->sr, flut_inc = 6.3f / m->sr, rev_inc = rpm[medium] / 60.f / m->sr;
    const float base = 0.012f * m->sr; /* the delay that the speed wavers around */
    const float depth = wow * 0.0025f * m->sr;
    const float crackle_rate = wear * wear * 40.f / m->sr; /* pops a second at full wear */
    for (int i = 0; i < frames; i++) {
        float dry_l = io[2 * i], dry_r = io[2 * i + 1];
        m->line[m->w] = 0.5f * (dry_l + dry_r);
        m->wow_ph += wow_inc;
        m->wow_ph -= floorf(m->wow_ph);
        m->flut_ph += flut_inc;
        m->flut_ph -= floorf(m->flut_ph);
        float d = base + depth * (sinf(2.f * (float)M_PI * m->wow_ph) + 0.25f * sinf(2.f * (float)M_PI * m->flut_ph));
        float x = gr_tap(m, d);
        m->w = (m->w + 1) & (GR_LINE - 1);
        /* the band: two filters each side, steep enough to sound old */
        float h;
        pk_svf_run(&m->hp[0], x, hpg, bk, NULL, &h);
        pk_svf_run(&m->hp[1], h, hpg, bk, NULL, &h);
        x = pk_svf_run(&m->lp[0], h, lpg, bk, NULL, NULL);
        x = pk_svf_run(&m->lp[1], x, lpg, bk, NULL, NULL);
        /* the horn's honk */
        float b1, b2;
        pk_svf_run(&m->horn[0], x, h1, hk, &b1, NULL);
        pk_svf_run(&m->horn[1], x, h2, hk, &b2, NULL);
        x = x * (1.f - 0.3f * horn) + horn * (0.9f * b1 + 0.6f * b2);
        x = pk_soft(x * 1.4f) * 0.8f; /* the needle overloads gently */
        /* the surface */
        float n = pk_noise(&m->rng);
        m->hiss_lp += (n - m->hiss_lp) * 0.35f;
        float noise = (n - m->hiss_lp) * wear * 0.02f;
        if ((0.5f + 0.5f * pk_noise(&m->rng)) < crackle_rate) m->click = (0.3f + 0.7f * (0.5f + 0.5f * pk_noise(&m->rng))) * wear;
        if (rev_inc > 0.f) {
            m->rev_ph += rev_inc;
            if (m->rev_ph >= 1.f) { /* the scratch, once a turn */
                m->rev_ph -= 1.f;
                m->click = fmaxf(m->click, 0.5f * wear * wear);
            }
        }
        float c = pk_svf_run(&m->click_f, m->click * pk_noise(&m->rng), cg, ck, NULL, NULL);
        m->click *= 0.82f;
        noise += c * 0.5f;
        if (medium == 2) { /* the wireless: the signal fading, a heterodyne whistle */
            m->fade_ph += 0.09f / m->sr;
            m->fade_ph -= floorf(m->fade_ph);
            x *= 1.f - 0.45f * wear * (0.5f + 0.5f * sinf(2.f * (float)M_PI * m->fade_ph));
            m->whistle_ph += (1830.f + 60.f * sinf(2.f * (float)M_PI * m->wow_ph)) / m->sr;
            m->whistle_ph -= floorf(m->whistle_ph);
            noise += 0.012f * wear * sinf(2.f * (float)M_PI * m->whistle_ph) + noise * 1.5f;
        }
        float y = x + noise;
        io[2 * i] = dry_l * (1.f - mix) + y * mix;
        io[2 * i + 1] = dry_r * (1.f - mix) + y * mix;
    }
}
static const pk_module_desc gramophone_desc = {PK_ABI_VERSION, "gramophone", "Gramophone", PK_EFFECT, GR_COUNT,
                                               gramophone_params, gramophone_create, gramophone_destroy,
                                               gramophone_reset, gramophone_set_param, gramophone_process,
                                               NULL, NULL, NULL};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &gramophone_desc : NULL; }
