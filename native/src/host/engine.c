#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L /* clock_gettime */
#endif
/* engine.c -- module host: parameter queue, smoothing, mixing, output stage. */
#include "pocketry.h"
#include "pk_threads.h"

#include <math.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#define pk_yield() Sleep(0)
static double pk_seconds(void) {
    static LARGE_INTEGER freq;
    LARGE_INTEGER now;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&now);
    return (double)now.QuadPart / (double)freq.QuadPart;
}
#else
#include <sched.h>
#include <time.h>
#define pk_yield() sched_yield()
static double pk_seconds(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}
#endif

#define PK_MAX_SLOTS 256 /* most of them out of the way (bypassed) in an app with a choice of instruments a track */
#define PK_RING 8192 /* power of two: a whole song's controls can be set within one block, and one that didn't fit would be lost */
#define PK_CHUNK 64  /* control-rate granularity in frames */

typedef struct {
    int slot, param;
    float value;
} pk_msg;

typedef struct {
    int slot;
    uint64_t when;
    pk_event ev;
    double x; /* PK_EV_TEMPO: the beat at `when` */
} pk_timed;

#define PK_EV_RING 256 /* power of two */
/* engine-only event types, never handed to a module */
#define PK_EV_PARAM_AT 100 /* note = parameter, channel = glide */
#define PK_EV_CLEAR 101
#define PK_EV_TEMPO 102 /* value = bpm, x = beat, at `when` */
#define PK_PENDING 256

typedef struct {
    const pk_module_desc *desc;
    void *self;
    float cur[PK_MAX_PARAMS];    /* audio thread */
    float target[PK_MAX_PARAMS]; /* audio thread */
    float shadow[PK_MAX_PARAMS]; /* control thread */
    atomic_int bypass;
    atomic_int loading; /* a sample is being handed to this module: the render leaves it alone */
    /* audio thread: modulation summed for this chunk, and what was modulated
     * last chunk (so a parameter is put back when its LFO lets go) */
    float mod[PK_MAX_PARAMS];
    unsigned char modded[PK_MAX_PARAMS], was_modded[PK_MAX_PARAMS];
    int settled; /* every parameter where it's going and none modulated: nothing to do until one is told to move */
    float wheel, pitch_mod; /* semitones: from bend events, from LFOs */
    int where;              /* channel, PK_WHERE_BUS(i) or PK_WHERE_MASTER */
    unsigned char pitch_modded, pitch_was;
    float level; /* audio thread: the peak of its place's sound just after it ran, for ENVELOPE LFOs */
    /* audio thread, for the mod matrix: what the notes sent to this slot were */
    float m_vel, m_key, m_pressure, m_rand, m_slide;
    _Atomic float live[PK_MAX_PARAMS];
    double busy;           /* audio thread: seconds in process() this block */
    _Atomic float load;    /* its share of real time, smoothed (pk_engine_load) */
    float tune[128];       /* pk_engine_set_tuning: handed over as TUNE events */
    _Atomic int tune_dirty;
} pk_slot;

typedef struct {
    float f[PK_LFO_FIELDS]; /* audio thread copy of the fields */
    float depth, depth2;    /* smoothed */
    double phase;           /* 0..1 */
    long long cycle;        /* synced: which cycle of the beat grid we are in */
    float a, b;             /* random shapes: last and next value */
    uint32_t rng;
    float follow;           /* the followed level, for the non-WAVE sources */
    float since;            /* seconds since the last note-on, for FADE */
} pk_lfo;

static const float lfo_min[PK_LFO_FIELDS] = {0.f, 0.01f, -1.f, -1.f, -1.f, 0.f, 0.f, 0.f, 0.f, -1.f, -1.f, -1.f};
static const float lfo_max[PK_LFO_FIELDS] = {PK_SHAPE_COUNT - 1, 50.f, 1.f, PK_MAX_SLOTS - 1, PK_MAX_PARAMS - 1, 1.f,
                                             PK_DIVISION_COUNT - 1, PK_SOURCE_COUNT - 1, 10000.f,
                                             PK_MAX_SLOTS - 1, PK_MAX_PARAMS - 1, 1.f};
static const float lfo_def[PK_LFO_FIELDS] = {0.f, 2.f, 0.f, -1.f, 0.f, 0.f, 0.f, 0.f, 0.f, -1.f, 0.f, 0.f};
static int lfo_continuous(int f) { return f == PK_LFO_RATE || f == PK_LFO_DEPTH || f == PK_LFO_DEPTH2; }

typedef struct {
    const float *data; /* mono, or NULL for nothing */
    int frames;
    double pos, step; /* in source frames */
    float gain;
} pk_audition;

struct st_pool_s;
/* Spreading the channels over cores (pk_engine_set_threads). The audio thread wakes the workers
 * once a block; until its end they wait for each chunk's channels and take them in turn with it.
 * A worker that wakes late just finds less to do: nothing ever waits for one that has not begun. */
#define PK_WORKERS 3
typedef struct {
    pk_thread th[PK_WORKERS];
    int n;                 /* running */
    pk_thread_id under;    /* the thread they run just under: whichever's rendering */
    int placed;
    pk_mutex mu;
    pk_cond go;
    unsigned block;        /* under mu: counts blocks shared, what a sleeping worker waits on */
    int quit;              /* under mu */
    atomic_int open;       /* a shared block is being rendered */
    atomic_uint ticket;    /* the chunk's round << 16 | how many channels << 8 | the next to take */
    atomic_uint finished;  /* channels done this round */
    unsigned round;        /* audio thread */
    int list[PK_CHANNELS], frames;             /* the round's channels, the dearest first */
    float cost[PK_CHANNELS];                   /* audio thread reads between rounds: seconds, smoothed */
    float buf[PK_CHANNELS][2 * PK_CHUNK];
    /* does it pay? the chunks' time against the channels' own, smoothed; with the cores taken by
     * others a worker can be stopped half way, and then one thread is the quicker */
    float worth;
    int rest;              /* blocks to do without before trying again */
} pk_crew;

struct pk_engine {
    pk_ctx ctx;
    pk_host host;                  /* streams: ctx.host points here */
    _Atomic(struct st_pool_s *) streams; /* made with the first stream */
    int stream_slots;              /* the pool's size, in blocks, when it is made */
    atomic_uint render_seq;        /* odd while a render is under way */
    pk_slot slots[PK_MAX_SLOTS];
    int num_slots;

    pk_msg ring[PK_RING];
    atomic_uint head, tail;

    pk_timed ev_ring[PK_EV_RING];
    atomic_uint ev_head, ev_tail;
    pk_timed pending[PK_PENDING]; /* audio thread: events waiting for their time */
    int num_pending;
    uint64_t pos; /* audio thread: frames rendered */
    _Atomic uint64_t frames;

    atomic_flag busy; /* held while rendering or while the module list changes */
    float *scratch; /* for render_s16 */
    float coef;     /* one-pole smoothing coefficient per chunk */
    float gain_cur, gain_target, gain_shadow;

    _Atomic float peak[2];
    _Atomic float load, load_peak; /* the whole render's share of real time: smoothed, worst lately */
    float chan_key[PK_CHANNELS];   /* audio thread: each channel's last chunk peak, for ducking */
    atomic_uint dropped;

    pk_lfo lfo[PK_MAX_LFOS];
    float in_level, mix_level, last_vel; /* for the LFO sources: this chunk's input, the last chunk's main */
    int notes_held;
    float route[PK_MAX_ROUTES][PK_ROUTE_FIELDS];        /* audio thread */
    float route_shadow[PK_MAX_ROUTES][PK_ROUTE_FIELDS]; /* control thread */
    float route_now[PK_MAX_ROUTES];                     /* audio thread: each source, smoothed */
    _Atomic float controls[PK_CONTROLS];
    uint32_t mod_rng;
    float lfo_shadow[PK_MAX_LFOS][PK_LFO_FIELDS]; /* control thread */
    _Atomic float lfo_out[PK_MAX_LFOS], lfo_phase[PK_MAX_LFOS];

    int strip_of[PK_CHANNELS + PK_BUSES]; /* slot of each channel's and bus's strip, or -1 */
    pk_crew crew;

    /* Audition: a sample played straight to main, outside the mixer, for
     * browsing. The control thread posts a request under aud_lock; the
     * audio thread takes it when it can (try-lock: it never waits), fades
     * the old sound out over one chunk, and acknowledges once it no longer
     * reads the old buffer, so the caller knows when that may be freed. */
    atomic_flag aud_lock;
    pk_audition aud_req;          /* control thread, under aud_lock */
    atomic_uint aud_seq, aud_ack; /* requests posted; last one whose predecessor is let go */
    unsigned aud_seen;            /* audio thread */
    pk_audition aud_cur, aud_tail;
    _Atomic float aud_where;      /* 0..1 through the current sound, -1 when silent */

    /* tempo (audio thread): the beat at any frame is anchor_beat +
     * (frame - anchor_frame) * bpm / (60 * rate) */
    double anchor_beat;
    uint64_t anchor_frame;
    _Atomic double beat_now;
    _Atomic float bpm_now;
};

static inline double beat_at(const pk_engine *e, uint64_t frame) {
    return e->anchor_beat + ((double)frame - (double)e->anchor_frame) * e->ctx.bpm / (60.0 * e->ctx.sample_rate);
}

/* ======================================================================
 * The channel strip: a module built into the engine.
 * ====================================================================== */
static const pk_param_info strip_params[PK_STRIP_PARAMS] = {
    {"level", "LEVEL", "dB", -70.f, 6.f, 0.f, 0},
    {"pan", "PAN", "", -1.f, 1.f, 0.f, 0},
    {"mute", "MUTE", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"solo", "SOLO", "", 0.f, 1.f, 0.f, PK_PARAM_TOGGLE},
    {"send_a", "SEND A", "", 0.f, 1.f, 0.f, 0},
    {"send_b", "SEND B", "", 0.f, 1.f, 0.f, 0},
    {"output", "OUTPUT", "MAIN|OUT 3-4|OUT 5-6|OUT 7-8|OUT 9-10|OUT 11-12|OUT 13-14|OUT 15-16", 0.f, 7.f, 0.f,
     PK_PARAM_STEPPED},
    {"eq_low", "LOW", "dB", -15.f, 15.f, 0.f, 0},
    {"eq_mid", "MID", "dB", -15.f, 15.f, 0.f, 0},
    {"eq_freq", "MID FREQ", "Hz", 200.f, 8000.f, 1000.f, PK_PARAM_LOG},
    {"eq_high", "HIGH", "dB", -15.f, 15.f, 0.f, 0},
    {"duck_from", "DUCK FROM", "OFF|CH 1|CH 2|CH 3|CH 4|CH 5|CH 6|CH 7|CH 8", 0.f, 8.f, 0.f, PK_PARAM_STEPPED},
    {"duck", "DUCK", "dB", 0.f, 30.f, 0.f, 0},
    {"duck_release", "DUCK RELEASE", "ms", 20.f, 1000.f, 150.f, PK_PARAM_LOG},
};

/* RBJ cookbook biquads, transposed direct form II */
typedef struct {
    float b0, b1, b2, a1, a2;
} pk_bq;
static void bq_shelf(pk_bq *q, int high, float hz, float db, float sr) {
    float A = powf(10.f, db / 40.f), w = 2.f * 3.14159265f * hz / sr, c = cosf(w), s = sinf(w);
    float al = s / 2.f * sqrtf(2.f), sq = 2.f * sqrtf(A) * al, a0;
    if (!high) {
        a0 = (A + 1) + (A - 1) * c + sq;
        q->b0 = A * ((A + 1) - (A - 1) * c + sq) / a0;
        q->b1 = 2 * A * ((A - 1) - (A + 1) * c) / a0;
        q->b2 = A * ((A + 1) - (A - 1) * c - sq) / a0;
        q->a1 = -2 * ((A - 1) + (A + 1) * c) / a0;
        q->a2 = ((A + 1) + (A - 1) * c - sq) / a0;
    } else {
        a0 = (A + 1) - (A - 1) * c + sq;
        q->b0 = A * ((A + 1) + (A - 1) * c + sq) / a0;
        q->b1 = -2 * A * ((A - 1) + (A + 1) * c) / a0;
        q->b2 = A * ((A + 1) + (A - 1) * c - sq) / a0;
        q->a1 = 2 * ((A - 1) - (A + 1) * c) / a0;
        q->a2 = ((A + 1) - (A - 1) * c - sq) / a0;
    }
}
static void bq_bell(pk_bq *q, float hz, float db, float qf, float sr) {
    float A = powf(10.f, db / 40.f), w = 2.f * 3.14159265f * hz / sr, c = cosf(w), al = sinf(w) / (2.f * qf);
    float a0 = 1 + al / A;
    q->b0 = (1 + al * A) / a0;
    q->b1 = -2 * c / a0;
    q->b2 = (1 - al * A) / a0;
    q->a1 = -2 * c / a0;
    q->a2 = (1 - al / A) / a0;
}
static inline float bq_run(const pk_bq *q, float *z, float x) {
    float y = q->b0 * x + z[0];
    z[0] = q->b1 * x - q->a1 * y + z[1];
    z[1] = q->b2 * x - q->a2 * y;
    return y;
}

