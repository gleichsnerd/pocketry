/* sampled.c -- Prismo Sampler (library pk_sampled): Prismo's multisampling instrument
 * (prismo-sampler/, GPL-3.0-or-later) played as a Pocketry module.
 *
 * Recordings, mono or stereo, each on the keys and the strengths it's for, looped or not.
 * Its controls are the sampler's own, by the sampler's own ids (docs in prismo-sampler/).
 * load_sample takes a pack (pack.h, magic 7420) whose places are zones:
 *   sound, root, lowest key, highest, softest, hardest, first frame, last (0: its end), loop (0..3), loop from, loop
 *   to, loop fade, pitch follows the key (0..1), one shot, gain (dB), choke group, pan, round robin group, its turn
 *   in it (from 1), tuning (semitones), keys it fades in over, keys it fades out over, strengths it fades in over, and out
 * After the audio, for each place, how many numbers there are of the rest a font says of it (prismo_font_numbers), and those:
 * its envelopes, vibrato, what the wheel and the pedals do to it. A pack can leave all of that out.
 * or a plain mono sound, which plays across every key from middle C. An empty pack empties it.
 *
 * readouts: 0 voices sounding, 1 the zone last played, 2 the loudest sample of the last block.
 */
#include "pocketry.h"
#include "pack.h"
#include "prismo_fonts.h"
#include "prismo_sampler.h"

#include <string.h>

#define MAGIC 7420.f
#define MOST 40
static pk_param_info table[MOST];
static char choices[MOST][96];

static void *sampled_create(const pk_ctx *ctx) { return prismo_sampler_new(ctx->sample_rate, ctx->max_block); }
static void sampled_destroy(void *self) { prismo_sampler_free((prismo_sampler *)self); }
static void sampled_reset(void *self) { prismo_sampler_reset((prismo_sampler *)self); }
static void sampled_set_param(void *self, int i, float v) { prismo_sampler_set((prismo_sampler *)self, i, v); }
static void sampled_process(void *self, float *io, int frames) {
    prismo_sampler *s = (prismo_sampler *)self;
    if (prismo_sampler_readout(s, PRISMO_SAMPLER_READ_VOICES) > 0.f) prismo_sampler_render_add(s, io, frames);
}
static float sampled_readout(void *self, int what) {
    return what >= 0 && what < 3 ? prismo_sampler_readout((prismo_sampler *)self, what) : 0.f;
}
static void sampled_event(void *self, const pk_event *ev) {
    prismo_sampler *s = (prismo_sampler *)self;
    if (ev->type == PK_EV_NOTE_ON) {
        prismo_sampler_tune(s, ev->note, 0.f); /* a bend was the last note's, not this one's */
        prismo_sampler_note_on(s, ev->note, ev->value);
    }
    else if (ev->type == PK_EV_NOTE_OFF) prismo_sampler_note_off(s, ev->note);
    else if (ev->type == PK_EV_BEND) prismo_sampler_pitch_bend(s, ev->value);
    else if (ev->type == PK_EV_NOTE_BEND) prismo_sampler_tune(s, ev->note, ev->value);
    else if (ev->type == PK_EV_CONTROL && ev->note >= 0 && ev->note < 128) prismo_sampler_control(s, ev->note, ev->value);
    else if (ev->type == PK_EV_PRESSURE && ev->note < 0) prismo_sampler_control(s, PRISMO_SAMPLER_FROM_PRESSURE, ev->value);
    else if (ev->type == PK_EV_ALL_OFF) prismo_sampler_cut(s); /* those that play to their end, too */
}

/* The controllers as they are before anybody's moved them. */
static void let_go(prismo_sampler *s) {
    for (int i = 0; i <= PRISMO_SAMPLER_FROM_PRESSURE; i++)
        prismo_sampler_control(s, i, i == 7 || i == 11 ? 1.f : i == 8 || i == 10 ? .5f : 0.f);
}

