/* host.c -- a tiny single-threaded host for Pocketry modules in WebAssembly.
 *
 * One instrument, then up to FX_MAX effects, then a soft limiter. Parameters
 * glide the way the real engine's do (stepped and toggle values jump).
 * JavaScript calls these from an AudioWorklet. */
#include "pocketry.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define EXPORT(name) __attribute__((export_name(#name)))
#define CHUNK 64
#define FX_MAX 3
#define MAX_SLOTS 16
#define MIX_MAX 4 /* the tracker page: instruments played side by side, each with a level */

/* entries.h lists each library: ENTRY(name) for a C library compiled with
 * pk_module_entry renamed to pk_entry_<name>, ENTRY_RAW(symbol) for one
 * linked as it is (the Rust CHIMERA library keeps pk_module_entry). */
#define ENTRY(n) extern const pk_module_desc *pk_entry_##n(int);
#define ENTRY_RAW(f) extern const pk_module_desc *f(int);
#include "entries.h"
#undef ENTRY
#undef ENTRY_RAW
typedef const pk_module_desc *(*entry_fn)(int);
static const entry_fn ENTRIES[] = {
#define ENTRY(n) pk_entry_##n,
#define ENTRY_RAW(f) f,
#include "entries.h"
#undef ENTRY
#undef ENTRY_RAW
};

static const pk_module_desc *mods[96];
static int nmods = 0;
static const char *SKIP[] = {"tape", "amp", "master_out", "click", "limiter", "input", 0};

static void scan(void) {
    if (nmods) return;
    for (size_t e = 0; e < sizeof(ENTRIES) / sizeof(ENTRIES[0]); e++)
        for (int i = 0;; i++) {
            const pk_module_desc *d = ENTRIES[e](i);
            if (!d) break;
            int skip = 0;
            for (int k = 0; SKIP[k]; k++)
                if (!strcmp(SKIP[k], d->id)) skip = 1;
            if (!skip && nmods < 96) mods[nmods++] = d;
        }
}

typedef struct {
    const pk_module_desc *d;
    void *self;
    float cur[64], target[64];
} slot;
static slot slots[MAX_SLOTS];
static int ok(int h) { return h >= 0 && h < MAX_SLOTS && slots[h].d; }
static pk_ctx ctx = {48000.f, CHUNK, 120.f};
static float coef = 0.f;
static int inst = -1, chain[FX_MAX] = {-1, -1, -1};
static float out[2 * 4096];
static float gain = 0.8f, gain_now = 0.8f, env = 0.f;
static float *voice = 0; /* a sound looped into the instrument's input: the vocoder's voice */
static int voice_n = 0, voice_at = 0;
static int mix[MIX_MAX] = {-1, -1, -1, -1};
static float mix_level[MIX_MAX] = {1.f, 1.f, 1.f, 1.f}, mix_peak[MIX_MAX];

EXPORT(setup) void setup(float sr) {
    scan();
    ctx.sample_rate = sr;
    coef = 1.f - expf(-(float)CHUNK / (0.012f * sr)); /* about 12 ms */
}
#ifdef PK_CHIMERA
void pk_chimera_set_divider(int d);
/* CHIMERA's airway at host/d (1 full, 2 half, 3 third) for modules made after: a browser can't
 * flush denormals and a phone is slow, so the pages ask for half */