typedef struct {
    float p[PK_STRIP_PARAMS];
    float gl, gr, sa, sb; /* gains applied at the end of the last chunk, ramped from */
    int silenced;         /* set by the engine: another channel is soloed */
    float *send_a, *send_b; /* set by the engine before process (NULL on a bus) */
    float peak[2];
    float fall; /* meter fall per frame: 20 dB a second at this sample rate */
    float sr;
    pk_bq eq[3];
    float eq_z[3][2][2];  /* band, channel, state */
    float eq_was[4];      /* the settings the coefficients are for */
    int eq_on;
    float key;            /* set by the engine: the DUCK FROM channel's peak this chunk */
    float duck_env;       /* the key followed: instant rise, falling over DUCK RELEASE */
} pk_strip;

static void *strip_create(const pk_ctx *ctx) {
    pk_strip *s = (pk_strip *)calloc(1, sizeof(pk_strip));
    if (s) {
        s->gl = s->gr = 1.f;
        s->fall = powf(10.f, -1.f / ctx->sample_rate); /* -20 dB = x0.1 over one second of frames */
        s->sr = ctx->sample_rate;
        s->p[PK_STRIP_EQ_FREQ] = 1000.f;
        s->p[PK_STRIP_DUCK_RELEASE] = 150.f;
        s->eq_was[2] = -1.f; /* coefficients made on first use */
    }
    return s;
}
static void strip_destroy(void *self) { free(self); }
static void strip_set_param(void *self, int i, float v) {
    if (i >= 0 && i < PK_STRIP_PARAMS) ((pk_strip *)self)->p[i] = v;
}
static void strip_eq(pk_strip *s, float *io, int frames) {
    float lo = s->p[PK_STRIP_EQ_LOW], mid = s->p[PK_STRIP_EQ_MID], hi = s->p[PK_STRIP_EQ_HIGH];
    float fq = s->p[PK_STRIP_EQ_FREQ];
    int on = fabsf(lo) > 0.01f || fabsf(mid) > 0.01f || fabsf(hi) > 0.01f;
    if (!on) {
        if (s->eq_on) memset(s->eq_z, 0, sizeof(s->eq_z));
        s->eq_on = 0;
        return; /* flat: the signal passes untouched, bit for bit */
    }
    s->eq_on = 1;
    if (lo != s->eq_was[0] || mid != s->eq_was[1] || fq != s->eq_was[2] || hi != s->eq_was[3]) {
        bq_shelf(&s->eq[0], 0, 120.f, lo, s->sr);
        bq_bell(&s->eq[1], fq, mid, 0.9f, s->sr);
        bq_shelf(&s->eq[2], 1, 8000.f, hi, s->sr);
        s->eq_was[0] = lo, s->eq_was[1] = mid, s->eq_was[2] = fq, s->eq_was[3] = hi;
    }
    for (int i = 0; i < frames; i++)
        for (int c = 0; c < 2; c++) {
            float x = io[2 * i + c];
            for (int b = 0; b < 3; b++) x = bq_run(&s->eq[b], s->eq_z[b][c], x);
            io[2 * i + c] = x;
        }
}
static void strip_process(void *self, float *io, int frames) {
    pk_strip *s = (pk_strip *)self;
    if (io) strip_eq(s, io, frames);
    float g = s->p[PK_STRIP_LEVEL] <= -69.9f ? 0.f : powf(10.f, s->p[PK_STRIP_LEVEL] / 20.f);
    if (s->p[PK_STRIP_MUTE] > 0.5f || s->silenced) g = 0.f;
    if (s->p[PK_STRIP_DUCK_FROM] > 0.5f && s->p[PK_STRIP_DUCK] > 0.f) { /* sidechain: the key pulls it down */
        const float rel = expf(-(float)frames / (fmaxf(1.f, s->p[PK_STRIP_DUCK_RELEASE]) * 0.001f * s->sr));
        s->duck_env = s->key > s->duck_env ? s->key : s->duck_env * rel;
        const float x = fminf(1.f, s->duck_env * 8.f); /* fully down from a -18 dBFS key */
        g *= powf(10.f, -s->p[PK_STRIP_DUCK] * x / 20.f);
    } else {
        s->duck_env = 0.f;
    }
    /* balance: the side panned away from follows an equal-power curve,
     * the other stays put, so centre is unity */
    float pan = s->p[PK_STRIP_PAN], gl = g, gr = g;
    if (pan < 0.f) gr = g * cosf(-pan * 1.5707963f);
    if (pan > 0.f) gl = g * cosf(pan * 1.5707963f);
    float sa = s->p[PK_STRIP_SEND_A], sb = s->p[PK_STRIP_SEND_B];
    if (s->silenced) sa = sb = 0.f; /* a soloed-out channel sends nothing either */
    const float k = 1.f / (float)(frames > 0 ? frames : 1);
    float pl = 0.f, pr = 0.f;
    for (int i = 0; i < frames; i++) { /* every gain glides across the chunk: no zipper, no click */
        float t = (float)(i + 1) * k;
        float l = io[2 * i] * (s->gl + (gl - s->gl) * t);
        float r = io[2 * i + 1] * (s->gr + (gr - s->gr) * t);
        io[2 * i] = l;
        io[2 * i + 1] = r;
        if (s->send_a) {
            float a = s->sa + (sa - s->sa) * t;
            s->send_a[2 * i] += l * a;
            s->send_a[2 * i + 1] += r * a;
        }
        if (s->send_b) {
            float b = s->sb + (sb - s->sb) * t;
            s->send_b[2 * i] += l * b;
            s->send_b[2 * i + 1] += r * b;
        }
        if (fabsf(l) > pl) pl = fabsf(l);
        if (fabsf(r) > pr) pr = fabsf(r);
    }
    s->gl = gl;
    s->gr = gr;
    s->sa = sa;
    s->sb = sb;
    /* meter ballistics: instant rise, a fall of about 20 dB a second */
    const float fall = powf(s->fall, (float)frames);
    s->peak[0] = pl > s->peak[0] * fall ? pl : s->peak[0] * fall;
    s->peak[1] = pr > s->peak[1] * fall ? pr : s->peak[1] * fall;
}
static float strip_readout(void *self, int what) {
    pk_strip *s = (pk_strip *)self;
    return what == 0 || what == 1 ? s->peak[what] : 0.f; /* reading changes nothing: any number of meters */
}

static void strip_reset(void *self) { /* gains settled at their values, meters empty */
    pk_strip *s = (pk_strip *)self;
    s->key = s->duck_env = 0.f;
    strip_process(s, NULL, 0);
    s->peak[0] = s->peak[1] = 0.f;
    memset(s->eq_z, 0, sizeof(s->eq_z));
}
static const pk_module_desc strip_desc = {PK_ABI_VERSION, "strip", "Strip", PK_EFFECT, PK_STRIP_PARAMS, strip_params,
                                          strip_create, strip_destroy, strip_reset, strip_set_param, strip_process,
                                          NULL, strip_readout, NULL};

const pk_module_desc *pk_strip_desc(void) { return &strip_desc; }

/* ======================================================================
 * The input: a module built into the engine that plays the device input.
 * ====================================================================== */
static const pk_param_info input_params[PK_INPUT_PARAMS] = {
    {"gain", "GAIN", "dB", -40.f, 24.f, 0.f, 0},
    {"source", "SOURCE", "MONO|LEFT|RIGHT|STEREO", 0.f, 3.f, 0.f, PK_PARAM_STEPPED},
};

typedef struct {
    float p[PK_INPUT_PARAMS];
    const float *in; /* set by the engine for each chunk; NULL when there is no input */
    int in_ch;
    float g;         /* gain applied at the end of the last chunk */
    float peak[2], fall;
} pk_input;

static void *input_create(const pk_ctx *ctx) {
    pk_input *s = (pk_input *)calloc(1, sizeof(pk_input));
    if (s) {
        s->g = 1.f;
        s->fall = powf(10.f, -1.f / ctx->sample_rate);
    }
    return s;
}
static void input_set_param(void *self, int i, float v) {
    if (i >= 0 && i < PK_INPUT_PARAMS) ((pk_input *)self)->p[i] = v;
}
static void input_process(void *self, float *io, int frames) {
    pk_input *s = (pk_input *)self;
    const float g = powf(10.f, s->p[PK_INPUT_GAIN] / 20.f);
    const int src = (int)(s->p[PK_INPUT_SOURCE] + 0.5f), nc = s->in_ch;
    float pl = 0.f, pr = 0.f;
    if (s->in && nc > 0) {
        const float k = 1.f / (float)(frames > 0 ? frames : 1);
        for (int i = 0; i < frames; i++) {
            float l = s->in[(size_t)i * nc], r = nc > 1 ? s->in[(size_t)i * nc + 1] : l;
            if (fabsf(l) > pl) pl = fabsf(l);
            if (fabsf(r) > pr) pr = fabsf(r);
            float a, b;
            switch (src) {
            case 1: a = b = l; break;
            case 2: a = b = r; break;
            case 3: a = l; b = r; break;
            default: a = b = 0.5f * (l + r); break;
            }
            float gi = s->g + (g - s->g) * (float)(i + 1) * k;
            io[2 * i] += a * gi;
            io[2 * i + 1] += b * gi;
        }
    }
    s->g = g;
    const float fall = powf(s->fall, (float)frames);
    s->peak[0] = pl > s->peak[0] * fall ? pl : s->peak[0] * fall;
    s->peak[1] = pr > s->peak[1] * fall ? pr : s->peak[1] * fall;
}
static void input_reset(void *self) { /* at its gain, not ramping to it */
    pk_input *s = (pk_input *)self;
    s->g = powf(10.f, s->p[PK_INPUT_GAIN] / 20.f);
    s->peak[0] = s->peak[1] = 0.f;
}
static float input_readout(void *self, int what) {
    pk_input *s = (pk_input *)self;
    return what == 0 || what == 1 ? s->peak[what] : 0.f;
}

static const pk_module_desc input_desc = {PK_ABI_VERSION, "input", "Input", PK_SOURCE, PK_INPUT_PARAMS, input_params,
                                          input_create, strip_destroy, input_reset, input_set_param, input_process,
                                          NULL, input_readout, NULL};

const pk_module_desc *pk_input_desc(void) { return &input_desc; }

static int where_index(int where) { /* channel or bus -> 0..PK_CHANNELS+PK_BUSES-1, else -1 */
    if (where >= 0 && where < PK_CHANNELS) return where;
    if (where >= PK_WHERE_BUS(0) && where < PK_WHERE_BUS(PK_BUSES)) return PK_CHANNELS + where - PK_WHERE_BUS(0);
    return -1;
}

static inline float lfo_rand(pk_lfo *l);

static inline int route_index(int slot) {
    int i = PK_SLOT_ROUTE(0) - slot;
    return i >= 0 && i < PK_MAX_ROUTES ? i : -1;
}
static inline int lfo_index(int slot) {
    int i = PK_SLOT_LFO(0) - slot;
    return i >= 0 && i < PK_MAX_LFOS ? i : -1;
}

static inline float clampf(float v, float lo, float hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}


/* A tiny lock built on C11 atomics so the engine needs no threading library.
 * The audio thread only ever tries it; control calls wait their turn. */
static inline int lock_try(pk_engine *e) {
    return !atomic_flag_test_and_set_explicit(&e->busy, memory_order_acquire);
}
static inline void lock_wait(pk_engine *e) {
    while (atomic_flag_test_and_set_explicit(&e->busy, memory_order_acquire)) pk_yield();
}
static inline void unlock(pk_engine *e) { atomic_flag_clear_explicit(&e->busy, memory_order_release); }

