/* race_prism.c -- Prism under ThreadSanitizer: voices shared with worker threads, readouts read
 * from another thread while it plays (as the UI does), and wavetables made off to the side and
 * swapped in between blocks (as the engine's loading flag allows).
 *
 *   cc -std=c11 -O1 -g -fsanitize=thread -Inative/include -Iprismo-engine/include -Iprismo-engine/src \
 *      tools/race_prism.c $(find prismo-engine/src -name '*.c') -o /tmp/race_prism -lm -lpthread \
 *      && /tmp/race_prism
 *
 * Prints "clean" and exits 0 when ThreadSanitizer found nothing (it prints its own report and
 * exits 66 otherwise). Not part of the test run: a sanitizer build of its own. */
#include "../native/src/prism/prism.c" /* the module, over Prismo Engine (linked from its sources) */
#include "pk_threads.h"

#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

static atomic_int g_stop;
static const pk_module_desc *g_d;
static void *g_m;

static void *reader(void *arg) { /* the UI: the readouts the audio thread writes, while it plays (the
                                   * ones a load sets are read on the thread that loads, as in the app) */
    (void)arg;
    static const int what[] = {0, 1, 4, 6, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25,
                               30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41};
    float acc = 0.f;
    while (!atomic_load(&g_stop))
        for (size_t k = 0; k < sizeof(what) / sizeof(what[0]); k++) acc += g_d->readout(g_m, what[k]);
    return (void *)(size_t)(acc != acc);
}

static void event(int type, int note, float value) {
    pk_event ev = {type, note, 0, value};
    g_d->event(g_m, &ev);
}

int main(void) {
    pk_ctx ctx = {48000.f, 256, 120.f, NULL};
    g_d = pk_module_entry(0);
    g_m = g_d->create(&ctx);
    if (!g_m) return 1;
    float limits[4] = {MAGIC_LIMITS, 16.f, 4.f, 3.f}; /* three workers */
    g_d->load_sample(g_m, limits, 4, 48000.f);
    struct { const char *id; float v; } set[] = {
        {"a_unison", 16}, {"b_level", 0.5f}, {"b_unison", 16}, {"c_level", 0.5f}, {"c_unison", 8},
        {"a_warp_mode", 10}, {"a_warp", 0.5f}, {"f2_type", 14}, {"fx1_type", 1}, {"fx2_type", 2},
        {"fx2_place", 1}, {"bus1_send", 0.5f}, {"fx3_type", 13}, {"fx3_place", 3}, {"amp_curve_a", 0.5f},
        {"mod1_source", 4}, {"mod1_dest", 17}, {"mod1_amount", 0.4f}};
    for (size_t k = 0; k < sizeof(set) / sizeof(set[0]); k++)
        for (int i = 0; i < g_d->num_params; i++)
            if (!strcmp(g_d->params[i].id, set[k].id)) g_d->set_param(g_m, i, set[k].v);
    pk_thread ui;
    pk_thread_start(&ui, reader, NULL);
    static float io[2 * 256], table[2 + 2048 * 32];
    table[0] = MAGIC_LATER_A + 1.f, table[1] = 2048.f;
    for (int i = 0; i < 2048 * 32; i++) table[2 + i] = sinf(6.2831853f * (float)(i % 2048) / 2048.f * (1 + i / 2048 % 7));
    for (int round = 0; round < 40; round++) {
        for (int n = 0; n < 8; n++) event(PK_EV_NOTE_ON, 48 + n * 3 + round % 5, 0.8f);
        if (round % 10 == 3) g_d->load_sample(g_m, table, 2 + 2048 * 32, 48000.f); /* B, off to the side */
        for (int b = 0; b < 40; b++) {
            memset(io, 0, sizeof(io));
            g_d->process(g_m, io, 256);
        }
        if (round % 10 == 7) { /* between blocks, as under the loading flag: swap in what's ready */
            float commit[2] = {MAGIC_COMMIT, 0.f};
            g_d->load_sample(g_m, commit, 2, 48000.f);
        }
        for (int n = 0; n < 8; n++) event(PK_EV_NOTE_OFF, 48 + n * 3 + round % 5, 0.f);
    }
    atomic_store(&g_stop, 1);
    pk_thread_join(ui);
    g_d->destroy(g_m);
    puts("clean");
    return 0;
}