EXPORT(chimera_rate) void chimera_rate(int d) { pk_chimera_set_divider(d); }
#endif
EXPORT(n_modules) int n_modules(void) { scan(); return nmods; }
EXPORT(mod_id) const char *mod_id(int i) { return mods[i]->id; }
EXPORT(mod_name) const char *mod_name(int i) { return mods[i]->name; }
EXPORT(mod_kind) int mod_kind(int i) { return mods[i]->kind; }
EXPORT(mod_np) int mod_np(int i) { return mods[i]->num_params; }
EXPORT(mod_loads) int mod_loads(int i) { return mods[i]->load_sample != 0; }
EXPORT(p_id) const char *p_id(int i, int p) { return mods[i]->params[p].id; }
EXPORT(p_label) const char *p_label(int i, int p) { return mods[i]->params[p].label; }
EXPORT(p_unit) const char *p_unit(int i, int p) { return mods[i]->params[p].unit; }
EXPORT(p_min) float p_min(int i, int p) { return mods[i]->params[p].min; }
EXPORT(p_max) float p_max(int i, int p) { return mods[i]->params[p].max; }
EXPORT(p_def) float p_def(int i, int p) { return mods[i]->params[p].def; }
EXPORT(p_flags) int p_flags(int i, int p) { return mods[i]->params[p].flags; }

EXPORT(make) int make(int i) {
    for (int h = 0; h < MAX_SLOTS; h++)
        if (!slots[h].d) {
            slot *s = &slots[h];
            s->d = mods[i];
            s->self = s->d->create(&ctx);
            if (!s->self) {
                s->d = 0;
                return -1;
            }
            for (int p = 0; p < s->d->num_params && p < 64; p++) {
                s->cur[p] = s->target[p] = s->d->params[p].def;
                s->d->set_param(s->self, p, s->cur[p]);
            }
            if (s->d->reset) s->d->reset(s->self);
            return h;
        }
    return -1;
}
EXPORT(unmake) void unmake(int h) {
    if (h < 0 || h >= MAX_SLOTS || !slots[h].d) return;
    if (inst == h) inst = -1;
    for (int k = 0; k < FX_MAX; k++)
        if (chain[k] == h) chain[k] = -1;
    for (int k = 0; k < MIX_MAX; k++)
        if (mix[k] == h) mix[k] = -1;
    slots[h].d->destroy(slots[h].self);
    slots[h].d = 0;
}
EXPORT(set_inst) void set_inst(int h) { inst = ok(h) ? h : -1; }
/* Mix slot k (0..3) plays instrument h (-1: none) at `level`, beside the instrument. */
EXPORT(set_mix) void set_mix(int k, int h, float level) {
    if (k < 0 || k >= MIX_MAX) return;
    mix[k] = ok(h) ? h : -1;
    mix_level[k] = level < 0.f ? 0.f : level;
}
EXPORT(mix_peak_of) float mix_peak_of(int k) { return k >= 0 && k < MIX_MAX ? mix_peak[k] : 0.f; }
EXPORT(set_fx) void set_fx(int k, int h) {
    if (k >= 0 && k < FX_MAX) chain[k] = ok(h) ? h : -1;
}
EXPORT(set) void set(int h, int p, float v) {
    if (!ok(h)) return;
    slot *s = &slots[h];
    if (!s->d || p < 0 || p >= s->d->num_params) return;
    const pk_param_info *pi = &s->d->params[p];
    v = v < pi->min ? pi->min : v > pi->max ? pi->max : v;
    s->target[p] = v;
    if (pi->flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) {
        s->cur[p] = v;
        s->d->set_param(s->self, p, v);
    }
}
/* Set a parameter at once, without the glide (a step's own sound in the tracker). */
EXPORT(set_now) void set_now(int h, int p, float v) {
    if (!ok(h)) return;
    slot *s = &slots[h];
    if (p < 0 || p >= s->d->num_params || p >= 64) return;
    const pk_param_info *pi = &s->d->params[p];
    v = v < pi->min ? pi->min : v > pi->max ? pi->max : v;
    s->target[p] = s->cur[p] = v;
    s->d->set_param(s->self, p, v);
}
EXPORT(event) void event(int h, int type, int note, float value) {
    if (!ok(h)) return;
    slot *s = &slots[h];
    if (!s->d || !s->d->event) return;
    pk_event ev = {type, note, 0, value};
    s->d->event(s->self, &ev);
}
EXPORT(readout) float readout(int h, int what) {
    if (!ok(h)) return 0.f;
    slot *s = &slots[h];
    return s->d && s->d->readout ? s->d->readout(s->self, what) : 0.f;
}
EXPORT(buffer) float *buffer(int n) {
    static float *b = 0;
    static int cap = 0;
    if (n > cap) {
        free(b);
        b = (float *)malloc(sizeof(float) * (size_t)n);
        cap = n;
    }
    return b;
}
EXPORT(load) int load(int h, int frames) {
    if (!ok(h)) return -1;
    slot *s = &slots[h];
    if (!s->d || !s->d->load_sample) return -1;
    return s->d->load_sample(s->self, buffer(0), frames, ctx.sample_rate);
}
/* Loop the buffer's first `frames` samples into the instrument (0: stop). */
EXPORT(set_voice) void set_voice(int frames) {
    free(voice);
    voice = 0;
    voice_n = voice_at = 0;
    if (frames <= 0) return;
    voice = (float *)malloc(sizeof(float) * (size_t)frames);
    if (!voice) return;
    memcpy(voice, buffer(0), sizeof(float) * (size_t)frames);
    voice_n = frames;
}
EXPORT(set_bpm) void set_bpm(float bpm) { ctx.bpm = bpm; }
EXPORT(set_gain) void set_gain(float g) { gain = g; }
EXPORT(out_ptr) float *out_ptr(void) { return out; }
EXPORT(level) float level(void) { return env; }

