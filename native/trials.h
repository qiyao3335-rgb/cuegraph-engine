/* Optional Windows resident measurement. Each call solves the whole prepared
 * job and consumes a value derived from the new answer. File I/O is separate. */
#ifndef CUEGRAPH_TRIALS_H
#define CUEGRAPH_TRIALS_H

typedef double (*CgCompute)(void *);
typedef struct { double samples[9]; unsigned loops; } CgTrials;

static double cg_measure_block(CgCompute fn, void *ctx, double expected,
                               unsigned loops, double hz) {
    CgCompute volatile call=fn;
    unsigned i;
    LARGE_INTEGER begin,end;
    if (!QueryPerformanceCounter(&begin)) return -1;
    for (i=0;i<loops;i++) {
        if (call(ctx)!=expected) return -1;
    }
    if (!QueryPerformanceCounter(&end)) return -1;
    return (end.QuadPart-begin.QuadPart)*(1e9/hz);
}

static int cg_trials(CgCompute fn, void *ctx, double expected, CgTrials *out) {
    LARGE_INTEGER freq;
    unsigned i,n=1,next;
    double elapsed,factor;
    if (!QueryPerformanceFrequency(&freq) || freq.QuadPart<=0) return 0;
    for (;;) {
        elapsed=cg_measure_block(fn,ctx,expected,n,(double)freq.QuadPart);
        if (elapsed<0) return 0;
        if (elapsed>=12000000.0 || n>=16777216u) break;
        factor=elapsed>0 ? 16000000.0/elapsed : 64.0;
        next=(unsigned)(n*(factor>64.0 ? 64.0 : factor))+1;
        n=next>16777216u ? 16777216u : next;
    }
    out->loops=n;
    for (i=0;i<9;i++) {
        elapsed=cg_measure_block(fn,ctx,expected,n,(double)freq.QuadPart);
        if (elapsed<=0) return 0;
        out->samples[i]=elapsed/n;
    }
    return 1;
}

static void cg_print_trials(const CgTrials *out) {
    unsigned i;
    if (!out->loops) return;
    printf(",\"loops\":%u,\"warm_ns\":[",out->loops);
    for (i=0;i<9;i++) printf("%s%.12g",i ? "," : "",out->samples[i]);
    putchar(']');
}
#endif
