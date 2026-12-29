/* sampler.c -- the sampler instrument (library pk_sampler)
 *
 * One sample, played two ways (MODE):
 *
 *   KEYS  the sample across the keyboard: ROOT plays it at its own pitch,
 *         other keys transpose it. START and END pick the part that plays;
 *         LOOP repeats the part from LOOP START (a share of that part) to
 *         the end, either jumping back (FORWARD, with a CROSSFADE across
 *         the seam) or turning round (BOUNCE).
 *   KIT   sixteen pads from FIRST PAD upwards. Each pad plays its own part
 *         of the sample (P1 START .. P16 END), with its own TUNE, LEVEL,
 *         PAN, REVERSE and CHOKE group: a pad in a group silences the other
 *         pads of that group (an open hat cut by a closed one). A kit built
 *         from several files is one sample with the files end to end; the
 *         Python side builds it and sets the pads.
 *
 * LOOP BEATS makes the loop last a whole number of beats at the tempo
 * (from LOOP START, cut short by END), so a loop stays in time with the
 * sequencer; FREE leaves it to END.
 *
 * PLAY: RESAMPLE ties pitch and speed together, as tape does; STRETCH
 * keeps them apart: the part moves at SPEED whatever the key, and the key
 * sets the pitch (two overlapping 50 ms grains). GLIDE slides each KEYS
 * note from the one before.
 *
 * Both: eight voices, the shared envelope on every note, ONE SHOT (play to
 * the end whatever the key does; no loop), REVERSE, VELOCITY (how much
 * velocity sets the level), pitch bend. Reading uses 4-point Hermite
 * interpolation. A voice taken for a new note while still sounding fades
 * out over 2 ms first, so stealing never clicks.
 *
 * Self-contained: copy it as a starting point for your own module.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_voice.h"

#include <stdlib.h>
#include <string.h>

#define SM_VOICES 8
#define SM_PADS 16

enum {
    SP_MODE, SP_ROOT, SP_BASE, SP_TUNE, SP_FINE, SP_START, SP_END, SP_LOOP, SP_LOOP_START, SP_XFADE, SP_LOOP_BEATS,
    SP_ONESHOT, SP_REVERSE, SP_LEVEL, SP_VELOCITY, SP_ATTACK, SP_DECAY, SP_SUSTAIN, SP_RELEASE, SP_GLIDE,
    SP_PLAY, SP_SPEED, SP_PADS
};
enum { PD_START, PD_END, PD_TUNE, PD_LEVEL, PD_PAN, PD_REVERSE, PD_CHOKE, PD_FIELDS };
#define SP_COUNT (SP_PADS + SM_PADS * PD_FIELDS)
#define PADP(pad, field) (SP_PADS + (pad) * PD_FIELDS + (field))

enum { MODE_KEYS, MODE_KIT };
enum { LOOP_OFF, LOOP_FORWARD, LOOP_BOUNCE };
static const float loop_beats[10] = {0.f, 0.25f, 0.5f, 1.f, 2.f, 3.f, 4.f, 6.f, 8.f, 16.f};

#define PAD_PARAMS(n)                                                                     \
    {"p" #n "_start", "P" #n " START", "", 0.f, 1.f, ((n) - 1) / 16.f, 0},                \
    {"p" #n "_end", "P" #n " END", "", 0.f, 1.f, (n) / 16.f, 0},                          \
    {"p" #n "_tune", "P" #n " TUNE", "st", -24.f, 24.f, 0.f, 0},                          \
    {"p" #n "_level", "P" #n " LEVEL", "dB", -40.f, 6.f, 0.f, 0},                         \
    {"p" #n "_pan", "P" #n " PAN", "", -1.f, 1.f, 0.f, 0},                                \
    {"p" #n "_reverse", "P" #n " REVERSE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},           \
    {"p" #n "_choke", "P" #n " CHOKE", "OFF|A|B|C|D", 0.f, 4.f, 0.f, PK_PARAM_STEPPED}

static const pk_param_info sampler_params[SP_COUNT] = {
    {"mode", "MODE", "KEYS|KIT", 0.f, 1.f, 0.f, PK_PARAM_STEPPED},
    {"root", "ROOT", "note", 0.f, 127.f, 60.f, PK_PARAM_STEPPED},
    {"base", "FIRST PAD", "note", 0.f, 112.f, 36.f, PK_PARAM_STEPPED},
    {"tune", "TUNE", "st", -24.f, 24.f, 0.f, PK_PARAM_STEPPED},
    {"fine", "FINE", "ct", -100.f, 100.f, 0.f, 0},
    {"start", "START", "", 0.f, 1.f, 0.f, 0},
    {"end", "END", "", 0.f, 1.f, 1.f, 0},
    {"loop", "LOOP", "OFF|FORWARD|BOUNCE", 0.f, 2.f, 0.f, PK_PARAM_STEPPED},
    {"loop_start", "LOOP START", "", 0.f, 1.f, 0.f, 0},
    {"xfade", "CROSSFADE", "ms", 0.f, 500.f, 10.f, 0},
    {"loop_beats", "LOOP BEATS", "FREE|1/4|1/2|1|2|3|4|6|8|16", 0.f, 9.f, 0.f, PK_PARAM_STEPPED},
    {"oneshot", "ONE SHOT", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"reverse", "REVERSE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"level", "LEVEL", "", 0.f, 1.f, 0.8f, 0},
    {"velocity", "VELOCITY", "", 0.f, 1.f, 0.7f, 0},
    PK_ENV_PARAMS(0.5f, 1000.f, 1.f, 150.f),
    PK_GLIDE_PARAM,
    {"play", "PLAY", "RESAMPLE|STRETCH", 0.f, 1.f, 0.f, PK_PARAM_STEPPED},
    {"speed", "SPEED", "x", 0.25f, 4.f, 1.f, PK_PARAM_LOG},
    PAD_PARAMS(1), PAD_PARAMS(2), PAD_PARAMS(3), PAD_PARAMS(4), PAD_PARAMS(5), PAD_PARAMS(6),
    PAD_PARAMS(7), PAD_PARAMS(8), PAD_PARAMS(9), PAD_PARAMS(10), PAD_PARAMS(11), PAD_PARAMS(12),
    PAD_PARAMS(13), PAD_PARAMS(14), PAD_PARAMS(15), PAD_PARAMS(16),
};

typedef struct {
    double u;      /* position from the start of the part, in source frames, in playing order */
    int dir;       /* +1, or -1 on the way back in a BOUNCE loop */
    int pad;       /* KIT: which pad; KEYS: -1 */
    int fresh;     /* frames into the note, for the fade-in */
    float fade;    /* 1, or falling towards 0 while the voice is let go fast (choke, steal) */
    int dying;     /* fading out fast */
    pk_glide glide;
    double tap[2];  /* STRETCH: where each grain began, in u */
    float gph;      /* STRETCH: grain phase 0..1 of the first tap (the second is half a grain on) */
    int has_next;  /* a note waiting for this voice to finish fading */
    int next_note;
    float next_vel;
    pk_reader rd[4]; /* a streamed sample: the read, the second grain or loop fade, and align's look */
} sm_voice;

