/* stream.h -- streamed samples for engine.c (see pk_host in pocketry.h)
 *
 * The pool is a fixed number of blocks shared by every stream. A stream
 * knows, for each of its blocks, which pool slot holds it (or -1). The
 * audio thread (and the crew that makes channels beside it, all done before
 * its render is) only ever reads that table, stamps the slots it uses with
 * the frame it is rendering, and posts what it wants into a lock-free
 * ring; it never waits and never touches a file. pk_engine_stream_service,
 * on a thread of the caller's, takes the wants, reads blocks from disk into
 * slots nobody has used for a quarter of a second, and only then points the
 * table at them. A slot is taken from a block only once the audio thread has
 * stopped stamping it, and a reader holds a block for at most one process()
 * call, so the audio thread never reads a slot while it is refilled.
 *
 * Pinned blocks (the start of each sound) are read when the stream is added
 * and never leave: a sound starts at once, wherever its blocks are.
 */
#include <stdio.h>

#define ST_BLOCK 16384
#define ST_MAX 64
#define ST_WANTS 1024
#define ST_AHEAD 2 /* blocks asked for ahead of a reader */

typedef struct {
    FILE *file;
    int frames, nblocks, pinned; /* pinned: blocks */
    int head;                    /* the blocks pinned when it was added: its start, never let go */
    _Atomic int *slot_of;        /* per block: the pool slot holding it, or -1 */
    atomic_char *asked;          /* per block: wanted and not yet read */
    atomic_int live;
} st_stream;

typedef struct st_pool_s {
    int nslots, used;
    float *pool;
    int *owner, *owner_block;      /* control side: which stream and block each slot holds (-1: free) */
    char *pinned;                  /* control side */
    _Atomic uint64_t *touched;     /* audio thread: the frame each slot was last read at */
    st_stream s[ST_MAX];
    _Atomic int want[ST_WANTS];    /* stream * 1048576 + block, posted by the audio thread */
    atomic_uint want_head, want_tail;
    atomic_flag busy;              /* the control side: service and remove don't overlap */
    atomic_uint misses, reads;
    pk_host host;
} st_pool;

static void st_want(st_pool *p, int stream, int block) {
    st_stream *s = &p->s[stream];
    if (block < 0 || block >= s->nblocks) return;
    if (atomic_load_explicit(&s->slot_of[block], memory_order_acquire) >= 0) return;
    if (atomic_exchange_explicit(&s->asked[block], 1, memory_order_acq_rel)) return; /* already asked */
    /* any number of audio-side threads may ask (a module may render its voices on several):
     * each claims an entry, then fills it; the loader stops at one not filled yet (-1) */
    unsigned h = atomic_load_explicit(&p->want_head, memory_order_relaxed);
    do {
        unsigned t = atomic_load_explicit(&p->want_tail, memory_order_acquire);
        if (h - t >= ST_WANTS) { /* full: forget it, it will be asked for again */
            atomic_store_explicit(&s->asked[block], 0, memory_order_release);
            return;
        }
    } while (!atomic_compare_exchange_weak_explicit(&p->want_head, &h, h + 1, memory_order_acq_rel,
                                                    memory_order_relaxed));
    atomic_store_explicit(&p->want[h % ST_WANTS], stream * 1048576 + block, memory_order_release);
}

static int st_alloc(st_pool *p, int nslots) {
    p->pool = (float *)malloc(sizeof(float) * (size_t)nslots * ST_BLOCK);
    p->owner = (int *)malloc(sizeof(int) * (size_t)nslots);
    p->owner_block = (int *)malloc(sizeof(int) * (size_t)nslots);
    p->pinned = (char *)calloc((size_t)nslots, 1);
    p->touched = (_Atomic uint64_t *)calloc((size_t)nslots, sizeof(uint64_t));
    if (!p->pool || !p->owner || !p->owner_block || !p->pinned || !p->touched) return -1;
    for (int i = 0; i < nslots; i++) p->owner[i] = p->owner_block[i] = -1;
    p->nslots = nslots;
    return 0;
}
static void st_free(st_pool *p) {
    if (!p) return;
    for (int i = 0; i < ST_MAX; i++) {
        st_stream *s = &p->s[i];
        if (s->file) fclose(s->file);
        free((void *)s->slot_of);
        free((void *)s->asked);
    }
    free(p->pool);
    free(p->owner);
    free(p->owner_block);
    free(p->pinned);
    free((void *)p->touched);
    free(p);
}
static void st_lock(st_pool *p) {
    while (atomic_flag_test_and_set_explicit(&p->busy, memory_order_acquire)) pk_yield();
}
static void st_unlock(st_pool *p) { atomic_flag_clear_explicit(&p->busy, memory_order_release); }

/* read block `b` of stream `si` into slot `slot` and publish it */
static int st_fill(st_pool *p, int si, int b, int slot, uint64_t now) {
    st_stream *s = &p->s[si];
    float *dst = p->pool + (size_t)slot * ST_BLOCK;
    long first = (long)b * ST_BLOCK;
    int n = s->frames - (int)first < ST_BLOCK ? s->frames - (int)first : ST_BLOCK;
    if (fseek(s->file, first * (long)sizeof(float), SEEK_SET) != 0) return -1;
    size_t got = fread(dst, sizeof(float), (size_t)n, s->file);
    for (size_t i = got; i < ST_BLOCK; i++) dst[i] = 0.f;
    p->owner[slot] = si;
    p->owner_block[slot] = b;
    atomic_store_explicit(&p->touched[slot], now, memory_order_relaxed); /* new: not the first to go (it's wanted soon) */
    atomic_store_explicit(&s->slot_of[b], slot, memory_order_release); /* only now can the audio thread see it */
    atomic_fetch_add(&p->reads, 1);
    return 0;
}
/* a slot to fill: a free one, else the one longest unread, if nobody has read it for a quarter second */
static int st_victim(st_pool *p, uint64_t now, uint64_t grace) {
    int best = -1;
    uint64_t oldest = UINT64_MAX;
    for (int i = 0; i < p->nslots; i++) {
        if (p->owner[i] < 0) return i;
        if (p->pinned[i]) continue;
        uint64_t t = atomic_load_explicit(&p->touched[i], memory_order_acquire);
        if (t + grace > now) continue;
        if (t < oldest) oldest = t, best = i;
    }
    if (best >= 0) { /* unpublish first: from here no new reader can find it (the caller then waits
                      * out any render already under way, which may have found it just before) */
        st_stream *s = &p->s[p->owner[best]];
        atomic_store_explicit(&s->slot_of[p->owner_block[best]], -1, memory_order_seq_cst);
        p->owner[best] = p->owner_block[best] = -1;
    }
    return best;
}
