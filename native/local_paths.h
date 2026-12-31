/* Local path components for Windows workers. Requires a trusted working directory. */
#ifndef CUEGRAPH_LOCAL_PATHS_H
#define CUEGRAPH_LOCAL_PATHS_H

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

#endif
