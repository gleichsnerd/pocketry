/* race_channels.c -- the engine rendering its channels on several threads (pk_engine_set_threads)
 * under ThreadSanitizer, with notes, controls and the number of threads changing meanwhile.
 *
 *   cc -std=gnu11 -O1 -g -fsanitize=thread -Inative/include tools/race_channels.c native/src/host/engine.c \
 *      -Dpk_module_entry=fm_entry native/src/instruments/fm.c -o /tmp/race_channels -lm -lpthread
 *   TSAN_OPTIONS="halt_on_error=1" /tmp/race_channels     (prints "no races" and exits 0 when there are none)
 *
 * Not part of the test run: a sanitizer build of its own. */
#include "pocketry.h"

#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <time.h>

const pk_module_desc *fm_entry(int index);

static atomic_int stop;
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
    for (int c = 0; c < 6; c++) pk_engine_add_to(e, fm_entry(0), c);
    for (int c = 0; c < 6; c++) pk_engine_add_strip(e, c);
    pk_engine_set_threads(e, 3);
    pthread_t t;
    pthread_create(&t, 0, fiddle, e);
    static float out[512];
    for (int k = 0; k < 3000; k++) pk_engine_render_f32(e, out, 256);
    atomic_store(&stop, 1);
    pthread_join(t, 0);
    pk_engine_destroy(e);
    puts("no races");
    return 0;
}
