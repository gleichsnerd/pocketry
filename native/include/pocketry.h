/* pocketry.h -- module ABI and engine API for handheld audio apps.
 *
 * Audio format everywhere: 32-bit float, stereo, interleaved (L R L R ...).
 * A module is either a SOURCE (adds its output into the buffer) or an
 * EFFECT (processes the buffer in place). Modules never allocate, lock or
 * make system calls inside process().
 */
#ifndef POCKETRY_H
#define POCKETRY_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PK_ABI_VERSION 2

#if defined(_WIN32)
#define PK_EXPORT __declspec(dllexport)
#else
#define PK_EXPORT __attribute__((visibility("default")))
#endif

/* ---- module ABI ------------------------------------------------------ */

enum { PK_SOURCE = 0, PK_EFFECT = 1 };

enum {
    PK_PARAM_LOG = 1,     /* UI should move through the range logarithmically */
    PK_PARAM_STEPPED = 2, /* integer steps, never smoothed by the engine */
    PK_PARAM_TOGGLE = 4   /* 0 or 1 */
};

typedef struct pk_param_info {
    const char *id;    /* stable machine name, e.g. "density" */
    const char *label; /* short UI label, e.g. "DENSITY" */
    const char *unit;  /* "ms", "Hz", "st", "" ... */
    float min, max, def;
    int flags;
} pk_param_info;

/* Things that happen at a moment rather than continuously: notes, mostly.
 * `note` identifies the voice as well as its pitch, so a note-off and any
 * per-note change name the note they belong to. */
enum {
    PK_EV_NOTE_ON = 1,  /* value = velocity, 0..1 */
    PK_EV_NOTE_OFF = 2, /* value = release velocity, 0..1 */
    PK_EV_ALL_OFF = 3,  /* release everything; note and value unused */
    PK_EV_BEND = 4,     /* value = semitones, applies to every voice */
    PK_EV_PRESSURE = 5  /* value = 0..1; note < 0 means every voice */
};

typedef struct pk_event {
    int type;
    int note;    /* 0..127, middle C = 60; fractional tuning goes through BEND */
    int channel; /* 0..15, for modules that care */
    float value;
} pk_event;

typedef struct pk_ctx {
    float sample_rate;
    int max_block; /* process() is never called with more frames than this */
} pk_ctx;

typedef struct pk_module_desc {
    int abi;          /* must equal PK_ABI_VERSION */
    const char *id;   /* stable machine name, e.g. "grain" */
    const char *name; /* display name */
    int kind;         /* PK_SOURCE or PK_EFFECT */
    int num_params;
    const pk_param_info *params;

    void *(*create)(const pk_ctx *ctx);
    void (*destroy)(void *self);
    void (*reset)(void *self);
    /* Called from the audio thread with an already clamped, smoothed value. */
    void (*set_param)(void *self, int index, float value);
    void (*process)(void *self, float *io, int frames);

    /* Optional (may be NULL). Never called concurrently with process().
     * The module must copy the data; the caller frees it afterwards. */
    int (*load_sample)(void *self, const float *mono, int frames, float sample_rate);
    /* Optional (may be NULL). Cheap read-only values for the UI, such as a
     * playhead position. May be called while process() runs. */
    float (*readout)(void *self, int what);
    /* Optional (may be NULL). Called from the audio thread between process()
     * calls, so an event lands on a 64-frame boundary (1.3 ms at 48 kHz). */
    void (*event)(void *self, const pk_event *ev);
} pk_module_desc;

/* Every module library exports this. Return NULL once index is past the end. */
PK_EXPORT const pk_module_desc *pk_module_entry(int index);

/* ---- engine API ------------------------------------------------------ */

typedef struct pk_engine pk_engine;

#define PK_SLOT_MASTER (-1) /* param 0 = output gain, 0..4 (1 = unity) */
#define PK_SLOT_ALL (-2)    /* events only: every module that takes events */