typedef struct {
    const pk_ctx *ctx; /* for the tempo */
    float sr, p[SP_COUNT];
    float *buf;    /* the sample in memory, or NULL and ... */
    int stream;    /* ... a stream of the host's (pk_host), or -1 */
    int len;
    float buf_sr;
    pk_voice v[SM_VOICES];
    sm_voice s[SM_VOICES];
    uint32_t clock;
    float bend;
    float fast_mul; /* per-sample factor of a 2 ms fade */
    float last_note; /* for GLIDE; -1 before the first */
} sampler_mod;

static void *sampler_create(const pk_ctx *ctx) {
    sampler_mod *m = (sampler_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->ctx = ctx;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < SP_COUNT; i++) m->p[i] = sampler_params[i].def;
    m->fast_mul = expf(-6.9078f / pk_frames(2.f, m->sr));
    m->last_note = -1.f;
    m->stream = -1;
    return m;
}
static void sampler_destroy(void *self) {
    sampler_mod *m = (sampler_mod *)self;
    free(m->buf);
    free(m);
}
static void sampler_reset(void *self) {
    sampler_mod *m = (sampler_mod *)self;
    memset(m->v, 0, sizeof(m->v));
    memset(m->s, 0, sizeof(m->s));
    m->bend = 0.f;
}
static void sampler_set_param(void *self, int i, float v) {
    if (i >= 0 && i < SP_COUNT) ((sampler_mod *)self)->p[i] = v;
}
static int sampler_load_sample(void *self, const float *mono, int frames, float sr) {
    sampler_mod *m = (sampler_mod *)self;
    if (frames == 6 && mono[0] == 7300.f && mono[4] == PK_STREAM_MARK) { /* a stream: [3] its rate, [5] which */
        int stream = (int)mono[5];
        int n = m->ctx->host && stream >= 0 ? m->ctx->host->frames(m->ctx->host->self, stream) : 0;
        if (n < 4) return -1;
        free(m->buf);
        m->buf = NULL;
        m->stream = stream;
        m->len = n;
        m->buf_sr = mono[3] > 0.f ? mono[3] : sr;
        sampler_reset(m);
        return 0;
    }
    float *nb = (float *)malloc(sizeof(float) * (size_t)frames);
    if (!nb) return -1;
    memcpy(nb, mono, sizeof(float) * (size_t)frames);
    free(m->buf);
    m->buf = nb;
    m->stream = -1;
    m->len = frames;
    m->buf_sr = sr;
    sampler_reset(m); /* nothing may keep reading the old buffer */
    return 0;
}

