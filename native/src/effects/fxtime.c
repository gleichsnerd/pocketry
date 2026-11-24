/* fxtime.c -- effects that play with time and pitch (library pk_fxtime)
 *
 *   looper      record a loop and play over it: RECORD (on: recording, or
 *               adding to the loop once it has a length), PLAY, OVERDUB (how
 *               much of what is there stays each pass), SPEED (HALF, NORMAL,
 *               DOUBLE), REVERSE, BARS (FREE: the first take sets the length;
 *               1, 2 or 4 bars at the tempo), CLEAR (bump to erase), MIX
 *   harmonizer  two pitch-shifted copies: INTERVAL 1 and 2 in semitones,
 *               SPREAD (them left and right), MIX
 *   shimmer     a large reverb whose tail is shifted up an octave each time
 *               round, so it rises: SIZE, SHIMMER, DAMP, MIX
 *   punchin     performance effects held for a moment: see its section
 *   graindelay  a delay read in short grains: TIME, SPREAD (how far apart
 *               they read), PITCH, DENSITY, FEEDBACK, MIX
 *
 * Shifting pitch here is two crossfaded read heads gliding through a short
 * delay, the classic way: cheap, a little rough on low notes, and a few
 * hertz off the exact interval as the heads cross (heard as a slight chorus).
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

/* ---- a pitch shifter: two heads sliding through a delay ------------------ */
#define PS_LEN 4096
typedef struct {
    float buf[PS_LEN];
    int w;
    float ph; /* 0..1 position of head A in its sweep */
} pshift;
static float pshift_run(pshift *s, float x, float ratio, float window, float sr) {
    s->buf[s->w] = x;
    const float win = clampf(window * sr, 64.f, (float)PS_LEN - 8.f);
    s->ph += (1.f - ratio) / win;
    s->ph -= floorf(s->ph);
    float out = 0.f;
    for (int h = 0; h < 2; h++) {
        float p = s->ph + 0.5f * (float)h;
        p -= floorf(p);
        float d = 4.f + p * win;
        float rp = (float)s->w - d;
        while (rp < 0.f) rp += PS_LEN;
        int i0 = (int)rp;
        float fr = rp - (float)i0;
        float y = s->buf[i0 % PS_LEN] * (1.f - fr) + s->buf[(i0 + 1) % PS_LEN] * fr;
        float g = sinf((float)M_PI * p);
        out += y * g * g; /* each head fades in and out of its sweep; the two always sum to one */
    }
    s->w = (s->w + 1) % PS_LEN;
    return out;
}

