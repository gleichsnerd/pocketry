/* prism.c -- Prism's public API (include/prism.h) over its engine.
 *
 * The engine (prism_engine.c) is a module in the small plugin ABI it was
 * written for (pocketry/pocketry.h): a table of parameters, create, set_param,
 * process, events and load_sample. This file hosts that one module: it keeps
 * each parameter's target, glides continuous ones the way a host would, turns
 * the calls below into events, and packs sound data into the engine's
 * load_sample messages (prism_protocol.h).
 *
 * The engine is built with pk_module_entry renamed to prism__module_entry and
 * PK_EXPORT defined away, so the library exports only the prism_* API.
 */
#include "prism.h"
#include "pocketry.h"
#include "prism_protocol.h"

#include <ctype.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const pk_module_desc *prism__module_entry(int index);
#define ENGINE (*prism__module_entry(0))

#define PRISM_CHUNK 64        /* frames between parameter updates */
#define PRISM_GLIDE_SECONDS 0.02f

struct prism {
    void *eng;
    pk_ctx ctx;
    float *target, *cur;
    unsigned char *moving;
    int any_moving;
    float coef;
    pk_event queue[256];
    int queued;
};

/* ---- lifetime -------------------------------------------------------------- */

prism *prism_new(float sample_rate, int max_block) {
    if (!(sample_rate > 0.f) || max_block < 1) return NULL;
    const int n = ENGINE.num_params;
    prism *p = (prism *)calloc(1, sizeof(prism) + (size_t)n * (2 * sizeof(float) + 1));
    if (!p) return NULL;
    p->target = (float *)(p + 1), p->cur = p->target + n, p->moving = (unsigned char *)(p->cur + n);
    p->ctx.sample_rate = sample_rate;
    p->ctx.max_block = max_block;
    p->ctx.bpm = 120.f;
    p->ctx.host = NULL;
    p->eng = ENGINE.create(&p->ctx);
    if (!p->eng) {
        free(p);
        return NULL;
    }
    p->coef = 1.f - expf(-(float)PRISM_CHUNK / (PRISM_GLIDE_SECONDS * sample_rate));
    prism_defaults(p);
    return p;
}

void prism_free(prism *p) {
    if (!p) return;
    ENGINE.destroy(p->eng);
    free(p);
}

void prism_reset(prism *p) {
    if (!p) return;
    p->queued = 0;
    ENGINE.reset(p->eng);
}

const char *prism_version(void) {
    static char v[24];
    if (!v[0]) snprintf(v, sizeof v, "%d.%d.%d", PRISM_VERSION_MAJOR, PRISM_VERSION_MINOR, PRISM_VERSION_PATCH);
    return v;
}

/* ---- parameters ------------------------------------------------------------ */

/* prism_param and pk_param_info are laid out alike; check it at compile time */
typedef char prism_param_layout_check[(sizeof(prism_param) == sizeof(pk_param_info) &&
                                       offsetof(prism_param, flags) == offsetof(pk_param_info, flags)) ? 1 : -1];

int prism_param_count(void) { return ENGINE.num_params; }

const prism_param *prism_param_info(int index) {
    if (index < 0 || index >= ENGINE.num_params) return NULL;
    return (const prism_param *)&ENGINE.params[index];
}

int prism_param_find(const char *id) {
    if (!id) return -1;
    for (int i = 0; i < ENGINE.num_params; i++)
        if (strcmp(ENGINE.params[i].id, id) == 0) return i;
    return -1;
}

int prism_param_choice(int index, const char *name) {
    const prism_param *in = prism_param_info(index);
    if (!in || !name || !(in->flags & PRISM_PARAM_STEPPED) || !strchr(in->unit, '|')) return -1;
    size_t len = strlen(name);
    int k = 0;
    for (const char *s = in->unit; *s; k++) {
        const char *e = strchr(s, '|');
        size_t n = e ? (size_t)(e - s) : strlen(s);
        if (n == len) {
            size_t i = 0;
            while (i < n && tolower((unsigned char)s[i]) == tolower((unsigned char)name[i])) i++;
            if (i == n) return (int)in->min + k;
        }
        if (!e) break;
        s = e + 1;
    }
    return -1;
}

int prism_set_choice(prism *p, const char *id, const char *choice) {
    int i = prism_param_find(id), v = prism_param_choice(i, choice);
    if (v < 0) return -1;
    prism_set(p, i, (float)v);
    return 0;
}

static float clamp_to(const pk_param_info *in, float v) {
    if (!(v == v)) v = in->def; /* NaN */
    if (v < in->min) v = in->min;
    if (v > in->max) v = in->max;
    if (in->flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) v = floorf(v + 0.5f);
    return v;
}

void prism_set(prism *p, int index, float value) {
    if (!p || index < 0 || index >= ENGINE.num_params) return;
    const pk_param_info *in = &ENGINE.params[index];
    float v = clamp_to(in, value);
    p->target[index] = v;
    if (in->flags & (PK_PARAM_STEPPED | PK_PARAM_TOGGLE)) {
        p->cur[index] = v;
        ENGINE.set_param(p->eng, index, v);
    } else if (p->cur[index] != v) {
        p->moving[index] = 1, p->any_moving = 1;
    }
}

