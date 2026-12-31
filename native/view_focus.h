/* Optional fleet summary over the same fully checked results.
 * Intervals are zero-based [begin,end). Jobs and rows retain input order.
 * Only the summary rounds visibility. Full output retains binary64 precision.
 */
#ifndef CUEGRAPH_VIEW_FOCUS_H
#define CUEGRAPH_VIEW_FOCUS_H

typedef unsigned long long Ranges;
typedef struct {
    const char *id;
    Ranges views;
} Occluder;

static void focus_id(const wchar_t *argument, char *name) {
    /* Validate command-line names exactly as input names. Escape the raw
     * argument first so a backslash or quote is treated literally. */
    static const char hex[] = "0123456789abcdef";
    char *id;
    unsigned char json[6*256+2];
    int i, j = 0;
    where = "focus";
    json[j++] = '"';
    /* Windows wchar_t holds one UTF-16 code unit. string_value combines
     * surrogate pairs, validates scalar values and limits to 128 characters. */
    for (i = 0; argument[i]; ++i) {
        unsigned unit = (unsigned short)argument[i];
        if (i >= 256) reject("SPATIAL_ID");
        json[j++] = '\\'; json[j++] = 'u';
        json[j++] = hex[unit >> 12];
        json[j++] = hex[(unit >> 8) & 15];
        json[j++] = hex[(unit >> 4) & 15];
        json[j++] = hex[unit & 15];
    }
    json[j++] = '"';
    cursor = json;
    limit = json+j;
    id = string_value();
    if (!id[strspn(id, " ")]) reject("SPATIAL_ID");
    memcpy(name, id, strlen(id)+1);
    cursor = limit = NULL;
}

static void intervals(Ranges values) {
    int i = 0, first, comma = 0;
    putchar('[');
    while (i < job_count) {
        if (!(values & (1ULL << i))) {
            ++i;
            continue;
        }
        first = i++;
        while (i < job_count && (values & (1ULL << i))) ++i;
        if (comma) putchar(',');
        printf("[%d,%d]", first, i);
        comma = 1;
    }
    putchar(']');
}

static void focus(const char *name) {
    Ranges incomplete = 0, outside = 0, depth = 0, masked = 0, faded = 0, missing = 0;
    int count = 0, best = -1, score = -1, k, i, q;
    /* Each view contributes at most MAX_ITEMS-1 distinct blocker names. */
    Occluder *blockers = calloc(job_count*MAX_ITEMS, sizeof(*blockers));
    if (!blockers) reject("VIEW_MEMORY");
    for (k = 0; k < job_count; ++k) {
        Job *j = &jobs[k];
        Output *o;
        Ranges bit = 1ULL << k;
        for (i = 0; i < j->count; ++i) {
            if (!strcmp(name, j->objects[i].id)) break;
        }
        if (i == j->count) {
            missing |= bit;
            incomplete |= bit;
            continue;
        }
        o = &j->rows[i];
        if (strcmp(o->status, "full")) incomplete |= bit;
        if (!o->has_rect) depth |= bit;
        if (o->inside < o->area) outside |= bit;
        if (o->coverage < o->inside) masked |= bit;
        if (j->objects[i].alpha < 1) faded |= bit;
        if (o->visible > 0) {
            int candidate = (int)floor(o->fraction*1e9+0.5);
            if (candidate > score) {
                score = candidate;
                best = k;
            }
        }
        for (q = 0; q < j->used && o->blockers; ++q) {
            int idx = j->order[q], b;
            const char *id;
            if (!(o->blockers & (1u << idx))) continue;
            id = j->objects[idx].id;
            for (b = 0; b < count; ++b) if (!strcmp(id, blockers[b].id)) break;
            if (b == count) blockers[count++].id = id;
            blockers[b].views |= bit;
        }
    }
    fputs("{\"ok\":true,\"op\":\"focus\",\"id\":", stdout);
    quoted(name);
    printf(",\"views\":%d,\"best\":", job_count);
    if (best < 0) fputs("null", stdout);
    else printf("{\"index\":%d,\"visible_fraction\":%.9f}", best, score/1e9);
    fputs(",\"incomplete\":", stdout); intervals(incomplete);
    fputs(",\"out_of_frame\":", stdout); intervals(outside);
    fputs(",\"depth_clipped\":", stdout); intervals(depth);
    fputs(",\"masked\":", stdout); intervals(masked);
    fputs(",\"faded\":", stdout); intervals(faded);
    fputs(",\"missing\":", stdout); intervals(missing);
    fputs(",\"occluded_by\":{", stdout);
    for (i = 0; i < count; ++i) {
        if (i) putchar(',');
        quoted(blockers[i].id);
        putchar(':');
        intervals(blockers[i].views);
    }
    fputs("}}\n", stdout);
    free(blockers);
}
#endif
