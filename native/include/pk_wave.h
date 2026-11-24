/* pk_wave.h -- pieces for waveguide instruments: what a real pipe, reed,
 * lip or string does, as delay lines and small filters. Header-only, for
 * the wind engines (shawm, pipes, brass, carnyx) and your own.
 *
 *   pk_wline      a fractional delay line (the bore)
 *   pk_reed       a reed's opening against the pressure across it
 *   pk_lip        lips as a tuned two-pole resonance (brass)
 *   pk_onepole    a one-pole lowpass (the bore's losses)
 *   pk_dcblock    removes the steady push of the breath
 *   pk_drift      a player's unsteadiness: slow random wander plus a
 *                 vibrato that grows in after the attack
 */
#ifndef PK_WAVE_H
#define PK_WAVE_H

#include "pk_dsp.h"

#include <string.h>

#define PK_WLINE 4096 /* longest bore: about 12 Hz at 48 kHz */

typedef struct {
    float b[PK_WLINE];
    int w;
} pk_wline;

static inline void pk_wline_clear(pk_wline *l) { memset(l, 0, sizeof(*l)); }
/* what went in `d` samples ago (fractional, at least 1) */
static inline float pk_wline_out(const pk_wline *l, float d) {
    d = clampf(d, 1.f, (float)PK_WLINE - 3.f);
    float rp = (float)l->w - d;
    if (rp < 0.f) rp += PK_WLINE;
    int i0 = (int)rp;
    float fr = rp - (float)i0;
    return l->b[i0 & (PK_WLINE - 1)] * (1.f - fr) + l->b[(i0 + 1) & (PK_WLINE - 1)] * fr;
}
static inline void pk_wline_in(pk_wline *l, float x) {
    l->b[l->w] = x;
    l->w = (l->w + 1) & (PK_WLINE - 1);
}

/* a reed's reflection: open (1) at rest, shutting as the pressure across it
 * grows. `offset` and `slope` are the reed's stiffness (STK's reed table). */
static inline float pk_reed(float diff, float offset, float slope) {
    return clampf(offset + slope * diff, -1.f, 1.f);
}

typedef struct {
    float y;
} pk_onepole;
static inline float pk_onepole_run(pk_onepole *f, float x, float k) { /* k 0..1: higher is brighter */
    f->y += (x - f->y) * k;
    return f->y + TINY;
}

typedef struct {
    float x1, y1;
} pk_dcblock;
static inline float pk_dcblock_run(pk_dcblock *d, float x) {
    float y = x - d->x1 + 0.995f * d->y1;
    d->x1 = x;
    d->y1 = y + TINY;
    return y;
}

/* lips: a resonance at `hz` the pressure drives (STK Brass's lip filter) */
typedef struct {
    float x1, x2, y1, y2;
} pk_lip;
static inline float pk_lip_run(pk_lip *l, float x, float hz, float r, float sr) {
    float a1 = -2.f * r * cosf(2.f * (float)M_PI * hz / sr), a2 = r * r;
    float g = 0.5f - 0.5f * a2; /* unity-ish gain at the peak */
    float y = g * (x - l->x2) - a1 * l->y1 - a2 * l->y2;
    l->x2 = l->x1;
    l->x1 = x;
    l->y2 = l->y1;
    l->y1 = y + TINY;
    return y;
}

/* a player: slow random wander in pitch and pressure, and a vibrato that
 * grows in over the first half second of a note. Step once per sample. */
typedef struct {
    float wander, target, ph, age;
    int count;
    uint32_t rng;
} pk_drift;
static inline void pk_drift_start(pk_drift *d, uint32_t seed) {
    d->age = 0.f;
    if (!d->rng) d->rng = seed | 1u;
}
/* returns a pitch offset in semitones; `amount` 0..1 scales the wander,
 * `vib` the vibrato depth (semitones) at `rate` Hz */
static inline float pk_drift_step(pk_drift *d, float sr, float amount, float vib, float rate) {
    if (--d->count <= 0) {
        d->target = pk_noise(&d->rng);
        d->count = (int)(sr * (0.18f + 0.2f * (0.5f + 0.5f * pk_noise(&d->rng))));
    }
    d->wander += (d->target - d->wander) * (4.f / sr);
    d->ph += rate / sr;
    d->ph -= floorf(d->ph);
    d->age += 1.f / sr;
    float grow = d->age < 0.25f ? 0.f : fminf(1.f, (d->age - 0.25f) * 2.f);
    return amount * 0.06f * d->wander + vib * grow * sinf(2.f * (float)M_PI * d->ph);
}

#endif
