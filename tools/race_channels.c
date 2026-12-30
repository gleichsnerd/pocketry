/* race_channels.c -- the engine rendering its channels on several threads (pk_engine_set_threads)
 * under ThreadSanitizer, with notes, controls and the number of threads changing meanwhile, and long
 * sounds read from disk into a pool too small for them.
 *
 *   cc -std=gnu11 -O1 -g -fsanitize=thread -Inative/include tools/race_channels.c native/src/host/engine.c \
 *      -Dpk_module_entry=osc_entry native/src/instruments/osc.c -o /tmp/race_channels -lm -lpthread
 *   TSAN_OPTIONS="halt_on_error=1" /tmp/race_channels     (prints "no races" and exits 0 when there are none)
 *
 * Not part of the test run: a sanitizer build of its own. */
#include "pocketry.h"

#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

const pk_module_desc *osc_entry(int index);

static atomic_int stop;

/* a module that does nothing but read a long sound, each one somewhere else in it */
#define LONG (120 * 16384)
typedef struct { const pk_ctx *ctx; int at; } reader;
static int sound, readers;
static void *reader_create(const pk_ctx *ctx) {
    reader *r = (reader *)calloc(1, sizeof(*r));
    r->ctx = ctx, r->at = readers++ * 19 * 16384;
    return r;
}
static void reader_set(void *self, int i, float v) { (void)self, (void)i, (void)v; }
static void reader_reset(void *self) { (void)self; }
static void reader_process(void *self, float *io, int frames) {
    reader *r = (reader *)self;
    pk_reader in = {sound, -1, 0};
    pk_reader_begin(&in);
    for (int i = 0; i < frames; i++, r->at = (r->at + 4) % LONG) io[2 * i] += .1f * pk_reader_at(&in, r->ctx, r->at);
}
static const pk_module_desc reader_desc = {PK_ABI_VERSION, "reader", "Reader", PK_SOURCE, 0, 0, reader_create, free, reader_reset, reader_set, reader_process, 0, 0, 0};
static void *load(void *arg) { /* what the app's loader does */
    while (!atomic_load(&stop)) {
        pk_engine_stream_service((pk_engine *)arg, 8);
        struct timespec ts = {0, 100000};
        nanosleep(&ts, 0);
    }
    return 0;
}

static void *fiddle(void *arg) {
    pk_engine *e = (pk_engine *)arg;
    for (int k = 0; !atomic_load(&stop); k++) {
        pk_event on = {PK_EV_NOTE_ON, 40 + k % 40, 0, .6f}, off = {PK_EV_ALL_OFF, 0, 0, 0.f};
        pk_engine_send_event(e, k % 6, &on, 0);
        pk_engine_set_param(e, k % 6, k % 5, .3f);
        if (k % 50 == 0) pk_engine_set_threads(e, k / 50 % 4);
        if (k % 9 == 0) pk_engine_send_event(e, k % 6, &off, 0);
        struct timespec ts = {0, 200000};
        nanosleep(&ts, 0);
    }
    return 0;
}
int main(void) {
    pk_engine *e = pk_engine_create(48000.f, 256);
    for (int c = 0; c < 6; c++) pk_engine_add_to(e, osc_entry(0), c);
    for (int c = 0; c < 6; c++) pk_engine_add_to(e, &reader_desc, c);
    for (int c = 0; c < 6; c++) pk_engine_add_strip(e, c);
    static float noise[LONG];
    for (int i = 0; i < LONG; i++) noise[i] = (float)(i % 100) / 100.f;
    char path[] = "/tmp/race_channels.XXXXXX";
    FILE *f = fdopen(mkstemp(path), "wb");
    fwrite(noise, sizeof(float), LONG, f);
    fclose(f);
    pk_engine_stream_pool(e, 40);
    sound = pk_engine_stream_add(e, path, LONG, 16384);
    pk_engine_set_threads(e, 3);
    pthread_t t, loader;
    pthread_create(&t, 0, fiddle, e);
    pthread_create(&loader, 0, load, e);
    static float out[512];
    for (int k = 0; k < 3000; k++) {
        pk_engine_render_f32(e, out, 256);
        struct timespec ts = {0, 1000000};
        nanosleep(&ts, 0); /* (some time to read in) */
    }
    int stats[4];
    pk_engine_stream_stats(e, stats);
    atomic_store(&stop, 1);
    pthread_join(t, 0);
    pthread_join(loader, 0);
    remove(path);
    pk_engine_destroy(e);
    printf("%d blocks read, %d missed\n", stats[3], stats[2]);
    puts("no races");
    return 0;
}
