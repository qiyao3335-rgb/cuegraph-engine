/* CueGraph continuous contact, MIT. C99 / C++ single-header API.
 * Scale position, speed and duration by the same positive scale, e.g.
 * 1000 for millimetres, millimetres per second and milliseconds. A result
 * time is always a fraction of one second. Call cgs_prepare before cgs_first.
 * The caller owns every buffer and supplies at least count elements.
 */
#ifndef CUEGRAPH_CG_SWEEP_H
#define CUEGRAPH_CG_SWEEP_H
#include <stdint.h>

typedef struct {
    int64_t origin[3], velocity[3], half[3], duration, scale;
} CgsQuery;
typedef struct { int64_t low[3], high[3], velocity[3]; } CgsBox;
typedef struct { int64_t low[3], high[3], speed[3]; } CgsLocal;
typedef struct { uint64_t num, den; } CgsTime;
typedef struct {
    int index;                    /* -1 on miss, otherwise original input index */
    unsigned faces;               /* bits in -x +x -y +y -z +z order */
    CgsTime enter, leave;         /* closed interval clipped to query duration */
    double position[3];           /* world-space centre, unscaled */
} CgsContact;

static int cgs_within(int64_t x, int64_t bound) {
    return x >= -bound && x <= bound;
}

/* Prepare the input frame only. No overlap or contact is memoized. */
static int cgs_prepare(const CgsQuery *q, const CgsBox *boxes, int count, CgsLocal *out) {
    int i,k;
    int64_t max_value;
    if (!q || !boxes || !out || count<=0 || q->scale<=0 || q->scale>1000000000)
        return 0;
    max_value = q->scale * 1000000000LL;
    if (q->duration<0 || q->duration>max_value) return 0;
    for (k=0;k<3;k++) {
        if (!cgs_within(q->origin[k],max_value) ||
            !cgs_within(q->velocity[k],max_value) ||
            q->half[k]<0 || q->half[k]>max_value) return 0;
    }
    for (i=0;i<count;i++) for (k=0;k<3;k++) {
        const CgsBox *box=&boxes[i];
        if (box->low[k]>box->high[k] ||
            !cgs_within(box->low[k],max_value) ||
            !cgs_within(box->high[k],max_value) ||
            !cgs_within(box->velocity[k],max_value)) return 0;
        out[i].low[k]=box->low[k]-q->half[k]-q->origin[k];
        out[i].high[k]=box->high[k]+q->half[k]-q->origin[k];
        out[i].speed[k]=q->velocity[k]-box->velocity[k];
    }
    return 1;
}

/* Coordinate differences can be 3e18. Compare times without rounding
 * their quotient and without a compiler-specific 128-bit integer type. */
typedef struct { uint64_t high,low; } CgsProduct;

static CgsProduct cgs_multiply(uint64_t a, uint64_t b) {
    CgsProduct r;
    uint64_t al=(uint32_t)a, bl=(uint32_t)b, ah=a>>32, bh=b>>32;
    uint64_t x=al*bl, y=ah*bl+(x>>32), z=al*bh+(uint32_t)y;
    r.high=ah*bh+(y>>32)+(z>>32);
    r.low=(z<<32)|(uint32_t)x;
    return r;
}

static int cgs_compare(CgsTime a, CgsTime b) {
    uint64_t l,r;
    if (a.den==b.den) {
        l=a.num;
        r=b.num;
    } else if ((a.num|a.den|b.num|b.den)<=0xffffffffULL) {
        l=a.num*b.den;
        r=b.num*a.den;
    } else {
        CgsProduct x=cgs_multiply(a.num,b.den), y=cgs_multiply(b.num,a.den);
        if (x.high!=y.high) return x.high>y.high ? 1 : -1;
        l=x.low;
        r=y.low;
    }
    return (l>r)-(l<r);
}

static uint64_t cgs_absolute(int64_t x) {
    return (uint64_t)(x<0 ? -x : x); /* validated inputs never contain INT64_MIN */
}

static double cgs_world(int64_t p,int64_t v,CgsTime t,int64_t scale) {
    double denom=(double)t.den*(double)scale;
    if ((p<0 && v>0) || (p>0 && v<0)) {
        /* Preserve tiny residuals after large opposing translations. */
        CgsProduct a=cgs_multiply(cgs_absolute(p),t.den);
        CgsProduct b=cgs_multiply(cgs_absolute(v),t.num);
        int sign=p<0 ? -1 : 1;
        if (a.high<b.high || (a.high==b.high && a.low<b.low)) {
            CgsProduct tmp=a;
            a=b;
            b=tmp;
            sign=-sign;
        }
        a.high-=b.high+(a.low<b.low);
        a.low-=b.low;
        return sign*((double)a.high*18446744073709551616.0+(double)a.low)/denom;
    }
    return ((double)p*(double)t.den+(double)v*(double)t.num)/denom;
}

/* Intersect a time slab for each world axis. A stationary coordinate
 * contributes the whole interval or the empty set. All boundary contacts,
 * including a contact precisely at the last instant, are eligible. */
static CgsContact cgs_first(const CgsQuery *q, const CgsLocal *boxes, int count) {
    CgsContact result={-1,0,{0,1},{0,1},{0,0,0}};
    int i,k;
    for (i=0;i<count;i++) {
        const CgsLocal *b=&boxes[i];
        CgsTime start={0,1}, stop;
        unsigned fixed=0, on_start=0, on_stop=0;
        stop.num=(uint64_t)q->duration;
        stop.den=(uint64_t)q->scale;
        for (k=0;k<3;k++) {
            int64_t p=b->low[k], r=b->high[k], s=b->speed[k];
            unsigned near_bit=1u<<(2*k), far_bit=near_bit<<1;
            int cmp;
            CgsTime t;
            if (!s) {
                if (p>0 || r<0) break;
                if (!p) fixed|=near_bit;
                if (!r) fixed|=far_bit;
                continue;
            }
            if (s<0) {
                int64_t old=p;
                p=-r;
                r=-old;
                s=-s;
                near_bit=far_bit;
                far_bit>>=1;
            }
            if (r<0) break;
            t.den=(uint64_t)s;
            if (p>=0) {
                t.num=(uint64_t)p;
                cmp=cgs_compare(t,start);
                if (cmp>0) { start=t; on_start=near_bit; }
                else if (!cmp) on_start|=near_bit;
            }
            t.num=(uint64_t)r;
            cmp=cgs_compare(t,stop);
            if (cmp<0) { stop=t; on_stop=far_bit; }
            else if (!cmp) on_stop|=far_bit;
            if (cgs_compare(start,stop)>0) break;
        }
        if (k<3 || (result.index>=0 && cgs_compare(start,result.enter)>=0)) continue;
        result.index=i;
        result.enter=start;
        result.leave=stop;
        result.faces=fixed|on_start;
        if (!cgs_compare(start,stop)) result.faces|=on_stop;
        if (!start.num) break;
    }
    if (result.index>=0) for (k=0;k<3;k++)
        result.position[k]=cgs_world(q->origin[k],q->velocity[k],result.enter,q->scale);
    return result;
}
#endif
