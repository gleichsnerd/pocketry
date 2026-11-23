/* wavedraw.c -- the wavedraw instrument (library pk_wavedraw)
 *
 * Four single-cycle waves you draw, played as an oscillator that morphs
 * between them. MORPH moves from wave 1 (0) to wave 4 (3), crossfading
 * between neighbours, so an LFO on it animates the drawing. SMOOTH reads the
 * drawing with straight lines between its 256 points (1); turned down it
 * reads fewer and fewer of them as hard steps, down to 8 (0, the crunchy,
 * aliased way). DETUNE adds a second copy, slightly off, for width;
 * FILTER is a low-pass after it all.
 *
 * Draw with load_sample: 256 floats per wave, up to four waves one after
 * another (fewer leaves the rest as they were). It starts as sine,
 * triangle, saw and square. The Python side (WaveDraw) keeps the drawing.
 *
 * readouts: 0 MORPH as heard (with any LFO), 1 the loudest voice's level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

#define WD_POINTS 256
#define WD_WAVES 4
enum { wavedraw_MORPH, wavedraw_SMOOTH, wavedraw_DETUNE, wavedraw_FILTER, wavedraw_LEVEL, wavedraw_A, wavedraw_D,
       wavedraw_S, wavedraw_R, wavedraw_GLIDE, wavedraw_MODE, wavedraw_COUNT };
static const pk_param_info wavedraw_params[wavedraw_COUNT] = {
    {"morph", "MORPH", "", 0.f, 3.f, 0.f, 0},
    {"smooth", "SMOOTH", "", 0.f, 1.f, 1.f, 0},
    {"detune", "DETUNE", "ct", 0.f, 50.f, 6.f, 0},
    {"filter", "FILTER", "Hz", 60.f, 16000.f, 9000.f, PK_PARAM_LOG},
    PK_POLY_PARAMS(5.f, 600.f, 0.8f, 200.f),
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[wavedraw_COUNT];
    pk_poly poly;
    float wave[WD_WAVES][WD_POINTS];
    float ph[PK_POLY_VOICES][2];
    pk_svf f[PK_POLY_VOICES];
    float show[2];
} wavedraw;
static void wavedraw_shapes(wavedraw *m) {
    for (int i = 0; i < WD_POINTS; i++) {
        float t = (float)i / WD_POINTS;
        m->wave[0][i] = sinf(2.f * (float)M_PI * t);
        m->wave[1][i] = t < 0.5f ? 4.f * t - 1.f : 3.f - 4.f * t;
        m->wave[2][i] = 2.f * t - 1.f;
        m->wave[3][i] = t < 0.5f ? 0.8f : -0.8f;
    }
}
static void wavedraw_init(wavedraw *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->f, 0, sizeof(m->f));
    m->show[0] = m->show[1] = 0.f;
    if (m->wave[0][64] == 0.f && m->wave[3][10] == 0.f) wavedraw_shapes(m); /* only the first time: reset keeps a drawing */
}
static void wavedraw_start(wavedraw *m, int i, int fresh) {
    if (fresh) {
        m->ph[i][0] = 0.f;
        m->ph[i][1] = 0.37f;
        memset(&m->f[i], 0, sizeof(m->f[i]));
    }
}
static inline float wd_read(const float *w, float ph, float smooth, float steps) {
    if (smooth < 1.f) ph = floorf(ph * steps) / steps; /* fewer, harder steps */
    float x = ph * WD_POINTS;
    int i = (int)x;
    float fr = x - (float)i;
    float a = w[i & (WD_POINTS - 1)], b = w[(i + 1) & (WD_POINTS - 1)];
    return a + (b - a) * fr * smooth;
}
static void wavedraw_process(void *self, float *io, int frames) {
    wavedraw *m = (wavedraw *)self;
    PK_POLY_ENV(wavedraw, m, env);
    const float morph = clampf(m->p[wavedraw_MORPH], 0.f, 3.f), smooth = m->p[wavedraw_SMOOTH];
    const float steps = 8.f * powf(32.f, smooth);
    const int a = morph >= 3.f ? 2 : (int)morph;
    const float fm = morph - (float)a;
    const float det = powf(2.f, m->p[wavedraw_DETUNE] / 1200.f);
    const float g = pk_svf_g(m->p[wavedraw_FILTER], m->sr), k = pk_svf_k(0.1f);
    const float amp = PK_POLY_LEVEL(wavedraw, m) * 0.3f;
    float loud = 0.f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        float d = fminf(0.45f, pk_note_hz(pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(wavedraw, m), frames)) / m->sr);
        for (int i = 0; i < frames; i++) {
            float x = 0.f;
            for (int o = 0; o < 2; o++) {
                float ph = m->ph[vi][o];
                float s = wd_read(m->wave[a], ph, smooth, steps) * (1.f - fm) + wd_read(m->wave[a + 1], ph, smooth, steps) * fm;
                x += s;
                m->ph[vi][o] = ph + d * (o ? det : 1.f);
                m->ph[vi][o] -= floorf(m->ph[vi][o]);
            }
            x = pk_svf_run(&m->f[vi], x * 0.5f, g, k, NULL, NULL);
            float e = pk_voice_adsr(v, &env) * v->vel;
            io[2 * i] += x * e * amp;
            io[2 * i + 1] += x * e * amp;
            if (e > loud) loud = e;
        }
    }
    m->show[0] = morph;
    m->show[1] = loud;
}
static int wavedraw_load(void *self, const float *data, int frames, float sr) {
    wavedraw *m = (wavedraw *)self;
    (void)sr;
    int n = frames / WD_POINTS;
    if (n < 1) return -1;
    if (n > WD_WAVES) n = WD_WAVES;
    for (int w = 0; w < n; w++)
        for (int i = 0; i < WD_POINTS; i++) m->wave[w][i] = clampf(data[w * WD_POINTS + i], -1.f, 1.f);
    return 0;
}
static float wavedraw_readout(void *self, int what) {
    wavedraw *m = (wavedraw *)self;
    return what >= 0 && what < 2 ? m->show[what] : 0.f;
}
/* like PK_POLY_MODULE, but it takes drawings through load_sample */
#define PK_POLY_MODULE_LOAD(T, ID, LABEL)                                                                \
    static void *T##_create(const pk_ctx *ctx) {                                                         \
        T *m = (T *)calloc(1, sizeof(T));                                                                \
        if (!m) return NULL;                                                                             \
        m->sr = ctx->sample_rate;                                                                        \
        m->ctx = ctx;                                                                                    \
        for (int i = 0; i < T##_COUNT; i++) m->p[i] = T##_params[i].def;                                 \
        pk_poly_init(&m->poly, m->sr);                                                                   \
        T##_init(m);                                                                                     \
        return m;                                                                                        \
    }                                                                                                    \
    static void T##_destroy(void *self) { free(self); }                                                  \
    static void T##_reset(void *self) {                                                                  \
        T *m = (T *)self;                                                                                \
        pk_poly_reset(&m->poly);                                                                         \
        T##_init(m);                                                                                     \
    }                                                                                                    \
    static void T##_set_param(void *self, int i, float v) {                                              \
        if (i >= 0 && i < T##_COUNT) ((T *)self)->p[i] = v;                                              \
    }                                                                                                    \
    static void T##_event(void *self, const pk_event *ev) {                                              \
        T *m = (T *)self;                                                                                \
        int fresh = 0;                                                                                   \
        int i = pk_poly_event_mode(&m->poly, ev, m->p[T##_COUNT - 2], (int)(m->p[T##_COUNT - 1] + 0.5f), \
                                   &fresh);                                                              \
        if (i >= 0) T##_start(m, i, fresh);                                                              \
    }                                                                                                    \
    static const pk_module_desc T##_desc = {PK_ABI_VERSION, ID, LABEL, PK_SOURCE, T##_COUNT, T##_params, \
                                            T##_create, T##_destroy, T##_reset, T##_set_param,           \
                                            T##_process, T##_load, T##_readout, T##_event};              \
    const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &T##_desc : NULL; }
PK_POLY_MODULE_LOAD(wavedraw, "wavedraw", "Wave draw")
