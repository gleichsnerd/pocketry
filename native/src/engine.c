/* engine.c -- module host: parameter queue, smoothing, mixing, output stage. */
#include "pocketry.h"

#include <math.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#define pk_yield() Sleep(0)
#else
#include <sched.h>
#define pk_yield() sched_yield()
#endif

#define PK_MAX_SLOTS 16
#define PK_MAX_PARAMS 32
#define PK_RING 1024 /* power of two */
#define PK_CHUNK 64  /* control-rate granularity in frames */

typedef struct {
    int slot, param;
    float value;
} pk_msg;

typedef struct {
    int slot;
    uint64_t when;
    pk_event ev;
} pk_timed;

#define PK_EV_RING 256 /* power of two */
#define PK_PENDING 256

typedef struct {
    const pk_module_desc *desc;
    void *self;
    float cur[PK_MAX_PARAMS];    /* audio thread */
    float target[PK_MAX_PARAMS]; /* audio thread */
    float shadow[PK_MAX_PARAMS]; /* control thread */
    atomic_int bypass;
} pk_slot;

struct pk_engine {
    pk_ctx ctx;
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
    atomic_uint dropped;
};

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

int pk_abi_version(void) { return PK_ABI_VERSION; }

pk_engine *pk_engine_create(float sample_rate, int max_block) {
    if (sample_rate < 8000.f || max_block < 1) return NULL;
    pk_engine *e = (pk_engine *)calloc(1, sizeof(*e));
    if (!e) return NULL;
    e->ctx.sample_rate = sample_rate;
    e->ctx.max_block = max_block;
    e->scratch = (float *)calloc((size_t)max_block * 2, sizeof(float));
    if (!e->scratch) {
        free(e);
        return NULL;
    }
    /* ~20 ms time constant, evaluated once per chunk */
    e->coef = 1.f - expf(-(float)PK_CHUNK / (0.02f * sample_rate));
    e->gain_cur = e->gain_target = e->gain_shadow = 1.f;
    atomic_flag_clear(&e->busy);
    return e;
}

void pk_engine_destroy(pk_engine *e) {
    if (!e) return;
    lock_wait(e);
    for (int s = 0; s < e->num_slots; s++)
        if (e->slots[s].desc && e->slots[s].self) e->slots[s].desc->destroy(e->slots[s].self);
    e->num_slots = 0;
    unlock(e);
    free(e->scratch);
    free(e);
}

int pk_engine_add(pk_engine *e, const pk_module_desc *d) {
    if (!e || !d) return -1;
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
    for (int p = 0; p < d->num_params; p++) {
        float v = clampf(d->params[p].def, d->params[p].min, d->params[p].max);
        s->cur[p] = s->target[p] = s->shadow[p] = v;
        d->set_param(self, p, v);
    }
    e->num_slots = idx + 1;
    unlock(e);
    return idx;
}

int pk_engine_load_sample(pk_engine *e, int slot, const float *mono, int frames, float sr) {
    if (!e || slot < 0 || slot >= e->num_slots || !mono || frames < 1) return -1;
    pk_slot *s = &e->slots[slot];
    if (!s->desc->load_sample) return -2;
    lock_wait(e);
    int r = s->desc->load_sample(s->self, mono, frames, sr);
    unlock(e);
    return r;
}

void pk_engine_reset(pk_engine *e) {
    if (!e) return;
    lock_wait(e);
    for (int s = 0; s < e->num_slots; s++)
        if (e->slots[s].desc->reset) e->slots[s].desc->reset(e->slots[s].self);
    unlock(e);
}

int pk_engine_set_param(pk_engine *e, int slot, int param, float value) {
    if (!e) return -1;
    if (slot == PK_SLOT_MASTER) {
        if (param != 0) return -1;
        value = clampf(value, 0.f, 4.f);
        e->gain_shadow = value;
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
    if (!e || !ev) return -1;
    if (slot != PK_SLOT_ALL) {
        if (slot < 0 || slot >= e->num_slots) return -1;
        if (!e->slots[slot].desc->event) return -3;
    }
    unsigned h = atomic_load_explicit(&e->ev_head, memory_order_relaxed);
    unsigned t = atomic_load_explicit(&e->ev_tail, memory_order_acquire);
    if (h - t >= PK_EV_RING) return -2;
    e->ev_ring[h & (PK_EV_RING - 1)] = (pk_timed){slot, when, *ev};
    atomic_store_explicit(&e->ev_head, h + 1, memory_order_release);
    return 0;
}

float pk_engine_get_param(pk_engine *e, int slot, int param) {
    if (!e) return 0.f;
    if (slot == PK_SLOT_MASTER) return e->gain_shadow;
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
        if (m.slot == PK_SLOT_MASTER)
            e->gain_target = m.value;
        else if (m.slot >= 0 && m.slot < e->num_slots && m.param >= 0 && m.param < PK_MAX_PARAMS)
            e->slots[m.slot].target[m.param] = m.value;
        t++;
    }
    atomic_store_explicit(&e->tail, t, memory_order_release);
}

