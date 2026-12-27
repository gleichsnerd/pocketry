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

#define MA_NO_ENCODING
#define MA_NO_GENERATION
#define MA_NO_RESOURCE_MANAGER
#define MA_NO_NODE_GRAPH
#define MA_NO_ENGINE
#define MINIAUDIO_IMPLEMENTATION
/* Ogg Vorbis: its declarations before miniaudio, which then reads .ogg too; its code after */
#define STB_VORBIS_HEADER_ONLY
#include "../../third_party/stb_vorbis.c"
#include "../../third_party/miniaudio.h"
#undef STB_VORBIS_HEADER_ONLY
#include "../../third_party/stb_vorbis.c"
#undef L
#undef C
#undef R

#include "pk_threads.h"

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

/* fills `channels` interleaved float channels from the input: pk_engine_render_duplex */
typedef void (*pk_render_fn)(void *engine, float *out, int frames, int channels, const float *in, int in_channels);

#define TAP_FRAMES (1u << 16) /* about 1.4 s at 48 kHz; power of two */

typedef struct pk_audio {
    ma_device device;
    int opened, started;
    pk_render_fn render;
    void *engine;
    int rate;
    int channels; /* what the engine renders; main is the first two */
    int in_channels; /* 0 when the device was opened for playback only */
    atomic_uint late, gaps; /* blocks that took longer to make than they last; calls that came more than two blocks late */
    int raised;             /* its thread has asked to be real-time */
    double last;            /* when the last call began (audio thread) */
    _Atomic float load; /* share of each period spent rendering, smoothed */
    atomic_uint callbacks;
    /* recording taps, [0] the main output and [1] the input: single-producer,
     * single-consumer rings of stereo frames */
    int16_t *ring[2];
    atomic_uint tap_w[2], tap_r[2];
    atomic_int tap_on[2];
    atomic_uint tap_dropped[2];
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

/* Copy two channels of `src` (stride `nc`; a mono source is doubled) into tap `k`. */
static void tap_write(pk_audio *a, int k, const float *src, int nc, ma_uint32 frames) {
    if (!atomic_load_explicit(&a->tap_on[k], memory_order_relaxed) || !src || nc < 1) return;
    unsigned w = atomic_load_explicit(&a->tap_w[k], memory_order_relaxed);
    unsigned r = atomic_load_explicit(&a->tap_r[k], memory_order_acquire);
    if (TAP_FRAMES - (w - r) < frames) {
        atomic_fetch_add_explicit(&a->tap_dropped[k], frames, memory_order_relaxed);
        return;
    }
    for (ma_uint32 i = 0; i < frames; i++) {
        unsigned j = (w + i) & (TAP_FRAMES - 1);
        float l = src[(size_t)i * nc], rr = nc > 1 ? src[(size_t)i * nc + 1] : l;
        l = l > 1.f ? 1.f : (l < -1.f ? -1.f : l);
        rr = rr > 1.f ? 1.f : (rr < -1.f ? -1.f : rr);
        a->ring[k][2 * j] = (int16_t)lrintf(l * 32767.f);
        a->ring[k][2 * j + 1] = (int16_t)lrintf(rr * 32767.f);
    }
    atomic_store_explicit(&a->tap_w[k], w + frames, memory_order_release);
}

static void on_data(ma_device *dev, void *out, const void *in, ma_uint32 frames) {
    pk_audio *a = (pk_audio *)dev->pUserData;
    if (!a->raised) a->raised = 1, pk_thread_rt(); /* (miniaudio leaves it an ordinary thread, that anything may hold up) */
    if (!a->in_channels) in = NULL;
    double t0 = now_seconds();
    a->render(a->engine, (float *)out, (int)frames, a->channels, (const float *)in, a->in_channels);
    double frac = (now_seconds() - t0) / ((double)frames / (double)a->rate);
    float load = atomic_load_explicit(&a->load, memory_order_relaxed);
    atomic_store_explicit(&a->load, load + ((float)frac - load) * 0.1f, memory_order_relaxed);
    atomic_fetch_add_explicit(&a->callbacks, 1, memory_order_relaxed);
    if (frac > 1.0) atomic_fetch_add_explicit(&a->late, 1, memory_order_relaxed);
    if (a->last > 0 && t0 - a->last > 3.0 * (double)frames / (double)a->rate) atomic_fetch_add_explicit(&a->gaps, 1, memory_order_relaxed);
    a->last = t0;

    tap_write(a, 0, (const float *)out, a->channels, frames); /* the main pair */
    tap_write(a, 1, (const float *)in, a->in_channels, frames);
}

static void set_err(char *err, int errlen, const char *what, ma_result r) {
    if (err && errlen > 0) snprintf(err, (size_t)errlen, "%s: %s", what, ma_result_description(r));
}

/* backend: NULL or "" for the platform's best, or one of "alsa", "pulse",
 * "coreaudio", "wasapi", "null". device: an ALSA device name such as
 * "hw:0,0", or NULL for the default. channels: 2, or more (even) for a
 * multichannel interface feeding an external mixer. Returns NULL and fills
 * err on failure. */
static ma_result open_device(pk_audio *a, ma_backend *order, ma_uint32 count, const char *device, int block,
                             int duplex) {
    ma_device_config cfg = ma_device_config_init(duplex ? ma_device_type_duplex : ma_device_type_playback);
    cfg.playback.format = ma_format_f32;
    cfg.playback.channels = (ma_uint32)a->channels;
    cfg.capture.format = ma_format_f32;
    cfg.capture.channels = (ma_uint32)(a->in_channels > 0 ? a->in_channels : 1);
    cfg.sampleRate = (ma_uint32)a->rate;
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
    return ma_device_init_ex(count ? order : NULL, count, NULL, &cfg, &a->device);
}

/* in_channels: 0 for playback only, or 1 or 2 to open the device's input as
 * well. If the input cannot be opened, playback is opened alone and
 * pk_audio_in_channels reports 0. */
PK_EXPORT pk_audio *pk_audio_open(pk_render_fn render, void *engine, int rate, int block, int channels,
                                  int in_channels, const char *backend, const char *device, char *err, int errlen) {
    if (!render || !engine || rate < 8000 || block < 16 || channels < 2 || channels > 16 || channels % 2 ||
        in_channels < 0 || in_channels > 2) {
        if (err && errlen > 0) snprintf(err, (size_t)errlen, "bad arguments");
        return NULL;
    }
    pk_audio *a = (pk_audio *)ma_calloc(sizeof(*a), NULL);
    if (!a) return NULL;
    a->ring[0] = (int16_t *)ma_calloc(sizeof(int16_t) * 2 * TAP_FRAMES, NULL);
    a->ring[1] = (int16_t *)ma_calloc(sizeof(int16_t) * 2 * TAP_FRAMES, NULL);
    if (!a->ring[0] || !a->ring[1]) {
        ma_free(a->ring[0], NULL);
        ma_free(a->ring[1], NULL);
        ma_free(a, NULL);
        return NULL;
    }
    a->render = render;
    a->engine = engine;
    a->rate = rate;
    a->channels = channels;
    a->in_channels = in_channels;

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
            ma_free(a->ring[0], NULL);
            ma_free(a->ring[1], NULL);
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

    ma_result r = open_device(a, order, count, device, block, in_channels > 0);
    if (r != MA_SUCCESS && in_channels > 0) { /* no input to be had: play anyway */
        a->in_channels = 0;
        r = open_device(a, order, count, device, block, 0);
    }
    if (r != MA_SUCCESS) {
        set_err(err, errlen, "could not open an audio device", r);
        ma_free(a->ring[0], NULL);
        ma_free(a->ring[1], NULL);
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
    ma_free(a->ring[0], NULL);
    ma_free(a->ring[1], NULL);
    ma_free(a, NULL);
}

PK_EXPORT float pk_audio_load(pk_audio *a) { return a ? atomic_load(&a->load) : 0.f; }
PK_EXPORT unsigned pk_audio_callbacks(pk_audio *a) { return a ? atomic_load(&a->callbacks) : 0; }
PK_EXPORT int pk_audio_rate(pk_audio *a) { return a ? a->rate : 0; }
/* Since it was opened: 0 blocks that took longer to make than they last, 1 calls more than two blocks late */
PK_EXPORT unsigned pk_audio_trouble(pk_audio *a, int what) {
    return a ? atomic_load_explicit(what ? &a->gaps : &a->late, memory_order_relaxed) : 0u;
}
PK_EXPORT int pk_audio_period(pk_audio *a) {
    return a && a->opened ? (int)a->device.playback.internalPeriodSizeInFrames : 0;
}
PK_EXPORT const char *pk_audio_backend(pk_audio *a) { return a ? a->backend : ""; }
/* How many outputs the hardware really has. When it is fewer than asked
 * for, the extra channels are mixed down by miniaudio and the separate
 * outputs are not separate. */
PK_EXPORT int pk_audio_device_channels(pk_audio *a) { return a ? (int)a->device.playback.internalChannels : 0; }

/* Recording taps: 0 is the main output, 1 the input. Turn one on, then
 * call pk_audio_tap_read regularly (every 20 ms is plenty) from one thread. */
PK_EXPORT void pk_audio_tap(pk_audio *a, int which, int on) {
    if (!a || which < 0 || which > 1) return;
    if (on) atomic_store(&a->tap_r[which], atomic_load(&a->tap_w[which])); /* start from now */
    atomic_store(&a->tap_on[which], on ? 1 : 0);
}

PK_EXPORT int pk_audio_tap_read(pk_audio *a, int which, int16_t *dst, int max_frames) {
    if (!a || which < 0 || which > 1 || !dst || max_frames < 1) return 0;
    unsigned r = atomic_load_explicit(&a->tap_r[which], memory_order_relaxed);
    unsigned w = atomic_load_explicit(&a->tap_w[which], memory_order_acquire);
    unsigned n = w - r;
    if (n > (unsigned)max_frames) n = (unsigned)max_frames;
    for (unsigned i = 0; i < n; i++) {
        unsigned k = (r + i) & (TAP_FRAMES - 1);
        dst[2 * i] = a->ring[which][2 * k];
        dst[2 * i + 1] = a->ring[which][2 * k + 1];
    }
    atomic_store_explicit(&a->tap_r[which], r + n, memory_order_release);
    return (int)n;
}

PK_EXPORT unsigned pk_audio_tap_dropped(pk_audio *a, int which) {
    return a && which >= 0 && which <= 1 ? atomic_load(&a->tap_dropped[which]) : 0;
}

PK_EXPORT int pk_audio_in_channels(pk_audio *a) { return a ? a->in_channels : 0; }

/* ---- decoding files --------------------------------------------------
 * WAV, FLAC and MP3 through miniaudio's decoders. Returns interleaved floats
 * at the file's own rate and channel count (free with pk_decode_free), or
 * NULL. At most `max_frames` are read; *truncated says if there was more. */
PK_EXPORT float *pk_decode(const char *path, int max_frames, int *frames, int *channels, int *rate, int *truncated) {
    if (!path || max_frames < 1 || !frames || !channels || !rate) return NULL;
    ma_decoder_config cfg = ma_decoder_config_init(ma_format_f32, 0, 0);
    ma_decoder dec;
    if (ma_decoder_init_file(path, &cfg, &dec) != MA_SUCCESS) return NULL;
    int nc = (int)dec.outputChannels;
    if (nc < 1 || nc > 8) {
        ma_decoder_uninit(&dec);
        return NULL;
    }
    size_t cap = 65536, have = 0;
    float *buf = (float *)ma_malloc(sizeof(float) * cap * (size_t)nc, NULL);
    while (buf) {
        if (have == cap) {
            if (cap >= (size_t)max_frames) break;
            size_t grow = cap * 2 > (size_t)max_frames ? (size_t)max_frames : cap * 2;
            float *nb = (float *)ma_realloc(buf, sizeof(float) * grow * (size_t)nc, NULL);
            if (!nb) {
                ma_free(buf, NULL);
                buf = NULL;
                break;
            }
            buf = nb;
            cap = grow;
        }
        ma_uint64 got = 0;
        ma_result r = ma_decoder_read_pcm_frames(&dec, buf + have * (size_t)nc, cap - have, &got);
        have += (size_t)got;
        if (got == 0 || r != MA_SUCCESS) break;
    }
    if (truncated) {
        ma_uint64 more = 0;
        float probe[16];
        *truncated = buf && have >= (size_t)max_frames &&
                     ma_decoder_read_pcm_frames(&dec, probe, 1, &more) == MA_SUCCESS && more > 0;
    }
    *rate = (int)dec.outputSampleRate;
    ma_decoder_uninit(&dec);
    if (!buf || have == 0) {
        ma_free(buf, NULL);
        return NULL;
    }
    *frames = (int)have;
    *channels = nc;
    return buf;
}

PK_EXPORT void pk_decode_free(float *data) { ma_free(data, NULL); }

/* The same, mixed to mono and written to `out_path` as raw 32-bit floats a
 * piece at a time, so a long file never sits in memory whole (for streams).
 * Returns the frames written, or < 0. */
PK_EXPORT int pk_decode_to_raw(const char *path, const char *out_path, int max_frames, int *rate, int *truncated) {
    if (!path || !out_path || max_frames < 1 || !rate) return -1;
    ma_decoder_config cfg = ma_decoder_config_init(ma_format_f32, 0, 0);
    ma_decoder dec;
    if (ma_decoder_init_file(path, &cfg, &dec) != MA_SUCCESS) return -2;
    int nc = (int)dec.outputChannels;
    FILE *out = nc >= 1 && nc <= 8 ? fopen(out_path, "wb") : NULL;
    if (!out) {
        ma_decoder_uninit(&dec);
        return -3;
    }
    enum { PIECE = 16384 };
    float *buf = (float *)ma_malloc(sizeof(float) * PIECE * (size_t)nc, NULL);
    float *mono = (float *)ma_malloc(sizeof(float) * PIECE, NULL);
    long total = 0;
    int bad = !buf || !mono;
    while (!bad && total < max_frames) {
        ma_uint64 want = (ma_uint64)(max_frames - total < PIECE ? max_frames - total : PIECE), got = 0;
        ma_result r = ma_decoder_read_pcm_frames(&dec, buf, want, &got);
        if (got == 0) break;
        for (ma_uint64 i = 0; i < got; i++) {
            float x = 0.f;
            for (int c = 0; c < nc; c++) x += buf[i * (size_t)nc + (size_t)c];
            mono[i] = x / (float)nc;
        }
        if (fwrite(mono, sizeof(float), (size_t)got, out) != (size_t)got) bad = 1;
        total += (long)got;
        if (r != MA_SUCCESS) break;
    }
    if (truncated) {
        ma_uint64 more = 0;
        float probe[16];
        *truncated = total >= max_frames && ma_decoder_read_pcm_frames(&dec, probe, 1, &more) == MA_SUCCESS && more > 0;
    }
    *rate = (int)dec.outputSampleRate;
    ma_decoder_uninit(&dec);
    ma_free(buf, NULL);
    ma_free(mono, NULL);
    if (fclose(out) != 0) bad = 1;
    return bad ? -4 : (int)total;
}