/* ---- streams (see stream.h) ------------------------------------------------------------ */
#include "stream.h"

/* the audio thread's way in: never waits */
static const float *st_block_entry(void *self, int stream, int block) {
    pk_engine *e = (pk_engine *)self;
    st_pool *p = atomic_load_explicit(&e->streams, memory_order_acquire);
    if (!p || stream < 0 || stream >= ST_MAX) return NULL;
    st_stream *s = &p->s[stream];
    if (!atomic_load_explicit(&s->live, memory_order_acquire) || block < 0 || block >= s->nblocks) return NULL;
    int slot = atomic_load_explicit(&s->slot_of[block], memory_order_seq_cst);
    for (int k = 1; k <= ST_AHEAD; k++) st_want(p, stream, block + k);
    if (slot < 0) {
        st_want(p, stream, block);
        atomic_fetch_add_explicit(&p->misses, 1, memory_order_relaxed);
        return NULL;
    }
    atomic_store_explicit(&p->touched[slot], e->pos + 1, memory_order_release);
    return p->pool + (size_t)slot * ST_BLOCK;
}
static int st_frames_entry(void *self, int stream) {
    pk_engine *e = (pk_engine *)self;
    st_pool *p = atomic_load_explicit(&e->streams, memory_order_acquire);
    if (!p || stream < 0 || stream >= ST_MAX || !atomic_load(&p->s[stream].live)) return 0;
    return p->s[stream].frames;
}
/* wait out a render already under way (the audio thread marks each one odd while it runs) */
static void st_settle(pk_engine *e) {
    unsigned seq = atomic_load_explicit(&e->render_seq, memory_order_seq_cst);
    if (!(seq & 1)) return;
    while (atomic_load_explicit(&e->render_seq, memory_order_seq_cst) == seq) pk_yield();
}

int pk_engine_stream_pool(pk_engine *e, int blocks) {
    if (!e || blocks < 4 || atomic_load(&e->streams)) return -1;
    e->stream_slots = blocks;
    return 0;
}

int pk_engine_stream_add(pk_engine *e, const char *path, int frames, int pinned) {
    if (!e || !path || frames < 1) return -1;
    st_pool *p = atomic_load(&e->streams);
    if (!p) {
        p = (st_pool *)calloc(1, sizeof(st_pool));
        if (!p || st_alloc(p, e->stream_slots) != 0) {
            st_free(p);
            return -2;
        }
        atomic_flag_clear(&p->busy);
        for (int i = 0; i < ST_WANTS; i++) atomic_store(&p->want[i], -1); /* empty: nothing asked yet */
        atomic_store_explicit(&e->streams, p, memory_order_release);
    }
    st_lock(p);
    int id = -1;
    for (int i = 0; i < ST_MAX; i++)
        if (!p->s[i].file) {
            id = i;
            break;
        }
    if (id < 0) {
        st_unlock(p);
        return -3;
    }
    st_stream *s = &p->s[id];
    s->file = fopen(path, "rb");
    s->frames = frames;
    s->nblocks = (frames + ST_BLOCK - 1) / ST_BLOCK;
    s->slot_of = (_Atomic int *)malloc(sizeof(int) * (size_t)s->nblocks);
    s->asked = (atomic_char *)calloc((size_t)s->nblocks, 1);
    if (!s->file || !s->slot_of || !s->asked) {
        if (s->file) fclose(s->file);
        free((void *)s->slot_of);
        free((void *)s->asked);
        memset(s, 0, sizeof(*s));
        st_unlock(p);
        return -4;
    }
    for (int b = 0; b < s->nblocks; b++) atomic_store(&s->slot_of[b], -1);
    int want = (pinned + ST_BLOCK - 1) / ST_BLOCK;
    if (want > s->nblocks) want = s->nblocks;
    uint64_t now = atomic_load(&e->frames), grace = (uint64_t)(e->ctx.sample_rate * 0.25f);
    for (int b = 0; b < want; b++) { /* the start, in memory for good: what's left of the pool keeps a quarter for reading */
        int pinned_now = 0;
        for (int i = 0; i < p->nslots; i++) pinned_now += p->pinned[i];
        if (pinned_now >= p->nslots * 3 / 4) break;
        int slot = st_victim(p, now, grace);
        if (slot < 0) break;
        st_settle(e);
        if (st_fill(p, id, b, slot, now) != 0) break;
        p->pinned[slot] = 1;
        s->pinned++;
        s->head = b + 1;
    }
    atomic_store_explicit(&s->live, 1, memory_order_release);
    st_unlock(p);
    return id;
}

/* pin block b of stream id (it is read now if it isn't in); the caller holds the lock */
static int st_pin_block(pk_engine *e, st_pool *p, int id, int b) {
    st_stream *s = &p->s[id];
    int slot = atomic_load(&s->slot_of[b]);
    if (slot >= 0) {
        if (!p->pinned[slot]) p->pinned[slot] = 1, s->pinned++;
        return 1;
    }
    int pinned_now = 0;
    for (int i = 0; i < p->nslots; i++) pinned_now += p->pinned[i];
    if (pinned_now >= p->nslots * 3 / 4) return 0; /* a quarter of the pool stays for reading */
    uint64_t now = atomic_load(&e->frames), grace = (uint64_t)(e->ctx.sample_rate * 0.25f);
    slot = st_victim(p, now, grace);
    if (slot < 0) return 0;
    st_settle(e);
    if (st_fill(p, id, b, slot, now) != 0) return 0;
    p->pinned[slot] = 1;
    s->pinned++;
    return 1;
}

int pk_engine_stream_pin(pk_engine *e, int stream, int first, int frames) {
    st_pool *p = e ? atomic_load(&e->streams) : NULL;
    if (!p || stream < 0 || stream >= ST_MAX || frames < 1) return 0;
    st_lock(p);
    st_stream *s = &p->s[stream];
    int done = 0;
    if (s->file) {
        int b0 = first < 0 ? 0 : first / ST_BLOCK, b1 = (first + frames - 1) / ST_BLOCK;
        if (b1 >= s->nblocks) b1 = s->nblocks - 1;
        for (int b = b0; b <= b1; b++) {
            if (!st_pin_block(e, p, stream, b)) break;
            done++;
        }
    }
    st_unlock(p);
    return done;
}

int pk_engine_stream_unpin(pk_engine *e, int stream, int first, int frames) {
    st_pool *p = e ? atomic_load(&e->streams) : NULL;
    if (!p || stream < 0 || stream >= ST_MAX || frames < 1) return 0;
    st_lock(p);
    st_stream *s = &p->s[stream];
    int done = 0;
    if (s->file) {
        int b0 = first < 0 ? 0 : first / ST_BLOCK, b1 = (first + frames - 1) / ST_BLOCK;
        if (b0 < s->head) b0 = s->head; /* the start stays */
        if (b1 >= s->nblocks) b1 = s->nblocks - 1;
        for (int b = b0; b <= b1; b++) {
            int slot = atomic_load(&s->slot_of[b]);
            if (slot >= 0 && p->pinned[slot]) p->pinned[slot] = 0, s->pinned--, done++; /* in memory until wanted elsewhere */
        }
    }
    st_unlock(p);
    return done;
}

void pk_engine_stream_remove(pk_engine *e, int stream) {
    st_pool *p = e ? atomic_load(&e->streams) : NULL;
    if (!p || stream < 0 || stream >= ST_MAX) return;
    st_lock(p);
    st_stream *s = &p->s[stream];
    if (s->file) {
        atomic_store_explicit(&s->live, 0, memory_order_seq_cst);
        st_settle(e); /* a render under way may still read it: let it finish */
        for (int i = 0; i < p->nslots; i++)
            if (p->owner[i] == stream) p->owner[i] = p->owner_block[i] = -1, p->pinned[i] = 0;
        fclose(s->file);
        free((void *)s->slot_of);
        free((void *)s->asked);
        memset(s, 0, sizeof(*s));
    }
    st_unlock(p);
}

int pk_engine_stream_service(pk_engine *e, int budget) {
    st_pool *p = e ? atomic_load(&e->streams) : NULL;
    if (!p) return 0;
    st_lock(p);
    int done = 0;
    uint64_t now = atomic_load(&e->frames), grace = (uint64_t)(e->ctx.sample_rate * 0.25f);
    while (done < budget) {
        unsigned t = atomic_load_explicit(&p->want_tail, memory_order_relaxed);
        if (t == atomic_load_explicit(&p->want_head, memory_order_acquire)) break;
        int w = atomic_load_explicit(&p->want[t % ST_WANTS], memory_order_acquire);
        if (w < 0) break; /* claimed, not filled in yet: next time */
        atomic_store_explicit(&p->want[t % ST_WANTS], -1, memory_order_relaxed);
        atomic_store_explicit(&p->want_tail, t + 1, memory_order_release);
        int si = w / 1048576, b = w % 1048576;
        st_stream *s = &p->s[si];
        if (!s->file || !atomic_load(&s->live) || b >= s->nblocks) continue;
        if (atomic_load(&s->slot_of[b]) < 0) {
            int slot = st_victim(p, now, grace);
            if (slot >= 0) {
                st_settle(e);
                if (st_fill(p, si, b, slot, now) == 0) done++;
            }
        }
        atomic_store_explicit(&s->asked[b], 0, memory_order_release);
    }
    st_unlock(p);
    return done;
}

void pk_engine_stream_stats(pk_engine *e, int *out4) {
    if (!out4) return;
    st_pool *p = e ? atomic_load(&e->streams) : NULL;
    out4[0] = out4[1] = out4[2] = out4[3] = 0;
    if (!p) return;
    st_lock(p); /* the loader may be moving them */
    out4[0] = p->nslots;
    for (int i = 0; i < p->nslots; i++) out4[1] += p->owner[i] >= 0;
    st_unlock(p);
    out4[2] = (int)atomic_load(&p->misses);
    out4[3] = (int)atomic_load(&p->reads);
}

int pk_abi_version(void) { return PK_ABI_VERSION; }

pk_engine *pk_engine_create(float sample_rate, int max_block) {
    if (sample_rate < 8000.f || max_block < 1) return NULL;
    pk_engine *e = (pk_engine *)calloc(1, sizeof(*e));
    if (!e) return NULL;
    e->ctx.sample_rate = sample_rate;
    e->ctx.max_block = max_block;
    e->ctx.bpm = 120.f;
    e->host.version = 1;
    e->host.block_frames = 16384;
    e->host.self = e;
    e->host.block = st_block_entry;
    e->host.frames = st_frames_entry;
    e->ctx.host = &e->host;
    e->stream_slots = 512;
    atomic_store(&e->bpm_now, 120.f);
    e->scratch = (float *)calloc((size_t)max_block * 2, sizeof(float));
    if (!e->scratch) {
        free(e);
        return NULL;
    }
    for (int i = 0; i < PK_CHANNELS + PK_BUSES; i++) e->strip_of[i] = -1;
    pk_mutex_init(&e->crew.mu);
    pk_cond_init(&e->crew.go);
    /* ~20 ms time constant, evaluated once per chunk */
    e->coef = 1.f - expf(-(float)PK_CHUNK / (0.02f * sample_rate));
    e->gain_cur = e->gain_target = e->gain_shadow = 1.f;
    for (int i = 0; i < PK_MAX_LFOS; i++) {
        for (int f = 0; f < PK_LFO_FIELDS; f++) e->lfo[i].f[f] = e->lfo_shadow[i][f] = lfo_def[f];
        e->lfo[i].rng = 0x9E3779B9u * (uint32_t)(i + 1);
        e->lfo[i].b = lfo_rand(&e->lfo[i]); /* the random shapes start somewhere */
        e->lfo[i].since = 1e9f; /* no note yet: no fade */
    }
    atomic_flag_clear(&e->busy);
    atomic_flag_clear(&e->aud_lock);
    atomic_store(&e->aud_where, -1.f);
    return e;
}

