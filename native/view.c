/* CueGraph native projection and visibility worker. Build on Windows with
 * tcc -O2 native/view.c -o bin/cuegraph-view.exe
 *
 * Read one UTF-8 JSON document from stdin, or from a file argument. Handle
 * layers, project, or a batch of these two operations. All cards face the
 * camera. Optional --focus ID [file|-] reports the best view and why a
 * card is not fully visible. With no --focus all fields are returned.
 * Units, clipping, ties and alpha match src/spatial.py.
 * This fast path uses binary64. The caller can retry any rejection using the
 * exact Python implementation. No partial scene results escape on failure.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <wchar.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <float.h>
#include <fcntl.h>
#include <io.h>

#if defined(__TINYC__)
extern int __cdecl __wgetmainargs(int *, wchar_t ***, wchar_t ***, int, int *);
#endif

#define MAX_JOBS 64
#define MAX_ITEMS 32
#define EDGES (MAX_ITEMS * 2)
#define INPUT_LIMIT (4u * 1024u * 1024u)
#define EPS (64.0 * DBL_EPSILON)

typedef struct {
    double eye[3], target[3], up[3], lo, hi, angle;
} Camera;
typedef struct {
    char *id;
    double rect[4], center[3], size[2], mask[4], alpha;
    int has_mask;
} Input;
typedef struct {
    double sx, sy, depth, x, y, w, h, l, t, r, b;
    double area, inside, coverage, occluded, visible, fraction;
    unsigned blockers;
    int has_rect, intact;
    const char *status;
} Output;
typedef struct {
    Camera camera;
    Input objects[MAX_ITEMS];
    Output rows[MAX_ITEMS];
    int w, h, count, project, used, order[MAX_ITEMS];
    double occupied;
} Job;
typedef struct {
    double f[3], r[3], u[3], nf, nr, focal;
} Lens;

static Job jobs[MAX_JOBS];
static int job_count, is_batch;
#include "view_json.h"

static double larger(double a, double b) { return a > b ? a : b; }
static double smaller(double a, double b) { return a < b ? a : b; }

/* Reject a sub-resolution gap rather than manufacturing a sliver or a
 * fictitious blocker. Identical edges are deliberately shared. */
static void distinct(double a, double b) {
    double scale = larger(1, larger(fabs(a), fabs(b)));
    if (a != b && fabs(a-b) <= EPS*scale) reject("SPATIAL_PRECISION");
}

static double dot3(const double *a, const double *b) {
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
}
static void cross3(double *c, const double *a, const double *b) {
    c[0] = a[1]*b[2] - a[2]*b[1];
    c[1] = a[2]*b[0] - a[0]*b[2];
    c[2] = a[0]*b[1] - a[1]*b[0];
}

static void prepare(const Job *j, Lens *lens) {
    const Camera *c = &j->camera;
    double f2, r2, u2;
    int k;
    where = "camera";
    for (k = 0; k < 3; ++k) lens->f[k] = c->target[k] - c->eye[k];
    cross3(lens->r, lens->f, c->up);
    cross3(lens->u, lens->r, lens->f);
    f2 = dot3(lens->f, lens->f);
    r2 = dot3(lens->r, lens->r);
    u2 = dot3(c->up, c->up);
    if (f2 == 0 || r2 == 0) reject("SPATIAL_BASIS");
    if (r2 < 1e-20*f2*u2 || f2 < 1e-20*dot3(c->eye, c->eye) ||
        c->angle < 1e-6 || c->angle > 179.999999) reject("SPATIAL_PRECISION");
    lens->nf = sqrt(f2);
    lens->nr = sqrt(r2);
    lens->focal = 0.5*j->h;
    if (c->angle != 90)
        lens->focal /= tan(c->angle * (3.14159265358979323846/360.0));
}

