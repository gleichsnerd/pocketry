/* mpc.c -- Akai MPC plugins as Pocketry modules (library pk_mpc).
 *
 * A plugin for a standalone MPC is a Linux library in a folder with a plugin.json, speaking the
 * VST 2.4 binary interface as Akai's MPC Plugin SDK sets it out (third_party/mpc_vst2_abi.h, MIT).
 * The newer MPCs are 64-bit ARM, as handhelds are, so those builds run here as they are. The
 * library is built for every system, so that an app with these slots opens on all of them; away
 * from Linux there's nothing it can open, and pk_mpc_open says so.
 *
 *   "mpc"    an instrument (a source)        "mpcfx"  an effect, in place
 *
 * Opening a plugin can take a while, so it's done off to the side by pk_mpc_open, and load_sample
 * only puts it in place: {7430, the number pk_mpc_open gave}, or {7430, -1} for none. What was
 * there waits for pk_mpc_sweep, on a thread that may take its time. Controls c0.. are the plugin's
 * own, 0..8192 for its 0..1 (whole steps, so the engine doesn't glide through a list of choices on
 * the way to one); below 0 a control is left as the plugin has it.
 *
 * A plugin shares the program's memory: one that crashes takes the program with it. Try a new one
 * in a process of its own first (host/mpc.py does).
 *
 * readouts: 0 there is a plugin, 1 the loudest sample of its last block.
 */
#define _GNU_SOURCE
#include "../../third_party/mpc_vst2_abi.h"
#include "pocketry.h"

#ifdef __linux__
#include <dlfcn.h>
#endif
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MARK 7430.f
#define CONTROLS 256
#define FULL 8192.f
#define PINS 32
#define NOTES 128
#define PLUGINS 64

typedef struct plug {
    struct AEffect *fx;
    void *lib;
    float rate, bpm;
    int block, ins, outs, outs_used;
    double beat, at;
    struct VstTimeInfo time;
    float *mem, *in[PINS], *out[PINS];
    struct plug *next; /* waiting to be closed */
} plug;

static _Atomic(plug *) table[PLUGINS]; /* opened, and not in a module yet */
static _Atomic(plug *) done;
#ifdef __linux__
static _Thread_local plug *opening;
#else /* nothing's ever opened, and a thread's own variable would need MinGW's thread library beside us */
static plug *opening;
#endif

/* A plugin's library and its way in. NULL, with why, if there's none. */
typedef struct AEffect *(*entry)(audioMasterCallback);
#ifdef __linux__
static entry way_in(const char *path, void **lib, const char **why) {
    entry start = NULL;
    *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!*lib) *why = dlerror();
    else if (!(*(void **)&start = dlsym(*lib, "VSTPluginMain"))) *why = "it has no way in (VSTPluginMain)";
    return start;
}
#else
static entry way_in(const char *path, void **lib, const char **why) {
    (void)path;
    *lib = NULL, *why = "MPC plugins need Linux";
    return NULL;
}
#endif

static plug *plug_of(struct AEffect *fx) { return fx && fx->user ? (plug *)fx->user : opening; }

static VstIntPtr host(struct AEffect *fx, VstInt32 op, VstInt32 index, VstIntPtr value, void *ptr, float opt) {
    plug *p = plug_of(fx);
    (void)index, (void)value, (void)opt;
    switch (op) {
    case audioMasterVersion: return kVstVersion;
    case audioMasterGetTime: return p ? (VstIntPtr)&p->time : 0;
    case audioMasterGetSampleRate: return p ? (VstIntPtr)p->rate : 48000;
    case audioMasterGetBlockSize: return p ? p->block : 512;
    case audioMasterGetCurrentProcessLevel: return 0;
    case audioMasterGetLanguage: return 1;
    case audioMasterGetVendorVersion: return 1000;
    case audioMasterGetVendorString:
    case audioMasterGetProductString:
        if (ptr) strcpy((char *)ptr, "Pocketry");
        return ptr != NULL;
    case audioMasterCanDo:
        return ptr && (!strcmp((char *)ptr, "sendVstEvents") || !strcmp((char *)ptr, "sendVstMidiEvent") ||
                       !strcmp((char *)ptr, "sendVstTimeInfo"));
    default: return 0;
    }
}

static VstIntPtr tell(plug *p, int op, int index, VstIntPtr value, void *ptr, float opt) {
    return p->fx->dispatcher(p->fx, op, index, value, ptr, opt);
}

static void plug_close(plug *p) {
    if (!p) return;
    if (p->fx) {
        tell(p, effStopProcess, 0, 0, NULL, 0.f);
        tell(p, effMainsChanged, 0, 0, NULL, 0.f);
        tell(p, effClose, 0, 0, NULL, 0.f);
    }
    /* the library stays: some leave threads or thread-locals behind that point into it */
    free(p->mem);
    free(p);
}

