/* test_prism.c -- the public API, end to end. Run by `make test` or ctest. */
#include "prism.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures = 0, checks = 0;
#define CHECK(cond)                                                              \
    do {                                                                         \
        checks++;                                                                \
        if (!(cond)) failures++, fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } while (0)

#define RATE 48000.f
#define BLOCK 256

static double rms(const float *x, int frames) {
    double s = 0;
    for (int i = 0; i < 2 * frames; i++) s += (double)x[i] * x[i];
    return sqrt(s / (2.0 * frames));
}
static int finite_all(const float *x, int frames) {
    for (int i = 0; i < 2 * frames; i++)
        if (!isfinite(x[i])) return 0;
    return 1;
}
/* render `frames` frames, in blocks, into a fresh buffer the caller frees */
static float *play(prism *p, int frames) {
    float *out = (float *)calloc((size_t)frames * 2, sizeof(float));
    for (int at = 0; at < frames; at += BLOCK) prism_render(p, out + 2 * at, frames - at < BLOCK ? frames - at : BLOCK);
    return out;
}

static void test_lifetime_and_params(void) {
    CHECK(prism_new(0.f, 512) == NULL);
    CHECK(prism_new(RATE, 0) == NULL);
    prism *p = prism_new(RATE, 512);
    CHECK(p != NULL);
    CHECK(strcmp(prism_version(), "1.0.0") == 0);

    int n = prism_param_count();
    CHECK(n > 800);
    CHECK(prism_param_info(-1) == NULL && prism_param_info(n) == NULL);
    for (int i = 0; i < n; i++) {
        const prism_param *in = prism_param_info(i);
        CHECK(in && in->id && in->label && in->unit);
        CHECK(in->min <= in->def && in->def <= in->max);
        CHECK(prism_param_find(in->id) == i); /* ids are unique */
        CHECK(prism_get(p, i) == in->def);
    }
    CHECK(prism_param_find("no_such_thing") == -1);

    int cut = prism_param_find("f1_cutoff");
    prism_set(p, cut, 1e9f);
    CHECK(prism_get(p, cut) == prism_param_info(cut)->max);   /* clamped */
    prism_set(p, cut, NAN);
    CHECK(prism_get(p, cut) == prism_param_info(cut)->def);   /* NaN is refused */
    CHECK(prism_set_by_id(p, "f1_reso", 0.5f) == 0 && prism_get(p, prism_param_find("f1_reso")) == 0.5f);
    CHECK(prism_set_by_id(p, "nope", 1.f) == -1);

    int ty = prism_param_find("f1_type");
    CHECK(prism_param_choice(ty, "LADDER") == 14);
    CHECK(prism_param_choice(ty, "ladder") == 14);
    CHECK(prism_param_choice(ty, "LADDE") == -1);
    CHECK(prism_param_choice(cut, "LADDER") == -1);           /* not a choice */
    CHECK(prism_set_choice(p, "fx1_type", "HALL") == 0 && prism_get(p, prism_param_find("fx1_type")) == 15.f);
    prism_set(p, prism_param_find("a_unison"), 3.4f);
    CHECK(prism_get(p, prism_param_find("a_unison")) == 3.f);  /* stepped: whole steps */

    prism_defaults(p);
    CHECK(prism_get(p, cut) == prism_param_info(cut)->def);
    prism_free(p);
    prism_free(NULL); /* harmless */
}

static void test_playing(void) {
    prism *p = prism_new(RATE, 512);
    float *quiet = play(p, 4800);
    CHECK(rms(quiet, 4800) == 0.0); /* nothing played, nothing heard */
    free(quiet);

    prism_note_on(p, 60, 0.9f);
    float *on = play(p, 24000);
    CHECK(finite_all(on, 24000));
    CHECK(rms(on + 2 * 12000, 12000) > 0.01);
    free(on);

    prism_note_off(p, 60);
    float *off = play(p, 96000);
    CHECK(rms(off + 2 * 72000, 24000) < 1e-4); /* the release ends */
    free(off);

    /* render_add adds; render replaces */
    prism_note_on(p, 64, 1.f);
    float buf[2 * BLOCK];
    for (int i = 0; i < 2 * BLOCK; i++) buf[i] = 1.f;
    prism_render(p, buf, BLOCK);
    int replaced = 0;
    for (int i = 0; i < 2 * BLOCK; i++) replaced |= buf[i] != 1.f;
    CHECK(replaced);
    prism_all_notes_off(p);
    prism_reset(p);
    float *after = play(p, 4800);
    CHECK(rms(after, 4800) < 1e-6);
    free(after);
    prism_free(p);
}