static void glide(slot *s) {
    for (int p = 0; p < s->d->num_params && p < 64; p++) {
        float d = s->target[p] - s->cur[p];
        if (d == 0.f) continue;
        const pk_param_info *pi = &s->d->params[p];
        if (fabsf(d) < 1e-4f * (pi->max - pi->min)) s->cur[p] = s->target[p];
        else s->cur[p] += d * coef;
        s->d->set_param(s->self, p, s->cur[p]);
    }
}

/* Render `frames` (<= 4096) into out[], interleaved stereo. */
EXPORT(render) void render(int frames) {
    if (frames > 4096) frames = 4096;
    for (int off = 0; off < frames; off += CHUNK) {
        int n = frames - off < CHUNK ? frames - off : CHUNK;
        float *io = out + 2 * off;
        memset(io, 0, sizeof(float) * 2 * (size_t)n);
        if (voice_n)
            for (int i = 0; i < n; i++) {
                io[2 * i] = io[2 * i + 1] = voice[voice_at];
                voice_at = (voice_at + 1) % voice_n;
            }
        if (inst >= 0 && slots[inst].d) {
            glide(&slots[inst]);
            slots[inst].d->process(slots[inst].self, io, n);
        }
        for (int k = 0; k < MIX_MAX; k++) { /* each its own buffer, then summed at its level */
            int h = mix[k];
            if (h < 0 || !slots[h].d) continue;
            float tmp[2 * CHUNK];
            memset(tmp, 0, sizeof(float) * 2 * (size_t)n);
            glide(&slots[h]);
            slots[h].d->process(slots[h].self, tmp, n);
            float pk = mix_peak[k] * 0.995f;
            for (int i = 0; i < 2 * n; i++) {
                float y = tmp[i] * mix_level[k];
                io[i] += y;
                if (fabsf(y) > pk) pk = fabsf(y);
            }
            mix_peak[k] = pk;
        }
        for (int k = 0; k < FX_MAX; k++) {
            int h = chain[k];
            if (h < 0 || !slots[h].d) continue;
            glide(&slots[h]);
            slots[h].d->process(slots[h].self, io, n);
        }
        for (int i = 0; i < 2 * n; i++) {
            gain_now += (gain - gain_now) * 0.001f;
            float x = io[i] * gain_now;
            float a = fabsf(x);
            env = a > env ? a : env * 0.99995f;
            io[i] = a <= 0.6f ? x : copysignf(0.6f + 0.4f * tanhf((a - 0.6f) / 0.4f), x); /* a soft knee to full scale */
            if (!isfinite(io[i])) io[i] = 0.f;
        }
    }
}