static void moment(plug *p, float bpm, int frames) {
    struct VstTimeInfo *t = &p->time;
    t->samplePos = p->at, t->sampleRate = p->rate, t->tempo = bpm, t->ppqPos = p->beat;
    t->barStartPos = floor(p->beat / 4.0) * 4.0;
    t->timeSigNumerator = t->timeSigDenominator = 4;
    t->flags = kVstTransportPlaying | kVstPpqPosValid | kVstTempoValid | kVstBarsValid | kVstTimeSigValid;
    p->at += frames, p->beat += frames * (double)bpm / (60.0 * p->rate);
}

/* Open the plugin in a library and get it ready to play its `program`. A number, or -1 with why. */
PK_EXPORT int pk_mpc_open(const char *path, int program, float rate, int block, char *why, int room) {
    int slot = -1;
    if (why && room) why[0] = 0;
#define FAIL(...) do { if (why) snprintf(why, (size_t)room, __VA_ARGS__); if (p) plug_close(p); opening = NULL; return -1; } while (0)
    plug *p = (plug *)calloc(1, sizeof(plug));
    if (!p) return -1;
    p->rate = rate, p->block = block < 128 ? 128 : block, p->bpm = 120.f;
    moment(p, 120.f, 0);
    const char *wrong = NULL;
    const entry start = way_in(path, &p->lib, &wrong);
    if (!start) FAIL("%s", wrong ? wrong : "it can't be opened");
    opening = p;
    struct AEffect *fx = start(host);
    if (!fx || fx->magic != kEffectMagic || !fx->dispatcher || !fx->processReplacing || !fx->setParameter || !fx->getParameter)
        FAIL("it didn't start");
    p->fx = fx, fx->user = p;
    p->ins = fx->numInputs < 0 ? 0 : fx->numInputs, p->outs = fx->numOutputs;
    if (p->ins > PINS || p->outs < 1 || p->outs > PINS) FAIL("it has %d inputs and %d outputs", p->ins, p->outs);
    const int pins = p->ins > p->outs ? p->ins : p->outs;
    p->mem = (float *)calloc((size_t)(pins * p->block), sizeof(float));
    if (!p->mem) FAIL("there's no memory left");
    for (int i = 0; i < pins; i++) { /* in place: an input and the output of its number are one buffer */
        if (i < p->ins) p->in[i] = p->mem + i * p->block;
        if (i < p->outs) p->out[i] = p->mem + i * p->block;
    }
    tell(p, effSetSampleRate, 0, 0, NULL, rate);
    tell(p, effSetBlockSize, 0, p->block, NULL, 0.f);
    tell(p, effOpen, 0, 0, NULL, 0.f);
    if (fx->numPrograms > 0) {
        const int n = program < 0 ? 0 : program >= fx->numPrograms ? fx->numPrograms - 1 : program;
        tell(p, effBeginSetProgram, 0, 0, NULL, 0.f);
        tell(p, effSetProgram, 0, n, NULL, 0.f);
        tell(p, effEndSetProgram, 0, 0, NULL, 0.f);
    }
    tell(p, effSetSampleRate, 0, 0, NULL, rate);
    tell(p, effSetBlockSize, 0, p->block, NULL, 0.f);
    tell(p, effMainsChanged, 0, 1, NULL, 0.f);
    tell(p, effStartProcess, 0, 0, NULL, 0.f);
    opening = NULL;
    for (int i = 0; i < PLUGINS && slot < 0; i++) {
        plug *none = NULL;
        if (atomic_compare_exchange_strong(&table[i], &none, p)) slot = i;
    }
    if (slot < 0) FAIL("too many are open");
    return slot;
#undef FAIL
}

static plug *plug_at(int n) { return n >= 0 && n < PLUGINS ? atomic_load(&table[n]) : NULL; }

