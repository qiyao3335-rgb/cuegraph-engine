/* CueGraph camera fit. MIT. Standalone C99 / C++ API.
 * Right-handed coordinates, vertical field of view in degrees, square
 * pixels and a continuous top-left viewport. The caller owns all storage.
 * Prepare once per camera, validate the point array, then call cgf_fit.
 * Only the world points and their constant accelerations may vary in a shot.
 */
#ifndef CUEGRAPH_CG_FRAME_H
#define CUEGRAPH_CG_FRAME_H
#include <math.h>
#include <float.h>

enum { CGF_NEAR,CGF_FAR,CGF_LEFT,CGF_TOP,CGF_RIGHT,CGF_BOTTOM };
enum { CGF_FITS,CGF_DISJOINT,CGF_FIXED };

typedef struct {
    double eye[3],target[3],up[3],fov_y,near_clip,far_clip;
    int width,height;
    double insets[4]; /* left, top, right, bottom */
} CgfCamera;
typedef struct { double xyz[3],v[3],a[3]; } CgfPoint;
typedef struct {
    double eye[3],forward[3],right[3],up[3];
    double near_clip,far_clip,cx,cy,focal;
    double slope[4],factor[4],planes[6][3];
    int centered;
} CgfLens;
typedef struct { int index,edge; double t; } CgfConstraint;
typedef struct {
    int status;
    double lower,upper,eye[3];
    CgfConstraint limiting,blocking;
} CgfFit;

static double cgf_dot(const double a[3],const double b[3]) {
    return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
}
static void cgf_cross(double out[3],const double a[3],const double b[3]) {
    out[0]=a[1]*b[2]-a[2]*b[1];
    out[1]=a[2]*b[0]-a[0]*b[2];
    out[2]=a[0]*b[1]-a[1]*b[0];
}
static int cgf_unit(double a[3]) {
    double n=sqrt(cgf_dot(a,a));
    if (!(n>0 && n<=1e20)) return 0;
    a[0]/=n;
    a[1]/=n;
    a[2]/=n;
    return 1;
}
static int cgf_vector_ok(const double x[3]) {
    return fabs(x[0])<=1e9 && fabs(x[1])<=1e9 && fabs(x[2])<=1e9;
}

static int cgf_prepare(const CgfCamera *camera,CgfLens *lens) {
    int i,k;
    if (!camera || !lens || camera->width<=0 || camera->height<=0 ||
        camera->width>1000000 || camera->height>1000000 ||
        !(camera->near_clip>0 && camera->near_clip<camera->far_clip &&
          camera->far_clip<=1e9 && camera->fov_y>=1e-9 && camera->fov_y<180) ||
        !cgf_vector_ok(camera->eye) || !cgf_vector_ok(camera->target) ||
        !cgf_vector_ok(camera->up)) return 0;
    for (i=0;i<4;i++) if (!(camera->insets[i]>=0)) return 0;
    if (!(camera->insets[0]+camera->insets[2]<camera->width &&
          camera->insets[1]+camera->insets[3]<camera->height)) return 0;
    for (k=0;k<3;k++) {
        lens->eye[k]=camera->eye[k];
        lens->forward[k]=camera->target[k]-camera->eye[k];
    }
    /* Form the cross product before rounding forward to a unit vector.
     * A collinear up vector does not define an image orientation. */
    cgf_cross(lens->right,lens->forward,camera->up);
    if (!cgf_unit(lens->forward) || !cgf_unit(lens->right)) return 0;
    if (fabs(cgf_dot(lens->forward,lens->right))>1e-10) return 0;
    cgf_cross(lens->up,lens->right,lens->forward);
    lens->near_clip=camera->near_clip;
    lens->far_clip=camera->far_clip;
    lens->cx=camera->width*0.5;
    lens->cy=camera->height*0.5;
    lens->focal=camera->fov_y==90.0 ? lens->cy :
        lens->cy/tan(camera->fov_y*0.0087266462599716478846);
    if (!(lens->focal>0 && lens->focal<=1e18)) return 0;
    lens->centered=1;
    for (i=0;i<4;i++) {
        double s=(i&1 ? lens->cy:lens->cx)-camera->insets[i];
        lens->slope[i]=s;
        lens->factor[i]=s==0 ? 0 : lens->focal/s;
        if (s<=0) lens->centered=0;
    }
    for (k=0;k<3;k++) {
        double z=lens->forward[k],x=lens->focal*lens->right[k],y=lens->focal*lens->up[k];
        lens->planes[CGF_NEAR][k]=z;
        lens->planes[CGF_FAR][k]=-z;
        lens->planes[CGF_LEFT][k]=lens->slope[0]*z+x;
        lens->planes[CGF_TOP][k]=lens->slope[1]*z-y;
        lens->planes[CGF_RIGHT][k]=lens->slope[2]*z-x;
        lens->planes[CGF_BOTTOM][k]=lens->slope[3]*z+y;
    }
    return 1;
}

