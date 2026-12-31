/* Exact whole-stem timing for mapped RIFF PCM. No mutable source buffers.
   One input frame holds all channels. Only digital silence may be removed.
   Caller owns the temporary file and publishes only after a second, mapped
   verification pass. No alignment assumptions on chunk offsets. */
#include <stddef.h>
#include <string.h>
#include "fast.h"

typedef struct {
    size_t offset, size, pad, frames;
    unsigned rate, channels, bits, block;
} CWLayout;

typedef struct {
    size_t head, tail;  /* Counts of completely silent frames. */
} CWEdges;

static unsigned cw_le16(const unsigned char *p) {
    return (unsigned)p[0] | ((unsigned)p[1] << 8);
}

static unsigned cw_le32(const unsigned char *p) {
    return cw_le16(p) | (cw_le16(p + 2) << 16);
}

static void cw_put32(unsigned char *p, size_t v) {
    p[0] = (unsigned char)v;
    p[1] = (unsigned char)(v >> 8);
    p[2] = (unsigned char)(v >> 16);
    p[3] = (unsigned char)(v >> 24);
}

static const char *cw_format(const unsigned char *p, size_t size, CWLayout *w) {
    static const unsigned char pcm_guid[16] = {
        1,0,0,0, 0,0,16,0, 128,0,0,170, 0,56,155,113
    };
    unsigned tag, mask, count, valid;
    if (size < 16) return "WAV_FMT";
    tag = cw_le16(p);
    w->channels = cw_le16(p + 2);
    w->rate = cw_le32(p + 4);
    w->block = cw_le16(p + 12);
    w->bits = cw_le16(p + 14);
    if (tag == 0xfffe) {
        if (size != 40 || memcmp(p + 24, pcm_guid, 16)) return "NEED_PORTABLE";
        valid = cw_le16(p + 18);
        mask = cw_le32(p + 20);
        count = 0;
        while (mask) { mask &= mask - 1; ++count; }
        if (cw_le16(p + 16) != 22 || !valid || valid > w->bits ||
            (count && count != w->channels)) return "WAV_LAYOUT";
    } else if (tag != 1 || !(size == 16 || (size == 18 && !cw_le16(p + 16)))) {
        return "NEED_PORTABLE";
    }
    if (w->channels > 32 || !(w->bits == 8 || w->bits == 16 ||
                              w->bits == 24 || w->bits == 32)) return "NEED_PORTABLE";
    if (!w->channels || !w->rate || w->block != w->channels * (w->bits / 8) ||
        (unsigned long long)w->rate * w->block != cw_le32(p + 8)) return "WAV_FMT";
    return NULL;
}

static const char *cw_parse(const unsigned char *p, size_t n, CWLayout *w) {
    size_t pos = 12;
    int have_fmt = 0, have_data = 0;
    if (!p || n < 12) return "WAV_TRUNCATED";
    if (memcmp(p, "RIFF", 4) || memcmp(p + 8, "WAVE", 4)) return "NEED_PORTABLE";
    if (n - 8 != cw_le32(p + 4)) return "WAV_SIZE";
    while (pos < n) {
        const unsigned char *tag;
        size_t size, pad;
        if (n - pos < 8) return "WAV_TRUNCATED";
        tag = p + pos;
        size = cw_le32(tag + 4);
        pos += 8;
        if (size > n - pos) return "WAV_TRUNCATED";
        /* Some encoders omit a final odd data chunk's pad byte. */
        pad = (size & 1) && size < n - pos;
        if (!memcmp(tag, "fmt ", 4)) {
            const char *err;
            if (have_fmt) return "WAV_FMT";
            err = cw_format(p + pos, size, w);
            if (err) return err;
            have_fmt = 1;
        } else if (!memcmp(tag, "data", 4)) {
            if (!have_fmt || have_data || !size || size % w->block) return "WAV_DATA";
            w->offset = pos;
            w->size = size;
            w->pad = pad;
            w->frames = size / w->block;
            have_data = 1;
        } else if (!memcmp(tag, "LIST", 4)) {
            if (size < 4 || memcmp(p + pos, "INFO", 4)) return "NEED_PORTABLE";
        } else if (memcmp(tag, "JUNK", 4) && memcmp(tag, "PAD ", 4) &&
                   memcmp(tag, "FLLR", 4)) {
            /* Unknown chunks can carry timeline-dependent metadata. */
            return "NEED_PORTABLE";
        }
        pos += size + pad;
    }
    return have_data ? NULL : "WAV_DATA";
}

