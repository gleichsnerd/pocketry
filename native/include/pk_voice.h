/* pk_voice.h -- optional helpers for modules that play notes.
 *
 * A module keeps an array of pk_voice next to whatever else it stores per
 * voice (phases, filters ...), using the same index for both. The helpers
 * decide which voice a new note gets and run a simple attack/release
 * envelope. Header-only; include it after pocketry.h.
 */
#ifndef PK_VOICE_H
#define PK_VOICE_H

#include <math.h>
#include <stdint.h>

typedef struct pk_voice {
    int note;     /* the note this voice is playing or last played */
    int gate;     /* 1 while the note is held */
    float vel;    /* 0..1 */
    float env;    /* 0..1; a voice is idle when gate == 0 and env == 0 */
    uint32_t born; /* allocation order, for stealing the oldest */
} pk_voice;

static inline int pk_voice_idle(const pk_voice *v) { return !v->gate && v->env <= 0.f; }

/* Start `note` and return the index of the voice it was given. Preference:
 * a voice already on that note, an idle voice, the quietest released voice,
 * and finally the oldest held voice. `fresh` (may be NULL) is set to 1 when
 * the voice was idle, so the caller can reset its phase without a click. */
static inline int pk_voice_on(pk_voice *v, int n, uint32_t *clock, int note, float vel, int *fresh) {
    int pick = -1, idle = -1, released = -1, oldest = 0;
    for (int i = 0; i < n; i++) {
        if (v[i].note == note && !pk_voice_idle(&v[i])) {
            pick = i;
            break;
        }
        if (pk_voice_idle(&v[i])) {
            if (idle < 0) idle = i;
        } else if (!v[i].gate) {
            if (released < 0 || v[i].env < v[released].env) released = i;
        }
        if (v[i].born < v[oldest].born) oldest = i;
    }
    if (fresh) *fresh = pick < 0 && idle >= 0;
    if (pick < 0) pick = idle >= 0 ? idle : (released >= 0 ? released : oldest);
    v[pick].note = note;
    v[pick].gate = 1;
    v[pick].vel = vel;
    v[pick].born = ++*clock;
    return pick;
}

static inline void pk_voice_off(pk_voice *v, int n, int note) {
    for (int i = 0; i < n; i++)
        if (v[i].note == note) v[i].gate = 0;
}

static inline void pk_voice_all_off(pk_voice *v, int n) {
    for (int i = 0; i < n; i++) v[i].gate = 0;
}

/* Per-sample envelope constants from times in milliseconds. */
static inline float pk_attack_step(float ms, float sample_rate) {
    float frames = ms * 0.001f * sample_rate;
    return frames < 1.f ? 1.f : 1.f / frames;
}
static inline float pk_release_mul(float ms, float sample_rate) { /* -60 dB after `ms` */
    float frames = ms * 0.001f * sample_rate;
    return frames < 1.f ? 0.f : expf(-6.9078f / frames);
}

/* Advance the envelope one sample: straight-line attack, exponential release. */
static inline float pk_voice_env(pk_voice *v, float attack_step, float release_mul) {
    if (v->gate) {
        v->env += attack_step;
        if (v->env > 1.f) v->env = 1.f;
    } else if (v->env > 0.f) {
        v->env *= release_mul;
        if (v->env < 1e-4f) v->env = 0.f;
    }
    return v->env;
}

static inline float pk_note_hz(float note) { return 440.f * powf(2.f, (note - 69.f) / 12.f); }

#endif /* PK_VOICE_H */
