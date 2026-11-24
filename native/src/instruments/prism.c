/* prism.c -- a deep wavetable synth (library pk_prism)
 *
 * Two wavetable oscillators (A and B, each with its own table, unison and
 * warp), a sub and noise, through two filters, with three envelopes, four
 * LFOs, four macros and a matrix of sixteen routes inside each voice: the
 * kind of patch a big software synth makes, on a handheld. Made to receive
 * converted presets (pocketry/audio/host/convert), and to be played as is.
 *
 *   A and B: LEVEL (0 = off), OCTAVE, SEMI, FINE, POSITION, WARP (the cycle
 *     leans), UNISON (1-7), DETUNE, WIDTH (how far the copies spread
 *     across the stereo field), PAN, PHASE (where each note starts) and
 *     RANDOM (how much that start varies).
 *   SUB: LEVEL, OCTAVE (-2, -1, 0 from A's pitch), SHAPE. NOISE: LEVEL, COLOR.
 *   F1 and F2: TYPE (OFF, LOW 12/24, HIGH 12/24, BAND, NOTCH, COMB), CUTOFF,
 *     RESO, DRIVE, KEY (how far the cutoff follows the key) and MIX (the
 *     filtered share). ROUTE: F2 after F1 (SERIAL) or beside it (PARALLEL).
 *   ENV 2, ENV 3: four controls each (ENV 1 is the amp: the shared envelope).
 *   LFO 1-4: RATE (Hz), SYNC (a note value; OFF = RATE), SHAPE, MODE (FREE:
 *     one for all voices; NOTE: each note starts its own).
 *   MACRO 1-4: knobs that do nothing alone; routes give them work.
 *   MOD 1-16: SOURCE, DEST, AMOUNT (-1..1). An amount of 1 moves a control
 *     across its whole range (logarithmically where it is LOG); for pitch,
 *     48 semitones; FINE, 100 cents; AMP and PAN, their whole swing; an
 *     LFO's RATE, its whole range.
 *   then LEVEL, the amp envelope, GLIDE and PLAY MODE.
 *
 * load_sample: a table for A ([0] = 7178) or B ([0] = 7179), as the
 * wavetable engine takes them. Both start with the built-in one.
 *
 * readouts: 0 A's POSITION as heard, 1 the loudest voice's level, 2 and 3
 * A's and B's frame counts, 4 B's POSITION as heard, 10 + n: LFO n's value
 * (the newest voice's, -1..1), 20 + n: ENV n's level (n = 1..3), 100 + 64 f + i: point i
 * of 64 along A's frame f, 20100 + 64 f + i the same for B.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"
#include "pk_table.h"

#define MAGIC_A 7178.f
#define MAGIC_B 7179.f
#define UNI 7
#define NLFO 4
#define NMOD 16
#define CR 32         /* samples between modulation updates */
#define COMB_MAX 4096 /* the comb's longest delay: below 12 Hz at 48 kHz */

#define OSC_PARAMS(p, P, on)                                                                 \
    {p "_level", P " LEVEL", "", 0.f, 1.f, on, 0},                                                 \
    {p "_octave", P " OCTAVE", "", -4.f, 4.f, 0.f, PK_PARAM_STEPPED},                     \
    {p "_semi", P " SEMI", "st", -12.f, 12.f, 0.f, PK_PARAM_STEPPED},                     \
    {p "_fine", P " FINE", "ct", -100.f, 100.f, 0.f, 0},                                   \
    {p "_position", P " POSITION", "", 0.f, 1.f, 0.f, 0},                                  \
    {p "_warp", P " WARP", "", -1.f, 1.f, 0.f, 0},                                         \
    {p "_unison", P " UNISON", "", 1.f, 7.f, 1.f, PK_PARAM_STEPPED},                       \
    {p "_detune", P " DETUNE", "ct", 0.f, 100.f, 15.f, 0},                                 \
    {p "_width", P " WIDTH", "", 0.f, 1.f, 0.8f, 0},                                       \
    {p "_pan", P " PAN", "", -1.f, 1.f, 0.f, 0},                                           \
    {p "_phase", P " PHASE", "", 0.f, 1.f, 0.f, 0},                                        \
    {p "_random", P " RANDOM", "", 0.f, 1.f, 1.f, 0}