/* Search from one edge. Skip neutral blocks, then halve the search width.
   A scan stops at the first non-neutral byte, even inside a 24-bit sample. */
static size_t cw_silent_slice(const unsigned char *pcm, size_t n, int reverse,
                              const unsigned char *neutral, size_t width) {
    size_t count = 0;
    if (!n || pcm[reverse ? n - 1 : 0] != neutral[0]) return 0;
    while (width) {
        while (width <= n - count) {
            size_t at = reverse ? n - count - width : count;
            if (memcmp(pcm + at, neutral, width)) break;
            count += width;
        }
        width >>= 1;
    }
    return count;
}

static int cw_silent_bytes(const unsigned char *pcm, size_t n, int reverse,
                           const unsigned char *neutral, size_t width, size_t *result) {
    size_t count = 0;
    while (count < n) {
        size_t step = n-count > CG_SLICE ? CG_SLICE : n-count;
        size_t delta;
        CGSpan span;
        if (!cg_span(pcm + (reverse ? n-count-step : count), step, &span)) return 0;
        delta = cw_silent_slice(span.ptr, step, reverse, neutral, width);
        cg_release(&span);
        count += delta;
        if (delta != step) break;
    }
    *result = count;
    return 1;
}

static int cw_same(const unsigned char *a, const unsigned char *b, size_t n) {
    if (n <= 4096) return !memcmp(a,b,n);
    while (n) {
        CGSpan x, y;
        int equal;
        size_t step = n > CG_SLICE ? CG_SLICE : n;
        if (!cg_span(a, step, &x)) return 0;
        if (!cg_span(b, step, &y)) { cg_release(&x); return 0; }
        equal = !memcmp(x.ptr, y.ptr, step);
        cg_release(&x);
        cg_release(&y);
        if (!equal) return 0;
        a += step;
        b += step;
        n -= step;
    }
    return 1;
}

static int cw_measure(const unsigned char *src, const CWLayout *w,
                      const unsigned char *neutral, size_t width, CWEdges *e) {
    const unsigned char *pcm = src + w->offset;
    size_t head, tail;
    if (!cw_silent_bytes(pcm, w->size, 0, neutral, width, &head)) return 0;
    if (head == w->size) tail = head;
    else if (!cw_silent_bytes(pcm, w->size, 1, neutral, width, &tail)) return 0;
    e->head = head / w->block;
    e->tail = tail / w->block;
    return 1;
}

static int cw_pad(CGFile *f, const unsigned char *neutral, size_t width, size_t bytes) {
    while (bytes) {
        size_t m = bytes < width ? bytes : width;
        if (!cg_write(f, neutral, m)) return 0;
        bytes -= m;
    }
    return 1;
}

static int cw_header(CGFile *f, const unsigned char *src, size_t offset,
                     size_t size, size_t length) {
    unsigned char buf[256];
    if (offset <= sizeof buf) {
        memcpy(buf, src, offset);
        cw_put32(buf + 4, length - 8);
        cw_put32(buf + offset - 4, size);
        return cg_write(f, buf, offset);
    }
    memcpy(buf, src, 4);
    cw_put32(buf + 4, length - 8);
    cw_put32(buf + 8, size);
    return cg_write(f, buf, 8) && cg_write(f, src + 8, offset - 12) &&
           cg_write(f, buf + 8, 4);
}

