/* CueGraph dual-recorder alignment. MIT.
 * Equal-length, little-endian, signed mono PCM16. A positive lag means
 * the observed signal is late. No resampling or writes to either file.
 */
#include "worker.h"

#define MAX_SAMPLES (1<<20)

typedef struct {
    int n,width,lag,rate,size,direct;
    double minimum,lead;
    int16_t *ref,*obs;
    double *re,*im,*cosine,*sine;
    int peak,polarity;
    double score,margin;
    const char *reason;
} Alignment;

static int load_pcm(const wchar_t *name,int16_t **samples) {
    FILE *in;
    long len;
    size_t got;
    if (!cg_input(name,L".pcm")) return 0;
    in=_wfopen(name,L"rb");
    if (!in) return 0;
    if (fseek(in,0,SEEK_END) || (len=ftell(in))<4 || len>2L*MAX_SAMPLES ||
        len%2 || fseek(in,0,SEEK_SET)) {
        fclose(in);
        return 0;
    }
    *samples=(int16_t *)malloc((size_t)len);
    if (!*samples) { fclose(in); return 0; }
    got=fread(*samples,1,(size_t)len,in);
    fclose(in);
    return got==(size_t)len ? (int)(len/2) : 0;
}

static int whole(const wchar_t *s) {
    unsigned x=0;
    if (!*s) return -1;
    while (*s) {
        if (*s<L'0' || *s>L'9' || x>100000000u) return -1;
        x=x*10+(*s++-L'0');
    }
    return x>1000000000u ? -1 : (int)x;
}

static double threshold(const wchar_t *s) {
    wchar_t *end;
    double v;
    if (!*s || wcsspn(s,L"0123456789+-.eE")!=wcslen(s)) return -1;
    v=wcstod(s,&end);
    return *end || !(v>=0 && v<=1) ? -1 : v;
}

/* Cache a transform plan, never an audio statistic or answer. Valid windows
 * need at most the longer input. Just above a power of two we can also
 * accept a short circular overlap and undo it by exact integer products. */
static int plan(Alignment *a) {
    int h,i,n=1,d;
    double angle;
    a->width=a->n-2*a->lag;
    if (a->width<2) return 0;
    a->direct=a->lag<=4 || (int64_t)a->width*(2*a->lag+1)<=65536;
    if (a->direct) return 1;
    while (n<a->n) n*=2;
    h=n/2;
    d=a->n-h;
    /* At most four extra multiply-adds per FFT bin. With d < width, the
     * last valid start still fits and no window can wrap more than once. */
    if (a->width<=h && d<a->width && (int64_t)d*(d+1)<=8LL*h) n=h;
    a->size=n;
    a->re=(double *)malloc(sizeof(double)*4*n);
    if (!a->re) return 0;
    a->im=a->re+n;
    a->cosine=a->im+n;
    a->sine=a->cosine+n;
    h=n/2;
    for (i=0;i<h;i++) {
        angle=i*(6.2831853071795864769/n);
        a->cosine[h+i]=cos(angle);
        a->sine[h+i]=sin(angle);
    }
    for (h>>=1;h;h>>=1) for (i=0;i<h;i++) {
        a->cosine[h+i]=a->cosine[2*(h+i)];
        a->sine[h+i]=a->sine[2*(h+i)];
    }
    return 1;
}

#ifdef __GNUC__
#define UNALIASED __restrict__
#else
#define UNALIASED
#endif

/* One complex decimation-in-frequency transform packs two real inputs.
 * The spectrum stays in bit-reversed order. The conjugate partner of k in
 * each power-of-two block [h,2h) has index 3h-1-k. The reverse transform
 * is decimation in time. Neither direction needs a bit permutation pass. */
