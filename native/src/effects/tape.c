/* tape.c -- a four-track tape machine (library pk_tape)
 *
 * Put it on the channel of whatever you play: it records that sound onto
 * one of four stereo tracks and plays all four back, mixed with their own
 * LEVEL, PAN and MUTE, on top of what comes in (MONITOR). The tape itself
 * is memory handed over through load_sample (the Python `Tape` owns it and
 * keeps it alive, and edits it while the tape is stopped): four tracks one
 * after another, each `frames` stereo frames, interleaved.
 *
 * SPEED (25..200 %) changes pitch and time together, as tape does, and
 * recording at a speed plays back at the right pitch at that same speed.
 * REVERSE runs it backwards. LOOP repeats LOOP IN..LOOP OUT. GOTO jumps:
 * set GOTO (ms) and bump GOTO N. CHOP repeats the note value under the
 * playhead, locked to the tempo, while it is on; the tape keeps moving
 * underneath and picks up where it would have been. STYLE colours playback:
 * STUDIO clean; VINTAGE a little warmth, wow and top end gone; PORTA more of
 * all three and some hiss; DISC no wow, a band limit and coarser steps.
 *
 * readouts: 0 = position in seconds, 1 = the tape's length in seconds.
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

#define TRACKS 4
enum {
    TP_PLAYING, TP_SPEED, TP_REVERSE, TP_RECORD, TP_REC_TRACK, TP_REC_LEVEL, TP_REC_PAN, TP_LOOP, TP_LOOP_IN,
    TP_LOOP_OUT, TP_GOTO, TP_GOTO_N, TP_CHOP, TP_STYLE, TP_MONITOR,
    TP_LEVEL, TP_PAN = TP_LEVEL + TRACKS, TP_MUTE = TP_PAN + TRACKS, TP_COUNT = TP_MUTE + TRACKS
};
#define MAX_MS 3600000.f
static const pk_param_info tape_params[TP_COUNT] = {
    {"playing", "PLAY", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"speed", "TAPE SPEED", "%", 25.f, 200.f, 100.f, 0},
    {"reverse", "REVERSE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"record", "RECORD", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"rec_track", "TRACK", "1|2|3|4", 0.f, 3.f, 0.f, PK_PARAM_STEPPED},
    {"rec_level", "REC LEVEL", "", 0.f, 1.f, 1.f, 0},
    {"rec_pan", "REC PAN", "", -1.f, 1.f, 0.f, 0},
    {"loop", "LOOP", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"loop_in", "LOOP IN", "ms", 0.f, MAX_MS, 0.f, PK_PARAM_STEPPED},
    {"loop_out", "LOOP OUT", "ms", 0.f, MAX_MS, 2000.f, PK_PARAM_STEPPED},
    {"goto", "GOTO", "ms", 0.f, MAX_MS, 0.f, PK_PARAM_STEPPED},
    {"goto_n", "GOTO N", "", 0.f, 1e6f, 0.f, PK_PARAM_STEPPED},
    {"chop", "CHOP", PK_DIVISIONS, 0.f, 12.f, 0.f, PK_PARAM_STEPPED},
    {"style", "TAPE STYLE", "STUDIO|VINTAGE|PORTA|DISC", 0.f, 3.f, 0.f, PK_PARAM_STEPPED},
    {"monitor", "MONITOR", "", 0.f, 1.f, 1.f, PK_PARAM_TOGGLE},
    {"level1", "LEVEL 1", "", 0.f, 1.f, 0.8f, 0},
    {"level2", "LEVEL 2", "", 0.f, 1.f, 0.8f, 0},
    {"level3", "LEVEL 3", "", 0.f, 1.f, 0.8f, 0},
    {"level4", "LEVEL 4", "", 0.f, 1.f, 0.8f, 0},
    {"pan1", "PAN 1", "", -1.f, 1.f, 0.f, 0},
    {"pan2", "PAN 2", "", -1.f, 1.f, 0.f, 0},
    {"pan3", "PAN 3", "", -1.f, 1.f, 0.f, 0},
    {"pan4", "PAN 4", "", -1.f, 1.f, 0.f, 0},
    {"mute1", "MUTE 1", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"mute2", "MUTE 2", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"mute3", "MUTE 3", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"mute4", "MUTE 4", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
};

typedef struct {
    const pk_ctx *ctx;
    float sr, p[TP_COUNT];
    float *tape;   /* TRACKS * len stereo frames, not ours */
    long len;      /* frames per track */
    double pos;    /* where the tape is, in frames */
    double chop_at;
    int chopping;
    float goto_seen;
    long last_w;   /* the last frame written, so a fast tape fills its gaps */
    double wow, flutter;
    float lp[2], hiss_lp;
    uint32_t rng;
} tape_mod;

