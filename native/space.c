/* CueGraph spatial queries. Read one bounded UTF-8 JSON object. No scene
 * files or media are modified. Use the Python API for extended diagnostics. */
#include "worker.h"
#include "cg_sweep.h"

#define OBJECT_LIMIT 4096
#define INPUT_LIMIT (4u*1024u*1024u)
#define SCALE 1000000000LL

typedef struct { double eye[3], target[3], up[3], lo, hi, angle; } Camera;
#include "json_input.h"
#include "json_output.h"

typedef struct {
    CgsQuery query;
    CgsBox *boxes;
    CgsLocal *local;
    CgsContact result;
    char *labels[OBJECT_LIMIT];
    char *index[OBJECT_LIMIT*2];
    int count,capacity;
    int64_t divider;
} Space;

static Space scene;

static void label(Space *j,char *s) {
    unsigned bucket=0;
    unsigned char *p=(unsigned char *)s;
    if (!s[strspn(s," ")]) reject("SPATIAL_ID");
    while (*p) bucket=bucket*31+*p++;
    bucket%=OBJECT_LIMIT*2;
    while (j->index[bucket]) {
        if (!strcmp(j->index[bucket],s)) reject("SPATIAL_ID");
        bucket=(bucket+1)%(OBJECT_LIMIT*2);
    }
    j->index[bucket]=s;
    j->labels[j->count]=s;
}

/* Validate the original JSON number, then read its decimal digits directly.
 * Reject excess precision rather than silently moving a boundary or a clock. */
static int64_t fixed_number(Space *j) {
    unsigned char *p;
    char digits[65];
    int length=0,start=0,fraction=0,power=0,exp_sign=1,sign=1,shift;
    int64_t factor=1;
    uint64_t value=0;
    skip_space();
    p=cursor;
    number(0);
    if (*p=='-') { sign=-1; p++; }
    while (p<cursor && *p>='0' && *p<='9') digits[length++]=*p++;
    if (p<cursor && *p=='.') {
        p++;
        while (p<cursor && *p>='0' && *p<='9') {
            digits[length++]=*p++;
            fraction++;
        }
    }
    if (p<cursor) {
        p++;
        if (*p=='-' || *p=='+') {
            if (*p=='-') exp_sign=-1;
            p++;
        }
        while (p<cursor && power<1000) power=power*10+(*p++-'0');
    }
    while (length && digits[length-1]=='0') { --length; --fraction; }
    if (!length) return 0;
    while (digits[start]=='0') ++start;
    shift=9+exp_sign*power-fraction;
    if (shift<0 || length-start+shift>19) reject("SPATIAL_PRECISION");
    while (start<length) value=value*10+digits[start++]-'0';
    while (shift>0) {
        value*=10;
        if (factor<SCALE) factor*=10;
        shift--;
    }
    if (value>1000000000000000000ULL) reject("SPATIAL_NUMBER");
    if (j->divider>factor) j->divider=factor;
    return sign*(int64_t)value;
}

static void fixed_vector(Space *j,int64_t *out) {
    int k;
    expect('[');
    for (k=0;k<3;k++) {
        if (k) expect(',');
        out[k]=fixed_number(j);
    }
    expect(']');
}

static void boxes(Space *j) {
    static const char *keys[]={"id","min","max","v",NULL};
    unsigned seen;
    where="boxes";
    expect('[');
    while (more(']',j->count)) {
        CgsBox *b;
        if (j->count>=OBJECT_LIMIT) reject("SPATIAL_COUNT");
        if (j->count>=j->capacity) {
            j->capacity=j->capacity ? j->capacity*2 : 8;
            j->boxes=(CgsBox *)realloc(j->boxes,j->capacity*sizeof(CgsBox));
            if (!j->boxes) reject("MEMORY");
        }
        b=&j->boxes[j->count];
        memset(b,0,sizeof *b);
        seen=0;
        expect('{');
        while (more('}',seen)) {
            switch (key_index(keys,&seen)) {
            case 0: label(j,string_value()); break;
            case 1: fixed_vector(j,b->low); break;
            case 2: fixed_vector(j,b->high); break;
            case 3: fixed_vector(j,b->velocity); break;
            }
        }
        if ((seen&7)!=7) reject("SPATIAL_FIELDS");
        j->count++;
    }
    if (!j->count) reject("SPATIAL_COUNT");
}

static void prepare_sweep(Space *j) {
    int i,k;
    CgsQuery *q=&j->query;
    const int64_t div=j->divider;
    if (q->duration<0) reject("DURATION");
    q->duration/=div;
    q->scale=SCALE/div;
    for (k=0;k<3;k++) {
        q->origin[k]/=div;
        q->velocity[k]/=div;
        q->half[k]/=div;
    }
    for (i=0;i<j->count;i++) for (k=0;k<3;k++) {
        CgsBox *b=&j->boxes[i];
        b->low[k]/=div;
        b->high[k]/=div;
        b->velocity[k]/=div;
    }
    j->local=(CgsLocal *)malloc(sizeof(CgsLocal)*j->count);
    if (!j->local) reject("MEMORY");
    if (!cgs_prepare(q,j->boxes,j->count,j->local)) reject("SPATIAL_SIZE");
    free(j->boxes);
    j->boxes=NULL;
}

