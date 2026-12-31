/* Windows console plumbing for CueGraph's optional single-job workers.
 * Input names are relative to an explicitly chosen, trusted folder. */
#ifndef CUEGRAPH_WORKER_H
#define CUEGRAPH_WORKER_H
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <wchar.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include <float.h>
#include <fcntl.h>
#include <io.h>
#include "local_paths.h"
#include "trials.h"

static int cg_relative(const wchar_t *name,const wchar_t *extension) {
    size_t m=wcslen(name),n=wcslen(extension);
    return n>=4 && m>n && !_wcsicmp(name+m-n,extension) &&
           relative_media(name,extension+n-4);
}

static int cg_input(const wchar_t *name,const wchar_t *extension) {
    DWORD type;
    if (!cg_relative(name,extension)) return 0;
    type=GetFileAttributesW(name);
    return type!=INVALID_FILE_ATTRIBUTES &&
           !(type&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT));
}

static int cli(int argc,wchar_t **argv);

#if defined(__TINYC__)
extern int __cdecl __wgetmainargs(int *,wchar_t ***,wchar_t ***,int,int *);
int main(void) {
    int argc=0, info=0;
    wchar_t **argv,**env;
    if (__wgetmainargs(&argc,&argv,&env,0,&info)!=0) return 2;
    return cli(argc,argv);
}
#else
int wmain(int argc,wchar_t **argv) { return cli(argc,argv); }
#endif
#endif
