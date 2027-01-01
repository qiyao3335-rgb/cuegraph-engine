/* CueGraph, MIT. Raw straight RGBA8, bottom layer first.
 * cuegraph-over WIDTH HEIGHT OUTPUT.rgba BASE.rgba OVERLAY.rgba ... [--warm] */
#include "worker.h"
#include "cg_over.h"

typedef struct {
    CgBlend blend;
    const uint32_t **planes;
    uint32_t *out;
    size_t count, pixels;
} OverJob;

static int dimension(const wchar_t *arg, unsigned *out) {
    unsigned x=0;
    while (*arg) {
        unsigned n=(unsigned)(*arg++ - L'0');
        if (n>9 || x>(0xffffffffu-n)/10) return 0;
        x=10*x+n;
    }
    *out=x;
    return x>0;
}

/* Each read-only view keeps its file object alive until release. */
static const uint32_t *read_plane(const wchar_t *name, DWORD bytes) {
    HANDLE file, mapping;
    BY_HANDLE_FILE_INFORMATION info;
    const uint32_t *view=NULL;
    file=CreateFileW(name,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                     FILE_FLAG_OPEN_REPARSE_POINT,NULL);
    if (file==INVALID_HANDLE_VALUE) return NULL;
    if (GetFileInformationByHandle(file,&info) &&
        !(info.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)) &&
        !info.nFileSizeHigh && info.nFileSizeLow==bytes) {
        mapping=CreateFileMappingW(file,NULL,PAGE_READONLY,0,0,NULL);
        if (mapping) {
            view=(const uint32_t *)MapViewOfFile(mapping,FILE_MAP_READ,0,0,bytes);
            CloseHandle(mapping);
        }
    }
    CloseHandle(file);
    return view;
}

static double compute(void *ctx) {
    OverJob *job=(OverJob *)ctx;
    cg_over(job->blend,job->out,job->planes,job->count,job->pixels);
    return (double)(job->out[0]&255);
}

/* Publish only a complete file. cg_relative leaves room for the suffix. */
static const char *publish(const wchar_t *name, const uint32_t *pixels, DWORD bytes) {
    wchar_t stage[MAX_PATH], pid[16];
    const char *error=NULL;
    DWORD done;
    HANDLE handle;
    wcscpy(stage,name);
    wcscat(stage,L".cg-");
    _ultow(GetCurrentProcessId(),pid,10);
    wcscat(stage,pid);
    wcscat(stage,L".part");
    handle=CreateFileW(stage,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if (handle==INVALID_HANDLE_VALUE) return "STAGE_OPEN";
    if (!WriteFile(handle,pixels,bytes,&done,NULL) || done!=bytes) error="OUTPUT_WRITE";
    if (!CloseHandle(handle)) error="OUTPUT_CLOSE";
    if (!error && !MoveFileW(stage,name)) error="PUBLISH_FAILED";
    if (error && !DeleteFileW(stage)) return "STAGE_CLEANUP";
    return error;
}

static int cli(int argc, wchar_t **argv) {
    OverJob job={0};
    CgTrials stats={{0},0};
    unsigned width=0, height=0;
    DWORD bytes=0;
    size_t i;
    double check;
    const char *error="OVER_ARGS";
    int warm=argc>1 && !wcscmp(argv[argc-1],L"--warm");
    if (warm) argc--;
    if (argc<6) goto done;
    error="DIMENSIONS";
    if (!dimension(argv[1],&width) || !dimension(argv[2],&height) ||
        (uint64_t)width*height>0xffffffffu/4) goto done;
    job.pixels=(size_t)width*height;
    bytes=(DWORD)(job.pixels*4);
    job.count=(size_t)argc-4;
    error="LOCAL_OUTPUT";
    if (!cg_relative(argv[3],L".rgba")) goto done;
    error="OUTPUT_EXISTS";
    if (GetFileAttributesW(argv[3])!=INVALID_FILE_ATTRIBUTES) goto done;
    error="MEMORY";
    job.planes=(const uint32_t **)calloc(job.count,sizeof(*job.planes));
    if (!job.planes) goto done;
    for (i=0;i<job.count;i++) {
        error="LOCAL_INPUT";
        if (!cg_input(argv[4+i],L".rgba")) goto done;
        error="RGBA_INPUT";
        job.planes[i]=read_plane(argv[4+i],bytes);
        if (!job.planes[i]) goto done;
    }
    error="MEMORY";
    job.out=(uint32_t *)malloc(bytes);
    if (!job.out) goto done;
    job.blend=cg_select_blend();
    check=compute(&job);
    error="CLOCK";
    if (warm && !cg_trials(compute,&job,check,&stats)) goto done;
    error=publish(argv[3],job.out,bytes);
done:
    if (job.planes) {
        for (i=0;i<job.count;i++)
            if (job.planes[i]) UnmapViewOfFile(job.planes[i]);
        free(job.planes);
    }
    free(job.out);
    if (error) {
        printf("{\"ok\":false,\"code\":\"%s\"}\n",error);
        return 2;
    }
    printf("{\"ok\":true,\"op\":\"over\",\"width\":%u,\"height\":%u,"
           "\"layers\":%u,\"bytes\":%u,\"kernel\":\"%s\"",
           width,height,(unsigned)job.count,(unsigned)bytes,
           job.blend==cg_blend_scalar ? "scalar" : "avx2");
    cg_print_trials(&stats);
    puts("}");
    return fflush(stdout)==0 && !ferror(stdout) ? 0 : 2;
}
