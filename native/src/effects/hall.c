/* hall.c -- a large room's long tail (library pk_hall)
 *
 * A feedback delay network of eight lines, the way large-room reverbs are
 * built: the sound is first smeared by four short allpasses (the first
 * reflections thickening into a wash), then circulates through eight delay
 * lines of unrelated lengths mixed by a Householder matrix, each losing its
 * highs a little on every pass (DAMP) as air and walls do. Two of the lines
 * move very slightly, so the tail never settles into a metallic ring.
 *
 * SIZE sets how big the room is and how long it rings (about 0.8 s to 6 s),
 * PREDELAY the gap before the room answers (a big room answers late), WIDTH
 * how far the tail spreads, MIX the balance (1 on a send bus).
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

#define HL_N 8
#define HL_LINE 8192
#define HL_PRE 8192
#define HL_AP 4
enum { HL_SIZE, HL_DAMP, HL_PREDELAY, HL_WIDTH, HL_MIX, HL_COUNT };
static const pk_param_info hall_params[HL_COUNT] = {
    {"size", "SIZE", "", 0.f, 1.f, 0.6f, 0},
    {"damp", "DAMP", "", 0.f, 1.f, 0.45f, 0},
    {"predelay", "PREDELAY", "ms", 0.f, 120.f, 24.f, 0},
    {"width", "WIDTH", "", 0.f, 1.f, 0.85f, 0},
    {"mix", "MIX", "", 0.f, 1.f, 0.3f, 0},
};
/* the lines' lengths at 48 kHz for the smallest room (mutually prime) */
static const int hl_len[HL_N] = {1153, 1361, 1567, 1741, 1999, 2213, 2459, 2687};
static const int hl_ap_len[HL_AP] = {142, 107, 379, 277};

typedef struct {
    float sr, p[HL_COUNT];
    float *line[HL_N];
    int w;
    float lp[HL_N];
    float pre[HL_PRE];
    int pw;
    float ap[HL_AP][512];
    int apw[HL_AP];
    float mod_ph;
    float sm_size;
} hall;

static void *hall_create(const pk_ctx *ctx) {
    hall *m = (hall *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < HL_COUNT; i++) m->p[i] = hall_params[i].def;
    for (int k = 0; k < HL_N; k++) {
        m->line[k] = (float *)calloc(HL_LINE, sizeof(float));
        if (!m->line[k]) {
            for (int j = 0; j < k; j++) free(m->line[j]);
            free(m);
            return NULL;
        }
    }
    m->sm_size = m->p[HL_SIZE];
    return m;
}
static void hall_destroy(void *self) {
    hall *m = (hall *)self;
    for (int k = 0; k < HL_N; k++) free(m->line[k]);
    free(m);
}
static void hall_reset(void *self) {
    hall *m = (hall *)self;
    for (int k = 0; k < HL_N; k++) memset(m->line[k], 0, HL_LINE * sizeof(float));
    memset(m->lp, 0, sizeof(m->lp));
    memset(m->pre, 0, sizeof(m->pre));
    memset(m->ap, 0, sizeof(m->ap));
    memset(m->apw, 0, sizeof(m->apw));
    m->w = m->pw = 0;
    m->mod_ph = 0.f;
    m->sm_size = m->p[HL_SIZE];
}
static void hall_set_param(void *self, int i, float v) {
    if (i >= 0 && i < HL_COUNT) ((hall *)self)->p[i] = v;
}

static inline float hl_read(const float *line, int w, float d) {
    float rp = (float)w - d;
    while (rp < 0.f) rp += HL_LINE;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return line[i0 & (HL_LINE - 1)] * (1.f - fr) + line[(i0 + 1) & (HL_LINE - 1)] * fr;
}