#define FILTER_TYPES "OFF|LOW 12|LOW 24|HIGH 12|HIGH 24|BAND|NOTCH|COMB"
#define FILTER_PARAMS(p, P, on)                                                            \
    {p "_type", P " TYPE", FILTER_TYPES, 0.f, 7.f, on, PK_PARAM_STEPPED},                  \
    {p "_cutoff", P " CUTOFF", "Hz", 20.f, 20000.f, 2000.f, PK_PARAM_LOG},                 \
    {p "_reso", P " RESO", "", 0.f, 1.f, 0.2f, 0},                                         \
    {p "_drive", P " DRIVE", "", 0.f, 1.f, 0.f, 0},                                        \
    {p "_key", P " KEY", "", 0.f, 1.f, 0.f, 0},                                            \
    {p "_mix", P " MIX", "", 0.f, 1.f, 1.f, 0}
#define ENV_PARAMS(p, P, a, d, s, r)                                                       \
    {p "_attack", P " ATTACK", "ms", 0.5f, 10000.f, a, PK_PARAM_LOG},                      \
    {p "_decay", P " DECAY", "ms", 5.f, 20000.f, d, PK_PARAM_LOG},                         \
    {p "_sustain", P " SUSTAIN", "", 0.f, 1.f, s, 0},                                      \
    {p "_release", P " RELEASE", "ms", 5.f, 20000.f, r, PK_PARAM_LOG}
#define LFO_SHAPES "SINE|TRIANGLE|SAW UP|SAW DOWN|SQUARE|RANDOM|SMOOTH"
#define LFO_PARAMS(p, P, rate)                                                             \
    {p "_rate", P " RATE", "Hz", 0.02f, 40.f, rate, PK_PARAM_LOG},                         \
    {p "_sync", P " SYNC", PK_DIVISIONS, 0.f, 15.f, 0.f, PK_PARAM_STEPPED},                \
    {p "_shape", P " SHAPE", LFO_SHAPES, 0.f, 6.f, 0.f, PK_PARAM_STEPPED},                 \
    {p "_mode", P " MODE", "FREE|NOTE", 0.f, 1.f, 1.f, PK_PARAM_STEPPED}
#define SOURCES "OFF|ENV 1|ENV 2|ENV 3|LFO 1|LFO 2|LFO 3|LFO 4|VELOCITY|KEY|MACRO 1|MACRO 2|MACRO 3|MACRO 4|NOTE RANDOM"
enum { S_OFF, S_ENV1, S_ENV2, S_ENV3, S_LFO1, S_LFO2, S_LFO3, S_LFO4, S_VEL, S_KEY, S_MACRO1, S_MACRO2, S_MACRO3,
       S_MACRO4, S_RANDOM, S_COUNT };
#define DESTS                                                                                                  \
    "OFF|A LEVEL|A PITCH|A FINE|A POSITION|A WARP|A DETUNE|A PAN|B LEVEL|B PITCH|B FINE|B POSITION|B WARP|"    \
    "B DETUNE|B PAN|SUB LEVEL|NOISE LEVEL|F1 CUTOFF|F1 RESO|F1 DRIVE|F1 MIX|F2 CUTOFF|F2 RESO|F2 DRIVE|F2 MIX|" \
    "LFO 1 RATE|LFO 2 RATE|LFO 3 RATE|LFO 4 RATE|AMP|PAN|PITCH"
enum { D_OFF, D_A_LEVEL, D_A_PITCH, D_A_FINE, D_A_POS, D_A_WARP, D_A_DETUNE, D_A_PAN, D_B_LEVEL, D_B_PITCH, D_B_FINE,
       D_B_POS, D_B_WARP, D_B_DETUNE, D_B_PAN, D_SUB, D_NOISE, D_F1_CUT, D_F1_RES, D_F1_DRV, D_F1_MIX, D_F2_CUT,
       D_F2_RES, D_F2_DRV, D_F2_MIX, D_LFO1, D_LFO2, D_LFO3, D_LFO4, D_AMP, D_PAN, D_PITCH, D_COUNT };
