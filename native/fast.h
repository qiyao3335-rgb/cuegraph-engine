/* CueGraph 0.2. MIT. Shared byte-stream interface, no media libraries. */
#ifndef CG_FAST_H
#define CG_FAST_H
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#define CG_SRT_BYTES (16u * 1024u * 1024u)
#define CG_SLICE (1024u * 1024u)
typedef struct CGSpan {
    const unsigned char *ptr;
    void *view;
} CGSpan;
int cg_span(const unsigned char *p, size_t size, CGSpan *s);
void cg_release(CGSpan *s);

typedef struct CGFile CGFile;
typedef struct CGResult {
    long long count, moved, rate, channels, bits, ticks, measured, signal, before, after;
} CGResult;

int cg_write(CGFile *f, const void *data, size_t size);
const char *cg_wave(const unsigned char *src, size_t n, long long ticks, int resize,
                    const unsigned char *out, size_t out_n, CGFile *f, CGResult *r);
const char *cg_srt(const unsigned char *src, size_t n, long long ticks,
                   long long first, long long last, const unsigned char *out, size_t out_n,
                   CGFile *f, CGResult *r);
#endif