static void correlation(double *UNALIASED r,double *UNALIASED j,
                        const double *UNALIASED cs,const double *UNALIASED sn,int n) {
    int h,start,k;
    double scale=1.0/n;
    for (h=n/2;h>=1;h>>=1) {
        for (start=0;start<n;start+=2*h) {
            for (k=0;k<h;k++) {
                int u=start+k,b=u+h;
                double x=r[u],y=j[u],z=r[b],t=j[b];
                double c=cs[h+k],s=sn[h+k];
                r[u]=x+z;
                j[u]=y+t;
                r[b]=(x-z)*c+(y-t)*s;
                j[b]=(y-t)*c-(x-z)*s;
            }
        }
    }
    for (k=0;k<2;k++) { r[k]=r[k]*j[k]*scale; j[k]=0; }
    for (h=2;h<n;h<<=1) for (k=h;k<h+h/2;k++) {
        int b=3*h-1-k;
        double xr=r[k]+r[b], xi=j[k]-j[b];
        double yr=j[k]+j[b], yi=r[b]-r[k];
        double real=(xr*yr+xi*yi)*(scale*.25);
        double imag=(xr*yi-xi*yr)*(scale*.25);
        r[k]=r[b]=real;
        j[k]=imag;
        j[b]=-imag;
    }
    for (h=1;h<n;h<<=1) {
        for (start=0;start<n;start+=2*h) {
            for (k=0;k<h;k++) {
                int u=start+k,b=u+h;
                double x=r[u],y=j[u],z=r[b],t=j[b];
                double c=cs[h+k],s=sn[h+k];
                double a=z*c-t*s,d=t*c+z*s;
                r[u]=x+a; j[u]=y+d;
                r[b]=x-a; j[b]=y-d;
            }
        }
    }
}

/* Subtract the integer part of the DC component before the residual
 * fraction. Even a one-code excursion over a high DC level stays visible. */
static int64_t rounded_mean(int64_t sum,int n) {
    /* Keeping the residual within half a sample code prevents cancellation
     * when all but a handful of samples have the same value. */
    return (sum+(sum>=0 ? n/2 : -(n/2)))/n;
}

static double energy(int64_t sum,int64_t squares,int n) {
    int64_t mean=rounded_mean(sum,n);
    int64_t residual=sum-mean*n;
    return (double)(squares-mean*(sum+residual))-(double)residual*residual/n;
}

static int64_t product(const int16_t *x,const int16_t *y,int n) {
    int i;
    int64_t total=0;
    for (i=0;i<n;i++) total+=(int32_t)x[i]*y[i];
    return total;
}

static double exact_score(const int16_t *x,const int16_t *y,int n,int64_t sx,
                          int64_t sy,double norm) {
    int64_t dx=rounded_mean(sx,n),rx=sx-dx*n;
    int64_t dy=rounded_mean(sy,n),ry=sy-dy*n;
    double covariance=(double)(product(x,y,n)-dx*sy-dy*rx)-(double)rx*ry/n;
    double score=covariance/norm;
    return score>1 ? 1 : score<-1 ? -1 : score;
}

typedef struct { int start; int64_t sum; double norm,score; } Candidate;

