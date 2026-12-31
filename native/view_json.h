/* Small schema-bound JSON reader for view.c. Decodes UTF-8 strings into
 * their own space in the bounded input. No pointer outlives that input.
 * The only nesting permitted is batch -> job -> item/camera -> vector. */
#ifndef CUEGRAPH_VIEW_JSON_H
#define CUEGRAPH_VIEW_JSON_H

static unsigned char *cursor, *limit;
static const char *where = "job";

static void reject(const char *code) {
    /* Both strings are constants from this program. No input is echoed. */
    printf("{\"ok\":false,\"code\":\"%s\",\"field\":\"%s\"}\n", code, where);
    exit(2);
}

static void skip_space(void) {
    while (cursor < limit && (*cursor == ' ' || *cursor == '\t' ||
                              *cursor == '\r' || *cursor == '\n')) ++cursor;
}

static int take(int c) {
    skip_space();
    if (cursor >= limit || *cursor != c) return 0;
    ++cursor;
    return 1;
}

static void expect(int c) {
    if (!take(c)) reject("INVALID_JSON");
}

static int more(int close, int count) {
    if (take(close)) return 0;
    if (count) expect(',');
    return 1;
}

static unsigned hex4(void) {
    unsigned n = 0, i, c;
    if (limit - cursor < 4) reject("INVALID_JSON");
    for (i = 0; i < 4; i++) {
        c = *cursor++;
        if (c >= '0' && c <= '9') c -= '0';
        else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
        else if (c >= 'A' && c <= 'F') c -= 'A' - 10;
        else reject("INVALID_JSON");
        n = n*16 + c;
    }
    return n;
}

static unsigned codepoint(void) {
    unsigned c = *cursor++, n, lo, smallest;
    if (c == '\\') {
        if (cursor >= limit) reject("INVALID_JSON");
        c = *cursor++;
        if (c == '\\' || c == '"' || c == '/') return c;
        /* All accepted strings (keys, operations, IDs) must be printable. */
        if (c != 'u') reject("SPATIAL_STRING");
        c = hex4();
        if (c >= 0xd800 && c <= 0xdbff) {
            if (limit - cursor < 6 || cursor[0] != '\\' || cursor[1] != 'u')
                reject("INVALID_UNICODE");
            cursor += 2;
            lo = hex4();
            if (lo < 0xdc00 || lo > 0xdfff) reject("INVALID_UNICODE");
            c = 0x10000 + ((c - 0xd800) << 10) + (lo - 0xdc00);
        }
        return c;
    }
    if (c < 0x80) return c;
    if (c >= 0xc2 && c < 0xe0) { n = 1; smallest = 0x80; c &= 31; }
    else if (c >= 0xe0 && c < 0xf0) { n = 2; smallest = 0x800; c &= 15; }
    else if (c >= 0xf0 && c < 0xf5) { n = 3; smallest = 0x10000; c &= 7; }
    else { reject("INVALID_UNICODE"); return 0; }
    while (n--) {
        if (cursor >= limit || (*cursor & 0xc0) != 0x80) reject("INVALID_UNICODE");
        c = (c << 6) | (*cursor++ & 63);
    }
    if (c < smallest || c > 0x10ffff) reject("INVALID_UNICODE");
    return c;
}

