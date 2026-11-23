/* pk_poly.h -- the plumbing a simple polyphonic engine repeats: eight
 * voices, the shared envelope, GLIDE and pitch bend. An engine keeps a
 * pk_poly, hands it its events with pk_poly_event (which says which voice
 * a new note got, so the engine can set that voice up), and in process
 * walks the voices with pk_poly_note (the pitch to play) and
 * pk_voice_adsr (the level).
 *
 * The engines that use it list PK_POLY_PARAMS last: LEVEL, the four
 * envelope controls and GLIDE, in that order.
 */
#ifndef PK_POLY_H
#define PK_POLY_H

#include "pk_voice.h"

#include <stdlib.h>
#include <string.h>

#define PK_POLY_VOICES 8

#define PK_POLY_PARAMS(a, d, s, r)                                             \
    {"level", "LEVEL", "", 0.f, 1.f, 0.7f, 0},                                 \
    PK_ENV_PARAMS(a, d, s, r),                                                 \
    PK_GLIDE_PARAM
#define PK_POLY_COUNT 6 /* how many controls PK_POLY_PARAMS adds */

typedef struct pk_poly {
    pk_voice v[PK_POLY_VOICES];
    pk_glide glide[PK_POLY_VOICES];
    uint32_t clock;
    float bend, last_note, sr;
} pk_poly;

static inline void pk_poly_init(pk_poly *p, float sr) {
    memset(p, 0, sizeof(*p));
    p->sr = sr;
    p->last_note = -1.f;
}

static inline void pk_poly_reset(pk_poly *p) { pk_poly_init(p, p->sr); }

/* Returns the voice a note-on was given (`fresh` set when it had been
 * silent), or -1 for other events. `glide_ms` is the GLIDE control. */
static inline int pk_poly_event(pk_poly *p, const pk_event *ev, float glide_ms, int *fresh) {
    int i;
    switch (ev->type) {
    case PK_EV_NOTE_ON:
        i = pk_voice_on(p->v, PK_POLY_VOICES, &p->clock, ev->note, ev->value, fresh);
        pk_glide_start(&p->glide[i], p->last_note, ev->note, glide_ms);
        p->last_note = (float)ev->note;
        return i;
    case PK_EV_NOTE_OFF: pk_voice_off(p->v, PK_POLY_VOICES, ev->note); break;
    case PK_EV_ALL_OFF: pk_voice_all_off(p->v, PK_POLY_VOICES); break;
    case PK_EV_BEND: p->bend = ev->value; break;
    default: break;
    }
    return -1;
}

/* The note a voice plays this call, glide and bend included. */
static inline float pk_poly_note(pk_poly *p, int i, float glide_ms, int frames) {
    return pk_glide_step(&p->glide[i], p->v[i].note, glide_ms, frames, p->sr) + p->bend;
}

/* The rest of a module, for an engine type T with: a struct T holding
 * `float sr, p[T_COUNT]; pk_poly poly;`, an enum ending in T_COUNT with
 * PK_POLY_PARAMS last, the table T_params, and the functions
 * T_init(T *) (clear its own state), T_start(T *, voice, fresh) (a note
 * began) and T_process. Gives pk_module_entry. */
#define PK_POLY_MODULE(T, ID, LABEL)                                                                     \
    static void *T##_create(const pk_ctx *ctx) {                                                         \
        T *m = (T *)calloc(1, sizeof(T));                                                                \
        if (!m) return NULL;                                                                             \
        m->sr = ctx->sample_rate;                                                                        \
        m->ctx = ctx;                                                                                    \
        for (int i = 0; i < T##_COUNT; i++) m->p[i] = T##_params[i].def;                                 \
        pk_poly_init(&m->poly, m->sr);                                                                   \
        T##_init(m);                                                                                     \
        return m;                                                                                        \
    }                                                                                                    \
    static void T##_destroy(void *self) { free(self); }                                                  \
    static void T##_reset(void *self) {                                                                  \
        T *m = (T *)self;                                                                                \
        pk_poly_reset(&m->poly);                                                                         \
        T##_init(m);                                                                                     \
    }                                                                                                    \
    static void T##_set_param(void *self, int i, float v) {                                              \
        if (i >= 0 && i < T##_COUNT) ((T *)self)->p[i] = v;                                              \
    }                                                                                                    \
    static void T##_event(void *self, const pk_event *ev) {                                              \
        T *m = (T *)self;                                                                                \
        int fresh = 0;                                                                                   \
        int i = pk_poly_event(&m->poly, ev, m->p[T##_COUNT - 1], &fresh);                                \
        if (i >= 0) T##_start(m, i, fresh);                                                              \
    }                                                                                                    \
    static const pk_module_desc T##_desc = {PK_ABI_VERSION, ID, LABEL, PK_SOURCE, T##_COUNT, T##_params, \
                                            T##_create, T##_destroy, T##_reset, T##_set_param,           \
                                            T##_process, NULL, NULL, T##_event};                         \
    const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &T##_desc : NULL; }

/* In process: the envelope constants, LEVEL and GLIDE of a PK_POLY engine. */
#define PK_POLY_ENV(T, m, env)                                                                           \
    pk_adsr env;                                                                                         \
    pk_adsr_set(&env, (m)->p[T##_COUNT - 5], (m)->p[T##_COUNT - 4], (m)->p[T##_COUNT - 3],               \
                (m)->p[T##_COUNT - 2], (m)->sr)
#define PK_POLY_LEVEL(T, m) ((m)->p[T##_COUNT - 6])
#define PK_POLY_GLIDE(T, m) ((m)->p[T##_COUNT - 1])

#endif
