/* Whole-file SRT retiming. No transcoding, allocation or file-sized scratch.
   The verification pass parses both endpoints from the reopened output. */
#include "fast.h"

#define SRT_BYTES CG_SRT_BYTES
#define SRT_MAX_MS 3599999999999999LL
#define IS_NUM(ch) ((unsigned)((ch) - '0') < 10u)
#define IS_PAD(ch) ((ch) == ' ' || (ch) == '\t')

typedef unsigned char SrtByte;

typedef struct {
    const SrtByte *begin, *end;
    long long value;
} SrtTime;

typedef struct {
    const SrtByte *out;
    size_t size, pos;
    CGFile *file;
    long long ticks, measured;
} SrtStream;

/* Parse one 1-to-9 digit hour field followed by exactly :mm:ss,sss or :mm:ss.sss.
   No sentinel reads. Both input and output may end on a mapped page boundary. */
static int srt_time(const SrtByte *p, const SrtByte *end, SrtTime *result)
{
    const SrtByte *start = p;
    unsigned h = 0, m, s, ms;
    if (end - p < 11 || !IS_NUM(*p)) return 0;
    do {
        h = h * 10 + (*p++ - '0');
    } while (p - start < 9 && IS_NUM(*p));
    if (end - p < 10 || p[0] != ':' || p[3] != ':' ||
        (p[6] != ',' && p[6] != '.') ||
        (unsigned)(p[1] - '0') > 5 || !IS_NUM(p[2]) ||
        (unsigned)(p[4] - '0') > 5 || !IS_NUM(p[5]) ||
        !IS_NUM(p[7]) || !IS_NUM(p[8]) || !IS_NUM(p[9])) return 0;
    m = (p[1] - '0') * 10 + p[2] - '0';
    s = (p[4] - '0') * 10 + p[5] - '0';
    ms = (p[7] - '0') * 100 + (p[8] - '0') * 10 + p[9] - '0';
    result->begin = start;
    result->end = p + 10;
    result->value = h * 3600000LL + m * 60000 + s * 1000 + ms;
    return 1;
}

static int srt_timing(const SrtByte *p, const SrtByte *end, SrtTime *a, SrtTime *b)
{
    if (!srt_time(p, end, a)) return 0;
    p = a->end;
    while (p != end && IS_PAD(*p)) ++p;
    if (end - p < 3 || p[0] != '-' || p[1] != '-' || p[2] != '>') return 0;
    p += 3;
    while (p != end && IS_PAD(*p)) ++p;
    if (!srt_time(p, end, b)) return 0;
    /* SRT coordinates and other annotations can follow horizontal space. */
    return b->end == end || IS_PAD(*b->end);
}

/* Preserve the input's minimum hour width and the decimal separator. */
static const SrtByte *srt_format(SrtByte buf[19], const SrtTime *t, long long value)
{
    unsigned h = (unsigned)(value / 3600000LL);
    unsigned rem = (unsigned)(value - h * 3600000LL);
    unsigned m = rem / 60000, s = (rem / 1000) % 60, ms = rem % 1000;
    SrtByte *p = buf + 9;
    SrtByte *limit = buf + (19 - (t->end - t->begin));
    p[0] = ':';
    p[1] = '0' + m / 10;
    p[2] = '0' + m % 10;
    p[3] = ':';
    p[4] = '0' + s / 10;
    p[5] = '0' + s % 10;
    p[6] = t->end[-4];
    p[7] = '0' + ms / 100;
    p[8] = '0' + (ms / 10) % 10;
    p[9] = '0' + ms % 10;
    do {
        *--p = '0' + h % 10;
        h /= 10;
    } while (h || p > limit);
    return p;
}

/* One contiguous span covers all intervening BOM, index, arrow, annotation,
   text and line ending bytes. It must appear unchanged at the same cursor. */
static const char *srt_copy(SrtStream *io, const SrtByte *src, size_t len)
{
    if (len > SRT_BYTES - io->pos) return "SRT_SIZE";
    if (io->out) {
        if (len > io->size - io->pos ||
            (len && memcmp(io->out + io->pos, src, len))) return "SRT_NON_TIME_BYTES";
    } else if (len && !cg_write(io->file, src, len)) {
        return "WRITE_FAILED";
    }
    io->pos += len;
    return NULL;
}