#define MOD_PARAMS(n)                                                                      \
    {"mod" #n "_source", "MOD " #n " SOURCE", SOURCES, 0.f, 14.f, 0.f, PK_PARAM_STEPPED},  \
    {"mod" #n "_dest", "MOD " #n " DEST", DESTS, 0.f, 31.f, 0.f, PK_PARAM_STEPPED},        \
    {"mod" #n "_amount", "MOD " #n " AMOUNT", "", -1.f, 1.f, 0.f, 0}

enum { OSC_LEVEL, OSC_OCTAVE, OSC_SEMI, OSC_FINE, OSC_POS, OSC_WARP, OSC_UNISON, OSC_DETUNE, OSC_WIDTH, OSC_PAN,
       OSC_PHASE, OSC_RANDOM, OSC_N };
enum { FL_TYPE, FL_CUT, FL_RES, FL_DRV, FL_KEY, FL_MIX, FL_N };
enum { prism_A = 0, prism_B = prism_A + OSC_N, prism_SUB_LEVEL = prism_B + OSC_N, prism_SUB_OCTAVE, prism_SUB_SHAPE,
       prism_NOISE_LEVEL, prism_NOISE_COLOR, prism_F1, prism_F2 = prism_F1 + FL_N, prism_ROUTE = prism_F2 + FL_N,
       prism_ENV2, prism_ENV3 = prism_ENV2 + 4, prism_LFO = prism_ENV3 + 4, prism_MACRO = prism_LFO + 4 * NLFO,
       prism_MOD = prism_MACRO + 4, prism_LEVEL = prism_MOD + 3 * NMOD, prism_COUNT = prism_LEVEL + PK_POLY_COUNT };

static const pk_param_info prism_params[prism_COUNT] = {
    OSC_PARAMS("a", "A", 0.8f),
    OSC_PARAMS("b", "B", 0.f), /* B starts silent */
    {"sub_level", "SUB LEVEL", "", 0.f, 1.f, 0.f, 0},
    {"sub_octave", "SUB OCTAVE", "-2|-1|0", 0.f, 2.f, 1.f, PK_PARAM_STEPPED},
    {"sub_shape", "SUB SHAPE", "SINE|TRIANGLE|SAW|SQUARE", 0.f, 3.f, 0.f, PK_PARAM_STEPPED},
    {"noise_level", "NOISE LEVEL", "", 0.f, 1.f, 0.f, 0},
    {"noise_color", "NOISE COLOR", "", -1.f, 1.f, 0.f, 0},
    FILTER_PARAMS("f1", "F1", 2.f),
    FILTER_PARAMS("f2", "F2", 0.f),
    {"route", "ROUTE", "SERIAL|PARALLEL", 0.f, 1.f, 0.f, PK_PARAM_STEPPED},
    ENV_PARAMS("env2", "ENV 2", 5.f, 600.f, 0.3f, 400.f),
    ENV_PARAMS("env3", "ENV 3", 5.f, 1500.f, 0.f, 400.f),
    LFO_PARAMS("lfo1", "LFO 1", 2.f),
    LFO_PARAMS("lfo2", "LFO 2", 0.5f),
    LFO_PARAMS("lfo3", "LFO 3", 5.f),
    LFO_PARAMS("lfo4", "LFO 4", 0.1f),
    {"macro1", "MACRO 1", "", 0.f, 1.f, 0.f, 0},
    {"macro2", "MACRO 2", "", 0.f, 1.f, 0.f, 0},
    {"macro3", "MACRO 3", "", 0.f, 1.f, 0.f, 0},
    {"macro4", "MACRO 4", "", 0.f, 1.f, 0.f, 0},
    MOD_PARAMS(1), MOD_PARAMS(2), MOD_PARAMS(3), MOD_PARAMS(4), MOD_PARAMS(5), MOD_PARAMS(6), MOD_PARAMS(7),
    MOD_PARAMS(8), MOD_PARAMS(9), MOD_PARAMS(10), MOD_PARAMS(11), MOD_PARAMS(12), MOD_PARAMS(13), MOD_PARAMS(14),
    MOD_PARAMS(15), MOD_PARAMS(16),
    PK_POLY_PARAMS(2.f, 400.f, 0.8f, 300.f),
};

typedef struct { /* a second or third envelope, run CR samples at a time */
    float level;
    int stage;
} env;
typedef struct {
    double ph[2][UNI];
    float sub_ph;
    pk_svf f[2][2][2]; /* filter, stage (24 dB = two), channel */
    float *comb[2];    /* per filter: 2 channels of COMB_MAX */
    int comb_at[2];
    float dc[2][2];
    env e2, e3;
    float lfo_ph[NLFO], lfo_held[NLFO], lfo_prev[NLFO];
    float noise_lp[2];
    float rnd;
} pvoice;
typedef struct {
    const pk_ctx *ctx;
    float sr, p[prism_COUNT];
    pk_poly poly;
    float *mip[2];
    int frames[2];
    pvoice v[PK_POLY_VOICES];
    float *combs;
    float lfo_ph[NLFO], lfo_held[NLFO], lfo_prev[NLFO]; /* the FREE ones */
    uint32_t rng;
    int newest;
    float show[5], show_lfo[NLFO], show_env[3];
} prism;

static float urand(uint32_t *s) {
    *s = *s * 1664525u + 1013904223u;
    return (float)(*s >> 8) / 16777216.f;
}

/* ---- modulation ---------------------------------------------------------------------------- */
static float env_step(env *e, int gate, float a, float d, float s, float r, float sr, int n) {
    switch (e->stage) {
    case PK_ENV_ATTACK:
        e->level += (float)n / pk_frames(a, sr);
        if (e->level >= 1.f) e->level = 1.f, e->stage = gate ? PK_ENV_DECAY : PK_ENV_RELEASE;
        break;
    case PK_ENV_DECAY:
        e->level = s + (e->level - s) * expf(-6.9078f * (float)n / pk_frames(d, sr));
        if (!gate) e->stage = PK_ENV_RELEASE;
        break;
    case PK_ENV_RELEASE:
        e->level = pk_fade(e->level, expf(-6.9078f * (float)n / pk_frames(r, sr)));
        if (e->level < 1e-4f) e->level = 0.f, e->stage = PK_ENV_IDLE;
        break;
    default: e->level = 0.f; break;
    }
    return e->level;
}
/* An LFO's value at phase `ph` (0..1); `held` and `prev` are its random steps. */
static float lfo_shape(int shape, float ph, float held, float prev) {
    switch (shape) {
    case 1: return ph < 0.5f ? 4.f * ph - 1.f : 3.f - 4.f * ph;
    case 2: return 2.f * ph - 1.f;
    case 3: return 1.f - 2.f * ph;
    case 4: return ph < 0.5f ? 1.f : -1.f;
    case 5: return held;
    case 6: {
        float t = ph * ph * (3.f - 2.f * ph);
        return prev + (held - prev) * t;
    }
    default: return sinf(2.f * (float)M_PI * ph);
    }
}
static float lfo_hz(prism *m, int i, float mod) {
    const float *q = m->p + prism_LFO + 4 * i;
    int sync = (int)(q[1] + 0.5f);
    float hz;
    if (sync > 0 && sync < PK_DIVISION_COUNT) {
        float bpm = m->ctx && m->ctx->bpm > 0.f ? m->ctx->bpm : 120.f;
        hz = bpm / 60.f / pk_division_beats[sync];
    } else {
        hz = q[0];
    }
    return hz * powf(2000.f, mod); /* the whole range, 0.02..40 Hz, is about 2000x */
}
/* Advance an LFO by n samples; returns its value. */
static float lfo_run(prism *m, int i, float *ph, float *held, float *prev, float hz, int n) {
    int shape = (int)(m->p[prism_LFO + 4 * i + 2] + 0.5f);
    float v = lfo_shape(shape, *ph, *held, *prev);
    *ph += hz * (float)n / m->sr;
    if (*ph >= 1.f) {
        *ph -= floorf(*ph);
        *prev = *held;
        *held = urand(&m->rng) * 2.f - 1.f;
    }
    return v;
}

/* A control's value moved by `mod` (a sum of amounts times sources), kept in its range. */
static float modded(const prism *m, int param, float mod) {
    const pk_param_info *in = &prism_params[param];
    float v = m->p[param];
    if (mod == 0.f) return v;
    if (in->flags & PK_PARAM_LOG) v *= powf(in->max / in->min, mod);
    else v += mod * (in->max - in->min);
    return clampf(v, in->min, in->max);
}

/* ---- sound --------------------------------------------------------------------------------- */
typedef struct { /* one oscillator, worked out for a voice's next CR samples */
    float amp, l_amp[UNI], r_amp[UNI];
    double inc[UNI];
    const float *ta, *tb;
    int len, n;
    float ff, wexp;
} osc_now;

static void osc_setup(prism *m, int which, float note, const float *mod, osc_now *o) {
    const int base = which ? prism_B : prism_A;
    const int dl = which ? D_B_LEVEL : D_A_LEVEL;
    o->amp = modded(m, base + OSC_LEVEL, mod[dl]);
    o->n = 0;
    if (o->amp <= 0.0001f || !m->mip[which]) return;
    const int frames = m->frames[which];
    float pos = modded(m, base + OSC_POS, mod[which ? D_B_POS : D_A_POS]) * (float)(frames - 1);
    int f0 = (int)pos;
    if (f0 > frames - 2) f0 = frames - 2 < 0 ? 0 : frames - 2;
    int f1 = frames > 1 ? f0 + 1 : f0;
    o->ff = frames > 1 ? clampf(pos - (float)f0, 0.f, 1.f) : 0.f;
    float warp = modded(m, base + OSC_WARP, mod[which ? D_B_WARP : D_A_WARP]);
    o->wexp = warp == 0.f ? 0.f : powf(4.f, -warp);
    float pitch = note + 12.f * roundf(m->p[base + OSC_OCTAVE]) + roundf(m->p[base + OSC_SEMI]) +
                  (m->p[base + OSC_FINE] + 100.f * mod[which ? D_B_FINE : D_A_FINE]) / 100.f +
                  48.f * (mod[which ? D_B_PITCH : D_A_PITCH] + mod[D_PITCH]);
    float hz = pk_note_hz(pitch);
    int uni = (int)(m->p[base + OSC_UNISON] + 0.5f);
    if (uni < 1) uni = 1;
    if (uni > UNI) uni = UNI;
    float det = modded(m, base + OSC_DETUNE, mod[which ? D_B_DETUNE : D_A_DETUNE]);
    float width = m->p[base + OSC_WIDTH];
    float pan = clampf(modded(m, base + OSC_PAN, mod[which ? D_B_PAN : D_A_PAN]) + mod[D_PAN], -1.f, 1.f);
    float norm = 1.f / sqrtf((float)uni);
    int level = wt_level(hz * powf(2.f, det / 1200.f), m->sr);
    o->len = WT_N >> level;
    o->ta = m->mip[which] + (size_t)f0 * 2 * WT_N + wt_offset(level);
    o->tb = m->mip[which] + (size_t)f1 * 2 * WT_N + wt_offset(level);
    for (int u = 0; u < uni; u++) {
        float spread = uni > 1 ? (float)u / (uni - 1) * 2.f - 1.f : 0.f;
        o->inc[u] = hz * powf(2.f, spread * det / 1200.f) / m->sr;
        float p = clampf(pan + spread * width, -1.f, 1.f);
        float a = (p + 1.f) * 0.25f * (float)M_PI; /* equal power */
        o->l_amp[u] = cosf(a) * 1.4142f * norm * o->amp;
        o->r_amp[u] = sinf(a) * 1.4142f * norm * o->amp;
    }
    o->n = uni;
}
static inline void osc_run(const osc_now *o, double *ph, float *l, float *r) {
    for (int u = 0; u < o->n; u++) {
        double p = ph[u];
        double wp = o->wexp == 0.f ? p : pow(p, o->wexp);
        float s = wt_read(o->ta, o->len, wp) * (1.f - o->ff) + wt_read(o->tb, o->len, wp) * o->ff;
        *l += s * o->l_amp[u];
        *r += s * o->r_amp[u];
        p += o->inc[u];
        ph[u] = p - floor(p);
    }
}

typedef struct {
    int type;
    float g, k, drive, mix, gain;
    int delay;
    float fb;
} filt_now;
static void filt_setup(prism *m, int which, float note, const float *mod, filt_now *f) {
    const int base = which ? prism_F2 : prism_F1;
    const int dc = which ? D_F2_CUT : D_F1_CUT;
    f->type = (int)(m->p[base + FL_TYPE] + 0.5f);
    if (!f->type) return;
    float cut = modded(m, base + FL_CUT, mod[dc]);
    cut *= powf(2.f, (note - 60.f) / 12.f * m->p[base + FL_KEY]);
    cut = clampf(cut, 20.f, m->sr * 0.45f);
    float res = modded(m, base + FL_RES, mod[dc + 1]);
    f->drive = modded(m, base + FL_DRV, mod[dc + 2]);
    f->mix = modded(m, base + FL_MIX, mod[dc + 3]);
    f->gain = 1.f + f->drive * 7.f;
    if (f->type == 7) { /* comb: a delay one cycle of the cutoff long, fed back by RESO */
        int d = (int)(m->sr / cut + 0.5f);
        f->delay = d < 1 ? 1 : (d >= COMB_MAX ? COMB_MAX - 1 : d);
        f->fb = 0.97f * res;
        return;
    }
    f->g = pk_svf_g(cut, m->sr);
    f->k = pk_svf_k(f->type == 2 || f->type == 4 ? res * 0.92f : res);
}
static inline float filt_run(const filt_now *f, pvoice *v, int which, int ch, float x) {
    if (!f->type) return x;
    float in = f->drive > 0.f ? pk_soft(x * f->gain) / sqrtf(f->gain) : x;
    float y;
    if (f->type == 7) {
        float *buf = v->comb[which] + ch * COMB_MAX;
        int r = v->comb_at[which] - f->delay;
        if (r < 0) r += COMB_MAX;
        y = in + f->fb * buf[r];
        buf[v->comb_at[which]] = pk_soft(y);
    } else {
        float band, high;
        pk_svf *s = v->f[which][0] + ch;
        float low = pk_svf_run(s, in, f->g, f->k, &band, &high);
        switch (f->type) {
        case 1: y = low; break;
        case 2: y = pk_svf_run(v->f[which][1] + ch, low, f->g, f->k, NULL, NULL); break;
        case 3: y = high; break;
        case 4: {
            float b2, h2;
            pk_svf_run(v->f[which][1] + ch, high, f->g, f->k, &b2, &h2);
            y = h2;
            break;
        }
        case 5: y = band; break;
        default: y = low + high; break;
        }
    }
    return x + (y - x) * f->mix;
}

static void prism_start(prism *m, int i, int fresh) {
    pvoice *v = &m->v[i];
    m->newest = i;
    v->rnd = urand(&m->rng);
    v->e2.stage = v->e3.stage = PK_ENV_ATTACK;
    if (!fresh) return; /* a retriggered voice carries on from where it is: no click */
    v->e2.level = v->e3.level = 0.f;
    for (int w = 0; w < 2; w++) {
        const int base = w ? prism_B : prism_A;
        for (int u = 0; u < UNI; u++) {
            float r = m->p[base + OSC_RANDOM] * urand(&m->rng);
            float p = m->p[base + OSC_PHASE] + r;
            v->ph[w][u] = p - floorf(p);
        }
    }
    v->sub_ph = 0.f;
    memset(v->f, 0, sizeof(v->f));
    memset(v->dc, 0, sizeof(v->dc));
    v->noise_lp[0] = v->noise_lp[1] = 0.f;
    for (int w = 0; w < 2; w++) memset(v->comb[w], 0, sizeof(float) * 2 * COMB_MAX);
    for (int l = 0; l < NLFO; l++) {
        v->lfo_ph[l] = 0.f;
        v->lfo_prev[l] = v->lfo_held[l];
        v->lfo_held[l] = urand(&m->rng) * 2.f - 1.f;
    }
}

static void prism_process(void *self, float *io, int frames) {
    prism *m = (prism *)self;
    PK_POLY_ENV(prism, m, ampenv);
    const float level = PK_POLY_LEVEL(prism, m) * 0.35f;
    const int route = (int)(m->p[prism_ROUTE] + 0.5f);
    int routes[NMOD][2];
    float amounts[NMOD];
    int nr = 0;
    for (int r = 0; r < NMOD; r++) {
        const float *q = m->p + prism_MOD + 3 * r;
        int s = (int)(q[0] + 0.5f), d = (int)(q[1] + 0.5f);
        if (s > S_OFF && s < S_COUNT && d > D_OFF && d < D_COUNT && q[2] != 0.f) {
            routes[nr][0] = s, routes[nr][1] = d, amounts[nr++] = q[2];
        }
    }
    /* the FREE LFOs move once for everyone (at their own rate: a route on the rate is per voice, NOTE only) */
    float free_now[NLFO];
    for (int l = 0; l < NLFO; l++)
        free_now[l] = lfo_run(m, l, &m->lfo_ph[l], &m->lfo_held[l], &m->lfo_prev[l], lfo_hz(m, l, 0.f), frames);
    float loud = 0.f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *pv = &m->poly.v[vi];
        if (pk_voice_idle(pv)) continue;
        pvoice *v = &m->v[vi];
        const float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(prism, m), frames);
        for (int at = 0; at < frames; at += CR) {
            const int n = frames - at < CR ? frames - at : CR;
            /* the sources, then each destination's sum */
            float src[S_COUNT] = {0};
            src[S_ENV1] = pv->env;
            const float *e2 = m->p + prism_ENV2, *e3 = m->p + prism_ENV3;
            src[S_ENV2] = env_step(&v->e2, pv->gate, e2[0], e2[1], e2[2], e2[3], m->sr, n);
            src[S_ENV3] = env_step(&v->e3, pv->gate, e3[0], e3[1], e3[2], e3[3], m->sr, n);
            float mod[D_COUNT] = {0};
            for (int pass = 0; pass < 2; pass++) { /* LFO rates first: they can be moved by routes */
                if (pass == 1) {
                    for (int l = 0; l < NLFO; l++) {
                        int mode = (int)(m->p[prism_LFO + 4 * l + 3] + 0.5f);
                        src[S_LFO1 + l] = mode ? lfo_run(m, l, &v->lfo_ph[l], &v->lfo_held[l], &v->lfo_prev[l],
                                                         lfo_hz(m, l, mod[D_LFO1 + l]), n)
                                               : free_now[l];
                    }
                }
                src[S_VEL] = pv->vel;
                src[S_KEY] = ((float)pv->note - 60.f) / 60.f;
                for (int k = 0; k < 4; k++) src[S_MACRO1 + k] = m->p[prism_MACRO + k];
                src[S_RANDOM] = v->rnd * 2.f - 1.f;
                for (int r = 0; r < nr; r++) {
                    int d = routes[r][1];
                    int lfo_dest = d >= D_LFO1 && d <= D_LFO4;
                    if (pass == 0 ? lfo_dest : !lfo_dest) mod[d] += src[routes[r][0]] * amounts[r];
                }
            }
            if (vi == m->newest) {
                for (int l = 0; l < NLFO; l++) m->show_lfo[l] = src[S_LFO1 + l];
                m->show_env[0] = src[S_ENV1], m->show_env[1] = src[S_ENV2], m->show_env[2] = src[S_ENV3];
            }
            osc_now a, b;
            osc_setup(m, 0, note, mod, &a);
            osc_setup(m, 1, note, mod, &b);
            filt_now f1, f2;
            filt_setup(m, 0, note, mod, &f1);
            filt_setup(m, 1, note, mod, &f2);
            const float sub = modded(m, prism_SUB_LEVEL, mod[D_SUB]);
            const int sub_shape = (int)(m->p[prism_SUB_SHAPE] + 0.5f);
            const float sub_inc = pk_note_hz(note + 48.f * mod[D_PITCH] + 12.f * (roundf(m->p[prism_SUB_OCTAVE]) - 2.f) +
                                             12.f * roundf(m->p[prism_A + OSC_OCTAVE]) +
                                             roundf(m->p[prism_A + OSC_SEMI])) / m->sr;
            const float noise = modded(m, prism_NOISE_LEVEL, mod[D_NOISE]);
            const float color = m->p[prism_NOISE_COLOR];
            const float nlp = color < 0.f ? 0.02f + 0.98f * (1.f + color) : 1.f; /* darker: a gentler low-pass */
            const float amp_mod = clampf(1.f + mod[D_AMP], 0.f, 2.f);
            for (int i = at; i < at + n; i++) {
                float l = 0.f, r = 0.f;
                osc_run(&a, v->ph[0], &l, &r);
                osc_run(&b, v->ph[1], &l, &r);
                if (sub > 0.f) {
                    float ph = v->sub_ph, s;
                    switch (sub_shape) {
                    case 1: s = ph < 0.5f ? 4.f * ph - 1.f : 3.f - 4.f * ph; break;
                    case 2: s = pk_saw(ph, sub_inc); break;
                    case 3: s = pk_pulse(ph, sub_inc, 0.5f); break;
                    default: s = sinf(2.f * (float)M_PI * ph); break;
                    }
                    l += s * sub;
                    r += s * sub;
                    v->sub_ph += sub_inc;
                    if (v->sub_ph >= 1.f) v->sub_ph -= 1.f;
                }
                if (noise > 0.f) {
                    for (int c = 0; c < 2; c++) {
                        float w = pk_noise(&m->rng);
                        v->noise_lp[c] += (w - v->noise_lp[c]) * nlp;
                        float x = color > 0.f ? w + (w - v->noise_lp[c]) * color : v->noise_lp[c];
                        if (c) r += x * noise * 0.5f;
                        else l += x * noise * 0.5f;
                    }
                }
                float y[2] = {l, r};
                for (int c = 0; c < 2; c++) {
                    float x = y[c];
                    if (route == 1 && f2.type && f1.type) {
                        x = 0.5f * (filt_run(&f1, v, 0, c, x) + filt_run(&f2, v, 1, c, x));
                    } else {
                        x = filt_run(&f1, v, 0, c, x);
                        x = filt_run(&f2, v, 1, c, x);
                    }
                    y[c] = x;
                }
                for (int w = 0; w < 2; w++)
                    if ((w ? f2.type : f1.type) == 7) v->comb_at[w] = (v->comb_at[w] + 1) % COMB_MAX;
                float e = pk_voice_adsr(pv, &ampenv) * pv->vel * level * amp_mod;
                io[2 * i] += y[0] * e;
                io[2 * i + 1] += y[1] * e;
                if (e > loud) loud = e;
            }
            if (vi == m->newest) {
                m->show[0] = a.n && m->frames[0] > 1 ? clampf(modded(m, prism_A + OSC_POS, mod[D_A_POS]), 0.f, 1.f) : 0.f;
                m->show[4] = b.n && m->frames[1] > 1 ? clampf(modded(m, prism_B + OSC_POS, mod[D_B_POS]), 0.f, 1.f) : 0.f;
            }
        }
    }
    m->show[1] = fminf(1.f, loud * 3.f);
}

static int prism_load(void *self, const float *data, int frames, float sr) {
    prism *m = (prism *)self;
    (void)sr;
    if (frames < 2 || (data[0] != MAGIC_A && data[0] != MAGIC_B)) return -1;
    int w = data[0] == MAGIC_B, count = 0;
    float *mip = wt_load_table(data, frames, &count);
    if (!mip) return -1;
    free(m->mip[w]);
    m->mip[w] = mip;
    m->frames[w] = count;
    return 0;
}
static float prism_readout(void *self, int what) {
    prism *m = (prism *)self;
    if (what == 0 || what == 1 || what == 4) return m->show[what];
    if (what == 2 || what == 3) return (float)m->frames[what - 2];
    if (what >= 10 && what < 10 + NLFO) return m->show_lfo[what - 10];
    if (what >= 21 && what <= 23) return m->show_env[what - 21];
    if (what >= 100 && what < 100 + 2 * 20000) { /* 64 points of each frame: A from 100, B from 20100 */
        int w = what >= 20100, k = what - (w ? 20100 : 100), f = k / 64, i = k % 64;
        if (m->mip[w] && f < m->frames[w]) return m->mip[w][(size_t)f * 2 * WT_N + i * (WT_N / 64)];
    }
    return 0.f;
}
static void prism_destroy(void *self) {
    prism *m = (prism *)self;
    if (!m) return;
    free(m->mip[0]);
    free(m->mip[1]);
    free(m->combs);
    free(m);
}
static void *prism_create(const pk_ctx *ctx) {
    prism *m = (prism *)calloc(1, sizeof(prism));
    if (!m) return NULL;
    m->ctx = ctx;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < prism_COUNT; i++) m->p[i] = prism_params[i].def;
    m->rng = 0x9e3779b9u;
    m->combs = (float *)calloc((size_t)PK_POLY_VOICES * 2 * 2 * COMB_MAX, sizeof(float));
    for (int w = 0; w < 2; w++) {
        m->mip[w] = (float *)calloc((size_t)64 * 2 * WT_N, sizeof(float));
        m->frames[w] = m->mip[w] ? wt_builtin(m->mip[w]) : -1;
    }
    if (!m->combs || m->frames[0] < 0 || m->frames[1] < 0) {
        prism_destroy(m);
        return NULL;
    }
    for (int i = 0; i < PK_POLY_VOICES; i++)
        for (int w = 0; w < 2; w++) m->v[i].comb[w] = m->combs + ((size_t)i * 2 + w) * 2 * COMB_MAX;
    pk_poly_init(&m->poly, m->sr);
    return m;
}
static void prism_reset(void *self) {
    prism *m = (prism *)self;
    pk_poly_reset(&m->poly);
    for (int i = 0; i < PK_POLY_VOICES; i++) {
        memset(m->v[i].f, 0, sizeof(m->v[i].f));
        for (int w = 0; w < 2; w++) memset(m->v[i].comb[w], 0, sizeof(float) * 2 * COMB_MAX);
        m->v[i].e2.stage = m->v[i].e3.stage = PK_ENV_IDLE;
        m->v[i].e2.level = m->v[i].e3.level = 0.f;
    }
    memset(m->show, 0, sizeof(m->show));
}
static void prism_set_param(void *self, int i, float v) {
    if (i >= 0 && i < prism_COUNT) ((prism *)self)->p[i] = v;
}
static void prism_event(void *self, const pk_event *ev) {
    prism *m = (prism *)self;
    int fresh = 0;
    int i = pk_poly_event_mode(&m->poly, ev, PK_POLY_GLIDE(prism, m), (int)(m->p[prism_COUNT - 1] + 0.5f), &fresh);
    if (i >= 0) prism_start(m, i, fresh);
}
static const pk_module_desc prism_desc = {PK_ABI_VERSION, "prism", "Prism", PK_SOURCE, prism_COUNT, prism_params,
                                          prism_create, prism_destroy, prism_reset, prism_set_param, prism_process,
                                          prism_load, prism_readout, prism_event};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &prism_desc : NULL; }
