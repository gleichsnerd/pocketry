/* multi.c -- the multisampler (library pk_multi)
 *
 * Several recordings across the keys (and velocities): each key plays the
 * zone that covers it, pitched from that zone's root note, so a piano
 * sampled every few notes sounds like itself everywhere. Zones are one-shot:
 * a held key plays its recording to the end, letting go starts the release.
 *
 *   TUNE (semitones), FILTER (a low-pass), VELOCITY (how much it changes the
 *   level), plus the shared envelope, LEVEL, GLIDE and PLAY MODE.
 *
 * load_sample takes the zones packed into one buffer (the Python side,
 * audio.load_multisample, does this):
 *   [0] MULTI_MAGIC   [1] zone count n
 *   then n records of 8: root note, lowest key, highest key, lowest
 *   velocity (0..1), highest velocity, where its audio starts (frames into
 *   the audio that follows), how many frames, its sample rate
 *   then the audio of every zone, one after another.
 *
 * Or, for long recordings, the records followed by just PK_STREAM_MARK and a
 * stream of the host's holding that audio (see pk_host in pocketry.h).
 *
 * readouts: 0 zones loaded, 1 the zone the last key played (-1 none),
 * 2 the loudest voice's level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

#define MULTI_MAGIC 7177.f
#define MULTI_ZONES 128
#define MULTI_REC 8
enum { multi_TUNE, multi_FILTER, multi_VELOCITY, multi_LEVEL, multi_A, multi_D, multi_S, multi_R, multi_GLIDE,
       multi_MODE, multi_COUNT };
static const pk_param_info multi_params[multi_COUNT] = {
    {"tune", "TUNE", "st", -24.f, 24.f, 0.f, 0},
    {"filter", "FILTER", "Hz", 200.f, 20000.f, 20000.f, PK_PARAM_LOG},
    {"velocity", "VELOCITY", "", 0.f, 1.f, 0.7f, 0},
    PK_POLY_PARAMS(1.f, 1000.f, 1.f, 300.f),
};
typedef struct {
    float root, lo, hi, vlo, vhi, sr;
    int start, len;
} multi_zone;
typedef struct {
    const pk_ctx *ctx;
    float sr, p[multi_COUNT];
    pk_poly poly;
    float *audio;
    int frames, nz;
    multi_zone z[MULTI_ZONES];
    int zone[PK_POLY_VOICES];
    double pos[PK_POLY_VOICES];
    pk_svf f[PK_POLY_VOICES];
    float show[3];
    int stream;                    /* the audio streamed from the host (pk_host), or -1 */
    pk_reader rd[PK_POLY_VOICES];
} multi;

static void multi_init(multi *m) {
    for (int i = 0; i < PK_POLY_VOICES; i++) {
        m->zone[i] = -1;
        m->pos[i] = 0.0;
    }
    memset(m->f, 0, sizeof(m->f));
    m->show[1] = -1.f;
    m->show[2] = 0.f;
}
/* the zone for a key and velocity: the first that covers both, else the nearest root among those covering the key,
 * else the nearest root of all */