/* ---- the mixer ---------------------------------------------------------
 * Every slot belongs somewhere: one of PK_CHANNELS channels, one of
 * PK_BUSES send buses, or the master chain (pk_engine_add_to). A channel's
 * modules run in the order added, on the channel's own buffer.
 *
 * A channel or bus may have a strip (pk_engine_add_strip): a built-in
 * module, last in its chain, with the parameters below. Being a module, it
 * takes LFOs, timed changes and everything else parameters do. Its sends
 * go to the buses (post-fader); its output goes to the main mix, or to an
 * output pair of a multichannel render (pk_engine_render_multi) for an
 * external mixer. A channel without a strip goes to the main mix at unity,
 * which is how an engine with no mixer set up behaves.
 *
 * Buses run their modules (usually a delay or reverb) and their strip, then
 * go to the main mix or an output pair. The master chain processes the main
 * mix, then the master gain applies. Output pairs other than main get no
 * master gain (an external mixer sets its own levels), only the same
 * protection against overload. */
#define PK_CHANNELS 8
#define PK_BUSES 2
#define PK_WHERE_BUS(i) (16 + (i))
#define PK_WHERE_MASTER 32
#define PK_MAX_OUTPUTS 16 /* channels of a multichannel render */

enum { PK_STRIP_LEVEL, PK_STRIP_PAN, PK_STRIP_MUTE, PK_STRIP_SOLO, PK_STRIP_SEND_A, PK_STRIP_SEND_B,
       PK_STRIP_OUTPUT, PK_STRIP_PARAMS };
/* readouts of a strip: 0, 1 = meter level left/right after the fader (peak, falling ~20 dB/s) */

/* ---- LFOs -------------------------------------------------------------
 * The engine has PK_MAX_LFOS low-frequency oscillators. Each can move one
 * parameter of one slot, or the pitch of a slot that plays notes. They are
 * set like parameters, on slot PK_SLOT_LFO(i), and are applied every 64
 * frames on top of the parameter's own (smoothed) value, which stays what
 * the user set. Depth is in the parameter's own terms: a share of its range,
 * measured logarithmically for PK_PARAM_LOG parameters, so a filter sweep
 * sounds even. For pitch, depth 1 is an octave either way. */
#define PK_MAX_LFOS 4
#define PK_SLOT_LFO(i) (-10 - (i))
#define PK_TARGET_PITCH (-1) /* as the target parameter: the slot's pitch */

enum {
    PK_LFO_SHAPE,        /* PK_SHAPE_*, stepped */
    PK_LFO_RATE,         /* Hz, 0.01 .. 50 */
    PK_LFO_DEPTH,        /* -1 .. 1 */
    PK_LFO_TARGET_SLOT,  /* -1 (off) .. PK slot index */
    PK_LFO_TARGET_PARAM, /* PK_TARGET_PITCH or a parameter index */
    PK_LFO_RETRIG,       /* 1: restart the cycle on every note-on */
    PK_LFO_FIELDS
};
enum { PK_SHAPE_SINE, PK_SHAPE_TRIANGLE, PK_SHAPE_SAW, PK_SHAPE_SQUARE, PK_SHAPE_RANDOM, PK_SHAPE_DRIFT,
       PK_SHAPE_COUNT };

PK_EXPORT int pk_abi_version(void);
PK_EXPORT pk_engine *pk_engine_create(float sample_rate, int max_block);
PK_EXPORT void pk_engine_destroy(pk_engine *e);

/* Control-side calls. Not real-time safe; they briefly take the engine lock
 * (the audio thread outputs one silent block if it collides). */
PK_EXPORT int pk_engine_add(pk_engine *e, const pk_module_desc *desc); /* slot or <0 */
PK_EXPORT int pk_engine_load_sample(pk_engine *e, int slot, const float *mono,
                                    int frames, float sample_rate);
PK_EXPORT void pk_engine_reset(pk_engine *e);