/* About one that's open and not in a module: 0 controls, 1 programs, 2 inputs, 3 outputs, 4 it's an instrument, 5 its id */
PK_EXPORT int pk_mpc_about(int n, int what) {
    plug *p = plug_at(n);
    if (!p) return -1;
    const int is[] = {p->fx->numParams, p->fx->numPrograms, p->ins, p->outs, (p->fx->flags & effFlagsIsSynth) != 0, p->fx->uniqueID};
    return what >= 0 && what < 6 ? is[what] : -1;
}
/* Its words: 0 its name, 1 its maker, 2 a control's name, 3 what a control says now, 4 its unit, 5 a program's name */
PK_EXPORT int pk_mpc_words(int n, int what, int index, char *out, int room) {
    plug *p = plug_at(n);
    char b[1024] = {0}; /* they're told 8 or 24 letters, and many take more */
    if (!p || !out || room < 1) return -1;
    static const int ops[] = {effGetEffectName, effGetVendorString, effGetParamName, effGetParamDisplay, effGetParamLabel, effGetProgramNameIndexed};
    if (what < 0 || what > 5) return -1;
    tell(p, ops[what], index, what == 5 ? -1 : 0, b, 0.f);
    b[sizeof b - 1] = 0;
    snprintf(out, (size_t)room, "%s", b);
    return 0;
}
PK_EXPORT float pk_mpc_get(int n, int i) {
    plug *p = plug_at(n);
    return p && i >= 0 && i < p->fx->numParams ? p->fx->getParameter(p->fx, i) : 0.f;
}
PK_EXPORT void pk_mpc_set(int n, int i, float x) {
    plug *p = plug_at(n);
    if (p && i >= 0 && i < p->fx->numParams) p->fx->setParameter(p->fx, i, x);
}
PK_EXPORT void pk_mpc_program(int n, int program) {
    plug *p = plug_at(n);
    if (p && program >= 0 && program < p->fx->numPrograms) tell(p, effSetProgram, 0, program, NULL, 0.f);
}
PK_EXPORT void pk_mpc_close(int n) {
    if (n >= 0 && n < PLUGINS) plug_close(atomic_exchange(&table[n], NULL));
}
/* Close what modules have finished with. Not on the audio thread. */
PK_EXPORT int pk_mpc_sweep(void) {
    plug *p = atomic_exchange(&done, NULL);
    int n = 0;
    for (plug *next; p; p = next, n++) next = p->next, plug_close(p);
    return n;
}

/* ---- the modules ---- */
typedef struct mpc {
    const pk_ctx *ctx;
    plug *p;
    int effect, waiting;
    float value[CONTROLS], peak;
    struct VstMidiEvent notes[NOTES];
    struct { VstInt32 n; VstIntPtr reserved; struct VstEvent *at[NOTES]; } list;
    unsigned char held[128];
} mpc;

