/* weather.c -- the weather and the war, far off (library pk_weather)
 *
 * A sound bed that needs no notes: it plays as long as it is in the chain,
 * every element at its own level, never repeating. For the space under a
 * score, the way a film's sound design sits under its music.
 *
 *   RAIN    a steady wash on canvas and mud, single drops close by, and now
 *           and then a drip from a sandbag into a puddle
 *   WIND    air moving over open ground, in gusts, whistling through wire
 *           when it blows hard
 *   GUNS    the barrage miles off: deep thuds, often in salvos, and the
 *           long roll of the sound coming back off the land
 *   DIG     picks working underground, heard through the earth: a dull,
 *           steady knock and the trickle of what falls
 *   WOODS   leaves moving in the trees, and birds, now and then
 *   FIRE    a brazier: its hiss and its crackle
 *
 * Every event is placed somewhere across the field (stereo) and no two
 * come alike. The beds use two noise streams, so they are wide.
 *
 * readouts: 0 how many events are sounding.
 */
#include "pocketry.h"
#include "pk_dsp.h"

#include <stdlib.h>
#include <string.h>

#define WX_EVENTS 24
enum { WX_RAIN, WX_WIND, WX_GUNS, WX_DIG, WX_WOODS, WX_FIRE, WX_LEVEL, WX_COUNT };
static const pk_param_info weather_params[WX_COUNT] = {
    {"rain", "RAIN", "", 0.f, 1.f, 0.f, 0},
    {"wind", "WIND", "", 0.f, 1.f, 0.f, 0},
    {"guns", "GUNS", "", 0.f, 1.f, 0.f, 0},
    {"dig", "DIG", "", 0.f, 1.f, 0.f, 0},
    {"woods", "WOODS", "", 0.f, 1.f, 0.f, 0},
    {"fire", "FIRE", "", 0.f, 1.f, 0.f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.7f, 0},
};

enum { EV_DROP, EV_DRIP, EV_GUN, EV_PICK, EV_BIRD, EV_CRACKLE };

typedef struct {
    int on, kind;
    float t, len;              /* seconds since it began, how long it lasts */
    float amp, pan, hz, fall;  /* how loud, where (-1..1), its pitch, how fast it dies */
    float c, s, rc, rs;        /* a resonator, as a phasor */
    float sweep;               /* a bird's pitch moves */
    int notes;                 /* a bird's phrase: notes left */
    pk_svf f;
} wx_event;

typedef struct {
    float sr, p[WX_COUNT];
    uint32_t rng;
    wx_event e[WX_EVENTS];
    /* the beds, one filter set a side */
    pk_svf rain[2], wind[2], whistle[2], leaves[2], hiss[2], rumble[2];
    float pink[2][3];          /* noise, pinked */
    float gust, gust_to, gust_t;     /* the wind's strength, wandering */
    float wind_hz, wind_hz_to;
    float flutter;             /* the leaves' fast flutter */
    float rain_swell;
    float next[6];             /* seconds to each element's next event */
    float salvo;               /* guns: shots still to come in this salvo */
    float pick_beat;           /* dig: the digger's own pace */
} weather_mod;

static float wx_uni(weather_mod *m) { return 0.5f + 0.5f * pk_noise(&m->rng); } /* 0..1 */

static void *weather_create(const pk_ctx *ctx) {
    weather_mod *m = (weather_mod *)calloc(1, sizeof(*m));
    if (!m) return NULL;
    m->sr = ctx->sample_rate;
    for (int i = 0; i < WX_COUNT; i++) m->p[i] = weather_params[i].def;
    m->rng = 0x57EA7u;
    m->gust = m->gust_to = 0.5f;
    m->wind_hz = m->wind_hz_to = 420.f;
    m->pick_beat = 0.9f;
    for (int i = 0; i < 6; i++) m->next[i] = 0.1f + 0.15f * (float)i;
    return m;
}
static void weather_destroy(void *self) { free(self); }
static void weather_reset(void *self) {
    weather_mod *m = (weather_mod *)self;
    memset(m->e, 0, sizeof(m->e));
}
static void weather_set_param(void *self, int i, float v) {
    if (i >= 0 && i < WX_COUNT) ((weather_mod *)self)->p[i] = clampf(v, 0.f, 1.f);
}

