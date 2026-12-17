/* prism.h -- Prism, a deep polyphonic synthesizer in portable C.
 *
 * Three wavetable / sample / granular / spectral oscillators with unison,
 * a sub and a noise source, two multimode filters, four envelopes, ten LFOs,
 * eight macros, a 64-route modulation matrix and a twelve-slot effects rack.
 *
 *     prism *p = prism_new(48000.f, 512);
 *     prism_set_by_id(p, "a_unison", 7);
 *     prism_note_on(p, 60, 0.8f);
 *     prism_render(p, buffer, 512);     // stereo, interleaved, float
 *     prism_free(p);
 *
 * Threading: everything here is meant to be called from one thread (the
 * audio thread, or a render loop). The loaders allocate; call them between
 * renders, not inside a real-time callback. Prism may start worker threads
 * of its own to play voices on (prism_set_limits).
 *
 * Audio is 32-bit float, stereo, interleaved (L R L R ...).
 */
#ifndef PRISM_H
#define PRISM_H

#ifdef __cplusplus
extern "C" {
#endif

#define PRISM_VERSION_MAJOR 1
#define PRISM_VERSION_MINOR 0
#define PRISM_VERSION_PATCH 0

#if defined(_WIN32) && defined(PRISM_SHARED)
#define PRISM_API __declspec(dllexport)
#elif defined(__GNUC__)
#define PRISM_API __attribute__((visibility("default")))
#else
#define PRISM_API
#endif

typedef struct prism prism;

/* ---- lifetime -------------------------------------------------------------- */

/* A new synth at `sample_rate`, rendering at most `max_block` frames per call
 * to the engine (prism_render splits longer requests). NULL on failure. */
PRISM_API prism *prism_new(float sample_rate, int max_block);
PRISM_API void prism_free(prism *p);
/* Silence every voice and clear the effects' tails; parameters are kept. */
PRISM_API void prism_reset(prism *p);
PRISM_API const char *prism_version(void);

/* ---- parameters ------------------------------------------------------------ */

enum {
    PRISM_PARAM_LOG = 1,     /* best moved through logarithmically */
    PRISM_PARAM_STEPPED = 2, /* whole steps (a choice); never smoothed */
    PRISM_PARAM_TOGGLE = 4   /* 0 or 1 */
};

typedef struct prism_param {
    const char *id;    /* stable machine name, e.g. "f1_cutoff" */
    const char *label; /* short display label, e.g. "F1 CUTOFF" */
    const char *unit;  /* "Hz", "ms", "st" ...; a stepped parameter lists its
                        * choices instead: "SINE|TRIANGLE|SAW|SQUARE" */
    float min, max, def;
    int flags;         /* PRISM_PARAM_* */
} prism_param;

PRISM_API int prism_param_count(void);
/* The parameter at `index` (0 .. count-1), or NULL. */
PRISM_API const prism_param *prism_param_info(int index);
/* The index of the parameter called `id`, or -1. */
PRISM_API int prism_param_find(const char *id);

/* For a stepped parameter, the value of the choice called `name` (as listed
 * in its unit, case-insensitive), or -1. prism_param_choice(i, "LADDER"). */
PRISM_API int prism_param_choice(int index, const char *name);
/* Set a stepped parameter by the name of its choice; 0, or -1 if either
 * name is unknown. prism_set_choice(p, "f1_type", "LADDER"). */
PRISM_API int prism_set_choice(prism *p, const char *id, const char *choice);

/* Set a parameter (clamped to its range). Continuous parameters glide to the
 * new value over about 20 ms so changes don't click; stepped ones jump. */
PRISM_API void prism_set(prism *p, int index, float value);
/* The same by id; returns 0, or -1 if there is no such parameter. */
PRISM_API int prism_set_by_id(prism *p, const char *id, float value);
/* Jump straight to a value, with no glide (for loading a patch). */
PRISM_API void prism_set_now(prism *p, int index, float value);
/* The value last set (the target, not where a glide has got to). */
PRISM_API float prism_get(const prism *p, int index);
/* Every parameter back to its default. */
PRISM_API void prism_defaults(prism *p);

/* ---- playing --------------------------------------------------------------- */

/* Notes are MIDI numbers (60 = middle C); velocities 0..1. Events take effect
 * at the start of the next prism_render call. */
PRISM_API void prism_note_on(prism *p, int note, float velocity);
PRISM_API void prism_note_off(prism *p, int note);
PRISM_API void prism_all_notes_off(prism *p);
/* Pitch bend for every voice, in semitones. */
PRISM_API void prism_pitch_bend(prism *p, float semitones);
/* Per-note expression (MPE): bend in semitones, pressure and slide 0..1.
 * A note < 0 sends pressure or slide to every voice. */
PRISM_API void prism_note_bend(prism *p, int note, float semitones);
PRISM_API void prism_pressure(prism *p, int note, float amount);
PRISM_API void prism_slide(prism *p, int note, float amount);
/* Microtuning: how far `note` sits from equal temperament, in semitones
 * (note < 0 puts every key back). */
PRISM_API void prism_tune(prism *p, int note, float semitones);
/* How many voices may play (0: all of them). */
PRISM_API void prism_set_polyphony(prism *p, int voices);
/* The tempo synced LFOs and delays follow (default 120). */
PRISM_API void prism_set_tempo(prism *p, float bpm);

/* Render `frames` frames into `out` (2 x frames floats), replacing what was there. */
PRISM_API void prism_render(prism *p, float *out, int frames);
/* The same, but adding into `out` (for mixing several synths into one buffer). */
PRISM_API void prism_render_add(prism *p, float *out, int frames);

/* ---- sound data -------------------------------------------------------------
 * Each loader copies what it is given and returns 0, or -1 if it was refused
 * (a bad size, out of memory). They allocate: call them between renders. */

enum { PRISM_OSC_A = 0, PRISM_OSC_B = 1, PRISM_OSC_C = 2 };

/* A wavetable for an oscillator: `frame_count` single cycles of `frame_len`
 * samples each, one after another. `frame_len` is a power of two from 64 to
 * 4096; at most 256 frames are used. POSITION scans through them. */
PRISM_API int prism_load_wavetable(prism *p, int osc, const float *frames, int frame_len, int frame_count);

/* One zone of a sample map: which keys and velocities play which stretch of
 * the audio, and at what pitch. */
typedef struct prism_zone {
    float root;        /* the MIDI note the audio sounds at its own speed */
    float key_lo, key_hi; /* the keys it plays (inclusive) */
    float vel_lo, vel_hi; /* the velocities it plays, 0..1 */
    int start, length; /* where its audio sits in the buffer, in frames */
    float sample_rate; /* the audio's own rate (0: the synth's) */
} prism_zone;

/* A sample for an oscillator to play when its TYPE is SAMPLE, GRANULAR or
 * SPECTRAL: mono `audio` holding every zone's stretch. One zone spanning all
 * the keys plays a single sample across the keyboard. */
PRISM_API int prism_load_sample(prism *p, int osc, const prism_zone *zones, int zone_count,
                                const float *audio, int frames);
/* For a sample recorded in stereo: its side, (left - right) / 2, over the same
 * frames as the audio passed to prism_load_sample (which should be the mid). */
PRISM_API int prism_load_sample_side(prism *p, int osc, const float *side, int frames);
/* Convenience: a single sample, mono or stereo interleaved (channels 1 or 2),
 * played across every key with `root` as its pitch. */
PRISM_API int prism_load_sample_simple(prism *p, int osc, const float *audio, int frames, int channels,
                                       float sample_rate, float root);

/* A sample for the noise source to play when NOISE TYPE is SAMPLE. */
PRISM_API int prism_load_noise(prism *p, const float *audio, int frames, float sample_rate);
PRISM_API int prism_load_noise_side(prism *p, const float *side, int frames);

/* A drawn shape for an LFO (0-9) whose SHAPE is DRAWN: `count` points from
 * -1 to 1, spread evenly across one cycle. */
PRISM_API int prism_draw_lfo(prism *p, int lfo, const float *points, int count);

/* An impulse response for a CONVOLVE effect in `slot` (0-11): `frames` frames
 * of `channels` (1 or 2) interleaved channels at `sample_rate`. NULL clears it. */
PRISM_API int prism_load_impulse(prism *p, int slot, const float *audio, int frames, int channels,
                                 float sample_rate);

/* Limits for small devices: the most unison copies an oscillator may play
 * (1-16), the longest impulse response kept (seconds), and how many worker
 * threads may play voices beside the rendering thread (0: none). */
PRISM_API int prism_set_limits(prism *p, int max_unison, float max_impulse_seconds, int worker_threads);

/* ---- looking in ------------------------------------------------------------ */

enum {
    PRISM_READ_LEVEL = 1,       /* the loudest voice's level */
    PRISM_READ_A_POSITION = 0,  /* A's POSITION as heard (B: 4, C: 6) */
    PRISM_READ_A_FRAMES = 2,    /* A's wavetable frame count (B: 3, C: 5) */
    PRISM_READ_LFO = 10,        /* + n: LFO n+1's value */
    PRISM_READ_ENV = 20,        /* + n: ENV n's level (n = 1..4) */
    PRISM_READ_FX = 30          /* + s: effect slot s's peak */
};
/* A cheap read-only value for a display (see PRISM_READ_*). */
PRISM_API float prism_readout(const prism *p, int what);

#ifdef __cplusplus
}
#endif
#endif /* PRISM_H */