static const char *srt_shift(SrtStream *io, const SrtTime *t)
{
    if (io->out) {
        SrtTime observed;
        size_t got, original = (size_t)(t->end - t->begin);
        if (!srt_time(io->out + io->pos, io->out + io->size, &observed))
            return "SRT_READBACK";
        got = (size_t)(observed.end - observed.begin);
        /* An expanded hour field must use the fewest possible digits. */
        if (got < original || (got > original && *observed.begin == '0') ||
            observed.end[-4] != t->end[-4]) return "SRT_READBACK";
        io->measured = observed.value - t->value;
        if (io->measured != io->ticks) return "SRT_READBACK";
        io->pos += got;
        return NULL;
    } else {
        SrtByte buf[19];
        const SrtByte *p = srt_format(buf, t, t->value + io->ticks);
        return srt_copy(io, p, (size_t)(buf + 19 - p));
    }
}

const char *cg_srt(const unsigned char *src, size_t n, long long ticks,
                   long long first, long long last, const unsigned char *out,
                   size_t out_n, CGFile *f, CGResult *r)
{
    enum { HEAD, TIMING, NEED_TEXT, BODY };
    int state = HEAD;
    long long count = 0;
    const SrtByte *p, *stop, *kept;
    const char *err;
    SrtStream io;
    if (first || last) return "NEED_PORTABLE";
    if (!ticks) return "ZERO_MOVE";
    if (!r || (out && f) || (!out && !f)) return "SRT_MODE";
    if (!src || !n || n > SRT_BYTES || memchr(src, 0, n)) return "SRT_FORMAT";
    if (out && out_n > SRT_BYTES) return "SRT_SIZE";
    io.file = f;
    io.out = out;
    io.size = out_n;
    io.pos = 0;
    io.ticks = ticks;
    io.measured = 0;
    p = kept = src;
    stop = src + n;
    if (n >= 3 && p[0] == 0xef && p[1] == 0xbb && p[2] == 0xbf) p += 3;
    while (p < stop) {
        const SrtByte *line = p, *end;
        SrtTime a, b;
        int timing;
        while (p < stop && *p != '\n' && *p != '\r') ++p;
        end = p;
        if (p < stop && *p == '\r') ++p;
        if (p < stop && *p == '\n') ++p;
        while (line < end && IS_PAD(*line)) ++line;
        if (line == end) {
            if (state == TIMING || state == NEED_TEXT) return "SRT_INCOMPLETE";
            state = HEAD;
            continue;
        }
        if (state == HEAD && IS_NUM(*line)) {
            const SrtByte *q = line;
            while (q < end && IS_NUM(*q)) ++q;
            while (q < end && IS_PAD(*q)) ++q;
            if (q == end) {
                state = TIMING;
                continue;
            }
        }
        timing = IS_NUM(*line) && srt_timing(line, end, &a, &b);
        if (state == BODY || state == NEED_TEXT) {
            if (timing) return "SRT_SEPARATOR";
            state = BODY;
            continue;
        }
        if (!timing) return "SRT_TIMING";
        /* A second arrow makes the timing row ambiguous. Coordinates and
         * other ordinary annotations remain byte-for-byte intact. */
        if (end-b.end >= 3) {
            const SrtByte *q = b.end;
            for (; end-q >= 3; ++q)
                if (q[0]=='-' && q[1]=='-' && q[2]=='>') return "SRT_MULTIPLE_TIMES";
        }
        if (a.value >= b.value) return "SRT_INTERVAL";
        /* Check the entire signed offset range before either addition. */
        if (ticks < -a.value) return "SRT_NEGATIVE";
        if (ticks > SRT_MAX_MS - b.value) return "SRT_OVERFLOW";
        err = srt_copy(&io, kept, (size_t)(a.begin - kept));
        if (!err) err = srt_shift(&io, &a);
        if (!err) err = srt_copy(&io, a.end, (size_t)(b.begin - a.end));
        if (!err) err = srt_shift(&io, &b);
        if (err) return err;
        kept = b.end;
        ++count;
        state = NEED_TEXT;
    }
    if (state == TIMING || state == NEED_TEXT) return "SRT_INCOMPLETE";
    if (!count) return "SRT_EMPTY";
    err = srt_copy(&io, kept, (size_t)(stop - kept));
    if (err) return err;
    if (out && io.pos != out_n) return "SRT_READBACK";
    r->count = count;
    r->moved = count;
    r->ticks = ticks;
    r->measured = io.measured;
    r->signal = 1;
    return NULL;
}