static wx_event *wx_spawn(weather_mod *m, int kind, float amp, float len) {
    int pick = -1;
    for (int i = 0; i < WX_EVENTS; i++)
        if (!m->e[i].on) {
            pick = i;
            break;
        }
    if (pick < 0) { /* full: replace the quietest */
        pick = 0;
        for (int i = 1; i < WX_EVENTS; i++)
            if (m->e[i].amp < m->e[pick].amp) pick = i;
    }
    wx_event *e = &m->e[pick];
    memset(e, 0, sizeof(*e));
    e->on = 1;
    e->kind = kind;
    e->amp = amp;
    e->len = len;
    e->pan = pk_noise(&m->rng);
    return e;
}

static void wx_tune(weather_mod *m, wx_event *e, float hz, float ring) {
    e->hz = hz;
    float w = 2.f * (float)M_PI * fminf(hz, 0.45f * m->sr) / m->sr;
    e->rc = cosf(w);
    e->rs = sinf(w);
    e->c = 1.f;
    e->s = 0.f;
    e->fall = expf(-6.9078f / (fmaxf(ring, 0.002f) * m->sr));
}

/* what happens next, element by element, when its time comes */
static void wx_events(weather_mod *m, float dt) {
    const float *p = m->p;
    for (int el = 0; el < 6; el++) {
        float lv = el == 0 ? p[WX_RAIN] : el == 1 ? p[WX_GUNS] : el == 2 ? p[WX_DIG] : el == 3 ? p[WX_WOODS]
                 : el == 4 ? p[WX_FIRE] : p[WX_RAIN];
        if (lv <= 0.001f) continue;
        m->next[el] -= dt;
        if (m->next[el] > 0.f) continue;
        float u = wx_uni(m);
        switch (el) {
        case 0: { /* a drop close by: a tick, ringing a little */
            wx_event *e = wx_spawn(m, EV_DROP, (0.15f + 0.35f * u) * lv, 0.04f);
            wx_tune(m, e, 1800.f + 4200.f * wx_uni(m), 0.006f + 0.01f * wx_uni(m));
            m->next[el] = (0.01f + 0.08f * wx_uni(m)) / (0.2f + lv);
            break;
        }
        case 1: { /* the guns: a thud, often more to follow in a salvo */
            float far = 0.4f + 0.6f * wx_uni(m);
            wx_event *e = wx_spawn(m, EV_GUN, (0.5f + 0.5f * u) * (1.2f - 0.6f * far), 2.5f + 2.5f * far);
            wx_tune(m, e, 38.f + 26.f * wx_uni(m), 0.5f + 0.8f * far);
            e->sweep = far; /* how far: how dull, how long the roll */
            e->pan *= 0.8f;
            if (m->salvo > 0.f) {
                m->salvo -= 1.f;
                m->next[el] = 0.25f + 0.6f * wx_uni(m);
            } else {
                if (wx_uni(m) < 0.45f) m->salvo = (float)(1 + (int)(3.f * wx_uni(m)));
                m->next[el] = (2.f + 9.f * wx_uni(m)) / (0.3f + 1.2f * lv);
            }
            break;
        }
        case 2: { /* a pick in the rock, through the earth: a dull knock and a trickle */
            wx_event *e = wx_spawn(m, EV_PICK, (0.5f + 0.4f * u) * lv, 0.6f);
            wx_tune(m, e, 160.f + 160.f * wx_uni(m), 0.05f + 0.05f * wx_uni(m));
            e->pan = 0.4f * e->pan;
            m->pick_beat += 0.03f * pk_noise(&m->rng);
            m->pick_beat = clampf(m->pick_beat, 0.7f, 1.3f);
            /* now and then the digger stops to listen */
            m->next[el] = wx_uni(m) < 0.08f ? 3.f + 4.f * wx_uni(m) : m->pick_beat * (0.9f + 0.2f * wx_uni(m));
            break;
        }
        case 3: { /* a bird: a short phrase of chirps */
            wx_event *e = wx_spawn(m, EV_BIRD, (0.15f + 0.25f * u) * lv, 0.08f + 0.06f * wx_uni(m));
            wx_tune(m, e, 2400.f + 2600.f * wx_uni(m), 1.f);
            e->sweep = (wx_uni(m) < 0.5f ? -1.f : 1.f) * (0.3f + 0.7f * wx_uni(m));
            e->notes = 2 + (int)(5.f * wx_uni(m));
            m->next[el] = (2.f + 8.f * wx_uni(m)) / (0.3f + lv);
            break;
        }
        case 4: { /* the fire: a crackle */
            wx_event *e = wx_spawn(m, EV_CRACKLE, (0.1f + 0.4f * u * u) * lv, 0.02f);
            wx_tune(m, e, 900.f + 3000.f * wx_uni(m), 0.003f + 0.006f * wx_uni(m));
            e->pan *= 0.3f;
            m->next[el] = (0.02f + 0.3f * wx_uni(m) * wx_uni(m)) / (0.3f + lv);
            break;
        }
        case 5: { /* a drip off a sandbag into a puddle: a plink that bends up */
            wx_event *e = wx_spawn(m, EV_DRIP, (0.2f + 0.2f * u) * lv, 0.12f);
            wx_tune(m, e, 700.f + 900.f * wx_uni(m), 0.05f);
            m->next[el] = (0.6f + 3.f * wx_uni(m)) / (0.3f + lv);
            break;
        }
        }
    }
}