static int dress(prismo_sampler *s, const float *more, int left, int places) {
    for (int i = 0; i < places && left > 0; i++) {
        const int count = more[0] >= 0.f && more[0] < (float)left ? (int)more[0] : -1;
        if (count < 0 || (count && prismo_font_dress(s, i, more + 1, count))) return -1;
        more += 1 + count, left -= 1 + count;
    }
    return 0;
}

static int sampled_load(void *self, const float *b, int n, float rate) {
    prismo_sampler *s = (prismo_sampler *)self;
    int sounds, places;
    prismo_sampler_zone z;
    if (!b || n < 1) return -1;
    let_go(s);
    if (pack_check(b, n, MAGIC, &sounds, &places)) {
        if (b[0] == MAGIC) return -1;
        prismo_sampler_clear(s);
        const int id = prismo_sampler_add_sample(s, b, n, 1, rate);
        if (id < 0) return -1;
        prismo_sampler_zone_init(&z, id);
        return prismo_sampler_add_zone(s, &z) < 0 ? -1 : 0;
    }
    prismo_sampler_clear(s);
    for (int i = 0; i < sounds; i++) {
        const pack_sound p = pack_get(b, sounds, places, i);
        if (prismo_sampler_add_sample(s, p.data, p.frames, p.channels, p.rate) < 0) return -1;
    }
    for (int i = 0; i < places; i++) {
        const float *r = pack_place(b, sounds, i);
        prismo_sampler_zone_init(&z, (int)r[0]);
        z.root = r[1], z.key_lo = r[2], z.key_hi = r[3], z.vel_lo = r[4], z.vel_hi = r[5];
        z.start = (int)r[6], z.end = (int)r[7], z.loop_mode = (int)r[8], z.loop_start = (int)r[9], z.loop_end = (int)r[10];
        z.loop_fade = (int)r[11], z.key_track = r[12], z.one_shot = (int)r[13], z.gain_db = r[14], z.choke_group = (int)r[15];
        z.pan = r[16], z.rr_group = (int)r[17], z.rr_slot = (int)r[18], z.tune = r[19];
        z.key_fade_lo = r[20], z.key_fade_hi = r[21], z.vel_fade_lo = r[22], z.vel_fade_hi = r[23];
        if (prismo_sampler_add_zone(s, &z) < 0) return -1;
    }
    if (sounds) {
        int left;
        const float *more = pack_more(b, n, sounds, places, &left);
        if (dress(s, more, left, places)) return -1;
        prismo_sampler_all_sound_off(s); /* a pedal put where it begins isn't one that's pressed */
    }
    return 0;
}

const pk_module_desc *pk_module_entry(int index) {
    static pk_module_desc d;
    if (index != 0) return NULL;
    if (!d.abi) {
        const int count = prismo_sampler_param_count();
        if (count > MOST) return NULL;
        for (int i = 0; i < count; i++) {
            const prismo_sampler_param *p = prismo_sampler_param_info(i);
            const char *unit = p->unit;
            int flags = 0;
            if (p->choices > 0) {
                for (int k = 0; k < p->choices; k++) {
                    if (k) strncat(choices[i], "|", sizeof choices[i] - strlen(choices[i]) - 1);
                    strncat(choices[i], p->choice_names[k], sizeof choices[i] - strlen(choices[i]) - 1);
                }
                unit = choices[i], flags = PK_PARAM_STEPPED;
            } else if (!strcmp(p->id, "polyphony")) flags = PK_PARAM_STEPPED;
            else if (!strcmp(p->id, "cutoff")) flags = PK_PARAM_LOG;
            table[i] = (pk_param_info){p->id, p->label, unit, p->min, p->max, p->def, flags};
        }
        d = (pk_module_desc){PK_ABI_VERSION, "sampled", "Prismo Sampler", PK_SOURCE, count, table, sampled_create, sampled_destroy,
                             sampled_reset, sampled_set_param, sampled_process, sampled_load, sampled_readout, sampled_event};
    }
    return &d;
}