static char *string_value(void) {
    unsigned char *start, *out;
    unsigned cp;
    int count = 0;
    expect('"');
    start = out = cursor;
    while (cursor < limit && *cursor != '"') {
        cp = codepoint();
        if (++count > 128 || cp < 0x20 || (cp >= 0x7f && cp <= 0xa0) ||
            cp == 0xad || (cp >= 0x2000 && cp <= 0x200f) ||
            (cp >= 0x2028 && cp <= 0x202f) || (cp >= 0x205f && cp <= 0x206f) ||
            cp == 0x3000 || (cp >= 0xd800 && cp <= 0xf8ff) ||
            (cp >= 0xfdd0 && cp <= 0xfdef) || (cp & 0xffff) >= 0xfffe ||
            cp == 0xfeff || cp >= 0xf0000) reject("SPATIAL_STRING");
        if (cp < 0x80) *out++ = (unsigned char)cp;
        else {
            if (cp < 0x800) *out++ = (unsigned char)(0xc0 | (cp >> 6));
            else {
                if (cp < 0x10000) *out++ = (unsigned char)(0xe0 | (cp >> 12));
                else {
                    *out++ = (unsigned char)(0xf0 | (cp >> 18));
                    *out++ = (unsigned char)(0x80 | ((cp >> 12) & 63));
                }
                *out++ = (unsigned char)(0x80 | ((cp >> 6) & 63));
            }
            *out++ = (unsigned char)(0x80 | (cp & 63));
        }
    }
    if (cursor >= limit) reject("INVALID_JSON");
    ++cursor;
    *out = 0;
    return (char *)start;
}

static int digit(void) {
    return cursor < limit && *cursor >= '0' && *cursor <= '9';
}

static double number(int integer_only) {
    unsigned char *start, saved;
    char *end;
    double value;
    int nonzero = 0;
    skip_space();
    start = cursor;
    if (cursor < limit && *cursor == '-') ++cursor;
    if (!digit()) reject("SPATIAL_NUMBER");
    if (*cursor == '0') ++cursor;
    else { nonzero = 1; while (digit()) ++cursor; }
    if (cursor < limit && *cursor == '.') {
        if (integer_only) reject("SPATIAL_VIEWPORT");
        ++cursor;
        if (!digit()) reject("INVALID_JSON");
        while (digit()) if (*cursor++ != '0') nonzero = 1;
    }
    if (cursor < limit && (*cursor == 'E' || *cursor == 'e')) {
        if (integer_only) reject("SPATIAL_VIEWPORT");
        ++cursor;
        if (cursor < limit && (*cursor == '+' || *cursor == '-')) ++cursor;
        if (!digit()) reject("INVALID_JSON");
        while (digit()) ++cursor;
    }
    if (cursor - start > 64) reject("SPATIAL_NUMBER");
    /* The input has a writable sentinel at limit. */
    saved = *cursor;
    *cursor = 0;
    value = strtod((char *)start, &end);
    *cursor = saved;
    if (end != (char *)cursor || !(fabs(value) <= 1e9) ||
        (nonzero && fabs(value) < 1e-9)) reject("SPATIAL_NUMBER");
    return value;
}

static void vector(double *values, int count) {
    int i;
    expect('[');
    for (i = 0; i < count; ++i) {
        if (i) expect(',');
        values[i] = number(0);
    }
    expect(']');
}

static int key_index(const char **keys, unsigned *seen) {
    char *key = string_value();
    unsigned bit;
    int i;
    for (i = 0; keys[i]; ++i) {
        if (strcmp(keys[i], key)) continue;
        bit = 1u << i;
        if (*seen & bit) reject("DUPLICATE_KEY");
        *seen |= bit;
        expect(':');
        return i;
    }
    reject("SPATIAL_FIELDS");
    return -1;
}

static void read_camera(Camera *cam) {
    static const char *keys[] = {"eye","target","near","far","fov_y","up",NULL};
    unsigned seen = 0;
    where = "camera";
    cam->up[1] = 1;
    expect('{');
    while (more('}', seen)) {
        switch (key_index(keys, &seen)) {
        case 0: vector(cam->eye, 3); break;
        case 1: vector(cam->target, 3); break;
        case 2: cam->lo = number(0); break;
        case 3: cam->hi = number(0); break;
        case 4: cam->angle = number(0); break;
        case 5: vector(cam->up, 3); break;
        }
    }
    if ((seen & 31) != 31) reject("SPATIAL_FIELDS");
    if (cam->lo <= 0 || cam->lo >= cam->hi) reject("SPATIAL_CLIP");
    if (cam->angle <= 0 || cam->angle >= 180) reject("SPATIAL_FOV");
}