static void test_glide(void) {
    /* a continuous parameter glides, so a jump in LEVEL doesn't click */
    prism *p = prism_new(RATE, 512);
    prism_set_now(p, prism_param_find("level"), 0.f);
    prism_note_on(p, 57, 1.f);
    float *a = play(p, 9600);
    prism_set(p, prism_param_find("level"), 1.f);
    float b[2 * 64];
    prism_render(p, b, 64);
    float *c = play(p, 9600);
    CHECK(rms(a + 2 * 4800, 4800) < 1e-6);
    CHECK(rms(b, 64) < rms(c + 2 * 4800, 4800) * 0.5); /* the first chunk is still on its way up */
    free(a), free(c);
    prism_free(p);
}

static void test_data(void) {
    prism *p = prism_new(RATE, 512);
    /* a two-frame wavetable: a sine and a square */
    float table[2 * 2048];
    for (int i = 0; i < 2048; i++) {
        table[i] = sinf(6.2831853f * (float)i / 2048.f);
        table[2048 + i] = i < 1024 ? 0.8f : -0.8f;
    }
    CHECK(prism_load_wavetable(p, PRISM_OSC_A, table, 2048, 2) == 0);
    CHECK(prism_readout(p, PRISM_READ_A_FRAMES) == 2.f);
    CHECK(prism_load_wavetable(p, PRISM_OSC_A, table, 1000, 2) == -1); /* not a power of two */
    CHECK(prism_load_wavetable(p, 3, table, 2048, 1) == -1);

    /* a one-second sample, played across the keys */
    int n = 48000;
    float *smp = (float *)malloc(sizeof(float) * (size_t)n * 2);
    for (int i = 0; i < n; i++) smp[2 * i] = smp[2 * i + 1] = 0.5f * sinf(6.2831853f * 220.f * (float)i / RATE);
    CHECK(prism_load_sample_simple(p, PRISM_OSC_B, smp, n, 2, RATE, 57.f) == 0);
    CHECK(prism_load_sample_simple(p, PRISM_OSC_B, smp, n, 1, RATE, 57.f) == 0);
    prism_zone z = {57.f, 0.f, 127.f, 0.f, 1.f, 0, n + 1, RATE}; /* runs past the audio */
    CHECK(prism_load_sample(p, PRISM_OSC_B, &z, 1, smp, n) == -1);
    prism_set_choice(p, "b_type", "SAMPLE");
    prism_set_by_id(p, "b_level", 0.8f);
    prism_set_by_id(p, "a_level", 0.f);
    prism_note_on(p, 57, 1.f);
    float *out = play(p, 9600);
    CHECK(rms(out + 2 * 4800, 4800) > 0.01);
    free(out);

    CHECK(prism_load_noise(p, smp, n, RATE) == 0);
    float pts[4] = {0.f, 1.f, 0.2f, -1.f};
    CHECK(prism_draw_lfo(p, 3, pts, 4) == 0);
    CHECK(prism_draw_lfo(p, 10, pts, 4) == -1);
    CHECK(prism_load_impulse(p, 2, smp, 4800, 2, RATE) == 0);
    CHECK(prism_load_impulse(p, 2, NULL, 0, 0, 0.f) == 0);
    CHECK(prism_load_impulse(p, 12, smp, 4800, 2, RATE) == -1);
    CHECK(prism_set_limits(p, 8, 2.f, 0) == 0);
    free(smp);
    prism_free(p);
}

static void test_every_effect(void) {
    /* each effect in slot 1, fully wet, on a held note: no NaN, no runaway */
    int ty = prism_param_find("fx1_type");
    const prism_param *in = prism_param_info(ty);
    for (int t = (int)in->min + 1; t <= (int)in->max; t++) {
        prism *p = prism_new(RATE, 512);
        prism_set_now(p, ty, (float)t);
        prism_set_now(p, prism_param_find("fx1_mix"), 1.f);
        prism_note_on(p, 48, 1.f);
        float *out = play(p, 24000);
        CHECK(finite_all(out, 24000));
        float peak = 0.f;
        for (int i = 0; i < 2 * 24000; i++) peak = fmaxf(peak, fabsf(out[i]));
        CHECK(peak < 8.f);
        free(out);
        prism_free(p);
    }
}

int main(void) {
    test_lifetime_and_params();
    test_playing();
    test_glide();
    test_data();
    test_every_effect();
    printf("%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
}