const char *cg_wave(const unsigned char *src, size_t n, long long ticks,
                    int resize, const unsigned char *out, size_t out_n,
                    CGFile *f, CGResult *r) {
    static unsigned char zero[65536];  /* zero-initialized, never written */
    unsigned char unsigned8[1024], pad_byte;
    const unsigned char *neutral = zero, *kept;
    size_t width = sizeof zero;
    size_t advance, delay, cut, lead, trail, copy_bytes, frames, size, pad;
    size_t old_end, trailer, length;
    CWLayout w;
    CWEdges edges;
    const char *err;
    if (!r || (!!f == !!out) || (resize != 0 && resize != 1)) return "WAV_MODE";
    err = cw_parse(src, n, &w);
    if (err) return err;
    if (!ticks) return "ZERO_MOVE";
    /* Bound before negation, addition and multiplication, including LLONG_MIN. */
    if (ticks <= -(long long)w.frames || (!resize && ticks >= (long long)w.frames))
        return "WAV_SHIFT_RANGE";
    if (ticks > 0 && (unsigned long long)ticks > 0xffffffffULL / w.block)
        return "WAV_RIFF_OVERFLOW";
    advance = ticks < 0 ? (size_t)(-ticks) : 0;
    delay = ticks > 0 ? (size_t)ticks : 0;
    cut = resize ? 0 : delay;
    lead = delay * w.block;
    trail = resize ? 0 : advance * w.block;
    kept = src + w.offset + advance * w.block;
    copy_bytes = (w.frames - advance - cut) * w.block;
    frames = resize ? w.frames + delay - advance : w.frames;
    size = frames * w.block;
    pad = resize ? (size & 1) : w.pad;
    pad_byte = (unsigned char)(pad && !resize ? src[w.offset + w.size] : 0);
    old_end = w.offset + w.size + w.pad;
    trailer = n - old_end;
    length = w.offset + size + pad + trailer;
    if (size > 0xffffffffULL || length - 8 > 0xffffffffULL) return "WAV_RIFF_OVERFLOW";
    if (length > n + 128000000ULL) return "WAV_GROWTH_LIMIT";

    if (w.bits == 8) {
        memset(unsigned8, 128, sizeof unsigned8);
        neutral = unsigned8;
        width = sizeof unsigned8;
    }
    if (!cw_measure(src, &w, neutral, width, &edges)) return "MEDIA_IO";
    if (advance > edges.head || cut > edges.tail) return "NON_SILENT_TRIM";
    r->before = (long long)w.frames;
    r->count = r->after = (long long)frames;
    r->rate = w.rate;
    r->channels = w.channels;
    r->bits = w.bits;
    r->ticks = ticks;
    r->signal = edges.head != w.frames;
    r->measured = 0;  /* A silent signal has no observable delay. */
    r->moved = 0;

    if (f) {
        if (!cw_header(f, src, w.offset, size, length) ||
            !cw_pad(f, neutral, width, lead) ||
            !cg_write(f, kept, copy_bytes) ||
            !cw_pad(f, neutral, width, trail) ||
            (pad && !cg_write(f, &pad_byte, 1)) ||
            (trailer && !cg_write(f, src + old_end, trailer))) return "MEDIA_IO";
    } else {
        CWLayout dest;
        CWEdges observed;
        size_t new_end;
        long long measured, last_delta;
        if (out_n != length || cw_parse(out, out_n, &dest)) return "WAV_READBACK";
        new_end = dest.offset + dest.size + dest.pad;
        if (dest.offset != w.offset || dest.size != size || dest.pad != pad ||
            dest.frames != frames || !cw_same(src + 8, out + 8, w.offset - 12) ||
            (pad && out[new_end - 1] != pad_byte) ||
            (trailer && !cw_same(src + old_end, out + new_end, trailer))) return "WAV_READBACK";
        if (!cw_same(kept, out + dest.offset + lead, copy_bytes)) return "WAV_BYTES";
        if (!cw_measure(out, &dest, neutral, width, &observed)) return "MEDIA_IO";
        if (!r->signal) return observed.head == frames ? NULL : "WAV_PADDING";
        if (observed.head == frames) return "WAV_ALIGNMENT";
        measured = (long long)observed.head - (long long)edges.head;
        last_delta = (long long)(frames - observed.tail) - (long long)(w.frames - edges.tail);
        if (measured != ticks || measured != last_delta) return "WAV_ALIGNMENT";
        r->measured = measured;
    }
    return NULL;
}