static void deliver(pk_engine *e, const pk_timed *t) {
    for (int si = 0; si < e->num_slots; si++) {
        pk_slot *s = &e->slots[si];
        if ((t->slot == PK_SLOT_ALL || t->slot == si) && s->desc->event) s->desc->event(s->self, &t->ev);
    }
}

/* Move newly queued events into the waiting list. If the list is full the
 * event is delivered at once: early is better than a note that never ends. */
static void drain_events(pk_engine *e) {
    unsigned t = atomic_load_explicit(&e->ev_tail, memory_order_relaxed);
    unsigned h = atomic_load_explicit(&e->ev_head, memory_order_acquire);
    for (; t != h; t++) {
        const pk_timed *m = &e->ev_ring[t & (PK_EV_RING - 1)];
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

/* Gentle saturation that reaches exactly +-1 at +-1.5 and is flat beyond. */
static inline float soft_clip(float x) {
    x = clampf(x, -1.5f, 1.5f);
    return x - (4.f / 27.f) * x * x * x;
}

static void render_block(pk_engine *e, float *out, int frames) {
    if (!lock_try(e)) {
        memset(out, 0, sizeof(float) * 2 * (size_t)frames);
        atomic_fetch_add(&e->dropped, 1);
        return;
    }
    drain(e);
    drain_events(e);
    float pk[2] = {0.f, 0.f};
    for (int off = 0; off < frames; off += PK_CHUNK) {
        int n = frames - off < PK_CHUNK ? frames - off : PK_CHUNK;
        float *io = out + 2 * off;
        memset(io, 0, sizeof(float) * 2 * (size_t)n);
        if (e->num_pending) run_events(e, e->pos + (uint64_t)(n + 1) / 2); /* nearest boundary */
        e->pos += (uint64_t)n;
        for (int si = 0; si < e->num_slots; si++) {
            pk_slot *s = &e->slots[si];
            const pk_module_desc *d = s->desc;
            for (int p = 0; p < d->num_params; p++) {
                float diff = s->target[p] - s->cur[p];
                if (diff == 0.f) continue;
                const pk_param_info *pi = &d->params[p];
                if ((pi->flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) ||
                    fabsf(diff) < 1e-4f * (pi->max - pi->min))
                    s->cur[p] = s->target[p];
                else
                    s->cur[p] += diff * e->coef;
                d->set_param(s->self, p, s->cur[p]);
            }
            if (!atomic_load_explicit(&s->bypass, memory_order_relaxed)) d->process(s->self, io, n);
        }
        e->gain_cur += (e->gain_target - e->gain_cur) * e->coef;
        float g = e->gain_cur;
        for (int i = 0; i < 2 * n; i++) {
            float x = io[i] * g;
            if (!(x == x)) x = 0.f; /* a NaN from a module must not reach the speaker */
            x = soft_clip(x);
            io[i] = x;
            float a = fabsf(x);
            if (a > pk[i & 1]) pk[i & 1] = a;
        }
    }
    atomic_store(&e->peak[0], pk[0]);
    atomic_store(&e->peak[1], pk[1]);
    atomic_store_explicit(&e->frames, e->pos, memory_order_relaxed);
    unlock(e);
}

void pk_engine_render_f32(pk_engine *e, float *out, int frames) {
    if (!e || !out) return;
    while (frames > 0) {
        int n = frames < e->ctx.max_block ? frames : e->ctx.max_block;
        render_block(e, out, n);
        out += 2 * n;
        frames -= n;
    }
}

void pk_engine_render_s16(pk_engine *e, int16_t *out, int frames) {
    if (!e || !out) return;
    while (frames > 0) {
        int n = frames < e->ctx.max_block ? frames : e->ctx.max_block;
        render_block(e, e->scratch, n);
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

void pk_peaks(const float *mono, int frames, float *out, int bins) {
    if (!mono || !out || bins < 1) return;
    for (int b = 0; b < bins; b++) {
        long a = (long)frames * b / bins, z = (long)frames * (b + 1) / bins;
        float lo = 0.f, hi = 0.f;
        for (long i = a; i < z; i++) {
            if (mono[i] < lo) lo = mono[i];
            if (mono[i] > hi) hi = mono[i];
        }
        out[2 * b] = lo;
        out[2 * b + 1] = hi;
    }
}