static void weather_process(void *self, float *io, int frames) {
    weather_mod *m = (weather_mod *)self;
    const float *p = m->p, sr = m->sr;
    const float rain = p[WX_RAIN], wind = p[WX_WIND], guns = p[WX_GUNS], fire = p[WX_FIRE],
                woods = p[WX_WOODS], dig = p[WX_DIG];
    const float level = p[WX_LEVEL] * 0.9f;
    if (rain + wind + guns + fire + woods + dig < 0.001f) {
        int any = 0;
        for (int i = 0; i < WX_EVENTS; i++) any |= m->e[i].on;
        if (!any) return;
    }
    const float dt = 1.f / sr;
    for (int done = 0; done < frames; done += 32) {
        int n = frames - done < 32 ? frames - done : 32;
        wx_events(m, (float)n * dt);
        /* the wind's gusts and its pitch wander, slowly */
        m->gust_t -= (float)n * dt;
        if (m->gust_t <= 0.f) {
            m->gust_to = 0.25f + 0.75f * wx_uni(m) * wx_uni(m) * (0.5f + wind);
            m->wind_hz_to = 250.f + 700.f * m->gust_to;
            m->gust_t = 0.8f + 2.5f * wx_uni(m);
        }
        float ga = 1.f - expf(-(float)n / (0.9f * sr));
        m->gust += (m->gust_to - m->gust) * ga;
        m->wind_hz += (m->wind_hz_to - m->wind_hz) * ga;
        m->rain_swell += (0.75f + 0.25f * pk_noise(&m->rng) - m->rain_swell) * ga * 0.3f;
        m->flutter += (wx_uni(m) - m->flutter) * 0.25f;
        const float g_rain = pk_svf_g(3800.f, sr), k_rain = pk_svf_k(0.1f);
        const float g_wind = pk_svf_g(m->wind_hz, sr), k_wind = pk_svf_k(0.35f);
        const float g_whis = pk_svf_g(900.f + 1400.f * m->gust, sr), k_whis = pk_svf_k(0.97f);
        const float g_leaf = pk_svf_g(5200.f, sr), k_leaf = pk_svf_k(0.1f);
        const float g_hiss = pk_svf_g(2600.f, sr), k_hiss = pk_svf_k(0.3f);
        const float g_rumb = pk_svf_g(70.f, sr), k_rumb = pk_svf_k(0.2f);
        float *out = io + 2 * done;
        for (int i = 0; i < n; i++) {
            float y[2] = {0.f, 0.f};
            for (int c = 0; c < 2; c++) {
                float w = pk_noise(&m->rng);
                /* pinked: three leaky integrators, so the beds are not hissy */
                float *pk = m->pink[c];
                pk[0] = 0.99765f * pk[0] + w * 0.0990460f;
                pk[1] = 0.96300f * pk[1] + w * 0.2965164f;
                pk[2] = 0.57000f * pk[2] + w * 1.0526913f;
                float pink = (pk[0] + pk[1] + pk[2] + w * 0.1848f) * 0.22f;
                if (rain > 0.f) { /* the wash: band of noise, rising and falling a little */
                    float band;
                    pk_svf_run(&m->rain[c], w, g_rain, k_rain, &band, NULL);
                    y[c] += band * 0.35f * rain * m->rain_swell;
                    y[c] += pink * 0.12f * rain * m->rain_swell;   /* and its weight on the mud */
                }
                if (wind > 0.f) {
                    float band;
                    pk_svf_run(&m->wind[c], pink, g_wind, k_wind, &band, NULL);
                    float gust = m->gust * m->gust;
                    y[c] += band * 0.75f * wind * (0.2f + gust);
                    if (wind > 0.4f) { /* through the wire, when it blows */
                        float wb;
                        pk_svf_run(&m->whistle[c], w, g_whis, k_whis, &wb, NULL);
                        y[c] += wb * 0.05f * (wind - 0.4f) * gust * gust;
                    }
                }
                if (woods > 0.f) {
                    float high;
                    pk_svf_run(&m->leaves[c], w, g_leaf, k_leaf, NULL, &high);
                    float shake = m->flutter * m->flutter * (0.4f + m->gust);
                    y[c] += high * 0.16f * woods * shake;
                }
                if (fire > 0.f) {
                    float band;
                    pk_svf_run(&m->hiss[c], w, g_hiss, k_hiss, &band, NULL);
                    y[c] += band * 0.04f * fire;
                }
                if (guns > 0.f) { /* the land's own low roll, never quite still */
                    float low = pk_svf_run(&m->rumble[c], pink, g_rumb, k_rumb, NULL, NULL);
                    y[c] += low * 0.22f * guns;
                }
            }
            out[2 * i] += y[0] * level;
            out[2 * i + 1] += y[1] * level;
        }
        /* the events */
        for (int vi = 0; vi < WX_EVENTS; vi++) {
            wx_event *e = &m->e[vi];
            if (!e->on) continue;
            float gl = sqrtf(0.5f * (1.f - e->pan)), gr = sqrtf(0.5f * (1.f + e->pan));
            for (int i = 0; i < n; i++) {
                float ring = 0.f;
                if (e->kind != EV_BIRD) {
                    float c = e->c * e->rc - e->s * e->rs, s = e->c * e->rs + e->s * e->rc;
                    float nn = 1.f / sqrtf(c * c + s * s + 1e-20f);
                    e->c = c * nn, e->s = s * nn;
                }
                float x = 0.f, t = e->t;
                switch (e->kind) {
                case EV_DROP:
                case EV_CRACKLE: { /* a click into a short ring */
                    float click = t < 0.0015f ? pk_noise(&m->rng) * (1.f - t / 0.0015f) : 0.f;
                    ring = e->s * e->amp;
                    e->amp *= e->fall;
                    x = ring * 0.6f + click * e->amp * (e->kind == EV_CRACKLE ? 0.7f : 0.6f);
                    break;
                }
                case EV_DRIP: { /* the plink rises as the drop's bubble shrinks */
                    float bend = 1.f + 2.5f * t;
                    float w = 2.f * (float)M_PI * e->hz * bend / sr;
                    e->rc = cosf(w), e->rs = sinf(w);
                    x = e->s * e->amp;
                    e->amp *= e->fall;
                    break;
                }
                case EV_GUN: { /* the thud, falling in pitch; then the roll off the land */
                    float far = e->sweep;
                    float body = e->s * e->amp * expf(-t * (3.f - 1.5f * far));
                    float roll = pk_svf_run(&e->f, pk_noise(&m->rng), pk_svf_g(120.f - 60.f * far, sr), pk_svf_k(0.1f),
                                            NULL, NULL);
                    float env = t < 0.03f ? t / 0.03f : expf(-(t - 0.03f) * (1.6f - 0.9f * far));
                    x = (body * 1.8f + roll * 3.2f * env * e->amp) * guns;
                    float w = 2.f * (float)M_PI * e->hz * (1.f + 0.6f * expf(-t * 12.f)) / sr;
                    e->rc = cosf(w), e->rs = sinf(w);
                    break;
                }
                case EV_PICK: { /* a knock through the earth, and the trickle of what falls */
                    float knock = e->s * e->amp * expf(-t * 40.f);
                    float grit = 0.f;
                    if (t > 0.05f) {
                        float band;
                        pk_svf_run(&e->f, pk_noise(&m->rng) * (wx_uni(m) < 0.02f ? 4.f : 0.6f), pk_svf_g(700.f, sr),
                                   pk_svf_k(0.2f), &band, NULL);
                        grit = band * e->amp * 0.25f * expf(-(t - 0.05f) * 6.f);
                    }
                    x = knock + grit;
                    break;
                }
                case EV_BIRD: { /* chirps: fast sweeps of a pure tone */
                    float note = 0.11f, at = fmodf(t, note) / note;
                    float hz = e->hz * (1.f + 0.35f * e->sweep * (at - 0.5f));
                    float w = 2.f * (float)M_PI * hz / sr;
                    float c = e->c * cosf(w) - e->s * sinf(w), s = e->c * sinf(w) + e->s * cosf(w);
                    e->c = c, e->s = s;
                    float env = at < 0.85f ? sinf((float)M_PI * at / 0.85f) : 0.f;
                    x = e->s * e->amp * env * env;
                    break;
                }
                }
                out[2 * i] += x * gl * level;
                out[2 * i + 1] += x * gr * level;
                e->t += dt;
            }
            if (e->kind == EV_BIRD && e->t >= 0.11f * (float)e->notes) {
                e->on = 0;
            } else if (e->kind == EV_BIRD) {
                /* each note of the phrase a little different */
                if (fmodf(e->t, 0.11f) < (float)n * dt) e->hz *= 0.93f + 0.14f * wx_uni(m);
            } else if (e->t >= e->len || (e->kind != EV_GUN && e->kind != EV_PICK && e->amp < 1e-4f)) {
                e->on = 0;
            }
        }
    }
}

static float weather_readout(void *self, int what) {
    weather_mod *m = (weather_mod *)self;
    int n = 0;
    for (int i = 0; i < WX_EVENTS; i++) n += m->e[i].on;
    return what == 0 ? (float)n : 0.f;
}

static const pk_module_desc weather_desc = {PK_ABI_VERSION, "weather", "Weather", PK_SOURCE, WX_COUNT, weather_params,
                                            weather_create, weather_destroy, weather_reset, weather_set_param,
                                            weather_process, NULL, weather_readout, NULL};
const pk_module_desc *pk_module_entry(int index) { return index == 0 ? &weather_desc : NULL; }