static void crew_stop(pk_engine *e);
void pk_engine_destroy(pk_engine *e) {
    if (!e) return;
    lock_wait(e);
    crew_stop(e);
    pk_mutex_free(&e->crew.mu);
    pk_cond_free(&e->crew.go);
    for (int s = 0; s < e->num_slots; s++)
        if (e->slots[s].desc && e->slots[s].self) e->slots[s].desc->destroy(e->slots[s].self);
    e->num_slots = 0;
    unlock(e);
    st_free(atomic_load(&e->streams));
    free(e->scratch);
    free(e);
}

int pk_engine_add(pk_engine *e, const pk_module_desc *d) { return pk_engine_add_to(e, d, 0); }

int pk_engine_add_to(pk_engine *e, const pk_module_desc *d, int where) {
    if (!e || !d) return -1;
    if (where_index(where) < 0 && where != PK_WHERE_MASTER) return -7;
    if (d->abi != PK_ABI_VERSION) return -2;
    if (d->num_params < 0 || d->num_params > PK_MAX_PARAMS) return -3;
    if (!d->create || !d->destroy || !d->process || !d->set_param) return -4;
    if (e->num_slots >= PK_MAX_SLOTS) return -5;
    void *self = d->create(&e->ctx);
    if (!self) return -6;
    lock_wait(e);
    int idx = e->num_slots;
    pk_slot *s = &e->slots[idx];
    memset(s, 0, sizeof(*s));
    s->desc = d;
    s->self = self;
    s->where = where;
    for (int p = 0; p < d->num_params; p++) {
        float v = clampf(d->params[p].def, d->params[p].min, d->params[p].max);
        s->cur[p] = s->target[p] = s->shadow[p] = v;
        s->settled = 0;
        atomic_store_explicit(&s->live[p], v, memory_order_relaxed);
        d->set_param(self, p, v);
    }
    e->num_slots = idx + 1;
    unlock(e);
    return idx;
}

int pk_engine_add_strip(pk_engine *e, int where) {
    int w = where_index(where);
    if (!e || w < 0) return -7;
    if (e->strip_of[w] >= 0) return -8;
    int idx = pk_engine_add_to(e, &strip_desc, where);
    if (idx >= 0) {
        lock_wait(e);
        e->strip_of[w] = idx;
        unlock(e);
    }
    return idx;
}

int pk_engine_add_input(pk_engine *e, int where) { return pk_engine_add_to(e, &input_desc, where); }

int pk_engine_slot_where(pk_engine *e, int slot) {
    if (!e || slot < 0 || slot >= e->num_slots) return -1;
    return e->slots[slot].where;
}

/* The module copies the sample in its own time, so the render is not held
 * up: this one slot is skipped (silent) while it does, and everything else
 * keeps playing. */
int pk_engine_load_sample(pk_engine *e, int slot, const float *mono, int frames, float sr) {
    if (!e || slot < 0 || slot >= e->num_slots || !mono || frames < 1) return -1;
    pk_slot *s = &e->slots[slot];
    if (!s->desc->load_sample) return -2;
    atomic_store(&s->loading, 1);
    lock_wait(e); /* a render that began before the flag was set has finished ... */
    unlock(e);    /* ... and every later one sees it */
    int r = s->desc->load_sample(s->self, mono, frames, sr);
    atomic_store(&s->loading, 0);
    return r;
}

/* One module silent, for one that's been out of the way: it
 * would carry on with what it was playing when it was put there. As above, only this slot is skipped. */
int pk_engine_reset_slot(pk_engine *e, int slot) {
    if (!e || slot < 0 || slot >= e->num_slots) return -1;
    pk_slot *s = &e->slots[slot];
    atomic_store(&s->loading, 1);
    lock_wait(e);
    unlock(e);
    if (s->desc->reset) s->desc->reset(s->self);
    atomic_store(&s->loading, 0);
    return 0;
}

static void drain(pk_engine *e);

/* Back to a known state: modules silent, parameters at their values with no
 * glide under way, LFOs at the start. Two renders after a reset with the same
 * events in between are identical, sample for sample (bounces rely on it). */
void pk_engine_reset(pk_engine *e) {
    if (!e) return;
    lock_wait(e);
    drain(e); /* values sent before the reset count, and land without gliding */
    while (atomic_flag_test_and_set_explicit(&e->aud_lock, memory_order_acquire)) {
    }
    e->aud_cur.data = e->aud_tail.data = NULL; /* no audition carries across a reset */
    e->aud_seen = atomic_load_explicit(&e->aud_seq, memory_order_relaxed);
    atomic_store_explicit(&e->aud_ack, e->aud_seen, memory_order_release);
    atomic_store_explicit(&e->aud_where, -1.f, memory_order_relaxed);
    atomic_flag_clear_explicit(&e->aud_lock, memory_order_release);
    for (int s = 0; s < e->num_slots; s++) {
        pk_slot *sl = &e->slots[s];
        for (int p = 0; p < sl->desc->num_params; p++) { /* values first: a reset may start from them */
            sl->cur[p] = sl->target[p];
            sl->settled = 0;
            sl->mod[p] = 0.f;
            sl->modded[p] = sl->was_modded[p] = 0;
            atomic_store_explicit(&sl->live[p], sl->cur[p], memory_order_relaxed);
            sl->desc->set_param(sl->self, p, sl->cur[p]);
        }
        if (sl->desc->reset) sl->desc->reset(sl->self);
        sl->pitch_mod = 0.f;
        sl->pitch_modded = sl->pitch_was = 0;
        sl->level = 0.f;
    }
    memset(e->chan_key, 0, sizeof(e->chan_key));
    for (int i = 0; i < PK_MAX_LFOS; i++) {
        pk_lfo *l = &e->lfo[i];
        l->phase = 0.0;
        l->cycle = 0;
        l->rng = 0x9E3779B9u * (uint32_t)(i + 1);
        l->a = 0.f;
        l->b = lfo_rand(l);
        l->depth = l->f[PK_LFO_DEPTH]; /* settled, as if it had always been there */
        l->depth2 = l->f[PK_LFO_DEPTH2];
        l->follow = 0.f;
        l->since = 1e9f;
    }
    e->gain_cur = e->gain_target;
    e->notes_held = 0;
    e->in_level = e->mix_level = e->last_vel = 0.f;
    unlock(e);
}

int pk_engine_set_param(pk_engine *e, int slot, int param, float value) {
    if (!e || isnan(value)) return -1; /* it would glide from NaN for ever after */
    int li = lfo_index(slot), ri = route_index(slot);
    if (ri >= 0) {
        if (param < 0 || param >= PK_ROUTE_FIELDS) return -1;
        if (param == PK_ROUTE_AMOUNT) value = clampf(value, -1.f, 1.f);
        else if (param == PK_ROUTE_SOURCE) value = clampf(floorf(value + 0.5f), 0.f, (float)(PK_MOD_SOURCES - 1));
        else value = floorf(value + 0.5f);
        e->route_shadow[ri][param] = value;
    } else if (slot == PK_SLOT_MASTER) {
        if (param != 0) return -1;
        value = clampf(value, 0.f, 4.f);
        e->gain_shadow = value;
    } else if (li >= 0) {
        if (param < 0 || param >= PK_LFO_FIELDS) return -1;
        value = clampf(value, lfo_min[param], lfo_max[param]);
        if (!lfo_continuous(param)) value = floorf(value + 0.5f);
        e->lfo_shadow[li][param] = value;
    } else {
        if (slot < 0 || slot >= e->num_slots) return -1;
        pk_slot *s = &e->slots[slot];
        if (param < 0 || param >= s->desc->num_params) return -1;
        value = clampf(value, s->desc->params[param].min, s->desc->params[param].max);
        s->shadow[param] = value;
    }
    unsigned h = atomic_load_explicit(&e->head, memory_order_relaxed);
    unsigned t = atomic_load_explicit(&e->tail, memory_order_acquire);
    if (h - t >= PK_RING) return -2; /* queue full: the audio thread is not running */
    e->ring[h & (PK_RING - 1)] = (pk_msg){slot, param, value};
    atomic_store_explicit(&e->head, h + 1, memory_order_release);
    return 0;
}

int pk_engine_send_event(pk_engine *e, int slot, const pk_event *ev, uint64_t when) {
    if (!e || !ev || isnan(ev->value)) return -1;
    if (slot != PK_SLOT_ALL) {
        if (slot < 0 || slot >= e->num_slots) return -1;
        if (!e->slots[slot].desc->event) return -3;
    }
    unsigned h = atomic_load_explicit(&e->ev_head, memory_order_relaxed);
    unsigned t = atomic_load_explicit(&e->ev_tail, memory_order_acquire);
    if (h - t >= PK_EV_RING) return -2;
    e->ev_ring[h & (PK_EV_RING - 1)] = (pk_timed){slot, when, *ev, 0.0};
    atomic_store_explicit(&e->ev_head, h + 1, memory_order_release);
    return 0;
}

static int push_timed(pk_engine *e, int slot, pk_event ev, uint64_t when) {
    unsigned h = atomic_load_explicit(&e->ev_head, memory_order_relaxed);
    unsigned t = atomic_load_explicit(&e->ev_tail, memory_order_acquire);
    if (h - t >= PK_EV_RING) return -2;
    e->ev_ring[h & (PK_EV_RING - 1)] = (pk_timed){slot, when, ev, 0.0};
    atomic_store_explicit(&e->ev_head, h + 1, memory_order_release);
    return 0;
}

int pk_engine_set_param_at(pk_engine *e, int slot, int param, float value, uint64_t when, int glide) {
    if (!e || isnan(value)) return -1;
    int li = lfo_index(slot);
    if (li >= 0) {
        if (param < 0 || param >= PK_LFO_FIELDS) return -1;
        value = clampf(value, lfo_min[param], lfo_max[param]);
        if (!lfo_continuous(param)) value = floorf(value + 0.5f);
    } else {
        if (slot < 0 || slot >= e->num_slots) return -1;
        const pk_module_desc *d = e->slots[slot].desc;
        if (param < 0 || param >= d->num_params) return -1;
        value = clampf(value, d->params[param].min, d->params[param].max);
    }
    return push_timed(e, slot, (pk_event){PK_EV_PARAM_AT, param, glide ? 1 : 0, value}, when);
}

int pk_engine_set_tempo(pk_engine *e, float bpm, uint64_t anchor_frame, double anchor_beat) {
    if (!e || !(bpm >= 10.f && bpm <= 400.f)) return -1;
    unsigned h = atomic_load_explicit(&e->ev_head, memory_order_relaxed);
    unsigned t = atomic_load_explicit(&e->ev_tail, memory_order_acquire);
    if (h - t >= PK_EV_RING) return -2;
    e->ev_ring[h & (PK_EV_RING - 1)] =
        (pk_timed){PK_SLOT_MASTER, anchor_frame, (pk_event){PK_EV_TEMPO, 0, 0, bpm}, anchor_beat};
    atomic_store_explicit(&e->ev_head, h + 1, memory_order_release);
    return 0;
}

double pk_engine_beat(pk_engine *e) { return e ? atomic_load_explicit(&e->beat_now, memory_order_relaxed) : 0.0; }
float pk_engine_bpm(pk_engine *e) { return e ? atomic_load_explicit(&e->bpm_now, memory_order_relaxed) : 0.f; }

int pk_engine_clear_events(pk_engine *e, int slot) {
    if (!e || (slot != PK_SLOT_ALL && (slot < 0 || slot >= e->num_slots))) return -1;
    return push_timed(e, slot, (pk_event){PK_EV_CLEAR, 0, 0, 0.f}, 0);
}

float pk_engine_get_param(pk_engine *e, int slot, int param) {
    if (!e) return 0.f;
    if (slot == PK_SLOT_MASTER) return e->gain_shadow;
    int ri = route_index(slot);
    if (ri >= 0) return param >= 0 && param < PK_ROUTE_FIELDS ? e->route_shadow[ri][param] : 0.f;
    int li = lfo_index(slot);
    if (li >= 0) return param >= 0 && param < PK_LFO_FIELDS ? e->lfo_shadow[li][param] : 0.f;
    if (slot < 0 || slot >= e->num_slots) return 0.f;
    if (param < 0 || param >= e->slots[slot].desc->num_params) return 0.f;
    return e->slots[slot].shadow[param];
}

void pk_engine_set_bypass(pk_engine *e, int slot, int bypass) {
    if (!e || slot < 0 || slot >= e->num_slots) return;
    atomic_store(&e->slots[slot].bypass, bypass ? 1 : 0);
}