/* Lock-free, single producer: call from one control thread at a time. */
PK_EXPORT int pk_engine_set_param(pk_engine *e, int slot, int param, float value);
PK_EXPORT float pk_engine_get_param(pk_engine *e, int slot, int param);
PK_EXPORT void pk_engine_set_bypass(pk_engine *e, int slot, int bypass);
/* Queue an event for a slot (or PK_SLOT_ALL). `when` is a position on the
 * engine's frame clock; 0, or any time already past, means "as soon as
 * possible". Shares the single-producer rule with pk_engine_set_param.
 * Returns 0, or <0 if the slot takes no events or the queue is full. */
PK_EXPORT int pk_engine_send_event(pk_engine *e, int slot, const pk_event *ev, uint64_t when);
/* Change a parameter (or an LFO field, on PK_SLOT_LFO(i)) at a set frame,
 * through the same queue as events, so it lands in order with the notes
 * around it. `glide` 0 jumps straight to the value; 1 glides there as an
 * ordinary change would. It is a performance change: pk_engine_get_param
 * still reports the value last given to pk_engine_set_param, and the next
 * such call replaces it. Returns 0, or <0 if the slot or parameter does not
 * exist or the queue is full. */
PK_EXPORT int pk_engine_set_param_at(pk_engine *e, int slot, int param, float value, uint64_t when, int glide);
/* Drop every queued event and timed change for a slot that has not happened
 * yet (PK_SLOT_ALL: for every slot). Events sent to PK_SLOT_ALL are only
 * dropped by clearing PK_SLOT_ALL. Notes already sounding keep sounding:
 * follow with an all-off event. Shares the single-producer rule. */
PK_EXPORT int pk_engine_clear_events(pk_engine *e, int slot);

/* Audio-thread calls. `frames` may exceed max_block; it is split internally. */
PK_EXPORT void pk_engine_render_f32(pk_engine *e, float *out, int frames);
PK_EXPORT void pk_engine_render_s16(pk_engine *e, int16_t *out, int frames);

/* Safe from any thread. */
PK_EXPORT float pk_engine_peak(pk_engine *e, int channel); /* last block, 0..1 */
PK_EXPORT unsigned pk_engine_dropped(pk_engine *e);        /* silent blocks so far */
PK_EXPORT float pk_engine_readout(pk_engine *e, int slot, int what);
/* Add a module to a channel (0..PK_CHANNELS-1), a bus (PK_WHERE_BUS(i)) or
 * the master chain (PK_WHERE_MASTER). pk_engine_add puts it on channel 0. */
PK_EXPORT int pk_engine_add_to(pk_engine *e, const pk_module_desc *d, int where);
/* Give a channel or bus its strip. Returns the strip's slot, or <0 if the
 * place is invalid or already has one. */
PK_EXPORT int pk_engine_add_strip(pk_engine *e, int where);
PK_EXPORT const pk_module_desc *pk_strip_desc(void);
PK_EXPORT int pk_engine_slot_where(pk_engine *e, int slot);
/* Render `channels` interleaved outputs (2..PK_MAX_OUTPUTS, even): main on
 * the first two, output pairs after. A strip sent to a pair the render does
 * not have goes to main instead, so nothing is ever lost. */
PK_EXPORT void pk_engine_render_multi(pk_engine *e, float *out, int frames, int channels);
PK_EXPORT uint64_t pk_engine_frames(pk_engine *e);         /* frames rendered so far */
PK_EXPORT float pk_engine_lfo_value(pk_engine *e, int lfo);  /* latest output, -1..1 */
PK_EXPORT float pk_engine_lfo_phase(pk_engine *e, int lfo);  /* where in its cycle, 0..1 */
/* The value a parameter last had on the audio thread: smoothed and
 * modulated. What the module is hearing, as opposed to what was set. */
PK_EXPORT float pk_engine_param_live(pk_engine *e, int slot, int param);

/* ---- helpers --------------------------------------------------------- */

/* Interleaved 16-bit PCM with `channels` channels -> mono float. */
PK_EXPORT void pk_s16_to_mono_f32(const int16_t *in, int frames, int channels, float *out);
/* Min/max pairs for drawing a waveform: out holds 2*bins floats. */
PK_EXPORT void pk_peaks(const float *mono, int frames, float *out, int bins);

#ifdef __cplusplus
}
#endif
#endif /* POCKETRY_H */
