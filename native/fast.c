/* CueGraph 0.2, MIT. Windows x64 front end. Arguments are Unicode.
 * The working directory is the trust boundary. Only new, local children
 * can be published. The final move never replaces an existing destination. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include "fast.h"

#if defined(__TINYC__)
extern int __cdecl __wgetmainargs(int *, wchar_t ***, wchar_t ***, int, int *);
#endif

#define BUFFER_CAP 65536
struct CGFile {
    HANDLE h;
    size_t used, remaining;
    unsigned char buf[BUFFER_CAP];
};
typedef struct Mapped {
    const unsigned char *ptr;
    size_t n;
    HANDLE mapping;
} Mapped;
static Mapped src, out;
static size_t granularity;

/* Keep the original mapping for small random header reads. Touch long PCM
 * runs through short-lived views so already checked pages leave our working
 * set. No trimming of process counters and no skipped verification. */
int cg_span(const unsigned char *p, size_t size, CGSpan *s) {
    int i;
    Mapped *m;
    size_t offset, gap;
    s->ptr = p;
    s->view = NULL;
    for (i=0; i<2; ++i) {
        m = i ? &out : &src;
        if (m->n <= 2 * CG_SLICE || !m->ptr || (uintptr_t)p < (uintptr_t)m->ptr) continue;
        offset = (uintptr_t)p - (uintptr_t)m->ptr;
        if (offset >= m->n) continue;
        if (!size || size > m->n - offset || !granularity) return 0;
        gap = offset % granularity;
        s->view = MapViewOfFile(m->mapping, FILE_MAP_READ, 0, (DWORD)(offset-gap), gap+size);
        if (!s->view) return 0;
        s->ptr = (const unsigned char *)s->view + gap;
        break;
    }
    return 1;
}

void cg_release(CGSpan *s) {
    if (s->view) UnmapViewOfFile(s->view);
}

static int send_bytes(HANDLE h, const unsigned char *p, size_t n) {
    DWORD done;
    while (n) {
        if (!WriteFile(h, p, (DWORD)n, &done, NULL) || !done) return 0;
        p += done;
        n -= done;
    }
    return 1;
}

static int drain(CGFile *f) {
    if (!send_bytes(f->h, f->buf, f->used)) return 0;
    f->used = 0;
    return 1;
}

int cg_write(CGFile *f, const void *data, size_t size) {
    if (!f || size > f->remaining) return 0;
    f->remaining -= size;
    if (size > BUFFER_CAP - f->used && !drain(f)) return 0;
    if (size >= BUFFER_CAP) {
        const unsigned char *p = data;
        while (size) {
            CGSpan span;
            int ok;
            size_t step = size > CG_SLICE ? CG_SLICE : size;
            if (!cg_span(p, step, &span)) return 0;
            ok = send_bytes(f->h, span.ptr, step);
            cg_release(&span);
            if (!ok) return 0;
            p += step;
            size -= step;
        }
        return 1;
    }
    if (size) memcpy(f->buf + f->used, data, size);
    f->used += size;
    return 1;
}

static int map_file(HANDLE h, size_t maximum, Mapped *m) {
    DWORD high = 0;
    DWORD size = GetFileSize(h, &high);
    HANDLE map;
    if (high || !size || size > maximum) return 0;
    map = CreateFileMappingW(h, NULL, PAGE_READONLY, 0, 0, NULL);
    if (!map) return 0;
    m->ptr = MapViewOfFile(map, FILE_MAP_READ, 0, 0, 0);
    m->n = size;
    m->mapping = map;
    return m->ptr != NULL;
}