static void drain(pk_engine *e) {
    unsigned t = atomic_load_explicit(&e->tail, memory_order_relaxed);
    unsigned h = atomic_load_explicit(&e->head, memory_order_acquire);
    while (t != h) {
        pk_msg m = e->ring[t & (PK_RING - 1)];
        int li = lfo_index(m.slot), ri = route_index(m.slot);
        if (ri >= 0) {
            e->route[ri][m.param] = m.value;
        } else if (m.slot == PK_SLOT_MASTER)
            e->gain_target = m.value;
        else if (li >= 0)
            e->lfo[li].f[m.param] = m.value;
        else if (m.slot >= 0 && m.slot < e->num_slots && m.param >= 0 && m.param < PK_MAX_PARAMS) {
            pk_slot *s = &e->slots[m.slot];
            s->target[m.param] = m.value;
            s->settled = 0;
            /* a stepped or toggle value never glides: hand it over now, so a key
             * pressed straight after the change (this block's events) hears it */
            if (m.param < s->desc->num_params && !s->modded[m.param] &&
                (s->desc->params[m.param].flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) &&
                !atomic_load_explicit(&s->loading, memory_order_acquire) && s->cur[m.param] != m.value) {
                s->cur[m.param] = m.value;
                atomic_store_explicit(&s->live[m.param], m.value, memory_order_relaxed);
                s->desc->set_param(s->self, m.param, m.value);
            }
        }
        t++;
    }
    atomic_store_explicit(&e->tail, t, memory_order_release);
}

static void apply_param_at(pk_engine *e, const pk_timed *t) {
    int li = lfo_index(t->slot), p = t->ev.note;
    if (li >= 0) {
        e->lfo[li].f[p] = t->ev.value;
        return;
    }
    if (t->slot < 0 || t->slot >= e->num_slots) return;
    pk_slot *s = &e->slots[t->slot];
    s->target[p] = t->ev.value;
    s->settled = 0;
    /* jump: the module hears it from this chunk on (one being handed a sample glides there once it's back) */
    if (!t->ev.channel && !atomic_load_explicit(&s->loading, memory_order_acquire)) {
        s->cur[p] = t->ev.value;
        if (!s->modded[p]) {
            atomic_store_explicit(&s->live[p], t->ev.value, memory_order_relaxed);
            s->desc->set_param(s->self, p, t->ev.value);
        }
    }
}

static void deliver(pk_engine *e, const pk_timed *t) {
    if (t->ev.type == PK_EV_TEMPO) { /* the anchor is the frame asked for, even if it arrives late */
        e->ctx.bpm = t->ev.value;
        e->anchor_frame = t->when;
        e->anchor_beat = t->x;
        atomic_store_explicit(&e->bpm_now, t->ev.value, memory_order_relaxed);
        return;
    }
    if (t->ev.type == PK_EV_PARAM_AT) {
        apply_param_at(e, t);
        return;
    }
    if (t->ev.type == PK_EV_NOTE_ON) {
        for (int i = 0; i < PK_MAX_LFOS; i++) {
            if (e->lfo[i].f[PK_LFO_RETRIG] > 0.5f) e->lfo[i].phase = 0.0;
            e->lfo[i].since = 0.f;
        }
        e->notes_held++;
        e->last_vel = t->ev.value;
    } else if (t->ev.type == PK_EV_NOTE_OFF) {
        if (e->notes_held > 0) e->notes_held--;
    } else if (t->ev.type == PK_EV_ALL_OFF) {
        e->notes_held = 0;
    }
    for (int si = 0; si < e->num_slots; si++) {
        pk_slot *s = &e->slots[si];
        if (!((t->slot == PK_SLOT_ALL || t->slot == si) && s->desc->event)) continue;
        if (atomic_load_explicit(&s->loading, memory_order_acquire)) continue;
        if (t->ev.type == PK_EV_NOTE_ON) { /* what the mod matrix reads */
            s->m_vel = t->ev.value;
            s->m_key = ((float)t->ev.note - 60.f) / 48.f;
            uint32_t x = e->mod_rng ? e->mod_rng : 0x9e3779b9u;
            x ^= x << 13;
            x ^= x >> 17;
            x ^= x << 5;
            e->mod_rng = x;
            s->m_rand = (float)(x >> 8) * (2.f / 16777216.f) - 1.f;
        } else if (t->ev.type == PK_EV_PRESSURE) {
            s->m_pressure = t->ev.value;
        } else if (t->ev.type == PK_EV_SLIDE) {
            s->m_slide = t->ev.value;
        }
        if (t->ev.type == PK_EV_BEND) { /* the wheel; LFO pitch rides on top of it */
            s->wheel = t->ev.value;
            pk_event ev = t->ev;
            ev.value = s->wheel + s->pitch_mod;
            s->desc->event(s->self, &ev);
        } else {
            s->desc->event(s->self, &t->ev);
        }
    }
}

static inline float lfo_rand(pk_lfo *l) { /* -1..1 */
    uint32_t x = l->rng;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    l->rng = x;
    return (float)(x >> 8) * (2.f / 16777216.f) - 1.f;
}

/* Advance an LFO by n frames and return its value, -1..1. A synced LFO
 * takes its phase from the beat instead, so it stays locked to the bar. */
static float lfo_step(pk_lfo *l, int n, float sample_rate, double beat) {
    int sync = (int)l->f[PK_LFO_SYNC];
    double ph;
    if (sync > 0 && sync < PK_DIVISION_COUNT) {
        double cycles = beat / pk_division_beats[sync];
        long long c = (long long)floor(cycles);
        ph = cycles - (double)c;
        if (c != l->cycle) { /* a new cycle of the grid */
            l->cycle = c;
            l->a = l->b;
            l->b = lfo_rand(l);
        }
    } else {
        ph = l->phase + (double)l->f[PK_LFO_RATE] * n / sample_rate;
        if (ph >= 1.0) { /* a new cycle: the random shapes pick their next value */
            ph -= floor(ph);
            l->a = l->b;
            l->b = lfo_rand(l);
        }
    }
    l->phase = ph;
    float p = (float)ph;
    switch ((int)l->f[PK_LFO_SHAPE]) {
    case PK_SHAPE_TRIANGLE: return p < 0.5f ? 4.f * p - 1.f : 3.f - 4.f * p;
    case PK_SHAPE_SAW: return 1.f - 2.f * p; /* falls, like a decay */
    case PK_SHAPE_SQUARE: return p < 0.5f ? 1.f : -1.f;
    case PK_SHAPE_RAMP: return 2.f * p - 1.f; /* rises */
    case PK_SHAPE_EXP: return 2.f * (expf(-5.f * p) - 0.006738f) / 0.993262f - 1.f; /* a quick fall, then slow */
    case PK_SHAPE_BLIP: return p < 0.08f ? 1.f : 0.f;               /* a short tick each cycle */
    case PK_SHAPE_RANDOM: return l->b;     /* one step per cycle */
    case PK_SHAPE_DRIFT: {                 /* glides from one random value to the next */
        float k = p * p * (3.f - 2.f * p);
        return l->a + (l->b - l->a) * k;
    }
    default: return sinf(2.f * 3.14159265f * p);
    }
}

/* Position of a value in a parameter's range, 0..1, logarithmic where the
 * parameter asks for it; and back. */
static float to_norm(const pk_param_info *pi, float v) {
    if ((pi->flags & PK_PARAM_LOG) && pi->min > 0.f) return logf(v / pi->min) / logf(pi->max / pi->min);
    return pi->max > pi->min ? (v - pi->min) / (pi->max - pi->min) : 0.f;
}
static float from_norm(const pk_param_info *pi, float n) {
    n = clampf(n, 0.f, 1.f);
    if ((pi->flags & PK_PARAM_LOG) && pi->min > 0.f) return pi->min * powf(pi->max / pi->min, n);
    return pi->min + (pi->max - pi->min) * n;
}

/* ENVELOPE source: how loud the LFO's own target sounds (its slot's place, just after it). */
static float lfo_envelope(const pk_engine *e, int ts) {
    return ts >= 0 && ts < e->num_slots ? fminf(1.f, e->slots[ts].level) : 0.f;
}

/* What one LFO destination adds: semitones to a note engine's pitch, or to a parameter. */
static void lfo_apply(pk_engine *e, int ts, int tp, float amount) {
    if (ts < 0 || ts >= e->num_slots || amount == 0.f) return;
    pk_slot *s = &e->slots[ts];
    if (tp == PK_TARGET_PITCH) {
        if (!s->desc->event) return;
        s->pitch_mod += 12.f * amount;
        s->pitch_modded = 1;
    } else if (tp >= 0 && tp < s->desc->num_params) {
        if (!s->modded[tp]) s->mod[tp] = 0.f;
        s->mod[tp] += amount;
        s->modded[tp] = 1;
        s->settled = 0;
    }
}

/* What a mod matrix source reads for a slot now (see pocketry.h). */
static float mod_source(pk_engine *e, int slot, int src) {
    const pk_slot *s = slot >= 0 && slot < e->num_slots ? &e->slots[slot] : NULL;
    switch (src) {
    case PK_MOD_VELOCITY: return s ? s->m_vel : e->last_vel;
    case PK_MOD_KEY: return s ? s->m_key : 0.f;
    case PK_MOD_PRESSURE: return s ? s->m_pressure : 0.f;
    case PK_MOD_RANDOM: return s ? s->m_rand : 0.f;
    case PK_MOD_SLIDE: return s ? s->m_slide : 0.f;
    case PK_MOD_BEND: return s ? clampf(s->wheel / 2.f, -1.f, 1.f) : 0.f;
    case PK_MOD_WHEEL: return atomic_load_explicit(&e->controls[0], memory_order_relaxed);
    case PK_MOD_LFO1: case PK_MOD_LFO2: case PK_MOD_LFO3: case PK_MOD_LFO4:
        return atomic_load_explicit(&e->lfo_out[src - PK_MOD_LFO1], memory_order_relaxed);
    case PK_MOD_NOTES: return e->notes_held > 0 ? 1.f : 0.f;
    case PK_MOD_INPUT: return fminf(1.f, e->in_level);
    case PK_MOD_MIX: return fminf(1.f, e->mix_level);
    case PK_MOD_CONTROL2: case PK_MOD_CONTROL3: case PK_MOD_CONTROL4:
        return atomic_load_explicit(&e->controls[1 + src - PK_MOD_CONTROL2], memory_order_relaxed);
    default: return 0.f;
    }
}

/* Run the LFOs for one chunk and gather what they add to each target. */
static void run_lfos(pk_engine *e, int n) {
    for (int si = 0; si < e->num_slots; si++) {
        pk_slot *s = &e->slots[si];
        if (!s->settled) memset(s->modded, 0, sizeof(s->modded));
        s->pitch_mod = 0.f;
        s->pitch_modded = 0;
    }
    for (int i = 0; i < PK_MAX_LFOS; i++) {
        pk_lfo *l = &e->lfo[i];
        l->depth += (l->f[PK_LFO_DEPTH] - l->depth) * e->coef;
        if (fabsf(l->depth - l->f[PK_LFO_DEPTH]) < 1e-5f) l->depth = l->f[PK_LFO_DEPTH];
        l->depth2 += (l->f[PK_LFO_DEPTH2] - l->depth2) * e->coef;
        if (fabsf(l->depth2 - l->f[PK_LFO_DEPTH2]) < 1e-5f) l->depth2 = l->f[PK_LFO_DEPTH2];
        float v = lfo_step(l, n, e->ctx.sample_rate, beat_at(e, e->pos));
        int src = (int)(l->f[PK_LFO_SOURCE] + 0.5f);
        if (src != PK_SOURCE_WAVE) { /* follow a level, RATE setting how quickly */
            float x = src == PK_SOURCE_INPUT ? e->in_level
                      : src == PK_SOURCE_MIX ? e->mix_level
                      : src == PK_SOURCE_NOTES ? (e->notes_held > 0 ? 1.f : 0.f)
                      : src == PK_SOURCE_VELOCITY ? e->last_vel
                                                  : lfo_envelope(e, (int)l->f[PK_LFO_TARGET_SLOT]);
            float k = 1.f - expf(-2.f * 3.14159265f * l->f[PK_LFO_RATE] * (float)n / e->ctx.sample_rate);
            l->follow += (x - l->follow) * k;
            v = l->follow;
        }
        l->since += (float)n / e->ctx.sample_rate;
        if (l->f[PK_LFO_FADE] > 0.f) v *= fminf(1.f, l->since / (l->f[PK_LFO_FADE] * 0.001f));
        atomic_store_explicit(&e->lfo_out[i], v, memory_order_relaxed);
        atomic_store_explicit(&e->lfo_phase[i], (float)l->phase, memory_order_relaxed);
        lfo_apply(e, (int)l->f[PK_LFO_TARGET_SLOT], (int)l->f[PK_LFO_TARGET_PARAM], l->depth * v);
        lfo_apply(e, (int)l->f[PK_LFO_TARGET2_SLOT], (int)l->f[PK_LFO_TARGET2_PARAM], l->depth2 * v);
    }
    /* the mod matrix: each route's source, smoothed a little so steps don't click */
    const float k = 1.f - expf(-(float)n / (0.004f * e->ctx.sample_rate));
    for (int r = 0; r < PK_MAX_ROUTES; r++) {
        const float *f = e->route[r];
        int src = (int)f[PK_ROUTE_SOURCE];
        if (src == PK_MOD_OFF || f[PK_ROUTE_AMOUNT] == 0.f) {
            e->route_now[r] = 0.f;
            continue;
        }
        float x = mod_source(e, (int)f[PK_ROUTE_SLOT], src);
        e->route_now[r] += (x - e->route_now[r]) * k;
        lfo_apply(e, (int)f[PK_ROUTE_SLOT], (int)f[PK_ROUTE_PARAM], f[PK_ROUTE_AMOUNT] * e->route_now[r]);
    }
}