static int cgf_validate(const CgfPoint *points,int count,double duration) {
    int i,k;
    if (!points || count<1 || !(duration>=0 && duration<=1e9)) return 0;
    for (i=0;i<count;i++) {
        if (!cgf_vector_ok(points[i].xyz) || !cgf_vector_ok(points[i].v) ||
            !cgf_vector_ok(points[i].a)) return 0;
        if (duration==0) for (k=0;k<3;k++)
            if (points[i].v[k]!=0 || points[i].a[k]!=0) return 0;
    }
    return 1;
}

static void cgf_bound(CgfFit *fit,int lower,double distance,int index,int edge,double t) {
    CgfConstraint *row;
    if (lower) {
        if (distance<=fit->lower) return;
        fit->lower=distance;
        row=&fit->limiting;
    } else {
        if (distance>=fit->upper) return;
        fit->upper=distance;
        row=&fit->blocking;
    }
    row->index=index;
    row->edge=edge;
    row->t=t;
}

/* A point under constant acceleration makes each signed plane residual
 * quadratic in time. Intersect its minimum with the retreat interval. */
static CgfFit cgf_fit(const CgfLens *lens,const CgfPoint *points,int count,double duration) {
    CgfFit fit={CGF_FITS,0,DBL_MAX,{0,0,0},{-1,0,0},{-1,0,0}};
    CgfConstraint fixed={-1,0,0};
    int i,k;
    for (i=0;i<count;i++) {
        const CgfPoint *p=&points[i];
        double rel[3];
        for (k=0;k<3;k++) rel[k]=p->xyz[k]-lens->eye[k];
        if (duration==0) {
            double z=cgf_dot(rel,lens->forward);
            double x=cgf_dot(rel,lens->right),y=cgf_dot(rel,lens->up);
            cgf_bound(&fit,1,lens->near_clip-z,i,CGF_NEAR,0);
            cgf_bound(&fit,0,lens->far_clip-z,i,CGF_FAR,0);
            if (lens->centered) {
                int h=x>0 ? 2:0, v=y<0 ? 3:1;
                cgf_bound(&fit,1,fabs(x)*lens->factor[h]-z,i,h+2,0);
                cgf_bound(&fit,1,fabs(y)*lens->factor[v]-z,i,v+2,0);
            } else {
                double edge[4];
                edge[0]=-x; edge[1]=y; edge[2]=x; edge[3]=-y;
                for (k=0;k<4;k++) {
                    if (lens->slope[k]!=0)
                        cgf_bound(&fit,lens->slope[k]>0,edge[k]*lens->factor[k]-z,i,k+2,0);
                    else if (edge[k]>0 && fixed.index<0) {
                        fixed.index=i; fixed.edge=k+2;
                    }
                }
            }
        } else for (k=0;k<6;k++) {
            const double *normal=lens->planes[k];
            double base=cgf_dot(rel,normal),speed=cgf_dot(p->v,normal);
            double acc=cgf_dot(p->a,normal),t=0;
            double slope=k==0 ? 1 : (k==1 ? -1:lens->slope[k-2]);
            if (k==0) base-=lens->near_clip;
            if (k==1) base+=lens->far_clip;
            if (acc>0 && speed<0 && -speed<duration*acc) {
                t=-speed/acc;
                base+=0.5*speed*t;
            } else {
                double change=duration*(speed+0.5*acc*duration);
                if (change<0) { t=duration; base+=change; }
            }
            if (slope!=0) cgf_bound(&fit,slope>0,-base/slope,i,k,t);
            else if (base<0 && fixed.index<0) { fixed.index=i; fixed.edge=k; fixed.t=t; }
        }
    }
    if (fixed.index>=0) {
        fit.status=CGF_FIXED;
        fit.blocking=fixed;
    } else if (fit.lower>fit.upper) {
        double size=1+fit.lower+fabs(fit.upper);
        if (fit.lower-fit.upper>32*DBL_EPSILON*size) fit.status=CGF_DISJOINT;
        else fit.upper=fit.lower;
    }
    if (fit.status==CGF_FITS) for (k=0;k<3;k++)
        fit.eye[k]=lens->eye[k]-fit.lower*lens->forward[k];
    return fit;
}
#endif
