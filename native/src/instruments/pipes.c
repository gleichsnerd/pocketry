/* pipes.c -- the war pipes (library pk_pipes)
 *
 * A bag keeps three drones and a chanter sounding without a breath between
 * notes. The drones are cylindrical single reeds, so their tone is odd
 * harmonics, hollow and buzzing: the bass on DRONE NOTE and two tenors an
 * octave up, tuned a hair apart so they beat slowly. The chanter is a
 * conical double reed, loud and bright, every harmonic present.
 *
 * Because the bag never stops, a piper can't separate two notes of the
 * same pitch by stopping: they cut each new note with a gracenote, a flick
 * of the top finger. GRACE is how long that flick is (0: none): on each new
 * note the chanter jumps to high G for that long first. The chanter's
 * scale is built from DRONE NOTE: its low A two octaves above the bass
 * drone, high G ten semitones over that and an octave up.
 *
 * BAG is how steady the piper's arm is: the pressure (and with it the
 * pitch) wavers, and at the start the drones groan up into tune.
 * CHANTER is the reed's brightness.
 *
 * readouts: 0 bag pressure (0..1), 1 the chanter's level.
 */
#include "pocketry.h"
#include "pk_dsp.h"
#include "pk_poly.h"

enum { pipes_CHANTER, pipes_DRONES, pipes_DNOTE, pipes_GRACE, pipes_BAG, pipes_LEVEL, pipes_A, pipes_D, pipes_S,
       pipes_R, pipes_GLIDE, pipes_MODE, pipes_COUNT };