/* The part of the sample a voice plays, in source frames: [*a, *b). */
static void region(const sampler_mod *m, int pad, double *a, double *b) {
    float s = pad < 0 ? m->p[SP_START] : m->p[PADP(pad, PD_START)];
    float e = pad < 0 ? m->p[SP_END] : m->p[PADP(pad, PD_END)];
    if (e < s) {
        float t = s;
        s = e;
        e = t;
    }
    double last = (double)(m->len > 1 ? m->len - 1 : 1);
    *a = s * last;
    *b = e * last;
    if (*b - *a < 2.0) *b = *a + 2.0; /* never empty */
}

static inline float at(const sampler_mod *m, pk_reader *r, int i) {
    if (i < 0 || i >= m->len) return 0.f;
    if (m->buf) return m->buf[i];
    r->stream = m->stream; /* streamed: a block at a time, silence if it isn't in yet */
    return pk_reader_at(r, m->ctx, i);
}

/* 4-point, 3rd-order Hermite: smooth and cheap. */
static inline float read_frame(const sampler_mod *m, pk_reader *r, double f) {
    int i = (int)floor(f);
    float t = (float)(f - i);
    float xm = at(m, r, i - 1), x0 = at(m, r, i), x1 = at(m, r, i + 1), x2 = at(m, r, i + 2);
    float c1 = 0.5f * (x1 - xm), c2 = xm - 2.5f * x0 + 2.f * x1 - 0.5f * x2, c3 = 0.5f * (x2 - xm) + 1.5f * (x0 - x1);
    return ((c3 * t + c2) * t + c1) * t + x0;
}

/* STRETCH: where a new grain should start near `u` so that it lines up
 * with the grain already playing (which continues from `other`): the start,
 * within 6 ms either way, whose next few milliseconds best match what the
 * other grain is about to play. Without this, grains meet out of phase and
 * the pitch wobbles at the grain rate. Positions are in playing order. */
static double align(const sampler_mod *m, pk_reader *rd, double u, double other, double r, double a, double b, int rev,
                    double len) {
    const int n = 96;
    double span = 0.006 * m->buf_sr, best = u, best_score = -1e30;
    double stride = span / 40.0 < 1.0 ? 1.0 : span / 40.0;
    float ref[96];
    for (int j = 0; j < n; j++) {
        double q = other + j * r;
        ref[j] = q < len ? read_frame(m, rd, rev ? b - q : a + q) : 0.f;
    }
    for (double c = u - span; c <= u + span; c += stride) {
        if (c < 0.0) continue;
        double dot = 0.0, energy = 1e-9;
        for (int j = 0; j < n; j++) {
            double q = c + j * r;
            float x = q < len ? read_frame(m, rd, rev ? b - q : a + q) : 0.f;
            dot += (double)x * ref[j];
            energy += (double)x * x;
        }
        double score = dot / sqrt(energy);
        if (score > best_score) {
            best_score = score;
            best = c;
        }
    }
    return best;
}

static int pad_of(const sampler_mod *m, int note) {
    if ((int)(m->p[SP_MODE] + 0.5f) != MODE_KIT) return -1;
    int pad = note - (int)(m->p[SP_BASE] + 0.5f);
    return pad >= 0 && pad < SM_PADS ? pad : -2; /* -2: not a pad, nothing plays */
}