static void *tape_create(const pk_ctx *ctx) {
    tape_mod *m = (tape_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->ctx = ctx;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < TP_COUNT; i++) m->p[i] = tape_params[i].def;
    m->rng = 0x7A9Eu;
    m->last_w = -1;
    return m;
}
static void tape_destroy(void *self) { free(self); }
static void tape_reset(void *self) { /* the recording stays: it is the user's, like a sample */
    tape_mod *m = (tape_mod *)self;
    m->pos = 0.0;
    m->chopping = 0;
    m->last_w = -1;
    m->wow = m->flutter = 0.0;
    m->lp[0] = m->lp[1] = m->hiss_lp = 0.f;
    m->rng = 0x7A9Eu;
    m->goto_seen = m->p[TP_GOTO_N];
}
static void tape_set_param(void *self, int i, float v) {
    tape_mod *m = (tape_mod *)self;
    if (i < 0 || i >= TP_COUNT) return;
    m->p[i] = v;
    if (i == TP_GOTO_N && v != m->goto_seen) { /* a jump */
        m->goto_seen = v;
        m->pos = clampf(m->p[TP_GOTO] * 0.001f * m->sr, 0.f, (float)(m->len > 0 ? m->len - 1 : 0));
        m->last_w = -1;
    }
}
static int tape_load(void *self, const float *data, int floats, float sample_rate) {
    tape_mod *m = (tape_mod *)self;
    (void)sample_rate;
    m->tape = (float *)data; /* kept, and written to: see the top of the file */
    m->len = floats / (2 * TRACKS);
    m->pos = 0.0;
    m->last_w = -1;
    return 0;
}
static float tape_readout(void *self, int what) {
    tape_mod *m = (tape_mod *)self;
    if (what == 0) return (float)(m->pos / m->sr);
    if (what == 1) return (float)m->len / m->sr;
    return 0.f;
}

static inline void tape_read(const tape_mod *m, int t, double at, float *l, float *r) {
    if (at < 0.0 || at > (double)(m->len - 2)) {
        *l = *r = 0.f;
        return;
    }
    long i = (long)at;
    float f = (float)(at - (double)i);
    const float *a = m->tape + ((size_t)t * (size_t)m->len + (size_t)i) * 2;
    *l = a[0] + (a[2] - a[0]) * f;
    *r = a[1] + (a[3] - a[1]) * f;
}