static int project(const Job *j, const Lens *lens, const Input *p, Output *o) {
    const Camera *c = &j->camera;
    double d[3], scale, depth;
    int k;
    for (k = 0; k < 3; ++k) d[k] = p->center[k] - c->eye[k];
    o->depth = depth = dot3(d, lens->f)/lens->nf;
    distinct(depth, 0);
    distinct(depth, c->lo);
    distinct(depth, c->hi);
    if (depth < c->lo || depth > c->hi) {
        o->status = depth <= 0 ? "behind" : (depth < c->lo ? "near_clip" : "far_clip");
        return 0;
    }
    scale = lens->focal/depth;
    o->sx = 0.5*j->w + scale*dot3(d, lens->r)/lens->nr;
    o->sy = 0.5*j->h - scale*dot3(d, lens->u)/(lens->nf*lens->nr);
    o->w = scale*p->size[0];
    o->h = scale*p->size[1];
    o->x = o->sx - o->w*0.5;
    o->y = o->sy - o->h*0.5;
    return 1;
}

static int clip(Output *o, double l, double t, double r, double b) {
    distinct(o->l, l);
    distinct(o->t, t);
    distinct(o->r, r);
    distinct(o->b, b);
    distinct(o->r, l);
    distinct(o->b, t);
    distinct(o->l, r);
    distinct(o->t, b);
    if (o->l >= r || o->r <= l || o->t >= b || o->b <= t) return 0;
    if (o->l < l || o->r > r || o->t < t || o->b > b) o->intact = 0;
    o->l = larger(l, o->l);
    o->t = larger(t, o->t);
    o->r = smaller(r, o->r);
    o->b = smaller(b, o->b);
    return 1;
}

static double footprint(Output *o) {
    return o->intact ? o->area : (o->r - o->l)*(o->b - o->t);
}

static int locate(Job *j, Lens *lens, int k) {
    Input *p = &j->objects[k];
    Output *o = &j->rows[k];
    memset(o, 0, sizeof(*o));
    if (j->project) {
        if (!project(j, lens, p, o)) return 0;
    } else {
        o->x = p->rect[0]; o->y = p->rect[1];
        o->w = p->rect[2]; o->h = p->rect[3];
    }
    o->has_rect = o->intact = 1;
    o->area = o->w*o->h;
    o->l = o->x; o->t = o->y;
    o->r = o->x+o->w; o->b = o->y+o->h;
    if (!(o->area > 0 && o->area < DBL_MAX) ||
        fabs((o->r - o->l) - o->w) > 1e-9*o->w ||
        fabs((o->b - o->t) - o->h) > 1e-9*o->h)
        reject("SPATIAL_PRECISION");
    if (!clip(o, 0, 0, j->w, j->h)) {
        o->status = "offscreen";
        return 0;
    }
    o->inside = footprint(o);
    if (p->has_mask) {
        double *m = p->mask;
        if (m[0]+m[2] <= m[0] || m[1]+m[3] <= m[1]) reject("SPATIAL_PRECISION");
        if (!clip(o, m[0], m[1], m[0]+m[2], m[1]+m[3])) {
            o->status = "masked";
            return 0;
        }
    }
    o->coverage = footprint(o);
    if (p->alpha == 0) {
        o->status = "transparent";
        return 0;
    }
    return 1;
}

/* At most 2n endpoints per axis. Sorting tiny nearly sorted lists in place
 * avoids temporary allocations and gives deterministic tie handling. */
static void insert_edge(double *a, int *length, double value) {
    int k = 0, n = *length;
    while (k < n && a[k] < value) ++k;
    if (k < n && a[k] == value) return;
    if (k > 0) distinct(a[k-1], value);
    if (k < n) distinct(a[k], value);
    if (n >= EDGES) reject("SPATIAL_COUNT");
    memmove(a+k+1, a+k, (n-k)*sizeof(double));
    a[k] = value;
    *length = n+1;
}

static int index_of(double *a, int n, double value) {
    int k;
    for (k = 0; k < n; ++k) if (a[k] == value) return k;
    reject("SPATIAL_PRECISION");
    return 0;
}

static void add_front(Job *j, int index) {
    double depth = j->rows[index].depth;
    int i = j->used;
    while (i > 0) {
        double prev = j->rows[j->order[i-1]].depth;
        distinct(prev, depth);
        if (prev < depth) break;
        j->order[i] = j->order[i-1];
        --i;
    }
    j->order[i] = index;
    ++j->used;
}

/* Within each cell the set and order of contributing layers are constant.
 * The grid depends only on input edges, never the display resolution. */
