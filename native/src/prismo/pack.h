/* pack.h -- several recordings and where each plays, handed over in one load_sample buffer
 * (pocketry/prismo/recorded.py writes them):
 *
 *   [0] the magic number   [1] sounds   [2] places
 *   a sound:  its first float, as two numbers (whole 65536s, then the rest), frames, channels, rate
 *   a place:  PACK_PLACE numbers, whose meaning is the module's
 *   then every sound's audio, interleaved
 *   then whatever more the module takes
 */
#ifndef PK_PACK_H
#define PK_PACK_H

#define PACK_SOUND 5
#define PACK_PLACE 24
typedef struct {
    const float *data;
    int frames, channels;
    float rate;
} pack_sound;

/* 0 if the buffer is a whole pack of this kind */
static int pack_check(const float *b, int n, float magic, int *sounds, int *places) {
    if (!b || n < 3 || b[0] != magic || b[1] < 0.f || b[1] > 4096.f || b[2] < 0.f || b[2] > 4096.f) return -1;
    *sounds = (int)b[1], *places = (int)b[2];
    const long long head = 3 + (long long)*sounds * PACK_SOUND + (long long)*places * PACK_PLACE;
    if (head > n) return -1;
    for (int i = 0; i < *sounds; i++) {
        const float *r = b + 3 + i * PACK_SOUND;
        const long long at = (long long)r[0] * 65536 + (long long)r[1], count = (long long)r[2] * (long long)r[3];
        if (at < 0 || r[2] < 1.f || (r[3] != 1.f && r[3] != 2.f) || r[4] < 1000.f || head + at + count > n) return -1;
    }
    return 0;
}
static pack_sound pack_get(const float *b, int sounds, int places, int i) {
    const float *r = b + 3 + i * PACK_SOUND;
    const float *audio = b + 3 + sounds * PACK_SOUND + places * PACK_PLACE;
    return (pack_sound){audio + (long long)r[0] * 65536 + (long long)r[1], (int)r[2], (int)r[3], r[4]};
}
/* What comes after the audio, and how many numbers it is. */
static inline const float *pack_more(const float *b, int n, int sounds, int places, int *count) {
    const float *end = b + 3 + sounds * PACK_SOUND + places * PACK_PLACE;
    for (int i = 0; i < sounds; i++) {
        const pack_sound s = pack_get(b, sounds, places, i);
        const float *past = s.data + (long long)s.frames * s.channels;
        if (past > end) end = past;
    }
    *count = (int)(b + n - end);
    return end;
}
static const float *pack_place(const float *b, int sounds, int i) {
    return b + 3 + sounds * PACK_SOUND + i * PACK_PLACE;
}
#endif