static int multi_pick(const multi *m, int note, float vel) {
    int best = -1;
    float far = 1e9f;
    for (int k = 0; k < m->nz; k++) {
        const multi_zone *z = &m->z[k];
        if (note >= z->lo && note <= z->hi && vel >= z->vlo && vel <= z->vhi) return k;
    }
    for (int pass = 0; pass < 2 && best < 0; pass++)
        for (int k = 0; k < m->nz; k++) {
            const multi_zone *z = &m->z[k];
            if (pass == 0 && !(note >= z->lo && note <= z->hi)) continue;
            float d = fabsf((float)note - z->root);
            if (d < far) far = d, best = k;
        }
    return best;
}
static void multi_start(multi *m, int i, int fresh) {
    pk_voice *v = &m->poly.v[i];
    int k = multi_pick(m, v->note, v->vel);
    if (fresh || k != m->zone[i]) { /* a new note (or a legato note into another zone) starts from the top */
        m->pos[i] = 0.0;
        memset(&m->f[i], 0, sizeof(m->f[i]));
    }
    m->zone[i] = k;
    m->show[1] = (float)k;
}
static void multi_process(void *self, float *io, int frames) {
    multi *m = (multi *)self;
    PK_POLY_ENV(multi, m, env);
    const float amp = PK_POLY_LEVEL(multi, m), vs = m->p[multi_VELOCITY];
    const float g = pk_svf_g(m->p[multi_FILTER], m->sr), kq = pk_svf_k(0.1f);
    const int filtered = m->p[multi_FILTER] < 19000.f;
    float loud = 0.f;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
        pk_voice *v = &m->poly.v[vi];
        if (pk_voice_idle(v)) continue;
        const int k = m->zone[vi];
        if (k < 0 || k >= m->nz || (!m->audio && m->stream < 0)) {
            for (int i = 0; i < frames; i++) pk_voice_adsr(v, &env); /* let it run out */
            continue;
        }
        const multi_zone *z = &m->z[k];
        const float note = pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(multi, m), frames);
        const double rate = pow(2.0, (note - z->root + m->p[multi_TUNE]) / 12.0) * z->sr / m->sr;
        const float *a = m->audio ? m->audio + z->start : NULL;
        pk_reader *rd = &m->rd[vi];
        pk_reader_begin(rd); /* a streamed block is good for one call only */
        rd->stream = m->stream;
        const float gain = amp * ((1.f - vs) + vs * v->vel);
        for (int i = 0; i < frames; i++) {
            float e = pk_voice_adsr(v, &env);
            double p = m->pos[vi];
            float x = 0.f;
            if (p < (double)(z->len - 1)) {
                int i0 = (int)p;
                float fr = (float)(p - i0);
                float x0, x1;
                if (a) {
                    x0 = a[i0], x1 = a[i0 + 1];
                } else { /* streamed: silence where a block isn't in yet */
                    x0 = pk_reader_at(rd, m->ctx, z->start + i0);
                    x1 = pk_reader_at(rd, m->ctx, z->start + i0 + 1);
                }
                x = x0 + (x1 - x0) * fr;
                m->pos[vi] = p + rate;
            }
            if (filtered) x = pk_svf_run(&m->f[vi], x, g, kq, NULL, NULL);
            x *= e * gain;
            io[2 * i] += x;
            io[2 * i + 1] += x;
            if (fabsf(x) > loud) loud = fabsf(x);
        }
    }
    m->show[0] = (float)m->nz;
    m->show[2] = fminf(1.f, loud * 3.f);
}
static int multi_load(void *self, const float *data, int frames, float sr) {
    multi *m = (multi *)self;
    (void)sr;
    if (frames < 2 || data[0] != MULTI_MAGIC) return -1;
    int n = (int)data[1];
    if (n < 0 || n > MULTI_ZONES) return -1;
    int head = 2 + n * MULTI_REC;
    if (frames < head) return -1;
    int audio_frames = frames - head, stream = -1;
    if (audio_frames == 2 && data[head] == PK_STREAM_MARK) { /* the audio is a stream of the host's */
        stream = (int)data[head + 1];
        audio_frames = m->ctx->host && stream >= 0 ? m->ctx->host->frames(m->ctx->host->self, stream) : 0;
        if (audio_frames < 2) return -1;
    }
    multi_zone z[MULTI_ZONES];
    for (int k = 0; k < n; k++) {
        const float *r = data + 2 + k * MULTI_REC;
        z[k] = (multi_zone){r[0], r[1], r[2], r[3], r[4], r[7] > 0.f ? r[7] : m->sr, (int)r[5], (int)r[6]};
        if (z[k].start < 0 || z[k].len < 2 || z[k].start + z[k].len > audio_frames) return -1;
    }
    float *copy = NULL;
    if (stream < 0 && audio_frames > 0) {
        copy = (float *)malloc(sizeof(float) * (size_t)audio_frames);
        if (!copy) return -1;
        memcpy(copy, data + head, sizeof(float) * (size_t)audio_frames);
    }
    free(m->audio);
    m->audio = copy;
    m->stream = stream;
    m->frames = audio_frames;
    m->nz = n;
    memcpy(m->z, z, sizeof(multi_zone) * (size_t)n);
    pk_poly_reset(&m->poly); /* nothing plays from the old zones */
    multi_init(m);
    return 0;
}
static float multi_readout(void *self, int what) {
    multi *m = (multi *)self;
    return what >= 0 && what < 3 ? m->show[what] : 0.f;
}
static void *multi_create(const pk_ctx *ctx) {
    multi *m = (multi *)calloc(1, sizeof(multi));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    m->ctx = ctx;
    for (int i = 0; i < multi_COUNT; i++) m->p[i] = multi_params[i].def;
    pk_poly_init(&m->poly, m->sr);
    multi_init(m);
    return m;
}
static void multi_destroy(void *self) {
    multi *m = (multi *)self;
    free(m->audio);
    free(m);
}
static void multi_reset(void *self) {
    multi *m = (multi *)self;
    pk_poly_reset(&m->poly);
    multi_init(m);
}
static void multi_set_param(void *self, int i, float v) {
    if (i >= 0 && i < multi_COUNT) ((multi *)self)->p[i] = v;
}
static void multi_event(void *self, const pk_event *ev) {
    multi *m = (multi *)self;
    int fresh = 0;
    int i = pk_poly_event_mode(&m->poly, ev, m->p[multi_GLIDE], (int)(m->p[multi_MODE] + 0.5f), &fresh);
    if (i >= 0) multi_start(m, i, fresh);
}
static const pk_module_desc multi_desc = {PK_ABI_VERSION, "multi", "Multisampler", PK_SOURCE, multi_COUNT,
                                          multi_params, multi_create, multi_destroy, multi_reset, multi_set_param,
                                          multi_process, multi_load, multi_readout, multi_event};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &multi_desc : NULL; }
