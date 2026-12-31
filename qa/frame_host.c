/* Independent C99 / C++17 caller for the camera API. Numbers from stdin.
 * See encode in probe_frame.py for the complete repeatable fixture format. */
#include <stdio.h>
#include "../native/cg_frame.h"

static int vector3(double *p) {
    return scanf("%lf %lf %lf",p,p+1,p+2)==3;
}

int main(void) {
    static CgfPoint points[4096];
    CgfCamera c;
    CgfLens lens;
    CgfFit r;
    int n,i;
    double duration;
    while (scanf("%d",&n)==1) {
        if (n<1 || n>4096 || scanf("%d %d",&c.width,&c.height)!=2 ||
            !vector3(c.eye) || !vector3(c.target) || !vector3(c.up) ||
            scanf("%lf %lf %lf %lf",&c.fov_y,&c.near_clip,&c.far_clip,&duration)!=4 ||
            !vector3(c.insets) || scanf("%lf",c.insets+3)!=1) return 2;
        for (i=0;i<n;i++)
            if (!vector3(points[i].xyz) || !vector3(points[i].v) || !vector3(points[i].a))
                return 2;
        if (!cgf_prepare(&c,&lens) || !cgf_validate(points,n,duration)) return 2;
        r=cgf_fit(&lens,points,n,duration);
        printf("%d %.17g %.17g %.17g %.17g %.17g %d %d %.17g %d %d %.17g\n",
               r.status,r.lower,r.upper,r.eye[0],r.eye[1],r.eye[2],
               r.limiting.index,r.limiting.edge,r.limiting.t,
               r.blocking.index,r.blocking.edge,r.blocking.t);
    }
    return ferror(stdin) || ferror(stdout) ? 2 : 0;
}