static void start_voice(sampler_mod *m, int i, int note, float vel) {
    pk_voice *v = &m->v[i];
    sm_voice *s = &m->s[i];
    v->note = note;
    v->gate = 1;
    v->stage = PK_ENV_ATTACK;
    v->env = 0.f;
    v->vel = vel;
    v->born = ++m->clock;
    memset(s, 0, sizeof(*s));
    s->dir = 1;
    s->pad = pad_of(m, note);
    s->fade = 1.f;
    s->gph = 0.f;
    s->tap[0] = s->tap[1] = 0.0;
    if (s->pad < 0) { /* KEYS: GLIDE from the note before */
        pk_glide_start(&s->glide, m->last_note, note, m->p[SP_GLIDE]);
        m->last_note = (float)note;
    }
    if (s->pad >= 0) { /* a pad in a choke group silences the rest of its group */
        int g = (int)(m->p[PADP(s->pad, PD_CHOKE)] + 0.5f);
        if (g > 0)
            for (int j = 0; j < SM_VOICES; j++)
                if (j != i && !pk_voice_idle(&m->v[j]) && m->s[j].pad >= 0 &&
                    (int)(m->p[PADP(m->s[j].pad, PD_CHOKE)] + 0.5f) == g)
                    m->s[j].dying = 1;
    }
}

static void note_on(sampler_mod *m, int note, float vel) {
    int pad = pad_of(m, note);
    if ((!m->buf && m->stream < 0) || pad == -2) return;
    if (pad >= 0 && fabsf(m->p[PADP(pad, PD_END)] - m->p[PADP(pad, PD_START)]) < 1e-6f) return; /* an empty pad */
    int oneshot = m->p[SP_ONESHOT] > 0.5f;
    if (!oneshot) /* the same key again: the old note lets go and a new one starts */
        for (int j = 0; j < SM_VOICES; j++)
            if (m->v[j].note == note && m->v[j].gate) pk_voice_release(&m->v[j]);
    int pick = -1;
    for (int j = 0; j < SM_VOICES && pick < 0; j++)
        if (pk_voice_idle(&m->v[j]) && !m->s[j].has_next) pick = j;
    if (pick >= 0) {
        start_voice(m, pick, note, vel);
        return;
    }
    /* all busy: take the quietest released voice, else the oldest, and start
     * the new note once it has faded */
    int victim = -1;
    for (int j = 0; j < SM_VOICES; j++)
        if (!m->v[j].gate && !m->s[j].has_next && (victim < 0 || m->v[j].env < m->v[victim].env)) victim = j;
    if (victim < 0)
        for (int j = 0; j < SM_VOICES; j++)
            if (!m->s[j].has_next && (victim < 0 || m->v[j].born < m->v[victim].born)) victim = j;
    if (victim < 0) victim = 0;
    m->s[victim].dying = 1;
    m->s[victim].has_next = 1;
    m->s[victim].next_note = note;
    m->s[victim].next_vel = vel;
}

static void sampler_event(void *self, const pk_event *ev) {
    sampler_mod *m = (sampler_mod *)self;
    switch (ev->type) {
    case PK_EV_NOTE_ON: note_on(m, ev->note, ev->value); break;
    case PK_EV_NOTE_OFF:
        if (m->p[SP_ONESHOT] <= 0.5f) pk_voice_off(m->v, SM_VOICES, ev->note);
        for (int j = 0; j < SM_VOICES; j++) /* a stolen voice's waiting note can be let go too */
            if (m->s[j].has_next && m->s[j].next_note == ev->note && m->p[SP_ONESHOT] <= 0.5f) m->s[j].has_next = 0;
        break;
    case PK_EV_ALL_OFF:
        pk_voice_all_off(m->v, SM_VOICES);
        for (int j = 0; j < SM_VOICES; j++) m->s[j].has_next = 0;
        break;
    case PK_EV_BEND: m->bend = ev->value; break;
    default: break;
    }
}

static void stop(sampler_mod *m, int i) {
    m->v[i].stage = PK_ENV_IDLE;
    m->v[i].env = 0.f;
    m->v[i].gate = 0;
    if (m->s[i].has_next) {
        int note = m->s[i].next_note;
        float vel = m->s[i].next_vel;
        start_voice(m, i, note, vel);
    } else {
        m->s[i].dying = 0;
    }
}