static void solve(Job *j) {
    static double transmission[EDGES][EDGES];
    static unsigned blocked[EDGES][EDGES];
    double xs[EDGES], ys[EDGES], cap;
    int nx = 0, ny = 0, k, x, y;
    Lens lens;
    if (j->project) prepare(j, &lens);
    where = j->project ? "objects" : "layers";
    j->used = 0;
    j->occupied = 0;
    for (k = 0; k < j->count; ++k) {
        Output *o = &j->rows[k];
        if (!locate(j, &lens, k)) continue;
        add_front(j, k);
        insert_edge(xs, &nx, o->l); insert_edge(xs, &nx, o->r);
        insert_edge(ys, &ny, o->t); insert_edge(ys, &ny, o->b);
    }
    for (y = 0; y+1 < ny; ++y) for (x = 0; x+1 < nx; ++x) {
        transmission[y][x] = 1;
        blocked[y][x] = 0;
    }
    for (k = 0; k < j->used; ++k) {
        int i = j->order[k];
        Output *o = &j->rows[i];
        double alpha = j->objects[i].alpha;
        int x0 = index_of(xs, nx, o->l), x1 = index_of(xs, nx, o->r);
        int y0 = index_of(ys, ny, o->t), y1 = index_of(ys, ny, o->b);
        for (y = y0; y < y1; ++y) for (x = x0; x < x1; ++x) {
            double tr = transmission[y][x];
            double mass = alpha*(xs[x+1] - xs[x])*(ys[y+1] - ys[y]);
            o->blockers |= blocked[y][x];
            o->occluded += mass*(1-tr);
            if (tr > 0) {
                o->visible += mass*tr;
                blocked[y][x] |= 1u << i;
                transmission[y][x] = tr*(1-alpha);
                if (alpha < 1 && transmission[y][x] < 1e-240)
                    reject("SPATIAL_PRECISION");
            }
        }
        if (!o->blockers) o->visible = o->coverage*alpha;
        if (o->visible == 0) o->occluded = o->coverage*alpha;
        o->fraction = smaller(1, o->visible/o->area);
        if (o->visible > 0 && o->fraction == 0) reject("SPATIAL_PRECISION");
        if (o->visible == 0) o->status = "occluded";
        else if (o->intact && alpha == 1 && !o->blockers) o->status = "full";
        else o->status = "partial";
        j->occupied += o->visible;
    }
    cap = (double)j->w * j->h;
    if (j->occupied > cap*(1+1e-9)) reject("SPATIAL_PRECISION");
    j->occupied = smaller(j->occupied, cap);
}

static void solve_all(void) {
    int i;
    for (i = 0; i < job_count; ++i) solve(&jobs[i]);
}

static void quoted(const char *s) {
    putchar('"');
    while (*s) {
        unsigned char c = (unsigned char)*s++;
        if (c == '\\' || c == '"') putchar('\\');
        putchar(c);
    }
    putchar('"');
}

#include "view_focus.h"

static void output(const Job *j) {
    int i, k, comma;
    printf("{\"ok\":true,\"op\":\"%s\",\"viewport\":[%d,%d],\"items\":[",
           j->project ? "project" : "layers", j->w, j->h);
    for (i = 0; i < j->count; ++i) {
        const Output *o = &j->rows[i];
        if (i) putchar(',');
        fputs("{\"id\":", stdout);
        quoted(j->objects[i].id);
        printf(",\"opacity\":%.17g,\"rect\":", j->objects[i].alpha);
        if (o->has_rect) printf("[%.17g,%.17g,%.17g,%.17g]", o->x, o->y, o->w, o->h);
        else fputs("null", stdout);
        printf(",\"area\":%.17g,\"in_frame_area\":%.17g,\"coverage_area\":%.17g,"
               "\"occluded_area\":%.17g,\"occluded_by\":[",
               o->area, o->inside, o->coverage, o->occluded);
        comma = 0;
        for (k = 0; k < j->used && o->blockers; ++k) {
            int idx = j->order[k];
            if (o->blockers & (1u << idx)) {
                if (comma) putchar(',');
                quoted(j->objects[idx].id);
                comma = 1;
            }
        }
        printf("],\"visible_area\":%.17g,\"visible_fraction\":%.17g,"
               "\"visible\":%s,\"status\":\"%s\"",
               o->visible, o->fraction, o->visible > 0 ? "true" : "false", o->status);
        if (j->project) {
            printf(",\"depth\":%.17g,\"screen\":", o->depth);
            if (o->has_rect) printf("[%.17g,%.17g]", o->sx, o->sy);
            else fputs("null", stdout);
        }
        putchar('}');
    }
    printf("],\"occupied_area\":%.17g}", j->occupied);
}

