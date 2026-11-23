/* pk_audio.c -- the audio device, driven entirely from C.
 *
 * The sound card's callback calls the engine directly, so audio never waits
 * for the Python interpreter. miniaudio supplies the device layer: ALSA or
 * PulseAudio on Linux, CoreAudio on macOS, WASAPI on Windows, and a "null"
 * device for tests.
 *
 * This library does not link against the engine. The caller passes in the
 * render function and the engine pointer.
 */
#define MA_NO_DECODING
#define MA_NO_ENCODING
#define MA_NO_GENERATION
#define MA_NO_RESOURCE_MANAGER
#define MA_NO_NODE_GRAPH
#define MA_NO_ENGINE
#define MINIAUDIO_IMPLEMENTATION
#include "../third_party/miniaudio.h"

#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#if defined(_WIN32)
#define PK_EXPORT __declspec(dllexport)
#else
#define PK_EXPORT __attribute__((visibility("default")))
#include <time.h>
#endif

/* fills `channels` interleaved float channels: pk_engine_render_multi */
typedef void (*pk_render_fn)(void *engine, float *out, int frames, int channels);

#define TAP_FRAMES (1u << 16) /* about 1.4 s at 48 kHz; power of two */

typedef struct pk_audio {
    ma_device device;
    int opened, started;
    pk_render_fn render;
    void *engine;
    int rate;
    int channels; /* what the engine renders; main is the first two */
    _Atomic float load; /* share of each period spent rendering, smoothed */
    atomic_uint callbacks;
    /* recording tap: single-producer, single-consumer ring of stereo frames */
    int16_t *ring;
    atomic_uint tap_w, tap_r;
    atomic_int tap_on;
    atomic_uint tap_dropped;
    char backend[32];
} pk_audio;

static double now_seconds(void) {
#if defined(_WIN32)
    static LARGE_INTEGER freq;
    LARGE_INTEGER t;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart / (double)freq.QuadPart;
#else
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
#endif
}

static void on_data(ma_device *dev, void *out, const void *in, ma_uint32 frames) {
    pk_audio *a = (pk_audio *)dev->pUserData;
    (void)in;
    double t0 = now_seconds();
    a->render(a->engine, (float *)out, (int)frames, a->channels);
    double frac = (now_seconds() - t0) / ((double)frames / (double)a->rate);
    float load = atomic_load_explicit(&a->load, memory_order_relaxed);
    atomic_store_explicit(&a->load, load + ((float)frac - load) * 0.1f, memory_order_relaxed);
    atomic_fetch_add_explicit(&a->callbacks, 1, memory_order_relaxed);

    if (atomic_load_explicit(&a->tap_on, memory_order_relaxed)) {
        unsigned w = atomic_load_explicit(&a->tap_w, memory_order_relaxed);
        unsigned r = atomic_load_explicit(&a->tap_r, memory_order_acquire);
        if (TAP_FRAMES - (w - r) < frames) {
            atomic_fetch_add_explicit(&a->tap_dropped, frames, memory_order_relaxed);
        } else {
            const float *src = (const float *)out; /* the main pair only */
            const int nc = a->channels;
            for (ma_uint32 i = 0; i < frames; i++) {
                unsigned k = (w + i) & (TAP_FRAMES - 1);
                a->ring[2 * k] = (int16_t)lrintf(src[(size_t)i * nc] * 32767.f);
                a->ring[2 * k + 1] = (int16_t)lrintf(src[(size_t)i * nc + 1] * 32767.f);
            }
            atomic_store_explicit(&a->tap_w, w + frames, memory_order_release);
        }
    }
}

static void set_err(char *err, int errlen, const char *what, ma_result r) {
    if (err && errlen > 0) snprintf(err, (size_t)errlen, "%s: %s", what, ma_result_description(r));
}

/* backend: NULL or "" for the platform's best, or one of "alsa", "pulse",
 * "coreaudio", "wasapi", "null". device: an ALSA device name such as
 * "hw:0,0", or NULL for the default. channels: 2, or more (even) for a
 * multichannel interface feeding an external mixer. Returns NULL and fills
 * err on failure. */