static void read_items(Job *job, int project) {
    static const char *keys[] = {"id","rect","center","size","mask","opacity",NULL};
    unsigned seen;
    int i;
    Input *obj;
    where = project ? "objects" : "layers";
    expect('[');
    while (more(']', job->count)) {
        if (job->count >= MAX_ITEMS) reject("SPATIAL_COUNT");
        obj = &job->objects[job->count];
        obj->alpha = 1;
        expect('{');
        seen = 0;
        while (more('}', seen)) {
            switch (key_index(keys, &seen)) {
            case 0: obj->id = string_value(); break;
            case 1: vector(obj->rect, 4); break;
            case 2: vector(obj->center, 3); break;
            case 3: vector(obj->size, 2); break;
            case 4: vector(obj->mask, 4); obj->has_mask = 1; break;
            case 5: obj->alpha = number(0); break;
            }
        }
        if ((seen & 15) != (project ? 13 : 3)) reject("SPATIAL_FIELDS");
        if (!obj->id[strspn(obj->id, " ")]) reject("SPATIAL_ID");
        for (i = 0; i < job->count; ++i)
            if (!strcmp(job->objects[i].id, obj->id)) reject("SPATIAL_ID");
        if ((project && (obj->size[0] <= 0 || obj->size[1] <= 0)) ||
            (!project && (obj->rect[2] <= 0 || obj->rect[3] <= 0)) ||
            (obj->has_mask && (obj->mask[2] <= 0 || obj->mask[3] <= 0)))
            reject("SPATIAL_SIZE");
        if (obj->alpha < 0 || obj->alpha > 1) reject("SPATIAL_OPACITY");
        ++job->count;
    }
}

static void read_job(Job *job, int top) {
    static const char *keys[] = {"op","viewport","camera","objects","layers","jobs",NULL};
    unsigned seen = 0;
    char *op = NULL;
    where = "job";
    expect('{');
    while (more('}', seen)) {
        where = "job";
        switch (key_index(keys, &seen)) {
        case 0: op = string_value(); break;
        case 1:
            where = "viewport";
            expect('[');
            job->w = (int)number(1);
            expect(',');
            job->h = (int)number(1);
            expect(']');
            if (job->w <= 0 || job->h <= 0 || job->w > 1000000 || job->h > 1000000)
                reject("SPATIAL_VIEWPORT");
            break;
        case 2: read_camera(&job->camera); break;
        case 3:
            if (seen & 16) reject("SPATIAL_FIELDS");
            read_items(job, 1);
            break;
        case 4:
            if (seen & 8) reject("SPATIAL_FIELDS");
            read_items(job, 0);
            break;
        case 5:
            if (!top) reject("BATCH_SIZE");
            expect('[');
            while (more(']', job_count)) {
                if (job_count >= MAX_JOBS) reject("BATCH_SIZE");
                read_job(&jobs[job_count++], 0);
            }
            if (!job_count) reject("BATCH_SIZE");
            break;
        }
    }
    where = "job";
    if (!op) reject("SPATIAL_OP");
    if (!strcmp(op, "project") && seen == 15) job->project = 1;
    else if (!strcmp(op, "layers") && seen == 19) job->project = 0;
    else if (!strcmp(op, "batch") && seen == 33 && top) is_batch = 1;
    else reject("SPATIAL_FIELDS");
}

static void parse(unsigned char *buf, size_t bytes) {
    Job single;
    memset(&single, 0, sizeof(single));
    cursor = buf;
    limit = buf + bytes;
    *limit = 0;
    if (bytes >= 3 && !memcmp(cursor, "\xef\xbb\xbf", 3)) cursor += 3;
    read_job(&single, 1);
    skip_space();
    if (cursor != limit) reject("INVALID_JSON");
    if (!is_batch) {
        jobs[0] = single;
        job_count = 1;
    }
}
#endif