/* ====================================================================== */
/* looper                                                                 */
/* ====================================================================== */
#define LOOP_MAX_S 32.f
enum { LP_RECORD, LP_PLAY, LP_OVERDUB, LP_SPEED, LP_REVERSE, LP_BARS, LP_CLEAR, LP_MIX, LP_COUNT };
static const pk_param_info looper_params[LP_COUNT] = {
    {"record", "RECORD", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"play", "PLAY", "", 0.f, 1.f, 1.f, PK_PARAM_TOGGLE},
    {"overdub", "OVERDUB", "", 0.f, 1.f, 0.9f, 0},
    {"speed", "SPEED", "HALF|NORMAL|DOUBLE", 0.f, 2.f, 1.f, PK_PARAM_STEPPED},
    {"reverse", "REVERSE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"bars", "BARS", "FREE|1|2|4", 0.f, 3.f, 0.f, PK_PARAM_STEPPED},
    {"clear", "CLEAR", "", 0.f, 1e6f, 0.f, PK_PARAM_STEPPED},
    {"mix", "LOOP LEVEL", "", 0.f, 1.f, 0.8f, 0},
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[LP_COUNT];
    float *buf;
    int size;      /* frames available */
    int len;       /* the loop's length in frames, 0: none yet */
    double pos;
    int recording_first; /* recording the first take (FREE), so the length grows */
    float clear_seen, fade;
} looper;
static void *looper_create(const pk_ctx *ctx) {
    looper *m = (looper *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->ctx = ctx;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < LP_COUNT; i++) m->p[i] = looper_params[i].def;
    m->size = (int)(LOOP_MAX_S * m->sr);
    m->buf = (float *)calloc((size_t)m->size * 2, sizeof(float));
    if (!m->buf) {
        free(m);
        return NULL;
    }
    return m;
}
static void looper_destroy(void *self) {
    looper *m = (looper *)self;
    free(m->buf);
    free(m);
}
static void looper_reset(void *self) { /* the loop stays: it is the player's take */
    looper *m = (looper *)self;
    m->pos = 0.0;
    m->recording_first = 0;
    m->clear_seen = m->p[LP_CLEAR];
}
static void looper_set_param(void *self, int i, float v) {
    looper *m = (looper *)self;
    if (i < 0 || i >= LP_COUNT) return;
    m->p[i] = v;
    if (i == LP_CLEAR && v != m->clear_seen) {
        m->clear_seen = v;
        memset(m->buf, 0, sizeof(float) * (size_t)m->size * 2);
        m->len = 0;
        m->pos = 0.0;
        m->recording_first = 0;
    }
}
static int looper_bars_len(looper *m) {
    int bars = (int)(m->p[LP_BARS] + 0.5f);
    if (bars == 0 || m->ctx->bpm <= 0.f) return 0;
    int n = bars == 1 ? 1 : (bars == 2 ? 2 : 4);
    int len = (int)((float)n * 4.f * 60.f / m->ctx->bpm * m->sr);
    return len < m->size ? len : m->size;
}
static void looper_process(void *self, float *io, int frames) {
    looper *m = (looper *)self;
    const int rec = m->p[LP_RECORD] > 0.5f, play = m->p[LP_PLAY] > 0.5f;
    const int fixed = looper_bars_len(m);
    if (rec && m->len == 0 && !m->recording_first) { /* a first take begins */
        m->recording_first = 1;
        m->pos = 0.0;
        if (fixed) m->len = fixed;
    }
    if (!rec && m->recording_first) { /* the first take ends: that is the loop */
        m->recording_first = 0;
        if (!m->len) m->len = (int)m->pos > 0 ? (int)m->pos : 0;
        m->pos = 0.0;
    }
    const float od = m->p[LP_OVERDUB], mix = m->p[LP_MIX];
    const int sp = (int)(m->p[LP_SPEED] + 0.5f);
    const double step = (sp == 0 ? 0.5 : sp == 2 ? 2.0 : 1.0) * (m->p[LP_REVERSE] > 0.5f ? -1.0 : 1.0);
    for (int i = 0; i < frames; i++) {
        float inl = io[2 * i], inr = io[2 * i + 1];
        if (m->recording_first && !m->len) { /* free length: write straight on */
            int k = (int)m->pos;
            if (k < m->size) {
                m->buf[2 * k] = inl;
                m->buf[2 * k + 1] = inr;
                m->pos += 1.0;
            }
            continue;
        }
        if (m->len <= 0) continue;
        double p = fmod(m->pos, (double)m->len);
        if (p < 0.0) p += m->len;
        int k = (int)p;
        int k2 = (k + 1) % m->len;
        float fr = (float)(p - k);
        float l = m->buf[2 * k] * (1.f - fr) + m->buf[2 * k2] * fr;
        float r = m->buf[2 * k + 1] * (1.f - fr) + m->buf[2 * k2 + 1] * fr;
        if (rec) { /* add to the loop (the first take of a fixed length writes over silence) */
            m->buf[2 * k] = m->buf[2 * k] * (m->recording_first ? 0.f : od) + inl;
            m->buf[2 * k + 1] = m->buf[2 * k + 1] * (m->recording_first ? 0.f : od) + inr;
        }
        if (play && !m->recording_first) {
            io[2 * i] = inl + l * mix;
            io[2 * i + 1] = inr + r * mix;
        }
        m->pos = p + (rec ? 1.0 : step); /* recording always runs forward at normal speed */
        if (m->recording_first && m->pos >= m->len) m->recording_first = 0;
    }
}
static float looper_readout(void *self, int what) {
    looper *m = (looper *)self;
    if (what == 0) return m->len > 0 ? (float)(fmod(m->pos, (double)m->len) / m->len) : 0.f; /* where, 0..1 */
    if (what == 1) return (float)m->len / m->sr;                                            /* how long, s */
    if (what == 2) return m->recording_first || m->p[LP_RECORD] > 0.5f ? 1.f : 0.f;
    return 0.f;
}

/* ====================================================================== */
/* harmonizer                                                             */
/* ====================================================================== */
enum { HZ_I1, HZ_I2, HZ_SPREAD, HZ_MIX, HZ_COUNT };
static const pk_param_info harm_params[HZ_COUNT] = {
    {"interval1", "INTERVAL 1", "st", -12.f, 12.f, 4.f, PK_PARAM_STEPPED},
    {"interval2", "INTERVAL 2", "st", -12.f, 12.f, 7.f, PK_PARAM_STEPPED},
    {"spread", "SPREAD", "", 0.f, 1.f, 0.6f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.5f, 0},
};
typedef struct {
    float sr, p[HZ_COUNT];
    pshift s[2];
} harm;
static void *harm_create(const pk_ctx *ctx) {
    harm *m = (harm *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < HZ_COUNT; i++) m->p[i] = harm_params[i].def;
    return m;
}
static void harm_destroy(void *self) { free(self); }
static void harm_reset(void *self) {
    harm *m = (harm *)self;
    memset(m->s, 0, sizeof(m->s));
}
static void harm_set_param(void *self, int i, float v) {
    if (i >= 0 && i < HZ_COUNT) ((harm *)self)->p[i] = v;
}
static void harm_process(void *self, float *io, int frames) {
    harm *m = (harm *)self;
    const float r1 = powf(2.f, m->p[HZ_I1] / 12.f), r2 = powf(2.f, m->p[HZ_I2] / 12.f);
    const float sp = m->p[HZ_SPREAD], mix = m->p[HZ_MIX], dry = pk_dry_gain(mix);
    for (int i = 0; i < frames; i++) {
        float x = 0.5f * (io[2 * i] + io[2 * i + 1]);
        float a = pshift_run(&m->s[0], x, r1, 0.037f, m->sr), b = pshift_run(&m->s[1], x, r2, 0.037f, m->sr);
        io[2 * i] = io[2 * i] * dry + mix * (a * (1.f + sp) + b * (1.f - sp)) * 0.5f;
        io[2 * i + 1] = io[2 * i + 1] * dry + mix * (a * (1.f - sp) + b * (1.f + sp)) * 0.5f;
    }
}

/* ====================================================================== */
/* shimmer                                                                */
/* ====================================================================== */
#define SH_LINES 4
#define SH_LEN 8192
enum { SH_SIZE, SH_SHIMMER, SH_DAMP, SH_MIX, SH_COUNT };
static const pk_param_info shimmer_params[SH_COUNT] = {
    {"size", "SIZE", "", 0.f, 1.f, 0.7f, 0},
    {"shimmer", "SHIMMER", "", 0.f, 1.f, 0.5f, 0},
    {"damp", "DAMP", "", 0.f, 1.f, 0.4f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.4f, 0},
};
static const int SH_LENS[SH_LINES] = {2203, 2971, 3557, 4373};
typedef struct {
    float sr, p[SH_COUNT];
    float line[SH_LINES][SH_LEN];
    int w;
    float lp[SH_LINES];
    pshift up;
    float fb_in, up_lp, up_hp;
} shimmer;
static void *shimmer_create(const pk_ctx *ctx) {
    shimmer *m = (shimmer *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < SH_COUNT; i++) m->p[i] = shimmer_params[i].def;
    return m;
}
static void shimmer_destroy(void *self) { free(self); }
static void shimmer_reset(void *self) {
    shimmer *m = (shimmer *)self;
    memset(m->line, 0, sizeof(m->line));
    memset(m->lp, 0, sizeof(m->lp));
    memset(&m->up, 0, sizeof(m->up));
    m->w = 0;
    m->fb_in = 0.f;
    m->up_lp = m->up_hp = 0.f;
}
static void shimmer_set_param(void *self, int i, float v) {
    if (i >= 0 && i < SH_COUNT) ((shimmer *)self)->p[i] = v;
}
static void shimmer_process(void *self, float *io, int frames) {
    shimmer *m = (shimmer *)self;
    const float scale = (0.5f + m->p[SH_SIZE]) * m->sr / 48000.f;
    /* the octave path is filtered (below) so even SHIMMER and SIZE at the top die away */
    const float fb = 0.88f + 0.11f * m->p[SH_SIZE], sh = m->p[SH_SHIMMER];
    const float up_g = 1.f - expf(-2.f * (float)M_PI * 3500.f / m->sr);
    const float damp = 0.3f + 0.7f * (1.f - m->p[SH_DAMP]), mix = m->p[SH_MIX], dry = pk_dry_gain(mix);
    for (int i = 0; i < frames; i++) {
        float x = 0.5f * (io[2 * i] + io[2 * i + 1]);
        float o[SH_LINES];
        for (int k = 0; k < SH_LINES; k++) {
            int d = (int)((float)SH_LENS[k] * scale);
            if (d >= SH_LEN) d = SH_LEN - 1;
            int rp = m->w - d;
            if (rp < 0) rp += SH_LEN;
            o[k] = m->line[k][rp];
            m->lp[k] += (o[k] - m->lp[k]) * damp + TINY;
        }
        /* a Hadamard mix of the four, plus the tail an octave up */
        float a = m->lp[0], b = m->lp[1], c = m->lp[2], d = m->lp[3];
        float h[SH_LINES] = {a + b + c + d, a - b + c - d, a + b - c - d, a - b - c + d};
        float up = pshift_run(&m->up, 0.25f * (a + b + c + d), 2.f, 0.08f, m->sr);
        /* each trip round goes up an octave: keep the top from piling up at the very top */
        m->up_lp += (up - m->up_lp) * up_g;
        m->up_hp += (m->up_lp - m->up_hp) * 0.01f;
        up = m->up_lp - m->up_hp;
        for (int k = 0; k < SH_LINES; k++)
            m->line[k][m->w] = x + pk_soft(fb * (1.f - 0.03f * sh) * (0.5f * h[k] + 0.5f * sh * up));
        m->w = (m->w + 1) % SH_LEN;
        float wl = 0.5f * (o[0] + o[2]), wr = 0.5f * (o[1] + o[3]);
        io[2 * i] = io[2 * i] * dry + wl * mix;
        io[2 * i + 1] = io[2 * i + 1] * dry + wr * mix;
    }
}

/* ====================================================================== */
/* graindelay                                                             */
/* ====================================================================== */
#define GD_LEN 131072 /* 2.7 s at 48 kHz */
#define GD_GRAINS 8
enum { GD_TIME, GD_SPREAD, GD_PITCH, GD_DENSITY, GD_FEEDBACK, GD_MIX, GD_COUNT };
static const pk_param_info graindelay_params[GD_COUNT] = {
    {"time", "TIME", "ms", 20.f, 2000.f, 350.f, PK_PARAM_LOG},
    {"spread", "SPREAD", "", 0.f, 1.f, 0.3f, 0},
    {"pitch", "PITCH", "st", -12.f, 12.f, 0.f, 0},
    {"density", "DENSITY", "Hz", 2.f, 60.f, 16.f, PK_PARAM_LOG},
    {"feedback", "FEEDBACK", "", 0.f, 0.9f, 0.4f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.4f, 0},
};
typedef struct {
    float pos, age, len, pan; /* read position (frames behind the write head), seconds */
    int on;
} grain;
typedef struct {
    float sr, p[GD_COUNT];
    float buf[GD_LEN];
    int w;
    grain g[GD_GRAINS];
    float clock;
    uint32_t rng;
    float last[2];
} graindelay;
static void *graindelay_create(const pk_ctx *ctx) {
    graindelay *m = (graindelay *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < GD_COUNT; i++) m->p[i] = graindelay_params[i].def;
    m->rng = 0x6A1Du;
    return m;
}
static void graindelay_destroy(void *self) { free(self); }
static void graindelay_reset(void *self) {
    graindelay *m = (graindelay *)self;
    memset(m->buf, 0, sizeof(m->buf));
    memset(m->g, 0, sizeof(m->g));
    m->w = 0;
    m->clock = 0.f;
    m->rng = 0x6A1Du;
    m->last[0] = m->last[1] = 0.f;
}
static void graindelay_set_param(void *self, int i, float v) {
    if (i >= 0 && i < GD_COUNT) ((graindelay *)self)->p[i] = v;
}
static void graindelay_process(void *self, float *io, int frames) {
    graindelay *m = (graindelay *)self;
    const float time = m->p[GD_TIME] * 0.001f * m->sr, spread = m->p[GD_SPREAD];
    const float ratio = powf(2.f, m->p[GD_PITCH] / 12.f), dens = m->p[GD_DENSITY];
    const float fb = m->p[GD_FEEDBACK], mix = m->p[GD_MIX], dry = pk_dry_gain(mix);
    const float glen = clampf(2.5f / dens, 0.03f, 0.25f); /* grains overlap about 2.5 deep */
    for (int i = 0; i < frames; i++) {
        float x = 0.5f * (io[2 * i] + io[2 * i + 1]);
        m->buf[m->w] = x + fb * 0.5f * (m->last[0] + m->last[1]);
        m->clock += dens / m->sr;
        if (m->clock >= 1.f) { /* a new grain, somewhere around TIME ago */
            m->clock -= 1.f;
            for (int k = 0; k < GD_GRAINS; k++)
                if (!m->g[k].on) {
                    grain *g = &m->g[k];
                    g->on = 1;
                    g->age = 0.f;
                    g->len = glen;
                    g->pos = clampf(time * (1.f + spread * pk_noise(&m->rng) * 0.5f), 64.f, (float)GD_LEN - 2.f * m->sr);
                    g->pan = spread * pk_noise(&m->rng);
                    break;
                }
        }
        float l = 0.f, r = 0.f;
        for (int k = 0; k < GD_GRAINS; k++) {
            grain *g = &m->g[k];
            if (!g->on) continue;
            float u = g->age / g->len;
            float win = sinf((float)M_PI * u);
            float rp = (float)m->w - g->pos;
            while (rp < 0.f) rp += GD_LEN;
            int i0 = (int)rp;
            float fr = rp - (float)i0;
            float y = (m->buf[i0 % GD_LEN] * (1.f - fr) + m->buf[(i0 + 1) % GD_LEN] * fr) * win;
            l += y * (1.f - fmaxf(0.f, g->pan));
            r += y * (1.f + fminf(0.f, g->pan));
            g->pos += 1.f - ratio; /* reading faster than writing raises the pitch */
            g->pos = clampf(g->pos, 2.f, (float)GD_LEN - 2.f);
            g->age += 1.f / m->sr;
            if (g->age >= g->len) g->on = 0;
        }
        l *= 0.6f;
        r *= 0.6f;
        m->last[0] = l;
        m->last[1] = r;
        m->w = (m->w + 1) % GD_LEN;
        io[2 * i] = io[2 * i] * dry + l * mix;
        io[2 * i + 1] = io[2 * i + 1] * dry + r * mix;
    }
}


/* ====================================================================== */
/* punchin: performance effects held for a moment                         */
/* ====================================================================== */
/* The input is always kept in a ring; holding an effect (EFFECT off OFF)
 * plays a version of it, and letting go (back to OFF) crossfades home.
 *   REPEAT   loops the last DIVISION before the press (a stutter)
 *   ROLL     the same, the loop halving every beat (1/8, 1/16, 1/32 ...)
 *   STOP     the tape slowing to a halt over one beat
 *   LOW      a low-pass closing over a bar     HIGH  a high-pass opening over a bar
 *   REVERSE  the last beat backwards, again and again
 *   GATE     chopped on and off every DIVISION
 *   SLOW     half speed (an octave down) from the press
 *   THROW    the input cut, its echo (a dotted eighth) left ringing
 * AMOUNT is how much of the effect is heard against the dry sound. */
#define PI_RING (1 << 18) /* 5.4 s at 48 kHz */
enum { PI_EFFECT, PI_DIVISION, PI_AMOUNT, PI_COUNT };
enum { PI_OFF, PI_REPEAT, PI_ROLL, PI_STOP, PI_LOW, PI_HIGH, PI_REVERSE, PI_GATE, PI_SLOW, PI_THROW };
static const pk_param_info punchin_params[PI_COUNT] = {
    {"effect", "EFFECT", "OFF|REPEAT|ROLL|STOP|LOW|HIGH|REVERSE|GATE|SLOW|THROW", 0.f, 9.f, 0.f, PK_PARAM_STEPPED},
    {"division", "DIVISION", "1/4|1/8|1/16|1/32", 0.f, 3.f, 1.f, PK_PARAM_STEPPED},
    {"amount", "AMOUNT", "", 0.f, 1.f, 1.f, 0},
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[PI_COUNT];
    float *ring, *echo;
    unsigned w;
    int effect, fading_from; /* the effect held, and the one fading out */
    double e;                /* frames since the press */
    unsigned t0;             /* where the ring was at the press */
    double rp, speed;        /* a moving read head (STOP, SLOW) */
    float mix, mix_target;   /* 0 dry .. 1 effect */
    pk_svf f[2];
    float last[2];
} punchin;
static void *punchin_create(const pk_ctx *ctx) {
    punchin *m = (punchin *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->ctx = ctx;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < PI_COUNT; i++) m->p[i] = punchin_params[i].def;
    m->ring = (float *)calloc((size_t)PI_RING * 2, sizeof(float));
    m->echo = (float *)calloc((size_t)PI_RING * 2, sizeof(float));
    if (!m->ring || !m->echo) {
        free(m->ring);
        free(m->echo);
        free(m);
        return NULL;
    }
    return m;
}
static void punchin_destroy(void *self) {
    punchin *m = (punchin *)self;
    free(m->ring);
    free(m->echo);
    free(m);
}
static void punchin_reset(void *self) {
    punchin *m = (punchin *)self;
    memset(m->ring, 0, sizeof(float) * (size_t)PI_RING * 2);
    memset(m->echo, 0, sizeof(float) * (size_t)PI_RING * 2);
    m->effect = m->fading_from = PI_OFF;
    m->mix = m->mix_target = 0.f;
    memset(m->f, 0, sizeof(m->f));
}
static void punchin_set_param(void *self, int i, float v) {
    punchin *m = (punchin *)self;
    if (i < 0 || i >= PI_COUNT) return;
    m->p[i] = v;
    if (i != PI_EFFECT) return;
    int fx = (int)(v + 0.5f);
    if (fx == m->effect) return;
    if (fx == PI_OFF) { /* let go: fade the held one out */
        m->mix_target = 0.f;
        return;
    }
    m->effect = fx; /* a new press */
    m->e = 0.0;
    m->t0 = m->w;
    m->rp = (double)m->w;
    m->speed = 1.0;
    m->mix_target = 1.f;
    memset(m->f, 0, sizeof(m->f));
}
static inline float pi_read(const punchin *m, double pos, int ch) {
    double p = fmod(pos, (double)PI_RING);
    if (p < 0) p += PI_RING;
    unsigned i0 = (unsigned)p, i1 = (i0 + 1) & (PI_RING - 1);
    float fr = (float)(p - i0);
    return m->ring[2 * i0 + ch] * (1.f - fr) + m->ring[2 * i1 + ch] * fr;
}
/* a loop of `len` frames ending at `end`, read at `t` frames in, with a short fade at its seam */
static inline float pi_loop(const punchin *m, double end, double len, double t, int ch) {
    double at = fmod(t, len);
    float y = pi_read(m, end - len + at, ch);
    const double fade = fmin(96.0, len * 0.25);
    if (at > len - fade) { /* blend into the loop's start */
        float u = (float)((at - (len - fade)) / fade);
        y = y * (1.f - u) + pi_read(m, end - len + (at - (len - fade)) - fade, ch) * u;
    }
    return y;
}
static void punchin_process(void *self, float *io, int frames) {
    punchin *m = (punchin *)self;
    const float bpm = m->ctx->bpm > 0.f ? m->ctx->bpm : 120.f;
    const double beat = 60.0 / bpm * m->sr;
    const int dv = (int)(m->p[PI_DIVISION] + 0.5f);
    const double div = beat * (dv == 0 ? 1.0 : dv == 1 ? 0.5 : dv == 2 ? 0.25 : 0.125);
    const float amount = m->p[PI_AMOUNT];
    const float step = 1.f / (0.006f * m->sr);  /* 6 ms in and out */
    const unsigned echo_d = (unsigned)fmin((double)PI_RING - 1.0, beat * 0.75);
    for (int i = 0; i < frames; i++) {
        float in[2] = {io[2 * i], io[2 * i + 1]};
        m->ring[2 * m->w] = in[0];
        m->ring[2 * m->w + 1] = in[1];
        /* the echo is always fed until a THROW is held, which cuts its input */
        const int throwing = m->effect == PI_THROW && m->mix_target > 0.f;
        const unsigned er = (m->w - echo_d) & (PI_RING - 1);
        const float fb = throwing ? 0.55f + 0.35f * amount : 0.f;
        for (int c = 0; c < 2; c++) m->echo[2 * m->w + c] = (throwing ? 0.f : in[c]) + m->echo[2 * er + c] * fb;
        m->mix += m->mix_target > m->mix ? fminf(step, m->mix_target - m->mix) : -fminf(step, m->mix - m->mix_target);
        if (m->mix <= 0.f && m->mix_target <= 0.f) m->effect = PI_OFF;
        float y[2] = {in[0], in[1]};
        const double e = m->e;
        switch (m->effect) {
        case PI_REPEAT:
            for (int c = 0; c < 2; c++) y[c] = pi_loop(m, (double)m->t0, div, e, c);
            break;
        case PI_ROLL: {
            int halvings = (int)(e / beat);
            double len = beat * 0.5 / (double)(1 << (halvings < 5 ? halvings : 5));
            double t = e - (double)halvings * beat;
            for (int c = 0; c < 2; c++) y[c] = pi_loop(m, (double)m->t0, len, t, c);
            break;
        }
        case PI_STOP:
            m->speed = fmax(0.0, 1.0 - e / beat);
            m->rp += m->speed * m->speed; /* eases out, like a platter */
            for (int c = 0; c < 2; c++) y[c] = m->speed > 0.0 ? pi_read(m, m->rp, c) * (float)fmin(1.0, m->speed * 8.0) : 0.f;
            break;
        case PI_LOW:
        case PI_HIGH: {
            double u = fmin(1.0, e / (4.0 * beat));
            float hz = m->effect == PI_LOW ? 18000.f * powf(0.012f + 0.02f * (1.f - amount), (float)u)
                                           : 20.f * powf(300.f, (float)u);
            float g = pk_svf_g(hz, m->sr), k = pk_svf_k(0.55f);
            for (int c = 0; c < 2; c++) {
                float hi;
                float lo = pk_svf_run(&m->f[c], in[c], g, k, NULL, &hi);
                y[c] = m->effect == PI_LOW ? lo : hi;
            }
            break;
        }
        case PI_REVERSE:
            for (int c = 0; c < 2; c++) y[c] = pi_read(m, (double)m->t0 - 1.0 - fmod(e, beat), c);
            break;
        case PI_GATE: {
            double ph = fmod(e, div) / div; /* open for the first half, with 2 ms edges */
            float g = ph < 0.5 ? (float)fmin(1.0, fmin(ph, 0.5 - ph) * div / 96.0) : 0.f;
            for (int c = 0; c < 2; c++) y[c] = in[c] * g;
            break;
        }
        case PI_SLOW:
            if ((double)m->w - (m->t0 + e * 0.5) > PI_RING - 4096) m->e = 0.0, m->t0 = m->w; /* about to lose it: start again */
            for (int c = 0; c < 2; c++) y[c] = pi_read(m, (double)m->t0 + m->e * 0.5, c);
            break;
        case PI_THROW:
            for (int c = 0; c < 2; c++) y[c] = m->echo[2 * m->w + c];
            break;
        default:
            break;
        }
        const float wet = m->effect == PI_OFF ? 0.f : m->mix * amount;
        io[2 * i] = in[0] * (1.f - wet) + y[0] * wet;
        io[2 * i + 1] = in[1] * (1.f - wet) + y[1] * wet;
        m->w = (m->w + 1) & (PI_RING - 1);
        m->e += 1.0;
    }
}
static float punchin_readout(void *self, int what) {
    punchin *m = (punchin *)self;
    if (what == 0) return m->mix_target > 0.f ? (float)m->effect : 0.f; /* the effect held */
    if (what == 1) return m->mix;                                        /* how far in */
    return 0.f;
}

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "looper", "Looper", PK_EFFECT, LP_COUNT, looper_params, looper_create, looper_destroy,
     looper_reset, looper_set_param, looper_process, NULL, looper_readout, NULL},
    {PK_ABI_VERSION, "harmonizer", "Harmonizer", PK_EFFECT, HZ_COUNT, harm_params, harm_create, harm_destroy,
     harm_reset, harm_set_param, harm_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "shimmer", "Shimmer", PK_EFFECT, SH_COUNT, shimmer_params, shimmer_create, shimmer_destroy,
     shimmer_reset, shimmer_set_param, shimmer_process, NULL, NULL, NULL},
    {PK_ABI_VERSION, "punchin", "Punch-in", PK_EFFECT, PI_COUNT, punchin_params, punchin_create, punchin_destroy,
     punchin_reset, punchin_set_param, punchin_process, NULL, punchin_readout, NULL},
    {PK_ABI_VERSION, "graindelay", "Grain delay", PK_EFFECT, GD_COUNT, graindelay_params, graindelay_create,
     graindelay_destroy, graindelay_reset, graindelay_set_param, graindelay_process, NULL, NULL, NULL},
};
const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