/* Move newly queued events into the waiting list. If the list is full the
 * event is delivered at once: early is better than a note that never ends. */
static void drain_events(pk_engine *e) {
    unsigned t = atomic_load_explicit(&e->ev_tail, memory_order_relaxed);
    unsigned h = atomic_load_explicit(&e->ev_head, memory_order_acquire);
    for (; t != h; t++) {
        const pk_timed *m = &e->ev_ring[t & (PK_EV_RING - 1)];
        if (m->ev.type == PK_EV_CLEAR) { /* forget what is waiting for this slot */
            int keep = 0;
            for (int i = 0; i < e->num_pending; i++)
                if (!(m->slot == PK_SLOT_ALL || e->pending[i].slot == m->slot)) e->pending[keep++] = e->pending[i];
            e->num_pending = keep;
            continue;
        }
        if (e->num_pending < PK_PENDING)
            e->pending[e->num_pending++] = *m;
        else
            deliver(e, m);
    }
    atomic_store_explicit(&e->ev_tail, t, memory_order_release);
}

/* Hand over every waiting event that is due before `until`, keeping the
 * order in which they were sent. */
static void run_events(pk_engine *e, uint64_t until) {
    int keep = 0;
    for (int i = 0; i < e->num_pending; i++) {
        if (e->pending[i].when < until)
            deliver(e, &e->pending[i]);
        else
            e->pending[keep++] = e->pending[i];
    }
    e->num_pending = keep;
}

/* Untouched up to +-0.5 (-6 dBFS), then a quadratic knee that reaches
 * exactly +-1 at +-1.5 and is flat beyond. Below the knee nothing is
 * coloured, so stems add up to the mix exactly. */
static inline float soft_clip(float x) {
    float a = fabsf(x);
    if (a <= 0.5f) return x;
    float u = (a < 1.5f ? a : 1.5f) - 0.5f;
    float y = 0.5f + u - 0.5f * u * u;
    return x < 0.f ? -y : y;
}

/* Bring a slot's parameters up to date for this chunk: glide, LFOs, pitch. */
static void update_params(pk_engine *e, pk_slot *s) {
    const pk_module_desc *d = s->desc;
    if (atomic_load_explicit(&s->loading, memory_order_acquire)) return; /* catches up when loaded */
    int moving = 0;
    for (int p = 0; p < d->num_params && !s->settled; p++) {
        float diff = s->target[p] - s->cur[p];
        int modded = s->modded[p], was = s->was_modded[p];
        s->was_modded[p] = (unsigned char)modded;
        if (diff == 0.f && !modded && !was) continue;
        moving = 1;
        const pk_param_info *pi = &d->params[p];
        if ((pi->flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) || fabsf(diff) < 1e-4f * (pi->max - pi->min))
            s->cur[p] = s->target[p];
        else
            s->cur[p] += diff * e->coef;
        float v = s->cur[p];
        if (modded) {
            v = from_norm(pi, to_norm(pi, v) + s->mod[p]);
            if (pi->flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) v = floorf(v + 0.5f);
        }
        atomic_store_explicit(&s->live[p], v, memory_order_relaxed);
        d->set_param(s->self, p, v);
    }
    if (!moving) s->settled = 1;
    if ((s->pitch_modded || s->pitch_was) && d->event) {
        pk_event ev = {PK_EV_BEND, 0, 0, s->wheel + s->pitch_mod};
        d->event(s->self, &ev);
    }
    s->pitch_was = s->pitch_modded;
}

/* Run every module placed at `where` except its strip, in the order added. */
static void run_chain(pk_engine *e, int where, int strip, float *io, int n) {
    for (int si = 0; si < e->num_slots; si++) {
        pk_slot *s = &e->slots[si];
        if (s->where != where || si == strip) continue;
        if (atomic_load_explicit(&s->loading, memory_order_acquire)) continue;
        if (atomic_load_explicit(&s->bypass, memory_order_relaxed)) { /* out of the way altogether: an app can keep many modules by */
            s->level = 0.f;
            continue;
        }
        double t0 = pk_seconds();
        s->desc->process(s->self, io, n);
        s->busy += pk_seconds() - t0;
        float pk = 0.f, bad = 0.f;
        for (int i = 0; i < 2 * n; i++) {
            pk = fmaxf(pk, fabsf(io[i]));
            bad += io[i] * 0.f; /* NaN if any of it isn't a number */
        }
        if (isnan(bad)) { /* only this chunk is lost: an EQ or a reverb given it would never sound again */
            memset(io, 0, sizeof(float) * 2 * (size_t)n);
            pk = 0.f;
        }
        s->level = pk;
    }
}

/* Flush denormals to zero while rendering: a decaying value that drifts into the subnormal range
 * costs tens of times more per operation on most processors, and a module that forgets to flush
 * one (a mallet's push, a feedback tail) would otherwise cost the whole set its headroom. The
 * caller's floating-point mode is put back afterwards. */
#if defined(__x86_64__) || defined(_M_X64) || defined(__SSE__)
#include <xmmintrin.h>
typedef unsigned pk_fpmode;
static pk_fpmode fp_flush(void) {
    pk_fpmode old = _mm_getcsr();
    _mm_setcsr(old | 0x8040u); /* FTZ | DAZ */
    return old;
}
static void fp_restore(pk_fpmode old) { _mm_setcsr(old); }
#elif defined(__aarch64__) && !defined(_MSC_VER)
typedef unsigned long long pk_fpmode;
static pk_fpmode fp_flush(void) {
    pk_fpmode old;
    __asm__ volatile("mrs %0, fpcr" : "=r"(old));
    __asm__ volatile("msr fpcr, %0" ::"r"(old | (1ull << 24))); /* FZ */
    return old;
}
static void fp_restore(pk_fpmode old) { __asm__ volatile("msr fpcr, %0" ::"r"(old)); }
#elif defined(__arm__) && defined(__ARM_FP)
typedef unsigned int pk_fpmode;
static pk_fpmode fp_flush(void) {
    pk_fpmode old;
    __asm__ volatile("vmrs %0, fpscr" : "=r"(old));
    __asm__ volatile("vmsr fpscr, %0" ::"r"(old | (1u << 24))); /* FZ */
    return old;
}
static void fp_restore(pk_fpmode old) { __asm__ volatile("vmsr fpscr, %0" ::"r"(old)); }
#else
typedef int pk_fpmode;
static pk_fpmode fp_flush(void) { return 0; }
static void fp_restore(pk_fpmode old) { (void)old; }
#endif

/* ---- the crew: channels on more than one core ---- */
static void crew_take(pk_engine *e, unsigned round) {
    pk_crew *c = &e->crew;
    for (;;) {
        unsigned t = atomic_load_explicit(&c->ticket, memory_order_acquire);
        /* the ticket names its round, so one late from an earlier round takes nothing of this one's */
        if ((t >> 16) != round || (t & 0xffu) >= ((t >> 8) & 0xffu)) return;
        if (!atomic_compare_exchange_weak_explicit(&c->ticket, &t, t + 1u, memory_order_acq_rel, memory_order_relaxed)) continue;
        const int w = c->list[t & 0xffu];
        const double t0 = pk_seconds();
        memset(c->buf[w], 0, sizeof(c->buf[w]));
        run_chain(e, w, e->strip_of[w], c->buf[w], c->frames);
        c->cost[w] += ((float)(pk_seconds() - t0) - c->cost[w]) * 0.05f;
        atomic_fetch_add_explicit(&c->finished, 1u, memory_order_acq_rel);
    }
}
static inline void crew_pause(void) {
#if defined(__aarch64__) || defined(__arm__)
    __asm__ volatile("yield");
#elif defined(__x86_64__) || defined(__i386__)
    __builtin_ia32_pause();
#endif
}
static void *crew_main(void *arg) {
    pk_engine *e = (pk_engine *)arg;
    pk_crew *c = &e->crew;
    pk_fpmode mode = fp_flush();
    unsigned seen = 0;
    for (;;) {
        pk_lock(&c->mu);
        while (!c->quit && c->block == seen) pk_cond_wait(&c->go, &c->mu);
        const int quit = c->quit;
        seen = c->block;
        pk_unlock(&c->mu);
        if (quit) break;
        for (unsigned spins = 0; atomic_load_explicit(&c->open, memory_order_acquire);) {
            crew_take(e, atomic_load_explicit(&c->ticket, memory_order_acquire) >> 16);
            crew_pause();
            if ((++spins & 1023u) == 0) pk_thread_yield(); /* in case it's this core the others are waiting for */
        }
    }
    fp_restore(mode);
    return NULL;
}
static void crew_stop(pk_engine *e) {
    pk_crew *c = &e->crew;
    if (!c->n) return;
    pk_lock(&c->mu);
    c->quit = 1;
    pk_cond_wake_all(&c->go);
    pk_unlock(&c->mu);
    for (int i = 0; i < c->n; i++) pk_thread_join(c->th[i]);
    c->n = 0, c->quit = 0, c->placed = 0;
}
float pk_engine_sharing(pk_engine *e) {
    if (!e || !e->crew.n) return 0.f;
    return e->crew.rest > 0 ? -1.f : e->crew.worth;
}
int pk_engine_set_threads(pk_engine *e, int n) {
    if (!e) return -1;
    lock_wait(e);
    crew_stop(e);
    for (int i = 0; i < n && i < PK_WORKERS; i++) {
        if (pk_thread_start(&e->crew.th[i], crew_main, e) != 0) break;
        e->crew.n = i + 1;
    }
    n = e->crew.n;
    e->crew.worth = 0.7f, e->crew.rest = 0;
    unlock(e);
    return n;
}
/* Whether this block is worth sharing. Streamed sounds can be: their blocks are read by any of the crew (see stream.h). */
static int crew_begin(pk_engine *e) {
    pk_crew *c = &e->crew;
    if (!c->n) return 0;
    if (c->rest > 0) {
        if (--c->rest == 0) c->worth = 0.7f;
        return 0;
    }
    int places = 0;
    for (int w = 0; w < PK_CHANNELS; w++)
        for (int si = 0; si < e->num_slots; si++)
            if (e->slots[si].where == w && si != e->strip_of[w]) {
                places++;
                break;
            }
    if (places < 2) return 0;
    if (!c->placed || !pk_thread_same(c->under, pk_thread_me())) c->under = pk_thread_me(), c->placed = 1, pk_thread_under(c->th, c->n);
    atomic_store_explicit(&c->open, 1, memory_order_release);
    pk_lock(&c->mu);
    c->block++;
    pk_cond_wake_all(&c->go);
    pk_unlock(&c->mu);
    return 1;
}
static void crew_chunk(pk_engine *e, int n) {
    pk_crew *c = &e->crew;
    const double t0 = pk_seconds();
    int count = 0;
    for (int w = 0; w < PK_CHANNELS; w++) {
        int used = 0;
        for (int si = 0; si < e->num_slots && !used; si++) used = e->slots[si].where == w && si != e->strip_of[w];
        if (!used) continue;
        int at = count++;
        while (at > 0 && c->cost[c->list[at - 1]] < c->cost[w]) c->list[at] = c->list[at - 1], at--;
        c->list[at] = w;
    }
    c->frames = n;
    c->round = (c->round + 1u) & 0xffffu;
    atomic_store_explicit(&c->finished, 0u, memory_order_relaxed);
    atomic_store_explicit(&c->ticket, c->round << 16 | (unsigned)count << 8, memory_order_release);
    crew_take(e, c->round);
    for (unsigned spins = 0; (int)atomic_load_explicit(&c->finished, memory_order_acquire) < count;) { /* only what's under way */
        crew_pause();
        if ((++spins & 1023u) == 0) pk_thread_yield();
    }
    float alone = 1e-7f;
    for (int i = 0; i < count; i++) alone += c->cost[c->list[i]];
    const float ratio = (float)(pk_seconds() - t0) / alone;
    c->worth += ((ratio < 4.f ? ratio : 4.f) - c->worth) * 0.004f; /* over a third of a second or so */
}