static void sampler_process(void *self, float *io, int frames) {
    sampler_mod *m = (sampler_mod *)self;
    if (!m->buf && m->stream < 0) return;
    for (int vi = 0; vi < SM_VOICES; vi++) /* a streamed block is good for one call only */
        for (int k = 0; k < 4; k++) pk_reader_begin(&m->s[vi].rd[k]);
    pk_adsr env;
    pk_adsr_set(&env, m->p[SP_ATTACK], m->p[SP_DECAY], m->p[SP_SUSTAIN], m->p[SP_RELEASE], m->sr);
    const int oneshot = m->p[SP_ONESHOT] > 0.5f;
    const int loop = oneshot ? LOOP_OFF : (int)(m->p[SP_LOOP] + 0.5f);
    const float velamt = m->p[SP_VELOCITY];
    const double rate = (double)m->buf_sr / m->sr;
    for (int vi = 0; vi < SM_VOICES; vi++) {
        pk_voice *v = &m->v[vi];
        sm_voice *s = &m->s[vi];
        if (pk_voice_idle(v)) {
            if (s->has_next) stop(m, vi); /* faded already: begin the waiting note */
            if (pk_voice_idle(v)) continue;
        }
        const int pad = s->pad;
        double a, b;
        region(m, pad, &a, &b);
        double len = b - a;
        const int rev = (m->p[SP_REVERSE] > 0.5f) != (pad >= 0 && m->p[PADP(pad, PD_REVERSE)] > 0.5f);
        float semis = m->p[SP_TUNE] + m->p[SP_FINE] * 0.01f + m->bend;
        float gain = m->p[SP_LEVEL] * (1.f - velamt * (1.f - v->vel));
        float gl = 1.f, gr = 1.f;
        if (pad >= 0) {
            semis += m->p[PADP(pad, PD_TUNE)];
            gain *= powf(10.f, m->p[PADP(pad, PD_LEVEL)] / 20.f);
            float pan = m->p[PADP(pad, PD_PAN)]; /* balance, as on a mixer strip */
            if (pan > 0.f) gl = cosf(pan * 1.5707963f);
            if (pan < 0.f) gr = cosf(-pan * 1.5707963f);
        } else {
            semis += pk_glide_step(&s->glide, v->note, m->p[SP_GLIDE], frames, m->sr) - (float)(int)(m->p[SP_ROOT] + 0.5f);
        }
        const int stretch = m->p[SP_PLAY] > 0.5f;
        /* RESAMPLE: pitch and speed together, as tape. STRETCH: the part moves
         * at SPEED, and pitch comes from reading short grains faster or slower */
        const double pitch = pow(2.0, semis / 12.0);
        const double step = stretch ? rate * m->p[SP_SPEED] : rate * pitch;
        const double gdur = 0.05 * m->sr; /* a grain: 50 ms of output */
        const double lsu = loop ? clampf(m->p[SP_LOOP_START], 0.f, 0.98f) * len : 0.0;
        const int lb = (int)(m->p[SP_LOOP_BEATS] + 0.5f);
        if (loop && lb > 0 && lb < 10 && m->ctx->bpm > 0.f) { /* the loop lasts whole beats at the tempo */
            double beats_len = loop_beats[lb] * 60.0 / m->ctx->bpm * m->buf_sr;
            if (lsu + beats_len < len) len = lsu + beats_len;
        }
        const double L = len - lsu; /* loop length */
        double X = (double)m->p[SP_XFADE] * 0.001 * m->buf_sr; /* crossfade, source frames */
        if (X > 0.5 * L) X = 0.5 * L;
        if (X > lsu) X = lsu; /* the fade needs material before the loop to blend from */
        if (loop == LOOP_FORWARD && L > 0.0 && s->u >= len) /* the end or the loop moved under a held note */
            s->u = lsu + fmod(s->u - lsu, L);
        const double tail = 64.0 * step; /* an un-looped part fades over its last 64 frames */
        const int fade_in = (a > 0.5 && !rev) || (rev && b < m->len - 1.5); /* cut mid-sound: no click in */
        for (int i = 0; i < frames; i++) {
            double u = s->u;
            if (!loop && u >= len) {
                stop(m, vi);
                break; /* a waiting note begins next chunk */
            }
            float x;
            if (stretch) { /* two grains half a grain apart, each Hann-windowed: they sum to one */
                if (s->fresh == 0) s->tap[1] = -0.5 * gdur * rate * pitch; /* both start at the start */
                x = 0.f;
                for (int k = 0; k < 2; k++) {
                    float ph = s->gph + 0.5f * (float)k;
                    if (ph >= 1.f) ph -= 1.f;
                    double q = s->tap[k] + (double)ph * gdur * rate * pitch;
                    if (loop == LOOP_FORWARD && L > 0.0)
                        while (q >= len) q -= L;
                    float w = sinf(3.14159265f * ph);
                    if (q < len) x += read_frame(m, &s->rd[k], rev ? b - q : a + q) * w * w;
                }
                s->gph += (float)(1.0 / gdur);
                const double rp = rate * pitch, half = 0.5 * gdur * rp;
                if (s->gph >= 1.f) { /* tap 0 starts a new grain where the part has got to, lined up with tap 1 */
                    s->gph -= 1.f;
                    s->tap[0] = align(m, &s->rd[2], u, s->tap[1] + half, rp, a, b, rev, len);
                }
                if (s->gph >= 0.5f && s->gph - (float)(1.0 / gdur) < 0.5f)
                    s->tap[1] = align(m, &s->rd[2], u, s->tap[0] + half, rp, a, b, rev, len);
            } else {
                x = read_frame(m, &s->rd[0], rev ? b - u : a + u);
            }
            if (!stretch && loop == LOOP_FORWARD && X > 0.0 && u > len - X) {
                float t = (float)((u - (len - X)) / X); /* towards the loop start, which comes next */
                double u2 = u - L;
                x += (read_frame(m, &s->rd[1], rev ? b - u2 : a + u2) - x) * t;
            }
            float g = pk_voice_adsr(v, &env) * gain;
            if (!loop && u > len - tail) g *= (float)((len - u) / tail);
            if (fade_in && s->fresh < 32) g *= (float)(s->fresh + 1) / 32.f;
            s->fresh++;
            if (s->dying) {
                s->fade *= m->fast_mul;
                g *= s->fade;
            }
            io[2 * i] += x * g * gl;
            io[2 * i + 1] += x * g * gr;
            if (pk_voice_idle(v) || (s->dying && s->fade < 1e-3f)) {
                stop(m, vi);
                break;
            }
            u += step * s->dir;
            if (loop == LOOP_FORWARD) {
                while (u >= len) u -= L;
            } else if (loop == LOOP_BOUNCE) {
                if (u >= len) {
                    u = 2.0 * len - u;
                    s->dir = -1;
                }
                if (u < lsu && s->dir < 0) {
                    u = 2.0 * lsu - u;
                    s->dir = 1;
                }
            }
            s->u = u;
        }
    }
}