static void tape_process(void *self, float *io, int frames) {
    tape_mod *m = (tape_mod *)self;
    const int playing = m->p[TP_PLAYING] > 0.5f && m->tape && m->len > 4;
    const int mon = m->p[TP_MONITOR] > 0.5f;
    if (!playing) {
        if (!mon)
            for (int i = 0; i < 2 * frames; i++) io[i] = 0.f;
        return;
    }
    const double step = (double)(m->p[TP_SPEED] * 0.01f) * (m->p[TP_REVERSE] > 0.5f ? -1.0 : 1.0);
    const int rec = m->p[TP_RECORD] > 0.5f, rt = (int)m->p[TP_REC_TRACK];
    const float rg = m->p[TP_REC_LEVEL], rp = m->p[TP_REC_PAN];
    const float rgl = rg * sqrtf(0.5f * (1.f - rp)) * 1.41421356f, rgr = rg * sqrtf(0.5f * (1.f + rp)) * 1.41421356f;
    float gl[TRACKS], gr[TRACKS];
    for (int t = 0; t < TRACKS; t++) {
        float lv = m->p[TP_MUTE + t] > 0.5f || (rec && t == rt) ? 0.f : m->p[TP_LEVEL + t], pan = m->p[TP_PAN + t];
        gl[t] = lv * fminf(1.f, 1.f - pan);
        gr[t] = lv * fminf(1.f, 1.f + pan);
    }
    const int loop = m->p[TP_LOOP] > 0.5f;
    double lin = m->p[TP_LOOP_IN] * 0.001 * m->sr, lout = m->p[TP_LOOP_OUT] * 0.001 * m->sr;
    if (lout > (double)(m->len - 2)) lout = (double)(m->len - 2);
    const int chop = (int)(m->p[TP_CHOP] + 0.5f);
    double chop_len = 0.0;
    if (chop > 0 && chop < PK_DIVISION_COUNT && m->ctx->bpm > 0.f)
        chop_len = pk_division_beats[chop] * 60.0 / m->ctx->bpm * m->sr * fabs(step);
    if (chop_len > 0.0 && !m->chopping) {
        m->chopping = 1;
        m->chop_at = m->pos;
    } else if (chop_len <= 0.0) {
        m->chopping = 0;
    }
    const int style = (int)(m->p[TP_STYLE] + 0.5f);
    /* wow and flutter, as frames of offset in the read position */
    const float wow_a = style == 1 ? 0.0008f : style == 2 ? 0.0025f : 0.f;
    const float flut_a = style == 2 ? 0.0006f : 0.f;
    const double wow_amp = wow_a * m->sr / (2.0 * M_PI * 0.55), flut_amp = flut_a * m->sr / (2.0 * M_PI * 9.0);
    const float cut = style == 1 ? 12000.f : style == 2 ? 7000.f : style == 3 ? 15000.f : 0.f;
    const float tc = cut > 0.f ? 1.f - expf(-2.f * (float)M_PI * cut / m->sr) : 1.f;
    const float drive = style == 1 ? 1.4f : style == 2 ? 2.2f : 0.f;
    for (int i = 0; i < frames; i++) {
        float inl = io[2 * i], inr = io[2 * i + 1];
        double at = m->pos;
        if (m->chopping) {
            double d = fmod(m->pos - m->chop_at, chop_len);
            if (d < 0.0) d += chop_len;
            at = m->chop_at + (step < 0.0 ? -d : d);
        }
        if (wow_amp > 0.0) {
            m->wow += 0.55 / m->sr;
            m->flutter += 9.0 / m->sr;
            if (m->wow >= 1.0) m->wow -= 1.0;
            if (m->flutter >= 1.0) m->flutter -= 1.0;
            at += wow_amp * sin(2.0 * M_PI * m->wow) + flut_amp * sin(2.0 * M_PI * m->flutter);
        }
        float pl = 0.f, pr = 0.f;
        for (int t = 0; t < TRACKS; t++) {
            if (gl[t] == 0.f && gr[t] == 0.f) continue;
            float l, r;
            tape_read(m, t, at, &l, &r);
            pl += l * gl[t];
            pr += r * gr[t];
        }
        if (style > 0) { /* the machine's colour, on what it plays back */
            if (drive > 0.f) {
                pl = pk_soft(pl * drive) / drive;
                pr = pk_soft(pr * drive) / drive;
            }
            m->lp[0] += (pl - m->lp[0]) * tc + TINY;
            m->lp[1] += (pr - m->lp[1]) * tc + TINY;
            pl = m->lp[0];
            pr = m->lp[1];
            if (style == 2) {
                m->hiss_lp += (pk_noise(&m->rng) - m->hiss_lp) * 0.5f;
                pl += 0.0008f * m->hiss_lp;
                pr += 0.0008f * pk_noise(&m->rng) * 0.7f;
            } else if (style == 3) {
                pl = floorf(pl * 2048.f + 0.5f) / 2048.f;
                pr = floorf(pr * 2048.f + 0.5f) / 2048.f;
            }
        }
        if (rec && !m->chopping) { /* punch in over what was there; a fast tape fills the frames it skips */
            long w = (long)floor(m->pos + 0.5);
            if (w >= 0 && w < m->len) {
                long k = m->last_w >= 0 && labs(w - m->last_w) <= 8 ? m->last_w : w;
                long dir = w > k ? 1 : -1;
                do {
                    if (k != m->last_w || k == w) {
                        float *d = m->tape + ((size_t)rt * (size_t)m->len + (size_t)k) * 2;
                        d[0] = inl * rgl;
                        d[1] = inr * rgr;
                    }
                    if (k == w) break;
                    k += dir;
                } while (1);
                m->last_w = w;
            }
        } else {
            m->last_w = -1;
        }
        io[2 * i] = (mon ? inl : 0.f) + pl;
        io[2 * i + 1] = (mon ? inr : 0.f) + pr;
        m->pos += step;
        if (loop && lout > lin + 1.0) {
            if (step > 0.0 && m->pos >= lout) m->pos -= lout - lin;
            if (step < 0.0 && m->pos < lin) m->pos += lout - lin;
        }
        if (m->pos < 0.0) m->pos = 0.0;
        if (m->pos > (double)(m->len - 1)) m->pos = (double)(m->len - 1);
    }
}

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "tape", "Tape", PK_EFFECT, TP_COUNT, tape_params, tape_create, tape_destroy, tape_reset,
     tape_set_param, tape_process, tape_load, tape_readout, NULL},
};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &modules[0] : NULL; }