static void parse(Space *j) {
    static const char *keys[]={"op","p","v","duration","boxes","half",NULL};
    unsigned seen=0;
    char *op=NULL;
    j->divider=SCALE;
    if (limit-cursor>=3 && !memcmp(cursor,"\xef\xbb\xbf",3)) cursor+=3;
    expect('{');
    while (more('}',seen)) {
        where="job";
        switch (key_index(keys,&seen)) {
        case 0: op=string_value(); break;
        case 1: fixed_vector(j,j->query.origin); break;
        case 2: fixed_vector(j,j->query.velocity); break;
        case 3: j->query.duration=fixed_number(j); break;
        case 4: boxes(j); break;
        case 5: fixed_vector(j,j->query.half); break;
        }
    }
    skip_space();
    if (cursor!=limit) reject("INVALID_JSON");
    if (!op || strcmp(op,"sweep") || (seen&31)!=31) reject("SPATIAL_FIELDS");
    prepare_sweep(j);
}

static double compute(void *ctx) {
    Space *j=(Space *)ctx;
    j->result=cgs_first(&j->query,j->local,j->count);
    if (j->result.index<0) return -1;
    return j->result.index+(double)j->result.enter.num/j->result.enter.den;
}

static void print_time(CgsTime time) {
    uint64_t a=time.num,b=time.den;
    while (b) { uint64_t t=a%b; a=b; b=t; }
    printf("\"%I64u",time.num/a);
    if (time.den!=a) printf("/%I64u",time.den/a);
    putchar('"');
}

static void display(const Space *j) {
    static const char *names[]={"-x","+x","-y","+y","-z","+z"};
    const CgsContact *hit=&j->result;
    int k,first=-1;
    fputs("{\"ok\":true,\"op\":\"sweep\",\"collider\":",stdout);
    if (hit->index<0) {
        fputs("null,\"time\":null,\"exit_time\":null,\"time_exact\":null,"
              "\"exit_exact\":null,\"position\":null,\"faces\":[],\"normal\":null,"
              "\"initial\":false",stdout);
        return;
    }
    quoted(j->labels[hit->index]);
    printf(",\"time\":%.17g,\"exit_time\":%.17g,\"time_exact\":",
           (double)hit->enter.num/hit->enter.den,(double)hit->leave.num/hit->leave.den);
    print_time(hit->enter);
    fputs(",\"exit_exact\":",stdout);
    print_time(hit->leave);
    printf(",\"position\":[%.17g,%.17g,%.17g],\"initial\":%s,\"faces\":[",
           hit->position[0],hit->position[1],hit->position[2],
           hit->enter.num ? "false" : "true");
    for (k=0;k<6;k++) if (hit->faces&(1u<<k)) {
        if (first>=0) putchar(',');
        first=k;
        quoted(names[k]);
    }
    fputs("],\"normal\":",stdout);
    if (first<0 || hit->faces!=(1u<<first)) fputs("null",stdout);
    else {
        int normal[3]={0,0,0};
        normal[first/2]=(first&1) ? 1 : -1;
        printf("[%d,%d,%d]",normal[0],normal[1],normal[2]);
    }
}

static unsigned char *read_job(const wchar_t *name) {
    FILE *in=stdin;
    size_t n=0,cap=16384;
    unsigned char *buf;
    where="input";
    if (name && wcscmp(name,L"-")) {
        if (!cg_input(name,L".json")) reject("LOCAL_INPUT");
        in=_wfopen(name,L"rb");
        if (!in) reject("INPUT_OPEN");
    }
    buf=(unsigned char *)malloc(cap+1);
    if (!buf) reject("MEMORY");
    for (;;) {
        size_t got=fread(buf+n,1,cap-n,in);
        n+=got;
        if (ferror(in)) reject("INPUT_READ");
        if (n>INPUT_LIMIT) reject("DOCUMENT_TOO_LARGE");
        if (feof(in)) break;
        if (!got) reject("INPUT_READ");
        if (n==cap) {
            cap=cap>=INPUT_LIMIT ? INPUT_LIMIT+1 : 2*cap;
            buf=(unsigned char *)realloc(buf,cap+1);
            if (!buf) reject("MEMORY");
        }
    }
    if (in!=stdin) fclose(in);
    cursor=buf;
    limit=buf+n;
    *limit=0;
    return buf;
}

static int cli(int argc,wchar_t **argv) {
    CgTrials stats={{0},0};
    unsigned char *buf;
    int warm=argc==3 && !wcscmp(argv[2],L"--warm");
    double check;
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
    if (argc>2 && !warm) reject("SPACE_ARGS");
    buf=read_job(argc>=2 ? argv[1] : NULL);
    parse(&scene);
    check=compute(&scene);
    if (warm && !cg_trials(compute,&scene,check,&stats)) reject("CLOCK");
    display(&scene);
    cg_print_trials(&stats);
    puts("}");
    free(buf);
    free(scene.local);
    return fflush(stdout)==0 && !ferror(stdout) ? 0 : 2;
}