int prism_set_by_id(prism *p, const char *id, float value) {
    int i = prism_param_find(id);
    if (i < 0) return -1;
    prism_set(p, i, value);
    return 0;
}

void prism_set_now(prism *p, int index, float value) {
    if (!p || index < 0 || index >= ENGINE.num_params) return;
    float v = clamp_to(&ENGINE.params[index], value);
    p->target[index] = p->cur[index] = v;
    p->moving[index] = 0;
    ENGINE.set_param(p->eng, index, v);
}

float prism_get(const prism *p, int index) {
    if (!p || index < 0 || index >= ENGINE.num_params) return 0.f;
    return p->target[index];
}

void prism_defaults(prism *p) {
    if (!p) return;
    for (int i = 0; i < ENGINE.num_params; i++) prism_set_now(p, i, ENGINE.params[i].def);
    p->any_moving = 0;
}

/* bring gliding parameters a chunk closer to where they're headed */
static void glide(prism *p) {
    if (!p->any_moving) return;
    int still = 0;
    for (int i = 0; i < ENGINE.num_params; i++) {
        if (!p->moving[i]) continue;
        const pk_param_info *in = &ENGINE.params[i];
        float diff = p->target[i] - p->cur[i];
        if (fabsf(diff) < 1e-4f * (in->max - in->min)) {
            p->cur[i] = p->target[i], p->moving[i] = 0;
        } else {
            p->cur[i] += diff * p->coef;
            still = 1;
        }
        ENGINE.set_param(p->eng, i, p->cur[i]);
    }
    p->any_moving = still;
}

/* ---- playing --------------------------------------------------------------- */

static void send(prism *p, int type, int note, float value) {
    if (!p) return;
    pk_event ev = {type, note, 0, value};
    if (p->queued < (int)(sizeof p->queue / sizeof p->queue[0])) p->queue[p->queued++] = ev;
}

void prism_note_on(prism *p, int note, float velocity) {
    if (note < 0 || note > 127) return;
    send(p, velocity > 0.f ? PK_EV_NOTE_ON : PK_EV_NOTE_OFF, note, velocity > 1.f ? 1.f : velocity);
}
void prism_note_off(prism *p, int note) {
    if (note >= 0 && note <= 127) send(p, PK_EV_NOTE_OFF, note, 0.f);
}
void prism_all_notes_off(prism *p) { send(p, PK_EV_ALL_OFF, 0, 0.f); }
void prism_pitch_bend(prism *p, float semitones) { send(p, PK_EV_BEND, 0, semitones); }
void prism_note_bend(prism *p, int note, float semitones) { send(p, PK_EV_NOTE_BEND, note, semitones); }
void prism_pressure(prism *p, int note, float amount) { send(p, PK_EV_PRESSURE, note, amount); }
void prism_slide(prism *p, int note, float amount) { send(p, PK_EV_SLIDE, note, amount); }
void prism_tune(prism *p, int note, float semitones) { send(p, PK_EV_TUNE, note, semitones); }
void prism_set_polyphony(prism *p, int voices) { send(p, PK_EV_POLYPHONY, 0, (float)(voices < 0 ? 0 : voices)); }
void prism_set_tempo(prism *p, float bpm) {
    if (p && bpm > 0.f) p->ctx.bpm = bpm;
}

static void flush_events(prism *p) {
    for (int i = 0; i < p->queued; i++) ENGINE.event(p->eng, &p->queue[i]);
    p->queued = 0;
}

void prism_render_add(prism *p, float *out, int frames) {
    if (!p || !out) return;
    flush_events(p);
    int step = p->ctx.max_block < PRISM_CHUNK ? p->ctx.max_block : PRISM_CHUNK;
    for (int off = 0; off < frames; off += step) {
        int n = frames - off < step ? frames - off : step;
        glide(p);
        ENGINE.process(p->eng, out + 2 * off, n);
    }
}

void prism_render(prism *p, float *out, int frames) {
    if (!out || frames <= 0) return;
    memset(out, 0, sizeof(float) * 2 * (size_t)frames);
    prism_render_add(p, out, frames);
}

/* ---- sound data ------------------------------------------------------------ */

/* the engine takes data as one float buffer: [message, header..., audio...] */
static int message(prism *p, const float *head, int head_n, const float *audio, size_t audio_n, float rate) {
    if (!p) return -1;
    size_t n = (size_t)head_n + audio_n;
    if (n > 0x7fffffff) return -1;
    float *buf = (float *)malloc(sizeof(float) * (n ? n : 1));
    if (!buf) return -1;
    memcpy(buf, head, sizeof(float) * (size_t)head_n);
    if (audio_n) memcpy(buf + head_n, audio, sizeof(float) * audio_n);
    int r = ENGINE.load_sample(p->eng, buf, (int)n, rate > 0.f ? rate : p->ctx.sample_rate);
    free(buf);
    return r < 0 ? -1 : 0;
}

