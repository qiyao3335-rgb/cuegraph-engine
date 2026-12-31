/* A standalone caller. Compile with a C99 or C++ compiler. Test format:
 * scale, duration, origin[3], velocity[3], half[3], count, then one or more
 * boxes with low[3], high[3], velocity[3]. All fields are decimal integers.
 * stdin may contain many records. The JSON CLI is not involved. */
#include <stdio.h>
#include <stdlib.h>
#include "../native/cg_sweep.h"

static int value(int64_t *out) {
    char token[32];
    int i=0,sign=1;
    int64_t v=0;
    if (scanf("%31s",token)!=1) return 0;
    if (token[0]=='-') { sign=-1; i++; }
    if (!token[i]) return 0;
    while (token[i]) {
        int d=token[i++]-'0';
        if (d<0 || d>9 || v>(1000000000000000000LL-d)/10) return 0;
        v=10*v+d;
    }
    *out=sign*v;
    return 1;
}

static int vector3(int64_t *a) {
    return value(a) && value(a+1) && value(a+2);
}

#if defined(_WIN32) && defined(__TINYC__)
#define U64 "%I64u"
#else
#define U64 "%llu"
#endif
#define ARG(n) ((unsigned long long)(n))

int main(void) {
    CgsBox boxes[12];
    CgsLocal local[12];
    CgsQuery q;
    int i;
    int64_t n;
    while (value(&q.scale)) {
        CgsContact r;
        if (!value(&q.duration) || !vector3(q.origin) || !vector3(q.velocity) ||
            !vector3(q.half) || !value(&n) || n<1 || n>12) return 2;
        for (i=0;i<n;i++) {
            if (!vector3(boxes[i].low) || !vector3(boxes[i].high) ||
                !vector3(boxes[i].velocity)) return 2;
        }
        if (!cgs_prepare(&q,boxes,(int)n,local)) return 2;
        r=cgs_first(&q,local,(int)n);
        if (r.index<0) puts("-1");
        else printf("%d " U64 "/" U64 " " U64 "/" U64 " %u %.17g %.17g %.17g\n",
            r.index,ARG(r.enter.num),ARG(r.enter.den),ARG(r.leave.num),ARG(r.leave.den),
            r.faces,r.position[0],r.position[1],r.position[2]);
    }
    return ferror(stdin) || ferror(stdout) ? 2 : 0;
}