static void hall_process(void *self, float *io, int frames) {
    hall *m = (hall *)self;
    const float sr_k = m->sr / 48000.f;
    const float damp = clampf(m->p[HL_DAMP], 0.f, 1.f), width = clampf(m->p[HL_WIDTH], 0.f, 1.f);
    const float mix = clampf(m->p[HL_MIX], 0.f, 1.f);
    const float pre = clampf(m->p[HL_PREDELAY], 0.f, 120.f) * m->sr / 1000.f;
    const float glide = 1.f - expf(-1.f / (0.2f * m->sr));
    /* the highs lost on each pass: a one-pole per line */
    const float lp_k = 1.f - expf(-2.f * (float)M_PI * (14000.f - 11500.f * damp) / m->sr);
    const float mod_inc = 0.37f / m->sr;
    /* the room, once a block: its dimensions and each line's share of the decay */
    m->sm_size += (m->p[HL_SIZE] - m->sm_size) * fminf(1.f, glide * (float)frames);
    const float size = clampf(m->sm_size, 0.f, 1.f);
    const float scale = (0.75f + 1.6f * size) * sr_k;
    const float t60 = 0.8f + 5.2f * size * size;                     /* seconds to die away */
    float base[HL_N], gain[HL_N];
    for (int k = 0; k < HL_N; k++) {
        base[k] = fminf((float)hl_len[k] * scale, HL_LINE - 16);
        gain[k] = powf(10.f, -3.f * base[k] / (t60 * m->sr));
    }
    for (int i = 0; i < frames; i++) {
        float l = io[2 * i], r = io[2 * i + 1];
        float x = 0.5f * (l + r);
        /* the room answers after the predelay */
        m->pre[m->pw] = x;
        int rp = m->pw - (int)pre;
        if (rp < 0) rp += HL_PRE;
        x = m->pre[rp & (HL_PRE - 1)];
        m->pw = (m->pw + 1) & (HL_PRE - 1);
        /* the first reflections thicken into a wash */
        for (int a = 0; a < HL_AP; a++) {
            int len = (int)(hl_ap_len[a] * sr_k);
            if (len > 511) len = 511;
            int rd = m->apw[a] - len;
            if (rd < 0) rd += 512;
            float d = m->ap[a][rd];
            float v = x + 0.6f * d;
            m->ap[a][m->apw[a]] = v;
            m->apw[a] = (m->apw[a] + 1) & 511;
            x = d - 0.6f * v;
        }
        /* the network: read every line, lose a little, mix, feed back */
        m->mod_ph += mod_inc;
        if (m->mod_ph >= 1.f) m->mod_ph -= 1.f;
        float wob = sinf(2.f * (float)M_PI * m->mod_ph);
        float y[HL_N], sum = 0.f;
        for (int k = 0; k < HL_N; k++) {
            float d = base[k];
            if (k == 2) d += 7.f * wob;
            if (k == 5) d -= 6.f * wob;
            float v = hl_read(m->line[k], m->w, d);
            m->lp[k] += (v - m->lp[k]) * lp_k;
            y[k] = m->lp[k] * gain[k];
            sum += y[k];
        }
        sum *= 2.f / HL_N;
        float outl = 0.f, outr = 0.f;
        for (int k = 0; k < HL_N; k++) {
            float fb = y[k] - sum;                       /* Householder: every line into every other */
            m->line[k][m->w] = fb + x * 0.5f;
            /* taps for the ears: alternate signs, so left and right differ */
            outl += (k & 1) ? -y[k] : y[k];
            outr += (k & 2) ? -y[k] : y[k];
        }
        outl *= 0.35f;
        outr *= 0.35f;
        float mid = 0.5f * (outl + outr), side = 0.5f * (outl - outr) * width;
        io[2 * i] = l * (1.f - mix) + (mid + side) * mix;
        io[2 * i + 1] = r * (1.f - mix) + (mid - side) * mix;
        m->w = (m->w + 1) & (HL_LINE - 1);
    }
}

static const pk_module_desc hall_desc = {PK_ABI_VERSION, "hall", "Hall", PK_EFFECT, HL_COUNT, hall_params,
                                         hall_create, hall_destroy, hall_reset, hall_set_param, hall_process,
                                         NULL, NULL, NULL};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &hall_desc : NULL; }
