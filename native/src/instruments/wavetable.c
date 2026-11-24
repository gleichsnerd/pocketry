/* wavetable.c -- a wavetable oscillator (library pk_wavetable)
 *
 * A table is up to 256 single-cycle frames; POSITION moves through them,
 * blending neighbours, so an LFO or the mod matrix sweeps the timbre. Each
 * frame is kept at every octave with the harmonics that octave can carry,
 * so high notes don't alias. It starts with its own table (sine, triangle,
 * saw, square and a narrowing pulse, 64 frames); load another with
 * load_sample (audio.load_wavetable reads the usual 2048-sample-frame WAVs).
 *
 *   POSITION, WARP (bends the cycle's phase: the shape leans), UNISON (1-7
 *   copies), DETUNE (their spread, cents), FILTER (a low-pass), plus the
 *   shared envelope, LEVEL, GLIDE and PLAY MODE.
 *
 * load_sample: [0] WT_MAGIC, [1] frame length (a power of two, 64..4096),
 * then the frames one after another (at most 256).
 *
 * readouts: 0 POSITION as heard, 1 the loudest voice's level, 2 the number
 * of frames, and 100 + f*64 + k: frame f's value at k/64 of its cycle (for
 * drawing the table).
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"
#include "pk_table.h"

#define WT_MAGIC 7178.f
#define WT_UNISON 7
enum { wavetable_POSITION, wavetable_WARP, wavetable_UNISON, wavetable_DETUNE, wavetable_FILTER, wavetable_LEVEL,
       wavetable_A, wavetable_D, wavetable_S, wavetable_R, wavetable_GLIDE, wavetable_MODE, wavetable_COUNT };
static const pk_param_info wavetable_params[wavetable_COUNT] = {
    {"position", "POSITION", "", 0.f, 1.f, 0.f, 0},
    {"warp", "WARP", "", -1.f, 1.f, 0.f, 0},
    {"unison", "UNISON", "", 1.f, 7.f, 1.f, PK_PARAM_STEPPED},
    {"detune", "DETUNE", "ct", 0.f, 50.f, 12.f, 0},
    {"filter", "FILTER", "Hz", 60.f, 20000.f, 20000.f, PK_PARAM_LOG},
    PK_POLY_PARAMS(3.f, 400.f, 0.8f, 250.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[wavetable_COUNT];
    pk_poly poly;
    float *mip;  /* every frame at every level: level L of frame f at mip + f*2*WT_N + offset[L] */
    int frames;
    double ph[PK_POLY_VOICES][WT_UNISON];
    pk_svf f[PK_POLY_VOICES][2];
    uint32_t rng;
    float show[2];
} wavetable;