static inline void add_into(float *dst, const float *src, int n) {
    for (int i = 0; i < 2 * n; i++) dst[i] += src[i];
}

/* Add `n` frames of an audition voice into `io`, with a gain ramp from
 * g0 to g1 across them. Returns 0 once the sound has ended. */
static int aud_mix(pk_audition *a, float *io, int n, float g0, float g1) {
    if (!a->data) return 0;
    const float k = (g1 - g0) / (float)n;
    for (int i = 0; i < n; i++) {
        int i0 = (int)a->pos;
        if (i0 >= a->frames) {
            a->data = NULL;
            return 0;
        }
        float fr = (float)(a->pos - i0);
        float x0 = a->data[i0], x1 = i0 + 1 < a->frames ? a->data[i0 + 1] : 0.f;
        float x = (x0 + (x1 - x0) * fr) * (g0 + k * (float)i);
        io[2 * i] += x;
        io[2 * i + 1] += x;
        a->pos += a->step;
    }
    return 1;
}

static void audition_chunk(pk_engine *e, float *io, int n) {
    unsigned seq = atomic_load_explicit(&e->aud_seq, memory_order_acquire);
    if (seq != e->aud_seen && !atomic_flag_test_and_set_explicit(&e->aud_lock, memory_order_acquire)) {
        e->aud_tail = e->aud_cur; /* fades out over this chunk */
        e->aud_cur = e->aud_req;
        e->aud_seen = atomic_load_explicit(&e->aud_seq, memory_order_relaxed);
        atomic_flag_clear_explicit(&e->aud_lock, memory_order_release);
    }
    if (e->aud_tail.data) {
        aud_mix(&e->aud_tail, io, n, e->aud_tail.gain, 0.f);
        e->aud_tail.data = NULL;
    }
    aud_mix(&e->aud_cur, io, n, e->aud_cur.gain, e->aud_cur.gain);
    /* the old buffer is no longer read: everything before aud_seen may go */
    atomic_store_explicit(&e->aud_ack, e->aud_seen, memory_order_release);
    atomic_store_explicit(&e->aud_where, e->aud_cur.data ? (float)(e->aud_cur.pos / e->aud_cur.frames) : -1.f,
                          memory_order_relaxed);
}

unsigned pk_engine_audition(pk_engine *e, const float *mono, int frames, float sample_rate, float gain) {
    if (!e) return 0;
    while (atomic_flag_test_and_set_explicit(&e->aud_lock, memory_order_acquire)) {
    }
    pk_audition r = {NULL, 0, 0.0, 1.0, 0.f};
    if (mono && frames > 0 && sample_rate > 0.f) {
        r.data = mono;
        r.frames = frames;
        r.step = (double)sample_rate / e->ctx.sample_rate;
        r.gain = gain;
    }
    e->aud_req = r;
    unsigned seq = atomic_fetch_add_explicit(&e->aud_seq, 1, memory_order_release) + 1;
    atomic_flag_clear_explicit(&e->aud_lock, memory_order_release);
    return seq;
}

unsigned pk_engine_audition_done(pk_engine *e) {
    return e ? atomic_load_explicit(&e->aud_ack, memory_order_acquire) : 0;
}

float pk_engine_audition_where(pk_engine *e) {
    return e ? atomic_load_explicit(&e->aud_where, memory_order_relaxed) : -1.f;
}

/* Where a strip's output goes: 0 = main, k = output pair k, folded into
 * main when this render has no pair k. */
static inline int route(const pk_slot *s, int pairs) {
    int k = (int)(((const pk_strip *)s->self)->p[PK_STRIP_OUTPUT] + 0.5f);
    return k > 0 && k < pairs ? k : 0;
}

/* A tuning set from the control thread reaches the module as 128 TUNE
 * events here, on the audio thread, rather than through the event ring. */
static void apply_tunings(pk_engine *e) {
    for (int si = 0; si < e->num_slots; si++) {
        pk_slot *s = &e->slots[si];
        if (!atomic_load_explicit(&s->tune_dirty, memory_order_acquire) || !s->desc->event) continue;
        if (atomic_load_explicit(&s->loading, memory_order_acquire)) continue; /* next block */
        atomic_store_explicit(&s->tune_dirty, 0, memory_order_relaxed);
        for (int k = 0; k < 128; k++) {
            pk_event ev = {PK_EV_TUNE, k, 0, s->tune[k]};
            s->desc->event(s->self, &ev);
        }
    }
}

/* How much of the time a block lasts went into making it: each slot's
 * process() and the whole render, smoothed over about half a second; the
 * worst whole block falls back over about two seconds. */
static void measure_load(pk_engine *e, double took, int frames) {
    if (frames <= 0) return;
    const double real = (double)frames / (double)e->ctx.sample_rate;
    const float k = 1.f - expf(-(float)real / 0.5f), fall = expf(-(float)real / 2.f);
    const float whole = (float)(took / real);
    float l = atomic_load_explicit(&e->load, memory_order_relaxed);
    atomic_store_explicit(&e->load, l + (whole - l) * k, memory_order_relaxed);
    float pk = atomic_load_explicit(&e->load_peak, memory_order_relaxed) * fall;
    atomic_store_explicit(&e->load_peak, whole > pk ? whole : pk, memory_order_relaxed);
    for (int si = 0; si < e->num_slots; si++) {
        pk_slot *s = &e->slots[si];
        float sl = atomic_load_explicit(&s->load, memory_order_relaxed);
        atomic_store_explicit(&s->load, sl + ((float)(s->busy / real) - sl) * k, memory_order_relaxed);
    }
}

/* Render `frames` (<= max_block) frames of `nch` interleaved channels,
 * with `in` (in_ch channels, or NULL) as the device input for those frames. */
static void render_block_now(pk_engine *e, float *out, int frames, int nch, const float *in, int in_ch);
static void render_block(pk_engine *e, float *out, int frames, int nch, const float *in, int in_ch) {
    pk_fpmode mode = fp_flush();
    atomic_fetch_add_explicit(&e->render_seq, 1, memory_order_seq_cst); /* odd: a stream's slot may be in use */
    render_block_now(e, out, frames, nch, in, in_ch);
    atomic_fetch_add_explicit(&e->render_seq, 1, memory_order_seq_cst);
    fp_restore(mode);
}

static void render_block_now(pk_engine *e, float *out, int frames, int nch, const float *in, int in_ch) {
    if (!lock_try(e)) {
        memset(out, 0, sizeof(float) * (size_t)nch * (size_t)frames);
        atomic_fetch_add(&e->dropped, 1);
        return;
    }
    const double t_start = pk_seconds();
    for (int si = 0; si < e->num_slots; si++) e->slots[si].busy = 0.0;
    drain(e);
    apply_tunings(e);
    drain_events(e);
    const int pairs = nch / 2;
    float pk[2] = {0.f, 0.f};
    float key[PK_CHANNELS]; /* each channel's peak after its modules, before its strip: the duck keys */
    memcpy(key, e->chan_key, sizeof(key));
    float pair[PK_MAX_OUTPUTS / 2][2 * PK_CHUNK]; /* [0] is main */
    float bus[PK_BUSES][2 * PK_CHUNK], ch[2 * PK_CHUNK];
    const int shared = crew_begin(e);
    for (int off = 0; off < frames; off += PK_CHUNK) {
        int n = frames - off < PK_CHUNK ? frames - off : PK_CHUNK;
        const size_t bytes = sizeof(float) * 2 * (size_t)n;
        for (int k = 0; k < pairs; k++) memset(pair[k], 0, bytes);
        for (int b = 0; b < PK_BUSES; b++) memset(bus[b], 0, bytes);
        if (e->num_pending) run_events(e, e->pos + (uint64_t)(n + 1) / 2); /* nearest boundary */
        e->in_level = 0.f;
        if (in)
            for (int i = 0; i < n * in_ch; i++) e->in_level = fmaxf(e->in_level, fabsf(in[(size_t)off * in_ch + i]));
        run_lfos(e, n);
        e->pos += (uint64_t)n;
        for (int si = 0; si < e->num_slots; si++) {
            pk_slot *s = &e->slots[si];
            update_params(e, s);
            if (s->desc == &input_desc) { /* the input module reads this chunk of the device input */
                pk_input *ip = (pk_input *)s->self;
                ip->in = in ? in + (size_t)off * (size_t)in_ch : NULL;
                ip->in_ch = in ? in_ch : 0;
            }
        }

        /* solo: if any channel is soloed, the others fall silent (buses carry on) */
        int any_solo = 0;
        for (int c = 0; c < PK_CHANNELS; c++)
            if (e->strip_of[c] >= 0 && ((pk_strip *)e->slots[e->strip_of[c]].self)->p[PK_STRIP_SOLO] > 0.5f)
                any_solo = 1;

        if (shared) crew_chunk(e, n); /* every channel's modules, side by side; the strips come after, in order */

        /* channels, then buses */
        for (int w = 0; w < PK_CHANNELS + PK_BUSES; w++) {
            int where = w < PK_CHANNELS ? w : PK_WHERE_BUS(w - PK_CHANNELS);
            int strip = e->strip_of[w], used = strip >= 0 || w >= PK_CHANNELS; /* a bus always returns */
            for (int si = 0; si < e->num_slots && !used; si++) used = e->slots[si].where == where;
            if (!used) continue;
            float *io = w >= PK_CHANNELS ? bus[w - PK_CHANNELS] : shared ? e->crew.buf[w] : ch;
            if (!shared || w >= PK_CHANNELS) {
                if (w < PK_CHANNELS) memset(ch, 0, bytes);
                run_chain(e, where, strip, io, n);
            } else {
                int any = 0;
                for (int si = 0; si < e->num_slots && !any; si++) any = e->slots[si].where == w && si != strip;
                if (!any) memset(io, 0, bytes); /* a strip with nothing on it: silence, not what was last there */
            }
            if (w < PK_CHANNELS) {
                float kp = 0.f;
                for (int i = 0; i < 2 * n; i++) kp = fmaxf(kp, fabsf(io[i]));
                key[w] = kp;
            }
            int dest = 0;
            if (strip >= 0) {
                pk_slot *ss = &e->slots[strip];
                pk_strip *st = (pk_strip *)ss->self;
                {
                    int from = (int)(st->p[PK_STRIP_DUCK_FROM] + 0.5f) - 1; /* an earlier channel: this chunk's */
                    st->key = from >= 0 && from < PK_CHANNELS && from != w ? key[from] : 0.f;
                }
                st->silenced = w < PK_CHANNELS && any_solo && st->p[PK_STRIP_SOLO] <= 0.5f;
                st->send_a = w < PK_CHANNELS ? bus[0] : NULL;
                st->send_b = w < PK_CHANNELS ? bus[1] : NULL;
                if (!atomic_load_explicit(&ss->bypass, memory_order_relaxed)) strip_process(st, io, n);
                dest = route(ss, pairs);
            }
            add_into(pair[dest], io, n);
        }

        /* the master chain, then the master gain, on main only */
        run_chain(e, PK_WHERE_MASTER, -1, pair[0], n);
        audition_chunk(e, pair[0], n); /* browsing: heard at the master volume, never in a bounce */
        e->gain_cur += (e->gain_target - e->gain_cur) * e->coef;
        const float g = e->gain_cur;
        e->mix_level = 0.f;
        for (int i = 0; i < 2 * n; i++) e->mix_level = fmaxf(e->mix_level, fabsf(pair[0][i] * g));
        for (int k = 0; k < pairs; k++) {
            float *src = pair[k];
            float *dst = out + (size_t)off * (size_t)nch + 2 * (size_t)k;
            for (int i = 0; i < n; i++)
                for (int c = 0; c < 2; c++) {
                    float x = src[2 * i + c] * (k == 0 ? g : 1.f);
                    if (!(x == x)) x = 0.f; /* a NaN from a module must not reach the speaker */
                    x = soft_clip(x);
                    dst[(size_t)i * (size_t)nch + (size_t)c] = x;
                    if (k == 0 && fabsf(x) > pk[c]) pk[c] = fabsf(x);
                }
        }
    }
    if (shared) {
        atomic_store_explicit(&e->crew.open, 0, memory_order_release);
        if (e->crew.worth > 1.05f) e->crew.rest = 1000;
    }
    atomic_store(&e->peak[0], pk[0]);
    atomic_store(&e->peak[1], pk[1]);
    memcpy(e->chan_key, key, sizeof(key));
    measure_load(e, pk_seconds() - t_start, frames);
    atomic_store_explicit(&e->frames, e->pos, memory_order_relaxed);
    atomic_store_explicit(&e->beat_now, beat_at(e, e->pos), memory_order_relaxed);
    unlock(e);
}