/* readouts 0..7: where each voice is, as a share of the whole sample (-1 when
 * silent); 8: voices sounding */
static float sampler_readout(void *self, int what) {
    sampler_mod *m = (sampler_mod *)self;
    if (what >= 0 && what < SM_VOICES) {
        if (pk_voice_idle(&m->v[what]) || (!m->buf && m->stream < 0) || m->len < 2) return -1.f;
        sm_voice *s = &m->s[what];
        double a, b;
        region(m, s->pad, &a, &b);
        const int rev = (m->p[SP_REVERSE] > 0.5f) != (s->pad >= 0 && m->p[PADP(s->pad, PD_REVERSE)] > 0.5f);
        double f = rev ? b - s->u : a + s->u;
        return (float)(f / (m->len - 1));
    }
    if (what == SM_VOICES) {
        int n = 0;
        for (int i = 0; i < SM_VOICES; i++) n += !pk_voice_idle(&m->v[i]);
        return (float)n;
    }
    return 0.f;
}

/* ====================================================================== */
/* registry                                                               */
/* ====================================================================== */

static const pk_module_desc modules[] = {
    {PK_ABI_VERSION, "sampler", "Sampler", PK_SOURCE, SP_COUNT, sampler_params, sampler_create, sampler_destroy,
     sampler_reset, sampler_set_param, sampler_process, sampler_load_sample, sampler_readout, sampler_event},
};

const pk_module_desc *pk_module_entry(int index) {
    int n = (int)(sizeof(modules) / sizeof(modules[0]));
    return (index >= 0 && index < n) ? &modules[index] : NULL;
}