static void *make(const pk_ctx *ctx, int effect) {
    mpc *m = (mpc *)calloc(1, sizeof(mpc));
    if (!m) return NULL;
    m->ctx = ctx, m->effect = effect;
    for (int i = 0; i < CONTROLS; i++) m->value[i] = -1.f;
    for (int i = 0; i < NOTES; i++) m->list.at[i] = (struct VstEvent *)&m->notes[i];
    return m;
}
static void *mpc_create(const pk_ctx *ctx) { return make(ctx, 0); }
static void *mpcfx_create(const pk_ctx *ctx) { return make(ctx, 1); }
static void mpc_destroy(void *self) {
    plug_close(((mpc *)self)->p);
    free(self);
}
static void mpc_midi(mpc *m, int status, int a, int b) {
    if (m->waiting >= NOTES) return;
    struct VstMidiEvent *e = &m->notes[m->waiting++];
    memset(e, 0, sizeof *e);
    e->type = kVstMidiType, e->byteSize = sizeof *e;
    e->midiData[0] = (char)status, e->midiData[1] = (char)(a & 127), e->midiData[2] = (char)(b & 127);
}
static void mpc_reset(void *self) {
    mpc *m = (mpc *)self;
    m->waiting = 0;
    memset(m->held, 0, sizeof m->held);
    if (m->p) { /* suspend and resume: what a host does to clear a plugin's tails */
        tell(m->p, effMainsChanged, 0, 0, NULL, 0.f);
        tell(m->p, effMainsChanged, 0, 1, NULL, 0.f);
        m->p->beat = m->p->at = 0;
    }
}
static void mpc_set(void *self, int i, float v) {
    mpc *m = (mpc *)self;
    if (i < 0 || i >= CONTROLS || v == m->value[i]) return;
    m->value[i] = v;
    if (v >= 0.f && m->p && i < m->p->fx->numParams) m->p->fx->setParameter(m->p->fx, i, v / FULL);
}
static void mpc_event(void *self, const pk_event *ev) {
    mpc *m = (mpc *)self;
    const int n = ev->note & 127;
    if (ev->type == PK_EV_NOTE_ON) {
        int v = (int)(ev->value * 127.f + .5f);
        mpc_midi(m, 0x90, n, v < 1 ? 1 : v > 127 ? 127 : v), m->held[n] = 1;
    } else if (ev->type == PK_EV_NOTE_OFF) mpc_midi(m, 0x80, n, 64), m->held[n] = 0;
    else if (ev->type == PK_EV_BEND || ev->type == PK_EV_NOTE_BEND) { /* one wheel, two semitones either way */
        int w = 8192 + (int)(ev->value * 4096.f);
        w = w < 0 ? 0 : w > 16383 ? 16383 : w;
        mpc_midi(m, 0xe0, w & 127, w >> 7);
    } else if (ev->type == PK_EV_PRESSURE && ev->note < 0) mpc_midi(m, 0xd0, (int)(ev->value * 127.f), 0);
    else if (ev->type == PK_EV_ALL_OFF) {
        for (int i = 0; i < 128; i++)
            if (m->held[i]) mpc_midi(m, 0x80, i, 64), m->held[i] = 0;
        mpc_midi(m, 0xb0, 123, 0);
    }
}
static void mpc_process(void *self, float *io, int frames) {
    mpc *m = (mpc *)self;
    plug *p = m->p;
    if (!p) {
        m->waiting = 0;
        return;
    }
    const float bpm = m->ctx->bpm > 1.f ? m->ctx->bpm : 120.f;
    float peak = 0.f;
    while (frames > 0) {
        const int n = frames < p->block ? frames : p->block;
        for (int i = 0; i < p->ins || i < p->outs; i++) memset(p->mem + i * p->block, 0, sizeof(float) * (size_t)n);
        if (m->effect && p->ins == 1)
            for (int i = 0; i < n; i++) p->in[0][i] = .5f * (io[2 * i] + io[2 * i + 1]);
        else if (m->effect && p->ins > 1)
            for (int i = 0; i < n; i++) p->in[0][i] = io[2 * i], p->in[1][i] = io[2 * i + 1];
        moment(p, bpm, n);
        if (!m->effect) {
            m->list.n = m->waiting;
            tell(p, effProcessEvents, 0, 0, &m->list, 0.f);
            m->waiting = 0;
        }
        p->fx->processReplacing(p->fx, p->in, p->out, n);
        const float *l = p->out[0], *r = p->out[p->outs > 1];
        for (int i = 0; i < n; i++) {
            float a = l[i], b = r[i];
            if (!(a > -16.f && a < 16.f)) a = 0.f; /* not a number, or run away: not through the speakers */
            if (!(b > -16.f && b < 16.f)) b = 0.f;
            const float x = fabsf(a) > fabsf(b) ? fabsf(a) : fabsf(b);
            if (x > peak) peak = x;
            if (m->effect) io[2 * i] = a, io[2 * i + 1] = b;
            else io[2 * i] += a, io[2 * i + 1] += b;
        }
        io += 2 * n, frames -= n;
    }
    m->peak = peak;
}
static int mpc_load(void *self, const float *b, int n, float rate) {
    mpc *m = (mpc *)self;
    (void)rate;
    if (!b || n < 2 || b[0] != MARK) return -1;
    const int which = (int)b[1];
    plug *p = which < 0 ? NULL : which < PLUGINS ? atomic_exchange(&table[which], NULL) : NULL;
    if (which >= 0 && !p) return -1;
    plug *was = m->p;
    m->p = p, m->waiting = 0;
    memset(m->held, 0, sizeof m->held);
    for (int i = 0; p && i < CONTROLS && i < p->fx->numParams; i++)
        if (m->value[i] >= 0.f) p->fx->setParameter(p->fx, i, m->value[i] / FULL);
    if (was) {
        was->next = atomic_load(&done);
        while (!atomic_compare_exchange_weak(&done, &was->next, was)) {}
    }
    return 0;
}
static float mpc_readout(void *self, int what) {
    mpc *m = (mpc *)self;
    return what == 0 ? (float)(m->p != NULL) : what == 1 ? m->peak : 0.f;
}

const pk_module_desc *pk_module_entry(int index) {
    static pk_module_desc d[2];
    static pk_param_info info[CONTROLS];
    static char ids[CONTROLS][6];
    if (index < 0 || index > 1) return NULL;
    if (!d[0].abi) {
        for (int i = 0; i < CONTROLS; i++) {
            snprintf(ids[i], sizeof ids[i], "c%d", i);
            info[i] = (pk_param_info){ids[i], ids[i], "", -1.f, FULL, -1.f, PK_PARAM_STEPPED};
        }
        d[1] = (pk_module_desc){PK_ABI_VERSION, "mpcfx", "MPC effect", PK_EFFECT, CONTROLS, info, mpcfx_create, mpc_destroy, mpc_reset,
                                mpc_set, mpc_process, mpc_load, mpc_readout, NULL};
        d[0] = d[1];
        d[0].id = "mpc", d[0].name = "MPC instrument", d[0].kind = PK_SOURCE, d[0].create = mpc_create, d[0].event = mpc_event;
    }
    return &d[index];
}