void pk_engine_render_duplex(pk_engine *e, float *out, int frames, int channels, const float *in,
                             int in_channels) {
    if (!e || !out || channels < 2 || channels > PK_MAX_OUTPUTS || channels % 2) return;
    if (in && (in_channels < 1 || in_channels > 2)) in = NULL;
    while (frames > 0) {
        int n = frames < e->ctx.max_block ? frames : e->ctx.max_block;
        render_block(e, out, n, channels, in, in_channels);
        out += (size_t)channels * (size_t)n;
        if (in) in += (size_t)in_channels * (size_t)n;
        frames -= n;
    }
}

void pk_engine_render_multi(pk_engine *e, float *out, int frames, int channels) {
    pk_engine_render_duplex(e, out, frames, channels, NULL, 0);
}

void pk_engine_render_f32(pk_engine *e, float *out, int frames) { pk_engine_render_multi(e, out, frames, 2); }

void pk_engine_render_s16(pk_engine *e, int16_t *out, int frames) {
    if (!e || !out) return;
    while (frames > 0) {
        int n = frames < e->ctx.max_block ? frames : e->ctx.max_block;
        render_block(e, e->scratch, n, 2, NULL, 0);
        for (int i = 0; i < 2 * n; i++) out[i] = (int16_t)lrintf(e->scratch[i] * 32767.f);
        out += 2 * n;
        frames -= n;
    }
}

float pk_engine_peak(pk_engine *e, int ch) {
    if (!e || ch < 0 || ch > 1) return 0.f;
    return atomic_load(&e->peak[ch]);
}

unsigned pk_engine_dropped(pk_engine *e) { return e ? atomic_load(&e->dropped) : 0; }
void pk_engine_set_control(pk_engine *e, int control, float value) {
    if (!e || control < 0 || control >= PK_CONTROLS || isnan(value)) return;
    atomic_store_explicit(&e->controls[control], clampf(value, 0.f, 1.f), memory_order_relaxed);
}

float pk_engine_load(pk_engine *e, int slot) {
    if (!e) return 0.f;
    if (slot == PK_LOAD_PEAK) return atomic_load_explicit(&e->load_peak, memory_order_relaxed);
    if (slot < 0) return atomic_load_explicit(&e->load, memory_order_relaxed);
    if (slot >= e->num_slots) return 0.f;
    return atomic_load_explicit(&e->slots[slot].load, memory_order_relaxed);
}

int pk_engine_set_tuning(pk_engine *e, int slot, const float *offsets) {
    if (!e || slot < 0 || slot >= e->num_slots) return -1;
    pk_slot *s = &e->slots[slot];
    if (!s->desc->event) return -3;
    for (int k = 0; k < 128; k++) s->tune[k] = offsets && !isnan(offsets[k]) ? offsets[k] : 0.f;
    atomic_store_explicit(&s->tune_dirty, 1, memory_order_release);
    return 0;
}

float pk_engine_mod_source(pk_engine *e, int slot, int source) {
    if (!e) return 0.f;
    return mod_source(e, slot, source); /* a read across threads of plain floats: fine for a meter */
}

float pk_engine_lfo_value(pk_engine *e, int lfo) {
    if (!e || lfo < 0 || lfo >= PK_MAX_LFOS) return 0.f;
    return atomic_load_explicit(&e->lfo_out[lfo], memory_order_relaxed);
}

float pk_engine_lfo_phase(pk_engine *e, int lfo) {
    if (!e || lfo < 0 || lfo >= PK_MAX_LFOS) return 0.f;
    return atomic_load_explicit(&e->lfo_phase[lfo], memory_order_relaxed);
}

float pk_engine_param_live(pk_engine *e, int slot, int param) {
    if (!e || slot < 0 || slot >= e->num_slots || param < 0 || param >= e->slots[slot].desc->num_params)
        return 0.f;
    return atomic_load_explicit(&e->slots[slot].live[param], memory_order_relaxed);
}

uint64_t pk_engine_frames(pk_engine *e) { return e ? atomic_load_explicit(&e->frames, memory_order_relaxed) : 0; }

float pk_engine_readout(pk_engine *e, int slot, int what) {
    if (!e || slot < 0 || slot >= e->num_slots) return 0.f;
    pk_slot *s = &e->slots[slot];
    return s->desc->readout ? s->desc->readout(s->self, what) : 0.f;
}

void pk_s16_to_mono_f32(const int16_t *in, int frames, int channels, float *out) {
    if (!in || !out || channels < 1) return;
    const float k = 1.f / (32768.f * (float)channels);
    for (int i = 0; i < frames; i++) {
        int acc = 0;
        for (int c = 0; c < channels; c++) acc += in[i * channels + c];
        out[i] = (float)acc * k;
    }
}

void pk_pair_to_s16(const float *in, int frames, int channels, int pair, int16_t *out) {
    if (!in || !out || pair < 0 || 2 * pair + 1 >= channels) return;
    for (int i = 0; i < frames; i++)
        for (int c = 0; c < 2; c++) {
            float x = in[(size_t)i * channels + 2 * pair + c];
            x = x > 1.f ? 1.f : (x < -1.f ? -1.f : x);
            out[2 * i + c] = (int16_t)lrintf(x * 32767.f);
        }
}

void pk_f32_to_s16(const float *in, int count, int16_t *out) {
    if (!in || !out) return;
    for (int i = 0; i < count; i++) {
        float x = in[i] > 1.f ? 1.f : (in[i] < -1.f ? -1.f : in[i]);
        out[i] = (int16_t)lrintf(x * 32767.f);
    }
}

void pk_f32_to_side_f32(const float *in, int frames, float *out) { /* interleaved stereo: (left - right) / 2 */
    if (!in || !out) return;
    for (int i = 0; i < frames; i++) out[i] = 0.5f * (in[2 * (size_t)i] - in[2 * (size_t)i + 1]);
}

void pk_f32_to_mono_f32(const float *in, int frames, int channels, float *out) {
    if (!in || !out || channels < 1) return;
    const float k = 1.f / (float)channels;
    for (int i = 0; i < frames; i++) {
        float acc = 0.f;
        for (int c = 0; c < channels; c++) acc += in[(size_t)i * channels + c];
        out[i] = acc * k;
    }
}

/* Resample mono audio by `ratio` (output rate / input rate) into `out`
 * (`out_frames` long), with 4-point Hermite interpolation. */
void pk_resample(const float *in, int frames, double ratio, float *out, int out_frames) {
    if (!in || !out || frames < 1 || ratio <= 0.0) return;
    for (int o = 0; o < out_frames; o++) {
        double f = o / ratio;
        int i = (int)f;
        float t = (float)(f - i);
        if (i > frames) { /* past the end */
            out[o] = 0.f;
            continue;
        }
        float xm = i > 0 ? in[i - 1] : in[0], x0 = i < frames ? in[i] : 0.f;
        float x1 = i + 1 < frames ? in[i + 1] : 0.f, x2 = i + 2 < frames ? in[i + 2] : 0.f;
        float c1 = 0.5f * (x1 - xm), c2 = xm - 2.5f * x0 + 2.f * x1 - 0.5f * x2, c3 = 0.5f * (x2 - xm) + 1.5f * (x0 - x1);
        out[o] = ((c3 * t + c2) * t + c1) * t + x0;
    }
}

/* The period of one window of mono audio, by YIN (de Cheveigne and
 * Kawahara): the cumulative-mean-normalised difference function, the first
 * dip under a threshold, refined with a parabola. Looks between lo and hi
 * Hz and needs at least two periods of the lowest (n >= 2 * sr / lo).
 * Returns Hz, or 0 when nothing periodic was found; *aperiodicity (may be
 * NULL) is 0 for a pure tone and near 1 for noise. */
float pk_yin(const float *x, int n, float sr, float lo, float hi, float *aperiodicity) {
    if (aperiodicity) *aperiodicity = 1.f;
    if (!x || sr <= 0.f || lo <= 0.f || hi <= lo) return 0.f;
    int tmin = (int)(sr / hi), tmax = (int)(sr / lo) + 1;
    if (tmin < 2) tmin = 2;
    int w = n - tmax;
    if (w < tmax || tmax >= 8192) return 0.f;
    float d[8194];
    d[0] = 1.f;
    double run = 0.0;
    for (int tau = 1; tau <= tmax + 1; tau++) {
        double s = 0.0;
        for (int j = 0; j < w && j + tau < n; j++) { /* tmax + 1, only for the parabola, has one fewer */
            double diff = (double)x[j] - x[j + tau];
            s += diff * diff;
        }
        run += s;
        d[tau] = run > 0.0 ? (float)(s * tau / run) : 1.f;
    }
    int best = -1;
    for (int tau = tmin; tau <= tmax; tau++) {
        if (d[tau] < 0.12f) {
            while (tau + 1 <= tmax && d[tau + 1] < d[tau]) tau++; /* to the bottom of the dip */
            best = tau;
            break;
        }
    }
    if (best < 0) { /* no dip under the threshold: the deepest one, if it is clear enough */
        best = tmin;
        for (int tau = tmin; tau <= tmax; tau++)
            if (d[tau] < d[best]) best = tau;
    }
    if (aperiodicity) *aperiodicity = d[best];
    float a = d[best - 1], b = d[best], c = d[best + 1];
    float den = a - 2.f * b + c, shift = den != 0.f ? 0.5f * (a - c) / den : 0.f;
    if (shift > 1.f || shift < -1.f) shift = 0.f;
    return sr / ((float)best + shift);
}

/* In place: multiply by a gain going linearly from g0 to g1 across n frames. */
void pk_gain_ramp(float *x, int n, float g0, float g1) {
    if (!x || n < 1) return;
    const float k = n > 1 ? (g1 - g0) / (float)(n - 1) : 0.f;
    for (int i = 0; i < n - 1; i++) x[i] *= g0 + k * (float)i;
    x[n - 1] *= n > 1 ? g1 : g0; /* the ends exactly, whatever the rounding (a fade really reaches 0) */
}

/* In place: back to front. */
void pk_reverse(float *x, int n) {
    if (!x) return;
    for (int i = 0, j = n - 1; i < j; i++, j--) {
        float t = x[i];
        x[i] = x[j];
        x[j] = t;
    }
}

void pk_peaks(const float *mono, int frames, float *out, int bins) {
    if (!mono || !out || bins < 1) return;
    for (int b = 0; b < bins; b++) {
        int64_t a = (int64_t)frames * b / bins, z = (int64_t)frames * (b + 1) / bins; /* 32-bit long on Windows overflows */
        float lo = 0.f, hi = 0.f;
        for (int64_t i = a; i < z; i++) {
            if (mono[i] < lo) lo = mono[i];
            if (mono[i] > hi) hi = mono[i];
        }
        out[2 * b] = lo;
        out[2 * b + 1] = hi;
    }
}