static const pk_param_info pipes_params[pipes_COUNT] = {
    {"chanter", "CHANTER", "", 0.f, 1.f, 0.6f, 0},
    {"drones", "DRONES", "", 0.f, 1.f, 0.55f, 0},
    {"drone_note", "DRONE NOTE", "note", 33.f, 52.f, 45.f, PK_PARAM_STEPPED},
    {"grace", "GRACE", "ms", 0.f, 80.f, 32.f, 0},
    {"bag", "BAG", "", 0.f, 1.f, 0.25f, 0},
    {"level", "LEVEL", "", 0.f, 1.f, 0.6f, 0},
    PK_ENV_PARAMS(15.f, 100.f, 1.f, 120.f),
    PK_GLIDE_PARAM,
    {"play_mode", "PLAY MODE", "POLY|MONO|LEGATO", 0.f, 2.f, 2.f, PK_PARAM_STEPPED},
};
typedef struct {
    const pk_ctx *ctx;
    float sr, p[pipes_COUNT];
    pk_poly poly;
    float ph[PK_POLY_VOICES], grace_left[PK_POLY_VOICES];
    int last_note;
    float dph[3], bag, bag_wobble, bag_target, groan;
    int wobble_count;
    pk_svf form[PK_POLY_VOICES][2], dform[2], tone[PK_POLY_VOICES];
    uint32_t rng;
    float show[2];
} pipes;
static void pipes_init(pipes *m) {
    memset(m->ph, 0, sizeof(m->ph));
    memset(m->grace_left, 0, sizeof(m->grace_left));
    memset(m->dph, 0, sizeof(m->dph));
    memset(m->form, 0, sizeof(m->form));
    memset(m->dform, 0, sizeof(m->dform));
    memset(m->tone, 0, sizeof(m->tone));
    m->last_note = -1;
    m->bag = m->bag_wobble = m->bag_target = 0.f;
    m->groan = 1.f;
    m->wobble_count = 0;
    m->rng = 0xBA6u;
    m->show[0] = m->show[1] = 0.f;
}
static void pipes_start(pipes *m, int i, int fresh) {
    if (fresh) {
        m->ph[i] = 0.f;
        memset(m->form[i], 0, sizeof(m->form[i]));
        memset(&m->tone[i], 0, sizeof(m->tone[i]));
    }
    /* a gracenote between notes; the very first note of a tune gets one too */
    m->grace_left[i] = m->p[pipes_GRACE] * 0.001f * m->sr;
    if (m->bag < 0.05f) m->groan = 1.f; /* the bag was empty: the drones groan up again */
}
static void pipes_process(void *self, float *io, int frames) {
    pipes *m = (pipes *)self;
    PK_POLY_ENV(pipes, m, env);
    const float amp = PK_POLY_LEVEL(pipes, m) * 0.55f;
    const float bright = m->p[pipes_CHANTER], drones = m->p[pipes_DRONES], steady = 1.f - m->p[pipes_BAG];
    const float dnote = floorf(m->p[pipes_DNOTE] + 0.5f);
    const float high_g = dnote + 34.f;
    const float bag_k = 1.f - expf(-1.f / (0.08f * m->sr));
    const float groan_k = expf(-1.f / (0.35f * m->sr));
    /* the chanter's bore: two resonances, brighter with CHANTER */
    const float g1 = pk_svf_g(1100.f + 900.f * bright, m->sr), g2 = pk_svf_g(2900.f + 1500.f * bright, m->sr);
    const float kf = pk_svf_k(0.55f);
    const float tone_g = pk_svf_g(2500.f + 7000.f * bright, m->sr), tone_k = pk_svf_k(0.1f);
    const float dg = pk_svf_g(420.f, m->sr), dg2 = pk_svf_g(1900.f, m->sr), dk = pk_svf_k(0.5f);
    float loud = 0.f;
    int any = 0;
    for (int vi = 0; vi < PK_POLY_VOICES; vi++) any |= !pk_voice_idle(&m->poly.v[vi]);
    /* the arm on the bag: new targets now and then, the pressure following */
    m->wobble_count -= frames;
    if (m->wobble_count <= 0) {
        m->bag_target = pk_noise(&m->rng) * (1.f - steady);
        m->wobble_count = (int)(m->sr * (0.15f + 0.25f * (0.5f + 0.5f * pk_noise(&m->rng))));
    }
    float bend[PK_POLY_VOICES];
    for (int vi = 0; vi < PK_POLY_VOICES; vi++)
        bend[vi] = pk_voice_idle(&m->poly.v[vi]) ? 0.f : pk_poly_note(&m->poly, vi, PK_POLY_GLIDE(pipes, m), frames);
    for (int i = 0; i < frames; i++) {
        float out = 0.f;
        for (int vi = 0; vi < PK_POLY_VOICES; vi++) {
            pk_voice *v = &m->poly.v[vi];
            if (pk_voice_idle(v)) continue;
            float e = pk_voice_adsr(v, &env);
            float note = bend[vi];
            if (m->grace_left[vi] > 0.f) {
                note = high_g;
                m->grace_left[vi] -= 1.f;
            }
            float hz = pk_note_hz(note + m->bag_wobble * 0.12f);
            float dt = hz / m->sr;
            m->ph[vi] += dt;
            m->ph[vi] -= floorf(m->ph[vi]);
            /* a double reed: a narrow pulse (every harmonic) leaning into a saw */
            float x = 0.65f * pk_pulse(m->ph[vi], dt, 0.28f) + 0.35f * pk_saw(m->ph[vi], dt);
            x = pk_svf_run(&m->tone[vi], x, tone_g, tone_k, NULL, NULL);
            float b1, b2;
            pk_svf_run(&m->form[vi][0], x, g1, kf, &b1, NULL);
            pk_svf_run(&m->form[vi][1], x, g2, kf, &b2, NULL);
            float y = (0.5f * x + 0.9f * b1 + 0.6f * b2) * e;
            out += y;
            if (fabsf(y) > loud) loud = fabsf(y);
        }
        /* the bag fills while anything is played, and the drones go with it */
        float target = any ? 1.f + 0.04f * m->bag_target : 0.f;
        m->bag += (target - m->bag) * bag_k;
        m->bag_wobble += (m->bag_target - m->bag_wobble) * bag_k * 0.5f;
        if (m->bag > 1e-4f) {
            float groan = m->groan;
            m->groan = groan > 1e-5f ? groan * groan_k : 0.f;
            static const float dmul[3] = {1.f, 2.f, 2.f};
            static const float dcents[3] = {0.f, 0.f, 3.f}; /* the tenors a hair apart: a slow beat */
            float d = 0.f;
            for (int k = 0; k < 3; k++) {
                float hz = pk_note_hz(dnote - 1.5f * groan + dcents[k] * 0.01f + m->bag_wobble * 0.05f) * dmul[k];
                float dt = hz / m->sr;
                m->dph[k] += dt;
                m->dph[k] -= floorf(m->dph[k]);
                d += pk_pulse(m->dph[k], dt, 0.5f) * (k == 0 ? 0.9f : 0.55f); /* odd harmonics: a cylinder */
            }
            float db1, db2;
            pk_svf_run(&m->dform[0], d, dg, dk, &db1, NULL);
            pk_svf_run(&m->dform[1], d, dg2, dk, &db2, NULL);
            out += (0.25f * d + 0.8f * db1 + 0.3f * db2) * drones * m->bag * 0.5f;
        }
        float y = pk_soft(out * amp);
        io[2 * i] += y;
        io[2 * i + 1] += y;
    }
    m->show[0] = fminf(1.f, m->bag);
    m->show[1] = fminf(1.f, loud);
}
static float pipes_readout(void *self, int what) {
    pipes *m = (pipes *)self;
    return what >= 0 && what < 2 ? m->show[what] : 0.f;
}
PK_POLY_MODULE_READOUT(pipes, "pipes", "War pipes")
