/* Small schema-bound JSON reader for view.c. Decodes UTF-8 strings into
 * their own space in the bounded input. No pointer outlives that input.
 * The only nesting permitted is batch -> job -> item/camera -> vector. */
#ifndef CUEGRAPH_VIEW_JSON_H
#define CUEGRAPH_VIEW_JSON_H

#include "json_input.h"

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
