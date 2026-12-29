/* fxbox.c -- character effects (library pk_fxbox): cwo, fazer, grid, mother,
 * nitro, phone, punch, spring, terminal. Each is self-contained after the
 * shared helpers at the top; copy one to start your own.
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

/* -------- shared: a delay line, a one-pole, an allpass ---------------- */
typedef struct {
    float *b;
    int n, w;
} fb_line;
static int line_init(fb_line *l, int n) {
    l->b = (float *)calloc((size_t)n, sizeof(float));
    l->n = n;
    l->w = 0;
    return l->b != NULL;
}
static void line_free(fb_line *l) { free(l->b); }
static void line_clear(fb_line *l) {
    memset(l->b, 0, sizeof(float) * (size_t)l->n);
    l->w = 0;
}
static inline float line_tap(const fb_line *l, float d) { /* d samples ago, fractional */
    if (d > (float)(l->n - 2)) d = (float)(l->n - 2);
    if (d < 1.f) d = 1.f;
    float rp = (float)l->w - d;
    if (rp < 0.f) rp += (float)l->n;
    if (rp >= (float)l->n) rp = 0.f; /* a hair under 0 rounds up to the very end */
    int i = (int)rp;
    float f = rp - (float)i;
    int j = i + 1 == l->n ? 0 : i + 1;
    return l->b[i] + (l->b[j] - l->b[i]) * f;
}
static inline void line_push(fb_line *l, float x) {
    l->b[l->w] = x;
    if (++l->w == l->n) l->w = 0;
}
/* first-order allpass y = -c x + x1 + c y1 */
typedef struct {
    float x1, y1;
} fb_ap1;
static inline float ap1(fb_ap1 *a, float x, float c) {
    float y = -c * x + a->x1 + c * a->y1;
    a->x1 = x;
    a->y1 = y + TINY;
    return y;
}
#define FB_DESC(T, ID, LABEL)                                                                                 \
    {PK_ABI_VERSION, ID, LABEL, PK_EFFECT, T##_COUNT, T##_params, T##_create, T##_destroy, T##_reset,          \
     T##_set_param, T##_process, NULL, NULL, NULL}
#define FB_SETTER(T)                                                                                          \
    static void T##_set_param(void *self, int i, float v) {                                                   \
        if (i >= 0 && i < T##_COUNT) ((T *)self)->p[i] = v;                                                   \
    }
#define FB_DEFAULTS(T, m)                                                                                     \
    for (int i_ = 0; i_ < T##_COUNT; i_++) (m)->p[i_] = T##_params[i_].def

/* ====================================================================== */
/* cwo -- a frequency shifter inside a feedback delay                      */
/* FREQUENCY shifts every partial by that many Hz (not a ratio: harmonics */
/* go out of tune with each other, metal and bells). SIDEBAND picks the   */
/* direction: -1 down, +1 up, 0 both (ring modulation). The shifted sound */
/* goes round a DELAY with FEEDBACK, shifting further each time round.     */
/* Fully wet.                                                             */
/* ====================================================================== */
enum { cwo_FREQ, cwo_DELAY, cwo_FEEDBACK, cwo_SIDEBAND, cwo_COUNT };
static const pk_param_info cwo_params[cwo_COUNT] = {
    {"frequency", "FREQUENCY", "Hz", 0.f, 2000.f, 120.f, 0},
    {"delay", "DELAY", "ms", 1.f, 500.f, 60.f, PK_PARAM_LOG},
    {"feedback", "FEEDBACK", "", 0.f, 0.95f, 0.4f, 0},
    {"sideband", "SIDEBAND", "", -1.f, 1.f, 1.f, 0},
};
/* two chains of allpasses (in z^-2) whose outputs are 90 degrees apart
 * across the audio band (coefficients after Olli Niemitalo's design) */
static const float hil_a[4] = {0.6923878f, 0.9360654322959f, 0.9882295226860f, 0.9987488452737f};
static const float hil_b[4] = {0.4021921162426f, 0.8561710882420f, 0.9722909545651f, 0.9952884791278f};
typedef struct {
    float x1, x2, y1, y2;
} hil_st;
static inline float hil_run(hil_st *st, const float *coef, float x) {
    for (int k = 0; k < 4; k++) {
        float a2 = coef[k] * coef[k];
        float y = a2 * (x + st[k].y2) - st[k].x2;
        st[k].x2 = st[k].x1;
        st[k].x1 = x;
        st[k].y2 = st[k].y1;
        st[k].y1 = y;
        x = y;
    }
    return x;
}
typedef struct {
    float sr, p[cwo_COUNT];
    fb_line line[2];
    hil_st a[2][4], b[2][4];
    float prev[2]; /* chain A, one sample late, lines up with chain B */
    double ph;
} cwo;
static void *cwo_create(const pk_ctx *ctx) {
    cwo *m = (cwo *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(cwo, m);
    int n = (int)(0.55f * m->sr) + 4;
    if (!line_init(&m->line[0], n) || !line_init(&m->line[1], n)) {
        line_free(&m->line[0]);
        free(m);
        return NULL;
    }
    return m;
}
static void cwo_destroy(void *self) {
    cwo *m = (cwo *)self;
    line_free(&m->line[0]);
    line_free(&m->line[1]);
    free(m);
}
static void cwo_reset(void *self) {
    cwo *m = (cwo *)self;
    line_clear(&m->line[0]);
    line_clear(&m->line[1]);
    memset(m->a, 0, sizeof(m->a));
    memset(m->b, 0, sizeof(m->b));
    m->prev[0] = m->prev[1] = 0.f;
    m->ph = 0.0;
}
FB_SETTER(cwo)
static void cwo_process(void *self, float *io, int frames) {
    cwo *m = (cwo *)self;
    const float d = m->p[cwo_DELAY] * 0.001f * m->sr, fb = m->p[cwo_FEEDBACK], sb = m->p[cwo_SIDEBAND];
    const double inc = (double)m->p[cwo_FREQ] / m->sr;
    for (int i = 0; i < frames; i++) {
        float c = (float)cos(2.0 * M_PI * m->ph), s = (float)sin(2.0 * M_PI * m->ph);
        m->ph += inc;
        m->ph -= floor(m->ph);
        for (int ch = 0; ch < 2; ch++) {
            float in = io[2 * i + ch] + fb * line_tap(&m->line[ch], d);
            float ya = hil_run(m->a[ch], hil_a, in), yb = hil_run(m->b[ch], hil_b, in);
            float re = m->prev[ch], im = yb;
            m->prev[ch] = ya;
            float up = re * c + im * s, down = re * c - im * s;
            float y = down + (up - down) * (0.5f + 0.5f * sb);
            line_push(&m->line[ch], pk_soft(y));
            io[2 * i + ch] = y;
        }
    }
}

/* ====================================================================== */
/* fazer -- a phaser                                                      */
/* Six allpass stages whose turnover sweeps around FREQUENCY, at SPEED, by */
/* DEPTH (octaves), with FEEDBACK round them; mixed half and half with the */
/* dry sound, which is what makes the notches.                            */
/* ====================================================================== */
enum { fazer_FREQ, fazer_FEEDBACK, fazer_SPEED, fazer_DEPTH, fazer_COUNT };
static const pk_param_info fazer_params[fazer_COUNT] = {
    {"frequency", "FREQUENCY", "Hz", 100.f, 8000.f, 800.f, PK_PARAM_LOG},
    {"feedback", "FEEDBACK", "", 0.f, 0.9f, 0.5f, 0},
    {"speed", "SPEED", "Hz", 0.02f, 10.f, 0.4f, PK_PARAM_LOG},
    {"depth", "DEPTH", "oct", 0.f, 4.f, 2.f, 0},
};
typedef struct {
    float sr, p[fazer_COUNT];
    fb_ap1 ap[2][6];
    float fbk[2];
    double lfo;
} fazer;
static void *fazer_create(const pk_ctx *ctx) {
    fazer *m = (fazer *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(fazer, m);
    return m;
}
static void fazer_destroy(void *self) { free(self); }
static void fazer_reset(void *self) {
    fazer *m = (fazer *)self;
    memset(m->ap, 0, sizeof(m->ap));
    m->fbk[0] = m->fbk[1] = 0.f;
    m->lfo = 0.0;
}
FB_SETTER(fazer)
static void fazer_process(void *self, float *io, int frames) {
    fazer *m = (fazer *)self;
    const float fbk = m->p[fazer_FEEDBACK];
    for (int i = 0; i < frames; i++) {
        if ((i & 15) == 0) m->lfo += 16.0 * m->p[fazer_SPEED] / m->sr; /* the sweep moves every 16 samples */
        m->lfo -= floor(m->lfo);
        for (int ch = 0; ch < 2; ch++) {
            double ph = m->lfo + (ch ? 0.25 : 0.0);
            float sweep = (float)sin(2.0 * M_PI * ph) * 0.5f * m->p[fazer_DEPTH];
            float hz = fminf(m->p[fazer_FREQ] * powf(2.f, sweep), 0.45f * m->sr);
            float t = tanf((float)M_PI * hz / m->sr), c = (t - 1.f) / (t + 1.f);
            float x = io[2 * i + ch] + fbk * m->fbk[ch];
            for (int k = 0; k < 6; k++) x = ap1(&m->ap[ch][k], x, -c);
            m->fbk[ch] = x;
            io[2 * i + ch] = 0.5f * (io[2 * i + ch] + x);
        }
    }
}

/* ====================================================================== */
/* grid -- a box of delays feeding each other                             */
/* Four delays whose lengths come from X SIZE and Y SIZE (the room's two  */
/* sides), mixed into each other on every pass (a Hadamard matrix) with Z */
/* FEEDBACK: short and metallic to long and diffuse. MIX: dry to wet,     */
/* the dry whole to halfway (pk_dry_gain).                                */
/* ====================================================================== */
enum { grid_X, grid_Y, grid_Z, grid_MIX, grid_COUNT };
static const pk_param_info grid_params[grid_COUNT] = {
    {"x_size", "X SIZE", "", 0.f, 1.f, 0.4f, 0},
    {"y_size", "Y SIZE", "", 0.f, 1.f, 0.6f, 0},
    {"z_feedback", "Z FEEDBACK", "", 0.f, 0.98f, 0.7f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.35f, 0},
};
typedef struct {
    float sr, p[grid_COUNT];
    fb_line d[4];
    float lp[4];
} grid;
static void *grid_create(const pk_ctx *ctx) {
    grid *m = (grid *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(grid, m);
    for (int k = 0; k < 4; k++)
        if (!line_init(&m->d[k], (int)(0.25f * m->sr) + 4)) return NULL;
    return m;
}
static void grid_destroy(void *self) {
    grid *m = (grid *)self;
    for (int k = 0; k < 4; k++) line_free(&m->d[k]);
    free(m);
}
static void grid_reset(void *self) {
    grid *m = (grid *)self;
    for (int k = 0; k < 4; k++) line_clear(&m->d[k]);
    memset(m->lp, 0, sizeof(m->lp));
}
FB_SETTER(grid)
static void grid_process(void *self, float *io, int frames) {
    grid *m = (grid *)self;
    float x = 0.005f + 0.1f * m->p[grid_X], y = 0.005f + 0.1f * m->p[grid_Y]; /* seconds */
    float len[4] = {x * m->sr, y * m->sr, (x + y) * 0.61f * m->sr, (x * 0.37f + y * 0.83f) * m->sr};
    const float z = m->p[grid_Z], mix = m->p[grid_MIX], dry = pk_dry_gain(mix);
    for (int i = 0; i < frames; i++) {
        float o[4];
        for (int k = 0; k < 4; k++) {
            o[k] = line_tap(&m->d[k], len[k]);
            m->lp[k] += (o[k] - m->lp[k]) * 0.6f; /* each pass a little darker */
            o[k] = m->lp[k];
        }
        float h[4] = {o[0] + o[1] + o[2] + o[3], o[0] - o[1] + o[2] - o[3], o[0] + o[1] - o[2] - o[3],
                      o[0] - o[1] - o[2] + o[3]};
        float l = io[2 * i], r = io[2 * i + 1];
        float in[4] = {l, r, l, r};
        for (int k = 0; k < 4; k++) line_push(&m->d[k], in[k] * 0.5f + h[k] * 0.5f * z);
        io[2 * i] = l * dry + (o[0] + o[2]) * 0.7f * mix;
        io[2 * i + 1] = r * dry + (o[1] + o[3]) * 0.7f * mix;
    }
}

/* ====================================================================== */
/* mother -- a big reverb                                                 */
/* Eight delays feeding each other: DISTANCE is how far the sound is      */
/* (bigger room, later start, longer tail); GATE cuts the tail short once */
/* the sound stops (0: off, 1: very soon); COLOR is dark to bright; MIX.   */
/* ====================================================================== */
enum { mother_DIST, mother_GATE, mother_COLOR, mother_MIX, mother_COUNT };
static const pk_param_info mother_params[mother_COUNT] = {
    {"distance", "DISTANCE", "", 0.f, 1.f, 0.5f, 0},
    {"gate", "GATE", "", 0.f, 1.f, 0.f, 0},
    {"color", "COLOR", "", 0.f, 1.f, 0.5f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.3f, 0},
};
static const float mo_len[8] = {0.0297f, 0.0371f, 0.0411f, 0.0437f, 0.0533f, 0.0617f, 0.0673f, 0.0751f};
typedef struct {
    float sr, p[mother_COUNT];
    fb_line d[8], pre;
    float lp[8], env, open;
} mother;
static void *mother_create(const pk_ctx *ctx) {
    mother *m = (mother *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(mother, m);
    for (int k = 0; k < 8; k++)
        if (!line_init(&m->d[k], (int)(0.2f * m->sr) + 4)) return NULL;
    if (!line_init(&m->pre, (int)(0.12f * m->sr) + 4)) return NULL;
    return m;
}
static void mother_destroy(void *self) {
    mother *m = (mother *)self;
    for (int k = 0; k < 8; k++) line_free(&m->d[k]);
    line_free(&m->pre);
    free(m);
}
static void mother_reset(void *self) {
    mother *m = (mother *)self;
    for (int k = 0; k < 8; k++) line_clear(&m->d[k]);
    line_clear(&m->pre);
    memset(m->lp, 0, sizeof(m->lp));
    m->env = 0.f;
    m->open = 1.f;
}
FB_SETTER(mother)
static void mother_process(void *self, float *io, int frames) {
    mother *m = (mother *)self;
    const float dist = m->p[mother_DIST], scale = 0.6f + 2.f * dist;
    const float fb = 0.75f + 0.22f * dist, damp = 0.15f + 0.8f * m->p[mother_COLOR];
    const float mix = m->p[mother_MIX], dry = pk_dry_gain(mix), gate = m->p[mother_GATE];
    const float pre = (0.002f + 0.1f * dist) * m->sr;
    const float env_fall = expf(-1.f / (0.01f * m->sr));
    const float close = gate > 0.f ? expf(-1.f / ((0.6f - 0.55f * gate) * m->sr)) : 1.f;
    for (int i = 0; i < frames; i++) {
        float l = io[2 * i], r = io[2 * i + 1], lvl = fmaxf(fabsf(l), fabsf(r));
        m->env = lvl > m->env ? lvl : m->env * env_fall;
        if (gate > 0.f) m->open = m->env > 0.003f ? 1.f : m->open * close; /* the gate shuts after the sound */
        line_push(&m->pre, 0.5f * (l + r));
        float in = line_tap(&m->pre, pre);
        float o[8], sum = 0.f;
        for (int k = 0; k < 8; k++) {
            float t = line_tap(&m->d[k], mo_len[k] * scale * m->sr);
            m->lp[k] += (t - m->lp[k]) * damp;
            o[k] = m->lp[k];
            sum += o[k];
        }
        sum *= 0.25f; /* Householder: each line gets everyone else's, reflected */
        for (int k = 0; k < 8; k++) line_push(&m->d[k], (in * 0.35f + (o[k] - sum) * fb) * m->open);
        float wl = (o[0] - o[2] + o[4] - o[6]) * 0.5f * m->open, wr = (o[1] - o[3] + o[5] - o[7]) * 0.5f * m->open;
        io[2 * i] = l * dry + wl * mix;
        io[2 * i + 1] = r * dry + wr * mix;
    }
}

/* ====================================================================== */
/* nitro -- a filter that follows                                         */
/* A resonant low-pass at FREQUENCY and a high-pass at FREQUENCY 2 (a band */
/* between them), both moved up by how loud the sound is (FILTER FOLLOW:  */
/* up to three octaves), with FEEDBACK as resonance.                       */
/* ====================================================================== */
enum { nitro_FREQ, nitro_FOLLOW, nitro_FEEDBACK, nitro_FREQ2, nitro_COUNT };
static const pk_param_info nitro_params[nitro_COUNT] = {
    {"frequency", "FREQUENCY", "Hz", 60.f, 16000.f, 1200.f, PK_PARAM_LOG},
    {"follow", "FILTER FOLLOW", "", 0.f, 1.f, 0.5f, 0},
    {"feedback", "FEEDBACK", "", 0.f, 1.f, 0.5f, 0},
    {"frequency2", "FREQUENCY 2", "Hz", 20.f, 4000.f, 20.f, PK_PARAM_LOG},
};
typedef struct {
    float sr, p[nitro_COUNT];
    pk_svf lo[2], hi[2];
    float env;
} nitro;
static void *nitro_create(const pk_ctx *ctx) {
    nitro *m = (nitro *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(nitro, m);
    return m;
}
static void nitro_destroy(void *self) { free(self); }
static void nitro_reset(void *self) {
    nitro *m = (nitro *)self;
    memset(m->lo, 0, sizeof(m->lo));
    memset(m->hi, 0, sizeof(m->hi));
    m->env = 0.f;
}
FB_SETTER(nitro)
static void nitro_process(void *self, float *io, int frames) {
    nitro *m = (nitro *)self;
    const float k = pk_svf_k(m->p[nitro_FEEDBACK] * 0.97f), kh = pk_svf_k(0.1f);
    const float att = expf(-1.f / (0.003f * m->sr)), rel = expf(-1.f / (0.12f * m->sr));
    for (int i = 0; i < frames; i++) {
        float lvl = fmaxf(fabsf(io[2 * i]), fabsf(io[2 * i + 1]));
        m->env = lvl + (m->env - lvl) * (lvl > m->env ? att : rel);
        float up = powf(2.f, 3.f * m->p[nitro_FOLLOW] * fminf(1.f, m->env * 2.f));
        float g = pk_svf_g(m->p[nitro_FREQ] * up, m->sr), gh = pk_svf_g(m->p[nitro_FREQ2] * up, m->sr);
        for (int c = 0; c < 2; c++) {
            float x = pk_svf_run(&m->lo[c], io[2 * i + c], g, k, NULL, NULL);
            float h;
            pk_svf_run(&m->hi[c], x, gh, kh, NULL, &h);
            io[2 * i + c] = pk_soft(h);
        }
    }
}

/* ====================================================================== */
/* phone -- a bad line                                                    */
/* TONE moves a telephone band (300 Hz..3.4 kHz at the middle) down or up; */
/* GSM adds the coarse, gated steps of a cheap codec; BAUD lowers the      */
/* sample rate; TELEMETRY mixes in the chirps and hiss of a data line.     */
/* ====================================================================== */
enum { phone_TONE, phone_GSM, phone_BAUD, phone_TELEMETRY, phone_COUNT };
static const pk_param_info phone_params[phone_COUNT] = {
    {"tone", "TONE", "", 0.f, 1.f, 0.5f, 0},
    {"gsm", "GSM", "", 0.f, 1.f, 0.2f, 0},
    {"baud", "BAUD", "", 0.f, 1.f, 0.f, 0},
    {"telemetry", "TELEMETRY", "", 0.f, 1.f, 0.f, 0},
};
typedef struct {
    float sr, p[phone_COUNT];
    pk_svf hp[2][2], lp[2][2]; /* two stages each: 24 dB an octave, a narrow line */
    float hold[2], cnt, frame_env, chirp;
    uint32_t rng;
    int burst;
} phone;
static void *phone_create(const pk_ctx *ctx) {
    phone *m = (phone *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(phone, m);
    m->rng = 0x7E1Eu;
    return m;
}
static void phone_destroy(void *self) { free(self); }
static void phone_reset(void *self) {
    phone *m = (phone *)self;
    memset(m->hp, 0, sizeof(m->hp));
    memset(m->lp, 0, sizeof(m->lp));
    m->hold[0] = m->hold[1] = m->cnt = m->frame_env = m->chirp = 0.f;
    m->rng = 0x7E1Eu;
    m->burst = 0;
}
FB_SETTER(phone)
static void phone_process(void *self, float *io, int frames) {
    phone *m = (phone *)self;
    const float shift = powf(2.f, (m->p[phone_TONE] - 0.5f) * 3.f);
    const float gh = pk_svf_g(300.f * shift, m->sr), gl = pk_svf_g(fminf(3400.f * shift, 0.45f * m->sr), m->sr);
    const float k = pk_svf_k(0.3f), gsm = m->p[phone_GSM], tel = m->p[phone_TELEMETRY];
    const float every = 1.f + 15.f * m->p[phone_BAUD] * m->p[phone_BAUD];
    const float levels = powf(2.f, 12.f - 9.f * gsm);
    for (int i = 0; i < frames; i++) {
        for (int c = 0; c < 2; c++) {
            float x = io[2 * i + c], h;
            for (int st = 0; st < 2; st++) {
                pk_svf_run(&m->hp[c][st], x, gh, k, NULL, &h);
                x = pk_svf_run(&m->lp[c][st], h, gl, k, NULL, NULL);
            }
            io[2 * i + c] = x;
        }
        if (m->cnt <= 0.f) {
            for (int c = 0; c < 2; c++) {
                float x = io[2 * i + c] * 1.6f;
                if (gsm > 0.f) x = roundf(pk_soft(x) * levels) / levels;
                m->hold[c] = x;
            }
            m->cnt += every;
        }
        m->cnt -= 1.f;
        float lvl = fabsf(m->hold[0]);
        m->frame_env = fmaxf(lvl, m->frame_env * 0.999f);
        float gate = gsm > 0.f && m->frame_env < 0.02f * gsm ? 0.f : 1.f; /* quiet bits drop out, as a codec does */
        float t = 0.f;
        if (tel > 0.f) { /* a data line: now and then a short burst of chirps and hiss */
            if (m->burst <= 0 && pk_noise(&m->rng) > 1.f - 0.0004f * tel) m->burst = (int)(0.05f * m->sr);
            if (m->burst > 0) {
                m->burst--;
                m->chirp += (1200.f + 1200.f * (pk_noise(&m->rng) > 0.f)) / m->sr;
                m->chirp -= floorf(m->chirp);
                t = 0.2f * tel * sinf(2.f * (float)M_PI * m->chirp);
            }
            t += 0.02f * tel * pk_noise(&m->rng);
        }
        io[2 * i] = m->hold[0] * gate + t;
        io[2 * i + 1] = m->hold[1] * gate + t;
    }
}

/* ====================================================================== */
/* punch -- weight and snap                                               */
/* A resonant boost at FREQUENCY, raised on each hit by PUNCH (so the     */
/* attacks thump), POWER drives it all into ROUNDS passes of a soft       */
/* clipper (1..4: each rounds the peaks off further).                      */
/* ====================================================================== */
enum { punch_FREQ, punch_PUNCH, punch_ROUNDS, punch_POWER, punch_COUNT };
static const pk_param_info punch_params[punch_COUNT] = {
    {"frequency", "FREQUENCY", "Hz", 30.f, 400.f, 80.f, PK_PARAM_LOG},
    {"punch", "PUNCH", "", 0.f, 1.f, 0.5f, 0},
    {"rounds", "ROUNDS", "", 1.f, 4.f, 1.f, PK_PARAM_STEPPED},
    {"power", "POWER", "dB", 0.f, 24.f, 0.f, 0},
};
typedef struct {
    float sr, p[punch_COUNT];
    pk_svf f[2];
    float fast, slow;
} punch;
static void *punch_create(const pk_ctx *ctx) {
    punch *m = (punch *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(punch, m);
    return m;
}
static void punch_destroy(void *self) { free(self); }
static void punch_reset(void *self) {
    punch *m = (punch *)self;
    memset(m->f, 0, sizeof(m->f));
    m->fast = m->slow = 0.f;
}
FB_SETTER(punch)
static void punch_process(void *self, float *io, int frames) {
    punch *m = (punch *)self;
    const float g = pk_svf_g(m->p[punch_FREQ], m->sr), k = pk_svf_k(0.55f), pu = m->p[punch_PUNCH];
    const float drive = powf(10.f, m->p[punch_POWER] / 20.f);
    const int rounds = (int)(m->p[punch_ROUNDS] + 0.5f);
    const float fa = expf(-1.f / (0.001f * m->sr)), fr = expf(-1.f / (0.03f * m->sr));
    const float sa = expf(-1.f / (0.03f * m->sr)), sr = expf(-1.f / (0.3f * m->sr));
    for (int i = 0; i < frames; i++) {
        float lvl = fmaxf(fabsf(io[2 * i]), fabsf(io[2 * i + 1]));
        m->fast = lvl + (m->fast - lvl) * (lvl > m->fast ? fa : fr);
        m->slow = lvl + (m->slow - lvl) * (lvl > m->slow ? sa : sr);
        float hit = m->slow > 1e-6f ? clampf(m->fast / m->slow - 1.f, 0.f, 3.f) : 0.f;
        float boost = pu * (0.5f + hit);
        for (int c = 0; c < 2; c++) {
            float band;
            pk_svf_run(&m->f[c], io[2 * i + c], g, k, &band, NULL);
            float x = (io[2 * i + c] + band * boost * 1.5f) * drive;
            for (int r = 0; r < rounds; r++) x = pk_soft(x * (r ? 1.2f : 1.f));
            io[2 * i + c] = x / (drive > 1.f ? sqrtf(drive) : 1.f);
        }
    }
}

/* ====================================================================== */
/* spring -- a spring reverb                                              */
/* A long chain of allpass stages (TURNS: 4..32) inside a feedback delay   */
/* smears every click into the familiar boing; DAMPING shortens it, TONE  */
/* is dark to bright, MIX.                                                 */
/* ====================================================================== */
#define SP_TURNS 32
enum { spring_TONE, spring_TURNS, spring_DAMPING, spring_MIX, spring_COUNT };
static const pk_param_info spring_params[spring_COUNT] = {
    {"tone", "TONE", "", 0.f, 1.f, 0.5f, 0},
    {"turns", "TURNS", "", 4.f, 32.f, 16.f, PK_PARAM_STEPPED},
    {"damping", "DAMPING", "", 0.f, 1.f, 0.4f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.3f, 0},
};
typedef struct {
    float sr, p[spring_COUNT];
    fb_line d[2];
    fb_ap1 ap[2][SP_TURNS];
    float lp[2];
} spring;
static void *spring_create(const pk_ctx *ctx) {
    spring *m = (spring *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(spring, m);
    if (!line_init(&m->d[0], (int)(0.1f * m->sr)) || !line_init(&m->d[1], (int)(0.1f * m->sr))) return NULL;
    return m;
}
static void spring_destroy(void *self) {
    spring *m = (spring *)self;
    line_free(&m->d[0]);
    line_free(&m->d[1]);
    free(m);
}
static void spring_reset(void *self) {
    spring *m = (spring *)self;
    line_clear(&m->d[0]);
    line_clear(&m->d[1]);
    memset(m->ap, 0, sizeof(m->ap));
    m->lp[0] = m->lp[1] = 0.f;
}
FB_SETTER(spring)
static void spring_process(void *self, float *io, int frames) {
    spring *m = (spring *)self;
    const int turns = (int)(m->p[spring_TURNS] + 0.5f);
    const float fb = 0.85f - 0.6f * m->p[spring_DAMPING], tone = 0.08f + 0.8f * m->p[spring_TONE];
    const float mix = m->p[spring_MIX], dry = pk_dry_gain(mix);
    const float len[2] = {0.037f * m->sr, 0.043f * m->sr};
    for (int i = 0; i < frames; i++) {
        for (int c = 0; c < 2; c++) {
            float in = io[2 * i + c];
            float x = in * 0.5f + fb * line_tap(&m->d[c], len[c]);
            for (int k = 0; k < turns; k++) x = ap1(&m->ap[c][k], x, 0.62f); /* dispersion: highs arrive first */
            m->lp[c] += (x - m->lp[c]) * tone;
            line_push(&m->d[c], pk_soft(m->lp[c]));
            io[2 * i + c] = in * dry + m->lp[c] * mix;
        }
    }
}

/* ====================================================================== */
/* terminal -- an old computer's sound                                    */
/* RATE lowers the sample rate (down to 1/40), BITS the depth (16 to 1);  */
/* MODEL is how it quantizes: LINEAR, MU-LAW (fine when quiet, as phone   */
/* lines were), or 1-BIT (a speaker that can only click); MIX.            */
/* ====================================================================== */
enum { terminal_RATE, terminal_BITS, terminal_MODEL, terminal_MIX, terminal_COUNT };
static const pk_param_info terminal_params[terminal_COUNT] = {
    {"rate", "RATE", "", 0.f, 1.f, 0.3f, 0},
    {"bits", "BITS", "", 1.f, 16.f, 6.f, PK_PARAM_STEPPED},
    {"model", "MODEL", "LINEAR|MU-LAW|1-BIT", 0.f, 2.f, 0.f, PK_PARAM_STEPPED},
    {"mix", "MIX", "", 0.f, 1.f, 1.f, 0},
};
typedef struct {
    float sr, p[terminal_COUNT];
    float hold[2], cnt, pwm[2];
} terminal;
static void *terminal_create(const pk_ctx *ctx) {
    terminal *m = (terminal *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    FB_DEFAULTS(terminal, m);
    return m;
}
static void terminal_destroy(void *self) { free(self); }
static void terminal_reset(void *self) {
    terminal *m = (terminal *)self;
    m->hold[0] = m->hold[1] = m->cnt = m->pwm[0] = m->pwm[1] = 0.f;
}
FB_SETTER(terminal)
static inline float term_q(float x, float levels, int model) {
    x = clampf(x, -1.f, 1.f);
    if (model == 1) { /* mu-law: squeeze, quantize, expand */
        float s = x < 0.f ? -1.f : 1.f, y = s * logf(1.f + 255.f * fabsf(x)) / logf(256.f);
        y = roundf(y * levels) / levels;
        return s * (powf(256.f, fabsf(y)) - 1.f) / 255.f;
    }
    return roundf(x * levels) / levels;
}
static void terminal_process(void *self, float *io, int frames) {
    terminal *m = (terminal *)self;
    const float every = 1.f + 39.f * m->p[terminal_RATE] * m->p[terminal_RATE];
    const float levels = powf(2.f, m->p[terminal_BITS] - 1.f);
    const int model = (int)(m->p[terminal_MODEL] + 0.5f);
    const float mix = m->p[terminal_MIX], dry = 1.f - mix;
    for (int i = 0; i < frames; i++) {
        if (m->cnt <= 0.f) {
            for (int c = 0; c < 2; c++) m->hold[c] = model == 2 ? io[2 * i + c] : term_q(io[2 * i + c], levels, model);
            m->cnt += every;
        }
        m->cnt -= 1.f;
        for (int c = 0; c < 2; c++) {
            float w = m->hold[c];
            if (model == 2) { /* one bit: on or off, its share of time carrying the level */
                m->pwm[c] += 0.5f * (w + 1.f) * 0.5f;
                float y = m->pwm[c] >= 1.f ? 1.f : -1.f;
                if (m->pwm[c] >= 1.f) m->pwm[c] -= 1.f;
                w = y * 0.5f;
            }
            io[2 * i + c] = io[2 * i + c] * dry + w * mix;
        }
    }
}

/* ====================================================================== */
/* registry                                                               */
/* ====================================================================== */
static const pk_module_desc modules[] = {
    FB_DESC(cwo, "cwo", "CWO"),           FB_DESC(fazer, "fazer", "Fazer"),
    FB_DESC(grid, "grid", "Grid"),        FB_DESC(mother, "mother", "Mother"),
    FB_DESC(nitro, "nitro", "Nitro"),     FB_DESC(phone, "phone", "Phone"),
    FB_DESC(punch, "punch", "Punch"),     FB_DESC(spring, "spring", "Spring"),
    FB_DESC(terminal, "terminal", "Terminal"),
};
const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
