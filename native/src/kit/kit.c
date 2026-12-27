/* kit.c -- Prismo Kit (library pk_kit): Prismo's drum machine engine (prismo-kit/ and the
 * prismo-sampler/ it plays recordings with, GPL-3.0-or-later) played as a Pocketry module.
 *
 * Sixteen synthesized pads, played by notes 36 (the kick) to 51. The pads' controls are
 * p1_level, p1_tune ... p16_choke, in the engine's own units and at its starting kit's
 * values. Pocketry has its own sequencer and mixer, so the kit's are left alone.
 *
 * load_sample takes a pack of recordings (../sampled/pack.h, magic 7421), whose places are a pad's
 * layers: sound, pad (0..15), softest, hardest (0..1), its turn among those as hard (0: none). A pad
 * with recordings plays them in place of its own sound; an empty pack gives every pad its own back.
 *
 * readouts: 0..15 how hard a pad was last hit, falling away over a quarter second.
 */
#include "pocketry.h"
#include "prismo_kit.h"
#include "../sampled/pack.h"

#include <stdio.h>
#include <stdlib.h>

#define PADS PRISMO_KIT_PADS
static const struct {
    const char *id, *label, *unit; /* unit NULL: the engine's */
    int flags;
} pad_params[] = {
    {"level", "LEVEL", NULL, 0},       {"pan", "PAN", NULL, 0},
    {"tune", "TUNE", NULL, 0},         {"decay", "DECAY", NULL, PK_PARAM_LOG},
    {"tone", "TONE", NULL, 0},         {"snap", "SNAP", NULL, 0},
    {"filter", "FILTER", "OFF|LOW|HIGH|BAND", PK_PARAM_STEPPED},
    {"cutoff", "CUTOFF", NULL, PK_PARAM_LOG},
    {"resonance", "RESO", NULL, 0},    {"drive", "DRIVE", NULL, 0},
    {"vel_amp", "VEL", NULL, 0},       {"choke", "CHOKE", NULL, PK_PARAM_STEPPED},
};
#define EACH (int)(sizeof(pad_params) / sizeof(pad_params[0]))
#define COUNT (1 + PADS * (int)(sizeof(pad_params) / sizeof(pad_params[0])))

static pk_param_info table[COUNT];
static char ids[COUNT][16], labels[COUNT][20];
static int own_model[PADS]; /* what each pad plays when it has no recordings */
static int engine_index[sizeof(pad_params) / sizeof(pad_params[0])];

static void *kit_create(const pk_ctx *ctx) { return prismo_kit_new(ctx->sample_rate, ctx->max_block); }
static void kit_destroy(void *self) { prismo_kit_free((prismo_kit *)self); }
static void kit_reset(void *self) { prismo_kit_reset((prismo_kit *)self); }
static void kit_set_param(void *self, int i, float v) {
    if (i == 0) prismo_kit_set_by_id((prismo_kit *)self, "volume", v);
    else prismo_kit_pad_set((prismo_kit *)self, (i - 1) / EACH, engine_index[(i - 1) % EACH], v);
}
static void kit_process(void *self, float *io, int frames) { prismo_kit_render_add((prismo_kit *)self, io, frames); }
static float kit_readout(void *self, int what) {
    return what >= 0 && what < PADS ? prismo_kit_pad_activity((prismo_kit *)self, what) : 0.f;
}
static void kit_event(void *self, const pk_event *ev) {
    prismo_kit *k = (prismo_kit *)self;
    if (ev->type == PK_EV_NOTE_ON) prismo_kit_note_on(k, ev->note, ev->value);
    else if (ev->type == PK_EV_NOTE_OFF) prismo_kit_note_off(k, ev->note);
}

static int kit_load(void *self, const float *b, int n, float rate) {
    prismo_kit *k = (prismo_kit *)self;
    int sounds, places;
    (void)rate;
    if (pack_check(b, n, 7421.f, &sounds, &places)) return -1;
    prismo_kit_reset(k);
    for (int p = 0; p < PADS; p++) {
        prismo_kit_pad_clear_layers(k, p);
        if (prismo_kit_pad_model(k, p) != own_model[p]) prismo_kit_pad_set_model(k, p, own_model[p]);
    }
    for (int i = 0; i < places; i++) {
        const float *r = pack_place(b, sounds, i);
        if (r[0] < 0.f || (int)r[0] >= sounds) return -1;
        const pack_sound s = pack_get(b, sounds, places, (int)r[0]);
        if (prismo_kit_pad_add_layer(k, (int)r[1], s.data, s.frames, s.channels, s.rate, r[2], r[3], (int)r[4]) < 0) return -1;
    }
    return 0;
}

static int fill_table(void) {
    prismo_kit *k = prismo_kit_new(48000.f, 64); /* the starting kit's values are each control's default */
    if (!k) return -1;
    const prismo_kit_param *v = prismo_kit_param_info(prismo_kit_param_find("volume"));
    table[0] = (pk_param_info){"volume", "VOLUME", v->unit, v->min, v->max, v->def, 0};
    for (int j = 0; j < EACH; j++) engine_index[j] = prismo_kit_pad_param_find(pad_params[j].id);
    for (int p = 0; p < PADS; p++) own_model[p] = prismo_kit_pad_model(k, p);
    for (int p = 0; p < PADS; p++)
        for (int j = 0; j < EACH; j++) {
            int i = 1 + p * EACH + j;
            const prismo_kit_param *q = prismo_kit_pad_param_info(engine_index[j]);
            snprintf(ids[i], sizeof ids[i], "p%d_%s", p + 1, pad_params[j].id);
            snprintf(labels[i], sizeof labels[i], "%d %s", p + 1, pad_params[j].label);
            table[i] = (pk_param_info){ids[i], labels[i], pad_params[j].unit ? pad_params[j].unit : q->unit, q->min, q->max,
                                       prismo_kit_pad_get(k, p, engine_index[j]), pad_params[j].flags};
        }
    prismo_kit_free(k);
    return 0;
}

const pk_module_desc *pk_module_entry(int index) {
    static pk_module_desc d;
    if (index != 0) return NULL;
    if (!d.abi) {
        if (fill_table()) return NULL;
        d = (pk_module_desc){PK_ABI_VERSION, "kit", "Prismo Kit", PK_SOURCE, COUNT, table, kit_create, kit_destroy,
                             kit_reset, kit_set_param, kit_process, kit_load, kit_readout, kit_event};
    }
    return &d;
}