PK_EXPORT pk_audio *pk_audio_open(pk_render_fn render, void *engine, int rate, int block, int channels,
                                  const char *backend, const char *device, char *err, int errlen) {
    if (!render || !engine || rate < 8000 || block < 16 || channels < 2 || channels > 16 || channels % 2) {
        if (err && errlen > 0) snprintf(err, (size_t)errlen, "bad arguments");
        return NULL;
    }
    pk_audio *a = (pk_audio *)ma_calloc(sizeof(*a), NULL);
    if (!a) return NULL;
    a->ring = (int16_t *)ma_calloc(sizeof(int16_t) * 2 * TAP_FRAMES, NULL);
    if (!a->ring) {
        ma_free(a, NULL);
        return NULL;
    }
    a->render = render;
    a->engine = engine;
    a->rate = rate;
    a->channels = channels;

    ma_backend order[4];
    ma_uint32 count = 0;
    if (backend && backend[0]) {
        if (!strcmp(backend, "alsa")) order[count++] = ma_backend_alsa;
        else if (!strcmp(backend, "pulse")) order[count++] = ma_backend_pulseaudio;
        else if (!strcmp(backend, "coreaudio")) order[count++] = ma_backend_coreaudio;
        else if (!strcmp(backend, "wasapi")) order[count++] = ma_backend_wasapi;
        else if (!strcmp(backend, "null")) order[count++] = ma_backend_null;
        else {
            if (err && errlen > 0) snprintf(err, (size_t)errlen, "unknown backend '%s'", backend);
            ma_free(a->ring, NULL);
            ma_free(a, NULL);
            return NULL;
        }
    } else {
#if defined(__linux__)
        /* Straight to ALSA first: on a handheld it is the shortest path. */
        order[count++] = ma_backend_alsa;
        order[count++] = ma_backend_pulseaudio;
#elif defined(__APPLE__)
        order[count++] = ma_backend_coreaudio;
#elif defined(_WIN32)
        order[count++] = ma_backend_wasapi;
        order[count++] = ma_backend_dsound;
#endif
    }

    ma_device_config cfg = ma_device_config_init(ma_device_type_playback);
    cfg.playback.format = ma_format_f32;
    cfg.playback.channels = (ma_uint32)channels;
    cfg.sampleRate = (ma_uint32)rate;
    cfg.periodSizeInFrames = (ma_uint32)block;
    cfg.periods = 3;
    cfg.performanceProfile = ma_performance_profile_low_latency;
    cfg.noPreSilencedOutputBuffer = MA_TRUE;
    cfg.dataCallback = on_data;
    cfg.pUserData = a;
    ma_device_id id;
    if (device && device[0] && count == 1 && order[0] == ma_backend_alsa) {
        memset(&id, 0, sizeof(id));
        strncpy(id.alsa, device, sizeof(id.alsa) - 1);
        cfg.playback.pDeviceID = &id;
    }
    ma_result r = ma_device_init_ex(count ? order : NULL, count, NULL, &cfg, &a->device);
    if (r != MA_SUCCESS) {
        set_err(err, errlen, "could not open an audio device", r);
        ma_free(a->ring, NULL);
        ma_free(a, NULL);
        return NULL;
    }
    a->opened = 1;
    a->rate = (int)a->device.sampleRate;
    snprintf(a->backend, sizeof(a->backend), "%s", ma_get_backend_name(a->device.pContext->backend));
    return a;
}

PK_EXPORT int pk_audio_start(pk_audio *a) {
    if (!a || !a->opened) return -1;
    if (a->started) return 0;
    if (ma_device_start(&a->device) != MA_SUCCESS) return -1;
    a->started = 1;
    return 0;
}

PK_EXPORT void pk_audio_stop(pk_audio *a) {
    if (a && a->started) {
        ma_device_stop(&a->device);
        a->started = 0;
    }
}

PK_EXPORT void pk_audio_close(pk_audio *a) {
    if (!a) return;
    pk_audio_stop(a);
    if (a->opened) ma_device_uninit(&a->device);
    ma_free(a->ring, NULL);
    ma_free(a, NULL);
}

PK_EXPORT float pk_audio_load(pk_audio *a) { return a ? atomic_load(&a->load) : 0.f; }
PK_EXPORT unsigned pk_audio_callbacks(pk_audio *a) { return a ? atomic_load(&a->callbacks) : 0; }
PK_EXPORT int pk_audio_rate(pk_audio *a) { return a ? a->rate : 0; }
PK_EXPORT int pk_audio_period(pk_audio *a) {
    return a && a->opened ? (int)a->device.playback.internalPeriodSizeInFrames : 0;
}
PK_EXPORT const char *pk_audio_backend(pk_audio *a) { return a ? a->backend : ""; }
/* How many outputs the hardware really has. When it is fewer than asked
 * for, the extra channels are mixed down by miniaudio and the separate
 * outputs are not separate. */
PK_EXPORT int pk_audio_device_channels(pk_audio *a) { return a ? (int)a->device.playback.internalChannels : 0; }

/* Recording tap. Turn it on, then call pk_audio_tap_read regularly (every
 * 20 ms is plenty) from one thread to collect what was played. */
PK_EXPORT void pk_audio_tap(pk_audio *a, int on) {
    if (!a) return;
    if (on) atomic_store(&a->tap_r, atomic_load(&a->tap_w)); /* start from now */
    atomic_store(&a->tap_on, on ? 1 : 0);
}

PK_EXPORT int pk_audio_tap_read(pk_audio *a, int16_t *dst, int max_frames) {
    if (!a || !dst || max_frames < 1) return 0;
    unsigned r = atomic_load_explicit(&a->tap_r, memory_order_relaxed);
    unsigned w = atomic_load_explicit(&a->tap_w, memory_order_acquire);
    unsigned n = w - r;
    if (n > (unsigned)max_frames) n = (unsigned)max_frames;
    for (unsigned i = 0; i < n; i++) {
        unsigned k = (r + i) & (TAP_FRAMES - 1);
        dst[2 * i] = a->ring[2 * k];
        dst[2 * i + 1] = a->ring[2 * k + 1];
    }
    atomic_store_explicit(&a->tap_r, r + n, memory_order_release);
    return (int)n;
}

PK_EXPORT unsigned pk_audio_tap_dropped(pk_audio *a) { return a ? atomic_load(&a->tap_dropped) : 0; }