static const float OSC_MAGIC[PRISM_OSCS] = {MAGIC_A, MAGIC_B, MAGIC_C};

int prism_load_wavetable(prism *p, int osc, const float *frames, int frame_len, int frame_count) {
    if (osc < 0 || osc > 2 || !frames || frame_count < 1 || frame_len < 64 || frame_len > 4096 ||
        (frame_len & (frame_len - 1)))
        return -1;
    const float head[2] = {OSC_MAGIC[osc], (float)frame_len};
    return message(p, head, 2, frames, (size_t)frame_len * (size_t)frame_count, 0.f);
}

int prism_load_sample(prism *p, int osc, const prism_zone *zones, int zone_count, const float *audio, int frames) {
    if (!p || osc < 0 || osc > 2 || zone_count < 0 || zone_count > PRISM_MAX_ZONES || (zone_count && (!zones || !audio)) ||
        frames < 0)
        return -1;
    float head[3 + 8 * PRISM_MAX_ZONES];
    head[0] = MAGIC_SAMPLE, head[1] = (float)osc, head[2] = (float)zone_count;
    for (int k = 0; k < zone_count; k++) {
        const prism_zone *z = &zones[k];
        float *r = head + 3 + 8 * k;
        r[0] = z->root, r[1] = z->key_lo, r[2] = z->key_hi, r[3] = z->vel_lo, r[4] = z->vel_hi;
        r[5] = (float)z->start, r[6] = (float)z->length, r[7] = z->sample_rate;
    }
    return message(p, head, 3 + 8 * zone_count, audio, zone_count ? (size_t)frames : 0, 0.f);
}

int prism_load_sample_side(prism *p, int osc, const float *side, int frames) {
    if (osc < 0 || osc > 2 || (frames > 0 && !side)) return -1;
    const float head[2] = {MAGIC_SIDE, (float)osc};
    return message(p, head, 2, side, frames > 0 ? (size_t)frames : 0, 0.f);
}

int prism_load_sample_simple(prism *p, int osc, const float *audio, int frames, int channels, float sample_rate,
                             float root) {
    if (!audio || frames < 2 || (channels != 1 && channels != 2)) return -1;
    prism_zone z = {root, 0.f, 127.f, 0.f, 1.f, 0, frames, sample_rate};
    if (channels == 1) return prism_load_sample(p, osc, &z, 1, audio, frames);
    float *mid = (float *)malloc(sizeof(float) * 2 * (size_t)frames);
    if (!mid) return -1;
    float *side = mid + frames;
    for (int i = 0; i < frames; i++) {
        float l = audio[2 * i], r = audio[2 * i + 1];
        mid[i] = 0.5f * (l + r), side[i] = 0.5f * (l - r);
    }
    int res = prism_load_sample(p, osc, &z, 1, mid, frames);
    if (res == 0) res = prism_load_sample_side(p, osc, side, frames);
    free(mid);
    return res;
}

int prism_load_noise(prism *p, const float *audio, int frames, float sample_rate) {
    if (frames < 0 || (frames > 0 && !audio)) return -1;
    const float head[2] = {MAGIC_NOISE, sample_rate};
    return message(p, head, 2, audio, (size_t)frames, sample_rate);
}

int prism_load_noise_side(prism *p, const float *side, int frames) {
    if (frames < 0 || (frames > 0 && !side)) return -1;
    const float head[2] = {MAGIC_NOISE_SIDE, 0.f};
    return message(p, head, 2, side, (size_t)frames, 0.f);
}

int prism_draw_lfo(prism *p, int lfo, const float *points, int count) {
    if (lfo < 0 || lfo >= PRISM_LFOS || !points || count < 1) return -1;
    const float head[2] = {MAGIC_LFO, (float)lfo};
    return message(p, head, 2, points, (size_t)count, 0.f);
}

int prism_load_impulse(prism *p, int slot, const float *audio, int frames, int channels, float sample_rate) {
    if (slot < 0 || slot >= PRISM_FX_SLOTS) return -1;
    if (!audio || frames <= 0) {
        const float head[4] = {MAGIC_IR, (float)slot, 0.f, 0.f};
        return message(p, head, 4, NULL, 0, 0.f);
    }
    if (channels != 1 && channels != 2) return -1;
    const float head[4] = {MAGIC_IR, (float)slot, (float)channels, sample_rate};
    return message(p, head, 4, audio, (size_t)frames * (size_t)channels, sample_rate);
}

int prism_set_limits(prism *p, int max_unison, float max_impulse_seconds, int worker_threads) {
    const float head[4] = {MAGIC_LIMITS, (float)max_unison, max_impulse_seconds, (float)worker_threads};
    return message(p, head, 4, NULL, 0, 0.f);
}

/* ---- looking in ------------------------------------------------------------ */

float prism_readout(const prism *p, int what) {
    if (!p) return 0.f;
    return ENGINE.readout ? ENGINE.readout(p->eng, what) : 0.f;
}
