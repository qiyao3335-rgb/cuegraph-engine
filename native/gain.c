/* CueGraph gain planner. MIT. Standalone C99, scalar arithmetic only.
   Usage: cuegraph-gain HEADROOM_DB FADER_DB PEAK [FADER_DB PEAK ...]
   A peak is a normalized pre-fader bound, not a loudness reading. Assume
   linear summation on one bus. Attenuation is a nonnegative dB reduction. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CG_TRACKS 64
/* 64 bounded finite numbers of <= 25 bytes each, plus five scalar fields. */
#define CG_JSON_CAP 3072

typedef int (*CGScale)(void *state, double db, double *gain);

static int cg_linear(void *state, double db, double *gain) {
    (void)state;
    *gain = pow(10.0, db / 20.0);
    return 1;
}

/* Locale independent, mandatory integral digits and at most nine decimals.
   Deliberately reject partial parses, exponents, infinities and NaNs. */
static int cg_number(const char *s, double *v) {
    int neg = (*s == '-'), count = 0;
    unsigned whole = 0, fraction = 0, divisor = 1;
    if (*s == '+' || neg) ++s;
    if (*s < '0' || *s > '9') return 0;
    while (*s >= '0' && *s <= '9') {
        if (++count > 6) return 0;
        whole = 10 * whole + (*s++ - '0');
    }
    if (*s == '.') {
        ++s;
        if (*s < '0' || *s > '9') return 0;
        while (*s >= '0' && *s <= '9') {
            if (divisor >= 1000000000U) return 0;
            divisor *= 10;
            fraction = 10 * fraction + (*s++ - '0');
        }
    }
    if (*s) return 0;
    *v = whole + (double)fraction / divisor;
    if (neg && *v != 0) *v = -*v;
    return 1;
}

static int cg_fail(char *output, const char *code, int track) {
    if (track)
        sprintf(output, "{\"ok\":false,\"code\":\"%s\",\"track\":%d}", code, track);
    else
        sprintf(output, "{\"ok\":false,\"code\":\"%s\"}", code);
    return 2;
}

/* The two programs share input parsing, reduction and JSON formatting.
   The callback supplies only one conversion from fader dB to amplitude. */
static int cg_plan(int count, char **args, CGScale scale, void *state, char *output) {
    double target, db, peak, gains[CG_TRACKS], bound = 0, residual = 0;
    double level = 0, attenuation = 0;
    int i, tracks;
    char *cursor;
    if (count < 3 || count % 2 != 1) return cg_fail(output, "TRACK_PAIRS", 0);
    tracks = (count - 1) / 2;
    if (tracks > CG_TRACKS) return cg_fail(output, "TRACK_COUNT", 0);
    if (!cg_number(args[0], &target) || target < 0 || target > 120)
        return cg_fail(output, "HEADROOM_DB", 0);
    for (i = 0; i < tracks; ++i) {
        double term, sum;
        if (!cg_number(args[1 + 2*i], &db) || db < -120 || db > 0)
            return cg_fail(output, "FADER_DB", i + 1);
        if (!cg_number(args[2 + 2*i], &peak) || peak < 0 || peak > 1)
            return cg_fail(output, "PEAK", i + 1);
        if (!scale(state, db, &gains[i]) || !(gains[i] > 0 && gains[i] <= 1))
            return cg_fail(output, "CONVERSION", i + 1);
        /* |sum(g_i*x_i)| <= sum(g_i*peak_i). Compensate summation error. */
        term = peak * gains[i] - residual;
        sum = bound + term;
        residual = (sum - bound) - term;
        bound = sum;
    }
    if (bound > 0) {
        level = 20.0 * log10(bound);
        if (level + target > 0) attenuation = level + target;
    }
    cursor = output;
    cursor += sprintf(cursor, "{\"ok\":true,\"tracks\":%d,\"gains\":[", tracks);
    for (i = 0; i < tracks; ++i)
        cursor += sprintf(cursor, "%s%.12g", i ? "," : "", gains[i]);
    cursor += sprintf(cursor, "],\"peak_bound\":%.12g,\"bound_dbfs\":", bound);
    if (bound > 0) cursor += sprintf(cursor, "%.12g", level);
    else cursor += sprintf(cursor, "null");
    sprintf(cursor, ",\"target_headroom_db\":%.12g,\"attenuation_db\":%.12g}", target, attenuation);
    return 0;
}

#ifndef CG_GAIN_LIBRARY
int main(int argc, char **argv) {
    char json[CG_JSON_CAP];
    int rc;
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        puts("{\"ok\":true,\"usage\":\"cuegraph-gain HEADROOM_DB FADER_DB PEAK [FADER_DB PEAK ...]\","
             "\"limits\":\"1-64 tracks, headroom 0..120, fader -120..0, peak 0..1, plain decimals\","
             "\"model\":\"coincident pre-fader peaks at one linear bus, attenuation is a positive cut\"}");
        return 0;
    }
    rc = cg_plan(argc - 1, argv + 1, cg_linear, NULL, json);
    puts(json);
    return rc;
}
#endif