static void wavetable_init(wavetable *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->f, 0, sizeof(m->f));
    m->show[0] = m->show[1] = 0.f;
}
static void wavetable_start(wavetable *m, int i, int fresh) {
    if (!fresh) return;
    for (int u = 0; u < WT_UNISON; u++) {
        m->rng = m->rng * 1664525u + 1013904223u;
        m->ph[i][u] = u == 0 ? 0.0 : (double)(m->rng >> 8) / 16777216.0; /* the copies start apart */
    }
    memset(m->f[i], 0, sizeof(m->f[i]));
}
static void wavetable_process(void *self, float *io, int frames) {
    wavetable *m = (wavetable *)self;
    PK_POLY_ENV(wavetable, m, env);
    const float pos = clampf(m->p[wavetable_POSITION], 0.f, 1.f) * (float)(m->frames - 1);
    const int f0 = (int)pos < m->frames - 1 ? (int)pos : m->frames - 2 < 0 ? 0 : m->frames - 2;
    const int f1 = m->frames > 1 ? f0 + 1 : f0;
    const float ff = m->frames > 1 ? pos - (float)f0 : 0.f;
    const float warp = m->p[wavetable_WARP], wexp = powf(4.f, -warp);
    const int uni = (int)(m->p[wavetable_UNISON] + 0.5f);
    const float det = m->p[wavetable_DETUNE];
    const float g = pk_svf_g(m->p[wavetable_FILTER], m->sr), k = pk_svf_k(0.15f);
    const int filtered = m->p[wavetable_FILTER] < 19000.f;
    const float amp = PK_POLY_LEVEL(wavetable, m) * 0.5f / sqrtf((float)uni);
    float loud = 0.f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        const float hz = pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(wavetable, m), frames));
        double inc[WT_UNISON];
        const float *ta[WT_UNISON], *tb[WT_UNISON];
        int len[WT_UNISON];
        float pan[WT_UNISON];
        for (int u = 0; u < uni; u++) {
            float spread = uni > 1 ? (float)u / (uni - 1) * 2.f - 1.f : 0.f;
            float f = hz * powf(2.f, spread * det / 1200.f);
            inc[u] = f / m->sr;
            /* the longest table whose harmonics all sit below Nyquist at this pitch */
            int level = wt_level(f, m->sr);
            len[u] = WT_N >> level;
            ta[u] = m->mip + (size_t)f0 * 2 * WT_N + wt_offset(level);
            tb[u] = m->mip + (size_t)f1 * 2 * WT_N + wt_offset(level);
            pan[u] = spread * 0.8f;
        }
        for (int i = 0; i < frames; i++) {
            float l = 0.f, r = 0.f;
            for (int u = 0; u < uni; u++) {
                double ph = m->ph[vi][u];
                double wp = warp == 0.f ? ph : pow(ph, wexp);
                float s = wt_read(ta[u], len[u], wp) * (1.f - ff) + wt_read(tb[u], len[u], wp) * ff;
                l += s * (1.f - fmaxf(0.f, pan[u]));
                r += s * (1.f + fminf(0.f, pan[u]));
                ph += inc[u];
                m->ph[vi][u] = ph - floor(ph);
            }
            if (filtered) {
                l = pk_svf_run(&m->f[vi][0], l, g, k, NULL, NULL);
                r = pk_svf_run(&m->f[vi][1], r, g, k, NULL, NULL);
            }
            float e = pk_voice_adsr(v, &env) * v->vel * amp;
            io[2 * i] += l * e;
            io[2 * i + 1] += r * e;
            if (e > loud) loud = e;
        }
    }
    m->show[0] = m->frames > 1 ? pos / (float)(m->frames - 1) : 0.f;
    m->show[1] = fminf(1.f, loud * 2.f);
}
static int wavetable_load(void *self, const float *data, int frames, float sr) {
    wavetable *m = (wavetable *)self;
    (void)sr;
    if (frames < 2 || data[0] != WT_MAGIC) return -1;
    int count = 0;
    float *mip = wt_load_table(data, frames, &count);
    if (!mip) return -1;
    free(m->mip);
    m->mip = mip;
    m->frames = count;
    return 0;
}
static float wavetable_readout(void *self, int what) {
    wavetable *m = (wavetable *)self;
    if (what == 0 || what == 1) return m->show[what];
    if (what == 2) return (float)m->frames;
    if (what >= 100) {
        int f = (what - 100) / 64, k = (what - 100) % 64;
        if (f < m->frames) return m->mip[(size_t)f * 2 * WT_N + k * (WT_N / 64)];
    }
    return 0.f;
}
static void *wavetable_create(const pk_ctx *ctx) {
    wavetable *m = (wavetable *)calloc(1, sizeof(wavetable));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    m->ctx = ctx;
    for (int i = 0; i < wavetable_COUNT; i++) m->p[i] = wavetable_params[i].def;
    m->mip = (float *)calloc((size_t)64 * 2 * WT_N, sizeof(float));
    if (!m->mip) {
        free(m);
        return NULL;
    }
    m->frames = wt_builtin(m->mip);
    if (m->frames < 0) {
        free(m->mip);
        free(m);
        return NULL;
    }
    m->rng = 0x2545f491u;
    pk_poly_init(&m->poly, m->sr);
    wavetable_init(m);
    return m;
}
static void wavetable_destroy(void *self) {
    wavetable *m = (wavetable *)self;
    free(m->mip);
    free(m);
}
static void wavetable_reset(void *self) {
    wavetable *m = (wavetable *)self;
    pk_poly_reset(&m->poly);
    wavetable_init(m);
}
static void wavetable_set_param(void *self, int i, float v) {
    if (i >= 0 && i < wavetable_COUNT) ((wavetable *)self)->p[i] = v;
}
static void wavetable_event(void *self, const pk_event *ev) {
    wavetable *m = (wavetable *)self;
    int fresh = 0;
    int i = pk_poly_event_mode(&m->poly, ev, m->p[wavetable_GLIDE], (int)(m->p[wavetable_MODE] + 0.5f), &fresh);
    if (i >= 0) wavetable_start(m, i, fresh);
}
static const pk_module_desc wavetable_desc = {
    PK_ABI_VERSION, "wavetable", "Wavetable", PK_SOURCE, wavetable_COUNT, wavetable_params, wavetable_create,
    wavetable_destroy, wavetable_reset, wavetable_set_param, wavetable_process, wavetable_load, wavetable_readout,
    wavetable_event};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &wavetable_desc : NULL; }
