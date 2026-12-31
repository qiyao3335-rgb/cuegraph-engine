/* Quote an ID which the spatial input validator has already checked. */
#ifndef CUEGRAPH_JSON_OUTPUT_H
#define CUEGRAPH_JSON_OUTPUT_H

static void quoted(const char *s) {
    putchar('"');
    while (*s) {
        unsigned char c = (unsigned char)*s++;
        if (c == '\\' || c == '"') putchar('\\');
        putchar(c);
    }
    putchar('"');
}

#endif