static int safe_piece(const wchar_t *s, size_t n) {
    size_t i = 0;
    wchar_t name[9];
    if (!n || s[n-1] == L'.' || s[n-1] == L' ') return 0;
    while (i < n && s[i] != L'.' && i < 8) { name[i] = s[i]; ++i; }
    while (i && name[i-1] == L' ') --i;
    name[i] = 0;
    if (!_wcsicmp(name,L"CON") || !_wcsicmp(name,L"AUX") || !_wcsicmp(name,L"PRN")
        || !_wcsicmp(name,L"NUL") || !_wcsicmp(name,L"CONIN$") || !_wcsicmp(name,L"CONOUT$"))
        return 0;
    if (i == 4 && (!_wcsnicmp(name,L"COM",3) || !_wcsnicmp(name,L"LPT",3)) &&
        wcschr(L"0123456789\x00b9\x00b2\x00b3",name[3])) return 0;
    return 1;
}

/* Reject absolute, parent, device, ADS and reparse-point paths.
 * This is a local CLI for a trusted project directory, not an OS sandbox. */
static int relative_media(const wchar_t *s, const wchar_t *ext) {
    wchar_t part[MAX_PATH];
    DWORD attr;
    size_t n = wcslen(s), start = 0, i;
    if (n < 5 || n > MAX_PATH - 32 || _wcsicmp(s+n-4, ext)) return 0;
    for (i=0; i<n; ++i) {
        if (s[i] < 32 || wcschr(L":*?\"<>|",s[i])) return 0;
        part[i] = s[i];
        if (s[i] != L'\\' && s[i] != L'/') continue;
        if (!safe_piece(s+start, i-start)) return 0;
        part[i] = 0;
        attr = GetFileAttributesW(part);
        if (attr == INVALID_FILE_ATTRIBUTES || !(attr & FILE_ATTRIBUTE_DIRECTORY)
            || (attr & FILE_ATTRIBUTE_REPARSE_POINT)) return 0;
        part[i] = L'\\';
        start = i+1;
    }
    return safe_piece(s+start, n-start);
}

static int parse_ticks(const wchar_t *p, long long *out) {
    long long n = 0, digit;
    int neg = (*p == L'-');
    if (neg || *p == L'+') ++p;
    if (!*p) return 0;
    while (*p) {
        if (*p < L'0' || *p > L'9') return 0;
        digit = *p++ - L'0';
        if (n > (9223372036854775807LL - digit)/10) return 0;
        n = n*10 + digit;
    }
    *out = neg ? -n : n;
    return 1;
}

static const char *apply(int wav, int resize, long long ticks,
                         Mapped *src, Mapped *out, CGFile *f, CGResult *r) {
    memset(r, 0, sizeof *r);
    if (wav) return cg_wave(src->ptr, src->n, ticks, resize, out->ptr, out->n, f, r);
    return cg_srt(src->ptr, src->n, ticks, 0, 0, out->ptr, out->n, f, r);
}