static double solve(void *data) {
    Alignment *a=(Alignment *)data;
    const int16_t *x=a->ref+a->lag,*y=a->obs;
    int n=a->width,i,s,last=2*a->lag;
    int64_t sx=0,xx=0,sy=0,yy=0,full=0;
    int cx,cy;
    double varx;
    Candidate first={-1,0,0,0},second={-1,0,0,0};
    a->reason="NO_VARIATION";
    a->score=a->margin=0;
    a->peak=a->polarity=0;
    for (i=0;i<n;i++) {
        sx+=x[i]; xx+=(int32_t)x[i]*x[i];
        sy+=y[i]; yy+=(int32_t)y[i]*y[i];
    }
    varx=energy(sx,xx,n);
    if (!(varx>0)) return -2;
    if (energy(sy,yy,n)<=0) {
        for (i=n;i<a->n && y[i]==y[0];i++) {}
        if (i==a->n) return -2;
    }
    cx=(int)rounded_mean(sx,n);
    full=sy;
    for (i=n;i<a->n;i++) full+=y[i];
    cy=(int)rounded_mean(full,a->n);
    if (!a->direct) {
        int used=a->n<a->size ? a->n:a->size;
        for (i=0;i<n;i++) a->re[i]=(int)x[i]-cx;
        for (i=0;i<used;i++) a->im[i]=(int)y[i]-cy;
        memset(a->re+n,0,(a->size-n)*sizeof(double));
        memset(a->im+used,0,(a->size-used)*sizeof(double));
        correlation(a->re,a->im,a->cosine,a->sine,a->size);
        /* Window s wraps u=s+n-size samples. Replace the prefix used by
         * circular correlation with the true tail. The y mean cancels. */
        for (i=1;i<=a->n-a->size;i++) {
            int j;
            int64_t correction=0;
            for (j=0;j<i;j++)
                correction+=(int64_t)(x[n-i+j]-cx)*(y[a->size+j]-y[j]);
            a->re[a->size-n+i] += (double)correction;
        }
    }
    for (s=0;s<=last;s++) {
        double vary=energy(sy,yy,n);
        if (vary>0) {
            Candidate current;
            current.start=s;
            current.sum=sy;
            current.norm=sqrt(varx*vary);
            if (a->direct) current.score=exact_score(x,y+s,n,sx,sy,current.norm);
            else {
                double cross=a->re[s]-(double)(sx-(int64_t)cx*n)*(sy-(int64_t)cy*n)/n;
                current.score=cross/current.norm;
            }
            if (first.start<0 || fabs(current.score)>fabs(first.score)) {
                second=first;
                first=current;
            } else if (second.start<0 || fabs(current.score)>fabs(second.score)) second=current;
        }
        if (s<last) {
            int u=y[s],v=y[s+n];
            sy+=v-u;
            yy+=(int64_t)(v*v)-(int64_t)(u*u);
        }
    }
    if (first.start<0) return -2;
    if (!a->direct) {
        /* Reconstruct the two dominant scores by integer dot products.
         * Never make the final threshold decision using FFT roundoff. */
        first.score=exact_score(x,y+first.start,n,sx,first.sum,first.norm);
        if (second.start>=0)
            second.score=exact_score(x,y+second.start,n,sx,second.sum,second.norm);
        if (fabs(second.score)>fabs(first.score)) {
            Candidate tmp=first; first=second; second=tmp;
        }
    }
    a->score=fabs(first.score);
    a->margin=a->score-fabs(second.score);
    /* Roundoff in sqrt and subtraction must not reject 1 - 0.9 at 0.1
     * or turn two indistinguishable peaks into a unique alignment. */
    if (a->score==0 || a->minimum-a->score>1e-14) a->reason="WEAK_MATCH";
    else if (a->lead-a->margin>1e-14 || (second.start>=0 && a->margin<=1e-14))
        a->reason="AMBIGUOUS_LAG";
    else {
        a->reason=NULL;
        a->peak=first.start-a->lag;
        a->polarity=first.score<0 ? -1:1;
    }
    return a->reason ? -2+a->score : a->peak+a->score;
}

static int failed(const char *code) {
    printf("{\"ok\":false,\"code\":\"%s\",\"lag_samples\":null}\n",code);
    return 2;
}

static int cli(int argc,wchar_t **argv) {
    Alignment a;
    CgTrials stats={{0},0};
    int warm=argc==8 && !wcscmp(argv[7],L"--warm");
    double value;
    if (argc!=7 && !warm) return failed("ALIGN_ARGS");
    memset(&a,0,sizeof a);
    a.rate=whole(argv[3]);
    a.lag=whole(argv[4]);
    a.minimum=threshold(argv[5]);
    a.lead=threshold(argv[6]);
    if (a.rate<1 || a.lag<0 || a.lag>MAX_SAMPLES/2 || a.minimum<0 || a.lead<0)
        return failed("ALIGN_PARAMS");
    a.n=load_pcm(argv[1],&a.ref);
    if (a.n==0 || load_pcm(argv[2],&a.obs)!=a.n) return failed("PCM_INPUT");
    if (!plan(&a)) return failed("ALIGN_WINDOW");
    value=solve(&a);
    if (warm && !cg_trials(solve,&a,value,&stats)) return failed("CLOCK");
    if (a.reason)
        printf("{\"ok\":false,\"code\":\"%s\",\"lag_samples\":null",a.reason);
    else
        printf("{\"ok\":true,\"lag_samples\":%d,\"shift_observed_samples\":%d,"
               "\"polarity\":%d",a.peak,-a.peak,a.polarity);
    printf(",\"op\":\"align\",\"rate\":%d,\"score\":%.17g,\"margin\":%.17g",
           a.rate,a.score,a.margin);
    cg_print_trials(&stats);
    puts("}");
    free(a.re); free(a.ref); free(a.obs);
    return fflush(stdout)==0 && !ferror(stdout) ? 0 : 2;
}