static void runs(int repeats) {
    int i;
    double times[1000];
    LARGE_INTEGER freq, a, b;
    solve_all();
    if (repeats) {
        if (!QueryPerformanceFrequency(&freq) || freq.QuadPart <= 0) reject("CLOCK");
        for (i = 0; i < repeats; ++i) {
            if (!QueryPerformanceCounter(&a)) reject("CLOCK");
            solve_all();
            if (!QueryPerformanceCounter(&b)) reject("CLOCK");
            times[i] = (double)(b.QuadPart - a.QuadPart)*1000.0/freq.QuadPart;
        }
        fputs("{\"result\":", stdout);
    }
    if (is_batch) fputs("{\"ok\":true,\"op\":\"batch\",\"results\":[", stdout);
    for (i = 0; i < job_count; ++i) {
        if (i) putchar(',');
        output(&jobs[i]);
    }
    if (is_batch) fputs("]}", stdout);
    if (repeats) {
        fputs(",\"samples_ms\":[", stdout);
        for (i = 0; i < repeats; ++i) printf("%s%.12g", i ? "," : "", times[i]);
        fputs("]}", stdout);
    }
    putchar('\n');
}

static int cli(int argc, wchar_t **argv) {
    static char outbuf[65536];
    char name[513] = {0};
    const wchar_t *path = NULL;
    unsigned char *buf;
    size_t n = 0, cap = 16384;
    int repeats = 0;
    FILE *in = stdin;
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    setvbuf(stdout, outbuf, _IOFBF, sizeof(outbuf));
    where = "input";
    if (argc > 1 && !wcscmp(argv[1], L"--focus")) {
        if (argc != 3 && argc != 4) reject("VIEW_ARGS");
        focus_id(argv[2], name);
        if (argc == 4) path = argv[3];
        where = "input";
    } else if (argc == 4) {
        wchar_t *end;
        long r = wcstol(argv[3], &end, 10);
        if (wcscmp(argv[2], L"--warm") || *end || r < 1 || r > 1000) reject("VIEW_ARGS");
        repeats = (int)r;
        path = argv[1];
    } else if (argc == 2) path = argv[1];
    else if (argc != 1) reject("VIEW_ARGS");
    if (path && wcscmp(path, L"-")) {
        in = _wfopen(path, L"rb");
        if (!in) reject("VIEW_OPEN");
    }
    buf = (unsigned char *)malloc(cap+1);
    if (!buf) reject("VIEW_MEMORY");
    for (;;) {
        size_t got = fread(buf+n, 1, cap-n, in);
        n += got;
        if (ferror(in)) reject("VIEW_READ");
        if (n > INPUT_LIMIT) reject("DOCUMENT_TOO_LARGE");
        if (feof(in)) break;
        if (!got) reject("VIEW_READ");
        if (n == cap) {
            cap = cap >= INPUT_LIMIT ? INPUT_LIMIT+1 : 2*cap;
            buf = (unsigned char *)realloc(buf, cap+1);
            if (!buf) reject("VIEW_MEMORY");
        }
    }
    if (in != stdin) fclose(in);
    parse(buf, n);
    if (name[0]) {
        solve_all();
        focus(name);
    } else runs(repeats);
    free(buf);
    return fflush(stdout) == 0 && !ferror(stdout) ? 0 : 2;
}

#if defined(__TINYC__)
int main(void) {
    int argc = 0, info = 0;
    wchar_t **argv, **env;
    if (__wgetmainargs(&argc, &argv, &env, 0, &info) != 0) reject("VIEW_ARGS");
    return cli(argc, argv);
}
#else
int wmain(int argc, wchar_t **argv) { return cli(argc, argv); }
#endif