static const char *process(int argc, wchar_t **argv, CGResult *r, int *kind) {
    HANDLE input = INVALID_HANDLE_VALUE;
    static CGFile f;
    SYSTEM_INFO system;
    wchar_t stage[MAX_PATH], pid[15], cwd[MAX_PATH];
    const wchar_t *ext, *from, *to;
    const char *err = "MEDIA_IO";
    int wav, resize=0, temporary=0;
    long long ticks;
    DWORD attr, len;
    if (argc < 5) return "USAGE";
    wav = !wcscmp(argv[1], L"wav");
    if (wav) {
        if (argc != 6) return "USAGE";
        resize = !wcscmp(argv[5], L"resize");
        if (!resize && wcscmp(argv[5], L"fixed")) return "WAV_MODE";
    } else if (argc != 5 || wcscmp(argv[1], L"srt")) return "USAGE";
    *kind = wav;
    GetSystemInfo(&system);
    granularity = system.dwAllocationGranularity;
    if (!parse_ticks(argv[4], &ticks)) return "BAD_TICKS";
    if (!ticks) return "ZERO_MOVE";
    from = argv[2]; to = argv[3]; ext = wav ? L".wav" : L".srt";
    len = GetCurrentDirectoryW(MAX_PATH, cwd);
    if (!len || len >= MAX_PATH || cwd[1] != L':' ||
        !relative_media(from, ext) || !relative_media(to, ext)) return "LOCAL_PATH";
    cwd[3] = 0;
    if (GetDriveTypeW(cwd) == DRIVE_REMOTE) return "LOCAL_PATH";
    attr = GetFileAttributesW(from);
    if (attr == INVALID_FILE_ATTRIBUTES) return "INPUT_MISSING";
    if (attr & (FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)) return "LOCAL_PATH";
    if (GetFileAttributesW(to) != INVALID_FILE_ATTRIBUTES) return "TARGET_EXISTS";
    if (GetLastError() != ERROR_FILE_NOT_FOUND) return "LOCAL_PATH";
    input = CreateFileW(from, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                        FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (input == INVALID_HANDLE_VALUE) return "INPUT_OPEN";
    f.h = INVALID_HANDLE_VALUE;
    if (GetFileType(input) != FILE_TYPE_DISK ||
        !map_file(input, wav ? 512000000 : CG_SRT_BYTES, &src)) {
        err = "INPUT_SIZE_OR_MAPPING"; goto done;
    }
    wcscpy(stage, to);
    wcscat(stage, L".cg-");
    _ultow(GetCurrentProcessId(), pid, 10);
    wcscat(stage, pid); wcscat(stage, L".part");
    f.h = CreateFileW(stage, GENERIC_READ|GENERIC_WRITE, 0, NULL, CREATE_NEW,
                      FILE_ATTRIBUTE_NORMAL, NULL);
    if (f.h == INVALID_HANDLE_VALUE) { err="STAGE_OPEN"; goto done; }
    temporary = 1;
    f.remaining = src.n + 128000000;
    err = apply(wav, resize, ticks, &src, &out, &f, r);
    if (err) goto done;
    if (!drain(&f) || !FlushFileBuffers(f.h) || !map_file(f.h,src.n+128000000,&out)) {
        err = "MEDIA_READBACK"; goto done;
    }
    err = apply(wav, resize, ticks, &src, &out, NULL, r);
    if (err) goto done;
    UnmapViewOfFile(out.ptr); out.ptr = NULL;
    CloseHandle(out.mapping); out.mapping = NULL;
    CloseHandle(f.h); f.h = INVALID_HANDLE_VALUE;
    if (!MoveFileExW(stage,to,MOVEFILE_WRITE_THROUGH)) { err="PUBLISH_FAILED"; goto done; }
    temporary = 0;
done:
    if (out.ptr) UnmapViewOfFile(out.ptr);
    if (src.ptr) UnmapViewOfFile(src.ptr);
    if (out.mapping) CloseHandle(out.mapping);
    if (src.mapping) CloseHandle(src.mapping);
    if (f.h != INVALID_HANDLE_VALUE) CloseHandle(f.h);
    if (input != INVALID_HANDLE_VALUE) CloseHandle(input);
    if (temporary && !DeleteFileW(stage)) return "STAGE_CLEANUP";
    return err;
}

static int cli(int argc, wchar_t **argv) {
    CGResult r;
    int wav=0;
    const char *err = process(argc, argv, &r, &wav);
    if (err) { printf("{\"ok\":false,\"code\":\"%s\"}\n",err); return 2; }
    printf("{\"ok\":true,\"op\":\"%s\",\"verified\":true,\"ticks\":%I64d,\"measured_ticks\":",
           wav ? "wav" : "srt",r.ticks);
    if (r.signal) printf("%I64d",r.measured); else printf("null");
    if (wav)
        printf(",\"hz\":%I64d,\"channels\":%I64d,\"bits\":%I64d,\"frames_in\":%I64d,\"frames_out\":%I64d}\n",
               r.rate,r.channels,r.bits,r.before,r.after);
    else printf(",\"cues\":%I64d,\"moved_cues\":%I64d}\n",r.count,r.moved);
    return 0;
}

#if defined(__TINYC__)
int main(void) {
    int argc=0, info=0;
    wchar_t **argv, **env;
    if (__wgetmainargs(&argc,&argv,&env,0,&info) != 0) return 2;
    return cli(argc, argv);
}
#else
int wmain(int argc, wchar_t **argv) { return cli(argc,argv); }
#endif
